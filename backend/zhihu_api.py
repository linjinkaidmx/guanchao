# -*- coding: utf-8 -*-
"""观潮 · 知乎数据开放平台接入层（官方 zhihu-cli 版）。

设计原则（S3 黑客松修正版方案）：
- 底层统一通过 **官方 zhihu-cli 二进制 subprocess** 调用，鉴权走 Access Secret
  （存于系统密钥链，或 env ZHIHU_ACCESS_SECRET）。不再直连臆想的 HTTP 端点。
- 全部函数「fail-open」：CLI 不可用 / 调用失败 / 当日额度用完 → 返回 None/[]，
  由调用方降级到 service.py 既有的 site: 限定搜索链路，产品永远可用。
- 进程内每日配额闸门：软顶防止测试期误烧；跨天自动重置。
- CLI 路径：env ZHIHU_CLI_PATH，缺省时按常见安装位置探测。

接入的能力（对齐修正版方案）：
  search(zhihu)      故事首选源
  web_search(global) 故事第二层兜底，可选 realtime/static 库
  hot_list           首页「今日知乎热议」点缀
  direct_answer      补充真实讨论帖链接，绝不冒充自己讲解
  question_answers   某问题下真实回答摘要，做多观点对照
  user_contents      我的页：当前 OAuth 用户的公开创作列表（标题/摘要/链接）
  knowledge_search   带出处的检索增强（个人知识库 RAG）
  quota_remote       查询赛事账号当日真实剩余额度（运维/路演）
"""
import os
import re
import json
import time
import uuid
import html as _html
import shutil
import logging
import subprocess
import datetime as _dt
import urllib.parse
import urllib.request
import hashlib

log = logging.getLogger("zhiyi")

# ---------------------------------------------------------------- CLI 定位
def _detect_cli() -> str:
    # 1) 显式环境变量优先
    p = os.getenv("ZHIHU_CLI_PATH", "").strip().strip('"')
    if p and os.path.isfile(p):
        return p
    # 2) PATH 中的 zhihu-cli
    for name in ("zhihu-cli", "zhihu-cli.exe"):
        found = shutil.which(name)
        if found:
            return found
    # 3) 常见用户目录安装位
    home = os.path.expanduser("~")
    for cand in (
        os.path.join(home, ".box-agent-kanshan", "cli", "zhihu", "current", "zhihu-cli.exe"),
        os.path.join(home, ".box-agent-kanshan", "cli", "zhihu", "current", "zhihu-cli"),
        os.path.join(home, ".zhihu-cli", "zhihu-cli"),
    ):
        if os.path.isfile(cand):
            return cand
    return ""


ZHIHU_CLI = _detect_cli()
# 兼容老开关：仍读 ZHIHU_API_KEY / ZHIHU_ACCESS_SECRET 作为「是否启用」的提示，
# 但真正的鉴权由 CLI 自己从密钥链 / 环境变量读取，这里只决定是否尝试调用。
_HAS_SECRET = bool(os.getenv("ZHIHU_ACCESS_SECRET", "").strip()
                   or os.getenv("ZHIHU_API_KEY", "").strip())
# CLI 存在即视为可用（密钥链里可能已配好 Access Secret，无需 env）
ZHIHU_ENABLED = bool(ZHIHU_CLI)

# 每日配额（软顶；真实硬额度以 quota_remote() 为准）
# 知乎搜索的真实账号额度只有 10 次，别再用 800 的假上限。
QUOTA = {
    "search": int(os.getenv("ZHIHU_QUOTA_SEARCH", "10")),
    "global_search": int(os.getenv("ZHIHU_QUOTA_GLOBAL_SEARCH", "10")),
    "web": int(os.getenv("ZHIHU_QUOTA_WEB", "500")),
    "hot": int(os.getenv("ZHIHU_QUOTA_HOT", "100")),
    "agent": int(os.getenv("ZHIHU_QUOTA_AGENT", "100")),
    "question": int(os.getenv("ZHIHU_QUOTA_QUESTION", "200")),
    "kb": int(os.getenv("ZHIHU_QUOTA_KB", "10")),
    "user": int(os.getenv("ZHIHU_QUOTA_USER", "100")),
    "tools": int(os.getenv("ZHIHU_QUOTA_TOOLS", "10")),
}

_usage: dict = {"date": "", "n": {}}

# 官方搜索失败后进入冷却，期间直接走网页兜底，避免反复撞 30001/30002。
_SEARCH_FALLBACK_UNTIL = 0.0
_SEARCH_FALLBACK_SECONDS = 1800


def _day() -> str:
    return _dt.date.today().isoformat()


def _roll():
    if _usage["date"] != _day():
        _usage["date"] = _day()
        _usage["n"] = {}


def quota_left(kind: str) -> int:
    _roll()
    return QUOTA.get(kind, 0) - _usage["n"].get(kind, 0)


def _spend(kind: str, n: int = 1) -> bool:
    _roll()
    if not ZHIHU_ENABLED:
        return False
    if quota_left(kind) < n:
        log.warning("zhihu cli quota exhausted: kind=%s used=%s cap=%s",
                    kind, _usage["n"].get(kind, 0), QUOTA.get(kind))
        return False
    _usage["n"][kind] = _usage["n"].get(kind, 0) + n
    return True


def quota_status() -> dict:
    """进程内软顶用量（运维/路演查看）。"""
    _roll()
    return {"enabled": ZHIHU_ENABLED, "cli": ZHIHU_CLI, "has_secret": _HAS_SECRET,
            "date": _usage["date"], "used": dict(_usage["n"]), "caps": dict(QUOTA)}


_REMOTE_QUOTA_CACHE = {"at": 0.0, "map": {}}


def _remote_quota_map(ttl: float = 300.0):
    """远端真实剩余额度，短缓存；失败返回空 dict，调用方回退本地软顶。"""
    now = time.time()
    if now - float(_REMOTE_QUOTA_CACHE.get("at") or 0) < ttl:
        return _REMOTE_QUOTA_CACHE.get("map") or {}
    data = quota_remote()
    out = {}
    if isinstance(data, list):
        for it in data:
            if not isinstance(it, dict):
                continue
            api = str(it.get("APIID") or "").strip()
            if not api:
                continue
            try:
                out[api] = int(it.get("RemainingQuota") or 0)
            except Exception:
                pass
    elif isinstance(data, dict):
        for k, v in data.items():
            try:
                out[str(k)] = int(v or 0)
            except Exception:
                pass
    if out:
        _REMOTE_QUOTA_CACHE["at"] = now
        _REMOTE_QUOTA_CACHE["map"] = out
    return out


