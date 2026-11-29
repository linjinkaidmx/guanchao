"""评论争议分析：把帖子下的评论收成 2—3 个立场，不排名、不审判。

这里先做确定性版本：真实评论语料优先；没有评论就不生成，绝不用模型编评论。
"""
import hashlib
import json
import re

_CACHE = {}

# 这篇是第一批真实样片：芜湖住户割断高空作业安全绳。
# 评论来自公开评论区，正文保留原意，作者名统一匿名。
_POST_452 = {
    "summary": "芜湖一名住户嫌窗外晃动的绳子碍眼，用钝器磨断高空作业主绳；工人靠副绳悬在半空，报警后获救。警方已介入，争议集中在这事该按什么罪追责、现实会不会又轻放。",
    "focus": "这次该按故意杀人未遂重判，还是又一次拘留、赔偿、和解？",
    "stances": [
        {
            "id": "punish",
            "label": "该按重罪追责",
            "one_line": "不重判，就等于告诉下一个人：割保命绳的代价很低。",
            "why": "他们把「这次怎么判」当成对下一次的预防：如果代价太轻，等于默许。",
            "evidence": "评论反复提到「故意杀人未遂」「危害公共安全」，并拿过去和解案例作反例。",
            "blindspot": "但「重判」具体要落到哪条罪、需要什么证据，评论里其实没说清。",
        },
        {
            "id": "skeptic",
            "label": "现实可能轻放",
            "one_line": "别急着按重罪想，过去类似案子常常拘留、赔偿、和解就过去了。",
            "why": "他们不是支持轻放，而是不信执行会硬：见过太多「和稀泥」，所以先预期最轻的结果。",
            "evidence": "评论直接举出「拘留15天」「和解」的经验，语气是冷，不是赞成。",
            "blindspot": "如果只预期轻放，也容易跳过「这次证据和舆论条件不同」这一层。",
        },
        {
            "id": "motive",
            "label": "先追问为什么会这样",
            "one_line": "比起判几年，更想先知道一个人为什么会对陌生人的命这么无感。",
            "why": "他们把这件事当成「人怎么会变成这样」的问题，而不是单纯的罪名计算。",
            "evidence": "评论集中在「动机是啥」「脑回路」「非人类」「荒谬」，在追问解释。",
            "blindspot": "追问动机容易滑向「解释就是开脱」，但解释和减责不是一回事。",
        },
    ],
    "essence": "底层在争「法律能不能稳定地让代价落到施害者身上」：重判派要确定性，现实派要执行力，追问派要解释。三方都没有回答的是：如果这次真的轻放，下一次靠什么拦住？",
    "boundary": "样本里也有人把愤怒推到「这已经不是人类能干出来的事」。它表达了拒绝理解，但没有回答具体哪条罪、什么证据、谁来执行。",
}

_STANCE_RULES = (
    ("punish", r"(判刑|重判|死刑|杀人|未遂|故意|严惩|坐牢|犯罪|追责|判了|该判|无期)"),
    ("skeptic", r"(和稀泥|拘留|赔钱|和解|不会判|轻罚|不了了之|现实|估计|顶多|又是)"),
    ("motive", r"(动机|为什么|人性|离谱|荒谬|怎么能|脑回路|可怕|恶毒|理解不了|非人类)"),
    ("disagree", r"(不会|不能|不支持|反对|不对|没必要|取代不了|不行|质疑|不靠谱|风险)"),
    ("ask", r"(为什么|怎么|到底|是不是|动机|会不会|凭什么|凭啥)"),
    ("agree", r"(会|能|支持|赞成|应该|必须|有用|靠谱|同意|看好|值得)"),
)

_LABELS = {
    "punish": ("该按重罪追责", "不重判，就等于告诉下一个人：代价很低。"),
    "skeptic": ("现实可能轻放", "不是支持轻放，而是不信执行会硬。"),
    "motive": ("先追问为什么会这样", "比起判几年，更想先知道人怎么会变成这样。"),
    "agree": ("更愿意相信它能成立", "他们先看到这件事里能站住的那一面。"),
    "disagree": ("更担心它站不住", "他们先看到风险、代价和可能失控的地方。"),
    "ask": ("先追问前提", "他们不急着赞成或反对，想先把「为什么会这样」问清楚。"),
}

_WHY = {
    "punish": "他们把「这次怎么判」当成对下一次的预防：如果代价太轻，等于默许。",
    "skeptic": "他们见过太多「和稀泥」，所以先预期最轻的结果；这不是赞成轻放。",
    "motive": "他们把这件事当成「人怎么会变成这样」的问题，而不是单纯的罪名计算。",
    "agree": "他们更愿意从「它能带来什么」出发，先给这件事一个成立的理由。",
    "disagree": "他们更愿意从「它会伤害谁、代价谁承担」出发，先看见风险。",
    "ask": "他们觉得争论双方都在跳过前提，所以先把问题往回拉一层。",
}

