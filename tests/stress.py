"""Stress test the built-in understanding: every single-command sentence in
tests/sentences*.txt is wrapped in random polite openings and endings, and
random pairs are joined ("... and then ..."). Reports accuracy and speed.

  python tests/stress.py [count] [seed]
"""
from __future__ import annotations

import random
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from fedora.engine import Engine  # noqa: E402

LEADS = ["", "", "please", "can you", "could you please", "hey fedora", "fedora", "okay", "ok fedora",
         "i want you to", "go ahead and", "let's", "can you please", "would you", "quickly", "hey",
         "um", "so", "now", "alright", "i need you to", "do me a favor and", "kindly", "just",
         "fedora could you", "yeah", "maybe"]
TRAILS = ["", "", "please", "for me", "now", "thanks", "right now", "if you can", "thank you",
          "please fedora", "quickly", "real quick", "okay", "for me please", "right away"]
JOINS = [" and ", " and then ", " then ", " and also ", " plus ", " after that ", " fedora ", " and finally "]
# These change meaning with "now", "too" etc. or are free text: not wrapped.
SKIP = {"search", "youtube", "youtube_music", "note", "remind", "type", "spell", "define", "convert", "calc",
        "correction", "same_for", "weather_in", "time_in", "random_number", "keys", "find_file", "open_file"}


def load():
    rows = []
    for f in sorted((ROOT / "tests").glob("sentences*.txt")):
        for line in f.read_text().splitlines():
            line = line.strip()
            if not line or line.startswith("#") or line.startswith("harder"):
                continue
            said, _, want = line.partition("|")
            want = [w.strip() for w in want.split(",") if w.strip() and w.strip() != "-"]
            if len(want) == 1 and want[0] not in SKIP:
                rows.append((said.strip(), want))
    return rows


def main():
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 1500
    rnd = random.Random(int(sys.argv[2]) if len(sys.argv) > 2 else 7)
    eng = Engine(None, "GNOME")
    base = [(s, w) for s, w in load() if [x.command.name for x in (eng.parse(s) or [])] == w]
    print(f"{len(base)} base sentences that already parse")
    ok, bad, times = 0, [], []
    for _ in range(n):
        a = rnd.choice(base)
        parts = [a]
        if rnd.random() < 0.35:
            parts.append(rnd.choice(base))
        said = ""
        for k, (s, _) in enumerate(parts):
            piece = " ".join(x for x in (rnd.choice(LEADS) if k == 0 or rnd.random() < 0.3 else "", s,
                                         rnd.choice(TRAILS)) if x)
            said += (rnd.choice(JOINS) if k else "") + piece
        want = [w for _, ws in parts for w in ws]
        want = [w for k, w in enumerate(want) if k == 0 or w != want[k - 1]]   # same twice runs once
        t = time.perf_counter()
        p = eng.parse(said)
        times.append(time.perf_counter() - t)
        got = [x.command.name for x in p] if p and not any(x.needs_free_text for x in p) else []
        if got == want:
            ok += 1
        else:
            bad.append((said, want, got))
    seen = set()
    for said, want, got in bad:
        key = (tuple(want), tuple(got))
        if key in seen:
            continue
        seen.add(key)
        print(f"✗ {said!r:78} want {want} got {got or '-'}")
    times.sort()
    print(f"\n{ok}/{n} right ({100 * ok / n:.1f}%), {len(seen)} distinct kinds of miss")
    print(f"parse time: median {times[len(times) // 2] * 1000:.1f} ms, "
          f"95% {times[int(len(times) * .95)] * 1000:.1f} ms, worst {times[-1] * 1000:.0f} ms")


if __name__ == "__main__":
    main()