def remote_quota_left(kind: str) -> int:
    """优先读赛事账号真实剩余额度；读不到再用本地软顶。"""
    api = {"search": "zhihu_search", "global_search": "global_search",
           "hot": "hot_list", "question": "question_discovery",
           "kb": "knowledge"}.get(str(kind or ""))
    if api:
        remote = _remote_quota_map()
        if api in remote:
            return max(0, int(remote.get(api) or 0))
    return quota_left(kind)


# ---------------------------------------------------------------- CLI 调用收敛点
_CLI_TIMEOUT = float(os.getenv("ZHIHU_CLI_TIMEOUT", "15"))


def _run(kind: str, args: list, timeout: float | None = None) -> dict | None:
    """统一 CLI 调用入口。kind 用于配额记账；失败一律返回 None（fail-open）。

    返回 CLI 的 JSON（已 parse）。CLI 约定：
      - 业务数据命令：{"Code":0,"Message":"success","Data":{...}}
      - 失败 / 限流 / 鉴权失败：非 0 Code 或进程非 0 退出 → None。
    """
    if not _spend(kind):
        return None
    if not ZHIHU_CLI:
        return None
    cmd = [ZHIHU_CLI] + args
    try:
        proc = subprocess.run(
            cmd, capture_output=True, text=True, encoding="utf-8",
            timeout=timeout or _CLI_TIMEOUT,
        )
    except subprocess.TimeoutExpired:
        log.warning("zhihu cli timeout: %s", " ".join(args[:2]))
        return None
    except Exception as e:
        log.warning("zhihu cli spawn failed: %s", e)
        return None
    out = (proc.stdout or "").strip()
    if not out:
        if proc.returncode != 0:
            log.warning("zhihu cli rc=%s err=%s", proc.returncode, (proc.stderr or "")[:200])
        return None
    try:
        data = json.loads(out)
    except Exception:
        # 部分命令可能输出多行；取最后一个 JSON 对象
        for line in reversed(out.splitlines()):
            line = line.strip()
            if line.startswith("{"):
                try:
                    data = json.loads(line)
                    break
                except Exception:
                    continue
        else:
            log.warning("zhihu cli non-json output: %s", out[:200])
            return None
    # 业务 Code 检查（搜索/热榜/问题等走 Code 字段；直答走 OpenAI 格式另处理）
    if isinstance(data, dict) and "Code" in data and data.get("Code") not in (0, 20000):
        log.warning("zhihu cli biz-code=%s msg=%s", data.get("Code"), data.get("Message"))
        return None
    return data


def _items(data: dict | None) -> list:
    if not data:
        return []
    d = data.get("Data") if isinstance(data.get("Data"), dict) else data
    if isinstance(d, dict):
        return d.get("Items") or d.get("items") or []
    if isinstance(d, list):
        return d
    return []


# ---------------------------------------------------------------- 各能力封装

def _web_search_fallback(query: str, limit: int) -> list:
    """官方搜索不可用时的网页兜底；不调用 zhihu-cli。"""
    try:
        import web_fallback
        rows = web_fallback.search_zhihu_web(query, limit=limit) or []
        return rows
    except Exception:
        log.exception("zhihu web fallback failed")
        return []


def search(query: str, limit: int = 5, sort_by: str = "") -> list | None:
    """知乎搜索（故事首选源）。返回 [{title,url,snippet,author,platform:'知乎'}]；
    官方接口不可用/额度用完时自动走 360/Bing 网页兜底，不调用 CLI。

    sort_by 传空时走原来的 zhihu-cli；传 votes/comments/newest/oldest
    或官方 SortBy 表达式时走 HTTP，支持按赞同数/评论数/时间筛选排序。
    """
    global _SEARCH_FALLBACK_UNTIL
    q = (query or "").strip()[:80]
    if not q:
        return None
    n = max(1, min(limit, 10))

    # 官方额度刚失败过，直接走网页兜底，别反复撞配额。
    if time.time() < _SEARCH_FALLBACK_UNTIL:
        return _web_search_fallback(q, n)

    sort = _normalize_search_sort(sort_by)
    if sort:
        rows = _search_http(q, n, sort)
    else:
        data = _run("search", ["search", "zhihu", "--query", q, "--count", str(n)])
        rows = _map_search_items(data, n) if data is not None else None

    if rows:
        return rows
    # 官方失败/空结果：进入冷却并换公开网页搜索，保证产品还能找到原帖。
    _SEARCH_FALLBACK_UNTIL = time.time() + _SEARCH_FALLBACK_SECONDS
    return _web_search_fallback(q, n)


_SEARCH_SORTS = {
    "votes": "VoteUpCount:desc", "vote": "VoteUpCount:desc",
    "comments": "CommentCount:desc", "comment": "CommentCount:desc",
    "newest": "CreateTime:desc", "latest": "CreateTime:desc",
    "oldest": "CreateTime:asc",
}
_SEARCH_SORT_FIELDS = ("CommentCount", "VoteUpCount", "EditTime", "CreateTime")


def _normalize_search_sort(sort_by: str) -> str:
    """把排序别名收敛成官方 SortBy；不合法返回空串（回退原搜索）。"""
    raw = (sort_by or "").strip()
    if not raw:
        return ""
    low = raw.lower()
    if low in _SEARCH_SORTS:
        return _SEARCH_SORTS[low]
    parts = raw.split(":")
    if len(parts) >= 2 and parts[0] in _SEARCH_SORT_FIELDS:
        if parts[1].lower() in ("asc", "desc", "none"):
            return raw
    return ""


