# How Bind Studio works, and the config tool

Two things in one repo:

- **`hosas/` — the config tool.** Joins your Joystick Gremlin profile with your
  Elite Dangerous binds file, validates, diffs, searches, generates. Standard
  library only. Everything below this section is about it.
- **`bindstudio/` — the app.** A native Windows window that reads the physical
  sticks itself, feeds vJoy, and shows live inputs — using the *same* Gremlin
  profile as its routing table. With it on, Joystick Gremlin does not need to
  run. With it off, Gremlin can have the sticks back.

## The app

```
pip install pywebview hidapi
python -m bindstudio
```

Most controllers describe themselves over USB, and the app reads that when it
sees one for the first time (`bindstudio/engine/descriptor.py`), so they work
without any teaching, with the same button numbers Windows shows. Names come
from `bindstudio/known.json`. A layout you taught always wins over this.

**Photo maps** live in `bindstudio/devices/maps/<ROLE>/`: `photo.jpg` and
`map.json`. A mark remembers the place of the control in the raw report, not
its number, so teaching a new order doesn't break the map. A shared
`.bindstudio-device` file is a zip with both, plus the layout and the names. It
has no serial number in it, and the photo's location data is removed.

To teach a controller yourself: **Calibrate** (a couple of minutes — move each axis, push
the hat four ways, tap the buttons). That teaches the app where every control
lives in the stick's raw report and saves it to
`bindstudio/layouts/velocityone.json`. Both sticks are the same model, so one
calibration serves both. Two rules the wizard states as it goes:

- **Axes: the direction you push first is +.** It asks for forward / right /
  clockwise first. HID sticks usually report "forward" as the *low* value,
  which is why an uncalibrated thumbstick reads − when pushed up.
- **Buttons: the order you tap is the numbering.** First tap = button 1. Tap
  them in the order printed on the stick's legend and the numbers match the
  legend, regardless of the VelocityOne's orientation setting (which
  otherwise renumbers the base clusters 1–4 ↔ 5–8 per stick).
- **Each stick keeps its own layout** (`layouts/velocityone-LEFT.json`,
  `-RIGHT.json`). Same model, but the orientation setting puts the left
  cluster on different report bits per stick, so one shared numbering can
  never be legend-order on both. A stick without its own file borrows the
  shared `velocityone.json`; the Live panel says so — tap that stick's
  buttons once to give it its own.

Relearning later never changes what the game does: if an axis's polarity
flips, Elite's `Inverted` flag on whatever it drives is flipped with it; if a
button number moves to a different physical button, its routes and labels
move with it. You get the numbers you want; the game keeps flying the same.

Then flip **ENGINE ON**. The Live panel shows every axis value, button and
hat on both sticks; the vJoy panel shows what is being written. Elite sees
exactly what it saw with Gremlin, because the routing table *is* the Gremlin
profile.

Two things the app cannot get around:

- **HidHide.** With the cloak on, the app cannot see the sticks (nor can
  anything else that isn't whitelisted — that is HidHide's job). Either untick
  *Enable device hiding* while using the app, or whitelist the Python that
  runs it. HidHide matches the **process image**, never a `.py` file. Store
  Python's visible `python.exe` is a 0 KB alias, but the real image can be
  whitelisted: Task Manager › Details › right-click `python3.11.exe` › Open
  file location → `C:\Program Files\WindowsApps\PythonSoftwareFoundation
  .Python.3.11_<build>_x64__qbz5n2kfra8p0\python3.11.exe`. That path changes
  whenever the Store updates Python; `build-exe.cmd` gives you a
  `BindStudio.exe` that stays put. Hide only the physical sticks in HidHide's
  Devices tab, never the vJoy devices, and re-plug the sticks after changing
  the cloak.
- **One writer.** vJoy lets one process own a device. If Gremlin is running,
  ENGINE ON reports *busy* — close Gremlin, or toggle the engine off to hand
  the sticks back.

