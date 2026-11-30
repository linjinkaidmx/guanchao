"""采集「有事可争的社会评论」入库，给热榜的对照帖用。

优先知乎（日报接口可用，站内搜索要签名，拿不到），不够再走站外评论源。
正文一律清洗成纯文本存站内，阅读器用同一套排版打开。
"""

import json
import logging
import os
import re
import sys
import time
import urllib.request

import db

log = logging.getLogger(__name__)

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
      " (KHTML, like Gecko) Chrome/120.0 Safari/537.36")

REDLZ_CHANNELS = (8281, 8288, 8282, 8287, 8280, 8285, 8304, 33215)
BATCH = "reflect_stock_20261130"

_JUDGE_SYS = (
    "你在筛「值得拿来争一争」的时事、社会评论。\n"
    "合格：针对一个具体的社会现象或新闻，提出了有立场的判断，并且存在对立面"
    "——该由谁来管、代价该谁担、这么做到底对不对，都能吵起来。\n"
    "不合格：纯倡议（大家都文明一点）、节日抒情、知识科普、没有对立面的表扬稿、"
    "只说现象不下判断的新闻转述。\n"
    '只输出 JSON 数组：[{"i":编号,"ok":0 或 1,"event":"不超过 12 字","clash":"不超过 20 字的争点"}]。'
)


def fetch(url, referer=""):
    headers = {"User-Agent": UA}
    if referer:
        headers["Referer"] = referer
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=20) as r:
        raw = r.read()
    for enc in ("utf-8", "gbk"):
        try:
            return raw.decode(enc)
        except Exception:
            continue
    return raw.decode("utf-8", "ignore")


def html_to_text(html):
    html = re.sub(r"<script[\s\S]*?</script>|<style[\s\S]*?</style>", " ", html, flags=re.I)
    html = re.sub(r"<br\s*/?>", "\n", html, flags=re.I)
    html = re.sub(r"</p>|</div>", "\n", html, flags=re.I)
    text = re.sub(r"<[^>]+>", "", html)
    text = text.replace("&nbsp;", " ").replace("&amp;", "&").replace("&quot;", '"')
    text = text.replace("&lt;", "<").replace("&gt;", ">").replace("&#39;", "'")
    text = re.sub(r"[ \t\u3000]+", " ", text)
    lines = [" ".join(line.split()) for line in text.split("\n")]
    return "\n".join(l for l in lines if l)


def redlz_list(pages=8):
    """红辣椒评论频道：每频道翻 pages 页，取文章链接。"""
    out = []
    for ch in REDLZ_CHANNELS:
        for p in range(1, pages + 1):
            url = "https://hlj.rednet.cn/channel/%d.html" % ch if p == 1 \
                else "https://hlj.rednet.cn/channel/%d_%d.html" % (ch, p)
            try:
                h = fetch(url)
            except Exception:
                continue
            for m in re.finditer(r"/content/\d+/\d+/\d+\.html", h):
                out.append("https://hlj.rednet.cn" + m.group(0))
            time.sleep(0.2)
    return list(dict.fromkeys(out))


def redlz_one(url):
    h = fetch(url)
    m = re.search(r'<section class="f_right detail_article_content">([\s\S]*?)</section>', h)
    if not m:
        return None
    body = html_to_text(m.group(1))
    title = re.search(r"<title>(.*?)</title>", h, re.S)
    title = re.split(r"[_|]", title.group(1))[0].strip() if title else ""
    author = re.search(r"作者[：:]\s*([^\s<]{2,10})", h)
    published = re.search(r"(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})", h)
    if len(body) < 400:
        return None
    body = re.sub(r"^□[^\n]*\n?", "", body).strip()
    return {
        "title": title,
        "author": author.group(1) if author else "红辣椒评论",
        "published_at": published.group(1) if published else "",
        "content": body,
        "url": url,
        "source_kind": "comment",
        "tags": "社会评论 · 红辣椒",
    }


def zhihu_daily(days=40):
    """知乎日报：唯一还能匿名拿到的知乎内容，按日期回溯。"""
    import urllib.request as u
    import datetime

    out, rows = [], []
    d = datetime.date.today()
    for i in range(days):
        key = (d - datetime.timedelta(days=i)).strftime("%Y%m%d")
        url = "https://news-at.zhihu.com/api/4/news/before/" + key
        try:
            raw = fetch(url)
            data = json.loads(raw)
            rows.extend(data.get("stories") or [])
        except Exception:
            continue
        time.sleep(0.2)
    for s in rows:
        out.append({"id": s.get("id"), "title": s.get("title"), "url": s.get("url")})
    return out


