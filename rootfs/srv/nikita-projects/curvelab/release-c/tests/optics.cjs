const assert = require('node:assert/strict');
const fs = require('node:fs');
require('../public/editor/dependent-curves.js');
require('../public/editor/light-theatre.js');
require('../public/editor/examples/vespers.js');
require('../public/editor/glass-curves.js');
const L=globalThis.CurveLabLight, {bench:b}=L;
function near(a,b,tol=1e-8){assert.ok(Math.abs(a-b)<tol,`${a} ≠ ${b}`);}
near(b.D,2880/19);near(b.P,3);near(b.cell,.5);near(b.shift,2.5);
near((b.cell-b.w)/2-b.g/b.L,1/12);
for(let i=0;i<6;i++){
  const s=i*12;
  for(const size of [0,2]) L.weights(s,size).forEach((w,k)=>near(w,k===i?1:0));
  for(let j=-30;j<=30;j++){
    const ray=L.cast(s,j+i);
    near(ray.b,3*j+2.5*i);near(ray.screen,j*72/19);
    for(const dx of [-1,1]) for(const du of [-.12,.12]){
      assert.ok(Math.abs(L.cast(s+dx,j+i,du).b-ray.b)<.167);
    }
  }
  near(L.transmission(s/24-1.25,b.flashWidth,2),0);
}
near(L.transmission(30/24-1.25,b.flashWidth),.6);
near(L.cast(72,0).screen,-432/19);
function drift(s,size){return L.weights(s,size).reduce((a,p,i)=>a+p*(2.5*i-2.5*s/12)*24/19,0);}
for(const size of [0,2]){
  let maximum=0;
  for(let j=0;j<=6000;j++){
    const s=j/100, weights=L.weights(s,size);
    near(weights.reduce((a,x)=>a+x,0),1);
    weights.forEach((v,k)=>near(v,L.weights(60-s,size)[5-k]));
    maximum=Math.max(maximum,Math.abs(drift(s,size)));
  }
  near(maximum,size?12.5/19:15/19);
  console.log('PASS projected envelope, source width / maximum centroid offset (mm):', size,maximum);
}
for(let s=0;s<=60;s+=6){
  L.vernier(s).forEach((cells,i)=>{
    const sum=f=>cells.reduce((v,p)=>v+f(p),0);
    near(sum(p=>p.x*p.value)/sum(p=>p.value),(i?-1:1)*(75-2.5*s));
  });
}
const dir='public/editor/examples/',data=JSON.parse(fs.readFileSync(dir+'vespers.json'));
const G=globalThis.CurveLabGlass, t=L.clean(data.theatre);
assert.equal(t.glass,1);
assert.deepEqual(data.curves,G.create());
assert.equal(data.curves.length,1612);
const strokes=data.curves.map(c=>({glass:c.glass,points:[c.p0,c.c1,c.c2,c.p3]}));
const layout=G.bind(t,data.ellipses[0]),art=layout.artwork(strokes);
assert.equal(layout.matrices.size,strokes.length);
for(const count of [8,17,24]){
  const variant=G.bind({...t,petals:count,focus:-.3},data.ellipses[0]);
  for(const s of strokes)assert.ok(variant.matrices.get(s.glass).length);
  assert.doesNotMatch(variant.artwork(strokes).back,/@\d+;|NaN|Infinity/);
}
assert.ok(!layout.artwork([]).glassDefs.includes('<path'));
console.log('PASS 1612 native masters, complete binding and independent optical instances');
for(const index of [1,2]){
  const svg=L.plate(t,art,index);
  const file=dir+'vespers-'+(index===1?'A':'B')+'.svg';
  if(process.argv.includes('--write-plates'))fs.writeFileSync(file,svg);
  assert.equal(fs.readFileSync(file,'utf8')===svg,true,`regenerate ${file} with node tests/optics.cjs --write-plates`);
  assert.match(svg,/width="297mm" height="210mm"/);
  assert.doesNotMatch(svg,/NaN|Infinity|<image|<script|<animate|<text/);
  const ids=new Set([...svg.matchAll(/ id="(.*?)"/g)].map(m=>m[1]));
  for(const [,id] of svg.matchAll(/(?:href="#|url\(#)([^)"]+)/g))assert.ok(ids.has(id),id);
  if(index===1)assert.equal(svg.split('h0.24v136').length-1,84);
  else assert.equal(svg.split('h0.5v110').length-1,6*84);
}
console.log('PASS screen lock, mixed phases, Vernier coincidence, 1:1 SVG pair');
