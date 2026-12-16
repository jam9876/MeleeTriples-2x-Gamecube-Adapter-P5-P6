"""Checks for the Xbox-controller mode that need no hardware and no driver: python test_xbox.py <script>"""
import io, gc, os, sys, struct, ctypes, threading, contextlib, importlib.util

spec = importlib.util.spec_from_file_location("t", sys.argv[1])
t = importlib.util.module_from_spec(spec)
spec.loader.exec_module(t)

X = lambda b: struct.unpack("<HBBhhhh", b)          # buttons, LT, RT, LX, LY, RX, RY
NEUTRAL = bytes(12)


def report(*ports):
    """Up to 4 ports, each (status, b1, b2, sx, sy, cx, cy, L, R) or None for an empty port."""
    out = [0x21]
    for i in range(4):
        out += list(ports[i]) if i < len(ports) and ports[i] is not None else [0] * 9
    assert len(out) == 37
    return (ctypes.c_ubyte * 37)(*out)


class FakeBus:
    def __init__(self, room=4):
        self.events, self.count, self.room, self.closed = [], 0, room, False

    def plug_in(self):
        if self.count >= self.room:
            raise RuntimeError("Windows already has four Xbox controllers, which is its limit")
        self.count += 1
        self.events.append(("plug", self.count))
        return self.count

    def send(self, pad, data):
        assert isinstance(data, bytes) and len(data) == 12
        self.events.append(("send", pad, data))

    def player(self, pad):
        return pad

    def unplug(self, pad):
        self.events.append(("unplug", pad))

    def close(self):
        self.closed = True

    def take(self):
        events, self.events = self.events, []
        return events


R0 = (131, 126, 129, 130, 30, 34)      # a controller whose sticks don't rest dead centre
R1 = (128, 128, 128, 128, 0, 1)
IDLE0, IDLE1 = (0x10, 0, 0) + R0, (0x10, 0, 0) + R1
assert t.XBOX_NEUTRAL == NEUTRAL and t.STICK_FULL == 100 and t.TRIGGER_FULL == 255

# ---------------------------------------------------------------- one controller, the basics
logs, clock = [], [0.0]
bus = FakeBus()
f = t.XboxFeed(bus, log=logs.append, clock=lambda: clock[0])
assert f.handle(report()) == 0 and bus.take() == [], "nothing plugged in: nothing happens"
assert f.handle(report((0x10, 0, 0, 0, 0, 0, 0, 0, 0))) == 0 and bus.take() == [], "not real data yet"
assert f.handle(report(IDLE0)) == 1
assert bus.take() == [("plug", 1), ("send", 1, NEUTRAL)], "first real reading = resting position"
assert f.rest[0] == R0 and f.changed and any("Port 1: controller plugged in" in l for l in logs)
f.changed = False
assert f.handle(report(IDLE0)) == 0 and bus.take() == [], "nothing changed: nothing is sent"

out = f.handle(report((0x10, 0x01, 0, 181, 176, 229, 30, 130, 20)))
(ev,) = bus.take()
assert out == 1 and ev[:2] == ("send", 1)
assert X(ev[2]) == (0x1000, 100, 0, 16384, 16384, 32767, -32767, ), X(ev[2])   # A, L pulled 100, sticks
assert X(ev[2])[1:3] == (100, 0), "analog L/R pass through; below resting = 0"

f.handle(report((0x10, 0, 0, 255, 0, 129 + 100, 130 - 100, 30, 34)))
got = X(bus.take()[0][2])
assert got[3:] == (32767, -32768, 32767, -32767), ("past the edge is clamped; 100 of travel is full", got)
f.handle(report((0x10, 0, 0, 131 + 100, 126 - 100, 129, 130, 30, 34)))
assert X(bus.take()[0][2])[3:5] == (32767, -32767), "100 of travel = fully tilted"
f.handle(report((0x10, 0, 0, 131 + 1, 126 - 1, 129, 130, 30, 34)))
assert X(bus.take()[0][2])[3:5] == (328, -328)

# every button
wanted = {(1, 0x01): 0x1000, (1, 0x02): 0x2000, (1, 0x04): 0x4000, (1, 0x08): 0x8000,       # A B X Y
          (1, 0x10): 0x0004, (1, 0x20): 0x0008, (1, 0x40): 0x0002, (1, 0x80): 0x0001,       # d-pad L R D U
          (2, 0x01): 0x0010, (2, 0x02): 0x0200}                                             # Start, Z -> RB