def zhihu_daily_one(item):
    url = "https://news-at.zhihu.com/api/4/news/" + str(item["id"])
    try:
        data = json.loads(fetch(url))
    except Exception:
        return None
    body = data.get("body") or ""
    text = html_to_text(body)
    if len(text) < 500:
        return None
    return {
        "title": data.get("title") or item.get("title") or "",
        "author": data.get("author") or "知乎日报",
        "published_at": data.get("date") or "",
        "content": text,
        "url": item.get("url") or ("https://daily.zhihu.com/story/" + str(item["id"])),
        "source_kind": "zhihu",
        "tags": "知乎日报",
    }


def judge(rows, size=5):
    """模型判：这篇有没有可争的点。返回附了 ok/event/clash 的行。"""
    import service

    for i in range(0, len(rows), size):
        batch = rows[i:i + size]
        payload = "\n".join("%d. %s\n   %s" % (i + k, r["title"], (r["content"] or "")[:260])
                            for k, r in enumerate(batch))
        got = None
        for _ in range(2):
            try:
                raw = service.chat_text(
                    [{"role": "system", "content": _JUDGE_SYS},
                     {"role": "user", "content": payload}],
                    temperature=0,
                    slot=getattr(service, "COMPANION_AUX_SLOT", None),
                    timeout=45,
                )
                s, e = raw.find("["), raw.rfind("]")
                if 0 <= s < e:
                    data = json.loads(raw[s:e + 1])
                    by_i = {}
                    for row in data:
                        if isinstance(row, dict):
                            try:
                                by_i[int(row.get("i"))] = row
                            except Exception:
                                continue
                    got = {}
                    for k in range(len(batch)):
                        r = by_i.get(i + k) or {}
                        got[k] = {"ok": int(r.get("ok") or 0),
                                  "event": str(r.get("event") or "")[:24],
                                  "clash": str(r.get("clash") or "")[:40]}
                    break
            except Exception:
                log.exception("judge failed")
            time.sleep(2)
        for k, r in enumerate(batch):
            r.update(got.get(k) if got else {"ok": 0, "event": "", "clash": ""})
        time.sleep(0.6)
    return rows


def save(rows, batch=BATCH):
    """合格且没入库过的才写。返回新写入条数。"""
    saved = 0
    for r in rows:
        if not r.get("ok") or len(r.get("content") or "") < 400:
            continue
        if db.story_post_by_url(r["url"]):
            continue
        summary = re.sub(r"\s+", " ", r["content"])[:120]
        db.add_story_post(
            r["title"], r["url"], r.get("author") or "", summary, r["content"],
            {"source_kind": r.get("source_kind") or "comment",
             "content_kind": "full", "word_count": len(r["content"]),
             "published_at": r.get("published_at") or "",
             "tags": r.get("tags") or "社会评论", "batch": batch},
        )
        saved += 1
    return saved


def run(target=200, redlz_pages=8, daily_days=45):
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    total = 0

    print("抓红辣椒…")
    urls = redlz_list(redlz_pages)
    print("候选链接", len(urls))
    rows = []
    for u in urls:
        try:
            r = redlz_one(u)
        except Exception:
            r = None
        if r:
            rows.append(r)
        if len(rows) >= target * 3:
            break
    print("拿到正文", len(rows))
    rows = judge(rows)
    total += save(rows)
    print("红辣椒入库", total)

    if total < target:
        print("补知乎日报…")
        items = zhihu_daily(daily_days)
        print("日报候选", len(items))
        drows = []
        for it in items:
            try:
                r = zhihu_daily_one(it)
            except Exception:
                r = None
            if r:
                drows.append(r)
            if len(drows) >= (target - total) * 3:
                break
        drows = judge(drows)
        total += save(drows, batch=BATCH + "_zhihu")
        print("合计入库", total)
    return total


if __name__ == "__main__":
    arg = sys.argv[1] if len(sys.argv) > 1 else ""
    if arg == "test":
        urls = redlz_list(pages=2)[:8]
        for u in urls:
            r = redlz_one(u)
            print("----", (r or {}).get("title", "??")[:50])
            if r:
                print("   ", r["author"], "|", len(r["content"]), "字")
                print("   ", r["content"][:120].replace("\n", " "))
        sys.exit(0)
    print("入库总数", run())
