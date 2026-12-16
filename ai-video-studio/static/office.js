/* Office plan: anyone can draw one. Big − / + buttons and "add" buttons, the plan redrawn as you go, and the drawing
   itself edited by hand: drag a room or a group of desks, tap a desk to write a name, tap a room to rename it.
   What is typed stays in this browser (and in a plan file the person saves); the server only lays out and draws. */
{
const { $, esc, post } = window.studio;
const t = s => window.studioLang?.t ? window.studioLang.t(s) : s;
const lang = () => window.studioLang?.get?.() || 'en';
const KEY = 'aurum-office-plan';
const ROOM_KINDS = { meeting: 'Meeting room', phone: 'Phone booth', kitchen: 'Kitchen', reception: 'Reception', storage: 'Storage', lounge: 'Lounge' };
const fresh = () => ({ area: 30, unit: 'py', w: '', d: '', door: 'center', desk: '1400', title: '',
  teams: [{ name: '', headcount: 6, people: [] }], rooms: [{ kind: 'meeting', seats: 6, count: 1 }],
  moves: {}, names: {}, labels: {} });
let OP;
try { OP = { ...fresh(), ...JSON.parse(localStorage.getItem(KEY) || 'null') }; } catch { OP = fresh(); }
let plan = null, timer = null, seq = 0, started = false;
// a team left unnamed is called by its number in the screen's language ("팀 2"), so a default never sits in English
const teamName = i => `${t('Team')} ${i + 1}`;
const keep = () => { try { localStorage.setItem(KEY, JSON.stringify(OP)); } catch {} };
const err = m => { $('opErr').textContent = m || ''; $('opErr').hidden = !m; };

/* ---------- the four steps ---------- */
function stepper(value, min, max, label, onChange, step = 1) {
  const box = document.createElement('div'); box.className = 'op-step'; box.setAttribute('role', 'group');
  box.innerHTML = `<button type="button" class="op-btn" aria-label="${esc(t('Fewer'))}">−</button><input type="number" min="${min}" max="${max}" step="${step}" inputmode="numeric" value="${value}" aria-label="${esc(label)}"><button type="button" class="op-btn" aria-label="${esc(t('More'))}">+</button>`;
  const [minus, input, plus] = box.children;
  const set = v => { v = Math.max(min, Math.min(max, Math.round(Number(v) || 0))); input.value = v; onChange(v); };
  minus.onclick = () => set(Number(input.value) - step); plus.onclick = () => set(Number(input.value) + step);
  input.onchange = () => set(input.value);
  return box;
}
function renderTeams() {
  const box = $('opTeams'); box.innerHTML = '';
  OP.teams.forEach((tm, i) => {
    const row = document.createElement('div'); row.className = 'op-row';
    row.innerHTML = `<input class="op-name" maxlength="40" aria-label="${esc(t('Team name'))}" placeholder="${esc(teamName(i))}" value="${esc(tm.name)}"><span class="op-slot"></span><span class="op-unit">people</span>
      <button type="button" class="linkbtn op-who">${tm.people.length ? 'Names' + ` (${tm.people.length})` : 'Write names'}</button><button type="button" class="op-x" aria-label="${esc(t('Remove'))}">×</button>`;
    row.querySelector('.op-slot').replaceWith(stepper(tm.headcount, 1, 300, t('People'), v => { tm.headcount = v; changed(); }));
    row.querySelector('.op-name').oninput = e => { tm.name = e.target.value; changed(); };
    row.querySelector('.op-x').onclick = () => { OP.teams.splice(i, 1); renderTeams(); changed(); };
    row.querySelector('.op-who').onclick = () => {
      let ta = row.querySelector('textarea');
      if (ta) { ta.remove(); return; }
      ta = document.createElement('textarea'); ta.rows = 4; ta.placeholder = t('One name per line'); ta.value = tm.people.join('\n');
      ta.setAttribute('aria-label', t('Names, one per line'));
      ta.oninput = () => { tm.people = ta.value.split('\n').map(s => s.trim()).filter(Boolean); if (tm.people.length > tm.headcount) { tm.headcount = tm.people.length; row.querySelector('.op-step input').value = tm.headcount; } changed(); };
      row.appendChild(ta); ta.focus();
    };
    box.appendChild(row);
  });
}
function renderRooms() {
  const box = $('opRooms'); box.innerHTML = '';
  OP.rooms.forEach((rm, i) => {
    const row = document.createElement('div'); row.className = 'op-row';
    row.innerHTML = `<span class="op-kind">${esc(ROOM_KINDS[rm.kind] || 'Room')}</span>${rm.kind === 'meeting' ? '<span class="op-seats"></span><span class="op-unit">seats</span>' : ''}<span class="op-count"></span><span class="op-unit">rooms</span><button type="button" class="op-x" aria-label="${esc(t('Remove'))}">×</button>`;
    if (rm.kind === 'meeting') row.querySelector('.op-seats').replaceWith(stepper(rm.seats, 2, 30, t('Seats'), v => { rm.seats = v; changed(); }));
    row.querySelector('.op-count').replaceWith(stepper(rm.count, 1, 20, t('How many'), v => { rm.count = v; changed(); }));
    row.querySelector('.op-x').onclick = () => { OP.rooms.splice(i, 1); renderRooms(); changed(); };
    box.appendChild(row);
  });
}
function radio(id, value) { for (const b of $(id).querySelectorAll('[data-v]')) b.setAttribute('aria-checked', b.dataset.v === value); }
function renderAll() {
  $('opArea').value = OP.area; radio('opUnit', OP.unit); radio('opDoor', OP.door);
  $('opW').value = OP.w; $('opD').value = OP.d; $('opTitle').value = OP.title; $('opDesk').value = OP.desk;
  renderTeams(); renderRooms();
}

/* ---------- drawing ---------- */
function changed(now = false) { keep(); clearTimeout(timer); timer = setTimeout(draw, now ? 0 : 300); }
async function draw() {
  const mine = ++seq;
  const sized = Number(OP.w) > 0 && Number(OP.d) > 0;
  const body = { area: sized ? null : Number(OP.area) || null, unit: OP.unit, width: sized ? Number(OP.w) : null, depth: sized ? Number(OP.d) : null,
    teams: OP.teams.map((x, i) => ({ name: x.name.trim() || teamName(i), headcount: x.headcount, people: x.people })), rooms: OP.rooms,
    desk: OP.desk, entrance: OP.door, lang: lang(), title: OP.title, moves: OP.moves, names: OP.names, labels: OP.labels };
  try {
    const r = await post('/api/office-plan', body);
    if (mine !== seq) return;                         // a newer change is already on its way
    err(''); plan = r.plan;
    $('opPlan').innerHTML = r.svg;
    const s = plan.summary;
    $('opSize').innerHTML = `<span>${plan.width} × ${plan.depth} m</span> · <span>${s.area_m2} m²</span> · <span>${s.area_py}</span> <span>pyeong</span>`;
    $('opNotes').innerHTML = plan.notes.map(n => `<li class="${n.level === 'warn' ? 'w' : 'ok'}">${esc(n.text)}</li>`).join('');
  } catch (e) { if (mine === seq) err(e.message); }
}

/* ---------- editing the drawing: drag to move, tap to name ---------- */
function svgScale(svg) { const vb = svg.viewBox.baseVal, r = svg.getBoundingClientRect(); return vb.width / r.width; }
function findItem(id) { return plan && [...plan.rooms, ...plan.pods].find(x => x.id === id); }
let drag = null;
$('opPlan').addEventListener('pointerdown', e => {
  const svg = $('opPlan').querySelector('svg'); if (!svg) return;
  const g = e.target.closest('.op-item');
  drag = { x: e.clientX, y: e.clientY, g, target: e.target, svg, moved: false, id: g?.dataset.id };
  if (g) { g.setPointerCapture?.(e.pointerId); }
});
$('opPlan').addEventListener('pointermove', e => {
  if (!drag || !drag.g) return;
  const dx = e.clientX - drag.x, dy = e.clientY - drag.y;
  if (!drag.moved && Math.hypot(dx, dy) < 5) return;
  drag.moved = true; drag.g.classList.add('dragging');
  const k = svgScale(drag.svg);
  drag.g.setAttribute('transform', `translate(${dx * k} ${dy * k})`);
  e.preventDefault();
});
$('opPlan').addEventListener('pointerup', e => {
  const d = drag; drag = null; if (!d) return;
  if (d.moved && d.g) {
    const px = Number(d.svg.dataset.px), k = svgScale(d.svg), it = findItem(d.id);
    if (it && px) {
      OP.moves[d.id] = [+(it.x + (e.clientX - d.x) * k / px).toFixed(1), +(it.y + (e.clientY - d.y) * k / px).toFixed(1)];
      changed(true);
    }
    return;
  }
  const desk = d.target.closest('[data-desk]');
  if (desk) {
    const id = desk.dataset.desk, cur = plan?.pods.flatMap(p => p.desks).find(x => x.id === id);
    const v = window.prompt(t('Who sits here? (leave empty to clear)'), cur?.person || '');
    if (v === null) return;
    OP.names[id] = v.trim(); changed(true); return;
  }
  if (d.id && d.id.startsWith('r')) {
    const rm = findItem(d.id);
    const v = window.prompt(t('Name of this room'), rm?.name || '');
    if (v === null || !v.trim()) return;
    OP.labels[d.id] = v.trim(); changed(true);
  }
});
$('opPlan').addEventListener('pointercancel', () => { if (drag?.g) drag.g.removeAttribute('transform'); drag = null; });

/* ---------- the controls ---------- */
for (const b of document.querySelectorAll('[data-op-area]')) b.onclick = () => {
  const step = OP.unit === 'py' ? 1 : 5;
  OP.area = Math.max(3, Math.round((Number($('opArea').value) || 0) + step * Number(b.dataset.opArea))); $('opArea').value = OP.area; changed();
};
$('opArea').onchange = () => { OP.area = Math.max(3, Number($('opArea').value) || 3); $('opArea').value = OP.area; changed(); };
$('opUnit').onclick = e => {
  const b = e.target.closest('[data-v]'); if (!b || b.dataset.v === OP.unit) return;
  OP.area = b.dataset.v === 'm2' ? Math.round(OP.area * 3.305785) : Math.round(OP.area / 3.305785);
  OP.unit = b.dataset.v; $('opArea').value = OP.area; radio('opUnit', OP.unit); changed();
};
$('opDoor').onclick = e => { const b = e.target.closest('[data-v]'); if (!b) return; OP.door = b.dataset.v; radio('opDoor', OP.door); changed(); };
$('opW').oninput = () => { OP.w = $('opW').value; changed(); };
$('opD').oninput = () => { OP.d = $('opD').value; changed(); };
$('opTitle').oninput = () => { OP.title = $('opTitle').value; changed(); };
$('opDesk').onchange = () => { OP.desk = $('opDesk').value; changed(); };
$('opAddTeam').onclick = () => { OP.teams.push({ name: '', headcount: 4, people: [] }); renderTeams(); changed(); };
$('opAddRoom').onclick = e => {
  const b = e.target.closest('[data-kind]'); if (!b) return;
  const same = b.dataset.kind !== 'meeting' && OP.rooms.find(r => r.kind === b.dataset.kind);
  if (same) same.count = Math.min(20, same.count + 1); else OP.rooms.push({ kind: b.dataset.kind, seats: 6, count: 1 });
  renderRooms(); changed();
};
$('opReset').onclick = () => { if (!confirm(t('Start again with an empty plan? What you typed here is cleared.'))) return; OP = fresh(); renderAll(); changed(true); };

/* ---------- saving ---------- */
const save = (blob, name) => { const a = document.createElement('a'); a.href = URL.createObjectURL(blob); a.download = name; a.click(); setTimeout(() => URL.revokeObjectURL(a.href), 4000); };
const fileName = ext => (OP.title.trim().replace(/[\\/:*?"<>|]+/g, '') || 'office-plan') + '.' + ext;
$('opSvg').onclick = () => { const s = $('opPlan').innerHTML; if (s) save(new Blob([s], { type: 'image/svg+xml' }), fileName('svg')); };
$('opPng').onclick = () => {
  const svg = $('opPlan').querySelector('svg'); if (!svg) return;
  const w = svg.viewBox.baseVal.width, h = svg.viewBox.baseVal.height, img = new Image();
  img.onload = () => {
    const c = document.createElement('canvas'); c.width = w * 2; c.height = h * 2;
    const g = c.getContext('2d'); g.fillStyle = '#fff'; g.fillRect(0, 0, c.width, c.height); g.drawImage(img, 0, 0, c.width, c.height);
    c.toBlob(b => b && save(b, fileName('png')), 'image/png');
  };
  img.src = 'data:image/svg+xml;charset=utf-8,' + encodeURIComponent(svg.outerHTML);
};
$('opPrint').onclick = () => window.print();
$('opSave').onclick = () => save(new Blob([JSON.stringify({ aurum_office_plan: 1, ...OP }, null, 1)], { type: 'application/json' }), fileName('json'));
$('opOpen').onchange = async e => {
  const f = e.target.files[0]; e.target.value = ''; if (!f) return;
  try {
    const j = JSON.parse(await f.text());
    if (!j.aurum_office_plan) throw new Error();
    delete j.aurum_office_plan; OP = { ...fresh(), ...j }; renderAll(); changed(true);
  } catch { err(t("That file isn't an office plan saved here.")); }
};
// a new language: the plan's words follow it
document.addEventListener('click', e => { if (started && e.target.closest('[data-lang-set]')) setTimeout(() => { renderTeams(); changed(true); }, 50); });

window.opOpen = () => { if (!started) { started = true; renderAll(); } changed(true); };
}
