# -*- coding: utf-8 -*-
from pathlib import Path
import re

root = Path(r'E:\tongzhou\backend\static')
m = root / 'm'
pc = root / 'pc'
pc.mkdir(exist_ok=True)

LEFT = '''<aside class="pc-side">
  <div class="pc-brand">
    <div class="pc-logo">同</div>
    <div class="pc-brand-copy"><b>观潮</b><span>刘看山陪你读</span></div>
  </div>
  <button class="pc-new" id="pcNewChat" type="button">＋ 新对话</button>
  <nav class="pc-nav">
    <a class="pc-nav-item active" href="/pc/">对话</a>
    <a class="pc-nav-item" href="/pc/hot">热榜</a>
    <a class="pc-nav-item" href="/pc/me">我的</a>
  </nav>
  <div class="pc-side-label">最近对话</div>
  <div class="pc-sessions" id="pcSessions"><div class="pc-skeleton">正在读取…</div></div>
  <div class="pc-side-foot">一件事，三种说法，原帖可查。</div>
</aside>'''

RIGHT = '''<aside class="pc-rail">
  <div class="pc-rail-head"><div><b>今日热榜</b><span>实时，不囤历史</span></div><a href="/pc/hot">全部</a></div>
  <div class="pc-hot" id="pcHot"><div class="pc-skeleton">正在取热榜…</div></div>
  <div class="pc-rail-card">
    <b>怎么看一条热榜</b>
    <p>点一条，看山先问你动机，再决定是讲背景、找不同说法，还是陪你聊自己的看法。</p>
    <a href="/pc/hot">去热榜挑一条 ›</a>
  </div>
  <div class="pc-rail-foot">热榜来自知乎公开实时榜；摘要为公开摘要，原帖可点回。</div>
</aside>'''

def prep(src: Path, dst: Path, body_class: str, is_me: bool = False):
    html = src.read_text(encoding='utf-8')
    html = html.replace('<head>', '<head>\n<base href="/m/">', 1)
    html = html.replace('</head>', '<link rel="stylesheet" href="/pc/pc.css">\n</head>', 1)
    html = re.sub(r'<body[^>]*>', f'<body class="{body_class}">', html, count=1)
    html = html.replace('<div class="phone">', f'<div class="pc-app">\n{LEFT}\n<div class="phone">', 1)
    if is_me:
        marker = '  </div>\n\n  <!-- 站内知乎阅读器'
        html = html.replace(marker, f'  </div>\n{RIGHT}\n</div>\n\n  <!-- 站内知乎阅读器', 1)
    else:
        marker = '  </div>\n\n  <script src="kanshan-pet-v4.js'
        html = html.replace(marker, f'  </div>\n{RIGHT}\n</div>\n\n  <script src="kanshan-pet-v4.js', 1)
    html = html.replace("location.href='/m/hot'", "location.href='/pc/hot'")
    html = html.replace("location.href='/m/me?v=20261116n'", "location.href='/pc/me'")
    html = html.replace("location.href='/m/'", "location.href='/pc/'")
    html = html.replace('<title>刘看山</title>', '<title>观潮 · 刘看山</title>')
    html = html.replace('<title>我的</title>', '<title>我的 · 观潮</title>')
    dst.write_text(html, encoding='utf-8')
    print('wrote', dst, len(html), 'pc-app', html.count('pc-app'), 'right', html.count('pc-rail'))

prep(m / 'index.html', pc / 'index.html', 'pc-mode')
prep(m / 'me.html', pc / 'me.html', 'pc-mode pc-me-mode', True)
