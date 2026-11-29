# 用户主动分享的链接：只读公开内容，读不到就如实说，不假装看过视频。
import html as _html
import ipaddress
import re
import urllib.parse
from typing import Optional

import requests

import db
import service
import web_fallback

_URL_RE = re.compile(r"https?://[^\s<>\"']+", re.I)
_HOST_BLOCK = {"localhost", "127.0.0.1", "::1", "0.0.0.0"}
_PLATFORM_MAP = (
    ("zhihu.com", "知乎"),
    ("zhuanlan.zhihu.com", "知乎"),
    ("weixin.qq.com", "微信公众号"),
    ("weibo.com", "微博"),
    ("weibo.cn", "微博"),
    ("bilibili.com", "B站"),
    ("b23.tv", "B站"),
    ("douyin.com", "抖音"),
    ("v.douyin.com", "抖音"),
    ("xiaohongshu.com", "小红书"),
    ("xhslink.com", "小红书"),
    ("tieba.baidu.com", "贴吧"),
    ("douban.com", "豆瓣"),
)
_VIDEO_HOSTS = ("bilibili.com", "b23.tv", "douyin.com", "v.douyin.com",
                "xiaohongshu.com", "xhslink.com", "youtube.com", "youtu.be")
_STATUS = {
    "full": "已读全文",
    "summary": "只读到摘要",
    "video": "只看到视频公开信息",
    "link": "只拿到链接，原文需要打开",
}
_UA = ("Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) "
       "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1")


def extract_url(text: str) -> str:
    """从分享文案里取第一个 http(s) 链接，去掉中文标点尾巴。"""
    m = _URL_RE.search(str(text or ""))
    if not m:
        return ""
    u = m.group(0).strip()
    while u and u[-1] in "，。！？；：、）】》”,.;:!?)]}>'\"":
        u = u[:-1]
    return u


def _host(url: str) -> str:
    try:
        return (urllib.parse.urlsplit(url).hostname or "").lower()
    except Exception:
        return ""


def _safe_url(url: str) -> bool:
    try:
        p = urllib.parse.urlsplit(url)
        if p.scheme not in ("http", "https") or not p.hostname:
            return False
        host = p.hostname.lower()
        if host in _HOST_BLOCK or host.startswith("127.") or host.endswith(".local"):
            return False
        try:
            ip = ipaddress.ip_address(host)
            if ip.is_private or ip.is_loopback or ip.is_reserved or ip.is_link_local:
                return False
        except ValueError:
            pass
        return True
    except Exception:
        return False


def _platform(url: str) -> str:
    host = _host(url)
    for key, label in _PLATFORM_MAP:
        if key in host:
            return label
    return "网页"


def _is_video(url: str, page_type: str = "", page_html: str = "") -> bool:
    host = _host(url)
    if any(h in host for h in _VIDEO_HOSTS):
        return True
    if "/zvideo/" in url.lower():
        return True
    if page_type.lower().startswith("video"):
        return True
    return "video" in page_html[:12000].lower() and "og:video" in page_html[:12000].lower()


def _meta(html: str, names) -> str:
    for name in names:
        pat = re.compile(
            r'<meta[^>]+(?:name|property)=["\']%s["\'][^>]+content=["\'](.*?)["\']' % re.escape(name),
            re.I | re.S)
        m = pat.search(html or "")
        if m:
            return _html.unescape(_plain(m.group(1))).strip()
        pat = re.compile(
            r'<meta[^>]+content=["\'](.*?)["\'][^>]+(?:name|property)=["\']%s["\']' % re.escape(name),
            re.I | re.S)
        m = pat.search(html or "")
        if m:
            return _html.unescape(_plain(m.group(1))).strip()
    return ""


def _plain(text: str) -> str:
    s = str(text or "")
    s = re.sub(r"<(script|style|noscript)[^>]*>.*?</\1>", " ", s, flags=re.S | re.I)
    s = re.sub(r"<[^>]+>", " ", s)
    return re.sub(r"\s+", " ", _html.unescape(s)).strip()


def _title_from_html(html: str) -> str:
    for pat in (
        r'<meta[^>]+property=["\']og:title["\'][^>]+content=["\'](.*?)["\']',
        r'<meta[^>]+content=["\'](.*?)["\'][^>]+property=["\']og:title["\']',
        r'<title[^>]*>(.*?)</title>',
    ):
        m = re.search(pat, html or "", re.I | re.S)
        if m:
            t = _plain(m.group(1))
            t = re.sub(r"\s*[-—_|]\s*(知乎|哔哩哔哩|bilibili|抖音|小红书|微博)\s*$", "", t, flags=re.I)
            t = re.sub(r"_(?:哔哩哔哩|bilibili)(?:_(?:哔哩哔哩|bilibili))?$", "", t, flags=re.I)
            return t.strip()[:180]
    return ""


