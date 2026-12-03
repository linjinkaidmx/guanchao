# -*- coding: utf-8 -*-
"""观点成形：把一轮读帖共思，收成一篇用户自己的、能独立阅读的短文。

边界：
- 只重组用户在这一轮里说过的判断、理由和让步，不新增论点、案例、数据；
- 模型失败或产出不可用时退到确定性兜底，保证右栏任何时候都有东西可看；
- 这里不做发布、不做平台适配，只负责把话收成稿。
"""
import logging
import re

import service
import skill_loader

log = logging.getLogger("opinion")

MIN_CHARS = 260
MAX_CHARS = 560
MIN_WORDS = 240          # 少于这个字数，说明用户还没说够，不给他成稿
MAX_PARA = 6

_BAN_WORDS = ("综上所述", "总而言之", "值得注意的是", "不难发现", "浅谈", "探析")
_BAN_HEAD = ("我觉得", "我认为", "在我看来", "说实话", "其实", "说白了")

_SENT_SPLIT = re.compile(r"(?<=[。！？!?；;])\s*|(?<=[，,])\s*(?=[我你他这也但])")
_EMOJI = re.compile(
    "[\U0001F300-\U0001FAFF\U00002600-\U000027BF\U0001F000-\U0001F0FF\uFE0F\u200d]"
)
# 用户明确点头：这些短句前面的那句话，就算他自己的判断了
_ADOPT_RE = re.compile(
    r"(^\s*(嗯|对|是的|没错|就是|这就|这个|我认|认同|同意|认可|有道理|确实|按你说的|就这么|正是|好)"
    r"|说得对|你说的对|我认同|我认可|正是这样|就这个|就按这个|这个说法对|这句对|这个我认)"
)


def _clean(text) -> str:
    s = _EMOJI.sub("", str(text or ""))
    s = re.sub(r"[\r\n\t]+", " ", s)
    s = re.sub(r"\s{2,}", " ", s)
    return s.strip()


def _count(paras) -> int:
    return sum(len(str((p or {}).get("text") or "")) for p in (paras or []))


def user_lines(state) -> list:
    """(轮次, 原话) 列表，轮次从 1 开始，只留够长的发言。"""
    out = []
    for t in ((state or {}).get("turns") or []):
        if str((t or {}).get("role") or "") != "user":
            continue
        txt = _clean((t or {}).get("text"))
        if len(txt) >= 4:
            out.append((len(out) + 1, txt))
    return out


def adopted_lines(state, limit: int = 110) -> list:
    """被用户明确点头认可过的看山判断：(用户轮次, 判断原话)。

    只看短确认（「对」「就这个」「我认」），用户自己展开说的不算—那本来就在 user_lines 里。
    """
    out = []
    turns = (state or {}).get("turns") or []
    turn_no = 0
    prev_asst = ""
    for t in turns:
        if not isinstance(t, dict):
            continue
        role = str(t.get("role") or "")
        txt = _clean(t.get("text"))
        if role == "assistant":
            prev_asst = txt
            continue
        if role != "user":
            continue
        turn_no += 1
        if not prev_asst or len(txt) > 16 or not _ADOPT_RE.search(txt):
            continue
        claim = _clip(prev_asst, limit)
        if len(claim) >= 12:
            out.append((turn_no, claim))
    return out


def _prompt(state, post_title: str, lines) -> str:
    topic_hint = ""
    core = _clean((state or {}).get("core_question"))
    if core:
        topic_hint = "这场对话围绕的问题：%s\n" % core
    joined = "\n".join("%d. %s" % (n, t) for n, t in lines)
    adopt = adopted_lines(state)
    adopt_block = ""
    if adopt:
        adopt_block = (
            "\n用户明确点头认可过的判断（这些算他自己的观点，直接写成他的判断，"
            "不要写「有人说过」「有分析认为」「看山提到」）：\n%s\n"
            % "\n".join("%d. %s" % (n, t) for n, t in adopt)
        )
    return (
        "帖子标题：%s\n%s\n用户在这场对话里说过的原话（按轮次）：\n%s\n%s\n"
        "请把上面这些属于用户的话，收成一篇 380–420 字、能独立阅读的短文。"
        "只能重排和压缩这些原话与用户认可过的判断，不得新增任何论点、案例、数据。"
        "如果材料确实少，写到 340 字左右也可以，宁可短一点，不要靠空话凑字数。"
        "只输出 JSON。"
        % (post_title or "（无标题）", topic_hint, joined, adopt_block)
    )


def _normalize(data, post_title: str):
    """模型产出校验；不合格返回 None，交给兜底。"""
    if not isinstance(data, dict):
        return None
    title = _clean(data.get("title"))[:24]
    topic = _clean(data.get("topic"))[:12].strip("#＃ ")
    raw = data.get("paras")
    if not title or not topic or not isinstance(raw, list):
        return None

    paras = []
    for item in raw[:MAX_PARA]:
        if isinstance(item, str):
            item = {"text": item}
        if not isinstance(item, dict):
            continue
        text = _clean(item.get("text"))
        if len(text) < 12:
            continue
        role = str(item.get("role") or "body")
        if role not in ("lead", "body", "close"):
            role = "body"
        paras.append({"role": role, "text": text})
    if len(paras) < 3:
        return None

    total = _count(paras)
    if total < MIN_WORDS or total > MAX_CHARS:
        return None
    if any(w in "".join(p["text"] for p in paras) for w in _BAN_WORDS):
        return None

    src = data.get("source") if isinstance(data.get("source"), dict) else {}
    try:
        para = int(src.get("para") or 1)
    except Exception:
        para = 1
    para = max(0, min(para, len(paras) - 1))
    try:
        turn = int(src.get("turn") or 0)
    except Exception:
        turn = 0
    quote = _clean(src.get("quote"))[:40]

    return {
        "topic": topic,
        "title": title,
        "paras": [{"no": i + 1, **p} for i, p in enumerate(paras)],
        "chars": total,
        "source": {"para": para, "turn": turn, "quote": quote} if quote else None,
    }


