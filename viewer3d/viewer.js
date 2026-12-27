// The 3D page of Bind Studio: one stick per controller, names next to every
// control, and the model moves and lights up with the real thing.
//
//   const view = BindStudio3D.mount(element, { onPick(role, spot) {} })
//   view.panels(layout.panels)     what to write (bindstudio/overlay.py)
//   view.live({ LEFT: { axes, buttons, hats } })   from Api.state().sticks
//   view.set({ who, labels, angle }), view.run(true | false), view.still()
//   view.picture()                 the bare model for the photo map, and where each control is on it
//
// Bundled into bindstudio/studio/viewer3d.js:  npm install && npm run build
import * as THREE from 'three';
import { OrbitControls } from 'three/examples/jsm/controls/OrbitControls.js';
import { RoomEnvironment } from 'three/examples/jsm/environments/RoomEnvironment.js';
import { arms, build, head, stick } from './velocityone.js';

const FONT = '"Outfit","Segoe UI",sans-serif';
const COLOURS = { ink: '#fbf1f4', dim: '#c3abbc', pink: '#ff6fae', orange: '#ff9a62', lit: '#ffe45c', back: '#1b111f' };
const ANGLES = { 'Best view': [24, 44], 'Your seat': [0, 34], Top: [0, 86], 'Left side': [-80, 14], 'Right side': [80, 14], Trigger: [146, 12] };
const TARGET = new THREE.Vector3(0, 4.3, -0.6),
  DISTANCE = 40;
const ARROWS = { up: '↑', right: '→', down: '↓', left: '←', lr: '↔', ud: '↕' };
const HAT = { Up: [7, 0, 1], Right: [1, 2, 3], Down: [3, 4, 5], Left: [5, 6, 7] };

const place = ([turn, lift]) => {
  turn *= Math.PI / 180;
  lift *= Math.PI / 180;
  return TARGET.clone().add(new THREE.Vector3(Math.sin(turn) * Math.cos(lift), Math.sin(lift), Math.cos(turn) * Math.cos(lift)).multiplyScalar(DISTANCE));
};

// ---- live input: also used by the overlay preview in index.html
export const axis = (s, n) => {
  const v = s && s.axes ? +s.axes[n] || 0 : 0;
  return Math.abs(v) < 0.04 ? 0 : v;
};
// How the stick itself moves, whichever way round its layout counts. The hardware
// counts up to the right, clockwise and TOWARDS you: forward is the low end.
export function lean(s) {
  const raw = n => (s && s.inverted && s.inverted.includes(n) ? -axis(s, n) : axis(s, n));
  // three.js angles: +x tips the grip towards you, +y turns it counter-clockwise, +z tips it left
  return { x: raw(2) * 0.22, y: -raw(3) * 0.35, z: -raw(1) * 0.22, lever: n => -raw(n) * 0.5 };
}
export function pressed(cell, s) {
  if (!s) return false;
  if (cell.key === 'look') return !!(axis(s, 4) || axis(s, 5));
  const r = cell.ref;
  if (!r) return false;
  if (r.kind === 'button') return !!(s.buttons && s.buttons[r.number]);
  if (r.kind === 'hat') {
    const d = s.hats && s.hats[r.number];
    return d !== null && d !== undefined && HAT[r.direction].includes(d);
  }
  return false;
}

