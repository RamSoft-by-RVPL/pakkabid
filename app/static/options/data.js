// shared loader for the three look options: real data from the running app, sample profile
const esc = (v) => String(v ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const post = (p, b) => fetch(p, { method: 'POST', body: JSON.stringify(b) }).then((r) => r.json());
const inr = (n, short) => {
  n = Number(n);
  if (!isFinite(n) || !n) return '';
  const f = (x) => x.toLocaleString('en-IN', { maximumFractionDigits: x < 10 ? 1 : 0 });
  if (n >= 1e7) return `₹${f(n / 1e7)}${short ? ' Cr' : ' crore'}`;
  if (n >= 1e5) return `₹${f(n / 1e5)}${short ? ' L' : ' lakh'}`;
  return `₹${n.toLocaleString('en-IN')}`;
};
const when = (iso) => {
  const d = new Date(iso);
  const ms = d - Date.now();
  const days = Math.floor(ms / 864e5), hours = Math.floor((ms % 864e5) / 36e5);
  return { d, days, hours, date: d.toLocaleDateString('en-IN', { day: 'numeric', month: 'short' }), dow: d.toLocaleDateString('en-IN', { weekday: 'short' }), time: d.toLocaleTimeString('en-IN', { hour: '2-digit', minute: '2-digit', hour12: false }), key: iso.slice(0, 10) };
};
const ORDER = ['eligible', 'eligible_with_exemption', 'needs_review', 'not_eligible'];
const ICON = {
  pass: '<svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="M3.5 8.5l3 3 6-7"/></svg>',
  fail: '<svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round"><path d="M4.5 4.5l7 7M11.5 4.5l-7 7"/></svg>',
  exempt: '<svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round" stroke-linecap="round"><path d="M8 1.8l5 2v3.900c0 3-2.100 5.300-5 6.500-2.900-1.200-5-3.500-5-6.500V3.800z"/><path d="M5.800 8.200l1.600 1.600 2.900-3.300"/></svg>',
  review: '<svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round"><path d="M5.700 6a2.400 2.400 0 1 1 3.300 2.200c-.700.300-1 .800-1 1.500M8 12.300v.200"/></svg>',
};
const DEMO = 'GEM-2026-B-8339372.pdf';
window.TBA = (async () => {
  const meta = await (await fetch('/api/meta')).json();
  const profile = meta.presets[0];
  const pf = await post('/api/portfolio', { profile });
  const key = `tba.opt.${pf.rows.length}.${profile.id}`;
  let checks = JSON.parse(sessionStorage.getItem(key) || 'null');
  if (!checks) {
    checks = {};
    await Promise.all(pf.rows.map(async (r) => {
      const d = await post('/api/tender', { file: r.file, profile });
      checks[r.file] = d.result.checks.map((c) => ({ id: c.id, name: c.name, status: c.status }));
    }));
    sessionStorage.setItem(key, JSON.stringify(checks));
  }
  const demo = await post('/api/tender', { file: DEMO, profile });
  const rows = [...pf.rows].sort((a, b) => ORDER.indexOf(a.verdict) - ORDER.indexOf(b.verdict) || a.end_date.localeCompare(b.end_date));
  return { profile, pf, rows, checks, demo };
})();
