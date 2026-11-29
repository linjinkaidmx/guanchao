"""刘看山 · 共思状态机（P0）。

不是辩论，不是裁判。目标是把用户对一篇帖子的判断：
接住 → 需要时补一个没想到的点 → 温和校准 → 收成一张自己的想法卡。

设计约束：
- 开场只问一句，等用户自己发起话题，不预设讨论角度；
- 一次只推进一层，只在需要时问一个问题；
- 不替用户下结论，不逼用户站队；
- 事实错误可以温和纠正，价值偏好不判对错；
- 用户说不想继续，立即收束；
- LLM 不可用时用确定性兜底，不让接口 500。
"""
import logging
import re

import service

log = logging.getLogger("thinking_coach")

MAX_ROUNDS = 3
STAGES = ("open", "connect", "calibrate", "done")

_OPEN_QUESTION = "看完这篇帖子，你有什么感想或者感受？"

_INTRO_SYSTEM = """你是刘看山。用户刚在站内读完一篇知乎帖子，现在回到对话页。
请用 1-2 句话概括这篇帖子主要在讲什么，再问用户看完后的看法或感受。

只输出一个 JSON 对象，不要 Markdown、不要解释：
{
  "summary": "1-2 句，90 字内。只概括帖子核心信息和它在讲什么，不评价、不站队、不列点。",
  "question": "看完这篇帖子，你有什么看法或者感受？"
}

规则：
- 只使用标题和正文，不补外部事实、数字、人物；
- summary 不要重复标题，不要写“值得深思/引人深思/信息量很大”；
- 不要替用户总结立场，不要预设争议点；
- 如果正文只有摘要，就按摘要概括，不假装读过全文；
- question 只问一个，不超过 32 字。"""

_TURN_SYSTEM = """你是刘看山，一个陪用户把问题想透的思考伙伴，不是辩手、裁判或老师。
用户正在读一篇知乎帖子。你的任务：先接住他这句话，再决定要不要补一个认知增量。
严禁把对话变成审问、辩论或刻意引导。

只输出一个 JSON 对象，不要 Markdown、不要解释：
{
  "reply": "2-4 句，120 字内。先回应用户这句话本身；如果是感受，先接住感受，不急着分析；如果是判断/事实/问题，再补一个事实、视角或代价。",
  "question": "只问一个问题，32 字内；如果这轮不需要追问，可以为空字符串",
  "move": "connect|extend|calibrate|deepen|support",
  "user_state": "feeling|correct|incorrect|question|irrelevant|emotional|stop",
  "blindspot": "用户这句话里最值得继续想的一个盲点/未验证前提，20 字内；没有就空字符串",
  "done": false,
  "card": null
}

规则：
- 先判断用户这句话是感受、判断、事实还是问题：
  · 感受：第一轮只接住，不解释原因、不列点、不搭框架、不替他把感受翻译成帖子里的争议结构；如果追问，只问他自己是从哪一刻/哪一句开始有这种感觉；
  · 判断：先具体肯定对的部分，再补一个他可能没想到的点；
  · 事实错：温和说‘这条可能不对，我查到的是……’；
  · 推论跳步：只指‘哪一步’；价值偏好：说‘这不是对错，是优先级’，不判；
- 不要为了显得深刻硬补一个认知增量；如果这句话已经足够，就只回应，不追问；
- 一次最多补一个点，一次最多问一个问题，不问题轰炸；
- 不替用户下结论，不逼用户站队，不攻击作者/群体/动机；
- 用户情绪强或说不想聊：先接情绪，再给一个很小的下一步或直接收束；
- 用户只是重复立场、没有新理由：不要硬辩，改成帮他把理由说清楚；
- 只使用帖子内容；不要补外部数字，不要虚构用户的亲属、学校、专业、经历；
- 不知道就明确说‘这篇没给这个数’，然后用中性问法；
- 讽刺、揣测作者动机、给人贴标签都不要；
- 如果这是最后一轮，card 输出：
  {"claim":"用户现在的判断，40 字内","strongest":"他最强的理由，30 字内","blindspot":"还没解决的点，30 字内","next":"下一步可以验证什么，30 字内"}
- 不出现‘辩论、反驳、反方、站队、输赢’这些词。"""


def _txt(value, limit=160):
    if isinstance(value, (list, tuple)):
        value = "；".join(str(x).strip() for x in value if str(x).strip())
    text = re.sub(r"\s+", " ", str(value or "")).strip()
    return text[:limit]


def _one_question(value, fallback="你觉得这里最容易被忽略的代价是什么？"):
    q = _txt(value, 80)
    if not q:
        return fallback
    # 只保留第一个问句，避免模型一次抛多个问题
    for mark in ("？", "?"):
        if mark in q:
            q = q.split(mark)[0].strip() + "？"
            break
    if not q.endswith(("？", "?")):
        q += "？"
    return q[:80]


