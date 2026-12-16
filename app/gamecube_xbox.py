#!/usr/bin/env python3
"""
gamecube_xbox.py

Every controller on a GameCube controller adapter (WUP-028 or compatible, in Wii U mode)
becomes a virtual Xbox 360 controller (XInput), for any game that takes Xbox controllers.

The adapter is read straight from USB through WinUSB (the driver Zadig installs), and each
update is handed to the free ViGEmBus driver the moment it arrives. With two adapters, the
other one stays free for a program that reads GameCube adapters itself.

Usage
-----
    py gamecube_xbox.py                    # convert (asks for an A press if two adapters are free)
    py gamecube_xbox.py --list             # show the GameCube adapters this PC sees
    py gamecube_xbox.py --debug            # show live values, create nothing
    py gamecube_xbox.py --install-driver   # set up the ViGEmBus driver
"""

import os
import gc
import sys
import time
import struct
import ctypes
import argparse
import threading

IS_WINDOWS = os.name == "nt"


# ===========================================================================
# Windows plumbing: WinUSB (to read the adapter) and device lookup
# ===========================================================================

WUP_DEVICE = "USB\\VID_057E&PID_0337"   # every GameCube adapter in Wii U mode
REPORT_SIZE = 37                         # 0x21, then 9 bytes for each of the 4 ports
READ_TIMEOUT_MS = 250
ERROR_ACCESS_DENIED = 5                  # another program has the adapter open
ERROR_SEM_TIMEOUT = 121
HAVE_USB = False                         # can read adapters over USB

if IS_WINDOWS:
    import uuid
    import winreg
    from ctypes import (wintypes, POINTER, byref, c_void_p, c_ubyte, c_ushort, c_ulong,
                        c_int, c_wchar_p)

    class _GUID(ctypes.Structure):
        _fields_ = [("d1", c_ulong), ("d2", c_ushort), ("d3", c_ushort), ("d4", c_ubyte * 8)]

    class _SetupPacket(ctypes.Structure):
        _pack_ = 1
        _fields_ = [("RequestType", c_ubyte), ("Request", c_ubyte),
                    ("Value", c_ushort), ("Index", c_ushort), ("Length", c_ushort)]

    class _InterfaceDescriptor(ctypes.Structure):
        _pack_ = 1
        _fields_ = [(name, c_ubyte) for name in (
            "bLength", "bDescriptorType", "bInterfaceNumber", "bAlternateSetting", "bNumEndpoints",
            "bInterfaceClass", "bInterfaceSubClass", "bInterfaceProtocol", "iInterface")]

    class _PipeInfo(ctypes.Structure):
        _fields_ = [("PipeType", c_int), ("PipeId", c_ubyte),
                    ("MaximumPacketSize", c_ushort), ("Interval", c_ubyte)]

    _ConsoleHandler = ctypes.WINFUNCTYPE(c_int, c_ulong)
    INVALID_HANDLE = wintypes.HANDLE(-1).value

    _k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _k32.CreateFileW.restype = wintypes.HANDLE
    _k32.CreateFileW.argtypes = [c_wchar_p, c_ulong, c_ulong, c_void_p, c_ulong, c_ulong, wintypes.HANDLE]
    _k32.CloseHandle.argtypes = [wintypes.HANDLE]
    _k32.GetCurrentProcess.restype = wintypes.HANDLE
    _k32.GetCurrentThread.restype = wintypes.HANDLE
    _k32.SetPriorityClass.argtypes = [wintypes.HANDLE, c_ulong]
    _k32.SetThreadPriority.argtypes = [wintypes.HANDLE, c_int]
    _k32.SetConsoleCtrlHandler.argtypes = [_ConsoleHandler, c_int]

    try:
        _winusb = ctypes.WinDLL("winusb", use_last_error=True)
        _cfg = ctypes.WinDLL("cfgmgr32")
        _winusb.WinUsb_Initialize.argtypes = [wintypes.HANDLE, POINTER(c_void_p)]
        _winusb.WinUsb_Free.argtypes = [c_void_p]
        _winusb.WinUsb_QueryInterfaceSettings.argtypes = [c_void_p, c_ubyte, POINTER(_InterfaceDescriptor)]
        _winusb.WinUsb_QueryPipe.argtypes = [c_void_p, c_ubyte, c_ubyte, POINTER(_PipeInfo)]
        _winusb.WinUsb_SetPipePolicy.argtypes = [c_void_p, c_ubyte, c_ulong, c_ulong, c_void_p]
        _winusb.WinUsb_ControlTransfer.argtypes = [c_void_p, _SetupPacket, c_void_p, c_ulong,
                                                   POINTER(c_ulong), c_void_p]
        _winusb.WinUsb_ReadPipe.argtypes = [c_void_p, c_ubyte, c_void_p, c_ulong, c_void_p, c_void_p]
        _winusb.WinUsb_WritePipe.argtypes = [c_void_p, c_ubyte, c_void_p, c_ulong, c_void_p, c_void_p]
        _cfg.CM_Get_Device_ID_List_SizeW.argtypes = [POINTER(c_ulong), c_wchar_p, c_ulong]
        _cfg.CM_Get_Device_ID_ListW.argtypes = [c_wchar_p, c_void_p, c_ulong, c_ulong]
        _cfg.CM_Get_Device_Interface_List_SizeW.argtypes = [POINTER(c_ulong), POINTER(_GUID), c_wchar_p, c_ulong]
        _cfg.CM_Get_Device_Interface_ListW.argtypes = [POINTER(_GUID), c_wchar_p, c_void_p, c_ulong, c_ulong]
        HAVE_USB = True
    except OSError:
        pass


