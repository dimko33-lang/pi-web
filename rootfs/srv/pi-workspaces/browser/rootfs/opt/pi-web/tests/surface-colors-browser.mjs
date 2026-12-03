import assert from 'node:assert/strict';
import { chromium } from 'playwright-core';
const browser = await chromium.launch({ headless: true, ...(process.env.CHROMIUM_PATH ? { executablePath: process.env.CHROMIUM_PATH } : {}) });
try {
  for (const width of [390, 1280]) {
    const page = await browser.newPage({ viewport: { width, height: 844 } });
    await page.addInitScript(() => localStorage.setItem('pi-web.chatAppearance', 'chat'));
    await page.route('**/api/chat/history*', route => route.fulfill({ json: { ok: true, messages: [{ role: 'me', text: 'Surface test', at: 123 }] } }));
    await page.goto(process.env.CHAT_TEST_ORIGIN || 'http://127.0.0.1:5070/');
    await page.locator('.cm.me').waitFor();
    // Set the presentation explicitly; this test does not change persisted application settings.
    await page.evaluate(() => { document.body.dataset.chatAppearance = 'chat'; PiWebNotice.show('Notice test'); });
    for (const selector of ['.cm.me', '.chat-box', '#chatPop', '#mPop', '#resumeWin', '#pmptSheet', '.pi-web-notice']) {
      const color = await page.locator(selector).first().evaluate(node => getComputedStyle(node).backgroundColor);
      assert.equal(color, 'rgb(53, 53, 54)', `${width}: ${selector}`);
    }
    await page.keyboard.press('Escape');
    assert.equal(await page.locator('#chatMsgs').evaluate(node => getComputedStyle(node).backgroundColor), 'rgb(0, 0, 0)');
    await page.screenshot({ path: `/tmp/pi-web-surfaces-${width}.png` });
    await page.close();
  }
  console.log('Shared neutral surfaces passed at mobile and desktop widths; black transcript background preserved.');
} finally { await browser.close(); }
