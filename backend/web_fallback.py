# -*- coding: utf-8 -*-
"""知乎搜索不可用时的网页搜索兜底。

只使用公开网页搜索（360 / Bing RSS），不调用知乎 CLI、不消耗知乎开放平台额度。
结果只包含标题、链接、摘要；摘要不是全文，站内阅读器按摘要素材展示。
"""
import html as _html
import json
import os
import re
import shutil
import subprocess
import tempfile
import urllib.parse

_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
       "(KHTML, like Gecko) Chrome/126 Safari/537.36")


def _strip_tags(s):
    return _html.unescape(re.sub(r"<[^>]+>", "", s or "")).strip()


def _is_zhihu_url(url):
    try:
        host = (urllib.parse.urlsplit(url).hostname or "").lower()
    except Exception:
        return False
    return host == "zhihu.com" or host.endswith(".zhihu.com")


def is_zhuanlan_url(url):
    """只认知乎专栏文章页；回答页不做正文抓取。"""
    try:
        p = urllib.parse.urlsplit(str(url or "").strip())
    except Exception:
        return False
    host = (p.hostname or "").lower()
    return host == "zhuanlan.zhihu.com" and bool(re.match(r"^/p/\d+", p.path or ""))


def _so360(query, timeout=15):
    import requests
    try:
        resp = requests.get(
            "https://www.so.com/s", params={"q": query},
            headers={"User-Agent": _UA, "Accept-Language": "zh-CN,zh;q=0.9"},
            timeout=timeout)
        resp.encoding = "utf-8"
        if resp.status_code != 200:
            return []
        blocks = re.findall(r'<li class="res-list"[^>]*>(.*?)(?=<li class="res-list"|</ol>)',
                            resp.text, re.S)
        out = []
        for b in blocks:
            m = re.search(r'<h3[^>]*class="res-title"[^>]*>\s*<a[^>]*href="([^"]+)"[^>]*>(.*?)</a>',
                          b, re.S)
            if not m:
                continue
            url = m.group(1)
            md = re.search(r'data-mdurl="([^"]+)"', b)
            if md and md.group(1).startswith("http"):
                url = md.group(1)
            if not _is_zhihu_url(url):
                continue
            title = _strip_tags(m.group(2))[:100]
            if not title:
                continue
            snippet = ""
            sm = re.search(r'class="res-list-summary"[^>]*>(.*?)</span>', b, re.S)
            if sm:
                snippet = _strip_tags(sm.group(1))[:220]
            out.append({"title": title, "url": url, "snippet": snippet, "date": ""})
        return out
    except Exception:
        return []


def _bing_rss(query, timeout=15):
    import requests
    try:
        resp = requests.get(
            "https://www.bing.com/search", params={"q": query, "format": "rss"},
            headers={"User-Agent": _UA}, timeout=timeout)
        resp.encoding = "utf-8"
        if resp.status_code != 200:
            return []
        out = []
        for it in re.findall(r"<item>(.*?)</item>", resp.text, re.S):
            t = re.search(r"<title>(.*?)</title>", it, re.S)
            l = re.search(r"<link>(.*?)</link>", it, re.S)
            d = re.search(r"<description>(.*?)</description>", it, re.S)
            title = _strip_tags(t.group(1))[:100] if t else ""
            url = l.group(1).strip() if l else ""
            if not title or not _is_zhihu_url(url):
                continue
            out.append({
                "title": title,
                "url": url,
                "snippet": _strip_tags(d.group(1))[:220] if d else "",
                "date": "",
            })
        return out
    except Exception:
        return []


