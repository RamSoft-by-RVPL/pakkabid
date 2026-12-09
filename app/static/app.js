(() => {
  const $ = (s, el = document) => el.querySelector(s);
  const view = $('#view');
  const notice = $('#notice');
  const tip = $('#tip');
  const panel = $('#sheet');
  const esc = (v) => String(v ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const plural = (n, one, many) => `${n} ${n === 1 || n === '1' ? one : many || one + 's'}`;
  const low = (s) => (/^[A-Z][a-z]/.test(s) ? s[0].toLowerCase() + s.slice(1) : s);
  const join = (a) => (a.length < 2 ? a.join('') : `${a.slice(0, -1).join(', ')} and ${a[a.length - 1]}`);
  const one = (s) => String(s ?? '').replace(/\b1 (years|units|days|hours)\b/g, (m, w) => `1 ${w.slice(0, -1)}`);

  const ORDER = ['eligible', 'eligible_with_exemption', 'needs_review', 'not_eligible'];
  const VERDICT = {
    eligible: { chip: 'Can bid', tone: 'go', icon: 'pass' },
    eligible_with_exemption: { chip: 'Waiver', tone: 'wv', icon: 'exempt' },
    needs_review: { chip: 'Check first', tone: 'rv', icon: 'review' },
    not_eligible: { chip: 'Cannot bid', tone: 'no', icon: 'fail' },
  };
  const STATUS = { pass: ['Met', 'go'], fail: ['Not met', 'no'], exempt: ['Waived', 'wv'], review: ['Check', 'rv'] };
  const ICON = {
    pass: '<svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M3.5 8.5l3 3 6-7"/></svg>',
    fail: '<svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" aria-hidden="true"><path d="M4.5 4.5l7 7M11.5 4.5l-7 7"/></svg>',
    exempt: '<svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round" stroke-linecap="round" aria-hidden="true"><path d="M8 1.8l5 2v3.9c0 3-2.1 5.3-5 6.5-2.9-1.2-5-3.5-5-6.500V3.800z"/><path d="M5.8 8.200l1.6 1.6 2.9-3.3"/></svg>',
    review: '<svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" aria-hidden="true"><path d="M5.7 6a2.4 2.4 0 1 1 3.3 2.200c-.7.3-1 .8-1 1.500M8 12.300v.2"/></svg>',
  };
  // GeM's item line is long: a bunch of goods ("Paper A4 , Ball Pen , ... 98 more") or a service with its details
  // ("Security Manpower Service (Version 2.0) - Office/...; Unarmed Security Guard"). Say it short; the full line stays on hover.
  const PLAIN_PART = /^(?:office|office space|commercial|institutions?|residential|outcome based|onsite|offsite|lumpsum based|fixed remuneration|minimum wage|as per .*|any|various|yes|no|not required|others?|na|n\/a|service provider|buyer premises|government (?:office|organi[sz]ation))$/i;
  const itemName = (s) => {
    const t = String(s || '').replace(/^Custom Bid for (?:Services|Goods)\s*-\s*/i, '').trim();
    const all = t.split(/\s+,\s+(?=[A-Za-z0-9])/);
    let first = all[0];
    if (/\s-\s/.test(first)) {
      const [cat, ...rest] = first.split(/\s-\s/);
      const parts = rest.flatMap((x) => x.split(/;\s*/)).map((x) => x.trim()).filter((x) => x && !x.split(/\s*[/,]\s*/).every((w) => PLAIN_PART.test(w)));
      const detail = (parts.find((x) => x.length > 5) || parts[0] || '').replace(/\s*\((?:[^)]{40,})\)/, '');
      first = cat.replace(/\s*\((?:Version|V)\s*[\d.]+\)/i, '').trim() + (detail ? `: ${detail}` : '');
    }
    first = first.replace(/\s*\((?:Q\d|V\d)\)/g, '');
    const more = new Set(all.slice(1).map((x) => x.split(/\s-\s/)[0].trim().toLowerCase())).size;
    return all.length > 1 ? `${first} and ${more === 1 && all.length === 2 ? `${all[1].split(/\s-\s/)[0].replace(/\s*\((?:Q\d|V\d)\)/g, '')}` : `${all.length - 1} more items`}` : first;
  };
  const chip = (text, tone = '') => `<span class="chip ${tone}">${esc(text)}</span>`;

  const inr = (n, short) => {
    n = Number(n);
    // GeM puts a placeholder (₹1, ₹10) where the buyer hides the value: that is not stated, not a figure
    if (!isFinite(n) || n < 100) return '';
    const f = (x) => x.toLocaleString('en-IN', { maximumFractionDigits: x < 10 ? 1 : 0 });
    if (n >= 1e7) return `₹${f(n / 1e7)}${short ? ' Cr' : ' crore'}`;
    if (n >= 1e5) return `₹${f(n / 1e5)}${short ? ' L' : ' lakh'}`;
    return `₹${n.toLocaleString('en-IN')}`;
  };
  const midnight = (d) => new Date(d.getFullYear(), d.getMonth(), d.getDate());
  const when = (iso) => {
    const d = new Date(iso || NaN);
    if (isNaN(d)) return { ok: false, rel: 'date not stated', date: 'Not stated', short: '', soon: false, key: 'zz' };
    const days = Math.round((midnight(d) - midnight(new Date())) / 864e5);
    const past = d < Date.now();
    const rel = past ? 'closed' : days === 0 ? 'today' : days === 1 ? 'tomorrow' : `in ${days} days`;
    return {
      ok: true, d, days, past, rel, soon: !past && days <= 1,
      short: past ? 'closed' : days === 0 ? 'today' : days === 1 ? 'tomorrow' : `${days} days`,
      date: d.toLocaleDateString('en-IN', { day: 'numeric', month: 'short' }),
      dow: d.toLocaleDateString('en-IN', { weekday: 'short' }),
      time: d.toLocaleTimeString('en-IN', { hour: '2-digit', minute: '2-digit', hour12: false }),
      key: String(iso).slice(0, 10),
    };
  };

  const state = { meta: null, profile: null, portfolio: null, portfolioAt: 0, whatif: null, filter: 'all', reason: null, fit: false, q: '', open: new Set(), role: 'bidder' };
  const buyer = () => state.role === 'buyer';

  const api = async (path, body, raw) => {
    let r;
    for (let i = 0; ; i++) {
      try { r = await fetch(path, body === undefined ? {} : { method: 'POST', body: raw ? body : JSON.stringify(body) }); break; }
      catch (err) {
        // the server restarts itself when the engine code changes; wait for it
        if (i >= 30) throw new Error('The app server is not answering. Start it with app/run.sh');
        await new Promise((ok) => setTimeout(ok, 700));
      }
    }
    const j = await r.json().catch(() => ({ error: `Server answered ${r.status}` }));
    if (!r.ok) throw Object.assign(new Error(j.error || `Server answered ${r.status}`), { status: r.status });
    return j;
  };
  const flash = (msg, error) => {
    notice.textContent = msg;
    notice.classList.toggle('error', !!error);
    notice.hidden = !msg;
  };
  const engineNote = (engine) => {
    if (engine === 'sample') flash('Sample mode: the parser is not connected, so this screen runs on one stored tender with stand-in rules.');
    else if (engine === 'parser-only') flash('The tenders are read by the real parser. The eligibility rules are stand-ins until the rules module is connected.');
    else if (!notice.classList.contains('error')) flash('');
  };
  const saveProfile = (p) => {
    state.profile = p;
    localStorage.setItem('tba.profile', JSON.stringify(p));
    const initials = p.name.replace(/\(.*?\)/g, '').trim().split(/\s+/).slice(0, 2).map((w) => w[0]).join('').toUpperCase();
    $('#profileBtn').innerHTML = `<i aria-hidden="true">${esc(initials)}</i><em class="as">Bidding as</em><span>${esc(p.name)}</span>`;
    $('#profileBtn').title = 'Change who is bidding';
    $('#profileBtn').hidden = buyer();
  };
  // The tenders already read are shown at once, from memory or from the last visit, and checked
  // again in the background; the page is redrawn only if something changed.
  const SAVED = 'tba.portfolio';
  const profileKey = () => JSON.stringify(state.profile);
  const keep = (p) => {
    state.portfolio = p; state.portfolioAt = Date.now();
    try { localStorage.setItem(SAVED, JSON.stringify({ key: profileKey(), p })); } catch { /* storage full: memory only */ }
  };
  let refreshing = null;
  const refresh = () => {
    if (refreshing) return refreshing;
    const hash = location.hash, before = JSON.stringify(state.portfolio);
    refreshing = api('/api/portfolio', { profile: state.profile }).then((p) => {
      keep(p);
      if (JSON.stringify(p) !== before && location.hash === hash && !document.querySelector('.sheet:not([hidden])')) route();
    }).catch(() => {}).finally(() => { refreshing = null; });
    return refreshing;
  };
  const portfolio = async (fresh) => {
    if (!state.portfolio) {
      try {
        const saved = JSON.parse(localStorage.getItem(SAVED));
        if (saved && saved.key === profileKey()) { state.portfolio = saved.p; state.portfolioAt = 0; }
      } catch { /* nothing saved */ }
    }
    if (!state.portfolio) {
      view.innerHTML = '<p class="loading">Reading the tenders</p>';
      keep(await api('/api/portfolio', { profile: state.profile }));
    } else if (fresh && Date.now() - state.portfolioAt > 20000) refresh();
    engineNote(state.portfolio.engine);
    return state.portfolio;
  };
  // No tender is kept for an account by default: they come from what the firm sells.
  const noTenders = () => {
    const words = state.profile.sells;
    view.innerHTML = `<section class="card empty-start"><span class="eyebrow">No tenders yet</span>
      <h1 class="page-title">${words ? 'Your tenders are on the way' : 'Tell us what your firm sells'}</h1>
      <p>${words ? `New GeM bids for <b>${esc(words)}</b> are being pulled in now. They show here as soon as they are read, usually within a few minutes.`
        : 'Your tenders come from your products. Add what you sell, and every open GeM bid for it is pulled in and read against your firm, with new ones every few hours.'}</p>
      <p class="dim" id="emptySync"></p>
      <div class="actions"><button type="button" class="btn" data-open-profile>${words ? 'Change what you sell' : 'Add what you sell'}</button><a class="btn ghost" href="#/gem">Search GeM yourself</a><button type="button" class="btn ghost" id="emptyFind">Find a bid by number</button></div></section>`;
    if (!words) return;
    // say what the sync is doing: still reading GeM, or done and found nothing open for these words
    api('/api/gem/sync').then((s) => {
      const box = $('#emptySync');
      if (!box || !s || !s.mine || !s.mine.length) return;
      box.textContent = s.running ? syncLine(s)
        : s.last_finished ? `Every open GeM bid for these was read (${clock(s.last_finished)}) and none is for what you sell yet.${s.next_at ? ` GeM is checked again ${clock(s.next_at)}.` : ''} Naming your products the way GeM does (“office chair”, not “seating”) finds more.`
          : '';
    }).catch(() => {});
    setTimeout(() => { if (state.portfolio && !state.portfolio.n && ['', '#/', '#/all', '#/more', '#/patterns'].includes(location.hash)) refresh(); }, 15000);
  };
  const whatif = async (fresh) => {
    if (!state.meta.caps || !state.meta.caps.whatif) return null;
    if (fresh || !state.whatif) state.whatif = await api('/api/whatif', { profile: state.profile });
    return state.whatif;
  };
  const forget = () => { state.portfolio = null; state.whatif = null; try { localStorage.removeItem(SAVED); } catch { /* ignore */ } };
  const href = (r) => `#/t/${encodeURIComponent(r.file)}`;
  const byClose = (a, b) => String(a.end_date || '9').localeCompare(String(b.end_date || '9'));
  const todo = (r) => (r.missing_docs ? `${r.missing_docs} ${r.missing_docs === 1 ? 'doc' : 'docs'}` : 'ready');

  /* ---------- this week ---------- */
  const renderWeek = async () => {
    const p = await portfolio(true);
    if (!p.n) return noTenders();
    const w = await whatif(!state.whatif || state.whatifAt !== state.portfolioAt).catch(() => null);
    state.whatifAt = state.portfolioAt;
    const v = p.verdicts, n = p.n;
    const open = (v.eligible || 0) + (v.eligible_with_exemption || 0);
    const C = 2 * Math.PI * 62;
    let off = 0;
    const arc = (k, colour, label) => {
      const len = ((v[k] || 0) / n) * C;
      const s = len ? `<circle cx="75" cy="75" r="62" fill="none" stroke="${colour}" stroke-width="16" stroke-dasharray="${Math.max(0.5, len - 3)} ${C}" stroke-dashoffset="${-off}" data-tip="${v[k]} of ${n}: ${label}"/>` : '';
      off += len;
      return s;
    };
    const mine = p.rows.filter((r) => r.verdict !== 'not_eligible').sort((a, b) => byClose(a, b) || ORDER.indexOf(a.verdict) - ORDER.indexOf(b.verdict));
    const days = [...new Set(p.rows.map((r) => when(r.end_date).key))].sort();
    const cols = days.slice(0, 5).map((k) => ({ k, rows: p.rows.filter((r) => when(r.end_date).key === k) }));
    if (days.length > 5) cols.push({ k: 'later', rows: p.rows.filter((r) => when(r.end_date).key > days[4]) });
    const top = p.fail_reasons[0];
    const who = state.profile.is_mse ? 'MSE' : 'startup';
    const facts = [
      p.exempt_emd ? `<span class="fact go"><b>${esc(inr(p.exempt_emd_rupees))}</b>deposit waived for you</span>` : '',
      p.opened_by_status ? `<span class="fact wv"><b>${p.opened_by_status}</b>opened by ${who} status</span>` : '',
      top ? `<a class="fact no" href="#/patterns"><b>${top.count}</b>lost to ${esc(low(top.name))}</a>` : '',
    ].join('');
    const card = (r, i) => `<a class="t${i > 3 ? ' extra' : ''}" href="${href(r)}"><b title="${esc(r.item)}">${esc(itemName(r.item) || 'Item not stated')}</b><span class="by">${esc(r.buyer || 'Buyer not stated')}</span><span class="chips">${chip(VERDICT[r.verdict].chip, VERDICT[r.verdict].tone)}${chip(todo(r))}${inr(r.estimated_value, true) ? chip(inr(r.estimated_value, true)) : ''}</span></a>`;
    view.innerHTML = `
      <div class="hero">
        <div class="card lead">
          <div class="donut"><svg viewBox="0 0 150 150" role="img" aria-label="${open} of ${n} tenders open to this firm"><circle cx="75" cy="75" r="62" fill="none" stroke="#e0e0e0" stroke-width="16" data-tip="${v.not_eligible || 0} of ${n}: cannot bid"/>${arc('eligible', '#24a148', 'can bid')}${arc('eligible_with_exemption', '#0f62fe', 'can bid on a waiver')}${arc('needs_review', '#f1c21b', 'to check first')}</svg><div class="num">${open}<small>of ${n}</small></div></div>
          <div><span class="eyebrow">This week on GeM</span><h1><em>${plural(open, 'tender')}</em> you can bid on right now</h1>
            <p>${n === 1 ? 'The one GeM tender' : `All ${n} GeM tenders`} for what ${esc(state.profile.name)} sells, read clause by clause against the firm. Start with the ones that close first.</p>
            <div class="facts">${facts}</div></div>
        </div>
        <div class="card next"><h2>Closing first</h2>
          ${mine.slice(0, 3).map((r) => { const w = when(r.end_date); return `<a class="n" href="${href(r)}"><span class="tile${w.soon ? ' soon' : ''}">${w.ok ? w.d.getDate() : '?'}<small>${esc(w.short)}</small></span><span><b title="${esc(r.item)}">${esc(itemName(r.item) || 'Item not stated')}</b><span class="by">${esc(r.buyer || '')}</span></span>${chip(r.verdict === 'needs_review' ? 'Check first' : r.missing_docs ? `${todo(r)} to get` : 'Ready', r.verdict === 'needs_review' ? 'rv' : '')}</a>`; }).join('') || '<p class="empty">Nothing is open to this firm right now.</p>'}
        </div>
      </div>
      ${growStrip(w)}${factsStrip(w)}
      <div class="cal-head"><h2>Closing calendar</h2><p>What you can bid on or should check, by the day it closes</p></div>
      <div class="cal">${cols.map((c) => {
        const w = c.k === 'later' ? null : when(c.rows[0].end_date);
        const can = c.rows.filter((r) => r.verdict !== 'not_eligible').sort((a, b) => ORDER.indexOf(a.verdict) - ORDER.indexOf(b.verdict) || byClose(a, b));
        const skip = c.rows.length - can.length;
        return `<section class="day"><div class="day-h"><b>${w ? (w.ok ? `${w.dow} ${w.date}` : 'No date') : 'Later'}</b><span class="${w && w.soon ? 'soon' : ''}">${w ? esc(w.rel) : ''}</span></div>
          ${can.map(card).join('') || '<p class="none">Nothing you can bid on</p>'}
          ${can.length > 4 ? (() => { const rest = can.slice(4), chk = rest.filter((r) => r.verdict === 'needs_review').length, ok = rest.length - chk;
            return `<button type="button" class="day-more" data-more>${rest.length} more: ${join([ok ? `${ok} you can bid on` : '', chk ? `${chk} to check first` : ''].filter(Boolean))}</button>`; })() : ''}
          ${skip ? `<button type="button" class="skip" data-filter="not_eligible" data-go><i>${'<u></u>'.repeat(Math.min(skip, 4))}</i>${skip} you cannot bid on</button>` : ''}</section>`;
      }).join('')}</div>`;
  };

  /* ---------- all tenders ---------- */
  const why = (r) => {
    if (r.failed.length) return `Fails ${low(join(r.failed.map((s, i) => (i ? low(s) : s))))}`;
    if (r.review && r.review.length) return `Check: ${low(r.review[0])}`;
    const bits = r.waived && r.waived.length ? [`${r.waived[0]} waived`] : [];
    bits.push(r.missing_docs ? `${plural(r.missing_docs, 'document')} to arrange` : 'Nothing to arrange');
    return bits.join(', ');
  };
  // GeM's own search finds bids whose item name does not hold the words typed, so a bid pulled
  // for a search stays in that search's list
  const pulledFor = (q) => (pull.run && pull.run.options.keyword.toLowerCase() === q ? new Set(pull.run.results.map((x) => x.file).filter(Boolean)) : new Set());
  const allLede = (p) => {
    const g = p.rows.filter((r) => r.from_gem).length;
    const from = !g ? '' : g === p.n ? ', all pulled in from GeM for what you sell' : `, ${g} of them pulled in from GeM for what you sell`;
    return `${plural(p.n, 'GeM tender')} read against ${esc(state.profile.name)}${from}. Filter by verdict or search by item, buyer or bid number.`;
  };
  const allRows = () => {
    const q = state.q.trim().toLowerCase();
    const rows = state.portfolio.rows.filter((r) =>
      (state.filter === 'all' || r.verdict === state.filter) &&
      (!state.reason || r.failed.includes(state.reason)) &&
      (!state.fit || r.fit === 'pass' || r.fit === 'review') &&
      (!q || `${r.item} ${r.buyer} ${r.bid_no}`.toLowerCase().includes(q) || pulledFor(q).has(r.file))).sort((a, b) => ORDER.indexOf(a.verdict) - ORDER.indexOf(b.verdict) || byClose(a, b));
    $('#rows').innerHTML = rows.map((r) => {
      const w = when(r.end_date);
      return `<a class="r" href="${href(r)}"><span><b title="${esc(r.item)}">${esc(itemName(r.item) || 'Item not stated')}</b><span class="by">${r.from_gem ? '<i class="src">Found on GeM</i>' : ''}${esc(r.buyer || 'Buyer not stated')}</span></span><span class="why">${esc(why(r))}</span><span class="cl${w.soon ? ' soon' : ''}">${esc(w.ok ? `${w.dow} ${w.date}` : w.date)}<small>${esc(w.rel)}${r.pdf_end_date ? ', extended' : ''}</small></span><span class="num">${esc(inr(r.estimated_value, true)) || '<span class="dim">not stated</span>'}</span><span class="st">${chip(VERDICT[r.verdict].chip, VERDICT[r.verdict].tone)}</span></a>`;
    }).join('') || '<p class="empty">No tender matches.</p>';
  };
  const renderAll = async () => {
    const p = await portfolio(true);
    if (!p.n) return noTenders();
    const pill = (k, label, n) => `<button type="button" class="pill" data-filter="${k}" aria-pressed="${state.filter === k}">${label}<span>${n}</span></button>`;
    view.innerHTML = `<div class="page-head"><div><span class="eyebrow">All tenders</span><h1 class="page-title">Every tender for what you sell, with the reason in words</h1><p id="allLede">${allLede(p)}</p></div></div>
      <div class="card">
      <div class="all-head"><div class="pills">${pill('all', 'All', p.n)}${ORDER.map((k) => pill(k, VERDICT[k].chip, p.verdicts[k] || 0)).join('')}${p.rows.some((r) => r.fit) && p.rows.some((r) => r.fit !== 'pass' && r.fit !== 'review') ? `<button type="button" class="pill fit" data-fit aria-pressed="${!!state.fit}">Matches what you sell<span>${p.rows.filter((r) => r.fit === 'pass' || r.fit === 'review').length}</span></button>` : ''}${state.reason ? `<button type="button" class="pill" data-clear-reason aria-pressed="true">Fails ${esc(low(state.reason))}<span>clear</span></button>` : ''}</div>
        <input class="search" type="search" placeholder="Search item or buyer" aria-label="Search tenders" value="${esc(state.q)}"></div>
      <div id="gemPull" class="gem-pull" hidden></div>
      <div class="r h"><span>Tender</span><span>Why</span><span>Closes</span><span class="num">Worth</span><span>Verdict</span></div>
      <div id="rows"></div></div>`;
    allRows();
    pullBox();
    if (pull.run && (pull.run.state === 'running' || pull.run.state === 'queued')) followPull();
  };

  /* ---------- patterns ---------- */
  const bars = (rows, total, colour, opts = {}) => {
    if (!rows.length) return `<p class="empty">${esc(opts.empty)}</p>`;
    const max = opts.share ? total : Math.max(...rows.map((r) => r.count));
    return rows.map((r) => {
      const pct = total ? Math.round((r.count / total) * 100) : 0;
      const t = `${r.name}: ${r.count} of ${total} tenders (${pct}%)`;
      const inner = `<span>${esc(r.name)}</span><b>${opts.share ? pct + '%' : r.count}</b><span class="bar-track"><span class="bar-fill" style="width:${(r.count / max) * 100}%;--c:${colour}"></span></span>`;
      return opts.reason
        ? `<button type="button" class="bar-row" data-reason="${esc(r.name)}" data-tip="${esc(t)}. Click to list them.">${inner}</button>`
        : `<div class="bar-row" data-tip="${esc(t)}">${inner}</div>`;
    }).join('');
  };
  const renderPatterns = async () => {
    const p = await portfolio(true);
    if (!p.n) return noTenders();
    view.innerHTML = `<div class="page-head"><div><span class="eyebrow">Patterns</span><h1 class="page-title">What ${p.n === 1 ? 'this tender asks' : `these ${p.n} tenders ask`} of a firm like this</h1></div></div>
      <div class="pgrid">
        <section class="card"><h2>What rules this firm out</h2><p>Tenders failed, by condition. Pick one to list them.</p>${bars(p.fail_reasons, p.n, 'var(--no)', { reason: true, empty: 'No tender turns this firm away.' })}</section>
        <section class="card"><h2>What tenders give small firms</h2><p>Share of the ${p.n} tenders</p>${bars(p.waivers, p.n, 'var(--wv)', { share: true, empty: 'None of these tenders carries a waiver.' })}</section>
        <section class="card"><h2>Documents still to arrange</h2><p>Tenders asking for a document the firm does not hold</p>${bars(p.missing_docs, p.n, '#6f6f6f', { empty: 'The firm holds every document asked.' })}</section>
      </div>`;
  };

  /* ---------- open more (what would open more tenders) ---------- */
  const SHORT = { udyam: 'Udyam (MSE) registration', dpiit: 'DPIIT startup recognition', bis: 'BIS licence' };
  const STEP_COLOURS = ['#42be65', '#24a148', '#198038'];
  const growStrip = (w) => {
    if (!w || !w.tenders) return '';
    const steps = w.ladder.steps.filter((s) => s.adds > 0);
    const near = w.near_misses.length;
    if (!steps.length && !near) return '';
    const first = steps[0];
    const big = steps.length ? `+${w.ladder.end - w.ladder.start}<small>${w.ladder.end - w.ladder.start === 1 ? 'tender' : 'tenders'}</small>` : `${near}<small>one step away</small>`;
    const h = steps.length ? `A ${esc(SHORT[first.id] || first.id)} would open ${plural(first.adds, 'more tender')}` : `${plural(near, 'tender')} fail on just one condition`;
    const sub = steps.length ? `${steps.length > 1 ? `With all ${steps.length} steps, ${w.ladder.end} of ${w.tenders}. ` : ''}${near ? `${plural(near, 'more tender')} fail on just one condition.` : ''}` : 'See which condition, and on which tenders.';
    return `<a class="grow-strip" href="#/more"><span class="big">${big}</span><div><h2>${h}</h2><p>${esc(sub)}</p></div><span class="btn">See what opens more</span></a>`;
  };
  // tenders held at "check first" only because the profile leaves a question open
  const factsStrip = (w) => {
    const f = (w && w.facts_missing) || [];
    if (!f.length) return '';
    const n = new Set(f.flatMap((x) => x.bid_nos || [])).size;
    const qs = f.slice(0, 3).map((x) => esc(x.question.replace(/\s+\?$/, '?'))).join(' ');
    return `<section class="grow-strip facts-strip"><span class="big">${n}<small>${n === 1 ? 'tender waits' : 'tenders wait'}</small></span><div><h2>${n === 1 ? 'One tender says' : `${n} tenders say`} “check first” only because your profile does not answer ${f.length === 1 ? 'one question' : `${f.length} questions`}</h2><p>${qs}</p></div><button type="button" class="btn" data-open-profile>Answer in the profile</button></section>`;
  };
  const tenderLink = (w, rowsBy, bid, extra) => {
    const r = rowsBy[bid] || {};
    const file = w.files && w.files[bid];
    const t = when(r.end_date);
    const inner = `<span>${esc(itemName(r.item) || bid)}</span><small>${esc(extra || (t.ok ? `${t.dow} ${t.date}` : ''))}</small>`;
    return file ? `<a href="#/t/${encodeURIComponent(file)}">${inner}</a>` : `<a>${inner}</a>`;
  };
  const renderMore = async () => {
    if (!(await portfolio()).n) return noTenders();
    view.innerHTML = '<p class="loading">Re-running the rules with each change</p>';
    const [w, p] = await Promise.all([whatif(true), portfolio()]);
    if (!w) {
      view.innerHTML = '<div class="card"><h2>The what-if module is not connected</h2><p class="dim" style="margin-top:6px">Put whatif.py in tender_agent/ and restart the app.</p></div>';
      return;
    }
    const rowsBy = Object.fromEntries(p.rows.map((r) => [r.bid_no, r]));
    const n = w.tenders, L = w.ladder;
    const steps = L.steps.filter((s) => s.adds > 0);
    const title = (id) => (w.levers.find((x) => x.id === id) || {}).title || SHORT[id] || id;
    const head = steps.length
      ? `<em>${L.start} of ${n}</em> today. ${L.end} with ${steps.length === 1 ? 'one step' : `these ${steps.length} steps`}.`
      : `<em>${L.start} of ${n}</em> today.`;
    const keys = [`<span><i style="--c:#0f62fe"></i>Today <b>${L.start}</b></span>`, ...steps.map((s, i) => `<span><i style="--c:${STEP_COLOURS[i % 3]}"></i>${esc(SHORT[s.id] || s.id)} <b>+${s.adds}</b></span>`)];
    const track = `<span class="today" style="flex-grow:${L.start}" data-tip="${L.start} of ${n}: can bid today"></span>${steps.map((s, i) => `<span class="step s${(i % 3) + 1}" style="flex-grow:${s.adds}" data-tip="${esc(title(s.id))}: ${s.adds} more, ${s.can_bid} of ${n}"></span>`).join('')}<span class="rest" style="flex-grow:${Math.max(0, n - L.end)}"></span>`;
    const lever = (lv, i) => {
      const top = i === 0 && lv.opens > 0;
      const opened = lv.opened.length ? `<details${top ? ' open' : ''}><summary>${lv.opened.length === 1 ? 'The tender it opens' : `The ${lv.opened.length} tenders it opens`}</summary><div class="opened">${lv.opened.map((b) => tenderLink(w, rowsBy, b)).join('')}</div></details>` : '';
      return `<article class="lever${top ? ' top-pick' : ''}"><span class="eyebrow">${top ? 'Biggest step' : `Step ${i + 1}`}</span><h3>${esc(lv.title)}</h3>
        <div class="gain"><b class="${lv.opens ? '' : 'zero'}">+${lv.opens}</b><span>${lv.opens === 1 ? 'more tender you could bid on' : 'more tenders you could bid on'}</span></div>
        <dl class="stats"><div><dt>Could bid on after</dt><dd>${lv.can_bid_after} of ${n}</dd></div><div><dt>Deposit the standard clause waives</dt><dd>${lv.emd_waived ? `${esc(inr(lv.emd_waived))} on ${lv.emd_waived_on}` : 'None'}</dd></div></dl>
        ${opened}${lv.closed && lv.closed.length ? `<p class="caveat">It would also close ${plural(lv.closed.length, 'tender')}.</p>` : ''}
        <p class="caveat">${esc(lv.caveat)}</p></article>`;
    };
    const useful = w.levers.filter((lv) => lv.opens > 0), idle = w.levers.filter((lv) => !(lv.opens > 0));
    const groups = {};
    // grouped by the condition's own name: two of the buyer's terms (turnover, experience) share one check id
    w.near_misses.forEach((m) => { const k = m.name || m.check_id; (groups[k] = groups[k] || []).push(m); });
    const order = Object.keys(groups).sort((a, b) => groups[b].length - groups[a].length || a.localeCompare(b));
    const nmRow = (m) => {
      const file = w.files && w.files[m.bid_no];
      const t = when(m.end_date);
      const asks = /\d/.test(m.required || '') && /\d/.test(m.company || '') ? `Asks ${m.required}, you have ${m.company}` : m.reason || m.required;
      const inner = `<span><b>${esc(itemName(m.item_category) || m.bid_no)}</b><span class="d">${esc(one(asks))}</span></span><span class="when">${esc(t.ok ? `${t.dow} ${t.date}` : '')}<br>${esc(t.ok ? t.rel : '')}</span>`;
      return file ? `<a class="nm" href="#/t/${encodeURIComponent(file)}">${inner}</a>` : `<div class="nm">${inner}</div>`;
    };
    const nearCard = `<section class="card"><h2>One condition away<small>${w.near_misses.length}</small></h2><p class="sub">Tenders this firm fails on exactly one condition, grouped by that condition.</p>
      ${order.map((k) => { const g = groups[k]; return `<div class="nm-group"><h3>${esc(g[0].name)}<span class="c">${plural(g.length, 'tender')}</span></h3>${g.slice(0, 5).map(nmRow).join('')}${g.length > 5 ? `<details><summary class="link" style="list-style:none;padding:8px 0;display:block">Show ${g.length - 5} more</summary>${g.slice(5).map(nmRow).join('')}</details>` : ''}</div>`; }).join('') || '<p class="empty">No tender is lost on a single condition.</p>'}</section>`;
    const factsCard = `<section class="card"><h2>Facts we still need</h2><p class="sub">Tenders stay at "check first" until the profile answers these.</p>
      ${w.facts_missing.length ? `<div class="facts-list">${w.facts_missing.map((f) => `<div class="fq"><p>${esc(f.question.replace(/\s+\?$/, '?'))}</p><b>${f.tenders_waiting}<small>${f.tenders_waiting === 1 ? 'tender' : 'tenders'}</small></b></div>`).join('')}</div><div style="margin-top:16px"><button type="button" class="btn" data-open-profile>Answer in the profile</button></div>`
        : '<div class="allset">The profile already answers every question these tenders ask.</div>'}</section>`;
    view.innerHTML = `
      <section class="grow-hero"><span class="eyebrow">What would open more tenders</span><h1>${head}</h1>
        <p>Each number comes from running the same eligibility rules again on all ${n} of your tenders, with one thing changed in the company profile. Nothing is estimated.</p>
        <div class="ladder"><div class="ladder-track" role="img" aria-label="${L.start} of ${n} today, ${L.end} after the steps">${track}</div>
        <div class="ladder-scale"><span>0</span><span>${n} tenders</span></div>
        <div class="ladder-keys">${keys.join('')}</div></div></section>
      ${useful.length ? `<div class="levers">${useful.map(lever).join('')}</div>${idle.length ? `<p class="method" style="margin-top:12px">Also tried, and would open none of these tenders: ${esc(join(idle.map((lv) => low(lv.title))))}.</p>` : ''}` : w.levers.length ? `<div class="card" style="margin-top:20px"><h2>No registration checked here would open more of these tenders</h2><p class="dim" style="margin-top:6px">Tried: ${esc(join(w.levers.map((lv) => low(lv.title))))}. The list below shows what else stands in the way.</p></div>` : '<div class="card" style="margin-top:20px"><h2>This firm already holds every registration checked here</h2><p class="dim" style="margin-top:6px">Udyam, DPIIT and BIS are all on the profile. The list below shows what else stands in the way.</p></div>'}
      <div class="grow-two">${nearCard}${factsCard}</div>
      <p class="method">A step counts only tenders whose verdict becomes "eligible" or "eligible with exemption". Steps are stacked biggest first, so a tender two steps both open is counted once. ${w.skipped && w.skipped.length ? `${plural(w.skipped.length, 'tender')} could not be evaluated and ${w.skipped.length === 1 ? 'is' : 'are'} left out.` : ''} You still check eligibility for each registration yourself.</p>`;
  };

  /* ---------- tender ---------- */
  let current = null;
  let refs = [];
  const ref = (o) => {
    const attached = !!o.file;
    const page = Number(attached ? o.file_page : o.page) || 0;
    if (!page) return '';
    refs.push({ title: o.title, detail: o.detail || '', src: attached ? o.file : current.file, page, clause: o.clause || '', attached, alt: o.alt });
    return `<button type="button" class="ref" data-i="${refs.length - 1}">${esc(o.text || `${attached ? 'attached file p. ' : 'p. '}${page}`)}</button>`;
  };
  const checkRow = (k) => {
    const nums = k.id !== 'deadline' && /\d/.test(k.required ?? '') && /\d/.test(k.company ?? '');
    const desc = nums ? `Asks ${k.required}, you have ${k.company}` : k.status === 'review' ? k.required || k.reason : k.reason;
    const alt = k.clause_text && Number(k.clause_page) ? { page: Number(k.clause_page), clause: k.clause_text, text: `The rule behind it, p. ${Number(k.clause_page)}` } : null;
    const r = ref({ title: k.name, page: k.page, clause: k.clause, alt, detail: nums || k.status === 'review' ? one(k.reason) : '' });
    const [label, tone] = STATUS[k.status] || STATUS.review;
    return `<div class="row${r ? ' has-ref' : ''}"><div><span class="t-name">${esc(k.name)}</span><span class="d">${esc(one(desc))}</span>${k.status === 'exempt' && nums ? `<span class="more">${esc(one(k.reason))}</span>` : ''}</div>${r || '<span></span>'}${chip(label, tone)}</div>`;
  };
  const itemRow = (w) => {
    const r = ref({ title: w.title, detail: w.detail || '', page: w.page, clause: w.clause, file: w.file, file_page: w.file_page });
    // a clause no fixed pattern caught but the reader understood from its wording says so, and which way it cuts
    const tag = w.impact_label === "in the bidder's favour" ? chip('In your favour', 'go') : w.how === 'wording' ? chip('Read from wording', '') : '<span></span>';
    return `<div class="row${r ? ' has-ref' : ''}"><div><span class="t-name">${esc(w.title)}</span>${!r && w.detail ? `<span class="more">${esc(w.detail)}</span>` : ''}</div>${r || '<span></span>'}${tag}</div>`;
  };
  // the engine's line for a bid with no eligibility condition; the page says it under the verdict instead
  const PLAIN = /^This tender sets no eligibility condition$|^The buyer asks for .* papers but sets no figure$/;
  // lines the page already says in a plainer place: no condition, the closing date, the document count, the count of buyer's terms
  const said = (w) => w.kind === 'scan' || PLAIN.test(w.title) || /^Closes /.test(w.title) || /documents? not on file$/.test(w.title) || /^The buyer added \d+ extra terms?$/.test(w.title);

  const BACK = { '#/': 'Back to this week', '#/all': 'Back to all tenders', '#/more': 'Back to what opens more', '#/patterns': 'Back to patterns', '#/gem': 'Back to Find on GeM', '#/packs': 'Back to bid packs' };
  const renderTender = async (file, quiet) => {
    if (!quiet) view.innerHTML = '<p class="loading">Reading the tender</p>';
    const from = BACK[state.from] ? state.from : '#/';
    const back = `<a class="back" href="${from}">${BACK[from]}</a>`;
    const failed = (title, line) => { view.innerHTML = `${back}<div class="card tone-rv"><div class="verdict" style="margin-bottom:-24px;border-radius:20px"><span class="ic">${ICON.review}</span><div><h1>${title}</h1><p>${esc(line)}</p></div></div></div>`; };
    let d;
    try { d = await api('/api/tender', { file, profile: state.profile }); }
    catch (err) { return failed('This tender could not be read', err.message); }
    const f = d.parsed.fields || {}, r = d.result, x = d.extra || {};
    if (d.parsed.recognised === false || r.checks.some((k) => k.id === 'document') || (!r.checks.length && !f.item_category && !f.end_date)) {
      current = null;
      return failed('This is not a GeM bid document', `Nothing a GeM bid states could be found in ${d.file}: no item, no closing date, no conditions. The tool reads the bid PDF that GeM generates for a tender.`);
    }
    if (!current || current.file !== d.file) state.open = new Set();
    current = d;
    refs = [];
    engineNote(d.engine);
    const w = when(f.end_date);
    const ks = r.checks.filter((k) => k.id !== 'deadline' || k.status !== 'pass');
    const count = (s) => ks.filter((k) => k.status === s).length;
    const vm = VERDICT[r.verdict] || VERDICT.needs_review;
    const title = {
      eligible: 'You can bid on this one',
      eligible_with_exemption: 'You can bid on this one, on a waiver',
      needs_review: `You may be able to bid. ${count('review') > 1 ? `${count('review')} things` : 'One thing'} to check first`,
      not_eligible: 'You cannot bid on this one',
    }[r.verdict] || 'This tender needs a person to read it';
    const buyer = [f.organisation, f.department, f.ministry].filter(Boolean).filter((v, i, a) => !a.some((u, j) => j !== i && u.toLowerCase().includes(v.toLowerCase()) && (u.length > v.length || j < i))).slice(0, 2).join(', ');
    const plain = r.warnings.find((v) => PLAIN.test(v.title));
    const cap = [
      ks.length ? `${count('pass')} of ${ks.length} ${ks.length === 1 ? 'condition' : 'conditions'} met` : plain ? esc(plain.title) : 'This tender states no turnover or experience condition',
      count('exempt') ? `${count('exempt')} waived for you` : '', count('review') ? `${count('review')} to check` : '', count('fail') ? `${count('fail')} ${count('fail') === 1 ? 'stops' : 'stop'} the bid` : '',
    ].filter(Boolean).join('. ');

    // the rules engine lifts some of the buyer's terms into its own warnings and checks; never show one clause twice
    const key = (v) => `${v.page}|${v.clause}`;
    const seen = new Set([...r.warnings, ...r.checks.map((k) => ({ ...k, title: k.name }))].flatMap((v) => (v.clause ? [v.title, key(v)] : [v.title])));
    const docs = r.documents, missing = docs.filter((n) => n.status === 'missing');
    const listed = new Set(docs.map((n) => n.name));
    const xdocs = (x.extra_documents || []).filter((n) => !listed.has(n.name));
    const flags = (x.flags || []).filter((v) => !seen.has(v.title) && !(v.clause && seen.has(key(v))) && v.kind !== 'attachment_read' && !(xdocs.length && v.kind === 'extra_document'));
    const items = [...r.warnings.filter((v) => !said(v)), ...flags];
    const of = (level) => items.filter((v) => (v.level || 'info') === level);
    const blocked = r.verdict === 'not_eligible';

    // refs are numbered in the order they are written, so build the page top to bottom, left column first
    const plainNote = (plain ? `<p class="segcap plain">${esc(plain.detail)} ${ref({ title: plain.title, detail: plain.detail, page: plain.page, clause: plain.clause })}</p>` : '')
      // a scanned PDF read by OCR says so where the verdict is, not among the buyer's terms
      + r.warnings.filter((v) => v.kind === 'scan').map((v) => `<p class="segcap plain scan"><b>${esc(v.title)}.</b> ${esc(v.detail)}</p>`).join('');
    const conditions = ks.map(checkRow).join('');
    const high = of('high').length ? `<section class="card"><h2>${blocked ? 'Would still get a bid rejected' : 'Before you bid'}<small>${of('high').length}</small></h2>${of('high').map(itemRow).join('')}</section>` : '';
    const fold = (k, label, list) => (list.length ? `<details class="card fold" data-key="${k}"${state.open.has(k) ? ' open' : ''}><summary><h2>${label}<small>${list.length}</small></h2></summary>${list.map(itemRow).join('')}</details>` : '');
    const left = high + fold('medium', 'Terms to price in', of('medium')) + fold('info', 'Good to know', of('info'));

    const have = docs.length - missing.length;
    const ordered = [...missing, ...docs.filter((n) => n.status !== 'missing')];
    const docsCard = docs.length || xdocs.length ? `<section class="card docs${state.open.has('alldocs') ? ' all' : ''}"><h2>Documents</h2>
      ${docs.length ? `<div class="count"><span class="big">${have} of ${docs.length}</span><span>in hand</span></div><div class="prog"><i style="width:${(have / docs.length) * 100}%"></i></div>` : ''}
      ${ordered.map((n, i) => `<label class="doc${i > 5 ? ' extra' : ''}"><input type="checkbox" data-doc="${esc(n.name)}"${n.status === 'have' ? ' checked' : ''}><span>${esc(n.name)}${n.note || (n.proof && n.proof !== n.name) ? `<span class="more">${esc(n.note || n.proof)}</span>` : ''}</span></label>`).join('')}
      ${ordered.length > 6 ? `<button type="button" class="link" data-alldocs>${state.open.has('alldocs') ? 'Show fewer' : `Show all ${ordered.length}`}</button>` : ''}
      ${xdocs.length ? `<p class="sub-h">Also asked in the buyer's own terms</p>${xdocs.map((n) => `<div class="xdoc"><span>${esc(n.name)}</span>${ref({ title: n.name, page: n.page, clause: n.clause, file: n.file, file_page: n.file_page })}</div>`).join('')}` : ''}
      ${docs.length && Number(docs[0].page) ? `<p class="foot">Tick one when it is in hand. The tender lists them on ${ref({ title: 'Documents the tender asks for', page: docs[0].page, clause: 'Document required from seller', text: `p. ${Number(docs[0].page)}` })}</p>` : ''}</section>` : '';
    const lead = ks.find((k) => k.status === 'fail') || ks.find((k) => k.status === 'review') || ks.find((k) => k.status === 'exempt') || ks[0];
    const leadRef = lead && Number(lead.page) ? refs.findIndex((o) => o.title === lead.name && o.page === Number(lead.page)) : -1;
    const files = (x.summary && x.summary.attachments) || [];
    const pages = d.parsed.pages;
    view.innerHTML = `${back}
      <div class="two">
        <div class="main">
          <section class="card tone-${vm.tone}">
            <div class="verdict"><span class="ic">${ICON[vm.icon]}</span><div><h1>${title}</h1><p title="${esc(f.item_category)}">${esc(itemName(f.item_category) || 'Tender')}${buyer ? `, ${esc(buyer)}` : ''}</p></div></div>
            ${ks.length ? `<div class="seg">${ks.map((k) => `<i class="${k.status}" data-tip="${esc(k.name)}: ${esc((STATUS[k.status] || STATUS.review)[0].toLowerCase())}"></i>`).join('')}</div>` : ''}
            <p class="segcap">${cap}.</p>${plainNote}
            ${conditions}
          </section>
          ${left}
        </div>
        <div class="side">
          <section class="card"><h2>Closes</h2>
            <div class="count"><span class="big${w.soon ? ' soon' : ''}">${esc(w.ok ? (w.past ? 'Closed' : w.days > 1 ? `${w.days} days` : w.rel[0].toUpperCase() + w.rel.slice(1)) : 'Not stated')}</span><span>${w.ok ? `${w.dow} ${w.date}, ${w.time}` : ''}</span></div>
            ${f.pdf_end_date ? `<p class="ext">Extended on GeM. The PDF still says ${esc(when(f.pdf_end_date).date)}.</p>` : ''}
            <dl class="kv">${f.quantity ? `<dt>Quantity</dt><dd>${plural(Number(f.quantity).toLocaleString('en-IN'), 'unit')}</dd>` : ''}${inr(f.estimated_value) ? `<dt>Worth about</dt><dd>${esc(inr(f.estimated_value))}</dd>` : ''}<dt>Deposit</dt><dd>${f.emd_amount ? esc(inr(f.emd_amount)) : 'None asked'}</dd><dt>Bid number</dt><dd>${esc(d.parsed.bid_no || d.file)}</dd></dl>
            ${d.caps && d.caps.pack ? '<div class="pack"><button type="button" class="btn wide" id="packBtn">Download the bid pack</button></div>' : ''}
          </section>
          ${docsCard}
          <section class="card"><h2>Where the tender says it</h2>
            ${leadRef >= 0 ? `<button type="button" class="peek" data-i="${leadRef}" aria-label="Open page ${Number(lead.page)} of the tender"><img alt="" src="/page/${encodeURIComponent(d.file)}/${Number(lead.page)}.png"></button>` : ''}
            <p class="foot">Read from ${ref({ title: 'The tender document', page: 1, text: pages ? `the ${pages}-page tender` : 'the tender' }) || 'the tender'}${files.map((a) => ` and ${ref({ title: "The buyer's attached terms file", file: a.file, file_page: 1, text: `the buyer's ${a.pages}-page attached file` })}`).join('')}. Every line with a page number opens that page with the words marked. You submit the bid yourself.</p>
          </section>
        </div>
      </div>`;
    const hint = (w) => {
      if (!w || current !== d || $('.tender-grow', view)) return;
      const bid = Object.keys(w.files || {}).find((b) => w.files[b] === d.file);
      if (!bid) return;
      const lv = w.levers.find((x) => x.opened.includes(bid));
      const nm = w.near_misses.find((m) => m.bid_no === bid);
      if (!lv && !nm) return;
      const line = lv ? `${esc(lv.title)} would open this tender to you.` : `This is the only condition that stops the bid: ${esc(low(nm.name))}.`;
      $('.main', view).children[0].insertAdjacentHTML('afterend', `<section class="card lav tender-grow"><div><span class="eyebrow">What would open it</span><p style="margin-top:6px;color:var(--ink)">${line}</p></div><a class="btn" href="#/more">See what opens more</a></section>`);
    };
    if (r.verdict !== 'eligible' && r.verdict !== 'eligible_with_exemption') {
      state.whatif ? hint(state.whatif) : whatif().then(hint).catch(() => {});
    }
    const peek = $('.peek', view);
    if (peek) {
      const { rects = [] } = await api('/api/locate', { file: d.file, page: Number(lead.page), clause: lead.clause || null }).catch(() => ({}));
      const img = $('img', peek);
      const place = () => {
        if (!peek.isConnected || !rects.length) return;
        const top = Math.max(0, Math.min(...rects.map((q) => q[1])) * img.offsetHeight - 80);
        img.style.marginTop = `-${top}px`;
        peek.insertAdjacentHTML('beforeend', rects.map(([x0, y0, x1, y1]) => `<i class="hl" style="left:${x0 * 100}%;top:${y0 * img.offsetHeight - top}px;width:${(x1 - x0) * 100}%;height:${(y1 - y0) * img.offsetHeight}px"></i>`).join(''));
      };
      img.complete ? place() : img.addEventListener('load', place, { once: true });
    }
  };

  /* ---------- the page behind a line ---------- */
  const sheet = { src: null, page: 0, total: 0, attached: false };
  const showPage = async (page, clause) => {
    page = Math.max(1, Math.min(sheet.total || page, page));
    sheet.page = page;
    const src = sheet.src;
    const frame = $('.pdf-frame', panel);
    frame.innerHTML = `<div class="sheet"><img alt="Page ${page} of the ${sheet.attached ? "buyer's attached file" : 'tender'}" src="/page/${encodeURIComponent(src)}/${page}.png"></div>`;
    frame.scrollTop = 0;
    const where = () => {
      $('#sheetWhere').textContent = `${sheet.attached ? "Buyer's attached file" : 'Tender'}, page ${page}${sheet.total ? ` of ${sheet.total}` : ''}`;
      $('[data-step="-1"]', panel).disabled = page <= 1;
      $('[data-step="1"]', panel).disabled = !!sheet.total && page >= sheet.total;
      $('#sheetOpen').href = `/pdf/${encodeURIComponent(src)}#page=${page}`;
    };
    where();
    $('#sheetQuote').hidden = true;
    const { rects = [], pages = 0 } = await api('/api/locate', { file: src, page, clause: clause || null }).catch(() => ({}));
    if (sheet.src !== src || sheet.page !== page) return;
    if (pages) { sheet.total = pages; where(); }
    if (!clause) return;
    if (!rects.length) {
      $('#sheetQuote').textContent = `The words are not marked here, as on a scanned page. They read: “${clause.length > 420 ? clause.slice(0, 420).trimEnd() + ' …' : clause}”`;
      $('#sheetQuote').hidden = false;
      return;
    }
    const paper = $('.sheet', frame);
    const img = $('img', paper);
    const place = () => {
      paper.insertAdjacentHTML('beforeend', rects.map(([x0, y0, x1, y1]) => `<div class="hl" style="left:${x0 * 100}%;top:${y0 * 100}%;width:${(x1 - x0) * 100}%;height:${(y1 - y0) * 100}%"></div>`).join(''));
      frame.scrollTo({ top: Math.max(0, Math.min(...rects.map((q) => q[1])) * paper.offsetHeight - 80), behavior: 'smooth' });
    };
    img.complete ? place() : img.addEventListener('load', place, { once: true });
  };
  const openSheet = (o, el) => {
    $('#sheetTitle').textContent = o.title || '';
    $('#sheetDetail').textContent = o.detail || '';
    $('#sheetDetail').hidden = !o.detail;
    const alt = $('#sheetAlt');
    alt.hidden = !o.alt;
    if (o.alt) { alt.textContent = o.alt.text; alt.onclick = () => showPage(o.alt.page, o.alt.clause); }
    view.querySelectorAll('.row.on').forEach((n) => n.classList.remove('on'));
    const line = el && el.closest('.row');
    if (line) line.classList.add('on');
    if (sheet.src !== o.src) sheet.total = o.attached ? 0 : current.parsed.pages || 0;
    sheet.src = o.src;
    sheet.attached = o.attached;
    // sit over the right column, so the conditions on the left stay readable
    const side = $('.side', view);
    const two = side && getComputedStyle(side.parentElement).gridTemplateColumns.split(' ').length > 1;
    panel.style.width = two ? `${Math.max(440, innerWidth - side.getBoundingClientRect().left)}px` : '';
    panel.classList.add('open');
    showPage(o.page, o.clause);
  };
  const closeSheet = () => {
    panel.classList.remove('open');
    view.querySelectorAll('.row.on').forEach((n) => n.classList.remove('on'));
  };
  panel.addEventListener('click', (e) => {
    const step = e.target.closest('[data-step]');
    if (step) showPage(sheet.page + Number(step.dataset.step));
    if (e.target.closest('#sheetClose')) closeSheet();
  });
  addEventListener('keydown', (e) => { if (e.key === 'Escape' && !$('#profileDlg').open) closeSheet(); });

  const makePack = async (btn) => {
    btn.disabled = true;
    btn.textContent = 'Preparing the pack';
    try {
      const r = await api('/api/pack', { file: current.file, profile: state.profile });
      window.open(r.letters_url || r.url, '_blank', 'noopener');
      const blanks = (r.blanks || []).length;
      const old = $('.pack-note', view);
      if (old) old.remove();
      btn.parentElement.insertAdjacentHTML('beforeend', `<div class="pack-note"><p>${plural((r.letters || []).length, 'letter')} to sign on your letterhead${blanks ? `, ${plural(blanks, 'blank')} to fill by hand` : ''}.</p>${packLinks(r)}</div>`);
    } catch (err) { flash(err.message, true); }
    btn.textContent = 'Download the bid pack';
    btn.disabled = false;
  };

  view.addEventListener('click', (e) => {
    const more = e.target.closest('[data-more]');
    if (more) { more.closest('.day').classList.add('all'); return more.remove(); }
    const filter = e.target.closest('[data-filter]');
    if (filter) {
      state.filter = filter.dataset.filter; state.reason = null;
      if (filter.hasAttribute('data-go')) { state.q = ''; location.hash = '#/all'; return; }
      return renderAll();
    }
    const reason = e.target.closest('[data-reason]');
    if (reason) { state.reason = reason.dataset.reason; state.filter = 'not_eligible'; state.q = ''; location.hash = '#/all'; return; }
    if (e.target.closest('[data-clear-reason]')) { state.reason = null; return renderAll(); }
    if (e.target.closest('[data-fit]')) { state.fit = !state.fit; return renderAll(); }
    if (e.target.closest('#packBtn')) return makePack(e.target.closest('#packBtn'));
    if (e.target.closest('[data-open-profile]')) return $('#profileBtn').click();
    if (e.target.closest('[data-upload]')) return $('#file').click();
    if (e.target.closest('#emptyFind')) return $('#uploadBtn').click();
    if (e.target.closest('[data-alldocs]')) {
      state.open.has('alldocs') ? state.open.delete('alldocs') : state.open.add('alldocs');
      const y = scrollY;
      return renderTender(current.file, true).then(() => scrollTo(0, y));
    }
    const line = !e.target.closest('a, button, input, label, summary') && e.target.closest('.row.has-ref');
    const r = e.target.closest('.ref[data-i], .peek[data-i]') || (line && $('.ref', line));
    if (r && !String(getSelection())) openSheet(refs[r.dataset.i], r);
  });
  view.addEventListener('input', (e) => {
    if (e.target.matches('.search')) { state.q = e.target.value; allRows(); pullBox(); }
  });
  view.addEventListener('toggle', (e) => {
    const k = e.target.dataset && e.target.dataset.key;
    if (k) e.target.open ? state.open.add(k) : state.open.delete(k);
  }, true);
  view.addEventListener('change', (e) => {
    const box = e.target.closest('[data-doc]');
    if (!box) return;
    const held = new Set(state.profile.documents || []);
    box.checked ? held.add(box.dataset.doc) : held.delete(box.dataset.doc);
    saveProfile({ ...state.profile, documents: [...held] });
    forget();
    const y = scrollY;
    renderTender(current.file, true).then(() => scrollTo(0, y));
  });

  /* ---------- profile ---------- */
  const dlg = $('#profileDlg'), form = $('#profileForm');
  const EXTRA = ['about', 'sells', 'address', 'place', 'gstin', 'pan', 'udyam_no', 'dpiit_no', 'signatory_name', 'signatory_designation', 'phone', 'email'];
  const NUMS = ['max_similar_qty_one_year', 'local_content_pct', 'oem_turnover_lakh', 'oem_experience_years', 'oem_max_similar_qty_one_year'];
  let base = {}, reading = null;
  const fillForm = (p) => {
    base = p; reading = null;
    $('#aboutOut').hidden = true;
    form.name.value = p.name;
    form.avg_turnover_lakh.value = p.avg_turnover_lakh;
    form.experience_years.value = p.experience_years;
    form.is_mse.checked = !!p.is_mse; form.is_startup.checked = !!p.is_startup; form.is_oem.checked = !!p.is_oem;
    [...EXTRA, ...NUMS].forEach((k) => { form[k].value = p[k] ?? ''; });
    form.has_bis.value = p.has_bis === true ? 'yes' : p.has_bis === false ? 'no' : '';
    const held = new Set(p.documents || []);
    $('#docList').innerHTML = state.meta.doc_vocab.map((n) => `<label class="tick"><input type="checkbox" name="doc" value="${esc(n.name)}" ${held.has(n.name) ? 'checked' : ''}><span>${esc(n.name)}${n.proof ? `<span class="more">${esc(n.proof)}</span>` : ''}</span></label>`).join('') || '<p class="dim">No documents read yet.</p>';
  };
  $('#profileBtn').addEventListener('click', () => {
    $('#presets').innerHTML = state.meta.presets.map((p, i) => `<button type="button" class="pill" data-preset="${i}">${esc(p.name)}</button>`).join('');
    fillForm(state.profile);
    dlg.returnValue = '';
    dlg.showModal();
  });
  $('#presets').addEventListener('click', (e) => {
    const b = e.target.closest('[data-preset]');
    if (b) fillForm({ ...Object.fromEntries(EXTRA.map((k) => [k, state.profile[k]])), ...state.meta.presets[b.dataset.preset] });
  });
  // the firm's own words, read on the server by fixed rules; nothing is used until the firm ticks it
  const FIG = { avg_turnover_lakh: ['Turnover', (v) => `${v} lakh`], experience_years: ['Years in this line', (v) => `${v}`],
    max_similar_qty_one_year: ['Most units to government in a year', (v) => `${v}`], is_oem: ['Makes the product itself', (v) => (v ? 'yes' : 'no, resells')],
    is_mse: ['Registered MSE', () => 'yes'], is_startup: ['DPIIT startup', () => 'yes'], has_bis: ['BIS licence', () => 'held'], place: ['Place', (v) => v], documents: ['Papers on file', (v) => v.join(', ')] };
  $('#aboutRead').addEventListener('click', async () => {
    const text = form.about.value.trim();
    const out = $('#aboutOut');
    if (!text) { form.about.focus(); return; }
    try {
      const r = await fetch('/api/describe', { method: 'POST', body: JSON.stringify({ text }) });
      reading = await r.json();
      if (!r.ok) throw new Error(reading.error || 'Could not read that');
    } catch (err) { flash(err.message, true); return; }
    const said = (k) => (reading.said[k] ? `<span class="from">from “${esc(reading.said[k])}”</span>` : '');
    const prods = reading.products.map((p, i) => `<label class="tick"><input type="checkbox" data-prod="${i}" checked><span><b>${esc(p.name)}</b> ${p.role === 'make' ? 'you make' : 'you trade'}<span class="from">from “${esc(p.said)}”</span></span></label>`).join('');
    const cap = reading.capacity;
    const figs = Object.entries(reading.figures).filter(([k]) => FIG[k]).map(([k, v]) => `<label class="tick"><input type="checkbox" data-fig="${k}" checked><span>${esc(FIG[k][0])}: <b>${esc(String(FIG[k][1](v)))}</b>${said(k)}</span></label>`).join('');
    out.innerHTML = `<p class="lede">What we understood. Untick anything wrong, then use it.</p>
      ${prods ? `<div class="grp"><span class="eyebrow">Products</span>${prods}</div>` : '<p class="dim">No product found. Try “We make …” or “We sell …”.</p>'}
      ${cap ? `<div class="grp"><span class="eyebrow">How much</span><label class="tick"><input type="checkbox" data-cap checked><span><b>${esc(cap.per ? `${cap.units.toLocaleString('en-IN')} ${cap.unit} a ${cap.per}` : `at most ${cap.units.toLocaleString('en-IN')} ${cap.unit}`)}</b>${said('capacity')}</span></label></div>` : ''}
      ${figs ? `<div class="grp"><span class="eyebrow">About the firm</span>${figs}</div>` : ''}
      <button type="button" class="btn sm" id="aboutUse">Use these</button>`;
    out.hidden = false;
  });
  $('#aboutOut').addEventListener('click', (e) => {
    if (!e.target.closest('#aboutUse') || !reading) return;
    const out = $('#aboutOut');
    const picked = reading.products.filter((_, i) => out.querySelector(`[data-prod="${i}"]`).checked);
    const have = form.sells.value.split(/[,;]/).map((s) => s.trim()).filter(Boolean);
    const names = [...have, ...picked.map((p) => p.name).filter((n) => !have.some((h) => h.toLowerCase() === n.toLowerCase()))];
    form.sells.value = names.join(', ').slice(0, 400);
    base = { ...base, products: [...(base.products || []).filter((p) => !picked.some((q) => q.name.toLowerCase() === p.name.toLowerCase())), ...picked.map(({ name, role }) => ({ name, role }))] };
    if (reading.capacity && out.querySelector('[data-cap]').checked) base = { ...base, capacity: reading.capacity };
    out.querySelectorAll('[data-fig]:checked').forEach((box) => {
      const k = box.dataset.fig, v = reading.figures[k];
      if (k === 'documents') v.forEach((name) => { const b = [...form.querySelectorAll('input[name=doc]')].find((n) => n.value === name); if (b) b.checked = true; });
      else if (form[k] && form[k].type === 'checkbox') form[k].checked = !!v;
      else if (k === 'has_bis') form.has_bis.value = v ? 'yes' : 'no';
      else if (form[k]) form[k].value = v;
    });
    out.innerHTML = `<p class="lede">Filled in. Check the form below and save.</p>`;
  });
  // Close is a plain button: Enter in a box must save, not hit Close (the first submit button)
  $('#pfClose').addEventListener('click', () => dlg.close('cancel'));
  dlg.addEventListener('close', async () => {
    if (dlg.returnValue !== 'save') return;
    // keep what the form has no field for (a preset can carry more than the form shows)
    const kept = Object.fromEntries(Object.entries(base).filter(([k]) => ![...EXTRA, ...NUMS, 'has_bis', 'id'].includes(k)));
    saveProfile({
      ...kept,
      name: form.name.value.trim() || 'This firm',
      avg_turnover_lakh: Number(form.avg_turnover_lakh.value) || 0,
      experience_years: Number(form.experience_years.value) || 0,
      is_mse: form.is_mse.checked, is_startup: form.is_startup.checked, is_oem: form.is_oem.checked,
      documents: [...form.querySelectorAll('input[name=doc]:checked')].map((n) => n.value),
      ...Object.fromEntries(EXTRA.filter((k) => form[k].value.trim()).map((k) => [k, form[k].value.trim()])),
      ...Object.fromEntries(NUMS.filter((k) => form[k].value !== '').map((k) => [k, Number(form[k].value)])),
      ...(form.has_bis.value ? { has_bis: form.has_bis.value === 'yes' } : {}),
    });
    forget();
    // wait for the save: the company page reads the profile back from the server
    try {
      const r = await fetch('/api/profile', { method: 'POST', body: JSON.stringify({ profile: state.profile }) });
      if (!r.ok && r.status !== 401) flash((await r.json().catch(() => ({}))).error || `Could not save the profile (${r.status})`, true);
    } catch { /* offline: the browser copy is still used */ }
    route();
  });

  /* ---------- upload ---------- */
  const upload = async (file) => {
    if (!file) return;
    if (file.type && file.type !== 'application/pdf') return flash('That file is not a PDF', true);
    flash('');
    notice.classList.remove('error');
    try {
      const r = await api(`/api/upload?name=${encodeURIComponent(file.name)}`, file, true);
      if (buyer()) { screen.file = r.file; screen.result = null; location.hash === '#/screen' ? route() : (location.hash = '#/screen'); return; }
      forget();
      const hash = `#/t/${encodeURIComponent(r.file)}`;
      location.hash === hash ? route() : (location.hash = hash);
    } catch (err) { flash(err.message, true); }
  };
  const bidDlg = $('#bidDlg'), bidForm = $('#bidForm');
  let bidTurn = 0, bidRun = '';  // the lookup in hand and its GeM run: closing the dialog ends both
  $('#uploadBtn').addEventListener('click', () => { bidForm.reset(); $('#bidMsg').textContent = 'PakkaBid pulls the bid from GeM, reads it and opens it. It can take up to a minute.'; $('#bidMsg').classList.remove('err'); $('#bidGo').disabled = false; bidDlg.showModal(); });
  $('#bidClose').addEventListener('click', () => bidDlg.close());
  $('#bidUpload').addEventListener('click', () => { bidDlg.close(); $('#file').click(); });
  bidDlg.addEventListener('close', () => {
    bidTurn++;
    if (bidRun) api('/api/gem/stop', { id: bidRun }).catch(() => {});
    bidRun = '';
  });
  bidForm.addEventListener('submit', async (e) => {
    e.preventDefault();
    // the number wherever it sits in what was pasted: "Bid Number: GEM/2026/B/1234567." or GEM-2026-B-1234567
    const typed = bidForm.no.value.toUpperCase().replace(/[／\\]/g, '/');
    // only the number was typed: spaces inside it are dropped ("GEM/2026/B/7980 008")
    const m = typed.replace(/\s+/g, '').match(/^GEM[\/-](\d{4})[\/-]([A-Z])[\/-](\d{4,12})$/)
      || typed.match(/GEM\s*[\/-]\s*(\d{4})\s*[\/-]\s*([A-Z])\s*[\/-]\s*(\d{4,12})(?!\d)/);
    const no = m ? `GEM/${m[1]}/${m[2]}/${m[3]}` : '';
    const msg = $('#bidMsg'), say = (t, bad) => { msg.textContent = t; msg.classList.toggle('err', !!bad); };
    if (!no) return say('Type the whole bid number, like GEM/2026/B/1234567.', true);
    const have = ((state.portfolio || {}).rows || []).find((x) => x.bid_no === no && x.file);
    if (have) { api('/api/gem/keep', { file: have.file }).catch(() => {}); bidDlg.close(); location.hash = `#/t/${encodeURIComponent(have.file)}`; return; }  // already in this firm's list: no need to ask GeM
    const mine = ++bidTurn, gone = () => mine !== bidTurn;
    const wait = () => new Promise((ok) => setTimeout(ok, 1500));
    $('#bidGo').disabled = true;
    say(`Looking for ${no} on GeM…`);
    try {
      let run;
      for (let i = 0; !run; i++) {
        try { run = await api('/api/gem/run', { options: { keyword: no, max_tenders: 1, max_pages: 1, pdfs: true } }); }
        catch (err) {  // 409 straight after a close: the stop sent then may not have reached the server yet
          if (err.status !== 409 || i >= 6) throw err;
          await wait();
        }
        if (gone()) { if (run) api('/api/gem/stop', { id: run.id }).catch(() => {}); return; }
      }
      bidRun = run.id;
      say(`Looking for ${no} on GeM…`);
      for (let t = 0; t < 90; t++) {
        await wait();
        if (gone()) return;
        const r = await api(`/api/gem/run?id=${encodeURIComponent(run.id)}`);
        if (gone()) return;
        const row = (r.results || []).find((x) => x.bid_number === no) || (r.results || [])[0];
        if (row && row.file && !row.reading) {
          bidRun = '';
          bidDlg.close(); forget(); location.hash = `#/t/${encodeURIComponent(row.file)}`;
          return;
        }
        if (r.state === 'failed') { bidRun = ''; return say('GeM did not answer just now. Try again in a minute, or upload the PDF.', true); }
        if (r.state === 'stopped') { bidRun = ''; return say('The search was stopped before the bid was read. Try again, or upload the PDF.', true); }
        if (row) say('Found it. Reading the bid…');
        else if (r.ahead) say(`Waiting for GeM: ${plural(r.ahead, 'search')} ahead of yours…`);
        if (r.finished) {
          bidRun = '';
          if (!row) return say(`GeM has no open bid numbered ${no}. Check the number, or upload the PDF.`, true);
          if (!row.file) return say('GeM did not give the PDF of this bid. Try again in a minute, or upload the PDF.', true);
        }
      }
      bidRun = '';  // left to finish on the server
      say('GeM is slow just now. The bid will show in All tenders when it is read.', true);
    } catch (err) { if (!gone()) say(err.message, true); }
    finally { if (!gone()) $('#bidGo').disabled = false; }
  });
  $('#file').addEventListener('change', (e) => { upload(e.target.files[0]); e.target.value = ''; });
  const drop = $('#drop');
  let depth = 0;
  addEventListener('dragenter', (e) => { if (e.dataTransfer && e.dataTransfer.types.includes('Files')) { depth++; drop.hidden = false; } });
  addEventListener('dragleave', () => { if (--depth <= 0) { depth = 0; drop.hidden = true; } });
  addEventListener('dragover', (e) => e.preventDefault());
  addEventListener('drop', (e) => { e.preventDefault(); depth = 0; drop.hidden = true; if (bidDlg.open) bidDlg.close(); upload(e.dataTransfer.files[0]); });

  /* ---------- tooltip ---------- */
  document.addEventListener('mousemove', (e) => {
    const t = e.target.closest && e.target.closest('[data-tip]');
    if (!t) { tip.hidden = true; return; }
    tip.textContent = t.dataset.tip;
    tip.hidden = false;
    tip.style.left = Math.max(8, Math.min(e.clientX + 14, innerWidth - tip.offsetWidth - 8)) + 'px';
    tip.style.top = e.clientY + 18 + 'px';
  });

  /* ---------- account: menu, company profile, bid packs ---------- */
  const acctBtn = $('#acctBtn'), acctMenu = $('#acctMenu');
  const initialsOf = (s) => String(s || '').replace(/\(.*?\)/g, '').trim().split(/\s+/).slice(0, 2).map((w) => w[0] || '').join('').toUpperCase();
  const menu = (open) => {
    acctMenu.hidden = !open;
    acctBtn.setAttribute('aria-expanded', String(open));
    if (open) $('[role=menuitem]', acctMenu).focus();
  };
  acctBtn.addEventListener('click', () => menu(acctMenu.hidden));
  acctMenu.addEventListener('click', (e) => { if (e.target.closest('[role=menuitem]')) menu(false); });
  acctMenu.addEventListener('keydown', (e) => {
    const items = [...acctMenu.querySelectorAll('[role=menuitem]')];
    const i = items.indexOf(document.activeElement);
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
      e.preventDefault();
      items[(i + (e.key === 'ArrowDown' ? 1 : items.length - 1)) % items.length].focus();
    }
    if (e.key === 'Escape') { e.stopPropagation(); menu(false); acctBtn.focus(); }
  });
  document.addEventListener('click', (e) => { if (!acctMenu.hidden && !e.target.closest('.acct')) menu(false); });
  const applyRole = () => {
    document.querySelectorAll('[data-for]').forEach((a) => { a.hidden = a.dataset.for !== state.role; });
    $('#switchRole').textContent = buyer() ? 'Switch to bidding on tenders' : 'Switch to screening vendors';
    $('#setupAgain').textContent = buyer() ? 'Change the organisation name' : 'Run the company setup again';

    $('.brand').setAttribute('href', buyer() ? '#/screen' : '#/');
    if (buyer()) $('#profileBtn').hidden = true;
  };
  $('#switchRole').addEventListener('click', async () => {
    const to = buyer() ? 'bidder' : 'buyer';
    try {
      await api('/api/role', { role: to });
      // a firm needs its figures before a verdict means anything; a buyer needs only its name
      if (to === 'bidder' && !(state.profile && state.profile.avg_turnover_lakh != null)) { location.href = '/onboarding'; return; }
      // the same page stays open: only the hash changes, so the new role is applied here
      state.role = to; menu(false); applyRole();
      if (to === 'bidder') saveProfile(state.profile);
      const hash = to === 'buyer' ? '#/screen' : '#/';
      location.hash === hash ? route() : (location.hash = hash);
    } catch (err) { flash(err.message, true); }
  });
  const showAccount = (user) => {
    if (!user) return;
    acctBtn.innerHTML = `<i aria-hidden="true">${esc(initialsOf(user.name))}</i><span>${esc(user.name)}</span>`;
    acctBtn.title = 'Account';
    $('#acctId').innerHTML = `<b>${esc(user.name)}</b><span>${esc(user.email)}</span>`;
  };

  const YES = (v) => (v ? 'Yes' : 'No');
  const given = (v, unit = '') => (v === undefined || v === null || v === '' ? '<span class="dim">Not given</span>' : `${esc(v)}${unit}`);
  const renderCompany = async () => {
    const acct = await api('/api/profile');
    const p = acct.profile || state.profile;
    const row = (k, v) => `<dt>${k}</dt><dd>${v}</dd>`;
    const resells = !p.is_oem;
    const docs = p.documents || [];
    view.innerHTML = `<h1 class="page-title">Company profile</h1>
      <p class="lede">What the checks and the bid pack use for ${esc(p.name)}. ${acct.onboarded ? '' : 'The company setup is not finished yet.'}</p>
      <div class="pgrid">
        <section class="card"><h2>The firm</h2>
          <dl class="kv">${row('Name', esc(p.name))}${row('What the firm sells', given(p.sells))}${row('Registered MSE (Udyam)', YES(p.is_mse))}${row('DPIIT recognised startup', YES(p.is_startup))}${row('Makes the product itself', YES(p.is_oem))}
            ${row('Average yearly turnover', given(p.avg_turnover_lakh, ' lakh'))}${row('Years of experience', given(p.experience_years))}
            ${row('Most units supplied in one year', given(p.max_similar_qty_one_year))}${row('Local content', given(p.local_content_pct, '%'))}
            ${row('BIS licence', p.has_bis === true ? 'Held' : p.has_bis === false ? 'Not held' : '<span class="dim">Not given</span>')}
            ${resells ? row("Manufacturer's turnover", given(p.oem_turnover_lakh, ' lakh')) + row("Manufacturer's years of supply", given(p.oem_experience_years)) + row("Manufacturer's most units in one year", given(p.oem_max_similar_qty_one_year)) : ''}</dl>
        </section>
        <section class="card"><h2>Documents on file<small>${docs.length}</small></h2>
          ${docs.length ? `<ul class="plain-list">${docs.map((d) => `<li>${esc(d)}</li>`).join('')}</ul>` : '<p class="dim">None ticked yet. Tick them in Edit details, or on a tender page as they come in.</p>'}
        </section>
        <section class="card"><h2>For the letters in the bid pack</h2>
          <dl class="kv">${row('Registered address', given(p.address))}${row('Place of signing', given(p.place))}${row('GSTIN', given(p.gstin))}${row('PAN', given(p.pan))}
            ${row('Udyam number', given(p.udyam_no))}${row('DPIIT number', given(p.dpiit_no))}${row('Signatory', given(p.signatory_name))}${row('Designation', given(p.signatory_designation))}${row('Firm phone', given(p.phone))}${row('Firm email', given(p.email))}</dl>
          <p class="foot">The bid pack prints these on the firm's letterhead and in each letter. Anything not given is left blank to fill by hand.</p>
        </section>
      </div>
      <div class="actions"><button type="button" class="btn" data-open-profile>Edit details</button><a class="btn ghost" href="/onboarding">Run the company setup again</a></div>`;
  };

  // a pack is three files: the letters to sign (PDF and Word) and the report for the firm only
  const packLinks = (k) => {
    const ok = (u, ext) => new RegExp(`^/pack/[^/]+\\.${ext}$`).test(u || '');
    const links = [[k.letters_url, 'pdf', 'Letters (PDF)'], [k.docx_url, 'docx', 'Letters (Word)'], [k.url, 'pdf', k.letters_url ? 'Report for you' : 'Download']]
      .filter(([u, ext]) => ok(u, ext)).map(([u, , t]) => `<a class="link" href="${esc(u)}" target="_blank" rel="noopener">${t}</a>`);
    return `<span class="pack-links">${links.join(' ')}</span>`;
  };

  const renderPacks = async () => {
    const { packs } = await api('/api/packs');
    const made = (iso) => { const d = new Date(iso); return isNaN(d) ? '' : `${d.toLocaleDateString('en-IN', { day: 'numeric', month: 'short' })}, ${d.toLocaleTimeString('en-IN', { hour: '2-digit', minute: '2-digit', hour12: false })}`; };
    const rows = packs.map((k) => {
      const v = VERDICT[k.verdict] || VERDICT.needs_review;
      const open = `#/t/${encodeURIComponent(k.file || '')}`;
      const url = /^\/pack\/[^/]+\.pdf$/.test(k.url || '') ? k.url : '';
      const what = [k.letters_url ? plural((k.declarations || []).length + 1, 'letter') : (k.declarations || []).length ? plural(k.declarations.length, 'declaration') : '', k.blanks ? `${plural(k.blanks, 'blank')} to fill` : ''].filter(Boolean).join(', ');
      return `<div class="r pk"><a href="${open}"><b>${esc(itemName(k.item) || k.file)}</b><span class="by">${esc(k.buyer || '')}${k.bid_no ? ` · ${esc(k.bid_no)}` : ''}</span></a>
        <span class="cl">${esc(made(k.created))}<small>for ${esc(k.company || 'this firm')}</small></span>
        <span class="st">${chip(v.chip, v.tone)}</span><span class="why">${esc(what)}</span>
        <span>${k.exists && url ? packLinks(k) : `<a class="link" href="${open}" title="The file is no longer on the server">Make it again</a>`}</span></div>`;
    }).join('');
    view.innerHTML = `<h1 class="page-title">Bid packs</h1>
      <p class="lede">Every pack made from this account, newest first. A pack is made on a tender page with Download the bid pack.</p>
      <div class="card">${packs.length ? `<div class="r pk h"><span>Tender</span><span>Made</span><span>Verdict</span><span>Inside</span><span></span></div>${rows}` : '<p class="empty">No bid pack yet. Open a tender you can bid on and press Download the bid pack.</p>'}</div>`;
  };

  /* ---------- Find on GeM ---------- */
  let gemTimer = null;
  const GEM_SAVED = 'pb.gem.options';
  const gemWhen = (s) => when(String(s || '').replace(' ', 'T'));
  const clock = (iso) => {
    const d = new Date(iso || NaN);
    if (isNaN(d)) return '';
    const day = midnight(d) - midnight(new Date());
    const t = d.toLocaleTimeString('en-IN', { hour: 'numeric', minute: '2-digit', hour12: true });
    return day === 0 ? `today ${t}` : day === -864e5 ? `yesterday ${t}` : day === 864e5 ? `tomorrow ${t}` : `${d.toLocaleDateString('en-IN', { day: 'numeric', month: 'short' })} ${t}`;
  };
  const syncLine = (s) => {
    if (!s.mine.length) return 'Add what your firm sells to the company profile, and every open GeM bid for it is pulled in, then checked again every few hours.';
    const shown = s.mine.slice(0, 6);
    const what = `“${shown.join('”, “')}”${s.mine.length > shown.length ? ` and ${s.mine.length - shown.length} more` : ''}`;
    const now = s.now && s.now.word ? ` Now on “${s.now.word}”: ${(s.now.scanned || 0).toLocaleString('en-IN')}${s.now.total ? ` of ${s.now.total.toLocaleString('en-IN')}` : ''} bids read.` : '';
    if (s.running) return `Pulling every open GeM bid for ${what}.${now}${s.added_last ? ` ${plural(s.added_last, 'new bid')} so far.` : ''}`;
    return `Every open GeM bid for ${what} is pulled in, and checked again every ${s.every_hours} hours.${s.last_finished ? ` Last done ${clock(s.last_finished)}, ${plural(s.added_last || 0, 'new bid')}.` : ''}${s.next_at ? ` Next ${clock(s.next_at)}.` : ''}`;
  };
  const gemRows = (run) => run.results.map((r, i) => {
    const w = gemWhen(r.end_date);
    const money = r.reading ? '<span class="dim">Reading the PDF</span>'
      : [r.emd_amount ? `EMD ${inr(r.emd_amount, 1)}` : (run.options.pdfs ? 'No EMD' : ''), r.estimated_value ? `Value ${inr(r.estimated_value, 1)}` : ''].filter(Boolean).join('<br>');
    const check = !r.check_bid_id ? '<span class="dim">No bid to check</span>'
      : r.file && run.options.pdfs ? `<a class="link" href="#/t/${encodeURIComponent(r.file)}">${buyer() ? 'Screen vendors' : 'Check eligibility'}</a>`
      : `<button type="button" class="link" data-gem-check="${i}">${buyer() ? 'Screen vendors' : 'Check eligibility'}</button>`;
    return `<div class="r gm"><div class="nm"><b title="${esc(r.items)}">${esc(r.title || r.items)}</b><span class="by">${esc(r.bid_number)}${r.parent_bid_number ? ` (from ${esc(r.parent_bid_number)})` : ''} · ${esc(r.ministry)}${r.department ? ` · ${esc(r.department)}` : ''}</span></div>
      <span class="cl${w.soon ? ' soon' : ''}">${w.ok ? `${esc(w.date)}, ${esc(w.time)}` : esc(r.end_date)}<small>${esc(w.rel)}</small></span>
      <span class="num">${money || '<span class="dim">In the PDF</span>'}</span>
      <span class="why">${esc(r.tender_kind)}${r.high_value ? '<br>High value' : ''}<br>Qty ${esc(r.quantity ?? '')}</span>
      <span class="acts">${check}<a class="link" href="${esc(r.pdf_url)}" target="_blank" rel="noopener">${/\/(showradocumentPdf|showdirectradocumentPdf|list-ra-schedules)\//.test(r.pdf_url) ? 'RA on GeM' : 'Bid PDF on GeM'}</a></span></div>`;
  }).join('');
  const runLine = (run) => {
    const of = run.total_on_gem == null ? '' : ` of ${run.total_on_gem.toLocaleString('en-IN')} on GeM`;
    if (run.state === 'queued') return run.ahead ? `Waiting for ${plural(run.ahead, 'search', 'searches')} ahead of this one.` : 'Starting.';
    if (run.state === 'running') return run.page ? `Searching GeM: ${plural(run.scanned, 'bid')} read${of}, ${run.found} kept so far.` : 'Opening GeM.';
    if (run.state === 'failed') return run.message;
    return `${plural(run.found, 'bid')} kept from ${plural(run.scanned, 'bid')} read${of}.${run.state === 'stopped' ? ' Stopped early.' : ''}${run.message && run.state === 'stopped' ? ' ' + run.message : ''}`;
  };
  const showGemRun = (run) => {
    const box = $('#gemRun');
    if (!box) return;
    const live = run.state === 'running' || run.state === 'queued';
    const errs = (run.errors || []).length ? `<p class="foot">${plural(run.errors.length, 'bid PDF')} could not be read: ${esc(run.errors.slice(0, 3).join('; '))}</p>` : '';
    box.innerHTML = `<div class="card gem-run">
      <div class="gem-head"><div><h2>${live ? 'Search running' : 'Results'}</h2><p class="${run.state === 'failed' ? 'err' : 'dim'}">${esc(runLine(run))}</p></div>
        <div class="gem-btns">${live ? `<button type="button" class="btn plain sm" data-gem-stop="${esc(run.id)}">Stop</button>` : ''}
        ${run.found && !live ? `<a class="btn sm" href="/api/gem/run.csv?id=${encodeURIComponent(run.id)}">Download CSV</a>` : ''}</div></div>
      ${live ? '<div class="gem-bar"><i></i></div>' : ''}
      ${run.results.length ? `<div class="r gm h"><span>Bid</span><span>Closes</span><span class="num">EMD and value</span><span>Kind</span><span></span></div>${gemRows(run)}`
        : live ? '' : '<p class="empty">No bid matched. Loosen a filter, or raise Bids to keep.</p>'}
      ${!live && run.options.pdfs && run.found ? `<p class="foot">${buyer() ? 'These bids are now in your tender list on Screen vendors.' : 'These bids are now in All tenders too, with a verdict for your firm.'}</p>` : ''}
      ${errs}</div>`;
    box.querySelectorAll('[data-gem-check]').forEach((b) => b.addEventListener('click', async () => {
      const r = run.results[+b.dataset.gemCheck];
      b.disabled = true; b.textContent = 'Fetching the PDF';
      try {
        const { file } = await api('/api/gem/pdf', { bid_id: r.check_bid_id, bid_number: r.check_bid_number });
        location.hash = `#/t/${encodeURIComponent(file)}`;
      } catch (err) { b.disabled = false; b.textContent = buyer() ? 'Screen vendors' : 'Check eligibility'; flash(err.message, true); }
    }));
    const stop = box.querySelector('[data-gem-stop]');
    if (stop) stop.addEventListener('click', async () => { stop.disabled = true; stop.textContent = 'Stopping'; await api('/api/gem/stop', { id: run.id }).catch((e) => flash(e.message, true)); });
  };
  const followGemRun = async (id) => {
    clearTimeout(gemTimer);
    const run = await api(`/api/gem/run?id=${encodeURIComponent(id)}`);
    if (location.hash !== '#/gem') return;
    showGemRun(run);
    const live = run.state === 'running' || run.state === 'queued';
    const go = $('#gemGo');
    if (go) go.disabled = live;
    if (live) gemTimer = setTimeout(() => followGemRun(id).catch((e) => flash(e.message, true)), 1000);
    else { state.portfolio = null; if (state.gemWasRunning === id) { state.gemWasRunning = null; renderGemRecent(); } }
  };
  const gemLabel = (o) => [o.keyword && `“${o.keyword}”`, o.category && `item has “${o.category}”`, o.ministry && o.ministry, o.department && o.department,
    o.min_emd && `EMD from ${inr(o.min_emd, 1)}`, o.bid_type !== 'all' && o.bid_type, o.high_value && 'high value',
    (o.end_from || o.end_to) && `closing ${o.end_from || '…'} to ${o.end_to || '…'}`].filter(Boolean).join(', ') || 'All live bids';
  const renderGemRecent = async () => {
    const box = $('#gemRecent');
    if (!box) return;
    const { runs } = await api('/api/gem/meta');
    box.innerHTML = runs.length ? `<section class="card"><h2>Your recent searches</h2>${runs.map((r) => `<button type="button" class="gem-past" data-gem-run="${esc(r.id)}">
      <span>${esc(gemLabel(r.options))}</span><span class="dim">${esc(r.started.replace('T', ' ').slice(0, 16))} · ${plural(r.found || 0, 'bid')}${r.state === 'running' ? ' · running' : r.state === 'queued' ? ' · waiting' : r.state === 'failed' ? ' · failed' : ''}</span></button>`).join('')}</section>` : '';
    box.querySelectorAll('[data-gem-run]').forEach((b) => b.addEventListener('click', () => followGemRun(b.dataset.gemRun).catch((e) => flash(e.message, true))));
  };
  const syncCard = (s) => `<section class="card lav gem-sync"><div><span class="eyebrow">Auto-sync</span><p>${esc(syncLine(s))}</p></div>
    <div class="gem-btns">${s.mine.length ? `<button type="button" class="btn plain sm" data-sync-now${s.running ? ' disabled' : ''}>${s.running ? 'Syncing' : 'Sync now'}</button>` : ''}<button type="button" class="btn ghost sm" data-open-profile>${s.mine.length ? 'Change what you sell' : 'Add what you sell'}</button></div></section>`;
  const wireSync = (root, again) => {
    const b = root.querySelector('[data-sync-now]');
    if (b) b.addEventListener('click', async () => { b.disabled = true; b.textContent = 'Syncing'; try { await api('/api/gem/sync', {}); again(); } catch (e) { flash(e.message, true); } });
  };
  const renderGem = async () => {
    const meta = await api('/api/gem/meta');
    let saved = {};
    try { saved = JSON.parse(localStorage.getItem(GEM_SAVED)) || {}; } catch { /* defaults */ }
    // a first search reads each bid PDF, so what it finds lands in the firm's own list with a verdict
    const o = { ...meta.defaults, pdfs: true, max_tenders: Math.min(20, meta.defaults.max_tenders || 20), ...saved };
    const sel = (name, pairs) => `<select name="${name}">${pairs.map(([v, t]) => `<option value="${esc(v)}"${String(o[name]) === v ? ' selected' : ''}>${esc(t)}</option>`).join('')}</select>`;
    const txt = (name, label, ph, type = 'text', extra = '') => `<label class="field"><span>${label}</span><input name="${name}" type="${type}" value="${esc(name === 'min_emd' && !o[name] ? '' : o[name] ?? '')}" placeholder="${esc(ph)}" ${extra}></label>`;
    view.innerHTML = `<h1 class="page-title">Find on GeM</h1>
      <p class="lede">Search the live bids on the Government e-Marketplace and pull them in. Each bid shows up as soon as it is found, and lands in All tenders with a verdict for your firm.</p>
      <div id="gemSync">${syncCard(meta.sync)}</div>
      <form class="card gem-form" id="gemForm">
        <div class="gem-grid">
          ${txt('keyword', 'Search GeM for', 'furniture, CCTV, laptop')}
          ${txt('category', 'Item or title contains', 'optional')}
          ${txt('ministry', 'Ministry contains', 'e.g. Defence')}
          ${txt('department', 'Department contains', 'optional')}
          ${txt('min_emd', 'EMD at least (₹)', '0', 'number', 'min="0" step="1000"')}
          ${txt('max_tenders', 'Bids to keep', '50', 'number', 'min="1" max="1000"')}
          <label class="field"><span>Bid type</span>${sel('bid_type', Object.entries(meta.bid_types))}</label>
          <label class="field"><span>Status</span>${sel('status', [['ongoing', 'Open now'], ['status', 'Under evaluation or awarded'], ['cancelled', 'Cancelled']])}</label>
          ${txt('end_from', 'Closing from', '', 'date')}
          ${txt('end_to', 'Closing by', '', 'date')}
          <label class="field"><span>Order</span>${sel('sort', [['end_oldest', 'Closing soonest'], ['end_latest', 'Closing latest'], ['start_latest', 'Newest first'], ['start_oldest', 'Oldest first']])}</label>
          ${txt('max_pages', 'Pages to read (10 bids a page)', '100', 'number', 'min="1" max="500"')}
        </div>
        <div class="checks">
          <label class="tick"><input type="checkbox" name="pdfs"${o.pdfs ? ' checked' : ''}> Read each bid PDF for its EMD, value and verdict, and add it to All tenders</label>
          <label class="tick"><input type="checkbox" name="high_value"${o.high_value ? ' checked' : ''}> High value bids only</label>
        </div>
        <div class="actions"><button class="btn" type="submit" id="gemGo">Search GeM</button>
          <span class="dim gem-hint">Rows appear as they are found. With PDFs, 20 bids take about half a minute.</span></div>
      </form>
      <section id="gemRun"></section>
      <div id="gemRecent"></div>`;
    wireSync($('#gemSync'), async () => { $('#gemSync').innerHTML = syncCard(await api('/api/gem/sync')); wireSync($('#gemSync'), () => {}); });
    $('#gemForm').addEventListener('submit', async (e) => {
      e.preventDefault();
      const f = e.target;
      const opts = {};
      for (const k of ['keyword', 'category', 'ministry', 'department', 'bid_type', 'status', 'end_from', 'end_to', 'sort']) opts[k] = f[k].value.trim();
      for (const k of ['min_emd', 'max_tenders', 'max_pages']) opts[k] = f[k].value === '' ? meta.defaults[k] : Number(f[k].value);
      opts.pdfs = f.pdfs.checked; opts.high_value = f.high_value.checked;
      if (opts.min_emd > 0 && !opts.pdfs) { opts.pdfs = true; f.pdfs.checked = true; }
      localStorage.setItem(GEM_SAVED, JSON.stringify(opts));
      $('#gemGo').disabled = true;
      try {
        const run = await api('/api/gem/run', { options: opts });
        flash('');
        state.gemWasRunning = run.id;
        await followGemRun(run.id);
      } catch (err) { $('#gemGo').disabled = false; flash(err.message, true); }
    });
    await renderGemRecent();
    if (meta.runs.length) await followGemRun(meta.runs[0].id);
  };

  /* pull what someone searched for in All tenders straight from GeM */
  const pull = { run: null, timer: null, seen: -1 };
  const pullBox = () => {
    const box = $('#gemPull');
    if (!box) return;
    const q = state.q.trim();
    const r = pull.run;
    if (r && (r.state === 'running' || r.state === 'queued')) {
      box.innerHTML = `<span class="gem-spin" aria-hidden="true"></span><span>Pulling “${esc(r.options.keyword)}” from GeM: ${esc(runLine(r))} New bids appear in the list as each is read.</span>`;
    } else if (r && r.options.keyword.toLowerCase() === q.toLowerCase()) {
      box.innerHTML = `<span>${r.state === 'failed' ? esc(r.message) : `Pulled ${plural(r.found, 'bid')} for “${esc(r.options.keyword)}” from GeM.`}</span><a class="link" href="#/gem">See them on Find on GeM</a>`;
    } else if (q.length >= 3) {
      box.innerHTML = `<span>Looking for “${esc(q)}” beyond these tenders?</span><button type="button" class="btn plain sm" data-pull>Pull “${esc(q)}” from GeM</button>`;
    } else box.innerHTML = '';
    box.hidden = !box.innerHTML;
  };
  const followPull = async () => {
    clearTimeout(pull.timer);
    if (!pull.run || location.hash !== '#/all') return;
    try { pull.run = await api(`/api/gem/run?id=${encodeURIComponent(pull.run.id)}`); } catch (e) { flash(e.message, true); return; }
    const read = pull.run.results.filter((x) => !x.reading).length;
    const live = pull.run.state === 'running' || pull.run.state === 'queued';
    if (read !== pull.seen || !live) {  // a newly read bid: refresh the list so it shows up
      pull.seen = read;
      try {
        const p = await portfolio(true);
        if ($('#rows')) {
          allRows();
          $('#allLede').innerHTML = allLede(p);
          const n = { all: p.n, ...p.verdicts };
          document.querySelectorAll('[data-filter]').forEach((b) => { const c = b.querySelector('span'); if (c && b.dataset.filter in n) c.textContent = n[b.dataset.filter] || 0; });
        }
      } catch { /* keep the old list */ }
    }
    pullBox();
    if (live) pull.timer = setTimeout(followPull, 1500);
  };
  document.addEventListener('click', async (e) => {
    const b = e.target.closest('[data-pull]');
    if (!b) return;
    b.disabled = true;
    try {
      pull.run = await api('/api/gem/run', { options: { keyword: state.q.trim(), max_tenders: 20, pdfs: true } });
      pull.seen = -1;
      flash('');
      pullBox();
      followPull();
    } catch (err) { b.disabled = false; flash(err.message, true); }
  });

  /* ---------- screen vendors (the buyer's side) ---------- */
  // the example follows the tender picked: one maker of the thing, one small dealer, one firm that sells something else
  const screenExample = (item) => {
    const thing = (item || '').split(/\s+,\s+/)[0].replace(/\s*\((?:[VQ]\d+|PAC Only)[^)]*\)/gi, '').split(/\s+-\s+/)[0].replace(/\s+(?:conforming|confirming|as per|isi marked)\b.*$/i, '').replace(/\s+/g, ' ').trim().toLowerCase();
    if (!thing) return SCREEN_EXAMPLE;
    return `Sai Tech Manufacturing
We make ${thing} in Pune, about 500 units a month. Turnover 6 crore, since 2012. ISO 9001 certified. Udyam registered.

Ganesh Enterprises
We are dealers of ${thing}. Turnover 45 lakh, 2 years of experience.

Shree Steel Industries
We make stainless steel vessels in Ludhiana. Turnover 2 crore, since 2017.`;
  };
  const SCREEN_EXAMPLE = `Shree Steel Industries
We make stainless steel vessels in Ludhiana, about 1,000 units a month. Turnover 2 crore, since 2017. Udyam registered.

Kumar Traders
We are dealers of steel utensils and pressure cookers. Turnover 40 lakh, 3 years of experience.`;
  const screen = { file: '', text: '', csv: '', csvName: '', result: null, tenders: [] };
  const VERDICT_BUYER = { eligible: ['Qualifies', 'go'], eligible_with_exemption: ['Qualifies (relaxation)', 'wv'], needs_review: ['Check papers', 'rv'], not_eligible: ['Does not qualify', 'no'] };
  const screenGrid = (res) => {
    const c = res.counts;
    const head = `<div class="sg-r sg-h"><span>Vendor</span><span>Verdict</span>${res.columns.map((k) => `<span title="${esc(k)}">${esc(k.length > 34 ? k.slice(0, 32) + '…' : k)}</span>`).join('')}</div>`;
    const rows = res.rows.map((v) => {
      // why a vendor fails, in full; what is only to check, as one line (the reasons are on the cells)
      const fails = res.columns.filter((k) => v.cells[k] && v.cells[k].status === 'fail').map((k) => `<li><b>${esc(k)}:</b> ${esc(v.cells[k].reason)}</li>`);
      const checks = res.columns.filter((k) => v.cells[k] && v.cells[k].status === 'review').map((k) => low(k.replace(/^Buyer's condition: /, '')));
      const notes = fails.join('') + (checks.length ? `<li class="chk"><b>Papers to see:</b> ${esc(join(checks))}</li>` : '');
      return `<div class="sg-r"><span><b>${esc(v.name)}</b>${v.sells ? `<span class="by">Sells ${esc(v.sells)}</span>` : '<span class="by dim">No product given</span>'}${notes ? `<ul class="why-list">${notes}</ul>` : ''}</span><span>${chip(...VERDICT_BUYER[v.verdict])}</span>${res.columns.map((k) => {
        const cell = v.cells[k];
        if (!cell) return '<span class="dim">–</span>';
        const [label, tone] = STATUS[cell.status] || STATUS.review;
        return `<span title="${esc(cell.reason)}">${chip(label, tone)}${cell.company && cell.company !== 'not given' ? `<small>${esc(String(cell.company).slice(0, 40))}</small>` : ''}</span>`;
      }).join('')}</div>`;
    }).join('');
    return `<div class="screen-head"><div><h2 title="${esc(res.tender.item)}">${esc(itemName(res.tender.item) || 'Tender')}</h2><p class="dim">${esc(res.tender.buyer || '')}${res.tender.bid_no ? ` · ${esc(res.tender.bid_no)}` : ''}${res.tender.quantity ? ` · ${res.tender.quantity.toLocaleString('en-IN')} units` : ''}${res.tender.delivery_days ? ` in ${res.tender.delivery_days} days` : ''}</p>
        <p class="screen-count">${plural(res.rows.length, 'vendor')}: <b>${c.eligible + c.eligible_with_exemption}</b> qualify, <b>${c.needs_review}</b> to check papers, <b>${c.not_eligible}</b> do not qualify.</p></div>
        <div class="gem-btns"><button type="button" class="btn ghost sm" id="screenCsv">Download CSV</button><button type="button" class="btn ghost sm" id="screenPrint">Print</button></div></div>
      <div class="screen-grid" style="--cols:${res.columns.length}">${head}${rows}</div>
      <p class="foot dim">Every cell is the same rule the sellers' side uses, run on what each vendor said. Hover a cell for its reason. A vendor's own word is not proof: ask for the papers before award.</p>`;
  };
  const renderScreen = async () => {
    const { tenders } = await api('/api/screen/tenders');
    screen.tenders = tenders;
    tenders.sort((a, b) => String(a.item).localeCompare(String(b.item)));
    if (screen.file && !tenders.some((x) => x.file === screen.file)) tenders.unshift({ file: screen.file, item: screen.file, buyer: '' });
    if (!screen.file && tenders.length === 1) screen.file = tenders[0].file;
    view.innerHTML = `<div class="page-head"><div><span class="eyebrow">${esc(state.profile.name || 'For buyers')}</span><h1 class="page-title">Screen the vendors on a tender</h1>
        <p>List who offered, in plain words or as a CSV. Each vendor is checked against every condition of the tender, with the reason in words, so you see who qualifies before you open a single file.</p></div></div>
      <form class="card screen-form" id="screenForm">
        <div class="screen-cols">
          <div><label class="field"><span>Tender</span><select name="file"><option value="">${tenders.length ? 'Pick a tender' : 'No tender yet: upload one or find it on GeM'}</option>${tenders.map((x) => `<option value="${esc(x.file)}"${x.file === screen.file ? ' selected' : ''}>${esc((itemName(x.item) || 'Item not stated').slice(0, 90))}: ${esc((x.buyer || '').slice(0, 50))}</option>`).join('')}</select></label>
            <p class="dim small">${tenders.length ? 'Or ' : ''}<button type="button" class="link" id="screenPdf">${tenders.length ? 'upload the tender PDF' : 'Upload the tender PDF'}</button>, or <a class="link" href="#/gem">find it on GeM</a> by bid number or item.<input type="file" id="screenPdfFile" accept="application/pdf" hidden></p></div>
          <div><label class="field"><span>Vendors in plain words: the name on the first line, then what it makes, how much, turnover, years. A blank line between vendors.</span>
            <textarea name="text" rows="9" placeholder="${esc(SCREEN_EXAMPLE)}">${esc(screen.text)}</textarea></label>
            <p class="dim small">Or <button type="button" class="link" id="screenCsvPick">use a CSV</button>${screen.csvName ? ` (<b>${esc(screen.csvName)}</b>, <button type="button" class="link" id="screenCsvClear">clear</button>)` : ''} in the <a class="link" href="/api/screen/template.csv">template's columns</a>.<input type="file" id="screenCsvFile" accept=".csv,text/csv" hidden></p></div>
        </div>
        <div class="actions"><button class="btn" type="submit">Screen the vendors</button><button type="button" class="btn ghost sm" id="screenExample">Fill an example</button></div>
      </form>
      <section class="card" id="screenOut"${screen.result ? '' : ' hidden'}>${screen.result ? screenGrid(screen.result) : ''}</section>`;
  };
  view.addEventListener('submit', async (e) => {
    if (e.target.id !== 'screenForm') return;
    e.preventDefault();
    const f = e.target;
    screen.file = f.file.value; screen.text = f.text.value;
    if (!screen.file) return flash('Pick a tender first', true);
    if (!screen.csv && !screen.text.trim()) return flash('Add the vendors first', true);
    const btn = f.querySelector('[type=submit]');
    btn.disabled = true; btn.textContent = 'Screening…';
    try {
      screen.result = await api('/api/screen', screen.csv ? { file: screen.file, csv: screen.csv } : { file: screen.file, text: screen.text });
      const out = $('#screenOut');
      out.innerHTML = screenGrid(screen.result); out.hidden = false;
      out.scrollIntoView({ behavior: 'smooth', block: 'start' });
    } catch (err) { flash(err.message, true); }
    btn.disabled = false; btn.textContent = 'Screen the vendors';
  });
  view.addEventListener('click', (e) => {
    const id = e.target.closest('button')?.id;
    if (id === 'screenExample') {
      const f = $('#screenForm'), t = screen.tenders.find((x) => x.file === f.file.value);
      f.text.value = screenExample(t && t.item); screen.csv = ''; screen.csvName = '';
    }
    if (id === 'screenPdf') $('#screenPdfFile').click();
    if (id === 'screenCsvPick') $('#screenCsvFile').click();
    if (id === 'screenCsvClear') { screen.csv = ''; screen.csvName = ''; screen.text = $('#screenForm').text.value; renderScreen(); }
    if (id === 'screenPrint') print();
    if (id === 'screenCsv' && screen.result) {
      const a = document.createElement('a');
      a.href = URL.createObjectURL(new Blob([screen.result.csv], { type: 'text/csv' }));
      a.download = `vendors-${(screen.result.tender.bid_no || 'tender').replace(/[^A-Za-z0-9]+/g, '-')}.csv`;
      a.click(); setTimeout(() => URL.revokeObjectURL(a.href), 1000);
    }
  });
  view.addEventListener('change', async (e) => {
    if (e.target.id === 'screenCsvFile' && e.target.files[0]) {
      const file = e.target.files[0];
      screen.csv = await file.text(); screen.csvName = file.name; screen.file = $('#screenForm').file.value; screen.text = $('#screenForm').text.value;
      return renderScreen();
    }
    if (e.target.id === 'screenPdfFile' && e.target.files[0]) {
      const file = e.target.files[0];
      try {
        const r = await api(`/api/upload?name=${encodeURIComponent(file.name)}`, file, true);
        screen.file = r.file; screen.text = $('#screenForm').text.value;
        await renderScreen();
        const sel = $('#screenForm').file;
        if (![...sel.options].some((o) => o.value === r.file)) sel.insertAdjacentHTML('beforeend', `<option value="${esc(r.file)}" selected>${esc(file.name)} (uploaded)</option>`);
        sel.value = r.file;
      } catch (err) { flash(err.message, true); }
    }
  });

  /* ---------- routing ---------- */
  const route = async () => {
    if (buyer()) {
      // a buyer's working page is the vendor screen; a tender link opens it there
      const t = location.hash.match(/^#\/t\/(.+)$/);
      if (t) { screen.file = decodeURIComponent(t[1]); screen.result = null; return location.replace('#/screen'); }
      if (!['#/screen', '#/gem'].includes(location.hash)) return location.replace('#/screen');
    }
    const m = location.hash.match(/^#\/t\/(.+)$/);
    if (!m) state.from = location.hash || '#/';
    const page = { '#/company': renderCompany, '#/packs': renderPacks }[location.hash];
    const tab = m || page ? '' : { '#/all': 'all', '#/patterns': 'patterns', '#/more': 'more', '#/gem': 'gem', '#/screen': 'screen' }[location.hash] || 'week';
    document.querySelectorAll('.tabs a').forEach((a) => (a.dataset.tab === tab ? a.setAttribute('aria-current', 'page') : a.removeAttribute('aria-current')));
    closeSheet();
    tip.hidden = true;
    clearTimeout(gemTimer);
    clearTimeout(pull.timer);
    try {
      if (m) await renderTender(decodeURIComponent(m[1]));
      else if (page) { current = null; await page(); }
      else {
        current = null;
        await ({ all: renderAll, patterns: renderPatterns, more: renderMore, gem: renderGem, screen: renderScreen }[tab] || renderWeek)();
      }
    } catch (err) {
      view.innerHTML = '';
      flash(err.message, true);
    }
    scrollTo(0, 0);
  };
  addEventListener('hashchange', route);

  (async () => {
    try {
      const [meta, me] = await Promise.all([api('/api/meta'), api('/api/me').catch(() => ({}))]);
      state.meta = meta;
      state.role = (me.user && me.user.role) || 'bidder';
      let saved = null;
      try { saved = JSON.parse(localStorage.getItem('tba.profile')); } catch { /* fall back to the preset */ }
      if (me.profile && me.profile.name) saved = me.profile;
      showAccount(me.user);
      saveProfile(saved && saved.name ? saved : { ...state.meta.presets[0] });
      applyRole();
      route();
    } catch (err) { flash(`The app could not start: ${err.message}`, true); }
  })();
})();
