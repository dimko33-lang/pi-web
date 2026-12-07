import fs from 'node:fs';
import path from 'node:path';

type Target={key:string;names:string[];primary:boolean;peer?:number;change:(r:any)=>Promise<object>};
const fold=(s:string)=>s.normalize('NFC').toLowerCase().trim().replace(/\s+/gu,' ');
const escaped=(s:string)=>s.replace(/[.*+?^${}()|[\]\\]/g,'\\$&');

function mentionedTargets(targets:Target[], text:string) {
  const hits:{target:Target;from:number;to:number}[]=[];
  for (const target of targets) for (const alias of new Set(target.names.map(fold).filter(Boolean))) {
    const pattern=new RegExp('(?<![\\p{L}\\p{N}_/-])'+escaped(alias)+'(?![\\p{L}\\p{N}_/-])','gu');
    for (const match of text.matchAll(pattern)) hits.push({target,from:match.index!,to:match.index!+alias.length});
  }
  // Keep the longest alias at each mention. All distinct mentions must agree on one target.
  const spans=new Map<string,Set<Target>>();
  for (const hit of hits.filter(h=>!hits.some(x=>x.from<=h.from&&x.to>=h.to&&(x.from<h.from||x.to>h.to)))) {
    const key=hit.from+':'+hit.to, set=spans.get(key)??new Set<Target>();
    set.add(hit.target);spans.set(key,set);
  }
  if (!spans.size) return [];
  const matches=targets.filter(target=>[...spans.values()].every(set=>set.has(target)));
  // Unqualified duplicates resolve within the original Telegram account. An explicit
  // account/profile ID (or a unique peer) still reaches any other panel profile.
  const primary=matches.filter(target=>target.primary);
  return matches.length>1&&primary.length===1?primary:matches;
}
export function createRoomSettingsWriter(targets:()=>Target[],origin:()=>number|null,dir='/run',uid=0){
  const spent=new Map<string,number>();
  return async function consume(ticket:string){
    if(typeof ticket!=='string'||!/^pi-room-owner-[a-z0-9_]{8}$/.test(ticket))throw Error('Invalid owner settings receipt');
    const folder=path.join(dir,ticket),st=fs.lstatSync(folder);
    if(!st.isDirectory()||st.uid!==uid||(st.mode&0o022))throw Error('Untrusted settings receipt');
    const fd=fs.openSync(path.join(folder,'request.json'),fs.constants.O_NOFOLLOW|fs.constants.O_RDONLY|fs.constants.O_NONBLOCK);
    let r;try{const s=fs.fstatSync(fd);if(!s.isFile()||s.uid!==uid||s.nlink!==1||(s.mode&0o022)||s.size>62000)throw Error('Invalid settings receipt');r=JSON.parse(fs.readFileSync(fd,'utf8'));}finally{fs.closeSync(fd);}
    const now=Math.floor(Date.now()/1000);for(const [key,exp] of spent)if(exp<=now)spent.delete(key);
    if(!r||r.action!=='owner_settings'||!Number.isInteger(r.until)||r.until<=now||r.until>now+6||spent.has(ticket)||
      !Number.isSafeInteger(r.actor)||r.actor<=0||!Number.isSafeInteger(r.message)||r.message<=0||
      !Number.isSafeInteger(r.peer)||!r.peer||!['read','save'].includes(r.operation)||typeof r.target!=='string'||
      typeof r.text!=='string'||r.text.length>12000)throw Error('No current owner settings request');
    spent.set(ticket,r.until);
    if (!r.target) {
      const matches=targets().filter(t=>t.peer===r.peer);
      if (matches.length!==1) throw Error('No unambiguous current profile');
      return matches[0].change(r);
    }
    if (r.peer!==origin()) throw Error('Named profile edits require the existing Room owner path');
    const catalog=targets(), mentions=mentionedTargets(catalog,fold(r.text));
    const query=fold(r.target), byAlias=(name:string)=>catalog.filter(t=>t.names.some(s=>fold(s)===name));
    const exact=byAlias(query);
    // Telegram display titles can append a presentation suffix not used in the panel.
    const candidates=exact.length?exact:byAlias(query.replace(/\s*\|\s*(?:\u0447\u0430\u0442|chat)$/u,''));
    if(mentions.length!==1||!candidates.includes(mentions[0]))throw Error('Name one unambiguous profile in this message by its panel label, account/profile ID, or exact Telegram peer ID');
    const target=mentions[0];
    if(r.operation==='save'&&r.profileKey!==target.key)throw Error('Profile selection changed; read again');
    return {...await target.change(r),profileKey:target.key};
  };
}
