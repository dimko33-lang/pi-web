const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const context = vm.createContext({});
vm.runInContext(fs.readFileSync(path.join(__dirname, '../public/editor/camera.js'), 'utf8'), context);
const create = context.CurveLabCamera.create;
function fixture(initial = { x: 0, y: 0, w: 1000, h: 700 }) {
  let view = { ...initial }, box = '', draws = 0;
  const saved = new Map();
  const svg = {
    setAttribute(name, value) { assert.equal(name, 'viewBox'); box = value; },
    createSVGPoint() { return { x: 0, y: 0, matrixTransform(m) { return m.transform(this); } }; },
    getScreenCTM() { return { inverse: () => ({ transform: p => ({ x: (p.x - 20) / 2, y: (p.y - 40) / 2 }) }) }; },
  };
  const camera = create({ svg, readView: () => view, writeView: v => { view = v; },
    storage: () => ({ getItem: k => saved.get(k), setItem: (k, v) => saved.set(k, v) }),
    redraw: () => { draws++; } });
  return { camera, saved, svg, view: () => view, box: () => box, draws: () => draws };
}
const f = fixture();
f.camera.apply();
assert.equal(f.box(), '0 0 1000 700');
assert.equal(f.saved.size, 0, 'initial paint must not overwrite saved camera');
f.saved.set('curvelab.camera', JSON.stringify({ x: 100, y: -50, w: 500, h: 350 }));
f.camera.restore();
assert.equal(f.box(), '100 -50 500 350');
const copy = f.camera.getView(); copy.x = 999;
assert.equal(f.view().x, 100, 'getView returns a copy');
f.camera.setRemoteView({ x: 20, y: 30, w: 250 });
assert.equal(f.box(), '20 30 250 350');
assert.equal(f.draws(), 1);
assert.equal(JSON.parse(f.saved.get('curvelab.camera')).w, 250);
f.camera.setRemoteView({ w: -1 });
assert.equal(f.box(), '20 30 250 350');
assert.deepEqual(Array.from(f.camera.screenToWorld({ clientX: 220, clientY: 140 })), [100, 50]);
f.svg.getScreenCTM = () => null;
assert.deepEqual(Array.from(f.camera.screenToWorld({ clientX: 1, clientY: 2 })), [0, 0]);
for (const bad of ['broken JSON', '{"x":0,"y":0,"w":0,"h":100}', '{"x":null,"y":0,"w":100,"h":100}']) {
  const item = fixture(); item.saved.set('curvelab.camera', bad); item.camera.restore();
  assert.equal(item.box(), '0 0 1000 700');
}
let box;
const restricted = create({ svg: { setAttribute: (_, value) => { box = value; } },
  readView: () => ({ x: 1, y: 2, w: 3, h: 4 }), writeView: () => {},
  storage: () => { throw Error('storage blocked'); }, redraw: () => {} });
restricted.restore(); restricted.apply(); assert.equal(box, '1 2 3 4');
// Pixel deltas, shifted scrolling, line/page units and viewport fallbacks.
const pan = fixture();
pan.svg.clientWidth = 500; pan.svg.clientHeight = 350;
pan.camera.panWheel({ deltaX: 10, deltaY: 20, deltaMode: 0, shiftKey: false });
assert.equal(pan.view().x, 20); assert.equal(pan.view().y, 40);
pan.camera.panWheel({ deltaX: 0, deltaY: 3, deltaMode: 1, shiftKey: true });
assert.equal(pan.view().x, 116); assert.equal(pan.view().y, 40);
pan.camera.panWheel({ deltaX: 0, deltaY: 1, deltaMode: 2, shiftKey: false });
assert.equal(pan.view().y, 740);
const fallback = fixture();
fallback.camera.panWheel({ deltaX: 9, deltaY: 6, deltaMode: 0, shiftKey: false });
assert.equal(fallback.view().x, 10); assert.equal(fallback.view().y, 7);
const zoom = fixture({ x: 100, y: 200, w: 800, h: 600 });
const anchor = { x: 300, y: 350 };
const normalized = { x: (anchor.x - zoom.view().x) / zoom.view().w, y: (anchor.y - zoom.view().y) / zoom.view().h };
zoom.camera.zoomAt(anchor.x, anchor.y, 0.5);
assert.equal(zoom.box(), '200 275 400 300');
assert.equal((anchor.x - zoom.view().x) / zoom.view().w, normalized.x);
assert.equal((anchor.y - zoom.view().y) / zoom.view().h, normalized.y);
zoom.camera.zoomAt(anchor.x, anchor.y, 2);
assert.equal(zoom.box(), '100 200 800 600');
console.log('PASS camera: persistence, remote view, coordinates, storage failures, pan units and anchor-preserving zoom');
