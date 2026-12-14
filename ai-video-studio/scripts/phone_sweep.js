// Phone sweep: opens every tab, every template form and every dialog of the running studio at phone width, in English,
// Korean and Spanish, and lists labels that are cut off, spill out of their button, sit off the screen, or make the
// page scroll sideways. Free: it only looks. Run it after any change to a screen or to the words on one.
//   node scripts/phone_sweep.js [http://localhost:8000/]
// A slider two pixels wider than its label ("Speed", "Photo zoom", "Headline size") is listed too and is harmless.
const URL = process.argv[2] || 'http://localhost:8000/';
const { chromium, devices } = require('playwright');
const scan = () => {
  const out = []; const vw = Math.min(innerWidth, screen.width);
  const scrollerAbove = el => { for (let p = el.parentElement; p; p = p.parentElement) { const o = getComputedStyle(p).overflowX; if ((o === 'auto' || o === 'scroll') && p.scrollWidth > p.clientWidth + 1) return true; } return false; };
  for (const el of document.querySelectorAll('button,.btn,label,summary,a,h1,h2,h3,h4,th,td,select,input,.chip,.pill,p,span,li')) {
    if (!el.checkVisibility || !el.checkVisibility({ checkOpacity: true, checkVisibilityCSS: true })) continue;
    const dlg = el.closest('dialog'); if (dlg && !dlg.open) continue;
    const top = document.querySelector('dialog[open]'); if (top && !top.contains(el)) continue;
    const r = el.getBoundingClientRect(); if (r.width < 2 || r.height < 2) continue;
    const cs = getComputedStyle(el); const txt = (el.innerText || el.value || '').trim().replace(/\s+/g, ' ').slice(0, 50);
    if (!txt && !['INPUT', 'SELECT'].includes(el.tagName)) continue;
    const id = el.id ? '#' + el.id : el.tagName.toLowerCase() + (el.className && typeof el.className === 'string' ? '.' + el.className.split(' ')[0] : '');
    if ((r.right > vw + 1 || r.left < -1) && !scrollerAbove(el)) out.push(['off-screen', id, txt, Math.round(r.left) + '..' + Math.round(r.right)]);
    else if (el.scrollWidth > el.clientWidth + 1 && cs.overflowX === 'visible' && cs.display !== 'inline' && /^(BUTTON|LABEL|SUMMARY|A)$/.test(el.tagName) && !scrollerAbove(el)) out.push(['spills-out', id, txt, el.scrollWidth + '>' + el.clientWidth]);
    else if (el.scrollWidth > el.clientWidth + 1 && ['hidden', 'clip'].includes(cs.overflowX) && cs.textOverflow !== 'ellipsis' && el.children.length === 0) out.push(['clipped', id, txt, el.scrollWidth + '>' + el.clientWidth]);
  }
  if (document.documentElement.scrollWidth > vw + 1) out.push(['page-scrolls-sideways', 'html', '', document.documentElement.scrollWidth + '>' + vw]);
  return out;
};
(async () => {
  const b = await chromium.launch(); const seen = new Set();
  for (const lang of ['en', 'ko', 'es']) {
    const ctx = await b.newContext({ ...devices['iPhone 13'] }); const p = await ctx.newPage();
    await p.goto(URL); await p.waitForTimeout(1500);
    await p.evaluate(l => { document.querySelectorAll('dialog[open]').forEach(d => d.close()); window.studioLang && window.studioLang.set(l); }, lang);
    await p.waitForTimeout(600);
    const report = (where, rows) => rows.forEach(r => { const k = [lang, where, ...r].join(' | '); if (!seen.has(k)) { seen.add(k); console.log(k); } });
    report('main', await p.evaluate(scan));
    await p.evaluate(() => document.querySelectorAll('details').forEach(d => { if (!d.closest('dialog')) d.open = true; }));
    await p.waitForTimeout(300); report('main+menus', await p.evaluate(scan));
    const modes = await p.evaluate(() => [...document.querySelectorAll('#taskTabs button')].map(b => b.dataset.mode));
    for (const m of modes) {
      await p.evaluate(() => document.querySelectorAll('dialog[open]').forEach(d => d.close()));
      await p.click(`#taskTabs button[data-mode="${m}"]`); await p.waitForTimeout(400);
      report('tab ' + m, await p.evaluate(scan));
      await p.evaluate(() => document.querySelectorAll('details').forEach(d => { if (!d.closest('dialog')) d.open = true; }));
      await p.waitForTimeout(200); report('tab ' + m + ' +menus', await p.evaluate(scan));
      if (m === 'templates') {
        const n = await p.evaluate(() => { const h = [...document.querySelectorAll('h2,h3')].find(e => e.checkVisibility() && /Templates|템플릿|Plantillas/.test(e.innerText)); const box = h.closest('section,div'); window.__cards = [...box.querySelectorAll('button')].filter(e => e.checkVisibility()); return window.__cards.length; });
        for (let i = 0; i < n; i++) {
          await p.evaluate(() => document.querySelectorAll('dialog[open]').forEach(d => d.close()));
          await p.click(`#taskTabs button[data-mode="templates"]`); await p.waitForTimeout(250);
          const name = await p.evaluate(i => { const h = [...document.querySelectorAll('h2,h3')].find(e => e.checkVisibility() && /Templates|템플릿|Plantillas/.test(e.innerText)); const c = [...h.closest('section,div').querySelectorAll('button')].filter(e => e.checkVisibility())[i]; if (!c) return null; c.click(); return c.innerText.trim().split('\n')[0]; }, i);
          if (!name) continue; await p.waitForTimeout(400);
          await p.evaluate(() => document.querySelectorAll('details').forEach(d => { if (!d.closest('dialog') || d.closest('dialog[open]')) d.open = true; }));
          report('template ' + i, await p.evaluate(scan));
        }
        console.log(lang, 'templates opened', n);
      }
    }
    await p.evaluate(() => document.querySelectorAll('dialog[open]').forEach(d => d.close()));
    const ids = await p.evaluate(() => [...document.querySelectorAll('dialog')].map(d => d.id));
    for (const id of ids) {
      await p.evaluate(i => { const d = document.getElementById(i); document.querySelectorAll('dialog[open]').forEach(x => x.close()); try { d.showModal(); } catch (e) {} d.querySelectorAll('details').forEach(x => x.open = true); d.querySelectorAll('[hidden]').forEach(x => { if (x.tagName !== 'TEMPLATE') x.dataset.wasHidden = 1; }); }, id);
      await p.waitForTimeout(200); report('dialog ' + id, await p.evaluate(scan));
    }
    await ctx.close();
  }
  await b.close(); console.log(seen.size ? seen.size + ' to look at' : 'nothing cut off'); process.exit(0);
})();
