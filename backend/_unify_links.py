# -*- coding: utf-8 -*-
from pathlib import Path

p = Path(r'E:\tongzhou\backend\static\pc\index.html')
s = p.read_text(encoding='utf-8')
s = s.replace('<a class="pc-nav-item active" href="#" onclick="location.href=window.TZ_HOME;return false">对话</a>',
              '<a class="pc-nav-item active" data-view="chat" href="#" onclick="location.href=window.TZ_HOME;return false">对话</a>')
s = s.replace('<a class="pc-nav-item" href="#hot">热榜</a>',
              '<a class="pc-nav-item" data-view="hot" href="#" onclick="openTzView(\'hot\');return false">热榜</a>')
s = s.replace('<a class="pc-nav-item" href="#me">我的</a>',
              '<a class="pc-nav-item" data-view="me" href="#" onclick="openTzView(\'me\');return false">我的</a>')
s = s.replace('<a href="#hot">全部</a>',
              '<a href="#" onclick="openTzView(\'hot\');return false">全部</a>')
s = s.replace('<a href="#hot">去热榜挑一条 ›</a>',
              '<a href="#" onclick="openTzView(\'hot\');return false">去热榜挑一条 ›</a>')
old_nav = """    document.querySelectorAll('.pc-nav-item').forEach(function(a){
      var href = a.getAttribute('href') || '';
      a.classList.toggle('active', kind ? href === '#' + kind : href !== '#hot' && href !== '#me');
    });"""
new_nav = """    document.querySelectorAll('.pc-nav-item[data-view]').forEach(function(a){
      a.classList.toggle('active', (a.getAttribute('data-view') || '') === (kind || 'chat'));
    });"""
assert old_nav in s
s = s.replace(old_nav, new_nav, 1)
s = s.replace("navActive('');", "navActive('chat');", 1)
p.write_text(s, encoding='utf-8')
print('index links fixed')

p = Path(r'E:\tongzhou\backend\static\pc\pc.js')
s = p.read_text(encoding='utf-8')
old = """  try {
    var base = window.TZ_BASE || ''; var path = location.pathname.replace(base, '').replace(/\\/$/, '')
    document.querySelectorAll('.pc-nav-item').forEach(function (a) {
      var href = a.getAttribute('href') || ''
      var key = href.replace(/\\/$/, '')
      a.classList.toggle('active', (key === '/pc' && path === '/pc') || (key !== '/pc' && path.indexOf(key) === 0))
    })
  } catch (e) {}
"""
if old in s:
    s = s.replace(old, "", 1)
p.write_text(s, encoding='utf-8')
print('pc.js nav block removed')
