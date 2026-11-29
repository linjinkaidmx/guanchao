# -*- coding: utf-8 -*-
"""信息画像 -> 换一个视角：检索计划、知乎搜索、清洗、排序、卡片。

边界：
- 画像只决定“补哪个缺口”，不决定“只给用户看什么”。
- 搜索只执行计划，不自己改写主题、不自己增加 query。
- 只保存标题/摘要/链接/分数，不保存帖子全文。
"""
import re
import time
import urllib.parse

import zhihu_api

# 主题标签 -> 更适合拿去知乎搜索的词
TOPIC_SEARCH_TERMS = {
    "AI 与科技": ["AI", "人工智能", "科技", "就业"],
    "就业与职场": ["就业", "职场", "招聘", "转行"],
    "教育": ["教育", "学校", "家长", "学生"],
    "城市与生活": ["城市", "生活", "租房", "公共"],
    "商业与消费": ["商业", "消费", "价格", "品牌"],
    "社会与公共": ["社会", "公共", "政策", "争议"],
    "文化与娱乐": ["文化", "电影", "游戏", "娱乐"],
    "国际与局势": ["国际", "局势", "贸易", "外交"],
    "关系与家庭": ["关系", "家庭", "沟通", "婚姻"],
    "身体与心理": ["健康", "心理", "焦虑", "睡眠"],
}

# 固定缺口词库：一次只选一个，每个缺口固定 3 条 query 槽位
GAP_RULES = {
    "structure": {
        "label": "岗位分层",
        "lens": "岗位分层",
        "reason": "你可能把一个整体判断套在所有岗位上，先看看不同岗位受影响的差异",
        "terms": ["岗位", "分层", "结构", "招聘", "任务", "替代"],
        "suffixes": ["岗位 结构", "任务 替代", "招聘 数据"],
    },
    "alternative_path": {
        "label": "替代路径",
        "lens": "替代路径",
        "reason": "你可能只看到一条路径，先看看不走这条路径的人后来怎样",
        "terms": ["转行", "另一条路", "非科班", "就业", "选择"],
        "suffixes": ["转行 复盘", "另一条路 经验", "非科班 就业"],
    },
    "cost_counter": {
        "label": "代价与反例",
        "lens": "代价与反例",
        "reason": "你当前的解释里可能缺少代价和失败样本，先看看另一面是否成立",
        "terms": ["代价", "失败", "后悔", "不适合", "反面"],
        "suffixes": ["代价 复盘", "失败 经历", "不适合 什么人"],
    },
    "first_hand": {
        "label": "一手经历",
        "lens": "一手经历",
        "reason": "你可能看到更多观点和结论，先补一些亲历者自己做过的复盘",
        "terms": ["亲历", "复盘", "真实经历", "后来", "做过"],
        "suffixes": ["亲历 复盘", "三年 后来", "真实 经历"],
    },
    "time_dimension": {
        "label": "时间维度",
        "lens": "现在与长期",
        "reason": "你可能把现在当成永久，先分开看入口变化和长期需求",
        "terms": ["最新", "变化", "2025", "2026", "长期", "趋势"],
        "suffixes": ["2025 2026 变化", "招聘 数据", "长期 趋势"],
    },
    "stakeholder": {
        "label": "不同利益方",
        "lens": "不同利益方",
        "reason": "你可能只听到一种人的声音，先看看企业、员工、学生分别怎么说",
        "terms": ["企业", "员工", "学生", "招聘方", "行业"],
        "suffixes": ["企业 招聘", "员工 真实", "学生 就业"],
    },
    "boundary": {
        "label": "边界条件",
        "lens": "边界条件",
        "reason": "你的结论可能缺少前提条件，先看看它在什么情况下不成立",
        "terms": ["前提", "条件", "例外", "什么情况", "不适合"],
        "suffixes": ["前提 条件", "例外 案例", "什么情况 不适合"],
    },
}

# 用于判断“这条是不是在补另一个维度”，不是用来判断立场对错
CONTRAST_TERMS = [
    "但", "却", "不是", "并不", "另一", "反过来", "代价", "失败",
    "后悔", "转行", "非科班", "后来", "长期", "分层", "结构", "例外",
]
EVIDENCE_TERMS = [
    "我", "亲历", "复盘", "真实", "数据", "调查", "统计", "招聘",
    "案例", "三年", "工作", "项目", "做过", "经历",
]
AD_TERMS = [
    "加微信", "扫码", "领取资料", "咨询课程", "训练营", "付费", "报名",
    "公众号", "私信", "资料包", "一对一",
]
BAD_URL_PARTS = ("zhihu.com/topic", "zhihu.com/tag", "zhihu.com/search", "zhihu.com/people")


def _clamp(v, lo=0.0, hi=1.0):
    return max(lo, min(hi, float(v)))


def _hits(text, terms):
    t = (text or "").lower()
    return sum(1 for w in terms if w.lower() in t)


def _topic_labels(profile, limit=2):
    counts = (profile or {}).get("topic_counts") or {}
    if not isinstance(counts, dict):
        return []
    return [k for k, _ in sorted(counts.items(), key=lambda kv: (-int(kv[1] or 0), kv[0]))[:limit]]