def _duckduckgo(query, timeout=15):
    """DuckDuckGo HTML 兜底：360/Bing 都空时再试一次，仍然只留知乎链接。"""
    import requests
    try:
        resp = requests.get(
            "https://html.duckduckgo.com/html/", params={"q": query},
            headers={"User-Agent": _UA, "Accept-Language": "zh-CN,zh;q=0.9"},
            timeout=timeout)
        resp.encoding = "utf-8"
        if resp.status_code != 200:
            return []
        blocks = re.findall(r'<div class="result results_links[^"]*"[^>]*>(.*?)</div>\s*</div>',
                            resp.text, re.S)
        out = []
        for b in blocks:
            m = re.search(r'<a[^>]+class="result__a"[^>]+href="([^"]+)"[^>]*>(.*?)</a>',
                          b, re.S)
            if not m:
                continue
            url = _html.unescape(m.group(1))
            # DDG 的跳转链接：//duckduckgo.com/l/?uddg=<encoded>
            if "uddg=" in url:
                try:
                    url = urllib.parse.unquote(
                        urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)["uddg"][0])
                except Exception:
                    continue
            if not _is_zhihu_url(url):
                continue
            title = _strip_tags(m.group(2))[:100]
            if not title:
                continue
            sm = re.search(r'class="result__snippet"[^>]*>(.*?)</a>', b, re.S)
            out.append({
                "title": title,
                "url": url,
                "snippet": _strip_tags(sm.group(1))[:220] if sm else "",
                "date": "",
            })
        return out
    except Exception:
        return []


def _div_inner(html, start):
    """从某个 <div> 起点之后截取配对闭合的内部 HTML，避免嵌套 div 提前截断。"""
    depth = 1
    for m in re.finditer(r"<div\b[^>]*>|</div>", html[start:], re.I):
        if m.group(0).lower().startswith("</div"):
            depth -= 1
        else:
            depth += 1
        if depth == 0:
            return html[start:start + m.start()]
    return ""


def _plain_text(fragment):
    s = re.sub(r"<(script|style)[^>]*>.*?</\1>", "", fragment or "", flags=re.S | re.I)
    s = re.sub(r"<br\s*/?>", "\n", s, flags=re.I)
    s = re.sub(r"</(p|div|section|li|h[1-6]|blockquote|tr)>", "\n\n", s, flags=re.I)
    s = _strip_tags(s)
    s = _html.unescape(s).replace("\r\n", "\n")
    s = re.sub(r"[ \t]+", " ", s)
    s = re.sub(r"\n{3,}", "\n\n", s)
    # 去掉知乎页面常见的版权/转载尾巴
    s = re.sub(r"(?:^|\n)(?:发布于|编辑于|著作权归作者所有|本文内容来自).*$", "", s, flags=re.M)
    return s.strip()


def _tag_inner(html, start, tag):
    """截取某个标签起点之后的配对闭合内部 HTML，支持嵌套同名标签。"""
    depth = 1
    for m in re.finditer(r"</?%s\b[^>]*>" % re.escape(tag), html[start:], re.I):
        token = m.group(0).lower()
        if token.startswith("</"):
            depth -= 1
        elif not token.endswith("/>"):
            depth += 1
        if depth == 0:
            return html[start:start + m.start()]
    return ""


def _rich_text_blocks(html):
    """从知乎页面里找所有 RichText 正文块。

    网页版回答正文现在是 span.RichText，旧版文章页是 div.Post-RichText，
    两种都要覆盖。只取文本长度 >=120 的块，避免拿到空的占位节点。
    """
    out = []
    for m in re.finditer(
            r'<(div|span)\b[^>]*class="[^"]*(?:Post-RichText|RichText)[^"]*"[^>]*>',
            html or "", re.I):
        tag = m.group(1).lower()
        inner = _tag_inner(html, m.end(), tag)
        if not inner:
            continue
        text = _plain_text(inner)
        if len(text) >= 120:
            out.append(text)
    return out


def _json_content_blocks(html):
    """初始数据里的 content/articleBody 字段，通常包含完整 HTML 正文。"""
    out = []
    for m in re.finditer(r'"(?:content|articleBody)"\s*:\s*"((?:\\.|[^"\\])*)"',
                         html or "", re.S):
        try:
            raw = json.loads('"' + m.group(1) + '"')
        except Exception:
            continue
        if not isinstance(raw, str) or len(raw) < 120:
            continue
        text = _plain_text(raw)
        if len(text) >= 120:
            out.append(text)
    return out


