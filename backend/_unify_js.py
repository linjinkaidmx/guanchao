# -*- coding: utf-8 -*-
from pathlib import Path

p = Path(r'E:\tongzhou\backend\static\pc\pc.js')
s = p.read_text(encoding='utf-8')
s = s.replace("location.href = './'", "location.href = window.TZ_HOME || './'")
s = s.replace("return './?' + q.toString()", "return (window.TZ_HOME || './') + '?' + q.toString()")
p.write_text(s, encoding='utf-8')
print('pc.js')
print('\n'.join(l for l in s.splitlines() if 'TZ_HOME' in l))

# story reader home should return to unified entry
p = Path(r'E:\tongzhou\backend\static\pc\story-reader.js')
s = p.read_text(encoding='utf-8')
old = "var baseUrl = window.TZ_BASE || ''; var home = location.pathname.indexOf('/pc') >= 0 ? baseUrl + '/pc/' : baseUrl + '/m/';"
new = "var baseUrl = window.TZ_BASE || ''; var home = window.TZ_HOME || (location.pathname.indexOf('/pc') >= 0 ? baseUrl + '/pc/' : baseUrl + '/m/');"
if old in s:
    s = s.replace(old, new, 1)
p.write_text(s, encoding='utf-8')
print('story-reader', 'TZ_HOME' in s)
