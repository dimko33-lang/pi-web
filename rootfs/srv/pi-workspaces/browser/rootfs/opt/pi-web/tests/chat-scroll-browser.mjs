import fs from 'node:fs';
import assert from 'node:assert/strict';
import { chromium, webkit } from 'playwright-core';

// Exercise the production scroll handlers, not a parallel implementation.
const html = fs.readFileSync(new URL('../public/chat.js', import.meta.url), 'utf8');
const handlers = html.slice(html.indexOf('  let chatStick = true;'), html.indexOf('  function esc(s)'));
const follow = html.slice(html.indexOf('  let followFrame = 0;'), html.indexOf('  function revealTranscript('));
const engine = process.env.SCROLL_BROWSER === 'webkit' ? webkit : chromium;
const browser = await engine.launch({ headless: true, ...(engine === chromium && process.env.CHROMIUM_PATH ? { executablePath: process.env.CHROMIUM_PATH } : {}) });
const results = [];
try {
  for (const mode of ['show', 'hide']) {
    const page = await browser.newPage();
    const reset = async () => {
      await page.setContent(`<style>
        #host { position:relative; width:420px; }
        #feed { height:300px; overflow:auto; }
        .cm { padding:12px; } .line { height:28px; }
        body[data-transcript-mode="hide"] .transcript-tool { display:none; }
      </style><div id="host"><div id="feed"></div></div>`);
      await page.evaluate(({ handlers, follow, mode }) => {
        document.body.dataset.transcriptMode = mode;
        const chatMsgs = document.getElementById('feed');
        chatMsgs.innerHTML = Array.from({ length: 40 }, (_, n) => `<div class="cm"><div class="line">Message ${n}</div></div>`).join('');
        new Function('chatMsgs', handlers + '\n' + follow + '\nwindow.auditScroll = { followTranscript, stuck: () => chatStick, idle: () => !followFrame };')(chatMsgs);
        chatMsgs.scrollTop = chatMsgs.scrollHeight;
      }, { handlers, follow, mode });
      await page.waitForTimeout(60);
    };
    const gap = () => page.evaluate(() => {
      const feed = document.getElementById('feed');
      return feed.scrollHeight - feed.clientHeight - feed.scrollTop;
    });
    const check = async (name, test) => {
      await reset();
      try { await test(); results.push({ mode, name, pass: true }); }
      catch (error) { results.push({ mode, name, pass: false, error: error.message }); }
    };
    await check('stream follows latest', async () => {
      await page.evaluate(() => {
        document.getElementById('feed').insertAdjacentHTML('beforeend', '<div class="line">New streamed line</div>');
        auditScroll.followTranscript();
      });
      await page.waitForTimeout(600);
      assert(await gap() <= 2);
    });
    await check('new lines accelerate gently without overshoot', async () => {
      await page.waitForFunction(() => auditScroll.idle());
      const steps = await page.evaluate(() => {
        const feed = document.getElementById('feed');
        const positions = [feed.scrollTop];
        // Drive production frames at 60 Hz to avoid CI scheduling noise.
        const original = window.requestAnimationFrame;
        let next;
        window.requestAnimationFrame = callback => { next = callback; return 1; };
        try {
          feed.insertAdjacentHTML('beforeend', '<div style="height:56px">Two new lines</div>');
          auditScroll.followTranscript();
          const start = performance.now();
          for (let i = 1; i <= 60; i++) {
            const callback = next;
            next = null;
            if (callback) callback(start + i * 1000 / 60);
            positions.push(feed.scrollTop);
          }
        } finally { window.requestAnimationFrame = original; }
        return positions.slice(1).map((p, i) => p - positions[i]);
      });
      assert(steps[0] <= 3, `abrupt start: ${steps[0]}px`);
      assert(steps.every(step => step >= -0.5 && step <= 10), 'scroll must move monotonically without a large step');
      assert(await gap() <= 2);
    });
    await check('sustained line growth follows without reversing', async () => {
      const positions = await page.evaluate(async () => {
        const feed = document.getElementById('feed');
        const positions = [];
        for (let i = 0; i < 24; i++) {
          const line = document.createElement('div');
          line.className = 'line';
          line.textContent = 'Streamed line ' + i;
          feed.lastElementChild.append(line);
          await new Promise(resolve => setTimeout(resolve, 45));
          positions.push(feed.scrollTop);
        }
        return positions;
      });
      assert(positions.at(-1) > positions[0] + 400, 'scroll must advance during sustained growth');
      assert(positions.every((position, i) => i === 0 || position >= positions[i - 1]), 'continuous streaming must not reverse direction');
      await page.waitForFunction(() => auditScroll.idle());
      assert(await gap() <= 2);
    });
    await check('image growth does not move the reader in history', async () => {
      await page.evaluate(() => {
        const feed = document.getElementById('feed');
        feed.dispatchEvent(new WheelEvent('wheel', { deltaY: -250 }));
        feed.scrollTop -= 250;
      });
      const top = await page.locator('#feed').evaluate(el => el.scrollTop);
      await page.evaluate(() => {
        const image = document.createElement('div');
        image.style.height = '300px';
        document.getElementById('feed').lastElementChild.append(image);
      });
      await page.waitForTimeout(600);
      assert.equal(await page.locator('#feed').evaluate(el => el.scrollTop), top);
    });
    await check('manual scroll cancels an in-flight animation', async () => {
      await page.evaluate(() => {
        document.getElementById('feed').insertAdjacentHTML('beforeend', '<div style="height:500px">Large result</div>');
        auditScroll.followTranscript();
      });
      await page.waitForTimeout(80);
      await page.evaluate(() => {
        const feed = document.getElementById('feed');
        feed.dispatchEvent(new WheelEvent('wheel', { deltaY: -150 }));
        feed.scrollTop -= 150;
      });
      const top = await page.locator('#feed').evaluate(el => el.scrollTop);
      await page.waitForTimeout(400);
      assert.equal(await page.locator('#feed').evaluate(el => el.scrollTop), top);
    });
    await check('reading history is not interrupted', async () => {
      await page.evaluate(() => {
        const feed = document.getElementById('feed');
        feed.dispatchEvent(new WheelEvent('wheel', { deltaY: -200 }));
        feed.scrollTop -= 200;
      });
      const top = await page.locator('#feed').evaluate(el => el.scrollTop);
      await page.evaluate(() => {
        document.getElementById('feed').insertAdjacentHTML('beforeend', '<div class="line">New streamed line</div>');
        auditScroll.followTranscript();
      });
      await page.waitForTimeout(300);
      assert.equal(await page.locator('#feed').evaluate(el => el.scrollTop), top);
    });
    await check('returning to bottom immediately resumes following', async () => {
      await page.evaluate(() => {
        const feed = document.getElementById('feed');
        feed.dispatchEvent(new WheelEvent('wheel', { deltaY: -200 }));
        feed.scrollTop -= 200;
      });
      await page.waitForTimeout(40);
      await page.evaluate(() => {
        const feed = document.getElementById('feed');
        feed.dispatchEvent(new WheelEvent('wheel', { deltaY: 200 }));
        feed.scrollTop = feed.scrollHeight;
      });
      await page.waitForTimeout(80);
      assert.equal(await page.evaluate(() => auditScroll.stuck()), true, 'following remains disabled after returning to bottom');
    });
    await check('late image growth retains bottom after stream ends', async () => {
      await page.evaluate(() => {
        const image = document.createElement('div');
        image.id = 'late-image';
        document.getElementById('feed').append(image);
      });
      await page.waitForTimeout(80);
      await page.evaluate(() => { document.getElementById('late-image').style.height = '240px'; });
      await page.waitForTimeout(600);
      assert(await gap() <= 2, `bottom lost by ${await gap()}px after content resize`);
    });
    await page.close();
  }
  for (const result of results) console.log(`${result.pass ? 'PASS' : 'FAIL'} [${result.mode}] ${result.name}${result.error ? ': ' + result.error : ''}`);
  assert(results.every(result => result.pass), 'Chat scroll regressions found');
} finally { await browser.close(); }
