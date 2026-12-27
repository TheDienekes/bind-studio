// The Turtle Beach VelocityOne Flightstick, built from code (no model file).
// 1 unit = 100 pixels of the overhead photo it was measured from. x right, y up, z towards the player.
// Every part carries the name of the control it belongs to in userData.spot.
import * as THREE from 'three';
import { RoundedBoxGeometry } from 'three/examples/jsm/geometries/RoundedBoxGeometry.js';
const V = (x, y, z) => new THREE.Vector3(x, y, z);
let spot = null;
export const arms = {};
const std = (c, r = 0.6, m = 0, o = {}) => new THREE.MeshStandardMaterial({ color: c, roughness: r, metalness: m, ...o });
const inky = (c, r, k, e) => new THREE.MeshPhysicalMaterial({ color: c, roughness: r, specularIntensity: k, envMapIntensity: e });
const M = {
  shell: std('#17141a', 0.55),
  plate: std('#353238', 0.66, 0.1),
  grip: std('#1b191d', 0.62),
  gloss: inky('#0b0a0d', 0.35, 0.22, 0.6),
  panel: inky('#221f26', 0.6, 0.35, 0.5),
  silver: std('#c9c6cd', 0.28, 0.85),
  mesh: std('#a5a2aa', 0.5, 0.55),
  dark: std('#060507', 0.35),
  cap: std('#29262c', 0.7),
  hat: std('#2a272e', 0.35, 0.1, { envMapIntensity: 0.8 }),
};
export const stick = new THREE.Group(),
  head = new THREE.Group();
stick.add(head);
const add = (g, m, p = stick, x = 0, y = 0, z = 0) => {
  const o = new THREE.Mesh(g, m);
  o.position.set(x, y, z);
  o.castShadow = o.receiveShadow = true;
  o.userData.spot = spot;
  p.add(o);
  return o;
};
const PINK = new THREE.Color('#ff4fc0'),
  ORG = new THREE.Color('#ff6f3f');
// colours a glowing mesh pink on the left, orange on the right, like the real lighting
function glow(g, w) {
  const p = g.attributes.position,
    c = [];
  for (let i = 0; i < p.count; i++) {
    const k = PINK.clone().lerp(ORG, THREE.MathUtils.clamp(p.getX(i) / w + 0.5, 0, 1));
    c.push(k.r * 1.25, k.g * 1.25, k.b * 1.25);
  }
  g.setAttribute('color', new THREE.Float32BufferAttribute(c, 3));
  return new THREE.MeshBasicMaterial({ vertexColors: true, toneMapped: false });
}
function tex(w, h, f) {
  const c = document.createElement('canvas');
  c.width = w;
  c.height = h;
  f(c.getContext('2d'), w, h);
  const t = new THREE.CanvasTexture(c);
  t.colorSpace = THREE.SRGBColorSpace;
  t.anisotropy = 8;
  return t;
}
const F = '"Saira Semi Condensed","Arial Narrow",sans-serif';
const decal = (t, w, h, p) => {
  const o = new THREE.Mesh(
    new THREE.PlaneGeometry(w, h),
    new THREE.MeshBasicMaterial({ map: t, transparent: true, polygonOffset: true, polygonOffsetFactor: -2, toneMapped: false }),
  );
  o.userData.skip = 1;
  p.add(o);
  return o;
};
const flat = (shape, d, b, m) => {
  const g = new THREE.ExtrudeGeometry(shape, { depth: d, bevelEnabled: true, bevelThickness: b, bevelSize: b, bevelSegments: 5, curveSegments: 16 });
  g.rotateX(Math.PI / 2);
  return add(g, m);
};

