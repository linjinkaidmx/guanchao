# -*- coding: utf-8 -*-
"""读帖共思：单篇帖子回到对话页后的多轮思辨会话。

边界：
- 一次只聊一篇帖子；只使用标题/正文或摘要，以及系统给的评论观点；
- Agent 按 post-talk Skill 判断帖子类型、锚点、用户定位、论证链和根源；
- 代码只做阶段校验、状态记录和确定性兜底，不替 Agent 写分析；
- 有立场才拆立场，有站队才问站队；没有立场不硬造，没有评论不硬造反方；
- 最多 6 轮用户发言，说够就收；结束时回扣唯一总问题，给出带条件的答案。
"""
import logging
import os
import re

import service
import skill_loader

log = logging.getLogger("post_talk")

MAX_USER_TURNS = 6
# 总问题来源开关：1=允许模型修正模板兜底的总问题（默认），0=维持旧行为（模板一旦写入就锁死）
_CORE_FROM_MODEL = os.environ.get("CORE_QUESTION_FROM_MODEL", "1").strip() != "0"
STAGES = ("open", "anchor", "stance", "opponent", "logic", "root", "close")
_STAGE_ORDER = {name: i for i, name in enumerate(STAGES)}

_STOP_RE = re.compile(
    r"(不想聊|别问了|先到这里|先到这|算了|不聊了|停止|结束吧|就到这|直接给答案|说结论|别绕了)"
)
# 用户在催结论：至少聊满 3 轮才允许借此提前收束，避免第 2 轮刚讲现实处境就被掐断
_ASK_CLOSE_RE = re.compile(
    r"(所以呢|然后呢|那又怎样|那又如何|说人话|讲人话|到底.{0,4}意思|结论呢|结论是什么|有什么用|有啥用|跟我有什么关系)"
)
_GENERIC_CLOSE_PATTERNS = (
    "在原文说到的条件下可用",
    "出了这个边界，就要重新验证",
    "如果前提变了，它就要改",
    "这篇的材料只能把结论推到这一步",
    "不能单独证明所有人都如此",
    "而不是先判哪一方好坏",
)


def _is_generic_close(reply: str) -> bool:
    s = str(reply or "")
    return any(p in s for p in _GENERIC_CLOSE_PATTERNS)
_QUESTION_RE = re.compile(r"(求助|想问|有没有人|怎么办|该怎么|该不该|能不能帮我|怎么选|正常吗)")
_CLAIM_RE = re.compile(
    r"(我认为|我觉得|在我看来|本质上|说到底|说明了|意味着|应该|必须|不应该|不能|"
    r"正确|错误|真正的问题|问题在于|而在于|不是.{0,20}而是)"
)
_STRONG_CLAIM_RE = re.compile(
    r"(我认为|我觉得|在我看来|本质上|说到底|真正的问题|问题在于|而在于|不是.{0,20}而是)"
)
_EXPERIENCE_RE = re.compile(
    r"(我的|当时|后来|那年|那天|我才发现|亲身|经历过|我遇到|我经历|我身边)"
)
_INFO_RE = re.compile(r"(方法|步骤|数据|测评|推荐|清单|对比|教程|指南|原理|技巧|结论|样本|实测)")
_EVENT_RE = re.compile(r"(近日|据报道|发生|事件|回应|通报|警方|公司|时间|现场|当事人|新闻)")

_OPEN_QUESTIONS = {
    "event": "你读完最在意的是哪一环？",
    "claim": "你读完最想先拆的是他的结论，还是他的理由？",
    "experience": "你读完最在意的是这段经历本身，还是它想说明的结论？",
    "information": "你读完最想先确认的是它的可靠性，还是适用边界？",
    "question": "你读完最在意的是作者卡住的那一步吗？",
}

_CORE_QUESTIONS = {
    "event": "这件事最该先被解释清楚的是哪一环？",
    "claim": "作者这个结论，真能从他给的材料里推出来吗？",
    "experience": "这段经历能支持作者想下的结论吗，还是只能说明一个个案？",
    "information": "这个结论或者方法，在什么条件下成立，边界在哪？",
    "question": "这个问题真正卡住的，是信息、目标，还是代价？",
}


def _txt(value, limit=300):
    if isinstance(value, (list, tuple)):
        value = "；".join(str(x).strip() for x in value if str(x).strip())
    text = re.sub(r"\s+", " ", str(value or "")).strip()
    text = re.sub(r"\[\d+\]", "", text)
    text = re.sub(r"([。！？!?])\1+", r"\1", text)
    text = re.sub(r"(?<=[。！？])\s+", "", text)
    return text[:limit]


def _question_count(text):
    return (text or "").count("？") + (text or "").count("?")


