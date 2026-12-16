"""A small window for the Xbox controller mode: one button per GameCube adapter (Wii U mode).

Press an adapter's button and every controller plugged into it becomes an Xbox controller that
any game can use. The other adapter is left alone for another program. The converting itself
is done by gamecube_xbox.py, started here as its own program so this window can never
slow it down.
"""
import faulthandler
import importlib.util
import json
import os
import queue
import subprocess
import sys
import ctypes
import threading
import time
import traceback
import zipfile
import webbrowser
import winreg
import tkinter as tk
from tkinter import messagebox

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(HERE, "gamecube_xbox.py")
NO_WINDOW = 0x08000000
LOOK_EVERY_MS = 1000
NL = chr(10)
GUIDE = "#2b4a7a"
TITLE = "GameCube adapter as Xbox controllers"
VERSION = "1.0.0"
ICON = os.path.join(HERE, "icon.ico")
POLLING_LOG = os.path.join(HERE, "polling.log")
# Settings live with the user's other app data, not in the program's folder.
DATA = os.path.join(os.environ.get("LOCALAPPDATA") or HERE, "GameCubeAdapterToXbox")
LOGS = os.path.join(HERE, "logs")                   # next to the program, easy to find
ERROR_LOG = os.path.join(LOGS, "errors.log")
CRASH_LOG = os.path.join(LOGS, "crash.log")         # when the whole program goes down, written as it happens
LAST_CRASH = os.path.join(LOGS, "last-crash.log")   # the one before this start
OLD_DEFAULTS = os.path.join(HERE, "polling_defaults.json")  # where versions before 1.0 kept them
DEFAULTS = os.path.join(DATA, "polling_defaults.json")      # adapter ID -> the rate last set on it
RATE_OF = {1: "1000", 2: "500", 4: "250", 8: "125"}         # milliseconds between polls -> rate
EMPTY = "#3a3d47"
PROJECT_PAGE = "https://github.com/jam9876/MeleeTriples-2x-Gamecube-Adapter-P5-P6"
HIDUSBF_PAGE = "https://github.com/LordOfMice/hidusbf"
BG, CARD, LIVE, TEXT, DIM = "#1e1f24", "#2b2d35", "#1f4d2e", "#f2f2f2", "#a8abb5"


def load_script():
    spec = importlib.util.spec_from_file_location("gamecube_xbox", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def load_defaults():
    for path in (DEFAULTS, OLD_DEFAULTS):
        try:
            with open(path, encoding="utf-8") as f:
                return {str(k): str(v) for k, v in json.load(f).items() if str(v) in RATE_OF.values()}
        except (OSError, ValueError, AttributeError):
            pass
    return {}


def log_error():
    """This program has no console, so an unexpected error goes into a file."""
    try:
        os.makedirs(LOGS, exist_ok=True)
        if os.path.exists(ERROR_LOG) and os.path.getsize(ERROR_LOG) > 500_000:
            os.remove(ERROR_LOG)
        with open(ERROR_LOG, "a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} version {VERSION}{NL}{traceback.format_exc()}{NL}")
    except OSError:
        pass


def watch_for_crashes():
    """From here on a crash leaves its details in crash.log. True if the app crashed the last time."""
    global crash_file
    crashed = False
    try:
        os.makedirs(LOGS, exist_ok=True)
        if os.path.exists(CRASH_LOG) and os.path.getsize(CRASH_LOG):
            os.replace(CRASH_LOG, LAST_CRASH)
            crashed = True
        crash_file = open(CRASH_LOG, "w", encoding="utf-8")
        faulthandler.enable(crash_file)
    except OSError:
        pass
    return crashed


def closed_normally():
    """Windows errors that were recovered from are logged like crashes: forget them, the app got to its end."""
    try:
        faulthandler.disable()
        crash_file.seek(0)
        crash_file.truncate()
    except (NameError, OSError):
        pass


def make_report(window_log="", adapters=(), on_desktop=False):
    """Writes the report, shows it in its folder and opens it. Returns its path."""
    if HERE not in sys.path:
        sys.path.insert(0, HERE)
    import report
    hidusbf = os.path.join(os.environ.get("SystemRoot", "C:/Windows"), "System32", "drivers", "hidusbf.sys")
    facts = [("ViGEmBus", "installed" if xbox_driver_installed() else "NOT installed"),
             ("HIDUSBF", "installed" if os.path.exists(hidusbf) else "not installed")]
    facts += [("Adapter", line) for line in adapters] or [("Adapter", "none seen")]
    path = report.save(report.build(VERSION, facts, window_log, [
        ("Errors", ERROR_LOG), ("Last crash", LAST_CRASH), ("Polling rate changes", POLLING_LOG),
        ("Setup", os.path.join(DATA, "setup.log"))]), on_desktop)
    subprocess.Popen(f'explorer /select,"{path}"')
    os.startfile(path)
    return path


def xbox_driver_installed():
    try:
        winreg.CloseKey(winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, "SYSTEM/CurrentControlSet/Services/ViGEmBus".replace("/", chr(92))))
        return True
    except OSError:
        return False


