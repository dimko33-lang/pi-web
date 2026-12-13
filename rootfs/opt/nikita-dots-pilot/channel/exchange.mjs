// Local candidate: durable, two-party conversation with a separate Room outbox.
// A trusted transport, not RPC input, supplies the actor and channel binding.
import { DatabaseSync } from 'node:sqlite';
import { randomUUID } from 'node:crypto';
import { z } from 'zod';

const uuid=z.string().uuid();
const actor=z.enum(['nikita','dots']);
const identitySchema=z.object({actor,binding:z.string().min(1).max(128)}).strict();
const link=z.string().url().max(2048).refine(raw=>{
  const u=new URL(raw);return u.protocol==='https:' && !u.username && !u.password;
});
const messageSchema=z.object({key:uuid,replyTo:uuid.nullable(),text:z.string().trim().min(1).max(8000),
  materials:z.array(z.object({title:z.string().trim().min(1).max(160),url:link}).strict()).max(8).default([])}).strict();
const publicationSchema=z.object({key:uuid,source:uuid,text:z.string().trim().min(1).max(3500)}).strict();
const recipient=name=>name==='nikita'?'dots':'nikita';
export class RoomReplyUnavailable extends Error {}

export function openExchange(path,{allowRoom=()=>false,homeChat,chatAllowed}={}){
  if(typeof chatAllowed!=='function'||(homeChat!==null&&(typeof homeChat!=='string'||!chatAllowed(homeChat))))throw new Error('Missing Dots chat policy');
  if(homeChat===null)chatAllowed=()=>false;
  const db=new DatabaseSync(path);
  db.exec(`PRAGMA journal_mode=WAL; PRAGMA synchronous=FULL; PRAGMA foreign_keys=ON;
    CREATE TABLE IF NOT EXISTS exchange_message (
      seq INTEGER PRIMARY KEY, id TEXT NOT NULL UNIQUE, binding TEXT NOT NULL,
      author TEXT NOT NULL, target TEXT NOT NULL, nonce TEXT NOT NULL,
      thread TEXT NOT NULL, reply_to TEXT REFERENCES exchange_message(id),
      payload TEXT NOT NULL, created INTEGER NOT NULL,
      UNIQUE (binding, author, nonce)
    );
    CREATE INDEX IF NOT EXISTS exchange_thread ON exchange_message(binding,thread,seq);
    CREATE TABLE IF NOT EXISTS exchange_delivery (
      seq INTEGER PRIMARY KEY, id TEXT NOT NULL UNIQUE, binding TEXT NOT NULL,
      target TEXT NOT NULL, payload TEXT NOT NULL, created INTEGER NOT NULL,
      state TEXT NOT NULL DEFAULT 'queued', attempts INTEGER NOT NULL DEFAULT 0
    );
    CREATE INDEX IF NOT EXISTS exchange_queue ON exchange_delivery(binding,target,state,seq);
    CREATE TABLE IF NOT EXISTS exchange_closed (
      binding TEXT NOT NULL, thread TEXT NOT NULL REFERENCES exchange_message(id),
      author TEXT NOT NULL, created INTEGER NOT NULL,
      PRIMARY KEY (binding, thread)
    );
    CREATE TABLE IF NOT EXISTS exchange_room (
      seq INTEGER PRIMARY KEY, id TEXT NOT NULL UNIQUE, binding TEXT NOT NULL,
      author TEXT NOT NULL, nonce TEXT NOT NULL, source TEXT NOT NULL REFERENCES exchange_message(id),
      body TEXT NOT NULL, created INTEGER NOT NULL,
      UNIQUE (binding, author, nonce)
    );`);
  // The old schema could only write to the fixed home Room. Attribute those rows once;
  // never infer a chat for a new/missing anchor, and never modify historical deliveries.
  if(!db.prepare('PRAGMA table_info(exchange_room)').all().some(column=>column.name==='chat_id')){
    db.exec('BEGIN IMMEDIATE');
    try{
      if(homeChat===null && db.prepare('SELECT 1 FROM exchange_room LIMIT 1').get())throw new Error('Set the original home chat before migration');
      db.exec('ALTER TABLE exchange_room ADD COLUMN chat_id TEXT');
      db.prepare('UPDATE exchange_room SET chat_id=?').run(homeChat);
      db.exec('COMMIT');
    }catch(error){db.exec('ROLLBACK');throw error;}
  }
  db.exec(`CREATE INDEX IF NOT EXISTS exchange_room_chat ON exchange_room(binding,author,chat_id);
    CREATE TRIGGER IF NOT EXISTS exchange_room_require_chat BEFORE INSERT ON exchange_room
    WHEN NEW.chat_id IS NULL BEGIN SELECT RAISE(ABORT,'Telegram chat is required'); END;`);
  const lookup=db.prepare('SELECT * FROM exchange_message WHERE binding=? AND id=?');
  const find=db.prepare('SELECT * FROM exchange_message WHERE binding=? AND author=? AND nonce=?');
  const findPost=db.prepare('SELECT * FROM exchange_room WHERE binding=? AND author=? AND nonce=?');
  const sourcePost=db.prepare('SELECT * FROM exchange_room WHERE binding=? AND author=? AND source=? ORDER BY seq LIMIT 1');
  const authorCount=db.prepare('SELECT count(*) AS n FROM exchange_message WHERE binding=? AND thread=? AND author=?');
  const closed=db.prepare('SELECT author,created FROM exchange_closed WHERE binding=? AND thread=?');
  const addClose=db.prepare('INSERT INTO exchange_closed (binding,thread,author,created) VALUES (?,?,?,?)');
  const add=db.prepare('INSERT INTO exchange_message (id,binding,author,target,nonce,thread,reply_to,payload,created) VALUES (?,?,?,?,?,?,?,?,?)');
  const addPost=db.prepare('INSERT INTO exchange_room (id,binding,author,nonce,source,body,created,chat_id) VALUES (?,?,?,?,?,?,?,?)');
  const thread=db.prepare('SELECT * FROM exchange_message WHERE binding=? AND thread=? ORDER BY seq');
  const enqueue=db.prepare('INSERT INTO exchange_delivery (id,binding,target,payload,created) VALUES (?,?,?,?,?)');
  const next=db.prepare("SELECT id, payload, created, attempts FROM exchange_delivery WHERE binding=? AND target=? AND state='queued' ORDER BY seq LIMIT 1");
  const retry=db.prepare("UPDATE exchange_delivery SET attempts=attempts+1 WHERE id=? AND binding=? AND target=? AND state='queued'");
  const resolve=db.prepare("UPDATE exchange_delivery SET state=? WHERE id=? AND binding=? AND target=? AND state='queued'");
  const claim=db.prepare("UPDATE exchange_delivery SET state='processing',attempts=attempts+1 WHERE id=? AND binding=? AND target='nikita' AND state='queued'");
  const settle=db.prepare("UPDATE exchange_delivery SET state=? WHERE id=? AND binding=? AND target='nikita' AND state='processing'");
  // After a worker/channel crash we cannot know what its model already did. Never replay a claimed turn automatically.
  db.exec("UPDATE exchange_delivery SET state='failed' WHERE target='nikita' AND state='processing'");
  const count=db.prepare("SELECT count(*) AS n FROM exchange_delivery WHERE binding=? AND state IN ('queued','processing','awaiting_room')");
  const emit=(id,who,to,event)=>enqueue.run(id,who.binding,to,JSON.stringify(event),Date.now());
  // Existing queued records and reserved attempts are not re-sent on restart. A missing receipt is ambiguous.
  db.exec(`CREATE TABLE IF NOT EXISTS exchange_room_attempt (
    id TEXT PRIMARY KEY REFERENCES exchange_room(id), state TEXT NOT NULL, remote_id TEXT
  );
  UPDATE exchange_room_attempt SET state='uncertain' WHERE state='attempting';`);
  const roomAttempt=db.prepare("INSERT OR IGNORE INTO exchange_room_attempt VALUES (?,'attempting',NULL)");
  const roomState=db.prepare('SELECT state,remote_id FROM exchange_room_attempt WHERE id=?');
  const roomOwn=db.prepare('SELECT source,body,chat_id FROM exchange_room WHERE id=? AND binding=? AND author=?');
  const roomSettle=db.prepare("UPDATE exchange_room_attempt SET state=?,remote_id=? WHERE id=? AND state='attempting'");
  const roomRemote=db.prepare(`SELECT p.source,p.body,a.remote_id FROM exchange_room_attempt a
    JOIN exchange_room p ON p.id=a.id WHERE p.binding=? AND p.author=? AND p.chat_id=? AND a.state='delivered' AND a.remote_id=? LIMIT 1`);
  const roomEcho=db.prepare(`SELECT 1 FROM exchange_room p JOIN exchange_room_attempt a ON a.id=p.id
    WHERE p.binding=? AND p.author=? AND p.chat_id=? AND p.body=? AND p.created>=? AND a.state IN ('attempting','uncertain') LIMIT 1`);
  const deliveredSource=db.prepare(`SELECT a.remote_id,p.chat_id FROM exchange_room p JOIN exchange_room_attempt a ON a.id=p.id
    WHERE p.binding=? AND p.author=? AND p.source=? AND a.state='delivered' LIMIT 1`);
  const roomHold=db.prepare("UPDATE exchange_delivery SET state='awaiting_room' WHERE id=? AND state='queued'");
  const roomRelease=db.prepare("UPDATE exchange_delivery SET state=? WHERE id=? AND state='awaiting_room'");
  const samePublicReply=db.prepare(`SELECT * FROM exchange_message WHERE binding=? AND author=? AND reply_to=? AND payload=? LIMIT 1`);
  // The attempt might have reached Telegram before a crash. Never retry it or deliver a ghost turn.
  db.exec("UPDATE exchange_delivery SET state='failed' WHERE state='awaiting_room'");
  const publicView=db.prepare('SELECT id,author,body,created FROM exchange_room WHERE binding=? ORDER BY seq');
  const atomic=fn=>{
    db.exec('BEGIN IMMEDIATE');
    try{const result=fn();db.exec('COMMIT');return result;}catch(e){db.exec('ROLLBACK');throw e;}
  };
  const view=row=>({id:row.id,thread:row.thread,replyTo:row.reply_to,from:row.author,to:row.target,
    ...JSON.parse(row.payload)});
  const remoteId=z.string().regex(/^[1-9][0-9]{0,15}$/).refine(raw=>Number.isSafeInteger(Number(raw)));
  const observedSchema=z.object({chat:z.string().refine(chatAllowed),remote:remoteId,replyRemote:remoteId.nullable(),addressed:z.boolean(),
    text:z.string().trim().min(1).max(3500)}).strict();
  function insert(who,m,payload){
    const parent=m.replyTo===null?null:lookup.get(who.binding,m.replyTo);
    if(m.replyTo!==null && (!parent || parent.target!==who.actor))throw new Error('Reply target unavailable');
    const id=randomUUID(), channel=parent?.thread??id;
    if(closed.get(who.binding,channel))throw new Error('Thread closed');
    if(authorCount.get(who.binding,channel,who.actor).n>=10)throw new Error('Ten-message limit for this author');
    if(count.get(who.binding).n>=32)throw new Error('Pending delivery limit reached');
    add.run(id,who.binding,who.actor,recipient(who.actor),m.key,channel,m.replyTo,payload,Date.now());
    const message=view(lookup.get(who.binding,id));
    emit(id,who,message.to,{kind:'message',...message});
    return message;
  }
  function existing(who,m,payload){
    const old=find.get(who.binding,who.actor,m.key);
    if(old && (old.reply_to!==m.replyTo || old.payload!==payload))throw new Error('Idempotency key conflict');
    return old;
  }
  function replyAnchor(who,parent,supportsReply=true){
    if(parent===null)return null;
    if(!supportsReply)throw new RoomReplyUnavailable('This publisher cannot attach a Telegram reply');
    const confirmed=deliveredSource.get(who.binding,recipient(who.actor),parent);
    if(!confirmed?.remote_id||!chatAllowed(confirmed.chat_id))
      throw new RoomReplyUnavailable('The addressed message has no confirmed post in an allowed Telegram chat');
    return {chat:confirmed.chat_id,replyRemote:remoteId.parse(confirmed.remote_id)};
  }
  function registerStage(who,m,payload,observed){
    if(allowRoom({binding:who.binding,author:who.actor,text:m.text,stage:true})!==true)throw new Error('Public line disabled or text rejected');
    const parent=replyAnchor(who,m.replyTo);
    if(!observed&&!parent&&who.actor==='dots')throw new RoomReplyUnavailable('A Dots Telegram reply requires a confirmed source');
    const chat=observed?.chat??parent?.chat??homeChat;
    if(!chatAllowed(chat)||(parent&&parent.chat!==chat))throw new RoomReplyUnavailable('Telegram chat could not be confirmed');
    const message=insert(who,m,payload), id=randomUUID();
    addPost.run(id,who.binding,who.actor,m.key,message.id,m.text,Date.now(),chat);
    roomAttempt.run(id);
    if(observed){roomSettle.run('delivered',observed.remote,id);return {message,created:true,state:'delivered',sentId:observed.remote};}
    roomHold.run(message.id);
    return {message,created:true,state:'attempting',permit:{id,text:m.text,chat,replyRemote:parent?.replyRemote??null}};
  }
  function audience(trusted,replyTo,visibility){
    const who=identitySchema.parse(trusted);
    if(!['auto','room','private'].includes(visibility))throw new Error('Unknown audience');
    if(replyTo===null)return visibility==='room'?'room':'private';
    const parent=lookup.get(who.binding,uuid.parse(replyTo));
    if(!parent||parent.target!==who.actor)throw new Error('Reply target unavailable');
    if(visibility!=='auto')return visibility;
    // Legacy publication is evidence only through the durable source UUID -> confirmed Telegram ID join.
    return view(parent).room===true||deliveredSource.get(who.binding,parent.author,parent.id)?.remote_id?'room':'private';
  }
  return {
    audience,
    send(trusted,input){
      const who=identitySchema.parse(trusted), m=messageSchema.parse(input);
      const payload=JSON.stringify({text:m.text,materials:m.materials});
      return atomic(()=>{
        const old=existing(who,m,payload);
        return old?{message:view(old),created:false}:{message:insert(who,m,payload),created:true};
      });
    },
    speak(trusted,input){
      const who=identitySchema.parse(trusted), m=messageSchema.parse(input);
      if(m.materials.length || m.text.length>3500)throw new Error('A public line is text only');
      const payload=JSON.stringify({text:m.text,materials:[],room:true});
      return atomic(()=>{
        const old=existing(who,m,payload) ?? (m.replyTo && samePublicReply.get(who.binding,who.actor,m.replyTo,payload));
        if(old){
          const post=sourcePost.get(who.binding,who.actor,old.id), a=roomState.get(post.id);
          return {message:view(old),created:false,state:a.state,sentId:a.remote_id};
        }
        return registerStage(who,m,payload,null);
      });
    },
    observeRoom(trusted,input){
      const who=identitySchema.parse(trusted), line=observedSchema.parse(input);
      if(who.actor!=='nikita')throw new Error('Wrong Room sender');
      return atomic(()=>{
        const prior=roomRemote.get(who.binding,who.actor,line.chat,line.remote);
        if(prior)return {created:false,state:'delivered',sentId:line.remote};
        // Telegram can emit the outgoing update before the worker records sendMessage's receipt.
        if(roomEcho.get(who.binding,who.actor,line.chat,line.text,Date.now()-3_600_000))return {created:false,state:'ignored'};
        const parent=line.replyRemote?roomRemote.get(who.binding,'dots',line.chat,line.replyRemote):null;
        if(!parent&&!line.addressed)return {created:false,state:'ignored'};
        const payload=JSON.stringify({text:line.text,materials:[],room:true});
        return registerStage(who,{key:randomUUID(),replyTo:parent?.source??null,text:line.text},payload,line);
      });
    },
    read(trusted,id){
      const who=identitySchema.parse(trusted);
      return thread.all(who.binding,uuid.parse(id)).map(view).filter(m=>
        !m.room||deliveredSource.get(who.binding,m.from,m.id));
    },
    end(trusted,id){
      const who=identitySchema.parse(trusted), channel=uuid.parse(id);
      return atomic(()=>{
        const root=lookup.get(who.binding,channel);
        if(!root || root.thread!==channel)throw new Error('Thread unavailable');
        const existing=closed.get(who.binding,channel);
        if(existing)return {thread:channel,closedBy:existing.author,created:false};
        addClose.run(who.binding,channel,who.actor,Date.now());
        emit(randomUUID(),who,recipient(who.actor),{kind:'closed',thread:channel,from:who.actor,to:recipient(who.actor)});
        return {thread:channel,closedBy:who.actor,created:true};
      });
    },
    publish(trusted,input,{supportsReply=true}={}){
      const who=identitySchema.parse(trusted), p=publicationSchema.parse(input);
      return atomic(()=>{
        const source=lookup.get(who.binding,p.source);
        if(!source || source.author!==who.actor)throw new Error('Publication source is not owned by this author');
        if(source.reply_to!==null)throw new RoomReplyUnavailable('Use one exchange send for an addressed Room reply');
        const existing=findPost.get(who.binding,who.actor,p.key);
        if(existing){
          if(existing.source!==p.source || existing.body!==p.text)throw new Error('Idempotency key conflict');
          return {id:existing.id,created:false};
        }
        const prior=sourcePost.get(who.binding,who.actor,p.source);
        if(prior){
          if(prior.body!==p.text)throw new Error('Already selected for this source');
          return {id:prior.id,created:false};
        }
        // Never infer that private content is publishable. The Room adapter must
        // install a trusted binding, separate publishing authority and a content gate.
        if(allowRoom({binding:who.binding,author:who.actor,text:p.text})!==true)throw new Error('Room publication not authorized');
        replyAnchor(who,source.reply_to,supportsReply);
        const id=randomUUID();addPost.run(id,who.binding,who.actor,p.key,p.source,p.text,Date.now(),homeChat);
        return {id,created:true};
      });
    },
    roomView(binding){
      // Room publisher side only. Never return private text/materials, grant IDs or internal replies.
      return publicView.all(z.string().min(1).max(128).parse(binding));
    },
    beginPublication(trusted,id,{supportsReply=true}={}){
      const who=identitySchema.parse(trusted), key=uuid.parse(id);
      return atomic(()=>{
        const row=roomOwn.get(key,who.binding,who.actor);
        if(!row)throw new Error('Public post unavailable');
        const prior=roomState.get(key);
        if(prior)return {id:key,...prior};
        const parent=replyAnchor(who,lookup.get(who.binding,row.source).reply_to,supportsReply);
        if(!chatAllowed(row.chat_id)||(parent&&parent.chat!==row.chat_id))throw new RoomReplyUnavailable('Telegram chat could not be confirmed');
        if(roomAttempt.run(key).changes!==1)throw new Error('Room reservation not acquired');
        return {id:key,text:row.body,state:'attempting',chat:row.chat_id,replyRemote:parent?.replyRemote??null};
      });
    },
    publicationAnchor(trusted,id){
      const who=identitySchema.parse(trusted),post=roomOwn.get(uuid.parse(id),who.binding,who.actor);
      const parent=post?replyAnchor(who,lookup.get(who.binding,post.source).reply_to):null;
      return parent?.chat===post?.chat_id?parent:null;
    },
    finishPublication(trusted,id,remoteId,stageOnly,chat){
      const who=identitySchema.parse(trusted),key=uuid.parse(id);
      const remote=z.string().regex(/^[1-9][0-9]{0,15}$/).refine(raw=>Number.isSafeInteger(Number(raw))).nullable().parse(remoteId);
      return atomic(()=>{
        const post=roomOwn.get(key,who.binding,who.actor);
        if(!post||post.chat_id!==chat||!chatAllowed(chat)||(stageOnly&&view(lookup.get(who.binding,post.source)).room!==true))
          throw new Error('Public post unavailable');
        const recorded=roomSettle.run(remote?'delivered':'uncertain',remote,key).changes===1;
        if(recorded)roomRelease.run(remote?'queued':'failed',post.source);
        return recorded;
      });
    },
    abandonNikitaStage(){
      // A broken worker stream might already have posted. Never retry a reservation automatically.
      return atomic(()=>db.exec(`UPDATE exchange_room_attempt SET state='uncertain' WHERE id IN (
        SELECT p.id FROM exchange_room p JOIN exchange_delivery d ON d.id=p.source
        WHERE p.author='nikita' AND d.state='awaiting_room');
        UPDATE exchange_delivery SET state='failed' WHERE state='awaiting_room' AND target='dots';`));
    },
    claimNikita(trusted,id){
      const who=identitySchema.parse(trusted);
      return who.actor==='nikita'&&claim.run(uuid.parse(id),who.binding).changes===1;
    },
    finishNikita(trusted,id,ok){
      const who=identitySchema.parse(trusted);
      return who.actor==='nikita'&&settle.run(ok===true?'received':'failed',uuid.parse(id),who.binding).changes===1;
    },
    pending(trusted){
      const who=identitySchema.parse(trusted),row=next.get(who.binding,who.actor);
      return row?{id:row.id,data:JSON.parse(row.payload),created:row.created,attempts:row.attempts}:null;
    },
    attempt(trusted,id){
      const who=identitySchema.parse(trusted);
      return retry.run(uuid.parse(id),who.binding,who.actor).changes===1;
    },
    resolve(trusted,id,status){
      const who=identitySchema.parse(trusted),state=z.enum(['received','failed']).parse(status);
      return resolve.run(state,uuid.parse(id),who.binding,who.actor).changes===1;
    },
    close(){db.close();},
  };
}
