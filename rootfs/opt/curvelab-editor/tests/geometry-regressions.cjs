const fs = require('node:fs');
const vm = require('node:vm');
const assert = require('node:assert/strict');
const html = fs.readFileSync(process.env.CURVELAB_HTML || 'project/curvelab.html', 'utf8');
function extract(name) {
  const start = html.indexOf(`function ${name}(`);
  assert.ok(start >= 0, name);
  const end = html.indexOf('\nfunction ', start + 1);
  return html.slice(start, end < 0 ? undefined : end);
}
const ctx = vm.createContext({
  state: { circles: [], curves: [], showHandles: true },
  isCircle: o => Array.isArray(o.c) && Number.isFinite(o.r),
  isEllipse: o => Array.isArray(o.c) && Number.isFinite(o.rx),
  isRect: () => false, isCurve: () => false,
  isCorner: o => Array.isArray(o.vertex), isFormula: () => false,
});
vm.runInContext(extract('remapAngularAnchors') + '\n' + extract('scaleObjectAround') + '\n' + extract('snapshotState'), ctx);
const near = (a, b) => assert.ok(Math.abs(a - b) < 1e-8 * Math.max(1, Math.abs(b)), `${a} != ${b}`);
function matrix(o) {
  const c = Math.cos(o.angle), s = Math.sin(o.angle);
  return [o.rx ** 2 * c*c + o.ry ** 2 * s*s,
    (o.rx ** 2 - o.ry ** 2)*c*s, o.rx ** 2*s*s + o.ry ** 2*c*c];
}
for (const angle of [0, 0.3, Math.PI/4, 1.8]) {
  for (const [sx, sy] of [[1,1], [2,2], [2,0.5], [-1,1], [-2,-3]]) {
    const o = { c: [10,20], rx: 30, ry: 12, angle };
    const before = matrix(o);
    ctx.scaleObjectAround(o, 2, 3, sx, sy);
    const after = matrix(o);
    near(after[0], before[0]*sx*sx);
    near(after[1], before[1]*sx*sy);
    near(after[2], before[2]*sy*sy);
    near(o.c[0], 2+8*sx); near(o.c[1], 3+17*sy);
  }
}
const circle = { c: [10,20], r: 15 };
ctx.scaleObjectAround(circle, 0, 0, -1, 1);
near(circle.r, 15); near(circle.c[0], -10);
const corner = { vertex: [10,20], dirA: [1,0], dirB: [0,1], R: 10 };
ctx.scaleObjectAround(corner, 0, 0, -1, 1);
near(corner.R, 10);
assert.equal(ctx.snapshotState().showHandles, true);
assert.ok(html.includes('scaleObjectAround(cur, ox, oy, sx, sy);'), 'drag must retain reflection signs');
// Execute the real history functions with only UI and timer effects stubbed.
Object.assign(ctx, {
  $: () => null, rebuildChain() {}, refreshPanels() {}, render() {},
  syncHistoryButtons() {}, toastMsg() {},
  scheduleAutosave() { ctx.saveCount++; }, saveCount: 0,
  HISTORY_LIMIT: 100,
  history: { undo: [], redo: [], gesture: 0 },
});
vm.runInContext(extract('applySnapshot') + '\n' + extract('undo') + '\n' + extract('redo'), ctx);
const remote = { circles: [{ id: 80 }], links: [{ id: 100 }], tension: 0.5, mode: 'g2', showHandles: true };
ctx.state.nextId = 1;
ctx.applySnapshot(remote);
assert.equal(ctx.state.nextId, 101, 'remote ids must not collide with new objects');
ctx.state.nextId = 200;
ctx.applySnapshot(remote);
assert.equal(ctx.state.nextId, 200, 'undo must never lower the id counter');
ctx.history.undo.push({ ...remote, showHandles: false });
ctx.undo();
assert.equal(ctx.state.showHandles, false);
assert.equal(ctx.saveCount, 1, 'undo must schedule persistence');
ctx.redo();
assert.equal(ctx.state.showHandles, true);
assert.equal(ctx.saveCount, 2, 'redo must schedule persistence');
console.log('Passed: 20 ellipse transforms, reflection radii, signed drag, history round-trip, remote ids and undo/redo persistence');
