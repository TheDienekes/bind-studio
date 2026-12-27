/* Photo map: a picture of a controller with its buttons marked on it.
   Mark: press a button, click it in the photo. After that the photo lights up
   with the real controller and shows what each button does.
   Runs after index.html's own script and uses its helpers ($, esc, call, A ...).
   The drawing is one list of shapes, shown as SVG and saved through a canvas. */
const Photo = (() => {
  const GAP = 14; let PIN = 14;                                // PIN: size of a mark, smaller on a small photo
  const INK = "#fff6fa", DIM = "#c3abbc", LINE = "#ff8cc4", LIT = "#ff5fa8", BOX = "#2a1a30", BACK = "#1b111f", ARROW = "#ffe45c";
  const FONT = '"Saira Overlay","Segoe UI",sans-serif';
  const WAYS = ["up", "right", "down", "left"], OPPOSITE = { up: "down", down: "up", left: "right", right: "left" };
  const P = { role: null, map: null, photo: null, size: [4, 3], edit: false, names: "game", held: [], undo: [], crop: null, base: null, sig: "", bar: "", live: [], busy: false };

  /* ---------------- what is what ---------------- */
  const same = (a, b) => a.kind === b.kind && a.number === b.number;
  const stick = () => ((A.S && A.S.sticks) || {})[P.role];
  const label = c => ((A.S && (A.S.labels || {})[P.role]) || (P.map && P.map.labels) || {})[`${c.kind}.${c.number}`] || "";
  const plain = c => label(c) || (c.kind === "axis" ? `axis ${c.number}` : c.kind === "hat" ? (c.number === 1 ? "hat" : `hat ${c.number}`) : `button ${c.number}`);
  const word = () => {                                         // "left hand" is a job; here it is about the thing itself
    const w = (P.map && P.map.word) || "controller";
    return / hand$/.test(w) ? w.replace("hand", P.map.klass === "stick" ? "stick" : "controller") : { feet: "pedals", pad: "gamepad" }[w] || w;
  };
  const way = c => { const m = c.kind === "button" && /\b(up|right|down|left)\b\W*$/i.exec(label(c)); return m ? m[1].toLowerCase() : null; };
  const spotOf = c => P.map.spots.findIndex(s => s.controls.some(x => same(x, c)));
  const placed = c => spotOf(c) >= 0;
  const everything = () => ["hats", "buttons", "axes"].flatMap(k => P.map[k].map(number => ({ kind: { hats: "hat", buttons: "button", axes: "axis" }[k], number })));
  /* the pieces of a spot that light up on their own: every button, every way of a hat, every axis */
  const pieces = s => s.controls.flatMap(c => c.kind === "hat" ? WAYS.map(w => ({ ...c, way: w })) : [{ ...c, way: way(c) }]);
  function gameName(p) {
    const panel = A.ov && A.ov.all.panels.find(x => x.role === P.role); if (!panel) return "";
    const dir = p.kind === "hat" ? p.way[0].toUpperCase() + p.way.slice(1) : null;
    const cell = panel.lines.flat().find(c => c.ref && c.ref.kind === p.kind && c.ref.number === p.number && (c.ref.direction || null) === dir);
    return cell ? cell.text || cell.minor || "" : "";
  }
  function partName(p) {
    if (p.kind === "hat") return `${plain(p)} ${p.way}`;
    return plain(p);
  }

  /* ---------------- the drawing ---------------- */
  let pen = null;
  function wide(text, size, weight) {
    if (pen === null) { try { pen = document.createElement("canvas").getContext("2d") || false; } catch (e) { pen = false; } }
    if (!pen) return text.length * size * .52;
    pen.font = `${weight} ${size}px ${FONT}`; return pen.measureText(text).width;
  }
  function fit(text, room, size, weight) {
    if (wide(text, size, weight) <= room) return text;
    while (text.length > 1 && wide(text + "…", size, weight) > room) text = text.slice(0, -1);
    return text.trimEnd() + "…";
  }
  /* a mark on the photo; `n` ties its shapes to spot n for the live light */
  function mark(s, n, x, y, out) {
    const all = pieces(s), ways = all.filter(p => p.way), axes = all.filter(p => p.kind === "axis"), mid = all.find(p => p.kind === "button" && !p.way);
    if (ways.length > 1) {
      out.push({ t: "circle", x, y, r: PIN * 1.75, fill: BACK, o: .72, stroke: LINE, w: 2.5, id: `m${n}` });
      ways.forEach(p => { const a = WAYS.indexOf(p.way), d = PIN * 1.12; out.push({ t: "path", d: `M0${-PIN / 2} ${PIN / 2} ${PIN * .36}H${-PIN / 2}Z`, x: x + [0, d, 0, -d][a], y: y + [-d, 0, d, 0][a], turn: a * 90, fill: ARROW, id: `p${n}-${all.indexOf(p)}` }); });
      if (mid || axes.length) out.push({ t: "circle", x, y, r: PIN * .36, fill: INK, id: mid ? `p${n}-${all.indexOf(mid)}` : `k${n}` });
      return;
    }
    if (axes.length) {
      out.push(axes.length > 1 ? { t: "circle", x, y, r: PIN * 1.5, fill: BACK, o: .72, stroke: LINE, w: 2.5, id: `m${n}` }
        : { t: "rect", x: x - PIN * .65, y: y - PIN * 1.7, wd: PIN * 1.3, h: PIN * 3.4, r: PIN * .65, fill: BACK, o: .72, stroke: LINE, w: 2.5, id: `m${n}` });
      out.push({ t: "circle", x, y, r: PIN * .46, fill: ARROW, id: `k${n}` });
      return;
    }
    out.push({ t: "circle", x, y, r: PIN, fill: BACK, o: .72, stroke: LINE, w: 3, id: `m${n}` }, { t: "circle", x, y, r: PIN * .4, fill: INK, id: `p${n}-0` });
  }
  function rowsOf(s, n) {
    const all = pieces(s);
    return all.map((p, i) => ({ p, id: `r${n}-${i}`, text: P.names === "game" ? gameName(p) : partName(p) })).filter(r => r.text);
  }
  /* drawn in real pixels, so names stay readable whatever the photo's size */
  function room() { const el = $("ph-stage"); return el.clientWidth && el.clientHeight ? [el.clientWidth, el.clientHeight] : [1100, 700]; }
  function scene([W, tallest]) {
    const [w, h] = P.size, SIDE = Math.min(250, W * .23), k = P.edit ? Math.min(W / w, tallest / h) : Math.min((W - 2 * SIDE - 6 * GAP) / w, (tallest - 2 * GAP) / h), pw = w * k, ph = h * k;
    PIN = 14 * Math.max(.6, Math.min(1, Math.min(pw, ph) / 600));
    if (P.edit) {
      const out = [{ t: "image", x: 0, y: 0, wd: pw, h: ph }];
      P.map.spots.forEach((s, n) => mark(s, n, s.x * pw, s.y * ph, out));
      if (P.crop) {                                            // darken what goes away
        const q = P.crop, x = Math.min(q.x0, q.x1) * pw, y = Math.min(q.y0, q.y1) * ph, w = Math.abs(q.x1 - q.x0) * pw, h = Math.abs(q.y1 - q.y0) * ph;
        out.push({ t: "path", d: `M0 0H${pw}V${ph}H0Z M${x} ${y}V${y + h}H${x + w}V${y}Z`, x: 0, y: 0, fill: "#000", o: .6 }, { t: "rect", x, y, wd: w, h, r: 0, stroke: ARROW, w: 3 });
      }
      return { w: pw, h: ph, out, px: 0, py: 0, pw, ph };
    }
    const cards = P.map.spots.map((s, n) => {
      const rows = rowsOf(s, n), title = rows.length > 1 && s.name ? s.name : "";
      return { s, n, rows, title, h: rows.length * 21 + (title ? 18 : 0) + 10 };
    }).filter(c => c.rows.length);
    const tall = list => list.reduce((a, c) => a + c.h + 8, -8), byX = cards.sort((a, b) => a.s.x - b.s.x);
    let side = { l: [], r: [] }, best = Infinity;              // even columns, but nothing sent across the photo without a reason
    for (let i = 0; i <= byX.length; i++) {
      const l = byX.slice(0, i), r = byX.slice(i), cost = Math.max(tall(l), tall(r), ph) + 25 * (l.filter(c => c.s.x > .5).length + r.filter(c => c.s.x < .5).length);
      if (cost < best) { best = cost; side = { l, r }; }
    }
    const H = Math.max(ph, tall(side.l), tall(side.r), tallest - 2 * GAP) + 2 * GAP, px = (W - pw) / 2, py = (H - ph) / 2;
    const out = [{ t: "image", x: px, y: py, wd: pw, h: ph }], front = [];
    for (const name of ["l", "r"]) {
      const list = side[name].sort((a, b) => a.s.y - b.s.y); let y = GAP;
      list.forEach(c => { c.y = Math.max(y, py + c.s.y * ph - c.h / 2); y = c.y + c.h + 8; });
      let end = H - GAP; for (const c of [...list].reverse()) { c.y = Math.min(c.y, end - c.h); end = c.y - 8; }
      for (const c of list) {
        const left = name === "l", x = left ? GAP : W - GAP - SIDE, sx = px + c.s.x * pw, sy = py + c.s.y * ph, ex = left ? x + SIDE : x, ey = c.y + c.h / 2, turn = left ? Math.max(ex + GAP, px - GAP) : Math.min(ex - GAP, px + pw + GAP);
        const pts = [[ex, ey], [turn, ey], [sx, sy]];
        out.push({ t: "line", pts, stroke: BACK, w: 5, o: .6 }, { t: "line", pts, stroke: LINE, w: 2, id: `l${c.n}` });
        front.push({ t: "rect", x, y: c.y, wd: SIDE, h: c.h, r: 9, fill: BOX, stroke: "#5b3d63", w: 1.5, id: `b${c.n}` });
        let ty = c.y + 5;
        if (c.title) { front.push({ t: "text", x: x + 12, y: ty + 13, s: fit(c.title, SIDE - 24, 12, 600), size: 12, weight: 600, fill: DIM }); ty += 18; }
        for (const r of c.rows) {
          const icon = !!r.p.way; if (icon) front.push({ t: "path", d: "M0-6.5 6.5 5H-6.5Z", x: x + 18, y: ty + 11, turn: WAYS.indexOf(r.p.way) * 90, fill: ARROW });
          front.push({ t: "text", x: x + (icon ? 34 : 12), y: ty + 16, s: fit(r.text, SIDE - (icon ? 46 : 24), 15, 600), size: 15, weight: 600, fill: INK, id: r.id }); ty += 21;
        }
      }
    }
    P.map.spots.forEach((s, n) => mark(s, n, px + s.x * pw, py + s.y * ph, front));
    return { w: W, h: H, out: out.concat(front), px, py, pw, ph };
  }
  function svg(sc) {
    const at = q => (q.id ? ` id="ph-${q.id}"` : "") + (q.fill ? ` fill="${q.fill}"` : ` fill="none"`) + (q.stroke ? ` stroke="${q.stroke}" stroke-width="${q.w}"` : "") + (q.o ? ` ${q.fill && q.stroke ? "fill-opacity" : "opacity"}="${q.o}"` : "");
    const one = q => q.t === "image" ? `<image href="${P.photo}" x="${q.x}" y="${q.y}" width="${q.wd}" height="${q.h}"/>`
      : q.t === "circle" ? `<circle cx="${q.x}" cy="${q.y}" r="${q.r}"${at(q)}/>`
      : q.t === "rect" ? `<rect x="${q.x}" y="${q.y}" width="${q.wd}" height="${q.h}" rx="${q.r}"${at(q)}/>`
      : q.t === "line" ? `<polyline points="${q.pts.map(p => p.join(",")).join(" ")}" stroke-linejoin="round"${at(q)}/>`
      : q.t === "path" ? `<path d="${q.d}" transform="translate(${q.x} ${q.y}) rotate(${q.turn || 0})"${at(q)}/>`
      : `<text x="${q.x}" y="${q.y}" font-size="${q.size}" font-weight="${q.weight}"${at(q)}>${esc(q.s)}</text>`;
    return `<svg viewBox="0 0 ${sc.w} ${sc.h}" font-family="${esc(FONT)}" role="img" aria-label="Photo of your ${esc(word())} with its buttons marked">${sc.out.map(one).join("")}</svg>`;
  }
  async function still() {                                     // the same shapes on a canvas, at twice the size
    const pin = PIN, sc = scene([1500, 900]), k = 2, c = document.createElement("canvas"); PIN = pin; c.width = sc.w * k; c.height = sc.h * k;
    const g = c.getContext("2d"), pic = await load(P.photo); g.scale(k, k); g.fillStyle = BACK; g.fillRect(0, 0, sc.w, sc.h);
    for (const q of sc.out) {
      g.save(); g.lineJoin = "round"; g.lineWidth = q.w || 1; g.strokeStyle = q.stroke || "#000"; g.fillStyle = q.fill || "#000";
      const paint = path => { if (q.fill) { g.globalAlpha = q.o || 1; g.fill(path); } if (q.stroke) { g.globalAlpha = q.fill ? 1 : q.o || 1; g.stroke(path); } };
      const path = new Path2D();
      if (q.t === "image") g.drawImage(pic, q.x, q.y, q.wd, q.h);
      else if (q.t === "circle") { path.arc(q.x, q.y, q.r, 0, 7); paint(path); }
      else if (q.t === "rect") { path.roundRect(q.x, q.y, q.wd, q.h, q.r); paint(path); }
      else if (q.t === "line") { q.pts.forEach((p, i) => i ? path.lineTo(...p) : path.moveTo(...p)); paint(path); }
      else if (q.t === "path") { g.translate(q.x, q.y); g.rotate((q.turn || 0) * Math.PI / 180); paint(new Path2D(q.d)); }
      else { g.font = `${q.weight} ${q.size}px ${FONT}`; g.fillText(q.s, q.x, q.y); }
      g.restore();
    }
    return c.toDataURL("image/png");
  }

  /* ---------------- pictures in ---------------- */
  const load = src => new Promise((ok, no) => { const i = new Image(); i.onload = () => ok(i); i.onerror = no; i.src = src; });
  const sizeOf = async src => { const i = await load(src); return [i.naturalWidth, i.naturalHeight]; };
  const jpeg = c => c.toDataURL("image/jpeg", .87);
  function sheet(w, h, most) { const k = Math.min(1, most / Math.max(w, h)), c = document.createElement("canvas"); c.width = Math.round(w * k); c.height = Math.round(h * k); const g = c.getContext("2d"); g.scale(k, k); return [c, g]; }
  async function takePhoto(file, another) {
    if (!file || !P.map) return;
    let pic;
    try { pic = await createImageBitmap(file, { imageOrientation: "from-image" }); }
    catch (e) { note("err", "That picture can't be opened here. iPhone photos (HEIC) need to be saved as JPG first."); return; }
    if (another && P.photo) {                                  // a second angle goes next to the first, at the same height
      const old = await load(P.photo), add = pic.width * old.naturalHeight / pic.height, total = old.naturalWidth + add;
      const [c, g] = sheet(total, old.naturalHeight, 3200);
      g.drawImage(old, 0, 0); g.drawImage(pic, old.naturalWidth, 0, add, old.naturalHeight);
      await store(P.map.spots.map(s => ({ ...s, x: s.x * old.naturalWidth / total })), jpeg(c));
    } else {
      const [c, g] = sheet(pic.width, pic.height, 1800); g.drawImage(pic, 0, 0);
      await store(P.map.spots, jpeg(c));
    }
    startEdit();
  }
  async function turnPhoto() {
    const old = await load(P.photo), [c, g] = sheet(old.naturalHeight, old.naturalWidth, 3200);
    g.translate(old.naturalHeight, 0); g.rotate(Math.PI / 2); g.drawImage(old, 0, 0);
    P.undo = []; await store(P.map.spots.map(s => ({ ...s, x: 1 - s.y, y: s.x })), jpeg(c));
  }
  async function cropPhoto() {
    const { x0, y0, x1, y1 } = P.crop, x = Math.min(x0, x1), y = Math.min(y0, y1), w = Math.abs(x1 - x0), h = Math.abs(y1 - y0); P.crop = null;
    if (w < .05 || h < .05) { draw(); return; }
    const old = await load(P.photo), W = old.naturalWidth, H = old.naturalHeight, [c, g] = sheet(W * w, H * h, 3200);
    g.drawImage(old, -W * x, -H * y); P.undo = [];
    await store(P.map.spots.map(s => ({ ...s, x: (s.x - x) / w, y: (s.y - y) / h })).filter(s => s.x >= 0 && s.y >= 0 && s.x <= 1 && s.y <= 1), jpeg(c));
  }
  /* no photo needed for a stick we have a 3D model of: its picture, with everything marked */
  const PARTS = { trigger: "Trigger", h1: "H1", h2: "H2", b16: "B16", b17: "B17", wheel: "Wheel", ll: "Left lever", rl: "Right lever", ax: "Stick" };
  const panelOf = role => A.ov && A.ov.all.panels.find(p => p.role === role && p.velocityone);
  async function useModel() {
    const panel = panelOf(P.role); if (!panel) return;
    if (!mountThree()) { note("err", NO_3D); return; }
    const made = A.three.picture(), spots = {};
    for (const c of panel.lines.flat()) {
      if (!c.ref || !made.spots[c.spot]) continue;
      const [x, y] = made.spots[c.spot], s = spots[c.spot] = spots[c.spot] || { x, y, name: PARTS[c.spot] || "", controls: [] };
      for (const number of c.key === "look" ? [4, 5] : [c.ref.number]) { const one = { kind: c.ref.kind, number }; if (!s.controls.some(q => same(q, one))) s.controls.push(one); }
    }
    P.undo = []; P.edit = false; await store(Object.values(spots), made.photo);
  }
  let another = false;
  function choose(more) { another = !!more; $("ph-file").value = ""; $("ph-file").click(); }

  /* ---------------- keeping it ---------------- */
  let line = Promise.resolve();
  function store(spots, photo) {
    if (!photo) { P.map.spots = spots; draw(); }
    const role = P.role, job = async () => {
      const r = await call("device_map_save", role, spots, photo || null);
      if (r && !r.error && photo && role === P.role) { P.size = await sizeOf(photo); P.photo = photo; P.map = r; draw(); }
      return r;
    };
    return line = line.then(job, job);
  }
  function change(spots) { P.undo.push(P.map.spots); P.undo = P.undo.slice(-50); return store(spots); }
  async function open(role) {
    const m = await call("device_map", role); if (!m || m.error) return;
    const p = m.rev ? await call("device_photo", role) : null;
    const photo = (p && p.photo) || null, size = photo ? await sizeOf(photo) : P.size;
    Object.assign(P, { role, map: m, photo, size, held: [], undo: [], crop: null, base: null });
    if (!P.photo) P.edit = false;
    draw();
  }
  function take(r) { if (r && !r.error && r.ok !== false) open(P.role); return r; }

  /* ---------------- marking ---------------- */
  function startEdit() { P.edit = true; P.held = []; P.crop = null; P.base = null; draw(); }
  const partner = c => (P.map.klass === "stick" || P.map.klass === "pad") && c.kind === "axis" ? { 1: 2, 2: 1, 4: 5, 5: 4 }[c.number] : 0;
  function watch() {                                           // which control is being used right now
    const st = stick(); if (!st || !st.connected) return;
    const now = { b: new Set(Object.keys(st.buttons || {}).filter(n => st.buttons[n]).map(Number)), h: { ...st.hats }, a: { ...st.axes } };
    if (!P.base) { P.base = now; return; }
    const fresh = [...now.b].filter(n => !P.base.b.has(n)).map(number => ({ kind: "button", number }));
    for (const n in now.h) if (now.h[n] != null && P.base.h[n] == null) fresh.push({ kind: "hat", number: +n });
    P.base.b = now.b; P.base.h = now.h;
    const has = c => P.map[c.kind === "axis" ? "axes" : c.kind === "hat" ? "hats" : "buttons"].includes(c.number);
    const press = fresh.filter(has);
    if (press.length) {
      P.base.a = now.a;                                        // a two-stage trigger: the first stage is still down, so they belong together
      const still = P.held.filter(c => c.kind === "button" && now.b.has(c.number) && !placed(c));
      ask([...still, ...press.filter(c => !still.some(x => same(x, c)))]);
      return;
    }
    if (P.held.some(c => c.kind === "button" ? now.b.has(c.number) : c.kind === "hat" && now.h[c.number] != null)) return;
    for (const n of P.map.axes) {                              // an axis has to travel a good way, and only counts until it is marked
      const c = { kind: "axis", number: n }, v = now.a[n], was = P.base.a[n];
      if (v == null || was == null || placed(c) || Math.abs(v - was) < .6) continue;
      const mate = partner(c), both = [c, { kind: "axis", number: mate }];
      ask(mate && P.map.axes.includes(mate) && !placed(both[1]) ? both.sort((a, b) => a.number - b.number) : [c]);
      return;
    }
  }
  function ask(list) { if (JSON.stringify(list) !== JSON.stringify(P.held)) { P.held = list; bar(); } }
  function place(x, y) {
    if (!P.held.length) return;
    const held = P.held, near = s => Math.hypot((s.x - x) * P.sc.pw, (s.y - y) * P.sc.ph) < PIN * .8;   // right on a mark: same part
    const spots = P.map.spots.map(s => ({ ...s, controls: s.controls.filter(c => !held.some(h => same(h, c))) })).filter(s => s.controls.length);
    const at = spots.find(near);
    if (at) { const own = at.name !== partOf(at.controls); at.controls = [...at.controls, ...held]; if (!own) at.name = partOf(at.controls); }
    else spots.push({ x, y, name: partOf(held), controls: held });
    P.held = []; P.base = null; change(spots);
  }
  /* "A3" out of "A3 up", "A3 right" ... ; one control keeps its own name */
  function partOf(list) {
    const names = list.map(label).filter(Boolean); if (names.length < list.length) return names.length === 1 && list.length === 1 ? names[0] : "";
    if (names.length === 1) return names[0];
    let same = names[0]; for (const n of names) while (!n.startsWith(same)) same = same.slice(0, -1);
    return same.replace(/[\s\-/(]+$/, "").length > 1 ? same.replace(/[\s\-/(]+$/, "") : "";
  }
  function spotDialog(n) {
    const s = P.map.spots[n], d = $("ph-spot"); if (!s) return;
    $("ph-spot-name").value = s.name; $("ph-spot-name").placeholder = plain(s.controls[0]);
    $("ph-spot-list").innerHTML = s.controls.map((c, i) => `<div class="opt"><span class="t">${esc(cap(plain(c)))}</span><button type="button" class="btn small" data-i="${i}">Take off</button></div>`).join("");
    const keep = controls => { d.close("done"); change(P.map.spots.map((x, i) => i === n ? { ...x, controls } : x).filter(x => x.controls.length)); };
    $("ph-spot-list").querySelectorAll("button").forEach(b => b.onclick = () => keep(s.controls.filter((_, i) => i !== +b.dataset.i)));
    $("ph-spot-gone").onclick = () => keep([]);
    d.onclose = () => { if (d.returnValue !== "ok") return; const name = $("ph-spot-name").value.trim(); if (name !== s.name) change(P.map.spots.map((x, i) => i === n ? { ...x, name } : x)); };
    d.returnValue = ""; d.showModal();
  }
  const cap = t => t[0].toUpperCase() + t.slice(1), onPage = () => A.view === "controllers" && A.how === "photo";

  /* ---------------- the page ---------------- */
  function spotAt(e) {                                         // pointer position on the photo, 0..1
    const el = $("ph-stage").querySelector("svg"), sc = P.sc, m = el.getScreenCTM && el.getScreenCTM(); let x, y;
    if (m) { const p = new DOMPoint(e.clientX, e.clientY).matrixTransform(m.inverse()); x = p.x; y = p.y; }
    else { x = e.clientX || 0; y = e.clientY || 0; }
    return [(x - sc.px) / sc.pw, (y - sc.py) / sc.ph];
  }
  const hit = (x, y) => P.map.spots.findIndex(s => Math.hypot((s.x - x) * P.sc.pw, (s.y - y) * P.sc.ph) < PIN * 1.6);
  const inside = v => Math.max(0, Math.min(1, v));
  function draw() {
    if (!onPage()) return;
    const roles = (A.S && A.S.roles) || [], stage = $("ph-stage"), m = P.map;
    const show = !!(m && P.photo);
    $("ph-tools").classList.toggle("hidden", !show); $("ph-bar").classList.toggle("hidden", !show || !P.edit); $("ph-more-box").classList.toggle("hidden", !show);
    $("ph-edit").textContent = P.edit ? "Done" : "Mark buttons"; $("ph-edit").classList.toggle("primary", P.edit || !!m && !m.spots.length);
    $("ph-names").classList.toggle("hidden", P.edit); ctlBar(); document.querySelector('#ph-more [data-do="model"]').classList.toggle("hidden", !panelOf(P.role));
    $("ph-names").querySelectorAll("button").forEach(b => { b.classList.toggle("on", b.dataset.n === P.names); b.setAttribute("aria-pressed", String(b.dataset.n === P.names)); });
    stage.classList.toggle("empty", !show); stage.classList.toggle("editing", P.edit); P.live = []; P.bar = "";
    if (!show) {
      P.sig = ""; $("ctl-hint").textContent = "";
      stage.innerHTML = !m ? `<p>${roles.length ? "Loading…" : "Set up a controller first, then come back to add its photo."}</p>`
        : `<h2>Add a photo of your ${esc(word())}</h2><p>${panelOf(P.role) ? "We have a 3D model of this one, with every button already marked. Or use your own photo: take it" : "Take it"} straight on, in good light, with the buttons showing. Then press each button and click it in the photo. You can add more angles later.</p>
          <div class="actions">${panelOf(P.role) ? `<button class="btn primary" id="ph-model">Use the 3D model</button>` : ""}<button class="btn ${panelOf(P.role) ? "" : "primary"}" id="ph-first">Choose a photo</button><button class="btn" id="ph-import0">Open a shared map</button>${m.twin ? `<button class="btn" id="ph-twin">Use the photo from your ${esc(m.twin.word.replace(/ hand$/, " stick"))}</button>` : ""}</div>
          <p class="hint">Or drop a picture here, or paste one with Ctrl + V. It stays on this PC.</p>`;
      if (m) { if ($("ph-model")) $("ph-model").onclick = useModel; $("ph-first").onclick = () => choose(false); $("ph-import0").onclick = importMap; if (m.twin) $("ph-twin").onclick = async () => take(await call("device_map_copy", P.role, m.twin.role)); }
      return;
    }
    P.sc = scene(room()); P.sig = signature(); stage.innerHTML = svg(P.sc);
    P.map.spots.forEach((s, n) => { const el = k => stage.querySelector("#ph-" + k); P.live.push({ s, all: pieces(s).map((p, i) => ({ p, dot: el(`p${n}-${i}`), row: el(`r${n}-${i}`) })), mark: el(`m${n}`), knob: el(`k${n}`), line: el(`l${n}`), box: el(`b${n}`), was: {}, moved: 0 }); });
    $("ctl-hint").textContent = P.edit ? "Drag a mark to move it. Click one to rename it or take it off." : !m.spots.length ? "Nothing is marked yet. Press Mark buttons to start."
      : P.names === "game" && !P.map.spots.some((s, n) => rowsOf(s, n).length) ? "This layout has no names for these buttons yet. Show Buttons to see what each one is called." : "The picture follows your real controller. Click a mark to see what it does.";
    bar(); light();
  }
  const signature = () => JSON.stringify([room(), P.role, P.edit, P.names, P.map && P.map.spots, A.ov && A.ov.all.panels.find(p => p.role === P.role), ((A.S || {}).labels || {})[P.role]]);
  function bar() {
    if (!P.edit || !P.map) return;
    const st = stick(), on = !!(st && st.connected), left = everything().filter(c => !placed(c)), buttons = P.map.buttons.length, done = P.map.buttons.length - left.filter(c => c.kind === "button").length;
    $("ph-crop").textContent = P.crop ? "Crop" : "Crop…"; $("ph-crop").classList.toggle("primary", !!P.crop); $("ph-crop-no").classList.toggle("hidden", !P.crop);
    $("ph-pick").classList.toggle("hidden", !!P.crop); $("ph-undo").classList.toggle("hidden", !!P.crop);
    if (P.crop) { P.bar = ""; $("ph-ask").textContent = "Drag a box around your " + word() + "."; $("ph-ask").classList.remove("got"); $("ph-count").textContent = "What's outside the box goes away."; return; }
    const sig = JSON.stringify([P.held, on, left.length, P.undo.length]); if (sig === P.bar) return; P.bar = sig;
    const names = P.held.map(plain), what = names.length > 1 ? names.slice(0, -1).join(", ") + " and " + names.at(-1) : names[0], again = P.held.length && P.held.every(placed);
    $("ph-ask").innerHTML = P.held.length ? (again ? `That's <b>${esc(what)}</b>. It's marked already. Click a new place to move it.` : `Got it: <b>${esc(what)}</b>. Now click it in the photo.`)
      : !left.length ? "Everything is marked. Press Done." : on ? `Press a button on your ${esc(word())}, or move a control.` : `Your ${esc(word())} isn't connected. Plug it in, or pick a control from the list.`;
    $("ph-count").textContent = buttons ? `${done} of ${buttons} buttons marked${buttons > 32 ? ". Some of these may not exist on yours, so just stop when you're done." : ""}` : "";
    $("ph-undo").disabled = !P.undo.length; $("ph-ask").classList.toggle("got", !!P.held.length);
    const pick = $("ph-pick"); pick.innerHTML = `<option value="">Pick from a list</option>` + left.map(c => `<option value="${c.kind}.${c.number}">${esc(cap(plain(c)))}</option>`).join(""); pick.value = P.held.length === 1 ? `${P.held[0].kind}.${P.held[0].number}` : "";
  }
  function light() {
    const st = stick() || {}, b = st.buttons || {}, h = st.hats || {}, a = st.axes || {}, now = Date.now(), OCT = { up: [7, 0, 1], right: [1, 2, 3], down: [3, 4, 5], left: [5, 6, 7] };
    for (const l of P.live) {
      let any = false; const axes = [];
      for (const { p, dot, row } of l.all) {
        let on;
        if (p.kind === "axis") { const v = a[p.number] ?? 0; axes.push([p.number, v]); if (Math.abs(v - (l.was[p.number] ?? v)) > .01) l.moved = now; l.was[p.number] = v; on = now - l.moved < 350 && l.moved > 0; }
        else on = p.kind === "hat" ? OCT[p.way].includes(h[p.number]) : !!b[p.number];
        any = any || on;
        if (dot) dot.setAttribute("fill", on ? LIT : p.way ? ARROW : INK);
        if (row) row.setAttribute("fill", on ? ARROW : INK);
      }
      if (l.knob && axes.length) { const up = axes.find(x => [2, 5].includes(x[0])) || (axes.length === 1 && axes[0]), side = axes.find(x => x !== up); l.knob.setAttribute("transform", `translate(${side ? side[1] * PIN : 0} ${up ? -up[1] * PIN : 0})`); }
      if (l.mark) { l.mark.setAttribute("stroke", any ? ARROW : LINE); l.mark.setAttribute("fill", any ? LIT : BACK); }
      if (l.line) { l.line.setAttribute("stroke", any ? ARROW : LINE); l.line.setAttribute("stroke-width", any ? 4 : 2); }
      if (l.box) l.box.setAttribute("stroke", any ? LIT : "#5b3d63");
    }
  }
  async function importMap() { const r = take(await call("device_map_import", P.role)); if (r && r.ok) note("ok", "The map is on your " + esc(word()) + " now."); }

  /* ---------------- wiring ---------------- */
  $("ph-file").onchange = e => takePhoto(e.target.files[0], another);
  $("ph-edit").onclick = () => { if (P.edit) { P.edit = false; P.held = []; P.crop = null; draw(); } else startEdit(); };
  $("ph-crop").onclick = () => { if (P.crop) cropPhoto(); else { P.held = []; P.crop = { x0: .04, y0: .04, x1: .96, y1: .96 }; draw(); } };
  $("ph-crop-no").onclick = () => { P.crop = null; draw(); };
  $("ph-undo").onclick = () => { if (P.undo.length) { const s = P.undo.pop(); store(s); } };
  $("ph-pick").onchange = e => { const [kind, n] = e.target.value.split("."); if (n) ask([{ kind, number: +n }]); };
  $("ph-names").querySelectorAll("button").forEach(b => b.onclick = () => { P.names = b.dataset.n; draw(); });
  const more = { angle: () => choose(true), change: () => choose(false), turn: turnPhoto, model: useModel, import: importMap,
    save: async () => { const was = P.edit; P.edit = false; const url = await still(); P.edit = was; const r = await call("save_picture", url); if (r && r.path) note("ok", `Saved to ${esc(r.path)}`); },
    share: async () => { const r = await call("device_map_export", P.role); if (r && r.path) note("ok", `Saved to ${esc(r.path)}. Anyone with the same model can open it. It holds your photo and the button names, nothing about you or your PC.`); },
    remove: async () => { $("ph-remove").showModal(); } };
  document.querySelectorAll("#ph-more [data-do]").forEach(b => b.onclick = () => { $("ph-more-box").open = false; more[b.dataset.do](); });
  $("ph-remove").onclose = async () => { if ($("ph-remove").returnValue === "yes") take(await call("device_map_remove", P.role)); $("ph-remove").returnValue = ""; };
  const stage = $("ph-stage"); let drag = null;
  stage.onpointerdown = e => {
    if (!P.photo || e.button) return;
    if (!P.edit) { const n = hit(...spotAt(e)); if (n >= 0) selectPart(P.role, P.map.spots[n].controls); return; }
    const [x, y] = spotAt(e), n = P.crop ? -1 : hit(x, y); drag = { n, x, y, far: false };
    if ((n >= 0 || P.crop) && stage.setPointerCapture) try { stage.setPointerCapture(e.pointerId); } catch (_) {}
  };
  stage.onpointermove = e => {
    if (drag && P.crop) { const [x, y] = spotAt(e); P.crop = { x0: inside(drag.x), y0: inside(drag.y), x1: inside(x), y1: inside(y) }; draw(); return; }
    if (!drag || drag.n < 0 || P.held.length) return;
    const [x, y] = spotAt(e); if (!drag.far && Math.hypot((x - drag.x) * P.sc.pw, (y - drag.y) * P.sc.ph) < 5) return;
    if (!drag.far) { drag.far = true; P.undo.push(P.map.spots); }
    P.map.spots = P.map.spots.map((s, i) => i === drag.n ? { ...s, x: inside(x), y: inside(y) } : s); draw();
  };
  stage.onpointerup = e => {
    if (!drag) return; const d = drag; drag = null; if (P.crop) return;
    if (d.far) { store(P.map.spots); return; }
    const [x, y] = spotAt(e); if (x < 0 || y < 0 || x > 1 || y > 1) return;
    if (P.held.length) place(x, y); else if (d.n >= 0) spotDialog(d.n);
  };
  stage.onpointercancel = () => { drag = null; };
  stage.ondragover = e => { e.preventDefault(); stage.classList.add("over"); };
  stage.ondragleave = () => stage.classList.remove("over");
  stage.ondrop = e => { e.preventDefault(); stage.classList.remove("over"); if (P.map) takePhoto(e.dataTransfer.files[0], !!P.photo); };
  document.addEventListener("paste", e => { if (onPage() && P.map && !P.photo) { const f = [...(e.clipboardData || {}).files || []].find(f => f.type.startsWith("image/")); if (f) takePhoto(f, false); } });
  document.addEventListener("click", e => { if (!$("ph-more-box").contains(e.target)) $("ph-more-box").open = false; });

  return {
    enter(want) {                                              // want: the controller picked in the other views, or "all"
      const roles = (A.S && A.S.roles) || [];
      if (!roles.includes(P.role)) { P.role = null; P.map = null; P.photo = null; }
      if (roles.includes(want) && want !== P.role) { P.role = want; P.map = null; P.photo = null; P.edit = false; }
      draw(); if (roles.length) open(P.role || roles[0]);
    },
    show(role) { P.edit = false; open(role); },
    role: () => P.role,
    marking: () => P.edit,
    tick() {                                                   // every state poll while the page is open
      const roles = (A.S && A.S.roles) || []; if (!P.role && roles.length) { open(P.role = roles[0]); return; }
      if (P.map && !P.photo && !!panelOf(P.role) !== !!$("ph-model")) draw();      // the names came in after the page
      if (!P.map || !P.photo) return;
      if (P.edit) { if (!P.crop) watch(); bar(); }
      if (!drag && signature() !== P.sig) draw(); else light();
    },
  };
})();
