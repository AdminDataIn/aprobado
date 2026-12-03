const { chromium } = require('playwright');
const { existsSync, readFileSync } = require('node:fs');
const assert = require('node:assert/strict');

(async () => {
  const browser = await chromium.launch({ channel: existsSync(chromium.executablePath()) ? 'chromium' : 'msedge' });
  try {
    const [html, estado, consentimiento] = process.argv.slice(2);
    const origen = 'http://127.0.0.1/mi-credito/';
    const page = await browser.newPage({ viewport: { width: 390, height: 844 } });
    await page.route('**/*', route => route.request().url() === origen
      ? route.fulfill({ contentType: 'text/html; charset=utf-8', body: readFileSync(html) })
      : route.abort());
    await page.goto(origen, { waitUntil: 'domcontentloaded' });
    await page.getByRole('heading', { name: estado, exact: true }).waitFor();
    const form = page.getByRole('button', { name: 'Autorizar firma de ensayo' });
    assert.equal(await form.count(), Number(consentimiento));
    if (consentimiento === '1') {
      const check = page.getByRole('checkbox');
      assert.equal(await check.isChecked(), false);
      await check.check();
      assert.equal(await check.isChecked(), true);
    }
  } finally {
    await browser.close();
  }
})().catch(err => { process.stderr.write(String(err)); process.exitCode = 1; });
