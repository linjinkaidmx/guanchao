# -*- coding: utf-8 -*-
"""知乎直答适配层。

优先走官方 HTTP 接口（需要环境变量 ZHIHU_ACCESS_SECRET）：
    POST https://developer.zhihu.com/v1/chat/completions
    model: zhida-fast-1p5 / zhida-thinking-1p5 / zhida-agent
注意：官方文档明确只有 zhida-fast-1p5 / zhida-thinking-1p5 支持 role/content
上下文传参；zhida-agent 是直答产品 Agent，不接 system 人设。需要刘看山
身份时不要用 agent 作为回答位。

没有显式 secret 时，回退到本机官方 zhihu-cli（Access Secret 存在系统钥匙串，
CLI 会自动读取）。两种方式都只暴露最终回答文本，不把密钥写进日志或文件。

这里只负责「文本对话」；不负责图片识别（方舟视觉位保持不变）。
"""
import json
import logging
import os
import shutil
import subprocess
import time
from typing import Iterable

try:
    import requests
except Exception:  # pragma: no cover - 运行环境没有 requests 时只走 CLI
    requests = None

log = logging.getLogger("zhiyi.zhihu_llm")

DEFAULT_MODEL = os.getenv("ZHIHU_LLM_MODEL", "zhida-fast-1p5").strip() or "zhida-fast-1p5"
BASE_URL = os.getenv("ZHIHU_ZHIDA_BASE", "https://developer.zhihu.com/v1").strip().rstrip("/")
ACCESS_SECRET = os.getenv("ZHIHU_ACCESS_SECRET", "").strip()
CREDENTIAL_TARGET = os.getenv("ZHIHU_CREDENTIAL_TARGET", "zhihu-cli:access-secret").strip()
_secret_cache = None


def _keychain_secret() -> str:
    """从 Windows 凭据管理器读取 zhihu-cli 的 Access Secret。

    只读、只在进程内使用，不打印、不落盘。非 Windows 或读取失败返回空串。
    """
    global _secret_cache
    if _secret_cache is not None:
        return _secret_cache
    if os.name != "nt":
        _secret_cache = ""
        return _secret_cache
    try:
        import ctypes
        import ctypes.wintypes as w

        class CRED(ctypes.Structure):
            _fields_ = [
                ("Flags", w.DWORD), ("Type", w.DWORD), ("TargetName", w.LPWSTR),
                ("Comment", w.LPWSTR), ("LastWritten", w.FILETIME),
                ("CredentialBlobSize", w.DWORD),
                ("CredentialBlob", ctypes.POINTER(ctypes.c_byte)),
                ("Persist", w.DWORD), ("AttributeCount", w.DWORD),
                ("Attributes", ctypes.c_void_p), ("TargetAlias", w.LPWSTR),
                ("UserName", w.LPWSTR),
            ]

        adv = ctypes.windll.advapi32
        p = ctypes.POINTER(CRED)()
        if not adv.CredReadW(ctypes.c_wchar_p(CREDENTIAL_TARGET), 1, 0, ctypes.byref(p)):
            _secret_cache = ""
            return _secret_cache
        try:
            blob = p.contents.CredentialBlob
            size = int(p.contents.CredentialBlobSize)
            raw = ctypes.string_at(blob, size) if blob and size else b""
            _secret_cache = raw.decode("utf-8", "ignore").strip()
        finally:
            adv.CredFree(p)
    except Exception:
        _secret_cache = ""
    return _secret_cache


def _access_secret() -> str:
    return ACCESS_SECRET or _keychain_secret()


def _cli_path() -> str:
    p = os.getenv("ZHIHU_CLI_PATH", "").strip().strip('"')
    if p and os.path.isfile(p):
        return p
    for name in ("zhihu-cli", "zhihu-cli.exe"):
        found = shutil.which(name)
        if found:
            return found
    home = os.path.expanduser("~")
    for cand in (
        os.path.join(home, ".box-agent-kanshan", "cli", "zhihu", "current", "zhihu-cli.exe"),
        os.path.join(home, ".box-agent-kanshan", "cli", "zhihu", "current", "zhihu-cli"),
        os.path.join(home, ".zhihu-cli", "zhihu-cli"),
    ):
        if os.path.isfile(cand):
            return cand
    return ""


