/* 观潮 · 手机端帖子阅读器
 * 数据：GET /api/story/{id} → {title, source_url, source_author, summary, content,
 *   author_avatar, vote_count, comment_count, comments:[{content,author}], tags}
 * 站内读全文 + 热评；底部留「去知乎看原帖」，刘看山形象用 img/kanshan-phone.png（没有则占位）。
 */
(function () {
  const qs = new URLSearchParams(location.search);
  const id = qs.get('id') || qs.get('story') || '';
  const extUrl = (() => {
    const u = qs.get('url') || '';
    return /^https?:\/\//i.test(u) ? u : '';
  })();
  const extTitle = qs.get('title') || '';
  const extAuthor = qs.get('author') || '';
  const extSnippet = qs.get('snippet') || '';
  const $ = (s) => document.querySelector(s);
  const esc = (s) => String(s == null ? '' : s).replace(/[&<>"']/g, (c) => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'
  }[c]));

  function looksLikeMath(tex) {
    const s = String(tex == null ? '' : tex).trim();
    if (!s) return false;
    if (/[\u4e00-\u9fa5]/.test(s) && !/\\(?:text|mathrm|operatorname|mbox|textnormal)\s*\{/.test(s)) return false;
    return /[\\^_=+\-*/<>]|[0-9]|[A-Za-z]/.test(s);
  }

  function mathFallback(tex, display) {
    const html = '<span class="math-fallback">' + esc(tex) + '</span>';
    return display ? '<div class="math-block math-fallback-block">' + html + '</div>' : html;
  }

  function mathError(display) {
    const html = '<span class="math-fallback math-error">公式格式有误</span>';
    return display ? '<div class="math-block math-fallback-block">' + html + '</div>' : html;
  }

  function renderTex(tex, display) {
    if (!window.katex || !katex.renderToString) return mathFallback(tex, display);
    try {
      const out = katex.renderToString(tex, {
        displayMode: !!display, throwOnError: true, strict: 'ignore', trust: false
      });
      return display ? '<div class="math-block">' + out + '</div>' : out;
    } catch (e) {
      return mathError(display);
    }
  }

  function rich(input) {
    let src = String(input == null ? '' : input);
    const store = [];
    function pushMath(tex, display) {
      if (!display && !looksLikeMath(tex)) return false;
      store.push({ tex: tex, display: display });
      return true;
    }
    src = src.replace(/\\\[([\s\S]+?)\\\]/g, (_, tex) => pushMath(tex, true) ? '@@KTX' + (store.length - 1) + '@@' : _);
    src = src.replace(/\\\(([\s\S]+?)\\\)/g, (_, tex) => pushMath(tex, false) ? '@@KTX' + (store.length - 1) + '@@' : _);
    src = src.replace(/\$\$([\s\S]+?)\$\$/g, (_, tex) => pushMath(tex, true) ? '@@KTX' + (store.length - 1) + '@@' : _);
    src = src.replace(/\$([^\$\n]+?)\$/g, (_, tex) => pushMath(tex, false) ? '@@KTX' + (store.length - 1) + '@@' : _);
    const html = esc(src)
      .replace(/`([^`]+)`/g, '<code>$1</code>')
      .replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>')
      .replace(/\n/g, '<br>');
    return html.replace(/@@KTX(\d+)@@/g, (_, i) => store[Number(i)] ? renderTex(store[Number(i)].tex, store[Number(i)].display) : '');
  }

  document.getElementById('back').onclick = () => { history.length > 1 ? history.back() : (location.href = './'); };
  document.getElementById('btnBack').onclick = () => { location.href = './'; };

  // 刘看山素材槽：静态挥手 PNG + 点击说一句，不抢正文
  (function () {
    const box = document.getElementById('mascot');
    if (!box) return;
    const im = new Image();
    im.onload = function () { box.innerHTML = '<img src="' + im.src + '" alt="刘看山">'; };
    im.src = 'img/kanshan-phone.png?v=20261116a';

    const wrap = box.parentElement;
    if (!wrap) return;
    const say = document.createElement('div');
    say.className = 'mascot-say';
    say.setAttribute('role', 'status');
    say.textContent = '看山陪你读。';
    wrap.appendChild(say);
    let sayTimer = null;
    wrap.addEventListener('click', function () {
      const shown = say.classList.toggle('show');
      if (sayTimer) { clearTimeout(sayTimer); sayTimer = null; }
      if (shown) {
        sayTimer = setTimeout(function () { say.classList.remove('show') }, 4200);
      }
    });
  })();

  function render(d) {
    const avatar = d.author_avatar
      ? '<img src="' + esc(d.author_avatar) + '" alt="">'
      : '<span>知乎</span>';
    const stats = [];
    if (d.vote_count) stats.push('👍 ' + Number(d.vote_count).toLocaleString());
    if (d.comment_count) stats.push('💬 ' + Number(d.comment_count).toLocaleString() + ' 条评论');
    const body = (d.content || d.summary || '').trim();
    const paras = body
      ? body.split(/\n+/).filter((p) => p.trim()).map((p) => '<p>' + rich(p.trim()) + '</p>').join('')
      : '<p class="empty">这篇帖子暂时没有抓到正文，可以去知乎看原文。</p>';

    const cms = (d.comments || []).filter((c) => c && (c.content || c.Content)).slice(0, 5);
    const cmHtml = cms.length
      ? cms.map((c) => {
          const t = (c.content || c.Content || '').trim();
          const n = (c.author || c.AuthorName || '知乎网友');
          return '<div class="cm"><div class="cm-av">' + esc(n.slice(0, 1)) + '</div>' +
            '<div class="cm-body"><span class="cm-name">' + esc(n) + '</span>' + rich(t) + '</div></div>';
        }).join('')
      : '<div class="empty">这篇帖子暂时没有返回热评。</div>';

    document.getElementById('topTitle').textContent = '帖子';
    const bodyNote = body
      ? '<div class="excerpt-note">站内为知乎开放平台返回的正文节选（' + body.length + ' 字），完整全文见底部「去知乎读原文」。</div>'
      : '';

    document.getElementById('content').innerHTML =
      '<div class="p-title">' + rich(d.title || '知乎帖子') + '</div>' +
      '<div class="author"><div class="avatar">' + avatar + '</div>' +
        '<div><div class="a-name">' + esc(d.source_author || '知乎用户') + '</div>' +
        '<div class="a-sub">' + esc(d.tags || '知乎 · 帖子') + '</div></div></div>' +
      (stats.length ? '<div class="stats">' + stats.map((s) => '<span>' + esc(s) + '</span>').join('') + '</div>' : '') +
      bodyNote +
      '<div class="body">' + paras + '</div>' +
      '<div class="divider"></div>' +
      '<div class="cm-title">热评 <span style="font-weight:400;color:#7b8496;font-size:12px;">来自知乎</span></div>' +
      cmHtml;

    document.getElementById('srcLink').href = d.source_url || '#';
    document.getElementById('btnOrigin').href = d.source_url || '#';
    document.title = (d.title || '帖子') + ' · 观潮';
    window.scrollTo(0, 0);
  }

  if (!id) {
    if (!extUrl) {
      document.getElementById('content').innerHTML = '<div class="loading">没带帖子 id，返回对话里点卡片进来。</div>';
      return;
    }
    render({
      title: extTitle || '知乎帖子',
      source_author: extAuthor || '知乎用户',
      source_url: extUrl,
      summary: extSnippet,
      content: extSnippet,
      vote_count: Number(qs.get('vote')) || 0,
      comment_count: Number(qs.get('comment')) || 0,
      comments: [],
      tags: '知乎'
    });
    return;
  }
  fetch((window.TZ_BASE||'') + '/api/story/' + encodeURIComponent(id), { headers: { 'Accept': 'application/json' } })
    .then((r) => r.json())
    .then((d) => {
      const p = (d && d.post) || d
      if (!p || (!p.title && !p.content)) throw new Error('empty')
      render(p)
    })
    .catch(() => {
      document.getElementById('content').innerHTML =
        '<div class="loading">帖子没打开成功，可能是网络或链接过期。回对话里再点一次试试。</div>';
    });
})();
