"""Feedback: the on-screen box (via the desktop), short chimes, and the voice."""
from __future__ import annotations

import math
import struct
import subprocess
import threading
import wave
from pathlib import Path

from . import config

CHIMES = {
    # name: list of (frequency Hz, duration s); soft sine with a smooth envelope
    "wake": [(660, 0.07), (880, 0.10)],
    "done": [(988, 0.09)],
    "error": [(440, 0.10), (330, 0.16)],
    "confirm": [(784, 0.08), (0, 0.05), (784, 0.08)],
    "timer": [(880, 0.15), (0, 0.08), (1047, 0.15), (0, 0.08), (1319, 0.25)],
    "cancel": [(587, 0.08), (440, 0.10)],
}


def make_chimes(folder: Path = config.SOUNDS):
    folder.mkdir(parents=True, exist_ok=True)
    rate = 48000
    for name, notes in CHIMES.items():
        frames = bytearray()
        for freq, dur in notes:
            n = int(rate * dur)
            for i in range(n):
                env = math.sin(math.pi * i / n) ** 2      # smooth fade in and out
                v = 0.22 * env * math.sin(2 * math.pi * freq * i / rate) if freq else 0.0
                frames += struct.pack("<h", int(v * 32767))
        with wave.open(str(folder / f"{name}.wav"), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(rate)
            w.writeframes(bytes(frames))


class Voice:
    """Piper text-to-speech, loaded once; espeak-ng if Piper is missing."""

    def __init__(self, name: str):
        self.name = name
        self._voice = None
        self._tried = False
        self._lock = threading.Lock()

    def _load(self):
        if self._tried:
            return self._voice
        self._tried = True
        path = config.MODELS / "piper" / f"{self.name}.onnx"
        try:
            try:
                from piper_tts import PiperVoice
            except ImportError:
                from piper import PiperVoice
            if path.exists():
                self._voice = PiperVoice.load(str(path))
        except Exception:
            self._voice = None
        return self._voice

    def say(self, text: str, on_start=None):
        with self._lock:
            v = self._load()
            if v is None:
                if on_start:
                    on_start()
                subprocess.run(["espeak-ng", "-s", "165", text], stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL)
                return
            rate = v.config.sample_rate
            player = subprocess.Popen(
                ["pw-play", "--raw", "--rate", str(rate), "--channels", "1", "--format", "s16",
                 "--media-role", "Notification", "-"],
                stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            if on_start:
                on_start()
            try:
                for chunk in v.synthesize(text):
                    data = getattr(chunk, "audio_int16_bytes", None)
                    if data is None:   # older piper returns raw bytes
                        data = chunk
                    player.stdin.write(data)
                player.stdin.close()
                player.wait(timeout=30)
            except Exception:
                player.kill()


class Feedback:
    def __init__(self, get_desk, cfg: dict):
        self.get_desk = get_desk
        self.cfg = cfg
        self.voice = Voice(cfg.get("voice", "en_US-lessac-medium"))
        self.speaking = threading.Event()

    def indicator(self, state: str, text: str = "", level: float = 0.0):
        try:
            self.get_desk().indicator(state, text, level)
        except Exception:
            pass

    def chime(self, name: str):
        if not self.cfg.get("chimes", True):
            return
        f = config.SOUNDS / f"{name}.wav"
        if f.exists():
            subprocess.Popen(["pw-play", "--media-role", "Notification", str(f)],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def speak(self, text: str | None, kind: str = "answer", wait: bool = False):
        """kind: 'answer' (spoken unless voice is off), 'always' (only if
        speak = always), 'must' (confirmations: always spoken)."""
        if not text:
            return
        mode = self.cfg.get("speak", "answers")
        if mode == "never" and kind != "must":
            return
        if kind == "always" and mode != "always":
            return

        def go():
            self.speaking.set()
            try:
                self.voice.say(text)
            finally:
                self.speaking.clear()

        if wait:
            go()
        else:
            threading.Thread(target=go, daemon=True).start()