def available() -> bool:
    """有显式 secret、系统凭据或本机 CLI 任一可用即可。"""
    return bool(_access_secret() or _cli_path())


def _normalise_messages(messages) -> list[dict]:
    """把内部消息转成直答接口可接受的 role/content。

    直答接口只承诺 system/user/assistant；工具消息在内部是 role=tool，
    这里转成 user 文本，确保工具结果不会丢。
    """
    out = []
    for m in (messages or []):
        if not isinstance(m, dict):
            continue
        role = str(m.get("role") or "user").strip().lower()
        content = m.get("content")
        if isinstance(content, list):
            # 极少数旧调用会传多模态片段；文本对话只取文本部分
            content = "\n".join(
                str(x.get("text") or "") for x in content
                if isinstance(x, dict) and x.get("type") in ("text", "input_text")
            )
        text = str(content or "").strip()
        if not text:
            continue
        if role == "tool":
            out.append({"role": "user", "content": "【工具结果】\n" + text})
        elif role in ("system", "assistant", "user"):
            out.append({"role": role, "content": text})
        else:
            out.append({"role": "user", "content": text})
    if not out:
        out = [{"role": "user", "content": "你好"}]
    return out


def _query_from_messages(messages) -> str:
    """CLI 只接受一个 query，把 system/历史/工具结果拼成单段对话。"""
    system = []
    turns = []
    for m in _normalise_messages(messages):
        role = m["role"]
        text = m["content"]
        if role == "system":
            system.append(text)
        elif role == "assistant":
            turns.append("刘看山：" + text)
        elif role == "user":
            # tool 已经被归一化成带标记的 user
            turns.append(("用户：" if not text.startswith("【工具结果】") else "") + text)
    parts = []
    if system:
        parts.append("【角色设定与规则】\n" + "\n\n".join(system))
    if turns:
        parts.append("【对话与工具结果】\n" + "\n".join(turns))
    parts.append("请严格按上面的角色设定，直接输出刘看山这一轮的回复。不要复述设定，不要加“刘看山：”前缀。")
    return "\n\n".join(parts)


def _post_stream(messages, model: str, timeout: float) -> Iterable[str]:
    if requests is None:
        raise RuntimeError("requests 不可用，无法直连知乎直答接口")
    secret = _access_secret()
    if not secret:
        raise RuntimeError("未配置 ZHIHU_ACCESS_SECRET")
    headers = {
        "Authorization": "Bearer " + secret,
        "X-Request-Timestamp": str(int(time.time())),
        "Content-Type": "application/json",
    }
    payload = {"model": model, "messages": _normalise_messages(messages), "stream": True}
    resp = requests.post(BASE_URL + "/chat/completions", headers=headers, json=payload,
                         stream=True, timeout=(15, max(30, timeout)))
    if resp.status_code >= 400:
        raise RuntimeError("知乎直答 HTTP %s: %s" % (resp.status_code, resp.text[:300]))
    for line in resp.iter_lines(decode_unicode=True):
        if not line:
            continue
        line = line.strip()
        if line.startswith(":"):
            continue
        if line.startswith("data:"):
            line = line[5:].strip()
        if line == "[DONE]":
            break
        try:
            obj = json.loads(line)
        except Exception:
            continue
        if obj.get("error"):
            raise RuntimeError(str(obj["error"])[:300])
        choices = obj.get("choices") or []
        if not choices:
            continue
        delta = choices[0].get("delta") or {}
        piece = delta.get("content")
        if piece:
            yield str(piece)


def _text_from_response(obj: dict) -> str:
    choices = obj.get("choices") or []
    if choices:
        message = choices[0].get("message") or {}
        content = message.get("content")
        if content:
            return str(content).strip()
    for key in ("answer", "content"):
        if obj.get(key):
            return str(obj[key]).strip()
    return ""


