# -*- coding: utf-8 -*-
"""「入局 · 热榜当事人沙盘」推演引擎。

设计目标：
1. 任意一条知乎热榜或自拟争议，都能实时生成 3 回合两难推演局：
   - setup：生成围观立场（2选1）+ 2 个对立当事人身份 + 3 项现实筹码 + 各身份第 1 回合情景与选项；
   - step(round 1/2)：承接玩家选择或自由输入，推演连锁后果、筹码变化与下一回合；
   - step(round 3)：一次调用同时返回第 3 回合后果与「观潮 · 入局签」反转对照结算。
2. 热榜 Top 5 预热缓存（6 小时内存+落盘 + single-flight 去重），保证选完身份后第 1 回合 0 延迟秒弹。
3. 全链路严格 JSON 清洗与确定性兜底，保证任何网络抖动都不白屏、不 500。
"""
import hashlib
import json
import logging
import os
import re
import threading
import time

import service
import skill_loader

log = logging.getLogger("sandbox_engine")

_CACHE_VERSION = 2
_CACHE_TTL_SEC = 6 * 3600
_CACHE_MAX_ITEMS = 60
_CACHE_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_sandbox_cache.json")
_CACHE_LOCK = threading.Lock()
_CACHE: dict = {}
_INFLIGHT: dict = {}
_PREWARM_STARTED = False
_PREWARM_LOCK = threading.Lock()

_SCENE_BGS = ("street", "office", "court", "campus", "hospital", "screen")
_SCENE_DEFAULT_NARRATOR = {
    "street": "暮色压低，街口的灯光把潮湿的路面拉得很长。",
    "office": "整层楼只剩这盏台灯亮着，屏幕上的倒计时没停。",
    "court": "长桌两头各自摊开纸页，房间里安静得只听见翻纸声。",
    "campus": "礼堂窗外银杏落了一地，讲台上的话筒还没关。",
    "hospital": "长廊尽头飘着淡淡消毒水味，病房门半掩着透出微光。",
    "screen": "屏幕上的声浪一层盖过一层，聚光灯正慢慢转向你。",
}


def _guess_scene_bg(text: str, default: str = "street") -> str:
    t = str(text or "").lower()
    rules = (
        ("hospital", ("医院", "病房", "手术", "清创", "断臂", "伤者", "医生", "病床", "心理", "失眠", "停药", "急诊")),
        ("court", ("法庭", "律师", "仲裁", "监管", "监察", "法律", "赔偿", "安全绳", "警方", "追责", "合规", "听证", "调解", "协议")),
        ("office", ("实习", "hr", "老板", "加班", "裁员", "大厂", "职场", "面试", "offer", "工位", "部门", "主管", "内推", "工资")),
        ("campus", ("学校", "大学", "学生", "考研", "论文", "评奖", "诗词", "文学", "老师", "教授", "学术", "礼堂", "校园", "宿舍")),
        ("screen", ("热搜", "舆论", "视频", "评论区", "网暴", "网友", "记者", "发声明", "热榜", "平台", "ai", "大模型", "算法", "直播")),
        ("street", ("厂门", "工厂", "街道", "物业", "住户", "小区", "外卖", "街口", "社区", "房租", "装修", "邻里")),
    )
    for bg, kws in rules:
        if any(k in t for k in kws):
            return bg
    return default if default in _SCENE_BGS else "street"


def _norm_scene_bg(raw_bg, text_hint: str = "", fallback: str = "street") -> str:
    b = str(raw_bg or "").strip().lower()
    if b in _SCENE_BGS:
        return b
    return _guess_scene_bg(text_hint, default=fallback)


def _norm_narrator(raw_nar, bg: str) -> str:
    n = _clean(raw_nar, 28)
    return n if len(n) >= 6 else _SCENE_DEFAULT_NARRATOR.get(bg, _SCENE_DEFAULT_NARRATOR["street"])