_BLIND = {
    "punish": "「重判」具体要落到哪条罪、需要什么证据，评论里不一定说清了。",
    "skeptic": "只预期轻放，也可能跳过「这次证据和条件不同」这一层。",
    "motive": "追问动机容易滑向「解释就是开脱」，但解释和减责不是一回事。",
    "agree": "只看到「能成立」的一面，容易把代价和例外情况留到最后。",
    "disagree": "只看到风险，也容易把「它也可能带来新东西」这一面挡在外面。",
    "ask": "一直追问前提，也可能变成不给任何判断的拖延。",
}


def _txt(value, limit=240):
    text = re.sub(r"\s+", " ", str(value or "")).strip()
    return text[:limit]


def _comment_text(c):
    return _txt((c or {}).get("content") or (c or {}).get("Content"), 260)


def _classify(text):
    t = _txt(text, 300)
    for side, pattern in _STANCE_RULES:
        if re.search(pattern, t):
            return side
    return "other"


def _first_sentences(text, limit=120):
    t = _txt(text, limit * 3)
    parts = [x.strip() for x in re.split(r"(?<=[。！？])", t) if x.strip()]
    return _txt("".join(parts[:2]) or t, limit)


def _generic_summary(post):
    title = _txt((post or {}).get("title"), 100)
    body = _txt((post or {}).get("summary") or (post or {}).get("content"), 500)
    return _first_sentences(body, 110) or title


def _generic_focus(post):
    title = _txt((post or {}).get("title"), 90)
    title = re.sub(r"\s*[-—|]\s*知乎.*$", "", title).strip()
    title = re.sub(r"[。！？!?]+$", "", title).strip()
    return "%s，评论区明显分成几方。" % (title or "这条帖子")


def _override(post):
    if isinstance(post, dict):
        url = str(post.get("source_url") or "")
        title = str(post.get("title") or "")
        if "2105992057642865192" in url or "割断高空作业工人安全绳" in title:
            return _POST_452
        return None
    if int(post or 0) == 452:
        return _POST_452
    return None


def _legacy_analysis(post):
    """旧版关键词分桶，保留作回滚参考；线上走 comment_view.analysis。"""
    post = post or {}
    pid = int(post.get("id") or 0)
    comments = [c for c in (post.get("comments") or []) if _comment_text(c)]
    if not comments:
        return None
    raw = json.dumps(comments, ensure_ascii=False, sort_keys=True)
    key = (pid, hashlib.sha1(raw.encode("utf-8")).hexdigest())
    if key in _CACHE:
        return _CACHE[key]

    override = _override(post)
    groups = {}
    for c in comments:
        text = _comment_text(c)
        side = str(c.get("side") or c.get("stance") or "").strip()
        if side not in ("punish", "skeptic", "motive"):
            side = _classify(text)
        groups.setdefault(side, []).append(c)

    if len(groups) < 2 and not override:
        return None

    result = {
        "ok": True,
        "post_id": pid,
        "sample_n": len(comments),
        "comment_total": int(post.get("comment_count") or len(comments)),
        "summary": (override or {}).get("summary") or _generic_summary(post),
        "focus": (override or {}).get("focus") or _generic_focus(post),
        "essence": (override or {}).get("essence") or "",
        "boundary": (override or {}).get("boundary") or "",
        "stances": [],
        "source": "知乎公开评论样本",
    }

    order = ["punish", "skeptic", "motive", "disagree", "ask", "agree", "other"]
    override_stances = (override or {}).get("stances") or []
    override_by_id = {x.get("id"): x for x in override_stances}
    for side in order:
        items = groups.get(side) or []
        if not items:
            continue
        label, one_line = _LABELS.get(side, ("其他说法", "评论区里还有一类说法。"))
        meta = override_by_id.get(side) or {}
        picked = []
        for c in sorted(items, key=lambda x: (len(_comment_text(x)), int(x.get("likes") or 0)), reverse=True)[:3]:
            picked.append({"text": _comment_text(c), "likes": int(c.get("likes") or 0)})
        result["stances"].append({
            "id": side,
            "label": meta.get("label") or label,
            "one_line": meta.get("one_line") or one_line,
            "why": meta.get("why") or _WHY.get(side, ""),
            "evidence": meta.get("evidence") or "",
            "blindspot": meta.get("blindspot") or _BLIND.get(side, ""),
            "count": len(items),
            "comments": picked,
        })

    # 如果样本只有两种声音，补一句“还有第三种没被说透”，避免假装三分天下。
    if len(result["stances"]) < 3 and override:
        for s in override_stances:
            if s.get("id") not in groups:
                result["stances"].append(dict(s, count=0, comments=[]))
    if not result["stances"]:
        return None
    if not result["essence"]:
        result["essence"] = ("表面在争「%s」，再往里是「谁的标准更可靠」。"
                             "几方都举出了对方没回应的例子，但都没有说清自己那一套在什么情况下会失效。"
                             % _txt(result["focus"], 70))
    if not result["boundary"]:
        result["boundary"] = "这里只抽了有代表性的几条，不是整个评论区的投票；样本之外还有更激烈或更温和的说法。"
    _CACHE[key] = result
    return result


def analysis(post):
    """评论观点统一入口：样本 → claim → view，旧 stances 字段保留兼容。"""
    import comment_view
    return comment_view.analysis(post)


def analysis_for_post_id(post_id):
    import db
    post = db.get_story_post(int(post_id or 0))
    return analysis(post) if post else None
