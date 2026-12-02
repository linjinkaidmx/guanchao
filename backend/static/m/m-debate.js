/* 观潮 · 竖屏双席辩论剧场（手机端专属，复用 /api/roundtable/script 与 /api/debate/save） */
(function () {
  'use strict';

  var API = window.TZ_BASE || (location.pathname.indexOf('/guanchao') === 0 ? '/guanchao' : '');
  var TOKEN_KEY = 'zhiyi_account_token';
  var ACT_TITLES = ['第 1 幕 · 立论', '第 2 幕 · 驳论交锋', '第 3 幕 · 收束'];
  var ROLE_LABEL = { host: '刘看山 · 主持', life: '温言', structure: '执尺' };

  var stage = null;
  var open = false;
  var topic = null;
  var acts = [];
  var rawActs = [];
  var motion = '';
  var summary = null;
  var actIndex = 0;
  var lineIndex = 0;
  var waiting = false;
  var intro = false;
  var ended = false;
  var paused = false;
  var lineDone = false;
  var atActEnd = false;
  var timer = null;
  var holdTimer = null;
  var waitTimer = null;
  var loadToken = 0;
  var saved = false;
  var prevLine = null;
  var current = null;
  var streamIdx = 0;
  var streamText = '';
  var ui = {};

  function esc(s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  }
  function clean(s, limit) {
    var v = String(s == null ? '' : s).replace(/\s+/g, ' ').trim();
    if (limit && v.length > limit) v = v.slice(0, limit);
    return v;
  }
  function getToken() { try { return localStorage.getItem(TOKEN_KEY) || ''; } catch (e) { return ''; } }
  function clearTimers() {
    if (timer) { clearInterval(timer); timer = null; }
    if (holdTimer) { clearTimeout(holdTimer); holdTimer = null; }
    if (waitTimer) { clearInterval(waitTimer); waitTimer = null; }
  }

  function buildDom() {
    if (stage && stage.parentNode) stage.parentNode.removeChild(stage);
    stage = document.createElement('div');
    stage.className = 'm-db-stage';
    stage.id = 'mDebateStage';
    stage.setAttribute('role', 'dialog');
    stage.setAttribute('aria-modal', 'true');
    stage.setAttribute('aria-label', '双席辩论');
    stage.innerHTML =
      '<div class="m-db-top">' +
        '<div class="m-db-brand"><b>两边，坐下来说</b><span id="mDbAct">第 1 幕 · 立论</span></div>' +
        '<button type="button" class="m-db-close" id="mDbClose">退出 ×</button>' +
      '</div>' +
      '<div class="m-db-topic" id="mDbTopic"></div>' +
      '<div class="m-db-prog" id="mDbProg">' +
        '<span class="step on">● 立论</span><span class="ln"></span>' +
        '<span class="step">○ 驳论</span><span class="ln"></span>' +
        '<span class="step">○ 收束</span>' +
      '</div>' +
      '<div class="m-db-cast">' +
        '<div class="m-db-actor host active" id="mDbHost"><img src="img/kanshan-host.png" alt="刘看山"></div>' +
        '<div class="m-db-actor life dim" id="mDbLife"><img src="img/life-puppet.png" alt="温言"></div>' +
        '<div class="m-db-actor structure dim" id="mDbStruc"><img src="img/structure-puppet.png" alt="执尺"></div>' +
        '<span class="m-db-tag life" id="mDbTagLife">温言</span>' +
        '<span class="m-db-tag structure" id="mDbTagStruc">执尺</span>' +
      '</div>' +
      '<div class="m-db-lines" id="mDbLines"></div>' +
      '<div class="m-db-foot">' +
        '<span class="m-db-note" id="mDbNote">正在备场…</span>' +
        '<div class="m-db-btns">' +
          '<button type="button" class="m-db-btn ghost" id="mDbPause" style="display:none">暂停</button>' +
          '<button type="button" class="m-db-btn pri" id="mDbPrimary" disabled>备场中…</button>' +
        '</div>' +
      '</div>' +
      '<div class="m-db-summary" id="mDbSummary">' +
        '<div class="m-db-sum-head"><img src="img/kanshan-host.png" alt=""><div><h2>这场没有赢家</h2><p>只留下三件事，和一句还没回答的话。</p></div></div>' +
        '<div class="m-db-sum-row"><span class="m-db-sum-lbl g">共识</span><div class="m-db-sum-val" id="mDbCon"></div></div>' +
        '<div class="m-db-sum-row"><span class="m-db-sum-lbl">分歧</span><div class="m-db-sum-val" id="mDbClash"></div></div>' +
        '<div class="m-db-sum-row"><span class="m-db-sum-lbl au">还没回答</span><div class="m-db-sum-val" id="mDbUnres"></div></div>' +
        '<div class="m-db-sum-acts">' +
          '<button type="button" class="pri" id="mDbSave">✓ 收进思考档案</button>' +
          '<button type="button" class="sec" id="mDbBack">回到对话继续聊</button>' +
        '</div>' +
      '</div>';
    document.body.appendChild(stage);
    ui = {
      act: stage.querySelector('#mDbAct'),
      topic: stage.querySelector('#mDbTopic'),
      steps: stage.querySelectorAll('#mDbProg .step'),
      actors: {
        host: stage.querySelector('#mDbHost'),
        life: stage.querySelector('#mDbLife'),
        structure: stage.querySelector('#mDbStruc')
      },
      tagLife: stage.querySelector('#mDbTagLife'),
      tagStruc: stage.querySelector('#mDbTagStruc'),
      lines: stage.querySelector('#mDbLines'),
      note: stage.querySelector('#mDbNote'),
      pause: stage.querySelector('#mDbPause'),
      primary: stage.querySelector('#mDbPrimary'),
      con: stage.querySelector('#mDbCon'),
      clash: stage.querySelector('#mDbClash'),
      unres: stage.querySelector('#mDbUnres'),
      save: stage.querySelector('#mDbSave'),
      back: stage.querySelector('#mDbBack'),
      close: stage.querySelector('#mDbClose')
    };
    ui.close.addEventListener('click', close);
    ui.back.addEventListener('click', close);
    ui.primary.addEventListener('click', onPrimary);
    ui.pause.addEventListener('click', togglePause);
    ui.save.addEventListener('click', saveDebate);
    ui.lines.addEventListener('click', function () {
      if (!waiting && !intro && !ended && lineDone) advance();
    });
    requestAnimationFrame(function () { if (stage) stage.classList.add('open'); });
  }

  function setStep(idx) {
    Array.prototype.forEach.call(ui.steps || [], function (el, i) {
      el.classList.toggle('on', i <= idx);
      el.textContent = (i <= idx ? '● ' : '○ ') + ['立论', '驳论', '收束'][i];
    });
  }
  function setActiveRole(role) {
    ['host', 'life', 'structure'].forEach(function (r) {
      var el = ui.actors && ui.actors[r];
      if (!el) return;
      el.classList.toggle('active', r === role);
      el.classList.toggle('dim', r !== role);
    });
    if (ui.tagLife) {
      ui.tagLife.classList.toggle('on', role === 'life');
      ui.tagLife.textContent = role === 'life' ? '温言 · 发言中' : '温言';
    }
    if (ui.tagStruc) {
      ui.tagStruc.classList.toggle('on', role === 'structure');
      ui.tagStruc.textContent = role === 'structure' ? '执尺 · 发言中' : '执尺';
    }
  }

  function renderCards(activeText) {
    if (!ui.lines) return;
    var html = '';
    if (prevLine) {
      html += '<div class="m-db-card" data-role="' + esc(prevLine.role || 'host') + '"><div class="m-db-who"><i></i>' + esc(ROLE_LABEL[prevLine.role] || '上一句') + ' · 上一句</div>' +
        '<div class="m-db-txt">' + esc(prevLine.text) + '</div></div>';
    }
    if (current) {
      html += '<div class="m-db-card active" data-role="' + esc(current.role || 'host') + '"><div class="m-db-who"><i></i>' + esc(ROLE_LABEL[current.role] || '') + '</div>' +
        '<div class="m-db-txt" id="mDbActiveTxt">' + esc(activeText != null ? activeText : current.text) + '</div></div>';
    }
    ui.lines.innerHTML = html;
    ui.lines.scrollTop = ui.lines.scrollHeight;
  }

  function showLoading() {
    waiting = true; intro = false; ended = false;
    clearTimers();
    if (ui.topic) ui.topic.textContent = topic ? '「' + topic.title + '」' : '';
    setStep(0);
    setActiveRole('host');
    var steps = [
      { msg: '法官正在提炼唯一辩题与举证责任…', note: '步骤 1/4 · 界定双方核心争点', step: 0 },
      { msg: '「温言」与「执尺」正在准备立论…', note: '步骤 2/4 · 两席独立上下文准备中', step: 0 },
      { msg: '两席正在展开驳论与交叉质询…', note: '步骤 3/4 · 互抓漏洞与代价盲区', step: 1 },
      { msg: '正在整理共识、分歧与未决问题…', note: '步骤 4/4 · 即将开台（约 20–30 秒）', step: 2 }
    ];
    var i = 0;
    prevLine = null;
    current = { role: 'host', text: steps[0].msg };
    renderCards(steps[0].msg);
    if (ui.note) ui.note.textContent = steps[0].note;
    if (ui.primary) { ui.primary.textContent = '备场中…'; ui.primary.disabled = true; }
    if (ui.pause) ui.pause.style.display = 'none';
    waitTimer = setInterval(function () {
      if (!waiting || !open) { clearTimers(); return; }
      i = Math.min(steps.length - 1, i + 1);
      setStep(steps[i].step);
      current = { role: 'host', text: steps[i].msg };
      renderCards(steps[i].msg);
      if (ui.note) ui.note.textContent = steps[i].note;
    }, 6500);
  }

  function normalizeActs(data) {
    var raw = data && data.acts;
    if (!Array.isArray(raw)) return [];
    var out = [];
    for (var i = 0; i < raw.length && i < 4; i++) {
      var lines = [];
      ((raw[i] && raw[i].lines) || []).slice(0, 10).forEach(function (l) {
        var r = String((l && l.role) || '').toLowerCase();
        var t = clean(l && l.text, 220);
        if ((r === 'host' || r === 'life' || r === 'structure') && t) lines.push({ role: r, text: t });
      });
      if (lines.length) out.push({ title: clean(raw[i].title, 18), lines: lines });
    }
    return out;
  }

  function prepareActs(raw) {
    function pick(a, hc, sc) {
      var h = a.lines.filter(function (x) { return x.role === 'host'; }).slice(0, hc);
      var l = a.lines.filter(function (x) { return x.role === 'life'; }).slice(0, sc);
      var s = a.lines.filter(function (x) { return x.role === 'structure'; }).slice(0, sc);
      var keep = new Set(h.concat(l, s));
      return { title: a.title, lines: a.lines.filter(function (x) { return keep.has(x); }) };
    }
    if (raw.length >= 4) return [pick(raw[0], 1, 2), pick(raw[1], 1, 2), pick(raw[3], 2, 2)];
    if (raw.length === 3) return raw.map(function (a) { return pick(a, 2, 2); });
    return [];
  }

  function showIntro(data, raw) {
    clearTimers();
    waiting = false; intro = true; ended = false;
    rawActs = raw;
    acts = prepareActs(raw);
    if (!acts.length) { showError('这场还缺一边，先回评论区看看。'); return; }
    motion = clean(data && data.motion, 90) || clean(topic && topic.title, 80);
    var s = (data && data.summary) || {};
    summary = {
      consensus: clean(s.consensus, 90) || '两边都承认，这件事不能只用一句对错说完。',
      clash: clean(s.clash, 90) || '一边先看眼前的人，一边先看长期的规则。',
      unresolved: clean(s.unresolved, 90) || '如果只能先改一处，你会先改规则，还是先补那个人的退路？'
    };
    if (ui.topic) ui.topic.textContent = motion;
    setStep(0);
    setActiveRole('host');
    prevLine = null;
    current = (acts[0] && acts[0].lines && acts[0].lines[0]) || { role: 'host', text: '两边已经坐定，先听他们各自把话立住。' };
    renderCards(current.text);
    if (ui.note) ui.note.textContent = '两边已就位，点一下开台';
    if (ui.primary) { ui.primary.textContent = '点一下，开台'; ui.primary.disabled = false; }
    if (ui.pause) ui.pause.style.display = 'none';
  }

  function showError(msg) {
    clearTimers();
    waiting = false; intro = false; ended = true;
    prevLine = null;
    current = { role: 'host', text: msg || '这场暂时没开成，先回对话看看。' };
    renderCards(current.text);
    if (ui.note) ui.note.textContent = '没有硬造立场';
    if (ui.primary) { ui.primary.textContent = '返回对话'; ui.primary.disabled = false; }
    if (ui.pause) ui.pause.style.display = 'none';
  }

  function playLine() {
    clearTimers();
    var act = acts[actIndex];
    var line = act && act.lines[lineIndex];
    if (!line) { showSummary(); return; }
    if (current && !intro) prevLine = current;
    current = line;
    intro = false; paused = false; lineDone = false; atActEnd = false;
    streamIdx = 0; streamText = line.text;
    if (ui.act) ui.act.textContent = ACT_TITLES[actIndex] || ACT_TITLES[0];
    setStep(actIndex);
    setActiveRole(line.role);
    renderCards('');
    if (ui.note) ui.note.textContent = '轻点气泡或按继续';
    if (ui.primary) { ui.primary.textContent = '正在说…'; ui.primary.disabled = true; }
    if (ui.pause) { ui.pause.style.display = 'inline-block'; ui.pause.textContent = '暂停'; }
    startStream();
  }

  function startStream() {
    var stepMs = Math.max(18, Math.min(36, 1300 / Math.max(28, streamText.length)));
    timer = setInterval(function () {
      streamIdx += 1;
      var el = document.getElementById('mDbActiveTxt');
      if (el) el.textContent = streamText.slice(0, streamIdx);
      if (streamIdx >= streamText.length) {
        clearInterval(timer); timer = null;
        lineDone = true;
        var act = acts[actIndex];
        var isLast = act && lineIndex >= act.lines.length - 1;
        if (isLast) {
          atActEnd = true;
          if (ui.primary) {
            ui.primary.textContent = actIndex >= acts.length - 1 ? '看收束 ›' : '下一幕 ›';
            ui.primary.disabled = false;
          }
          if (ui.pause) ui.pause.style.display = 'none';
        } else {
          if (ui.primary) { ui.primary.textContent = '下一句 ›'; ui.primary.disabled = false; }
          holdTimer = setTimeout(function () {
            if (open && !paused && lineDone && !atActEnd) advance();
          }, 4200);
        }
      }
    }, stepMs);
  }

  function togglePause() {
    if (paused) {
      paused = false;
      if (ui.pause) ui.pause.textContent = '暂停';
      startStream();
      return;
    }
    if (timer) {
      clearInterval(timer); timer = null;
      paused = true;
      if (ui.pause) ui.pause.textContent = '继续';
      if (ui.primary) { ui.primary.textContent = '继续'; ui.primary.disabled = false; }
    }
  }

  function advance() {
    if (atActEnd) {
      if (actIndex >= acts.length - 1) showSummary();
      else { actIndex += 1; lineIndex = 0; playLine(); }
      return;
    }
    lineIndex += 1;
    playLine();
  }

  function onPrimary() {
    if (waiting) return;
    if (ended) { close(); return; }
    if (intro) { actIndex = 0; lineIndex = 0; playLine(); return; }
    if (paused) { togglePause(); return; }
    if (lineDone) advance();
  }

  function showSummary() {
    clearTimers();
    ended = true;
    stage.classList.add('is-end');
    setStep(2);
    if (ui.act) ui.act.textContent = '第 3 幕 · 收束完成';
    if (ui.con) ui.con.textContent = summary.consensus;
    if (ui.clash) ui.clash.textContent = summary.clash;
    if (ui.unres) ui.unres.textContent = summary.unresolved;
  }

  function saveDebate() {
    if (saved || !summary) return;
    saved = true;
    if (ui.save) { ui.save.textContent = '正在收进思考档案…'; ui.save.disabled = true; }
    fetch(API + '/api/debate/save', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        token: getToken(),
        topic: topic ? topic.title : '',
        motion: motion,
        summary: summary,
        acts: rawActs
      })
    }).then(function (r) { return r.json(); }).then(function (d) {
      if (d && d.ok) {
        if (ui.save) ui.save.textContent = '✓ 已收进思考档案';
        document.dispatchEvent(new CustomEvent('tz:thought-refresh'));
      } else {
        saved = false;
        if (ui.save) { ui.save.textContent = '✓ 收进思考档案'; ui.save.disabled = false; }
      }
    }).catch(function () {
      saved = false;
      if (ui.save) { ui.save.textContent = '✓ 收进思考档案'; ui.save.disabled = false; }
    });
  }

  function fetchScript() {
    var tok = ++loadToken;
    var ready = (!getToken() && window.PCEnsureLogin) ? window.PCEnsureLogin() : Promise.resolve(true);
    ready.then(function () {
      if (tok !== loadToken || !open) return;
      return fetch(API + '/api/roundtable/script', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          token: getToken(),
          topic: topic.title,
          summary: topic.summary || '',
          url: topic.url || '',
          views: topic.views || []
        })
      }).then(function (r) { return r.json(); }).then(function (d) {
        if (tok !== loadToken || !open) return;
        var raw = normalizeActs(d);
        if (!raw.length) throw new Error('empty');
        showIntro(d, raw);
      });
    }).catch(function () {
      if (tok !== loadToken || !open) return;
      showError('这场暂时没凑齐两股观点，先回对话聊聊。');
    });
  }

  function close() {
    if (!open) return;
    open = false; loadToken += 1; clearTimers();
    var node = stage; stage = null;
    if (node) {
      node.classList.remove('open');
      setTimeout(function () { if (node && node.parentNode) node.parentNode.removeChild(node); }, 280);
    }
  }

  function start(ctx) {
    if (!ctx || !ctx.title) return;
    if (open) close();
    topic = { title: clean(ctx.title, 100), summary: clean(ctx.summary, 700), url: clean(ctx.url, 300), views: ctx.views || [] };
    acts = []; rawActs = []; prevLine = null; current = null; saved = false; open = true;
    buildDom();
    showLoading();
    fetchScript();
  }

  window.TZDebate = { start: start, close: close, isOpen: function () { return open; } };
})();
