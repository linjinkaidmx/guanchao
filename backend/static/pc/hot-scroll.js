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
    items: [],
    loaded: false,
    loading: false,
    open: false,
    fetchedAt: ''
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

  function render(data) {
    // 电脑端左侧只排「思辨题」：旧版按新闻热度排的资讯条目不再混进来。
    var thought = (data && data.thought) || []
    thought = thought.slice().sort(function (a, b) {
      return Number(b.score || 0) - Number(a.score || 0)
    })
    state.items = (data && data.board && data.board.length) ? data.board : thought
    state.fetchedAt = (data && data.fetched_at) || ''
    state.loaded = true

    metaEl.textContent = (data && data.stale ? '上次整理 ' : '整理于 ') +
      (state.fetchedAt || '刚刚') +
      (state.items[0]
        ? ' · 今天最值得争的是「' + shortText(state.items[0].title, 22) + '」 · 共 ' + state.items.length + ' 条'
        : ' · 今天还没筛出能争的题')

    listEl.innerHTML = ''
    if (!state.items.length) {
      listEl.innerHTML = '<div class="hot-empty">今天还没筛出有思辨性质的题。<br>晚点再点“换一批”看看。</div>'
      return
    }

    state.items.forEach(function (item, index) {
      var row = document.createElement('button')
      row.type = 'button'
      row.className = 'hot-row' + (item.thought ? ' hot-row-thought' : '')
      // 编号只按最终排名走：01、02、03；不再显示「思」字标记。
      var rank = Number(item.rank || index + 1)
      var rankTxt = rank < 10 ? '0' + rank : String(rank)
      var metaTxt = item.meta ? esc(item.meta) : '点开让看山陪你聊'
      row.innerHTML =
        '<span class="hot-rank">' + rankTxt + '</span>' +
        '<span class="hot-main">' +
          '<span class="hot-row-title">' + esc(item.title || '') + '</span>' +
          (item.summary && window.innerWidth <= 900 && location.pathname.indexOf('/pc/') < 0
            ? '<span class="hot-row-sum">' + esc(item.summary) + '</span>'
            : '') +
          '<span class="hot-row-meta">' +
            (item.heat_text ? '<span class="hot-heat">' + esc(item.heat_text) + '</span>' : '') +
            '<span>' + metaTxt + '</span>' +
          '</span>' +
        '</span>' +
        '<span class="hot-arrow">›</span>'
      row.addEventListener('click', function () { openItem(item) })
      listEl.appendChild(row)
    })
    var more = document.getElementById('hotMore')
    if (!more) {
      more = document.createElement('div')
      more.id = 'hotMore'
      more.className = 'hot-more'
      listEl.parentNode.insertBefore(more, listEl.nextSibling)
    }
    more.textContent = '共 ' + state.items.length + ' 条 · 滚动查看'
  }

  function fetchHot(force) {
    if (state.loading) return Promise.resolve()
    state.loading = true
    if (!state.loaded) skeleton()
    return fetch(API + '/api/hot?period=live&limit=50' + (force ? '&force=1' : ''))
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
    try { if (window.PCRail && window.PCRail.close) window.PCRail.close() } catch (e) {}
    try { if (window.TZStoryReader && window.TZStoryReader.close) window.TZStoryReader.close() } catch (e) {}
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

  // 右侧刘看山是唯一入口：宠物先派发可取消事件，这里接管为热榜。
  document.addEventListener('kanshan:pet-tap', function (e) {
    if (window.innerWidth > 720) return
    if (!window.TZHotScroll) return
    e.preventDefault()
    open()
  })

  if (veil) veil.addEventListener('click', function () { close() })
  if (closeBtn) closeBtn.addEventListener('click', function () { close() })
  if (refreshBtn) refreshBtn.addEventListener('click', function () { fetchHot(true) })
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
  window.TZHotScroll = { open: open, close: close, refresh: function () { return fetchHot(true) } }
})()

