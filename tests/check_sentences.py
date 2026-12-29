"""Check tests/sentences.txt: what each sentence turns into.

  python tests/check_sentences.py            built-in phrasings only
  python tests/check_sentences.py --brain    also smart mode for the rest (starts the model)
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from fedora.commands import COMMANDS  # noqa: E402
import fedora.brain  # noqa: E402

fedora.brain.PORT = 8764   # Fedora itself may be using 8763
from fedora.engine import Engine  # noqa: E402


def load():
    rows = []
    files = sorted((ROOT / "tests").glob("sentences*.txt"))
    only = [a for a in sys.argv[1:] if a.endswith(".txt")]
    if only:
        files = [ROOT / "tests" / Path(a).name for a in only]
    for line in (l for f in files for l in f.read_text().splitlines()):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        said, _, want = line.partition("|")
        want = [] if want.strip() == "-" else [w.strip() for w in want.split(",")]
        rows.append((said.strip(), want))
    return rows


def duplicate_names() -> list[str]:
    """A name twice in one phrasing table silently drops the first list."""
    import ast
    out = []
    for node in ast.parse((ROOT / "fedora" / "phrasings.py").read_text()).body:
        if isinstance(node, ast.Assign) and isinstance(node.value, ast.Dict):
            keys = [k.value for k in node.value.keys if isinstance(k, ast.Constant)]
            out += [f"{node.targets[0].id}: {k}" for k in sorted({k for k in keys if keys.count(k) > 1})]
    return out


def main():
    if dup := duplicate_names():
        print("✗ same command twice in a phrasing table (the first list is lost):", ", ".join(dup))
    use_brain = "--brain" in sys.argv
    eng = Engine(None, "GNOME")
    names = {c.name for c in COMMANDS}
    rows = load()
    bad_names = sorted({w for _, ws in rows for w in ws if w not in names})
    if bad_names:
        print("unknown command names in sentences.txt:", bad_names)
    brain = None
    if use_brain:
        from fedora import config
        from fedora.brain import Brain, build_catalog
        cfg = config.settings()
        brain = Brain(log=lambda m: print("  [brain]", m), model=cfg.get("brain_model", ""),
                      server=cfg.get("brain_server", ""), threads=int(cfg.get("brain_threads", 0)))
        brain.enabled = True
        brain.start(build_catalog(COMMANDS))
        if not brain._ensure_ready():
            print("smart mode did not start")
            return 1
    ok = 0
    times = []
    for said, want in rows:
        p = eng.parse(said)
        got = [x.command.name for x in p] if p and not any(x.needs_free_text for x in p) else []
        how = "phrase"
        if not got and brain and not eng.is_prefix(said):     # as the daemon: unfinished commands are not guessed
            t = time.time()
            phrases, reply = brain.understand(said, "")
            times.append(time.time() - t)
            import re
            from fedora.brain import grounded
            asked = said.endswith("?") or re.match(r"^(what|who|when|where|why|how|which|is|are|can|do|does|tell me|define)\b", said)
            got = ["brain_reply"] if reply and asked else []
            for ph in phrases:
                q = eng.parse(ph)
                if q and not any(x.needs_free_text for x in q) and all(grounded(x, said, "", eng) for x in q):
                    got += [x.command.name for x in q]
            how = f"brain {times[-1]:.1f}s {phrases}{' reply=' + repr(reply) if reply else ''}"
        good = got == want
        ok += good
        if not good:
            print(f"✗ {said:48} want {want or '-'}  got {got or '-'}  ({how})")
    print(f"\n{ok}/{len(rows)} right")
    if times:
        times.sort()
        print(f"smart mode: {len(times)} sentences, median {times[len(times) // 2]:.2f}s, worst {times[-1]:.2f}s")
    if brain:
        brain.stop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
