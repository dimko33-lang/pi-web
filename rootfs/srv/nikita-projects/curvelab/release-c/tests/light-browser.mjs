import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';

// Standalone supplies a disposable authenticated server; no real user scenes.
export async function checkLight(source,url){
  const page=await source.context().newPage(),errors=[],traffic=[];
  page.setDefaultTimeout(7500);
  page.on('pageerror',e=>errors.push(e.message));
  page.on('console',m=>{if(m.type()==='error')errors.push(m.text());});
  page.on('request',req=>{if(req.url().includes('/api/'))traffic.push(req.url());});
  const click=selector=>page.locator(selector).click(),
    doc=()=>page.evaluate(()=>JSON.stringify(snapshotState())),
    marker=()=>page.evaluate(()=>document.querySelector('#lt-throw').outerHTML),
    set=x=>click(`[data-mm="${x}"]`);
  async function download(selector){
    const [download]=await Promise.all([page.waitForEvent('download'),click(selector)]);
    return readFile(await download.path(),'utf8');
  }
  try{
    const link=source.locator('#openVespers');
    assert.equal(await link.evaluate(a=>a.href),url+'?example=vespers');
    await page.goto(url+'?example=vespers');
    await page.locator('#lt-throw').waitFor();
    assert.equal(await page.locator('#btnLive').isDisabled(),true);
    const original=await doc(), opened=await marker();
    await set(60);assert.notEqual(await marker(),opened);
    await set(30);assert.equal(await page.locator('#lt-flash').getAttribute('opacity'),'0.6');
    await set(0);assert.equal(await marker(),opened);assert.equal(await doc(),original);
    await click('#ltScreen');
    const interlace=()=>page.evaluate(()=>[...document.querySelectorAll('#lt-throw use')].map(e=>e.outerHTML));
    const mask=await interlace();assert.equal(mask.length,6);
    const first=await marker();await set(48);assert.notEqual(await marker(),first);assert.deepEqual(await interlace(),mask);
    await click('#ltToggle');
    for(const id of ['A','B']){
      const actual=await download('#lt'+id),expected=await readFile(`public/editor/examples/vespers-${id}.svg`,'utf8');
      assert.equal(actual===expected,true,'plate differs from print master: '+id);
    }
    await page.selectOption('#ltMode','b');assert.equal(await page.locator('#lt-pose0').count(),1);
    await page.selectOption('#ltMode','line');await set(24);
    assert.equal(await page.locator('#lt-light2').getAttribute('opacity'),'1');
    await page.selectOption('#ltMode','art');
    const inspectSVG=()=>page.evaluate(()=>{
      const parsed=new DOMParser().parseFromString(buildSVG(),'image/svg+xml');
      return [parsed.querySelectorAll('parsererror, image, animate, script').length,!!parsed.getElementById('v-paneA'),parsed.querySelectorAll('#lt-throw use').length];
    });
    assert.deepEqual(await inspectSVG(),[0,true,6]);
    await page.locator('[data-key="petals"]').fill('16');
    assert.equal(await page.evaluate(()=>state.theatre.petals),16);
    await click('#railUndo');assert.equal(await doc(),original);
    await click('#railRedo');assert.equal(await page.evaluate(()=>state.theatre.petals),16);
    await click('#ltRemove');assert.equal(await page.locator('#lightLayer').count(),0);
    await click('#railUndo');assert.equal(await page.locator('#lightLayer').count(),1);
    await page.locator('#fileLoad').setInputFiles('public/editor/examples/vespers.json');
    await page.waitForFunction(()=>state.theatre?.petals===12);
    assert.deepEqual(await inspectSVG(),[0,true,6]);
    await page.waitForFunction(()=>JSON.parse(sceneStorage().getItem(AUTOSAVE_KEY))?.theatre?.petals===12);
    await page.reload();await page.locator('#lt-throw').waitFor();
    assert.equal(await page.inputValue('#ltSun'),'24');
    assert.equal(await page.evaluate(()=>state.theatre.petals),12);
    // The drawing is made of real source objects, not a clickable preview.
    assert.equal(await page.locator('#layerList [data-glass-id]').count(),1612);
    assert.equal(await page.locator('#glassOutlines [data-outline-id]').count(),1612);
    await click('#ltToggle');await page.selectOption('#ltMode','b');await click('#ltClose');
    await click('#ltEdit');assert.equal(await page.inputValue('#ltSun'),'0');
    await click('#ltZoom');
    const group='details[data-group="Left wing"]';
    await click(group+' summary');
    const edge=page.locator(group+' .layer-row').first();
    assert.equal(await edge.locator('.ly-name').textContent(),'Upper edge · 1');
    const id=Number(await edge.getAttribute('data-glass-id'));
    await edge.click();
    const shape=()=>page.evaluate(id=>[objectById(id).c2,document.querySelector('#v-west').innerHTML],id);
    const initial=await shape();
    const h=await page.locator(`[data-drag="curve-c2"][data-id="${id}"]`).boundingBox();
    const x=h.x+h.width/2,y=h.y+h.height/2;
    await page.mouse.move(x,y);await page.mouse.down();await page.mouse.move(x+18,y-45,{steps:2});await page.mouse.up();
    const edited=await shape();
    assert.notDeepEqual(edited[0],initial[0]);assert.notEqual(edited[1],initial[1]);
    assert.ok(await page.evaluate(()=>buildSVG().includes(document.querySelector('#v-west').innerHTML)));
    await click('#ltToggle');
    const changed=await download('#ltB');
    assert.notEqual(changed===await readFile('public/editor/examples/vespers-B.svg','utf8'),true);
    await click('#ltClose');await click('#railUndo');assert.deepEqual(await shape(),initial);
    await click('#railRedo');assert.deepEqual(await shape(),edited);
    await edge.locator('.ly-eye').click();
    assert.equal(await page.locator(`[data-outline-id="${id}"]`).count(),0);
    await click('#railUndo');assert.deepEqual(await shape(),edited);
    await click('#btnLayers');
    console.log('PASS native glass: 1612 editable spans, layer selection, handle drag, screen, plate, undo and visibility');
    // Unrelated input: expose ordinary editable, non-rectangular cubic strokes.
    await page.goto(url+'?example=gravitational-lens');await page.locator('[data-outline-id="20"]').waitFor();
    await click('#btnPanelRail');await click('#libraryTab');await click('#ltAdd');
    await page.locator('#lt-throw').waitFor();
    assert.equal(await page.locator('#lt-user path').count(),20);
    await page.selectOption('[data-key="motion"]','turn');
    const cubic=()=>page.locator('#lt-user path').first().getAttribute('d');
    const before=await cubic();
    await page.evaluate(()=>{pushHistory();state.curves[0].c1[0]+=19;render();});
    assert.notEqual(await cubic(),before);
    await click('#railUndo');assert.equal(await cubic(),before);
    await click('#ltRemove');assert.equal(await page.locator('#lightLayer').count(),0);
    await page.goto(url+'?example=vespers');await page.locator('#lt-throw').waitFor();
    await page.setViewportSize({width:390,height:844});
    await click('#ltZoom');await click('#ltToggle');
    const panel=await page.locator('#ltTools').boundingBox();assert.ok(panel.x>=0&&panel.x+panel.width<=390&&panel.y>=0);
    await page.selectOption('#ltMode','rays');await click('#ltClose');await set(60);
    assert.equal(await page.locator('#lt-rayMask').getAttribute('transform'),'translate(-2.5 0)');
    assert.deepEqual(traffic,[]);assert.deepEqual(errors,[]);
    console.log('PASS optical theatre: reversible projection, static plates, example isolation, linked strokes, history, mobile, JSON and SVG');
  }finally{await page.close();}
}