for (byte, bit), xbox in wanted.items():
    b1, b2 = (bit, 0) if byte == 1 else (0, bit)
    f.handle(report((0x10, b1, b2) + R0))
    assert X(bus.take()[-1][2]) == (xbox, 0, 0, 0, 0, 0, 0), (byte, hex(bit))
f.handle(report((0x10, 0, 0x08) + R0))
assert X(bus.take()[-1][2]) == (0, 255, 0, 0, 0, 0, 0), "L click = left trigger fully pulled"
f.handle(report((0x10, 0, 0x04) + R0))
assert X(bus.take()[-1][2]) == (0, 0, 255, 0, 0, 0, 0), "R click = right trigger fully pulled"
f.handle(report((0x10, 0xFF, 0x0F) + R0))
assert X(bus.take()[-1][2]) == (0xF00F | 0x0210, 255, 255, 0, 0, 0, 0)

# other scales
g = t.XboxFeed(FakeBus(), stick_full=80, trigger_full=170, log=logs.append)
g.handle(report(IDLE1))
g.handle(report((0x10, 0, 0, 128 + 80, 128 - 40, 128, 128, 170, 86)))
assert X(g.bus.take()[-1][2]) == (0, 255, 128, 32767, -16384, 0, 0), X(g.bus.events[-1][2] if g.bus.events else b"")
g.handle(report((0x10, 0, 0, 128, 128, 128, 128, 255, 1)))
assert X(g.bus.take()[-1][2])[1:3] == (255, 0)
print("conversion: ok")

# ---------------------------------------------------------------- unplugging and plugging back in
logs.clear()
f.handle(report((0x10, 0x01, 0) + R0))
bus.take()
assert f.handle(report()) == 1
assert bus.take() == [("send", 1, NEUTRAL)], "unplugged: let go of everything at once"
assert f.rest[0] is None and f.pad[0] == 1 and any("Port 1: controller unplugged" in l for l in logs)
clock[0] += 1.9
assert f.handle(report()) == 0 and bus.take() == [], "still its Xbox controller for a moment"
assert f.handle(report((0x10, 0, 0, 140, 128, 128, 128, 0, 0))) == 0
assert bus.take() == [] and f.rest[0] == (140, 128, 128, 128, 0, 0) and f.pad[0] == 1, \
    "plugged back in quickly: same Xbox controller, resting position read again"
f.handle(report())
clock[0] += 2.1
f.changed = False
f.handle(report())
assert bus.take() == [("unplug", 1)] and f.pad[0] is None and f.changed
assert any("Port 1: its Xbox controller was removed" in l for l in logs)
f.handle(report(IDLE0))
assert bus.take() == [("plug", 2), ("send", 2, NEUTRAL)], "and a new one when a controller returns"

# four controllers: four Xbox controllers, in port order
bus4 = FakeBus()
h = t.XboxFeed(bus4, log=logs.append, clock=lambda: clock[0])
assert h.handle(report(IDLE0, IDLE1, IDLE0, IDLE1)) == 4
assert [e for e in bus4.take() if e[0] == "plug"] == [("plug", 1), ("plug", 2), ("plug", 3), ("plug", 4)]
assert h.pad == [1, 2, 3, 4]
h.handle(report(IDLE0, (0x10, 0x02, 0) + R1, IDLE0, IDLE1))
assert [e[:2] for e in bus4.take()] == [("send", 2)], "only the controller that changed is sent"

# hold X + Y + START for 3 seconds: re-center
logs.clear()
held = (0x10, 0x0C, 0x01, 150, 128, 128, 128, 0, 1)
h.handle(report(IDLE0, held, IDLE0, IDLE1))
clock[0] += 2.9
h.handle(report(IDLE0, held, IDLE0, IDLE1))
assert h.rest[1] == R1
clock[0] += 0.2
h.handle(report(IDLE0, held, IDLE0, IDLE1))
assert h.rest[1] == (150, 128, 128, 128, 0, 1) and any("Port 2: controller re-centered" in l for l in logs)
assert X(bus4.take()[-1][2])[3] == 0
h.handle(report(IDLE0, (0x10, 0x0D, 0x01, 150, 128, 128, 128, 0, 1), IDLE0, IDLE1))      # A as well: not the combo
assert h.combo[1] is None

