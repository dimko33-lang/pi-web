'use strict';
(() => {
const root = document.documentElement;
const readerStyle = document.createElement('style');
readerStyle.textContent = `
:root[data-theme]{--paper:#141414;--ink:#e2e0dc;--dim:#aaa8a3;--line:#383836;--chip:#20201f;--divider-ink:var(--line);background:var(--paper);color:var(--ink);color-scheme:dark}
:root[data-theme=light]{--paper:#fff;--ink:#262623;--dim:#65645e;--line:#d8d7d0;--chip:#f0efea;color-scheme:light}
html[data-theme=light] .message :is(td,th){border-color:var(--line)}
html[data-theme=light] .diagram svg rect{fill:#fff;stroke:var(--line)}
html[data-theme=light] .diagram svg text{fill:var(--ink)}
html[data-theme=light] .diagram button{color:var(--ink)}
body,.salon-header{background:var(--paper)}
:root[data-theme]{--surface:var(--paper);--inactive-ink:var(--dim)}
html[data-theme] body,html[data-theme] body header,html[data-theme] #status{background:var(--paper);color:var(--ink)}
html[data-theme] :is(.feed-source,#publications small,.hint,.intro,.identity,.scope,.reply-hint){color:var(--dim)}
html[data-theme] :is(.profile-picker-trigger,select,textarea,input[type=number],.diagram button){background:var(--chip);color:var(--ink);border-color:var(--line)}
html[data-theme] .profile-picker-list,html[data-theme] button:not(.profile-picker-option):not(.reader-tools button):not(.reader-theme-icon){background-color:var(--chip);color:var(--ink);border-color:var(--line)}
html[data-theme] #profile-tabs a[aria-current=page],html[data-theme] .profile-picker-option[aria-selected=true]{color:var(--ink)}
html[data-theme=light] .error{color:#933328}
.salon-nav a,.message-date,.archive-summary,.count,.identity,.status,.empty,.back,.message blockquote{color:var(--dim)}
a:hover,.message strong,.salon-nav a:is(:hover,:focus-visible,[aria-current]){color:var(--ink)}
.message+.message{border-color:var(--line)}
.reader-tools{display:flex;flex-wrap:wrap;align-items:center;gap:6px;margin:0 0 1.35rem}
.reader-tools button{appearance:none;cursor:pointer;border:0;background:transparent;color:var(--dim);font:500 13px/1.2 system-ui;min-height:44px;padding:0 12px;margin-inline-start:-12px}
.reader-tools button:hover,.reader-tools button:focus-visible{background:transparent;color:var(--ink)}
.reader-tools button:focus-visible{outline:2px solid currentColor;outline-offset:2px}
.reader-tools button:disabled{opacity:.55;cursor:default}
`;
document.head.append(readerStyle);
const storageKey='nikita.notes.theme';
root.dataset.theme='dark';
if(document.getElementById('answer')){
 try { if(localStorage.getItem(storageKey)==='light')root.dataset.theme='light'; }catch{}
 const apply=()=>{
  const light=root.dataset.theme==='light';
  root.style.background=light?'#fff':'#141414';
  root.style.colorScheme=light?'light':'dark';
  const meta=document.querySelector('meta[name="theme-color"]');if(meta)meta.content=light?'#fff':'#141414';
 };
 apply();
 document.addEventListener('nikita-note-theme',()=>{
  apply();
  try{localStorage.setItem(storageKey,root.dataset.theme);}catch{}
  if(globalThis.Plotly)for(const plot of document.querySelectorAll('.chart.js-plotly-plot')){
   const {paper,ink,grid,zero}=chartColors();
   Plotly.relayout(plot,{paper_bgcolor:paper,plot_bgcolor:paper,'font.color':ink,'xaxis.gridcolor':grid,'yaxis.gridcolor':grid,'xaxis.zerolinecolor':zero,'yaxis.zerolinecolor':zero}).catch(()=>{});
  }
 });
}
// Keep the theme switch outside routed content, including loading/error screens.

readerStyle.textContent += `
html[data-theme] button.reader-theme-icon{position:fixed;z-index:15;top:2px;right:12px;display:grid;place-items:center;width:28px;height:28px;padding:0;margin:0;border:0;border-radius:0;color:var(--dim);background:transparent;box-shadow:none;appearance:none;cursor:pointer;font:18px/1 system-ui}
html[data-theme] .reader-theme-icon:hover{color:var(--ink)}
html[data-theme] .reader-theme-icon:focus-visible{outline:2px solid currentColor;outline-offset:1px}
.salon-header:has(.reader-theme-icon){padding-right:48px}
body:has(>.reader-theme-icon) main{padding-top:max(38px,2.5rem)}
`;
function readerTools(order) {
  if (!order) return document.createDocumentFragment();
  const tools = document.createElement('div'); tools.className = 'reader-tools'; tools.append(order); return tools;
}

const $ = s => document.querySelector(s);
const status = $('#status');
const fail = (node, text) => { const p=document.createElement('p'); p.className='render-error';p.textContent=text;node.append(p); };
const finite = v => typeof v==='number' && Number.isFinite(v) && Math.abs(v)<1e100;
const label = v => typeof v==='string' ? v.slice(0,200).replace(/</g,'‹').replace(/>/g,'›') : '';
async function load(path, maxChars=600000) {
 const response=await fetch(path,{credentials:'same-origin',cache:'no-store'});
 if(!response.ok)throw new Error('Page unavailable');
 const raw=await response.text();if(raw.length>maxChars)throw new Error('Document too large');return JSON.parse(raw);
}
function prepareMath(text) {
 const math=[];
 const source=text.split(/(```[\s\S]*?```|~~~[\s\S]*?~~~|`[^`\n]+`)/g).map((part,i)=>i%2?part:part.replace(/\$\$([\s\S]+?)\$\$|\\\[([\s\S]+?)\\\]|(?<![\\$])\$([^\n$]+?)\$(?!\$)|\\\(([^\n]+?)\\\)/g,(all,a,b,c,d)=> {
  const index=math.length;math.push({source:a??b??c??d,display:a!==undefined||b!==undefined});return '<span data-math="'+index+'"></span>';
 })).join('');return {source,math};
}
function diagram(spec, container) {
 if(!spec || !Array.isArray(spec.nodes) || !Array.isArray(spec.edges) || spec.nodes.length<1 || spec.nodes.length>40 || spec.edges.length>80)throw new Error('Diagrams support 1–40 nodes and up to 80 edges');
 const ns='http://www.w3.org/2000/svg',make=(tag,attrs={})=>{const el=document.createElementNS(ns,tag);for(const [k,v]of Object.entries(attrs))el.setAttribute(k,String(v));return el;};
 const nodes=new Map(), cols=Math.min(3,spec.nodes.length), height=Math.ceil(spec.nodes.length/cols)*120+40, width=900;
 for(const [i,n]of spec.nodes.entries()) {if(typeof n.id!=='string'||nodes.has(n.id))throw new Error('Node IDs must be unique strings');nodes.set(n.id,{label:label(n.label||n.id),x:finite(n.x)?Math.max(100,Math.min(800,n.x)):150+(i%cols)*300,y:finite(n.y)?Math.max(40,Math.min(height-40,n.y)):70+Math.floor(i/cols)*120});}
 const svg=make('svg',{viewBox:`0 0 ${width} ${height}`,role:'img','aria-label':'Diagram'});
 const defs=make('defs'),marker=make('marker',{id:'arrow-'+Math.random().toString(36).slice(2),viewBox:'0 0 10 10',refX:9,refY:5,markerWidth:7,markerHeight:7,orient:'auto-start-reverse'});
 marker.append(make('path',{d:'M 0 0 L 10 5 L 0 10 z',fill:'#777'}));defs.append(marker);svg.append(defs);
 for(const edge of spec.edges){const a=nodes.get(edge.from),b=nodes.get(edge.to);if(!a||!b)throw new Error('Edge references an unknown node');svg.append(make('line',{x1:a.x,y1:a.y+25,x2:b.x,y2:b.y-25,stroke:'#777','stroke-width':1.5,'marker-end':`url(#${marker.id})`}));if(edge.label){const t=make('text',{x:(a.x+b.x)/2+8,y:(a.y+b.y)/2,fill:'#999','font-size':12});t.textContent=label(edge.label);svg.append(t);}}
 for(const n of nodes.values()){svg.append(make('rect',{x:n.x-125,y:n.y-25,width:250,height:50,rx:4,fill:'#111',stroke:'#444'}));const t=make('text',{x:n.x,y:n.y+5,'text-anchor':'middle',fill:'#bdbdbd','font-size':14});t.textContent=n.label.length>30?n.label.slice(0,29)+'…':n.label;const title=make('title');title.textContent=n.label;t.append(title);svg.append(t);}
 let zoom=1;for(const [caption,scale]of [['−',.8],['+',1.25],['Reset',0]]){const button=document.createElement('button');button.textContent=caption;button.type='button';button.addEventListener('click',()=>{zoom=scale?Math.max(.5,Math.min(3,zoom*scale)):1;const w=width/zoom,h=height/zoom;svg.setAttribute('viewBox',`${(width-w)/2} ${(height-h)/2} ${w} ${h}`);});container.append(button);}container.append(svg);
}
let plotlyReady;
function loadPlotly(){return plotlyReady ||= new Promise((resolve,reject)=>{const script=document.createElement('script');script.src='/nikita/vendor/plotly.js';script.onload=resolve;script.onerror=()=>{plotlyReady=null;script.remove();reject(new Error('Chart library unavailable'));};document.head.append(script);});}
const chartColors=()=>root.dataset.theme==='light' ? {paper:'#fff',ink:'#262623',grid:'#e5e5e5',zero:'#aaa'} : {paper:'#000',ink:'#bdbdbd',grid:'#222',zero:'#444'};
async function chart(spec, container) {
 if(!spec||!Array.isArray(spec.data)||spec.data.length<1||spec.data.length>8)throw new Error('Charts support 1–8 series');
 const data=spec.data.map(t=>{if(!['scatter','bar'].includes(t.type||'scatter')||!Array.isArray(t.x)||!Array.isArray(t.y)||t.x.length!==t.y.length||t.x.length>5000||!t.y.every(finite)||!t.x.every(v=>finite(v)||(typeof v==='string'&&v.length<100)))throw new Error('Invalid chart data');const out={type:t.type||'scatter',x:t.x.map(v=>typeof v==='string'?label(v):v),y:t.y,name:label(t.name),mode:['lines','markers','lines+markers'].includes(t.mode)?t.mode:'lines'};return out;});
 const l=spec.layout||{},title=typeof l.title==='string'?l.title:l.title?.text;
 const axisTitle=a=>label(typeof a?.title==='string'?a.title:a?.title?.text);
 await loadPlotly();
 const {paper,ink,grid,zero}=chartColors();
 await Plotly.newPlot(container,data,{title:{text:label(title),font:{size:16}},paper_bgcolor:paper,plot_bgcolor:paper,font:{color:ink,family:'Arial, sans-serif'},xaxis:{title:{text:axisTitle(l.xaxis)},gridcolor:grid,zerolinecolor:zero},yaxis:{title:{text:axisTitle(l.yaxis)},gridcolor:grid,zerolinecolor:zero},margin:{l:58,r:18,t:60,b:55},autosize:true},{responsive:true,displaylogo:false,showTips:false,scrollZoom:false,modeBarButtonsToRemove:['sendDataToCloud']});
}
async function render(doc, target=null) {
 if(typeof doc.body!=='string'||typeof doc.title!=='string')throw new Error('Invalid publication format');
 if(!target)document.title=doc.title+' — nikita';
 const article=target||$('#answer'),{source,math}=prepareMath(doc.body);
 article.innerHTML=DOMPurify.sanitize(marked.parse(source,{gfm:true}),{FORBID_TAGS:['style','script','iframe','object','embed','form','input','button','img','video','audio'],FORBID_ATTR:['style','srcset'],ALLOW_DATA_ATTR:true});
 for(const a of article.querySelectorAll('a')){const url=new URL(a.getAttribute('href')||'',location.href);if(!['https:','http:'].includes(url.protocol)){a.removeAttribute('href');}a.rel='noopener noreferrer';}
 for(const span of article.querySelectorAll('[data-math]')){const item=math[Number(span.dataset.math)];if(!item)continue;try{katex.render(item.source,span,{displayMode:item.display,throwOnError:false,trust:false,strict:'warn',maxExpand:1000,maxSize:30});}catch(e){span.textContent=item.source;}}
 article.hidden=false;
 for(const code of article.querySelectorAll('pre > code.language-plotly, pre > code.language-diagram')) {
  const holder=document.createElement('div');holder.className=code.classList.contains('language-plotly')?'chart':'diagram';
  try{const spec=JSON.parse(code.textContent);code.parentElement.replaceWith(holder);if(holder.className==='chart')await chart(spec,holder);else diagram(spec,holder);}catch(e){fail(holder,'Could not render visualization: '+e.message);const details=document.createElement('details'),summary=document.createElement('summary');summary.textContent='Source data';details.append(summary,code.cloneNode(true));holder.append(details);}
 }
 if(!target){status.hidden=true;document.dispatchEvent(new Event('nikita-rendered'));}
}
const MOSCOW_STAMP=new Intl.DateTimeFormat('ru-RU',{timeZone:'Europe/Moscow',day:'2-digit',month:'2-digit',year:'numeric',hour:'2-digit',minute:'2-digit'});
function createdStamp(value){const date=new Date(value);return Number.isNaN(date.getTime())?'':MOSCOW_STAMP.format(date);}
function noteTitle(value){const title=String(value??'');return (title.match(/\*\*/g)||[]).length%2 ? title+'**' : title;}
function startNotes(){
 const slot='salon-position-v1:notes', list=$('#publications');
 let pending={};try{pending=JSON.parse(sessionStorage.getItem(slot))||{};}catch{}
 let oldest=!!pending.oldest, busy=false, last=0, signature;
 const order=document.createElement('button');order.type='button';
 const showOrder=()=>{order.textContent=oldest?'↓  Oldest first':'↑  Newest first';};
 showOrder();document.querySelector('main').prepend(readerTools(order));
 order.onclick=()=>{oldest=!oldest;showOrder();const f=document.createDocumentFragment();while(list.lastElementChild)f.append(list.lastElementChild);list.append(f);};
 history.scrollRestoration='manual';
 window.addEventListener('pagehide',()=>{
  if(pending)return;
  const anchor=Array.from(list.children).find(el=>el.getBoundingClientRect().bottom>0);
  try{sessionStorage.setItem(slot,JSON.stringify({y:scrollY,id:anchor?.dataset.positionId,dy:anchor?.getBoundingClientRect().top,oldest}));}catch{}
 });
 $('#notes-tab').setAttribute('aria-current','page');
 document.title='nikita · Notes';
 async function refresh(){
  if(busy||Date.now()-last<30000)return;busy=true;
  try{
   const rows=await load('/nikita/data/index.json');if(!Array.isArray(rows))throw Error('Invalid publication list');
   const sig=JSON.stringify(rows);
   if(signature!==sig){
    const fragment=document.createDocumentFragment();
    for(const row of rows.slice().sort((a,b)=>(oldest?1:-1)*(new Date(a.created)-new Date(b.created)))){
     if(!/^[a-f0-9]{24}$/.test(row.id)||row.id==='@@HIDDEN_NOTE@@')continue;
     const li=document.createElement('li'),a=document.createElement('a'),date=document.createElement('small');
     a.href=/^\d{4}-\d{2}-\d{2}\/[a-z0-9-]+$/.test(row.slug)
      ? '/nikita/'+row.slug+'/'+(/^[a-f0-9]{32}$/.test(row.share)?'?a='+row.share:'')
      : '/nikita/?p='+row.id;
     a.innerHTML=DOMPurify.sanitize(marked.parseInline(noteTitle(row.title)),{ALLOWED_TAGS:['strong','em','code','del'],ALLOWED_ATTR:[]});
     date.textContent=createdStamp(row.created);li.dataset.positionId=row.id;li.append(a,date);fragment.append(li);
    }
    list.replaceChildren(fragment);signature=sig;
   }
   $('#list').hidden=false;status.hidden=true;last=Date.now();
   if(pending){const el=Array.from(list.children).find(n=>n.dataset.positionId===pending.id);scrollTo(0,el&&Number.isFinite(pending.dy)?scrollY+el.getBoundingClientRect().top-pending.dy:pending.y||0);pending=null;}
  }catch(e){status.hidden=false;status.textContent=e.message;}finally{busy=false;}
 }
 const refreshVisible=()=>{if(!document.hidden)void refresh();};
 setInterval(refreshVisible,60000);document.addEventListener('visibilitychange',refreshVisible);void refresh();
}
async function main() {
 // Return to the same account; Notes itself does not switch accounts.
 const panelOrigin=location.hostname==='@@SITE_HOST@@'?'https://@@PANEL_HOST@@':location.origin;
 const dim=new URLSearchParams(location.search).get('account')==='dim';
 for(const id of ['panel-web','panel-piwep','web-chat']) {
  const link=document.getElementById(id);
  if(!link)continue;
  const url=new URL(link.getAttribute('href'),panelOrigin);
  if(dim&&url.pathname==='/profiles')url.searchParams.set('account','dim');
  link.href=url.href;
 }
 if(dim){const notes=$('#notes-tab');if(notes)notes.href='/nikita/?account=dim';}
 const source=$('#note-source');
 if(source){
  const [title,body]=source.content.children, article=$('#answer');
  const original=$('#note-original');
  $('#notes-tab')?.setAttribute('aria-current','page');
  await render({title:title.textContent,body:body.textContent});
  article.append(original);
  return;
 }
 if(!new URLSearchParams(location.search).has('a')&&!new URLSearchParams(location.search).has('p')&&$('#notes-tab')?.pathname===location.pathname){startNotes();return;}
 $('#notes-tab')?.setAttribute('aria-current','page');
 const token=new URLSearchParams(location.search).get('a');
 if(token!==null){
  if(!/^\/nikita\/\d{4}-\d{2}-\d{2}\/[a-z0-9-]+\/$/.test(location.pathname)||!/^[a-f0-9]{32}$/.test(token))throw new Error('Invalid article link');
  await render(await load(location.pathname+'read/'+token+'.json'));
  return;
 }
 const rows=await load('/nikita/data/index.json');
 if(!Array.isArray(rows))throw new Error('Invalid publication list');
 const validSlug=s=>typeof s==='string'&&/^\d{4}-\d{2}-\d{2}\/[a-z0-9]+(?:-[a-z0-9]+)*$/.test(s);
 const path=location.pathname.match(/^\/nikita\/(\d{4}-\d{2}-\d{2}\/[a-z0-9-]+)\/$/);
 const oldId=new URLSearchParams(location.search).get('p');
 if(path||oldId){
  if(oldId&&!/^[a-f0-9]{24}$/.test(oldId))throw new Error('Invalid publication URL');
  const row=rows.find(r=>path?r.slug===path[1]:r.id===oldId);
  if(!row||!/^[a-f0-9]{24}$/.test(row.id))throw new Error('Publication not found');
  await render(await load('/nikita/data/'+row.id+'.json'));
  if(validSlug(row.slug)&&/^[a-f0-9]{32}$/.test(row.share))history.replaceState(null,'','/nikita/'+row.slug+'/?a='+row.share);
 }
 else {for(const row of rows){if(!/^[a-f0-9]{24}$/.test(row.id)||row.id==='@@HIDDEN_NOTE@@')continue;const li=document.createElement('li'),a=document.createElement('a'),date=document.createElement('small');a.href=validSlug(row.slug)?'/nikita/'+row.slug+'/?a='+row.share:'/nikita/?p='+row.id;a.innerHTML=DOMPurify.sanitize(marked.parseInline(noteTitle(row.title)),{ALLOWED_TAGS:['strong','em','code','del'],ALLOWED_ATTR:[]});date.textContent=createdStamp(row.created);li.append(a,date);$('#publications').append(li);}$('#list').hidden=false;status.hidden=true;}
}
main().catch(e=>{status.hidden=false;status.textContent=e.message;});
})();

;(() => {
 const mount=()=>{
  const q=s=>document.querySelector(s), salon=q('.salon-nav');
  if(!salon||q('#nika-global'))return;
  const tabs=[...salon.querySelectorAll('a[href]:not(#web-chat)')];
  const chatLink=q('#web-chat');
  const root=document.documentElement,bar=document.createElement('div'),nav=document.createElement('nav'),actions=document.createElement('div'),toggle=document.createElement('a');
  bar.id='nika-global'; nav.ariaLabel='Navigation'; actions.className='nika-actions';bar.append(nav,actions);actions.append(toggle);document.body.prepend(bar);
  const style=document.createElement('style');style.textContent=`
  #nika-global{--off:#55534f;--on:#e2e0dc;--bg:#141414;--line:#383836;position:fixed;inset:0 0 auto;z-index:10000;box-sizing:border-box;min-height:32px;--corner-width:58px;--corner-right:2.4px;padding:0 0 0 12px;background:var(--bg);color:var(--on);font:400 14px/32px system-ui,sans-serif}
  html[data-theme=light] #nika-global{--off:#65645e;--on:#262623;--bg:#fff;--line:#d8d7d0}
  #nika-global.has-note-theme nav::before{width:calc(var(--corner-width) + var(--corner-right) + 32px)}
  #nika-global .note-theme{position:fixed;top:2px;right:calc(var(--corner-right) + var(--corner-width));display:grid;place-items:center;width:30px;height:28px;padding:0;color:var(--dim)}
  #nika-global .note-theme:hover,#nika-global .note-theme:focus-visible{color:var(--ink)}
  #nika-global .note-theme svg{width:16px;height:16px;fill:none;stroke:currentColor;stroke-width:1.55;stroke-linecap:round;stroke-linejoin:round}
  #nika-global.corner-only{inset:2px var(--corner-right) auto auto;width:var(--corner-width);min-height:0;padding:0;background:transparent}#nika-global nav{display:block;padding:0;margin:0;font-size:0;line-height:32px;word-spacing:10.5px}#nika-global nav::before{content:'';float:right;height:30px;width:calc(var(--corner-width) + var(--corner-right) + 2px)}#nika-global nav a{display:inline-block;vertical-align:top;font-size:14px;word-spacing:normal}
  #nika-global a,#nika-global button{box-sizing:border-box;position:relative;display:block;flex:none;margin:0;padding:0;border:0;border-radius:0;background:transparent;color:var(--off);font:inherit;text-decoration:none;letter-spacing:normal;white-space:nowrap;cursor:pointer}
  #nika-global nav a+a:before{content:'';position:absolute;top:9px;left:-5px;height:14px;border-left:1px solid var(--line)}#nika-global [aria-current=page]{color:var(--on)}#nika-global [aria-current=page]{-webkit-text-stroke:.35px currentColor}
  #nika-global .nika-actions{position:fixed;top:2px;right:var(--corner-right);width:var(--corner-width);font-size:12px;display:grid;grid-template-columns:minmax(0,1fr);gap:1px;text-align:center;align-items:center}#nika-global .nika-actions>*{height:28px;line-height:28px}#nika-global button{font-size:18px;padding-right:6px}#nika-global :focus-visible{outline:1px solid currentColor;outline-offset:-2px}
  body:has(#nika-global) :is(#profile-tabs,.salon-nav,.reader-theme-icon,.app-brand,.reader-nav,header>.reader-tools){display:none!important}body:has(#nika-global) :is(header:has(#profile-tabs),.salon-header){box-sizing:border-box;height:var(--nika-nav-height,32px)!important;min-height:var(--nika-nav-height,32px)!important;padding:0!important;margin:0!important}body:has(#nika-global) #profile-fullscreen{top:var(--nika-nav-height,32px)!important}
  html[data-theme=light]:has(.corner-only){color-scheme:light;--chat-surface:#eeedea;--chat-surface-hover:#dfdedb;--chat-surface-border:#cccac5;--chat-paper:#faf9f6;--chat-text:#262623;--chat-muted:#66645f}
  html[data-theme=light] body:has(.corner-only) :is(.app,.workspace,#drawerChat,.chat-inner,#chatMsgs,.chat-in,#chatUsage){background:var(--chat-paper)!important;color:var(--chat-text)}
  html[data-theme=light] body:has(.corner-only) :is(.cm,.cm h1,.cm h2,.cm h3,.cm h4,.cm strong,.cm li,.cm p,.cm th,.cm td,.mpop,.mpop-name,.pmpt-sheet,.pmpt-sheet textarea,.reasoning-card,.pi-web-notice,#filesWin,#chatInput){color:var(--chat-text)!important}
  html[data-theme=light] body:has(.corner-only) :is(.mpop-hint,.mpop-foot,.cm small,.thinking-thought,.think-fold,.chat-usage button,.mpop button,.pmpt-btn,#chatPlus,#chatFilesX,#chatMic:not(.recording)){color:var(--chat-muted)!important}
  html[data-theme=light] body:has(.corner-only) :is(.cm pre,.cm code,.cm blockquote,.cm th,.cm-undo,.pmpt-btn,.mpop-item:hover){background:var(--chat-surface)!important;border-color:var(--chat-surface-border);color:var(--chat-text)}html[data-theme=light] body:has(.corner-only) .cm a{color:#28558e}html[data-theme=light] body:has(.corner-only) #chatInput{background:transparent!important;caret-color:var(--chat-text)}html[data-theme=light] body:has(.corner-only) #chatInput::placeholder{color:var(--chat-muted)} `;document.head.append(style);
  new ResizeObserver(()=>root.style.setProperty('--nika-nav-height',bar.offsetHeight+'px')).observe(bar);
  for(const tab of tabs){
    const link=tab.cloneNode(true);link.removeAttribute('id');
    if(nav.childElementCount)nav.append(' ');
    nav.append(link);
  }
  toggle.textContent='Chat';toggle.href=chatLink?.href||'/';toggle.referrerPolicy='no-referrer';
  if(q('#answer')){
    const theme=document.createElement('button');theme.type='button';theme.className='note-theme';bar.classList.add('has-note-theme');actions.prepend(theme);
    const sun='<circle cx="12" cy="12" r="4"/><path d="M12 2v2m0 16v2M2 12h2m16 0h2M5 5l1.5 1.5m11 11L19 19M5 19l1.5-1.5m11-11L19 5"/>';
    const moon='<path d="M20.9 13A9 9 0 0 1 11 3.1a9 9 0 1 0 9.9 9.9Z"/>';
    const sync=()=>{
      const light=root.dataset.theme==='light';
      theme.title=light?'Тёмная тема':'Светлая тема';theme.setAttribute('aria-label',theme.title);
      theme.innerHTML='<svg viewBox="0 0 24 24" aria-hidden="true">'+(light?moon:sun)+'</svg>';
    };
    sync();theme.addEventListener('click',()=>{
      root.dataset.theme=root.dataset.theme==='light'?'dark':'light';sync();
      document.dispatchEvent(new Event('nikita-note-theme'));
    });
  }
 };if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',mount);else mount();
})();
