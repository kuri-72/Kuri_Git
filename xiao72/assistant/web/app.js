(function () {
  'use strict';

  const $ = (id) => document.getElementById(id);
  const chatEl = $('chat');
  const emptyEl = $('empty');
  const jumpEl = $('jump');
  const toastEl = $('toast');
  const drawerEl = $('drawer');
  const scrimEl = $('scrim');
  const lvlFill = $('lvlFill');
  const statusText = $('statusText');

  const state = {
    settings: null,
    voices: [],
    tiers: [],
    outputs: [],
    hotkeyLabel: '↓ + →',
    currentState: 'idle',
    turns: new Map(),
    lastId: 0,
    follow: true,
    karaoke: null,
    asrReadyNotified: false,
    capture: { active: false, down: new Set(), codes: [], vks: [] },
  };

  // ------------------------------------------------------------ 基础工具
  function fmtPct(n) {
    n = Number(n) || 0;
    return (n >= 0 ? '+' : '') + n + '%';
  }

  let toastTimer = 0;
  function toast(text, level) {
    if (!text) return;
    toastEl.textContent = text;
    toastEl.className = 'toast show' + (level ? ' ' + level : '');
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => { toastEl.className = 'toast' + (level ? ' ' + level : ''); }, 2600);
  }

  function fillSelect(sel, items) {
    sel.innerHTML = '';
    for (const [value, label] of items) {
      const o = document.createElement('option');
      o.value = value;
      o.textContent = label;
      sel.appendChild(o);
    }
  }

  function isNearBottom() {
    return chatEl.scrollHeight - chatEl.scrollTop - chatEl.clientHeight < 48;
  }

  function scrollToBottom() {
    chatEl.scrollTop = chatEl.scrollHeight;
  }

  function maybeFollow() {
    if (state.follow) scrollToBottom();
    jumpEl.classList.toggle('show', !state.follow && state.turns.size > 0);
  }

  function updateEmpty() {
    emptyEl.classList.toggle('hide', state.turns.size > 0);
  }

  // ------------------------------------------------------------ 状态与设置
  const STATE_LABEL = {
    idle: () => '按住 ' + state.hotkeyLabel + ' 说话',
    listening: () => '正在听…',
    thinking: () => '思考中…',
    speaking: () => '播报中…',
  };

  function setState(v) {
    v = v || 'idle';
    state.currentState = v;
    document.body.dataset.state = v;
    statusText.textContent = (STATE_LABEL[v] || STATE_LABEL.idle)();
    if (v !== 'listening') {
      lvlFill.style.width = '0%';
    }
    if (v === 'listening' || v === 'thinking') {
      stopKaraoke();
    }
  }

  function applyFontTier(i, save) {
    if (!state.tiers.length) return;
    i = Math.max(0, Math.min(state.tiers.length - 1, Number(i) || 0));
    document.documentElement.style.setProperty('--fs', state.tiers[i] + 'px');
    if (state.settings) state.settings.font_tier = i;
    const sel = $('fontTier');
    if (sel && sel.options.length) sel.value = String(i);
    if (save) saveSettings({ font_tier: i });
  }

  function applyPayload(p) {
    if (!p || !p.settings) return;
    const s = p.settings;
    state.settings = s;
    state.voices = p.voices || [];
    state.tiers = p.font_tiers || [];
    state.outputs = p.outputs || [];
    state.hotkeyLabel = p.hotkey_label || '↓ + →';

    fillSelect($('voice'), state.voices.map((v) => [v.id, v.name]));
    fillSelect($('outputDevice'), [['', '跟随系统默认设备']].concat(
      state.outputs.map((d) => [d.name, d.name + (d.hostapi ? '  ·  ' + d.hostapi : '')])
    ));
    fillSelect($('fontTier'), state.tiers.map((px, i) => [String(i), px + ' px']));

    $('voice').value = s.tts_voice || '';
    $('outputDevice').value = s.output_device || '';
    $('fontTier').value = String(s.font_tier || 0);
    const alphaPct = Math.round((s.window_alpha == null ? 0.82 : Number(s.window_alpha)) * 100);
    $('alpha').value = alphaPct;
    $('alphaVal').textContent = alphaPct + '%';
    $('rate').value = s.tts_rate;
    $('rateVal').textContent = fmtPct(s.tts_rate);
    $('vol').value = s.tts_volume;
    $('volVal').textContent = fmtPct(s.tts_volume);
    $('ttsFallback').checked = !!s.tts_fallback;
    $('hotkeyLabel').textContent = state.hotkeyLabel;
    $('emptyHotkey').textContent = state.hotkeyLabel;
    applyFontTier(s.font_tier || 0, false);
    setState(state.currentState);
  }

  async function saveSettings(patch) {
    try {
      const r = await fetch('/api/settings', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(patch),
      });
      const p = await r.json();
      applyPayload(p);
    } catch (e) {
      toast('保存设置失败', 'error');
    }
  }

  // ------------------------------------------------------------ 对话渲染
  function ensureTurn(id, userText) {
    let t = state.turns.get(id);
    if (!t) {
      const wrap = document.createElement('div');
      wrap.className = 'turn';
      const q = document.createElement('div');
      q.className = 'q';
      const a = document.createElement('div');
      a.className = 'a';
      wrap.appendChild(q);
      wrap.appendChild(a);
      chatEl.appendChild(wrap);
      t = { id, q, a, chars: [], qEl: q, aEl: a, done: false };
      state.turns.set(id, t);
      if (id > state.lastId) state.lastId = id;
      updateEmpty();
    }
    if (userText) {
      t.q = userText;
      t.qEl.textContent = userText;
    }
    return t;
  }

  function appendChars(t, text) {
    if (!text) return;
    for (const ch of Array.from(text)) {
      if (ch === '\n') {
        const s = document.createElement('span');
        s.className = 'ch nl';
        t.aEl.appendChild(s);
        t.chars.push(s);
        t.aEl.appendChild(document.createElement('br'));
      } else {
        const s = document.createElement('span');
        s.className = 'ch';
        s.textContent = ch;
        t.aEl.appendChild(s);
        t.chars.push(s);
      }
    }
  }

  function renderHistory(turns) {
    for (const item of (turns || [])) {
      const t = ensureTurn(item.id, item.q);
      if (item.a) {
        t.a = item.a;
        appendChars(t, item.a);
      }
      t.done = !!item.done;
    }
    state.follow = true;
    maybeFollow();
  }

  function resetHistory() {
    state.turns.clear();
    state.lastId = 0;
    chatEl.innerHTML = '';
    stopKaraoke();
    updateEmpty();
    jumpEl.classList.remove('show');
  }

  // ------------------------------------------------------------ 逐字放大（卡拉OK式）
  function setScale(span, sc) {
    if (!span) return;
    if (sc > 1.0005) {
      span.style.transform = 'scale(' + sc.toFixed(4) + ')';
      span.style.zIndex = sc > 1.04 ? '2' : '';
      span.style.color = sc > 1.04 ? '#ffffff' : '';
    } else {
      span.style.transform = '';
      span.style.zIndex = '';
      span.style.color = '';
    }
  }

  function stopKaraoke() {
    const k = state.karaoke;
    if (!k) return;
    k.active = false;
    cancelAnimationFrame(k.raf);
    for (const sp of k.spans) setScale(sp, 1);
    state.karaoke = null;
  }

  function fillCharTimes(ts, te, n, dur) {
    const known = [];
    for (let i = 0; i < n; i++) if (ts[i] != null) known.push(i);
    if (!known.length) {
      for (let i = 0; i < n; i++) {
        ts[i] = (i * dur) / n;
        te[i] = ((i + 1) * dur) / n;
      }
      return;
    }
    const first = known[0];
    for (let i = 0; i < first; i++) {
      ts[i] = (ts[first] * i) / first;
      te[i] = (ts[first] * (i + 1)) / first;
    }
    for (let idx = 0; idx < known.length; idx++) {
      const a = known[idx];
      if (te[a] == null) te[a] = ts[a] + 30;
      if (idx + 1 < known.length) {
        const b = known[idx + 1];
        const gap = b - a - 1;
        if (gap > 0) {
          const span = Math.max(1, ts[b] - te[a]);
          for (let k = 1; k <= gap; k++) {
            ts[a + k] = te[a] + (span * (k - 1)) / gap;
            te[a + k] = te[a] + (span * k) / gap;
          }
        }
      }
    }
    const last = known[known.length - 1];
    const rest = n - 1 - last;
    if (rest > 0) {
      const start = te[last] != null ? te[last] : ts[last] + 30;
      const span = Math.max(1, dur - start);
      for (let k = 1; k <= rest; k++) {
        ts[last + k] = start + (span * (k - 1)) / rest;
        te[last + k] = start + (span * k) / rest;
      }
    }
  }

  function startKaraoke(ev) {
    const t = state.turns.get(ev.id);
    if (!t) return;
    stopKaraoke();
    const s = ev.s;
    const e = ev.e;
    const n = e - s;
    if (n <= 0 || !t.chars.length) return;
    const spans = t.chars.slice(s, e);
    if (spans.length !== n) return;

    const dur = Math.max(50, ev.dur || 1000);
    const ts = new Array(n).fill(null);
    const te = new Array(n).fill(null);
    if (ev.segments && ev.segments.length) {
      for (const seg of ev.segments) {
        const len = Math.max(1, seg.e - seg.s);
        for (let k = 0; k < len; k++) {
          const i = seg.s + k;
          if (i < 0 || i >= n) continue;
          ts[i] = seg.t + (k * seg.d) / len;
          te[i] = seg.t + ((k + 1) * seg.d) / len;
        }
      }
    }
    fillCharTimes(ts, te, n, dur);

    const tailEnd = new Array(n);
    for (let i = 0; i < n; i++) {
      const j = Math.min(n - 1, i + 5);
      let end = te[j] > te[i] ? te[j] : te[i] + 300;
      if (end <= te[i]) end = te[i] + 200;
      tailEnd[i] = end;
    }

    const k = {
      spans: spans,
      raf: 0,
      active: true,
      basePerf: performance.now() + Math.max(0, (ev.t0 - Date.now())),
    };
    state.karaoke = k;
    const endAt = dur + 1400;

    function frame() {
      if (!k.active) return;
      const elapsed = performance.now() - k.basePerf;
      for (let i = 0; i < n; i++) {
        let sc = 1;
        if (elapsed >= ts[i]) {
          if (elapsed < te[i]) {
            sc = 1.15;
          } else if (elapsed < tailEnd[i]) {
            sc = 1.15 - 0.15 * ((elapsed - te[i]) / Math.max(1, tailEnd[i] - te[i]));
          }
        }
        setScale(spans[i], sc);
      }
      if (elapsed < endAt) {
        k.raf = requestAnimationFrame(frame);
      } else {
        k.active = false;
        for (const sp of spans) setScale(sp, 1);
        if (state.karaoke === k) state.karaoke = null;
      }
    }
    k.raf = requestAnimationFrame(frame);
  }

  // ------------------------------------------------------------ 事件处理
  function onEvent(ev) {
    if (!ev || !ev.t) return;
    switch (ev.t) {
      case 'payload':
        applyPayload(ev.payload);
        break;
      case 'history':
        renderHistory(ev.turns);
        break;
      case 'state':
        setState(ev.v);
        break;
      case 'level':
        if (state.currentState === 'listening') {
          lvlFill.style.width = Math.max(0, Math.min(1, Number(ev.v) || 0)) * 100 + '%';
        }
        break;
      case 'user': {
        ensureTurn(ev.id, ev.text);
        state.follow = true;
        setState('thinking');
        maybeFollow();
        break;
      }
      case 'delta': {
        const t = state.turns.get(ev.id) || ensureTurn(ev.id, '');
        t.a += ev.text || '';
        appendChars(t, ev.text || '');
        maybeFollow();
        break;
      }
      case 'tts_start':
        startKaraoke(ev);
        break;
      case 'done': {
        const t = state.turns.get(ev.id);
        if (t) t.done = true;
        break;
      }
      case 'toast':
        toast(ev.text, ev.level);
        break;
      case 'reset':
        resetHistory();
        break;
      case 'ready':
        if (ev.asr && !state.asrReadyNotified) {
          state.asrReadyNotified = true;
          toast('语音识别已就绪', 'ok');
        }
        break;
      default:
        break;
    }
  }

  function connectSSE() {
    const es = new EventSource('/events');
    es.onmessage = (m) => {
      try {
        onEvent(JSON.parse(m.data));
      } catch (e) {
        // 忽略坏事件
      }
    };
  }

  // ------------------------------------------------------------ 设置界面
  $('gear').addEventListener('click', () => {
    drawerEl.classList.add('open');
    scrimEl.classList.add('show');
  });
  function closeDrawer() {
    drawerEl.classList.remove('open');
    scrimEl.classList.remove('show');
  }
  $('closeDrawer').addEventListener('click', closeDrawer);
  scrimEl.addEventListener('click', closeDrawer);

  $('voice').addEventListener('change', (e) => saveSettings({ tts_voice: e.target.value }));
  $('outputDevice').addEventListener('change', (e) => saveSettings({ output_device: e.target.value }));
  $('fontTier').addEventListener('change', (e) => applyFontTier(Number(e.target.value), true));
  $('ttsFallback').addEventListener('change', (e) => saveSettings({ tts_fallback: e.target.checked }));
  $('alpha').addEventListener('input', (e) => { $('alphaVal').textContent = e.target.value + '%'; });
  $('alpha').addEventListener('change', (e) => saveSettings({ window_alpha: Number(e.target.value) / 100 }));
  $('rate').addEventListener('input', (e) => { $('rateVal').textContent = fmtPct(e.target.value); });
  $('rate').addEventListener('change', (e) => saveSettings({ tts_rate: Number(e.target.value) }));
  $('vol').addEventListener('input', (e) => { $('volVal').textContent = fmtPct(e.target.value); });
  $('vol').addEventListener('change', (e) => saveSettings({ tts_volume: Number(e.target.value) }));

  $('fontDec').addEventListener('click', () => {
    applyFontTier(Number(state.settings && state.settings.font_tier || 0) - 1, true);
  });
  $('fontInc').addEventListener('click', () => {
    applyFontTier(Number(state.settings && state.settings.font_tier || 0) + 1, true);
  });
  $('closeBtn').addEventListener('click', () => {
    if (window.pywebview && window.pywebview.api) window.pywebview.api.close_app();
  });
  $('clearBtn').addEventListener('click', async () => {
    try {
      await fetch('/api/clear', { method: 'POST' });
      resetHistory();
      toast('已清空对话', 'ok');
    } catch (e) {
      toast('清空失败', 'error');
    }
  });

  // ------------------------------------------------------------ 热键捕获
  const CODE_NAMES = {
    ArrowDown: '↓', ArrowRight: '→', ArrowUp: '↑', ArrowLeft: '←',
    Space: 'Space', Enter: 'Enter', NumpadEnter: 'Enter', Tab: 'Tab',
    Escape: 'Esc', Backspace: 'Backspace', ControlLeft: 'Ctrl', ControlRight: 'Ctrl',
    AltLeft: 'Alt', AltRight: 'Alt', ShiftLeft: 'Shift', ShiftRight: 'Shift',
    Home: 'Home', End: 'End', PageUp: 'PgUp', PageDown: 'PgDn',
    Insert: 'Ins', Delete: 'Del',
  };
  const CODE_VK = {
    ArrowDown: 0x28, ArrowRight: 0x27, ArrowUp: 0x26, ArrowLeft: 0x25,
    Space: 0x20, Enter: 0x0D, NumpadEnter: 0x0D, Tab: 0x09,
    Escape: 0x1B, Backspace: 0x08, Home: 0x24, End: 0x23,
    PageUp: 0x21, PageDown: 0x22, Insert: 0x2D, Delete: 0x2E,
    ControlLeft: 0x11, ControlRight: 0x11,
    AltLeft: 0x12, AltRight: 0x12,
    ShiftLeft: 0x10, ShiftRight: 0x10,
  };
  for (let i = 0; i < 26; i++) {
    const ch = String.fromCharCode(65 + i);
    CODE_VK['Key' + ch] = 0x41 + i;
    CODE_NAMES['Key' + ch] = ch;
  }
  for (let i = 0; i < 10; i++) {
    CODE_VK['Digit' + i] = 0x30 + i;
    CODE_NAMES['Digit' + i] = String(i);
    CODE_VK['Numpad' + i] = 0x60 + i;
    CODE_NAMES['Numpad' + i] = 'Num' + i;
  }
  for (let i = 1; i <= 12; i++) {
    CODE_VK['F' + i] = 0x70 + i - 1;
    CODE_NAMES['F' + i] = 'F' + i;
  }

  function codeToVk(code) {
    return CODE_VK[code] || 0;
  }
  function codeName(code) {
    return CODE_NAMES[code] || code;
  }

  function updateCaptureUI() {
    const btn = $('hotkeyBtn');
    if (!state.capture.active) {
      btn.textContent = '重新设置';
      btn.classList.remove('capturing');
      return;
    }
    btn.textContent = state.capture.codes.length
      ? state.capture.codes.map(codeName).join(' + ')
      : '请按下组合键…';
    btn.classList.add('capturing');
  }

  $('hotkeyBtn').addEventListener('click', () => {
    if (state.capture.active) {
      state.capture.active = false;
      state.capture.down.clear();
      state.capture.codes = [];
      state.capture.vks = [];
      updateCaptureUI();
      return;
    }
    state.capture.active = true;
    state.capture.down.clear();
    state.capture.codes = [];
    state.capture.vks = [];
    updateCaptureUI();
  });

  function isTypeTarget(target) {
    if (!target) return false;
    const tag = (target.tagName || '').toUpperCase();
    return tag === 'INPUT' || tag === 'SELECT' || tag === 'TEXTAREA' || target.isContentEditable;
  }

  document.addEventListener('keydown', (e) => {
    if (state.capture.active) {
      e.preventDefault();
      e.stopPropagation();
      if (e.code === 'Escape' && state.capture.down.size === 0) {
        state.capture.active = false;
        state.capture.codes = [];
        state.capture.vks = [];
        updateCaptureUI();
        return;
      }
      if (!state.capture.down.has(e.code)) {
        state.capture.down.add(e.code);
        const vk = codeToVk(e.code);
        if (vk && !state.capture.vks.includes(vk)) {
          state.capture.vks.push(vk);
          state.capture.codes.push(e.code);
        }
      }
      updateCaptureUI();
      return;
    }
    if (isTypeTarget(e.target)) return;
    const vk = codeToVk(e.code);
    const combo = (state.settings && state.settings.hotkey) || [];
    if (vk && combo.includes(vk)) e.preventDefault();
  });

  document.addEventListener('keyup', (e) => {
    if (!state.capture.active) return;
    e.preventDefault();
    state.capture.down.delete(e.code);
    if (state.capture.down.size === 0 && state.capture.vks.length > 0) {
      const vks = state.capture.vks.slice(0, 4);
      state.capture.active = false;
      state.capture.down.clear();
      updateCaptureUI();
      saveSettings({ hotkey: vks });
      toast('热键已更新', 'ok');
    }
  });

  // ------------------------------------------------------------ 滚动 / 窗口操作
  chatEl.addEventListener('scroll', () => {
    state.follow = isNearBottom();
    jumpEl.classList.toggle('show', !state.follow && state.turns.size > 0);
  });
  jumpEl.addEventListener('click', () => {
    state.follow = true;
    scrollToBottom();
    jumpEl.classList.remove('show');
  });

  let savePending = false;
  document.querySelectorAll('.pywebview-drag-region').forEach((n) => {
    n.addEventListener('mousedown', (e) => {
      if (e.button !== 0) return;
      savePending = true;
      if (window.pywebview && window.pywebview.api) {
        window.pywebview.api.start_drag();
      }
    });
  });
  document.querySelectorAll('.rz').forEach((h) => {
    h.addEventListener('mousedown', (e) => {
      e.preventDefault();
      savePending = true;
      if (window.pywebview && window.pywebview.api) {
        window.pywebview.api.start_resize(h.dataset.edge);
      }
    });
  });
  window.addEventListener('mouseup', () => {
    if (savePending && window.pywebview && window.pywebview.api) {
      savePending = false;
      window.pywebview.api.save_window();
    }
  });

  connectSSE();
})();
