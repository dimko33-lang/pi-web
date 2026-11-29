/* Two authenticated, same-origin native documents. No reader frames or persistent data cache. */
(() => {
  const first=document.querySelector('#initial-screen'); if(!first)return;
  const epoch=document.documentElement.dataset.epoch, initial=first.title;
  const screens=new Map([[initial,first]]), urls={chat:'/',profiles:'/profiles'};
  let active=initial,wanted=initial,waiting=false,locked=false,disposed=false,hiddenAt=0,lastVerified=Date.now(),checking;
  urls[initial]=location.pathname+location.search;
  const member=w=>[...screens].find(([,f])=>f.contentWindow===w)?.[0];
  const marker=()=>document.cookie.split('; ').find(x=>x.startsWith('__Host-pi-view='))?.slice(15);
  const current=()=>location.pathname==='/'?'chat':'profiles';
  function conceal(){for(const f of screens.values())f.inert=true;locked=true;}
  function discard(){if(disposed)return;disposed=true;conceal();for(const f of screens.values())f.remove();location.reload();}
  function verify(){return checking ||= (async()=>{try{const r=await fetch('/api/screen-session',{cache:'no-store',credentials:'same-origin'});if(!r.ok||r.headers.get('X-Pi-Screen-Epoch')!==epoch||marker()!==epoch){discard();return false;}lastVerified=Date.now();return true;}catch{if(Date.now()-lastVerified>60000)conceal();return false;}})().finally(()=>{checking=null;});}
  function gate(){if(marker()!==epoch){discard();return false;}if(locked||Date.now()-lastVerified>60000){conceal();void verify().then(ok=>{if(ok&&!disposed){locked=false;reveal();}});return false;}return true;}
  function signal(f,on){try{f.contentWindow.dispatchEvent(new f.contentWindow.Event(on?'pi-screen-show':'pi-screen-hide'));}catch{}}
  function reveal(){if(locked||disposed)return;const f=screens.get(wanted);if(!f||(!f.dataset.ready&&wanted!==active)){const prior=screens.get(active);if(prior)prior.inert=false;return;}
    const changed=active!==wanted;for(const [key,frame] of screens){const off=key!==wanted;frame.inert=off;if(changed&&off)signal(frame,false);}active=wanted;if(changed||waiting){signal(f,true);if(changed)f.focus({preventScroll:true});}waiting=false;
    if(location.pathname+location.search!==urls[active])history.replaceState(null,'',urls[active]);
  }
  function connect(w){const key=member(w);if(!key||disposed)return;const f=screens.get(key),doc=w.document;if(f._doc===doc)return;
    if(!doc.querySelector(key==='chat'?'#chatMsgs':'#profile-tabs'))return;
    f._doc=doc;doc.addEventListener('click',e=>{if(e.defaultPrevented)return;const a=e.target.closest?.('a[href]');if(!a||e.button!==0||e.metaKey||e.ctrlKey||e.altKey||e.shiftKey)return;
      if(!a.closest('#nika-global')){if((!a.target||a.target==='_self')&&!a.hasAttribute('download')&&/^https?:/.test(a.protocol)&&a.href.split('#')[0]!==w.location.href.split('#')[0])a.target='_top';return;}
      if(a.closest('.nika-actions')){e.preventDefault();e.stopImmediatePropagation();choose(key==='chat'?'profiles':'chat',true);}
      else {
        a.target='_top';
        // Only an ordinary same-tab jump from the matching settings page can return via Back.
        const profile=new URL(location.href).searchParams.get('chat');
        if(key==='profiles' && profile && a.origin==='https://@@SITE_HOST@@' && a.pathname==='/nikita/'+profile+'/' && a.search==='?resume=1'){
          a.referrerPolicy='origin';a.hash='panel-return';
        }
      }
    },true);
    // A modified click on a native link still uses its original URL in a new tab.
    f.dataset.ready='1';if(wanted===key&&gate())reveal();
  }
  function watch(f){f.addEventListener('load',()=>{try{connect(f.contentWindow);if(!f.dataset.ready&&!disposed){discard();}}catch{discard();}});}
  function choose(key,push){if(disposed)return;wanted=key;waiting=true;
    if(push&&location.pathname+location.search!==urls[key])history.pushState(null,'',urls[key]);
    if(!screens.has(key)){const f=document.createElement('iframe');f.title=key;f.allowFullscreen=true;f.inert=true;f.src=urls[key];screens.set(key,f);watch(f);document.body.append(f);}
    if(gate())reveal();
  }
  window.piScreenHost={connect,profileUrl(w,url,push){if(member(w)!=='profiles'||url.origin!==location.origin||url.pathname!=='/profiles')return;
    urls.profiles=url.pathname+url.search;if(wanted==='profiles'&&location.pathname+location.search!==urls.profiles)history[push?'pushState':'replaceState'](null,'',urls.profiles);
  }};
  watch(first);try{connect(first.contentWindow);}catch{}
  window.cookieStore?.addEventListener('change',()=>{if(marker()!==epoch)discard();});
  window.addEventListener('popstate',()=>{const key=current();urls[key]=location.pathname+location.search;const w=screens.get(key)?.contentWindow;
    if(key==='profiles'&&w&&w.location.pathname+w.location.search!==urls.profiles&&screens.get(key).dataset.ready){w.history.replaceState(null,'',urls.profiles);w.dispatchEvent(new w.PopStateEvent('popstate'));}choose(key,false);
  });
  document.addEventListener('visibilitychange',()=>{if(document.hidden){hiddenAt=Date.now();return;}if(Date.now()-hiddenAt>30000)conceal();waiting=true;if(gate())reveal();});
  window.addEventListener('pageshow',e=>{if(e.persisted){conceal();waiting=true;gate();}});
  window.addEventListener('pagehide',e=>{if(e.persisted)conceal();});
  setInterval(()=>{if(!document.hidden&&!disposed){if(marker()!==epoch)return discard();void verify().then(ok=>{if(ok&&locked){locked=false;waiting=true;reveal();}});}},15000);
})();
