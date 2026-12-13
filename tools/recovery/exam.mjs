// Exercise the real editor, with every network request intercepted. No server, original or shared scene writes.
import fs from 'node:fs';
import path from 'node:path';
import { chromium } from 'playwright-core';
import { renderEditorChrome } from './server/editor-chrome.ts';
const html=fs.readFileSync(process.argv[2],'utf8');
const assets=path.resolve(import.meta.dirname,'./public');
const browser=await chromium.launch({headless:true});
try {
 const page=await browser.newPage({viewport:{width:1440,height:1000},serviceWorkers:'block'});
 const errors=[];page.on('pageerror',err=>errors.push(err.message));
 await page.route('**/*',async r=>{
   const {pathname}=new URL(r.request().url());
   if(pathname==='/editor')return r.fulfill({contentType:'text/html',body:renderEditorChrome(html)});
   if(/^\/editor\/[\w./-]+\.(js|css)$/.test(pathname)&&!pathname.includes('..')&&fs.existsSync(assets+pathname))return r.fulfill({path:assets+pathname});
   if(pathname==='/api/watch')return r.fulfill({contentType:'text/event-stream',body:': test\n\n'});
   if(pathname.startsWith('/api/')) return r.fulfill({contentType:'application/json',body:JSON.stringify({ok:true,scene:null})});
   return r.fulfill({status:200,body:''});
 });
 await page.goto('http://offline.test/editor');await page.waitForTimeout(140);
 const result=await page.evaluate(tests=>{
   const out={};
   if(tests.includes('angles')){
     resetScene();const a=addCircle(-180,0,80),b=addCircle(185,60,55);
     a.angleOut=0;b.angleIn=Math.PI;
     const pairs=[[0,Math.PI],[.45,Math.PI-.3],[-.65,Math.PI+.35]];
     out.angles={pairs,costs:pairs.map(([x,y])=>blendCost(a,b,x,y)),
       reference:pairs.map(([x,y])=>blendCost({...a,angleOut:x},{...b,angleIn:y},x,y))};
   }
   if(tests.includes('wheel')){
     resetScene();const c=addCircle(0,0,80);state.view={x:-500,y:-400,w:1000,h:800};render();
     const p=svg.createSVGPoint(),q=p.matrixTransform(svg.getScreenCTM());
     const tick=()=>svg.dispatchEvent(new WheelEvent('wheel',{clientX:q.x,clientY:q.y,ctrlKey:true,deltaY:-1,bubbles:true,cancelable:true}));
     const sample=()=>[c.r, state.view.w];const initial=sample();tick();const visible=sample();c.hidden=true;render();tick();
     out.wheel=[initial,visible,sample()];
   }
   return out;
 },process.argv.slice(3));
 if(errors.length)throw Error(errors.join('\n'));
 console.log(JSON.stringify(result));
} finally { await browser.close(); }