def _keep_one_question(reply, limit=260):
    """非收束轮只留一个问句：多问号不再整条打回 fallback。

    保留第一个问句，删掉其后的问句，非问句（结论、让步、观察）照留。
    """
    text = _txt(reply, limit + 80)
    if _question_count(text) <= 1:
        return text[:limit]
    pos = min([i for i in (text.find("？"), text.find("?")) if i >= 0] or [len(text)])
    head = text[:pos + 1]
    tail = text[pos + 1:]
    keep = "".join(p for p in re.split(r"(?<=[。！？!?])", tail)
                   if p and "？" not in p and "?" not in p)
    return (head + keep).strip()[:limit]


def _sentence_cut(text, limit=60):
    s = _txt(text, limit + 12)
    if len(s) <= limit:
        return s
    parts = re.split(r"(?<=[。！？；])", s)
    out = ""
    for part in parts:
        if len(out) + len(part) > limit:
            break
        out += part
    return (out or s[:limit]).strip()


def _clean_title(post):
    title = _txt((post or {}).get("title"), 100)
    title = re.sub(r"\s*[-—|]\s*知乎.*$", "", title).strip()
    return re.sub(r"[。！？!?]+$", "", title).strip() or "这篇帖子"


def _body(post, limit=2600):
    return _txt((post or {}).get("content") or (post or {}).get("summary"), limit)


def _post_sentence(post, limit=55):
    body = _body(post, 1200)
    parts = [x.strip() for x in re.split(r"(?<=[。！？])", body) if len(x.strip()) >= 12]
    return _sentence_cut(parts[0] if parts else _clean_title(post), limit)


def _comment_views(post):
    try:
        import comment_view
        return ((comment_view.analysis(post) or {}).get("views") or [])
    except Exception:
        return []


def _view_text(view):
    label = _txt((view or {}).get("label"), 30)
    one_line = _txt((view or {}).get("one_line"), 80)
    if label and one_line:
        return "「%s」：%s" % (label, one_line)
    return one_line or label


def _brief(post, limit=2600, include_views=False):
    title = _clean_title(post)
    body = _body(post, limit)
    kind = str((post or {}).get("content_kind") or "").strip()
    text = "标题：%s\n类型：%s\n正文或摘要：%s" % (title, kind or "未知", body)
    if include_views:
        views = _comment_views(post)
        if views:
            lines = ["评论观点（只作背景，不要复述成结论）："]
            for v in views[:4]:
                lines.append("- %s" % _view_text(v))
            text += "\n\n" + "\n".join(lines)
    return text


def _classify_post(post):
    """按作者写这篇的主要意图判断类型；只用于内部选锚点。"""
    title = _clean_title(post)
    body = _body(post, 1200)
    head = title + "。" + body[:500]
    if _QUESTION_RE.search(head):
        return "question"
    if _STRONG_CLAIM_RE.search(head):
        return "claim"
    claim_hits = len(_CLAIM_RE.findall(head))
    info_hits = len(_INFO_RE.findall(head))
    exp_hits = len(_EXPERIENCE_RE.findall(head))
    event_hits = len(_EVENT_RE.findall(head))
    if claim_hits >= 2:
        return "claim"
    if info_hits >= 2 and info_hits > exp_hits:
        return "information"
    if exp_hits >= 2 and exp_hits >= event_hits:
        return "experience"
    if event_hits >= 1:
        return "event"
    if claim_hits >= 1:
        return "claim"
    return "event"


def _post_stance(post, shape):
    body = _body(post, 800)
    if shape == "claim":
        return "clear"
    if shape == "experience":
        return "implicit"
    if shape == "information" and re.search(r"(应该|最好|推荐|必须|结论是|说明)", body):
        return "implicit"
    return "none"


def _comment_stance(post):
    views = _comment_views(post)
    if len(views) >= 2:
        return "multi"
    if len(views) == 1:
        return "single"
    return "none"


def _claim_sentence(post):
    body = _body(post, 800)
    for part in re.split(r"(?<=[。！？])", body):
        part = part.strip()
        if part and _CLAIM_RE.search(part):
            return _sentence_cut(part, 62)
    return _post_sentence(post, 62)


def _anchor_text(post, shape):
    title = _clean_title(post)
    if shape == "claim":
        return "作者的主张是：%s" % _claim_sentence(post).rstrip("。！？!?")
    if shape == "experience":
        return "作者讲的是自己经历：%s，想说明一个结论" % _post_sentence(post, 48).rstrip("。！？!?")
    if shape == "information":
        return "这篇给出的是：%s，重点在方法和适用条件" % _post_sentence(post, 52).rstrip("。！？!?")
    if shape == "question":
        return "作者真正想问的是：%s" % _sentence_cut(title, 42).rstrip("。！？!?")
    return "作者没有明显站边，重点在陈述：%s" % _post_sentence(post, 52).rstrip("。！？!?")


