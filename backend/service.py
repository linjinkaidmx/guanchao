"""观潮 · 模型调用与解析层。

负责文本对话、工具调用、公开网页/知乎检索、ASR 与 JSON 解析。
provider 支持 ark / deepseek / zhihu，全部走环境变量配置。
"""
import logging
import json
import os
import re

from dotenv import load_dotenv

load_dotenv()

from openai import OpenAI

import zhihu_llm

log = logging.getLogger("zhiyi")

# ---- Provider 凭据
ARK_API_KEY = os.getenv("ARK_API_KEY", "").strip()
ARK_BASE_URL = os.getenv("ARK_BASE_URL", "https://ark.cn-beijing.volces.com/api/v3").strip()
DEEPSEEK_API_KEY = os.getenv("DEEPSEEK_API_KEY", "").strip()
DEEPSEEK_BASE_URL = os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com").strip()

# ---- 调用位配置（文本 / 结构化辅助 / 故事校验 / ASR）
def _slot(name: str, default_model: str, default_thinking: str, default_provider: str = "ark"):
    provider = os.getenv(f"{name}_PROVIDER", default_provider).strip().lower()
    model = os.getenv(f"{name}_MODEL", default_model).strip()
    thinking = os.getenv(f"{name}_THINKING", default_thinking).lower() in ("1", "true", "yes")
    return {"provider": provider, "model": model, "thinking": thinking}

# 主对话回答位：zhida-fast-1p5。
# 2026-11-17：zhida-agent 是知乎直答的“产品 Agent”，官方文档明确只有
# zhida-fast-1p5 / zhida-thinking-1p5 支持 role/content 上下文传参；
# agent 会忽略 system 人设，直接按内置身份回答（实测会把刘看山答成“知乎直答”）。
# 因此回答位换到支持 system 的 fast 模型；agent 不再挂在这个位置。
COMPANION_SLOT = _slot("COMPANION", "zhida-fast-1p5", "0", "zhihu")
# 直答额度/限流时兜底到 DeepSeek，保证人设和主对话不断线
COMPANION_FALLBACK_SLOT = _slot("COMPANION_FALLBACK", "deepseek-chat", "0", "deepseek")
COMPANION_PLANNER_SLOT = _slot("COMPANION_PLANNER", "deepseek-chat", "0", "deepseek")
# 结构化辅助位：记忆提炼、画像 JSON、主动推送文案、工具探测、双席辩论
COMPANION_AUX_SLOT = _slot("COMPANION_AUX", "deepseek-chat", "0", "deepseek")
# 故事事实校验/蒸馏位（观潮 P1.4/P4）：deepseek-chat，快且便宜，调用端限时 6~8s，超时按通过处理
STORY_VERIFY_SLOT = {
    "provider": os.getenv("STORY_VERIFY_PROVIDER", "deepseek").strip().lower(),
    "model": os.getenv("STORY_VERIFY_MODEL", "deepseek-chat").strip(),
    "thinking": False,
}
# 语音转写位（ASR）：可选独立 Key/BaseURL（支持方舟 input_audio 或 OpenAI/硅基流动 audio.transcriptions）
ASR_PROVIDER = os.getenv("ASR_PROVIDER", "ark").strip().lower()
ASR_MODEL = os.getenv("ASR_MODEL", "doubao-seed-2-1-lite-260915").strip()
ASR_BASE_URL = os.getenv("ASR_BASE_URL", "").strip() or ARK_BASE_URL
ARK_ASR_API_KEY = os.getenv("ASR_API_KEY", "").strip() or os.getenv("ARK_ASR_API_KEY", "").strip() or ARK_API_KEY

MOCK = os.getenv("MOCK", "").lower() in ("1", "true", "yes") or not (
    ARK_API_KEY or DEEPSEEK_API_KEY or zhihu_llm.available()
)

_clients: dict = {}


def _get_client(provider: str, timeout: float = 150) -> OpenAI:
    """按 provider 取客户端（OpenAI 兼容协议，max_retries=0）。timeout 可按调用位调节。"""
    if provider == "deepseek":
        key, base = DEEPSEEK_API_KEY, DEEPSEEK_BASE_URL
    else:
        key, base = ARK_API_KEY, ARK_BASE_URL
    cache_key = (provider, key, base, timeout)
    if cache_key not in _clients:
        _clients[cache_key] = OpenAI(api_key=key, base_url=base, timeout=timeout, max_retries=0)
    return _clients[cache_key]