def _clean(value, limit=100) -> str:
    s = re.sub(r"\s+", " ", str(value or "")).strip()
    s = re.sub(r"(\*\*|__|`|#|>)", "", s)
    s = s.strip(" \t\"'“”")
    if len(s) > limit:
        cut = s[:limit]
        pos = max(cut.rfind("。"), cut.rfind("！"), cut.rfind("？"), cut.rfind("；"), cut.rfind("，"))
        if pos >= max(12, limit // 2):
            cut = cut[:pos + 1]
        s = cut.rstrip("，；、")
    return s


def _parse_json(raw: str):
    txt = (raw or "").strip()
    if not txt:
        return None
    txt = re.sub(r"^```(?:json)?\s*|\s*```$", "", txt, flags=re.I)
    m = re.search(r"\{[\s\S]*\}", txt)
    try:
        obj = json.loads(m.group(0) if m else txt)
        return obj if isinstance(obj, dict) else None
    except Exception:
        return None


def _cache_key(title: str) -> str:
    norm = re.sub(r"[\s，。！？、：；“”\"'（）()【】《》\-—·…]+", "", str(title or "")).lower()[:60]
    raw = f"v{_CACHE_VERSION}:{norm}" if norm else f"v{_CACHE_VERSION}:default"
    return hashlib.md5(raw.encode("utf-8")).hexdigest()[:16]


def _load_disk_cache():
    if not os.path.exists(_CACHE_FILE):
        return
    try:
        with open(_CACHE_FILE, "r", encoding="utf-8") as f:
            raw = json.load(f)
        if not isinstance(raw, dict):
            return
        now = time.time()
        with _CACHE_LOCK:
            for k, v in raw.items():
                if isinstance(v, dict) and now - float(v.get("ts") or 0) < _CACHE_TTL_SEC and isinstance(v.get("data"), dict):
                    _CACHE[k] = v
    except Exception:
        log.warning("sandbox disk cache load skipped", exc_info=True)


def _save_disk_cache():
    try:
        with _CACHE_LOCK:
            now = time.time()
            live = {k: v for k, v in _CACHE.items() if now - float(v.get("ts") or 0) < _CACHE_TTL_SEC}
            if len(live) > _CACHE_MAX_ITEMS:
                keep = sorted(live.items(), key=lambda kv: float(kv[1].get("ts") or 0), reverse=True)[:_CACHE_MAX_ITEMS]
                live = dict(keep)
            _CACHE.clear()
            _CACHE.update(live)
            payload = dict(live)
        tmp = _CACHE_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False)
        os.replace(tmp, _CACHE_FILE)
    except Exception:
        log.warning("sandbox disk cache save skipped", exc_info=True)


_load_disk_cache()


def _clamp_int(val, lo=0, hi=100, default=55) -> int:
    try:
        n = int(round(float(val)))
    except Exception:
        n = default
    return max(lo, min(hi, n))


def _norm_choices(raw_choices, fallback_choices) -> list:
    out = []
    if isinstance(raw_choices, list):
        for i, row in enumerate(raw_choices[:3]):
            if isinstance(row, dict):
                txt = _clean(row.get("text") or row.get("label"), 28)
            else:
                txt = _clean(row, 28)
            if txt and all(x["text"] != txt for x in out):
                out.append({"id": f"c{len(out)+1}", "text": txt})
    if len(out) < 2:
        return [dict(x) for x in fallback_choices]
    return out[:3]


