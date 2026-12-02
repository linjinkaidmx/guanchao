"""知乎公开实时热榜：只拉当前榜，不落库、不做历史时间榜。

数据源：billboard-er 公开接口（无需登录、无需用户 token）。
产品策略：页面打开时实时取，进程内缓存 90 秒；失败时退回上一次内存快照并标注。
总结策略：条目摘要直接用知乎公开 excerpt；页面顶部做关键词粗略归纳，不补事实。
"""
import datetime as _dt
import hashlib
import re
import threading
import time
from collections import Counter

import requests

BILLBOARD_URL = "https://billboard-er.zhihu.com/api/v3/feed/topstory/hot-lists/total?limit=50"
_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/120.0 Safari/537.36",
    "Referer": "https://www.zhihu.com/hot",
    "Accept": "application/json, text/plain, */*",
}
_TTL_SECONDS = 90
_lock = threading.Lock()
_cache = {"at": 0.0, "items": [], "error": ""}

# 只用标题做粗归类，不上模型、不补事实。分类名仅用于“今天大致在聊什么”。
_CATEGORIES = [
    ("科技与 AI", ("AI", "人工智能", "模型", "算法", "芯片", "数学", "证明", "Lean", "机器人", "大模型")),
    ("社会与法治", ("警方", "法律", "责任", "判决", "事故", "安全", "物业", "住户", "工人", "通报", "调查")),
    ("消费与生活", ("价格", "万元", "外卖", "电动车", "产品", "补能", "骑手", "消费", "涨价", "降价")),
    ("职场与教育", ("毕业", "博士", "求职", "工作", "薪资", "考研", "大学", "就业", "招聘", "专业")),
    ("身体与心理", ("体重", "医院", "医生", "疾病", "睡眠", "心理", "焦虑", "健康", "身体")),
    ("文化与娱乐", ("电影", "电视剧", "明星", "综艺", "游戏", "音乐", "演唱会", "票房")),
    ("国际与局势", ("美国", "以色列", "俄罗斯", "乌克兰", "特朗普", "国际", "关税", "外交", "冲突")),
    ("关系与家庭", ("婚姻", "相亲", "家庭", "父母", "孩子", "恋爱", "彩礼", "离婚")),
]


def _clean(text) -> str:
    return " ".join(str(text or "").split())


def _heat_value(text: str) -> float:
    s = _clean(text).replace(",", "")
    m = re.search(r"([0-9]+(?:\.[0-9]+)?)\s*([万亿])?", s)
    if not m:
        return 0.0
    try:
        n = float(m.group(1))
    except Exception:
        return 0.0
    unit = m.group(2) or ""
    if unit == "万":
        n *= 10000
    elif unit == "亿":
        n *= 100000000
    return n


def _topic_key(url: str, title: str) -> str:
    q = re.search(r"zhihu\.com/question/(\d+)", url or "")
    if q:
        return "q" + q.group(1)
    return "t" + hashlib.sha1(_clean(title).encode("utf-8")).hexdigest()[:16]


def fetch_total(limit: int = 50) -> list[dict]:
    """抓当前实时总榜；公开接口，无登录、无 token。失败返回空列表。"""
    n = max(1, min(int(limit or 50), 50))
    try:
        resp = requests.get(BILLBOARD_URL, headers=_HEADERS, timeout=12)
        resp.raise_for_status()
        payload = resp.json()
    except Exception as e:
        _cache["error"] = str(e)[:120]
        return []
    rows = []
    for item in (payload.get("data") or [])[:n]:
        target = item.get("target") or {}
        title = _clean((target.get("title_area") or {}).get("text"))
        summary = _clean((target.get("excerpt_area") or {}).get("text"))
        heat_text = _clean((target.get("metrics_area") or {}).get("text"))
        url = _clean((target.get("link") or {}).get("url"))
        if not title or not url.startswith("http"):
            continue
        rows.append({
            "rank": len(rows) + 1,
            "title": title[:300],
            "url": url[:500],
            "summary": summary[:220],
            "heat_text": heat_text[:60],
            "heat_value": _heat_value(heat_text),
            "topic_key": _topic_key(url, title),
            "source": "zhihu_billboard",
            "summary_kind": "zhihu_excerpt",
        })
    _cache["error"] = ""
    return rows


def _cat_of(title: str) -> str:
    hits = [(name, sum(1 for k in keys if k in title)) for name, keys in _CATEGORIES]
    best = max(hits, key=lambda x: x[1]) if hits else ("", 0)
    return best[0] if best[1] > 0 else ""


def _overview(items: list[dict]) -> dict:
    """顶部速览：只基于标题和前 10 条摘要，不编事实。"""
    if not items:
        return {"text": "", "clusters": []}
    top = items[0]
    counts = Counter()
    for it in items[:10]:
        cat = _cat_of(it.get("title") or "")
        if cat:
            counts[cat] += 1
    clusters = []
    for name, n in counts.most_common(3):
        if n >= 1:
            clusters.append({"name": name, "count": n})
    if clusters:
        main = [c for c in clusters if c["count"] >= 2]
        rest = [c for c in clusters if c["count"] < 2]
        if main:
            text = "今天热度最高的是「%s」；前 10 条里，%s相对集中%s。" % (
                top.get("title") or "",
                "、".join(c["name"] for c in main),
                ("，也涉及" + "、".join(c["name"] for c in rest)) if rest else "")
        else:
            text = "今天热度最高的是「%s」；前 10 条还涉及%s。" % (
                top.get("title") or "", "、".join(c["name"] for c in clusters))
    else:
        text = "今天热度最高的是「%s」；其余条目比较分散。" % (top.get("title") or "",)
    return {"text": text, "clusters": clusters}


