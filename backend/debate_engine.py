# -*- coding: utf-8 -*-
"""双席思辨辩论引擎：法官调度左右席，按一辩→二辩→三辩→四辩生成 4 幕剧本。

为什么要有这一层
----------------
原来 /api/roundtable/script 是一个模型一次写完 4 幕（单模型剧本），
debate-side / debate-judge 两个 Skill 从未被任何代码读取。
本模块把两个 Skill 真正接上：法官先出辩题与举证责任，两个独立上下文
的辩手按扮演角色轮流发言，法官校验后再进入下一轮。

角色映射（前端舞台只有三种角色，见静态 normalizeActs）
    life        = 左席（温言，看具体人的代价）
    structure   = 右席（执尺，看前提、规则、证据）
    host        = 法官（刘看山）

前端硬约束
    最多 4 幕、每幕最多 10 条、每条 text ≤100 字、≥3 幕且 ≥16 句。
    本引擎输出 26 条 / 4 幕，留出余量。

失败策略
    任何环节拿不到合格内容 → 返回 None，由 main.py 回退到既有单模型剧本，
    保证线上永不黑屏。
"""
import json
import logging
import os
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import service
import skill_loader

log = logging.getLogger("debate_engine")

_MAX_LINES_PER_ACT = 10
_MAX_CHARS = 100
_MAX_RECORD = 8            # 公开交锋记录只带最近 8 条，控制上下文长度
_SIDES = ("life", "structure")
_SIDE_CN = {"life": "温言", "structure": "执尺"}
_ACT_TITLE = (
    "一、立论：各自把话立住",
    "二、驳论：抓对方最弱的一步",
    "三、质询：逼一句承认",
    "四、收束：代价归谁",
)

_JSON_HINT = (
    '只输出一个 JSON 对象，不要 Markdown、不要解释：\n'
    '{"messages":[{"beat":"定义","text":"给观众看的一条短消息"}],'
    '"handoff":{"my_strongest":"","opponent_weakest":"","concession":"","unresolved":""}}'
)


def _clean(value, limit=_MAX_CHARS):
    """收敛成一条可直接上屏的短句：压空白、去 markdown、去序数词、按句末截断。"""
    s = re.sub(r"\s+", " ", str(value or "")).strip()
    s = re.sub(r"^[-—•\s]*(首先|其次|最后|再者|第一|第二|第三)[，,、：:\s]*", "", s)
    s = re.sub(r"(\*\*|__|`|#|>)", "", s)
    s = s.strip(" \t\"'“”")
    if len(s) > limit:
        cut = s[:limit]
        pos = max(cut.rfind("。"), cut.rfind("！"), cut.rfind("？"), cut.rfind("；"), cut.rfind("，"))
        if pos >= 40:
            cut = cut[:pos + 1]
        s = cut.rstrip("，；、")
    return s


def _has_refusal(text):
    """二辩 attack 必须先接住对方最强点：用让步词做一层轻校验。"""
    return bool(re.search(r"(我不否认|这一点我认|你方说|你说.{0,12}(成立|有道理|对)|承认|不反对)", text))


def _is_closed_question(text):
    """三辩质询必须是闭合问题：能用一个短答回应。"""
    if text.count("？") + text.count("?") != 1:
        return False
    return bool(re.search(r"(是不是|是否|承认|能不能|会不会|有没有|哪一条|A还是B|还是)", text))