def _fallback_setup(title: str, summary: str = "") -> dict:
    t = _clean(title or "这场热榜争议", 42)
    short_t = t[:16]
    bg_main = _guess_scene_bg(t + " " + summary, "street")
    bg_alt = "court" if bg_main != "court" else "office"
    return {
        "topic": t,
        "hook": _clean(summary or f"围绕「{short_t}」，眼前止损与守住规则正撞在同一条窄路上。", 48),
        "scene_bg": bg_main,
        "narrator": _SCENE_DEFAULT_NARRATOR[bg_main],
        "stances": [
            {"id": "a", "label": "规则底线不能松", "desc": "一旦开个口子，后面所有人都得一起买单"},
            {"id": "b", "label": "先看具体人的难处", "desc": "抽离现实成本谈正确，往往落不到当事者头上"},
        ],
        "meters": [
            {"key": "m1", "label": "现实筹码", "value": 55},
            {"key": "m2", "label": "原则口碑", "value": 60},
            {"key": "m3", "label": "后续余地", "value": 55},
        ],
        "roles": [
            {
                "id": "r1",
                "name": "直接承压的当事方",
                "tagline": "期限就在明晚，退一步憋屈、硬扛代价立刻落头上",
                "scene_bg": bg_main,
                "narrator": _SCENE_DEFAULT_NARRATOR[bg_main],
                "scene": f"关于「{short_t}」的风波突然烧到你头上。距离必须给出答复只剩 24 小时，身边已有熟人私下提醒你别硬碰硬，可一旦低头，后面再想翻身会更难。",
                "wenyan": "先扛过明晚这一关，把自己熬垮了谁也不会替你发声。",
                "zhichi": "今天为图省事签下的让步，三个月后就会变成别人压你的先例。",
                "choices": [
                    {"id": "c1", "text": "公开讲清事实，按规则硬刚到底"},
                    {"id": "c2", "text": "私下找中间人协调，先换一个折中方案"},
                    {"id": "c3", "text": "暂时按兵不动，暗中留存证据再挑时机"},
                ],
            },
            {
                "id": "r2",
                "name": "拍板担责的经手方",
                "tagline": "上面催着息事宁人，下面盯着你给个说法",
                "scene_bg": bg_alt,
                "narrator": _SCENE_DEFAULT_NARRATOR[bg_alt],
                "scene": f"「{short_t}」已经开始在圈子里传开。上级要求你在下班前压住风险别扩大，但真按死板流程办，眼前最无辜的人会最先受损，消息一旦走漏舆论马上反噬。",
                "wenyan": "流程冷冰冰的，但对面站着的是活生生要过日子的人。",
                "zhichi": "你今天私下破例放一马，明天所有人都来找你要同样待遇。",
                "choices": [
                    {"id": "c1", "text": "严格照章办事，把责任边界写得清清楚楚"},
                    {"id": "c2", "text": "在权限边缘给对方留一条缓冲通道"},
                    {"id": "c3", "text": "把争议原样上报，拉上更高层共同拍板"},
                ],
            },
        ],
        "source": "fallback",
    }


def _normalize_setup(data: dict, title: str, summary: str) -> dict | None:
    if not isinstance(data, dict):
        return None
    fb = _fallback_setup(title, summary)
    hook = _clean(data.get("hook"), 54) or fb["hook"]

    stances = []
    raw_stances = data.get("stances") if isinstance(data.get("stances"), list) else []
    for idx, row in enumerate(raw_stances[:2]):
        if not isinstance(row, dict):
            continue
        lbl = _clean(row.get("label"), 14)
        desc = _clean(row.get("desc"), 28)
        if lbl:
            stances.append({"id": "a" if idx == 0 else "b", "label": lbl, "desc": desc or fb["stances"][idx]["desc"]})
    if len(stances) < 2:
        stances = fb["stances"]

    meters = []
    raw_meters = data.get("meters") if isinstance(data.get("meters"), list) else []
    for idx, row in enumerate(raw_meters[:3]):
        if not isinstance(row, dict):
            continue
        lbl = _clean(row.get("label"), 6)
        if lbl:
            meters.append({
                "key": f"m{idx+1}",
                "label": lbl,
                "value": _clamp_int(row.get("value"), 40, 70, 55),
            })
    if len(meters) < 3:
        meters = fb["meters"]

    roles = []
    raw_roles = data.get("roles") if isinstance(data.get("roles"), list) else []
    for idx, row in enumerate(raw_roles[:2]):
        if not isinstance(row, dict):
            continue
        fb_r = fb["roles"][idx]
        name = _clean(row.get("name"), 14)
        scene = _clean(row.get("scene"), 115)
        if not name or len(scene) < 20:
            continue
        r_bg = _norm_scene_bg(row.get("scene_bg"), name + " " + scene + " " + title, fb_r["scene_bg"])
        roles.append({
            "id": f"r{idx+1}",
            "name": name,
            "tagline": _clean(row.get("tagline"), 26) or fb_r["tagline"],
            "scene_bg": r_bg,
            "narrator": _norm_narrator(row.get("narrator"), r_bg),
            "scene": scene,
            "wenyan": _clean(row.get("wenyan"), 36) or fb_r["wenyan"],
            "zhichi": _clean(row.get("zhichi"), 36) or fb_r["zhichi"],
            "choices": _norm_choices(row.get("choices"), fb_r["choices"]),
        })
    if len(roles) < 2:
        return None

    top_bg = _norm_scene_bg(data.get("scene_bg"), title + " " + hook, roles[0]["scene_bg"])
    return {
        "topic": _clean(title, 48) or fb["topic"],
        "hook": hook,
        "scene_bg": top_bg,
        "narrator": _norm_narrator(data.get("narrator"), top_bg),
        "stances": stances,
        "meters": meters,
        "roles": roles,
        "source": "llm",
    }