def _multi_sz(buf, length):
    return [s for s in buf[:length].split("\0") if s]


def _device_path(instance):
    """The path that opens this adapter. Zadig files it under a GUID stored with the device."""
    guids = []
    try:
        key = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                             "SYSTEM\\CurrentControlSet\\Enum\\" + instance + "\\Device Parameters")
        with key:
            for name in ("DeviceInterfaceGUIDs", "DeviceInterfaceGUID"):
                try:
                    value = winreg.QueryValueEx(key, name)[0]
                except OSError:
                    continue
                guids += value if isinstance(value, list) else [value]
    except OSError:
        return None
    for text in guids:
        try:
            guid = _GUID.from_buffer_copy(uuid.UUID(text).bytes_le)
        except ValueError:
            continue
        length = c_ulong(0)
        if _cfg.CM_Get_Device_Interface_List_SizeW(byref(length), byref(guid), instance, 0) or length.value < 2:
            continue
        buf = ctypes.create_unicode_buffer(length.value)
        if _cfg.CM_Get_Device_Interface_ListW(byref(guid), instance, buf, length.value, 0):
            continue
        paths = _multi_sz(buf, length.value)
        if paths:
            return paths[0]
    return None


def list_adapters():
    """Every plugged-in adapter as (instance id, path). The path is None without the WinUSB driver."""
    if not HAVE_USB:
        return []
    flags = 0x1 | 0x100                 # this exact device, and only if it is plugged in
    length = c_ulong(0)
    if _cfg.CM_Get_Device_ID_List_SizeW(byref(length), WUP_DEVICE, flags) or length.value < 2:
        return []
    buf = ctypes.create_unicode_buffer(length.value)
    if _cfg.CM_Get_Device_ID_ListW(WUP_DEVICE, buf, length.value, flags):
        return []
    return [(instance.upper(), _device_path(instance)) for instance in _multi_sz(buf, length.value)]


class GCAdapter:
    """One adapter opened through WinUSB. Windows lets only one program hold it."""

    def __init__(self, instance, path):
        self.instance = instance
        self._usb = None
        self._file = _k32.CreateFileW(path, 0xC0000000, 3, None, 3, 0x40000080, None)
        if self._file is None or self._file == INVALID_HANDLE:
            self._file = None
            raise ctypes.WinError(ctypes.get_last_error())
        usb = c_void_p()
        if not _winusb.WinUsb_Initialize(self._file, byref(usb)):
            error = ctypes.get_last_error()
            self.close()
            raise ctypes.WinError(error)
        self._usb = usb

        self.ep_in, self.ep_out, size = 0x81, 0x02, REPORT_SIZE
        info, pipe = _InterfaceDescriptor(), _PipeInfo()
        if _winusb.WinUsb_QueryInterfaceSettings(usb, 0, byref(info)):
            for index in range(info.bNumEndpoints):
                if _winusb.WinUsb_QueryPipe(usb, 0, index, byref(pipe)):
                    if pipe.PipeId & 0x80:
                        self.ep_in, size = pipe.PipeId, max(size, pipe.MaximumPacketSize)
                    else:
                        self.ep_out = pipe.PipeId
        for endpoint, ms in ((self.ep_in, READ_TIMEOUT_MS), (self.ep_out, 1000)):
            _winusb.WinUsb_SetPipePolicy(usb, endpoint, 3, 4, byref(c_ulong(ms)))   # 3 = transfer timeout

        self.buf = (c_ubyte * size)()
        self._size = size
        self._count = c_ulong(0)
        self._count_ref = byref(self._count)
        try:
            self.start()
        except OSError:
            self.close()
            raise

    def start(self):
        """Tell the adapter to start sending controller data ."""
        sent = c_ulong(0)
        # HID SET_PROTOCOL: some third-party adapters need it, the others just refuse it.
        _winusb.WinUsb_ControlTransfer(self._usb, _SetupPacket(0x21, 11, 1, 0, 0), None, 0, byref(sent), None)
        command = (c_ubyte * 1)(0x13)
        if not _winusb.WinUsb_WritePipe(self._usb, self.ep_out, command, 1, byref(sent), None):
            raise ctypes.WinError(ctypes.get_last_error())

    def read(self):
        """Wait for the adapter's next update (into self.buf). Returns its length, 0 if none came in time."""
        if _winusb.WinUsb_ReadPipe(self._usb, self.ep_in, self.buf, self._size, self._count_ref, None):
            return self._count.value
        error = ctypes.get_last_error()
        if error == ERROR_SEM_TIMEOUT:
            return 0
        raise ctypes.WinError(error)

    def close(self):
        if self._usb is not None:
            _winusb.WinUsb_Free(self._usb)
            self._usb = None
        if self._file is not None:
            _k32.CloseHandle(self._file)
            self._file = None


def boost_priority():
    """Have Windows wake this script the instant the adapter has data. It sleeps in between."""
    if IS_WINDOWS:
        _k32.SetPriorityClass(_k32.GetCurrentProcess(), 0x80)   # HIGH_PRIORITY_CLASS
        _k32.SetThreadPriority(_k32.GetCurrentThread(), 2)      # THREAD_PRIORITY_HIGHEST
        no_click_freeze()


