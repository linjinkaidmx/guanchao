/* 观潮 · 首次进入的信息食谱（四步，可跳过，可回改） */
(function () {
  'use strict'

  var TOPICS = [
    { key: 'tech_ai', label: 'AI 与科技', desc: 'AI、芯片、产品和新技术' },
    { key: 'career', label: '就业与职场', desc: '工作、招聘、工资和转行' },
    { key: 'education', label: '教育', desc: '学校、老师、家长和学生' },
    { key: 'city_life', label: '城市与生活', desc: '城市、租房、通勤和社区' },
    { key: 'business', label: '商业与消费', desc: '品牌、价格、生意和消费' },
    { key: 'society', label: '社会与公共', desc: '公共事件、政策和舆论' },
    { key: 'culture', label: '文化与娱乐', desc: '电影、游戏、音乐和明星' },
    { key: 'world', label: '国际与局势', desc: '国际新闻、贸易和局势' },
    { key: 'relationship', label: '关系与家庭', desc: '恋爱、朋友、父母和家庭' },
    { key: 'wellbeing', label: '身体与心理', desc: '健康、睡眠、焦虑和情绪' }
  ]
  var RELATIONS = [
    { key: 'new', label: '刚接触', desc: '我想跟上，先知道发生了什么' },
    { key: 'opinion', label: '有关注', desc: '我有自己的看法，也在持续关注' },
    { key: 'expert', label: '比较熟', desc: '我能看出不同说法的前提和漏洞' },
    { key: 'lived', label: '亲历者', desc: '我自己经历过，或正在经历这件事' }
  ]
  var COUNTER = [
    { key: 'self', label: '很快划走', desc: '主要看自己认同的，不太想看反方' },
    { key: 'critique', label: '看了一点，主要找它哪里不对' },
    { key: 'empathy', label: '看完了，能理解对方为什么这么想' },
    { key: 'structural', label: '会去拆两边共同的根因、前提或利益' }
  ]
  var EMOTIONS = [
    { key: 'calm', label: '比较平静', desc: '能继续看，愿意把对方的话听完' },
    { key: 'hot', label: '容易上头', desc: '觉得被冒犯，想反驳或争论' }
  ]
  var HELP = [
    { key: 'facts', label: '先理清事实', desc: '把来龙去脉、时间线、各方说法摆清楚' },
    { key: 'clarify', label: '帮我想清楚', desc: '我还没形成判断，想多看几种角度' },
    { key: 'challenge', label: '挑战我的看法', desc: '我已经有判断，想看看最强反方' },
    { key: 'decide', label: '看亲历经验', desc: '我想看真实经历和代价，帮我做决定' }
  ]

  var root = null
  var state = {
    step: 0, interests: [], stretch: [], primary: '', relation: '',
    counter: '', emotion: '', help: '', initial: null, busy: false, error: ''
  }
  var callbacks = { done: null, close: null }
  var lastFocus = null

  function esc(s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]
    })
  }
  function $(id) { return root ? root.querySelector(id) : null }
  function topicOf(key) {
    for (var i = 0; i < TOPICS.length; i++) if (TOPICS[i].key === key) return TOPICS[i]
    return null
  }
  function labelOf(list, key) {
    for (var i = 0; i < list.length; i++) if (list[i].key === key) return list[i].label
    return ''
  }
  function descOf(list, key) {
    for (var i = 0; i < list.length; i++) if (list[i].key === key) return list[i].desc || ''
    return ''
  }
  function selectedStretch(key) { return state.stretch.indexOf(key) >= 0 }

  function buildShell() {
    if (root) return
    root = document.createElement('div')
    root.className = 'ob-overlay'
    root.id = 'tzOnboard'
    root.setAttribute('aria-hidden', 'true')
    root.innerHTML =
      '<section class="ob-shell" role="dialog" aria-modal="true" aria-labelledby="obTitle">' +
        '<div class="ob-top"><span class="ob-step" id="obStep">1 / 4</span>' +
          '<button class="ob-skip" id="obSkip" type="button">先跳过</button></div>' +
        '<div class="ob-hero">' +
          '<div class="ob-fox"><img src="img/kanshan-phone.png" alt="刘看山"></div>' +
          '<div class="ob-hero-copy"><div class="ob-title" id="obTitle">先给看山 30 秒</div>' +
            '<div class="ob-desc" id="obDesc">不是问卷，只是先知道你平时在看什么，好决定先给你看哪一面。</div></div>' +
        '</div>' +
        '<div class="ob-body" id="obBody"></div>' +
        '<div class="ob-foot"><button class="ob-back" id="obBack" type="button">上一步</button>' +
          '<button class="ob-next" id="obNext" type="button">下一步</button></div>' +
      '</section>'
    document.body.appendChild(root)
    root.addEventListener('click', onClick)
    document.addEventListener('keydown', onKey)
  }

  function setError(msg) {
    state.error = msg || ''
    var hint = $('.ob-error')
    if (hint) hint.textContent = state.error
  }

  function render() {
    if (!root) return
    var body = $('#obBody')
    var stepEl = $('#obStep')
    var next = $('#obNext')
    var back = $('#obBack')
    if (!body || !next || !back || !stepEl) return
    var skipEl = $('#obSkip')
    if (skipEl) skipEl.style.display = state.step === 4 ? 'none' : ''
    next.disabled = false
    setError('')
    if (state.step === 0) {
      stepEl.textContent = '1 / 4'
      next.textContent = '下一步'
      back.style.visibility = 'hidden'
      body.innerHTML = renderInterests()
      next.disabled = state.interests.length < 2
    } else if (state.step === 1) {
      stepEl.textContent = '2 / 4'
      next.textContent = '下一步'
      back.style.visibility = 'visible'
      body.innerHTML = renderRelation()
      next.disabled = !state.relation
    } else if (state.step === 2) {
      stepEl.textContent = '3 / 4'
      next.textContent = '下一步'
      back.style.visibility = 'visible'
      body.innerHTML = renderReaction()
      next.disabled = !state.counter || !state.emotion
    } else if (state.step === 3) {
      stepEl.textContent = '4 / 4'
      next.textContent = '完成'
      back.style.visibility = 'visible'
      body.innerHTML = renderHelp()
      next.disabled = !state.help
    } else {
      stepEl.textContent = '完成'
      next.textContent = '开始看'
      back.style.visibility = 'hidden'
      body.innerHTML = renderResult()
      next.disabled = false
    }
    next.disabled = next.disabled || state.busy
  }

  function renderInterests() {
    var primary = state.primary ? topicOf(state.primary) : null
    var html =
      '<p class="ob-q">你最近真正关心什么？</p>' +
      '<p class="ob-q-sub">选 2 到 4 个。这里选的是你愿意持续看的方向，不是你被贴上的标签。</p>' +
      '<div class="ob-chips">'
    TOPICS.forEach(function (t) {
      var on = state.interests.indexOf(t.key) >= 0
      var isPrimary = state.primary === t.key
      html += '<button class="ob-chip' + (on ? ' on' : '') + '" type="button" data-interest="' + t.key + '">' +
        esc(t.label) + (isPrimary ? '<span class="ob-count">先聊</span>' : '') + '</button>'
    })
    html += '</div>' +
      '<p class="ob-hint">先聊：' + esc(primary ? primary.label : '先选一个') +
      (state.interests.length >= 2 ? '。点另一个已选领域可以换先聊。' : '。') + '</p>' +
      '<div class="ob-group-label">再选 1 个你平时不太看、但愿意试试的领域（可不选）</div>' +
      '<div class="ob-chips">'
    TOPICS.forEach(function (t) {
      if (state.interests.indexOf(t.key) >= 0) return
      var on = state.stretch.indexOf(t.key) >= 0
      html += '<button class="ob-chip' + (on ? ' on' : '') + '" type="button" data-stretch="' + t.key + '">' +
        esc(t.label) + '</button>'
    })
    html += '</div><p class="ob-error"></p>'
    return html
  }

  function renderRelation() {
    var t = topicOf(state.primary)
    var html = '<p class="ob-q">对「' + esc(t ? t.label : '你选的领域') + '」，你更像哪一种？</p>' +
      '<p class="ob-q-sub">这会决定看山先给你事实、反方，还是亲历经验。</p><div class="ob-options">'
    RELATIONS.forEach(function (o) {
      html += optionHtml(o, state.relation, 'relation')
    })
    return html + '</div><p class="ob-error"></p>'
  }

  function renderReaction() {
    var t = topicOf(state.primary)
    var html = '<p class="ob-q">上一次看到和你相反的说法，你实际做到哪一步？</p>' +
      '<p class="ob-q-sub">按「' + esc(t ? t.label : '这个话题') + '」来想。没有高低，只是看山陪你的方式不同。</p><div class="ob-options">'
    COUNTER.forEach(function (o) { html += optionHtml(o, state.counter, 'counter') })
    html += '</div><p class="ob-q" style="margin-top:22px;">当时你的情绪更接近？</p>' +
      '<p class="ob-q-sub">认知和情绪是两条轴，不冲突。</p><div class="ob-options">'
    EMOTIONS.forEach(function (o) { html += optionHtml(o, state.emotion, 'emotion') })
    return html + '</div><p class="ob-error"></p>'
  }

  function renderHelp() {
    return '<p class="ob-q">这次你更想让看山帮你什么？</p>' +
      '<p class="ob-q-sub">选一个就行。以后也可以改。</p><div class="ob-options">' +
      HELP.map(function (o) { return optionHtml(o, state.help, 'help') }).join('') +
      '</div><p class="ob-error"></p>'
  }

  function optionHtml(o, current, field) {
    return '<button class="ob-opt' + (current === o.key ? ' on' : '') + '" type="button" data-field="' + field + '" data-value="' + o.key + '">' +
      '<span class="ob-check"></span><b>' + esc(o.label) + '</b>' +
      (o.desc ? '<span>' + esc(o.desc) + '</span>' : '') + '</button>'
  }

  function renderResult() {
    var t = topicOf(state.primary)
    var tags = state.interests.map(function (k) {
      var x = topicOf(k); return x ? '<span class="ob-result-tag">' + esc(x.label) + '</span>' : ''
    }).join('')
    var stretch = state.stretch.map(function (k) {
      var x = topicOf(k); return x ? '<span class="ob-result-tag" style="color:#6e6e6b;background:#f1f1ef;">想拓宽：' + esc(x.label) + '</span>' : ''
    }).join('')
    var helpLine = {
      facts: '先把事实、时间线和各方说法摆清楚',
      clarify: '一次给你几种说法，不逼你马上判断',
      challenge: '先给你最强反方，再问哪一点最扎',
      decide: '给你亲历者的经验和代价'
    }[state.help] || '先陪你看看'
    return '<div class="ob-result"><h3>这是你的第一份信息食谱</h3>' +
      '<p>先按这个来，不合适随时改。你不需要一次把自己讲明白。</p>' +
      '<div class="ob-result-card">' +
      '<div class="ob-result-row">你在 <b>' + esc(t ? t.label : '') + '</b> 上：<b>' + esc(labelOf(RELATIONS, state.relation)) + '</b></div>' +
      '<div class="ob-result-row">看到相反说法：<b>' + esc(labelOf(COUNTER, state.counter)) + '</b></div>' +
      '<div class="ob-result-row">当时情绪：<b>' + esc(labelOf(EMOTIONS, state.emotion)) + '</b></div>' +
      '<div class="ob-result-row">看山会：<b>' + esc(helpLine) + '</b></div>' +
      '<div class="ob-result-tags">' + tags + stretch + '</div></div>' +
      '<p class="ob-result-note">这份起点只用于决定先给你看什么，不是对你这个人的判断。' +
      '以后你在对话里说过的话、读过的帖子，会慢慢把它修正。</p>' +
      '<p class="ob-error"></p></div>'
  }

  function onClick(e) {
    var chip = e.target.closest('[data-interest]')
    if (chip) {
      var ik = chip.getAttribute('data-interest')
      var idx = state.interests.indexOf(ik)
      if (idx >= 0) {
        if (state.primary !== ik) {
          state.primary = ik
          render(); return
        }
        if (state.interests.length <= 2) {
          setError('至少保留 2 个，不然看山不知道先给你看什么')
          return
        }
        state.interests.splice(idx, 1)
        state.primary = state.interests[0] || ''
      } else {
        if (state.interests.length >= 4) { setError('最多先选 4 个，够看山开始了'); return }
        state.interests.push(ik)
        if (!state.primary) state.primary = ik
      }
      state.stretch = state.stretch.filter(function (k) { return state.interests.indexOf(k) < 0 })
      render(); return
    }
    var stretch = e.target.closest('[data-stretch]')
    if (stretch) {
      var sk = stretch.getAttribute('data-stretch')
      if (state.interests.indexOf(sk) >= 0) return
      state.stretch = state.stretch.indexOf(sk) >= 0 ? [] : [sk]
      render(); return
    }
    var opt = e.target.closest('[data-field]')
    if (opt) {
      var field = opt.getAttribute('data-field')
      var value = opt.getAttribute('data-value')
      if (field === 'relation') state.relation = value
      else if (field === 'counter') state.counter = value
      else if (field === 'emotion') state.emotion = value
      else if (field === 'help') state.help = value
      render(); return
    }
    if (e.target.closest('#obSkip')) { skip(); return }
    if (e.target.closest('#obBack')) {
      if (state.step > 0) { state.step -= 1; render() }
      return
    }
    if (e.target.closest('#obNext')) { next(); return }
  }

  function onKey(e) {
    if (!root || !root.classList.contains('on')) return
    if (e.key === 'Escape') { e.preventDefault(); close() }
  }

  function next() {
    if (state.busy) return
    if (state.step === 0) {
      if (state.interests.length < 2) { setError('至少选 2 个，不然看山不知道先给你看什么'); return }
      if (!state.primary) state.primary = state.interests[0]
    } else if (state.step === 1) {
      if (!state.relation) { setError('先选一个你现在和这个话题的关系'); return }
    } else if (state.step === 2) {
      if (!state.counter || !state.emotion) { setError('两个都选一下，看山才知道怎么接你'); return }
    } else if (state.step === 3) {
      if (!state.help) { setError('选一个这次想要的帮助'); return }
      save(); return
    } else if (state.step === 4) {
      close(true); return
    }
    state.step += 1
    render()
  }

  function payload(skip) {
    return {
      interests: state.interests,
      stretch: state.stretch,
      primary_topic: state.primary,
      relation: state.relation,
      counter_style: state.counter,
      emotion: state.emotion,
      help_intent: state.help,
      skipped: !!skip
    }
  }

  function post(url, body) {
    return fetch((window.TZ_BASE||'') + url, {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body)
    }).then(function (r) { return r.json() })
  }

  function save() {
    if (state.busy) return
    state.busy = true
    render()
    var token = (callbacks.token || '')
    post('/api/profile/onboarding/save', Object.assign({ token: token }, payload(false)))
      .then(function (d) {
        state.busy = false
        if (!d || !d.ok) {
          setError((d && d.error) || '保存失败，再试一次')
          render(); return
        }
        state.step = 4
        render()
      }).catch(function () {
        state.busy = false
        setError('网络不太稳定，再试一次')
        render()
      })
  }

  function skip() {
    if (state.busy) return
    if (state.initial) { close(true); return }
    state.busy = true
    var token = (callbacks.token || '')
    post('/api/profile/onboarding/save', Object.assign({ token: token }, payload(true)))
      .then(function () {
        state.busy = false
        close(true)
      }).catch(function () {
        state.busy = false
        close(true)
      })
  }

  function fillFromInitial(p) {
    state.interests = []
    state.stretch = []
    state.primary = ''
    state.relation = ''
    state.counter = ''
    state.emotion = ''
    state.help = ''
    if (!p) return
    ;(p.interests || []).forEach(function (x) {
      if (x && x.key && topicOf(x.key)) state.interests.push(x.key)
    })
    ;(p.stretch || []).forEach(function (x) {
      if (x && x.key && topicOf(x.key) && state.interests.indexOf(x.key) < 0) state.stretch.push(x.key)
    })
    state.primary = (p.primary && p.primary.key) || state.interests[0] || ''
    state.relation = (p.relation && p.relation.key) || ''
    state.counter = (p.counter_style && p.counter_style.key) || ''
    state.emotion = (p.emotion && p.emotion.key) || ''
    state.help = (p.help_intent && p.help_intent.key) || ''
  }

  function open(opts) {
    opts = opts || {}
    buildShell()
    callbacks.token = opts.token || ''
    callbacks.done = opts.onDone || null
    callbacks.close = opts.onClose || null
    state.initial = opts.initial || null
    state.step = 0
    state.busy = false
    state.error = ''
    fillFromInitial(state.initial)
    lastFocus = document.activeElement
    root.classList.add('on')
    root.setAttribute('aria-hidden', 'false')
    document.body.style.overflow = 'hidden'
    render()
    setTimeout(function () {
      var x = $('#obNext'); if (x && !x.disabled) x.focus()
    }, 80)
  }

  function close(done) {
    if (!root) return
    root.classList.remove('on')
    root.setAttribute('aria-hidden', 'true')
    document.body.style.overflow = ''
    if (done && callbacks.done) callbacks.done()
    else if (!done && callbacks.close) callbacks.close()
    if (lastFocus && lastFocus.focus) { try { lastFocus.focus() } catch (e) {} }
  }

  window.TZOnboard = {
    open: open,
    close: function () { close() },
    isOpen: function () { return !!(root && root.classList.contains('on')) }
  }
})()
