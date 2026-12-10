/* Canvas: cards joined by lines. Text and pictures flow along the lines into generation cards; any result can
   be picked and passed on, so an idea branches instead of starting over. Generating asks first and says the cost. */
{
const { $, esc, api, post, uploadFile, S, openAds } = window.studio;
const t = s => window.studioLang?.t ? window.studioLang.t(s) : s;
const KIND = { text: 'Text', image: 'Image', gen_image: 'Generate image', edit_image: 'Edit image', upscale: 'Upscale',
  gen_video: 'Generate video', voice: 'Voiceover', music: 'Music', sfx: 'Sound effect', sound_mix: 'Add sound', ad_set: 'Ad set', talking: 'Talking person' };
// as app/canvas.py: which cards hand on a picture, a sound or a clip, and what each card takes in
const PICTURE = ['image', 'gen_image', 'edit_image', 'upscale'], SOUND = ['voice', 'music', 'sfx'];
const TAKES = { gen_image: ['text', ...PICTURE], edit_image: ['text', ...PICTURE], upscale: PICTURE, gen_video: ['text', ...PICTURE],
  voice: ['text'], music: ['text'], sfx: ['text'], sound_mix: ['gen_video', 'talking', ...SOUND], ad_set: ['text', ...PICTURE], talking: ['text', 'voice', ...PICTURE] };
const OUT = ['text', ...PICTURE, 'gen_video', ...SOUND, 'sound_mix', 'talking'];
const talkVoices = () => S.cfg?.providers?.find(p => p.tasks.includes('talking_video') && p.options?.talking_video)?.options?.talking_video?.voices || ['victoria'];
const voiceList = () => (S.cfg?.providers?.find(p => p.tasks.includes('tts') && p.available && p.id !== 'mock') || S.cfg?.providers?.find(p => p.tasks.includes('tts')))?.options?.tts?.voices || ['Serene'];
const W = 280;
const CV = { list: [], doc: null, saving: null, dirty: false, timer: 0, poll: 0, undo: [], sel: new Set() };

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
  CV.doc = await api('/api/canvases/' + id); CV.undo = []; CV.sel.clear(); $('cvUndo').disabled = true;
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
  const d = n.data, out = OUT.includes(n.type), inp = !!TAKES[n.type];
  const area = (f, ph, rows = 3) => `<textarea class="cv-in" data-f="${f}" rows="${rows}" placeholder="${esc(t(ph))}">${esc(d[f] || '')}</textarea>`;
  const sel = (f, opts, cur) => `<select data-f="${f}">${opts.map(([v, l]) => `<option value="${esc(v)}" ${String(v) === String(cur) ? 'selected' : ''}>${esc(t(l))}</option>`).join('')}</select>`;
  const go = `<button type="button" class="btn cv-run">${esc(t({ sound_mix: 'Mix · free', ad_set: 'Make the ads' }[n.type] || 'Generate'))}</button><div class="cv-res">${results(n)}</div>`;
  const line = (f, label, ph = '') => `<label class="cv-l">${esc(t(label))}<input data-f="${f}" value="${esc(d[f] || '')}" placeholder="${esc(t(ph))}"></label>`;
  let body = '';
  if (n.type === 'text') body = area('text', 'Words to join into a generation: a subject, a look, a line of copy', 4);
  if (n.type === 'image') body = d.asset ? `<img class="cv-pic" src="${esc(d.url || '')}" alt="">`
    : `<label class="drop cv-drop"><input type="file" accept="image/jpeg,image/png,image/webp" data-up="1"><span class="drop-text"><b>${esc(t('Add a photo'))}</b><small>${esc(t('A product, a person, a style reference'))}</small></span></label>
       <button type="button" class="linkbtn cv-lib">${esc(t('Pick from the library'))}</button><div class="cv-libgrid" hidden></div>`;
  if (n.type === 'gen_image') body = area('prompt', 'What to make (joined text comes first)') + `<div class="cv-opts">${sel('aspect', ['1:1', '4:5', '9:16', '16:9'].map(a => [a, a]), d.aspect || '1:1')}
    ${sel('count', [1, 2, 3, 4].map(c => [c, c > 1 ? c + ' images' : '1 image']), d.count || 2)}</div>` + go;
  if (n.type === 'edit_image') body = area('prompt', 'What to change in the joined picture. More joined pictures are copied from.') + go;
  if (n.type === 'upscale') body = `<div class="cv-opts">${sel('scale', [[2, '2× bigger'], [4, '4× bigger']], d.scale || 2)}</div>` + go;
  if (n.type === 'gen_video') body = area('prompt', 'The shot: what moves, how the camera moves') + `<div class="cv-opts">${sel('duration', [5, 10].map(x => [x, x + ' s']), d.duration || 5)}
    ${sel('ratio', (S.cfg?.ratios || ['720:1280', '1280:720']).map(r => [r, r]), d.ratio || '720:1280')}</div>` + go;
  if (n.type === 'voice') body = area('prompt', 'The script to say (joined text comes first)') + `<div class="cv-opts">${sel('voice', voiceList().map(v => [v, v]), d.voice || voiceList()[0])}</div>` + go;
  if (n.type === 'music') body = area('prompt', 'The music: mood, instruments, tempo') + `<div class="cv-opts">${sel('duration', [15, 30, 60].map(x => [x, x + ' s']), d.duration || 30)}</div>` + go;
  if (n.type === 'sfx') body = area('prompt', 'The sound: what makes it, where') + `<div class="cv-opts">${sel('duration', [2, 4, 8].map(x => [x, x + ' s']), d.duration || 4)}</div>` + go;
  if (n.type === 'talking') body = `<p class="sub">${esc(t('Join one photo of the person, and the words to say (a text card) or a voiceover card.'))}</p>`
    + area('prompt', 'What they say (joined text comes first)') + `<div class="cv-opts">${sel('voice', talkVoices().map(v => [v, v[0].toUpperCase() + v.slice(1)]), d.voice || 'victoria')}`
    + `${sel('background', [['keep', "Keep the photo's background"], ['redraw', 'Avatar close-up (background redrawn)']], d.background || 'keep')}</div>`
    + `<p class="sub cv-small">${esc(t((d.background || 'keep') === 'keep' ? "Only the head is taken from the avatar clip and put back on your photo, so what is beside the person (a map, a product) stays. The body doesn't move." : 'The clip comes back landscape with the person re-framed to the centre and the background redrawn: things beside them, like a map or a product, do not stay.'))}</p>`
    + `<p class="sub cv-small">${esc(t('Use only a photo of someone who agreed to it, and say the video is AI-made where it is shown.'))}</p>` + go;
  if (n.type === 'ad_set') body = `<p class="sub">${esc(t('Join the product photo, a generated scene, or both. Joined text is the headline when the card has none.'))}</p>`
    + line('product_name', 'What the product is', 'a matte ceramic coffee mug') + line('ad_headline', 'Headline', 'Coffee tastes better slow.')
    + line('ad_sub', 'Line under the headline (optional)') + `<div class="cv-opts">${sel('ad_cta', ['Shop now', 'Learn more', 'Get yours', 'See how it works', 'Order now'].map(x => [x, x]), d.ad_cta || 'Shop now')}</div>`
    + line('ad_offer', 'Offer badge (optional)') + go;
  if (n.type === 'sound_mix') body = `<p class="sub">${esc(t('Join one video card and any voiceover, music and sound effect cards. The music goes quieter under the voice.'))}</p>` + go;
  return `<div class="cv-node cv-${n.type}${CV.sel.has(n.id) ? ' sel' : ''}" data-id="${esc(n.id)}" style="left:${n.x}px;top:${n.y}px;width:${W}px">
    <header class="cv-head"><span>${esc(t(KIND[n.type]))}</span><button type="button" class="cv-x" title="${esc(t('Remove'))}" aria-label="${esc(t('Remove'))}">×</button></header>
    ${inp ? `<i class="cv-port in" title="${esc(t('In'))}"></i>` : ''}${out ? `<i class="cv-port out" title="${esc(t('Drag to another card'))}"></i>` : ''}
    <div class="cv-body">${body}<p class="err cv-cerr" ${n.err ? '' : 'hidden'}>${esc(n.err || '')}</p></div></div>`;
}
function results(n) {
  const rs = n.results || [];
  if (!rs.length) return '';
  const done = rs.filter(r => r.status === 'succeeded' && (r.asset || r.kind === 'video'));
  const key = r => r.asset || r.job, pick = done.some(r => key(r) === n.data.pick) ? n.data.pick : (done[0] && key(done[0]));
  const many = done.length > 1;
  return rs.map(r => {
    if (r.status === 'failed' || r.status === 'cancelled') return `<div class="cv-r bad" title="${esc(r.error || '')}">${esc(t(r.status === 'failed' ? 'Failed' : 'Cancelled'))}</div>`;
    if (r.status !== 'succeeded') return `<div class="cv-r wait">${esc(t('Generating'))}</div>`;
    if (r.kind === 'ads') return `<div class="cv-r wide ads"><div class="cv-ads">${r.ads.map(a => `<img src="${esc(a.url)}" alt="${esc(a.label)}" title="${esc(t(a.label))}">`).join('')}</div>
      <p class="sub">${esc(t(r.ads.some(a => a.warn) ? 'Some checks need a look.' : 'All checks passed.'))}</p><button type="button" class="btn ghost cv-ads-open" data-run="${esc(r.run)}">${esc(t('Review and arrange'))}</button></div>`;
    const on = key(r) === pick ? ' on' : '';
    const use = many ? `<button type="button" class="cv-use${on}" data-pick="${esc(key(r))}">${esc(t(on ? 'Passed on' : 'Pass this one on'))}</button>` : '';
    const tl = r.job ? `<button type="button" class="linkbtn cv-tl" data-job="${esc(r.job)}">${esc(t('Add to timeline'))}</button>`
      + ` <button type="button" class="linkbtn ap-send" data-job="${esc(r.job)}" data-title="${esc((n.data.prompt || '').slice(0, 80))}">${esc(t('Send for review'))}</button>` : '';
    if (r.kind === 'video') return `<div class="cv-r wide${on}"><video src="${esc(r.url)}" ${r.thumb ? `poster="${esc(r.thumb)}"` : ''} controls muted playsinline></video>${use}${tl}</div>`;
    if (r.kind === 'audio') return `<div class="cv-r wide audio${on}"><audio src="${esc(r.url)}" controls></audio>${use}</div>`;
    return `<button type="button" class="cv-r${on}" data-pick="${esc(r.asset)}" title="${esc(t('Pass this one along the lines'))}"><img src="${esc(r.url)}" alt=""></button>`;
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

/* ---------- undo: the cards and lines before each change ---------- */
function snap() {
  CV.undo.push(JSON.stringify({ nodes: CV.doc.nodes.map(n => ({ id: n.id, type: n.type, x: n.x, y: n.y, data: n.data })), edges: CV.doc.edges }));
  if (CV.undo.length > 60) CV.undo.shift();
  $('cvUndo').disabled = false;
}
function undo() {
  const last = CV.undo.pop(); if (!last) return;
  const was = JSON.parse(last), res = Object.fromEntries(CV.doc.nodes.map(n => [n.id, n.results]));
  for (const n of was.nodes) { n.results = res[n.id]; const cur = node(n.id); if (cur?.data.jobs) n.data.jobs = cur.data.jobs; }
  CV.doc.nodes = was.nodes; CV.doc.edges = was.edges; CV.sel.clear();
  $('cvUndo').disabled = !CV.undo.length; draw(); changed();
}
$('cvUndo').onclick = undo;
document.addEventListener('keydown', e => {
  if (document.body.dataset.mode !== 'canvas' || !CV.doc || e.target.closest('input, textarea, select')) return;
  if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'z') { e.preventDefault(); undo(); }
  else if ((e.key === 'Delete' || e.key === 'Backspace') && CV.sel.size) { e.preventDefault(); removeCards([...CV.sel]); }
  else if (e.key === 'Escape' && CV.sel.size) { CV.sel.clear(); draw(); }
});
function removeCards(ids) {
  const made = ids.some(id => (node(id)?.results || []).length);
  if (made && !confirm(t(ids.length > 1 ? 'Remove these cards? What they made stays in the library.' : 'Remove this card? What it made stays in the library.'))) return;
  snap();
  CV.doc.nodes = CV.doc.nodes.filter(x => !ids.includes(x.id)); CV.doc.edges = CV.doc.edges.filter(x => !ids.includes(x.from) && !ids.includes(x.to));
  CV.sel.clear(); draw(); changed();
}

/* ---------- adding, moving, joining ---------- */
function add(type, x, y, data = {}) {
  const v = CV.doc.view, r = $('cvView').getBoundingClientRect();
  const n = { id: 'n' + Math.random().toString(36).slice(2, 10), type,
    x: x ?? ((r.width / 2 - v.x) / v.z - W / 2 + (CV.doc.nodes.length % 5) * 24), y: y ?? ((r.height / 3 - v.y) / v.z + (CV.doc.nodes.length % 5) * 24),
    data: { ...(type === 'gen_image' ? { aspect: '1:1', count: 2 } : type === 'gen_video' ? { duration: 5, ratio: '720:1280' } : {}), ...data } };
  snap(); CV.doc.nodes.push(n); draw(); changed();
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
      const one = { gen_video: 'A video starts from one picture: join only one.', upscale: 'This card takes one picture: join only one.', talking: 'This card takes one picture: join only one.' }[tn.type];
      if (one && from.type !== 'text' && CV.doc.edges.some(x => x.to === tn.id && node(x.from)?.type !== 'text')) { err(t(one)); return; }
      const clip = ['gen_video', 'talking'];
      if (tn.type === 'sound_mix' && clip.includes(from.type) && CV.doc.edges.some(x => x.to === tn.id && clip.includes(node(x.from)?.type))) { err(t('This card takes one clip: join only one.')); return; }
      if (CV.doc.edges.some(x => x.from === from.id && x.to === tn.id)) return;
      snap(); CV.doc.edges.push({ from: from.id, to: tn.id }); err(''); lines(); changed();
    };
  } else if (head && el) {                                       // move the card, or every selected card with it
    const id = el.dataset.id;
    if (e.shiftKey) { CV.sel.has(id) ? CV.sel.delete(id) : CV.sel.add(id); el.classList.toggle('sel', CV.sel.has(id)); return; }
    if (!CV.sel.has(id)) { CV.sel.clear(); for (const x of $('cvWorld').querySelectorAll('.cv-node.sel')) x.classList.remove('sel'); }
    const group = (CV.sel.size ? [...CV.sel] : [id]).map(node), at = group.map(n => [n.x, n.y]);
    const els = group.map(n => $('cvWorld').querySelector(`.cv-node[data-id="${n.id}"]`));
    let moved = false;
    move = ev => {
      const dx = (ev.clientX - p0[0]) / CV.doc.view.z, dy = (ev.clientY - p0[1]) / CV.doc.view.z;
      if (!moved && Math.abs(dx) + Math.abs(dy) > 2) { moved = true; CV.undo.push(JSON.stringify({ nodes: CV.doc.nodes.map(n => ({ id: n.id, type: n.type, x: n.x, y: n.y, data: n.data })), edges: CV.doc.edges })); $('cvUndo').disabled = false; }
      group.forEach((n, i) => { n.x = at[i][0] + dx; n.y = at[i][1] + dy; els[i].style.left = n.x + 'px'; els[i].style.top = n.y + 'px'; });
      lines();
    };
    up = () => { if (moved) changed(); };
  } else if (!el) {                                              // move around the board
    if (CV.sel.size) { CV.sel.clear(); for (const x of $('cvWorld').querySelectorAll('.cv-node.sel')) x.classList.remove('sel'); }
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
  snap(); CV.doc.edges.splice(Number(p.dataset.edge), 1); lines(); changed();
});
$('cvWorld').addEventListener('focusin', e => { if (e.target.matches('textarea[data-f]')) snap(); });
$('cvWorld').addEventListener('input', e => {
  const f = e.target.dataset.f, el = e.target.closest('.cv-node'); if (!f || !el) return;
  const n = node(el.dataset.id); n.data[f] = ['count', 'duration', 'scale'].includes(f) ? Number(e.target.value) : e.target.value; changed();
});
$('cvWorld').addEventListener('change', async e => {
  if (!e.target.dataset.up) return;
  const el = e.target.closest('.cv-node'), f = e.target.files[0]; if (!f) return;
  try { const a = await uploadFile(f); snap(); Object.assign(node(el.dataset.id).data, { asset: a.id, url: a.url }); draw(); changed(); } catch (x) { err(x.message); }
});
$('cvWorld').addEventListener('click', async e => {
  const el = e.target.closest('.cv-node'); if (!el) return;
  const n = node(el.dataset.id);
  if (e.target.closest('.cv-x')) { removeCards([n.id]); return; }
  const pk = e.target.closest('[data-pick]');
  if (pk) { snap(); n.data.pick = pk.dataset.pick; draw(); changed(); return; }
  if (e.target.closest('.cv-lib')) { library(el); return; }
  const tb = e.target.closest('.cv-tl');
  if (tb) {
    tb.disabled = true;
    try { const r = await window.tlAdd(tb.dataset.job, n.data.prompt || t(KIND[n.type])); tb.textContent = t('Added to') + ' ' + r.name; }
    catch (x) { tb.disabled = false; err(x.message); }
    return;
  }
  const ao = e.target.closest('.cv-ads-open');
  if (ao) { openAds(ao.dataset.run); return; }
  const li = e.target.closest('[data-lib]');
  if (li) { snap(); Object.assign(n.data, { asset: li.dataset.lib, url: li.dataset.url }); draw(); changed(); return; }
  if (e.target.closest('.cv-run')) run(n, e.target.closest('.cv-run'));
});

