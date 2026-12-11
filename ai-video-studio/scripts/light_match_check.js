/* Drives the 3D screen in headless Chromium to compare a placed product before and after "Match the light".
   Free: the studio must run offline. Saves composites and run.json in <outdir>; scripts/light_match_measure.py reads them.

   node scripts/light_match_check.js http://localhost:8771 /tmp/out '[{"name":"wood","bg":"as_...","x":0.55,"y":0.66,"size":0.26}]'

   Each scene: the demo mug at three-quarter right, saved, placed at (x, y), camera height matched, then BEFORE
   composites (colour off and subtle), then Match the light (Auto, or the first preset when the reading is unclear)
   and AFTER composites (off and subtle; with the faint and strong reflection when the surface looks polished).
   Any request to another origin is logged: there must be none. */
const { chromium } = require('playwright');
const fs = require('fs');
(async () => {
  const [origin, out, scenesJson] = process.argv.slice(2);
  const scenes = JSON.parse(scenesJson);
  fs.mkdirSync(out, { recursive: true });
  const b = await chromium.launch({ args: ['--use-gl=angle', '--use-angle=swiftshader', '--enable-unsafe-swiftshader'] });
  const p = await b.newPage({ viewport: { width: 1400, height: 1000 } });
  const foreign = [], errors = [], lightsets = [];
  p.on('request', r => { if (!r.url().startsWith(origin) && !r.url().startsWith('data:') && !r.url().startsWith('blob:')) foreign.push(r.url()); });
  p.on('pageerror', e => errors.push(String(e)));
  p.on('response', async r => { if (/\/lightset$/.test(r.url())) { try { lightsets.push(await r.json()); } catch {} } });
  await p.goto(origin + '/'); await p.waitForTimeout(2500);
  await p.evaluate(() => document.querySelectorAll('dialog[open]').forEach(d => d.close()));
  await p.click('button[data-mode="model3d"]'); await p.waitForTimeout(800);
  await p.click('#m3Demo'); await p.waitForSelector('#m3Stage:not([hidden])'); await p.waitForTimeout(2500);
  await p.click('#m3Angles button[data-a="2"]'); await p.waitForTimeout(1500);
  await p.click('#m3Snap'); await p.waitForSelector('#m3Out button[data-place]', { timeout: 60000 });
  const firstStill = await p.$eval('#m3Out button[data-place]', e => e.dataset.place);
  const run = { scenes: [], foreign, errors };
  const save = async (label) => {
    const n = await p.$$eval('#m3Out img', x => x.length);
    await p.click('#m3PlaceSave');
    await p.waitForFunction(n => document.querySelectorAll('#m3Out img').length > n, n, { timeout: 60000 });
    await p.waitForTimeout(300);
    const url = await p.$eval('#m3Out img', i => i.getAttribute('src'));
    const buf = await (await p.request.get(origin + url)).body();
    fs.writeFileSync(`${out}/${label}.jpg`, buf);
    return url;
  };
  const settle = () => p.waitForTimeout(1500);
  for (const s of scenes) {
    await p.evaluate(id => window.m3Place(id), firstStill);
    await p.waitForFunction(() => document.getElementById('m3PlaceImg').src.startsWith('data:'), null, { timeout: 30000 });
    await p.click(`#m3Bgs button[data-bg="${s.bg}"]`); await settle();
    await p.$eval('#m3Size', (e, v) => { e.value = v; e.dispatchEvent(new Event('input')); }, String(s.size));
    const r = await p.$eval('#m3PlaceImg', e => { const q = e.getBoundingClientRect(); return [q.x, q.y, q.width, q.height]; });
    await p.mouse.click(r[0] + r[2] * s.x, r[1] + r[3] * s.y); await settle();
    if (await p.isVisible('#m3CamMatch')) {
      await p.click('#m3CamMatch');
      await p.waitForFunction(() => /matches|맞습니다/.test(document.getElementById('m3CamText').textContent), null, { timeout: 60000 });
      await settle();
    }
    const rec = { ...s, camera: await p.textContent('#m3CamText') };
    await p.waitForSelector('#m3LightLine:not([hidden])', { timeout: 20000 });
    rec.light = await p.textContent('#m3LightText');
    rec.gloss = await p.isVisible('#m3ReflHint');
    for (const c of ['off', 'subtle']) { await p.selectOption('#m3Light', c); await settle(); rec[`before_${c}`] = await save(`${s.name}_before_${c}`); }
    const before = lightsets.length;
    await p.click('#m3LightMatch');
    for (let k = 0; k < 240 && lightsets.length === before; k++) await p.waitForTimeout(500);   // the light set's reply
    await p.waitForFunction(() => !document.getElementById('m3View').classList.contains('m3-capture'), null, { timeout: 60000 });
    await settle();
    rec.msg = await p.textContent('#m3PlaceMsg');
    rec.lightset = lightsets[lightsets.length - 1] || null;
    for (const c of ['off', 'subtle']) { await p.selectOption('#m3Light', c); await settle(); rec[`after_${c}`] = await save(`${s.name}_after_${c}`); }
    if (s.reflect) {
      await p.selectOption('#m3Light', 'off');
      for (const v of ['faint', 'clear']) { await p.selectOption('#m3Refl', v); await settle(); rec[`after_refl_${v}`] = await save(`${s.name}_after_refl_${v}`); }
      await p.selectOption('#m3Refl', 'none'); await settle();
    }
    run.scenes.push(rec);
  }
  fs.writeFileSync(`${out}/run.json`, JSON.stringify(run, null, 1));
  console.log(JSON.stringify({ scenes: run.scenes.map(s => ({ name: s.name, light: s.light, msg: s.msg, lightset: s.lightset?.lightset })), foreign, errors }, null, 1));
  await b.close();
})();
