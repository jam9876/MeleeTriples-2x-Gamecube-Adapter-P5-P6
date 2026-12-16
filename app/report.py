"""A problem report: one text file that somebody can read through and send to the app's maker.

Nothing is sent from here. The user's name and the PC's name are taken out.
"""
import ctypes
import os
import platform
import re
import sys
import time

DISCORD = "ice_jam9876"      # who the reports go to
TAIL = 12_000       # characters of each log: the newest part


def tail(path):
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read()[-TAIL:].strip() or "(empty)"
    except OSError:
        return "(none)"


def scrub(text):
    """Takes out the user's folder, the user's name and the PC's name."""
    for value, instead in ((os.environ.get("USERPROFILE"), "%USERPROFILE%"),
                           (os.environ.get("COMPUTERNAME"), "(PC)"), (os.environ.get("USERNAME"), "(user)")):
        if value and len(value) > 1:
            for form in {value, value.replace("\\", "\\\\"), value.replace("\\", "/")}:
                # whole words only: a user called "port" must not blank out half the report
                text = re.sub(r"(?<!\w)" + re.escape(form) + r"(?!\w)", lambda match: instead, text, flags=re.IGNORECASE)
    return text


def build(version, facts, window_log, logs):
    """facts: (name, value) pairs. logs: (title, path) pairs."""
    lines = ["GameCube Adapter as Xbox Controllers - problem report",
             f"Send this file to {DISCORD} on Discord.", "", "What happened? (write it here): ", "",
             f"Made:     {time.strftime('%Y-%m-%d %H:%M:%S')}", f"App:      {version}",
             f"Windows:  {platform.platform()} {platform.machine()}", f"Python:   {sys.version.split()[0]}"]
    lines += [f"{name + ':':<9} {value}" for name, value in facts]
    for title, text in [("The app's window", window_log.strip() or "(empty)")] + [(title, tail(path)) for title, path in logs]:
        lines += ["", f"===== {title} =====", text]
    return scrub("\n".join(lines) + "\n")


def desktop():
    folder = ctypes.create_unicode_buffer(260)
    if ctypes.windll.shell32.SHGetFolderPathW(None, 0x10, None, 0, folder) == 0 and os.path.isdir(folder.value):
        return folder.value
    return os.path.expanduser("~")


def save(text, on_desktop=False):
    """Into the program's own folder, or onto the Desktop if asked (or if that folder can't be written to)."""
    name = time.strftime("GameCube adapter report %Y-%m-%d %H%M%S.txt")
    folders = [desktop()] if on_desktop else [os.path.dirname(os.path.abspath(__file__)), desktop()]
    for folder in folders:
        path = os.path.join(folder, name)
        try:
            with open(path, "w", encoding="utf-8-sig") as f:
                f.write(text)
            return path
        except OSError:
            if folder == folders[-1]:
                raise
