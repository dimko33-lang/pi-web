import assert from 'node:assert/strict';
import fs from 'node:fs/promises';
import path from 'node:path';
import os from 'node:os';
import vm from 'node:vm';
import net from 'node:net';
import { spawn, execFileSync } from 'node:child_process';
import { once } from 'node:events';
import { chromium } from 'playwright-core';

const root = path.resolve(import.meta.dirname, '..');
const compat = new Set(['server/legacy-compat.ts', 'public/legacy-storage.js']);
async function audit(directory) {
  for (const entry of await fs.readdir(path.join(root, directory), { withFileTypes: true })) {
    const name = directory + '/' + entry.name;
    if (entry.name === 'vendor') continue;
    if (entry.isDirectory()) { await audit(name); continue; }
    if (compat.has(name)) continue;
    const text = await fs.readFile(path.join(root, name), 'utf8');
    assert.ok(!/curvelab|CURVELAB_|CurveLab|lab2\.html|IS_LAB|canTema|temaHost|chat-arri|focusCanvas\(|\/api\/(?:scene|presence|snapshots|tema)\b|137\.22\.147\.213/.test(text), 'Project coupling: ' + name);
  }
}
await audit('server'); await audit('public');
for (const name of ['project', 'public/lab2.html', 'public/editor', 'server/snapshots.ts']) {
  await assert.rejects(fs.access(path.join(root, name)), { code: 'ENOENT' });
}
function storage(values = {}) {
  const data = new Map(Object.entries(values));
  return { getItem: key => data.has(key) ? data.get(key) : null, setItem: (key, value) => data.set(key, String(value)), removeItem: key => data.delete(key) };
}
const migration = await fs.readFile(path.join(root, 'public/legacy-storage.js'), 'utf8');
const localStorage = storage({ 'curvelab.theme': 'light', 'curvelab.lang': 'ru', 'curvelab.chatAppearance': 'terminal', 'curvelab.agentCustomPrompt.lab': 'User prompt', 'curvelab.scene': 'Do not import this' });
const sessionStorage = storage({ 'curvelab.pendingInput': 'Draft' });
vm.runInNewContext(migration, { localStorage, sessionStorage });
assert.equal(localStorage.getItem('pi-web.theme'), 'light');
assert.equal(localStorage.getItem('pi-web.agentCustomPrompt.chat'), 'User prompt');
assert.equal(localStorage.getItem('pi-web.scene'), null);
assert.equal(sessionStorage.getItem('pi-web.pendingInput'), 'Draft');
localStorage.setItem('pi-web.agentCustomPrompt.chat', '');
vm.runInNewContext(migration, { localStorage, sessionStorage });
assert.equal(localStorage.getItem('pi-web.agentCustomPrompt.chat'), '', 'Cleared preferences must not resurrect from old storage');
const newStorage = storage({ 'pi-web.theme': 'dark', 'curvelab.theme': 'light' });
vm.runInNewContext(migration, { localStorage: newStorage, sessionStorage: storage() });
assert.equal(newStorage.getItem('pi-web.theme'), 'dark', 'New settings take precedence');

const temp = await fs.mkdtemp(path.join(os.tmpdir(), 'pi-web-decoupling-'));
const children = [];
let browser;
async function start(directory) {
  const listener = net.createServer().listen(0, '127.0.0.1'); await once(listener, 'listening');
  const port = listener.address().port; await new Promise(resolve => listener.close(resolve));
  const env = { ...process.env, PORT: String(port), PI_WEB_PASSWORD: '', PI_WEB_PASSWORD_HASH: '', PI_WEB_AGENT_ROOT: directory, PI_WEB_SESSIONS_DIR: path.join(directory, 'sessions'), CURVELAB_PASSWORD: '', CURVELAB_PASSWORD_HASH: '', CURVELAB_AGENT_ROOT: directory, CURVELAB_SESSIONS_DIR: path.join(directory, 'sessions') };
  const child = spawn(process.execPath, ['--import', 'tsx', 'server/main.ts'], { cwd: directory, env, stdio: ['ignore', 'pipe', 'pipe'] });
  children.push(child);
  let output = ''; child.stdout.on('data', data => { output += data; }); child.stderr.on('data', data => { output += data; });
  const origin = 'http://127.0.0.1:' + port;
  for (let i = 0; i < 200; i++) {
    if (child.exitCode !== null) throw new Error(output);
    try { if ((await fetch(origin + '/api/chat/status')).ok) return origin; } catch {}
    await new Promise(resolve => setTimeout(resolve, 50));
  }
  throw new Error('Test server did not start: ' + output);
}
async function run(file, origin) {
  const child = spawn(process.execPath, [file], { cwd: root, env: { ...process.env, CHAT_TEST_ORIGIN: origin }, stdio: 'inherit' });
  const [code] = await once(child, 'exit'); assert.equal(code, 0, file);
}
try {
  const current = path.join(temp, 'current'); await fs.mkdir(current);
  for (const name of ['server', 'public', 'models.json', 'package.json']) await fs.cp(path.join(root, name), path.join(current, name), { recursive: true });
  await fs.symlink(path.join(root, 'node_modules'), path.join(current, 'node_modules'));
  await fs.mkdir(path.join(current, 'data'));
  const fixture = path.join(temp, 'markers.jsonl');
  const original = JSON.stringify({ type: 'custom', customType: 'curvelab.deleted-message', data: { entryIds: ['message-id'] } }) + '\n';
  await fs.writeFile(fixture, original);
  const code = `import assert from 'node:assert/strict';
    import { readEntries, hiddenEntryIds } from './server/message-deletion.ts';
    assert.ok(hiddenEntryIds(readEntries(${JSON.stringify(fixture)})).has('message-id'));
    assert.ok(hiddenEntryIds([{type:'custom',customType:'curvelab.deleted-message',data:{entryIds:['raw-id']}}]).has('raw-id'));
    assert.equal(hiddenEntryIds([{type:'custom',customType:'curvelab.deleted-message',data:{entryIds:['raw-id']}},{type:'custom',customType:'curvelab.restored-message',data:{entryIds:['raw-id']}}]).size, 0);
    const { normalizeLegacyMarker } = await import('./server/legacy-compat.ts');
    assert.equal(normalizeLegacyMarker('curvelab.restored-message'), 'pi-web.restored-message');
    assert.equal(process.env.PI_WEB_PROXY, 'new-config');
    assert.equal(process.env.PI_WEB_BUSY_MAX_MS, '12345');`;
  execFileSync(process.execPath, ['--import', 'tsx', '--input-type=module', '-e', code], { cwd: root, env: { ...process.env, CURVELAB_PROXY: 'old-config', PI_WEB_PROXY: 'new-config', CURVELAB_BUSY_MAX_MS: '12345', PI_WEB_BUSY_MAX_MS: undefined } });
  assert.equal(await fs.readFile(fixture, 'utf8'), original, 'Reading old markers must not rewrite native sessions');
  const origin = await start(current);
  for (const route of ['/lab', '/lab2.html', '/api/me', '/api/scene', '/api/snapshots', '/api/presence', '/api/tema/chats', '/shell', '/loopform']) assert.equal((await fetch(origin + route)).status, 404, route);
  await run('tests/standalone.mjs', origin);
  await run('tests/surface-colors-browser.mjs', origin);
  await run('tests/source-save-browser.mjs', origin);
  browser = await chromium.launch({ headless: true, ...(process.env.CHROMIUM_PATH ? { executablePath: process.env.CHROMIUM_PATH } : {}) });
  const page = await browser.newPage(); const errors = [], projectRequests = [];
  page.on('pageerror', error => errors.push(error.message));
  page.on('request', request => { if (/curvelab|\/api\/(?:scene|presence|snapshots|tema)\b/.test(request.url())) projectRequests.push(request.url()); });
  await page.goto(origin); await page.locator('#chatPlus').click(); await page.locator('#chatPop').waitFor({ state: 'visible' });
  assert.deepEqual(errors, []); assert.deepEqual(projectRequests, []);
  assert.equal(await page.locator('.us-eyes, [data-act="appearance"]').count(), 0, 'Unused appearance and capture switches must be removed, not hidden');
  assert.equal((await fetch(origin + '/api/vision/state')).status, 404);
  await page.locator('#chatUsage .us-model').waitFor();
  const messageStyle = await page.evaluate(() => {
    const message = document.createElement('div'); message.className = 'cm me'; message.textContent = 'User message size fixture';
    document.getElementById('chatMsgs').append(message);
    const style = getComputedStyle(message);
    const result = { size: style.fontSize, lineHeight: style.lineHeight, modelMargin: parseFloat(getComputedStyle(document.querySelector('#chatUsage .us-model')).marginLeft) };
    message.remove(); return result;
  });
  assert.equal(messageStyle.size, '16px', 'User bubbles must retain the current Chat font size');
  assert.equal(messageStyle.lineHeight, '26px');
  assert.ok(messageStyle.modelMargin > 100, 'Model and reasoning controls must align to the right on desktop');
  const badFonts = [];
  page.on('response', response => { if (response.url().includes('/fonts/') && response.status() >= 400) badFonts.push(response.url()); });
  await page.evaluate(async () => {
    const sample = document.createElement('div'); sample.id = 'mathAudit'; document.body.append(sample);
    window.katex.render('\\\\int_0^1 x^2 dx = \\\\frac{1}{3}', sample);
    await document.fonts.ready;
  });
  assert.equal(await page.locator('#mathAudit .katex').count(), 1);
  assert.deepEqual(badFonts, [], 'WOFF2-only formula rendering must not request missing font assets');
  await page.screenshot({ path: '/tmp/pi-web-decoupled.png' });
  if (process.env.PI_WEB_BASELINE_ARCHIVE) {
    const baseline = path.join(temp, 'baseline'); await fs.mkdir(baseline);
    execFileSync('tar', ['-xzf', process.env.PI_WEB_BASELINE_ARCHIVE, '-C', baseline]);
    await fs.symlink(path.join(root, 'node_modules'), path.join(baseline, 'node_modules'));
    await fs.mkdir(path.join(baseline, 'data'));
    const oldOrigin = await start(baseline);
    async function geometry(url, appearance, width, legacy) {
      const p = await browser.newPage({ viewport: { width, height: 900 } });
      await p.addInitScript(({ appearance, legacy }) => localStorage.setItem((legacy ? 'curvelab.' : 'pi-web.') + 'chatAppearance', appearance), { appearance, legacy });
      await p.goto(url);
      await p.locator('#chatUsage .us-model').waitFor();
      await p.locator('#chatUsage .us-save').waitFor();
      await p.evaluate(() => document.fonts.ready);
      await p.waitForTimeout(100);
      const result = await p.evaluate(legacy => Object.fromEntries(['#drawerChat', '#chatMsgs', '#chatInput', '#chatPlus', '#chatSend', '#chatUsage', legacy ? '.lab-brand' : '.app-brand'].map(selector => {
        const e = document.querySelector(selector); if (!e) return [selector, null];
        const r = e.getBoundingClientRect(), c = getComputedStyle(e);
        return [selector.replace('.lab-brand', '.app-brand'), { x: Math.round(r.x), y: Math.round(r.y), w: Math.round(r.width), h: Math.round(r.height), color: c.color, background: c.backgroundColor, font: c.font }];
      })), legacy);
      await p.close(); return result;
    }
    for (const width of [390, 1280]) for (const appearance of ['chat']) assert.deepEqual(await geometry(origin, appearance, width, false), await geometry(oldOrigin, appearance, width, true), `UI parity: ${width}px ${appearance}`);
    console.log('Baseline parity: key UI geometry, fonts and colors unchanged at mobile/desktop widths in the preserved Chat appearance.');
  }
  console.log('Decoupling: standalone routes/UI, no former-project requests, browser preference migration, old context-deletion markers and config precedence passed. No model calls or production data used.');
} finally {
  if (browser) await browser.close();
  for (const child of children) { if (child.exitCode === null) { child.kill('SIGTERM'); await once(child, 'exit'); } }
  await fs.rm(temp, { recursive: true, force: true });
}