def _title_hint(text: str, url: str) -> str:
    s = str(text or "").replace(url, " ").strip()
    s = re.sub(r"(复制|打开|分享|链接|来自|查看)[：:\s]*", "", s)
    s = re.sub(r"\s+", " ", s).strip(" -—:：")
    if 4 <= len(s) <= 180 and "http" not in s:
        return s[:180]
    return ""


def _fetch(url: str, timeout: float = 12) -> tuple[str, str, str]:
    """返回 (最终URL, HTML, 错误)。限制响应体，逐跳校验重定向，避免 SSRF。"""
    try:
        current = url
        for _ in range(6):
            resp = requests.get(
                current, headers={"User-Agent": _UA, "Accept-Language": "zh-CN,zh;q=0.9"},
                timeout=timeout, allow_redirects=False, stream=True)
            if resp.status_code in (301, 302, 303, 307, 308):
                loc = (resp.headers.get("Location") or "").strip()
                try:
                    resp.close()
                except Exception:
                    pass
                if not loc:
                    return current, "", "页面重定向地址为空"
                nxt = urllib.parse.urljoin(current, loc)
                if not _safe_url(nxt):
                    return current, "", "链接跳转到了内网地址，不能读取"
                current = nxt
                continue
            final = current
            if not _safe_url(final):
                try:
                    resp.close()
                except Exception:
                    pass
                return final, "", "这个链接指向内网地址，不能读取"
            if resp.status_code >= 400:
                code = resp.status_code
                try:
                    resp.close()
                except Exception:
                    pass
                return final, "", "页面返回 %s" % code
            chunks, size = [], 0
            for chunk in resp.iter_content(16384):
                if not chunk:
                    continue
                chunks.append(chunk)
                size += len(chunk)
                if size >= 700000:
                    break
            raw = b"".join(chunks)
            enc = resp.encoding or resp.apparent_encoding or "utf-8"
            try:
                resp.close()
            except Exception:
                pass
            return final, raw.decode(enc, errors="replace"), ""
        return current, "", "页面重定向次数过多"
    except Exception as e:
        return url, "", "链接打不开（%s）" % (str(e)[:60])


def _content_from_html(html: str, is_video: bool) -> str:
    if is_video:
        return ""
    blocks = []
    for pat in (
        r"<article[^>]*>(.*?)</article>",
        r'<div[^>]*class="[^"]*(?:RichText|Post-RichText|article-content|post-content)[^"]*"[^>]*>(.*?)</div>',
        r"<main[^>]*>(.*?)</main>",
    ):
        blocks.extend(re.findall(pat, html or "", re.I | re.S))
    body = max(blocks, key=len) if blocks else ""
    if not body:
        m = re.search(r"<body[^>]*>(.*?)</body>", html or "", re.I | re.S)
        body = m.group(1) if m else html
    text = _plain(body)
    # 去掉页面通用噪声行
    lines = []
    for line in re.split(r"\s{2,}|\n", text):
        line = line.strip()
        if not line:
            continue
        if line in ("登录", "注册", "打开知乎", "下载知乎", "关注", "分享", "评论"):
            continue
        if len(line) >= 8:
            lines.append(line)
    return "\n".join(lines)[:8000]


