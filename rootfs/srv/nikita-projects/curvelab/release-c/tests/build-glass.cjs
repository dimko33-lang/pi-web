// Rebuild the library master from the authored design. Never touch tab drafts.
const fs=require('node:fs');
for(const file of ['dependent-curves','light-theatre','examples/vespers','glass-curves'])require('../public/editor/'+file+'.js');
const target='public/editor/examples/vespers.json';
const data=JSON.parse(fs.readFileSync(target,'utf8'));
data.theatre.glass=1;
data.curves=globalThis.CurveLabGlass.create();
data.nextOrder=2+data.curves.length;
fs.writeFileSync(target,JSON.stringify(data)+'\n');
