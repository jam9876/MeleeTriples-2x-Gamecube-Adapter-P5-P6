"""Set one GameCube adapter's USB polling rate through the HIDUSBF driver.

    py set_polling.py <adapter ID> <125 | 250 | 500 | 1000 | default>

Does what HIDUSBF's own Setup does for one device: puts the hidusbf filter on it, stores the
poll interval, and restarts the device. Needs administrator rights, and HIDUSBF's service must
already be installed (its Setup > Install Service). "default" takes the filter off again.
The window with the adapter buttons starts this; its polling readout shows the result.
"""
import ctypes
import sys
import winreg
from ctypes import byref, c_ubyte, c_ulong, c_void_p, c_wchar_p, sizeof

RATES = {"1000": 1, "500": 2, "250": 4, "125": 8}      # updates a second -> milliseconds between polls
FILTER = "hidusbf"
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
        """Store (or with None remove) the poll interval where the hidusbf filter reads it."""
        key = self.api.SetupDiOpenDevRegKey(self.list, byref(self.data), 1, 0, 1, 0x20006)   # the device's own key, write
        if key in (None, INVALID):
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            if ms is None:
                self.adv.RegDeleteValueW(key, "bInterval")
            else:
                error = self.adv.RegSetValueExW(key, "bInterval", 0, 4, byref(c_ulong(ms)), 4)
                if error:
                    raise ctypes.WinError(error)
        finally:
            self.adv.RegCloseKey(key)

    def restart(self):
        change = PropChange(cbSize=8, InstallFunction=DIF_PROPERTYCHANGE, StateChange=3, Scope=1, HwProfile=0)
        if (not self.api.SetupDiSetClassInstallParamsW(self.list, byref(self.data), byref(change), sizeof(change))
                or not self.api.SetupDiCallClassInstaller(DIF_PROPERTYCHANGE, self.list, byref(self.data))):
            raise ctypes.WinError(ctypes.get_last_error())


def set_rate(instance, rate):
    if rate != "default" and rate not in RATES:
        return "Pick 125, 250, 500, 1000 or default."
    if rate != "default" and not service_installed():
        return ("HIDUSBF's service isn't installed yet. Open HIDUSBF from the window, press\n"
                "Install Service once, close it, then pick the rate again.")
    if not is_admin():
        return "This needs administrator rights."
    try:
        device = Device(instance)
    except OSError as error:
        return f"That adapter isn't plugged in ({error.strerror})."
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
        return f"Windows refused: {error.strerror}"
    finally:
        device.close()
    return None


def main():
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    problem = set_rate(sys.argv[1], sys.argv[2].lower())
    if problem:
        print("[!] " + problem)
        input("\nPress Enter to close.")
        return 1
    print(f"[i] Done: {sys.argv[2]}. The adapter was restarted; the window shows its new polling rate\n"
          "    in a second or two. If it still shows the old one, unplug the adapter and plug it back in.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
