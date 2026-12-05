# -*- coding: utf-8 -*-
"""观潮 · 知乎 OAuth 登录模块（替换原密码账号系统的登录通道）。

协议依据：知乎开放平台 OAuth 应用集成 + 黑客松补充资料（2026 实测偏差已内置）：
- 授权页：GET https://openapi.zhihu.com/authorize?redirect_uri=&app_id=&response_type=code
- 回调参数实测名为 authorization_code（兼容 code）；回调不返 state。
- 换 token：POST https://openapi.zhihu.com/access_token
    form: app_id, app_key, grant_type=authorization_code, redirect_uri, code
    resp: {access_token, token_type, expires_in}（或 code:20000 表成功）
- 取用户：GET https://openapi.zhihu.com/user  Header: Authorization: Bearer <access_token>
    resp: {uid, hash_id, fullname, avatar_path, ...}  uid 需无损按字符串处理

安全：app_key / OAuth access_token 只留后端；浏览器只拿应用自己的随机会话标识。
凭证通过环境变量注入（开发期拿不到赛事 App Key 时走 Mock，联调代码照常可跑）：
    ZHIHU_OAUTH_APP_ID / ZHIHU_OAUTH_APP_KEY / ZHIHU_OAUTH_REDIRECT_URI
    ZHIHU_OAUTH_MOCK=1  → 跳过真实知乎，直接发一个假授权码联调整条链路
"""
import os
import time
import json
import secrets
import logging
import urllib.parse

import httpx
from dotenv import load_dotenv

