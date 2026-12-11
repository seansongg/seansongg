/* 3D: open a product's .glb, turn it, save angles as product photos (see-through) and make a turntable clip.
   The browser renders; the server only checks the file and assembles the frames. No credits. */
{
const { $, esc, api, uploadFile } = window.studio;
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
  return v.toBlob({ mimeType: 'image/png', idealAspect: false });
}

async function sendStills(shots) {
  const fd = new FormData();
  for (const [name, blob] of shots) { fd.append('frames', blob, 'angle.png'); fd.append('angles', name); }
  fd.append('background', bgValue());
  return api(`/api/models3d/${M3.model.id}/stills`, { method: 'POST', body: fd });
}

function busy(on, msg) {
  M3.busy = on;
  viewer().classList.toggle('m3-capture', on);
  for (const id of ['m3Snap', 'm3All', 'm3Turn']) $(id).disabled = on;
  $('m3Status').textContent = msg || '';
}

function addResults(items) {
  $('m3Out').insertAdjacentHTML('afterbegin', items.map(a => a.kind === 'video'
    ? `<figure><video src="${esc(a.url)}" controls muted loop playsinline></video><figcaption>${esc(t('Turntable'))} · <a href="${esc(a.url)}" download>${esc(t('Download'))}</a></figcaption></figure>`
    : `<figure class="m3-shot"><img src="${esc(a.url)}" alt="${esc(a.angle)}"><figcaption>${esc(t(a.angle))} · <a href="${esc(a.url)}" download>${esc(t('Download'))}</a> · <button type="button" class="linkbtn" data-use="${esc(a.id)}" data-url="${esc(a.url)}">${esc(t('Use in New images'))}</button></figcaption></figure>`).join(''));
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
}
