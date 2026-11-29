# -*- coding: utf-8 -*-
"""信息茧房画像：从知乎公开样本 + 对话行为，生成八维可解释画像。

边界：
- 只做公开/授权数据，不推断政治立场、健康状况、性取向等敏感属性。
- 收藏不等于认同，关注不等于立场；所有维度都带置信度和“未知”。
- 这里只产出派生结论，不保存收藏原文；原文仍在用户自己的知乎账号里。
"""
import re
import time

TOPIC_RULES = [
    ("AI 与科技", ["ai", "人工智能", "大模型", "算法", "编程", "计算机", "科技", "芯片", "机器人"]),
    ("就业与职场", ["就业", "工作", "职场", "招聘", "简历", "面试", "offer", "加班", "薪资", "裁员", "实习"]),
    ("教育", ["教育", "学校", "老师", "学生", "课程", "考试", "升学", "家长", "课堂", "作业"]),
    ("城市与生活", ["城市", "租房", "买房", "通勤", "社区", "物业", "生活", "交通", "旅游", "消费"]),
    ("商业与消费", ["商业", "消费", "品牌", "价格", "电商", "生意", "market", "产品", "营销"]),
    ("社会与公共", ["社会", "公共", "政策", "新闻", "舆论", "争议", "公共事件", "治理"]),
    ("文化与娱乐", ["文化", "电影", "电视剧", "综艺", "音乐", "游戏", "动漫", "小说", "明星"]),
    ("国际与局势", ["国际", "全球", "外交", "战争", "局势", "美国", "欧洲", "中东", "贸易"]),
    ("关系与家庭", ["恋爱", "分手", "朋友", "家人", "父母", "亲密关系", "婚姻", "陪伴", "家庭"]),
    ("身体与心理", ["健康", "心理", "焦虑", "内耗", "失眠", "压力", "情绪", "疾病", "运动", "睡眠"]),
]

CERTAINTY_WORDS = ["肯定", "绝对", "必然", "显然", "就是这样", "不可能", "毫无疑问", "肯定不"]
HEDGE_WORDS = ["可能", "也许", "大概", "不确定", "看情况", "或许", "不一定", "未必", "还得看"]
COUNTER_WORDS = ["反对", "不同意", "争议", "另一面", "反驳", "质疑", "不同观点", "换位", "但是", "不过", "也有人"]
NEGATIVE_WORDS = ["焦虑", "内耗", "失眠", "压力", "难受", "迷茫", "孤独", "崩溃", "害怕", "烦", "累", "讨厌", "失望"]
POSITIVE_WORDS = ["开心", "希望", "喜欢", "期待", "放松", "踏实", "满意", "兴奋", "感谢", "进步"]
IDENTITY_PATTERNS = [
    r"我是[^，。！？\n]{0,12}", r"作为[^，。！？\n]{0,12}", r"像我这样", r"我们这种",
    r"双非", r"大厂", r"考研党", r"打工人", r"理科生", r"文科生",
    r"大二", r"大三", r"大四", r"研一", r"女生", r"男生",
]
ACTION_WORDS = ["做了", "开始", "完成", "坚持", "打卡", "复习了", "投了", "报名", "练了", "写了", "去了", "已经"]
INTENT_WORDS = ["收藏", "以后", "想看", "打算", "准备", "计划", "有机会"]


def _clamp(v, lo=0.0, hi=1.0):
    return max(lo, min(hi, float(v)))


def _has(text, words):
    return any(w.lower() in text for w in words)


def _count(text, words):
    return sum(1 for w in words if w.lower() in text)


def _meaningful(text):
    """过滤“选 A”“A. B C”这类答题串，避免把选项当认知信号。"""
    t = (text or "").strip()
    if len(t) < 6:
        return False
    if re.fullmatch(r"[a-fA-F0-9\.\s、，,;；:：/\\|]+", t):
        return False
    return True


def _topic_set(text):
    return {name for name, words in TOPIC_RULES if _has(text, words)}


def _item_text(it):
    if not isinstance(it, dict):
        return ""
    parts = [str(it.get("title") or ""), str(it.get("summary") or ""),
             str(it.get("headline") or ""), str(it.get("fullname") or ""),
             str(it.get("content_type") or "")]
    for f in it.get("favlists") or []:
        if isinstance(f, dict):
            parts.append(str(f.get("title") or ""))
    author = it.get("author")
    if isinstance(author, dict):
        parts.append(str(author.get("name") or ""))
    return " ".join(parts).lower()