# 部分方舟模型对 temperature 有硬限制：Kimi-K3.1-Pro 只接受 0.6
_MODEL_TEMPERATURE_OVERRIDES = {
    "kimi-k3-1-pro-261024": 0.6,
}


def _slot_temperature(slot: dict, temperature: float) -> float:
    return _MODEL_TEMPERATURE_OVERRIDES.get((slot or {}).get("model"), temperature)


def chat_text(messages, temperature: float = 0.2, slot: dict | None = None, timeout: float = 150) -> str:
    """调用单个模型位，返回纯文本回复。"""
    slot = slot or COMPANION_AUX_SLOT
    provider = slot["provider"]
    if provider == "zhihu":
        # 知乎直答接口不承诺 temperature 等额外字段，只发 model/messages/stream。
        return zhihu_llm.chat_text(messages, model=slot["model"], timeout=timeout)
    kwargs = {"model": slot["model"], "messages": messages, "temperature": _slot_temperature(slot, temperature)}
    if provider == "ark":
        # 2026-10-07: 方舟已废弃 enable_thinking 参数（静默失效→思考常开，闲聊被拖到 75~90s 超时），
        # 换新参数 thinking={"type": ...}；保留旧参数一并下发兼容过渡期
        kwargs["extra_body"] = {"thinking": {"type": "enabled" if slot["thinking"] else "disabled"},
                                "enable_thinking": bool(slot["thinking"])}
    resp = _get_client(provider, timeout).chat.completions.create(**kwargs)
    return resp.choices[0].message.content or ""


def chat_tools(messages, tools: list, temperature: float = 0.2, slot: dict | None = None,
               timeout: float = 150):
    """带 function calling 的单轮调用：返回原始 assistant 消息（content + tool_calls）。

    供陪伴对话 Agent 循环用——模型决定「直接回复」还是「调工具」，这里只负责执行一次调用。
    """
    slot = slot or COMPANION_AUX_SLOT
    provider = slot["provider"]
    if provider == "zhihu":
        raise ValueError("知乎直答不支持 function calling；工具探测请使用 COMPANION_PLANNER_SLOT")
    kwargs = {"model": slot["model"], "messages": messages, "temperature": _slot_temperature(slot, temperature),
              "tools": tools}
    if provider == "ark":
        kwargs["extra_body"] = {"thinking": {"type": "enabled" if slot["thinking"] else "disabled"},
                                "enable_thinking": bool(slot["thinking"])}
    resp = _get_client(provider, timeout).chat.completions.create(**kwargs)
    return resp.choices[0].message


def web_search(query: str, timeout: float = 20) -> str:
    """联网搜索最新资料，返回格式化结果文本（供陪伴对话 web_search 工具喂回模型）。

    主源：360 搜索（www.so.com，国内可达、结果质量高）；备用：Bing RSS。
    失败返回空串，由上层降级为「没查到，别编」。时效性信息不允许模型凭记忆编造，一律走这里。
    """
    q = (query or "").strip()[:120]
    if not q:
        return ""
    if MOCK:
        return (f"（MOCK 搜索结果）{q}：这是示例结果，仅用于本地联调；"
                "真实运行时会返回公开网页摘要与链接。")
    results = _search_so360(q, timeout)
    if not results:
        results = _search_bing_rss(q, timeout)
    if not results:
        return ""
    lines = []
    for i, r in enumerate(results[:6], 1):
        line = f"{i}. {r['title']}"
        if r.get("date"):
            line += f"（{r['date']}）"
        if r.get("snippet"):
            line += "：" + r["snippet"]
        line += f"（来源：{r['url']}）"
        lines.append(line)
    return "\n".join(lines)


_SEARCH_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/126 Safari/537.36")


def _strip_tags(s: str) -> str:
    import html as _html
    return _html.unescape(re.sub(r"<[^>]+>", "", s or "")).strip()


