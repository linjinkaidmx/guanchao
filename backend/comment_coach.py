"""评论共思：围绕同一事件的一个总问题，把事件、立场、心理、根源和结局串起来。

边界：
- 只用帖子标题/正文或摘要，以及系统已经抽出的真实评论观点；不生成评论、不补外部事实；
- 一个会话只有一个总问题，开场定下，后面每轮都围绕它；
- 站队时先拆对方、再照自己；不站队时对称拆双方，然后直接追事件根源；
- 评论观点不等于事实，样本不等于全体；不排名、不投票、不诊断具体个人；
- LLM 不可用时用确定性兜底，不让接口 500。
"""
import logging
import os
import re

import service
import skill_loader
import stance_library

log = logging.getLogger("comment_coach")

# 视角卡开关：1=评论共思里按话题检索并引用（默认），0=完全关闭
_LENS_ENABLED = os.environ.get("LENS_LIBRARY", "1").strip() != "0"

MAX_ROUNDS = 8
STAGES = ("open", "stance", "opponent", "self", "event", "close")

_STOP_RE = re.compile(
    r"(不想聊|别问了|先到这里|先到这|算了|不聊了|停止|结束吧|够了|可以了|就到这)"
)
_FINAL_RE = re.compile(
    r"(直接.*(答案|结论)|给个(答案|结论)|别绕了|你分析|你说吧|快说结论|"
    r"所以呢|然后呢|那又怎样|那又如何|说人话|讲人话|到底.{0,4}意思|结论呢|结论是什么|有什么用|有啥用)"
)
_NONE_RE = re.compile(
    r"(不站队|不站|没站|都不站|不选|都不靠|不靠|两边都有道理|都有道理|"
    r"说不清|没想好|第三种|中立)"
)
_SIDE_RE = re.compile(
    r"(支持|赞成|同意|站|觉得.*(对|有道理|站得住)|更有道理|靠向|"
    r"反对|不认同|不同意|不对|应该|必须)"
)
_CHANGE_RE = re.compile(
    r"(我(?:现在)?(?:站|支持|赞成|反对|选|倾向|改)|其实我更|改变看法|换个边)"
)

_VIEW_HINTS = {
    "deterrence": r"(重判|追责|判刑|死刑|严惩|代价|下一次|不能轻放|无期|坐牢)",
    "punish": r"(重判|追责|判刑|死刑|严惩|代价|下一次|不能轻放|无期|坐牢)",
    "execution": r"(轻放|和解|拘留|赔钱|现实|执行|和稀泥|不了了之|顶多)",
    "skeptic": r"(轻放|和解|拘留|赔钱|现实|执行|和稀泥|不了了之|顶多)",
    "motive": r"(动机|为什么|人性|心理|怎么会|脑回路|无感|理解不了)",
    "rule": r"(哪条罪|什么罪|定性|罪名|证据|法律|条款|危害公共安全|未遂)",
    "cost": r"(代价|赔偿|谁承担|家属|损失|后果|责任)",
    "support": r"(支持|赞成|同意|有用|靠谱|看好|值得|应该|必须)",
    "risk": r"(反对|不同意|不支持|风险|担心|不靠谱|站不住|不行|质疑|没必要)",
    "emotion": r"(愤怒|气死|恶心|恐怖|畜生|人渣|该死|无语|不是人)",
}

_STAGE_TASK = {
    "stance": (
        "本轮只做定盘：先用用户的原话接住他，确认他站了哪一边、或明确不站队；"
        "不分析心理，不替他把话说完。站队时只问「你最不认同另一边哪一点？」；"
        "不站队时只问「是因为两边都有道理，还是因为两边都没说到根上？」"
    ),
    "opponent": (
        "本轮只拆对方：站队时先复述用户对对方的不认同，再说出对方最强的一点，"
        "解释这类立场为什么有市场，最后指出它解释不了什么；不站队时对称拆 2—3 方。"
        "最后只问一个校准问题。"
    ),
    "self": (
        "本轮只照用户自己这一边：先说它的强处，再说它为什么吸引人，最后说它的盲点与代价；"
        "不审判用户，不说「你其实是这样的人」。最后只问一个「你这边最容易被什么反驳」。"
    ),
    "event": (
        "本轮只追事件：先把事实链、规则/激励失灵、代价承担讲清楚；再讲根源与本质；"
        "最后讲各方在事件里的角色和可能导向的结局。最后只问「这个根源判断，你觉得哪一环还没被算进去？」"
    ),
    "close": (
        "本轮收束：原样回扣开场的总问题，给出明确但有条件的答案，再说清前提、代价和未解决处。"
        "不再追问新问题，不用「你应该」。"
    ),
}

