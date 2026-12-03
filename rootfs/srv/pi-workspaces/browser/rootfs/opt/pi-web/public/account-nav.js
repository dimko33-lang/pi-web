// Only account identity and the switches in the existing reply-format row.
export const accounts=fetch('/api/telegram/accounts',{cache:'no-store'}).then(r=>{if(!r.ok)throw Error('Accounts unavailable');return r.json();});
export const selected=data=>new URL(location.href).searchParams.get('account')??data.original;
export const label=a=>({dim:'Dim',nikita:'Nikita'}[a.key]??a.label);
export function accountSwitches(form,list,active,profile,reportError){
  const row=form.elements.voiceOutput.closest('.format-switches');
  const telegramAccounts=profile===null?[]:[...list].sort((a,b)=>a.key==='dim'?-1:b.key==='dim'?1:0);
  for(const a of telegramAccounts){
    const link=document.createElement('a');link.className='toggle';link.dataset.accountToggle=a.key;
    link.href='/profiles?'+new URLSearchParams({account:a.key,chat:profile});link.textContent=label(a);
    if(a.key===active){link.setAttribute('aria-current','page');link.onclick=e=>e.preventDefault();}
    row.append(link);
  }
  const plans=['pro','plus'].map(plan=>{
    const button=document.createElement('button');
    button.className='toggle';button.type='button';button.dataset.openaiAccount=plan;
    button.textContent=plan==='pro'?'Pro':'Plus';paintSubscription(button);
    button.addEventListener('click',()=>void switchSubscription(plan,reportError));
    return button;
  });
  if(profile===null)row.append(...plans);
  else row.querySelector('[data-account-toggle=nikita]')?.after(...plans);
}

const subscriptionApi='/api/openai/account';
let activeSubscription=null, subscriptionReady=false, switchingSubscription=false, checkingSubscription;
function paintSubscription(button){
  button.setAttribute('aria-pressed',String(button.dataset.openaiAccount===activeSubscription));
  button.setAttribute('aria-disabled',String(!subscriptionReady||switchingSubscription));
}
function paintSubscriptions(){ document.querySelectorAll('[data-openai-account]').forEach(paintSubscription); }
async function readSubscription(){
  try {
    const response=await fetch(subscriptionApi,{cache:'no-store'});
    if(!response.ok)throw Error();
    const {active,ready}=await response.json();
    activeSubscription=active==='pro'||active==='plus'?active:null;
    subscriptionReady=ready===true&&Boolean(activeSubscription);
  } catch { activeSubscription=null; subscriptionReady=false; }
  paintSubscriptions();
}
export function refreshOpenAIAccount(){
  if(switchingSubscription||document.hidden||window.frameElement?.inert)return;
  return checkingSubscription??=readSubscription().finally(()=>{checkingSubscription=null;});
}
async function switchSubscription(plan,reportError){
  if(switchingSubscription||!subscriptionReady||activeSubscription===plan)return;
  switchingSubscription=true;
  paintSubscriptions();
  try {
    const response=await fetch(subscriptionApi,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({account:plan})});
    if(!response.ok)throw Error((await response.json()).error||'Could not switch OpenAI accounts.');
    reportError('');
  } catch(error){ reportError(error.message); }
  finally {
    await checkingSubscription;
    await readSubscription();
    switchingSubscription=false;
    paintSubscriptions();
  }
}
