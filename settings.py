"""The saved choices, and the login autostart entry."""

import json
import math
import os

from gamma import COLDEST, WARMEST

HERE = os.path.dirname(os.path.abspath(__file__))
CONFIG_HOME = os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config")
PATH = os.path.join(CONFIG_HOME, "night-light", "settings.json")
AUTOSTART = os.path.join(CONFIG_HOME, "autostart", "night-light.desktop")
STEP = 50  # kelvin
DEFAULTS = {"on": False, "kelvin": 4000}


def to_percent(kelvin):
    """Warmth shown to people: 0 % is the normal screen, 100 % the warmest."""
    return round((COLDEST - kelvin) * 100 / (COLDEST - WARMEST))


def to_kelvin(percent):
    kelvin = COLDEST - percent * (COLDEST - WARMEST) / 100
    return int(max(WARMEST, min(COLDEST, round(kelvin / STEP) * STEP)))


def load(path=PATH):
    """Saved settings; anything missing or damaged falls back to the default."""
    result = dict(DEFAULTS)
    try:
        with open(path) as f:
            data = json.load(f)
    except (OSError, ValueError):
        return result
    if not isinstance(data, dict):
        return result
    if isinstance(data.get("on"), bool):
        result["on"] = data["on"]
    kelvin = data.get("kelvin")
    if type(kelvin) in (int, float) and math.isfinite(kelvin):
        result["kelvin"] = int(max(WARMEST, min(COLDEST, kelvin)))
    return result


def save(values, path=PATH):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + ".tmp", "w") as f:
        json.dump(values, f)
    os.replace(path + ".tmp", path)


def desktop_entry(arguments=""):
    command = f'/usr/bin/python3 "{os.path.join(HERE, "nightlight.py")}"'
    return ("[Desktop Entry]\n"
            "Type=Application\n"
            "Name=Night Light\n"
            "GenericName=Blue Light Filter\n"
            "Comment=Warm your screen to reduce blue light\n"
            f"Exec={command}{' ' + arguments if arguments else ''}\n"
            f"Icon={os.path.join(HERE, 'night-light.svg')}\n"
            "Terminal=false\n"
            "Categories=Utility;\n"
            "Keywords=night;light;blue;warm;redshift;eyes;\n"
            "StartupNotify=false\n"
            "StartupWMClass=night-light\n")


def autostart_enabled(path=AUTOSTART):
    return os.path.exists(path)


def set_autostart(enabled, path=AUTOSTART):
    if enabled:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            f.write(desktop_entry("--hidden"))
    elif os.path.exists(path):
        os.remove(path)
