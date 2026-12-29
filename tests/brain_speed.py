"""Time smart mode on a few sentences with different thread counts.

  python tests/brain_speed.py 4 6 8
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from fedora import config  # noqa: E402
from fedora.brain import Brain, build_catalog  # noqa: E402
from fedora.commands import COMMANDS  # noqa: E402
import fedora.brain  # noqa: E402

fedora.brain.PORT = 8764   # Fedora itself may be using 8763

SENTENCES = ["i can't see a thing on this screen", "it's way too quiet in here",
             "chuck chrome onto the third desktop", "put on something relaxing",
             "what's the capital of japan", "and brightness too", "yeah he said it was fine"]


def main():
    cfg = config.settings()
    for n in [int(a) for a in sys.argv[1:]] or [0]:
        b = Brain(log=lambda m: print("   ", m), model=cfg.get("brain_model", ""),
                  server=cfg.get("brain_server", ""), threads=n)
        b.enabled = True
        t = time.time()
        b.start(build_catalog(COMMANDS))
        if not b._ensure_ready():
            print("did not start"); return 1
        print(f"threads {n or 'auto'}: ready in {time.time() - t:.1f}s, {b.ram_mb()} MB")
        times = []
        for s in SENTENCES:
            t = time.time()
            ctx = "last command: volume fifty (volume 50)" if s.startswith("and") else ""
            out = b.understand(s, ctx)
            times.append(time.time() - t)
            print(f"   {times[-1]:.2f}s  {s!r} -> {out}")
        times.sort()
        print(f"   median {times[len(times) // 2]:.2f}s  worst {times[-1]:.2f}s")
        b.stop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
