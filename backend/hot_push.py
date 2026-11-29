# -*- coding: utf-8 -*-
"""每日热点推送：热榜快照 + 画像评分 + 单帖挑选。

设计目标：
- 每天最多一条，只推和用户画像相邻的热点；
- 热度高但和用户无关的，直接淘汰；
- 一条消息配一篇知乎原帖，帖子仍走站内阅读器；
- 热榜额度有限，快照写入 SQLite，全局共享，不按用户调用。
"""
import math
import os
import re
import time
import datetime as _dt

import db
import web_fallback
import zhihu_api
from cocoon import TOPIC_RULES

HOT_SNAPSHOT_TTL_OFFICIAL = 6 * 3600
HOT_SNAPSHOT_TTL_FALLBACK = 30 * 60
MAX_TOPICS = 12
MAX_POSTS_PER_QUERY = 6

# 专栏优先策略：专栏全文走自抓，回答页只做摘要兜底。
COLUMN_MIN_CHARS = int(os.getenv("PUSH_COLUMN_MIN_CHARS", "800"))
COLUMN_MIN_RELEVANCE = float(os.getenv("PUSH_COLUMN_MIN_RELEVANCE", "0.48"))
COLUMN_QUALITY_MIN = float(os.getenv("PUSH_COLUMN_QUALITY_MIN", "0.56"))
COLUMN_TARGET_RATIO = float(os.getenv("PUSH_COLUMN_TARGET_RATIO", "0.70"))
COLUMN_RATIO_HIGH = 0.80
COLUMN_RATIO_LOW = 0.60
MAX_COLUMN_FETCH = int(os.getenv("PUSH_COLUMN_MAX_FETCH", "3"))
WEB_SEARCH_TIMEOUT = int(os.getenv("PUSH_WEB_SEARCH_TIMEOUT", "8"))
COLUMN_FETCH_TIMEOUT = int(os.getenv("PUSH_COLUMN_FETCH_TIMEOUT", "12"))

_GENERAL_WORDS = (
    "ai", "人工智能", "就业", "工作", "职场", "行业", "公司", "政策", "教育",
    "社会", "新闻", "经济", "房价", "医疗", "城市", "生活", "消费", "技术",
)
# 时事热点只取生活/科技/职场等可讨论议题；政治、外交、军事类直接跳过
_POLITICS_RE = re.compile(
    r"(元首|总统|主席|总书记|首相|外交|军事|战争|核战争|领土|两岸|国台办|大选|制裁|和平宣言)"
)


def _is_political(text):
    return bool(_POLITICS_RE.search(str(text or "")))


_STUDY_RE = re.compile(
    r"(考研|统考|备考|复习|刷题|真题|押题|初试|复试|专业课|报录比|参考书|"
    r"招生简章|学习计划|错题|知识点|分数线|上岸|二战|保研|四六级|雅思|托福|GRE|408)"
)


def _is_study_content(text):
    """新产品不做学习工具/备考内容；带明显备考词的帖子不进入推送池。"""
    return bool(_STUDY_RE.search(str(text or "")))


def _clean(text):
    text = re.sub(r"\[\d+\]", "", str(text or ""))
    text = re.sub(r"([。！？!?])\1+", r"\1", text)
    return re.sub(r"\s+", " ", text).strip()


def _body_text(text):
    """正文保留段落换行；阅读器按空行/换行分段显示。"""
    return re.sub(r"\n{3,}", "\n\n", str(text or "").replace("\r\n", "\n")).strip()


_ZHuanlan_RE = re.compile(r"^https?://zhuanlan\.zhihu\.com/p/\d+", re.I)
_ANSWER_RE = re.compile(r"^https?://(?:www\.)?zhihu\.com/(?:question/\d+/answer/\d+|answer/\d+)", re.I)
_MARKETING_RE = re.compile(
    r"(加微信|加V|加v|私信领取|私信我|免费领|资料包|课程咨询|报名咨询|扫码|"
    r"公众号|知识星球|付费咨询|训练营|优惠券|带货|软文推广|广告合作|推广合作)"
)
_STRONG_BIAS_RE = re.compile(
    r"(绝对是|根本不|全都是|唯一的|毫无疑问|不可能|所有人都|没有一个|彻底完蛋|"
    r"必然|肯定就是|一定就是|毫无例外|非黑即白)"
)
_EMOTION_RE = re.compile(
    r"(恶心|愤怒|气死|崩溃|垃圾|傻|打脸|洗地|喷子|阴谋|煽动|极端|"
    r"救命|痛苦|绝望|爽|破防|离谱)"
)


def _is_zhuanlan_url(url):
    return bool(_ZHuanlan_RE.match(str(url or "").strip()))


def _is_answer_url(url):
    return bool(_ANSWER_RE.match(str(url or "").strip()))


def _source_kind(url):
    u = str(url or "").strip()
    if _is_zhuanlan_url(u):
        return "zhuanlan"
    if _is_answer_url(u):
        return "answer"
    if "zhihu.com/question/" in u:
        return "question"
    return ""


def _paragraph_count(text):
    parts = [p.strip() for p in re.split(r"\n+", _body_text(text))]
    return len([p for p in parts if len(p) >= 25])


