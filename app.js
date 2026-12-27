/* AI 圈每周十件大事 · 纯静态渲染真实快照 */
(function () {
  'use strict';

  var qs = new URLSearchParams(location.search);
  var hash = new URLSearchParams((location.hash || '').replace(/^#/, ''));
  function param(k) {
    var v = qs.get(k);
    return v !== null && v !== '' ? v : hash.get(k);
  }

  var SELFTEST = qs.get('selftest') === '1';
  var st = { errors: [], fetchFails: [], consoleErrors: [] };
  if (SELFTEST) {
    addEventListener('error', function (e) { st.errors.push('window: ' + e.message); });
    addEventListener('unhandledrejection', function (e) { st.errors.push('rejection: ' + e.reason); });
    var _err = console.error.bind(console);
    console.error = function () {
      var a = [].slice.call(arguments);
      st.consoleErrors.push(a.map(function (x) { return String(x); }).join(' ').slice(0, 200));
      _err.apply(console, a);
    };
  }

  var esc = function (s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  };
  var pad2 = function (n) { return String(n).padStart(2, '0'); };
  var mmdd = function (d) { return d ? d.slice(5) : '--'; };

  function fetchJSON(p) {
    return fetch(p, { cache: 'no-store' }).then(function (r) {
      if (!r.ok) throw new Error(p + ' → HTTP ' + r.status);
      return r.json();
    }).catch(function (e) {
      st.fetchFails.push(String(e.message || e));
      throw e;
    });
  }

  /* ---------- 主题 ---------- */
  function effectiveTheme() {
    var t = document.documentElement.getAttribute('data-theme');
    if (t) return t;
    return (window.matchMedia && matchMedia('(prefers-color-scheme: dark)').matches) ? 'dark' : 'light';
  }
  function updateThemeUI() {
    var eff = effectiveTheme();
    var icon = document.getElementById('themeIcon');
    if (icon) icon.className = 'theme-icon ' + (eff === 'dark' ? 'icon-sun' : 'icon-moon');
    var btn = document.getElementById('themeBtn');
    if (btn) {
      btn.setAttribute('aria-label', eff === 'dark' ? '切换到浅色' : '切换到深色');
      btn.title = '切换主题（双击恢复跟随系统）';
    }
  }
  var explicitTheme = function () { return document.documentElement.getAttribute('data-theme'); };
  var themeTimer = null;
  function toggleTheme() {
    var eff = effectiveTheme();
    document.documentElement.setAttribute('data-theme', eff === 'dark' ? 'light' : 'dark');
    if (!param('theme')) {
      try { localStorage.setItem('aiweekly-theme', eff === 'dark' ? 'light' : 'dark'); } catch (e) {}
    }
    updateThemeUI();
  }
  function resetTheme() {
    document.documentElement.removeAttribute('data-theme');
    try { localStorage.removeItem('aiweekly-theme'); } catch (e) {}
    updateThemeUI();
  }
  function bindTheme() {
    var btn = document.getElementById('themeBtn');
    if (!btn) return;
    btn.addEventListener('click', function () {
      if (themeTimer) { clearTimeout(themeTimer); themeTimer = null; resetTheme(); return; }
      toggleTheme();
      themeTimer = setTimeout(function () { themeTimer = null; }, 320);
    });
    if (window.matchMedia) {
      matchMedia('(prefers-color-scheme: dark)').addEventListener('change', function () {
        if (!explicitTheme()) updateThemeUI();
      });
    }
    updateThemeUI();
  }

  /* ---------- 周号工具 ---------- */
  function decWeek(w) { /* '2026-W52' → '2026-W51' */
    var m = /^(\d{4})-W(\d{2})$/.exec(w || '');
    if (!m) return null;
    var d = new Date(Date.UTC(+m[1], 0, 4)); /* ISO 第 1 周含 1/4 */
    var day = d.getUTCDay() || 7;
    d.setUTCDate(d.getUTCDate() - day + 1 + (parseInt(m[2], 10) - 1) * 7 - 7);
    var iso = d.getUTCFullYear() + '-W' + pad2((function () {
      var t = new Date(Date.UTC(d.getUTCFullYear(), 0, 4));
      var td = t.getUTCDay() || 7;
      t.setUTCDate(t.getUTCDate() - td + 1);
      return Math.ceil(((d - t) / 86400000 + 1) / 7);
    })());
    return iso;
  }
  function expiryDays(snap) {
    var ex = snap && snap.expires_at;
    if (!ex) return 0;
    var d = new Date(ex + 'T00:00:00');
    var now = new Date();
    var today = new Date(now.getFullYear(), now.getMonth(), now.getDate());
    return Math.max(0, Math.round((today - d) / 86400000));
  }

  /* ---------- 渲染小件 ---------- */
  function typeBadge(t) {
    if (t === '传闻') return '<span class="badge rum">传闻</span>';
    if (t === '预测') return '<span class="badge prd">预测</span>';
    return '<span class="badge hap">已发生</span>';
  }
  function deltaChip(it) {
    var d = it.delta || {};
    if (d.dir === 'new') return '<span class="wow new">新进</span>';
    if (d.dir === 'up' && d.prev_rank != null) return '<span class="wow up">↑' + (d.prev_rank - it.rank) + '</span>';
    if (d.dir === 'down' && d.prev_rank != null) return '<span class="wow down">↓' + (it.rank - d.prev_rank) + '</span>';
    if (d.dir === 'flat') return '<span class="wow flat">持平</span>';
    return '';
  }
  function domChip(d) {
    var txt = d.count > 1 ? esc(d.domain) + ' ×' + d.count : esc(d.domain);
    var safe = /^[a-z0-9.-]+$/i.test(d.domain);
    if (safe) return '<a class="dom" href="https://' + esc(d.domain) + '" target="_blank" rel="noopener">' + txt + '</a>';
    return '<span class="dom">' + txt + '</span>';
  }

  /* ---------- 二维前沿索引图 ---------- */
  function fmapSVG(items) {
    var X0 = 26, X1 = 330, Y = { 5: 8, 4: 30, 3: 52 };
    function x(h) { return X0 + (Math.min(100, Math.max(0, h)) / 100) * (X1 - X0); }
    function y(m) { return Y[m] || 52; }
    var front = [];
    items.forEach(function (a, i) {
      var dom = items.some(function (b, j) {
        return j !== i && b.heat >= a.heat && b.major >= a.major &&
          (b.heat > a.heat || b.major > a.major);
      });
      if (!dom) front.push(i);
    });
    front.sort(function (a, b) { return items[a].heat - items[b].heat; });
    var poly = front.map(function (i) {
      return x(items[i].heat).toFixed(1) + ',' + y(items[i].major);
    }).join(' ');
    var dots = items.map(function (it) {
      return '<circle class="dot' + (it.rank === 1 ? ' hot' : '') + '" data-jump="' + esc(it.event_id) +
        '" cx="' + x(it.heat).toFixed(1) + '" cy="' + y(it.major) + '" r="8"></circle>';
    }).join('');
    var labels = items.map(function (it) {
      return '<text class="rk' + (it.rank === 1 ? ' hot' : '') + '" data-rk="' + esc(it.event_id) +
        '" x="' + x(it.heat).toFixed(1) + '" y="' + (y(it.major) + 4.5).toFixed(1) +
        '" text-anchor="middle">' + it.rank + '</text>';
    }).join('');
    return '<svg viewBox="0 0 343 84" aria-label="二维前沿索引图">' +
      '<g class="grid"><line x1="26" y1="8" x2="330" y2="8"/><line x1="26" y1="30" x2="330" y2="30"/><line x1="26" y1="52" x2="330" y2="52"/></g>' +
      '<text class="tick" x="4" y="12">5</text><text class="tick" x="4" y="34">4</text><text class="tick" x="4" y="56">3</text>' +
      '<text class="tick" x="22" y="76">0</text><text class="tick" x="174" y="76">50</text><text class="tick" x="322" y="76">100</text>' +
      (poly ? '<polyline class="fline" points="' + poly + '"/>' : '') +
      '<g>' + dots + '</g><g>' + labels + '</g></svg>';
  }

  /* ---------- 条目 ---------- */
  function itemHTML(it, L, prevMap) {
    var isA = L === 'A';
    var sub = (it.title_zh && it.title_zh !== it.title) ? it.title_zh : '';
    var cnLine = isA && sub ? '<div class="cn">' + esc(sub) + '</div>' : '';
    var whyLine = it.why ? '<div class="why"><i>为什么热</i>' + esc(it.why) + '</div>' : '';
    var clu = it.cluster_size > 1 ? '<span class="clu">同话题 ×' + it.cluster_size + '</span>' : '';
    var heatPct = Math.min(100, Math.max(0, it.heat || 0)).toFixed(0);
    return '<li class="item' + (it.cluster_size > 1 ? ' cluster' : '') + '" data-event="' + esc(it.event_id) + '">' +
      '<div class="row">' +
      '<span class="rank">' + it.rank + '</span>' +
      '<div class="body">' +
      '<button class="rowbtn" type="button" aria-expanded="false">' +
      '<span class="trow"><span class="tt">' +
      '<span class="title">' + esc(it.title) + '</span>' + cnLine +
      '</span><span class="chev"></span></span>' +
      whyLine +
      '<span class="meta">' + typeBadge(it.type) +
      '<span class="tier">重大<b>' + it.major + '</b></span>' +
      '<span class="heat">热度<b>' + (it.heat == null ? '—' : it.heat) + '</b><span class="hbar"><i style="width:' + heatPct + '%"></i></span></span>' +
      deltaChip(it) + clu +
      '</span></button>' +
      detailHTML(it, L, prevMap) +
      '</div></div></li>';
  }

  function detailHTML(it, L, prevMap) {
    var reason = it.major_reason || it.why || '';
    var doms = (it.sources || []).map(domChip).join('');
    var lastwk;
    var prevIt = prevMap ? prevMap[it.event_id] : null;
    if (prevIt) {
      var dir = prevIt.rank > it.rank ? '<span class="wow up">↑' + (prevIt.rank - it.rank) + '</span>'
        : prevIt.rank < it.rank ? '<span class="wow down">↓' + (it.rank - prevIt.rank) + '</span>'
        : '<span class="wow flat">持平</span>';
      lastwk = '<div class="dline lastwk">上周：第 ' + prevIt.rank + ' 位 · 热度 ' + prevIt.heat + dir + '</div>';
    } else {
      var d = it.delta || {};
      lastwk = '<div class="dline lastwk">' +
        (d.dir === 'new' ? '上周：未入榜 · 本周新进'
          : d.prev_rank != null ? '上周：第 ' + d.prev_rank + ' 位'
          : '上周：无记录') + '</div>';
    }
    var cross = it.other_board_rank != null
      ? '<div class="dline topic">同话题：<a href="javascript:void 0" data-cross="' + esc(it.event_id) + '">榜 ' +
        (L === 'A' ? 'B' : 'A') + ' #' + it.other_board_rank + '</a></div>'
      : '';
    var off = it.has_official ? '<span class="official">官方确认</span>' : '';
    var pub = it.published_at ? it.published_at.slice(5, 16) : '';
    return '<div class="detail">' +
      (reason ? '<div class="whyfull"><i>定档理由</i>' + esc(reason) + '</div>' : '') +
      (doms ? '<div class="dline"><span class="dlabel">来源（' + (it.sources || []).length + ' 个域名）</span>' + doms + '</div>' : '') +
      lastwk + cross +
      (off || pub ? '<div class="dline extra">' + off + (pub ? '<span>发布于 ' + esc(pub) + '</span>' : '') + '</div>' : '') +
      '<button class="collapse" type="button">收起详情</button>' +
      '</div>';
  }

  /* ---------- 整页 ---------- */
  function boardHTML(snap, L, prevMap) {
    var b = snap.boards[L];
    var items = b.items || [];
    var ol = items.map(function (it) { return itemHTML(it, L, prevMap); }).join('');
    return '<section id="board' + L + '">' +
      '<div class="board-head">' +
      '<div class="method">' + esc(b.basis) + '</div>' +
      '<div class="fmap"><div class="fmap-title">二维前沿 · 横轴热度 · 纵轴重大 · 点即名次</div>' +
      fmapSVG(items) + '</div></div>' +
      '<ol>' + ol + '</ol>' +
      '<footer>真实数据 · 窗口滚动 7 天 · <span class="amber">超过 14 天视为过期</span></footer>' +
      '</section>';
  }

  function sheetHTML(snap, prev, prevWeek) {
    var head = '<div class="sheet-h"><h2>与上周对比 <span class="sub">' +
      (prevWeek ? esc(prevWeek) + ' → ' + esc(snap.week) : esc(snap.week)) +
      '</span></h2><button id="closeDiff" type="button">关闭</button></div>';
    if (!prev) {
      return '<div id="sheet" hidden><div class="sheet-in">' + head +
        '<div class="sheet-empty">' + (snap.has_previous ? '缺少上一周快照，无法对比' : '首周 · 无对比') + '</div></div></div>';
    }
    var secs = { '新进': [], '上升': [], '下降': [], '掉出': [] };
    ['A', 'B'].forEach(function (L) {
      var cur = (snap.boards[L].items || []);
      var pre = ((prev.boards[L] || {}).items || []);
      var preById = {};
      pre.forEach(function (i) { preById[i.event_id] = i; });
      var curIds = {};
      cur.forEach(function (i) { curIds[i.event_id] = 1; });
      var tag = '<span class="btag">榜' + L + '</span>';
      cur.forEach(function (it) {
        var p = preById[it.event_id];
        if (!p) secs['新进'].push({ t: it.title, m: tag + '本周 #' + it.rank + ' · 热度 ' + it.heat });
        else if (p.rank > it.rank) secs['上升'].push({ t: it.title, m: tag + '#' + p.rank + ' → #' + it.rank + ' <span class="dtag up">↑' + (p.rank - it.rank) + '</span>' });
        else if (p.rank < it.rank) secs['下降'].push({ t: it.title, m: tag + '#' + p.rank + ' → #' + it.rank + ' <span class="dtag down">↓' + (it.rank - p.rank) + '</span>' });
      });
      pre.forEach(function (p) {
        if (!curIds[p.event_id]) secs['掉出'].push({ t: p.title, m: tag + '上周 #' + p.rank + ' · 本周未进前十' });
      });
    });
    var order = [['新进', 'c-up'], ['上升', 'c-up'], ['下降', 'c-down'], ['掉出', 'c-off']];
    var sum = order.map(function (o) {
      return '<span class="' + o[1] + '">' + o[0] + ' ' + secs[o[0]].length + '</span>';
    }).join('');
    var body = order.map(function (o) {
      var arr = secs[o[0]];
      if (!arr.length) return '';
      return '<div class="sec"><h3>' + o[0] + '</h3>' + arr.map(function (e) {
        return '<div class="entry"><div class="t">' + esc(e.t) + '</div><div class="m">' + e.m + '</div></div>';
      }).join('') + '</div>';
    }).join('');
    if (!body) body = '<div class="sheet-empty">两榜与上周完全一致</div>';
    return '<div id="sheet" hidden><div class="sheet-in">' + head + '<div class="sum">' + sum + '</div>' + body + '</div></div>';
  }

  function renderAll(snap, prev, prevWeek) {
    var app = document.getElementById('app');
    var days = expiryDays(snap);
    var gen = /T(\d{2}):(\d{2})/.exec(snap.generated_at || '');
    var stale = days > 0
      ? '<div class="stale show"><b>数据已过期 ' + days + ' 天</b> · 最后快照 ' + esc(snap.week) +
        '（' + mmdd(snap.expires_at) + '）· 排名可能失真，仅供归档参考</div>'
      : '<div class="stale"></div>';
    var prevMap = null;
    if (prev) {
      prevMap = {};
      ['A', 'B'].forEach(function (L) {
        ((prev.boards[L] || {}).items || []).forEach(function (i) { prevMap[i.event_id] = i; });
      });
    }
    var src = snap.sources || {};
    var html =
      '<header>' +
      '<div class="pname">AI 圈每周十件大事</div>' +
      '<div class="wrow"><div class="week">' + esc(snap.week) + ' · ' + mmdd(snap.window && snap.window.to) + '</div>' +
      '<div class="hd-actions"><button id="diffbtn" type="button">与上周对比</button>' +
      '<button id="themeBtn" type="button" aria-label="切换主题"><span id="themeIcon" class="theme-icon"></span></button></div></div>' +
      '<div class="meta2"><span>' + mmdd(snap.window && snap.window.from) + ' → ' + mmdd(snap.window && snap.window.to) + '</span>' +
      '<span>更新 ' + (gen ? gen[1] + ':' + gen[2] : '--') + '</span>' +
      '<span>' + src.ok + '/' + src.total + ' 源可用</span></div>' +
      stale +
      '</header>' +
      '<nav class="tabs"><button class="tab" type="button" data-board="A">榜 A · 从业者圈</button>' +
      '<button class="tab" type="button" data-board="B">榜 B · 中文互联网</button></nav>' +
      '<main>' + boardHTML(snap, 'A', prevMap) + boardHTML(snap, 'B', prevMap) + '</main>' +
      sheetHTML(snap, prev, prevWeek);
    app.innerHTML = html;
    setBoardUI(state.board, false);
    bindUI(snap);
    if (state.openId) openItem(state.openId, true);
  }

  function fatal(msg) {
    document.getElementById('app').innerHTML =
      '<div class="fatal">' + esc(msg) + '<br>请回到 <a class="amber" href="./">最新一期</a></div>';
  }

  /* ---------- 状态与交互 ---------- */
  var state = { board: 'A', openId: null };

  function writeParams(delta) {
    var p = new URLSearchParams(location.search);
    Object.keys(delta).forEach(function (k) {
      var v = delta[k];
      if (v === null || v === undefined || v === '') p.delete(k);
      else p.set(k, v);
    });
    var q = p.toString();
    try {
      history.replaceState(null, '', location.pathname + (q ? '?' + q : '') + location.hash);
    } catch (e) {}
  }
  function setBoardUI(L, write) {
    state.board = L;
    document.body.setAttribute('data-board', L === 'B' ? 'b' : 'a');
    document.querySelectorAll('.tab').forEach(function (t) {
      t.classList.toggle('active', t.dataset.board === L);
    });
    if (write !== false) writeParams({ board: L === 'A' ? null : 'B', open: null });
    syncDots();
  }
  function closeSheet() {
    var sh = document.getElementById('sheet');
    if (sh) sh.classList.remove('show');
  }
  function syncDots() {
    document.querySelectorAll('.fmap svg').forEach(function (svg) {
      var openId = state.openId;
      svg.querySelectorAll('circle.dot').forEach(function (c) {
        var hot = c.dataset.jump === openId || c.dataset.jump === rank1Event(svg);
        c.classList.toggle('hot', !!hot);
      });
      svg.querySelectorAll('text.rk').forEach(function (t) {
        var c = svg.querySelector('circle.dot[data-jump="' + t.dataset.rk + '"]');
        if (c) t.classList.toggle('hot', c.classList.contains('hot'));
      });
    });
  }
  function rank1Event(svg) {
    var sec = svg.closest('section');
    var li = sec ? sec.querySelector('li[data-event]') : null;
    return li ? li.dataset.event : null;
  }
  function openItem(eventId, noScroll) {
    var li = document.querySelector('li[data-event="' + CSS.escape(eventId) + '"]');
    if (!li) { state.openId = null; return; }
    var sec = li.closest('section');
    var L = sec && sec.id === 'boardB' ? 'B' : 'A';
    if (state.board !== L) setBoardUI(L, false);
    document.querySelectorAll('li.open').forEach(function (x) { x.classList.remove('open'); });
    document.querySelectorAll('.rowbtn').forEach(function (b) { b.setAttribute('aria-expanded', 'false'); });
    li.classList.add('open');
    li.querySelector('.rowbtn').setAttribute('aria-expanded', 'true');
    state.openId = eventId;
    writeParams({ open: eventId, board: L === 'A' ? null : 'B' });
    closeSheet();
    syncDots();
    if (!noScroll) {
      try { li.scrollIntoView({ behavior: 'smooth', block: 'center' }); } catch (e) { li.scrollIntoView(); }
    }
  }
  function closeItem() {
    state.openId = null;
    document.querySelectorAll('li.open').forEach(function (x) { x.classList.remove('open'); });
    document.querySelectorAll('.rowbtn').forEach(function (b) { b.setAttribute('aria-expanded', 'false'); });
    writeParams({ open: null });
    syncDots();
  }

  function bindUI(snap) {
    document.querySelectorAll('.tab').forEach(function (t) {
      t.addEventListener('click', function () { setBoardUI(t.dataset.board); closeSheet(); });
    });
    var diffbtn = document.getElementById('diffbtn');
    if (diffbtn) diffbtn.addEventListener('click', function () {
      var sh = document.getElementById('sheet');
      if (sh) sh.classList.add('show');
    });
    var closeDiff = document.getElementById('closeDiff');
    if (closeDiff) closeDiff.addEventListener('click', closeSheet);
    document.querySelectorAll('li.item .rowbtn').forEach(function (b) {
      b.addEventListener('click', function () {
        var li = b.closest('li');
        if (li.classList.contains('open')) closeItem();
        else openItem(li.dataset.event);
      });
      b.addEventListener('keydown', function (e) {
        if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); b.click(); }
      });
    });
    document.querySelectorAll('.collapse').forEach(function (b) {
      b.addEventListener('click', function (e) {
        e.stopPropagation();
        closeItem();
      });
    });
    document.querySelectorAll('[data-cross]').forEach(function (a) {
      a.addEventListener('click', function (e) {
        e.stopPropagation();
        var target = document.querySelector('li[data-event="' + CSS.escape(a.dataset.cross) + '"]');
        if (target) openItem(a.dataset.cross);
      });
    });
    document.querySelectorAll('.fmap circle.dot').forEach(function (c) {
      c.addEventListener('click', function () { openItem(c.dataset.jump); });
    });
    bindTheme();
  }

  addEventListener('popstate', function () {
    var qs2 = new URLSearchParams(location.search);
    var b = qs2.get('board');
    if (b === 'B' || b === 'A') setBoardUI(b, false);
    var o = qs2.get('open');
    if (o) openItem(o, true);
    else if (state.openId) closeItem();
  });

  /* ---------- 自检 ---------- */
  function runSelfTest(week) {
    var cs = getComputedStyle(document.documentElement);
    function tok(k) { return cs.getPropertyValue(k).trim(); }
    function lum(h) {
      h = h.replace('#', '');
      var r = parseInt(h.slice(0, 2), 16) / 255, g = parseInt(h.slice(2, 4), 16) / 255, b = parseInt(h.slice(4, 6), 16) / 255;
      var f = function (c) { return c <= 0.04045 ? c / 12.92 : Math.pow((c + 0.055) / 1.055, 2.4); };
      return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b);
    }
    function ratio(a, b) {
      var la = lum(a), lb = lum(b);
      return +((Math.max(la, lb) + 0.05) / (Math.min(la, lb) + 0.05)).toFixed(2);
    }
    var contrast = {};
    [['ink/bg', '--ink', '--bg'], ['sub/bg', '--sub', '--bg'], ['weak/bg', '--weak', '--bg'],
    ['amber/bg', '--amber', '--bg'], ['up/bg', '--up', '--bg'], ['down/bg', '--down', '--bg'],
    ['onamber/amber', '--on-amber', '--amber'], ['onsolid/chip', '--on-solid', '--chip-solid-bg']]
      .forEach(function (p) { contrast[p[0]] = ratio(tok(p[1]), tok(p[2])); });
    var minFont = 999, smallest = null;
    document.querySelectorAll('#app *').forEach(function (el) {
      if (!el.getClientRects().length) return;
      var fs = parseFloat(getComputedStyle(el).fontSize);
      if (fs > 0 && fs < minFont) { minFont = fs; smallest = el.tagName + ' ' + (el.className || ''); }
    });
    var out = {
      week: week,
      board: state.board,
      openItems: [].map.call(document.querySelectorAll('li.open'), function (li) { return li.dataset.event; }),
      itemsA: document.querySelectorAll('#boardA li.item').length,
      itemsB: document.querySelectorAll('#boardB li.item').length,
      overflowX: Math.max(0, document.documentElement.scrollWidth - document.documentElement.clientWidth),
      minFontPx: minFont,
      smallestEl: String(smallest || '').slice(0, 60),
      contrast: contrast,
      consoleErrors: st.consoleErrors.length,
      consoleErrorsSample: st.consoleErrors.slice(0, 5),
      windowErrors: st.errors.length,
      fetchFails: st.fetchFails,
      sheetShown: !!(document.getElementById('sheet') && document.getElementById('sheet').classList.contains('show')),
      staleShown: !!(document.querySelector('.stale.show')),
    };
    var pre = document.createElement('pre');
    pre.id = 'selftest';
    pre.textContent = JSON.stringify(out, null, 1);
    document.getElementById('app').appendChild(pre);
  }

  /* ---------- 启动 ---------- */
  var week = param('week');
  var index = null;
  fetchJSON('data/index.json').then(function (ix) {
    index = ix;
    var w = week || (index && index.latest);
    if (!w) { fatal('index.json 无 latest'); return; }
    return fetchJSON('data/snapshot-' + w + '.json').then(function (snap) {
      var prev = null, prevWeek = null;
      var loadPrev = function (candidate) {
        if (!candidate) return Promise.resolve(null);
        return fetchJSON('data/snapshot-' + candidate + '.json').then(function (p) {
          prev = p; prevWeek = candidate;
          return p;
        }).catch(function () { return null; });
      };
      var prevCandidates = [];
      ((index && index.snapshots) || []).forEach(function (s) {
        if (s.week && s.week < w) prevCandidates.push(s.week);
      });
      if (snap.has_previous && prevCandidates.length === 0) {
        var dw = decWeek(w);
        if (dw) prevCandidates.push(dw);
      }
      prevCandidates.sort().reverse();
      var chain = Promise.resolve();
      prevCandidates.forEach(function (c) { chain = chain.then(function () { return prev ? null : loadPrev(c); }); });
      return chain.then(function () {
        renderAll(snap, prev, prevWeek);
        var initBoard = param('board');
        if (initBoard === 'B' || initBoard === 'A') setBoardUI(initBoard, false);
        var initOpen = param('open');
        if (initOpen) openItem(initOpen, true);
        if (param('diff') === '1') {
          var sh = document.getElementById('sheet');
          if (sh) sh.classList.add('show');
        }
        if (SELFTEST) {
          setTimeout(function () { runSelfTest(w); }, 50);
        }
      });
    });
  }).catch(function (e) {
    if (!document.getElementById('app').querySelector('.fatal')) fatal('载入失败：' + e.message);
  });

  /* PWA */
  if ('serviceWorker' in navigator && location.protocol.indexOf('http') === 0) {
    addEventListener('load', function () {
      navigator.serviceWorker.register('sw.js').catch(function () {});
    });
  }
})();
