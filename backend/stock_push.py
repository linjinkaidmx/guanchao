# -*- coding: utf-8 -*-
"""库存优先的每日推送。

原则：
- 只从 story_posts 里的知乎库存选，不把热榜当默认候选；
- 用户画像命中的领域占大头，少量走相邻领域，避免只推同一种声音；
- 允许摘要/问题进候选，不再用 800 字正文门槛把库存挡掉；
- 一次推一个“问题卡”，挂 2 到 3 条材料，而不是一篇孤零零的热榜新闻；
- 没有匹配就返回 None，宁可当天不推，也不拿通用热榜凑数。
"""
import datetime as _dt
import random
import re

import db

DOMAIN_ALIASES = {
    "教育": "教育与成长",
}

# 同领域之外的一跳；不做随机跨域，避免推成“另一个信息茧房”
ADJACENT = {
    "AI 与科技": ["就业与职场", "教育与成长", "社会与公共", "商业与消费"],
    "就业与职场": ["教育与成长", "AI 与科技", "城市与生活", "商业与消费"],
    "教育与成长": ["就业与职场", "关系与家庭", "身体与心理"],
    "城市与生活": ["社会与公共", "商业与消费", "关系与家庭"],
    "商业与消费": ["就业与职场", "城市与生活", "AI 与科技"],
    "社会与公共": ["城市与生活", "国际与局势", "性别与社会观念"],
    "文化与娱乐": ["性别与社会观念", "关系与家庭", "商业与消费"],
    "国际与局势": ["社会与公共", "商业与消费"],
    "关系与家庭": ["性别与社会观念", "身体与心理", "教育与成长"],
    "身体与心理": ["关系与家庭", "就业与职场", "教育与成长"],
    "性别与社会观念": ["关系与家庭", "社会与公共", "文化与娱乐"],
}

_MAX_CARDS = 3
_ADJACENT_PER_100 = 35  # 约 1/3 的推送走相邻领域

_BLOCK_RE = re.compile(
    r"(考研|统考|备考|复习|刷题|真题|押题|初试|复试|专业课|报录比|参考书|"
    r"招生简章|学习计划|错题|知识点|分数线|上岸|二战|保研|四六级|雅思|托福|GRE|408|"
    r"元首|总统|主席|总书记|首相|外交|军事|战争|核战争|领土|两岸|国台办|大选|制裁)"
)
# 教程/模板/清单类标题，和“不同观点”无关；库存里这类很多，推送时先挡掉
_LOW_VALUE_RE = re.compile(
    r"(怎么写|范文|模板|格式|流程|指南|攻略|清单|建议收藏|干货|盘点|大全|汇总|"
    r"教程|步骤|申请流程|最全|排名|必看|速看|一文搞清|一文读懂|完整版|"
    r"免费|育儿知识|怎么做|怎么选|策略|方法|技巧|秘诀|法则|大方面|告诉你|"
    r"揭秘|宝典|手册|必读|个免费)"
)


def _clean(text):
    return re.sub(r"\s+", " ", str(text or "")).strip()


def _body(text):
    return str(text or "").replace("\r\n", "\n").strip()


def _blocked(text):
    return bool(_BLOCK_RE.search(str(text or "")))


def _domain(name):
    name = _clean(name)
    return DOMAIN_ALIASES.get(name, name)


def _grams(text):
    clean = re.sub(r"[^\w\u4e00-\u9fff]", "", str(text or "").lower())
    # 问句模板不携带主题信息，先整段去掉，避免只因为“如何评价”被聚成一簇
    clean = re.sub(
        r"(如何评价|如何看待|怎么看待|怎样看待|如何看|为什么|如何|怎么|怎样|"
        r"有哪些|哪些|是否|什么|评价|看待)", "", clean)
    clean = re.sub(
        r"的|了|是|我|你|他|她|在|有|个|吗|呢|啊|吧|不|很|也|都|就|还|被|让|和|跟|对|能|会|要|想|说|去|来|做|好|这|那|什么|怎么",
        "", clean)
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


