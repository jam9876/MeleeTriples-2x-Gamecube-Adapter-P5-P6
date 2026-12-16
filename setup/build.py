"""Pack the app into one self-extracting .bat:  py setup\\build.py  (writes GameCubeXboxSetup.bat)

The third-party files are not in the repository; the README says where each one comes from.
"""
import base64
import glob
import io
import os
import sys
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
APP = os.path.join(ROOT, "app")
OUT = os.path.join(ROOT, "GameCubeXboxSetup.bat")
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

buf = io.BytesIO()
with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
    for name in files:
        archive.write(os.path.join(APP, name), name)
payload = base64.b64encode(buf.getvalue()).decode("ascii")

with open(os.path.join(ROOT, "setup", "header.bat"), encoding="ascii") as f:
    lines = f.read().rstrip("\n").split("\n") + ["::PAYLOAD::"]
lines += [payload[i:i + 76] for i in range(0, len(payload), 76)]
with open(OUT, "w", encoding="ascii", newline="\r\n") as f:
    f.write("\n".join(lines) + "\n")
print(f"packed {len(files)} files -> {OUT} ({os.path.getsize(OUT)} bytes)")