_CLOSE_STAGE_TASK = "本轮收束：原样回扣总问题，给出明确但有条件的答案，再说清前提和未决处。"

_REPLY_LIMIT = {
    "open": 320,
    "stance": 220,
    "opponent": 360,
    "self": 340,
    "event": 460,
    "close": 480,
}


def _txt(value, limit=300):
    text = re.sub(r"\s+", " ", str(value or "")).strip()
    text = re.sub(r"\[\d+\]", "", text)
    text = re.sub(r"([。！？!?])\1+", r"\1", text)
    text = re.sub(r"(?<=[。！？])\s+", "", text)
    return text[:limit]


def _skill_text(value, limit=9000):
    """Skill 原文注入 prompt：只截长度，保留换行/缩进/表格/JSON 示例。

    _txt 会把所有空白压成单空格，SKILL.md 的小节结构、表格、代码块全部丢失，
    模型只能读到一坨连续文字，等于把行为说明书压成了流水账。
    """
    text = str(value or "").replace("\r\n", "\n").replace("\r", "\n").strip()
    if len(text) <= limit:
        return text
    cut = text[:limit]
    pos = cut.rfind("\n\n")
    if pos >= int(limit * 0.75):
        return cut[:pos].rstrip()
    pos = cut.rfind("\n")
    if pos >= int(limit * 0.9):
        return cut[:pos].rstrip()
    return cut.rstrip()


def _question_count(text):
    return (text or "").count("？") + (text or "").count("?")


