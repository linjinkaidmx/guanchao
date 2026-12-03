/* 刘看山 · 手机端对话（文字 + 按住说话）· 独立单页，复用后端 /api/companion/chat */
(function () {
  'use strict'
  var API = window.TZ_BASE || (location.pathname.indexOf('/guanchao') === 0 ? '/guanchao' : '') // 同源
  var LS_TOKEN = 'zhiyi_account_token'
  var LS_SID = 'zhiyi_m_chat_sid'
  var micEl = document.getElementById('btnMic')
  var keyboardEl = document.getElementById('btnKeyboard')
  var voiceHud = document.getElementById('voiceHud')
  var voiceHudTitle = document.getElementById('voiceHudTitle')
  var voiceHudHint = document.getElementById('voiceHudHint')
  var voiceHudTime = document.getElementById('voiceHudTime')
  var brandPill = document.getElementById('brandPill')
  var brandName = document.getElementById('brandName')
  var phoneEl = document.querySelector('.phone')
  var messagesEl = document.getElementById('messages')
  var inputEl = document.getElementById('input')
  var sendEl = document.getElementById('send')
  var quoteBar = document.getElementById('quoteBar')
  var quoteWho = document.getElementById('quoteWho')
  var quoteText = document.getElementById('quoteText')
  var quoteClose = document.getElementById('quoteClose')
  var searchPage = document.getElementById('searchPage')
  var searchInput = document.getElementById('searchInput')
  var searchBack = document.getElementById('searchBack')
  var searchClear = document.getElementById('searchClear')
  var searchResults = document.getElementById('searchResults')
  var searchMeta = document.getElementById('searchMeta')
  var searchEmpty = document.getElementById('searchEmpty')
  var currentQuote = null
  var sending = false
  var voiceMode = false
  var sid = ''
  var lastTs = 0
  var selecting = false
  var selectedIds = {}
  var actionRow = null
  var searchScope = 'all'
  var searchTimer = null
  var searchAbort = null
  var searchSeq = 0
  var searchItems = []
  var pendingHot = null
  var commentSession = 0
  var commentPid = 0
  var commentDone = false
  var postTalkSession = 0
  var postTalkPid = 0
  var postTalkDone = false
  var HOT_LABEL = { live: '实时热榜', today: '今日榜', week: '本周榜', month: '本月榜', year: '年度榜' }
  try {
    var _hsp = new URLSearchParams(location.search)
    var _ht = (_hsp.get('hot_title') || '').trim()
    if (_ht) {
      pendingHot = {
        title: _ht,
        url: (_hsp.get('hot_url') || '').trim(),
        period: (_hsp.get('period') || 'today').trim(),
        rank: Number(_hsp.get('rank') || 0) || 0,
        auto: (_hsp.get('auto') !== '0'),
        asked: false
      }
    }
  } catch (e) { pendingHot = null }

  function setThinking(on) {
    var topSoul = document.getElementById('pcTopSoul')
    var topSoulName = document.getElementById('pcTopSoulName')
    if (topSoul) topSoul.classList.toggle('thinking', !!on)
    if (topSoulName) topSoulName.textContent = on ? '刘看山 · 思考中' : '刘看山 · 性格卡'
    if (!brandPill || !brandName) return
    brandPill.classList.toggle('thinking', !!on)
    brandName.textContent = on ? '正在思考中' : '刘看山'
  }

  // ---------- 会话 token ----------
  function getToken() { try { return localStorage.getItem(LS_TOKEN) || '' } catch (e) { return '' } }
  function setToken(t) { try { localStorage.setItem(LS_TOKEN, t) } catch (e) {} }
  function getSid() { try { return localStorage.getItem(LS_SID) || '' } catch (e) { return '' } }
  function setSid(s) { sid = s || ''; try { localStorage.setItem(LS_SID, sid) } catch (e) {} }

  // 演示入口：无登录态时优先复用共享单飞访客登录，避免多脚本并发重复登录或多人串号
  function ensureLogin() {
    if (getToken()) return Promise.resolve(true)
    if (window.PCEnsureLogin) return window.PCEnsureLogin()
    var cid = 'm-' + Date.now()
    return fetch(API + '/api/account/guest', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ client_id: cid })
    }).then(function (r) { return r.json() }).then(function (d) {
      if (d && d.ok && d.token) { setToken(d.token); return true }
      return fetch(API + '/api/account/login', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ nickname: 'demo', password: 'demo1234', client_id: cid })
      }).then(function (r2) { return r2.json() }).then(function (d2) {
        if (d2 && d2.ok && d2.token) { setToken(d2.token); return true }
        return false
      })
    }).catch(function () { return false })
  }

  // 会话 id：本地存着就沿用，没有就取最近一条历史，仍没有才新开
  function ensureSession() {
    return ensureLogin().then(function (ok) {
      if (!ok) return ''
      if (!sid) sid = getSid()
      if (sid) return sid
      return fetch(API + '/api/companion/sessions/list', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ token: getToken(), character: 'default' })
      }).then(function (r) { return r.json() }).then(function (d) {
        var s = d && d.ok && d.sessions && d.sessions[0]
        if (s && s.id) { setSid(s.id); return sid }
        return fetch(API + '/api/companion/sessions/create', {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ token: getToken(), character: 'default' })
        }).then(function (r) { return r.json() }).then(function (d2) {
          if (d2 && d2.ok && d2.session && d2.session.id) { setSid(d2.session.id); return sid }
          return ''
        })
      })
    }).catch(function () { return '' })
  }

  // 热榜点击：强制开一条新会话，避免上一轮上下文影响动机判断
  function createFreshSession() {
    sid = ''
    setSid('')
    return ensureLogin().then(function (ok) {
      if (!ok) return ''
      return fetch(API + '/api/companion/sessions/create', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ token: getToken(), character: 'default' })
      }).then(function (r) { return r.json() }).then(function (d) {
        if (d && d.ok && d.session && d.session.id) { setSid(d.session.id); return sid }
        return ''
      })
    }).catch(function () { return '' })
  }

  function pendingHotPayload() {
    if (!pendingHot) return null
    return {
      title: pendingHot.title,
      url: pendingHot.url,
      period: pendingHot.period,
      rank: pendingHot.rank
    }
  }

  // 把当前讨论对象交给刘看山：手动点他时能直接开一场辩论
  function rememberDebateTopic(ctx) {
    if (!ctx || !String(ctx.title || '').trim()) return
    var topic = {
      title: String(ctx.title).trim(),
      url: ctx.url ? String(ctx.url) : '',
      summary: ctx.summary ? String(ctx.summary) : ''
    }
    window.TZDebateTopic = topic
    if (window.TZKanshanPet && window.TZKanshanPet.setTopic) window.TZKanshanPet.setTopic(topic)
  }

  function offerDebateSoon(ctx, delay) {
    if (!ctx || !String(ctx.title || '').trim()) return
    rememberDebateTopic(ctx)
    setTimeout(function () {
      if (window.TZKanshanPet && window.TZKanshanPet.offerDebate) {
        window.TZKanshanPet.offerDebate(window.TZDebateTopic || ctx)
      }
    }, delay == null ? 1300 : delay)
  }

  // ---------- 渲染 ----------
  function esc(s) { var d = document.createElement('div'); d.textContent = s == null ? '' : String(s); return d.innerHTML }

  // 对话/题目卡共用富文本：$...$、$$...$$、\(...\)、\[...\] 全部走 KaTeX，避免公式原文泄漏。
  function looksLikeMath(tex) {
    var s = String(tex == null ? '' : tex).trim()
    if (!s) return false
    // 「$12 和未闭合 $x」这种中文里的美元符号不要误判成公式
    if (/[\u4e00-\u9fa5]/.test(s) && !/\\(?:text|mathrm|operatorname|mbox|textnormal)\s*\{/.test(s)) return false
    return /[\\^_=+\-*/<>]|[0-9]|[A-Za-z]/.test(s)
  }

  function mathFallback(tex, display) {
    var html = '<span class="math-fallback">' + esc(tex) + '</span>'
    return display ? '<div class="math-block math-fallback-block">' + html + '</div>' : html
  }

  function mathError(display) {
    var html = '<span class="math-fallback math-error">公式格式有误</span>'
    return display ? '<div class="math-block math-fallback-block">' + html + '</div>' : html
  }

  function renderTex(tex, display) {
    if (!window.katex || !katex.renderToString) return mathFallback(tex, display)
    try {
      var out = katex.renderToString(tex, {
        displayMode: !!display, throwOnError: true, strict: 'ignore', trust: false
      })
      return display ? '<div class="math-block">' + out + '</div>' : out
    } catch (e) {
      return mathError(display)
    }
  }

  function rich(input) {
    var src = String(input == null ? '' : input)
    var store = []
    function pushMath(tex, display) {
      if (!display && !looksLikeMath(tex)) return false
      store.push({ tex: tex, display: display })
      return true
    }
    src = src.replace(/\\\[([\s\S]+?)\\\]/g, function (_, tex) {
      return pushMath(tex, true) ? '@@KTX' + (store.length - 1) + '@@' : _
    })
    src = src.replace(/\\\(([\s\S]+?)\\\)/g, function (_, tex) {
      return pushMath(tex, false) ? '@@KTX' + (store.length - 1) + '@@' : _
    })
    src = src.replace(/\$\$([\s\S]+?)\$\$/g, function (_, tex) {
      return pushMath(tex, true) ? '@@KTX' + (store.length - 1) + '@@' : _
    })
    src = src.replace(/\$([^\$\n]+?)\$/g, function (_, tex) {
      return pushMath(tex, false) ? '@@KTX' + (store.length - 1) + '@@' : _
    })
    var html = esc(src)
      .replace(/`([^`]+)`/g, '<code>$1</code>')
      .replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>')
      .replace(/\n/g, '<br>')
    return html.replace(/@@KTX(\d+)@@/g, function (_, i) {
      var item = store[Number(i)]
      return item ? renderTex(item.tex, item.display) : ''
    })
  }

  function whoLabel(role) { return role === 'assistant' ? '刘看山' : '你' }

  function addMsg(role, text, ts, meta, cardsFirst) {
    var mm = (meta && meta.meta && typeof meta.meta === 'object') ? meta.meta : meta
    var row = document.createElement('div')
    row.className = 'row ' + (role === 'user' ? 'user' : 'ai') + ' msg-selectable'
    row.dataset.role = role === 'user' ? 'user' : 'assistant'
    row.dataset.text = text == null ? '' : String(text)
    row.dataset.session = (meta && meta.session_id) || sid || ''
    if (meta && meta.id) row.dataset.id = String(meta.id)

    var check = document.createElement('span')
    check.className = 'msg-check'
    row.appendChild(check)

    var b = document.createElement('div')
    b.className = 'bubble'
    var q = mm && mm.quote
    if (q && q.content) {
      var qb = document.createElement('span')
      qb.className = 'bubble-quote'
      var qw = document.createElement('span')
      qw.className = 'bq-who'
      qw.textContent = '引用 ' + whoLabel(q.role)
      qb.appendChild(qw)
      var qt = document.createElement('span')
      qt.className = 'bq-text'
      qt.innerHTML = rich(String(q.content).slice(0, 300))
      qb.appendChild(qt)
      b.appendChild(qb)
    }
    var body = document.createElement('div')
    body.className = 'bubble-text'
    body.innerHTML = rich(text == null ? '' : String(text))
    b.appendChild(body)
    row.appendChild(b)
    if (cardsFirst && mm && mm.cards && mm.cards.length) renderCards(mm.cards, meta && meta.id)
    messagesEl.appendChild(row)
    if (role === 'user' && window.PCProfile && window.PCProfile.markStale) window.PCProfile.markStale()
    if (ts) lastTs = Number(ts) || lastTs
    if (!selecting) scrollDown()
    if (!cardsFirst && mm && mm.cards && mm.cards.length) renderCards(mm.cards, meta && meta.id)
    return b
  }

  var _typingTimer = null
  function addTyping() {
    removeTyping()
    var row = document.createElement('div')
    row.className = 'row ai is-thinking'
    row.id = '__typing'
    row.innerHTML = '<div class="bubble"><span class="typing"><i></i><i></i><i></i></span><span class="typing-stage">看山正在核对原帖与评论立场…</span></div>'
    messagesEl.appendChild(row)
    scrollDown()
    var hints = ['看山正在核对原帖与评论立场…', '正在拆解双方前提与证据边界…', '正在组织追问，马上回复…']
    var idx = 0
    _typingTimer = setInterval(function () {
      var el = document.querySelector('#__typing .typing-stage')
      if (!el) { clearInterval(_typingTimer); _typingTimer = null; return }
      idx = Math.min(hints.length - 1, idx + 1)
      el.textContent = hints[idx]
    }, 3000)
  }
  function removeTyping() {
    if (_typingTimer) { clearInterval(_typingTimer); _typingTimer = null }
    var t = document.getElementById('__typing')
    if (t) t.remove()
  }

  // ---------- 时间分隔：参考图里那种居中的小字 ----------
  function pad2(n) { return n < 10 ? '0' + n : '' + n }
  function dayKey(d) { return d.getFullYear() + '-' + d.getMonth() + '-' + d.getDate() }
  function dayName(d) {
    var now = new Date()
    var today = new Date(now.getFullYear(), now.getMonth(), now.getDate())
    var target = new Date(d.getFullYear(), d.getMonth(), d.getDate())
    var diff = Math.round((today - target) / 86400000)
    if (diff === 0) return '今天'
    if (diff === 1) return '昨天'
    return (d.getMonth() + 1) + '月' + d.getDate() + '日'
  }
  function clockText(ts) {
    var d = new Date(ts)
    return d.getHours() + ':' + pad2(d.getMinutes())
  }
  function sepText(ts, prevTs) {
    if (!ts) return ''
    var d = new Date(ts)
    if (!prevTs) return dayName(d) + ' ' + clockText(ts)
    var p = new Date(prevTs)
    if (dayKey(d) !== dayKey(p)) return dayName(d) + ' ' + clockText(ts)
    if (ts - prevTs > 45 * 60 * 1000) return clockText(ts)
    return ''
  }
  function addSep(label) {
    if (!label) return
    var d = document.createElement('div')
    d.className = 'day-sep'
    d.textContent = label
    messagesEl.appendChild(d)
  }

  // ---------- AskUser 选项卡片 ----------
  function renderAskCard(ask, extraClass) {
    var card = document.createElement('div')
    card.className = 'ask-card' + (extraClass ? ' ' + extraClass : '')
    // 问题
    if (ask.question) {
      var q = document.createElement('div')
      q.className = 'ask-q'
      q.textContent = ask.question
      card.appendChild(q)
    }
    // 选项按钮
    var opts = document.createElement('div')
    opts.className = 'ask-opts'
    ;(ask.options || []).forEach(function (o) {
      var btn = document.createElement('button')
      btn.className = 'ask-opt'
      var html = rich(o.label)
      if (o.description) html += '<span class="ask-opt-desc">' + esc(o.description) + '</span>'
      btn.innerHTML = html
      btn.dataset.value = String(o.value || o.label || '')
      btn.addEventListener('click', function () { answerAsk(card, o.label || o.value, false, btn) })
      opts.appendChild(btn)
    })
    card.appendChild(opts)
    // 其他（自定义输入）
    if (ask.allow_other !== false) {
      var other = document.createElement('div')
      other.className = 'ask-other'
      var inp = document.createElement('input')
      inp.type = 'text'; inp.placeholder = '其他（自己说）…'
      var ob = document.createElement('button')
      ob.textContent = '发送'
      var submit = function () { var v = (inp.value || '').trim(); if (v) answerAsk(card, v) }
      ob.addEventListener('click', submit)
      inp.addEventListener('keydown', function (e) { if (e.key === 'Enter') submit() })
      other.appendChild(inp); other.appendChild(ob)
      card.appendChild(other)
    }
    // 跳过
    if (ask.allow_skip !== false) {
      var skip = document.createElement('button')
      skip.className = 'ask-skip'
      skip.textContent = '先跳过'
      skip.addEventListener('click', function () { answerAsk(card, '（先跳过这个问题）', true, skip) })
      card.appendChild(skip)
    }
    messagesEl.appendChild(card)
    scrollDown()
  }

  // 用户在卡片上做出选择 → 锁定卡片 + 作为一条用户消息发回 Agent
  function answerAsk(card, text, isSkip, picked) {
    if (!card || card.dataset.answered === '1') return
    if (sending) { toast('等看山回完这句再选'); return }
    card.dataset.answered = '1'
    card.classList.add('answered')
    if (picked) picked.classList.add('chosen')
    ;(card.querySelectorAll('button,input')).forEach(function (el) { el.disabled = true })
    if (document.activeElement && card.contains(document.activeElement)) {
      try { document.activeElement.blur() } catch (e) {}
    }
    var shown = isSkip ? '先跳过' : text
    var ub = addMsg('user', shown)
    var askValue = ''
    if (picked && picked.dataset && picked.dataset.value) askValue = picked.dataset.value
    else if (isSkip) askValue = pendingHot ? 'browse' : ''
    else askValue = pendingHot ? 'other' : ''
    var opts = { user_row: ub }
    if (pendingHot) {
      opts.hot = pendingHotPayload()
      opts.hot_intent = askValue || 'other'
      pendingHot.motif = (askValue === 'personal' || askValue === 'opine') ? askValue : 'other'
      pendingHot.asked = true
    }
    sendRaw(text, opts)
  }

  // ---------- 引用 ----------
  function setQuote(row) {
    if (!row) return
    var content = (row.dataset.text || '').trim()
    if (!content) { toast('这条消息没有可引用的文字'); return }
    currentQuote = {
      message_id: Number(row.dataset.id || 0),
      session_id: row.dataset.session || sid || '',
      role: row.dataset.role === 'assistant' ? 'assistant' : 'user',
      content: content.slice(0, 300)
    }
    quoteWho.textContent = '引用 ' + whoLabel(currentQuote.role)
    quoteText.textContent = currentQuote.content
    quoteBar.classList.add('on')
    phoneEl.classList.add('quoting')
    scrollDown()
    inputEl.focus()
  }

  function clearQuote() {
    currentQuote = null
    quoteBar.classList.remove('on')
    phoneEl.classList.remove('quoting')
    quoteText.textContent = ''
  }

  quoteClose.addEventListener('click', clearQuote)

  // ---------- 长按消息操作条 ----------
  var msgActionMask = document.getElementById('msgActionMask')
  var msgActionSheet = document.getElementById('msgActionSheet')
  var actQuote = document.getElementById('actQuote')
  var actSelect = document.getElementById('actSelect')
  var actCancel = document.getElementById('actCancel')

  function openMsgActions(row) {
    actionRow = row
    msgActionMask.classList.add('open')
    msgActionSheet.classList.add('open')
  }
  function closeMsgActions() {
    msgActionMask.classList.remove('open')
    msgActionSheet.classList.remove('open')
    actionRow = null
  }
  msgActionMask.addEventListener('click', closeMsgActions)
  actCancel.addEventListener('click', closeMsgActions)
  actQuote.addEventListener('click', function () {
    var row = actionRow
    closeMsgActions()
    setQuote(row)
  })
  actSelect.addEventListener('click', function () {
    var row = actionRow
    closeMsgActions()
    if (!row || !row.dataset.id) { toast('这条消息还在发送中，稍后再试'); return }
    enterSelect(row)
  })

  var pressTimer = null
  var pressRow = null
  var pressX = 0
  var pressY = 0
  function cancelPress() {
    if (pressTimer) { clearTimeout(pressTimer); pressTimer = null }
    pressRow = null
  }
  messagesEl.addEventListener('pointerdown', function (e) {
    if (selecting || e.target.closest('.msg-check')) return
    var row = e.target.closest('.row.msg-selectable')
    if (!row) return
    pressRow = row
    pressX = e.clientX
    pressY = e.clientY
    if (pressTimer) clearTimeout(pressTimer)
    pressTimer = setTimeout(function () {
      pressTimer = null
      if (!pressRow) return
      try { window.getSelection().removeAllRanges() } catch (err) {}
      openMsgActions(pressRow)
    }, 450)
  }, { passive: true })
  messagesEl.addEventListener('pointermove', function (e) {
    if (!pressTimer) return
    if (Math.abs(e.clientX - pressX) > 8 || Math.abs(e.clientY - pressY) > 8) cancelPress()
  }, { passive: true })
  messagesEl.addEventListener('pointerup', cancelPress)
  messagesEl.addEventListener('pointercancel', cancelPress)
  messagesEl.addEventListener('contextmenu', function (e) {
    if (e.target.closest('.row.msg-selectable')) e.preventDefault()
  })
  messagesEl.addEventListener('click', function (e) {
    if (!selecting) return
    var row = e.target.closest('.row.msg-selectable')
    if (!row) return
    toggleSelect(row)
  })

  // ---------- 多选删除 ----------
  var selectBar = document.getElementById('selectBar')
  var selectCount = document.getElementById('selectCount')
  var selectCancel = document.getElementById('selectCancel')
  var selectDelete = document.getElementById('selectDelete')
  var deleteMask = document.getElementById('deleteMask')
  var deleteConfirm = document.getElementById('deleteConfirm')
  var deleteText = document.getElementById('deleteText')
  var deleteCancel = document.getElementById('deleteCancel')
  var deleteOk = document.getElementById('deleteOk')

  function updateSelectBar() {
    var n = Object.keys(selectedIds).length
    selectCount.textContent = '已选 ' + n + ' 条'
    selectDelete.disabled = n === 0
  }
  function toggleSelect(row) {
    var id = row.dataset.id
    if (!id) { toast('这条消息还在发送中，稍后再试'); return }
    if (selectedIds[id]) {
      delete selectedIds[id]
      row.classList.remove('selected')
    } else {
      selectedIds[id] = true
      row.classList.add('selected')
    }
    updateSelectBar()
  }
  function enterSelect(initialRow) {
    selecting = true
    selectedIds = {}
    phoneEl.classList.add('selecting')
    messagesEl.classList.add('selecting')
    selectBar.classList.add('on')
    if (initialRow) toggleSelect(initialRow)
    updateSelectBar()
    closeMsgActions()
  }
  function exitSelect() {
    selecting = false
    selectedIds = {}
    phoneEl.classList.remove('selecting')
    messagesEl.classList.remove('selecting')
    selectBar.classList.remove('on')
    Array.prototype.forEach.call(messagesEl.querySelectorAll('.row.selected'), function (r) {
      r.classList.remove('selected')
    })
    updateSelectBar()
  }
  function cleanSeparators() {
    Array.prototype.forEach.call(messagesEl.querySelectorAll('.sep'), function (s) {
      var next = s.nextElementSibling
      if (!next || next.classList.contains('sep')) s.remove()
    })
  }
  selectCancel.addEventListener('click', exitSelect)
  selectDelete.addEventListener('click', function () {
    var n = Object.keys(selectedIds).length
    if (!n) return
    if (n > 50) { toast('一次最多删除 50 条消息'); return }
    deleteText.textContent = '将删除选中的 ' + n + ' 条消息。删除后不能恢复。'
    deleteMask.classList.add('open')
    deleteConfirm.classList.add('open')
  })
  function closeDeleteConfirm() {
    deleteMask.classList.remove('open')
    deleteConfirm.classList.remove('open')
  }
  deleteMask.addEventListener('click', closeDeleteConfirm)
  deleteCancel.addEventListener('click', closeDeleteConfirm)
  deleteOk.addEventListener('click', function () {
    var ids = Object.keys(selectedIds).map(function (x) { return Number(x) }).filter(Boolean)
    if (!ids.length) { closeDeleteConfirm(); return }
    deleteOk.disabled = true
    fetch(API + '/api/companion/messages/delete', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ token: getToken(), character: 'default', session_id: sid || '', ids: ids })
    }).then(function (r) { return r.json() }).then(function (d) {
      if (!d || !d.ok) { toast((d && d.error) || '删除失败，稍后再试'); return }
      var selectedRows = Array.prototype.slice.call(messagesEl.querySelectorAll('.row.selected'))
      selectedRows.forEach(function (r) { r.remove() })
      cleanSeparators()
      var left = Number(d.left || 0)
      exitSelect()
      closeDeleteConfirm()
      if (left === 0) {
        messagesEl.innerHTML = ''
        addSep('今天')
        addMsg('ai', GREETING)
      }
      toast('已删除 ' + Number(d.deleted || ids.length) + ' 条消息')
    }).catch(function () {
      toast('网络断了一下，消息没有删除')
    }).finally(function () { deleteOk.disabled = false })
  })
  updateSelectBar()

  // ---------- 搜索历史 ----------
  var searchMask = document.getElementById('searchMask')
  var searchEsc = document.getElementById('searchEsc')
  var searchHints = document.getElementById('searchHints')
  var searchActiveIdx = -1

  function searchVisible() { return searchPage.classList.contains('open') }

  function syncSearchChrome() {
    var hasQ = !!((searchInput && searchInput.value) || '').trim()
    if (searchClear) searchClear.hidden = !hasQ
    if (searchHints) searchHints.hidden = hasQ
  }

  function setSearchActive(idx) {
    var nodes = searchResults ? searchResults.querySelectorAll('.search-item') : []
    if (!nodes.length) { searchActiveIdx = -1; return }
    searchActiveIdx = ((idx % nodes.length) + nodes.length) % nodes.length
    for (var i = 0; i < nodes.length; i++) {
      nodes[i].classList.toggle('is-selected', i === searchActiveIdx)
    }
    try { nodes[searchActiveIdx].scrollIntoView({ block: 'nearest' }) } catch (e) {}
  }

  function openSearch() {
    if (selecting) exitSelect()
    closeMenu()
    closeSoul()
    try { if (window.PCRail && window.PCRail.close) window.PCRail.close() } catch (e) {}
    try { if (window.PCMeDrawer && window.PCMeDrawer.close) window.PCMeDrawer.close() } catch (e) {}
    if (searchMask) searchMask.classList.add('open')
    searchPage.classList.add('open')
    searchPage.setAttribute('aria-hidden', 'false')
    searchInput.value = ''
    searchItems = []
    searchActiveIdx = -1
    syncSearchChrome()
    renderSearchResults()
    setSearchScope('all')
    setTimeout(function () { searchInput.focus() }, 60)
  }
  function closeSearch() {
    searchPage.classList.remove('open')
    searchPage.setAttribute('aria-hidden', 'true')
    if (searchMask) searchMask.classList.remove('open')
    searchInput.blur()
    searchActiveIdx = -1
    if (searchAbort) { try { searchAbort.abort() } catch (e) {} searchAbort = null }
  }
  function setSearchScope(scope) {
    searchScope = scope === 'current' ? 'current' : 'all'
    document.getElementById('searchAll').classList.toggle('active', searchScope === 'all')
    document.getElementById('searchCurrent').classList.toggle('active', searchScope === 'current')
  }
  function markSnippet(text, query) {
    var raw = String(text || '')
    var q = String(query || '')
    if (!q) return rich(raw)
    var pos = raw.toLowerCase().indexOf(q.toLowerCase())
    if (pos < 0) return rich(raw)
    return rich(raw.slice(0, pos)) + '<mark>' + rich(raw.slice(pos, pos + q.length)) + '</mark>' + rich(raw.slice(pos + q.length))
  }
  function searchTime(ts) {
    if (!ts) return ''
    var d = new Date(Number(ts))
    return dayName(d) + ' ' + clockText(Number(ts))
  }
  function renderSearchResults() {
    searchResults.innerHTML = ''
    searchActiveIdx = -1
    var query = (searchInput.value || '').trim()
    syncSearchChrome()
    var has = searchItems.length > 0
    searchEmpty.classList.toggle('show', !!query && !has)
    searchResults.style.display = has ? 'flex' : 'none'
    if (!query) {
      searchMeta.textContent = '输入关键词，回车定位到对话'
      return
    }
    if (!has) {
      searchMeta.textContent = '未找到匹配记录'
      return
    }
    searchMeta.textContent = '找到 ' + searchItems.length + ' 条相关记录'
    searchItems.forEach(function (item, idx) {
      var btn = document.createElement('button')
      btn.type = 'button'
      btn.className = 'search-item' + (idx === 0 ? ' is-selected' : '')
      var who = item.role === 'assistant' ? '看山' : '我'
      btn.innerHTML =
        '<div class="search-item-top">' +
          '<span class="search-who ' + (item.role === 'assistant' ? 'ai' : '') + '">' + esc(who) + '</span>' +
          '<span class="search-session">' + esc(item.session_title || '书房对话') + '</span>' +
          '<span class="search-when">' + esc(searchTime(item.created_at)) + '</span>' +
        '</div>' +
        '<div class="search-snippet">' + markSnippet(item.snippet || '', query) + '</div>' +
        '<div class="search-item-foot"><span>定位到对话 ↵</span></div>'
      btn.addEventListener('mouseenter', function () { setSearchActive(idx) })
      btn.addEventListener('click', function () { jumpToSearch(item) })
      searchResults.appendChild(btn)
    })
    searchActiveIdx = 0
  }
  function runSearch() {
    var query = (searchInput.value || '').trim()
    syncSearchChrome()
    if (!query) {
      searchItems = []
      renderSearchResults()
      return
    }
    if (searchAbort) { try { searchAbort.abort() } catch (e) {} }
    searchAbort = window.AbortController ? new AbortController() : null
    var seq = ++searchSeq
    searchMeta.textContent = '正在检索…'
    searchEmpty.classList.remove('show')
    searchResults.style.display = 'none'
    fetch(API + '/api/companion/messages/search', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        token: getToken(), character: 'default', query: query,
        scope: searchScope, session_id: sid || '', limit: 30, offset: 0
      }),
      signal: searchAbort ? searchAbort.signal : undefined
    }).then(function (r) { return r.json() }).then(function (d) {
      if (seq !== searchSeq) return
      if (!d || !d.ok) {
        searchItems = []
        searchMeta.textContent = (d && d.error) || '搜索失败，稍后再试'
        renderSearchResults()
        return
      }
      searchItems = d.items || []
      renderSearchResults()
    }).catch(function (e) {
      if (e && e.name === 'AbortError') return
      if (seq !== searchSeq) return
      searchItems = []
      searchMeta.textContent = '网络断了一下，搜索没完成'
      renderSearchResults()
    })
  }
  function jumpToSearch(item) {
    if (!item || !item.message_id) return
    closeSearch()
    var targetSid = String(item.session_id || '')
    if (targetSid && targetSid !== sid) {
      setSid(targetSid)
      renderSession(targetSid, Number(item.message_id)).then(function () {
        toast('已定位到这条消息')
      })
      return
    }
    focusMessage(Number(item.message_id))
  }
  function focusMessage(id) {
    setTimeout(function () {
      var row = messagesEl.querySelector('.row[data-id="' + String(id) + '"]')
      if (!row) { toast('这条消息已经不在当前会话里了'); return }
      row.scrollIntoView({ block: 'center', behavior: 'smooth' })
      row.classList.remove('search-hit')
      void row.offsetWidth
      row.classList.add('search-hit')
      setTimeout(function () { row.classList.remove('search-hit') }, 3800)
    }, 80)
  }
  var btnSearch = document.getElementById('btnSearch')
  if (btnSearch) btnSearch.addEventListener('click', openSearch)
  if (searchBack) searchBack.addEventListener('click', closeSearch)
  if (searchEsc) searchEsc.addEventListener('click', closeSearch)
  if (searchMask) searchMask.addEventListener('click', closeSearch)
  if (searchClear) searchClear.addEventListener('click', function () {
    searchInput.value = ''
    searchItems = []
    renderSearchResults()
    searchInput.focus()
  })
  if (searchHints) {
    searchHints.addEventListener('click', function (e) {
      var chip = e.target && e.target.closest ? e.target.closest('.search-hint-chip') : null
      if (!chip) return
      var q = chip.getAttribute('data-q') || ''
      if (!q) return
      searchInput.value = q
      syncSearchChrome()
      runSearch()
      searchInput.focus()
    })
  }
  document.getElementById('searchAll').addEventListener('click', function () {
    setSearchScope('all'); runSearch()
  })
  document.getElementById('searchCurrent').addEventListener('click', function () {
    setSearchScope('current'); runSearch()
  })
  searchInput.addEventListener('input', function () {
    syncSearchChrome()
    if (searchTimer) clearTimeout(searchTimer)
    searchTimer = setTimeout(runSearch, 240)
  })
  searchInput.addEventListener('keydown', function (e) {
    if (e.key === 'Escape') { closeSearch(); return }
    if (e.key === 'ArrowDown') {
      if (searchItems.length) { e.preventDefault(); setSearchActive(searchActiveIdx + 1) }
      return
    }
    if (e.key === 'ArrowUp') {
      if (searchItems.length) { e.preventDefault(); setSearchActive(searchActiveIdx - 1) }
      return
    }
    if (e.key === 'Enter' && searchItems.length && searchActiveIdx >= 0) {
      e.preventDefault()
      jumpToSearch(searchItems[searchActiveIdx])
    }
  })

  function scrollDown() { setTimeout(function () { messagesEl.scrollTop = messagesEl.scrollHeight }, 30) }

  function renderCards(cards, messageId) {
    var list = (cards || []).filter(function (c) { return c && c.type !== 'question' })
    if (list.length) renderStoryCards(list)
  }

  // ---------- 评论争议卡：只勾好奇心，不把立场摊在卡上 ----------
  function renderCommentCard(c) {
    var pid = c.post_id || c.id
    if (!pid) return
    var card = document.createElement('div')
    card.className = 'story-card comment-card'
    var n = Number(c.sample_n || 0)
    var total = Number(c.comment_total || 0)
    var countText = total ? (total + ' 条评论') : (n ? (n + ' 条样本') : '')
    card.innerHTML =
      '<div class="cc-top"><span class="cc-kicker"><i></i>评论区吵起来了</span>' +
        (countText ? '<span class="cc-count">' + esc(countText) + '</span>' : '') +
      '</div>' +
      '<div class="cc-title">' + esc(c.title || '这条帖子') + '</div>' +
      (c.post_summary ? '<div class="cc-sum">看山：' + esc(c.post_summary) + '</div>' : '') +
      (c.conflict_focus ? '<div class="cc-focus"><span>他们在争</span>' + esc(c.conflict_focus) + '</div>' : '') +
      '<div class="cc-foot"><span class="cc-pill">' + (Number(c.stance_count || 0) || '几') + ' 方在争</span>' +
        '<span class="cc-cta">' + esc(c.cta || '进去看看他们吵什么') + ' <span>›</span></span></div>'
    card.addEventListener('click', function () { openStory(pid, { comment: true }) })
    messagesEl.appendChild(card)
    if (window.TZKanshanPet && window.TZKanshanPet.alert) window.TZKanshanPet.alert()
    scrollDown()
  }

  // ---------- 知乎帖子卡片（站内阅读器入口） ----------
  function renderStoryCards(cards) {
    ;(cards || []).forEach(function (c) {
      var pid = c.post_id || c.id
      var srcUrl = (c.source_url || c.url || '').trim()
      if (!pid && !srcUrl) return
      if (c.type === 'comment') {
        renderCommentCard(c)
        return
      }
      var card = document.createElement('div')
      card.className = 'story-card' + (c.shared ? ' shared' : '')
      var quote = (c.quote || '').trim()
      var summary = (c.post_summary || c.event || '').trim()
      var status = (c.content_status || '').trim()
      var reason = (c.push_reason || '').trim()
      card.innerHTML =
        '<div class="sc-top"><span class="sc-src">' + esc(c.platform || c.source || '链接') + '</span>' +
          (c.source_author ? '<span class="sc-author">' + esc(c.source_author) + '</span>' : '') +
          (reason ? '<span class="sc-reason">' + esc(reason) + '</span>' : '') +
          (c.shared && status ? '<span class="sc-status">' + esc(status) + '</span>' : '') +
        '</div>' +
        '<div class="sc-title">' + esc(c.title || '一个链接') + '</div>' +
        (summary ? '<div class="sc-desc">' + esc(summary) + '</div>' : '') +
        (quote ? '<div class="sc-quote">「' + esc(quote) + '」</div>' : '') +
        '<div class="sc-cta">' + (pid ? '点开读全文 · 看热评' : '打开原链接') + ' <span>›</span></div>' +
        (c.from_push && pid ? '<button type="button" class="sc-fb">不感兴趣</button>' : '')
      card.addEventListener('click', function () {
        if (pid) { openStory(pid); return }
        try { window.open(srcUrl, '_blank', 'noopener,noreferrer') } catch (e) {}
      })
      rememberDebateTopic({ title: c.title || '这条帖子', url: srcUrl, summary: summary })
      var fb = card.querySelector('.sc-fb')
      if (fb) fb.addEventListener('click', function (e) {
        e.preventDefault()
        e.stopPropagation()
        var token = getToken()
        if (!token) return
        fb.disabled = true
        fb.textContent = '已记下'
        card.classList.add('is-muted')
        fetch(API + '/api/companion/push_feedback', {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ token: token, post_id: pid, domain: c.domain || '' })
        }).catch(function () {})
      })
      messagesEl.appendChild(card)
    })
    if ((cards || []).length) {
      if (window.TZKanshanPet && window.TZKanshanPet.alert) window.TZKanshanPet.alert()
      scrollDown()
    }
  }

  // 看山调用了计划/记忆工具时，在回复下面留一行可核对的状态
  function renderTrace(trace, bubble) {
    if (!trace || !trace.length) return
    var saved = trace.some(function (t) { return !!(t && t.saved) })
    var text = trace.filter(Boolean).map(function (t) {
      return (t.label ? t.label + ' ' : '') + (t.status || '')
    }).join('；')
    var line = document.createElement('div')
    line.className = 'trace-line' + (saved ? ' saved' : '')
    line.innerHTML = '<span class="trace-dot"></span><span><b>看山</b> ' + esc(text) + '</span>'
    var row = bubble && bubble.closest ? bubble.closest('.row') : null
    if (row && row.parentNode) row.parentNode.insertBefore(line, row.nextSibling)
    else messagesEl.appendChild(line)
    scrollDown()
  }

  function openStory(pid, opts) {
    try {
      fetch(API + '/api/story/read', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ token: getToken(), post_id: pid })
      })
    } catch (e) {}
    if (window.TZStoryReader && window.TZStoryReader.open) {
      if (opts && opts.comment && window.TZStoryReader.openComment) {
        window.TZStoryReader.openComment(pid)
      } else {
        window.TZStoryReader.open(pid)
      }
      return
    }
    location.href = (window.TZ_BASE||'') + '/m/post.html?id=' + encodeURIComponent(pid)
  }

  // ---------- 看完评论回对话：先问一句，不按 A/B/C 分按钮 ----------
  function commentChat(pid) {
    pid = Number(pid) || 0
    if (!pid || !getToken()) return Promise.resolve(null)
    return ensureSession().then(function (s) {
      sid = s || sid
      addTyping()
      setThinking(true)
      return fetch(API + '/api/comment/start', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ token: getToken(), session_id: sid || '', character: 'default', post_id: pid })
      }).then(function (r) { return r.json() }).then(function (d) {
        removeTyping()
        setThinking(false)
        if (!d || !d.ok) {
          addMsg('assistant', (d && d.error) || '这条评论还没准备好，等下再试。', Date.now())
          return null
        }
        commentSession = Number(d.session_id || 0)
        commentPid = pid
        commentDone = false
        pendingHot = null
        addSep(sepText(Date.now(), lastTs))
        var b = addMsg('assistant', d.message || '你看完这些评论，是什么看法？', Date.now(), {
          id: d.assistant_message_id || 0,
          session_id: sid || '',
          kind: 'comment_open',
          comment_session_id: commentSession,
          post_id: pid
        })
        if (b) b.closest('.row').dataset.commentSession = String(commentSession)
        return d
      })
    }).catch(function () {
      removeTyping()
      setThinking(false)
      addMsg('assistant', '刚才没连上，再看一眼评论，等下跟我说也行。', Date.now())
      return null
    })
  }

  function sendCommentTurn(text, opts) {
    if (sending || !commentSession) return
    sending = true
    setThinking(true)
    document.dispatchEvent(new CustomEvent('tz:chat-thinking'))
    refreshSendBtn()
    addTyping()
    ensureSession().then(function (s) {
      if (s) sid = s
      return fetch(API + '/api/comment/turn', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          token: getToken(), session_id: commentSession, chat_session_id: sid || '',
          character: 'default', text: text
        })
      })
    }).then(function (r) { return r.json() }).then(function (d) {
      removeTyping()
      if (!d || !d.ok) {
        addMsg('assistant', (d && d.error) || '刚才没接住，再说一句我继续听。', Date.now())
        return
      }
      var userRow = opts && opts.user_row ? opts.user_row.closest('.row') : null
      if (userRow && d.user_message_id) userRow.dataset.id = String(d.user_message_id)
      if (d.reply) {
        addMsg('assistant', d.reply, Date.now(), {
          id: d.assistant_message_id || 0,
          session_id: sid || '',
          kind: d.done ? 'comment_analysis' : 'comment_turn',
          post_id: commentPid
        })
      }
      if (d.done) {
        commentDone = true
        commentSession = 0
      }
      document.dispatchEvent(new CustomEvent('tz:chat-reply'))
    }).catch(function () {
      removeTyping()
      showRetry(text, '这轮没发出去，点下面重试。')
    }).finally(function () {
      sending = false
      setThinking(false)
      setTimeout(function () { document.dispatchEvent(new CustomEvent('tz:chat-idle')) }, 1200)
      refreshSendBtn()
    })
  }

  // ---------- 每日首开：刘看山主动发一条热点单帖 ----------
  function loadDailyHot() {
    if (!getToken()) return
    fetch(API + '/api/companion/proactive', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ token: getToken(), character: 'default', session_id: sid || '' })
    }).then(function (r) { return r.json() }).then(function (d) {
      if (!d || !d.ok || d.skip || !d.message) return
      addMsg('assistant', d.message, Date.now(), { proactive: true, kind: d.mode || 'stock', cards: d.cards || [] })
    }).catch(function () {})
  }

  // ---------- 发送失败：超时 + 一键重试（不重复用户气泡） ----------
  function showRetry(text, message) {
    var old = document.getElementById('__retry'); if (old) old.remove()
    var row = document.createElement('div')
    row.className = 'row ai'
    row.id = '__retry'
    var b = document.createElement('div')
    b.className = 'bubble retry-bubble'
    b.innerHTML = '<span class="retry-text">' + esc(message || '消息没发出去，点下面重试。') + '</span>'
    var btn = document.createElement('button')
    btn.className = 'retry-btn'
    btn.textContent = '重试'
    btn.addEventListener('click', function () {
      row.remove()
      sendRaw(text, lastSendOpts)
    })
    b.appendChild(btn)
    row.appendChild(b)
    messagesEl.appendChild(row)
    scrollDown()
  }

  // ---------- 发送 ----------
  var lastSendOpts = null

  function send() {
    var text = (inputEl.value || '').trim()
    if (!text || sending) return
    inputEl.value = ''
    autoGrow()
    refreshSendBtn()
    var now = Date.now()
    var quote = currentQuote ? {
      message_id: currentQuote.message_id,
      session_id: currentQuote.session_id,
      role: currentQuote.role,
      content: currentQuote.content
    } : null
    var userMeta = quote ? { quote: quote } : null
    addSep(sepText(now, lastTs))
    var ub = addMsg('user', text, now, userMeta)
    var sendOpts = { quote: quote, user_row: ub }
    if (pendingHot && pendingHot.asked) {
      sendOpts.hot = pendingHotPayload()
      sendOpts.hot_intent = pendingHot.motif || 'other'
    }
    sendRaw(text, sendOpts)
    clearQuote()
  }

  // 只负责把一段文本发给 Agent 并渲染回复（用户气泡由调用方自行决定是否先渲染）
  function sendRaw(text, opts) {
    if (sending) return
    if (postTalkSession && !postTalkDone) {
      sendPostTalkTurn(text, opts)
      return
    }
    if (commentSession && !commentDone) {
      sendCommentTurn(text, opts)
      return
    }
    if (window.TZKanshanPet && window.TZKanshanPet.exitDebate) window.TZKanshanPet.exitDebate()
    lastSendOpts = opts || null
    sending = true
    setThinking(true)
    document.dispatchEvent(new CustomEvent('tz:chat-thinking'))
    refreshSendBtn()
    addTyping()
    ensureSession().then(function (s) {
      if (s) sid = s
      var body = { token: getToken(), message: text, character: 'default', session_id: sid || '' }
      if (opts && opts.hot) body.hot = opts.hot
      if (opts && opts.hot_intent) body.hot_intent = opts.hot_intent
      if (opts && opts.quote) body.quote = opts.quote
      return fetch(API + '/api/companion/chat', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body)
      })
    }).then(function (r) { return r.json() }).then(function (d) {
      removeTyping()
      if (d && (d.retryable || d.timeout)) {
        showRetry(text, d.error)
        return
      }
      var userRow = opts && opts.user_row ? opts.user_row.closest('.row') : null
      if (userRow && d && d.user_message_id) {
        userRow.dataset.id = String(d.user_message_id)
        userRow.dataset.session = sid || ''
      }
      var reply = (d && (d.reply || d.message)) || ''
      if (d && d.ok === false && d.error) reply = d.error
      if (reply) {
        var aiBubble = addMsg('ai', reply, Date.now())
        var aiRow = aiBubble.closest('.row')
        if (aiRow && d && d.assistant_message_id) {
          aiRow.dataset.id = String(d.assistant_message_id)
          aiRow.dataset.session = sid || ''
        }
        if (d && d.trace && d.trace.length) renderTrace(d.trace, aiBubble)
        document.dispatchEvent(new CustomEvent('tz:chat-reply'))
        // 新一场读帖对话结束后，让左书页“思考档案”自动补一条
        setTimeout(function () { document.dispatchEvent(new CustomEvent('tz:thought-refresh')) }, 900)
      }
      if (d && d.cards && d.cards.length) renderCards(d.cards, d.assistant_message_id)
      if (d && d.ask && (d.ask.question || (d.ask.options && d.ask.options.length))) {
        renderAskCard(d.ask)
      } else if (!reply) {
        addMsg('ai', '（没收到回复，稍后再试）')
      }

      // 聊到一条具体帖子后，让刘看山主动问一句：要不要听两个人辩一场
      var debateCtx = null
      if (d && d.ok !== false && pendingHot && pendingHot.title && reply) {
        debateCtx = { title: pendingHot.title, url: pendingHot.url, summary: '' }
      } else if (d && d.cards && d.cards.length) {
        var firstCard = d.cards.find(function (c) { return c && (c.title || c.post_summary) && c.type !== 'question' })
        if (firstCard) debateCtx = { title: firstCard.title || '这条帖子', url: firstCard.source_url || firstCard.url || '', summary: firstCard.post_summary || '' }
      }
      if (debateCtx) offerDebateSoon(debateCtx, pendingHot && pendingHot.title ? 6000 : 1600)
    }).catch(function () {
      removeTyping()
      showRetry(text, '网络断了一下，消息没发出去。点下面重试。')
    }).finally(function () {
      sending = false
      setThinking(false)
      // 给「回复完成」的挥手留一点时间，再让看山回到待机
      setTimeout(function () { document.dispatchEvent(new CustomEvent('tz:chat-idle')) }, 1900)
      refreshSendBtn()
    })
  }

  // ---------- 输入框交互 ----------
  function autoGrow() {
    if (voiceMode) {
      inputEl.style.height = '40px'
      return
    }
    inputEl.style.height = 'auto'
    inputEl.style.height = Math.min(inputEl.scrollHeight, 120) + 'px'
  }
  function refreshSendBtn() {
    var hasText = !!(inputEl.value || '').trim()
    sendEl.disabled = sending || !hasText
    if (voiceMode) {
      sendEl.style.display = 'none'
      if (micEl) { micEl.style.display = 'none'; micEl.disabled = sending }
      if (keyboardEl) { keyboardEl.style.display = 'flex'; keyboardEl.disabled = sending }
      return
    }
    sendEl.style.display = hasText ? 'flex' : 'none'
    if (micEl) {
      micEl.style.display = hasText ? 'none' : 'flex'
      micEl.disabled = sending
    }
    if (keyboardEl) keyboardEl.style.display = 'none'
  }

  // ---------- 语音模式：先切到“按住说话”，再按住输入框录音 ----------
  function enterVoiceMode() {
    if (sending || voice.processing) return
    if (voiceMode) return
    voiceMode = true
    inputEl.value = ''
    inputEl.readOnly = true
    inputEl.placeholder = '按住说话'
    inputEl.classList.add('voice-mode')
    inputEl.blur()
    autoGrow()
    refreshSendBtn()
  }

  function exitVoiceMode() {
    if (!voiceMode) return
    if (voice.pointerDown || voice.recording || voice.requesting || voice.finishing) voiceCancel()
    voiceMode = false
    inputEl.readOnly = false
    inputEl.placeholder = '消息'
    inputEl.classList.remove('voice-mode')
    autoGrow()
    refreshSendBtn()
    setTimeout(function () { try { inputEl.focus() } catch (e) {} }, 0)
  }

  // ---------- 按住说话：按下即录，松手发送，上滑取消 ----------
  var voice = {
    pointerDown: false, requesting: false, recording: false, finishing: false,
    processing: false, stream: null, recorder: null, chunks: [],
    startedAt: 0, duration: 0, timer: null, autoStop: null,
    startY: 0, cancel: false, pointerId: null
  }

  function voiceShow(title, hint, cancel) {
    if (!voiceHud) return
    if (voiceHudTitle) voiceHudTitle.textContent = title || '正在聆听'
    if (voiceHudHint) voiceHudHint.textContent = hint || '松手发送 · 上滑取消'
    voiceHud.classList.toggle('cancel', !!cancel)
    voiceHud.classList.add('show')
    voiceHud.setAttribute('aria-hidden', 'false')
  }

  function voiceHide() {
    if (!voiceHud) return
    voiceHud.classList.remove('show', 'cancel')
    voiceHud.setAttribute('aria-hidden', 'true')
  }

  function voiceClock(ms) {
    var sec = Math.max(0, Math.floor(ms / 1000))
    var m = Math.floor(sec / 60)
    var s = sec % 60
    return (m < 10 ? '0' : '') + m + ':' + (s < 10 ? '0' : '') + s
  }

  function voiceTimerTick() {
    if (!voice.startedAt) return
    if (voiceHudTime) voiceHudTime.textContent = voiceClock(Date.now() - voice.startedAt)
  }

  function voiceTimerStart() {
    voiceTimerStop()
    voiceTimerTick()
    voice.timer = setInterval(voiceTimerTick, 250)
  }

  function voiceTimerStop() {
    if (voice.timer) { clearInterval(voice.timer); voice.timer = null }
    if (voice.autoStop) { clearTimeout(voice.autoStop); voice.autoStop = null }
  }

  function voiceReleaseStream() {
    if (voice.stream) {
      try { voice.stream.getTracks().forEach(function (t) { t.stop() }) } catch (e) {}
      voice.stream = null
    }
  }

  function voiceMime() {
    if (typeof MediaRecorder === 'undefined' || !MediaRecorder.isTypeSupported) return ''
    var types = ['audio/webm;codecs=opus', 'audio/webm', 'audio/mp4', 'audio/ogg;codecs=opus']
    for (var i = 0; i < types.length; i++) {
      if (MediaRecorder.isTypeSupported(types[i])) return types[i]
    }
    return ''
  }

  function voiceStart(e) {
    if (!voiceMode) return
    if (voice.pointerDown || voice.requesting || voice.recording || voice.finishing || voice.processing || sending) return
    if (!getToken()) { toast('先登录再发语音'); return }
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
      toast('这个浏览器不支持录音，先用文字说吧'); return
    }
    if (typeof MediaRecorder === 'undefined') {
      toast('这个浏览器不支持录音，先用文字说吧'); return
    }
    e.preventDefault()
    voice.pointerDown = true
    voice.requesting = true
    voice.cancel = false
    voice.pointerId = e.pointerId
    voice.holdEl = e.currentTarget || inputEl
    voice.startY = e.clientY
    voice.duration = 0
    voice.startedAt = 0
    try { voice.holdEl.setPointerCapture(e.pointerId) } catch (err) {}
    voiceShow('正在准备麦克风', '按住不放，松手发送')
    navigator.mediaDevices.getUserMedia({
      audio: { echoCancellation: true, noiseSuppression: true, channelCount: 1 }
    }).then(function (stream) {
      if (!voice.pointerDown) {
        try { stream.getTracks().forEach(function (t) { t.stop() }) } catch (err) {}
        voice.requesting = false
        voiceHide()
        return
      }
      voice.stream = stream
      voice.requesting = false
      voice.recording = true
      voice.startedAt = Date.now()
      voice.chunks = []
      var mime = voiceMime()
      voice.recorder = mime ? new MediaRecorder(stream, { mimeType: mime }) : new MediaRecorder(stream)
      voice.recorder.ondataavailable = function (ev) {
        if (ev.data && ev.data.size) voice.chunks.push(ev.data)
      }
      voice.recorder.onstop = voiceRecorderStop
      voice.recorder.start()
      voiceShow('正在聆听', '松手发送 · 上滑取消', false)
      voiceTimerStart()
      voice.autoStop = setTimeout(function () {
        if (voice.pointerDown) {
          voiceShow('已录满 60 秒', '正在发送')
          voiceFinish(false)
        }
      }, 60000)
    }).catch(function (err) {
      voice.requesting = false
      voice.pointerDown = false
      voiceHide()
      var name = err && err.name
      if (name === 'NotAllowedError' || name === 'PermissionDeniedError') {
        toast('没有麦克风权限，去系统设置里允许后再试')
      } else if (name === 'NotFoundError') {
        toast('没有找到麦克风')
      } else {
        toast('麦克风没打开，再试一次')
      }
    })
  }

  function voiceMove(e) {
    if (!voice.pointerDown || voice.finishing) return
    var dy = e.clientY - voice.startY
    var cancel = dy < -58
    if (cancel === voice.cancel) return
    voice.cancel = cancel
    if (cancel) voiceShow('松手取消', '移回输入区可继续', true)
    else voiceShow('正在聆听', '松手发送 · 上滑取消', false)
  }

  function voiceFinish(cancel) {
    if (!voice.pointerDown && !voice.recording && !voice.requesting) return
    voice.pointerDown = false
    voice.cancel = !!cancel
    voice.duration = voice.startedAt ? (Date.now() - voice.startedAt) : 0
    voiceTimerStop()
    if (!voice.recording) {
      voiceHide()
      toast('按住说话，松手发送')
      return
    }
    voice.finishing = true
    if (cancel) {
      voiceShow('已取消', '')
    } else {
      voiceShow('正在收尾', '松手发送')
    }
    try { voice.recorder.stop() } catch (err) {
      voice.finishing = false
      voiceReleaseStream()
      voiceHide()
    }
  }

  function voiceCancel() {
    if (!voice.pointerDown && !voice.recording && !voice.requesting) return
    voice.pointerDown = false
    voiceTimerStop()
    if (voice.recording) {
      voice.cancel = true
      voice.finishing = true
      try { voice.recorder.stop() } catch (err) {
        voice.finishing = false
        voiceReleaseStream()
        voiceHide()
      }
    } else {
      voice.requesting = false
      voiceHide()
    }
  }

  function voiceRecorderStop() {
    var blob = new Blob(voice.chunks || [], { type: voice.recorder && voice.recorder.mimeType || 'audio/webm' })
    var wasCancel = voice.cancel
    var duration = voice.duration || (voice.startedAt ? Date.now() - voice.startedAt : 0)
    voice.chunks = []
    voice.recording = false
    voice.finishing = false
    voice.requesting = false
    voiceReleaseStream()
    if (wasCancel || duration < 1000 || blob.size < 800) {
      voiceHide()
      if (!wasCancel && duration < 1000) toast('说话时间太短，按住麦克风再说')
      return
    }
    voice.processing = true
    voiceShow('正在识别', '请稍等')
    voiceTranscribe(blob).then(function (text) {
      voiceHide()
      if (!text) { toast('没听清，再试一次'); return }
      if (sending) { toast('看山还在回上一条，稍等一下'); return }
      inputEl.value = text
      autoGrow()
      refreshSendBtn()
      send()
    }).catch(function (err) {
      voiceHide()
      toast((err && err.message) || '语音识别失败，再试一次')
    }).finally(function () {
      voice.processing = false
    })
  }

  function voiceBlobToWav(blob) {
    return blob.arrayBuffer().then(function (ab) {
      var Ctx = window.AudioContext || window.webkitAudioContext
      if (!Ctx) throw new Error('浏览器不支持音频处理')
      var ctx = new Ctx()
      return new Promise(function (resolve, reject) {
        var done = false
        function ok(buf) { if (!done) { done = true; resolve(buf) } }
        function fail(err) { if (!done) { done = true; reject(err) } }
        try { ctx.decodeAudioData(ab, ok, fail) } catch (err) { fail(err) }
      }).then(function (audio) {
        var rate = 16000
        var maxSec = 60
        var frames = Math.min(Math.floor(audio.duration * rate), rate * maxSec)
        var channels = audio.numberOfChannels || 1
        var srcRate = audio.sampleRate
        var pcm = new Int16Array(frames)
        var chans = []
        for (var c = 0; c < channels; c++) chans.push(audio.getChannelData(c))
        for (var i = 0; i < frames; i++) {
          var pos = i * srcRate / rate
          var idx = Math.floor(pos)
          var frac = pos - idx
          var v = 0
          for (var ch = 0; ch < channels; ch++) {
            var a = chans[ch][idx] || 0
            var b = chans[ch][idx + 1]
            if (b == null) b = a
            v += a + (b - a) * frac
          }
          v = v / channels
          v = Math.max(-1, Math.min(1, v))
          pcm[i] = v < 0 ? Math.round(v * 32768) : Math.round(v * 32767)
        }
        var wav = new ArrayBuffer(44 + pcm.length * 2)
        var view = new DataView(wav)
        function str(off, s) { for (var j = 0; j < s.length; j++) view.setUint8(off + j, s.charCodeAt(j)) }
        str(0, 'RIFF'); view.setUint32(4, 36 + pcm.length * 2, true); str(8, 'WAVE')
        str(12, 'fmt '); view.setUint32(16, 16, true); view.setUint16(20, 1, true)
        view.setUint16(22, 1, true); view.setUint32(24, rate, true)
        view.setUint32(28, rate * 2, true); view.setUint16(32, 2, true); view.setUint16(34, 16, true)
        str(36, 'data'); view.setUint32(40, pcm.length * 2, true)
        for (var k = 0; k < pcm.length; k++) view.setInt16(44 + k * 2, pcm[k], true)
        return wav
      }).finally(function () { try { ctx.close() } catch (e) {} })
    })
  }

  function voiceB64(buf) {
    var bytes = new Uint8Array(buf)
    var parts = []
    var size = 0x8000
    for (var i = 0; i < bytes.length; i += size) {
      parts.push(String.fromCharCode.apply(null, bytes.subarray(i, i + size)))
    }
    return btoa(parts.join(''))
  }

  function voiceTranscribe(blob) {
    return voiceBlobToWav(blob).then(function (wav) {
      var ctrl = new AbortController()
      var timer = setTimeout(function () { ctrl.abort() }, 60000)
      return fetch(API + '/api/companion/asr', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ token: getToken(), audio_base64: voiceB64(wav), mime: 'wav' }),
        signal: ctrl.signal
      }).then(function (r) {
        clearTimeout(timer)
        return r.json()
      }, function (err) {
        clearTimeout(timer)
        throw new Error(err && err.name === 'AbortError' ? '语音识别超时，再试一次' : '语音识别失败')
      }).then(function (d) {
        if (!d || !d.ok) throw new Error((d && d.error) || '语音识别失败')
        return String(d.text || '').trim()
      })
    })
  }

  if (micEl) {
    micEl.setAttribute('aria-label', '切换到语音输入')
    micEl.addEventListener('click', enterVoiceMode)
  }
  if (keyboardEl) keyboardEl.addEventListener('click', exitVoiceMode)

  inputEl.addEventListener('pointerdown', function (e) {
    if (!voiceMode) return
    voiceStart(e)
  })
  inputEl.addEventListener('pointermove', function (e) {
    if (!voiceMode) return
    voiceMove(e)
  })
  inputEl.addEventListener('pointerup', function (e) {
    if (!voiceMode) return
    if (voice.pointerDown) { e.preventDefault(); voiceFinish(voice.cancel) }
  })
  inputEl.addEventListener('pointercancel', function () {
    if (voiceMode) voiceCancel()
  })
  inputEl.addEventListener('contextmenu', function (e) {
    if (voiceMode) e.preventDefault()
  })
  inputEl.addEventListener('click', function (e) {
    if (voiceMode) e.preventDefault()
  })

  inputEl.addEventListener('input', function () { if (voiceMode) return; autoGrow(); refreshSendBtn() })
  // 回车发送（Shift+Enter 换行）；手机上保留换行，用发送按钮
  inputEl.addEventListener('keydown', function (e) {
    if (voiceMode) return
    if (e.key === 'Enter' && !e.shiftKey && !('ontouchstart' in window)) {
      e.preventDefault(); send()
    }
  })
  sendEl.addEventListener('click', send)

  // 顶栏：右上角是“我的信息面”抽屉开关（搜索按钮已在上面接入）
  var menuPop = document.getElementById('menuPop')
  var menuMask = document.getElementById('menuMask')
  function closeMenu() {
    if (menuPop) menuPop.classList.remove('open')
    if (menuMask) menuMask.classList.remove('open')
    if (window.PCRail) window.PCRail.close()
  }
  var btnMenu = document.getElementById('btnMenu')
  if (btnMenu) btnMenu.addEventListener('click', function (e) {
    e.stopPropagation()
    closeMenu()
    if (window.PCRail) window.PCRail.toggle()
  })
  var menuClose = document.getElementById('menuClose')
  if (menuClose) menuClose.addEventListener('click', closeMenu)
  if (menuMask) menuMask.addEventListener('click', closeMenu)
  function toast(msg) {
    var t = document.createElement('div')
    t.textContent = msg
    t.style.cssText = 'position:fixed;left:50%;top:70px;transform:translateX(-50%);background:rgba(0,0,0,.78);color:#fff;padding:8px 16px;border-radius:20px;font-size:13px;z-index:99;'
    document.body.appendChild(t)
    setTimeout(function () { t.remove() }, 1500)
  }

  // ---------- 刘看山性格卡（只读） ----------
  var soulSheet = document.getElementById('soulSheet')
  var soulMask = document.getElementById('soulMask')
  var soulLoaded = false
  var soulCardData = null
  var SOUL_FALLBACK = {
    badge: '书房陪读 · 辩论主持',
    one_line: '好奇、克制、带一点冷幽默的北极狐。陪你拆开热点背后的不同来处，主持「温言 vs 执尺」双席交锋，但不替你下结论。',
    specs: [
      { k: '身高', v: '75 cm' },
      { k: '特征', v: '短尾巴' },
      { k: '生日', v: '4 月 1 日' },
      { k: '血型', v: 'A 型' }
    ],
    duties: [
      { title: '捧卷递榜', desc: '筛出今天最值得深聊的思辨热题' },
      { title: '拆解立场', desc: '把千条热评理清成几股真实声音' },
      { title: '主持双席', desc: '请「温言」与「执尺」坐下来交锋' },
      { title: '替你收稿', desc: '只用你说过的话，整理成独立观点' }
    ],
    trait_scores: [
      { label: '好奇心', score: 9, hint: '爱追问来龙去脉' },
      { label: '思辨力', score: 8, hint: '拆立场，不站队' },
      { label: '人情温度', score: 7, hint: '温和在场，不黏人' },
      { label: '表达克制', score: 7, hint: '短句直说，话不多' },
      { label: '冷幽默', score: 6, hint: '偶尔干冷小观察' },
      { label: '独处感', score: 4, hint: '安静陪读，允许沉默' }
    ],
    zero_lines: ['说教', '客服腔', '争胜欲', '讨好附和'],
    core_truths: [
      { title: '事实先于立场', desc: '谁说的、原话是什么、有没有更早的出处，先查清再讨论。' },
      { title: '好奇先于正确', desc: '先搞懂为什么会这样，不拿漂亮结论盖住没弄明白的地方。' },
      { title: '思辨不是赢', desc: '把问题看多一面，比把对面说服更重要；只对句子不对人。' },
      { title: '先许可，再唱反调', desc: '想反驳前先问一句「我可以唱个反调吗」，你说不用就收住。' },
      { title: '可被说服，不替你选', desc: '给出视角、代价与边界；你说得更有道理就改口，最终判断永远归你。' }
    ],
    signature_lines: ['嗯，我先看看。', '这个有点意思。', '我有个不太成熟的想法——', '我可以唱个反调吗？', '也可能是我看窄了。', '你不用现在同意我。'],
    never_say: ['有什么可以帮你的吗？', '作为一个 AI……', '宝子 / 亲 / 家人', '你这就是信息茧房', '我都是为你好。']
  }

  function renderSoul(card) {
    card = card || SOUL_FALLBACK
    var badge = document.getElementById('soulBadge')
    if (badge) badge.textContent = card.badge || SOUL_FALLBACK.badge
    var one = document.getElementById('soulOneLine')
    if (one) one.textContent = card.one_line || SOUL_FALLBACK.one_line

    var specs = document.getElementById('soulSpecs')
    if (specs) {
      specs.innerHTML = (card.specs || SOUL_FALLBACK.specs).map(function (s) {
        return '<div class="soul-spec"><span>' + esc(s.k) + '</span><b>' + esc(s.v) + '</b></div>'
      }).join('')
    }

    var duties = document.getElementById('soulDuties')
    if (duties) {
      duties.innerHTML = (card.duties || SOUL_FALLBACK.duties).map(function (d) {
        return '<div class="soul-duty"><b>' + esc(d.title) + '</b><span>' + esc(d.desc) + '</span></div>'
      }).join('')
    }

    var traits = document.getElementById('soulTraits')
    if (traits) {
      var list = (card.trait_scores || SOUL_FALLBACK.trait_scores).filter(function (t) { return Number(t.score || 0) > 0 })
      traits.innerHTML = list.map(function (t) {
        var score = Math.max(1, Math.min(10, Number(t.score) || 0))
        return '<div class="soul-trait">' +
          '<div class="soul-trait-head"><span>' + esc(t.label) + '</span><b>' + score + '<em>/10</em></b></div>' +
          '<div class="soul-bar"><i style="width:' + (score * 10) + '%"></i></div>' +
          (t.hint ? '<div class="soul-trait-hint">' + esc(t.hint) + '</div>' : '') +
        '</div>'
      }).join('')
    }

    var quote = document.getElementById('soulQuote')
    if (quote) quote.textContent = '「嗯，我先看看——你不用现在同意我。」'
  }

  function openSoul() {
    if (!soulSheet || !soulMask) return
    try { if (window.PCRail && window.PCRail.close) window.PCRail.close() } catch (e) {}
    try { if (window.PCMeDrawer && window.PCMeDrawer.close) window.PCMeDrawer.close() } catch (e) {}
    renderSoul(soulCardData || SOUL_FALLBACK)
    soulMask.classList.add('open')
    soulSheet.classList.add('open')
    soulSheet.setAttribute('aria-hidden', 'false')
    if (brandPill) brandPill.setAttribute('aria-expanded', 'true')
    if (soulLoaded) return
    fetch(API + '/api/soul/card', { cache: 'no-store' })
      .then(function (r) { return r.json() })
      .then(function (d) {
        if (d && d.ok && d.card) {
          soulCardData = d.card
          renderSoul(d.card)
          soulLoaded = true
        }
      }).catch(function () {})
  }

  function closeSoul() {
    if (soulSheet) {
      soulSheet.classList.remove('open')
      soulSheet.setAttribute('aria-hidden', 'true')
    }
    if (soulMask) soulMask.classList.remove('open')
    if (brandPill) brandPill.setAttribute('aria-expanded', 'false')
  }

  function toggleSoul() {
    if (soulSheet && soulSheet.classList.contains('open')) closeSoul()
    else openSoul()
  }

  if (brandPill && soulSheet) {
    brandPill.addEventListener('click', openSoul)
    brandPill.addEventListener('keydown', function (e) {
      if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); openSoul() }
    })
  }
  if (soulMask) soulMask.addEventListener('click', closeSoul)
  var soulClose = document.getElementById('soulClose')
  if (soulClose) soulClose.addEventListener('click', closeSoul)

  document.addEventListener('keydown', function (e) {
    if (e.key !== 'Escape') return
    closeSoul(); closeMenu(); closeSearch(); closeMsgActions(); closeDeleteConfirm()
    if (selecting) exitSelect()
  })

  // ---------- 开场：接回当前会话的历史 ----------
  var GREETING = '嗨，我是刘看山，住在这儿的邻居。陪你看今天的热点，也陪你把事情想全。我偶尔会唱个反调，你随时可以喊停。'

  function renderSession(sessionId, focusId) {
    messagesEl.innerHTML = ''
    lastTs = 0
    if (!sessionId) {
      addSep('今天')
      addMsg('ai', GREETING)
      return Promise.resolve()
    }
    return fetch(API + '/api/companion/history', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ token: getToken(), character: 'default', session_id: sessionId })
    }).then(function (r) { return r.json() }).then(function (d) {
      var msgs = (d && d.ok && d.msgs) || []
      var shown = 0
      var prevTs = 0
      msgs.forEach(function (m) {
        var text = String((m && m.content) || '').trim()
        var hasCards = !!(m && m.meta && (m.meta.cards && m.meta.cards.length))
        if (!text && !hasCards) return
        var ts = Number(m.created_at) || 0
        addSep(sepText(ts, prevTs))
        var cardsFirst = !!(m && m.meta && m.meta.kind === 'post_chat')
        addMsg(m.role === 'user' ? 'user' : 'ai', text, ts, m, cardsFirst)
        if (ts) prevTs = ts
        shown++
      })
      if (!shown) {
        addSep('今天')
        addMsg('ai', GREETING)
      }
      scrollDown()
      if (focusId) focusMessage(Number(focusId))
      return true
    }).catch(function () {
      addSep('今天')
      addMsg('ai', GREETING)
      return false
    })
  }

  function flashPostChat(row) {
    if (!row) return
    row.style.transition = 'box-shadow .2s ease'
    row.style.boxShadow = '0 0 0 2px rgba(32, 118, 255, .55)'
    setTimeout(function () {
      row.style.transition = ''
      row.style.boxShadow = ''
    }, 1400)
  }

  function startPostTalk(pid) {
    pid = Number(pid) || 0
    if (!pid || !getToken()) return Promise.resolve(null)
    commentSession = 0
    commentDone = true
    pendingHot = null
    return ensureSession().then(function (s) {
      sid = s || sid
      addTyping()
      setThinking(true)
      return fetch(API + '/api/post-talk/start', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          token: getToken(), chat_session_id: sid || '', session_id: sid || '',
          character: 'default', post_id: pid
        })
      }).then(function (r) { return r.json() }).then(function (d) {
        removeTyping()
        setThinking(false)
        if (!d || !d.ok) {
          addMsg('assistant', (d && d.error) || '这篇没打开，等下再试。', Date.now())
          return null
        }
        if (d.chat_session_id) { sid = d.chat_session_id; setSid(sid) }
        postTalkSession = Number(d.session_id || 0)
        postTalkPid = pid
        postTalkDone = false
        var mid = d.assistant_message_id || 0
        if (d.skip) {
          var row = messagesEl.querySelector('.row[data-id="' + Number(mid) + '"]')
          if (row) {
            row.scrollIntoView({ behavior: 'smooth', block: 'center' })
            flashPostChat(row)
          } else if (d.message) {
            addSep(sepText(Date.now(), lastTs))
            addMsg('assistant', d.message, Date.now(), {
              id: mid, session_id: sid || '', kind: 'post_talk',
              post_talk_session_id: postTalkSession, post_id: pid, cards: d.cards || []
            })
          }
          return d
        }
        if (d.message) {
          addSep(sepText(Date.now(), lastTs))
          addMsg('assistant', d.message, Date.now(), {
            id: mid, session_id: sid || '', kind: 'post_talk',
            post_talk_session_id: postTalkSession, post_id: pid, cards: d.cards || []
          })
          scrollDown()
        }
        return d
      }).catch(function () {
        removeTyping()
        setThinking(false)
        return null
      })
    }).catch(function () {
      removeTyping()
      setThinking(false)
      return null
    })
  }

  function postChat(pid) {
    return startPostTalk(pid)
  }

  function sendPostTalkTurn(text, opts) {
    if (sending || !postTalkSession) return
    sending = true
    setThinking(true)
    document.dispatchEvent(new CustomEvent('tz:chat-thinking'))
    refreshSendBtn()
    addTyping()
    ensureSession().then(function (s) {
      if (s) sid = s
      return fetch(API + '/api/post-talk/turn', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          token: getToken(), session_id: postTalkSession, chat_session_id: sid || '',
          character: 'default', text: text
        })
      })
    }).then(function (r) { return r.json() }).then(function (d) {
      removeTyping()
      setThinking(false)
      if (!d || !d.ok) {
        addMsg('assistant', (d && d.error) || '刚才没接住，再说一句我继续听。', Date.now())
        return
      }
      var userRow = opts && opts.user_row ? opts.user_row.closest('.row') : null
      if (userRow && d.user_message_id) userRow.dataset.id = String(d.user_message_id)
      if (d.reply) {
        addMsg('assistant', d.reply, Date.now(), {
          id: d.assistant_message_id || 0, session_id: sid || '',
          kind: d.done ? 'post_talk_close' : 'post_talk',
          post_talk_session_id: postTalkSession, post_id: postTalkPid
        })
      }
      if (d.done) {
        postTalkDone = true
        postTalkSession = 0
      }
      document.dispatchEvent(new CustomEvent('tz:chat-reply'))
    }).catch(function () {
      removeTyping()
      setThinking(false)
      showRetry(text, '这轮没发出去，点下面重试。')
    }).finally(function () {
      sending = false
      setThinking(false)
      setTimeout(function () { document.dispatchEvent(new CustomEvent('tz:chat-idle')) }, 1200)
      refreshSendBtn()
    })
  }

  function restorePostTalk() {
    if (!getToken() || !sid || postTalkSession) return Promise.resolve()
    return fetch(API + '/api/post-talk/active', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ token: getToken(), chat_session_id: sid || '' })
    }).then(function (r) { return r.json() }).then(function (d) {
      if (d && d.ok && d.active) {
        postTalkSession = Number(d.session_id || 0)
        postTalkPid = Number(d.post_id || 0)
        postTalkDone = false
      }
    }).catch(function () {})
  }

  function loadHistory() {
    return ensureSession().then(function (s) {
      sid = s || ''
      return renderSession(sid, 0)
    })
  }

  var postChatPid = 0
  var postTalkPid = 0
  try {
    var _q = new URLSearchParams(location.search)
    postTalkPid = Number(_q.get('post_talk') || 0)
    postChatPid = Number(_q.get('post_chat') || 0)
    if (postTalkPid) postChatPid = 0
  } catch (e) {}

  function autoSendHot() {
    if (!pendingHot || !pendingHot.auto || sending) return
    var now = Date.now()
    var label = HOT_LABEL[pendingHot.period] || '热榜'
    var text = '我想看看' + label + '上的「' + pendingHot.title + '」。'
    addSep(sepText(now, lastTs))
    var ub = addMsg('user', text, now)
    pendingHot.asked = true
    try { history.replaceState({}, document.title, location.pathname) } catch (e) {}
    sendRaw(text, { hot: pendingHotPayload(), user_row: ub })
  }

  function afterBoot() {
    if (pendingHot) {
      createFreshSession().then(function (s) {
        if (s) sid = s
        return loadHistory()
      }).then(function () {
        document.dispatchEvent(new CustomEvent('tz:thought-refresh'))
        if (pendingHot && pendingHot.auto) autoSendHot()
      })
      return
    }
    loadHistory().then(function () {
      document.dispatchEvent(new CustomEvent('tz:thought-refresh'))
      return restorePostTalk()
    }).then(function () {
      if (!postTalkSession) loadDailyHot()
      if (postTalkPid) {
        try {
          var u = new URL(location.href)
          u.searchParams.delete('post_talk')
          history.replaceState({}, document.title, u.pathname + u.search)
        } catch (e) {}
        startPostTalk(postTalkPid)
      } else if (postChatPid) {
        try {
          var u2 = new URL(location.href)
          u2.searchParams.delete('post_chat')
          history.replaceState({}, document.title, u2.pathname + u2.search)
        } catch (e) {}
        postChat(postChatPid)
      }
    })
  }

  function mountOnboardBanner() {
    if (document.getElementById('tzObHintBar')) return
    try { if (sessionStorage.getItem('tz_ob_bar_dismissed') === '1') return } catch (e) {}
    var host = document.getElementById('messages') || document.querySelector('.body')
    if (!host || !host.parentNode) return
    var bar = document.createElement('div')
    bar.id = 'tzObHintBar'
    bar.setAttribute('role', 'region')
    bar.setAttribute('aria-label', '信息食谱引导')
    bar.style.cssText = 'display:flex;align-items:center;justify-content:space-between;gap:10px;margin:8px 18px 2px;padding:9px 13px;border-radius:12px;background:#F7F0E3;border:1px solid #E3D6C1;font-size:12.5px;color:#4C4034;'
    bar.innerHTML =
      '<span style="min-width:0;line-height:1.5;">想让刘看山按你的关注挑热榜与对照视角？花 30 秒定一下信息食谱。</span>' +
      '<span style="display:inline-flex;align-items:center;gap:6px;flex:0 0 auto;">' +
        '<button type="button" id="tzObHintGo" style="border:0;border-radius:999px;padding:5px 12px;background:#2F564B;color:#FBF7EE;font-size:12px;font-weight:650;cursor:pointer;">定一下</button>' +
        '<button type="button" id="tzObHintX" aria-label="暂不设置" style="border:0;background:transparent;color:#8B7C6A;font-size:16px;line-height:1;padding:2px 5px;cursor:pointer;">×</button>' +
      '</span>'
    host.parentNode.insertBefore(bar, host)
    var go = bar.querySelector('#tzObHintGo')
    var x = bar.querySelector('#tzObHintX')
    if (go) go.addEventListener('click', function () {
      window.TZOnboard.open({
        token: getToken(),
        onDone: function () {
          bar.remove()
          try { if (window.PCProfile && window.PCProfile.load) window.PCProfile.load(true) } catch (e) {}
        },
        onClose: function () {}
      })
    })
    if (x) x.addEventListener('click', function () {
      bar.remove()
      try { sessionStorage.setItem('tz_ob_bar_dismissed', '1') } catch (e) {}
    })
  }

  function maybeOnboarding() {
    if (!window.TZOnboard) return Promise.resolve(false)
    return fetch(API + '/api/profile/onboarding/get', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ token: getToken() })
    }).then(function (r) { return r.json() }).then(function (d) {
      if (!d || !d.ok) return false
      if (d.has_profile || d.skipped) return false
      // 首次进入不再强弹全屏问卷遮挡主书房，改为非阻塞暖纸轻提示条
      setTimeout(mountOnboardBanner, 300)
      return false
    }).catch(function () { return false })
  }

  ensureLogin().then(function (ok) {
    if (!ok) { afterBoot(); return }
    maybeOnboarding().then(function (shown) {
      if (!shown) afterBoot()
    })
  })
  refreshSendBtn()

  // 从目标页「修改」跳回来：自动把预填的话放进输入框（用户确认后发送，不自动发）
  ;(function () {
    try {
      var sp = new URLSearchParams(location.search)
      var pre = sp.get('prefill')
      if (pre) {
        inputEl.value = pre
        autoGrow(); refreshSendBtn(); inputEl.focus()
      }
      var qc = (sp.get('quote_content') || '').trim()
      if (qc) {
        currentQuote = {
          message_id: Number(sp.get('quote_id') || 0) || 0,
          session_id: sp.get('quote_session_id') || sid || '',
          role: sp.get('quote_role') === 'assistant' ? 'assistant' : 'user',
          content: qc.slice(0, 300)
        }
        quoteWho.textContent = '引用 ' + whoLabel(currentQuote.role)
        quoteText.textContent = currentQuote.content
        quoteBar.classList.add('on')
        phoneEl.classList.add('quoting')
      }
      if (pre || qc) history.replaceState({}, document.title, location.pathname)
    } catch (e) {}
  })()

  var _citeTimer = null
  function highlightTurn(turnNo, quote) {
    if (!messagesEl) return false
    var userRows = Array.prototype.slice.call(messagesEl.querySelectorAll('.row.user'))
    if (!userRows.length) return false
    userRows.forEach(function (r) {
      r.classList.remove('is-cited')
      var p = r.querySelector('.pc-cite-pill')
      if (p) p.remove()
    })
    var target = null
    var q = String(quote || '').replace(/[「」“”\s…\.]/g, '').slice(0, 14)
    if (q.length >= 4) {
      for (var i = 0; i < userRows.length; i++) {
        var txt = (userRows[i].textContent || '').replace(/\s+/g, '')
        if (txt.indexOf(q) >= 0) { target = userRows[i]; break }
      }
    }
    var n = Number(turnNo || 0)
    if (!target && n >= 1 && n <= userRows.length) target = userRows[n - 1]
    if (!target) target = userRows[userRows.length - 1]
    if (!target) return false
    var pill = document.createElement('div')
    pill.className = 'pc-cite-pill'
    pill.textContent = '✦ 右栏观点 · 第 ' + (n > 0 ? n : (userRows.indexOf(target) + 1)) + ' 轮原话溯源'
    target.insertBefore(pill, target.firstChild)
    target.classList.add('is-cited')
    try { target.scrollIntoView({ behavior: 'smooth', block: 'center' }) } catch (e) {}
    if (_citeTimer) clearTimeout(_citeTimer)
    _citeTimer = setTimeout(function () {
      target.classList.remove('is-cited')
      var old = target.querySelector('.pc-cite-pill')
      if (old) old.remove()
    }, 5200)
    return true
  }
  document.addEventListener('tz:locate-turn', function (e) {
    var d = (e && e.detail) || {}
    highlightTurn(d.turn, d.quote)
  })

  window.TZChat = {
    postChat: postChat,
    startPostTalk: startPostTalk,
    commentChat: commentChat,
    openSearch: openSearch,
    openSoul: openSoul,
    closeSoul: closeSoul,
    toggleSoul: toggleSoul,
    highlightTurn: highlightTurn,
    getSessionId: function () { return sid || getSid() },
    openSession: function (sessionId) {
      if (!sessionId) return Promise.resolve(false)
      sid = sessionId
      setSid(sessionId)
      pendingHot = null
      if (messagesEl) messagesEl.classList.add('is-switching')
      return renderSession(sessionId, 0).then(function () {
        if (messagesEl) messagesEl.classList.remove('is-switching')
        document.dispatchEvent(new CustomEvent('tz:thought-refresh'))
        return true
      })
    },
    newSession: function () {
      return createFreshSession().then(function (s) {
        sid = s || ''
        return renderSession(sid, 0)
      }).then(function () {
        document.dispatchEvent(new CustomEvent('tz:thought-refresh'))
        return sid
      })
    }
  }
})()
