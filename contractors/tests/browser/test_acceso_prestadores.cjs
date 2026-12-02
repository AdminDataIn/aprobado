const assert = require('node:assert/strict');
const { chromium } = require('playwright');
(async () => {
  const origin = process.argv[2];
  assert.equal(new URL(origin).hostname, 'localhost');
  const browser = await chromium.launch({channel:'msedge'});
  try {
    const page = await browser.newPage({serviceWorkers:'block',viewport:{width:390,height:844}});
    await page.route('**/*', r => new URL(r.request().url()).origin === origin ? r.continue() : r.abort());
    await page.goto(origin + '/mi-credito/');
    assert.equal(new URL(page.url()).pathname,'/accounts/login/');
    assert.equal(await page.locator('[name=next]').inputValue(),'/mi-credito/');
    await page.locator('[name=login]').fill('navegador@example.test');
    await page.locator('[name=password]').fill('clave-erronea-de-prueba');
    await page.getByRole('button',{name:'Iniciar sesión'}).click();
    await page.locator('form .alert-danger').waitFor();
    await page.locator('[name=password]').fill('Clave-sintetica-browser-82');
    await page.getByRole('button',{name:'Iniciar sesión'}).click();
    await page.waitForURL(origin+'/mi-credito/');
    await page.goto(origin+'/accounts/logout/');
    await page.getByRole('button',{name:'Si, cerrar sesion'}).click();
    await page.goto(origin+'/mi-credito/');
    assert.equal(new URL(page.url()).pathname,'/accounts/login/');
    await page.getByRole('link',{name:'Recuperar acceso'}).click();
    await page.getByRole('heading',{name:'Restablece tu contraseña'}).waitFor();
    console.log('Navegador: login, error, continuidad, logout y recuperacion PASS');
  } finally { await browser.close(); }
})().catch(e => {console.error(e.name, e.message.slice(0,350));process.exitCode=1;});
