# -*- coding: utf-8 -*-
"""评论观点：把真实评论收成 1—4 个可扫读的“面”。

边界：
- 只用帖子下已有的真实评论，不生成评论、不投票、不排名；
- 关键词/规则只做 P0 抽取兜底，真正上线可换成模型批量抽 claim；
- 观点数按真实聚类结果展示，只有一面就承认一面；
- 输出同时保留 views（新）与 stances（旧字段兼容）。
"""
import hashlib
import json
import logging
import re

log = logging.getLogger("comment_view")

MAX_SAMPLE = 60

_REASON_RULES = (
    ("deterrence", r"(下一次|下次|以后|还会|效仿|示范|纵容|默许|代价太低|不敢|轻放|重判|判刑|死刑|严惩|判了|追责|无期|坐牢)"),
    ("execution", r"(和解|拘留|赔钱|轻罚|和稀泥|不了了之|顶多|现实|执行|不会判|判不了|又是|轻放)"),
    ("motive", r"(动机|为什么|人性|离谱|荒谬|怎么能|脑回路|可怕|恶毒|理解不了|非人类|怎么会|心理)"),
    ("rule", r"(哪条罪|什么罪|定罪|定性|条款|证据|法律|危害公共安全|故意杀人|谋杀|未遂|犯罪|罪)"),
    ("cost", r"(代价|谁承担|赔偿|赔|家属|损失|后果|责任)"),
    ("support", r"(支持|赞成|同意|有用|靠谱|看好|值得|应该|必须)"),
    ("risk", r"(反对|不同意|不支持|风险|担心|不靠谱|站不住|不行|质疑|没必要)"),
    ("emotion", r"(愤怒|气死|恶心|恐怖|畜生|人渣|该死|无语|不是人)"),
)

_REASON_META = {
    "deterrence": (
        "该追责",
        "怕这次轻轻放下，下一次还会有人这么做。",
        "重判具体要落到哪条罪、要什么证据，评论里没说清。",
    ),
    "execution": (
        "不信执行会硬",
        "不是支持轻放，而是见过太多和解、拘留、赔钱了事。",
        "只预期轻放，也可能跳过「这次证据和条件不同」这一层。",
    ),
    "motive": (
        "先追问为什么",
        "比起判几年，更想知道一个人为什么会对陌生人的命这么无感。",
        "追问动机容易滑向「解释就是开脱」，但解释和减责不是一回事。",
    ),
    "rule": (
        "先问怎么定性",
        "他们不急着喊重判，先问该按哪条罪、需要什么证据。",
        "一直抠定性，也可能把「这次到底该不该重」拖没了。",
    ),
    "cost": (
        "谁承担代价",
        "他们先看这件事最后落到谁头上、代价由谁付。",
        "只算代价，也可能漏掉「规则本身能不能立住」这一层。",
    ),
    "support": (
        "先看到能成立的一面",
        "他们更愿意从「它能带来什么」出发，先给这件事一个成立的理由。",
        "只看到能成立的一面，容易把代价和例外情况留到最后。",
    ),
    "risk": (
        "先看到风险",
        "他们更愿意从「它会伤害谁、代价谁承担」出发，先看见风险。",
        "只看到风险，也容易把「它也可能带来新东西」这一面挡在外面。",
    ),
    "emotion": (
        "情绪先顶上",
        "他们先表达愤怒和恐惧，还没有把它收成一条具体主张。",
        "情绪能说明痛感，但不能单独回答「该怎么做」。",
    ),
    "other": (
        "另一种说法",
        "评论区里还有一类不好归并的说法。",
        "样本太少，暂时看不出它真正在担心什么。",
    ),
}

_BAD_RE = re.compile(r"(广告|加微信|加V|私信|扫码|优惠券|带货|软文|公众号|知识星球)")

_MAX_MODEL_COMMENTS = 60