def _core_question(shape):
    return _CORE_QUESTIONS.get(shape) or _CORE_QUESTIONS["event"]


def _open_question(shape):
    return _OPEN_QUESTIONS.get(shape) or _OPEN_QUESTIONS["event"]


def _fallback_intro(post):
    shape = _classify_post(post)
    post_stance = _post_stance(post, shape)
    comment_stance = _comment_stance(post)
    anchor = _anchor_text(post, shape)
    core_question = _core_question(shape)
    title = _clean_title(post)
    body = _body(post, 900)
    views = _comment_views(post)
    view_hint = ""
    if comment_stance == "multi":
        labels = "、".join("「%s」" % _txt(v.get("label"), 14) for v in views[:2])
        view_hint = "评论里大致有%s两种反应，先放着，不急着选。" % labels
    elif comment_stance == "single":
        view_hint = "评论里还有一种反应是「%s」。" % _txt(views[0].get("label"), 18)
    if str((post or {}).get("content_kind") or "") == "summary":
        summary = _sentence_cut(body, 70) if body else "我这边只拿到了标题和摘要。"
        reply = "这篇我这边只读到摘要：%s。%s。%s" % (summary, anchor, view_hint)
    else:
        sentences = [x.strip() for x in re.split(r"(?<=[。！？])", body) if len(x.strip()) >= 12]
        summary = _sentence_cut("".join(sentences[:2]), 70) if sentences else _sentence_cut(title, 40)
        reply = "刚看完《%s》。这篇主要在讲：%s。%s。%s" % (
            _sentence_cut(title, 46), summary, anchor, view_hint)
    reply = "%s真正要回答的是「%s」。%s" % (reply, core_question.rstrip("？?！!"), _open_question(shape))
    return {
        "reply": _txt(reply, 300),
        "stage": "open",
        "done": False,
        "post_shape": shape,
        "post_stance": post_stance,
        "comment_stance": comment_stance,
        "anchor": anchor,
        "core_question": core_question,
        "core_question_source": "template",
    }


_STAGE_H3 = {
    "open": "1. open",
    "anchor": "2. anchor",
    "stance": "3. stance",
    "opponent": "4. opponent",
    "logic": "5. logic",
    "root": "6. root",
    "close": "7. close",
}


def _slice_post_skill(skill, stage):
    if not skill:
        return ""
    h3_key = _STAGE_H3.get(stage)
    if stage == "open":
        keep = ("第一原则", "输出协议", "第一步", "第二步", "七个阶段", "硬规则")
    else:
        keep = ["深度底线", "结论的四层", "输出协议", "七个阶段", "硬规则"]
        if stage in ("stance", "opponent"):
            keep.append("三种特殊情形")
    return skill_loader.slice_markdown(skill, keep, {"七个阶段": (h3_key,)} if h3_key else None)


def _thinking_lens_block():
    lens = skill_loader.read_skill_slice("thinking-lens", ("三个核心动作", "四个盲点", "使用边界"))
    return ("\n\n【结构归因视角（thinking-lens）】\n" + lens) if lens else ""


def _intro_system(skill):
    return (
        "你是刘看山。用户刚从阅读器点「和看山聊聊」，现在在对话页。\n"
        "严格按项目 Skill 的 open 阶段执行：先判断帖子类型（event/claim/experience/information/question），"
        "再选锚点；如果作者没有明显立场，不要硬造「作者这边」。"
        "用 1—2 句概括这篇在讲什么；如果系统给了评论观点，只用一句话点出 1—2 个说法作为参照；"
        "然后抛出唯一总问题（用「」写成陈述句，不写问号），最后只问一个交互问题。\n"
        "只输出 JSON，不要 Markdown、不要解释：\n"
        '{"reply":"一条消息，220字内，只能有一个问号",'
        '"post_shape":"event|claim|experience|information|question",'
        '"post_stance":"clear|implicit|none",'
        '"comment_stance":"multi|single|none",'
        '"anchor":"一句话",'
        '"core_question":"唯一总问题"}\n\n'
        "硬边界：\n"
        "1. 只使用帖子标题、正文/摘要和系统给的评论观点，不补外部事实、数字、人物；\n"
        "2. 如果类型是 summary，必须说明「我这边只读到摘要」，不假装读过全文；\n"
        "3. 评论观点只作参照，不冒充原文事实；不一次倒完，不列点，不写成「正方 / 反方」；\n"
        "4. 不默认每篇帖子都有立场；没有立场就锚定事件、经历、信息或问题；\n"
        "5. 不逼用户必须选边；开场只问「你读完最在意哪一点」这一类问题，不问「你支持哪一边」；\n"
        "6. 不要出现「辩论、反方、输赢、想法卡」。\n\n"
        "【产品 Skill】\n" + _slice_post_skill(skill, "open")[:12000]
    )


