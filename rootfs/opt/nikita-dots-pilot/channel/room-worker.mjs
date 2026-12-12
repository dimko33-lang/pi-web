import net from 'node:net';

// The caller passes a kernel permission-gated Unix listener owned by the Nikita worker.
// This protocol cannot set actor, binding, webhook, credentials, or publication destination.
export function roomWorker(nikitaRequest,{allowWrite=false,attachWorker}={}){
  const server=net.createServer(socket=>{
    const chunks=[];
    let size=0, handled=false;
    socket.setTimeout(8000,()=>socket.destroy());
    socket.on('error',()=>socket.destroy());
    const respond=value=>{if(!socket.destroyed)socket.end(JSON.stringify(value)+'\n');};
    socket.on('data',async chunk=>{
      if(handled)return socket.destroy();
      size+=chunk.length;
      if(size>49152){handled=true;respond({error:'request_too_large'});return;}
      chunks.push(chunk);
      if(!chunk.includes(10))return;
      handled=true;
      try{
        const bytes=Buffer.concat(chunks);
        if(bytes.indexOf(10)!==bytes.length-1)return respond({error:'unexpected_frame'});
        const msg=JSON.parse(new TextDecoder('utf-8',{fatal:true}).decode(bytes));
        if(msg?.action==='watch'&&attachWorker&&(Object.keys(msg).length===1 || (Object.keys(msg).length===2&&msg.stage===true))){
          if(!allowWrite)return respond({error:'worker_writes_disabled'});
          const detach=attachWorker(item=>{if(!socket.destroyed)socket.write(JSON.stringify({event:item})+'\n');},()=>socket.destroy(),msg.stage===true);
          if(!detach)return respond({error:'inbox_already_open'});
          socket.once('close',detach);socket.setTimeout(0);socket.write('{"watching":true}\n');return;
        }
        const operations=attachWorker?['status','send','end','claim','finish','thread_read','publish','published','speak','room_observe','room_receipt']:['status','send','end'];
        if(!operations.includes(msg?.action))return respond({error:'invalid_action'});
        if(msg.action!=='status'&&!allowWrite)return respond({error:'worker_writes_disabled'});
        const reply=await nikitaRequest(msg,Boolean(attachWorker));
        if(msg.action==='status'&&!reply.error)reply.workerWritesEnabled=allowWrite;
        respond(reply);
      }catch{respond({error:'exchange_unavailable'});}
    });
  });
  server.maxConnections=6;
  return server;
}
