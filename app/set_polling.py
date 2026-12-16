"""Set one GameCube adapter's USB polling rate through the HIDUSBF driver.

    py set_polling.py <adapter ID> <125 | 250 | 500 | 1000 | default>

Does what HIDUSBF's own Setup does for one device: puts the hidusbf filter on it, stores the
poll interval, and restarts the device. Needs administrator rights, and HIDUSBF's service must
already be installed (its Setup > Install Service). "default" takes the filter off again.
The window with the adapter buttons starts this. The real speed is measured afterwards; if the new
rate didn't take, the adapter's USB port is power-cycled, the same as unplugging it and plugging it
back in. What happened is written to polling.log for the window to show.
"""
import ctypes
import os
import sys
import time
import winreg
from ctypes import byref, c_ubyte, c_ulong, c_void_p, c_wchar_p, sizeof

import gamecube_xbox as usb

RATES = {"1000": 1, "500": 2, "250": 4, "125": 8}      # updates a second -> milliseconds between polls
FILTER = "hidusbf"
LOG = os.path.join(os.path.dirname(os.path.abspath(__file__)), "polling.log")
SPDRP_LOWERFILTERS = 0x12
DIF_PROPERTYCHANGE = 0x12
ERROR_INVALID_DATA = 13
INVALID = c_void_p(-1).value


class DevInfo(ctypes.Structure):
    _fields_ = [("cbSize", c_ulong), ("ClassGuid", c_ubyte * 16), ("DevInst", c_ulong), ("Reserved", c_void_p)]


class PropChange(ctypes.Structure):
    _fields_ = [("cbSize", c_ulong), ("InstallFunction", c_ulong),
                ("StateChange", c_ulong), ("Scope", c_ulong), ("HwProfile", c_ulong)]


