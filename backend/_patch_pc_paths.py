# -*- coding: utf-8 -*-
from pathlib import Path

pc = Path(r'E:\tongzhou\backend\static\pc')
files = [pc / 'index.html', pc / 'me.html', pc / 'hot.html']
base_script = '<script>window.TZ_BASE=(location.pathname.indexOf(\'/tongzhou\')===0?\'/tongzhou\':\'\');</script>\n'

for p in files:
    s = p.read_text(encoding='utf-8')
    s = s.replace('<base href="/m/">\n', '')
    if 'window.TZ_BASE' not in s:
        s = s.replace('<head>', '<head>\n' + base_script, 1)
    s = s.replace('href="/pc/"', 'href="./"')
    s = s.replace('href="/pc/hot"', 'href="hot"')
    s = s.replace('href="/pc/me"', 'href="me"')
    s = s.replace('href="/pc/pc.css"', 'href="pc.css"')
    s = s.replace('src="/pc/pc.js"', 'src="pc.js"')
    s = s.replace("location.href='/pc/hot'", "location.href='hot'")
    s = s.replace("location.href='/pc/me?v=20261116n'", "location.href='me'")
    s = s.replace("location.href='/pc/me'", "location.href='me'")
    s = s.replace("location.href='/pc/'", "location.href='./'")
    s = s.replace("location.href='/pc/?'", "location.href='./?'")
    s = s.replace("var API=''", "var API=window.TZ_BASE||''")
    p.write_text(s, encoding='utf-8')
    print('patched', p)