def no_click_freeze():
    """A click inside a console window starts "Select" mode, which freezes the program until
    Esc is pressed: controllers would stop working mid-match. Switch that off for this window."""
    try:
        k32 = ctypes.WinDLL("kernel32")
        k32.GetStdHandle.restype = ctypes.c_void_p
        k32.GetConsoleMode.argtypes = (ctypes.c_void_p, ctypes.POINTER(ctypes.c_ulong))
        k32.SetConsoleMode.argtypes = (ctypes.c_void_p, ctypes.c_ulong)
        keyboard = k32.GetStdHandle(-10)                         # STD_INPUT_HANDLE
        mode = ctypes.c_ulong()
        if k32.GetConsoleMode(keyboard, ctypes.byref(mode)):
            # ENABLE_EXTENDED_FLAGS on, ENABLE_QUICK_EDIT_MODE off
            k32.SetConsoleMode(keyboard, (mode.value | 0x0080) & ~0x0040)
    except OSError:
        pass


_console_handlers = []   # keeps the callback below alive


def watch_for_window_close():
    """Returns (stop, done). stop is set when the window is being closed; Windows then waits
    a moment for done, which gives the loop time to let go of every button in the game."""
    stop, done = threading.Event(), threading.Event()
    if IS_WINDOWS:
        @_ConsoleHandler
        def on_event(event):
            if event >= 2:          # window closed, log-off or shutdown (Ctrl+C is handled by Python)
                stop.set()
                done.wait(2.0)
            return 0
        _console_handlers.append(on_event)
        _k32.SetConsoleCtrlHandler(on_event, 1)
    return stop, done


_PORT = struct.Struct("9B").unpack_from   # status, buttons 1, buttons 2, stick X Y, c-stick X Y, L, R
RECENTER_HINT = "    Let go of everything, then hold X + Y + START for 3 seconds to re-center it."


def looks_held(rest):
    """True if these 'resting' values look like a stick or trigger was being held."""
    return max(abs(v - 128) for v in rest[:4]) > 60 or max(rest[4:]) > 110


class AdapterPicker:
    """Holds every free adapter so you can point at the one you want with a button press."""

    def __init__(self):
        self.open = {}       # instance id -> GCAdapter we can read
        self.busy = 0        # adapters another program is holding
        self.problem = None  # why an adapter can't be used at all
        self.seen = {}       # (instance id, port) -> buttons 1 last seen

    def rescan(self):
        present = list_adapters()
        ids = {instance for instance, _ in present}
        for instance in [i for i in self.open if i not in ids]:
            self.drop(instance)
        self.busy, self.problem = 0, None
        for instance, path in present:
            if instance in self.open:
                continue
            if path is None:
                self.problem = ("A GameCube adapter is plugged in without the WinUSB driver. "
                                "Install it with Zadig.")
                continue
            try:
                self.open[instance] = GCAdapter(instance, path)
            except OSError as error:
                if error.winerror == ERROR_ACCESS_DENIED:
                    self.busy += 1
                else:
                    self.problem = f"A GameCube adapter can't be opened: {error.strerror}"

    def drop(self, instance):
        adapter = self.open.pop(instance, None)
        if adapter is not None:
            adapter.close()
        for key in [k for k in self.seen if k[0] == instance]:
            del self.seen[key]

    def close(self):
        for instance in list(self.open):
            self.drop(instance)

    def describe(self):
        free, busy = len(self.open), self.busy
        if self.problem:
            print("[!] " + self.problem)
        if not free and not busy:
            if not self.problem:
                print("[i] No GameCube adapter in Wii U mode is plugged in.")
            return
        head = f"[i] GameCube adapters in Wii U mode: {free + busy} plugged in."
        if busy and free:
            print(head + " Another program is using one;\n"
                  "    the controllers on the other become Xbox controllers.")
        elif busy:
            print(head + " Another program is using " + ("it" if busy == 1 else "them") + ",\n    so none is free.")
        elif free > 1:
            print(head + " The one you pick here becomes Xbox controllers;\n"
                  "    the other stays free for another program.")
        else:
            print(head + " Its controllers become Xbox controllers.")

    def look(self, instance, buf):
        """Check one adapter update. Returns the port (0-3) where A was just pressed, else None."""
        for port in range(4):
            base = 1 + 9 * port
            key = (instance, port)
            if not buf[base] & 0x30:
                self.seen.pop(key, None)
                continue
            before = self.seen.get(key)
            if before is None and not any(buf[base + 3:base + 7]):
                continue                # plugged in but not sending real data yet
            self.seen[key] = buf[base + 1]
            if before is not None and buf[base + 1] & 0x01 and not before & 0x01:
                return port
        return None

    def wait_press(self, prompt):
        """Block until A is newly pressed on a controller. Returns (adapter, port)."""
        print(prompt)
        next_scan = 0.0
        while True:
            if time.perf_counter() >= next_scan:
                before = (set(self.open), self.busy, self.problem)
                self.rescan()
                if (set(self.open), self.busy, self.problem) != before:
                    self.describe()
                next_scan = time.perf_counter() + 1.0
            if not self.open:
                time.sleep(0.25)
                continue
            for adapter in list(self.open.values()):
                try:
                    length = adapter.read()
                except OSError:
                    self.drop(adapter.instance)
                    continue
                if length < REPORT_SIZE or adapter.buf[0] != 0x21:
                    continue
                port = self.look(adapter.instance, adapter.buf)
                if port is not None:
                    return adapter, port


