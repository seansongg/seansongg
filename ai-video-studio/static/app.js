{
const $ = id => document.getElementById(id);
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const fmt = s => `${Number(s || 0).toFixed(1)} s`;
const S = { cfg: null, jobs: [], sel: null, char: null, charOrig: null, ref: null, crop: null, editJob: null, shown: '' };

async function api(path, opts) {
  const r = await fetch(path, opts);
  const body = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(typeof body.detail === 'string' ? body.detail : (body.detail?.[0]?.msg || `Request failed (${r.status})`));
  return body;
}
const post = (path, data) => api(path, { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify(data) });

async function boot() {
  S.cfg = await api('/api/config');
  const b = S.cfg.brand;
  $('brandName').textContent = b.name; $('brandTag').textContent = b.tagline; document.title = b.name;
  document.documentElement.style.setProperty('--brand', b.primary);
  document.documentElement.style.setProperty('--accent', b.accent);
  $('taskTabs').innerHTML = Object.entries(S.cfg.tasks).filter(([, t]) => !t.hidden).map(([id, t]) =>
    `<button type="button" aria-pressed="${id === 'performance'}" ${id === 'performance' ? '' : 'disabled title="Adapter not connected yet"'}>${esc(t.label)}${id === 'performance' ? '' : ' · soon'}</button>`).join('');
  $('provider').innerHTML = '<option value="auto">Auto</option>' + S.cfg.providers.filter(p => p.tasks.includes('performance'))
    .map(p => `<option value="${esc(p.id)}" ${p.available ? '' : 'disabled'}>${esc(p.name)}${p.available ? '' : ' (not set up)'}</option>`).join('');
  await refresh();
  setInterval(refresh, 4000);
}

/* ---------- uploads ---------- */
async function uploadFile(file) {
  const fd = new FormData(); fd.append('file', file);
  return api('/api/assets', { method: 'POST', body: fd });
}

function showPhoto(a, label) {
  const box = $('charPreview');
  box.innerHTML = `<img src="${esc(a.url)}" alt="Selected person">`;
  box.classList.add('has');
  $('charLabel').textContent = label;
}

$('character').addEventListener('change', async e => {
  const f = e.target.files[0]; if (!f) return;
  $('charLabel').textContent = 'Uploading…';
  try {
    S.char = S.charOrig = await uploadFile(f);
    showPhoto(S.char, 'Photo');
    $('cleanRow').hidden = false; $('cleanStatus').textContent = '';
    runChecks(); estimate();
  } catch (x) { $('charLabel').textContent = x.message; }
});

$('reference').addEventListener('change', async e => {
  const f = e.target.files[0]; if (!f) return;
  $('refInfo').textContent = 'Uploading and reading the video…'; $('refEdit').hidden = false;
  try {
    S.ref = await uploadFile(f);
    const r = S.ref, v = $('refVideo');
    $("stage").style.aspectRatio = `${r.width} / ${r.height}`; $("stage").style.setProperty("--ar", r.width / r.height);
    v.src = r.url;
    const dur = r.seconds || 0;
    for (const id of ['start', 'end']) $(id).max = dur.toFixed(1);
    $('start').value = Math.min(1, dur).toFixed(1);
    $('end').value = Math.min(dur, Number($('start').value) + 20).toFixed(1);
    setCrop(r.crop || { x: 0, y: 0, w: 1, h: 1 });
    const song = !r.has_audio ? 'no sound track' : (r.audio_db < -60 ? 'silent (recorded on mute)' : 'song found');
    $('refInfo').textContent = `${fmt(dur)} · ${r.width}×${r.height} · ${song}`;
    segChanged();
  } catch (x) { $('refInfo').textContent = x.message; }
});

for (const [inp] of [['character'], ['reference']]) {
  const drop = $(inp).closest('.drop');
  drop.addEventListener('dragover', e => { e.preventDefault(); drop.classList.add('over'); });
  drop.addEventListener('dragleave', () => drop.classList.remove('over'));
  drop.addEventListener('drop', () => drop.classList.remove('over'));
}

/* ---------- photo clean-up ---------- */
$('cleanBtn').addEventListener('click', async () => {
  const text = $('cleanText').value.trim();
  if (!S.charOrig || text.length < 3) { $('cleanStatus').textContent = 'Say what to remove first.'; return; }
  $('cleanBtn').disabled = true; $('cleanStatus').textContent = 'Cleaning up… about 30 seconds.';
  try {
    const j = await post('/api/photo-edit', { asset: S.charOrig.id, instruction: text });
    S.editJob = j.id;
  } catch (x) { $('cleanStatus').textContent = x.message; $('cleanBtn').disabled = false; }
});

function checkEdit() {
  if (!S.editJob) return;
  const j = S.jobs.find(x => x.id === S.editJob); if (!j) return;
  if (j.status === 'succeeded' && j.inputs.result_asset) {
    S.char = j.inputs.result_asset; S.editJob = null;
    showPhoto(S.char, 'Cleaned photo');
    $('cleanStatus').innerHTML = `Done. <button type="button" class="linkbtn" id="useOrig">Use the original instead</button>`;
    $('useOrig').onclick = () => { S.char = S.charOrig; showPhoto(S.char, 'Photo'); $('cleanStatus').textContent = 'Using the original photo.'; runChecks(); };
    $('cleanBtn').disabled = false; runChecks();
  } else if (['failed', 'cancelled'].includes(j.status)) {
    $('cleanStatus').textContent = 'Clean-up failed: ' + (j.error || j.status); S.editJob = null; $('cleanBtn').disabled = false;
  }
}

/* ---------- segment + crop ---------- */
function setCrop(c) {
  S.crop = { ...c };
  $('cx').value = c.x; $('cy').value = c.y; $('cw').value = c.w; $('ch').value = c.h;
  drawCrop();
}
function drawCrop() {
  const c = S.crop, b = $('cropBox');
  Object.assign(b.style, { left: `${c.x * 100}%`, top: `${c.y * 100}%`, width: `${c.w * 100}%`, height: `${c.h * 100}%` });
}
for (const [id, k] of [['cx', 'x'], ['cy', 'y'], ['cw', 'w'], ['ch', 'h']]) {
  $(id).addEventListener('input', e => {
    S.crop[k] = Number(e.target.value);
    S.crop.w = Math.min(S.crop.w, 1 - S.crop.x); S.crop.h = Math.min(S.crop.h, 1 - S.crop.y);
    drawCrop();
  });
}
$('cropReset').onclick = () => setCrop(S.ref?.crop || { x: 0, y: 0, w: 1, h: 1 });

function seg() { return [Number($('start').value), Number($('end').value)]; }
let segTimer;
function segChanged() {
  let [s, e] = seg();
  if (e <= s) { e = Math.min(Number($('end').max), s + 3); $('end').value = e.toFixed(1); }
  $('startOut').textContent = fmt(s); $('endOut').textContent = `${fmt(e)} · ${(e - s).toFixed(1)} s long`;
  clearTimeout(segTimer); segTimer = setTimeout(() => { runChecks(); estimate(); }, 400);
}
$('start').addEventListener('input', () => { $('refVideo').currentTime = Number($('start').value); segChanged(); });
$('end').addEventListener('input', () => { $('refVideo').currentTime = Number($('end').value); segChanged(); });
$('setStart').onclick = () => { $('start').value = $('refVideo').currentTime.toFixed(1); segChanged(); };
$('setEnd').onclick = () => { $('end').value = $('refVideo').currentTime.toFixed(1); segChanged(); };
// loop the chosen segment while previewing
$('refVideo').addEventListener('timeupdate', () => {
  const v = $('refVideo'), [s, e] = seg();
  if (!v.paused && v.currentTime > e) v.currentTime = s;
});

/* ---------- checks + estimate ---------- */
const icon = { block: '✕', warn: '!', info: 'i' };
function renderChecks(el, list) {
  el.innerHTML = list.map(c => `<li class="c-${esc(c.level)}"><b>${icon[c.level] || 'i'}</b>${esc(c.text)}</li>`).join('');
}
let checkSeq = 0;
async function runChecks() {
  const n = ++checkSeq, [s, e] = seg();
  try {
    const r = await post('/api/checks', { character: S.char?.id, reference: S.ref?.id, start: s, end: S.ref ? e : null });
    if (n !== checkSeq) return;
    renderChecks($('charChecks'), r.character); renderChecks($('refChecks'), r.reference);
    S.blocked = [...r.character, ...r.reference].some(c => c.level === 'block');
  } catch { /* checks are advisory */ }
  updateGo();
}

async function estimate() {
  const el = $('estimate');
  if (!S.ref) { el.textContent = 'Add a photo and a dance video to see the cost.'; return; }
  const [s, e] = seg(), full = e - s, test = $('testFirst').checked;
  const prov = encodeURIComponent($('provider').value);
  try {
    const [a, t] = await Promise.all([
      api(`/api/estimate?provider=${prov}&seconds=${full.toFixed(2)}`),
      test ? api(`/api/estimate?provider=${prov}&seconds=3`) : null]);
    $('actTwoOpts').hidden = a.provider !== 'runway';
    const usd = v => v == null ? '–' : '$' + v.toFixed(2);
    el.innerHTML = test
      ? `<b>${usd(t.usd)}</b> for a 3 s test on ${esc(a.provider_name)}, then <b>${usd(a.usd)}</b> for the full ${full.toFixed(1)} s.<br>${esc(a.note)}`
      : `<b>${usd(a.usd)}</b> · ${full.toFixed(1)} s on ${esc(a.provider_name)}${a.credits ? ` · ${Math.round(a.credits)} credits` : ''}<br>${esc(a.note)}`;
    $('go').textContent = test ? 'Run 3 s test' : 'Generate';
  } catch (x) { el.textContent = x.message; }
  updateGo();
}
$('provider').addEventListener('change', estimate);
$('testFirst').addEventListener('change', estimate);
$('expression_intensity').addEventListener('input', e => { $('exprOut').textContent = e.target.value; });
function updateGo() { $('go').disabled = !(S.char && S.ref) || !!S.blocked || !!S.editJob; }

/* ---------- generate ---------- */
$('form').addEventListener('submit', async e => {
  e.preventDefault();
  const err = $('formErr'); err.hidden = true;
  const [s, en] = seg();
  const test = $('testFirst').checked;
  $('go').disabled = true; $('go').textContent = 'Preparing…';
  try {
    const j = await post('/api/jobs', {
      provider: $('provider').value, character: S.char.id, reference: S.ref.id, start: s, end: en, crop: S.crop,
      test_seconds: test ? 3 : null, body_control: $('body_control').checked,
      expression_intensity: Number($('expression_intensity').value), project_code: $('project_code').value.trim() });
    S.sel = j.id; S.shown = '';
    if (test) { $('testFirst').checked = false; }  // next press runs the full length
    await refresh();
  } catch (x) { err.textContent = x.message; err.hidden = false; }
  estimate();
});

/* ---------- history + monitor ---------- */
const label = s => ({ queued: 'Queued', running: 'Generating', succeeded: 'Done', failed: 'Failed', cancelled: 'Cancelled' }[s] || s);
const when = iso => new Date(iso).toLocaleString([], { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' });
const outUrl = j => j.task_type === 'photo_edit' ? j.inputs.result_asset?.url : `/files/outputs/${j.output_path}`;

async function refresh() {
  try { S.jobs = await api('/api/jobs'); } catch { return; }
  checkEdit();
  const vids = S.jobs.filter(j => j.task_type !== 'photo_edit');
  if (!S.sel && vids[0]) S.sel = vids[0].id;
  $('jobs').innerHTML = S.jobs.length ? S.jobs.map(j => {
    const pct = j.status === 'running' ? ` ${Math.round((j.progress || 0) * 100)}%` : '';
    const done = j.status === 'succeeded';
    const thumb = done && j.task_type === 'photo_edit' ? `<img src="${esc(outUrl(j))}" alt="">`
      : done ? `<video src="${esc(outUrl(j))}" muted preload="metadata"></video>`
      : `<img src="${esc(j.inputs.character_url || '')}" alt="">`;
    const kind = j.task_type === 'photo_edit' ? 'Photo clean-up' : (j.inputs.test ? '3 s test' : 'Dance video');
    const cost = j.est_usd != null ? ` · $${Number(j.est_usd).toFixed(2)}` : '';
    return `<li data-id="${esc(j.id)}" class="${j.id === S.sel ? 'sel' : ''}"><span class="thumb">${thumb}</span>
      <span><b class="st-${esc(j.status)}">${label(j.status)}${pct}</b><small>${kind} · ${esc(j.model)}${cost}</small><small>${when(j.created_at)}</small></span></li>`;
  }).join('') : '<li class="none">Nothing generated yet.</li>';
  showMonitor();
}

function showMonitor() {
  const j = S.jobs.find(x => x.id === S.sel); if (!j) return;
  const st = $('monStatus');
  st.className = 'status st-' + j.status;
  st.textContent = label(j.status) + (j.status === 'running' ? ` ${Math.round((j.progress || 0) * 100)}%` : '');
  $('monBar').hidden = j.status !== 'running';
  $('monBarFill').style.width = `${Math.round((j.progress || 0) * 100)}%`;
  const cost = j.est_usd != null ? ` · est. $${Number(j.est_usd).toFixed(2)}` : '';
  $('monMeta').textContent = `${j.provider} / ${j.model}${cost}${j.project_code ? ' · ' + j.project_code : ''}${j.error ? ' · ' + j.error : ''}`;
  const key = j.id + j.status; if (key === S.shown) return; S.shown = key;
  const photo = j.task_type === 'photo_edit';
  $('scrRef').innerHTML = photo ? `<img src="${esc(j.inputs.character_url)}" alt="Original">`
    : `<video src="${esc(j.inputs.reference_url)}" muted loop autoplay playsinline></video>`;
  $('outCap').textContent = photo ? 'Cleaned photo' : (j.inputs.audio ? 'Result, with the song' : 'Result');
  $('scrOut').innerHTML = j.status === 'succeeded'
    ? (photo ? `<img src="${esc(outUrl(j))}" alt="Cleaned">` : `<video src="${esc(outUrl(j))}" controls loop autoplay playsinline></video>`)
    : `<span class="empty">${['failed', 'cancelled'].includes(j.status) ? label(j.status) : 'Generating…'}</span>`;
  const links = [];
  if (j.status === 'succeeded' && !photo) {
    links.push(`<a href="${esc(outUrl(j))}" download>Download</a>`);
    if (j.inputs.compare) links.push(`<a href="/files/outputs/${esc(j.inputs.compare)}" target="_blank" rel="noopener">Side-by-side with the reference</a>`);
    if (j.inputs.test) links.push('Test passed. Press Generate to make the full length.');
  }
  if (j.inputs.finish_error) links.push('Finishing step failed: ' + esc(j.inputs.finish_error));
  $('monLinks').innerHTML = links.join(' · ');
}

$('jobs').addEventListener('click', e => {
  const li = e.target.closest('li[data-id]'); if (!li) return;
  S.sel = li.dataset.id; S.shown = ''; refresh();
});

boot().catch(e => { $('estimate').textContent = 'Could not reach the server: ' + e.message; });
}
