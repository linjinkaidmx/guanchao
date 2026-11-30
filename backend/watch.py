# -*- coding: utf-8 -*-
"""评论选题榜：把时事评论号的选题目录，当成可思辨热点的筛选器。

一期边界：
- 只取列表页的标题、日期、链接，不取正文，不转载；
- 事件成簇靠议题关键词表，不调模型，结果可解释；
- 只输出榜单，不落库、不接接口（二期再接）。
"""
import json
import logging
import os
import re
import sys
import time
import urllib.parse
import urllib.request
from datetime import date, datetime

log = logging.getLogger("watch")

UA = {"User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                     "(KHTML, like Gecko) Chrome/120.0 Safari/537.36")}

# 源：一期只放两个可稳定抓的；公众号抓不到，二期走手动贴链接
SOURCES = (
    {"id": "wyzx", "name": "新青年思辨", "lean": "左翼 / 劳资视角",
     "kind": "wyzx",
     "url": ("http://www.wyzxwk.com/e/action/ListInfo.php?author=%s"
             "&mid=9&orderby=newstime&ph=%d&tempid=28")},
    {"id": "guancha", "name": "观察者网", "lean": "民族主义 / 体制视角",
     "kind": "guancha", "url": "https://www.guancha.cn/"},
)

# 议题表：标题命中的第一个议题就是主议题，其余记账
TOPICS = (
    ("劳动与工时", ("工资", "工时", "单休", "加班", "996", "裁员", "离职", "打工人",
                   "工贼", "实习", "劳动", "就业", "35岁", "干活", "白嫖")),
    ("消费与省钱", ("消费", "降级", "便宜", "性价比", "价格战", "省钱", "镰刀", "收割")),
    ("教育与学历", ("教育", "学历", "高考", "学生", "学校", "考研", "家长", "分数", "评价体系")),
    ("分配与公平", ("分配", "公平", "正义", "贫富", "收入", "养老金", "社保", "税", "补贴")),
    ("权力与规则", ("权力", "权利", "规则", "监管", "审批", "法律", "责任", "执法", "合法")),
    ("平台与算法", ("平台", "算法", "流量", "审核", "推荐", "大数据", "网贷", "放贷")),
    ("性别与婚育", ("性别", "男女", "结婚", "生育", "彩礼", "女权", "男性", "女性", "婚姻")),
    ("住房与城市", ("租", "房价", "楼市", "城市", "落户", "通勤", "打工人住", "合租")),
    ("科技与AI", ("AI", "人工智能", "芯片", "大模型", "技术", "机器人", "自动化", "数字")),
    ("舆论与表达", ("舆论", "热搜", "热点", "评论区", "发声", "正能量", "扣帽子", "沉默", "表达")),
    ("国际与地缘", ("美国", "欧洲", "俄", "日本", "韩国", "印度", "中东", "外交", "制裁", "战争")),
    ("养老与代际", ("养老", "退休", "父母", "老人", "子女", "代际", "啃老", "关系")),
)

TENSION = ("难道", "凭什么", "谁在", "为什么", "该不该", "真的", "只是", "到底", "藏着",
           "才是", "背后", "陷阱", "真相", "清醒", "傲慢", "幻觉", "假象")
COST = ("钱", "时间", "代价", "亏", "白嫖", "免费", "成本", "风险", "命", "命", "税",
        "债务", "损失", "绑定", "失去")
ACTOR = ("工人", "学生", "租客", "父母", "员工", "农民", "打工人", "实习生", "家长",
         "普通人", "老人", "子女", "同事", "消费者")

_RE_WYZX = re.compile(
    r'<span class="box_r">(\d{4}-\d{2}-\d{2})</span>[^<]*<a[^>]*href="(https?://[^"]+)"[^>]*>([^<]+)</a>')
_RE_GC = re.compile(
    r'<h4 class="module-title">\s*<a href="([^"]+)"[^>]*data-sensor="标题"[^>]*>([^<]+)</a>')
_RE_DATE = re.compile(r'(\d{4})_(\d{2})_(\d{2})')
_RE_LISTBLOCK = re.compile(r'<ul class="tblist2">(.*?)</ul>', re.S)


def _main_list(html):
    """只取该作者列表块，避开右侧「最新文章」侧栏。"""
    m = _RE_LISTBLOCK.search(html or "")
    return m.group(1) if m else (html or "")


def _get(url, timeout=25):
    req = urllib.request.Request(url, headers=UA)
    raw = urllib.request.urlopen(req, timeout=timeout).read()
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("gbk", "ignore")


def _clean_title(t):
    t = re.sub(r"&nbsp;|&#13;|&quot;", " ", str(t or ""))
    t = re.sub(r"\s+", " ", t).strip()
    return t[:120]


def fetch_wyzx(src, pages=2):
    items = []
    for ph in range(1, pages + 1):
        url = src["url"] % (urllib.parse.quote("新青年思辨"), ph)
        try:
            html = _get(url)
        except Exception:
            log.exception("wyzx page %s failed", ph)
            continue
        for m in _RE_WYZX.finditer(_main_list(html)):
            items.append({"source": src["name"], "source_id": src["id"],
                          "title": _clean_title(m.group(3)), "url": m.group(2),
                          "date": m.group(1)})
        time.sleep(1)
    return items


def fetch_guancha(src):
    items = []
    try:
        html = _get(src["url"])
    except Exception:
        log.exception("guancha failed")
        return items
    for m in _RE_GC.finditer(html):
        href, title = m.group(1), _clean_title(m.group(2))
        if href.startswith("/"):
            href = "https://www.guancha.cn" + href
        d = _RE_DATE.search(href)
        if not d or len(title) < 8:
            continue
        items.append({"source": src["name"], "source_id": src["id"], "title": title,
                      "url": href, "date": "%s-%s-%s" % d.groups()})
    return items


FETCHERS = {"wyzx": fetch_wyzx, "guancha": fetch_guancha}


def collect(days=30):
    out = []
    for src in SOURCES:
        got = FETCHERS[src["kind"]](src) if src["kind"] in FETCHERS else []
        out.extend(got)
        log.info("fetch %s -> %s", src["name"], len(got))
    seen, uniq = set(), []
    for it in out:
        key = it["url"].split("#")[0]
        if key in seen:
            continue
        seen.add(key)
        try:
            d = datetime.strptime(it["date"], "%Y-%m-%d").date()
        except Exception:
            continue
        it["days"] = (date.today() - d).days
        if it["days"] <= days:
            uniq.append(it)
    return uniq


def topic_of(title):
    hits = [name for name, kws in TOPICS if any(k in title for k in kws)]
    return (hits[0] if hits else "其他"), hits


def think_score(title):
    t = sum(1 for w in TENSION if w in title)
    c = sum(1 for w in COST if w in title)
    a = sum(1 for w in ACTOR if w in title)
    return min(1.0, (t + c + a) / 4.0)


def fresh_score(days):
    if days <= 1:
        return 1.0
    if days <= 3:
        return 0.85
    if days <= 7:
        return 0.65
    if days <= 14:
        return 0.45
    return 0.25


def score(event):
    cover = min(1.0, event["n_sources"] / 2.0)
    cluster = min(1.0, event["n_items"] / 3.0)
    return (0.35 * cluster + 0.20 * cover + 0.25 * event["think"]
            + 0.20 * event["fresh"])


def build(days=30):
    items = collect(days)
    clusters = {}
    for it in items:
        topic, tags = topic_of(it["title"])
        it["topic"], it["tags"] = topic, tags
        clusters.setdefault(topic, []).append(it)

    events = []
    for topic, group in clusters.items():
        if topic == "其他":
            continue
        top = max(group, key=lambda x: think_score(x["title"]))
        ev = {"topic": topic, "items": group, "n_items": len(group),
              "n_sources": len({x["source"] for x in group}),
              "think": max(think_score(x["title"]) for x in group),
              "fresh": max(fresh_score(x["days"]) for x in group),
              "lead": top["title"], "url": top["url"], "source": top["source"],
              "date": top["date"]}
        ev["score"] = score(ev)
        events.append(ev)
    events.sort(key=lambda e: e["score"], reverse=True)
    return items, events


def report(days=30, top=12, show_dropped=True):
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    items, events = build(days)
    print("抓取 %d 条（近 %d 天）｜成簇 %d 个议题" % (len(items), days, len(events)))
    src_count = {}
    for it in items:
        src_count[it["source"]] = src_count.get(it["source"], 0) + 1
    print("来源分布：%s" % "，".join("%s %d 条" % (k, v) for k, v in src_count.items()))
    print("\n=== 评论选题榜 ===")
    for i, ev in enumerate(events[:top], 1):
        print("\n%d. %5.1f  [%s]  %d 篇 / %d 源 / 思辨 %.2f / 新鲜 %.2f"
              % (i, ev["score"] * 100, ev["topic"], ev["n_items"], ev["n_sources"],
                 ev["think"], ev["fresh"]))
        for x in sorted(ev["items"], key=lambda y: y["days"])[:4]:
            print("     %s · %s · %s" % (x["date"], x["source"], x["title"]))
        if len(ev["items"]) > 4:
            print("     ……另 %d 篇" % (len(ev["items"]) - 4))
    if show_dropped:
        dropped = [it for it in items if it["topic"] == "其他"]
        print("\n=== 没成簇、判为工具/知识型 %d 条 ===" % len(dropped))
        for it in dropped[:10]:
            print("     %s · %s" % (it["source"], it["title"]))
    return events


def _grams(t):
    t = re.sub(r"[^\u4e00-\u9fa5A-Za-z0-9]", "", str(t or ""))
    return {t[i:i + 2] for i in range(len(t) - 1)}


def _sim(a, b):
    A, B = _grams(a), _grams(b)
    if not A or not B:
        return 0.0
    if min(len(A), len(B)) < 4:
        return 0.0
    if abs(len(A) - len(B)) > max(len(A), len(B)) * 0.75:
        return 0.0
    return len(A & B) / min(len(A), len(B))


_ASK = ("难道不是", "凭什么", "谁在", "什么时候", "该不该", "真的值得", "真的能",
        "吗？", "？", "到底", "谁该", "为什么")


def shape_score(title):
    """语气结构分：设问、反问、把常见说法掀翻，都是可争的信号。"""
    s = sum(1 for w in _ASK if w in title)
    return min(1.0, s / 2.0)


def build_v2(days=30, thr=0.45):
    """只用评论号，按标题相似度聚成事件，不用主题词表。"""
    items = [it for it in collect(days) if it["source_id"] == "wyzx"]
    clusters = []
    for it in sorted(items, key=lambda x: x["days"]):
        it["think"] = max(think_score(it["title"]), shape_score(it["title"]))
        placed = False
        for c in clusters:
            if any(_sim(it["title"], x["title"]) >= thr for x in c["items"]):
                c["items"].append(it)
                placed = True
                break
        if not placed:
            clusters.append({"items": [it]})

    events = []
    for c in clusters:
        group = c["items"]
        top = max(group, key=lambda x: x["think"])
        ev = {"items": group, "n_items": len(group),
              "think": max(x["think"] for x in group),
              "fresh": max(fresh_score(x["days"]) for x in group),
              "lead": top["title"], "url": top["url"], "source": top["source"],
              "date": top["date"],
              "topic": topic_of(top["title"])[0]}
        ev["score"] = (0.45 * ev["think"] + 0.30 * ev["fresh"]
                       + 0.25 * min(1.0, ev["n_items"] / 2.0))
        events.append(ev)
    events.sort(key=lambda e: e["score"], reverse=True)
    return len(items), events


def report_v2(days=30, top=15):
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    n, events = build_v2(days)
    print("只取评论号｜%d 条｜聚成 %d 个事件" % (n, len(events)))
    multi = [e for e in events if e["n_items"] > 1]
    print("同一事件被写两次以上的：%d 个" % len(multi))
    print("\n=== 评论选题榜 v2 ===")
    for i, ev in enumerate(events[:top], 1):
        print("\n%d. %5.1f  [%s]  %d 篇 · 思辨 %.2f · 新鲜 %.2f"
              % (i, ev["score"] * 100, ev["topic"], ev["n_items"],
                 ev["think"], ev["fresh"]))
        print("     主：%s · %s" % (ev["date"], ev["lead"]))
        for x in ev["items"][1:4]:
            print("     并：%s · %s" % (x["date"], x["title"]))
    tail = events[top:]
    if tail:
        print("\n=== 榜单外（%d 个）===" % len(tail))
        for ev in tail[:8]:
            print("     %.0f · %s" % (ev["score"] * 100, ev["lead"]))
    return events


JUDGE_SYS = (
    "你在给一个做公共议题思辨的产品挑选题。下面给你若干条时事评论的标题，逐条判断："
    "这条能不能撑起一场四到六轮的思辨。\n"
    "合格的标准是：它指向一件具体的、有对立面的事——有人因此得利、有人因此付账，"
    "或者一种常见说法和真实机制对不上。\n"
    "不合格的是：喊口号、抒发态度、讲党史军史、书评影评连载、纯知识介绍、标题里没有具体事。\n"
    "只输出 JSON 数组，每条一个对象，顺序与输入一致：\n"
    '[{"i":0,"ok":1,"event":"这件事是什么，12字以内","clash":"能争的那一点，一句话，20字以内","score":0.8}]\n'
    "ok=0 时 event 和 clash 留空，score 给 0。"
)


def _judge_batch(titles, tries=2):
    import json
    import service
    payload = "\n".join("%d. %s" % (i, t) for i, t in enumerate(titles))
    for _ in range(tries):
        try:
            raw = service.chat_text(
                [{"role": "system", "content": JUDGE_SYS},
                 {"role": "user", "content": payload}],
                temperature=0.2,
                slot=getattr(service, "COMPANION_AUX_SLOT", None),
                timeout=45,
            )
            s, e = raw.find("["), raw.rfind("]")
            data = json.loads(raw[s:e + 1]) if 0 <= s < e else None
            if isinstance(data, list) and data:
                by_i = {}
                for row in data:
                    if isinstance(row, dict):
                        try:
                            by_i[int(row.get("i"))] = row
                        except Exception:
                            continue
                out = []
                for k in range(len(titles)):
                    row = by_i.get(k) or {}
                    out.append({"ok": int(row.get("ok") or 0),
                                "event": str(row.get("event") or "")[:24],
                                "clash": str(row.get("clash") or "")[:40],
                                "score": float(row.get("score") or 0)})
                if any(o["ok"] or o["score"] for o in out):
                    return out
        except Exception:
            log.exception("judge batch failed")
        time.sleep(2)
    return [{"ok": 0, "event": "", "clash": "", "score": 0.0} for _ in titles]


def judge(items, size=5):
    out = []
    for i in range(0, len(items), size):
        batch = items[i:i + size]
        res = _judge_batch([x["title"] for x in batch])
        for it, r in zip(batch, res):
            it.update(r)
        out.extend(batch)
        time.sleep(1)
    return out


def _dedupe_events(items):
    """同一件事被几个号写了，只留分最高的那一条。"""
    import difflib
    kept, names = [], []
    for it in items:
        ev = str(it.get("event") or "")
        if ev and any(difflib.SequenceMatcher(None, ev, k).ratio() > 0.75 for k in names):
            continue
        names.append(ev)
        kept.append(it)
    return kept


def _social_heat(items):
    """把议题对到当前知乎榜上的同一件事，取它真实的热度。对不上就留空。"""
    import json
    import service
    try:
        import hot_board
        rows = hot_board.fetch_total(50)
    except Exception:
        log.exception("social heat fetch failed")
        return {}
    if not rows or not items:
        return {}
    cand = "\n".join("%d. %s（%s）" % (k, (r.get("title") or "")[:38], r.get("heat_text") or "")
                     for k, r in enumerate(rows))
    qs = "\n".join("%d. %s｜%s" % (k, it.get("event") or "", it.get("clash") or "")
                   for k, it in enumerate(items))
    sys_prompt = (
        "左边是评论号正在写的议题，右边是当前知乎热榜。\n"
        "给每个议题找热榜上「讲的是同一件事」的那一条：同一个事件、同一起争议、同一个人，"
        "不是同一个词。找不到就给 -1，不要硬配。\n"
        '只输出 JSON 数组：[{"i":议题序号,"j":榜条序号}]，不要别的话。'
    )
    user = "议题：\n%s\n\n热榜：\n%s" % (qs, cand)
    for _ in range(2):
        try:
            raw = service.chat_text(
                [{"role": "system", "content": sys_prompt}, {"role": "user", "content": user}],
                temperature=0, slot=getattr(service, "COMPANION_AUX_SLOT", None), timeout=60,
            )
            raw = re.sub(r"<\|[^|]*\|>", "", raw)
            a, b_ = raw.find("["), raw.rfind("]")
            if not (0 <= a < b_):
                continue
            data = json.loads(raw[a:b_ + 1])
            out = {}
            for row in data:
                if not isinstance(row, dict):
                    continue
                try:
                    i, j = int(row.get("i")), int(row.get("j"))
                except Exception:
                    continue
                if 0 <= i < len(items) and 0 <= j < len(rows):
                    out[items[i].get("event")] = (float(rows[j].get("heat_value") or 0),
                                                  str(rows[j].get("heat_text") or ""))
            return out
        except Exception:
            log.exception("social heat judge failed")
        time.sleep(2)
    return {}


def rank(days=30, thr=0.45):
    items = [it for it in collect(days) if it["source_id"] == "wyzx"]
    items = judge(items)
    good = [it for it in items if it["ok"] and it["score"] >= thr]
    good.sort(key=lambda x: (x["score"], -x["days"]), reverse=True)
    good = _dedupe_events(good)
    bad = [it for it in items if not it["ok"] or it["score"] < thr]
    return good, bad


def report_v3(days=30, top=12):
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    good, bad = rank(days)
    print("候选中合格 %d 条" % len(good))
    print("\n=== 评论选题榜 v3（模型判过） ===")
    for i, it in enumerate(good[:top], 1):
        print("\n%d. %.2f  %s · %s" % (i, it["score"], it["date"], it["source"]))
        print("     事件：%s" % it["event"])
        print("     能争：%s" % it["clash"])
        print("     原题：%s" % it["title"])
    bad = bad or []
    print("\n=== 判为不值得展开 %d 条（抽 8） ===" % len(bad))
    for it in bad[:8]:
        print("     %s" % it["title"])
    return good, bad


CACHE_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_watch_cache.json")


def refresh(days=14, keep=12):
    """跑一轮，把合格题落成缓存；热榜接口只读缓存，不在请求里抓网。"""
    good, bad = rank(days)
    picked = good[:keep]
    heat = _social_heat(picked)
    items = []
    for it in picked:
        hv, ht = heat.get(it.get("event"), (0.0, ""))
        days = float(it.get("days") or 0)
        fresh = 1.0 if days <= 0 else 0.9 if days <= 1 else 0.8 if days <= 2 \
            else 0.7 if days <= 3 else 0.55 if days <= 5 else 0.4
        hot = round(100 * (0.5 * min(1.0, hv / 5000000.0) + 0.3 * float(it["score"]) + 0.2 * fresh))
        items.append({"event": it["event"], "clash": it["clash"],
                      "score": round(float(it["score"]), 2),
                      "title": it["title"], "url": it["url"],
                      "source": it["source"], "date": it["date"],
                      "heat_value": hv, "heat_text": ht, "hot_score": hot})
    payload = {"at": time.time(), "days": days,
               "candidates": len(good) + len(bad),
               "items": items}
    tmp = CACHE_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=1)
    os.replace(tmp, CACHE_PATH)
    try:
        import hot_match
        warmed = hot_match.warm(payload["items"])
        payload["match"] = warmed
        log.info("hot match warmed: %s", warmed)
    except Exception:
        log.exception("hot match warm failed")
    return payload