def wait_for_adapter(lost, stop):
    """After an unplug: wait for that adapter (or one plugged in since) and open it."""
    known = {instance for instance, _ in list_adapters()}
    known.discard(lost)
    while not stop.wait(0.5):
        for instance, path in list_adapters():
            if path and instance not in known:
                try:
                    return GCAdapter(instance, path)
                except OSError:
                    pass
    return None


def show_adapters():
    found = list_adapters()
    if not found:
        print("No GameCube adapter in Wii U mode found. (An adapter switched to PC mode doesn't count.)")
        return
    print(f"GameCube adapters in Wii U mode: {len(found)}")
    for number, (instance, path) in enumerate(found, 1):
        if path is None:
            print(f"  {number}. No WinUSB driver. Install it with Zadig.")
            continue
        try:
            adapter = GCAdapter(instance, path)
        except OSError as error:
            if error.winerror == ERROR_ACCESS_DENIED:
                print(f"  {number}. In use by another program.")
            else:
                print(f"  {number}. Can't be opened: {error.strerror}")
            continue
        plugged, speed = "unknown", ""
        try:
            count, first, last = 0, 0.0, 0.0
            until = time.perf_counter() + 0.6
            while time.perf_counter() < until:
                if adapter.read() >= REPORT_SIZE and adapter.buf[0] == 0x21:
                    last = time.perf_counter()
                    if not count:
                        first = last
                        ports = [str(p + 1) for p in range(4) if adapter.buf[1 + 9 * p] & 0x30]
                        plugged = ", ".join(ports) or "none"
                    count += 1
            if count > 10:
                # 125 is a stock adapter; about 1000 means the polling-rate overclock is active.
                speed = f" Speed: {(count - 1) / (last - first):.0f} updates a second."
        except OSError:
            pass
        finally:
            adapter.close()
        print(f"  {number}. Free. Controllers in ports: {plugged}.{speed}")


# ===========================================================================
# Virtual Xbox 360 controllers (XInput)
# ===========================================================================
#
# A game only sees what Windows lists as a controller. ViGEmBus is the free, signed driver that
# lets a program plug in virtual Xbox 360 controllers. The "vgamepad" package carries its client
# library and its installer; this file talks to that library directly, because importing vgamepad
# connects to the driver straight away and falls over if the driver isn't there.

VIGEM_OK = 0x20000000
VIGEM_NO_DRIVER = 0xE0000001
VIGEM_NOT_READY = 0xE0000007
VIGEM_PROBLEMS = {
    0xE0000002: "Windows already has four Xbox controllers, which is its limit",
    0xE0000007: "Windows didn't get a virtual Xbox controller ready in time; press the button again",
    0xE0000008: "the installed ViGEmBus driver is a version this can't talk to",
    0xE0000009: "the ViGEmBus driver refused the connection",
}
EXIT_NO_PACKAGE, EXIT_NO_DRIVER = 3, 4   # the launcher offers to install on these

STICK_FULL = 100      # GameCube stick travel (a stick reaches about 100 at its edge) sent as fully tilted
TRIGGER_FULL = 255    # analog L/R travel sent as fully pulled; 255 = passed on unchanged. The click is always full.
UNPLUG_AFTER = 2.0    # seconds a controller stays unplugged before its Xbox controller is removed
XBOX_NEUTRAL = bytes(12)

_XREPORT = struct.Struct("<HBBhhhh").pack    # buttons, LT, RT, left stick X Y, right stick X Y
# GameCube A B X Y -> Xbox A B X Y; d-pad left right down up -> Xbox d-pad
_XB1 = [((v & 0x0F) << 12) | ((v >> 4 & 1) << 2) | ((v >> 5 & 1) << 3) | ((v >> 6 & 1) << 1) | (v >> 7 & 1)
        for v in range(256)]
# Start -> Start, Z -> RB. The L and R clicks pull the Xbox triggers all the way (see XboxFeed).
_XB2 = [((v & 0x01) << 4) | ((v >> 1 & 1) << 9) for v in range(256)]


class _XusbReport(ctypes.Structure):
    _fields_ = [("wButtons", ctypes.c_ushort), ("bLeftTrigger", ctypes.c_ubyte), ("bRightTrigger", ctypes.c_ubyte),
                ("sThumbLX", ctypes.c_short), ("sThumbLY", ctypes.c_short),
                ("sThumbRX", ctypes.c_short), ("sThumbRY", ctypes.c_short)]


class XboxUnavailable(Exception):
    """reason: "package" (vgamepad isn't installed), "driver" (ViGEmBus isn't) or "other"."""

    def __init__(self, reason, text):
        super().__init__(text)
        self.reason = reason