def resolve_shared_link(text: str, timeout: float = 12) -> Optional[dict]:
    """把用户消息里的链接解析成可注入对话的帖子上下文。"""
    url = extract_url(text)
    if not url:
        return None
    if not _safe_url(url):
        return {
            "url": url, "final_url": url, "platform": _platform(url),
            "title": _title_hint(text, url) or "一个链接", "author": "",
            "summary": "", "content": "", "content_kind": "link",
            "content_status": _STATUS["link"], "is_video": False,
            "error": "这个链接指向内网地址，不能读取", "post_id": 0,
        }

    platform = _platform(url)
    final_url, html, err = _fetch(url, timeout=timeout)
    page_type_meta = _meta(html, ("og:type", "type"))
    is_video = _is_video(final_url, page_type_meta, html)
    title = _title_from_html(html)
    desc = _meta(html, ("og:description", "description", "twitter:description"))
    author = _meta(html, ("author", "og:article:author", "article:author"))

    # 知乎正文优先走专用抓取；普通网页走通用正文。
    content = ""
    if "zhihu.com" in _host(final_url) and not is_video:
        try:
            z = web_fallback.fetch_zhihu_post(final_url, timeout=max(15, int(timeout)))
            if z:
                title = title or z.get("title", "")
                content = z.get("content", "") or ""
        except Exception:
            pass
    if not content and not is_video:
        content = _content_from_html(html, is_video)
        if not content:
            content = service.fetch_page_text(final_url, timeout=max(8, int(timeout)))
    if not title:
        title = _title_hint(text, url)

    summary = (desc or content[:260]).strip()
    summary = re.sub(r"^[-—–,，、\s]+", "", summary).strip()
    if not summary and is_video:
        summary = "这是一个视频页面，暂时只拿到标题和公开信息。"
    if not title:
        title = summary[:80] or platform + "帖子"

    if is_video:
        kind = "video"
    elif len(content) >= 300:
        kind = "full"
    elif summary or content:
        kind = "summary"
    else:
        kind = "link"

    if err and not html and not title:
        title = _title_hint(text, url) or platform + "链接"
    status = _STATUS[kind]
    if err and kind == "link":
        status = "只拿到链接，原页面打不开"

    meta = {
        "url": url, "final_url": final_url, "platform": platform,
        "title": title[:180], "author": author[:80],
        "summary": summary[:500], "content": content[:8000],
        "content_kind": kind, "content_status": status,
        "is_video": bool(is_video), "error": err,
        "post_id": 0,
    }

    # 只有真拿到较长正文才进站内阅读器；只有链接/摘要/视频时给外链卡，
    # 避免用户点进去看到一张空帖子。
    if content and len(content) >= 300:
        try:
            cached = db.find_story_post_by_url(meta["final_url"]) or db.find_story_post_by_url(meta["url"])
            if cached:
                meta["post_id"] = int(cached.get("id") or 0)
                if content and len(content) > 300:
                    db.update_story_post_text(meta["post_id"], summary, content)
            else:
                meta["post_id"] = db.add_story_post(
                    meta["title"], meta["final_url"], meta["author"], summary, content,
                    extra={"source_kind": "shared", "content_kind": kind,
                           "platform": platform, "tags": "用户分享"})
        except Exception:
            meta["post_id"] = 0
    return meta


def build_prompt_block(meta: dict) -> str:
    """给模型的分享上下文。只给可读内容，不允许它把摘要当全文。"""
    if not meta:
        return ""
    body = (meta.get("content") or meta.get("summary") or "").strip()
    if meta.get("content_kind") == "video":
        body = (meta.get("summary") or "").strip()
    read_hint = {
        "full": "这篇公开正文已经读到。",
        "summary": "只拿到标题/摘要，正文没有完整读到。",
        "video": "这是视频，只看到标题、简介和公开文字，没有听到完整视频。",
        "link": "只拿到链接，页面正文没有读到。",
    }.get(meta.get("content_kind"), "只拿到链接。")
    return (
        "\n【用户主动分享的链接（不是你要推荐的帖子）】\n"
        "链接：%s\n平台：%s\n标题：%s\n作者：%s\n"
        "阅读状态：%s\n可读内容：%s\n"
        "回应规则：\n"
        "1. 第一句先自然说明你读到了什么程度；不要假装看过视频、不要假装读过打不开的全文。\n"
        "2. 如果用户附言里有情绪，先接住情绪，再分析。\n"
        "3. 给一句你自己的判断，并说一个具体依据；不要复述全文，不要写百科式摘要。\n"
        "4. 指出一个它没回答、可能漏掉或需要验证的地方；没有依据就承认不知道，不要硬编“底层逻辑”。\n"
        "5. 最后只问一个用户能直接接住的具体问题，用自然语言问；不要生成选项卡片，也不要给用户做选择题。\n"
        "6. 不要输出“看法卡”，不要替用户下最终结论，也不要把这篇说成是你推荐的。\n"
    ) % (
        meta.get("final_url") or meta.get("url") or "",
        meta.get("platform") or "网页",
        meta.get("title") or "（无标题）",
        meta.get("author") or "",
        read_hint,
        body[:4800] if body else "（暂无正文，只有原链接）",
    )


def to_card(meta: dict) -> Optional[dict]:
    if not meta:
        return None
    return {
        "type": "story",
        "post_id": int(meta.get("post_id") or 0),
        "title": meta.get("title") or "一篇帖子",
        "platform": meta.get("platform") or "网页",
        "source": meta.get("platform") or "网页",
        "source_author": meta.get("author") or "",
        "source_url": meta.get("final_url") or meta.get("url") or "",
        "post_summary": (meta.get("summary") or "")[:320],
        "content_status": meta.get("content_status") or "",
        "shared": True,
    }
