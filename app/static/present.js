// PakkaBid deck: 1920x1080 stage, keyboard nav, hash keeps the slide, ?print for paper.
(() => {
  const stage = document.getElementById('stage');
  const slides = [...document.querySelectorAll('.slide')];
  const N = slides.length;
  const print = /[?&]print\b/.test(location.search);
  if (print) document.body.classList.add('print');

  // light header like the portal shell, on every slide
  const logo = '<img src="/static/img/brand/logo.svg" alt="PakkaBid">';
  slides.forEach((s, i) => {
    const hd = document.createElement('header');
    hd.className = 'hd';
    hd.innerHTML = `<div class="brand">${logo}</div><div class="sec">${s.dataset.sec || ''}</div>` +
      `<div class="ev">IIM Mumbai BUILDATHON, 6 Dec 2026</div>`;
    s.prepend(hd);
    const pn = document.createElement('div');
    pn.className = 'pnum'; pn.textContent = `${i + 1} / ${N}`;
    s.append(pn);
  });

  // numbers: static fallback, then live from /api/stats
  const inr = (n) => Number(n).toLocaleString('en-IN');
  const D = {
    n: 60, pagesTotal: 516, pagesRange: '5 to 17', pagesMedian: 8, asksSize: 46, relaxMse: 24, relaxStartup: 15,
    emdN: 24, bis: 14, canBid: 24, eligible: 20, waiver: 4, review: 3, no: 33, waived: '27,32,030', opened: 4,
    ladderStart: 24, ladderEnd: 33, ladderAdds: 9, nearMisses: 22, extended: 8, terms: 33, termsRead: 30, clauses: 441,
    topFail: 'Past experience', topFailN: 18, closing: '7 to 12 Dec 2026',
    showItem: 'Decorative Lightning Pole (V2) (Q3), E-municipalities, Uttar Pradesh', showBid: 'GEM/2026/B/8326400',
  };
  const months = ['Jan','Feb','Mar','Apr','May','Jun','Jul','Aug','Sep','Oct','Nov','Dec'];
  function fromApi(s) {
    const d = {};
    const set = (k, v) => { if (v !== undefined && v !== null && v !== '') d[k] = v; };
    set('n', s.n);
    if (s.pages) { set('pagesTotal', s.pages.total); set('pagesMedian', s.pages.median);
      if (s.pages.min != null && s.pages.max != null) d.pagesRange = `${s.pages.min} to ${s.pages.max}`; }
    set('asksSize', s.asks_size); set('relaxMse', s.relax_mse); set('relaxStartup', s.relax_startup); set('bis', s.bis);
    if (s.emd) set('emdN', s.emd.n);
    if (s.clauses) set('clauses', s.clauses.total);
    set('extended', s.extended); set('terms', s.terms_files); set('termsRead', s.terms_files_read);
    if (s.closing && s.closing.first && s.closing.last) {
      const a = new Date(s.closing.first), b = new Date(s.closing.last);
      if (!isNaN(a) && !isNaN(b)) d.closing = a.getMonth() === b.getMonth()
        ? `${a.getDate()} to ${b.getDate()} ${months[b.getMonth()]} ${b.getFullYear()}`
        : `${a.getDate()} ${months[a.getMonth()]} to ${b.getDate()} ${months[b.getMonth()]} ${b.getFullYear()}`;
    }
    const m = s.demo;
    if (m) {
      const v = m.verdicts || {};
      if (v.eligible != null) { d.eligible = v.eligible; d.waiver = v.eligible_with_exemption || 0; d.review = v.needs_review || 0;
        d.no = v.not_eligible || 0; d.canBid = d.eligible + d.waiver; }
      if (m.exempt_emd_rupees != null) d.waived = inr(m.exempt_emd_rupees);
      set('opened', m.opened_by_status);
      if (m.ladder) { set('ladderStart', m.ladder.start); set('ladderEnd', m.ladder.end); set('nearMisses', m.ladder.near_misses);
        if (m.ladder.start != null && m.ladder.end != null) d.ladderAdds = m.ladder.end - m.ladder.start; }
      if (m.fail_reasons && m.fail_reasons[0]) { d.topFail = m.fail_reasons[0].name; d.topFailN = m.fail_reasons[0].count; }
      const sc = m.showcase;
      if (sc) { if (sc.bid_no) d.showBid = sc.bid_no; if (sc.item) d.showItem = `${sc.item}, ${sc.buyer || ''}`.replace(/, $/, ''); d.checks = sc.checks; }
    }
    return d;
  }

  function fill(v) {
    document.querySelectorAll('[data-k]').forEach((el) => { const k = el.dataset.k; if (v[k] !== undefined) el.textContent = v[k]; });
    document.querySelectorAll('.fl[data-w]').forEach((el) => { el.style.setProperty('--w', `${(100 * v[el.dataset.w]) / v.n}%`); });
    const lad = document.getElementById('lad');
    lad.style.setProperty('--a', (100 * v.ladderStart) / v.n);
    lad.style.setProperty('--b', (100 * (v.ladderEnd - v.ladderStart)) / v.n);
    const parts = [['go', v.eligible, 'can bid', '#24a148'], ['wv', v.waiver, 'on a waiver', '#0f62fe'],
      ['rv', v.review, 'check first', '#f1c21b'], ['no', v.no, 'cannot bid', '#da1e28']];
    document.getElementById('stack').innerHTML = parts.map((p) => `<i style="flex:${p[1]};background:${p[3]}"></i>`).join('');
    document.getElementById('legend').innerHTML = parts.map((p) => `<span class="tag ${p[0]}">${p[1]} ${p[2]}</span>`).join('');
    // title slide card from the real showcase bid
    if (Array.isArray(v.checks) && v.checks.length) {
      const map = { pass: ['go', 'Met', ''], exempt: ['wv', 'Waived', 'wv'], fail: ['no', 'Not met', 'no'], review: ['rv', 'Check first', 'rv'] };
      const rows = v.checks.slice(0, 4).map((c) => {
        const t = map[c.status] || map.review;
        const sub = c.required && c.company ? `Asks ${c.required}, you have ${c.company}` : (c.reason || '');
        const esc = (x) => String(x).replace(/[&<>]/g, (ch) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;' }[ch]));
        return `<div class="row"><div class="rt"><b>${esc(c.name)}</b><span>${esc(sub)}</span></div>` +
          (c.page ? `<span class="pg">p. ${c.page}</span>` : '') + `<span class="tag ${t[0]}">${t[1]}</span></div>`;
      });
      document.getElementById('rows').innerHTML = rows.join('');
      document.getElementById('segs').innerHTML = v.checks.map((c) => `<i class="${(map[c.status] || map.review)[2]}"></i>`).join('');
    }
  }
  fill(D);
  fetch('/api/stats').then((r) => (r.ok ? r.json() : Promise.reject(r.status)))
    .then((s) => fill(Object.assign({}, D, fromApi(s)))).catch(() => {});

  const lu = document.getElementById('liveurl');
  // the public address; shown even when the slides run from this laptop
  if (lu && location.host && !/^(127\.0\.0\.1|localhost)/.test(location.host)) lu.textContent = location.host;

  if (print) return;

  // fit the stage
  function fit() {
    const k = Math.min(innerWidth / 1920, innerHeight / 1080);
    stage.style.transform = `translate(-50%, -50%) scale(${k})`;
    stage.style.transformOrigin = 'center center';
  }
  addEventListener('resize', fit); fit();

  // navigation
  const prog = document.getElementById('prog');
  const count = document.getElementById('count');
  let cur = -1;
  function go(i, fromHash) {
    i = Math.max(0, Math.min(N - 1, i));
    if (i === cur) return;
    if (cur >= 0) slides[cur].classList.remove('on');
    cur = i;
    slides[cur].classList.add('on');
    prog.style.width = `${((cur + 1) / N) * 100}%`;
    count.textContent = `${cur + 1} / ${N}`;
    if (!fromHash) history.replaceState(null, '', `#${cur + 1}`);
  }
  const fromHash = () => { const n = parseInt(location.hash.slice(1), 10); return isNaN(n) ? 0 : n - 1; };
  go(fromHash(), true);
  addEventListener('hashchange', () => go(fromHash(), true));

  let typed = ''; let tmr = 0;
  addEventListener('keydown', (e) => {
    if (e.metaKey || e.ctrlKey || e.altKey) return;
    const k = e.key;
    if (k === 'ArrowRight' || k === ' ' || k === 'PageDown' || k === 'ArrowDown') { e.preventDefault(); go(cur + 1); }
    else if (k === 'ArrowLeft' || k === 'PageUp' || k === 'ArrowUp') { e.preventDefault(); go(cur - 1); }
    else if (k === 'Home') { e.preventDefault(); go(0); }
    else if (k === 'End') { e.preventDefault(); go(N - 1); }
    else if (k === 'f' || k === 'F') {
      if (document.fullscreenElement) document.exitFullscreen(); else document.documentElement.requestFullscreen().catch(() => {});
    } else if (/^[0-9]$/.test(k)) {
      // type 1 then 2 quickly for slide 12
      typed += k; clearTimeout(tmr);
      const n = parseInt(typed, 10);
      if (n >= 1 && n <= N) go(n - 1);
      tmr = setTimeout(() => { typed = ''; }, 700);
      if (typed.length >= 2) typed = '';
    }
  });
  // click right two thirds = next, left third = previous (not on links)
  stage.addEventListener('click', (e) => {
    if (e.target.closest('a')) return;
    const r = stage.getBoundingClientRect();
    if (e.clientX - r.left < r.width / 3) go(cur - 1); else go(cur + 1);
  });
})();