def python_exe():
    folder = os.path.dirname(sys.executable)
    plain = os.path.join(folder, "python.exe")
    return plain if os.path.exists(plain) else sys.executable


def look_at(script, instance, path):
    """Open a free adapter for a moment. Returns ("free", ports with a controller, ports with a
    button held, updates a second), ("busy", ...) if another program has it, or ("problem", text, ...)."""
    if path is None:
        return "problem", "No WinUSB driver (install it with Zadig).", None, None
    try:
        adapter = script.GCAdapter(instance, path)
    except OSError as error:
        if getattr(error, "winerror", None) == script.ERROR_ACCESS_DENIED:
            return "busy", None, None, None
        return "problem", error.strerror or "can't be opened", None, None
    try:
        ports, held = [], []
        for _ in range(4):
            length = adapter.read()
            if length >= script.REPORT_SIZE and adapter.buf[0] == 0x21:
                for port in range(4):
                    base = 1 + 9 * port
                    if adapter.buf[base] & 0x30:
                        ports.append(port + 1)
                        if adapter.buf[base + 1] or adapter.buf[base + 2] & 0x0F:
                            held.append(port + 1)
                break
        speed = None
        if length:                       # time some more updates: the polling rate, and how many were new
            count, fresh, start, last = 0, 0, time.perf_counter(), bytes(adapter.buf)
            while count < 64 and time.perf_counter() - start < 0.15:
                if adapter.read():
                    count += 1
                    now = bytes(adapter.buf)
                    if now != last:
                        fresh, last = fresh + 1, now
            if count:
                took = time.perf_counter() - start
                speed = round(count / took), round(fresh / took)
        return "free", ports, held, speed
    except OSError:
        return "problem", "was unplugged", None, None
    finally:
        adapter.close()