def _search_http(query: str, count: int, sort_by: str) -> list | None:
    """带排序的知乎搜索：只在明确要排序时使用，普通搜索仍走 CLI。"""
    if not _spend("search"):
        return None
    secret = _http_secret()
    if not secret:
        log.warning("zhihu search: no access secret")
        return None
    params = urllib.parse.urlencode({"Query": query, "Count": count, "SortBy": sort_by})
    url = "https://developer.zhihu.com/api/v1/content/zhihu_search?" + params
    headers = {
        "Authorization": "Bearer " + secret,
        "X-Request-Timestamp": str(int(time.time())),
        "Content-Type": "application/json",
    }
    try:
        req = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(req, timeout=12) as r:
            raw = r.read().decode("utf-8", "replace")
        data = json.loads(raw)
    except Exception as e:
        log.warning("zhihu search http failed: %s", e)
        return None
    if not isinstance(data, dict) or data.get("Code") not in (0, None):
        log.warning("zhihu search http code=%s msg=%s",
                    data.get("Code") if isinstance(data, dict) else None,
                    data.get("Message") if isinstance(data, dict) else None)
        return None
    return _map_search_items(data, count, "zhihu_http")


def _map_search_items(data: dict, limit: int, via: str = "zhihu_cli") -> list:
    """把 CLI / HTTP 的搜索响应映射成观潮统一结构。"""
    out = []
    for it in _items(data)[:limit]:
        cid = str(it.get("ContentID") or it.get("content_id") or "")
        ctype = (it.get("ContentType") or "").lower()
        url = it.get("Url") or it.get("url") or _zhihu_url(ctype, cid)
        title = (it.get("Title") or "").strip()
        text = (it.get("ContentText") or it.get("Headline") or it.get("Summary") or "").strip()
        if not (title or text):
            continue
        out.append({
            "title": title,
            "url": url,
            "snippet": text[:500],
            "content": (it.get("ContentText") or "").strip(),   # 正文（站内阅读器用，可能被服务端截断）
            "author": (it.get("AuthorName") or it.get("AuthorSignature") or "").strip(),
            "author_avatar": (it.get("AuthorAvatar") or "").strip(),
            "vote_count": int(it.get("VoteUpCount") or 0),
            "comment_count": int(it.get("CommentCount") or 0),
            "comments": [{"content": (c.get("Content") or "").strip(),
                          "author": (c.get("AuthorName") or c.get("Author") or "").strip()}
                         for c in (it.get("CommentInfoList") or [])[:5] if (c.get("Content") or "").strip()],
            "authority_level": (it.get("AuthorityLevel") or "").strip(),
            "ranking_score": it.get("RankingScore") or 0,
            "platform": "知乎",
            "via": via,
        })
    return out


def _zhihu_url(ctype: str, cid: str) -> str:
    if not cid:
        return ""
    if ctype in ("article",):
        return f"https://zhuanlan.zhihu.com/p/{cid}"
    if ctype in ("answer",):
        return f"https://www.zhihu.com/answer/{cid}"
    if ctype in ("pin",):
        return f"https://www.zhihu.com/pin/{cid}"
    return f"https://www.zhihu.com/search?q={cid}"


def _plain_text(s: str) -> str:
    """去掉搜索高亮 <em> 等标签，保留可读摘要。"""
    return " ".join(re.sub(r"<[^>]+>", "", _html.unescape(str(s or ""))).split())


def _source_name(url: str) -> str:
    try:
        host = urllib.parse.urlsplit(url).netloc.lower()
    except Exception:
        host = ""
    if "zhihu.com" in host:
        return "知乎"
    return host or "全网"


def _global_cache_key(q: str, n: int, db: str, filter_expr: str) -> tuple:
    return (q, n, db, (filter_expr or "").strip())


_global_cache: dict = {}


def global_search(query: str, limit: int = 8, search_db: str = "all",
                  filter_expr: str = "") -> list | None:
    """全网搜索（官方 HTTP，带权威等级/作者/互动数）。

    与 `web_search` 的 CLI 版本相比，这个函数直接走
    GET /api/v1/content/global_search，能保留 AuthorityLevel、EditTime 等字段。
    失败返回 None，由上层回退到 CLI/360/Bing。
    """
    q = (query or "").strip()[:80]
    if not q:
        return None
    n = max(1, min(limit, 20))
    db = search_db if search_db in ("all", "realtime", "static") else "all"
    flt = (filter_expr or "").strip()[:200]
    key = _global_cache_key(q, n, db, flt)
    hit = _global_cache.get(key)
    if hit and time.time() - hit[0] < 600:
        return hit[1]
    if not _spend("global_search"):
        return None
    params = {"Query": q, "Count": n, "SearchDB": db}
    if flt:
        params["Filter"] = flt
    url = "https://developer.zhihu.com/api/v1/content/global_search?" + urllib.parse.urlencode(params)
    got = _tool_request("GET", url, timeout=20)
    if not got:
        return None
    out = []
    seen = set()
    for it in _items(got)[:n]:
        if not isinstance(it, dict):
            continue
        title = _plain_text(it.get("Title") or "")
        u = str(it.get("Url") or "").strip()
        if not (title and u) or u in seen:
            continue
        seen.add(u)
        ts = int(it.get("EditTime") or 0)
        date = ""
        if ts > 0:
            try:
                date = _dt.datetime.fromtimestamp(ts).strftime("%Y-%m-%d")
            except Exception:
                date = ""
        out.append({
            "title": title,
            "url": u,
            "snippet": _plain_text(it.get("ContentText") or "")[:500],
            "author": _plain_text(it.get("AuthorName") or ""),
            "content_type": str(it.get("ContentType") or "").strip().lower(),
            "authority_level": str(it.get("AuthorityLevel") or "").strip(),
            "vote_count": int(it.get("VoteUpCount") or 0),
            "comment_count": int(it.get("CommentCount") or 0),
            "date": date,
            "source": _source_name(u),
            "via": "zhihu_api_global",
        })
    _global_cache[key] = (time.time(), out)
    return out


def web_search(query: str, limit: int = 5, search_db: str = "all") -> list | None:
    """全网搜索（故事第二层兜底）。search_db: all|realtime|static。"""
    q = (query or "").strip()[:80]
    if not q:
        return None
    n = max(1, min(limit, 20))
    args = ["search", "global", "--query", q, "--count", str(n)]
    if search_db in ("realtime", "static"):
        args += ["--search-db", search_db]
    data = _run("web", args)
    if data is None:
        return None
    out = []
    for it in _items(data)[:limit]:
        url = it.get("Url") or it.get("url") or it.get("Link") or ""
        if not url:
            continue
        out.append({
            "title": (it.get("Title") or "").strip(),
            "url": url,
            "snippet": (it.get("ContentText") or it.get("Summary") or it.get("Snippet") or "").strip()[:500],
            "platform": (it.get("Source") or it.get("Site") or "").strip(),
            "via": "zhihu_cli_global",
        })
    return out


