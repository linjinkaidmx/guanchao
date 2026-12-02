/* 电脑端外壳：左栏热榜 + 中间对话 + 右栏我的信息面 */
(function () {
  'use strict'
  var API = window.TZ_BASE || ''
  var LS_TOKEN = 'zhiyi_account_token'
  var hotEl = document.getElementById('pcHot')
  var periodEl = document.getElementById('pcHotPeriod')
  var titleEl = document.getElementById('pcHotTitle')
  var subEl = document.getElementById('pcHotSub')
  var countEl = document.getElementById('pcHotCount')
  var refreshEl = document.getElementById('pcHotRefresh')
  var PERIODS = {
    live: { label: '实时热榜', sub: '此刻正在涨，点一条进对话' },
    today: { label: '今日热榜', sub: '今天被讨论最多，点一条进对话' },
    week: { label: '本周热榜', sub: '这一周还在被讨论，点一条进对话' }
  }
  var period = 'live'
  try {
    var p0 = new URLSearchParams(location.search).get('period') || ''
    if (PERIODS[p0]) period = p0
  } catch (e) {}

  function token() { try { return localStorage.getItem(LS_TOKEN) || '' } catch (e) { return '' } }
  var _loginPromise = null

  function ensureLogin() {
    if (token()) return Promise.resolve(true)
    if (_loginPromise) return _loginPromise
    var cid = 'pc-' + Date.now()
    _loginPromise = fetch(API + '/api/account/guest', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ client_id: cid })
    }).then(function (r) { return r.json() }).then(function (d) {
      if (d && d.ok && d.token) {
        try { localStorage.setItem(LS_TOKEN, d.token) } catch (e) {}
        return true
      }
      return fetch(API + '/api/account/login', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ nickname: 'demo', password: 'demo1234', client_id: cid })
      }).then(function (r2) { return r2.json() }).then(function (d2) {
        if (d2 && d2.ok && d2.token) {
          try { localStorage.setItem(LS_TOKEN, d2.token) } catch (e) {}
          return true
        }
        return false
      })
    }).catch(function () { return false }).then(function (ok) {
      _loginPromise = null
      return ok
    })
    return _loginPromise
  }
  window.PCEnsureLogin = ensureLogin

  function esc(s) {
    var d = document.createElement('div'); d.textContent = s == null ? '' : String(s); return d.innerHTML
  }

  function currentTitle() {
    try { return decodeURIComponent(new URLSearchParams(location.search).get('hot_title') || '') } catch (e) { return '' }
  }

  function hotUrl(item) {
    var q = new URLSearchParams()
    q.set('hot', '1'); q.set('hot_title', item.title || '')
    q.set('hot_url', item.url || ''); q.set('period', period)
    q.set('rank', String(item.rank || 0)); q.set('fresh', '1'); q.set('auto', '1')
    return (window.TZ_HOME || './') + '?' + q.toString()
  }

  function markPeriod() {
    if (!periodEl) return
    Array.prototype.forEach.call(periodEl.querySelectorAll('button'), function (b) {
      b.classList.toggle('on', b.getAttribute('data-period') === period)
    })
    var meta = PERIODS[period] || PERIODS.live
    if (titleEl) titleEl.textContent = meta.label
    if (subEl) subEl.textContent = meta.sub
  }

  function shortText(value, limit) {
    var s = String(value || '').replace(/\s+/g, ' ').trim()
    return s.length > limit ? s.slice(0, limit) + '…' : s
  }

  var hotPool = []
  var hotMeta = { stale: false, fetched_at: '', firstTitle: '' }
  var hotBatch = 0
  var HOT_PAGE_SIZE = 10

  function renderHotBatch() {
    if (!hotEl) return
    var total = hotPool.length
    if (!total) {
      hotEl.innerHTML = '<div class="pc-skeleton">今天还没筛出有思辨性质的题</div>'
      if (countEl) countEl.textContent = ''
      return
    }
    var pages = Math.max(1, Math.ceil(total / HOT_PAGE_SIZE))
    hotBatch = ((hotBatch % pages) + pages) % pages
    var start = hotBatch * HOT_PAGE_SIZE
    var slice = hotPool.slice(start, start + HOT_PAGE_SIZE)
    if (subEl) {
      var batchTag = pages > 1 ? ' · 第 ' + (hotBatch + 1) + '/' + pages + ' 批' : ''
      subEl.textContent = (hotMeta.stale ? '上次整理 ' : '整理于 ') +
        (hotMeta.fetched_at || '刚刚') + batchTag +
        (hotMeta.firstTitle ? ' · 今日焦点「' + shortText(hotMeta.firstTitle, 18) + '」' : '')
    }
    if (countEl) countEl.textContent = total + ' 条'
    hotEl.innerHTML = ''
    var current = currentTitle()
    slice.forEach(function (it, index) {
      var b = document.createElement('button')
      b.type = 'button'; b.className = 'pc-hot-item pc-hot-thought'; b.title = it.title || ''
      if (current && it.title === current) b.classList.add('is-current')
      var rank = Number(it.rank || (start + index + 1))
      var isCur = !!(current && it.title === current)
      var tagText = isCur ? '正在聊' : (it.thought ? '思辨热议' : '知乎热榜')
      b.innerHTML =
        '<span class="r">' +
          (rank < 10 ? '0' + rank : String(rank)) +
        '</span>' +
        '<span class="main">' +
          '<span class="ttl">' + esc(it.title || '') + '</span>' +
          (it.summary ? '<span class="sum">' + esc(it.summary) + '</span>' : '') +
          '<span class="meta">' +
            (it.heat_text ? '<span class="heat">' + esc(it.heat_text) + '</span>' : '') +
            '<span class="hot-tag">' + esc(tagText) + '</span>' +
          '</span>' +
        '</span>' +
        '<span class="a">›</span>'
      b.addEventListener('click', function () { location.href = hotUrl(it) })
      hotEl.appendChild(b)
    })
    hotEl.scrollTop = 0
  }

  function loadHot(force) {
    if (!hotEl) return
    if (subEl) subEl.textContent = '正在取榜…'
    hotEl.innerHTML = '<div class="pc-skeleton">正在取热榜…</div>'
    fetch(API + '/api/hot?period=live&limit=30' + (force ? '&force=1' : ''), { cache: 'no-store' })
      .then(function (r) { return r.json() }).then(function (d) {
        var thought = (d && d.thought) || []
        thought = thought.slice().sort(function (a, b) {
          return Number(b.score || 0) - Number(a.score || 0)
        })
        var all = (d && d.board && d.board.length) ? d.board : thought
        hotPool = all.slice()
        hotBatch = 0
        var first = thought[0] || hotPool[0]
        hotMeta = {
          stale: !!(d && d.stale),
          fetched_at: (d && d.fetched_at) ? d.fetched_at : '刚刚',
          firstTitle: first ? (first.title || '') : ''
        }
        renderHotBatch()
      }).catch(function () {
        if (subEl) subEl.textContent = '网络未通'
        if (hotEl) hotEl.innerHTML = '<div class="pc-skeleton">热榜暂时不可用</div>'
      })
  }

  function nextHotBatch() {
    var pages = Math.ceil(hotPool.length / HOT_PAGE_SIZE)
    if (pages > 1 && hotBatch + 1 < pages) {
      hotBatch += 1
      renderHotBatch()
      return
    }
    loadHot(true)
  }

  if (periodEl) {
    periodEl.addEventListener('click', function (e) {
      var b = e.target && e.target.closest ? e.target.closest('button') : null
      if (!b || !b.getAttribute('data-period')) return
      var next = b.getAttribute('data-period')
      if (!PERIODS[next] || next === period) return
      period = next
      loadHot(true)
    })
  }

  if (refreshEl) {
    refreshEl.addEventListener('click', function () { nextHotBatch() })
  }

  // 窄屏从顶栏打开画像抽屉；桌面右栏常驻
  function railStage() { return document.getElementById('pcProfile') }
  function railMaskEl() { return document.getElementById('pcRailMask') }
  window.PCRail = {
    open: function () {
      try { if (window.TZStoryReader && window.TZStoryReader.close) window.TZStoryReader.close() } catch (e) {}
      try { if (window.TZHotScroll && window.TZHotScroll.close) window.TZHotScroll.close(true) } catch (e) {}
      try { if (window.TZChat && window.TZChat.closeSoul) window.TZChat.closeSoul() } catch (e) {}
      try { if (window.PCMeDrawer && window.PCMeDrawer.close) window.PCMeDrawer.close() } catch (e) {}
      var r = document.getElementById('pcRail'); if (r) { r.classList.add('profile-open'); r.classList.remove('open') }
      var panel = document.getElementById('pcRailPanel'); if (panel) panel.setAttribute('aria-hidden', 'false')
      var p = railStage()
      if (p) { p.style.transition = ''; p.style.transform = ''; p.style.opacity = '' }
      document.body.classList.add('pc-rail-open')
      try { if (window.PCProfile && window.PCProfile.load) window.PCProfile.load(true) } catch (e) {}
    },
    close: function () {
      var r = document.getElementById('pcRail'); if (r) { r.classList.remove('profile-open'); r.classList.remove('open') }
      var panel = document.getElementById('pcRailPanel'); if (panel) panel.setAttribute('aria-hidden', 'true')
      var p = railStage()
      if (p) { p.style.transition = ''; p.style.transform = ''; p.style.opacity = '' }
      var m = railMaskEl()
      if (m) { m.style.transition = ''; m.style.opacity = '' }
      document.body.classList.remove('pc-rail-open')
    },
    toggle: function () {
      var r = document.getElementById('pcRail')
      if (!r) return
      if (r.classList.contains('profile-open')) window.PCRail.close(); else window.PCRail.open()
    }
  }
  window.addEventListener('resize', function () {
    try { if (window.innerWidth > 900) window.PCRail.close() } catch (e) {}
  })
  var railMask = railMaskEl()
  if (railMask) railMask.addEventListener('click', function () { window.PCRail.close() })
  document.addEventListener('keydown', function (e) {
    if (e.key !== 'Escape') return
    try { if (document.getElementById('pcRail').classList.contains('profile-open')) window.PCRail.close() } catch (err) {}
    try { if (window.PCMeDrawer && window.PCMeDrawer.close) window.PCMeDrawer.close() } catch (err) {}
  })

  // 桌面端右栏个人主页抽屉（不占满全屏）
  var meDrawer = document.getElementById('pcMeDrawer')
  var meMask = document.getElementById('pcMeMask')
  var meFrame = document.getElementById('pcMeFrame')
  var meBack = document.getElementById('pcMeBack')
  var meClose = document.getElementById('pcMeClose')
  window.PCMeDrawer = {
    open: function () {
      if (!meDrawer || !meFrame) return
      try { if (window.PCRail && window.PCRail.close) window.PCRail.close() } catch (e) {}
      try { if (window.TZChat && window.TZChat.closeSoul) window.TZChat.closeSoul() } catch (e) {}
      var url = (window.TZ_BASE || '') + '/view/me?drawer=1&t=' + Date.now()
      meFrame.src = url
      meDrawer.classList.add('open')
      meDrawer.setAttribute('aria-hidden', 'false')
      if (meMask) meMask.classList.add('open')
    },
    close: function () {
      if (meDrawer) {
        meDrawer.classList.remove('open')
        meDrawer.setAttribute('aria-hidden', 'true')
      }
      if (meMask) meMask.classList.remove('open')
    },
    backToProfile: function () {
      window.PCMeDrawer.close()
      if (window.PCRail && window.PCRail.open) window.PCRail.open()
    }
  }
  if (meMask) meMask.addEventListener('click', function () { window.PCMeDrawer.close() })
  if (meClose) meClose.addEventListener('click', function () { window.PCMeDrawer.close() })
  if (meBack) meBack.addEventListener('click', function () { window.PCMeDrawer.backToProfile() })
  document.addEventListener('click', function (e) {
    var link = e.target && e.target.closest ? e.target.closest('.pc-profile-home') : null
    if (!link || !document.body.classList.contains('pc-mode')) return
    if (window.PCMeDrawer && meDrawer) {
      e.preventDefault()
      window.PCMeDrawer.open()
    }
  })

  // 画像同阅读器/热榜：按住向右拖会跟手，松手超过 110px 用 .24s 滑出
  var railDrag = null
  var railSuppressClick = false
  document.addEventListener('pointerdown', function (e) {
    try {
      var rail = document.getElementById('pcRail')
      if (!rail || !rail.classList.contains('open')) return
      if (e.button != null && e.button !== 0) return
      if (e.target.closest('button,a,input,textarea,select')) return
      if (!e.target.closest('.pc-portrait-scene')) return
      railDrag = { id: e.pointerId, startX: e.clientX, startY: e.clientY, dx: 0, active: false }
    } catch (err) {}
  })
  document.addEventListener('pointermove', function (e) {
    if (!railDrag || e.pointerId !== railDrag.id) return
    var dx = e.clientX - railDrag.startX
    var dy = e.clientY - railDrag.startY
    if (!railDrag.active) {
      if (dx > 13 && dx > Math.abs(dy) * 1.25) {
        railDrag.active = true
        railSuppressClick = true
        var p = railStage(), m = railMaskEl()
        if (p) { p.style.transition = 'none'; p.style.opacity = '1' }
        if (m) { m.style.transition = 'none' }
        try { e.target.setPointerCapture(e.pointerId) } catch (err) {}
      } else {
        return
      }
    }
    railDrag.dx = Math.max(0, dx)
    var st = railStage(), mk = railMaskEl()
    if (st) st.style.transform = 'translateX(' + Math.round(railDrag.dx) + 'px)'
    if (mk) mk.style.opacity = String(Math.max(0.05, 1 - railDrag.dx / 420))
    if (e.cancelable) e.preventDefault()
  })
  document.addEventListener('pointerup', function (e) {
    if (!railDrag || e.pointerId !== railDrag.id) return
    var dx = railDrag.dx
    var active = railDrag.active
    var pid = railDrag.id
    railDrag = null
    try { if (e.target.releasePointerCapture) e.target.releasePointerCapture(pid) } catch (err) {}
    if (!active) return
    setTimeout(function () { railSuppressClick = false }, 380)
    var st = railStage(), mk = railMaskEl()
    if (dx > 110) {
      if (st) {
        st.style.transition = 'transform .24s cubic-bezier(.2,.8,.3,1)'
        st.style.transform = 'translateX(112%)'
        st.style.opacity = '0'
      }
      if (mk) mk.style.opacity = '0'
      setTimeout(function () { window.PCRail.close() }, 230)
    } else {
      if (st) {
        st.style.transition = 'transform .28s cubic-bezier(.2,.8,.3,1)'
        st.style.transform = 'translateX(0)'
        st.style.opacity = '1'
      }
      if (mk) mk.style.opacity = '1'
      setTimeout(function () {
        if (st) { st.style.transition = ''; st.style.transform = '' }
        if (mk) { mk.style.transition = ''; mk.style.opacity = '' }
      }, 300)
    }
  })
  document.addEventListener('pointercancel', function () {
    if (!railDrag) return
    railDrag = null
    var st = railStage(), mk = railMaskEl()
    if (st) { st.style.transition = 'transform .28s ease'; st.style.transform = 'translateX(0)'; st.style.opacity = '1' }
    if (mk) mk.style.opacity = '1'
  })

  // 左书页 · 思考档案：和刘看山读过的争论，按问题域结目录
  var thoughtListEl = document.getElementById('pcThoughtList')
  var thoughtCountEl = document.getElementById('pcThoughtCount')
  var thoughtStatusEl = document.getElementById('pcThoughtStatus')
  var thoughtPollTimer = null
  var thoughtPollCount = 0

  function thoughtSid() {
    try { return localStorage.getItem('zhiyi_m_chat_sid') || '' } catch (e) { return '' }
  }

  function pad2(n) { return n < 10 ? '0' + n : String(n) }

  function thoughtDayLabel(ts) {
    var d = new Date(Number(ts) || 0)
    var now = new Date()
    var a = new Date(d.getFullYear(), d.getMonth(), d.getDate())
    var b = new Date(now.getFullYear(), now.getMonth(), now.getDate())
    var days = Math.round((b - a) / 86400000)
    if (days === 0) return '今天'
    if (days === 1) return '昨天'
    if (d.getFullYear() === now.getFullYear()) return (d.getMonth() + 1) + '月' + d.getDate() + '日'
    return d.getFullYear() + '年' + (d.getMonth() + 1) + '月' + d.getDate() + '日'
  }

  function thoughtTime(ts) {
    var d = new Date(Number(ts) || 0)
    return pad2(d.getHours()) + ':' + pad2(d.getMinutes())
  }

  function thoughtDateKey(ts) {
    var d = new Date(Number(ts) || 0)
    return String(d.getFullYear()) + '-' + String(d.getMonth() + 1) + '-' + String(d.getDate())
  }

  function renderThoughts(items) {
    if (!thoughtListEl) return
    items = items || []
    var sid = thoughtSid()
    if (thoughtCountEl) thoughtCountEl.textContent = items.length ? '· ' + items.length + ' 个问题' : ''
    if (!items.length) {
      thoughtListEl.innerHTML = '<div class="pc-thought-empty">还没有读完的争论。<br>点左边热榜，和看山聊一场，这里会留下题目。</div>'
      if (thoughtStatusEl) thoughtStatusEl.textContent = '等第一场对话'
      return
    }
    var html = ''
    var lastDay = ''
    items.forEach(function (it) {
      var day = thoughtDayLabel(it.updated_at)
      if (day !== lastDay) {
        html += '<div class="pc-thought-day">' + esc(day) + '</div>'
        lastDay = day
      }
      var live = String(it.session_id || '') === sid
      var isDebate = String(it.source_label || '') === '辩论' || String(it.session_id || '').indexOf('debate:') === 0
      var repeat = Number(it.repeat_count || 1)
      var meta = []
      if (it.pending) meta.push('<span class="pc-thought-live">正在整理</span>')
      else meta.push('<span>' + Math.max(1, Number(it.turn_count || 1)) + ' 轮</span>')
      if (Number(it.material_count || 0) > 0) meta.push('<span>' + Number(it.material_count) + ' 篇材料</span>')
      if (it.source_label && it.source_label !== '对话') meta.push('<span class="pc-thought-source">' + esc(it.source_label) + '</span>')
      if (live) meta.push('<span class="pc-thought-live">正在聊</span>')
      html +=
        '<button type="button" class="pc-thought-item' + (live ? ' is-active' : '') + (isDebate ? ' is-debate' : '') + '"' +
          ' data-sid="' + (isDebate ? '' : esc(it.session_id || '')) + '"' +
          (isDebate ? ' data-debate="1"' : '') + ' role="listitem">' +
          '<span class="pc-thought-title">' + esc(it.title || '待整理') +
            (repeat > 1 ? '<span class="pc-thought-repeat">第 ' + repeat + ' 次</span>' : '') +
          '</span>' +
          '<span class="pc-thought-q">' + esc(it.question || '这场讨论真正争的是什么？') + '</span>' +
          '<span class="pc-thought-meta">' + meta.join('') +
            '<time>' + thoughtTime(it.updated_at) + '</time>' +
          '</span>' +
        '</button>'
    })
    thoughtListEl.innerHTML = html
    var pending = items.filter(function (x) { return x.pending }).length
    if (thoughtStatusEl) thoughtStatusEl.textContent = pending ? '还有 ' + pending + ' 条在整理' : '按最近整理排序'
    Array.prototype.forEach.call(thoughtListEl.querySelectorAll('.pc-thought-item'), function (b) {
      b.addEventListener('click', function () {
        if (b.getAttribute('data-debate')) return
        var target = b.getAttribute('data-sid') || ''
        if (!target) return
        if (window.TZChat && window.TZChat.openSession) {
          Promise.resolve(window.TZChat.openSession(target)).then(function () {
            setNarrowPane('chat')
            loadThoughts()
          })
        } else {
          try { localStorage.setItem('zhiyi_m_chat_sid', target) } catch (e) {}
          location.reload()
        }
      })
    })
    if (pending && thoughtPollCount < 4) {
      thoughtPollCount++
      clearTimeout(thoughtPollTimer)
      thoughtPollTimer = setTimeout(loadThoughts, 2200)
    }
  }

  function loadThoughts() {
    if (!thoughtListEl) return
    if (thoughtStatusEl && !thoughtPollCount) thoughtStatusEl.textContent = '正在整理…'
    ensureLogin().then(function (ok) {
      if (!ok) throw new Error('login')
      return fetch(API + '/api/companion/thoughts', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ token: token(), character: 'default', limit: 9 })
      })
    }).then(function (r) { return r.json() }).then(function (d) {
      if (!d || !d.ok) throw new Error((d && d.error) || 'failed')
      renderThoughts(d.items || [])
    }).catch(function () {
      if (thoughtStatusEl) thoughtStatusEl.textContent = '档案暂时没打开'
      if (thoughtListEl && !thoughtListEl.querySelector('.pc-thought-item')) {
        thoughtListEl.innerHTML = '<div class="pc-thought-empty">读书档案暂时没打开，稍后会自动再试。</div>'
      }
    })
  }

  window.ThoughtArchive = { load: loadThoughts, refresh: loadThoughts }
  document.addEventListener('tz:thought-refresh', function () {
    clearTimeout(thoughtPollTimer)
    thoughtPollCount = 0
    setTimeout(loadThoughts, 350)
  })
  loadThoughts()
  setTimeout(function () { if (!thoughtPollCount) loadThoughts() }, 1200)

  // 窄屏视图切换（<= 1120px 保对话宽，<= 960px 单栏切换热榜/档案/对话/观点）
  var narrowNavEl = document.getElementById('pcNarrowNav')
  function setNarrowPane(pane) {
    var allowed = { hot: 1, archive: 1, chat: 1, opinion: 1 }
    var target = allowed[pane] ? pane : 'chat'
    document.body.classList.remove('pc-pane-hot', 'pc-pane-archive', 'pc-pane-opinion')
    if (target === 'hot') document.body.classList.add('pc-pane-hot')
    else if (target === 'archive') document.body.classList.add('pc-pane-archive')
    else if (target === 'opinion') document.body.classList.add('pc-pane-opinion')
    if (narrowNavEl) {
      Array.prototype.forEach.call(narrowNavEl.querySelectorAll('button[data-pane]'), function (btn) {
        btn.classList.toggle('on', btn.getAttribute('data-pane') === target)
      })
    }
  }
  if (narrowNavEl) {
    narrowNavEl.addEventListener('click', function (e) {
      var btn = e.target && e.target.closest ? e.target.closest('button[data-pane]') : null
      if (!btn) return
      setNarrowPane(btn.getAttribute('data-pane'))
    })
  }
  window.addEventListener('resize', function () {
    if (window.innerWidth > 1120) setNarrowPane('chat')
    else if (window.innerWidth > 960 && (document.body.classList.contains('pc-pane-hot') || document.body.classList.contains('pc-pane-opinion'))) {
      setNarrowPane('chat')
    }
  })

  // 桌面顶栏快捷工具 + 思考档案折叠 + 快捷双席辩论
  var topSearchBtn = document.getElementById('pcTopSearch')
  var topProfileBtn = document.getElementById('pcTopProfile')
  var topSoulBtn = document.getElementById('pcTopSoul')
  var foldBtn = document.getElementById('pcArchiveFold')
  var unfoldBtn = document.getElementById('pcArchiveUnfold')
  var quickDebateBtn = document.getElementById('pcQuickDebate')
  var FOLD_KEY = 'tz_pc_archive_folded'

  function applyArchiveFold(folded) {
    document.body.classList.toggle('pc-archive-folded', !!folded)
    try { localStorage.setItem(FOLD_KEY, folded ? '1' : '0') } catch (e) {}
  }
  try {
    if (localStorage.getItem(FOLD_KEY) === '1' && window.innerWidth > 1120) {
      document.body.classList.add('pc-archive-folded')
    }
  } catch (e) {}
  if (foldBtn) foldBtn.addEventListener('click', function () { applyArchiveFold(true) })
  if (unfoldBtn) unfoldBtn.addEventListener('click', function () { applyArchiveFold(false) })

  if (topSearchBtn) {
    topSearchBtn.addEventListener('click', function () {
      if (window.TZChat && window.TZChat.openSearch) window.TZChat.openSearch()
    })
  }
  var railCloseBtn = document.getElementById('pcRailClose')
  if (railCloseBtn) {
    railCloseBtn.addEventListener('click', function () {
      if (window.PCRail && window.PCRail.close) window.PCRail.close()
    })
  }
  if (topProfileBtn) {
    topProfileBtn.addEventListener('click', function () {
      if (window.PCRail && window.PCRail.toggle) window.PCRail.toggle()
    })
  }
  if (topSoulBtn) {
    topSoulBtn.addEventListener('click', function () {
      if (window.TZChat && window.TZChat.toggleSoul) window.TZChat.toggleSoul()
      else if (window.TZChat && window.TZChat.openSoul) window.TZChat.openSoul()
    })
  }
  document.addEventListener('keydown', function (e) {
    if ((e.ctrlKey || e.metaKey) && String(e.key || '').toLowerCase() === 'k') {
      e.preventDefault()
      if (window.TZChat && window.TZChat.openSearch) window.TZChat.openSearch()
    }
  })

  if (quickDebateBtn) {
    quickDebateBtn.addEventListener('click', function () {
      if (!window.TZDebate || !window.TZDebate.start) return
      var activeHot = hotPool.find(function (x) { return x && x.title === currentTitle() }) || hotPool[0] || null
      var activeThought = thoughtListEl ? thoughtListEl.querySelector('.pc-thought-item.is-active') : null
      var tTitle = ''
      var tSum = ''
      if (currentTitle()) {
        tTitle = currentTitle()
        tSum = activeHot ? (activeHot.summary || '') : ''
      } else if (activeThought) {
        var qEl = activeThought.querySelector('.pc-thought-q')
        var ttlEl = activeThought.querySelector('.pc-thought-title')
        tTitle = (qEl && qEl.textContent.trim()) || (ttlEl && ttlEl.textContent.trim()) || ''
      }
      if (!tTitle && activeHot) {
        tTitle = activeHot.title || ''
        tSum = activeHot.summary || ''
      }
      if (!tTitle) tTitle = '热点争议背后，个人代价与长期规则该如何权衡'
      window.TZDebate.start({
        title: tTitle.replace(/…+$/, '').trim(),
        summary: tSum,
        url: activeHot ? (activeHot.url || '') : ''
      })
    })
  }

  // 供右栏画像脚本复用登录态
  window.PCEnsureLogin = ensureLogin
  loadHot(false)
})()