def intro(post, skill=""):
    """生成一条开场消息：类型 + 锚点 + 唯一总问题 + 一个开放问题。"""
    fallback = _fallback_intro(post)
    if not _body(post, 300):
        return fallback
    try:
        raw = service.chat_text(
            [{"role": "system", "content": _intro_system(skill)},
             {"role": "user", "content": "请为这篇帖子写开场：\n" + _brief(post, include_views=True)}],
            temperature=0.55,
            slot=getattr(service, "COMPANION_AUX_SLOT", None),
            timeout=50,
        )
        data = service.extract_json(raw or "") or {}
        if not isinstance(data, dict):
            return fallback
        reply = _txt(data.get("reply"), 260)
        if not reply or ("？" not in reply and "?" not in reply):
            return fallback
        if (reply.count("？") + reply.count("?")) > 1:
            return fallback
        shape = str(data.get("post_shape") or "").strip()
        if shape not in ("event", "claim", "experience", "information", "question"):
            shape = fallback["post_shape"]
        post_stance = str(data.get("post_stance") or "").strip()
        if post_stance not in ("clear", "implicit", "none"):
            post_stance = fallback["post_stance"]
        comment_stance = str(data.get("comment_stance") or "").strip()
        if comment_stance not in ("multi", "single", "none"):
            comment_stance = fallback["comment_stance"]
        anchor = _txt(data.get("anchor"), 160) or fallback["anchor"]
        # B1：模型给的总问题要真正采用，并记下来源；空/过短才落到模板兜底。
        core_question = _txt(data.get("core_question"), 120)
        core_source = "model"
        if not core_question or len(core_question.strip("。！？!?「」\"' ")) < 6:
            core_question = fallback["core_question"]
            core_source = "template"
        if not re.search(r"[？?]", core_question):
            core_question = core_question.rstrip("。！!") + "？"
        if str((post or {}).get("content_kind") or "") == "summary" and "摘要" not in reply:
            reply = "这篇我这边只读到摘要。" + reply
        return {
            "reply": reply,
            "stage": "open",
            "done": False,
            "post_shape": shape,
            "post_stance": post_stance,
            "comment_stance": comment_stance,
            "anchor": anchor,
            "core_question": core_question,
            "core_question_source": core_source,
        }
    except Exception:
        log.exception("post talk intro failed")
    return fallback


def _position_from_text(text):
    t = str(text or "")
    if re.search(r"(不站|都不站|都不靠|没想好|都有道理|不选|中立|只看分析|不想选)", t):
        return "none"
    if re.search(r"(第三种|另一个角度|我有别的|不完全同意|还有别的)", t):
        return "third"
    if re.search(r"(作者说得对|认同作者|支持作者|楼主说得对|原文说得对|他说得对)", t):
        return "author"
    if re.search(r"(评论|另一个说法|反对作者|不认同作者|评论区|另一边)", t):
        return "comment"
    return "unknown"


def _anchor_fallback(state, text, post):
    claim = _sentence_cut(text, 42).rstrip("。！？!?")
    anchor = _txt((state or {}).get("anchor"), 120) or _anchor_text(
        post, (state or {}).get("post_shape") or _classify_post(post))
    views = _comment_views(post)
    if (state or {}).get("post_stance") == "none":
        if len(views) >= 2:
            tail = "你更接受评论里的哪一种解释？也可以说都还没说服你。"
        elif len(views) == 1:
            tail = "你更接受评论里的这种解释，还是觉得它也没说到根上？"
        else:
            tail = "你更觉得这篇说清楚了，还是还差一步？"
        if claim:
            return "你抓到的是「%s」。这篇的锚点是「%s」。先把它放住：%s" % (claim, anchor, tail)
        return "这篇的锚点是「%s」。先把它放住：%s" % (anchor, tail)
    if claim:
        return ("你抓到的是「%s」。这篇的锚点是「%s」。先把它放住："
                "你更靠作者这个判断，还是评论里另一种解释？也可以都不靠。" % (claim, anchor))
    return "这篇的锚点是「%s」。你更靠作者这个判断，还是评论里另一种解释？也可以都不靠。" % anchor