def _quality_score(row, topic_text):
    """专栏质量分：相关度、完整度、段落、互动、作者。低于阈值不选。"""
    title = _clean(row.get("title") or "")
    body = _body_text(row.get("content") or row.get("snippet") or "")
    text = title + " " + body[:800]
    rel = _overlap(text, topic_text)
    if rel < COLUMN_MIN_RELEVANCE:
        return 0.0
    if _MARKETING_RE.search(body):
        return 0.0
    length = min(1.0, len(body) / 1600.0)
    paras = min(1.0, _paragraph_count(body) / 4.0)
    votes = float(row.get("vote_count") or 0)
    comments = float(row.get("comment_count") or 0)
    interact = 0.60 * min(1.0, votes / 300.0) + 0.40 * min(1.0, comments / 80.0)
    author = 1.0 if _clean(row.get("author") or "") else 0.55
    score = (0.35 * rel + 0.25 * length + 0.10 * paras +
             0.10 * interact + 0.10 * 1.0 + 0.10 * author)
    # “纯情绪/单边论证”不硬拒，扣分；让更克制的长文胜出。
    if len(_EMOTION_RE.findall(body)) >= 5 and len(re.findall(r"[0-9]", body)) < 2:
        score -= 0.07
    if len(_STRONG_BIAS_RE.findall(body)) >= 4:
        score -= 0.06
    return round(max(0.0, score), 3)


def _column_ratio(uid):
    """最近 7 天专栏占比；样本不足 3 条时返回 None，先按专栏优先。"""
    if not uid:
        return None
    try:
        counts = db.hot_push_source_counts(uid, 7)
    except Exception:
        return None
    total = sum(int(v or 0) for v in counts.values())
    if total < 3:
        return None
    col = int(counts.get("zhuanlan") or 0)
    return col / total if total else None


def _should_prefer_answer(uid, answer_score):
    """7:3 是软目标：专栏已经超过 80% 且回答够强时，才让一篇回答。"""
    ratio = _column_ratio(uid)
    if ratio is None:
        return False
    if ratio >= COLUMN_RATIO_HIGH and answer_score >= 0.55:
        return True
    if ratio <= COLUMN_RATIO_LOW:
        return False
    return False


def _norm_key(text):
    return re.sub(r"[^\w\u4e00-\u9fff]", "", str(text or "").lower())[:80]


def _has_word(text, words):
    low = str(text or "").lower()
    return any(str(w).lower() in low for w in words)


def _matched_topics(text):
    return [name for name, words in TOPIC_RULES if _has_word(text, words)]


def _grams(text):
    clean = re.sub(r"[^\w\u4e00-\u9fff]", "", str(text or "").lower())
    clean = re.sub(r"的|了|是|我|你|他|她|在|有|个|吗|呢|啊|吧|不|很|也|都|就|还|被|让|和|跟|对|能|会|要|想|说|去|来|做|好|这|那|什么|怎么", "", clean)
    out = set()
    for n in (2, 3):
        for i in range(max(0, len(clean) - n + 1)):
            out.add(clean[i:i + n])
    return out


def _overlap(a, b):
    ga, gb = _grams(a), _grams(b)
    if not ga or not gb:
        return 0.0
    return min(1.0, len(ga & gb) / max(1, min(len(ga), len(gb))) * 1.25)


def _profile_context(uid):
    try:
        p = db.get_cocoon_profile(uid) or {}
    except Exception:
        p = {}
    counts = p.get("topic_counts") if isinstance(p.get("topic_counts"), dict) else {}
    max_count = max([int(v or 0) for v in counts.values()] or [0])
    weights = {str(k): (float(v or 0) / max_count if max_count else 0.0)
               for k, v in counts.items()}
    text_parts = [p.get("headline") or "", p.get("summary") or ""]
    text_parts += list(counts.keys())
    try:
        text_parts.append(db.get_companion_memory(uid, "default") or "")
    except Exception:
        pass
    try:
        for h in db.companion_context(uid, "default", limit=12):
            if h.get("role") == "user":
                text_parts.append(str(h.get("content") or "")[:300])
    except Exception:
        pass
    return {"weights": weights, "text": " ".join(text_parts)[:2000]}


def get_hot_topics():
    """全局热榜快照：官方快照 6 小时，站外兜底 30 分钟；失败回退上一份。"""
    fetched_at, cached = db.get_hot_snapshot()
    source = str(cached[0].get("source") or "") if cached and isinstance(cached[0], dict) else ""
    ttl = HOT_SNAPSHOT_TTL_OFFICIAL if source == "official" else HOT_SNAPSHOT_TTL_FALLBACK
    if cached and time.time() - int(fetched_at or 0) < ttl:
        return [r for r in cached if isinstance(r, dict)
                and not _is_study_content(r.get("title") or "")]
    try:
        rows = zhihu_api.hot_list(20) or []
    except Exception:
        rows = []
    if rows:
        rows = [r for r in rows if isinstance(r, dict) and (r.get("title") or "").strip()
                and not _is_study_content(r.get("title") or "")]
        if rows:
            db.save_hot_snapshot(rows)
            return rows
    return [r for r in (cached or []) if isinstance(r, dict)
            and not _is_study_content(r.get("title") or "")]


def _heat_number(raw):
    s = str(raw or "").replace(",", "")
    m = re.search(r"([0-9]+(?:\.[0-9]+)?)(万|亿)?", s)
    if not m:
        return 0.0
    n = float(m.group(1))
    if m.group(2) == "万":
        n *= 10000
    elif m.group(2) == "亿":
        n *= 100000000
    return n


