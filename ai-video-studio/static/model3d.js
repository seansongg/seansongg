/* 3D: open a product's .glb, turn it, save angles as product photos (see-through) and make a turntable clip.
   The browser renders; the server only checks the file and assembles the frames. No credits. */
{
const { $, esc, api, post, uploadFile } = window.studio;
const t = s => window.studioLang?.t ? window.studioLang.t(s) : s;
const M3 = { model: null, loaded: null, busy: false };
// camera angles as model-viewer orbits: around (theta), from above (phi), distance
const ANGLES = [
  ['Front', '0deg 80deg auto'], ['Three-quarter left', '-40deg 72deg auto'], ['Three-quarter right', '40deg 72deg auto'],
  ['Side', '90deg 80deg auto'], ['Back', '180deg 80deg auto'], ['From above', '0deg 25deg auto'],
];
const err = m => { $('m3Err').textContent = m || ''; $('m3Err').hidden = !m; };
const viewer = () => $('m3View');
const frame = () => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)));

function loadViewer() {          // the viewer library is about 1 MB: only fetched when the 3D screen is opened
  if (!M3.loaded) M3.loaded = new Promise((res, rej) => {
    if (customElements.get('model-viewer')) return res();
    const s = document.createElement('script'); s.type = 'module'; s.src = '/static/vendor/model-viewer.min.js';
    s.onload = () => customElements.whenDefined('model-viewer').then(res); s.onerror = () => rej(new Error(t('The 3D viewer could not load.')));
    document.head.appendChild(s);
  });
  return M3.loaded;
}
window.m3Open = () => loadViewer().catch(e => err(e.message));

function describe(a) {
  const s = a.size_m ? a.size_m.map(x => (x * 100).toFixed(1)).join(' × ') + ' cm' : '';
  return [a.parts + ' ' + t(a.parts === 1 ? 'part' : 'parts'), Number(a.triangles).toLocaleString() + ' ' + t('triangles'), s]
    .filter(Boolean).join(' · ');
}

async function show(a) {
  await loadViewer();
  M3.model = a;
  const v = viewer();
  v.src = a.url; v.cameraOrbit = ANGLES[0][1];
  $('m3Info').textContent = describe(a);
  $('m3Stage').hidden = false;
  await new Promise(r => { const done = () => { v.removeEventListener('load', done); r(); }; v.addEventListener('load', done); });
}

$('m3File').addEventListener('change', async e => {
  const f = e.target.files[0]; e.target.value = ''; if (!f) return;
  err('');
  try { await show(await uploadFile(f)); } catch (x) { err(x.message); }
});

$('m3Demo').addEventListener('click', async () => {
  err('');
  try { await show(await api('/api/models3d/demo', { method: 'POST' })); } catch (x) { err(x.message); }
});

$('m3Angles').innerHTML = ANGLES.map(([name], i) => `<button type="button" class="btn ghost" data-a="${i}">${esc(t(name))}</button>`).join('');
$('m3Angles').addEventListener('click', e => {
  const b = e.target.closest('button[data-a]'); if (!b) return;
  viewer().cameraOrbit = ANGLES[b.dataset.a][1];
});

const bgValue = () => $('m3Bg').value;     // "none" or a #colour
function paintBg() { viewer().style.background = bgValue() === 'none' ? '' : bgValue(); }
$('m3Bg').addEventListener('change', paintBg);

async function snap() {
  const v = viewer();
  await frame(); await frame();
  const o = v.getCameraOrbit();
  const blob = await v.toBlob({ mimeType: 'image/png', idealAspect: false });
  blob.orbit = { theta: o.theta * 180 / Math.PI, phi: o.phi * 180 / Math.PI };
  return blob;
}
M3.orbits = {};                 // saved angle id -> the camera it was saved from (to re-save it at another height)

async function sendStills(shots) {
  const fd = new FormData();
  for (const [name, blob] of shots) { fd.append('frames', blob, 'angle.png'); fd.append('angles', name); }
  fd.append('background', bgValue());
  const r = await api(`/api/models3d/${M3.model.id}/stills`, { method: 'POST', body: fd });
  r.stills.forEach((a, i) => { if (shots[i][1].orbit) M3.orbits[a.id] = shots[i][1].orbit; });
  return r;
}

function busy(on, msg) {
  M3.busy = on;
  viewer().classList.toggle('m3-capture', on);
  // saved pictures carry no shadow of their own: placing them in a scene adds one that fits it (app/place.py)
  viewer().shadowIntensity = on ? 0 : 1;
  for (const id of ['m3Snap', 'm3All', 'm3Turn']) $(id).disabled = on;
  $('m3Status').textContent = msg || '';
}

