/* StockScope — single page app, no framework. */
(() => {
  'use strict';

  const $ = (s, r = document) => r.querySelector(s);
  const $$ = (s, r = document) => Array.from(r.querySelectorAll(s));
  const esc = (s) => String(s == null ? '' : s).replace(/[&<>"']/g,
    c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

  const pct = v => v == null || isNaN(v) ? '—' : (v > 0 ? '+' : '') + Number(v).toFixed(2) + '%';
  const n1 = v => v == null ? null : Number(v).toFixed(1);
  const n2 = v => v == null ? null : Number(v).toFixed(2);
  const money = v => v == null ? null : '$' + Number(v).toLocaleString('en-US',
    { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  const fract = v => v == null ? null : (Number(v) * 100).toFixed(1) + '%';
  function cap(n) {
    if (n == null) return null;
    for (const [d, s] of [[1e12, 'T'], [1e9, 'B'], [1e6, 'M']]) {
      if (Math.abs(n) >= d) return '$' + (n / d).toFixed(2) + s;
    }
    return '$' + Math.round(n);
  }
  function big(n) {
    if (n == null) return null;
    for (const [d, s] of [[1e12, 'T'], [1e9, 'B'], [1e6, 'M'], [1e3, 'K']]) {
      if (Math.abs(n) >= d) return (n / d).toFixed(n >= 1e13 ? 0 : 1) + s;
    }
    return String(Math.round(n));
  }
  function ago(ts) {
    if (!ts) return '';
    const s = Math.max(0, Date.now() / 1000 - ts);
    if (s < 3600) return Math.max(1, Math.floor(s / 60)) + 'm ago';
    if (s < 86400) return Math.floor(s / 3600) + 'h ago';
    return Math.floor(s / 86400) + 'd ago';
  }
  function dublin(ts) {
    try {
      return new Intl.DateTimeFormat('en-GB', {
        timeZone: 'Europe/Dublin', hour: 'numeric', minute: '2-digit', hour12: true,
      }).format(new Date(ts * 1000));
    } catch (e) { return ''; }
  }
  function shortDate(ts) {
    return new Date(ts * 1000).toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric' });
  }
  const stateLabel = s => ({
    REGULAR: 'Market open', PRE: 'Pre-market', PREPRE: 'Pre-market',
    POST: 'After hours', POSTPOST: 'After hours', CLOSED: 'Market closed',
  }[s] || 'Market closed');

  const CLASS_LABEL = { stock: 'Stock', fund: 'Fund', commodity: 'Commodity', crypto: 'Crypto' };
  const CLASS_TABS = [
    ['all', 'All'], ['stock', 'Stocks'], ['fund', 'Funds'],
    ['commodity', 'Commodities'], ['crypto', 'Crypto'],
  ];
  const TF_TITLE = { day: 'Top of the day', week: 'Top of the week', month: 'Top of the month', year: 'Top of the year' };

  const S = { tf: 'day', cls: 'all', sec: '', sub: '', screen: '', sel: null, selCls: null, range: null,
    board: null, detail: null, chart: null, relChart: null };

  const boardEl = $('#board');
  const dossier = $('#dossier');
  const bodyEl = $('#d-body');

  // ---------- sparks ----------
  function spark(vals) {
    if (!vals || vals.length < 2) return '';
    const w = 78, h = 30, min = Math.min(...vals), max = Math.max(...vals);
    const span = (max - min) || 1;
    const pts = vals.map((v, i) => [
      (i / (vals.length - 1)) * w, h - 3 - ((v - min) / span) * (h - 6),
    ]);
    const d = pts.map((p, i) => (i ? 'L' : 'M') + p[0].toFixed(1) + ' ' + p[1].toFixed(1)).join(' ');
    const up = vals[vals.length - 1] >= vals[0];
    const col = up ? '#16a34a' : '#dc2626';
    const area = d + ` L${w} ${h} L0 ${h} Z`;
    return `<svg viewBox="0 0 ${w} ${h}" aria-hidden="true">
      <path d="${area}" fill="${up ? 'rgba(22,163,74,.10)' : 'rgba(220,38,38,.10)'}"/>
      <path class="ln" pathLength="100" d="${d}" fill="none" stroke="${col}" stroke-width="1.7" stroke-linejoin="round" stroke-linecap="round"/>
    </svg>`;
  }
  const sdot = s => s >= 58 ? 'pos' : s <= 42 ? 'neg' : 'neu';

  // ---------- sector art + logos ----------
  const SECTOR_STYLE = {
    'Information Technology': ['#0a84ff', '#5e5ce6', '<rect x="7.5" y="7.5" width="9" height="9" rx="1.6"/><rect x="10.6" y="10.6" width="2.8" height="2.8" rx=".5" fill="currentColor" stroke="none"/><path d="M10 4.6v2.9M14 4.6v2.9M10 16.5v2.9M14 16.5v2.9M4.6 10h2.9M4.6 14h2.9M16.5 10h2.9M16.5 14h2.9"/>'],
    'Health Care': ['#30d158', '#00c7be', '<path d="M12 20s-7-4.4-7-10a4 4 0 0 1 7-2.6A4 4 0 0 1 19 10c0 5.6-7 10-7 10z"/>'],
    'Financials': ['#5856d6', '#af52de', '<path d="M3 10 12 4l9 6"/><path d="M5 10v8M9 10v8M15 10v8M19 10v8"/><path d="M3 20h18"/>'],
    'Consumer Discretionary': ['#ff9f0a', '#ff375f', '<path d="M6 8h12l1 12H5L6 8z"/><path d="M9 8a3 3 0 0 1 6 0"/>'],
    'Consumer Staples': ['#ffd60a', '#ff9f0a', '<path d="M4 9h16l-2 10H6L4 9z"/><path d="M8 9l1-4M16 9l-1-4"/><path d="M9 13v3M15 13v3"/>'],
    'Industrials': ['#8e8e93', '#48484a', '<path d="M4 20V11l5 3v-3l5 3V6h6v14H4z"/>'],
    'Communication Services': ['#5e5ce6', '#bf5af2', '<circle cx="12" cy="12" r="2"/><path d="M7.8 7.8a6 6 0 0 0 0 8.4M16.2 7.8a6 6 0 0 1 0 8.4M4.8 4.8a10 10 0 0 0 0 14.4M19.2 4.8a10 10 0 0 1 0 14.4"/>'],
    'Energy': ['#ff6b22', '#ff375f', '<path d="M12 3c3.5 4 6 6.6 6 10a6 6 0 1 1-12 0c0-3.4 2.5-6 6-10z"/>'],
    'Utilities': ['#32ade6', '#5ac8fa', '<path d="M13 3 5 14h6l-1 7 8-11h-6l1-7z"/>'],
    'Real Estate': ['#b08968', '#7f5539', '<path d="M4 20V6h7v14"/><path d="M11 11h9v9"/><path d="M7 9h1M7 12h1M7 15h1M15 14h1M15 17h1"/>'],
    'Materials': ['#a3b18a', '#6b8e23', '<path d="M12 3 4 8l8 5 8-5-8-5z"/><path d="M4 13l8 5 8-5"/>'],
    _default: ['#8e8e93', '#48484a', '<circle cx="12" cy="12" r="8"/>'],
  };

  function logoInner(sym) {
    const init = esc((sym || '').replace(/[^A-Za-z]/g, '').slice(0, 2).toUpperCase());
    const ok = sym && !/[=^]/.test(sym);
    const img = ok
      ? `<img src="https://financialmodelingprep.com/image-stock/${encodeURIComponent(sym)}.png" alt="" loading="lazy" onerror="this.style.display='none'">`
      : '';
    return `<b>${init}</b>${img}`;
  }
  function logoHTML(sym, extra) {
    return `<span class="logo${extra ? ' ' + extra : ''}">${logoInner(sym)}</span>`;
  }

  function boardQuery() {
    const q = new URLSearchParams({ tf: S.tf, cls: S.cls });
    if (S.sec) q.set('sec', S.sec);
    if (S.sub) q.set('sub', S.sub);
    if (S.screen) q.set('screen', S.screen);
    return q.toString();
  }

  function renderIndustries(d) {
    const list = d.industries || [];
    $('#indTotal').textContent = list.reduce((s, x) => s + x.count, 0);
    $('#inds-grid').innerHTML = list.map(ind => {
      const st = SECTOR_STYLE[ind.sector] || SECTOR_STYLE._default;
      return `<button class="ind${S.sec === ind.sector ? ' on' : ''}" data-sec="${esc(ind.sector)}">
        <span class="ind-ic"><svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round">${st[2]}</svg></span>
        <span class="ind-name">${esc(ind.sector)}</span>
        <span class="ind-ret ${ind.ret >= 0 ? 'up' : 'down'}">${pct(ind.ret)}</span>
        <span class="ind-meta">${ind.count} stocks · ${ind.adv}% up</span>
        <span class="ind-top">Top <b>${esc(ind.top.symbol)}</b> ${ind.top.chg >= 0 ? '+' : ''}${Number(ind.top.chg).toFixed(1)}%</span>
      </button>`;
    }).join('');
  }

  function renderScreens(d) {
    const list = d.screens || [];
    $('#screens').innerHTML = `<span class="chips-label">Screens</span>` + list.map(s =>
      `<button class="chip${S.screen === s.id ? ' on' : ''}" data-screen="${s.id}" title="${esc(s.hint)}">${esc(s.label)}</button>`).join('');
  }

  function renderSubs(d) {
    const el = $('#subs');
    if (!S.sec) { el.innerHTML = ''; return; }
    const ind = (d.industries || []).find(x => x.sector === S.sec);
    if (!ind) { el.innerHTML = ''; return; }
    el.innerHTML = `<span class="chips-label">${esc(S.sec)}</span>` +
      `<button class="chip${!S.sub ? ' on' : ''}" data-sub="">All<span class="cn">${ind.count}</span></button>` +
      ind.subs.map(s => `<button class="chip${S.sub === s.name ? ' on' : ''}" data-sub="${esc(s.name)}">${esc(s.name)}<span class="cn">${s.count}</span></button>`).join('');
  }

  function renderFilters(d) {
    const bar = $('#filterbar');
    const bits = [];
    if (S.sec) bits.push(`<span class="fchip"><small>Industry</small>${esc(S.sec)}<button data-clear="sec" aria-label="Clear industry">×</button></span>`);
    if (S.sub) bits.push(`<span class="fchip"><small>Sub-industry</small>${esc(S.sub)}<button data-clear="sub" aria-label="Clear sub-industry">×</button></span>`);
    if (S.screen) {
      const sc = (d.screens || []).find(x => x.id === S.screen);
      bits.push(`<span class="fchip"><small>Screen</small>${esc(sc ? sc.label : S.screen)}<button data-clear="screen" aria-label="Clear screen">×</button></span>`);
    }
    if (!bits.length) { bar.hidden = true; bar.innerHTML = ''; return; }
    bar.hidden = false;
    bar.innerHTML = bits.join('') + `<button class="fclear" data-clear="all">Clear all</button>`;
  }

  function jumpSector(sec) {
    if (!sec) return;
    S.sec = sec; S.sub = ''; S.screen = ''; S.cls = 'stock'; S.detail = null; S.sel = null;
    closeSheet();
    loadBoard(false, true);
    const el = document.querySelector('.wrap');
    if (el) window.scrollTo({ top: el.getBoundingClientRect().top + window.scrollY - 70, behavior: 'smooth' });
  }

  // ---------- board ----------
  async function loadBoard(first, focusTop, keepSel) {
    try {
      const r = await fetch('/api/board?' + boardQuery(), { cache: 'no-store' });
      if (!r.ok) throw new Error('board ' + r.status);
      const d = await r.json();
      S.board = d;
      $('#uniCount').textContent = d.universe;
      renderClasses(d);
      renderIndustries(d);
      renderScreens(d);
      renderSubs(d);
      renderFilters(d);
      renderTape(d.overview);
      renderPulse(d);
      renderBoard(d.rows);
      renderMethod(d);
      renderChrome(d);
      if (!keepSel && d.rows.length && (first || focusTop || !S.sel || !d.rows.some(x => x.symbol === S.sel))) {
        select(d.rows[0].symbol, d.rows[0].cls, { silent: true });
      }
    } catch (e) {
      boardEl.innerHTML = '<li class="method">Could not load the board. Retrying…</li>';
      setTimeout(() => loadBoard(first, focusTop), 4000);
    }
  }

  function renderClasses(d) {
    const by = d.by_class || {};
    $('#classes').innerHTML = CLASS_TABS.map(([id, label]) => {
      const n = id === 'all' ? d.universe : (by[id] || 0);
      return `<button class="ctab${id === S.cls ? ' on' : ''}" data-cls="${id}">${label}<span class="n">${n}</span></button>`;
    }).join('');
  }

  function renderTape(items) {
    if (!items || !items.length) return;
    const html = items.map(i => `<span class="titem"><b>${esc(i.label)}</b>
      <span>${i.price >= 1000 ? Number(i.price).toLocaleString('en-US', { maximumFractionDigits: 1 }) : n2(i.price)}</span>
      <span class="${i.chg >= 0 ? 'up' : 'down'}">${pct(i.chg)}</span></span>`).join('');
    $('#tape').innerHTML = html + html;
  }

  function renderPulse(d) {
    const b = d.breadth || {};
    const vix = (d.overview || []).find(i => i.symbol === '^VIX');
    $('#pulse').innerHTML = `
      <div class="pcell">
        <div class="pk">Breadth today · stocks</div>
        <div class="pv">${b.advancing_pct}%<small> advancing</small></div>
        <div class="pbar"><i style="width:${b.advancing_pct}%"></i></div>
        <div class="psub">${b.advancers} up · ${b.decliners} down</div>
      </div>
      <div class="pcell">
        <div class="pk">Above 200-day average</div>
        <div class="pv">${b.above_200d_pct}%</div>
        <div class="pbar"><i style="width:${b.above_200d_pct}%"></i></div>
        <div class="psub">of S&P 500 names in an uptrend</div>
      </div>
      <div class="pcell">
        <div class="pk">Average move</div>
        <div class="pv ${b.avg_chg >= 0 ? 'up' : 'down'}">${pct(b.avg_chg)}</div>
        <div class="psub">mean change across the S&amp;P 500</div>
      </div>
      <div class="pcell">
        <div class="pk">VIX · fear gauge</div>
        <div class="pv">${vix ? n2(vix.price) : '—'}</div>
        <div class="psub"><span class="${vix && vix.chg < 0 ? 'up' : vix && vix.chg > 0 ? 'down' : ''}">${vix ? pct(vix.chg) : ''}</span> today</div>
      </div>`;
  }

  function renderBoard(rows) {
    boardEl.innerHTML = rows.map((r, i) => `
      <li class="row${r.symbol === S.sel ? ' on' : ''}" data-sym="${esc(r.symbol)}" data-cls="${esc(r.cls)}"
          tabindex="0" role="button"
          aria-label="${esc(r.symbol)} ${esc(r.name)}, ${pct(r.chg)}, signal ${r.score}">
        <span class="rank">${String(i + 1).padStart(2, '0')}</span>
        <div class="who">
          <div class="line1">
            ${logoHTML(r.symbol)}
            <span class="sym">${esc(r.symbol)}</span>
            <span class="nm">${esc(r.name)}</span>
            ${S.cls === 'all' ? `<span class="badge">${CLASS_LABEL[r.cls] || r.cls}</span>` : ''}
          </div>
          <div class="hlwrap">
            <span class="hl">${r.hl ? `<i class="sdot ${sdot(r.sent)}"></i>${esc(r.hl.title)}` : ''}</span>
            <span class="hlq">1D <b>${pct(r.r1d)}</b> · 1W <b>${pct(r.r1w)}</b> · 1M <b>${pct(r.r1m)}</b> · 1Y <b>${pct(r.r1y)}</b></span>
          </div>
        </div>
        <div class="spark">${spark(r.spark)}</div>
        <div class="ret ${r.chg >= 0 ? 'up' : 'down'}">${pct(r.chg)}</div>
        <div class="ring" style="--p:${r.score}"><span>${r.score}</span></div>
      </li>`).join('');
  }

  function renderMethod(d) {
    const w = d.weights || {};
    $('#method').innerHTML = `Signal = ${Math.round(w.momentum * 100)}% momentum
      · ${Math.round(w.sentiment * 100)}% news tone · ${Math.round(w.third * 100)}% analyst support for stocks,
      trend quality for funds, commodities and crypto. News tone is a keyword score of the latest
      headlines. Prices delayed up to 15 minutes.`;
  }

  function renderChrome(d) {
    const open = d.market_state === 'REGULAR';
    $('#state').innerHTML = `<span class="pdot"></span>${stateLabel(d.market_state)}`;
    $('#state').classList.toggle('closed', !open);
    $('#pdot').style.background = open ? 'var(--accent)' : 'var(--mut)';
    $('#stamp').textContent = 'As of ' + dublin(d.built) + ' Dublin';
    $('#title').textContent = TF_TITLE[S.tf] || 'Top of the day.';
  }

  // ---------- selection ----------
  function select(sym, cls, opts = {}) {
    if (!sym) return;
    if (S.sel === sym && S.detail && S.detail.symbol === sym && !opts.force) {
      if (!opts.silent) openSheet();
      return;
    }
    S.sel = sym;
    S.selCls = cls || 'all';
    S.detail = null;
    $$('.row').forEach(el => el.classList.toggle('on', el.dataset.sym === sym));
    if (!opts.silent) { openSheet(); dossier.scrollTop = 0; }
    $('#d-sym').textContent = sym;
    $('#d-name').textContent = '';
    bodyEl.innerHTML = skeleton();
    if (S.chart) { try { S.chart.remove(); } catch (e) {} S.chart = null; }
    if (S.relChart) { try { S.relChart.remove(); } catch (e) {} S.relChart = null; }
    S.range = S.tf === 'day' ? '1d' : S.tf === 'week' ? '5d' : S.tf === 'month' ? '1m' : '1y';
    fetchDetail(sym, cls, opts.silent);
  }

  async function fetchDetail(sym, cls, silent) {
    try {
      const r = await fetch(`/api/stock/${encodeURIComponent(sym)}?tf=${S.tf}&cls=${encodeURIComponent(cls || 'all')}`, { cache: 'no-store' });
      if (!r.ok) throw new Error('detail ' + r.status);
      const d = await r.json();
      if (S.sel !== sym) return;
      S.detail = d;
      renderDetail(d);
    } catch (e) {
      if (S.sel === sym && !silent) {
        bodyEl.innerHTML = '<div class="sect"><p class="news-empty">Could not load this instrument. Try again in a moment.</p></div>';
      }
    }
  }

  function skeleton() {
    return `<div class="sect" style="border-top:0">
      <div class="sk" style="height:36px;width:45%"></div>
      <div class="sk" style="height:14px;width:30%;margin-top:12px"></div>
      <div class="sk" style="height:232px;margin-top:18px;border-radius:12px"></div>
      <div class="sk" style="height:14px;width:70%;margin-top:20px"></div>
      <div class="sk" style="height:14px;width:55%;margin-top:10px"></div>
      <div class="sk" style="height:14px;width:62%;margin-top:10px"></div>
    </div>`;
  }

  function openSheet() {
    dossier.classList.add('open');
    document.body.classList.add('locked');
  }
  function closeSheet() {
    dossier.classList.remove('open');
    if (!NR.open) document.body.classList.remove('locked');
  }

  // ---------- dossier ----------
  function renderDetail(d) {
    const p = d.price || {}, prof = d.profile || {};
    $('#d-sym').textContent = d.symbol;
    $('#d-name').textContent = prof.name || '';
    const dLogo = $('#d-logo');
    if (dLogo) dLogo.innerHTML = logoInner(d.symbol);
    const chg = p.chg_pct || 0;
    const labels = { '1d': '1D', '5d': '5D', '1m': '1M', '6m': '6M', '1y': '1Y' };
    const subBits = [prof.gics_sector || prof.sector, prof.sub || prof.industry, p.exchange].filter(Boolean).map(esc).join(' · ');

    bodyEl.innerHTML = `
      <div class="d-price">
        <span class="big">${money(p.last) || '—'}</span>
        <span class="chgpill ${chg >= 0 ? 'up' : 'down'}">${chg >= 0 ? '+' : ''}${n2(chg)}%</span>
        <span class="state">${stateLabel(p.state)}</span>
      </div>
      <div class="d-sub">${subBits}${prof.gics_sector ? `<button class="indlink" id="indlink">All ${esc(prof.gics_sector)} →</button>` : ''}</div>
      <div class="ranges" id="ranges">
        ${Object.keys(labels).map(r => `<button data-r="${r}" class="${r === S.range ? 'on' : ''}">${labels[r]}</button>`).join('')}
      </div>
      <div class="chart" id="chart"></div>
      ${whyHTML(d)}
      ${benchHTML(d)}
      ${numbersHTML(d)}
      ${targetHTML(d)}
      ${newsHTML(d)}
      <div class="foot">Prices, fundamentals and headlines: Yahoo Finance, delayed up to 15 min.
        News tone is keyword scored. Signal ranking, not investment advice. Updated ${dublin(d.asof)}.</div>`;

    const il = $('#indlink');
    if (il) il.addEventListener('click', () => jumpSector(prof.gics_sector));
    $$('#ranges button').forEach(b => b.addEventListener('click', () => {
      S.range = b.dataset.r;
      $$('#ranges button').forEach(x => x.classList.toggle('on', x === b));
      drawChart();
    }));
    drawChart();
    drawRelChart(d);
  }

  function whyHTML(d) {
    const b = d.board;
    if (!b) return '';
    const w = d.weights || { momentum: .5, sentiment: .28, third: .22 };
    const when = b.tf === 'day' ? 'today' : b.tf === 'week' ? 'over the past week'
      : b.tf === 'month' ? 'over the past month' : 'over the past year';
    const chgNum = (b.tf === 'day' && d.price && d.price.chg_pct != null) ? d.price.chg_pct : b.chg;
    const tone = (b.news_n ? { score: b.sent, label: b.sent_label, n: b.news_n }
      : (d.tone || { score: b.sent, label: b.sent_label, n: 0 }));
    const isAnalyst = b.third_kind === 'analyst';
    const thirdScore = b.third != null ? Math.round(b.third) : 50;
    const thirdDesc = isAnalyst
      ? (b.analyst ? `${b.analyst.toFixed(2)} mean rating` : 'no analyst coverage')
      : 'trend quality: 52-week range + 200-day';
    const factor = (label, desc, v) => `
      <div class="factor">
        <div class="fhead"><span>${label}</span><b>${v}</b></div>
        <div class="fbar"><i style="width:${v}%"></i></div>
        <div class="fdesc">${esc(desc)}</div>
      </div>`;
    const clsLabel = { stock: 'stocks', fund: 'funds', commodity: 'commodities', crypto: 'crypto' }[b.cls] || 'instruments';
    const uni = clsLabel === 'stocks' ? 503 : (d.universe || 640);
    return `<div class="sect">
      <h3 class="sect-title">Why it ranks</h3>
      <p class="ai-note">Ranked <b>#${b.rank} of ${uni} ${clsLabel}</b> for the ${b.tf}.
        ${esc(b.name)} is ${chgNum >= 0 ? 'up' : 'down'} <b>${Math.abs(chgNum).toFixed(2)}%</b> ${when},
        news tone reads <b>${tone.score}</b>${tone.n ? ` across ${tone.n} headlines` : ''}${isAnalyst
          ? `, analysts sit at a <b>${b.analyst ? b.analyst.toFixed(2) : '—'}</b> mean rating`
          : ' and the trend is <b>' + b.third + '</b> of 100'}.</p>
      ${factor('Momentum', `${pct(chgNum)} ${when}`, b.mom)}
      ${factor('News tone', `${tone.label}${tone.n ? ' · ' + tone.n + ' headlines' : ''}`, tone.score)}
      ${factor(isAnalyst ? 'Analyst support' : 'Trend quality', thirdDesc, thirdScore)}
      <p class="wfoot">SIGNAL = ${Math.round(w.momentum * 100)}% MOMENTUM + ${Math.round(w.sentiment * 100)}% NEWS TONE + ${Math.round(w.third * 100)}% ${isAnalyst ? 'ANALYST' : 'TREND'}</p>
    </div>`;
  }

  // windowed returns from a (t, c) series, calendar aware
  function seriesReturns(t, c) {
    if (!t || !c || c.length < 5) return null;
    const n = c.length, last = c[n - 1], lastT = t[n - 1];
    const back = (days) => {
      const target = lastT - days * 86400;
      let idx = 0;
      for (let i = 0; i < n; i++) { if (t[i] <= target) idx = i; else break; }
      if (!c[idx] || idx === n - 1) return null;
      return (last / c[idx] - 1) * 100;
    };
    return {
      day: c[n - 2] ? (last / c[n - 2] - 1) * 100 : null,
      week: back(7), month: back(30), year: back(365),
    };
  }

  function benchHTML(d) {
    const benches = d.benchmarks || [];
    const bars = (d.charts && d.charts['1y'] || {}).bars || [];
    if (!benches.length) return '';
    const aT = bars.map(b => b.t), aC = bars.map(b => b.c);
    const aR = seriesReturns(aT, aC) || {};
    const rows = [['day', 'Day'], ['week', 'Week'], ['month', 'Month'], ['year', 'Year']];
    const fmtSigned = (v) => v == null ? '—' : (v >= 0 ? '+' : '') + Math.abs(v).toFixed(1) + ' pp';
    const blocks = benches.map(b => {
      const bR = seriesReturns(b.t, b.c) || {};
      const cells = rows.map(([k, label]) => {
        const av = aR[k], bv = bR[k];
        const spread = (av != null && bv != null) ? av - bv : null;
        return `<span class="gl">${label}</span>
          <span class="gv ${av == null ? '' : av >= 0 ? 'up' : 'down'}">${pct(av)}</span>
          <span class="gv ${bv == null ? '' : bv >= 0 ? 'up' : 'down'}">${pct(bv)}</span>
          <span class="gs ${spread == null ? '' : spread >= 0 ? 'pos' : 'neg'}">${fmtSigned(spread)}</span>`;
      }).join('');
      return `<div class="bench">
        <div class="bench-head"><span class="bs">vs ${esc(b.label)}</span><span class="bv">${esc(b.symbol)} · ${money(b.last)}</span></div>
        <div class="bgrid">
          <span></span><span class="gh" style="text-align:right">This</span>
          <span class="gh" style="text-align:right">Bench</span><span class="gh" style="text-align:right">Spread</span>
          ${cells}
        </div>
      </div>`;
    }).join('');
    const primary = benches[0];
    return `<div class="sect">
      <h3 class="sect-title">Industry benchmark analysis</h3>
      ${blocks}
      <div class="relchart" id="relchart"></div>
      <div class="legend">
        <span><i style="background:#1d4ed8"></i>This instrument</span>
        <span><i style="background:#6b7487"></i>${esc(primary.label)} (${esc(primary.symbol)}), 1Y, rebased to 100</span>
      </div>
    </div>`;
  }

  function numbersHTML(d) {
    const s = d.stats || {}, p = d.price || {};
    const rows = [];
    const add = (k, v) => { if (v !== null && v !== undefined && v !== '—' && v !== '') rows.push([k, v]); };
    if (d.cls === 'stock') {
      add('Market cap', cap(s.mcap));
      add('P/E trailing', n1(s.pe)); add('P/E forward', n1(s.fpe));
      add('PEG', n2(s.peg)); add('Price / sales', n1(s.ps)); add('Price / book', n1(s.pb));
      add('Dividend yield', s.divy ? (s.divy * 100).toFixed(2) + '%' : 'none');
      add('Beta', n2(s.beta));
      add('ROE', fract(s.roe)); add('Net margin', fract(s.margin));
      add('Revenue growth', fract(s.rev_growth)); add('Earnings growth', fract(s.earn_growth));
      add('Debt / equity', n1(s.de)); add('Free cash flow', big(s.fcf));
      add('Next earnings', d.earnings ? shortDate(d.earnings) : null);
    } else if (d.cls === 'fund') {
      add('Fund assets', cap(s.fund_assets));
      add('Expense ratio', s.expense_ratio != null ? (s.expense_ratio * 100).toFixed(2) + '%' : null);
      add('Category', d.profile && d.profile.category);
      add('NAV', money(s.nav));
      add('YTD return', s.ytd != null ? pct(s.ytd * 100) : null);
      add('Dividend yield', s.divy ? (s.divy * 100).toFixed(2) + '%' : null);
      add('Beta', n2(s.beta));
      add('Market cap', cap(s.mcap));
    } else {
      add('Market cap', cap(s.mcap));
      add('Beta', n2(s.beta));
    }
    add('Volume', big(s.vol)); add('Avg volume', big(s.avgvol));
    add('Volatility 1Y', s.vol_1y != null ? n1(s.vol_1y) + '%' : null);
    add('Drawdown 1Y', s.max_dd_1y != null ? n1(s.max_dd_1y) + '%' : null);

    const grid = rows.map(([k, v]) =>
      `<div class="stat"><span class="k">${esc(k)}</span><span class="v">${esc(v)}</span></div>`).join('');

    let range = '';
    const hi = s.hi52, lo = s.lo52, px = p.last;
    if (hi && lo && px && hi > lo) {
      const pos = Math.max(0, Math.min(100, (px - lo) / (hi - lo) * 100));
      range = `<div class="range52">
        <div class="r52-cap"><span>52-week range</span><span>${pos.toFixed(0)}% of range</span></div>
        <div class="bar52"><i style="left:${pos}%"></i></div>
        <div class="r52-labels"><span>${money(lo)}</span><span>${money(hi)}</span></div>
      </div>`;
    }
    return `<div class="sect">
      <h3 class="sect-title">The numbers</h3>
      <div class="statgrid">${grid}</div>
      ${range}
    </div>`;
  }

  function targetHTML(d) {
    const a = d.analyst || {};
    const px = (d.price || {}).last;
    if (d.cls !== 'stock' || !a.target_mean || !px) return '';
    const lo = a.target_low || a.target_mean, hi = a.target_high || a.target_mean;
    const lo2 = Math.min(lo, px), hi2 = Math.max(hi, px), span = (hi2 - lo2) || 1;
    const at = v => ((v - lo2) / span * 100).toFixed(1);
    const trend = a.trend || {};
    const rows = [['Strong buy', 'strongBuy'], ['Buy', 'buy'], ['Hold', 'hold'], ['Sell', 'sell'], ['Strong sell', 'strongSell']];
    const maxN = Math.max(1, ...rows.map(r => trend[r[1]] || 0));
    const dist = rows.map(([label, k]) => {
      const n = trend[k] || 0;
      return `<div class="dist-row"><span>${label}</span>
        <span class="dist-bar"><i style="width:${(n / maxN * 100).toFixed(0)}%"></i></span>
        <span class="n">${n}</span></div>`;
    }).join('');
    const upTxt = a.upside == null ? '' : `<span class="${a.upside >= 0 ? 'up' : 'down'}" style="font-weight:700">${a.upside >= 0 ? '+' : ''}${n1(a.upside)}%</span>`;
    return `<div class="sect">
      <h3 class="sect-title">Street view</h3>
      <div class="tgt-head">
        <span class="tgt-big">${money(a.target_mean)}</span>
        <span class="tgt-sub">mean target ${upTxt}</span>
        <span class="tgt-sub" style="margin-left:auto">${a.n || '—'} analysts · ${esc((a.key || 'n/a').replace(/_/g, ' '))}</span>
      </div>
      <div class="tgt-bar">
        <span class="seg" style="left:${at(lo)}%;width:${(at(hi) - at(lo)).toFixed(1)}%"></span>
        <span class="tgt-mark" style="left:${at(a.target_mean)}%"></span>
        <span class="tgt-mark px" style="left:${at(px)}%"></span>
      </div>
      <div class="tgt-labels"><span>${money(lo)}</span><span>${money(a.target_mean)}</span><span>${money(hi)}</span></div>
      <div class="dist">${dist}</div>
    </div>`;
  }

  function newsHTML(d) {
    const items = (d.news || []).slice(0, 10);
    const head = (label) => `<div class="sect-head">
        <h3 class="sect-title" style="margin:0">${label}</h3>
        <button class="sect-link js-newsroom">News room →</button>
      </div>`;
    if (!items.length) {
      return `<div class="sect">${head('News tape')}
        <p class="news-empty">No fresh headlines on this instrument right now.</p></div>`;
    }
    return `<div class="sect">
      ${head(`News behind the move · ${items.length} latest`)}
      ${items.map(it => {
        const cls = it.s > 0.18 ? 'pos' : it.s < -0.18 ? 'neg' : 'neu';
        return `<div class="news-row">
          <button class="news-item" data-link="${esc(it.link)}" data-title="${esc(it.title)}"
              data-ts="${it.ts || 0}" data-src="${esc(it.publisher || 'Yahoo Finance')}" data-s="${it.s || 0}">
            <span class="news-meta"><i class="sdot ${cls}"></i><span class="news-src">${esc(it.publisher || 'News')}</span><span>·</span><span>${ago(it.ts)}</span></span>
            <span class="news-title">${esc(it.title)}</span>
          </button>
          <a class="news-out" href="${esc(it.link)}" target="_blank" rel="noopener noreferrer"
             aria-label="Open original article on ${esc(it.publisher || 'source')}">↗</a>
        </div>`;
      }).join('')}
    </div>`;
  }


  // ---------- charts ----------
  function tzOffsetSec(tz, ts) {
    try {
      const parts = new Intl.DateTimeFormat('en-GB', {
        timeZone: tz, year: 'numeric', month: '2-digit', day: '2-digit',
        hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false,
      }).formatToParts(new Date(ts * 1000)).reduce((a, p) => { a[p.type] = p.value; return a; }, {});
      const asUTC = Date.UTC(+parts.year, +parts.month - 1, +parts.day,
        (+parts.hour) % 24, +parts.minute, +parts.second);
      return Math.round((asUTC - Math.floor(ts) * 1000) / 1000);
    } catch (e) { return 0; }
  }

  function chartBase(el) {
    return {
      width: el.clientWidth, height: el.clientHeight,
      layout: { background: { type: 'solid', color: 'transparent' }, textColor: '#6b7487', fontSize: 10,
        fontFamily: '-apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif' },
      grid: { vertLines: { color: 'rgba(17,24,39,.06)' }, horzLines: { color: 'rgba(17,24,39,.06)' } },
      rightPriceScale: { borderVisible: false },
      timeScale: { borderVisible: false },
      crosshair: { mode: LightweightCharts.CrosshairMode.Normal,
        vertLine: { color: 'rgba(17,24,39,.25)', labelBackgroundColor: '#111827' },
        horzLine: { color: 'rgba(17,24,39,.25)', labelBackgroundColor: '#111827' } },
      handleScale: false,
    };
  }

  function drawChart() {
    const d = S.detail, el = $('#chart');
    if (!d || !el) return;
    if (S.chart) { try { S.chart.remove(); } catch (e) {} S.chart = null; }
    const c = (d.charts || {})[S.range];
    if (!c || !c.bars || !c.bars.length) {
      el.innerHTML = '<div class="chart-empty">No chart data in this window</div>';
      return;
    }
    const intraday = S.range === '1d' || S.range === '5d';
    const off = intraday ? tzOffsetSec(c.tz || 'America/New_York', c.bars[Math.floor(c.bars.length / 2)].t) : 0;
    const bars = c.bars.map(b => ({ ...b, t: b.t + off }));
    const chart = LightweightCharts.createChart(el, Object.assign(chartBase(el), {
      rightPriceScale: { borderVisible: false, scaleMargins: { top: .07, bottom: .24 } },
      timeScale: { borderVisible: false, timeVisible: intraday, secondsVisible: false, rightOffset: 2, barSpacing: 6 },
      localization: { priceFormatter: v => '$' + Number(v).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 }) },
    }));
    const candle = chart.addCandlestickSeries({
      upColor: '#16a34a', downColor: '#dc2626', borderVisible: false, wickUpColor: '#16a34a', wickDownColor: '#dc2626',
    });
    candle.setData(bars.map(b => ({ time: b.t, open: b.o, high: b.h, low: b.l, close: b.c })));
    const vol = chart.addHistogramSeries({ priceScaleId: 'vol', priceFormat: { type: 'volume' },
      lastValueVisible: false, priceLineVisible: false });
    chart.priceScale('vol').applyOptions({ scaleMargins: { top: .82, bottom: 0 } });
    vol.setData(bars.map(b => ({ time: b.t, value: b.v,
      color: b.c >= b.o ? 'rgba(22,163,74,.20)' : 'rgba(220,38,38,.20)' })));
    chart.timeScale().fitContent();
    S.chart = chart;
  }

  function drawRelChart(d) {
    const el = $('#relchart');
    const primary = (d.benchmarks || [])[0];
    const bars = ((d.charts || {})['1y'] || {}).bars;
    if (!el || !primary || !bars || !bars.length) {
      if (el) el.remove();
      return;
    }
    if (S.relChart) { try { S.relChart.remove(); } catch (e) {} S.relChart = null; }
    const n = Math.min(bars.length, primary.c.length);
    const a = bars.slice(-n), b = primary.c.slice(-n), bt = primary.t.slice(-n);
    const a0 = a[0].c, b0 = b[0];
    if (!a0 || !b0) { el.remove(); return; }
    const asset = a.map((x, i) => ({ time: x.t, value: +(x.c / a0 * 100).toFixed(2) }));
    const bench = a.map((x, i) => ({ time: x.t, value: +(b[i] / b0 * 100).toFixed(2) }));
    const chart = LightweightCharts.createChart(el, Object.assign(chartBase(el), {
      timeScale: { borderVisible: false, timeVisible: false, rightOffset: 1 },
      localization: { priceFormatter: v => Number(v).toFixed(0) },
    }));
    const s1 = chart.addLineSeries({ color: '#1d4ed8', lineWidth: 2, priceLineVisible: false, lastValueVisible: false });
    const s2 = chart.addLineSeries({ color: '#6b7487', lineWidth: 2, lineStyle: LightweightCharts.LineStyle.Dashed,
      priceLineVisible: false, lastValueVisible: false });
    s1.setData(asset);
    s2.setData(bench);
    chart.timeScale().fitContent();
    S.relChart = chart;
  }

  // ---------- news room ----------
  const NR = { open: false, items: [], filter: 'all', loaded: 0, reading: false, current: null };

  function openNews(filter) {
    NR.open = true;
    if (filter) NR.filter = filter;
    $('#scrim').classList.add('open');
    $('#newsroom').classList.add('open');
    $('#newsroom').setAttribute('aria-hidden', 'false');
    document.body.classList.add('locked');
    if (!NR.items.length || Date.now() / 1000 - NR.loaded > 120) loadNews();
    else renderNewsList();
  }

  function closeNews() {
    NR.open = false;
    $('#scrim').classList.remove('open');
    $('#newsroom').classList.remove('open');
    $('#newsroom').setAttribute('aria-hidden', 'true');
    if (!dossier.classList.contains('open')) document.body.classList.remove('locked');
    setTimeout(() => { if (!NR.open) { NR.reading = false; $('#nr-views').classList.remove('reading'); NR.current = null; } }, 480);
  }

  async function loadNews() {
    $('#nr-list').innerHTML = newsSkeleton();
    try {
      const r = await fetch('/api/news', { cache: 'no-store' });
      const d = await r.json();
      NR.items = d.items || [];
      NR.loaded = Date.now() / 1000;
    } catch (e) { NR.items = []; }
    renderNewsList();
  }

  function renderNewsList() {
    const f = NR.filter;
    const items = NR.items.filter(it => f === 'all' || (it.classes || []).includes(f));
    $$('#nr-filters .chip').forEach(c => c.classList.toggle('on', c.dataset.cls === f));
    if (!items.length) {
      $('#nr-list').innerHTML = '<p class="news-empty" style="padding:22px 0">No stories in this lane right now.</p>';
      return;
    }
    $('#nr-list').innerHTML = items.slice(0, 70).map((it, i) => {
      const tone = it.tone || 0;
      const cls = tone > 0.18 ? 'pos' : tone < -0.18 ? 'neg' : 'neu';
      const tags = (it.classes || []).map(c => `<span class="nr-tag">${CLASS_LABEL[c] || c}</span>`).join('');
      return `<button class="nr-item" data-id="${it.id}" style="--i:${i}">
        <div class="nr-item-top"><span>${esc((it.feeds || ['Wire'])[0])}</span><i class="sdot ${cls}"></i><span>${ago(it.ts)}</span></div>
        <div class="nr-item-title">${esc(it.title)}</div>
        ${it.summary ? `<div class="nr-item-sum">${esc(it.summary)}</div>` : ''}
        <div class="nr-tags">${tags}</div>
      </button>`;
    }).join('');
  }

  function newsSkeleton() {
    return Array.from({ length: 6 }).map(() =>
      `<div style="padding:16px 0;border-bottom:1px solid var(--line)">
        <div class="sk" style="height:11px;width:28%"></div>
        <div class="sk" style="height:16px;width:88%;margin-top:10px"></div>
        <div class="sk" style="height:12px;width:64%;margin-top:8px"></div>
      </div>`).join('');
  }

  async function openArticle(item) {
    if (!NR.open) openNews();
    NR.reading = true;
    NR.current = item;
    const views = $('#nr-views');
    const read = $('#nr-read');
    read.innerHTML = articleSkeleton(item);
    views.classList.add('reading');
    read.scrollTop = 0;
    try {
      const r = await fetch('/api/article?url=' + encodeURIComponent(item.link), { cache: 'no-store' });
      const a = await r.json();
      if (NR.current !== item) return;
      read.innerHTML = articleHTML(item, a);
    } catch (e) {
      read.innerHTML = articleHTML(item, { unavailable: true, reason: 'fetch failed' });
    }
    const b = $('#art-back');
    if (b) b.addEventListener('click', () => backToList());
  }

  function articleSkeleton(item) {
    return `<div class="art-top">
        <button class="art-back" id="art-back">← News room</button>
      </div>
      <div class="art-meta"><span>${esc(item.publisher || item.src || 'Yahoo Finance')}</span></div>
      <h2 class="art-title">${esc(item.title || '')}</h2>
      <div class="art-body">
        <div class="sk" style="height:15px;width:96%;margin-top:18px"></div>
        <div class="sk" style="height:15px;width:90%;margin-top:10px"></div>
        <div class="sk" style="height:15px;width:94%;margin-top:10px"></div>
        <div class="sk" style="height:15px;width:72%;margin-top:10px"></div>
      </div>`;
  }


  function articleHTML(item, a) {
    const tone = (item.s != null ? item.s : (item.tone || 0));
    const cls = tone > 0.18 ? 'pos' : tone < -0.18 ? 'neg' : 'neu';
    const toneTxt = cls === 'pos' ? 'Positive tone' : cls === 'neg' ? 'Negative tone' : 'Neutral tone';
    const ts = a.published || item.ts || 0;
    const src = item.publisher || item.src || 'Yahoo Finance';
    const paras = a.paragraphs || [];
    const sum = a.unavailable ? (a.summary || item.summary || '') : '';
    let note = '';
    if (a.unavailable) {
      note = a.reason === 'external'
        ? `This story is published on ${a.host || 'the source site'}. Open it there to read the full article.`
        : 'The full text could not be loaded here. Open the original to read it.';
    } else if (paras.length < 2) {
      note = 'Short preview. The full story is at the source.';
    }
    const cta = (a.unavailable || paras.length < 2)
      ? `<a class="art-cta" href="${esc(item.link)}" target="_blank" rel="noopener noreferrer">Read on ${esc(src)} ↗</a>` : '';
    const body = paras.length ? `<div class="art-body">${paras.map(p => `<p>${esc(p)}</p>`).join('')}</div>` : '';
    return `<div class="art-top">
        <button class="art-back" id="art-back">← News room</button>
        <a class="art-orig" href="${esc(item.link)}" target="_blank" rel="noopener noreferrer">Open original ↗</a>
      </div>
      <div class="art-meta"><i class="sdot ${cls}"></i><span>${esc(src)}</span>
        ${ts ? `<span>·</span><span>${ago(ts)}</span>` : ''}
        <span>·</span><span>${toneTxt}</span>
        ${a.read_min ? `<span>·</span><span>${a.read_min} min read</span>` : ''}</div>
      <h2 class="art-title">${esc(item.title || a.title || '')}</h2>
      ${sum ? `<p class="art-sum">${esc(sum)}</p>` : ''}
      ${note ? `<div class="art-note">${esc(note)}</div>` : ''}
      ${cta}
      ${body}`;
  }


  function backToList() {
    NR.reading = false;
    $('#nr-views').classList.remove('reading');
    setTimeout(() => { if (!NR.reading) NR.current = null; }, 420);
  }

  // ---------- search ----------
  const SQ = { items: [], inds: [], sel: -1, open: false, timer: 0, q: '' };

  function mark(text, q) {
    const t = String(text == null ? '' : text);
    const i = t.toLowerCase().indexOf(q.toLowerCase());
    if (!q || i < 0) return esc(t);
    return esc(t.slice(0, i)) + '<mark>' + esc(t.slice(i, i + q.length)) + '</mark>' + esc(t.slice(i + q.length));
  }

  function sugEls() { return Array.from(document.querySelectorAll('#sug .sug-item')); }

  function paintSel() {
    sugEls().forEach((el, i) => el.classList.toggle('on', i === SQ.sel));
    const el = sugEls()[SQ.sel];
    if (el) el.scrollIntoView({ block: 'nearest' });
  }

  function renderSug(out) {
    SQ.items = out.items || [];
    SQ.inds = out.industries || [];
    SQ.sel = -1;
    if (!SQ.items.length && !SQ.inds.length) {
      $('#sug').innerHTML = `<div class="sug-empty">No match for "${esc(SQ.q)}"</div>`;
      return;
    }
    const assetsHtml = SQ.items.map((it, i) => `
      <button class="sug-item" role="option" data-kind="asset" data-i="${i}">
        <span class="logo">${logoInner(it.symbol)}</span>
        <span class="sug-main">
          <span class="sug-sym">${mark(it.symbol, SQ.q)}</span><span class="sug-nm">${mark(it.name, SQ.q)}</span>
          <span class="sug-meta">${CLASS_LABEL[it.cls] || it.cls}${it.sector ? ' · ' + esc(it.sector) : ''}${it.sub ? ' · ' + esc(it.sub) : ''}</span>
        </span>
        <span class="sug-val"><b>${money(it.price) || ''}</b><span class="${it.chg >= 0 ? 'up' : 'down'}">${pct(it.chg)}</span></span>
      </button>`).join('');
    const indHtml = SQ.inds.map((ind, i) => `
      <button class="sug-item ind-sug" role="option" data-kind="ind" data-i="${i}">
        <svg class="sug-ic" viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="1.5"><rect x="4" y="4" width="7" height="7" rx="1.5"/><rect x="13" y="4" width="7" height="7" rx="1.5"/><rect x="4" y="13" width="7" height="7" rx="1.5"/><rect x="13" y="13" width="7" height="7" rx="1.5"/></svg>
        <span class="sug-main"><span class="sug-sym">${mark(ind.name, SQ.q)}</span>
          <span class="sug-meta">${ind.kind === 'sector' ? 'Industry' : 'Sub-industry'}</span></span>
        <span class="sug-count">${ind.count} stocks</span>
      </button>`).join('');
    $('#sug').innerHTML = assetsHtml + indHtml;
  }

  function openSug() {
    SQ.open = true;
    $('#sug').hidden = false;
    $('#q').setAttribute('aria-expanded', 'true');
  }
  function closeSug() {
    SQ.open = false;
    SQ.sel = -1;
    $('#sug').hidden = true;
    $('#q').setAttribute('aria-expanded', 'false');
  }

  async function searchNow(q) {
    SQ.q = q;
    if (!q.trim()) { closeSug(); return; }
    try {
      const r = await fetch('/api/search?q=' + encodeURIComponent(q), { cache: 'no-store' });
      const d = await r.json();
      if (SQ.q !== q) return;
      renderSug(d);
      openSug();
      SQ.sel = sugEls().length ? 0 : -1;
      paintSel();
    } catch (e) { closeSug(); }
  }

  async function pickAsset(it) {
    const sel = window.CSS && CSS.escape ? CSS.escape(it.symbol) : it.symbol;
    const inBoard = !!document.querySelector('.row[data-sym="' + sel + '"]');
    if (!inBoard) {
      S.sec = ''; S.sub = ''; S.screen = ''; S.cls = 'all'; S.sel = null; S.detail = null;
      await loadBoard(false, false, true);
    }
    select(it.symbol, it.cls);
  }

  function pickSug(i) {
    const el = sugEls()[i];
    if (!el) return;
    const kind = el.dataset.kind;
    const idx = +el.dataset.i;
    closeSug();
    $('#q').value = '';
    SQ.q = '';
    $('#q').blur();
    if (kind === 'asset') { pickAsset(SQ.items[idx]); return; }
    const ind = SQ.inds[idx];
    if (ind.kind === 'sector') { S.sec = ind.name; S.sub = ''; }
    else { S.sec = ''; S.sub = ind.name; }
    S.screen = ''; S.cls = 'stock'; S.detail = null;
    loadBoard(false, true);
    const w = document.querySelector('.wrap');
    if (w) window.scrollTo({ top: w.getBoundingClientRect().top + window.scrollY - 72, behavior: 'smooth' });
  }

  // ---------- wiring ----------
  function bind() {
    $('#tf').addEventListener('click', (e) => {
      const b = e.target.closest('button[data-tf]');
      if (!b || b.dataset.tf === S.tf) return;
      S.tf = b.dataset.tf;
      $$('#tf button').forEach(x => {
        x.classList.toggle('on', x === b);
        x.setAttribute('aria-selected', x === b ? 'true' : 'false');
      });
      S.detail = null;
      loadBoard(false, true);
    });

    $('#classes').addEventListener('click', (e) => {
      const b = e.target.closest('.ctab');
      if (!b || b.dataset.cls === S.cls) return;
      S.cls = b.dataset.cls;
      S.sec = ''; S.sub = ''; S.screen = '';
      S.detail = null;
      loadBoard(false, true);
    });

    $('#inds-grid').addEventListener('click', (e) => {
      const b = e.target.closest('.ind');
      if (!b) return;
      const sec = b.dataset.sec;
      if (S.sec === sec) { S.sec = ''; S.sub = ''; }
      else { S.sec = sec; S.sub = ''; S.screen = ''; S.cls = 'stock'; }
      S.detail = null;
      loadBoard(false, true);
    });
    $('#screens').addEventListener('click', (e) => {
      const b = e.target.closest('[data-screen]');
      if (!b) return;
      S.screen = S.screen === b.dataset.screen ? '' : b.dataset.screen;
      if (S.screen) { S.sec = ''; S.sub = ''; S.cls = 'stock'; }
      S.detail = null;
      loadBoard(false, true);
    });
    $('#subs').addEventListener('click', (e) => {
      const b = e.target.closest('[data-sub]');
      if (!b) return;
      S.sub = b.dataset.sub || '';
      S.detail = null;
      loadBoard(false, true);
    });
    $('#filterbar').addEventListener('click', (e) => {
      const b = e.target.closest('[data-clear]');
      if (!b) return;
      const k = b.dataset.clear;
      if (k === 'all') { S.sec = ''; S.sub = ''; S.screen = ''; S.cls = 'all'; }
      else if (k === 'sec') { S.sec = ''; S.sub = ''; }
      else if (k === 'sub') { S.sub = ''; }
      else if (k === 'screen') { S.screen = ''; }
      S.detail = null;
      loadBoard(false, true);
    });
    boardEl.addEventListener('click', (e) => {
      const li = e.target.closest('.row');
      if (li) select(li.dataset.sym, li.dataset.cls);
    });
    boardEl.addEventListener('keydown', (e) => {
      if (e.key === 'Enter' || e.key === ' ') {
        const li = e.target.closest('.row');
        if (li) { e.preventDefault(); select(li.dataset.sym, li.dataset.cls); }
      }
    });
    const qEl = $('#q');
    qEl.addEventListener('input', () => {
      const v = qEl.value;
      clearTimeout(SQ.timer);
      if (!v.trim()) { closeSug(); return; }
      SQ.timer = setTimeout(() => searchNow(v), 110);
    });
    qEl.addEventListener('keydown', (e) => {
      const els = sugEls();
      if (e.key === 'ArrowDown') { e.preventDefault(); if (SQ.open && els.length) { SQ.sel = Math.min(els.length - 1, SQ.sel + 1); paintSel(); } }
      else if (e.key === 'ArrowUp') { e.preventDefault(); if (SQ.open && els.length) { SQ.sel = Math.max(0, SQ.sel - 1); paintSel(); } }
      else if (e.key === 'Enter') { e.preventDefault(); if (SQ.open && SQ.sel >= 0) pickSug(SQ.sel); }
      else if (e.key === 'Escape') { closeSug(); qEl.blur(); }
    });
    qEl.addEventListener('focus', () => { if (qEl.value.trim()) searchNow(qEl.value); });
    $('#sug').addEventListener('mousedown', (e) => {
      const el = e.target.closest('.sug-item');
      if (!el) return;
      e.preventDefault();
      pickSug(sugEls().indexOf(el));
    });
    document.addEventListener('click', (e) => { if (!e.target.closest('.search')) closeSug(); });
    document.addEventListener('keydown', (e) => {
      const typing = /input|textarea/i.test((document.activeElement || {}).tagName || '');
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') { e.preventDefault(); qEl.focus(); qEl.select(); }
      else if (e.key === '/' && !typing) { e.preventDefault(); qEl.focus(); }
    });

    $('#back').addEventListener('click', closeSheet);
    $('#close').addEventListener('click', closeSheet);
    document.addEventListener('keydown', (e) => {
      if (e.key !== 'Escape') return;
      if (document.activeElement === $('#q')) return;
      if (NR.open) { if (NR.reading) backToList(); else closeNews(); }
      else closeSheet();
    });

    $('#news-btn').addEventListener('click', () => NR.open ? closeNews() : openNews());
    $('#scrim').addEventListener('click', closeNews);
    $('#nr-close').addEventListener('click', closeNews);
    $('#nr-refresh').addEventListener('click', loadNews);
    $('#nr-filters').addEventListener('click', (e) => {
      const c = e.target.closest('.chip');
      if (!c) return;
      NR.filter = c.dataset.cls;
      renderNewsList();
    });
    $('#nr-list').addEventListener('click', (e) => {
      const b = e.target.closest('.nr-item');
      if (!b) return;
      const it = NR.items.find(x => x.id === b.dataset.id);
      if (it) openArticle(it);
    });
    bodyEl.addEventListener('click', (e) => {
      if (e.target.closest('.js-newsroom')) { openNews('all'); return; }
      const b = e.target.closest('.news-item');
      if (!b) return;
      e.preventDefault();
      openArticle({ title: b.dataset.title, link: b.dataset.link, ts: +b.dataset.ts,
        publisher: b.dataset.src, s: +b.dataset.s });
    });

    window.addEventListener('resize', () => {
      const c = $('#chart');
      if (S.chart && c) S.chart.applyOptions({ width: c.clientWidth });
      const rc = $('#relchart');
      if (S.relChart && rc) S.relChart.applyOptions({ width: rc.clientWidth });
    });
  }

  // ---------- podcast ----------
  const POD = { ep: null, eps: [], audio: null, panel: null, playing: false, docked: false };

  const fmtT = s => {
    s = Math.max(0, Math.floor(s || 0));
    return Math.floor(s / 60) + ':' + String(s % 60).padStart(2, '0');
  };
  function podDateLabel(d) {
    try {
      return new Intl.DateTimeFormat('en-GB', { timeZone: 'Europe/Dublin', weekday: 'short', day: 'numeric', month: 'short' })
        .format(new Date((d || '') + 'T12:00:00Z'));
    } catch (e) { return d || ''; }
  }
  const podGlyph = playing => playing
    ? '<path d="M7 5h3.4v14H7zM13.6 5H17v14h-3.4z" fill="currentColor"/>'
    : '<path d="M8 5v14l11-7z" fill="currentColor"/>';
  const podSvg = (playing, size) => '<svg viewBox="0 0 24 24" width="' + size + '" height="' + size + '" aria-hidden="true">' + podGlyph(playing) + '</svg>';

  function podHead(ep) {
    $('#pod-date').textContent = podDateLabel(ep.date);
    $('#pod-ep').textContent = ep.title || '';
    $('#pod-bullets').innerHTML = (ep.summary || []).slice(0, 3).map(s => '<li>' + esc(s) + '</li>').join('');
    $('#pod-dur').textContent = fmtT(ep.duration);
    $('#pod-n').textContent = POD.eps.length > 1 ? ' · ' + POD.eps.length : '';
    $('#pod-eps-btn').style.display = POD.eps.length > 1 ? '' : 'none';
    $('#dock-t').textContent = ep.title || ep.show;
    $('#dock-s').textContent = ep.show + ' · ' + podDateLabel(ep.date);
    if ('mediaSession' in navigator) {
      try {
        navigator.mediaSession.metadata = new MediaMetadata({
          title: ep.title || ep.show, artist: ep.show, album: 'StockScope',
        });
      } catch (e) {}
    }
  }

  function podTranscriptHTML(ep) {
    const lines = ep.lines || [];
    if (!lines.length) return '<p class="pod-note">No transcript for this episode yet.</p>';
    return '<h3>Transcript · click a line to jump there</h3>' + lines.map((l, i) =>
      '<button class="tr-line" data-i="' + i + '" data-t="' + (l.t0 || 0) + '">' +
      '<span class="tr-who">' + esc(l.name || (l.s === 'A' ? 'Maya' : 'Daniel')) + '</span>' +
      '<span class="tr-txt">' + esc(l.t) + '</span></button>').join('');
  }

  function podEpisodesHTML() {
    return '<h3>Episodes</h3>' + POD.eps.map(e =>
      '<button class="ep-item' + (POD.ep && e.date === POD.ep.date ? ' on' : '') + '" data-date="' + esc(e.date) + '">' +
      '<span><b>' + esc(e.title) + '</b><span class="ep-sub">' + podDateLabel(e.date) + ' · ' + fmtT(e.duration) + '</span></span>' +
      '<span class="ep-play">' + (POD.ep && e.date === POD.ep.date && POD.playing ? '❙❙' : '▶') + '</span></button>').join('');
  }

  function podRenderPanel() {
    const p = $('#pod-panel');
    if (!POD.panel || !POD.ep) { p.hidden = true; p.innerHTML = ''; return; }
    p.hidden = false;
    p.innerHTML = POD.panel === 'script' ? podTranscriptHTML(POD.ep) : podEpisodesHTML();
    $('#pod-script-btn').classList.toggle('on', POD.panel === 'script');
    $('#pod-eps-btn').classList.toggle('on', POD.panel === 'episodes');
  }

  function podIcons() {
    $('#pod-play').innerHTML = podSvg(POD.playing, 18);
    $('#dock-btn').innerHTML = podSvg(POD.playing, 16);
    $('#pod-play').setAttribute('aria-label', POD.playing ? 'Pause' : 'Play episode');
    $('#dock-btn').setAttribute('aria-label', POD.playing ? 'Pause' : 'Play');
  }

  function podPaint() {
    const a = POD.audio;
    const dur = (a && isFinite(a.duration) && a.duration) || (POD.ep && POD.ep.duration) || 0;
    const cur = (a && a.currentTime) || 0;
    const r = dur ? Math.min(100, cur / dur * 100) : 0;
    $('#pod-fill').style.width = r + '%';
    $('#dock-fill').style.width = r + '%';
    $('#pod-cur').textContent = fmtT(cur);
    $('#dock-time').textContent = fmtT(cur);
    if (dur) $('#pod-dur').textContent = fmtT(dur);
    // highlight the line being spoken when the transcript is open
    if (POD.panel === 'script' && POD.ep && POD.ep.lines) {
      let idx = -1;
      POD.ep.lines.forEach((l, i) => { if ((l.t0 || 0) <= cur + 0.15) idx = i; });
      if (idx !== POD._li) {
        POD._li = idx;
        $$('#pod-panel .tr-line').forEach((el, i) => el.classList.toggle('on', i === idx));
      }
    }
  }

  function podSet(ep) {
    const a = POD.audio;
    $('#pod').hidden = false;
    POD.ep = ep;
    POD._li = -1;
    a.pause();
    a.src = ep.audio;
    a.load();
    podHead(ep);
    podRenderPanel();
    podIcons();
    podPaint();
  }

  async function podPlay() {
    if (!POD.audio || !POD.ep) return;
    try { await POD.audio.play(); } catch (e) {}
  }

  function podToggle() {
    if (!POD.audio) return;
    if (POD.audio.paused) podPlay(); else POD.audio.pause();
  }

  async function podLoad() {
    try {
      const r = await fetch('/api/podcast', { cache: 'no-store' });
      const d = await r.json();
      if (!d.latest) { $('#pod').hidden = true; return; }
      POD.eps = d.episodes || [];
      podSet(d.latest);
    } catch (e) { $('#pod').hidden = true; }
  }

  async function podPick(date) {
    if (POD.ep && POD.ep.date === date) {
      if (POD.audio.paused) podPlay(); else POD.audio.pause();
      return;
    }
    try {
      const r = await fetch('/api/podcast?date=' + encodeURIComponent(date), { cache: 'no-store' });
      const d = await r.json();
      if (!d.latest) return;
      POD.eps = d.episodes || POD.eps;
      podSet(d.latest);
      podPlay();
    } catch (e) {}
  }

  function podSeek(e, el) {
    const a = POD.audio;
    if (!a) return;
    const box = el.getBoundingClientRect();
    const ratio = Math.max(0, Math.min(1, (e.clientX - box.left) / box.width));
    const dur = (isFinite(a.duration) && a.duration) || (POD.ep && POD.ep.duration) || 0;
    if (dur) { a.currentTime = ratio * dur; podPaint(); }
  }

  function bindPodcast() {
    const a = $('#pod-audio');
    POD.audio = a;
    if (!a) return;

    a.addEventListener('play', () => {
      POD.playing = true;
      podIcons();
      POD.docked = true;
      $('#dock').hidden = false;
      document.body.classList.add('has-dock');
      if (POD.panel === 'episodes') podRenderPanel();
    });
    a.addEventListener('pause', () => {
      POD.playing = false;
      podIcons();
      if (POD.panel === 'episodes') podRenderPanel();
    });
    a.addEventListener('ended', () => {
      POD.playing = false;
      podIcons();
    });
    a.addEventListener('loadedmetadata', podPaint);
    a.addEventListener('timeupdate', podPaint);
    a.addEventListener('durationchange', podPaint);

    $('#pod-play').addEventListener('click', podToggle);
    $('#dock-btn').addEventListener('click', podToggle);
    $('#dock-x').addEventListener('click', () => {
      a.pause();
      $('#dock').hidden = true;
      document.body.classList.remove('has-dock');
    });
    $('#dock-b15').addEventListener('click', () => { a.currentTime = Math.max(0, a.currentTime - 15); });
    $('#dock-f15').addEventListener('click', () => { a.currentTime = Math.min((a.duration || 0) || a.currentTime + 15, a.currentTime + 15); });

    $('#pod-bar').addEventListener('click', (e) => podSeek(e, $('#pod-bar')));
    $('#dock .dock-bar').addEventListener('click', (e) => podSeek(e, e.currentTarget));

    $('#pod-script-btn').addEventListener('click', () => {
      POD.panel = POD.panel === 'script' ? null : 'script';
      podRenderPanel();
    });
    $('#pod-eps-btn').addEventListener('click', () => {
      POD.panel = POD.panel === 'episodes' ? null : 'episodes';
      podRenderPanel();
    });
    $('#pod-panel').addEventListener('click', (e) => {
      const tr = e.target.closest('.tr-line');
      if (tr) {
        const t = +tr.dataset.t || 0;
        a.currentTime = t;
        podPlay();
        podPaint();
        return;
      }
      const ep = e.target.closest('.ep-item');
      if (ep) podPick(ep.dataset.date);
    });

    if ('mediaSession' in navigator) {
      try {
        navigator.mediaSession.setActionHandler('play', podPlay);
        navigator.mediaSession.setActionHandler('pause', () => a.pause());
        navigator.mediaSession.setActionHandler('seekbackward', () => { a.currentTime = Math.max(0, a.currentTime - 15); });
        navigator.mediaSession.setActionHandler('seekforward', () => { a.currentTime = a.currentTime + 15; });
      } catch (e) {}
    }
  }

  function refreshTick() {
    loadBoard(false).then(() => {
      if (S.sel && S.detail) fetchDetail(S.sel, S.selCls, true);
    });
  }

  bind();
  bindPodcast();
  loadBoard(true);
  podLoad();
  setInterval(refreshTick, 60000);
})();
