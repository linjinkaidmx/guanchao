/* 观潮 · 「入局」热榜当事人沙盘剧场（PC + Mobile 共用） */
(function () {
  'use strict';

  var API = window.TZ_BASE || '';
  var IMG_BASE = API + '/pc/img/sandbox/';
  var AVA_BASE = API + '/pc/img/';
  var IMG_VER = '?v=20261202sb2';
  var LS_TOKEN = 'zhiyi_account_token';
  var SCENE_META = {
    street: '街口暮色',
    office: '深夜工位',
    court: '长桌听证',
    campus: '礼堂灯下',
    hospital: '静谧长廊',
    screen: '舆论潮头'
  };
  var overlay = null;
  var bodyEl = null;
  var headSubEl = null;
  var toastTimer = null;

  var ctx = {
    open: false,
    busy: false,
    topic: '',
    summary: '',
    url: '',
    setup: null,
    hotPool: [],
    stance: null,
    role: null,
    round: 1,
    meters: [],
    deltas: null,
    consequence: '',
    sceneBg: 'street',
    narrator: '',
    scene: '',
    wenyan: '',
    zhichi: '',
    choices: [],
    history: [],
    verdict: null,
    saved: false,
    reqSeq: 0
  };

  function visualHtml(bg, narrator, extraCls) {
    var key = SCENE_META[bg] ? bg : 'street';
    var src = IMG_BASE + key + '.jpg' + IMG_VER;
    var loc = SCENE_META[key] || '入局现场';
    return '<div class="sb-visual' + (extraCls ? ' ' + extraCls : '') + '">' +
      '<img class="sb-visual-img" src="' + esc(src) + '" alt="' + esc(loc) + '">' +
      '<div class="sb-visual-scrim" aria-hidden="true"></div>' +
      '<span class="sb-visual-loc">' + esc(loc) + '</span>' +
      (narrator ? '<div class="sb-visual-nar">' + esc(narrator) + '</div>' : '') +
    '</div>';
  }

  function getToken() {
    try { return localStorage.getItem(LS_TOKEN) || ''; } catch (e) { return ''; }
  }

  function esc(s) {
    var d = document.createElement('div');
    d.textContent = s == null ? '' : String(s);
    return d.innerHTML;
  }

  function showToast(msg) {
    if (!overlay) return;
    var card = overlay.querySelector('.sb-card');
    if (!card) return;
    var old = card.querySelector('.sb-toast');
    if (old) old.remove();
    var t = document.createElement('div');
    t.className = 'sb-toast';
    t.textContent = msg;
    card.appendChild(t);
    if (toastTimer) clearTimeout(toastTimer);
    toastTimer = setTimeout(function () { t.remove(); }, 1800);
  }

  function ensureDom() {
    if (overlay) return;
    overlay = document.createElement('div');
    overlay.id = 'tzSandboxOverlay';
    overlay.className = 'sb-overlay';
    overlay.setAttribute('aria-hidden', 'true');
    overlay.innerHTML =
      '<div class="sb-card" role="dialog" aria-modal="true" aria-label="入局 · 热榜当事人沙盘">' +
        '<div class="sb-head">' +
          '<div class="sb-head-left">' +
            '<span class="sb-badge">入局 · 沙盘</span>' +
            '<span class="sb-head-sub" id="sbHeadSub">跳进当事人的位置走三步</span>' +
          '</div>' +
          '<button class="sb-close" id="sbCloseBtn" type="button" aria-label="关闭入局沙盘">×</button>' +
        '</div>' +
        '<div class="sb-body" id="sbBody"></div>' +
      '</div>';
    document.body.appendChild(overlay);
    bodyEl = overlay.querySelector('#sbBody');
    headSubEl = overlay.querySelector('#sbHeadSub');
    overlay.querySelector('#sbCloseBtn').addEventListener('click', close);
    overlay.addEventListener('click', function (e) {
      if (e.target === overlay) close();
    });
    document.addEventListener('keydown', function (e) {
      if (e.key === 'Escape' && ctx.open) close();
    });
  }

  function fetchHotPool() {
    if (ctx.hotPool.length) return Promise.resolve(ctx.hotPool);
    return fetch(API + '/api/hot?period=live&limit=8')
      .then(function (r) { return r.json(); })
      .then(function (d) {
        var list = (d && d.board && d.board.length) ? d.board : ((d && d.thought) || []);
        ctx.hotPool = list.slice(0, 6);
        return ctx.hotPool;
      })
      .catch(function () { return []; });
  }

  function renderLoading(title, sub) {
    if (!bodyEl) return;
    bodyEl.innerHTML =
      '<div class="sb-loading-box">' +
        '<div class="sb-spinner"></div>' +
        '<div class="sb-loading-title">' + esc(title || '正在搭台入局…') + '</div>' +
        '<div class="sb-loading-sub">' + esc(sub || '正在提炼热榜僵局与当事人处境') + '</div>' +
      '</div>';
  }

  function renderMetersHtml(meters, deltas) {
    var html = '<div class="sb-meters">';
    for (var i = 0; i < meters.length; i++) {
      var m = meters[i] || {};
      var val = Math.max(0, Math.min(100, Number(m.value || 0)));
      var d = deltas ? Number(deltas[m.key] || 0) : 0;
      var dHtml = '';
      if (d > 0) dHtml = '<span class="sb-meter-delta up">+' + d + '</span>';
      else if (d < 0) dHtml = '<span class="sb-meter-delta down">' + d + '</span>';
      var fillCls = val <= 32 ? ' low' : (val <= 52 ? ' mid' : '');
      html +=
        '<div class="sb-meter">' +
          '<div class="sb-meter-top">' +
            '<span class="sb-meter-lbl">' + esc(m.label || '筹码') + '</span>' +
            '<span class="sb-meter-val">' + val + dHtml + '</span>' +
          '</div>' +
          '<div class="sb-meter-bar"><div class="sb-meter-fill' + fillCls + '" style="width:' + val + '%"></div></div>' +
        '</div>';
    }
    html += '</div>';
    return html;
  }

  function renderSetup() {
    var s = ctx.setup;
    if (!s || !bodyEl) return;
    if (headSubEl) headSubEl.textContent = '先留一句围观直觉，再挑一个身份入局';
    var hotHtml = '';
    if (ctx.hotPool.length > 1) {
      hotHtml = '<div class="sb-hot-strip"><span class="sb-hot-label">换一题：</span>';
      for (var h = 0; h < Math.min(4, ctx.hotPool.length); h++) {
        var it = ctx.hotPool[h];
        var isCur = it && it.title === ctx.topic;
        hotHtml += '<button type="button" class="sb-hot-chip' + (isCur ? ' active' : '') +
          '" data-hot-idx="' + h + '">' + esc((it.title || '').slice(0, 16)) + '</button>';
      }
      hotHtml += '</div>';
    }

    var stancesHtml = '<div class="sb-grid-2">';
    (s.stances || []).forEach(function (st, idx) {
      var sel = ctx.stance && ctx.stance.id === st.id;
      stancesHtml +=
        '<button type="button" class="sb-stance-btn' + (sel ? ' selected' : '') + '" data-stance-idx="' + idx + '">' +
          '<b>' + esc(st.label) + '</b>' +
          '<span>' + esc(st.desc) + '</span>' +
        '</button>';
    });
    stancesHtml += '</div>';

    var rolesHtml = '<div class="sb-grid-2">';
    (s.roles || []).forEach(function (r, idx) {
      rolesHtml +=
        '<button type="button" class="sb-role-btn' + (ctx.stance ? '' : ' need-stance') + '" data-role-idx="' + idx + '">' +
          '<b>' + esc(r.name) + '</b>' +
          '<span>' + esc(r.tagline) + '</span>' +
          '<div class="sb-role-cta">以这个身份入局 →</div>' +
        '</button>';
    });
    rolesHtml += '</div>';

    bodyEl.innerHTML =
      visualHtml(s.scene_bg || 'street', s.narrator || '', 'is-setup') +
      '<h2 class="sb-topic">「' + esc(s.topic || ctx.topic) + '」</h2>' +
      '<p class="sb-hook">' + esc(s.hook || '') + '</p>' +
      hotHtml +
      '<div class="sb-sec">' +
        '<div class="sb-sec-k"><span class="sb-sec-num">1</span>作为热榜围观者，你现在的直觉偏向哪边？</div>' +
        stancesHtml +
      '</div>' +
      '<div class="sb-sec">' +
        '<div class="sb-sec-k"><span class="sb-sec-num">2</span>挑一个当事人身份，亲身走完这 3 步</div>' +
        rolesHtml +
        '<div class="sb-sec-hint">走完 3 回合后，会对照你入局前的直觉生成一张「入局签」。</div>' +
      '</div>';

    Array.prototype.forEach.call(bodyEl.querySelectorAll('.sb-hot-chip'), function (btn) {
      btn.addEventListener('click', function () {
        var idx = Number(btn.getAttribute('data-hot-idx'));
        var item = ctx.hotPool[idx];
        if (!item || item.title === ctx.topic) return;
        loadTopic({ title: item.title, summary: item.summary || '', url: item.url || '' });
      });
    });
    Array.prototype.forEach.call(bodyEl.querySelectorAll('.sb-stance-btn'), function (btn) {
      btn.addEventListener('click', function () {
        var idx = Number(btn.getAttribute('data-stance-idx'));
        ctx.stance = (s.stances || [])[idx] || null;
        renderSetup();
      });
    });
    Array.prototype.forEach.call(bodyEl.querySelectorAll('.sb-role-btn'), function (btn) {
      btn.addEventListener('click', function () {
        var idx = Number(btn.getAttribute('data-role-idx'));
        var role = (s.roles || [])[idx];
        if (!role) return;
        if (!ctx.stance && s.stances && s.stances.length) {
          ctx.stance = s.stances[0];
        }
        startRole(role);
      });
    });
    bodyEl.scrollTop = 0;
  }

  function startRole(role) {
    ctx.role = role;
    ctx.round = 1;
    ctx.meters = (ctx.setup.meters || []).map(function (m) {
      return { key: m.key, label: m.label, value: Number(m.value || 55) };
    });
    ctx.deltas = null;
    ctx.consequence = '';
    ctx.sceneBg = role.scene_bg || (ctx.setup && ctx.setup.scene_bg) || 'street';
    ctx.narrator = role.narrator || (ctx.setup && ctx.setup.narrator) || '';
    ctx.scene = role.scene || '';
    ctx.wenyan = role.wenyan || '';
    ctx.zhichi = role.zhichi || '';
    ctx.choices = (role.choices || []).slice();
    ctx.history = [];
    ctx.verdict = null;
    ctx.saved = false;
    ctx.busy = false;
    renderTurn();
  }

  function renderTurn() {
    if (!bodyEl) return;
    if (headSubEl) headSubEl.textContent = (ctx.role ? ctx.role.name : '入局') + ' · 第 ' + ctx.round + ' / 3 回合';
    var letters = ['A', 'B', 'C'];
    var choicesHtml = '<div class="sb-choices">';
    (ctx.choices || []).forEach(function (c, idx) {
      choicesHtml +=
        '<button type="button" class="sb-choice-btn" data-choice-idx="' + idx + '"' + (ctx.busy ? ' disabled' : '') + '>' +
          '<span class="sb-choice-idx">' + (letters[idx] || (idx + 1)) + '</span>' +
          '<span>' + esc(c.text) + '</span>' +
        '</button>';
    });
    choicesHtml += '</div>';

    var conseqHtml = ctx.consequence
      ? '<div class="sb-conseq"><b>上一步的连锁后果</b>' + esc(ctx.consequence) + '</div>'
      : '';

    bodyEl.innerHTML =
      '<div class="sb-play-top">' +
        '<span class="sb-role-pill">身份：' + esc(ctx.role ? ctx.role.name : '') + '</span>' +
        '<span class="sb-round-pill">第 ' + ctx.round + ' / 3 回合</span>' +
      '</div>' +
      renderMetersHtml(ctx.meters, ctx.deltas) +
      conseqHtml +
      '<div class="sb-scene">' +
        visualHtml(ctx.sceneBg, ctx.narrator, '') +
        '<div class="sb-scene-inner">' +
          '<p class="sb-scene-text">' + esc(ctx.scene) + '</p>' +
          '<div class="sb-whispers">' +
            '<div class="sb-whisper"><img class="sb-w-ava" src="' + esc(AVA_BASE + 'life-puppet.png') + '" alt="温言"><span class="sb-w-tag wy">温言</span><span>' + esc(ctx.wenyan) + '</span></div>' +
            '<div class="sb-whisper"><img class="sb-w-ava" src="' + esc(AVA_BASE + 'structure-puppet.png') + '" alt="执尺"><span class="sb-w-tag zc">执尺</span><span>' + esc(ctx.zhichi) + '</span></div>' +
          '</div>' +
        '</div>' +
      '</div>' +
      choicesHtml +
      '<div class="sb-custom-wrap">' +
        '<div class="sb-custom-lbl">不想按套路走？写一句你自己的办法（AI 当场推演连锁后果）</div>' +
        '<div class="sb-custom-row">' +
          '<input class="sb-custom-inp" id="sbCustomInp" type="text" maxlength="60" placeholder="例如：假装答应暗中录屏，再找媒体/监管介入…">' +
          '<button type="button" class="sb-custom-send" id="sbCustomSend">出手</button>' +
        '</div>' +
      '</div>';

    Array.prototype.forEach.call(bodyEl.querySelectorAll('.sb-choice-btn'), function (btn) {
      btn.addEventListener('click', function () {
        if (ctx.busy) return;
        var idx = Number(btn.getAttribute('data-choice-idx'));
        var c = (ctx.choices || [])[idx];
        if (c && c.text) submitMove(c.text, false);
      });
    });

    var inp = bodyEl.querySelector('#sbCustomInp');
    var send = bodyEl.querySelector('#sbCustomSend');
    function doCustom() {
      if (ctx.busy || !inp) return;
      var txt = (inp.value || '').trim();
      if (!txt) { showToast('先写一句你的办法'); inp.focus(); return; }
      submitMove(txt, true);
    }
    if (send) send.addEventListener('click', doCustom);
    if (inp) inp.addEventListener('keydown', function (e) {
      if (e.key === 'Enter') { e.preventDefault(); doCustom(); }
    });
    bodyEl.scrollTop = 0;
  }

  function submitMove(choiceText, isCustom) {
    if (ctx.busy) return;
    ctx.busy = true;
    var seq = ++ctx.reqSeq;
    var curRound = ctx.round;
    var curScene = ctx.scene;
    var state = {
      topic: ctx.setup ? ctx.setup.topic : ctx.topic,
      initial_stance_label: ctx.stance ? ctx.stance.label : '',
      role_name: ctx.role ? ctx.role.name : '',
      role_tagline: ctx.role ? ctx.role.tagline : '',
      round: curRound,
      meters: ctx.meters,
      current_scene: curScene,
      history: ctx.history
    };

    renderLoading(
      curRound >= 3 ? '终局落定，正在印出你的「入局签」…' : '你的决定正在发酵，连锁反应传来…',
      '已出手：「' + choiceText.slice(0, 26) + (choiceText.length > 26 ? '…' : '') + '」'
    );

    fetch(API + '/api/sandbox/step', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        token: getToken(),
        state: state,
        choice_text: choiceText,
        is_custom: !!isCustom
      })
    }).then(function (r) { return r.json(); }).then(function (d) {
      if (seq !== ctx.reqSeq || !ctx.open) return;
      ctx.busy = false;
      if (!d || !d.ok) {
        showToast((d && d.error) || '推演稍有波动，请再试一次');
        renderTurn();
        return;
      }
      ctx.history.push({
        round: curRound,
        scene: curScene,
        choice: choiceText,
        consequence: d.consequence || ''
      });
      ctx.meters = Array.isArray(d.meters) ? d.meters : ctx.meters;
      ctx.deltas = d.deltas || null;
      ctx.consequence = d.consequence || '';
      if (d.scene_bg) ctx.sceneBg = d.scene_bg;
      if (d.narrator) ctx.narrator = d.narrator;
      if (d.done) {
        ctx.verdict = d.verdict || {};
        renderVerdict();
        autoSaveSandbox();
      } else {
        ctx.round = Number(d.round || (curRound + 1));
        ctx.scene = d.scene || '';
        ctx.wenyan = d.wenyan || '';
        ctx.zhichi = d.zhichi || '';
        ctx.choices = Array.isArray(d.choices) ? d.choices : [];
        renderTurn();
      }
    }).catch(function () {
      if (seq !== ctx.reqSeq || !ctx.open) return;
      ctx.busy = false;
      showToast('网络有点波动，请再点一次');
      renderTurn();
    });
  }

  function autoSaveSandbox() {
    var tok = getToken();
    if (!tok || ctx.saved || !ctx.verdict) return;
    fetch(API + '/api/sandbox/save', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        token: tok,
        title: ctx.setup ? ctx.setup.topic : ctx.topic,
        role_name: ctx.role ? ctx.role.name : '',
        seal: ctx.verdict.seal || '',
        question: ctx.verdict.open_question || '',
        summary: ctx.verdict.note || ''
      })
    }).then(function (r) { return r.json(); }).then(function (d) {
      if (d && d.ok) {
        ctx.saved = true;
        try { document.dispatchEvent(new CustomEvent('tz:thought-refresh')); } catch (e) {}
        try { if (window.PCProfile && window.PCProfile.markStale) window.PCProfile.markStale(); } catch (e2) {}
        var saveBtn = bodyEl && bodyEl.querySelector('#sbSaveBtn');
        if (saveBtn) { saveBtn.textContent = '已收进思考档案'; saveBtn.disabled = true; }
      }
    }).catch(function () {});
  }

  function otherRole() {
    if (!ctx.setup || !Array.isArray(ctx.setup.roles) || ctx.setup.roles.length < 2) return null;
    return ctx.setup.roles[0].id === (ctx.role && ctx.role.id) ? ctx.setup.roles[1] : ctx.setup.roles[0];
  }

  function buildOpinionPrompt() {
    var topic = ctx.setup ? ctx.setup.topic : ctx.topic;
    var roleName = ctx.role ? ctx.role.name : '当事人';
    var steps = ctx.history.map(function (h) {
      return '第' + h.round + '步选了「' + h.choice + '」';
    }).join('，');
    var v = ctx.verdict || {};
    return '我刚在「' + topic + '」的入局沙盘里以「' + roleName + '」的身份走完三步：' + steps +
      '。入局前我原本偏向「' + (ctx.stance ? ctx.stance.label : '先守规则') + '」，走完后感觉' +
      (v.after_shift || '现实代价和规则之间很难两全') + '。帮我顺着这段亲身经历继续聊聊，我想整理成一篇独立观点。';
  }

  function buildShareText() {
    var topic = ctx.setup ? ctx.setup.topic : ctx.topic;
    var v = ctx.verdict || {};
    var metersLine = ctx.meters.map(function (m) { return m.label + ' ' + m.value; }).join(' · ');
    return '【观潮 · 入局签｜' + (v.seal || '底线权衡派') + '】\n' +
      '议题：' + topic + '\n' +
      '身份：' + (ctx.role ? ctx.role.name : '') + '\n' +
      '入局前：' + (ctx.stance ? ctx.stance.label : '') + '\n' +
      '入局后：' + (v.after_shift || '') + '\n' +
      '批注：' + (v.note || '') + '\n' +
      '终局筹码：' + metersLine + '\n' +
      '留给下一次：' + (v.open_question || '');
  }

  function sendToChat(text) {
    close();
    var inp = document.getElementById('inp') || document.getElementById('msg');
    var sendBtn = document.getElementById('send') || document.getElementById('sendBtn');
    if (window.TZChat && window.TZChat.postChat) {
      window.TZChat.postChat(text);
      return;
    }
    if (inp) {
      inp.value = text;
      inp.dispatchEvent(new Event('input', { bubbles: true }));
      if (sendBtn && !sendBtn.disabled) sendBtn.click();
    }
  }

  function renderVerdict() {
    if (!bodyEl) return;
    var v = ctx.verdict || {};
    var topic = ctx.setup ? ctx.setup.topic : ctx.topic;
    if (headSubEl) headSubEl.textContent = '三步落定 · 观潮入局签';
    var stepsHtml = '<div class="sb-steps-mini">' + ctx.history.map(function (h) {
      return '<div>' + h.round + '. ' + esc(h.choice) + '</div>';
    }).join('') + '</div>';
    var alt = otherRole();

    bodyEl.innerHTML =
      renderMetersHtml(ctx.meters, ctx.deltas) +
      (ctx.consequence ? '<div class="sb-conseq"><b>终局落地</b>' + esc(ctx.consequence) + '</div>' : '') +
      '<div class="sb-verdict-card">' +
        visualHtml(ctx.sceneBg || 'court', ctx.narrator || '', 'is-verdict') +
        '<div class="sb-verdict-top">' +
          '<div>' +
            '<div class="sb-verdict-kicker">观潮 · 入局签 · ' + esc(ctx.role ? ctx.role.name : '') + '</div>' +
            '<div class="sb-verdict-topic">「' + esc(topic) + '」</div>' +
          '</div>' +
          '<span class="sb-seal">' + esc(v.seal || '底线权衡派') + '</span>' +
        '</div>' +
        '<div class="sb-contrast">' +
          '<div class="sb-contrast-row">' +
            '<span class="sb-contrast-k before">入局前</span>' +
            '<span class="sb-contrast-v">' + esc(ctx.stance ? ctx.stance.label : '围观立场') + '</span>' +
          '</div>' +
          '<div class="sb-contrast-row">' +
            '<span class="sb-contrast-k after">入局后</span>' +
            '<span class="sb-contrast-v emph">' + esc(v.after_shift || '') + '</span>' +
          '</div>' +
        '</div>' +
        '<p class="sb-verdict-note">' + esc(v.note || '') + '</p>' +
        stepsHtml +
        (v.open_question ? '<div class="sb-verdict-q"><b>带回书房</b>' + esc(v.open_question) + '</div>' : '') +
      '</div>' +
      '<div class="sb-actions">' +
        '<button type="button" class="sb-act-main" id="sbToOpinionBtn">带着这段经历回书房写观点稿 →</button>' +
        '<div class="sb-act-row">' +
          (alt ? '<button type="button" class="sb-act-sub" id="sbSwapRoleBtn">换演「' + esc(alt.name.slice(0, 7)) + '」重玩</button>' : '<button type="button" class="sb-act-sub" id="sbRestartBtn">换一题再入局</button>') +
          '<button type="button" class="sb-act-sub" id="sbCopyBtn">复制入局签</button>' +
        '</div>' +
      '</div>';

    var toOp = bodyEl.querySelector('#sbToOpinionBtn');
    if (toOp) toOp.addEventListener('click', function () {
      sendToChat(buildOpinionPrompt());
    });
    var swap = bodyEl.querySelector('#sbSwapRoleBtn');
    if (swap && alt) swap.addEventListener('click', function () {
      startRole(alt);
    });
    var restart = bodyEl.querySelector('#sbRestartBtn');
    if (restart) restart.addEventListener('click', function () {
      renderSetup();
    });
    var copyBtn = bodyEl.querySelector('#sbCopyBtn');
    if (copyBtn) copyBtn.addEventListener('click', function () {
      var txt = buildShareText();
      if (navigator.clipboard && navigator.clipboard.writeText) {
        navigator.clipboard.writeText(txt).then(function () {
          showToast('入局签已复制，可直接分享');
        }).catch(function () { showToast('复制失败，请手动选中'); });
      } else {
        showToast('入局签已准备好');
      }
    });
    bodyEl.scrollTop = 0;
  }

  function loadTopic(opts) {
    opts = opts || {};
    var seq = ++ctx.reqSeq;
    ctx.topic = String(opts.title || '').trim();
    ctx.summary = String(opts.summary || '').trim();
    ctx.url = String(opts.url || '').trim();
    ctx.setup = null;
    ctx.stance = null;
    ctx.role = null;
    ctx.busy = true;
    renderLoading('正在铺开今日热榜沙盘…', ctx.topic ? '议题：' + ctx.topic.slice(0, 28) : '正在为你挑一条最有张力的热榜');

    Promise.all([
      fetchHotPool(),
      fetch(API + '/api/sandbox/setup', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          token: getToken(),
          title: ctx.topic,
          summary: ctx.summary,
          url: ctx.url
        })
      }).then(function (r) { return r.json(); })
    ]).then(function (res) {
      if (seq !== ctx.reqSeq || !ctx.open) return;
      ctx.busy = false;
      var data = res[1];
      if (!data || !data.ok || !Array.isArray(data.roles) || !data.roles.length) {
        bodyEl.innerHTML =
          '<div class="sb-loading-box">' +
            '<div class="sb-loading-title">沙盘暂时没铺开</div>' +
            '<div class="sb-loading-sub">网络有点波动，点下面重试一次。</div>' +
            '<button type="button" class="sb-act-main" style="margin-top:14px;max-width:180px" id="sbRetryBtn">重新铺开</button>' +
          '</div>';
        var rb = bodyEl.querySelector('#sbRetryBtn');
        if (rb) rb.addEventListener('click', function () { loadTopic(opts); });
        return;
      }
      ctx.setup = data;
      ctx.topic = data.topic || ctx.topic;
      renderSetup();
    }).catch(function () {
      if (seq !== ctx.reqSeq || !ctx.open) return;
      ctx.busy = false;
      bodyEl.innerHTML =
        '<div class="sb-loading-box">' +
          '<div class="sb-loading-title">沙盘暂时没铺开</div>' +
          '<div class="sb-loading-sub">网络不太稳定，稍后再试一次。</div>' +
        '</div>';
    });
  }

  function open(opts) {
    ensureDom();
    ctx.open = true;
    overlay.classList.add('open');
    overlay.setAttribute('aria-hidden', 'false');
    loadTopic(opts || {});
  }

  function close() {
    if (!overlay) return;
    ctx.open = false;
    ctx.busy = false;
    ctx.reqSeq += 1;
    overlay.classList.remove('open');
    overlay.setAttribute('aria-hidden', 'true');
  }

  window.TZSandbox = {
    open: open,
    close: close,
    isOpen: function () { return !!ctx.open; }
  };
})();
