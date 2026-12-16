{
const $ = id => document.getElementById(id);
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const fmt = s => `${Number(s || 0).toFixed(1)} s`;
const S = { cfg: null, jobs: [], sel: null, char: null, charOrig: null, ref: null, crop: null, editJob: null, shown: '' };

// a stopped server or a dropped connection showed the browser's own "Failed to fetch", in English only (2026-12-12)
const OFFLINE = "Can't reach the studio server. Check that it is running and this computer is online, then try again.";
async function api(path, opts) {
  let r;
  try { r = await fetch(path, opts); } catch { throw new Error(OFFLINE); }
  const body = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(typeof body.detail === 'string' ? body.detail : (body.detail?.[0]?.msg ? formMsg(body.detail[0]) : `Request failed (${r.status})`));
  return body;
}
// a form check from the server ("String should have at least 3 characters"), in words the page translates
function formMsg(d) {
  const m = String(d.msg || ''), n = m.match(/at (least|most) (\d+) (characters?|items?)/);
  if (n) return `${n[1] === 'least' ? 'Too short: at least' : 'Too long: at most'} ${n[2]} ${n[3].startsWith('char') ? 'characters' : 'items'}.`;
  return m === 'Field required' ? 'Something required is missing.' : 'A value in the form is not valid: please check it.';
}
const post = (path, data) => api(path, { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify(data) });

const ICONS = (() => {
  const svg = d => `<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">${d}</svg>`;
  return {
    timeline: svg('<rect x="3" y="5" width="18" height="4" rx="1"/><rect x="3" y="11" width="11" height="3" rx="1"/><rect x="3" y="16" width="15" height="3" rx="1"/><path d="M16 3v18"/>'),
    canvas: svg('<circle cx="6" cy="6" r="2.5"/><circle cx="18" cy="8" r="2.5"/><circle cx="9" cy="18" r="2.5"/><path d="M8.3 7l7.3.7M16.6 10.1 10.6 16M6.6 8.4l1.8 7.2"/>'),
    templates: svg('<rect x="3" y="3" width="7" height="7" rx="1.5"/><rect x="14" y="3" width="7" height="7" rx="1.5"/><rect x="3" y="14" width="7" height="7" rx="1.5"/><path d="M17.5 14v7M14 17.5h7"/>'),
    performance: svg('<circle cx="12" cy="4.5" r="2"/><path d="M12 7v6l-3 7M12 13l3 7M7 10l5-2 5 2"/>'),
    image_gen: svg('<rect x="3" y="4" width="18" height="16" rx="2"/><circle cx="9" cy="10" r="1.8"/><path d="m21 16-5-5-8 9"/>'),
    audio: svg('<path d="M4 10v4M8 6v12M12 3v18M16 7v10M20 10v4"/>'),
    text_to_video: svg('<rect x="3" y="5" width="13" height="14" rx="2"/><path d="m16 10 5-3v10l-5-3"/>'),
    video_edit: svg('<path d="M4 20h4L19 9l-4-4L4 16z"/><path d="m13.5 6.5 4 4"/>'),
    model3d: svg('<path d="M12 3 20 7.5v9L12 21l-8-4.5v-9z"/><path d="M12 12 20 7.5M12 12 4 7.5M12 12v9"/>'),
    office: svg('<rect x="3" y="4" width="18" height="16" rx="1"/><path d="M3 10h7V4M14 4v6h7M8 15h3M14 15h3M12 20v-3"/>'),
    default: svg('<circle cx="12" cy="12" r="8"/>'),
  };
})();

async function boot() {
  S.cfg = await api('/api/config');
  // the app is always the studio (Aurum); the brand kit is the client brand the films are for (2026-12-09)
  const st = S.cfg.studio || S.cfg.brand;
  $('brandName').textContent = st.name; $('brandTag').textContent = st.tagline || ''; document.title = st.name;
  document.documentElement.style.setProperty('--brand', st.primary);
  document.documentElement.style.setProperty('--accent', st.accent);
  $('taskTabs').innerHTML = Object.entries(S.cfg.tasks).filter(([, t]) => !t.hidden).map(([id, t]) =>
    `<button type="button" data-mode="${esc(id)}" aria-pressed="false"><i class="ico" aria-hidden="true">${ICONS[id] || ICONS.default}</i><span>${esc(t.label)}</span></button>`).join('');
  $('taskTabs').addEventListener('click', e => { const b = e.target.closest('button[data-mode]'); if (b) setMode(b.dataset.mode); });
  fillProviders('genProvider', 'text_to_video'); fillProviders('editProvider', 'video_edit'); fillProviders('imgProvider', 'image_gen');
  imgOptions();
  genOptions(); editEstimate();
  const m = (location.hash || '').slice(1);
  audSetup();
  tplSetup();
  loadKits();
  setMode({ timeline: 'timeline', canvas: 'canvas', templates: 'templates', dance: 'performance', images: 'image_gen', generate: 'text_to_video', edit: 'video_edit', audio: 'audio' }[m] || 'templates');
  $('provider').innerHTML = '<option value="auto">Auto</option>' + S.cfg.providers.filter(p => p.tasks.includes('performance'))
    .map(p => `<option value="${esc(p.id)}" ${p.available ? '' : 'disabled'}>${esc(p.name)}${p.available ? '' : ' (not set up)'}</option>`).join('');
  await refresh();
  setInterval(refresh, 4000);
  // a notification's link opens that sign-off (2026-12-12)
  if (m.startsWith('signoff=run_')) openApproval(decodeURIComponent(m.slice(8))).catch(() => {});
}

/* ---------- modes ---------- */
const MODES = {
  timeline: { form: 'tlForm', title: 'Timeline', hash: 'timeline',
    hint: 'Put clips in order and trim them, add music, voice lines and captions, then make the video in one shape. Made on this computer: free.' },
  model3d: { form: 'm3Form', title: '3D', hash: '3d',
    hint: "Open a product's 3D file, turn it, and save exact angles as see-through product photos or a turntable clip. Made on this computer: free." },
  office: { form: 'opForm', title: 'Office plan', hash: 'office',
    hint: 'Type the size, the teams and the rooms: the plan is drawn to scale, with who sits where. Drag to adjust. Made on this computer: free.' },
  canvas: { form: 'cvForm', title: 'Canvas', hash: 'canvas',
    hint: 'Put pictures, words and generations on a board and join them with lines. Branch from any result; every card keeps what it made.' },
  templates: { form: 'tplForm', title: 'Templates', hash: 'templates',
    hint: 'Pick a finished flow, fill a few fields and it runs every step on its own: shots, edit, sound, formats. Each step lands in the library, so you can redo any part.' },
  audio: { form: 'audForm', title: 'Audio', hash: 'audio',
    hint: 'Voiceovers in 49 voices, music and sound effects. Mix them onto any clip from the Sound button in the monitor.' },
  image_gen: { form: 'imgForm', title: 'New images', hash: 'images',
    hint: 'Explore an idea four images at a time, keep products and people consistent with references, then vary, upscale or animate the best.' },
  performance: { form: 'form', title: 'New dance video', hash: 'dance',
    hint: 'A photo of a person plus a reference dance video. The person performs the reference moves, with the song.' },
  text_to_video: { form: 'genForm', title: 'New video from a prompt', hash: 'generate',
    hint: 'Describe a shot, optionally with a still as the first frame.' },
  video_edit: { form: 'editForm', title: 'Edit a video', hash: 'edit',
    hint: 'Change an existing clip with a written instruction: time of day, objects, clothes, style.' },
};
// with automatic checks and "make it once more" on in the brand kit, a paid picture can cost one more: say so on the button
const retryNote = () => { const b = S.brand || S.cfg?.brand || {}; return b.auto_review && b.auto_retry ? ' <small class="retry-note">+7 if it fails the check</small>' : ''; };
function setMode(mode) {
  const m = MODES[mode]; if (!m) return;
  for (const [k, v] of Object.entries(MODES)) $(v.form).hidden = k !== mode;
  $('composeTitle').textContent = m.title; $('composeHint').textContent = m.hint;
  document.body.dataset.mode = mode; document.body.classList.remove('tpl-view');
  for (const b of $('taskTabs').querySelectorAll('button')) b.setAttribute('aria-pressed', b.dataset.mode === mode);
  try { history.replaceState(null, '', '#' + m.hash); } catch {}
  if (mode === 'canvas') window.cvOpen?.();
  if (mode === 'timeline') window.tlOpen?.();
  if (mode === 'model3d') window.m3Open?.();
  if (mode === 'office') window.opOpen?.();
}
function fillProviders(sel, task) {
  $(sel).innerHTML = '<option value="auto">Auto</option>' + S.cfg.providers.filter(p => p.tasks.includes(task))
    .map(p => `<option value="${esc(p.id)}" ${p.available ? '' : 'disabled'}>${esc(p.name)}${p.available ? '' : ' (not set up)'}</option>`).join('');
}
function chosen(sel, task) {
  const v = $(sel).value;
  if (v !== 'auto') return S.cfg.providers.find(p => p.id === v);
  const route = S.cfg.providers.filter(p => p.tasks.includes(task) && p.available);
  // same order as the server's routing: real vendors before the mock
  return route.find(p => p.id !== 'mock') || route[0];
}

/* ---------- text / image to video ---------- */
S.genImg = null;
// on Auto the studio picks the model for each shot (app/router.py) and fits length and frame to it
const AUTO_VIDEO = { durations: [3, 4, 5, 6, 8, 10, 15], ratios: ['720:1280', '1280:720', '960:960', '832:1104', '1104:832'], audio: false };
const genAuto = () => ['auto', ''].includes($('genProvider').value);
function genOptions() {
  const task = S.genImg ? 'image_to_video' : 'text_to_video';
  const auto = genAuto();
  if ($('genProvider').options[0]) $('genProvider').options[0].textContent = 'Auto (picks the model for the shot)';
  $('genPriorityRow').hidden = $('genCompareRow').hidden = !auto;
  const p = chosen('genProvider', task); if (!p && !auto) return;
  const o = auto ? AUTO_VIDEO : (p.options[task] || { durations: [5], ratios: ['720:1280'] });
  const keep = (sel, vals, fmtv, def) => { const cur = $(sel).value; $(sel).innerHTML = vals.map(v => `<option value="${esc(v)}">${esc(fmtv(v))}</option>`).join(''); $(sel).value = vals.map(String).includes(cur) ? cur : def; };
  keep('genDuration', o.durations, v => `${v} s`, String(o.durations.includes(5) ? 5 : o.durations[o.durations.length - 1]));
  keep('genRatio', o.ratios, v => ({ '720:1280': 'Vertical 9:16', '1280:720': 'Landscape 16:9', '1080:1920': 'Vertical 9:16 HD', '1920:1080': 'Landscape 16:9 HD', '960:960': 'Square', '832:1104': 'Portrait 3:4', '1104:832': 'Landscape 4:3', '1584:672': 'Cinema 21:9' }[v] || v), o.ratios[0]);
  $('genAudioRow').hidden = !o.audio;
  genEstimate();
}
const whyList = parts => (parts || []).map(w => `<span class="why">${esc(w)}</span>`).join(' ');
async function genEstimate() {
  const task = S.genImg ? 'image_to_video' : 'text_to_video';
  if (genAuto()) {
    try {
      const q = new URLSearchParams({ prompt: $('genPrompt').value.trim(), image: !!S.genImg, duration: $('genDuration').value,
        ratio: $('genRatio').value, priority: $('genPriority').value });
      const r = await api('/api/route?' + q), o = r.pick, alt = $('genCompare').checked ? r.runner_up : null;
      const n = Number($('genTakes').value), cr = o.credits * n + (alt ? alt.credits : 0);
      $('genEstimate').innerHTML = `<b>~${Math.round(cr)} credits</b> · ${esc(o.name)} · ${o.seconds} s${alt ? ` <span>+ 1 take on ${esc(alt.name)}</span>` : ''}<br>${whyList(r.why_parts)}`;
      speechWarn(o.seconds, o.audio);
    } catch (x) { $('genEstimate').textContent = x.message; }
    return;
  }
  try {
    const e = await api(`/api/estimate?task_type=${task}&provider=${encodeURIComponent($('genProvider').value)}&duration=${$('genDuration').value}&audio=${$('genAudio').checked}`);
    $('genEstimate').innerHTML = `<b>${e.usd == null ? '–' : '$' + e.usd.toFixed(2)}</b> · ${esc($('genDuration').value)} s on ${esc(e.provider_name)}${e.credits ? ` · ${Math.round(e.credits)} credits` : ''}<br>${esc(e.note)}`;
    speechWarn(Number($('genDuration').value), $('genAudio').checked);
  } catch (x) { $('genEstimate').textContent = x.message; }
}
// before a take is paid for: what in its quoted lines tends to come out wrong (Veo said 맑고 haltingly and 쌀쌀 as 싼슴)
async function speechWarn(seconds, audio) {
  const prompt = $('genPrompt').value.trim();
  if (!audio || !/["“”「『]/.test(prompt)) return;
  try {
    const r = await api('/api/speech/preflight?' + new URLSearchParams({ prompt, seconds, audio }));
    if (r.warnings.length) $('genEstimate').insertAdjacentHTML('beforeend',
      `<br><span class="w">${esc(tr('Before you spend: the line may come out wrong.'))}</span> ` + r.warnings.map(w => `<span>${esc(tr(w))}</span>`).join(' '));
  } catch {}
}
for (const id of ['genProvider']) $(id).addEventListener('change', genOptions);
for (const id of ['genDuration', 'genAudio', 'genRatio', 'genPriority', 'genCompare', 'genTakes']) $(id).addEventListener('change', genEstimate);
let genT; $('genPrompt').addEventListener('input', () => { clearTimeout(genT); genT = setTimeout(genEstimate, 500); });
$('genImage').addEventListener('change', async e => {
  const f = e.target.files[0]; if (!f) return;
  $('genImgLabel').textContent = 'Uploading…';
  try {
    S.genImg = await uploadFile(f);
    $('genImgPreview').innerHTML = `<img src="${esc(S.genImg.url)}" alt="First frame">`; $('genImgPreview').classList.add('has');
    $('genImgLabel').textContent = 'First frame'; $('genImgClear').hidden = false; genOptions();
  } catch (x) { $('genImgLabel').textContent = x.message; }
});
$('genImgClear').onclick = () => { S.genImg = null; $('genImage').value = ''; $('genImgPreview').innerHTML = ''; $('genImgPreview').classList.remove('has'); $('genImgLabel').textContent = 'Add a still to animate'; $('genImgClear').hidden = true; genOptions(); };
$('genForm').addEventListener('submit', async e => {
  e.preventDefault(); $('genErr').hidden = true;
  const prompt = $('genPrompt').value.trim();
  if (prompt.length < 3) { $('genErr').textContent = 'Describe the shot first.'; $('genErr').hidden = false; return; }
  $('genGo').disabled = true; $('genGo').textContent = 'Starting…';
  try {
    const auto = genAuto();
    const j = await post('/api/generate', { provider: $('genProvider').value, prompt, image: S.genImg?.id || null,
      duration: Number($('genDuration').value), ratio: $('genRatio').value, audio: auto ? null : $('genAudio').checked, project_code: $('genProject').value.trim(), takes: Number($('genTakes').value), board: $('genBoard').value || null, brand: $('genBrand').checked,
      priority: $('genPriority').value, compare: auto && $('genCompare').checked });
    S.sel = j.id; S.shown = ''; await refresh();
  } catch (x) { $('genErr').textContent = x.message; $('genErr').hidden = false; }
  $('genGo').disabled = false; $('genGo').textContent = 'Generate';
});

/* ---------- video edit ---------- */
S.editVid = null;
const EDIT_IDEAS = ['Make it night with warm street lights', 'Change the season to snowy winter', 'Remove the logo', 'Make it look like 35mm film', 'Change the jacket to red'];
$('editChips').innerHTML = EDIT_IDEAS.map(t => `<button type="button" class="chip">${esc(t)}</button>`).join('');
$('editChips').addEventListener('click', e => { const b = e.target.closest('.chip'); if (b) { $('editPrompt').value = b.dataset.en || b.textContent; editReady(); } });
function eSeg() { return [Number($('eStart').value), Number($('eEnd').value)]; }
function editReady() { $('editGo').disabled = !(S.editVid && $('editPrompt').value.trim().length >= 3); }
$('editPrompt').addEventListener('input', editReady);
async function editEstimate() {
  if (!S.editVid) { $('editEstimate').textContent = 'Add a video to see the cost.'; return; }
  const [s, en] = eSeg();
  $('eStartOut').textContent = fmt(s); $('eEndOut').textContent = `${fmt(en)} · ${(en - s).toFixed(1)} s long`;
  try {
    const e = await api(`/api/estimate?task_type=video_edit&provider=${encodeURIComponent($('editProvider').value)}&seconds=${(en - s).toFixed(2)}`);
    $('editEstimate').innerHTML = `<b>${e.usd == null ? '–' : '$' + e.usd.toFixed(2)}</b> · ${(en - s).toFixed(1)} s on ${esc(e.provider_name)}<br>${esc(e.note)}`;
  } catch (x) { $('editEstimate').textContent = x.message; }
}
$('editProvider').addEventListener('change', editEstimate);
for (const id of ['eStart', 'eEnd']) $(id).addEventListener('input', () => { $('editVid').currentTime = Number($(id).value); editEstimate(); });
$('editVideo').addEventListener('change', async e => {
  const f = e.target.files[0]; if (!f) return;
  $('editPreview').hidden = false; $('editInfo').textContent = 'Uploading and reading the video…';
  try {
    S.editVid = await uploadFile(f);
    const a = S.editVid, d = a.seconds || 0;
    $('editStage').style.aspectRatio = `${a.width} / ${a.height}`; $('editStage').style.setProperty('--ar', a.width / a.height);
    $('editVid').src = a.url;
    for (const id of ['eStart', 'eEnd']) $(id).max = d.toFixed(1);
    $('eStart').value = 0; $('eEnd').value = Math.min(d, 10).toFixed(1);
    $('editInfo').textContent = `${fmt(d)} · ${a.width}×${a.height} · ${a.has_audio && a.audio_db > -60 ? 'sound kept' : 'no sound'}`;
    editEstimate(); editReady();
  } catch (x) { $('editInfo').textContent = x.message; }
});
$('editForm').addEventListener('submit', async e => {
  e.preventDefault(); $('editErr').hidden = true;
  const [s, en] = eSeg();
  $('editGo').disabled = true; $('editGo').textContent = 'Preparing…';
  try {
    const j = await post('/api/edit', { provider: $('editProvider').value, video: S.editVid.id, start: s, end: en,
      prompt: $('editPrompt').value.trim(), project_code: $('editProject').value.trim(), takes: Number($('editTakes').value), board: $('editBoard').value || null });
    S.sel = j.id; S.shown = ''; await refresh();
  } catch (x) { $('editErr').textContent = x.message; $('editErr').hidden = false; }
  $('editGo').textContent = 'Edit video'; editReady();
});

/* ---------- spend ---------- */
const money = v => '$' + Number(v || 0).toFixed(2);
function bars(el, groups, label = g => g.key) {
  const max = Math.max(0.01, ...groups.map(g => g.usd));
  el.innerHTML = groups.length ? groups.map(g => `<div class="bar-row"><span class="bl">${esc(label(g))}</span>
    <span class="bt"><i style="width:${(g.usd / max * 100).toFixed(1)}%"></i></span><span class="bv">${money(g.usd)}</span></div>`).join('')
    : '<p class="sub">Nothing yet.</p>';
}
async function spend() {
  try {
    const d = await api('/api/spend');
    $('kpis').innerHTML = [
      ['This month', money(d.month?.usd), `${d.month?.jobs || 0} ${tr('paid jobs')} · ${tr('lost')} ${money(d.month?.wasted_usd)}`],
      ['Spent', money(d.total_usd), `${Math.round(d.total_credits)} credits`],
      ['Per usable result', d.per_result_usd == null ? '–' : money(d.per_result_usd), tr('all spend ÷ paid results that came out')],
      ['Lost on rejected jobs', money(d.wasted_usd), 'charged with no output'],
      ['Free on this computer', d.free?.jobs || 0, tr('edits, renders, face hiding: $0')],
    ].map(([k, v, n]) => `<div class="kpi"><span>${esc(tr(k))}</span><b>${v}</b><small>${esc(tr(n))}</small></div>`).join('');
    bars($('byModel'), d.by_model); bars($('byProject'), d.by_project); bars($('byMonth'), d.by_month);
    if ($('byPerson')) bars($('byPerson'), d.by_person || []);
    $('spendNote').textContent = 'From this studio’s usage log';
  } catch { /* panel stays as it was */ }
  budgetPanel();
}
/* ---------- monthly budgets: the studio, each project, each person ---------- */
const bgName = l => l.kind === 'studio' ? tr('The studio') : l.kind === 'project' ? tr('Project') + ' ' + l.name.replace(/^Project /, '') : l.name;
async function budgetPanel() {
  let b; try { b = await api('/api/budget'); } catch { return; }
  const s = b.settings;
  $('bgMonth').textContent = b.month;
  $('bgLines').innerHTML = b.lines.length ? b.lines.map(l => `<div class="bar-row bg-${l.state}"><span class="bl">${esc(bgName(l))}</span>
    <span class="bt"><i style="width:${Math.min(100, l.share * 100).toFixed(1)}%"></i></span><span class="bv">${money(l.used)} / ${money(l.limit)}</span></div>`).join('')
    : `<p class="sub">${esc(tr('No budgets set.'))}</p>`;
  const w = b.warnings;
  $('bgWarn').hidden = !w.length;
  $('bgWarn').textContent = w.map(l => `${bgName(l)}: ${Math.round(l.share * 100)}% ${tr(l.state === 'over' ? 'used: paid jobs are stopped' : 'of the budget used')}`).join(' · ');
  if (document.activeElement?.closest?.('.bg-set')) return;            // don't overwrite what someone is typing
  $('bgTotal').value = s.monthly_usd || 0; $('bgProject').value = s.project_usd || 0; $('bgPerson').value = s.person_usd || 0;
  $('bgProjects').value = Object.entries(s.projects || {}).map(([k, v]) => `${k} = ${v}`).join('\n');
  const admin = S.me?.mode !== 'header' || (S.me?.user?.roles || []).includes('admin');
  for (const id of ['bgTotal', 'bgProject', 'bgPerson', 'bgProjects', 'bgSave']) $(id).disabled = !admin;
  $('bgMsg').textContent = admin ? '' : tr('Only an admin can change budgets.');
}
$('bgSave').onclick = async () => {
  const projects = {};
  for (const line of $('bgProjects').value.split('\n')) {
    const m = line.match(/^\s*([^=]+?)\s*=\s*([\d.]+)\s*$/); if (m) projects[m[1]] = Number(m[2]);
  }
  try {
    await api('/api/budget', { method: 'PUT', headers: { 'content-type': 'application/json' }, body: JSON.stringify({
      monthly_usd: Number($('bgTotal').value) || 0, project_usd: Number($('bgProject').value) || 0, person_usd: Number($('bgPerson').value) || 0, projects }) });
    $('bgMsg').textContent = tr('Saved.'); $('bgSave').blur(); budgetPanel();
  } catch (x) { $('bgMsg').textContent = x.message; }
};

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

/* ---------- prompt builder (shot language) ---------- */
const CAMERA = ['Static, locked-off', 'Slow push-in', 'Slow pull-out', 'Orbit around the subject', 'Dolly left to right', 'Crane up, rising reveal', 'Handheld, natural sway', 'Top-down overhead', 'Low angle, looking up', 'Tracking alongside'];
const LIGHT = ['Soft studio light', 'Rim light, dark background', 'Golden hour sun', 'Overcast daylight', 'Neon night, coloured reflections', 'High-key, bright and clean', 'Low-key, dramatic shadows', 'Window light, soft and warm'];
const LENS = ['35mm, natural perspective', '24mm wide', '50mm', '85mm portrait, creamy background', '100mm macro, extreme detail', 'Anamorphic, cinematic flares'];
const STYLE = ['Premium commercial, clean', 'Cinematic, 35mm film grain', 'Editorial fashion', 'Documentary, authentic', 'Pastel and airy', 'Moody and dark', 'Vibrant social, punchy colour'];
const PRESETS = {
  'Product hero': { s: 'a premium product on a pedestal', a: 'slowly turning, light gliding across the surface', set: 'seamless dark backdrop', c: 1, l: 1, n: 4, st: 0 },
  'Beauty': { s: 'a cosmetic bottle', a: 'water drops slide down the glass', set: 'on wet black slate', c: 1, l: 1, n: 4, st: 0 },
  'Food': { s: 'a freshly plated dish', a: 'steam rises, sauce drizzles on top', set: 'rustic wooden table', c: 7, l: 7, n: 4, st: 0 },
  'Fashion': { s: 'a model in a tailored coat', a: 'walks towards camera, coat moving in the wind', set: 'empty city street at dawn', c: 9, l: 2, n: 3, st: 2 },
  'Automotive': { s: 'a sleek electric car', a: 'drives through a curve', set: 'coastal mountain road', c: 9, l: 2, n: 5, st: 1 },
  'Lifestyle social': { s: 'friends laughing together', a: 'sharing a drink, candid moment', set: 'sunny rooftop terrace', c: 6, l: 2, n: 0, st: 6 },
  'Architecture': { s: 'a modern glass building', a: 'clouds drift across the facade', set: 'clear blue sky', c: 5, l: 3, n: 1, st: 0 },
};
const fillSel = (id, arr) => { $(id).innerHTML = arr.map((v, i) => `<option value="${i}">${esc(v)}</option>`).join(''); };
fillSel('bCamera', CAMERA); fillSel('bLight', LIGHT); fillSel('bLens', LENS); fillSel('bStyle', STYLE);
$('presetChips').innerHTML = Object.keys(PRESETS).map(k => `<button type="button" class="chip">${esc(k)}</button>`).join('');
function compose() {
  const subj = $('bSubject').value.trim(); if (!subj) return;
  const parts = [`${subj}${$('bAction').value.trim() ? ', ' + $('bAction').value.trim() : ''}`,
    $('bSetting').value.trim(), `Camera: ${CAMERA[$('bCamera').value].toLowerCase()}`,
    `Light: ${LIGHT[$('bLight').value].toLowerCase()}`, `Lens: ${LENS[$('bLens').value]}`, `Style: ${STYLE[$('bStyle').value].toLowerCase()}`];
  const cap = t => t.charAt(0).toUpperCase() + t.slice(1);
  $('genPrompt').value = parts.filter(Boolean).map(cap).join('. ') + '.';
}
$('presetChips').addEventListener('click', e => {
  const b = e.target.closest('.chip'); if (!b) return;
  const p = PRESETS[b.dataset.en || b.textContent];
  $('bSubject').value = p.s; $('bAction').value = p.a; $('bSetting').value = p.set;
  $('bCamera').value = p.c; $('bLight').value = p.l; $('bLens').value = p.n; $('bStyle').value = p.st;
  for (const c of $('presetChips').children) c.classList.toggle('on', c === b);
  compose();
});
for (const id of ['bSubject', 'bAction', 'bSetting']) $(id).addEventListener('input', compose);
for (const id of ['bCamera', 'bLight', 'bLens', 'bStyle']) $(id).addEventListener('change', compose);

/* ---------- images ---------- */
S.refs = [];
const STARTERS = {
  'Packshot': 'Packshot of [product] on a seamless soft grey backdrop, softbox studio light, subtle floor reflection, high-end catalogue look',
  'Poster with headline': 'Minimal poster with the headline "[HEADLINE]" in bold modern sans serif, [subject] below, generous white space, print quality',
  'Lifestyle': '[product] in use in a bright Scandinavian living room, natural window light, candid, editorial lifestyle photography',
  'Portrait': 'Close portrait of [person], soft directional light, 85mm, shallow depth of field, natural skin texture, editorial',
  'Flat lay': 'Top-down flat lay of [items] arranged neatly on [surface], soft even light, crisp shadows, styled for social',
  'Moodboard tile': '[theme] mood: textures, colours and objects, cinematic still, film grain',
};
$('imgStarters').innerHTML = Object.keys(STARTERS).map(k => `<button type="button" class="chip">${esc(k)}</button>`).join('');
$('imgStarters').addEventListener('click', e => {
  const b = e.target.closest('.chip'); if (!b) return;
  const p = $('imgPrompt'); p.value = STARTERS[b.dataset.en || b.textContent]; p.focus();
  const m = /\[[^\]]+\]/.exec(p.value);            // select the first blank, so typing replaces it
  if (m) p.setSelectionRange(m.index, m.index + m[0].length);
});
function imgProv() { return chosen('imgProvider', 'image_gen'); }
function imgOptions() {
  const p = imgProv(); if (!p) return;
  const o = p.options.image_gen || {};
  const cur = $('imgAspect').value;
  const names = { '1:1': 'Square 1:1', '4:5': 'Portrait 4:5', '3:4': 'Portrait 3:4', '2:3': 'Portrait 2:3', '9:16': 'Vertical 9:16', '5:4': 'Landscape 5:4', '4:3': 'Landscape 4:3', '3:2': 'Landscape 3:2', '16:9': 'Wide 16:9', '21:9': 'Cinema 21:9' };
  $('imgAspect').innerHTML = (o.aspects || ['1:1']).map(a => `<option value="${esc(a)}">${esc(names[a] || a)}</option>`).join('');
  $('imgAspect').value = (o.aspects || []).includes(cur) ? cur : ((o.aspects || []).includes('4:5') ? '4:5' : (o.aspects || ['1:1'])[0]);
  $('imgQualityRow').hidden = !(o.qualities || []).length;
  $('imgQuality').innerHTML = (o.qualities || []).map(q => `<option ${q === o.default_quality ? 'selected' : ''}>${esc(q)}</option>`).join('');
  $('imgStrength').textContent = o.strength || '';
  const style = o.ref_style;
  $('refHelp').textContent = !o.max_refs ? 'This model takes no references.'
    : `Up to ${o.max_refs}. ` + (style === 'tag' ? 'Name each one and use @name in the prompt, e.g. "@hero standing in @studio".'
      : style === 'tag_subject' ? 'Mark people as "Person" so their face stays the same.' : 'Refer to them in order: the first image, the second image…');
  drawRefs(); imgEstimate();
}
function drawRefs() {
  const o = imgProv()?.options.image_gen || {};
  $('refList').innerHTML = S.refs.map((r, i) => `<li data-i="${i}"><img src="${esc(r.url)}" alt="">
    ${o.ref_style !== 'order' ? `<input class="tag" value="${esc(r.tag)}" aria-label="Reference name" maxlength="16">` : `<span class="sub">#${i + 1}</span>`}
    ${o.ref_style === 'tag_subject' ? `<label class="switch tiny"><input type="checkbox" class="person" ${r.person ? 'checked' : ''}><span>Person</span></label>` : ''}
    <button type="button" class="linkbtn rm" aria-label="Remove">Remove</button></li>`).join('');
  $('refList').classList.toggle('over', o.max_refs != null && S.refs.length > o.max_refs);
}
$('refList').addEventListener('input', e => { const li = e.target.closest('li'); if (!li) return; const r = S.refs[li.dataset.i];
  if (e.target.classList.contains('tag')) r.tag = e.target.value.replace(/[^A-Za-z0-9_]/g, '').slice(0, 16);
  if (e.target.classList.contains('person')) r.person = e.target.checked; });
$('refList').addEventListener('click', e => { if (e.target.classList.contains('rm')) { S.refs.splice(Number(e.target.closest('li').dataset.i), 1); drawRefs(); imgEstimate(); } });
async function addRefAsset(a) {
  const n = S.refs.length + 1;
  S.refs.push({ asset: a.id, url: a.url, tag: `ref${n}`, person: false });
  drawRefs(); imgEstimate();
}
$('refFiles').addEventListener('change', async e => {
  for (const f of e.target.files) { try { await addRefAsset(await uploadFile(f)); } catch (x) { $('imgErr').textContent = x.message; $('imgErr').hidden = false; } }
  e.target.value = '';
});
async function imgEstimate() {
  try {
    const q = $('imgQualityRow').hidden ? '' : `&quality=${encodeURIComponent($('imgQuality').value)}`;
    const max = imgProv()?.options.image_gen?.max_refs ?? 0;
    const boardN = (S.boards || []).find(b => b.id === $('imgBoard')?.value)?.items.length || 0;
    const nrefs = Math.min(max, S.refs.length + boardN);
    const e = await api(`/api/estimate?task_type=image_gen&provider=${encodeURIComponent($('imgProvider').value)}&refs=${nrefs}${q}`);
    const n = Number($('imgCount').value);
    $('imgEstimate').innerHTML = `<b>${e.usd == null ? '–' : '$' + (e.usd * n).toFixed(2)}</b> for ${n} image${n > 1 ? 's' : ''} on ${esc(e.provider_name)}<br>${esc(e.note)}`;
  } catch (x) { $('imgEstimate').textContent = x.message; }
}
$('imgProvider').addEventListener('change', imgOptions);
for (const id of ['imgCount', 'imgQuality']) $(id).addEventListener('change', imgEstimate);
async function runImages(body) {
  const j = await post('/api/images', body);
  S.sel = j.id; S.shown = ''; libKey = ''; await refresh();
}
$('imgForm').addEventListener('submit', async e => {
  e.preventDefault(); $('imgErr').hidden = true;
  const prompt = $('imgPrompt').value.trim();
  if (prompt.length < 3) { $('imgErr').textContent = 'Describe the image first.'; $('imgErr').hidden = false; return; }
  $('imgGo').disabled = true; $('imgGo').textContent = 'Starting…';
  try {
    await runImages({ provider: $('imgProvider').value, prompt, aspect: $('imgAspect').value, count: Number($('imgCount').value),
      quality: $('imgQualityRow').hidden ? null : $('imgQuality').value,
      refs: S.refs.map(r => ({ asset: r.asset, tag: r.tag || null, person: r.person })), project_code: $('imgProject').value.trim(), board: $('imgBoard').value || null,
      brand: $('imgBrand').checked });
  } catch (x) { $('imgErr').textContent = x.message; $('imgErr').hidden = false; }
  $('imgGo').disabled = false; $('imgGo').textContent = 'Generate images';
});
function imgActionErr(m) { $('imgActErr').textContent = m; $('imgActErr').hidden = !m; }
// Vary: the chosen picture as the base, plus the person's own references (the product, a person) and their own prompt;
// the board and brand look are applied once by the server, as for the original (Vary used to drop the product
// reference and add the board's look again on top of the prompt that already held it, 2026-12-11)
function varyBody(j, quote = false) {
  const own = (j.params.user_refs || []).filter(r => r.asset !== j.inputs.result_asset.id);
  return { provider: j.provider === 'mock' ? 'auto' : j.provider, prompt: j.params.user_prompt || j.params.prompt,
    aspect: j.params.aspect || '1:1', count: 4, quality: j.params.quality || null,
    refs: [{ asset: j.inputs.result_asset.id, tag: 'base', person: false }, ...own], project_code: j.project_code || '',
    parent_id: j.id, board: j.params.user_prompt ? (j.params.board_id || null) : null, brand: !!j.params.brand, quote };
}
const priceNote = (b, label, credits) => { b.innerHTML = `<span>${esc(label)}</span>` + (credits != null ? ` <small class="retry-note">about ${esc(credits)} credits</small>` : ''); };
// paid actions say their price on the button before anything is spent (they started on one click, 2026-12-11)
async function priceImgActions(j) {
  priceNote($('imgVary'), 'Vary (4 more like this)', null); priceNote($('imgUpscale'), 'Upscale 2×', null);
  S.prices = {};
  try { if (!$('imgVary').hidden) { const q = await post('/api/images', varyBody(j, true)); if (S.sel === j.id) { S.prices.vary = q.credits; priceNote($('imgVary'), 'Vary (4 more like this)', q.credits); } } } catch {}
  try { if (!$('imgUpscale').hidden) { const q = await post(`/api/jobs/${j.id}/upscale`, { scale: 2, quote: true }); if (S.sel === j.id) { S.prices.upscale = q.credits; priceNote($('imgUpscale'), 'Upscale 2×', q.credits); } } } catch {}
}
const priceOk = (what, credits) => credits == null || credits <= 20 || confirm(tr(`${what} for about ${credits} credits?`));
$('imgVary').onclick = async () => {
  const j = allJobs().find(x => x.id === S.sel); imgActionErr('');
  if (!priceOk('Make 4 pictures', S.prices?.vary)) return;
  try { await runImages(varyBody(j)); } catch (x) { imgActionErr(x.message); }
};
$('imgUpscale').onclick = async () => {
  imgActionErr('');
  if (!priceOk('Upscale this picture', S.prices?.upscale)) return;
  try { const n = await post(`/api/jobs/${S.sel}/upscale`, { scale: 2 }); S.sel = n.id; S.shown = ''; libKey = ''; await refresh(); } catch (x) { imgActionErr(x.message); }
};
$('imgAnimate').onclick = () => {
  const j = allJobs().find(x => x.id === S.sel);
  S.genImg = j.inputs.result_asset;
  $('genImgPreview').innerHTML = `<img src="${esc(S.genImg.url)}" alt="First frame">`; $('genImgPreview').classList.add('has');
  $('genImgLabel').textContent = 'First frame'; $('genImgClear').hidden = false;
  if (!$('genPrompt').value) $('genPrompt').value = `${j.params.prompt}. Subtle, natural motion, slow camera push-in.`;
  setMode('text_to_video'); genOptions(); window.scrollTo({ top: 0, behavior: 'smooth' });
};
// the same prompt, shape, references, board and brand look in the New images form, to change and run again (only
// the person's own words: a template's long prompt is the template's)
$('imgReuse').onclick = async () => {
  const j = allJobs().find(x => x.id === S.sel); if (!j) return;
  setMode('image_gen');
  $('imgPrompt').value = j.params.user_prompt || j.params.prompt || '';
  if (j.params.aspect && [...$('imgAspect').options].some(o => o.value === j.params.aspect)) $('imgAspect').value = j.params.aspect;
  $('imgProject').value = j.project_code || '';
  if (j.params.board_id && [...$('imgBoard').options].some(o => o.value === j.params.board_id)) $('imgBoard').value = j.params.board_id;
  $('imgBrand').checked = !!j.params.brand;
  S.refs = [];
  for (const r of j.params.user_refs || []) {
    try { const a = await api('/api/assets/' + encodeURIComponent(r.asset)); S.refs.push({ asset: a.id, url: a.url, tag: r.tag || `ref${S.refs.length + 1}`, person: !!r.person }); } catch {}
  }
  drawRefs(); renderBrandSwitches(); imgEstimate(); window.scrollTo({ top: 0, behavior: 'smooth' });
};
// the real logo on a picture: four corners of the surface, then a new picture in the library (free, made here)
const LG = { pts: [], asset: null, drag: -1, low: null };
// "the surface runs off the picture": room to mark in on every side, in pictures' widths and heights. A tall picture
// (a vertical close-up) is cut off at its sides, so it gets more room there and stays larger on the screen
// A corner worked out further away than that widens the room to hold it (up to three pictures), so it can be seen and moved
function lgRoom() {
  const i = $('lgImg');
  if (!$('lgWide').checked) return [0, 0];
  if (LG.drag >= 0 && LG.room) return LG.room;                 // steady under a moving corner
  const base = i.naturalHeight > i.naturalWidth ? [1.5, 0.5] : [1, 1];
  const far = k => Math.max(0, ...LG.pts.map(p => Math.max(-p[k], p[k] - 1))) + 0.15;
  return LG.room = [Math.min(3, Math.max(base[0], far(0))), Math.min(3, Math.max(base[1], far(1)))];
}
function lgBox() {   // where the picture lies inside the marking area
  const s = $('lgStage').getBoundingClientRect(), r = $('lgImg').getBoundingClientRect();
  return { x: r.left - s.left, y: r.top - s.top, w: r.width || 1, h: r.height || 1, sw: s.width, sh: s.height, left: r.left, top: r.top };
}
function lgDraw() {
  const wide = $('lgWide').checked, [rx, ry] = lgRoom();
  $('lgStage').classList.toggle('lg-wide', wide); $('lgStage').classList.toggle('lg-tall', wide && rx > 1); $('lgWideHow').hidden = !wide;
  // the picture is sized so that it and the room around it fit the dialog's width and most of the screen's height
  const im = $('lgImg'), box = $('lgStage').parentElement;
  if (wide && im.naturalWidth) {
    const cs = getComputedStyle(box), room = box.clientWidth - parseFloat(cs.paddingLeft) - parseFloat(cs.paddingRight) - 2;
    const w = Math.max(40, Math.min(room / (1 + 2 * rx), window.innerHeight * 0.6 / (1 + 2 * ry) * im.naturalWidth / im.naturalHeight));
    im.style.width = `${Math.floor(w)}px`; im.style.maxWidth = 'none'; im.style.maxHeight = 'none';
  } else { im.style.width = ''; im.style.maxWidth = ''; im.style.maxHeight = ''; }
  let b = lgBox();
  $('lgStage').style.padding = wide ? `${Math.round(b.h * ry)}px ${Math.round(b.w * rx)}px` : '';
  b = lgBox();
  const P = LG.pts.map(([x, y]) => [b.x + x * b.w, b.y + y * b.h]);
  $('lgMarks').setAttribute('viewBox', `0 0 ${b.sw} ${b.sh}`);
  $('lgMarks').innerHTML = (wide ? `<rect x="${b.x}" y="${b.y}" width="${b.w}" height="${b.h}" class="lg-frame"/>` : '')
    + (P.length > 1 ? `<polygon points="${P.map(p => p.join(',')).join(' ')}" class="lg-poly"/>` : '')
    + P.map(([x, y], i) => `<circle cx="${x}" cy="${y}" r="9" class="lg-dot"/><text x="${x}" y="${y + 4}" class="lg-n">${i + 1}</text>`).join('')
    + (LG.low || []).map(([x, y]) => `<rect x="${b.x + x * b.w - 5}" y="${b.y + y * b.h - 5}" width="10" height="10" class="lg-low"/>`).join('');
  $('lgFitRow').hidden = !(wide && LG.pts.length === 4 && $('lgFace').value === 'top');
  $('lgGo').disabled = LG.pts.length !== 4 || !$('lgProd').value;
}
function lgAt(e) {   // a pointer's place as shares of the picture; outside it only when room was asked for
  const b = lgBox(), [rx, ry] = lgRoom(), c = (v, m) => Math.min(1 + m, Math.max(-m, v));
  return [c((e.clientX - b.left) / b.w, rx), c((e.clientY - b.top) / b.h, ry)];
}
// a corner is placed with a press and can be dragged afterwards: a corner outside the picture is found by moving it
// until the outline's edges lie on the edges that show (a lid cut off by a close-up, 2026-12-13)
$('lgStage').addEventListener('pointerdown', e => {
  const b = lgBox(), near = LG.pts.map(([x, y], i) => [Math.hypot(b.left + x * b.w - e.clientX, b.top + y * b.h - e.clientY), i]).sort((p, q) => p[0] - q[0])[0];
  if (LG.low && LG.low.length < 2 && !(near && near[0] <= 16)) { LG.low.push(lgAt(e)); lgDraw(); if (LG.low.length === 2) lgFit(); return; }
  if (near && near[0] <= 16) LG.drag = near[1];
  else if (LG.pts.length < 4) { LG.pts.push(lgAt(e)); LG.drag = LG.pts.length - 1; }
  else return;
  try { $('lgStage').setPointerCapture(e.pointerId); } catch {}
  e.preventDefault(); lgDraw();
});
$('lgStage').addEventListener('pointermove', e => { if (LG.drag >= 0) { LG.pts[LG.drag] = lgAt(e); lgDraw(); } });
for (const ev of ['pointerup', 'pointercancel']) $('lgStage').addEventListener(ev, () => { if (LG.drag >= 0) { LG.drag = -1; lgDraw(); } });
// the corners nobody can see, from the card's size: the product's height is the ruler (two marks on the lower edge of
// its front), the edges that show are kept (2026-12-13)
$('lgFit').onclick = () => { LG.low = []; $('lgFitMsg').textContent = tr('Now click two points on the bottom edge of the product\'s front (the face below corners 1 and 2).'); lgDraw(); };
async function lgFit() {
  try {
    const r = await post('/api/logo-fit', { asset: LG.asset, product: $('lgProd').value, quad: LG.pts, below: LG.low });
    LG.pts = r.quad;
    $('lgFitMsg').textContent = tr(`Fitted to the card's size (${r.size}).`) + (r.off > 0.005 ? ' ' + tr('The edges in this picture do not all agree with one real product: this is the nearest fit.') : '');
  } catch (x) { $('lgFitMsg').textContent = x.message; }
  LG.low = null; lgDraw();
}
$('lgWide').onchange = () => {
  if (!$('lgWide').checked) LG.pts = LG.pts.map(p => p.map(v => Math.min(1, Math.max(0, v))));
  lgDraw();
};
$('imgLogo').onclick = async () => {
  const j = allJobs().find(x => x.id === S.sel); if (!j?.inputs?.result_asset) return;
  await loadProducts();
  const cards = S.products.filter(p => p.logo);
  if (!cards.length) return imgActionErr(tr('Set the logo on a product card first: Edit cards, then The real logo.'));
  LG.pts = []; LG.asset = j.inputs.result_asset.id; LG.project = j.project_code || '';
  $('lgProd').innerHTML = cards.map(p => `<option value="${esc(p.id)}">${esc(p.name)}</option>`).join('');
  $('lgImg').src = j.inputs.result_asset.url; $('lgErr').hidden = true;
  $('lgWide').checked = false;
  LG.low = null; $('lgFitMsg').textContent = '';
  $('lgFace').value = 'top'; $('lgFace').onchange();
  $('lgDlg').showModal(); $('lgImg').onload = lgDraw; lgDraw();
};
$('lgReset').onclick = () => { LG.pts = []; LG.low = null; $('lgFitMsg').textContent = ''; lgDraw(); };
$('lgProd').onchange = lgDraw;
// another face of the product came out plain: only the material's pattern is laid on it (2026-12-12)
const LG_HOW = 'Click the four corners of the surface the logo sits on (the lid\'s top), in this order: front left, front right, back right, back left. The front is the side the letters are read from.';
$('lgFace').onchange = () => {
  const bare = $('lgFace').value !== 'top';
  $('lgHow').textContent = tr(bare ? 'Click the four corners of that face, in this order: bottom left, bottom right, top right, top left. Where the face came out plainer than the real material, its pattern from the close-up is laid on it.' : LG_HOW);
  $('lgGo').textContent = tr(bare ? 'Lay the material · free' : 'Lay the logo · free');
  LG.pts = []; lgDraw();
};
$('lgGo').onclick = async () => {
  const label = $('lgGo').textContent;
  $('lgGo').disabled = true; $('lgErr').hidden = true; $('lgGo').textContent = tr('Laying it… up to 20 seconds on a large picture');
  try {
    const n = await post('/api/logo-lay', { asset: LG.asset, product: $('lgProd').value, quad: LG.pts, face: $('lgFace').value, project_code: LG.project });
    $('lgDlg').close(); S.sel = n.id; S.shown = ''; libKey = ''; await refresh();
  } catch (x) { $('lgErr').textContent = x.message; $('lgErr').hidden = false; $('lgGo').disabled = false; }
  $('lgGo').textContent = label;
};
// remove a stray thing from a picture, free (a coat hook against a mirror, 2026-12-12)
$('imgErase').onclick = () => {
  const j = allJobs().find(x => x.id === S.sel); if (!j?.inputs?.result_asset) return;
  openBox(null, j.inputs.result_asset.url, null, null);
  S.boxErase = { asset: j.inputs.result_asset.id, project: j.project_code || '' };
  $('boxTitle').textContent = tr('Remove something');
  $('boxHow').textContent = tr('Drag a box around the thing to remove, loosely. Its shadow goes with it, and the space is filled along the edge beside it (a mirror, a shelf) or smoothly on a plain surface.');
  $('boxWholeL').hidden = false; $('boxSave').textContent = tr('Remove · free');
};
$('imgAsRef').onclick = () => {
  const j = allJobs().find(x => x.id === S.sel);
  addRefAsset(j.inputs.result_asset); setMode('image_gen'); window.scrollTo({ top: 0, behavior: 'smooth' });
};

/* ---------- audio ---------- */
S.audKind = 'tts'; S.mix = [];
const MUSIC_STARTERS = {
  'Uplifting brand': 'Uplifting modern pop instrumental, bright piano and plucked synths, light drums, optimistic, 110 BPM, builds to a confident ending',
  'Luxury': 'Slow elegant cinematic strings and soft piano, minimal, refined, 70 BPM, spacious reverb',
  'Tech product': 'Clean minimal electronic, pulsing synth bass, crisp percussion, futuristic, 120 BPM',
  'Lo-fi social': 'Warm lo-fi hip hop beat, vinyl crackle, mellow keys, relaxed, 85 BPM',
  'Epic reveal': 'Epic orchestral trailer build, low brass hits, rising strings, big drums, ends on a powerful hit',
};
function audSetup() {
  const vp = S.cfg.providers.find(p => p.tasks.includes('tts') && p.available && p.id !== 'mock') || S.cfg.providers.find(p => p.tasks.includes('tts'));
  const voices = vp?.options?.tts?.voices || ['Maya'];
  $('audVoice').innerHTML = voices.map(v => `<option>${esc(v)}</option>`).join('');
  fillProviders('audTtsProvider', 'tts');
  $('musicStarters').innerHTML = Object.keys(MUSIC_STARTERS).map(k => `<button type="button" class="chip">${esc(k)}</button>`).join('');
  const dp = S.cfg.providers.find(p => p.tasks.includes('dub') && p.available && p.id !== 'mock') || S.cfg.providers.find(p => p.tasks.includes('dub'));
  const langs = dp?.options?.dub?.languages || {};
  $('dubLang').innerHTML = Object.entries(langs).map(([k, v]) => `<option value="${esc(k)}">${esc(v)}</option>`).join('');
  audEstimate();
}
$('musicStarters').addEventListener('click', e => { const b = e.target.closest('.chip'); if (b) { $('audMusicPrompt').value = MUSIC_STARTERS[b.dataset.en || b.textContent]; audEstimate(); } });
$('audKind').addEventListener('click', e => {
  const b = e.target.closest('button[data-k]'); if (!b) return;
  S.audKind = b.dataset.k;
  for (const x of $('audKind').children) x.setAttribute('aria-checked', x === b);
  $('audTts').hidden = S.audKind !== 'tts'; $('audMusic').hidden = S.audKind !== 'music'; $('audSfx').hidden = S.audKind !== 'sfx';
  audEstimate();
});
$('audText').addEventListener('input', () => { $('audTextInfo').textContent = `${$('audText').value.length} characters · about ${Math.max(1, Math.round($('audText').value.trim().split(/\s+/).filter(Boolean).length / 2.5))} s spoken`; audEstimate(); });
$('audSpeed').addEventListener('input', e => { $('audSpeedOut').textContent = Number(e.target.value).toFixed(2).replace(/0$/, '') + '×'; });
$('audMusicLen').addEventListener('input', e => { $('audMusicLenOut').textContent = e.target.value + ' s'; audEstimate(); });
$('audSfxLen').addEventListener('input', e => { $('audSfxLenOut').textContent = e.target.value + ' s'; audEstimate(); });
$('audTtsProvider').addEventListener('change', () => {
  const p = chosen('audTtsProvider', 'tts'); $('audExpressive').hidden = !p?.options?.tts?.expressive; audEstimate(); });
for (const id of ['audTakes']) $(id).addEventListener('change', audEstimate);
// rough local estimate (the server makes the real one when the job is created)
function audEstimate() {
  const n = Number($('audTakes').value);
  let credits, what;
  if (S.audKind === 'tts') {
    const p = chosen('audTtsProvider', 'tts'); const per = p?.model === 'eleven_v3' ? 20 : 3;
    credits = Math.max(1, Math.ceil($('audText').value.length * per / 1000)); what = `${$('audText').value.length} characters`;
  } else if (S.audKind === 'music') { credits = Math.ceil(Number($('audMusicLen').value) * 196 / 600); what = `${$('audMusicLen').value} s track`; }
  else { credits = Math.ceil(Number($('audSfxLen').value)); what = `${$('audSfxLen').value} s effect`; }
  $('audEstimate').innerHTML = `<b>$${(credits * n * 0.01).toFixed(2)}</b> · ${what}${n > 1 ? ` × ${n} versions` : ''} · about ${credits * n} credits`;
}
$('audForm').addEventListener('submit', async e => {
  e.preventDefault(); $('audErr').hidden = true;
  const k = S.audKind;
  const body = { kind: k, takes: Number($('audTakes').value), project_code: $('audProject').value.trim() };
  if (k === 'tts') Object.assign(body, { text: $('audText').value.trim(), voice: $('audVoice').value, provider: $('audTtsProvider').value,
    speed: Number($('audSpeed').value), language: $('audLang').value || null });
  if (k === 'music') Object.assign(body, { prompt: $('audMusicPrompt').value.trim(), duration: Number($('audMusicLen').value), instrumental: $('audInstrumental').checked });
  if (k === 'sfx') Object.assign(body, { prompt: $('audSfxPrompt').value.trim(), duration: Number($('audSfxLen').value), loop: $('audLoop').checked });
  $('audGo').disabled = true; $('audGo').textContent = 'Starting…';
  try { const j = await post('/api/audio', body); S.sel = j.id; S.shown = ''; libKey = ''; await refresh(); }
  catch (x) { $('audErr').textContent = x.message; $('audErr').hidden = false; }
  $('audGo').disabled = false; $('audGo').textContent = 'Generate audio';
});

/* sound panel on a clip: mix, sound effects for the picture, dubbing */
const AUD_TASKS = ['tts', 'music', 'sfx', 'video_sfx'];
function audioLib(kind) {
  const want = { voice: ['tts'], music: ['music'], sfx: ['sfx', 'video_sfx'] }[kind] || AUD_TASKS;
  return S.jobs.filter(j => j.status === 'succeeded' && want.includes(j.task_type) && j.inputs.result_asset)
    .map(j => ({ asset: j.inputs.result_asset.id, label: `${KIND[j.task_type]}: ${(j.params.prompt || j.params.text || '').slice(0, 40)}` }));
}
function drawMix() {
  $('mixLayers').innerHTML = S.mix.map((l, i) => {
    const lib = audioLib(l.kind); if (l.upload && !lib.some(x => x.asset === l.asset)) lib.unshift({ asset: l.asset, label: 'Uploaded: ' + l.upload });
    return `<li data-i="${i}"><b>${{ voice: 'Voice', music: 'Music', sfx: 'Effect' }[l.kind]}</b>
      <select class="mAsset">${lib.length ? lib.map(x => `<option value="${esc(x.asset)}" ${x.asset === l.asset ? 'selected' : ''}>${esc(x.label)}</option>`).join('') : '<option value="">Make one in the Audio tab</option>'}</select>
      <label class="tiny">Level <input type="range" class="mVol" min="0" max="1.5" step="0.05" value="${l.volume}"></label>
      <label class="tiny">Start <input type="number" class="mStart" min="0" step="0.1" value="${l.start}" style="width:5em"> s</label>
      <button type="button" class="linkbtn mRm">Remove</button></li>`;
  }).join('');
  for (const [i, l] of S.mix.entries()) if (!l.asset) { const first = audioLib(l.kind)[0]; if (first) l.asset = first.asset; }
}
$('soundPanel').addEventListener('click', e => {
  const add = e.target.closest('button[data-add]');
  if (add) { const k = add.dataset.add; S.mix.push({ kind: k, asset: audioLib(k)[0]?.asset || '', volume: k === 'music' ? 0.6 : 1, start: 0 }); drawMix(); }
  if (e.target.classList.contains('mRm')) { S.mix.splice(Number(e.target.closest('li').dataset.i), 1); drawMix(); }
});
$('mixLayers').addEventListener('change', e => {
  const li = e.target.closest('li'); if (!li) return; const l = S.mix[li.dataset.i];
  if (e.target.classList.contains('mAsset')) l.asset = e.target.value;
  if (e.target.classList.contains('mVol')) l.volume = Number(e.target.value);
  if (e.target.classList.contains('mStart')) l.start = Math.max(0, Number(e.target.value) || 0);
});
$('mixUpload').addEventListener('change', async e => {
  const f = e.target.files[0]; if (!f) return;
  try { const a = await uploadFile(f); S.mix.push({ kind: 'music', asset: a.id, volume: 0.6, start: 0, upload: f.name }); drawMix(); } catch (x) { soundErr(x.message); }
  e.target.value = '';
});
function soundErr(m) { $('soundErr').textContent = m; $('soundErr').hidden = !m; }
async function soundAction(btn, path, body) {
  soundErr(''); btn.disabled = true; const t = btn.textContent; btn.textContent = 'Working…';
  try { const n = await post(path, body); S.sel = n.id; S.shown = ''; libKey = ''; await refresh(); } catch (x) { soundErr(x.message); }
  btn.disabled = false; btn.textContent = t;
}
$('mixGo').onclick = () => {
  const layers = S.mix.filter(l => l.asset).map(l => ({ asset: l.asset, kind: l.kind, volume: l.volume, start: l.start }));
  if (!layers.length) { soundErr('Add a voiceover, music or effect first.'); return; }
  soundAction($('mixGo'), `/api/jobs/${S.sel}/mix`, { original: Number($('mixOrig').value), layers, duck: $('mixDuck').checked });
};
$('vsfxGo').onclick = () => soundAction($('vsfxGo'), `/api/jobs/${S.sel}/sound`, { prompt: $('vsfxPrompt').value.trim() || null, preserve_speech: $('vsfxSpeech').checked });
$('dubGo').onclick = () => soundAction($('dubGo'), `/api/jobs/${S.sel}/dub`, { lang: $('dubLang').value, clone_voice: $('dubClone').checked });
function soundCosts(j) {
  const secs = j.est_seconds || 5;
  $('vsfxCost').textContent = `About $${(Math.ceil(2 * secs) * 0.01).toFixed(2)} for this ${secs.toFixed ? secs.toFixed(1) : secs} s clip (Mirelo). Comes back as audio you can mix.`;
  $('dubCost').textContent = `About $${(Math.ceil(secs / 2) * 0.01).toFixed(2)} (ElevenLabs dubbing). The dubbed voice goes back on the picture.`;
}

/* language versions of a mixed spot */
function locSetup(j) {
  const voice = j.task_type === 'mix' && (j.params.layers || []).find(l => l.kind === 'voice');
  $('locBlock').hidden = !voice;
  if (!voice) return;
  if (!$('locLang').options.length) $('locLang').innerHTML = $('dubLang').innerHTML;
  const src = S.jobs.find(x => x.inputs.result_asset?.id === voice.asset);
  if (!$('locText').dataset.for || $('locText').dataset.for !== j.id) { $('locText').value = src?.params.text || ''; $('locText').dataset.for = j.id; }
  locCost();
}
function locCost() { $('locCost').textContent = `about $${(Math.max(1, Math.ceil($('locText').value.length * 3 / 1000)) * 0.01).toFixed(2)} · remix is free`; }
$('locText').addEventListener('input', locCost);
$('locGo').onclick = () => soundAction($('locGo'), `/api/jobs/${S.sel}/localise`, { lang: $('locLang').value, text: $('locText').value.trim(), speed: Number($('locSpeed').value) });

/* upscale + frame rate */
async function upQuote() {
  try {
    const q = await api(`/api/jobs/${S.sel}/upscale-quote?resolution=${$('upRes').value}&fps=${$('fpsSel').value}`);
    $('upCost').textContent = `$${q.upscale.usd.toFixed(2)} · ${q.upscale.note}`;
    $('fpsCost').textContent = `$${q.frame_rate.usd.toFixed(2)} · ${q.frame_rate.note}`;
  } catch (x) { $('upCost').textContent = x.message; }
}
for (const id of ['upRes', 'fpsSel']) $(id).addEventListener('change', upQuote);
$('upCreat').addEventListener('input', e => { $('upCreatOut').textContent = e.target.value; });
async function upAction(btn, path, body) {
  $('upErr').hidden = true; btn.disabled = true;
  try { const n = await post(path, body); S.sel = n.id; S.shown = ''; libKey = ''; await refresh(); } catch (x) { $('upErr').textContent = x.message; $('upErr').hidden = false; }
  btn.disabled = false;
}
$('upGo').onclick = () => upAction($('upGo'), `/api/jobs/${S.sel}/upscale-video`, { resolution: $('upRes').value, flavor: $('upFlavor').value, creativity: Number($('upCreat').value), fps_boost: $('upBoost').checked });
$('fpsGo').onclick = () => upAction($('fpsGo'), `/api/jobs/${S.sel}/framerate`, { fps: $('fpsSel').value });
// faces hidden on this computer: the result is a new video in the library, opened when it is ready
$('faceGo').onclick = async () => {
  const b = $('faceGo'), was = b.textContent; b.disabled = true; b.textContent = tr('Hiding faces…'); $('faceMsg').textContent = '';
  try {
    const pick = [...document.querySelectorAll('#facePick input:checked')].map(c => Number(c.value));
    const n = await post(`/api/jobs/${S.sel}/hide-faces`, { mode: $('faceMode').value, style: $('faceStyle').value, strength: $('faceStrength').value, pick, areas: S.areas || [] });
    const f = n.inputs?.faces;
    S.sel = n.id; S.shown = ''; libKey = ''; await refresh();
    if (f) $('faceMsg').textContent = `${f.hidden} / ${f.people} ${tr('face(s) hidden')}` + (f.areas ? ` · ${f.areas} ${tr('area(s)')}` : '');
    S.areas = []; areaShow();
  } catch (x) { $('faceMsg').textContent = x.message; }
  b.disabled = false; b.textContent = was;
};
// pick faces one by one: thumbnails of each face found (on this computer), the main person marked
$('faceMode').addEventListener('change', async () => {
  const box = $('facePick');
  box.hidden = $('faceMode').value !== 'pick';
  if (box.hidden) return;
  box.innerHTML = `<span class="sub">${esc(tr('Finding the faces…'))}</span>`;
  try {
    const fs = await api(`/api/jobs/${S.sel}/faces`);
    box.innerHTML = fs.length ? fs.map(f => `<label class="face-opt"><input type="checkbox" value="${f.id}" ${f.main ? '' : 'checked'}><img src="${esc(f.thumb)}" alt=""><small>${f.main ? esc(tr('Main person')) + ' · ' : ''}${f.first}s · ${f.seconds}s</small></label>`).join('')
      : `<span class="sub">${esc(tr('No faces were found in this video, so nothing was hidden.'))}</span>`;
  } catch (x) { box.textContent = x.message; }
});
// an area that isn't a face (a number plate, a logo): marked once on a frame, followed through the video by the server
S.areas = [];
function areaShow() {
  $('areaList').innerHTML = S.areas.map((a, i) => `<span class="chip">${esc(tr('Area'))} ${i + 1} · ${a.t.toFixed(1)}s <button type="button" class="linkbtn" data-drop-area="${i}" aria-label="Remove">×</button></span>`).join(' ');
}
$('areaList').addEventListener('click', e => { const i = e.target.dataset.dropArea; if (i !== undefined) { S.areas.splice(Number(i), 1); areaShow(); } });
let areaDraft = null;
$('areaAdd').onclick = () => {
  const v = $('scrOut').querySelector('video'), t = v ? v.currentTime || 0 : 0;
  if (v) v.pause();
  areaDraft = { t, box: null };
  $('areaImg').src = `/api/jobs/${S.sel}/still?t=${t.toFixed(1)}`;
  $('areaRect').hidden = true; $('areaBox').hidden = false;
};
$('areaCancel').onclick = () => { $('areaBox').hidden = true; areaDraft = null; };
$('areaOk').onclick = () => {
  if (!areaDraft?.box) { $('faceMsg').textContent = tr('Drag a box over the area first.'); return; }
  S.areas.push({ t: areaDraft.t, box: areaDraft.box }); areaShow(); $('areaBox').hidden = true; areaDraft = null;
};
(() => {
  const st = $('areaStage'); let p0 = null;
  const at = e => { const r = $('areaImg').getBoundingClientRect(); return [Math.min(1, Math.max(0, (e.clientX - r.left) / r.width)), Math.min(1, Math.max(0, (e.clientY - r.top) / r.height))]; };
  const draw = b => { const r = $('areaImg').getBoundingClientRect(), s0 = st.getBoundingClientRect(), R = $('areaRect');
    Object.assign(R.style, { left: (r.left - s0.left + b[0] * r.width) + 'px', top: (r.top - s0.top + b[1] * r.height) + 'px', width: b[2] * r.width + 'px', height: b[3] * r.height + 'px' }); R.hidden = false; };
  st.addEventListener('pointerdown', e => { if (!areaDraft) return; p0 = at(e); st.setPointerCapture(e.pointerId); e.preventDefault(); });
  st.addEventListener('pointermove', e => { if (!p0) return; const p = at(e); const b = [Math.min(p0[0], p[0]), Math.min(p0[1], p[1]), Math.abs(p[0] - p0[0]), Math.abs(p[1] - p0[1])]; areaDraft.box = b; draw(b); });
  const end = () => { p0 = null; if (areaDraft?.box && (areaDraft.box[2] < 0.01 || areaDraft.box[3] < 0.01)) { areaDraft.box = null; $('areaRect').hidden = true; } };
  st.addEventListener('pointerup', end); st.addEventListener('pointercancel', end);
})();

/* ---------- templates ---------- */
S.tpls = []; S.tpl = null; S.tplVals = {};
async function tplSetup() {
  try { S.tpls = await api('/api/templates'); } catch { return; }
  // the studio's core (video and voice) up front; the rest one click away. Ten cards with clipped descriptions
  // were clutter; a card's description shows once it is picked (2026-12-09)
  // the ad tools sat behind 'Other templates' though an agency's work is mostly ads (2026-12-12)
  const CORE = ['storyboard_film', 'social_ads', 'ad_batch', 'youtube_edit', 'product_launch', 'social_3cut', 'localise_talk'];
  const card = t => `<li><button type="button" data-id="${esc(t.id)}"><b>${esc(t.title)}</b><small>${esc(t.length)}</small></button></li>`;
  const core = CORE.map(id => S.tpls.find(t => t.id === id)).filter(Boolean), rest = S.tpls.filter(t => !CORE.includes(t.id));
  $('tplCards').innerHTML = core.map(card).join('') + (rest.length ? `<li class="tpl-more"><details><summary>Other templates (${rest.length})</summary><ul class="tpl-cards">${rest.map(card).join('')}</ul></details></li>` : '');
  refreshRuns();
}
$('tplCards').addEventListener('click', e => { const b = e.target.closest('button[data-id]'); if (b) pickTpl(b.dataset.id); });
function pickTpl(id) {
  S.tpl = S.tpls.find(t => t.id === id); S.tplVals = {}; S.tplBatch = [];
  for (const b of $('tplCards').querySelectorAll('button')) b.classList.toggle('on', b.dataset.id === id);
  $('tplBody').hidden = false; $('tplWhat').textContent = S.tpl.what; $('tplErr').hidden = true;
  const voices = (S.cfg.providers.find(p => p.tasks.includes('tts') && p.available && p.id !== 'mock') || S.cfg.providers.find(p => p.tasks.includes('tts')))?.options?.tts?.voices || ['Maya'];
  const langs = (S.cfg.providers.find(p => p.tasks.includes('dub') && p.available && p.id !== 'mock') || S.cfg.providers.find(p => p.tasks.includes('dub')))?.options?.dub?.languages || {};
  const langOpts = Object.entries(langs).map(([k, v]) => `<option value="${esc(k)}">${esc(v)}</option>`).join('');
  const field = f => {
    const req = f.required ? ' <small>(required)</small>' : '';
    if (f.type === 'image' || f.type === 'video') return `<label class="drop wide tf" data-id="${f.id}"><input type="file" ${S.tpl?.batch === f.id ? 'multiple' : ''} accept="${f.type === 'image' ? 'image/jpeg,image/png,image/webp' : 'video/*'}"><span class="drop-text"><b>${esc(f.label)}${req}</b><small class="tf-name">Choose a file</small></span></label>`;
    if (f.type === 'scenes') return `<fieldset class="scene-pick" data-id="${f.id}"><legend class="sub">${esc(f.label)}</legend><div class="sp-grid">Loading…</div></fieldset>`;
    if (f.type === 'textarea') return `<label>${esc(f.label)}${req}<textarea rows="${f.id === 'hooks' ? 4 : 2}" data-id="${f.id}" placeholder="${esc(f.placeholder || '')}"></textarea></label>`;
    if (f.type === 'select') return `<label>${esc(f.label)}<select data-id="${f.id}">${f.options.map(o => `<option>${esc(o)}</option>`).join('')}</select></label>`;
    if (f.type === 'product') return `<label>${esc(f.label)}<span class="prod-pick"><select data-id="${f.id}" class="prod-sel">${prodOptions()}</select><button type="button" class="btn ghost prod-manage">Edit cards…</button></span></label>`;
    if (f.type === 'voice') return `<label>${esc(f.label)}<select data-id="${f.id}">${voices.map(o => `<option ${o === 'Serene' ? 'selected' : ''}>${esc(o)}</option>`).join('')}</select></label>`;
    if (f.type === 'number') return `<label>${esc(f.label)}<input type="number" min="0" step="0.1" data-id="${f.id}"></label>`;
    if (f.type === 'checkbox') return `<label class="switch"><input type="checkbox" data-id="${f.id}" ${f.default ? 'checked' : ''}><span>${esc(f.label)}</span></label>`;
    if (f.type === 'langs') return `<fieldset class="langs" data-id="${f.id}"><legend class="sub">${esc(f.label)}${req}</legend>${Object.entries(langs).map(([k, v]) => `<label class="switch tiny"><input type="checkbox" value="${esc(k)}"><span>${esc(v)}</span></label>`).join('')}</fieldset>`;
    if (f.type === 'people') return `<div class="people"><p class="sub"><b>${esc(f.label)}</b> <span class="ppl-sum">…</span> <button type="button" class="linkbtn ppl-edit">Change in brand kit</button></p>
      <textarea rows="2" data-id="${f.id}" placeholder="Only for this run, e.g. a man in his 30s, refined, neutral styling"></textarea></div>`;
    if (f.type === 'direction') return `<div class="direction"><p class="sub"><b>${esc(f.label)}</b> <span class="dir-what"></span></p>
      <span class="inline gap"><select class="dir-preset"></select><input class="dir-place" placeholder="Where (optional), e.g. a kitchen counter"><button type="button" class="btn ghost dir-fill">Fill the shots and look</button></span>
      <span class="inline gap"><label class="btn ghost dir-ad-btn">Copy the structure of an ad you like · free<input type="file" class="dir-ad" accept="video/*" hidden></label><small class="sub dir-ad-note"></small></span>
      <span class="inline gap"><small class="sub">Screen recording? The ad runs from</small><input class="dir-ad-start num" type="number" min="0" step="0.1" placeholder="0" title="Seconds">–<input class="dir-ad-end num" type="number" min="0" step="0.1" placeholder="end" title="Seconds"><small class="sub">s (leave out the player and other screens)</small></span>
      <ul class="notes dir-notes"></ul></div>`;
    if (f.type === 'languages') return `<div class="langlines" data-id="${f.id}"><p class="sub">${esc(f.label)}</p><ul></ul><button type="button" class="linkbtn addlang">+ Add a language</button><template>${langOpts}</template></div>`;
    return `<label>${esc(f.label)}${req}<input data-id="${f.id}" placeholder="${esc(f.placeholder || '')}"></label>`;
  };
  const byId = Object.fromEntries(S.tpl.fields.map(f => [f.id, f]));
  const secs = S.tpl.sections || [{ id: 'main', title: 'Details', fields: S.tpl.fields.map(f => f.id) }];
  const wide = f => ['textarea', 'image', 'video', 'langs', 'languages', 'people', 'checkbox', 'scenes', 'direction'].includes(f.type);
  $('tplFields').innerHTML = secs.map((sec, i) => {
    const fs = sec.fields.map(id => byId[id]).filter(Boolean);
    const need = fs.some(f => f.required);
    const head = sec.toggle
      ? `<label class="switch sec-sw"><input type="checkbox" class="sec-toggle" data-id="${esc(sec.toggle)}" ${sec.toggle_on === false ? '' : 'checked'}><span>Make it</span></label>`
      : need ? '<span class="sec-req">Required</span>' : '';
    return `<section class="tsec${sec.toggle && sec.toggle_on === false ? ' off' : ''}" data-sec="${esc(sec.id)}">
      <header><span class="sec-n">${i + 1}</span><div><h3>${esc(sec.title)}</h3>${sec.hint ? `<p class="sub">${esc(sec.hint)}</p>` : ''}</div>${head}</header>
      <div class="tgrid">${fs.map(f => `<div class="tcell ${wide(f) ? 'wide' : ''}">${field(f)}</div>`).join('')}</div></section>`;
  }).join('');
  renderPeople();
  loadScenePick();
  loadDirection();
  tplQuote();
}
/* direction: presets to start from, and notes on the shots as they are written (free) */
async function loadDirection() {
  const box = $('tplFields').querySelector('.direction'); if (!box) return;
  try { S.dirPresets = S.dirPresets || await api('/api/direction/presets'); } catch { return; }
  box.querySelector('.dir-preset').innerHTML = S.dirPresets.map(p => `<option value="${esc(p.id)}">${esc(p.title)}</option>`).join('');
  const what = () => { box.querySelector('.dir-what').textContent = (S.dirPresets.find(p => p.id === box.querySelector('.dir-preset').value) || {}).what || ''; };
  box.querySelector('.dir-preset').onchange = what; what();
  dirCheck();
}
const dirNotes = notes => notes.map(n => `<li class="n-${n.level === 'warn' ? 'warn' : n.level === 'info' ? 'check' : 'check'}"><b>${n.shot ? esc('Shot ' + n.shot) : esc('Direction')}</b><span><span>${esc(n.text)}</span>${n.fix ? `<br><small class="sub">${esc(n.fix)}</small>` : ''}</span></li>`).join('');
let dirT;
function dirCheck() {
  clearTimeout(dirT);
  dirT = setTimeout(async () => {
    const box = $('tplFields').querySelector('.direction'); if (!box) return;
    const shots = $('tplFields').querySelector('[data-id="shots"]')?.value || '', look = $('tplFields').querySelector('[data-id="look"]')?.value || '';
    if (!shots.trim()) { box.querySelector('.dir-notes').innerHTML = ''; return; }
    try { const r = await post('/api/direction/check', { shots, look }); box.querySelector('.dir-notes').innerHTML = r.notes.length ? dirNotes(r.notes) : '<li class="n-ok"><b>Direction</b><span>The shots vary in size, show a detail and end on the product.</span></li>'; } catch {}
  }, 400);
}
$('tplFields').addEventListener('input', e => { if (e.target.matches('[data-id="shots"], [data-id="look"]')) dirCheck(); });
$('tplFields').addEventListener('change', async e => {
  if (!e.target.classList.contains('dir-ad') || !e.target.files?.[0]) return;
  const box = e.target.closest('.direction'), note = box.querySelector('.dir-ad-note');
  note.textContent = 'Reading the ad…';
  try {
    const a = await uploadFile(e.target.files[0]);
    const st = parseFloat(box.querySelector('.dir-ad-start').value), en = parseFloat(box.querySelector('.dir-ad-end').value);
    const r = await post('/api/structure', { video: a.id, product_name: tplValues().product_name || '',
      start: st > 0 ? st : 0, end: en > 0 ? en : null });
    const sh = $('tplFields').querySelector('[data-id="shots"]'), lk = $('tplFields').querySelector('[data-id="look"]');
    if (sh.value.trim() && !confirm((window.studioLang?.t || (x => x))('Replace the shots and look you wrote with the ad\'s structure?'))) { note.textContent = ''; return; }
    sh.value = r.storyboard.shots; sh.rows = Math.max(sh.rows, r.analysis.shots.length + 1);
    if (lk) lk.value = r.storyboard.look;
    const secSel = $('tplFields').querySelector('[data-id="shot_seconds"]');
    if (secSel) secSel.value = [...secSel.options].map(o => o.value).sort((x, y) => Math.abs(x - r.storyboard.shot_seconds) - Math.abs(y - r.storyboard.shot_seconds))[0];
    S.tplVals.shot_lengths = r.storyboard.lengths;
    S.tplVals.shot_fades = r.storyboard.fades || null;
    S.tplVals.music_bpm = r.storyboard.music_bpm || null;
    note.innerHTML = [r.analysis.pace.text, r.analysis.look.text, r.storyboard.note].filter(Boolean).map(x => `<span>${esc(x)}</span>`).join(' · ');
    dirCheck(); tplQuote();
  } catch (x) { note.textContent = x.message; }
  e.target.value = '';
});
$('tplFields').addEventListener('click', async e => {
  if (!e.target.classList.contains('dir-fill')) return;
  const box = e.target.closest('.direction'), v = tplValues();
  const sh = $('tplFields').querySelector('[data-id="shots"]'), lk = $('tplFields').querySelector('[data-id="look"]');
  if (sh.value.trim() && !confirm((window.studioLang?.t || (x => x))('Replace the shots and look you wrote with the preset?'))) return;
  try {
    const r = await post('/api/direction/fill', { preset: box.querySelector('.dir-preset').value, product_name: v.product_name || '', product_card: v.product_card || null, place: box.querySelector('.dir-place').value.trim() });
    sh.value = r.shots; sh.rows = Math.max(sh.rows, r.shots.split('\n').length + 1); if (lk) lk.value = r.look;
    // the preset's own timing, or none: a preset without it must not keep an ad's lengths from before
    S.tplVals.shot_lengths = r.lengths || null; S.tplVals.shot_fades = r.fades || null;
    if (r.end_card != null) S.tplVals.end_card = r.end_card;
    dirCheck(); tplQuote();
  } catch (x) { box.querySelector('.dir-notes').innerHTML = `<li class="n-warn"><b>Direction</b><span>${esc(x.message)}</span></li>`; }
});
async function loadScenePick() {
  const fs = $('tplFields').querySelector('.scene-pick'); if (!fs) return;
  const was = new Set([...fs.querySelectorAll('input:checked')].map(x => x.value));
  const v = tplValues(), q = new URLSearchParams();
  if (v.product_photo) q.set('product', v.product_photo);
  if (v.product_card) q.set('card', v.product_card);
  if (v.product_name) q.set('name', v.product_name);
  let sc = []; try { sc = await api('/api/scenes?' + q); } catch {}
  // photos added here come first and stay through a reload; another product's pictures are folded away
  sc = [...(S.spExtra || []).filter(x => !sc.some(y => y.asset === x.asset)), ...sc];
  S.spScenes = sc;
  const cell = x => `<div class="sp-cell"><label class="sp"><input type="checkbox" value="${esc(x.asset)}" ${was.has(x.asset) || x.added ? 'checked' : ''}><img src="${esc(x.url)}" alt="">${x.box ? `<i class="sp-box" style="left:${x.box[0] * 100}%;top:${x.box[1] * 100}%;width:${(x.box[2] - x.box[0]) * 100}%;height:${(x.box[3] - x.box[1]) * 100}%"></i>` : ''}</label><small class="sp-tag" title="${esc(x.product_name || '')}"><span>${esc(x.source || 'Picture')}</span> · <span>${x.verdict === 'pass' ? '✓ Checked' : 'Not checked'}</span></small><button type="button" class="linkbtn sp-mark" data-a="${esc(x.asset)}">${x.box ? 'Product marked' : 'Mark product'}</button></div>`;
  const mine = sc.filter(x => x.match !== 'other'), other = sc.filter(x => x.match === 'other');
  const add = '<label class="sp-add"><input type="file" multiple accept="image/jpeg,image/png,image/webp"><span>+ Add photos</span></label>';
  fs.querySelector('.sp-grid').innerHTML = add + mine.map(cell).join('')
    + (mine.length ? '' : '<span class="sub sp-empty">No pictures of this product yet: make a listing, a storyboard or an ad first, or add photos.</span>')
    + (other.length ? `<details class="sp-other"><summary>Pictures of other products (${other.length})</summary><div class="sp-grid">${other.map(cell).join('')}</div></details>` : '');
  for (const x of S.spExtra || []) x.added = false;          // checked once when added; the person decides after
}
$('tplFields').addEventListener('change', async e => {
  const add = e.target.closest('.sp-add');
  if (add && e.target.files?.length) {
    const lab = add.querySelector('span'), files = [...e.target.files];
    S.spExtra = S.spExtra || [];
    for (const [k, f] of files.entries()) {
      lab.textContent = `Uploading ${k + 1} of ${files.length}…`;
      try { const a = await uploadFile(f); S.spExtra.unshift({ asset: a.id, url: a.url, source: 'Added', added: true, match: 'same' }); }
      catch (x) { lab.textContent = `${f.name}: ${x.message}`; return; }
    }
    await loadScenePick(); tplQuote();
    return;
  }
  // a different product: the pictures offered change with it
  if (e.target.closest('[data-id="product_card"],[data-id="product_name"]')) loadScenePick();
});
/* "Use the brand look" in the Images and Video tabs: on by default once the brand kit sets people or a look */
let brandSwInit = false;
async function renderBrandSwitches() {
  if (!S.brand) { try { S.brand = await api('/api/brand'); } catch { return; } }
  const b = S.brand, set = !!(b.people_prompt || b.scene_look);
  if (!brandSwInit) { $('imgBrand').checked = $('genBrand').checked = set; brandSwInit = true; }
  $('imgBrandText').textContent = $('imgBrand').checked ? 'Adds: ' + b.brand_prompt : '';
  $('genBrandText').textContent = $('genBrand').checked ? 'Adds: ' + b.brand_prompt_short : '';
}
for (const id of ['imgBrand', 'genBrand']) $(id).addEventListener('change', renderBrandSwitches);
document.addEventListener('click', async e => { if (e.target.classList.contains('brandsw-edit')) { await loadKit(); $('kit').showModal(); } });
renderBrandSwitches();
async function renderPeople() {
  const el = $('tplFields').querySelector('.ppl-sum'); if (!el) return;
  if (!S.brand) { try { S.brand = await api('/api/brand'); } catch { return; } }
  const b = S.brand, set = b.people_prompt;
  el.textContent = set ? `From the brand kit: ${b.people_summary}.` : 'Not set: the model picks who appears.';
  el.title = set || '';
}
$('tplFields').addEventListener('click', async e => { if (e.target.classList.contains('ppl-edit')) { await loadKit(); $('kit').showModal(); } });
function tplValues() {
  const v = { ...S.tplVals };
  for (const sec of $('tplFields').querySelectorAll('.tsec.off')) for (const el of sec.querySelectorAll('.tgrid [data-id]')) delete v[el.dataset.id];
  for (const el of $('tplFields').querySelectorAll('[data-id]')) {
    const id = el.dataset.id;
    if (el.closest('.tsec.off') && !el.classList.contains('sec-toggle')) continue;
    if (el.classList.contains('tf')) continue;
    if (el.classList.contains('langs') || el.classList.contains('scene-pick')) v[id] = [...el.querySelectorAll('input:checked')].map(x => x.value);
    else if (el.classList.contains('langlines')) { const o = {}; for (const li of el.querySelectorAll('li')) { const l = li.querySelector('select').value, t = li.querySelector('input').value.trim(); if (t) o[l] = t; } v[id] = o; }
    else if (el.type === 'checkbox') v[id] = el.checked;
    else if (el.type === 'number') { if (el.value !== '') v[id] = Number(el.value); }
    else if (el.value.trim() !== '') v[id] = el.value.trim();
  }
  v.project_code = $('tplProject').value.trim(); v.board = $('tplBoard').value || null;
  if ($('tplKit').value) v.brand_kit = $('tplKit').value;
  return v;
}
let quoteTimer;
function tplQuote() {
  clearTimeout(quoteTimer);
  quoteTimer = setTimeout(async () => {
    if (!S.tpl) return;
    try {
      const q = await post(`/api/templates/${S.tpl.id}/quote`, { fields: tplValues() });
      const miss = tplMissing();
      const tr = window.studioLang?.t || (x => x);       // each line on its own, so it can be said in Korean
      S.tplUnknown = q.unknown || [];
      $('tplQuote').innerHTML = `<b>about $${q.usd.toFixed(2)}${S.tplUnknown.length ? esc(tr(' + an unpublished price')) : ''}</b> <span>${q.lines.map(l => `${esc(tr(l.label))} ${esc(tr(l.credits == null ? 'price not published' : `${Math.round(l.credits)} cr`))}`).join(' · ')}</span>`
        + (miss.length ? `<span class="miss">Still needed: ${miss.map(esc).join(' · ')}</span>` : '<span class="ready">Ready to run</span>');
      $('tplGo').disabled = miss.length > 0;
    } catch (x) { $('tplQuote').textContent = x.message; }
  }, 300);
}
$('tplFields').addEventListener('input', tplQuote);
$('tplFields').addEventListener('change', e => {
  const t = e.target.closest('.sec-toggle'); if (!t) return;
  t.closest('.tsec').classList.toggle('off', !t.checked); tplQuote();
});
function tplMissing() {
  if (!S.tpl) return [];
  const v = tplValues();
  const short = f => f.label.replace(/\s*\(.*\)$/, '');
  const byId = Object.fromEntries(S.tpl.fields.map(f => [f.id, f]));
  return S.tpl.fields.filter(f => f.required && !v[f.id]).map(short)          // and a group where any one will do
    .concat((S.tpl.one_of || []).filter(g => !g.some(id => v[id])).map(g => g.map(id => short(byId[id])).join(' or ')));
}
$('tplFields').addEventListener('change', async e => {
  const drop = e.target.closest('.tf');
  if (drop && e.target.files?.length > 1 && S.tpl?.batch === drop.dataset.id) {
    // several videos: each uploaded, then each made with the same settings, one after another
    const files = [...e.target.files], name = drop.querySelector('.tf-name'); S.tplBatch = [];
    for (const [k, f] of files.entries()) {
      name.textContent = `Uploading ${k + 1} of ${files.length}…`;
      try { S.tplBatch.push((await uploadFile(f)).id); } catch (x) { name.textContent = `${f.name}: ${x.message}`; S.tplBatch = []; return; }
    }
    S.tplVals[drop.dataset.id] = S.tplBatch[0];
    name.textContent = `${files.length} videos: each made with these settings, one after another`;
  } else if (drop && e.target.files?.[0]) {
    if (S.tpl?.batch === drop.dataset.id) S.tplBatch = [];
    const f = e.target.files[0]; drop.querySelector('.tf-name').textContent = 'Uploading…';
    try { const a = await uploadFile(f); S.tplVals[drop.dataset.id] = a.id; drop.querySelector('.tf-name').textContent = `${f.name}${a.seconds ? ` · ${Number(a.seconds).toFixed(1)} s` : ''}`; if (drop.dataset.id === 'product_photo') loadScenePick(); }
    catch (x) { drop.querySelector('.tf-name').textContent = x.message; }
  }
  tplQuote();
});
$('tplFields').addEventListener('click', e => {
  if (!e.target.classList.contains('addlang')) return;
  const box = e.target.closest('.langlines');
  box.querySelector('ul').insertAdjacentHTML('beforeend', `<li><select>${box.querySelector('template').innerHTML}</select><input placeholder="The adapted line in that language"><button type="button" class="linkbtn rmlang">Remove</button></li>`);
});
$('tplFields').addEventListener('click', e => { if (e.target.classList.contains('rmlang')) { e.target.closest('li').remove(); tplQuote(); } });
$('tplForm').addEventListener('submit', async e => {
  e.preventDefault(); $('tplErr').hidden = true;
  const tr = window.studioLang?.t || (x => x);
  if ((S.tplUnknown || []).length && !confirm(tr("This model's price isn't published, so the cost is unknown until it runs. Start anyway?"))) return;
  $('tplGo').disabled = true; $('tplGo').textContent = 'Starting…';
  try {
    const batch = S.tpl.batch && (S.tplBatch || []).length > 1 ? S.tplBatch : null;
    for (const id of batch || [null]) await post(`/api/templates/${S.tpl.id}/run`, { fields: id ? { ...tplValues(), [S.tpl.batch]: id } : tplValues() });
    S.tplBatch = [];
    await refreshRuns(); $('runsPanel').scrollIntoView({ behavior: 'smooth' });
  }
  catch (x) { $('tplErr').textContent = x.message; $('tplErr').hidden = false; }
  $('tplGo').disabled = false; $('tplGo').textContent = 'Run template';
});
// step notes from checks come as "Level: text | Level: text"; show one line each, coloured by level
function noteHtml(note) {
  const parts = String(note).split(' | ');
  if (parts.length < 2 && !/^(OK|Check|Fix|Note): /.test(note)) return ` <small>${esc(note)}</small>`;
  return `<ul class="notes">${parts.map(p => { const m = p.match(/^(OK|Check|Fix|Note): (.*)$/); const lv = m ? m[1] : 'Note';
    return `<li class="n-${lv.toLowerCase()}"><b>${esc(lv)}</b>${esc(m ? m[2] : p)}</li>`; }).join('')}</ul>`;
}
const RUN_ST = { running: 'Running', done: 'Done', failed: 'Failed' };
// what waits for this person, by role: sets to review (art director), sets sent back (maker), client comments and
// today's approvals (everyone). Client decisions went unseen and the art director checked each run by hand (2026-12-12)
function needsYou(runs, role, now) {
  const out = [];
  for (const r of runs) {
    const a = r.approval; if (!a) continue;
    if (role === 'ad' && a.stage === 'ad_review') out.push({ id: r.id, r, why: 'Waiting for your review' });
    else if (role !== 'ad' && a.stage === 'draft' && a.last?.action === 'request_changes') out.push({ id: r.id, r, why: `Sent back with ${a.open_comments || 0} open comment(s)` });
    else if (a.stage === 'client_review' && a.client_open) out.push({ id: r.id, r, why: `The client left ${a.client_open} comment(s)` });
    else if (a.stage === 'approved' && a.last && now / 1000 - a.last.t < 86400) out.push({ id: r.id, r, why: 'Approved by the client today', done: true });
  }
  return out;
}
function renderNeeds(runs) {
  const role = S.me?.user?.roles?.includes('ad') ? 'ad' : (() => { try { return localStorage.getItem('ap-role') || 'maker'; } catch { return 'maker'; } })();
  const items = needsYou(runs, role, Date.now()), todo = items.filter(x => !x.done).length;
  const title = id => S.tpls.find(t => t.id === id)?.title || id;
  $('needsYou').hidden = !items.length;
  $('needsYou').innerHTML = items.length ? `<b>Needs you</b> <span class="sub">(${role === 'ad' ? 'art director' : 'maker'})</span><ul>${items.map(x => `<li class="${x.done ? 'nd-done' : ''}"><button type="button" class="linkbtn ap-open" data-id="${esc(x.id)}"><span>${esc(title(x.r.recipe))}</span>${x.r.fields?.product_name ? ' · ' + esc(x.r.fields.product_name) : ''}${x.r.project_code ? ' · ' + esc(x.r.project_code) : ''}</button> <span>${esc(x.why)}</span></li>`).join('')}</ul>` : '';
  document.title = (todo ? `(${todo}) ` : '') + ((S.cfg?.studio || S.cfg?.brand)?.name || document.title.replace(/^\(\d+\) /, ''));
}
async function refreshRuns() {
  let runs; try { runs = await api('/api/runs'); } catch { return; }
  $('runsPanel').hidden = !runs.length;
  renderNeeds(runs);
  const title = id => id === 'review' ? 'Video review' : S.tpls.find(t => t.id === id)?.title || id;
  // one compact row per run, its steps folded away; every step and check written out made one run a screen tall
  // and the history endless (2026-12-09). Redrawn only when something changed, so an opened run stays open.
  const show = S.runsAll ? runs : runs.slice(0, RUNS_SHOWN);
  const key = JSON.stringify([S.runsAll, show.map(r => [r.id, r.status, r.updated_at, r.approval?.stage])]);
  if (key === S.runsKey) return;
  S.runsKey = key;
  const open = new Set([...$('runList').querySelectorAll('details.run-more[open]')].map(d => d.dataset.id));
  $('runList').innerHTML = show.map(r => `<li class="run run-${esc(r.status)}">
    <div class="run-head"><b>${esc(title(r.recipe))}</b><span class="status st-${r.status === 'done' ? 'succeeded' : r.status === 'failed' ? 'failed' : 'running'}">${RUN_ST[r.status] || esc(r.status)}</span><small>${when(r.created_at)}${r.project_code ? ' · ' + esc(r.project_code) : ''}</small></div>
    ${r.error ? `<p class="err">${esc(r.error)}</p>` : ''}
    ${r.recipe === 'amazon_listing' && r.outputs.some(o => o.slot) ? `<button type="button" class="btn lk-open" data-id="${esc(r.id)}">Review listing</button>` : ''}
    ${r.status === 'done' && r.outputs.some(o => o.slot) ? `<button type="button" class="btn ghost ap-open" data-id="${esc(r.id)}">Sign-off</button> <span class="ap-chip ap-${esc(r.approval?.stage || 'draft')}">${esc(r.approval?.label || 'With the maker')}${r.approval?.changed ? ' · changed since approval' : ''}${r.approval?.open_comments ? ` · ${r.approval.open_comments} open comment(s)` : ''}</span>` : ''}
    ${r.recipe === 'storyboard_film' && r.status === 'done' ? `<button type="button" class="btn sb-open" data-id="${esc(r.id)}">Open storyboard</button>` : ''}
    ${r.recipe === 'youtube_edit' && r.status === 'done' && r.fields?._yt?.captions ? `<button type="button" class="btn ghost cap-open" data-id="${esc(r.id)}">Fix captions</button>` : ''}
    ${r.recipe === 'ad_batch' && r.status === 'done' ? `<button type="button" class="btn ab-open" data-id="${esc(r.id)}">Review batch</button> <a class="btn ghost" href="/api/runs/${esc(r.id)}/zip" download>Download passed ads (ZIP)</a>` : ''}
    ${r.recipe === 'social_ads' && r.outputs.some(o => o.slot) ? `<button type="button" class="btn sa-open" data-id="${esc(r.id)}">Review ads</button> <a class="btn ghost" href="/api/runs/${esc(r.id)}/zip" download>Download all (ZIP)</a>` : ''}
    ${r.outputs.length ? outputsHtml(r.outputs) : ''}
    <details class="run-more" data-id="${esc(r.id)}" ${open.has(r.id) ? 'open' : ''}><summary>Steps (${r.steps.length})</summary>
    <ol class="steps">${r.steps.map(s => `<li class="s-${esc(s.status)}"><i></i>${esc(s.title)}${s.note ? noteHtml(s.note) : ''}${s.jobs.length ? ` ${s.jobs.map((j, n) => `<button type="button" class="linkbtn openjob" data-id="${esc(j)}">${s.jobs.length > 1 ? n + 1 : 'view'}</button>`).join(' ')}` : ''}</li>`).join('')}</ol></details></li>`).join('')
    + (runs.length > RUNS_SHOWN ? `<li class="more-row"><button type="button" class="linkbtn runs-toggle">${S.runsAll ? 'Show fewer' : `Show all ${runs.length}`}</button></li>` : '');
}
const RUNS_SHOWN = 4;
// a run's files: one row per clip ("Best moment 1: 9:16 · 4:5 · cover") instead of a button per file with the clip's
// name repeated (a YouTube edit showed 14 long buttons, 2026-12-10); long names cut to their first part, the whole in
// the tooltip
const SHORT_KIND = { 'Shorts, TikTok, Reels 9:16': '9:16', 'Instagram feed 4:5': '4:5', 'Reels cover': 'Cover' };
function outputsHtml(outs) {
  const img = o => /\.(jpe?g|png|webp)$/i.test(o.url);
  const link = (o, text) => img(o)
    ? `<a class="outimg" href="${esc(o.url)}" target="_blank" rel="noopener" title="${esc(o.label)}"><img src="${esc(o.url)}" alt="${esc(o.label)}" loading="lazy"></a>`
    : `<a href="${esc(o.url)}" target="_blank" rel="noopener" title="${esc(o.label)}">${esc(text)}</a>`;
  const groups = new Map(), single = [];
  for (const o of outs) {
    const m = o.label.match(/^(.+?) · (.+)$/);
    if (m && SHORT_KIND[m[2]]) { if (!groups.has(m[1])) groups.set(m[1], []); groups.get(m[1]).push([o, SHORT_KIND[m[2]]]); }
    else single.push(o);
  }
  const brief = l => l.length > 28 && l.includes(' (') ? l.slice(0, l.indexOf(' (')) : l;
  // a finished video (a reel, a shot) goes on the timeline in one click
  const vids = outs.filter(o => /\.mp4$/i.test(o.url) && (o.job || o.asset));
  const send = vids.length ? `<div class="files">${vids.map(o => `<button type="button" class="linkbtn tl-send" data-src="${esc(o.job || o.asset)}" data-label="${esc(brief(o.label))}">${esc(tr('Add to timeline'))}: ${esc(brief(o.label))}</button>`).join('')}</div>` : '';
  return `<div class="files">${single.map(o => link(o, brief(o.label))).join('')}</div>` + send
    + [...groups].map(([name, items]) => `<div class="files out-group"><span class="og-name">${esc(name)}</span>${items.map(([o, k]) => link(o, k)).join('')}</div>`).join('');
}
const tr = s => window.studioLang?.t ? window.studioLang.t(s) : s;
async function tlSend(b) {
  b.disabled = true;
  try { const r = await window.tlAdd(b.dataset.src, b.dataset.label || ''); b.textContent = tr('Added to') + ' ' + r.name; }
  catch (x) { b.disabled = false; b.textContent = x.message; }
}
document.addEventListener('click', e => { const b = e.target.closest('.tl-send'); if (b) tlSend(b); });
// any finished video into sign-off: a timeline edit, a canvas result, a generated clip
document.addEventListener('click', async e => {
  const b = e.target.closest('.ap-send'); if (!b) return;
  b.disabled = true;
  try { const r = await post(`/api/jobs/${encodeURIComponent(b.dataset.job)}/review`, { title: b.dataset.title || '' }); refreshRuns(); await openApproval(r.run); }
  catch (x) { b.textContent = x.message; }
  b.disabled = false;
});
$('runList').addEventListener('click', e => { if (e.target.closest('.runs-toggle')) { S.runsAll = !S.runsAll; refreshRuns(); } });
$('runList').addEventListener('click', e => { const b = e.target.closest('.openjob'); if (b) { document.body.classList.add('tpl-view'); S.sel = b.dataset.id; S.shown = ''; libKey = ''; refresh(); document.querySelector('.monitor').scrollIntoView({ behavior: 'smooth' }); } });

/* ---------- ad set review ---------- */
S.sa = null; S.saVer = 'a'; S.saScenes = [];
const SA_FMT = [['feed_1x1', 'Feed square 1:1'], ['feed_4x5', 'Feed portrait 4:5'], ['story_9x16', 'Story / Reels 9:16']];
$('runList').addEventListener('click', e => { const b = e.target.closest('.sa-open'); if (b) openAds(b.dataset.id); });
async function openAds(id) {
  S.sa = await api('/api/runs/' + id); S.saVer = 'a';
  try { S.saScenes = await api('/api/scenes'); } catch { S.saScenes = []; }
  renderAds(); saFill(); $('saDlg').showModal();
}
function saErr(m) { $('saErr').textContent = m || ''; $('saErr').hidden = !m; }
// a version is A, B (other words for an A/B test) or a language (its own words, laid out free)
const AD_LANGS = { en: 'English', ko: 'Korean', ja: 'Japanese', zh: 'Chinese (Simplified)', es: 'Spanish', fr: 'French', de: 'German' };
const AD_CTA = { en: 'Shop now', ko: '지금 구매', ja: '今すぐ購入', zh: '立即购买', es: 'Comprar ahora', fr: 'Acheter', de: 'Jetzt kaufen' };
const saLangs = () => Object.keys(S.sa.fields._variants || {}).filter(k => AD_LANGS[k]);
function saWords(v) {
  const f = S.sa.fields, x = (f._variants || {})[v] || {};
  if (AD_LANGS[v]) return { ad_headline: x.ad_headline || '', ad_sub: x.ad_sub || '', ad_cta: x.ad_cta || AD_CTA[v], ad_offer: x.ad_offer || '' };
  const pick = k => v === 'b' && x[k] != null ? x[k] : (f[k] || '');
  return { ad_headline: pick('ad_headline'), ad_sub: pick('ad_sub'), ad_cta: pick('ad_cta') || 'Shop now', ad_offer: pick('ad_offer') };
}
function saVersions() {
  const langs = saLangs(), cur = AD_LANGS[S.saVer] && !langs.includes(S.saVer) ? [S.saVer] : [];
  $('saVer').innerHTML = [['a', 'A'], ['b', 'B'], ...langs.concat(cur).map(l => [l, tr(AD_LANGS[l])])]
    .map(([v, l]) => `<button type="button" data-v="${v}" class="${v === S.saVer ? 'on' : ''}">${esc(l)}</button>`).join('')
    + `<select id="saAddLang" aria-label="${esc(tr('Add a language'))}"><option value="">${esc(tr('+ Language'))}</option>${Object.entries(AD_LANGS)
      .filter(([k]) => !langs.includes(k)).map(([k, l]) => `<option value="${k}">${esc(tr(l))}</option>`).join('')}</select>`;
}
function saFill() {
  const v = S.saVer, lang = AD_LANGS[v], w = saWords(v);
  const has = S.sa.outputs.some(o => (o.slot || '').endsWith('_' + v));
  $('saHead').value = w.ad_headline; $('saSubLine').value = w.ad_sub; $('saCta').value = w.ad_cta; $('saOffer').value = w.ad_offer;
  saVersions();
  $('saVerLabel').textContent = lang ? '· ' + tr(lang) : '· ' + tr('version') + ' ' + v.toUpperCase();
  $('saApply').textContent = tr(v === 'b' && !has ? 'Make version B · free' : lang && !has ? 'Lay out this language · free' : 'Update this version · free');
  $('saTranslate').hidden = !lang; $('saTranslate').disabled = !S.cfg?.review_available;
  $('saTranslate').title = S.cfg?.review_available ? '' : tr('Needs Claude on this computer. You can type each language yourself.');
  $('saTranslate').textContent = tr('Translate from version A with Claude') + ` · ${tr('about')} $${S.cfg?.translate_usd ?? 0.05}`;
  $('saBNote').innerHTML = v === 'b' ? (has ? '<button type="button" class="linkbtn" id="saDropB">Remove version B</button>'
    : 'Version B uses the same picture with other words, for an A/B test. Change the headline, then make it.')
    : lang ? (has ? `<button type="button" class="linkbtn" id="saDropLang">${esc(tr('Remove this language'))}</button>`
      : esc(tr('Type the words in this language, or translate them, read them, then lay them out. Laying out is free.'))) : '';
}
function renderAds() {
  const r = S.sa, f = r.fields;
  $('saSub').textContent = `${f.product_name || ''}${r.project_code ? ' · ' + r.project_code : ''}`;
  $('saZip').href = `/api/runs/${encodeURIComponent(r.id)}/zip`;
  const reel = r.outputs.find(o => o.reel || /\.mp4$/i.test(o.url));
  $('saReelLink').innerHTML = reel ? `<a class="linkbtn" href="${esc(reel.url)}" target="_blank" rel="noopener">${esc(reel.label)}</a>` : '';
  const row = (v, title) => {
    const ads = SA_FMT.map(([k, label]) => [r.outputs.find(o => o.slot === (v === 'a' ? k : k + '_' + v)), label, k]).filter(x => x[0]);
    if (!ads.length) return '';
    return `<section class="sa-row"><h4>${esc(title)}</h4><div class="sa-imgs">${ads.map(([o, label, k]) => `<figure class="sa-ad"><a href="${esc(o.url)}" target="_blank" rel="noopener"><img src="${esc(o.url)}" alt=""></a>
      <figcaption>${esc(label)}${(((f._layout || {})[v] || {})[k]) ? ' · arranged by hand' : ''}</figcaption><button type="button" class="btn ghost lay-open" data-fmt="${k}" data-v="${v}">Arrange</button><ul>${(o.checks || []).filter(c => c.level === 'warn').map(c => `<li class="w">${esc(c.text)}</li>`).join('') || '<li>All checks passed.</li>'}</ul></figure>`).join('')}</div></section>`;
  };
  $('saSets').innerHTML = row('a', 'Version A') + row('b', 'Version B') + saLangs().map(l => row(l, tr(AD_LANGS[l]))).join('');
  const cur = '_scene' in f ? f._scene : f.scene_photo;
  const tiles = [`<button type="button" data-scene="" class="${!cur ? 'on' : ''}" title="Product on your brand colour">Product only</button>`]
    .concat(S.saScenes.map(x => `<button type="button" data-scene="${esc(x.asset)}" class="${x.asset === cur ? 'on' : ''}"><img src="${esc(x.url)}" alt=""></button>`));
  $('saBg').innerHTML = tiles.join('');
}
function saBusy(on) {
  S.saBusy = on;
  for (const el of document.querySelectorAll('#saDlg .lk-side button, #saDlg .lk-side input, #saDlg .lk-side select, #saReel')) el.disabled = on;
  $('saSets').style.opacity = on ? 0.55 : 1;
}
async function saPost(body) {
  if (S.saBusy) return;
  saErr(''); saBusy(true);
  try { S.sa = await post(`/api/runs/${S.sa.id}/social`, body); renderAds(); saFill(); } catch (x) { saErr(x.message); }
  saBusy(false);
}
$('saVer').addEventListener('click', e => { const b = e.target.closest('[data-v]'); if (b) { S.saVer = b.dataset.v; saErr(''); saFill(); } });
$('saVer').addEventListener('change', e => { if (e.target.id === 'saAddLang' && e.target.value) { S.saVer = e.target.value; saErr(''); saFill(); $('saHead').focus(); } });
const saTyped = () => ({ ad_headline: $('saHead').value.trim(), ad_sub: $('saSubLine').value.trim(), ad_cta: $('saCta').value.trim(), ad_offer: $('saOffer').value.trim() });
$('saApply').onclick = async () => {
  const b = $('saApply'), t = b.textContent; b.textContent = tr('Updating…');
  if (AD_LANGS[S.saVer]) {
    if (!S.saBusy) {
      saErr(''); saBusy(true);
      try { S.sa = await api(`/api/runs/${S.sa.id}/social/lang/${S.saVer}`, { method: 'PUT', headers: { 'content-type': 'application/json' }, body: JSON.stringify(saTyped()) }); renderAds(); saFill(); }
      catch (x) { saErr(x.message); }
      saBusy(false);
    }
  } else await saPost({ version: S.saVer, changes: saTyped() });
  if (b.textContent === tr('Updating…')) b.textContent = t;
};
// Claude writes a suggestion (asked first, with its price); nothing is laid out until someone has read it
$('saTranslate').onclick = async () => {
  const v = S.saVer, usd = S.cfg?.translate_usd ?? 0.05;
  if (!AD_LANGS[v] || S.saBusy) return;
  if (!confirm(tr('Translate version A into') + ' ' + tr(AD_LANGS[v]) + ` ${tr('with Claude')}? ${tr('About')} $${usd} (${tr('an estimate')}). ${tr('You read and can change every line before it is laid out.')}`)) return;
  saErr(''); saBusy(true); const b = $('saTranslate'); b.textContent = tr('Translating…');
  try {
    const r = await post(`/api/runs/${S.sa.id}/social/translate`, { langs: [v] }), w = r.words[v];
    $('saHead').value = w.ad_headline; $('saSubLine').value = w.ad_sub; $('saCta').value = w.ad_cta; $('saOffer').value = w.ad_offer;
    $('saBNote').textContent = tr('Read the translation and change anything, then lay it out.');
  } catch (x) { saErr(x.message); }
  saBusy(false); b.textContent = tr('Translate from version A with Claude') + ` · ${tr('about')} $${usd}`;
  $('saTranslate').hidden = false;
};
$('saBNote').addEventListener('click', async e => {
  if (e.target.id === 'saDropB') { S.sa = await api(`/api/runs/${S.sa.id}/social/b`, { method: 'DELETE' }); S.saVer = 'a'; renderAds(); saFill(); }
  if (e.target.id === 'saDropLang') { S.sa = await api(`/api/runs/${S.sa.id}/social/lang/${S.saVer}`, { method: 'DELETE' }); S.saVer = 'a'; renderAds(); saFill(); }
});
$('saBg').addEventListener('click', e => { const b = e.target.closest('[data-scene]'); if (b) saPost({ version: 'a', scene: b.dataset.scene }); });
$('saUpload').addEventListener('change', async e => {
  const f = e.target.files[0]; e.target.value = ''; if (!f) return;
  try { const a = await uploadFile(f); S.saScenes.unshift({ asset: a.id, url: a.url }); await saPost({ version: 'a', scene: a.id }); } catch (x) { saErr(x.message); }
});
$('saReel').onclick = async () => {
  if (S.saBusy) return;
  const b = $('saReel'); saBusy(true); b.textContent = 'Making reel…'; saErr('');
  try { S.sa = await post(`/api/runs/${S.sa.id}/social/reel`, {}); renderAds(); } catch (x) { saErr(x.message); }
  saBusy(false); b.textContent = 'Remake reel · free';
};
$('saClose').onclick = () => { $('saDlg').close(); refreshRuns(); };

/* ---------- ad layout editor: drag the words, frame the photo; every change is laid out and checked on this computer ---------- */
const LY = { adj: {}, info: null, busy: false, again: false, mode: 'words' };
$('saSets').addEventListener('click', e => { const b = e.target.closest('.lay-open'); if (b) openLayout(b.dataset.fmt, b.dataset.v); });
function openLayout(fmt, v) {
  const lay = S.sa.fields._layout || {}, own = lay[v] || (AD_LANGS[v] ? lay.a : null) || {};   // a language follows A's hand layout
  Object.assign(LY, { kind: 'social', fmt, v, adj: JSON.parse(JSON.stringify(own[fmt] || {})), info: null, mode: 'words' });
  $('laySub').textContent = `${(SA_FMT.find(x => x[0] === fmt) || [])[1] || fmt} · version ${v.toUpperCase()}`;
  layOpen();
}
// a batch ad: its own hand layout; one that now passes every check joins the set, one that doesn't waits under Held back
function openLayoutBatch(slot) {
  const f = S.ab.fields, o = S.ab.outputs.find(x => x.slot === slot) || (f._held || []).find(x => x.slot === slot);
  Object.assign(LY, { kind: 'batch', slot, fmt: o.format, v: 'a', adj: JSON.parse(JSON.stringify((f._layout_batch || {})[slot] || {})), info: null, mode: 'words' });
  $('laySub').textContent = o.label;
  layOpen();
}
const layBase = () => LY.kind === 'batch' ? `/api/runs/${S.ab.id}/batch/${LY.slot}` : `/api/runs/${S.sa.id}/social`;
function layOpen() {
  $('layScale').value = Math.round((LY.adj.scale || 1) * 100); $('layAlign').value = LY.adj.align || 'center'; $('layTone').value = LY.adj.tone || '';
  $('layZoom').value = Math.round(((LY.adj.photo || {}).zoom || 1) * 100);
  layMode('words'); layErr(''); $('layImg').removeAttribute('src'); $('layDlg').showModal(); layPreview();
}
function layErr(m) { $('layErr').textContent = m || ''; $('layErr').hidden = !m; }
function layMode(m) {
  LY.mode = m; $('layStage').classList.toggle('photo', m === 'photo');
  for (const b of $('layMode').children) b.classList.toggle('on', b.dataset.m === m);
  $('layHint').textContent = m === 'photo' ? 'Drag the photo to frame it; the slider zooms. The product\'s outline shows where it lands.'
    : m === 'parts' ? 'Drag the logo, the words or the button on their own.'
    : 'Drag the words on the ad. The dotted lines are where a story\'s own bars cover it.';
  if (LY.info) layDraw();
}
async function layPreview() {
  if (LY.busy) { LY.again = true; return; }
  LY.busy = true;
  try {
    const r = await post(layBase() + '/preview', { version: LY.v, fmt: LY.fmt, adj: LY.adj });
    LY.info = r.info; LY.checks = r.checks;
    const img = $('layImg');
    await new Promise(ok => { img.onload = ok; img.src = r.image; });
    layDraw(); layErr('');
  } catch (x) { layErr(x.message); }
  LY.busy = false;
  if (LY.again) { LY.again = false; layPreview(); }
}
function layScale() { return $('layImg').clientWidth / LY.info.size[0]; }
function layDraw() {
  const i = LY.info, k = layScale(), [W, H] = i.size, b = i.block;
  Object.assign($('layBlock').style, { left: b[0] * k + 'px', top: b[1] * k + 'px', width: (b[2] - b[0]) * k + 'px', height: (b[3] - b[1]) * k + 'px', transform: '' });
  $('layImg').style.transform = '';
  const story = i.safe[0] > 0.1;
  Object.assign($('laySafe').style, { top: i.safe[0] * H * k + 'px', bottom: i.safe[1] * H * k + 'px', display: story ? '' : 'none' });
  const p = i.product; $('layProd').hidden = !p;
  if (p) Object.assign($('layProd').style, { left: p[0] * k + 'px', top: p[1] * k + 'px', width: (p[2] - p[0]) * k + 'px', height: (p[3] - p[1]) * k + 'px' });
  $('layMode').querySelector('[data-m=photo]').disabled = !i.has_scene; $('layZoom').disabled = !i.has_scene;
  $('layBlock').hidden = LY.mode === 'parts';
  for (const el of [...$('layStage').querySelectorAll('.lay-part')]) el.remove();
  if (LY.mode === 'parts') for (const [name, r] of Object.entries(i.parts || {})) {
    $('layStage').insertAdjacentHTML('beforeend', `<div class="lay-part" data-part="${name}" title="${esc(name)}" style="left:${r[0] * k}px;top:${r[1] * k}px;width:${(r[2] - r[0]) * k}px;height:${(r[3] - r[1]) * k}px"></div>`);
  }
  $('layChecks').innerHTML = (LY.checks || []).filter(c => c.level !== 'info').map(c => `<li class="${c.level === 'warn' ? 'w' : 'ok'}">${esc(c.text)}</li>`).join('');
}
$('layMode').addEventListener('click', e => { const b = e.target.closest('[data-m]'); if (b && !b.disabled) layMode(b.dataset.m); });
$('layStage').addEventListener('pointerdown', e => {
  const part = e.target.closest('.lay-part');
  if (!LY.info || (LY.mode === 'words' && !e.target.closest('#layBlock')) || (LY.mode === 'parts' && !part)) return;
  e.preventDefault();
  const st = $('layStage'), x0 = e.clientX, y0 = e.clientY, k = layScale();
  const el = LY.mode === 'words' ? $('layBlock') : LY.mode === 'parts' ? part : $('layImg');
  st.setPointerCapture(e.pointerId);
  const move = ev => { el.style.transform = `translate(${ev.clientX - x0}px, ${ev.clientY - y0}px)`; };
  const up = ev => {
    st.removeEventListener('pointermove', move); st.removeEventListener('pointerup', up);
    const dx = (ev.clientX - x0) / k, dy = (ev.clientY - y0) / k, [W, H] = LY.info.size;
    if (Math.abs(dx) + Math.abs(dy) < 2) { el.style.transform = ''; return; }
    if (LY.mode === 'words') {
      const b = LY.info.block;
      LY.adj.words = { x: ((b[0] + b[2]) / 2 + dx) / W, y: (b[1] + dy) / H };
      delete LY.adj.parts;                                         // the block moves as one again
    } else if (LY.mode === 'parts') {
      const an = LY.info.anchors || {};
      LY.adj.parts = LY.adj.parts || Object.fromEntries(Object.entries(an).map(([n, a]) => [n, { x: a[0] / W, y: a[1] / H }]));
      const a = an[part.dataset.part];
      LY.adj.parts[part.dataset.part] = { x: (a[0] + dx) / W, y: (a[1] + dy) / H };
    } else {
      const ph = LY.adj.photo || LY.info.photo || { zoom: 1, cx: 0.5, cy: 0.5 };
      const span = (LY.info.photo || {}).span || [W, H];
      LY.adj.photo = { zoom: ph.zoom, cx: ph.cx - dx / span[0], cy: ph.cy - dy / span[1] };
    }
    layPreview();
  };
  st.addEventListener('pointermove', move); st.addEventListener('pointerup', up);
});
$('layZoom').addEventListener('change', () => { const ph = LY.adj.photo || LY.info?.photo || { cx: 0.5, cy: 0.5 }; LY.adj.photo = { cx: ph.cx, cy: ph.cy, zoom: $('layZoom').value / 100 }; layPreview(); });
$('layScale').addEventListener('change', () => { LY.adj.scale = $('layScale').value / 100; layPreview(); });
$('layAlign').addEventListener('change', () => { LY.adj.align = $('layAlign').value; layPreview(); });
$('layTone').addEventListener('change', () => { if ($('layTone').value) LY.adj.tone = $('layTone').value; else delete LY.adj.tone; layPreview(); });
async function laySave(adj, all) {
  layErr('');
  try {
    const r = await post(layBase() + '/layout', { version: LY.v, fmt: LY.fmt, adj, all_sizes: all });
    $('layDlg').close();
    if (LY.kind === 'batch') { S.ab = r; renderBatch(); refreshRuns(); } else { S.sa = r; renderAds(); saFill(); }
  } catch (x) { layErr(x.message); }
}
$('laySave').onclick = () => laySave(LY.adj, false);
$('laySaveAll').onclick = () => laySave(LY.adj, true);
$('layReset').onclick = () => laySave(null, false);
$('layCancel').onclick = () => $('layDlg').close();
window.addEventListener('resize', () => { if ($('layDlg').open && LY.info) layDraw(); });

/* ---------- listing review ---------- */
S.lk = null; S.lkSlot = null; let lkTimer;
const LK_FIELDS = { main: [], benefits: ['feat_headline', 'features', 'feat_footer'], layers: ['layers_headline', 'layers', 'layers_footer'], lifestyle: ['life_headline', 'life_line'],
  steps: ['steps_headline', 'steps_sub', 'steps', 'steps_closing', 'steps_footnote'], size: ['size', 'size_headline'] };
const LK_SCENES = { lifestyle: ['life'], steps: ['step0', 'step1', 'step2'] };
const LK_LEVEL = { ok: 'OK', warn: 'Check', block: 'Fix', info: 'Note' };
$('runList').addEventListener('click', e => { const b = e.target.closest('.lk-open'); if (b) openListing(b.dataset.id); });
async function openListing(id) {
  S.lk = await api('/api/runs/' + id); S.lkSlot = S.lk.outputs.find(o => o.slot)?.slot;
  try { S.lkVidQ = await api(`/api/runs/${id}/video/quote`); } catch { S.lkVidQ = null; }
  renderListing(); $('lkDlg').showModal();
}
function renderListing() {
  const r = S.lk, outs = r.outputs.filter(o => o.slot), o = outs.find(x => x.slot === S.lkSlot) || outs[0];
  if (!o) return;
  S.lkSlot = o.slot;
  const f = r.fields, busy = f._busy || {};
  $('lkSub').textContent = `${f.product_name || ''} · ${outs.length} images · drag to change the upload order`;
  $('lkZip').href = `/api/runs/${encodeURIComponent(r.id)}/zip`;
  const worst = list => (list || []).some(c => c.level === 'block') ? 'block' : (list || []).some(c => c.level === 'warn') ? 'warn' : 'ok';
  $('lkThumbs').innerHTML = outs.map((x, i) => `<li draggable="true" data-slot="${esc(x.slot)}" class="${x.slot === o.slot ? 'on' : ''}">
    <button type="button" class="lk-t" data-slot="${esc(x.slot)}"><img src="${esc(x.url)}" alt=""><span><b>${i + 1}</b> ${esc(x.label.replace(/^\d+ /, ''))}</span><i class="dot d-${worst(x.checks)}"></i></button>
    <span class="lk-mv"><button type="button" data-mv="-1" aria-label="Move up">↑</button><button type="button" data-mv="1" aria-label="Move down">↓</button></span></li>`).join('');
  $('lkImg').src = o.url; $('lkCap').textContent = o.label; $('lkOne').href = o.url;
  const vb = f._video_busy, vids = f._videos || [];
  $('lkVidGo').disabled = !!vb;
  $('lkVidGo').textContent = vb ? 'Making video…' : (vids.length ? 'Remake video' : 'Make video') + (S.lkVidQ ? ` · ~${Math.round(S.lkVidQ.credits)} cr` : '');
  $('lkVid').innerHTML = vids.map(v => `<a class="linkbtn" href="${esc(v.url)}" target="_blank" rel="noopener">${esc(v.format)} video · ${esc(String(v.seconds))} s</a>`).join(' ');
  const sc = r.set_checks || [];
  $('lkSetList').innerHTML = sc.map(c => `<li class="n-${esc((LK_LEVEL[c.level] || 'Note').toLowerCase())}"><b>${esc(LK_LEVEL[c.level] || 'Note')}</b>${esc(c.text)}</li>`).join('');
  const nw = sc.filter(c => c.level === 'warn' || c.level === 'block').length;
  $('lkSetSum').textContent = nw ? `Whole set: ${nw} to check` : 'Whole set';
  if (S.lkCmp && !(r.scene_urls || {})[S.lkCmp]) S.lkCmp = null;
  $('lkCmp').hidden = !S.lkCmp; $('lkImg').hidden = !!S.lkCmp;
  if (S.lkCmp) { $('lkCmpA').src = r.product_url || ''; $('lkCmpB').src = r.scene_urls[S.lkCmp]; $('lkCmpCap').textContent = S.lkCmp === 'life' ? 'Generated scene' : 'Generated step ' + (Number(S.lkCmp.slice(-1)) + 1); }
  $('lkChecks').innerHTML = (o.checks || []).length ? o.checks.map(c => `<li class="n-${esc((LK_LEVEL[c.level] || 'Note').toLowerCase())}"><b>${esc(LK_LEVEL[c.level] || 'Note')}</b>${esc(c.text)}</li>`).join('')
    : '<li class="n-ok"><b>OK</b>No problems found in the wording.</li>';
  const defs = Object.fromEntries((S.tpls.find(t => t.id === 'amazon_listing')?.fields || []).map(x => [x.id, x]));
  const flds = LK_FIELDS[o.slot] || [];
  $('lkEdit').innerHTML = flds.length ? `<h3>Text</h3>${flds.map(id => {
      const d = defs[id] || { label: id, type: 'text' }, v = f[id] || '';
      return d.type === 'textarea' ? `<label>${esc(d.label)}<textarea rows="3" data-k="${esc(id)}">${esc(v)}</textarea></label>`
        : `<label>${esc(d.label)}<input data-k="${esc(id)}" value="${esc(v)}"></label>`;
    }).join('')}<button type="button" class="btn" id="lkApply">Update this image · free</button>` : '<p class="sub">The main image is your photo on pure white; change the photo to change it.</p>';
  const keys = (LK_SCENES[o.slot] || []).filter(k => k === 'life' || Number(k.slice(-1)) < (f.steps || '').split('\n').filter(x => x.trim()).length);
  const gapsHtml = (r.card_gaps || []).length ? `<ul class="notes">${r.card_gaps.map(g => `<li class="n-check"><b>Card</b><span>${esc(g)}<br><button type="button" class="linkbtn prod-manage">Edit card</button></span></li>`).join('')}</ul>` : '';
  const nsc = Object.keys(r.scene_urls || {}).length;
  $('lkSetCmp').hidden = nsc < 2;
  const sdiff = Object.entries(r.set_review?.by_key || {}).filter(([k, v]) => !v.same && !(r.set_review.changed || []).includes(k)).length;
  $('lkSetCmp').textContent = sdiff ? `Compare the whole set (${sdiff} differ)` : 'Compare the whole set';
  $('lkScenes').innerHTML = keys.length ? `<h3>Pictures</h3>${gapsHtml}<div class="lk-scenes">${keys.map(k => {
      const a = (r.scene_urls || {})[k]; const label = k === 'life' ? 'Scene' : 'Step ' + (Number(k.slice(-1)) + 1);
      return `<div class="lk-sc ${S.lkCmp === k ? 'on' : ''}">${a ? `<button type="button" class="lk-cmpbtn" data-k="${esc(k)}" title="Compare with your product photo"><img src="${esc(a)}" alt=""></button>` : '<span class="ph">none</span>'}
        <span>${esc(label)} ${rvBadge((r.scene_reviews || {})[k])}${setBadge(r, k)}</span>${busy[k] ? '<em>Making…</em>' : `<span class="lk-row">${a ? `<button type="button" class="btn ghost lk-fix" data-k="${esc(k)}">Fix part</button>` : ''}<span class="lk-newrow"><select class="lk-n" data-k="${esc(k)}" aria-label="How many new pictures"><option value="1">1</option><option value="2">2</option><option value="4">4</option></select><button type="button" class="btn ghost lk-new" data-k="${esc(k)}">New picture · ~7 cr${retryNote()}</button></span>${(r.scene_takes || {})[k] ? `<button type="button" class="btn lk-takes" data-k="${esc(k)}">Pick from ${r.scene_takes[k].length} new</button>` : ''}${(r.scene_undo || {})[k] ? `<button type="button" class="btn ghost lk-undo" data-k="${esc(k)}">Undo · free</button>` : ''}${a ? `<button type="button" class="btn ghost lk-report" data-k="${esc(k)}">Report a problem</button>` : ''}${a && k !== 'life' ? (f.person_ref === r.fields._scenes[k] ? '<em class="sub">Person for the set</em>' : `<button type="button" class="linkbtn lk-person" data-k="${esc(k)}">Use this person for the set</button>`) : ''}${a && r.review_available && !(r.scene_reviews || {})[k] ? `<button type="button" class="btn ghost lk-check" data-k="${esc(k)}">Check · ~$0.08</button>` : ''}${a ? ((f._ad_busy || {})[k] ? '<em>Making ad version…</em>' : `<button type="button" class="btn ghost lk-ad" data-k="${esc(k)}">Ad version 9:16 · ~7 cr${retryNote()}</button>`) : ''}</span>`}${adVersions(r, k)}</div>`;
    }).join('')}</div>` : '';
  clearTimeout(lkTimer);
  if ((Object.keys(busy).length || vb || Object.keys(f._ad_busy || {}).length) && $('lkDlg').open) lkTimer = setTimeout(async () => { try { S.lk = await api('/api/runs/' + S.lk.id); renderListing(); refreshRuns(); } catch {} }, 3000);
}
$('lkVidGo').onclick = async () => {
  lkErr(''); $('lkVidGo').disabled = true;
  try { S.lk = await post(`/api/runs/${S.lk.id}/video`, { formats: ['16:9', '1:1'], music: true }); renderListing(); }
  catch (x) { lkErr(x.message); $('lkVidGo').disabled = false; }
};
function lkErr(m) { $('lkErr').textContent = m || ''; $('lkErr').hidden = !m; }
$('lkPhone').onclick = () => { const on = !$('lkDlg').classList.toggle('phone') ? false : true; $('lkPhone').setAttribute('aria-pressed', on); $('lkPhone').textContent = on ? 'Full size' : 'Phone size'; };
$('lkClose').onclick = () => { clearTimeout(lkTimer); $('lkDlg').close(); refreshRuns(); };
$('lkThumbs').addEventListener('click', async e => {
  const mv = e.target.closest('[data-mv]');
  if (mv) {
    const order = [...$('lkThumbs').children].map(li => li.dataset.slot), slot = mv.closest('li').dataset.slot, i = order.indexOf(slot), j = i + Number(mv.dataset.mv);
    if (j < 0 || j >= order.length) return;
    [order[i], order[j]] = [order[j], order[i]];
    return lkOrder(order);
  }
  const t = e.target.closest('.lk-t'); if (t) { S.lkSlot = t.dataset.slot; S.lkCmp = null; lkErr(''); renderListing(); }
});
let lkDrag = null;
$('lkThumbs').addEventListener('dragstart', e => { lkDrag = e.target.closest('li')?.dataset.slot; });
$('lkThumbs').addEventListener('dragover', e => e.preventDefault());
$('lkThumbs').addEventListener('drop', e => {
  e.preventDefault(); const to = e.target.closest('li')?.dataset.slot; if (!lkDrag || !to || to === lkDrag) return;
  const order = [...$('lkThumbs').children].map(li => li.dataset.slot).filter(x => x !== lkDrag);
  order.splice(order.indexOf(to), 0, lkDrag); lkOrder(order);
});
async function lkOrder(order) {
  try { S.lk = await post(`/api/runs/${S.lk.id}/order`, { order }); renderListing(); } catch (x) { lkErr(x.message); }
}
$('lkEdit').addEventListener('click', async e => {
  if (e.target.id !== 'lkApply') return;
  const changes = {}; for (const el of $('lkEdit').querySelectorAll('[data-k]')) changes[el.dataset.k] = el.value;
  e.target.disabled = true; e.target.textContent = 'Updating…'; lkErr('');
  try { S.lk = await post(`/api/runs/${S.lk.id}/slots/${S.lkSlot}`, { changes }); renderListing(); } catch (x) { lkErr(x.message); e.target.disabled = false; e.target.textContent = 'Update this image · free'; }
});
$('lkScenes').addEventListener('click', async e => {
  const cb = e.target.closest('.lk-cmpbtn');
  if (cb) { S.lkCmp = S.lkCmp === cb.dataset.k ? null : cb.dataset.k; return renderListing(); }
  const fx = e.target.closest('.lk-fix'); if (fx) return openFix(fx.dataset.k);
  const ad = e.target.closest('.lk-ad');
  if (ad) {
    if (!confirm('Make a tall 9:16 ad version of this picture for about 7 credits?')) return;
    ad.disabled = true; lkErr('');
    try { S.lk = await post(`/api/runs/${S.lk.id}/scenes/${ad.dataset.k}/adscene`, { count: 1 }); renderListing(); } catch (x) { lkErr(x.message); ad.disabled = false; }
    return;
  }
  const am = e.target.closest('.lk-admark');
  if (am) {
    const x = Object.values(S.lk.ad_scenes || {}).flat().find(v => v.asset === am.dataset.a);
    if (x) openBox(x.asset, x.url, x.box, async () => { S.lk = await api('/api/runs/' + S.lk.id); renderListing(); });
    return;
  }
  const pr = e.target.closest('.lk-person');
  if (pr) { try { S.lk = await post(`/api/runs/${S.lk.id}/scenes/${pr.dataset.k}/person`, {}); renderListing(); } catch (x) { lkErr(x.message); } return; }
  const un = e.target.closest('.lk-undo');
  if (un) {
    un.disabled = true; lkErr('');
    try { S.lk = await post(`/api/runs/${S.lk.id}/scenes/${un.dataset.k}/undo`, {}); renderListing(); } catch (x) { lkErr(x.message); un.disabled = false; }
    return;
  }
  const tk = e.target.closest('.lk-takes'); if (tk) return openTakes(tk.dataset.k);
  const rp = e.target.closest('.lk-report'); if (rp) return openReport(rp.dataset.k, S.lk.fields._scenes[rp.dataset.k], S.lk.scene_urls[rp.dataset.k]);
  const ck = e.target.closest('.lk-check');
  if (ck) {
    ck.disabled = true; ck.textContent = 'Checking…'; lkErr('');
    try { S.lk = await post(`/api/runs/${S.lk.id}/scenes/${ck.dataset.k}/review`, { asset: S.lk.fields._scenes[ck.dataset.k] }); renderListing(); }
    catch (x) { lkErr(x.message); ck.disabled = false; ck.textContent = 'Check · ~$0.08'; }
    return;
  }
  const b = e.target.closest('.lk-new'); if (!b) return;
  const n = Number(b.parentElement.querySelector('.lk-n')?.value || 1);
  if (n > 1 && !confirm(`Make ${n} new pictures for about ${n * 7} credits?`)) return;
  b.disabled = true; lkErr('');
  try { S.lk = await post(`/api/runs/${S.lk.id}/scenes/${b.dataset.k}`, { count: n }); renderListing(); } catch (x) { lkErr(x.message); b.disabled = false; }
});

$('lkScenes').addEventListener('change', e => {
  const sel = e.target.closest('.lk-n'); if (!sel) return;
  const n = Number(sel.value), b = sel.parentElement.querySelector('.lk-new');
  b.innerHTML = esc(n > 1 ? `New pictures ×${n} · ~${n * 7} cr` : 'New picture · ~7 cr') + retryNote();
});

/* ---------- compare the whole set ---------- */
function adVersions(r, k) {
  const xs = (r.ad_scenes || {})[k] || []; if (!xs.length) return '';
  return `<div class="lk-ads">${xs.map(x => `<figure><img src="${esc(x.url)}" alt="">${x.copy ? '<span class="rv fail">Copy: not offered</span>'
    : x.verdict === 'fail' ? '<span class="rv fail">Failed check</span>'
    : `<button type="button" class="linkbtn lk-admark" data-a="${esc(x.asset)}">${x.box ? 'Product marked' : 'Mark product'}</button>`}</figure>`).join('')}</div>`;
}
function setBadge(r, k) {
  const v = r.set_review?.by_key?.[k];
  if (!v || v.same || (r.set_review.changed || []).includes(k)) return '';
  return ` <span class="rv diff" title="${esc(v.differences.join('; '))}">Differs from set</span>`;
}
function openSet() {
  $('setErr').hidden = true; renderSet(); $('setDlg').showModal();
}
function renderSet() {
  const r = S.lk, f = r.fields, sr = r.set_review, urls = r.scene_urls || {};
  const keys = Object.keys(urls).sort((a, b) => (a === 'life' ? -1 : b === 'life' ? 1 : a.localeCompare(b)));
  const refKey = keys.find(k => f._scenes[k] === f.person_ref);
  $('setGrid').innerHTML = keys.map(k => {
    const v = sr?.by_key?.[k], changed = (sr?.changed || []).includes(k);
    const label = k === 'life' ? 'Scene' : 'Step ' + (Number(k.slice(-1)) + 1);
    const res = !sr ? '' : changed ? '<span class="sub">Changed since the last check</span>'
      : v ? (v.same ? '<span class="rv pass">Matches</span>' : `<span class="rv diff">Differs</span><ul>${v.differences.map(d => `<li>${esc(d)}</li>`).join('')}</ul>`) : '';
    return `<figure class="${k === refKey ? 'ref' : ''}"><img src="${esc(urls[k])}" alt=""><figcaption><b>${esc(label)}</b>${k === refKey ? ' · <span>Person for the set</span>' : ''}</figcaption>${res}</figure>`;
  }).join('');
  $('setSum').textContent = sr ? (sr.stale ? 'Pictures changed since the last check. ' : '') + sr.summary : (r.review_available ? '' : 'Automatic set check needs Claude on this computer; compare by eye meanwhile.');
  const go = $('setGo'); go.hidden = !r.review_available; go.disabled = false;
  go.textContent = `${sr ? 'Check again' : 'Check the set'} · ~$${(r.set_usd || 0.12).toFixed(2)}`;
}
$('lkSetCmp').onclick = openSet;
$('setGrid').addEventListener('click', e => { if (e.target.tagName === 'IMG') e.target.classList.toggle('big'); });
$('setGo').onclick = async () => {
  if (!confirm(`Check the whole set with Claude for about $${(S.lk.set_usd || 0.12).toFixed(2)}?`)) return;
  const go = $('setGo'); go.disabled = true; go.textContent = 'Checking…'; $('setErr').hidden = true;
  try { S.lk = await post(`/api/runs/${S.lk.id}/set-check`, {}); renderSet(); renderListing(); }
  catch (x) { $('setErr').textContent = x.message; $('setErr').hidden = false; go.disabled = false; renderSet(); }
};

/* ---------- pick one of several new pictures ---------- */
function openTakes(key) {
  const r = S.lk, takes = (r.scene_takes || {})[key] || [], cur = (r.scene_urls || {})[key];
  const card = r.card_photos || [];
  $('takeTitle').textContent = key === 'life' ? 'Pick the scene' : `Pick step ${Number(key.slice(-1)) + 1}`;
  $('takeRef').innerHTML = card.length ? card.map(p => `<figure><img src="${esc(p.url)}" alt=""><figcaption>Real: ${esc(p.part)}</figcaption></figure>`).join('')
    : (r.product_url ? `<figure><img src="${esc(r.product_url)}" alt=""><figcaption>Your product photo</figcaption></figure>` : '');
  $('takeGrid').innerHTML = (cur ? `<figure class="take now"><img src="${esc(cur)}" alt=""><figcaption>In use now</figcaption></figure>` : '')
    + takes.map((t, i) => `<figure class="take ${t.picked ? 'picked' : ''} ${t.review?.verdict === 'fail' ? 'failed' : ''}"><img src="${esc(t.url)}" alt="">${rvDetail(t.review)}<figcaption>${rvBadge(t.review)} <button type="button" class="linkbtn take-rep" data-asset="${esc(t.asset)}" data-url="${esc(t.url)}">Report a problem</button></figcaption><figcaption><button type="button" class="btn ${t.picked ? 'ghost' : ''}" data-asset="${esc(t.asset)}" ${t.url === cur ? 'disabled' : ''}>${t.url === cur ? 'In use' : 'Use this · free'}</button> <button type="button" class="linkbtn take-lb" data-url="${esc(t.url)}">View large</button></figcaption></figure>`).join('');
  $('takeList').innerHTML = !r.review_available && (r.checklist || []).length
    ? `<p class="sub"><b>Check before you pick</b></p><ul class="take-checklist">${r.checklist.map(c => `<li>${esc(c.question)}</li>`).join('')}</ul>` : '';
  $('takeGrid').dataset.k = key; $('takeErr').hidden = true;
  $('takeDlg').showModal();
}
$('takeGrid').addEventListener('click', async e => {
  const lb = e.target.closest('.take-lb');
  if (lb) return openLightbox([{ url: lb.dataset.url, kind: 'img', label: 'This take' }, ...realOf(S.lk)], tr('Compare with the real product'));
  const rp = e.target.closest('.take-rep'); if (rp) { $('takeDlg').close(); return openReport($('takeGrid').dataset.k, rp.dataset.asset, rp.dataset.url); }
  const b = e.target.closest('button[data-asset]'); if (!b) return;
  b.disabled = true; b.textContent = 'Using…';
  try { S.lk = await post(`/api/runs/${S.lk.id}/scenes/${$('takeGrid').dataset.k}/pick`, { asset: b.dataset.asset }); $('takeDlg').close(); renderListing(); }
  catch (x) { $('takeErr').textContent = x.message; $('takeErr').hidden = false; b.disabled = false; }
});

/* ---------- the large view: stills and clips judged at full size, beside the real product ---------- */
// takes were judged on 120 px muted hover thumbnails, though hardware has to be checked from a full-size crop beside
// the real part and clips frame by frame (2026-12-12). items: [{url, kind: 'img' | 'video', label}]
function openLightbox(items, title) {
  items = items.filter(x => x && x.url);
  if (!items.length) return;
  $('lbTitle').textContent = title || 'View large';
  $('lbStage').className = 'lb-stage n' + Math.min(items.length, 3);
  $('lbStage').innerHTML = items.slice(0, 3).map((x, k) => `<figure>${x.kind === 'video'
    ? `<video src="${esc(x.url)}" loop playsinline muted preload="auto"></video><div class="lb-marks" data-k="${k}"></div>`
    : `<span class="lb-pic"><img src="${esc(x.url)}" alt=""></span>`}<figcaption>${esc(x.label || '')}</figcaption></figure>`).join('');
  const vs = lbVideos();
  // the motion check's moments (a jump, a flicker) on a strip under the clip: a click goes to that frame and stops
  items.slice(0, 3).forEach((x, k) => {
    const strip = $('lbStage').querySelector(`.lb-marks[data-k="${k}"]`); if (!strip) return;
    const v = strip.previousElementSibling, marks = (x.marks || []).filter(m => m.t != null);
    strip.hidden = !marks.length;
    const draw = () => { const d = v.duration || 0; if (!d) return;
      strip.innerHTML = marks.map(m => `<button type="button" class="lb-mark ${m.level === 'warn' ? 'warn' : ''}" style="left:${Math.min(100, (m.t / d) * 100)}%" data-t="${m.t}" title="${esc(m.text || '')}" aria-label="${esc(m.text || '')}"></button>`).join(''); };
    v.addEventListener('loadedmetadata', draw); draw();
  });
  for (const el of $('lbDlg').querySelectorAll('.lb-vid')) el.hidden = !vs.length;
  vs.forEach((v, k) => { v.playbackRate = Number($('lbSpeed').value); v.muted = k > 0 || !$('lbSound').checked; v.play().catch(() => {}); });
  if (vs.length > 1) vs[0].ontimeupdate = () => { for (const v of vs.slice(1)) if (Math.abs(v.currentTime - vs[0].currentTime) > 0.08) v.currentTime = vs[0].currentTime; };
  $('lbDlg').showModal();
  $('lbStage').tabIndex = -1; $('lbStage').focus();        // the keys work at once (the speed box took them first)
}
const lbVideos = () => [...$('lbStage').querySelectorAll('video')];
const lbStep = d => lbVideos().forEach(v => { v.pause(); v.currentTime = Math.max(0, Math.min(v.duration || 0, v.currentTime + d / 24)); });
const lbToggle = () => { const vs = lbVideos(); if (!vs.length) return; const go = vs[0].paused; vs.forEach(v => (go ? v.play().catch(() => {}) : v.pause())); };
$('lbSpeed').onchange = () => lbVideos().forEach(v => { v.playbackRate = Number($('lbSpeed').value); });
$('lbSound').onchange = () => lbVideos().forEach((v, k) => { v.muted = k > 0 || !$('lbSound').checked; });
$('lbPrev').onclick = () => lbStep(-1); $('lbNext').onclick = () => lbStep(1); $('lbPlay').onclick = lbToggle;
$('lbDlg').addEventListener('close', () => lbVideos().forEach(v => v.pause()));
$('lbDlg').addEventListener('keydown', e => {
  if (e.target.tagName === 'SELECT' || e.target.tagName === 'INPUT') return;
  if (e.key === ',' || e.key === '.') { e.preventDefault(); lbStep(e.key === '.' ? 1 : -1); }
  else if (e.key === ' ') { e.preventDefault(); lbToggle(); }
});
// a click zooms the picture in where it was clicked; moving over it moves the zoom
const lbOrigin = (p, e) => { const r = p.getBoundingClientRect(); p.querySelector('img').style.transformOrigin = `${((e.clientX - r.left) / r.width) * 100}% ${((e.clientY - r.top) / r.height) * 100}%`; };
$('lbStage').addEventListener('click', e => {
  const mk = e.target.closest('.lb-mark');
  if (mk) { lbVideos().forEach(v => { v.pause(); v.currentTime = Number(mk.dataset.t); }); return; }
  const p = e.target.closest('.lb-pic'); if (!p) return; lbOrigin(p, e); p.classList.toggle('zoom');
});
$('lbStage').addEventListener('mousemove', e => { const p = e.target.closest('.lb-pic.zoom'); if (p) lbOrigin(p, e); });
const realOf = r => (r?.card_photos || []).length ? r.card_photos.slice(0, 1).map(p => ({ url: p.url, kind: 'img', label: 'Real: ' + p.part }))
  : r?.product_url ? [{ url: r.product_url, kind: 'img', label: 'Your product photo' }] : [];

/* ---------- review badges, reports, lessons ---------- */
function rvBadge(rv) {
  if (!rv || !rv.verdict) return '';
  return rv.verdict === 'pass' ? '<span class="rv pass">Checked</span>' : '<span class="rv fail">Failed check</span>';
}
function rvDetail(rv) {
  const bad = (rv?.checks || []).filter(c => !c.ok);
  if (rv?.verdict !== 'fail') return '';
  return `<ul class="rv-fails">${bad.length ? bad.map(c => `<li>${esc(c.title)}: ${esc(c.note)}</li>`).join('') : `<li>${esc(rv.summary || '')}</li>`}</ul>`;
}
const RP = { key: null, asset: null };
function openReport(key, asset, url) {
  Object.assign(RP, { key, asset });
  $('repImg').src = url || ''; $('repText').value = ''; $('repAvoid').value = ''; $('repErr').hidden = true;
  $('repDlg').showModal();
}
async function saveReport() {
  const problem = $('repText').value.trim();
  if (problem.length < 3) { $('repErr').textContent = 'Say what is wrong.'; $('repErr').hidden = false; return false; }
  try {
    const out = await post(`/api/runs/${S.lk.id}/scenes/${RP.key}/report`, { asset: RP.asset, problem, avoid: $('repAvoid').value.trim(),
      scope: document.querySelector('input[name="repScope"]:checked').value });
    S.lk = out.run; renderListing(); $('repDlg').close(); return true;
  } catch (x) { $('repErr').textContent = x.message; $('repErr').hidden = false; return false; }
}
$('repGo').onclick = saveReport;
$('repFix').onclick = async () => {
  const text = $('repAvoid').value.trim() || $('repText').value.trim();
  if (await saveReport() && S.lk.fields._scenes[RP.key] === RP.asset) { openFix(RP.key); $('fixText').value = text; }
};
$('repCancel').onclick = () => $('repDlg').close();
$('kLessons').onclick = async () => {
  const d = await api('/api/lessons');
  $('lesReported').innerHTML = d.reported.length ? d.reported.map(x => `<li><b>${esc(x.title)}</b>${x.guard ? `<small>Prompts say: ${esc(x.guard)}</small>` : ''}<small><span>${x.product ? 'One product' : 'Every product'}</span> · <button type="button" class="linkbtn les-del" data-id="${esc(x.id)}">Remove</button></small></li>`).join('') : '<li class="sub">None yet. Use "Report a problem" on a picture.</li>';
  $('lesBuiltin').innerHTML = d.builtin.map(x => `<li><b>${esc(x.title)}</b><small>Learned from: ${esc(x.from)}</small><small>Check: ${esc(x.check)}</small></li>`).join('');
  $('lesDlg').showModal();
};
$('lesReported').addEventListener('click', async e => {
  const b = e.target.closest('.les-del'); if (!b) return;
  await api('/api/lessons/' + b.dataset.id, { method: 'DELETE' }); b.closest('li').remove();
});

/* ---------- partial fix: paint the part to change ---------- */
const FX = { key: null, ref: null, quote: null, erase: false, drawing: false, last: null, painted: false };
function openFix(key) {
  Object.assign(FX, { key, ref: null, quote: null, painted: false });
  $('fixText').value = ''; $('fixRef').value = ''; $('fixQuote').textContent = ''; fixErr('');
  $('fixIsProduct').checked = true;
  const card = S.products.find(p => p.id === S.lk.fields.product_card);
  $('fixRefNote').textContent = card ? `From the product card "${card.name}": its close-ups and facts go along automatically, unless you add a photo here.`
    : 'A close-up of the real part (a latch, a logo, a stitch) helps the AI copy its exact shape.';
  $('fixGo').textContent = 'Check cost'; $('fixGo').disabled = false;
  const img = $('fixImg');
  img.onload = () => {
    const c = $('fixCanvas'), k = Math.min(1, 1024 / Math.max(img.naturalWidth, img.naturalHeight));
    c.width = Math.round(img.naturalWidth * k); c.height = Math.round(img.naturalHeight * k);
    sizeFixCanvas();
  };
  img.src = S.lk.scene_urls[key];
  $('fixDlg').showModal();
}
function sizeFixCanvas() {
  const img = $('fixImg'), c = $('fixCanvas');
  Object.assign(c.style, { width: img.clientWidth + 'px', height: img.clientHeight + 'px', left: img.offsetLeft + 'px', top: img.offsetTop + 'px' });
}
window.addEventListener('resize', () => { if ($('fixDlg').open) sizeFixCanvas(); });
function fixErr(m) { $('fixErr').textContent = m || ''; $('fixErr').hidden = !m; }
function fixPos(e) {
  const c = $('fixCanvas'), r = c.getBoundingClientRect();
  return [(e.clientX - r.left) * c.width / r.width, (e.clientY - r.top) * c.height / r.height, c.width / r.width];
}
function fixStroke(e) {
  const c = $('fixCanvas'), g = c.getContext('2d'), [x, y, k] = fixPos(e);
  g.globalCompositeOperation = FX.erase ? 'destination-out' : 'source-over';
  g.strokeStyle = g.fillStyle = '#ff2d55'; g.lineCap = g.lineJoin = 'round'; g.lineWidth = Number($('fixBrush').value) * k;
  g.beginPath(); const [lx, ly] = FX.last || [x, y]; g.moveTo(lx, ly); g.lineTo(x, y); g.stroke();
  FX.last = [x, y];
  if (!FX.erase) FX.painted = true;
  resetFixQuote();
}
function resetFixQuote() { if (FX.quote) { FX.quote = null; $('fixQuote').textContent = ''; $('fixGo').textContent = 'Check cost'; } }
$('fixCanvas').addEventListener('pointerdown', e => { FX.drawing = true; FX.last = null; $('fixCanvas').setPointerCapture(e.pointerId); fixStroke(e); });
$('fixCanvas').addEventListener('pointermove', e => { if (FX.drawing) fixStroke(e); });
for (const ev of ['pointerup', 'pointercancel']) $('fixCanvas').addEventListener(ev, () => { FX.drawing = false; FX.last = null; });
$('fixErase').onclick = () => { FX.erase = !FX.erase; $('fixErase').setAttribute('aria-pressed', FX.erase); };
$('fixClear').onclick = () => { const c = $('fixCanvas'); c.getContext('2d').clearRect(0, 0, c.width, c.height); FX.painted = false; resetFixQuote(); };
$('fixText').addEventListener('input', resetFixQuote);
$('fixIsProduct').addEventListener('change', resetFixQuote);
$('fixCancel').onclick = () => $('fixDlg').close();
$('fixRef').addEventListener('change', async e => {
  const f = e.target.files[0]; FX.ref = null; resetFixQuote(); if (!f) return;
  $('fixRefNote').textContent = 'Uploading…';
  try { FX.ref = (await uploadFile(f)).id; $('fixRefNote').textContent = 'The AI will copy the real part from this photo.'; }
  catch (x) { $('fixRefNote').textContent = x.message; }
});
$('fixGo').onclick = async () => {
  const text = $('fixText').value.trim(); fixErr('');
  if (!FX.painted) return fixErr('Paint over the part to change first.');
  if (text.length < 3) return fixErr('Say what should change in the painted part.');
  const body = { instruction: text, mask: $('fixCanvas').toDataURL('image/png'), refs: FX.ref ? [FX.ref] : [], is_product: $('fixIsProduct').checked };
  $('fixGo').disabled = true;
  try {
    if (!FX.quote) {   // first press shows the cost; the second press spends it
      FX.quote = await post(`/api/runs/${S.lk.id}/scenes/${FX.key}/fix`, { ...body, quote_only: true });
      $('fixQuote').textContent = `About ${Math.round(FX.quote.credits)} credits. Only the painted part (${FX.quote.where}) changes; the rest stays as it is. You can undo it for free.`;
      $('fixGo').textContent = `Fix · ~${Math.round(FX.quote.credits)} cr`;
    } else {
      S.lk = await post(`/api/runs/${S.lk.id}/scenes/${FX.key}/fix`, body);
      $('fixDlg').close(); renderListing();
    }
  } catch (x) { fixErr(x.message); }
  $('fixGo').disabled = false;
};

/* ---------- product cards ---------- */
S.products = [];
const PC = { id: null, photos: [] };
function prodOptions(sel) {
  const cur = sel ?? document.querySelector('.prod-sel')?.value ?? '';
  return '<option value="">None</option>' + S.products.map(p => `<option value="${esc(p.id)}" ${p.id === cur ? 'selected' : ''}>${esc(p.name)}</option>`).join('');
}
async function loadProducts() {
  try { S.products = await api('/api/products'); } catch { return; }
  for (const sel of document.querySelectorAll('.prod-sel')) { const cur = sel.value; sel.innerHTML = prodOptions(cur); }
}
function drawProdList() {
  $('prodList').innerHTML = S.products.map(p => `<li><button type="button" data-id="${esc(p.id)}" class="${p.id === PC.id ? 'on' : ''}"><b>${esc(p.name)}</b><small>${p.photos.length} photo${p.photos.length === 1 ? '' : 's'} · ${p.facts.length} fact${p.facts.length === 1 ? '' : 's'}</small></button></li>`).join('')
    || '<li class="sub">No cards yet.</li>';
}
function editProd(p) {
  PC.id = p?.id || null; PC.photos = (p?.photos || []).map(x => ({ ...x }));
  $('pName').value = p?.name || ''; $('pSize').value = p?.size || '';
  $('pFacts').value = (p?.facts || []).join('\n'); $('pAvoid').value = (p?.avoid || []).join('\n');
  $('pColours').value = (p?.colours || []).map(c => `${c.part} = ${c.hex}`).join('\n');
  $('pColourNames').textContent = (p?.colours || []).map(c => `${c.part}: ${c.name}`).join(' · ');
  $('pDel').hidden = !PC.id; pErr(''); drawProdPhotos(); drawProdList(); drawLogo(p);
}
function drawLogo(p) {
  const lg = p?.logo;
  $('pLogo').innerHTML = lg ? `<span class="logo-prev"><img src="${esc(lg.url || '')}" alt="Logo letters"></span> <small>${esc(lg.style === 'light' ? 'Light letters' : 'Dark letters (deboss or dark print)')}${lg.width_mm ? ` · ${lg.width_mm} mm` : ''}</small> <button type="button" class="linkbtn" id="pLogoRm">Remove</button>`
    : '<small class="sub">No logo yet.</small>';
  $('pLogoMm').value = lg?.width_mm || '';
}
function drawProdPhotos() {
  $('pPhotos').innerHTML = PC.photos.map((x, i) => `<li><img src="${esc(x.url || '')}" alt=""><input data-i="${i}" value="${esc(x.part)}" placeholder="Which part, e.g. handle, side view" maxlength="60"><button type="button" class="linkbtn" data-pick="${i}">Pick a colour</button><button type="button" class="linkbtn" data-rm="${i}">Remove</button></li>`).join('');
}
function pErr(m) { $('pErr').textContent = m || ''; $('pErr').hidden = !m; }
async function openProducts() { await loadProducts(); editProd(S.products.find(p => p.id === document.querySelector('.prod-sel')?.value) || S.products[0]); $('prodDlg').showModal(); }
document.addEventListener('click', e => { if (e.target.closest('.prod-manage')) openProducts(); });
$('prodList').addEventListener('click', e => { const b = e.target.closest('button[data-id]'); if (b) editProd(S.products.find(p => p.id === b.dataset.id)); });
$('pPhotos').addEventListener('input', e => { const i = e.target.dataset.i; if (i !== undefined) PC.photos[i].part = e.target.value; });
$('pPhotos').addEventListener('click', e => {
  const i = e.target.dataset.rm; if (i !== undefined) { PC.photos.splice(Number(i), 1); drawProdPhotos(); return; }
  const k = e.target.dataset.pick;
  if (k !== undefined) { const ph = PC.photos[k]; S.boxPick = { asset: ph.asset, part: ph.part }; openBox(null, ph.url, null, null); S.boxPick = { asset: ph.asset, part: ph.part }; }
});
$('pAdd').addEventListener('change', async e => {
  const f = e.target.files[0]; e.target.value = ''; if (!f) return;
  if (PC.photos.length >= 6) return pErr('Up to 6 close-ups per card.');
  pErr('');
  try { const a = await uploadFile(f); PC.photos.push({ asset: a.id, url: a.url, part: '' }); drawProdPhotos(); $('pPhotos').querySelector(`[data-i="${PC.photos.length - 1}"]`)?.focus(); }
  catch (x) { pErr(x.message); }
});
// the logo from a close-up: upload, then drag a box tightly around the letters
$('pLogoFile').addEventListener('change', async e => {
  const f = e.target.files[0]; e.target.value = ''; if (!f) return;
  if (!PC.id) return pErr('Save the card first, then set its logo.');
  try { const a = await uploadFile(f); S.boxLogo = { pid: PC.id, asset: a.id }; openBox(null, a.url, null, null); S.boxLogo = { pid: PC.id, asset: a.id };
    $('boxTitle').textContent = tr('Mark the logo'); } catch (x) { pErr(x.message); }
});
$('pLogo').addEventListener('click', async e => {
  if (e.target.id !== 'pLogoRm' || !PC.id) return;
  try { await api(`/api/products/${PC.id}/logo`, { method: 'DELETE' }); await loadProducts(); editProd(S.products.find(p => p.id === PC.id)); } catch (x) { pErr(x.message); }
});
$('pNew').onclick = () => editProd(null);
$('pSave').onclick = async () => {
  const lines = v => v.split('\n').map(x => x.trim()).filter(Boolean);
  if (!$('pName').value.trim()) return pErr('Give the product a name.');
  if (PC.photos.some(x => !x.part.trim())) return pErr('Say which part each close-up shows.');
  try {
    const c = await post('/api/products', { id: PC.id, name: $('pName').value.trim(), size: $('pSize').value.trim(),
      facts: lines($('pFacts').value), avoid: lines($('pAvoid').value), colours: lines($('pColours').value), photos: PC.photos.map(x => ({ asset: x.asset, part: x.part.trim() })) });
    await loadProducts(); editProd(S.products.find(p => p.id === c.id));
    const sel = document.querySelector('.prod-sel'); if (sel && !sel.value) { sel.value = c.id; }
    pErr(''); $('pSave').textContent = 'Saved'; setTimeout(() => { $('pSave').textContent = 'Save card'; }, 1500);
  } catch (x) { pErr(x.message); }
};
$('pDel').onclick = async () => {
  if (!PC.id || !confirm('Delete this product card?')) return;
  await api('/api/products/' + PC.id, { method: 'DELETE' }); await loadProducts(); editProd(S.products[0]);
};

/* ---------- moodboards ---------- */
S.boards = []; S.bd = null;
async function loadBoards() {
  try { S.boards = await api('/api/boards'); } catch { return; }
  for (const sel of document.querySelectorAll('.boardSel')) {
    const cur = sel.value;
    sel.innerHTML = '<option value="">None</option>' + S.boards.map(b => `<option value="${esc(b.id)}">${esc(b.name)}${b.project_code ? ' · ' + esc(b.project_code) : ''}</option>`).join('');
    sel.value = S.boards.some(b => b.id === cur) ? cur : '';
  }
  $('boardAddSel').innerHTML = S.boards.length ? S.boards.map(b => `<option value="${esc(b.id)}">${esc(b.name)}</option>`).join('') : '<option value="">Create a board first</option>';
  boardNotes();
}
function boardNotes() {
  for (const pre of ['img', 'gen', 'edit']) {
    const b = S.boards.find(x => x.id === $(pre + 'Board').value);
    $(pre + 'BoardNote').innerHTML = b ? `${b.items.length} image${b.items.length === 1 ? '' : 's'}${b.notes ? ' · look: ' + esc(b.notes) : ''}${pre !== 'img' && b.items.length ? ' (video uses the look notes)' : ''}` : '';
  }
  imgEstimate();
}
for (const pre of ['img', 'gen', 'edit']) {
  $(pre + 'Board').addEventListener('change', boardNotes);
  // a project code with its own board picks that board
  $(pre + 'Project').addEventListener('change', () => {
    const b = S.boards.find(x => x.project_code && x.project_code.toLowerCase() === $(pre + 'Project').value.trim().toLowerCase());
    if (b) { $(pre + 'Board').value = b.id; boardNotes(); }
  });
}
document.addEventListener('click', e => { if (e.target.closest('.manageBoards')) openBoards(); });
async function openBoards() { await loadBoards(); drawBdList(); $('boardsDlg').showModal(); }
function drawBdList() {
  $('bdList').innerHTML = S.boards.map(b => `<li><button type="button" data-id="${esc(b.id)}" class="${S.bd?.id === b.id ? 'on' : ''}">
    <span class="bd-thumbs">${b.items.slice(0, 3).map(i => `<img src="${esc(i.url)}" alt="">`).join('')}</span><b>${esc(b.name)}</b><small>${b.items.length} · ${esc(b.project_code || 'no project')}</small></button></li>`).join('') || '<li class="sub">No boards yet.</li>';
}
function editBoard(b) {
  S.bd = JSON.parse(JSON.stringify(b)); $('bdEdit').hidden = false; $('bdMsg').textContent = '';
  $('bdName').value = b.name; $('bdProject').value = b.project_code || ''; $('bdNotes').value = b.notes || '';
  drawBdItems(); drawBdList();
}
function drawBdItems() {
  $('bdItems').innerHTML = S.bd.items.map((it, i) => `<li data-i="${i}"><img src="${esc(it.url)}" alt="">
    <select class="role">${['style', 'product', 'person', 'location'].map(r => `<option ${r === it.role ? 'selected' : ''}>${r}</option>`).join('')}</select>
    <button type="button" class="linkbtn rm">Remove</button></li>`).join('') || '<li class="sub">Add images: product shots, the talent, locations, or style frames.</li>';
}
$('bdList').addEventListener('click', e => { const b = e.target.closest('button[data-id]'); if (b) editBoard(S.boards.find(x => x.id === b.dataset.id)); });
$('bdItems').addEventListener('change', e => { if (e.target.classList.contains('role')) S.bd.items[e.target.closest('li').dataset.i].role = e.target.value; });
$('bdItems').addEventListener('click', e => { if (e.target.classList.contains('rm')) { S.bd.items.splice(Number(e.target.closest('li').dataset.i), 1); drawBdItems(); } });
$('bdNew').onclick = async () => {
  const name = $('bdNewName').value.trim(); if (!name) return;
  try { const b = await post('/api/boards', { name }); $('bdNewName').value = ''; await loadBoards(); editBoard(b); } catch (x) { $('bdMsg').textContent = x.message; }
};
$('bdFiles').addEventListener('change', async e => {
  for (const f of e.target.files) { try { const a = await uploadFile(f); S.bd.items.push({ asset: a.id, role: 'style', url: a.url }); } catch (x) { $('bdMsg').textContent = x.message; } }
  e.target.value = ''; drawBdItems();
});
$('bdSave').onclick = async () => {
  try {
    const b = await api(`/api/boards/${S.bd.id}`, { method: 'PUT', headers: { 'content-type': 'application/json' }, body: JSON.stringify({
      name: $('bdName').value.trim() || S.bd.name, project_code: $('bdProject').value.trim(), notes: $('bdNotes').value.trim(),
      items: S.bd.items.map(i => ({ asset: i.asset, role: i.role })) }) });
    await loadBoards(); editBoard(b); $('bdMsg').textContent = 'Saved.';
  } catch (x) { $('bdMsg').textContent = x.message; }
};
$('bdDelete').onclick = async () => {
  if ($('bdDelete').dataset.armed !== '1') { $('bdDelete').dataset.armed = '1'; $('bdDelete').textContent = 'Click again to delete'; return; }
  await api(`/api/boards/${S.bd.id}`, { method: 'DELETE' }); $('bdDelete').dataset.armed = ''; $('bdDelete').textContent = 'Delete board';
  S.bd = null; $('bdEdit').hidden = true; await loadBoards(); drawBdList();
};
document.addEventListener('click', e => { if (e.target.closest('.addBoard')) { $('boardAddPanel').hidden = !$('boardAddPanel').hidden; $('boardAddMsg').textContent = ''; } });
$('boardAddGo').onclick = async () => {
  const bid = $('boardAddSel').value; if (!bid) { openBoards(); return; }
  try {
    const b = await post(`/api/boards/${bid}/items`, { job: S.sel, role: $('boardAddRole').value });
    $('boardAddMsg').textContent = `Added to ${b.name} (${b.items.length} images).`; loadBoards();
  } catch (x) { $('boardAddMsg').textContent = x.message; }
};

/* ---------- library + monitor ---------- */
const label = s => ({ queued: 'Queued', running: 'Generating', succeeded: 'Done', failed: 'Failed', cancelled: 'Cancelled' }[s] || s);
// dates in the page's language: "Dec 12, 01:23 PM" stayed English on the Korean page (2026-12-12)
const LOCALE = { ko: 'ko-KR', es: 'es-ES', en: 'en-US' };
const when = iso => new Date(iso).toLocaleString(LOCALE[window.studioLang?.get?.()] || 'en-US', { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' });
// a face that got only the material's pattern is not "Real logo laid" (2026-12-12)
const kindOf = j => j.task_type === 'logo_lay' && j.params?.face && j.params.face !== 'top' ? 'Real material laid' : (KIND[j.task_type] || j.task_type);
const IMG_TASKS = ['photo_edit', 'image_gen', 'image_upscale', 'logo_lay', 'erase'];
const isImg = j => IMG_TASKS.includes(j.task_type);
const outUrl = j => (isImg(j) || ['tts', 'music', 'sfx', 'video_sfx'].includes(j.task_type)) ? j.inputs.result_asset?.url : `/files/outputs/${j.output_path}`;
const KIND = { video_upscale: 'Upscaled video', frame_rate: 'Smooth motion', tts: 'Voiceover', music: 'Music', sfx: 'Sound effect', video_sfx: 'Sound for clip', dub: 'Dubbed', mix: 'Sound mix', image_gen: 'Image', image_upscale: 'Upscaled image', photo_edit: 'Photo clean-up', performance: 'Dance', text_to_video: 'Text to video', image_to_video: 'Image to video', video_edit: 'Video edit', sequence: 'Edit', end_card: 'Closing logo', import: 'Imported video', face_blur: 'Faces hidden', timeline: 'Timeline edit', logo_lay: 'Real logo laid', erase: 'Removed from the picture' };
const REVIEW = { draft: 'Draft', review: 'In review', approved: 'Approved', rejected: 'Rejected' };
const isAud = j => ['tts', 'music', 'sfx', 'video_sfx'].includes(j.task_type);
const isVideo = j => j.status === 'succeeded' && !isImg(j) && !isAud(j);

// older work, loaded on request ("Show older work"); the newest come with every refresh
S.older = []; S.olderDone = false;
async function loadOlderJobs() {
  const last = (S.older.length ? S.older : S.jobs).at(-1); if (!last) return;
  const more = await api(`/api/jobs?limit=60&before=${encodeURIComponent(last.id)}`).catch(() => []);
  const have = new Set([...S.jobs, ...S.older].map(j => j.id));
  S.older.push(...more.filter(j => !have.has(j.id)));
  S.olderDone = more.length < 60; S.libAll = true; libKey = ''; refresh();
}
const allJobs = () => { const ids = new Set(S.jobs.map(j => j.id)); const out = [...S.jobs]; for (const j of [...S.older, ...(S.libHits || [])]) if (!ids.has(j.id)) { ids.add(j.id); out.push(j); } return out; };
// search: words in the title (product, template, shot), the prompt or the project, across all work, older included
function searched(list) {
  const q = (S.libQ || '').toLowerCase().split(/\s+/).filter(Boolean); if (!q.length) return list;
  const hit = new Set((S.libHits || []).map(j => j.id));
  return list.filter(j => hit.has(j.id) || q.every(w => `${j.title || ''} ${j.params?.prompt || ''} ${j.project_code || ''}`.toLowerCase().includes(w)));
}
let libQTimer;
$('fSearch').addEventListener('input', () => {
  clearTimeout(libQTimer);
  libQTimer = setTimeout(async () => {
    const q = $('fSearch').value.trim(); S.libQ = q;
    S.libHits = q ? await api('/api/jobs?limit=200&q=' + encodeURIComponent(q)).catch(() => []) : null;
    if ($('fSearch').value.trim() === q) { libKey = ''; refresh(); }
  }, 300);
});
function filtered() {
  const p = $('fProject').value, st = $('fStatus').value, k = $('fKind').value, star = $('fStar').checked;
  const stOk = j => !st || (st === 'rejected' ? j.review_status === 'rejected' : st === 'signed' ? j.signoff?.stage === 'approved' : !!j.signoff && j.signoff.stage !== 'approved');
  return searched(allJobs()).filter(j => (!p || (j.project_code || '') === p) && stOk(j)
    && (!k || (k === 'gen' ? ['text_to_video', 'image_to_video'].includes(j.task_type) : k === 'img' ? ['image_gen', 'image_upscale'].includes(j.task_type) : k === 'aud' ? isAud(j) : j.task_type === k)) && (!star || j.starred));
}
let libKey = '';
async function refresh() {
  try { S.jobs = await api('/api/jobs'); } catch { return; }
  checkEdit();
  if (!S.sel && S.jobs[0]) S.sel = S.jobs[0].id;
  if (!S.projects || Date.now() - (S.projectsAt || 0) > 30000) {      // every project, not only the newest jobs'
    S.projectsAt = Date.now(); S.projects = await api('/api/projects').catch(() => S.projects || []);
  }
  const projects = [...new Set([...(S.projects || []), ...S.jobs.map(j => j.project_code).filter(Boolean)])].sort();
  const curP = $('fProject').value;
  $('fProject').innerHTML = '<option value="">All projects</option>' + projects.map(p => `<option ${p === curP ? 'selected' : ''}>${esc(p)}</option>`).join('');
  const groups = {}; for (const j of S.jobs) if (j.group_id) groups[j.group_id] = (groups[j.group_id] || 0) + 1;
  // the newest few, the rest on request: all 126 at once made the page 120 phone screens long (2026-12-09)
  const all = filtered(), list = S.libAll ? all : all.slice(0, LIB_SHOWN);
  const key = JSON.stringify([window.studioLang?.get?.(), S.libQ, S.libAll, all.length, S.older.length, S.olderDone, list.map(j => [j.id, j.status, Math.round((j.progress || 0) * 20), j.review_status, j.signoff?.stage, j.starred, j.id === S.sel])]);
  if (key !== libKey) {   // rebuild only when something changed, so hover-play isn't interrupted
    libKey = key;
    $('jobs').innerHTML = list.length ? list.map(j => {
      const done = j.status === 'succeeded';
      const media = done && isAud(j) ? `<span class="aud-tile"><span class="wave">${'<i></i>'.repeat(14)}</span><span>${esc(KIND[j.task_type])}${j.inputs.result_asset?.seconds ? ' · ' + Number(j.inputs.result_asset.seconds).toFixed(1) + ' s' : ''}</span></span>`
        : done && isImg(j) ? `<img src="${esc(outUrl(j))}" alt="" loading="lazy">`
        : done ? `<video src="${esc(outUrl(j))}" ${j.inputs.thumb ? `poster="/files/outputs/${esc(j.inputs.thumb)}"` : ''} muted loop playsinline preload="none"></video>`
        : (j.inputs.character_url ? `<img src="${esc(j.inputs.character_url)}" alt="">` : `<span class="ph">${label(j.status)}</span>`);
      const pct = j.status === 'running' ? `<i class="prog" style="width:${Math.round((j.progress || 0) * 100)}%"></i>` : '';
      const take = j.group_id ? `<span class="badge">Take ${j.take}/${groups[j.group_id]}</span>` : '';
      // only the real sign-off says approved; a person's own call is shortlist (star) or reject
      const rv = j.signoff ? `<span class="badge rv-${j.signoff.stage === 'approved' ? 'approved' : 'review'}">${esc(j.signoff.label)}</span>`
        : j.review_status === 'rejected' ? `<span class="badge rv-rejected">${esc('Rejected')}</span>` : '';
      const kind = j.inputs.test ? '3 s test' : kindOf(j);
      // a title a person reads (product · template · shot); the full prompt stays in the tooltip and the monitor
      // the studio's own words in a title ("Storyboard", "Shot 2 clip") in the page's language; a person's prompt as written
      // (titles sit where the page's translator never looks, so they stayed English, 2026-12-12)
      const full = j.params.prompt || j.params.instruction || kind, title = (j.title || full).split(' · ').map(tr).join(' · ');
      return `<li data-id="${esc(j.id)}" class="${j.id === S.sel ? 'sel' : ''}" tabindex="0" role="button" aria-label="${esc(kind)}, ${esc(label(j.status))}: ${esc(title.slice(0, 80))}">
        <span class="g-media">${media}${pct}<span class="g-badges">${take}${rv}${j.starred ? '<span class="badge star-b">★</span>' : ''}</span></span>
        <span class="g-text"><b class="st-${esc(j.status)}">${esc(kind)}${j.status !== 'succeeded' ? ' · ' + label(j.status) : ''}</b>
        <small title="${esc(full)}">${esc(title)}</small><small>${when(j.created_at)}${j.project_code ? ' · ' + esc(j.project_code) : ''}</small></span></li>`;
    }).join('') + (all.length > LIB_SHOWN ? `<li class="more-row"><button type="button" class="linkbtn lib-toggle">${S.libAll ? 'Show fewer' : `Show all ${all.length}`}</button></li>` : '')
      + (S.libAll && !S.olderDone && S.jobs.length >= 50 ? `<li class="more-row"><button type="button" class="linkbtn lib-older">Show older work</button></li>` : '')
      : `<li class="none">${S.libQ ? 'Nothing matches the search.' : 'Nothing here yet.'}</li>`;
  }
  showMonitor();
  spend();
  if (S.tpls.length) refreshRuns();
}
for (const id of ['fProject', 'fStatus', 'fKind', 'fStar']) $(id).addEventListener('change', () => { libKey = ''; refresh(); });
// hover to play, like a contact sheet
$('jobs').addEventListener('mouseover', e => { const v = e.target.closest('li')?.querySelector('video'); if (v) v.play().catch(() => {}); });
$('jobs').addEventListener('mouseout', e => { const v = e.target.closest('li')?.querySelector('video'); if (v && !e.relatedTarget?.closest?.('li')?.contains(v)) v.pause(); });
const LIB_SHOWN = 12;
// opening a library item shows it in the monitor and brings the monitor into view: on Templates the monitor was hidden
// and elsewhere it updated far above the library, so a click seemed to do nothing (2026-12-11)
async function openLibraryItem(id) {
  document.body.classList.add('tpl-view');
  S.sel = id; S.shown = ''; libKey = '';
  await refresh();
  const m = document.querySelector('.monitor'), r = m.getBoundingClientRect();
  if (r.top < 0 || r.top > innerHeight * 0.6) m.scrollIntoView({ behavior: 'smooth', block: 'start' });
}
$('jobs').addEventListener('click', e => {
  if (e.target.closest('.lib-toggle')) { S.libAll = !S.libAll; libKey = ''; refresh(); return; }
  if (e.target.closest('.lib-older')) { loadOlderJobs(); return; }
  const li = e.target.closest('li[data-id]'); if (!li) return;
  openLibraryItem(li.dataset.id);
});
$('jobs').addEventListener('keydown', e => {          // the library works from the keyboard too
  const li = e.target.closest('li[data-id]'); if (!li || (e.key !== 'Enter' && e.key !== ' ')) return;
  e.preventDefault(); openLibraryItem(li.dataset.id);
});

function showMonitor() {
  const j = allJobs().find(x => x.id === S.sel); if (!j) return;
  const st = $('monStatus');
  st.className = 'status st-' + j.status;
  st.textContent = label(j.status) + (j.status === 'running' ? ` ${Math.round((j.progress || 0) * 100)}%` : '');
  $('monBar').hidden = j.status !== 'running';
  $('monBarFill').style.width = `${Math.round((j.progress || 0) * 100)}%`;
  // where it was made, in words: "local / ffmpeg" and "mock / mock-1" meant nothing to a person
  const where = j.provider === 'local' ? 'Made on this computer' : j.provider === 'mock' ? 'Offline demo' : `${j.provider} / ${j.model}`;
  const cost = j.est_usd != null ? ` · ${tr('est.')} $${Number(j.est_usd).toFixed(2)}` : '';
  $('monMeta').textContent = `${tr(where)}${cost}${j.project_code ? ' · ' + j.project_code : ''}${j.group_id ? ` · ${tr('take')} ${j.take}` : ''}${j.error ? ' · ' + tr(j.error) : ''}`;
  // what a free step on this computer did (the shadow removed too, the material's pattern laid on a plain lid)
  const notes = Array.isArray(j.inputs?.notes) ? j.inputs.notes.filter(n => typeof n === 'string') : [];
  $('monNotes').hidden = !notes.length; $('monNotes').textContent = notes.map(tr).join(' ');
  const key = j.id + j.status; if (key === S.shown) return; S.shown = key;
  // pictures made on this computer from another picture (the real logo laid, something removed) show as pictures,
  // beside the original: they showed as an empty video player (2026-12-12)
  const local = j.task_type === 'logo_lay' || j.task_type === 'erase';
  const photo = j.task_type === 'photo_edit' || j.task_type === 'image_upscale' || local, seq = j.task_type === 'sequence' || j.task_type === 'mix', img = j.task_type === 'image_gen', aud = isAud(j);
  const gen = j.task_type === 'text_to_video' || j.task_type === 'image_to_video';
  const refFig = $('scrRef').closest('figure'); refFig.hidden = seq;
  if (aud) $('scrRef').innerHTML = `<p class="prompt">${esc(j.params.text || j.params.prompt || 'Sound for the clip')}</p>`;
  if (img) {
    const refs = j.params.refs || [];
    $('scrRef').innerHTML = `<div class="prompt">${esc(j.params.prompt)}${refs.length ? `<div class="refthumbs">${refs.map(r => `<img src="${esc(r.url)}" alt="">`).join('')}</div>` : ''}</div>`;
  }
  if (!img && !aud) $('scrRef').innerHTML = seq ? '' : photo ? `<img src="${esc(j.inputs.character_url || j.inputs.source_url || '')}" alt="Original">`
    : gen ? (j.inputs.character_url ? `<img src="${esc(j.inputs.character_url)}" alt="First frame">` : `<p class="prompt">${esc(j.params.prompt)}</p>`)
    : `<video src="${esc(j.inputs.reference_url)}" muted loop autoplay playsinline></video>`;
  refFig.querySelector('figcaption').textContent = aud ? (j.task_type === 'tts' ? `Script · voice ${j.params.voice}` : 'Prompt') : img ? 'Prompt and references' : photo ? 'Original' : gen ? (j.inputs.continues ? 'Continues from the last frame' : j.inputs.character_url ? 'First frame' : 'Prompt') : j.task_type === 'video_edit' ? 'Original clip' : 'Reference (what the model saw)';
  $('outCap').textContent = j.task_type === 'video_upscale' || j.task_type === 'frame_rate' ? j.params.prompt : aud ? `${KIND[j.task_type]} · ${j.model}` : j.task_type === 'dub' ? j.params.prompt : img ? `${j.model}${j.group_id ? ` · image ${j.take}` : ''}` : j.task_type === 'image_upscale' ? 'Upscaled' : local ? kindOf(j) : photo ? 'Cleaned photo' : seq ? j.params.prompt : j.task_type === 'video_edit' ? `Edited: ${j.params.prompt}` : (j.inputs.audio ? 'Result, with the song' : 'Result');
  $('scrOut').innerHTML = j.status === 'succeeded'
    ? (aud ? `<div class="aud-player"><span class="wave big">${'<i></i>'.repeat(28)}</span><audio src="${esc(outUrl(j))}" controls></audio></div>` : photo || img ? `<img src="${esc(outUrl(j))}" alt="Result">` : `<video src="${esc(outUrl(j))}" controls loop autoplay playsinline></video>`)
    : `<span class="empty">${['failed', 'cancelled'].includes(j.status) ? label(j.status) : 'Generating…'}</span>`;
  const links = [];
  if (isVideo(j) && j.inputs.compare) links.push(`<a href="/files/outputs/${esc(j.inputs.compare)}" target="_blank" rel="noopener">Side-by-side with the ${j.task_type === 'video_edit' ? 'original' : 'reference'}</a>`);
  if (isVideo(j) && j.inputs.test) links.push('Test passed. Press Generate to make the full length.');
  if (j.inputs.finish_error) links.push('Finishing step failed: ' + esc(j.inputs.finish_error));
  if (j.inputs.keep_set) links.push(`<span class="${j.inputs.keep_set.moved > 0.25 ? 'w' : 'ok'}">${esc(tr(j.inputs.keep_set.note))}</span>`);
  if (j.inputs.keep_set_error) links.push(`<span class="w">${esc(tr("The photo's background couldn't be kept; this is the avatar clip as it came."))} (${esc(j.inputs.keep_set_error)})</span>`);
  const sc = j.inputs.speech_check;               // the video listened to and compared with its script
  if (sc) links.push(sc.verdict === 'ok' ? `<span class="ok">${esc(tr('Speech check: it says the script.'))}</span>`
    : `<span class="w">${esc(tr('Speech check: listen before using it.'))} ${esc(tr('Heard'))}: “${esc(sc.heard)}”`
      + (sc.extra.length ? ` · ${esc(tr('not in the script'))}: ${esc(sc.extra.join(', '))}` : '')
      + (sc.missing.length ? ` · ${esc(tr('missing'))}: ${esc(sc.missing.join(', '))}` : '')
      + ((sc.unclear || []).length ? ` · ${esc(tr('unclear'))}: ${esc(sc.unclear.join(', '))}` : '')
      + ((sc.slow || []).length ? ` · ${esc(tr('stalls'))}: ${esc(sc.slow.join(', '))}` : '') + '</span>');
  if (aud && j.status === 'succeeded') links.push(`<a href="${esc(outUrl(j))}" download>Download audio</a>`, 'Use it on a clip: open the clip, then Sound → Mix.');
  $('monLinks').innerHTML = links.join(' · ');
  renderMotion(j);
  renderFilm(j);
  // review + actions
  $('review').hidden = j.status !== 'succeeded';
  $('rejectBtn').setAttribute('aria-pressed', j.review_status === 'rejected');
  $('rejectBtn').textContent = j.review_status === 'rejected' ? 'Rejected · undo' : 'Reject';
  $('starBtn').setAttribute('aria-pressed', !!j.starred);
  $('signChip').hidden = !j.signoff; $('signChip').dataset.run = j.run || '';
  if (j.signoff) $('signChip').textContent = j.signoff.stage === 'approved' ? `Sign-off: approved${j.signoff.by ? ' · ' + j.signoff.by : ''}` : `Sign-off: ${j.signoff.label}`;
  const pic = j.status === 'succeeded' && j.inputs.result_asset && isImg(j), vid = j.status === 'succeeded' && isVideo(j);
  $('sendSign').hidden = !!j.signoff || !(pic || vid);
  $('noteInput').value = j.note || '';
  $('actions').hidden = !isVideo(j);
  // a picture made here (logo laid, something removed) takes the next step too: a hook removed, then the logo, then a side
  const imgDone = j.status === 'succeeded' && (img || photo) && j.inputs.result_asset;
  $('imgActions').hidden = !imgDone; imgActionErr('');
  $('imgVary').hidden = !img; $('imgUpscale').hidden = j.task_type === 'image_upscale';
  $('imgReuse').hidden = !(j.task_type === 'image_gen' && j.params.user_prompt && (!j.run || j.recipe === 'review'));
  if (imgDone) priceImgActions(j);
  if (imgDone) $('imgDl').href = outUrl(j);
  // the other images made in the same set, to compare side by side
  const set = j.group_id ? S.jobs.filter(x => x.group_id === j.group_id).sort((a, b) => a.take - b.take) : [];
  $('setStrip').hidden = set.length < 2;
  $('setStrip').innerHTML = set.map(x => `<button type="button" data-id="${esc(x.id)}" class="${x.id === j.id ? 'on' : ''}" aria-label="Take ${x.take}">${
    x.status === 'succeeded' ? (isImg(x) ? `<img src="${esc(outUrl(x))}" alt="">` : (x.inputs.thumb ? `<img src="/files/outputs/${esc(x.inputs.thumb)}" alt="">` : `<span>${x.take}</span>`)) : `<span>${label(x.status)}</span>`}</button>`).join('');
  $('dlLink').href = isVideo(j) ? outUrl(j) : '#';
  const ts = $('tlSendJob'); ts.hidden = !(isVideo(j) && j.status === 'succeeded'); ts.disabled = false;
  ts.dataset.src = j.id; ts.dataset.label = (j.params.prompt || '').slice(0, 80); ts.textContent = tr('Add to timeline');
  const as = $('apSendJob'); as.hidden = ts.hidden; as.dataset.job = j.id; as.dataset.title = (j.params.prompt || '').slice(0, 80);
  for (const id of ['continuePanel', 'deliverPanel', 'boardAddPanel', 'soundPanel', 'upPanel', 'facePanel']) $(id).hidden = true;
  locSetup(j);
  if (isVideo(j)) soundCosts(j);
  $('dFiles').innerHTML = (j.inputs.deliveries || []).map(fileLi).join('');
  if (j.inputs.deliveries?.length) $('deliverPanel').hidden = false;
}

$('setStrip').addEventListener('click', e => { const b = e.target.closest('button[data-id]'); if (b) { S.sel = b.dataset.id; S.shown = ''; libKey = ''; refresh(); } });

/* review */
async function saveReview(data) {
  const j = allJobs().find(x => x.id === S.sel); if (!j) return;
  try { Object.assign(j, await api(`/api/jobs/${j.id}/review`, { method: 'PATCH', headers: { 'content-type': 'application/json' }, body: JSON.stringify(data) })); } catch { return; }
  S.shown = ''; libKey = ''; showMonitor(); refresh();
}
$('rejectBtn').onclick = () => saveReview({ review_status: $('rejectBtn').getAttribute('aria-pressed') === 'true' ? 'draft' : 'rejected' });
$('signChip').onclick = () => { if ($('signChip').dataset.run) openApproval($('signChip').dataset.run); };
// a clip goes on its own; a picture goes with the other takes of its generation, as one contact sheet
$('sendSign').onclick = async () => {
  const j = allJobs().find(x => x.id === S.sel); if (!j) return;
  $('sendSign').disabled = true;
  try {
    let r;
    if (isVideo(j)) r = await post(`/api/jobs/${encodeURIComponent(j.id)}/review`, { title: j.title || '' });
    else {
      const group = j.group_id ? allJobs().filter(x => x.group_id === j.group_id && x.status === 'succeeded' && x.inputs.result_asset && x.review_status !== 'rejected') : [j];
      if (!confirm(tr(`Send ${group.length} picture(s) for sign-off as one contact sheet?`))) { $('sendSign').disabled = false; return; }
      r = await post('/api/review-set', { jobs: group.map(x => x.id), title: (j.title || '').slice(0, 80) });
    }
    S.shown = ''; libKey = ''; await refresh(); refreshRuns(); await openApproval(r.run);
  } catch (x) { imgActionErr(x.message); }
  $('sendSign').disabled = false;
};
$('starBtn').onclick = () => saveReview({ starred: $('starBtn').getAttribute('aria-pressed') !== 'true' });
$('noteInput').addEventListener('change', () => saveReview({ note: $('noteInput').value }));

/* action panels */
$('actions').addEventListener('click', e => {
  const b = e.target.closest('button[data-panel]'); if (!b) return;
  for (const id of ['continuePanel', 'deliverPanel', 'soundPanel', 'upPanel', 'facePanel']) $(id).hidden = id !== b.dataset.panel || !$(id).hidden;
  if (b.dataset.panel === 'upPanel') upQuote();
  if (b.dataset.panel === 'soundPanel') { if (!S.mix.length && audioLib('voice').length) S.mix.push({ kind: 'voice', asset: audioLib('voice')[0].asset, volume: 1, start: 0.3 }); drawMix(); }
  if (b.dataset.panel === 'continuePanel') {
    const p = chosen('genProvider', 'image_to_video'), d = p?.options?.image_to_video?.durations || [5];
    $('contDuration').innerHTML = d.map(v => `<option value="${v}" ${v === 5 ? 'selected' : ''}>${v} s</option>`).join('');
  }
});
$('contGo').onclick = async () => {
  const j = allJobs().find(x => x.id === S.sel); $('contErr').hidden = true;
  const prompt = $('contPrompt').value.trim();
  if (prompt.length < 3) { $('contErr').textContent = 'Say what happens next.'; $('contErr').hidden = false; return; }
  $('contGo').disabled = true;
  try {
    const n = await post(`/api/jobs/${j.id}/continue`, { prompt, provider: $('genProvider').value, duration: Number($('contDuration').value), takes: Number($('contTakes').value) });
    S.sel = n.id; S.shown = ''; $('contPrompt').value = ''; await refresh();
  } catch (x) { $('contErr').textContent = x.message; $('contErr').hidden = false; }
  $('contGo').disabled = false;
};
const fileLi = f => `<li><a href="${esc(f.url)}" ${f.format === 'provenance' ? 'target="_blank" rel="noopener"' : 'download'}>${f.format === 'provenance' ? 'Provenance (JSON)' : `${esc(f.format)} · ${f.width}×${f.height}`}</a>${f.how ? ` <small class="sub">${esc(f.how)}</small>` : ''}</li>`;
$('dGo').onclick = async () => {
  const j = allJobs().find(x => x.id === S.sel);
  const formats = [...$('fmtChips').querySelectorAll('.chip.on')].map(c => c.dataset.f);
  if (!formats.length) { $('dFiles').innerHTML = '<li class="err">Pick at least one format.</li>'; return; }
  $('dGo').disabled = true; $('dGo').textContent = 'Rendering…'; $('dFiles').innerHTML = '';
  try {
    const r = await post(`/api/jobs/${j.id}/deliver`, { formats, fit: document.querySelector('input[name=fit]:checked').value,
      label: $('dLabel').checked, end_card: $('dCard').checked });
    $('dFiles').innerHTML = r.files.map(fileLi).join('');
    j.inputs.deliveries = r.files;
  } catch (x) { $('dFiles').innerHTML = `<li class="err">${esc(x.message)}</li>`; }
  $('dGo').disabled = false; $('dGo').textContent = 'Make versions';
};

/* edit tray (sequence) */
S.tray = []; S.music = null;
function drawTray() {
  $('tray').hidden = !S.tray.length;
  document.body.classList.toggle('has-tray', S.tray.length > 0);
  $('trayClips').innerHTML = S.tray.map((id, i) => {
    const j = S.jobs.find(x => x.id === id);
    return `<li data-i="${i}">${j?.inputs.thumb ? `<img src="/files/outputs/${esc(j.inputs.thumb)}" alt="">` : ''}
      <span class="tc-btns"><button type="button" data-a="l" aria-label="Move earlier">‹</button><button type="button" data-a="x" aria-label="Remove">✕</button><button type="button" data-a="r" aria-label="Move later">›</button></span></li>`;
  }).join('');
}
$('addToEdit').onclick = () => { if (!S.tray.includes(S.sel)) S.tray.push(S.sel); drawTray(); };
$('trayClips').addEventListener('click', e => {
  const b = e.target.closest('button[data-a]'); if (!b) return;
  const i = Number(b.closest('li').dataset.i), t = S.tray;
  if (b.dataset.a === 'x') t.splice(i, 1);
  if (b.dataset.a === 'l' && i > 0) [t[i - 1], t[i]] = [t[i], t[i - 1]];
  if (b.dataset.a === 'r' && i < t.length - 1) [t[i + 1], t[i]] = [t[i], t[i + 1]];
  drawTray();
});
$('seqClear').onclick = () => { S.tray = []; S.music = null; $('seqMusicName').textContent = ''; drawTray(); };
$('seqMusic').addEventListener('change', async e => {
  const f = e.target.files[0]; if (!f) return;
  $('seqMusicName').textContent = 'Uploading…';
  try { S.music = await uploadFile(f); $('seqMusicName').textContent = f.name; } catch (x) { $('seqMusicName').textContent = x.message; }
});
$('seqGo').onclick = async () => {
  $('seqErr').hidden = true; $('seqGo').disabled = true; $('seqGo').textContent = 'Rendering…';
  try {
    const j = await post('/api/sequence', { clips: S.tray, format: $('seqFormat').value, crossfade: Number($('seqXf').value), music: S.music?.id || null, keep_sound: true });
    S.sel = j.id; S.shown = ''; libKey = ''; await refresh();
  } catch (x) { $('seqErr').textContent = x.message; $('seqErr').hidden = false; }
  $('seqGo').disabled = false; $('seqGo').textContent = 'Build edit';
};

/* brand kit */
// several client brands, one in use: each template run keeps the brand it was made for (2026-12-09)
async function loadKits() {
  try { S.kits = await api('/api/brands'); } catch { return; }
  const opts = S.kits.kits.map(k => `<option value="${esc(k.id)}">${esc(k.name)}</option>`).join('');
  $('kSel').innerHTML = opts; $('kSel').value = S.kits.active;
  const cur = $('tplKit').value; $('tplKit').innerHTML = opts; $('tplKit').value = S.kits.kits.some(k => k.id === cur) ? cur : S.kits.active;
  $('kDel').hidden = S.kits.kits.length < 2;
}
$('kSel').addEventListener('change', async () => { await post(`/api/brands/${encodeURIComponent($('kSel').value)}/use`, {}); await loadKit(); renderPeople(); renderBrandSwitches(); });
$('kNew').onclick = async () => {
  const name = prompt((window.studioLang?.t || (x => x))('Name of the new brand'));
  if (!name || !name.trim()) return;
  await post('/api/brands', { name: name.trim() }); await loadKit();
};
$('kDel').onclick = async () => {
  const other = S.kits.kits.find(k => k.id !== S.kits.active);
  const gone = S.kits.kits.find(k => k.id === S.kits.active);
  if (!other || !confirm((window.studioLang?.t || (x => x))('Remove this brand kit?') + ` ${gone.name}`)) return;
  await post(`/api/brands/${encodeURIComponent(other.id)}/use`, {});
  await api(`/api/brands/${encodeURIComponent(gone.id)}`, { method: 'DELETE' }); await loadKit();
};
async function loadKit() {
  await loadKits();
  const b = await api('/api/brand');
  $('kName').value = b.name || ''; $('kCard').value = b.end_card_text || ''; $('kLabel').value = b.disclosure_text || '';
  $('kPrimary').value = b.primary || '#0b1f4b'; $('kAccent').value = b.accent || '#e0115f';
  $('kLogoName').textContent = b.logo ? 'Logo set (choose a file to replace)' : 'Logo (PNG with transparency)';
  S.kitLogo = b.logo || null;
  S.kitFont = { display: b.font_display || '', text: b.font_text || '' };
  $('kFontDName').textContent = b.font_display_name || 'Cormorant Garamond (built in)';
  $('kFontTName').textContent = b.font_text_name || 'Jost (built in)';
  $('kPaper').value = b.listing_paper || '#f6f6f4'; $('kInk').value = b.listing_ink || '#1f2123'; $('kText').value = b.listing_text === 'quiet' ? 'quiet' : 'phone';
  $('kGender').value = b.people_gender || 'any'; $('kAge').value = b.people_age || 'any'; $('kStyle').value = b.people_style || '';
  $('kPeopleNotes').value = b.people_notes || '';
  $('kLook').value = b.scene_look || ''; $('kLook').placeholder = b.default_look || '';
  $('kPron').value = b.pronunciations || '';
  $('kGuideColors').value = b.guide_colors || ''; $('kGuideBanned').value = b.guide_banned || ''; $('kGuideRequired').value = b.guide_required || '';
  $('kGuideLogoMin').value = b.guide_logo_min || ''; $('kGuideLogoClear').value = b.guide_logo_clear || '';
  $('kPeoplePrompt').textContent = b.people_prompt ? 'Added to scene prompts: ' + b.people_prompt : '';
  $('kReview').checked = !!b.auto_review; $('kReview').disabled = !b.review_available;
  $('kRetry').checked = !!b.auto_retry; $('kRetry').disabled = !b.review_available;
  $('kReviewNote').textContent = b.review_available ? '' : 'Needs Claude on this computer: run "ant auth login" (or set ANTHROPIC_API_KEY) and restart the studio. Until then, the checks show as a checklist when you pick a picture.';
  S.brand = b;
}
for (const [inp, key, name, def] of [['kFontD', 'display', 'kFontDName', 'Cormorant Garamond (built in)'], ['kFontT', 'text', 'kFontTName', 'Jost (built in)']]) {
  $(inp).addEventListener('change', async e => {
    const f = e.target.files[0]; if (!f) return;
    $(name).textContent = 'Uploading…';
    try { const a = await uploadFile(f); S.kitFont[key] = a.id; $(name).textContent = a.family || f.name; } catch (x) { $(name).textContent = x.message; }
  });
  $(inp + 'Reset').onclick = () => { S.kitFont[key] = ''; $(name).textContent = def; };
}
$('kitBtn').onclick = async () => { await loadKit(); $('kit').showModal(); };
$('kLogo').addEventListener('change', async e => {
  const f = e.target.files[0]; if (!f) return;
  $('kLogoName').textContent = 'Uploading…';
  try { S.kitLogo = (await uploadFile(f)).id; $('kLogoName').textContent = f.name; } catch (x) { $('kLogoName').textContent = x.message; }
});
$('kSave').onclick = async () => {
  try {
    const b = await api('/api/brand', { method: 'PUT', headers: { 'content-type': 'application/json' }, body: JSON.stringify({
      name: $('kName').value.trim() || null, end_card_text: $('kCard').value.trim() || null, disclosure_text: $('kLabel').value.trim() || null,
      primary: $('kPrimary').value, accent: $('kAccent').value, logo: S.kitLogo || '',
      font_display: S.kitFont.display, font_text: S.kitFont.text, listing_paper: $('kPaper').value, listing_ink: $('kInk').value, listing_text: $('kText').value,
      people_gender: $('kGender').value, people_age: $('kAge').value, people_style: $('kStyle').value,
      people_notes: $('kPeopleNotes').value.trim(), scene_look: $('kLook').value.trim(), pronunciations: $('kPron').value.trim(), auto_review: $('kReview').checked, auto_retry: $('kRetry').checked,
      guide_colors: $('kGuideColors').value.trim(), guide_banned: $('kGuideBanned').value.trim(), guide_required: $('kGuideRequired').value.trim(),
      guide_logo_min: Number($('kGuideLogoMin').value) || 0, guide_logo_clear: Number($('kGuideLogoClear').value) || 0 }) });
    S.brand = b; renderPeople(); renderBrandSwitches();
    $('kit').close();
  } catch (x) { $('kLogoName').textContent = x.message; }
};

function setupFormats() {
  const f = S.cfg.formats || ['9:16', '4:5', '1:1', '16:9'];
  $('fmtChips').innerHTML = f.map(v => `<button type="button" class="chip ${['9:16', '1:1', '16:9'].includes(v) ? 'on' : ''}" data-f="${esc(v)}">${esc(v)}</button>`).join('');
  $('fmtChips').addEventListener('click', e => { const c = e.target.closest('.chip'); if (c) c.classList.toggle('on'); });
  $('seqFormat').innerHTML = f.map(v => `<option>${esc(v)}</option>`).join('');
}

boot().then(setupFormats).then(loadBoards).then(loadProducts).catch(e => { $('estimate').textContent = 'Could not reach the server: ' + e.message; });

/* ---------- quality dashboard and blind experiments ---------- */
const pct = v => v == null ? '–' : Math.round(v * 100) + '%';
const CAM_CALL = { risky: 'Avoid', ok: 'Fine', 'too few': 'Too few clips' };
const keyLabel = k => k === 'life' ? 'Scene' : 'Step ' + (Number(k.slice(-1)) + 1);
async function openQuality() {
  $('qErr').hidden = true;
  await renderQuality();
  $('qDlg').showModal();
}
async function renderQuality() {
  const q = await api('/api/quality'), m = q.summary;
  S.qCr = q.credits_per_picture; S.qBal = q.balance;
  const tiles = [['Pictures made', m.pictures], ['Usable on the first try', pct(m.first_try_rate)], ['Usable in the end', pct(m.usable_rate)],
    ['Not judged yet', pct(m.unjudged_rate)], ['Tries per picture', m.tries_per_picture ?? '–'], ['Fixes per picture', m.fixes_per_picture ?? '–'],
    ['Credits per usable picture', m.credits_per_usable ?? '–']];
  const qTile = ([l, v]) => `<div class="q-tile"><b>${esc(String(v ?? '–'))}</b><span>${esc(l)}</span></div>`;
  $('qTiles').innerHTML = tiles.map(qTile).join('');
  // usable is judged, never assumed; free demo pictures are left out and said so (2026-12-12)
  $('qNote').innerHTML = [m.demo_pictures && !m.pictures ? '<b>Only demo pictures so far: the numbers start with the first paid picture.</b>' : '',
    'Usable means the check passed or the picture is in a set the client approved; pictures nobody has judged yet are counted apart.',
    m.demo_pictures ? `Not counted: ${m.demo_pictures} free demo pictures made offline.` : ''].filter(Boolean).map(x => `<span>${x.startsWith('<') ? x : esc(x)}</span>`).join(' ');
  const so = m.signoff || {};
  $('qSign').innerHTML = so.sent ? [['Sets sent to the client', so.sent], ['Approved on the first round', pct(so.first_round_rate)],
    ['Rounds per approved set', so.rounds], ['Hours from sending to approval (median)', so.median_hours]].map(qTile).join('')
    : '<p class="sub">No set has gone to a client yet.</p>';
  $('qMistakes').innerHTML = m.mistakes.length ? m.mistakes.map(x => `<li>${esc(x.title)} · ${x.count}</li>`).join('') : '<li class="sub empty-item">None recorded yet.</li>';
  const cams = q.cameras || [];
  $('qCams').innerHTML = cams.length ? `<table class="perf"><thead><tr><th>Model</th><th>Camera move</th><th>Clips</th><th>Motion problems</th><th>Shape change</th><th>Jump</th><th>Picked</th><th></th></tr></thead><tbody>${cams.map(r => `<tr class="c-${r.call === 'risky' ? 'behind' : r.call === 'ok' ? 'winner' : 'x'}"><td>${esc(r.model)}</td><td>${esc(r.camera)}</td><td>${r.clips}</td><td>${r.problems} (${Math.round(r.rate * 100)}%)</td><td>${r.morph}</td><td>${r.jump}</td><td>${r.picked}</td><td><b>${esc(CAM_CALL[r.call])}</b></td></tr>`).join('')}</tbody></table>`
    : '<p class="sub">No checked clips yet.</p>';
  $('qLessons').innerHTML = m.lesson_effect.length ? m.lesson_effect.map(x => `<li>${esc(x.title)}: ${x.checked ? `${x.failed} of ${x.checked} checked pictures still had it` : 'no checked pictures since'}</li>`).join('')
    : '<li class="sub empty-item">No reported lessons yet.</li>';
  const runs = (await api('/api/runs')).filter(r => r.recipe === 'amazon_listing' && r.status === 'done');
  const cur = $('qRun').value;
  $('qRun').innerHTML = runs.map(r => `<option value="${esc(r.id)}">${esc((r.fields?.product_name || r.id).slice(0, 40))} · ${when(r.created_at)}</option>`).join('');
  if (cur) $('qRun').value = cur;
  qKeys(runs);
  $('qExps').innerHTML = q.experiments.length ? q.experiments.map(e => `<li><button type="button" class="linkbtn q-open" data-id="${esc(e.id)}">${esc(e.keys.map(keyLabel).join(', '))} · ${e.per_arm} each way</button> · ${when(e.created * 1000)} · ${e.revealed
      ? `studio ${pct(e.result.studio.rate)} <i class="q-bar" style="width:${Math.round((e.result.studio.rate || 0) * 60)}px"></i> plain ${pct(e.result.plain.rate)} <i class="q-bar" style="width:${Math.round((e.result.plain.rate || 0) * 60)}px;opacity:.5"></i>${e.result.enough === false ? ` <span class="sub">${esc(`Too few to conclude: ${e.result.studio.pictures} and ${e.result.plain.pictures} pictures; 10 each way needed.`)}</span>` : ''}`
      : `${e.judged} of ${e.ready} judged${e.ready < e.items.length ? ' · making…' : ''}`}</li>`).join('') : '<li class="sub empty-item">No experiments yet.</li>';
  S.qRuns = runs;
  $('qNew').hidden = !runs.length; $('qNone').hidden = !!runs.length;
  qCost();
}
function qKeys(runs) {
  const r = (runs || S.qRuns || []).find(x => x.id === $('qRun').value);
  const n = ((r?.fields?.steps) || '').split('\n').filter(x => x.trim()).length;
  const keys = ['life', ...[0, 1, 2].filter(i => i < n).map(i => 'step' + i)];
  $('qKeys').innerHTML = keys.map(k => `<label><input type="checkbox" value="${k}" ${k === 'step0' ? 'checked' : ''}>${esc(keyLabel(k))}</label>`).join('');
}
function qCost() {
  const k = $('qKeys').querySelectorAll('input:checked').length, per = Number($('qPer').value);
  const c = k * per * 2 * (S.qCr || 7);
  const low = S.qBal != null && S.qBal < c;
  $('qStart').textContent = low ? `Not enough credits (${S.qBal} left)` : `Start · ~${c} cr`; $('qStart').disabled = !k || !$('qRun').value || low;
  return c;
}
$('qBtn').onclick = openQuality;

/* ---------- data sent out: the log of every request to an outside AI service, and the rules (admins) ---------- */
async function openEgress() {
  $('egErr').hidden = true;
  try {
    const d = await api('/api/egress'), p = d.policy;
    $('egGen').checked = p.external_generation; $('egClaude').checked = p.claude; $('egFaces').checked = p.faces_external; $('egOpenai').checked = !!p.openai;
    const admin = S.me?.mode !== 'header' || (S.me?.user?.roles || []).includes('admin');
    for (const id of ['egGen', 'egClaude', 'egFaces', 'egSave']) $(id).disabled = !admin;
    $('egWho').textContent = admin ? (p.updated ? `${tr('Last changed')} ${when(p.updated * 1000)}${p.by ? ' · ' + p.by : ''}` : '') : tr('Only an admin can change the rules.');
    const svc = { runway: 'Runway', claude: 'Claude', openai: 'OpenAI', policy: tr('Rules') };
    const ruleText = note => { try { const n = JSON.parse(note);
      return [[tr('Outside AI generation'), n.external_generation], ['Claude', n.claude], [tr('Faces may be sent'), n.faces_external], ['OpenAI', n.openai]]
        .map(([k, v]) => `${k} ${tr(v ? 'on' : 'off')}`).join(' · '); } catch { return note; } };
    $('egLog').innerHTML = d.log.map(r => `<tr class="${r.blocked ? 'blocked' : ''}"><td>${when(r.t * 1000)}</td><td>${esc(svc[r.service] || r.service)}</td>
      <td>${esc(r.service === 'policy' ? tr('Rules changed') : r.purpose)}${r.blocked ? ` <b class="eg-stop">${esc(tr('Stopped'))}</b>` : ''}${r.note ? `<br><small>${esc(r.service === 'policy' ? ruleText(r.note) : tr(r.note))}</small>` : ''}</td>
      <td>${r.files.map(f => `${esc(f.name)} <small>${Math.round(f.bytes / 1024)} KB${f.face ? ' · ' + esc(tr('face')) : ''}</small>`).join('<br>') || (r.chars ? `<small>${r.chars} ${esc(tr('characters of text'))}</small>` : '')}</td>
      <td>${esc(r.who || '')}${r.project ? ' · ' + esc(r.project) : ''}</td></tr>`).join('') || `<tr><td colspan="5" class="sub">${esc(tr('Nothing has been sent yet.'))}</td></tr>`;
  } catch (x) { $('egErr').textContent = x.message; $('egErr').hidden = false; }
  renderAudit(); renderNotify();
  if (!$('egDlg').open) $('egDlg').showModal();
}
$('egBtn').onclick = openEgress;
// the studio's change record (admins): who changed the brand rules, the AI label, budgets, sign-offs (2026-12-12)
async function renderAudit() {
  let d; try { d = await api('/api/audit' + ($('auKind').value ? '?kind=' + encodeURIComponent($('auKind').value) : '')); } catch { $('auSec').hidden = true; return; }
  $('auSec').hidden = false;
  if ($('auKind').options.length === 1) $('auKind').insertAdjacentHTML('beforeend', d.kinds.map(k => `<option value="${esc(k)}">${esc(tr(k))}</option>`).join(''));
  $('auLog').innerHTML = d.entries.map(e => `<tr><td>${when(e.t * 1000)}</td><td>${esc(tr(e.kind))}</td><td>${esc(e.what)}</td><td>${esc(e.who)}</td></tr>`).join('')
    || `<tr><td colspan="4" class="sub">${esc(tr('Nothing recorded yet.'))}</td></tr>`;
}
$('auKind').onchange = renderAudit;
// a line in the team channel when it is someone's turn: client decisions went unseen until someone opened the studio (2026-12-12)
async function renderNotify() {
  let d; try { d = await api('/api/notify'); } catch { $('ntSec').hidden = true; return; }
  $('ntSec').hidden = false; $('ntUrl').value = d.url; $('ntBase').value = d.base || location.origin;
  $('ntEvents').innerHTML = Object.entries(d.all_events).map(([k, v]) =>
    `<label class="inline"><input type="checkbox" value="${esc(k)}" ${d.events.includes(k) ? 'checked' : ''}> ${esc(tr(v.charAt(0).toUpperCase() + v.slice(1)))}</label>`).join('');
}
$('ntSave').onclick = async () => {
  try {
    await api('/api/notify', { method: 'PUT', headers: { 'content-type': 'application/json' }, body: JSON.stringify({
      url: $('ntUrl').value.trim(), base: $('ntBase').value.trim(),
      events: [...$('ntEvents').querySelectorAll('input:checked')].map(i => i.value) }) });
    $('ntMsg').textContent = tr('Saved.'); renderNotify();
  } catch (x) { $('ntMsg').textContent = x.message; }
};
$('ntTest').onclick = async () => {
  try { await post('/api/notify/test', {}); $('ntMsg').textContent = tr('Test sent. Check the channel.'); }
  catch (x) { $('ntMsg').textContent = x.message; }
};
$('egSave').onclick = async () => {
  try {
    await api('/api/policy', { method: 'PUT', headers: { 'content-type': 'application/json' }, body: JSON.stringify({
      external_generation: $('egGen').checked, claude: $('egClaude').checked, faces_external: $('egFaces').checked, openai: $('egOpenai').checked }) });
    S.cfg = await api('/api/config'); openEgress();
  } catch (x) { $('egErr').textContent = x.message; $('egErr').hidden = false; }
};

/* ---------- who is signed in (a company install behind SSO): their name is used in sign-off, and only their roles ---------- */
(async () => {
  try { S.me = await api('/api/me'); } catch { S.me = { mode: 'off' }; }
  if (S.me.mode !== 'header' || !S.me.user) return;
  const u = S.me.user;
  $('meLine').hidden = false; $('meLine').textContent = u.name + (u.roles.includes('admin') ? ' · ' + tr('admin') : u.roles.includes('ad') ? ' · ' + tr('art director') : '');
  $('apWho').value = u.name; $('apWho').readOnly = true;
  for (const o of $('apRole').options) o.disabled = !u.roles.includes(o.value);
  if (!u.roles.includes($('apRole').value)) $('apRole').value = 'maker';
})();
$('qBackfill').onclick = async () => {
  $('qBackfill').disabled = true; $('qBackfill').textContent = 'Checking…';
  try { const r = await post('/api/quality/backfill', {}); $('qBackfill').textContent = `Checked ${r.checked} older clip(s)`; await renderQuality(); }
  catch (x) { $('qBackfill').textContent = x.message; }
};
$('qRun').onchange = () => { qKeys(); qCost(); };
$('qPer').onchange = qCost;
$('qKeys').addEventListener('change', qCost);
$('qStart').onclick = async () => {
  const keys = [...$('qKeys').querySelectorAll('input:checked')].map(x => x.value), per = Number($('qPer').value), c = qCost();
  if (!confirm(`Make ${keys.length * per * 2} pictures for about ${c} credits?`)) return;
  $('qStart').disabled = true; $('qErr').hidden = true;
  try { const e = await post('/api/experiments', { rid: $('qRun').value, keys, per_arm: per }); await renderQuality(); openJudge(e.id); }
  catch (x) { $('qErr').textContent = x.message; $('qErr').hidden = false; qCost(); }
};
$('qExps').addEventListener('click', e => { const b = e.target.closest('.q-open'); if (b) openJudge(b.dataset.id); });
let judgeTimer;
async function openJudge(id) {
  S.judge = await api('/api/experiments/' + id);
  try { S.judgeRun = await api('/api/runs/' + S.judge.rid); } catch { S.judgeRun = null; }
  renderJudge();
  if (!$('judgeDlg').open) $('judgeDlg').showModal();
}
function renderJudge() {
  const e = S.judge, r = S.judgeRun;
  const steps = ((r?.fields?.steps) || '').split('\n').filter(x => x.trim());
  $('judgeHead').innerHTML = `${r?.product_url ? `<img src="${esc(r.product_url)}" alt="">` : ''}<div>${e.revealed
    ? `<b>Result</b>: studio ${e.result.studio.usable} of ${e.result.studio.pictures} usable (${pct(e.result.studio.rate)}), plain ${e.result.plain.usable} of ${e.result.plain.pictures} (${pct(e.result.plain.rate)})${e.result.enough === false ? ` <span class="sub">${esc(`Too few to conclude: ${e.result.studio.pictures} and ${e.result.plain.pictures} pictures; 10 each way needed.`)}</span>` : ''}`
    : `${e.judged} of ${e.ready} judged`}</div>`;
  $('judgeGrid').innerHTML = e.items.map(i => {
    const what = i.key === 'life' ? 'Scene' : `${keyLabel(i.key)}: ${steps[Number(i.key.slice(-1))] || ''}`;
    if (!i.url) return `<figure><span class="ph">${i.status === 'failed' ? 'Failed' : 'Making…'}</span><figcaption>${esc(what)}</figcaption></figure>`;
    return `<figure><img src="${esc(i.url)}" alt=""><figcaption>${esc(what)}${e.revealed ? ` · <b>${i.arm === 'studio' ? 'Studio' : 'Plain'}</b>` : ''}${i.copy_of ? ` · <span class="rv fail">Copy of ${esc(i.copy_of)}: not counted</span>` : ''}</figcaption>
      <span class="judge-btns"><button type="button" class="btn ghost ${i.usable === true ? 'on' : ''}" data-n="${i.n}" data-u="1">Usable</button><button type="button" class="btn ghost ${i.usable === false ? 'on' : ''}" data-n="${i.n}" data-u="0">Not usable</button></span>${i.why ? `<small class="sub">${esc(i.why)}</small>` : ''}</figure>`;
  }).join('');
  clearTimeout(judgeTimer);
  if (e.items.some(i => i.status === 'making') && $('judgeDlg').open !== false) judgeTimer = setTimeout(() => openJudge(e.id).catch(() => {}), 3000);
}
$('judgeGrid').addEventListener('click', async ev => {
  if (ev.target.tagName === 'IMG') return ev.target.classList.toggle('big');
  const b = ev.target.closest('[data-u]'); if (!b) return;
  const usable = b.dataset.u === '1';
  const why = usable ? '' : (prompt('What is wrong? (optional)') || '');
  $('judgeErr').hidden = true;
  try { S.judge = await post(`/api/experiments/${S.judge.id}/judge`, { n: Number(b.dataset.n), usable, why }); renderJudge(); if ($('qDlg').open) renderQuality(); }
  catch (x) { $('judgeErr').textContent = x.message; $('judgeErr').hidden = false; }
});
$('judgeDlg').addEventListener('close', () => clearTimeout(judgeTimer));

/* ---------- ad batch review ---------- */
$('runList').addEventListener('click', e => { const b = e.target.closest('.ab-open'); if (b) openBatch(b.dataset.id); });
async function openBatch(id) {
  S.ab = await api('/api/runs/' + id); $('abErr').hidden = true; renderBatch(); $('abDlg').showModal();
}
function renderBatch() {
  const r = S.ab, f = r.fields, ads = r.outputs.filter(o => (o.slot || '').startsWith('ad_')), held = f._held || [];
  $('abSub').textContent = `${ads.length} ready · ${held.length} held back` + ((f._dropped_scenes || []).length ? ` · ${f._dropped_scenes.length} scene(s) left out` : '');
  $('abZip').href = `/api/runs/${r.id}/zip`;
  const card = (o, isHeld) => `<figure><img src="${esc(o.url)}" alt=""><figcaption>${esc(o.label)}<br><span class="sub">“${esc(o.hook || '')}”</span>${o.ad_name && !isHeld ? `<br><code class="adname">${esc(o.ad_name)}</code>` : ''}</figcaption>
    ${isHeld ? `<ul>${o.reasons.map(x => `<li>${esc(x)}</li>`).join('')}</ul><button type="button" class="btn ghost ab-use" data-slot="${esc(o.slot)}">Use anyway</button>`
      : `<button type="button" class="linkbtn ab-hold" data-slot="${esc(o.slot)}">Take out</button>`}
    <button type="button" class="btn ghost lay-open-b" data-slot="${esc(o.slot)}">Arrange</button></figure>`;
  $('abReady').innerHTML = ads.map(o => card(o, false)).join('') || '<p class="sub">None passed every check.</p>';
  $('abHeld').innerHTML = held.map(o => card(o, true)).join('') || '<p class="sub">Nothing held back.</p>';
  renderPerf(r.perf);
  $('abHeldH').hidden = !held.length && false;
}
$('abDlg').addEventListener('click', async e => {
  if (e.target.tagName === 'IMG') return e.target.classList.toggle('big');
  const lb = e.target.closest('.lay-open-b'); if (lb) return openLayoutBatch(lb.dataset.slot);
  const u = e.target.closest('.ab-use'), h = e.target.closest('.ab-hold'); if (!u && !h) return;
  $('abErr').hidden = true;
  try {
    S.ab = u ? await post(`/api/runs/${S.ab.id}/batch/${u.dataset.slot}/use`, {})
      : await post(`/api/runs/${S.ab.id}/batch/${h.dataset.slot}/hold`, { why: prompt('Why take it out? (optional)') || '' });
    renderBatch(); refreshRuns();
  } catch (x) { $('abErr').textContent = x.message; $('abErr').hidden = false; }
});

/* ---------- mark where the product is in a picture ---------- */
$('tplFields').addEventListener('click', e => {
  const b = e.target.closest('.sp-mark'); if (!b) return;
  const x = (S.spScenes || []).find(v => v.asset === b.dataset.a); if (x) openBox(x.asset, x.url, x.box, loadScenePick);
});
const BOX_HOW = 'Drag a box around the whole product, open lid and hardware included. Ads can then let this photo fill the frame and keep the words off the product.';
function openBox(aid, url, box, after) {
  if (aid) S.boxJob = null;
  S.boxPick = null; S.boxLogo = null; S.boxErase = null; $('boxTitle').textContent = tr('Mark the product');
  $('boxHow').textContent = tr(BOX_HOW); $('boxWholeL').hidden = true; $('boxWhole').checked = false; $('boxSave').textContent = tr('Save');
  S.boxA = aid; S.boxR = box ? [...box] : null; S.boxAfter = after;
  $('boxImg').src = url; $('boxErr').hidden = true; drawBox(); $('boxDlg').showModal();
}
function drawBox() {
  const r = S.boxR, el = $('boxRect');
  el.hidden = !r; if (!r) return;
  Object.assign(el.style, { left: r[0] * 100 + '%', top: r[1] * 100 + '%', width: (r[2] - r[0]) * 100 + '%', height: (r[3] - r[1]) * 100 + '%' });
}
let boxStart = null;
const boxPt = e => { const b = $('boxImg').getBoundingClientRect(); return [Math.min(1, Math.max(0, (e.clientX - b.left) / b.width)), Math.min(1, Math.max(0, (e.clientY - b.top) / b.height))]; };
$('boxStage').addEventListener('pointerdown', e => { e.preventDefault(); $('boxStage').setPointerCapture(e.pointerId); boxStart = boxPt(e); S.boxR = [...boxStart, ...boxStart]; drawBox(); });
$('boxStage').addEventListener('pointermove', e => { if (!boxStart) return; const p = boxPt(e); S.boxR = [Math.min(boxStart[0], p[0]), Math.min(boxStart[1], p[1]), Math.max(boxStart[0], p[0]), Math.max(boxStart[1], p[1])]; drawBox(); });
$('boxStage').addEventListener('pointerup', () => { boxStart = null; });
async function saveBox(box) {
  $('boxErr').hidden = true;
  if (S.boxErase) {         // something to remove from a picture (and its shadow), filled along the edge beside it
    if (!box) { $('boxDlg').close(); S.boxErase = null; return; }
    $('boxSave').disabled = true;
    try {
      const n = await post('/api/erase', { asset: S.boxErase.asset, box, whole: $('boxWhole').checked, project_code: S.boxErase.project });
      $('boxDlg').close(); S.boxErase = null; S.sel = n.id; S.shown = ''; libKey = ''; await refresh();
    } catch (x) { $('boxErr').textContent = x.message; $('boxErr').hidden = false; }
    $('boxSave').disabled = false;
    return;
  }
  if (S.boxLogo) {          // the logo's letters on a close-up
    if (!box) { $('boxDlg').close(); S.boxLogo = null; return; }
    try {
      const mm = Number($('pLogoMm').value) || null;
      await post(`/api/products/${S.boxLogo.pid}/logo`, { asset: S.boxLogo.asset, box, width_mm: mm });
      $('boxDlg').close(); S.boxLogo = null; $('boxTitle').textContent = tr('Mark the product');
      await loadProducts(); editProd(S.products.find(p => p.id === PC.id));
    } catch (x) { $('boxErr').textContent = x.message; $('boxErr').hidden = false; }
    return;
  }
  if (S.boxPick) {          // measuring a colour on a product photo: drag over a plain patch of that part
    if (!box) { $('boxDlg').close(); S.boxPick = null; return; }
    try {
      const c = await post(`/api/assets/${S.boxPick.asset}/colour`, { box });
      const part = prompt(`Which part has this colour? (${c.hex}, ${c.name})`, S.boxPick.part || '') || '';
      if (part.trim()) $('pColours').value = ($('pColours').value.trim() + `\n${part.trim()} = ${c.hex}`).trim();
      $('boxDlg').close(); S.boxPick = null;
    } catch (x) { $('boxErr').textContent = x.message; $('boxErr').hidden = false; }
    return;
  }
  if (S.boxJob) {
    try {
      const nj = await post(`/api/jobs/${S.boxJob}/motion-check`, { box: box || null });
      const j = S.jobs.find(x => x.id === S.boxJob); if (j) Object.assign(j, nj);
      $('boxDlg').close(); S.boxJob = null; S.shown = ''; showMonitor();
    } catch (x) { $('boxErr').textContent = x.message; $('boxErr').hidden = false; }
    return;
  }
  try { await post(`/api/assets/${S.boxA}/box`, { box }); $('boxDlg').close(); if (S.boxAfter) await S.boxAfter(); }
  catch (x) { $('boxErr').textContent = x.message; $('boxErr').hidden = false; }
}
$('boxSave').onclick = () => S.boxR ? saveBox(S.boxR) : ($('boxErr').textContent = 'Draw a box around the whole product.', $('boxErr').hidden = false);
$('boxClear').onclick = () => saveBox(null);

/* ---------- agency sign-off ---------- */
const AP_STEPS = [['draft', 'With the maker'], ['ad_review', 'Art director review'], ['client_review', 'Client review'], ['approved', 'Approved']];
const AP_ACTIONS = {
  draft: [['submit', 'Send to the art director', 'maker']],
  ad_review: [['ad_approve', 'Pass to the client', 'ad'], ['request_changes', 'Ask for changes', null]],
  // the client decides through their link; an approval by email or phone is recorded by the art director, with a note
  client_review: [['client_recorded', "Record the client's approval", 'ad'], ['request_changes', 'Ask for changes', null]],
  approved: [['reopen', 'Reopen', null]],
};
$('runList').addEventListener('click', e => { const b = e.target.closest('.ap-open'); if (b) openApproval(b.dataset.id); });
$('needsYou').addEventListener('click', e => { const b = e.target.closest('.ap-open'); if (b) openApproval(b.dataset.id); });
async function openApproval(id) {
  S.ap = await api(`/api/runs/${id}/approval`);
  try { $('apWho').value = localStorage.getItem('ap-who') || ''; $('apRole').value = localStorage.getItem('ap-role') || 'maker'; } catch {}
  if (!$('apRole').value) $('apRole').value = 'maker';      // a saved "client" role is no longer offered here
  if (S.me?.user) {                                  // signed in: their own name, and only a role they hold
    $('apWho').value = S.me.user.name;
    if (!S.me.user.roles.includes($('apRole').value)) $('apRole').value = 'maker';
  }
  $('apErr').hidden = true; renderApproval(); $('apDlg').showModal();
}
function renderApproval() {
  const d = S.ap, a = d.approval, role = $('apRole').value;
  $('apTitle2').textContent = d.title + (d.project_code ? ' · ' + d.project_code : '');
  const at = AP_STEPS.findIndex(x => x[0] === a.stage);
  $('apSteps').innerHTML = AP_STEPS.map(([k, l], i) => `<li class="${i < at ? 'past' : i === at ? 'now' : ''}">${esc(l)}</li>`).join('');
  $('apChanged').hidden = !a.changed_since_approval.length;
  $('apChanged').textContent = a.changed_since_approval.length ? `Changed since the client approved it (${a.changed_since_approval.length} picture(s)): it needs approval again.` : '';
  $('apLink').value = a.token ? location.origin + '/review/' + a.token : '';
  $('apLink').placeholder = a.token ? '' : 'The art director sends the client link.';
  $('apCopy').hidden = $('apNewLink').hidden = !a.token;
  $('apLinkNote').textContent = a.token ? `Works for ${a.link_days} days.` : '';
  $('apActs').innerHTML = (AP_ACTIONS[a.stage] || []).map(([act, label, need]) =>
    `<button type="button" class="btn ${act === 'request_changes' || act === 'reopen' ? 'ghost' : ''}" data-act="${act}" ${need && need !== role ? 'disabled title="' + esc(label) + '"' : ''}>${esc(label)}</button>`).join('')
    + ((AP_ACTIONS[a.stage] || []).some(([, , need]) => need && need !== role) ? `<span class="sub">Switch “I am” to act as that person.</span>` : '');
  const by = slot => a.comments.filter(c => c.slot === slot);
  // a client's comment can be answered where the client reads it; replies sit under what they answer
  const one = c => `<li class="${c.resolved ? 'res' : ''}${c.reply_to ? ' reply' : ''}">${apWhere(c, by(c.slot))}<b>${esc(c.who)}</b> <span class="sub">${esc(ROLE_L[c.role] || c.role)}</span>${c.to_client ? ' <span class="badge">Seen by the client</span>' : ''} ${esc(c.text)} ${c.reply_to ? '' : c.resolved ? '<span class="sub">· resolved</span>' : `<button type="button" class="linkbtn ap-res" data-id="${esc(c.id)}">Resolve</button>`}${c.role === 'client' ? ` <button type="button" class="linkbtn ap-reply" data-id="${esc(c.id)}">Reply to the client</button>` : ''}</li>`;
  const li = c => c.reply_to && a.comments.some(p => p.id === c.reply_to) ? '' : one(c) + a.comments.filter(r => r.reply_to === c.id).map(one).join('');
  $('apGrid').innerHTML = d.outputs.map(o => `<figure data-slot="${esc(o.slot)}" class="${o.video ? 'vid' : ''}">${o.before ? `<div class="ap-ba"><span>${apMedia(o, o.before)}<small>Before</small></span><span>${apMedia(o, o.url, by(o.slot))}<small>Now</small></span></div>` : apMedia(o, o.url, by(o.slot))}
    <figcaption><span>${esc(o.label)}</span>${o.before ? ' · <span class="sub">changed since the last review</span>' : ''}</figcaption><ul class="cm">${by(o.slot).map(li).join('')}</ul>
    <span class="ap-add"><input data-slot="${esc(o.slot)}" placeholder="${o.video ? 'Comment at the paused moment' : 'Comment, or click the picture first to pin a spot'}"><button type="button" class="btn ghost" data-c="${esc(o.slot)}">Add</button></span></figure>`).join('');
  $('apGeneral').innerHTML = a.comments.filter(c => !c.slot).map(li).join('') || '<li class="sub">None yet.</li>';
  $('apHist').innerHTML = a.history.slice().reverse().map(h => `<li>${when(h.t * 1000)} · <b>${esc(h.who)}</b> (<span>${esc(ROLE_L[h.role] || h.role)}</span>): <span>${esc(AP_DONE[h.action] || h.action)}</span>${h.note ? ` · “${esc(h.note)}”` : ''}</li>`).join('') || '<li class="sub">Nothing yet.</li>';
}
const ROLE_L = { maker: 'Maker', ad: 'Art director', client: 'Client' };
// a video gets comments at a moment (click one to jump there); a picture gets numbered pins where it was clicked
const mmssAp = s => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, '0')}`;
function apWhere(c, list) {
  if (c.at != null) return `<button type="button" class="ap-at" data-at="${c.at}">${mmssAp(c.at)}</button> `;
  if (c.pin) return `<span class="ap-pinno">${list.filter(x => x.pin).indexOf(c) + 1}</span> `;
  return '';
}
function apMedia(o, url, comments) {
  if (o.video) return `<video src="${esc(url)}" controls playsinline preload="metadata"></video>`;
  const pins = (comments || []).filter(c => c.pin).map((c, i) => `<i class="ap-pin${c.resolved ? ' res' : ''}" style="left:${c.pin.x * 100}%;top:${c.pin.y * 100}%">${i + 1}</i>`).join('');
  return `<span class="ap-pic${comments ? ' pinnable' : ''}"><img src="${esc(url)}" alt="">${pins}</span>`;
}
S.apPin = {};
const AP_DONE = { submit: 'sent it to the art director', ad_approve: 'passed it to the client', client_approve: 'approved it', client_recorded: "recorded the client's approval", request_changes: 'asked for changes', reopen: 'reopened it' };
const apWho = () => { const v = $('apWho').value.trim(); if (!v) throw new Error('Say who you are.'); try { localStorage.setItem('ap-who', v); localStorage.setItem('ap-role', $('apRole').value); } catch {} return v; };
const apErr = x => { $('apErr').textContent = x.message; $('apErr').hidden = false; };
$('apRole').onchange = renderApproval;
$('apNewLink').onclick = async () => {
  if (!confirm('Make a new client link? The old one stops working.')) return;
  try { S.ap = await api(`/api/runs/${S.ap.run}/approval/link`, { method: 'POST' }); renderApproval(); }
  catch (e) { $('apErr').textContent = e.message; $('apErr').hidden = false; }
};
$('apCopy').onclick = async () => { try { await navigator.clipboard.writeText($('apLink').value); $('apCopy').textContent = 'Copied'; setTimeout(() => { $('apCopy').textContent = 'Copy'; }, 1500); } catch { $('apLink').select(); } };
$('apDlg').addEventListener('click', async e => {
  const pic = e.target.closest('#apGrid .ap-pic.pinnable');
  if (pic) {                                  // a click marks the spot the next comment on this picture is about
    const r = pic.getBoundingClientRect(), slot = pic.closest('figure').dataset.slot;
    S.apPin[slot] = { x: Math.min(1, Math.max(0, (e.clientX - r.left) / r.width)), y: Math.min(1, Math.max(0, (e.clientY - r.top) / r.height)) };
    pic.querySelector('.ap-new')?.remove();
    pic.insertAdjacentHTML('beforeend', `<i class="ap-pin ap-new" style="left:${S.apPin[slot].x * 100}%;top:${S.apPin[slot].y * 100}%">+</i>`);
    pic.closest('figure').querySelector('input[data-slot]').focus();
    return;
  }
  const at = e.target.closest('.ap-at');
  if (at) { const v = at.closest('figure')?.querySelector('video'); if (v) { v.currentTime = Number(at.dataset.at); v.pause(); } return; }
  if (e.target.tagName === 'IMG' && e.target.closest('#apGrid')) return e.target.classList.toggle('big');
  const act = e.target.closest('[data-act]'), add = e.target.closest('[data-c]'), res = e.target.closest('.ap-res'), gen = e.target.id === 'apGenAdd';
  const reply = e.target.closest('.ap-reply');
  if (reply) {
    $('apErr').hidden = true;
    try {
      const who = apWho(), text = (prompt('Your reply. The client sees it on their review page.') || '').trim(); if (!text) return;
      S.ap = await post(`/api/runs/${S.ap.run}/approval/comments`, { who, role: $('apRole').value, text, reply_to: reply.dataset.id, to_client: true });
      renderApproval();
    } catch (x) { apErr(x); }
    return;
  }
  if (!act && !add && !res && !gen) return;
  $('apErr').hidden = true;
  try {
    const who = apWho(), rid = S.ap.run;
    if (act) {
      const body = { action: act.dataset.act, who, role: $('apRole').value, note: $('apNote').value };
      try { S.ap = await post(`/api/runs/${rid}/approval`, body); }
      catch (x) {                             // the client's comments are open: say so, and pass on only if confirmed
        if (!/still open/.test(x.message) || !confirm(tr(x.message) + '\n\n' + tr('Pass it on anyway?'))) throw x;
        S.ap = await post(`/api/runs/${rid}/approval`, { ...body, confirm_open: true });
      }
    }
    else if (add) {
      const slot = add.dataset.c, fig = add.closest('figure'), vid = fig.querySelector('.ap-ba span:last-child video, :scope > video');
      S.ap = await post(`/api/runs/${rid}/approval/comments`, { who, role: $('apRole').value, text: fig.querySelector(`input[data-slot="${CSS.escape(slot)}"]`).value, slot,
        at: vid ? Number(vid.currentTime.toFixed(2)) : null, pin: S.apPin[slot] || null });
      delete S.apPin[slot];
    }
    else if (gen) S.ap = await post(`/api/runs/${rid}/approval/comments`, { who, role: $('apRole').value, text: $('apGenText').value, slot: null });
    else S.ap = await post(`/api/runs/${rid}/approval/comments/${res.dataset.id}/resolve`, { who });
    if (act) $('apNote').value = ''; if (gen) $('apGenText').value = '';
    renderApproval(); refreshRuns();
  } catch (x) { apErr(x); }
});

/* ---------- a whole video watched by an outside model (two films went out with flaws only a viewer saw, 2026-12-13) ---------- */
function renderFilm(j) {
  const fr = S.cfg?.film_review, video = j.status === 'succeeded' && /\.(mp4|mov|webm)$/i.test(j.output_path || '');
  $('monFilm').hidden = !(video && fr && (fr.available || j.inputs?.freview));
  if ($('monFilm').hidden) return;
  $('frGo').hidden = !fr.available;
  if (!$('frProd').options.length) loadProducts();
  const r = j.inputs?.freview;
  $('frVerdict').textContent = r ? '· ' + (r.findings.length ? tr(`${r.findings.length} to look at`) : tr('nothing found')) + (r.usd != null ? ` · $${Number(r.usd).toFixed(2)}` : '') : '';
  $('frList').innerHTML = r ? `<li class="n-${r.findings.length ? 'warn' : 'ok'}"><b>${esc(r.by)}</b>${esc(r.summary || '')}</li>`
    + r.findings.map(f => `<li class="n-warn"><b>${esc(tr(f.title))}</b>${f.at != null ? `<button type="button" class="linkbtn fr-seek" data-t="${f.at}">${Number(f.at).toFixed(1)} s</button> ` : ''}${esc(f.what)}</li>`).join('') : '';
  $('frErr').hidden = true;
}
$('frList').addEventListener('click', e => {
  const b = e.target.closest('.fr-seek'); if (!b) return;
  const vid = $('scrOut').querySelector('video'); if (vid) { vid.currentTime = Number(b.dataset.t); vid.pause(); }
});
$('frGo').onclick = async () => {
  const j = allJobs().find(x => x.id === S.sel); if (!j) return;
  let q; try { q = await post(`/api/jobs/${j.id}/film-review`, { quote: true }); } catch (x) { $('frErr').textContent = x.message; $('frErr').hidden = false; return; }
  if (!confirm(tr('Send this video to OpenAI to be watched?') + ' ' + tr(q.note))) return;
  const label = $('frGo').textContent;
  $('frGo').disabled = true; $('frGo').textContent = tr('Watching… a minute or two');
  try { const nj = await post(`/api/jobs/${j.id}/film-review`, { product: $('frProd').value || null, lang: document.documentElement.lang?.slice(0, 2) === 'ko' ? 'ko' : document.documentElement.lang?.slice(0, 2) === 'es' ? 'es' : 'en' }); Object.assign(j, nj); S.shown = ''; showMonitor(); }
  catch (x) { $('frErr').textContent = x.message; $('frErr').hidden = false; }
  finally { $('frGo').disabled = false; $('frGo').textContent = label; }
};

/* ---------- motion check on generated clips ---------- */
const MM_LEVEL = { ok: 'OK', warn: 'Check', check: 'Look', info: 'Note' };
function renderMotion(j) {
  const v = j.inputs?.vcheck, gen = j.task_type === 'image_to_video' || j.task_type === 'text_to_video';
  $('monMotion').hidden = !(gen && j.status === 'succeeded' && v);
  if ($('monMotion').hidden) return;
  $('mmVerdict').textContent = v.verdict === 'warn' ? '· something to look at' : v.verdict === 'check' ? '· worth a look' : v.verdict === 'ok' ? '· no glitches found; watch the action yourself' : '';
  $('mmList').innerHTML = v.checks.map(c => `<li class="n-${c.level === 'warn' ? 'warn' : c.level === 'ok' ? 'ok' : 'check'}"><b>${esc(MM_LEVEL[c.level] || 'Note')}</b>${c.t != null && c.level !== 'ok' ? `<button type="button" class="linkbtn mm-seek" data-t="${c.t}">${Number(c.t).toFixed(1)} s</button> ` : ''}${esc(c.text)}</li>`).join('');
  $('mmSheet').hidden = !j.inputs.vcheck_sheet;
  if (j.inputs.vcheck_sheet) $('mmSheet').href = `/files/outputs/${j.inputs.vcheck_sheet}?v=${encodeURIComponent(String((v.track || []).length) + v.verdict)}`;
  $('mmClaude').hidden = !(S.cfg?.review_available) || !j.inputs.vcheck_sheet;
  const r = j.inputs.vreview;
  $('mmClaudeList').innerHTML = r ? `<li class="n-${r.verdict === 'fail' ? 'warn' : 'ok'}"><b>Claude</b>${esc(r.summary || '')}</li>` + (r.checks || []).filter(c => !c.ok).map(c => `<li class="n-warn"><b>${esc(c.title)}</b>${esc(c.note)}</li>`).join('') : '';
  $('mmErr').hidden = true;
}
$('mmList').addEventListener('click', e => {
  const b = e.target.closest('.mm-seek'); if (!b) return;
  const vid = $('scrOut').querySelector('video'); if (vid) { vid.currentTime = Number(b.dataset.t); vid.pause(); }
});
$('mmMark').onclick = () => {
  const j = allJobs().find(x => x.id === S.sel); if (!j) return;
  const url = j.inputs.character_url && !j.inputs.continues ? j.inputs.character_url : (j.inputs.thumb ? `/files/outputs/${j.inputs.thumb}` : null);
  if (!url) return;
  S.boxJob = j.id;
  openBox(null, url, j.inputs.vcheck_box || null, null);
};
$('mmClaude').onclick = async () => {
  const j = allJobs().find(x => x.id === S.sel); if (!j) return;
  if (!confirm('Have Claude check the frames for about $0.08?')) return;
  $('mmClaude').disabled = true; $('mmClaude').textContent = 'Checking…';
  try { const nj = await post(`/api/jobs/${j.id}/motion-review`, {}); Object.assign(j, nj); S.shown = ''; showMonitor(); }
  catch (x) { $('mmErr').textContent = x.message; $('mmErr').hidden = false; }
  finally { $('mmClaude').disabled = false; $('mmClaude').textContent = 'Check the frames with Claude · ~$0.08'; }
};

/* ---------- ad results: what won, and the next batch ---------- */
const CALL_L = { winner: 'Winner', behind: 'Behind', close: 'Neck and neck', 'too early': 'Too early' };
const DIM_L = { hook: 'Headlines', scene: 'Pictures', format: 'Formats' };
function renderPerf(p) {
  if (!p) { $('abPerf').innerHTML = ''; return; }
  if (p.error) { $('abPerf').innerHTML = `<p class="err">${esc(p.error)}</p>`; return; }
  const pctv = v => v == null ? '–' : (v * 100).toFixed(2) + '%';
  const max = Math.max(...Object.values(p.by).flat().map(r => r.rate || 0), 1e-9);
  $('abPerf').innerHTML = `<p class="sub">${p.matched} ad(s) matched from ${p.rows} row(s) · compared on ${esc(p.metric)} · ${Math.round(p.totals.impressions).toLocaleString()} impressions${p.unmatched.length ? ` · ${p.unmatched.length} row(s) not from this batch` : ''}</p>
    <ul class="notes">${p.insights.map(t => `<li class="n-ok"><b>Learned</b>${esc(t)}</li>`).join('')}</ul>
    ${Object.entries(p.by).map(([dim, rows]) => `<h4>${esc(DIM_L[dim] || dim)}</h4><table class="perf"><thead><tr><th></th><th>Rate</th><th></th><th>Impressions</th><th>Clicks</th><th>Spend</th><th>Chance best</th><th></th></tr></thead><tbody>
      ${rows.map(r => `<tr class="c-${r.call.replace(' ', '-')}"><td>${esc(r.label)}</td><td>${pctv(r.rate)}</td><td><i class="q-bar" style="width:${Math.round((r.rate || 0) / max * 80)}px"></i></td><td>${Math.round(r.impressions).toLocaleString()}</td><td>${Math.round(r.clicks).toLocaleString()}</td><td>${r.spend.toLocaleString()}</td><td>${Math.round(r.p_best * 100)}%</td><td><b>${esc(CALL_L[r.call] || r.call)}</b></td></tr>`).join('')}</tbody></table>`).join('')}
    <p class="inline gap"><button type="button" class="btn" id="abNext">Make the next batch from these results</button>${(p.next.dropped_hooks || []).length ? `<span class="sub">Leaves out: ${p.next.dropped_hooks.map(h => '“' + esc(h) + '”').join(', ')}</span>` : ''}</p>`;
}
$('abCsv').addEventListener('change', async e => {
  const f = e.target.files[0]; if (!f) return;
  $('abErr').hidden = true;
  const fd = new FormData(); fd.append('file', f);
  try { S.ab = await api(`/api/runs/${S.ab.id}/results`, { method: 'POST', body: fd }); renderBatch(); }
  catch (x) { $('abErr').textContent = x.message; $('abErr').hidden = false; }
  e.target.value = '';
});
$('abPerf').addEventListener('click', async e => {
  if (e.target.id !== 'abNext') return;
  const n = S.ab.perf.next;
  $('abDlg').close();
  pickTpl('ad_batch');
  const set = (id, v) => { const el = $('tplFields').querySelector(`[data-id="${id}"]`); if (!el || v == null) return; if (el.type === 'checkbox') el.checked = !!v; else el.value = v; };
  for (const k of ['product_name', 'hooks', 'ad_sub', 'ad_cta', 'ad_offer', 'formats', 'include_plain']) set(k, n[k]);
  if (n.product_card) set('product_card', n.product_card);
  if (n.product_photo) {
    S.tplVals.product_photo = n.product_photo;
    const drop = $('tplFields').querySelector('.tf[data-id="product_photo"] .tf-name'); if (drop) drop.textContent = 'From the last batch';
  }
  await loadScenePick();
  for (const cb of $('tplFields').querySelectorAll('.scene-pick input')) cb.checked = (n.scenes || []).includes(cb.value);
  tplQuote();
  document.querySelector('[data-sec="words"]')?.scrollIntoView({ behavior: 'smooth' });
});

/* ---------- storyboard film: keyframes first, then motion ---------- */
const CAMERAS = ['Static', 'Push in', 'Pull back', 'Orbit left', 'Orbit right', 'Tilt up', 'Slide sideways', 'Handheld'];
const PRESET_OF = { 'Orbit': 'Orbit left', 'Tilt / crane': 'Tilt up', 'Slide / track': 'Slide sideways', 'Static': 'Static', 'Push in': 'Push in', 'Pull back': 'Pull back', 'Handheld': 'Handheld' };
let sbTimer;
$('runList').addEventListener('click', e => { const b = e.target.closest('.sb-open'); if (b) openStoryboard(b.dataset.id); });
// correcting a YouTube edit's captions: each line editable; saving makes the SRT and the vertical clips again (free)
$('runList').addEventListener('click', async e => {
  const b = e.target.closest('.cap-open'); if (!b) return;
  S.capRun = b.dataset.id; $('capErr').hidden = true; $('capNote').textContent = '';
  try {
    const { lines } = await api(`/api/runs/${S.capRun}/captions`);
    S.capLines = lines;
    $('capList').innerHTML = lines.map((l, i) => `<li><span class="cap-t">${esc(stampOf(l.start))}</span><textarea rows="2" data-i="${i}">${esc(l.text)}</textarea></li>`).join('');
    $('capDlg').showModal();
  } catch (x) { alert(x.message); }
});
const stampOf = t => { t = Math.floor(t); return `${Math.floor(t / 60)}:${String(t % 60).padStart(2, '0')}`; };
$('capSave').onclick = async () => {
  const edits = [...$('capList').querySelectorAll('textarea')].map(t => ({ ...S.capLines[+t.dataset.i], text: t.value }))
    .filter((l, i) => l.text.trim() !== S.capLines[i].text.trim());
  if (!edits.length) { $('capNote').textContent = 'Nothing changed.'; return; }
  $('capSave').disabled = true; $('capNote').textContent = 'Making the captions and clips again…';
  try {
    const r = await api(`/api/runs/${S.capRun}/captions`, { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ lines: edits }) });
    $('capNote').textContent = `${r.changed} line(s) corrected; the SRT and the clips are made again.` + (r.learned.length ? ` Learned: ${r.learned.join(', ')}` : '');
    S.capLines = (await api(`/api/runs/${S.capRun}/captions`)).lines;
    await refreshRuns();
  } catch (x) { $('capErr').textContent = x.message; $('capErr').hidden = false; }
  $('capSave').disabled = false;
};
async function openStoryboard(id) {
  S.sb = await api('/api/runs/' + id); $('sbErr').hidden = true; await renderStoryboard(); $('sbDlg').showModal();
}
async function renderStoryboard() {
  const r = S.sb, f = r.fields, shots = f._shots || [], kb = f._kbusy || {};
  $('sbSub').textContent = `${shots.filter(s => s.approved).length} of ${shots.length} stills approved · ${shots.filter(s => s.video).length} clip(s) picked`;
  $('sbDir').innerHTML = dirNotes(r.direction || []);
  $('sbGaps').innerHTML = (r.card_gaps || []).map(g => `<li class="n-check"><b>Card</b><span>${esc(g)}<br><button type="button" class="linkbtn prod-manage">Edit card</button></span></li>`).join('');
  // the picked clip and the newest up front, older takes folded away: every take of every shot laid out with four
  // buttons each was a wall of clips (2026-12-09)
  function sbClip(v, sh, i) {
    if (v.status !== 'done') return `<figure><span class="ph">${v.status === 'failed' ? 'Failed' : 'Animating…'}</span></figure>`;
    // a clip whose motion check never ran (or failed to run) is "Not checked", never a green pass (2026-12-11)
    const vd = v.vcheck?.verdict;
    const verdict = vd === 'warn' ? ['fail', 'Motion problem'] : vd === 'check' ? ['diff', 'Worth a look']
      : vd === 'pass' || vd === 'ok' ? ['pass', 'No jumps or flicker found'] : ['diff', 'Not checked'];
    const notes = [v.note, ...(v.vcheck?.checks || []).filter(c => c.level === 'warn' || c.level === 'check').map(c => c.text)].filter(Boolean).join(' ');
    const said = v.person_verdict ? (v.person_verdict.ok ? 'You said it looks right' : 'You said: something is wrong') : '';
    return `<figure class="${v.job === sh.video ? 'on' : ''}"><video src="${esc(v.url)}" muted loop playsinline preload="metadata" onmouseenter="this.play()" onmouseleave="this.pause()" title="${esc(v.model || '')}"></video><button type="button" class="lb-open sb-lbv" data-url="${esc(v.url)}" data-i="${i}" data-model="${esc(v.model || '')}" aria-label="View large">⤢</button>
      <span class="rv ${verdict[0]}" title="${esc(notes || (verdict[0] === 'pass' ? 'The check found no jumps or flicker; watch it yourself for anything physically wrong.' : ''))}">${verdict[1]}</span>${said ? `<small class="${v.person_verdict.ok ? 'n-ok' : 'n-warn'}">${said}</small>` : ''}
      <span class="sb-clip-acts">${!sh.video && v.job === sh.auto_video ? '<span class="badge">Suggested</span> ' : ''}<button type="button" class="btn ${v.job === sh.video ? '' : 'ghost'} sb-vid" data-i="${i}" data-j="${esc(v.job)}">${v.job === sh.video ? 'Picked' : 'Use'}</button>
      <button type="button" class="iconbtn sb-judge" data-j="${esc(v.job)}" data-ok="1" title="Looks right" aria-label="Looks right">👍</button><button type="button" class="iconbtn sb-judge" data-j="${esc(v.job)}" data-ok="0" title="Something's wrong" aria-label="Something's wrong">👎</button>${v.sheet ? `<a class="iconbtn" href="${esc(v.sheet)}" target="_blank" rel="noopener" title="Frames" aria-label="Frames">▦</a>` : ''}</span></figure>`;
  }
  function sbClips(vids, sh, i) {
    if (vids.length <= 2) return vids.map(v => sbClip(v, sh, i)).join('');
    const picked = vids.find(v => v.job === sh.video), newest = vids[vids.length - 1];
    const front = [picked, newest !== picked ? newest : null].filter(Boolean);
    const rest = vids.filter(v => !front.includes(v));
    return front.map(v => sbClip(v, sh, i)).join('')
      + (rest.length ? `<details class="sb-older"><summary>Earlier clips (${rest.length})</summary><div class="sb-vids">${rest.map(v => sbClip(v, sh, i)).join('')}</div></details>` : '');
  }
  // shots can be added, duplicated, moved and removed (free); not while stills or clips are being made for them
  const edBusy = Object.keys(kb).length > 0 || shots.some(s => (s.videos || []).some(v => v.status === 'running'));
  $('sbShots').innerHTML = shots.map((sh, i) => {
    const vids = sh.videos || [];
    return `<li class="sb-shot ${sh.approved ? 'ok' : ''}">
      <div class="sb-head"><b>Shot ${i + 1}</b> <input class="sb-text" data-i="${i}" value="${esc(sh.text)}" aria-label="What happens in this shot">
        <select class="sb-cam" data-i="${i}" aria-label="Camera move">${CAMERAS.map(c => `<option value="${esc(c)}" ${c === sh.camera ? 'selected' : ''}>${esc(c)}${(r.camera_advice || {})[c] ? ' ⚠' : ''}</option>`).join('')}</select>
        <span class="sb-order" ${edBusy ? 'title="' + esc(SB_BUSY) + '"' : ''}><button type="button" class="iconbtn sb-up" data-i="${i}" ${i === 0 || edBusy ? 'disabled' : ''} aria-label="Move shot ${i + 1} earlier">↑</button><button type="button" class="iconbtn sb-down" data-i="${i}" ${i === shots.length - 1 || edBusy ? 'disabled' : ''} aria-label="Move shot ${i + 1} later">↓</button><button type="button" class="linkbtn sb-dup" data-i="${i}" ${edBusy || shots.length >= 8 ? 'disabled' : ''}>Duplicate</button><button type="button" class="linkbtn sb-rm" data-i="${i}" ${edBusy || shots.length <= 1 ? 'disabled' : ''}>Remove</button></span></div>
      ${(sh.warnings || []).map(w => `<p class="sb-warn">✎ ${esc(w)}</p>`).join('')}
      ${(r.camera_advice || {})[sh.camera] ? `<p class="sb-warn">⚠ ${esc(r.camera_advice[sh.camera].text)}${r.camera_advice[sh.camera].instead ? ` <button type="button" class="linkbtn sb-swap" data-i="${i}" data-c="${esc(PRESET_OF[r.camera_advice[sh.camera].instead] || r.camera_advice[sh.camera].instead)}">Use ${esc(PRESET_OF[r.camera_advice[sh.camera].instead] || r.camera_advice[sh.camera].instead)}</button>` : ''}</p>` : ''}
      <div class="sb-row">
        <div class="sb-keys">${(sh.take_urls || []).map(t => `<figure class="${t.asset === sh.key ? 'on' : ''}"><img src="${esc(t.url)}" alt="" data-pick="${esc(t.asset)}" data-i="${i}">${t.review?.verdict === 'fail' ? '<span class="rv fail">Failed check</span>' : ''}<button type="button" class="lb-open sb-lb" data-url="${esc(t.url)}" data-i="${i}" aria-label="View large">⤢</button></figure>`).join('')}
          ${kb[String(i)] ? '<em>Making…</em>' : ''}</div>
        <div class="sb-acts">
          ${sh.key ? `<button type="button" class="btn ${sh.approved ? 'ghost' : ''} sb-approve" data-i="${i}" data-v="${sh.approved ? 0 : 1}">${sh.approved ? 'Approved · undo' : 'Approve this still'}</button>` : '<span class="sub">No still yet.</span>'}
          <button type="button" class="btn ${sh.key ? 'ghost' : ''} sb-more" data-i="${i}" ${kb[String(i)] ? 'disabled' : ''}>${sh.key ? 'Another still' : 'Make the still'} · ~7 cr${retryNote()}</button>
          <button type="button" class="linkbtn sb-mark" data-i="${i}">${!sh.box ? 'Mark the product' : sh.box_by === 'person' ? 'Product marked' : 'Found automatically · check'}</button>
          ${!sh.box && S.cfg?.review_available ? `<button type="button" class="linkbtn sb-find" data-i="${i}">Find with Claude · ~$0.02</button>` : ''}
          ${sh.approved && vids.length && !vids.some(v => v.status === 'running') ? `<button type="button" class="btn ghost sb-again" data-i="${i}">Another clip</button>` : ''}
        </div>
        <div class="sb-vids">${sbClips(vids, sh, i)}</div>
      </div></li>`;
  }).join('');
  const removed = (f._removed || []).length;
  $('sbShots').insertAdjacentHTML('beforeend', `<li class="sb-addrow">${shots.length < 8 ? `<button type="button" class="btn ghost sb-add" ${edBusy ? 'disabled title="' + esc(SB_BUSY) + '"' : ''}>+ Add shot</button>` : '<span class="sub">A storyboard holds up to 8 shots.</span>'}${removed ? ` <button type="button" class="linkbtn sb-undo-rm" ${edBusy ? 'disabled' : ''}>Bring back the removed shot</button>` : ''}</li>`);
  try {
    if (S.sbPrioSet !== r.id) { $('sbPriority').value = r.fields.video_priority || 'balanced'; S.sbPrioSet = r.id; }
    const q = await api(`/api/runs/${r.id}/animate/quote?takes=${$('sbTakes').value}&compare=${$('sbCompare').checked}&priority=${$('sbPriority').value}`); S.sbQ = q;
    $('sbPlan').innerHTML = (q.plan || []).map(p => `<li class="n-check"><b>Shot ${p.shot} · ${esc(p.model)} · ~${Math.round(p.credits)} cr${p.compare ? ` · + ${esc(p.compare)}` : ''}</b>${whyList(p.why_parts)}</li>`).join('');
    $('sbAnimate').disabled = !q.shots.length;
    $('sbQuote').textContent = q.shots.length ? `Shot ${q.shots.join(', ')} · ${q.seconds} s each · ~${Math.round(q.credits)} cr` : (q.note || ''); } catch {}
  $('sbJoin').disabled = !shots.length || shots.some(s => !s.video);
  // why Join is off, and the clean takes the studio would pick, offered (never picked without asking)
  const missing = shots.map((s, i) => s.video ? null : i + 1).filter(Boolean);
  $('sbJoinWhy').textContent = missing.length && shots.length ? `Pick a clip for shot ${missing.join(', ')}` : '';
  const sugg = shots.map((s, i) => !s.video && s.auto_video && (s.videos || []).some(v => v.job === s.auto_video && v.status === 'done') ? i + 1 : null).filter(Boolean);
  $('sbSuggest').hidden = !sugg.length; S.sbSugg = sugg;
  if (sugg.length) $('sbSuggest').textContent = `Use the suggested clips (${sugg.length})`;
  renderFinish(r);
  renderTune(r);
  $('sbFilm').innerHTML = r.film ? (r.film.url ? `<a class="btn" href="${esc(r.film.url)}" target="_blank" rel="noopener">Watch the film</a>` : '<em>Joining…</em>') : '';
  clearTimeout(sbTimer);
  const busy = Object.keys(kb).length || shots.some(s => (s.videos || []).some(v => v.status === 'running')) || (r.film && !r.film.url && r.film.status !== 'failed') || r.finished?.status === 'running';
  if (busy && $('sbDlg').open !== false) sbTimer = setTimeout(async () => { try { S.sb = await api('/api/runs/' + S.sb.id); renderStoryboard(); } catch {} }, 3000);
}
const sbPost = async (path, body) => { $('sbErr').hidden = true; try { S.sb = await post(`/api/runs/${S.sb.id}${path}`, body); await renderStoryboard(); } catch (x) { $('sbErr').textContent = x.message; $('sbErr').hidden = false; } };
const SB_BUSY = 'Wait until the stills and clips being made are done; then shots can be added, moved or removed.';
$('sbShots').addEventListener('click', e => {
  const t = e.target;
  if (t.dataset.pick) return sbPost(`/shots/${t.dataset.i}`, { pick: t.dataset.pick });
  const lbk = t.closest('.sb-lb, .sb-lbv');
  if (lbk) {
    const sh = S.sb.fields._shots[lbk.dataset.i], n = Number(lbk.dataset.i) + 1;
    if (lbk.classList.contains('sb-lb')) return openLightbox([{ url: lbk.dataset.url, kind: 'img', label: tr(`Shot ${n}`) }, ...realOf(S.sb)], tr('Compare with the real product'));
    // a clip beside the other finished clips of its shot (they play in step), or beside its still
    const marksOf = v => (v?.vcheck?.checks || []).filter(c => c.t != null);
    const me = (sh.videos || []).find(v => v.url === lbk.dataset.url);
    const others = (sh.videos || []).filter(v => v.status === 'done' && v.url && v.url !== lbk.dataset.url).slice(0, 1).map(v => ({ url: v.url, kind: 'video', label: v.model || '', marks: marksOf(v) }));
    return openLightbox([{ url: lbk.dataset.url, kind: 'video', label: lbk.dataset.model, marks: marksOf(me) }, ...(others.length ? others : [{ url: sh.key_url, kind: 'img', label: tr('Its still') }])], tr(`Shot ${n}`));
  }
  const ed = t.closest('.sb-up, .sb-down, .sb-dup, .sb-rm, .sb-add, .sb-undo-rm');
  if (ed) {
    const i = Number(ed.dataset.i);
    if (ed.classList.contains('sb-up')) return sbPost('/shot-list', { op: 'move', i, to: i - 1 });
    if (ed.classList.contains('sb-down')) return sbPost('/shot-list', { op: 'move', i, to: i + 1 });
    if (ed.classList.contains('sb-dup')) return sbPost('/shot-list', { op: 'duplicate', i });
    if (ed.classList.contains('sb-rm')) return sbPost('/shot-list', { op: 'remove', i });
    if (ed.classList.contains('sb-undo-rm')) return sbPost('/shot-list', { op: 'undo_remove' });
    const text = (prompt('What happens in the new shot? Add "// camera move" at the end if you like (for example: // 줌인).') || '').trim(); if (!text) return;
    const [what, cam] = text.split('//');
    return sbPost('/shot-list', { op: 'add', text: what.trim(), camera: (cam || '').trim() || null });
  }
  const ap = t.closest('.sb-approve'); if (ap) return sbPost(`/shots/${ap.dataset.i}`, { approve: ap.dataset.v === '1' });
  const mo = t.closest('.sb-more'); if (mo) { if (confirm('Make another still for this shot for about 7 credits?')) sbPost(`/shots/${mo.dataset.i}/keyframes`, { count: 1 }); return; }
  const vd = t.closest('.sb-vid'); if (vd) return sbPost(`/shots/${vd.dataset.i}`, { video: vd.dataset.j });
  const jg = t.closest('.sb-judge');
  if (jg) {
    const ok = jg.dataset.ok === '1';
    const tr = x => window.studioLang?.t ? window.studioLang.t(x) : x;
    const note = ok ? '' : prompt(tr('What is wrong? (e.g. the key sticks to the fingers). The studio learns from it when it picks models.'));
    if (note === null) return;
    (async () => { try { await post(`/api/jobs/${jg.dataset.j}/verdict`, { ok, note: note || '' }); S.sb = await api('/api/runs/' + S.sb.id); renderStoryboard(); }
      catch (x) { $('sbErr').textContent = x.message; $('sbErr').hidden = false; } })();
    return;
  }
  const sw = t.closest('.sb-swap'); if (sw) return sbPost(`/shots/${sw.dataset.i}`, { camera: sw.dataset.c });
  const fd = t.closest('.sb-find'); if (fd) { if (confirm('Find the product in this still with Claude for about $0.02?')) sbPost(`/shots/${fd.dataset.i}/find`, {}); return; }
  const ag = t.closest('.sb-again');
  if (ag) {
    (async () => {
      const q = await api(`/api/runs/${S.sb.id}/animate/quote?takes=1&shot=${ag.dataset.i}`);
      if (confirm(`Make another clip of shot ${Number(ag.dataset.i) + 1} for about ${Math.round(q.credits)} credits?`)) sbPost('/animate', { takes: 1, shots: [Number(ag.dataset.i)] });
    })();
    return;
  }
  const mk = t.closest('.sb-mark');
  if (mk) { const sh = S.sb.fields._shots[mk.dataset.i]; openBox(sh.key, sh.key_url, sh.box, async () => { S.sb = await api('/api/runs/' + S.sb.id); renderStoryboard(); }); }
});
$('sbShots').addEventListener('change', e => {
  const c = e.target.closest('.sb-cam'); if (c) return sbPost(`/shots/${c.dataset.i}`, { camera: c.value });
  const t = e.target.closest('.sb-text'); if (t) sbPost(`/shots/${t.dataset.i}`, { text: t.value });
});
$('sbTakes').onchange = $('sbPriority').onchange = $('sbCompare').onchange = renderStoryboard;
$('sbAnimate').onclick = () => {
  const q = S.sbQ; if (!q || !q.shots.length) return;
  const t = s => window.studioLang?.t ? window.studioLang.t(s) : s;
  const warn = (q.warnings || []).map(w => `${t('Shot ' + w.shot)}: ${t(w.text)}`).join('\n');
  const plan = (q.plan || []).map(p => `${t('Shot ' + p.shot)} → ${p.model}${p.compare ? ' + ' + p.compare : ''} (~${Math.round(p.credits)} cr)`).join('\n');
  if (!confirm(plan + '\n\n' + (warn ? warn + '\n\n' : '') + t(`Animate shot ${q.shots.join(', ')} (${q.takes} clip(s) each) for about ${Math.round(q.credits)} credits?`))) return;
  sbPost('/animate', { takes: Number($('sbTakes').value), compare: $('sbCompare').checked, priority: $('sbPriority').value });
};
$('sbJoin').onclick = () => sbPost('/assemble', {});
$('sbSuggest').onclick = () => { if (confirm(tr(`Use the suggested clip for shot ${(S.sbSugg || []).join(', ')}? Each is the one clean take of its shot.`))) sbPost('/use-suggested', {}); };
$('sbDlg').addEventListener('close', () => clearTimeout(sbTimer));

/* ---------- voiceover, music, captions, level ---------- */
function renderFinish(r) {
  $('sbFin').hidden = !(r.film && r.film.url);
  if ($('sbFin').hidden) return;
  if (!$('sbAddLang').options.length) $('sbAddLang').innerHTML = Object.entries(LANG_L).map(([k, v]) => `<option value="${k}">${esc(v)}</option>`).join('');
  $('sbTrans').hidden = !S.cfg?.review_available;
  if (!$('sbVoice').options.length) {
    const voices = (S.cfg.providers.find(p => p.tasks.includes('tts') && p.available && p.id !== 'mock') || S.cfg.providers.find(p => p.tasks.includes('tts')))?.options?.tts?.voices || ['Serene'];
    $('sbVoice').innerHTML = voices.map(v => `<option ${v === 'Serene' ? 'selected' : ''}>${esc(v)}</option>`).join('');
  }
  const fin = r.finished;
  if (fin && !$('sbScript').value && fin.script) $('sbScript').value = fin.script;
  $('sbFinal').innerHTML = !fin ? '' : fin.status === 'running' ? '<em>Making the voice and music, then mixing…</em>'
    : fin.status === 'failed' ? `<p class="err">${esc(fin.error || 'Failed')}</p>`
    : `<p class="inline gap"><a class="btn" href="${esc(fin.url)}" target="_blank" rel="noopener">Watch the finished film</a>${fin.srt ? `<a class="linkbtn" href="${esc(fin.srt)}" download>Captions (SRT)</a>` : ''}</p>
       ${shapeLinks(fin.shapes)}
       <ul class="notes">${(fin.checks || []).map(c => `<li class="n-${c.level === 'warn' ? 'warn' : c.level === 'ok' ? 'ok' : 'check'}"><b>${esc(LK_LEVEL[c.level] || 'Note')}</b>${esc(c.text)}</li>`).join('')}</ul>`
       + (fin.versions || []).map(v => `<p class="inline gap"><b>${esc(LANG_L[v.lang] || v.lang)}</b><a class="btn ghost" href="${esc(v.url)}" target="_blank" rel="noopener">Watch</a>${v.srt ? `<a class="linkbtn" href="${esc(v.srt)}" download>SRT</a>` : ''}${shapeLinks(v.shapes, true)}<span class="sub">${esc((v.checks || []).filter(c => c.level !== 'ok').map(c => c.text).join(' '))}</span></p>`).join('');
  sbFitNow();
}
let sbFitT;
function sbFitNow() {
  clearTimeout(sbFitT);
  sbFitT = setTimeout(async () => {
    if (!S.sb) return;
    const text = $('sbScript').value.trim(), music = $('sbMusic').checked;
    try {
      const q = await post(`/api/runs/${S.sb.id}/finish/quote`, { script: text, music, versions: sbVersions(), effects: $('sbFx').checked });
      (q.versions || []).forEach(v => { const li = $('sbVers').querySelector(`li[data-lang="${v.lang}"] .fit`); if (li) li.innerHTML = `<b class="n-${v.fit.level}">${esc(LK_LEVEL[v.fit.level] || '')}</b> ${esc(v.fit.text)}`; });
      S.sbFinQ = q;
      $('sbFit').innerHTML = q.fit ? `<li class="n-${q.fit.level === 'warn' ? 'warn' : q.fit.level === 'ok' ? 'ok' : 'check'}"><b>${esc(LK_LEVEL[q.fit.level] || 'Note')}</b>${esc(q.fit.text)}</li>`
        + (q.spoken !== text && text ? `<li class="n-check"><b>Said as</b>${esc(q.spoken)}</li>` : '') : '';
      $('sbFinish').disabled = (!text && !music) || q.fit?.level === 'warn' || (q.versions || []).some(v => v.fit.level === 'warn');
      $('sbFinQ').textContent = `~${Math.round(q.credits)} cr for the ${[text && 'voice', music && 'music', (q.effects || []).length && 'sound effects'].filter(Boolean).join(' and ') || 'sound'}; mixing, level and captions are free.`;
    } catch (x) { $('sbFinQ').textContent = x.message; }
  }, 350);
}
$('sbScript').addEventListener('input', sbFitNow); $('sbMusic').onchange = $('sbFx').onchange = sbFitNow;
/* ---------- voice tuning: the same voice shaped here, free; delivery is set before the voice is made ---------- */
const TUNE_L = { warmth: 'Warmth', presence: 'Edge', air: 'Breath', deess: 'Soft s', compress: 'Closeness', room: 'Room', speed: 'Speed', pitch: 'Pitch', music: 'Music level' };
async function renderTune(r) {
  const fin = r.finished, show = !!(fin && fin.status === 'done' && fin.script);
  $('sbTune').hidden = !show; if (!show) return;
  if (!S.tuneCfg) { try { S.tuneCfg = await api('/api/voice/tuning'); } catch { return; } }
  if (S.tuneFor === r.id) return;
  S.tuneFor = r.id;
  const cur = fin.tone || {};
  $('tuneSliders').innerHTML = Object.entries(S.tuneCfg.ranges).map(([k, g]) => `<label>${esc(TUNE_L[k] || k)} <input type="range" data-k="${k}" min="${g.min}" max="${g.max}" step="${(g.max - g.min) / 40}" value="${cur[k] ?? g.neutral}"><output>${(+(cur[k] ?? g.neutral)).toFixed(2)}</output></label>`).join('');
}
const tuneValues = () => Object.fromEntries([...$('tuneSliders').querySelectorAll('input')].map(i => [i.dataset.k, Number(i.value)]));
$('tuneSliders').addEventListener('input', e => { const o = e.target.nextElementSibling; if (o) o.textContent = Number(e.target.value).toFixed(2); });
$('tunePreset').onchange = () => {
  const p = { ...(S.tuneCfg?.presets?.[$('tunePreset').value] || {}) };
  for (const i of $('tuneSliders').querySelectorAll('input')) { const g = S.tuneCfg.ranges[i.dataset.k]; i.value = p[i.dataset.k] ?? g.neutral; i.nextElementSibling.textContent = Number(i.value).toFixed(2); }
};
$('tuneListen').onclick = async () => {
  try { const r = await post(`/api/runs/${S.sb.id}/finish/tune/preview`, { tone: tuneValues() }); $('tuneAudio').src = r.url; $('tuneAudio').hidden = false; $('tuneAudio').play(); }
  catch (x) { $('sbErr').textContent = x.message; $('sbErr').hidden = false; }
};
$('tuneApply').onclick = () => { S.tuneFor = null; sbPost('/finish/tune', { tone: tuneValues() }); };

$('sbFinish').onclick = () => {
  const q = S.sbFinQ;
  if (!confirm(`Make the voice${$('sbMusic').checked ? ' and music' : ''} for about ${Math.round(q?.credits || 0)} credits, then mix, level and caption the film?`)) return;
  sbPost('/finish', { script: $('sbScript').value.trim(), voice: $('sbVoice').value, music: $('sbMusic').checked, captions: $('sbCaps').checked, versions: sbVersions(),
    shapes: [...document.querySelectorAll('.sb-shapes input:checked')].map(x => x.value), effects: $('sbFx').checked,
    delivery: { stability: Number($('sbStab').value), style: Number($('sbStyle').value) } });
};

/* ---------- language versions of a finished film ---------- */
const LANG_L = { ko: 'Korean', en: 'English', ja: 'Japanese', zh: 'Chinese', es: 'Spanish', fr: 'French', de: 'German', it: 'Italian', pt: 'Portuguese' };
function sbVersions() {
  return [...$('sbVers').querySelectorAll('li')].map(li => ({ lang: li.dataset.lang, script: li.querySelector('textarea').value.trim() })).filter(v => v.script);
}
function sbAddVersion(lang, text = '') {
  if ($('sbVers').querySelector(`li[data-lang="${lang}"]`)) return;
  const li = document.createElement('li'); li.dataset.lang = lang;
  li.innerHTML = `<b>${esc(LANG_L[lang] || lang)}</b><textarea rows="2" maxlength="2000" placeholder="What the voice says in this language"></textarea><span class="fit sub"></span><button type="button" class="linkbtn sb-rmv">Remove</button>`;
  li.querySelector('textarea').value = text;
  $('sbVers').appendChild(li);
}
$('sbAddV').onclick = () => { sbAddVersion($('sbAddLang').value); sbFitNow(); };
$('sbVers').addEventListener('input', sbFitNow);
$('sbVers').addEventListener('click', e => { if (e.target.closest('.sb-rmv')) { e.target.closest('li').remove(); sbFitNow(); } });
$('sbTrans').onclick = async () => {
  const text = $('sbScript').value.trim(); if (!text) return;
  const langs = [...$('sbVers').querySelectorAll('li')].map(li => li.dataset.lang);
  if (!langs.length) { $('sbErr').textContent = 'Add the languages first.'; $('sbErr').hidden = false; return; }
  if (!confirm(`Translate the script into ${langs.map(l => LANG_L[l]).join(', ')} with Claude for about $0.02?`)) return;
  $('sbTrans').disabled = true;
  try {
    const r = await post('/api/voice/translate', { text, langs, seconds: S.sbFinQ?.seconds || 15 });
    for (const v of r.versions) { const li = $('sbVers').querySelector(`li[data-lang="${v.lang}"] textarea`); if (li) li.value = v.script; }
    sbFitNow();
  } catch (x) { $('sbErr').textContent = x.message; $('sbErr').hidden = false; }
  finally { $('sbTrans').disabled = false; }
};

function shapeLinks(shapes, inline) {
  const e = Object.entries(shapes || {}); if (!e.length) return '';
  const items = e.map(([k, v]) => `<a class="linkbtn" href="${esc(v.url)}" target="_blank" rel="noopener" title="${esc(v.why)}">${esc(k)}</a>${inline ? '' : ` <small class="sub">${esc(v.mode === 'follow' ? 'follows the product' : v.mode === 'fill' ? 'whole picture on a blurred fill' : 'as made')}</small>`}`);
  return inline ? items.join(' ') : `<ul class="notes">${e.map(([k, v], n) => `<li class="n-${v.mode === 'fill' ? 'check' : 'ok'}"><b>${esc(k)}</b>${items[n]} · ${esc(v.why)}</li>`).join('')}</ul>`;
}

/* ---------- finish any video: voice, captions, languages, shapes ---------- */
let finTimer, finFitT;
$('finOpen').onclick = () => { const j = allJobs().find(x => x.id === S.sel); if (j) openFinish(j.id); };
async function openFinish(jid) {
  S.fin = await api(`/api/jobs/${jid}/finish`);
  $('finErr').hidden = true; $('finVid').src = S.fin.url || '';
  if (!$('finVoice').options.length) {
    const voices = (S.cfg.providers.find(p => p.tasks.includes('tts') && p.available && p.id !== 'mock') || S.cfg.providers.find(p => p.tasks.includes('tts')))?.options?.tts?.voices || ['Serene'];
    $('finVoice').innerHTML = voices.map(v => `<option ${v === 'Serene' ? 'selected' : ''}>${esc(v)}</option>`).join('');
    $('finAddLang').innerHTML = Object.entries(LANG_L).map(([k, v]) => `<option value="${k}">${esc(v)}</option>`).join('');
  }
  $('finTrans').hidden = !S.cfg?.review_available;
  $('finVers').innerHTML = ''; $('finScript').value = S.fin.finished?.script || '';
  renderFinOut(); finFit(); $('finDlg').showModal();
}
const finVersions = () => [...$('finVers').querySelectorAll('li')].map(li => ({ lang: li.dataset.lang, script: li.querySelector('textarea').value.trim() })).filter(v => v.script);
function finFit() {
  clearTimeout(finFitT);
  finFitT = setTimeout(async () => {
    const text = $('finScript').value.trim(), music = $('finMusic').checked;
    try {
      const q = await post(`/api/jobs/${S.fin.job}/finish/quote`, { script: text, music, versions: finVersions() });
      S.finQ = q;
      const line = (lv, t) => `<li class="n-${lv === 'warn' ? 'warn' : lv === 'ok' ? 'ok' : 'check'}"><b>${esc(LK_LEVEL[lv] || 'Note')}</b>${esc(t)}</li>`;
      $('finFit').innerHTML = (q.fit ? line(q.fit.level, q.fit.text) : '') + (q.spoken && q.spoken !== text ? line('check', 'Said as: ' + q.spoken) : '')
        + (q.sound_note ? line('warn', q.sound_note) : '');
      (q.versions || []).forEach(v => { const f = $('finVers').querySelector(`li[data-lang="${v.lang}"] .fit`); if (f) f.textContent = v.fit.text; });
      $('finGo').disabled = (!text && !music) || q.fit?.level === 'warn' || (q.versions || []).some(v => v.fit.level === 'warn');
      $('finQ').textContent = `~${Math.round(q.credits)} cr for the ${[text && 'voice', music && 'music'].filter(Boolean).join(' and ') || 'sound'}; mixing, level and captions are free.`;
    } catch (x) { $('finQ').textContent = x.message; }
  }, 350);
}
function renderFinOut() {
  const fin = S.fin.finished;
  const line = c => `<li class="n-${c.level === 'warn' ? 'warn' : c.level === 'ok' ? 'ok' : 'check'}"><b>${esc(LK_LEVEL[c.level] || 'Note')}</b>${esc(c.text)}</li>`;
  $('finOut').innerHTML = !fin ? '' : fin.status === 'running' ? '<em>Making the voice and music, then mixing…</em>'
    : fin.status === 'failed' ? `<p class="err">${esc(fin.error || 'Failed')}</p>`
    : `<p class="inline gap"><a class="btn" href="${esc(fin.url)}" target="_blank" rel="noopener">Watch the finished video</a>${fin.srt ? `<a class="linkbtn" href="${esc(fin.srt)}" download>Captions (SRT)</a>` : ''}</p>
       ${shapeLinks(fin.shapes)}<ul class="notes">${(fin.checks || []).map(line).join('')}</ul>`
       + (fin.versions || []).map(v => `<p class="inline gap"><b>${esc(LANG_L[v.lang] || v.lang)}</b><a class="btn ghost" href="${esc(v.url)}" target="_blank" rel="noopener">Watch</a>${v.srt ? `<a class="linkbtn" href="${esc(v.srt)}" download>SRT</a>` : ''}${shapeLinks(v.shapes, true)}</p>`).join('');
  clearTimeout(finTimer);
  if (fin?.status === 'running' && $('finDlg').open !== false) finTimer = setTimeout(async () => { try { S.fin = await api(`/api/jobs/${S.fin.job}/finish`); renderFinOut(); } catch {} }, 3000);
}
$('finScript').addEventListener('input', finFit); $('finMusic').onchange = finFit;
$('finVers').addEventListener('input', finFit);
$('finVers').addEventListener('click', e => { if (e.target.closest('.sb-rmv')) { e.target.closest('li').remove(); finFit(); } });
$('finAddV').onclick = () => {
  const lang = $('finAddLang').value; if ($('finVers').querySelector(`li[data-lang="${lang}"]`)) return;
  const li = document.createElement('li'); li.dataset.lang = lang;
  li.innerHTML = `<b>${esc(LANG_L[lang] || lang)}</b><textarea rows="2" maxlength="2000" placeholder="What the voice says in this language"></textarea><span class="fit sub"></span><button type="button" class="linkbtn sb-rmv">Remove</button>`;
  $('finVers').appendChild(li); finFit();
};
$('finTrans').onclick = async () => {
  const text = $('finScript').value.trim(); const langs = [...$('finVers').querySelectorAll('li')].map(li => li.dataset.lang);
  if (!text || !langs.length) { $('finErr').textContent = 'Add the languages first.'; $('finErr').hidden = false; return; }
  if (!confirm(`Translate the script into ${langs.map(l => LANG_L[l]).join(', ')} with Claude for about $0.02?`)) return;
  try { const r = await post('/api/voice/translate', { text, langs, seconds: S.finQ?.seconds || 15 });
    for (const v of r.versions) { const t = $('finVers').querySelector(`li[data-lang="${v.lang}"] textarea`); if (t) t.value = v.script; } finFit();
  } catch (x) { $('finErr').textContent = x.message; $('finErr').hidden = false; }
};
$('finGo').onclick = async () => {
  const q = S.finQ;
  if (!confirm(`Make the voice${$('finMusic').checked ? ' and music' : ''} for about ${Math.round(q?.credits || 0)} credits, then mix, level and caption the film?`)) return;
  $('finErr').hidden = true;
  const orig = $('finOrig').value;
  try {
    S.fin = await post(`/api/jobs/${S.fin.job}/finish`, { script: $('finScript').value.trim(), voice: $('finVoice').value, music: $('finMusic').checked,
      captions: $('finCaps').checked, versions: finVersions(), shapes: [...document.querySelectorAll('.fin-shapes input:checked')].map(x => x.value),
      original: orig === '' ? null : Number(orig) });
    renderFinOut();
  } catch (x) { $('finErr').textContent = x.message; $('finErr').hidden = false; }
};
$('finDlg').addEventListener('close', () => clearTimeout(finTimer));
window.studio = { $, esc, api, post, uploadFile, S, openAds, openApproval };
// the 3D screen's saved angle goes to New images as a reference
window.studioUseRef = a => { setMode('image_gen'); addRefAsset(a); };
// the 3D screen's "make a background": New images with a starting prompt; the person finishes it and sees the price there
window.studioBackgroundPrompt = text => { setMode('image_gen'); $('imgPrompt').value = text; $('imgPrompt').focus(); };   // for canvas.js

/* ---------- start here: three steps for someone new, ticked off as they are done ---------- */
async function openStart() {
  if (!$('startDlg').open) $('startDlg').showModal();
  const done = { kit: false, run: false, signoff: false };
  try {
    const b = S.cfg?.brand || {};
    done.kit = !!(b.logo || (b.name && b.name !== 'Aurum'));
    const runs = await api('/api/runs');
    done.run = runs.some(r => r.status === 'done');
    done.signoff = runs.some(r => r.approval && r.approval.stage && r.approval.stage !== 'draft');
  } catch {}
  for (const li of $('startSteps').children) li.classList.toggle('done', !!done[li.dataset.step]);
}
$('startBtn').onclick = openStart;
$('startDlg').addEventListener('click', e => {
  const g = e.target.closest('[data-go]')?.dataset.go; if (!g) return;
  $('startDlg').close();
  if (g === 'kit') $('kitBtn').click();
  else if (g === 'setup') $('setupBtn').click();
  else if (g === 'templates' || g === 'runs') { setMode('templates'); if (g === 'runs') document.getElementById('runsTitle')?.scrollIntoView({ block: 'start' }); }
  else if (g === 'timeline') setMode('timeline');
});
// opens by itself once, on a first visit to this computer, after the settings have loaded (so step 1 can tick)
(async () => {
  let seen = null; try { seen = localStorage.getItem('aurum.start'); } catch {}
  if (seen) return;
  for (let i = 0; i < 50 && !S.cfg; i++) await new Promise(r => setTimeout(r, 100));
  try { localStorage.setItem('aurum.start', 'seen'); } catch {}
  openStart();
})();

/* ---------- setup check: what this computer has, and what to do about what's missing ---------- */
$('setupBtn').onclick = async () => {
  $('setupList').innerHTML = `<li class="sub">${esc(tr('Checking…'))}</li>`; $('setupSum').textContent = '';
  if (!$('setupDlg').open) $('setupDlg').showModal();
  try {
    const r = await api('/api/setup-check');
    $('setupList').innerHTML = r.items.map(i => `<li class="${i.ok ? 'ok' : i.need === 'needed' ? 'bad' : 'opt'}"><b>${i.ok ? '✓' : i.need === 'needed' ? '!' : '–'}</b><div><span>${esc(tr(i.label))}</span> <small>${esc(tr(i.need === 'needed' ? 'needed' : i.need === 'team' ? 'for a team' : 'optional'))}</small><br><small>${esc(tr(i.what))}</small>${i.ok ? '' : `<br><code>${esc(i.fix)}</code>`}</div></li>`).join('');
    $('setupSum').textContent = tr(!r.ready ? 'Something needed is missing: see the lines marked !.' : r.team_ready === false ? 'Ready for a demo on this computer. For a team, turn sign-in on.' : 'Ready: everything needed is here.');
  } catch (x) { $('setupList').innerHTML = `<li class="bad">${esc(x.message)}</li>`; }
};
}