def _search_so360(query: str, timeout: float) -> list:
    """360 搜索解析：li.res-list 块，真实地址在 a[data-mdurl]，摘要在 res-list-summary。"""
    import requests as _requests
    try:
        resp = _requests.get(
            "https://www.so.com/s", params={"q": query},
            headers={"User-Agent": _SEARCH_UA, "Accept-Language": "zh-CN,zh;q=0.9"},
            timeout=timeout)
        resp.encoding = "utf-8"
        if resp.status_code != 200:
            return []
        blocks = re.findall(r'<li class="res-list"[^>]*>(.*?)(?=<li class="res-list"|</ol>)',
                            resp.text, re.S)
        out = []
        for b in blocks:
            m = re.search(r'<h3[^>]*class="res-title"[^>]*>\s*<a[^>]*href="([^"]+)"[^>]*>(.*?)</a>', b, re.S)
            if not m:
                continue
            url = m.group(1)
            md = re.search(r'data-mdurl="([^"]+)"', b)
            if md and md.group(1).startswith("http"):
                url = md.group(1)
            title = _strip_tags(m.group(2))[:80]
            if not title:
                continue
            snippet, date = "", ""
            sm = re.search(r'class="res-list-summary"[^>]*>(.*?)</span>', b, re.S)
            if sm:
                snippet = _strip_tags(sm.group(1))[:150]
            dm = re.search(r'class="g-c-gray">\s*(\d{4}年\d{1,2}月\d{1,2}日)', b)
            if dm:
                date = dm.group(1)
            out.append({"title": title, "url": url, "snippet": snippet, "date": date})
        return out
    except Exception:
        return []


def _search_bing_rss(query: str, timeout: float) -> list:
    """Bing RSS 备用源（format=rss 输出干净的 XML）。"""
    import requests as _requests
    try:
        resp = _requests.get(
            "https://www.bing.com/search", params={"q": query, "format": "rss"},
            headers={"User-Agent": _SEARCH_UA}, timeout=timeout)
        resp.encoding = "utf-8"
        if resp.status_code != 200:
            return []
        out = []
        for it in re.findall(r"<item>(.*?)</item>", resp.text, re.S):
            t = re.search(r"<title>(.*?)</title>", it, re.S)
            l = re.search(r"<link>(.*?)</link>", it, re.S)
            d = re.search(r"<description>(.*?)</description>", it, re.S)
            title = _strip_tags(t.group(1))[:80] if t else ""
            if not title:
                continue
            out.append({
                "title": title,
                "url": (l.group(1).strip() if l else ""),
                "snippet": _strip_tags(d.group(1))[:150] if d else "",
                "date": "",
            })
        return out
    except Exception:
        return []


def fetch_page_text(url: str, timeout: float = 15) -> str:
    """抓取网页正文（纯文本）：故事工具用——搜到帖子后取原文，卡片共读才有内容可看。

    去 script/style/tags、压缩空白；失败或正文过短返回空串。
    """
    import requests as _requests
    if not url or not url.startswith("http"):
        return ""
    try:
        resp = _requests.get(url, headers={"User-Agent": _SEARCH_UA,
                                          "Accept-Language": "zh-CN,zh;q=0.9"},
                             timeout=timeout)
        if resp.status_code != 200:
            return ""
        if not resp.encoding or resp.encoding.lower() in ("iso-8859-1",):
            resp.encoding = resp.apparent_encoding or "utf-8"
        html = resp.text
        html = re.sub(r"<(script|style|noscript)[^>]*>.*?</\1>", " ", html, flags=re.S | re.I)
        text = _strip_tags(html)
        text = re.sub(r"\s{2,}", "\n", text).strip()
        return text[:4000] if len(text) >= 200 else ""
    except Exception:
        return ""


_STORY_FETCH_HOSTS = ("zhihu.com", "zhuanlan.zhihu.com", "mp.weixin.qq.com", "sohu.com",
                      "163.com", "jianshu.com", "douban.com", "bilibili.com",
                      "baijiahao.baidu.com", "toutiao.com", "csdn.net", "smth.edu.cn")
_STORY_BLOCK_HOSTS = ("so.com", "baike.so.com", "baike.baidu.com", "zhihu.com/topic")


def platform_from_url(url: str) -> str:
    """P1.5 来源平台标注：按 URL 推导中文平台名，不写死「知乎用户」。"""
    u = (url or "").lower()
    table = [
        ("zhihu.com", "知乎"), ("zhuanlan.zhihu", "知乎"),
        ("tieba.baidu.com", "贴吧"), ("weibo.com", "微博"), ("weibo.cn", "微博"),
        ("bilibili.com", "B站"), ("xiaohongshu.com", "小红书"),
        ("douyin.com", "抖音"), ("mp.weixin.qq.com", "微信公众号"),
        ("bbs.", "论坛"), ("sohu.com", "搜狐"), ("163.com", "网易"),
        ("toutiao.com", "今日头条"), ("jianshu.com", "简书"),
    ]
    for host, name in table:
        if host in u:
            return name
    m = re.sub(r"^https?://(?:www\.)?([^/:]+).*$", r"\1", url or "")
    return (m or "网络")[:20]


