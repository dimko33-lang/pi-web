import assert from 'node:assert/strict';
import fs from 'node:fs';
import { chromium } from 'playwright-core';

const html = fs.readFileSync(new URL('../public/chat.js', import.meta.url), 'utf8');
const extract = (start, end) => html.slice(html.indexOf(start), html.indexOf(end, html.indexOf(start)));
const browser = await chromium.launch({ headless: true, ...(process.env.CHROMIUM_PATH ? { executablePath: process.env.CHROMIUM_PATH } : {}) });
try {
  const page = await browser.newPage();
  const styles = fs.readFileSync(new URL('../public/chat.css', import.meta.url), 'utf8');
  await page.setContent(`<style>${styles}</style><div id="answer"></div>`);
  await page.evaluate(({ start, render, stop }) => {
    window.revealTranscript = (node, text) => { node.textContent = text; };
    new Function(`let thinkTimer = null; let thinkEl = null; let thinkMode = 'hide'; ${start}\n${render}\n${stop}\nwindow.indicatorTest = { thinkStart, renderTools, thinkStop };`)();
    document.documentElement.classList.add('lang-ready');
    document.body.dataset.transcriptMode = 'hide';
    window.indicatorTest.thinkStart(document.getElementById('answer'));
  }, {
    start: extract('  function thinkStart(', '  let followFrame = 0;'),
    render: extract('  function renderTools(', '  function thinkBeat('),
    stop: extract('  function thinkStop(', '  const CONTEXT_WARNING_RATIO =')
  });
  assert.equal(await page.locator('.thinking').isVisible(), true, 'hide must retain activity');
  await page.evaluate(() => {
    const el = document.getElementById('answer');
    window.indicatorTest.renderTools(el, [
      { kind: 'reasoning', text: 'Private reasoning', seconds: 2 },
      { id: 'tool-1', name: 'bash', args: { command: 'echo test' }, running: true }
    ]);
  });
  assert.equal(await page.locator('.thinking').isVisible(), true, 'reasoning must not remove activity');
  assert.equal(await page.locator('.reasoning-card').isVisible(), false);
  assert.equal(await page.locator('.transcript-tool').isVisible(), false);
  await page.evaluate(() => { document.body.dataset.transcriptMode = 'show'; });
  assert.equal(await page.locator('.reasoning-card').isVisible(), true);
  assert.equal(await page.locator('.thinking').isVisible(), true);
  await page.evaluate(() => window.indicatorTest.thinkStop());
  assert.equal(await page.locator('.thinking').count(), 0, 'completion or cancellation removes activity');
  assert.equal(await page.locator('.reasoning-card').isVisible(), true);
  console.log('Activity stays visible in hide mode and through reasoning/tool events; stop removes it.');
} finally {
  await browser.close();
}
