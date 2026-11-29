#!/usr/bin/python3
"""Add Night Light to the app menu, the desktop and login (all in your home, no root).

install.py          install
install.py remove   restore the colours and take the shortcuts away again
"""

import hashlib
import os
import subprocess
import sys

import settings

DATA_HOME = os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share")
MENU = os.path.join(DATA_HOME, "applications", "night-light.desktop")


def desktop_folder():
    try:
        return subprocess.run(["xdg-user-dir", "DESKTOP"], capture_output=True, text=True,
                              check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return os.path.expanduser("~/Desktop")


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(text)


def main():
    shortcut = os.path.join(desktop_folder(), "night-light.desktop")
    if sys.argv[1:] == ["remove"]:
        subprocess.run([sys.executable, os.path.join(settings.HERE, "nightlight.py"), "--quit"])
        settings.set_autostart(False)
        for path in (MENU, shortcut):
            if os.path.exists(path):
                os.remove(path)
        print("Night Light shortcuts removed. Delete this folder to remove the program.")
        return
    entry = settings.desktop_entry()
    write(MENU, entry)
    write(shortcut, entry)
    os.chmod(shortcut, 0o755)
    # XFCE asks "untrusted launcher?" unless the file is marked as trusted.
    checksum = hashlib.sha256(entry.encode()).hexdigest()
    try:
        subprocess.run(["gio", "set", "-t", "string", shortcut, "metadata::xfce-exe-checksum", checksum],
                       check=False)
    except OSError:
        print("gio is not installed: the desktop may ask whether to trust the shortcut.")
    settings.set_autostart(True)
    print(f"Installed:\n  {MENU}\n  {shortcut}\n  {settings.AUTOSTART}")


if __name__ == "__main__":
    main()
