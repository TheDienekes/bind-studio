/* Headless walk through the guided flow + the app shell against the mock (jsdom).
   Usage: node tools/studio-smoke.js <preview.html>   (build it with tools/studio-preview.py <out> --full)
   Not a unit test of the engine - a check that every screen renders, every
   button is wired, and no script error hides behind a blank page. */
const fs = require("fs");
let jsdom;
for (const p of [process.env.JSDOM, "jsdom", "/tmp/node_modules/jsdom"].filter(Boolean)) { try { jsdom = require(p); break; } catch (e) {} }
if (!jsdom) { console.log("jsdom not found: run  npm install jsdom  in this folder (tools\\) first"); process.exit(2); }
const { JSDOM, VirtualConsole } = jsdom;

const file = process.argv[2];
const html = fs.readFileSync(file, "utf8");
const errors = [];
const vc = new VirtualConsole();
vc.on("jsdomError", e => { if (!/Could not load|Not implemented|css/i.test(String(e.message || e))) errors.push("jsdomError: " + (e.message || e)); });
vc.on("error", (...a) => { if (!/WebGL/.test(a.join(" "))) errors.push("console.error: " + a.join(" ")); });   // jsdom has no graphics
const dom = new JSDOM(html, { runScripts: "dangerously", pretendToBeVisual: true, virtualConsole: vc, url: "https://preview.local/" });
const { window } = dom;
const doc = window.document;
const $ = id => doc.getElementById(id);
const sleep = ms => new Promise(r => setTimeout(r, ms));
const text = el => (el ? el.textContent.replace(/\s+/g, " ").trim() : "");
let fails = 0;
function check(cond, what) { if (cond) console.log("  ok   " + what); else { fails++; console.log("  FAIL " + what); } }
function step() { return +[...doc.querySelectorAll("#setup .screen")].find(s => s.classList.contains("on")).dataset.step; }
async function click(id) { const el = typeof id === "string" ? $(id) : id; if (!el) throw new Error("no element " + id); el.click(); await sleep(150); }
function mockBtn(label) { return [...doc.querySelectorAll("button")].find(b => b.textContent === label); }
async function wiggle(label, ms = 500) { const b = mockBtn(label); b.dispatchEvent(new window.MouseEvent("mousedown")); await sleep(ms); b.dispatchEvent(new window.MouseEvent("mouseup")); await sleep(150); }
const viewOn = () => [...doc.querySelectorAll("#stage .view")].find(v => v.classList.contains("on")).id;

