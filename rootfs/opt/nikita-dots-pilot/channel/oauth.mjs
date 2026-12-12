import { randomBytes, timingSafeEqual } from 'node:crypto';
import Provider, { errors } from 'oidc-provider';

export const SCOPE='dots:result';
const OWNER='nikita-dots-pilot-owner';
export const OPENAI_CLIENT={
  client_id:'https://chatgpt.com/oauth/client.json',
  client_name:'ChatGPT',
  redirect_uris:['https://chatgpt.com/connector_platform_oauth_redirect'],
  token_endpoint_auth_method:'private_key_jwt',
  jwks_uri:'https://chatgpt.com/oauth/jwks.json',
  grant_types:['authorization_code','refresh_token'], response_types:['code'],
};

// A consent POST has exactly one field, small enough to bound independently of nginx.
async function readFormToken(req){
  if(req.headers['content-type']?.split(';',1)[0].trim().toLowerCase()!=='application/x-www-form-urlencoded')return null;
  if(Number(req.headers['content-length']||0)>256)return null;
  const parts=[];let size=0;
  for await(const part of req.iterator({destroyOnReturn:false})){size+=part.length;if(size>256)return null;parts.push(part);}
  if(size!==48)return null;
  return /^csrf=([A-Za-z0-9_-]{43})$/.exec(Buffer.concat(parts).toString('utf8'))?.[1]??null;
}

