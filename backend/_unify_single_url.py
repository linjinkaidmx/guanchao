# -*- coding: utf-8 -*-
from pathlib import Path

pc = Path(r'E:\tongzhou\backend\static\pc')
idx = pc / 'index.html'
s = idx.read_text(encoding='utf-8')

# 1) single-page base + home
old = "<script>window.TZ_BASE=(location.pathname.indexOf('/tongzhou')===0?'/tongzhou':'');</script>"
new = """<script>
window.TZ_BASE=(location.pathname.indexOf('/tongzhou')===0?'/tongzhou':'');
window.TZ_HOME=window.TZ_BASE ? window.TZ_BASE+'/' : '/pc/';
document.write('<base href="'+(window.TZ_BASE||'')+'/pc/">');
</script>"""
assert old in s
s = s.replace(old, new, 1)

# 2) overlay CSS before </head>
css = """
<style>
.tz-view{position:fixed;inset:0;z-index:95;display:none;flex-direction:column;background:var(--pc-bg,#f4f3ef);}
.tz-view.open{display:flex;}
.tz-view-head{flex:0 0 auto;height:52px;display:flex;align-items:center;justify-content:space-between;padding:0 16px;border-bottom:1px solid rgba(0,0,0,.07);background:rgba(251,250,247,.96);}
.tz-view-back{border:none;background:transparent;color:var(--pc-ink,#252523);font-family:inherit;font-size:14px;cursor:pointer;padding:8px 0;min-width:70px;text-align:left;}
.tz-view-title{font-size:15px;font-weight:600;color:var(--pc-ink,#252523);}
.tz-view-spacer{min-width:70px;}
.tz-view iframe{flex:1;width:100%;border:0;background:#fff;}
body.tz-view-open{overflow:hidden!important;}
@media (min-width:900px){
  .tz-view{inset:22px 36px;border-radius:18px;overflow:hidden;box-shadow:0 18px 60px rgba(20,20,20,.18);}
}
@media (max-width:720px){
  .tz-view{inset:0;}
  .tz-view-head{height:50px;padding-top:env(safe-area-inset-top);}
}
body.embed .pc-side,body.embed .pc-rail{display:none!important;}
body.embed .pc-app{grid-template-columns:1fr!important;}
body.embed.pc-me-mode .topbar{display:none!important;}
body.embed.pc-me-mode .body{padding-top:18px!important;}
</style>
"""
assert '</head>' in s
s = s.replace('</head>', css + '</head>', 1)

# 3) left nav links
s = s.replace('<a class="pc-nav-item active" href="./">对话</a>',
              '<a class="pc-nav-item active" href="#" onclick="location.href=window.TZ_HOME;return false">对话</a>')
s = s.replace('<a class="pc-nav-item" href="hot">热榜</a>',
              '<a class="pc-nav-item" href="#hot">热榜</a>')
s = s.replace('<a class="pc-nav-item" href="me">我的</a>',
              '<a class="pc-nav-item" href="#me">我的</a>')

# 4) rail links
s = s.replace('<a href="hot">全部</a>', '<a href="#hot">全部</a>')
s = s.replace('<a href="hot">去热榜挑一条 ›</a>', '<a href="#hot">去热榜挑一条 ›</a>')

# 5) menu buttons
s = s.replace('<button class="menu-item" onclick="location.href=\'hot\'"><span>热榜</span>',
              '<button class="menu-item" onclick="openTzView(\'hot\')"><span>热榜</span>')
s = s.replace('<button class="menu-item" onclick="location.href=\'me\'"><span>我的</span>',
              '<button class="menu-item" onclick="openTzView(\'me\')"><span>我的</span>')

# 6) overlay markup before scripts
overlay = """
<!-- 同一网址内的热榜 / 我的视图 -->
<div class="tz-view" id="tzView" aria-hidden="true">
  <div class="tz-view-head">
    <button class="tz-view-back" id="tzViewClose" type="button">‹ 返回</button>
    <div class="tz-view-title" id="tzViewTitle">热榜</div>
    <div class="tz-view-spacer"></div>
  </div>
  <iframe id="tzViewFrame" title="观潮功能页"></iframe>
</div>
"""
needle = '  <script src="kanshan-pet-v4.js?v=20261117m"></script>'
assert needle in s
s = s.replace(needle, overlay + '\n' + needle, 1)

