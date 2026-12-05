{
const $ = id => document.getElementById(id);
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
let CFG = null, JOBS = [], SEL = null, refSeconds = null, task = 'performance';

async function api(path, opts) {
  const r = await fetch(path, opts);
  const body = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(body.detail || `Request failed (${r.status})`);
  return body;
}

async function boot() {
  CFG = await api('/api/config');
  const b = CFG.brand;
  $('brandName').textContent = b.name; $('brandTag').textContent = b.tagline; document.title = b.name;
  document.documentElement.style.setProperty('--brand', b.primary);
  document.documentElement.style.setProperty('--accent', b.accent);

  $('taskTabs').innerHTML = Object.entries(CFG.tasks).map(([id, t]) => {
    const wired = CFG.providers.some(p => p.tasks.includes(id) && p.id !== 'mock');
    return `<button type="button" data-task="${esc(id)}" aria-pressed="${id === task}" ${id === 'performance' ? '' : 'disabled title="Adapter not connected yet"'}>${esc(t.label)}${wired || id === 'performance' ? '' : ' · soon'}</button>`;
  }).join('');

  $('ratio').innerHTML = CFG.ratios.map(r => `<option value="${esc(r)}">${esc(r.replace(':', ' × '))}</option>`).join('');
  $('provider').innerHTML = '<option value="auto">Auto</option>' + CFG.providers
    .filter(p => p.tasks.includes(task))
    .map(p => `<option value="${esc(p.id)}" ${p.available ? '' : 'disabled'}>${esc(p.name)}${p.available ? '' : ' (not set up)'}</option>`).join('');
  await refresh();
  setInterval(refresh, 4000);
}

function preview(input, box, isRef) {
  const f = input.files[0];
  box.innerHTML = '';
  box.classList.toggle('has', !!f);
  if (!f) { if (isRef) { refSeconds = null; estimate(); } return; }
  const url = URL.createObjectURL(f);
  if (f.type.startsWith('video')) {
    const v = Object.assign(document.createElement('video'), { src: url, muted: true, loop: true, autoplay: true, playsInline: true });
    if (isRef) v.onloadedmetadata = () => { refSeconds = v.duration; estimate(); };
    box.append(v);
  } else {
    box.append(Object.assign(document.createElement('img'), { src: url, alt: 'Selected person' }));
  }
}

async function estimate() {
  const el = $('estimate');
  if (!refSeconds) { el.textContent = 'Add a reference video to see the cost.'; return; }
  try {
    const e = await api(`/api/estimate?task_type=${task}&provider=${encodeURIComponent($('provider').value)}&seconds=${refSeconds.toFixed(2)}`);
    const warn = refSeconds < 3 || refSeconds > 30 ? ' The reference must be 3 to 30 seconds.' : '';
    el.innerHTML = `<b>${e.usd == null ? '–' : '$' + e.usd.toFixed(2)}</b> · ${refSeconds.toFixed(1)} s on ${esc(e.provider_name)}` +
      (e.credits ? ` · ${Math.round(e.credits)} credits` : '') + `<br>${esc(e.note)}${esc(warn)}`;
  } catch (err) { el.textContent = err.message; }
}

for (const [inp, box, ref] of [['character', 'charPreview', false], ['reference', 'refPreview', true]]) {
  $(inp).addEventListener('change', () => preview($(inp), $(box), ref));
  const drop = $(inp).closest('.drop');
  drop.addEventListener('dragover', e => { e.preventDefault(); drop.classList.add('over'); });
  drop.addEventListener('dragleave', () => drop.classList.remove('over'));
  drop.addEventListener('drop', () => drop.classList.remove('over'));
}
$('expression_intensity').addEventListener('input', e => { $('exprOut').textContent = e.target.value; });
$('provider').addEventListener('change', estimate);

$('form').addEventListener('submit', async e => {
  e.preventDefault();
  const err = $('formErr'); err.hidden = true;
  const fd = new FormData();
  fd.append('task_type', task);
  fd.append('provider', $('provider').value);
  fd.append('character', $('character').files[0]);
  fd.append('reference', $('reference').files[0]);
  fd.append('body_control', $('body_control').checked);
  fd.append('expression_intensity', $('expression_intensity').value);
  fd.append('ratio', $('ratio').value);
  fd.append('project_code', $('project_code').value.trim());
  $('go').disabled = true; $('go').textContent = 'Uploading…';
  try {
    const job = await api('/api/jobs', { method: 'POST', body: fd });
    SEL = job.id;
    await refresh();
  } catch (x) { err.textContent = x.message; err.hidden = false; }
  $('go').disabled = false; $('go').textContent = 'Generate';
});

const label = s => ({ queued: 'Queued', running: 'Generating', succeeded: 'Done', failed: 'Failed', cancelled: 'Cancelled' }[s] || s);
const when = iso => new Date(iso).toLocaleString([], { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' });

async function refresh() {
  try { JOBS = await api('/api/jobs'); } catch { return; }
  if (!SEL && JOBS[0]) SEL = JOBS[0].id;
  $('jobs').innerHTML = JOBS.length ? JOBS.map(j => {
    const pct = j.status === 'running' ? ` ${Math.round((j.progress || 0) * 100)}%` : '';
    const thumb = j.output_path ? `<video src="/files/outputs/${esc(j.output_path)}" muted preload="metadata"></video>`
      : (j.inputs.character_type === 'image' ? `<img src="${esc(j.inputs.character_url)}" alt="">` : '');
    return `<li data-id="${esc(j.id)}" class="${j.id === SEL ? 'sel' : ''}"><span class="thumb">${thumb}</span>
      <span><b class="st-${esc(j.status)}">${label(j.status)}${pct}</b><small>${esc(j.model)} · ${j.est_seconds ? j.est_seconds.toFixed(1) + ' s' : ''}</small><small>${when(j.created_at)}</small></span></li>`;
  }).join('') : '<li class="none">Nothing generated yet.</li>';
  showMonitor();
}

let shown = '';
function showMonitor() {
  const j = JOBS.find(x => x.id === SEL);
  if (!j) return;
  const st = $('monStatus');
  st.className = 'status st-' + j.status;
  st.textContent = label(j.status) + (j.status === 'running' ? ` ${Math.round((j.progress || 0) * 100)}%` : '');
  $('monBar').hidden = j.status !== 'running';
  $('monBarFill').style.width = `${Math.round((j.progress || 0) * 100)}%`;
  const cost = j.est_usd != null ? ` · est. $${Number(j.est_usd).toFixed(2)}` : '';
  $('monMeta').textContent = `${j.id} · ${j.provider} / ${j.model}${cost}${j.project_code ? ' · ' + j.project_code : ''}${j.error ? ' · ' + j.error : ''}`;
  const key = j.id + j.status;
  if (key === shown) return;   // don't restart videos on every poll
  shown = key;
  $('scrRef').innerHTML = `<video src="${esc(j.inputs.reference_url)}" muted loop autoplay playsinline></video>`;
  $('scrOut').innerHTML = j.output_path
    ? `<video src="/files/outputs/${esc(j.output_path)}" controls loop autoplay playsinline></video>`
    : `<span class="empty">${j.status === 'failed' || j.status === 'cancelled' ? label(j.status) : 'Generating…'}</span>`;
}

$('jobs').addEventListener('click', e => {
  const li = e.target.closest('li[data-id]');
  if (!li) return;
  SEL = li.dataset.id; shown = '';
  refresh();
});

boot().catch(e => { $('estimate').textContent = 'Could not reach the server: ' + e.message; });
}
