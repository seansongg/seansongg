/* Canvas: cards joined by lines. Text and pictures flow along the lines into generation cards; any result can
   be picked and passed on, so an idea branches instead of starting over. Generating asks first and says the cost. */
{
const { $, esc, api, post, uploadFile, S } = window.studio;
const t = s => window.studioLang?.t ? window.studioLang.t(s) : s;
const KIND = { text: 'Text', image: 'Image', gen_image: 'Generate image', gen_video: 'Generate video' };
const TAKES = { gen_image: ['text', 'image', 'gen_image'], gen_video: ['text', 'image', 'gen_image'] };   // as app/canvas.py
const W = 280;
const CV = { list: [], doc: null, saving: null, dirty: false, timer: 0, poll: 0 };

window.cvOpen = async () => {
  try {
    CV.list = await api('/api/canvases');
    if (!CV.list.length) CV.list = [await post('/api/canvases', { name: t('My first canvas') })];
    let want = null; try { want = localStorage.getItem('studio-canvas'); } catch {}
    const id = (CV.list.find(c => c.id === want) || CV.list[0]).id;
    if (!CV.doc || CV.doc.id !== id) await load(id); else draw();
  } catch (x) { err(x.message); }
};
function err(m) { $('cvErr').textContent = m || ''; $('cvErr').hidden = !m; }
function pickList() {
  $('cvPick').innerHTML = CV.list.map(c => `<option value="${esc(c.id)}" ${CV.doc && c.id === CV.doc.id ? 'selected' : ''}>${esc(c.name)}</option>`).join('');
}
async function load(id) {
  await flush();
  CV.doc = await api('/api/canvases/' + id);
  try { localStorage.setItem('studio-canvas', id); } catch {}
  $('cvName').value = CV.doc.name; pickList(); draw(); watch();
}

/* ---------- saving: one at a time, the newest state wins; a save from an old copy is refused by the server ---------- */
function changed() { CV.dirty = true; $('cvSaved').textContent = t('Saving…'); clearTimeout(CV.timer); CV.timer = setTimeout(flush, 600); }
async function flush() {
  clearTimeout(CV.timer);
  if (CV.saving) await CV.saving;
  if (!CV.dirty || !CV.doc) return;
  CV.dirty = false;
  const d = CV.doc, body = { rev: d.rev, doc: { name: d.name, view: d.view, edges: d.edges,
    nodes: d.nodes.map(n => ({ id: n.id, type: n.type, x: n.x, y: n.y, data: n.data })) } };
  CV.saving = api('/api/canvases/' + d.id, { method: 'PUT', headers: { 'content-type': 'application/json' }, body: JSON.stringify(body) })
    .then(r => { if (CV.doc && CV.doc.id === r.id) { CV.doc.rev = r.rev; } $('cvSaved').textContent = t('Saved'); err(''); })
    .catch(x => { err(x.message); $('cvSaved').textContent = ''; })
    .finally(() => { CV.saving = null; });
  await CV.saving;
}

/* ---------- drawing ---------- */
const node = id => CV.doc.nodes.find(n => n.id === id);
function view() { const v = CV.doc.view; $('cvWorld').style.transform = `translate(${v.x}px, ${v.y}px) scale(${v.z})`; }
function draw() {
  const d = CV.doc;
  view();
  for (const el of [...$('cvWorld').querySelectorAll('.cv-node')]) el.remove();
  for (const n of d.nodes) $('cvWorld').insertAdjacentHTML('beforeend', card(n));
  $('cvEmpty').hidden = d.nodes.length > 0;
  lines();
}
function card(n) {
  const d = n.data, out = ['text', 'image', 'gen_image'].includes(n.type), inp = !!TAKES[n.type];
  let body = '';
  if (n.type === 'text') body = `<textarea class="cv-in" data-f="text" rows="4" placeholder="${esc(t('Words to join into a generation: a subject, a look, a line of copy'))}">${esc(d.text || '')}</textarea>`;
  if (n.type === 'image') body = d.asset ? `<img class="cv-pic" src="${esc(d.url || '/api/assets/' + d.asset)}" alt="">`
    : `<label class="drop cv-drop"><input type="file" accept="image/jpeg,image/png,image/webp" data-up="1"><span class="drop-text"><b>${esc(t('Add a photo'))}</b><small>${esc(t('A product, a person, a style reference'))}</small></span></label>`;
  if (n.type === 'gen_image') body = `<textarea class="cv-in" data-f="prompt" rows="3" placeholder="${esc(t('What to make (joined text comes first)'))}">${esc(d.prompt || '')}</textarea>
    <div class="cv-opts"><select data-f="aspect">${['1:1', '4:5', '9:16', '16:9'].map(a => `<option ${a === (d.aspect || '1:1') ? 'selected' : ''}>${a}</option>`).join('')}</select>
    <select data-f="count">${[1, 2, 3, 4].map(c => `<option value="${c}" ${c === Number(d.count || 2) ? 'selected' : ''}>${esc(t(c + (c > 1 ? ' images' : ' image')))}</option>`).join('')}</select></div>
    <button type="button" class="btn cv-run">${esc(t('Generate'))}</button><div class="cv-res">${results(n)}</div>`;
  if (n.type === 'gen_video') body = `<textarea class="cv-in" data-f="prompt" rows="3" placeholder="${esc(t('The shot: what moves, how the camera moves'))}">${esc(d.prompt || '')}</textarea>
    <div class="cv-opts"><select data-f="duration">${[5, 10].map(s => `<option value="${s}" ${s === Number(d.duration || 5) ? 'selected' : ''}>${s} s</option>`).join('')}</select>
    <select data-f="ratio">${(S.cfg?.ratios || ['720:1280', '1280:720']).map(r => `<option ${r === (d.ratio || '720:1280') ? 'selected' : ''}>${esc(r)}</option>`).join('')}</select></div>
    <button type="button" class="btn cv-run">${esc(t('Generate'))}</button><div class="cv-res">${results(n)}</div>`;
  return `<div class="cv-node cv-${n.type}" data-id="${esc(n.id)}" style="left:${n.x}px;top:${n.y}px;width:${W}px">
    <header class="cv-head"><span>${esc(t(KIND[n.type]))}</span><button type="button" class="cv-x" title="${esc(t('Remove'))}" aria-label="${esc(t('Remove'))}">×</button></header>
    ${inp ? `<i class="cv-port in" title="${esc(t('In'))}"></i>` : ''}${out ? `<i class="cv-port out" title="${esc(t('Drag to another card'))}"></i>` : ''}
    <div class="cv-body">${body}</div></div>`;
}
function results(n) {
  const rs = n.results || [];
  if (!rs.length) return '';
  const pick = n.data.pick || (rs.find(r => r.status === 'succeeded' && r.asset) || {}).asset;
  return rs.map(r => {
    if (r.status === 'failed' || r.status === 'cancelled') return `<div class="cv-r bad" title="${esc(r.error || '')}">${esc(t(r.status === 'failed' ? 'Failed' : 'Cancelled'))}</div>`;
    if (r.status !== 'succeeded') return `<div class="cv-r wait">${esc(t('Generating'))}</div>`;
    if (r.kind === 'video') return `<video class="cv-r" src="${esc(r.url)}" ${r.thumb ? `poster="${esc(r.thumb)}"` : ''} controls muted playsinline></video>`;
    return `<button type="button" class="cv-r ${r.asset === pick ? 'on' : ''}" data-pick="${esc(r.asset)}" title="${esc(t('Pass this one along the lines'))}"><img src="${esc(r.url)}" alt=""></button>`;
  }).join('');
}
function centre(n, side) {
  const el = $('cvWorld').querySelector(`.cv-node[data-id="${n.id}"]`);
  const h = el ? el.offsetHeight : 120;
  return side === 'out' ? [n.x + W, n.y + Math.min(40, h / 2)] : [n.x, n.y + Math.min(40, h / 2)];
}
function curve([x1, y1], [x2, y2]) { const k = Math.max(40, Math.abs(x2 - x1) / 2); return `M${x1},${y1} C${x1 + k},${y1} ${x2 - k},${y2} ${x2},${y2}`; }
function lines(temp) {
  const paths = CV.doc.edges.map((e, i) => {
    const a = node(e.from), b = node(e.to); if (!a || !b) return '';
    const d = curve(centre(a, 'out'), centre(b, 'in'));
    return `<path class="cv-line" d="${d}"/><path class="cv-hit" data-edge="${i}" d="${d}"><title>${esc(t('Click to remove this line'))}</title></path>`;
  });
  if (temp) paths.push(`<path class="cv-line temp" d="${curve(temp[0], temp[1])}"/>`);
  $('cvLines').innerHTML = paths.join('');
}

/* ---------- adding, moving, joining ---------- */
function add(type, x, y, data = {}) {
  const v = CV.doc.view, r = $('cvView').getBoundingClientRect();
  const n = { id: 'n' + Math.random().toString(36).slice(2, 10), type,
    x: x ?? ((r.width / 2 - v.x) / v.z - W / 2 + (CV.doc.nodes.length % 5) * 24), y: y ?? ((r.height / 3 - v.y) / v.z + (CV.doc.nodes.length % 5) * 24),
    data: { ...(type === 'gen_image' ? { aspect: '1:1', count: 2 } : type === 'gen_video' ? { duration: 5, ratio: '720:1280' } : {}), ...data } };
  CV.doc.nodes.push(n); draw(); changed();
  return n;
}
$('cvAdd').addEventListener('click', e => { const b = e.target.closest('[data-add]'); if (b && CV.doc) add(b.dataset.add); });
$('cvNew').onclick = async () => {
  const name = prompt(t('Name of the new canvas'), t('Untitled canvas')); if (name == null) return;
  try { const c = await post('/api/canvases', { name }); CV.list.unshift({ id: c.id, name: c.name }); await load(c.id); } catch (x) { err(x.message); }
};
$('cvPick').onchange = () => load($('cvPick').value).catch(x => err(x.message));
$('cvName').onchange = () => { CV.doc.name = $('cvName').value.trim() || CV.doc.name; const l = CV.list.find(c => c.id === CV.doc.id); if (l) l.name = CV.doc.name; pickList(); changed(); };
$('cvDel').onclick = async () => {
  if (!CV.doc || !confirm(t('Delete this canvas? The pictures and clips it made stay in the library.'))) return;
  await api('/api/canvases/' + CV.doc.id, { method: 'DELETE' });
  CV.dirty = false; CV.doc = null; CV.list = []; window.cvOpen();
};
$('cvFit').onclick = () => {
  const ns = CV.doc.nodes; if (!ns.length) return;
  const r = $('cvView').getBoundingClientRect();
  const x0 = Math.min(...ns.map(n => n.x)), y0 = Math.min(...ns.map(n => n.y)), x1 = Math.max(...ns.map(n => n.x + W)), y1 = Math.max(...ns.map(n => n.y + 360));
  const z = Math.max(0.2, Math.min(1.2, r.width / (x1 - x0 + 80), r.height / (y1 - y0 + 80)));
  CV.doc.view = { z, x: (r.width - (x1 - x0) * z) / 2 - x0 * z, y: 40 - y0 * z };
  view(); changed();
};

const world = (ev) => { const r = $('cvView').getBoundingClientRect(), v = CV.doc.view; return [(ev.clientX - r.left - v.x) / v.z, (ev.clientY - r.top - v.y) / v.z]; };
$('cvView').addEventListener('pointerdown', e => {
  if (!CV.doc || e.button !== 0) return;
  const port = e.target.closest('.cv-port.out'), head = e.target.closest('.cv-head'), el = e.target.closest('.cv-node');
  if (e.target.closest('textarea, input, select, button, video, label')) return;
  const view0 = { ...CV.doc.view }, p0 = [e.clientX, e.clientY];
  let move, up;
  if (port) {                                                    // a line from this card's result
    const from = node(el.dataset.id);
    move = ev => lines([centre(from, 'out'), world(ev)]);
    up = ev => {
      lines();
      const to = document.elementFromPoint(ev.clientX, ev.clientY)?.closest('.cv-node'); if (!to || to === el) return;
      const tn = node(to.dataset.id);
      if (!(TAKES[tn.type] || []).includes(from.type)) { err(t("These two cards can't be joined that way: lines go into a generation card.")); return; }
      if (tn.type === 'gen_video' && from.type !== 'text' && CV.doc.edges.some(x => x.to === tn.id && node(x.from)?.type !== 'text')) { err(t('A video starts from one picture: join only one.')); return; }
      if (CV.doc.edges.some(x => x.from === from.id && x.to === tn.id)) return;
      CV.doc.edges.push({ from: from.id, to: tn.id }); err(''); lines(); changed();
    };
  } else if (head && el) {                                       // move the card
    const n = node(el.dataset.id), n0 = [n.x, n.y];
    move = ev => { n.x = n0[0] + (ev.clientX - p0[0]) / CV.doc.view.z; n.y = n0[1] + (ev.clientY - p0[1]) / CV.doc.view.z; el.style.left = n.x + 'px'; el.style.top = n.y + 'px'; lines(); };
    up = () => { if (n.x !== n0[0] || n.y !== n0[1]) changed(); };
  } else if (!el) {                                              // move around the board
    move = ev => { CV.doc.view.x = view0.x + ev.clientX - p0[0]; CV.doc.view.y = view0.y + ev.clientY - p0[1]; view(); };
    up = () => { if (CV.doc.view.x !== view0.x || CV.doc.view.y !== view0.y) changed(); };
  } else return;
  e.preventDefault();
  $('cvView').setPointerCapture(e.pointerId);
  const stop = ev => { $('cvView').removeEventListener('pointermove', move); $('cvView').removeEventListener('pointerup', stop); up(ev); };
  $('cvView').addEventListener('pointermove', move); $('cvView').addEventListener('pointerup', stop);
});
$('cvView').addEventListener('wheel', e => {
  if (!CV.doc || e.target.closest('textarea, .cv-res')) return;
  e.preventDefault();
  const r = $('cvView').getBoundingClientRect(), v = CV.doc.view, z = Math.min(3, Math.max(0.2, v.z * Math.exp(-e.deltaY * 0.0015)));
  const mx = e.clientX - r.left, my = e.clientY - r.top;
  CV.doc.view = { z, x: mx - (mx - v.x) * z / v.z, y: my - (my - v.y) * z / v.z };
  view(); clearTimeout(CV.zt); CV.zt = setTimeout(changed, 300);
}, { passive: false });
$('cvLines').addEventListener('click', e => {
  const p = e.target.closest('[data-edge]'); if (!p) return;
  CV.doc.edges.splice(Number(p.dataset.edge), 1); lines(); changed();
});
$('cvWorld').addEventListener('input', e => {
  const f = e.target.dataset.f, el = e.target.closest('.cv-node'); if (!f || !el) return;
  const n = node(el.dataset.id); n.data[f] = ['count', 'duration'].includes(f) ? Number(e.target.value) : e.target.value; changed();
});
$('cvWorld').addEventListener('change', async e => {
  if (!e.target.dataset.up) return;
  const el = e.target.closest('.cv-node'), f = e.target.files[0]; if (!f) return;
  try { const a = await uploadFile(f); Object.assign(node(el.dataset.id).data, { asset: a.id, url: a.url }); draw(); changed(); } catch (x) { err(x.message); }
});
$('cvWorld').addEventListener('click', async e => {
  const el = e.target.closest('.cv-node'); if (!el) return;
  const n = node(el.dataset.id);
  if (e.target.closest('.cv-x')) {
    if ((n.results || []).length && !confirm(t('Remove this card? What it made stays in the library.'))) return;
    CV.doc.nodes = CV.doc.nodes.filter(x => x !== n); CV.doc.edges = CV.doc.edges.filter(x => x.from !== n.id && x.to !== n.id); draw(); changed(); return;
  }
  const pk = e.target.closest('[data-pick]');
  if (pk) { n.data.pick = pk.dataset.pick; draw(); changed(); return; }
  if (e.target.closest('.cv-run')) run(n, e.target.closest('.cv-run'));
});

/* ---------- generating: the cost first, then the user's OK ---------- */
async function run(n, btn) {
  err(''); await flush();
  const base = `/api/canvases/${CV.doc.id}/nodes/${n.id}/run`;
  btn.disabled = true;
  try {
    const q = await post(base, { quote: true });
    const what = n.type === 'gen_image' ? `Make ${n.data.count || 2} pictures for about ${Math.round(q.credits)} credits?`
      : `Make a ${n.data.duration || 5} s clip for about ${Math.round(q.credits)} credits?`;
    const ask = q.credits == null ? t("This model's price isn't published, so the cost is unknown until it runs. Start anyway?") : t(what);
    if (!confirm(ask)) return;
    const d = await post(base, {});
    merge(d); draw(); watch();
  } catch (x) { err(x.message); }
  finally { btn.disabled = false; }
}
function merge(d) {                                              // the server's results and jobs, the page's own edits kept
  CV.doc.rev = d.rev;
  for (const s of d.nodes) { const n = node(s.id); if (n) { n.results = s.results; if (s.data.jobs) n.data.jobs = s.data.jobs; } }
}
function watch() {
  clearTimeout(CV.poll);
  const busy = CV.doc && CV.doc.nodes.some(n => (n.results || []).some(r => r.status !== 'succeeded' && r.status !== 'failed' && r.status !== 'cancelled'));
  if (!busy) return;
  CV.poll = setTimeout(async () => {
    if (!CV.doc || document.body.dataset.mode !== 'canvas') return;
    try {
      const d = await api('/api/canvases/' + CV.doc.id);
      for (const s of d.nodes) { const n = node(s.id); if (n && JSON.stringify(n.results) !== JSON.stringify(s.results)) { n.results = s.results;
        const el = $('cvWorld').querySelector(`.cv-node[data-id="${n.id}"] .cv-res`); if (el) el.innerHTML = results(n); } }
      lines();
    } catch {}
    watch();
  }, 2500);
}
window.addEventListener('beforeunload', () => { if (CV.dirty) flush(); });
}