/* ---------- the library: pictures the studio has made ---------- */
async function library(el) {
  const box = el.querySelector('.cv-libgrid'); box.hidden = !box.hidden; if (box.hidden) return;
  box.innerHTML = `<p class="sub">${esc(t('Loading…'))}</p>`;
  try {
    const seen = new Set(), pics = (await api('/api/jobs')).filter(j => j.status === 'succeeded' && ['image_gen', 'photo_edit', 'image_upscale'].includes(j.task_type) && j.inputs?.result_asset)
      .map(j => j.inputs.result_asset).filter(a => !seen.has(a.id) && seen.add(a.id)).slice(0, 24);
    box.innerHTML = pics.length ? pics.map(a => `<button type="button" data-lib="${esc(a.id)}" data-url="${esc(a.url)}"><img src="${esc(a.url)}" alt="" loading="lazy"></button>`).join('')
      : `<p class="sub">${esc(t('No pictures made yet.'))}</p>`;
  } catch (x) { box.innerHTML = `<p class="err">${esc(x.message)}</p>`; }
}

/* ---------- generating: the cost first, then the user's OK ---------- */
// a card's own problem shows on that card: a shared line was cleared by the next card's run before anyone read it (2026-12-10)
function cardErr(n, m) {
  n.err = m || '';
  const el = $('cvWorld').querySelector(`.cv-node[data-id="${n.id}"] .cv-cerr`);
  if (el) { el.textContent = n.err; el.hidden = !n.err; }
}
async function run(n, btn) {
  cardErr(n, ''); await flush();
  const base = `/api/canvases/${CV.doc.id}/nodes/${n.id}/run`;
  btn.disabled = true;
  try {
    const q = await post(base, { quote: true });
    if (q.credits !== 0 || q.usd > 0) {                          // anything that costs is asked first, with its price
      const c = Math.round(q.credits);
      const what = q.credits === 0 ? `Run this card for about $${q.usd.toFixed(2)}?`
        : n.type === 'gen_image' ? `Make ${n.data.count || 2} pictures for about ${c} credits?`
        : n.type === 'gen_video' ? `Make a ${n.data.duration || 5} s clip for about ${c} credits?` : `Run this card for about ${c} credits?`;
      const ask = q.credits == null ? t("This model's price isn't published, so the cost is unknown until it runs. Start anyway?") : t(what);
      if (!confirm(ask)) return;
    }
    const d = await post(base, {});
    merge(d); draw(); watch();
  } catch (x) { cardErr(n, x.message); }
  finally { btn.disabled = false; }
}
function merge(d) {                                              // the server's results and jobs, the page's own edits kept
  CV.doc.rev = d.rev;
  for (const s of d.nodes) { const n = node(s.id); if (n) { n.results = s.results; if (s.data.jobs) n.data.jobs = s.data.jobs; } }
}
function watch() {
  clearTimeout(CV.poll);
  const busy = CV.doc && CV.doc.nodes.some(n => (n.results || []).some(r => !['succeeded', 'failed', 'cancelled'].includes(r.status)));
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