def _items(sections, key):
    sec = (sections or {}).get(key)
    if not isinstance(sec, dict):
        return []
    items = sec.get("items")
    return items if isinstance(items, list) else []


def _source_key(it):
    if not isinstance(it, dict):
        return ""
    author = it.get("author")
    if isinstance(author, dict):
        v = author.get("url_token") or author.get("name")
    else:
        v = ""
    v = v or it.get("url_token") or it.get("fullname") or ""
    return str(v).strip().lower()


def _confidence(n, high, medium):
    if n >= high:
        return "high"
    if n >= medium:
        return "medium"
    return "low"


def _dim(key, label, score, level, tone, confidence, evidence):
    return {
        "key": key, "label": label,
        "score": None if score is None else round(_clamp(score), 2),
        "level": level, "tone": tone,
        "confidence": confidence,
        "evidence": evidence,
    }


def _top_dimensions(*dims):
    return [
        dims[0],  # 信息宽度
        dims[1],  # 来源多样性
        dims[2],  # 立场异质性
        dims[3],  # 认知开放性
        dims[4],  # 情绪回音
        dims[5],  # 身份绑定
        dims[6],  # 更新速度
        dims[7],  # 行动连接
    ]


def build_cocoon_profile(sections=None, conversation=None, onboarding=None):
    """返回可直接给前端 / Agent 使用的画像卡数据。

    sections: `user_profile_snapshot` 的 sections，或完整快照。
    conversation: 最近消息列表 [{role, content}]。
    onboarding: 用户首次进入时自述的兴趣、话题关系、异见反应和帮助意图。
    """
    if isinstance(sections, dict) and isinstance(sections.get("sections"), dict):
        sections = sections["sections"]
    sections = sections or {}

    collections = _items(sections, "collections")
    creations = _items(sections, "contents")
    followees = _items(sections, "followees")
    favlists = _items(sections, "favlists")
    trust_items = collections + creations + followees + favlists

    conversation = conversation or []
    user_texts = []
    for m in conversation:
        if isinstance(m, dict) and m.get("role") == "user":
            t = str(m.get("content") or "").strip()
            if t:
                user_texts.append(t.lower())
    analysis_texts = [t for t in user_texts if _meaningful(t)]
    user_joined = "\n".join(analysis_texts)

    onboarding = onboarding if isinstance(onboarding, dict) else {}
    ob_interests = [x for x in (onboarding.get("interests") or [])
                    if isinstance(x, dict) and x.get("label")]
    ob_stretch = [x for x in (onboarding.get("stretch") or [])
                  if isinstance(x, dict) and x.get("label")]
    ob_topic_names = {name for name, _ in TOPIC_RULES}

    # 主题分布：收藏、创作、关注、收藏夹名字 + 现有画像里的近况/烦恼
    topic_counts = {}
    for it in trust_items:
        for t in _topic_set(_item_text(it)):
            topic_counts[t] = topic_counts.get(t, 0) + 1
    for t in analysis_texts:
        for topic in _topic_set(t):
            topic_counts[topic] = topic_counts.get(topic, 0) + 1
    # 自述兴趣不是“看过”的证据，只作为冷启动权重；权重刻意低于真实阅读行为。
    for x in ob_interests:
        label = str(x.get("label") or "")
        if label in ob_topic_names:
            topic_counts[label] = topic_counts.get(label, 0) + 2
    for x in ob_stretch:
        label = str(x.get("label") or "")
        if label in ob_topic_names:
            topic_counts[label] = topic_counts.get(label, 0) + 1

    topic_total = sum(topic_counts.values())
    top_topics = sorted(topic_counts.items(), key=lambda kv: (-kv[1], kv[0]))[:3]
    top_share = (top_topics[0][1] / topic_total) if topic_total and top_topics else 0.0
    unique_topics = len([1 for v in topic_counts.values() if v > 0])

    if topic_total:
        breadth_score = 0.55 * min(1.0, unique_topics / 6.0) + 0.45 * (1.0 - top_share)
        breadth_level = "较宽" if breadth_score >= 0.62 else ("中等" if breadth_score >= 0.40 else "偏窄")
        breadth_tone = "good" if breadth_score >= 0.62 else ("neutral" if breadth_score >= 0.40 else "attention")
        breadth_conf = _confidence(topic_total, 20, 8)
        breadth_evidence = "识别到 %d 个主题，最高一项占 %.0f%%" % (unique_topics, top_share * 100)
    else:
        breadth_score, breadth_level, breadth_tone, breadth_conf = None, "待验证", "neutral", "low"
        breadth_evidence = "还没有可识别的主题样本"

    # 来源多样性：内容作者 + 关注的人 + 内容形态
    sources, content_types = set(), set()
    for it in collections + creations:
        sk = _source_key(it)
        if sk:
            sources.add(sk)
        if it.get("content_type"):
            content_types.add(str(it["content_type"]))
    for it in followees:
        sk = _source_key(it)
        if sk:
            sources.add(sk)
        content_types.add("person")
    if favlists:
        content_types.add("collection")
    source_count = len(sources)
    if source_count or content_types:
        source_score = 0.6 * min(1.0, source_count / 12.0) + 0.4 * min(1.0, len(content_types) / 4.0)
        source_level = "多元" if source_score >= 0.62 else ("中等" if source_score >= 0.35 else "集中")
        source_tone = "good" if source_score >= 0.62 else ("neutral" if source_score >= 0.35 else "attention")
        source_conf = _confidence(source_count, 10, 5)
        source_evidence = "识别到 %d 个来源、%d 种内容形态" % (source_count, len(content_types))
    elif ob_stretch:
        # 自述“愿意换口味”只给低置信起点，不能当成真实来源多样性。
        source_score, source_level, source_tone, source_conf = 0.35, "愿意换口味", "neutral", "low"
        source_evidence = "你选了「%s」作为想拓宽的领域" % "、".join(
            str(x.get("label") or "") for x in ob_stretch[:1])
    else:
        source_score, source_level, source_tone, source_conf = None, "待验证", "neutral", "low"
        source_evidence = "还没有足够来源样本"

    # 立场异质性：只在样本里寻找“反方/不同观点”信号，不推测具体立场
    counter_hits = 0
    for it in trust_items:
        counter_hits += 1 if _has(_item_text(it), COUNTER_WORDS) else 0
    counter_hits += sum(1 for t in analysis_texts if _has(t, COUNTER_WORDS))
    sample_n = len(trust_items) + len(analysis_texts)
    if sample_n >= 8:
        stance_score = min(1.0, counter_hits / 6.0)
        if counter_hits == 0:
            stance_level, stance_tone = "样本内少见反方", "attention"
        elif stance_score >= 0.5:
            stance_level, stance_tone = "有一定异质", "good"
        else:
            stance_level, stance_tone = "异质信号有限", "neutral"
        stance_conf = _confidence(counter_hits, 4, 2)
        stance_evidence = "样本中出现 %d 处反方/不同观点信号" % counter_hits
    else:
        stance_score, stance_level, stance_tone, stance_conf = None, "待验证", "neutral", "low"
        stance_evidence = "样本不足，暂时不判断立场是否单边"

    # 认知开放性：只从用户自己的话里看，不把 AI 的提问算进去
    certainty_n = _count(user_joined, CERTAINTY_WORDS)
    hedge_n = _count(user_joined, HEDGE_WORDS)
    question_n = user_joined.count("？") + user_joined.count("?")
    question_n += _count(user_joined, ["为什么", "怎么", "是不是", "能不能", "要不要"])
    counter_self_n = _count(user_joined, COUNTER_WORDS)
    signal_n = certainty_n + hedge_n + question_n + counter_self_n
    if len(analysis_texts) >= 3 and signal_n > 0:
        openness_score = 0.5 + 0.10 * hedge_n + 0.06 * min(question_n, 4) + 0.08 * min(counter_self_n, 3) - 0.12 * certainty_n
        openness_level = "较开放" if openness_score >= 0.62 else ("中等" if openness_score >= 0.40 else "偏防御")
        openness_tone = "good" if openness_score >= 0.62 else ("neutral" if openness_score >= 0.40 else "attention")
        openness_conf = _confidence(len(analysis_texts), 12, 6)
        openness_evidence = "确定性表达 %d 次、留有余地 %d 次、提问 %d 次" % (certainty_n, hedge_n, question_n)
    elif onboarding:
        cs = str((onboarding.get("counter_style") or {}).get("key") or "")
        emo = str((onboarding.get("emotion") or {}).get("key") or "")
        seed = {"self": 0.30, "critique": 0.42, "empathy": 0.58, "structural": 0.68}.get(cs, 0.42)
        if emo == "hot":
            seed -= 0.08
        openness_score = round(max(0.0, min(1.0, seed)), 2)
        openness_level = "较开放" if openness_score >= 0.62 else ("中等" if openness_score >= 0.40 else "偏防御")
        openness_tone = "good" if openness_score >= 0.62 else ("neutral" if openness_score >= 0.40 else "attention")
        openness_conf = "low"
        openness_evidence = "你自述：%s；%s。这是起点，不是结论" % (
            (onboarding.get("counter_style") or {}).get("label") or "还没说",
            (onboarding.get("emotion") or {}).get("label") or "还没说")
    else:
        openness_score, openness_level, openness_tone, openness_conf = None, "待验证", "neutral", "low"
        openness_evidence = "对话样本不足，暂时不判断"

    # 情绪回音：只看情绪词是否高度同向，不据此推断心理疾病
    pos_n = _count(user_joined, POSITIVE_WORDS)
    neg_n = _count(user_joined, NEGATIVE_WORDS)
    emo_total = pos_n + neg_n
    if emo_total >= 3:
        emotion_score = max(pos_n, neg_n) / float(emo_total)
        emotion_level = "情绪同向" if emotion_score >= 0.70 else ("中等" if emotion_score >= 0.45 else "情绪较分散")
        emotion_tone = "attention" if emotion_score >= 0.70 else "neutral"
        emotion_conf = _confidence(emo_total, 10, 5)
        emotion_evidence = "情绪词 %d 次，同向占比 %.0f%%" % (emo_total, emotion_score * 100)
    else:
        emotion_score, emotion_level, emotion_tone, emotion_conf = None, "待验证", "neutral", "low"
        emotion_evidence = "对话里的情绪样本还不够"

    # 身份绑定：只认用户明确说出的自我描述，不推断敏感身份
    identity_hits = 0
    for t in analysis_texts:
        for p in IDENTITY_PATTERNS:
            identity_hits += len(re.findall(p, t))
    if analysis_texts:
        identity_score = min(1.0, identity_hits / 4.0)
        identity_level = "身份绑定强" if identity_score >= 0.70 else ("中等" if identity_score >= 0.35 else "较弱")
        identity_tone = "attention" if identity_score >= 0.70 else ("neutral" if identity_score >= 0.35 else "good")
        identity_conf = _confidence(identity_hits, 4, 2)
        identity_evidence = "用户明确自我描述 %d 次" % identity_hits
    else:
        identity_score, identity_level, identity_tone, identity_conf = None, "待验证", "neutral", "low"
        identity_evidence = "还没有足够的对话样本"

    # 更新速度：看收藏时间的新旧分布
    timestamps = []
    for it in collections:
        v = it.get("fav_time") or it.get("created_at")
        try:
            v = int(v or 0)
        except Exception:
            v = 0
        if v > 0:
            timestamps.append(v)
    if len(timestamps) >= 3:
        now = int(time.time())
        recent = sum(1 for t in timestamps if now - t <= 90 * 86400)
        update_score = recent / float(len(timestamps))
        update_level = "更新较快" if update_score >= 0.60 else ("偏慢" if update_score <= 0.25 else "中等")
        update_tone = "good" if update_score >= 0.60 else ("attention" if update_score <= 0.25 else "neutral")
        update_conf = _confidence(len(timestamps), 10, 5)
        update_evidence = "近 90 天收藏占 %.0f%%" % (update_score * 100)
    else:
        update_score, update_level, update_tone, update_conf = None, "待验证", "neutral", "low"
        update_evidence = "收藏时间样本不足 3 条"

    # 行动连接：用户话里的行动词；只有“打算/收藏”则算停在意图层
    action_n = sum(1 for t in analysis_texts if _has(t, ACTION_WORDS))
    intent_n = sum(1 for t in analysis_texts if _has(t, INTENT_WORDS))
    if action_n:
        action_score = min(1.0, min(action_n, 5) * 0.18)
        action_level = "行动较多" if action_score >= 0.55 else ("有少量行动" if action_score >= 0.12 else "停在收藏")
        action_tone = "good" if action_score >= 0.55 else ("neutral" if action_score >= 0.12 else "attention")
        action_conf = _confidence(action_n, 5, 2)
        action_evidence = "行动表达 %d 次、计划表达 %d 次" % (action_n, intent_n)
    elif intent_n:
        action_score, action_level, action_tone, action_conf = 0.15, "停在意图层", "attention", "low"
        action_evidence = "只看到收藏/打算，还没有行动证据"
    else:
        action_score, action_level, action_tone, action_conf = None, "待验证", "neutral", "low"
        action_evidence = "还没有行为证据"

    dims = _top_dimensions(
        _dim("breadth", "信息宽度", breadth_score, breadth_level, breadth_tone, breadth_conf, breadth_evidence),
        _dim("source_diversity", "来源多样性", source_score, source_level, source_tone, source_conf, source_evidence),
        _dim("stance_heterogeneity", "立场异质性", stance_score, stance_level, stance_tone, stance_conf, stance_evidence),
        _dim("openness", "认知开放性", openness_score, openness_level, openness_tone, openness_conf, openness_evidence),
        _dim("emotional_echo", "情绪回音", emotion_score, emotion_level, emotion_tone, emotion_conf, emotion_evidence),
        _dim("identity_binding", "身份绑定", identity_score, identity_level, identity_tone, identity_conf, identity_evidence),
        _dim("update_speed", "更新速度", update_score, update_level, update_tone, update_conf, update_evidence),
        _dim("action_connection", "行动连接", action_score, action_level, action_tone, action_conf, action_evidence),
    )

    # 摘要：只描述样本里的事实，不写“你就是某种人”
    parts = []
    if top_topics:
        top = "、".join("%s %d 条" % (k, v) for k, v in top_topics)
        parts.append("样本里最集中的主题是：%s。" % top)
        if top_share >= 0.45 and breadth_score is not None and breadth_score < 0.40:
            parts.append("第一项占比偏高，信息面可能偏窄。")
    if source_count:
        parts.append("识别到 %d 个内容来源。" % source_count)
    if analysis_texts:
        parts.append("对话里已经能看到你的提问方式和对不同说法的反应。")
    if onboarding:
        names = "、".join(str(x.get("label") or "") for x in ob_interests[:4])
        if names:
            parts.append("你自述最近关注：%s。" % names)
        if ob_stretch:
            parts.append("想换口味时会看：%s。" % "、".join(
                str(x.get("label") or "") for x in ob_stretch[:1]))
    if not parts:
        parts.append("还没有足够样本，先绑定知乎或聊几次，再来看这张卡。")

    if breadth_score is None:
        headline = "样本不足，先建立基线"
    elif breadth_score >= 0.62:
        headline = "信息面较宽，主题分布比较分散"
    elif breadth_score >= 0.40:
        headline = "信息面中等，当前主要围绕%s" % (top_topics[0][0] if top_topics else "少数主题")
    else:
        headline = "信息面偏窄，当前主要围绕%s" % (top_topics[0][0] if top_topics else "少数主题")
    if topic_total and topic_total < 12:
        headline = "初步：" + headline

    unknowns = [d["label"] for d in dims if d["score"] is None]
    probes = []
    if "立场异质性" in unknowns:
        probes.append("找一个你不太认同的观点，看看你第一反应是反驳、好奇，还是直接划走。")
    if "认知开放性" in unknowns:
        probes.append("你更希望我直接给结论，还是先把不同立场摆出来再一起判断？")
    if "情绪回音" in unknowns:
        probes.append("最近看完这些内容，你更踏实了，还是更焦虑了？")
    if "行动连接" in unknowns:
        probes.append("收藏之后，有没有一件你真的去做了？")
    if not probes:
        probes.append("如果这张卡有哪一条不像你，直接说，我按你的纠正重算。")

    sample = {
        "collections": len(collections),
        "creations": len(creations),
        "followees": len(followees),
        "favlists": len(favlists),
        "conversations": len(user_texts),
        "analysis_messages": len(analysis_texts),
        "onboarding_topics": len(ob_interests),
        "onboarding_stretch": len(ob_stretch),
    }
    return {
        "version": 1,
        "updated_at": int(time.time()),
        "headline": headline,
        "summary": " ".join(parts),
        "dimensions": dims,
        "samples": sample,
        "unknowns": unknowns,
        "next_probes": probes[:2],
        "topic_counts": dict(sorted(topic_counts.items(), key=lambda kv: (-kv[1], kv[0])),),
        "onboarding": onboarding,
        "note": "这是基于公开样本、自述起点和对话的假设，不是结论；收藏不等于认同，关注不等于立场。",
    }