_hot_cache = None  # (ts, items, source)
_HOT_CACHE_TTL_OFFICIAL = 6 * 3600
_HOT_CACHE_TTL_FALLBACK = 30 * 60


def hot_list(limit: int = 10) -> list | None:
    """知乎热榜：官方额度可用时优先官方，否则走 codelife/tophub 站外兜底。

    缓存按来源区分：官方快照保留 6 小时，站外快照 30 分钟。
    官方额度为 0 时直接跳过，不再每次都撞一次限流。
    """
    global _hot_cache
    now = time.time()
    if _hot_cache:
        source = str(_hot_cache[2] if len(_hot_cache) > 2 else "official")
        ttl = _HOT_CACHE_TTL_OFFICIAL if source == "official" else _HOT_CACHE_TTL_FALLBACK
        if now - float(_hot_cache[0] or 0) < ttl:
            return (_hot_cache[1] or [])[:limit]

    n = max(1, min(int(limit or 10), 30))
    official = None
    try:
        if remote_quota_left("hot") > 0:
            data = _run("hot", ["hot", "--limit", str(n)])
            if data is not None:
                out = []
                for it in _items(data)[:n]:
                    title = (it.get("Title") or "").strip()
                    url = (it.get("Url") or "").strip()
                    if not (title and url):
                        continue
                    out.append({"title": title, "url": url,
                                "summary": (it.get("Summary") or "").strip()[:120],
                                "hot": it.get("Heat") or it.get("heat") or "",
                                "rank": len(out) + 1, "source": "official"})
                official = out or None
    except Exception:
        log.exception("official hot_list failed")
    if official:
        _hot_cache = (time.time(), official, "official")
        return official[:limit]

    try:
        import hot_fallback
        rows = hot_fallback.fetch_zhihu_hot(max(n, 20))
        if rows:
            source = str(rows[0].get("source") or "fallback")
            _hot_cache = (time.time(), rows, source)
            log.info("hot_list fallback source=%s items=%s", source, len(rows))
            return rows[:limit]
    except Exception:
        log.exception("hot_list fallback failed")

    if _hot_cache:
        return (_hot_cache[1] or [])[:limit]
    return []


def _http_secret() -> str:
    """知乎开放平台 Access Secret：环境变量优先，其次本机 zhihu-cli 的系统凭据。"""
    try:
        import zhihu_llm
        return (zhihu_llm._access_secret() or "").strip()
    except Exception:
        return (os.getenv("ZHIHU_ACCESS_SECRET", "") or "").strip()


def user_contents(oauth_token: str = "", content_type: str = "all", limit: int = 20,
                  offset: int = 0, sort_field: str = "ts", sort_order: str = "desc") -> dict | None:
    """知乎用户公开创作列表（标题/摘要/链接/互动数，不含正文）。

    这是「账号维度」接口，不是主题搜索：
      - 不传 oauth_token：查当前 Access Secret 对应账号；
      - 传 oauth_token：查该 OAuth 授权用户。
    失败/无额度返回 None，由调用方显示空态，不阻塞页面。
    """
    ct = (content_type or "all").strip().lower()
    if ct not in ("all", "answer", "article", "zvideo", "pin", "question"):
        ct = "all"
    n = max(1, min(int(limit or 20), 50))
    off = max(0, int(offset or 0))
    sf = sort_field if sort_field in ("like_count", "ts") else "ts"
    so = sort_order if sort_order in ("asc", "desc") else "desc"
    if not _spend("user"):
        return None
    secret = _http_secret()
    if not secret:
        log.warning("zhihu user contents: no access secret")
        return None
    params = urllib.parse.urlencode({
        "ContentType": ct, "Limit": n, "Offset": off,
        "SortField": sf, "SortOrder": so,
    })
    url = "https://developer.zhihu.com/api/v1/user/contents?" + params
    headers = {
        "Authorization": "Bearer " + secret,
        "X-Request-Timestamp": str(int(time.time())),
        "Content-Type": "application/json",
    }
    oauth = (oauth_token or "").strip()
    if oauth:
        headers["X-OAuth-Token"] = oauth
    try:
        req = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(req, timeout=12) as r:
            raw = r.read().decode("utf-8", "replace")
        data = json.loads(raw)
    except Exception as e:
        log.warning("zhihu user contents failed: %s", e)
        return None
    if not isinstance(data, dict):
        return None
    if data.get("Code") not in (0, None):
        log.warning("zhihu user contents code=%s msg=%s", data.get("Code"), data.get("Message"))
        return None
    d = data.get("Data") if isinstance(data.get("Data"), dict) else {}
    items = []
    for it in (d.get("Items") or d.get("items") or [])[:n]:
        if not isinstance(it, dict):
            continue
        items.append({
            "content_type": (it.get("ContentType") or "").strip().lower(),
            "url": (it.get("Url") or "").strip(),
            "created_at": it.get("CreatedAt") or 0,
            "like_count": it.get("LikeCount") or 0,
            "comment_count": it.get("CommentCount") or 0,
            "favorite_count": it.get("FavoriteCount") or 0,
            "title": (it.get("Title") or "").strip(),
            "summary": (it.get("Summary") or "").strip()[:240],
        })
    paging = d.get("Paging") if isinstance(d.get("Paging"), dict) else {}
    return {"items": items, "paging": paging}


# ---------------------------------------------------------------- 用户画像数据（关注/收藏/收藏夹）
# 官方文档：/api/v1/user/followees、/api/v1/user/collections、
# /api/v1/user/favlists、/api/v1/user/favlist_contents。
# 这四个接口与 user_contents 共用 Access Secret + X-OAuth-Token；
# 不传 OAuth 时只能查当前 Access Secret 所属账号，不能当成任意用户查询。

def _as_int(v, default: int = 0) -> int:
    try:
        return int(v or 0)
    except Exception:
        return default


