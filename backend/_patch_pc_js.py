# -*- coding: utf-8 -*-
from pathlib import Path

p = Path(r'E:\tongzhou\backend\static\pc\pc.js')
s = p.read_text(encoding='utf-8')
s = s.replace("var API = ''", "var API = window.TZ_BASE || ''")
s = s.replace("location.href = '/pc/'", "location.href = './'")
s = s.replace("return '/pc/?' + q.toString()", "return './?' + q.toString()")
s = s.replace("var path = location.pathname.replace(/\\/$/, '')", "var base = window.TZ_BASE || ''; var path = location.pathname.replace(base, '').replace(/\\/$/, '')")
p.write_text(s, encoding='utf-8')
print('pc.js patched')
print('\n'.join([l for l in s.splitlines() if 'API' in l or 'location.href' in l or 'var path' in l]))
