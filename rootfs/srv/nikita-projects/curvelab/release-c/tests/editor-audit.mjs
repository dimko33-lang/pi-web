import { chromium } from 'playwright-core';
import fs from 'node:fs';
import assert from 'node:assert/strict';
const { renderEditorChrome } = await import('../server/editor-chrome.ts');
const browser = await chromium.launch({headless:true,args:['--no-sandbox']});
const page = await browser.newPage({viewport:{width:1440,height:1000}});
const errors=[];
page.on('pageerror', e=>errors.push(e.message));
page.on('console', m=>{if(m.type()==='error' && !m.text().includes('Failed to load resource')) errors.push(m.text());});
// All requests are intercepted: never read or modify the production scene.
await page.route('**/*', async route=>{
  const u=new URL(route.request().url());
  if(u.pathname==='/editor') return route.fulfill({contentType:'text/html',body:renderEditorChrome(fs.readFileSync(process.env.CURVELAB_HTML || 'project/curvelab.html','utf8'))});
  if(u.pathname==='/editor/chrome.css') return route.fulfill({contentType:'text/css',body:fs.readFileSync('public/editor/chrome.css','utf8')});
  if(u.pathname==='/editor/camera.js') return route.fulfill({contentType:'application/javascript',body:fs.readFileSync('public/editor/camera.js','utf8')});
  if(u.pathname==='/editor/selection-hover.js') return route.fulfill({contentType:'application/javascript',body:fs.readFileSync('public/editor/selection-hover.js','utf8')});
  if(u.pathname==='/editor/dependent-curves.js') return route.fulfill({contentType:'application/javascript',body:fs.readFileSync('public/editor/dependent-curves.js','utf8')});
  if(['/editor/light-theatre.js','/editor/examples/vespers.js','/editor/glass-curves.js','/editor/light-panel.js','/editor/light-panel.css'].includes(u.pathname))
    return route.fulfill({contentType:u.pathname.endsWith('.css')?'text/css':'application/javascript',body:fs.readFileSync('public'+u.pathname)});
  if(u.pathname==='/api/watch') return route.fulfill({contentType:'text/event-stream',body:': audit\n\n'});
  if(u.pathname.startsWith('/api/')) return route.fulfill({contentType:'application/json',body:JSON.stringify({ok:true,scene:null})});
  return route.fulfill({status:200,body:''});
});
const results=[];
const openIssues=[];
async function probe(name,fn){try{await fn();console.log('RESOLVED',name);}catch(e){openIssues.push({name,error:e.message});console.log('OPEN',name,e.message);}}
async function test(name, fn){try{await fn();results.push({name,pass:true});console.log('PASS',name);}catch(e){results.push({name,pass:false,error:e.message});console.log('FAIL',name,e.message);}}
try {
await page.goto('http://audit.local/editor');
await page.waitForSelector('#btnFullBackup[aria-label]:not([title])', {timeout: 8000});
await test('boot without JavaScript errors',async()=>assert.deepEqual(errors,[]));
await test('custom tool cards replace native tooltips and retain accessible names',async()=>{
 for(const [id,label] of [['btnFullBackup','Editor recovery'],['railSvg','Download SVG']]){
  const button=page.locator('#'+id);
  assert.equal(await button.getAttribute('title'),null);
  assert.ok(await button.getAttribute('aria-label'));
  await button.hover();
  await page.locator('#toolInfo.show').waitFor();
  assert.ok((await page.locator('#toolInfo').innerText()).includes(label));
  if(id==='btnFullBackup') await page.waitForTimeout(2200);
  assert.equal(await button.getAttribute('title'),null);
  await page.mouse.move(1000,40);
  assert.equal(await page.locator('#toolInfo.show').count(),0);
 }
 assert.equal(await page.locator('#hcSaved, #btnDownloadProject').count(), 0);
});
await test('object allocation survives a stale counter across types and links',async()=>{
 const result=await page.evaluate(()=>{
  resetScene();
  const ellipse=addEllipse(0,0,40,20,0);
  state.nextId=ellipse.id;
  const curve=addCurve([0,0],[10,20],[30,20],[40,0]);
  state.nextId=1;
  const circle=addCircle(100,0,20);
  const link=addLink(ellipse.id,'param',0,circle.id,'param',Math.PI);
  state.nextId=link.id;
  const clone=cloneObject(curve);
  const ids=[...allObjects(),...state.links].map(o=>o.id);
  return {unique:new Set(ids).size===ids.length,curveResolved:objectById(curve.id)===curve,cloneDistinct:clone.id!==curve.id};
 });
 assert.deepEqual(result,{unique:true,curveResolved:true,cloneDistinct:true});
});
await test('nested ellipse contour previews and selects the inner object',async()=>{
 const originalView=await page.evaluate(()=>({...state.view}));
 const setup=await page.evaluate(()=>{
  resetScene();clearHistory();setDrawTool('select');
  const inner=addEllipse(0,0,30,20,0),outer=addEllipse(0,0,100,80,0);
  fitView();render();
  const p=svg.createSVGPoint();p.x=30*Math.cos(0.8);p.y=20*Math.sin(0.8);
  const q=p.matrixTransform(svg.getScreenCTM());
  return {inner:inner.id,outer:outer.id,x:q.x,y:q.y};
 });
 await page.mouse.move(setup.x,setup.y);
 const hover=await page.evaluate(({x,y})=>({id:Number(document.elementFromPoint(x,y)?.closest('[data-id]')?.dataset.id),preview:!!svg.querySelector('[data-hover-preview]')}),setup);
 assert.equal(hover.id,setup.inner);assert.equal(hover.preview,true);
 await page.mouse.click(setup.x,setup.y);
 const selected=await page.evaluate(()=>state.ellipses.filter(o=>o.selected).map(o=>o.id));
 assert.deepEqual(selected,[setup.inner]);
 await page.evaluate(view=>{state.view=view;applyView();render();},originalView);
});
await test('every contour previews the same object selected by clicking',async()=>{
 const originalView=await page.evaluate(()=>({...state.view}));
 try {
  for(const kind of ['circle','ellipse','rect','rounded-rect','curve','corner','parabola','hyperbola','clothoid','user','link']){
   const target=await page.evaluate(kind=>{
    resetScene();clearHistory();setDrawTool('select');let o;
    if(kind==='circle')o=addCircle(0,0,50);
    else if(kind==='ellipse')o=addEllipse(0,0,60,35,0.4);
    else if(kind==='rect'||kind==='rounded-rect'){o=addRect(0,0,100,70);if(kind==='rounded-rect')o.rect.r=12;}
    else if(kind==='curve')o=addCurve([0,0],[30,-70],[70,70],[100,0]);
    else if(kind==='corner')o=addCorner(0,0,40,2);
    else if(kind==='link'){const a=addCircle(0,0,25),b=addCircle(180,30,25);o=addLink(a.id,'param',0,b.id,'param',Math.PI);}
    else o=addFormula(kind,[0,0],kind==='parabola'?{a:0.01,L:100}:kind==='hyperbola'?{a:25,b:15,T:1}:kind==='clothoid'?{L:150,kappa0:0,kappa1:0.01}:{expr:'30*sin(x/20)',xMin:-100,xMax:100});
    fitView();render();
    const node=svg.querySelector('[data-outline-id="'+o.id+'"]');if(!node)return {missing:true};
    const p=node.getPointAtLength(node.getTotalLength()*0.43).matrixTransform(node.getScreenCTM());
    return {id:o.id,x:p.x,y:p.y};
   },kind);
   assert.ok(!target.missing,kind+' has a rendered outline');
   await page.mouse.move(target.x,target.y);
   assert.equal(await page.locator('[data-hover-preview]').count(),1,kind+' previews');
   await page.mouse.click(target.x,target.y);
   assert.equal(await page.evaluate(id=>!!(objectById(id)||state.links.find(l=>l.id===id))?.selected,target.id),true,kind+' selects');
  }
 } finally {await page.evaluate(view=>{state.view=view;applyView();render();},originalView);}
});
await test('all primitive types render without invalid SVG',async()=>{
 const out=await page.evaluate(()=>{
  resetScene();clearHistory();
  addCircle(100,100,30);addEllipse(220,100,50,25,0.7);
  addRect(300,50,100,70);addCurve([50,250],[100,170],[180,330],[250,250]);
  addCorner(400,250,30,2);
  addFormula('parabola',[500,200],{a:0.01,L:100});
  addFormula('hyperbola',[600,200],{a:25,b:15,T:1});
  addFormula('clothoid',[100,400],{L:150,kappa0:0,kappa1:0.01});
  addFormula('user',[0,0],{expr:'sin(x)',xMin:-3,xMax:3});
  refreshPanels();render();
  return {n:allObjects().length,invalid:[...document.querySelectorAll('svg path')].some(p=>/NaN|Infinity|undefined/.test(p.getAttribute('d')||''))};
 });assert.equal(out.n,9);assert.equal(out.invalid,false);assert.deepEqual(errors,[]);
});
await test('all rounding types produce finite curves',async()=>{
 const bad=await page.evaluate(()=>{
  const bad=[];for(const type of ['arc','chamfer','quintic','septic','minE','minVar','clothoid','parabola','hyperbola','squircle']){
   const c={vertex:[0,0],dirA:[-1,0],dirB:[0,-1],R:30,n:3,type};
   try{const r=cornerRoundingByType(c);if(!r||!r.segs?.length||r.segs.flat(2).some(x=>!Number.isFinite(x)))bad.push(type);}catch(e){bad.push(type+': '+e.message);}
  }return bad;
 });assert.deepEqual(bad,[]);
});
await test('delete undo redo round-trip',async()=>{
 const r=await page.evaluate(()=>{clearHistory();const before=allObjects().length;for(const o of allObjects())o.selected=true;deleteSelected();const removed=allObjects().length;undo();const restored=allObjects().length;redo();return {before,removed,restored,after:allObjects().length};});
 assert.equal(r.removed,0);assert.equal(r.restored,r.before);assert.equal(r.after,0);
});
await test('clamp user domain retains positive interval at upper limit',async()=>{
 const r=await page.evaluate(()=>{const f={kind:'user',expr:'x',xMin:20,xMax:20};clampFormula(f);return f;});assert.ok(r.xMax>r.xMin,JSON.stringify(r));
});
await test('touch pointer release completes active drag and history gesture',async()=>{
 const r=await page.evaluate(()=>{beginGesture();drag={kind:'move'};touchPts.set(42,[0,0]);endDrag({pointerType:'touch',pointerId:42,type:'pointerup'});const r={drag:!!drag,gesture:history.gesture};drag=null;while(history.gesture)endGesture();return r;});assert.deepEqual(r,{drag:false,gesture:0});
});
await test('failed tiny draw does not add undo entry',async()=>{
 const r=await page.evaluate(()=>{clearHistory();drawDraft={tool:'rect',start:[0,0],cur:[0,0],selBefore:[]};endDrag({pointerId:1,type:'pointerup'});return history.undo.length;});assert.equal(r,0);
});
await test('autosave restores primitive ids and geometry',async()=>{
 const r=await page.evaluate(()=>{resetScene();addCircle(100,100,40);addEllipse(300,100,80,30,0.4);const before=JSON.stringify(sceneSnapshot().circles);writeAutosave();state.circles=[];const restored=restoreScene();return {restored,equal:before===JSON.stringify(state.circles),next:state.nextId,max:Math.max(...allObjects().map(o=>o.id))};});assert.ok(r.restored&&r.equal);assert.ok(r.next>r.max);
});
await test('cancelled draw preserves redo and creates no object',async()=>{
 const r=await page.evaluate(()=>{clearHistory();pushHistory();addCircle(0,0,20);undo();const n=allObjects().length;drawDraft={kind:'rect',start:[0,0],cur:[80,60],selBefore:[]};endDrag({type:'pointercancel',pointerId:1});return {same:allObjects().length===n,redo:history.redo.length,undo:history.undo.length};});assert.deepEqual(r,{same:true,redo:1,undo:0});
});
await test('deletion immediately updates local autosave',async()=>{
 const r=await page.evaluate(()=>{resetScene();const o=addCircle(0,0,20);writeAutosave();o.selected=true;deleteSelected();return JSON.parse(localStorage.getItem(AUTOSAVE_KEY)).circles.length;});assert.equal(r,0);
});
async function importScene(data){
 await page.locator('#fileLoad').setInputFiles({name:'audit.json',mimeType:'application/json',buffer:Buffer.from(JSON.stringify(data))});
 await page.waitForTimeout(100);
 return page.evaluate(()=>({circles:state.circles,ellipses:state.ellipses,curves:state.curves,formulas:state.formulas,links:state.links}));
}
await test('JSON import supports ellipse-only scene',async()=>{
 const r=await importScene({version:5,circles:[],ellipses:[{id:12,c:[50,60],rx:30,ry:20,angle:0.4}]});assert.equal(r.ellipses.length,1);assert.equal(r.ellipses[0].id,12);
});
await test('JSON import preserves user formulas',async()=>{
 const r=await importScene({version:5,circles:[],formulas:[{id:15,kind:'user',expr:'sin(x)',xMin:0,xMax:3}]});assert.equal(r.formulas.length,1);assert.equal(r.formulas[0].expr,'sin(x)');
});
await test('JSON import supports empty saved scene',async()=>{
 const r=await importScene({version:5,circles:[],curves:[],ellipses:[],corners:[],formulas:[],links:[]});assert.equal(r.formulas.length+r.ellipses.length+r.circles.length+r.curves.length,0);
});
await test('JSON import preserves detached and hidden flags',async()=>{
 const r=await importScene({version:5,circles:[{id:10,c:[0,0],r:20,detached:false,hidden:true}]});assert.equal(r.circles[0].detached,false);assert.equal(r.circles[0].hidden,true);
});
await test('formula range preserves zero endpoints',async()=>{
 const r=await page.evaluate(()=>formulaRange({kind:'user',xMin:0,xMax:3}));assert.deepEqual(r,[0,3]);
});
await test('symbolic expression derivatives and precedence',async()=>{
 const r=await page.evaluate(()=>{const a=buildUserExpr('-x^2','x'),b=buildUserExpr('sin(x)','x');return [a.f(2),a.f1(2),a.f2(2),b.f1(0),b.f3(0)];});assert.deepEqual(r,[-4,-4,-2,1,-1]);
});
await test('G1/G2/G3 links generate finite polynomials',async()=>{
 const r=await page.evaluate(()=>{resetScene();const a=addCircle(0,0,20),b=addCircle(200,100,30);const l=addLink(a.id,'param',0,b.id,'param',Math.PI);const out=[];for(const m of ['g1','g2','g3']){l.mode=m;const g=solveLink(l);out.push(!!g&&g.q.flat().every(Number.isFinite));}return out;});assert.deepEqual(r,[true,true,true]);
});
await test('pointer drawing, keyboard undo and redo',async()=>{
 await page.evaluate(()=>{resetScene();clearHistory();setDrawTool('rect');});
 const b=await page.locator('#canvas').boundingBox();
 assert.ok(b);const x=b.x+b.width*0.35,y=b.y+b.height*0.35;
 await page.mouse.move(x,y);await page.mouse.down();await page.mouse.move(x+120,y+90,{steps:6});await page.mouse.up();
 assert.equal(await page.evaluate(()=>state.curves.filter(isRect).length),1);
 await page.keyboard.press('Control+z');assert.equal(await page.evaluate(()=>allObjects().length),0);
 await page.keyboard.press('Control+Shift+z');assert.equal(await page.evaluate(()=>state.curves.filter(isRect).length),1);
});
await test('wheel zoom leaves document geometry unchanged',async()=>{
 const before=await page.evaluate(()=>{setDrawTool('select');return JSON.stringify(snapshotState());});
 await page.keyboard.down('Control');await page.mouse.wheel(0,-150);await page.keyboard.up('Control');
 await page.waitForTimeout(50);assert.equal(await page.evaluate(()=>JSON.stringify(snapshotState())),before);
});
await test('SVG and JSON export produce downloadable files',async()=>{
 for(const fn of ['downloadSVG','saveSceneToFile']){
  const waiting=page.waitForEvent('download');await page.evaluate(fn=>window[fn](),fn);const d=await waiting;const path=await d.path();const text=fs.readFileSync(path,'utf8');
  if(fn==='downloadSVG'){assert.ok(text.includes('<svg'));assert.ok(!/NaN|Infinity|undefined/.test(text));}
  else {const data=JSON.parse(text);assert.equal(data.version,5);assert.equal(data.curves.length,1);}
 }
});
await test('all primitive clone ids are unique and geometry is independent',async()=>{
 const r=await page.evaluate(()=>{resetScene();const source=[addCircle(10,20,30),addEllipse(50,60,40,20,0.2),addRect(100,100,80,40),addCurve([0,0],[20,0],[40,20],[60,20]),addCorner(200,100,20,3),addFormula('parabola',[300,100],{a:0.01,L:40})];const copies=source.map(cloneObject);const ids=copies.map(o=>o?.id);const old=source[0].c[0];copies[0].c[0]+=100;return {all:copies.every(Boolean),unique:new Set([...source.map(o=>o.id),...ids]).size===12,independent:source[0].c[0]===old};});assert.deepEqual(r,{all:true,unique:true,independent:true});
});
await test('rectangle radii are clamped to edge lengths',async()=>{
 const r=await page.evaluate(()=>{const o=addRect(0,0,80,40);setRectRadii(o,[100,100,100,100]);const r=rectRadii(o);return {valid:r.every(Number.isFinite)&&r.every(x=>x>=0),horizontal:r[0]+r[1]<=80+1e-8,vertical:r[1]+r[2]<=40+1e-8};});assert.deepEqual(r,{valid:true,horizontal:true,vertical:true});
});
await test('ellipse scaling keeps object and link anchors at transformed points',async()=>{
 const r=await page.evaluate(()=>{const failures=[];for(const [sx,sy] of [[1,1],[2,0.5],[-1,1],[-2,-3]]){
  const o=addEllipse(100,80,20,50,0.7);o.angleIn=0.4;o.angleOut=2.1;
  const l=addLink(o.id,'param',1.2,o.id,'param',2.5);
  const g=snapObjectGeom(o);const inputs=[o.angleIn,o.angleOut,l.aT,l.bT];const pts=inputs.map(t=>ellipsePoint(o,t));
  for(let frame=0;frame<3;frame++){
   restoreObjectGeom(o,g);scaleObjectAround(o,0,0,sx,sy);
   const out=[o.angleIn,o.angleOut,l.aT,l.bT].map(t=>ellipsePoint(o,t));
   if(out.some((p,i)=>Math.hypot(p[0]-pts[i][0]*sx,p[1]-pts[i][1]*sy)>1e-7)) failures.push([sx,sy,frame]);
  }
 }return failures;});assert.deepEqual(r,[]);
});
await test('moving rotated geometry translates its pivot and world points together',async()=>{
 const r=await page.evaluate(()=>{const o=addRect(0,0,80,40);o.rot=0.6;o.rotC=[40,20];const before=rotatePointAbout(o,o.p0);moveObjectBy(o,25,-10);const after=rotatePointAbout(o,o.p0);return [after[0]-before[0],after[1]-before[1],...o.rotC];});
 assert.ok(Math.abs(r[0]-25)<1e-8&&Math.abs(r[1]+10)<1e-8);assert.deepEqual(r.slice(2),[65,10]);
});
await test('SVG respects hidden objects and object rotation',async()=>{
 const r=await page.evaluate(()=>{resetScene();const c=addCircle(0,0,10);c.hidden=true;const cn=addCorner(100,0,20,3);cn.hidden=true;const o=addRect(0,0,80,40);o.rot=0.6;o.rotC=[40,20];const d=new DOMParser().parseFromString(buildSVG(),'image/svg+xml');return {circles:d.querySelectorAll('circle').length,paths:d.querySelectorAll('path').length,rotation:d.querySelector('path')?.getAttribute('transform')};});assert.equal(r.circles,0);assert.equal(r.paths,1);assert.ok(r.rotation?.startsWith('rotate('));
});
await test('formula chart uses analytic curvature and supports G3',async()=>{
 const r=await page.evaluate(()=>{resetScene();const f=addFormula('parabola',[0,0],{a:0.01,L:100});state.mode='g3';const s=sampleFormulaCurvature(f,200);updateChart();$('chartSel').value='formula:0';updateChart();return {length:s.length,k:s[100].k,dk:s[100].dk};});assert.equal(r.length,201);assert.ok(Math.abs(r.k-0.02)<1e-9);assert.equal(r.dk,0);
});
await test('locked curve endpoint and formula/link handles do not throw',async()=>{
 const r=await page.evaluate(()=>{
  function moveTo(x,y){const p=svg.createSVGPoint();p.x=x;p.y=y;const q=p.matrixTransform(svg.getScreenCTM());svg.dispatchEvent(new PointerEvent('pointermove',{clientX:q.x,clientY:q.y,pointerId:7,pointerType:'mouse',buttons:1}));}
  resetScene();clearHistory();const c=addCurve([0,0],[30,0],[70,0],[100,0]);c.lock=true;
  beginGesture();drag={kind:'curve-p3',part:'p3',id:c.id};moveTo(200,0);endDrag({type:'pointerup',pointerId:7});
  const length=c.p3[0]-c.p0[0];
  const f=addFormula('parabola',[0,0],{a:0.01,L:100});beginGesture();drag={kind:'formula-end-out',id:f.id};moveTo(150,0);endDrag({type:'pointerup',pointerId:7});
  const a=addCircle(0,0,20),b=addCircle(100,0,20),l=addLink(a.id,'param',0,b.id,'param',Math.PI);beginGesture();drag={kind:'link-end-a',id:l.id};moveTo(0,20);endDrag({type:'pointerup',pointerId:7});
  return {length,L:f.L,t:l.aT,gesture:history.gesture};
 });assert.ok(Math.abs(r.length-200)<1e-6);assert.ok(Math.abs(r.L-150)<1e-6);assert.ok(Math.abs(r.t-Math.PI/2)<0.02);assert.equal(r.gesture,0);
});
await test('duplicate-id JSON is rejected without changing document or history',async()=>{
 const before=await page.evaluate(()=>({snapshot:JSON.stringify(snapshotState()),undo:history.undo.length}));
 await importScene({version:5,circles:[{id:10,c:[0,0],r:20},{id:10,c:[100,0],r:20}]});
 const after=await page.evaluate(()=>({snapshot:JSON.stringify(snapshotState()),undo:history.undo.length}));assert.deepEqual(after,before);
});
await test('JSON import preserves aspect lock, rotation and opacity',async()=>{
 const r=await importScene({version:5,circles:[],ellipses:[{id:12,c:[0,0],rx:30,ry:20,lock:true,opacity:35,rot:0.4,rotC:[0,0]}]});assert.equal(r.ellipses[0].lock,true);assert.equal(r.ellipses[0].opacity,35);assert.equal(r.ellipses[0].rot,0.4);
});
await test('own scene event is ignored and foreign scene resets stale history',async()=>{
 await page.evaluate(()=>{clearTimeout(autosaveTimer);autosaveTimer=null;});
 const own=await page.evaluate(()=>clientId());
 let payload={author:own,scene:{circles:[{id:999,c:[1,2],r:20}],mode:'g2',tension:0.4}};
 await page.route('**/api/scene?*',r=>r.fulfill({contentType:'application/json',body:JSON.stringify(payload)}));
 const before=await page.evaluate(()=>JSON.stringify(snapshotState()));await page.evaluate(()=>loadRemoteScene());assert.equal(await page.evaluate(()=>JSON.stringify(snapshotState())),before);
 payload={...payload,author:'another-browser'};await page.evaluate(()=>loadRemoteScene());
 const r=await page.evaluate(()=>({id:state.circles[0].id,next:state.nextId,undo:history.undo.length,saved:JSON.parse(localStorage.getItem(AUTOSAVE_KEY)).circles[0].id}));assert.equal(r.id,999);assert.ok(r.next>999);assert.equal(r.undo,0);assert.equal(r.saved,999);
 await page.unroute('**/api/scene?*');
});
await test('in-flight autosave payload is immutable',async()=>{
 let posted=null;
 await page.route('**/api/scene/lead',async r=>{await new Promise(resolve=>setTimeout(resolve,80));await r.fulfill({contentType:'application/json',body:'{"ok":true}'});});
 await page.route('**/api/scene',async r=>{if(r.request().method()==='POST')posted=r.request().postDataJSON();await r.fulfill({contentType:'application/json',body:'{"ok":true}'});});
 await page.evaluate(()=>{clearTimeout(autosaveTimer);autosaveTimer=null;state.circles=[{id:1,c:[10,20],r:30}];writeAutosave();state.circles[0].c[0]=999;});
 await page.waitForTimeout(180);assert.equal(posted.scene.circles[0].c[0],10);
 await page.unroute('**/api/scene/lead');await page.unroute('**/api/scene');
});
await test('G2/G3 links satisfy endpoint curvature and curvature-derivative constraints',async()=>{
 const r=await page.evaluate(()=>{const a=addCircle(0,0,30),b=addCircle(220,80,45),l=addLink(a.id,'param',0,b.id,'param',Math.PI);const bad=[];for(const mode of ['g2','g3']){l.mode=mode;const g=solveLink(l);if(!g){bad.push(mode);continue;}for(const [t,k,dk] of [[0,g.kA,g.dkA],[1,g.kEnd,g.dkEnd]]){const jet=curveJet(g.q,t);if(Math.abs(jet.k-k)>1e-7)bad.push(mode+' k '+t);if(mode==='g3'){const v=curveEval(curveDeriv(g.q),t),acc=curveEval(curveDeriv(curveDeriv(g.q)),t),j=curveEval(curveDeriv(curveDeriv(curveDeriv(g.q))),t),speed=V.len(v);const actual=V.cross(v,j)/speed**4-3*V.cross(v,acc)*V.dot(v,acc)/speed**6;if(Math.abs(actual-dk)>1e-7)bad.push(mode+' dk '+t);}}}return bad;});assert.deepEqual(r,[]);
});
await test('rounding types remain finite for acute and obtuse corners',async()=>{
 const r=await page.evaluate(()=>{const bad=[];for(const type of ['arc','chamfer','quintic','septic','minE','minVar','clothoid','parabola','hyperbola','squircle'])for(const theta of [0.2,0.7,1.57,2.6,3.0]){const c={vertex:[0,0],dirA:[1,0],dirB:[Math.cos(theta),Math.sin(theta)],R:20,n:3,type};const g=cornerRoundingByType(c);if(!g||g.segs.flat(2).some(x=>!Number.isFinite(x)))bad.push([type,theta]);}return bad;});assert.deepEqual(r,[]);
});
await test('duplicated rectangle owns its corner settings and rotation pivot',async()=>{
 const r=await page.evaluate(()=>{const o=addRect(0,0,100,60);o.rot=0.4;o.rotC=[50,30];setRectRadii(o,[5,10,15,20]);const c=cloneObject(o);c.rect.cr[0]=40;c.rotC[0]=999;return [o.rect.cr[0],o.rotC[0]];});assert.deepEqual(r,[5,50]);
});
await test('selection duplication is one undoable operation',async()=>{
 const r=await page.evaluate(()=>{clearSelection();const o=addRect(0,0,100,60);o.selected=true;clearHistory();const before=allObjects().length;duplicateSelection();const during=allObjects().length;undo();return {before,during,after:allObjects().length};});assert.equal(r.during,r.before+1);assert.equal(r.after,r.before);
});
await test('uniform scaling transforms a rotated rectangle and its pivot',async()=>{
 const r=await page.evaluate(()=>{const o=addRect(0,0,80,40);o.rot=0.7;o.rotC=[40,20];const a=rotatePointAbout(o,o.p0);scaleObjectAround(o,0,0,2,2);const b=rotatePointAbout(o,o.p0);return Math.hypot(b[0]-a[0]*2,b[1]-a[1]*2);});assert.ok(r<1e-7);
});
await test('real selection-frame drag scales from a stable base and undo restores size',async()=>{
 const before=await page.evaluate(()=>{resetScene();clearHistory();setDrawTool('select');const v=state.view;const o=addRect(v.x+v.w*0.3,v.y+v.h*0.3,v.w*0.15,v.h*0.15);o.selected=true;refreshPanels();render();return {id:o.id,w:o.rect.w,h:o.rect.h};});
 const handle=page.locator('[data-drag="bbox"][data-corner="se"]').first();const b=await handle.boundingBox();assert.ok(b);
 await page.mouse.move(b.x+b.width/2,b.y+b.height/2);await page.mouse.down();await page.mouse.move(b.x+b.width/2+60,b.y+b.height/2+40,{steps:10});await page.mouse.up();
 const after=await page.evaluate(id=>{const o=objectById(id);return {w:o.rect.w,h:o.rect.h,gesture:history.gesture};},before.id);assert.ok(after.w>before.w&&after.h>before.h);assert.equal(after.gesture,0);
 await page.evaluate(()=>undo());const restored=await page.evaluate(id=>objectById(id).rect.w,before.id);assert.ok(Math.abs(restored-before.w)<1e-8);
});
await test('slow selection resize publishes its final geometry after release',async()=>{
 const posted=[];
 await page.route('**/api/scene',async route=>{
  if(route.request().method()==='POST') posted.push(route.request().postDataJSON().scene);
  await route.fulfill({contentType:'application/json',body:'{"ok":true,"scene":null}'});
 });
 try {
  const id=await page.evaluate(()=>{resetScene();clearHistory();setDrawTool('select');const v=state.view;const o=addRect(v.x+v.w*0.3,v.y+v.h*0.3,v.w*0.15,v.h*0.15);o.selected=true;refreshPanels();render();return o.id;});
  const b=await page.locator('[data-drag="bbox"][data-corner="se"]').first().boundingBox();assert.ok(b);
  const x=b.x+b.width/2,y=b.y+b.height/2;
  await page.mouse.move(x,y);await page.mouse.down();
  await page.mouse.move(x+20,y+15);await page.waitForTimeout(900);
  await page.mouse.move(x+100,y+70);await page.mouse.up();await page.waitForTimeout(900);
  const final=await page.evaluate(id=>objectById(id).rect.w,id);
  const remote=posted.at(-1)?.curves?.find(o=>o.id===id)?.rect.w;
  assert.equal(remote,final,'last published size must equal final local size');
 } finally { await page.unroute('**/api/scene'); }
});
await test('hidden corners and links have no hit targets in canvas or exported paths',async()=>{
 const r=await page.evaluate(()=>{resetScene();const a=addCircle(0,0,20),b=addCircle(100,0,20),l=addLink(a.id,'param',0,b.id,'param',Math.PI),cn=addCorner(150,50,20,3);l.hidden=true;cn.hidden=true;render();return {corner:!!svg.querySelector(`[data-id="${cn.id}"]`),link:!!svg.querySelector(`[data-id="${l.id}"]`),paths:new DOMParser().parseFromString(buildSVG(),'image/svg+xml').querySelectorAll('path').length};});assert.deepEqual(r,{corner:false,link:false,paths:0});
});
await test('cross-origin bridge messages cannot clear the scene',async()=>{
 const r=await page.evaluate(()=>{const before=JSON.stringify(snapshotState());window.dispatchEvent(new MessageEvent('message',{origin:'https://untrusted.example',source:window,data:{curvelab:'clear'}}));return before===JSON.stringify(snapshotState());});assert.equal(r,true);
});
await test('reload recovers local scene when no shared scene is available',async()=>{
 await page.evaluate(()=>{resetScene();addCircle(123,456,30);writeAutosave();});await page.reload();await page.waitForTimeout(250);
 const r=await page.evaluate(()=>state.circles.map(o=>o.c));assert.deepEqual(r,[[123,456]]);
});
await test('slow startup response cannot overwrite an edit made after boot',async()=>{
 await page.route('**/api/scene',async r=>{if(r.request().method()==='GET')await new Promise(resolve=>setTimeout(resolve,250));await r.fulfill({contentType:'application/json',body:JSON.stringify({scene:{circles:[{id:888,c:[0,0],r:20}],mode:'g2',tension:0.4}})});});
 // DOMContentLoaded can precede the animation frame that restores the local draft.
 const startup = page.waitForRequest(r => r.method() === 'GET' && new URL(r.url()).pathname === '/api/scene');
 await page.reload({waitUntil:'domcontentloaded'});await startup;
 await page.evaluate(()=>addCircle(999,999,20));await page.waitForTimeout(400);
 assert.equal(await page.evaluate(()=>state.circles.some(o=>o.c[0]===999)),true);assert.equal(await page.evaluate(()=>state.circles.some(o=>o.id===888)),false);
 await page.unroute('**/api/scene');
});
await test('empty shared scene is authoritative on reload',async()=>{
 await page.route('**/api/scene',r=>r.fulfill({contentType:'application/json',body:JSON.stringify({scene:{circles:[],curves:[],ellipses:[],corners:[],formulas:[],links:[],mode:'g2',tension:0.4}})}));
 await page.reload();await page.waitForTimeout(250);assert.equal(await page.evaluate(()=>allObjects().length),0);await page.unroute('**/api/scene');
});
await test('formula library supports add, update, merge, reload and removal',async()=>{
 const r=await page.evaluate(()=>{state.formulaLibrary=[];state.nextLibId=1;const a=libraryUpsert('audit','x^2',-2,2),b=libraryUpsert('audit','sin(x)',-3,3);const m=libraryMerge([{name:'second',expr:'cos(x)',xMin:0,xMax:2}]);const id=state.formulaLibrary[0].id;loadLibrary();const n=state.formulaLibrary.length,removed=libraryRemove(id);return {a,b,added:m.added,n,removed};});assert.deepEqual(r,{a:'added',b:'updated',added:1,n:2,removed:true});
});
await test('formula library rejects collapsed and nonfinite domain bounds',async()=>{
 const r=await page.evaluate(()=>{libraryUpsert('edge','x',20,20);libraryUpsert('nan','x',NaN,Infinity);const a=normalizeLibEntry({name:'normalized',expr:'x',xMin:20,xMax:20},99);return [a,...state.formulaLibrary].every(e=>Number.isFinite(e.xMin)&&Number.isFinite(e.xMax)&&e.xMax>e.xMin);});assert.equal(r,true);
});
await test('no runtime errors across tested operations',async()=>assert.deepEqual(errors,[]));
// These probes document known architectural defects, separately from passing regressions.
await probe('rotated curve link anchors remain in unrotated coordinates',async()=>{
 const r=await page.evaluate(()=>{const o=addCurve([0,0],[20,0],[80,40],[100,40]);o.rot=0.7;o.rotC=[50,20];const wanted=rotatePointAbout(o,o.p0),actual=linkAnchor(o,'start').P;return Math.hypot(actual[0]-wanted[0],actual[1]-wanted[1]);});assert.ok(r<1e-7,`anchor error ${r}`);
});
await probe('user formula translation does not move its evaluated geometry',async()=>{
 const r=await page.evaluate(()=>{const f=addFormula('user',[0,0],{expr:'x^2',xMin:-2,xMax:2});const a=userPoint(f,1);moveObjectBy(f,50,30);const b=userPoint(f,1);return [b[0]-a[0],b[1]-a[1]];});assert.deepEqual(r,[50,30]);
});
await probe('rotated parabola does not support world-axis anisotropic scaling',async()=>{
 const r=await page.evaluate(()=>{const f=addFormula('parabola',[0,0],{a:0.01,L:100,angle:0.7});const before=formulaPoint(f,30);scaleObjectAround(f,0,0,2,0.5);const after=formulaPoint(f,60);return Math.hypot(after[0]-before[0]*2,after[1]-before[1]*0.5);});assert.ok(r<1e-7,`point error ${r}`);
});
await test('clothoid reflection transforms its tangent and curvature',async()=>{
 const r=await page.evaluate(()=>{const f=addFormula('clothoid',[0,0],{theta0:0.4,L:100,kappa0:0.002,kappa1:0.01});const a=clothoidPoint(f,50);scaleObjectAround(f,0,0,-1,1);const b=clothoidPoint(f,50);return Math.hypot(b[0]+a[0],b[1]-a[1]);});assert.ok(r<1e-7,`point error ${r}`);
});
await probe('rotated rectangle nonuniform scaling does not transform world geometry',async()=>{
 const r=await page.evaluate(()=>{const o=addRect(0,0,80,40);o.rot=0.7;o.rotC=[40,20];const a=rotatePointAbout(o,o.p0);scaleObjectAround(o,0,0,2,0.5);const b=rotatePointAbout(o,o.p0);return Math.hypot(b[0]-2*a[0],b[1]-0.5*a[1]);});assert.ok(r<1e-7,`point error ${r}`);
});
await test('rectangle reflection exchanges per-corner radii',async()=>{
 const r=await page.evaluate(()=>{const o=addRect(0,0,200,100);setRectRadii(o,[5,10,15,20]);scaleObjectAround(o,0,0,-1,1);return rectRadiiRaw(o);});assert.deepEqual(r,[10,5,20,15]);
});
await probe('clothoid nonuniform scaling is only an approximation',async()=>{
 const r=await page.evaluate(()=>{const f=addFormula('clothoid',[0,0],{theta0:0.4,L:100,kappa0:0.002,kappa1:0.01});const a=clothoidPoint(f,50);scaleObjectAround(f,0,0,2,0.5);const b=clothoidPoint(f,62.5);return Math.hypot(b[0]-2*a[0],b[1]-0.5*a[1]);});assert.ok(r<1e-7,`point error ${r}`);
});
await probe('user formula vertical scaling is ignored',async()=>{
 const r=await page.evaluate(()=>{const f=addFormula('user',[0,0],{expr:'x^2',xMin:-2,xMax:2});const a=userPoint(f,1);scaleObjectAround(f,0,0,1,2);const b=userPoint(f,1);return Math.hypot(b[0]-a[0],b[1]-2*a[1]);});assert.ok(r<1e-7,`point error ${r}`);
});
} finally {await browser.close();fs.writeFileSync('/tmp/curvelab-audit-results.json',JSON.stringify(results,null,2));fs.writeFileSync('/tmp/curvelab-open-issues.json',JSON.stringify(openIssues,null,2));}
if(results.some(r=>!r.pass))process.exitCode=1;
