import { checkLight } from './light-browser.mjs';
import assert from 'node:assert/strict';
import fs from 'node:fs/promises';
import path from 'node:path';
import os from 'node:os';
import net from 'node:net';
import crypto from 'node:crypto';
import { spawn, execFileSync } from 'node:child_process';
import { once } from 'node:events';
import { chromium } from 'playwright-core';
import { checkChrome } from './chrome-browser.mjs';
import { checkLens } from './lens-browser.mjs';
import { checkVira } from './vira-browser.mjs';
import { checkTidal } from './tidal-browser.mjs';
import { checkNightOptics } from './night-optics-browser.mjs';

const root = path.resolve(import.meta.dirname, '..');
const temp = await fs.mkdtemp(path.join(os.tmpdir(), 'curvelab-editor-test-'));
const children = [];
const key = crypto.randomBytes(24).toString('hex');
let browser;
async function start(base) {
  const directory = path.join(temp, base === '/' ? 'root' : base.slice(1));
  await fs.mkdir(directory, { recursive: true });
  for (const name of ['project', 'public', 'server', 'docs', 'tests', 'deploy', 'package.json', 'package-lock.json', 'AGENTS.md', 'README.md', 'INSTALL.md']) {
    await fs.cp(path.join(root, name), path.join(directory, name), { recursive: true });
  }
  await fs.symlink(path.join(root, 'node_modules'), path.join(directory, 'node_modules'));
  const listener = net.createServer().listen(0, '127.0.0.1');
  await once(listener, 'listening');
  const port = listener.address().port;
  await new Promise(resolve => listener.close(resolve));
  const child = spawn(process.execPath, ['--import', 'tsx', 'server/main.ts'], {
    cwd: directory,
    env: { ...process.env, PORT: String(port), EDITOR_BASE_PATH: base, EDITOR_PASSWORD: key, EDITOR_ALLOW_UNAUTHENTICATED: '', EDITOR_PUBLIC_VIEW: '', EDITOR_CHAT_URL: '', EDITOR_HOST_BACKUP: '' },
    stdio: ['ignore', 'pipe', 'pipe'],
  });
  children.push(child);
  let output = '';
  child.stdout.on('data', data => output += data);
  child.stderr.on('data', data => output += data);
  const origin = `http://127.0.0.1:${port}`;
  const mount = base === '/' ? '' : base;
  for (let i = 0; i < 200; i++) {
    if (child.exitCode !== null) throw new Error(output);
    try { if ((await fetch(origin + mount + '/')).status === 401) return { origin, mount, directory, child }; } catch {}
    await new Promise(resolve => setTimeout(resolve, 50));
  }
  throw new Error('Editor did not start: ' + output);
}
async function stop(child) {
  if (child.exitCode !== null || child.signalCode !== null) return;
  const exited = once(child, 'close');
  child.kill('SIGTERM');
  await exited;
}

