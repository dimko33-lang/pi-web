import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import net from 'node:net';
import { spawn } from 'node:child_process';
import { once } from 'node:events';

const root = path.resolve(import.meta.dirname, '..');
async function scenario(native) {
  const temp = fs.mkdtempSync(path.join(os.tmpdir(), 'pi-web-delete-'));
  fs.cpSync(path.join(root, 'server'), path.join(temp, 'server'), { recursive: true });
  fs.symlinkSync(path.join(root, 'node_modules'), path.join(temp, 'node_modules'), 'dir');
  fs.copyFileSync(path.join(root, 'models.json'), path.join(temp, 'models.json'));
  fs.writeFileSync(path.join(temp, 'package.json'), '{"type":"module"}');
  fs.mkdirSync(path.join(temp, 'data'));
  fs.mkdirSync(path.join(temp, 'sessions'));
  const id = 'deletion-fixture';
  const error = { role: 'agent', text: 'Error: No API key found for deepseek.\n\nUse /login to log into a provider', at: 1000, ...(native ? {} : { origin: 'server-error' }) };
  const real = { role: 'agent', text: 'Real model answer', at: 2000 };
  fs.writeFileSync(path.join(temp, 'data/current-session.txt'), id);
  fs.writeFileSync(path.join(temp, 'data/chat.json'), JSON.stringify({ session: id, messages: [error, real] }));
  const nativeFile = path.join(temp, 'sessions', `fixture_${id}.jsonl`);
  if (native) fs.writeFileSync(nativeFile, JSON.stringify({ type: 'session', id }) + '\n');
  const socket = net.createServer();
  socket.listen(0, '127.0.0.1');
  await once(socket, 'listening');
  const port = socket.address().port;
  await new Promise(resolve => socket.close(resolve));
  const child = spawn(process.execPath, ['--import', 'tsx', 'server/main.ts'], { cwd: temp, env: { ...process.env, PORT: String(port), PI_WEB_AGENT_ROOT: temp, PI_WEB_SESSIONS_DIR: path.join(temp, 'sessions'), PI_WEB_PASSWORD: '', PI_WEB_PASSWORD_HASH: '' }, stdio: ['ignore', 'pipe', 'pipe'] });
  const base = `http://127.0.0.1:${port}`;
  const post = async (route, data) => {
    const response = await fetch(base + route, { method: 'POST', headers: { 'Content-Type': 'application/json', Origin: base }, body: JSON.stringify(data) });
    return { code: response.status, body: await response.json() };
  };
  try {
    await once(child.stdout, 'data');
    let result = await post('/api/chat/msg/delete', { at: error.at, role: error.role });
    assert.equal(result.code, 200);
    assert.ok(result.body.undoToken.startsWith('web-'));
    const token = result.body.undoToken;
    assert.equal(JSON.parse(fs.readFileSync(path.join(temp, 'data/chat.json'))).messages.length, 1);
    if (native) assert.equal(fs.readFileSync(nativeFile, 'utf8').trim().split('\n').length, 1);
    result = await post('/api/chat/msg/restore', { token });
    assert.equal(result.code, 200);
    assert.equal(JSON.parse(fs.readFileSync(path.join(temp, 'data/chat.json'))).messages.length, 2);
    if (native) {
      result = await post('/api/chat/msg/delete', { at: real.at, role: real.role });
      assert.equal(result.code, 409, 'Real model rows must not fall back to UI deletion when matching fails');
    }
    result = await post('/api/chat/delete', { id });
    assert.equal(result.code, 200);
    assert.equal(result.body.activeDeleted, true);
    const saved = JSON.parse(fs.readFileSync(path.join(temp, 'data/chat.json')));
    assert.equal(saved.messages.length, 0);
    assert.notEqual(saved.session, id);
    assert.equal(fs.existsSync(nativeFile), false);
    result = await post('/api/chat/msg/restore', { token });
    assert.notEqual(result.code, 200);
  } finally {
    child.kill('SIGTERM');
    await once(child, 'exit');
    fs.rmSync(temp, { recursive: true, force: true });
  }
}
await scenario(false);
await scenario(true);
console.log('Deletion regressions: server notices, undo, orphan transcripts, real-message guard and active Resume deletion passed. No real conversations modified.');
