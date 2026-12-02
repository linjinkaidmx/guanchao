# -*- coding: utf-8 -*-
"""项目 Skill 读取器：.claude/skills/<name>/SKILL.md，去掉 frontmatter。

与旧版 main._read_skill 的区别：缓存按文件 mtime 失效，改完 SKILL.md
不用重启进程也能生效（旧版是全局 dict 永不失效）。
"""
import logging
import os
import re
import threading

log = logging.getLogger("skill_loader")

_SKILL_ROOT = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".claude", "skills")

_CACHE = {}          # name -> (mtime, text)
_LOCK = threading.Lock()

# 思辨对话共享禁句：严禁自我弃权，以及机械论文腔序数词
_ABANDON_RE = re.compile(
    r"(我推不动了|没法替你合起来|先放着也行|这个不好说|我也说不准|看你自己怎么想|看你自己的选择)"
)
_ENUM_RE = re.compile(r"(^|[。！？!?\n])\s*(首先|其次|最后|再者|综上所述|总而言之)[，,、：:\s]*")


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


def _match_heading(title: str, patterns) -> bool:
    low = title.strip().lower()
    for p in (patterns or ()):
        if str(p).strip().lower() in low:
            return True
    return False


def _filter_h3(section_text: str, sub_patterns) -> str:
    """在一个 ## 章节内只保留引言 + 命中的 ### 子章节，大幅削减非当前阶段的冗余 Token。"""
    lines = section_text.split("\n")
    out = []
    in_h3 = False
    keep_cur = True
    matched_any = False
    for line in lines:
        if line.startswith("### "):
            in_h3 = True
            keep_cur = _match_heading(line[4:], sub_patterns)
            if keep_cur:
                matched_any = True
        if not in_h3 or keep_cur:
            out.append(line)
    return "\n".join(out).strip() if matched_any else section_text.strip()


def slice_markdown(text: str, keep_headings, h3_section_filters: dict | None = None) -> str:
    """按 ## 章节切片 Markdown，可选对指定 ## 章节再按 ### 过滤；安全兜底永不返回空串。

    h3_section_filters: {h2_substring: (h3_substring, ...)}
    """
    raw = str(text or "").replace("\r\n", "\n").replace("\r", "\n").strip()
    if not raw or not keep_headings:
        return raw

    lines = raw.split("\n")
    preamble = []
    sections = []
    cur_title = None
    cur_lines = []
    for line in lines:
        if line.startswith("## "):
            if cur_title is not None:
                sections.append((cur_title, "\n".join(cur_lines).strip()))
            cur_title = line[3:].strip()
            cur_lines = [line]
        else:
            if cur_title is None:
                preamble.append(line)
            else:
                cur_lines.append(line)
    if cur_title is not None:
        sections.append((cur_title, "\n".join(cur_lines).strip()))

    picked = []
    head = "\n".join(preamble).strip()
    if head:
        picked.append(head)
    h3_filters = h3_section_filters or {}
    matched = 0
    for title, body in sections:
        if not _match_heading(title, keep_headings):
            continue
        matched += 1
        for h2_key, sub_pats in h3_filters.items():
            if h2_key.lower() in title.lower():
                body = _filter_h3(body, sub_pats)
                break
        picked.append(body)

    if matched == 0:
        return raw
    return "\n\n".join(p for p in picked if p).strip()


def read_skill_slice(name: str, keep_headings, h3_section_filters: dict | None = None) -> str:
    return slice_markdown(read_skill(name), keep_headings, h3_section_filters)


def sanitize_reply(text: str) -> tuple[str, bool]:
    """清洗机械论文腔序数词并检测自弃禁句；返回 (清洗后文本, 是否命中自弃禁句)。"""
    s = str(text or "").strip()
    if not s:
        return "", False
    s = _ENUM_RE.sub(r"\1", s).strip()
    if not _ABANDON_RE.search(s):
        return s, False
    # 若仅尾部一句命中自弃话术，优先删掉该尾句保留前面的有效判断；否则标记交由调用方回落兜底
    parts = [p for p in re.split(r"(?<=[。！？!?])", s) if p.strip()]
    kept = [p for p in parts if not _ABANDON_RE.search(p)]
    cleaned = "".join(kept).strip()
    if len(cleaned) >= 24:
        return cleaned, False
    return s, True