def _score_topic(topic, rank, total, ctx, history):
    title = _clean(topic.get("title") or "")
    summary = _clean(topic.get("summary") or "")
    key = _norm_key(title)
    if not title or not key:
        return None
    if _is_political(title + " " + summary):
        return None
    if _is_study_content(title + " " + summary):
        return None
    # 7 天内同题不重复推
    for old in history or []:
        old_key = _norm_key(old)
        if old_key and (old_key == key or old_key in key or key in old_key):
            return None

    matched = _matched_topics(title + " " + summary)
    weights = ctx.get("weights") or {}
    hit = max([float(weights.get(t, 0)) for t in matched] or [0.0])
    overlap = _overlap(title + " " + summary, ctx.get("text") or "")
    R = 0.75 * hit + 0.25 * overlap

    # 热榜名次 + 热度值；第一版不依赖外部热度接口
    rank_score = 1.0 - (float(rank) / max(1, total - 1)) if total > 1 else 1.0
    heat = _heat_number(topic.get("hot"))
    max_heat = float(topic.get("_max_heat") or 0)
    heat_score = min(1.0, heat / max_heat) if max_heat > 0 else rank_score
    H = 0.6 * rank_score + 0.4 * heat_score

    # “出圈”：大众议题加分；纯小众圈层不加
    B = 0.85 if _has_word(title + " " + summary, _GENERAL_WORDS) else 0.35

    # 新鲜度：历史已在上方硬过滤，这里给满
    N = 1.0
    if R < 0.45:
        return None
    if H < 0.45 and B < 0.70:
        return None
    score = 0.55 * R + 0.25 * H + 0.15 * B + 0.05 * N
    return {
        "topic": topic,
        "key": key,
        "R": round(R, 3),
        "H": round(H, 3),
        "B": round(B, 3),
        "N": N,
        "score": round(score, 3),
    }


_SPLIT_WORDS = (
    "如何评价", "如何看待", "怎么看待", "怎么看", "怎样看待", "为什么", "如何", "怎么", "怎样",
    "有哪些", "哪些", "是否", "值得", "关注", "评价", "看待", "公布", "坚持", "留着",
    "不合并", "还有", "市场", "负责人", "要将", "分家", "出来", "宣布", "全球", "多达",
    "提供", "前沿", "访问", "同意", "开展", "工作", "回应", "建议", "表示", "认为",
    "文章", "其中", "问题", "到底", "情况", "后续", "调查", "重点",
    "联网搜索", "抓页", "改为", "与",
)


def _core_title(title):
    t = _clean(title)
    t = re.sub(r"^(如何评价|如何看待|怎么看待|怎么看|怎样看待|如何看|为什么|如何|怎么|怎样)", "", t)
    t = re.split(r"(为什么|如何|怎么|怎样|有哪些|哪些|是否|值不值得)", t)[0]
    t = re.sub(r"[「」《》\"'（）()？?!，。；：、]", " ", t)
    return re.sub(r"\s+", " ", t).strip()


def _keyword_query(core):
    # 中英混排先拆开，再按常见问句/虚词切词，给网页搜索一个短而实的 query
    t = re.sub(r"([\u4e00-\u9fff])([A-Za-z])", r"\1 \2", core)
    t = re.sub(r"([A-Za-z])([\u4e00-\u9fff])", r"\1 \2", t)
    pattern = "|".join(re.escape(w) for w in _SPLIT_WORDS)
    parts = re.split(pattern, t)
    terms = []
    for p in parts:
        p = re.sub(r"[^\w\u4e00-\u9fff.+#-]", " ", p).strip()
        if not p:
            continue
        for w in p.split():
            w = w.strip("的了与和及为在等个省市")
            if len(w) < 1:
                continue
            if w not in terms:
                terms.append(w)
        if sum(len(x) for x in terms) >= 30:
            break
    return " ".join(terms)[:40].strip() or core[:36]


def _search_queries(title):
    core = _core_title(title)[:60]
    if not core:
        core = _clean(title)[:60]
    return [_keyword_query(core), core[:40]]


def _post_score(row, topic_text, query_hint=""):
    title = _clean(row.get("title") or "")
    snippet = _clean(row.get("content") or row.get("snippet") or "")
    text = title + " " + snippet
    rel = _overlap(text, topic_text)
    votes = float(row.get("vote_count") or 0)
    comments = float(row.get("comment_count") or 0)
    length = min(1.0, len(snippet) / 800.0)
    quality = min(1.0, votes / 300.0) * 0.28 + min(1.0, comments / 80.0) * 0.18 + length * 0.34
    # 事实/数据密度略有加成；纯情绪、站队式表达扣分，优先“讲清楚事情”的帖子
    facts = 0.20 if len(re.findall(r"[0-9]", text)) >= 3 else 0
    if re.search(r"(打脸|洗地|喷子|垃圾|傻|恶心|阴谋|煽动|极端|彻底完蛋)", text):
        facts -= 0.22
    return max(0.0, rel * 0.58 + (quality + facts) * 0.42)


