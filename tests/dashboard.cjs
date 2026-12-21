// Optional browser regression against a running sample dashboard.
const { chromium } = require('playwright-core');
const assert = require('node:assert/strict');

(async () => {
  const browser = await chromium.launch({channel: process.env.BROWSER_CHANNEL || 'msedge'});
  try {
    for (const width of [1280, 375]) {
      const page = await browser.newPage({viewport: {width, height: 820}});
      const errors = [];
      page.on('pageerror', e => errors.push(e.message));
      await page.goto('http://127.0.0.1:8787');
      await page.waitForSelector('.row', {timeout: 5000});
      assert.equal(await page.locator('.row').count(), 3);
      assert.ok((await page.locator('#details').innerText()).includes('3 separate incidents'));
      assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
      await page.locator('#metrics').getByRole('button', {name: /Healthy/}).click();
      assert.equal(await page.locator('.row').count(), 1);
      await page.locator('#search').fill('no-such-project');
      assert.equal(await page.locator('.row').count(), 0);
      await page.locator('#setup').click();
      await page.locator('#repos').fill('invalid');
      await page.locator('#generate').click();
      assert.match(await page.locator('#message').innerText(), /unique/);
      await page.locator('#repos').fill('org/project dev');
      const download = page.waitForEvent('download');
      await page.locator('#generate').click();
      const file = await (await download).path();
      assert.equal(JSON.parse(require('node:fs').readFileSync(file))['org/project'].branch, 'dev');
      assert.deepEqual(errors, []);
      await page.close();
      console.log('Dashboard passed at', width);
    }
  } finally { await browser.close(); }
})().catch(e => { console.error(e); process.exitCode = 1; });
