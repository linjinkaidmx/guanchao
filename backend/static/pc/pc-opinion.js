/* 右栏 · 观点成形
   读完一篇帖子的共思对话后，把用户说过的判断收成一篇短文：
   复制文字 / 编辑正文 / 生成竖版长图保存到电脑。
   独立于 chat.js：只读 localStorage 里的 token 与会话 id，不改对话逻辑。 */
(function () {
  'use strict';

  var API = window.TZ_BASE || (location.pathname.indexOf('/tongzhou') === 0 ? '/tongzhou' : '');
  var TOKEN_KEY = 'zhiyi_account_token';
  var SID_KEY = 'zhiyi_m_chat_sid';
  var CACHE_PREFIX = 'tz_opinion_art_';
  var FONT = '"PingFang SC","Microsoft YaHei","Hiragino Sans GB","Noto Sans CJK SC",sans-serif';

  var root, stageEl, barEl, countEl, metaEl, viewBtns, editBtns, saveBtn, cancelBtn;
  var art = null;           // 当前稿件
  var snapshot = null;      // 编辑前快照
  var session = null;       // {id, title, turns}
  var mode = 'idle';        // idle | ready | loading | done | edit
  var busy = false;
  var pollTimer = 0;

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

  function setMeta(text) {
    if (metaEl) metaEl.textContent = text || '这一轮';
  }

  function showBar(on, editing) {
    if (!barEl) return;
    barEl.hidden = !on;
    if (viewBtns) viewBtns.hidden = !!editing;
    if (editBtns) editBtns.hidden = !editing;
  }

  function renderIdle(hint) {
    mode = 'idle';
    art = null;
    setMeta('这一轮');
    showBar(false);
    if (!stageEl) return;
    stageEl.innerHTML =
      '<div class="pc-op-empty"><b>' + (hint ? '再聊两轮' : '还没有成形') + '</b><p>'
      + (hint
        ? '等你说够自己的想法，这里会替你收成一篇 400 字左右的观点。'
        : '和刘看山读完一篇帖子、聊到有自己的判断之后，这里会收出一篇能发出去的观点。')
      + '</p></div>';
    stageEl.scrollTop = 0;
  }

  function renderReady() {
    mode = 'ready';
    art = null;
    setMeta('待整理');
    showBar(false);
    if (!stageEl) return;
    var title = (session && session.title) || '这篇帖子';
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
    setMeta('正在收束');
    showBar(false);
    if (!stageEl) return;
    stageEl.innerHTML =
      '<div class="pc-op-skel"><i></i><i></i><i></i><i></i>'
      + '<b>刘看山在读你刚才说过的话</b></div>';
    stageEl.scrollTop = 0;
  }

  function renderArt(data) {
    if (!stageEl || !data || !data.paras || !data.paras.length) {
      renderReady();
      return;
    }
    mode = 'done';
    art = data;
    setMeta('已成形');
    showBar(true, false);

    var html = '';
    if (data.topic) html += '<p class="pc-op-topic">' + esc(data.topic) + '</p>';
    html += '<h3 class="pc-op-title" id="pcOpTitle">' + esc(data.title) + '</h3>';
    html += '<div class="pc-op-body" id="pcOpBody">';
    data.paras.forEach(function (p) {
      html += '<p data-no="' + esc(p.no) + '">' + esc(p.text) + '</p>';
    });
    html += '</div>';
    if (data.source && data.source.quote) {
      html += '<p class="pc-op-src">来自你第 ' + esc(data.source.turn) + ' 轮说的'
        + '<em>「' + esc(data.source.quote) + '」</em></p>';
    }
    stageEl.innerHTML = html;
    stageEl.scrollTop = 0;
    updateCount(countBody());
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
    showBar(true, true);
    setMeta('编辑中');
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

  function exitEdit(keep) {
    var titleEl = $('pcOpTitle');
    var body = $('pcOpBody');
    if (body) body.removeEventListener('input', onEditInput);

    if (!keep && snapshot) {
      var back = JSON.parse(JSON.stringify(snapshot));
      snapshot = null;
      renderArt(back);
      return;
    }
    if (titleEl) art.title = (titleEl.textContent || '').replace(/\s+/g, ' ').trim() || art.title;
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
    snapshot = null;
    if (session && session.id) saveCache(session.id, art);
    var current = art;
    art = null;
    renderArt(current);
    toast('已保存');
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
    return String(s || '观点').replace(/[\\/:*?"<>|\s]+/g, '').slice(0, 20) || '观点';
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

  // ---------- 轮询会话 ----------

  function applySession(d) {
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

    if (mode === 'loading' || mode === 'edit') return;

    if (!session) {
      if (mode !== 'idle') renderIdle(false);
      return;
    }

    var cached = loadCache(session.id);
    if (cached) { renderArt(cached); return; }

    if (same && mode === 'ready') return;
    if (session.enough) renderReady();
    else renderIdle(true);
  }

  function poll() {
    var token = getToken(), sid = getSid();
    if (!token) { if (mode !== 'done' && mode !== 'edit') renderIdle(false); return; }
    fetch(API + '/api/opinion/latest', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ token: token, chat_session_id: sid })
    }).then(function (r) { return r.json(); }).then(applySession).catch(function () {});
  }

  function startPoll() {
    poll();
    if (pollTimer) clearInterval(pollTimer);
    pollTimer = setInterval(function () {
      if (document.hidden) return;
      poll();
    }, 15000);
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

    // 对话区更新后（用户发了一条）顺手刷新一次，轮询之外再补个即时感
    document.addEventListener('visibilitychange', function () {
      if (!document.hidden) poll();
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
