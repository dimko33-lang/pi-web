import assert from 'node:assert/strict';
import fs from 'node:fs/promises';

export async function checkNightOptics(editor, url) {
  const link = editor.locator('#openNightOpticsExample');
  assert.equal(await link.evaluate(a => a.href),url+'?example=night-optics');
  const pending = editor.waitForEvent('popup');
  await link.click();
  const page = await pending;
  page.setDefaultTimeout(7500);
  const requests = [], errors = [];
  page.on('request',r=>{ if (/\/api\/(watch|scene|presence)(?:[/?]|$)/.test(r.url())) requests.push(r.url()); });
  page.on('pageerror',e=>errors.push(e.message));
  const ready = () => page.locator('[data-outline-id="179"]').waitFor();
  const commit = async (field,value) => { await field.fill(value); await field.press('Enter'); };
  const outlines = () => page.locator('#canvas path[data-outline-id]').evaluateAll(els =>
    Object.fromEntries(els.map(e => [e.dataset.outlineId,e.getAttribute('d')])));
  try {
    await ready();
    assert.match(await page.title(),/Ночная оптика/);
    assert.equal(await page.evaluate(()=>window.opener),null);
    assert.equal(await page.locator('#btnLive').isDisabled(),true);
    const [json, svg] = await page.evaluate(()=>Promise.all(['json','svg'].map(async ext => {
      const r=await fetch('editor/examples/night-optics.'+ext);
      if (!r.ok) throw Error(`Missing ${ext}: ${r.status}`);
      return r.text();
    })));
    const {formulas} = JSON.parse(json);
    const a = formulas.find(o => o.kind === 'caustic');
    const before = await outlines();
    assert.equal(Object.keys(before).length,174);
    const compareSvg = async data => {
      const spec = await page.evaluate(data=>{
        const doc=new DOMParser().parseFromString(data,'image/svg+xml');
        const attrs=el=>['d','fill','stroke','stroke-width'].map(k=>el.getAttribute(k));
        return {
          blocked:doc.querySelectorAll('parsererror, image, text, foreignObject, style, script').length,
          paths:[...doc.querySelectorAll('path')].map(attrs),
          artwork:[...document.querySelectorAll('#canvas path[data-outline-id]')].map(attrs),
        };
      },data);
      assert.equal(spec.blocked,0);
      assert.deepEqual(spec.paths,spec.artwork);
    };
    await compareSvg(svg);
    await page.locator('#btnPanelRail').click();
    await page.locator('#btnLayers').click();
    await page.locator('#layerList').getByText(a.name,{exact:true}).click();
    const card = page.locator(`[data-dependent="${a.id}"]`);
    await commit(card.locator('[name="lightX"]'),String(a.lightX+5));
    const changed = await outlines();
    assert.deepEqual(Object.keys(before).filter(id=>before[id]!==changed[id]),[String(a.id)]);
    await page.locator('#railUndo').click();
    assert.deepEqual(await outlines(),before);
    await card.getByRole('button',{name:'Select source'}).click();
    await commit(page.locator(`[data-ellipse="${a.sourceId}"] .ryOut`),'196');
    const resized = await outlines();
    const dependants = formulas.filter(o=>o.sourceId===a.sourceId);
    assert.deepEqual(Object.keys(before).filter(id=>before[id]!==resized[id]),dependants.map(o=>String(o.id)));
    for (const [button,kind] of [['addEvolute','evolute'],['addInvolute','involute'],['addReflectionCaustic','caustic']]){
      await page.locator('#'+button).click();
      const spec = await page.evaluate(()=>state.formulas.at(-1));
      assert.equal(spec.kind,kind);
      assert.equal(spec.sourceId,a.sourceId);
      assert.equal(await page.locator(`[data-outline-id="${spec.id}"]`).count(),1);
      await page.locator(`[data-dependent="${spec.id}"]`).getByRole('button',{name:'Select source'}).click();
    }
    await page.locator('#fileLoad').setInputFiles({name:'night-optics.json',mimeType:'application/json',buffer:Buffer.from(json)});
    await page.waitForFunction(()=>state.formulas.length===174);
    assert.deepEqual(await outlines(),before);
    const download = page.waitForEvent('download');
    await page.locator('#railSvg').click();
    await compareSvg(await fs.readFile(await (await download).path(),'utf8'));
    await page.waitForFunction(()=>!autosaveTimer);
    await page.reload();
    await ready();
    assert.deepEqual(await outlines(),before);
    await page.setViewportSize({width:390,height:844});
    await page.locator('#btnFit').click();
    const inFrame = await page.locator('#canvas').evaluate(canvas=>{
      const v=canvas.viewBox.baseVal;
      return [...canvas.querySelectorAll('path[data-outline-id]')].every(e=>{
        const b=e.getBBox();
        return b.x>v.x && b.y>v.y && b.x+b.width<v.x+v.width && b.y+b.height<v.y+v.height;
      });
    });
    assert.equal(inFrame,true);
    assert.deepEqual(errors,[]);
    assert.deepEqual(requests,[]);
    console.log('PASS Night Optics: 174 paths, live source/light edits, create all tools, undo, SVG equivalence, JSON round-trip, isolated Library tab and narrow fit');
  } finally { await page.close(); }
}
