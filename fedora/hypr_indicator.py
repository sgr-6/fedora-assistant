"""Hyprland feedback: the daemon writes small state files that the Quickshell
`fedora` config watches (no process per update), and pokes Waybar when the
listening mode changes."""
from __future__ import annotations

import json
import os
import subprocess
import time

from . import config

DIR = config.RUNTIME_DIR / "fedora-assistant"
WAYBAR_SIGNAL = 13  # custom/fedora uses "signal": 13 (9 and 11 are taken)


def _write(name: str, data: dict):
    DIR.mkdir(parents=True, exist_ok=True)
    tmp = DIR / f".{name}.tmp"
    tmp.write_text(json.dumps(data))
    os.replace(tmp, DIR / name)


def update(state: str, text: str, level: float, env: dict | None = None):
    _write("indicator.json", {"state": state, "text": text.lower(), "level": round(level, 2),
                              "t": time.time()})


def help(title: str, text: str, env: dict | None = None):
    _write("help.json", {"title": title.lower(), "text": text, "t": time.time()})


def set_mode(mode: str):
    # mode.json is written by the daemon for every desktop; just poke Waybar.
    subprocess.run(["pkill", f"-RTMIN+{WAYBAR_SIGNAL}", "-x", "waybar"],
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
