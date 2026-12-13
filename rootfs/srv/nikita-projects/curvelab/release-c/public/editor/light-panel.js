/* Optical layer adapter. Film design belongs to the document. Source position,
 * inspection mode, and loupe are transient like the camera. */
(function(scope){
  'use strict';
  const light=scope.CurveLabLight;
  scope.installLightPanel=function({state,svg,strokes,change,redraw,fit,storage,closeInspector,showLayers}){
    const glass=scope.CurveLabGlass.controls(svg);
    const stage=svg.closest('.stage'),ns=svg.namespaceURI;
    const dock=document.createElement('section');
    dock.className='lt-dock'; dock.hidden=true;
    dock.innerHTML=`<div class="lt-title"><strong>Собор света</strong><small>ВОСЬМОЕ ЧУДО</small></div>
      <div class="lt-sun"><label for="ltSun">☼ &nbsp; Солнце</label><output id="ltMm" for="ltSun"></output></div>
      <div class="lt-track"><input type="range" id="ltSun" min="0" max="60" step="0.1" value="0" aria-label="Смещение источника, мм">
        <div>${[0,12,24,36,48,60].map(s=>`<button data-mm="${s}" title="Источник: ${s} мм">${s}</button>`).join('')}<button id="ltMid" data-mm="30" title="Источник: 30 мм" aria-label="30 мм">✧</button></div></div>
      <button id="ltEdit" hidden title="Редактировать кривые при раскрытых крыльях · 0 мм">Кривые</button>
      <button id="ltScreen" title="Точечная проекция через две плёнки">Экран</button>
      <button id="ltZoom" title="Весь витраж или крупный план">Лупа</button>
      <button id="ltToggle" aria-controls="ltTools" aria-expanded="false">Оптика</button>
      <div id="ltTools" hidden>
        <div><b>Оптический театр</b><button id="ltClose" aria-label="Закрыть">×</button></div>
        <label>Просмотр<select id="ltMode"><option value="art">Витраж · огибающая</option><option value="rays">Экран · через щели</option><option value="line">Огибающая · источник 2 мм</option><option value="a">A · решётка</option><option value="b">B · шесть фаз</option></select></label>
        <p id="ltHint"></p>
        <label>Размах<input data-key="depth" type="range" min="0" max="0.92" step="0.01"></label>
        <label data-for="drawing">Движение<select data-key="motion"><option value="fold">Складка</option><option value="turn">Поворот</option><option value="lift">Подъём</option></select></label>
        <label data-for="drawing">Штрих<input data-key="stroke" type="range" min="0.25" max="6" step="0.05"></label>
        <label data-for="vespers">Лепестки<input data-key="petals" type="range" min="8" max="24" step="1"></label>
        <label data-for="vespers">Каустики<input data-key="focus" type="range" min="-0.45" max="0.45" step="0.01"></label>
        <label>Двойной муар<input data-key="vernier" type="checkbox"></label>
        <div><button id="ltA">SVG · A</button><button id="ltB">SVG · B</button><a href="editor/examples/vespers-build.txt" target="_blank" rel="noopener">Сборка ↗</a></div>
        <button id="ltRemove">Убрать оптический слой</button>
      </div>`;
    stage.appendChild(dock);
    const el=id=>dock.querySelector('#lt'+id), tools=el('Tools'), sun=el('Sun');
    const mode=el('Mode'), add=document.getElementById('ltAdd');
    let cache='',art=null,layer=null,zoom=false,plan=null,layoutKey='';
    const bound=cv=>state.theatre?.glass===1&&!!scope.CurveLabGlass.info(cv);
    function edit(cv){
      if(!state.theatre?.glass)return;
      if(mode.value!=='art'){mode.value='art';mode.onchange();}
      controls(false);sun.value='0';move();glass.pick(cv||{},null);
      if(!cv)showLayers();
      redraw();
    }
    el('Edit').onclick=()=>edit();
    const key='curvelab.opticalSource';
    try{sun.value=storage().getItem(key)||'0';}catch{}
    function controls(open){if(open)closeInspector();tools.hidden=!open;el('Toggle').setAttribute('aria-expanded',String(open));}
    el('Close').onclick=()=>controls(false);
    el('Toggle').onclick=()=>controls(tools.hidden);
    tools.onkeydown=e=>{if(e.key==='Escape') controls(false);};
    const isPlate=()=>mode.value==='a'||mode.value==='b';
    function shine(){
      const s=+sun.value;
      el('Mm').textContent=s.toFixed(1)+' мм';
      for(const b of dock.querySelectorAll('[data-mm]')) b.classList.toggle('lt-current',+b.dataset.mm===s);
      if(layer&&!isPlate()) light.expose(layer,state.theatre,mode.value,s);
      const editing=!!state.theatre?.glass&&mode.value==='art'&&s===0;
      glass.show(editing);
      el('Edit').setAttribute('aria-pressed',String(editing));
    }
    function move(){
      const wasEditing=glass.active();shine();try{storage().setItem(key,sun.value);}catch{}
      if(wasEditing!==glass.active()&&state.curves.some(c=>c.selected&&bound(c)))redraw();
    }
    sun.oninput=move;
    for(const b of dock.querySelectorAll('[data-mm]')) b.onclick=()=>{sun.value=b.dataset.mm;move();};
    function inspect(){
      const t=state.theatre;if(!t)return;
      const W=svg.clientWidth||900,H=svg.clientHeight||600;
      const artMode=mode.value==='art' && t.art==='vespers';
      const w=zoom?(artMode?495:690):(artMode&&W/H<.86?748:1380),h=zoom?(artMode?480:560):998;
      const k=Math.min(W/w,H/h);
      fit({x:t.x-W/(2*k),y:t.y-H/(2*k)-(artMode&&zoom?74:0),w:W/k,h:H/k});
    }
    el('Zoom').onclick=()=>{zoom=!zoom;el('Zoom').textContent=zoom?'Целиком':'Лупа';inspect();};
    el('Screen').onclick=()=>{mode.value=mode.value==='rays'?'art':'rays';mode.onchange();};
    mode.onchange=()=>{zoom=false;el('Zoom').textContent='Лупа';redraw();inspect();};
    function update(t){change(t);redraw();}
    for(const input of dock.querySelectorAll('[data-key]')) input.onchange=()=>{
      const v=input.type==='checkbox'?input.checked:input.tagName==='SELECT'?input.value:+input.value;
      const k=input.dataset.key;
      if(state.theatre&&v!==state.theatre[k])update(light.clean({...state.theatre,[k]:v}));
    };
    add.onclick=()=>{
      if(state.theatre){controls(true);return;}
      const curves=strokes();if(!curves.length){
        add.nextElementSibling.textContent='Draw a visible cubic Bézier first. Then return here to project it.';
        return;
      }
      add.nextElementSibling.textContent='The projection follows your visible Bézier strokes. Use Fit to see both.';
      let x=-Infinity,y=0;
      for(const c of curves)for(const p of c.points){x=Math.max(x,p[0]);y+=p[1]/(curves.length*4);}
      update(light.clean({x:x+760,y}));inspect();controls(true);
    };
    el('Remove').onclick=()=>{controls(false);update(null);};
    for(const [index,id] of [[1,'A'],[2,'B']]) el(id).onclick=()=>{
      const a=document.createElement('a');a.download='curvelab-'+id+'.svg';
      const design=plan?plan.artwork(strokes(true)):art;
      a.href=URL.createObjectURL(new Blob([light.plate(state.theatre,design,index)],{type:'image/svg+xml'}));
      a.click();setTimeout(()=>URL.revokeObjectURL(a.href),3000);
    };
    function paint(){
      const t=state.theatre;
      if(!t){
        if(layer){glass.sync(null,null,[]);glass.show(false);plan=null;layoutKey='';stage.classList.remove('lt-active');layer.remove();layer=art=null;cache='';controls(false);dock.hidden=true;mode.value='art';zoom=false;el('Zoom').textContent='Лупа';}
        return;
      }
      const drawing=t.art==='drawing', paths=drawing||t.glass?strokes(!!t.glass):[];
      const mirror=drawing?null:state.ellipses.find(m=>m.id===t.mirror&&m.rx>0&&m.ry>0&&Number.isFinite(m.rx+m.ry));
      const key=JSON.stringify([t,mirror?.rx,mirror?.ry]);
      const hash=key+mode.value+JSON.stringify(paths);
      if(hash===cache)return;
      if(!layer){
        stage.classList.add('lt-active');
        layer=document.createElementNS(ns,'g');layer.id='lightLayer';layer.setAttribute('pointer-events','none');
        svg.prepend(layer);dock.hidden=false;
      }
      dock.querySelector('.lt-title strong').textContent=drawing?'Оптический театр':'Собор света';
      dock.querySelector('.lt-title small').textContent=drawing||t.glass?paths.length+' BÉZIER · 6 ФАЗ':'ВОСЬМОЕ ЧУДО';
      el('Edit').hidden=!t.glass;
      for(const row of dock.querySelectorAll('[data-for]'))row.hidden=row.dataset.for!==t.art;
      for(const input of dock.querySelectorAll('[data-key]')){
        const v=t[input.dataset.key];if(input.type==='checkbox')input.checked=v;else input.value=v;
      }
      el('Screen').textContent=mode.value==='rays'?'Витраж':'Экран';
      sun.disabled=isPlate();
      for(const b of dock.querySelectorAll('[data-mm]'))b.disabled=sun.disabled;
      el('Hint').textContent=({art:'Усреднение по периоду решётки, яркость нормирована. Щели видны в режиме «Экран».',rays:'Точечный источник, геометрическая проекция обеих плёнок. Приблизьте, чтобы различить щели.',line:'Усреднение для равномерного горизонтального источника шириной 2 мм.',a:'Неподвижная маска. Печать 1:1, период 2,88 мм.',b:'Неподвижная развёртка. Период 3 мм, полоса 0,5 мм.'})[mode.value];
      if(key!==layoutKey){plan=t.glass?scope.CurveLabGlass.bind(t,mirror):null;layoutKey=key;}
      glass.sync(layer,plan,paths);
      const cathedral=!drawing&&mode.value==='art';
      if(plan&&!cathedral)plan.attach(null);
      art=plan?plan.artwork(paths,cathedral):drawing?light.drawing(t,paths):scope.CurveLabVespers(t,mirror);
      if(!art){cache=hash;return;} // the mounted gallery was updated in place
      layer.setAttribute('transform',`translate(${t.x} ${t.y-(cathedral?500:0)})`);
      if(isPlate()){
        const file=light.plate(t,art,mode.value==='a'?1:2);
        layer.innerHTML=`<g transform="scale(4.5)"><rect x="-148.5" y="-105" width="297" height="210" fill="white"/>${file.slice(file.indexOf('>')+1,-6).replaceAll('<use xlink:href=', '<use href=')}</g>`;
      }else layer.innerHTML=light.mount(t,art,mode.value);
      if(plan&&cathedral)plan.attach(layer);
      shine();cache=hash;
    }
    return {paint,markup:()=>layer?.outerHTML||'',inspect,glass,bound,edit};
  };
})(globalThis);
