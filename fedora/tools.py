"""fedora-ctl selftest | calibrate | accent-test"""
from __future__ import annotations

import json
import re
import subprocess
import sys
import time
import wave
from pathlib import Path

from . import config, system as sy
from .ctl import request

ACCENT_PHRASES = [
    "fedora open files", "fedora volume forty", "fedora go to workspace three",
    "fedora close this window", "fedora take a screenshot", "fedora bluetooth on",
    "fedora what time is it", "fedora turn the brightness down", "fedora night light on",
    "fedora move it to workspace two", "fedora fan quiet", "fedora lock the screen",
]


def _say(text: str, yes=False) -> dict:
    return request({"cmd": "say", "text": text, "yes": yes})


# ---------------------------------------------------------------- selftest
def selftest(args) -> int:
    """Run every safe command on this desktop and put everything back."""
    st = request({"cmd": "status"})
    desk = st.get("desktop")
    print(f"Fedora self-test on {desk} (model {st.get('model')})\n")
    rows = []

    def check(group, phrase, verify=None, yes=False):
        try:
            out = _say(phrase, yes)
            ok = out.get("ok", False)
            show = " · ".join(r.get("show", "") for r in out.get("results", [])) or out.get("error", "")
            if ok and verify:
                time.sleep(0.4)
                ok = bool(verify())
                if not ok:
                    show += "  (did not take effect)"
        except Exception as e:
            ok, show = False, str(e)
        rows.append((group, phrase, ok, show))
        print(f"  {'✓' if ok else '✗'} {group:<11} {phrase:<38} {show}")
        time.sleep(0.3)
        return ok

    vol, muted = sy.volume()
    check("volume", "volume twenty", lambda: sy.volume()[0] == 20)
    check("volume", "louder", lambda: sy.volume()[0] == 25)
    check("volume", "mute", lambda: sy.volume()[1])
    check("volume", "unmute", lambda: not sy.volume()[1])
    sy.set_volume(vol)
    sy.set_mute(muted)

    b = sy.brightness()
    check("brightness", "brightness thirty")
    check("brightness", "brightness down")
    _say(f"brightness {b}")

    for p in ("battery", "what time is it", "what is the date", "temperature", "disk space",
              "fan status", "what network am i on", "what is playing"):
        check("info", p)

    if desk == "gnome":
        night = sy.gsettings_get("org.gnome.settings-daemon.plugins.color", "night-light-enabled")
        check("night light", "night light on", lambda: sy.gsettings_get(
            "org.gnome.settings-daemon.plugins.color", "night-light-enabled") == "true")
        check("night light", "night light off")
        sy.gsettings_set("org.gnome.settings-daemon.plugins.color", "night-light-enabled", night)
        ban = sy.gsettings_get("org.gnome.desktop.notifications", "show-banners")
        check("settings", "do not disturb on")
        check("settings", "do not disturb off")
        sy.gsettings_set("org.gnome.desktop.notifications", "show-banners", ban)
    else:
        check("night light", "night light on")
        check("night light", "night light off")
        check("settings", "do not disturb on")
        check("settings", "do not disturb off")
    scheme = sy.gsettings_get("org.gnome.desktop.interface", "color-scheme")
    check("settings", "light mode")
    check("settings", "dark mode")
    sy.gsettings_set("org.gnome.desktop.interface", "color-scheme", scheme)
    check("settings", "keep the screen awake")
    check("settings", "allow sleep")

    check("timers", "timer five minutes")
    check("timers", "how long is left")
    check("timers", "cancel the timer")

    bt = sy.bt_powered()
    check("bluetooth", "bluetooth on", sy.bt_powered)
    if not bt:
        check("bluetooth", "bluetooth off", lambda: not sy.bt_powered())

    fan = "auto"
    check("fan", "fan quiet")
    check("fan", f"fan {fan}")

    check("workspaces", "go to workspace two")
    check("workspaces", "go to workspace one")
    check("workspaces", "next workspace")
    check("workspaces", "previous workspace")
    check("workspaces", "show the overview")
    time.sleep(0.6)
    check("workspaces", "show the overview")

    if check("apps", "open text editor"):
        time.sleep(2.0)
        check("apps", "switch to text editor")
        check("windows", "maximize")
        check("windows", "restore")
        check("windows", "snap left")
        check("windows", "center")
        check("windows", "fullscreen")
        check("windows", "exit fullscreen")
        if desk == "hyprland":
            check("windows", "float")
            check("windows", "tile")
        check("windows", "move it to workspace two")
        check("apps", "switch to text editor")
        check("windows", "minimize")
        check("windows", "undo")
        check("apps", "close text editor")
        _say("go to workspace one")

    if "--screenshot" in args:
        check("screenshot", "take a screenshot")
        check("screenshot", "screenshot this window")

    cfg = config.settings()
    if cfg.get("dry_run_power"):
        check("power", "log out", yes=True)
        check("power", "restart", yes=True)
        check("power", "power off", yes=True)
    else:
        print("  · power       skipped (set dry_run_power = true to test log out / restart / power off)")

    ok = sum(1 for r in rows if r[2])
    print(f"\n{ok}/{len(rows)} passed")
    return 0 if ok == len(rows) else 1