def service_installed():
    try:
        winreg.CloseKey(winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Services\HIDUSBF"))
        return True
    except OSError:
        return False


def is_admin():
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except OSError:
        return False


class Device:
    def __init__(self, instance):
        self.api = api = ctypes.WinDLL("setupapi", use_last_error=True)
        self.adv = ctypes.WinDLL("advapi32", use_last_error=True)
        api.SetupDiCreateDeviceInfoList.restype = c_void_p
        api.SetupDiOpenDeviceInfoW.argtypes = (c_void_p, c_wchar_p, c_void_p, c_ulong, c_void_p)
        api.SetupDiGetDeviceRegistryPropertyW.argtypes = (c_void_p, c_void_p, c_ulong, c_void_p, c_void_p,
                                                          c_ulong, c_void_p)
        api.SetupDiSetDeviceRegistryPropertyW.argtypes = (c_void_p, c_void_p, c_ulong, c_void_p, c_ulong)
        api.SetupDiOpenDevRegKey.restype = c_void_p
        api.SetupDiOpenDevRegKey.argtypes = (c_void_p, c_void_p, c_ulong, c_ulong, c_ulong, c_ulong)
        api.SetupDiSetClassInstallParamsW.argtypes = (c_void_p, c_void_p, c_void_p, c_ulong)
        api.SetupDiCallClassInstaller.argtypes = (c_ulong, c_void_p, c_void_p)
        api.SetupDiDestroyDeviceInfoList.argtypes = (c_void_p,)
        self.adv.RegSetValueExW.argtypes = (c_void_p, c_wchar_p, c_ulong, c_ulong, c_void_p, c_ulong)
        self.adv.RegDeleteValueW.argtypes = (c_void_p, c_wchar_p)
        self.adv.RegCloseKey.argtypes = (c_void_p,)
        self.list = api.SetupDiCreateDeviceInfoList(None, None)
        if self.list in (None, INVALID):
            raise ctypes.WinError(ctypes.get_last_error())
        self.data = DevInfo(cbSize=sizeof(DevInfo))
        if not api.SetupDiOpenDeviceInfoW(self.list, instance, None, 0, byref(self.data)):
            raise ctypes.WinError(ctypes.get_last_error())

    def close(self):
        self.api.SetupDiDestroyDeviceInfoList(self.list)

    def filters(self):
        buf, kind, need = ctypes.create_unicode_buffer(1024), c_ulong(), c_ulong()
        if not self.api.SetupDiGetDeviceRegistryPropertyW(self.list, byref(self.data), SPDRP_LOWERFILTERS,
                                                         byref(kind), buf, sizeof(buf), byref(need)):
            error = ctypes.get_last_error()
            if error == ERROR_INVALID_DATA:          # the device has no lower filters
                return []
            raise ctypes.WinError(error)
        return [name for name in buf[:need.value // 2].split("\0") if name]

    def set_filters(self, names):
        if names:
            text = "\0".join(names) + "\0\0"
            buf = ctypes.create_unicode_buffer(text, len(text))
            ok = self.api.SetupDiSetDeviceRegistryPropertyW(self.list, byref(self.data), SPDRP_LOWERFILTERS,
                                                            buf, sizeof(buf))
        else:
            ok = self.api.SetupDiSetDeviceRegistryPropertyW(self.list, byref(self.data), SPDRP_LOWERFILTERS, None, 0)
        if not ok:
            raise ctypes.WinError(ctypes.get_last_error())

    def set_interval(self, ms):
        """Store (or with None remove) the poll interval in the device's driver key, where the
        hidusbf filter reads it. Earlier versions wrote it to the device's own key; clear that."""
        for kind, value in ((2, ms), (1, None)):        # DIREG_DRV, DIREG_DEV
            key = self.api.SetupDiOpenDevRegKey(self.list, byref(self.data), 1, 0, kind, 0x20006)      # write
            if key in (None, INVALID):
                if value is None:
                    continue
                raise ctypes.WinError(ctypes.get_last_error())
            try:
                if value is None:
                    self.adv.RegDeleteValueW(key, "bInterval")
                else:
                    error = self.adv.RegSetValueExW(key, "bInterval", 0, 4, byref(c_ulong(value)), 4)
                    if error:
                        raise ctypes.WinError(error)
            finally:
                self.adv.RegCloseKey(key)

    def restart(self):
        change = PropChange(cbSize=8, InstallFunction=DIF_PROPERTYCHANGE, StateChange=3, Scope=1, HwProfile=0)
        if (not self.api.SetupDiSetClassInstallParamsW(self.list, byref(self.data), byref(change), sizeof(change))
                or not self.api.SetupDiCallClassInstaller(DIF_PROPERTYCHANGE, self.list, byref(self.data))):
            raise ctypes.WinError(ctypes.get_last_error())


def usb_port(instance):
    """(parent hub's instance id, port number on it) of a plugged-in USB device."""
    cfg = ctypes.WinDLL("cfgmgr32")
    node, parent = c_ulong(), c_ulong()
    name = ctypes.create_unicode_buffer(400)
    if (cfg.CM_Locate_DevNodeW(byref(node), c_wchar_p(instance), 0)
            or cfg.CM_Get_Parent(byref(parent), node, 0)
            or cfg.CM_Get_Device_IDW(parent, name, 400, 0)):
        raise OSError("the adapter's USB port can't be found")
    port, size = c_ulong(), c_ulong(4)
    if cfg.CM_Get_DevNode_Registry_PropertyW(node, 0x1D, None, byref(port), byref(size), 0):     # CM_DRP_ADDRESS
        raise OSError("the adapter's USB port number can't be read")
    return name.value, port.value


class HubPort:
    """One port of a USB hub. Refuses to open unless a GameCube adapter is what's plugged into it."""

    def __init__(self, instance):
        hub, self.port = usb_port(instance)
        path = "\\\\?\\" + hub.replace("\\", "#") + "#{f18a0e88-c30c-11d0-8815-00a0c906bed8}"
        self.handle = usb._k32.CreateFileW(path, 0x40000000, 3, None, 3, 0, None)
        if self.handle in (None, usb.INVALID_HANDLE):
            raise ctypes.WinError(ctypes.get_last_error())
        info = (c_ubyte * 400)()                       # USB_NODE_CONNECTION_INFORMATION_EX
        info[0] = self.port
        self._ask(0x220448, info)
        found = info[12] | info[13] << 8, info[14] | info[15] << 8
        self.interval = None                           # milliseconds between polls, as Windows runs it now
        for pipe in range(min(info[27], 30)):
            if info[35 + 11 * pipe + 2] == 0x81:
                self.interval = info[35 + 11 * pipe + 6]
        if found != (0x057E, 0x0337):
            self.close()
            raise OSError("that USB port doesn't hold a GameCube adapter")

    def _ask(self, code, data):
        got = c_ulong()
        if not usb._k32.DeviceIoControl(c_void_p(self.handle), c_ulong(code), data, c_ulong(sizeof(data)),
                                        data, c_ulong(sizeof(data)), byref(got), None):
            error = ctypes.WinError(ctypes.get_last_error())
            self.close()
            raise error

    def cycle(self):
        self._ask(0x220444, (c_ulong * 2)(self.port, 0))        # IOCTL_USB_HUB_CYCLE_PORT

    def close(self):
        if self.handle is not None:
            usb._k32.CloseHandle(self.handle)
            self.handle = None


def measure(instance, wait=8.0):
    """Updates a second once the adapter is back, or None if it doesn't come back or is in use."""
    until = time.perf_counter() + wait
    while time.perf_counter() < until:
        time.sleep(0.3)
        path = dict(usb.list_adapters()).get(instance.upper())
        if not path:
            continue
        try:
            adapter = usb.GCAdapter(instance, path)
        except OSError:
            continue
        try:
            times, end = [], time.perf_counter() + 1.0
            while time.perf_counter() < end:
                if adapter.read() >= usb.REPORT_SIZE:
                    times.append(time.perf_counter())
            if len(times) > 10:
                return round((len(times) - 1) / (times[-1] - times[0]))
        except OSError:
            pass
        finally:
            adapter.close()
    return None


def polled_every(instance):
    """Milliseconds between polls right now, or None if it can't be read."""
    try:
        port = HubPort(instance)
    except OSError:
        return None
    port.close()
    return port.interval


def note(text):
    print(text)
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + text + "\n")


def set_rate(instance, rate):
    """Returns (worked, one line saying what happened)."""
    if rate != "default" and rate not in RATES:
        return False, "Pick 125, 250, 500, 1000 or default."
    if rate != "default" and not service_installed():
        return False, ("HIDUSBF isn't installed yet. Open HIDUSBF from the window, press Install Service once, "
                       "close it, then pick the rate again.")
    if not is_admin():
        return False, "This needs administrator rights."
    note(f"asked for {rate} on {instance}, polled every {polled_every(instance)} ms")
    try:
        device = Device(instance)
    except OSError as error:
        return False, f"That adapter isn't plugged in ({error.strerror})."
    try:
        names = device.filters()
        if rate == "default":
            device.set_interval(None)
            device.set_filters([n for n in names if n.lower() != FILTER])
        else:
            device.set_interval(RATES[rate])
            if FILTER not in [n.lower() for n in names]:
                device.set_filters(names + [FILTER])
        device.restart()
    except OSError as error:
        return False, f"Windows refused: {error.strerror}"
    finally:
        device.close()
    wanted = RATES["125" if rate == "default" else rate]
    speed, now = measure(instance), polled_every(instance)
    note(f"after restarting the adapter: polled every {now} ms, {speed} updates a second")
    if speed is None or now != wanted:
        try:
            port = HubPort(instance)
            port.cycle()
            port.close()
            speed, now = measure(instance), polled_every(instance)
            note(f"after power-cycling its USB port: polled every {now} ms, {speed} updates a second")
        except OSError as error:
            note(f"its USB port could not be power-cycled: {error}")
    if speed is None:
        return False, f"Saved {rate}, but the adapter didn't come back. Unplug it and plug it back in."
    if now != wanted:
        return False, f"Saved {rate}, but the adapter is still polled every {now} ms ({speed} updates a second)."
    text = f"Now polled {1000 // wanted} times a second."
    if speed < 0.9 * 1000 / wanted:
        return True, text + f" The adapter itself only answers {speed} times a second; that is its limit."
    return True, text + f" The adapter answers {speed} times a second."


def main():
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    try:
        worked, text = set_rate(sys.argv[1], sys.argv[2].lower())
    except Exception as error:          # the window is waiting for a result line
        worked, text = False, f"Something went wrong: {type(error).__name__}: {error}"
    note("RESULT " + text)
    return 0 if worked else 1


if __name__ == "__main__":
    sys.exit(main())
