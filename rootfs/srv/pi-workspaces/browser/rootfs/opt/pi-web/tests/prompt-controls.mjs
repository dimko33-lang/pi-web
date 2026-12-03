import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import os from 'node:os';
import http from 'node:http';
import { spawn } from 'node:child_process';
const root = process.argv[2];
const temp = fs.mkdtempSync(path.join(os.tmpdir(), 'nikita-prompt-wire-'));
let payloads = [];
const server = http.createServer(async (req, res) => {
  const chunks = []; for await (const chunk of req) chunks.push(chunk);
  payloads.push(JSON.parse(Buffer.concat(chunks).toString('utf8')));
  res.writeHead(200, { 'Content-Type': 'text/event-stream' });
  const data = { id: 'fixture', object: 'chat.completion.chunk', created: 1, model: 'fixture', choices: [{ index: 0, delta: { role: 'assistant', content: 'Fixture answer' }, finish_reason: null }] };
  res.write('data: ' + JSON.stringify(data) + '\n\n');
  data.choices = [{ index: 0, delta: {}, finish_reason: 'stop' }];
  res.end('data: ' + JSON.stringify(data) + '\n\ndata: [DONE]\n\n');
});
await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
const probe = path.join(temp, 'fixture.ts');
fs.writeFileSync(probe, `export default function(pi) {
 pi.registerProvider('prompt-fixture', { api: 'openai-completions', baseUrl: 'http://127.0.0.1:${server.address().port}/v1', apiKey: 'not-a-real-key', models: [{ id: 'fixture', name: 'Fixture', reasoning: false, input: ['text'], cost: {input:0,output:0,cacheRead:0,cacheWrite:0}, contextWindow:128000, maxTokens:1024 }] });
}`);
const run = (env, args) => new Promise((resolve, reject) => {
 const child = spawn('/opt/pi-web-runtime/node_modules/.bin/pi', args, { cwd: temp, env, stdio: ['pipe','pipe','pipe'] });
 let log = ''; child.stdout.on('data', d => log += d); child.stderr.on('data', d => log += d);
 const timer = setTimeout(() => { child.kill('SIGKILL'); reject(Error('Fixture timeout: ' + log)); }, 20000);
 child.on('error', reject); child.on('exit', code => { clearTimeout(timer); assert.equal(code, 0, log); resolve(); }); child.stdin.end('CURRENT_FIXTURE');
});
try {
 const cases = [
  ...['owner','guest','channel','channel_owner','lightcone','debri','public_research'].map(role => ({role, tools:false, system:''})),
  {role:'public_research',tools:true,system:''},
  {role:'public_research',tools:true,system:'BASE_EXACT\n\nCHARACTER_EXACT\n\nCUSTOM_EXACT'},
  {role:'guest',tools:false,system:'CUSTOM_ONLY'},
  {role:'guest',tools:false,system:'./literal-not-a-file.md'},
  {role:'guest',tools:false,system:'\u4e00'.repeat(58000)},
 ];
 for (const [index, fixture] of cases.entries()) {
  const home=path.join(temp,'home-'+index);fs.mkdirSync(home);
  const systemFile=path.join(home,'system.txt');fs.writeFileSync(systemFile,fixture.system,{mode:0o600});
  const env={...process.env,HOME:home,PI_CODING_AGENT_DIR:path.join(home,'.pi/agent'),NIKITA_ROLE:fixture.role,NIKITA_SYSTEM_FILE:systemFile,NIKITA_TOOLS_ENABLED:fixture.tools?'1':'0',NIKITA_SOCKET:'/nonexistent-fixture',NIKITA_TOKEN:'fixture'};
  const args=['--print','--mode','json','--no-session','--provider','prompt-fixture','--model','fixture','--thinking','off','--no-extensions','--no-mcp','--no-skills','--no-prompt-templates','--no-context-files','--no-approve','--extension',path.join(root,'agent_tools.ts'),'--extension',probe,'--system-prompt','SHOULD_NOT_LEAK_BASE','--append-system-prompt','SHOULD_NOT_LEAK_APPEND'];
  if(!fixture.tools)args.push('--no-builtin-tools','--tools','');
  payloads=[];await run(env,args);assert.equal(payloads.length,1);
  const payload=payloads[0];
  const system=payload.messages.filter(m=>m.role==='system'||m.role==='developer').map(m=>m.content).join('\n\n');
  assert.ok(system === fixture.system, `System mismatch case ${index}: actual=${system.length}, expected=${fixture.system.length}, start=${JSON.stringify(system.slice(0,100))}, end=${JSON.stringify(system.slice(-100))}, nonfixture=${JSON.stringify([...system].filter(c=>c!==fixture.system[0]).slice(0,100))}, systemMessages=${payload.messages.filter(m=>m.role==='system'||m.role==='developer').length}`);
  assert.ok(!JSON.stringify(payload).includes('SHOULD_NOT_LEAK'));
  const tools=payload.tools||[];
  if(fixture.tools)assert.deepEqual(tools.map(t=>t.function.name).sort(),['web_search','web_read','lightcone_archive','generate_image'].sort());
  else assert.equal(tools.length,0);
  const current = payload.messages.at(-1).content;
  assert.equal(typeof current === 'string' ? current : current.map(part => part.text || '').join(''), 'CURRENT_FIXTURE');
 }
 console.log('PASS actual Pi CLI -> local HTTP provider: 12 wire payloads, exact/empty forced system, no fallback/cwd/appended leak, all7 roles tools-off/no schemas, tools-on role allowlist; no external provider calls.');
} finally { await new Promise(resolve=>server.close(resolve)); fs.rmSync(temp,{recursive:true,force:true}); }
