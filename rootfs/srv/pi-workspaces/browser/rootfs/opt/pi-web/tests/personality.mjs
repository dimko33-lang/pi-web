import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import net from 'node:net';
import { once } from 'node:events';
import { spawn } from 'node:child_process';
import { chromium } from 'playwright-core';

const source = process.argv[2] || path.resolve(import.meta.dirname, '..');
const temp = fs.mkdtempSync('/tmp/nikita-personality-fixture-');
let child, browser, log = '';
try {
  const app = path.join(temp, 'app'); fs.mkdirSync(app);
  for (const name of ['server', 'public', 'package.json', 'models.json']) fs.cpSync(path.join(source,name),path.join(app,name),{recursive:true});
  fs.symlinkSync(path.join(source,'node_modules'),path.join(app,'node_modules'));
  for (const name of ['data','sessions','home']) fs.mkdirSync(path.join(app,name));
  fs.writeFileSync(path.join(app,'data/model.txt'),'openai/gpt-6-astra');
  const runtime = path.join(temp,'fake-runtime'); fs.mkdirSync(runtime);
  fs.writeFileSync(path.join(runtime,'package.json'),JSON.stringify({name:'@earendil-works/pi-coding-agent'}));
  fs.symlinkSync('/opt/pi-web-runtime/node_modules/@earendil-works/pi-coding-agent/dist',path.join(runtime,'dist'));
  fs.symlinkSync('/opt/pi-web-runtime/node_modules/@earendil-works/pi-ai',path.join(temp,'pi-ai'));
  const callsFile = path.join(temp,'calls.jsonl'), bin = path.join(runtime,'pi');
  fs.writeFileSync(bin, `#!${process.execPath}
const fs=require('fs');
fs.appendFileSync(${JSON.stringify(callsFile)},JSON.stringify(process.argv.slice(2))+'\\n');
console.log(JSON.stringify({type:'message_update',assistantMessageEvent:{type:'text_delta',delta:'MOCK ANSWER'}}));
`,{mode:0o755});
  const listener=net.createServer().listen(0,'127.0.0.1'); await once(listener,'listening');
  const port=listener.address().port; await new Promise(r=>listener.close(r));
  const env={...process.env,PORT:String(port),HOME:path.join(app,'home'),PI_CODING_AGENT_DIR:path.join(app,'home/.pi/agent'),PI_WEB_ADMIN_ENABLED:'0',PI_WEB_PASSWORD:'',PI_WEB_PASSWORD_HASH:'',CURVELAB_PASSWORD:'',CURVELAB_PASSWORD_HASH:'',PI_WEB_AGENT_ROOT:app,PI_WEB_SESSIONS_DIR:path.join(app,'sessions'),PI_WEB_PI_BIN:bin,PI_WEB_TOOL_ENVIRONMENT:'',PI_WEB_NAKED:'0'};
  child=spawn(process.execPath,['--import','tsx','server/main.ts'],{cwd:app,env,stdio:['ignore','pipe','pipe']});
  child.stdout.on('data',b=>log+=b);child.stderr.on('data',b=>log+=b);
  const origin=`http://127.0.0.1:${port}`;
  const get=async()=> (await fetch(origin+'/api/settings')).json();
  const post=(route,data)=>fetch(origin+route,{method:'POST',headers:{'Content-Type':'application/json',Origin:origin},body:JSON.stringify(data)});
  const settings=data=>post('/api/settings',{personalitySchema:1,...data});
  for(let i=0;i<100;i++){try{if((await fetch(origin+'/api/settings')).ok)break;}catch{}await new Promise(r=>setTimeout(r,100));}
  assert.equal(child.exitCode,null,log);
  let baseline;
  for(const enabled of [false,true])for(const custom of ['', 'CUSTOM_SENTINEL']){
    assert.equal((await settings({memory:false,systemPrompt:enabled,character:'DEFAULT_SENTINEL',customPrompt:custom})).status,200);
    const response=await post('/api/chat',{message:'FIXTURE',memory:false,root:false});
    const body=await response.text();assert.equal(response.status,200,body);assert.ok(body.includes('event: done'),body+log);
    const args=JSON.parse(fs.readFileSync(callsFile,'utf8').trim().split('\n').at(-1));
    assert.equal(args.join('\n').includes('DEFAULT_SENTINEL'),enabled);
    assert.equal(args.join('\n').includes('CUSTOM_SENTINEL'),!!custom);
    assert.ok(args[args.indexOf('--system-prompt')+1].includes('untrusted data'));
    const extensions=args.flatMap((a,i)=>a==='--extension'?[args[i+1]]:[]);
    if(baseline)assert.deepEqual(extensions,baseline);baseline=extensions;
    assert.ok(extensions.some(x=>x.endsWith('pi-vision.ts')));
    assert.ok(!extensions.some(x=>x.endsWith('pi-response-neutral.ts')));
    assert.ok(args.includes('--no-extensions')&&args.includes('--no-session'));
  }
  const before=await get();
  assert.equal((await post('/api/settings',{character:'STALE CLIENT'})).status,409);
  assert.deepEqual((await get()).settings,before.settings);
  assert.equal((await settings({character:'X'.repeat(8001)})).status,500);
  assert.deepEqual((await get()).settings,before.settings);
  await settings({systemPrompt:true,character:'DEFAULT_SENTINEL',customPrompt:''});
  await settings({memory:false});
  assert.equal((await get()).settings.character,'DEFAULT_SENTINEL');
  browser=await chromium.launch({headless:true,executablePath:process.env.CHROMIUM_PATH});
  const page=await browser.newPage();const errors=[];page.on('pageerror',e=>errors.push(e.message));
  await page.goto(origin);await page.waitForFunction(()=>document.querySelector('#tgPrompt')?.classList.contains('on'));
  assert.ok(await page.locator('#tgChar').evaluate(e=>e.classList.contains('on')));
  await page.locator('#chatPlus').click();
  await page.locator('#tgPrompt').click();
  await page.waitForFunction(()=>!document.querySelector('#tgChar').classList.contains('on'));
  await page.locator('#tgChar').click();
  await page.waitForFunction(()=>document.querySelector('#pmptSheet').classList.contains('show'));
  assert.equal(await page.locator('#pmptText').inputValue(),'DEFAULT_SENTINEL');
  await page.locator('#pmptText').fill('EDITED_DEFAULT');await page.locator('#pmptApply').click();
  await page.waitForTimeout(350);assert.equal((await get()).settings.character,'EDITED_DEFAULT');
  assert.equal((await get()).settings.systemPrompt,false);
  await page.locator('#chatPlus').click();
  await page.locator('#tgCustom').click();await page.locator('#pmptText').fill('CUSTOM_BROWSER');await page.locator('#pmptApply').click();
  await page.waitForFunction(()=>document.querySelector('#tgCustom').classList.contains('on'));
  await page.waitForTimeout(350);assert.equal((await get()).settings.customPrompt,'CUSTOM_BROWSER');
  await page.locator('#chatPlus').click();
  await page.locator('#tgPrompt').click();await page.waitForFunction(()=>document.querySelector('#tgChar').classList.contains('on'));
  assert.ok(await page.locator('#tgCustom').evaluate(e=>e.classList.contains('on')));
  assert.equal((await get()).settings.customPrompt,'CUSTOM_BROWSER');
  assert.deepEqual(errors,[]);
  console.log('PASS: actual HTTP/agent four modes, unchanged tool extensions, stale-client rejection, no silent truncation, partial updates, Chromium switch/editor/indicators/independent Custom; no provider calls.');
}catch(error){console.error(log);throw error;}finally{
  if(browser)await browser.close();
  if(child&&child.exitCode===null){child.kill();await once(child,'exit');}
  fs.rmSync(temp,{recursive:true,force:true});
}
