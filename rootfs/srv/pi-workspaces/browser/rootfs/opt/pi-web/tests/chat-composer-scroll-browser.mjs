import assert from 'node:assert/strict';
import fs from 'node:fs';
import { chromium, webkit } from 'playwright-core';

const html = fs.readFileSync(new URL('../public/chat.js', import.meta.url), 'utf8');
const handlers = html.slice(html.indexOf('  let chatStick = true;'), html.indexOf('  function esc(s)'));
const follow = html.slice(html.indexOf('  let followFrame = 0;'), html.indexOf('  function revealTranscript('));
const resize = html.slice(html.indexOf('  function resizeChatInput()'), html.indexOf('  if (chatInput) {', html.indexOf('  function resizeChatInput()')));
const engine = process.env.SCROLL_BROWSER === 'webkit' ? webkit : chromium;
const browser = await engine.launch({ headless: true, ...(engine === chromium && process.env.CHROMIUM_PATH ? { executablePath: process.env.CHROMIUM_PATH } : {}) });
try {
  const page = await browser.newPage();
  await page.setContent(`<style>
    * { box-sizing:border-box; }
    #host { width:400px; height:500px; display:flex; flex-direction:column; }
    #feed { flex:1; min-height:0; overflow:auto; }
    .cm { padding:12px; line-height:24px; }
    textarea { flex:none; resize:none; width:100%; min-height:40px; padding:8px; font:16px/24px sans-serif; }
    #chatJumpBottom { position:absolute; }
  </style><div id="host"><div id="feed"></div><textarea id="input" rows="1"></textarea></div>`);
  await page.evaluate(({ handlers, follow, resize }) => {
    const feed = document.getElementById('feed');
    const input = document.getElementById('input');
    new Function('chatMsgs', 'chatInput', handlers + '\n' + follow + '\n' + resize + '\nwindow.composerTest = { resizeChatInput, idle: () => !followFrame };')(feed, input);
    feed.innerHTML = Array.from({ length: 60 }, (_, i) => `<div class="cm">Message ${i}</div>`).join('');
    feed.scrollTop = feed.scrollHeight;
  }, { handlers, follow, resize });
  await page.waitForFunction(() => composerTest.idle());
  const changes = await page.evaluate(() => {
    const feed = document.getElementById('feed');
    const input = document.getElementById('input');
    return ['Dictated sentence. '.repeat(30), 'Short text ', '', 'Another long sentence. '.repeat(20), ''].map(value => {
      input.value = value;
      composerTest.resizeChatInput();
      return feed.scrollHeight - feed.clientHeight - feed.scrollTop;
    });
  });
  assert(changes.every(gap => gap <= 2), `Composer changes temporarily lose bottom: ${changes.join(', ')}`);
  await page.evaluate(() => {
    const feed = document.getElementById('feed');
    feed.dispatchEvent(new WheelEvent('wheel', { deltaY: -400 }));
    feed.scrollTop -= 400;
  });
  const before = await page.locator('#feed').evaluate(el => el.scrollTop);
  await page.evaluate(() => {
    const input = document.getElementById('input');
    input.value = 'Long dictated text. '.repeat(35);
    composerTest.resizeChatInput();
    input.value = '';
    composerTest.resizeChatInput();
  });
  await page.waitForTimeout(350);
  assert.equal(await page.locator('#feed').evaluate(el => el.scrollTop), before, 'composer must not pull history to bottom');
  console.log('Composer: dictation, spaces and clearing retain bottom synchronously; history position stays unchanged.');
} finally { await browser.close(); }