def _stance_fallback(state, text, post):
    position = _position_from_text(text)
    if position == "author":
        state["user_position"] = "author"
        return "你更靠作者。那你最不认同评论里哪一种说法？"
    if position == "comment":
        state["user_position"] = "comment"
        return "你更靠评论里的这一边。那你最不认同作者哪一点？"
    if position == "third":
        state["user_position"] = "third"
        return "你这个说法，和作者、评论两边分别差在哪？"
    if position == "none":
        state["user_position"] = "none"
        return "不站也行。你不站，是因为两边都有道理，还是因为这篇没把关键一环说清？"
    state["user_position"] = state.get("user_position") or "unknown"
    return "先把位置放一边。你觉得这篇最没说服你的是哪一步？"


def _pick_unseen_view(state, views):
    used = " ".join(str(t.get("text") or "") for t in ((state or {}).get("turns") or [])
                    if isinstance(t, dict))
    for v in views:
        label = str(v.get("label") or "")
        if label and label not in used:
            return v
    return views[0] if views else None


def _opponent_fallback(state, text, post):
    views = _comment_views(post)
    position = (state or {}).get("user_position") or _position_from_text(text)
    if position in ("none", "unknown"):
        if len(views) >= 2:
            a, b = views[0], views[1]
            return ("这两边各有站得住的地方：一边在担心「%s」，另一边在追问「%s」。"
                    "它们各自最容易跳过的是对方最在意的那笔代价。这几边各自的盲点，你更在意哪一个？"
                    % (_txt(a.get("one_line") or a.get("label"), 42),
                       _txt(b.get("one_line") or b.get("label"), 42)))
        if views:
            v = views[0]
            return ("评论里主要是「%s」。它最强的是把一个真实担心说出来了，"
                    "但容易把这一种担心推成全部。这个解释你认吗？"
                    % _txt(v.get("one_line") or v.get("label"), 56))
        return ("这篇没有明显的对面，也不硬造一个。文本内部有个缺口：它没有回应"
                "「如果前提不成立，结论还成不成立」。这个缺口你认吗？")
    if position == "author":
        v = _pick_unseen_view(state, views)
        if v:
            return ("评论里有一种说法是「%s」。它最强的是把一个真实代价摆了出来，"
                    "但容易跳过作者已经给出的那部分事实。这个解释你认吗？"
                    % _txt(v.get("one_line") or v.get("label"), 56))
        return ("作者这一边最强的，是把一个常被忽略的点说出来了；但它最容易跳过"
                "「这个判断在别的条件下还成不成立」。这个盲点你认吗？")
    if position == "third":
        return ("你这个第三种说法，最强的是把两边都漏掉的那笔代价提出来了；"
                "但它自己还要回答「这笔代价具体由谁承担」。这个解释你认吗？")
    if not views:
        return ("作者这边最强的是「%s」，但文本内部最容易跳过的是"
                "「如果前提不成立，结论还成不成立」这个反例。这个缺口你认吗？"
                % (_txt((state or {}).get("anchor"), 56) or "这篇的核心判断"))
    return ("作者这边最强的是「%s」，但最容易跳过的是评论里反复出现的那笔代价。"
            "这个解释你认吗？" % (_txt((state or {}).get("anchor"), 56) or "这篇的核心判断"))


def _logic_fallback(state, text, post):
    shape = (state or {}).get("post_shape") or _classify_post(post)
    anchor = _txt((state or {}).get("anchor"), 100) or _anchor_text(post, shape)
    quote = _post_sentence(post, 48)
    if shape == "claim":
        return ("这篇的论证链大致是：从「%s」推到「%s」。中间最容易断的一步，"
                "是把一个局部证据当成普遍结论。这条论证里，你觉得最不稳的是哪一步？"
                % (quote, anchor))
    if shape == "experience":
        return ("作者从「%s」这一个个案，推到「%s」。中间少了「换一个人、换一个环境还成不成立」这一步。"
                "这条论证里，你觉得最不稳的是哪一步？" % (quote, anchor))
    if shape == "information":
        return ("这个结论依赖「%s」这个条件，但原文没有把适用边界说满。"
                "这条论证里，你觉得最不稳的是哪一步？" % quote)
    if shape == "question":
        return ("作者把问题写成「%s」，但真正卡住的可能是目标本身冲突，不是信息不够。"
                "这条论证里，你觉得最不稳的是哪一步？" % quote)
    return ("这件事的事实链是「%s」，但归因时容易把「同时发生」直接当成「因此导致」。"
            "这条论证里，你觉得最不稳的是哪一步？" % quote)


def _root_fallback(state, post):
    return ("再往下，这类说法之所以有市场，是因为它回应了一种真实担心；"
            "但它真正的代价，往往落在那些没有机会在评论区说话的人身上。"
            "如果按它的逻辑走到底，问题可能只是被往后推了一步。"
            "这个根源判断，你觉得哪一环还没被算进去？")


