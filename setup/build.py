"""Pack the app into its installer:  py setup\\build.py  (writes GameCubeXboxSetup.exe)

The third-party files are not in the repository; the README says where each one comes from.
"""
import glob
import os
import subprocess
import sys
import tempfile
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
APP = os.path.join(ROOT, "app")
OUT = os.path.join(ROOT, "GameCubeXboxSetup.exe")
CSC = os.path.join(os.environ["SystemRoot"], "Microsoft.NET", "Framework64", "v4.0.30319", "csc.exe")
NEEDED = ["gamecube_xbox.py", "xbox_gui.pyw", "set_polling.py", "tray.py", "icon.ico", "GameCube Adapter as Xbox Controllers.exe",
          "ViGEmClient.dll", "ViGEmBusSetup_x64.msi"]
# Without these the matching button opens a download page, and setup asks for Python if it's missing.
OPTIONAL = ["hidusbf.zip", "zadig-*.exe", "offline/python-*-amd64.exe"]

missing = [name for name in NEEDED if not os.path.exists(os.path.join(APP, name))]
if missing:
    sys.exit("Missing from app: " + ", ".join(missing))
files = list(NEEDED)
for pattern in OPTIONAL:
    found = sorted(glob.glob(os.path.join(APP, pattern)))
    files += [os.path.relpath(path, APP).replace(os.sep, "/") for path in found[-1:]]
    if not found:
        print("not packed (not found):", pattern)

with tempfile.TemporaryDirectory() as temp:
    payload = os.path.join(temp, "payload.zip")
    with zipfile.ZipFile(payload, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for name in files:
            archive.write(os.path.join(APP, name), name)
    icon = os.path.join(APP, "icon.ico")
    subprocess.check_call([CSC, "/nologo", "/target:winexe", "/r:System.Windows.Forms.dll", "/r:System.Drawing.dll",
                           "/r:System.IO.Compression.dll", "/r:System.IO.Compression.FileSystem.dll",
                           "/win32icon:" + icon, f"/resource:{icon},icon.ico", f"/resource:{payload},payload.zip",
                           "/out:" + OUT, os.path.join(ROOT, "setup", "installer.cs")])
print(f"packed {len(files)} files -> {OUT} ({os.path.getsize(OUT)} bytes)")
