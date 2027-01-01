/* Dev-only: a fake window.pywebview.api so studio/index.html can be driven in a
   plain browser (no sticks, no vJoy). Scenario = a fresh PC with two VelocityOne
   sticks plugged in. tools/studio-preview.py glues this in front of index.html.
   Buttons in the corner simulate "wiggle left/right". Never shipped. */
(function () {
  const M = {
    devs: [
      { key: "10f5:7055:AAA1", vid: 0x10F5, pid: 0x7055, serial: "AAA1", product: "VelocityOne Flightstick", manufacturer: "Turtle Beach", usage: 4, present: true, klass: "stick", nickname: "", role: null, role_word: null, vidpid: "10F5:7055" },
      { key: "10f5:7055:BBB2", vid: 0x10F5, pid: 0x7055, serial: "BBB2", product: "VelocityOne Flightstick", manufacturer: "Turtle Beach", usage: 4, present: true, klass: "stick", nickname: "", role: null, role_word: null, vidpid: "10F5:7055" },
      { key: "044f:b10a:-", vid: 0x044F, pid: 0xB10A, serial: "", product: "T.16000M", manufacturer: "Thrustmaster", usage: 4, present: false, klass: "stick", nickname: "old stick", role: null, role_word: null, vidpid: "044F:B10A" },
      { key: "045e:02ff:X1", vid: 0x045E, pid: 0x02FF, serial: "X1", product: "Controller (Xbox One For Windows)", title: "Xbox controller", manufacturer: "Microsoft", usage: 5, present: true, klass: "pad", nickname: "", role: null, role_word: null, vidpid: "045E:02FF", xinput: true },
    ],
    ignoreXbox: true, removed: {},
    roles: [],                 // [{id, key, word, name}]
    layouts: {},               // role -> {axes,buttons,hats,own}
    cal: null,
    enabled: false,
    vjoy: { error: "vJoyInterface.dll not found; is vJoy installed?", devices: [] },
    hh: { installed: true, app_listed: false, cloak: false, hidden: [], all_hidden: false, to_hide: ["HID\\VID_10F5&PID_7055\\1", "HID\\VID_10F5&PID_7055\\2"], frozen: false, image: "C:\\...\\python3.11.exe" },
    profiles: [],
    active: null,
    moved: new Set(),
    update: { have: "1.2.1", state: "idle", error: null, auto: true, tests: false, checked: Date.now() / 1000, can: true, progress: null, offer: null },
    maps: {},                 // role -> {rev, spots, photo}
    t: 0,
    functions: {},            // function -> [role, kind, number, dir, half]
  };
  const WORDS = { LEFT: "left hand", RIGHT: "right hand", THROTTLE: "throttle", PEDALS: "feet", WHEEL: "wheel", PANEL: "panel", PAD: "pad" };
  const FUNCS = [
    ["PitchAxisRaw", "axis", "Flight", "Pitch"], ["RollAxisRaw", "axis", "Flight", "Roll"], ["YawAxisRaw", "axis", "Flight", "Yaw"],
    ["LateralThrustRaw", "axis", "Flight", "Lateral thrust (left/right)"], ["VerticalThrustRaw", "axis", "Flight", "Vertical thrust (up/down)"], ["AheadThrust", "axis", "Flight", "Forward/back thrust"],
    ["HeadLookYawAxis", "axis", "Headlook", "Headlook yaw"], ["HeadLookPitchAxisRaw", "axis", "Headlook", "Headlook pitch"],
    ["PrimaryFire", "digital", "Combat", "Primary fire"], ["SecondaryFire", "digital", "Combat", "Secondary fire"], ["DeployHardpointToggle", "digital", "Combat", "Hardpoints"],
    ["SelectTarget", "digital", "Combat", "Target ahead"], ["CycleNextTarget", "digital", "Combat", "Next target"], ["CyclePreviousTarget", "digital", "Combat", "Previous target"],
    ["UseBoostJuice", "digital", "Flight", "Boost"], ["ToggleFlightAssist", "digital", "Flight", "Flight assist"], ["LandingGearToggle", "digital", "Flight", "Landing gear"],
    ["Supercruise", "digital", "Navigation", "Supercruise"], ["Hyperspace", "digital", "Navigation", "Hyperspace jump"], ["GalaxyMapOpen", "digital", "Navigation", "Galaxy map"],
    ["UI_Up", "digital", "Panels", "Menu up"], ["UI_Down", "digital", "Panels", "Menu down"], ["UI_Left", "digital", "Panels", "Menu left"], ["UI_Right", "digital", "Panels", "Menu right"], ["UI_Select", "digital", "Panels", "Menu select"],
    ["IncreaseEnginesPower", "digital", "Power", "Pips → engines"], ["IncreaseSystemsPower", "digital", "Power", "Pips → systems"], ["IncreaseWeaponsPower", "digital", "Power", "Pips → weapons"],
  ];
  const AXL = { 1: "stick left/right", 2: "stick fwd/back", 3: "stick twist", 4: "thumb X", 5: "thumb Y", 6: "lever", 7: "trim wheel", 8: "lever" };
  const BTL = { 1: "A · left cluster", 2: "B · left cluster", 3: "X · left cluster", 4: "Y · left cluster", 5: "A · right cluster", 6: "B · right cluster", 7: "X · right cluster", 8: "Y · right cluster", 15: "trigger", 16: "microswitch", 17: "microswitch 2", 18: "lever detent" };
  const ELITE_AXES = ["Joy_XAxis", "Joy_YAxis", "Joy_ZAxis", "Joy_RXAxis", "Joy_RYAxis", "Joy_RZAxis", "Joy_UAxis", "Joy_VAxis"];

  function seedFunctions() {
    if (M.roles.length < 2) return;
    const r0 = M.roles[0].id, r1 = M.roles[1].id;
    M.functions = {
      RollAxisRaw: [r0, "axis", 1], PitchAxisRaw: [r0, "axis", 2], YawAxisRaw: [r0, "axis", 3],
      LateralThrustRaw: [r1, "axis", 1], AheadThrust: [r1, "axis", 2], VerticalThrustRaw: [r1, "axis", 3],
      PrimaryFire: [r0, "button", 18], SecondaryFire: [r1, "button", 18], UseBoostJuice: [r1, "button", 17],
      Supercruise: [r1, "button", 6], Hyperspace: [r1, "button", 7], SelectTarget: [r1, "hat", 1, "Up"],
      IncreaseEnginesPower: [r0, "hat", 1, "Up"], IncreaseSystemsPower: [r0, "hat", 1, "Left"], IncreaseWeaponsPower: [r0, "hat", 1, "Right"],
    };
  }
  const label = p => ({ "elite-dangerous": "Elite Dangerous", "star-citizen": "Star Citizen" })[p.game] || p.game_name || "Another game";
  const find = g => ({ "elite dangerous": "elite-dangerous", "star citizen": "star-citizen" })[g.toLowerCase()] || (["elite-dangerous", "star-citizen", "vjoy-only"].includes(g) ? g : null);
  function profileInfo() {
    const p = M.active; if (!p) return null;
    const ds = p.game === "elite-dangerous" ? (p.deploy_to ? (p.synced ? { code: "synced", text: "game folder has this exact file" } : p.stale ? { code: "stale", text: "game folder has a DIFFERENT copy" } : { code: "missing", text: "not in the game folder yet" }) : { code: "no-folder", text: "game folder not set" }) : { code: "n/a", text: "" };
    return { name: p.name, game: p.game, game_label: label(p), has_binds: p.game === "elite-dangerous", preset: p.name, deploy_status: ds, deploy_to: p.deploy_to, deploy_hint: "%LOCALAPPDATA%\\Frontier Developments\\Elite Dangerous\\Options\\Bindings", updated_age: "2 min ago", folder: "C:\\...\\profiles\\" + p.name, updated: "2026-09-09T12:00:00" };
  }
  M.ov = window.OVERLAY_FIXTURE;      // tools/overlay-fixture.json, added by tools/studio-preview.py
  const ov = () => {
    const o = JSON.parse(JSON.stringify(M.ov)); o.all.controls = {};
    for (const c of o.all.panels.flatMap(p => p.lines.flat())) if (c.ref) o.all.controls[[c.ref.role, c.ref.kind, c.ref.number, c.ref.direction].filter(Boolean).join(".")] = { text: c.text, minor: c.minor, own: false };
    return o;
  };
  function state() {
    M.t++;
    const sticks = {};
    for (const r of M.roles) {
      const lay = M.layouts[r.id] || { axes: 0, buttons: 0, hats: 0, own: false };
      const axes = {}, buttons = {}, hats = {};
      const wig = M.moved.has(r.key) ? Math.sin(M.t / 3) : 0;
      if (lay.axes) { for (let i = 1; i <= 8; i++) axes[i] = i === 1 ? wig : i === 2 ? wig * .5 : 0; for (let i = 1; i <= 24; i++) buttons[i] = false; buttons[1] = M.moved.has(r.key) && (M.t % 20 < 10); hats[1] = null; }
      const raw = Array.from({ length: 16 }, (_, i) => ((M.t * (i + 3) * (M.moved.has(r.key) ? 7 : 0)) & 255).toString(16).padStart(2, "0")).join("");
      sticks[r.id] = { connected: true, reports: M.t * 7, axes, buttons, hats, raw, endless: [7], deltas: {} };
    }
    const vjoys = {};
    for (const d of M.vjoy.devices) vjoys[d.device] = { axes: Object.fromEntries([1, 2, 3, 4, 5, 6, 7, 8].map(i => [i, M.enabled ? Math.sin(M.t / 5 + i) * .4 : 0])), buttons: Object.fromEntries(Array.from({ length: 32 }, (_, i) => [i + 1, M.enabled && (M.t + i) % 40 < 3])), povs: { 1: null } };
    const cal = M.cal ? { role: M.cal.role, index: M.cal.index, total: M.cal.steps.length, prompt: M.cal.steps[M.cal.index] || "done", kind: "axis", samples: M.cal.samples, log: M.cal.log, auto: M.cal.index >= 8 && M.cal.index < 12, collect: M.cal.index === 12, progress: M.cal.index === 12 ? `${Math.min(24, M.cal.samples)} buttons so far` : "", armed: true } : null;
    return {
      version: "1.2.1", update: { ...M.update }, enabled: M.enabled, fps: M.enabled ? 200 : 0, sticks, vjoy: {}, vjoys, routes: 42,
      profile: "C:\\...\\profiles\\HOSAS\\routing.xml", binds: M.active && M.active.game === "elite-dangerous" ? "C:\\...\\profiles\\HOSAS\\HOSAS.4.2.binds" : null,
      profile_info: profileInfo(), profiles: M.profiles.map(p => ({ name: p.name, game: p.game, game_label: label(p), updated: "2026-09-09T12:00:00" })),
      games: [{ id: "elite-dangerous", label: "Elite Dangerous", binds: true }, { id: "star-citizen", label: "Star Citizen", binds: false }, { id: "vjoy-only", label: "Another game", binds: false }],
      profile_error: null, join: { chains: 42, wasted: 3, dead: 0 },
      vjoy_error: M.vjoy.error, vjoy_info: null,
      vjoy_devices: M.vjoy.devices, stick_errors: {},
      layout: { axes: Math.max(0, ...M.roles.map(r => (M.layouts[r.id] || {}).axes || 0)), buttons: 24, hats: 1, saved: true },
      layouts: Object.fromEntries(M.roles.map(r => [r.id, M.layouts[r.id] || { axes: 0, buttons: 0, hats: 0, own: false }])),
      calibration: cal, roles: M.roles.map(r => r.id),
      caps: Object.fromEntries(M.roles.map(r => [r.id, { axes: 8, buttons: 24, hats: 1, name: r.name, klass: "stick", word: r.word }])),
      orientation: {}, labels: Object.fromEntries(M.roles.map(r => [r.id, Object.assign(Object.fromEntries(Object.entries(AXL).map(([k, v]) => ["axis." + k, v])), Object.fromEntries(Object.entries(BTL).map(([k, v]) => ["button." + k, v])))])),
      visible: [],
    };
  }
  const api = {
    boot: async () => state(), state: async () => state(),
    devices: async () => ({ ignore_xbox: M.ignoreXbox, devices: M.devs.map(d => ({ ...d, ignored: !d.role && (d.chosen === undefined ? !!d.xinput && M.ignoreXbox : d.chosen) })), roles: M.roles.map(r => r.id), next_vjoy: M.roles.length + 1 }),
    devices_scan: async () => ({ ok: true, devices: M.devs }),
    devices_watch: async on => ({ ok: true, watching: on ? 2 : 0 }),
    devices_moved: async () => ({ moved: [...M.moved] }),
    role_words: async () => ({ classes: { stick: [{ id: "LEFT", word: "left hand" }, { id: "RIGHT", word: "right hand" }], throttle: [{ id: "THROTTLE", word: "throttle" }], pedals: [{ id: "PEDALS", word: "feet" }], wheel: [{ id: "WHEEL", word: "wheel" }], panel: [{ id: "PANEL", word: "panel" }], pad: [{ id: "PAD", word: "pad" }], other: [{ id: "DEVICE", word: "device" }] }, taken: M.roles.map(r => r.id) }),
    device_add: async (key, role) => { const d = M.devs.find(x => x.key === key); const id = role.toUpperCase().replace(/[^A-Z0-9]+/g, "_"); d.role = id; d.role_word = WORDS[id] || id.toLowerCase(); M.roles.push({ id, key, word: d.role_word, name: d.product }); seedFunctions(); return { ...state(), note: `${d.product} added as ${id} on vJoy ${M.roles.length}` }; },
    device_ignore: async (key, on) => { M.devs.find(d => d.key === key).chosen = on; return api.devices(); },
    devices_ignore_xbox: async on => { M.ignoreXbox = on; M.devs.forEach(d => { if (d.xinput) delete d.chosen; }); return api.devices(); },
    device_remove: async role => { const r = M.roles.find(x => x.id === role), d = M.devs.find(x => x.key === r.key); M.roles = M.roles.filter(x => x !== r); Object.assign(d, { role: null, role_word: null, chosen: true }); M.hh.left_hidden = [d.key]; return { ...state(), ok: true, key: d.key, note: "Left hand removed." }; },
    device_unhide: async key => { M.unhidden = key; M.hh.left_hidden = []; return { ok: true, shown: 1 }; },
    device_nickname: async (key, nick) => { const d = M.devs.find(x => x.key === key); if (d) d.nickname = nick; return api.devices(); },
    calibrate_start: async role => { M.cal = { role, index: 0, samples: 0, log: [], steps: ["Hands off the stick. Let every control settle, then continue.", ...[1, 2, 3, 4, 5, 6, 7, 8].map(i => `Move ${AXL[i]}: ${i === 2 ? "FORWARD (away from you)" : i === 5 ? "UP (away from you)" : "RIGHT"} first, all the way, then all the way the other way, then back to centre, then continue.`), "Hold hat 1 UP, then continue.", "Hold hat 1 RIGHT, then continue.", "Hold hat 1 DOWN, then continue.", "Tap the buttons ONE AT A TIME in the order you want them numbered."] }; return state(); },
    calibrate_next: async skip => { if (!M.cal) return state(); M.cal.log.push((skip ? "skipped: " : "captured: ") + M.cal.steps[M.cal.index].slice(0, 40)); M.cal.index++; M.cal.samples = 0; if (M.cal.index >= M.cal.steps.length) { M.layouts[M.cal.role] = { axes: 8, buttons: 24, hats: 1, own: true }; const r = M.cal.role; M.cal = null; return { ...state(), calibration_result: `${r}: 8 axes, 24 buttons, 1 hat learned` }; } return state(); },
    calibrate_cancel: async () => { M.cal = null; return state(); },
    relearn: async () => state(),
    bindings: async () => {
      const rows = [], devices = M.roles.map((r, i) => i + 1);
      M.roles.forEach((r, ri) => {
        for (let i = 1; i <= 8; i++) { const fn = Object.entries(M.functions).filter(([f, v]) => v[0] === r.id && v[1] === "axis" && v[2] === i && !v[4]).map(([f]) => f); rows.push({ role: r.id, kind: "axis", number: i, label: AXL[i], control: `Axis ${i} · ${AXL[i]}`, direction: null, half: null, vjoy: `vJoy ${ri + 1}`, key: ELITE_AXES[i - 1], sees: `${ELITE_AXES[i - 1]} · vJoy ${ri + 1}`, device: ri + 1, target: i, functions: fn, function_labels: fn.map(f => (FUNCS.find(x => x[0] === f) || [])[3] || f), inverted: false });
          for (const h of ["Pos", "Neg"]) { const fh = Object.entries(M.functions).filter(([f, v]) => v[0] === r.id && v[1] === "axis" && v[2] === i && v[4] === h).map(([f]) => f); rows.push({ role: r.id, kind: "axis", number: i, label: AXL[i], direction: null, half: h, device: ri + 1, target: i, key: `${h}_${ELITE_AXES[i - 1]}`, sees: `${h}_${ELITE_AXES[i - 1]} · vJoy ${ri + 1}`, functions: fh, function_labels: fh, inverted: false }); } }
        for (const d of ["Up", "Right", "Down", "Left"]) { const fn = Object.entries(M.functions).filter(([f, v]) => v[0] === r.id && v[1] === "hat" && v[3] === d).map(([f]) => f); rows.push({ role: r.id, kind: "hat", number: 1, label: "8-way hat", direction: d, half: null, device: ri + 1, target: 1, key: `Joy_POV1${d}`, sees: `Joy_POV1${d} · vJoy ${ri + 1}`, functions: fn, function_labels: fn, inverted: false }); }
        for (let i = 1; i <= 24; i++) { const fn = Object.entries(M.functions).filter(([f, v]) => v[0] === r.id && v[1] === "button" && v[2] === i).map(([f]) => f); rows.push({ role: r.id, kind: "button", number: i, label: BTL[i] || "", direction: null, half: null, device: ri + 1, target: i, key: `Joy_${i}`, sees: `Joy_${i} · vJoy ${ri + 1}`, functions: fn, function_labels: fn.map(f => (FUNCS.find(x => x[0] === f) || [])[3] || f), inverted: false }); }
      });
      return { rows, functions: FUNCS.map(([name, kind, category, label]) => ({ name, kind, category, label })), free_buttons: [9, 10, 11, 12, 13, 14], free_by_device: {}, taken: {}, limits: { axis: 8, button: 32, hat: 4 }, povs: { 1: 1, 2: 1 }, buttons: { 1: 32, 2: 31 }, has_binds: !!(M.active && M.active.game === "elite-dangerous"), categories: ["Flight", "Combat", "Navigation", "Panels", "Power", "Headlook"], devices };
    },
    set_function: async (role, kind, number, fn, dir, half) => { for (const [f, v] of Object.entries(M.functions)) if (v[0] === role && v[1] === kind && v[2] === +number && (v[3] || null) === (dir || null) && (v[4] || null) === (half || null)) delete M.functions[f]; if (fn) M.functions[fn] = [role, kind, +number, dir || null, half || null]; if (M.active) M.active.stale = M.active.synced; if (M.active) M.active.synced = false; return { ...state(), ok: true }; },
    set_inverted: async () => ({ ...state(), ok: true }), set_target: async () => ({ ...state(), note: "swapped" }), move_route: async () => ({ ...state(), ok: true }),
    capture_start: async () => ({ ok: true }), capture_poll: async () => ({ found: M.moved.size ? { role: M.roles.find(r => M.moved.has(r.key)).id, kind: "button", number: 3 } : null }), capture_stop: async () => ({ ok: true }),
    profile_new: async (name, game, keep) => { const known = find(game), p = { name, game: known || "vjoy-only", game_name: known ? "" : game, deploy_to: game === "elite-dangerous" ? "C:\\Users\\you\\AppData\\Local\\Frontier Developments\\Elite Dangerous\\Options\\Bindings" : null, synced: false, stale: false }; M.profiles.push(p); M.active = p; if (!keep) M.functions = {}; return state(); },
    games: async () => ({ known: [{ id: "elite-dangerous", label: "Elite Dangerous", binds: true }, { id: "star-citizen", label: "Star Citizen", binds: false }], here: ["No Man's Sky", "Battlefield 2042"], popular: ["DCS World", "X-Plane 12"] }),
    profile_set_game: async game => { const known = find(game); Object.assign(M.active, { game: known || "vjoy-only", game_name: known ? "" : game }); return state(); },
    profile_select: async name => { M.active = M.profiles.find(p => p.name === name) || M.active; return state(); },
    layout_fit: async () => state(),
    profile_clone: async name => { const p = { ...M.active, name, synced: false }; M.profiles.push(p); M.active = p; return state(); },
    profile_rename: async name => { M.active.name = name; return state(); },
    profile_delete: async () => { M.profiles = M.profiles.filter(p => p !== M.active); M.active = M.profiles[0] || null; return { ...state(), note: "moved to the archive" }; },
    profile_deploy: async () => { M.active.synced = true; M.active.stale = false; return { ...state(), note: `saved to the game as ${M.active.name}` }; },
    profile_pull: async () => { M.active.synced = true; M.active.stale = false; return { ...state(), ok: true, note: "pulled the game's copy into the profile (previous kept as HOSAS.4.2.binds.20260909.bak); 42 vJoy bindings" }; },
    profile_export: async () => ({ ok: true, note: "saved C:\\...\\HOSAS.bindstudio" }),
    profile_rebase: async f => ({ ...state(), ok: true, note: `rebased on ${f}: 38/38 functions kept` }),
    game_presets: async () => ({ presets: [{ file: "Custom.4.2.binds", modified: "2026-09-09 11:40" }, { file: "Custom.binds", modified: "2026-09-08 22:10" }] }),
    game_check: async () => ({ checks: [{ what: "Game folder", detail: "found", ok: true }, { what: "Preset file", detail: "HOSAS.4.2.binds present", ok: true }, { what: "DeviceIndex", detail: "0 and 1 in use", ok: true }, { what: "Selected in game", detail: "StartPreset.4.start says HOSAS", ok: true }] }),
    game_analyze: async f => ({ verdict: "two devices, indices 0 and 1", total: 42, has_device_index_attr: true, per_role: { RIGHT: { 0: 19 }, LEFT: { 1: 23 } }, file: f, rows: [] }),
    apply_learned_index: async () => ({ ...state(), note: "applied" }),
    package_pick: async () => ({ ok: false }),
    package_import: async () => state(),
    pick_deploy_dir: async () => { M.active.deploy_to = "C:\\Users\\you\\...\\Bindings"; return state(); },
    pick_binds: async () => state(), pick_profile: async () => state(), open_profile_folder: async () => ({ ok: true }), open_planner: async () => ({ ok: true }),
    hidhide_status: async () => ({ ...M.hh }),
    hidhide_allow: async () => { M.hh.app_listed = true; M.devs.forEach(d => { if (d.was) d.present = true; }); return { ok: true }; },
    hidhide_setup: async () => { M.hh = { ...M.hh, app_listed: true, cloak: true, all_hidden: true, to_hide: [] }; return { ok: true, note: "HidHide: this app whitelisted (python3.11.exe), 2 stick interface(s) hidden, cloak on. Restart the game if it was running." }; },
    vjoy_setup: async () => { M.vjoy.error = null; M.vjoy.devices = M.roles.map((r, i) => ({ device: i + 1, roles: [r.id], elite_index: i, info: { status: "free", axes: [1, 2, 3, 4, 5, 6, 7, 8], buttons: i ? 31 : 32, povs: 1 }, want: { buttons: i ? 31 : 32, povs: 1 } })); return { ok: true, note: "vJoy devices reconfigured.", commands: ["vJoyConfig 1 …", "vJoyConfig 2 …"] }; },
    fill_vjoy: async () => ({ ...state(), added: ["LEFT button 9"], note: "1 control(s) now reach vJoy 1:1 (LEFT button 9)" }),
    split_vjoy: async () => ({ ...state(), note: "split" }), align_vjoy: async () => ({ ...state(), note: "renumbered" }), swap_elite_index: async () => ({ ...state(), note: "swapped" }),
    vjoy_pulse: async () => ({ ok: true }),
    open_console: async () => ({ ok: true }), open_studio: async () => ({ ok: true }),
    overlay_state: async () => ov(),
    overlay_set: async p => { Object.assign(M.ov.settings, p); if ("on" in p) M.ov.running = p.on; return ov(); },
    overlay_command: async (c, v) => { if (c === "lock" || c === "unlock") M.ov.window.locked = c === "lock"; M.ovCommand = [c, v]; return ov(); },
    overlay_name: async (role, kind, number, direction, text) => {
      for (const l of [M.ov.layout, M.ov.all]) for (const c of l.panels.flatMap(p => p.lines.flat()))
        if (c.ref && c.ref.role === role && c.ref.kind === kind && c.ref.number === number && c.ref.direction === direction) c.text = text === null ? "game name" : text;
      return ov();
    },
    overlay_source: async s => { M.ov.names.chosen = s; M.ov.names.source = s === "auto" ? "star-citizen" : s; return ov(); },
    overlay_pick_file: async () => ov(),
    update_check: async () => { M.update.offer = { version: "1.3.0", test: false, page: "https://github.com/TheDienekes/bind-studio/releases/tag/v1.3.0" }; return state(); },
    update_set: async p => { Object.assign(M.update, p); return state(); },
    update_install: async () => { Object.assign(M.update, { state: "downloading", progress: 40 }); window.MOCK_UPDATE = M.update; return state(); },
    update_page: async () => ({ ok: true }),
    bring_over: async () => ({ ok: true, layouts: 3, restarts: true }),
    device_map: async role => {
      const m = M.maps[role] || { rev: 0, spots: [] }, r = M.roles.find(x => x.id === role), twin = M.roles.find(x => x.id !== role && (M.maps[x.id] || {}).rev);
      return { role, rev: m.rev, spots: JSON.parse(JSON.stringify(m.spots)), word: r.word, name: r.name, klass: "stick", axes: [1, 2, 3, 4, 5, 6, 7, 8], buttons: Array.from({ length: 24 }, (_, i) => i + 1), hats: [1],
        labels: state().labels[role], twin: twin ? { role: twin.id, word: twin.word } : null };
    },
    device_photo: async role => ({ photo: (M.maps[role] || {}).photo || null }),
    device_map_save: async (role, spots, photo) => {
      const m = M.maps[role] = M.maps[role] || { rev: 0, spots: [], photo: null }; m.spots = JSON.parse(JSON.stringify(spots)); m.rev++;
      if (photo) { m.photo = photo;  }
      return api.device_map(role);
    },
    device_map_remove: async role => { delete M.maps[role]; return api.device_map(role); },
    device_map_copy: async (role, from) => { M.maps[role] = JSON.parse(JSON.stringify(M.maps[from])); return api.device_map(role); },
    device_map_export: async () => ({ ok: true, path: "C:\\...\\VelocityOne Flightstick.bindstudio-device" }), device_map_import: async () => ({ ok: false }),
    save_picture: async d => ({ ok: d.startsWith("data:image/png"), path: "C:\\...\\my-sticks.png" }),
    reconnect: async () => state(), toggle: async on => { M.enabled = !!on; return state(); }, shutdown: async () => ({}),
  };
  window.pywebview = { api }; window.__mock = M;
  // corner controls to fake movement
  const box = document.createElement("div");
  box.style.cssText = "position:fixed;right:12px;bottom:12px;z-index:99;display:flex;gap:6px;background:#fff;border:1px solid #E5E7EB;border-radius:8px;padding:6px;font:12px system-ui;box-shadow:0 6px 24px rgba(17,22,32,.12)";
  box.innerHTML = `<span style="color:#6B7280;align-self:center">mock:</span>
    <button data-k="10f5:7055:AAA1">wiggle A</button><button data-k="10f5:7055:BBB2">wiggle B</button>
    <button data-cal>cal ▶▶</button><button data-broken>break vJoy</button>`;
  box.querySelectorAll("[data-k]").forEach(b => { b.onmousedown = () => M.moved.add(b.dataset.k); b.onmouseup = b.onmouseleave = () => M.moved.delete(b.dataset.k); });
  box.querySelector("[data-cal]").onclick = async () => { while (M.cal) await api.calibrate_next(false); };
  box.querySelector("[data-broken]").onclick = () => { M.vjoy.error = "vJoyInterface.dll not found; is vJoy installed?"; M.vjoy.devices = []; };
  window.addEventListener("DOMContentLoaded", () => { document.body.appendChild(box); setTimeout(() => window.dispatchEvent(new Event("pywebviewready")), 50); });
})();
