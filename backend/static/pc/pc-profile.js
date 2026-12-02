/* 右栏：刘看山抱着“我的画像” */
(function () {
  'use strict'
  var API = window.TZ_BASE || ''
  var LS_TOKEN = 'zhiyi_account_token'
  var DIET_KEY = 'tz_info_diet_v1'
  var DIET_TTL = 14 * 24 * 60 * 60 * 1000
  var el = document.getElementById('pcProfile')
  if (!el) return

  var AXES = [
    { key: 'breadth', label: '宽度' },
    { key: 'source_diversity', label: '来源' },
    { key: 'stance_heterogeneity', label: '不同说法' },
    { key: 'openness', label: '开放' },
    { key: 'action_connection', label: '行动' }
  ]
  var MIN_VALUE = 0.25
  var inFlight = null

  function token() { try { return localStorage.getItem(LS_TOKEN) || '' } catch (e) { return '' } }
  function esc(s) {
    var d = document.createElement('div'); d.textContent = s == null ? '' : String(s); return d.innerHTML
  }
  function ensure() {
    if (window.PCEnsureLogin) return window.PCEnsureLogin()
    if (token()) return Promise.resolve(true)
    var cid = 'pc-' + Date.now()
    return fetch(API + '/api/account/guest', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ client_id: cid })
    }).then(function (r) { return r.json() }).then(function (d) {
      if (d && d.ok && d.token) { localStorage.setItem(LS_TOKEN, d.token); return true }
      return false
    }).catch(function () { return false })
  }
  function findDim(dims, key) {
    for (var i = 0; i < dims.length; i++) if (dims[i] && dims[i].key === key) return dims[i]
    return null
  }
  function round(n) { return Math.round(n * 10) / 10 }

  function radarSvg(dims) {
    var CX = 180, CY = 166, R = 96, LABEL_R = 131
    var angles = []
    for (var a = 0; a < 5; a++) angles.push(-Math.PI / 2 + a * Math.PI * 2 / 5)
    function point(r, i) {
      return [CX + Math.cos(angles[i]) * r, CY + Math.sin(angles[i]) * r]
    }
    var points = [], emptyFlags = [], unknown = 0, low = false
    for (var i = 0; i < 5; i++) {
      var it = findDim(dims, AXES[i].key)
      var raw = (it && it.score != null) ? Number(it.score) : null
      var noData = raw == null || isNaN(raw)
      var v = noData ? MIN_VALUE : Math.max(MIN_VALUE, Math.min(1, raw))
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
      grid += '<polygon class="pc-radar-grid' + (l === levels.length - 1 ? ' is-outer' : '') +
        '" points="' + ring.join(' ') + '"></polygon>'
    }

    var spokes = ''
    for (var s = 0; s < 5; s++) {
      var end = point(R, s)
      spokes += '<line class="pc-radar-spoke" x1="' + CX + '" y1="' + CY +
        '" x2="' + round(end[0]) + '" y2="' + round(end[1]) + '"></line>'
    }

    var labels = ''
    for (var t = 0; t < 5; t++) {
      var lp = point(LABEL_R, t)
      var anchor = lp[0] < CX - 4 ? 'end' : (lp[0] > CX + 4 ? 'start' : 'middle')
      labels += '<text class="pc-radar-label' + (emptyFlags[t] ? ' is-empty' : '') +
        '" x="' + round(lp[0]) + '" y="' + round(lp[1] + 2) +
        '" text-anchor="' + anchor + '" dominant-baseline="middle">' +
        esc(AXES[t].label) + '</text>'
    }

    var shapePoints = []
    for (var k = 0; k < 5; k++) shapePoints.push(round(points[k][0]) + ',' + round(points[k][1]))
    var shape = '<polygon class="pc-radar-shape' + (unknown ? ' is-low' : '') +
      '" points="' + shapePoints.join(' ') + '"></polygon>'

    var dots = ''
    for (var d = 0; d < 5; d++) {
      dots += '<circle class="pc-radar-point" cx="' + round(points[d][0]) + '" cy="' + round(points[d][1]) + '" r="4"></circle>'
    }

    return '<svg class="pc-radar" viewBox="0 0 360 300" role="img" aria-label="五轴信息画像">' +
      grid + spokes + shape + dots +
      '<circle class="pc-radar-center" cx="' + CX + '" cy="' + CY + '" r="2.5"></circle>' +
      labels + '</svg>'
  }

  function readDiet() {
    try {
      var raw = JSON.parse(localStorage.getItem(DIET_KEY) || '{}')
      return raw && typeof raw === 'object' ? raw : {}
    } catch (e) { return {} }
  }
  function saveDiet(v) {
    try { localStorage.setItem(DIET_KEY, JSON.stringify(v)) } catch (e) {}
  }

  /* 信息食谱：用户自述 + 最近聊得多的主题；14 天没再出现的主题自动移除。 */
  function dietItems(d, p, fresh) {
    var now = Date.now()
    var saved = readDiet()
    var current = {}
    var ob = p || (d && d.onboarding) || {}
    function add(label, kind, weight) {
      label = String(label || '').trim()
      if (!label) return
      var it = current[label] || { label: label, kind: kind, weight: 0 }
      if (kind === 'self') it.kind = 'self'
      it.weight += Number(weight) || 1
      current[label] = it
    }
    ;(ob.interests || []).forEach(function (x) { add(x && x.label, 'self', 3) })
    ;(ob.stretch || []).forEach(function (x) { add(x && x.label, 'self', 2) })
    var counts = (fresh && fresh.topic_counts) || (d && d.topic_counts) || {}
    Object.keys(counts).forEach(function (label) { add(label, 'chat', Number(counts[label]) || 1) })

    var merged = {}
    Object.keys(saved).forEach(function (k) { if (saved[k]) merged[k] = saved[k] })
    Object.keys(current).forEach(function (k) {
      var old = merged[k]
      merged[k] = {
        label: k,
        kind: old && old.kind === 'self' ? 'self' : current[k].kind,
        weight: current[k].weight,
        lastSeen: now,
        current: true
      }
    })
    Object.keys(merged).forEach(function (k) {
      if (!merged[k]) return
      if (current[k]) return
      merged[k].current = false
      if (now - Number(merged[k].lastSeen || 0) > DIET_TTL) delete merged[k]
    })
    saveDiet(merged)
    return Object.keys(merged).map(function (k) { return merged[k] }).sort(function (a, b) {
      if (!!a.current !== !!b.current) return a.current ? -1 : 1
      if (a.kind !== b.kind) return a.kind === 'self' ? -1 : 1
      return Number(b.weight || 0) - Number(a.weight || 0)
    }).slice(0, 5)
  }

  function dietHtml(d, p, fresh) {
    var items = dietItems(d, p, fresh)
    var chips = items.map(function (it) {
      return '<span class="pc-diet-chip">' + esc(it.label) + '</span>'
    }).join('')
    if (!chips) chips = '<span class="pc-diet-empty">还没有词条，聊两轮就会长出来</span>'
    var homeHref = window.TZ_PROFILE_HOME || ((window.TZ_BASE || '') + '/view/me?embed=1')
    return '<div class="pc-diet"><div class="pc-diet-label">我的信息食谱</div>' +
      '<div class="pc-diet-chips">' + chips + '</div></div>' +
      '<a class="pc-profile-home" href="' + esc(homeHref) + '">个人主页</a>'
  }

  function sceneHtml(content) {
    return '<div class="pc-portrait-scene">' +
      '<img class="pc-portrait-fox" src="img/kanshan-hold-frame-official.png" alt="刘看山抱着我的画像">' +
      '<div class="pc-portrait-inner" id="pcPortraitInner">' + content + '</div>' +
      '</div>'
  }

  function setInner(content) {
    var scene = el.querySelector('.pc-portrait-scene')
    if (!scene) {
      el.innerHTML = sceneHtml(content)
    } else {
      var inner = document.getElementById('pcPortraitInner')
      if (inner) inner.innerHTML = content
    }
  }

  function render(d, p, fresh) {
    if (!d || !d.ok) {
      setInner('<div class="pc-portrait-note"><b>画像还没展开</b>先聊两轮，再回来看看。</div>')
      return
    }
    var dims = (d && d.dimensions) || []
    if (!dims.length) {
      setInner('<div class="pc-portrait-note"><b>还没长出画像</b>聊几轮热榜，这里会自己长出来。</div>')
      return
    }
    setInner('<div class="pc-radar-wrap">' + radarSvg(dims) + '</div>' + dietHtml(d, p, fresh))
  }

  function loadOnboarding(t) {
    return fetch(API + '/api/profile/onboarding/get', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ token: t })
    }).then(function (r) { return r.json() }).then(function (d) {
      return d && d.ok ? (d.profile || null) : null
    }).catch(function () { return null })
  }

  function loadDiet(t) {
    return fetch(API + '/api/profile/diet', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ token: t })
    }).then(function (r) { return r.json() }).then(function (d) {
      return d && d.ok ? d : null
    }).catch(function () { return null })
  }

  function localOpinionCount() {
    try {
      var raw = JSON.parse(localStorage.getItem('tz_pc_op_history_v1') || '[]')
      return Array.isArray(raw) ? raw.length : 0
    } catch (e) { return 0 }
  }

  function load(fresh) {
    if (!el) return Promise.resolve()
    if (inFlight) return inFlight
    if (!el.querySelector('.pc-portrait-scene')) {
      setInner('<div class="pc-portrait-loading">正在展开画像…</div>')
    }
    inFlight = ensure().then(function (ok) {
      if (!ok) {
        setInner('<div class="pc-portrait-note"><b>登录后才能展开画像</b>先在对话页完成登录。</div>')
        return
      }
      var t = token()
      return Promise.all([
        fetch(API + '/api/profile/cocoon', {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ token: t, refresh: !!fresh, opinion_count: localOpinionCount() })
        }).then(function (r) { return r.json() }),
        loadOnboarding(t),
        loadDiet(t)
      ]).then(function (res) {
        render(res[0], res[1], res[2])
      }).catch(function () {
        setInner('<div class="pc-portrait-note"><b>画像暂时取不到</b>过一会儿再打开看看。</div>')
      })
    }).catch(function () {
      setInner('<div class="pc-portrait-note"><b>画像暂时取不到</b>过一会儿再打开看看。</div>')
    }).then(function () {
      inFlight = null
    })
    return inFlight
  }

  var staleTimer = null
  function scheduleRealtimeRefresh(delayMs) {
    if (staleTimer) clearTimeout(staleTimer)
    staleTimer = setTimeout(function () {
      staleTimer = null
      if (document.visibilityState === 'hidden') return
      load(false)
    }, Math.max(300, Number(delayMs) || 1200))
  }

  function refreshIfStale() {
    return load(false)
  }

  window.PCProfile = {
    load: load,
    refreshIfStale: refreshIfStale,
    markStale: function () { scheduleRealtimeRefresh(1400) }
  }

  document.addEventListener('tz:thought-refresh', function () {
    scheduleRealtimeRefresh(600)
  })

  var isMobileProfile = !document.getElementById('pcRail') && document.getElementById('mProfile')
  if (!isMobileProfile) {
    setTimeout(function () { load(false) }, 0)
    setInterval(function () {
      try {
        var rail = document.getElementById('pcRail')
        if (document.visibilityState === 'visible' && rail && rail.classList.contains('open')) load(false)
      } catch (e) {}
    }, 60 * 1000)
    document.addEventListener('visibilitychange', function () {
      if (document.visibilityState === 'visible') {
        try {
          var rail = document.getElementById('pcRail')
          if (rail && (rail.classList.contains('open') || rail.classList.contains('profile-open'))) load(false)
        } catch (e) {}
      }
    })
  }
})()