try {
  const forbidden = /(?:askAgent|probeModels|startAutoRefresh|CURVELAB_PI_BIN|capture_workspace|chat-live|pi-context|\.pi\/agent|\/opt\/pi-web)/;
  for (const name of await fs.readdir(path.join(root, 'server'))) {
    assert.ok(!forbidden.test(await fs.readFile(path.join(root, 'server', name), 'utf8')), `Panel dependency: ${name}`);
  }
  for (const name of ['server/agent.ts', 'server/models.ts', 'public/lab2.html', 'public/vision.js']) {
    await assert.rejects(fs.access(path.join(root, name)), { code: 'ENOENT' });
  }
  for (const base of ['/lab', '/', '/sandbox']) {
    const { origin, mount, directory, child } = await start(base);
    browser = await chromium.launch({ headless: true, ...(process.env.CHROMIUM_PATH ? { executablePath: process.env.CHROMIUM_PATH } : {}) });
    const url = origin + mount + '/';
    if (mount) {
      const redirect = await fetch(origin + mount, { redirect: 'manual' });
      assert.equal(redirect.status, 308); assert.equal(redirect.headers.get('location'), mount + '/');
    }
    for (const resource of ['', 'api/scene', 'api/watch', 'presence.js', 'editor/camera.js', 'editor/chrome.css', 'loopform/', 'skeleton/']) {
      assert.equal((await fetch(url + resource)).status, 401, 'Unauthenticated resource: ' + resource);
    }
    assert.equal((await fetch(url + '?key=wrong')).status, 401);
    const login = await fetch(url + '?key=' + key, { redirect: 'manual' });
    assert.equal(login.status, 303); assert.equal(login.headers.get('location'), mount + '/');
    const setCookie = login.headers.get('set-cookie');
    assert.match(setCookie, /HttpOnly/i); assert.ok(setCookie.includes(`Path=${mount}/`));
    const cookie = setCookie.split(';')[0];
    const request = (relative, options = {}) => fetch(url + relative, { ...options, headers: { cookie, ...options.headers } });
    const post = (relative, body, extra = {}) => request(relative, { method: 'POST', headers: { 'content-type': 'application/json', ...extra }, body: JSON.stringify(body) });
    assert.equal((await request('')).status, 200);
    const invalidCookie = cookie.slice(0, -1) + (cookie.endsWith('a') ? 'b' : 'a');
    assert.equal((await fetch(url + 'api/scene', { headers: { cookie: invalidCookie } })).status, 401);
    assert.equal((await post('api/scene', { scene: {} }, { origin: 'https://untrusted.example' })).status, 403);
    for (const route of ['api/chat', 'api/chat/history', 'api/models', 'api/vision/capture', 'lab2.html', 'shell.html', 'server/main.ts', 'data/scene-live.json']) {
      assert.equal((await request(route)).status, 404, 'Retired route: ' + route);
    }
    if (mount) assert.equal((await fetch(origin + '/api/scene', { headers: { cookie } })).status, 404);
    assert.equal((await request('api/scene').then(res => res.json())).scene, null);
    const emptyScene = { version: 5, circles: [], curves: [], ellipses: [], corners: [], formulas: [], links: [] };
    assert.equal((await post('api/scene', { client: 'first', scene: emptyScene })).status, 200);
    assert.deepEqual((await request('api/scene').then(res => res.json())).scene, emptyScene);
    assert.equal((await post('api/presence', { cid: 'first', who: 'First', view: { x: 0, y: 0, w: 100, h: 100 } })).status, 200);
    assert.equal((await post('api/presence/take', { cid: 'first' })).status, 200);
    assert.equal((await post('api/presence/take', { cid: 'second' })).status, 409);
    await post('api/presence/release', { cid: 'first' });
    assert.equal((await post('api/presence/take', { cid: 'second' })).status, 200);
    await post('api/presence/leave', { cid: 'second' });
    assert.equal((await request('api/presence/leader').then(res => res.json())).leader, null);

    const context = await browser.newContext({ viewport: { width: 1280, height: 900 } });
    const page = await context.newPage();
    const errors = [], badRequests = [];
    page.on('pageerror', error => errors.push(error.message));
    page.on('request', request => {
      const parsed = new URL(request.url());
      if (parsed.origin === origin && mount && !parsed.pathname.startsWith(mount + '/')) badRequests.push(parsed.pathname);
    });
    await page.goto(url + '?key=' + key);
    await page.waitForFunction(() => typeof window.__cvGetView === 'function' && document.querySelector('#canvas'));
    await page.waitForTimeout(250);
    assert.equal(await page.locator('#btnChatLink').count(), 0);
    assert.equal(await page.locator('#hcSaved').count(), 0);
    assert.equal(await page.locator('script[src="api/server-backup/client.js"]').count(), 0);
    assert.equal(await page.locator('iframe[src*="lab2"]').count(), 0);
    if (base === '/lab') await checkChrome(context, url);
    await page.evaluate(() => { addCircle(60, 80, 20); render(); flushAutosave(); });
    await page.waitForFunction(async () => {
      const data = await fetch('api/scene').then(res => res.json());
      return data.scene?.circles?.length === 1;
    });
    const saved = await page.evaluate(() => JSON.stringify(snapshotState()));
    await page.reload();
    await page.waitForFunction(() => typeof window.__cvGetView === 'function');
    await page.waitForTimeout(300);
    assert.equal(await page.evaluate(() => JSON.stringify(snapshotState())), saved);
    if (base === '/lab') {
      const sampleQuery = '?example=gravitational-lens';
      const sampleLogin = await fetch(url + sampleQuery + '&key=' + key, { redirect: 'manual' });
      assert.equal(sampleLogin.status, 303);
      assert.equal(sampleLogin.headers.get('location'), mount + '/' + sampleQuery);
      const sharedSceneBefore = await request('api/scene').then(res => res.json());
      assert.equal(sharedSceneBefore.scene.circles.length, 1);
      await checkLens(page, url);
      const viraLogin = await fetch(url + '?example=vira&key=' + key, { redirect: 'manual' });
      assert.equal(viraLogin.status, 303);
      assert.equal(viraLogin.headers.get('location'), mount + '/?example=vira');
      await checkVira(page, url);
      await checkTidal(page, url);
      await checkNightOptics(page, url);
      await checkLight(page, url);
      const sharedSceneAfter = await request('api/scene').then(res => res.json());
      assert.deepEqual(sharedSceneAfter.scene, sharedSceneBefore.scene);
      assert.equal(sharedSceneAfter.at, sharedSceneBefore.at);
    }
    await page.screenshot({ path: path.join(temp, `${base === '/' ? 'root' : base.slice(1)}.png`) });
    const peerContext = await browser.newContext({ viewport: { width: 1000, height: 800 } });
    const peer = await peerContext.newPage();
    peer.on('pageerror', error => errors.push(error.message));
    await peer.goto(url + '?key=' + key);
    await peer.waitForFunction(() => typeof window.__cvGetView === 'function' && state.circles.length === 1);
    await page.evaluate(() => { addEllipse(120, 100, 30, 20, 0); render(); flushAutosave(); });
    await peer.waitForFunction(() => state.ellipses.length === 1);
    await page.locator('#btnLive').click();
    await page.evaluate(() => window.__cvSetView({ x: 10, y: 20, w: 400, h: 300 }));
    await peer.waitForFunction(() => {
      const view = window.__cvGetView();
      return Math.abs(view.x - 10) < 0.1 && Math.abs(view.y - 20) < 0.1 && Math.abs(view.w - 400) < 0.1;
    });
    assert.equal(await peer.evaluate(() => window.__cvCanEdit()), true);
    await peer.evaluate(() => { addCircle(160, 140, 15); render(); flushAutosave(); });
    await page.waitForFunction(() => state.circles.length === 2);
    const canvas = await page.locator('#canvas').boundingBox();
    await page.mouse.move(canvas.x + canvas.width / 2, canvas.y + canvas.height / 2);
    await peer.waitForFunction(() => [...document.querySelectorAll('#presenceLayer > div')].some(node => node.style.display !== 'none'));
    await page.locator('#btnLive').click();
    await peerContext.close();
    await page.goto(url + 'loopform/');
    await page.waitForTimeout(200);
    assert.ok(await page.locator('svg').count() > 0);
    assert.deepEqual(errors, []); assert.deepEqual(badRequests, []);
    await context.close();

    for (const route of ['api/snapshots', 'api/project/mtime', 'api/project/checkpoint/old', 'api/project/download/source']) {
      assert.equal((await request(route)).status, 404);
    }
    for (const route of ['api/baseline', 'api/restore']) assert.equal((await post(route, {})).status, 404);
    for (const store of ['.snapshots', 'data/code-backups']) {
      await assert.rejects(fs.stat(path.join(directory, store)), { code: 'ENOENT' });
    }
    const recovery = await request('api/project/download');
    assert.equal(recovery.status, 200);
    const recoveryFile = path.join(temp, `editor-${base === '/' ? 'root' : base.slice(1)}.tar.gz`);
    await fs.writeFile(recoveryFile, Buffer.from(await recovery.arrayBuffer()));
    const recoveryList = execFileSync('tar', ['-tzf', recoveryFile], { encoding: 'utf8' });
    assert.match(recoveryList, /\.\/data\/scene-live.json/);
    assert.ok(!/node_modules\/|data\/code-backups\/|\.snapshots\/|auth.json|pi-web|letsencrypt/.test(recoveryList));
    assert.ok((await fs.stat(path.join(directory, 'data', 'scene-live.json'))).isFile());
    console.log(`PASS standalone ${base}: independent auth, mounted assets/API, browser edit/reload, two-client scene/camera/cursors, Loopform, presenter leases, no automatic backups, manual editor export; no models`);
    // Leave no browser workers or server behind while testing the next mount.
    await browser.close();
    browser = undefined;
    await stop(child);
  }
} finally {
  await browser?.close();
  for (const child of children) await stop(child);
  await fs.rm(temp, { recursive: true, force: true });
}