# 本模块在 main.py 里先于 load_dotenv() 被 import，若不在这里自行加载，
# 模块级读取会永远拿到空值（表现为 .env 配了 App ID 仍是 mock）。
load_dotenv(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env"))

log = logging.getLogger("zhiyi")

APP_ID = os.getenv("ZHIHU_OAUTH_APP_ID", "").strip()
APP_KEY = os.getenv("ZHIHU_OAUTH_APP_KEY", "").strip()
REDIRECT_URI = os.getenv("ZHIHU_OAUTH_REDIRECT_URI", "http://127.0.0.1:8801/api/auth/zhihu/callback").strip()
MOCK = os.getenv("ZHIHU_OAUTH_MOCK", "").strip() == "1" or not (APP_ID and APP_KEY)

AUTHORIZE_URL = "https://openapi.zhihu.com/authorize"
TOKEN_URL = "https://openapi.zhihu.com/access_token"
USER_URL = "https://openapi.zhihu.com/user"

_TIMEOUT = httpx.Timeout(10.0, connect=5.0)

# ---- state 存储（防 CSRF；回调不返 state，用 cookie 关联，见 main 路由）----
# state -> 创建时间；10 分钟过期
_states: dict = {}
_STATE_TTL = 600


def is_mock() -> bool:
    return MOCK


def new_state() -> str:
    s = secrets.token_urlsafe(24)
    _roll_states()
    _states[s] = time.time()
    return s


def check_state(s: str) -> bool:
    _roll_states()
    return bool(s) and _states.pop(s, None) is not None


def _roll_states():
    now = time.time()
    for k in [k for k, t in _states.items() if now - t > _STATE_TTL]:
        _states.pop(k, None)


def authorize_url(state: str) -> str:
    """构造知乎授权页地址。MOCK 模式返回本地回调直连（带假授权码）。"""
    if MOCK:
        # 直接回到回调，带一个假 authorization_code，联调整条链路
        q = urllib.parse.urlencode({"authorization_code": "MOCK_CODE_" + state[:8], "state": state})
        return REDIRECT_URI + ("&" if "?" in REDIRECT_URI else "?") + q
    q = urllib.parse.urlencode({
        "redirect_uri": REDIRECT_URI,
        "app_id": APP_ID,
        "response_type": "code",
        "state": state,     # 知乎实测不回传，但仍按规范发出
    })
    return f"{AUTHORIZE_URL}?{q}"


def exchange_token(code: str) -> dict | None:
    """用授权码换取用户 OAuth access_token。失败返回 None。"""
    if MOCK:
        return {"access_token": "MOCK_TOKEN_" + (code or "x")[-6:],
                "token_type": "Bearer", "expires_in": 3600}
    if not code:
        return None
    try:
        with httpx.Client(timeout=_TIMEOUT) as cli:
            r = cli.post(TOKEN_URL, data={
                "app_id": APP_ID, "app_key": APP_KEY,
                "grant_type": "authorization_code",
                "redirect_uri": REDIRECT_URI, "code": code,
            }, headers={"Content-Type": "application/x-www-form-urlencoded"})
        if r.status_code != 200:
            log.warning("zhihu oauth token http=%s", r.status_code)
            return None
        data = r.json()
    except Exception as e:
        log.warning("zhihu oauth token failed: %s", e)
        return None
    # 成功优先看 access_token 是否存在；code:20000 也算成功
    if data.get("access_token"):
        return {"access_token": data["access_token"],
                "token_type": data.get("token_type", "Bearer"),
                "expires_in": int(data.get("expires_in", 3600))}
    log.warning("zhihu oauth token no access_token: %s", json.dumps(data)[:200])
    return None


def fetch_user(access_token: str) -> dict | None:
    """用 OAuth access_token 拉取授权用户基础信息。uid 以字符串无损保存。"""
    if MOCK:
        suffix = (access_token or "0")[-4:]
        return {"uid": "900000000000" + suffix, "hash_id": "mock_" + suffix,
                "fullname": "知乎用户" + suffix, "avatar_path": "",
                "headline": "（演示）通过知乎账号登录", "gender": "unknown"}
    if not access_token:
        return None
    try:
        with httpx.Client(timeout=_TIMEOUT) as cli:
            # 无损解析 uid：先拿原始文本，把 uid 用字符串接住
            r = cli.get(USER_URL, headers={"Authorization": "Bearer " + access_token})
        if r.status_code != 200:
            log.warning("zhihu oauth user http=%s", r.status_code)
            return None
        raw = r.text
    except Exception as e:
        log.warning("zhihu oauth user failed: %s", e)
        return None
    user = _parse_user_lossless(raw)
    if not user:
        return None
    # 业务校验：用户存在才建会话
    if user.get("code") == 404 or not (user.get("hash_id") or user.get("uid")):
        log.warning("zhihu oauth user invalid: %s", raw[:200])
        return None
    return user


def _parse_user_lossless(raw: str) -> dict | None:
    """把 uid 当字符串无损解析，避免 JS/Python 大整数精度丢失。"""
    import re
    if not raw:
        return None
    try:
        # 把 "uid": 969570047710216200 的数字值包成字符串再解析
        patched = re.sub(r'("uid"\s*:\s*)(\d+)', r'\1"\2"', raw)
        return json.loads(patched)
    except Exception:
        try:
            return json.loads(raw)
        except Exception:
            return None


# ---- 应用会话（浏览器只持有应用自己的随机标识，OAuth token 留后端）----
# sid -> {hash_id, uid, fullname, oauth_token, oauth_exp, nickname}
_sessions: dict = {}
_token_sessions: dict = {}
_SESSION_TTL = 30 * 24 * 3600


def create_session(user: dict, oauth: dict, nickname: str) -> str:
    sid = secrets.token_urlsafe(32)
    _sessions[sid] = {
        "hash_id": str(user.get("hash_id") or ""),
        "uid": str(user.get("uid") or ""),
        "fullname": user.get("fullname") or "",
        "avatar": user.get("avatar_path") or "",
        "nickname": nickname,
        "oauth_token": oauth.get("access_token") or "",
        "oauth_exp": int(time.time()) + int(oauth.get("expires_in", 3600)),
        "created": int(time.time()),
    }
    return sid


def bind_app_token(app_token: str, sid: str):
    """把观潮应用 token 与知乎 OAuth 会话绑定。

    不把 OAuth token 发给前端；接口只凭应用 token 反查后端会话。
    """
    if app_token and sid:
        _token_sessions[app_token] = sid


def get_session_by_app_token(app_token: str) -> dict | None:
    if not app_token:
        return None
    sid = _token_sessions.get(app_token)
    if not sid:
        return None
    return get_session(sid)


def drop_app_token(app_token: str):
    _token_sessions.pop(app_token, None)


def get_session(sid: str) -> dict | None:
    s = _sessions.get(sid)
    if not s:
        return None
    if time.time() - s["created"] > _SESSION_TTL:
        _sessions.pop(sid, None)
        return None
    return s


def drop_session(sid: str):
    _sessions.pop(sid, None)
