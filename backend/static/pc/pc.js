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

  function ensureLogin() {
    if (token()) return Promise.resolve(true)
    return fetch(API + '/api/account/login', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ nickname: 'demo', password: 'demo1234', client_id: 'pc-' + Date.now() })
    }).then(function (r) { return r.json() }).then(function (d) {
      if (d && d.ok && d.token) { localStorage.setItem(LS_TOKEN, d.token); return true }
      return false
    }).catch(function () { return false })
  }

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

  function loadHot(force) {
    if (!hotEl) return
    if (subEl) subEl.textContent = '正在取榜…'
    hotEl.innerHTML = '<div class="pc-skeleton">正在取热榜…</div>'
    fetch(API + '/api/hot?period=live&limit=12' + (force ? '&force=1' : ''), { cache: 'no-store' })
      .then(function (r) { return r.json() }).then(function (d) {
        var items = (d && d.items) || []
        var ov = (d && d.overview) || {}
        if (subEl) subEl.textContent = '更新于 ' + (d && d.fetched_at ? d.fetched_at : '刚刚') + (ov.text ? ' · ' + shortText(ov.text, 34) : '')
        hotEl.innerHTML = ''
        if (countEl) countEl.textContent = items.length ? items.length + ' 条' : ''
        if (!items.length) { hotEl.innerHTML = '<div class="pc-skeleton">暂时没取到热榜</div>'; return }
        var current = currentTitle()
        items.slice(0, 12).forEach(function (it, index) {
          var b = document.createElement('button')
          b.type = 'button'; b.className = 'pc-hot-item'; b.title = it.title || ''
          if (current && it.title === current) b.classList.add('is-current')
          var rank = Number(it.rank || index + 1)
          b.innerHTML =
            '<span class="r ' + (rank <= 3 ? 'top' : '') + '">' +
              (rank < 10 ? '0' + rank : String(rank)) +
            '</span>' +
            '<span class="main">' +
              '<span class="ttl">' + esc(it.title || '') + '</span>' +
              (it.summary ? '<span class="sum">' + esc(it.summary) + '</span>' : '') +
              '<span class="meta">' +
                (it.heat_text ? '<span class="heat">' + esc(it.heat_text) + '</span>' : '') +
                '<em>点开让看山陪你聊</em>' +
              '</span>' +
            '</span>' +
            '<span class="a">›</span>'
          b.addEventListener('click', function () { location.href = hotUrl(it) })
          hotEl.appendChild(b)
        })
      }).catch(function () {
        if (subEl) subEl.textContent = '网络未通'
        if (hotEl) hotEl.innerHTML = '<div class="pc-skeleton">热榜暂时不可用</div>'
      })
  }

  if (periodEl) {
    periodEl.addEventListener('click', function (e) {
      var b = e.target && e.target.closest ? e.target.closest('button') : null
      if (!b || !b.getAttribute('data-period')) return
      var next = b.getAttribute('data-period')
      if (!PERIODS[next] || next === period) return
      period = next
      loadHot()
    })
  }

  if (refreshEl) {
    refreshEl.addEventListener('click', function () { loadHot(true) })
  }

  // 窄屏从顶栏打开画像抽屉；桌面右栏常驻
  function railStage() { return document.getElementById('pcProfile') }
  function railMaskEl() { return document.getElementById('pcRailMask') }
  window.PCRail = {
    open: function () {
      try { if (window.TZStoryReader && window.TZStoryReader.close) window.TZStoryReader.close() } catch (e) {}
      try { if (window.TZHotScroll && window.TZHotScroll.close) window.TZHotScroll.close(true) } catch (e) {}
      var r = document.getElementById('pcRail'); if (r) { r.classList.add('profile-open'); r.classList.remove('open') }
      var p = railStage()
      if (p) { p.style.transition = ''; p.style.transform = ''; p.style.opacity = '' }
      document.body.classList.add('pc-rail-open')
      try { if (window.PCProfile && window.PCProfile.load) window.PCProfile.load(true) } catch (e) {}
    },
    close: function () {
      var r = document.getElementById('pcRail'); if (r) { r.classList.remove('profile-open'); r.classList.remove('open') }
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

  // 供右栏画像脚本复用登录态
  window.PCEnsureLogin = ensureLogin
  loadHot()
})()
