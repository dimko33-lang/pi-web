import assert from 'node:assert/strict';
import fs from 'node:fs';
import { chromium } from 'playwright-core';

const source = fs.readFileSync(new URL('../public/chat.js', import.meta.url), 'utf8');
const renderer = source.slice(source.indexOf('  function esc(s)'), source.indexOf('  function addCM('));
const browser = await chromium.launch({ headless: true, ...(process.env.CHROMIUM_PATH ? { executablePath: process.env.CHROMIUM_PATH } : {}) });
try {
  for (const width of [390, 1280]) {
    const page = await browser.newPage({ viewport: { width, height: 844 } });
    await page.setContent('<html class="lang-ready"><body><div class="chat-msgs"><div class="cm"></div></div></body></html>');
    await page.addStyleTag({ path: new URL('../public/chat.css', import.meta.url).pathname });
    await page.addScriptTag({ content: renderer + '\nwindow.renderCodeTest = renderMd;' });
    const command = 'echo "<hello> & world"\nprintf done';
    await page.evaluate(command => {
      window.copied = null;
      Object.defineProperty(navigator, 'clipboard', { configurable: true, value: { writeText: async text => { window.copied = text; } } });
      document.querySelector('.cm').innerHTML = window.renderCodeTest('```bash\n' + command + '\n```');
    }, command);
    const button = page.getByRole('button', { name: 'Copy code', exact: true });
    assert.equal(await button.count(), 1);
    const bounds = await button.boundingBox();
    assert.equal(bounds.height, 18);
    assert.equal((await page.locator('.code-block-toolbar').boundingBox()).height, 20);
    assert.ok(bounds.width < 80);
    await button.click();
    assert.equal(await page.evaluate(() => window.copied), command);
    assert.equal(await button.textContent(), 'Copied!');
    await page.evaluate(() => {
      navigator.clipboard.writeText = async () => { throw new Error('Denied'); };
      document.execCommand = action => {
        window.fallback = [action, document.querySelector('textarea').value];
        return true;
      };
      document.querySelector('.cm').innerHTML = window.renderCodeTest('```sh\necho fallback');
    });
    await page.getByRole('button', { name: 'Copy code', exact: true }).click();
    assert.deepEqual(await page.evaluate(() => window.fallback), ['copy', 'echo fallback']);
    assert.equal(await page.locator('textarea').count(), 0);
    assert.equal(await page.evaluate(() => window.renderCodeTest('```interactive\n<b>Demo</b>\n```').includes('code-copy')), false);
    await page.close();
  }
  console.log('PASS code copy: desktop/mobile, exact text, streaming, clipboard fallback, interactive cards');
} finally {
  await browser.close();
}