def _enrich_post(row):
    """官方接口只给摘要时，只对专栏文章继续抓公开页全文；回答页不硬抓。

    _fetch_ok=True 表示这次确实从公开页拿到了比原摘要更长的正文；
    没拿到就不能把长摘要标成全文。
    """
    if not isinstance(row, dict):
        return row
    url = _clean(row.get("url") or "")
    if not url or not _is_zhuanlan_url(url):
        return row
    if row.get("_from_cache"):
        row["_fetch_ok"] = True
        return row
    current = _body_text(row.get("content") or row.get("snippet") or "")
    try:
        detail = web_fallback.fetch_zhuanlan(url, timeout=COLUMN_FETCH_TIMEOUT)
    except Exception:
        detail = None
    if not detail:
        row = dict(row)
        row["_fetch_ok"] = False
        return row
    content = _body_text(detail.get("content") or "")
    if len(content) <= len(current):
        row = dict(row)
        row["_fetch_ok"] = False
        return row
    row = dict(row)
    row["content"] = content[:12000]
    row["_fetch_ok"] = True
    if not _clean(row.get("title") or "") and detail.get("title"):
        row["title"] = _clean(detail.get("title"))[:200]
    return row


def _cached_column_rows(topic_text, limit=80):
    """本地已抓到的专栏全文，优先复用，避免重复消耗抓取/搜索额度。"""
    try:
        posts = db.recent_story_posts(limit=limit)
    except Exception:
        posts = []
    rows = []
    for p in posts:
        url = _clean(p.get("source_url") or "")
        body = _body_text(p.get("content") or "")
        if str(p.get("content_kind") or "") == "summary":
            continue
        if not _is_zhuanlan_url(url) or len(body) < COLUMN_MIN_CHARS:
            continue
        if _is_study_content(_clean(p.get("title") or "") + " " + body[:400]):
            continue
        if _overlap(_clean(p.get("title") or "") + " " + body[:800], topic_text) < COLUMN_MIN_RELEVANCE:
            continue
        rows.append({
            "title": _clean(p.get("title") or ""),
            "url": url,
            "author": _clean(p.get("source_author") or ""),
            "content": body,
            "snippet": _clean(p.get("summary") or body[:300]),
            "vote_count": int(p.get("vote_count") or 0),
            "comment_count": int(p.get("comment_count") or 0),
            "platform": "知乎专栏",
            "_from_cache": True,
        })
    return rows


def _cached_full_rows(topic_text, limit=80):
    """本地已抓到、正文够长的任意来源；没有合格专栏时优先于新摘要。"""
    try:
        posts = db.recent_story_posts(limit=limit)
    except Exception:
        posts = []
    rows = []
    for p in posts:
        url = _clean(p.get("source_url") or "")
        body = _body_text(p.get("content") or "")
        if str(p.get("content_kind") or "") == "summary":
            continue
        if not url or len(body) < COLUMN_MIN_CHARS:
            continue
        if _is_study_content(_clean(p.get("title") or "") + " " + body[:400]):
            continue
        if _overlap(_clean(p.get("title") or "") + " " + body[:800], topic_text) < COLUMN_MIN_RELEVANCE:
            continue
        rows.append({
            "title": _clean(p.get("title") or ""),
            "url": url,
            "author": _clean(p.get("source_author") or ""),
            "content": body,
            "snippet": _clean(p.get("summary") or body[:300]),
            "vote_count": int(p.get("vote_count") or 0),
            "comment_count": int(p.get("comment_count") or 0),
            "platform": "知乎",
            "_from_cache": True,
        })
    return rows


def _official_search_rows(title):
    """官方搜索只负责发现候选；额度不足时直接返回空，交给站外搜索。"""
    try:
        if zhihu_api.remote_quota_left("search") <= 0:
            return []
    except Exception:
        pass
    queries = _search_queries(title)[:1]
    rows = []
    for q in queries:
        for suffix in (" 专栏", ""):
            try:
                if zhihu_api.remote_quota_left("search") <= 0:
                    break
                got = zhihu_api.search(q + suffix, MAX_POSTS_PER_QUERY) or []
            except Exception:
                got = []
            for r in got:
                if isinstance(r, dict):
                    r = dict(r)
                    r["_via"] = "official" if (r.get("platform") or "") == "知乎" else "web"
                    rows.append(r)
            if any(_is_zhuanlan_url((r.get("url") or "")) for r in got):
                break
        if any(_is_zhuanlan_url((r.get("url") or "")) for r in rows):
            break
    return rows


def _web_column_rows(title):
    """官方没给出专栏/额度耗尽时，用一次站外搜索补专栏候选。"""
    core = _core_title(title)[:50] or _clean(title)[:50]
    q = _keyword_query(core)
    if not q:
        return []
    try:
        return web_fallback.search_zhuanlan_web(q, limit=6, timeout=WEB_SEARCH_TIMEOUT) or []
    except Exception:
        return []


def _web_answer_rows(title):
    """站外找回答摘要；比官方全网检索快，也不消耗官方额度。"""
    core = _core_title(title)[:50] or _clean(title)[:50]
    q = _keyword_query(core)
    if not q:
        return []
    try:
        return web_fallback.search_zhihu_web(q, limit=4, timeout=WEB_SEARCH_TIMEOUT) or []
    except Exception:
        return []