class _Debate:
    def __init__(self, post, summary="", url="", budget=45):
        self.post = post or {}
        self.topic = _clean(self.post.get("title") or summary or "一条帖子", 60)
        self.url = str(url or "")[:200]
        self.deadline = time.time() + max(20, int(budget))
        self.judge_skill = skill_loader.read_skill("debate-judge")
        self.side_skill = skill_loader.read_skill("debate-side")
        self.motion = ""
        self.burden = {"life": {}, "structure": {}}
        self.evidence = self._evidence(summary)
        self.record = []                       # 公开交锋记录 [(角色名, 文本)]
        self.case = {s: {"claims": [], "concessions": [], "handoff": {}} for s in _SIDES}
        self.meta = {"clash": "", "concession": "", "unresolved": ""}
        self.summary = {}

    # ------------------------------------------------------------ 基础
    def _evidence(self, summary):
        body = self.post.get("content") or self.post.get("summary") or summary or ""
        body = re.sub(r"\s+", " ", str(body)).strip()[:900]
        title = _clean(self.post.get("title"), 80)
        lines = ["标题：%s" % (title or "（无）")]
        if body:
            lines.append("正文或摘要：%s" % body)
        else:
            lines.append("正文或摘要：（只有标题，没有正文）")
        if self.url:
            lines.append("链接：%s" % self.url)
        return "\n".join(lines)

    def _out_of_time(self):
        return time.time() > self.deadline

    def _json(self, system, user, timeout=25):
        if self._out_of_time():
            return None
        try:
            raw = service.chat_text(
                [{"role": "system", "content": system}, {"role": "user", "content": user}],
                temperature=0.55,
                slot=getattr(service, "COMPANION_AUX_SLOT", None),
                timeout=timeout,
            )
            data = service.extract_json(raw or "")
            return data if isinstance(data, dict) else None
        except Exception as exc:
            log.warning("debate llm failed: %s: %s", type(exc).__name__, exc)
            return None

    def _record_block(self):
        if not self.record:
            return "（还没有交锋）"
        tail = self.record[-_MAX_RECORD:]
        return "\n".join("%s：%s" % (who, text) for who, text in tail)

    def _judge_slice(self, mode):
        if mode == "open":
            keep = ("核心立场", "第一步", "第二步", "第七步", "硬规则")
        elif mode == "bridge":
            keep = ("核心立场", "第七步", "硬规则")
        else:
            keep = ("核心立场", "第六步", "第七步", "硬规则")
        return skill_loader.slice_markdown(self.judge_skill, keep)

    def _side_slice(self, role_h3):
        keep = ("输出契约", "六条核心原则", "四个角色", "不抠字眼")
        h3 = {"四个角色": (role_h3,)} if role_h3 else None
        return skill_loader.slice_markdown(self.side_skill, keep, h3)

    # ------------------------------------------------------------ 法官开场
    def judge_open(self):
        prompt = (
            "你是本场双席思辨的法官。一个问题必然存在正反两方对立主张，你只做两件事：\n"
            "1. 从这条帖子里提炼唯一辩题；\n"
            "2. 明确给出正方（温言）与反方（执尺）针锋相对的核心主张，并分配各自的举证责任。\n\n"
            "讨论对象：%s\n%s\n\n"
            '只输出 JSON：{"motion":"唯一辩题，一句话",'
            '"left":{"claim":"正方温言核心主张，14到26字，立场鲜明","burden":"温言要证明什么","must_answer":"温言必须回答什么"},'
            '"right":{"claim":"反方执尺核心主张，14到26字，与正方直接对立","burden":"执尺要证明什么","must_answer":"执尺必须回答什么"}}\n'
            "要求：两方主张必须构成清晰的正反对立、各自都有可辩护的立足点，不做成「支持好人/反对坏人」的道德题。"
            % (self.topic, self.evidence)
        )
        data = self._json(self._judge_slice("open"), prompt, timeout=25)
        if not data:
            return False
        motion = _clean(data.get("motion"), 60)
        if not motion:
            return False
        self.motion = motion
        for side, key in (("life", "left"), ("structure", "right")):
            raw = data.get(key) or {}
            if not isinstance(raw, dict):
                continue
            self.burden[side] = {
                "claim": _clean(raw.get("claim"), 36),
                "burden": _clean(raw.get("burden"), 60),
                "must_answer": _clean(raw.get("must_answer"), 60),
            }
        return bool(self.burden["life"] and self.burden["structure"])

    # ------------------------------------------------------------ 辩手单次
    def _side(self, side, task, expect=1, validate=None, timeout=25, role_h3=""):
        """调一次辩手，返回合格文本列表；不合格重写一次，仍不合格返回 []。"""
        contract = {
            "side": side,
            "motion": self.motion,
            "burden": self.burden.get(side, {}),
            "must_answer": (self.burden.get(side) or {}).get("must_answer", ""),
            "case_file": self.case.get(side, {}),
        }
        system = (
            self._side_slice(role_h3)
            + "\n\n【本场契约】只代表「%s」，不得替对方说话。\n" % _SIDE_CN[side]
            + json.dumps(contract, ensure_ascii=False)
        )
        base = (
            "辩题：%s\n\n证据池：\n%s\n\n已公开的交锋：\n%s\n\n本轮任务：%s\n\n"
            "硬要求：每条 55 到 95 个汉字；一条只做一件事；不写「首先/其次/最后」；"
            "不虚构数字、人名、机构；不出现「赢/输/胜负/比分」。\n"
            % (self.motion, self.evidence, self._record_block(), task)
            + _JSON_HINT
        )

        for attempt in (1, 2):
            user = base if attempt == 1 else base + "\n\n上一次输出不合格，请重写。"
            data = self._json(system, user, timeout=timeout)
            if not data:
                continue
            raw = data.get("messages")
            if isinstance(raw, dict):
                raw = [raw]
            texts = []
            for item in (raw or []):
                if isinstance(item, dict):
                    t = _clean(item.get("text"))
                else:
                    t = _clean(item)
                if t:
                    texts.append(t)
            texts = texts[:max(1, expect)]
            if len(texts) < expect:
                continue
            if validate and not all(validate(t) for t in texts):
                continue
            handoff = data.get("handoff")
            if isinstance(handoff, dict):
                self.case[side]["handoff"] = {
                    "my_strongest": _clean(handoff.get("my_strongest"), 60),
                    "opponent_weakest": _clean(handoff.get("opponent_weakest"), 60),
                    "concession": _clean(handoff.get("concession"), 60),
                    "unresolved": _clean(handoff.get("unresolved"), 60),
                }
                c = max(self.case[side]["claims"], key=len, default="")
                if c:
                    self.case[side]["concessions"] = [self.case[side]["handoff"].get("concession") or ""]
            for t in texts:
                self.record.append((_SIDE_CN[side], t))
            return texts
        return []

    # ------------------------------------------------------------ 第 1 幕：立论
    def _construct(self, side):
        texts = self._side(
            side,
            "一辩立论，固定输出 4 条，分别是：定义、标准、主张、支撑与代价。"
            "定义只界定本场核心词，不抓对方一个词；标准要能操作；只立一个主主张；"
            "最后一条给两个理由，并主动承认一个己方代价。不要提前反驳对方。",
            expect=4,
            role_h3="一辩",
        )
        if texts:
            self.case[side]["claims"] = [texts[2]] if len(texts) > 2 else texts[:1]
        return texts

    def act_construct(self):
        # 先取开场白：_host_open 以「公开记录为空」判断本场是否刚开，必须在辩手发言前取。
        host_line = self._host_open()
        life, structure = [], []
        try:
            with ThreadPoolExecutor(max_workers=2) as pool:
                f1 = pool.submit(self._construct, "life")
                f2 = pool.submit(self._construct, "structure")
                life = f1.result(timeout=40) or []
                structure = f2.result(timeout=40) or []
        except Exception:
            log.exception("construct act failed")
        if len(life) < 4 or len(structure) < 4:
            return []
        lines = [{"role": "host", "text": host_line}] if host_line else []
        lines += [{"role": "life", "text": t} for t in life[:4]]
        lines += [{"role": "structure", "text": t} for t in structure[:4]]
        return lines

    def _host_open(self):
        if self.record:
            return ""
        left_claim = _clean(
            (self.burden.get("life") or {}).get("claim")
            or (self.burden.get("life") or {}).get("burden"),
            36,
        ).rstrip("。；，、")
        right_claim = _clean(
            (self.burden.get("structure") or {}).get("claim")
            or (self.burden.get("structure") or {}).get("burden"),
            36,
        ).rstrip("。；，、")
        if left_claim and right_claim:
            return _clean(
                "正方「温言」主张：%s；反方「执尺」主张：%s。" % (left_claim, right_claim),
                100,
            )
        return "正方「温言」主张先护住具体人的眼前处境；反方「执尺」主张先守住长期可复制的规则边界。"

    # ------------------------------------------------------------ 第 2 幕：驳论
    def act_refute(self):
        tasks = [
            ("life", "二辩驳论·第一轮 attack：先用一句话接住对方一辩最强的地方，再指出它在前提、"
                     "证据、归因或代价上的一个缺口，最后用一个具体后果说明这个缺口为什么重要。只打一处。",
             _has_refusal),
            ("structure", "二辩驳论·第一轮 respond：第一句必须先直接回答对方刚才的攻击，再防守，"
                          "再反打一处。不能绕开问题讲新论点。", None),
            ("life", "二辩驳论·第二轮 followup：先承认对方一半，再追一个更具体的问题。"
                     "不要重复上一轮，只说一轮。", None),
            ("structure", "二辩驳论·第二轮 respond：直接回答并把这个代价推回去，"
                          "指出对方在替谁承担代价这件事上没说清。", None),
        ]
        lines = []
        for side, task, check in tasks:
            got = self._side(side, task, expect=1, validate=check, role_h3="二辩")
            if not got:
                return []
            lines.append({"role": side, "text": got[0]})
        bridge = self._judge_bridge("二辩过后，真正拉开的是哪一个争点")
        if bridge:
            lines.append({"role": "host", "text": bridge})
        return lines

    # ------------------------------------------------------------ 第 3 幕：质询
    def act_cross(self):
        tasks = [
            ("life", "三辩质询·第一轮 ask：只问一个闭合问题，能用一个短答回应（是不是/是否/承认不承认）。"
                     "不要开放问题，不要一次问三个。", _is_closed_question),
            ("structure", "三辩质询·第一轮 answer：第一句直接回答问题，再解释。不能先讲背景。", None),
            ("life", "三辩质询·第二轮 followup：抓对方回答里最关键的一处松动，再追一个更窄的闭合问题。",
             _is_closed_question),
            ("structure", "三辩质询·第二轮 answer：直接回答，并说清这笔代价最后由谁承担。", None),
        ]
        lines = []
        for side, task, check in tasks:
            got = self._side(side, task, expect=1, validate=check, role_h3="三辩")
            if not got:
                return []
            lines.append({"role": side, "text": got[0]})
        bridge = self._judge_bridge("三辩过后，哪一处承认改变了前面的论证")
        if bridge:
            lines.append({"role": "host", "text": bridge})
        return lines

    # ------------------------------------------------------------ 第 4 幕：收束
    def _closing(self, side):
        return self._side(
            side,
            "四辩总结，输出 2 条：第一条回收本场真正的争点（不是字面词，是哪个前提或代价）；"
            "第二条承认己方这一场最容易被抓住的代价，并说明在什么条件下我方更成立。"
            "不引入新证据，不偷换辩题，不说对方彻底错了。",
            expect=2,
            role_h3="四辩",
        )

    def act_close(self):
        life, structure = [], []
        try:
            with ThreadPoolExecutor(max_workers=2) as pool:
                f1 = pool.submit(self._closing, "life")
                f2 = pool.submit(self._closing, "structure")
                life = f1.result(timeout=40) or []
                structure = f2.result(timeout=40) or []
        except Exception:
            log.exception("closing act failed")
        if len(life) < 2 or len(structure) < 2:
            return []
        summary = self._judge_summary()
        if len(summary) < 2:
            return []
        lines = [{"role": "life", "text": t} for t in life[:2]]
        lines += [{"role": "structure", "text": t} for t in structure[:2]]
        lines += [{"role": "host", "text": t} for t in summary[:3]]
        return lines

    def _judge_summary(self):
        prompt = (
            "你是本场法官，现在做收束总结，输出 3 条，每条 55 到 95 个汉字：\n"
            "第一条：回到真正争点，不重复辩题字面，指出这场实际争的是哪个前提、代价或边界；\n"
            "第二条：两边各自让我们看见了什么，各自没算进去什么；\n"
            "第三条：两边共同没回答的问题，并给出「在什么条件下哪一边更成立」，但不宣布胜负。\n\n"
            "另外输出一个 summary 对象，给前端收束卡用：\n"
            "consensus 写两边共同承认的一句（30 到 60 字，不写「双方都有道理」）；\n"
            "clash 写真正的分歧（30 到 60 字，必须具体）；\n"
            "unresolved 写两边都没回答的一个问题（30 到 60 字，以问号结尾）。\n\n"
            "辩题：%s\n证据池：\n%s\n\n本场交锋：\n%s\n\n"
            "不出现「赢/输/胜负/比分/最佳」；不替任何一方补它没说过的新论点。\n"
            % (self.motion, self.evidence, self._record_block())
            + _JSON_HINT.replace(
                '"messages":[{"beat":"定义","text":"给观众看的一条短消息"}]',
                '"messages":[{"beat":"收束","text":"给观众看的一条短消息"}],'
                '"summary":{"consensus":"两边共同承认的一句","clash":"真正的分歧","unresolved":"还没回答的问题？"}',
            )
        )
        data = self._json(self._judge_slice("summary"), prompt, timeout=30)
        if not data:
            return []
        raw = data.get("messages")
        if isinstance(raw, dict):
            raw = [raw]
        texts = []
        for item in (raw or []):
            t = _clean(item.get("text") if isinstance(item, dict) else item)
            if t:
                texts.append(t)
        texts = texts[:3]
        if len(texts) < 2:
            return []
        if any(re.search(r"(赢|输|胜负|比分|最佳辩手)", t) for t in texts):
            return []
        raw_summary = data.get("summary")
        if isinstance(raw_summary, dict):
            consensus = _clean(raw_summary.get("consensus"), 80)
            clash = _clean(raw_summary.get("clash"), 80)
            unresolved = _clean(raw_summary.get("unresolved"), 80)
            if consensus and clash and unresolved:
                self.summary = {
                    "consensus": consensus,
                    "clash": clash,
                    "unresolved": unresolved,
                }
        return texts

    def _judge_bridge(self, point):
        prompt = (
            "你是本场法官。用一句话（55 到 95 个汉字）点出：%s。"
            "只陈述这场发生了什么，不评价谁更强，不写「赢/输/胜负」。\n"
            "辩题：%s\n本场交锋：\n%s\n" % (point, self.motion, self._record_block())
            + _JSON_HINT
        )
        data = self._json(self._judge_slice("bridge"), prompt, timeout=20)
        if not data:
            return ""
        raw = data.get("messages")
        if isinstance(raw, dict):
            raw = [raw]
        for item in (raw or []):
            t = _clean(item.get("text") if isinstance(item, dict) else item)
            if t and not re.search(r"(赢|输|胜负|比分)", t):
                return t
        return ""

    # ------------------------------------------------------------ 组装
    def run(self):
        if not self.judge_skill or not self.side_skill:
            log.warning("debate skills missing")
            return None
        if not self.judge_open():
            log.warning("judge open failed")
            return None

        acts = []
        for idx, builder in enumerate((self.act_construct, self.act_refute, self.act_cross, self.act_close)):
            if self._out_of_time():
                log.warning("debate out of time at act %d", idx + 1)
                return None
            lines = builder() or []
            if len(lines) < 4:
                log.warning("act %d produced only %d lines", idx + 1, len(lines))
                return None
            acts.append({"title": _ACT_TITLE[idx], "lines": lines[:_MAX_LINES_PER_ACT]})

        total = sum(len(a["lines"]) for a in acts)
        if len(acts) < 3 or total < 16:
            return None
        flat = [line for act in acts for line in act["lines"]]
        return {
            "ok": True,
            "topic": self.topic[:36],
            "acts": acts,
            "total": total,
            "duration": 240,
            "source": "engine",
            "motion": self.motion,
            "summary": self.summary or {},
            "host": flat[0]["text"] if flat else "",
            "life": next((x["text"] for x in flat if x["role"] == "life"), ""),
            "structure": next((x["text"] for x in flat if x["role"] == "structure"), ""),
        }


