/* 刘看山 · AR 热榜卷轴（手机端）
 * 右侧捧卷轴刘看山是唯一入口；点开后展开全屏卷轴；数据来自 /api/hot。
 */
(function () {
  'use strict'

  var API = window.TZ_BASE || ''
  var root = document.getElementById('hotScroll')
  if (!root) return
  document.body.classList.add('hot-scroll-ready')

  var rig = document.getElementById('hotRig')
  var stage = root.querySelector('.hot-stage')
  var paper = document.getElementById('hotPaper')
  var head = document.getElementById('hotHead')
  var listEl = document.getElementById('hotList')
  var metaEl = document.getElementById('hotMeta')
  var refreshBtn = document.getElementById('hotRefresh')
  var closeBtn = document.getElementById('hotClose')
  var veil = root.querySelector('.hot-veil')

  var state = {
    pool: [],
    batch: 0,
    pageSize: 10,
    loaded: false,
    loading: false,
    open: false,
    fetchedAt: '',
    stale: false
  }

  function esc(value) {
    var d = document.createElement('div')
    d.textContent = value == null ? '' : String(value)
    return d.innerHTML
  }

  function shortText(value, limit) {
    var s = String(value || '').replace(/\s+/g, ' ').trim()
    return s.length > limit ? s.slice(0, limit) + '…' : s
  }

  function skeleton() {
    listEl.innerHTML =
      '<div class="hot-skeleton">' +
        '<div class="hot-sk"></div><div class="hot-sk"></div><div class="hot-sk"></div>' +
      '</div>'
    metaEl.textContent = '正在取今天的实时热榜…'
  }

  function renderBatch() {
    var total = state.pool.length
    listEl.innerHTML = ''
    if (!total) {
      listEl.innerHTML = '<div class="hot-empty">榜单暂时没取到。<br>点右下角“换一批”再试试。</div>'
      return
    }
    var pages = Math.max(1, Math.ceil(total / state.pageSize))
    state.batch = ((state.batch % pages) + pages) % pages
    var start = state.batch * state.pageSize
    var slice = state.pool.slice(start, start + state.pageSize)
    var batchTag = pages > 1 ? ' · 第 ' + (state.batch + 1) + '/' + pages + ' 批（共 ' + total + ' 条）' : ''
    metaEl.textContent = (state.stale ? '上次整理 ' : '整理于 ') + (state.fetchedAt || '刚刚') + batchTag

    var current = ''
    try { current = decodeURIComponent(new URLSearchParams(location.search).get('hot_title') || '') } catch (e) {}

    slice.forEach(function (item, index) {
      var row = document.createElement('button')
      row.type = 'button'
      var isCur = !!(current && item.title === current)
      row.className = 'hot-row' + (isCur ? ' is-current' : '')
      var rank = Number(item.rank || (start + index + 1))
      var tagText = isCur ? '正在聊' : (item.thought ? '思辨热议' : '知乎热榜')
      row.innerHTML =
        '<span class="hot-rank ' + (rank <= 3 ? 'top' : '') + '">' +
          (rank < 10 ? '0' + rank : String(rank)) +
        '</span>' +
        '<span class="hot-main">' +
          '<span class="hot-row-title">' + esc(item.title || '') + '</span>' +
          (item.summary ? '<span class="hot-row-sum">' + esc(item.summary) + '</span>' : '') +
          '<span class="hot-row-meta">' +
            (item.heat_text ? '<span class="hot-heat">' + esc(item.heat_text) + '</span>' : '') +
            '<span class="hot-tag">' + esc(tagText) + '</span>' +
          '</span>' +
        '</span>' +
        '<span class="hot-arrow">›</span>'
      row.addEventListener('click', function () { openItem(item) })
      listEl.appendChild(row)
    })
    listEl.scrollTop = 0
  }

  function render(data) {
    var board = (data && data.board && data.board.length) ? data.board : ((data && data.thought) || (data && data.items) || [])
    state.pool = board.slice()
    state.batch = 0
    state.fetchedAt = (data && data.fetched_at) || ''
    state.stale = !!(data && data.stale)
    state.loaded = true
    renderBatch()
  }

  function fetchHot(force) {
    if (state.loading) return Promise.resolve()
    state.loading = true
    if (!state.loaded) skeleton()
    return fetch(API + '/api/hot?period=live&limit=30' + (force ? '&force=1' : ''))
      .then(function (r) { return r.json() })
      .then(function (data) {
        if (!data || !data.ok) throw new Error('bad hot data')
        render(data)
      })
      .catch(function () {
        state.loading = false
        if (!state.loaded) {
          listEl.innerHTML = '<div class="hot-empty">热榜暂时没取到。<br>稍后点“换一批”再试试。</div>'
          metaEl.textContent = '网络未通'
        }
      })
      .then(function () { state.loading = false })
  }

  function nextBatch() {
    var pages = Math.ceil(state.pool.length / state.pageSize)
    if (pages > 1 && state.batch + 1 < pages) {
      state.batch += 1
      renderBatch()
      return
    }
    fetchHot(true)
  }

  function openItem(item) {
    if (!item || !item.title) return
    var q = new URLSearchParams()
    q.set('hot', '1')
    q.set('hot_title', item.title)
    q.set('hot_url', item.url || '')
    q.set('period', 'live')
    q.set('rank', String(item.rank || 0))
    q.set('fresh', '1')
    q.set('auto', '1')
    close(true)
    location.href = './?' + q.toString()
  }

  function setPetOrigin() {
    var pet = document.getElementById('tk-kanshan-pet')
    if (!pet) return
    var r = pet.getBoundingClientRect()
    var ox = Math.max(18, Math.min(window.innerWidth - 18, r.left + r.width * .5))
    var oy = Math.max(24, Math.min(window.innerHeight - 24, r.top + r.height * .48))
    root.style.setProperty('--ox', Math.round(ox) + 'px')
    root.style.setProperty('--oy', Math.round(oy) + 'px')
  }

  function open() {
    if (state.open) return
    state.open = true
    setPetOrigin()
    if (window.TZKanshanPet) window.TZKanshanPet.close()
    root.classList.add('open')
    root.setAttribute('aria-hidden', 'false')
    document.body.classList.add('hot-scroll-open')
    if (!state.loaded) fetchHot(false)
    setTimeout(function () { if (closeBtn) closeBtn.focus() }, 380)
  }

  function close(silent) {
    if (!state.open) return
    state.open = false
    if (stage) {
      stage.style.transition = ''
      stage.style.transform = ''
    }
    if (paper) paper.style.transform = ''
    if (veil) veil.style.opacity = ''
    root.classList.remove('open')
    root.setAttribute('aria-hidden', 'true')
    document.body.classList.remove('hot-scroll-open')
    resetTilt()
    if (!silent && window.TZKanshanPet && window.TZKanshanPet.sayHot) {
      setTimeout(function () { window.TZKanshanPet.sayHot('换了一批，吵架的没换。', true) }, 320)
    }
  }

  function resetTilt() {
    if (!paper) return
    paper.style.setProperty('--rx', '0deg')
    paper.style.setProperty('--ry', '0deg')
  }

  function onTilt(e) {
    if (!state.open || !paper) return
    var r = paper.getBoundingClientRect()
    var px = (e.clientX - r.left) / Math.max(1, r.width) - 0.5
    var py = (e.clientY - r.top) / Math.max(1, r.height) - 0.5
    paper.style.setProperty('--ry', (px * 6).toFixed(2) + 'deg')
    paper.style.setProperty('--rx', (-py * 4).toFixed(2) + 'deg')
  }

  // 向右滑动取消：和阅读器一致，横向位移超过 110px 就关闭。
  var swipeDrag = null
  var suppressSwipeClick = false

  function resetSwipe() {
    swipeDrag = null
    if (stage) {
      stage.style.transition = ''
      stage.style.transform = ''
    }
    if (veil) veil.style.opacity = ''
  }

  function onSwipeDown(e) {
    if (!state.open || !paper) return
    if (e.target && e.target.closest && e.target.closest('#hotClose,#hotRefresh')) return
    if (e.button != null && e.button !== 0) return
    swipeDrag = {
      id: e.pointerId,
      startX: e.clientX,
      startY: e.clientY,
      dx: 0,
      active: false,
      vertical: false
    }
  }

  function onSwipeMove(e) {
    if (!swipeDrag || e.pointerId !== swipeDrag.id || !paper) return
    var dx = e.clientX - swipeDrag.startX
    var dy = e.clientY - swipeDrag.startY
    if (!swipeDrag.active && !swipeDrag.vertical) {
      if (dx > 13 && dx > Math.abs(dy) * 1.25) {
        swipeDrag.active = true
        suppressSwipeClick = true
        paper.style.transition = 'none'
        if (stage) stage.style.transition = 'none'
        try { paper.setPointerCapture(e.pointerId) } catch (err) {}
      } else if (Math.abs(dy) > 11 && Math.abs(dy) > Math.abs(dx) * 1.25) {
        swipeDrag.vertical = true
        return
      }
    }
    if (!swipeDrag.active) return
    swipeDrag.dx = Math.max(0, dx)
    if (stage) stage.style.transform = 'translateX(' + Math.round(swipeDrag.dx) + 'px)'
    if (veil) veil.style.opacity = String(Math.max(0.05, 1 - swipeDrag.dx / 420))
    if (e.cancelable) e.preventDefault()
  }

  function onSwipeUp(e) {
    if (!swipeDrag || e.pointerId !== swipeDrag.id) return
    var dx = swipeDrag.dx
    var active = swipeDrag.active
    var pointerId = swipeDrag.id
    swipeDrag = null
    try { if (paper && paper.releasePointerCapture) paper.releasePointerCapture(pointerId) } catch (err) {}
    if (!active) return
    setTimeout(function () { suppressSwipeClick = false }, 380)
    if (dx > 110) {
      if (stage) {
        stage.style.transition = 'transform .24s cubic-bezier(.2,.8,.3,1)'
        stage.style.transform = 'translateX(110vw)'
      }
      if (veil) veil.style.opacity = '0'
      setTimeout(function () { close() }, 230)
    } else {
      if (stage) {
        stage.style.transition = 'transform .24s cubic-bezier(.2,.8,.3,1)'
        stage.style.transform = ''
        setTimeout(function () { if (stage) stage.style.transition = '' }, 260)
      }
      if (veil) veil.style.opacity = ''
    }
  }

  function onSwipeCancel(e) {
    if (!swipeDrag || e.pointerId !== swipeDrag.id) return
    resetSwipe()
    suppressSwipeClick = false
  }

  // 手机端今日热榜已由底部轻书签条承载；右侧小看山保留纯陪伴互动，不再劫持为热榜。

  if (veil) veil.addEventListener('click', function () { close() })
  if (closeBtn) closeBtn.addEventListener('click', function () { close() })
  if (refreshBtn) refreshBtn.addEventListener('click', function () { nextBatch() })
  if (paper) {
    paper.addEventListener('pointerdown', onSwipeDown)
    paper.addEventListener('pointermove', onSwipeMove)
    paper.addEventListener('pointerup', onSwipeUp)
    paper.addEventListener('pointercancel', onSwipeCancel)
    paper.addEventListener('click', function (e) {
      if (suppressSwipeClick) {
        e.preventDefault()
        e.stopPropagation()
      }
    }, true)
    paper.addEventListener('pointermove', onTilt)
    paper.addEventListener('pointerleave', resetTilt)
    paper.addEventListener('pointercancel', resetTilt)
  }

  // 先把完整榜单取回来，点开时直接展开。
  fetchHot(false)
  window.TZHotScroll = {
    open: open,
    close: close,
    refresh: function () { return fetchHot(true) },
    nextBatch: nextBatch,
    getPool: function () { return state.pool.slice() }
  }
})()