_MODEL_VIEW_SYSTEM = """你是「观潮」的评论归纳员：把一篇帖子下的真实评论，收成 1—4 个「面」。

规则：
1. 一个面 = 一类人真正在担心什么、想争什么，不是某一句话的复述。
2. 最多 4 个面，最少 1 个；只有一种声音就只给一个面，不硬凑三方。
3. 纯情绪表达（愤怒、骂人、无语）不是立场，最多写进某一面的 concern，不要单独成面。
4. 每个面给 1—2 条「原句」，必须是评论里逐字存在的句子，不许改写、不许编造。
5. label ≤10 字；one_line ≤30 字；concern ≤40 字；blindspot ≤40 字。
6. 不排名、不投票、不写「大多数人都」；样本不等于全体。
7. 只使用用户给的评论样本，不补外部事实、数字、人名。

只输出 JSON，不要 Markdown：
{"views":[{"label":"","one_line":"","concern":"","blindspot":"","quotes":["",""]}],
 "focus":"评论区主要在争什么，一句话",
 "essence":"这几面共同没回答的是什么，一句话",
 "boundary":"样本边界，一句话"}"""


def _txt(value, limit=300):
    text = re.sub(r"\s+", " ", str(value or "")).strip()
    text = re.sub(r"\[\d+\]", "", text)
    text = re.sub(r"([。！？!?])\1+", r"\1", text)
    return text[:limit]


def _norm(text):
    text = _txt(text, 500)
    text = re.sub(r"https?://\S+", "", text)
    text = re.sub(r"[，。！？、；：,.!?;:\"'“”‘’（）()《》<>]", "", text)
    return re.sub(r"\s+", "", text).lower()


def _snippet(text, limit=64):
    text = _txt(text, limit * 2)
    if len(text) <= limit:
        return text
    cut = re.split(r"(?<=[。！？!?；])", text)
    out = ""
    for part in cut:
        if len(out) + len(part) > limit:
            break
        out += part
    return (out or text[:limit]).strip() + ("…" if len(text) > limit else "")


def _reason_of(text):
    text = _txt(text, 400)
    for reason, pattern in _REASON_RULES:
        if re.search(pattern, text):
            return reason
    return "other"


def _comments(post):
    raw = [c for c in ((post or {}).get("comments") or []) if isinstance(c, dict)]
    out, seen = [], set()
    for idx, c in enumerate(raw):
        text = _txt(c.get("content") or c.get("Content"), 500)
        if len(text) < 4 or _BAD_RE.search(text):
            continue
        key = _norm(text)
        if not key or key in seen:
            continue
        seen.add(key)
        out.append({
            "id": "c%d" % (idx + 1),
            "text": text,
            "likes": int(c.get("likes") or 0),
            "reason": _reason_of(text),
        })
    return out[:MAX_SAMPLE]


def _legacy_side(text):
    try:
        from comment_debate import _classify
        return _classify(text)
    except Exception:
        return ""


def _seed_for(post):
    title = str((post or {}).get("title") or "")
    url = str((post or {}).get("source_url") or "")
    if "2105992057642865192" in url or "割断高空作业工人安全绳" in title:
        from comment_debate import _POST_452
        return _POST_452
    return None


def _pick_quotes(comments, limit=3):
    picked = sorted(comments, key=lambda c: (len(c.get("text") or ""), int(c.get("likes") or 0)),
                    reverse=True)[:limit]
    return [{"text": _snippet(c.get("text"), 80), "likes": int(c.get("likes") or 0)} for c in picked]


def _view(side, label, one_line, concern, evidence, blindspot, comments):
    quotes = _pick_quotes(comments)
    count = len(comments)
    return {
        "id": side,
        "label": label,
        "one_line": one_line,
        "concern": concern,
        "why": concern,
        "evidence": evidence,
        "blindspot": blindspot,
        "count": count,
        "comments": quotes,
        "quotes": quotes,
        "confidence": round(min(1.0, count / 3.0), 2),
    }


