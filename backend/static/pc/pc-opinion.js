/* 右栏 · 观点成形
   读完一篇帖子的共思对话后，把用户说过的判断收成一篇短文：
   复制文字 / 编辑正文 / 生成竖版长图保存到电脑。
   独立于 chat.js：只读 localStorage 里的 token 与会话 id，不改对话逻辑。 */
(function () {
  'use strict';

  var API = window.TZ_BASE || (location.pathname.indexOf('/guanchao') === 0 ? '/guanchao' : '');
  var TOKEN_KEY = 'zhiyi_account_token';
  var SID_KEY = 'zhiyi_m_chat_sid';
  var CACHE_PREFIX = 'tz_opinion_art_';
  var HISTORY_KEY = 'tz_opinion_history_v1';
  var FONT = '"PingFang SC","Microsoft YaHei","Hiragino Sans GB","Noto Sans CJK SC",sans-serif';

  var root, stageEl, barEl, countEl, metaEl, viewBtns, editBtns, saveBtn, cancelBtn;
  var tabNowBtn, tabHistoryBtn, histCountEl, newBtn, histBtns, histNewBtn;
  var art = null;           // 当前稿件
  var snapshot = null;      // 编辑前快照
  var session = null;       // {id, title, turns}
  var mode = 'idle';        // idle | ready | loading | done | edit
  var busy = false;
  var pollTimer = 0;
  var tab = 'current';      // current | history
  var historyDetail = false;
  var manualPinned = false; // 手动新建 / 打开历史时，暂停自动覆盖
  var artId = '';           // 这篇稿在历史里的 id

  function $(id) { return document.getElementById(id); }
  function getToken() { try { return localStorage.getItem(TOKEN_KEY) || ''; } catch (e) { return ''; } }
  function getSid() { try { return localStorage.getItem(SID_KEY) || ''; } catch (e) { return ''; } }

  function esc(s) {
    return String(s == null ? '' : s)
      .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
  }

  function cacheKey(id) { return CACHE_PREFIX + id; }

  function loadCache(id) {
    try {
      var raw = localStorage.getItem(cacheKey(id));
      return raw ? JSON.parse(raw) : null;
    } catch (e) { return null; }
  }

  function saveCache(id, data) {
    try {
      if (data) localStorage.setItem(cacheKey(id), JSON.stringify(data));
      else localStorage.removeItem(cacheKey(id));
    } catch (e) {}
  }

  // ---------- 历史观点（本机存档） ----------

  function historyKey() {
    var t = getToken();
    return HISTORY_KEY + (t ? '_' + t.slice(-10) : '_guest');
  }

  function clone(data) {
    return JSON.parse(JSON.stringify(data || {}));
  }

  function newArtId() {
    return 'op_' + Date.now().toString(36) + '_' + Math.floor(Math.random() * 1000);
  }

  function normalizeEntry(data, id) {
    var paras = (data && data.paras) || [];
    paras = paras.map(function (p, i) {
      return { no: (p && p.no) || (i + 1), role: (p && p.role) || 'body', text: String((p && p.text) || '') };
    }).filter(function (p) { return p.text.trim(); });
    return {
      art_id: id || (data && data.art_id) || newArtId(),
      title: String((data && data.title) || '未命名观点').replace(/\s+/g, ' ').trim() || '未命名观点',
      topic: String((data && data.topic) || '').replace(/^#/, '').trim(),
      paras: paras,
      chars: Number((data && data.chars) || 0) || paras.reduce(function (n, p) {
        return n + p.text.replace(/\s+/g, '').length;
      }, 0),
      source: (data && data.source) || null,
      manual: !!(data && data.manual),
      updatedAt: Number((data && data.updatedAt) || 0) || Date.now()
    };
  }

  function loadHistory() {
    try {
      var raw = localStorage.getItem(historyKey());
      var list = raw ? JSON.parse(raw) : [];
      if (!Array.isArray(list)) return [];
      return list.map(function (x) { return normalizeEntry(x, x && x.art_id); })
        .filter(function (x) { return x.paras && x.paras.length; })
        .sort(function (a, b) { return b.updatedAt - a.updatedAt; })
        .slice(0, 50);
    } catch (e) { return []; }
  }

  function saveHistory(list) {
    try { localStorage.setItem(historyKey(), JSON.stringify((list || []).slice(0, 50))); } catch (e) {}
    updateHistCount();
  }

  function updateHistCount() {
    if (histCountEl) histCountEl.textContent = String(loadHistory().length);
  }

  function archiveArt(data, id) {
    if (!data) return '';
    var entry = normalizeEntry(data, id || data.art_id);
    if (!entry.paras.length) return '';
    var list = loadHistory();
    var hit = -1;
    list.forEach(function (x, i) { if (x.art_id === entry.art_id) hit = i; });
    if (hit >= 0) {
      var old = list[hit];
      // 同一篇没有改动时不要反复刷新历史时间
      if (old.title === entry.title && old.topic === entry.topic
          && JSON.stringify(old.paras) === JSON.stringify(entry.paras)) {
        return entry.art_id;
      }
      list.splice(hit, 1);
      entry.updatedAt = Date.now();
      list.unshift(entry);
    } else {
      entry.updatedAt = Date.now();
      list.unshift(entry);
    }
    saveHistory(list);
    return entry.art_id;
  }

  function findHistory(id) {
    var out = null;
    loadHistory().forEach(function (x) { if (x.art_id === id) out = x; });
    return out;
  }

  // 把以前每一场对话缓存的稿子补进历史，用户不必重新点开那场才看得到
  function seedHistoryFromCache() {
    try {
      Object.keys(localStorage).forEach(function (k) {
        if (k.indexOf(CACHE_PREFIX) !== 0) return;
        var sid = k.slice(CACHE_PREFIX.length);
        var id = 's' + sid;
        if (findHistory(id)) return;
        var raw = localStorage.getItem(k);
        if (!raw) return;
        var data = JSON.parse(raw);
        if (data && data.paras && data.paras.length) {
          data.art_id = id;
          archiveArt(data, id);
        }
      });
    } catch (e) {}
  }

  function dayLabel(ts) {
    var d = new Date(Number(ts) || Date.now());
    var p = function (n) { return n < 10 ? '0' + n : '' + n; };
    var y = d.getFullYear(), now = new Date().getFullYear();
    return (y === now ? '' : y + '.') + p(d.getMonth() + 1) + '.' + p(d.getDate());
  }

  function excerpt(data) {
    var s = (data.paras || []).map(function (p) { return p.text; }).join(' ').replace(/\s+/g, ' ').trim();
    return s.length > 52 ? s.slice(0, 52) + '…' : s;
  }

  function toast(text) {
    if (!root) return;
    var node = root.querySelector('.pc-op-toast');
    if (!node) {
      node = document.createElement('div');
      node.className = 'pc-op-toast';
      root.appendChild(node);
    }
    node.textContent = text;
    node.classList.add('show');
    clearTimeout(node._t);
    node._t = setTimeout(function () { node.classList.remove('show'); }, 1600);
  }

  // ---------- 状态渲染 ----------

  function setMeta(text, barsCount, isDone) {
    if (metaEl) {
      metaEl.textContent = text || '这一轮';
      metaEl.classList.toggle('is-done', !!isDone);
    }
    var wrap = $('pcOpProgBars');
    if (wrap && typeof barsCount === 'number') {
      var bars = wrap.querySelectorAll('i');
      for (var i = 0; i < bars.length; i++) {
        bars[i].classList.toggle('on', i < barsCount);
      }
    }
  }

  function setBar(kind) {
    if (!barEl) return;
    barEl.hidden = kind === 'none';
    if (viewBtns) viewBtns.hidden = kind !== 'view';
    if (editBtns) editBtns.hidden = kind !== 'edit';
    if (histBtns) histBtns.hidden = kind !== 'hist';
    if (countEl) countEl.hidden = kind === 'hist';
  }

  function setTabUI(next) {
    tab = next;
    if (tabNowBtn) {
      tabNowBtn.classList.toggle('on', next === 'current');
      tabNowBtn.setAttribute('aria-selected', next === 'current' ? 'true' : 'false');
    }
    if (tabHistoryBtn) {
      tabHistoryBtn.classList.toggle('on', next === 'history');
      tabHistoryBtn.setAttribute('aria-selected', next === 'history' ? 'true' : 'false');
    }
    var barsWrap = $('pcOpProgBars');
    if (barsWrap) barsWrap.hidden = (next === 'history');
  }

  function renderIdle(hint, turns) {
    mode = 'idle';
    art = null;
    manualPinned = false;
    var t = Number(turns || 0);
    var left = Math.max(0, 2 - t);
    var metaText = '这一轮 · 未成形';
    var heading = '还没有成形的观点';
    var desc = '和刘看山读完一篇帖子、聊到有自己的判断之后，这里会收出一篇能发出去的观点。也可以不等它，自己先写。';
    if (hint) {
      if (left >= 2) {
        metaText = '还差 2 轮';
        heading = '再聊两轮';
      } else if (left === 1) {
        metaText = '还差 1 轮';
        heading = '再聊一轮';
      } else {
        metaText = '再补几句';
        heading = '再展开说说';
      }
      desc = '等你说够自己的想法（约两三句完整理由），这里会替你收成一篇 400 字左右的观点。';
    }
    setMeta(metaText, hint ? Math.min(2, Math.max(0, t)) : 0, false);
    setBar('none');
    if (!stageEl) return;
    stageEl.innerHTML =
      '<div class="pc-op-empty"><b>' + heading + '</b><p>' + desc + '</p><div class="pc-op-empty-actions">'
      + '<button class="pc-op-empty-main" id="pcOpEmptyWrite" type="button">直接写一条</button>'
      + '<button class="pc-op-empty-side" id="pcOpEmptyHistory" type="button">历史 ' + loadHistory().length + '</button>'
      + '</div></div>';
    stageEl.scrollTop = 0;
  }

  function renderReady() {
    mode = 'ready';
    art = null;
    manualPinned = false;
    setMeta('可以整理', 3, true);
    setBar('none');
    if (!stageEl) return;
    stageEl.innerHTML =
      '<div class="pc-op-entry">'
      + '<p class="pc-op-entry-k">聊得差不多了</p>'
      + '<p class="pc-op-entry-t">把这轮收成一篇能发的观点</p>'
      + '<p class="pc-op-entry-d">只用你说过的话，不替你加观点。约 400 字，可以改。</p>'
      + '<button class="pc-op-go" id="pcOpGo" type="button">整理成观点</button>'
      + '</div>';
    stageEl.scrollTop = 0;
    var go = $('pcOpGo');
    if (go) go.addEventListener('click', distill);
  }

  function renderLoading() {
    mode = 'loading';
    manualPinned = false;
    setMeta('正在收束');
    setBar('none');
    if (!stageEl) return;
    stageEl.innerHTML =
      '<div class="pc-op-skel"><i></i><i></i><i></i><i></i>'
      + '<b>刘看山在读你刚才说过的话</b></div>';
    stageEl.scrollTop = 0;
  }

  function renderArt(data, metaText) {
    if (!stageEl || !data || !data.paras || !data.paras.length) {
      renderReady();
      return;
    }
    mode = 'done';
    art = clone(data);
    art.art_id = artId || art.art_id || '';
    setMeta(metaText || (historyDetail ? '历史 · 已保存' : '✓ 已成形'), 3, true);
    setBar('view');

    var html = '';
    if (historyDetail) html += '<button class="pc-op-back" id="pcOpHistBack" type="button">‹ 全部观点</button>';
    if (data.topic) html += '<p class="pc-op-topic"># ' + esc(data.topic) + '</p>';
    html += '<h3 class="pc-op-title" id="pcOpTitle">' + esc(data.title || '未命名观点') + '</h3>';
    html += '<div class="pc-op-body" id="pcOpBody">';
    data.paras.forEach(function (p) {
      html += '<p data-no="' + esc(p.no) + '">' + esc(p.text) + '</p>';
    });
    html += '</div>';
    if (data.source && data.source.quote) {
      html += '<button type="button" class="pc-op-cite-btn" id="pcOpCiteBtn" data-turn="' + esc(data.source.turn || '') + '" data-quote="' + esc(data.source.quote) + '">'
        + '<span class="pc-op-cite-head"><span>✦ 原话溯源 · 第 ' + esc(data.source.turn || 1) + ' 轮</span><span>点击定位原话 ↗</span></span>'
        + '<span class="pc-op-cite-quote">「' + esc(data.source.quote) + '」</span>'
        + '</button>';
    }
    stageEl.innerHTML = html;
    stageEl.scrollTop = 0;
    updateCount(countBody());
  }

  function renderBlankEditor() {
    if (!stageEl) return;
    mode = 'edit';
    snapshot = null;
    manualPinned = true;
    setMeta('新观点 · 点「当前」可回本轮');
    setBar('edit');
    stageEl.innerHTML =
      '<p class="pc-op-topic">手动新建</p>'
      + '<h3 class="pc-op-title" id="pcOpTitle" contenteditable="true" data-ph="给这条观点起个题目"></h3>'
      + '<div class="pc-op-body" id="pcOpBody"><p data-no="1" contenteditable="true" data-ph="从这里开始写。先写判断，再写你为什么这么看。"></p></div>'
      + '<p class="pc-op-src">正文可以先空着，想清楚一句再写一句。保存后会收进历史。</p>';
    stageEl.scrollTop = 0;
    var body = $('pcOpBody');
    if (body) body.addEventListener('input', onEditInput);
    updateCount(0);
    var title = $('pcOpTitle');
    if (title) {
      try { title.focus(); } catch (e) {}
    }
  }

  function renderHistoryList() {
    mode = 'history';
    manualPinned = true;
    historyDetail = false;
    setMeta('历史 · 按最近编辑');
    setBar('hist');
    var list = loadHistory();
    updateHistCount();
    if (!stageEl) return;
    if (!list.length) {
      stageEl.innerHTML =
        '<div class="pc-op-hist-empty"><b>还没有存下来的观点</b>'
        + '<p>整理过、或自己写过的观点，都会留在这里，随时回来改、复制、导出。</p>'
        + '<button type="button" id="pcOpHistEmptyNew">写第一条</button></div>';
      stageEl.scrollTop = 0;
      return;
    }
    var html = '<div class="pc-op-hist-head"><b>观点档案</b><span>共 ' + list.length + ' 篇</span></div>'
      + '<div class="pc-op-hist-list">';
    list.forEach(function (it) {
      html += '<button class="pc-op-hist-item" type="button" data-id="' + esc(it.art_id) + '">'
        + '<span class="pc-op-hist-meta"><span class="pc-op-hist-date">' + dayLabel(it.updatedAt) + '</span>'
        + (it.topic ? '<span class="pc-op-hist-topic">#' + esc(it.topic) + '</span>' : '')
        + (it.manual ? '<span class="pc-op-hist-date">手写</span>' : '')
        + '</span>'
        + '<b class="pc-op-hist-title">' + esc(it.title) + '</b>'
        + '<span class="pc-op-hist-ex">' + esc(excerpt(it)) + '</span>'
        + '</button>';
    });
    html += '</div>';
    stageEl.innerHTML = html;
    stageEl.scrollTop = 0;
  }

  function renderHistoryItem(id) {
    var it = findHistory(id);
    if (!it) { renderHistoryList(); return; }
    artId = it.art_id;
    manualPinned = true;
    historyDetail = true;
    setTabUI('history');
    renderArt(it, '历史 · ' + dayLabel(it.updatedAt));
  }

  function countBody() {
    var body = $('pcOpBody');
    if (!body) return art ? (art.chars || 0) : 0;
    var out = '';
    Array.prototype.forEach.call(body.querySelectorAll('p'), function (p) {
      out += (p.textContent || '').replace(/\s+/g, '');
    });
    return out.length;
  }

  function updateCount(n) {
    if (!countEl) return;
    countEl.textContent = n + ' 字';
    countEl.classList.toggle('warn', n > 500);
  }

  // ---------- 提炼 ----------

  function distill() {
    if (busy || !session || !session.id) return;
    var token = getToken();
    if (!token) { toast('先登录'); return; }
    busy = true;
    var go = $('pcOpGo');
    if (go) { go.disabled = true; go.textContent = '正在整理…'; }
    renderLoading();

    fetch(API + '/api/opinion/distill', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ token: token, session_id: session.id })
    }).then(function (r) { return r.json(); }).then(function (d) {
      busy = false;
      if (!d || !d.ok) {
        if (d && d.need_more) {
          renderIdle(true);
          toast('再聊两句，观点才立得住');
        } else {
          renderReady();
          toast((d && d.error) || '这次没整理出来，再试一次');
        }
        return;
      }
      saveCache(session.id, d);
      artId = 's' + session.id;
      d.art_id = artId;
      archiveArt(d, artId);
      renderArt(d);
      toast('收好了，可以改');
    }).catch(function () {
      busy = false;
      renderReady();
      toast('网络不太顺，再试一次');
    });
  }

  // ---------- 复制 ----------

  function plainText() {
    if (!art) return '';
    return (art.title ? art.title + '\n\n' : '')
      + (art.paras || []).map(function (p) { return p.text; }).join('\n\n');
  }

  function copyText(btn) {
    var text = plainText();
    if (!text) return;
    var done = function () {
      if (btn) {
        btn.classList.add('on');
        setTimeout(function () { btn.classList.remove('on'); }, 1400);
      }
      toast('已复制');
    };
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(text).then(done).catch(function () { legacyCopy(text, done); });
    } else {
      legacyCopy(text, done);
    }
  }

  function legacyCopy(text, done) {
    var ta = document.createElement('textarea');
    ta.value = text;
    ta.setAttribute('readonly', 'readonly');
    ta.style.cssText = 'position:fixed;left:-9999px;top:0;opacity:0;';
    document.body.appendChild(ta);
    ta.select();
    var ok = false;
    try { ok = document.execCommand('copy'); } catch (e) {}
    document.body.removeChild(ta);
    if (ok) done(); else selectBody();
  }

  // 剪贴板被拒时，把正文选中，至少让用户按 Ctrl+C 就能拿走
  function selectBody() {
    var body = $('pcOpBody');
    if (!body) { toast('复制不了，手动选一下'); return; }
    try {
      var range = document.createRange();
      range.selectNodeContents(body);
      var sel = window.getSelection();
      sel.removeAllRanges();
      sel.addRange(range);
      toast('已选中，按 Ctrl+C 复制');
    } catch (e) {
      toast('复制不了，手动选一下');
    }
  }

  // ---------- 编辑 ----------

  function enterEdit() {
    if (!art) return;
    snapshot = JSON.parse(JSON.stringify(art));
    mode = 'edit';
    setBar('edit');
    setMeta(historyDetail ? '历史 · 编辑中' : '编辑中');
    var titleEl = $('pcOpTitle');
    var body = $('pcOpBody');
    if (titleEl) titleEl.setAttribute('contenteditable', 'true');
    if (body) {
      Array.prototype.forEach.call(body.querySelectorAll('p'), function (p) {
        p.setAttribute('contenteditable', 'true');
      });
      body.addEventListener('input', onEditInput);
    }
    updateCount(countBody());
  }

  function onEditInput() { updateCount(countBody()); }

  function syncArtFromDom() {
    var titleEl = $('pcOpTitle');
    var body = $('pcOpBody');
    if (titleEl) art.title = (titleEl.textContent || '').replace(/\s+/g, ' ').trim();
    if (body) {
      var ps = body.querySelectorAll('p');
      art.paras = Array.prototype.map.call(ps, function (p, i) {
        return {
          no: (art.paras[i] && art.paras[i].no) || (i + 1),
          role: (art.paras[i] && art.paras[i].role) || 'body',
          text: (p.textContent || '').replace(/\s+/g, ' ').trim()
        };
      }).filter(function (p) { return p.text; });
    }
    art.chars = countBody();
    if (!art.title) {
      var first = art.paras.length ? art.paras[0].text.slice(0, 18) : '';
      art.title = first || '未命名观点';
    }
  }

  function exitEdit(keep) {
    var titleEl = $('pcOpTitle');
    var body = $('pcOpBody');
    if (body) body.removeEventListener('input', onEditInput);

    if (!keep && snapshot) {
      var back = JSON.parse(JSON.stringify(snapshot));
      snapshot = null;
      renderArt(back, historyDetail ? '历史 · 已保存' : '已成形');
      return;
    }
    if (!keep && !snapshot) {
      // 新建的空白稿取消：不入历史
      art = null;
      artId = '';
      manualPinned = false;
      historyDetail = false;
      setTabUI('current');
      renderIdle(false);
      return;
    }

    syncArtFromDom();
    if (!art.paras.length) {
      toast('还没写内容，写一句再保存');
      if (body) body.addEventListener('input', onEditInput);
      return;
    }
    snapshot = null;
    art.art_id = artId || art.art_id || newArtId();
    artId = art.art_id;
    if (session && session.id && !manualPinned && !art.manual) saveCache(session.id, art);
    archiveArt(art, artId);
    var current = clone(art);
    art = null;
    mode = 'done';
    renderArt(current, historyDetail ? '历史 · 已保存' : '已保存 · 点「当前」回本轮');
    toast('已保存到历史');
  }

  // ---------- 出图 ----------

  function wrap(ctx, text, maxW) {
    var NO_START = '，。、；：？！）】》」』·…%';
    var lines = [], line = '';
    for (var i = 0; i < text.length; i++) {
      var ch = text.charAt(i);
      if (ch === '\n') { lines.push(line); line = ''; continue; }
      if (line && NO_START.indexOf(ch) >= 0) { line += ch; continue; }
      var test = line + ch;
      if (ctx.measureText(test).width > maxW && line) { lines.push(line); line = ch; }
      else line = test;
    }
    if (line) lines.push(line);
    return lines;
  }

  function loadIcon() {
    return new Promise(function (resolve) {
      var img = new Image();
      img.onload = function () { resolve(img); };
      img.onerror = function () { resolve(null); };
      img.src = 'img/app-icon-192.png?v=2';
    });
  }

  function pad2(n) { return n < 10 ? '0' + n : '' + n; }

  function stamp(withDot) {
    var d = new Date();
    var sep = withDot ? '.' : '';
    return '' + d.getFullYear() + (withDot ? '.' : '') + pad2(d.getMonth() + 1)
      + (withDot ? '.' : '') + pad2(d.getDate());
  }

  function buildCanvas(data) {
    return loadIcon().then(function (icon) {
      var W = 1080, PAD = 84, CW = W - PAD * 2;
      var m = document.createElement('canvas').getContext('2d');

      var BODY = 32, BODY_LH = 58, GAP = 26;
      m.font = '400 ' + BODY + 'px ' + FONT;
      var blocks = (data.paras || []).map(function (p) { return wrap(m, p.text, CW); });
      var bodyH = 0;
      blocks.forEach(function (b) { bodyH += b.length * BODY_LH; });
      bodyH += (blocks.length - 1) * GAP;

      var TS = 42, TLH = 62;
      m.font = '700 ' + TS + 'px ' + FONT;
      var titleLines = wrap(m, data.title || '', CW).slice(0, 2);
      var titleH = titleLines.length * TLH;

      var headH = 74, lineH = 46, topicH = 42, titleGap = 40, footH = 118;
      var contentH = PAD + headH + lineH + topicH + titleH + titleGap + bodyH + footH + PAD;
      var H = Math.max(1440, Math.ceil(contentH / 8) * 8);

      var cv = document.createElement('canvas');
      cv.width = W; cv.height = H;
      var ctx = cv.getContext('2d');

      ctx.fillStyle = '#FBF7EE';
      ctx.fillRect(0, 0, W, H);
      ctx.fillStyle = '#31574D';
      ctx.fillRect(0, 0, W, 9);
      ctx.textBaseline = 'top';

      var y = PAD;

      // 头部：图标 + 字标 + 副标题
      if (icon) ctx.drawImage(icon, PAD, y, 54, 54);
      else {
        ctx.fillStyle = '#31574D';
        ctx.fillRect(PAD, y, 54, 54);
      }
      ctx.fillStyle = '#2D2419';
      ctx.font = '700 30px ' + FONT;
      ctx.fillText('观潮', PAD + 68, y + 2);
      ctx.fillStyle = '#9D8F7C';
      ctx.font = '400 16px ' + FONT;
      ctx.fillText('让信息回到人', PAD + 70, y + 40);

      ctx.textAlign = 'right';
      ctx.fillStyle = '#AE8A63';
      ctx.font = '400 18px ' + FONT;
      ctx.fillText('观 点', W - PAD, y + 18);
      ctx.textAlign = 'left';

      y += headH;
      ctx.strokeStyle = 'rgba(93,72,46,.16)';
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.moveTo(PAD, y);
      ctx.lineTo(W - PAD, y);
      ctx.stroke();
      y += lineH;

      // 话题
      if (data.topic) {
        ctx.fillStyle = '#AE8A63';
        ctx.font = '400 21px ' + FONT;
        ctx.fillText('#' + data.topic, PAD, y);
      }
      y += topicH;

      // 标题
      ctx.fillStyle = '#241C12';
      ctx.font = '700 ' + TS + 'px ' + FONT;
      titleLines.forEach(function (ln) {
        ctx.fillText(ln, PAD, y);
        y += TLH;
      });
      y += titleGap;

      // 正文
      ctx.fillStyle = '#3A3226';
      ctx.font = '400 ' + BODY + 'px ' + FONT;
      blocks.forEach(function (lines, bi) {
        lines.forEach(function (ln) { ctx.fillText(ln, PAD, y); y += BODY_LH; });
        if (bi < blocks.length - 1) y += GAP;
      });

      // 底部
      y = H - PAD - 46;
      ctx.strokeStyle = 'rgba(93,72,46,.16)';
      ctx.beginPath();
      ctx.moveTo(PAD, y);
      ctx.lineTo(W - PAD, y);
      ctx.stroke();
      y += 20;

      ctx.fillStyle = '#8B6449';
      ctx.font = '600 20px ' + FONT;
      ctx.fillText('观潮 · 与刘看山共思后成稿', PAD, y);
      ctx.textAlign = 'right';
      ctx.fillStyle = '#9D8F7C';
      ctx.font = '400 20px ' + FONT;
      ctx.fillText(stamp(true), W - PAD, y);
      ctx.textAlign = 'left';

      return cv;
    });
  }

  function slug(s) {
    var clean = String(s || '观点').replace(/[#＃\\/:*?"<>|\s]+/g, '').slice(0, 20);
    return clean || '观点';
  }

  function exportImage(btn) {
    if (!art || busy) return;
    busy = true;
    if (btn) btn.classList.add('on');
    toast('正在出图');
    buildCanvas(art).then(function (cv) {
      return new Promise(function (resolve) {
        if (cv.toBlob) cv.toBlob(resolve, 'image/png');
        else resolve(null);
      });
    }).then(function (blob) {
      busy = false;
      if (btn) btn.classList.remove('on');
      if (!blob) { toast('这次没出成，再试一次'); return; }
      var url = URL.createObjectURL(blob);
      var a = document.createElement('a');
      a.href = url;
      a.download = '观潮-观点-' + slug(art.topic) + '-' + stamp(false) + '.png';
      document.body.appendChild(a);
      a.click();
      a.remove();
      setTimeout(function () { URL.revokeObjectURL(url); }, 3000);
      toast('已保存到下载文件夹');
    }).catch(function () {
      busy = false;
      if (btn) btn.classList.remove('on');
      toast('出图失败，再试一次');
    });
  }

  // ---------- 切换 / 新建 ----------

  function newDraft() {
    if (mode === 'edit') { toast('先把正在写的存下来'); return; }
    setTabUI('current');
    historyDetail = false;
    manualPinned = true;
    artId = newArtId();
    art = {
      art_id: artId,
      title: '',
      topic: '',
      paras: [{ no: 1, role: 'body', text: '' }],
      chars: 0,
      manual: true,
      updatedAt: Date.now()
    };
    renderBlankEditor();
  }

  function switchTab(next) {
    if (next === tab && next === 'current' && !manualPinned && !historyDetail) return;
    if (mode === 'edit') { toast('先保存或取消这一篇'); return; }
    if (next === 'history') {
      setTabUI('history');
      renderHistoryList();
      return;
    }
    setTabUI('current');
    historyDetail = false;
    manualPinned = false;
    artId = '';
    mode = 'idle';
    // 立即按当前已知会话渲染，避免残留「历史 · MM.DD」视图或等待接口闪顿
    if (session && session.id) {
      var cached = loadCache(session.id);
      if (cached) {
        artId = 's' + session.id;
        cached.art_id = artId;
        renderArt(cached);
      } else if (session.enough) {
        renderReady();
      } else {
        renderIdle(true, session.turns);
      }
    } else {
      renderIdle(false, 0);
    }
    poll(true);
  }

  // ---------- 轮询会话 ----------

  function applySession(d) {
    if (tab === 'history' || manualPinned || mode === 'loading' || mode === 'edit') return;
    var next = null;
    if (d && d.found && d.session_id) {
      next = {
        id: Number(d.session_id),
        title: d.post_title || '',
        turns: Number(d.user_turns || 0),
        enough: !!d.enough
      };
    }
    var same = session && next && session.id === next.id;
    session = next;

    if (!session) {
      renderIdle(false, 0);
      return;
    }

    var cached = loadCache(session.id);
    if (cached) {
      artId = 's' + session.id;
      cached.art_id = artId;
      if (!findHistory(artId)) archiveArt(cached, artId);
      renderArt(cached);
      return;
    }

    if (same && mode === 'ready') return;
    if (session.enough) renderReady();
    else renderIdle(true, session.turns);
  }

  var pollSeq = 0;
  var pollInFlight = false;
  function poll(force) {
    if (tab === 'history' || manualPinned) return;
    if (pollInFlight && !force) return;
    var token = getToken(), sid = getSid();
    if (!token) {
      if (mode !== 'edit') renderIdle(false, 0);
      return;
    }
    var seq = ++pollSeq;
    pollInFlight = true;
    fetch(API + '/api/opinion/latest', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ token: token, chat_session_id: sid })
    }).then(function (r) { return r.json(); }).then(function (d) {
      if (seq !== pollSeq) return;
      applySession(d);
    }).catch(function () {}).then(function () {
      if (seq === pollSeq) pollInFlight = false;
    });
  }

  function startPoll() {
    poll();
    if (pollTimer) clearInterval(pollTimer);
    pollTimer = setInterval(function () {
      if (document.hidden) return;
      poll();
    }, 30000);
  }

  // ---------- 绑定 ----------

  function bind() {
    if (viewBtns) {
      viewBtns.addEventListener('click', function (e) {
        var btn = e.target.closest('.pc-op-btn');
        if (!btn) return;
        var act = btn.getAttribute('data-act');
        if (act === 'copy') copyText(btn);
        else if (act === 'edit') enterEdit();
        else if (act === 'share') exportImage(btn);
      });
    }
    if (saveBtn) saveBtn.addEventListener('click', function () { exitEdit(true); });
    if (cancelBtn) cancelBtn.addEventListener('click', function () { exitEdit(false); });
    if (tabNowBtn) tabNowBtn.addEventListener('click', function () { switchTab('current'); });
    if (tabHistoryBtn) tabHistoryBtn.addEventListener('click', function () { switchTab('history'); });
    if (newBtn) newBtn.addEventListener('click', newDraft);
    if (histNewBtn) histNewBtn.addEventListener('click', newDraft);

    if (stageEl) {
      stageEl.addEventListener('click', function (e) {
        var t = e.target;
        if (t.closest && t.closest('#pcOpEmptyWrite')) { newDraft(); return; }
        if (t.closest && t.closest('#pcOpEmptyHistory')) { switchTab('history'); return; }
        if (t.closest && t.closest('#pcOpHistBack')) { renderHistoryList(); return; }
        if (t.closest && t.closest('#pcOpHistEmptyNew')) { newDraft(); return; }
        var citeBtn = t.closest ? t.closest('#pcOpCiteBtn') : null;
        if (citeBtn) {
          var turn = Number(citeBtn.getAttribute('data-turn') || 0);
          var quote = citeBtn.getAttribute('data-quote') || '';
          try {
            document.dispatchEvent(new CustomEvent('tz:locate-turn', { detail: { turn: turn, quote: quote } }));
          } catch (err) {}
          toast('已在对话中为你定位原话');
          return;
        }
        var item = t.closest ? t.closest('.pc-op-hist-item') : null;
        if (item && item.getAttribute('data-id')) renderHistoryItem(item.getAttribute('data-id'));
      });
    }

    // 对话区更新后（用户发了一条）顺手刷新一次，轮询之外再补个即时感
    document.addEventListener('visibilitychange', function () {
      if (!document.hidden) poll();
    });
    document.addEventListener('tz:thought-refresh', function () {
      setTimeout(poll, 400);
    });
    document.addEventListener('tz:opinion-refresh', function () {
      setTimeout(poll, 250);
    });
  }

  function boot() {
    root = $('pcOpinion');
    if (!root) return;
    stageEl = $('pcOpStage');
    barEl = $('pcOpBar');
    countEl = $('pcOpCount');
    metaEl = $('pcOpMeta');
    viewBtns = $('pcOpBtnsView');
    editBtns = $('pcOpBtnsEdit');
    saveBtn = $('pcOpSave');
    cancelBtn = $('pcOpCancel');
    tabNowBtn = $('pcOpTabNow');
    tabHistoryBtn = $('pcOpTabHistory');
    histCountEl = $('pcOpHistCount');
    newBtn = $('pcOpNew');
    histBtns = $('pcOpBtnsHistory');
    histNewBtn = $('pcOpHistNew');
    seedHistoryFromCache();
    updateHistCount();
    bind();
    renderIdle(false);
    startPoll();
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', boot);
  } else {
    boot();
  }
})();