def _paging_dict(d: dict | None) -> dict:
    p = d.get("Paging") if isinstance(d, dict) and isinstance(d.get("Paging"), dict) else {}
    return {
        "is_end": bool(p.get("IsEnd")),
        "next_offset": str(p.get("NextOffset") or ""),
        "totals": _as_int(p.get("Totals")),
    }


def _user_api_get(path: str, params: dict | None = None, oauth_token: str = "",
                  timeout: int = 12) -> dict | None:
    """调用知乎用户数据 API，返回 Data；失败/无额度返回 None。"""
    secret = _http_secret()
    if not secret:
        log.warning("zhihu user api: no access secret")
        return None
    if not _spend("user"):
        return None
    qs = urllib.parse.urlencode({k: v for k, v in (params or {}).items() if v is not None})
    url = "https://developer.zhihu.com" + path + ("?" + qs if qs else "")
    headers = {
        "Authorization": "Bearer " + secret,
        "X-Request-Timestamp": str(int(time.time())),
        "Content-Type": "application/json",
    }
    oauth = (oauth_token or "").strip()
    if oauth:
        headers["X-OAuth-Token"] = oauth
    try:
        req = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read().decode("utf-8", "replace")
        data = json.loads(raw)
    except Exception as e:
        log.warning("zhihu user api %s failed: %s", path, e)
        return None
    if not isinstance(data, dict):
        return None
    if data.get("Code") not in (0, None, 20000):
        log.warning("zhihu user api %s code=%s msg=%s", path, data.get("Code"), data.get("Message"))
        return None
    d = data.get("Data")
    return d if isinstance(d, dict) else {}


def user_followees(oauth_token: str = "", limit: int = 20, offset: int = 0) -> dict | None:
    """当前授权用户关注的人。返回 {items, paging}。"""
    n = max(1, min(int(limit or 20), 50))
    off = max(0, int(offset or 0))
    d = _user_api_get("/api/v1/user/followees",
                      {"Limit": n, "Offset": off}, oauth_token)
    if d is None:
        return None
    items = []
    for it in (d.get("Items") or [])[:n]:
        if not isinstance(it, dict):
            continue
        items.append({
            "fullname": (it.get("Fullname") or "").strip(),
            "url_token": str(it.get("UrlToken") or "").strip(),
            "url": (it.get("Url") or "").strip(),
            "avatar_url": (it.get("AvatarUrl") or "").strip(),
            "headline": (it.get("Headline") or "").strip(),
            "gender": _as_int(it.get("Gender")),
            "follower_count": _as_int(it.get("FollowerCount")),
        })
    return {"items": items, "paging": _paging_dict(d)}


def user_favlists(oauth_token: str = "", limit: int = 20) -> dict | None:
    """当前授权用户的公开收藏夹列表。返回 {items}（官方文档无分页）。"""
    n = max(1, min(int(limit or 20), 50))
    d = _user_api_get("/api/v1/user/favlists", {"Limit": n}, oauth_token)
    if d is None:
        return None
    items = []
    for it in (d.get("Items") or [])[:n]:
        if not isinstance(it, dict):
            continue
        items.append({
            "url_token": _as_int(it.get("UrlToken")),
            "url": (it.get("Url") or "").strip(),
            "title": (it.get("Title") or "").strip(),
            "description": (it.get("Description") or "").strip(),
            "is_public": bool(it.get("IsPublic")),
        })
    return {"items": items}


def _map_collection_items(raw_items, limit: int) -> list:
    items = []
    for it in (raw_items or [])[:limit]:
        if not isinstance(it, dict):
            continue
        favlists = []
        for f in (it.get("Favlists") or []):
            if not isinstance(f, dict):
                continue
            favlists.append({
                "url_token": _as_int(f.get("UrlToken")),
                "title": (f.get("Title") or "").strip(),
                "url": (f.get("Url") or "").strip(),
            })
        author = it.get("Author")
        author_out = None
        if isinstance(author, dict):
            author_out = {
                "name": (author.get("Name") or "").strip(),
                "url_token": str(author.get("UrlToken") or "").strip(),
                "url": (author.get("Url") or "").strip(),
                "gender": _as_int(author.get("Gender")),
                "headline": (author.get("Headline") or "").strip(),
            }
        items.append({
            "content_type": (it.get("ContentType") or "").strip().lower(),
            "url": (it.get("Url") or "").strip(),
            "created_at": it.get("CreatedAt") or 0,
            "fav_time": it.get("FavTime") or 0,
            "like_count": it.get("LikeCount") or 0,
            "comment_count": it.get("CommentCount") or 0,
            "favorite_count": it.get("FavoriteCount") or 0,
            "title": (it.get("Title") or "").strip(),
            "summary": (it.get("Summary") or "").strip()[:300],
            "favlists": favlists,
            "author": author_out,
        })
    return items


def user_collections(oauth_token: str = "", limit: int = 20) -> dict | None:
    """当前授权用户的近期收藏。官方文档无分页，不等于完整收藏历史。返回 {items}。"""
    n = max(1, min(int(limit or 20), 50))
    d = _user_api_get("/api/v1/user/collections", {"Limit": n}, oauth_token)
    if d is None:
        return None
    return {"items": _map_collection_items(d.get("Items") or [], n)}


def user_favlist_contents(favlist_url_token: int, oauth_token: str = "",
                          limit: int = 20, offset: int = 0) -> dict | None:
    """指定收藏夹中的公开内容。favlist_url_token 必须是正整数。"""
    try:
        token = int(favlist_url_token or 0)
    except Exception:
        return None
    if token <= 0:
        return None
    n = max(1, min(int(limit or 20), 50))
    off = max(0, int(offset or 0))
    d = _user_api_get("/api/v1/user/favlist_contents",
                      {"FavlistUrlToken": token, "Limit": n, "Offset": off},
                      oauth_token)
    if d is None:
        return None
    return {"items": _map_collection_items(d.get("Items") or [], n),
            "paging": _paging_dict(d)}


_user_snapshot_cache: dict = {}


