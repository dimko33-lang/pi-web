import assert from 'node:assert/strict';

// The demo is a normal editor with its own document and no collaboration traffic.
export async function checkLens(source, url) {
  const page = await source.context().newPage();
  let libraryCopy;
  const errors = [], collaboration = [];
  function monitor(tab) {
    tab.on('pageerror', error => errors.push(error.message));
    tab.on('request', request => {
      if (/\/api\/(?:watch|scene|presence)(?:[/?]|$)/.test(request.url())) collaboration.push(request.method());
    });
  }
  monitor(page);
  const draftKey = 'curvelab.standalone.scene.v1';
  const sampleUrl = url + '?example=gravitational-lens';
  const readSource = () => source.evaluate(key => ({
    document: snapshotState(),
    saved: localStorage.getItem(key),
  }), draftKey);
  const original = await readSource();
  try {
    await page.goto(sampleUrl);
    await page.locator('[data-outline-id="20"]').waitFor();
    assert.match(await page.title(), /Gravitational Lens/);
    assert.equal(await page.locator('#btnLive').isDisabled(), true);
    assert.equal(await page.locator('[data-drag="curve-p0"]').count(), 0);
    assert.equal(await page.evaluate(() => state.circles.length), 0);
    const before = await page.evaluate(() => JSON.stringify(snapshotState()));

    await page.locator('#btnPanelRail').click();
    const guides = page.getByLabel('Show guides on unselected Béziers');
    await guides.check();
    assert.equal(await page.locator('[data-drag="curve-p0"]').count(), 20);
    await guides.uncheck();
    assert.equal(await page.evaluate(() => JSON.stringify(snapshotState())), before);
    assert.equal(await page.locator('#railUndo').isDisabled(), true);

    await page.locator('#btnLayers').click();
    await page.locator('#layerList .layer-row').filter({ has: page.getByText('C19', { exact: true }) }).click();
    assert.equal(await page.locator('[data-drag="curve-p0"]').count(), 1);
    const width = page.getByLabel('Width (px)');
    const color = page.getByLabel('Stroke color');
    await color.fill('#da8855');
    await width.fill('3.25');
    await width.press('Tab');
    const bezier = page.locator('[data-outline-id="19"]');
    assert.equal(await bezier.getAttribute('stroke'), '#da8855');
    assert.equal(await bezier.getAttribute('stroke-width'), '3.25');
    await page.locator('#railUndo').click();
    assert.equal(await bezier.getAttribute('stroke-width'), '2.45');
    await page.locator('#railRedo').click();
    assert.equal(await bezier.getAttribute('stroke-width'), '3.25');

    await page.locator('#btnLayers').click();
    await page.locator('#btnPanelRail').click();
    const handle = page.locator('[data-drag="curve-c1"][data-id="19"]');
    const box = await handle.boundingBox();
    assert.ok(box);
    const x = box.x + box.width / 2, y = box.y + box.height / 2;
    const getHandle = () => page.evaluate(() => objectById(19).c1);
    const start = await getHandle();
    await page.mouse.move(x, y); await page.mouse.down();
    await page.mouse.move(x + 24, y - 28, { steps: 6 }); await page.mouse.up();
    const moved = await getHandle();
    assert.notDeepEqual(moved, start);

    const getExport = () => page.evaluate(() => {
      const doc = new DOMParser().parseFromString(buildSVG(), 'image/svg+xml');
      const path = doc.querySelector('path[stroke="#da8855"]');
      return { paths: doc.querySelectorAll('path').length, width: path?.getAttribute('stroke-width') };
    });
    assert.deepEqual(await getExport(), { paths: 20, width: '3.25' });
    const data = await page.evaluate(() => JSON.stringify(sceneSnapshot()));
    const imported = JSON.parse(data);
    imported.curves[18].strokeWidth = 3.5;
    await page.locator('#fileLoad').setInputFiles({ name: 'study.json', mimeType: 'application/json', buffer: Buffer.from(JSON.stringify(imported)) });
    await page.waitForFunction(() => objectById(19)?.strokeWidth === 3.5);
    await page.waitForFunction(() => JSON.parse(sessionStorage.getItem(AUTOSAVE_KEY))?.curves[18]?.strokeWidth === 3.5);
    await page.reload();
    await bezier.waitFor();
    assert.deepEqual(await getHandle(), moved);
    assert.deepEqual(await getExport(), { paths: 20, width: '3.5' });

    const libraryTab = source.getByRole('tab', { name: 'Library' });
    if (!(await libraryTab.isVisible())) await source.locator('#btnPanelRail').click();
    await libraryTab.click();
    const link = source.locator('#openLensExample');
    assert.equal(await link.evaluate(anchor => anchor.href), sampleUrl);
    [libraryCopy] = await Promise.all([source.waitForEvent('popup'), link.click()]);
    monitor(libraryCopy);
    await libraryCopy.waitForURL(sampleUrl);
    await libraryCopy.locator('[data-outline-id="20"]').waitFor();
    assert.equal(await libraryCopy.evaluate(() => window.opener), null);
    assert.equal(await libraryCopy.evaluate(() => JSON.stringify(snapshotState())), before);
    assert.equal(await libraryCopy.locator('#btnLive').isDisabled(), true);
    assert.equal(source.url(), url);
    assert.deepEqual(await readSource(), original);
    assert.deepEqual(collaboration, []);
    assert.deepEqual(errors, []);
    console.log('PASS Gravitational Lens: direct link, independent Library tab, original scene unchanged, handle drag, undo/redo, stroke properties, guides, JSON import, SVG export and tab recovery');
  } finally {
    await libraryCopy?.close();
    await page.close();
  }
}
