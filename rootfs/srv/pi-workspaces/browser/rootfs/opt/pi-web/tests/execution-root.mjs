import assert from 'node:assert/strict';
import { once } from 'node:events';

/* Run as host root with the owner's deployment environment; no model calls. */
const uid = Number(process.env.PI_WEB_WORKSPACE_UID);
const gid = Number(process.env.PI_WEB_WORKSPACE_GID);
const workspace = process.env.PI_WEB_WORKSPACE_PATH;
assert.equal(process.getuid(), 0);
process.setegid(gid);
process.seteuid(uid);
const { rootAvailable, rootEnabled, spawnAgent, restoreRuntimeOwnership } = await import('../server/execution.ts');
assert.equal(rootAvailable, true);
assert.equal(rootEnabled(false), false);
assert.equal(rootEnabled(true), true);
assert.equal(rootEnabled('true'), false);

async function check(root) {
  const script = `
    const fs = require('node:fs');
    const writable = p => { try { fs.writeFileSync(p, 'probe'); fs.unlinkSync(p); return true; } catch { return false; } };
    const readable = p => { try { fs.accessSync(p, fs.constants.R_OK); return true; } catch { return false; } };
    fs.writeSync(3, 'telemetry-ok');
    console.log(JSON.stringify({ uid: process.getuid(), gid: process.getgid(),
      own: writable(${JSON.stringify(workspace + '/rootfs/root/execution-probe')}),
      host: writable('/etc/pi-web-root-execution-probe'),
      rootHome: readable('/root/.ssh/config'),
      sibling: readable('/srv/pi-workspaces/curvelab/rootfs/etc/site-entry.json'),
      capabilities: fs.readFileSync('/proc/self/status', 'utf8').split('\\n').filter(l => /^(CapEff|CapBnd|NoNewPrivs):/.test(l))
    }));`;
  const child = spawnAgent(process.execPath, ['-e', script], {
    cwd: workspace + '/rootfs/opt', env: { ...process.env },
    stdio: ['ignore', 'pipe', 'pipe', 'pipe'], detached: true
  }, root);
  let out = '', err = '', telemetry = '';
  child.stdio[3].on('data', d => telemetry += d);
  child.stdout.on('data', d => out += d);
  child.stderr.on('data', d => err += d);
  const [code] = await once(child, 'close');
  assert.equal(code, 0, err);
  assert.equal(telemetry, 'telemetry-ok');
  return JSON.parse(out);
}
const ordinary = await check(false);
assert.equal(ordinary.uid, uid);
assert.equal(ordinary.own, true);
assert.equal(ordinary.host, false);
assert.equal(ordinary.rootHome, false);
assert.equal(ordinary.sibling, false);
assert.ok(ordinary.capabilities.includes('CapEff:\t0000000000000000'));
assert.ok(ordinary.capabilities.includes('CapBnd:\t0000000000000000'));
assert.ok(ordinary.capabilities.includes('NoNewPrivs:\t1'));
const admin = await check(true);
assert.equal(admin.uid, 0);
assert.equal(admin.host, true);
assert.equal(admin.rootHome, true);
assert.equal(admin.sibling, true);
restoreRuntimeOwnership([workspace + '/rootfs/root/.pi']);
assert.equal(process.geteuid(), uid);
console.log(JSON.stringify({ ordinary, admin }, null, 2));
console.log('Execution policy: ordinary sandbox and actual root passed; no model calls.');