function addResults(items) {
  $('m3Out').insertAdjacentHTML('afterbegin', items.map(a => a.kind === 'video'
    ? `<figure><video src="${esc(a.url)}" controls muted loop playsinline></video><figcaption>${esc(t('Turntable'))} · <a href="${esc(a.url)}" download>${esc(t('Download'))}</a></figcaption></figure>`
    : `<figure class="m3-shot"><img src="${esc(a.url)}" alt="${esc(a.angle)}"><figcaption>${esc(t(a.angle))} · <a href="${esc(a.url)}" download>${esc(t('Download'))}</a> · <button type="button" class="linkbtn" data-use="${esc(a.id)}" data-url="${esc(a.url)}">${esc(t('Use in New images'))}</button> · <button type="button" class="linkbtn" data-place="${esc(a.id)}">${esc(t('Place in a scene'))}</button></figcaption></figure>`).join(''));
}
$('m3Out').addEventListener('click', e => {
  const b = e.target.closest('button[data-use]'); if (!b) return;
  window.studioUseRef?.({ id: b.dataset.use, url: b.dataset.url });
});

$('m3Snap').addEventListener('click', async () => {
  if (!M3.model || M3.busy) return;
  busy(true, t('Saving this angle…')); err('');
  try { await frame(); addResults((await sendStills([['Chosen angle', await snap()]])).stills); }
  catch (x) { err(x.message); } finally { busy(false); }
});

$('m3All').addEventListener('click', async () => {
  if (!M3.model || M3.busy) return;
  busy(true, t('Saving six angles…')); err('');
  const v = viewer(), keep = v.cameraOrbit, shots = [];
  try {
    for (const [name, orbit] of ANGLES) { v.cameraOrbit = orbit; v.jumpCameraToGoal(); shots.push([name, await snap()]); }
    addResults((await sendStills(shots)).stills);
  } catch (x) { err(x.message); } finally { v.cameraOrbit = keep; busy(false); }
});

$('m3Turn').addEventListener('click', async () => {
  if (!M3.model || M3.busy) return;
  const secs = Number($('m3Secs').value), fps = 12, n = secs * fps;
  const v = viewer(), keep = v.cameraOrbit, fd = new FormData();
  const phi = $('m3Tilt').value;
  busy(true); err('');
  try {
    for (let i = 0; i < n; i++) {
      $('m3Status').textContent = t('Rendering the turn…') + ` ${i + 1}/${n}`;
      v.cameraOrbit = `${(360 * i / n).toFixed(2)}deg ${phi} auto`; v.jumpCameraToGoal();
      fd.append('frames', await snap(), `f${i}.png`);
    }
    $('m3Status').textContent = t('Making the clip…');
    fd.append('fps', fps); fd.append('background', bgValue() === 'none' ? '#ffffff' : bgValue());
    addResults([await api(`/api/models3d/${M3.model.id}/turntable`, { method: 'POST', body: fd })]);
  } catch (x) { err(x.message); } finally { v.cameraOrbit = keep; busy(false); }
});

