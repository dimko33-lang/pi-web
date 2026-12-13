/* Vespers / The eighth wonder. A generative stained-glass score.
 * Architecture in scene units. The optical miniature is in plate-B mm.
 * Only ink made by miniature() is staged inside the projector. */
(function(scope){
  'use strict';
  const pi=Math.PI, turn=2*pi, cos=Math.cos, sin=Math.sin;
  const round=x=>Math.round(x*100)/100;
  const rep=(n,f)=>Array.from({length:n},(_,i)=>f(i)).join('');
  const both=f=>f(-1)+f(1);
  const url=id=>`url(#v-${id})`, gold=url('gold'), lead='#100e24', straw='#ffe0a2';
  const group=(tr,s,o=1)=>`<g transform="${tr}" opacity="${o}">${s}</g>`;
  const at=(x,y,s,o)=>group(`translate(${x} ${y})`,s,o);
  const rot=(a,s)=>group(`rotate(${round(a)})`,s);
  const link=id=>`<use href="#v-${id}"/>`;
  const symbol=(id,s)=>`<g id="v-${id}">${s}</g>`;
  const style=(fill='none',stroke='none',width=1,o=1)=>`fill="${fill}" stroke="${stroke}" stroke-width="${width}" opacity="${o}"`;
  const path=(d,...p)=>`<path d="${d}" ${style(...p)}/>`;
  const line=(d,c,w=1,o)=>path(d,'none',c,w,o);
  const dot=(x,y,r,...p)=>`<circle cx="${x}" cy="${y}" r="${r}" ${style(...p)}/>`;
  const box=(x,y,w,h,...p)=>`<rect x="${x}" y="${y}" width="${w}" height="${h}" ${style(...p)}/>`;
  const orb=(x,y,r,c,o=1)=>dot(x,y,r,url(c),undefined,1,o);
  const gradients=(table,radial=false)=>Object.entries(table).map(([id,s])=>{
    const kind=radial?'radialGradient':'linearGradient';
    const [colors,attr]=Array.isArray(s)?s:[s,''];
    return `<${kind} id="v-${id}" ${attr}>${colors.split(' ').map((stop,i,all)=>{
      const [c,a=1]=stop.split(':');
      return `<stop offset="${round(100*i/(all.length-1))}%" stop-color="#${c}" stop-opacity="${a}"/>`;
    }).join('')}</${kind}>`;
  }).join('');
  const vertical='x1="0" y1="0" x2="0" y2="1"';
  const twinkle=(x,y,r,c=straw,draw=path)=>at(x,y,group(`scale(${r})`,draw('M0 -1Q.018 -.08 .68 0Q.018 .08 0 1Q-.018 .08 -.68 0Q-.018 -.08 0 -1Z',c)));
  const diamond=(draw,x,y,w,h,c,s,width)=>at(x,y,draw(`M0 ${-h}L${w} 0L0 ${h}L${-w} 0Z`,c,s,width));
  function locus(n,f){
    return 'M'+rep(n+1,i=>{const [x,y]=f(i/n);return `${round(x)} ${round(y)} `;});
  }
  // Analytic elliptic jets feed the same adaptive reflected-ray envelope
  // and normal envelope used by ordinary dependent objects in CurveLab.
  function family(a,b,source,kind='caustic'){
    const jet=t=>{
      const v=turn*t,x=cos(v),y=sin(v),s=Math.hypot(a*y,b*x);
      return {P:[a*x,b*y],T:[-a*y/s,b*x/s],k:a*b/s**3,speed:turn*s};
    };
    const {paths}=scope.CurveLabDependent.build(jet,{kind,start:0,end:1,forward:true,reach:5*a,lightX:source,lightY:0});
    return (paths||[]).map(points=>'M'+points.map(([x,y])=>round(x)+' '+round(y)).join(' ')).join('');
  }
  function miniature(t,pen){
    const {path,line,dot,section,orb}=pen;
    const inks=gradients({
      sea:['073d60 1ae0ba 89fff2 087ca6 12387c 31ffec',vertical],
      sun:['a83b1c ff932c fff997 f27b26 802049 ffb833',vertical],
      tailSea:['0c405d 39d7ca 1773bf 7648bc 00cde7',vertical],
      tailSun:['825332 ffc870 e2664d ad324e ff9d51',vertical]
    })+gradients({pearl:['ffffff f4dcff c88bff 754bb4 281c53','cx=".37" cy=".33" r=".69"'],lilac:'faaaff:1 942aff:.4 8700cf:0'},true);
    function wing(left){
      section(left?'Left wing':'Right wing');
      const c=left?'#8affef':'#ffe796', m=left?'#32cedc':'#f38649';
      const upper='M1 0C11 -17 40 -46 96 -47Q95 -25 83 -18Q83 -11 70 -7Q66 0 54 1C39 9 10 5 1 0Z';
      const lower='M4 1C25 -2 48 -8 67 0Q76 7 63 15Q69 23 54 23Q55 32 43 31Q42 36 36 36Q27 47 10 52C20 39 2 24 4 1Z';
      return path(lower,url(left?'tailSea':'tailSun'),c,.95)
        +rep(7,i=>line(`M4 1Q${22+i*6} ${6-i*2} ${[14,31,42,52,61,68,65][i]} ${[48,39,30,22,14,7,1][i]}`,lead,1.15,.85))
        +path('M7 6Q29 19 63 5Q58 19 32 25Q18 34 14 44Q14 29 7 6Z',lead,m,.7,.74)
        +rep(5,i=>dot(19+i*9,28-i*3.9,1.9-i*.17,c))+line('M16 43Q29 20 52 19',c,.94)
        +path(upper,url(left?'sea':'sun'),c,1.05)
        +path('M3 0Q30 -31 91 -45Q86 -29 78 -24Q77 -13 63 -11Q52 0 3 0Z','#101331',c,.86,.75)
        +rep(8,i=>{
          const x=22+8.8*i,y=-5-36*(i/7)**1.85;
          return path(`M4 0Q${round(x*.5)} ${round(y*.8-2)} ${round(x)} ${round(y-2)}Q${round(x-4)} ${round(y+6)} 4 0Z`,i%2?c:m,lead,.5,.92);
        })
        +line('M4 0C31 -31 49 -32 92 -46M14 1Q61 5 78 -18',c,1.1)
        +dot(68,-23,8,lead,c,.8)+dot(68,-23,5,m,c,.6)+dot(68,-23,3,lead)+dot(67,-24,1.45,'#fffbd9')
        +rep(6,i=>dot(29+10*i,2-.55*i*i,1.35,c,lead,.42))
        +line('M5 0Q18 -21 38 -34',c,.6)+twinkle(49,-33,4.7,'#ffffed',path);
    }
    section('Heart');
    const jewel=orb(0,0,22,'lilac')+line('M0 24C-6 14 -5 -3 0 -12C5 -3 6 14 0 24Z',straw,.7)
      +both(s=>group(`scale(${s} 1)`,line('M0 -6Q2 -19 12 -23T16 -20Q10 -17 16 -24Q3 -27 0 -8',straw,.55)+dot(15,-22,1.3,straw)))
      +dot(0,0,7.3,lead,'#ffe7ca',1)+orb(0,0,6,'pearl')+dot(-1.5,-2,1.6,'#ffffff')+twinkle(0,16,5.6,'#ffcafa',path);
    return {glassDefs:inks+symbol('west',wing(true))+symbol('east',wing(false))+symbol('heart',jewel),pose(i){
      const u=(1-cos(pi*i/5))/2, h=u*t.depth;
      return both(s=>group(`scale(${s*(1-h)} ${1+.05*h}) skewX(${-9*h})`,link(s<0?'west':'east')))+link('heart');
    }};
  }
  function architecture(t,mirror,pen){
    const {path,line,dot,section,box:panel,diamond}=pen;
    const N=t.petals;
    const a=90, ratio=mirror?Math.max(.69,Math.min(.94,mirror.ry/mirror.rx)):.76, b=a*ratio;
    section(null);
    const caustics=rep(7,i=>line(family(a,b,a*(t.focus+(i-3)*.035)),i%2?'#7bfff5':'#ffdba2',.87,.77));
    const evolute=line(family(a,b,0,'evolute'),straw,1.5);
    let seed=2178;
    const rnd=()=>((seed=seed*16807%2147483647)/2147483647);
    let defs=gradients({
      gold:'663423 d59553 fff4c6 bd7836 f6ce84 89603b',
      rib:'07091b 263855 455372 15162e 524154 19152c 050719',
      brass:'2c2334 825135 fff5bc c28f56 452737',
      floor:['77466e 403462 101c40 060c1f',vertical],
      heavens:['020916 10234a 34437a 912f57 f4843f fff2b0',vertical],
      dawn:['070e29 052552 02387c 1362a7 4086b0 ac5172 f37b4c fff1ac',vertical],
      azure:['0c3658 2265be 4cdbfa 0c818e 20368c 570f66',vertical],
      iris:['fdcb67 ff7664 bd3f7d 69277a 3248a3 2088bc',vertical],
      pane:['0b1737 143675 2a98bc 7cfbe6 11809c 2746b3 6f41bb',vertical],
      beam:['fff4b7:.42 ffce8c:.07 ffa979:0',vertical],
      shade:['120c29:0 040518:.55 050618',vertical]
    })+gradients({
      ruby:'fff0b5 ff7973 e62645 720831 150920',teal:'ffffe1 6effff 29c1d5 005078 100a2c',
      inner:'252059 221853 0d1337 050d29 070824 101842 195281',
      lamp:'fffdeb:1 ffd36a:.7 ff8747:.27 f43c58:.08 e94579:0',
      mist:'80fffa:.62 28b6fa:.28 6652ff:.1 0048d0:0',
      rose:'fffac7 f49552 9e3156 4c1c55 091132 050818',
      opal:'ffffff:1 b5fffc:.9 26f4ff:.3 3184ff:.1 317fff:0'
    },true);
    function arch(x,y,r,base,top,...colors){
      const h=y-top;
      return at(x,y,path(`M${-r} ${base-y}V0C${-r} ${-h*.5} ${-r*.49} ${-h*.8} 0 ${-h}C${r*.49} ${-h*.8} ${r} ${-h*.5} ${r} 0V${base-y}Z`,...colors));
    }
    const rings=(...rows)=>rows.map(([r,s,w,o])=>dot(0,0,r,'none',s,w,o)).join('');
    const ring=(n,thing)=>rep(n,i=>rot(i*360/n,thing));
    const lace=(r,d,f,k,amp,c,w,o)=>pen.effect(locus(1200,t=>{
      const theta=t*turn, a=theta+amp*sin(theta*k), b=r+d*cos(f*theta);return [b*cos(a),b*sin(a)];
    }),c,w,o);
    const star=d=>path(locus(16,i=>{
      const u=Math.round(i*16),r=u%2?.27:u%4?.68:1;return [d*r*cos(i*turn),d*r*sin(i*turn)];
    })+'Z',straw,'#fa9b4a',.6);
    const sparks=(n,x,y,w,h)=>rep(n,()=>{
      const v=rnd(), xx=round(x+w*rnd()),yy=round(y+h*rnd());
      return v>.967?twinkle(xx,yy,round(10*rnd()+3)):pen.dust(xx,yy,round(.3+v**3*1.35),rnd()>.62?'#6defff':'#ffe6a1','none',1,round(.25+rnd()*.7));
    });
    function medallion(radius){
      return group(`scale(${radius/90})`,dot(0,0,90,url('rose'),gold,4)+ring(12,path('M0 -78Q35 -45 0 -14Q-35 -45 0 -78Z',url('azure'),gold,2.1))
        +rings([80,gold,2],[60,straw,1],[32,gold,2.5])+ring(12,diamond(0,-59,5,12,'#fffaac'))+orb(0,0,29,'ruby')+star(20));
    }
    // Architectural planes: paired tracery windows, enamel shafts and
    // independent miniature rose windows in the spandrels.
    section('Side windows');
    let side=arch(0,418,118,845,89,url('dawn'),gold,3);
    for(let i=0;i<8;i++) side+=arch(0,418,114-i*3,845,98+i*8,'none',i%3===0?gold:'#050c22',i%3===0?1:2.6);
    side+=arch(0,424,89,820,170,url('heavens'),straw,1.5);
    side+=rep(13,i=>arch(0,424,85-i*5.5,820,182+i*10,'none',i%2?'#040a20':'#d9974c',i%2?3:1.2,.7));
    side+=both(s=>{
      const x=46*s;
      return arch(x,595,43,830,454,url('pane'),gold,3)+arch(x,595,37,830,475,url('dawn'),lead,5)
      +rep(7,i=>arch(x,599,33-i*4,825,491+i*16,'none',i%2?'#060d2c':'#ffc35e',i%2?2.8:1))
      +at(x,583,medallion(26))+at(x,691,group('scale(.4 .91)',caustics+evolute))
      +rep(10,i=>diamond(x,621+i*21,30,20,'none',lead,1))+line(`M${x} 615V809`,straw,.9)+twinkle(x,747,24);
    });
    side+=at(0,398,medallion(83))+at(0,262,diamond(0,0,29,71,url('iris'),gold,2)+star(23));
    side+=at(0,398,orb(0,0,82,'lamp',.57)+star(30));
    side+=orb(0,797,148,'lamp')+sparks(128,-92,352,184,464);
    defs+=symbol('chapel',side);
    section('Columns');
    const pillar=panel(-20,0,40,843,url('rib'),lead,2)+rep(5,i=>panel(-17+i*8,0,3,839,i%2?url('brass'):'#07091d'))
      +[387,439,700,797,811].map(y=>at(0,y,panel(-26,0,52,13,url('rib'),gold,1.5)+panel(-22,13,44,4,url('brass')))).join('')
      +at(0,412,diamond(0,0,18,47,lead,gold,2)+orb(0,0,14,'teal')+twinkle(0,0,15));
    defs+=symbol('shaft',pillar);
    section('Vault');
    let back=box(-1300,-225,2600,1500,'#03081b')+box(-782,-12,1564,871,url('heavens'),undefined,0,.39);
    back+=both(s=>group(`scale(${s} 1)`,at(517,0,link('chapel'))+at(754,-30,link('chapel'))+at(644,0,link('shaft'))+at(383,0,link('shaft'))
      +rep(9,i=>line(`M${395+i*3} 416Q390 79 ${712+i*9} -17`,i%3===1?gold:'#070d20',i%3===1?1.8:3.2))
      +rep(10,i=>line(`M${650+i*4} 416Q645 124 ${330+i*13} -25`,i%3===2?gold:'#08091d',i%3===2?1:3.5))
      +at(518,65,group('scale(1 .82)',medallion(39)))));
    section('Nave');
    back+=arch(0,427,370,846,-5,url('dawn'),gold,3);
    back+=rep(9,i=>arch(0,427,367-i*3,846,2+i*6,'none',i%3===0?gold:lead,i%3===0?1.75:3));
    back+=rep(15,i=>{
      const x=(i-7)*44,y=679-Math.abs(x)*.68;
      return arch(x,y,22,838,y-98,url('dawn'),lead,3)+arch(x,y,17,834,y-73,'none',gold,1.3)+line(`M${x} ${y-33}V829`,straw,1)+orb(x,795-Math.abs(x)*.24,49,'lamp',.6);
    });
    back+=orb(0,757,372,'lamp',.85)+orb(0,428,542,'mist',.5);
    back+=both(s=>group(`scale(${s} 1)`,rep(14,i=>{
      const x=147+i*14,y=657-i*8;
      return path(`M${x} ${y}L${x+8} ${y-42}L${x*2.7} 929L${x*2.4} 913Z`,url('beam'),'none',1,i%4===0?.85:.34);
    })+at(286,665,medallion(35))+orb(286,665,58,'lamp')));
    back+=sparks(550,-670,12,1340,823);
    // Rose: linked radial instances of a single vaulted light, each with
    // a small rose and a web of genuine reflected-ray caustics.
    const cy=426;
    const pane=(alt)=>{
      section(alt?'Rose · amber':'Rose · azure');
      let p=path('M0 -318Q81 -280 0 -210Q-81 -280 0 -318Z',alt?url('iris'):url('pane'),lead,5);
      p+=path('M0 -314Q75 -278 0 -214Q-75 -278 0 -314Z','none',gold,2);
      p+=both(s=>group(`scale(${s} 1)`,path('M8 -219C60 -262 43 -292 31 -301Q67 -299 70 -264Q54 -238 8 -219Z',alt?url('azure'):url('iris'),gold,1.4)
        +line('M22 -227Q75 -275 40 -297M36 -237Q74 -270 49 -296',lead,2)+diamond(51,-269,5,13,'#fff6a8',straw,.7)));
      p+=at(0,-259,group('scale(.49 .73) rotate(90)',caustics+evolute));
      p+=line('M0 -309V-216',straw,.8)+at(0,-287,medallion(19))+orb(0,-286,19,alt?'lamp':'opal',.8);
      p+=diamond(0,-236,8,17,alt?url('teal'):url('ruby'),straw,1.5)+twinkle(0,-237,11);
      return group(`scale(${round(12/N)} 1)`,p);
    };
    defs+=symbol('paneA',pane(false))+symbol('paneB',pane(true));
    section('Tracery');
    const brace=path('M0 -225L-19 -271L0 -304L19 -271Z',lead,gold,2.5)+diamond(0,-273,11,26,url('azure'),straw,1.5)
      +orb(0,-273,12,'teal')+twinkle(0,-273,14)+line('M0 -325V-292',straw,1.2)+orb(0,-310,8,'ruby');
    section('Rose · rings');
    let rose=dot(0,0,342,lead,gold,3)+rings([337,'#46405d',5],[332,gold,5],[320,gold,2],[314,'#875385',2]);
    rose+=lace(325,4,N*4,N*4,.014,'#ffd680',1.3,.96)+lace(325,4,N*4,N*4,-.014,'#ffd680',.8,.7);
    defs+='<clipPath id="v-irisLimit"><circle r="319"/></clipPath>';
    rose+='<g clip-path="url(#v-irisLimit)">'+rep(N,i=>rot(i*360/N,link(i%2?'paneB':'paneA')))+'</g>'+ring(N,rot(180/N,group(`scale(${round(12/N)} 1)`,brace)));
    rose+=ring(2*N,orb(0,-325,5,'teal')+twinkle(0,-325,8));
    rose+=dot(0,0,219,url('inner'),gold,4)+rings([211,gold,1.5],[193,'#73dcef',.64,.55],[179,'#536ec3',.9]);
    rose+=lace(204,6,36,36,.036,'#ffcf83',1.16,.9)+lace(204,6,36,36,-.036,'#84e5ff',1.15,.85);
    rose+=ring(72,diamond(0,-216,3,5,'#fff0c1'))+ring(N,orb(0,-208,10,'ruby')+twinkle(0,-208,11));
    rose+=rep(14,i=>lace(151+i*.8,14,12,12,.02+i*.006,i%2?'#227bf7':'#bd71ff',.6,.38));
    rose+=ring(12,diamond(0,-179,5,15,lead,gold,1.4)+twinkle(0,-179,9));
    rose+=sparks(175,-129,-129,258,258)+orb(-105,-17,130,'mist',.58)+orb(110,-14,128,'lamp',.43);
    rose+=at(0,-146,medallion(25))+at(0,-146,orb(0,0,47,'lamp')+star(17));
    rose+=both(s=>group(`scale(${s} 1)`,line('M10 128Q83 128 137 69M39 135Q92 126 130 90',gold,1)+twinkle(123,97,9)));
    back+=at(0,cy,rose);
    back+=ringGlints();
    function ringGlints(){return at(0,cy,ring(6,orb(0,-325,54,'lamp',.6)+twinkle(0,-325,34))+ring(6,rot(30,orb(0,-325,41,'opal',.6)+twinkle(0,-325,17))));}
    back+=at(0,55,orb(0,0,61,'lamp')+star(34));
    back+=at(0,777,orb(0,0,114,'lamp')+star(34));
    // Marble terrace and perspective inlay. Reflections are short broken
    // chords rather than a raster effect or an inverted copy of the scene.
    section('Steps');
    back+=box(-1100,839,2200,380,url('floor'));
    back+=rep(26,i=>line(`M${(i-13)*26} 840L${(i-13)*170} 1040`,i%2?'#c08c77':'#101536',1.8,.7));
    back+=rep(7,i=>line(`M-900 ${843+i*i*4.2}H900`,'#dfaf85',1.2,.46));
    back+=rep(6,i=>panel(-268-i*24,813+i*9,536+i*48,9,i%2?'#18132b':'#120e24',gold,1.1));
    section(null);
    back+=group('scale(1 .32)',orb(0,2710,282,'lamp',.9));
    back+=rep(650,()=>{
      const x=(rnd()-.5)*1400,y=867+rnd()**2*154;
      return line(`M${round(x)} ${round(y)}h${round(rnd()*53)}`,Math.abs(x)<110||Math.abs(Math.abs(x)-510)<86?'#ffc178':'#70ddff',round(rnd()*2.2),round(rnd()*.57));
    });
    back+=box(-1300,875,2600,158,url('shade'));
    back+=box(-1300,1032,2600,245,'#050618');
    return {defs,back,screen:`translate(0 ${cy}) scale(1.91)`};
  }
  // Geometry authored once. Repeating a piece of glass repeats its live master.
  // Particles, illumination and analytic envelopes are procedural effects.
  scope.CurveLabVespers=(t,mirror,bind)=>{
    let group=null;
    function draw(d,...paint){
      return group&&bind ? bind(group,d,style(...paint)) : path(d,...paint);
    }
    function circle(x,y,r,...paint){
      if(!group||!bind)return dot(x,y,r,...paint);
      const k=r*.5522847498307936;
      return draw(`M${x+r} ${y} C${x+r} ${y+k} ${x+k} ${y+r} ${x} ${y+r} ${x-k} ${y+r} ${x-r} ${y+k} ${x-r} ${y} ${x-r} ${y-k} ${x-k} ${y-r} ${x} ${y-r} ${x+k} ${y-r} ${x+r} ${y-k} ${x+r} ${y}Z`,...paint);
    }
    const pen={section:name=>{group=name;},path:draw,dot:circle,effect:line,dust:dot,
      diamond:(...args)=>diamond(draw,...args),
      orb:(x,y,r,c,o=1)=>circle(x,y,r,url(c),undefined,1,o),
      line:(d,c,w=1,o)=>draw(d,'none',c,w,o),
      box:(x,y,w,h,...p)=>group&&bind?draw(`M${x} ${y}H${x+w}V${y+h}H${x}Z`,...p):box(x,y,w,h,...p)};
    const glass=miniature(t,pen);
    return {...architecture(t,mirror,pen),...glass};
  };
})(globalThis);