def vigem_files():
    """(client library, driver installer): the copies packed next to this script, else the ones
    inside the vgamepad package, else (None, None)."""
    import importlib.util
    here = os.path.dirname(os.path.abspath(__file__))
    packed = os.path.join(here, "ViGEmClient.dll"), os.path.join(here, "ViGEmBusSetup_x64.msi")
    if ctypes.sizeof(ctypes.c_void_p) == 8 and all(os.path.exists(f) for f in packed):
        return packed
    try:
        spec = importlib.util.find_spec("vgamepad")     # finds it without running it
    except (ImportError, ValueError):
        spec = None
    if spec is None or not spec.submodule_search_locations:
        return None, None
    arch = "x64" if ctypes.sizeof(ctypes.c_void_p) == 8 else "x86"
    base = os.path.join(list(spec.submodule_search_locations)[0], "win", "vigem")
    return (os.path.join(base, "client", arch, "ViGEmClient.dll"),
            os.path.join(base, "install", arch, f"ViGEmBusSetup_{arch}.msi"))


class XboxBus:
    """The connection to ViGEmBus. Each plug_in() is a new Xbox 360 controller as far as Windows can tell."""

    def __init__(self):
        dll, _ = vigem_files()
        if dll is None or not os.path.exists(dll):
            raise XboxUnavailable("package", "the vgamepad package isn't installed")
        void, uint = ctypes.c_void_p, ctypes.c_uint
        lib = ctypes.CDLL(dll)
        lib.vigem_alloc.restype = void
        lib.vigem_free.argtypes, lib.vigem_free.restype = (void,), None
        lib.vigem_connect.argtypes, lib.vigem_connect.restype = (void,), uint
        lib.vigem_disconnect.argtypes, lib.vigem_disconnect.restype = (void,), None
        lib.vigem_target_x360_alloc.restype = void
        lib.vigem_target_free.argtypes, lib.vigem_target_free.restype = (void,), None
        lib.vigem_target_add.argtypes, lib.vigem_target_add.restype = (void, void), uint
        lib.vigem_target_remove.argtypes, lib.vigem_target_remove.restype = (void, void), uint
        lib.vigem_target_x360_update.argtypes = (void, void, _XusbReport)
        lib.vigem_target_x360_update.restype = uint
        lib.vigem_target_x360_get_user_index.argtypes = (void, void, ctypes.POINTER(ctypes.c_ulong))
        lib.vigem_target_x360_get_user_index.restype = uint
        self._lib, self._update = lib, lib.vigem_target_x360_update
        self._bus = lib.vigem_alloc()
        error = lib.vigem_connect(self._bus)
        if error != VIGEM_OK:
            lib.vigem_free(self._bus)
            self._bus = None
            if error == VIGEM_NO_DRIVER:
                raise XboxUnavailable("driver", "the ViGEmBus driver isn't installed")
            raise XboxUnavailable("other", VIGEM_PROBLEMS.get(error, f"ViGEmBus error {error:#x}"))

    def plug_in(self):
        """Plugs in a new virtual Xbox 360 controller. Windows takes a moment to set one up, and now
        and then reports it as not ready; a fresh try then works."""
        for attempt in (1, 2, 3, 4):
            pad = self._lib.vigem_target_x360_alloc()
            error = self._lib.vigem_target_add(self._bus, pad)
            if error == VIGEM_OK:
                return pad
            self._lib.vigem_target_free(pad)
            if error != VIGEM_NOT_READY or attempt == 4:
                raise RuntimeError(VIGEM_PROBLEMS.get(error, f"ViGEmBus error {error:#x}"))
            time.sleep(0.25)

    def send(self, pad, report):
        """report: 12 bytes, the Xbox controller's whole state."""
        if self._update(self._bus, pad, _XusbReport.from_buffer_copy(report)) != VIGEM_OK:
            raise RuntimeError("Windows no longer accepts updates for a virtual Xbox controller")

    def player(self, pad):
        """Which Xbox controller number (1-4) Windows gave it, or None if it hasn't said yet."""
        index = ctypes.c_ulong(0)
        if self._lib.vigem_target_x360_get_user_index(self._bus, pad, ctypes.byref(index)) == VIGEM_OK:
            return index.value + 1
        return None

    def unplug(self, pad):
        self._lib.vigem_target_remove(self._bus, pad)
        self._lib.vigem_target_free(pad)

    def close(self):
        if self._bus is not None:
            self._lib.vigem_disconnect(self._bus)
            self._lib.vigem_free(self._bus)
            self._bus = None


class NoBus:
    """--debug: no driver involved, the Xbox reports are only shown on screen."""

    def __init__(self):
        self._count = 0

    def plug_in(self):
        self._count += 1
        return self._count

    def send(self, pad, report):
        pass

    def player(self, pad):
        return None

    def unplug(self, pad):
        pass

    def close(self):
        pass