def _topic_terms(profile):
    labels = _topic_labels(profile, 2)
    # 职业/AI 主题优先，避免“大学生 专业 学习”这类泛词把 query 稀释掉
    ordered = [x for x in labels if x in ("AI 与科技", "就业与职场", "商业与消费")]
    ordered += [x for x in labels if x not in ordered]
    terms = []
    for label in ordered:
        for w in TOPIC_SEARCH_TERMS.get(label, [label]):
            if w not in terms:
                terms.append(w)
    return labels, terms[:3]


def choose_gap(profile):
    """按画像挑一个最值得补的缺口。

    规则刻意保守：一次只补一个。没有明显信号时，优先替代路径。
    """
    dims = {}
    for d in (profile or {}).get("dimensions") or []:
        if isinstance(d, dict) and d.get("key"):
            dims[d["key"]] = d
    labels, _ = _topic_terms(profile)

    breadth = dims.get("breadth") or {}
    breadth_score = breadth.get("score")
    career_topic = any(x in ("AI 与科技", "就业与职场", "商业与消费") for x in labels)

    # 职业/AI 主题先拆“岗位分层”，比泛泛讲“还有没有出路”更有信息量
    if career_topic and breadth_score is not None and breadth_score < 0.55:
        return "structure"

    if breadth_score is not None and breadth_score < 0.40:
        return "alternative_path"

    stance = dims.get("stance_heterogeneity") or {}
    if stance.get("score") is None or (stance.get("score") is not None and stance["score"] < 0.40):
        return "cost_counter"

    source = dims.get("source_diversity") or {}
    if source.get("score") is None or (source.get("score") is not None and source["score"] < 0.35):
        return "stakeholder"

    openness = dims.get("openness") or {}
    if openness.get("score") is not None and openness["score"] < 0.40:
        return "boundary"

    update = dims.get("update_speed") or {}
    if update.get("level") == "偏慢" or update.get("score") is None:
        return "time_dimension"

    action = dims.get("action_connection") or {}
    if action.get("score") is None or (action.get("score") is not None and action["score"] < 0.30):
        return "first_hand"

    return "alternative_path"


def _shorten_query(q):
    """搜索失败时只做一次缩短，不改变搜索意图。"""
    parts = [p for p in re.split(r"\s+", (q or "").strip()) if p]
    if len(parts) <= 2:
        return ""
    return " ".join(parts[:2])


def build_query_plan(profile, gap_id=""):
    gap_id = gap_id if gap_id in GAP_RULES else choose_gap(profile)
    rule = GAP_RULES[gap_id]
    labels, terms = _topic_terms(profile)
    if not terms:
        return {"ok": False, "error": "画像里还没有可搜索的主题，先聊几次再来", "gap": gap_id}
    topic = " ".join(terms[:3])
    queries = []
    sorts = ["votes", "relevance", "newest"]
    purposes = ["核心视角", "对照视角", "一手视角"]
    for i, suffix in enumerate(rule["suffixes"]):
        q = ("%s %s" % (topic, suffix)).strip()
        q = q[:80]
        queries.append({
            "q": q,
            "purpose": purposes[i] if i < len(purposes) else "补充视角",
            "sort": sorts[i] if i < len(sorts) else "relevance",
            "limit": 5,
            "lens": rule["lens"],
        })
    # 同一主题下不同 suffix 偶尔会撞词，去重但不允许少于 1 条
    uniq = []
    for q in queries:
        key = q["q"].lower()
        if all(x["q"].lower() != key for x in uniq):
            uniq.append(q)
    return {
        "ok": True,
        "gap": gap_id,
        "gap_label": rule["label"],
        "lens": rule["lens"],
        "reason": rule["reason"],
        "topics": labels,
        "topic_terms": terms,
        "queries": uniq,
    }


def _canonical_url(url):
    u = (url or "").strip()
    if not u.startswith("http"):
        return ""
    try:
        p = urllib.parse.urlsplit(u)
        return urllib.parse.urlunsplit((p.scheme, p.netloc, p.path, "", ""))
    except Exception:
        return u


def _source_type(url):
    u = (url or "").lower()
    if "/answer/" in u:
        return "answer"
    if "zhuanlan.zhihu.com" in u:
        return "article"
    if "/zvideo/" in u:
        return "video"
    if "/pin/" in u:
        return "pin"
    if "/question/" in u:
        return "question"
    return "other"


def _is_ad(text):
    return _hits(text, AD_TERMS) > 0


def _normalize_candidate(row, query, purpose, sort):
    if not isinstance(row, dict):
        return None
    title = re.sub(r"\s+", " ", str(row.get("title") or "")).strip()
    title = re.sub(r"\s*[-—|]\s*知乎\s*$", "", title).strip()
    url = _canonical_url(row.get("url") or "")
    snippet = re.sub(r"\s+", " ", str(row.get("snippet") or row.get("content") or "")).strip()
    if not title or not url:
        return None
    if any(b in url for b in BAD_URL_PARTS):
        return None
    joined = title + " " + snippet
    if _is_ad(joined):
        return None
    return {
        "title": title[:120],
        "url": url,
        "author": str(row.get("author") or "").strip()[:60],
        "snippet": snippet[:500],
        "vote_count": int(row.get("vote_count") or 0),
        "comment_count": int(row.get("comment_count") or 0),
        "content_type": _source_type(url),
        "matched_query": query,
        "purpose": purpose,
        "sort": sort,
    }


