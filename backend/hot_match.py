"""热榜「找不同说法」的选帖：模型读完议题和候选后自己挑，不用关键词匹配。

关键词只能回答「这个词在不在」，回答不了「这篇在讲什么」。
所以这里不做任何字面打分：候选全量取出，交给模型判同一件事，判不上的不要。
"""

import hashlib
import json
import logging
import os
import threading
import time

import db

log = logging.getLogger(__name__)

_HERE = os.path.dirname(os.path.abspath(__file__))
CACHE_PATH = os.path.join(_HERE, "_match_cache.json")
CACHE_TTL = 7 * 86400
POOL_LIMIT = 420
BATCH = 120
LOCK = threading.Lock()

_SYS = (
    "你在给一条热榜议题挑可以对照的评论。\n"
    "判据两条，缺一不可：\n"
    "一、落在同一类处境上——同类当事人（劳动者、求职者、家长、患者、租客），"
    "同类代价（谁出钱、谁担责、谁被牺牲）；\n"
    "二、有一个能被概括成「它主张 X」的判断，而这个 X 跟这条争点能对上话。\n"
    "不要求写的是同一个案子。评的是另一件事、但属于同一类处境，算，这种恰好是最好的对照。\n"
    "不要的：科普介绍（某条规定怎么算、某个行业怎么发展）、只教方法不给判断、"
    "新闻转述、纯抒情、只是出现相同的词。\n"
    "反例：争点「个人困境该归家庭还是结构」，一篇讲「和父母关系怎么处理」的不算——"
    "它在教方法；一篇讲「婚姻制度下婆媳是什么法律关系」的不算——它在解释概念。\n"
    "最多挑 3 条，通常 1 到 2 条就够。只有一条真对得上，就只给一条；\n"
    "一条都没有，就给空数组。\n"
    "每条给一个 fit 分（0-10）：9-10 是同一类处境的直接对照；7-8 是明确同类、能对话；\n"
    "5-6 只是沾边；4 以下无关。只输出 fit >= 7 的，其余不要写。\n"
    '只输出 JSON 数组：[{"i":编号,"fit":0-10,"why":"一句话说清它主张什么、和议题在哪一点上对得上"}]，不要别的话。'
)


def _key(event: str, clash: str) -> str:
    raw = (event or "").strip() + "||" + (clash or "").strip()
    return hashlib.md5(raw.encode("utf-8")).hexdigest()[:16]


def _one_line(text, limit: int = 110) -> str:
    return " ".join(str(text or "").split())[:limit]


def choose(event: str, clash: str, items: list) -> list:
    """items: [(label, title, snippet)]，返回 [(label, why)]。

    模型判同一个议题，判不上就返回空列表。
    """
    import service

    if not items:
        return []
    body = "\n".join(
        "%s｜%s%s" % (label, _one_line(title), ("。" + _one_line(snip)) if snip else "")
        for label, title, snip in items
    )
    user = "议题：%s\n争点：%s\n\n候选：\n%s" % (event, clash or "（未给出）", body)
    for _ in range(2):
        try:
            raw = service.chat_text(
                [{"role": "system", "content": _SYS}, {"role": "user", "content": user}],
                temperature=0,
                slot=getattr(service, "COMPANION_AUX_SLOT", None),
                timeout=60,
            )
            raw = raw.replace("<|endoftext|>", "")
            s, e = raw.find("["), raw.rfind("]")
            if not (0 <= s < e):
                continue
            data = json.loads(raw[s:e + 1])
            out = []
            for row in data:
                if isinstance(row, dict) and row.get("i") is not None:
                    try:
                        fit = float(row.get("fit") or 0)
                    except Exception:
                        fit = 0.0
                    out.append((str(row.get("i")).strip(), str(row.get("why") or "")[:60], fit))
            return out
        except Exception:
            log.exception("hot match judge failed")
        time.sleep(2)
    return []


def _pool(kind: str = "comment") -> list:
    try:
        rows = db.story_posts_for_match(POOL_LIMIT, kind)
    except Exception:
        log.exception("load candidate pool failed")
        return []
    return [r for r in rows if (r.get("title") or "").strip()]


