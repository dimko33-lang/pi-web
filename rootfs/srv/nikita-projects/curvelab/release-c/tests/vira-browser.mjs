import assert from 'node:assert/strict';
import fs from 'node:fs/promises';

// Exercise the real Library link and file controls against an isolated server.
export async function checkVira(source, editorUrl) {
  const context = source.context();
  const url = editorUrl + '?example=vira';
  const watch = [];
  const errors = [];
  let page;
  const ready = p => p.locator('[data-outline-id="21"]').waitFor();
  const original = () => source.evaluate(() => [snapshotState(), localStorage.getItem('curvelab.standalone.scene.v1')]);
  const sharedBefore = await original();
  function monitor(p) {
    p.on('pageerror', e => errors.push(e.message));
    p.on('request', r => {
      if (/\/api\/(watch|scene|presence)(?:[/?]|$)/.test(r.url())) watch.push(r.url());
    });
  }
  const child = await context.newPage();
  child.setDefaultTimeout(7500);
  monitor(child);
  try {
    await child.goto(url);
    await ready(child);
    assert.match(await child.title(), /ВИРА \/ VIRA/);
    assert.equal(await child.locator('#btnLive').isDisabled(), true);
    assert.equal(await child.locator('#lensHeading').isHidden(), true);
    assert.equal(await child.locator('#lensFooter').isHidden(), true);
    const specimen = await child.evaluate(async () => {
      const [master, svgText] = await Promise.all(['json', 'svg'].map(ext => fetch('editor/examples/vira.' + ext).then(r => r.text())));
      const parse = text => new DOMParser().parseFromString(text, 'image/svg+xml');
      const file = parse(svgText), exported = parse(buildSVG());
      const paths = doc => [...doc.querySelectorAll('path')].map(p => p.getAttribute('d'));
      const shapes = [...state.curves, ...state.formulas, ...state.links];
      const fileColors = [...file.querySelectorAll('path')].map(p => p.getAttribute('stroke'));
      const formulaKinds = state.formulas.map(f => f.kind);
      // Compare tangent, curvature and (for G3) its arc-length derivative at both ends.
      const matching = state.links.every(l => {
        const {q} = solveLink(l);
        return [0,1].every(t => {
          const anchor = t ? linkAnchor(objectById(l.bId), l.bSide, l.bT) : linkAnchor(objectById(l.aId), l.aSide, l.aT);
          const jet = curveJet(q, t);
          const jerk = curveEval(curveDeriv(curveDeriv(curveDeriv(q))), t);
          const dk = V.cross(jet.v, jerk) / jet.speed ** 4 - 3 * jet.k * V.dot(jet.v, jet.a) / jet.speed ** 3;
          const sense = V.dot(jet.T, anchor.T) < 0 ? -1 : 1;
          return V.len(V.sub(jet.p, anchor.P)) < 1e-8 && Math.abs(V.cross(jet.T, anchor.T)) < 1e-8 &&
            Math.abs(jet.k - sense * anchor.k) < 1e-8 && (l.mode !== 'g3' || Math.abs(dk - anchor.dk) < 1e-8);
        });
      });
      const pulse = state.formulas.at(-1);
      const symmetry = [0,.25,.5,.75,1].every(t => {
        const [p,q] = state.formulas.slice(0,2).map(f => formulaJet(f, t*f.L).P);
        return Math.hypot(p[0]+q[0], p[1]+q[1]-302) < 1e-7;
      });
      const exportView = file.documentElement.getAttribute('viewBox');
      const [x,y,w,h] = exportView.split(' ').map(Number);
      const fits = shapes.every(shape => {
        const b = document.querySelector(`[data-outline-id="${shape.id}"]`).getBBox();
        return b.x > x && b.y > y && b.x+b.width < x+w && b.y+b.height < y+h;
      });
      const outlineColors = shapes.map(o => document.querySelector(`[data-outline-id="${o.id}"]`).getAttribute('stroke'));
      return { master, paths: paths(file), exported: paths(exported), fileColors, outlineColors, formulaKinds,
        matching, symmetry, fits, pulse: formulaJet(pulse, 0).P,
        linkModes: state.links.map(l => l.mode), bad: file.querySelectorAll('parsererror, image, text, foreignObject, style, script').length };
    });
    assert.deepEqual(specimen.formulaKinds, ['clothoid', 'clothoid', 'user']);
    assert.deepEqual(specimen.linkModes, ['g3','g2','g3','g3','g2']);
    assert.ok(specimen.matching && specimen.symmetry && specimen.fits);
    assert.deepEqual(specimen.pulse, [0,134]);
    assert.equal(specimen.bad, 0);
    assert.equal(specimen.paths.length, 22);
    assert.deepEqual(specimen.paths, specimen.exported);
    assert.deepEqual(specimen.fileColors, specimen.outlineColors);

    const arm = child.locator('[data-outline-id="1"]');
    const originalArm = await arm.getAttribute('d');
    const readArm = () => child.evaluate(() => objectById(1)?.L);
    await child.locator('#btnPanelRail').click();
    await child.locator('#btnLayers').click();
    const layer = name => child.locator('#layerList').getByText(name, { exact: true });
    await layer('Clo1').click();
    const length = child.locator('#formulaList [data-formula="1"] .LOut');
    await length.fill('401'); await length.press('Enter');
    assert.equal(await readArm(), 401);
    assert.notEqual(await arm.getAttribute('d'), originalArm);
    await child.locator('#railUndo').click();
    assert.equal(await readArm(), 381);
    assert.equal(await arm.getAttribute('d'), originalArm);
    await child.locator('#railRedo').click();
    assert.equal(await readArm(), 401);

    await layer('Blend10').click();
    const setting = child.locator('#linkList [data-linkcard="10"] [data-lmode="g2"]');
    await setting.click();
    const mode = () => child.evaluate(() => state.links.find(l => l.id === 10)?.mode);
    assert.equal(await mode(), 'g2');
    const saved = await Promise.all([child.waitForEvent('download'), child.locator('#railSave').click()]).then(([d]) => d);
    const copy = JSON.parse(await fs.readFile(await saved.path(), 'utf8'));
    assert.equal(copy.formulas[0].L, 401);
    assert.equal(copy.links[0].mode, 'g2');
    await child.evaluate(() => sessionStorage.setItem('curvelab.example.gravitational-lens', 'lens draft sentinel'));
    await child.waitForFunction(() => JSON.parse(sceneStorage().getItem(AUTOSAVE_KEY))?.links[0]?.mode === 'g2');
    await child.reload(); await ready(child);
    assert.equal(await readArm(), 401);
    assert.equal(await mode(), 'g2');
    assert.equal(await child.evaluate(() => sessionStorage.getItem('curvelab.example.gravitational-lens')), 'lens draft sentinel');

    await child.locator('#fileLoad').setInputFiles({ name: 'vira.json', mimeType: 'application/json', buffer: Buffer.from(specimen.master) });
    await child.waitForFunction(() => objectById(1)?.L === 381);
    assert.equal(await mode(), 'g3');
    const vector = await Promise.all([child.waitForEvent('download'), child.locator('#railSvg').click()]).then(([d]) => d);
    const nativeSvg = await fs.readFile(await vector.path(), 'utf8');
    assert.deepEqual(await child.evaluate(text => [...new DOMParser().parseFromString(text,'image/svg+xml').querySelectorAll('path')].map(p => p.getAttribute('d')), nativeSvg), specimen.paths);

    const libraryTab = source.getByRole('tab', {name:'Library'});
    if (!(await libraryTab.isVisible())) await source.locator('#btnPanelRail').click();
    await libraryTab.click();
    const link = source.locator('#openViraExample');
    assert.equal(await link.evaluate(a => a.href), url);
    [page] = await Promise.all([source.waitForEvent('popup'), link.click()]);
    monitor(page);
    await ready(page);
    assert.equal(page.url(), url);
    assert.equal(await page.evaluate(() => window.opener), null);
    assert.equal(await page.evaluate(() => objectById(1)?.L), 381);
    assert.deepEqual(await original(), sharedBefore);
    assert.deepEqual(watch, []);
    assert.deepEqual(errors, []);
    console.log('PASS VIRA: Library popup and direct URL, independent draft, editable clothoid and G3 link, undo/redo, actual JSON and SVG downloads, all 22 paths');
  } finally {
    await page?.close();
    await child.close();
  }
}