def _prepare_candidates(rows, topic_text, max_fetches=MAX_COLUMN_FETCH):
    """去重、分类、抓专栏全文、打分；不合格的候选直接淘汰。"""
    out, seen = [], set()
    fetch_tries = 0
    for r in rows:
        if not isinstance(r, dict):
            continue
        url = _clean(r.get("url") or "")
        if not url or "zhihu.com" not in url:
            continue
        if any(b in url.lower() for b in ("/search", "/topic", "/tag")):
            continue
        if "zhihu.com/question/" in url and "/answer/" not in url:
            continue
        key = re.sub(r"[?#].*$", "", url)
        if key in seen:
            continue
        title = _clean(r.get("title") or "")
        if not title or _is_study_content(title):
            continue
        kind = _source_kind(url)
        if not kind:
            continue
        r = dict(r)
        r["title"] = title
        if kind == "zhuanlan":
            if not r.get("_from_cache"):
                if fetch_tries >= max(0, int(max_fetches or 0)):
                    continue
                fetch_tries += 1
            r = _enrich_post(r)
        body = _body_text(r.get("content") or r.get("snippet") or "")
        if kind == "zhuanlan":
            if not r.get("_from_cache") and not r.get("_fetch_ok"):
                continue
            if len(body) < COLUMN_MIN_CHARS:
                continue
            quality = _quality_score(r, topic_text)
            if quality < COLUMN_QUALITY_MIN:
                continue
            base = _post_score(r, topic_text)
            score = round(0.70 * quality + 0.30 * base, 3)
            content_kind = "full"
        else:
            if len(body) < 40:
                continue
            if _overlap(title + " " + body[:500], topic_text) < 0.10:
                continue
            quality = 0.0
            score = _post_score(r, topic_text)
            content_kind = "full" if len(body) >= COLUMN_MIN_CHARS else "summary"
        seen.add(key)
        r["_source_kind"] = kind
        r["_content_kind"] = content_kind
        r["_word_count"] = len(body)
        r["_quality"] = quality
        r["_score"] = score
        out.append(r)
    return out


def _select_post(topic, allow_global=True, uid="", allow_web=True):
    """从热点下挑一篇：专栏全文优先，回答摘要兜底，不硬凑低质专栏。"""
    title = _clean(topic.get("title") or "")
    rows = _cached_column_rows(title)
    rows.extend(_cached_full_rows(title))
    rows.extend(_official_search_rows(title))
    prepared = _prepare_candidates(rows, title)
    columns = [r for r in prepared if r.get("_source_kind") == "zhuanlan"]
    answers = [r for r in prepared if r.get("_source_kind") != "zhuanlan"]

    # 官方/缓存没有合格专栏时，才走站外专栏搜索；回答摘要不抢在专栏前面。
    if not columns and allow_web:
        web_rows = _web_column_rows(title)
        web_prepared = _prepare_candidates(web_rows, title)
        for r in web_prepared:
            if r.get("_source_kind") == "zhuanlan":
                columns.append(r)
            else:
                answers.append(r)

    if not answers:
        answers.extend(_prepare_candidates(_question_answer_rows(topic), title))
    if not answers and allow_web:
        # 站外回答摘要比官方全网检索快，先试一次；仍没有才动 global_search。
        answers.extend(_prepare_candidates(_web_answer_rows(title), title, max_fetches=0))
    if not answers and allow_global and allow_web and title:
        try:
            q = _search_queries(title)[0]
            global_rows = zhihu_api.global_search(q, 8) or []
        except Exception:
            global_rows = []
        answers.extend(_prepare_candidates(global_rows, title, max_fetches=0))

    best_col = max(columns, key=lambda x: x.get("_score") or 0) if columns else None
    best_ans = max(answers, key=lambda x: x.get("_score") or 0) if answers else None
    if best_col and _should_prefer_answer(uid, float(best_ans.get("_score") or 0) if best_ans else 0.0):
        return best_ans
    if best_col:
        return best_col
    return best_ans


def _question_answer_rows(topic):
    """热榜问题下的回答候选；正文不够完整时只作为搜索兜底。"""
    u = _clean(topic.get("url") or "").split("?")[0]
    if "zhihu.com/question/" not in u:
        return []
    try:
        answers = zhihu_api.question_answers(u, 12) or []
    except Exception:
        return []
    title = _clean(topic.get("title") or "")
    rows = []
    for a in answers:
        au = _clean(a.get("author") or "")
        summ = _clean(a.get("summary") or "")
        url = _clean(a.get("url") or "")
        if not (au and summ and url):
            continue
        rows.append({
            "title": (title[:40] + " · " + au)[:120],
            "url": url,
            "author": au,
            "snippet": summ[:300],
            "vote_count": 0,
            "comment_count": 0,
        })
    return rows


def _card_for(row):
    url = _clean(row.get("url") or "")
    title = _clean(row.get("title") or "知乎帖子")[:200]
    author = _clean(row.get("author") or "")[:80]
    snippet = _clean(row.get("snippet") or row.get("content") or "")[:300]
    body_full = _body_text(row.get("content") or row.get("snippet") or "")
    body = body_full[:8000]
    comments = row.get("comments") or []
    source_kind = row.get("_source_kind") or _source_kind(url)
    content_kind = row.get("_content_kind") or (
        "full" if len(body_full) >= COLUMN_MIN_CHARS else "summary")
    quality_score = float(row.get("_quality") or 0)
    word_count = len(body_full)
    try:
        post = db.story_post_by_url(url)
        if post:
            pid = int(post.get("id") or 0)
            old_body = _body_text(post.get("content") or "")
            if body and len(body) > len(old_body):
                db.update_story_post_text(pid, _clean(body)[:160], body)
                summary = _clean(body)[:300]
                best_body = body
            else:
                summary = (post.get("summary") or snippet)[:300]
                best_body = old_body
            best_source_kind = source_kind or str(post.get("source_kind") or "")
            best_content_kind = content_kind or str(post.get("content_kind") or "")
            if not best_content_kind:
                best_content_kind = ("full" if len(best_body) >= COLUMN_MIN_CHARS
                                     else "summary")
            db.update_story_post_meta(pid, best_source_kind, best_content_kind,
                                      len(best_body), quality_score)
            source_kind = best_source_kind
            content_kind = best_content_kind
            word_count = len(best_body)
            if comments:
                db.update_story_post_comments(
                    pid, comments,
                    int(row.get("comment_count") or 0),
                    int(row.get("vote_count") or 0),
                )
            author = author or (post.get("source_author") or "")
        else:
            pid = db.add_story_post(title, url, author, _clean(body)[:160], body,
                                    {"tags": "知乎热点",
                                     "vote_count": int(row.get("vote_count") or 0),
                                     "comment_count": int(row.get("comment_count") or 0),
                                     "comments": comments,
                                     "source_kind": source_kind,
                                     "content_kind": content_kind,
                                     "word_count": len(body_full),
                                     "quality_score": quality_score})
            summary = _clean(body)[:300]
    except Exception:
        return None
    if not pid:
        return None
    return {
        "type": "story",
        "post_id": pid,
        "title": title,
        "source_url": url,
        "source_author": author,
        "post_summary": summary,
        "source_kind": source_kind,
        "content_kind": content_kind,
        "word_count": word_count,
        "quality_score": quality_score,
    }


