"""Take out the drivers that HIDUSBF and Zadig put on this PC. The uninstaller starts this.

    py remove_drivers.py [--dry-run] <result file> <hidusbf | winusb> ...

Needs administrator rights (not for --dry-run, which only says what it would do).
hidusbf: takes the filter off every device that uses it first, because a device whose filter driver is
         missing doesn't start. Only when none is left are the service and its file removed.
winusb:  removes the driver package Zadig made for the GameCube adapter, and no other.
One line per driver goes into the result file: "<name> ok" or "<name> <what went wrong>".
"""
import ctypes
import os
import re
import subprocess
import sys
import winreg

import set_polling

ENUM = r"SYSTEM\CurrentControlSet\Enum"
ADAPTER = r"USB\VID_057E&PID_0337"
WINDOWS = os.environ.get("SystemRoot", r"C:\Windows")


def subkeys(path):
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, path) as key:
            return [winreg.EnumKey(key, index) for index in range(winreg.QueryInfoKey(key)[0])]
    except OSError:
        return []


def value(path, name):
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, path) as key:
            return winreg.QueryValueEx(key, name)[0]
    except OSError:
        return None


def filtered_devices():
    """Every device, plugged in or not, that has the hidusbf filter."""
    found = []
    for bus in subkeys(ENUM):
        for device in subkeys(f"{ENUM}\\{bus}"):
            for instance in subkeys(f"{ENUM}\\{bus}\\{device}"):
                filters = value(f"{ENUM}\\{bus}\\{device}\\{instance}", "LowerFilters") or []
                if set_polling.FILTER in [str(name).lower() for name in filters]:
                    found.append(f"{bus}\\{device}\\{instance}")
    return found


def run(*command):
    done = subprocess.run(command, capture_output=True, text=True, errors="replace", creationflags=0x08000000)
    return done.returncode, (done.stdout + done.stderr).strip()


def remove_hidusbf(dry):
    for instance in filtered_devices():
        print("take the filter off", instance)
        if dry:
            continue
        device = set_polling.Device(instance)
        try:
            device.set_filters([name for name in device.filters() if name.lower() != set_polling.FILTER])
            for step in (lambda: device.set_interval(None), device.restart):
                try:
                    step()
                except OSError:
                    pass            # not plugged in, or no driver key: there's nothing to clear or restart
        finally:
            device.close()
    if not dry and filtered_devices():
        return "is still in use by a device, so it was left in place"
    driver = os.path.join(WINDOWS, "System32", "drivers", "hidusbf.sys")
    print("delete the service hidusbf and", driver)
    if dry:
        return "ok"
    if set_polling.service_installed():
        code, said = run(os.path.join(WINDOWS, "System32", "sc.exe"), "delete", "hidusbf")
        if code not in (0, 1072):           # 1072: already on its way out
            return f"could not be removed ({said or code})"
    try:
        os.remove(driver)
    except FileNotFoundError:
        pass
    except OSError:                         # still loaded: Windows deletes it at the next start
        ctypes.windll.kernel32.MoveFileExW(driver, None, 4)
    return "ok"


def adapter_packages():
    """The driver packages (oemNN.inf) Zadig made for the GameCube adapter."""
    found = set()
    for instance in subkeys(f"{ENUM}\\{ADAPTER}"):
        driver = value(f"{ENUM}\\{ADAPTER}\\{instance}", "Driver")
        key = rf"SYSTEM\CurrentControlSet\Control\Class\{driver}"
        inf = str(value(key, "InfPath") or "").lower()
        if driver and value(key, "ProviderName") == "libwdi" and re.fullmatch(r"oem\d+\.inf", inf):
            try:
                with open(os.path.join(WINDOWS, "INF", inf), "rb") as f:
                    text = f.read().replace(b"\0", b"").upper()
            except OSError:
                continue
            if set(re.findall(rb"VID_[0-9A-F]{4}&PID_[0-9A-F]{4}", text)) == {b"VID_057E&PID_0337"}:
                found.add(inf)
    return sorted(found)


def remove_winusb(dry):
    packages = adapter_packages()
    if not packages:
        return "was not found"
    for inf in packages:
        print("remove the driver package", inf)
        if not dry:
            code, said = run(os.path.join(WINDOWS, "System32", "pnputil.exe"), "/delete-driver", inf, "/uninstall", "/force")
            if code not in (0, 3010):       # 3010: done, after a restart
                return f"could not be removed ({said or code})"
    return "ok"


def main():
    arguments = sys.argv[1:]
    dry = "--dry-run" in arguments
    arguments = [a for a in arguments if a != "--dry-run"]
    jobs = {"hidusbf": remove_hidusbf, "winusb": remove_winusb}
    if len(arguments) < 2 or any(name not in jobs for name in arguments[1:]):
        sys.exit(__doc__)
    if not dry and not set_polling.is_admin():
        sys.exit("This needs administrator rights.")
    lines = []
    for name in arguments[1:]:
        try:
            lines.append(f"{name} {jobs[name](dry)}")
        except Exception as error:
            lines.append(f"{name} could not be removed ({type(error).__name__}: {error})")
    with open(arguments[0], "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    sys.exit(main())
