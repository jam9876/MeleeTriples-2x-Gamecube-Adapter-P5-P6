# GameCube Adapter to Xbox

Play Triples (3v3) in Melee Unlocked with two GameCube controller adapters on one Windows PC.

Melee Unlocked reads one adapter itself, for Players 1-4. This app turns the controllers on the second
adapter into Xbox (XInput) controllers, for Players 5 and 6. It also works with any other game that
takes Xbox controllers.

Works with WUP-028 adapters and compatible ones (such as Mayflash) in **Wii U mode**.

## Use

1. Open the app and press **Use as Xbox controllers** on the adapter you want. Each
   adapter shows its four ports: green is plugged in, yellow is a button being held.
2. Then start Melee Unlocked (or your game).

**Which adapter to convert:** Melee Unlocked only tries the first adapter in Windows' list, and doesn't
fall back to the other one if that is taken. With two adapters plugged in, the app labels them: plug
Players 1-4 into the one marked for Melee Unlocked, and convert the other for Players 5 and 6. An adapter
with a built-in serial number can stay first whichever USB port it's in.

Melee Unlocked 1.0.77 and later can also read a second adapter by itself for Players 5 and 6, without this app.
3. Press **Stop** or close the app to end; the Xbox controllers disappear. When you click the X, it asks
   whether to close or to keep running in the tray.

Windows allows four Xbox controllers at a time. Rumble is not passed on.

| GameCube | Xbox |
| --- | --- |
| A, B, X, Y, Start, D-pad | the same |
| Z | RB |
| L, R | LT, RT (the click counts as fully pulled) |
| Stick, C-stick | left stick, right stick |

If a stick or trigger acts up, let go of everything, then hold X + Y + Start for 3 seconds.

## Get it running

Run `GameCubeXboxSetup.exe`. It installs the app, a Start menu entry (and a Desktop shortcut if you want one), and Python and the Xbox controller
driver if they're missing. It lists each program first. The app goes
into `%LOCALAPPDATA%\Programs`, unless you pick another place. An update goes where the app already is. To remove it, use Windows Settings > Apps;
it asks which of the other programs and drivers to remove too.
For a silent install: `GameCubeXboxSetup.exe /quiet [/desktop] [/dir FOLDER]`. If anything still has to be set up, the app shows the next step with a button for it.

## Problems

**Report a problem** in the app makes a text file in the app's folder (or on the Desktop, if you tick that), without
the user's name, to read through and send. The app never sends anything by itself. Errors and crashes are logged in the `logs`
folder next to the app, and the report includes them.

## What it needs

The setup file can carry all of these.

- **Python 3** (the app itself uses no extra packages)
- **ViGEmBus**, the driver that creates the Xbox controllers
- **WinUSB** on each adapter, installed once with Zadig
- **HIDUSBF**, optional, for polling faster than the usual 125 times a second. The window shows how
  many times a second each adapter answers and how many of those answers carry new data. Set both
  adapters to 1000: some answer less often than they are asked (one tested adapter manages 500,
  another about 720), and asking more often still gets each update sooner. Two adapters with the same
  serial number can swap saved rates when replugged, so use the same rate on both. The rate you set is
  checkmarked and becomes that adapter's default, which the app brings back when it opens.

## Files

| Path | What it is |
| --- | --- |
| `app/gamecube_xbox.py` | Reads the adapter and feeds the Xbox controllers |
| `app/xbox_gui.pyw` | The window |
| `app/set_polling.py` | Sets one adapter's polling rate through HIDUSBF |
| `app/remove_drivers.py` | Takes out the HIDUSBF and WinUSB drivers when uninstalling |
| `app/report.py` | Makes the problem report |
| `app/tray.py` | The icon by the clock |
| `app/CREDITS.txt` | Who made the programs it comes with |
| `app/icon.ico` | The app's icon, drawn by `setup/make_icon.ps1` |
| `app/xbox_launcher.cs` | Source of the small `.exe` that opens the window |
| `setup/` | Builds the installer |
| `tests/test_xbox.py` | Checks that need no hardware: `py tests/test_xbox.py app/gamecube_xbox.py` |

## Build the installer

Third-party files are not stored here. Put them in `app/`:

- `ViGEmClient.dll` and `ViGEmBusSetup_x64.msi`, from the `vgamepad` package on PyPI
- optional: `hidusbf.zip` from https://github.com/LordOfMice/hidusbf
- optional: `zadig-2.9.exe` from https://zadig.akeo.ie
- optional: the python.org Windows installer, in `app/offline/`

Set `VERSION` in `app/xbox_gui.pyw`, then, from this folder in a command prompt:

```
py setup\build.py
```

## Credits

The setup file can carry these, all unmodified:

- [HIDUSBF](https://github.com/LordOfMice/hidusbf) by LordOfMice (SweetLow). The author has put the
  binaries in the public domain and allows bundling them unmodified
  ([issue 407](https://github.com/LordOfMice/hidusbf/issues/407)).
- [ViGEmBus](https://github.com/nefarius/ViGEmBus) by Nefarius, with the client library as packaged in
  [vgamepad](https://pypi.org/project/vgamepad/).
- [Zadig](https://zadig.akeo.ie) by Akeo Consulting; source code at
  [pbatard/libwdi](https://github.com/pbatard/libwdi).
- [Python](https://www.python.org) by the Python Software Foundation.

They belong to their authors and keep their own licenses.

Not affiliated with Melee Unlocked or Nintendo. No game files are included.
