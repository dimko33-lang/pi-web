/* CurveLab • optical bench. Units are mm. A is at z=0, B at z=g.
 * Only the ray pencil changes. Plates, including the two Vernier tracks,
 * are independent of the current source coordinate. No animation clock. */
(function (scope) {
  'use strict';
  const L=480, g=20, pitch=2.88, slit=.24, n=6;
  const M=1+g/L, P=pitch*M, w=slit*M, cell=P/n;
  const step=cell*L/g, D=L*pitch/(step-pitch), K=(1+D/L)*pitch, shift=P-cell;
  const flashWidth=.15;
  const bench=Object.freeze({L,g,pitch,slit,n,P,w,flashWidth,cell,step,D,K,shift});
  const series=(n,fn)=>Array.from({length:n},(_,i)=>fn(i)).join('');
  const num=x=>Math.round(x*1e5)/1e5;
  const bound=(x,min,max,d)=>Number.isFinite(x)?Math.max(min,Math.min(max,x)):d;
  const rail=[{delta:1/18,ink:'#76fff4',y:59,start:-23},{delta:-1/22,ink:'#ffb649',y:66,start:-29}];
  const clean=t=>t && typeof t==='object' ? {
    art:t.art==='vespers'?'vespers':'drawing', x:bound(t.x,-1e6,1e6,0), y:bound(t.y,-1e6,1e6,0),
    ...(t.art==='vespers'&&t.glass===1 ? {glass:1} : {}),
    motion:['turn','lift'].includes(t.motion)?t.motion:'fold', stroke:bound(t.stroke,.25,6,1),
    depth:bound(t.depth,0,.92,.72), petals:Math.round(bound(t.petals,8,24,12)),
    focus:bound(t.focus,-.45,.45,.17), mirror:Math.round(bound(t.mirror,0,1e8,1)),
    vernier:t.vernier!==false
  } : null;
  function cast(x,j,offset=0){
    const a=j*pitch+offset;
    return {a, b:M*a-x*g/L, screen:(1+D/L)*a-x*D/L};
  }
  // Area overlap of a projected slit with a stripe, averaged analytically
  // over a horizontal uniform source. The hinge function integrates a box.
  function transmission(d,b,source=0){
    const r=source*g/(2*L);
    function h(x){
      if (r<1e-10 || x>r) return Math.max(x,0);
      return x < -r ? 0 : (x+r)**2/(4*r);
    }
    const u=(b+w)/2, v=(b-w)/2;
    if (Math.abs(d)>=u+r-1e-12) return 0;
    return Math.max(0, Math.min(1,(h(d+u)-h(d+v)-h(d-v)+h(d-u))/w));
  }
  function weights(s,source=0){
    return Array.from({length:n},(_,i)=>transmission(s*g/L-i*cell,cell,source));
  }
  const rect=(x,y,a,b)=>`M${num(x)} ${num(y)}h${num(a)}v${num(b)}h${num(-a)}Z`;
  function grate(p,aperture,halfHeight,off=0){
    return series(84,k=>rect((k-39)*p+off-aperture/2,-halfHeight,aperture,2*halfHeight));
  }
  // At q=2.5 the two slowly beating bands share a centre. Relative pitches
  // give exactly opposite velocities on the screen (not in plate space).
  const groove=(j,r)=>6.25+(j-2.5)*(P+r.delta);
  function vernier(s,source=0){
    return rail.map(r=>Array.from({length:6-2*r.start},(_,k)=>{
      const j=k+r.start, b=cast(s,j).b;
      return {x:b-shift*s/step, value:transmission(b-groove(j,r),.115,source)};
    }));
  }
  const black='#000000';
  const use=(id,tr='')=>`<use href="#lt-${id}"${tr?' transform="'+tr+'"':''}/>`;
  const solid=(d,c)=>`<path d="${d}" fill="${c}"/>`;
  // A third, short comb is centred halfway between two code columns.
  // Its image appears only during the central transition, never at any
  // of the six detents. It is actual ink, not a phase-dependent overlay.
  const flash = `<g transform="translate(0 62.5)">
    <path d="M-15 0L-5 -1.6L-8 -5L-2 -3L0 -7.5L2 -3L8 -5L5 -1.6L15 0L5 1.6L8 5L2 3L0 7.5L-2 3L-8 5L-5 1.6Z" fill="#ffb751"/>
    <path d="M-12 0L-2 -1.6L0 -7L2 -1.6L12 0L2 1.6L0 7L-2 1.6Z" fill="#fffde1"/></g>`;
  function core(t,art){
    let defs=art.glassDefs||'';
    let film=solid(rect(-120,-72,254,144),black);
    for (let i=0;i<n;i++){
      defs+=`<g id="lt-pose${i}">${art.pose(i)}</g>`;
      defs+=`<clipPath id="lt-cut${i}"><path d="${grate(P,cell,t.vernier?55:71,-cell*i)}"/></clipPath>`;
      film+=`<g clip-path="url(#lt-cut${i})">${use('pose'+i,`translate(${i*shift} 0)`)}</g>`;
    }
    if(t.vernier){
      for(const r of rail){
        film+=solid(series(6-2*r.start,k=>rect(groove(k+r.start,r)-.115/2,r.y-2.25,.115,4.5)),r.ink);
      }
      defs+=`<clipPath id="lt-flashCut"><path d="${series(10,k=>rect((k-2)*P-1.25-flashWidth/2,55,flashWidth,15))}"/></clipPath>`;
      film+=`<g clip-path="url(#lt-flashCut)"><g transform="translate(6.25 0)">${flash}</g></g>`;
    }
    return {defs,film};
  }
  const frame=(color)=>{
    const marks=series(4,i=>`<path transform="translate(${i%2?132:-132} ${i<2?-85:85})" d="M-4 0H4M0 -4V4M-2 -2H2V2H-2Z" fill="none" stroke="#000" stroke-width=".13"/>`);
    const rule=`<path d="M-50 86H50M-50 84V88M50 84V88M-50 86${'m10 0v-1v1'.repeat(9)}" fill="none" stroke="#000" stroke-width=".15"/>`;
    const vine=series(2,i=>`<g transform="scale(1 ${i?1:-1})"><path d="M-129 74H129M-129 80H129${series(42,k=>`M${k*6-126} 77q3 -5 6 0q-3 5 -6 0Z`)}" fill="none" stroke="${color}" stroke-width=".3"/></g>`);
    return marks+rule+vine+solid('M-3 -83L0 -87L3 -83Z',black);
  };
  function plate(t,art,index){
    let content;
    if(index===1){
      content=`<path d="${rect(-128,-72,262,144)+grate(pitch,slit,68)}" fill="#000" fill-rule="evenodd"/>`+frame('#c19342');
    }else{
      const {defs,film}=core(t,art);
      content=`<defs>${defs}</defs>${film}`+frame('#267d97');
    }
    return `<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" width="297mm" height="210mm" viewBox="-148.5 -105 297 210"><title>CurveLab · ${index===1?'A / aperture':'B / glass'} · 1:1</title>${content.replaceAll('<use href=', '<use xlink:href=')}</svg>`;
  }
  // Exact mode clips the static interlace through the projected aperture
  // mask, then projects to screen (one view unit = K/P mm on screen).
  // Gallery mode shows the period-averaged, exposure-normalized envelope,
  // not a claim that the narrow dark stripes disappear on a real screen.
  function mount(t,art,mode){
    const exact=mode==='rays', gallery=mode==='art';
    const {defs,film}=core(t,art);
    let body=exact ? `<defs><clipPath id="lt-ray"><path id="lt-rayMask" d="${grate(P,w,68*M)}"/></clipPath></defs><g clip-path="url(#lt-ray)">${film}</g>` :
      series(n,i=>`<g id="lt-light${i}" style="mix-blend-mode:plus-lighter">${use('pose'+i,`translate(${i*shift} 0)`)}</g>`);
    body=`<g id="lt-throw" style="isolation:isolate">${body}</g>`;
    if(!exact && t.vernier) body+=`<g id="lt-beat"></g><g id="lt-flash">${flash}</g>`;
    if(gallery) return `<defs>${defs}${art.defs||''}</defs>${art.back}<g transform="${art.screen}">${body}</g>${art.front||''}`;
    return `<defs>${defs}</defs>${solid(rect(-950,-640,1900,1280),'#03050a')}<g transform="scale(5.1)">${body}</g>`;
  }
  function expose(node,t,mode,s){
    const q=s/step;
    const find=id=>node.querySelector('#lt-'+id);
    find('throw').setAttribute('transform',`translate(${num(-shift*q)} 0)`);
    if(mode==='rays'){
      find('rayMask').setAttribute('transform',`translate(${num(-cell*q)} 0)`);
    }else{
      const size=mode==='line'?2:0;
      weights(s,size).forEach((a,i)=>find('light'+i).setAttribute('opacity',num(a)));
      if(t.vernier){
        find('beat').innerHTML=vernier(s,size).map((cells,i)=>cells.map(({x,value})=>value>0 ?
          `<rect x="${num(x-1.5)}" y="${rail[i].y-2.25}" width="3.02" height="4.5" fill="${rail[i].ink}" opacity="${num(value)}"/>`:'').join('')).join('');
        find('flash').setAttribute('transform',`translate(${num(6.25-shift*q)} 0)`);
        find('flash').setAttribute('opacity',num(transmission(s*g/L-1.25,flashWidth,size)));
      }
    }
  }
  // Reusable exposure source: fit visible cubic strokes, including their
  // world rotations. No source geometry is copied back into the drawing.
  function drawing(t,strokes){
    let x0=Infinity,y0=Infinity,x1=-Infinity,y1=-Infinity;
    for(const c of strokes) for(const [x,y] of c.points){x0=Math.min(x,x0);x1=Math.max(x,x1);y0=Math.min(y,y0);y1=Math.max(y,y1);}
    const dx=Math.max(x1-x0,1),dy=Math.max(y1-y0,1);
    const scale=t.motion==='turn'?94/Math.hypot(dx,dy):Math.min(198/dx,(t.motion==='lift'?56:92)/dy);
    const outline=strokes.map(c=>{
      const points=c.points.map(([x,y])=>num((x-(x0+x1)/2)*scale)+' '+num((y-(y0+y1)/2)*scale));
      return `<path d="M${points[0]}C${points.slice(1).join(' ')}" stroke="${/^#[\da-f]{6}$/i.test(c.ink)?c.ink:'#ffdda5'}" stroke-width="${num(t.stroke*bound(c.width,.5,12,2))}" fill="none" stroke-linecap="round"/>`;
    }).join('');
    return {glassDefs:`<g id="lt-user">${outline}</g>`,pose(i){
      const u=i/(n-1), h=t.depth*u;
      const tr=t.motion==='turn'?`rotate(${num(h*180)})`:t.motion==='lift'?`translate(0 ${num(45*h-22.5*t.depth)})`:`scale(${num(1-h)} 1)`;
      return use('user',tr);
    },back:solid(rect(-680,-480,1360,960),'#080f21'),screen:'scale(5.1)'};
  }
  scope.CurveLabLight=Object.freeze({bench,clean,cast,weights,transmission,vernier,mount,expose,drawing,plate});
})(globalThis);
