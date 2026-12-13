import { spawn, type ChildProcessWithoutNullStreams } from 'node:child_process';
import { createHash } from 'node:crypto';
import { createInterface } from 'node:readline';
import { getMessages, getSession } from './history.ts';

// One lazy, unprivileged helper per panel turn, not one process per receipt.
// A single request can be outstanding. An ambiguous write is never retried.
const helper = '/usr/local/lib/pi-tools/task_web.py';
const hash = (s: string) => createHash('sha256').update(s).digest('hex');
class Bridge {
  child?: ChildProcessWithoutNullStreams;
  pending?: (result?:any)=>void;
  dead = false;
  constructor(private folder:string) {}
  close() {
    this.dead=true;
    this.child?.stdin.end();
    this.pending?.();
  }
  async call(value:object): Promise<any> {
    const body=JSON.stringify(value)+'\n';
    if (this.pending || this.dead || Buffer.byteLength(body)>155000) throw Error('Invalid task request');
    if (!this.child) {
      const child=this.child=spawn('/usr/bin/python3',['-IB',helper],{
        cwd:this.folder,env:{PATH:'/usr/bin:/bin',LANG:'C.UTF-8'},stdio:'pipe',
      });
      child.stderr.resume();
      child.stdin.on('error',()=>this.close());
      child.once('error',()=>this.close());
      child.once('close',()=>this.close());
      createInterface({input:child.stdout}).on('line',line=>{
        try { this.pending?.(JSON.parse(line)); } catch { this.close(); }
      });
    }
    const child=this.child;
    return new Promise((resolve,reject)=>{
      const timer=setTimeout(()=>{child.kill('SIGKILL');this.close();},12000);
      this.pending=result=>{
        clearTimeout(timer);this.pending=undefined;
        if (!result || result.unavailable) reject(Error('Task journal unavailable'));
        else resolve(result);
      };
      child.stdin.write(body);
    });
  }
}

let vocatives:Set<string>|undefined;
let sweeping: Promise<void>|undefined;
export function sweepTasks(folder:string) {
  if (!sweeping) {
    const bridge=new Bridge(folder);
    sweeping=bridge.call({op:'cleanup'}).then(()=>{},()=>{console.warn('Task cleanup unavailable');})
      .finally(()=>{bridge.close();sweeping=undefined;});
  }
  return sweeping;
}

