/* 观潮 · 手机端书房壳层（单飞访客登录 + 思考档案抽屉 + 观点成形底部稿纸抽屉） */
(function () {
  'use strict';

  var API = window.TZ_BASE || (location.pathname.indexOf('/guanchao') === 0 ? '/guanchao' : '');
  var LS_TOKEN = 'zhiyi_account_token';
  var LS_SID = 'zhiyi_m_chat_sid';
  var CACHE_PREFIX = 'tz_pc_op_v1_';
  var HIST_KEY = 'tz_pc_op_history_v1';

  function $(id) { return document.getElementById(id); }
  function esc(s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  }
  function getToken() { try { return localStorage.getItem(LS_TOKEN) || ''; } catch (e) { return ''; } }
  function getSid() { try { return localStorage.getItem(LS_SID) || ''; } catch (e) { return ''; } }

  // ---------- 单飞独立访客登录（与桌面端同款，杜绝并发串号） ----------
  var _loginPromise = null;
  function ensureLogin() {
    if (getToken()) return Promise.resolve(true);
    if (_loginPromise) return _loginPromise;
    var cid = 'm-' + Date.now();
    _loginPromise = fetch(API + '/api/account/guest', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ client_id: cid })
    }).then(function (r) { return r.json(); }).then(function (d) {
      if (d && d.ok && d.token) {
        try { localStorage.setItem(LS_TOKEN, d.token); } catch (e) {}
        return true;
      }
      return fetch(API + '/api/account/login', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ nickname: 'demo', password: 'demo1234', client_id: cid })
      }).then(function (r2) { return r2.json(); }).then(function (d2) {
        if (d2 && d2.ok && d2.token) {
          try { localStorage.setItem(LS_TOKEN, d2.token); } catch (e) {}
          return true;
        }
        return false;
      });
    }).catch(function () { return false; }).then(function (ok) {
      _loginPromise = null;
      return ok;
    });
    return _loginPromise;
  }
  window.PCEnsureLogin = ensureLogin;

  function showToast(msg) {
    var t = $('toast');
    if (!t) return;
    t.textContent = msg || '';
    t.classList.add('show');
    clearTimeout(t._mt);
    t._mt = setTimeout(function () { t.classList.remove('show'); }, 1800);
  }

  // ---------- 左侧「思考档案」抽屉 ----------
  var drawerMask = $('mDrawerMask');
  var drawerEl = $('mDrawer');
  var drawerList = $('mDrawerList');
  var drawerStat = $('mDrawerStat');
  var archiveBtn = $('mArchiveBtn');
  var drawerSearchBtn = $('mDrawerSearch');
  var drawerNewBtn = $('mDrawerNew');
  var lastThoughts = [];

  function pad2(n) { return n < 10 ? '0' + n : String(n); }
  function dayLabel(ts) {
    var d = new Date(Number(ts) || 0), now = new Date();
    var a = new Date(d.getFullYear(), d.getMonth(), d.getDate());
    var b = new Date(now.getFullYear(), now.getMonth(), now.getDate());
    var diff = Math.round((b - a) / 86400000);
    if (diff === 0) return '今天';
    if (diff === 1) return '昨天';
    return (d.getMonth() + 1) + '月' + d.getDate() + '日';
  }
  function fmtTime(ts) {
    var d = new Date(Number(ts) || 0);
    return pad2(d.getHours()) + ':' + pad2(d.getMinutes());
  }

  function renderDrawer(items) {
    lastThoughts = items || [];
    if (!drawerList) return;
    if (drawerStat) drawerStat.textContent = '共 ' + lastThoughts.length + ' 个问题 · ' + loadHistory().length + ' 篇观点';
    if (!lastThoughts.length) {
      drawerList.innerHTML = '<div class="m-dr-empty">还没有读完的争论。<br>点下方「今日热榜」挑一条，和看山聊一场，这里会自动留下目录。</div>';
      return;
    }
    var sid = getSid(), html = '', lastDay = '';
    lastThoughts.forEach(function (it) {
      var day = dayLabel(it.updated_at);
      if (day !== lastDay) {
        html += '<div class="m-dr-day">' + esc(day) + '</div>';
        lastDay = day;
      }
      var live = String(it.session_id || '') === sid;
      var isDebate = String(it.source_label || '') === '辩论' || String(it.session_id || '').indexOf('debate:') === 0;
      var meta = ['<span>' + Math.max(1, Number(it.turn_count || 1)) + ' 轮</span>'];
      if (Number(it.material_count || 0) > 0) meta.push('<span>' + Number(it.material_count) + ' 材料</span>');
      if (it.source_label && it.source_label !== '对话') meta.push('<span>' + esc(it.source_label) + '</span>');
      if (live) meta.push('<span class="live">● 正在聊</span>');
      html += '<button type="button" class="m-dr-item' + (live ? ' is-active' : '') + '"' +
        ' data-sid="' + (isDebate ? '' : esc(it.session_id || '')) + '"' +
        (isDebate ? ' data-debate-title="' + esc(it.title || it.question || '') + '"' : '') + '>' +
        '<div class="m-dr-item-t">' + esc(it.title || '待整理') +
          (Number(it.repeat_count || 1) > 1 ? '<span class="m-dr-badge">第 ' + Number(it.repeat_count) + ' 次</span>' : '') +
        '</div>' +
        '<div class="m-dr-item-q">' + esc(it.question || '这场讨论真正争的是什么？') + '</div>' +
        '<div class="m-dr-item-m">' + meta.join('') + '<time>' + fmtTime(it.updated_at) + '</time></div>' +
      '</button>';
    });
    drawerList.innerHTML = html;
    Array.prototype.forEach.call(drawerList.querySelectorAll('.m-dr-item'), function (btn) {
      btn.addEventListener('click', function () {
        var target = btn.getAttribute('data-sid') || '';
        var debateTitle = btn.getAttribute('data-debate-title') || '';
        closeDrawer();
        if (debateTitle) {
          if (window.TZDebate && window.TZDebate.start) {
            window.TZDebate.start({ title: debateTitle });
          }
          return;
        }
        if (!target) return;
        if (window.TZChat && window.TZChat.openSession) {
          window.TZChat.openSession(target);
        } else {
          try { localStorage.setItem(LS_SID, target); } catch (e) {}
          location.reload();
        }
      });
    });
  }

  function loadThoughts() {
    ensureLogin().then(function (ok) {
      if (!ok) return;
      return fetch(API + '/api/companion/thoughts', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ token: getToken(), character: 'default', limit: 12 })
      }).then(function (r) { return r.json(); }).then(function (d) {
        if (d && d.ok) renderDrawer(d.items || []);
      });
    }).catch(function () {});
  }

  function openDrawer() {
    if (typeof closeOpinion === 'function') closeOpinion();
    if (typeof closeMeDrawer === 'function') closeMeDrawer();
    if (drawerMask) drawerMask.classList.add('open');
    if (drawerEl) {
      drawerEl.style.transition = '';
      drawerEl.style.transform = '';
      drawerEl.classList.add('open');
      drawerEl.setAttribute('aria-hidden', 'false');
    }
    loadThoughts();
  }
  function closeDrawer() {
    if (drawerMask) drawerMask.classList.remove('open');
    if (drawerEl) {
      drawerEl.style.transition = '';
      drawerEl.style.transform = '';
      drawerEl.classList.remove('open');
      drawerEl.setAttribute('aria-hidden', 'true');
    }
  }

  // 左侧抽屉支持左滑关闭
  if (drawerEl) {
    var drDrag = null;
    drawerEl.addEventListener('pointerdown', function (e) {
      if (!drawerEl.classList.contains('open')) return;
      if (e.button != null && e.button !== 0) return;
      drDrag = { id: e.pointerId, x: e.clientX, y: e.clientY, dx: 0, active: false, vertical: false };
    });
    drawerEl.addEventListener('pointermove', function (e) {
      if (!drDrag || e.pointerId !== drDrag.id) return;
      var dx = e.clientX - drDrag.x;
      var dy = e.clientY - drDrag.y;
      if (!drDrag.active && !drDrag.vertical) {
        if (dx < -14 && Math.abs(dx) > Math.abs(dy) * 1.25) {
          drDrag.active = true;
          drawerEl.style.transition = 'none';
        } else if (Math.abs(dy) > 12 && Math.abs(dy) > Math.abs(dx) * 1.25) {
          drDrag.vertical = true;
          return;
        }
      }
      if (!drDrag.active) return;
      drDrag.dx = Math.min(0, dx);
      drawerEl.style.transform = 'translateX(' + Math.round(drDrag.dx) + 'px)';
    });
    function endDrDrag(e) {
      if (!drDrag || (e && e.pointerId != null && e.pointerId !== drDrag.id)) return;
      var active = drDrag.active, dx = drDrag.dx;
      drDrag = null;
      if (!active) return;
      drawerEl.style.transition = '';
      if (dx < -70) closeDrawer();
      else drawerEl.style.transform = '';
    }
    drawerEl.addEventListener('pointerup', endDrDrag);
    drawerEl.addEventListener('pointercancel', endDrDrag);
  }

  if (archiveBtn) archiveBtn.addEventListener('click', openDrawer);
  if (drawerMask) drawerMask.addEventListener('click', closeDrawer);
  if (drawerSearchBtn) {
    drawerSearchBtn.addEventListener('click', function () {
      closeDrawer();
      if (window.TZChat && window.TZChat.openSearch) window.TZChat.openSearch();
    });
  }
  if (drawerNewBtn) {
    drawerNewBtn.addEventListener('click', function () {
      _activeHotTitle = '';
      closeDrawer();
      if (window.TZChat && window.TZChat.newSession) {
        window.TZChat.newSession().then(function () { showToast('已开启新对话'); });
      }
    });
  }

  // ---------- 顶部快捷胶囊条 ----------
  var qHot = $('mQuickHot');
  var qSandbox = $('mQuickSandbox');
  var qDebate = $('mQuickDebate');
  var qOp = $('mQuickOpinion');
  var qOpDots = $('mQuickOpDots');
  var qOpText = $('mQuickOpText');

  if (qHot) qHot.addEventListener('click', function () {
    if (window.TZHotScroll && window.TZHotScroll.open) window.TZHotScroll.open();
  });

  if (qSandbox) qSandbox.addEventListener('click', function () {
    if (!window.TZSandbox || !window.TZSandbox.open) return;
    var hotTitle = '';
    try { hotTitle = decodeURIComponent(new URLSearchParams(location.search).get('hot_title') || '').trim(); } catch (e) {}
    if (!hotTitle) hotTitle = _activeHotTitle;
    var pool = (window.TZHotScroll && window.TZHotScroll.getPool) ? window.TZHotScroll.getPool() : [];
    var targetTitle = hotTitle || (pool[0] && pool[0].title) || '';
    var matched = pool.find(function (x) { return x && x.title === targetTitle; }) || pool[0] || null;
    window.TZSandbox.open({
      title: String(targetTitle || '').replace(/…+$/, '').trim(),
      summary: matched ? (matched.summary || '') : '',
      url: matched ? (matched.url || '') : ''
    });
  });

  var _activeHotTitle = '';
  try {
    var _initHot = decodeURIComponent(new URLSearchParams(location.search).get('hot_title') || '').trim();
    if (_initHot) {
      _activeHotTitle = _initHot;
      try { sessionStorage.setItem('tz_m_active_hot', _initHot); } catch (e2) {}
    }
  } catch (e) {}

  if (qDebate) qDebate.addEventListener('click', function () {
    if (!window.TZDebate || !window.TZDebate.start) return;
    var hotTitle = '';
    try { hotTitle = decodeURIComponent(new URLSearchParams(location.search).get('hot_title') || '').trim(); } catch (e) {}
    if (!hotTitle) hotTitle = _activeHotTitle;
    var pool = (window.TZHotScroll && window.TZHotScroll.getPool) ? window.TZHotScroll.getPool() : [];
    var curSid = getSid();
    var curThought = lastThoughts.find(function (x) { return x && String(x.session_id || '') === curSid; }) || null;
    var thoughtTitle = '';
    if (curThought) {
      var tTitle = String(curThought.title || '').trim();
      var tQ = String(curThought.question || '').trim();
      if (tTitle && tTitle !== '待整理') thoughtTitle = tTitle;
      else if (tQ && tQ !== '这场讨论真正争的是什么？') thoughtTitle = tQ;
    }
    var targetTitle = hotTitle || thoughtTitle || (pool[0] && pool[0].title) || '热点争议背后，个人代价与长期规则该如何权衡';
    var matched = pool.find(function (x) { return x && x.title === targetTitle; }) || pool[0] || null;
    window.TZDebate.start({
      title: String(targetTitle).replace(/…+$/, '').trim(),
      summary: matched ? (matched.summary || '') : '',
      url: matched ? (matched.url || '') : ''
    });
  });

  // ---------- 底部「观点成形」稿纸抽屉 ----------
  var opMask = $('mOpMask');
  var opSheet = $('mOpSheet');
  var opStage = $('mOpStage');
  var opBars = $('mOpBars');
  var opStatus = $('mOpStatus');
  var opBar = $('mOpBar');
  var opCnt = $('mOpCnt');
  var opBtnsView = $('mOpBtnsView');
  var opBtnsEdit = $('mOpBtnsEdit');
  var opTabNow = $('mOpTabNow');
  var opTabHist = $('mOpTabHist');
  var opHistCnt = $('mOpHistCnt');
  var opPlus = $('mOpPlus');
  var opCloseBtn = $('mOpClose');
  var opDelBtn = $('mOpDel');

  var opTab = 'current';
  var opMode = 'idle';
  var opSession = null;
  var opArt = null;
  var opArtId = '';
  var opBusy = false;
  var opPollSeq = 0;
  var opViewingHistory = false;

  function loadHistory() {
    try {
      var raw = JSON.parse(localStorage.getItem(HIST_KEY) || '[]');
      return Array.isArray(raw) ? raw : [];
    } catch (e) { return []; }
  }
  function saveHistory(list) {
    try { localStorage.setItem(HIST_KEY, JSON.stringify((list || []).slice(0, 60))); } catch (e) {}
    if (opHistCnt) opHistCnt.textContent = String((list || []).length);
    if (drawerStat) drawerStat.textContent = '共 ' + lastThoughts.length + ' 个问题 · ' + (list || []).length + ' 篇观点';
  }
  function archiveArt(art, id) {
    if (!art || !art.title) return;
    var list = loadHistory().filter(function (x) { return x && x.art_id !== id; });
    var copy = JSON.parse(JSON.stringify(art));
    copy.art_id = id || ('m' + Date.now());
    copy.updatedAt = Date.now();
    list.unshift(copy);
    saveHistory(list);
  }
  function loadCache(sid) {
    if (!sid) return null;
    try { return JSON.parse(localStorage.getItem(CACHE_PREFIX + sid) || 'null'); } catch (e) { return null; }
  }
  function saveCache(sid, art) {
    if (!sid || !art) return;
    try { localStorage.setItem(CACHE_PREFIX + sid, JSON.stringify(art)); } catch (e) {}
  }

  function setOpProgress(bars, text, readyOrDone, hideBars) {
    if (opBars) {
      opBars.hidden = !!hideBars;
      if (!hideBars) {
        var nodes = opBars.querySelectorAll('i');
        for (var i = 0; i < nodes.length; i++) nodes[i].classList.toggle('on', i < bars);
      }
    }
    if (opStatus) {
      opStatus.textContent = text || '';
      opStatus.classList.toggle('is-done', !!readyOrDone);
    }
    if (!hideBars) {
      if (qOpDots) {
        var dots = qOpDots.querySelectorAll('i');
        for (var j = 0; j < dots.length; j++) dots[j].classList.toggle('on', j < bars);
      }
      if (qOp) qOp.classList.toggle('is-ready', !!readyOrDone);
      var qOpSep = $('mQuickOpSep');
      if (qOpSep) qOpSep.hidden = !readyOrDone;
      if (qOpText) qOpText.textContent = readyOrDone ? (opMode === 'done' ? '已成稿' : '可成稿') : '';
    }
  }

  function setOpBar(kind) {
    if (!opBar) return;
    opBar.hidden = kind === 'none';
    if (opBtnsView) opBtnsView.hidden = kind !== 'view';
    if (opBtnsEdit) opBtnsEdit.hidden = kind !== 'edit';
    if (opDelBtn) opDelBtn.hidden = !(kind === 'view' && opViewingHistory);
  }

  function countChars(art) {
    return ((art && art.paras) || []).reduce(function (s, p) { return s + String((p && p.text) || '').length; }, 0);
  }

  function renderOpIdle(hint, turns) {
    opMode = 'idle';
    opViewingHistory = false;
    opArt = null;
    var t = Number(turns || 0);
    var left = Math.max(0, 2 - t);
    var st = !hint ? '这一轮 · 未成形' : (left >= 2 ? '还差 2 轮' : (left === 1 ? '还差 1 轮' : '再补几句'));
    setOpProgress(hint ? Math.min(2, t) : 0, st, false, false);
    setOpBar('none');
    if (!opStage) return;
    opStage.innerHTML =
      '<div class="m-op-empty">' +
        '<b>' + (hint ? (left === 1 ? '再聊一轮就能收成观点' : '聊出你的判断，帮你收成一篇观点') : '还没有成形的观点') + '</b>' +
        '<p>和刘看山读完一篇帖子、聊出自己的判断后，这里只用你说过的话，收成一篇约 400 字、可导出分享的独立观点。</p>' +
        '<button type="button" class="m-op-cta" id="mOpDirectNew">直接手写一条观点</button>' +
        '<button type="button" class="m-op-cta ghost" id="mOpOpenHist">查看历史观点（' + loadHistory().length + '）</button>' +
      '</div>';
  }

  function renderOpReady() {
    opMode = 'ready';
    opViewingHistory = false;
    opArt = null;
    setOpProgress(3, '可以整理', true, false);
    setOpBar('none');
    if (!opStage) return;
    opStage.innerHTML =
      '<div class="m-op-empty">' +
        '<b>聊得差不多了，可以收成一篇观点</b>' +
        '<p>只重组你在这一轮里说过的话与点头认可过的判断，绝不替你添油加醋。生成后支持编辑与导出高清分享卡。</p>' +
        '<button type="button" class="m-op-cta" id="mOpDistillGo">✦ 一键整理成观点</button>' +
      '</div>';
  }

  function renderOpArt(data, metaLabel, isHistoryView) {
    opMode = 'done';
    opViewingHistory = !!isHistoryView;
    opArt = JSON.parse(JSON.stringify(data));
    setOpProgress(3, metaLabel || (opViewingHistory ? '历史 · 已保存' : '✓ 已成形 · 只用你说过的话'), true, opViewingHistory);
    setOpBar('view');
    if (opCnt) opCnt.textContent = countChars(opArt) + ' 字';
    if (!opStage) return;
    var html = '';
    if (opViewingHistory) {
      html += '<button type="button" class="m-op-back" id="mOpBackHist">‹ 返回历史列表</button>';
    }
    if (opArt.topic) html += '<div class="m-op-topic"># ' + esc(opArt.topic) + '</div>';
    html += '<h3 class="m-op-title" id="mOpTitle">' + esc(opArt.title || '未命名观点') + '</h3>';
    html += '<div class="m-op-body" id="mOpBody">' +
      (opArt.paras || []).map(function (p) { return '<p data-no="' + esc(p.no) + '">' + esc(p.text) + '</p>'; }).join('') +
      '</div>';
    if (opArt.source && opArt.source.quote) {
      html += '<button type="button" class="m-op-cite" id="mOpCite" data-turn="' + esc(opArt.source.turn || 1) + '" data-quote="' + esc(opArt.source.quote) + '">' +
        '<div class="m-op-cite-h"><span>✦ 原话溯源 · 第 ' + esc(opArt.source.turn || 1) + ' 轮</span><span>点击回对话定位 ↗</span></div>' +
        '<div class="m-op-cite-q">「' + esc(opArt.source.quote) + '」</div>' +
      '</button>';
    }
    opStage.innerHTML = html;
    opStage.scrollTop = 0;
  }

  function renderOpHistory() {
    opMode = 'history';
    opViewingHistory = false;
    setOpBar('none');
    var list = loadHistory();
    setOpProgress(0, list.length ? ('共 ' + list.length + ' 篇已存观点') : '还没有已存观点', false, true);
    if (!opStage) return;
    if (!list.length) {
      opStage.innerHTML = '<div class="m-op-empty"><b>历史观点还是空的</b><p>聊完整理出的观点，或自己手写的观点都会留在这里。</p>' +
        '<button type="button" class="m-op-cta" id="mOpDirectNew">＋ 写第一条观点</button></div>';
      return;
    }
    opStage.innerHTML = list.map(function (it) {
      var ex = (it.paras && it.paras[0] && it.paras[0].text) || '';
      return '<button type="button" class="m-op-hist-item" data-hid="' + esc(it.art_id) + '">' +
        '<div class="m-op-hist-meta">' + (it.topic ? '<span class="m-op-hist-topic">#' + esc(it.topic) + '</span>' : '') + '<span>' + countChars(it) + ' 字</span></div>' +
        '<span class="m-op-hist-title">' + esc(it.title || '未命名观点') + '</span>' +
        '<span class="m-op-hist-ex">' + esc(ex.slice(0, 66)) + '</span>' +
      '</button>';
    }).join('');
  }

  function enterEdit(blank) {
    opMode = 'edit';
    setOpBar('edit');
    if (blank) {
      opArtId = 'm' + Date.now();
      opArt = { art_id: opArtId, topic: '独立思考', title: '', paras: [{ no: 1, text: '' }] };
      if (opStage) {
        opStage.innerHTML =
          '<div class="m-op-topic"># 手动新建</div>' +
          '<h3 class="m-op-title" id="mOpTitle" contenteditable="true"></h3>' +
          '<div class="m-op-body" id="mOpBody"><p data-no="1" contenteditable="true"></p></div>';
      }
      var t = $('mOpTitle'); if (t) t.focus();
      return;
    }
    var titleEl = $('mOpTitle');
    if (titleEl) titleEl.setAttribute('contenteditable', 'true');
    Array.prototype.forEach.call(document.querySelectorAll('#mOpBody p'), function (p) {
      p.setAttribute('contenteditable', 'true');
    });
    if (titleEl) titleEl.focus();
  }

  function saveEdit() {
    var titleEl = $('mOpTitle');
    var title = titleEl ? titleEl.textContent.trim() : '';
    var paras = [];
    Array.prototype.forEach.call(document.querySelectorAll('#mOpBody p'), function (p) {
      var txt = p.textContent.trim();
      if (txt) paras.push({ no: paras.length + 1, text: txt });
    });
    if (!title && !paras.length) { showToast('先写点内容再保存'); return; }
    opArt = opArt || {};
    opArt.title = title || '未命名观点';
    opArt.paras = paras.length ? paras : [{ no: 1, text: title }];
    opArtId = opArtId || ('m' + Date.now());
    opArt.art_id = opArtId;
    if (opSession && opSession.id) saveCache(opSession.id, opArt);
    archiveArt(opArt, opArtId);
    renderOpArt(opArt, '✓ 已保存');
    showToast('已保存到历史观点');
  }

  function doDistill() {
    if (opBusy || !opSession || !opSession.id) return;
    opBusy = true;
    setOpProgress(3, '正在收束原话…', true);
    if (opStage) opStage.innerHTML = '<div class="m-op-empty"><b>刘看山正在读你刚才说过的话…</b><p>正在只按你的原话组织结构，请稍候几秒。</p></div>';
    fetch(API + '/api/opinion/distill', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ token: getToken(), session_id: opSession.id })
    }).then(function (r) { return r.json(); }).then(function (d) {
      opBusy = false;
      if (!d || !d.ok || !d.paras || !d.paras.length) {
        renderOpReady();
        showToast((d && d.error) || '这次没整理出来，再试一次');
        return;
      }
      opArtId = 's' + opSession.id;
      d.art_id = opArtId;
      saveCache(opSession.id, d);
      archiveArt(d, opArtId);
      renderOpArt(d);
    }).catch(function () {
      opBusy = false;
      renderOpReady();
      showToast('网络有点慢，再试一次');
    });
  }

  function exportShareCard() {
    if (!opArt) return;
    var W = 1080, PAD = 84;
    var cv = document.createElement('canvas');
    var ctx = cv.getContext('2d');
    function wrap(text, maxW, font) {
      ctx.font = font;
      var lines = [], cur = '';
      for (var i = 0; i < text.length; i++) {
        var ch = text[i];
        if (ctx.measureText(cur + ch).width > maxW && cur) { lines.push(cur); cur = ch; }
        else cur += ch;
      }
      if (cur) lines.push(cur);
      return lines;
    }
    var titleFont = '700 46px "Songti SC","STSong","SimSun",serif';
    var bodyFont = '400 32px "PingFang SC","Microsoft YaHei",sans-serif';
    var titleLines = wrap(opArt.title || '观潮观点', W - PAD * 2, titleFont);
    var bodyBlocks = (opArt.paras || []).map(function (p) { return wrap(p.text || '', W - PAD * 2, bodyFont); });
    var totalBodyLines = bodyBlocks.reduce(function (s, b) { return s + b.length; }, 0);
    var H = 260 + titleLines.length * 66 + totalBodyLines * 54 + bodyBlocks.length * 26 + 180;
    cv.width = W; cv.height = H;
    ctx.fillStyle = '#F7F1E5'; ctx.fillRect(0, 0, W, H);
    ctx.fillStyle = '#FFFDF8'; ctx.fillRect(36, 36, W - 72, H - 72);
    ctx.strokeStyle = 'rgba(113,84,49,.20)'; ctx.lineWidth = 2; ctx.strokeRect(36, 36, W - 72, H - 72);
    var y = 130;
    ctx.fillStyle = '#A47B52'; ctx.font = '600 24px "PingFang SC","Microsoft YaHei",sans-serif';
    ctx.fillText('# ' + (opArt.topic || '观潮思辨'), PAD, y);
    y += 66;
    ctx.fillStyle = '#2A2117'; ctx.font = titleFont;
    titleLines.forEach(function (l) { ctx.fillText(l, PAD, y); y += 64; });
    y += 22;
    ctx.fillStyle = '#3E342A'; ctx.font = bodyFont;
    bodyBlocks.forEach(function (lines) {
      lines.forEach(function (l) { ctx.fillText(l, PAD, y); y += 54; });
      y += 24;
    });
    ctx.strokeStyle = 'rgba(113,84,49,.16)'; ctx.beginPath(); ctx.moveTo(PAD, H - 128); ctx.lineTo(W - PAD, H - 128); ctx.stroke();
    ctx.fillStyle = '#2F564B'; ctx.font = '700 26px "Songti SC","STSong",serif';
    ctx.fillText('观潮 · 热点背后，各有来处', PAD, H - 78);
    ctx.fillStyle = '#938471'; ctx.font = '400 22px "PingFang SC","Microsoft YaHei",sans-serif';
    ctx.fillText('只用你说过的话', W - PAD - 160, H - 78);
    cv.toBlob(function (blob) {
      if (!blob) { showToast('出图失败，请重试'); return; }
      var url = URL.createObjectURL(blob);
      var a = document.createElement('a');
      a.href = url;
      a.download = '观潮-观点-' + String(opArt.topic || '分享').replace(/[#＃\\/:*?"<>|\s]+/g, '').slice(0, 16) + '.png';
      document.body.appendChild(a); a.click(); a.remove();
      setTimeout(function () { URL.revokeObjectURL(url); }, 3000);
      showToast('已生成高清观点分享卡');
    }, 'image/png');
  }

  function pollOpinion(force) {
    if ((!force && (opMode === 'edit' || opTab === 'history')) || opBusy) return;
    var tok = getToken();
    if (!tok) return;
    var seq = ++opPollSeq;
    fetch(API + '/api/opinion/latest', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ token: tok, chat_session_id: getSid() })
    }).then(function (r) { return r.json(); }).then(function (d) {
      if (seq !== opPollSeq || opTab === 'history' || opMode === 'edit') return;
      if (!d || !d.found || !d.session_id) {
        opSession = null;
        renderOpIdle(false, 0);
        return;
      }
      opSession = { id: Number(d.session_id), turns: Number(d.user_turns || 0), enough: !!d.enough };
      var cached = loadCache(opSession.id);
      if (cached) {
        opArtId = 's' + opSession.id;
        renderOpArt(cached, null, false);
        return;
      }
      if (opSession.enough) renderOpReady();
      else renderOpIdle(true, opSession.turns);
    }).catch(function () {});
  }

  function openOpinion() {
    closeDrawer();
    if (typeof closeMeDrawer === 'function') closeMeDrawer();
    if (opMask) opMask.classList.add('open');
    if (opSheet) {
      opSheet.style.transition = '';
      opSheet.style.transform = '';
      opSheet.classList.add('open');
      opSheet.setAttribute('aria-hidden', 'false');
    }
    if (opHistCnt) opHistCnt.textContent = String(loadHistory().length);
    if (opTab === 'history') renderOpHistory();
    else pollOpinion(true);
  }
  function closeOpinion() {
    if (opMask) opMask.classList.remove('open');
    if (opSheet) {
      opSheet.style.transition = '';
      opSheet.style.transform = '';
      opSheet.classList.remove('open');
      opSheet.setAttribute('aria-hidden', 'true');
    }
  }

  // 观点抽屉头部下滑关闭
  if (opSheet) {
    var opDrag = null;
    var opTopArea = opSheet.querySelector('.m-op-top');
    var opGrab = opSheet.querySelector('.m-op-grab');
    [opGrab, opTopArea].forEach(function (handle) {
      if (!handle) return;
      handle.addEventListener('pointerdown', function (e) {
        if (!opSheet.classList.contains('open')) return;
        if (e.target && e.target.closest && e.target.closest('button')) return;
        opDrag = { id: e.pointerId, y: e.clientY, dy: 0, active: false };
      });
    });
    opSheet.addEventListener('pointermove', function (e) {
      if (!opDrag || e.pointerId !== opDrag.id) return;
      var dy = e.clientY - opDrag.y;
      if (!opDrag.active && dy > 10) {
        opDrag.active = true;
        opSheet.style.transition = 'none';
      }
      if (!opDrag.active) return;
      opDrag.dy = Math.max(0, dy);
      opSheet.style.transform = 'translate(-50%, ' + Math.round(opDrag.dy) + 'px)';
    });
    function endOpDrag(e) {
      if (!opDrag || (e && e.pointerId != null && e.pointerId !== opDrag.id)) return;
      var active = opDrag.active, dy = opDrag.dy;
      opDrag = null;
      if (!active) return;
      opSheet.style.transition = '';
      if (dy > 90) closeOpinion();
      else opSheet.style.transform = '';
    }
    opSheet.addEventListener('pointerup', endOpDrag);
    opSheet.addEventListener('pointercancel', endOpDrag);
  }

  if (qOp) qOp.addEventListener('click', openOpinion);
  if (opMask) opMask.addEventListener('click', closeOpinion);
  if (opCloseBtn) opCloseBtn.addEventListener('click', closeOpinion);
  if (opPlus) opPlus.addEventListener('click', function () {
    opTab = 'current';
    opViewingHistory = false;
    if (opTabNow) opTabNow.classList.add('on');
    if (opTabHist) opTabHist.classList.remove('on');
    setOpProgress(3, '手动新建一条观点', false, true);
    enterEdit(true);
  });
  if (opTabNow) opTabNow.addEventListener('click', function () {
    opTab = 'current';
    opViewingHistory = false;
    opTabNow.classList.add('on');
    if (opTabHist) opTabHist.classList.remove('on');
    if (opBars) opBars.hidden = false;
    pollOpinion(true);
  });
  if (opTabHist) opTabHist.addEventListener('click', function () {
    opTab = 'history';
    opPollSeq += 1;
    opTabHist.classList.add('on');
    if (opTabNow) opTabNow.classList.remove('on');
    renderOpHistory();
  });
  if (opStage) {
    opStage.addEventListener('click', function (e) {
      var t = e.target;
      if (t.closest('#mOpDistillGo')) { doDistill(); return; }
      if (t.closest('#mOpDirectNew')) {
        opTab = 'current';
        opViewingHistory = false;
        if (opTabNow) opTabNow.classList.add('on');
        if (opTabHist) opTabHist.classList.remove('on');
        setOpProgress(3, '手动新建一条观点', false, true);
        enterEdit(true);
        return;
      }
      if (t.closest('#mOpOpenHist')) { if (opTabHist) opTabHist.click(); return; }
      if (t.closest('#mOpBackHist')) { renderOpHistory(); return; }
      var cite = t.closest('#mOpCite');
      if (cite) {
        var turn = Number(cite.getAttribute('data-turn') || 0);
        var quote = cite.getAttribute('data-quote') || '';
        closeOpinion();
        setTimeout(function () {
          document.dispatchEvent(new CustomEvent('tz:locate-turn', { detail: { turn: turn, quote: quote } }));
          showToast('已定位到你的原话');
        }, 240);
        return;
      }
      var hItem = t.closest('.m-op-hist-item');
      if (hItem) {
        var hid = hItem.getAttribute('data-hid');
        var found = loadHistory().find(function (x) { return x && x.art_id === hid; });
        if (found) {
          opArtId = hid;
          renderOpArt(found, '历史 · 已保存', true);
        }
      }
    });
  }
  if (opBtnsView) {
    opBtnsView.addEventListener('click', function (e) {
      var b = e.target.closest('button[data-act]');
      if (!b) return;
      var act = b.getAttribute('data-act');
      if (act === 'copy' && opArt) {
        var text = (opArt.title || '') + '\n\n' + (opArt.paras || []).map(function (p) { return p.text; }).join('\n\n');
        try { navigator.clipboard.writeText(text); showToast('已复制观点全文'); } catch (err) { showToast('请长按复制'); }
      } else if (act === 'edit') {
        enterEdit(false);
      } else if (act === 'share') {
        exportShareCard();
      } else if (act === 'delete' && opArtId) {
        var nextList = loadHistory().filter(function (x) { return x && x.art_id !== opArtId; });
        saveHistory(nextList);
        opArt = null;
        opArtId = '';
        showToast('已删除这条历史观点');
        if (opTab === 'history') renderOpHistory();
        else pollOpinion(true);
      }
    });
  }
  var opSaveBtn = $('mOpSave'), opCancelBtn = $('mOpCancel');
  if (opSaveBtn) opSaveBtn.addEventListener('click', saveEdit);
  if (opCancelBtn) opCancelBtn.addEventListener('click', function () {
    if (opArt && opArt.title) renderOpArt(opArt, opViewingHistory ? '历史 · 已保存' : null, opViewingHistory);
    else if (opTab === 'history') renderOpHistory();
    else pollOpinion(true);
  });

  // ---------- 手机端页内右滑「个人主页」抽屉（不跳页，支持右滑返回画像） ----------
  var meMask = $('mMeMask');
  var meDrawer = $('mMeDrawer');
  var meFrame = $('mMeFrame');
  var meBack = $('mMeBack');
  var meClose = $('mMeClose');
  var meEdge = $('mMeEdge');
  var meHead = meDrawer ? meDrawer.querySelector('.m-me-head') : null;

  function openMeDrawer(url) {
    closeDrawer();
    closeOpinion();
    if (window.TZMProfile && window.TZMProfile.close) window.TZMProfile.close();
    var target = url || ((API || '') + '/view/me?drawer=1&t=' + Date.now());
    if (meFrame) meFrame.src = target;
    if (meMask) meMask.classList.add('open');
    if (meDrawer) {
      meDrawer.style.transition = '';
      meDrawer.style.transform = '';
      meDrawer.classList.add('open');
      meDrawer.setAttribute('aria-hidden', 'false');
    }
  }
  function closeMeDrawer() {
    if (meMask) meMask.classList.remove('open');
    if (meDrawer) {
      meDrawer.style.transition = '';
      meDrawer.style.transform = '';
      meDrawer.classList.remove('open');
      meDrawer.setAttribute('aria-hidden', 'true');
    }
  }
  function backToProfile() {
    closeMeDrawer();
    setTimeout(function () {
      if (window.TZMProfile && window.TZMProfile.open) window.TZMProfile.open();
    }, 120);
  }

  if (meMask) meMask.addEventListener('click', closeMeDrawer);
  if (meClose) meClose.addEventListener('click', closeMeDrawer);
  if (meBack) meBack.addEventListener('click', backToProfile);

  // 拦截画框内的「个人主页 →」点击，在页内右侧抽屉打开而不整页跳转
  document.addEventListener('click', function (e) {
    var link = e.target && e.target.closest ? e.target.closest('.pc-profile-home') : null;
    if (!link || !meDrawer) return;
    e.preventDefault();
    e.stopPropagation();
    openMeDrawer();
  }, true);

  // 头部和左缘支持右滑返回画像
  if (meDrawer) {
    var meDrag = null;
    [meEdge, meHead].forEach(function (zone) {
      if (!zone) return;
      zone.addEventListener('pointerdown', function (e) {
        if (!meDrawer.classList.contains('open')) return;
        if (e.target && e.target.closest && e.target.closest('button')) return;
        meDrag = { id: e.pointerId, x: e.clientX, y: e.clientY, dx: 0, active: false, vertical: false };
      });
    });
    window.addEventListener('pointermove', function (e) {
      if (!meDrag || e.pointerId !== meDrag.id) return;
      var dx = e.clientX - meDrag.x;
      var dy = e.clientY - meDrag.y;
      if (!meDrag.active && !meDrag.vertical) {
        if (dx > 12 && dx > Math.abs(dy) * 1.2) {
          meDrag.active = true;
          meDrawer.style.transition = 'none';
        } else if (Math.abs(dy) > 12 && Math.abs(dy) > Math.abs(dx) * 1.2) {
          meDrag.vertical = true;
          return;
        }
      }
      if (!meDrag.active) return;
      meDrag.dx = Math.max(0, dx);
      meDrawer.style.transform = 'translateX(calc(-50% + ' + Math.round(meDrag.dx) + 'px))';
    });
    function endMeDrag(e) {
      if (!meDrag || (e && e.pointerId != null && e.pointerId !== meDrag.id)) return;
      var active = meDrag.active, dx = meDrag.dx;
      meDrag = null;
      if (!active) return;
      meDrawer.style.transition = '';
      if (dx > 84) backToProfile();
      else meDrawer.style.transform = '';
    }
    window.addEventListener('pointerup', endMeDrag);
    window.addEventListener('pointercancel', endMeDrag);
  }

  document.addEventListener('keydown', function (e) {
    if (e.key !== 'Escape') return;
    if (meDrawer && meDrawer.classList.contains('open')) { closeMeDrawer(); return; }
    if (opSheet && opSheet.classList.contains('open')) { closeOpinion(); return; }
    if (drawerEl && drawerEl.classList.contains('open')) { closeDrawer(); }
  });

  window.MMeDrawer = {
    open: openMeDrawer,
    close: closeMeDrawer,
    backToProfile: backToProfile,
    isOpen: function () { return !!(meDrawer && meDrawer.classList.contains('open')); }
  };
  // 供 iframe 内的 pc/me.js 无缝识别并复用手机端站内阅读器与画像刷新
  window.PCMeDrawer = window.MMeDrawer;

  // ---------- 新对话空态引导卡片（对标桌面端书房开场） ----------
  var FALLBACK_PROMPTS = [
    '帮我拆解今天热榜上最有争议的一个问题',
    '为什么同一件事，不同立场的人看到的代价完全相反？',
    '我想听「温言」和「执尺」辩一场，帮我选个好辩题'
  ];

  function getStarterPrompts() {
    var pool = (window.TZHotScroll && window.TZHotScroll.getPool) ? window.TZHotScroll.getPool() : [];
    var items = [];
    if (Array.isArray(pool) && pool.length) {
      pool.slice(0, 2).forEach(function (x) {
        if (x && x.title) items.push('聊聊「' + String(x.title).slice(0, 22) + (String(x.title).length > 22 ? '…' : '') + '」背后的不同来处');
      });
    }
    for (var i = 0; i < FALLBACK_PROMPTS.length && items.length < 3; i++) {
      items.push(FALLBACK_PROMPTS[i]);
    }
    return items.slice(0, 3);
  }

  function sendPromptText(text) {
    var inp = $('input');
    var sendBtn = $('send');
    if (!inp || !text) return;
    inp.value = text;
    inp.dispatchEvent(new Event('input', { bubbles: true }));
    if (sendBtn && !sendBtn.disabled) {
      sendBtn.click();
    } else if (window.TZChat && window.TZChat.postChat) {
      window.TZChat.postChat(text);
    }
  }

  function hasActiveConversation(box) {
    if (!box) return true;
    if (box.querySelector('.row.user, .story-card, .ask-card')) return true;
    return box.querySelectorAll('.row').length > 1;
  }

  function syncWelcome() {
    var box = $('messages');
    if (!box) return;
    var active = hasActiveConversation(box);
    var existing = box.querySelector('.m-welcome');
    if (active) {
      if (existing) existing.remove();
      return;
    }
    if (existing) return;
    var prompts = getStarterPrompts();
    var card = document.createElement('section');
    card.className = 'm-welcome';
    card.setAttribute('aria-label', '观潮书房开场引导');
    card.innerHTML =
      '<div class="m-wl-head">' +
        '<img src="img/kanshan-host.png" alt="刘看山">' +
        '<div>' +
          '<div class="m-wl-kicker">观潮书房 · 热点背后，各有来处</div>' +
          '<h2>今天想从哪条争议聊起？</h2>' +
        '</div>' +
      '</div>' +
      '<p class="m-wl-desc">挑一条热榜、贴一个链接，或直接问个让你拿不准的问题。我先把不同立场摆平，再由你自己判断。</p>' +
      '<div class="m-wl-prompts">' +
        prompts.map(function (p) {
          return '<button type="button" class="m-wl-chip" data-prompt="' + esc(p) + '"><span>' + esc(p) + '</span><i>↗</i></button>';
        }).join('') +
      '</div>' +
      '<div class="m-wl-actions">' +
        '<button type="button" class="m-wl-act" id="mWlSandbox">挑一条热榜入局试玩</button>' +
        '<button type="button" class="m-wl-act" id="mWlDebate">让温言与执尺辩一场</button>' +
      '</div>';
    box.appendChild(card);
    card.addEventListener('click', function (e) {
      var chip = e.target.closest('.m-wl-chip');
      if (chip) {
        sendPromptText(chip.getAttribute('data-prompt') || '');
        return;
      }
      if (e.target.closest('#mWlSandbox')) {
        if (qSandbox) qSandbox.click();
        return;
      }
      if (e.target.closest('#mWlDebate')) {
        if (qDebate) qDebate.click();
      }
    });
  }

  var msgEl = $('messages');
  if (msgEl && window.MutationObserver) {
    new MutationObserver(function () {
      if (hasActiveConversation(msgEl)) {
        var w = msgEl.querySelector('.m-welcome');
        if (w) w.remove();
      }
    }).observe(msgEl, { childList: true });
  }

  document.addEventListener('tz:thought-refresh', function () {
    setTimeout(loadThoughts, 350);
    setTimeout(function () { pollOpinion(false); }, 450);
    setTimeout(syncWelcome, 180);
  });

  // 初始化
  if (opHistCnt) opHistCnt.textContent = String(loadHistory().length);
  ensureLogin().then(function () {
    loadThoughts();
    pollOpinion(false);
  });
  setTimeout(syncWelcome, 950);
  setInterval(function () {
    if (!document.hidden) pollOpinion(false);
  }, 30000);

  window.TZMobileShell = {
    openDrawer: openDrawer,
    closeDrawer: closeDrawer,
    openOpinion: openOpinion,
    closeOpinion: closeOpinion,
    openMeDrawer: openMeDrawer,
    closeMeDrawer: closeMeDrawer
  };
})();