/* ---------- place a saved angle in a scene ---------- */
const PL = { product: null, bg: null, x: 0.5, y: 0.8, timer: 0, seq: 0, bgs: [] };
const plMsg = m => { $('m3PlaceMsg').textContent = m || ''; };
const VIEW_NAMES = { 'eye level': 'eye level', 'a little above': 'a little above', above: 'above', 'high above': 'high above' };
async function plCamera() {
  PL.cam = null; $('m3Cam').hidden = true;
  if (!PL.bg) return;
  try { PL.cam = await api(`/api/place/camera?background=${encodeURIComponent(PL.bg)}&foot=${PL.y.toFixed(3)}`); } catch { return; }
  const saved = M3.orbits[PL.product];
  const diff = saved ? Math.round(saved.phi - PL.cam.phi) : null;
  let txt = `${t('This background looks shot from')} ${t(VIEW_NAMES[PL.cam.view] || PL.cam.view)} (${PL.cam.phi}°).`;
  if (diff != null) txt += ' ' + (Math.abs(diff) <= 6 ? t('The saved angle matches.') : `${t('The saved angle is')} ${Math.round(saved.phi)}°.`);
  $('m3CamText').textContent = txt;
  $('m3CamMatch').hidden = !(saved && M3.model && Math.abs(diff) > 6);
  $('m3Cam').hidden = false;
}
$('m3CamMatch').addEventListener('click', async () => {
  const saved = M3.orbits[PL.product]; if (!saved || !PL.cam || M3.busy) return;
  const v = viewer(), keep = v.cameraOrbit;
  busy(true, t('Saving the angle from the matching height…'));
  try {
    v.cameraOrbit = `${saved.theta.toFixed(2)}deg ${PL.cam.phi}deg auto`; v.jumpCameraToGoal();
    const r = await sendStills([['Matched to the background', await snap()]]);
    addResults(r.stills);
    PL.product = r.stills[0].id; plPreview(); plCamera();
  } catch (x) { plMsg(x.message); } finally { v.cameraOrbit = keep; busy(false); }
});
function drawBgs() {
  $('m3Bgs').innerHTML = PL.bgs.map(b => `<button type="button" data-bg="${esc(b.id)}" aria-pressed="${b.id === PL.bg}" title="${esc(t(b.name || 'Picture'))}"><img src="${esc(b.url)}" alt="${esc(t(b.name || 'Picture'))}"></button>`).join('');
}
async function loadBgs() {
  const demo = (await api('/api/place/demo-backgrounds', { method: 'POST' })).backgrounds;
  // finished pictures from the library (generated backgrounds), newest first
  const made = (window.studio.S.jobs || []).filter(j => j.status === 'succeeded' && j.task_type === 'image_gen' && j.inputs?.result_asset)
    .slice(0, 12).map(j => ({ id: j.inputs.result_asset.id, url: j.inputs.result_asset.url, name: 'Generated picture' }));
  const extra = PL.bgs.filter(b => b.uploaded);
  PL.bgs = [...extra, ...made, ...demo];
  if (!PL.bg || !PL.bgs.some(b => b.id === PL.bg)) PL.bg = PL.bgs[0]?.id;
  drawBgs();
}
function plBody(preview) {
  return { product: PL.product, background: PL.bg, x: PL.x, y: PL.y, height: Number($('m3Size').value),
    shadow: $('m3Shadow').value, light: $('m3Light').value, preview };
}
function plPreview() {
  clearTimeout(PL.timer);
  PL.timer = setTimeout(async () => {
    if (!PL.product || !PL.bg) return;
    const n = ++PL.seq;
    try { const r = await post('/api/place', plBody(true)); if (n === PL.seq) { $('m3PlaceImg').src = r.image; plMsg(''); } }
    catch (x) { if (n === PL.seq) plMsg(x.message); }
  }, 120);
}
window.m3Place = async id => {
  PL.product = id; $('m3Place').hidden = false; plMsg(t('Loading backgrounds…'));
  try { await loadBgs(); plMsg(''); plPreview(); plCamera(); } catch (x) { plMsg(x.message); }
  $('m3Place').scrollIntoView({ behavior: 'smooth', block: 'start' });
};
$('m3Out').addEventListener('click', e => { const b = e.target.closest('button[data-place]'); if (b) window.m3Place(b.dataset.place); });
$('m3Bgs').addEventListener('click', e => { const b = e.target.closest('button[data-bg]'); if (!b) return; PL.bg = b.dataset.bg; drawBgs(); plPreview(); plCamera(); });
$('m3PlaceImg').addEventListener('click', e => {
  const r = e.currentTarget.getBoundingClientRect();
  PL.x = Math.min(1, Math.max(0, (e.clientX - r.left) / r.width)); PL.y = Math.min(1, Math.max(0, (e.clientY - r.top) / r.height));
  plPreview(); plCamera();          // the camera height is read at the spot where the product stands
});
for (const id of ['m3Size', 'm3Shadow', 'm3Light']) $(id).addEventListener('input', plPreview);
$('m3BgFile').addEventListener('change', async e => {
  const f = e.target.files[0]; e.target.value = ''; if (!f) return;
  try { const a = await uploadFile(f); PL.bgs.unshift({ id: a.id, url: a.url, name: f.name, uploaded: true }); PL.bg = a.id; drawBgs(); plPreview(); plCamera(); }
  catch (x) { plMsg(x.message); }
});
$('m3BgMake').addEventListener('click', () => {
  // only opens New images with a starting prompt: the price shows there, nothing is spent from here
  window.studioBackgroundPrompt?.(t('An empty surface in the foreground with clear space in the middle, nothing standing on it. Describe the place and light here:') + ' ');
});
$('m3PlaceSave').addEventListener('click', async () => {
  if (!PL.product || !PL.bg) return;
  $('m3PlaceSave').disabled = true; plMsg(t('Saving the full-size picture…'));
  try {
    const a = await post('/api/place', plBody(false));
    plMsg('');
    $('m3Out').insertAdjacentHTML('afterbegin', `<figure class="m3-shot"><img src="${esc(a.url)}" alt="${esc(t('Placed in a scene'))}"><figcaption>${esc(t('Placed in a scene'))} · <a href="${esc(a.url)}" download>${esc(t('Download'))}</a> · <button type="button" class="linkbtn" data-use="${esc(a.id)}" data-url="${esc(a.url)}">${esc(t('Use in New images'))}</button></figcaption></figure>`);
  } catch (x) { plMsg(x.message); } finally { $('m3PlaceSave').disabled = false; }
});
}