def _post_text(messages, model: str, timeout: float) -> str:
    if requests is None:
        raise RuntimeError("requests 不可用，无法直连知乎直答接口")
    secret = _access_secret()
    if not secret:
        raise RuntimeError("未配置 ZHIHU_ACCESS_SECRET")
    headers = {
        "Authorization": "Bearer " + secret,
        "X-Request-Timestamp": str(int(time.time())),
        "Content-Type": "application/json",
    }
    payload = {"model": model, "messages": _normalise_messages(messages), "stream": False}
    resp = requests.post(BASE_URL + "/chat/completions", headers=headers, json=payload,
                         timeout=max(30, timeout))
    if resp.status_code >= 400:
        raise RuntimeError("知乎直答 HTTP %s: %s" % (resp.status_code, resp.text[:300]))
    text = _text_from_response(resp.json())
    if not text:
        raise RuntimeError("知乎直答返回空内容")
    return text


def _cli_cmd(stream: bool, model: str, timeout: float, query: str) -> list:
    cli = _cli_path()
    if not cli:
        raise RuntimeError("未找到 zhihu-cli，且没有配置 ZHIHU_ACCESS_SECRET")
    cmd = [cli, "answer", "--query", query, "--model", model,
           "--timeout", "%ds" % max(10, int(timeout))]
    if stream:
        cmd += ["--stream", "--output", "sse"]
    else:
        cmd += ["--output", "json"]
    return cmd


def _cli_popen(cmd: list) -> subprocess.Popen:
    kwargs = dict(stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                  encoding="utf-8", errors="replace", bufsize=1)
    if os.name == "nt":
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    return subprocess.Popen(cmd, **kwargs)


def _cli_stream(messages, model: str, timeout: float) -> Iterable[str]:
    proc = _cli_popen(_cli_cmd(True, model, timeout, _query_from_messages(messages)))
    got = False
    try:
        for line in proc.stdout:
            line = line.strip()
            if not line or line.startswith(":"):
                continue
            if line.startswith("data:"):
                line = line[5:].strip()
            if line == "[DONE]":
                break
            try:
                obj = json.loads(line)
            except Exception:
                continue
            if obj.get("error"):
                raise RuntimeError(str(obj["error"])[:300])
            choices = obj.get("choices") or []
            if not choices:
                continue
            delta = choices[0].get("delta") or {}
            piece = delta.get("content")
            if piece:
                got = True
                yield str(piece)
        if not got:
            err = (proc.stderr.read() if proc.stderr else "") or ""
            raise RuntimeError("知乎直答 CLI 返回空内容 " + err[:300])
    finally:
        try:
            proc.wait(timeout=5)
        except Exception:
            proc.kill()


def _cli_text(messages, model: str, timeout: float) -> str:
    proc = subprocess.run(_cli_cmd(False, model, timeout, _query_from_messages(messages)),
                          capture_output=True, text=True, encoding="utf-8",
                          errors="replace", timeout=max(15, int(timeout)))
    out = (proc.stdout or "").strip()
    if not out:
        raise RuntimeError("知乎直答 CLI 无输出 " + (proc.stderr or "")[:300])
    try:
        obj = json.loads(out)
    except Exception:
        # 多行输出时取最后一个 JSON
        for line in reversed(out.splitlines()):
            try:
                obj = json.loads(line)
                break
            except Exception:
                continue
        else:
            raise RuntimeError("知乎直答 CLI 输出无法解析")
    if obj.get("error"):
        raise RuntimeError(str(obj["error"])[:300])
    text = _text_from_response(obj)
    if not text:
        raise RuntimeError("知乎直答 CLI 返回空内容")
    return text


def chat_text(messages, model: str | None = None, timeout: float = 120) -> str:
    model = (model or DEFAULT_MODEL).strip()
    if _access_secret():
        return _post_text(messages, model, timeout)
    return _cli_text(messages, model, timeout)


def chat_stream(messages, model: str | None = None, timeout: float = 120) -> Iterable[str]:
    model = (model or DEFAULT_MODEL).strip()
    if _access_secret():
        yield from _post_stream(messages, model, timeout)
    else:
        yield from _cli_stream(messages, model, timeout)
