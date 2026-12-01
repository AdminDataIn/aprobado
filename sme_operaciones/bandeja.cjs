const fs = require('node:fs');
const assert = require('node:assert/strict');
const { chromium } = require('playwright');
(async () => {
  const { url, numero, sesion, cookie } = JSON.parse(fs.readFileSync(0, 'utf8'));
  const origin = new URL(url).origin;
  const browser = await chromium.launch({ executablePath: process.env.SME_CHROMIUM_PATH });
  try {
    const context = await browser.newContext({ viewport: {width: 1024, height: 768} });
    await context.route('**/*', route => new URL(route.request().url()).origin === origin ? route.continue() : route.abort());
    await context.addCookies([{ name: sesion, value: cookie, url: origin }]);
    const page = await context.newPage();
    page.setDefaultTimeout(8000);
    await page.goto(url);
    for (const name of ['Descargar reporte administrativo conciliado','Preparar primera entrega · NO REMITIR',
                        'Validar archivo oficial','Descargar archivo autorizado para cargue manual']) {
      assert.equal(await page.getByRole('link', {name,exact:true}).count(), 1);
    }
    await page.getByRole('link', {name:'Resolver excepciones'}).click();
    await page.getByRole('link', {name:numero,exact:true}).click();
    await page.getByRole('link', {name:'Correspondencia',exact:true}).click();
    await page.getByLabel('Municipio de correspondencia').waitFor();
    await page.getByRole('link', {name:'Dashboard SME'}).click();
    const [response] = await Promise.all([page.waitForResponse(r => r.url().endsWith('/autorizado/')),
      page.getByRole('link', {name:'Descargar archivo autorizado para cargue manual'}).click()]);
    assert.equal(response.status(),409);
  } finally { await browser.close(); }
})().catch(err => { console.error(err.message); process.exitCode = 1; });