# a short silence lets go of buttons but keeps the resting positions; an unplugged adapter forgets them
h.handle(report((0x10, 0x01, 0) + R0, held, IDLE0, IDLE1))
bus4.take()
h.idle()
assert sorted(e[:2] for e in bus4.take()) == [("send", 1), ("send", 2)] and h.rest[0] == R0
h.handle(report((0x10, 0x01, 0) + R0, held, IDLE0, IDLE1))
assert sorted(e[:2] for e in bus4.take()) == [("send", 1), ("send", 2)], "and they come back"
h.release()
assert h.rest == [None] * 4 and h.pad == [1, 2, 3, 4]
h.close()
assert sorted(bus4.take()[-4:]) == [("unplug", n) for n in (1, 2, 3, 4)] and h.pad == [None] * 4

# no room for a fifth Xbox controller
small = t.XboxFeed(FakeBus(room=1), log=logs.append)
try:
    small.handle(report(IDLE0, IDLE1))
    raise AssertionError("expected an error")
except RuntimeError as error:
    assert "limit" in str(error)
print("plugging: ok")

# ---------------------------------------------------------------- the real ViGEm report layout
assert ctypes.sizeof(t._XusbReport) == 12
r = t._XusbReport.from_buffer_copy(struct.pack("<HBBhhhh", 0x9010, 200, 7, -5, 6, 32767, -32768))
assert (r.wButtons, r.bLeftTrigger, r.bRightTrigger, r.sThumbLX, r.sThumbLY, r.sThumbRX, r.sThumbRY) == \
    (0x9010, 200, 7, -5, 6, 32767, -32768)

# ---------------------------------------------------------------- run_xbox with a fake adapter
clock_now = [1000.0]
real_clock = t.time.perf_counter
t.time.perf_counter = lambda: clock_now[0]


class FakeAdapter:
    def __init__(self, script, instance="FAKE"):
        self.instance, self.script = instance, list(script)
        self.buf = (ctypes.c_ubyte * 37)()
        self.starts, self.closed = 0, False

    def read(self):
        clock_now[0] += 0.008
        item = self.script.pop(0)
        if item == "timeout":
            return 0
        if item == "stop":
            raise KeyboardInterrupt
        if item == "unplug":
            raise OSError("gone")
        if item == "short":
            return 5
        ctypes.memmove(self.buf, item, 37)
        return 37

    def start(self):
        self.starts += 1

    def close(self):
        self.closed = True


t.boost_priority = lambda: None
t.watch_for_window_close = lambda: (threading.Event(), threading.Event())


def run(script, bus=None, debug=False):
    bus = bus or FakeBus()
    fake = script if isinstance(script, FakeAdapter) else FakeAdapter(script)
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        t.run_xbox(fake, bus, debug)
    assert gc.isenabled() and getattr(bus, "closed", True)
    return fake, bus, out.getvalue()


idle = report(IDLE0, IDLE1)
moved = report((0x10, 0x01, 0, 181, 126, 129, 130, 30, 34), IDLE1)
A50 = struct.pack("<HBBhhhh", 0x1000, 0, 0, 16384, 0, 0, 0)

fake, bus, said = run([idle] * 3 + [moved, "short"] + ["timeout"] * 5 + [moved, idle, "stop"])
assert bus.events == [("plug", 1), ("send", 1, NEUTRAL), ("plug", 2), ("send", 2, NEUTRAL),
                      ("send", 1, A50),           # A pressed, stick moved
                      ("send", 1, NEUTRAL),       # adapter silent: let go
                      ("send", 1, A50),           # back: same resting position as before
                      ("send", 1, NEUTRAL),
                      ("unplug", 1), ("unplug", 2)], bus.events
assert fake.starts == 1 and fake.closed and "Stopped" in said

second = FakeAdapter([report((0x10, 0, 0, 140, 128, 128, 128, 0, 0)),
                      report((0x10, 0, 0, 150, 128, 128, 128, 0, 0)), "stop"], instance="BACK")
waits = []
t.wait_for_adapter = lambda lost, stop: (waits.append(lost), second)[1]
fake, bus, said = run([moved, moved, "unplug"])
ten = struct.pack("<HBBhhhh", 0, 0, 0, 3277, 0, 0, 0)
assert waits == ["FAKE"] and fake.closed and second.closed and "unplugged" in said and "is back" in said
A_ONLY = struct.pack("<HBBhhhh", 0x1000, 0, 0, 0, 0, 0, 0)
assert bus.events == [("plug", 1), ("send", 1, A_ONLY), ("plug", 2), ("send", 2, NEUTRAL),
                      ("send", 1, NEUTRAL),       # adapter unplugged: let go of A
                      ("send", 1, ten),           # after the re-plug the resting position is read again
                      ("unplug", 1), ("unplug", 2)], bus.events