(async () => {
  await sleep(600);
  console.log("screen 1 — found");
  check(!$("setup").classList.contains("hidden") && step() === 1, "opens on setup step 1 (fresh PC)");
  check(doc.querySelectorAll("#s1-list .dev").length === 2, "lists the 2 plugged-in controllers");
  const devs = window.__mock.devs;
  devs.forEach(d => { d.was = d.present; d.present = false; }); await click("s1-scan"); await sleep(200);
  check(!!$("s1-allow"), "hidden controllers: offers to let the app see them");
  devs[0].present = true; const askHide = window.pywebview.api.hidhide_status, hidden = await askHide(); window.pywebview.api.hidhide_status = async () => ({ ...hidden, cloak: true, hidden: ["HID\\VID_10F5&PID_7055\\2"], app_listed: devs[1].present });
  await click("s1-scan"); await sleep(200); check(/Missing one/.test(text($("s1-hint"))), "one found, another hidden: still offers it"); window.pywebview.api.hidhide_status = askHide;
  await click("s1-allow"); await sleep(300);
  check(doc.querySelectorAll("#s1-list .dev").length === 2 && !$("s1-allow"), "and finds them after that");
  check(!$("s1-next").disabled, "Continue enabled");
  check(/Xbox controller/.test(text($("s1-ignored"))), "the Xbox controller is listed as ignored");
  await click(doc.querySelector("#s1-ignored [data-use]")); await sleep(300);
  check(doc.querySelectorAll("#s1-list .dev").length === 3 && $("s1-ignored").classList.contains("hidden"), "Use it brings it in");
  await click(doc.querySelector('#s1-list [data-ignore^="045e"]')); await sleep(300);
  check(doc.querySelectorAll("#s1-list .dev").length === 2 && /Xbox/.test(text($("s1-ignored"))), "Ignore puts it back");
  await wiggle("wiggle A");
  await click("s1-next");

  console.log("screen 2 — name");
  check(step() === 2, "on step 2");
  check(/left hand/.test(text($("s2-h"))), "asks for the left hand first");
  check($("s2-yes").disabled, "That's it disabled until something moves");
  check(doc.querySelectorAll("#s2-list .dev").length === 2 && $("s2-skip").disabled, "ignored ones are not asked about; Ignore waits for a pick");
  await wiggle("wiggle B", 500);
  check(!$("s2-yes").disabled, "That's it enabled after B moved");
  await click("s2-yes"); await sleep(300);
  check(/right hand/.test(text($("s2-h"))), "now asks for the right hand");
  await wiggle("wiggle A", 500);
  await click("s2-yes"); await sleep(300);
  check(/All named/.test(text($("s2-h"))), "both named");
  await click("s2-next");

  console.log("screen 3 — teach");
  check(step() === 3, "on step 3");
  await sleep(400);
  check(doc.querySelectorAll("#s3-list .card").length === 2, "one card per device");
  const teach = [...doc.querySelectorAll("#s3-list button")].filter(b => b.textContent === "Teach");
  check(teach.length === 2, "two Teach buttons");
  await click(teach[0]); await sleep(400);
  check(/Hands off/.test(text(doc.querySelector("#s3-list .prompt"))), "calibration prompt shows");
  await click(mockBtn("cal ▶▶")); await sleep(500);
  const teach2 = [...doc.querySelectorAll("#s3-list button")].filter(b => b.textContent === "Teach");
  check(teach2.length === 1, "first device taught");
  await click(teach2[0]); await sleep(300); await click(mockBtn("cal ▶▶")); await sleep(500);
  check(!$("s3-next").disabled, "Continue enabled once both taught");
  await click("s3-next");

  console.log("screen 4 — game");
  check(step() === 4, "on step 4");
  await click(doc.querySelector("#s4-tiles .tile"));
  check(!$("s4-next").disabled, "Continue enabled after picking Elite");
  await click("s4-next"); await sleep(400);

  console.log("screen 5 — start from");
  check(step() === 5, "on step 5");
  check(/Elite Dangerous/.test(text($("s5-lead"))), "lead names the game");
  check(!$("s5-next").disabled, "Continue enabled (keep what I have)");
  await click("s5-next"); await sleep(2500);

  console.log("screen 6 — make it work");
  check(step() === 6, "on step 6");
  const states = [...doc.querySelectorAll("#s6-checks .tick")].map(t => t.className.replace("tick", "").trim());
  check(states.length === 4 && states.every(s => s === "ok"), "all four checks tick: " + states.join(","));
  await click("s6-next");

  console.log("screen 7 — done");
  check(step() === 7, "on step 7");
  await click("s7-home"); await sleep(600);

  console.log("app shell — home");
  check(!$("shell").classList.contains("hidden") && $("setup").classList.contains("hidden"), "shell shown, setup hidden");
  check(viewOn() === "v-home", "home view on");
  const page = (view, how) => { doc.querySelector(`.navbtn[data-view="${view}"]`).click(); if (how) doc.querySelector(`#ctl-how [data-how="${how}"]`).click(); return sleep(300); };
  const layouts = $("layouts"); window.HTMLDialogElement.prototype.showModal = function () { this.open = true; };
  window.HTMLDialogElement.prototype.close = function (v) { this.returnValue = v; this.open = false; this.dispatchEvent(new window.Event("close")); };
  check(doc.querySelectorAll(".navbtn").length === 4, "four pages in the menu");
  check(doc.querySelectorAll('#h-rows [id^="h-dev-"] .tick.ok').length === 2, "home: 2 controllers ready");
  check(/Saved to Elite/.test(text($("h-layout"))), "home: the layout is saved to the game");
  check(/Ready for Elite Dangerous/.test(text($("h-title"))) && !doc.querySelector("#h-rows .tick.bad"), "home: nothing to fix");
  check(!doc.querySelector(".msg"), "no stale 'waiting' note");
  await click(mockBtn("break vJoy")); await sleep(500);
  check(/One thing to fix/.test(text($("h-title"))) && !!$("h-vjoy").querySelector(".btn.primary"), "home: a broken driver shows, with one button for it");
  await click($("h-vjoy").querySelector(".btn")); await sleep(500); check(!doc.querySelector("#h-rows .tick.bad"), "and that button fixes it");

  console.log("controllers: list + the picked control");
  await page("controllers"); check(viewOn() === "v-controllers" && $("v-controllers").dataset.how === "three", "opens on the 3D model");
  check(doc.querySelectorAll("#devrows .devrow").length === 2 && !$("insp-empty").classList.contains("hidden"), "nothing picked: both controllers are listed");
  await page("controllers", "list");
  check(doc.querySelectorAll("#ctl-who button").length === 3, "both + 2 controllers to choose from");
  const rowsAll = doc.querySelectorAll("#edit tr[data-role]").length;
  await click(doc.querySelectorAll("#ctl-who button")[1]); await sleep(200);
  const rowsOne = doc.querySelectorAll("#edit tr[data-role]").length;
  check(rowsOne > 0 && rowsOne < rowsAll, `one controller filters rows: ${rowsOne} of ${rowsAll}`);
  $("lay-search").value = "twist"; $("lay-search").dispatchEvent(new window.Event("input")); await sleep(200);
  check(doc.querySelectorAll("#edit tr[data-role]").length === 3, "search narrows to the twist axis + its two ends");
  await click(doc.querySelector("#edit tr[data-role]")); await sleep(200);
  check(!$("insp").classList.contains("hidden") && /Stick twist/.test(text($("insp-title"))), "the panel shows the axis: " + text($("insp-title")));
  check($("insp-does").querySelectorAll("select").length === 1 && $("insp-halves").querySelectorAll("select").length === 2, "with a function picker, and one for each end");
  $("lay-search").value = ""; $("lay-search").dispatchEvent(new window.Event("input")); await click(doc.querySelectorAll("#ctl-who button")[0]);
  await click("insp-back"); check($("insp").classList.contains("hidden"), "back to all controllers");
  await wiggle("wiggle A", 900); check(/A · left cluster/.test(text($("insp-title"))) && /Right hand/.test(text($("insp-sub"))), "pressing a real button picks it: " + text($("insp-title")));
  check(!!doc.querySelector("#edit tr.sel"), "and marks its row");
  const firstSel = doc.querySelector("#edit select");
  firstSel.value = "HeadLookYawAxis"; firstSel.dispatchEvent(new window.Event("change")); await sleep(500);
  await page("home"); check(/different copy/.test(text($("h-layout"))) && $("h-layout").querySelectorAll("button").length === 2, "editing makes Home notice that the game's copy differs");

  console.log("layouts: any game");
  await click("lay-open"); await sleep(200);
  check(layouts.open && doc.querySelectorAll("#lay-list .layrow").length === 1 && $("this-game").disabled, "layouts open; an Elite layout stays Elite's");
  check([...doc.querySelectorAll("#game-list option")].some(o => o.value === "No Man's Sky"), "suggests the games on this PC");
  await click("lay-new"); $("new-game").value = "Some Tiny Space Game"; $("new-game").dispatchEvent(new window.Event("input"));
  check($("new-name").value === "Some Tiny Space Game", "the layout is named after the game");
  await click("new-ok"); await sleep(500);
  check(text($("lay-now")) === "Some Tiny Space Game" && !text($("lay-game")) && doc.querySelectorAll("#lay-list .layrow").length === 2, "a layout for a game nobody heard of");
  $("this-game").value = "Star Citizen"; $("this-game").dispatchEvent(new window.Event("change")); await sleep(400); check(text($("lay-game")) === "Star Citizen", "its game can be changed");
  await click("lay-close"); await page("controllers", "list");
  check(!doc.querySelector("#edit select") && doc.querySelectorAll("#edit input[data-k]").length > 40, "a game without a binds file: names to type instead of functions");
  const box = doc.querySelector('#edit input[data-k="LEFT.button.17"]'), was = box.value; box.value = "Horn"; box.dispatchEvent(new window.Event("change")); await sleep(300);
  check((await window.pywebview.api.overlay_state()).all.controls["LEFT.button.17"].text === "Horn", `a typed name is kept (was "${was}")`);
  await click(box.closest("tr")); check($("insp-does").querySelector("input").value === "Horn" && /vJoy \d, button 17/.test(text($("insp-sees"))), "the panel shows it, and what the game calls it");
  await click(doc.querySelector('#edit tr[data-kind="hat"]')); check($("insp-does").querySelectorAll("input").length === 4, "a hat has a name for each way");
  await click("lay-open"); await click([...doc.querySelectorAll("#lay-list .layrow")].find(b => !b.classList.contains("on"))); await sleep(400); check(text($("lay-now")) === "Elite Dangerous", "switching back"); await click("lay-close");

  console.log("settings");
  await page("settings"); await sleep(200);
  check(viewOn() === "v-settings" && text($("g-title")) === "Elite Dangerous", "settings on, with the game's own part");
  check(/This layout's files/.test(text($("g-kv"))) && /keeps its settings/.test(text($("g-kv"))), "plain-English file rows");
  check(!/Routing table/.test(text($("v-settings"))), "no 'routing table' jargon");
  await click("f-check"); await sleep(300);
  check(doc.querySelectorAll("#f-checks .tick.ok").length === 4, "check rows render");
  $("d-live").open = true; $("d-raw").open = true; await sleep(300);
  check(doc.querySelectorAll("#vout .vdev").length === 2, "virtual controllers: two blocks");
  check(doc.querySelectorAll("#raws .raw").length === 2, "raw signal for both");
  check(/allowed to see/.test(text($("hh-text"))), "hiding section explains state");

  console.log("overlay view");
  await page("overlay");
  check(viewOn() === "v-overlay" && $("ov-on").getAttribute("aria-checked") === "false", "overlay view on, overlay off");
  check(doc.querySelectorAll("#ov-fit .ovp").length === 2 && /Boost/.test(text($("ov-fit"))), "live preview shows both controllers");
  await click("ov-on"); check($("ov-on").getAttribute("aria-checked") === "true", "switches on");
  await click("ov-lock"); await sleep(600); check(/Lock in place/.test(text($("ov-lock"))), "unlock to move");
  $("ov-scale").value = "1.5"; $("ov-scale").dispatchEvent(new window.Event("input")); await sleep(300);
  check(text($("ov-scale-v")) === "150%", "size slider");
  await click(doc.querySelector('#v-overlay [data-flag="minor"]')); check(doc.querySelector('#v-overlay [data-flag="minor"]').getAttribute("aria-checked") === "false", "second jobs off");
  await click(doc.querySelectorAll("#ov-fit .ovc")[0]); $("namer-rows").querySelector("input").value = "Pew pew"; $("namer").close("ok"); await sleep(300);
  check(/Pew pew/.test(text(doc.querySelectorAll("#ov-fit .ovc")[0])), "a name typed by hand shows");

  console.log("photo map");
  const PIC = "data:image/jpeg;base64,/9j/2wBD";
  window.Image = class { set src(v) { this.naturalWidth = 1000; this.naturalHeight = 750; setTimeout(() => this.onload && this.onload(), 0); } };
  await page("controllers", "photo");
  check($("v-controllers").dataset.how === "photo" && /Add a photo of your/.test(text($("ph-stage"))), "asks for a photo first");
  check(!!$("ph-model"), "offers the 3D model for a VelocityOne"); await click("ph-model"); await sleep(100);
  check(/can't show 3D/.test(text(doc.querySelector(".msg"))) && !$("ph-stage").querySelector("image"), "says so when there are no graphics");
  await window.pywebview.api.device_map_save("LEFT", [], PIC); await page("controllers", "photo");
  check(!!$("ph-stage").querySelector("image") && /Mark buttons/.test(text($("ph-edit"))), "the photo shows");
  await click("ph-edit"); await sleep(300);
  check(/Press a button on your/.test(text($("ph-ask"))), "marking asks for a button");
  await wiggle("wiggle B", 2500);
  check(/Now click it in the photo/.test(text($("ph-ask"))), "a press is noticed: " + text($("ph-ask")));
  const tap = async (x, y) => { const box = $("ph-stage").querySelector("svg").getAttribute("viewBox").split(" ").slice(2); for (const t of ["pointerdown", "pointerup"]) { const e = new window.MouseEvent(t, { clientX: x * box[0], clientY: y * box[1], bubbles: true }); $("ph-stage")["on" + t](e); } await sleep(150); };
  await tap(.2, .4);
  const pickOne = async v => { $("ph-pick").value = v; $("ph-pick").dispatchEvent(new window.Event("change")); await sleep(50); };
  await pickOne("hat.1"); await tap(.7, .26);
  let map = await window.pywebview.api.device_map("LEFT");
  check(map.spots.length === 2 && Math.abs(map.spots[0].x - .2) < .001 && Math.abs(map.spots[0].y - .4) < .001, "two marks, where they were clicked");
  await pickOne("button.16"); await tap(.703, .263); map = await window.pywebview.api.device_map("LEFT");
  check(map.spots.length === 2 && map.spots[1].controls.length === 2, "clicking an existing mark adds to it");
  await click("ph-undo"); map = await window.pywebview.api.device_map("LEFT"); check(map.spots[1].controls.length === 1, "undo");
  await tap(.7, .26); check($("ph-spot").open, "clicking a mark opens it"); $("ph-spot-name").value = "Big hat"; $("ph-spot").close("ok"); await sleep(150);
  map = await window.pywebview.api.device_map("LEFT"); check(map.spots[1].name === "Big hat", "and renames it");
  await click("ph-edit"); check(/Noise/.test(text($("ph-stage"))), "live view shows what the hat does in the game");
  await tap(.7, .26); check(/hat/i.test(text($("insp-title"))) && !$("ph-spot").open, "clicking a mark now picks that control: " + text($("insp-title")));
  await click(doc.querySelector('#ph-names [data-n="parts"]')); check(/hat up/.test(text($("ph-stage"))), "or what the parts are called");
  await click(doc.querySelectorAll("#ctl-who button")[1]); await sleep(300); check(!!$("ph-twin"), "the other stick can use the same photo");
  await click("ph-twin"); await sleep(300); check(!!$("ph-stage").querySelector("image"), "and does");

  console.log("3D view");
  await page("controllers", "three");
  check($("v-controllers").dataset.how === "three" && /can't show 3D/.test(text($("three-msg"))), "no graphics here, so it says so instead of breaking");
  const lean = (axes, inverted = []) => window.BindStudio3D.lean({ axes, inverted });
  check(lean({ 2: -1 }).x < 0 && lean({ 2: 1 }).x > 0, "3D: pushing the stick forward (the low end) tips the model away, pulling tips it back");
  check(lean({ 2: 1 }, [2]).x < 0, "3D: still right when the layout counts that axis the other way round");
  check(lean({ 1: 1 }).z < 0 && lean({ 3: 1 }).y < 0 && lean({ 6: 1 }).lever(6) < 0, "3D: right is right, clockwise is clockwise, a lever pushed up goes up");

  console.log("updates");
  await page("settings");
  check($("upd").classList.contains("hidden") && /newest version, 1\.2\.1/.test(text($("up-text"))), "nothing new: no card, and Settings says so");
  check(text($("ver-have")) === "v1.2.1" && text($("ver-state")) === "Up to date" && !/\.$/.test(text($("up-more"))), "the version and its state are at the bottom left");
  await click("up-check"); await sleep(300);
  check(!$("upd").classList.contains("hidden") && /1\.3\.0 is out/.test(text($("upd"))), "a new version shows a card on every page"); check(text($("ver-state")) === "Update available", "and the corner says so");
  await click("up-tests"); await sleep(200); check($("up-tests").getAttribute("aria-checked") === "true", "test versions can be switched on");
  await click(doc.querySelector("#upd .primary")); await sleep(300); check(/Downloading, 40%/.test(text($("upd"))), "Update shows how far the download is"); check(text($("ver-state")) === "Updating…", "and the corner too");
  Object.assign(window.MOCK_UPDATE, { state: "idle", error: "Nothing was changed." }); await sleep(400);
  check(/Nothing was changed/.test(text($("upd"))) && /Try again/.test(text($("upd"))), "a failed update says why and can be tried again");

  console.log("remove a controller");
  await page("controllers", "list"); await click("insp-back"); window.confirm = () => true;
  const before = doc.querySelectorAll("#devrows .devrow").length;
  await click("ignore-xbox"); check(window.__mock.ignoreXbox === false && $("ignore-xbox").getAttribute("aria-checked") === "false" && !/Xbox/.test(text($("dev-ignored"))), "Xbox controllers can be let in");
  await click("ignore-xbox"); check(window.__mock.ignoreXbox === true && /Xbox/.test(text($("dev-ignored"))), "and ignored again");
  await click(doc.querySelector("#devrows [data-remove]")); await sleep(700);
  check(doc.querySelectorAll("#devrows .devrow").length === before - 1 && /VelocityOne/.test(text($("dev-ignored"))), "Remove takes it off the list and under Ignored");
  check(!!window.__mock.unhidden, "and asks HidHide to show it to games again");

  console.log("theme + set up again");
  $("theme").value = "dark"; $("theme").dispatchEvent(new window.Event("change"));
  check(doc.documentElement.getAttribute("data-theme") === "dark", "dark theme stamps the root");
  $("theme").value = "system"; $("theme").dispatchEvent(new window.Event("change"));
  check(!doc.documentElement.hasAttribute("data-theme"), "system theme clears it");
  await click("nav-setup"); await sleep(300);
  check(!$("setup").classList.contains("hidden") && step() === 1, "Set up again re-enters at step 1");

  console.log("\n" + (fails ? `${fails} FAILED` : "all ok") + (errors.length ? "\nscript errors:\n  " + errors.join("\n  ") : "\nno script errors"));
  process.exit(fails || errors.length ? 1 : 0);
})().catch(e => { console.log("CRASH", e.stack || e); console.log(errors.join("\n")); process.exit(2); });