def zhihu_search(topic: str, timeout: float = 15) -> list:
    """P2.1 知乎优先搜索：site:zhihu.com 限定查询（360 主源 + Bing RSS 兜底）。

    说明（2026-11-15）：查过 SkillHub 等技能源，无官方 zhihu-cli 能力可接入，
    故不伪造知乎内部 API。知乎正文常带登录墙，这里只返回搜索摘要级结果
    （title/url/snippet），由 find_story_online 决定「抓全文」还是「只用摘要」。
    """
    q = (topic or "").strip()[:80]
    if not q:
        return []
    results = _search_so360("site:zhihu.com " + q + " 经历", timeout)
    if not results:
        results = _search_bing_rss("site:zhihu.com " + q, timeout)
    out = []
    for r in results:
        u = (r.get("url") or "")
        if "zhihu.com" in u and not any(b in u for b in ("zhihu.com/topic", "zhihu.com/tag")):
            r["platform"] = "知乎"
            out.append(r)
    return out


def find_story_online(topic: str, timeout: float = 30) -> dict | None:
    """按话题联网搜一条真实经历帖（陪伴对话的 find_story 工具 / 主动分享共用）。

    P4 时延版：全程预算约 12 秒——搜索两段各 ≤6s；前 3 个候选**并发**抓正文
    （ThreadPoolExecutor，单页 ≤6s）；蒸馏走 STORY_VERIFY_SLOT（deepseek-chat，
    便宜且快，≤8s）。本地不预存故事库，搜到什么讲什么；
    原文由上层缓存进 story_posts，卡片与应用内共读才有内容。
    失败返回 None，由上层降级（缓存/跳过）。
    """
    import json as _json
    from concurrent.futures import ThreadPoolExecutor
    q = (topic or "").strip()[:80]
    if not q:
        return None
    # 赛事知乎开放平台 API 优先（fail-open）：没配 Key/额度耗尽自动降级 site: 限定搜索
    results = None
    try:
        import zhihu_api
        api_results = zhihu_api.search(q + " 经历", 6)
        if api_results:                       # 官方源命中即走
            results = [r for r in api_results
                       if not any(b in r["url"].lower() for b in ("zhihu.com/topic", "zhihu.com/tag"))]
        if not results:
            api_web = zhihu_api.web_search(q + " 经历", 5)   # 全网搜索兜底
            if api_web:
                results = api_web
    except Exception:
        log.exception("zhihu api layer failed, fallback to scraping")
    if not results:
        # P2.2 知乎优先（爬取链路）：先 site:zhihu.com 专搜，命中即走知乎；没有再退 360 通用/Bing
        zhihu_results = zhihu_search(q, 6)
        if zhihu_results:
            results = zhihu_results
        else:
            results = _search_so360(q + " 经历", 6) or _search_bing_rss(q + " 经历", 6)
    if not results:
        return None

    # 偏好能服务端渲染正文的站点；跳过搜索跳转页/百科/话题聚合页
    def _rank(r):
        u = (r.get("url") or "").lower()
        return 0 if any(h in u for h in _STORY_FETCH_HOSTS) else 1

    candidates = [r for r in sorted(results, key=_rank)[:3]
                  if r.get("url") and not any(h in (r.get("url") or "").lower() for h in _STORY_BLOCK_HOSTS)]
    if not candidates:
        return None
    # url → 原候选（保留 API 返回的真实 author / platform，落库时不再写死「知乎用户」）
    _by_url = {(r.get("url") or ""): r for r in candidates}

    def _grab(r):
        """P4 并发抓取：官方搜索已带全文时直接用（不登录、不爬）；否则抓页，失败用搜索摘要降级。"""
        url = r.get("url") or ""
        content = (r.get("content") or "").strip()
        if content and len(content) >= 200:
            return url, content
        try:
            content = fetch_page_text(url, timeout=6)
        except Exception:
            content = ""
        if not content:
            sn = (r.get("snippet") or "").strip()
            if r.get("platform") == "知乎" and len(sn) >= 30:
                content = (r.get("title") or "") + "。" + sn
        return url, content

    # P4.1 前 3 候选并发抓取：总耗时 ≈ 最慢一个（≤6s），而非串行 3×6s
    grabbed = []
    with ThreadPoolExecutor(max_workers=3) as pool:
        for url, content in pool.map(_grab, candidates):
            if content:
                grabbed.append((url, content))
    if not grabbed:
        return None

    # LLM 蒸馏（P1.2 七行版）：从原文提炼可讲的内容 + 结局锁 + 事实清单 + 原文摘录
    dmsg = [
        {"role": "system", "content":
            "你是故事编辑。从下面的网页原文里提炼一个真实经历故事，严格只输出 7 行，格式：\n"
            "标题：（≤30字，概括这篇帖子）\n"
            "经历：（≤120字，主人公的真实经历，只写原文里真实出现的信息，禁止添加原文没有的人名/数字/情节）\n"
            "结局：（≤40字，原文的真实结局，逐字尊重原文，绝不美化或改写）\n"
            "事实：（用|分隔的3~6个原文客观事实，如「二战|跨考计算机|每天学10小时」，只写原文有的）\n"
            "情绪：（≤12字，如「励志」「幽默」「暖心」「扎心但真实」）\n"
            "金句：（≤40字，原文里最打动人的一句话，尽量原文照抄；没有就写「无」）\n"
            "摘录：（≤80字，原文里最能代表故事的一段话，逐字摘抄不做改写）"},
    ]
    for url, content in grabbed:
        dmsg_u = dmsg + [{"role": "user", "content": content[:2500]}]
        try:
            # P4.2 蒸馏换 STORY_VERIFY_SLOT（deepseek-chat）：比 COMPANION 主槽快且省
            dist = chat_text(dmsg_u, temperature=0.2, slot=STORY_VERIFY_SLOT, timeout=8)
        except Exception:
            continue
        if not dist:
            continue
        fields = {}
        for line in dist.splitlines():
            for key, tag in (("title", "标题"), ("summary", "经历"), ("outcome", "结局"),
                             ("facts", "事实"), ("emotion", "情绪"), ("quote", "金句"), ("evidence", "摘录")):
                if line.strip().startswith(tag) and ("：" in line or ":" in line):
                    val = line.split("：", 1)[1] if "：" in line else line.split(":", 1)[1]
                    fields[key] = val.strip().strip("「」\"'")
        summary = fields.get("summary") or ""
        if len(summary) < 15:
            continue
        # P4 护栏：科普/攻略页蒸馏出的「未出现主人公」类摘要不入库（连响应体都不要）
        if "未出现" in summary or "没有具体" in summary or "非故事" in summary:
            continue
        src = _by_url.get(url, {})
        api_platform = (src.get("platform") or "").strip()
        api_author = (src.get("author") or "").strip()
        return {
            "title": (fields.get("title") or candidates[0].get("title") or "一篇真实经历帖")[:60],
            "url": url,
            "site": re.sub(r"^https?://(?:www\.)?([^/]+).*$", r"\1", url)[:40],
            # 优先用搜索源返回的真实平台名；没有再按 URL 反推（P1.5：绝不写死「知乎用户」）
            "platform": (api_platform or platform_from_url(url))[:20],
            "author": api_author[:40],                              # 真实作者，抓不到为空
            "summary": summary[:160],
            "outcome": (fields.get("outcome") or "")[:80],          # P1.2 结局锁
            "facts": (fields.get("facts") or "")[:300],             # P1.2 事实清单
            "evidence": (fields.get("evidence") or "")[:200],       # P1.2 原文摘录
            "emotion": (fields.get("emotion") or "真实")[:12],
            "quote": (fields.get("quote") if fields.get("quote") and fields.get("quote") != "无" else "")[:60],
            "content": content,
            "author_avatar": (src.get("author_avatar") or "")[:300],
            "vote_count": int(src.get("vote_count") or 0),
            "comment_count": int(src.get("comment_count") or 0),
            "comments": src.get("comments") or [],
        }
    return None