def build_debate(post, summary="", url="", budget=45):
    """生成一场双席辩论的 4 幕剧本；失败返回 None（由调用方降级）。"""
    if getattr(service, "MOCK", False):
        return None
    try:
        engine = _Debate(post, summary=summary, url=url, budget=budget)
        return engine.run()
    except Exception:
        log.exception("build_debate crashed")
        return None


# ------------------------------------------------------------ 热榜剧本缓存与后台预热
_CACHE_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_debate_cache.json")
_CACHE_TTL = 6 * 3600       # 单条剧本缓存 6 小时，与思辨热榜刷新节奏对齐
_CACHE_MAX = 40             # 最多保留 40 条热议题，防止缓存文件膨胀
_cache_lock = threading.Lock()
_cache_mem = {}
_cache_loaded = False

_inflight_lock = threading.Lock()
_inflight = {}

_prewarm_lock = threading.Lock()
_prewarm_started = False
_prewarm_state = {"running": False, "last_at": 0.0, "warmed": 0, "topics": []}


def _topic_key(topic):
    s = re.sub(r"[\s「」『』《》“”‘’\"'，,。！？?!：:；;、…\.—\-]+", "", str(topic or "")).lower()
    return s[:48]


def _load_cache_locked():
    global _cache_loaded, _cache_mem
    if _cache_loaded:
        return
    _cache_loaded = True
    try:
        if not os.path.isfile(_CACHE_PATH):
            return
        with open(_CACHE_PATH, "r", encoding="utf-8") as f:
            raw = json.load(f)
        if not isinstance(raw, dict):
            return
        now = time.time()
        clean_map = {}
        for k, v in raw.items():
            if not isinstance(v, dict):
                continue
            ts = float(v.get("ts") or 0)
            data = v.get("data")
            if ts > 0 and (now - ts) < _CACHE_TTL and isinstance(data, dict) and data.get("acts"):
                clean_map[str(k)] = {"ts": ts, "topic": str(v.get("topic") or "")[:100], "data": data}
        _cache_mem = clean_map
    except Exception:
        log.exception("load debate cache failed")