t.wait_for_adapter = lambda lost, stop: None
fake, bus, said = run([idle, "unplug"])
assert bus.events[-2:] == [("unplug", 1), ("unplug", 2)]

fake, bus, said = run([idle, idle, "stop"], bus=FakeBus(room=1))      # an error ends it cleanly
assert "limit" in said and fake.closed and bus.events[-1] == ("unplug", 1)

# the speed line and the controller numbers
fake, bus, said = run([idle] + [moved, idle] * 150 + ["stop"])
assert "Adapter speed: 125 updates a second." in said and "A change reaches Windows about" in said, said
assert "port 1 = Xbox controller 1, port 2 = Xbox controller 2" in said, said

fake, bus, said = run([idle, moved, "stop"], bus=t.NoBus(), debug=True)
assert "port 1 (of 2 plugged in)  btn=1000" in said, said
t.time.perf_counter = real_clock
print("run_xbox: ok")

# ---------------------------------------------------------------- choosing the adapter
class FakePicker:
    def __init__(self, scans):
        self.scans, self.open, self.busy, self.problem = list(scans), {}, 0, None
        self.dropped, self.asked = [], []

    def rescan(self):
        free, self.busy = self.scans.pop(0) if len(self.scans) > 1 else self.scans[0]
        self.open = {name: "adapter " + name for name in free}

    def describe(self):
        pass

    def drop(self, instance):
        self.dropped.append(instance)
        self.open.pop(instance, None)

    def wait_press(self, prompt):
        self.asked.append(prompt)

        class Chosen:
            instance = "B"
        return Chosen, 2


naps = []
t.time.sleep = naps.append
with contextlib.redirect_stdout(io.StringIO()) as out:
    p = FakePicker([(["A"], 1)])
    assert t.pick_xbox_adapter(p) == "adapter A" and p.open == {} and not p.asked
    p = FakePicker([([], 1), ([], 1), (["A"], 0)])
    assert t.pick_xbox_adapter(p) == "adapter A" and len(naps) == 2, "waits for one to be free"
    p = FakePicker([(["A", "B", "C"], 0)])
    assert t.pick_xbox_adapter(p).instance == "B" and sorted(p.dropped) == ["A", "C"] and p.asked
assert "Waiting for a free one" in out.getvalue()

# the picker's wording in this mode
picker = t.AdapterPicker()
for free, busy, words in ((1, 1, "the other become Xbox"), (0, 2, "using them"), (2, 0, "The one you pick"),
                          (1, 0, "Its controllers become")):
    picker.open, picker.busy = {str(n): None for n in range(free)}, busy
    with contextlib.redirect_stdout(io.StringIO()) as out:
        picker.describe()
    assert words in out.getvalue(), out.getvalue()
picker.open = {}
print("adapter choice: ok")

# ---------------------------------------------------------------- a virtual controller that isn't ready at once
class SlowLib:
    def __init__(self, *answers):
        self.answers, self.freed, self.made = list(answers), 0, 0

    def vigem_target_x360_alloc(self):
        self.made += 1
        return self.made

    def vigem_target_add(self, bus, pad):
        return self.answers.pop(0)

    def vigem_target_free(self, pad):
        self.freed += 1


def plug(*answers):
    bus = t.XboxBus.__new__(t.XboxBus)
    bus._bus, bus._lib = 1, SlowLib(*answers)
    try:
        return bus.plug_in(), bus._lib.freed
    except RuntimeError as error:
        return str(error), bus._lib.freed


assert plug(0x20000000) == (1, 0)
assert plug(0xE0000007, 0xE0000007, 0x20000000) == (3, 2), "tries again when Windows isn't ready"
assert "in time" in plug(*[0xE0000007] * 4)[0]
assert plug(0xE0000002) == ("Windows already has four Xbox controllers, which is its limit", 1), "no retry at the limit"
print("slow plug-in: ok")

# ---------------------------------------------------------------- driver missing, and the command line
def exit_code(call):
    with contextlib.redirect_stdout(io.StringIO()) as out:
        try:
            call()
        except SystemExit as stop:
            return stop.code, out.getvalue()
    return None, out.getvalue()


real_files = t.vigem_files
t.vigem_files = lambda: (None, None)
code, said = exit_code(t.open_xbox_bus)
assert code == t.EXIT_NO_PACKAGE == 3 and "--install-driver" in said, (code, said)


class NoDriver:
    def __init__(self):
        raise t.XboxUnavailable("driver", "the ViGEmBus driver isn't installed")


