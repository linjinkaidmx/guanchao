# -*- coding: utf-8 -*-
from pathlib import Path
import re

m = Path(r'E:\tongzhou\backend\static\m')
pc = Path(r'E:\tongzhou\backend\static\pc')

BASE = '<script>window.TZ_BASE=(location.pathname.indexOf(\'/tongzhou\')===0?\'/tongzhou\':\'\');</script>\n'

# ---------- shared JS ----------
for d in (m, pc):
    p = d / 'chat.js'
    s = p.read_text(encoding='utf-8')
    s = s.replace("var API = ''", "var API = window.TZ_BASE || ''")
    s = s.replace("location.href = '/m/post.html?id='", "location.href = (window.TZ_BASE||'') + '/m/post.html?id='")
    p.write_text(s, encoding='utf-8')

    p = d / 'me.js'
    s = p.read_text(encoding='utf-8')
    if 'var API = window.TZ_BASE' not in s:
        s = s.replace("var LS_USER = 'zhiyi_account_user'", "var LS_USER = 'zhiyi_account_user'\n  var API = window.TZ_BASE || ''")
    s = s.replace("fetch('/api/", "fetch(API + '/api/")
    s = s.replace("location.href = '/api/auth/zhihu/login'", "location.href = API + '/api/auth/zhihu/login'")
    s = s.replace("history.replaceState({}, document.title, '/m/me')", "history.replaceState({}, document.title, location.pathname)")
    s = s.replace("return q.length ? '/m/post.html?'", "return q.length ? (window.TZ_BASE||'') + '/m/post.html?'")
    s = s.replace("var reader = pid ? '/m/post.html?id='", "var reader = pid ? (window.TZ_BASE||'') + '/m/post.html?id='")
    p.write_text(s, encoding='utf-8')

    p = d / 'story-reader.js'
    s = p.read_text(encoding='utf-8')
    s = s.replace("fetch('/api/", "fetch((window.TZ_BASE||'') + '/api/")
    s = s.replace("var home = location.pathname.indexOf('/pc') === 0 ? '/pc/' : '/m/';", "var baseUrl = window.TZ_BASE || ''; var home = location.pathname.indexOf('/pc') >= 0 ? baseUrl + '/pc/' : baseUrl + '/m/';")
    p.write_text(s, encoding='utf-8')

    p = d / 'post.js'
    s = p.read_text(encoding='utf-8')
    s = s.replace("fetch('/api/", "fetch((window.TZ_BASE||'') + '/api/")
    s = s.replace("location.href = '/m/'", "location.href = './'")
    s = s.replace("location.href='/m/'", "location.href='./'")
    p.write_text(s, encoding='utf-8')

    p = d / 'onboard.js'
    s = p.read_text(encoding='utf-8')
    s = s.replace("return fetch(url, {", "return fetch((window.TZ_BASE||'') + url, {")
    p.write_text(s, encoding='utf-8')

# ---------- mobile HTML subpath navigation ----------
p = m / 'index.html'
s = p.read_text(encoding='utf-8')
if 'window.TZ_BASE' not in s:
    s = s.replace('<head>', '<head>\n' + BASE, 1)
s = s.replace("location.href='/m/hot'", "location.href='hot'")
s = s.replace("location.href='/m/me?v=20261116n'", "location.href='me'")
p.write_text(s, encoding='utf-8')

p = m / 'hot.html'
s = p.read_text(encoding='utf-8')
if 'window.TZ_BASE' not in s:
    s = s.replace('<head>', '<head>\n' + BASE, 1)
s = s.replace("var API = ''", "var API = window.TZ_BASE||''")
s = s.replace("location.href = '/m/?' + q.toString()", "location.href = './?' + q.toString()")
p.write_text(s, encoding='utf-8')

p = m / 'me.html'
s = p.read_text(encoding='utf-8')
if 'window.TZ_BASE' not in s:
    s = s.replace('<head>', '<head>\n' + BASE, 1)
s = s.replace("location.href='/m/'", "location.href='./'")
p.write_text(s, encoding='utf-8')

p = m / 'post.html'
s = p.read_text(encoding='utf-8')
if 'window.TZ_BASE' not in s:
    s = s.replace('<head>', '<head>\n' + BASE, 1)
p.write_text(s, encoding='utf-8')

print('shared patches done')
for name in ('chat.js','me.js','story-reader.js','post.js','onboard.js'):
    s=(m/name).read_text(encoding='utf-8')
    print(name, 'TZ_BASE' in s, s.count("fetch('/api/"), s.count("fetch((window.TZ_BASE"))