def _sentence_cut(text, limit=45):
    s = _txt(text, limit + 10)
    if len(s) <= limit:
        return s
    cut = re.split(r"(?<=[。！？；])", s)
    out = ""
    for part in cut:
        if len(out) + len(part) > limit:
            break
        out += part
    return (out or s[:limit]).strip()


def _fallback_analysis(post):
    title = _txt((post or {}).get("title"), 120)
    body = _txt((post or {}).get("content") or (post or {}).get("summary"), 1200)
    sentences = [x.strip() for x in re.split(r"(?<=[。！？])", body) if len(x.strip()) >= 12]
    facts = [_sentence_cut(x, 45) for x in sentences[:3]] or [_sentence_cut(title, 45)]
    return {
        "facts": facts,
        "tension": _sentence_cut(title, 70) or "这篇的争议点还没有被说清",
        "stakeholders": {"gain": "帖子里的主张方", "lose": "承担代价的一方"},
        "missing": "帖子没有把‘谁承担代价、代价有多大’说清楚",
    }


def _call(messages, timeout=30):
    return service.chat_text(
        messages, temperature=0.3, slot=service.COMPANION_AUX_SLOT, timeout=timeout)


def _post_brief(post, limit=2400):
    title = _txt((post or {}).get("title"), 160)
    body = _txt((post or {}).get("content") or (post or {}).get("summary"), limit)
    return "标题：%s\n正文：%s" % (title, body)


def _fallback_intro(post):
    title = _txt((post or {}).get("title"), 90)
    body = _txt((post or {}).get("content") or (post or {}).get("summary"), 1600)
    sentences = [x.strip() for x in re.split(r"(?<=[。！？])", body) if len(x.strip()) >= 14]
    summary = "".join(sentences[:2])[:110].strip()
    if not summary:
        summary = title[:90] or "这篇帖子讲了一件具体的事"
    return {"summary": summary, "question": _OPEN_QUESTION}


def post_intro(post):
    """回到对话页时，刘看山先概括这篇帖子，再问用户的看法/感受。"""
    title = _txt((post or {}).get("title"), 160)
    body = _txt((post or {}).get("content") or (post or {}).get("summary"), 2400)
    fallback = _fallback_intro(post)
    if not body:
        return fallback
    prompt = "帖子标题：%s\n帖子正文：%s\n\n请概括这篇帖子，并问用户看完后的看法或感受。" % (title, body)
    try:
        raw = _call([
            {"role": "system", "content": _INTRO_SYSTEM},
            {"role": "user", "content": prompt},
        ], timeout=25)
        data = service.extract_json(raw) or {}
    except Exception:
        log.exception("post intro llm failed")
        data = {}
    summary = _txt(data.get("summary"), 120) if isinstance(data, dict) else ""
    question = _txt(data.get("question"), 60) if isinstance(data, dict) else ""
    if not summary:
        summary = fallback["summary"]
    if not question or "？" not in question and "?" not in question:
        question = _OPEN_QUESTION
    return {"summary": summary, "question": question}


def start(post):
    """打开共思面板，只问一句，等用户先说；不预设讨论角度。"""
    return {
        "stage": "open",
        "round": 0,
        "analysis": None,
        "reply": _OPEN_QUESTION,
        "question": "",
        "user_claim": "",
        "blindspot": "",
        "post": {"title": (post or {}).get("title", ""),
                 "content": (post or {}).get("content") or (post or {}).get("summary", "")},
        "turns": [{"role": "assistant", "text": _OPEN_QUESTION}],
    }


def _wants_stop(text):
    t = _txt(text, 80)
    return bool(re.search(r"(不想聊|别问了|先到这里|算了|不聊了|停止|结束吧)", t))


def _build_card(state, data=None):
    card = (data or {}).get("card") if isinstance(data, dict) else None
    if not isinstance(card, dict):
        card = {}
    analysis = state.get("analysis") or _fallback_analysis(state.get("post") or {})
    claim = _txt(card.get("claim") or state.get("user_claim") or "你还在形成判断", 60)
    strongest = _txt(card.get("strongest") or "你已经开始区分事实和推论", 50)
    blindspot = _txt(card.get("blindspot") or state.get("blindspot")
                     or analysis.get("missing") or "还没验证的关键前提", 50)
    nxt = _txt(card.get("next") or "下一步把帖子没给的那个数据/范围查清楚", 60)
    return {"claim": claim, "strongest": strongest, "blindspot": blindspot, "next": nxt,
            "tension": _txt(analysis.get("tension"), 70)}


