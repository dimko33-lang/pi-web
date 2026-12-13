import { test } from 'node:test';
import assert from 'node:assert/strict';
import { createHash, generateKeyPairSync, randomUUID } from 'node:crypto';
import http from 'node:http';
import { createConnection } from 'node:net';
import { mkdtempSync, rmSync } from 'node:fs';
import { join } from 'node:path';
import { tmpdir } from 'node:os';
import { roomWorker } from './room-worker.mjs';
import { createChannel, LINE, EVENT, EXCHANGE, PUBLISH } from './channel.mjs';

const homeChat='-1002000000010',lab='-1002000000011',unlisted='-1002000000012';
const client={client_id:'fixture-channel',redirect_uris:['https://example.test/return'],token_endpoint_auth_method:'none',grant_types:['authorization_code','refresh_token'],response_types:['code']};

test('Renewable channel: consent, scope binding and refresh, addressed webhook and private inbox',async t=>{
  let app,notify,waitForRoomReceipt,beforeRoomReceipt;
  const s=http.createServer((req,res)=>{void app.route(req,res).then(ok=>{if(!ok)res.writeHead(404).end();});});
  await new Promise(resolve=>s.listen(0,'127.0.0.1',resolve));
  const origin=`http://127.0.0.1:${s.address().port}`,issuer=origin+LINE,mcp=issuer+'/mcp';
  t.after(()=>{s.closeAllConnections();s.close();app.close();});
  const {privateKey}=generateKeyPairSync('rsa',{modulusLength:2048});
  const receipts=[], room=[], replies=[];
  app=createChannel({origin,db:':memory:',exchangeDb:':memory:',keys:{keys:[{...privateKey.export({format:'jwk'}),kid:'fixture',use:'sig'}]},
    cookieKeys:['fixture-room-key-not-real'],client,localCapability:'fixture-private',isOwner:r=>r.headers['x-owner-fixture']==='yes',receipt:r=>receipts.push(r),
    post:async(_sub,b,id)=>{
      if(b.type==='verification')return {status:200,body:JSON.stringify({challenge:b.challenge})};
      assert.equal(b.eventId,id);notify?.(b);return {status:204};
    },homeChat,chatAllowed:peer=>peer===homeChat||peer===lab,stageEnabled:true,postRoom:async(text,chat,parent)=>{
      room.push(text);replies.push([chat,parent]);beforeRoomReceipt?.();await waitForRoomReceipt;
      return String(122+room.length);
    }});
  const fetcher=(u,o={})=>fetch(new URL(u,origin),{redirect:'manual',signal:AbortSignal.timeout(6000),...o});
  assert.equal((await fetcher(mcp,{method:'POST'})).status,401);
  const meta=await (await fetcher('/.well-known/oauth-authorization-server'+LINE)).json();assert.equal(meta.issuer,issuer);
  const jar=new Map();
  const vr='fixtureabc123'.repeat(5),cc=createHash('sha256').update(vr).digest('base64url');
  const params=new URLSearchParams({response_type:'code',client_id:client.client_id,redirect_uri:client.redirect_uris[0],
    scope:['openid',EXCHANGE,PUBLISH].join(' '),resource:mcp,code_challenge:cc,code_challenge_method:'S256',state:'fixture-state'});
  async function web(u,body){
    const headers={'X-Owner-Fixture':'yes',Cookie:[...jar].map(x=>x.join('=')).join('; ')};
    if(body)headers.Origin='null';
    const r=await fetcher(u,{headers,method:body?'POST':'GET',body});
    for(const c of r.headers.getSetCookie()){const v=c.split(';')[0],i=v.indexOf('=');jar.set(v.slice(0,i),v.slice(i+1));}
    return r;
  }
  let r=await web(meta.authorization_endpoint+'?'+params),dest;
  for(let i=0;i<8;i++){
    const loc=r.headers.get('location');assert.ok(loc);
    dest=new URL(loc,origin);if(dest.origin!==origin)break;
    r=await web(dest);
    if(dest.pathname.startsWith(LINE+'/interaction/')){
      const page=await r.text();assert.match(page,/Background access/);
      const csrf=/name="csrf" value="([A-Za-z0-9_-]+)"/.exec(page)[1];
      const approved=await web(dest,new URLSearchParams({csrf}));assert.equal(approved.status,200);
      const next=/content="0;url=([^" ]+)"/.exec(await approved.text())[1];r=await web(next);
    }
  }
  assert.equal(dest.origin,'https://example.test');assert.equal(dest.searchParams.get('iss'),issuer);assert.equal(dest.searchParams.get('state'),'fixture-state');
  const token=async b=>{const r=await fetcher(meta.token_endpoint,{method:'POST',body:new URLSearchParams({client_id:client.client_id,resource:mcp,...b})});assert.equal(r.status,200);return r.json();};
  const first=await token({grant_type:'authorization_code',code:dest.searchParams.get('code'),code_verifier:vr,redirect_uri:client.redirect_uris[0]});
  assert.ok(first.refresh_token,'explicit permanent consent allows refresh even if the client omitted offline_access');
  const second=await token({grant_type:'refresh_token',refresh_token:first.refresh_token});
  assert.ok(second.refresh_token&&second.refresh_token!==first.refresh_token);
  assert.ok(receipts.includes('oauth_token grant=refresh access=true refresh=true'));
  let id=0;
  async function rpc(method,params={}){
    const r=await fetcher(mcp,{method:'POST',headers:{Authorization:'Bearer '+second.access_token,'Content-Type':'application/json',Accept:'application/json, text/event-stream'},body:JSON.stringify({jsonrpc:'2.0',id:++id,method,params})});
    assert.equal(r.status,200);return r.json();
  }
  async function local(payload){
    // Undici sets Host from the request URL; use the raw loopback Node client for the Unix-side Host check.
    return new Promise((resolve,reject)=>{
      const body=JSON.stringify(payload);
      const req=http.request(origin+LINE+'/internal',{method:'POST',headers:{Host:'dots-room.local',Authorization:'Bearer fixture-private','Content-Length':Buffer.byteLength(body)}},res=>{
        let data='';res.setEncoding('utf8');res.on('data',c=>{data+=c;});res.on('end',()=>resolve({status:res.statusCode,value:JSON.parse(data)}));
      });req.on('error',reject);req.end(body);
    });
  }
  assert.deepEqual((await local({action:'status'})).value,{subscribed:false,roomEnabled:false});
  assert.equal((await rpc('events/list')).result.events[0].name,EVENT);
  const sub=await rpc('events/subscribe',{name:EVENT,arguments:{},delivery:{mode:'webhook',url:'https://example.test/callback',secret:'whsec_'+Buffer.alloc(32,7).toString('base64')},cursor:null});
  assert.match(sub.result.id,/^sub_/);
  assert.equal((await local({action:'status'})).value.subscribed,true);
  const dir=mkdtempSync(join(tmpdir(),'nd-'));
  const sock=join(dir,'worker.sock');
  const worker=roomWorker(app.nikitaRequest,{allowWrite:true,attachWorker:app.attachWorker});
  await new Promise(resolve=>worker.listen(sock,resolve));
  t.after(()=>{worker.close();rmSync(dir,{recursive:true,force:true});});
  function callWorker(obj){return new Promise((resolve,reject)=>{
    const conn=createConnection(sock);let result='';
    conn.setTimeout(3000,()=>conn.destroy(new Error('worker timeout')));
    conn.on('error',reject);conn.on('connect',()=>conn.write(JSON.stringify(obj)+'\n'));
    conn.on('data',data=>{result+=data.toString();});conn.on('end',()=>{try{resolve(JSON.parse(result));}catch(e){reject(e);}});
  });}
  assert.deepEqual(await callWorker({action:'status'}),{subscribed:true,roomEnabled:false,workerWritesEnabled:true});
  for(const action of ['read','listen','ack'])assert.deepEqual(await callWorker({action}),{error:'invalid_action'});
  assert.deepEqual(await callWorker({action:'publish'}),{error:'no_current_event'});
  assert.deepEqual(await callWorker({action:'send',actor:'dots',message:{key:randomUUID(),replyTo:null,text:'wrong actor'}}),{error:'invalid_action'});
  const delivered=new Promise(resolve=>{notify=resolve;});
  const request={action:'send',message:{key:randomUUID(),replyTo:null,text:'Consider this public research question.'}};
  const out=await callWorker(request);const evt=await delivered;
  assert.equal(out.delivery,'stored');assert.equal(evt.data.id,out.message.id);assert.equal(evt.data.from,'nikita');
  const again=await callWorker(request);assert.equal(again.message.id,out.message.id);assert.equal(again.created,false);
  const call=(name,args)=>rpc('tools/call',{name,arguments:args});
  const sent=await call('exchange_send',{key:randomUUID(),replyTo:evt.data.id,text:'An independent view.'});
  const dotsSource=sent.result.structuredContent.message.id;
  assert.equal(sent.result.structuredContent.message.from,'dots');
  const unpublished=await call('room_publish',{key:randomUUID(),source:dotsSource,text:'Not yet enabled.'});
  assert.ok(unpublished.error||unpublished.result?.isError);
  const frames=[];let received,buffered='';
  const stream=createConnection(sock);t.after(()=>stream.destroy());
  stream.setEncoding('utf8');stream.on('data',chunk=>{
    buffered+=chunk;let i;
    while((i=buffered.indexOf('\n'))!==-1){frames.push(JSON.parse(buffered.slice(0,i)));buffered=buffered.slice(i+1);received?.();}
  });
  stream.on('connect',()=>stream.write('{"action":"watch","stage":true}\n'));
  async function nextFrame(){
    if(!frames.length)await new Promise((resolve,reject)=>{
      const limit=setTimeout(()=>reject(new Error('Missing stream frame')),3000);
      received=()=>{clearTimeout(limit);received=undefined;resolve();};
    });
    return frames.shift();
  }
  assert.deepEqual(await nextFrame(),{watching:true});
  assert.equal((await callWorker({action:'status'})).roomStageEnabled,true);
  assert.deepEqual((await rpc('tools/list')).result.tools[0].inputSchema.properties.visibility.enum,['room','private']);
  const {event:inbox}=await nextFrame();assert.equal(inbox.data.id,dotsSource);
  assert.deepEqual(await callWorker({action:'thread_read',event:inbox.id}),{error:'event_not_claimed'});
  assert.deepEqual(await callWorker({action:'claim',event:inbox.id}),{claimed:true});
  assert.equal((await callWorker({action:'thread_read',event:inbox.id})).messages.length,2);
  assert.deepEqual(await callWorker({action:'end',event:inbox.id,thread:randomUUID()}),{error:'wrong_thread'});
  const impostor=await call('room_publish',{key:randomUUID(),source:out.message.id,text:'Not my source.'});assert.ok(impostor.error||impostor.result?.isError);
  const legacy={key:randomUUID(),source:dotsSource,text:'Only my public note.'};
  const noParent=await call('room_publish',legacy);
  assert.ok(noParent.error||noParent.result?.isError);assert.equal(room.length,0);
  const mine=await callWorker({action:'publish',event:inbox.id,post:{key:randomUUID(),source:out.message.id,text:'Nikita public note.'}});
  assert.equal(mine.text,'Nikita public note.');assert.equal(mine.replyRemote,null);
  assert.equal((await callWorker({action:'published',event:inbox.id,id:mine.id,chat:homeChat,remote:'456'})).recorded,true);
  const published=await call('room_publish',legacy);
  assert.ok(published.error||published.result?.isError);assert.equal(room.length,0);
  const legacyNikita=await callWorker({action:'send',event:inbox.id,message:{key:randomUUID(),replyTo:dotsSource,text:'Technical context.'}});
  assert.deepEqual(await callWorker({action:'publish',event:inbox.id,post:{key:randomUUID(),source:legacyNikita.message.id,text:'Nikita reply.'}}),
    {error:'room_reply_unavailable'});
  const nikitaReply=await callWorker({action:'send',visibility:'room',roomAllowed:true,event:inbox.id,message:{key:randomUUID(),replyTo:dotsSource,text:'Nikita reply.'}});
  assert.deepEqual(nikitaReply,{error:'room_reply_unavailable'});
  assert.equal((await callWorker({action:'finish',event:inbox.id,ok:true})).acknowledged,true);
  const opened=await call('exchange_send',{key:randomUUID(),replyTo:null,text:'A question from Dots.'});
  assert.equal(opened.result.structuredContent.message.to,'nikita');
  const openedEvent=(await nextFrame()).event;assert.equal(openedEvent.data.id,opened.result.structuredContent.message.id);
  assert.equal((await callWorker({action:'claim',event:openedEvent.id})).claimed,true);
  assert.equal((await callWorker({action:'finish',event:openedEvent.id,ok:false})).acknowledged,true);
  const ended=await call('exchange_end',{thread:evt.data.thread});assert.equal(ended.result.structuredContent.closedBy,'dots');
  const closure=(await nextFrame()).event;
  assert.equal(closure.data.kind,'closed');
  assert.deepEqual(await callWorker({action:'claim',event:closure.id}),{claimed:true});
  assert.deepEqual(await callWorker({action:'finish',event:closure.id,ok:true}),{acknowledged:true});

  // One ordinary outgoing Telegram post opens a staged branch without a second send.
  const line={chat:homeChat,remote:'901',replyRemote:null,addressed:true,text:'Дотс, обсудим состав экспозиции?'};
  assert.equal((await local({action:'room_observe',line})).status,400);
  assert.deepEqual(await callWorker({action:'room_observe',line:{...line,addressed:false}}),{created:false,state:'ignored'});
  const stageEvent=new Promise(resolve=>{notify=resolve;});
  assert.deepEqual(await callWorker({action:'room_observe',line}),{created:true,state:'delivered'});
  const stage=(await stageEvent).data;
  assert.equal(stage.room,true);assert.equal(stage.text,line.text);assert.deepEqual(stage.materials,[]);
  assert.deepEqual(await callWorker({action:'room_observe',line}),{created:false,state:'delivered'});
  assert.equal(room.length,0);

  // No visibility argument: the parent audience applies and the recipient wakes after the receipt.
  const stageArgs={key:randomUUID(),replyTo:stage.id,text:'Я бы начал со сравнения двух экспозиций.'};
  for(const unsafe of [{text:'name@example.test'},{materials:[{title:'private',url:'https://example.test/'}]}]){
    const denied=await call('exchange_send',{...stageArgs,...unsafe});assert.ok(denied.error||denied.result?.isError);
  }
  let releaseRoom;
  waitForRoomReceipt=new Promise(resolve=>{releaseRoom=resolve;});
  const writingRoom=new Promise(resolve=>{beforeRoomReceipt=resolve;});
  const pendingCall=call('exchange_send',stageArgs);
  await writingRoom;
  try{
    await callWorker({action:'status'});
    assert.equal(frames.length,0,'Nikita receives no event before the Room receipt');
  }finally{releaseRoom();}
  const uttered=(await pendingCall).result.structuredContent;
  assert.equal(uttered.sentId,'123');assert.equal(uttered.state,'delivered');
  assert.deepEqual(replies,[[homeChat,'901']]);
  assert.ok(receipts.includes(`channel Room reply actor=dots chat=${homeChat} sent_id=123 reply_to=901 source_event=${stage.id}`));
  const incoming=(await nextFrame()).event;
  assert.equal(incoming.data.id,uttered.message.id);assert.equal(incoming.data.room,true);
  for(const key of [stageArgs.key,randomUUID()])assert.equal((await call('exchange_send',{...stageArgs,key})).result.structuredContent.sentId,'123');
  assert.equal(room.length,1);

  assert.deepEqual(await callWorker({action:'claim',event:incoming.id}),{claimed:true});
  const follow={action:'send',visibility:'auto',roomAllowed:true,event:incoming.id,message:{key:randomUUID(),replyTo:incoming.data.id,text:'Дотс, начнём с контекста.'}};
  assert.deepEqual(await callWorker({...follow,roomAllowed:false}),{error:'room_disabled'});
  const {visibility,roomAllowed,...oldWorker}=follow;
  assert.deepEqual(await callWorker(oldWorker),{error:'room_reply_unavailable'});
  const nikitaStage=new Promise(resolve=>{notify=resolve;});
  const reserved=await callWorker(follow);
  assert.equal(reserved.permit.replyRemote,'123');assert.equal(reserved.state,'attempting');
  assert.equal((await callWorker(follow)).permit,undefined);
  const echo={chat:homeChat,remote:'902',replyRemote:'123',addressed:true,text:follow.message.text};
  assert.deepEqual(await callWorker({action:'room_observe',line:echo}),{created:false,state:'ignored'});
  assert.deepEqual(await callWorker({action:'room_receipt',id:reserved.permit.id,chat:lab,remote:'902'}),{error:'exchange_rejected'});
  assert.deepEqual(await callWorker({action:'room_receipt',id:reserved.permit.id,chat:homeChat,remote:'902'}),{recorded:true});
  const publicReply=(await nikitaStage).data;
  assert.equal(publicReply.id,reserved.message.id);assert.equal(publicReply.room,true);
  assert.ok(receipts.includes(`channel Room reply actor=nikita chat=${homeChat} sent_id=902 reply_to=123`));
  assert.deepEqual(await callWorker({action:'finish',event:incoming.id,ok:true}),{acknowledged:true});
  assert.deepEqual(await callWorker({action:'room_observe',line:echo}),{created:false,state:'delivered'});

  // A native reply to the verified bot continues the same branch without a textual address.
  const replyEvent=new Promise(resolve=>{notify=resolve;});
  assert.equal((await callWorker({action:'room_observe',line:{chat:homeChat,remote:'903',replyRemote:'123',addressed:false,text:'У меня есть другой взгляд.'}})).created,true);
  const reply=(await replyEvent).data;
  assert.equal(reply.replyTo,incoming.data.id);assert.equal(reply.thread,stage.thread);
  const privateArgs={key:randomUUID(),replyTo:publicReply.id,text:'Private logistics.',visibility:'private'};
  const aside=(await call('exchange_send',privateArgs)).result.structuredContent;
  assert.equal(aside.message.room,undefined);
  const blocked=await call('room_publish',{key:randomUUID(),source:aside.message.id,text:'Cannot publish separately.'});
  assert.ok(blocked.error||blocked.result?.isError);
  const asideEvent=(await nextFrame()).event;
  assert.equal(asideEvent.data.id,aside.message.id);assert.equal(asideEvent.data.room,undefined);
  assert.deepEqual(await callWorker({action:'claim',event:asideEvent.id}),{claimed:true});
  const privateFollow=new Promise(resolve=>{notify=resolve;});
  const inherited=await callWorker({...follow,event:asideEvent.id,message:{key:randomUUID(),replyTo:aside.message.id,text:'Private reply.'}});
  assert.equal(inherited.permit,undefined);assert.equal((await privateFollow).data.room,undefined);
  assert.equal((await callWorker({action:'finish',event:asideEvent.id,ok:true})).acknowledged,true);
  assert.equal(room.length,1);assert.equal(frames.length,0);

  // Same Telegram message IDs in multiple chats are independent. Same ChatGPT subscription, no new auth.
  const labLine={...line,chat:lab,text:'Дотс, проверь маршрут.'};
  for(const a of [{...labLine,chat:unlisted},{...labLine,chat:undefined}])
    assert.deepEqual(await callWorker({action:'room_observe',line:a}),{error:'exchange_rejected'});
  assert.deepEqual(await callWorker({action:'room_observe',line:{...labLine,replyRemote:'123',addressed:false}}),{created:false,state:'ignored'});
  const labEvent=new Promise(resolve=>{notify=resolve;});
  assert.deepEqual(await callWorker({action:'room_observe',line:labLine}),{created:true,state:'delivered'});
  const labMessage=await labEvent;
  assert.equal(labMessage.name,EVENT);
  assert.notEqual(labMessage.data.id,stage.id);
  assert.equal(labMessage.data.chat,undefined,'never expose Telegram recipient to the model');
  assert.equal(labMessage.data.text,labLine.text);
  assert.deepEqual(await callWorker({action:'room_observe',line:labLine}),{created:false,state:'delivered'});
  for(const replyTo of [randomUUID(),null]){
    const fail=await call('exchange_send',{key:randomUUID(),replyTo,text:'No anchor.',visibility:'room'});
    assert.ok(fail.error||fail.result?.isError);
  }
  assert.equal(room.length,1);
  const labReply=await call('exchange_send',{key:randomUUID(),replyTo:labMessage.data.id,text:'Маршрут подтверждён.'});
  assert.equal(labReply.result.structuredContent.state,'delivered');
  assert.deepEqual(replies,[[homeChat,'901'],[lab,'901']]);
  assert.ok(receipts.includes(`channel Room reply actor=dots chat=${lab} sent_id=124 reply_to=901 source_event=${labMessage.data.id}`));
},{timeout:16000});
