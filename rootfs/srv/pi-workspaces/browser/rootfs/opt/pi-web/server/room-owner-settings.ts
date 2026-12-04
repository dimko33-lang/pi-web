import fs from 'node:fs';
import path from 'node:path';

type Target={names:string[];change:(r:any)=>Promise<object>};
const fold=(s:string)=>s.normalize('NFC').toLowerCase();
const escaped=(s:string)=>s.replace(/[.*+?^${}()|[\]\\]/g,'\\$&');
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
      !Number.isSafeInteger(r.actor)||r.actor<=0||!Number.isSafeInteger(r.message)||r.message<=0||!origin()||r.peer!==origin()||
      !['read','save'].includes(r.operation)||typeof r.target!=='string'||typeof r.text!=='string'||r.text.length>12000)throw Error('No current owner settings request');
    spent.set(ticket,r.until);
    // Unicode escapes keep the Russian prepositions and target nouns unchanged at runtime.
    const russianPrefix = '(?:\u0432|\u0434\u043b\u044f)(?:\\s+(?:'
      + '\u0447\u0430\u0442\u0435|\u0447\u0430\u0442\u0430|' // chat
      + '\u043f\u0440\u043e\u0444\u0438\u043b\u0435|\u043f\u0440\u043e\u0444\u0438\u043b\u044f|' // profile
      + '\u043a\u0430\u043d\u0430\u043b\u0435|\u043a\u0430\u043d\u0430\u043b\u0430|' // channel
      + '\u0433\u0440\u0443\u043f\u043f\u0435|\u0433\u0440\u0443\u043f\u043f\u044b))?'; // group
    const message=fold(r.text),named=(s:string)=>new RegExp('(?:^|[^\\p{L}\\p{N}_])(?:'+russianPrefix+'|(?:in|for)(?:\\s+(?:chat|profile))?)\\s+[«"“]?'+escaped(fold(s))+'(?![\\p{L}\\p{N}_/-])','u').test(message);
    const matches=targets().filter(t=>t.names.some(named));
    if(matches.length!==1||!matches[0].names.some(s=>fold(s)===fold(r.target)&&named(s)))throw Error('Name one unambiguous target chat in this message');
    return matches[0].change(r);
  };
}
