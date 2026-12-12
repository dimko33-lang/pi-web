import { lookup } from 'node:dns/promises';
import https from 'node:https';
import { checkServerIdentity } from 'node:tls';
import ipaddr from 'ipaddr.js';
import { Webhook } from 'standardwebhooks';

export function callbackURL(input) {
  const url = new URL(input);
  if (url.protocol !== 'https:' || url.username || url.password || url.hash ||
      (url.port && url.port !== '443') || !/^[a-z0-9.-]+$/.test(url.hostname) ||
      !url.hostname.includes('.') || ipaddr.isValid(url.hostname)) throw new Error('Rejected callback URL');
  return url;
}

export async function signedPost(subscription, body, eventId, secret = subscription.secret) {
  const url = callbackURL(subscription.url);
  const addresses = await lookup(url.hostname, { all: true });
  // Pin a validated IPv4 address for this request, not just for preflight DNS.
  // Refuse the entire answer if it includes any private/special address.
  if (!addresses.length || addresses.some(({address})=>ipaddr.process(address).range()!=='unicast')) throw new Error('Rejected callback address');
  const address=addresses.find(a=>a.family===4)?.address;
  if (!address) throw new Error('Callback requires a public IPv4 address');
  const timestamp=new Date(), payload=Buffer.from(JSON.stringify(body));
  const sign=(key)=>new Webhook(key).sign(eventId,timestamp,payload);
  const signature=[sign(secret),...(subscription.oldSecret && subscription.oldUntil>Date.now() && secret===subscription.secret ? [sign(subscription.oldSecret)] : [])].join(' ');
  return await new Promise((resolve,reject)=>{
    const req=https.request({hostname:address,servername:url.hostname,port:443,path:url.pathname+url.search,
      checkServerIdentity:(_host,cert)=>checkServerIdentity(url.hostname,cert),
      method:'POST',agent:false,signal:AbortSignal.timeout(8000),headers:{
        Host:url.host,'Content-Type':'application/json','Content-Length':payload.length,'webhook-id':eventId,
        'webhook-timestamp':Math.floor(timestamp.getTime()/1000),'webhook-signature':signature,'X-MCP-Subscription-Id':subscription.id,
      }},res=>{
        const parts=[];let size=0;
        res.on('data',part=>{size+=part.length;if(size>4096)res.destroy(new Error('Oversize webhook response'));else parts.push(part);});
        res.on('error',reject);res.on('end',()=>resolve({status:res.statusCode,body:Buffer.concat(parts).toString('utf8')}));
      });
    req.on('error',reject);req.end(payload);
  });
}
