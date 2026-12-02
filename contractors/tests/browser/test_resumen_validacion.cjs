// The Django test provides a synthetic invalid POST response over stdin.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {chromium} = require('playwright');
const html = fs.readFileSync(0, 'utf8');
const base = 'http://contratistas.localhost';
const assets = path.resolve(__dirname, '../../../static');

(async () => {
  const browser = await chromium.launch({channel:fs.existsSync(chromium.executablePath())?'chromium':'msedge'});
  try {
    for (const width of [390, 1280]) {
      const ctx = await browser.newContext({viewport:{width,height:844}, serviceWorkers:'block'});
      const page = await ctx.newPage();
      const errors = [];
      page.on('pageerror', e => errors.push(e.name));
      await ctx.route('**/*', async route => {
        const url = new URL(route.request().url());
        if (url.origin !== base || route.request().method() !== 'GET') return route.abort();
        if (url.pathname === '/solicitar/') return route.fulfill({contentType:'text/html; charset=utf-8',body:html});
        if (url.pathname.startsWith('/static/')) {
          const file = path.resolve(assets, '.' + url.pathname.slice(7));
          if (file.startsWith(assets + path.sep) && fs.existsSync(file) && fs.statSync(file).isFile())
            return route.fulfill({path:file});
        }
        return route.abort();
      });
      await page.goto(base + '/solicitar/');
      const find = id => page.locator('#' + id);
      assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth),
                'El formulario no debe desbordar horizontalmente');
      assert.match(await find('revision-conteo').textContent(), /Hay 2 datos/);
      assert.equal(await page.evaluate(() => document.activeElement.id), 'empresa_busqueda_visual');
      await find('empresa_busqueda_visual').fill('Empresa Convenio');
      const option = page.getByRole('button',{name:'Empresa Convenio',exact:true});
      await option.click();
      assert.equal(await find('id_empresa').inputValue(),process.argv[2]);
      assert.match(await find('revision-conteo').textContent(), /Hay 1 dato /);
      assert.equal(await find('id_empresa_error').count(),0);
      await find('revision-primer-campo').click();
      const checkbox = find('id_autoriza_consulta_centrales');
      assert.equal(await checkbox.isChecked(),false);
      assert.equal(await page.evaluate(() => document.activeElement.id),'id_autoriza_consulta_centrales');
      await checkbox.check();
      assert.equal(await find('resumen-errores-solicitud').isVisible(),false);
      assert.equal(await find('id_autoriza_consulta_centrales_error').count(),0);
      await page.locator('[data-prev-step="3"]').click();
      await page.locator('[data-prev-step="2"]').click();
      assert.match(await find('id_contrato_actual_status').textContent(),/Guardado/);
      for (const id of ['id_contrato_actual', 'id_certificado_bancario']) {
        const status = find(id + '_status');
        await find(id).setInputFiles({name:'seleccion.pdf', mimeType:'application/pdf',
                                     buffer:Buffer.from('%PDF-1.4\n%UX')});
        assert.match(await status.textContent(), /Seleccionado, pendiente de guardar/);
        await find(id).setInputFiles([]);
        assert.match(await status.textContent(), /Guardado/);
      }
      const analyze = find('analizar_contrato_button');
      const url = new URL(await analyze.getAttribute('data-analysis-url'), base);
      assert.equal(url.origin, base);
      let finish;
      const held = new Promise(resolve => { finish = resolve; });
      await page.route(url.href, async route => {
        await held;
        await route.fulfill({status:422, json:{error:'No fue posible leer el PDF de prueba.'}});
      });
      await find('id_autoriza_analisis_contractual_asistido').check();
      await analyze.click();
      try {
        assert.equal(await analyze.isDisabled(), true);
        assert.match(await find('contract_ai_status').innerText(), /Analizando contrato/);
      } finally { finish(); }
      await page.getByText('No fue posible leer el PDF de prueba.',{exact:true}).waitFor();
      assert.equal(await analyze.isEnabled(), true);
      assert.match(await find('id_contrato_actual_status').innerText(), /Guardado/);
      assert.deepEqual(errors,[]);
      console.log('Formulario ' + width + 'px: PASS');
      await ctx.close();
    }
  } finally { await browser.close(); }
})().catch(e => {console.error(e);process.exitCode=1;});