def _judge_pool(event: str, clash: str, pool: list) -> list:
    """分批把全库候选喂给模型，按判回来的编号收帖子。"""
    hits, seen = [], set()
    for start in range(0, len(pool), BATCH):
        chunk = pool[start:start + BATCH]
        items = [(str(start + i), c.get("title"), c.get("summary")) for i, c in enumerate(chunk)]
        for row in choose(event, clash, items):
            label, why = row[0], row[1]
            fit = row[2] if len(row) > 2 else 0.0
            if fit < 7:
                continue
            try:
                idx = int(label)
            except Exception:
                continue
            if start <= idx < start + len(chunk):
                pid = int(chunk[idx - start].get("id") or 0)
                if pid and pid not in seen:
                    seen.add(pid)
                    hits.append({"id": pid, "why": why,
                                 "title": chunk[idx - start].get("title") or ""})
    return hits


def _card(post_id: int) -> dict | None:
    row = db.get_story_post(post_id)
    if not row:
        return None
    return {
        "type": "story",
        "post_id": int(row.get("id") or post_id),
        "title": row.get("title") or "",
        "source_url": row.get("source_url") or "",
        "source_author": row.get("source_author") or "",
        "post_summary": (row.get("summary") or "")[:300],
    }


def _read_cache() -> dict:
    try:
        with open(CACHE_PATH, encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _write_cache(data: dict) -> None:
    try:
        tmp = CACHE_PATH + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False)
        os.replace(tmp, CACHE_PATH)
    except Exception:
        log.exception("write match cache failed")


def read_ids(event: str, clash: str) -> list:
    ent = _read_cache().get(_key(event, clash)) or {}
    if time.time() - float(ent.get("at") or 0) > CACHE_TTL:
        return []
    return [int(i) for i in (ent.get("ids") or []) if str(i).isdigit()]


def _dedupe(hits: list) -> list:
    """模型有时会把同一篇的转载算成两条，按标题近似度去掉重复的。"""
    import difflib

    kept, titles = [], []
    for h in hits:
        t = str(h.get("title") or "")
        if t and any(difflib.SequenceMatcher(None, t, k).ratio() > 0.72 for k in titles):
            continue
        titles.append(t)
        kept.append(h)
    return kept


def pick_cards(event: str, clash: str = "", limit: int = 3, use_cache: bool = True) -> list:
    """先看缓存，没有就让模型现判一次并落缓存；判不上就返回空列表。"""
    if not (event or "").strip():
        return []
    key = _key(event, clash)
    if use_cache:
        ent = _read_cache().get(key) or {}
        if ent and time.time() - float(ent.get("at") or 0) <= CACHE_TTL:
            cards = [c for c in (_card(i) for i in (ent.get("ids") or [])) if c]
            return cards[:limit]

    with LOCK:
        cache = _read_cache()
        ent = cache.get(key) or {}
        if use_cache and ent and time.time() - float(ent.get("at") or 0) <= CACHE_TTL:
            cards = [c for c in (_card(i) for i in (ent.get("ids") or [])) if c]
            return cards[:limit]
        hits = []
        pooled = 0
        for kind in ("comment", "zhihu"):
            if len(hits) >= limit:
                break
            pool = _pool(kind)
            pooled += len(pool)
            hits.extend(_judge_pool(event, clash, pool))
        hits = _dedupe(hits)
        ids = [h["id"] for h in hits][:limit]
        cache[key] = {
            "at": time.time(),
            "event": event,
            "clash": clash,
            "ids": ids,
            "pool": pooled,
            "why": [h["why"] for h in hits][:limit],
        }
        _write_cache(cache)
        log.info("hot match %s -> %d/%d", event[:20], len(ids), pooled)
        return [c for c in (_card(i) for i in ids) if c]


def warm(entries: list) -> list:
    """给调度用：提前把热榜议题的对照帖判好，用户点开时直接读缓存。"""
    done = []
    for ent in entries or []:
        event = str(ent.get("event") or ent.get("title") or "").strip()
        clash = str(ent.get("clash") or ent.get("summary") or "").strip()
        if not event:
            continue
        try:
            cards = pick_cards(event, clash, limit=3)
            done.append({"event": event, "n": len(cards)})
        except Exception:
            log.exception("warm failed: %s", event[:20])
    return done