def _keep_one_question(reply, limit=260):
    """非收束轮只留一个问句：多问号不再整条打回模板。

    原逻辑是「出现第二个问号就整条替换成 fallback」，模型最自然的
    「先说一句判断，再抛一个反问」全被误杀，回复因此退化成套模板。
    这里按句切分：保留第一个问句，删掉其后的问句，非问句（结论、让步）照留。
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


def _views(analysis):
    data = analysis or {}
    return [v for v in (data.get("views") or data.get("stances") or []) if isinstance(v, dict)]


def _view_by_id(analysis, view_id):
    for v in _views(analysis):
        if str(v.get("id") or "") == str(view_id or ""):
            return v
    return None


def _view_label(view):
    return _txt((view or {}).get("label") or "这一边", 24)


def _view_line(view):
    return _txt((view or {}).get("one_line") or (view or {}).get("concern") or "", 80).rstrip("。！？!?")


def _view_why(view):
    return _txt((view or {}).get("why") or (view or {}).get("concern") or "", 100).rstrip("。！？!?")


def _view_blind(view):
    return _txt((view or {}).get("blindspot") or "", 100).rstrip("。！？!?")


def _summary(post):
    body = _txt((post or {}).get("summary") or (post or {}).get("content"), 520)
    first = [x.strip() for x in re.split(r"(?<=[。！？])", body) if len(x.strip()) >= 8]
    return _sentence_cut("".join(first[:2]) or body, 110) or "这条帖子"


def _core_question(post, analysis, views):
    focus = _txt((analysis or {}).get("focus") or "", 100)
    focus = re.sub(r"[。！？!?]+$", "", focus).strip()
    if focus:
        if "？" in focus or "?" in focus:
            return _txt(focus, 110)
        if re.search(r"(还是|该不该|能不能|要不要|到底|是不是)", focus):
            return _txt(focus + "？", 110)
        return _txt("这件事真正该追问的是：%s？" % focus, 110)
    if len(views) >= 2:
        return "这件事该先追问「%s」，还是「%s」？" % (
            _view_label(views[0]), _view_label(views[1]))
    title = _txt((post or {}).get("title"), 70)
    return "这件事到底该按什么标准看？"


def _stance_map(views):
    items = []
    for v in views[:3]:
        items.append("「%s」认为%s" % (_view_label(v), _view_line(v).rstrip("。！？!?") or "这件事该有个交代"))
    if not items:
        return "评论里暂时没有形成清楚的立场。"
    if len(items) == 1:
        return "评论主要只有一面：%s。" % items[0]
    return "评论大致分几路：%s。" % "；".join(items)


def _side_of(views, text):
    t = _txt(text, 300)
    for v in views:
        label = _view_label(v)
        if len(label) >= 2 and label in t:
            return v
    for v in views:
        pattern = _VIEW_HINTS.get(str(v.get("id") or ""))
        if pattern and re.search(pattern, t):
            return v
    return None


def _position_of(text, analysis, previous=""):
    t = _txt(text, 400)
    view = _side_of(_views(analysis), t)
    if view and not _NONE_RE.search(t) and _SIDE_RE.search(t):
        return "side", str(view.get("id") or "")
    if _NONE_RE.search(t):
        return "none", ""
    if _SIDE_RE.search(t):
        return "unknown", ""
    return (previous or "unknown"), ""


def _analysis_brief(analysis):
    data = analysis or {}
    lines = ["事件摘要：%s" % _txt(data.get("summary"), 180),
             "核心争点：%s" % _txt(data.get("focus"), 120)]
    for v in _views(data)[:4]:
        lines.append("- %s（id=%s）：%s；他们在意：%s；盲点：%s" % (
            _view_label(v), _txt(v.get("id"), 24), _view_line(v),
            _view_why(v), _view_blind(v)))
    if data.get("essence"):
        lines.append("本质线索：%s" % _txt(data.get("essence"), 160))
    if data.get("boundary"):
        lines.append("样本边界：%s" % _txt(data.get("boundary"), 120))
    return "\n".join(lines)


def _post_brief(post, limit=1100):
    title = _txt((post or {}).get("title"), 100)
    kind = str((post or {}).get("content_kind") or "").strip()
    body = _txt((post or {}).get("content") or (post or {}).get("summary"), limit)
    return "标题：%s\n类型：%s\n正文或摘要：%s" % (title, kind or "未知", body)


_STAGE_H2 = {
    "open": "阶段一：open",
    "stance": "阶段二：stance",
    "opponent": "阶段三：opponent",
    "self": "阶段四：self",
    "event": "阶段五：event",
    "close": "阶段六：close",
}


def _slice_comment_skill(skill, stage):
    if not skill:
        return ""
    st_h2 = _STAGE_H2.get(stage)
    if stage == "open":
        keep = ["七条总原则", "输出协议", "硬规则"]
    else:
        keep = ["深度底线", "结论的四层", "输出协议", "硬规则"]
    if st_h2:
        keep.append(st_h2)
    return skill_loader.slice_markdown(skill, keep)


def _thinking_lens_block():
    if not _LENS_ENABLED:
        return ""
    lens = skill_loader.read_skill_slice("thinking-lens", ("三个核心动作", "四个盲点", "使用边界"))
    return ("\n\n【结构归因视角（thinking-lens）】\n" + lens) if lens else ""


def _start_system(skill):
    return (
        "你是刘看山，正在和用户做「评论共思」。用户刚看完同一事件的评论区，现在在对话页。\n"
        "严格按项目 Skill 的 open 阶段执行：第一句交代事件，第二句给评论多方立场地图（最多 3 方），"
        "第三句抛出唯一总问题，最后问用户更靠哪一边、也可以不靠或给第三种看法。\n"
        "只输出 JSON，不要 Markdown、不要解释：\n"
        '{"reply":"一条消息，260字内","core_question":"这一会话唯一的总问题，一个问句"}\n\n'
        "硬边界：\n"
        "1. 只用帖子标题、正文/摘要和系统给的评论分析，不补外部事实、数字、人物、机构表态；\n"
        "2. 评论观点是归纳，不是原帖事实；不排名、不投票、不说「大家都认为」；\n"
        "3. 只给 1—3 方立场，不一次倒完所有证据；\n"
        "4. 总问题必须贯穿后面所有讨论，不能是中途可以换掉的泛问；\n"
        "5. 如果类型是 summary，第一句必须说明「我这边只读到摘要」。\n\n"
        "【产品 Skill】\n" + _skill_text(_slice_comment_skill(skill, "open"), 9000)
    )


def _clean_core(core):
    core = _txt(core, 130)
    core = re.sub(r"^(先不急着判对错|先不急着下结论)[——：:，,\s]*", "", core).strip()
    return _txt(core, 110)


def _core_from_reply(reply, fallback):
    qs = re.findall(r"[^。！？!?]{8,}？", _txt(reply, 320))
    for q in qs:
        q = _clean_core(q)
        if not re.match(r"(你|那|所以|可以|要不要|是不是|还是你)", q):
            return q
    return fallback


def _fallback_state(post, analysis):
    views = _views(analysis)
    return _clean_core(_core_question(post, analysis, views))


def start(post, analysis, skill=""):
    """生成开场：事件 + 多方立场 + 唯一总问题。"""
    views = _views(analysis)
    core = _fallback_state(post, analysis)
    summary = _summary(post)
    if views:
        message = "这件事是：%s。%s 先不急着判对错——%s 你更靠哪一边，也可以说都不靠，或者你有第三种看法。" % (
            summary, _stance_map(views), core)
    else:
        message = "这件事是：%s。评论里暂时没有形成清楚的立场。先不急着下结论——%s 你怎么看？" % (
            summary, core)
    message = _txt(message, 320)
    state = {
        "mode": "comment",
        "post_id": int((post or {}).get("id") or 0),
        "post_title": _txt((post or {}).get("title"), 120),
        "post_summary": summary,
        "analysis": analysis or {},
        "turns": [],
        "stage": "open",
        "round": 0,
        "done": False,
        "side": "",
        "stance_id": "",
        "position": "unknown",
        "core_question": core,
        "opening": message,
    }
    if not skill:
        return message, state
    try:
        raw = service.chat_text(
            [{"role": "system", "content": _start_system(skill)},
             {"role": "user", "content": "请为这次评论共思写开场：\n%s\n\n%s" % (
                 _post_brief(post), _analysis_brief(analysis))}],
            temperature=0.55,
            slot=getattr(service, "COMPANION_AUX_SLOT", None),
            timeout=50,
        )
        data = service.extract_json(raw or "") or {}
        reply = _txt(data.get("reply") if isinstance(data, dict) else "", 320)
        model_core = _txt(data.get("core_question") if isinstance(data, dict) else "", 110)
        if reply and ("？" in reply or "?" in reply):
            message = reply
            if model_core and ("？" in model_core or "?" in model_core):
                core = _clean_core(model_core)
            if core not in message:
                core = _core_from_reply(message, core)
            state["core_question"] = core
            state["opening"] = message
    except Exception:
        log.exception("comment coach start failed")
    return message, state


def _fallback_stance(state, text):
    q = _sentence_cut(text, 44).rstrip("。！？!?")
    analysis = state.get("analysis") or {}
    position = state.get("position") or "unknown"
    view = _view_by_id(analysis, state.get("stance_id") or state.get("side") or "")
    if position == "side" and view:
        return "我记下你这句：「%s」。你靠近「%s」这一边。先不急着讲大道理：你最不认同另一边哪一点？" % (
            q, _view_label(view))
    if position == "none":
        return "我记下你这句：「%s」。你不急着站队，这没问题。那你觉得两边各自最担心什么，哪一边的担心更像你真的会在意的？" % q
    return "我记下你这句：「%s」。那你现在更靠哪一边？也可以说都不靠，或者你有第三种看法。" % q


def _fallback_opponent(state, text):
    analysis = state.get("analysis") or {}
    views = _views(analysis)
    position = state.get("position") or "unknown"
    if position == "side":
        own = _view_by_id(analysis, state.get("stance_id") or state.get("side") or "")
        others = [v for v in views if not own or str(v.get("id")) != str(own.get("id"))]
        opp = others[0] if others else None
        if opp:
            return ("你刚才不认同的是「%s」这一边。先把对方最强的一点说出来：%s。"
                    "这类说法之所以有市场，是因为%s。但它解释不了的是：%s。这个解释你认吗？" % (
                        _view_label(own or {}), _view_line(opp),
                        _view_why(opp) or "它替一类真实经验说了话",
                        _view_blind(opp) or "它没有算清执行和代价这一层"))
        return "你靠近这一边，但评论样本里没有足够清楚的另一边。你最不认同的，是哪一个具体说法？"
    if len(views) >= 2:
        a, b = views[0], views[1]
        return ("两边都不站，就把两边都摆平：「%s」最担心%s，容易被%s带着走；"
                "「%s」最担心%s，容易跳过%s。这两边各自的盲点，你更在意哪一个？" % (
                    _view_label(a), _view_why(a) or _view_line(a),
                    _view_blind(a) or "自己的预设",
                    _view_label(b), _view_why(b) or _view_line(b),
                    _view_blind(b) or "对方的代价"))
    return "评论样本里只有一面比较清楚，先把它最强的担心和最容易跳过的东西摆出来：%s。你觉得它漏了什么？" % (
        _view_line(views[0]) if views else "它只说了立场，没说代价")


def _fallback_self(state, text):
    analysis = state.get("analysis") or {}
    own = _view_by_id(analysis, state.get("stance_id") or state.get("side") or "")
    if own:
        return ("你这一边的强处是：%s。它吸引人的地方，是它替人守住了%s。"
                "但它也有盲点：%s。你这边最容易被什么反驳？" % (
                    _view_line(own), _view_why(own) or "一条底线",
                    _view_blind(own) or "代价和例外情况"))
    return "你这一边的强处是什么？它最容易被人从哪一点反驳？"


def _fallback_event(state, text):
    analysis = state.get("analysis") or {}
    views = _views(analysis)
    essence = _txt(analysis.get("essence") or "", 120)
    if not essence:
        essence = "表面在争谁更有理，往里看是在争「代价能不能真的落到该负责的人身上」。"
    roles = []
    for v in views[:3]:
        roles.append("「%s」在要求%s" % (_view_label(v), _view_line(v).rstrip("。！？!?") or "一个交代"))
    role_text = "；".join(roles) if roles else "几方都在要求一个交代"
    return ("把事件本身摆出来：%s。往深一层看，%s。"
            "各方在事件里的角色也不同：%s；按各自的逻辑走到底，一种会导向「把责任压实」，"
            "另一种会导向「把问题往后推」。这个根源判断，你觉得哪一环还没被算进去？" % (
                _txt(state.get("post_summary") or _summary(analysis), 110),
                essence, role_text))


def _fallback_close(state, text):
    analysis = state.get("analysis") or {}
    core = state.get("core_question") or _core_question({}, analysis, _views(analysis))
    answer = _txt(state.get("answer") or analysis.get("essence") or "", 150)
    if not answer:
        answer = "这件事不能只看谁更愤怒，而要看代价能不能真的落到该负责的人身上。"
    return ("回到开头那个问题：%s 我的答案是：%s "
            "这个答案的前提是：事实链和代价承担能对上；如果关键事实变了，它就要改。"
            "还没解决的是：执行能不能稳定，以及下一次靠什么拦住。" % (
                _txt(core, 100), answer))


def _stage_task(stage):
    if stage == "open":
        return _STAGE_TASK["stance"]
    return _STAGE_TASK.get(stage) or _CLOSE_STAGE_TASK


def _allowed_next(stage, state):
    position = (state or {}).get("position") or "unknown"
    if stage == "open":
        return ("stance",)
    if stage == "stance":
        return ("opponent",)
    if stage == "opponent":
        return ("self", "event") if position == "side" else ("event",)
    if stage == "self":
        return ("event",)
    if stage == "event":
        return ("close",)
    return ("close",)


def _default_next(stage, state):
    if stage == "open":
        return "stance"
    if stage == "stance":
        return "opponent"
    if stage == "opponent":
        return "self" if (state or {}).get("position") == "side" else "event"
    if stage == "self":
        return "event"
    return "close"


def _agent_state(state):
    state = state if isinstance(state, dict) else {}
    parts = [
        "stage=%s" % (state.get("stage") or "open"),
        "user_turns=%s" % (state.get("round") or 0),
        "position=%s" % (state.get("position") or "unknown"),
        "core_question=%s" % _txt(state.get("core_question"), 110),
    ]
    for key in ("stance_id", "user_view", "other_view", "self_view", "event_root", "answer"):
        value = _txt(state.get(key), 100)
        if value:
            parts.append("%s=%s" % (key, value))
    return "；".join(parts)


def _turn_system(skill, stage, state, allowed):
    return (
        "你是刘看山，正在和用户做「评论共思」。下面的项目 Skill 是唯一的行为说明。\n"
        "只输出 JSON，不要 Markdown、不要解释：\n"
        '{"reply":"一条消息，只做当前阶段的一件事，最多一个问句","next_stage":"stance|opponent|self|event|close",'
        '"done":false,"state_delta":{"core_question":"","stance_id":"","position":"side|none|unknown",'
        '"user_view":"","other_view":"","self_view":"","event_root":"","answer":""}}\n\n'
        "当前阶段：%s；本轮任务：%s\n"
        "唯一总问题：%s\n"
        "允许的 next_stage：%s\n"
        "已记录状态：%s\n\n"
        "硬边界：\n"
        "1. 只使用帖子原标题、正文/摘要和系统给的评论分析，不补外部事实、数字、人物、机构表态；\n"
        "2. 一个会话只有一个总问题，不得中途改写；\n"
        "3. 一次只推进一步：每轮必须给出你自己的一个明确判断，最多一个问题，问句不能代替判断；\n"
        "4. 不排名、不投票、不诊断具体个人；先理解对方最强的一点，再说它解释不了什么；\n"
        "5. 结论分四层：事实层必须说死，因果层必须带前提，价值层必须成对给（对谁划算、对谁不划算），"
        "立场层不替用户选但要把两条路的价码摆清；不写「你应该」「这说明你」；"
        "不许写「我推不动了」「先放着也行」「没法替你合起来」「这个不好说」；"
        "用户说停就 close 并给答案；\n"
        "6. 不追问用户的个人经历，不问「你是自己还是身边也有人」「有没有出处」；"
        "用户给范围性说法，一句「先按这个算」接住，直接往下推机制和代价；"
        "用户说「所以呢 / 然后呢 / 说人话 / 结论呢」，直接给答案，不再反问；\n"
        "7. 若给了【可引用的分析视角】，只能作为参照：先说「有一种分析视角认为」，"
        "再说它解释不了什么，不得当成事实，不得据此替用户站位。\n\n"
        "【产品 Skill】\n" % (
            stage, _stage_task(stage), _txt((state or {}).get("core_question"), 110),
            " / ".join(allowed), _agent_state(state))
        + _skill_text(_slice_comment_skill(skill, stage), 9000)
        + (_thinking_lens_block() if stage == "event" else "")
    )


def _history_text(state):
    lines = []
    for t in (state or {}).get("turns") or []:
        if not isinstance(t, dict):
            continue
        role = "用户" if t.get("role") == "user" else "看山"
        lines.append("%s：%s" % (role, _txt(t.get("text"), 220)))
    return "\n".join(lines[-10:]) or "（还没有对话）"


def turn(state, text, skill=""):
    """处理一轮用户回答，返回 reply/done/side/state。"""
    state = dict(state or {})
    text = _txt(text, 800)
    if not text:
        return {"reply": "你可以只写一句：你现在的第一反应是什么。",
                "done": False, "side": state.get("side") or "", "state": state}

    stage = state.get("stage") or "open"
    if stage == "close" or state.get("done"):
        return {"reply": "这次先聊到这里。你要是想接着看别的帖子，再喊我。",
                "done": True, "side": state.get("side") or "", "state": state}

    state.setdefault("turns", []).append({"role": "user", "text": text})
    state["round"] = int(state.get("round") or 0) + 1

    if _STOP_RE.search(text) or _FINAL_RE.search(text) or state["round"] >= MAX_ROUNDS:
        state["stage"] = "close"
        state["done"] = True
        reply = _fallback_close(state, text)
        state.setdefault("turns", []).append({"role": "assistant", "text": reply})
        return {"reply": reply, "done": True, "side": state.get("side") or "", "state": state}

    analysis = state.get("analysis") or {}
    if stage in ("opponent", "self", "event") and not _CHANGE_RE.search(text):
        guessed_position = state.get("position") or "unknown"
        guessed_id = state.get("stance_id") or ""
    else:
        guessed_position, guessed_id = _position_of(text, analysis, state.get("position") or "")
    working = dict(state)
    working["position"] = guessed_position
    if guessed_id:
        working["stance_id"] = guessed_id
        working["side"] = guessed_id
    exec_stage = _default_next(stage, working)
    allowed = _allowed_next(exec_stage, working)
    fallback = {
        "stance": _fallback_stance,
        "opponent": _fallback_opponent,
        "self": _fallback_self,
        "event": _fallback_event,
        "close": _fallback_close,
    }.get(exec_stage, _fallback_close)(working, text)

    prompt = (
        "帖子资料：\n%s\n\n评论分析：\n%s\n\n之前的对话：\n%s\n\n用户刚说：%s\n\n"
        "用户回答的是上一条「%s」阶段的问题；本轮请执行「%s」阶段，"
        "并判断 position/stance_id。next_stage 由系统决定，不要跳阶段。\n"
        "系统关键词提示（只作核对，判断不准就以你的判断为准）：position=%s，stance_id=%s"
        % (_post_brief({"title": state.get("post_title"), "summary": analysis.get("summary")}),
           _analysis_brief(analysis), _history_text(state), text, stage, exec_stage,
           guessed_position, guessed_id or "无")
    )
    if _LENS_ENABLED:
        lens = stance_library.render(
            stance_library.pick(text + " " + str(state.get("post_title") or "")),
            limit_chars=320)
        if lens:
            prompt += ("\n\n【可引用的分析视角】（只作参照，不是事实，也不是结论；"
                       "引用时必须说清它解释不了什么）\n" + lens)
    reply = ""
    # C2：正则只作提示，模型明确给出的 position 才算数；模型没给才回落正则并标 rule
    position = guessed_position
    position_source = "rule"
    stance_id = guessed_id or state.get("stance_id") or ""
    try:
        raw = service.chat_text(
            [{"role": "system", "content": _turn_system(skill, exec_stage, working, allowed)},
             {"role": "user", "content": prompt}],
            temperature=0.65,
            slot=getattr(service, "COMPANION_AUX_SLOT", None),
            timeout=50,
        )
        data = service.extract_json(raw or "") or {}
        if isinstance(data, dict):
            reply = _txt(data.get("reply"), _REPLY_LIMIT.get(exec_stage, 300))
            delta = data.get("state_delta")
            if isinstance(delta, dict):
                p = str(delta.get("position") or "").strip()
                if p in ("side", "none", "unknown"):
                    position = p
                    position_source = "model"
                sid = str(delta.get("stance_id") or "").strip()
                if sid and _view_by_id(analysis, sid):
                    stance_id = sid
                    position = "side"
                    position_source = "model"
                for key in ("user_view", "other_view", "self_view", "event_root", "answer"):
                    value = _txt(delta.get(key), 180)
                    if value:
                        state[key] = value
                if not state.get("core_question"):
                    value = _txt(delta.get("core_question"), 110)
                    if value:
                        state["core_question"] = value
    except Exception:
        log.exception("comment coach turn failed")

    if reply:
        reply, hit_abandon = skill_loader.sanitize_reply(reply)
        if hit_abandon:
            reply = fallback
    if not reply:
        reply = fallback
    # 非收束轮最多一个问句；收束轮必须给出答案，不能只留问题。
    # 先修剪（保留主判断句 + 一个问句），只有修剪后仍不合格才回落模板。
    if exec_stage != "close" and _question_count(reply) > 1:
        reply = _keep_one_question(reply, _REPLY_LIMIT.get(exec_stage, 300))
        if _question_count(reply) > 1:
            reply = fallback
    if exec_stage == "close" and not re.search(r"(答案是|我的答案|回到开头|回到.*问题)", reply):
        reply = _fallback_close(state, text)
    if position == "none":
        stance_id = ""
    reply = _txt(reply, _REPLY_LIMIT.get(exec_stage, 360))

    state["position"] = position
    state["position_source"] = position_source
    state["stance_id"] = stance_id
    state["side"] = stance_id
    state["stage"] = exec_stage
    state["done"] = exec_stage == "close"
    state.setdefault("turns", []).append({"role": "assistant", "text": reply})
    return {"reply": reply, "done": state["done"], "side": stance_id, "state": state}


def reflection_text(state, user_text):
    """回流画像时只记这次说过的话，不写成永久立场。"""
    analysis = (state or {}).get("analysis") or {}
    view = _view_by_id(analysis, (state or {}).get("stance_id") or (state or {}).get("side") or "")
    label = _view_label(view) if view else "还没归到具体一方"
    return ("在「%s」的评论共思里，他更靠向「%s」；原话：%s"
            % (_txt(analysis.get("focus"), 50), label, _txt(user_text, 120)))