def _build_default_state(setup_data: dict) -> dict:
    roles = setup_data.get("roles") or []
    stances = setup_data.get("stances") or []
    r0 = roles[0] if roles else {}
    s0 = stances[0] if stances else {}
    return {
        "topic": setup_data.get("topic") or "",
        "initial_stance_label": s0.get("label") or "",
        "role_name": r0.get("name") or "",
        "role_tagline": r0.get("tagline") or "",
        "round": 1,
        "meters": [dict(m) for m in (setup_data.get("meters") or [])],
        "current_scene": r0.get("scene") or "",
        "history": [],
    }


def _attach_next_state(res: dict, prev_state: dict, choice_text: str) -> dict:
    prev = prev_state if isinstance(prev_state, dict) else {}
    cur_round = max(1, min(3, int(prev.get("round") or 1)))
    hist = list(prev.get("history") or [])
    hist.append({
        "round": cur_round,
        "scene": _clean(prev.get("current_scene"), 95),
        "choice": _clean(choice_text, 60),
        "consequence": _clean(res.get("consequence"), 80),
    })
    next_state = {
        "topic": _clean(prev.get("topic"), 48),
        "initial_stance_label": _clean(prev.get("initial_stance_label"), 24),
        "role_name": _clean(prev.get("role_name"), 18),
        "role_tagline": _clean(prev.get("role_tagline"), 30),
        "round": int(res.get("round") or (3 if res.get("done") else cur_round + 1)),
        "meters": [dict(m) for m in (res.get("meters") or prev.get("meters") or [])],
        "current_scene": _clean(res.get("scene") or prev.get("current_scene"), 115),
        "history": hist[-6:],
        "done": bool(res.get("done")),
    }
    res["state"] = next_state
    return res