def _fallback_answer(state, post):
    shape = (state or {}).get("post_shape") or _classify_post(post)
    if shape == "claim":
        return "这个结论只在它给出的材料能覆盖的范围内成立；超出这个范围，它就得降级成一种可能"
    if shape == "experience":
        return "这段经历能说明作者自己遇到了什么，但不能单独证明所有人都如此"
    if shape == "information":
        return "这个方法在原文说到的条件下可用；出了这个边界，就要重新验证"
    if shape == "question":
        return "作者真正卡住的不是信息不够，而是目标之间还没有排先后"
    return "这件事最该先解释的是机制和代价分配，而不是先判哪一方好坏"


def _close_reply(state, text, post):
    state = state if isinstance(state, dict) else {}
    shape = state.get("post_shape") or _classify_post(post)
    core = _txt(state.get("core_question"), 100) or _core_question(shape)
    core = core.rstrip("。！!") or _core_question(shape)
    if not re.search(r"[？?]", core):
        core += "？"
    title = _txt((post or {}).get("title"), 34)
    claims = [c for c in (state.get("claims") or []) if _txt(c, 80)]
    last_claim = _txt(text or (claims[-1] if claims else ""), 44)
    answer = _txt(state.get("answer"), 140)
    gap = _txt(state.get("argument_gap"), 80)
    if answer and not _is_generic_close(answer):
        body = answer.rstrip("。！？!?")
    elif last_claim:
        body = "就你刚才卡住的「%s」来看，%s这条线不能只按字面算，得把举证和现实成本一起算进去" % (
            last_claim[:26], ("「%s」" % title[:16]) if title else "这件事"
        )
    else:
        body = _fallback_answer(state, post).rstrip("。！？!?")
    tail = (
        "最容易翻车的一步在于「%s」，这一块原帖没有给出兜底。" % gap
        if gap else
        "原帖没有把「%s」背后那笔现实时间与举证成本算清，真落到个人身上时这才是分界线。" % (last_claim[:20] or title[:16] or "这件事")
    )
    return "回到开头的问题「%s」我的判断是：%s。%s" % (core, body, tail)


def _next_stage(stage):
    stage = str(stage or "open")
    if stage in ("listen",):
        return "anchor"
    if stage in ("deepen",):
        return "logic"
    idx = _STAGE_ORDER.get(stage, 0)
    if idx >= len(STAGES) - 1:
        return "close"
    return STAGES[idx + 1]


def _allowed_next(stage):
    nxt = _next_stage(stage)
    return (nxt,) if nxt != "close" else ("close",)


def _agent_state(state):
    state = state if isinstance(state, dict) else {}
    parts = [
        "stage=%s" % (state.get("stage") or "open"),
        "user_turns=%s" % (state.get("user_turns") or 0),
    ]
    for key in ("post_shape", "post_stance", "comment_stance", "anchor", "core_question",
                "user_position", "user_view", "opponent_view", "argument_gap", "root", "answer"):
        value = _txt(state.get(key), 180)
        if value:
            parts.append("%s=%s" % (key, value))
    return "；".join(parts)