def _save_cache_locked():
    try:
        tmp = _CACHE_PATH + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(_cache_mem, f, ensure_ascii=False)
        os.replace(tmp, _CACHE_PATH)
    except Exception:
        log.exception("save debate cache failed")


def get_cached_debate(topic):
    """命中 6 小时内有效缓存时立刻返回剧本副本（附 cached=True），未命中返回 None。"""
    key = _topic_key(topic)
    if not key:
        return None
    now = time.time()
    with _cache_lock:
        _load_cache_locked()
        entry = _cache_mem.get(key)
        if not entry:
            return None
        age = now - float(entry.get("ts") or 0)
        if age >= _CACHE_TTL:
            _cache_mem.pop(key, None)
            return None
        data = entry.get("data")
        if not isinstance(data, dict) or not data.get("acts"):
            return None
        out = dict(data)
        out["cached"] = True
        out["cached_age_sec"] = int(max(0, age))
        return out


def put_cached_debate(topic, result):
    """只缓存真实模型/双席引擎产出的有效剧本，不缓存降级兜底稿。"""
    key = _topic_key(topic)
    if not key or not isinstance(result, dict):
        return False
    if not result.get("ok") or not result.get("acts"):
        return False
    if result.get("source") not in ("engine", "model"):
        return False
    payload = {k: v for k, v in result.items() if k not in ("cached", "cached_age_sec")}
    with _cache_lock:
        _load_cache_locked()
        _cache_mem[key] = {"ts": time.time(), "topic": str(topic or "")[:100], "data": payload}
        if len(_cache_mem) > _CACHE_MAX:
            oldest = sorted(_cache_mem.items(), key=lambda kv: float(kv[1].get("ts") or 0))
            for old_k, _ in oldest[:len(_cache_mem) - _CACHE_MAX]:
                _cache_mem.pop(old_k, None)
        _save_cache_locked()
    return True