def transcribe_audio(audio_b64: str, fmt: str = "wav", timeout: float = 45) -> str:
    """语音转文字：支持 OpenAI/硅基流动 Whisper 接口（ASR_PROVIDER=openai）或方舟 input_audio。

    audio_b64 为原始音频字节的 base64（浏览器端录好并编码）。
    无任何 Key（MOCK）时返回占位文本，方便本地联调。
    """
    if MOCK:
        return "（语音转写示例）我今天看到一条挺有意思的热榜"
    cache_key = ("asr", ASR_PROVIDER, ARK_ASR_API_KEY, ASR_BASE_URL, timeout)
    if cache_key not in _clients:
        _clients[cache_key] = OpenAI(
            api_key=ARK_ASR_API_KEY, base_url=ASR_BASE_URL, timeout=timeout, max_retries=0,
        )
    if ASR_PROVIDER in ("openai", "whisper", "siliconflow"):
        import base64, io
        raw_bytes = base64.b64decode(audio_b64)
        buf = io.BytesIO(raw_bytes)
        buf.name = f"voice.{fmt or 'wav'}"
        res = _clients[cache_key].audio.transcriptions.create(model=ASR_MODEL, file=buf)
        return (getattr(res, "text", None) or "").strip()
    resp = _clients[cache_key].chat.completions.create(
        model=ASR_MODEL,
        messages=[{
            "role": "user",
            "content": [
                {"type": "text", "text": "请把这段音频里的语音转成文字，只输出转写内容，不要任何解释；若没有可识别的语音则输出空字符串"},
                {"type": "input_audio", "input_audio": {"data": audio_b64, "format": fmt}},
            ],
        }],
        temperature=0,
    )
    return (resp.choices[0].message.content or "").strip()