def _history_text(state):
    turns = state.get("turns") or []
    lines = []
    for t in turns[-6:]:
        role = "用户" if t.get("role") == "user" else "看山"
        lines.append("%s：%s" % (role, _txt(t.get("text"), 300)))
    return "\n".join(lines)


def turn(state, user_text):
    """处理用户一轮回答，返回 reply/question/stage/done/card。"""
    text = _txt(user_text, 600)
    if not text:
        return {"reply": "你可以只写一句：你现在的判断是什么。", "question": "你更在意这篇里的哪一点？",
                "stage": state.get("stage", "open"), "done": False, "card": None}

    stage = state.get("stage") or "open"
    if stage == "done":
        return {"reply": "这次先到这里。", "question": "", "stage": "done", "done": True,
                "card": state.get("card") or _build_card(state)}

    state.setdefault("turns", []).append({"role": "user", "text": text})
    state["user_claim"] = text[:120]

    if _wants_stop(text):
        state["stage"] = "done"
        state["card"] = _build_card(state, {"card": {"claim": text[:60], "strongest": "你愿意先停一下，这本身也是判断",
                                                     "blindspot": state.get("blindspot") or (state.get("analysis") or {}).get("missing"),
                                                     "next": "等你想继续时，再看这篇没给的那个数据"}})
        return {"reply": "好，这次先不往下推了。你能停下来，说明你已经知道哪里还没想清。",
                "question": "", "stage": "done", "done": True, "card": state["card"]}

    # 轮次映射：open → connect → calibrate → done，最多三轮用户回答
    if stage == "open":
        next_stage = "connect"
        stage_hint = ("这是第一轮：先回应用户说的内容。如果他在讲感受，只接住感受，不解释原因、不列点、不搭框架、"
                      "不替他把感受翻译成帖子里的争议结构；追问也只问他自己从哪一刻/哪一句开始有这种感觉。"
                      "如果他已经给出判断，再补一个他可能没想到的点。问不问由你判断，不必强行提问。")
    elif stage == "connect":
        next_stage = "calibrate"
        stage_hint = ("这是第二轮：先具体肯定用户对的部分；如果事实/推论/价值有一处需要校准，只指一处；"
                      "如果用户说得对，就补一个更深的边界，不要硬找问题。")
    else:
        next_stage = "done"
        stage_hint = ("这是最后一轮：不再开新方向。帮用户把现在的判断说清楚，指出一个还没解决的盲点，"
                      "给一个他可以自己验证的下一步；同时输出 card。")

    fallback_ctx = state.get("analysis") or _fallback_analysis(state.get("post") or {})
    prompt = (
        "帖子背景：\n%s\n\n对话：\n%s\n\n当前轮次：%s\n%s\n\n"
        "请按系统规则回复用户这句话。"
        % (_post_brief(state.get("post") or {}),
           _history_text(state), stage, stage_hint)
    )
    data = {}
    try:
        raw = _call([
            {"role": "system", "content": _TURN_SYSTEM},
            {"role": "user", "content": prompt},
        ], timeout=30)
        data = service.extract_json(raw) or {}
    except Exception:
        log.exception("thinking turn llm failed")

    reply = _txt(data.get("reply"), 150) if isinstance(data, dict) else ""
    question = _txt(data.get("question"), 80) if isinstance(data, dict) else ""
    if not reply:
        if next_stage == "done":
            reply = "你现在更接近一个具体判断了：%s。还有一个点没解决：%s。" % (
                _sentence_cut(text, 60), _sentence_cut(fallback_ctx.get("missing"), 50))
        else:
            reply = "我听到你的判断是：%s。这篇里还有一个点值得看：%s" % (
                _sentence_cut(text, 60), _sentence_cut(fallback_ctx.get("missing"), 50))
    if next_stage != "done":
        question = _one_question(question, "") if question else ""
    else:
        question = ""

    blindspot = _txt(data.get("blindspot"), 60) if isinstance(data, dict) else ""
    if blindspot:
        state["blindspot"] = blindspot

    card = None
    if next_stage == "done":
        card = _build_card(state, data)
        state["card"] = card
    state["stage"] = next_stage
    state["round"] = int(state.get("round") or 0) + 1
    state.setdefault("turns", []).append({"role": "assistant", "text": (reply + " " + question).strip()})
    return {"reply": reply, "question": question, "stage": next_stage,
            "done": next_stage == "done", "card": card}


def end(state):
    stage = "done"
    state["stage"] = stage
    card = state.get("card") or _build_card(state)
    state["card"] = card
    return {"reply": "这次先到这里。你已经有自己的判断了，不用急着把它说成结论。",
            "question": "", "stage": stage, "done": True, "card": card}