def _sentences(lines):
    out = []
    for n, txt in lines:
        for piece in _SENT_SPLIT.split(txt):
            piece = _clean(piece).strip("，,。.；;：: ")
            if len(piece) >= 6:
                out.append((n, piece))
    return out


def _topic(title) -> str:
    """话题取标题的第一个意群，不把整句标题塞成话题。"""
    s = _clean(title)
    s = re.split(r"[，,。.！？!?：:、\s]", s)[0] if s else ""
    return s[:10]


def _clip(text, limit: int) -> str:
    """按标点就近截断，尽量不出现半句。"""
    s = _clean(text)
    if len(s) <= limit:
        return s
    cut = s[:limit]
    for mark in ("，", "、", "；", "。"):
        p = cut.rfind(mark)
        if p >= limit * 0.6:
            return cut[:p]
    return cut


def _fallback(lines, post_title: str, state=None):
    """兜底：按用户原话的语序拼，不生成任何新判断。"""
    topic = _topic(post_title) or _topic((state or {}).get("core_question")) or "这轮对话"
    sents = _sentences(lines) or _sentences(adopted_lines(state)) or [(1, topic)]
    core_n, core = max(sents, key=lambda kv: len(kv[1]))
    core = re.sub(r"^(%s)[，,]?" % "|".join(_BAN_HEAD), "", core).strip()
    title = _clip(core, 16) or topic

    lead = "关于「%s」，我把想到的这几句放在这里。" % topic
    paras = [{"role": "lead", "text": lead, "no": 1}]
    for n, s in sents:
        if s == core or len(paras) >= 4:
            continue
        paras.append({"role": "body", "text": _clip(s, 120), "no": len(paras) + 1})
    if len(paras) < 3:
        paras.append({"role": "body", "text": _clip(core, 120), "no": len(paras) + 1})
    paras.append({"role": "close", "text": "我把话说在这儿：%s" % _clip(core, 46),
                  "no": len(paras) + 1})

    return {
        "topic": topic,
        "title": title,
        "paras": paras,
        "chars": _count(paras),
        "source": {"para": 1, "turn": core_n, "quote": _clip(core, 30)},
        "fallback": True,
    }


def blank(post_title: str = ""):
    return {"topic": _topic(post_title), "title": "", "paras": [],
            "chars": 0, "source": None, "empty": True}


def progress(state) -> dict:
    """透明化返回观点成稿门槛进度（2 轮且累计 120 字）。"""
    lines = user_lines(state)
    adopt = adopted_lines(state)
    turns = len(lines) + len(adopt)
    chars = sum(len(t) for _, t in lines) + sum(len(t) for _, t in adopt)
    min_turns = 2
    min_chars = 120
    need_turns = max(0, min_turns - turns)
    need_chars = max(0, min_chars - chars)
    is_enough = (need_turns == 0 and need_chars == 0)
    if is_enough:
        hint = "素材已够，随时可以收成独立观点稿"
    elif need_turns > 0 and need_chars > 0:
        hint = "还差 %d 轮发言、约 %d 字具体看法即可成稿（当前 %d/%d 轮，%d/%d 字）" % (
            need_turns, need_chars, turns, min_turns, chars, min_chars
        )
    elif need_turns > 0:
        hint = "再回应 %d 轮即可成稿（当前 %d/%d 轮，%d/%d 字）" % (
            need_turns, turns, min_turns, chars, min_chars
        )
    else:
        hint = "再多说约 %d 字具体处境或理由即可成稿（当前 %d/%d 轮，%d/%d 字）" % (
            need_chars, turns, min_turns, chars, min_chars
        )
    return {
        "turns": turns,
        "min_turns": min_turns,
        "chars": chars,
        "min_chars": min_chars,
        "need_turns": need_turns,
        "need_chars": need_chars,
        "enough": is_enough,
        "hint": hint,
    }


def enough(state) -> bool:
    """用户说够没有：至少 2 轮、且总发言 120 字以上；点头认可的也算一轮。"""
    return bool(progress(state)["enough"])


def distill(state, post_title: str = "", post_id: int = 0):
    lines = user_lines(state)
    if not lines:
        return blank(post_title)

    art = None
    skill = skill_loader.read_skill("opinion-distill")
    try:
        raw = service.chat_text(
            [{"role": "system", "content": skill or "把用户说过的话收成一篇短文，只输出 JSON。"},
             {"role": "user", "content": _prompt(state, post_title, lines)}],
            temperature=0.55,
            slot=getattr(service, "COMPANION_AUX_SLOT", None),
            timeout=60,
        )
        art = _normalize(service.extract_json(raw or "") or {}, post_title)
    except Exception:
        log.exception("opinion distill failed")

    if not art:
        art = _fallback(lines, post_title, state)

    art["post_id"] = int(post_id or 0)
    art["user_turns"] = len(lines)
    return art