# ---------------------------------------------------------------- JSON 修复

_FENCE_RE = re.compile(r"^```[a-zA-Z]*\s*|\s*```$", re.M)
_BARE_BACKSLASH_RE = re.compile(r'(?<!\\)\\(?![\\"/bfnrtu])')

# \f \b \t \n \r \u 在 JSON 里是合法转义，模型输出「裸 LaTeX」时会被静默吃掉
# （\frac → 换页符+"rac"、\theta → 制表符+"heta"、\underbrace → 整包解析失败）。
# 所以当这些字母后面跟的是「已知 LaTeX 命令」时，仍要把反斜杠双写。
_LATEX_CMD_AFTER = (
    "frac|forall|fbox|flat|frown|fcolorbox|"
    "beta|begin|bmatrix|bmod|bar|bigcup|bigcap|bigoplus|bigotimes|bigvee|bigwedge|"
    "boxed|bullet|binom|boldsymbol|bigg|Bigg|"
    "theta|tan|tau|times|to|top|text|textbf|textit|tfrac|tbinom|triangle|tilde|"
    "therefore|thinspace|"
    "nu|nabla|ne|neq|not|nleq|ngeq|nto|nparallel|nmid|nleftarrow|nrightarrow|"
    "rho|rightarrow|rangle|rfloor|rceil|rVert|rbrace|roman|rm|"
    "underbrace|underline|uparrow|updownarrow|union|uplus|upsilon"
)
_LATEX_BACKSLASH_RE = re.compile(r'(?<!\\)\\(?=(?:' + _LATEX_CMD_AFTER + r'))')

# 已被吃掉的残骸还原（存量数据兜底）：
#   \x08→\b、\x0c→\f、\x0d→\r 在正文里没有正当用途，直接还原；
#   \x09(制表符) / \x0a(换行) 有正当用途，只在后面跟着「命令名的剩余部分」时才还原
#   （\theta 被吃掉后是 制表符+"heta"，所以要匹配 heta 而不是 theta）
_CMD_TAILS_T = "heta|an|au|imes|o |op|ext|rac|binom|riangle|ilde|herefore|hinspace"
_CMD_TAILS_N = "abla|eq|ot|leq|geq|parallel|mid|leftarrow|rightarrow"
_CTRL_RESTORE_RE = re.compile(
    r'[\x08\x0c\x0d]|\t(?=(?:' + _CMD_TAILS_T + r'))|\n(?=(?:' + _CMD_TAILS_N + r'))'
)
_CTRL_MAP = {'\x08': '\\b', '\x0c': '\\f', '\x0d': '\\r', '\t': '\\t', '\n': '\\n'}


