"""Microphone capture through PipeWire, and ducking other audio while listening."""
from __future__ import annotations

import json
import math
import os
import select
import subprocess
import array

from .system import run

RATE = 16000
CHUNK = 1600            # 100 ms of 16-bit mono
CHUNK_BYTES = CHUNK * 2


class Mic:
    """pw-record as a child process. Closing it releases the microphone
    (GNOME's privacy indicator goes away)."""

    def __init__(self, source: str = ""):
        self.source = source
        self.proc: subprocess.Popen | None = None

    @property
    def is_open(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    def open(self):
        if self.is_open:
            return
        # --raw: without it pw-record writes a Sun .au stream (header +
        # big-endian samples) to a pipe.
        cmd = ["pw-record", "--raw", "--rate", str(RATE), "--channels", "1", "--format", "s16",
               "--latency", "100ms", "-P", "{ application.name = \"Fedora voice assistant\" "
               "node.description = \"Fedora voice assistant\" media.role = \"Communication\" }"]
        if self.source:
            cmd += ["--target", self.source]
        cmd.append("-")
        self.proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                     bufsize=0)

    def close(self):
        if self.proc:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                self.proc.kill()
        self.proc = None

    def read(self, timeout: float = 0.5) -> bytes | None:
        """One 100 ms chunk, or None if nothing came in time / mic closed."""
        if not self.is_open:
            return None
        fd = self.proc.stdout.fileno()
        buf = b""
        while len(buf) < CHUNK_BYTES:
            r, _, _ = select.select([fd], [], [], timeout)
            if not r:
                return None
            data = os.read(fd, CHUNK_BYTES - len(buf))
            if not data:
                self.close()
                return None
            buf += data
        return buf

    def drain(self):
        """Throw away audio that piled up while we were busy."""
        if not self.is_open:
            return
        fd = self.proc.stdout.fileno()
        while True:
            r, _, _ = select.select([fd], [], [], 0)
            if not r:
                return
            if not os.read(fd, 65536):
                return


_floor = [-40.0]


def level(chunk: bytes) -> float:
    """0..1 loudness above the room's noise for the on-screen meter. The
    noise floor follows quiet moments quickly and loud ones slowly."""
    a = array.array("h", chunk)
    if not a:
        return 0.0
    mean = sum(a) / len(a)
    rms = math.sqrt(sum((x - mean) ** 2 for x in a) / len(a))
    db = 20 * math.log10(max(rms, 1) / 32768)
    f = _floor[0]
    _floor[0] = db if db < f else f + 0.05
    return max(0.0, min(1.0, (db - _floor[0] - 3) / 25))


class Ducker:
    """Lowers other playing streams while Fedora listens, then restores them."""

    def __init__(self, factor: float):
        self.factor = factor
        self.saved: dict[str, list[int]] = {}
        self.paused: list[str] = []
        self.keep_paused = False

    def duck(self):
        # Music playing while you talk is heard as talking, so media players
        # are paused (and resumed afterwards); anything else is turned down.
        if not self.paused:
            rc, out = run(["playerctl", "-a", "--format", "{{playerInstance}}|{{status}}",
                           "status"], timeout=2)
            names = []
            for line in out.splitlines() if rc == 0 else []:
                name, _, status = line.partition("|")
                if status.strip() == "Playing":
                    names.append(name.strip().rstrip("."))
            for n in names:
                run(["playerctl", "-p", n, "pause"], timeout=2)
            self.paused = names
            self.keep_paused = False
        if self.factor <= 0 or self.saved:
            return
        rc, out = run(["pactl", "-f", "json", "list", "sink-inputs"], timeout=3)
        if rc != 0:
            return
        try:
            streams = json.loads(out)
        except ValueError:
            return
        for s in streams:
            props = s.get("properties", {})
            if s.get("corked") or props.get("application.process.binary") == "pw-play":
                continue
            vols = [int(ch["value"]) for ch in s.get("volume", {}).values()]
            if not vols:
                continue
            idx = str(s["index"])
            self.saved[idx] = vols
            run(["pactl", "set-sink-input-volume", idx,
                 *[str(int(v * self.factor)) for v in vols]], timeout=2)

    def restore(self):
        for idx, vols in self.saved.items():
            run(["pactl", "set-sink-input-volume", idx, *map(str, vols)], timeout=2)
        self.saved.clear()
        if self.paused and not self.keep_paused:
            for n in self.paused:
                run(["playerctl", "-p", n, "play"], timeout=2)
        self.paused = []
        self.keep_paused = False
