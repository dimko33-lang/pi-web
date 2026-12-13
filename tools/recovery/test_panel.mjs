import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import net from 'node:net';
import {randomUUID} from 'node:crypto';
import { once } from 'node:events';
import { spawn } from 'node:child_process';

const source = path.resolve(process.argv[2] || import.meta.dirname);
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
  // Simulate only authorization metadata inside this disposable copy. No owner socket or API call.
  const catalog = path.join(temp, 'catalog.py');
  fs.writeFileSync(catalog, `import json,sys\nassert sys.argv[1:]==['catalog']\nprint(json.dumps({'types':{'openai':'oauth'},'openaiChat':['gpt-6-astra','gpt-6.1-sol','gpt-6.3-astra']}))\n`);
  const models = path.join(app, 'server/models.ts');
  const code = fs.readFileSync(models, 'utf8');
  assert.ok(code.includes('/usr/local/lib/pi-owner-auth/client.py'));
  fs.writeFileSync(models,code.replace('/usr/local/lib/pi-owner-auth/client.py',catalog));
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
fs.writeSync(3, JSON.stringify({ type: 'context_usage', model:args[args.indexOf('--model')+1], session: id, usage: { tokens: 150, contextWindow: 272000, percent: 0.055 } }) + '\\n');
if(['Journal probe','Close tab probe','Stop probe'].includes(prompt)){
 console.log(JSON.stringify({type:'tool_execution_start',toolCallId:'x',toolName:'browser',args:{operation:'read',url:'https://example.org/study?ref=discard'}}));
 console.log(JSON.stringify({type:'tool_execution_end',toolCallId:'x',toolName:'browser',result:{content:[{type:'text',text:JSON.stringify({url:'https://example.org/study',text:'evidence-panel-200'})}]}}));
 if(prompt==='Journal probe') process.exitCode=9;
 else setTimeout(()=>console.log(JSON.stringify({type:'agent_settled'})),prompt==='Stop probe'?8000:1700);
} else console.log(JSON.stringify({type:'agent_settled'}));
console.log(JSON.stringify({ type: 'message_update', assistantMessageEvent: { type: 'text_delta', delta: 'MOCK ANSWER ' + prompt } }));
if (prompt === 'BUSY PROBE') setTimeout(() => {}, 1200);
`, { mode: 0o755 });
  const listener = net.createServer().listen(0, '127.0.0.1'); await once(listener, 'listening');
  const port = listener.address().port; await new Promise(resolve => listener.close(resolve));
  const env = { ...process.env, PORT: String(port), HOME: path.join(app, 'home'), PI_CODING_AGENT_DIR: path.join(app, 'home/.pi/agent'), PI_WEB_ADMIN_ENABLED: '0', PI_WEB_PASSWORD: randomUUID(), PI_WEB_PASSWORD_HASH: '', CURVELAB_PASSWORD: '', CURVELAB_PASSWORD_HASH: '', PI_WEB_AGENT_ROOT: app, PI_WEB_SESSIONS_DIR: path.join(app, 'sessions'), PI_WEB_PI_BIN: bin, PI_WEB_TOOL_ENVIRONMENT: '' };
  child = spawn(process.execPath, ['--import', 'tsx', 'server/main.ts'], { cwd: app, env, stdio: ['ignore', 'pipe', 'pipe'] });
  child.stdout.on('data', b => log += b); child.stderr.on('data', b => log += b);
  const origin = `http://127.0.0.1:${port}`;
  const authorize=async()=>{
    for (let i=0;i<100;i++) {
      let res;
      try {res=await fetch(origin+'/?key='+env.PI_WEB_PASSWORD,{redirect:'manual'});} catch {await new Promise(r=>setTimeout(r,100));continue;}
      assert.equal(res.status,302);return res.headers.get('set-cookie').split(';')[0];
    }
    throw Error('Fixture did not start');
  };
  let cookie=await authorize();
  const get = async route => (await fetch(origin + route,{headers:{cookie}})).json();
  const post = (route, data) => fetch(origin + route, { method: 'POST', headers: { cookie, 'Content-Type': 'application/json', Origin: origin }, body: JSON.stringify(data) });
  assert.equal(child.exitCode, null, log);
  const reset = await (await post('/api/chat/reset', {})).json();
  const id = reset.session;
  assert.match(id, /^[0-9a-f-]{36}$/);
  for (let i = 0; i < 7; i++) {
    const response = await post('/api/chat', { message: `QUESTION-${i}`, memory: i!==3, root: false, expectedSession: id });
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
  assert.equal(usage.contextWindow, 272000, JSON.stringify(usage)); assert.ok(usage.context > 0, JSON.stringify(usage));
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
  // The profile is authoritative; the stale client memory flag at turn 3 was ignored.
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
  cookie=await authorize();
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
  assert.ok((await (await busyRequest).text()).includes('event: done'));
  const afterRestart = JSON.parse(fs.readFileSync(callsFile, 'utf8').trim().split('\n').at(-1));
  assert.equal(afterRestart.priorUsers.length, 7); assert.equal(afterRestart.priorTools, 7);
  const liveAgain = await get('/api/chat/usage'); assert.equal(liveAgain.contextWindow, 272000); assert.ok(liveAgain.context > 0);
  console.log('PASS: native sessions, stale client memory flag, delete/undo, reset, Resume, restart and busy guards');
  const ask=async message=>(await post('/api/chat',{message,root:false,expectedSession:id})).text();
  await ask('Journal probe');
  const unauth=await fetch(origin+'/api/chat',{method:'POST',headers:{Origin:origin,'Content-Type':'application/json'},body:JSON.stringify({message:'/tasks'})});
  assert.equal(unauth.status,401);
  for (const phrase of ['Никит, команды!', 'Никитушка', 'Никитушка )))']) {
    const help=await ask(phrase);
    assert(help.includes('Руководство по обращению со мной') && help.includes('Никит, статус') && !help.includes('/resume'));
    assert(help.includes('М-м? 😊') && help.includes('Мной — по взаимной договорённости. 🌹'));
  }
  const list=await ask('Ника, задачи.');assert(list.includes('interrupted') && list.includes('Никит, продолжай '),list.slice(-500));
  const result=await ask('Ники, продолжай');assert(result.includes('evidence-panel-200'),result.slice(-1100));
  const last=JSON.parse(fs.readFileSync(callsFile,'utf8').trim().split('\n').at(-1));
  assert(last.args.includes('--no-session') && last.args.includes('--no-builtin-tools') && last.args.includes('--no-mcp'));
  assert.equal(last.args[last.args.indexOf('--tools')+1],'browser');
  assert(!last.args.at(-1).includes('discard') && !last.priorUsers.length);
  assert((await ask('/tasks')).includes('completed'));
  console.log('PASS: HTTP chat -> native event receipts -> interrupted task -> isolated browser-only recovery, no native history replay');
  const wait=async ready=>{
    for(let i=0;i<120;i++){if(await ready())return;await new Promise(r=>setTimeout(r,60));}
    throw Error('Timed out waiting for fixture');
  };
  const folder=path.join(app,'data','.research-tasks');
  const rows=()=>fs.readdirSync(folder).filter(id=>fs.existsSync(path.join(folder,id,'task.json')))
    .map(id=>JSON.parse(fs.readFileSync(path.join(folder,id,'task.json'),'utf8')));
  const active=()=>rows().some(r=>r.state==='active' && r.pages===1);
  const controller=new AbortController();
  const tab=await fetch(origin+'/api/chat',{method:'POST',signal:controller.signal,headers:{cookie,Origin:origin,'Content-Type':'application/json'},body:JSON.stringify({message:'Close tab probe',expectedSession:id,root:false})});
  assert.equal(tab.status,200);await wait(active);controller.abort();
  await wait(()=>rows().filter(r=>r.state==='completed').length===2);
  await wait(async()=>!(await get('/api/chat/history')).active);
  const running=ask('Stop probe');await wait(active);
  const cancel=await post('/api/chat/stop',{});assert.equal(cancel.status,200);await running;
  await wait(()=>rows().some(r=>r.state==='stopped'));
  const terminal=rows().find(r=>r.state==='stopped');assert((await ask('/resume '+terminal.id)).includes('Никит, задачи'));
  console.log('PASS: closing a tab does not cancel a running turn; authenticated HTTP Stop is terminal, no resume');
} catch (error) {
  console.error(log); throw error;
} finally {
  if (child && child.exitCode === null) { child.kill(); await once(child, 'exit'); }
  fs.rmSync(temp, { recursive: true, force: true });
}