def _turn_system(skill, stage, state, allowed):
    core_hint = ""
    if _CORE_FROM_MODEL and (state or {}).get("core_question_source") != "model":
        core_hint = ("7. 当前总问题是模板兜底句：本轮可在 state_delta.core_question "
                     "给一句更贴这篇的总问题，只此一次；写入后不再改写。\n")
    return (
        "你是刘看山，正在和用户聊一篇单篇帖子。你现在执行的是项目 Skill「读帖共思」的 `%s` 阶段。"
        "Skill 是唯一的行为说明。\n"
        "只输出 JSON，不要 Markdown、不要解释：\n"
        '{"reply":"一条消息，160字内，最多一个问句","next_stage":"%s",'
        '"done":false,"state_delta":{"post_shape":"","post_stance":"","comment_stance":"",'
        '"anchor":"","core_question":"","user_position":"","user_view":"","opponent_view":"",'
        '"argument_gap":"","root":"","answer":"","detour_topic":""}}\n\n'
        "当前阶段：%s；用户已发言：%s；允许的 next_stage：%s\n"
        "已记录的对话状态：%s\n\n"
        "硬边界：\n"
        "1. 只使用帖子原标题、正文/摘要和系统给的评论观点，不补外部事实、数字、人物；\n"
        "2. 一次只推进一步：每轮必须给出你自己的一个明确判断，最多一个问句，问句不能代替判断；\n"
        "3. 不默认每篇帖子都有立场；没有立场不写「作者这边/作者反方」；\n"
        "4. 用户不站队不追问站队；没有评论不硬造反方；\n"
        "5. 结论分四层：事实层必须说死，因果层必须带前提，价值层必须成对给（对谁划算、对谁不划算），"
        "立场层不替用户选但要把两条路的价码摆清；不写「你应该」「这说明你」；"
        "不许写「我推不动了」「先放着也行」「没法替你合起来」「这个不好说」；\n"
        "6. 用户说停，立刻 close 并给答案；\n"
        "7. 不追问用户的个人经历，不问「你是自己还是身边也有人」「有没有出处」「看过行业报告吗」；"
        "用户给范围性说法，一句「先按这个算」接住，直接往下推机制和代价；\n"
        "8. 遇到用户把话题带向另一类新议题时，禁止反复说「先记着，等会儿绕回来」：改为一次显式分流，"
        "在 state_delta.detour_topic 填入 4~12 字新题名（系统会自动存入思考档案作为待聊），回复里顺手告知"
        "「你这段其实已经跨到「xxx」这条新题了，我先记进思考档案作为待聊」，再接回当前帖最紧的一步；"
        "若上一轮已分流而用户仍坚持聊自己的处境，就直接顺着用户处境算清楚代价，不再硬拉回原帖。\n"
        "%s\n"
        "【产品 Skill】\n"
        % (stage, " | ".join(allowed), stage, (state or {}).get("user_turns") or 0,
           " / ".join(allowed), _agent_state(state), core_hint)
        + _slice_post_skill(skill, stage)[:12000]
        + (_thinking_lens_block() if stage == "root" else "")
    )


def _history_text(state):
    lines = []
    for t in (state or {}).get("turns") or []:
        if not isinstance(t, dict):
            continue
        role = "用户" if t.get("role") == "user" else "看山"
        lines.append("%s：%s" % (role, _txt(t.get("text"), 240)))
    return "\n".join(lines[-10:]) or "（还没有对话）"


def _fallback_for_stage(stage, state, text, post):
    if stage == "anchor":
        return _anchor_fallback(state, text, post)
    if stage == "stance":
        return _stance_fallback(state, text, post)
    if stage == "opponent":
        return _opponent_fallback(state, text, post)
    if stage == "logic":
        return _logic_fallback(state, text, post)
    if stage == "root":
        return _root_fallback(state, post)
    return _close_reply(state, text, post)