def user_profile_snapshot(oauth_token: str = "", contents_limit: int = 20,
                          followees_limit: int = 20, favlists_limit: int = 20,
                          collections_limit: int = 20) -> dict:
    """一次拉齐画像需要的用户公开数据；单节失败不影响其他节。

    同一授权用户 10 分钟内复用结果，避免「我的」页反复刷新烧掉用户数据额度。
    """
    key = (hashlib.sha256((oauth_token or "").encode("utf-8")).hexdigest()[:32],
           int(contents_limit), int(followees_limit), int(favlists_limit), int(collections_limit))
    hit = _user_snapshot_cache.get(key)
    if hit and time.time() - hit[0] < 600:
        return hit[1]
    sections = {}
    calls = [
        ("contents", lambda: user_contents(oauth_token=oauth_token, limit=contents_limit)),
        ("followees", lambda: user_followees(oauth_token=oauth_token, limit=followees_limit)),
        ("favlists", lambda: user_favlists(oauth_token=oauth_token, limit=favlists_limit)),
        ("collections", lambda: user_collections(oauth_token=oauth_token, limit=collections_limit)),
    ]
    ok_count = 0
    for name, fn in calls:
        try:
            data = fn()
        except Exception:
            log.exception("zhihu profile section failed: %s", name)
            data = None
        if data is None:
            sections[name] = {"ok": False, "items": []}
        else:
            sections[name] = {"ok": True, **data}
            ok_count += 1
    result = {"ok": ok_count > 0, "sections": sections,
              "fetched_at": int(time.time()),
              "note": "仅包含用户授权范围内的知乎公开数据；收藏为近期收藏，不等于完整历史"}
    if result["ok"]:
        _user_snapshot_cache[key] = (time.time(), result)
    return result




# ---------------------------------------------------------------- PDF / PPT 小工具
# PDF 解析与 PPT 生成共用知乎开放平台「小工具」额度：普通用户每天 10 次，
# 只在成功创建任务时本地扣一次；查询状态不扣。上传 PDF 不扣额度。

def _tool_headers() -> dict:
    secret = _http_secret()
    if not secret:
        return {}
    return {
        "Authorization": "Bearer " + secret,
        "X-Request-Timestamp": str(int(time.time())),
        "Content-Type": "application/json",
        "Accept": "application/json",
    }


def _tool_request(method: str, url: str, payload: dict | None = None,
                  timeout: int = 60) -> dict | None:
    headers = _tool_headers()
    if not headers:
        log.warning("zhihu tool: no access secret")
        return None
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    try:
        req = urllib.request.Request(url, data=data, headers=headers, method=method.upper())
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read().decode("utf-8", "replace")
        got = json.loads(raw)
    except Exception as e:
        log.warning("zhihu tool request failed %s %s: %s", method, url, e)
        return None
    if not isinstance(got, dict):
        return None
    if got.get("Code") not in (0, None):
        log.warning("zhihu tool code=%s msg=%s", got.get("Code"), got.get("Message"))
        return None
    return got


def pdf_upload(file_bytes: bytes, filename: str = "material.pdf") -> str:
    """上传 PDF 到知乎文件资源接口，返回 file_id；不消耗小工具额度。"""
    if not file_bytes:
        return ""
    if len(file_bytes) > 100 * 1024 * 1024:
        log.warning("zhihu pdf too large: %s bytes", len(file_bytes))
        return ""
    secret = _http_secret()
    if not secret:
        log.warning("zhihu pdf upload: no access secret")
        return ""
    boundary = "----tongzhou" + uuid.uuid4().hex
    safe_name = os.path.basename(filename or "material.pdf").replace('"', "_").replace("\r", "").replace("\n", "")[:120]
    if not safe_name.lower().endswith(".pdf"):
        safe_name += ".pdf"
    body = bytearray()
    body.extend(("--%s\r\n" % boundary).encode("utf-8"))
    body.extend(('Content-Disposition: form-data; name="file"; filename="%s"\r\n' % safe_name).encode("utf-8"))
    body.extend(b"Content-Type: application/pdf\r\n\r\n")
    body.extend(file_bytes)
    body.extend(("\r\n--%s--\r\n" % boundary).encode("utf-8"))
    headers = {
        "Authorization": "Bearer " + secret,
        "X-Request-Timestamp": str(int(time.time())),
        "Content-Type": "multipart/form-data; boundary=" + boundary,
        "Accept": "application/json",
    }
    try:
        req = urllib.request.Request("https://developer.zhihu.com/resources/v1/files",
                                     data=bytes(body), headers=headers, method="POST")
        with urllib.request.urlopen(req, timeout=90) as r:
            raw = r.read().decode("utf-8", "replace")
        got = json.loads(raw)
    except Exception as e:
        log.warning("zhihu pdf upload failed: %s", e)
        return ""
    if not isinstance(got, dict) or got.get("Code") not in (0, None):
        return ""
    return str(((got.get("Data") or {}).get("file_id") or "")).strip()


def pdf_create_task(file_id: str) -> str:
    """用 file_id 创建 PDF 解析任务，返回 task_id。"""
    fid = (file_id or "").strip()
    if not fid or not _spend("tools"):
        return ""
    got = _tool_request("POST", "https://developer.zhihu.com/api/v1/pdf-parse/tasks",
                        {"file_id": fid})
    if not got:
        return ""
    return str(((got.get("Data") or {}).get("task_id") or "")).strip()


def pdf_task(task_id: str) -> dict | None:
    """查询 PDF 解析任务状态。"""
    tid = (task_id or "").strip()
    if not tid:
        return None
    got = _tool_request("GET", "https://developer.zhihu.com/api/v1/pdf-parse/tasks/" + urllib.parse.quote(tid))
    if not got:
        return None
    d = got.get("Data") if isinstance(got.get("Data"), dict) else {}
    return d or None


def pdf_read_result(url: str, summary: str = "", max_chars: int = 12000) -> dict:
    """下载解析结果 JSON，抽出按页文本；不把 Base64 图片塞进返回体。"""
    text_parts = []
    pages_count = 0
    if url:
        try:
            with urllib.request.urlopen(url, timeout=90) as r:
                raw = r.read().decode("utf-8", "replace")
            data = json.loads(raw)
            pages = data.get("pages") if isinstance(data, dict) else []
            pages_count = len(pages) if isinstance(pages, list) else 0
            for page in (pages or []):
                if not isinstance(page, dict):
                    continue
                for block in (page.get("blocks") or []):
                    if not isinstance(block, dict):
                        continue
                    typ = str(block.get("type") or "")
                    content = str(block.get("content") or "").strip()
                    if content and typ in ("title", "text", "formula"):
                        text_parts.append(content)
        except Exception as e:
            log.warning("zhihu pdf result download failed: %s", e)
    text = "\n".join(text_parts)
    return {"summary": (summary or "").strip()[:800], "text": text[:max_chars],
            "pages": pages_count, "chars": len(text)}


