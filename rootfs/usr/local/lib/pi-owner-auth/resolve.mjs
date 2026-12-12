// Built-in providers and the administrator's model metadata only. Never load owner models.json, plugins or credential fallback.
import {FileAuthStorageBackend,ReadOnlyAuthStorage} from '/opt/pi-web-runtime/node_modules/@earendil-works/pi-coding-agent/dist/core/auth-storage.js';
import {ModelRuntime} from '/opt/pi-web-runtime/node_modules/@earendil-works/pi-coding-agent/dist/core/model-runtime.js';
import {InMemoryCodingAgentModelsStore} from '/opt/pi-web-runtime/node_modules/@earendil-works/pi-coding-agent/dist/core/models-store.js';
import {fileURLToPath} from 'node:url';
const catalogPath = fileURLToPath(new URL('./openai-models.json', import.meta.url));
const authPath='/mnt/auth.json', op=process.argv[2];

// Read the same slot invariant as pi-openai, under the same lock as switch and OAuth refresh.
// This branch never resolves, refreshes or returns a token.
function imageSlot() {
  const oauth = c => c?.type === 'oauth' && Number.isFinite(c.expires) &&
    ['access','refresh','clientId'].every(k => typeof c[k] === 'string' && c[k]);
  return new FileAuthStorageBackend(authPath).withLockAsync(text => {
    const a=JSON.parse((text??'').replace(/^\uFEFF/,''));
    const standby=['pro','plus'].filter(k=>Object.hasOwn(a,'openai@'+k));
    if(standby.length!==1 || !oauth(a.openai) || !oauth(a['openai@'+standby[0]])) throw Error();
    return {result:{account:standby[0]==='pro'?'plus':'pro'}};
  },{signal:AbortSignal.timeout(3500)});
}

async function resolve() {
  if(op==='image-slot') return imageSlot();
  if(!['catalog','openai','deepseek','openrouter','moonshotai'].includes(op)) throw Error();
  const ro=new ReadOnlyAuthStorage(authPath);
  const types={openai:null,deepseek:null};
  if(op==='openrouter'||op==='moonshotai') types[op]=null;
  for(const x of await ro.list()) if(Object.hasOwn(types,x.providerId)) types[x.providerId]=x.type;
  const opts={modelsPath:null,allowModelNetwork:false,refreshOnCreate:false};
  if(op==='catalog') {
    const runtime=await ModelRuntime.create({...opts,modelsPath:catalogPath,modelsStore:new InMemoryCodingAgentModelsStore(),credentials:ro});
    return {types:{...types,'openai-key':process.argv[3]==='paid-ready'?'api_key':null},openaiChat:runtime.getModels('openai').map(m=>m.id)};
  }
  if(!types[op]) return {error:'not_connected'};
  if(types[op]!=='api_key' && !(op==='openai' && types[op]==='oauth')) throw Error();
  const runtime=await ModelRuntime.create({...opts,authPath});
  const r=await runtime.getAuth(op,types[op]==='oauth'?{minOAuthValidityMs:300000}:{});
  if(!r || (types[op]==='oauth' && r.source!=='OAuth') || typeof r.auth?.apiKey!=='string' || !r.auth.apiKey || /[\r\n]/.test(r.auth.apiKey)) throw Error();
  return {value:r.auth.apiKey};
}
try {process.stdout.write(JSON.stringify(await resolve())+'\n');}
catch {process.stdout.write('{"error":"provider_unavailable"}\n');}
