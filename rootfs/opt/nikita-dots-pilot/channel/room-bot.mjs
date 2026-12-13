import https from 'node:https';
import { readFileSync } from 'node:fs';
import { join } from 'node:path';

// The credential is read via systemd and never passed to Pi, logs or command-line arguments.
export function loadRoomBot(credentialsDirectory, {homeChat,chatAllowed}, request=https.request){
  if(!credentialsDirectory||typeof chatAllowed!=='function'||!chatAllowed(homeChat))throw new Error('Missing Dots Telegram configuration');
  const token=readFileSync(join(credentialsDirectory,'dots-telegram.token'),'utf8').trim();
  if(!/^\d{5,16}:[A-Za-z0-9_-]{20,100}$/.test(token))throw new Error('Invalid Room sender credential');
  const ownerId=token.split(':',1)[0];
  return async function postRoom(text,chat,replyRemote){
    if(!chatAllowed(chat))return null;
    if(replyRemote===null ? chat!==homeChat : !(typeof replyRemote==='string'&&/^[1-9]\d*$/.test(replyRemote)&&Number.isSafeInteger(Number(replyRemote))))return null;
    // Any failure is ambiguous after the HTTP request begins. The durable caller must not retry it.
    return new Promise(resolve=>{
      const parent=replyRemote===null?null:Number(replyRemote);
      const body=JSON.stringify({chat_id:chat,text,link_preview_options:{is_disabled:true},
        ...(parent===null?{}:{reply_parameters:{message_id:parent,allow_sending_without_reply:false}})});
      let req;
      try{
        req=request({hostname:'api.telegram.org',port:443,method:'POST',path:`/bot${token}/sendMessage`,
          headers:{'Content-Type':'application/json','Content-Length':Buffer.byteLength(body)},
          agent:false},res=>{
          let size=0;const chunks=[];
          res.on('error',()=>resolve(null));
          res.on('data',c=>{
            size+=c.length;
            if(size>65536){res.destroy();resolve(null);}else chunks.push(c);
          });
          res.on('end',()=>{
            try{
              if(res.statusCode!==200)return resolve(null);
              const v=JSON.parse(Buffer.concat(chunks).toString('utf8')),m=v.result;
              if(v.ok!==true||String(m.chat.id)!==chat||String(m.from.id)!==ownerId||m.from.is_bot!==true||
                 m.from.username?.toLowerCase()!=='@@DOTS_HANDLE@@'||!Number.isSafeInteger(m.message_id)||m.message_id<=0||
                 (parent!==null&&(m.reply_to_message?.message_id!==parent||String(m.reply_to_message.chat?.id)!==chat)))return resolve(null);
              resolve(String(m.message_id));
            }catch{resolve(null);}
          });
        });
        const deadline=setTimeout(()=>{req.destroy();resolve(null);},12000);deadline.unref();
        req.once('close',()=>clearTimeout(deadline));req.on('error',()=>resolve(null));req.end(body);
      }catch{req?.destroy();resolve(null);}
    });
  };
}

export function publicText(text){
  return typeof text==='string' && !/[\u0000-\u0008\u000b-\u001f\u007f\u200b-\u200f\u202a-\u202e\u2066-\u2069]/u.test(text) &&
    !/(?:-----BEGIN [^-]+KEY-----|\bBearer\s+\S+|\bsk-[a-zA-Z0-9_-]{16,}|\b\d{5,16}:[a-zA-Z0-9_-]{25,}\b|\b(?:access_token|refresh_token|client_secret)=\S+)/iu.test(text);
}

// A safety net for obvious non-public data, not a classifier of private correspondence.
// A public contribution is separately authored for Room, never a copy of the private transcript.
export function publicStageText(text){
  if(!publicText(text)||text.length>3500||!text.trim()||
     /[\w.+-]+@[a-z\d-]+(?:\.[a-z\d-]+)+|\+\d[ ().-]*(?:\d[ ().-]*){7,14}|\b(?:cl_sid|authorization|set-cookie|ssh-rsa|ssh-ed25519|system prompt)\b|\bTraceback \(most recent call last\)|AKIA[A-Z\d]{16}/iu.test(text))return false;
  for(const raw of text.match(/https?:\/\/[^\s<>"`]+/giu)??[]){
    let url;
    try{url=new URL(raw);}catch{return false;}
    if(url.protocol!=='https:'||url.username||url.password||url.port||url.search||
       /^(?:localhost|(?:\d{1,3}\.){3}\d{1,3}|\[|@@PANEL_PATTERN@@$)|\.(?:local|internal|lan|test)$/iu.test(url.hostname))return false;
  }
  return true;
}
