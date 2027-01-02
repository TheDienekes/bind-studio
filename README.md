<p align="center"><img src="assets/icon-256.png" width="128" alt="Bindy, the Bind Studio joystick"></p>
<h1 align="center">Bind Studio</h1>
<p align="center">Every button, where you want it.</p>

Bind Studio is a Windows app for flight sticks, throttles, wheels, pedals and button boxes. It recognises your controllers, feeds them to the game as one tidy virtual controller each, and shows you what every button does.

![The 3D view](docs/3d-view.png)

## What it does

- **Setup that walks you through it.** Plug in, wiggle, name, done.
- **Works with almost any controller.** It asks the controller itself what buttons, axes and hats it has. It knows the names of about 1,000 models, and the button names for most of them.
- **Photo map.** Take a photo of your controller, press each button and click where it is. From then on the photo lights up as you play and shows what every button does. The VelocityOne Flightstick needs no photo: its 3D model is ready with everything marked. Share the map as a file with anyone who has the same model.
- **Overlay.** Your button names on top of the game, lighting up as you press. Change the size, colours, transparency and place. In Star Citizen it updates while you bind: change a bind in the game and the overlay shows it within seconds.
- **3D view.** A model of your stick with every name on it. It moves when yours does. (Turtle Beach VelocityOne Flightstick so far.)
- **Any game.** Make a layout for each game: pick one Bind Studio found on your PC, or type any name. Copy, rename, share as a file.
- **Leaves alone what you don't want.** Ignore any controller, or remove one you added: games then see it directly again, and its buttons are kept in case it comes back. Xbox controllers are ignored from the start, because most games read them by themselves. One switch lets them in.
- **One place for your controllers.** See them in 3D, on a photo or as a list. Press a button and it shows what that button does, so you can change it.
- **Elite Dangerous.** Bind Studio writes its binds. Change binds in the app and save them to the game.
- **Star Citizen.** Reads your binds to name every button, and follows along when you change them in the game. It never writes to the game's files.
- **Every other game.** Bind the buttons in the game, then type their names once. They show in 3D, on the photo and on the overlay.

![The overlay page](docs/overlay.png)

## Install

Download the newest `BindStudio-Setup` from [Releases](https://github.com/TheDienekes/bind-studio/releases/latest) and run it. It works on Windows 10 and 11 (64-bit), brings everything along and leaves alone what you already have:

- [vJoy](https://github.com/jshafer817/vJoy), the virtual controller the game sees
- [HidHide](https://github.com/nefarius/HidHide), which hides the real sticks so the game doesn't see them twice. The installer puts Bind Studio on its allowed list
- Microsoft's WebView2, which draws the window

Bind Studio looks for a new version once a day and shows an Update button when there is one. Nothing is installed until you press it. It checks the download against the checksum on GitHub, and your layouts stay. You can switch the looking off, or ask for test versions, under Settings. Version 1.2.1 and older can't do this, so get the newer one by hand once.

Windows may warn that the installer is from an unknown publisher, because it isn't signed. Your layouts live in `%LOCALAPPDATA%\BindStudio` and stay there if you uninstall.

## The overlay

| Key | What happens |
|---|---|
| Scroll Lock | hide or show |
| Shift + Scroll Lock | unlock it so you can drag it, or lock it again |

It is an ordinary see-through window. It doesn't touch the game's files, memory or input. It works in borderless and windowed mode, and in some fullscreen games too, Star Citizen for one. If it doesn't show, switch the game to borderless. Star Citizen only writes down binds you changed, so a control still on the game's default can be blank: click it in Bind Studio and type a name.

## Build it yourself

You need Windows 10 or 11, Python 3.11 or newer and [Inno Setup 6](https://jrsoftware.org/isdl.php).

```
pip install -r requirements.txt
build-overlay.cmd                 the overlay window (uses the C# compiler in Windows)
python -m bindstudio.studio       run from source
python run_tests.py               the tests
build-installer.cmd               one installer in dist\
```

The 3D view is in `viewer3d/`. After a change there: `npm install`, then `npm run build`.

| Folder | What's in it |
|---|---|
| `bindstudio/` | the app: engine, devices, layouts, overlay, Star Citizen reader |
| `bindstudio/studio/` | the window (one HTML page) |
| `overlay/` | the overlay window (C#) |
| `tools/make-known.py` | builds the list of known controllers from open databases |
| `viewer3d/` | the 3D stick (three.js) |
| `hosas/` | reads and writes Joystick Gremlin profiles and Elite binds |
| `installer/` | the installer |

More detail: [docs/HOW-IT-WORKS.md](docs/HOW-IT-WORKS.md).

## Something wrong, or a controller it doesn't know?

[Open an issue](https://github.com/TheDienekes/bind-studio/issues). Say which controller and game you use, and add a screenshot if you can.

## Licence

[MIT](LICENSE). The other people's work it uses is listed in [installer/THIRD-PARTY.txt](installer/THIRD-PARTY.txt).

Bind Studio is a fan-made tool. It isn't connected to Turtle Beach, Cloud Imperium Games or Frontier Developments.
