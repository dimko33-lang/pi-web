// Only account identity and the switches in the existing reply-format row.
export const accounts=fetch('/api/telegram/accounts',{cache:'no-store'}).then(r=>{if(!r.ok)throw Error('Accounts unavailable');return r.json();});
export const selected=data=>new URL(location.href).searchParams.get('account')??data.original;
export const label=a=>({dim:'Dim',nikita:'Nikita'}[a.key]??a.label);
export function accountSwitches(form,list,active,profile){
  const row=form.elements.voiceOutput.closest('.format-switches');
  for(const a of [...list].sort((a,b)=>a.key==='dim'?-1:b.key==='dim'?1:0)){
    const link=document.createElement('a');link.className='toggle';link.dataset.accountToggle=a.key;
    link.href='/profiles?'+new URLSearchParams({account:a.key,chat:profile});link.textContent=label(a);
    if(a.key===active){link.setAttribute('aria-current','page');link.onclick=e=>e.preventDefault();}
    row.append(link);
  }
}
