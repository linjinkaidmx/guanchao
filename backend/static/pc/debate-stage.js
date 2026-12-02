/* 观潮 · 双席辩论舞台（PC）
   独立于首页和阅读器：只读评论数据、请求剧本、在页面最上层开一场。
   不修改首页 / 书页 / 聊天气泡的任何现有布局。 */
(function () {
  'use strict';

  var API = window.TZ_BASE || (location.pathname.indexOf('/guanchao') === 0 ? '/guanchao' : '');
  var TOKEN_KEY = 'zhiyi_account_token';
  var ACT_TITLES = ['第 1 幕 · 立论', '第 2 幕 · 驳论', '第 3 幕 · 收束'];
  var ACT_LABELS = ['立论', '驳论', '收束'];

  var stage = null;
  var open = false;
  var topic = null;
  var rawActs = [];
  var acts = [];
  var motion = '';
  var summary = null;
  var actIndex = 0;
  var lineIndex = 0;
  var current = null;
  var waiting = false;
  var intro = false;
  var ended = false;
  var paused = false;
  var lineDone = false;
  var atActEnd = false;
  var streamIndex = 0;
  var streamText = '';
  var timer = null;
  var holdTimer = null;
  var waitTimer = null;
  var loadToken = 0;
  var saved = false;
  var last = { host: '', life: '', structure: '' };
  var ui = {};
  var toastTimer = null;

  function esc(value) {
    return String(value == null ? '' : value).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  }

  function clean(value, limit) {
    var s = String(value == null ? '' : value).replace(/\s+/g, ' ').trim();
    s = s.replace(/([？?！!])。/g, '$1').replace(/。。/g, '。');
    if (limit && s.length > limit) s = s.slice(0, limit);
    return s;
  }

  function getToken() {
    try { return localStorage.getItem(TOKEN_KEY) || ''; } catch (e) { return ''; }
  }

  function clearTimers() {
    if (timer) { clearInterval(timer); timer = null; }
    if (holdTimer) { clearTimeout(holdTimer); holdTimer = null; }
    if (waitTimer) { clearInterval(waitTimer); waitTimer = null; }
  }

  function setProgress(index) {
    Array.prototype.forEach.call(ui.steps || [], function (step, i) {
      step.classList.toggle('on', i <= index);
    });
  }

  function setBubble(role, text, state) {
    var bubble = ui.bubbles && ui.bubbles[role];
    if (!bubble) return;
    var textEl = bubble.querySelector('.text');
    if (textEl) textEl.textContent = text || '';
    bubble.classList.remove('show', 'active', 'dim');
    if (state !== 'hidden') bubble.classList.add('show');
    if (state === 'active') bubble.classList.add('active');
    if (state === 'dim') bubble.classList.add('dim');
  }

  function setActor(role, state) {
    var actor = ui.actors && ui.actors[role];
    if (!actor) return;
    actor.classList.remove('active', 'dim', 'retreat');
    if (state) actor.classList.add(state);
  }

  function showToast(text) {
    if (!ui.toast) return;
    ui.toast.textContent = text || '';
    ui.toast.classList.add('show');
    if (toastTimer) clearTimeout(toastTimer);
    toastTimer = setTimeout(function () { ui.toast.classList.remove('show'); }, 2400);
  }

  function setBottom(note, primary, opts) {
    if (!ui.bottom) return;
    ui.bottom.classList.remove('hide');
    if (ui.note) ui.note.textContent = note || '';
    if (ui.primary) {
      ui.primary.textContent = primary || '继续';
      ui.primary.disabled = !!(opts && opts.disabled);
      ui.primary.classList.remove('hide');
    }
    if (ui.pause) {
      ui.pause.classList.toggle('hide', !(opts && opts.pause));
      ui.pause.textContent = opts && opts.pauseText ? opts.pauseText : '暂停';
    }
    if (ui.question) ui.question.classList.toggle('hide', !(opts && opts.question));
    if (opts && opts.hide) ui.bottom.classList.add('hide');
  }

  function buildDom() {
    if (stage && stage.parentNode) stage.parentNode.removeChild(stage);
    stage = document.createElement('div');
    stage.className = 'tz-debate-stage';
    stage.id = 'tzDebateStage';
    stage.setAttribute('role', 'dialog');
    stage.setAttribute('aria-modal', 'true');
    stage.setAttribute('aria-label', '双席辩论');
    stage.innerHTML =
      '<div class="tz-db-veil"></div>' +
      '<div class="tz-db-top">' +
        '<div class="tz-db-brand"><b>两边，坐下来说</b><span>本场只抽两股最强观点，不代表全部</span></div>' +
        '<div class="tz-db-meta"><strong id="tzDbAct">第 1 幕 · 立论</strong><i></i><em>旁听</em></div>' +
        '<button class="tz-db-close" type="button" id="tzDbClose" aria-label="退出辩论">退出 ×</button>' +
      '</div>' +
      '<div class="tz-db-topic" id="tzDbTopic"></div>' +
      '<div class="tz-db-progress" id="tzDbProgress">' +
        '<div class="step on"><span class="dot"></span><span>立论</span></div>' +
        '<div class="line"></div>' +
        '<div class="step"><span class="dot"></span><span>驳论</span></div>' +
        '<div class="line"></div>' +
        '<div class="step"><span class="dot"></span><span>收束</span></div>' +
      '</div>' +
      '<div class="tz-db-floor"></div>' +
      '<div class="tz-db-actor host"><img src="img/kanshan-host.png" alt="刘看山"><div class="tz-db-actor-tag"><b>刘看山</b><span>本场主持</span></div></div>' +
      '<div class="tz-db-actor life"><img src="img/life-puppet.png" alt="温言"><div class="tz-db-actor-tag"><b>温言</b></div></div>' +
      '<div class="tz-db-actor structure"><img src="img/structure-puppet.png" alt="执尺"><div class="tz-db-actor-tag"><b>执尺</b></div></div>' +
      '<div class="tz-db-bubble host" data-role="host"><div class="who"><i></i>刘看山 · 主持</div><div class="text"></div><span class="hint"></span></div>' +
      '<div class="tz-db-bubble life" data-role="life"><div class="who"><i></i>温言</div><div class="text"></div><span class="hint"></span></div>' +
      '<div class="tz-db-bubble structure" data-role="structure"><div class="who"><i></i>执尺</div><div class="text"></div><span class="hint"></span></div>' +
      '<div class="tz-db-bottom" id="tzDbBottom">' +
        '<span class="note" id="tzDbNote"></span>' +
        '<button class="tz-db-btn primary" type="button" id="tzDbPrimary">点一下，开台</button>' +
        '<button class="tz-db-btn ghost hide" type="button" id="tzDbPause">暂停</button>' +
      '</div>' +
      '<div class="tz-db-summary" id="tzDbSummary" aria-live="polite">' +
        '<div class="tz-db-summary-head"><img src="img/kanshan-host.png" alt=""><div><h2>这场没有赢家</h2><p>只留下三件事，和一句还没回答的话。</p></div></div>' +
        '<div class="tz-db-summary-divider"></div>' +
        '<div class="tz-db-summary-row"><div class="label">共识</div><div class="value" id="tzDbConsensus"></div></div>' +
        '<div class="tz-db-summary-row"><div class="label">分歧</div><div class="value" id="tzDbClash"></div></div>' +
        '<div class="tz-db-summary-row"><div class="label">还没回答</div><div class="value" id="tzDbUnresolved"></div></div>' +
        '<div class="tz-db-summary-actions">' +
          '<button class="primary" type="button" id="tzDbSave">收进思考档案</button>' +
          '<button class="ghost" type="button" id="tzDbBack">回到这一条</button>' +
        '</div>' +
      '</div>' +
      '<div class="tz-db-summary-foot" id="tzDbSummaryFoot">本场只抽两股最强观点，不代表全部 · 没有输赢，只把分歧摆清楚</div>' +
      '<div class="tz-db-toast" id="tzDbToast"></div>';
    document.body.appendChild(stage);
    document.body.classList.add('tz-debate-open');

    ui = {
      stage: stage,
      topic: stage.querySelector('#tzDbTopic'),
      act: stage.querySelector('#tzDbAct'),
      steps: stage.querySelectorAll('.tz-db-progress .step'),
      bubbles: {
        host: stage.querySelector('.tz-db-bubble[data-role="host"]'),
        life: stage.querySelector('.tz-db-bubble[data-role="life"]'),
        structure: stage.querySelector('.tz-db-bubble[data-role="structure"]')
      },
      actors: {
        host: stage.querySelector('.tz-db-actor.host'),
        life: stage.querySelector('.tz-db-actor.life'),
        structure: stage.querySelector('.tz-db-actor.structure')
      },
      bottom: stage.querySelector('#tzDbBottom'),
      note: stage.querySelector('#tzDbNote'),
      primary: stage.querySelector('#tzDbPrimary'),
      pause: stage.querySelector('#tzDbPause'),
      question: stage.querySelector('#tzDbQuestion'),
      summary: stage.querySelector('#tzDbSummary'),
      summaryFoot: stage.querySelector('#tzDbSummaryFoot'),
      consensus: stage.querySelector('#tzDbConsensus'),
      clash: stage.querySelector('#tzDbClash'),
      unresolved: stage.querySelector('#tzDbUnresolved'),
      save: stage.querySelector('#tzDbSave'),
      back: stage.querySelector('#tzDbBack'),
      toast: stage.querySelector('#tzDbToast'),
      close: stage.querySelector('#tzDbClose')
    };

    ui.close.addEventListener('click', function (e) { e.preventDefault(); close(); });
    ui.back.addEventListener('click', function (e) { e.preventDefault(); close(); });
    ui.primary.addEventListener('click', onPrimary);
    ui.pause.addEventListener('click', togglePause);
    ui.save.addEventListener('click', saveDebate);
    Array.prototype.forEach.call(stage.querySelectorAll('.tz-db-bubble'), function (bubble) {
      bubble.addEventListener('click', function () {
        var role = bubble.getAttribute('data-role');
        if (current && current.role === role) {
          if (timer) togglePause();
          else if (lineDone) advance();
        }
      });
    });

    requestAnimationFrame(function () {
      if (stage) stage.classList.add('open');
    });
  }

  function showLoading() {
    waiting = true;
    intro = false;
    ended = false;
    clearTimers();
    stage.classList.add('is-waiting');
    stage.classList.remove('is-end');
    if (ui.summary) ui.summary.classList.remove('show');
    if (ui.summaryFoot) ui.summaryFoot.classList.add('hide');
    setProgress(0);
    if (ui.act) ui.act.textContent = ACT_TITLES[0];
    if (ui.topic) ui.topic.textContent = topic && topic.title ? '「' + topic.title + '」' : '';
    setActor('host', 'active');
    setActor('life', 'dim');
    setActor('structure', 'dim');
    var stages = [
      { bubble: '法官正在提炼唯一辩题与举证责任…', note: '步骤 1/4 · 正在界定双方必须回答的核心争点。', step: 0 },
      { bubble: '「温言」与「执尺」正在准备一辩立论…', note: '步骤 2/4 · 两席在独立上下文中各自立住主张。', step: 0 },
      { bubble: '两席正在展开二辩驳论与交叉质询…', note: '步骤 3/4 · 先接住对方最强点，再拆前提与代价。', step: 1 },
      { bubble: '正在整理共识、分歧与还没回答的问题…', note: '步骤 4/4 · 即将开台，多席推演约需 20–30 秒。', step: 2 }
    ];
    var idx = 0;
    setBubble('host', stages[0].bubble, 'active');
    setBubble('life', '', 'hidden');
    setBubble('structure', '', 'hidden');
    setBottom(stages[0].note, '备场中…', { disabled: true, hide: false });
    waitTimer = setInterval(function () {
      if (!waiting || !open || !stage) { clearTimers(); return; }
      idx = Math.min(stages.length - 1, idx + 1);
      setProgress(stages[idx].step);
      setBubble('host', stages[idx].bubble, 'active');
      setBottom(stages[idx].note, '备场中…', { disabled: true, hide: false });
    }, 6500);
  }

  function showError(message) {
    clearTimers();
    waiting = false;
    if (ui.summary) ui.summary.classList.remove('show');
    if (ui.summaryFoot) ui.summaryFoot.classList.add('hide');
    if (ui.topic) ui.topic.textContent = topic && topic.title ? '「' + topic.title + '」' : '';
    setActor('host', 'active');
    setBubble('host', message || '这场还缺一边，先去评论区看看。', 'active');
    setBubble('life', '', 'hidden');
    setBubble('structure', '', 'hidden');
    setBottom('这一场没有硬造。两边都有人时，再开台。', '回到这一条', {
      pause: false, question: false, disabled: false
    });
    ui.primary.onclick = function (e) {
      e.preventDefault();
      close();
    };
  }

  function normalizeActs(data) {
    var raw = data && data.acts;
    if (!raw || Object.prototype.toString.call(raw) !== '[object Array]') return [];
    var out = [];
    for (var i = 0; i < raw.length && i < 4; i++) {
      var act = raw[i] || {};
      var lines = [];
      var rawLines = act.lines || [];
      for (var j = 0; j < rawLines.length && j < 10; j++) {
        var line = rawLines[j] || {};
        var role = String(line.role || '').toLowerCase();
        var text = clean(line.text, 100);
        if ((role !== 'host' && role !== 'life' && role !== 'structure') || !text) continue;
        lines.push({ role: role, text: text });
      }
      if (lines.length) out.push({ title: clean(act.title, 18), lines: lines });
    }
    return out;
  }

  function takeAct(act, hostCap, sideCap, hostFromEnd) {
    if (!act || !act.lines) return { title: '', lines: [] };
    var hostLines = act.lines.filter(function (l) { return l.role === 'host'; });
    hostLines = hostFromEnd ? hostLines.slice(-hostCap) : hostLines.slice(0, hostCap);
    var lifeLines = act.lines.filter(function (l) { return l.role === 'life'; }).slice(0, sideCap);
    var structureLines = act.lines.filter(function (l) { return l.role === 'structure'; }).slice(0, sideCap);
    var keep = new Set();
    hostLines.concat(lifeLines, structureLines).forEach(function (l) { keep.add(l); });
    var lines = act.lines.filter(function (l) { return keep.has(l); });
    return { title: act.title || '', lines: lines };
  }

  function prepareActs(raw) {
    var source = raw || [];
    if (source.length >= 4) {
      return [
        takeAct(source[0], 1, 2, false),
        takeAct(source[1], 1, 2, false),
        takeAct(source[3], 2, 2, true)
      ];
    }
    if (source.length === 3) {
      return source.map(function (a) { return takeAct(a, 2, 2, false); });
    }
    return [];
  }

  function readSummary(data, raw) {
    var s = (data && data.summary) || {};
    var closing = raw && raw[3] ? raw[3].lines.filter(function (l) { return l.role === 'host'; }) : [];
    var consensus = clean(s.consensus, 80);
    var clash = clean(s.clash, 80);
    var unresolved = clean(s.unresolved, 80);
    if (!consensus) consensus = '两边都承认，这件事不能只用一句对错说完。';
    if (!clash) clash = closing[0] ? clean(closing[0].text, 80) : '一边先看眼前的人，一边先看长期的规则。';
    if (!unresolved) unresolved = closing.length ? clean(closing[closing.length - 1].text, 80) : '如果只能改一处，你会先改规则，还是先补那个人的退路？';
    return { consensus: consensus, clash: clash, unresolved: unresolved };
  }

  function showIntro(data, raw) {
    clearTimers();
    waiting = false;
    intro = true;
    ended = false;
    stage.classList.remove('is-waiting');
    stage.classList.remove('is-end');
    rawActs = raw;
    acts = prepareActs(raw);
    if (!acts.length) {
      showError('这场还缺一边，先去评论区看看。');
      return;
    }
    motion = clean(data && data.motion, 90) || clean(topic && topic.title, 80);
    summary = readSummary(data, raw);
    if (ui.topic) ui.topic.textContent = motion;
    if (ui.act) ui.act.textContent = ACT_TITLES[0];
    setProgress(0);
    setActor('host', 'active');
    setActor('life', 'dim');
    setActor('structure', 'dim');
    last = { host: '', life: '', structure: '' };
    var first = acts[0] && acts[0].lines ? acts[0].lines : [];
    first.forEach(function (line) {
      if (!last[line.role]) last[line.role] = line.text;
    });
    setBubble('host', last.host || '两边已经坐定，先听他们各自把话立住。', 'active');
    setBubble('life', last.life || '', last.life ? 'dim' : 'hidden');
    setBubble('structure', last.structure || '', last.structure ? 'dim' : 'hidden');
    setBottom('两边已经坐定，先听他们各自把话立住。', '点一下，开台', {
      pause: false, question: false, disabled: false
    });
    ui.primary.onclick = null;
    if (ui.summary) ui.summary.classList.remove('show');
    if (ui.summaryFoot) ui.summaryFoot.classList.add('hide');
  }

  function fetchScript() {
    var token = ++loadToken;
    var ready = (!getToken() && window.PCEnsureLogin) ? window.PCEnsureLogin() : Promise.resolve(true);
    ready.then(function () {
      if (token !== loadToken || !open || !stage) return;
      var body = {
        topic: topic.title,
        url: topic.url || '',
        summary: topic.summary || '',
        views: topic.views || []
      };
      var auth = getToken();
      if (auth) body.token = auth;
      return fetch(API + '/api/roundtable/script', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body)
      }).then(function (r) { return r.json(); }).then(function (data) {
        if (token !== loadToken || !open || !stage) return;
        var raw = normalizeActs(data);
        if (!raw.length) throw new Error((data && data.error) || 'empty');
        showIntro(data, raw);
      });
    }).catch(function () {
      if (token !== loadToken || !open || !stage) return;
      showError('这场还缺一边，先去评论区看看。');
    });
  }

  function updateMeta() {
    if (ui.act) ui.act.textContent = ACT_TITLES[actIndex] || ACT_TITLES[0];
    setProgress(actIndex);
  }

  function startAct(index) {
    if (!open || !stage) return;
    if (!acts[index]) { showSummary(); return; }
    clearTimers();
    actIndex = index;
    lineIndex = 0;
    current = null;
    intro = false;
    waiting = false;
    ended = false;
    paused = false;
    lineDone = false;
    atActEnd = false;
    stage.classList.remove('is-waiting', 'is-end');
    if (ui.summary) ui.summary.classList.remove('show');
    if (ui.summaryFoot) ui.summaryFoot.classList.add('hide');
    updateMeta();
    playLine();
  }

  function playLine() {
    if (!open || !stage) return;
    var act = acts[actIndex];
    var line = act && act.lines[lineIndex];
    if (!line) { showSummary(); return; }
    current = line;
    lineDone = false;
    atActEnd = false;
    paused = false;
    streamIndex = 0;
    streamText = line.text;
    clearTimers();
    last[line.role] = line.text;

    ['host', 'life', 'structure'].forEach(function (role) {
      var bubble = ui.bubbles[role];
      if (!bubble) return;
      bubble.classList.remove('active', 'dim');
      if (!last[role]) bubble.classList.remove('show');
    });

    if (line.role === 'host') {
      setActor('host', 'active');
      setActor('life', 'dim');
      setActor('structure', 'dim');
    } else if (line.role === 'life') {
      setActor('host', 'dim');
      setActor('life', 'active');
      setActor('structure', 'retreat');
    } else {
      setActor('host', 'dim');
      setActor('life', 'retreat');
      setActor('structure', 'active');
    }

    ['host', 'life', 'structure'].forEach(function (role) {
      if (!last[role]) { setBubble(role, '', 'hidden'); return; }
      setBubble(role, last[role], role === line.role ? 'active' : 'dim');
    });

    var bubble = ui.bubbles[line.role];
    var textEl = bubble && bubble.querySelector('.text');
    var hint = bubble && bubble.querySelector('.hint');
    if (textEl) textEl.textContent = '';
    if (hint) hint.textContent = '';
    if (bubble) bubble.classList.add('show', 'active');
    setBottom(
      line.role === 'host' ? '刘看山把这一轮往深处挪了一点。' :
      line.role === 'life' ? '温言正在说具体的代价。' :
      '执尺正在把代价推回规则。',
      '正在说…',
      { disabled: true, pause: true, question: actIndex > 0 }
    );
    if (ui.pause) ui.pause.textContent = '暂停';
    startStream();
  }

  function startStream() {
    if (!open || !stage || !current) return;
    var line = current;
    var bubble = ui.bubbles[line.role];
    var textEl = bubble && bubble.querySelector('.text');
    if (!bubble) return;
    if (timer) { clearInterval(timer); timer = null; }
    var step = Math.max(18, Math.min(38, 1400 / Math.max(30, streamText.length)));
    bubble.classList.remove('dim');
    bubble.classList.add('show', 'active');
    timer = setInterval(function () {
      streamIndex += 1;
      if (textEl) textEl.textContent = streamText.slice(0, streamIndex);
      if (streamIndex >= streamText.length) {
        clearInterval(timer);
        timer = null;
        finishLine();
      }
    }, step);
  }

  function finishLine() {
    if (!open || !stage || !current) return;
    var act = acts[actIndex];
    var isLast = act && lineIndex >= act.lines.length - 1;
    lineDone = true;
    if (isLast) {
      atActEnd = true;
      if (actIndex >= acts.length - 1) {
        setBottom('这一场说完了。没有输赢，只把分歧留在这里。', '看收束', {
          pause: false, question: false, disabled: false
        });
      } else {
        setBottom('这一轮说完了。点一下，进下一幕。', '下一幕', {
          pause: false, question: false, disabled: false
        });
      }
      return;
    }
    setBottom(
      current.role === 'host' ? '点一下，听下一位。' : '点一下，继续。',
      '继续',
      { disabled: false, pause: true, question: actIndex > 0 }
    );
    if (ui.pause) ui.pause.textContent = '暂停';
    holdTimer = setTimeout(function () {
      if (!open || paused || !lineDone || atActEnd) return;
      lineIndex += 1;
      playLine();
    }, Math.max(3200, Math.min(6500, (streamText || '').length * 70)));
  }

  function togglePause() {
    if (!open || !stage || !current) return;
    if (paused) {
      paused = false;
      startStream();
      if (ui.pause) ui.pause.textContent = '暂停';
      setBottom('接着听。', '继续', { disabled: true, pause: true, question: actIndex > 0 });
      return;
    }
    if (timer) {
      clearInterval(timer);
      timer = null;
      paused = true;
      var bubble = ui.bubbles[current.role];
      if (bubble) bubble.classList.add('dim');
      if (ui.pause) ui.pause.textContent = '继续';
      setBottom('已暂停。点一下「继续」接着听。', '继续', {
        disabled: false, pause: true, question: actIndex > 0
      });
    }
  }

  function onPrimary(e) {
    if (!open) return;
    if (e) { e.preventDefault(); e.stopPropagation(); }
    if (waiting) return;
    if (ended) { close(); return; }
    if (intro) { startAct(0); return; }
    if (paused) {
      paused = false;
      startStream();
      if (ui.pause) ui.pause.textContent = '暂停';
      setBottom('接着听。', '继续', { disabled: true, pause: true, question: actIndex > 0 });
      return;
    }
    if (timer) return;
    if (!lineDone) return;
    advance();
  }

  function advance() {
    if (waiting || intro || ended) return;
    if (atActEnd) {
      if (actIndex >= acts.length - 1) showSummary();
      else startAct(actIndex + 1);
      return;
    }
    if (lineIndex < acts[actIndex].lines.length - 1) {
      lineIndex += 1;
      playLine();
    }
  }

  function showSummary() {
    if (!open || !stage) return;
    clearTimers();
    ended = true;
    paused = false;
    current = null;
    stage.classList.add('is-end');
    stage.classList.remove('is-waiting');
    if (ui.bottom) ui.bottom.classList.add('hide');
    if (ui.summary) ui.summary.classList.add('show');
    if (ui.summaryFoot) ui.summaryFoot.classList.remove('hide');
    if (ui.consensus) ui.consensus.textContent = summary ? summary.consensus : '';
    if (ui.clash) ui.clash.textContent = summary ? summary.clash : '';
    if (ui.unresolved) ui.unresolved.textContent = summary ? summary.unresolved : '';
    if (ui.save) { ui.save.disabled = false; ui.save.textContent = '收进思考档案'; }
    saved = false;
  }

  function saveDebate() {
    if (!summary || saved) return;
    var token = getToken();
    if (!token) {
      showToast('登录后才能收进思考档案。');
      return;
    }
    if (ui.save) { ui.save.disabled = true; ui.save.textContent = '正在收…'; }
    fetch(API + '/api/debate/save', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        token: token,
        title: topic.title,
        motion: motion,
        question: summary.unresolved,
        source_title: topic.title,
        post_id: topic.postId || 0
      })
    }).then(function (r) { return r.json(); }).then(function (data) {
      if (!data || !data.ok) throw new Error((data && data.error) || 'save failed');
      saved = true;
      if (ui.save) { ui.save.disabled = true; ui.save.textContent = '已收进思考档案'; }
      showToast('已收进思考档案。');
      try { document.dispatchEvent(new CustomEvent('tz:thought-refresh')); } catch (e) {}
    }).catch(function (err) {
      if (ui.save) { ui.save.disabled = false; ui.save.textContent = '收进思考档案'; }
      showToast((err && err.message) || '档案暂时没打开。');
    });
  }

  function close() {
    if (!open) return;
    open = false;
    waiting = false;
    intro = false;
    ended = false;
    paused = false;
    loadToken += 1;
    clearTimers();
    if (toastTimer) { clearTimeout(toastTimer); toastTimer = null; }
    var node = stage;
    stage = null;
    if (node) {
      node.classList.remove('open');
      node.classList.add('closing');
      setTimeout(function () {
        if (node && node.parentNode) node.parentNode.removeChild(node);
      }, 280);
    }
    document.body.classList.remove('tz-debate-open');
    topic = null;
    acts = [];
    rawActs = [];
    current = null;
    summary = null;
    ui = {};
  }

  function start(ctx) {
    if (!ctx || !ctx.title) return;
    if (window.innerWidth <= 720) return;
    if (open) close();
    topic = {
      title: clean(ctx.title, 100),
      summary: clean(ctx.summary, 700),
      url: clean(ctx.url, 300),
      postId: ctx.postId || 0,
      views: ctx.views || []
    };
    rawActs = [];
    acts = [];
    summary = null;
    motion = '';
    actIndex = 0;
    lineIndex = 0;
    current = null;
    waiting = false;
    intro = false;
    ended = false;
    paused = false;
    lineDone = false;
    atActEnd = false;
    saved = false;
    open = true;
    buildDom();
    showLoading();
    fetchScript();
    try { document.dispatchEvent(new CustomEvent('tz:debate-open')); } catch (e) {}
  }

  function onKeydown(e) {
    if (!open || !stage) return;
    if (e.key === 'Escape') {
      e.preventDefault();
      close();
      return;
    }
    if (waiting || ended) return;
    if (e.code === 'Space' || e.key === ' ') {
      e.preventDefault();
      if (intro) { startAct(0); return; }
      if (timer || paused) { togglePause(); return; }
      if (lineDone) advance();
    } else if (e.key === 'ArrowRight' || e.key === 'Enter') {
      e.preventDefault();
      if (intro) { startAct(0); return; }
      if (paused) { togglePause(); return; }
      if (lineDone) advance();
    }
  }
  document.addEventListener('keydown', onKeydown);

  window.TZDebate = {
    start: start,
    close: close,
    isOpen: function () { return open; }
  };
})();
