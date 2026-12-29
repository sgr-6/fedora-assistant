"""Paths and settings. Settings live in ~/.config/fedora-assistant/*.toml."""
from __future__ import annotations

import os
import tomllib
from pathlib import Path

HOME = Path.home()
CONFIG_DIR = Path(os.environ.get("XDG_CONFIG_HOME", HOME / ".config")) / "fedora-assistant"
DATA_DIR = Path(os.environ.get("XDG_DATA_HOME", HOME / ".local/share")) / "fedora-assistant"
STATE_DIR = Path(os.environ.get("XDG_STATE_HOME", HOME / ".local/state")) / "fedora-assistant"
RUNTIME_DIR = Path(os.environ.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}"))
SOCKET = RUNTIME_DIR / "fedora-assistant.sock"
MODELS = DATA_DIR / "models"
SOUNDS = DATA_DIR / "sounds"
REPO = Path(__file__).resolve().parent.parent

DEFAULTS = {
    "model": "vosk-model-small-en-us-0.15",
    "mode": "auto",                # auto | wake | ptt | off
    "wake_word": "fedora",
    "wake_confidence": 0.6,       # Vosk word confidence needed for the wake word
    "command_seconds": 6.0,        # how long to wait for a command after the wake word
    "follow_up_seconds": 4.0,      # keep listening this long after a command
    "silence_seconds": 4.0,        # while talking, stop listening after this much quiet
    "answer_seconds": 10.0,        # how long answers (cpu, battery, weather…) stay on screen
    "brain_threads": 0,            # CPU threads for smart mode (0 = automatic)
    "brain_model": "",             # smart mode model (.gguf): full path or file name in the models folder
    "brain_server": "",            # llama-server program: full path ("" = the installed one)
    "brain_gpu": "off",            # off (CPU, GPU stays asleep) | on (offload to the GPU) | ac (GPU only when plugged in)
    "brain_gpu_layers": 99,        # model layers on the GPU when brain_gpu is on (99 = all)
    "duck_volume": 0.3,            # other audio drops to this while listening (0 = off)
    "speak": "answers",            # answers | always | never
    "chimes": True,
    "voice": "en_US-lessac-medium",
    "whisper": True,
    "whisper_model": "base.en",
    "confirm_seconds": 6.0,
    "power_countdown": 3,
    "dry_run_power": False,        # testing: never really log out / reboot / power off
    "mic": "",                     # PipeWire source name; empty = default
    "step_volume": 5,
    "step_brightness": 10,
    "log_text": True,              # write recognised text to the journal
}


def _load(name: str) -> dict:
    for d in (CONFIG_DIR, REPO / "config"):
        p = d / name
        if p.exists():
            with open(p, "rb") as f:
                return tomllib.load(f)
    return {}


def settings() -> dict:
    s = dict(DEFAULTS)
    s.update(_load("config.toml"))
    return s


def aliases() -> dict:
    return _load("aliases.toml")


def routines() -> dict:
    return _load("routines.toml").get("routine", {})