def _restore_control_chars(value):
    """把被 JSON 误当转义字符吃掉的 LaTeX 反斜杠还原（无损：控制字符在正文中不会自然出现）。"""
    if isinstance(value, str):
        if not any(c in value for c in ('\x08', '\x0c', '\x0d', '\t')):
            return value
        return _CTRL_RESTORE_RE.sub(lambda m: _CTRL_MAP.get(m.group(0), m.group(0)), value)
    if isinstance(value, dict):
        return {k: _restore_control_chars(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_restore_control_chars(v) for v in value]
    return value


def _repair_json(text: str) -> str:
    """去掉 markdown 围栏，并保护 JSON 里的 LaTeX 反斜杠（裸反斜杠补成双反斜杠）。"""
    text = _FENCE_RE.sub("", text.strip()).strip()
    # 必须先修「会被 json 当合法转义吃掉」的 LaTeX 命令，否则 json.loads 会成功但内容已损坏
    text = _LATEX_BACKSLASH_RE.sub(r"\\\\", text)
    # 其余裸反斜杠同样补成双反斜杠（\\" \\/ 等真正的转义保持不动）
    return _BARE_BACKSLASH_RE.sub(r"\\\\", text)


def extract_json(text: str) -> dict:
    """模型输出 → dict。**先试修复版**（否则 json.loads 会在吃到 \\t \\n 等转义后「成功」返回已损坏的内容），
    再退回原文；成功后统一还原被吃掉的反斜杠。"""
    candidates = [_repair_json(text), text.strip()]
    for cand in candidates:
        m = re.search(r"\{.*\}", cand, re.S)
        if not m:
            continue
        for body in (m.group(0), _repair_json(m.group(0))):
            try:
                data = json.loads(body)
                if isinstance(data, dict):
                    return _restore_control_chars(data)
            except Exception:
                continue
    raise ValueError(f"模型返回 JSON 解析失败: {text[:200]}")


# ---------------------------------------------------------------- Mock
def _mock_pieces(text: str, size: int = 14):
    """把 Mock 文本切成小片，模拟流式输出。"""
    for i in range(0, len(text), size):
        yield text[i:i + size]


# ---------------------------------------------------------------- 流式

def _stream_iter(messages, temperature: float, slot: dict, timeout: float):
    """单次流式调用，逐片 yield 正文（思维链字段 reasoning_content 不输出）。"""
    provider = slot["provider"]
    if provider == "zhihu":
        yield from zhihu_llm.chat_stream(messages, model=slot["model"], timeout=timeout)
        return
    kwargs = {"model": slot["model"], "messages": messages, "temperature": _slot_temperature(slot, temperature), "stream": True}
    if provider == "ark":
        kwargs["extra_body"] = {"thinking": {"type": "enabled" if slot["thinking"] else "disabled"},
                                "enable_thinking": bool(slot["thinking"])}
    stream = _get_client(provider, timeout).chat.completions.create(**kwargs)
    for ch in stream:
        if not getattr(ch, "choices", None):
            continue
        delta = ch.choices[0].delta
        piece = getattr(delta, "content", None)
        if piece:
            yield piece


def _stream_chat(messages, temperature: float, slot: dict, timeout: float, allow_fallback: bool = True,
                 fallback_slot: dict | None = None):
    """流式输出：首个字之前失败可降级到兜底槽；已出字后失败只能抛错。"""
    started = False
    try:
        for piece in _stream_iter(messages, temperature, slot, timeout):
            started = True
            yield piece
        return
    except Exception as first_err:
        if started or not allow_fallback or not fallback_slot or fallback_slot == slot:
            raise
        last_err: Exception = first_err
        try:
            log.warning("stream fallback: %s -> %s", slot.get("model"), fallback_slot.get("model"))
            for piece in _stream_iter(messages, temperature, fallback_slot, timeout):
                yield piece
            return
        except Exception as e:
            last_err = e
        raise last_err


# ---------------------------------------------------------------- AI 对话（批次2）


_MOCK_COMPANION = """我在呢～（当前未配置模型 Key，走的是内置 Mock）
今天想聊点什么？热榜里的事、最近看到的说法，或者随便唠两句都行。
"""


def companion_stream(messages: list):
    """AI 伴学闲聊：流式版本。与一次性版本同槽位同温度，生成器 yield 文本片。"""
    if MOCK:
        yield from _mock_pieces(_MOCK_COMPANION)
        return
    yield from _stream_chat(messages, temperature=0.8, slot=COMPANION_SLOT, timeout=90,
                            fallback_slot=COMPANION_FALLBACK_SLOT)
