import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import vm from 'node:vm';
const source = fs.readFileSync(path.join(process.argv[2] || process.cwd(), 'public/fullscreen-control.js'), 'utf8');
const tick = () => new Promise(resolve => setImmediate(resolve));
function fixture(mode) {
  const document = new EventTarget(), button = new EventTarget(), attributes = new Map(), classes = new Set();
  button.setAttribute = (name, value) => attributes.set(name, value);
  document.body = { classList: { toggle(name, active) { if (active) classes.add(name); else classes.delete(name); } } };
  document.documentElement = {}; let requests = 0, exits = 0, unavailable = 0;
  const event = mode === 'webkit' ? 'webkitfullscreenchange' : 'fullscreenchange';
  const key = mode === 'webkit' ? 'webkitFullscreenElement' : 'fullscreenElement';
  const request = async function () {
    assert.equal(this, document.documentElement); requests++;
    if (mode === 'denied') throw Error('DENIED');
    document[key] = this; document.dispatchEvent(new Event(event));
  };
  const exit = async function () { assert.equal(this, document); exits++; document[key] = null; document.dispatchEvent(new Event(event)); };
  if (mode === 'webkit') { document.documentElement.webkitRequestFullscreen = request; document.webkitExitFullscreen = exit; }
  else if (mode !== 'unsupported') { document.documentElement.requestFullscreen = request; document.exitFullscreen = exit; }
  vm.runInNewContext(source.replace('export function', 'function') + '\ninitFullscreenControl(button, { onUnavailable });',
    { document, button, onUnavailable: () => unavailable++, console: { warn() {} } });
  return { document, button, attributes, classes, counts: () => ({ requests, exits, unavailable }) };
}
for (const mode of ['standard', 'webkit']) {
  const f = fixture(mode);
  assert.equal(f.attributes.get('aria-pressed'), 'false');
  f.button.dispatchEvent(new Event('click')); await tick();
  assert.equal(f.attributes.get('aria-pressed'), 'true'); assert.ok(f.classes.has('is-fullscreen'));
  f.button.dispatchEvent(new Event('click')); await tick();
  assert.equal(f.attributes.get('aria-pressed'), 'false'); assert.ok(!f.classes.has('is-fullscreen'));
  assert.deepEqual(f.counts(), { requests: 1, exits: 1, unavailable: 0 });
  f.button.dispatchEvent(new Event('click')); await tick();
  const key = mode === 'webkit' ? 'webkitFullscreenElement' : 'fullscreenElement';
  f.document[key] = null; f.document.dispatchEvent(new Event(mode === 'webkit' ? 'webkitfullscreenchange' : 'fullscreenchange'));
  assert.equal(f.attributes.get('aria-pressed'), 'false'); // Browser/native Escape also updates the control.
}
for (const mode of ['unsupported', 'denied']) {
  const f = fixture(mode); f.button.dispatchEvent(new Event('click')); await tick();
  assert.equal(f.counts().unavailable, 1); assert.equal(f.attributes.get('aria-pressed'), 'false');
  assert.ok(!f.classes.has('is-fullscreen')); // Never claim a fake browser fullscreen state.
}
const f = fixture('standard'); let release, calls = 0;
f.document.documentElement.requestFullscreen = () => { calls++; return new Promise(resolve => { release = resolve; }); };
f.button.dispatchEvent(new Event('click')); f.button.dispatchEvent(new Event('click'));
assert.equal(calls, 1); release(); await tick();
console.log('PASS shared fullscreen standard/WebKit APIs, correct method receiver, exit/native-change accessibility state, unsupported/denied honest fallback and double-click guard; no browser/network/model calls.');