def build_debate_cached(post, summary="", url="", budget=48, use_cache=True):
    """带缓存 + 同题单飞合流的双席辩论构建入口。"""
    topic = (post or {}).get("title") or summary or ""
    if use_cache:
        hit = get_cached_debate(topic)
        if hit:
            return hit

    key = _topic_key(topic)
    wait_ev = None
    own_ev = None
    if key and use_cache:
        with _inflight_lock:
            existing = _inflight.get(key)
            if existing is not None:
                wait_ev = existing
            else:
                own_ev = threading.Event()
                _inflight[key] = own_ev

    if wait_ev is not None:
        wait_ev.wait(timeout=min(max(15, int(budget)), 45))
        hit = get_cached_debate(topic)
        if hit:
            return hit

    try:
        res = build_debate(post, summary=summary, url=url, budget=budget)
        if res and res.get("acts"):
            put_cached_debate(topic, res)
        return res
    finally:
        if own_ev is not None and key:
            with _inflight_lock:
                if _inflight.get(key) is own_ev:
                    _inflight.pop(key, None)
            own_ev.set()


def prewarm_hot_debates(items, top_n=5, budget=48):
    """顺序预热热榜前 top_n 条议题的双席剧本，已缓存且未过期的条目自动跳过。"""
    if getattr(service, "MOCK", False):
        return 0
    cand = []
    seen = set()
    for it in (items or []):
        if not isinstance(it, dict):
            continue
        title = _clean(it.get("title") or "", 100)
        key = _topic_key(title)
        if not title or not key or key in seen:
            continue
        seen.add(key)
        cand.append({
            "title": title,
            "summary": _clean(it.get("summary") or "", 700),
            "url": str(it.get("url") or "")[:300],
        })
        if len(cand) >= max(1, int(top_n)):
            break

    if not cand:
        return 0

    with _prewarm_lock:
        if _prewarm_state["running"]:
            return 0
        _prewarm_state["running"] = True

    warmed = 0
    warmed_titles = []
    try:
        for item in cand:
            if get_cached_debate(item["title"]):
                warmed += 1
                warmed_titles.append(item["title"][:32])
                continue
            log.info("debate prewarm start: %s", item["title"][:40])
            res = build_debate_cached(
                {"title": item["title"], "summary": item["summary"]},
                summary=item["summary"],
                url=item["url"],
                budget=budget,
                use_cache=True,
            )
            if res and res.get("acts"):
                warmed += 1
                warmed_titles.append(item["title"][:32])
                log.info("debate prewarm ok: %s (%d lines)", item["title"][:40], res.get("total") or 0)
            else:
                log.warning("debate prewarm skipped/failed: %s", item["title"][:40])
            time.sleep(1.5)
    except Exception:
        log.exception("debate prewarm loop failed")
    finally:
        with _prewarm_lock:
            _prewarm_state["running"] = False
            _prewarm_state["last_at"] = time.time()
            _prewarm_state["warmed"] = warmed
            _prewarm_state["topics"] = warmed_titles
    return warmed


