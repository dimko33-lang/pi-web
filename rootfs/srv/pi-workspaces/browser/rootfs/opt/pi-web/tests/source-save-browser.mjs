import assert from 'node:assert/strict';
import { chromium } from 'playwright-core';
const browser = await chromium.launch({ headless: true, ...(process.env.CHROMIUM_PATH ? { executablePath: process.env.CHROMIUM_PATH } : {}) });
try {
  const page = await browser.newPage();
  let archiveName = 'pi-web-2026-11-09T23-05-06-007Z.tar.gz';
  await page.route('**/api/project/download/source', route => route.fulfill({ status: 200, contentType: 'application/gzip', headers: archiveName ? { 'Content-Disposition': `attachment; filename="${archiveName}"` } : {}, body: Buffer.from('download-fixture') }));
  await page.goto(process.env.CHAT_TEST_ORIGIN || 'http://127.0.0.1:5070/');
  await page.locator('.us-save').waitFor();
  for (const width of [390, 1280]) {
    await page.setViewportSize({ width, height: 900 });
    const appearance = await page.locator('.us-save').evaluate(button => {
      const style = getComputedStyle(button); const box = button.getBoundingClientRect();
      return { opacity: style.opacity, color: style.color, x: box.x, right: box.right, width: box.width };
    });
    assert.equal(appearance.opacity, '1');
    assert.equal(appearance.color, 'rgb(112, 122, 133)');
    assert.ok(appearance.width > 0 && appearance.x >= 0 && appearance.right <= width);
  }
  for (const [supplied, expected] of [
    [archiveName, 'pi-web-project-2026-11-10_02-05-06.tar.gz'],
    ['pi-web-2026-12-31T22-00-00-000Z.tar.gz', 'pi-web-project-2027-01-01_01-00-00.tar.gz'],
    ['pi-web-2026-06-01T09-08-07-123Z.tar.gz', 'pi-web-project-2026-06-01_12-08-07.tar.gz'],
    ['pi-web-custom.tar.gz', 'pi-web-custom.tar.gz'],
    [null, null],
  ]) {
    archiveName = supplied;
    const [download] = await Promise.all([page.waitForEvent('download'), page.locator('.us-save').click()]);
    if (expected) assert.equal(download.suggestedFilename(), expected);
    else assert.match(download.suggestedFilename(), /^pi-web-project-\d{4}-\d{2}-\d{2}_\d{2}-\d{2}-\d{2}\.tar\.gz$/);
    await page.waitForFunction(() => document.querySelector('.us-save')?.textContent === 'Save');
  }
  assert.equal(await page.locator('.us-save').count(), 1);
  await page.route('**/api/project/download/source', route => route.fulfill({ status: 409, contentType: 'application/json', body: JSON.stringify({ error: 'Wait until the agent finishes.' }) }));
  await page.locator('.us-save').click();
  await page.locator('dialog.pi-web-notice').waitFor({ state: 'visible' });
  assert.ok((await page.locator('dialog.pi-web-notice').innerText()).includes('Wait until'));
  await page.keyboard.press('Escape');
  console.log('Save button: visible muted control at mobile/desktop widths, Moscow archive timestamps with day/year rollover, filename fallbacks, stable mount and dark failure notice passed.');
} finally { await browser.close(); }
