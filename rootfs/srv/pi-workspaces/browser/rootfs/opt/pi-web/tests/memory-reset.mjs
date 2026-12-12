import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import net from 'node:net';
import { once } from 'node:events';
import { spawn } from 'node:child_process';

const source = process.argv[2] || path.resolve(import.meta.dirname, '..');
const temp = fs.mkdtempSync('/tmp/nikita-native-fixture-');
let child;
let log = '';
try {
  const app = path.join(temp, 'app');
  fs.mkdirSync(app);
  for (const name of ['server', 'public', 'package.json', 'models.json']) fs.cpSync(path.join(source, name), path.join(app, name), { recursive: true });
  fs.symlinkSync(path.join(source, 'node_modules'), path.join(app, 'node_modules'));
  for (const name of ['data', 'sessions', 'home']) fs.mkdirSync(path.join(app, name));
  fs.writeFileSync(path.join(app, 'data/model.txt'), 'openai/gpt-6-astra');
  const runtime = path.join(temp, 'fake-runtime'); fs.mkdirSync(runtime);
  fs.writeFileSync(path.join(runtime, 'package.json'), JSON.stringify({ name: '@earendil-works/pi-coding-agent' }));
  fs.symlinkSync('/opt/pi-web-runtime/node_modules/@earendil-works/pi-coding-agent/dist', path.join(runtime, 'dist'));
  fs.symlinkSync('/opt/pi-web-runtime/node_modules/@earendil-works/pi-ai', path.join(temp, 'pi-ai'));
  const callsFile = path.join(temp, 'calls.jsonl');
  const bin = path.join(runtime, 'pi');
  fs.writeFileSync(bin, `#!${process.execPath}
const fs = require('fs'), path = require('path'), { randomUUID } = require('crypto');
const args = process.argv.slice(2), prompt = args.at(-1);
const memory = !args.includes('--no-session');
const id = memory ? args[args.indexOf('--session-id') + 1] : 'ephemeral';
const dir = memory ? args[args.indexOf('--session-dir') + 1] : null;
const file = memory ? path.join(dir, 'fixture_' + id + '.jsonl') : null;
const entries = file && fs.existsSync(file) ? fs.readFileSync(file, 'utf8').trim().split('\\n').map(JSON.parse) : [];
fs.appendFileSync(${JSON.stringify(callsFile)}, JSON.stringify({ args, priorUsers: entries.filter(e => e.message?.role === 'user').map(e => e.message.content), priorTools: entries.filter(e => e.message?.role === 'toolResult').length }) + '\\n');
if (memory) {
  if (!entries.length) entries.push({ type: 'session', version: 3, id, timestamp: new Date().toISOString(), cwd: process.cwd() });
  let parentId = entries.at(-1).type === 'session' ? null : entries.at(-1).id;
  const add = message => { const entry = { type: 'message', id: randomUUID().slice(0, 8), parentId, timestamp: new Date().toISOString(), message: { ...message, timestamp: Date.now() } }; entries.push(entry); parentId = entry.id; };
  const usage = { input: 100, output: 20, cacheRead: 30, cacheWrite: 0, totalTokens: 150, cost: { input: 0.001, output: 0.001, cacheRead: 0, cacheWrite: 0, total: 0.002 } };
  add({ role: 'user', content: [{ type: 'text', text: prompt }] });
  add({ role: 'assistant', content: [{ type: 'toolCall', id: 'tool-' + entries.length, name: 'bash', arguments: { command: 'fixture' } }], api: 'openai-responses', provider: 'openai', model: 'gpt-6-astra', stopReason: 'toolUse', usage });
  add({ role: 'toolResult', toolCallId: entries.at(-1).message.content[0].id, toolName: 'bash', content: [{ type: 'text', text: 'PERSISTENT_TOOL_SENTINEL' }], isError: false });
  add({ role: 'assistant', content: [{ type: 'text', text: 'MOCK ANSWER ' + prompt }], api: 'openai-responses', provider: 'openai', model: 'gpt-6-astra', stopReason: 'stop', usage });
  fs.writeFileSync(file, entries.map(JSON.stringify).join('\\n') + '\\n');
}
fs.writeSync(3, JSON.stringify({ type: 'context_usage', model: 'openai/gpt-6-astra', session: id, usage: { tokens: 150, contextWindow: 400000, percent: 0.0375 } }) + '\\n');
console.log(JSON.stringify({ type: 'message_update', assistantMessageEvent: { type: 'text_delta', delta: 'MOCK ANSWER ' + prompt } }));
if (prompt === 'BUSY PROBE') setTimeout(() => {}, 1200);
`, { mode: 0o755 });
  const listener = net.createServer().listen(0, '127.0.0.1'); await once(listener, 'listening');
  const port = listener.address().port; await new Promise(resolve => listener.close(resolve));
  const env = { ...process.env, PORT: String(port), HOME: path.join(app, 'home'), PI_CODING_AGENT_DIR: path.join(app, 'home/.pi/agent'), PI_WEB_ADMIN_ENABLED: '0', PI_WEB_PASSWORD: '', PI_WEB_PASSWORD_HASH: '', CURVELAB_PASSWORD: '', CURVELAB_PASSWORD_HASH: '', PI_WEB_AGENT_ROOT: app, PI_WEB_SESSIONS_DIR: path.join(app, 'sessions'), PI_WEB_PI_BIN: bin, PI_WEB_TOOL_ENVIRONMENT: '' };
  child = spawn(process.execPath, ['--import', 'tsx', 'server/main.ts'], { cwd: app, env, stdio: ['ignore', 'pipe', 'pipe'] });
  child.stdout.on('data', b => log += b); child.stderr.on('data', b => log += b);
  const origin = `http://127.0.0.1:${port}`;
  const get = async route => (await fetch(origin + route)).json();
  const post = (route, data) => fetch(origin + route, { method: 'POST', headers: { 'Content-Type': 'application/json', Origin: origin }, body: JSON.stringify(data) });
  for (let i = 0; i < 100; i++) { try { if ((await fetch(origin + '/api/settings')).ok) break; } catch {} await new Promise(r => setTimeout(r, 100)); }
  assert.equal(child.exitCode, null, log);
  const reset = await (await post('/api/chat/reset', {})).json();
  const id = reset.session;
  assert.match(id, /^[0-9a-f-]{36}$/);
  for (let i = 0; i < 7; i++) {
    const response = await post('/api/chat', { message: `QUESTION-${i}`, memory: true, root: false, expectedSession: id });
    const body = await response.text(); assert.equal(response.status, 200, body); assert.ok(body.includes('event: done'), body + log);
  }
  const calls = fs.readFileSync(callsFile, 'utf8').trim().split('\n').map(JSON.parse);
  assert.equal(calls.length, 7);
  for (let i = 0; i < calls.length; i++) {
    assert.ok(!calls[i].args.includes('--no-session'));
    assert.equal(calls[i].args[calls[i].args.indexOf('--session-id') + 1], id);
    assert.equal(calls[i].args.at(-1), `QUESTION-${i}`);
    assert.equal(calls[i].priorUsers.length, i);
    assert.equal(calls[i].priorTools, i);
  }
  assert.equal(calls[6].priorUsers[0][0].text, 'QUESTION-0', 'The first turn must survive beyond a five-message window');
  const nativeFile = path.join(app, 'sessions', `fixture_${id}.jsonl`);
  const usage = await get('/api/chat/usage');
  assert.equal(usage.ok, true, JSON.stringify(usage)); assert.equal(usage.session, id);
  assert.equal(usage.input, 1400); assert.equal(usage.output, 280); assert.equal(usage.cacheRead, 420); assert.equal(usage.turns, 14);
  assert.equal(usage.contextWindow, 400000, JSON.stringify(usage)); assert.ok(usage.context > 0, JSON.stringify(usage));
  const history = await get('/api/chat/history');
  const lastUser = history.messages.filter(m => m.role === 'me').at(-1);
  const deleted = await post('/api/chat/msg/delete', lastUser); assert.equal(deleted.status, 200, await deleted.clone().text());
  const deletion = await deleted.json(); assert.ok(!deletion.undoToken.startsWith('web-'));
  assert.ok(fs.readFileSync(nativeFile, 'utf8').includes('context_edit'));
  assert.equal((await post('/api/chat/msg/restore', { token: deletion.undoToken })).status, 200);
  const lastAgent = history.messages.filter(m => m.role === 'agent').at(-1);
  const deletedAgent = await post('/api/chat/msg/delete', lastAgent); assert.equal(deletedAgent.status, 200);
  const agentDeletion = await deletedAgent.json();
  assert.equal((await post('/api/chat/msg/restore', { token: agentDeletion.undoToken })).status, 200);
  assert.ok((await get('/api/chat/usage')).context > 0, 'Native projection must remain valid after restoring messages and tool groups');
  const before = fs.readFileSync(nativeFile, 'utf8');
  const noMemory = await post('/api/chat', { message: 'NO MEMORY PROBE', memory: false, root: false });
  assert.ok((await noMemory.text()).includes('event: done'));
  assert.equal(fs.readFileSync(nativeFile, 'utf8'), before);
  const latest = JSON.parse(fs.readFileSync(callsFile, 'utf8').trim().split('\n').at(-1));
  assert.ok(latest.args.includes('--no-session')); assert.equal(latest.args.at(-1), 'NO MEMORY PROBE');
  const fresh = await (await post('/api/chat/reset', {})).json(); assert.notEqual(fresh.session, id);
  const empty = await get('/api/chat/usage'); assert.equal(empty.input, 0); assert.equal(empty.turns, 0); assert.equal(empty.allTime.turns, 14);
  assert.equal((await get('/api/chat/history')).messages.length, 0);
  assert.ok(fs.existsSync(nativeFile));
  assert.equal((await post('/api/chat', { message: 'STALE PROBE', expectedSession: id })).status, 409);
  assert.equal((await post('/api/chat/open', { id })).status, 200);
  assert.equal((await get('/api/chat/history')).messages.filter(m => m.role === 'me').length, 7);
  child.kill(); await once(child, 'exit');
  child = spawn(process.execPath, ['--import', 'tsx', 'server/main.ts'], { cwd: app, env, stdio: ['ignore', 'pipe', 'pipe'] });
  child.stdout.on('data', b => log += b); child.stderr.on('data', b => log += b);
  for (let i = 0; i < 100; i++) { try { if ((await fetch(origin + '/api/settings')).ok) break; } catch {} await new Promise(r => setTimeout(r, 100)); }
  const resumedUsage = await get('/api/chat/usage');
  assert.equal(resumedUsage.session, id); assert.equal(resumedUsage.input, 1400);
  assert.ok(resumedUsage.context > 0, JSON.stringify(resumedUsage));
  assert.equal((await get('/api/chat/history')).messages.filter(m => m.role === 'me').length, 7);
  const busyRequest = post('/api/chat', { message: 'BUSY PROBE', memory: true, root: false });
  let busy;
  for (let i = 0; i < 40; i++) { busy = (await get('/api/chat/history')).active; if (busy) break; await new Promise(r => setTimeout(r, 20)); }
  assert.ok(busy);
  assert.equal((await post('/api/chat/reset', {})).status, 409);
  assert.equal((await post('/api/chat/wipe', {})).status, 409);
  assert.equal((await post('/api/settings', { memory: false })).status, 409, 'Memory reset must not rotate an active browser turn');
  assert.ok((await (await busyRequest).text()).includes('event: done'));
  const afterRestart = JSON.parse(fs.readFileSync(callsFile, 'utf8').trim().split('\n').at(-1));
  assert.equal(afterRestart.priorUsers.length, 7); assert.equal(afterRestart.priorTools, 7);
  const liveAgain = await get('/api/chat/usage'); assert.equal(liveAgain.contextWindow, 400000); assert.ok(liveAgain.context > 0);
  const oldSession = (await get('/api/chat/usage')).session;
  const memoryChange = async memory => {
    const response = await post('/api/settings', { memory });
    assert.equal(response.status, 200, await response.clone().text());
    return (await response.json()).settings;
  };
  const disabled = await memoryChange(false);
  const offSession = (await get('/api/chat/usage')).session;
  assert.notEqual(offSession, oldSession);
  assert.ok(disabled.memoryEpoch && disabled.memoryResetAt > 0);
  const offTurn = await post('/api/chat', { message: 'OFF IS EMPTY', memory: true, root: false });
  assert.ok((await offTurn.text()).includes('event: done'));
  let call = JSON.parse(fs.readFileSync(callsFile, 'utf8').trim().split('\n').at(-1));
  assert.ok(call.args.includes('--no-session'), 'Saved OFF must override stale request memory:true');
  const enabled = await memoryChange(true);
  assert.notEqual(enabled.memoryEpoch, disabled.memoryEpoch);
  const newSession = (await get('/api/chat/usage')).session;
  assert.notEqual(newSession, offSession);
  for (let i = 0; i < 2; i++) {
    const turn = await post('/api/chat', { message: 'FRESH-' + i, memory: true, root: false });
    assert.ok((await turn.text()).includes('event: done'));
    call = JSON.parse(fs.readFileSync(callsFile, 'utf8').trim().split('\n').at(-1));
    assert.equal(call.priorUsers.length, i, 'Old conversation must not reappear after enabling');
  }
  await memoryChange(true);
  assert.equal((await get('/api/chat/usage')).session, newSession, 'Same state must not reset again');
  assert.ok(fs.existsSync(nativeFile), 'Old native conversation remains available for deliberate Resume');
  console.log('PASS: native memory regressions; shared OFF has zero previous context despite stale client; ON creates fresh session/epoch, retains only new turns, repeated state does not reset; no provider calls.');
} catch (error) {
  console.error(log); throw error;
} finally {
  if (child && child.exitCode === null) { child.kill(); await once(child, 'exit'); }
  fs.rmSync(temp, { recursive: true, force: true });
}
