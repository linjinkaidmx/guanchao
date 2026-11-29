# -*- coding: utf-8 -*-
from pathlib import Path

p = Path(r'E:\tongzhou\backend\static\pc\index.html')
s = p.read_text(encoding='utf-8')
s = s.replace("history.replaceState(null, '', '#' + kind)", "history.replaceState(null, '', location.pathname + '#' + kind)")
p.write_text(s, encoding='utf-8')
print('hash path fixed')

p = Path(r'E:\tongzhou\backend\static\pc\pc.css')
s = p.read_text(encoding='utf-8')
if 'body.embed .pc-side' not in s:
    s += """

/* 同一网址内的嵌入视图：隐藏外壳，只露出功能页本身 */
body.embed .pc-side,body.embed .pc-rail{display:none!important;}
body.embed .pc-app{grid-template-columns:1fr!important;}
body.embed.pc-me-mode .topbar{display:none!important;}
body.embed.pc-me-mode .body{padding-top:18px!important;}
"""
p.write_text(s, encoding='utf-8')
print('embed css added')
