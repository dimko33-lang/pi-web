import http from 'node:http';
import { chmodSync, readFileSync, writeFileSync } from 'node:fs';
import { generateKeyPairSync, randomBytes } from 'node:crypto';
import { createChannel, LINE } from './channel.mjs';
import { roomWorker } from './room-worker.mjs';
import { loadRoomBot } from './room-bot.mjs';
import { loadDotsChats } from './dots-chats.mjs';

const dir=process.env.STATE_DIRECTORY, run=process.env.RUNTIME_DIRECTORY;
const origin=process.env.PILOT_ORIGIN;
if(!dir||!run||origin!=='https://@@PANEL_HOST@@')throw new Error('Missing channel service configuration');
function secret(name,generate){
  const file=dir+'/'+name;
  try{return readFileSync(file,'utf8');}catch(error){if(error.code!=='ENOENT')throw error;}
  const value=generate();writeFileSync(file,value,{mode:0o600,flag:'wx'});return value;
}
const keys=JSON.parse(secret('room-signing.json',()=>{
  const {privateKey}=generateKeyPairSync('rsa',{modulusLength:2048});
  return JSON.stringify({keys:[{...privateKey.export({format:'jwk'}),kid:randomBytes(12).toString('hex'),use:'sig'}]});
}));
const cookieKeys=[secret('room-cookie-key',()=>randomBytes(48).toString('base64url'))];
const cap=secret('room-local-capability',()=>randomBytes(48).toString('base64url'));
const internal=Symbol('internal');
const {homeChat,chatAllowed}=loadDotsChats();
if(!homeChat && process.env.DOTS_ROOM_PUBLICATION==='1')throw new Error('Publication requires a configured home chat');
const postRoom=process.env.DOTS_ROOM_PUBLICATION==='1'?loadRoomBot(process.env.CREDENTIALS_DIRECTORY,{homeChat,chatAllowed}):undefined;
const app=createChannel({origin,db:dir+'/room-auth.sqlite',exchangeDb:dir+'/room-exchange.sqlite',keys,cookieKeys,localCapability:cap,postRoom,homeChat,chatAllowed,
  stageEnabled:process.env.DOTS_ROOM_STAGE==='1',isOwner:req=>!req[internal]&&req.headers['x-pilot-owner']==='1',receipt:line=>console.log(line)});
function serve(kind,mode){
  const path=`${run}/${kind}.sock`;
  const server=http.createServer({maxHeaderSize:16384,requestTimeout:12000,headersTimeout:10000},(req,res)=>{
    const raw=req.url??'';
    if((raw===LINE+'/internal')!==(kind==='local'))return res.writeHead(404).end();
    req[internal]=kind==='local';
    if(req.headers.cookie)req.headers.cookie=req.headers.cookie.split(';').map(s=>s.trim()).filter(s=>/^nikita_dots_room_(session|interaction|resume)(\.sig)?=/.test(s)).join('; ');
    res.setHeader('Referrer-Policy','no-referrer');
    void app.route(req,res).then(ok=>{if(!ok)res.writeHead(404).end();},()=>{if(!res.headersSent)res.writeHead(500);res.end();});
  });
  server.listen(path,()=>{chmodSync(path,mode);console.log(`channel ${kind} socket ready`);});
  return server;
}
const servers=[serve('web',0o660),serve('local',0o600)];
if(process.env.LISTEN_PID===String(process.pid)){
  if(process.env.LISTEN_FDS!=='1'||process.env.LISTEN_FDNAMES!=='nikita-worker')throw new Error('Unexpected socket activation configuration');
  const worker=roomWorker(app.nikitaRequest,{allowWrite:process.env.DOTS_WORKER_EXCHANGE==='1',attachWorker:app.attachWorker});
  worker.listen({fd:3},()=>console.log('channel worker socket ready'));servers.push(worker);
}
process.on('SIGTERM',()=>{for(const server of servers){server.close();server.closeAllConnections?.();}app.close();process.exit(0);});