def turn(state, text, post, skill=""):
    """处理一轮用户回答，返回 reply/done/stage/state。"""
    text = _txt(text, 600)
    state = state if isinstance(state, dict) else {}
    shape = state.get("post_shape") or _classify_post(post)
    state.setdefault("post_shape", shape)
    state.setdefault("post_stance", _post_stance(post, shape))
    state.setdefault("comment_stance", _comment_stance(post))
    state.setdefault("anchor", _anchor_text(post, shape))
    state.setdefault("core_question", _core_question(shape))
    state.setdefault("core_question_source", "template")
    if not text:
        return {"reply": "你可以只写一句：你现在的第一反应是什么。",
                "done": False, "stage": state.get("stage") or "open", "state": state}

    stage = state.get("stage") or "open"
    if stage == "close":
        return {"reply": "这篇先聊到这里。你要是想接着看别的帖子，再喊我。",
                "done": True, "stage": "close", "state": state}

    state.setdefault("turns", []).append({"role": "user", "text": text})
    state["user_claim"] = text[:180]
    state.setdefault("claims", []).append(text[:180])
    turns = int(state.get("user_turns") or 0) + 1
    state["user_turns"] = turns

    if _STOP_RE.search(text):
        state["stage"] = "close"
        reply = _close_reply(state, text, post)
        state.setdefault("turns", []).append({"role": "assistant", "text": reply})
        return {"reply": reply, "done": True, "stage": "close", "state": state}

    if turns >= MAX_USER_TURNS or (turns >= 3 and _ASK_CLOSE_RE.search(text)):
        exec_stage = "close"
        allowed = ("close",)
    else:
        exec_stage = _next_stage(stage)
        # 至少完成 3 轮真实交锋才允许自然进入 close，避免用户刚抛出真实处境就被第 2 轮掐断
        if exec_stage == "close" and turns < 3:
            exec_stage = "root"
        allowed = _allowed_next(exec_stage)

    done = exec_stage == "close"
    fallback = _fallback_for_stage(exec_stage, state, text, post)
    close_hint = ""
    if exec_stage == "close":
        recent_claims = "；".join(state.get("claims") or [])[-160:]
        close_hint = (
            "本轮为收束轮，请直接给出一份贴着本帖和用户真实处境的带条件判断：\n"
            "1. 必须锚定用户刚才提过的具体细节/名词（参考用户原话：%s）；\n"
            "2. 说明该判断在什么前提下成立、以及哪笔具体代价原帖还没替当事人算清；\n"
            "3. 严禁写「在原文说到的条件下可用」「出了这个边界就要重新验证」「如果前提变了它就要改」"
            "这类可套在任意帖子上的万能套话；不要反问。\n" % (recent_claims or text[:80])
        )

    prompt = (
        "帖子资料：\n%s\n\n之前的对话：\n%s\n\n用户刚说：%s\n\n"
        "用户回答的是上一条「%s」阶段的问题；本轮请执行「%s」阶段，"
        "只做这一件事。next_stage 由系统决定，不要跳阶段。\n%s"
        % (_brief(post, include_views=True), _history_text(state), text, stage, exec_stage, close_hint)
    )
    reply = ""
    detour_topic = ""
    try:
        raw = service.chat_text(
            [{"role": "system", "content": _turn_system(skill, exec_stage, state, allowed)},
             {"role": "user", "content": prompt}],
            temperature=0.65,
            slot=getattr(service, "COMPANION_AUX_SLOT", None),
            timeout=50,
        )
        data = service.extract_json(raw or "") or {}
        if isinstance(data, dict):
            reply = _txt(data.get("reply"), 260)
            delta = data.get("state_delta")
            if isinstance(delta, dict):
                dt = _txt(delta.get("detour_topic"), 18)
                if dt and len(dt) >= 3:
                    detour_topic = dt
                    state["detour_count"] = int(state.get("detour_count") or 0) + 1
                for key in ("post_shape", "post_stance", "comment_stance", "anchor",
                            "core_question", "user_position", "user_view", "opponent_view",
                            "argument_gap", "root", "answer"):
                    value = _txt(delta.get(key), 220)
                    if not value:
                        continue
                    if key == "core_question":
                        # B1：模板兜底的总问题允许模型改一次；模型给的总问题锁死，不再中途换题。
                        if not _CORE_FROM_MODEL:
                            continue
                        if state.get("core_question_source") == "model":
                            continue
                        if len(value.strip("。！？!?「」\"' ")) < 6:
                            continue
                        state["core_question_source"] = "model"
                        state["core_question"] = value
                        continue
                    state[key] = value
    except Exception:
        log.exception("post talk turn failed")

    # P0-1 硬校验：收口若退化成可跨帖复用的万能套话，立刻用用户原话锚定重试一次
    if exec_stage == "close" and (not reply or _is_generic_close(reply)):
        try:
            retry_prompt = (
                "你上一句收口过于泛化，像可套在任意帖子上的模板。请重写一条 150 字以内的收口：\n"
                "必须直接点出用户刚说的具体词（%s）和本帖「%s」的具体条件与代价，"
                "不要反问，禁止空泛套话。只输出 JSON：{\"reply\":\"...\"}"
                % (_txt(text, 80), _txt((post or {}).get("title"), 36))
            )
            raw2 = service.chat_text(
                [{"role": "system", "content": "你是刘看山，只输出合法 JSON。"},
                 {"role": "user", "content": retry_prompt}],
                temperature=0.5,
                slot=getattr(service, "COMPANION_AUX_SLOT", None),
                timeout=30,
            )
            d2 = service.extract_json(raw2 or "") or {}
            r2 = _txt(d2.get("reply"), 260) if isinstance(d2, dict) else ""
            if r2 and not _is_generic_close(r2):
                reply = r2
        except Exception:
            log.warning("post talk close retry failed", exc_info=True)

    if reply:
        reply, hit_abandon = skill_loader.sanitize_reply(reply)
        if hit_abandon:
            reply = fallback
    if not reply or (exec_stage == "close" and _is_generic_close(reply)):
        reply = fallback
    if exec_stage != "close" and _question_count(reply) > 1:
        reply = _keep_one_question(reply, 260)
        if _question_count(reply) > 1:
            reply = fallback

    state["stage"] = exec_stage
    done = exec_stage == "close"
    state.setdefault("turns", []).append({"role": "assistant", "text": reply})
    out = {"reply": reply, "done": done, "stage": exec_stage, "state": state}
    if detour_topic:
        out["detour_topic"] = detour_topic
    return out


def end(state, post):
    """用户或页面主动收束：给一条收束消息，回扣总问题。"""
    state = state if isinstance(state, dict) else {}
    state["stage"] = "close"
    reply = _close_reply(state, state.get("user_claim") or "", post)
    return {"reply": reply, "done": True, "stage": "close", "state": state}

