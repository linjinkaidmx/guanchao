# -*- coding: utf-8 -*-
from pathlib import Path

p = Path(r'E:\tongzhou\backend\static\pc\index.html')
s = p.read_text(encoding='utf-8')
s = s.replace('''    navActive(kind);
    try { if(location.hash !== '#' + kind) history.replaceState(null, '', location.pathname + '#' + kind); } catch(e) {}''',
'''    navActive(kind);
    // 同一网址：只有页面内视图切换，不改地址栏
    try { if(location.hash) history.replaceState(null, '', location.pathname + location.search); } catch(e) {}''')
s = s.replace('''    navActive('chat');
    try { if(location.hash) history.replaceState(null, '', location.pathname + location.search); } catch(e) {}''',
'''    navActive('chat');
    try { if(location.hash) history.replaceState(null, '', location.pathname + location.search); } catch(e) {}''')
# avoid href="#" appending hash if any handler fails
s = s.replace('<a class="pc-nav-item active" data-view="chat" href="#"',
              '<a class="pc-nav-item active" data-view="chat" href="javascript:void(0)"')
s = s.replace('<a class="pc-nav-item" data-view="hot" href="#"',
              '<a class="pc-nav-item" data-view="hot" href="javascript:void(0)"')
s = s.replace('<a class="pc-nav-item" data-view="me" href="#"',
              '<a class="pc-nav-item" data-view="me" href="javascript:void(0)"')
s = s.replace('<a href="#" onclick="openTzView(\'hot\');return false">全部</a>',
              '<a href="javascript:void(0)" onclick="openTzView(\'hot\');return false">全部</a>')
s = s.replace('<a href="#" onclick="openTzView(\'hot\');return false">去热榜挑一条 ›</a>',
              '<a href="javascript:void(0)" onclick="openTzView(\'hot\');return false">去热榜挑一条 ›</a>')
p.write_text(s, encoding='utf-8')
print('no hash url')