def _profile_weights(uid):
    try:
        p = db.get_cocoon_profile(uid) or {}
    except Exception:
        p = {}
    counts = p.get("topic_counts") if isinstance(p.get("topic_counts"), dict) else {}
    out = {}
    for name, n in counts.items():
        d = _domain(name)
        try:
            v = float(n or 0)
        except Exception:
            v = 0.0
        if d and v > 0:
            out[d] = out.get(d, 0.0) + v
    return out


def _load_stock(uid):
    """只取知乎库存；过滤备考/政治、已推过、被点不感兴趣的。"""
    try:
        rows = db.recent_story_posts(limit=300)
    except Exception:
        rows = []
    try:
        seen = db.hot_push_post_ids_since(uid, 14)
    except Exception:
        seen = set()
    try:
        fb_posts = db.push_feedback_post_ids(uid, 30)
    except Exception:
        fb_posts = set()
    try:
        fb_domains = db.push_feedback_domains(uid, 7, 2)
    except Exception:
        fb_domains = set()

    out = []
    for p in rows or []:
        domain = _domain(p.get("domain") or "")
        title = _clean(p.get("title") or "")
        body = _body(p.get("content") or "")
        url = _clean(p.get("source_url") or "")
        if not domain or not title or not url:
            continue
        if "zhihu.com" not in url or "bilibili" in url.lower():
            continue
        if str(p.get("source_kind") or "") not in ("zhihu", ""):
            continue
        if int(p.get("id") or 0) in seen or int(p.get("id") or 0) in fb_posts:
            continue
        if domain in fb_domains:
            continue
        if _LOW_VALUE_RE.search(title):
            continue
        if _blocked(title + " " + body[:300]):
            continue
        out.append(dict(p))
    return out


def _rank(p):
    """同一领域内优先问题，其次可读性和互动。没有 800 字门槛。"""
    body = _body(p.get("content") or "")
    q = 1.0 if str(p.get("content_kind") or "") == "question" else 0.0
    length = min(1.0, len(body) / 600.0)
    quality = min(1.0, float(p.get("quality_score") or 0))
    votes = min(1.0, float(p.get("vote_count") or 0) / 300.0)
    return 0.42 * q + 0.28 * length + 0.18 * quality + 0.12 * votes


def _pick_domain(weights, available, uid, date_key):
    """按画像权重选领域；约 35% 的日子走相邻领域。"""
    same = [(d, w) for d, w in weights.items() if d in available]
    if not same:
        return None, False
    rng = random.Random("%s:%s:stock" % (uid, date_key))
    if rng.randrange(100) < _ADJACENT_PER_100:
        adj = []
        for d, w in sorted(same, key=lambda kv: kv[1], reverse=True)[:2]:
            for a in ADJACENT.get(d, []):
                if a in available and a not in [x for x, _ in same]:
                    adj.append((a, max(0.2, w * 0.45)))
        if adj:
            total = sum(w for _, w in adj)
            r = rng.random() * total
            acc = 0.0
            for d, w in adj:
                acc += w
                if r <= acc:
                    return d, True
            return adj[-1][0], True
    total = sum(w for _, w in same)
    r = rng.random() * total
    acc = 0.0
    for d, w in same:
        acc += w
        if r <= acc:
            return d, False
    return same[-1][0], False


def _pick_group(posts):
    """同一领域内找标题真正相关的主题簇，再取 2 到 3 条。

    不能只按“同领域”硬拼：那会把「8 岁女儿在家教育」和「大学专业分类」
    拼成一张卡。这里先按标题重合找簇，簇不够就返回空，宁可当天不推。
    """
    if len(posts) < 2:
        return []
    best = None
    for anchor in posts:
        anchor_title = _clean(anchor.get("title") or "")
        members = []
        for p in posts:
            if int(p.get("id") or 0) == int(anchor.get("id") or 0):
                continue
            rel = _overlap(anchor_title, _clean(p.get("title") or ""))
            if rel >= 0.15:
                members.append((rel, _rank(p), p))
        if not members:
            continue
        members.sort(key=lambda x: (x[0], x[1]), reverse=True)
        top = members[:_MAX_CARDS - 1]
        score = _rank(anchor) + sum(x[1] for x in top) + 0.25 * top[0][0]
        # 有真正的问题做锚点时，稍微优先；但不牺牲相关性
        if str(anchor.get("content_kind") or "") == "question":
            score += 0.12
        if not best or score > best[0]:
            best = (score, anchor, top)
    if not best:
        return []
    _score, anchor, top = best
    group = [anchor] + [x[2] for x in top]
    return group


