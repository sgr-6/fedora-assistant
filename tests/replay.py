"""Play a recording through Fedora's real listening loop, at normal speed,
with every action switched off: shows what Fedora would have done.

  python tests/replay.py ~/.local/state/fedora-assistant/accent-test/session.wav [--brain]

Safe to run while Fedora itself is running: no socket, no sounds, no box,
music is not paused, nothing is executed.
"""
from __future__ import annotations

import sys
import time
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import fedora.brain  # noqa: E402
from fedora import daemon  # noqa: E402
from fedora.audio import RATE  # noqa: E402
from fedora.commands import Result  # noqa: E402

fedora.brain.PORT = 8764     # Fedora itself may be using 8763
CHUNK = int(RATE * 0.1) * 2  # 100 ms of 16-bit mono


class FileMic:
    def __init__(self, path: str, assistant):
        with wave.open(path) as w:
            assert w.getframerate() == RATE and w.getnchannels() == 1 and w.getsampwidth() == 2, \
                "needs 16 kHz mono 16-bit"
            self.data = w.readframes(w.getnframes())
        self.pos, self.a, self.t0 = 0, assistant, None

    is_open = True

    def open(self):
        pass

    def close(self):
        pass

    def drain(self):
        pass

    def read(self, timeout: float = 0.5):
        if self.t0 is None:
            self.t0 = time.time()
        if self.pos >= len(self.data):
            self.a.running = False
            return None
        # Real time: the gluing and silence rules depend on the clock.
        due = self.t0 + self.pos / (RATE * 2)
        if due > time.time():
            time.sleep(due - time.time())
        chunk = self.data[self.pos:self.pos + CHUNK]
        self.pos += CHUNK
        return chunk

    def now(self) -> float:
        return self.pos / (RATE * 2)


def main():
    path = sys.argv[1]
    use_brain = "--brain" in sys.argv
    A = daemon.Assistant
    A._socket_server = lambda self: None
    A._watch_power = lambda self: None
    A._watch_lock = lambda self: None
    A.effective_mode = lambda self: "wake"
    if not use_brain:
        fedora.brain.Brain.start = lambda self, catalog=None: setattr(self, "catalog", catalog or "")
    a = A()
    mic = FileMic(path, a)
    a.mic = mic
    a._new_wake()
    a.timers.load = lambda: None
    for name in ("chime", "speak", "indicator", "osd", "help"):
        if hasattr(a.feedback, name):
            setattr(a.feedback, name, lambda *x, **k: None)
    a.ducker.duck = lambda: None
    a.ducker.restore = lambda: None

    def would_run(parsed, ctx, from_routine=False):
        print(f"{mic.now():7.1f}s  WOULD RUN {[(p.command.name, p.slots) for p in parsed]}", flush=True)
        return [Result(ok=True, show="(replay)")]
    a.engine.run_parsed = would_run
    a.run()
    a.brain.stop()


if __name__ == "__main__":
    main()
