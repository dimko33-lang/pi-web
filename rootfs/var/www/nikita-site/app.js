'use strict';
(() => {
const root = document.documentElement;
// Return to the existing panel document only from the exact entry it opened.
if(location.hash==='#panel-return' && location.search==='?resume=1' && document.referrer==='https://@@PANEL_HOST@@/' && history.length>1){
  const entry=location.pathname, match=/^\/nikita\/([a-z_]+)\/$/.exec(entry);
  if(match){
    history.replaceState({...history.state,panelReturn:entry},'',entry+location.search);
    document.addEventListener('click',event=>{
      const link=event.target.closest?.('a[href]');
      if(event.defaultPrevented||event.button!==0||event.metaKey||event.ctrlKey||event.shiftKey||event.altKey||!link||history.state?.panelReturn!==entry||location.pathname!==entry)return;
      if(link.origin==='https://@@PANEL_HOST@@' && link.pathname==='/profiles' && new URL(link.href).searchParams.get('chat')===match[1]){event.preventDefault();history.back();}
    });
  }
}
const readerStyle = document.createElement('style');
readerStyle.textContent = `
:root[data-theme]{--paper:#141414;--ink:#e2e0dc;--dim:#aaa8a3;--line:#383836;--chip:#20201f;--divider-ink:var(--line);background:var(--paper);color:var(--ink);color-scheme:dark}
:root[data-theme=light]{--paper:#faf9f6;--ink:#262623;--dim:#65645e;--line:#d8d7d0;--chip:#f0efea;color-scheme:light}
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
root.dataset.theme = 'dark';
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
 const response=await fetch(path,{credentials:'same-origin',cache:path==='/nikita/lightcone/messages.json'?'no-cache':'no-store'});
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
async function chart(spec, container) {
 if(!spec||!Array.isArray(spec.data)||spec.data.length<1||spec.data.length>8)throw new Error('Charts support 1–8 series');
 const data=spec.data.map(t=>{if(!['scatter','bar'].includes(t.type||'scatter')||!Array.isArray(t.x)||!Array.isArray(t.y)||t.x.length!==t.y.length||t.x.length>5000||!t.y.every(finite)||!t.x.every(v=>finite(v)||(typeof v==='string'&&v.length<100)))throw new Error('Invalid chart data');const out={type:t.type||'scatter',x:t.x.map(v=>typeof v==='string'?label(v):v),y:t.y,name:label(t.name),mode:['lines','markers','lines+markers'].includes(t.mode)?t.mode:'lines'};return out;});
 const l=spec.layout||{},title=typeof l.title==='string'?l.title:l.title?.text;
 const axisTitle=a=>label(typeof a?.title==='string'?a.title:a?.title?.text);
 await loadPlotly();
 await Plotly.newPlot(container,data,{title:{text:label(title),font:{size:16}},paper_bgcolor:'#000',plot_bgcolor:'#000',font:{color:'#bdbdbd',family:'Arial, sans-serif'},xaxis:{title:{text:axisTitle(l.xaxis)},gridcolor:'#222',zerolinecolor:'#444'},yaxis:{title:{text:axisTitle(l.yaxis)},gridcolor:'#222',zerolinecolor:'#444'},margin:{l:58,r:18,t:60,b:55},autosize:true},{responsive:true,displaylogo:false,showTips:false,scrollZoom:false,modeBarButtonsToRemove:['sendDataToCloud']});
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
function localStamp(day,hour,minute){return day.slice(8,10)+'.'+day.slice(5,7)+'.'+day.slice(0,4)+', '+hour+':'+minute;}
function stamp(original){const raw=typeof original?.date==='string'?original.date:'';const literal=/^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})/.exec(raw);if(literal)return localStamp(literal[1]+'-'+literal[2]+'-'+literal[3],literal[4],literal[5]);const seconds=Number(original?.date_unixtime);if(String(original?.date_unixtime??'').trim()!==''&&Number.isFinite(seconds)&&seconds>=0&&seconds<253402300800)return MOSCOW_STAMP.format(new Date(seconds*1000));return 'Open in LightCone';}
function createdStamp(value){const date=new Date(value);return Number.isNaN(date.getTime())?'':MOSCOW_STAMP.format(date);}
async function channelFeed(piweb) {
 const channel=piweb?'Pi Web':'LightCone', folder=piweb?'piwep':'lightcone';
 document.title='nikita · '+channel;$('#lightcone').hidden=false;
 const feed=$('#lightcone-messages'),seen=new Set();let busy=false,first=true;
 async function refresh(){
  if(busy)return;busy=true;
  try{
   const archive=await load('/nikita/'+folder+'/messages.json',64000000);
   if(archive.author?.id!=='user@@ACCOUNT_ID@@'||!Array.isArray(archive.messages))throw new Error('Invalid archive');
   const fresh=archive.messages.filter(m=>m.author_id==='user@@ACCOUNT_ID@@'&&Number.isSafeInteger(m.original?.id)&&m.original.id>0&&typeof m.text==='string'&&!seen.has(m.original.id)).sort((a,b)=>b.original.id-a.original.id);
   const anchor=feed.firstChild,oldHeight=document.documentElement.scrollHeight,hold=!first&&scrollY>100;
   for(const [i,m]of fresh.entries()){
    const box=document.createElement('article');box.className='message feed-message';box.id='message-'+m.original.id;
    const source=document.createElement('a');source.className='feed-source';source.href='https://t.me/c/'+(piweb?'@@PROJECT_PEER_SHORT@@':'@@LC_PEER_SHORT@@')+'/'+m.original.id;source.rel='noopener noreferrer';
    source.textContent=stamp(m.original);
    const body=document.createElement('div');box.append(body,source);feed.insertBefore(box,first?null:anchor);
    await render({title:channel,body:m.text},body);
    if(piweb && m.photo===true)addPhoto(body,folder,m.original.id);
    seen.add(m.original.id);
    if(i%12===11)await new Promise(resolve=>setTimeout(resolve,0));
   }
   if(hold)window.scrollBy(0,document.documentElement.scrollHeight-oldHeight);
   first=false;status.hidden=true;document.dispatchEvent(new Event('nikita-lightcone-ready'));
  }catch(e){status.hidden=false;status.textContent=e.message;}finally{busy=false;}
 }
 await refresh();
 setInterval(()=>{if(!document.hidden)refresh();},60000);
 document.addEventListener('visibilitychange',()=>{if(!document.hidden)refresh();});
}
function noteTitle(value){const title=String(value??'');return (title.match(/\*\*/g)||[]).length%2 ? title+'**' : title;}
const photoObserver=new IntersectionObserver(entries=>{for(const {target,isIntersecting} of entries){if(!isIntersecting)continue;photoObserver.unobserve(target);fetch(target.dataset.photo,{credentials:'same-origin'}).then(async r=>{if(!r.ok||!/^image\/(jpeg|png|gif|webp)\b/.test(r.headers.get('content-type')||''))throw Error();const reader=new FileReader();reader.onload=()=>{target.src=reader.result;};reader.readAsDataURL(await r.blob());}).catch(()=>{target.alt='Photo unavailable';});}},{rootMargin:'500px'});
function addPhoto(body,folder,id){const img=document.createElement('img');img.alt='Photo';img.dataset.photo='/nikita/'+folder+'/photos/'+id+'.jpg';img.style.maxWidth='100%';body.prepend(img);photoObserver.observe(img);}
// The panel mounts this same document behind its owner session. Only the row source changes.
const scoped=/^\/nikita\/accounts\/([a-z][a-z0-9_-]*)\/([a-z][a-z0-9_-]*)\/$/.exec(location.pathname);
const scopedBase=scoped && '/api/telegram/accounts/'+scoped[1];
function scopeTabs(){
 const base='/nikita/accounts/'+scoped[1]+'/';const nav=$('.salon-nav');
 for(const tab of nav.querySelectorAll('[id$="-tab"]')){
  const key=tab.id.slice(0,-4);if(key==='individual_2'){tab.remove();continue;}if(key==='notes'){tab.href='/go/hub';continue;}
  tab.href=base+(key==='individual'?'individual_dm':key)+'/';
 }
 // A custom bound profile can use the same reader without a new global navigation item.
 if(!Array.from(nav.querySelectorAll('[id$="-tab"]')).some(tab=>tab.pathname===location.pathname)){
  const tab=document.createElement('a');tab.hidden=true;tab.id=scoped[2]+'-tab';tab.href=location.pathname;nav.append(tab);
 }
}
async function scopedRows(v,append){
 const profiles=await load(scopedBase+'/profiles?view=peers');const entry=profiles.find(item=>item.id===v.profile);
 if(!entry)throw Error('Conversation unavailable');
 const peer=entry.chatId;let rows=append && peer===v.peer?v.rows.slice():[],cursor=rows.length?v.next:0;
 while(peer && rows.length<v.limit && cursor!==null){
  const params=new URLSearchParams({peer,profile:v.profile,order:v.oldest?'asc':'desc',before:cursor});
  const page=await load(scopedBase+'/history?'+params,1800000);
  for(const [id,role,text] of page.rows)rows.push({key:'local-'+peer+'-'+id,original:{id},text,role});
  if(page.next!==null && (!page.rows.length || page.next!==page.rows.at(-1)[0] || page.next===cursor))throw Error('Invalid history cursor');
  cursor=page.next;
 }
 replaceRows(v,rows);v.peer=peer;v.next=peer?cursor:null;v.label=entry.label;
}
function replaceRows(v,rows){
 const fresh=new Map(rows.map(m=>[m.key??m.original.id,m]));
 if(scoped)for(const m of v.rows){const next=fresh.get(m.key);if(next && (next.text!==m.text || next.role!==m.role)){v.shown.get(m.key)?.remove();v.shown.delete(m.key);}}
 for(const [id,box] of v.shown)if(!fresh.has(id)){box.remove();v.shown.delete(id);}
 v.rows=rows;
}
function startTabs(){
 const views=new Map();let active;
 // Store only navigation state in this tab, never feed text or article URLs.
 const slot=k=>'salon-position-v1:'+(scoped?scoped[1]+':':'')+k;
 function restore(k){try{return JSON.parse(sessionStorage.getItem(slot(k)))||{};}catch{return {};}}
 function remember(v){if(!v||v.pending)return;const boxes=v.key==='notes'?v.el.querySelectorAll('li'):v.el.children;const anchor=Array.from(boxes).find(el=>el.getBoundingClientRect().bottom>0);const id=anchor?.dataset.positionId;v.scroll=scrollY;try{sessionStorage.setItem(slot(v.key),JSON.stringify({y:v.scroll,id,dy:anchor?.getBoundingClientRect().top,oldest:!!v.oldest,limit:v.limit}));}catch{}}
 function reposition(v){if(active!==v||!v.pending)return;const pos=v.pending;v.pending=null;const el=Array.from(v.el.querySelectorAll('[data-position-id]')).find(n=>n.dataset.positionId===pos.id);scrollTo(0,el&&Number.isFinite(pos.dy)?scrollY+el.getBoundingClientRect().top-pos.dy:pos.y||0);}
 window.addEventListener('pagehide',()=>remember(active));
 const order=document.createElement('button'); order.type='button';order.textContent='↑  Newest first';
 document.querySelector('main').prepend(readerTools(order));
 order.onclick=async()=>{const v=active;if(!v)return;order.disabled=true;try{while(v.painting || (scoped && v.busy))await new Promise(r=>setTimeout(r,10));if(v!==active)return;v.oldest=!v.oldest;order.textContent=v.oldest?'↓  Oldest first':'↑  Newest first';if(v.key==='notes'){const list=$('#publications');const f=document.createDocumentFragment();while(list.lastElementChild)f.append(list.lastElementChild);list.append(f);}else{v.el.replaceChildren();v.shown.clear();v.limit=20;if(scoped)await refresh(v);else await paint(v);}}finally{order.disabled=false;}};
 for(const link of document.querySelectorAll('.salon-nav [id$="-tab"]')){
  const key=link.id.slice(0,-4),label=link.textContent,path=link.pathname;
  if(scoped && key==='notes')continue;
  const el=key==='notes'?$('#list'):document.createElement('section');if(key!=='notes')document.querySelector('main').append(el);el.hidden=true;
  const tab=link,v={key,label,path,tab,el,profile:scoped?path.split('/').at(-2):null,scroll:0,ready:false,busy:false,last:0,rows:[],shown:new Map(),limit:20};const pos=restore(key);v.oldest=!!pos.oldest;v.limit=Math.max(20,Number(pos.limit)||20);v.pending=pos;views.set(path,v);
  tab.onclick=e=>{if(e.button||e.ctrlKey||e.shiftKey||e.metaKey||e.altKey)return;e.preventDefault();if(active!==v){history.pushState(null,'',path);activate(v);}};
 }
 function indicator(v){if(active!==v)return;const empty=v.ready&&v.key!=='notes'&&!v.rows.length;status.textContent=v.error||(empty?'No messages yet.':'Loading…');status.hidden=v.ready&&!v.error&&!empty;}
 function activate(v){if(active&&active!==v){remember(active);active.pending=restore(active.key);}active=v;order.textContent=v.oldest?'↓  Oldest first':'↑  Newest first';if(scoped){$('#panel-link').href='/profiles?'+new URLSearchParams({account:scoped[1],chat:v.profile});}else{if(v.key!=='notes')sessionStorage.setItem('salon-profile',v.key);$('#panel-link').href='https://@@PANEL_HOST@@/profiles?chat='+encodeURIComponent(sessionStorage.getItem('salon-profile')||'piwep');}for(const item of views.values()){item.el.hidden=item!==v;if(item===v)item.tab.setAttribute('aria-current','page');else item.tab.removeAttribute('aria-current');}document.title='nikita · '+v.label;scrollTo(0,v.scroll);if(scoped)v.el.hidden=true;else if(v.ready)reposition(v);indicator(v);void refresh(v);}
 async function paint(v){if(v.painting||active!==v)return;v.painting=true;try{
  const rows=v.oldest&&!scoped?v.rows.slice(-v.limit).reverse():v.rows.slice(0,v.limit);let prev=null;
  for(const m of rows){if(active!==v)break;const id=m.key??m.original.id;let box=v.shown.get(id);if(!box){box=document.createElement('article');box.className='message feed-message';box.dataset.positionId=String(id);const body=document.createElement('div'),source=document.createElement('a');source.className='feed-source';if(m.link)source.href=m.link;else if(!m.key)source.href='https://t.me/c/'+(v.key==='piwep'?'@@PROJECT_PEER_SHORT@@':'@@LC_PEER_SHORT@@')+'/'+id;source.textContent=scoped?m.role:m.key?.startsWith('local-')?'':stamp(m.original);box.append(body,source);v.el.insertBefore(box,prev?prev.nextSibling:v.el.firstChild);v.shown.set(id,box);await render({title:v.label,body:m.text},body);if(m.file&&/^[0-9]+-[0-9]+\.(jpg|png|gif|webp|mp4|ogg|bin)$/.test(m.file)){const url='/nikita/archive/'+(['individual','individual_2'].includes(v.key)?'guest_dm':v.key)+'/'+m.file;if(['jpg','png','gif','webp'].includes(m.kind)){const img=document.createElement('img');img.alt='Photo';img.style.maxWidth='100%';img.dataset.photo=url;body.prepend(img);photoObserver.observe(img);}else{const a=document.createElement('a');a.href=url;a.download=m.filename||m.file;a.textContent=m.filename||'Attachment';body.append(a);}}else if(m.photo===true)addPhoto(body,v.key,id);await new Promise(r=>setTimeout(r,0));}prev=box;}
 }finally{v.painting=false;}}
 async function refresh(v,append=false){if(v.busy)return;if(!scoped&&v.ready&&Date.now()-v.last<30000){if(v.key!=='notes')await paint(v);return;}v.busy=true;try{
 if(scoped){await scopedRows(v,append);if(active===v){v.el.hidden=false;document.title='nikita · '+v.label;}await paint(v);}
 else if(v.key==='notes'){const rows=await load('/nikita/data/index.json');if(!Array.isArray(rows))throw Error('Invalid publication list');const sig=JSON.stringify(rows);if(v.signature!==sig){const fragment=document.createDocumentFragment();for(const row of rows.slice().sort((a,b)=>(v.oldest?1:-1)*(new Date(a.created)-new Date(b.created)))){if(!/^[a-f0-9]{24}$/.test(row.id)||row.id==='@@HIDDEN_NOTE@@')continue;const li=document.createElement('li'),a=document.createElement('a'),date=document.createElement('small');a.href=/^\d{4}-\d{2}-\d{2}\/[a-z0-9-]+$/.test(row.slug)&&/^[a-f0-9]{32}$/.test(row.share)?'/nikita/'+row.slug+'/?a='+row.share:'/nikita/?p='+row.id;a.innerHTML=DOMPurify.sanitize(marked.parseInline(noteTitle(row.title)),{ALLOWED_TAGS:['strong','em','code','del'],ALLOWED_ATTR:[]});date.textContent=createdStamp(row.created);li.dataset.positionId=row.id;li.append(a,date);fragment.append(li);}$('#publications').replaceChildren(fragment);v.signature=sig;}}
 else{const full=await load('/nikita/archive/'+v.key+'/messages.json',128000000);if(!Array.isArray(full))throw Error('Invalid archive');const legacy=['piwep','lightcone'].includes(v.key);const archive=legacy?await load(v.path+'messages.json',64000000):{author:{id:'user@@ACCOUNT_ID@@'},messages:[]};if(archive.author?.id!=='user@@ACCOUNT_ID@@'||!Array.isArray(archive.messages))throw Error('Invalid archive');if(v.key==='lightcone'){const media=await load(v.path+'media.json',6400000);const byId=new Map(archive.messages.map(m=>[m.original?.id,m]));for(const m of media.messages||[]){if(m.author_id!==archive.author.id||!m.photo)continue;const existing=byId.get(m.original.id);if(existing){existing.photo=true;if(!existing.text)existing.text=m.text;}else archive.messages.push(m);}}const next=archive.messages.filter(m=>m.author_id===archive.author.id&&Number.isSafeInteger(m.original?.id)&&m.original.id>0&&typeof m.text==='string').sort((a,b)=>b.original.id-a.original.id);const fromTelegram=new Set(full.map(m=>m.original.id));const combined=full.concat(next.filter(m=>!fromTelegram.has(m.original.id))).sort((a,b)=>Number(b.original.date_unixtime)-Number(a.original.date_unixtime)||b.original.id-a.original.id);replaceRows(v,combined);await paint(v);}
 v.ready=true;v.error='';v.last=Date.now();reposition(v);}catch(e){v.error=e.message;if(scoped){v.el.replaceChildren();v.shown.clear();v.rows=[];v.next=null;v.ready=false;}}finally{v.busy=false;if(scoped && active===v)v.el.hidden=!v.ready;indicator(v);}}
 // The visible global links mirror the original tabs; reuse their retained views.
 document.addEventListener('click',e=>{if(e.defaultPrevented||e.button||e.metaKey||e.ctrlKey||e.altKey||e.shiftKey)return;const a=e.target.closest('a[href]');if(!a||a.target||a.origin!==location.origin||a.search||a.hash)return;const v=views.get(a.pathname);if(!v||a===v.tab)return;e.preventDefault();if(active!==v){history.pushState(null,'',v.path);activate(v);}});
 history.scrollRestoration='manual';window.addEventListener('popstate',()=>{const v=views.get(location.pathname);if(v)activate(v);else location.reload();});
 window.addEventListener('scroll',()=>{const v=active;if(v&&!v.painting&&(scoped?v.ready&&!v.busy&&(v.next!=null||v.limit<v.rows.length):v.limit<v.rows.length)&&scrollY+innerHeight>=document.documentElement.scrollHeight-600){v.limit+=20;if(scoped)void refresh(v,true);else void paint(v);}},{passive:true});
 setInterval(()=>{if(!document.hidden&&active)void refresh(active);},60000);document.addEventListener('visibilitychange',()=>{if(!document.hidden&&active)void refresh(active);});const initial=views.get(location.pathname);if(!initial)throw Error('Conversation unavailable');activate(initial);
}
async function main() {
 if(scoped){scopeTabs();startTabs();return;}
 if(!new URLSearchParams(location.search).has('a')&&!new URLSearchParams(location.search).has('p')&&[...document.querySelectorAll('.salon-nav [id$="-tab"]')].some(a=>a.pathname===location.pathname)&&$('#piwep-tab')){startTabs();return;}
 document.querySelector('main').prepend(readerTools());
 const piweb=location.pathname==='/nikita/piwep/', messagesPage=piweb||location.pathname==='/nikita/lightcone/';
 $(piweb?'#piwep-tab':messagesPage?'#lightcone-tab':'#notes-tab')?.setAttribute('aria-current','page');
 if(messagesPage){await channelFeed(piweb);return;}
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
  const q=s=>document.querySelector(s), panel='https://@@PANEL_HOST@@', chat=!!q('#chatMsgs'), profiles=q('#profile-tabs'), salon=q('.salon-nav');
  if((!chat&&!profiles&&!salon)||q('#nika-global'))return;
  const items=[['nikita',''],['Pi Web','piwep'],['CurveLab','curvelab'],['ARRI','arri'],['LightCone','lightcone'],['Soul Lake','lake'],['My Simeiz','moisimeiz'],['Salon Niki','salon_nikita'],['My DM','owner_dm'],['Other DMs','guest_dm'],['@@PERSONAL_DM_LABEL@@','individual'],['Notes','notes'],['LC','lc'],['DB','db']];
  if(salon && !location.pathname.startsWith('/nikita/accounts/') && q('#individual_2-tab'))items.splice(items.findIndex(([,id])=>id==='notes'),0,[q('#individual_2-tab').textContent,'individual_2']);
  const root=document.documentElement,bar=document.createElement('div'),nav=document.createElement('nav'),actions=document.createElement('div'),toggle=document.createElement('a');
  bar.id='nika-global'; nav.ariaLabel='Navigation'; actions.className='nika-actions';if(!chat)bar.append(nav);bar.append(actions);bar.classList.toggle('corner-only',chat);actions.append(toggle);document.body.prepend(bar);
  const style=document.createElement('style');style.textContent=`
  #nika-global{--off:#55534f;--on:#e2e0dc;--bg:#141414;--line:#383836;position:fixed;inset:0 0 auto;z-index:10000;box-sizing:border-box;min-height:32px;--corner-width:58px;--corner-right:2.4px;padding:0 0 0 12px;background:var(--bg);color:var(--on);font:400 14px/32px system-ui,sans-serif}
  html[data-theme=light] #nika-global{--off:#a4a19b;--on:#262623;--bg:#faf9f6;--line:#d8d7d0}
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
  const source=profiles||salon; const original=label=>Array.from(source?.querySelectorAll('a')||[]).find(a=>a.textContent.trim().toLowerCase()===label.toLowerCase());
  function fallback(id){if(!id)return panel+'/profiles';if(id==='notes')return panel+'/go/hub';if(id==='lc'||id==='db')return panel+'/go/'+(id==='lc'?'lightcone':'debri');return panel+'/go/hub?chat='+id;}
  // Only the Salon shell owns in-place history navigation. Profile tabs are settings controls.
  const historyLink=(label,id)=>salon&&location.pathname.startsWith('/nikita/')&&id?original(label):null;
  if(!chat)new ResizeObserver(()=>root.style.setProperty('--nika-nav-height',bar.offsetHeight+'px')).observe(bar);
  const links=(chat?[]:items).map(([label,id])=>{const a=document.createElement('a');a.textContent=label;a.referrerPolicy='no-referrer';a.href=fallback(id);if(nav.childElementCount)nav.append(' ');nav.append(a);a.onclick=e=>{const orig=historyLink(label,id);if(orig&&!e.metaKey&&!e.ctrlKey&&!e.shiftKey&&!e.altKey){e.preventDefault();orig.click();}};return a;});
  function sync(){if(chat)return;items.forEach(([label,id],i)=>{const orig=historyLink(label,id),a=links[i];a.href=(!id && q('#panel-link')?.href)||orig?.href||fallback(id);const active=profiles?!id:original(label)?.hasAttribute('aria-current');if(active)a.setAttribute('aria-current','page');else a.removeAttribute('aria-current');});}
  if(source)new MutationObserver(sync).observe(source,{subtree:true,childList:true,attributes:true,attributeFilter:['href','aria-current']});sync();toggle.textContent=chat?'nikita':'Chat';toggle.href=location.pathname.startsWith('/nikita/accounts/')?'/':chat?panel+'/profiles':panel+'/';toggle.referrerPolicy='no-referrer';
  root.dataset.theme='dark';if(chat){root.classList.add('dark');root.classList.remove('pre-light');root.style.background='#16191e';}if(window.frameElement && parent.piScreenHost)parent.piScreenHost.connect(window);
 };if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',mount);else mount();
})();
