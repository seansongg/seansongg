/* Timeline: clips in order and trimmed, music, voice lines and captions; the preview plays the cuts and captions,
   the video is made on this computer (free). */
{
const { $, esc, api, post, uploadFile } = window.studio;
const t = s => window.studioLang?.t ? window.studioLang.t(s) : s;
const TL = { list: [], doc: null, rev: 0, id: null, name: '', sel: null, bin: 'videos', media: { videos: [], sounds: [] },
  dirty: false, saving: null, timer: 0, playing: false, cur: 0, T: 0, lens: {}, urls: {} };
const mmss = s => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, '0')}`;
const err = m => { $('tlErr').textContent = m || ''; $('tlErr').hidden = !m; };

function scriptBox() {
  return new Promise(res => {
    const d = document.createElement('dialog');
    d.className = 'tl-script';
    d.innerHTML = `<h3>${esc(t('Captions from a script'))}</h3><p class="sub">${esc(t('Each line becomes a caption; long lines are split. Spread over the whole video.'))}</p>
      <textarea rows="8" style="width:100%" aria-label="${esc(t('Script'))}"></textarea>
      <div class="m3-row"><button type="button" class="btn" data-ok>${esc(t('Make captions'))}</button><button type="button" class="btn ghost" data-no>${esc(t('Cancel'))}</button></div>`;
    document.body.appendChild(d);
    const done = v => { d.close(); d.remove(); res(v); };
    d.querySelector('[data-ok]').onclick = () => done(d.querySelector('textarea').value.trim());
    d.querySelector('[data-no]').onclick = () => done('');
    d.addEventListener('cancel', () => done(''));
    d.showModal(); d.querySelector('textarea').focus();
  });
}

// another screen asked to put a clip on the open edit (canvas: "Add to timeline")
window.tlAdd = async (source, label, secs) => {
  let id = null; try { id = localStorage.getItem('studio-timeline'); } catch {}
  const list = await api('/api/timelines');
  const tl = list.find(x => x.id === id) || list[0] || await post('/api/timelines', { name: t('My first edit') });
  if (TL.id === tl.id) await flush();
  const r = await post(`/api/timelines/${tl.id}/clips`, { source, label, seconds: secs });
  Object.assign(TL.lens, r.lengths || {}); Object.assign(TL.urls, r.urls || {});
  if (TL.id === tl.id) { TL.doc = r.doc; TL.rev = r.rev; }
  return r;
};
window.tlOpen = async () => {
  try {
    TL.list = await api('/api/timelines');
    if (!TL.list.length) TL.list = [await post('/api/timelines', { name: t('My first edit') })];
    let want = null; try { want = localStorage.getItem('studio-timeline'); } catch {}
    const id = (TL.list.find(x => x.id === want) || TL.list[0]).id;
    if (TL.id !== id) await load(id); else draw();
    media();
  } catch (x) { err(x.message); }
};
async function load(id) {
  await flush();
  const x = await api('/api/timelines/' + id);
  Object.assign(TL, { id: x.id, rev: x.rev, name: x.name, doc: x.doc, sel: null, T: 0, cur: 0, undo: [] });
  Object.assign(TL.lens, x.lengths || {}); Object.assign(TL.urls, x.urls || {});
  $('tlUndo').disabled = true; stopSound();
  try { localStorage.setItem('studio-timeline', id); } catch {}
  $('tlName').value = x.name; $('tlFormat').value = x.doc.format; $('tlXf').value = String(x.doc.crossfade >= 0.45 ? 0.6 : x.doc.crossfade > 0 ? 0.3 : 0);
  $('tlKeep').checked = x.doc.keep_sound !== false; looks();
  $('tlPick').innerHTML = TL.list.map(l => `<option value="${esc(l.id)}" ${l.id === id ? 'selected' : ''}>${esc(l.name)}</option>`).join('');
  draw(); seek(0);
}
async function media() {
  try { TL.media = await api('/api/timeline-media'); } catch { TL.media = { videos: [], sounds: [] }; }
  for (const v of TL.media.videos) if (v.seconds) TL.lens[v.source] = v.seconds;
  bin();
}

/* ---------- the look: transition, and how captions sit (the preview shows the same) ---------- */
function looks() {
  const d = TL.doc;
  $('tlFx').value = d.transition || 'fade'; $('tlFx').disabled = !(d.crossfade > 0);
  $('tlCapStyle').value = d.cap_style || 'clean'; $('tlCapPlace').value = d.cap_place || 'bottom';
  $('tlCap').className = `tl-cap ${d.cap_style || 'clean'} ${d.cap_place || 'bottom'}`;
}

/* ---------- waveforms: measured once by the server, drawn on the sound's block ---------- */
const PEAKS = new Map();
function wave(asset, k) {
  const p = PEAKS.get(asset);
  if (p === undefined) {
    PEAKS.set(asset, null);
    api('/api/timeline-peaks/' + asset).then(r => { PEAKS.set(asset, r); draw(); }).catch(() => {});
    return '';
  }
  if (!p || !p.peaks.length) return '';
  const n = p.peaks.length, bars = p.peaks.map((v, i) => `M${i} ${(-v).toFixed(3)}h.7v${(2 * v).toFixed(3)}h-.7z`).join('');
  return `<svg class="tl-wave" viewBox="0 -1 ${n} 2" preserveAspectRatio="none" style="width:${(p.seconds * k).toFixed(1)}px" aria-hidden="true"><path d="${bars}"/></svg>`;
}

/* ---------- undo: the edit before each change ---------- */
function snap() {
  if (!TL.doc) return;
  TL.undo = TL.undo || []; TL.undo.push(JSON.stringify(TL.doc)); if (TL.undo.length > 80) TL.undo.shift();
  $('tlUndo').disabled = false;
}
function undo() {
  const last = (TL.undo || []).pop(); if (!last) return;
  TL.doc = JSON.parse(last); TL.sel = null; $('tlUndo').disabled = !TL.undo.length;
  $('tlFormat').value = TL.doc.format; $('tlKeep').checked = TL.doc.keep_sound !== false; looks();
  $('tlXf').value = String(TL.doc.crossfade >= 0.45 ? 0.6 : TL.doc.crossfade > 0 ? 0.3 : 0); draw(); seek(Math.min(TL.T, total())); changed();
}
document.addEventListener('keydown', e => {
  if (document.body.dataset.mode !== 'timeline' || e.target.closest('input, textarea, select')) return;
  if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'z') { e.preventDefault(); undo(); }
  else if (e.key === ' ') { e.preventDefault(); $('tlPlay').click(); }
});

/* ---------- saving ---------- */
function changed() { TL.dirty = true; $('tlSaved').textContent = t('Saving…'); clearTimeout(TL.timer); TL.timer = setTimeout(flush, 600); }
async function flush() {
  clearTimeout(TL.timer);
  if (TL.saving) await TL.saving;
  if (!TL.dirty || !TL.id) return;
  TL.dirty = false;
  TL.saving = api('/api/timelines/' + TL.id, { method: 'PUT', headers: { 'content-type': 'application/json' },
    body: JSON.stringify({ rev: TL.rev, name: TL.name, doc: TL.doc }) })
    .then(r => { TL.rev = r.rev; $('tlSaved').textContent = t('Saved'); err(''); })
    .catch(x => { err(x.message); $('tlSaved').textContent = ''; })
    .finally(() => { TL.saving = null; });
  await TL.saving;
}

/* ---------- where things are in time ---------- */
const clips = () => TL.doc.clips;
function joins() {                          // how each clip after the first comes in, as app/timeline.joins
  // one length for every join, limited by the shortest clip, as the render does: the preview limited each join by
  // its two neighbours only, so captions after a short clip landed off (2026-12-11). A clip's own choice wins over
  // the edit's, and a straight cut overlaps nothing (2026-12-12).
  const ds = clips().map(c => c.out - c.in), base = Number(TL.doc.crossfade) || 0;
  if (ds.length < 2) return [];
  const xf = Math.min(base || 0.3, ...ds.map(d => d / 3));
  return clips().slice(1).map(c => { const fx = c.transition || (base > 0 ? (TL.doc.transition || 'fade') : 'cut'); return fx === 'cut' ? 0 : xf; });
}
function starts() {                         // timeline start of each clip; joins overlap neighbours
  const js = joins(), out = []; let at = 0;
  clips().forEach((c, i) => { at -= i ? js[i - 1] : 0; out.push(at); at += c.out - c.in; });
  return out;
}
function total() { const s = starts(), c = clips(); return c.length ? s[c.length - 1] + c[c.length - 1].out - c[c.length - 1].in : 0; }
const pps = () => Math.max(8, ($('tlClips').clientWidth || 600) / Math.max(10, total() + 2));

/* ---------- drawing ---------- */
function draw() {
  const k = pps(), st = starts(), tot = total();
  $('tlClips').innerHTML = clips().map((c, i) => `<div class="tl-it clip ${c.still ? 'still' : ''} ${c.transition === 'cut' ? 'cut' : c.transition ? 'fx' : ''} ${TL.sel?.type === 'clip' && TL.sel.i === i ? 'sel' : ''}" draggable="${!TL.trim}" data-t="clip" data-i="${i}"
    style="left:${st[i] * k}px;width:${Math.max(6, (c.out - c.in) * k - 2)}px" title="${esc(c.label)}"><i class="tl-grip l" data-edge="in"></i>${i + 1}. ${esc(c.label || '')}<i class="tl-grip r" data-edge="out"></i></div>`).join('');
  const m = TL.doc.music;
  $('tlMusic').innerHTML = m ? `<div class="tl-it music ${TL.sel?.type === 'music' ? 'sel' : ''}" data-t="music" style="left:${(m.start || 0) * k}px;width:${Math.max(30, (tot - (m.start || 0)) * k)}px">${wave(m.asset, k)}<span>${esc(m.label || t('Music'))}</span></div>` : '';
  $('tlVoices').innerHTML = TL.doc.voices.map((v, i) => `<div class="tl-it voice ${TL.sel?.type === 'voice' && TL.sel.i === i ? 'sel' : ''}" data-t="voice" data-i="${i}"
    style="left:${v.start * k}px;width:${Math.max(30, (v.seconds || 3) * k)}px">${wave(v.asset, k)}<span>${esc(v.label || t('Voiceover'))}</span></div>`).join('');
  TL.doc.supers = TL.doc.supers || [];
  $('tlSupers').innerHTML = TL.doc.supers.map((c, i) => `<div class="tl-it super ${TL.sel?.type === 'super' && TL.sel.i === i ? 'sel' : ''}" data-t="super" data-i="${i}"
    style="left:${c.start * k}px;width:${Math.max(10, (c.end - c.start) * k - 1)}px" title="${esc(c.text)}">${esc(c.text)}</div>`).join('');
  $('tlCaps').innerHTML = TL.doc.captions.map((c, i) => `<div class="tl-it cap ${TL.sel?.type === 'cap' && TL.sel.i === i ? 'sel' : ''}" data-t="cap" data-i="${i}"
    style="left:${c.start * k}px;width:${Math.max(10, (c.end - c.start) * k - 1)}px" title="${esc(c.text)}">${esc(c.text)}</div>`).join('');
  const step = tot > 60 ? 10 : tot > 20 ? 5 : 1;
  $('tlRuler').innerHTML = Array.from({ length: Math.floor((tot + 2) / step) + 1 }, (_, i) => `<b style="left:${i * step * k}px">${mmss(i * step)}</b>`).join('');
  $('tlEmpty').hidden = clips().length > 0;
  $('tlTime').textContent = `${mmss(TL.T)} / ${mmss(tot)}`;
  head(); inspector();
}
function head() { $('tlHead').style.left = (82 + TL.T * pps()) + 'px'; }
function inspector() {
  const s = TL.sel, box = $('tlEdit');
  const num = (f, v, step = 0.1) => `<input type="number" step="${step}" min="0" data-f="${f}" value="${Number(v).toFixed(2)}">`;
  if (!s) { box.innerHTML = `<p class="sub">${esc(t('Click a clip, sound or caption to change it. Drag clips to reorder them.'))}</p>`; return; }
  if (s.type === 'clip') {
    const c = clips()[s.i], len = TL.lens[c.source];
    const opt = (v, l, cur) => `<option value="${v}" ${cur === v ? 'selected' : ''}>${esc(t(l))}</option>`;
    // how this clip comes in from the one before: the edit's choice, or its own (2026-12-12)
    const join = s.i ? `<label>${esc(t('Comes in with'))}<select data-f="transition">${[['', "The edit's choice"], ['cut', 'Cut'], ['fade', 'Mix'], ['fadeblack', 'Through black'],
      ['wipeleft', 'Wipe'], ['slideleft', 'Slide'], ['circleopen', 'Circle']].map(([v, l]) => opt(v, l, c.transition || '')).join('')}</select></label>` : '';
    box.innerHTML = c.still ? `<h3>${esc(t('Picture'))} ${s.i + 1}</h3><p class="sub">${esc(c.label)}</p>
      <div class="row3"><label>${esc(t('Holds for (s)'))}${num('out', c.out)}</label><label>${esc(t('Camera move'))}<select data-f="move">${[['push', 'Slow push in'], ['pull', 'Slow pull out'], ['none', 'Hold still']]
        .map(([v, l]) => opt(v, l, c.move || 'push')).join('')}</select></label>${join}</div>`
      : `<h3>${esc(t('Clip'))} ${s.i + 1}</h3><p class="sub">${esc(c.label)}${len ? ` · ${len.toFixed(1)} s` : ''}</p>
      <div class="row3"><label>${esc(t('Starts at (s)'))}${num('in', c.in)}</label><label>${esc(t('Ends at (s)'))}${num('out', c.out)}</label>
      <label>&nbsp;<button type="button" class="btn ghost" data-do="here">${esc(t('Trim to the playhead'))}</button></label></div>${join ? `<div class="row3">${join}</div>` : ''}
      <div class="inline gap"><button type="button" class="btn ghost" data-do="left">←</button><button type="button" class="btn ghost" data-do="right">→</button>
      <button type="button" class="btn ghost" data-do="split">${esc(t('Split at the playhead'))}</button><button type="button" class="linkbtn" data-do="del">${esc(t('Remove'))}</button></div>`;
  } else if (s.type === 'music') {
    const m = TL.doc.music;
    box.innerHTML = `<h3>${esc(t('Music'))}</h3><label>${esc(t('Volume'))}<input type="range" min="0" max="1" step="0.05" data-f="volume" value="${m.volume}"></label>
      <div class="row3"><label>${esc(t('Comes in at (s)'))}${num('start', m.start || 0)}</label><label>${esc(t('From the song at (s)'))}${num('offset', m.offset || 0)}</label>
      <label>&nbsp;<button type="button" class="btn ghost" data-do="here">${esc(t('Come in at the playhead'))}</button></label></div>
      <label class="inline"><input type="checkbox" data-f="duck" ${m.duck !== false ? 'checked' : ''}> ${esc(t('Go quieter under the voice'))}</label>
      <button type="button" class="linkbtn" data-do="del">${esc(t('Remove'))}</button>`;
  } else if (s.type === 'voice') {
    const v = TL.doc.voices[s.i];
    box.innerHTML = `<h3>${esc(t('Voiceover'))}</h3><div class="row3"><label>${esc(t('Starts at (s)'))}${num('start', v.start)}</label>
      <label>${esc(t('Volume'))}<input type="range" min="0" max="2" step="0.05" data-f="volume" value="${v.volume}"></label>
      <label>&nbsp;<button type="button" class="btn ghost" data-do="here">${esc(t('Move to the playhead'))}</button></label></div>
      <button type="button" class="linkbtn" data-do="del">${esc(t('Remove'))}</button>`;
  } else if (s.type === 'super') {
    const c = TL.doc.supers[s.i];
    box.innerHTML = `<h3>${esc(t('Super'))}</h3><p class="sub">${esc(t('A large title over the picture: a name, an offer, a line of the story.'))}</p><input data-f="text" value="${esc(c.text)}" maxlength="120">
      <div class="row3"><label>${esc(t('Starts at (s)'))}${num('start', c.start)}</label><label>${esc(t('Ends at (s)'))}${num('end', c.end)}</label>
      <label>${esc(t('Place'))}<select data-f="place">${[['middle', 'Middle'], ['top', 'Top'], ['lower', 'Lower third']].map(([v, l]) => `<option value="${v}" ${c.place === v ? 'selected' : ''}>${esc(t(l))}</option>`).join('')}</select></label></div>
      <button type="button" class="linkbtn" data-do="del">${esc(t('Remove'))}</button>`;
  } else {
    const c = TL.doc.captions[s.i];
    box.innerHTML = `<h3>${esc(t('Caption'))}</h3><input data-f="text" value="${esc(c.text)}" maxlength="200">
      <div class="row3"><label>${esc(t('Starts at (s)'))}${num('start', c.start)}</label><label>${esc(t('Ends at (s)'))}${num('end', c.end)}</label>
      <label>&nbsp;<button type="button" class="linkbtn" data-do="del">${esc(t('Remove'))}</button></label></div>`;
  }
}
function bin() {
  const list = TL.media[TL.bin] || [];
  $('tlBin').innerHTML = list.length ? list.map((m, i) => TL.bin === 'stills'
    ? `<button type="button" data-add="${i}" title="${esc(m.label)}"><img src="${esc(m.thumb)}" alt="" loading="lazy"><span>${esc(m.label)}</span></button>`
    : TL.bin === 'videos'
    ? `<button type="button" data-add="${i}" title="${esc(m.label)}">${m.thumb ? `<img src="${esc(m.thumb)}" alt="" loading="lazy">` : `<video src="${esc(m.url)}" muted preload="metadata"></video>`}<span>${esc(m.label)}</span></button>`
    : `<button type="button" class="snd" data-add="${i}" title="${esc(m.label)}"><b>${esc(t({ voice: 'Voiceover', music: 'Music', sfx: 'Sound effect' }[m.kind] || m.kind))}</b><span>${esc(m.label)}</span></button>`).join('')
    : `<p class="sub">${esc(t({ videos: 'No videos made yet.', stills: 'No pictures made yet.' }[TL.bin] || 'No sounds made yet.'))}</p>`;
  for (const b of $('tlBinTab').children) b.classList.toggle('on', b.dataset.b === TL.bin);
}

/* ---------- adding and changing ---------- */
$('tlBinTab').addEventListener('click', e => { const b = e.target.closest('[data-b]'); if (b) { TL.bin = b.dataset.b; bin(); } });
$('tlBin').addEventListener('click', e => {
  const b = e.target.closest('[data-add]'); if (!b || !TL.doc) return;
  const m = (TL.media[TL.bin] || [])[Number(b.dataset.add)];
  if (TL.bin === 'stills') { TL.urls[m.source] = m.url; addClip(m.source, m.label, 3, true); }
  else if (TL.bin === 'videos') addClip(m.source, m.label, m.seconds);
  else if (m.kind === 'music') { snap(); TL.doc.music = { asset: m.asset, volume: 0.4, label: m.label, start: 0, offset: 0, duck: true }; TL.sel = { type: 'music' }; draw(); changed(); }
  else { snap(); TL.doc.voices.push({ asset: m.asset, start: Number(TL.T.toFixed(2)), volume: 1, label: m.label, seconds: m.seconds }); TL.sel = { type: 'voice', i: TL.doc.voices.length - 1 }; draw(); changed(); }
});
function addClip(source, label, secs, still) {
  snap(); TL.lens[source] = still ? 20 : secs || TL.lens[source];
  clips().push({ source, in: 0, out: Number((secs || 5).toFixed(2)), label: (label || '').slice(0, 80), ...(still ? { still: true, move: 'push' } : {}) });
  TL.sel = { type: 'clip', i: clips().length - 1 }; draw(); changed();
  if (clips().length === 1) seek(0);
}
$('tlUpload').addEventListener('change', async e => {
  const f = e.target.files[0]; e.target.value = ''; if (!f || !TL.doc) return;
  try {
    const a = await uploadFile(f);
    if (a.kind === 'video') addClip(a.id, f.name, a.seconds);
    else if (a.kind === 'image') { TL.urls[a.id] = a.url; addClip(a.id, f.name, 3, true); }
    else { snap(); TL.doc.voices.push({ asset: a.id, start: Number(TL.T.toFixed(2)), volume: 1, label: f.name, seconds: a.seconds }); draw(); changed(); }
  } catch (x) { err(x.message); }
});
$('tlTracks').addEventListener('click', e => {
  const it = e.target.closest('.tl-it');
  if (it) { TL.sel = { type: it.dataset.t, i: Number(it.dataset.i) }; draw(); return; }
  const r = e.target.closest('.tl-ruler, .tl-row'); if (!r) return;
  const box = r.getBoundingClientRect(); seek(Math.max(0, (e.clientX - box.left) / pps()));
});
// trim by dragging a clip's left or right edge; it can't go past the start or end of its file
$('tlClips').addEventListener('pointerdown', e => {
  // the grip, or within 8 px of a clip's edge: a short clip's grips are hard to hit
  const it = e.target.closest('.clip'); if (!it) return;
  const bx = it.getBoundingClientRect(), g = e.target.closest('.tl-grip');
  const edge = g ? g.dataset.edge : e.clientX - bx.left < 8 ? 'in' : bx.right - e.clientX < 8 ? 'out' : null; if (!edge) return;
  e.preventDefault(); e.stopPropagation();
  const i = Number(it.dataset.i), c = clips()[i], x0 = e.clientX, v0 = c[edge], k = pps();
  const len = TL.lens[c.source] || 3600;
  snap(); TL.trim = true; it.draggable = false;
  const move = ev => {
    const v = Number((v0 + (ev.clientX - x0) / k).toFixed(2));
    if (edge === 'in') c.in = Math.max(0, Math.min(v, c.out - 0.3)); else c.out = Math.max(c.in + 0.3, Math.min(v, len));
    TL.sel = { type: 'clip', i }; draw();
    seek(starts()[i] + (edge === 'in' ? 0 : c.out - c.in - 0.05));
  };
  const up = () => { TL.trim = false; document.removeEventListener('pointermove', move); document.removeEventListener('pointerup', up); document.removeEventListener('pointercancel', up); draw(); changed(); };
  document.addEventListener('pointermove', move); document.addEventListener('pointerup', up); document.addEventListener('pointercancel', up);
});
// reorder clips by dragging one onto another
$('tlClips').addEventListener('dragstart', e => {
  if (TL.trim || e.target.closest('.tl-grip')) return e.preventDefault();   // a trim, not a reorder
  const it = e.target.closest('.clip'); if (it) e.dataTransfer.setData('text/plain', it.dataset.i);
});
$('tlClips').addEventListener('dragover', e => { const it = e.target.closest('.clip'); if (it) { e.preventDefault(); it.classList.add('drop'); } });
$('tlClips').addEventListener('dragleave', e => e.target.closest('.clip')?.classList.remove('drop'));
$('tlClips').addEventListener('drop', e => {
  e.preventDefault(); const it = e.target.closest('.clip'); if (!it) return;
  const from = Number(e.dataTransfer.getData('text/plain')), to = Number(it.dataset.i); if (from === to) return draw();
  snap();
  const [c] = clips().splice(from, 1); clips().splice(to, 0, c); TL.sel = { type: 'clip', i: to }; draw(); changed();
});
$('tlEdit').addEventListener('focusin', e => { if (e.target.matches('[data-f]')) snap(); });
$('tlEdit').addEventListener('input', e => {
  const f = e.target.dataset.f, s = TL.sel; if (!f || !s) return;
  const obj = s.type === 'clip' ? clips()[s.i] : s.type === 'music' ? TL.doc.music : s.type === 'voice' ? TL.doc.voices[s.i]
    : s.type === 'super' ? TL.doc.supers[s.i] : TL.doc.captions[s.i];
  obj[f] = e.target.type === 'checkbox' ? e.target.checked : ['text', 'transition', 'move', 'place'].includes(f) ? e.target.value : Number(e.target.value);
  if (f === 'transition' && !obj.transition) delete obj.transition;
  if (s.type === 'clip') { const len = TL.lens[obj.source] || 3600; obj.in = Math.max(0, Math.min(obj.in, len - 0.2)); obj.out = Math.max(obj.in + 0.2, Math.min(obj.out, len)); }
  if (s.type === 'cap') obj.end = Math.max(obj.start + 0.2, obj.end);
  if (s.type === 'super') obj.end = Math.max(obj.start + 0.3, obj.end);
  draw(); changed();
});
$('tlEdit').addEventListener('click', e => {
  const d = e.target.closest('[data-do]')?.dataset.do, s = TL.sel; if (!d || !s) return;
  snap();
  if (d === 'del') {
    if (s.type === 'clip') clips().splice(s.i, 1); else if (s.type === 'music') TL.doc.music = null;
    else if (s.type === 'voice') TL.doc.voices.splice(s.i, 1); else if (s.type === 'super') TL.doc.supers.splice(s.i, 1); else TL.doc.captions.splice(s.i, 1);
    TL.sel = null;
  } else if (s.type === 'clip' && (d === 'left' || d === 'right')) {
    const j = s.i + (d === 'left' ? -1 : 1); if (j < 0 || j >= clips().length) return;
    [clips()[s.i], clips()[j]] = [clips()[j], clips()[s.i]]; TL.sel.i = j;
  } else if (s.type === 'clip' && (d === 'here' || d === 'split')) {
    const c = clips()[s.i], at = c.in + (TL.T - starts()[s.i]);
    if (at <= c.in + 0.2 || at >= c.out - 0.2) return err(t('Put the playhead inside this clip first.'));
    if (d === 'here') c.out = Number(at.toFixed(2));
    else clips().splice(s.i + 1, 0, { ...c, in: Number(at.toFixed(2)) }), c.out = Number(at.toFixed(2));
  } else if (s.type === 'voice' && d === 'here') TL.doc.voices[s.i].start = Number(TL.T.toFixed(2));
  else if (s.type === 'music' && d === 'here') TL.doc.music.start = Number(TL.T.toFixed(2));
  err(''); draw(); changed();
});
$('tlAddCap').onclick = () => {
  snap();
  if (!TL.doc) return;
  TL.doc.captions.push({ start: Number(TL.T.toFixed(2)), end: Number((TL.T + 2.5).toFixed(2)), text: t('New caption') });
  TL.doc.captions.sort((a, b) => a.start - b.start);
  TL.sel = { type: 'cap', i: TL.doc.captions.findIndex(c => c.start === Number(TL.T.toFixed(2))) }; draw(); changed();
};
$('tlAddSuper').onclick = () => {
  if (!TL.doc) return;
  snap(); TL.doc.supers = TL.doc.supers || [];
  const at = Number(TL.T.toFixed(2));
  TL.doc.supers.push({ start: at, end: Number((at + 2).toFixed(2)), text: t('New super'), place: 'middle' });
  TL.doc.supers.sort((a, b) => a.start - b.start);
  TL.sel = { type: 'super', i: TL.doc.supers.findIndex(c => c.start === at) }; draw(); changed();
};
// a script spread over the edit: each sentence on screen for as long as it takes to read
$('tlCapScript').onclick = async () => {
  // a multi-line box (a one-line prompt lost the line breaks), split the way the film finish does it: line breaks
  // and sentence ends, long lines by length (Korean copy without full stops became one caption, 2026-12-11)
  const text = await scriptBox(); if (!text || !TL.doc) return;
  let caps; try { caps = await post('/api/timeline-captions', { text, start: 0.2, seconds: Math.max(1, total() - 0.4) }); } catch (x) { err(x.message); return; }
  if (!caps.length) return;
  snap(); TL.doc.captions = caps; TL.sel = null; draw(); changed();
};
$('tlFormat').onchange = () => { snap(); TL.doc.format = $('tlFormat').value; changed(); };
$('tlXf').onchange = () => { snap(); TL.doc.crossfade = Number($('tlXf').value); looks(); draw(); changed(); };
$('tlFx').onchange = () => { snap(); TL.doc.transition = $('tlFx').value; changed(); };
$('tlCapStyle').onchange = () => { snap(); TL.doc.cap_style = $('tlCapStyle').value; looks(); changed(); };
$('tlCapPlace').onchange = () => { snap(); TL.doc.cap_place = $('tlCapPlace').value; looks(); changed(); };
$('tlKeep').onchange = () => { snap(); TL.doc.keep_sound = $('tlKeep').checked; changed(); };
$('tlName').onchange = () => { TL.name = $('tlName').value.trim() || TL.name; const l = TL.list.find(x => x.id === TL.id); if (l) l.name = TL.name; changed();
  $('tlPick').innerHTML = TL.list.map(l2 => `<option value="${esc(l2.id)}" ${l2.id === TL.id ? 'selected' : ''}>${esc(l2.name)}</option>`).join(''); };
$('tlPick').onchange = () => load($('tlPick').value).catch(x => err(x.message));
$('tlNew').onclick = async () => {
  const name = prompt(t('Name of the new edit'), t('Untitled edit')); if (name == null) return;
  try { const x = await post('/api/timelines', { name }); TL.list.unshift({ id: x.id, name: x.name }); await load(x.id); } catch (x) { err(x.message); }
};
$('tlDel').onclick = async () => {
  if (!TL.id || !confirm(t('Delete this edit? Videos made from it stay in the library.'))) return;
  await api('/api/timelines/' + TL.id, { method: 'DELETE' }); TL.dirty = false; TL.id = null; TL.list = []; window.tlOpen();
};

/* ---------- preview: plays each clip from its start to its end, captions over it ---------- */
const V = () => $('tlVideo');
function at(T) {                            // which clip, and where in it, at timeline time T
  const st = starts();
  for (let i = clips().length - 1; i >= 0; i--) if (T >= st[i]) return { i, local: clips()[i].in + (T - st[i]) };
  return clips().length ? { i: 0, local: clips()[0].in } : null;
}
function caption() {
  const c = TL.doc.captions.find(c => TL.T >= c.start && TL.T < c.end); $('tlCap').textContent = c ? c.text : '';
  const s = (TL.doc.supers || []).find(c => TL.T >= c.start && TL.T < c.end);
  $('tlSuper').textContent = s ? s.text : ''; $('tlSuper').className = 'tl-super ' + (s ? s.place : '');
}
function srcOf(c) { const m = TL.media.videos.find(v => v.source === c.source); return TL.urls[c.source] || (m ? m.url : null); }
async function seek(T) {
  if (!TL.doc) return;
  TL.T = Math.max(0, Math.min(T, total())); const p = at(TL.T);
  if (p) {
    TL.cur = p.i; const c = clips()[p.i]; let url = srcOf(c);
    if (!url && c.source.startsWith('as_')) { try { url = (await api('/api/assets/' + c.source)).url; TL.urls[c.source] = url; } catch {} }
    // a picture shows as itself and plays on a clock (a <video> can't hold a picture)
    $('tlImg').hidden = !c.still; V().hidden = !!c.still;
    if (c.still) { if (url && !$('tlImg').src.endsWith(url)) $('tlImg').src = url; V().pause(); stillClock(); }
    else {
      if (url && !V().src.endsWith(url)) V().src = url;
      try { V().currentTime = p.local; } catch {}
    }
  }
  caption(); head(); $('tlTime').textContent = `${mmss(TL.T)} / ${mmss(total())}`;
  syncSound(TL.playing);
}
let clock = 0;
function stillClock() {
  cancelAnimationFrame(clock);
  if (!TL.playing) return;
  let last = performance.now();
  const tick = now => {
    const c = clips()[TL.cur]; if (!TL.playing || !c || !c.still) return;
    TL.T += (now - last) / 1000; last = now;
    caption(); head(); $('tlTime').textContent = `${mmss(TL.T)} / ${mmss(total())}`; syncSound(true);
    if (TL.T >= starts()[TL.cur] + c.out - c.in - 0.02) {
      if (TL.cur + 1 < clips().length) seek(starts()[TL.cur + 1] + 0.001).then(() => TL.playing && !clips()[TL.cur].still && V().play().catch(() => {}));
      else { TL.playing = false; stopSound(); $('tlPlay').textContent = t('Play'); }
      return;
    }
    clock = requestAnimationFrame(tick);
  };
  clock = requestAnimationFrame(tick);
}
V().addEventListener('loadedmetadata', () => { const p = at(TL.T); if (p) V().currentTime = p.local; if (TL.playing) V().play().catch(() => {}); });
V().addEventListener('timeupdate', () => {
  if (!TL.doc || !clips().length) return;
  const c = clips()[TL.cur]; if (!c || c.still) return;
  TL.T = starts()[TL.cur] + (V().currentTime - c.in);
  caption(); head(); $('tlTime').textContent = `${mmss(TL.T)} / ${mmss(total())}`;
  if (TL.playing) syncSound(true);
  if (V().currentTime >= c.out - 0.04) {
    if (TL.cur + 1 < clips().length) seek(starts()[TL.cur + 1] + 0.001).then(() => TL.playing && !clips()[TL.cur].still && V().play().catch(() => {}));
    else { V().pause(); TL.playing = false; stopSound(); $('tlPlay').textContent = t('Play'); }
  }
});
$('tlPlay').onclick = async () => {
  if (!clips().length) return;
  TL.playing = !TL.playing; $('tlPlay').textContent = t(TL.playing ? 'Pause' : 'Play');
  V().muted = TL.doc.keep_sound === false;            // the clips' own sound only when the made video keeps it
  if (TL.playing) { if (TL.T >= total() - 0.05) await seek(0); if (clips()[TL.cur]?.still) stillClock(); else V().play().catch(() => {}); syncSound(true); }
  else { V().pause(); cancelAnimationFrame(clock); stopSound(); }
};

/* ---------- music and voice lines in the preview, kept in step with the picture ---------- */
const SND = new Map();                              // asset id -> <audio>
async function urlOf(asset) {
  const m = TL.media.sounds.find(x => x.asset === asset);
  if (m) return m.url;
  try { return (await api('/api/assets/' + asset)).url; } catch { return null; }
}
async function layers() {
  const out = [];
  const m = TL.doc.music;
  if (m) out.push({ asset: m.asset, start: m.start || 0, offset: m.offset || 0, volume: m.volume, kind: 'music', duck: m.duck !== false });
  for (const v of TL.doc.voices) out.push({ asset: v.asset, start: v.start, volume: v.volume, kind: 'voice' });
  for (const l of out) if (!SND.has(l.asset)) { const a = new Audio(); a.preload = 'auto'; a.src = (await urlOf(l.asset)) || ''; SND.set(l.asset, a); }
  return out;
}
async function syncSound(play) {
  if (!TL.doc) return;
  const ls = await layers();
  const voiceNow = ls.some(l => l.kind === 'voice' && TL.T >= l.start && TL.T < l.start + ((SND.get(l.asset) || {}).duration || 3));
  const used = new Set();
  for (const l of ls) {
    const a = SND.get(l.asset); used.add(l.asset);
    const local = TL.T - l.start + (l.offset || 0), dur = a.duration || 1e9;
    // the music dips under a voice, as it does in the made video
    a.volume = Math.max(0, Math.min(1, l.volume * (l.kind === 'music' && l.duck && voiceNow ? 0.4 : 1)));
    if (play && TL.T >= l.start && local < dur && TL.T < total()) {
      if (Math.abs(a.currentTime - local) > 0.25) a.currentTime = local;
      if (a.paused) a.play().catch(() => {});
    } else if (!a.paused) a.pause();
  }
  for (const [k, a] of SND) if (!used.has(k)) a.pause();
}
function stopSound() { for (const a of SND.values()) a.pause(); }

/* ---------- making it ---------- */
$('tlRender').onclick = async () => {
  err(''); await flush();
  const b = $('tlRender'), was = b.textContent; b.disabled = true; b.textContent = t('Making the video…');
  try {
    const j = await post(`/api/timelines/${TL.id}/render`, {});
    const n = j.inputs || {};
    $('tlOut').innerHTML = `<video src="/files/outputs/${esc(j.output_path)}" controls playsinline style="width:100%;border-radius:8px"></video>
      <p class="sub"><a href="/files/outputs/${esc(j.output_path)}" download>${esc(t('Download the video'))}</a>${n.srt ? ` · <a href="${esc(n.srt)}" download>${esc(t('Captions (SRT)'))}</a>` : ''}
      · ${esc(t('It is in the library too.'))}</p>
      <button type="button" class="btn ghost ap-send" data-job="${esc(j.id)}" data-title="${esc(TL.name)}">${esc(t('Send for review'))}</button>${(n.notes || []).map(x => `<p class="sub">${esc(t(x))}</p>`).join('')}`;
  } catch (x) { err(x.message); }
  b.disabled = false; b.textContent = was;
};
window.addEventListener('resize', () => { if (TL.doc && document.body.dataset.mode === 'timeline') draw(); });
}
