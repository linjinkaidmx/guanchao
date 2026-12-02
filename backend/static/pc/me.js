/* 我的·账号页 · 知乎 OAuth 登录 + 登录态展示/退出 + 我的知乎创作 */
(function () {
  'use strict'
  var LS_TOKEN = 'zhiyi_account_token'
  var LS_USER = 'zhiyi_account_user'
  var API = window.TZ_BASE || ''
  var IS_DRAWER = location.search.indexOf('drawer=1') >= 0
  var bodyEl = document.getElementById('body')
  var exploreLoaded = false
  function parentWin() {
    try { return (window.parent && window.parent !== window) ? window.parent : null } catch (e) { return null }
  }
  function navTop(url) {
    try {
      if (window.top && window.top !== window) { window.top.location.href = url; return }
    } catch (e) {}
    location.href = url
  }
  function getToken() { try { return localStorage.getItem(LS_TOKEN) || '' } catch (e) { return '' } }
  function getUser() { try { return localStorage.getItem(LS_USER) || '' } catch (e) { return '' } }
  function esc(s) { var d = document.createElement('div'); d.textContent = s == null ? '' : String(s); return d.innerHTML }
  function toast(m) { var t = document.createElement('div'); t.className = 'toast'; t.textContent = m; document.body.appendChild(t); setTimeout(function () { t.remove() }, 1500) }

  // 接住知乎回调带回的 token（OAuth 回调会跳到 /m/me?zhihu_token=...&name=...）
  function adoptCallback() {
    try {
      var sp = new URLSearchParams(location.search)
      var tok = sp.get('zhihu_token'), name = sp.get('name') || '', err = sp.get('zhihu_error')
      if (tok) {
        localStorage.setItem(LS_TOKEN, tok)
        if (name) localStorage.setItem(LS_USER, name)
        history.replaceState({}, document.title, location.pathname)
        return { ok: true }
      } else if (err) {
        history.replaceState({}, document.title, location.pathname)
        return { ok: false, err: err }
      }
    } catch (e) {}
    return null
  }

  var TYPE_LABEL = { answer: '回答', article: '文章', zvideo: '视频', pin: '想法', question: '问题' }
  function formatDate(sec) {
    var n = Number(sec || 0)
    if (!n) return ''
    try { return new Date(n * 1000).toLocaleDateString('zh-CN') } catch (e) { return '' }
  }
  function safeUrl(u) {
    u = String(u || '').trim()
    return /^https?:\/\//i.test(u) ? u : ''
  }

  function zhihuHeader(count) {
    return '<div class="zhihu-head"><div><div class="zhihu-title">我的知乎</div>' +
      '<div class="zhihu-sub">你发布的回答、文章和想法</div></div>' +
      (count ? '<span class="zhihu-count">' + count + ' 条</span>' : '') + '</div>'
  }

  function renderZhihuState(html) {
    var card = document.getElementById('zhihuCard')
    if (card) card.innerHTML = zhihuHeader(0) + html
  }

  function renderZhihuItems(items) {
    var card = document.getElementById('zhihuCard')
    if (!card) return
    if (!items || !items.length) {
      card.innerHTML = zhihuHeader(0) +
        '<div class="zhihu-empty"><div class="zhihu-empty-title">还没有公开创作</div>' +
        '<p>你在知乎发布的回答、文章或想法，会在这里出现。</p></div>'
      return
    }
    var html = zhihuHeader(items.length)
    for (var i = 0; i < items.length; i++) {
      var it = items[i] || {}
      var url = safeUrl(it.url)
      var tag = url ? 'a' : 'div'
      var attr = url ? ' href="' + esc(url) + '" target="_blank" rel="noopener"' : ''
      var summary = (it.summary || '').trim()
      html += '<' + tag + ' class="zhihu-item"' + attr + '>' +
        '<div class="zhihu-meta"><span class="zhihu-type">' + esc(TYPE_LABEL[it.content_type] || '内容') + '</span>' +
        (formatDate(it.created_at) ? '<span class="zhihu-date">' + esc(formatDate(it.created_at)) + '</span>' : '') +
        '</div>' +
        '<div class="zhihu-item-title">' + esc(it.title || '（无标题）') + '</div>' +
        (summary ? '<div class="zhihu-summary">' + esc(summary) + '</div>' : '') +
        '<div class="zhihu-stats">赞同 ' + Number(it.like_count || 0) + ' · 评论 ' +
        Number(it.comment_count || 0) + ' · 收藏 ' + Number(it.favorite_count || 0) +
        (url ? ' · 在知乎打开 ›' : '') + '</div>' +
        '</' + tag + '>'
    }
    card.innerHTML = html
  }

  function loadZhihu(token) {
    var card = document.getElementById('zhihuCard')
    if (!card) return
    card.innerHTML = zhihuHeader(0) + '<div class="zhihu-loading">正在读取你的知乎创作…</div>'
    fetch(API + '/api/zhihu/my-contents', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ token: token, content_type: 'all', limit: 20 })
    }).then(function (r) { return r.json() }).then(function (d) {
      if (d && d.ok) {
        var st = document.getElementById('meStatZhihu')
        if (st) st.textContent = String((d.items || []).length)
        renderZhihuItems(d.items || []); return
      }
      if (d && d.mock_oauth) {
        card.innerHTML = zhihuHeader(0) +
          '<div class="zhihu-empty"><div class="zhihu-empty-title">演示授权模式</div>' +
          '<p>' + esc(d.error || '接入知乎 App Key 后才能读取真实创作。') + '</p></div>'
        return
      }
      if (d && d.needs_oauth) {
        var msg = d.oauth_expired ? '知乎授权已过期，请重新绑定。' : '只展示你自己的公开创作，不会读取别人的内容。'
        card.innerHTML = zhihuHeader(0) + (IS_DRAWER
          ? '<div class="zhihu-bind-row"><div class="zhihu-bind-copy"><b>绑定知乎账号后可见</b><span>' + msg + '</span></div>' +
            '<button class="zhihu-btn" id="zhihuBind">去绑定</button></div>'
          : '<div class="zhihu-empty"><div class="zhihu-empty-title">绑定知乎账号后可见</div>' +
            '<p>' + msg + '</p>' +
            '<button class="zhihu-btn" id="zhihuBind">去绑定知乎账号</button></div>')
        var b = document.getElementById('zhihuBind')
        if (b) b.addEventListener('click', function () { navTop(API + '/api/auth/zhihu/login') })
        return
      }
      card.innerHTML = zhihuHeader(0) +
        '<div class="zhihu-empty"><div class="zhihu-empty-title">暂时拉不到</div>' +
        '<p>' + esc((d && d.error) || '稍后再试一次。') + '</p>' +
        '<button class="zhihu-btn" id="zhihuRetry">重试</button></div>'
      var r = document.getElementById('zhihuRetry')
      if (r) r.addEventListener('click', function () { loadZhihu(token) })
    }).catch(function () {
      renderZhihuState('<div class="zhihu-empty"><div class="zhihu-empty-title">暂时拉不到</div><p>网络不太稳定，稍后再试。</p></div>')
    })
  }

  // 画像数据概览：只显示本次拉到的公开样本数量，不把数量当用户总量。
  function loadZhihuSnapshot(token) {
    var card = document.getElementById('zhihuDataCard')
    if (!card) return
    fetch(API + '/api/zhihu/my-profile', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ token: token, contents_limit: 20, followees_limit: 20,
        favlists_limit: 20, collections_limit: 20 })
    }).then(function (r) { return r.json() }).then(function (d) {
      if (!d || !d.ok) { card.style.display = 'none'; return }
      var sec = d.sections || {}
      function n(k) { return (sec[k] && sec[k].items) ? sec[k].items.length : 0 }
      card.innerHTML =
        '<div class="zprofile-head"><div><div class="zprofile-title">知乎画像数据</div>' +
        '<div class="zprofile-sub">公开创作、关注与收藏样本</div></div>' +
        '<span class="zprofile-tag">公开范围</span></div>' +
        '<div class="zprofile-grid">' +
        '<div class="zprofile-cell"><b>' + n('contents') + '</b><span>公开创作</span></div>' +
        '<div class="zprofile-cell"><b>' + n('followees') + '</b><span>关注的人</span></div>' +
        '<div class="zprofile-cell"><b>' + n('favlists') + '</b><span>公开收藏夹</span></div>' +
        '<div class="zprofile-cell"><b>' + n('collections') + '</b><span>近期收藏</span></div>' +
        '</div>' +
        '<div class="zprofile-note">以上是本次拉到的公开样本，不是账号总量。收藏为近期收藏，不等于完整历史；后续画像只使用这些可解释样本。</div>'
      card.style.display = 'block'
    }).catch(function () { card.style.display = 'none' })
  }

  function cocoonHeader(sub) {
    return '<div class="cocoon-head"><div><div class="cocoon-title">我的信息画像</div>' +
      '<div class="cocoon-sub">' + esc(sub) + '</div></div>' +
      '<button class="cocoon-refresh" id="cocoonRefresh">刷新</button></div>'
  }

  // 五个轴：只画信息宽度、来源、不同说法、开放、行动。
  // 图里不写分数，分数只参与顶点位置；轴标签是图上唯一的文字。
  var COCOON_AXES = [
    { key: 'breadth', label: '宽度' },
    { key: 'source_diversity', label: '来源' },
    { key: 'stance_heterogeneity', label: '不同说法' },
    { key: 'openness', label: '开放' },
    { key: 'action_connection', label: '行动' }
  ]

  function dimByKey(dims, key) {
    for (var i = 0; i < dims.length; i++) {
      if (dims[i] && dims[i].key === key) return dims[i]
    }
    return null
  }

  function radarSvg(dims) {
    var CX = 180, CY = 166, R = 96, LABEL_R = 130, MIN_VALUE = 0.25
    var angles = []
    for (var a = 0; a < 5; a++) angles.push(-Math.PI / 2 + a * Math.PI * 2 / 5)
    function round(n) { return Math.round(n * 10) / 10 }
    function point(r, i) {
      return [CX + Math.cos(angles[i]) * r, CY + Math.sin(angles[i]) * r]
    }
    var vals = [], points = [], emptyFlags = [], unknown = 0, low = false
    for (var i = 0; i < 5; i++) {
      var it = dimByKey(dims, COCOON_AXES[i].key)
      var raw = (it && it.score != null) ? Number(it.score) : null
      var noData = raw == null || isNaN(raw)
      var v = noData ? MIN_VALUE : Math.max(MIN_VALUE, Math.min(1, raw))
      vals.push(v)
      points.push(point(R * v, i))
      emptyFlags.push(noData)
      if (noData) unknown++
      if (it && it.confidence === 'low') low = true
    }

    var grid = ''
    var levels = [0.25, 0.5, 0.75, 1]
    for (var l = 0; l < levels.length; l++) {
      var ring = []
      for (var j = 0; j < 5; j++) {
        var p = point(R * levels[l], j)
        ring.push(round(p[0]) + ',' + round(p[1]))
      }
      grid += '<polygon class="cocoon-radar-grid' + (l === levels.length - 1 ? ' is-outer' : '') +
        '" points="' + ring.join(' ') + '"></polygon>'
    }

    var spokes = ''
    for (var s = 0; s < 5; s++) {
      var end = point(R, s)
      spokes += '<line class="cocoon-radar-spoke" x1="' + CX + '" y1="' + CY +
        '" x2="' + round(end[0]) + '" y2="' + round(end[1]) + '"></line>'
    }

    var labels = ''
    for (var t = 0; t < 5; t++) {
      var lp = point(LABEL_R, t)
      var anchor = lp[0] < CX - 4 ? 'end' : (lp[0] > CX + 4 ? 'start' : 'middle')
      labels += '<text class="cocoon-radar-label' + (emptyFlags[t] ? ' is-empty' : '') +
        '" x="' + round(lp[0]) + '" y="' + round(lp[1] + 2) +
        '" text-anchor="' + anchor + '" dominant-baseline="middle">' +
        esc(COCOON_AXES[t].label) + '</text>'
    }

    var knownPoints = []
    for (var k = 0; k < 5; k++) {
      knownPoints.push(round(points[k][0]) + ',' + round(points[k][1]))
    }
    var shape = '<polygon class="cocoon-radar-shape' + ((low || unknown) ? ' is-low' : '') +
      '" points="' + knownPoints.join(' ') + '"></polygon>'

    var dots = ''
    for (var d = 0; d < 5; d++) {
      var dim = dimByKey(dims, COCOON_AXES[d].key)
      var empty = !dim || dim.score == null
      var zero = dim && dim.score != null && Number(dim.score) === 0
      var cls = 'cocoon-radar-point'
      if (empty) cls += ' is-empty'
      else if (zero || (dim && dim.confidence === 'low')) cls += ' is-low'
      else if (dim && dim.confidence === 'medium') cls += ' is-medium'
      dots += '<circle class="' + cls + '" cx="' + round(points[d][0]) + '" cy="' + round(points[d][1]) + '" r="3.5"></circle>'
    }

    return '<svg class="cocoon-radar" viewBox="0 0 360 300" role="img" aria-label="五轴信息画像">' +
      grid + spokes + shape + dots +
      '<circle class="cocoon-radar-center" cx="' + CX + '" cy="' + CY + '" r="2.5"></circle>' +
      labels + '</svg>'
  }

  function radarCaption(dims) {
    var unknown = 0, low = 0
    for (var i = 0; i < COCOON_AXES.length; i++) {
      var it = dimByKey(dims, COCOON_AXES[i].key)
      if (!it || it.score == null) unknown++
      else if (it.confidence === 'low') low++
    }
    var text = '越靠外，说明看得更宽、来源更杂、不同说法更多、更愿意听、更会行动。'
    if (unknown) text += ' 没有数据的轴先落在最内圈，等样本补上后再往外走。'
    else if (low) text += ' 虚线表示有些轴还只是低置信。'
    return text
  }

  function renderCocoon(d) {
    var card = document.getElementById('cocoonCard')
    if (!card) return
    exploreLoaded = false
    var src = d.sources || {}
    var sub = src.zhihu ? '知乎公开样本 + 最近对话' : '最近对话；绑定知乎后补上公开样本'
    if (src.zhihu_status === 'mock') sub = '最近对话；当前知乎为演示授权'
    var dims = d.dimensions || []
    if (!dims.length) {
      card.innerHTML = cocoonHeader(sub) +
        '<div class="cocoon-empty">还没有足够样本，先绑定知乎或聊几次，再来看这张卡。</div>'
      bindCocoonRefresh()
      return
    }
    var html = cocoonHeader(sub) +
      '<div class="cocoon-headline">' + esc(d.headline || '当前画像') + '</div>' +
      '<div class="cocoon-radar-wrap">' + radarSvg(dims) + '</div>' +
      '<div class="cocoon-radar-caption">' + esc(radarCaption(dims)) + '</div>'
    if (d.next_probes && d.next_probes.length) {
      html += '<div class="cocoon-probe">下一步可以聊：' + esc(d.next_probes[0]) + '</div>'
    }
    html += '<div class="cocoon-note">这张图只用最近对话与公开样本，不推断敏感信息；虚线或灰轴表示样本还没跟上。</div>' +
      '<div class="cocoon-explore">' +
      '<button class="cocoon-explore-btn" id="cocoonExploreBtn">让刘看山找两篇帖子</button>' +
      '<div class="cocoon-explore-hint">刘看山会按你最近看的内容，找两篇原帖。</div>' +
      '<div class="cocoon-explore-result" id="cocoonExploreResult"></div>' +
      '</div>'
    card.innerHTML = html
    bindCocoonRefresh()
    bindCocoonExplore()
  }

  function bindCocoonExplore() {
    var b = document.getElementById('cocoonExploreBtn')
    if (b) b.addEventListener('click', function () { loadExplore(getToken(), exploreLoaded) })
  }

  function readerHref(c) {
    var q = []
    if (c.url) q.push('url=' + encodeURIComponent(c.url))
    if (c.title) q.push('title=' + encodeURIComponent(c.title))
    if (c.author) q.push('author=' + encodeURIComponent(c.author))
    if (c.snippet) q.push('snippet=' + encodeURIComponent(String(c.snippet).slice(0, 300)))
    if (c.vote_count) q.push('vote=' + encodeURIComponent(c.vote_count))
    if (c.comment_count) q.push('comment=' + encodeURIComponent(c.comment_count))
    return q.length ? (window.TZ_BASE||'') + '/m/post.html?' + q.join('&') : ''
  }

  function renderExplore(d) {
    var box = document.getElementById('cocoonExploreResult')
    if (!box) return
    var cards = d.cards || []
    var lead = cards.length > 1 ? '给你找了两篇，可能和你最近看的内容有关。' : '给你找了这篇，可能和你最近看的内容有关。'
    if (!cards.length) lead = '这次没找到合适的，晚点再给你找。'
    var html = '<div class="cocoon-msg">' +
      '<div class="cocoon-msg-head"><span class="cocoon-msg-avatar">刘</span>' +
      '<span class="cocoon-msg-name">刘看山</span></div>' +
      '<div class="cocoon-msg-text">' + esc(lead) + '</div></div>'
    for (var i = 0; i < cards.length; i++) {
      var c = cards[i] || {}
      var url = safeUrl(c.url)
      var pid = c.post_id ? String(c.post_id) : ''
      var reader = pid ? (window.TZ_BASE||'') + '/m/post.html?id=' + encodeURIComponent(pid) : readerHref(c)
      var meta = []
      if (c.author) meta.push(c.author)
      if (c.vote_count) meta.push('赞同 ' + c.vote_count)
      if (c.comment_count) meta.push('评论 ' + c.comment_count)
      html += '<article class="cocoon-post">' +
        (reader ? '<a class="cocoon-post-title" href="' + esc(reader) + '"' +
                    (pid ? ' data-post-id="' + esc(pid) + '"' : '') + '>' + esc(c.title || '') + '</a>'
                : (url ? '<a class="cocoon-post-title" href="' + esc(url) + '" target="_blank" rel="noopener">' + esc(c.title || '') + '</a>'
                       : '<div class="cocoon-post-title">' + esc(c.title || '') + '</div>')) +
        '<div class="cocoon-post-meta">' + esc(meta.join(' · ') || '知乎') + '</div>' +
        '</article>'
    }
    box.innerHTML = html
    Array.prototype.forEach.call(box.querySelectorAll('.cocoon-post-title[data-post-id]'), function (a) {
      a.addEventListener('click', function (e) {
        var pid = a.getAttribute('data-post-id')
        var pw = parentWin()
        if (pid && IS_DRAWER && pw && pw.TZStoryReader && pw.TZStoryReader.open) {
          e.preventDefault()
          if (pw.PCMeDrawer && pw.PCMeDrawer.close) pw.PCMeDrawer.close()
          pw.TZStoryReader.open(pid)
          return
        }
        if (pid && window.TZStoryReader && window.TZStoryReader.open) {
          e.preventDefault()
          window.TZStoryReader.open(pid)
        }
      })
    })
  }

  function loadExplore(token, refresh) {
    var box = document.getElementById('cocoonExploreResult')
    var btn = document.getElementById('cocoonExploreBtn')
    if (!box || !btn) return
    btn.disabled = true
    btn.textContent = '正在找…'
    box.innerHTML = '<div class="cocoon-msg"><div class="cocoon-msg-head">' +
      '<span class="cocoon-msg-avatar">刘</span><span class="cocoon-msg-name">刘看山</span></div>' +
      '<div class="cocoon-msg-text">正在找帖子…</div></div>'
    fetch(API + '/api/profile/cocoon/explore', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ token: token, refresh: !!refresh })
    }).then(function (r) { return r.json() }).then(function (d) {
      btn.disabled = false
      if (d && d.ok) {
        exploreLoaded = true
        btn.textContent = '再找两篇'
        renderExplore(d)
        return
      }
      btn.textContent = exploreLoaded ? '再找两篇' : '让刘看山找两篇帖子'
      box.innerHTML = '<div class="cocoon-msg"><div class="cocoon-msg-head">' +
        '<span class="cocoon-msg-avatar">刘</span><span class="cocoon-msg-name">刘看山</span></div>' +
        '<div class="cocoon-msg-text">这次没找到合适的，晚点再给你找。</div></div>'
    }).catch(function () {
      btn.disabled = false
      btn.textContent = exploreLoaded ? '再找两篇' : '让刘看山找两篇帖子'
      box.innerHTML = '<div class="cocoon-msg"><div class="cocoon-msg-head">' +
        '<span class="cocoon-msg-avatar">刘</span><span class="cocoon-msg-name">刘看山</span></div>' +
        '<div class="cocoon-msg-text">网络不太稳定，过一会儿再试。</div></div>'
    })
  }

  function bindCocoonRefresh() {
    var b = document.getElementById('cocoonRefresh')
    if (b) b.addEventListener('click', function () { loadCocoon(getToken(), true) })
  }

  function loadCocoon(token, force) {
    var card = document.getElementById('cocoonCard')
    if (!card) return
    card.innerHTML = '<div class="cocoon-head"><div><div class="cocoon-title">我的信息画像</div>' +
      '<div class="cocoon-sub">正在读取公开样本和最近对话…</div></div></div>' +
      '<div class="cocoon-loading">只生成派生结论，不保存你的收藏原文。</div>'
    fetch(API + '/api/profile/cocoon', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ token: token, refresh: !!force })
    }).then(function (r) { return r.json() }).then(function (d) {
      if (d && d.ok) { renderCocoon(d); return }
      card.innerHTML = cocoonHeader('暂时没有生成画像') +
        '<div class="cocoon-empty">' + esc((d && d.error) || '稍后再试一次。') + '</div>'
      bindCocoonRefresh()
    }).catch(function () {
      card.innerHTML = cocoonHeader('暂时没有生成画像') +
        '<div class="cocoon-empty">网络不太稳定，稍后再试。</div>'
      bindCocoonRefresh()
    })
  }

  function renderOnboarding(p, token) {
    var card = document.getElementById('onboardCard')
    if (!card) return
    function chip(x, extra) {
      return '<span class="onboard-chip' + (extra || '') + '">' + esc((x && x.label) || '') + '</span>'
    }
    if (!p) {
      card.innerHTML =
        '<div class="onboard-head"><div><div class="onboard-title">我的信息食谱</div>' +
        '<div class="onboard-sub">看山还不知道先给你看什么。</div></div></div>' +
        '<div class="onboard-empty">花 30 秒选一下你最近关心的领域，后面推的帖子会更像你，也会留一个你想拓宽的角落。</div>' +
        '<button class="onboard-action" id="onboardAction">开始选择</button>'
      document.getElementById('onboardAction').addEventListener('click', function () {
        var pw = parentWin()
        var ob = (IS_DRAWER && pw && pw.TZOnboard) ? pw.TZOnboard : window.TZOnboard
        ob.open({
          token: token,
          onDone: function () {
            toast('已经记下')
            loadOnboarding(token)
            loadCocoon(token, true)
            if (pw && pw.PCProfile && pw.PCProfile.load) pw.PCProfile.load(true)
          }
        })
      })
      return
    }
    var interests = (p.interests || []).map(function (x) { return chip(x) }).join('')
    var stretch = (p.stretch || []).map(function (x) { return chip(x, ' stretch') }).join('')
    var stDiet = document.getElementById('meStatDiet')
    if (stDiet) stDiet.textContent = String(Math.max(loadLocalDietCount(), (p.interests || []).length + (p.stretch || []).length))
    var helpMap = {
      facts: '先把事实和来源摆清',
      clarify: '一次给几种说法，不逼你马上判断',
      challenge: '先给最强反方，再问哪一点最扎',
      decide: '给亲历者的经验和代价'
    }
    var helpKey = (p.help_intent && p.help_intent.key) || ''
    var helpText = helpMap[helpKey] || (p.help_intent && p.help_intent.label) || '先陪你看看'
    card.innerHTML =
      '<div class="onboard-head"><div><div class="onboard-title">我的信息食谱</div>' +
      '<div class="onboard-sub">先按这个来，不合适随时改。这是起点，不是结论。</div></div>' +
      '<button class="onboard-edit" id="onboardEdit">调整</button></div>' +
      '<div class="onboard-chips">' + interests + stretch + '</div>' +
      '<div class="onboard-meta">' +
      '<div>你在这个话题上：<b>' + esc((p.relation && p.relation.label) || '还没说') + '</b></div>' +
      '<div>看到相反说法：<b>' + esc((p.counter_style && p.counter_style.label) || '还没说') + '</b></div>' +
      '<div>当时情绪：<b>' + esc((p.emotion && p.emotion.label) || '还没说') + '</b></div>' +
      '<div>看山会：<b>' + esc(helpText) + '</b></div>' +
      '</div>'
    document.getElementById('onboardEdit').addEventListener('click', function () {
      var pw = parentWin()
      var ob = (IS_DRAWER && pw && pw.TZOnboard) ? pw.TZOnboard : window.TZOnboard
      ob.open({
        token: token,
        initial: p,
        onDone: function () {
          toast('已经更新')
          loadOnboarding(token)
          loadCocoon(token, true)
          if (pw && pw.PCProfile && pw.PCProfile.load) pw.PCProfile.load(true)
        }
      })
    })
  }

  function loadOnboarding(token) {
    var card = document.getElementById('onboardCard')
    if (!card) return
    fetch(API + '/api/profile/onboarding/get', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ token: token })
    }).then(function (r) { return r.json() }).then(function (d) {
      if (d && d.ok) renderOnboarding(d.profile || null, token)
      else card.style.display = 'none'
    }).catch(function () {
      card.style.display = 'none'
    })
  }

  function loadLocalOpinions() {
    try {
      var raw = JSON.parse(localStorage.getItem('tz_pc_op_history_v1') || '[]')
      return Array.isArray(raw) ? raw : []
    } catch (e) { return [] }
  }

  function loadLocalDietCount() {
    try {
      var raw = JSON.parse(localStorage.getItem('tz_pc_diet_v1') || '{}')
      return raw && typeof raw === 'object' ? Object.keys(raw).length : 0
    } catch (e) { return 0 }
  }

  function fmtOpDate(ts) {
    if (!ts) return ''
    try {
      var d = new Date(Number(ts))
      return (d.getMonth() + 1) + '月' + d.getDate() + '日'
    } catch (e) { return '' }
  }

  function closeParentDrawer() {
    var pw = parentWin()
    if (!pw) return false
    if (pw.PCMeDrawer && pw.PCMeDrawer.close) { pw.PCMeDrawer.close(); return true }
    if (pw.MMeDrawer && pw.MMeDrawer.close) { pw.MMeDrawer.close(); return true }
    return false
  }

  function renderOpinions() {
    var card = document.getElementById('opinionArchiveCard')
    if (!card) return
    var list = loadLocalOpinions()
    var homeHref = window.TZ_HOME || './'
    var html = '<div class="me-op-head"><div><div class="me-sec-title">已成形的观点</div>' +
      '<div class="me-sec-sub">只用你在对话里说过的话整理而成</div></div>' +
      '<span class="me-op-cnt">' + list.length + ' 篇</span></div>'
    if (!list.length) {
      html += '<div class="me-op-empty">还没有已成形的观点。回到书房和刘看山聊满两轮，就能自动收成一篇 400 字独立观点稿。</div>'
      card.innerHTML = html
      return
    }
    html += '<div class="me-op-list">'
    for (var i = 0; i < Math.min(4, list.length); i++) {
      var it = list[i] || {}
      var paras = Array.isArray(it.paras) ? it.paras : []
      var ex = paras.map(function (p) { return (p && p.text) || '' }).join(' ').trim()
      html += '<a class="me-op-item" href="' + esc(homeHref) + '">' +
        '<div class="me-op-meta"><span class="me-op-topic">' + esc(it.topic || '书房观点') + '</span>' +
        '<span>' + esc(fmtOpDate(it.updatedAt)) + '</span></div>' +
        '<div class="me-op-t">' + esc(it.title || '未命名观点') + '</div>' +
        (ex ? '<div class="me-op-ex">' + esc(ex) + '</div>' : '') +
        '</a>'
    }
    html += '</div>'
    card.innerHTML = html
    if (IS_DRAWER) {
      Array.prototype.forEach.call(card.querySelectorAll('.me-op-item'), function (a) {
        a.addEventListener('click', function (e) {
          if (closeParentDrawer()) e.preventDefault()
        })
      })
    }
  }

  function trajectoryHeader(sub) {
    return '<div class="me-traj-head"><div><div class="me-sec-title">最近思辨脉络</div>' +
      '<div class="me-sec-sub">' + esc(sub || '从近期对话、辩论与观点稿里梳理的线索') + '</div></div>' +
      '<button class="cocoon-refresh" id="trajRefresh" type="button">刷新</button></div>'
  }

  function trajectoryStatsLine(st) {
    if (!st) return ''
    var parts = []
    if (st.topics) parts.push(st.topics + ' 个议题')
    if (st.debates) parts.push(st.debates + ' 场双席辩论')
    if (st.opinions) parts.push(st.opinions + ' 篇成形观点')
    if (st.turns) parts.push(st.turns + ' 轮追问')
    return parts.join(' · ')
  }

  function bindTrajectoryEvents(card, token) {
    var btn = card.querySelector('#trajRefresh')
    if (btn) {
      btn.addEventListener('click', function () {
        loadTrajectory(token, true)
      })
    }
    Array.prototype.forEach.call(card.querySelectorAll('.me-traj-item[data-sid], .me-traj-item[data-debate]'), function (el) {
      el.addEventListener('click', function () {
        var pw = parentWin()
        var sid = el.getAttribute('data-sid') || ''
        var deb = el.getAttribute('data-debate') || ''
        if (pw) {
          closeParentDrawer()
          if (deb && pw.TZDebate && pw.TZDebate.start) {
            pw.TZDebate.start({ title: deb })
            return
          }
          if (sid && pw.TZChat && pw.TZChat.openSession) {
            pw.TZChat.openSession(sid)
            return
          }
        }
        var homeHref = window.TZ_HOME || './'
        if (deb) navTop(homeHref + '?hot_title=' + encodeURIComponent(deb))
        else navTop(homeHref)
      })
    })
  }

  function loadTrajectory(token, forceRefresh) {
    var card = document.getElementById('trajectoryCard')
    if (!card) return
    card.innerHTML = trajectoryHeader() + '<div class="me-traj-loading">正在梳理你最近的思考脉络…</div>'
    var ops = loadLocalOpinions().slice(0, 8).map(function (it) {
      return {
        topic: (it && it.topic) || '',
        title: (it && it.title) || '',
        updated_at: (it && it.updatedAt) || 0
      }
    })
    fetch(API + '/api/companion/trajectory', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        token: token,
        character: 'default',
        opinions: ops,
        refresh: !!forceRefresh
      })
    }).then(function (r) { return r.json() }).then(function (d) {
      if (!d || !d.ok) {
        card.innerHTML = trajectoryHeader() +
          '<div class="me-traj-empty">暂时没拉到思考脉络，稍后可点右上角刷新重试。</div>'
        bindTrajectoryEvents(card, token)
        return
      }
      if (!d.ready) {
        card.innerHTML = trajectoryHeader() +
          '<div class="me-traj-empty">聊完一场热榜或双席辩论后，这里会自动记下你最近常追问的张力与思考线索。</div>'
        bindTrajectoryEvents(card, token)
        return
      }
      var statText = trajectoryStatsLine(d.stats)
      var html = trajectoryHeader(statText || '近期对话、辩论与观点稿的阶段笔记')
      if (d.headline) {
        html += '<div class="me-traj-headline">' + esc(d.headline) + '</div>'
      }
      if (d.summary) {
        html += '<p class="me-traj-sum">' + esc(d.summary) + '</p>'
      }
      var tags = Array.isArray(d.focus_tags) ? d.focus_tags : []
      if (tags.length) {
        html += '<div class="me-traj-tags">'
        for (var i = 0; i < tags.length; i++) {
          html += '<span class="me-traj-tag">' + esc(tags[i]) + '</span>'
        }
        html += '</div>'
      }
      var tl = Array.isArray(d.timeline) ? d.timeline : []
      if (tl.length) {
        html += '<div class="me-traj-list">'
        for (var j = 0; j < tl.length; j++) {
          var row = tl[j] || {}
          var sid = String(row.session_id || '')
          var isDeb = row.kind === '辩论' || sid.indexOf('debate:') === 0
          var attr = isDeb
            ? ' data-debate="' + esc(row.title || '') + '" role="button" tabindex="0"'
            : (sid ? ' data-sid="' + esc(sid) + '" role="button" tabindex="0"' : '')
          var clickable = (isDeb || sid) ? ' is-link' : ''
          html += '<div class="me-traj-item' + clickable + '"' + attr + '>' +
            '<span class="me-traj-dot' + (isDeb ? ' is-debate' : '') + '" aria-hidden="true"></span>' +
            '<div class="me-traj-item-body">' +
              '<div class="me-traj-item-top">' +
                '<span class="me-traj-item-title">' + esc(row.title || '未命名议题') + '</span>' +
                '<span class="me-traj-item-meta">' + esc(row.kind || '对话') + (row.date ? ' · ' + esc(row.date) : '') + '</span>' +
              '</div>' +
              (row.question ? '<div class="me-traj-item-q">' + esc(row.question) + '</div>' : '') +
            '</div>' +
          '</div>'
        }
        html += '</div>'
      }
      if (d.open_question) {
        html += '<div class="me-traj-next"><span class="me-traj-next-k">留给下一次</span>' +
          '<span class="me-traj-next-v">' + esc(d.open_question) + '</span></div>'
      }
      card.innerHTML = html
      bindTrajectoryEvents(card, token)
    }).catch(function () {
      card.innerHTML = trajectoryHeader() +
        '<div class="me-traj-empty">网络不太稳定，稍后再点刷新试试。</div>'
      bindTrajectoryEvents(card, token)
    })
  }

  function renderLoggedIn(name, token) {
    var rawName = String(name || '').trim()
    var isGuest = !rawName || rawName.indexOf('guest_') === 0 || rawName === 'demo'
    var displayName = isGuest ? '观潮访客' : rawName
    var badgeText = isGuest ? '独立访客书房' : '观潮书房账号'
    var initial = displayName.slice(0, 1)
    var opinions = loadLocalOpinions()
    var dietCnt = loadLocalDietCount()
    if (IS_DRAWER) {
      bodyEl.innerHTML =
        '<section class="me-hero">' +
          '<div class="me-hero-top">' +
            '<div class="me-hero-id">' +
              '<div class="me-avatar">' + esc(initial) + '</div>' +
              '<div class="me-id-copy">' +
                '<div class="me-id-row"><span class="me-name">' + esc(displayName) + '</span><span class="me-badge">' + esc(badgeText) + '</span></div>' +
                '<div class="me-sub">五维信息视角 · 思辨脉络 · 信息食谱</div>' +
              '</div>' +
            '</div>' +
            '<button class="me-logout-btn" id="logoutBtn" type="button">退出</button>' +
          '</div>' +
          '<div class="me-hero-right">' +
            '<div class="me-stats">' +
              '<div class="me-stat"><b id="meStatOps">' + opinions.length + '</b><span>成形观点</span></div>' +
              '<div class="me-stat"><b id="meStatDiet">' + dietCnt + '</b><span>关注词条</span></div>' +
              '<div class="me-stat"><b id="meStatZhihu">—</b><span>知乎创作</span></div>' +
            '</div>' +
          '</div>' +
        '</section>' +
        '<div class="me-grid">' +
          '<div class="me-col">' +
            '<section class="cocoon-card" id="cocoonCard"></section>' +
            '<section class="me-card me-traj-card" id="trajectoryCard"></section>' +
            '<section class="onboard-card" id="onboardCard"></section>' +
            '<section class="me-card" id="opinionArchiveCard"></section>' +
            '<section class="zhihu-card" id="zhihuCard"></section>' +
            '<section class="zhihu-card" id="zhihuDataCard" style="display:none"></section>' +
          '</div>' +
        '</div>'
    } else {
      bodyEl.innerHTML =
        '<section class="me-hero">' +
          '<div class="me-hero-id">' +
            '<div class="me-avatar">' + esc(initial) + '</div>' +
            '<div class="me-id-copy">' +
              '<div class="me-id-row"><span class="me-name">' + esc(displayName) + '</span><span class="me-badge">' + esc(badgeText) + '</span></div>' +
              '<div class="me-sub">热点背后，各有来处 · 你的五维信息视角与近期思辨脉络</div>' +
            '</div>' +
          '</div>' +
          '<div class="me-hero-right">' +
            '<div class="me-stats">' +
              '<div class="me-stat"><b id="meStatOps">' + opinions.length + '</b><span>成形观点</span></div>' +
              '<div class="me-stat"><b id="meStatDiet">' + dietCnt + '</b><span>关注词条</span></div>' +
              '<div class="me-stat"><b id="meStatZhihu">—</b><span>知乎创作</span></div>' +
            '</div>' +
            '<button class="me-logout-btn" id="logoutBtn" type="button">退出登录</button>' +
          '</div>' +
        '</section>' +
        '<div class="me-grid">' +
          '<div class="me-col">' +
            '<section class="cocoon-card" id="cocoonCard"></section>' +
            '<section class="me-card" id="opinionArchiveCard"></section>' +
          '</div>' +
          '<div class="me-col">' +
            '<section class="me-card me-traj-card" id="trajectoryCard"></section>' +
            '<section class="onboard-card" id="onboardCard"></section>' +
            '<section class="zhihu-card" id="zhihuCard"></section>' +
            '<section class="zhihu-card" id="zhihuDataCard" style="display:none"></section>' +
          '</div>' +
        '</div>'
    }
    document.getElementById('logoutBtn').addEventListener('click', function () {
      localStorage.removeItem(LS_TOKEN); localStorage.removeItem(LS_USER)
      toast('已退出'); setTimeout(render, 400)
    })
    renderOpinions()
    loadTrajectory(token, false)
    loadOnboarding(token)
    loadCocoon(token)
    loadZhihu(token)
    loadZhihuSnapshot(token)
  }

  function renderLogin(mock) {
    var homeHref = window.TZ_HOME || './'
    bodyEl.innerHTML =
      '<div class="me-login-wrap"><div class="login-box">' +
      '<h1 class="login-box-title">进入你的观潮书房</h1>' +
      '<div class="tip">登录后，刘看山会记住你的信息食谱、五维信息画像与思考档案。</div>' +
      '<button class="zh-btn" id="zhBtn">使用知乎账号登录</button>' +
      (IS_DRAWER ? '' : '<a class="zh-btn ghost" href="' + esc(homeHref) + '" style="text-decoration:none;display:inline-flex;align-items:center;justify-content:center;">先回书房继续逛</a>') +
      (mock ? '<p class="zh-note">当前为演示联调模式：未配置赛事 App Key，将走 Mock 授权打通完整登录流程。</p>' : '') +
      '<p class="zh-note">登录即表示同意在本应用内读取你的知乎公开基础信息（昵称、头像）用于建立观潮账号。</p>' +
      '</div></div>'
    document.getElementById('zhBtn').addEventListener('click', function () {
      navTop(API + '/api/auth/zhihu/login')
    })
  }

  function render() {
    var t = getToken()
    if (!t) {
      fetch(API + '/api/auth/zhihu/status').then(function (r) { return r.json() })
        .then(function (d) { renderLogin(d && d.mock) })
        .catch(function () { renderLogin(true) })
      return
    }
    fetch(API + '/api/account/verify', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ token: t })
    }).then(function (r) { return r.json() }).then(function (d) {
      if (d && d.ok) renderLoggedIn(d.userId || getUser(), t)
      else { localStorage.removeItem(LS_TOKEN); renderLogin(true) }
    }).catch(function () { renderLoggedIn(getUser(), t) })
  }

  var cb = adoptCallback()
  if (cb && !cb.ok) toast('登录失败，请重试')
  render()
})()