# ---------------------------------------------------------------- recording helpers
def _record(seconds: float, path: Path):
    subprocess.run(["timeout", str(seconds), "pw-record", "--rate", "16000", "--channels", "1",
                    "--format", "s16", str(path)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def _decode(model, path: Path, phrases: list[str]) -> dict:
    import vosk
    rec = vosk.KaldiRecognizer(model, 16000, json.dumps(phrases + ["[unk]"]))
    rec.SetWords(True)
    with wave.open(str(path)) as w:
        while (d := w.readframes(4000)):
            rec.AcceptWaveform(d)
    return json.loads(rec.FinalResult())


def accent_test(args) -> int:
    """Read the phrases shown on screen; then both models are scored on them."""
    import vosk
    vosk.SetLogLevel(-1)
    from .engine import Engine
    out = config.STATE_DIR / "accent-test"
    out.mkdir(parents=True, exist_ok=True)
    if "--score-only" not in args:
        from .desktops import detect
        desk = detect()
        for i in range(3, 0, -1):
            desk.indicator("timer", f"accent test starts in {i} · read each line aloud")
            time.sleep(1)
        for i, p in enumerate(ACCENT_PHRASES):
            desk.indicator("listening", f"say:  {p}  ({i + 1}/{len(ACCENT_PHRASES)})", 0.6)
            print(f"say: {p}", flush=True)
            _record(4.0, out / f"{i:02d}.wav")
        desk.indicator("done", "thanks · scoring")
    models = sorted(p.name for p in config.MODELS.glob("vosk-model-*"))
    scores = {}
    for name in models:
        m = vosk.Model(str(config.MODELS / name))
        eng = Engine(m)
        good = 0
        print(f"\n{name}")
        for i, p in enumerate(ACCENT_PHRASES):
            f = out / f"{i:02d}.wav"
            if not f.exists():
                continue
            res = _decode(m, f, eng.phrases)
            want = eng.parse(p)
            got = eng.parse(res.get("text", ""))
            same = bool(want and got and [(x.command.name, x.slots) for x in want] ==
                        [(x.command.name, x.slots) for x in got])
            fed = any(w["word"] == "fedora" for w in res.get("result", []))
            conf = [w["conf"] for w in res.get("result", []) if w["word"] == "fedora"]
            good += same
            print(f"  {'✓' if same else '✗'} {p:<40} heard: {res.get('text', '')!r}"
                  f"  wake conf {conf[0]:.2f}" if conf else
                  f"  {'✓' if same else '✗'} {p:<40} heard: {res.get('text', '')!r}  (no wake word)")
        scores[name] = good
    best = max(scores, key=scores.get) if scores else None
    print("\nscores:", scores, "\nbest:", best)
    return 0


def calibrate(args) -> int:
    """Measure the microphone on your own voice and suggest the input level.
    Records 8 s of talking and 4 s of quiet; Fedora is paused meanwhile.
    --apply sets the suggested level."""
    import array
    import math
    import vosk
    vosk.SetLogLevel(-1)
    from .desktops import detect
    cfg = config.settings()
    out = config.STATE_DIR / "calibrate"
    out.mkdir(parents=True, exist_ok=True)
    desk = detect()
    src = cfg["mic"] or "@DEFAULT_SOURCE@"
    rc, vol_txt = sy.run(["pactl", "get-source-volume", src])
    m_ = re.search(r"(\d+)%", vol_txt)
    now_pct = int(m_.group(1)) if m_ else 100
    prev = _ctl(["mode"]) or {}
    _ctl(["mode", "off"])
    try:
        for k in (3, 2, 1):
            desk.indicator("thinking", f"mic check · get ready to talk · {k}", 0)
            time.sleep(1)
        desk.indicator("listening", "talk normally · “Fedora, open files and move it to workspace two”", 0.6)
        _record(8, out / "talk.wav")
        desk.indicator("listening", "now stay quiet · 4 s", 0.1)
        _record(4, out / "quiet.wav")
        desk.indicator("done", "measured")
    finally:
        if prev.get("mode"):
            _ctl(["mode", prev["mode"]])

    def chunks(f):
        with wave.open(str(f)) as w:
            a = array.array("h", w.readframes(w.getnframes()))
        res = []
        for k in range(0, len(a) - 1600, 1600):
            c = a[k:k + 1600]
            rms = math.sqrt(sum(x * x for x in c) / len(c))
            pk = max(abs(x) for x in c)
            res.append((20 * math.log10(max(rms, 1) / 32768), 20 * math.log10(max(pk, 1) / 32768)))
        return res

    talk, quiet = chunks(out / "talk.wav"), chunks(out / "quiet.wav")
    if not talk:
        print("No audio recorded: is the microphone on?")
        return 1
    peaks = sorted(p for _, p in talk)
    loud = sorted(r for r, _ in talk)[int(len(talk) * 0.9)]
    p99 = peaks[int(len(peaks) * 0.99)]
    clipped = sum(1 for p in peaks if p > -1) / len(peaks)
    noise = sorted(r for r, _ in quiet)[len(quiet) // 2] if quiet else -90
    print(f"input level now     : {now_pct}%")
    print(f"loudest speech peaks: {p99:5.1f} dBFS   (clipping in {clipped:.0%} of the time)")
    print(f"speech level        : {loud:5.1f} dBFS")
    print(f"room noise          : {noise:5.1f} dBFS   (speech is {loud - noise:.0f} dB above it)")
    if loud - noise < 6:
        print("I could hardly hear speech. Talk while the box says so, a bit closer to the laptop.")
        return 1
    # Aim for speech peaks around -6 dBFS: loud enough, never clipping.
    change = -6.0 - p99 - (4.0 if clipped > 0.02 else 0.0)
    cur_db = 60 * math.log10(max(now_pct, 1) / 100)      # PipeWire volume is cubic
    best = int(round(100 * 10 ** ((cur_db + change) / 60) / 5) * 5)
    best = max(15, min(100, best))
    if abs(best - now_pct) < 5:
        print(f"suggested input level: {now_pct}% — already right")
    else:
        print(f"suggested input level: {best}%")
        if "--apply" in args:
            sy.run(["pactl", "set-source-volume", src, f"{best}%"])
            print(f"set to {best}%")
    return 0


def _ctl(argv):
    from .ctl import request
    try:
        return request({"cmd": argv[0], "mode": argv[1] if len(argv) > 1 else "--refresh"})
    except Exception:
        return None

