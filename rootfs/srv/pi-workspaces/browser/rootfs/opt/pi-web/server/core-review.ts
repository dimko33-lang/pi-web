import crypto from 'node:crypto';
import fs from 'node:fs';
import path from 'node:path';
import {Router} from 'express';

const hex = (s: unknown) => typeof s === 'string' && /^[0-9a-f]{64}$/.test(s);
const sha = (s: Buffer|string) => crypto.createHash('sha256').update(s).digest('hex');
function directory(p:string, uid:number) {
  const st=fs.lstatSync(p);
  if (!st.isDirectory() || st.uid!==uid || (st.mode&0o022)) throw Error('Unsafe review directory');
}

// The panel can record one owner decision. It cannot stage a bundle, choose a service or start code.
export function coreReviewRouter(input:{owner:(req:any)=>boolean; verifierUid:number; verified?:string; decisions?:string}) {
  const router=Router(), panelUid=process.getuid!();
  // These are the existing review and decision stores, kept across host reboots.
  const verified='/var/lib/pi-core-review', decisions='/var/lib/pi-core-decisions';
  function attested(file:string,limit:number) {
    directory(path.dirname(file),input.verifierUid);
    const fd=fs.openSync(file,fs.constants.O_RDONLY|fs.constants.O_NOFOLLOW|fs.constants.O_NONBLOCK);
    try {
      const st=fs.fstatSync(fd);
      if (!st.isFile()||st.nlink!==1||st.uid!==input.verifierUid||(st.mode&0o022)||st.size>limit) throw Error('Invalid evidence');
      return fs.readFileSync(fd);
    }finally{fs.closeSync(fd);}
  }
  function review(id:string) {
    if (!hex(id)) throw Error('Unknown review');
    directory(decisions,panelUid);
    const bytes=attested(path.join(verified,'pending.json'),48000);
    if (sha(bytes)!==id) throw Error('The reviewed candidate changed');
    const r=JSON.parse(bytes.toString('utf8'));
    // Same canonical generation identity as the detached verifier, not a Git branch or mutable tag.
    const identity=JSON.stringify({code:r.code,environment:r.environment,format:1,platform:r.platform,scope:'core'});
    if (r.scope!=='core'||r.format!==1||![r.base,r.target,r.code,r.environment,r.platform,r.test,r.rollback,r.nonce,r.launcher].every(hex)
        || r.base===r.target||sha(identity)!==r.target||!Number.isSafeInteger(r.issued)||r.issued<=0||Object.hasOwn(r,'expires')
        || typeof r.diff!=='string'||!r.diff.trim()||Buffer.byteLength(r.diff)>36000) throw Error('No current verified core review');
    for (const [kind,loaded] of [['test',r.target],['rollback',r.base]]) {
      const data=attested(path.join(verified,'receipts',r[kind]+'.json'),4096), ev=JSON.parse(data.toString());
      const observed=JSON.stringify({code:ev.code,environment:ev.environment,format:ev.format,platform:ev.platform,scope:ev.scope});
      if (sha(data)!==r[kind]||ev.kind!==kind||ev.scope!=='core'||ev.format!==1||ev.base!==r.base||ev.target!==r.target
          ||ev.healthy!==true||ev.loaded!==loaded||ev.launcher!==r.launcher||sha(observed)!==loaded) throw Error('Incompatible health evidence');
    }
    return r;
  }
  router.use((req,res,next)=>{res.set('Cache-Control','no-store');if(!input.owner(req))return res.status(403).json({error:'Owner session required'});next();});
  router.get('/:id',(req,res)=>{
    try{const r=review(req.params.id);res.json({review:req.params.id,base:r.base,target:r.target,code:r.code,environment:r.environment,
      test:r.test,rollback:r.rollback,diff:r.diff,decided:fs.existsSync(path.join(decisions,req.params.id+'.ok'))});}
    catch{res.status(409).json({error:'No current, verified core update to approve.'});}
  });
  router.post('/:id',(req,res)=>{
    if(!req.is('application/json')||req.get('origin')!==req.protocol+'://'+req.get('host'))return res.status(403).json({error:'Same-origin owner confirmation required.'});
    if(!req.body||Object.keys(req.body).length!==1||req.body.action!=='approve')return res.status(400).json({error:'Invalid decision.'});
    try {
      review(req.params.id);
      const file=path.join(decisions,req.params.id+'.ok');
      const fd=fs.openSync(file,'wx',0o600);
      try{fs.writeFileSync(fd,req.params.id);fs.fsyncSync(fd);}finally{fs.closeSync(fd);}
      const dir=fs.openSync(decisions,fs.constants.O_DIRECTORY);try{fs.fsyncSync(dir);}finally{fs.closeSync(dir);}
      res.json({approved:true,applied:false});
    }catch{res.status(409).json({error:'Review changed or already decided.'});}
  });
  return router;
}