_MESSAGE_BAD_RE = re.compile(
    r"(两篇|两边|两种观点|拿不准|算法|画像|信息茧房|推荐给你|你可能感兴趣|"
    r"对照|另一边|左边|右边|一手视角|补的维度)")


def _one_sentence(msg):
    """只保留第一个句号前的内容；标题里的问号/感叹号不当作句子边界。"""
    m = _clean(msg)
    if not m:
        return ""
    pos = m.find("。")
    if pos >= 0 and pos + 1 < len(m):
        return m[:pos + 1].strip()
    return m


def _fallback_message(topic, card, post=None):
    title = _clean(topic.get("title") or card.get("title") or "")[:48]
    text = _clean((post or {}).get("content") or (post or {}).get("snippet") or card.get("post_summary") or "")
    if re.search(r"(捐款|公益|救助|救援|帮助|暖心|志愿|捐赠)", text):
        feeling = "看完觉得挺暖的"
    elif re.search(r"(去世|遇难|事故|悲剧|裁员|失业|欠薪|倒闭|躺平|压力|焦虑|生病|癌症)", text):
        feeling = "看完心里有点沉"
    elif re.search(r"(AI|人工智能|模型|芯片|机器人|技术)", text):
        feeling = "看完觉得这事比表面复杂"
    else:
        feeling = "看完有些想法"
    return "今天刷到一篇讲「%s」的帖子，%s，放这儿了。" % (title, feeling)


def _message_for(topic, card, post=None):
    """刘看山口吻：一句话讲这是什么 + 看完的直接感受/推荐理由，短、干练。"""
    title = _clean(topic.get("title") or "")
    body = _body_text((post or {}).get("content") or (post or {}).get("snippet") or
                      card.get("post_summary") or "")[:600]
    prompt = (
        "你在扮演刘看山，一个住在用户隔壁、会分享自己看到的东西的邻居。\n"
        "现在你要把今天看到的一篇知乎帖子发给朋友。\n"
        "热点：" + title[:100] + "\n"
        "帖子标题：" + _clean(card.get("title") or "")[:100] + "\n"
        "帖子开头：" + body[:500] + "\n\n"
        "要求：\n"
        "1. 只写一句话，20 到 65 个汉字，最多一个句号；口语、干练，成年人语气；不卖萌、不幼稚、不堆感叹号。\n"
        "2. 这句话里说清楚这篇帖子是什么主题/在讲什么事，再带你作为分享者看完最直接的一点感受或推荐理由。\n"
        "3. 不要以“知乎”开头；不要写“我为你找的 / 你可能感兴趣 / 算法 / 画像 / 信息茧房 / 两篇 / 两边观点 / 拿不准 / 对照视角”。\n"
        "4. 不要编造帖子内容里没有的事实、数字和人物。\n"
        "5. 只输出消息本身，不要引号、不要前缀，不要再补第二句。"
    )
    try:
        import service
        slot = getattr(service, "COMPANION_AUX_SLOT", None)
        if slot:
            raw = service.chat_text([{"role": "user", "content": prompt}],
                                    temperature=0.7, slot=slot, timeout=30)
            msg = _one_sentence(_clean(raw).strip('“”"\'') )
            msg = re.sub(r"^知乎(?:上)?(?:的)?", "", msg).lstrip("，,。 ")
            msg = re.sub(r"^(?:这|那)?篇?讲", "这篇帖子讲", msg)
            msg = re.sub(r"^知乎(?:上)?(?:的)?(?:这|那)?篇(?:帖子|文章)", "这篇帖子", msg)
            for prefix in ("刘看山：", "刘看山:", "消息：", "消息:"):
                if msg.startswith(prefix):
                    msg = msg[len(prefix):].strip()
            if msg and 14 <= len(msg) <= 100 and not _MESSAGE_BAD_RE.search(msg):
                return msg
    except Exception:
        pass
    return _fallback_message(topic, card, post)


