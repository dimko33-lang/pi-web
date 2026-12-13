import { test } from 'node:test';
import assert from 'node:assert/strict';
import { randomUUID } from 'node:crypto';
import { mkdtempSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { DatabaseSync } from 'node:sqlite';
import { openExchange as open } from './exchange.mjs';

const homeChat='-1002000000010',lab='-1002000000011';
const openExchange=(path,options)=>open(path,{homeChat,chatAllowed:p=>p===homeChat||p===lab,...options});

const nikita={actor:'nikita',binding:'test-line'};
const dots={actor:'dots',binding:nikita.binding};
const input=(text,replyTo=null)=>({key:randomUUID(),text,replyTo});

test('Either agent can initiate; addressed replies stay in the same private thread',()=>{
  const e=openExchange(':memory:');
  try{
    const m=e.send(dots,{...input('Compare two public sources'),materials:[{title:'Reference',url:'https://example.test/reference'}]}).message;
    const n=e.send(nikita,input('Do the sources measure the same thing?',m.id)).message;
    const r=e.send(dots,input('The samples differ.',n.id)).message;
    assert.deepEqual(e.read(nikita,m.thread).map(x=>[x.from,x.to,x.replyTo]),[
      ['dots','nikita',null],['nikita','dots',m.id],['dots','nikita',n.id],
    ]);
    assert.equal(r.thread,m.id);
    assert.deepEqual(e.roomView(nikita.binding),[]);
    assert.throws(()=>e.send(dots,input('Reply to self',m.id)),/Reply target/);
    const other={...nikita,binding:'other-grant'};
    assert.throws(()=>e.send(other,input('Cross-grant reply',m.id)),/Reply target/);
    assert.deepEqual(e.read(other,m.thread),[]);
  }finally{e.close();}
});

test('Legacy Room inheritance follows the confirmed source UUID, never text or an unconfirmed attempt',()=>{
  const dir=mkdtempSync(join(tmpdir(),'dots-audience-'));
  const path=join(dir,'exchange.sqlite');
  const e=openExchange(path,{allowRoom:()=>true});
  try{
    const root=e.observeRoom(nikita,{chat:homeChat,remote:'50',replyRemote:null,addressed:true,text:'A public starting point'}).message;
    const linked=e.send(dots,input('Old reply',root.id)).message;
    const sameText=e.send(dots,input('Old reply',root.id)).message;
    const post=randomUUID();
    const db=new DatabaseSync(path);
    try{
      db.prepare('INSERT INTO exchange_room (id,binding,author,nonce,source,body,created,chat_id) VALUES (?,?,?,?,?,?,?,?)')
        .run(post,dots.binding,'dots',randomUUID(),linked.id,'A separately authored old public post',Date.now(),homeChat);
      db.prepare("INSERT INTO exchange_room_attempt VALUES (?,'uncertain',NULL)").run(post);
      assert.equal(e.audience(nikita,linked.id,'auto'),'private');
      db.prepare("UPDATE exchange_room_attempt SET state='delivered',remote_id='51' WHERE id=?").run(post);
    }finally{db.close();}
    assert.equal(e.audience(nikita,linked.id,'auto'),'room');
    assert.equal(e.audience(nikita,sameText.id,'auto'),'private');
    assert.equal(e.audience(nikita,linked.id,'private'),'private');
    assert.equal(e.speak(nikita,input('A new public answer',linked.id)).permit.replyRemote,'51');
    assert.throws(()=>e.speak(nikita,input('No public anchor',sameText.id)),/no confirmed post/);
    assert.throws(()=>e.audience({...nikita,binding:'other'},linked.id,'auto'),/Reply target unavailable/);
  }finally{e.close();rmSync(dir,{recursive:true,force:true});}
});

test('Ten messages per author are a ceiling, not a required number of turns',()=>{
  const e=openExchange(':memory:',{allowRoom:()=>true});
  try{
    const first=e.observeRoom(nikita,{chat:homeChat,remote:'50',replyRemote:null,addressed:true,text:'A starting point'}).message;
    const response=e.speak(dots,input('My perspective',first.id));
    assert.equal(response.permit.replyRemote,'50');
    assert.equal(e.finishPublication(dots,response.permit.id,'60',true,homeChat),true);
    const reply=response.message;
    for(let i=2;i<=10;i++){
      const p=input(`Follow-up ${i}`,reply.id);
      if(i%2){
        const speech=e.speak(nikita,p);
        assert.equal(e.finishPublication(nikita,speech.permit.id,String(100+i),true,homeChat),true);
      }else e.send(nikita,p);
    }
    assert.throws(()=>e.send(nikita,input('Eleventh message',reply.id)),/Ten-message limit/);
    // One author reaching the cap does not consume any of the other's quota.
    for(let i=2;i<=10;i++)e.send(dots,input(`Response ${i}`,first.id));
    assert.throws(()=>e.send(dots,input('Eleventh response',first.id)),/Ten-message limit/);
    assert.equal(e.read(nikita,first.thread).length,20);
    assert.equal(e.end(dots,first.thread).closedBy,'dots');
  }finally{e.close();}
});

test('Either agent may end immediately; previous deliveries remain idempotent',()=>{
  const e=openExchange(':memory:');
  try{
    for(const pair of [[nikita,dots],[dots,nikita]]){
      const [starter,closer]=pair;
      const payload=input('Optional discussion');
      const {message}=e.send(starter,payload);
      assert.throws(()=>e.end({...closer,binding:'other'},message.thread),/unavailable/);
      assert.deepEqual(e.end(closer,message.thread),{thread:message.thread,closedBy:closer.actor,created:true});
      assert.deepEqual(e.end(starter,message.thread),{thread:message.thread,closedBy:closer.actor,created:false});
      assert.throws(()=>e.send(closer,input('After closure',message.id)),/Thread closed/);
      assert.deepEqual(e.send(starter,payload),{message,created:false});
    }
  }finally{e.close();}
});

test('Source publication and author are separate from transport and fail closed',()=>{
  let allow=false;
  const e=openExchange(':memory:',{allowRoom:({text})=>allow && text==='Public finding.'});
  try{
    const m=e.send(nikita,input('Private working material')).message;
    const p={key:randomUUID(),source:m.id,text:'Public finding.'};
    assert.throws(()=>e.publish(nikita,p),/not authorized/);
    allow=true;
    assert.throws(()=>e.publish(dots,p),/not owned/);
    assert.throws(()=>e.publish(nikita,{...p,author:'dots'}));
    assert.throws(()=>e.publish(nikita,{...p,text:'Private working material'}),/not authorized/);
    const post=e.publish(nikita,p);
    assert.deepEqual(e.publish(nikita,p),{id:post.id,created:false});
    const room=e.roomView(nikita.binding);
    assert.deepEqual(room.map(({author,body})=>({author,body})),[{author:'nikita',body:'Public finding.'}]);
    assert.ok(!JSON.stringify(room).includes(m.id));
  }finally{e.close();}
});

test('A claimed private turn and an uncertain Room write do not replay on restart',()=>{
  const dir=mkdtempSync(join(tmpdir(),'exchange-test-')),path=join(dir,'exchange.sqlite');
  let e=openExchange(path,{allowRoom:()=>true});
  try{
    const n=e.send(nikita,input('Private starting point')).message;
    const message=e.send(dots,input('Private response',n.id)).message;
    assert.equal(e.claimNikita(nikita,message.id),true);
    assert.equal(e.claimNikita(nikita,message.id),false);
    const req={key:randomUUID(),source:n.id,text:'Explicitly public note'};
    const pub=e.publish(nikita,req);
    assert.equal(e.beginPublication(nikita,pub.id).text,req.text);
    assert.equal(e.resolve(dots,n.id,'received'),true);
    assert.throws(()=>e.speak(nikita,input('Missing Room parent',message.id)),/no confirmed post/);
    const opener=e.observeRoom(nikita,{chat:lab,remote:'88',replyRemote:null,addressed:true,text:'Laboratory topic'}).message;
    assert.equal(e.resolve(dots,opener.id,'received'),true);
    const line=input('One public reply already attempting.',opener.id);
    const stage=e.speak(dots,line);
    assert.equal(e.pending(nikita),null,'nothing goes to MCP before a Room receipt');
    assert.equal(e.read(nikita,opener.thread).some(m=>m.id===stage.message.id),false);
    assert.throws(()=>e.finishPublication(nikita,pub.id,'89',true,homeChat),/Public post unavailable/);
    assert.throws(()=>e.finishPublication(nikita,stage.permit.id,'89',true,lab),/Public post unavailable/);
    e.close();e=openExchange(path,{allowRoom:()=>true});
    assert.equal(e.pending(nikita),null,'no ghost turn after uncertain Room write');
    assert.equal(e.speak(dots,line).state,'uncertain');
    assert.equal(e.speak(dots,{...line,key:randomUUID()}).permit,undefined);
    assert.equal(e.finishPublication(dots,stage.permit.id,'89',true,lab),false);
    assert.equal(e.pending(nikita),null);assert.equal(e.claimNikita(nikita,message.id),false);
    assert.equal(e.publish(nikita,{...req,key:randomUUID()}).id,pub.id);
    const old=e.beginPublication(nikita,pub.id);
    assert.equal(old.state,'uncertain');assert.equal(old.text,undefined);
    assert.throws(()=>e.beginPublication(dots,pub.id));
  }finally{e.close();rmSync(dir,{recursive:true});}
});

test('Migration preserves only known historical Room anchors; removing Lab never reroutes its replies',()=>{
  const dir=mkdtempSync(join(tmpdir(),'dots-migrate-')),path=join(dir,'exchange.sqlite');
  let e=openExchange(path,{allowRoom:()=>true});
  try{
    const line={chat:homeChat,remote:'51',replyRemote:null,addressed:true,text:'Historical Room source'};
    const home=e.observeRoom(nikita,line).message;
    e.resolve(dots,home.id,'received');e.close();
    const db=new DatabaseSync(path);
    try{db.exec('DROP TRIGGER exchange_room_require_chat; DROP INDEX exchange_room_chat; ALTER TABLE exchange_room DROP COLUMN chat_id');}
    finally{db.close();}
    e=openExchange(path,{allowRoom:()=>true});
    const old=e.speak(dots,input('Reply to the historical source',home.id));
    assert.deepEqual([old.permit.chat,old.permit.replyRemote],[homeChat,'51']);
    const l=e.observeRoom(nikita,{...line,chat:lab}).message;e.close();
    e=openExchange(path,{allowRoom:()=>true,chatAllowed:p=>p===homeChat});
    assert.throws(()=>e.speak(dots,input('Do not publish in home',l.id)),/no confirmed post/);
    assert.throws(()=>e.observeRoom(nikita,{...line,chat:lab}));
  }finally{e.close();rmSync(dir,{recursive:true,force:true});}
});

test('Retries reuse the same event identity even after restart',()=>{
  const dir=mkdtempSync(join(tmpdir(),'exchange-test-')),path=join(dir,'exchange.sqlite');
  let e=openExchange(path);
  try{
    const payload=input('Independently verify these public findings.');
    const first=e.send(nikita,payload);
    e.close();e=openExchange(path);
    assert.deepEqual(e.send(nikita,payload),{message:first.message,created:false});
    assert.throws(()=>e.send(nikita,{...payload,text:'A different task'}),/Idempotency key conflict/);
    assert.throws(()=>e.send(nikita,{...payload,from:'dots'}));
  }finally{e.close();rmSync(dir,{recursive:true});}
});