**Profiles.** The top panel is a profile picker. A profile is one folder
under `profiles/` — the routing table (`routing.xml`, a Gremlin profile),
the game's binds file for games that have one, and `profile.json` saying
which game and where it reads binds from. *New* starts a profile for another
game from the current stick routing (Elite: keep or empty the game bindings;
other games: routing-only — the game sees vJoy directly, bind inside the
game). *Clone* and *Rename* keep Elite's preset name equal to the filename,
as Elite requires. *Delete* moves the folder to `profiles/_archive/`.
**Save to game** copies the binds file into the game's folder (the previous
copy is kept as `.bak`) and the status tag tells you whether the game has this
exact version, an older one, or none. The first run turns `examples/` into a
profile called **HOSAS** — the preset Elite already knows.

**Two vJoy devices, one per stick.** Elite's limits are per device: 8 axes
(there is no name for a ninth) and 32 buttons. Both sticks through one vJoy
device means 16 physical axes fighting for 8 slots and 48 buttons for 32.
**Split: one device per stick** in the vJoy panel rewrites the profile so
RIGHT → vJoy 1 and LEFT → vJoy 2, numbered 1:1 with the physical controls
(thumb X is `Joy_RXAxis`, button 7 is `Joy_7`, on that stick's device),
routes every axis and hat, and writes `DeviceIndex` into the binds so Elite
knows which device is which. **Set up vJoy…** configures both devices with
vJoy's own `vJoyConfig.exe` (Windows asks for admin): device 2 gets one POV
instead of two so Elite never mistakes the two for twins. If the game ends up
with the sticks the wrong way round, **Swap Elite indices** flips which device
is DeviceIndex 0 and rewrites the binds. Forking vJoy would not lift the
8-axis wall — it is DirectInput's, not vJoy's — and would need a signed
kernel driver.

**Adding a throttle, wheel or pedals.** The *Devices* panel lists every
game controller this PC has shown the app, remembered by USB vendor/product
id and serial in `bindstudio/devices/registry.json` — the identity that
survives reboots and port changes. Plug the new thing in, *Scan*, give it a
role name (THROTTLE, WHEEL, PEDALS…), *Add as role*: `hosas.toml` gets a
`[[devices]]` block with its ids and the next vJoy device, the Live panel
grows a column for it, and *Calibrate THROTTLE* teaches the app its report
layout the same way as the sticks. Enable that vJoy device in vJoyConf.

**Editing from the app.** The *Bindings* panel lists every routed control
with its game function. Pick a different function from the dropdown, tick
*Inv* to invert an axis in the game, or hit *Move…* and **press the control
you want it on** — either stick. Each edit rewrites the routing table and the
binds file together (timestamped backups in the profile's `archive/`) and the
engine reloads. A function can only live on one control: assigning it
somewhere new takes it off the old one. Remember to *Save to game* after.

**Recalibrating one control.** Click an axis row, the hat, or the button grid
in the Live panel to relearn just that control; nothing else is touched.

**Wheels with no ends.** A trim wheel that scrolls forever has no position,
only movement. During calibration, scroll it steadily one way for a couple of
seconds: if its value rolls over, the app marks it **∞ endless** and drives
its vJoy axis by *movement* — scroll up, the axis climbs; scroll down, it
falls; it clamps at the ends like a throttle. That is Gremlin's
`axis-mode = relative`, and the generated profile says so. If the wheel
instead stops at some arbitrary top and bottom, scroll all the way to each
stop and it is learned as an ordinary axis between them.

What the app does *not* do yet: Gremlin modes / shift layers, response
curves, macros. It is the pass-through case, which is what this setup uses.

---

# The config tool

Joins your Joystick Gremlin profile with your Elite Dangerous binds file so
you can see the whole chain in one place:

```
RIGHT stick physical button 18  ->  vJoy button 12  ->  PrimaryFire
LEFT  stick axis 1              ->  vJoy X          ->  LateralThrust
RIGHT stick hat up              ->  Joy_POV1Up      ->  IncreaseEnginesPower
```

Neither file can produce that on its own. Elite only knows `Joy_12`; Gremlin
only knows that physical 18 goes to virtual 12. The join happens on the vJoy
input, which is why both files have to be read together.

No installation, no dependencies. Python 3.9 or newer.

## Starting it

### Step 1 — move the folder somewhere normal. This matters.

Copy the whole `hosas_tool` folder to somewhere like `Documents` or your
desktop first.

If it is still sitting under `AppData\Local\Packages\...`, that is an app's
sandbox. Windows marks every file in there as having come from the internet
and refuses to run scripts from it — you get *"These files can't be opened —
your Internet security settings prevented one or more files from being
opened."* Nothing is wrong with the file; Windows will not run it from that
location. Moving the folder fixes it.

If a file still refuses to open after moving it: right-click it →
**Properties** → tick **Unblock** → OK. (Do not change your Internet security
settings; unblocking the one file is the correct fix.)

### Step 2 — open it

**Double-click `start-hosas.cmd`.** It opens the window and stays open if
anything goes wrong, so you can read the error rather than watch a console
flash past.

`hosas_gui.pyw` also works and opens with no console at all — but it has
nowhere to print, so it reports problems in a message box instead.

If the window does not appear, double-click **`check-setup.cmd`**. It reports
which Python you have, whether `tkinter` is installed, and whether a window
can actually be created, then waits so you can read the answer. The usual
culprit is a Python built without tkinter (Microsoft Store Python and some
conda environments ship without it); reinstall from python.org with
*tcl/tk and IDLE* ticked.

From a terminal — never affected by any of the above:

```
python hosas.py                # opens the window
python hosas.py show           # the table, in the terminal
python hosas.py env            # what check-setup.cmd runs
```

---

## Commands

Every command takes `--gremlin/-g` and `--binds/-b`. Leave either out and a
file picker opens for it.

| Command | What it does |
|---|---|
| `show` | the joined view. `-f chain\|csv\|json` for other formats |
| `orphans` | wasted inputs and dead binds, both directions |
| `validate` | every check, exit code 1 if anything is an error |
| `diff --old A --new B [-b binds]` | which bindings a renumber just broke |
| `search <words>` | look up a control or a function from either end |
| `doctor` | checks the Elite Bindings *folder* for preset collisions |
| `export -o mapping.toml` | write the joined mapping out as one editable file |
| `generate --mapping mapping.toml` | write both config files back |
| `selftest` | round-trip both formats, prove nothing is lost |
| `env` | which Python, is tkinter there, can a window open |

### The one that matters: `diff`

Insert a button in Gremlin and every vJoy number after it shifts by one.
Elite still holds the old numbers, so every bind below the insertion point now
fires the wrong thing — silently, and it all still looks correct in the
controls menu. Pass the old profile, the new profile and your binds:

```
python hosas.py diff --old old-profile.xml --new profile.xml -b HOSAS.3.0.binds
```

```
Elite bindings that changed meaning (3) - THESE ARE NOW WRONG:
  PrimaryFire                  Joy_12         [changed hands]
      was driven by RIGHT button 18
      now driven by RIGHT button 17
  EjectAllCargo                Joy_5          [now dead]
      was driven by RIGHT button 5
      now driven by nothing
```

Try it now against the bundled before/after pair:

```
python hosas.py diff --old examples/HOSAS-EliteDangerous.xml \
                     --new examples/HOSAS-renumbered.xml \
                     -b examples/FlightStick-Dual.binds
```

### Search

```
python hosas.py search left trigger
python hosas.py search what do I press to deploy hardpoints
```

Matching splits `DeployHardpointToggle` into words, ignores filler words, and
tolerates plurals, so both directions work in plain English.

---

## What it checks

Errors (these will bite):

- **more than 8 axes on a vJoy device** — there are exactly eight: X, Y, Z,
  Rx, Ry, Rz, Slider, Dial. Two sticks have 16 physical axes and only 8 can be
  routed. A 9th assignment is rejected with a message instead of being
  silently dropped by vJoy.
- **more than one vJoy device targeted** — both report to Elite as "vJoy" and
  get merged again, which is the original bug. Single device only, by design.
- **two physical inputs driving one vJoy input** — they fight each other.
- **physical input outside the device's real range** (1–24 buttons, 1–8 axes
  for the VelocityOne).
- **hat mapped to a POV index beyond what vJoy is configured for.**
- **dead binds** — Elite references a vJoy input Gremlin never populates.
  These look fine in the menu and do nothing when pressed.
- **PresetName not matching the filename** — Elite ignores the preset.
- **two files in the Bindings folder sharing a PresetName** — this stops Elite
  saving control changes at all, with no error shown.
- **duplicate function elements** in the binds file.

Warnings:

- **buttons above 32** — Elite reliably reads only the first 32.
- **one vJoy key bound to two functions** that can be live at the same time.
- **bindings referencing a device that is not present** — a missing device at
  launch can make Elite drop the whole preset.

Notes: wasted inputs (mapped but bound to nothing), hats with unbound
directions, devices missing from `hosas.toml`.

---

## Write mode

Read-only is the default and the safe path. When you want to edit the mapping
in one place instead of two:

```
python hosas.py export -o mapping.toml          # from your live files
# edit mapping.toml
python hosas.py generate --mapping mapping.toml \
    --gremlin-out profile.xml \
    --binds-out HOSAS.3.0.binds \
    --binds examples/FlightStick-Dual.binds     # template to edit
```

Generation refuses to write if validation finds an error, unless you pass
`--force`.

Two deliberate choices:

- **The binds file is edited, never rebuilt.** A `.binds` file that loses
  elements Elite expects is discarded wholesale, silently. So generation
  copies your existing file and changes only the bindings it manages, clearing
  stale vJoy binds so a renumber cannot leave one behind. That is why
  `--binds-out` needs a template.
- **The Gremlin profile is written from scratch**, with the seven top-level
  nodes in the required order (`inputs, settings, logical-device, library,
  modes, scripts, devices`), the `<name>` property tag, and fresh UUIDs
  linking each `root` action to its `map-to-vjoy` action. The writer refuses
  to emit a profile whose top-level order is wrong rather than let Gremlin die
  on "Missing settings node in profile".

---

## hosas.toml

Optional, and **not** a second copy of the mapping — the mapping is always
read live from the two real files. It only holds what neither file knows:

- which GUID is LEFT and which is RIGHT (they are identical sticks; the GUID
  is the only difference, which is the whole reason for the vJoy routing)
- friendly names for physical controls, so search works in English
- real input counts per device, and how many buttons/POVs vJoy is configured
  with

The axis names in the shipped file are exact. The button names follow the
VelocityOne panel legend (B1–B4 and B5–B8 are the two four-button clusters,
B16–B17 the microswitches), but buttons 15–18 are marked `(confirm)` because
the published legend does not pin those numbers down. Press each one with
Gremlin's input viewer open and correct the names. Nothing but the labels
depends on them.

---

## Layout

```
start-hosas.cmd     double-click this
check-setup.cmd     double-click this if the window will not open
hosas_gui.pyw       double-click alternative, no console window
hosas.py            launcher
hosas.toml          roles, labels, device limits
run_tests.py        the test suite
hosas/
  model.py          physical input, vJoy target, Elite binding, key parsing
  gremlin.py        Gremlin profile v14 read + write
  binds.py          Elite .binds read + template-preserving write
  join.py           the chain, wasted inputs, dead binds
  validate.py       the rules above
  diff.py           old vs new profile, and the Elite impact
  search.py         both-directions lookup
  doctor.py         Bindings folder checks
  generate.py       mapping.toml export/import, file generation
  report.py         tables, CSV, JSON
  cli.py / gui.py   interfaces
  selftest.py       round-trip proof
  _minitoml.py      tiny TOML reader for Python < 3.11 (keeps deps at zero)
examples/           your real profile and binds, plus a renumbered profile
```

## Tests

```
python run_tests.py
```

90 tests. The ones worth knowing about cover the failures that are silent in
the real system: the 9th axis, renumbering, duplicate preset names, one root
action fanning out to two vJoy inputs, an axis half bound as a button
(`Joy_XAxis_Pos`), a profile with a missing `<settings>` node or out-of-order
top-level nodes, and any write that would lose an element from a `.binds`
file or emit two `<action>` elements sharing an id.

`python hosas.py selftest` runs the same round-trip proof against your live
files: parse both, join, regenerate both, reparse, and check that no mapping
was lost, invented or duplicated anywhere in the loop.