def _fmt(ts: float) -> str:
    try:
        return _dt.datetime.fromtimestamp(float(ts)).strftime("%H:%M")
    except Exception:
        return ""


def _live(force: bool = False) -> tuple[list[dict], bool, str]:
    """返回 (items, stale, fetched_at)。同一进程 90 秒内复用内存结果。"""
    with _lock:
        now = time.time()
        age = now - float(_cache["at"] or 0)
        # 刷新页面要立刻看到新榜，但 15 秒内仍用内存结果，避免刷新风暴打接口
        if _cache["items"] and (age < 15 if force else age < _TTL_SECONDS):
            return list(_cache["items"]), False, _fmt(_cache["at"])
        rows = fetch_total(50)
        if rows:
            _cache["at"] = now
            _cache["items"] = rows
            return rows, False, _fmt(now)
        if _cache["items"]:
            return list(_cache["items"]), True, _fmt(_cache["at"])
        return [], True, _fmt(now)


def _thought_items(limit: int = 10) -> list[dict]:
    """评论号正在写的题：只读 watch 缓存，不在请求里抓网。"""
    try:
        import watch
        rows = watch.feed(limit)
    except Exception:
        return []
    out = []
    for i, it in enumerate(rows):
        out.append({
            "rank": i + 1,
            "badge": "思",
            "title": it.get("event") or it.get("title") or "",
            "url": it.get("url") or "",
            "summary": it.get("clash") or "",
            "heat_text": it.get("heat_text") or ("热度 %s" % it.get("hot_score") if it.get("hot_score") else ""),
            "heat_value": it.get("heat_value") or 0,
            "hot_score": it.get("hot_score") or 0,
            "meta": "评论号在写 · 点开让看山陪你聊",
            "thought": True,
            "source": it.get("source") or "",
            "score": it.get("score") or 0,
            "summary_kind": "opinion_clash",
        })
    return out


def _board(thought: list[dict], items: list[dict], n: int = 30) -> list[dict]:
    """思辨题优先，后续补充知乎实时热榜条目，支撑前端「换一批」轮换浏览。"""
    ranked = sorted(thought, key=lambda x: (-(x.get("hot_score") or 0), -(x.get("score") or 0)))
    rows = []
    seen = set()
    for it in ranked:
        if len(rows) >= n:
            break
        key = _clean(it.get("title") or "").lower()
        if not key or key in seen:
            continue
        seen.add(key)
        row = dict(it)
        row["rank"] = len(rows) + 1
        rows.append(row)
    for it in (items or []):
        if len(rows) >= n:
            break
        key = _clean(it.get("title") or "").lower()
        if not key or key in seen:
            continue
        seen.add(key)
        rows.append({
            "rank": len(rows) + 1,
            "title": it.get("title") or "",
            "url": it.get("url") or "",
            "summary": it.get("summary") or "",
            "heat_text": it.get("heat_text") or "",
            "heat_value": it.get("heat_value") or 0,
            "hot_score": it.get("hot_score") or 0,
            "meta": "知乎热榜 · 点开让看山陪你聊",
            "thought": False,
            "source": "zhihu_billboard",
            "score": 0,
            "summary_kind": "zhihu_excerpt",
        })
    return rows


def get_board(period: str = "live", limit: int = 50, force: bool = False) -> dict:
    """只返回当前实时榜。period 参数保留兼容，不再提供周/月/年历史榜。"""
    n = max(1, min(int(limit or 50), 50))
    items, stale, fetched_at = _live(force=bool(force))
    overview = _overview(items)
    thought = _thought_items(30)
    if thought and items:
        overview = {
            "text": "今天评论号在写的是「%s」；这一类题一共 %d 条，按站内热度排。"
                    % (thought[0]["title"], len(thought)),
            "clusters": overview.get("clusters") or [],
        }
    return {
        "ok": bool(items),
        "period": "live",
        "label": "实时热榜",
        "ready": bool(items),
        "complete": False,
        "coverage_days": 0,
        "required_days": 0,
        "fetched_at": fetched_at,
        "stale": stale,
        "overview": overview,
        "note": "知乎公开实时榜，90 秒缓存；摘要为知乎公开摘要，点标题看原帖。" +
                (" 当前网络没更新成功，显示上一次结果。" if stale else ""),
        "thought": thought,
        "board": _board(thought, items, max(30, n)),
        "items": [{
            "rank": it.get("rank") or 0,
            "title": it.get("title") or "",
            "url": it.get("url") or "",
            "summary": it.get("summary") or "",
            "heat_text": it.get("heat_text") or ("热度 %s" % it.get("hot_score") if it.get("hot_score") else ""),
            "heat_value": it.get("heat_value") or 0,
            "hot_score": it.get("hot_score") or 0,
            "summary_kind": "zhihu_excerpt",
        } for it in items[:n]],
    }
