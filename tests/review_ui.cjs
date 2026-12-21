const { chromium } = require('playwright-core');
const assert = require('node:assert/strict');
const fs = require('node:fs');

(async () => {
  const browser = await chromium.launch({channel:process.env.BROWSER_CHANNEL || 'msedge'});
  try {
    for (const width of [1280, 375]) {
      const page = await browser.newPage({viewport:{width,height:820}});
      const sample = {
        number:7, model:'sonnet', sha:'abcdef', url:'https://github.com/example/app/pull/7',
        advice:'**Verdict:** Check again.\n\n**Suggestions:**\n- Inspect `app.js`.\n- Test **mobile**.\n\n### Verification\n1. Open <img src=x>\n2. Confirm layout.'
      };
      await page.route('**/api/status', route => route.fulfill({json:{
        sample:true, projects:{demo:{latest:{status:'healthy', time:new Date().toISOString(),
          checks:[], actions:[], pulls:1}, history:[], recurring:{}, reviews:[sample]}}
      }}));
      await page.goto('http://127.0.0.1:8787');
      const card = page.locator('.advice');
      await card.waitFor({timeout:5000});
      assert.deepEqual(await card.locator('h4').allTextContents(), ['Verdict','Suggestions','Verification']);
      assert.equal(await card.locator('ul li').count(), 2);
      assert.equal(await card.locator('ol li').count(), 2);
      assert.equal(await card.locator('code').textContent(), 'app.js');
      assert.equal(await card.locator('strong').textContent(), 'mobile');
      assert.equal(await card.locator('img').count(), 0);
      assert.ok((await card.innerText()).includes('<img src=x>'));
      assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
      await page.close();
      console.log('Review formatting passed at', width);
    }
  } finally { await browser.close(); }
})().catch(e => { console.error(e); process.exitCode = 1; });