export function build() {
  // base shell: waisted sides and a front lip that bulges around the Xbox button
  const s = new THREE.Shape(),
    P = [
      [-6.2, -4.6],
      [6.2, -4.6],
    ];
  s.moveTo(-6.1, -4.6);
  s.lineTo(6.1, -4.6);
  s.quadraticCurveTo(6.85, -4.6, 6.85, -3.9);
  s.lineTo(6.85, -3.4);
  s.quadraticCurveTo(6.6, -3.2, 6.6, -2.8);
  s.lineTo(6.6, 3);
  s.quadraticCurveTo(6.6, 3.4, 6.85, 3.6);
  s.lineTo(6.85, 3.9);
  s.quadraticCurveTo(6.85, 4.6, 6.1, 4.6);
  s.lineTo(3.7, 4.6);
  s.bezierCurveTo(2.7, 4.6, 2.6, 5.2, 1.8, 5.2);
  s.lineTo(-1.8, 5.2);
  s.bezierCurveTo(-2.6, 5.2, -2.7, 4.6, -3.7, 4.6);
  s.lineTo(-6.1, 4.6);
  s.quadraticCurveTo(-6.85, 4.6, -6.85, 3.9);
  s.lineTo(-6.85, 3.6);
  s.quadraticCurveTo(-6.6, 3.4, -6.6, 3);
  s.lineTo(-6.6, -2.8);
  s.quadraticCurveTo(-6.6, -3.2, -6.85, -3.4);
  s.lineTo(-6.85, -3.9);
  s.quadraticCurveTo(-6.85, -4.6, -6.1, -4.6);
  flat(s, 1.2, 0.3, M.shell).position.y = -0.36;
  const r = new THREE.Shape(),
    w = 6.2,
    a = -4.25,
    b = 4.05,
    q = 0.7;
  r.moveTo(-w + q, a);
  r.lineTo(w - q, a);
  r.quadraticCurveTo(w, a, w, a + q);
  r.lineTo(w, b - q);
  r.quadraticCurveTo(w, b, w - q, b);
  r.lineTo(-w + q, b);
  r.quadraticCurveTo(-w, b, -w, b - q);
  r.lineTo(-w, a + q);
  r.quadraticCurveTo(-w, a, -w + q, a);
  flat(r, 0.2, 0.08, M.plate).position.y = -0.08;
  // everything printed on the top plate
  const S = 140,
    t = tex(12.4 * S, 8.3 * S, (c, W, H) => {
      const X = (u) => (u + 6.2) * S,
        Y = (z) => (z + 4.25) * S;
      c.fillStyle = '#ece8ef';
      c.strokeStyle = '#ece8ef';
      c.lineWidth = 4;
      const T = (s, x, y, z, al = 'center', col = '#ece8ef', wt = 600) => {
        c.font = `${wt} ${z * S}px ${F}`;
        c.textAlign = al;
        c.fillStyle = col;
        c.fillText(s, X(x), Y(y));
      };
      for (const q of [-1, 1]) {
        const n = q < 0 ? ['B9', 'B10', 'L1'] : ['B11', 'B12', 'L2'],
          al = q < 0 ? 'left' : 'right',
          tx = q * 3.62,
          sx = q * 4.02;
        T(n[0], q * 5.27, -3.92, 0.26);
        T(n[1], q * 5.27, -0.42, 0.26);
        for (let i = 0; i < 11; i++) {
          c.beginPath();
          c.moveTo(X(sx), Y(-3.2 + i * 0.19));
          c.lineTo(X(sx - q * (i % 5 ? 0.13 : 0.24)), Y(-3.2 + i * 0.19));
          c.stroke();
        }
        c.strokeStyle = '#ff8a3d';
        c.strokeRect(X(q < 0 ? sx - 0.1 : sx - 0.24), Y(-3.65), 0.34 * S, 0.24 * S);
        c.strokeRect(X(q < 0 ? sx - 0.1 : sx - 0.24), Y(-1.05), 0.34 * S, 0.24 * S);
        c.strokeStyle = '#ece8ef';
        T('TOGA', tx, -3.5, 0.22, al, '#ff8a3d');
        T('FLX MCT', tx, -3.13, 0.2, al);
        T('CL', tx, -2.75, 0.2, al);
        T(n[2], tx, -2.18, 0.2, al);
        T('FULL', tx, -0.95, 0.22, al);
        T('REV', tx, -0.73, 0.22, al, '#ff8a3d');
      }
      T('VELOCITYONE', -0.05, 3.85, 0.36, 'right', '#ece8ef', 700);
      T('FLIGHTSTICK', 0.05, 3.85, 0.36, 'left', '#ece8ef', 400);
    });
  const d = decal(t, 12.4, 8.3, stick);
  d.rotation.x = -Math.PI / 2;
  d.position.set(0, 0.012, -0.1);
  // ring, light and gimbal dish
  const lathe = (p, m) =>
    add(
      new THREE.LatheGeometry(
        p.map((v) => new THREE.Vector2(...v)),
        72,
      ),
      m,
      stick,
      0,
      0,
      -0.15,
    );
  lathe(
    [
      [3.45, 0],
      [3.4, 0.14],
      [3.25, 0.2],
      [3.12, 0.2],
    ],
    M.dark,
  );
  lathe(
    [
      [3.15, 0.2],
      [3.1, 0.25],
      [2.3, 0.25],
      [2.24, 0.16],
    ],
    M.mesh,
  );
  lathe(
    [
      [2.28, 0.18],
      [2.1, 0.1],
      [1.9, 0.12],
      [1.6, -0.05],
      [1.35, 0.1],
      [1.1, 0.55],
      [0.95, 0.75],
      [0, 0.75],
    ],
    M.dark,
  );
  const tg = new THREE.TorusGeometry(2.14, 0.085, 12, 90);
  tg.rotateX(Math.PI / 2);
  add(tg, glow(tg, 4.4), stick, 0, 0.17, -0.15).castShadow = false;
  // Xbox button and the three small ones, on the front lip
  const xb = add(new THREE.CylinderGeometry(0.33, 0.35, 0.14, 40), std('#f3f1f5', 0.3), stick, 0, -0.02, 4.62);
  const xt = decal(
    tex(128, 128, (c) => {
      c.strokeStyle = '#17131a';
      c.lineWidth = 15;
      c.beginPath();
      c.moveTo(26, 22);
      c.quadraticCurveTo(72, 48, 100, 112);
      c.moveTo(102, 22);
      c.quadraticCurveTo(56, 48, 28, 112);
      c.stroke();
    }),
    0.56,
    0.56,
    xb,
  );
  xt.rotation.x = -Math.PI / 2;
  xt.position.y = 0.074;
  for (const [x, z] of [
    [-0.75, 4.85],
    [0.75, 4.85],
    [0, 5.17],
  ])
    add(new THREE.CylinderGeometry(0.17, 0.18, 0.12, 24), M.gloss, stick, x, -0.03, z);
  // levers
  for (const q of [-1, 1]) {
    spot = q < 0 ? 'll' : 'rl';
    const x = q * 5.12,
      h = new THREE.CylinderGeometry(1.75, 1.75, 1.15, 60, 1);
    h.rotateZ(Math.PI / 2);
    add(h, M.shell, stick, x, -1.05, -2.2);
    const sl = new THREE.CylinderGeometry(1.77, 1.77, 0.24, 60, 1);
    sl.rotateZ(Math.PI / 2);
    add(sl, M.dark, stick, x + q * 0.12, -1.05, -2.2);
    const arm = new THREE.Group();
    arm.position.set(x + q * 0.12, -1.05, -2.2);
    arm.rotation.x = 0.06;
    stick.add(arm);
    arms[spot] = arm;
    add(new RoundedBoxGeometry(0.2, 1.4, 0.5, 3, 0.06), M.dark, arm, 0, 2.1, 0);
    const cp = add(new RoundedBoxGeometry(q < 0 ? 2.1 : 1.7, 0.5, 1.25, 5, 0.18), M.cap, arm, q * (q < 0 ? 0.75 : 0.35), 2.85, 0);
    cp.rotation.z = -q * 0.1;
  }
  spot = null;
  // keys
  const kc = ['#8be58b', '#ff6b6b', '#63c8ff', '#ffe06b'];
  for (const q of [-1, 1])
    'ABXY'.split('').forEach((L, i) => {
      spot = (q < 0 ? 'l' : 'r') + i;
      const x = q * 5.31,
        z = 0.15 + i * 1.04;
      const kb = new RoundedBoxGeometry(1.2, 0.34, 0.9, 4, 0.12);
      add(kb, new THREE.MeshBasicMaterial({ color: q < 0 ? '#ff9bd6' : '#ffa7a0', toneMapped: false }), stick, x, 0.12, z);
      add(new RoundedBoxGeometry(1.02, 0.1, 0.72, 3, 0.05), M.gloss, stick, x, 0.29, z);
      const o = decal(
        tex(200, 140, (c) => {
          c.textAlign = q < 0 ? 'center' : 'left';
          c.fillStyle = q < 0 ? kc[i] : '#a8a0ad';
          c.font = `700 ${q < 0 ? 84 : 54}px ${F}`;
          c.fillText(L, q < 0 ? 74 : 22, q < 0 ? 84 : 58);
          c.textAlign = 'right';
          c.fillStyle = '#ffe6f3';
          c.font = `700 50px ${F}`;
          c.fillText('B' + (i + (q < 0 ? 1 : 5)), 186, 122);
        }),
        1,
        0.7,
        stick,
      );
      o.rotation.x = -Math.PI / 2;
      o.position.set(x, 0.345, z);
    });
  spot = 'ax';
  // grip and head: one loft through side-profile slices [front x,y, rear x,y, half width, squareness] read off the side photo
  const K = 51,
    pz = (x) => (x - 209) / K,
    py = (y) => (592 - y) / K;
  const SL = [
    [258, 592, 160, 592, 0.98, 2.4],
    [255, 550, 156, 550, 1.05, 2.4],
    [250, 500, 152, 500, 1.08, 2.4],
    [243, 404, 136, 404, 1.1, 2.4],
    [238, 345, 128, 345, 1.1, 2.4],
    [233, 270, 126, 275, 1.14, 2.5],
    [234, 225, 122, 240, 1.2, 2.8],
    [235, 206, 119, 215, 1.26, 3.4],
    [218, 174, 112, 192, 1.42, 4],
    [198, 135, 76, 178, 1.6, 4.5],
    [179, 98, 54, 160, 1.7, 5],
    [160, 62, 47, 128, 1.74, 5],
    [128, 51, 47, 98, 1.72, 5],
    [96, 45, 52, 74, 1.6, 4.5],
    [82, 46, 58, 62, 1.42, 4],
  ];
  function loft(sl, m, n = 56) {
    const v = [],
      ix = [];
    sl.forEach(([fx, fy, rx, ry, hw, e]) => {
      for (let j = 0; j < n; j++) {
        const t = (j / n) * Math.PI * 2,
          c = Math.cos(t),
          s = Math.sin(t),
          k = 2 / e,
          cx = Math.sign(c) * Math.abs(c) ** k,
          sx = (Math.sign(s) * Math.abs(s) ** k + 1) / 2;
        v.push(cx * hw, py(ry) + (py(fy) - py(ry)) * sx, pz(rx) + (pz(fx) - pz(rx)) * sx);
      }
    });
    for (let i = 0; i < sl.length - 1; i++)
      for (let j = 0; j < n; j++) {
        const a = i * n + j,
          b = i * n + ((j + 1) % n),
          c = a + n,
          d = b + n;
        ix.push(a, c, b, b, c, d);
      }
    const l = sl[sl.length - 1],
      k = v.length / 3;
    v.push(0, (py(l[1]) + py(l[3])) / 2 + 0.04, (pz(l[0]) + pz(l[2])) / 2);
    const o = (sl.length - 1) * n;
    for (let j = 0; j < n; j++) ix.push(o + j, k, o + ((j + 1) % n));
    const g = new THREE.BufferGeometry();
    g.setAttribute('position', new THREE.Float32BufferAttribute(v, 3));
    g.setIndex(ix);
    g.computeVertexNormals();
    const o2 = add(g, m, head);
    m.side = THREE.DoubleSide;
    return o2;
  }
  // smooth the slices so the silhouette has no facets
  const cr = (a, b, c, d, t) => 0.5 * (2 * b + (c - a) * t + (2 * a - 5 * b + 4 * c - d) * t * t + (3 * b - a - 3 * c + d) * t * t * t),
    fine = [];
  for (let i = 0; i < SL.length - 1; i++)
    for (let k = 0; k < 6; k++)
      fine.push(SL[i].map((_, j) => cr(SL[Math.max(0, i - 1)][j], SL[i][j], SL[i + 1][j], SL[Math.min(SL.length - 1, i + 2)][j], k / 6)));
  fine.push(SL[SL.length - 1]);
  loft(fine, M.grip);
  loft(
    fine.slice(18, 25).map((s) => {
      const w = [...s];
      w[0] += 2;
      w[2] -= 2;
      w[4] += 0.035;
      return w;
    }),
    M.silver,
  );
  // face: s runs up the button face, bends, then runs back along the screen
  const A = [236, 207],
    B = [160, 60],
    C = [92, 42],
    pt = (p) => V(0, py(p[1]), pz(p[0])),
    a3 = pt(A),
    b3 = pt(B),
    c3 = pt(C),
    L1 = a3.distanceTo(b3),
    L2 = b3.distanceTo(c3);
  const at = (s) => (s <= L1 ? a3.clone().lerp(b3, s / L1) : b3.clone().lerp(c3, (s - L1) / L2)),
    N1 = V(0, b3.z - a3.z, 0)
      .set(0, -(b3.z - a3.z), b3.y - a3.y)
      .normalize(),
    N2 = V(0, -(c3.z - b3.z), c3.y - b3.y).normalize();
  const nrm = (s) => {
    const k = THREE.MathUtils.smoothstep(s, L1 - 0.35, L1 + 0.35);
    return N1.clone().lerp(N2, k).normalize();
  };
  const hw = (s) => {
    const t = s / (L1 + L2);
    return s < 0.35
      ? 1.0 + 0.2 * Math.sqrt(s / 0.35)
      : t < 0.62
        ? 1.2 + 0.5 * Math.sin((((t - 0.07) / 0.55) * Math.PI) / 2)
        : t > 0.9
          ? 1.7 - 0.35 * ((t - 0.9) / 0.1) ** 2
          : 1.7;
  };
  const n = 48,
    v = [],
    ix = [];
  for (let i = 0; i <= n; i++) {
    const s = (i / n) * (L1 + L2),
      p = at(s),
      q = nrm(s);
    for (const [k, o] of [
      [-1, -0.12],
      [-1, 0.05],
      [1, 0.05],
      [1, -0.12],
    ]) {
      const e = p.clone().addScaledVector(q, o);
      v.push(k * hw(s), e.y, e.z);
    }
  }
  for (let i = 0; i < n; i++)
    for (let j = 0; j < 3; j++) {
      const a = i * 4 + j;
      ix.push(a, a + 1, a + 4, a + 1, a + 5, a + 4);
    }
  ix.push(0, 1, 2, 0, 2, 3);
  const e = n * 4;
  ix.push(e, e + 2, e + 1, e, e + 3, e + 2);
  let fg = new THREE.BufferGeometry();
  fg.setAttribute('position', new THREE.Float32BufferAttribute(v, 3));
  fg.setIndex(ix);
  fg = fg.toNonIndexed();
  fg.computeVertexNormals();
  const gm = M.gloss.clone();
  gm.side = THREE.DoubleSide;
  add(fg, gm, head);
  const rim = [];
  for (let i = 0; i <= 30; i++) {
    const s = (i / 30) * (L1 + L2),
      p = at(s).addScaledVector(nrm(s), -0.03);
    rim.push(V(-hw(s) - 0.02, p.y, p.z));
  }
  for (let i = 30; i >= 0; i--) {
    const s = (i / 30) * (L1 + L2),
      p = at(s).addScaledVector(nrm(s), -0.03);
    rim.push(V(hw(s) + 0.02, p.y, p.z));
  }
  const rg = new THREE.TubeGeometry(new THREE.CatmullRomCurve3(rim, true, 'centripetal'), 260, 0.055, 8, true);
  add(rg, glow(rg, 3.4), head).castShadow = false;
  // parts on the button face live in a frame: x right, y up the face, z out of it
  const f = new THREE.Group();
  f.position.copy(a3);
  f.quaternion.setFromRotationMatrix(new THREE.Matrix4().makeBasis(V(1, 0, 0), b3.clone().sub(a3).normalize(), N1));
  f.translateZ(0.05);
  head.add(f);
  const ex = (sh, d, m, b = 0.03) =>
    add(new THREE.ExtrudeGeometry(sh, { depth: d, bevelEnabled: true, bevelThickness: b, bevelSize: b, bevelSegments: 3, curveSegments: 14 }), m, f);
  const txt = (s, w, h, x, y, z, sz = 0.3, p = f) => {
    const o = decal(
      tex(256, Math.round((256 * h) / w), (c, W, H) => {
        c.fillStyle = '#f4f0f6';
        c.textAlign = 'center';
        c.textBaseline = 'middle';
        c.font = `700 ${(sz / w) * 256}px ${F}`;
        c.fillText(s, W / 2, H / 2);
      }),
      w,
      h,
      p,
    );
    o.position.set(x, y, z);
    return o;
  };
  for (const q of [-1, 1]) {
    spot = q < 0 ? 'b16' : 'b17';
    const sh = new THREE.Shape();
    sh.moveTo(q * 0.42, 0.14);
    sh.lineTo(q * 0.42, 1.62);
    sh.lineTo(q * (hw(1.62) - 0.1), 1.62);
    sh.quadraticCurveTo(q * (hw(0.9) - 0.1), 0.7, q * 0.78, 0.18);
    sh.closePath();
    ex(sh, 0.05, M.panel);
    txt(q < 0 ? 'B16' : 'B17', 0.7, 0.36, q * 0.82, 1.12, 0.09);
  }
  spot = 'ax';
  add(new RoundedBoxGeometry(0.72, 0.62, 0.12, 3, 0.04), M.panel, f, 0, 1.33, 0.04);
  decal(
    tex(128, 128, (c) => {
      c.strokeStyle = '#ff5130';
      c.lineWidth = 11;
      c.beginPath();
      c.arc(64, 64, 34, 0, 7);
      for (const [a, b] of [
        [0, 1],
        [1, 0],
        [0, -1],
        [-1, 0],
      ]) {
        c.moveTo(64 + a * 22, 64 + b * 22);
        c.lineTo(64 + a * 58, 64 + b * 58);
      }
      c.stroke();
    }),
    0.4,
    0.4,
    f,
  ).position.set(0, 1.33, 0.105);
  const wg = (r, w, m, x = 0) => {
    const g = new THREE.CylinderGeometry(r, r, w, 48);
    g.rotateZ(Math.PI / 2);
    return add(g, m, f, x, 0.42, -0.12);
  };
  spot = 'wheel';
  wg(0.52, 0.62, M.silver);
  wg(0.535, 0.34, M.dark);
  // H1 four-way hat, H2 mini stick
  spot = 'h1';
  const h1 = new THREE.Shape();
  for (let i = 0; i <= 96; i++) {
    const t = (i / 96) * Math.PI * 2,
      r = 0.34 + 0.15 * THREE.MathUtils.smoothstep(Math.cos(4 * t), -0.25, 0.35);
    h1[i ? 'lineTo' : 'moveTo'](Math.cos(t) * r, Math.sin(t) * r);
  }
  const yh = 2.32,
    xh = 0.8,
    cyl = (r1, r2, h, m, x, z) => {
      const g = new THREE.CylinderGeometry(r1, r2, h, 48);
      g.rotateX(Math.PI / 2);
      return add(g, m, f, x, yh, z);
    };
  cyl(0.2, 0.24, 0.3, M.dark, -xh, 0.12);
  const o1 = ex(h1, 0.14, M.hat, 0.04);
  o1.position.set(-xh, yh, 0.24);
  cyl(0.21, 0.24, 0.1, M.panel, -xh, 0.46);
  txt('H1', 0.36, 0.24, -xh, yh, 0.515, 0.2);
  spot = 'h2';
  cyl(0.2, 0.24, 0.3, M.dark, xh, 0.12);
  cyl(0.36, 0.42, 0.22, M.hat, xh, 0.34);
  cyl(0.24, 0.27, 0.08, M.panel, xh, 0.47);
  txt('H2', 0.36, 0.24, xh, yh, 0.515, 0.2);
  txt('B19', 0.5, 0.24, 1.18, 1.76, 0.02, 0.2);
  // screen
  spot = 'ax';
  const sm = at(L1 + L2 * 0.5).addScaledVector(N2, 0.06),
    sg = new THREE.Group();
  sg.position.copy(sm);
  sg.quaternion.setFromRotationMatrix(new THREE.Matrix4().makeBasis(V(1, 0, 0), c3.clone().sub(b3).normalize(), N2));
  head.add(sg);
  decal(
    tex(512, 232, (c, W, H) => {
      const g = c.createLinearGradient(0, 0, W, H);
      g.addColorStop(0, '#6a4a7c');
      g.addColorStop(1, '#3d2b52');
      c.fillStyle = g;
      c.fillRect(0, 0, W, H);
      c.fillStyle = c.strokeStyle = '#efe9ff';
      c.lineWidth = 5;
      c.font = `600 34px ${F}`;
      c.fillText('PC   AXIS   TRIM   CHRONO', 34, 200);
      c.strokeRect(38, 78, 56, 64);
      c.beginPath();
      c.moveTo(140, 142);
      c.lineTo(210, 142);
      c.moveTo(140, 142);
      c.lineTo(205, 84);
      c.moveTo(268, 76);
      c.lineTo(268, 146);
      c.stroke();
      c.font = `700 52px ${F}`;
      c.fillText('00:00:00', 310, 130);
      c.font = `600 28px ${F}`;
      c.fillText('FLIGHTSTICK', 34, 44);
    }),
    2.35,
    1.06,
    sg,
  );
  spot = 'trigger';
  // trigger, hanging under the back of the head
  const ts = new THREE.Shape(),
    tp = (x, y) => [-pz(x), py(y)];
  ts.moveTo(...tp(72, 166));
  ts.lineTo(...tp(132, 176));
  ts.lineTo(...tp(134, 266));
  ts.lineTo(...tp(80, 262));
  ts.quadraticCurveTo(...tp(62, 256), ...tp(72, 236));
  ts.quadraticCurveTo(...tp(88, 210), ...tp(72, 166));
  const cut = (a, b) => {
    const h = new THREE.Path();
    h.moveTo(...tp(a, 206));
    h.quadraticCurveTo(...tp(a + 9, 228), ...tp(a - 4, 250));
    h.lineTo(...tp(a + 5, 252));
    h.quadraticCurveTo(...tp(a + 19, 228), ...tp(a + 10, 206));
    h.closePath();
    return h;
  };
  ts.holes = [cut(93), cut(111)];
  const tg2 = new THREE.ExtrudeGeometry(ts, { depth: 0.6, bevelEnabled: true, bevelThickness: 0.09, bevelSize: 0.05, bevelSegments: 4, curveSegments: 12 });
  tg2.translate(0, 0, -0.3);
  tg2.rotateY(Math.PI / 2);
  add(tg2, M.silver, head);
  head.position.set(0, 0.72, -0.15);
  head.rotation.x = -0.07;
  spot = null;
  // where each label points: a part and a place on it
  return {
    trigger: [head, V(0, py(236), pz(66) - 0.08)],
    h1: [f, V(-xh, yh, 0.55)],
    h2: [f, V(xh, yh, 0.55)],
    b16: [f, V(-0.95, 0.95, 0.12)],
    b17: [f, V(0.95, 0.95, 0.12)],
    wheel: [f, V(0, 0.42, 0.46)],
    ll: [arms.ll, V(-0.9, 3.12, 0)],
    rl: [arms.rl, V(0.45, 3.12, 0)],
    ax: [head, V(0.45, py(374), pz(238))],
    ...Object.fromEntries(
      [0, 1, 2, 3].flatMap((i) => [
        ['l' + i, [stick, V(-5.31, 0.4, 0.15 + i * 1.04)]],
        ['r' + i, [stick, V(5.31, 0.4, 0.15 + i * 1.04)]],
      ]),
    ),
  };
}
