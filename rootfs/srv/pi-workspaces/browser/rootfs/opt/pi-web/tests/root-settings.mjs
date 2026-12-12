import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import net from 'node:net';
import { once } from 'node:events';
import { spawn } from 'node:child_process';
import { chromium } from 'playwright-core';

/* Disposable HTTP/browser and mock-agent checks. Requires root only for testing
   the privileged deployment; never sends a request to a model provider. */
assert.equal(process.getuid(), 0);
const uid = Number(process.env.PI_WEB_WORKSPACE_UID);
const gid = Number(process.env.PI_WEB_WORKSPACE_GID);
const workspace = process.env.PI_WEB_WORKSPACE_PATH;
const source = path.resolve(import.meta.dirname, '..');
const temp = fs.mkdtempSync(`${workspace}/rootfs/root/root-settings-test-`);
const children = [];
const stateDirectory = fs.mkdtempSync('/var/lib/pi-root-settings-test-');
fs.chmodSync(stateDirectory, 0o700);
const stateFile = path.join(stateDirectory, 'root-mode.json');
let browser;
const pause = ms => new Promise(r => setTimeout(r, ms));
try {
  const app = path.join(temp, 'app');
  fs.mkdirSync(app);
  for (const name of ['server', 'public', 'package.json', 'models.json']) fs.cpSync(path.join(source, name), path.join(app, name), { recursive: true });
  fs.symlinkSync(path.join(source, 'node_modules'), path.join(app, 'node_modules'));
  for (const name of ['data', 'sessions', 'home']) fs.mkdirSync(path.join(app, name));
  const fake = path.join(temp, 'fake-runtime');
  fs.mkdirSync(fake);
  fs.writeFileSync(path.join(fake, 'package.json'), JSON.stringify({ name: '@earendil-works/pi-coding-agent' }));
  fs.symlinkSync('/opt/pi-web-runtime/node_modules/@earendil-works/pi-coding-agent/dist', path.join(fake, 'dist'));
  fs.symlinkSync('/opt/pi-web-runtime/node_modules/@earendil-works/pi-ai', path.join(temp, 'pi-ai'));
  const bin = path.join(fake, 'pi');
  fs.writeFileSync(bin, `#!${process.execPath}\nsetTimeout(() => console.log(JSON.stringify({type:'message_update',assistantMessageEvent:{type:'text_delta',delta:JSON.stringify({uid:process.getuid(),tools:!process.argv.includes('--no-tools')})}})), 650);\n`, { mode: 0o755 });
  const own = dir => { fs.chownSync(dir, uid, gid); if (fs.lstatSync(dir).isDirectory()) for (const e of fs.readdirSync(dir)) if (!fs.lstatSync(path.join(dir,e)).isSymbolicLink()) own(path.join(dir,e)); };
  own(temp);
  browser = await chromium.launch({ headless: true, executablePath: process.env.CHROMIUM_PATH });
  for (const admin of [false, true]) {
    fs.writeFileSync(stateFile, JSON.stringify({ root: false }), { mode:0o600 });
    fs.writeFileSync(path.join(app, 'data/settings.json'), JSON.stringify({ root: true }));
    fs.chownSync(path.join(app, 'data/settings.json'), uid, gid);
    const listener = net.createServer().listen(0, '127.0.0.1'); await once(listener, 'listening');
    const port = listener.address().port; await new Promise(r => listener.close(r));
    const env = { ...process.env, PORT: String(port), HOME: path.join(app, 'home'),
      PI_WEB_ADMIN_ENABLED: admin ? '1' : '0', PI_WEB_ADMIN_STATE:stateFile, PI_WEB_PASSWORD: '', PI_WEB_PASSWORD_HASH: '',
      CURVELAB_PASSWORD: '', CURVELAB_PASSWORD_HASH: '', PI_WEB_AGENT_ROOT: app,
      PI_WEB_SESSIONS_DIR: path.join(app, 'sessions'), PI_WEB_PI_BIN: bin, PI_WEB_TOOL_ENVIRONMENT: '' };
    const entry = admin ? 'server/privileged-launcher.mjs' : 'server/main.ts';
    const child = spawn(process.execPath, ['--import', 'tsx', entry], {
      cwd: app, env, stdio: ['ignore', 'pipe', 'pipe'],
      ...(!admin ? {uid, gid} : {})
    });
    children.push(child);
    let log = ''; child.stdout.on('data', d => log += d); child.stderr.on('data', d => log += d);
    child.on('exit', (code, signal) => { if (code || signal) console.log('Fixture exit:', code, signal, log); });
    const origin = `http://127.0.0.1:${port}`;
    const get = async () => (await fetch(origin + '/api/settings')).json();
    const post = body => fetch(origin + '/api/settings', { method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(body) });
    for (let i=0; i<120; i++) { try { if ((await fetch(origin + '/api/settings')).ok) break; } catch {} await pause(100); }
    assert.equal(child.exitCode, null, log);
    assert.deepEqual((await get()).capabilities, { root: admin, tools: true });
    assert.equal((await get()).settings.root, false, 'Writable project settings cannot grant root');
    const page = await browser.newPage({ viewport: {width:390,height:844} });
    const errors=[]; page.on('pageerror', e => errors.push(e.message));
    await page.goto(origin); await page.locator('#chatPlus').click();
    await page.locator('#tgRoot').waitFor({state:'visible'});
    await page.waitForFunction(expected => document.querySelector('#tgRoot').disabled === !expected, admin);
    assert.equal(await page.locator('#tgRoot').getAttribute('aria-pressed'), 'false');
    if (!admin) {
      assert.equal((await post({root:true})).status, 403);
      assert.equal((await get()).settings.root, false);
    } else {
      await page.locator('#tgRoot').click();
      await pause(500);
      assert.equal((await get()).settings.root, true, await page.locator('body').innerText());
      await page.waitForFunction(() => document.querySelector('#tgRoot').classList.contains('on'));
      assert.equal((await get()).settings.root, true);
      await page.locator('#tgRoot').click();
      await page.waitForFunction(() => !document.querySelector('#tgRoot').classList.contains('on'));
    }
    for (const root of admin ? [false,true,false] : [false]) {
      assert.equal((await post({root})).status, 200);
      /* A forged/stale browser flag cannot change server policy or start a task. */
      const forged = await fetch(origin + '/api/chat', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({message:'must not run',root:!root})});
      assert.equal(forged.status,409);
      const response = await fetch(origin + '/api/chat', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({message:'mock execution probe',memory:false,root})});
      let active = false;
      for (let i=0; i<30; i++) { if ((await get()).busy) {active=true;break;} await pause(30); }
      assert.equal(active, true);
      if (admin) assert.equal((await post({root:!root})).status,409);
      const text = await response.text();
      assert.ok(text.includes('event: done'), text + log);
      const done = text.match(/event: done\ndata: (.+)/);
      const result = JSON.parse(JSON.parse(done[1]).reply);
      assert.equal(result.uid, root ? 0 : uid);
      assert.equal(result.tools, true);
    }
    assert.deepEqual(errors, []);
    await page.close();
    child.kill(); await once(child, 'exit');
    console.log(`Settings, UI, busy guard, forged message flag and tools: admin=${admin} passed`);
  }
} finally {
  for (const child of children) if (child.exitCode === null) child.kill();
  await browser?.close();
  fs.rmSync(temp, { recursive:true, force:true });
  fs.rmSync(stateDirectory, { recursive:true, force:true });
}
