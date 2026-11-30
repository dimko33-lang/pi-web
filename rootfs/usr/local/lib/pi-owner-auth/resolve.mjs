// Built-in providers only. No owner models.json, plugins, external commands or credential fallback.
import {ReadOnlyAuthStorage} from '/opt/pi-web-runtime/node_modules/@earendil-works/pi-coding-agent/dist/core/auth-storage.js';
import {ModelRuntime} from '/opt/pi-web-runtime/node_modules/@earendil-works/pi-coding-agent/dist/core/model-runtime.js';
const authPath='/mnt/auth.json', op=process.argv[2];
async function resolve() {
  if(!['catalog','openai','deepseek','openrouter','moonshotai'].includes(op)) throw Error();
  const ro=new ReadOnlyAuthStorage(authPath);
  const types={openai:null,deepseek:null};
  if(op==='openrouter'||op==='moonshotai') types[op]=null;
  for(const x of await ro.list()) if(Object.hasOwn(types,x.providerId)) types[x.providerId]=x.type;
  const opts={modelsPath:null,allowModelNetwork:false,refreshOnCreate:false};
  if(op==='catalog') {
    const runtime=await ModelRuntime.create({...opts,credentials:ro});
    return {types,openaiChat:runtime.getModels('openai').map(m=>m.id)};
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
