/* A source supplies P, unit T, signed curvature and speed over t in [0,1]. */
(function (root) {
  'use strict';
  const add = (a, b, d) => [a[0] + d*b[0], a[1] + d*b[1]];
  const turn = ([x, y], a) => [x*Math.cos(a) - y*Math.sin(a), x*Math.sin(a) + y*Math.cos(a)];
  const valid = j => j && j.speed > 1e-10 && [...j.P, ...j.T, j.speed, j.k].every(Number.isFinite);
  const steps = 64, maxDepth = 5;

  const dot = (a,b) => a[0]*b[0]+a[1]*b[1];
  const cross = (a,b) => a[0]*b[1]-a[1]*b[0];
  const perp = ([x,y]) => [-y,x];
  const delta = (a,b) => add(a,b,-1);
  const norm = a => Math.hypot(...a);

  // Envelope of the normals or of the reflected rays. Split at poles;
  // no straight chord is drawn across an undefined or out-of-range part.
  function envelope(jet, spec){
    const {start, end, reach, kind} = spec;
    if (!(reach > 0) || !Number.isFinite(reach)) return {note:'Invalid reach.'};
    function sample(t){
      const j = jet(t);
      if (!valid(j)) return null;
      const {P,T,k} = j, N = perp(T);
      let ray = N, det = k, numerator = 1;
      if (kind === 'caustic'){
        const v = delta(P, [spec.lightX, spec.lightY]), r = norm(v);
        if (!(r > 1e-8)) return null;
        const I = v.map(x => x/r);
        const Is = add(T, I, -dot(T,I)).map(x => x/r);
        const Ns = T.map(x => -k*x);
        const a = dot(I,N), as = dot(Is,N) + dot(I,Ns);
        ray = add(I,N,-2*a);
        const Rs = add(add(Is,N,-2*as),Ns,-2*a);
        det = cross(ray,Rs);
        numerator = cross(T,ray);
      }
      if (Math.abs(det)*reach < 1e-9) return null;
      const d = numerator/det;
      if (!Number.isFinite(d) || Math.abs(d) > reach || (spec.forward && d < 0)) return null;
      const p = add(P,ray,d);
      return p.every(Number.isFinite) ? {p, branch:Math.sign(det)} : null;
    }
    const paths = [];
    let run = [], branch = 0, trimmed = false;
    function flush(){ if (run.length > 1) paths.push(run); run = []; }
    function append(q){
      if (!q || q.branch !== branch){
        if (!q || run.length) trimmed = true;
        flush(); branch = q?.branch || 0;
      }
      if (q) run.push(q.p);
    }
    function trace(a,A,b,B,depth){
      const m = (a+b)/2, M = sample(m);
      const same = A?.branch === M?.branch && M?.branch === B?.branch;
      const bend = A && M && B ? norm(delta(M.p,add(A.p,delta(B.p,A.p),.5))) : 0;
      if ((!same || bend > .22) && depth < 5){
        trace(a,A,m,M,depth+1); trace(m,M,b,B,depth+1);
      } else {
        if (!same) append(M);
        append(B);
      }
    }
    let a = start, A = sample(a);
    append(A);
    for (let i=1;i<=128;i++){
      const b = i === 128 ? end : start + (end-start)*i/128, B = sample(b);
      trace(a,A,b,B,0); a = b; A = B;
    }
    flush();
    return { paths, note: !paths.length ? 'No regular envelope within reach on this interval.' :
      trimmed ? 'Undefined or out-of-range parts of the envelope are omitted.' : '' };
  }

  function build(jet, spec){
    const { start, end, kind } = spec;
    if (!(start >= 0 && end <= 1 && end > start)) return {note:'Invalid curve parameters.'};
    if (kind === 'evolute' || kind === 'caustic') return envelope(jet,spec);
    const roll = kind === 'roll', involute = kind === 'involute';
    const d = roll ? spec.radius * spec.side : involute ? spec.stringLength : spec.distance;
    const radius = Math.abs(d), side = Math.sign(d);
    if (!Number.isFinite(d) || (roll && !radius))
      return { note: 'Invalid curve parameters.' };
    const points = [], source = [];
    let s = 0, folded = false;
    const widthAt = t => roll || involute || !spec.taper ? d : d * Math.sin(Math.PI * (t - start) / (end - start)) ** 2;
    function capture(t, j){
      const n = [-j.T[1], j.T[0]];
      const w = widthAt(t);
      let p = add(j.P, n, w);
      if (roll){
        // In the tangent frame the radial vector turns through -side*s/r.
        // The frame itself turns with the shore: contact velocity is zero.
        p = add(p, turn(n, spec.phase * Math.PI / 180 - side*s/radius), -d);
      }
      if (involute) p = add(j.P,j.T,d-s);
      if (!p.every(Number.isFinite)) throw new Error('Undefined point on the dependent curve.');
      points.push(p);
      if (!roll && spec.fill) source.push(j.P);
    }
    function check(t, j){
      if (!valid(j)) throw new Error('Source is not regular on this interval. Try trimming it.');
      if (!involute && 1 - widthAt(t)*j.k <= 1e-8){
        if (roll) throw new Error('The rolling circle is too large on this side. Change radius, side or trim.');
        folded = true;
      }
    }
    function segment(a, A, b, B, depth){
      const m = (a+b)/2, M = jet(m), h = b-a;
      check(m, M); check(b, B);
      const ds = h*(A.speed + 4*M.speed + B.speed)/6;
      const turning = h * Math.max(...[A,M,B].map(j => Math.abs(j.k*j.speed)));
      const bend = Math.hypot(M.P[0]-(A.P[0]*0.5+B.P[0]*0.5), M.P[1]-(A.P[1]*0.5+B.P[1]*0.5));
      const curveError = involute && (Math.abs(d-s)+ds)*turning**2/8 > .22;
      const split = turning > .12 || curveError || (roll && ds/radius > .18) || bend > .3 ||
        Math.abs(ds - h*(A.speed+B.speed)/2) > 0.0005 + ds*0.0005;
      if (split){
        if (depth >= maxDepth) throw new Error(roll ? 'Curve changes too quickly to sample. Increase radius or shorten the interval.'
          : 'Curve changes too quickly to sample. Shorten the interval.');
        segment(a, A, m, M, depth+1);
        segment(m, M, b, B, depth+1);
      } else {
        s += ds;
        capture(b, B);
      }
    }
    try {
      let t = start, j = jet(t);
      check(t, j); capture(t, j);
      for (let i=1; i<=steps; i++){
        const next = i === steps ? end : start + (end-start)*i/steps;
        const J = jet(next);
        segment(t, j, next, J, 0);
        t = next; j = J;
      }
      const note = folded ? 'The normal projection folds on part of this offset (1 − dκ ≤ 0).' : '';
      return { points, source, note };
    } catch (e){
      return { note: e.message };
    }
  }
  root.CurveLabDependent = { build };
})(globalThis);