def _chrome_binary():
    for key in ("CHROME_PATH", "GOOGLE_CHROME_BIN"):
        p = os.environ.get(key)
        if p and os.path.exists(p):
            return p
    candidates = [
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe"),
    ]
    for p in candidates:
        if p and os.path.exists(p):
            return p
    for name in ("chrome", "chrome.exe", "google-chrome", "chromium", "chromium-browser"):
        p = shutil.which(name)
        if p:
            return p
    return None


def _chrome_dump(url, timeout=25):
    """用无头 Chrome 打开知乎页面并 dump DOM。

    知乎对普通 requests 返回 403 + JS challenge；带正常桌面 UA、关闭
    AutomationControlled 特征后，无头 Chrome 能拿到带完整正文的 DOM。
    这是公开页面读取，不依赖登录态，也不碰用户浏览器 Cookie。
    """
    chrome = _chrome_binary()
    if not chrome:
        return ""
    profile = tempfile.mkdtemp(prefix="zhihu_chrome_")
    try:
        cmd = [
            chrome, "--headless=new", "--disable-gpu", "--no-sandbox",
            "--disable-dev-shm-usage",
            "--disable-blink-features=AutomationControlled",
            "--user-data-dir=" + profile,
            "--user-agent=" + _UA,
            "--virtual-time-budget=15000",
            "--dump-dom", url,
        ]
        kwargs = {}
        if os.name == "nt":
            kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=max(20, int(timeout)), **kwargs)
        html = p.stdout or ""
        if len(html) >= 1000 and "zh-zse-ck" not in html and "安全验证" not in html:
            return html
    except Exception:
        return ""
    finally:
        shutil.rmtree(profile, ignore_errors=True)
    return ""


def fetch_zhihu_post(url, timeout=15):
    """把知乎原帖页面扒成站内阅读器可用的正文。

    只用公开页面，不调知乎 CLI、不消耗开放平台额度。失败返回 None。
    """
    import requests
    u = str(url or "").strip()
    if not u or not _is_zhihu_url(u):
        return None
    headers = {
        "User-Agent": _UA,
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "zh-CN,zh;q=0.9",
        "Referer": "https://www.zhihu.com/",
    }
    html = ""
    try:
        resp = requests.get(u, headers=headers, timeout=timeout, allow_redirects=True)
        if resp.status_code == 200:
            resp.encoding = resp.apparent_encoding or "utf-8"
            html = resp.text or ""
    except Exception:
        html = ""
    # 知乎网页版对匿名 requests 返回 403 / JS challenge；改走无头 Chrome 读公开页面。
    if len(html) < 500 or "zh-zse-ck" in html or "安全验证" in html:
        html = _chrome_dump(u, timeout=max(20, int(timeout or 15))) or html
    if len(html) < 500:
        return None

    title = ""
    m = re.search(r'<h1[^>]*class="[^"]*(?:Post-Title|QuestionHeader-title)[^"]*"[^>]*>(.*?)</h1>',
                  html, re.S)
    if m:
        title = _plain_text(m.group(1))[:160]
    if not title:
        m = re.search(r'<meta[^>]+property="og:title"[^>]+content="([^"]*)"', html, re.I)
        if m:
            title = _html.unescape(m.group(1))[:160]

    # 1) 优先抓 RichText 正文块（回答 span.RichText / 文章 div.Post-RichText）
    # 2) 初始数据里的 content/articleBody 字段通常也带完整 HTML 正文
    candidates = _rich_text_blocks(html) + _json_content_blocks(html)
    if candidates:
        content = max(candidates, key=len)
    else:
        # 3) 最后用 meta description / og:description 兜底，至少别只有标题
        m = re.search(r'<meta[^>]+(?:name|property)="(?:description|og:description)"'
                      r'[^>]+content="([^"]*)"', html, re.I)
        content = _html.unescape(m.group(1)).strip() if m else ""

    content = _plain_text(content)
    if len(content) < 120:
        return None
    # 安全验证 / 首页兜底会返回知乎通用介绍，不能当作帖子正文
    if "知乎，中文互联网高质量的问答社区" in content and len(content) < 400:
        return None
    if not title and len(content) < 300:
        return None
    # 去掉页面里偶发的导航/推荐噪声行
    content = re.sub(r"^(?:登录|注册|打开知乎|下载知乎|关注|分享)\s*", "", content)
    return {"title": title, "content": content[:12000]}


