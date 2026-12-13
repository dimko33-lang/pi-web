import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { chromium } from 'playwright-core';

const origin = process.env.CHAT_TEST_ORIGIN || 'http://127.0.0.1:5070';
const browser = await chromium.launch({ headless: true, ...(process.env.CHROMIUM_PATH ? { executablePath: process.env.CHROMIUM_PATH } : {}) });
try {
  const page = await browser.newPage();
  const errors = [];
  page.on('pageerror', error => errors.push(error.message));
  if (process.env.CHAT_TEST_KEY) {
    assert.match(origin, /^http:\/\/127\.0\.0\.1:\d+$/);
    assert.equal((await page.goto(origin + '/?key=' + encodeURIComponent(process.env.CHAT_TEST_KEY))).status(), 200);
  }
  let response;
  for (const route of ['/api/scene', '/api/snapshots', '/api/presence', '/shell', '/loopform', '/api/project/pi-web.html']) {
    response = await page.request.get(origin + route);
    assert.equal(response.status(), 404, route);
  }
  assert.equal((await page.goto(origin)).status(), 200);
  await page.waitForFunction(() => document.querySelector('#chatUsage .us-model')?.textContent.trim());
  assert.equal(await page.locator('#chatInput').count(), 1);
  assert.equal(await page.locator('#frame').count(), 0);
  assert.equal(await page.locator('#chatPlus').count(), 1);
  await page.locator('#chatPlus').click();
  await page.locator('#chatPop').waitFor({ state: 'visible' });
  assert.ok(await page.locator('#chatPop').innerText().then(text => !text.includes('Appearance') && text.includes('Resume')));
  await page.locator('#chatInput').fill('Draft only: Unicode remains supported.');
  assert.deepEqual(errors, []);
  for (const name of ['project', 'public/editor', 'public/shell.html', 'public/loopform.html', 'server/snapshots.ts', 'server/presence.ts']) assert.equal(fs.existsSync(path.resolve(name)), false, name);
  await page.screenshot({ path: '/tmp/pi-chat-extracted.png' });
  console.log('standalone: original chat UI, menus and no editor routes/files passed; no model requests sent');
} finally { await browser.close(); }
