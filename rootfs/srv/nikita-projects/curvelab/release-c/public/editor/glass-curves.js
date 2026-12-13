/* Linked glass: one editable cubic per span. A pane can be painted many
 * times (vaults, radial copies, optical exposures) without cloning its knots.
 * Only the trusted design functions supply paint and transforms. Documents
 * contain numeric bindings, never markup, expressions or executable templates. */
(function(scope){
  'use strict';
  const unit=[1,0,0,1,0,0];
  const apply=([a,b,c,d,e,f],[x,y])=>[a*x+c*y+e,b*x+d*y+f];
  const compose=([a,b,c,d,e,f],[g,h,i,j,x,y])=>[a*g+c*h,b*g+d*h,a*i+c*j,b*i+d*j,a*x+c*y+e,b*x+d*y+f];
  function inverse([a,b,c,d,x,y]){
    const k=a*d-b*c;
    if(!k)throw Error('Degenerate pane');
    return [d/k,-b/k,-c/k,a/k,(c*y-d*x)/k,(b*x-a*y)/k];
  }
  const round=x=>Math.round(x*1e5)/1e5;
  const format=p=>p.map(round).join(' ');
  const numbers=/-?(?:\d*\.)?\d+(?:e[-+]?\d+)?/gi;
  const match=(s,key)=>s.match(new RegExp(' '+key+'="([^"]*)"'))?.[1];
  // The small transform vocabulary of the design, not an SVG file importer.
  function matrix(s){
    let m=unit;
    for(const [,op,args] of s.matchAll(/([a-z]+)\(([^)]*)\)/ig)){
      const [x,y]=args.match(numbers).map(Number),a=x*Math.PI/180;
      if(op==='translate')m=compose(m,[1,0,0,1,x,y||0]);
      else if(op==='scale')m=compose(m,[x,0,0,y??x,0,0]);
      else if(op==='rotate')m=compose(m,[Math.cos(a),Math.sin(a),-Math.sin(a),Math.cos(a),0,0]);
      else if(op==='skewX')m=compose(m,[1,0,Math.tan(a),1,0,0]);
      else throw Error('Unsupported transform '+op);
    }
    return m;
  }
  // Authored lines and quadratics have exact cubic representations. Never
  // weld across a moveto, even when two subpaths happen to share an endpoint.
  function spans(d){
    const tokens=d.match(/-?(?:\d*\.)?\d+(?:e[-+]?\d+)?|[a-z]/ig);
    let i=0,cmd,p,start,q,move;
    const point=()=>[+tokens[i++],+tokens[i++]];
    const mix=(a,b,t)=>a.map((v,k)=>v+(b[k]-v)*t);
    const result=[];
    while(i<tokens.length){
      if(/^[a-z]$/i.test(tokens[i]))cmd=tokens[i++];
      if(cmd==='M'){p=start=point();move=true;cmd='L';q=null;continue;}
      let c1,c2,end;
      if(cmd==='C'){c1=point();c2=point();end=point();}
      else if(cmd==='Q'||cmd==='T'){
        q=cmd==='Q'?point():mix(q||p,p,2);end=point();c1=mix(p,q,2/3);c2=mix(end,q,2/3);
      }else{
        if(cmd==='L')end=point();
        else if(cmd==='H')end=[+tokens[i++],p[1]];
        else if(cmd==='V')end=[p[0],+tokens[i++]];
        else if(cmd==='Z')end=start;
        else throw Error('Unknown span '+cmd);
        c1=mix(p,end,1/3);c2=mix(p,end,2/3);
      }
      if(cmd!=='Q'&&cmd!=='T')q=null;
      if(cmd!=='Z'||p[0]!==end[0]||p[1]!==end[1])result.push({points:[p,c1,c2,end],move});
      if(cmd==='Z'){result.at(-1).close=true;cmd=null;}
      p=end;move=false;
    }
    return result;
  }
  const token=/@(\d+);/g;
  // Resolve the design's section instances at zero exposure, in editor space.
  // Detached templates are traversed only from their visible references.
  function layout(art,pieces,t){
    const names=new Map();
    function tree(s){
      const top={children:[],m:unit},stack=[top];
      for(const [tag] of s.matchAll(/<g\b[^>]*>|<\/g>|<use [^>]+>|@\d+;/g)){
        if(tag==='</g>'){stack.pop();continue;}
        const parent=stack.at(-1);
        if(tag[0]==='@'){parent.children.push(pieces[+tag.slice(1,-1)]);continue;}
        const g={m:matrix(match(tag,'transform')||''),children:[]};
        const id=match(tag,'id');if(id)names.set('#'+id,g);
        if(tag.startsWith('<use'))g.ref=match(tag,'href');else stack.push(g);
        parent.children.push(g);
      }
      return top;
    }
    function walk(node,m){
      if(node.instances){node.instances.push(m);return;}
      const next=compose(m,node.m);
      if(node.ref)walk(names.get(node.ref),next);
      for(const child of node.children)walk(child,next);
    }
    tree(art.defs+art.glassDefs);
    const frame=[1,0,0,1,t.x,t.y-500];
    walk(tree(art.back),frame);
    walk(tree(art.pose(0)),compose(frame,matrix(art.screen)));
  }
  function draft(t,mirror){
    const pieces=[],slots=[null],counts=new Map();
    const art=scope.CurveLabVespers(t,mirror,(group,d,style)=>{
      const n=(counts.get(group)||0)+1;counts.set(group,n);
      const part={style,group,n,spans:spans(d),instances:[]};
      for(const span of part.spans){span.key=slots.length;slots.push(part);}
      return '@'+(pieces.push(part)-1)+';';
    });
    layout(art,pieces,t);
    return {art,pieces,slots};
  }
  let original;
  function design(){
    if(!original)original=draft(scope.CurveLabLight.clean({art:'vespers'}));
    return original;
  }
  // Only for authoring the JSON. Nothing ever backfills missing/deleted spans.
  function create(){
    const curves=[];
    for(const part of design().pieces){
      const ink=match(' '+part.style,'stroke'),fill=match(' '+part.style,'fill');
      const color=[ink,fill].find(s=>/^#[\da-f]{6}$/i.test(s))||'#ffdb99';
      for(const s of part.spans){
        const [p0,c1,c2,p3]=s.points.map(p=>apply(part.instances[0],p).map(round));
        const id=s.key+1;
        curves.push({id,_order:id,glass:s.key,p0,c1,c2,p3,color,detached:true});
      }
    }
    return curves;
  }
  function info(cv){
    if(!Number.isSafeInteger(cv?.glass))return null;
    const part=design().slots[cv.glass];if(!part)return null;
    const i=cv.glass-part.spans[0].key;
    const wing=part.group.endsWith('wing');
    let name='Contour '+part.n;
    if(wing)name=part.n===1?'Lower edge':part.n<=8?'Vein '+(part.n-1):part.n===16?'Upper edge':part.n===17?'Inner edge':'Glass '+part.n;
    return {group:part.group,label:name+(part.spans.length>1?' · '+(i+1):''),part};
  }
  // Rebuild closed fills from current spans. A gap (hide or delete) breaks the
  // contour instead of closing it with a spurious chord or restoring old ink.
  function paint(part,byKey,inv){
    let d='',accents='',last='',broken=false;
    for(const span of part.spans){
      const stroke=byKey.get(span.key);
      if(!stroke){broken=true;last='';continue;}
      const [p,a,b,z]=stroke.points.map(pt=>format(apply(inv,pt)));
      const cubic=`C${a} ${b} ${z}`;
      if(!last||span.move)d+='M'+p;
      else if(last!==p)d+='L'+p;
      d+=cubic;if(span.close&&!broken)d+='Z';last=z;
      if(stroke.ink||stroke.width){
        const ink=stroke.ink||stroke.color;
        accents+=`<path d="M${p}${cubic}" fill="none" stroke="${ink}" stroke-width="${stroke.width||1.5}" stroke-linecap="round"/>`;
      }
    }
    if(!d)return '';
    let style=part.style;
    if(broken){
      style=style.replace(/fill="[^"]*"/,'fill="none"');
      if(style.includes('stroke="none"'))style=style.replace('stroke="none"','stroke="#ffdb99"');
    }
    return `<path d="${d}" ${style}/>`+accents;
  }
  function bind(t,mirror){
    const plan=draft(t,mirror),base=design(),matrices=new Map();
    if(base.slots.length!==plan.slots.length)throw Error('Glass layout changed');
    for(const [i,piece] of plan.pieces.entries()){
      piece.inv=inverse(base.pieces[i].instances[0]);
      const copies=piece.instances.map(m=>compose(m,piece.inv));
      for(const s of piece.spans)matrices.set(s.key,copies);
    }
    // Change only the affected glass in a mounted gallery. Rebuilding the
    // entire cathedral on every handle move also invalidates all SVG uses.
    let last=null, mounts=null;
    function artwork(strokes,live=false){
      const byKey=new Map();
      for(const s of strokes){
        if(!s.glass||!s.points?.every(p=>p.length===2&&p.every(Number.isFinite)))continue;
        const valid=c=>/^#[\da-f]{6}$/i.test(c)?c:null;
        byKey.set(s.glass,{points:s.points,ink:valid(s.ink),color:valid(s.color)||'#ffdb99',width:Number.isFinite(s.width)?s.width:null});
      }
      const paths=plan.pieces.map(p=>paint(p,byKey,p.inv));
      if(live&&mounts){
        paths.forEach((value,i)=>{
          if(value!==last[i])for(const g of mounts[i])g.innerHTML=value;
        });
        last=paths;
        return null;
      }
      if(live)last=paths;
      const expand=s=>s.replace(token,(_,i)=>live?`<g data-pane="${i}">${paths[i]}</g>`:paths[i]);
      const {art}=plan;
      return {...art,back:expand(art.back),defs:expand(art.defs),glassDefs:expand(art.glassDefs)};
    }
    function attach(layer){
      mounts=layer?plan.pieces.map(()=>[]):null;
      if(layer)for(const g of layer.querySelectorAll('g[data-pane]'))mounts[+g.dataset.pane].push(g);
    }
    return {artwork,matrices,attach};
  }
  // Interaction geometry is separate from the printable layer. Reuse it across
  // camera changes; each repeated span still belongs to exactly one object.
  function controls(svg){
    const ns=svg.namespaceURI,targets=document.createElementNS(ns,'g');
    targets.id='glassOutlines';
    let rows=new Map(),layout=null,instance=null,enabled=false;
    function sync(layer,plan,strokes){
      layout=plan;
      if(!plan){targets.remove();rows.clear();instance=null;return;}
      if(!targets.isConnected)layer.after(targets);
      const next=new Map();
      for(const s of strokes){
        const copies=plan.matrices.get(s.glass);if(!copies)continue;
        let row=rows.get(s.id);
        if(!row){
          const el=document.createElementNS(ns,'path');
          const attrs={'data-outline-id':s.id,'data-id':s.id,'data-drag':'outline-body','data-pick-outline':'true',
            fill:'none',stroke:'transparent','stroke-width':12,'vector-effect':'non-scaling-stroke','pointer-events':'stroke'};
          for(const [k,v] of Object.entries(attrs))el.setAttribute(k,v);
          targets.appendChild(el);row={el};
        }
        if(copies!==row.copies||s.points.some((p,i)=>p.some((x,j)=>row.pts[i][j]!==x))){
          row.copies=copies;row.pts=s.points.map(p=>p.slice());
          row.placed=copies.map(m=>s.points.map(p=>apply(m,p)));
          row.el.setAttribute('d',row.placed.map(ps=>'M'+format(ps[0])+'C'+ps.slice(1).map(format).join(' ')).join(''));
        }
        next.set(s.id,row);
      }
      for(const [id,row] of rows)if(!next.has(id))row.el.remove();
      rows=next;
    }
    function show(on){
      enabled=on;
      targets.style.display=on?'':'none';
      if(!on)targets.querySelector('[data-hover-preview]')?.remove();
    }
    function pick(cv,point){
      instance=null;
      const row=rows.get(cv.id);if(!point||!row||row.copies.length<2)return;
      let best=Infinity;
      row.placed.forEach((ps,index)=>{
        for(let i=0;i<=24;i++){
          const t=i/24,u=1-t,w=[u*u*u,3*u*u*t,3*u*t*t,t*t*t];
          const d=point.reduce((acc,x,k)=>acc+(x-ps.reduce((v,p,j)=>v+w[j]*p[k],0))**2,0);
          if(d<best){best=d;instance={id:cv.id,index};}
        }
      });
    }
    function transform(cv){
      const copies=layout?.matrices.get(cv.glass);
      return copies?.[instance?.id===cv.id?instance.index:0]||copies?.[0]||unit;
    }
    function handles(mk,cv,points,pixel){
      if(!enabled||cv.hidden||!cv.selected)return;
      const pts=points.map(p=>apply(transform(cv),p));
      const line=(d,stroke,width)=>mk('path',{d,fill:'none',stroke,'stroke-width':width,'pointer-events':'none','vector-effect':'non-scaling-stroke'});
      const d='M'+format(pts[0])+'C'+pts.slice(1).map(format).join(' ');
      line(d,'#021b36',5);line(d,'#4de5ff',2.4);
      const guides=`M${format(pts[0])}L${format(pts[1])}M${format(pts[2])}L${format(pts[3])}`;
      line(guides,'#031222',2.5);line(guides,'#fff',1);
      for(const i of [0,3,1,2]){
        const end=i===0||i===3,attrs={cx:pts[i][0],cy:pts[i][1]};
        mk('circle',{...attrs,r:7*pixel,fill:'transparent','pointer-events':'all','data-id':cv.id,
          'data-drag':'curve-'+['p0','c1','c2','p3'][i],style:'cursor:grab'});
        mk('circle',{...attrs,r:(end?4.7:3.8)*pixel,fill:end?'#fff':'#09cfff',stroke:'#032d5b',
          'stroke-width':1.4,'vector-effect':'non-scaling-stroke','pointer-events':'none'});
      }
    }
    // Move the adjoining knot too, but never weld across a deliberate gap.
    function join(curves,cv,key,point){
      const piece=info(cv)?.part;if(!piece||!['p0','p3'].includes(key))return;
      const spans=piece.spans,i=cv.glass-spans[0].key,first=key==='p0';
      let j=first?i-1:i+1;
      if(first&&spans[i].move){j=i;while(j+1<spans.length&&!spans[j+1].move)j++;if(!spans[j].close)return;}
      if(!first){
        if(spans[i].close){j=i;while(!spans[j].move)j--;}
        else if(!spans[j]||spans[j].move)return;
      }
      const other=curves.find(o=>o.glass===spans[j]?.key),k=first?'p3':'p0';
      if(other&&!other.rot&&!cv.rot&&other[k].every((v,n)=>v===cv[key][n]))other[k]=point.slice();
    }
    return {sync,show,pick,handles,join,transform,active:()=>enabled};
  }
  scope.CurveLabGlass=Object.freeze({create,info,bind,apply,inverse,unit,controls});
})(globalThis);