def fetch_zhuanlan(url, timeout=15):
    """专栏文章全文抓取；回答页直接返回 None，避免把登录墙/摘要当全文。"""
    if not is_zhuanlan_url(url):
        return None
    return fetch_zhihu_post(url, timeout=timeout)



def _clean_title(title):
    t = re.sub(r"\s*[-—|]\s*知乎\s*$", "", (title or "").strip())
    return t[:120]


def _canonical(url):
    try:
        p = urllib.parse.urlsplit(url)
        return urllib.parse.urlunsplit((p.scheme, p.netloc, p.path, "", ""))
    except Exception:
        return url


def search_zhihu_web(query, limit=5, timeout=15):
    """用 360/Bing 找知乎原帖；不依赖知乎开放平台。"""
    q = (query or "").strip()[:100]
    if not q:
        return []
    n = max(1, min(int(limit or 5), 10))
    rows = []
    # site: 检索优先，命中更集中在知乎站内
    for qq in (q + " site:zhihu.com", q + " 知乎"):
        rows.extend(_so360(qq, timeout))
        if len(rows) >= n * 2:
            break
    if len(rows) < n:
        for qq in (q + " site:zhihu.com", q + " 知乎"):
            rows.extend(_bing_rss(qq, timeout))
            if len(rows) >= n * 2:
                break
    if len(rows) < n:
        rows.extend(_duckduckgo(q + " site:zhihu.com", timeout))

    out, seen = [], set()
    for r in rows:
        url = _canonical(r.get("url") or "")
        title = _clean_title(r.get("title") or "")
        if not url or not title or url in seen:
            continue
        seen.add(url)
        out.append({
            "title": title,
            "url": url,
            "snippet": (r.get("snippet") or "")[:300],
            "content": (r.get("snippet") or "")[:300],
            "author": "",
            "vote_count": 0,
            "comment_count": 0,
            "platform": "知乎网页",
        })
        if len(out) >= n:
            break
    return out


def search_zhuanlan_web(query, limit=5, timeout=15):
    """只搜知乎专栏文章；不消耗知乎官方额度，作为额度用完后的自抓入口。"""
    q = (query or "").strip()[:100]
    if not q:
        return []
    n = max(1, min(int(limit or 5), 10))
    rows = []
    queries = [
        q + " site:zhuanlan.zhihu.com",
        q + " 知乎专栏",
        q + " site:zhihu.com 专栏",
    ]
    for qq in queries:
        rows.extend(_so360(qq, timeout))
        if len(rows) >= n * 2:
            break
    if len(rows) < n:
        for qq in queries:
            rows.extend(_bing_rss(qq, timeout))
            if len(rows) >= n * 2:
                break
    if len(rows) < n:
        rows.extend(_duckduckgo(queries[0], timeout))
        rows.extend(_duckduckgo(queries[1], timeout))

    out, seen = [], set()
    for r in rows:
        url = _canonical(r.get("url") or "")
        title = _clean_title(r.get("title") or "")
        if not url or not title or not is_zhuanlan_url(url):
            continue
        if url in seen:
            continue
        seen.add(url)
        out.append({
            "title": title,
            "url": url,
            "snippet": (r.get("snippet") or "")[:300],
            "content": "",
            "author": "",
            "vote_count": 0,
            "comment_count": 0,
            "platform": "知乎专栏",
        })
        if len(out) >= n:
            break
    return out
