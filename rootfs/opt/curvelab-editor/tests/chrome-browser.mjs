import assert from 'node:assert/strict';

/** The original Skeleton's common-control dimensions, independent of tool-specific slots. */
export async function checkChrome(context, base) {
  const page = await context.newPage();
  const errors = [];
  page.on('pageerror', error => errors.push(error.message));
  const selectors = ['#btnMenu', '.topbar .brand', '#pageJump', '#btnLive', '#btnChatLink', '#btnPanelToggle'];
  const metrics = () => page.evaluate(selectors => selectors.map(selector => {
    const node = document.querySelector(selector);
    const box = node.getBoundingClientRect();
    const style = getComputedStyle(node);
    return { x: box.x, y: box.y, width: box.width, height: box.height, font: style.font, padding: style.padding, radius: style.borderRadius, borderWidth: style.borderWidth };
  }), selectors);
  const railMetrics = () => page.evaluate(() => {
    const rail = document.querySelector('#railRight, #toolrailRight');
    return [rail, rail.querySelector('button'), rail.querySelector('a')].map(node => {
      const box = node.getBoundingClientRect();
      return { x: box.x, y: box.y, width: box.width, height: box.height };
    });
  });
  try {
    for (const width of [360, 390, 768, 1280]) {
      await page.setViewportSize({ width, height: 900 });
      let reference, railReference;
      for (const [path, label] of [['skeleton/', 'loopform'], ['', 'skeleton'], ['loopform/', 'CurveLab']]) {
        await page.goto(base + path);
        await page.locator('#pageJump').waitFor();
        await page.waitForTimeout(100);
        assert.equal(await page.locator('#pageJump').textContent(), label);
        assert.equal(await page.locator('#btnChatLink[aria-disabled="true"]:not([href])').count(), 1);
        assert.equal(await page.locator('#btnChatLink[href]').count(), 0);
        assert.equal(await page.locator('.topbar .brand').textContent(), 'CurveLab.');
        assert.deepEqual(await page.locator('.tb-right > *').evaluateAll(nodes => nodes.map(node => node.id)), ['pageJump', 'btnLive', 'btnChatLink', 'btnPanelToggle']);
        const current = await metrics();
        assert.equal(current[0].x, 0); assert.equal(current[0].width, 28); assert.equal(current[0].height, 22);
        assert.equal(current[1].x, 38); assert.equal(current[1].height, 22);
        const positions = [[width - 209, 68], [width - 138, 44], [width - 91, 60], [width - 28, 28]];
        for (let i = 0; i < positions.length; i++) {
          assert.equal(current[i + 2].x, positions[i][0], `${width} ${path} common button ${i} shifted`);
          assert.equal(current[i + 2].width, positions[i][1]);
          assert.equal(current[i + 2].height, 22);
          assert.equal(current[i + 2].y, 3.5);
        }
        if (!reference) reference = current;
        else assert.deepEqual(current, reference, `${width}: header differs from Skeleton on ${path || 'editor'}`);
        const rail = await railMetrics();
        if (!railReference) railReference = rail;
        else assert.deepEqual(rail, railReference, `${width}: right rail differs from Skeleton on ${path || 'editor'}`);
        await page.locator('#btnPanelToggle').click();
        assert.deepEqual(await metrics(), current, 'Panel toggle moved the topbar');
        await page.locator('#btnPanelToggle').click();
      }
      await page.goto(base);
      for (const [path, label] of [['skeleton/', 'loopform'], ['loopform/', 'CurveLab'], ['', 'skeleton']]) {
        await page.locator('#pageJump').click();
        await page.waitForURL(base + path);
        assert.equal(await page.locator('#pageJump').textContent(), label);
      }
      console.log(`PASS Skeleton chrome ${width}px: original labels/order/widths/coordinates, matching header/right rail, panel toggles and full navigation cycle`);
    }
    assert.deepEqual(errors, []);
  } finally { await page.close(); }
}