real_bus, t.XboxBus = t.XboxBus, NoDriver
code, said = exit_code(t.open_xbox_bus)
assert code == t.EXIT_NO_DRIVER == 4 and "ViGEmBus" in said
t.XboxBus = real_bus
t.vigem_files = lambda: (os.path.abspath(sys.argv[0]), "nowhere.msi")       # a file that is not a library
code, said = exit_code(t.open_xbox_bus)
assert isinstance(code, str) and "Can't load" in code, code
t.vigem_files = real_files


# ---------------------------------------------------------------- setting up the driver
import subprocess


def install(package_there, driver_answers, pip_code=0, msi_code=0, package_after=True):
    """install_xbox_driver with stand-ins for pip, the installer and the driver.
    Returns (exit code or message, what was printed, the commands it ran)."""
    state = {"package": package_there}
    answers, commands = list(driver_answers), []

    def files():
        return ("client.dll", sys.argv[0]) if state["package"] else (None, None)     # sys.argv[0] exists

    class Bus:
        def __init__(self):
            answer = answers.pop(0)
            if answer != "ok":
                raise t.XboxUnavailable(answer, "the ViGEmBus driver isn't installed" if answer == "driver"
                                        else "something else is wrong")

        def close(self):
            pass

    def call(command, env=None):
        commands.append((list(command), env))
        if command[0] == "msiexec":
            return msi_code
        state["package"] = package_after and pip_code == 0
        return pip_code

    real = t.vigem_files, t.XboxBus, subprocess.call
    t.vigem_files, t.XboxBus, subprocess.call = files, Bus, call
    try:
        code, said = exit_code(t.install_xbox_driver)
    finally:
        t.vigem_files, t.XboxBus, subprocess.call = real
    return code, said, commands


code, said, ran = install(True, ["ok"])
assert code is None and ran == [] and "installed and working" in said, "everything already there: nothing to do"

code, said, ran = install(False, ["driver", "ok"])
assert code is None and "installed and working" in said and len(ran) == 2, (code, ran)
(pip, pip_env), (msi, _) = ran
assert pip[1:4] == ["-m", "pip", "install"] and pip[-1] == "vgamepad"
assert pip_env["VGAMEPAD_SKIP_VIGEMBUS_INSTALL"] == "true" and "PATH" in {k.upper() for k in pip_env}
assert msi == ["msiexec", "/i", sys.argv[0]], "the driver installer is opened exactly once, by this script"
assert said.index("Fetching the vgamepad package") < said.index("Opening the ViGEmBus driver installer")

code, said, ran = install(True, ["driver"], msi_code=1602)
assert isinstance(code, str) and "cancelled" in code and len(ran) == 1

code, said, ran = install(True, ["driver"], msi_code=3010)
assert "Restart the PC to finish" in code

code, said, ran = install(True, ["driver"], msi_code=1603)
assert "error 1603" in code

code, said, ran = install(True, ["driver", "driver"])
assert "still isn't answering" in code and len(ran) == 1, "one try, then say so"

code, said, ran = install(True, ["other"])
assert "something else is wrong" in code and ran == []

code, said, ran = install(False, [], pip_code=1)
assert "Installing vgamepad failed" in code and len(ran) == 1

code, said, ran = install(False, [], package_after=False)
assert "Installing vgamepad failed" in code and len(ran) == 1
print("driver setup: ok")


def run_main(argv):
    calls = []
    t.xbox_mode = lambda debug, stick, trigger, chosen=None, report=False: calls.append(("xbox", debug, stick, trigger) + ((chosen,) if chosen else ()))
    t.install_xbox_driver = lambda: calls.append("install")
    old, sys.argv = sys.argv, ["x"] + argv
    try:
        with contextlib.redirect_stderr(io.StringIO()):
            t.main()
    except SystemExit as stop:
        calls.append(("exit", stop.code))
    finally:
        sys.argv = old
    return calls


assert run_main([]) == [("xbox", False, 100, 255)]
assert run_main(["--debug", "--stick-full", "80", "--trigger-full", "170"]) == [("xbox", True, 80, 170)]
assert run_main(["--adapter", "USB/X"]) == [("xbox", False, 100, 255, "USB/X")]
assert run_main(["--install-driver"]) == ["install"]
assert run_main(["--stick-full", "5"]) == [("exit", 2)]
print("driver and command line: ok")
print("vgamepad package on this PC:", real_files()[0])
print("ALL XBOX CHECKS PASSED")