def setup_sandbox(title: str, summary: str = "", url: str = "", force: bool = False) -> dict:
    """生成或命中缓存的「入局」开局包（含双身份、第 1 回合与可直接推进的 default_state）。"""
    clean_title = _clean(title or "这场热榜争议", 60)
    clean_sum = _clean(summary, 320)
    key = _cache_key(clean_title)
    now = time.time()

    if not force:
        with _CACHE_LOCK:
            hit = _CACHE.get(key)
            if hit and now - float(hit.get("ts") or 0) < _CACHE_TTL_SEC:
                res = json.loads(json.dumps(hit["data"], ensure_ascii=False))
                res["cached"] = True
                res["url"] = str(url or "")[:240]
                res["state"] = _build_default_state(res)
                return res

    # single-flight 去重
    wait_ev = None
    with _CACHE_LOCK:
        if not force and key in _INFLIGHT:
            wait_ev = _INFLIGHT[key]
        else:
            ev = threading.Event()
            _INFLIGHT[key] = ev
    if wait_ev is not None:
        wait_ev.wait(timeout=26)
        with _CACHE_LOCK:
            hit = _CACHE.get(key)
            if hit:
                res = json.loads(json.dumps(hit["data"], ensure_ascii=False))
                res["cached"] = True
                res["url"] = str(url or "")[:240]
                res["state"] = _build_default_state(res)
                return res

    result = None
    try:
        if not service.MOCK:
            system = skill_loader.read_skill_slice("topic-sandbox", ("核心叙事纪律", "阶段：setup"))
            user_msg = (
                f"热榜标题：{clean_title}\n"
                + (f"背景摘要：{clean_sum}\n" if clean_sum else "")
                + "请生成开局包 JSON。"
            )
            raw = service.chat_text(
                [{"role": "system", "content": system}, {"role": "user", "content": user_msg}],
                temperature=0.55,
                slot=service.STORY_VERIFY_SLOT,
                timeout=26,
            )
            parsed = _parse_json(raw)
            result = _normalize_setup(parsed, clean_title, clean_sum)
    except Exception:
        log.exception("sandbox setup llm failed for %s", clean_title)
    finally:
        if not result:
            result = _fallback_setup(clean_title, clean_sum)
        with _CACHE_LOCK:
            if result.get("source") == "llm":
                _CACHE[key] = {"ts": time.time(), "data": result}
            ev_done = _INFLIGHT.pop(key, None)
            if ev_done:
                ev_done.set()
        if result.get("source") == "llm":
            threading.Thread(target=_save_disk_cache, daemon=True).start()

    out = json.loads(json.dumps(result, ensure_ascii=False))
    out["cached"] = False
    out["url"] = str(url or "")[:240]
    out["state"] = _build_default_state(out)
    return out


def _apply_deltas(meters: list, raw_deltas: dict) -> tuple:
    deltas = {}
    updated = []
    for idx, m in enumerate(meters[:3]):
        k = str(m.get("key") or f"m{idx+1}")
        cur = _clamp_int(m.get("value"), 0, 100, 55)
        d = _clamp_int((raw_deltas or {}).get(k, 0), -25, 22, 0)
        nv = max(5, min(98, cur + d))
        deltas[k] = nv - cur
        updated.append({"key": k, "label": str(m.get("label") or f"筹码{idx+1}")[:6], "value": nv})
    return updated, deltas


def _fallback_step(state: dict, choice_text: str, is_custom: bool) -> dict:
    rnd = int(state.get("round") or 1)
    meters = state.get("meters") or [
        {"key": "m1", "label": "现实筹码", "value": 55},
        {"key": "m2", "label": "原则口碑", "value": 60},
        {"key": "m3", "label": "后续余地", "value": 55},
    ]
    short_c = _clean(choice_text, 24) or "你的这一步"
    if rnd >= 3:
        updated, deltas = _apply_deltas(meters, {"m1": -10, "m2": 12, "m3": -5})
        before = _clean(state.get("initial_stance_label") or "入局前的直觉判断", 18)
        return {
            "done": True,
            "round": 3,
            "consequence": f"你最后选择了「{short_c}」。风波暂时落听，但这一步留下的现实账单也真实落到了你名下。",
            "deltas": deltas,
            "meters": updated,
            "scene_bg": "court",
            "narrator": _SCENE_DEFAULT_NARRATOR["court"],
            "verdict": {
                "seal": "底线权衡派",
                "after_shift": f"入局前你倾向「{before}」，真坐进当事位置后，你还是用现实代价换了一次折中。",
                "note": "三轮走完，没有一步是白拿的。你守住了最不想让的那条线，但也亲眼看见另一侧的压力并非凭空而来。",
                "open_question": "如果换你来定规则，最该先替谁兜底？",
            },
            "source": "fallback",
        }
    next_r = rnd + 1
    updated, deltas = _apply_deltas(meters, {"m1": -12 if rnd == 1 else 8, "m2": 8 if rnd == 1 else -12, "m3": -5})
    fb_bg = "screen" if next_r == 2 else "court"
    return {
        "done": False,
        "round": next_r,
        "consequence": (
            f"你使出「{short_c}」后，局面并没有按温和剧本走——对方立刻拉高了条件，旁观者也开始站队。"
            if is_custom else
            f"你选了「{short_c}」，眼前压力稍微松动，但新的麻烦紧跟着冒了出来。"
        ),
        "deltas": deltas,
        "meters": updated,
        "scene_bg": fb_bg,
        "narrator": _SCENE_DEFAULT_NARRATOR[fb_bg],
        "scene": (
            "消息在群里传开，原本中立的熟人发来语音劝你别把事情闹僵；与此同时，对面的最后通牒提前到了今晚八点。"
            if next_r == 2 else
            "只剩最后一次拍板机会：有人愿意私下替你兜一半损失，但条件是签下不再追责的承诺，外头还在等你表态。"
        ),
        "wenyan": "别把所有后果都一个人硬吃，先保住能继续往下走的底牌。",
        "zhichi": "最后这一签不是只签给今天，而是签给以后所有遇到同样处境的人。",
        "choices": [
            {"id": "c1", "text": "拒绝私下条件，把完整经过摊到台面上"},
            {"id": "c2", "text": "接受止损方案，先把眼前的坑填平"},
            {"id": "c3", "text": "提出公开底线前提，再谈局部让步"},
        ],
        "source": "fallback",
    }