def _seed_views(post, comments):
    seed = _seed_for(post)
    if not seed:
        return None
    by_side = {}
    for c in comments:
        side = _legacy_side(c["text"])
        if side in ("punish", "skeptic", "motive"):
            by_side.setdefault(side, []).append(c)
    views = []
    for s in seed.get("stances") or []:
        sid = str(s.get("id") or "")
        view = _view(
            sid,
            s.get("label") or "一种说法",
            s.get("one_line") or "",
            s.get("why") or "",
            s.get("evidence") or "",
            s.get("blindspot") or "",
            by_side.get(sid) or [],
        )
        view["source"] = "seed"
        views.append(view)
    return {
        "views": views or None,
        "focus": seed.get("focus") or "",
        "essence": seed.get("essence") or "",
        "boundary": seed.get("boundary") or "",
        "demo_sample": True,
    }


def _generic_views(comments):
    groups = {}
    for c in comments:
        groups.setdefault(c["reason"], []).append(c)
    candidates = [(k, v) for k, v in groups.items() if len(v) >= 2]
    if not candidates:
        candidates = [(k, v) for k, v in groups.items() if len(v) >= 1]
    candidates.sort(key=lambda kv: len(kv[1]), reverse=True)
    views = []
    for reason, items in candidates[:4]:
        label, concern, blindspot = _REASON_META.get(reason, _REASON_META["other"])
        items = sorted(items, key=lambda c: (int(c.get("likes") or 0), len(c.get("text") or "")),
                       reverse=True)
        rep = _snippet(items[0].get("text"), 72)
        evidence = "评论里反复出现：%s" % _snippet(rep, 44)
        views.append(_view(reason, label, rep, concern, evidence, blindspot, items))
    return views


def _model_views(post, comments):
    """用模型抽 1—4 个面；任何环节失败返回 None，由关键词规则兜底。

    防编造：每个面至少要有 1 条原句能在真实评论里逐字命中，否则整面丢弃。
    """
    try:
        import service
        if getattr(service, "MOCK", False):
            return None
        sample = sorted(comments, key=lambda c: int(c.get("likes") or 0), reverse=True)[
            :_MAX_MODEL_COMMENTS]
        payload = [{"i": i + 1, "likes": int(c.get("likes") or 0),
                    "text": _txt(c.get("text"), 120)} for i, c in enumerate(sample)]
        user = "帖子标题：%s\n真实评论样本（共 %d 条）：\n%s" % (
            _txt((post or {}).get("title"), 90) or "（无）",
            len(payload), json.dumps(payload, ensure_ascii=False))
        raw = service.chat_text(
            [{"role": "system", "content": _MODEL_VIEW_SYSTEM},
             {"role": "user", "content": user}],
            temperature=0.3, slot=getattr(service, "COMPANION_AUX_SLOT", None), timeout=45)
        data = service.extract_json(raw or "")
    except Exception:
        log.exception("model views failed")
        return None
    if not isinstance(data, dict):
        return None
    raw_views = data.get("views")
    if not isinstance(raw_views, list) or not raw_views:
        return None

    views = []
    for idx, item in enumerate(raw_views[:4]):
        if not isinstance(item, dict):
            continue
        label = _txt(item.get("label"), 10)
        one_line = _txt(item.get("one_line"), 30)
        if not label or not one_line:
            continue
        quotes = item.get("quotes") if isinstance(item.get("quotes"), list) else []
        matched, good = [], []
        for q in quotes:
            q = _txt(q, 120)
            if not q:
                continue
            owner = next((c for c in comments if q in (c.get("text") or "")), None)
            if owner is None:
                continue
            good.append(_snippet(owner.get("text"), 80))
            if owner not in matched:
                matched.append(owner)
        if not matched:
            continue          # 原句一条都对不上，说明这一面是编的
        views.append(_view(
            "m%d" % (idx + 1), label, one_line,
            _txt(item.get("concern"), 40),
            "评论里反复出现：%s" % _snippet(good[0], 44),
            _txt(item.get("blindspot"), 40), matched))
    if not views:
        return None
    return {
        "views": views,
        "focus": _txt(data.get("focus"), 70),
        "essence": _txt(data.get("essence"), 90),
        "boundary": _txt(data.get("boundary"), 100),
    }