class XboxFeed:
    """Turns each raw adapter update into Xbox 360 controller reports: one virtual Xbox controller
    for every GameCube controller plugged into the adapter.

    As on a console, each controller's resting position is subtracted first, so a stick that rests
    at 131 instead of 128 still reads as centred. A report goes out only when something changed.
    """

    def __init__(self, bus, stick_full=STICK_FULL, trigger_full=TRIGGER_FULL, log=print,
                 clock=time.perf_counter):
        self.bus, self.log, self.clock = bus, log, clock
        self.rest = [None] * 4      # per port: raw (stick X, stick Y, c X, c Y, L, R) with hands off
        self.pad = [None] * 4       # per port: its virtual Xbox controller
        self.sent = [None] * 4      # per port: the last report Windows was given
        self.combo = [None] * 4     # per port: when X + Y + START started being held
        self.gone = [None] * 4      # per port: when its controller was unplugged
        self.changed = False        # a virtual controller was just plugged in or removed (that is slow)
        self._stick = [max(-32768, min(32767, round(d * 32767 / stick_full))) for d in range(-255, 256)]
        self._trigger = [min(255, round(t * 255 / trigger_full)) for t in range(256)]

    def _set_rest(self, i, rest, what):
        self.rest[i] = rest
        self.log(f"[i] Port {i + 1}: controller {what}.")
        if looks_held(rest):
            self.log("    A stick or trigger was being held at that moment.\n" + RECENTER_HINT)
        return rest

    def _let_go(self, i):
        """Controller gone: nothing stays held, and its Xbox controller is removed a little later."""
        self.rest[i] = None
        self.combo[i] = None
        self.gone[i] = self.clock()
        if self.pad[i] is not None and self.sent[i] != XBOX_NEUTRAL:
            self.bus.send(self.pad[i], XBOX_NEUTRAL)
            self.sent[i] = XBOX_NEUTRAL
            return 1
        return 0

    def _remove(self, i):
        self.bus.unplug(self.pad[i])
        self.pad[i] = self.sent[i] = self.gone[i] = None
        self.changed = True
        self.log(f"[i] Port {i + 1}: its Xbox controller was removed.")

    def idle(self):
        """The adapter went quiet for a moment: let go of every button, keep everything else."""
        for i in range(4):
            if self.pad[i] is not None and self.sent[i] != XBOX_NEUTRAL:
                self.bus.send(self.pad[i], XBOX_NEUTRAL)
                self.sent[i] = XBOX_NEUTRAL

    def release(self):
        """The adapter was unplugged: let go of everything. Resting positions are read again afterwards."""
        for i in range(4):
            if self.rest[i] is not None:
                self._let_go(i)

    def close(self):
        for i in range(4):
            if self.pad[i] is not None:
                self.bus.unplug(self.pad[i])
                self.pad[i] = self.sent[i] = None

    def handle(self, buf):
        """Take one adapter update. Returns how many controller reports went out to Windows."""
        out = 0
        stick, trigger = self._stick, self._trigger
        for i in (0, 1, 2, 3):
            status, b1, b2, sx, sy, cx, cy, lt, rt = _PORT(buf, 1 + 9 * i)
            rest = self.rest[i]
            if not status & 0x30 or (rest is None and not (sx or sy or cx or cy)):
                # Empty port, or a controller that hasn't sent real data yet.
                if rest is not None:
                    out += self._let_go(i)
                    self.log(f"[i] Port {i + 1}: controller unplugged.")
                elif self.gone[i] is not None and self.clock() - self.gone[i] >= UNPLUG_AFTER:
                    self._remove(i)
                continue
            if rest is None:
                rest = self._set_rest(i, (sx, sy, cx, cy, lt, rt), "plugged in")
                self.gone[i] = None
                if self.pad[i] is None:
                    self.pad[i] = self.bus.plug_in()
                    self.changed = True
            if (b1 & 0x0F) == 0x0C and b2 & 0x01:
                # Same reset a console has: X + Y + START held for 3 seconds re-centers everything.
                now = self.clock()
                if self.combo[i] is None:
                    self.combo[i] = now
                elif now - self.combo[i] >= 3.0:
                    self.combo[i] = None
                    rest = self._set_rest(i, (sx, sy, cx, cy, lt, rt), "re-centered")
            elif self.combo[i] is not None:
                self.combo[i] = None
            lt -= rest[4]
            rt -= rest[5]
            report = _XREPORT(
                _XB1[b1] | _XB2[b2],
                255 if b2 & 0x08 else trigger[lt] if lt > 0 else 0,
                255 if b2 & 0x04 else trigger[rt] if rt > 0 else 0,
                stick[sx - rest[0] + 255], stick[sy - rest[1] + 255],
                stick[cx - rest[2] + 255], stick[cy - rest[3] + 255])
            if report != self.sent[i]:
                self.bus.send(self.pad[i], report)
                self.sent[i] = report
                out += 1
        return out


def describe_xbox(feed):
    """One line for --debug: the controller that is being used right now (four don't fit on a line)."""
    best, most, plugged = None, -1, 0
    for i in range(4):
        if feed.sent[i] is not None:
            plugged += 1
            buttons, lt, rt, lx, ly, rx, ry = struct.unpack("<HBBhhhh", feed.sent[i])
            activity = max(abs(lx), abs(ly), abs(rx), abs(ry), lt * 128, rt * 128, 32768 if buttons else 0)
            if activity > max(most, 2000 if best is not None else -1):
                best, most = i, activity
    if best is None:
        return "no controller plugged in"
    buttons, lt, rt, lx, ly, rx, ry = struct.unpack("<HBBhhhh", feed.sent[best])
    return (f"port {best + 1} (of {plugged} plugged in)  btn={buttons:04x}  L=({lx:+6},{ly:+6})  "
            f"R=({rx:+6},{ry:+6})  LT={lt:3}  RT={rt:3}")