export function mount(host, { onPick } = {}) {
  const gl = document.createElement('canvas'),
    ink = document.createElement('canvas');
  for (const c of [gl, ink]) {
    c.style.cssText = 'position:absolute;inset:0;width:100%;height:100%;display:block';
    host.append(c);
  }
  ink.style.pointerEvents = 'none';
  const renderer = new THREE.WebGLRenderer({ canvas: gl, antialias: true, preserveDrawingBuffer: true });
  Object.assign(renderer, { toneMapping: THREE.ACESFilmicToneMapping, toneMappingExposure: 1.15 });
  Object.assign(renderer.shadowMap, { enabled: true, type: THREE.PCFSoftShadowMap });
  renderer.setScissorTest(true);

  const scene = new THREE.Scene();
  scene.background = new THREE.Color(COLOURS.back);
  scene.environment = new THREE.PMREMGenerator(renderer).fromScene(new RoomEnvironment(), 0.04).texture;
  scene.environmentIntensity = 0.6;
  const key = new THREE.DirectionalLight('#fff4ec', 2.6);
  key.position.set(-7, 17, 11);
  key.castShadow = true;
  key.shadow.mapSize.set(2048, 2048);
  Object.assign(key.shadow.camera, { left: -11, right: 11, top: 14, bottom: -9, near: 1, far: 45 });
  Object.assign(key.shadow, { bias: -0.0006, normalBias: 0.03, radius: 5 });
  scene.add(key);
  for (const [colour, x, y, z] of [
    ['#ff9ad0', -13, 6, -9],
    ['#ffb48c', 13, 7, -9],
  ]) {
    const l = new THREE.DirectionalLight(colour, 0.9);
    l.position.set(x, y, z);
    scene.add(l);
  }
  const anchors = build();
  scene.add(stick);
  const floor = new THREE.Mesh(new THREE.PlaneGeometry(90, 90), new THREE.ShadowMaterial({ opacity: 0.45 }));
  floor.rotation.x = -Math.PI / 2;
  floor.position.y = -2.2;
  floor.receiveShadow = true;
  scene.add(floor);

  const parts = {},
    solid = [];
  stick.traverse(o => {
    if (!o.isMesh || o.userData.skip) return;
    solid.push(o);
    o.userData.plain = o.material;
    if (o.userData.spot && o.userData.spot !== 'ax') (parts[o.userData.spot] = parts[o.userData.spot] || []).push(o);
  });
  const glow = new THREE.MeshStandardMaterial({ color: '#ff5fa8', emissive: '#ff3f97', emissiveIntensity: 1.6, roughness: 0.4 });
  const rest = { head: head.rotation.clone(), arm: 0.06 };

  const camera = new THREE.PerspectiveCamera(26, 1, 1, 200),
    controls = new OrbitControls(camera, host);
  controls.enableDamping = true;
  controls.minDistance = 12;
  controls.maxDistance = 70;
  camera.position.copy(place(ANGLES['Best view']));
  controls.target.copy(TARGET);
  controls.update();

  const state = { who: 'all', labels: true, angle: 'Best view' };
  let sticks = [],
    live = {},
    W = 0,
    H = 0,
    dirty = true,
    running = false,
    fly = null,
    hidden = {},
    hiddenAt = 0;
  const calm = matchMedia('(prefers-reduced-motion:reduce)').matches;

  // ---- what each spot on the model says
  function read(panel) {
    const spots = {};
    for (const cell of panel.lines.flat()) {
      if (!cell.spot) continue;
      const s = (spots[cell.spot] = spots[cell.spot] || { spot: cell.spot, rows: [] });
      const lead = (cell.spot_name || '') + (cell.arrow && cell.spot === 'h1' ? ARROWS[cell.arrow] + ' ' : '');
      if (cell.text) s.rows.push({ text: lead + cell.text, cell });
      if (cell.minor) s.rows.push({ text: lead + cell.minor, minor: true, cell });
    }
    return { role: panel.role, title: panel.title, spots: Object.values(spots).filter(s => s.rows.length), cells: panel.lines.flat() };
  }

  function pose(p) {
    const s = live[p.role],
      on = new Set(p.cells.filter(c => c.spot && pressed(c, s)).map(c => c.spot));
    const to = lean(s);
    head.rotation.set(rest.head.x + to.x, to.y, to.z);
    for (const side of ['ll', 'rl']) {
      const c = p.cells.find(c => c.spot === side && c.lever && c.ref);
      arms[side].rotation.x = rest.arm + (c ? to.lever(c.ref.number) : 0);
    }
    for (const name in parts) for (const o of parts[name]) o.material = on.has(name) ? glow : o.userData.plain;
    stick.updateMatrixWorld(true);
  }
  const spotAt = k => anchors[k][0].localToWorld(anchors[k][1].clone());

  function occlude() {
    const ray = new THREE.Raycaster();
    for (const k in anchors) {
      const d = spotAt(k).sub(camera.position),
        far = d.length();
      ray.set(camera.position, d.normalize());
      ray.far = far - 0.22;
      hidden[k] = ray.intersectObjects(solid, false).length > 0;
    }
  }

  const shown = () => {
    const l = sticks.filter(p => state.who === 'all' || p.role === state.who);
    return l.length ? l : sticks.slice(0, 1);
  };
  // next to each other, or on top of each other when that lets the sticks be bigger: [panel, x, y, width, height]
  function views() {
    const l = shown(),
      n = Math.max(1, l.length),
      size = (w, h) => Math.min((h * 1.12) / 18.5, w / (state.labels ? 33 : 18));
    const stack = n > 1 && H / n >= 320 && size(W, H / n) > size(W / n, H) * 1.1;
    return l.map((p, i) => (stack ? [p, 0, (i * H) / n, W, H / n] : [p, (i * W) / n, 0, W / n, H]));
  }

  function names(c, p, x0, y0, w, h, smaller = 0) {
    const s = live[p.role],
      size = (w < 620 ? 13 : w < 860 ? 14.5 : 16) - smaller,
      high = size * 1.28,
      tight = size <= 9, // no smaller than this: leave the second jobs out instead
      gap = tight ? 4 : 7;
    if (!smaller) {
      c.textBaseline = 'middle';
      c.lineJoin = 'round';
      c.textAlign = 'left';
      c.font = `600 20px ${FONT}`;
      c.fillStyle = COLOURS.ink;
      c.fillText(p.title, x0 + 20, y0 + 22);
    }
    if (!state.labels) return;
    const middle = x0 + w / 2,
      sides = [[], []],
      wide = w * 0.245 - 10;
    const font = r => `${r.minor ? 'italic 400' : '600'} ${size}px ${FONT}`;
    p.spots
      .map(e => {
        const at = spotAt(e.spot).project(camera),
          rows = (tight && e.rows.some(r => !r.minor) ? e.rows.filter(r => !r.minor) : e.rows).flatMap(r => {
            // "Fire / Mine" takes two lines when it doesn't fit on one
            c.font = font(r);
            return c.measureText(r.text).width > wide ? r.text.split(' / ').map(text => ({ ...r, text })) : [r];
          });
        return { spot: e.spot, rows, x: x0 + ((at.x + 1) / 2) * w, y: y0 + ((1 - at.y) / 2) * h, h: rows.length * high + gap };
      })
      .sort((a, b) => a.x - b.x)
      .forEach(e => sides[e.x < middle ? 0 : 1].push(e));
    const total = a => a.reduce((n, e) => n + e.h, 0),
      room = h - 48,
      first = y0 + 40,
      last = y0 + h - 6;
    for (const [a, b] of [
      [0, 1],
      [1, 0],
    ])
      // an overfull side hands its most central names over
      while (sides[a].length > 1 && total(sides[a]) > room && total(sides[b]) < total(sides[a]) - 40) sides[b].push(a ? sides[a].shift() : sides[a].pop());
    if (size > 9 && sides.some(side => total(side) > room)) return names(c, p, x0, y0, w, h, smaller + 1);
    sides.forEach((list, right) => {
      list.sort((a, b) => a.y - b.y); // as close to its own part as the neighbours allow
      let edge = first;
      const lower = list.map(e => {
        const t = Math.max(edge, e.y - e.h / 2);
        edge = t + e.h;
        return t;
      });
      edge = last;
      const upper = [...list]
        .reverse()
        .map(e => {
          const t = Math.min(edge - e.h, e.y - e.h / 2);
          edge = t;
          return t;
        })
        .reverse();
      edge = first;
      list.forEach((e, i) => {
        e.top = Math.max(edge, (lower[i] + upper[i]) / 2);
        edge = e.top + e.h;
      });
      edge = last;
      for (const e of [...list].reverse()) {
        e.top = Math.max(first - 6, Math.min(e.top, edge - e.h)); // never over the title
        edge = e.top;
      }
      const tx = right ? x0 + w * 0.745 : x0 + w * 0.255,
        dir = right ? -1 : 1;
      for (const e of list) {
        const away = hidden[e.spot],
          mid = e.top + (e.h - gap) / 2,
          any = e.rows.some(r => pressed(r.cell, s));
        c.globalAlpha = away && !any ? 0.45 : 1;
        for (const pass of [0, 1]) {
          c.setLineDash(away ? [4, 4] : []);
          c.strokeStyle = pass ? (any ? COLOURS.lit : '#c99bbd') : '#1a0f1ccc';
          c.lineWidth = pass ? 1.5 : 4;
          c.beginPath();
          c.moveTo(tx + dir * 8, mid);
          c.lineTo(tx + dir * 24, mid);
          c.lineTo(e.x, e.y);
          c.stroke();
        }
        c.setLineDash([]);
        c.fillStyle = any ? COLOURS.lit : COLOURS.orange;
        c.strokeStyle = '#1a0f1c';
        c.lineWidth = 2;
        c.beginPath();
        c.arc(e.x, e.y, 3.6, 0, 7);
        c.fill();
        c.stroke();
        e.rows.forEach((r, i) => {
          const at = e.top + high * (i + 0.5);
          c.font = font(r);
          const fits = Math.min(c.measureText(r.text).width, wide),
            x = right ? tx : tx - fits;
          c.strokeStyle = COLOURS.back;
          c.lineWidth = 5;
          c.strokeText(r.text, x, at, wide);
          c.fillStyle = pressed(r.cell, s) ? COLOURS.lit : r.minor ? COLOURS.dim : COLOURS.ink;
          c.fillText(r.text, x, at, wide);
        });
      }
      c.globalAlpha = 1;
    });
  }

  function aim(w, h) {
    camera.aspect = w / h;
    const seen = 2 * DISTANCE * Math.tan((13 * Math.PI) / 180);
    camera.zoom = Math.min(h < H ? 1.02 : 1.12, (seen * camera.aspect) / (state.labels ? 33 : 18));
    camera.updateProjectionMatrix();
    camera.updateMatrixWorld();
  }
  function paint(ratio) {
    renderer.setPixelRatio(ratio);
    renderer.setSize(W, H, false);
    if (ink.width !== W * ratio || ink.height !== H * ratio) {
      ink.width = W * ratio;
      ink.height = H * ratio;
    }
    const c = ink.getContext('2d');
    c.setTransform(ratio, 0, 0, ratio, 0, 0);
    c.clearRect(0, 0, W, H);
    for (const [p, x, y, w, h] of views()) {
      pose(p);
      aim(w, h);
      renderer.setViewport(x, H - y - h, w, h);
      renderer.setScissor(x, H - y - h, w, h);
      renderer.render(scene, camera);
      names(c, p, x, y, w, h);
    }
  }
  const ratio = () => Math.min(devicePixelRatio || 1, 2);
  function resize() {
    W = host.clientWidth;
    H = host.clientHeight;
    dirty = true;
  }

  function frame(now) {
    if (!running) return;
    if (fly) {
      const t = Math.min(1, (now - fly.start) / 650),
        k = t * t * (3 - 2 * t),
        mix = THREE.MathUtils.lerp;
      controls.target.lerpVectors(fly.from, TARGET, k);
      camera.position
        .setFromSpherical(new THREE.Spherical(mix(fly.a.radius, fly.b.radius, k), mix(fly.a.phi, fly.b.phi, k), mix(fly.a.theta, fly.b.theta, k)))
        .add(controls.target);
      if (t === 1) fly = null;
      dirty = true;
    }
    controls.update();
    if (dirty && W && H && sticks.length) {
      if (now - hiddenAt > 120) {
        occlude();
        hiddenAt = now;
      }
      paint(ratio());
      dirty = false;
    }
    requestAnimationFrame(frame);
  }
  controls.addEventListener('change', () => {
    dirty = true;
  });
  controls.addEventListener('start', () => {
    fly = null;
    state.angle = '';
    host.dispatchEvent(new CustomEvent('angle', { detail: '' }));
  });

  let down = null;
  host.addEventListener('pointerdown', e => {
    down = [e.clientX, e.clientY];
  });
  host.addEventListener('pointerup', e => {
    // a click, not a drag: which control is that?
    if (!down || Math.hypot(e.clientX - down[0], e.clientY - down[1]) > 5 || !onPick) return;
    const box = host.getBoundingClientRect(),
      x = e.clientX - box.left,
      y = e.clientY - box.top;
    const view = views().find(([, x0, y0, w, h]) => x >= x0 && x < x0 + w && y >= y0 && y < y0 + h);
    if (!view) return;
    const [p, x0, y0, w, h] = view;
    pose(p);
    aim(w, h);
    const ray = new THREE.Raycaster();
    ray.setFromCamera(new THREE.Vector2(((x - x0) / w) * 2 - 1, 1 - ((y - y0) / h) * 2), camera);
    const hit = ray.intersectObjects(solid, false)[0];
    if (hit && hit.object.userData.spot) onPick(p.role, hit.object.userData.spot);
  });

  new ResizeObserver(resize).observe(host);
  resize();

  return {
    angles: Object.keys(ANGLES),
    panels(list) {
      sticks = list.filter(p => p.velocityone).map(read);
      dirty = true;
    },
    live(s) {
      const next = JSON.stringify(
        shown().map(p => {
          const q = s && s[p.role];
          return q ? [Object.values(q.axes || {}).map(v => Math.round(v * 60)), q.buttons, q.hats] : 0;
        }),
      );
      live = s || {};
      if (next !== this._last) {
        this._last = next;
        dirty = true;
      }
    },
    set(change) {
      Object.assign(state, change);
      dirty = true;
      if (change.angle && ANGLES[change.angle]) {
        const a = new THREE.Spherical().setFromVector3(camera.position.clone().sub(controls.target)),
          b = new THREE.Spherical().setFromVector3(place(ANGLES[change.angle]).sub(TARGET));
        while (b.theta - a.theta > Math.PI) b.theta -= 2 * Math.PI;
        while (a.theta - b.theta > Math.PI) b.theta += 2 * Math.PI;
        fly = { a, b, from: controls.target.clone(), start: calm ? -1e6 : performance.now() };
      }
    },
    run(on) {
      if (on && !running) {
        running = true;
        resize();
        requestAnimationFrame(frame);
      } else if (!on) running = false;
    },
    draw() {
      resize();
      paint(ratio());
      occlude();
      paint(ratio());
    },
    // The model on its own, straight on, with a round close-up of the trigger, which only shows from behind.
    // { photo: JPEG data URL, spots: { b16: [x, y], ... } } with x and y from 0 to 1
    picture() {
      const size = 2000,
        margin = 30,
        kept = [camera.position.clone(), camera.quaternion.clone()],
        v = new THREE.Vector3(),
        spots = {};
      const px = p => (p.project(camera), [((p.x + 1) / 2) * size, ((1 - p.y) / 2) * size]);
      const shoot = (angle, zoom, at) => {
        camera.position.copy(place(angle)).add(at).sub(TARGET);
        camera.lookAt(at);
        camera.zoom = zoom;
        camera.updateProjectionMatrix();
        camera.updateMatrixWorld();
        renderer.render(scene, camera);
      };
      pose({ role: '', cells: [] });
      floor.visible = false;
      renderer.setPixelRatio(1);
      renderer.setSize(size, size, false);
      renderer.setViewport(0, 0, size, size);
      renderer.setScissor(0, 0, size, size);
      camera.aspect = 1;

      shoot([0, 42], 1, TARGET);
      let [x0, y0, x1, y1] = [size, size, 0, 0]; // just the model, without the empty space around it
      for (const o of solid) {
        const at = o.geometry.attributes.position;
        for (let i = 0; i < at.count; i++) {
          const [x, y] = px(v.fromBufferAttribute(at, i).applyMatrix4(o.matrixWorld));
          [x0, y0, x1, y1] = [Math.min(x0, x), Math.min(y0, y), Math.max(x1, x), Math.max(y1, y)];
        }
      }
      x0 = Math.max(0, x0 - margin);
      y0 = Math.max(0, y0 - margin);
      const out = document.createElement('canvas'),
        w = (out.width = Math.min(size, x1 + margin) - x0),
        h = (out.height = Math.min(size, y1 + margin) - y0),
        c = out.getContext('2d');
      c.drawImage(gl, -x0, -y0);
      for (const k in anchors) {
        const [x, y] = px(spotAt(k));
        spots[k] = [(x - x0) / w, (y - y0) / h];
      }

      const r = w * 0.15,
        cx = w - r - 12,
        cy = r + 12;
      shoot([140, 8], 4.6, spotAt('trigger'));
      c.save();
      c.beginPath();
      c.arc(cx, cy, r, 0, 7);
      c.clip();
      c.drawImage(gl, cx - r, cy - r, 2 * r, 2 * r);
      c.restore();
      c.lineWidth = 5;
      c.strokeStyle = COLOURS.pink;
      c.stroke();
      spots.trigger = [cx / w, cy / h];

      floor.visible = true;
      camera.position.copy(kept[0]);
      camera.quaternion.copy(kept[1]);
      dirty = true;
      hiddenAt = 0;
      return { photo: out.toDataURL('image/jpeg', 0.92), spots };
    },
    async still() {
      paint(2);
      const out = document.createElement('canvas');
      out.width = ink.width;
      out.height = ink.height;
      const c = out.getContext('2d');
      c.drawImage(gl, 0, 0, out.width, out.height);
      c.drawImage(ink, 0, 0);
      dirty = true;
      return out.toDataURL('image/png');
    },
  };
}