def pdf_parse_result(task_id: str, max_chars: int = 12000, task_data: dict | None = None) -> dict | None:
    """把已成功的 PDF 任务下载成可直接给模型读的摘要/正文。

    task_data 由调用方传入刚刚查询到的任务响应，避免再次请求状态接口
    紧挨着触发 30001 限流。
    """
    d = task_data if isinstance(task_data, dict) else pdf_task(task_id)
    if not d or str(d.get("task_status") or "") != "succeeded":
        return d
    result = d.get("result") if isinstance(d.get("result"), dict) else {}
    return pdf_read_result(str(result.get("url") or ""),
                           str(result.get("summary") or ""), max_chars=max_chars)


def _valid_ppt_url(url: str) -> bool:
    u = (url or "").strip()
    return bool(
        u.startswith("https://www.zhihu.com/answer/")
        or u.startswith("https://zhuanlan.zhihu.com/p/")
        or (u.startswith("https://www.zhihu.com/question/") and "/answer/" in u)
    )


def ppt_create_task(resource_url: str, num_pages: int = 12) -> str:
    """根据知乎回答/文章创建 PPT 任务，返回 task_id。"""
    url = (resource_url or "").strip()
    if not _valid_ppt_url(url) or not _spend("tools"):
        return ""
    try:
        pages = max(6, min(int(num_pages or 12), 21))
    except Exception:
        pages = 12
    got = _tool_request("POST", "https://developer.zhihu.com/api/v1/ppt-generation/tasks",
                        {"resource_url": url, "num_pages": pages})
    if not got:
        return ""
    return str(((got.get("Data") or {}).get("task_id") or "")).strip()


def ppt_task(task_id: str) -> dict | None:
    """查询 PPT 生成任务状态。"""
    tid = (task_id or "").strip()
    if not tid:
        return None
    got = _tool_request("GET", "https://developer.zhihu.com/api/v1/ppt-generation/tasks/" + urllib.parse.quote(tid))
    if not got:
        return None
    d = got.get("Data") if isinstance(got.get("Data"), dict) else {}
    return d or None


def direct_answer(question: str, model: str = "zhida-fast-1p5") -> dict | None:
    """直答 Agent（补充讨论来源）：返回 {answer, refs:[{title,url}]}。

    守红线：调用方只把 refs（真实讨论帖链接）用于补充阅读，
    绝不把 answer 文本冒充刘看山自己讲的故事 / 自己的观点。
    用非流式 json 输出，便于后端一次性解析。
    """
    q = (question or "").strip()[:160]
    if not q:
        return None
    data = _run("agent", ["answer", "--query", q, "--model", model, "--output", "json"],
                timeout=max(_CLI_TIMEOUT, 20))
    if data is None:
        return None
    # 直答走 OpenAI Chat Completions 风格：choices[0].message.content
    ans = ""
    try:
        ch = (data.get("choices") or [])
        if ch:
            ans = (ch[0].get("message") or {}).get("content") or ""
    except Exception:
        pass
    if not ans:
        ans = data.get("answer") or data.get("content") or ""
    refs = data.get("references") or data.get("refs") or data.get("search_results") or []
    norm_refs = []
    for r in (refs or [])[:3]:
        if isinstance(r, dict):
            u = r.get("url") or r.get("Url") or ""
            if u:
                norm_refs.append({"title": (r.get("title") or r.get("Title") or "").strip(), "url": u})
    if not ans and not norm_refs:
        return None
    return {"answer": (ans or "").strip()[:400], "refs": norm_refs}


def question_recommend(topic: str = "", count: int = 5) -> list | None:
    """问题推荐：topic 为空→按账号画像；给定→按主题。返回 [{title,url}]。"""
    n = max(1, min(count, 20))
    args = ["question", "recommend", "--count", str(n)]
    t = (topic or "").strip()
    if t:
        args += ["--query", t[:60]]
    data = _run("question", args)
    if data is None:
        return None
    out = []
    for it in _items(data)[:n]:
        title = (it.get("Title") or it.get("title") or "").strip()
        url = (it.get("Url") or it.get("url") or "").strip()
        if title and url:
            out.append({"title": title, "url": url})
    return out


_question_answers_cache: dict = {}


def question_answers(question_url: str, limit: int = 10) -> list | None:
    """某问题下回答摘要（多观点对照）。返回 [{summary,url,author}]。
    注意：Summary 是服务端摘要，不是 AI 摘要、也不是回答全文。"""
    u = (question_url or "").strip()
    if not u:
        return None
    n = max(1, min(limit, 50))
    key = (u, n)
    hit = _question_answers_cache.get(key)
    if hit and time.time() - hit[0] < 600:
        return hit[1]
    data = _run("question", ["question", "answers", "--question-url", u, "--limit", str(n)])
    if data is None:
        return None
    out = []
    for it in _items(data)[:n]:
        summ = _plain_text(it.get("Summary") or it.get("summary") or "").replace("[图片]", "").strip()
        au = (it.get("AuthorName") or it.get("Author") or "").strip()
        url = (it.get("Url") or it.get("url") or "").strip()
        if summ:
            out.append({"summary": summ[:300], "url": url, "author": au})
    _question_answers_cache[key] = (time.time(), out)
    return out


def _kb_int(v) -> int:
    try:
        return int(v or 0)
    except Exception:
        return 0


def _kb_data(data: dict | None) -> dict:
    if not isinstance(data, dict):
        return {}
    d = data.get("Data")
    return d if isinstance(d, dict) else {}