def open_xbox_bus():
    """Connect to the virtual-controller driver, or explain what is missing and stop."""
    try:
        return XboxBus()
    except XboxUnavailable as problem:
        if problem.reason == "other":
            sys.exit(f"[!] Can't create Xbox controllers: {problem}.")
        print("[!] Xbox controllers need the free ViGEmBus driver and the vgamepad package that talks\n"
              f"    to it, and {problem}.\n"
              "    To set both up:  py gamecube_xbox.py --install-driver\n"
              "    It opens the driver's installer for you to follow to the end.")
        sys.exit(EXIT_NO_PACKAGE if problem.reason == "package" else EXIT_NO_DRIVER)
    except OSError as error:
        sys.exit(f"[!] Can't load the virtual-controller library: {error}")


def install_xbox_driver():
    """Fetch vgamepad (it carries ViGEmBus's client library and its installer), then run that
    installer if the driver isn't on this PC yet."""
    import site
    import importlib
    import subprocess
    if vigem_files()[0] is None:
        print("[i] Fetching the vgamepad package (it carries the driver's installer)...\n")
        # Left alone, vgamepad's own setup opens the driver installer in the middle of this
        # without a word. It is opened below instead, once, with an explanation.
        quiet = dict(os.environ, VGAMEPAD_SKIP_VIGEMBUS_INSTALL="true")
        code = subprocess.call([sys.executable, "-m", "pip", "install", "--disable-pip-version-check",
                                "vgamepad"], env=quiet)
        importlib.invalidate_caches()
        if code == 0 and vigem_files()[0] is None:
            site.addsitedir(site.getusersitepackages())      # the first package this user ever installed
            importlib.invalidate_caches()
        if code != 0 or vigem_files()[0] is None:
            sys.exit("\n[!] Installing vgamepad failed: see the lines above. It needs an internet connection.")
    for attempt in (1, 2):
        try:
            XboxBus().close()
            print("\n[i] The Xbox controller driver is installed and working.")
            return
        except OSError as error:
            sys.exit(f"\n[!] Can't load the virtual-controller library: {error}")
        except XboxUnavailable as problem:
            if problem.reason != "driver":
                sys.exit(f"\n[!] Can't create Xbox controllers: {problem}.")
            if attempt == 2:
                sys.exit("\n[!] The driver still isn't answering. Restart the PC, then run this again.")
        installer = vigem_files()[1]
        if not os.path.exists(installer):
            sys.exit("\n[!] The driver's installer isn't inside the vgamepad package. Get ViGEmBus from\n"
                     "    https://github.com/nefarius/ViGEmBus/releases, install it, then run this again.")
        print("\n[i] Opening the ViGEmBus driver installer. Follow it to the end, and say Yes when Windows\n"
              "    asks for permission. (Its window can open behind this one.)")
        code = subprocess.call(["msiexec", "/i", installer])
        if code == 1602:
            sys.exit("\n[!] The driver installer was cancelled, so nothing was installed.")
        if code in (1641, 3010):
            sys.exit("\n[i] The driver is installed. Restart the PC to finish, then run this again.")
        if code != 0:
            sys.exit(f"\n[!] The driver installer stopped with error {code}.")


def pick_xbox_adapter(picker):
    """The adapter whose controllers become Xbox controllers: the free one. With more than one
    free, the one you press A on."""
    told = None
    while True:
        picker.rescan()
        free = len(picker.open)
        state = (frozenset(picker.open), picker.busy, picker.problem)
        if state != told:
            told = state
            picker.describe()
            if not free:
                print("    Waiting for a free one. (Plug one in, or close the program that is using it.)")
        if free == 1:
            adapter = next(iter(picker.open.values()))
        elif free > 1:
            adapter, _ = picker.wait_press("\nPress A on any controller plugged into the adapter you want here...")
            for instance in [i for i in picker.open if i != adapter.instance]:
                picker.drop(instance)        # another program can have the other one
        else:
            time.sleep(1.0)
            continue
        picker.open = {}                     # the adapter now belongs to the caller
        return adapter


