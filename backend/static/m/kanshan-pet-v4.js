/* 刘看山 · 全站陪伴层（P0）
 * 右边缘停靠点 + 半藏探头 + 上下拖拽 + 点击说话 + 页面事件反应
 * 用法：页面 body 加 data-kanshan-page="home|study"，在底部引入本脚本。
 */
(function () {
  'use strict'

  var STATIC = 'img/kanshan-phone.png?v=20261116a'
  var GIFS = {
    idle: 'assets/kanshan/dynamic/idle.gif?v=20261116a',
    hello: 'assets/kanshan/dynamic/hello.gif?v=20261116a',
    computer: 'assets/kanshan/dynamic/computer.gif?v=20261116a',
    doze: 'assets/kanshan/dynamic/doze.gif?v=20261116a',
    wander: 'assets/kanshan/dynamic/wander.gif?v=20261116a',
    dribble: 'assets/kanshan/dynamic/dribble.gif?v=20261116a'
  }
  var COPY = {
    home: [
      '要去看看今天的计划吗？',
      '今天想先聊点什么？',
      '今天想先学哪一科？',
      '我在这儿，慢慢来。'
    ],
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

  function storeGet(key, fallback) {
    try { var v = localStorage.getItem(key); return v == null ? fallback : v } catch (e) { return fallback }
  }
  function storeSet(key, value) {
    try { localStorage.setItem(key, value) } catch (e) {}
  }

  function onPointerDown(e) {
    if (!root || (e.button != null && e.button !== 0)) return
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
    var left = Math.max(0, Math.min(window.innerWidth - 78, dragState.startLeft + dx))
    dragState.lastLeft = left
    root.style.left = Math.round(left) + 'px'
    root.style.top = clampTop(dragState.startTop + dy) + 'px'
    setSideClass(left + 39 < window.innerWidth / 2 ? 'left' : 'right')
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
      applySide(lastLeft + 39 < window.innerWidth / 2 ? 'left' : 'right')
      saveManualTop()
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
      applySide(lastLeft + 39 < window.innerWidth / 2 ? 'left' : 'right')
      saveManualTop()
    }
  }

  function make() {
    root = document.createElement('div')
    root.id = 'tk-kanshan-pet'
    root.setAttribute('aria-label', '刘看山')
    root.innerHTML =
      '<div class="tk-pet-aura"><i></i></div>' +
      '<div class="tk-pet-bubble" role="status" aria-live="polite"></div>' +
      '<div class="tk-pet-clip">' +
        '<div class="tk-pet-body" role="button" tabindex="0" aria-label="和刘看山打招呼，按住可以上下移动">' +
          '<img class="tk-pet-img" alt="刘看山" src="' + STATIC + '">' +
        '</div>' +
      '</div>'
    document.body.appendChild(root)
    img = root.querySelector('.tk-pet-img')
    bubble = root.querySelector('.tk-pet-bubble')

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

  function topFor(anchor) {
    var h = 78
    var top
    if (anchor.bottom != null) top = window.innerHeight - anchor.bottom - h
    else top = Math.round(window.innerHeight * anchor.top)
    return Math.max(96, Math.min(window.innerHeight - h - 8, top))
  }

  function clampTop(top) {
    return Math.max(96, Math.min(window.innerHeight - 78 - 8, Math.round(top)))
  }

  function applyTop(top, instant) {
    if (!root) return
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
    setSideClass(next)
    if (root) {
      root.style.left = ''
      root.style.right = ''
    }
    storeSet(sideKey, side)
  }

  function applyAnchor(index, instant) {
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

  function setVisual(name, revertMs) {
    if (!img) return
    if (revertTimer) { clearTimeout(revertTimer); revertTimer = null }
    if (reduced || document.hidden) name = 'static'
    var src = name === 'static' ? STATIC : GIFS[name]
    if (!src) return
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

  function showBubble(text, ms) {
    if (!bubble) return
    bubble.textContent = text || ''
    if (closeTimer) { clearTimeout(closeTimer); closeTimer = null }
    closeTimer = setTimeout(function () {
      if (opened) closePet()
    }, ms || 4200)
  }

  function openPet() {
    if (!root) return
    opened = true
    root.classList.add('open')
    var text = copy[Math.floor(Math.random() * copy.length)]
    showBubble(text)
    setVisual('hello', 1600)
  }

  function closePet() {
    if (!root) return
    opened = false
    root.classList.remove('open')
    if (closeTimer) { clearTimeout(closeTimer); closeTimer = null }
    setVisual('idle')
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

  function onTap() {
    // 页面可以接管“点刘看山”的动作，比如今日有新帖子时直接打开阅读器
    try {
      var evt = new CustomEvent('kanshan:pet-tap', { cancelable: true })
      document.dispatchEvent(evt)
      if (evt.defaultPrevented) return
    } catch (e) {}
    if (opened) closePet()
    else openPet()
  }

  function scheduleMove() {
    if (manualMoved) return
    if (moveTimer) clearTimeout(moveTimer)
    var delay = 22000 + Math.floor(Math.random() * 13000)
    moveTimer = setTimeout(function () {
      if (manualMoved) return
      if (document.hidden || reduced || opened) { scheduleMove(); return }
      var next = (anchorIndex + 1) % anchors.length
      setVisual('wander')
      applyAnchor(next)
      setTimeout(function () {
        if (!opened) setVisual('idle')
        scheduleMove()
      }, 950)
    }, delay)
  }

  function bindEvents() {
    document.addEventListener('focusin', function (e) {
      if (e.target && e.target.matches && e.target.matches('input,textarea')) closePet()
    })
    window.addEventListener('resize', function () {
      if (manualMoved) applyTop(parseFloat(root.style.top) || 0, true)
      else applyAnchor(anchorIndex, true)
      if (document.activeElement && document.activeElement.matches &&
          document.activeElement.matches('input,textarea')) closePet()
    })
    document.addEventListener('visibilitychange', function () {
      if (document.hidden) {
        setVisual('static')
      } else {
        setTimeout(function () { setVisual('idle') }, 1200)
      }
    })

    // 对话状态：等待回复 / 回复完成 / 保存成功
    document.addEventListener('tz:chat-thinking', function () { if (!opened) setVisual('computer') })
    document.addEventListener('tz:chat-reply', function () { if (!opened) setVisual('hello', 1700) })
    document.addEventListener('tz:chat-saved', function () { if (!opened) setVisual('hello', 1700) })
    document.addEventListener('tz:chat-idle', function () { if (!opened) setVisual('idle') })
  }

  function init() {
    try {
      try { reduced = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches } catch (e) {}
      manualMoved = storeGet(manualKey, '0') === '1'
      make()
      applySide(storeGet(sideKey, 'right'))
      var savedY = parseInt(storeGet(manualTopKey, ''), 10)
      if (manualMoved && !isNaN(savedY)) {
        applyTop(savedY, true)
      } else {
        var saved = parseInt(storeGet('tz_kanshan_anchor_' + page, '0'), 10)
        if (isNaN(saved) || saved < 0 || saved >= anchors.length) saved = 0
        applyAnchor(saved, true)
      }

      if (reduced) {
        setVisual('static')
      } else {
        setTimeout(function () {
          if (document.hidden) return
          if (storeGet(greetedKey, '0') !== '1') {
            storeSet(greetedKey, '1')
            setVisual('hello', 1700)
          } else {
            setVisual('idle')
          }
        }, 2000)
      }
      bindEvents()
      if (!manualMoved) scheduleMove()
      window.TZKanshanPet = {
        setVisual: setVisual,
        open: openPet,
        close: closePet,
        alert: alertMe,
        state: function () { return currentState },
        manual: function () { return manualMoved }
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