# 7) single-page view controller
ctrl = """
<script>
(function(){
  var view = document.getElementById('tzView');
  var frame = document.getElementById('tzViewFrame');
  var title = document.getElementById('tzViewTitle');
  function navActive(kind){
    document.querySelectorAll('.pc-nav-item').forEach(function(a){
      var href = a.getAttribute('href') || '';
      a.classList.toggle('active', kind ? href === '#' + kind : href !== '#hot' && href !== '#me');
    });
  }
  function openTzView(kind){
    if(kind !== 'hot' && kind !== 'me') return;
    var menu = document.getElementById('menuPop');
    if(menu) menu.classList.remove('open');
    var mask = document.getElementById('menuMask');
    if(mask) mask.classList.remove('open');
    title.textContent = kind === 'hot' ? '实时热榜' : '我的';
    frame.src = (window.TZ_BASE||'') + '/view/' + kind + '?embed=1';
    view.classList.add('open');
    view.setAttribute('aria-hidden','false');
    document.body.classList.add('tz-view-open');
    navActive(kind);
    try { if(location.hash !== '#' + kind) history.replaceState(null, '', '#' + kind); } catch(e) {}
  }
  function closeTzView(){
    view.classList.remove('open');
    view.setAttribute('aria-hidden','true');
    document.body.classList.remove('tz-view-open');
    frame.src = 'about:blank';
    navActive('');
    try { if(location.hash) history.replaceState(null, '', location.pathname + location.search); } catch(e) {}
  }
  window.openTzView = openTzView;
  window.closeTzView = closeTzView;
  document.getElementById('tzViewClose').addEventListener('click', closeTzView);
  window.addEventListener('hashchange', function(){
    var k = (location.hash || '').replace('#','');
    if(k === 'hot' || k === 'me') openTzView(k); else closeTzView();
  });
  // 热榜条目在 iframe 内被点击时，交回父页，保持同一网址并进入对话
  window.showHotItem = function(item){
    if(!item || !item.title) return;
    var q = new URLSearchParams();
    q.set('hot','1'); q.set('hot_title', item.title); q.set('hot_url', item.url || '');
    q.set('period','live'); q.set('rank', String(item.rank || 0)); q.set('fresh','1'); q.set('auto','1');
    location.href = window.TZ_HOME + '?' + q.toString();
  };
  var h = (location.hash || '').replace('#','');
  if(h === 'hot' || h === 'me') openTzView(h);
})();
</script>
"""
s = s.replace('</body>', ctrl + '</body>', 1)
idx.write_text(s, encoding='utf-8')
print('index patched')

# ---------- shared pc pages ----------
for name in ('hot.html', 'me.html', 'post.html'):
    p = pc / name
    t = p.read_text(encoding='utf-8')
    oldbase = "<script>window.TZ_BASE=(location.pathname.indexOf('/tongzhou')===0?'/tongzhou':'');</script>"
    newbase = """<script>
window.TZ_BASE=(location.pathname.indexOf('/tongzhou')===0?'/tongzhou':'');
window.TZ_HOME=window.TZ_BASE ? window.TZ_BASE+'/' : '/pc/';
document.write('<base href="'+(window.TZ_BASE||'')+'/pc/">');
</script>"""
    if oldbase in t:
        t = t.replace(oldbase, newbase, 1)
    elif 'window.TZ_BASE' not in t:
        t = t.replace('<head>', '<head>\n' + newbase, 1)
    if name in ('hot.html','me.html'):
        if "classList.add('embed')" not in t:
            t = t.replace('</body>', "<script>if(location.search.indexOf('embed=1')>=0){document.body.classList.add('embed');}</script>\n</body>", 1)
    p.write_text(t, encoding='utf-8')
    print(name, 'patched')

# hot item click -> parent
h = pc / 'hot.html'
t = h.read_text(encoding='utf-8')
old = "    location.href='./?'+q.toString()"
new = """    if(parent && parent !== window && typeof parent.showHotItem === 'function'){
      parent.showHotItem(item); return;
    }
    location.href=window.TZ_HOME+'?'+q.toString()"""
if old in t:
    t = t.replace(old, new, 1)
h.write_text(t, encoding='utf-8')
print('hot click patched')
