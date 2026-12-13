import assert from 'node:assert/strict';
import fs from 'node:fs/promises';

export async function checkTidal(source, editorUrl) {
  const url = editorUrl + '?example=tidal-observatory';
  const child = await source.context().newPage();
  let popup;
  const requests = [], errors = [];
  const monitor = p => {
    p.on('request', r => {
      if (/\/api\/(watch|scene|presence)(?:[/?]|$)/.test(r.url())) requests.push(r.url());
    });
    p.on('pageerror', e => errors.push(e.message));
    p.on('console', m => { if (m.type() === 'error') errors.push(m.text()); });
  };
  monitor(child);
  child.setDefaultTimeout(7500);
  const ready = p => p.locator('[data-outline-id="10"]').waitFor();
  const outlines = () => child.locator('#canvas path[data-outline-id]').evaluateAll(els => els.map(el => el.getAttribute('d')));
  const commit = async (field, value) => { await field.fill(value); await field.press('Enter'); };
  const layer = name => child.locator('#layerList').getByText(name, {exact:true});
  const download = async id => {
    const [file] = await Promise.all([child.waitForEvent('download'), child.locator(id).click()]);
    return fs.readFile(await file.path(), 'utf8');
  };
  try {
    await child.goto(url);
    await ready(child);
    assert.match(await child.title(), /Приливная обсерватория/);
    assert.equal(await child.locator('#btnLive').isDisabled(), true);
    assert.equal(await child.locator('#lensHeading').isHidden(), true);
    const paths = await outlines();
    assert.equal(paths.length, 9);
    const [master, stockSvg] = await child.evaluate(() => Promise.all(['json','svg'].map(ext =>
      fetch(`editor/examples/tidal-observatory.${ext}`).then(r => r.text()))));
    const layers = JSON.parse(master).formulas;
    assert.equal(layers[0].kind, 'clothoid');
    assert.ok(layers.slice(1).every(o => o.sourceId === layers[0].id));
    const compareSvg = async text => {
      const spec = await child.evaluate(text => {
        const doc = new DOMParser().parseFromString(text, 'image/svg+xml');
        const attrs = el => ['d','stroke','fill','stroke-width'].map(k => el.getAttribute(k));
        return {
          parsed: [...doc.querySelectorAll('path')].map(attrs),
          artwork: [...document.querySelectorAll('#canvas path[data-outline-id]')].map(attrs),
          bad: doc.querySelectorAll('parsererror, image, text, foreignObject, style, script').length,
        };
      }, text);
      assert.equal(spec.bad, 0);
      assert.deepEqual(spec.parsed, spec.artwork);
      assert.equal(spec.parsed[0][2], '#102a2e');
    };
    await compareSvg(stockSvg);
    await child.locator('#btnPanelRail').click();
    await child.locator('#btnLayers').click();
    await layer('Clo1').click();
    await commit(child.locator('[data-formula="1"] .k1Out'), '-0.0025');
    const updated = await outlines();
    assert.equal(updated.length, 9);
    assert.ok(updated.every((d,i) => d !== paths[i]), 'All dependants should change');
    await child.locator('#railUndo').click();
    assert.deepEqual(await outlines(), paths);
    await child.locator('#railRedo').click();
    assert.deepEqual(await outlines(), updated);

    const copper = layers.at(-1);
    await layer(copper.name).click();
    const card = child.locator(`[data-dependent="${copper.id}"]`);
    assert.match(await card.locator('.dependent-note').textContent(), /No-slip/);
    await commit(card.locator('[name="radius"]'), '30');
    const newRadius = await outlines();
    assert.deepEqual(newRadius.slice(0,-1), updated.slice(0,-1));
    assert.notEqual(newRadius.at(-1), updated.at(-1));
    await card.locator('[name="sourceId"]').selectOption('');
    assert.equal(await child.locator('[data-outline-id="10"]').count(), 0);
    assert.match(await card.locator('.dependent-note').textContent(), /Choose a source/);
    await card.locator('[name="sourceId"]').selectOption('1');
    assert.deepEqual(await outlines(), newRadius);
    const saved = JSON.parse(await download('#railSave'));
    assert.equal(saved.formulas[0].kappa1, -0.0025);
    assert.equal(saved.formulas.at(-1).radius, 30);
    assert.equal(saved.formulas.at(-1).sourceId, 1);
    await child.waitForFunction(() => JSON.parse(sceneStorage().getItem(AUTOSAVE_KEY))?.formulas.at(-1)?.radius === 30);
    await child.reload(); await ready(child);
    await child.locator("#btnPanelRail").click();
    assert.deepEqual(await outlines(), newRadius);

    await layer('Clo1').click();
    await child.locator('#addNormalOffset').click();
    const offsetCard = child.locator('[data-dependent="11"]');
    await commit(offsetCard.locator('[name="distance"]'), '46');
    assert.equal(await offsetCard.locator('[name="sourceId"]').inputValue(), '1');
    await offsetCard.getByRole('button', {name:'Select source'}).click();
    await child.locator('#addRollingTrace').click();
    const rollCard = child.locator('[data-dependent="12"]');
    assert.equal(await rollCard.locator('[name="sourceId"]').inputValue(), '1');
    assert.equal((await outlines()).length,11);
    await rollCard.getByRole('button', {name:'Select source'}).click();
    await child.locator('[data-formula="1"] .del').click();
    assert.equal((await outlines()).length,0);
    await child.locator('#railUndo').click();
    assert.equal((await outlines()).length,11);

    await child.locator('#fileLoad').setInputFiles({name:'tidal.json',mimeType:'application/json',buffer:Buffer.from(master)});
    await child.waitForFunction(() => objectById(1)?.kappa1 === -0.00172 && state.formulas.length === 10);
    assert.deepEqual(await outlines(), paths);
    await compareSvg(await download('#railSvg'));

    const tab = source.getByRole('tab', {name:'Library'});
    if (!await tab.isVisible()) await source.locator('#btnPanelRail').click();
    await tab.click();
    const link = source.locator('#openTidalExample');
    assert.equal(await link.evaluate(a => a.href),url);
    [popup] = await Promise.all([source.waitForEvent('popup'),link.click()]);
    monitor(popup);
    await ready(popup);
    assert.equal(popup.url(), url);
    assert.equal(await popup.evaluate(() => window.opener), null);
    assert.equal(await popup.evaluate(() => objectById(10).radius),23);
    await popup.setViewportSize({width:390,height:844});
    await popup.locator('#btnFit').click();
    assert.equal(await popup.locator('#canvas').evaluate(svg => {
      const view = svg.viewBox.baseVal;
      return [...svg.querySelectorAll('path[data-outline-id]')].every(el => {
        const b=el.getBBox();
        return b.x > view.x && b.y > view.y && b.x+b.width < view.x+view.width && b.y+b.height < view.y+view.height;
      });
    }), true);
    assert.deepEqual(requests, []);
    assert.deepEqual(errors, []);
    console.log('PASS Tidal: source edit recomputes 9 paths, undo/redo, generic creation and rebinding, deletion, draft, SVG/JSON, 390 px fit, Library tab isolation');
  } finally { await popup?.close(); await child.close(); }
}