def knowledge_bases(scope: str = "all") -> list | None:
    """列出当前 Access Secret 账号创建/订阅的知识库。返回 [] 表示没有可用库，None 表示调用失败。"""
    sc = (scope or "all").strip().lower()
    if sc not in ("all", "created", "subscribed"):
        sc = "all"
    data = _run("kb", ["knowledge", "bases", "--scope", sc], timeout=max(_CLI_TIMEOUT, 12))
    if data is None:
        return None
    out = []
    for it in _items(data):
        if not isinstance(it, dict):
            continue
        bid = str(it.get("KnowledgeBaseID") or it.get("ID") or "").strip()
        if not bid:
            continue
        out.append({
            "id": bid,
            "name": str(it.get("Name") or "未命名知识库").strip(),
            "description": str(it.get("Description") or "").strip(),
            "relation": str(it.get("Relation") or "").strip(),
            "is_default": bool(it.get("IsDefault")),
            "visibility": str(it.get("Visibility") or "").strip(),
            "content_count": _kb_int(it.get("ContentCount")),
            "updated_at": _kb_int(it.get("UpdatedAt")),
        })
    return out


def knowledge_items(base_id: str, cursor: str = "", limit: int = 20) -> dict | None:
    """分页读取指定知识库的内容。返回 {items,total,has_more,next_cursor}；失败 None。"""
    bid = (base_id or "").strip()
    if not bid:
        return None
    n = max(1, min(int(limit or 20), 20))
    args = ["knowledge", "items", "--base-id", bid, "--limit", str(n)]
    if (cursor or "").strip():
        args += ["--cursor", str(cursor).strip()]
    data = _run("kb", args, timeout=max(_CLI_TIMEOUT, 15))
    if data is None:
        return None
    d = _kb_data(data)
    items = []
    for it in _items(data):
        if not isinstance(it, dict):
            continue
        items.append({
            "id": str(it.get("RecallContentID") or "").strip(),
            "content_type": str(it.get("ContentType") or "unknown").strip(),
            "title": str(it.get("Title") or "未命名资料").strip(),
            "abstract": str(it.get("Abstract") or "").strip(),
            "created_at": _kb_int(it.get("CreatedAt")),
            "updated_at": _kb_int(it.get("UpdatedAt")),
            "url": str(it.get("OriginUrl") or "").strip(),
        })
    total = _kb_int(d.get("Total"))
    if not total:
        total = len(items)
    return {
        "items": items,
        "total": total,
        "has_more": bool(d.get("HasMore")),
        "next_cursor": str(d.get("NextCursor") or "").strip(),
    }


def knowledge_upload(file_path: str, base_id: str = "", timeout: float = 220) -> dict | None:
    """上传单个本地文件并同步解析/挂载。文件路径必须由调用方落盘后传入；失败/超时 None。"""
    p = (file_path or "").strip()
    if not p or not os.path.isfile(p):
        return None
    args = ["knowledge", "upload", "--file", p]
    bid = (base_id or "").strip()
    if bid:
        args += ["--base-id", bid]
    data = _run("kb", args, timeout=timeout)
    if data is None:
        return None
    d = _kb_data(data)
    return {
        "base_id": str(d.get("KnowledgeBaseID") or bid).strip(),
        "recall_content_id": str(d.get("RecallContentID") or "").strip(),
        "file_name": str(d.get("FileName") or os.path.basename(p)).strip(),
        "file_size": _kb_int(d.get("FileSize")),
        "title": str(d.get("Title") or "").strip(),
        "abstract": str(d.get("Abstract") or "").strip(),
        "url": str(d.get("OriginUrl") or "").strip(),
    }


def knowledge_search(query: str, scope: str = "personal", limit: int = 5,
                     base_ids: list | None = None, scopes: list | None = None) -> list | None:
    """知识库 RAG 检索（带出处的片段）。返回 [{text,title,url,base}]；无则 []，失败 None。"""
    q = (query or "").strip()[:160]
    if not q:
        return None
    n = max(1, min(int(limit or 5), 10))
    ids = [str(x).strip() for x in (base_ids or []) if str(x).strip()][:5]
    sc = [str(x).strip() for x in (scopes or []) if str(x).strip()]
    if not sc and not ids:
        sc = [(scope or "personal").strip() or "personal"]
    sc = [x for x in sc if x in ("personal", "subscription", "public")][:3]
    args = ["knowledge", "search", "--query", q, "--limit", str(n)]
    for bid in ids:
        args += ["--base-id", bid]
    for s in sc:
        args += ["--scope", s]
    data = _run("kb", args, timeout=max(_CLI_TIMEOUT, 12))
    if data is None:
        return None
    out = []
    for it in _items(data):
        if not isinstance(it, dict):
            continue
        raw = it.get("Content")
        if isinstance(raw, list):
            text = "\n".join(str(x).strip() for x in raw if str(x).strip())
        else:
            text = str(raw or it.get("Text") or it.get("Snippet") or "").strip()
        if not text:
            continue
        out.append({
            "text": text[:1200],
            "title": str(it.get("DocName") or it.get("Title") or "").strip(),
            "url": str(it.get("OriginUrl") or it.get("Url") or "").strip(),
            "base": str(it.get("KnowledgeBaseID") or it.get("BaseName") or "").strip(),
        })
    return out


# 兼容旧调用名（service.py 里若已 import knowledge_query，保留一层转发，改为 RAG 语义）
def knowledge_query(question: str) -> str | None:
    """[兼容旧名] 现改为知识库检索增强：返回拼接后的带出处文本或 None。"""
    rows = knowledge_search(question, scope="personal", limit=3)
    if not rows:
        return None
    parts = []
    for r in rows:
        src = r.get("title") or r.get("base") or "知识库"
        parts.append(f"【{src}】{r['text']}")
    return "\n".join(parts)[:600] if parts else None


def quota_remote() -> dict | None:
    """查询赛事账号当日真实剩余额度（运维/路演；本调用不消耗业务额度）。"""
    if not ZHIHU_CLI:
        return None
    try:
        proc = subprocess.run([ZHIHU_CLI, "quota"], capture_output=True, text=True,
                              encoding="utf-8", timeout=12)
        out = (proc.stdout or "").strip()
        if not out:
            return None
        data = json.loads(out)
        return data.get("Data") if isinstance(data, dict) and "Data" in data else data
    except Exception as e:
        log.warning("zhihu cli quota failed: %s", e)
        return None