def _card_from_post(post):
    """把本地 story_posts 行还原成前端帖子卡。"""
    if not post:
        return None
    pid = int(post.get("id") or 0)
    if not pid:
        return None
    return {
        "type": "story",
        "post_id": pid,
        "title": _clean(post.get("title") or "知乎帖子")[:200],
        "source_url": _clean(post.get("source_url") or ""),
        "source_author": _clean(post.get("source_author") or "")[:80],
        "post_summary": _clean(post.get("summary") or post.get("content") or "")[:300],
        "source_kind": _clean(post.get("source_kind") or "") or _source_kind(post.get("source_url") or ""),
        "content_kind": _clean(post.get("content_kind") or "") or "summary",
        "word_count": int(post.get("word_count") or len(_body_text(post.get("content") or ""))),
        "quality_score": float(post.get("quality_score") or 0),
    }


def build_daily_bundle(uid):
    """给某个用户选今天最高分热点和一篇帖子；没有合格候选返回 None。"""
    topics = get_hot_topics()
    if not topics:
        return None
    ctx = _profile_context(uid)
    if not ctx.get("weights"):
        return None
    history = db.hot_topics_since(uid, 7)
    max_heat = max([_heat_number(t.get("hot")) for t in topics] or [0])
    # 临时把最大值挂到候选对象上，避免评分函数再扫一遍
    for t in topics:
        t["_max_heat"] = max_heat
    scored = []
    for idx, topic in enumerate(topics[:MAX_TOPICS]):
        item = _score_topic(topic, idx, min(len(topics), MAX_TOPICS), ctx, history)
        if item:
            scored.append(item)
    scored.sort(key=lambda x: x["score"], reverse=True)
    # 快速通道：只查本地缓存 + 官方额度，不先跑站外搜索，避免一次推送拖几十秒。
    for idx, item in enumerate(scored[:4]):
        post = _select_post(item["topic"], allow_global=False, uid=uid, allow_web=False)
        if not post:
            continue
        card = _card_for(post)
        if not card:
            continue
        return {
            "topic": item["topic"],
            "topic_key": item["key"],
            "score": item["score"],
            "cards": [card],
            "message": _message_for(item["topic"], card, post),
            "post_ids": [card["post_id"]],
            "source_kind": card.get("source_kind") or "",
            "content_kind": card.get("content_kind") or "",
            "word_count": int(card.get("word_count") or 0),
            "quality_score": float(card.get("quality_score") or 0),
        }
    # 慢速兜底：只对前两个话题跑站外专栏搜索/回答摘要。
    for idx, item in enumerate(scored[:2]):
        post = _select_post(item["topic"], allow_global=(idx < 1), uid=uid, allow_web=True)
        if not post:
            continue
        card = _card_for(post)
        if not card:
            continue
        return {
            "topic": item["topic"],
            "topic_key": item["key"],
            "score": item["score"],
            "cards": [card],
            "message": _message_for(item["topic"], card, post),
            "post_ids": [card["post_id"]],
            "source_kind": card.get("source_kind") or "",
            "content_kind": card.get("content_kind") or "",
            "word_count": int(card.get("word_count") or 0),
            "quality_score": float(card.get("quality_score") or 0),
        }
    return None


def _generic_score_topic(topic, rank, total, history):
    """没有画像时，只按热度、出圈度和去重挑，不再要求相关度。"""
    title = _clean(topic.get("title") or "")
    summary = _clean(topic.get("summary") or "")
    key = _norm_key(title)
    if not title or not key or _is_political(title + " " + summary) or _is_study_content(title + " " + summary):
        return None
    for old in history or []:
        old_key = _norm_key(old)
        if old_key and (old_key == key or old_key in key or key in old_key):
            return None
    rank_score = 1.0 - (float(rank) / max(1, total - 1)) if total > 1 else 1.0
    heat = _heat_number(topic.get("hot"))
    max_heat = float(topic.get("_max_heat") or 0)
    heat_score = min(1.0, heat / max_heat) if max_heat > 0 else rank_score
    H = 0.6 * rank_score + 0.4 * heat_score
    B = 0.85 if _has_word(title + " " + summary, _GENERAL_WORDS) else 0.35
    if H < 0.45 and B < 0.70:
        return None
    return {"topic": topic, "key": key, "score": round(0.5 * H + 0.3 * B + 0.2, 3)}


def build_generic_bundle(uid, max_tries=3):
    """没有画像/画像候选为空时，按热榜通用分兜底一篇。"""
    topics = get_hot_topics()
    if not topics:
        return None
    history = db.hot_topics_since(uid, 7)
    max_heat = max([_heat_number(t.get("hot")) for t in topics] or [0])
    for t in topics:
        t["_max_heat"] = max_heat
    scored = []
    total = min(len(topics), MAX_TOPICS)
    for idx, topic in enumerate(topics[:MAX_TOPICS]):
        item = _generic_score_topic(topic, idx, total, history)
        if item:
            scored.append(item)
    scored.sort(key=lambda x: x["score"], reverse=True)
    # 快速通道：缓存 + 官方额度；没有再做站外搜索。
    for item in scored[:max_tries]:
        post = _select_post(item["topic"], allow_global=False, uid=uid, allow_web=False)
        if not post:
            continue
        card = _card_for(post)
        if not card:
            continue
        return {
            "topic": item["topic"],
            "topic_key": item["key"],
            "score": item["score"],
            "cards": [card],
            "message": _message_for(item["topic"], card, post),
            "post_ids": [card["post_id"]],
            "source_kind": card.get("source_kind") or "",
            "content_kind": card.get("content_kind") or "",
            "word_count": int(card.get("word_count") or 0),
            "quality_score": float(card.get("quality_score") or 0),
        }
    for idx, item in enumerate(scored[:2]):
        post = _select_post(item["topic"], allow_global=(idx < 1), uid=uid, allow_web=True)
        if not post:
            continue
        card = _card_for(post)
        if not card:
            continue
        return {
            "topic": item["topic"],
            "topic_key": item["key"],
            "score": item["score"],
            "cards": [card],
            "message": _message_for(item["topic"], card, post),
            "post_ids": [card["post_id"]],
            "source_kind": card.get("source_kind") or "",
            "content_kind": card.get("content_kind") or "",
            "word_count": int(card.get("word_count") or 0),
            "quality_score": float(card.get("quality_score") or 0),
        }
    return None