def run_xbox(adapter, bus, debug=False, stick_full=STICK_FULL, trigger_full=TRIGGER_FULL, report=False):
    if debug:
        def say(text):
            print("\r" + text.ljust(110))
        print("\n[i] --debug: showing the Xbox controller values only, nothing is created. Ctrl+C stops it.")
    else:
        say = print
        print("\n[i] Keep this window open while you play; close it to stop.")
    print("    Mapping: A B X Y and Start as named, Z = RB, sticks = sticks, L and R = the triggers.\n"
          "    If a stick or trigger acts up: let go of everything, then hold X + Y + START for 3 seconds.\n")

    feed = XboxFeed(bus, stick_full, trigger_full, log=say)
    stop, done = watch_for_window_close()
    boost_priority()
    read, buf, handle, now = adapter.read, adapter.buf, feed.handle, time.perf_counter
    silent = packets = sends = 0
    first = shown = work = 0.0
    told = False
    beats, fresh, beat_at = 0, 0, now()    # with report: the adapter's measured speed, once a second, for the window

    gc.collect()
    gc.disable()     # nothing below needs it, and it must never pause in the middle of a match
    try:
        while not stop.is_set():
            try:
                length = read()                  # sleeps here until the adapter's next update
                if length < REPORT_SIZE or buf[0] != 0x21:
                    if length == 0:              # nothing for a quarter of a second
                        silent += 1
                        if silent == 1:
                            feed.idle()          # never leave a button held
                            packets = 0
                        if silent % 4 == 0:
                            adapter.start()
                    continue
            except OSError:
                feed.release()
                packets = 0
                adapter.close()
                say("[!] The adapter was unplugged. Waiting for it to come back...")
                adapter = wait_for_adapter(adapter.instance, stop)
                if adapter is None:
                    break
                read, buf = adapter.read, adapter.buf
                say("[i] The adapter is back.")
                continue
            started = now()
            silent = 0
            sent = handle(buf)
            if report:
                beats += 1
                if sent:
                    fresh += 1               # updates that carried something new
                if started - beat_at >= 1.0:
                    ports = [p for p in range(4) if buf[1 + 9 * p] & 0x30]
                    print(f"[speed] {beats / (started - beat_at):.0f} {fresh / (started - beat_at):.0f} "
                          f"{sum(1 << p for p in ports)} "
                          f"{sum(1 << p for p in ports if buf[2 + 9 * p] or buf[3 + 9 * p] & 0x0F)}", flush=True)
                    beats, fresh, beat_at = 0, 0, started
            finished = now()
            if feed.changed:                     # plugging in a virtual controller is slow: don't time it
                feed.changed = False
                packets = 0
                continue
            packets += 1
            if packets == 1:
                first = finished
                work, sends = 0.0, 0
            else:
                if sent:
                    work += finished - started
                    sends += 1
                if not told and finished - first >= 2.0:
                    told = True
                    numbers = [bus.player(pad) for pad in feed.pad if pad is not None]
                    line = f"[i] Adapter speed: {(packets - 1) / (finished - first):.0f} updates a second."
                    if sends and debug:
                        line += f" Converting one takes about {work / sends * 1000:.3f} ms."
                    elif sends:
                        line += f" A change reaches Windows about {work / sends * 1000:.3f} ms after it arrives."
                    say(line)
                    if numbers and all(numbers):
                        ports = [i + 1 for i in range(4) if feed.pad[i] is not None]
                        say("    " + ", ".join(f"port {p} = Xbox controller {n}" for p, n in zip(ports, numbers)))
            if debug and finished - shown >= 0.05:
                shown = finished
                print("\r" + describe_xbox(feed).ljust(110), end="", flush=True)
    except KeyboardInterrupt:
        pass
    except RuntimeError as error:
        print(f"\n[!] Stopped: {error}.")
    finally:
        try:
            feed.close()
        finally:
            if adapter is not None:
                adapter.close()
            bus.close()
            done.set()
            gc.enable()
            print("\n[i] Stopped.")


def open_chosen_adapter(instance):
    """The adapter named with --adapter (the window with the adapter buttons starts us that way)."""
    for found, path in list_adapters():
        if found == instance.upper():
            if path is None:
                sys.exit("[!] That adapter has no WinUSB driver. Install it with Zadig.")
            try:
                return GCAdapter(found, path)
            except OSError as error:
                if error.winerror == ERROR_ACCESS_DENIED:
                    sys.exit("[!] Another program is using that adapter. Close it first.")
                sys.exit(f"[!] That adapter can't be opened: {error.strerror}")
    sys.exit("[!] That adapter isn't plugged in any more.")


def xbox_mode(debug, stick_full, trigger_full, chosen=None, report=False):
    if not HAVE_USB:
        sys.exit("This mode reads the adapter over USB and needs Windows.")
    bus = NoBus() if debug else open_xbox_bus()
    try:
        adapter = open_chosen_adapter(chosen) if chosen else pick_xbox_adapter(AdapterPicker())
    except BaseException:
        bus.close()
        raise
    run_xbox(adapter, bus, debug, stick_full, trigger_full, report)


def main():
    parser = argparse.ArgumentParser(description="GameCube adapter (Wii U mode) to Xbox controllers.")
    parser.add_argument("--debug", action="store_true", help="show live values, create no controllers")
    parser.add_argument("--list", action="store_true", help="show the GameCube adapters this PC sees, then exit")
    parser.add_argument("--stick-full", type=int, default=STICK_FULL, metavar="N",
                        help=f"GameCube stick travel sent as a fully tilted Xbox stick (default {STICK_FULL}; "
                             "a stick reaches about 100 at its edge)")
    parser.add_argument("--trigger-full", type=int, default=TRIGGER_FULL, metavar="N",
                        help=f"analog L/R travel sent as a fully pulled Xbox trigger (default {TRIGGER_FULL} = "
                             "unchanged; the click always counts as full)")
    parser.add_argument("--adapter", metavar="ID", help="use this adapter (an ID as --list-ids prints) instead of asking")
    parser.add_argument("--report-speed", action="store_true",
                        help="print the adapter's measured updates a second, once a second")
    parser.add_argument("--list-ids", action="store_true", help="print the ID of every plugged-in adapter")
    parser.add_argument("--install-driver", action="store_true", help="set up the ViGEmBus driver")
    args = parser.parse_args()

    if args.list:
        show_adapters()
    elif args.list_ids:
        for instance, _ in list_adapters():
            print(instance)
    elif args.install_driver:
        install_xbox_driver()
    elif not 20 <= args.stick_full <= 255 or not 20 <= args.trigger_full <= 255:
        parser.error("--stick-full and --trigger-full must be between 20 and 255")
    else:
        xbox_mode(args.debug, args.stick_full, args.trigger_full, args.adapter, args.report_speed)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\n[i] Stopped.")