class App:
    def __init__(self, root, script):
        self.root, self.script = root, script
        if HERE not in sys.path:
            sys.path.insert(0, HERE)
        import set_polling
        import tray
        self.polling = set_polling
        self.tray = tray.Tray(ICON, TITLE)
        self.hidden = False     # minimized to the tray
        self.closing = False
        self.reporting = None   # the "make a report?" box while it's open
        self.last_error = None
        root.report_callback_exception = lambda *error: self.unexpected()
        self.asking = None      # the "close or minimize?" box while it's open
        self.rows = {}          # instance -> widgets
        self.order = []         # instances in the order they were first seen: Adapter 1, 2, ...
        self.games = None       # instance a game takes: the first in Windows' list. None unless there are two
        self.child = None       # the converting program
        self.active = None      # instance being converted
        self.lines = queue.Queue()
        self.status = {}        # instance -> last lines the converting program said
        self.defaults = load_defaults()
        self.pending = None     # (instance, rate) being set; becomes its default if it takes
        self.live = {}          # instance -> the rate it is polled at now
        self.checked = set()    # adapters already compared with their default since the app opened
        self.quiet_until = 0    # while a polling rate is being set
        self.log_at = 0         # where its part of polling.log starts
        self.fresh = {}         # instance -> new-data updates a second, the last ten readings
        self.speed = {}         # instance -> measured updates a second while converting

        root.title(TITLE)
        try:
            root.iconbitmap(default=ICON)
        except tk.TclError:
            pass                # no icon file: the window works without it
        root.configure(bg=BG)
        root.minsize(560, 0)
        tk.Label(root, text="Pick the adapter whose controllers become Xbox controllers",
                 bg=BG, fg=TEXT, font=("Segoe UI", 13, "bold")).pack(anchor="w", padx=16, pady=(14, 2))
        tk.Label(root, text="Not sure which is which? Hold A on a controller: its adapter lights up below.\n"
                            "The other adapter stays free for another program.",
                 bg=BG, fg=DIM, font=("Segoe UI", 9), justify="left").pack(anchor="w", padx=16)
        # First-time setup: the one thing to do next, with the button that does it. Hidden once all is set.
        self.step = None
        self.installing = False
        self.guide = tk.Frame(root, bg=GUIDE, padx=14, pady=10)
        self.guide_text = tk.Label(self.guide, bg=GUIDE, fg=TEXT, font=("Segoe UI", 10), justify="left", wraplength=370)
        self.guide_text.pack(side="left")
        self.guide_button = tk.Button(self.guide, font=("Segoe UI", 10, "bold"), padx=10)
        self.box = tk.Frame(root, bg=BG)
        self.box.pack(fill="x", padx=16, pady=10)
        self.none = tk.Label(self.box, text="Plug in your GameCube adapter and set its switch to Wii U." + NL +
                                                 "It shows up here by itself.",
                             bg=BG, fg=DIM, font=("Segoe UI", 10), justify="left")
        self.log = tk.Text(root, height=7, bg="#15161a", fg=DIM, font=("Consolas", 9), relief="flat",
                           state="disabled", wrap="word")
        self.log.pack(fill="both", expand=True, padx=16, pady=(0, 8))
        extras = tk.Frame(root, bg=BG)
        extras.pack(fill="x", padx=16, pady=(0, 14))
        tk.Button(extras, text="Install Xbox controller driver", font=("Segoe UI", 9),
                  command=self.setup_driver).pack(side="left")
        tk.Button(extras, text="Open HIDUSBF...", font=("Segoe UI", 9),
                  command=self.thousand_hz).pack(side="left", padx=8)
        tk.Button(extras, text="Open Zadig (adapter driver)...", font=("Segoe UI", 9),
                  command=self.zadig).pack(side="left")
        extras.pack_configure(pady=(0, 8))
        about = tk.Frame(root, bg=BG)
        about.pack(fill="x", padx=16, pady=(0, 14))
        tk.Button(about, text="Report a problem...", font=("Segoe UI", 9), command=self.report).pack(side="left")
        tk.Button(about, text="About", font=("Segoe UI", 9), command=self.about).pack(side="left", padx=8)
        tk.Button(about, text="GitHub", font=("Segoe UI", 9),
                  command=lambda: webbrowser.open(PROJECT_PAGE)).pack(side="left")
        root.protocol("WM_DELETE_WINDOW", self.ask_close)
        self.watch_tray()
        self.tick()

    # ---- the list of adapters ------------------------------------------------------------
    def row(self, instance):
        if instance not in self.order:
            self.order.append(instance)
        number = self.order.index(instance) + 1
        frame = tk.Frame(self.box, bg=CARD, padx=12, pady=10)
        name = tk.Label(frame, text=f"Adapter {number}", bg=CARD, fg=TEXT, font=("Segoe UI", 12, "bold"))
        name.grid(row=0, column=0, sticky="w")
        info = tk.Label(frame, text="", bg=CARD, fg=DIM, font=("Segoe UI", 10), justify="left", anchor="w")
        info.grid(row=1, column=0, sticky="w")
        button = tk.Button(frame, text="Use as Xbox controllers", width=22, font=("Segoe UI", 10, "bold"),
                           command=lambda: self.press(instance))
        button.grid(row=0, column=1, rowspan=2, padx=(12, 0))
        ports = tk.Frame(frame, bg=CARD)
        ports.grid(row=2, column=0, columnspan=2, sticky="w", pady=(8, 0))
        for port in range(1, 5):
            tk.Label(ports, text=f"Port {port}", width=13, height=2, bg=EMPTY, fg=DIM,
                     font=("Segoe UI", 9, "bold")).pack(side="left", padx=(0, 6))
        rates = tk.Frame(frame, bg=CARD)
        rates.grid(row=3, column=0, columnspan=2, sticky="w", pady=(8, 0))
        tk.Label(rates, text="Set polling:", bg=CARD, fg=DIM, font=("Segoe UI", 9)).pack(side="left")
        rates.buttons = {}
        for rate in ("125", "250", "500", "1000"):
            pick = tk.Button(rates, text=rate, font=("Segoe UI", 9), width=7,
                             command=lambda rate=rate: self.choose(instance, rate))
            pick.pack(side="left", padx=(8, 0))
            rates.buttons[rate] = pick
        frame.columnconfigure(0, weight=1)
        frame.pack(fill="x", pady=4)
        self.rows[instance] = (frame, name, info, button, rates, ports)
        return self.rows[instance]

    def paint(self, instance, colour, text, button_text, enabled):
        frame, name, info, button, rates, ports = self.rows[instance]
        for widget in (frame, name, info, ports, rates, rates.winfo_children()[0]):
            widget.configure(bg=colour)
        info.configure(text=text)
        button.configure(text=button_text, state="normal" if enabled else "disabled")

    def show_ports(self, instance, plugged, held):
        """Light up the ports that have a controller; plugged is None when we can't tell."""
        for port, box in enumerate(self.rows[instance][5].winfo_children(), 1):
            if plugged is None:
                box.configure(text=f"Port {port}" + NL + "?", bg=EMPTY, fg=DIM)
            elif port not in plugged:
                box.configure(text=f"Port {port}" + NL + "empty", bg=EMPTY, fg=DIM)
            elif port in (held or ()):
                box.configure(text=f"Port {port}" + NL + "pressed", bg="#d9a520", fg="#15161a")
            else:
                box.configure(text=f"Port {port}" + NL + "plugged in", bg="#2f9e55", fg=TEXT)

    def tick(self):
        try:
            self.look()
        except Exception:       # one bad look must not stop the ones after it
            self.unexpected()
        if not self.closing:
            self.root.after(LOOK_EVERY_MS, self.tick)

    def unexpected(self):
        if self.closing:
            return
        log_error()
        error = repr(sys.exc_info()[1])
        if error != self.last_error:        # said once, not every second
            self.last_error = error
            self.say(f"Something unexpected happened: {error}{NL}Press Report a problem to make a file about it that you can send.")

    def look(self):
        self.read_child()
        if self.quiet_until:
            self.polling_result()
            return
        if self.hidden:         # nobody is looking: leave the adapters alone
            return
        try:
            present = dict(self.script.list_adapters())
        except OSError:
            present = {}
        self.games = next(iter(present)) if len(present) > 1 else None
        self.show_step(present)
        for instance in [i for i in self.rows if i not in present]:
            self.rows.pop(instance)[0].destroy()
        if present:
            self.none.pack_forget()
        else:
            self.none.pack(anchor="w", pady=8)
        for instance in sorted(present, key=lambda i: (i not in self.order, self.order.index(i) if i in self.order else i)):
            if instance not in self.rows:
                self.row(instance)
            self.show_use(instance)
            self.show_rate(instance)
            if self.restore_default(instance):
                break
            if instance == self.active:
                said = self.status.get(instance) or "Starting..."
                if instance in self.speed:
                    polls, fresh, plugged, held = self.speed[instance]
                    said += NL + self.speed_text(instance, polls, fresh)
                    self.show_ports(instance, *([p for p in range(1, 5) if bits >> (p - 1) & 1] for bits in (plugged, held)))
                self.paint(instance, LIVE, said, "Stop", True)
                continue
            state, ports, held, speed = look_at(self.script, instance, present[instance])
            self.show_ports(instance, ports if state == "free" else None, held)
            if state == "busy":
                self.paint(instance, CARD, "In use by another program.",
                           "Use as Xbox controllers", False)
            elif state == "problem":
                self.paint(instance, CARD, ports, "Use as Xbox controllers", False)
            else:
                count = len(ports)
                text = "Free. " + (f"{count} controller" + ("s" if count != 1 else "") if count else "No controllers") + " plugged in."
                if speed:
                    text += NL + self.speed_text(instance, *speed)
                self.paint(instance, "#5a4a16" if held else CARD, text, "Use as Xbox controllers",
                           self.active is None)

    def speed_text(self, instance, polls, fresh=0):
        """Polls a second, and the most new-data updates a second seen lately (only moving a
        stick makes new data, so the best of the last ten seconds is what counts)."""
        recent = self.fresh.setdefault(instance, [])
        recent.append(fresh)
        del recent[:-10]
        best = max(recent)
        text = f"Polling: {polls} a second.   New data: "
        return text + (f"up to {best} a second" if best else "circle a stick to measure")

    def show_step(self, present):
        """What still has to be set up on this PC, if anything: one step at a time."""
        driver = xbox_driver_installed()
        if driver and self.installing:
            self.installing = False
            self.say("The Xbox controller driver is installed.")
        if not driver:
            step = ("First-time setup: install the Xbox controller driver. You only do this once on each PC.",
                    "Install", self.setup_driver)
        elif None in present.values():
            step = ("First-time setup: Windows needs a USB driver for your adapter. You only do this once for each adapter.",
                    "Set up", self.zadig)
        else:
            step = None
        if step == self.step:
            return
        self.step = step
        if step is None:
            self.guide.pack_forget()
            return
        self.guide_text.configure(text=step[0])
        self.guide_button.configure(text=step[1], command=step[2])
        self.guide_button.pack(side="right", padx=(12, 0))
        self.guide.pack(fill="x", padx=16, pady=(10, 0), before=self.box)

    def show_use(self, instance):
        """With two adapters, say which is for what. Melee Unlocked only ever tries the first one in Windows'
        list (sorted by ID, so the USB port may not matter), and gets no adapter at all if that one is taken."""
        text = f"Adapter {self.order.index(instance) + 1}"
        if self.games is not None:
            text += ":  for Melee Unlocked (P1-P4)" if instance == self.games else ":  use this one for P5 and P6"
        self.rows[instance][1].configure(text=text)

    def show_rate(self, instance):
        """Checkmark the rate this adapter runs at."""
        live = self.live[instance] = RATE_OF.get(self.polling.polled_every(instance))
        rates = self.rows[instance][4]
        for rate, button in rates.buttons.items():
            on = rate == live
            button.configure(text=(chr(0x2713) + " " if on else "") + rate, bg="#2f9e55" if on else "SystemButtonFace",
                             fg=TEXT if on else "SystemButtonText")

    def choose(self, instance, rate):
        """The rate you set is also the adapter's default, once it has really taken effect."""
        if self.quiet_until:
            return
        if rate == self.live.get(instance):
            self.save_default(instance, rate)
            return
        self.set_rate(instance, rate)
        if self.quiet_until:
            self.pending = instance, rate

    def save_default(self, instance, rate):
        if self.defaults.get(instance) == rate:
            return
        number = self.order.index(instance) + 1
        self.defaults[instance] = rate
        self.say(f"Adapter {number}: {rate} is now its default polling rate.")
        try:
            os.makedirs(os.path.dirname(DEFAULTS), exist_ok=True)
            with open(DEFAULTS, "w", encoding="utf-8") as f:
                json.dump(self.defaults, f, indent=1)
        except OSError as error:
            self.say(f"The default couldn't be saved: {error.strerror}")

    def restore_default(self, instance):
        """Once per adapter after the app opens: go back to its default rate if it runs at another."""
        if instance in self.checked or self.active is not None or not self.live.get(instance):
            return False
        self.checked.add(instance)
        wanted = self.defaults.get(instance)
        if wanted is None or wanted == self.live[instance]:
            return False
        self.say(f"Adapter {self.order.index(instance) + 1} runs at {self.live[instance]}; its default is {wanted}. "
                 "Windows will ask for permission to change it.")
        self.set_rate(instance, wanted)
        return bool(self.quiet_until)

    def set_rate(self, instance, rate):
        if self.quiet_until:
            return
        if self.active is not None:
            messagebox.showinfo("Polling rate", "Press Stop first: the adapter restarts when its speed changes.")
            return
        if not os.path.exists(os.path.join(os.environ.get("SystemRoot", "C:/Windows"), "System32", "drivers", "hidusbf.sys")):
            if not os.path.exists(os.path.join(HERE, "hidusbf.zip")):
                self.thousand_hz()
            elif messagebox.askokcancel("Polling rate", "First-time setup: changing the polling rate needs HIDUSBF, "
                                        "a free tool that comes with this app." + NL + NL +
                                        "1. In its window, press Install Service." + NL + "2. Close that window." + NL +
                                        "3. Click the rate here again." + NL + NL +
                                        "Open it now? Windows will ask for permission."):
                self.open_hidusbf()
            return
        try:
            self.log_at = os.path.getsize(POLLING_LOG)
        except OSError:
            self.log_at = 0
        result = ctypes.windll.shell32.ShellExecuteW(
            None, "runas", python_exe(), subprocess.list2cmdline([os.path.join(HERE, "set_polling.py"), instance, rate]),
            HERE, 0)
        if result <= 32:
            self.say("The polling rate was not changed (permission was not given).")
            return
        self.say(f"Adapter {self.order.index(instance) + 1}: setting {rate}. This takes up to 20 seconds...")
        self.quiet_until = time.time() + 30       # hands off the adapters until it has measured the result

    def polling_result(self):
        """Show what set_polling.py found, once it's done."""
        try:
            with open(POLLING_LOG, encoding="utf-8") as f:
                f.seek(self.log_at)
                done = [line for line in f if " RESULT " in line]
        except OSError:
            done = []
        if done:
            self.say(done[-1].split(" RESULT ", 1)[1].strip())
            self.quiet_until = 0
            if self.pending:
                instance, rate = self.pending
                if RATE_OF.get(self.polling.polled_every(instance)) == rate:
                    self.save_default(instance, rate)
                self.pending = None
        elif time.time() >= self.quiet_until:
            self.say("No answer from the polling tool. Try the rate again.")
            self.quiet_until = 0
            self.pending = None

    # ---- starting and stopping ------------------------------------------------------------
    def press(self, instance):
        if self.quiet_until:
            return
        if self.active == instance:
            self.stop()
        elif self.active is None:
            if instance == self.games and not messagebox.askyesno(
                    "Melee Unlocked needs this adapter",
                    "Melee Unlocked can only use this adapter, not the other one. If you convert it, the game won't see "
                    "the controllers on your other adapter." + NL + NL +
                    "For Triples, plug Players 1-4 in here, plug Players 5 and 6 into the other adapter, and convert "
                    "that one." + NL + NL + "Convert this one anyway?", default="no", icon="warning"):
                return
            self.start(instance)

    def start(self, instance):
        self.say(f"--- Adapter {self.order.index(instance) + 1} ---")
        try:
            self.child = subprocess.Popen(
                [python_exe(), "-u", SCRIPT, "--report-speed", "--adapter", instance],
                cwd=HERE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                text=True, encoding="utf-8", errors="replace", creationflags=NO_WINDOW)
        except OSError as error:
            messagebox.showerror("Couldn't start", str(error))
            return
        self.active = instance
        self.status[instance] = "Starting..."
        threading.Thread(target=self.pump, args=(self.child,), daemon=True).start()
        self.paint(instance, LIVE, "Starting...", "Stop", True)

    def pump(self, child):
        for line in child.stdout:
            self.lines.put((child, line.rstrip()))
        self.lines.put((child, None))

    def read_child(self):
        try:
            while True:
                child, line = self.lines.get_nowait()
                if child is not self.child:
                    continue
                if line is None:
                    code = child.wait()
                    self.child, instance, self.active = None, self.active, None
                    if self.hidden:
                        self.show()      # it stopped by itself: don't hide that in the tray
                    if code in (3, 4):
                        self.say('The Xbox controller driver is not set up on this PC. Press '
                                 '"Install Xbox controller driver" below first.')
                    elif code:
                        self.say("Stopped.")
                    self.status.pop(instance, None)
                    self.speed.pop(instance, None)
                    continue
                if not line.strip():
                    continue
                if line.startswith("[speed] "):
                    try:
                        polls, fresh, plugged, held = (int(n) for n in line[8:].split())
                        self.speed[self.active] = polls, fresh, plugged, held
                    except ValueError:
                        pass
                    continue
                if "Keep this window open" not in line:
                    self.say(line)
                self.note(line)
        except queue.Empty:
            pass

    def note(self, line):
        """Keep a short summary for the adapter's card: which port is which Xbox controller."""
        text = line.strip()
        if text.startswith("port ") and "Xbox controller" in text:
            self.status[self.active] = "Converting:  " + text
        elif "controller plugged in" in text or "controller unplugged" in text:
            if not self.status.get(self.active, "").startswith("Converting:"):
                self.status[self.active] = "Converting. " + text.replace("[i] ", "")
            else:
                self.status[self.active] = "Converting. " + text.replace("[i] ", "")
        elif text.startswith("[!]"):
            self.status[self.active] = text[4:]
        elif self.status.get(self.active) == "Starting..." and "Keep this window open" in text:
            self.status[self.active] = "Converting. Waiting for a controller on this adapter..."

    def stop(self):
        child, self.child = self.child, None
        instance, self.active = self.active, None
        self.status.pop(instance, None)
        self.speed.pop(instance, None)
        if child is not None and child.poll() is None:
            child.terminate()            # its Xbox controllers disappear with it
            try:
                child.wait(3)
            except subprocess.TimeoutExpired:
                pass
        self.say("Stopped. The Xbox controllers are gone.")

    def setup_driver(self):
        """Opens the driver's installer. Without the packed one, a console downloads it first."""
        if xbox_driver_installed():
            messagebox.showinfo("Xbox controller driver", "It's already installed. There's nothing to do.")
            return
        packed = os.path.join(HERE, "ViGEmBusSetup_x64.msi")
        if os.path.exists(packed):
            try:
                subprocess.Popen(["msiexec", "/i", packed])
                self.installing = True
                self.say("Follow the driver's installer to the end, and say Yes when Windows asks.")
            except OSError as error:
                messagebox.showerror("Couldn't start", str(error))
            return
        try:
            subprocess.Popen(["cmd", "/c", python_exe(), SCRIPT, "--install-driver", "&", "pause"],
                             cwd=HERE, creationflags=0x00000010)      # its own console window
        except OSError as error:
            messagebox.showerror("Couldn't start", str(error))

    def thousand_hz(self):
        steps = ("Stop converting here and close your game first. Then, in the HIDUSBF window:" + NL + NL +
                 "1. Press Install Service (first time only)." + NL +
                 "2. Switch the list at the top from Mice only to All." + NL +
                 "3. For each adapter line (057E / 0337): click it, tick Filter On Device," + NL +
                 "    pick 1000 under Selected Rate, press Restart." + NL + NL)
        packed = os.path.join(HERE, "hidusbf.zip")
        if not os.path.exists(packed):
            if messagebox.askokcancel("1000 Hz polling", "HIDUSBF is a separate download from its author's page. "
                                      "Download hidusbf.zip there, extract it, and run DRIVER" + chr(92) +
                                      "Setup.exe as administrator." + NL + NL + steps + "Open the download page now?"):
                webbrowser.open(HIDUSBF_PAGE)
            return
        if self.active is not None:
            messagebox.showinfo("1000 Hz polling", "Press Stop first: the adapter restarts when its speed changes.")
            return
        if not messagebox.askokcancel("1000 Hz polling", steps + "HIDUSBF is by LordOfMice (SweetLow): github.com/LordOfMice/hidusbf" + NL + NL +
                                      "Open HIDUSBF now? Windows will ask for permission."):
            return
        self.open_hidusbf()

    def open_hidusbf(self):
        packed = os.path.join(HERE, "hidusbf.zip")
        try:
            folder = os.path.join(HERE, "hidusbf")
            setup = os.path.join(folder, "DRIVER", "Setup.exe")
            if not os.path.exists(setup):
                with zipfile.ZipFile(packed) as archive:
                    archive.extractall(folder)
            result = ctypes.windll.shell32.ShellExecuteW(None, "runas", setup, None, os.path.dirname(setup), 1)
            if result <= 32:
                self.say("HIDUSBF was not opened (permission was not given).")
        except (OSError, zipfile.BadZipFile) as error:
            messagebox.showerror("1000 Hz polling", str(error))

    def zadig(self):
        tools = sorted(name for name in os.listdir(HERE) if name.lower().startswith("zadig") and name.lower().endswith(".exe"))
        if not tools:
            if messagebox.askokcancel("Zadig", "Zadig isn't in this folder. Open its download page?"):
                webbrowser.open("https://zadig.akeo.ie/")
            return
        if self.active is not None:
            messagebox.showinfo("Zadig", "Press Stop first.")
            return
        steps = ("Only needed when an adapter doesn't show up here, or shows 'No WinUSB driver'." + NL +
                 "The adapter's switch must be on Wii U. In the Zadig window:" + NL + NL +
                 "1. Options > List All Devices." + NL +
                 "2. Pick WUP-028 in the list (USB ID 057E 0337). Pick nothing else." + NL +
                 "3. Choose WinUSB on the right of the green arrow." + NL +
                 "4. Press Replace Driver (or Install Driver) and wait for it to finish." + NL +
                 "5. With two adapters, do it once for each." + NL + NL +
                 "Open Zadig now? Windows will ask for permission.")
        if messagebox.askokcancel("Zadig", steps):
            if ctypes.windll.shell32.ShellExecuteW(None, "runas", os.path.join(HERE, tools[-1]), None, HERE, 1) <= 32:
                self.say("Zadig was not opened (permission was not given).")

    def report(self):
        if self.reporting is not None:
            self.reporting.lift()
            self.reporting.focus_force()
            return
        import report
        box = self.reporting = tk.Toplevel(self.root, bg=BG)
        box.title("Report a problem")
        box.resizable(False, False)
        box.transient(self.root)
        tk.Label(box, text="Make a report file?", bg=BG, fg=TEXT, font=("Segoe UI", 12, "bold")).pack(anchor="w", padx=18, pady=(16, 4))
        tk.Label(box, text="It lists your Windows version, your adapters and what this app did lately. Your name is left out."
                           + NL + NL + "Nothing is sent by itself. Write what happened at the top, save it, then send the file "
                           f"to {report.DISCORD} on Discord.",
                 bg=BG, fg=DIM, font=("Segoe UI", 10), justify="left", wraplength=400).pack(anchor="w", padx=18)
        on_desktop = tk.BooleanVar(box, False)
        tk.Label(box, text="It goes into the app's folder, which opens for you.", bg=BG, fg=DIM,
                 font=("Segoe UI", 10)).pack(anchor="w", padx=18, pady=(10, 0))
        tk.Checkbutton(box, text="Put it on my Desktop instead", variable=on_desktop, bg=BG, fg=TEXT, activebackground=BG,
                       activeforeground=TEXT, selectcolor=EMPTY, font=("Segoe UI", 10)).pack(anchor="w", padx=14)
        row = tk.Frame(box, bg=BG)
        row.pack(anchor="e", padx=18, pady=16)
        make = tk.Button(row, text="Make the report", font=("Segoe UI", 10), padx=10,
                         command=lambda: self.answer_report(True, on_desktop.get()))
        make.pack(side="left")

        def copy_name():
            self.root.clipboard_clear()
            self.root.clipboard_append(report.DISCORD)
            copy.configure(text="Copied!")
        copy = tk.Button(row, text="Copy Discord name", font=("Segoe UI", 10), padx=10, command=copy_name)
        copy.pack(side="left", padx=(8, 0))
        tk.Button(row, text="Cancel", font=("Segoe UI", 10), padx=10,
                  command=lambda: self.answer_report(False)).pack(side="left", padx=(8, 0))
        box.bind("<Escape>", lambda event: self.answer_report(False))
        box.protocol("WM_DELETE_WINDOW", lambda: self.answer_report(False))
        box.update_idletasks()
        x = self.root.winfo_rootx() + (self.root.winfo_width() - box.winfo_reqwidth()) // 2
        y = self.root.winfo_rooty() + (self.root.winfo_height() - box.winfo_reqheight()) // 3
        box.geometry(f"+{max(x, 0)}+{max(y, 0)}")
        box.grab_set()
        make.focus_force()

    def answer_report(self, make, on_desktop=False):
        box, self.reporting = self.reporting, None
        if box is not None:
            box.destroy()
        if not make:
            return
        adapters = []
        for instance in self.order:
            if instance in self.rows:
                said = self.rows[instance][2]["text"].replace(NL, " ")
                adapters.append(f"{instance} | set to {self.live.get(instance) or 'unknown'} | {said}")
        try:
            self.say("The report is here: " + make_report(self.log.get("1.0", "end"), adapters, on_desktop))
        except OSError as error:
            messagebox.showerror("Report a problem", f"The report couldn't be made: {error}")

    def about(self):
        try:
            with open(os.path.join(HERE, "CREDITS.txt"), encoding="utf-8") as f:
                credits = f.read().strip()
        except OSError:
            credits = ""
        messagebox.showinfo("About", f"{TITLE}{NL}Version {VERSION}{NL}{NL}{credits}")

    def say(self, line):
        self.log.configure(state="normal")
        self.log.insert("end", line + "\n")
        self.log.see("end")
        self.log.configure(state="disabled")

    # ---- closing, and the tray ------------------------------------------------------------
    def ask_close(self):
        """The X was clicked: close, or keep running by the clock?"""
        if self.asking is not None:
            self.asking.lift()
            self.asking.focus_force()
            return
        box = self.asking = tk.Toplevel(self.root, bg=BG)
        box.title(TITLE)
        box.resizable(False, False)
        box.transient(self.root)
        tk.Label(box, text="Close the app, or minimize it to the tray?", bg=BG, fg=TEXT,
                 font=("Segoe UI", 12, "bold")).pack(anchor="w", padx=18, pady=(16, 4))
        text = ("Your Xbox controllers keep working while it's in the tray." + NL + "Closing disconnects them."
                if self.active is not None else "In the tray, it waits by the clock until you click its icon.")
        tk.Label(box, text=text, bg=BG, fg=DIM, font=("Segoe UI", 10), justify="left").pack(anchor="w", padx=18)
        row = tk.Frame(box, bg=BG)
        row.pack(anchor="e", padx=18, pady=16)
        first = None
        for label, action in (("Minimize to tray", self.hide), ("Close", self.quit), ("Cancel", None)):
            button = tk.Button(row, text=label, font=("Segoe UI", 10), padx=10,
                               command=lambda action=action: self.answer_close(action))
            button.pack(side="left", padx=(8, 0))
            first = first or button
        box.bind("<Escape>", lambda event: self.answer_close(None))
        box.bind("<Return>", lambda event: event.widget.invoke() if isinstance(event.widget, tk.Button) else None)
        box.protocol("WM_DELETE_WINDOW", lambda: self.answer_close(None))
        box.update_idletasks()
        x = self.root.winfo_rootx() + (self.root.winfo_width() - box.winfo_reqwidth()) // 2
        y = self.root.winfo_rooty() + (self.root.winfo_height() - box.winfo_reqheight()) // 3
        box.geometry(f"+{max(x, 0)}+{max(y, 0)}")
        box.grab_set()
        first.focus_force()

    def answer_close(self, action):
        box, self.asking = self.asking, None
        if box is not None:
            box.destroy()
        if action is not None:
            action()

    def hide(self):
        tip = TITLE
        if self.active is not None:
            tip = f"Adapter {self.order.index(self.active) + 1} is working as Xbox controllers"
        if self.tray.show(tip):
            self.hidden = True
            self.root.withdraw()
        else:
            self.root.iconify()      # no tray to go to: the taskbar will do

    def show(self):
        if self.hidden:
            self.hidden = False
            self.tray.hide()
        self.root.deiconify()
        self.root.lift()
        self.root.focus_force()

    def watch_tray(self):
        try:
            while True:
                if self.tray.events.get_nowait() == "close":
                    self.quit()
                    return
                self.show()
        except queue.Empty:
            pass
        if not self.closing:
            self.root.after(150, self.watch_tray)

    def quit(self):
        self.closing = True
        if self.child is not None:
            self.stop()
        self.tray.close()
        self.root.destroy()


def main():
    try:
        import tray
        if tray.open_running_copy():
            return 0
        # its own taskbar button and icon, instead of Python's
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("GameCubeAdapterToXbox")
    except (ImportError, OSError, AttributeError):
        pass
    crashed = watch_for_crashes()
    root = tk.Tk()
    try:
        script = load_script()
        if not script.HAVE_USB:
            raise RuntimeError("This needs Windows.")
        app = App(root, script)
        if crashed:
            app.say("The app crashed the last time it ran. Press Report a problem to make a file about it that you can send.")
    except Exception as error:      # logged and shown, because this program has no console window
        log_error()
        root.withdraw()
        if messagebox.askyesno(TITLE, f"The app couldn't start:{NL}{error}{NL}{NL}Make a report file that you can send "
                               "to the app's maker? It says where."):
            make_report()
        return 1
    root.mainloop()
    closed_normally()
    return 0


if __name__ == "__main__":
    sys.exit(main())