type Journal={reply?:string;recovery?:string;observe?:(ev:any)=>void;stop?:()=>void;close?:(ok:boolean)=>Promise<void>};
export async function journalFor(folder:string, session:string, profile:any, root:boolean, prompt:string, excluded:boolean):Promise<Journal> {
  // Cheap shape filter only. The shared journal owns all names, verbs and ID validation.
  const text=prompt.trim();
  const slash=/^\/(tasks|status|resume|pause|stop)(?: +([a-f0-9]{12}))?$/i.test(text);
  const name=text.length<=160 && !/[\r\n]/.test(text) ? /^(\p{L}{3,16}|@\w+)(?=$|[\s\p{P}\p{S}])/u.exec(text)?.[1].toLowerCase() : undefined;
  if (!profile.memory || !profile.memoryLimit || profile.toolsOn===false || excluded || (getSession() && getSession()!==session)) {
    return slash ? {reply:'Task recovery is unavailable for this turn.'} : {};
  }
  const ref=getMessages().at(-2);
  if (!ref || ref.role!=='me' || ref.text!==prompt) return slash ? {reply:'Task source unavailable.'} : {};
  if (sweeping) await sweeping;
  const bridge=new Bridge(folder);
  const auth={session:hash(session),epoch:[profile.memoryEpoch,profile.memoryResetAt,root],
    config:hash(JSON.stringify([profile.model,profile.thinking,profile.piOn,profile.baseOn,root]))};
  const request=(op:string,data:any={})=>bridge.call({...auth,op,...data});
  const find=(row:any)=>getMessages().find(m=>m.role==='me' && m.at===row.source &&
    m.at>=(profile.memoryResetAt || 0) && hash(m.text)===(row.hash ?? row.goal_hash));
  let id:string|undefined, recovery:string|undefined;
  let command;
  if (slash || name) {
    try {
      // Cache just the public address vocabulary, never chat content or permissions.
      if (name && !vocatives) vocatives=new Set<string>((await request('names')).names);
      if (slash || (name && vocatives?.has(name))) command=await request('command',{text});
    } catch { bridge.close();return {reply:'Task command service unavailable.'}; }
    if (command?.reply) {bridge.close();return {reply:command.reply};}
  }
  if (command?.op) {
    const {op,target}=command;
    try {
      if (op==='tasks' || op==='status') {
        const rows=(await request(op,{id:target})).rows.filter(find).slice(0,op==='status'?1:10);
        return {reply:rows.map((r:any)=>`${r.id} · ${r.state} · steps: ${r.steps} · pages: ${r.pages}` +
          (r.state==='interrupted' ? `\n${r.resume}` : '')).join('\n') || 'No tasks for this conversation.'};
      }
      if (op==='stop') return {reply:(await request(op,{id:target})).text};
      const row=await request('lookup',{id:target});
      const original=row.id && find(row);
      if (!original) return {reply:command.hint};
      const result=await request('resume',{id:row.id,source:original.at,goal:original.text});
      if (!result.id || !result.context) return {reply:'Original task no longer available.'};
      id=result.id;recovery=result.context;
    } catch { return {reply:'Task recovery unavailable.'}; }
    finally { if (!recovery) bridge.close(); }
  }
  const calls=new Map<string,{step:number;kind:string}>();
  let closed=false,settled=false,failed=false,stopped=false,sealed=false;
  let queue=Promise.resolve(),backlog=0;
  function enqueue(work:()=>Promise<void>) {
    if (closed || sealed || stopped) return;
    if (++backlog>128) { sealed=true;return; }
    queue=queue.then(async()=>{if (!sealed) await work();}).catch(()=>{
      sealed=true;console.warn('Task journal unavailable for this turn');
    }).finally(()=>{backlog--;});
  }
  function observe(ev:any) {
    if (closed || sealed || stopped) return;
    if (ev.type==='turn_failure') failed=true;
    if (ev.type==='agent_settled') settled=ev.aborted!==true;
    if (ev.type==='message_end' && ev.message?.role==='assistant') failed=['aborted','error'].includes(ev.message.stopReason);
    const key=ev.toolCallId;
    if (ev.type==='tool_execution_start') {
      const kind=ev.toolName==='browser' ? (ev.args?.target || ev.args?.operation==='screenshot' ? 'capture' :
        ev.args?.operation==='read' ? 'read' : 'evaluate') :
        new Map([['read','local-read'],['bash','shell'],['edit','edit'],['write','write']]).get(ev.toolName);
      if (!kind || typeof key!=='string' || (recovery && kind!=='read')) {
        // Profiles, private tools and delivery: stop recording before their result.
        enqueue(async()=>{sealed=true;if(id) await request('finish',{id,state:'sealed'});id=undefined;});return;
      }
      const url=kind==='read' && typeof ev.args?.url==='string' && ev.args.url.length<=2048 ? ev.args.url : undefined;
      enqueue(async()=>{
        if (!id) id=(await request('new',{source:ref.at,goal:prompt})).id;
        if (!id) {sealed=true;return;}
        const {step}=await request('start',{id,kind,url});
        calls.set(key,{step,kind});
      });
    } else if (ev.type==='tool_execution_end') {
      const text=ev.result?.content?.find((c:any)=>c.type==='text')?.text;
      const failed=!!ev.isError, fingerprint=typeof text==='string'?hash(text):undefined;
      let page;
      if (ev.toolName==='browser' && typeof text==='string' && !failed) {
        try {
          const parsed=JSON.parse(text);
          if (typeof parsed.text==='string') page={url:typeof parsed.url==='string'?parsed.url.slice(0,2049):undefined,
            title:typeof parsed.title==='string'?parsed.title.slice(0,600):undefined,text:parsed.text.slice(0,14000)};
        } catch { /* No structured public evidence. */ }
      }
      enqueue(async()=>{
        const item=calls.get(key);if(!item)return;
        calls.delete(key);
        await request('end',{id,step:item.step,failed,page:item.kind==='read'?page:undefined,hash:fingerprint});
      });
    }
  }
  async function close(ok:boolean) {
    if (closed) return;
    closed=true;
    try {
      await queue;
      const state=stopped?'stopped':sealed?'sealed':ok&&settled&&!failed&&!calls.size?'completed':'interrupted';
      if (id) await request('finish',{id,state});
    } catch { console.warn('Could not confirm task journal closure'); }
    finally { bridge.close(); }
  }
  function stop() {
    if (stopped) return;
    stopped=true;
    if (closed) return;
    // Do not wait for the model process to exit before persisting a terminal stop.
    queue=queue.then(async()=>{
      if (id) await request('finish',{id,state:'stopped'});
      id=undefined;
    }).catch(()=>{console.warn('Task stop not confirmed');id=undefined;});
  }
  return {recovery,observe,stop,close};
}