def step_sandbox(state: dict, choice_text: str, is_custom: bool = False) -> dict:
    """推演一回合；第 1/2 轮返回下一回合，第 3 轮直接合并返回终局「入局签」。"""
    rnd = max(1, min(3, int(state.get("round") or 1)))
    clean_choice = _clean(choice_text, 60)
    if not clean_choice:
        clean_choice = "按当下处境走稳妥一步"
    meters = state.get("meters") or []
    if len(meters) < 3:
        meters = _fallback_setup(state.get("topic") or "")["meters"]
    history = state.get("history") if isinstance(state.get("history"), list) else []
    is_final = rnd >= 3
    stage_section = "阶段：verdict" if is_final else "阶段：turn"

    if service.MOCK:
        return _attach_next_state(_fallback_step(state, clean_choice, is_custom), state, clean_choice)

    try:
        system = skill_loader.read_skill_slice("topic-sandbox", ("核心叙事纪律", stage_section))
        payload = {
            "topic": _clean(state.get("topic"), 48),
            "initial_stance": _clean(state.get("initial_stance_label"), 24),
            "role": _clean(state.get("role_name"), 18),
            "role_tagline": _clean(state.get("role_tagline"), 30),
            "current_round": rnd,
            "next_round": None if is_final else rnd + 1,
            "current_meters": meters,
            "previous_steps": [
                {
                    "round": int(h.get("round") or i + 1),
                    "scene": _clean(h.get("scene"), 75),
                    "choice": _clean(h.get("choice"), 45),
                    "consequence": _clean(h.get("consequence"), 55),
                }
                for i, h in enumerate(history[-2:])
                if isinstance(h, dict)
            ],
            "current_scene": _clean(state.get("current_scene"), 95),
            "player_action": clean_choice,
            "is_custom_action": bool(is_custom),
        }
        raw = service.chat_text(
            [
                {"role": "system", "content": system},
                {"role": "user", "content": "当前沙盘状态：\n" + json.dumps(payload, ensure_ascii=False)},
            ],
            temperature=0.55,
            slot=service.STORY_VERIFY_SLOT,
            timeout=22,
        )
        parsed = _parse_json(raw)
        if not parsed:
            return _attach_next_state(_fallback_step(state, clean_choice, is_custom), state, clean_choice)

        consequence = _clean(parsed.get("consequence"), 80)
        updated_meters, deltas = _apply_deltas(meters, parsed.get("deltas") if isinstance(parsed.get("deltas"), dict) else {})
        # 确保至少有一项有变化，避免僵死无感
        if all(v == 0 for v in deltas.values()):
            updated_meters, deltas = _apply_deltas(meters, {"m1": -10, "m2": 8, "m3": -5})

        if is_final:
            v = parsed.get("verdict") if isinstance(parsed.get("verdict"), dict) else {}
            fb_v = _fallback_step(state, clean_choice, is_custom)["verdict"]
            seal = _clean(v.get("seal"), 8) or fb_v["seal"]
            after_shift = _clean(v.get("after_shift"), 52) or fb_v["after_shift"]
            note = _clean(v.get("note"), 95) or fb_v["note"]
            open_q = _clean(v.get("open_question"), 34) or fb_v["open_question"]
            if open_q and not open_q.endswith(("？", "?")):
                open_q += "？"
            fin_bg = _norm_scene_bg(parsed.get("scene_bg"), consequence + " " + note, "court")
            return _attach_next_state({
                "done": True,
                "round": 3,
                "consequence": consequence or _fallback_step(state, clean_choice, is_custom)["consequence"],
                "deltas": deltas,
                "meters": updated_meters,
                "scene_bg": fin_bg,
                "narrator": _norm_narrator(parsed.get("narrator"), fin_bg),
                "verdict": {
                    "seal": seal,
                    "after_shift": after_shift,
                    "note": note,
                    "open_question": open_q,
                },
                "source": "llm",
            }, state, clean_choice)

        fb_n = _fallback_step(state, clean_choice, is_custom)
        scene = _clean(parsed.get("scene"), 115)
        if len(scene) < 18:
            return _attach_next_state(fb_n, state, clean_choice)
        turn_bg = _norm_scene_bg(parsed.get("scene_bg"), consequence + " " + scene, fb_n["scene_bg"])
        return _attach_next_state({
            "done": False,
            "round": rnd + 1,
            "consequence": consequence or fb_n["consequence"],
            "deltas": deltas,
            "meters": updated_meters,
            "scene_bg": turn_bg,
            "narrator": _norm_narrator(parsed.get("narrator"), turn_bg),
            "scene": scene,
            "wenyan": _clean(parsed.get("wenyan"), 36) or fb_n["wenyan"],
            "zhichi": _clean(parsed.get("zhichi"), 36) or fb_n["zhichi"],
            "choices": _norm_choices(parsed.get("choices"), fb_n["choices"]),
            "source": "llm",
        }, state, clean_choice)
    except Exception:
        log.exception("sandbox step llm failed at round=%s", rnd)
        return _attach_next_state(_fallback_step(state, clean_choice, is_custom), state, clean_choice)


