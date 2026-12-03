const {chromium} = require('playwright');
const assert = require('node:assert/strict');
const d = JSON.parse(require('node:fs').readFileSync(0,'utf8'));
(async () => {
  const b = await chromium.launch({executablePath:process.env.TESORERIA_CHROMIUM || undefined});
  try {
    const ctx = await b.newContext();
    await ctx.route('**/*',r => new URL(r.request().url()).origin === d.origin ? r.continue() : r.abort());
    await ctx.addCookies([{name:d.name,value:d.value,url:d.origin}]);
    const p = await ctx.newPage();
    p.setDefaultTimeout(7000);
    for (const url of [d.dashboard,d.cartera,d.detalle]) {
      assert.equal((await p.goto(d.origin+url)).status(),200);
      const link = p.getByRole('link',{name:'Registro de pago agrupado',exact:true}).first();
      assert.ok(await link.isVisible());
      await link.click();
      if (url !== d.detalle) await p.locator('a[href="'+d.empresa+'"]').click();
      assert.equal(new URL(p.url()).pathname,d.empresa);
      await p.getByRole('button',{name:'Revisar liquidación'}).waitFor({state:'visible'});
    }
  } finally { await b.close(); }
})().catch(e => {console.error(e);process.exitCode=1;});
