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
    // full-size captures: the viewer drops its render scale on slow frames (to 0.5), and toBlob then saved small,
    // cropped pictures (seen in software rendering, 2026-12-11)
    const ready = () => { try { customElements.get('model-viewer').minimumRenderScale = 1; } catch {} res(); };
    if (customElements.get('model-viewer')) return ready();
    const s = document.createElement('script'); s.type = 'module'; s.src = '/static/vendor/model-viewer.min.js';
    s.onload = () => customElements.whenDefined('model-viewer').then(ready); s.onerror = () => rej(new Error(t('The 3D viewer could not load.')));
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

/* ---------- the scene's light: four renders of one angle (app/scenelight.py, app/relight.py) ---------- */
const ZOOM = 2.2;                       // the mirror camera's lens is this much wider, so the reflection fits
const q5 = v => Math.round(v / 5) * 5;
M3.lights = {};                         // lit still id -> {lightset, choice, base: the still it was lit from}
function envReady(v, url) {
  if (v.environmentImage === url) return Promise.resolve();
  return new Promise((res, rej) => {
    const done = () => { clearTimeout(tm); v.removeEventListener('environment-change', done); res(); };
    const tm = setTimeout(() => { v.removeEventListener('environment-change', done); rej(new Error(t('The light could not be loaded.'))); }, 15000);
    v.addEventListener('environment-change', done);
    v.environmentImage = url;
  });
}
function emissive(v, off) {             // a glowing part would be counted twice when the two renders are mixed
  for (const m of v.model?.materials || []) {
    try {
      if (off) { m._keepEmissive = m.emissiveFactor; m.setEmissiveFactor([0, 0, 0]); }
      else if (m._keepEmissive) m.setEmissiveFactor(m._keepEmissive);
    } catch {}
  }
}
async function renderLightSet(theta, phi, az, el) {
  const v = viewer();
  const keep = { orbit: v.cameraOrbit, target: v.cameraTarget, fov: v.fieldOfView, maxFov: v.maxFieldOfView, maxOrbit: v.maxCameraOrbit };
  const out = {};
  let pinned = null;
  try {
    v.cameraOrbit = `${theta}deg ${phi}deg auto`; v.jumpCameraToGoal(); await frame();
    const o = v.getCameraOrbit(), fov = v.getFieldOfView(), c = v.getBoundingBoxCenter(), dm = v.getDimensions(), tg = v.getCameraTarget();
    pinned = { orbit: `${o.theta}rad ${o.phi}rad ${o.radius}m`, fov: `${fov}deg`, target: `${tg.x}m ${tg.y}m ${tg.z}m` };
    v.cameraOrbit = pinned.orbit; v.fieldOfView = pinned.fov; v.cameraTarget = pinned.target; v.jumpCameraToGoal();
    await envReady(v, 'neutral'); v.exposure = 1;
    out.today = await snap();
    const keyUrl = az == null ? null : `/api/place/light/${q5(az)}/${q5(el)}/${q5(theta)}.hdr`;
    if (keyUrl) { emissive(v, true); await envReady(v, keyUrl); out.key = await snap(); }
    // the camera mirrored in the surface the product stands on, with a wider lens: flipped, it lines up underneath
    const ground = c.y - dm.y / 2;
    v.maxCameraOrbit = 'Infinity 180deg auto'; v.maxFieldOfView = '120deg';
    v.cameraTarget = `${tg.x}m ${2 * ground - tg.y}m ${tg.z}m`;
    v.fieldOfView = `${2 * Math.atan(ZOOM * Math.tan(fov * Math.PI / 360)) * 180 / Math.PI}deg`;
    v.cameraOrbit = `${o.theta}rad ${Math.PI - o.phi}rad ${o.radius}m`; v.jumpCameraToGoal();
    if (keyUrl) { out.mirror_key = await snap(); emissive(v, false); await envReady(v, 'neutral'); }
    out.mirror_today = await snap();
    return out;
  } finally {
    emissive(v, false);
    if (pinned) { v.cameraOrbit = pinned.orbit; v.fieldOfView = pinned.fov; v.cameraTarget = pinned.target; }
    v.maxCameraOrbit = keep.maxOrbit; v.maxFieldOfView = keep.maxFov;
    v.cameraTarget = keep.target; v.fieldOfView = keep.fov; v.cameraOrbit = keep.orbit;
    // the mirror pass's wider lens limit left the automatic distance shorter: the next light set was rendered zoomed in
    // and cropped (2026-12-11). Frame the model again from scratch
    try { await v.updateFraming(); } catch {}
    v.jumpCameraToGoal();
    try { await envReady(v, 'neutral'); } catch {}
    v.exposure = 1;
  }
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
  if (lit()) { await matchLight({ theta: saved.theta, phi: PL.cam.phi }); plCamera(); return; }
  const v = viewer(), keep = v.cameraOrbit;
  busy(true, t('Saving the angle from the matching height…'));
  try {
    v.cameraOrbit = `${saved.theta.toFixed(2)}deg ${PL.cam.phi}deg auto`; v.jumpCameraToGoal();
    const r = await sendStills([['Matched to the background', await snap()]]);
    addResults(r.stills);
    PL.product = r.stills[0].id; plPreview(); plCamera();
  } catch (x) { plMsg(x.message); } finally { v.cameraOrbit = keep; busy(false); }
});
const lit = () => M3.lights[PL.product];
async function plLight() {
  PL.light = null; $('m3LightLine').hidden = true; $('m3ReflHint').hidden = true;
  if (!PL.bg) return;
  try { PL.light = await api(`/api/place/light?background=${encodeURIComponent(PL.bg)}&x=${PL.x.toFixed(3)}&y=${PL.y.toFixed(3)}`); } catch { return; }
  const L = PL.light, sel = $('m3LightFrom'), was = sel.value;
  sel.innerHTML = L.options.map(o => `<option value="${esc(o.value)}"${o.value === 'auto' && !L.clear ? ' disabled' : ''}>${esc(t(o.label))}</option>`).join('');
  if ([...sel.options].some(o => o.value === was && !o.disabled)) sel.value = was;
  else sel.value = L.clear ? 'auto' : ({ left: 'left', right: 'right', behind: 'behind-left', above: 'above' }[L.light_word] || 'front-left');
  let txt = L.clear ? `${t(L.says)} ${t('(read from the background).')}` : t('No clear light direction in this picture: choose where the light comes from.');
  if (!L.clear && L.light_word) txt += ` ${t('The description says from the')} ${t(L.light_word)}.`;
  $('m3LightText').textContent = txt;
  $('m3LightMatch').disabled = !M3.model;
  $('m3LightMatch').title = M3.model ? '' : t('Open the 3D file to match the light');
  $('m3LightLine').hidden = false;
  if (L.gloss?.suggest && $('m3Refl').value === 'none') {
    const w = L.gloss.why, why = w.endsWith(' in the description') ? `${t('the description says')} "${w.split(' ')[0]}"` : t(w);
    $('m3ReflHintText').textContent = `${t('This surface looks polished')} (${why}): ${t('add a faint reflection?')}`;
    $('m3ReflHint').hidden = false;
  }
  plControls();
}
function plControls() {                 // the reflection is rendered from below the surface: only on a lit still
  $('m3Refl').disabled = !lit();
  $('m3Refl').title = lit() ? '' : t('Match the light first');
}
async function matchLight(orbit) {
  if (!M3.model || M3.busy || !PL.light) return;
  const base = lit()?.base || PL.product;
  const saved = orbit || M3.orbits[PL.product] || M3.orbits[base];
  if (!saved) { plMsg(t('Save the angle from the 3D view first.')); return; }
  const choice = $('m3LightFrom').value;
  if (choice === 'studio') {            // back to the still as it was saved: its exact pixels
    PL.product = base; plControls(); plPreview(); return;
  }
  const opt = choice === 'auto' ? PL.light.auto : PL.light.options.find(o => o.value === choice);
  if (!opt) { plMsg(t('No clear light direction in this picture: choose where the light comes from.')); return; }
  busy(true, t('Rendering the scene\'s light…')); plMsg('');
  try {
    const r = await renderLightSet(saved.theta, saved.phi, opt.az, opt.el);
    const fd = new FormData();
    for (const k of ['today', 'key', 'mirror_today', 'mirror_key']) if (r[k]) fd.append(k, r[k], `${k}.png`);
    const f = { theta: saved.theta, phi: saved.phi, zoom: ZOOM, choice, contrast: $('m3Contrast').value, light: $('m3Light').value,
      background: PL.bg, x: PL.x, y: PL.y, az: opt.az, el: opt.el };
    for (const [k, val] of Object.entries(f)) fd.append(k, val);
    const res = await api(`/api/models3d/${M3.model.id}/lightset`, { method: 'POST', body: fd });
    const still = res.still;
    addResults([{ ...still, angle: still.angle }]);
    M3.orbits[still.id] = saved; M3.lights[still.id] = { lightset: res.lightset, choice, base };
    PL.product = still.id; plControls(); plPreview();
    const notes = (res.info?.notes || []).map(n => t(n)).join(' · ');
    plMsg(`${t('Lit to match the background')} · ${t(res.says)}${notes ? ' · ' + notes : ''}`);
  } catch (x) { plMsg(x.message); } finally { busy(false); }
}
$('m3LightMatch').addEventListener('click', () => matchLight());
$('m3LightFrom').addEventListener('change', () => { if (lit()) matchLight(); });
$('m3ReflYes').addEventListener('click', () => {
  if (!lit()) { plMsg(t('Match the light first')); return; }
  $('m3Refl').value = 'faint'; $('m3ReflHint').hidden = true; plPreview();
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
  const L = lit();
  return { product: PL.product, background: PL.bg, x: PL.x, y: PL.y, height: Number($('m3Size').value),
    shadow: $('m3Shadow').value, light: $('m3Light').value, preview, lightset: L ? L.lightset : null,
    contrast: $('m3Contrast').value, stops: Number($('m3Bright').value), reflection: L ? $('m3Refl').value : 'none' };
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
  try { await loadBgs(); plMsg(''); plPreview(); plCamera(); plLight(); } catch (x) { plMsg(x.message); }
  $('m3Place').scrollIntoView({ behavior: 'smooth', block: 'start' });
};
$('m3Out').addEventListener('click', e => { const b = e.target.closest('button[data-place]'); if (b) window.m3Place(b.dataset.place); });
$('m3Bgs').addEventListener('click', e => { const b = e.target.closest('button[data-bg]'); if (!b) return; PL.bg = b.dataset.bg; drawBgs(); plPreview(); plCamera(); plLight(); });
$('m3PlaceImg').addEventListener('click', e => {
  const r = e.currentTarget.getBoundingClientRect();
  PL.x = Math.min(1, Math.max(0, (e.clientX - r.left) / r.width)); PL.y = Math.min(1, Math.max(0, (e.clientY - r.top) / r.height));
  plPreview(); plCamera(); plLight();     // the camera height and the light are read where the product stands
});
// these only change how the stored renders are mixed and placed: no re-render
for (const id of ['m3Size', 'm3Shadow', 'm3Light', 'm3Contrast', 'm3Bright', 'm3Refl']) $(id).addEventListener('input', plPreview);
$('m3BgFile').addEventListener('change', async e => {
  const f = e.target.files[0]; e.target.value = ''; if (!f) return;
  try { const a = await uploadFile(f); PL.bgs.unshift({ id: a.id, url: a.url, name: f.name, uploaded: true }); PL.bg = a.id; drawBgs(); plPreview(); plCamera(); plLight(); }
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