def _web_queries(uid):
    """站外搜索兜底用的短 query；有画像时带一个画像相邻话题。"""
    out = []
    try:
        p = db.get_cocoon_profile(uid) or {}
        counts = p.get("topic_counts") if isinstance(p.get("topic_counts"), dict) else {}
        top = sorted(counts.items(), key=lambda kv: int(kv[1] or 0), reverse=True)[:2]
        for name, _n in top:
            name = _clean(name)[:20]
            if name:
                out.append("知乎 " + name + " 热门 帖子")
    except Exception:
        pass
    out += ["知乎 今日 热门 高赞 回答", "知乎 热榜 热议 话题"]
    return out[:4]


def build_web_bundle(uid):
    """热榜/官方搜索都不可用时的最后兜底：先找专栏，再用回答摘要。"""
    rows = []
    for q in _web_queries(uid):
        try:
            found = web_fallback.search_zhuanlan_web(q, limit=6, timeout=12) or []
        except Exception:
            found = []
        if not found:
            try:
                found = web_fallback.search_zhihu_web(q, limit=6, timeout=12) or []
            except Exception:
                found = []
        for r in found:
            if isinstance(r, dict):
                r = dict(r)
                r["_query"] = q
                rows.append(r)
        if len(rows) >= 6:
            break

    prepared = []
    for r in rows:
        q = _clean(r.get("_query") or "")
        got = _prepare_candidates([r], q)
        prepared.extend(got)
    if not prepared:
        return None
    columns = [r for r in prepared if r.get("_source_kind") == "zhuanlan"]
    answers = [r for r in prepared if r.get("_source_kind") != "zhuanlan"]
    best_col = max(columns, key=lambda x: x.get("_score") or 0) if columns else None
    best_ans = max(answers, key=lambda x: x.get("_score") or 0) if answers else None
    if best_col and _should_prefer_answer(uid, float(best_ans.get("_score") or 0) if best_ans else 0.0):
        best = best_ans
    else:
        best = best_col or best_ans
    if not best:
        return None
    card = _card_for(best)
    if not card:
        return None
    topic = {"title": _clean(best.get("title") or "知乎帖子")}
    return {
        "topic": topic,
        "topic_key": _norm_key(topic["title"]),
        "score": float(best.get("_score") or 0),
        "cards": [card],
        "message": _message_for(topic, card, best),
        "post_ids": [card["post_id"]],
        "source_kind": card.get("source_kind") or "",
        "content_kind": card.get("content_kind") or "",
        "word_count": int(card.get("word_count") or 0),
        "quality_score": float(card.get("quality_score") or 0),
    }


def build_push_bundle(uid, allow_hot_fallback=False):
    """每日推送统一入口：库存问题卡优先；默认不拿热榜凑数。

    allow_hot_fallback 只给“用户主动问今天读什么”用；每日首开传 False，
    库存没有匹配就安静跳过。
    """
    try:
        import stock_push
        bundle = stock_push.build_stock_bundle(uid)
    except Exception:
        bundle = None
    if bundle:
        return bundle
    if not allow_hot_fallback:
        return None
    bundle = build_daily_bundle(uid)
    if bundle:
        return bundle
    bundle = build_generic_bundle(uid)
    if bundle:
        return bundle
    return build_web_bundle(uid)


def build_share_bundle(uid):
    """用户主动要一篇时复用当天已推的；没有就按同一套推送链路现找一篇。"""
    today = _dt.date.today().strftime("%Y-%m-%d")
    try:
        row = db.hot_push_today(uid, today)
    except Exception:
        row = None
    if row:
        try:
            import json
            ids = json.loads(row.get("post_ids") or "[]")
        except Exception:
            ids = []
        posts = []
        for pid in ids:
            try:
                p = db.get_story_post(int(pid))
            except Exception:
                p = None
            if p and p.get("content"):
                posts.append(p)
        if posts:
            post = max(posts, key=lambda p: len(p.get("content") or ""))
            card = _card_from_post(post)
            if card:
                msg = _one_sentence(row.get("message") or "")
                if not msg or _MESSAGE_BAD_RE.search(msg) or not (14 <= len(msg) <= 100):
                    msg = _message_for({"title": row.get("topic_title") or card.get("title")},
                                       card, post)
                return {
                    "topic": {"title": row.get("topic_title") or card.get("title") or ""},
                    "topic_key": row.get("topic_key") or "",
                    "score": float(row.get("score") or 0),
                    "cards": [card],
                    "message": msg,
                    "post_ids": [card["post_id"]],
                    "source_kind": row.get("source_kind") or card.get("source_kind") or "",
                    "content_kind": row.get("content_kind") or card.get("content_kind") or "",
                    "word_count": int(row.get("word_count") or card.get("word_count") or 0),
                    "quality_score": float(row.get("quality_score") or card.get("quality_score") or 0),
                }
    return build_push_bundle(uid, allow_hot_fallback=True)