def cache_stats() -> dict:
    now = time.time()
    with _CACHE_LOCK:
        alive = [k for k, v in _CACHE.items() if now - float(v.get("ts") or 0) < _CACHE_TTL_SEC]
    return {"cached_count": len(alive), "ttl_sec": _CACHE_TTL_SEC}


def prewarm_topics(items: list, top_n: int = 5):
    if service.MOCK or not items:
        return
    for it in items[:max(1, min(top_n, 8))]:
        if not isinstance(it, dict):
            continue
        title = str(it.get("title") or "").strip()
        if not title:
            continue
        key = _cache_key(title)
        with _CACHE_LOCK:
            hit = _CACHE.get(key)
            if hit and time.time() - float(hit.get("ts") or 0) < _CACHE_TTL_SEC:
                continue
        try:
            res = setup_sandbox(title, summary=str(it.get("summary") or ""), url=str(it.get("url") or ""))
            log.info("sandbox prewarmed (%s): %s", res.get("source"), title[:24])
        except Exception:
            log.warning("sandbox prewarm failed for %s", title[:24], exc_info=True)
        time.sleep(1.5)


def start_prewarm_scheduler(get_hot_items_fn, top_n: int = 5, initial_delay: float = 14.0):
    global _PREWARM_STARTED
    with _PREWARM_LOCK:
        if _PREWARM_STARTED:
            return
        _PREWARM_STARTED = True

    def _loop():
        time.sleep(max(2.0, float(initial_delay)))
        while True:
            try:
                items = get_hot_items_fn() or []
                if items:
                    prewarm_topics(items, top_n=top_n)
            except Exception:
                log.warning("sandbox prewarm loop error", exc_info=True)
            time.sleep(3 * 3600)

    threading.Thread(target=_loop, daemon=True, name="sandbox-prewarm").start()
    log.info("sandbox prewarm scheduler started (top_n=%d, initial_delay=%.0fs)", top_n, initial_delay)
