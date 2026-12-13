const assert = require('node:assert/strict');
require('../public/editor/dependent-curves.js');
const { build } = globalThis.CurveLabDependent;
const close = (a,b,tol=1e-8) => assert.ok(Math.abs(a-b) <= tol, `${a} ≠ ${b}`);
const near = (a,b) => a.forEach((v,i) => close(v,b[i]));
const L = 2*Math.PI*10;
const line = (t) => ({P:[L*t,0], T:[1,0], k:0, speed:L});
const interval = {start:0,end:1};
const roll = {...interval, kind:'roll', phase:0, radius:10, side:1};
const offset = {...interval, kind:'offset', distance:5};

// A straight source gives a cycloid, including cusp at the contact point.
for (const side of [-1,1]){
  const g = build(line,{...roll,side});
  assert.equal(g.note,'');
  assert.equal(g.points.length,65);
  g.points.forEach((p,i) => {
    const t=i/64, a=2*Math.PI*t;
    near(p,[10*(a-Math.sin(a)),side*10*(1-Math.cos(a))]);
  });
  const phased = build(line,{...roll,side,phase:90,start:.25,end:.5});
  near(phased.points[0],[L/4+side*10,side*10]);
}
// Same line, but nonlinear parameterization: angle still follows arc length.
const nonlinear = t => ({...line((t+t*t)/2), speed:L*(.5+t)});
const ng = build(nonlinear,roll);
for (const [i,p] of ng.points.entries()){
  const t=i/(ng.points.length-1), a=Math.PI*(t+t*t);
  near(p,[10*(a-Math.sin(a)),10*(1-Math.cos(a))]);
}
const band = build(line,{...offset,fill:true,taper:true});
near(band.points[0],band.source[0]);
near(band.points.at(-1),band.source.at(-1));
near(band.points[32],[L/2,5]);

// On a circle the same formula gives the epi-/hypocycloid, not a spin on the centre-path arc alone.
const R=50;
const circle = (t) => {
  const a=2*Math.PI*t;
  return {P:[R*Math.cos(a),R*Math.sin(a)], T:[-Math.sin(a),Math.cos(a)], k:1/R, speed:2*Math.PI*R};
};
for (const side of [-1,1]){
  const r=roll.radius, trim={start:0,end:.25};
  const g=build(circle,{...roll,...trim,side});
  assert.equal(g.note,'');
  const a=Math.PI/2, centerR=R-side*r, b=(1-side*R/r)*a;
  near(g.points.at(-1),[centerR*Math.cos(a)+side*r*Math.cos(b),centerR*Math.sin(a)+side*r*Math.sin(b)]);
  build(circle,{...offset,distance:side*5}).points.forEach(p => close(Math.hypot(...p),R-side*5));
}
assert.match(build(circle,{...roll,radius:R}).note,/too large/);
assert.match(build(circle,{...offset,distance:R}).note,/folds/);
assert.match(build(t=>t < .25 ? line(t) : null,roll).note,/not regular/);
assert.match(build(line,{...roll,start:.5,end:.5}).note,/Invalid/);
console.log('PASS dependent geometry: signed offsets, tapered fill, cycloid, epicycloid, hypocycloid, parameterization and invalid contact');

// Analytic involute of a circle, including the zero-string cusp.
for (const stringLength of [-15, 20]){
  const g = build(circle,{start:0,end:.25,kind:'involute',stringLength});
  assert.equal(g.note,'');
  near(g.points[0],[R,stringLength]);
  near(g.points.at(-1),[R*Math.PI/2-stringLength,R]);
}
const A=80, B=62, A2B2=A*A-B*B;
const ellipse = t => {
  const a=2*Math.PI*t, x=Math.cos(a), y=Math.sin(a), v=Math.hypot(A*y,B*x);
  return {P:[A*x,B*y],T:[-A*y/v,B*x/v],k:A*B/v**3,speed:2*Math.PI*v};
};
const evolute={...interval,kind:'evolute',reach:300};
const [astroid] = build(ellipse,evolute).paths;
near(astroid[0],[A2B2/A,0]);
near(astroid.at(-1),astroid[0]);
for(const [x,y] of astroid) close((Math.abs(x)*A/A2B2)**(2/3)+(Math.abs(y)*B/A2B2)**(2/3),1,1e-8);
assert.equal(build(line,evolute).paths.length,0);
const inflected = t => {
  const x = 4*t-2, v = Math.hypot(1,3*x*x);
  return { P:[x,x**3], T:[1/v,3*x*x/v], k:6*x/v**3, speed:4*v };
};
const split = build(inflected,{...evolute,reach:35});
assert.equal(split.paths.length,2);
assert.match(split.note,/omitted/);
for (const run of split.paths) assert.ok(run.every(p=>Math.sign(p[1])===Math.sign(run[0][1])));

// A point at one focus of an elliptic reflector produces the other focus.
const cf=Math.sqrt(A2B2);
const caustic={...interval,kind:'caustic',lightX:cf,lightY:0,reach:300,forward:true};
const focused=build(ellipse,caustic);
assert.equal(focused.note,'');
assert.equal(focused.paths.length,1);
focused.paths[0].forEach(p=>near(p,[-cf,0]));
const offAxis=build(ellipse,{...caustic,lightX:9,lightY:4,reach:1000});
assert.equal(offAxis.note,'');
assert.ok(offAxis.paths[0].some(p=>Math.hypot(p[0]-offAxis.paths[0][0][0],p[1]-offAxis.paths[0][0][1])>5));
// A flat reflector has only a virtual image unless backward rays are enabled.
const lightOverLine={...caustic,lightX:L/2,lightY:30};
assert.equal(build(line,lightOverLine).paths.length,0);
const virtual=build(line,{...lightOverLine,forward:false});
assert.equal(virtual.note,'');
virtual.paths[0].forEach(p=>near(p,[L/2,-30]));
console.log('PASS differential geometry: circle involute, elliptic evolute, split at inflection, elliptic foci and virtual reflection');
