"""Pack the app, the drivers' installers and its own copy of Python into one program:

    py setup\\build_portable.py        (writes GameCube Adapter as Xbox Controllers.exe)

The Python packed is the one running this script (a normal python.org install, with tkinter),
trimmed to what a program needs. The drivers still have to be installed once on each PC.
"""
import glob
import hashlib
import os
import py_compile
import subprocess
import sys
import tempfile
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
APP = os.path.join(ROOT, "app")
OUT = os.path.join(ROOT, "GameCube Adapter as Xbox Controllers.exe")
NEEDED = ["gamecube_xbox.py", "xbox_gui.pyw", "set_polling.py", "tray.py", "icon.ico",
          "ViGEmClient.dll", "ViGEmBusSetup_x64.msi"]
OPTIONAL = ["hidusbf.zip", "zadig-*.exe"]
PY = sys.base_prefix
TAG = f"python{sys.version_info[0]}{sys.version_info[1]}"
SKIP = {"site-packages", "test", "tests", "idlelib", "ensurepip", "turtledemo", "venv", "pydoc_data", "__pycache__"}
CSC = os.path.join(os.environ["SystemRoot"], "Microsoft.NET", "Framework64", "v4.0.30319", "csc.exe")


def standard_library(path):
    """The standard library, compiled, in one zip: far fewer files to copy to a USB stick."""
    lib = os.path.join(PY, "Lib")
    with tempfile.TemporaryDirectory() as temp, zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        compiled = os.path.join(temp, "module.pyc")
        for folder, folders, names in os.walk(lib):
            folders[:] = sorted(d for d in folders if d not in SKIP)
            for name in sorted(names):
                if name.endswith(".py"):
                    source = os.path.join(folder, name)
                    inside = os.path.relpath(source, lib).replace(os.sep, "/")
                    py_compile.compile(source, compiled, inside, doraise=True,
                                       invalidation_mode=py_compile.PycInvalidationMode.UNCHECKED_HASH)
                    archive.write(compiled, inside + "c")


def main():
    missing = [name for name in NEEDED if not os.path.exists(os.path.join(APP, name))]
    if missing:
        sys.exit("Missing from app: " + ", ".join(missing))
    files = {name: os.path.join(APP, name) for name in NEEDED}
    for pattern in OPTIONAL:
        found = sorted(glob.glob(os.path.join(APP, pattern)))
        if found:
            files[os.path.basename(found[-1])] = found[-1]
        else:
            print("not packed (not found):", pattern)
    for name in ("python.exe", "pythonw.exe", "python3.dll", TAG + ".dll", "vcruntime140.dll", "vcruntime140_1.dll",
                 "LICENSE.txt"):
        files["python/" + name] = os.path.join(PY, name)
    for path in glob.glob(os.path.join(PY, "DLLs", "*")):
        name = os.path.basename(path)
        if name.lower().endswith((".dll", ".pyd")) and "_test" not in name and not os.path.splitext(name)[0].endswith("_d"):
            files["python/DLLs/" + name] = path
    for folder, folders, names in os.walk(os.path.join(PY, "tcl")):
        folders[:] = [d for d in folders if d not in ("demos", "tzdata", "nmake")]
        for name in names:
            if not name.endswith((".lib", ".sh")):
                path = os.path.join(folder, name)
                files["python/" + os.path.relpath(path, PY).replace(os.sep, "/")] = path

    with tempfile.TemporaryDirectory() as temp:
        library = os.path.join(temp, "library.zip")
        standard_library(library)
        files[f"python/{TAG}.zip"] = library
        payload = os.path.join(temp, "payload.zip")
        with zipfile.ZipFile(payload, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
            for name, path in files.items():
                archive.write(path, name)
            # Only these folders are searched, so another Python on the PC can't get mixed in.
            archive.writestr(f"python/{TAG}._pth", f"{TAG}.zip\nDLLs\n..\n")
        build = os.path.join(temp, "build.txt")
        with open(payload, "rb") as source, open(build, "w", encoding="ascii") as f:
            f.write(hashlib.sha256(source.read()).hexdigest())
        subprocess.check_call([CSC, "/nologo", "/target:winexe", "/r:System.Windows.Forms.dll", "/r:System.Drawing.dll",
                               "/r:System.IO.Compression.dll", "/r:System.IO.Compression.FileSystem.dll",
                               "/win32icon:" + os.path.join(APP, "icon.ico"), f"/resource:{payload},payload.zip",
                               f"/resource:{build},build.txt", "/out:" + OUT, os.path.join(ROOT, "setup", "onefile.cs")])
    print(f"packed {len(files) + 1} files, Python {sys.version.split()[0]} -> {OUT} ({os.path.getsize(OUT)} bytes)")


if __name__ == "__main__":
    main()
