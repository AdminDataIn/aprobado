// Standalone synthetic browser regression. No Django, camera, identity or external network.
const {test, before, after} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {execFileSync} = require('node:child_process');
const {chromium, webkit} = require('playwright');
const drawDocument = require('./document_fixture.cjs');
const root = path.resolve(__dirname, '../../..');
const qualityPath = path.join(root, 'static/js/captura_quality.js');
let browser, context, page, baselineSource;
before(async () => {
  if (process.env.CAPTURE_QUALITY_BASELINE_REF) baselineSource = execFileSync('git',
    ['show', `${process.env.CAPTURE_QUALITY_BASELINE_REF}:static/js/captura_quality.js`], {cwd: root, encoding: 'utf8'});
  browser = process.env.CAPTURE_ENGINE === 'webkit' ? await webkit.launch({headless: true})
    : await chromium.launch({channel: process.env.CAPTURE_BROWSER_CHANNEL || 'msedge', headless: true});
  context = await browser.newContext({viewport: {width: 390, height: 844}, isMobile: true, hasTouch: true});
  await context.route(/^https?:\/\//, route => route.abort());
  page = await context.newPage();
  await page.addScriptTag({path: path.join(root, 'static/js/vendor/jsfeat-0.0.8.min.js')});
  await page.addScriptTag({content: `window.drawDocumentFixture = ${drawDocument.toString()};`});
});
after(async () => { if (browser) await browser.close(); });
async function analyze(scene, {baseline = false, diagnostics = true, exif = false, ...geometry} = {}) {
  const source = baseline ? baselineSource : fs.readFileSync(qualityPath, 'utf8');
  await page.addScriptTag({content: source});
  return page.evaluate(async ({scene, diagnostics, geometry, exif}) => {
    const canvas = document.createElement('canvas'); canvas.width = 1080; canvas.height = 1920;
    window.drawDocumentFixture(canvas, scene);
    let photo = await new Promise(resolve => canvas.toBlob(resolve, 'image/jpeg', .95));
    if (exif) {
      // Minimal synthetic EXIF orientation 6 (90 degrees clockwise), no camera metadata.
      const app1 = new Uint8Array([255,225,0,34,69,120,105,102,0,0,73,73,42,0,8,0,0,0,
        1,0,18,1,3,0,1,0,0,0,6,0,0,0,0,0,0,0]);
      const bytes = new Uint8Array(await photo.arrayBuffer());
      photo = new Blob([bytes.slice(0,2), app1, bytes.slice(2)], {type: 'image/jpeg'});
    }
    const result = await DocumentCaptureQuality.analyze(photo, {aspect: 1080 / 1920, diagnostics, ...geometry});
    canvas.width = canvas.height = 0;
    return result;
  }, {scene, diagnostics, geometry, exif});
}
const matrix = [
  ['sharp', null], ['white-card', null], ['dark-background', null], ['dim', null],
  ['low-contrast', null], ['rotated', null], ['worn', null], ['alternative', null],
  ['blur', 'blur'], ['dark', 'dark'], ['bright', 'bright'], ['wall', 'missing'],
  ['keyboard', 'missing'], ['blank', 'missing'], ['textureless', 'missing'],
  ['small', 'small'], ['outside', 'missing'], ['offcenter', 'framing'],
  ['cut-left', 'missing'], ['cut-right', 'missing'], ['cut-top', 'missing'], ['cut-bottom', 'missing'],
  ['low-contrast-blank', 'missing'], ['low-contrast-blur', 'blur'],
  ['rotated-blank', 'missing'], ['rotated-blur', 'blur'], ['rotated-small', 'small'],
  ['texture-overload', 'missing'],
];
for (const [scene, reason] of matrix) test('synthetic quality: ' + scene, async t => {
  const old = baselineSource ? await analyze(scene, {baseline: true}) : null;
  const result = await analyze(scene);
  t.diagnostic(JSON.stringify({scene, before: old?.decision, beforeReasons: old?.reasons,
    after: result.decision, afterReasons: result.reasons, detail: result.rejectionCode,
    candidates: result.diagnostics?.candidates, detection: result.diagnostics?.detection}));
  assert.equal(result.decision, reason ? 'reject' : 'pass');
  if (old && ['low-contrast', 'rotated', 'alternative'].includes(scene)) assert.equal(old.decision, 'reject');
  if (reason) {
    // A blurred vertical document can also lose its contour in the downsampling.
    assert.ok((scene === 'rotated-blur' ? ['blur', 'missing'] : [reason]).includes(result.reasons[0]));
    if (old) assert.equal(old.decision, 'reject', 'negative control must remain rejected');
  }
});
for (const [scene, detail] of [['wall', 'missing_no_contour'], ['blank', 'missing_low_contrast'], ['textureless', 'missing_texture']])
  test('missing remains compatible with subcode: ' + detail, async () => {
    const result = await analyze(scene);
    assert.deepEqual(result.reasons, ['missing']); assert.equal(result.rejectionCode, detail);
    assert.equal(result.diagnostics.rejectionCode, detail);
  });
test('detailed metrics are opt-in and never persisted or transmitted', async () => {
  let requests = 0, logs = 0;
  const onRequest = request => { if (/^https?:\/\//.test(request.url())) requests++; };
  const onLog = () => logs++;
  page.on('request', onRequest); page.on('console', onLog);
  try {
    const normal = await analyze('sharp', {diagnostics: false});
    assert.equal('diagnostics' in normal, false);
    assert.equal('diagnostics' in await analyze('sharp', {diagnostics: 'true'}), false);
    const debug = await analyze('sharp');
    assert.deepEqual(Object.keys(debug.diagnostics).sort(), ['candidates', 'capture', 'detection',
      'documentOrientation', 'frame', 'height', 'interior', 'occupancy', 'offsetX', 'offsetY',
      'orientation', 'rejectionCode', 'width'].sort());
    assert.ok(debug.diagnostics.interior.contrast >= 9);
    assert.ok(debug.diagnostics.interior.blur >= 24);
    assert.ok(debug.diagnostics.occupancy >= .3);
    assert.ok(Math.abs(debug.diagnostics.offsetX) < .16);
    assert.equal(debug.diagnostics.width, 360); assert.equal(debug.diagnostics.height, 640);
    assert.equal(requests, 0); assert.equal(logs, 0);
    assert.equal(await page.evaluate(() => document.querySelectorAll('img,canvas').length), 0);
  } finally { page.off('request', onRequest); page.off('console', onLog); }
});
test('native aspect mismatch uses fallback without inventing preview coordinates', async () => {
  const result = await analyze('sharp', {aspect: 1.6, expected: {x: 0, y: 0, w: .1, h: .1}});
  assert.equal(result.decision, 'pass'); assert.equal(result.diagnostics.capture.frameMapping, 'fallback');
});
test('matching preview aspect preserves normalized frame mapping', async () => {
  const result = await analyze('sharp', {expected: {x: .05, y: .3402, w: .9, h: .3196}});
  assert.equal(result.decision, 'pass'); assert.equal(result.diagnostics.capture.frameMapping, 'preview');
});
test('browser EXIF orientation is decoded once, not double-rotated', async () => {
  const result = await analyze('sharp', {exif: true});
  assert.equal(result.decision, 'pass');
  assert.equal(result.diagnostics.capture.width, 1920); assert.equal(result.diagnostics.capture.height, 1080);
  assert.equal(result.diagnostics.documentOrientation, 'portrait');
});

test('crop source keeps padding and rejects real ambiguity and glare', async () => {
  const cropPage = await context.newPage();
  const cases = {};
  try {
    await cropPage.addScriptTag({path: path.join(root, 'static/js/vendor/jsfeat-0.0.8.min.js')});
    await cropPage.addScriptTag({path: qualityPath});
    await cropPage.addScriptTag({content: `window.drawDocumentFixture = ${drawDocument.toString()};`});
    for (const scene of ['sharp', 'rotated', 'ambiguous', 'glare', 'cut-top']) {
      cases[scene] = await cropPage.evaluate(async scene => {
        const canvas = document.createElement('canvas'); canvas.width = 1080; canvas.height = 1920;
        try {
          window.drawDocumentFixture(canvas, scene);
          return await DocumentCaptureQuality.analyzeSource(canvas, canvas.width, canvas.height);
        } finally { canvas.width = canvas.height = 0; }
      }, scene);
    }
  } finally { await cropPage.close(); }
  assert.equal(cases.sharp.decision, 'pass');
  assert.equal(cases.rotated.decision, 'pass', cases.rotated.rejectionCode);
  for (const orientation of [cases.sharp, cases.rotated]) {
    assert.ok(orientation.region.w > orientation.document.w && orientation.region.h > orientation.document.h);
    assert.ok(orientation.region.x + orientation.region.w < 1 && orientation.region.y + orientation.region.h < 1);
  }
  assert.equal(cases.ambiguous.rejectionCode, 'ambiguous');
  assert.equal(cases.glare.decision, 'reject');
  assert.ok(['bright', 'missing_low_contrast', 'missing_no_contour'].includes(cases.glare.rejectionCode));
  assert.equal(cases['cut-top'].decision, 'reject');
});

test('recuadro interno no es el documento: recupera un contorno completo o rechaza', async t => {
  async function evaluate(source, scene, width = 1920, height = 1080, guidedRecovery = true) {
    await page.addScriptTag({content: source});
    return page.evaluate(async ({scene, width, height, guidedRecovery}) => {
      const canvas = document.createElement('canvas');
      canvas.width = width; canvas.height = height;
      window.drawDocumentFixture(canvas, scene);
      const ratio = 85.60 / 53.98;
      const w = Math.min(width * .90, height * .72 * ratio), h = w / ratio;
      try {
        return await DocumentCaptureQuality.analyzeSource(canvas, width, height, {diagnostics: true, guidedRecovery,
          expected: {x: (width - w) / (2 * width), y: (height - h) / (2 * height), w: w / width, h: h / height}});
      } finally { canvas.width = canvas.height = 0; }
    }, {scene, width, height, guidedRecovery});
  }
  const source = fs.readFileSync(qualityPath, 'utf8');
  if (baselineSource) {
    const baseline = await evaluate(baselineSource, 'inner-card');
    const failures = process.env.CAPTURE_ENGINE === 'webkit' ? ['small', 'missing_no_contour'] : ['small'];
    assert.ok(failures.includes(baseline.rejectionCode), baseline.rejectionCode);
    if (baseline.rejectionCode === 'small') assert.ok(baseline.diagnostics.occupancy < .30);
    t.diagnostic(`base: ${baseline.rejectionCode}; occupancy ${baseline.diagnostics.occupancy ?? 'no contour'}`);
  }
  const cachedController = await evaluate(source, 'inner-card', 1920, 1080, false);
  assert.equal(cachedController.decision, 'reject');
  assert.equal('region' in cachedController, false);
  const recovered = await evaluate(source, 'inner-card');
  assert.equal(recovered.decision, 'review');
  assert.deepEqual(recovered.reasons, ['guided']);
  assert.ok(recovered.diagnostics.occupancy > .80);
  assert.ok(recovered.document.w * 1920 > 1100 && recovered.document.h * 1080 > 690);
  assert.ok(recovered.region.w > recovered.document.w && recovered.region.w < .70);
  assert.ok(recovered.region.x > .15 && recovered.region.x + recovered.region.w < .85);
  t.diagnostic(`candidate: verified guide contour; occupancy ${Math.round(recovered.diagnostics.occupancy * 100)}%`);
  for (const scene of ['inner-only', 'inner-clipped', 'small', 'cut-top', 'glare', 'empty-video']) {
    const negative = await evaluate(source, scene);
    assert.equal(negative.decision, 'reject', scene);
    assert.equal('region' in negative, false, scene);
    if (scene === 'empty-video') assert.equal(negative.rejectionCode, 'empty');
  }
  for (const [w, h] of [[720, 1280], [1280, 720]]) {
    const normal = await evaluate(source, 'sharp', w, h);
    assert.equal(normal.decision, 'pass');
  }
});
