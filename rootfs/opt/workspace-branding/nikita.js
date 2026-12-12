/* Deployment-owned tab identity; no application UI or runtime state changes. */
(() => {
  if (/^\/profiles\/?$/.test(location.pathname)) document.addEventListener('DOMContentLoaded',()=>{
    const root = document.documentElement;
const readerStyle = document.createElement('style');
readerStyle.textContent = `
:root[data-theme]{--paper:#141414;--ink:#e2e0dc;--dim:#aaa8a3;--line:#383836;--chip:#20201f;--divider-ink:var(--line);background:var(--paper);color:var(--ink);color-scheme:dark}
:root[data-theme=light]{--paper:#faf9f6;--ink:#262623;--dim:#65645e;--line:#d8d7d0;--chip:#f0efea;color-scheme:light}
body,.salon-header{background:var(--paper)}
:root[data-theme]{--surface:var(--paper);--inactive-ink:var(--dim)}
html[data-theme] body,html[data-theme] body header,html[data-theme] #status{background:var(--paper);color:var(--ink)}
html[data-theme] :is(.feed-source,#publications small,.hint,.intro,.identity,.scope,.reply-hint){color:var(--dim)}
html[data-theme] :is(select,textarea){background:var(--paper);color:var(--ink);border-color:var(--line)}
html[data-theme] .profile-picker-list{background:var(--paper);color:var(--ink)}
html[data-theme] .instruction-show,html[data-theme] .profile-toolbar :is(button,input[type=number]){background:transparent;border-color:transparent;box-shadow:none}
:where(form .format-switches) button.toggle[aria-pressed=false]{color:var(--switch-off)}
:where(form .format-switches) button.toggle[aria-pressed=true]{color:var(--ink);font-weight:600}
html[data-theme] header .reader-tools{flex:none;align-self:flex-start;margin:2px 0 0 auto}
html[data-theme] header .reader-tools button{width:28px;height:28px;padding:0;border:0;border-radius:0;background:transparent;font:18px/1 system-ui}
html[data-theme] #profile-tabs a[aria-current=page],html[data-theme] .profile-picker-option[aria-selected=true]{color:var(--ink)}
html[data-theme=light] .error{color:#933328}
.salon-nav a,.message-date,.archive-summary,.count,.identity,.status,.empty,.back,.message blockquote{color:var(--dim)}
a:hover,.message strong,.salon-nav a:is(:hover,:focus-visible,[aria-current]){color:var(--ink)}
.message+.message{border-color:var(--line)}
.reader-tools{display:flex;flex-wrap:wrap;align-items:center;gap:6px;margin:0 0 1.35rem}
.reader-tools button{appearance:none;cursor:pointer;border:1px solid var(--line);border-radius:2rem;background:transparent;color:var(--dim);font:500 13px/1.2 system-ui;padding:8px 13px}
.reader-tools button:hover,.reader-tools button:focus-visible{background:var(--chip);color:var(--ink)}
.reader-tools button:focus-visible{outline:2px solid currentColor;outline-offset:2px}
.reader-tools button:disabled{opacity:.55;cursor:default}
#installed-release{margin:16px 0 0;color:var(--dim);font:11px/1.5 system-ui}
`;
document.head.append(readerStyle);
root.dataset.theme = 'dark';
function readerTools(order) {
  const tools = document.createElement('div'); tools.className = 'reader-tools';
  if (order) tools.append(order); return tools;
}

    const host=document.querySelector('header')||document.body;
    host.append(readerTools());
    const release=document.createElement('footer');
    release.id='installed-release';
    release.textContent='Installed release: not recorded';
    document.querySelector('main').append(release);
    fetch('/_site/installed-release',{cache:'no-store'}).then(async response=>{
      if(!response.ok)return;
      const version=(await response.text()).trim();
      if(/^\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?$/.test(version))release.textContent=`Installed release: v${version}`;
    }).catch(()=>{});
  },{once:true});
  const label = "Nikita";
  const apply = () => { if (document.title !== label) document.title = label; };
  apply();
  new MutationObserver(apply).observe(document.head, { childList: true, subtree: true, characterData: true });
})();