def _desc(p):
    title = _clean(p.get("title") or "")
    summary = _clean(p.get("summary") or "")
    body = _clean(p.get("content") or "")
    if summary and summary != title:
        return summary[:220]
    return body[:220]


def _card(p, reason):
    return {
        "type": "story",
        "post_id": int(p.get("id") or 0),
        "title": _clean(p.get("title") or "知乎帖子")[:200],
        "source_url": _clean(p.get("source_url") or ""),
        "source_author": _clean(p.get("source_author") or "")[:80],
        "post_summary": _desc(p),
        "source_kind": _clean(p.get("source_kind") or "") or "zhihu",
        "content_kind": _clean(p.get("content_kind") or "") or "excerpt",
        "word_count": int(p.get("word_count") or len(_body(p.get("content") or ""))),
        "quality_score": min(1.0, float(p.get("quality_score") or 0)),
        "domain": _clean(p.get("domain") or ""),
        "from_push": True,
        "push_reason": reason,
    }


def _message(domain, is_adjacent, cards):
    anchor_title = _clean((cards[0] or {}).get("title") or "")[:44]
    n = max(1, len(cards) - 1)
    lead = "往旁边一个领域看，" if is_adjacent else ""
    is_question = (str((cards[0] or {}).get("content_kind") or "") == "question"
                   or anchor_title.rstrip().endswith(("？", "?")))
    if is_question:
        title = anchor_title.rstrip("。！？!?")
        return "%s今天想聊一个问题：%s？我从库里挑了%d条材料，先看看哪种说法更站得住。" % (
            lead, title, n)
    return "%s今天翻到%d条关于「%s」的材料，角度不太一样，放这儿了。" % (
        lead, len(cards), domain)


def build_stock_bundle(uid):
    """库存优先的每日问题卡；没有匹配返回 None。"""
    weights = _profile_weights(uid)
    if not weights:
        return None
    posts = _load_stock(uid)
    if not posts:
        return None
    available = {_domain(p.get("domain") or "") for p in posts}
    date_key = _dt.date.today().strftime("%Y%m%d")
    domain, is_adjacent = _pick_domain(weights, available, uid, date_key)
    if not domain:
        return None
    group = _pick_group([p for p in posts if _domain(p.get("domain") or "") == domain])
    if len(group) < 2:
        # 该领域今天没有足够未读材料，试相邻领域，不跨到无关热榜
        for alt in ADJACENT.get(domain, []):
            if alt not in available:
                continue
            group = _pick_group([p for p in posts if _domain(p.get("domain") or "") == alt])
            if len(group) >= 2:
                domain, is_adjacent = alt, True
                break
    if len(group) < 2:
        return None

    anchor = group[0]
    cards = []
    for i, p in enumerate(group):
        if i == 0:
            reason = "往旁边看：%s" % domain if is_adjacent else "来自你关注的「%s」" % domain
        else:
            reason = "同一问题下的另一段材料"
        cards.append(_card(p, reason))
    msg = _message(domain, is_adjacent, cards)
    quality = sum(float(c.get("quality_score") or 0) for c in cards) / max(1, len(cards))
    return {
        "topic": {"title": _clean(anchor.get("title") or ""), "domain": domain,
                  "adjacent": bool(is_adjacent)},
        "topic_key": "stock:%s" % int(anchor.get("id") or 0),
        "score": round(0.55 + 0.45 * min(1.0, quality), 3),
        "cards": cards,
        "message": msg,
        "post_ids": [int(c.get("post_id") or 0) for c in cards],
        "source_kind": _clean(anchor.get("source_kind") or "") or "zhihu",
        "content_kind": _clean(anchor.get("content_kind") or "") or "excerpt",
        "word_count": int(anchor.get("word_count") or len(_body(anchor.get("content") or ""))),
        "quality_score": float(quality),
        "mode": "stock",
    }
