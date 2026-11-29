/* 刘看山 · 全站陪伴层（v5）
 * 手机端：右边缘半藏探头 + 上下拖拽
 * 电脑端：常态只保留刘看山；辩论舞台按需出现，气泡由用户点击推进
 */
(function () {
  'use strict'

  var STATIC_MOBILE = 'img/kanshan-hot-scroll.png?v=20261127hot1'
  var STATIC_DESKTOP = 'img/kanshan-host.png?v=20261124host1'
  var STATIC_LIFE = 'img/life-puppet.png?v=20261124rt1'
  var STATIC_STRUCT = 'img/structure-puppet.png?v=20261124rt1'
  var STATIC = STATIC_MOBILE
  var isDesktop = false
  var HOT_LINES = [
    '榜上又吵起来了。',
    '今天这条，评论区比正文好看。',
    '每个人都在讲道理，没人愿意先听。',
    '榜是新的，火气是旧的。',
    '看了三遍，还是没站队。',
    '都觉得自己有理。',
    '人类很擅长把一件小事吵成一场辩论。',
    '换了一批，吵架的没换。'
  ]
  var HOT_CLOSE_LINE = '换了一批，吵架的没换。'
  var hotLineIndex = Math.floor(Math.random() * HOT_LINES.length)
  var hotLastSaidAt = 0
  var sayTimer = null
  var sayHideTimer = null
  var HOST_COPY = [
    '想聊哪条帖子？点我，或者直接把链接丢过来。',
    '今天的热榜里，有你想听两边说说的一条吗？',
    '我在这儿。想辩一条，也可以直接叫我。'
  ]
  var GIFS = {
    idle: 'assets/kanshan/dynamic/idle.gif?v=20261116a',
    hello: 'assets/kanshan/dynamic/hello.gif?v=20261116a',
    computer: 'assets/kanshan/dynamic/computer.gif?v=20261116a',
    doze: 'assets/kanshan/dynamic/doze.gif?v=20261116a',
    wander: 'assets/kanshan/dynamic/wander.gif?v=20261116a',
    dribble: 'assets/kanshan/dynamic/dribble.gif?v=20261116a'
  }
  var COPY = {
    home: HOT_LINES,
    study: [
      '今天想先学哪一科？',
      '先做一小段就好。',
      '今天的计划，一条一条来。'
    ]
  }
  var ANCHORS = {
    home: [
      { top: 0.30 },
      { top: 0.53 },
      { bottom: 112 }
    ],
    study: [
      { bottom: 26 },
      { bottom: 66 },
      { bottom: 106 }
    ]
  }

  var page = document.body.getAttribute('data-kanshan-page') || 'home'
  var anchors = ANCHORS[page] || ANCHORS.home
  var copy = COPY[page] || COPY.home
  function pickCopy() {
    var list = isDesktop ? HOST_COPY : copy
    return list[Math.floor(Math.random() * list.length)]
  }
  var root = null
  var img = null
  var bubble = null
  var currentState = 'static'
  var currentSrc = STATIC
  var loadToken = 0
  var revertTimer = null
  var closeTimer = null
  var moveTimer = null
  var anchorIndex = 0
  var opened = false
  var reduced = false
  var manualMoved = false
  var suppressClick = false
  var dragState = null
  var alertTimer = null
  var side = 'right'
  var manualKey = 'tz_kanshan_manual_' + page
  var manualTopKey = 'tz_kanshan_y_' + page
  var sideKey = 'tz_kanshan_side_' + page
  var greetedKey = 'tz_kanshan_greeted_' + page
  var pageKind = (location.pathname.indexOf('/pc/me') >= 0 || location.pathname.indexOf('/view/me') >= 0)
    ? 'me'
    : (location.pathname.indexOf('/pc/hot') >= 0 || location.pathname.indexOf('/view/hot') >= 0)
      ? 'hot'
      : (location.pathname.indexOf('/pc/post') >= 0 || location.pathname.indexOf('post.html') >= 0)
        ? 'post'
        : 'chat'
  var walkTimer = null
  var walkEndTimer = null
  var walkHoldUntil = 0
  var walking = false
  var compacted = false
  var petX = 0
  var petHomeX = null
  var controlMode = false
  var freeMode = false
  var manualWalk = false
  var walkHint = null
  var walkMark = null
  var swallowClickUntil = 0
  var AUTO_WALK = false

  // 圆桌辩论状态：4 幕、幕内自动、幕末点一下
  var debateStage = null
  var debateTopic = null
  var debateScript = null
  var debateOpen = false
  var debateTurn = 0
  var debateToken = 0
  var debateTimer = null
  var debateWaiting = ''
  var debateFetchToken = 0
  var offeredTopicKey = ''
  var debateActs = []
  var debateActIndex = 0
  var debateLineIndex = 0
  var debateCurrent = null
  var debatePaused = false
  var debateLineDone = false
  var debateAtActEnd = false
  var debateHoldTimer = null
  var debateStreamIndex = 0
  var debateStreamText = ''
  var debateStarted = false
  var API = window.TZ_BASE || ''

  function fromUrlTopic() {
    try {
      var sp = new URLSearchParams(location.search)
      var title = (sp.get('hot_title') || '').trim()
      if (!title) return null
      return {
        title: title,
        url: (sp.get('hot_url') || '').trim(),
        summary: ''
      }
    } catch (e) { return null }
  }

  function escHtml(s) {
    var d = document.createElement('div')
    d.textContent = s == null ? '' : String(s)
    return d.innerHTML
  }

  function topicText(t, n) {
    var title = (t && t.title ? String(t.title) : '').trim()
    title = title.replace(/\s+/g, ' ')
    if (!title) return ''
    return title.length > n ? title.slice(0, n) + '…' : title
  }

  function currentTopic() {
    if (debateTopic && debateTopic.title) return debateTopic
    return fromUrlTopic()
  }

  function storeGet(key, fallback) {
    try { var v = localStorage.getItem(key); return v == null ? fallback : v } catch (e) { return fallback }
  }
  function storeSet(key, value) {
    try { localStorage.setItem(key, value) } catch (e) {}
  }

  function onPointerDown(e) {
    if (!root) return
    stopAutoWalk(isDesktop ? 60000 : 9000)
    if (!isDesktop && moveTimer) { clearTimeout(moveTimer); moveTimer = null }
    if (isDesktop || (e.button != null && e.button !== 0)) return
    if (dragState) return
    var rect = root.getBoundingClientRect()
    var startTop = parseFloat(root.style.top)
    if (isNaN(startTop)) startTop = topFor(anchors[anchorIndex] || anchors[0])
    dragState = {
      id: e.pointerId,
      startX: e.clientX,
      startY: e.clientY,
      startLeft: rect.left,
      lastLeft: rect.left,
      startTop: startTop,
      moved: false
    }
    e.currentTarget.classList.add('dragging')
    root.style.transition = 'none'
    root.style.right = 'auto'
    root.style.left = Math.round(rect.left) + 'px'
    try { e.currentTarget.setPointerCapture(e.pointerId) } catch (err) {}
    if (e.cancelable) e.preventDefault()
  }

  function onPointerMove(e) {
    if (!dragState || e.pointerId !== dragState.id) return
    var dx = e.clientX - dragState.startX
    var dy = e.clientY - dragState.startY
    if (!dragState.moved && (Math.abs(dx) > 5 || Math.abs(dy) > 5)) dragState.moved = true
    if (!dragState.moved) return
    var left = Math.max(0, Math.min(window.innerWidth - (root.offsetWidth || 78), dragState.startLeft + dx))
    dragState.lastLeft = left
    root.style.left = Math.round(left) + 'px'
    root.style.top = clampTop(dragState.startTop + dy) + 'px'
    setSideClass(left + (root.offsetWidth || 78) / 2 < window.innerWidth / 2 ? 'left' : 'right')
    if (e.cancelable) e.preventDefault()
  }

  function onPointerUp(e) {
    if (!dragState || e.pointerId !== dragState.id) return
    var moved = dragState.moved
    var lastLeft = dragState.lastLeft
    dragState = null
    e.currentTarget.classList.remove('dragging')
    root.style.transition = ''
    suppressClick = true
    setTimeout(function () { suppressClick = false }, 450)
    if (moved) {
      applySide(lastLeft + (root.offsetWidth || 78) / 2 < window.innerWidth / 2 ? 'left' : 'right')
      saveManualTop()
      scheduleMove(9000)
    } else {
      onTap()
    }
  }

  function onPointerCancel(e) {
    if (!dragState || e.pointerId !== dragState.id) return
    var moved = dragState.moved
    var lastLeft = dragState.lastLeft
    dragState = null
    e.currentTarget.classList.remove('dragging')
    root.style.transition = ''
    if (moved) {
      applySide(lastLeft + (root.offsetWidth || 78) / 2 < window.innerWidth / 2 ? 'left' : 'right')
      saveManualTop()
      scheduleMove(9000)
    }
  }

  function make() {
    root = document.createElement('div')
    root.id = 'tk-kanshan-pet'
    root.className = isDesktop ? 'desktop global' : ''
    root.setAttribute('aria-label', isDesktop ? '刘看山' : '刘看山，打开今日热榜')
    root.setAttribute('data-state', 'idle')
    root.innerHTML =
      '<div class="tk-pet-aura"><i></i></div>' +
      '<div class="tk-pet-bubble" role="status" aria-live="polite"></div>' +
      '<div class="tk-pet-clip">' +
        '<div class="tk-pet-body" role="button" tabindex="0" aria-label="' + (isDesktop ? '点击后，再点页面上的位置，让刘看山走过去' : '打开今日热榜，按住可以拖动') + '">' +
          '<img class="tk-pet-img" alt="刘看山" src="' + STATIC + '">' +
          (isDesktop ? '' : '<span class="tk-hot-tag" aria-hidden="true">今日热榜</span>') +
        '</div>' +
      '</div>'
    document.body.appendChild(root)
    img = root.querySelector('.tk-pet-img')
    bubble = root.querySelector('.tk-pet-bubble')
    if (isDesktop) {
      walkHint = document.createElement('div')
      walkHint.id = 'tk-walk-hint'
      walkHint.textContent = '点一下要去的位置，刘看山走过去 · Esc 取消'
      document.body.appendChild(walkHint)
      walkMark = document.createElement('div')
      walkMark.id = 'tk-walk-mark'
      document.body.appendChild(walkMark)
    }

    var body = root.querySelector('.tk-pet-body')
    body.addEventListener('click', function (e) {
      if (suppressClick) { e.preventDefault(); return }
      onTap()
    })
    body.addEventListener('pointerdown', onPointerDown)
    body.addEventListener('pointermove', onPointerMove)
    body.addEventListener('pointerup', onPointerUp)
    body.addEventListener('pointercancel', onPointerCancel)
    body.addEventListener('keydown', function (e) {
      if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); onTap() }
    })
  }

  function petHeight() {
    return root && root.offsetHeight ? root.offsetHeight : 136
  }

  function topFor(anchor) {
    var h = petHeight()
    var top
    if (anchor.bottom != null) top = window.innerHeight - anchor.bottom - h
    else top = Math.round(window.innerHeight * anchor.top)
    return Math.max(96, Math.min(window.innerHeight - h - 8, top))
  }

  function clampTop(top) {
    return Math.max(96, Math.min(window.innerHeight - petHeight() - 8, Math.round(top)))
  }

  function applyTop(top, instant) {
    if (!root || isDesktop) return
    var y = clampTop(top)
    if (instant) root.style.transition = 'none'
    root.style.top = y + 'px'
    if (instant) {
      void root.offsetHeight
      root.style.transition = ''
    }
  }

  function saveManualTop() {
    if (!root) return
    manualMoved = true
    storeSet(manualKey, '1')
    storeSet(manualTopKey, String(Math.round(parseFloat(root.style.top) || 0)))
    storeSet(sideKey, side)
    if (moveTimer) { clearTimeout(moveTimer); moveTimer = null }
  }

  function setSideClass(next) {
    side = next === 'left' ? 'left' : 'right'
    if (root) root.classList.toggle('left', side === 'left')
  }

  function applySide(next) {
    if (isDesktop) next = 'right'
    setSideClass(next)
    if (root) {
      root.style.left = ''
      root.style.right = ''
    }
    storeSet(sideKey, side)
  }

  function applyAnchor(index, instant) {
    if (isDesktop) return
    var anchor = anchors[index] || anchors[0]
    anchorIndex = index
    if (!root) return
    if (instant) root.style.transition = 'none'
    root.style.top = topFor(anchor) + 'px'
    if (instant) {
      // 强制一次回流后再恢复过渡，避免首次定位从屏幕上方滑下来
      void root.offsetHeight
      root.style.transition = ''
    }
    storeSet('tz_kanshan_anchor_' + page, String(index))
  }

  // ---------- 电脑端：全站常驻 + 底部定点走位 ----------
  function globalBounds() {
    var w = isDesktop ? 176 : 78
    var minX = 24
    var maxX = Math.max(24, window.innerWidth - w - 24)
    var side = document.querySelector('.pc-side')
    var rail = document.querySelector('.pc-rail')
    if (pageKind === 'chat' && side) {
      var sr = side.getBoundingClientRect()
      if (sr.width > 0 && sr.right > 0 && sr.right < window.innerWidth / 2) {
        minX = Math.max(minX, Math.round(sr.right + 12))
      }
    }
    if (rail && !compacted) {
      var rr = rail.getBoundingClientRect()
      if (rr.width > 0 && rr.left > 0 && rr.left < window.innerWidth - 40) {
        maxX = Math.min(maxX, Math.round(rr.left - w - 12))
      }
    }
    if (maxX < minX + 20) maxX = Math.min(window.innerWidth - w - 24, minX + 20)
    return { min: minX, max: Math.max(minX, maxX) }
  }

  function clampFreePet() {
    if (!root || !isDesktop || compacted || !freeMode) return
    var w = root.offsetWidth || 176
    var h = root.offsetHeight || 236
    var r = root.getBoundingClientRect()
    var x = Math.max(8, Math.min(window.innerWidth - w - 8, Math.round(r.left)))
    var y = Math.max(8, Math.min(window.innerHeight - h - 8, Math.round(r.top)))
    root.style.transition = 'none'
    root.style.left = x + 'px'
    root.style.top = y + 'px'
    void root.offsetHeight
    root.style.transition = ''
  }

  function applyPetX(x, instant) {
    if (!root || !isDesktop || compacted || freeMode) return
    var b = globalBounds()
    petX = Math.max(b.min, Math.min(b.max, Math.round(x)))
    if (!walking) petHomeX = petX
    root.style.left = petX + 'px'
    root.style.right = 'auto'
    root.style.top = 'auto'
    root.style.bottom = '96px'
    if (instant) {
      root.style.transition = 'none'
      void root.offsetHeight
      root.style.transition = 'left .9s cubic-bezier(.22,.9,.32,1), opacity .2s ease'
    } else {
      root.style.transition = 'left .9s cubic-bezier(.22,.9,.32,1), opacity .2s ease'
    }
  }

  function initGlobalPosition(instant) {
    if (!isDesktop || !root || compacted) return
    if (freeMode) return
    var b = globalBounds()
    var preferred = pageKind === 'chat'
      ? (window.innerWidth - 348 - 176)
      : (window.innerWidth - 176 - 24)
    applyPetX(preferred, instant !== false)
  }

  // ---------- 用户指定落点：点刘看山进入控制，再点页面上的位置走过去 ----------
  function freezeFreePosition() {
    if (!root) return
    var r = root.getBoundingClientRect()
    root.style.transition = 'none'
    root.style.right = 'auto'
    root.style.bottom = 'auto'
    root.style.left = Math.round(r.left) + 'px'
    root.style.top = Math.round(r.top) + 'px'
    freeMode = true
    void root.offsetHeight
    root.style.transition = ''
  }

  function expandForControl() {
    if (!compacted || !root) return
    var r = root.getBoundingClientRect()
    var rightGap = Math.max(0, window.innerWidth - r.right)
    var bottomGap = Math.max(0, window.innerHeight - r.bottom)
    compacted = false
    root.classList.remove('compact')
    root.style.zIndex = ''
    root.style.transition = 'none'
    root.style.right = 'auto'
    root.style.bottom = 'auto'
    root.style.left = 'auto'
    root.style.top = 'auto'
    void root.offsetHeight
    root.style.left = Math.round(window.innerWidth - rightGap - root.offsetWidth) + 'px'
    root.style.top = Math.round(window.innerHeight - bottomGap - root.offsetHeight) + 'px'
    freeMode = true
    void root.offsetHeight
    root.style.transition = ''
  }

  function hideWalkUi() {
    if (walkHint) walkHint.classList.remove('show')
    if (walkMark) walkMark.classList.remove('show')
  }

  function removeControlListeners() {
    document.removeEventListener('pointerdown', onControlPress, true)
    document.removeEventListener('click', onControlClick, true)
  }

  function beginControl() {
    if (!isDesktop || !root || debateOpen) return
    if (compacted) expandForControl()
    manualWalk = true
    controlMode = true
    stopAutoWalk(0)
    closePet()
    freezeFreePosition()
    root.classList.add('targeting')
    document.body.classList.add('tk-pet-targeting')
    if (walkHint) walkHint.classList.add('show')
    if (walkMark) walkMark.classList.remove('show')
    document.addEventListener('pointerdown', onControlPress, true)
    document.addEventListener('click', onControlClick, true)
  }

  function cancelControl() {
    if (!controlMode) return
    controlMode = false
    removeControlListeners()
    hideWalkUi()
    if (root) root.classList.remove('targeting')
    document.body.classList.remove('tk-pet-targeting')
    closePet()
    setVisual('static')
  }

  function showWalkMark(x, y) {
    if (!walkMark) return
    walkMark.style.left = Math.round(x) + 'px'
    walkMark.style.top = Math.round(y) + 'px'
    walkMark.classList.add('show')
  }

  function onControlPress(e) {
    if (!controlMode) return
    if (root && root.contains(e.target)) return
    e.preventDefault()
    e.stopPropagation()
    setDestination(e.clientX, e.clientY)
  }

  function onControlClick(e) {
    if (!controlMode && Date.now() > swallowClickUntil) return
    if (root && root.contains(e.target)) return
    e.preventDefault()
    e.stopPropagation()
    if (controlMode) setDestination(e.clientX, e.clientY)
  }

  function setDestination(clientX, clientY) {
    if (!root) return
    var r = root.getBoundingClientRect()
    var w = root.offsetWidth || 176
    var h = root.offsetHeight || 236
    var x = Math.max(8, Math.min(window.innerWidth - w - 8, Math.round(clientX - w / 2)))
    var y = Math.max(8, Math.min(window.innerHeight - h - 8, Math.round(clientY - h + 10)))
    var currentX = Math.round(r.left)
    var currentY = Math.round(r.top)
    var dx = x - currentX
    var dy = y - currentY
    var dist = Math.sqrt(dx * dx + dy * dy)
    var duration = dist < 24 ? 0 : Math.max(900, Math.min(6200, Math.round(dist * 6)))

    controlMode = false
    swallowClickUntil = Date.now() + 650
    removeControlListeners()
    hideWalkUi()
    if (root) root.classList.remove('targeting')
    document.body.classList.remove('tk-pet-targeting')
    closePet()
    showWalkMark(clientX, clientY)
    freeMode = true
    manualWalk = true
    stopAutoWalk(0)

    root.style.transition = 'none'
    root.style.right = 'auto'
    root.style.bottom = 'auto'
    root.style.left = currentX + 'px'
    root.style.top = currentY + 'px'
    void root.offsetHeight
    if (!duration) {
      root.style.left = x + 'px'
      root.style.top = y + 'px'
      setVisual('static')
      setTimeout(function () { if (walkMark) walkMark.classList.remove('show') }, 420)
      return
    }

    root.classList.add('walking')
    walking = true
    root.style.transition = 'left ' + duration + 'ms cubic-bezier(.22,.9,.32,1), top ' + duration +
      'ms cubic-bezier(.22,.9,.32,1), opacity .2s ease'
    root.style.left = x + 'px'
    root.style.top = y + 'px'
    try {
      var walkEls = root.getElementsByTagName('img')
      if (walkEls && walkEls[0]) {
        walkEls[0].src = GIFS.wander
        currentState = 'walk'
        currentSrc = GIFS.wander
      }
    } catch (e2) {}
    walkEndTimer = setTimeout(function () {
      walking = false
      if (root) {
        root.classList.remove('walking')
        root.style.transition = ''
      }
      setVisual('static')
      petX = x
      try { storeSet('tz_kanshan_x_ratio', String(x / Math.max(1, window.innerWidth))) } catch (e) {}
      if (walkMark) walkMark.classList.remove('show')
    }, duration + 180)
  }

  function scheduleAutoWalk(delay) {
    // 第一版：不再自动随机走位；只有用户点两次指定落点时才走。
    if (!AUTO_WALK) return
    if (!isDesktop || !root || compacted || debateOpen || document.hidden || reduced) return
    if (freeMode || manualWalk || controlMode) return
    if (walkTimer) { clearTimeout(walkTimer); walkTimer = null }
    var wait = (delay != null) ? delay : (14000 + Math.floor(Math.random() * 11000))
    var hold = walkHoldUntil - Date.now()
    if (hold > wait) wait = hold
    walkTimer = setTimeout(autoWalkOnce, Math.max(800, wait))
  }

  function stopAutoWalk(holdMs) {
    if (walkTimer) { clearTimeout(walkTimer); walkTimer = null }
    if (walkEndTimer) { clearTimeout(walkEndTimer); walkEndTimer = null }
    walking = false
    if (root) root.classList.remove('walking')
    if (holdMs) walkHoldUntil = Date.now() + holdMs
    if (!opened && !compacted) setVisual('static')
    if (holdMs && isDesktop && !compacted && !debateOpen) scheduleAutoWalk(holdMs + 2000)
  }

  function autoWalkOnce(force) {
    walkTimer = null
    if (!isDesktop || !root) {
      return
    }
    if (compacted || opened || debateOpen || freeMode || manualWalk || controlMode) {
      return
    }
    if (!force && (document.hidden || reduced)) { scheduleAutoWalk(12000); return }
    if (Date.now() < walkHoldUntil) { scheduleAutoWalk(walkHoldUntil - Date.now() + 500); return }
    if (document.activeElement && document.activeElement.matches &&
        document.activeElement.matches('input,textarea')) {
      scheduleAutoWalk(18000)
      return
    }
    var b = globalBounds()
    var home = (petHomeX == null) ? Math.round(window.innerWidth - 348 - 176) : petHomeX
    var target = home - (80 + Math.floor(Math.random() * 60))
    target = Math.max(b.min, Math.min(b.max, Math.round(target)))
    walkTo(target, function () {
      setTimeout(function () {
        if (!isDesktop || !root || compacted || opened || debateOpen || walking) return
        walkTo(petHomeX == null ? home : petHomeX)
      }, 1600)
    })
  }

  function walkTo(target, after) {
    if (!root || !isDesktop || compacted || opened || debateOpen || freeMode || manualWalk || controlMode) return
    var b = globalBounds()
    target = Math.max(b.min, Math.min(b.max, Math.round(target)))
    var current = (parseFloat(root.style.left) || petX || b.max)
    var dx = Math.abs(target - current)
    if (dx < 24) { if (after) after(); else scheduleAutoWalk(18000); return }
    var duration = Math.max(1100, Math.min(2400, Math.round(dx * 10)))
    root.classList.add('walking')
    walking = true
    root.style.transition = 'left ' + duration + 'ms cubic-bezier(.22,.9,.32,1), opacity .2s ease'
    root.style.left = target + 'px'
    petX = target
    try {
      var walkEls = root.getElementsByTagName('img')
      if (walkEls && walkEls[0]) {
        walkEls[0].src = GIFS.wander
        currentState = 'walk'
        currentSrc = GIFS.wander
      }
    } catch (e2) {}
    walkEndTimer = setTimeout(function () {
      walking = false
      if (root) root.classList.remove('walking')
      if (!opened && !compacted) setVisual('static')
      try { storeSet('tz_kanshan_x_ratio', String(petX / Math.max(1, window.innerWidth))) } catch (e) {}
      if (after) after()
      else scheduleAutoWalk(18000 + Math.floor(Math.random() * 12000))
    }, duration + 180)
  }

  function compactPet() {
    if (!root || !isDesktop) return
    if (controlMode) cancelControl()
    manualWalk = false
    freeMode = false
    stopAutoWalk(0)
    compacted = true
    if (opened) closePet()
    hideWalkUi()
    root.classList.remove('targeting')
    document.body.classList.remove('tk-pet-targeting')
    root.classList.add('compact')
    root.style.left = 'auto'
    root.style.right = '18px'
    root.style.top = 'auto'
    root.style.bottom = (pageKind === 'post' ? '78px' : '18px')
    root.style.zIndex = '96'
    root.style.transition = 'opacity .2s ease'
    setVisual('static')
  }

  function restorePet() {
    if (!root || !isDesktop) return
    manualWalk = false
    freeMode = false
    compacted = false
    hideWalkUi()
    root.classList.remove('compact')
    root.style.zIndex = ''
    root.style.right = 'auto'
    initGlobalPosition(true)
    setVisual('static')
    scheduleAutoWalk(12000)
  }

  function setVisual(name, revertMs, force) {
    if (walking && name !== 'walk') return
    if (!img) return
    if (revertTimer) { clearTimeout(revertTimer); revertTimer = null }
    if (isDesktop && name !== 'walk') name = 'static'
    if (!force && (reduced || document.hidden)) name = 'static'
    if (!isDesktop) {
      currentState = name
      if (root) root.setAttribute('data-state', name)
      if (revertMs) {
        if (revertTimer) clearTimeout(revertTimer)
        revertTimer = setTimeout(function () {
          if (!opened) setVisual('idle')
        }, revertMs)
      }
      return
    }
    var src = name === 'static' ? STATIC : GIFS[name]
    if (!src) return
    if (name === 'walk') {
      loadToken += 1
      currentState = 'walk'
      currentSrc = src
      img.src = src
      if (revertMs) revertTimer = setTimeout(function () { setVisual('idle') }, revertMs)
      return
    }
    if (name === currentState && src === currentSrc) {
      if (revertMs) revertTimer = setTimeout(function () { setVisual('idle') }, revertMs)
      return
    }
    currentState = name
    currentSrc = src
    var token = ++loadToken
    var probe = new Image()
    probe.onload = function () {
      if (token !== loadToken) return
      img.src = src
    }
    probe.onerror = function () {
      if (token !== loadToken) return
      currentState = 'static'; currentSrc = STATIC
      img.src = STATIC
    }
    probe.src = src
    if (revertMs) {
      revertTimer = setTimeout(function () {
        if (!opened) setVisual('idle')
      }, revertMs)
    }
  }

  function nextHotLine() {
    var text = HOT_LINES[hotLineIndex % HOT_LINES.length]
    hotLineIndex += 1
    return text
  }

  function say(text, ms) {
    if (!root || !bubble || isDesktop || opened) return
    if (sayTimer) { clearTimeout(sayTimer); sayTimer = null }
    if (sayHideTimer) { clearTimeout(sayHideTimer); sayHideTimer = null }
    bubble.classList.remove('interactive', 'fade-out')
    bubble.classList.add('hot-line')
    bubble.textContent = text || ''
    bubble.style.opacity = '1'
    root.classList.add('open')
    sayTimer = setTimeout(function () {
      if (opened) return
      bubble.classList.add('fade-out')
      bubble.style.opacity = '0'
      sayHideTimer = setTimeout(function () {
        if (opened) return
        root.classList.remove('open')
        if (bubble) {
          bubble.classList.remove('hot-line', 'fade-out')
          bubble.textContent = ''
          bubble.style.opacity = ''
        }
      }, 240)
    }, ms || 2800)
  }

  function sayHot(text, force) {
    if (isDesktop) return
    var now = Date.now()
    if (!force && now - hotLastSaidAt < 45000) return
    hotLastSaidAt = now
    say(text || nextHotLine(), 2800)
  }

  function showBubble(text, ms) {
    if (!bubble) return
    bubble.classList.remove('interactive', 'hot-line', 'fade-out')
    bubble.style.opacity = ''
    bubble.textContent = text || ''
    if (closeTimer) { clearTimeout(closeTimer); closeTimer = null }
    closeTimer = setTimeout(function () {
      if (opened) closePet()
    }, ms || 4200)
  }

  function showPanel(mode) {
    if (!root || !bubble) return
    if (isDesktop) stopAutoWalk(60000)
    var topic = currentTopic()
    var title = topicText(topic, 34)
    opened = true
    root.classList.add('open')
    if (closeTimer) { clearTimeout(closeTimer); closeTimer = null }
    bubble.classList.add('interactive')
    if (mode === 'offer') {
      bubble.innerHTML =
        '<div class="tk-panel-kicker">刘看山</div>' +
        '<div class="tk-panel-text">有两个朋友对这条帖子也有些看法，想了解了解吗？</div>' +
        (title ? '<div class="tk-panel-topic">「' + escHtml(title) + '」</div>' : '') +
        (topic ? '<div class="tk-panel-actions"><button type="button" data-tk="start">听他们辩</button><button type="button" data-tk="close">先不</button></div>'
               : '<div class="tk-panel-actions"><button type="button" data-tk="hot">去热榜挑一条</button><button type="button" data-tk="close">先不</button></div>')
    } else {
      bubble.innerHTML =
        '<div class="tk-panel-kicker">刘看山</div>' +
        (topic
          ? '<div class="tk-panel-text">这条帖子里，两个人看法不一样。要不要听他们辩一场？</div>' +
            '<div class="tk-panel-topic">「' + escHtml(title) + '」</div>' +
            '<div class="tk-panel-actions"><button type="button" data-tk="start">进入辩论</button><button type="button" data-tk="close">先不</button></div>'
          : '<div class="tk-panel-text">先挑一条热榜，再让两个人开口。</div>' +
            '<div class="tk-panel-actions"><button type="button" data-tk="hot">去热榜挑一条</button><button type="button" data-tk="close">先不</button></div>')
    }
    var startBtn = bubble.querySelector('[data-tk="start"]')
    if (startBtn) startBtn.addEventListener('click', function (e) {
      e.preventDefault()
      e.stopPropagation()
      enterDebate(currentTopic())
    })
    var hotBtn = bubble.querySelector('[data-tk="hot"]')
    if (hotBtn) hotBtn.addEventListener('click', function (e) {
      e.preventDefault()
      e.stopPropagation()
      closePet()
      if (window.openTzView) window.openTzView('hot')
      else { try { location.hash = 'hot' } catch (err) {} }
    })
    var closeBtn = bubble.querySelector('[data-tk="close"]')
    if (closeBtn) closeBtn.addEventListener('click', function (e) {
      e.preventDefault()
      e.stopPropagation()
      closePet()
    })
  }

  function openPet() {
    if (!root) return
    if (isDesktop) {
      beginControl()
      return
    }
    opened = true
    root.classList.add('open')
    if (sayTimer) { clearTimeout(sayTimer); sayTimer = null }
    if (sayHideTimer) { clearTimeout(sayHideTimer); sayHideTimer = null }
    if (bubble) bubble.style.opacity = ''
    showBubble(pickCopy(), 4200)
    setVisual('hello', 1600)
  }

  function closePet() {
    if (!root) return
    opened = false
    root.classList.remove('open')
    if (sayTimer) { clearTimeout(sayTimer); sayTimer = null }
    if (sayHideTimer) { clearTimeout(sayHideTimer); sayHideTimer = null }
    if (bubble) {
      bubble.classList.remove('interactive', 'hot-line', 'fade-out')
      bubble.style.opacity = ''
      bubble.innerHTML = ''
    }
    if (closeTimer) { clearTimeout(closeTimer); closeTimer = null }
    setVisual('idle')
    if (isDesktop && !compacted && !manualWalk && !freeMode && !controlMode) scheduleAutoWalk(30000)
  }

  // 有新的知乎帖子推过来：抖一下 + 周围一圈淡淡流光
  function alertMe(ms) {
    if (!root) return
    root.classList.add('alerting')
    setVisual('hello', 1800)
    if (alertTimer) clearTimeout(alertTimer)
    alertTimer = setTimeout(function () {
      root.classList.remove('alerting')
      if (!opened) setVisual('idle')
    }, ms || 3200)
  }

  // ---------- 圆桌辩论 ----------
  function offerDebate(ctx) {
    // 第一版先隐藏“热榜挑一条 / 让两个人开口”的入口；保留辩论舞台代码，后续可单独恢复。
    return
  }

  function setTopic(ctx) {
    var title = ctx && String(ctx.title || '').trim()
    if (!title) return
    debateTopic = {
      title: title,
      url: (ctx && ctx.url ? String(ctx.url) : ''),
      summary: (ctx && ctx.summary ? String(ctx.summary) : '')
    }
  }

  function fallbackActs(topic) {
    var t = topicText(topic, 26)
    return [
      { title: "钩子：谁先疼", lines: [
        { role: "host", text: "这条「" + t + "」，先别急着分对错。它真落地，最先被改变的是谁的一天？", heat: 2 },
        { role: "life", text: "我先看具体人。一个刚下班的人，今天可能多付时间、钱，或者一个本来能退一步的机会。", heat: 2 },
        { role: "structure", text: "我先看规则。这个代价是个例，还是制度必然？个例能让人疼，不能直接推出规则错了。", heat: 2 }
      ] },
      { title: "对撞：谁在替谁说话", lines: [
        { role: "life", text: "那你说，规则真公平的话，为什么总是最没得选的人先承担？", heat: 3 },
        { role: "structure", text: "因为规则看可复制的结果，不看谁先喊疼。你要证明的是系统性代价，不是一个人的委屈。", heat: 3 },
        { role: "host", text: "第一层分歧出来了：一个在问谁疼，一个在问疼是不是规则造成的。", heat: 2 }
      ] },
      { title: "越界：快变成扣帽子", lines: [
        { role: "life", text: "你说我拿个案，我还说你拿规则当挡箭牌。他只有这一次机会，你永远有下一个理由。", heat: 5 },
        { role: "structure", text: "你再用一个故事替代全部，我就只能用反例回你：改了规则，代价也可能落到别人身上。", heat: 5 },
        { role: "host", text: "停。你们都在赢，没人回答：这条规则的代价，到底该由谁承担？", heat: 1 }
      ] },
      { title: "下潜：代价该谁接", lines: [
        { role: "life", text: "我真正怕的，是他连说‘不’的资格都没有。", heat: 2 },
        { role: "structure", text: "我真正怕的，是每次都被最惨的故事推着改规则，最后更多没出声的人付账。", heat: 2 },
        { role: "host", text: "这条还剩下一个问题：如果只能改一处，你先改规则，还是先补那个人的退路？", heat: 1 }
      ] }
    ]
  }

  function normalizeActs(d) {
    var raw = d && d.acts
    if (!raw || Object.prototype.toString.call(raw) !== '[object Array]') return null
    var acts = []
    for (var i = 0; i < raw.length && i < 4; i++) {
      var a = raw[i] || {}
      var lines = []
      var rawLines = a.lines || []
      for (var j = 0; j < rawLines.length && j < 10; j++) {
        var l = rawLines[j] || {}
        var role = String(l.role || '').toLowerCase()
        var text = String(l.text || '').replace(/\s+/g, ' ').trim().slice(0, 100)
        if ((role !== 'host' && role !== 'life' && role !== 'structure') || !text) continue
        var heat = Math.max(1, Math.min(5, parseInt(l.heat, 10) || 2))
        lines.push({ role: role, text: text, heat: heat })
      }
      if (lines.length) acts.push({ title: String(a.title || ('第' + (acts.length + 1) + '幕')).slice(0, 18), lines: lines })
    }
    var total = 0
    for (var k = 0; k < acts.length; k++) total += acts[k].lines.length
    return acts.length >= 3 && total >= 16 ? acts : null
  }

  function debateTotalLines() {
    var n = 0
    for (var i = 0; i < debateActs.length; i++) n += debateActs[i].lines.length
    return n
  }

  function debatePlayedLines() {
    var n = 0
    for (var i = 0; i < debateActIndex; i++) n += debateActs[i].lines.length
    return n + debateLineIndex + 1
  }

  function updateActMeta() {
    if (!debateStage) return
    var actEl = debateStage.querySelector('#tkDtAct')
    var titleEl = debateStage.querySelector('#tkDtActTitle')
    var barEl = debateStage.querySelector('#tkDtProgress')
    var act = debateActs[debateActIndex] || {}
    if (actEl) actEl.textContent = '第 ' + (debateActIndex + 1) + ' / ' + (debateActs.length || 1) + ' 幕'
    if (titleEl) titleEl.textContent = act.title || ''
    if (barEl) {
      var total = debateTotalLines()
      barEl.style.width = total ? Math.max(2, Math.round(debatePlayedLines() / total * 100)) + '%' : '0%'
    }
  }

  function buildDebateStage(topic) {
    var title = topicText(topic, 42)
    var stage = document.createElement('div')
    stage.id = 'tk-debate-stage'
    stage.className = 'tk-debate-stage'
    stage.setAttribute('aria-label', '圆桌辩论')
    stage.innerHTML =
      '<div class="tk-dt-veil"></div>' +
      '<div class="tk-dt-meta"><span class="tk-dt-meta-label" id="tkDtAct">第 1 / 4 幕</span><span class="tk-dt-meta-act" id="tkDtActTitle">钩子</span><span class="tk-dt-meta-title">「' + escHtml(title) + '」</span></div>' +
      '<div class="tk-dt-progress"><i id="tkDtProgress"></i></div>' +
      '<button class="tk-dt-close" type="button" aria-label="收起辩论">收起</button>' +
      '<div class="tk-dt-actor tk-dt-host" data-role="host">' +
        '<div class="tk-dt-portrait"><img src="' + STATIC_DESKTOP + '" alt="刘看山"></div>' +
        '<div class="tk-dt-desk"><i>分歧</i><i>证据</i><i>代价</i><span>本场主持</span></div>' +
        '<div class="tk-dt-bubble" data-role="host">' +
          '<span class="tk-dt-who">刘看山</span>' +
          '<div class="tk-dt-text"></div>' +
          '<span class="tk-dt-hint">点一下，暂停/继续</span>' +
        '</div>' +
      '</div>' +
      '<div class="tk-dt-actor tk-dt-life" data-role="life">' +
        '<div class="tk-dt-portrait"><img src="' + STATIC_LIFE + '" alt="生活派"></div>' +
        '<div class="tk-dt-bubble" data-role="life">' +
          '<span class="tk-dt-who">生活派</span>' +
          '<div class="tk-dt-text"></div>' +
          '<span class="tk-dt-hint">幕内自动，点一下暂停/继续</span>' +
        '</div>' +
      '</div>' +
      '<div class="tk-dt-actor tk-dt-structure" data-role="structure">' +
        '<div class="tk-dt-portrait"><img src="' + STATIC_STRUCT + '" alt="结构派"></div>' +
        '<div class="tk-dt-bubble" data-role="structure">' +
          '<span class="tk-dt-who">结构派</span>' +
          '<div class="tk-dt-text"></div>' +
          '<span class="tk-dt-hint">幕内自动，点一下暂停/继续</span>' +
        '</div>' +
      '</div>'
    document.body.appendChild(stage)
    debateStage = stage
    requestAnimationFrame(function () { if (debateStage === stage) stage.classList.add('open') })

    ;['host', 'life', 'structure'].forEach(function (role) {
      var b = stage.querySelector('.tk-dt-bubble[data-role="' + role + '"]')
      if (!b) return
      b.addEventListener('click', function (e) {
        e.preventDefault()
        e.stopPropagation()
        advanceDebate(role)
      })
    })
    var close = stage.querySelector('.tk-dt-close')
    if (close) close.addEventListener('click', function (e) {
      e.preventDefault()
      e.stopPropagation()
      exitDebate()
    })
  }

  function fetchDebateScript(topic, token) {
    var body = {
      topic: topic.title,
      url: topic.url || '',
      summary: topic.summary || ''
    }
    try {
      var t = localStorage.getItem('zhiyi_account_token')
      if (t) body.token = t
    } catch (e) {}
    fetch(API + '/api/roundtable/script', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body)
    }).then(function (r) { return r.json() }).then(function (d) {
      if (token !== debateFetchToken || !debateOpen) return
      var acts = normalizeActs(d)
      if (!acts) throw new Error('invalid acts')
      debateActs = acts
      debateScript = { acts: acts, source: d.source || '' }
      debateWaiting = ''
      startAct(0)
    }).catch(function () {
      if (token !== debateFetchToken || !debateOpen) return
      debateActs = fallbackActs(topic)
      debateScript = { acts: debateActs, source: 'fallback' }
      debateWaiting = ''
      startAct(0)
    })
  }

  function actorEl(role) {
    return debateStage ? debateStage.querySelector('.tk-dt-actor[data-role="' + role + '"]') : null
  }

  function bubbleEl(role) {
    return debateStage ? debateStage.querySelector('.tk-dt-bubble[data-role="' + role + '"]') : null
  }

  function setActor(role, state) {
    var el = actorEl(role)
    if (!el) return
    el.classList.remove('active', 'dim', 'retreat')
    if (state) el.classList.add(state)
  }

  function hideBubble(role) {
    var b = bubbleEl(role)
    if (!b) return
    b.classList.remove('show', 'done', 'streaming', 'waiting', 'paused')
    b.style.removeProperty('--line-width')
  }

  function showWaiting(role) {
    var b = bubbleEl(role || 'host')
    if (!b) return
    debateWaiting = role || 'host'
    setActor('host', 'active')
    b.classList.add('show', 'waiting')
    var textEl = b.querySelector('.tk-dt-text')
    if (textEl) textEl.textContent = '他们正在上场…'
    var hint = b.querySelector('.tk-dt-hint')
    if (hint) hint.textContent = '马上开口'
  }

  function startAct(index) {
    if (!debateOpen || !debateStage) return
    if (!debateActs[index]) { exitDebate(); return }
    if (debateTimer) { clearInterval(debateTimer); debateTimer = null }
    if (debateHoldTimer) { clearTimeout(debateHoldTimer); debateHoldTimer = null }
    debateActIndex = index
    debateLineIndex = 0
    debateAtActEnd = false
    debateLineDone = false
    debatePaused = false
    debateStarted = true
    debateWaiting = ''
    updateActMeta()
    playCurrentLine()
  }

  function playCurrentLine() {
    if (!debateOpen || !debateStage) return
    var act = debateActs[debateActIndex]
    if (!act || !act.lines[debateLineIndex]) { exitDebate(); return }
    var line = act.lines[debateLineIndex]
    debateCurrent = line
    debateLineDone = false
    debateAtActEnd = false
    debatePaused = false
    debateStreamIndex = 0
    debateStreamText = line.text
    if (debateTimer) { clearInterval(debateTimer); debateTimer = null }
    if (debateHoldTimer) { clearTimeout(debateHoldTimer); debateHoldTimer = null }
    ;['host', 'life', 'structure'].forEach(function (r) { hideBubble(r) })
    if (line.role === 'host') {
      setActor('host', 'active'); setActor('life', 'dim'); setActor('structure', 'dim')
    } else if (line.role === 'life') {
      setActor('host', 'dim'); setActor('life', 'active'); setActor('structure', 'dim')
    } else {
      setActor('host', 'dim'); setActor('life', 'retreat'); setActor('structure', 'active')
    }
    updateActMeta()
    var b = bubbleEl(line.role)
    if (!b) return
    var textEl = b.querySelector('.tk-dt-text')
    var hint = b.querySelector('.tk-dt-hint')
    b.classList.add('show', 'streaming')
    if (textEl) textEl.textContent = ''
    if (hint) hint.textContent = '正在说…'
    startStream()
  }

  function startStream() {
    if (!debateOpen || !debateStage) return
    var line = debateCurrent
    if (!line) return
    var b = bubbleEl(line.role)
    if (!b) return
    var textEl = b.querySelector('.tk-dt-text')
    var hint = b.querySelector('.tk-dt-hint')
    var text = debateStreamText
    var step = Math.max(18, Math.min(38, 1400 / Math.max(30, text.length)))
    if (debateTimer) { clearInterval(debateTimer); debateTimer = null }
    b.classList.add('streaming')
    b.classList.remove('paused')
    if (hint) hint.textContent = '正在说…'
    debateTimer = setInterval(function () {
      debateStreamIndex += 1
      if (textEl) textEl.textContent = text.slice(0, debateStreamIndex)
      if (debateStreamIndex >= text.length) {
        clearInterval(debateTimer)
        debateTimer = null
        finishLine()
      }
    }, step)
  }

  function finishLine() {
    if (!debateOpen || !debateStage || !debateCurrent) return
    var b = bubbleEl(debateCurrent.role)
    var hint = b ? b.querySelector('.tk-dt-hint') : null
    debateLineDone = true
    if (b) { b.classList.remove('streaming'); b.classList.add('done') }
    var act = debateActs[debateActIndex]
    var isLastLine = act && debateLineIndex >= act.lines.length - 1
    if (isLastLine) {
      debateAtActEnd = true
      var isFinal = debateActIndex >= debateActs.length - 1
      if (hint) hint.textContent = isFinal ? '马上收场' : '点一下，继续下一幕'
      updateActMeta()
      if (isFinal) {
        debateHoldTimer = setTimeout(function () {
          if (debateOpen && debateAtActEnd) exitDebate()
        }, 3800)
      }
      return
    }
    if (hint) hint.textContent = '马上继续'
    var hold = Math.max(3200, Math.min(6500, (debateStreamText || '').length * 70))
    debateHoldTimer = setTimeout(function () {
      if (!debateOpen || debatePaused || !debateLineDone) return
      debateLineIndex += 1
      playCurrentLine()
    }, hold)
  }

  function pauseStream() {
    if (!debateTimer) return
    clearInterval(debateTimer)
    debateTimer = null
    debatePaused = true
    var b = debateCurrent ? bubbleEl(debateCurrent.role) : null
    if (b) { b.classList.remove('streaming'); b.classList.add('paused') }
    var hint = b ? b.querySelector('.tk-dt-hint') : null
    if (hint) hint.textContent = '已暂停 · 点一下继续'
  }

  function resumeStream() {
    if (!debatePaused) return
    debatePaused = false
    startStream()
  }

  function advanceDebate(role) {
    if (!debateOpen || !debateStage) return
    var line = debateCurrent
    if (!line || line.role !== role) return
    if (debateWaiting) return
    if (debatePaused) { resumeStream(); return }
    if (debateTimer) { pauseStream(); return }
    if (!debateLineDone) return
    if (debateHoldTimer) { clearTimeout(debateHoldTimer); debateHoldTimer = null }
    if (debateAtActEnd) {
      if (debateActIndex >= debateActs.length - 1) { exitDebate(); return }
      startAct(debateActIndex + 1)
      return
    }
    if (debateLineIndex < (debateActs[debateActIndex].lines.length - 1)) {
      debateLineIndex += 1
      playCurrentLine()
    }
  }

  function enterDebate(ctx) {
    if (!isDesktop || debateOpen) return
    var topic = ctx && ctx.title ? ctx : currentTopic()
    if (!topic || !topic.title) {
      showPanel('panel')
      return
    }
    debateOpen = true
    debateTopic = {
      title: String(topic.title).trim(),
      url: topic.url ? String(topic.url) : '',
      summary: topic.summary ? String(topic.summary) : ''
    }
    offeredTopicKey = debateTopic.title + '|' + (debateTopic.url || '')
    debateScript = null
    debateActs = []
    debateActIndex = 0
    debateLineIndex = 0
    debateCurrent = null
    debatePaused = false
    debateLineDone = false
    debateAtActEnd = false
    debateStarted = false
    debateWaiting = ''
    if (debateTimer) { clearInterval(debateTimer); debateTimer = null }
    if (debateHoldTimer) { clearTimeout(debateHoldTimer); debateHoldTimer = null }
    stopAutoWalk(0)
    closePet()
    if (root) root.classList.add('tk-hidden')
    debateFetchToken += 1
    buildDebateStage(debateTopic)
    showWaiting('host')
    fetchDebateScript(debateTopic, debateFetchToken)
  }

  function exitDebate() {
    if (!debateOpen) return
    debateOpen = false
    debateWaiting = ''
    debateStarted = false
    debateAtActEnd = false
    debatePaused = false
    debateFetchToken += 1
    if (debateTimer) { clearInterval(debateTimer); debateTimer = null }
    if (debateHoldTimer) { clearTimeout(debateHoldTimer); debateHoldTimer = null }
    var stage = debateStage
    debateStage = null
    if (stage) {
      stage.classList.remove('open')
      stage.classList.add('closing')
      setTimeout(function () {
        if (stage && stage.parentNode) stage.parentNode.removeChild(stage)
      }, 300)
    }
    if (root) root.classList.remove('tk-hidden')
    setVisual('static')
    scheduleAutoWalk(14000)
  }

  function onTap() {
    // 页面可以接管“点刘看山”的动作，比如今日有新帖子时直接打开阅读器
    try {
      var evt = new CustomEvent('kanshan:pet-tap', { cancelable: true })
      document.dispatchEvent(evt)
      if (evt.defaultPrevented) return
    } catch (e) {}
    if (isDesktop) {
      if (debateOpen) return
      if (controlMode) { cancelControl(); return }
      beginControl()
      return
    }
    if (opened) closePet()
    else openPet()
  }

  function scheduleMove(delay) {
    if (isDesktop) return
    if (moveTimer) clearTimeout(moveTimer)
    var wait = delay || (22000 + Math.floor(Math.random() * 13000))
    moveTimer = setTimeout(function () {
      moveTimer = null
      if (manualMoved && !root) return
      if (document.hidden || reduced || opened || (root && root.classList.contains('open'))) {
        scheduleMove()
        return
      }
      setVisual('wander')
      if (manualMoved) {
        var base = parseFloat(root.style.top)
        if (isNaN(base)) base = topFor(anchors[anchorIndex] || anchors[0])
        var delta = (Math.random() < .5 ? -1 : 1) * (28 + Math.floor(Math.random() * 34))
        applyTop(base + delta)
      } else {
        var next = (anchorIndex + 1) % anchors.length
        applyAnchor(next)
      }
      setTimeout(function () {
        if (!opened) setVisual('idle')
        scheduleMove()
      }, 950)
    }, wait)
  }

  function bindEvents() {
    document.addEventListener('click', function (e) {
      if (Date.now() < swallowClickUntil) {
        e.preventDefault()
        e.stopPropagation()
      }
    }, true)
    document.addEventListener('keydown', function (e) {
      if (e.key === 'Escape' && controlMode) {
        e.preventDefault()
        cancelControl()
      }
    })
    document.addEventListener('focusin', function (e) {
      if (e.target && e.target.matches && e.target.matches('input,textarea')) {
        stopAutoWalk(12000)
        closePet()
      }
    })
    window.addEventListener('resize', function () {
      if (isDesktop) {
        if (compacted) {
          root.style.right = '18px'
          root.style.left = 'auto'
        } else if (freeMode) {
          clampFreePet()
        } else {
          initGlobalPosition(true)
        }
      } else {
        if (manualMoved) applyTop(parseFloat(root.style.top) || 0, true)
        else applyAnchor(anchorIndex, true)
      }
      if (document.activeElement && document.activeElement.matches &&
          document.activeElement.matches('input,textarea')) closePet()
    })
    if (window.MutationObserver) {
      new MutationObserver(function () {
        if (!isDesktop) return
        var viewOpen = document.body.classList.contains('tz-view-open')
        if (viewOpen && !compacted) compactPet()
        else if (!viewOpen && compacted && pageKind === 'chat') restorePet()
      }).observe(document.body, { attributes: true, attributeFilter: ['class'] })
    }
    document.addEventListener('visibilitychange', function () {
      if (document.hidden) {
        setVisual('static')
      } else {
        setTimeout(function () { setVisual(isDesktop ? 'static' : 'idle') }, 1200)
        setTimeout(function () { if (!document.hidden) scheduleAutoWalk(10000) }, 900)
      }
    })

    // 对话状态：等待回复 / 回复完成 / 保存成功
    document.addEventListener('tz:chat-thinking', function () { if (!opened) setVisual('computer') })
    document.addEventListener('tz:chat-reply', function () { if (!opened) setVisual('hello', 1700) })
    document.addEventListener('tz:chat-saved', function () { if (!opened) setVisual('hello', 1700) })
    document.addEventListener('tz:chat-idle', function () { if (!opened) setVisual('idle') })
    document.addEventListener('kanshan:pet-walk', function () { autoWalkOnce(true) })
  }

  function hidePet() {
    if (root) root.classList.add('tk-hidden')
    if (debateStage) debateStage.classList.add('tk-hidden')
  }
  function showPet() {
    if (root) root.classList.remove('tk-hidden')
    if (debateStage) debateStage.classList.remove('tk-hidden')
  }

  function init() {
    try {
      if (document.body.classList.contains('embed')) return
      try { reduced = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches } catch (e) {}
      try { isDesktop = window.matchMedia && window.matchMedia('(min-width: 721px)').matches } catch (e) { isDesktop = false }
      STATIC = isDesktop ? STATIC_DESKTOP : STATIC_MOBILE
      currentSrc = STATIC
      if (isDesktop && GIFS.wander) {
        try { var warmWalk = new Image(); warmWalk.src = GIFS.wander } catch (e2) {}
      }
      debateTopic = fromUrlTopic()
      manualMoved = !isDesktop && storeGet(manualKey, '0') === '1'
      make()
      if (isDesktop) {
        root.style.top = 'auto'
        root.style.bottom = '96px'
        initGlobalPosition(true)
        scheduleAutoWalk(12000)
        if (pageKind !== 'chat') compactPet()
      } else {
        applySide(storeGet(sideKey, 'right'))
        var savedY = parseInt(storeGet(manualTopKey, ''), 10)
        if (manualMoved && !isNaN(savedY)) {
          applyTop(savedY, true)
        } else {
          var saved = parseInt(storeGet('tz_kanshan_anchor_' + page, '0'), 10)
          if (isNaN(saved) || saved < 0 || saved >= anchors.length) saved = 0
          applyAnchor(saved, true)
        }
      }

      if (reduced) {
        setVisual('static')
      } else {
        setTimeout(function () {
          if (document.hidden) return
          if (storeGet(greetedKey, '0') !== '1') {
            storeSet(greetedKey, '1')
            setVisual(isDesktop ? 'static' : 'hello', 1700)
          } else {
            setVisual(isDesktop ? 'static' : 'idle')
          }
        }, 2000)
      }
      bindEvents()
      if (isDesktop && document.body.classList.contains('tz-view-open')) compactPet()
      setInterval(function () {
        if (!isDesktop || !root || compacted || opened || debateOpen || document.hidden || reduced) return
        if (freeMode || manualWalk || controlMode) return
        if (!walkTimer) scheduleAutoWalk(12000)
      }, 5000)
      if (!isDesktop) {
        setTimeout(function () {
          if (!opened && !document.hidden) sayHot()
        }, 3000)
        scheduleMove()
      }
      window.TZKanshanPet = {
        setVisual: setVisual,
        open: openPet,
        close: closePet,
        alert: alertMe,
        hide: hidePet,
        show: showPet,
        compact: compactPet,
        restore: restorePet,
        walk: autoWalkOnce,
        beginControl: beginControl,
        cancelControl: cancelControl,
        walkToPoint: setDestination,
        free: function () { return freeMode },
        desktop: function () { return isDesktop },
        state: function () { return currentState },
        manual: function () { return manualMoved },
        offerDebate: offerDebate,
        setTopic: setTopic,
        say: say,
        sayHot: sayHot,
        startDebate: enterDebate,
        exitDebate: exitDebate,
        debateOpen: function () { return debateOpen }
      }
    } catch (e) {
      try { console.warn('[kanshan-pet]', e) } catch (err) {}
    }
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init)
  } else {
    init()
  }
})();