;(() => {
 const mount=()=>{
  const q=s=>document.querySelector(s), chat=!!q('#chatMsgs'), profiles=q('#profile-tabs');
  if((!chat&&!profiles)||q('#nika-global'))return;
  const root=document.documentElement,bar=document.createElement('div'),nav=document.createElement('nav'),actions=document.createElement('div'),toggle=document.createElement('a');
  bar.id='nika-global'; nav.ariaLabel='Navigation'; actions.className='nika-actions';if(!chat)bar.append(nav);bar.append(actions);bar.classList.toggle('corner-only',chat);actions.append(toggle);document.body.prepend(bar);
  const style=document.createElement('style');style.textContent=`
  #nika-global{--off:#55534f;--on:#e2e0dc;--bg:#141414;--line:#383836;position:fixed;inset:0 0 auto;z-index:10000;box-sizing:border-box;min-height:32px;--corner-width:58px;--corner-right:2.4px;padding:0 0 0 12px;background:var(--bg);color:var(--on);font:400 14px/32px system-ui,sans-serif}
  html[data-theme=light] #nika-global{--off:#a4a19b;--on:#262623;--bg:#faf9f6;--line:#d8d7d0}
  #nika-global.corner-only{inset:2px var(--corner-right) auto auto;width:var(--corner-width);min-height:0;padding:0;background:transparent}#nika-global nav{display:block;padding:0;margin:0;font-size:0;line-height:32px;word-spacing:10.5px}#nika-global nav::before{content:'';float:right;height:30px;width:calc(var(--corner-width) + var(--corner-right) + 2px)}#nika-global nav a{display:inline-block;vertical-align:top;font-size:14px;word-spacing:normal;margin-right:10.5px}
  #nika-global a,#nika-global button{box-sizing:border-box;position:relative;display:block;flex:none;margin:0;padding:0;border:0;border-radius:0;background:transparent;color:var(--off);font:inherit;text-decoration:none;letter-spacing:normal;white-space:nowrap;cursor:pointer}
  #nika-global nav a+a:before{content:'';position:absolute;top:9px;left:-5px;height:14px;border-left:1px solid var(--line)}#nika-global [aria-current=page]{color:var(--on)}#nika-global [aria-current=page]{-webkit-text-stroke:.35px currentColor}
  #nika-global .nika-actions{position:fixed;top:2px;right:var(--corner-right);width:var(--corner-width);font-size:12px;display:grid;grid-template-columns:minmax(0,1fr);gap:1px;text-align:center;align-items:center}#nika-global .nika-actions>*{height:28px;line-height:28px}#nika-global button{font-size:18px;padding-right:6px}#nika-global :focus-visible{outline:1px solid currentColor;outline-offset:-2px}
  body:has(#nika-global) :is(#profile-tabs,.salon-nav,.reader-theme-icon,.app-brand,.reader-nav,header>.reader-tools){display:none!important}body:has(#nika-global) :is(header:has(#profile-tabs),.salon-header){box-sizing:border-box;height:var(--nika-nav-height,32px)!important;min-height:var(--nika-nav-height,32px)!important;padding:0!important;margin:0!important}body:has(#nika-global) #profile-fullscreen{top:var(--nika-nav-height,32px)!important}
  html[data-theme=light]:has(.corner-only){color-scheme:light;--chat-surface:#eeedea;--chat-surface-hover:#dfdedb;--chat-surface-border:#cccac5;--chat-paper:#faf9f6;--chat-text:#262623;--chat-muted:#66645f}
  html[data-theme=light] body:has(.corner-only) :is(.app,.workspace,#drawerChat,.chat-inner,#chatMsgs,.chat-in,#chatUsage){background:var(--chat-paper)!important;color:var(--chat-text)}
  html[data-theme=light] body:has(.corner-only) :is(.cm,.cm h1,.cm h2,.cm h3,.cm h4,.cm strong,.cm li,.cm p,.cm th,.cm td,.mpop,.mpop-name,.pmpt-sheet,.pmpt-sheet textarea,.reasoning-card,.pi-web-notice,#filesWin,#chatInput){color:var(--chat-text)!important}
  html[data-theme=light] body:has(.corner-only) :is(.mpop-hint,.mpop-foot,.cm small,.thinking-thought,.think-fold,.chat-usage button,.mpop button,.pmpt-btn,#chatPlus,#chatFilesX,#chatMic:not(.recording)){color:var(--chat-muted)!important}
  html[data-theme=light] body:has(.corner-only) :is(.cm pre,.cm code,.cm blockquote,.cm th,.cm-undo,.pmpt-btn,.mpop-item:hover){background:var(--chat-surface)!important;border-color:var(--chat-surface-border);color:var(--chat-text)}html[data-theme=light] body:has(.corner-only) .cm a{color:#28558e}html[data-theme=light] body:has(.corner-only) #chatInput{background:transparent!important;caret-color:var(--chat-text)}html[data-theme=light] body:has(.corner-only) #chatInput::placeholder{color:var(--chat-muted)} `;document.head.append(style);
  // Reflect only links actually furnished by the authenticated profile editor.
  // Never synthesize an archive URL or a link to a different server.
  const links = new Map();
  function sync() {
    const tabs = [...profiles.querySelectorAll('a[href]:not(#back-to-chat):not([data-account-toggle])')];
    const visible = new Set(tabs);
    for (const [tab, link] of links) if (!visible.has(tab)) { link.remove(); links.delete(tab); }
    tabs.forEach((tab, index) => {
      let link = links.get(tab);
      if (!link) {
        link = document.createElement('a');
        link.referrerPolicy = 'no-referrer';
        if (tab.dataset.profileTab) link.onclick = event => {
          if (event.button || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
          event.preventDefault(); tab.click();
        };
        links.set(tab, link);
      }
      if (nav.children[index] !== link) nav.insertBefore(link, nav.children[index] || null);
      link.textContent = tab.textContent;
      link.href = tab.getAttribute('href');
      if (tab.hasAttribute('aria-current')) link.setAttribute('aria-current','page');
      else link.removeAttribute('aria-current');
    });
  }
  if(profiles){
    new ResizeObserver(()=>root.style.setProperty('--nika-nav-height',bar.offsetHeight+'px')).observe(bar);
    new MutationObserver(sync).observe(profiles,{subtree:true,childList:true,attributes:true,attributeFilter:['href','aria-current']});
    sync();
  }
  toggle.textContent=chat?'Nikita':'Chat';toggle.href=chat?'/profiles':'/';toggle.referrerPolicy='no-referrer';
  root.dataset.theme='dark';if(chat){root.classList.add('dark');root.classList.remove('pre-light');root.style.background='#16191e';}if(window.frameElement && parent.piScreenHost)parent.piScreenHost.connect(window);
 };if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',mount);else mount();
})();
