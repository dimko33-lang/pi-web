import { readFileSync } from 'node:fs';

// One deployment allowlist shared with the Telegram worker. "home" is only for
// historical rows and the explicitly requested legacy, unaddressed Room post.
export function loadDotsChats(path='/etc/opt/nikita-dots-chats.json'){
  const value=JSON.parse(readFileSync(path,'utf8'));
  if(!value||Object.getPrototypeOf(value)!==Object.prototype||Object.keys(value).sort().join(',')!=='also,home'||!Array.isArray(value.also))
    throw new Error('Invalid Dots Telegram allowlist');
  if(value.home===null && !value.also.length)return {homeChat:null,chatAllowed:()=>false};
  const peers=[value.home,...value.also];
  if(peers.some(peer=>typeof peer!=='string'||!/^-100[0-9]{7,15}$/.test(peer)||!Number.isSafeInteger(Number(peer)))||new Set(peers).size!==peers.length)
    throw new Error('Invalid Dots Telegram allowlist');
  const allowed=new Set(peers);
  return {homeChat:value.home,chatAllowed:peer=>allowed.has(peer)};
}
