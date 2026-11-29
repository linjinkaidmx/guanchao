# -*- coding: utf-8 -*-
"""知乎热榜站外兜底。

官方 hot_list 额度用尽时，按 codelife JSON -> tophub HTML -> 本地快照的顺序降级。
这里只取公开榜单的标题、热度、链接，不抓正文、不登录、不消耗知乎额度。
"""
import html as _html
import re

import requests

log = __import__("logging").getLogger("zhiyi")

_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
       "(KHTML, like Gecko) Chrome/126 Safari/537.36")

CODELIFE_ZHIHU = "https://api.codelife.cc/api/top/list?lang=cn&id=mproPpoq6O"
TOPHUB_ZHIHU = "https://tophub.today/n/mproPpoq6O"

# 多平台公开榜（codelife 的 board id）。只取标题/链接，不抓正文、不登录。
CODELIFE_BOARDS = {
    "zhihu": "mproPpoq6O",
    "weibo": "KqndgxeLl9",
    "baidu": "Jb0vmloB1G",
}
BOARD_NAMES = {"zhihu": "知乎", "weibo": "微博", "baidu": "百度"}

_TIMEOUT = 8


def _strip_tags(s):
    return _html.unescape(re.sub(r"<[^>]+>", "", s or "")).strip()


def _norm_key(s):
    return re.sub(r"\s+", "", re.sub(r"[^\w\u4e00-\u9fff]+", "", str(s or ""))).lower()


def _question_id(url):
    m = re.search(r"zhihu\.com/question/(\d+)", str(url or ""))
    return m.group(1) if m else ""


def _heat_text(raw):
    s = _strip_tags(raw)
    return s[:40]


def _request(url):
    for _ in range(2):
        try:
            r = requests.get(
                url,
                headers={
                    "User-Agent": _UA,
                    "Accept": "application/json,text/html;q=0.9,*/*;q=0.8",
                    "Accept-Language": "zh-CN,zh;q=0.9",
                },
                timeout=_TIMEOUT,
            )
            if r.status_code == 200:
                return r.text
        except Exception:
            continue
    return ""


def _clean_list(items, source, limit):
    out, seen_url, seen_title = [], set(), set()
    for idx, it in enumerate(items, 1):
        if not isinstance(it, dict):
            continue
        title = _strip_tags(it.get("title") or "")[:180]
        url = str(it.get("url") or "").strip()
        if not title or not url:
            continue
        qid = _question_id(url)
        key = qid or _norm_key(title)
        if not key or key in seen_url or _norm_key(title) in seen_title:
            continue
        seen_url.add(key)
        seen_title.add(_norm_key(title))
        out.append({
            "title": title,
            "url": url,
            "summary": "",
            "hot": _heat_text(it.get("hot") or ""),
            "rank": int(it.get("rank") or idx),
            "source": source,
        })
        if len(out) >= max(1, int(limit or 20)):
            break
    return out


def fetch_codelife_zhihu(limit=30):
    """codelife 知乎榜：返回 30 条 JSON，字段 index/title/hotValue/link。"""
    text = _request(CODELIFE_ZHIHU)
    if not text:
        return []
    try:
        data = __import__("json").loads(text)
    except Exception:
        return []
    rows = data.get("data") if isinstance(data, dict) else None
    if not isinstance(rows, list):
        return []
    items = []
    for it in rows:
        if not isinstance(it, dict):
            continue
        items.append({
            "title": it.get("title") or "",
            "url": it.get("link") or "",
            "hot": it.get("hotValue") or "",
            "rank": it.get("index") or 0,
        })
    return _clean_list(items, "codelife", limit)


def fetch_tophub_zhihu(limit=50):
    """tophub 知乎榜：解析 <a href=zhihu question>标题</a> + item-desc 热度。"""
    text = _request(TOPHUB_ZHIHU)
    if not text:
        return []
    # tophub 每一行是一个 <td class="al">，行内再取知乎问题锚点和热度。
    items = []
    for block in re.findall(r'<td class="al">(.*?)</td>', text, re.S):
        m = re.search(
            r'<a href="(https://www\.zhihu\.com/question/\d+)"[^>]*>(.*?)</a>',
            block, re.S,
        )
        if not m:
            continue
        title = _strip_tags(m.group(2))
        if not title or not re.search(r'[\u4e00-\u9fffA-Za-z0-9]', title):
            continue
        hm = re.search(r'<div class="item-desc">(.*?)</div>', block, re.S)
        items.append({
            "title": title,
            "url": m.group(1),
            "hot": _strip_tags(hm.group(1)) if hm else "",
            "rank": len(items) + 1,
        })
    return _clean_list(items, "tophub", limit)


def fetch_zhihu_hot(limit=20):
    """按优先级抓知乎热榜；返回统一结构，失败返回空列表。"""
    n = max(1, min(int(limit or 20), 50))
    try:
        rows = fetch_codelife_zhihu(max(n, 20))
        if rows:
            log.info("hot fallback: codelife %s items", len(rows))
            return rows[:n]
    except Exception:
        log.exception("hot fallback codelife failed")
    try:
        rows = fetch_tophub_zhihu(max(n, 30))
        if rows:
            log.info("hot fallback: tophub %s items", len(rows))
            return rows[:n]
    except Exception:
        log.exception("hot fallback tophub failed")
    return []


def fetch_codelife_board(board, limit=5):
    """抓 codelife 的单个公开榜（知乎/微博/百度），返回统一结构。"""
    board = str(board or "").strip().lower()
    bid = CODELIFE_BOARDS.get(board)
    if not bid:
        return []
    url = f"https://api.codelife.cc/api/top/list?lang=cn&id={bid}"
    text = _request(url)
    if not text:
        return []
    try:
        data = __import__("json").loads(text)
    except Exception:
        return []
    rows = data.get("data") if isinstance(data, dict) else None
    if not isinstance(rows, list):
        return []
    items = []
    for it in rows:
        if not isinstance(it, dict):
            continue
        items.append({
            "title": it.get("title") or "",
            "url": it.get("link") or "",
            "hot": it.get("hotValue") or "",
            "rank": it.get("index") or 0,
        })
    return _clean_list(items, BOARD_NAMES.get(board, board), limit)


def fetch_multi_hot(sources=None, limit=5):
    """多渠道热榜：默认知乎+微博+百度，每个渠道单独返回。"""
    wanted = [s for s in (sources or ["zhihu", "weibo", "baidu"])
              if str(s).strip().lower() in CODELIFE_BOARDS]
    out = []
    for s in wanted:
        try:
            rows = fetch_codelife_board(s, limit)
        except Exception:
            log.exception("multi hot %s failed", s)
            rows = []
        if rows:
            out.append({"source": BOARD_NAMES.get(s, s), "board": s, "items": rows})
    return out
