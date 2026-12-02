/* 观潮 · 首页站内知乎阅读器
 * 点知乎卡片打开，不跳页；刘看山抱着手机从右侧进来，手机右滑收起。
 * 数据仍走 GET /api/story/{id}，与 post.html 同源。
 */
(function () {
  'use strict';

  var BASE = window.TZ_BASE || (location.pathname.indexOf('/guanchao') === 0 ? '/guanchao' : '');
  var root = document.getElementById('storyReader');
  var stage = root && root.querySelector('.reader-stage');
  var phone = document.getElementById('readerPhone');
  var scroll = document.getElementById('readerScroll');
  var authorEl = document.getElementById('readerAuthor');
  var originEl = document.getElementById('readerOrigin');
  var moreEl = document.getElementById('readerMore');
  var veil = root && root.querySelector('.reader-veil');
  var thinkPanel = document.getElementById('readerThink');
  var thinkScroll = document.getElementById('readerThinkScroll');
  var thinkFoot = document.getElementById('readerThinkFoot');
  var thinkInput = document.getElementById('readerThinkInput');
  var thinkSend = document.getElementById('readerThinkSend');
  var thinkClose = document.getElementById('readerThinkClose');
  var thinkSession = '';
  var thinkBusy = false;
  var thinkDone = false;
  var currentId = '';
  var currentPost = null;
  var currentViews = [];
  var opened = false;
  var HISTORY_KEY = 'tz_read_history_v1';

  function rememberRead(id, p) {
    try {
      var item = {
        id: Number(id),
        title: String((p && p.title) || '').trim().slice(0, 180),
        author: String((p && (p.source_author || p.author)) || '').trim().slice(0, 60),
        tags: String((p && p.tags) || '').trim().slice(0, 90),
        url: String((p && (p.url || p.source_url)) || '').trim(),
        ts: Date.now()
      };
      if (!item.id || !item.title) return;
      var old = [];
      try { old = JSON.parse(localStorage.getItem(HISTORY_KEY) || '[]') || [] } catch (e) { old = [] }
      var list = old.filter(function (x) { return x && Number(x.id) !== item.id });
      list.unshift(item);
      localStorage.setItem(HISTORY_KEY, JSON.stringify(list.slice(0, 30)));
    } catch (e) {}
  }
  var commentMode = false;
  var loadSeq = 0;
  var drag = null;
  var suppressClick = false;

  function esc(s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  }

  function looksLikeMath(tex) {
    var s = String(tex == null ? '' : tex).trim();
    if (!s) return false;
    if (/[\u4e00-\u9fa5]/.test(s) && !/\\(?:text|mathrm|operatorname|mbox|textnormal)\s*\{/.test(s)) return false;
    return /[\\^_=+\-*/<>]|[0-9]|[A-Za-z]/.test(s);
  }

  function renderTex(tex, display) {
    if (!window.katex || !katex.renderToString) {
      var raw = '<span class="math-fallback">' + esc(tex) + '</span>';
      return display ? '<div class="math-block math-fallback-block">' + raw + '</div>' : raw;
    }
    try {
      var out = katex.renderToString(tex, {
        displayMode: !!display, throwOnError: true, strict: 'ignore', trust: false
      });
      return display ? '<div class="math-block">' + out + '</div>' : out;
    } catch (e) {
      var err = '<span class="math-fallback math-error">公式格式有误</span>';
      return display ? '<div class="math-block math-fallback-block">' + err + '</div>' : err;
    }
  }

  function rich(input) {
    var src = String(input == null ? '' : input);
    var store = [];
    function pushMath(tex, display) {
      if (!display && !looksLikeMath(tex)) return false;
      store.push({ tex: tex, display: display });
      return true;
    }
    src = src.replace(/\\\[([\s\S]+?)\\\]/g, function (_, tex) {
      return pushMath(tex, true) ? '@@KTX' + (store.length - 1) + '@@' : _;
    });
    src = src.replace(/\\\(([\s\S]+?)\\\)/g, function (_, tex) {
      return pushMath(tex, false) ? '@@KTX' + (store.length - 1) + '@@' : _;
    });
    src = src.replace(/\$\$([\s\S]+?)\$\$/g, function (_, tex) {
      return pushMath(tex, true) ? '@@KTX' + (store.length - 1) + '@@' : _;
    });
    src = src.replace(/\$([^\$\n]+?)\$/g, function (_, tex) {
      return pushMath(tex, false) ? '@@KTX' + (store.length - 1) + '@@' : _;
    });
    var html = esc(src)
      .replace(/`([^`]+)`/g, '<code>$1</code>')
      .replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>')
      .replace(/\n/g, '<br>');
    return html.replace(/@@KTX(\d+)@@/g, function (_, i) {
      var item = store[Number(i)];
      return item ? renderTex(item.tex, item.display) : '';
    });
  }

  function setLinks(url) {
    var href = url || '#';
    if (originEl) originEl.href = href;
    if (moreEl) moreEl.href = href;
  }

  function showLoading() {
    if (scroll) scroll.innerHTML = '<div class="reader-loading">正在打开帖子…</div>';
  }

  function showError() {
    if (!scroll) return;
    scroll.innerHTML = '<div class="reader-loading">帖子没打开成功，可能是网络或链接过期。<br>' +
      '<button class="reader-retry" type="button" id="readerRetry">重试</button></div>';
    var retry = document.getElementById('readerRetry');
    if (retry) retry.addEventListener('click', function () { open(currentId, true); });
  }

  function commentsHtml(comments) {
    var list = (comments || []).filter(function (c) { return c && (c.content || c.Content); }).slice(0, 5);
    if (!list.length) return '<div class="reader-empty">这篇帖子暂时没有返回热评。</div>';
    return list.map(function (c) {
      var text = String(c.content || c.Content || '').trim();
      var name = String(c.author || c.AuthorName || '知乎网友');
      return '<div class="reader-cm"><div class="reader-cm-av">' + esc(name.slice(0, 1)) + '</div>' +
        '<div class="reader-cm-body"><span class="reader-cm-name">' + esc(name) + '</span>' + rich(text) + '</div></div>';
    }).join('');
  }

  function render(data) {
    if (!scroll) return;
    var p = (data && data.post) || data || {};
    var title = p.title || '知乎帖子';
    var body = String(p.content || p.summary || '').trim();
    var paras = body
      ? body.split(/\n+/).filter(function (x) { return x.trim(); })
          .map(function (x) { return '<p>' + rich(x.trim()) + '</p>'; }).join('')
      : '<p class="reader-empty">这篇帖子暂时没有抓到正文，可以去知乎看原文。</p>';
    var avatar = p.author_avatar
      ? '<img src="' + esc(p.author_avatar) + '" alt="">'
      : '<span>知乎</span>';
    var stats = [];
    if (p.vote_count) stats.push('赞 ' + Number(p.vote_count).toLocaleString());
    if (p.comment_count) stats.push(Number(p.comment_count).toLocaleString() + ' 条评论');
    var bodyClipped = /(?:\.{2,}|…)\s*$/.test(body);
    var contentKind = String(p.content_kind || '');
    var isSummary = contentKind === 'summary' ||
      (!contentKind && (body.length < 300 || bodyClipped));
    var label = String(p.source_kind || '') === 'comment' ? '社会评论' : '知乎';
    var note = body
      ? (isSummary
          ? '<div class="reader-note">' + label + '这篇只返回了摘要（' + body.length +
            ' 字），不是全文。完整内容请点底部「去原文」。</div>'
          : '<div class="reader-note full">站内全文（' + body.length +
            ' 字），完整原文见底部「去原文」。</div>')
      : '';

    scroll.innerHTML =
      '<div class="reader-title">' + rich(title) + '</div>' +
      '<div class="reader-byline"><div class="reader-avatar">' + avatar + '</div>' +
        '<div><div class="reader-name">' + esc(p.source_author || '知乎用户') + '</div>' +
        '<div class="reader-sub">' + esc(p.tags || (label + ' · 帖子')) + '</div></div></div>' +
      (stats.length ? '<div class="reader-stats">' + stats.map(function (s) { return '<span>' + esc(s) + '</span>'; }).join('') + '</div>' : '') +
      note +
      '<div class="reader-body">' + paras + '</div>' +
      '<div class="reader-divider"></div>' +
      '<div class="reader-cm-title">热评 <span>来自' + esc(label) + '</span></div>' +
      commentsHtml(p.comments);

    if (authorEl) authorEl.textContent = p.source_author || '站内试读';
    setLinks(p.source_url || '#');
    scroll.scrollTop = 0;
    // 正文读完后的入口；没有正文也给一个“先聊聊这篇”的入口
    scroll.innerHTML += '<button class="reader-think-open" id="readerThinkOpen" type="button">' +
      '和看山聊聊</button>';
  }

  function startDebateFromPost() {
    if (!currentPost || !window.TZDebate || !window.TZDebate.start) return;
    var a = currentPost.comment_analysis || {};
    var title = String(currentPost.title || '这条帖子').replace(/\s*[-—|]\s*知乎.*$/, '').trim();
    window.TZDebate.start({
      title: title,
      summary: String(a.summary || currentPost.summary || currentPost.content || '').trim().slice(0, 700),
      url: String(currentPost.source_url || currentPost.url || '').trim(),
      postId: Number(currentPost.id || currentId || 0),
      views: (currentViews || []).map(function (s) {
        return {
          label: String(s.label || '').trim(),
          one_line: String(s.one_line || '').trim(),
          count: Number(s.count || 0),
          comments: (s.comments || []).slice(0, 3).map(function (c) {
            return String(c.text || '').trim();
          })
        };
      })
    });
  }

  function renderCommentView(p) {
    if (!scroll) return;
    var a = p.comment_analysis || {};
    var views = (a.views || a.stances || []).slice(0, 4);
    currentViews = views;
    var title = String(p.title || '这条帖子').replace(/\s*[-—|]\s*知乎.*$/, '').trim();
    var body = String(p.content || p.summary || '').trim();
    var paras = body
      ? body.split(/\n+/).filter(function (x) { return x.trim(); })
          .map(function (x) { return '<p>' + rich(x.trim()) + '</p>'; }).join('')
      : '<p class="reader-empty">原帖正文没抓到，点底部去知乎看原文。</p>';

    var groups = views.map(function (s, idx) {
      var qs = (s.comments || []).map(function (c) {
        return '<div class="cr-quote"><span>“</span>' + rich(c.text || '') + '<span>”</span></div>';
      }).join('');
      return '<div class="cr-stance" data-side="' + esc(s.id || idx) + '">' +
        '<div class="cr-stance-head"><span class="cr-idx">' + String(idx + 1).padStart(2, '0') + '</span>' +
          '<div><b>' + esc(s.label || '一种说法') + '</b>' +
            '<span class="cr-count">' + Number(s.count || 0) + ' 条相近评论</span></div></div>' +
        '<div class="cr-oneline">' + rich(s.one_line || '') + '</div>' +
        qs +
      '</div>';
    }).join('');

    var cta = '<div class="cr-cta-wrap">' +
      '<button class="cr-talk" type="button">和看山聊聊</button>' +
      '<button class="cr-close" type="button">先不聊，收起</button></div>';
    var debateEntry = views.length >= 2
      ? '<div class="cr-debate-entry"><span>两边都有人，别只停在吵架。</span>' +
        '<button class="cr-debate" type="button">让两边坐下来说</button></div>'
      : '';

    scroll.innerHTML =
      '<div class="cr-kicker">评论区 · 看山整理</div>' +
      '<div class="cr-title">' + rich(title) + '</div>' +
      '<div class="cr-meta">' + (a.comment_total ? (Number(a.comment_total).toLocaleString() + ' 条评论里，') : '') +
        '先看 ' + Number(a.sample_n || 0) + ' 条有代表性的</div>' +
      '<div class="cr-tabs">' +
        '<button class="cr-tab on" data-cr-tab="summary" type="button">看山总结</button>' +
        '<button class="cr-tab" data-cr-tab="original" type="button">原帖</button>' +
      '</div>' +
      '<div class="cr-pane" data-cr-pane="summary">' +
        '<div class="cr-sum">' + rich(a.summary || p.summary || '') + '</div>' +
        '<div class="cr-focus"><span>他们在争</span>' + rich(a.focus || '') + '</div>' +
        '<div class="cr-section-label">' +
          (views.length === 1 ? '评论区主要只有 1 面' : '评论区大概分成 ' + views.length + ' 方') +
        '</div>' +
        groups +
        (a.essence ? '<div class="cr-essence"><b>再往里一层</b>' + rich(a.essence) + '</div>' : '') +
        (a.boundary ? '<div class="cr-boundary">' + rich(a.boundary) + '</div>' : '') +
        debateEntry +
        cta +
      '</div>' +
      '<div class="cr-pane" data-cr-pane="original" style="display:none">' +
        '<div class="cr-orig">' + paras + '</div>' +
        '<div class="cr-orig-note">原帖全文以知乎为准。</div>' +
        cta +
      '</div>';
    if (authorEl) authorEl.textContent = '评论区 · 看山整理';
    setLinks(p.source_url || '#');
    scroll.scrollTop = 0;
  }

  function bindCommentUi() {
    if (!scroll) return;
    Array.prototype.forEach.call(scroll.querySelectorAll('[data-cr-tab]'), function (btn) {
      btn.addEventListener('click', function (e) {
        e.stopPropagation();
        var tab = btn.getAttribute('data-cr-tab');
        Array.prototype.forEach.call(scroll.querySelectorAll('[data-cr-tab]'), function (b) {
          b.classList.toggle('on', b === btn);
        });
        Array.prototype.forEach.call(scroll.querySelectorAll('[data-cr-pane]'), function (pane) {
          pane.style.display = pane.getAttribute('data-cr-pane') === tab ? '' : 'none';
        });
        scroll.scrollTop = 0;
      });
    });
    Array.prototype.forEach.call(scroll.querySelectorAll('.cr-talk'), function (btn) {
      btn.addEventListener('click', function (e) {
        e.stopPropagation();
        openChat();
      });
    });
    Array.prototype.forEach.call(scroll.querySelectorAll('.cr-debate'), function (btn) {
      btn.addEventListener('click', function (e) {
        e.stopPropagation();
        startDebateFromPost();
      });
    });
    Array.prototype.forEach.call(scroll.querySelectorAll('.cr-close'), function (btn) {
      btn.addEventListener('click', function (e) { e.stopPropagation(); close(); });
    });
  }

  function openChat() {
    if (!currentId) return;
    var pid = currentId;
    if (window.TZChat && window.TZChat.startPostTalk) {
      close();
      window.TZChat.startPostTalk(pid);
      return;
    }
    if (window.TZChat && window.TZChat.postChat) {
      close();
      window.TZChat.postChat(pid);
      return;
    }
    var baseUrl = BASE || ''; var home = window.TZ_HOME || (location.pathname.indexOf('/pc') >= 0 ? baseUrl + '/pc/' : baseUrl + '/m/');
    location.href = home + '?post_talk=' + encodeURIComponent(pid);
  }

  function thinkToken() {
    try { return localStorage.getItem('zhiyi_account_token') || ''; } catch (e) { return ''; }
  }

  function thinkBottom() {
    if (thinkScroll) thinkScroll.scrollTop = thinkScroll.scrollHeight;
  }

  function thinkMsg(role, text) {
    return '<div class="think-msg ' + role + '"><div class="think-bubble">' + rich(text) + '</div></div>';
  }

  function thinkQuestion(text) {
    return text ? '<div class="think-question"><b>看山想问你</b>' + rich(text) + '</div>' : '';
  }

  function thinkCardHtml(card) {
    card = card || {};
    var rows = [
      ['你现在', card.claim],
      ['最强理由', card.strongest],
      ['还没解决', card.blindspot],
      ['下一步', card.next]
    ].filter(function (x) { return x[1]; });
    return '<div class="think-card"><div class="think-card-title">你的想法卡</div>' +
      rows.map(function (x) {
        return '<div class="think-card-row"><b>' + esc(x[0]) + '</b><span>' + esc(x[1]) + '</span></div>';
      }).join('') + '</div>' +
      '<button class="think-end" id="readerThinkEnd" type="button">先收在这里</button>';
  }

  function setThinkBusy(v) {
    thinkBusy = !!v;
    if (thinkSend) thinkSend.disabled = thinkBusy;
  }

  function thinkError(message) {
    if (!thinkScroll) return;
    thinkScroll.innerHTML += '<div class="think-error">' + esc(message) + '</div>';
    thinkBottom();
  }

  function closeThink(silent) {
    if (!thinkPanel) return;
    thinkPanel.classList.remove('open');
    thinkPanel.setAttribute('aria-hidden', 'true');
    if (!silent) {
      thinkSession = '';
      thinkDone = false;
      setThinkBusy(false);
    }
  }

  function openThink() {
    if (!currentId) return;
    if (!thinkPanel || !thinkScroll) return;
    thinkSession = '';
    thinkDone = false;
    if (thinkFoot) thinkFoot.style.display = 'flex';
    if (thinkInput) thinkInput.value = '';
    thinkPanel.classList.add('open');
    thinkPanel.setAttribute('aria-hidden', 'false');
    var token = thinkToken();
    if (!token) {
      thinkScroll.innerHTML = '<div class="think-error">先登录，再和看山聊聊。</div>';
      return;
    }
    thinkScroll.innerHTML = thinkMsg('assistant', '看完这篇帖子，你有什么感想或者感受？');
    thinkBottom();
    setThinkBusy(true);
    fetch((BASE || '') + '/api/thinking/start', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'Accept': 'application/json' },
      body: JSON.stringify({ token: token, post_id: Number(currentId) })
    }).then(function (r) { return r.json(); }).then(function (d) {
      if (!d || !d.ok) throw new Error((d && d.error) || '没打开');
      thinkSession = String(d.session_id || '');
      setThinkBusy(false);
    }).catch(function (e) {
      thinkError('这次没接上：' + (e && e.message ? e.message : '网络问题') + '。可以稍后再试。');
      setThinkBusy(false);
    });
  }

  function sendThink() {
    if (!thinkSession || thinkBusy || thinkDone || !thinkInput) return;
    var text = String(thinkInput.value || '').trim();
    if (!text) return;
    thinkScroll.innerHTML += thinkMsg('user', text);
    thinkInput.value = '';
    setThinkBusy(true);
    thinkBottom();
    fetch((BASE || '') + '/api/thinking/turn', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'Accept': 'application/json' },
      body: JSON.stringify({ token: thinkToken(), session_id: Number(thinkSession), text: text })
    }).then(function (r) { return r.json(); }).then(function (d) {
      if (!d || !d.ok) throw new Error((d && d.error) || '没接上');
      thinkScroll.innerHTML += thinkMsg('assistant', d.reply || '');
      if (d.question) thinkScroll.innerHTML += thinkQuestion(d.question);
      if (d.done) {
        thinkDone = true;
        if (thinkFoot) thinkFoot.style.display = 'none';
        thinkScroll.innerHTML += thinkCardHtml(d.card);
      }
      thinkBottom();
    }).catch(function (e) {
      thinkError('这句话没发出去：' + (e && e.message ? e.message : '网络问题'));
    }).then(function () {
      setThinkBusy(false);
    });
  }

  function finishThink() {
    if (!thinkSession) { closeThink(); return; }
    if (thinkDone) { closeThink(); return; }
    fetch((BASE || '') + '/api/thinking/end', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'Accept': 'application/json' },
      body: JSON.stringify({ token: thinkToken(), session_id: Number(thinkSession) })
    }).catch(function () {}).then(function () { closeThink(); });
  }

  function open(id, force, opts) {
    if (!root || !id) return;
    try { if (window.PCRail && window.PCRail.close) window.PCRail.close() } catch (e) {}
    try { if (window.TZHotScroll && window.TZHotScroll.close) window.TZHotScroll.close(true) } catch (e) {}
    if (window.TZFocus && window.TZFocus.isOpen()) window.TZFocus.close();
    if (opened && currentId === id && !force) {
      if (stage) { stage.style.transform = ''; stage.style.transition = ''; stage.style.opacity = ''; }
      if (phone) phone.style.transition = '';
      if (veil) veil.style.opacity = '';
      root.classList.add('open');
      root.setAttribute('aria-hidden', 'false');
      document.body.classList.add('reader-open');
      return;
    }
    commentMode = !!(opts && opts.comment);
    closeThink(true);
    currentId = id;
    opened = true;
    loadSeq += 1;
    var seq = loadSeq;

    if (stage) { stage.style.transform = ''; stage.style.transition = ''; stage.style.opacity = ''; }
    if (phone) phone.style.transition = '';
    if (veil) veil.style.opacity = '';
    root.classList.add('open');
    root.setAttribute('aria-hidden', 'false');
    document.body.classList.add('reader-open');
    if (window.TZKanshanPet && window.TZKanshanPet.close) window.TZKanshanPet.close();

    if (authorEl) authorEl.textContent = '站内试读';
    setLinks('#');
    showLoading();

    var ctrl = window.AbortController ? new AbortController() : null;
    var timer = setTimeout(function () {
      if (ctrl) ctrl.abort();
    }, 8000);
    fetch((BASE || '') + '/api/story/' + encodeURIComponent(id), ctrl ? { signal: ctrl.signal } : {})
      .then(function (r) { return r.json(); })
      .then(function (d) {
        clearTimeout(timer);
        if (!opened || seq !== loadSeq) return;
        var p = (d && d.post) || d;
        if (!p || (!p.title && !p.content)) throw new Error('empty');
        currentPost = p;
        rememberRead(currentId, p);
        if (commentMode && p.comment_analysis) {
          renderCommentView(p);
          bindCommentUi();
        } else {
          render(p);
        }
      })
      .catch(function () {
        clearTimeout(timer);
        if (!opened || seq !== loadSeq) return;
        showError();
      });
  }

  function close() {
    if (!root || !opened) return;
    opened = false;
    commentMode = false;
    loadSeq += 1;
    if (stage) stage.style.transform = '';
    if (stage) stage.style.transition = '';
    if (phone) phone.style.transition = '';
    if (veil) veil.style.opacity = '';
    root.classList.remove('open');
    root.setAttribute('aria-hidden', 'true');
    document.body.classList.remove('reader-open');
    closeThink(true);
  }

  function resetDrag() {
    drag = null;
    if (phone) phone.style.transition = '';
    if (stage) {
      stage.style.transition = '';
      stage.style.transform = '';
    }
    if (veil) veil.style.opacity = '';
  }

  function onPointerDown(e) {
    if (!opened || !phone) return;
    if (e.button != null && e.button !== 0) return;
    drag = {
      id: e.pointerId,
      startX: e.clientX,
      startY: e.clientY,
      dx: 0,
      active: false,
      vertical: false
    };
  }

  function onPointerMove(e) {
    if (!drag || e.pointerId !== drag.id) return;
    var dx = e.clientX - drag.startX;
    var dy = e.clientY - drag.startY;
    if (!drag.active && !drag.vertical) {
      if (Math.abs(dx) > 13 && Math.abs(dx) > Math.abs(dy) * 1.25) {
        drag.active = true;
        suppressClick = true;
        if (stage) stage.style.transition = 'none';
        if (phone) {
          phone.style.transition = 'none';
          try { phone.setPointerCapture(e.pointerId); } catch (err) {}
        }
      } else if (Math.abs(dy) > 11 && Math.abs(dy) > Math.abs(dx) * 1.25) {
        drag.vertical = true;
        return;
      }
    }
    if (!drag.active) return;
    drag.dx = Math.max(0, dx);
    if (stage) stage.style.transform = 'translateX(' + Math.round(drag.dx) + 'px)';
    if (veil) veil.style.opacity = String(Math.max(0.05, 1 - drag.dx / 420));
    if (e.cancelable) e.preventDefault();
  }

  function onPointerUp(e) {
    if (!drag || e.pointerId !== drag.id) return;
    var dx = drag.dx;
    var active = drag.active;
    var pointerId = drag.id;
    try { if (phone && phone.releasePointerCapture) phone.releasePointerCapture(pointerId); } catch (err) {}
    resetDrag();
    if (!active) return;
    setTimeout(function () { suppressClick = false; }, 380);
    if (dx > 110) {
      close();
    }
  }

  function onPointerCancel(e) {
    if (!drag || e.pointerId !== drag.id) return;
    resetDrag();
    suppressClick = false;
  }

  if (root) {
    if (phone) {
      phone.addEventListener('pointerdown', onPointerDown);
      phone.addEventListener('pointermove', onPointerMove);
      phone.addEventListener('pointerup', onPointerUp);
      phone.addEventListener('pointercancel', onPointerCancel);
      phone.addEventListener('click', function (e) {
        if (suppressClick) { e.preventDefault(); e.stopPropagation(); }
      }, true);
    }
    root.addEventListener('click', function (e) {
      if (e.target === veil) e.stopPropagation();
    });
    if (thinkPanel) {
      thinkPanel.addEventListener('pointerdown', function (e) { e.stopPropagation(); });
      thinkPanel.addEventListener('click', function (e) {
        var t = e.target;
        if (!t) return;
        if (t.id === 'readerThinkEnd') { e.stopPropagation(); finishThink(); }
      });
    }
    if (thinkClose) thinkClose.addEventListener('click', function (e) {
      e.stopPropagation();
      closeThink();
    });
    if (thinkSend) thinkSend.addEventListener('click', function (e) {
      e.stopPropagation();
      sendThink();
    });
    if (thinkInput) {
      thinkInput.addEventListener('keydown', function (e) {
        if (e.key === 'Enter' && !e.shiftKey) {
          e.preventDefault();
          sendThink();
        }
      });
      thinkInput.addEventListener('input', function () {
        thinkInput.style.height = '36px';
        thinkInput.style.height = Math.min(96, thinkInput.scrollHeight) + 'px';
      });
    }
    if (scroll) {
      scroll.addEventListener('click', function (e) {
        var t = e.target;
        if (t && t.id === 'readerThinkOpen') {
          e.stopPropagation();
          openChat();
        }
      });
    }
    document.addEventListener('keydown', function (e) {
      if (e.key === 'Escape' && opened) close();
    });
  }

  window.TZStoryReader = {
    open: open,
    openComment: function (id) { open(id, true, { comment: true }); },
    close: close,
    isOpen: function () { return opened; }
  };
})();