export function oauth({ origin, prefix, store, keys, cookieKeys, isOwner, client=OPENAI_CLIENT, receipt=()=>{},
  scopes=[SCOPE], renewable=false, cookieName='nikita_dots', title='Nikita / Dots pilot',
  notice='Allow ChatGPT to receive one synthetic question and return only its result. No panel or Telegram access is granted.' }) {
  const issuer=origin+prefix, resource=issuer+'/mcp', scope=scopes.join(' ');
  const inScope=s=>scopes.includes(s);
  const allowed=async id=>{
    const grant=await provider.Grant.find(id);
    return Boolean(grant && !grant.isExpired && grant.accountId===OWNER && grant.clientId===client.client_id &&
      grant.getResourceScope(resource).split(' ').includes(scopes[0]));
  };
  const provider=new Provider(issuer,{
    adapter:store.Adapter,
    jwks:keys,
    clients:[client],
    cookies:{ keys:cookieKeys,names:{session:cookieName+'_session',interaction:cookieName+'_interaction',resume:cookieName+'_resume'},
      short:{sameSite:'lax',httpOnly:true,secure:origin.startsWith('https:')},long:{sameSite:'lax',httpOnly:true,secure:origin.startsWith('https:')} },
    scopes:['openid','offline_access'],
    clientAuthMethods:[client.token_endpoint_auth_method],
    ttl:{AccessToken:900,AuthorizationCode:60,RefreshToken:renewable?30*86400:86400,IdToken:600,Interaction:300,Session:600,Grant:renewable?90*86400:86400},
    pkce:{required:()=>true},
    // The permanent issuer explicitly asks for unattended access in its consent form.
    // Only that grant, for this fixed client and resource, can receive refresh tokens.
    issueRefreshToken:async (_ctx,c,code)=>c.grantTypeAllowed('refresh_token') && (renewable
      ? c.clientId===client.client_id && code.accountId===OWNER && await allowed(code.grantId)
      : code.scopes.has('offline_access')),
    ...(renewable ? {expiresWithSession:()=>false,rotateRefreshToken:true} : {}),
    features:{devInteractions:{enabled:false},registration:{enabled:false},userinfo:{enabled:false},rpInitiatedLogout:{enabled:false},revocation:{enabled:renewable},
      clientIdMetadataDocument:{enabled:true,ack:'draft-03',allowFetch:(_ctx,id)=>id===OPENAI_CLIENT.client_id,
        allowClient:(_ctx,c)=>c.clientId===OPENAI_CLIENT.client_id && c.redirectUris.length===1 && c.redirectUris[0]===OPENAI_CLIENT.redirect_uris[0]},
      resourceIndicators:{enabled:true,defaultResource:()=>resource,useGrantedResource:()=>true,
        async getResourceServerInfo(ctx,value){
          if(value!==resource)throw new errors.InvalidTarget('Wrong resource');
          return {scope,audience:resource,accessTokenFormat:'opaque'};
        }},
    },
    interactions:{url:(_ctx,i)=>`${prefix}/interaction/${i.uid}`},
    findAccount:async (_ctx,id)=>id===OWNER ? {accountId:id,claims:async()=>({sub:id})} : undefined,
  });
  provider.proxy=true;
  const callback=provider.callback();
  const json=(res,status,value)=>{res.writeHead(status,{'Content-Type':'application/json','Cache-Control':'no-store'});res.end(JSON.stringify(value));};
  const pageHeaders={'Content-Type':'text/html; charset=utf-8','Cache-Control':'no-store','Referrer-Policy':'no-referrer',
    'Content-Security-Policy':"default-src 'none'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'",'X-Content-Type-Options':'nosniff'};
  async function continueAuthorization(req,res,details,result,options){
    const path=`${prefix}/auth/${details.uid}`;
    const target=new URL(details.returnTo,origin);
    if(!/^[-A-Za-z0-9_]+$/.test(details.uid) || target.href!==origin+path){json(res,400,{error:'invalid_resume_target'});return;}
    await provider.interactionResult(req,res,result,options);
    // End the POST with a document. In WebKit, a 303 chain from this form would
    // still enforce form-action 'self' on its eventual cross-origin OAuth callback.
    res.writeHead(200,pageHeaders);
    res.end(`<!doctype html><meta charset="utf-8"><meta http-equiv="refresh" content="0;url=${path}"><title>Returning to ChatGPT</title><p>Returning to ChatGPT… <a href="${path}" rel="noreferrer">Continue</a></p>`);
  }
  provider.on('authorization.success',(ctx,out)=>{
    const mode=ctx.oidc.responseMode==='query'?'query':ctx.oidc.responseMode==='form_post'?'form_post':'other';
    const target=client.redirect_uris.includes(ctx.oidc.params.redirect_uri)?'registered':'other';
    receipt(`oauth_authorize code=${Boolean(out.code)} state=${Boolean(out.state)} issuer=${out.iss===issuer} callback=${target} mode=${mode}`);
  });
  provider.on('grant.success',ctx=>{
    const kind=ctx.oidc.params.grant_type==='authorization_code'?'code':ctx.oidc.params.grant_type==='refresh_token'?'refresh':'other';
    receipt(`oauth_token grant=${kind} access=${Boolean(ctx.body?.access_token)} refresh=${Boolean(ctx.body?.refresh_token)}`);
  });
  const protectedPath='/.well-known/oauth-protected-resource'+prefix+'/mcp';
  const issuerMetadataPath='/.well-known/oauth-authorization-server'+prefix;
  const challenge=`Bearer resource_metadata="${origin}${protectedPath}", scope="${scope}"`;
  // Bound to the provider's interaction ID (from its signed cookie) and prompt.
  // These short-lived nonces are not OAuth credentials and are not persisted.
  const forms=new Map();
  async function authorization(req){
    const h=req.headers.authorization;
    if(typeof h!=='string' || !/^Bearer [A-Za-z0-9._~-]{16,512}$/.test(h))return null;
    const token=await provider.AccessToken.find(h.slice(7));
    if(!token || token.isExpired || token.accountId!==OWNER || token.clientId!==client.client_id ||
        token.aud!==resource || !token.scopes.has(scopes[0]) || !await allowed(token.grantId))return null;
    return {id:token.grantId,scopes:scopes.filter(s=>token.scopes.has(s))};
  }
  async function principal(req){return (await authorization(req))?.id??null;}
  async function route(req,res,url){
    if(req.method==='GET' && url.pathname===protectedPath){json(res,200,{resource,authorization_servers:[issuer],scopes_supported:scopes,bearer_methods_supported:['header']});return true;}
    if(req.method==='GET' && url.pathname===issuerMetadataPath){
      // RFC 8414 path for a path-qualified issuer. Keep metadata in sync with OIDC discovery.
      json(res,200,{issuer,authorization_endpoint:issuer+'/auth',token_endpoint:issuer+'/token',jwks_uri:issuer+'/jwks',
        response_types_supported:['code'],grant_types_supported:['authorization_code','refresh_token'],
        ...(renewable?{revocation_endpoint:issuer+'/token/revocation'}:{}),
        token_endpoint_auth_methods_supported:[client.token_endpoint_auth_method],scopes_supported:[...scopes,'offline_access','openid'],
        code_challenge_methods_supported:['S256'],authorization_response_iss_parameter_supported:true,client_id_metadata_document_supported:true});return true;
    }
    if(url.pathname.startsWith(prefix+'/interaction/')){
      if(!['GET','POST'].includes(req.method)){json(res,405,{error:'method_not_allowed'});return true;}
      if(!await isOwner(req)){json(res,403,{error:'Open the owner Pi Web panel and sign in first, then repeat the ChatGPT connection.'});return true;}
      const details=await provider.interactionDetails(req,res);
      if(url.pathname!==`${prefix}/interaction/${details.uid}` || details.params.client_id!==client.client_id || !['login','consent'].includes(details.prompt.name)){
        json(res,403,{error:'interaction_denied'});return true;
      }
      if(req.method==='GET'){
        const now=Date.now();
        for(const [id,form] of forms)if(form.expires<=now)forms.delete(id);
        if(details.result || forms.get(details.uid)?.used){json(res,409,{error:'interaction_already_submitted'});return true;}
        const csrf=randomBytes(32).toString('base64url');
        forms.set(details.uid,{csrf,prompt:details.prompt.name,expires:details.exp*1000,used:false});
        res.writeHead(200,pageHeaders);
        res.end(`<!doctype html><meta charset="utf-8"><title>${title}</title><h1>${title}</h1><p>${notice}</p><form method="post"><input type="hidden" name="csrf" value="${csrf}"><button>${renewable?'Allow channel':'Allow pilot'}</button></form>`);return true;
      }
      // A regular form POST under no-referrer can carry an opaque (null) Origin.
      // In all cases require the actual form nonce; still reject known cross-origin requests.
      const claimedOrigin=req.headers.origin;
      const originKind=claimedOrigin===origin?'same':claimedOrigin==='null'?'null':claimedOrigin===undefined?'missing':'other';
      const fetchSite=req.headers['sec-fetch-site'];
      if(originKind==='other' || (fetchSite!==undefined && fetchSite!=='same-origin')){
        receipt(`oauth_form denied origin=${originKind}`);json(res,403,{error:'origin_denied'});return true;
      }
      const csrf=await readFormToken(req);
      const form=forms.get(details.uid);
      if(details.result || !form || form.used || !(form.expires>Date.now()) || form.prompt!==details.prompt.name ||
          !csrf || !timingSafeEqual(Buffer.from(csrf),Buffer.from(form.csrf))){
        receipt(`oauth_form denied csrf origin=${originKind}`);json(res,403,{error:'csrf_denied',message:'Open a fresh consent page from ChatGPT and try again.'});return true;
      }
      form.used=true;
      receipt(`oauth_form verified stage=${details.prompt.name} origin=${originKind}`);
      if(details.prompt.name==='login'){
        await continueAuthorization(req,res,details,{login:{accountId:OWNER}},{mergeWithLastSubmission:false});return true;
      }
      const grant=details.grantId ? await provider.Grant.find(details.grantId) : new provider.Grant({accountId:OWNER,clientId:client.client_id});
      if(!grant || details.session?.accountId!==OWNER){json(res,403,{error:'grant_denied'});return true;}
      const missing=details.prompt.details.missingResourceScopes||{};
      if(Object.entries(missing).some(([target,requested])=>target!==resource || requested.some(s=>!inScope(s)))){json(res,403,{error:'scope_denied'});return true;}
      if(missing[resource]?.length)grant.addResourceScope(resource,missing[resource].join(' '));
      const oidcScopes=(details.prompt.details.missingOIDCScope||[]).filter(s=>s==='openid' || s==='offline_access');
      if(oidcScopes.length)grant.addOIDCScope(oidcScopes.join(' '));
      await continueAuthorization(req,res,details,{consent:{grantId:await grant.save()}});return true;
    }
    const path=url.pathname.slice(prefix.length);
    if(url.pathname.startsWith(prefix+'/') && (/^\/auth(?:\/[A-Za-z0-9_-]+)?$/.test(path) || ['/token','/jwks','/.well-known/openid-configuration',...(renewable?['/token/revocation']:[])].includes(path))){
      const stage=path==='/token'?'token':path==='/auth'?'authorize':path.startsWith('/auth/')?'resume':null;
      if(stage)res.once('finish',()=>{
        const location=res.getHeader('Location');
        let target='none';
        if(typeof location==='string'){
          try{
            const route=new URL(location,origin);
            target=client.redirect_uris.includes(route.origin+route.pathname)?'registered':route.origin===origin?'same_origin':'other';
          }catch{target='invalid';}
        }
        receipt(`oauth_http stage=${stage} status=${res.statusCode} redirect=${target}`);
      });
      req.originalUrl=req.url;
      req.url=path+url.search;
      callback(req,res);return true;
    }
    return false;
  }
  return {route,principal,authorization,provider,challenge,allowed};
}
