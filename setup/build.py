"""Pack the app into its installer:  py setup\\build.py  (writes GameCubeXboxSetup.exe)

The third-party files are not in the repository; the README says where each one comes from.
"""
import glob
import os
import re
import subprocess
import sys
import tempfile
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
APP = os.path.join(ROOT, "app")
OUT = os.path.join(ROOT, "GameCubeXboxSetup.exe")
CSC = os.path.join(os.environ["SystemRoot"], "Microsoft.NET", "Framework64", "v4.0.30319", "csc.exe")
NEEDED = ["gamecube_xbox.py", "xbox_gui.pyw", "set_polling.py", "tray.py", "report.py", "remove_drivers.py", "icon.ico", "CREDITS.txt",
          "ViGEmClient.dll", "ViGEmBusSetup_x64.msi"]
# Without these the matching button opens a download page, and setup asks for Python if it's missing.
OPTIONAL = ["hidusbf.zip", "zadig-*.exe", "offline/python-*-amd64.exe"]

PROGRAM = "GameCube Adapter as Xbox Controllers.exe"      # compiled below
missing = [name for name in NEEDED if not os.path.exists(os.path.join(APP, name))]
if missing:
    sys.exit("Missing from app: " + ", ".join(missing))
files = NEEDED + [PROGRAM]
for pattern in OPTIONAL:
    found = sorted(glob.glob(os.path.join(APP, pattern)))
    files += [os.path.relpath(path, APP).replace(os.sep, "/") for path in found[-1:]]
    if not found:
        print("not packed (not found):", pattern)

with open(os.path.join(APP, "xbox_gui.pyw"), encoding="utf-8") as f:
    VERSION = re.search(r'^VERSION = "([0-9.]+)"$', f.read(), re.M).group(1)      # the only place it's written
icon = os.path.join(APP, "icon.ico")


def compile_program(out, title, sources, *options):
    """One C# program, with the version and names Windows shows in its Properties."""
    info = os.path.join(temp, "info.cs")
    with open(info, "w", encoding="utf-8") as f:
        f.write("using System.Reflection;\n" + "".join(f'[assembly: {name}("{value}")]\n' for name, value in (
            ("AssemblyTitle", title), ("AssemblyProduct", "GameCube Adapter as Xbox Controllers"),
            ("AssemblyCompany", "jam9876"), ("AssemblyVersion", VERSION), ("AssemblyFileVersion", VERSION),
            ("AssemblyInformationalVersion", VERSION))))
    subprocess.check_call([CSC, "/nologo", "/target:winexe", "/r:System.Windows.Forms.dll", "/r:System.Drawing.dll",
                           "/win32icon:" + icon, *options, "/out:" + out, info, *sources])


with tempfile.TemporaryDirectory() as temp:
    compile_program(os.path.join(APP, "GameCube Adapter as Xbox Controllers.exe"), "GameCube Adapter as Xbox Controllers",
                    [os.path.join(APP, "xbox_launcher.cs")])
    uninstaller = os.path.join(temp, "Uninstall.exe")
    compile_program(uninstaller, "Uninstall GameCube Adapter as Xbox Controllers", [os.path.join(ROOT, "setup", "uninstaller.cs")])
    payload = os.path.join(temp, "payload.zip")
    with zipfile.ZipFile(payload, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for name in files:
            archive.write(os.path.join(APP, name), name)
        archive.write(uninstaller, "Uninstall.exe")
    compile_program(OUT, "GameCube Adapter Setup", [os.path.join(ROOT, "setup", "installer.cs")],
                    "/r:System.IO.Compression.dll", "/r:System.IO.Compression.FileSystem.dll",
                    f"/resource:{icon},icon.ico", f"/resource:{payload},payload.zip")
print(f"version {VERSION}: packed {len(files) + 1} files -> {OUT} ({os.path.getsize(OUT)} bytes)")
