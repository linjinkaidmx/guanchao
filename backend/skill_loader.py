# -*- coding: utf-8 -*-
"""项目 Skill 读取器：.claude/skills/<name>/SKILL.md，去掉 frontmatter。

与旧版 main._read_skill 的区别：缓存按文件 mtime 失效，改完 SKILL.md
不用重启进程也能生效（旧版是全局 dict 永不失效）。
"""
import logging
import os
import threading

log = logging.getLogger("skill_loader")

_SKILL_ROOT = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".claude", "skills")

_CACHE = {}          # name -> (mtime, text)
_LOCK = threading.Lock()


def skill_root() -> str:
    return _SKILL_ROOT


def read_skill(name: str) -> str:
    """读项目内 skill 正文；文件不存在返回空串，不抛异常。"""
    name = str(name or "").strip()
    if not name:
        return ""
    path = os.path.join(_SKILL_ROOT, name, "SKILL.md")
    try:
        mtime = os.path.getmtime(path)
    except OSError:
        return ""

    with _LOCK:
        hit = _CACHE.get(name)
        if hit and hit[0] == mtime:
            return hit[1]

    text = ""
    try:
        with open(path, "r", encoding="utf-8") as f:
            raw = f.read()
        if raw.lstrip().startswith("---"):
            parts = raw.split("---", 2)
            text = parts[2].strip() if len(parts) >= 3 else raw
        else:
            text = raw
    except Exception:
        log.exception("read skill %s failed", name)

    with _LOCK:
        _CACHE[name] = (mtime, text)
    return text