def start_prewarm_scheduler(get_items_fn, top_n=5, initial_delay=6, interval_sec=1800):
    """启动后台守护线程：服务启动后延迟预热热榜前 top_n 条，随后每 30 分钟补齐新榜。"""
    global _prewarm_started
    if getattr(service, "MOCK", False):
        return False
    with _prewarm_lock:
        if _prewarm_started:
            return False
        _prewarm_started = True

    def _worker():
        time.sleep(max(1, int(initial_delay)))
        while True:
            try:
                items = get_items_fn() or []
                prewarm_hot_debates(items, top_n=top_n, budget=48)
            except Exception:
                log.exception("debate prewarm scheduler cycle failed")
            time.sleep(max(120, int(interval_sec)))

    t = threading.Thread(target=_worker, name="debate-prewarm", daemon=True)
    t.start()
    log.info("debate prewarm scheduler started (top_n=%d, initial_delay=%ds)", top_n, initial_delay)
    return True


def prewarm_status():
    """供 /api/health 返回轻量级缓存健康度。"""
    now = time.time()
    with _cache_lock:
        _load_cache_locked()
        valid = [v.get("topic", "")[:28] for v in _cache_mem.values() if (now - float(v.get("ts") or 0)) < _CACHE_TTL]
    with _prewarm_lock:
        return {
            "cached_count": len(valid),
            "running": bool(_prewarm_state["running"]),
            "last_at": int(_prewarm_state["last_at"]),
            "topics": valid[:8],
        }