def _score_candidate(c, rule):
    joined = c["title"] + " " + c["snippet"]
    gap_fit = min(1.0, _hits(joined, rule["terms"]) / 3.0)
    contrast = min(1.0, _hits(joined, CONTRAST_TERMS) / 4.0)
    evidence = min(1.0, _hits(joined, EVIDENCE_TERMS) / 4.0)
    # 互动量只作为弱信号，避免高赞同温层压过一手经历
    popularity = min(1.0, (min(c["vote_count"], 200) / 200.0) * 0.1)
    freshness = 1.0 if c.get("sort") == "newest" else 0.55
    c["scores"] = {
        "gap_fit": round(gap_fit, 2),
        "contrast": round(contrast, 2),
        "evidence": round(evidence, 2),
        "freshness": round(freshness, 2),
        "popularity": round(popularity, 2),
    }
    c["score"] = round(
        0.35 * gap_fit + 0.25 * contrast + 0.20 * evidence
        + 0.10 * freshness + 0.10 * popularity, 3)
    return c


def _search_one(query, limit=5):
    sort = query.get("sort") or "relevance"
    q = query.get("q") or ""
    try:
        rows = zhihu_api.search(q, limit=limit, sort_by=sort) or []
    except Exception:
        rows = []
    if not rows:
        short = _shorten_query(q)
        if short:
            try:
                rows = zhihu_api.search(short, limit=limit, sort_by=sort) or []
            except Exception:
                rows = []
            if rows:
                q = short
    return q, rows


def run_search_plan(plan, limit=2):
    """执行搜索计划；搜索失败不阻塞其他 query。"""
    if not plan.get("ok"):
        return {"ok": False, "error": plan.get("error") or "搜索计划不完整", "plan": plan, "cards": []}
    seen = set()
    candidates = []
    failures = []
    for q in plan.get("queries") or []:
        used_q, rows = _search_one(q, limit=5)
        if not rows:
            failures.append(q.get("q") or "")
            time.sleep(0.15)
            continue
        for row in rows:
            c = _normalize_candidate(row, used_q, q.get("purpose") or "", q.get("sort") or "")
            if not c:
                continue
            key = c["url"].lower()
            if key in seen:
                continue
            seen.add(key)
            c = _score_candidate(c, GAP_RULES[plan["gap"]])
            candidates.append(c)
        time.sleep(0.15)  # 知乎真实接口有频率限制，三条 query 之间留一点间隔

    candidates.sort(key=lambda x: x.get("score") or 0, reverse=True)
    # 多样性选择：同作者/同标题只留一条；优先保留高分的，同时尽量有不同 purpose
    selected = []
    authors = set()
    titles = set()
    purposes = set()
    for c in candidates:
        a = (c.get("author") or "").lower()
        tkey = re.sub(r"\s+", "", c.get("title") or "").lower()[:24]
        if a and a in authors:
            continue
        if tkey and tkey in titles:
            continue
        # 前两条尽量来自不同 purpose；如果候选不足就不强求
        if len(selected) < limit and c.get("purpose") in purposes and len(candidates) >= limit * 2:
            continue
        selected.append(c)
        if a:
            authors.add(a)
        if tkey:
            titles.add(tkey)
        purposes.add(c.get("purpose"))
        if len(selected) >= limit:
            break

    cards = []
    for c in selected:
        cards.append({
            "title": c["title"],
            "url": c["url"],
            "author": c["author"],
            "snippet": c["snippet"],
            "vote_count": c["vote_count"],
            "comment_count": c["comment_count"],
            "matched_query": c["matched_query"],
            "purpose": c["purpose"],
            "score": c["score"],
            "why": "画像提示：%s；所以这次先补「%s」。" % (plan["reason"], plan["lens"]),
            "lens": plan["lens"],
            "contrast": "它补的是「%s」，不是再重复你最近收藏里的同一种说法。" % plan["lens"],
        })
    if not cards:
        return {"ok": False,
                "error": "知乎搜索暂时没有返回可用帖子，可能是额度或频率限制；稍后再试。",
                "plan": plan, "cards": [], "failures": failures}
    return {"ok": True, "plan": plan, "cards": cards, "failures": failures,
            "candidate_count": len(candidates)}


def build_explore(profile, gap_id="", limit=2):
    plan = build_query_plan(profile, gap_id)
    result = run_search_plan(plan, limit=limit)
    result["gap"] = {
        "id": plan.get("gap"),
        "label": plan.get("gap_label"),
        "lens": plan.get("lens"),
        "reason": plan.get("reason"),
        "topics": plan.get("topics") or [],
        "queries": [{"q": q.get("q"), "purpose": q.get("purpose"), "sort": q.get("sort")}
                    for q in plan.get("queries") or []],
    }
    return result