def feed(limit=6, max_age_hours=8):
    """给热榜接口用的只读视图：缓存过期也不清空，只标记。"""
    try:
        with open(CACHE_PATH, encoding="utf-8") as f:
            data = json.load(f)
    except Exception:
        return []
    items = data.get("items") or []
    age = (time.time() - float(data.get("at") or 0)) / 3600.0
    for it in items[:limit]:
        it["age_hours"] = round(age, 1)
        it["valid"] = age <= max_age_hours
    return items[:limit]


def start_scheduler(interval_hours=6, first_delay_minutes=30):
    """后台轮询：起服务后过一阵跑第一轮，之后每 interval_hours 跑一次。

    抓取和判题都在这个线程里，主服务和热榜接口只读缓存，不受影响。
    """
    import threading

    global _sched
    if globals().get("_sched"):
        return False

    def loop():
        time.sleep(first_delay_minutes * 60)
        while True:
            try:
                refresh()
                log.info("watch refresh ok")
            except Exception:
                log.exception("watch refresh failed")
            time.sleep(interval_hours * 3600)

    _sched = threading.Thread(target=loop, daemon=True, name="watch-refresh")
    _sched.start()
    return True


if __name__ == "__main__":
    arg = sys.argv[1] if len(sys.argv) > 1 else ""
    if arg == "v2":
        report_v2()
    elif arg == "v3":
        report_v3()
    elif arg == "refresh":
        try:
            sys.stdout.reconfigure(encoding="utf-8")
        except Exception:
            pass
        p = refresh()
        print("wrote %s | %d items | %s candidates"
              % (CACHE_PATH, len(p["items"]), p["candidates"]))
    else:
        report()