def _focus(post, views):
    title = _txt((post or {}).get("title"), 90)
    title = re.sub(r"\s*[-—|]\s*知乎.*$", "", title).strip()
    if len(views) >= 2:
        return "评论区主要在争「%s」，还是「%s」？" % (views[0]["label"], views[1]["label"])
    if views:
        return "评论区主要只有一面：%s。" % views[0]["label"]
    return "%s，评论区暂时没有形成明确观点。" % (title or "这条帖子")


def _summary(post):
    body = _txt((post or {}).get("summary") or (post or {}).get("content"), 120)
    return body or _txt((post or {}).get("title"), 100)


def _content_hash(comments):
    # v3：评论观点改为模型抽取（v2 是关键词规则版）。版本号变化会让旧缓存失效，
    # 上线后已缓存的帖子会重新生成一次。
    raw = json.dumps({"v": 3, "texts": [c.get("text") for c in comments]},
                     ensure_ascii=False, sort_keys=True)
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()


def analysis(post):
    """返回评论观点；没有真实评论或不足一条观点时返回 None。"""
    post = post or {}
    pid = int(post.get("id") or 0)
    comments = _comments(post)
    if not comments:
        return None
    chash = _content_hash(comments)

    if pid:
        try:
            import db
            cached = db.get_comment_view(pid, chash)
            if cached and cached.get("views"):
                cached.setdefault("demo_sample", cached.get("view_source") == "seed")
                if cached.get("demo_sample"):
                    for view in cached["views"]:
                        if isinstance(view, dict):
                            view.setdefault("source", "seed")
                return cached
        except Exception:
            pass

    seed = _seed_views(post, comments)
    views = (seed or {}).get("views") or []
    extra = {}
    view_source = "seed" if views else ""
    if not views:
        model = _model_views(post, comments)
        if model:
            views = model.get("views") or []
            if views:
                extra = model
                view_source = "model"
    if not views:
        views = _generic_views(comments)
        view_source = "rule"
    if not views:
        return None

    # 观点数按真实结果展示，不强行补成三方
    total = int(post.get("comment_count") or len(comments))
    labeled_n = sum(int(v.get("count") or 0) for v in views)
    result = {
        "ok": True,
        "post_id": pid,
        "sample_n": len(comments),
        "comment_total": total,
        "summary": _summary(post),
        "focus": (seed or {}).get("focus") or extra.get("focus") or _focus(post, views),
        "essence": (seed or {}).get("essence") or extra.get("essence") or
                   "几面其实都在追问：这件事该由谁承担代价，代价能不能真的落下来。",
        "boundary": (seed or {}).get("boundary") or extra.get("boundary") or
                    "这里只抽了有代表性的几条，不是整个评论区的投票；样本之外还有更激烈或更温和的说法。",
        "views": views,
        "stances": views,
        "view_source": view_source,
        # A2：人工校验样片必须自报身份，下游（前端/coach）不能把它当本帖真实评论聚类
        "demo_sample": bool(seed),
        "coverage": {
            "sample_n": len(comments),
            "labeled_n": labeled_n,
            "view_count": len(views),
            "labeled_ratio": round(min(1.0, labeled_n / max(1, len(comments))), 2),
        },
        "source": "知乎公开评论样本",
    }
    if seed:
        result["source"] = "知乎公开评论样本 · 人工校验样片"
    elif view_source == "model":
        result["source"] = "知乎公开评论样本 · 模型归纳"
    elif view_source == "rule":
        result["source"] = "知乎公开评论样本 · 规则兜底"
    if pid:
        try:
            import db
            db.save_comment_view(pid, chash, result, len(comments), total)
        except Exception:
            pass
    return result


def analysis_for_post_id(post_id):
    import db
    post = db.get_story_post(int(post_id or 0))
    return analysis(post) if post else None
