(() => {
  const $ = (s, el = document) => el.querySelector(s);
  const $$ = (s, el = document) => [...el.querySelectorAll(s)];
  const esc = (v) => String(v ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const calm = matchMedia('(prefers-reduced-motion: reduce)').matches;
  const num = (n) => Number(n).toLocaleString('en-IN');
  const rupees = (n) => `₹${num(n)}`;
  const lakh = (n) => (n >= 1e7 ? `₹${(n / 1e7).toLocaleString('en-IN', { maximumFractionDigits: 2 })} crore` : n >= 1e5 ? `₹${(n / 1e5).toLocaleString('en-IN', { maximumFractionDigits: 1 })} lakh` : rupees(n));
  const short = (t) => t.replace(/^Get /, '').replace(/ for the product$/, '');
  const get = (o, path) => path.split('.').reduce((v, k) => (v == null ? v : v[k]), o);
  const STATUS = { pass: ['Met', 'go'], fail: ['Not met', 'no'], exempt: ['Waived', 'wv'], review: ['Check', 'rv'] };
  const one = (s) => String(s ?? '').replace(/\b1 (years|units|days|hours)\b/g, (m, w) => `1 ${w.slice(0, -1)}`);
  const day = (iso) => new Date(iso).toLocaleDateString('en-IN', { day: 'numeric', month: 'short' });

  /* nav border once the page scrolls */
  const nav = $('.l-nav');
  const onScroll = () => nav.classList.toggle('scrolled', scrollY > 8);
  addEventListener('scroll', onScroll, { passive: true });
  onScroll();

  /* mark the section in view with the blue underline in the nav */
  const navLinks = $$('.l-links a[href^="#"]');
  const spy = () => {
    let cur = null;
    navLinks.forEach((a) => { const s = $(a.getAttribute('href')); if (s && s.getBoundingClientRect().top < 120) cur = a; });
    navLinks.forEach((a) => a.classList.toggle('on', a === cur));
  };
  addEventListener('scroll', spy, { passive: true });
  spy();

  /* try the demo: log in to the demo account, then open the app */
  $$('[data-demo]').forEach((b) => b.addEventListener('click', async () => {
    const err = $('#demoErr');
    b.disabled = true;
    try {
      const r = await fetch('/api/login', { method: 'POST', body: JSON.stringify({ email: 'demo@tenderbid.local', password: 'demo1234' }) });
      if (!r.ok) throw new Error((await r.json().catch(() => ({}))).error || `Server answered ${r.status}`);
      location.href = '/app';
    } catch (e) {
      err.textContent = `The demo could not open: ${e.message}`;
      err.hidden = false;
      b.disabled = false;
    }
  }));

  /* count a number up when it comes into view */
  const countUp = (el, to, fmt) => {
    if (calm || !isFinite(to)) { el.textContent = fmt(to); return; }
    const t0 = performance.now(), dur = 1100;
    const tick = (t) => {
      const k = Math.min(1, (t - t0) / dur);
      const e = 1 - Math.pow(1 - k, 3);
      el.textContent = fmt(k < 1 ? Math.round(to * e) : to);
      if (k < 1) requestAnimationFrame(tick);
    };
    requestAnimationFrame(tick);
  };

  /* scroll reveal, with a small stagger inside each group */
  const seen = new IntersectionObserver((entries) => {
    entries.forEach((en) => {
      if (!en.isIntersecting) return;
      en.target.classList.add('in');
      seen.unobserve(en.target);
      $$('[data-n]', en.target).forEach(fire);
      if (en.target.matches('[data-n]')) fire(en.target);
      if (en.target.querySelector('#ladTrack')) ladder();
      if (en.target.querySelector('#docsMock')) tickDocs();
    });
  }, { threshold: 0.18, rootMargin: '0px 0px -40px 0px' });
  const groups = new Map();
  $$('.reveal').forEach((el) => {
    const g = el.parentElement;
    const i = groups.get(g) || 0;
    groups.set(g, i + 1);
    el.style.setProperty('--d', `${Math.min(i, 5) * 0.08}s`);
    seen.observe(el);
  });

  let S = null;
  function fire(el) {
    if (el.dataset.done || !S) return;
    el.dataset.done = '1';
    const v = get(S, el.dataset.n);
    if (v == null) { el.textContent = ''; return; }
    countUp(el, Number(v), el.hasAttribute('data-money') ? lakh : num);
  }

  /* ---------- fill the page from the live API ---------- */
  const fill = (s) => {
    const v = s.demo.verdicts || {};
    s.demo.can = (v.eligible || 0) + (v.eligible_with_exemption || 0);
    s.terms_files_unread = Math.max(0, (s.terms_files || 0) - (s.terms_files_read || 0));
    S = s;
    const closing = s.closing.first && s.closing.last ? `${day(s.closing.first)} to ${day(s.closing.last)} 2026`.replace(/ Dec to/, ' to') : '';
    const text = { closing, 'clauses.avg': String(s.clauses.avg), 'emd.total': rupees(s.emd.total) };
    $$('[data-t]').forEach((el) => { el.textContent = text[el.dataset.t] ?? ''; });
    // every number gets its final value first, so a printout, a fast scroll or a
    // missed observer never shows a blank; it counts up again when its section appears
    $$('[data-n]').forEach((el) => { const v = get(s, el.dataset.n); el.textContent = v == null ? '' : (el.hasAttribute('data-money') ? lakh : num)(Number(v)); });
    // numbers already on screen count up now; the rest wait for their section
    $$('[data-n]').forEach((el) => { const r = el.closest('.reveal'); if (!r || r.classList.contains('in')) fire(el); });
    $('#liveNote').textContent = `Fetched from the app's own API at ${new Date().toLocaleTimeString('en-IN', { hour: '2-digit', minute: '2-digit', hour12: false })}, answered by the real parser and rules. The sample firm is fictional.`;
    hero(s);
    features(s);
  };

  const hero = (s) => {
    const t = s.demo.showcase;
    const n = s.n, can = s.demo.can;
    if (t) {
      $('#mockItem').textContent = `${t.item || 'Tender'}${t.buyer ? `, ${t.buyer}` : ''}`;
      $('#mockSeg').innerHTML = t.checks.map((k, i) => `<i class="${esc(k.status)}" style="animation-delay:${0.2 + i * 0.12}s"></i>`).join('');
      $('#mockRows').innerHTML = t.checks.slice(0, 4).map((k, i) => {
        const nums = /\d/.test(k.required ?? '') && /\d/.test(k.company ?? '');
        const desc = nums ? `Asks ${k.required}, you have ${k.company}` : k.reason || k.required || '';
        const [label, tone] = STATUS[k.status] || STATUS.review;
        return `<div class="mock-row in" style="animation-delay:${0.15 + i * 0.12}s"><div><b>${esc(k.name)}</b><span class="d">${esc(one(desc))}</span></div>${Number(k.page) ? `<span class="ref">p. ${Number(k.page)}</span>` : '<span></span>'}<span class="chip ${tone}">${label}</span></div>`;
      }).join('');
      $('#mockCap').textContent = `A real GeM bid, ${t.bid_no}, read live for the sample MSE firm (fictional).`;
      const d = t.docs;
      if (d.total) {
        $('#fDocsN').textContent = `${d.have} of ${d.total} in hand`;
        $('#fEmd').textContent = t.emd_amount ? `Deposit of ${rupees(t.emd_amount)} waived for an MSE` : 'No deposit asked';
        $('#fDocs').hidden = false;
        requestAnimationFrame(() => setTimeout(() => { $('#fDocsBar').style.width = `${(d.have / d.total) * 100}%`; }, calm ? 0 : 500));
      }
    }
    if (n) {
      $('#fOpen').textContent = `${can} of ${n}`;
      $('#fOpenLine').textContent = 'live tenders open to the sample firm';
      $('#fDonut').hidden = false;
      const C = 2 * Math.PI * 18;
      setTimeout(() => { $('#fArc').setAttribute('stroke-dasharray', `${(can / n) * C} ${C}`); }, calm ? 0 : 400);
    }
  };

  let docsDone = false, ladderDone = false;
  const features = (s) => {
    const t = s.demo.showcase;
    const exp = t && t.checks.find((k) => k.status === 'exempt');
    if (exp) {
      $('#clauseCall').innerHTML = `<b>${esc(exp.name)}</b><span>${esc(one(`Asks ${exp.required}, you have ${exp.company}`))}</span><span class="chip wv">Waived</span>`;
      $('#clausePage').textContent = `p. ${Number(exp.page) || 1}`;
    }
    if (t && t.docs.names.length) {
      const held = new Set(t.docs.held);
      $('#docsMock').innerHTML = `<div class="top-l"><b id="dmCount">0 of ${t.docs.total}</b><span>documents in hand</span></div><div class="prog"><i id="dmBar" style="width:0"></i></div>${t.docs.names.map((x) => `<div class="dm${held.has(x) ? ' will' : ''}"><span class="bx"></span><span>${esc(x)}</span></div>`).join('')}`;
    }
    const L = s.demo.ladder;
    if (L) {
      const steps = L.steps.filter((x) => x.adds > 0);
      const gain = L.end - L.start;
      $('#ladGain').textContent = gain ? `+${gain}` : String(L.near_misses);
      $('#ladLine').textContent = gain
        ? `more tenders for the sample firm with ${steps.map((x) => short(x.title)).join(' and ')}: ${L.start} today, ${L.end} after.`
        : 'tenders lost on just one condition for the sample firm.';
      $('#ladKeys').innerHTML = `<span><i style="--c:#0f62fe"></i>Today <b>${L.start}</b></span>${steps.map((x) => `<span><i style="--c:#24a148"></i>With ${esc(short(x.title))} <b>+${x.adds}</b></span>`).join('')}<span>of ${s.n} live tenders</span>`;
    }
    // a section that came into view before the numbers arrived
    if ($('#docsMock').closest('.reveal.in')) tickDocs();
    if ($('#ladTrack').closest('.reveal.in')) ladder();
  };

  function tickDocs() {
    if (!S || docsDone || !$('#dmCount')) return;
    docsDone = true;
    const t = S.demo.showcase;
    const rows = $$('#docsMock .dm.will');
    let k = 0;
    const step = () => {
      if (k < rows.length) rows[k++].classList.add('on');
      $('#dmCount').textContent = `${k} of ${t.docs.total}`;
      $('#dmBar').style.width = `${(k / t.docs.total) * 100}%`;
      if (k < rows.length) setTimeout(step, calm ? 0 : 420);
    };
    setTimeout(step, calm ? 0 : 400);
  }

  function ladder() {
    if (!S || ladderDone || !S.demo.ladder) return;
    ladderDone = true;
    const L = S.demo.ladder, n = S.n;
    const [today, step] = $$('#ladTrack span');
    requestAnimationFrame(() => {
      today.style.width = `${(L.start / n) * 100}%`;
      step.style.width = `${((L.end - L.start) / n) * 100}%`;
    });
  }

  const load = async (tries = 0) => {
    try {
      const r = await fetch('/api/stats');
      if (!r.ok) throw new Error(String(r.status));
      fill(await r.json());
    } catch (e) {
      // the server reads the tenders on its first start; try again shortly
      if (tries < 20) setTimeout(() => load(tries + 1), 1500);
    }
  };
  load();
})();
