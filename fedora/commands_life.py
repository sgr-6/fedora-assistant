"""Everyday commands: context ("same for chrome", "no, I meant three"),
files and notes, alarms, stopwatch, dates, unit conversion, spelling and
definitions, and looking after the system. Registered with @cmd like the rest."""
from __future__ import annotations

import datetime as dt
import difflib
import os
import re
import threading
import time
from pathlib import Path

from . import system as sy
from .commands import Fail, Result, _app, _app_windows, cmd
from .commands_more import calculate
from .numbers import to_words

HOME = Path.home()
NOTES = HOME / "Documents" / "Notes" / "fedora-notes.md"


def _say_list(items: list[str]) -> str:
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


# ====================================================================== context
@cmd("same_for", "[and] [now] [do] [the] same (for|with|to) {app}", "[and] [now] [do] (that|it) (for|with|to) {app} [too|as well]",
     "[and] {app} (too|as well)", group="assistant",
     help="do the same for chrome · no, I meant workspace three · what did you just do · go back to where I was")
def same_for(ctx, app):
    last = ctx.last_command
    if not last or "app" not in last[1]:
        raise Fail("I don't know what to do with it")
    command, slots = last
    return ctx.engine.execute_one(command, {**slots, "app": app}, ctx)


@cmd("correction", "(no|nope|not that|wrong) [i meant|i said] {text}", "i (meant|said) {text}",
     "(no|not) {text} i meant", group="assistant")
def correction(ctx, text):
    """ "no, three" / "I meant chrome" / "no, open firefox": undo the last
    command and do the corrected one."""
    eng = ctx.engine
    last = ctx.last_command
    new = None
    if last:
        command, slots = last
        # Just a new value for the last command ("no, three", "I meant chrome").
        spoken = eng.prepare(text)
        for name in slots:
            table = eng.tables.get(name)
            if table and spoken in table.values:
                new = (command, {**slots, name: table.values[spoken]})
                break
    if new is None:
        parsed = eng.parse(text)
        if not parsed or any(p.needs_free_text for p in parsed):
            raise Fail("Sorry, what did you mean")
        new = [(p.command, p.slots) for p in parsed]
    else:
        new = [new]
    # Undo the mistake first when it can be undone.
    if last and ctx.undo_stack and ctx.undo_stack[-1][0] == last[0].name:
        _, fn = ctx.undo_stack.pop()
        try:
            fn()
        except Exception:
            pass
    results = [eng.execute_one(c, s, ctx) for c, s in new]
    r = results[-1]
    r.show = " · ".join(x.show for x in results if x.show)
    return r


@cmd("what_did", "what did you [just] do", "what (was|happened) (that|just now)", "what did you (hear|understand)",
     group="assistant")
def what_did(ctx):
    shown = getattr(ctx, "last_show", "")
    heard = getattr(ctx, "last_heard", "")
    if not shown:
        return Result(show="nothing yet", say="I haven't done anything yet.")
    return Result(show=f"heard “{heard}” → {shown}", say=f"I heard {heard}, and did: {shown}.")


@cmd("switch_back", "(go|switch|take me) back to where i was", "(switch|go) back to [the] (last|previous|other) (app|window)",
     "[the] (previous|last) (app|window)", "switch back", group="windows")
def switch_back(ctx):
    wins = [w for w in ctx.desk.windows() if not w.get("minimized")]
    others = [w for w in wins if not w.get("focused")]
    if not others:
        raise Fail("There is no other window")
    w = others[0]
    ctx.desk.window("focus", ctx.desk.window_target(w))
    return Result(show=w.get("name") or "back")


# ====================================================================== files and notes
SKIP_DIRS = {"node_modules", "venv", ".venv", "__pycache__", "site-packages", "target", "build", "dist"}
SEARCH_ROOTS = ["Desktop", "Documents", "Downloads", "Pictures", "Music", "Videos", "Projects", "dotfiles"]


def _norm(s: str) -> str:
    s = re.sub(r"\.[a-z0-9]{1,5}$", "", s.lower())
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


def find_files(query: str, limit=5, seconds=3.0) -> list[Path]:
    q = _norm(query)
    q = re.sub(r"\b(the|my|a|file|document|called|named)\b", " ", q)
    q = re.sub(r"\s+", " ", q).strip()
    if not q:
        return []
    qwords = q.split()
    end = time.time() + seconds
    scored = []
    for root in SEARCH_ROOTS + [""]:
        base = HOME / root
        if not base.is_dir():
            continue
        depth0 = len(base.parts)
        for dirpath, dirs, files in os.walk(base):
            if time.time() > end:
                break
            if root == "":
                dirs[:] = []          # only the top of home itself
            else:
                dirs[:] = [d for d in dirs if not d.startswith(".") and d not in SKIP_DIRS
                           and len(Path(dirpath).parts) - depth0 < 6]
            for f in files:
                if f.startswith("."):
                    continue
                n = _norm(f)
                if all(w in n for w in qwords):
                    score = 1.0 + (0.2 if n == q else 0)
                else:
                    score = difflib.SequenceMatcher(None, q, n).ratio()
                if score >= 0.72:
                    p = Path(dirpath) / f
                    try:
                        mt = p.stat().st_mtime
                    except OSError:
                        continue
                    scored.append((score, mt, p))
    scored.sort(key=lambda x: (-x[0], -x[1]))
    return [p for _, _, p in scored[:limit]]


def _open_path(p: Path):
    sy.spawn(["gio", "open", str(p)])


@cmd("open_file", "open [the|my] file [called|named] {text}", "open [the|my] {text} (file|document|pdf|spreadsheet)",
     group="files", help="open my resume file · find the file called budget · open the latest download")
def open_file(ctx, text):
    hits = find_files(text)
    if not hits:
        raise Fail(f"I couldn't find a file called {text}")
    _open_path(hits[0])
    return Result(show=f"opening {hits[0].name}")


@cmd("find_file", "(find|locate|search for|look for) [the|my] (file|document) [called|named] {text}",
     "where is [the|my] {text} (file|document)", "(find|locate) my {text}", group="files")
def find_file(ctx, text):
    hits = find_files(text)
    if not hits:
        raise Fail(f"I couldn't find a file called {text}")
    sy.spawn(["nautilus", "--select", str(hits[0])])
    where = str(hits[0].parent).replace(str(HOME), "home")
    extra = f" · {len(hits) - 1} more" if len(hits) > 1 else ""
    return Result(show=f"{hits[0].name} in {where}{extra}", say=f"Found {hits[0].stem} in {where.split('/')[-1]}.")


@cmd("recent_files", "(show|open) [me] [my] recent (files|documents)", "recent files", group="files")
def recent_files(ctx):
    sy.spawn(["nautilus", "recent:///"])
    return Result(show="recent files")


def _newest(folder: Path, exts: tuple = ()) -> Path | None:
    try:
        files = [p for p in folder.iterdir() if p.is_file() and not p.name.startswith(".")
                 and not p.name.endswith((".part", ".crdownload")) and (not exts or p.suffix.lower() in exts)]
    except OSError:
        return None
    return max(files, key=lambda p: p.stat().st_mtime, default=None)


@cmd("latest_download", "open [the|my] (latest|last|newest|most recent) download", "open what i [just] downloaded",
     group="files")
def latest_download(ctx):
    p = _newest(HOME / "Downloads")
    if not p:
        raise Fail("Your downloads folder is empty")
    _open_path(p)
    return Result(show=f"opening {p.name}")


@cmd("latest_screenshot", "(open|show) [me] [the|my] (latest|last|newest|most recent) screenshot", group="files")
def latest_screenshot(ctx):
    best = None
    for d in (HOME / "Pictures" / "Screenshots", HOME / "Pictures"):
        p = _newest(d, (".png", ".jpg", ".jpeg", ".webp"))
        if p and (not best or p.stat().st_mtime > best.stat().st_mtime):
            best = p
    if not best:
        raise Fail("There are no screenshots")
    _open_path(best)
    return Result(show=f"opening {best.name}")


def _notes() -> list[str]:
    try:
        return [l[2:].strip() for l in NOTES.read_text().splitlines() if l.startswith("- ")]
    except OSError:
        return []


@cmd("note", "(take|make|write|add) [a] note [that|saying|to] {text}", "note (that|down) {text}",
     "remember (that|to) {text}", "add {text} to my notes", group="files",
     help="note that the meeting is at 5 · read my last note · open my notes")
def note(ctx, text):
    NOTES.parent.mkdir(parents=True, exist_ok=True)
    if not NOTES.exists():
        NOTES.write_text("# Notes from Fedora\n\n")
    stamp = dt.datetime.now().strftime("%d %b %H:%M")
    with NOTES.open("a") as f:
        f.write(f"- {text}  _({stamp})_\n")

    def undo():
        lines = NOTES.read_text().splitlines(keepends=True)
        for i in range(len(lines) - 1, -1, -1):
            if lines[i].startswith("- "):
                del lines[i]
                break
        NOTES.write_text("".join(lines))
    return Result(show=f"noted: {text}", say="Noted.", undo=undo)


def _strip_stamp(n: str) -> str:
    return re.sub(r"\s+_\(.*\)_$", "", n)


@cmd("read_note", "read [me] [my] (last|latest) note", "what (was|is) my (last|latest) note", group="files")
def read_note(ctx):
    n = _notes()
    if not n:
        return Result(show="no notes", say="You have no notes.")
    return Result(show=_strip_stamp(n[-1]), say=_strip_stamp(n[-1]))


@cmd("read_notes", "read [me] my notes", "what (are|were) my notes", "what did i (ask|tell) you to remember",
     group="files")
def read_notes(ctx):
    n = [_strip_stamp(x) for x in _notes()[-3:]]
    if not n:
        return Result(show="no notes", say="You have no notes.")
    return Result(show=" · ".join(n), say=". ".join(n) + ".")


@cmd("open_notes", "(open|show) [me] my notes", group="files")
def open_notes(ctx):
    if not NOTES.exists():
        NOTES.parent.mkdir(parents=True, exist_ok=True)
        NOTES.write_text("# Notes from Fedora\n\n")
    _open_path(NOTES)
    return Result(show="notes")


@cmd("delete_note", "(delete|remove) [my] (last|latest) note", group="files")
def delete_note(ctx):
    n = _notes()
    if not n:
        raise Fail("You have no notes")
    lines = NOTES.read_text().splitlines(keepends=True)
    for i in range(len(lines) - 1, -1, -1):
        if lines[i].startswith("- "):
            gone = lines.pop(i)
            break
    NOTES.write_text("".join(lines))

    def undo():
        with NOTES.open("a") as f:
            f.write(gone)
    return Result(show=f"deleted: {_strip_stamp(gone[2:].strip())}", undo=undo)


# ====================================================================== alarm
CLOCK_WORDS = {"noon": (12, 0), "midday": (12, 0), "midnight": (0, 0)}


def parse_clock(text: str) -> tuple[int, int, str] | None:
    """ "seven thirty am", "half past six", "quarter to eight in the evening",
    "six forty five", "noon" -> (hour, minute, "am"/"pm"/"")."""
    t = text.lower().replace("o'clock", "").replace("o clock", "").replace(".", " ")
    t = re.sub(r"\b(at|for|the|tomorrow|today)\b", " ", t)
    ampm = ""
    if re.search(r"\b(a ?m|in the morning|morning)\b", t):
        ampm = "am"
    elif re.search(r"\b(p ?m|in the (evening|afternoon)|evening|afternoon|tonight|at night|night)\b", t):
        ampm = "pm"
    t = re.sub(r"\b(a ?m|p ?m|in the (morning|evening|afternoon)|morning|evening|afternoon|tonight|at night|night)\b",
               " ", t)
    t = re.sub(r"\b(in|at)\s*$", "", t.strip())
    t = re.sub(r"\s+", " ", t).strip()
    for w, (h, m) in CLOCK_WORDS.items():
        if t == w:
            return h, m, "x"
    num = {to_words(i): i for i in range(0, 60)}
    num.update({str(i): i for i in range(0, 60)})

    def val(s):
        s = s.strip()
        if s in num:
            return num[s]
        m = re.fullmatch(r"(\d{1,2})[: ](\d{2})", s)
        return None if not m else None

    m = re.fullmatch(r"(half|quarter|[a-z ]+?) (past|to|after|before) ([a-z ]+)", t)
    if m:
        mins = 30 if m.group(1) == "half" else 15 if m.group(1) == "quarter" else val(m.group(1).replace(" minutes", ""))
        h = val(m.group(3))
        if mins is None or h is None:
            return None
        if m.group(2) in ("to", "before"):
            h, mins = (h - 1) % 24, 60 - mins
        return h, mins, ampm
    m = re.fullmatch(r"(\d{1,2}) ?: ?(\d{2})", t)
    if m:
        return int(m.group(1)), int(m.group(2)), ampm
    words = t.split()
    for cut in range(1, len(words) + 1):
        h = val(" ".join(words[:cut]))
        rest = " ".join(words[cut:])
        if h is None or h > 23:
            continue
        if not rest:
            return h, 0, ampm
        rest = re.sub(r"^oh ", "", rest)
        mn = val(rest)
        if mn is not None:
            return h, mn, ampm
    return None


def next_time(h: int, m: int, ampm: str) -> dt.datetime:
    now = dt.datetime.now()
    cands = []
    if ampm == "x" or h > 12:
        cands = [h]
    elif ampm == "am":
        cands = [h % 12]
    elif ampm == "pm":
        cands = [h % 12 + 12]
    else:
        cands = [h % 12, h % 12 + 12]
    best = None
    for hh in cands:
        t = now.replace(hour=hh, minute=m, second=0, microsecond=0)
        if t <= now:
            t += dt.timedelta(days=1)
        if best is None or t < best:
            best = t
    return best


@cmd("alarm", "(set|make) [an|the] alarm (for|at) {text}", "alarm (for|at) {text}", "wake me [up] at {text}",
     "remind me at {text}", group="timers", help="alarm for 7 30 am · wake me up at six · start a stopwatch")
def alarm(ctx, text):
    c = parse_clock(text)
    if not c:
        raise Fail("What time should the alarm be")
    when = next_time(*c)
    secs = int((when - dt.datetime.now()).total_seconds())
    label = when.strftime("%-I:%M %p").lower()
    ctx.timers.add(secs, f"alarm, it's {label}")
    day = "tomorrow" if when.date() != dt.date.today() else "today"
    return Result(show=f"alarm {label} {day}", say=f"Alarm set for {label} {day}.")


_stopwatch = {"start": None, "lap": None}


@cmd("stopwatch_start", "(start|begin) [a|the] stopwatch", "stopwatch (start|go)", "start timing", group="timers")
def stopwatch_start(ctx):
    _stopwatch["start"] = time.time()
    return Result(show="stopwatch started")


def _clock_text(secs: float) -> str:
    secs = int(secs)
    h, r = divmod(secs, 3600)
    m, s = divmod(r, 60)
    parts = ([f"{h} hours"] if h else []) + ([f"{m} minutes"] if m else []) + [f"{s} seconds"]
    return " ".join(parts) if h or m else f"{s} seconds"


@cmd("stopwatch_stop", "(stop|end) [the] stopwatch", "stop timing", group="timers")
def stopwatch_stop(ctx):
    if not _stopwatch["start"]:
        raise Fail("The stopwatch isn't running")
    t = time.time() - _stopwatch["start"]
    _stopwatch["start"] = None
    return Result(show=f"stopwatch {int(t // 60)}:{int(t % 60):02d}", say=_clock_text(t) + ".")


@cmd("stopwatch_read", "(check|read) [the] stopwatch", "how long has it been", "stopwatch time", group="timers")
def stopwatch_read(ctx):
    if not _stopwatch["start"]:
        raise Fail("The stopwatch isn't running")
    t = time.time() - _stopwatch["start"]
    return Result(show=f"stopwatch {int(t // 60)}:{int(t % 60):02d}", say=_clock_text(t) + ".")


# ====================================================================== dates
MONTHS = ["january", "february", "march", "april", "may", "june", "july", "august", "september",
          "october", "november", "december"]
ORD = {"first": 1, "second": 2, "third": 3, "fourth": 4, "fifth": 5, "sixth": 6, "seventh": 7, "eighth": 8,
       "ninth": 9, "tenth": 10, "eleventh": 11, "twelfth": 12, "thirteenth": 13, "fourteenth": 14,
       "fifteenth": 15, "sixteenth": 16, "seventeenth": 17, "eighteenth": 18, "nineteenth": 19,
       "twentieth": 20, "thirtieth": 30}
for _t in ("twenty", "thirty"):
    for _u, _n in (("first", 1), ("second", 2), ("third", 3), ("fourth", 4), ("fifth", 5), ("sixth", 6),
                   ("seventh", 7), ("eighth", 8), ("ninth", 9)):
        if _t == "thirty" and _n > 1:
            continue
        ORD[f"{_t} {_u}"] = (20 if _t == "twenty" else 30) + _n
HOLIDAYS = {"christmas": (12, 25), "christmas eve": (12, 24), "new year": (1, 1), "new years": (1, 1),
            "new year's day": (1, 1), "new years eve": (12, 31), "new year's eve": (12, 31),
            "valentine's day": (2, 14), "valentines day": (2, 14), "halloween": (10, 31),
            "independence day": (8, 15), "republic day": (1, 26), "gandhi jayanti": (10, 2),
            "the end of the year": (12, 31), "end of the year": (12, 31)}


def parse_date(text: str) -> dt.date | None:
    t = re.sub(r"\b(the|of|on)\b", " ", text.lower())
    t = re.sub(r"\s+", " ", t).strip()
    today = dt.date.today()
    md = None
    for name, v in HOLIDAYS.items():
        if t == re.sub(r"\b(the|of)\b ?", "", name).strip() or text.lower().strip() == name:
            md = v
    if md is None:
        mon = next((i + 1 for i, m in enumerate(MONTHS) if re.search(rf"\b{m}\b", t)), None)
        if not mon:
            return None
        rest = re.sub(rf"\b{MONTHS[mon - 1]}\b", " ", t).strip()
        rest = re.sub(r"\s+", " ", rest)
        day = ORD.get(rest)
        if day is None:
            nums = {to_words(i): i for i in range(1, 32)}
            day = nums.get(rest, int(rest) if rest.isdigit() else None)
        if not day:
            return None
        md = (mon, day)
    try:
        d = dt.date(today.year, *md)
    except ValueError:
        return None
    if d < today:
        d = dt.date(today.year + 1, *md)
    return d


@cmd("days_until", "how many (days|weeks) (until|till|to|left until|left till|before) {text}",
     "how (long|far) [is it] (until|till|to) {text}", "(days|countdown) (until|till|to) {text}", group="info",
     help="how many days until christmas · convert 5 km to miles · spell necessary · define serendipity")
def days_until(ctx, text):
    d = parse_date(text)
    if not d:
        raise Fail("I don't know that date")
    n = (d - dt.date.today()).days
    when = d.strftime("%A %-d %B")
    if n == 0:
        return Result(show=f"{text} is today", say="That's today!")
    return Result(show=f"{n} days · {when}", say=f"{n} days, it's on {when}.")


# ====================================================================== units
UNITS = {
    # length -> metres
    "meter": ("len", 1), "metre": ("len", 1), "kilometer": ("len", 1000), "kilometre": ("len", 1000),
    "km": ("len", 1000), "centimeter": ("len", .01), "centimetre": ("len", .01), "cm": ("len", .01),
    "millimeter": ("len", .001), "millimetre": ("len", .001), "mm": ("len", .001), "mile": ("len", 1609.344),
    "yard": ("len", .9144), "foot": ("len", .3048), "feet": ("len", .3048), "inch": ("len", .0254),
    "inches": ("len", .0254),
    # mass -> kg
    "kilogram": ("mass", 1), "kilo": ("mass", 1), "kg": ("mass", 1), "gram": ("mass", .001),
    "pound": ("mass", .45359237), "lb": ("mass", .45359237), "ounce": ("mass", .028349523125),
    "ton": ("mass", 1000), "tonne": ("mass", 1000), "stone": ("mass", 6.35029318), "milligram": ("mass", 1e-6),
    # volume -> litres
    "liter": ("vol", 1), "litre": ("vol", 1), "milliliter": ("vol", .001), "millilitre": ("vol", .001),
    "ml": ("vol", .001), "gallon": ("vol", 3.785411784), "cup": ("vol", .2365882365), "pint": ("vol", .473176473),
    "tablespoon": ("vol", .0147867648), "teaspoon": ("vol", .00492892159),
    # speed -> m/s
    "kilometers per hour": ("speed", 1 / 3.6), "kilometres per hour": ("speed", 1 / 3.6),
    "km per hour": ("speed", 1 / 3.6), "kmph": ("speed", 1 / 3.6), "miles per hour": ("speed", .44704),
    "mph": ("speed", .44704), "meters per second": ("speed", 1),
    # time -> seconds
    "second": ("time", 1), "minute": ("time", 60), "hour": ("time", 3600), "day": ("time", 86400),
    "week": ("time", 604800), "year": ("time", 31557600),
    # data -> bytes
    "byte": ("data", 1), "kilobyte": ("data", 1024), "megabyte": ("data", 1024 ** 2), "gigabyte": ("data", 1024 ** 3),
    "terabyte": ("data", 1024 ** 4), "kb": ("data", 1024), "mb": ("data", 1024 ** 2), "gb": ("data", 1024 ** 3),
    "tb": ("data", 1024 ** 4),
    # temperature (special)
    "celsius": ("temp", "c"), "centigrade": ("temp", "c"), "fahrenheit": ("temp", "f"), "kelvin": ("temp", "k"),
}


def _unit_at(words: list[str], i: int):
    for n in (3, 2, 1):
        w = " ".join(words[i:i + n])
        for cand in (w, w.rstrip("s"), w[:-2] if w.endswith("es") else w):
            if cand in UNITS:
                return cand, n
    return None, 0


def convert(text: str) -> tuple[float, str, float, str]:
    t = text.lower().replace("degrees", "").replace("degree", "")
    t = re.sub(r"\b(per)\b", "per", t)
    words = re.sub(r"[^a-z0-9. ]", " ", t).split()
    found = []
    i = 0
    while i < len(words):
        u, n = _unit_at(words, i)
        if u:
            found.append((i, u))
            i += n
        else:
            i += 1
    if len(found) < 2:
        raise Fail("Which units")
    (i1, u1), (i2, u2) = found[0], found[-1]
    # "how many grams in a pound": the target comes first.
    if re.search(r"\bhow many\b", t) and i1 < i2:
        before = " ".join(words[:i1])
        if not re.search(r"\d|one|two|three|four|five|six|seven|eight|nine|ten", before.replace("how many", "")):
            (i1, u1), (i2, u2) = (i2, u2), (i1, u1)
    amount_words = " ".join(w for w in words[:i1] if w not in ("how", "many", "much", "is", "are", "what", "convert",
                                                              "in", "a", "an", "to", "into"))
    if i1 > i2:
        amount_words = " ".join(w for w in words[i2 + 1:i1] if w not in ("is", "are", "in", "a", "an", "there"))
    amount = calculate(amount_words) if amount_words.strip() else 1.0
    k1, f1 = UNITS[u1]
    k2, f2 = UNITS[u2]
    if k1 != k2:
        raise Fail(f"I can't convert {u1} to {u2}")
    if k1 == "temp":
        c = {"c": amount, "f": (amount - 32) * 5 / 9, "k": amount - 273.15}[f1]
        out = {"c": c, "f": c * 9 / 5 + 32, "k": c + 273.15}[f2]
    else:
        out = amount * f1 / f2
    return amount, u1, out, u2


NO_PLURAL = {"celsius", "centigrade", "fahrenheit", "kelvin", "km", "cm", "mm", "kg", "lb", "ml", "mph", "kmph",
             "kb", "mb", "gb", "tb", "feet", "inches", "stone"}


def _unit(u: str, x: float) -> str:
    if abs(x - 1) < 1e-9 or u in NO_PLURAL or " per " in u:
        return u
    return {"foot": "feet", "inch": "inches"}.get(u, u + "s")


def _num(x: float) -> str:
    if abs(x) >= 100 or float(x).is_integer():
        return f"{round(x):,}" if abs(x - round(x)) < 0.05 or abs(x) >= 100 else f"{x:.1f}"
    return f"{x:.3g}" if abs(x) < 1 else f"{x:.2f}".rstrip("0").rstrip(".")


UNIT_ALT = ("(miles|kilometers|kilometres|km|feet|foot|meters|metres|inches|centimeters|pounds|kilos|kilograms|"
            "grams|ounces|celsius|fahrenheit|kelvin|liters|litres|gallons|cups|mph|kmph|megabytes|gigabytes|hours|"
            "minutes|seconds|days|weeks)")


@cmd("convert", "convert {text}", "how many {text}", f"{{text}} (in|to|into) {UNIT_ALT}",
     f"what is {{text}} (in|to|into) {UNIT_ALT}", group="info")
def convert_cmd(ctx, text):
    a, u1, out, u2 = convert(ctx.heard or text)
    u1, u2 = _unit(u1, a), _unit(u2, out)
    s = f"{_num(a)} {u1} = {_num(out)} {u2}"
    return Result(show=s, say=f"{_num(a)} {u1} is {_num(out)} {u2}.")


# ====================================================================== words
@cmd("spell", "(spell|how do you spell|how do i spell|spelling of) {text}", group="info")
def spell(ctx, text):
    word = text.strip()
    letters = " ".join(word.replace(" ", " · ").upper())
    return Result(show=letters, say=", ".join(c for c in word.upper() if c != " ") + ".")


@cmd("define", "(define|meaning of) {text}", "what does {text} mean", "what is the meaning of {text}",
     group="info")
def define(ctx, text):
    brain = getattr(ctx, "brain", None)
    if not brain or not brain.enabled:
        raise Fail("Definitions need smart mode. Say: turn on smart mode")
    ok, why = brain.available()
    if not ok:
        raise Fail(f"Smart mode can't run: {why}")
    ans = brain.answer(f"Define the word or phrase '{text}' in one short sentence.")
    if not ans:
        raise Fail("I don't know that word")
    return Result(show=f"{text}: {ans}", say=ans)


# ====================================================================== system care
def _cpu_now(seconds=0.6) -> dict[int, tuple[str, float]]:
    """CPU use of each process right now (percent of one core), sampled."""
    def snap():
        out = {}
        for d in Path("/proc").iterdir():
            if not d.name.isdigit():
                continue
            try:
                st = (d / "stat").read_text()
                name = st[st.index("(") + 1:st.rindex(")")]
                f = st[st.rindex(")") + 2:].split()
                out[int(d.name)] = (name, int(f[11]) + int(f[12]))
            except (OSError, ValueError, IndexError):
                continue
        return out
    a = snap()
    time.sleep(seconds)
    b = snap()
    hz = os.sysconf("SC_CLK_TCK")
    return {pid: (nm, 100 * (t - a[pid][1]) / hz / seconds) for pid, (nm, t) in b.items() if pid in a}


def _top(by: str, n=3) -> list[tuple[str, float]]:
    me = os.getpid()
    rows: list[tuple[str, float]] = []
    if by == "cpu":
        rows = [(nm, v) for pid, (nm, v) in _cpu_now().items() if pid != me]
    else:
        rc, out = sy.run(["ps", "-eo", "pid,comm,rss", "--no-headers"], timeout=3)
        for line in out.splitlines():
            parts = line.split(None, 1)
            if len(parts) != 2 or int(parts[0]) == me:
                continue
            nm, _, v = parts[1].rpartition(" ")
            try:
                rows.append((nm.strip(), float(v)))
            except ValueError:
                pass
    agg: dict[str, float] = {}
    for name, v in rows:
        name = re.sub(r"(-bin|-wrapped|\.real)$", "", name)
        name = {"brave": "Brave", "chrome": "Chrome", "firefox": "Firefox", "code": "VS Code",
                "gnome-shell": "GNOME Shell", "Hyprland": "Hyprland"}.get(name, name)
        agg[name] = agg.get(name, 0) + v
    return sorted(agg.items(), key=lambda kv: -kv[1])[:n]


@cmd("top_cpu", "what is using [the|my] (cpu|processor)", "what is (slowing|slowing down) [my] (laptop|computer|pc|system)",
     "(which|what) (app|apps|program|programs) (is|are) using [the] (cpu|processor)", "top processes", group="system",
     help="what is using the cpu · what is using memory · close the heaviest app · empty the trash · check for updates · battery health · free up space")
def top_cpu(ctx):
    top = _top("cpu")
    s = " · ".join(f"{n} {v:.0f}%" for n, v in top)
    return Result(show=s, say="Most cpu: " + _say_list([f"{n}, {v:.0f} percent" for n, v in top]) + ".")


@cmd("top_mem", "what is using [the|my|all the] (memory|ram)", "(which|what) (app|apps|program|programs) (is|are) using [the] (memory|ram)",
     "what is eating [my] (memory|ram)", group="system")
def top_mem(ctx):
    top = _top("mem")
    s = " · ".join(f"{n} {v / 1048576:.1f} GB" for n, v in top)
    return Result(show=s, say="Most memory: " + _say_list([f"{n}, {v / 1048576:.1f} gigabytes" for n, v in top]) + ".")


@cmd("close_heaviest", "close (the|whatever) (heaviest|biggest|largest) (app|program)",
     "close whatever is (using|eating) [the|my|all the] (memory|ram|cpu)", group="system")
def close_heaviest(ctx):
    """Close the app (with open windows) using the most memory, after asking."""
    rc, out = sy.run(["ps", "-eo", "comm,rss", "--no-headers"], timeout=3)
    mem: dict[str, int] = {}
    for line in out.splitlines():
        p = line.rsplit(None, 1)
        if len(p) == 2:
            mem[p[0].strip()] = mem.get(p[0].strip(), 0) + int(p[1])
    best = None
    for app_id, a in ctx.apps.items():
        if not _app_windows(ctx, app_id):
            continue
        exe = os.path.basename((a.exec or "").split()[0]) if a.exec else ""
        keys = {exe, exe.removesuffix("-browser"), a.base.split(".")[-1].lower()}
        used = max((v for k, v in mem.items() if k and k.lower() in {x.lower() for x in keys if x}), default=0)
        if used and (best is None or used > best[1]):
            best = (app_id, used)
    if not best:
        raise Fail("I couldn't tell which app is heaviest")
    a = _app(ctx, best[0])
    gb = best[1] / 1048576
    if not ctx.confirm(f"Close {a.name}? It's using {gb:.1f} gigabytes."):
        return Result(show="kept open", say="Okay, leaving it.")
    ctx.desk.close_app(best[0], a.window_keys())
    return Result(show=f"closed {a.name} ({gb:.1f} GB)")


@cmd("empty_trash", "empty [the] (trash|bin|recycle bin)", "clear [the] trash", group="system")
def empty_trash(ctx):
    rc, out = sy.run(["gio", "list", "trash://"], timeout=5)
    n = len([l for l in out.splitlines() if l.strip()]) if rc == 0 else 0
    if not n:
        return Result(show="trash is empty", say="The trash is already empty.")
    if not ctx.confirm(f"Empty the trash? {n} items will be deleted for good."):
        return Result(show="trash kept", say="Okay, kept.")
    sy.run(["gio", "trash", "--empty"], timeout=60)
    return Result(show=f"trash emptied ({n} items)")


@cmd("updates", "check for updates", "are there [any] updates", "(any|check) (updates|system updates)",
     "is my system up to date", group="system")
def updates(ctx):
    def work():
        rc, out = sy.run(["dnf", "check-update", "-q"], timeout=240)
        pk = [l for l in out.splitlines() if re.match(r"^\S+\.\S+\s+\S+\s+\S+", l)]
        if rc == 0 and not pk:
            msg, show = "Everything is up to date.", "up to date"
        elif pk:
            msg = f"{len(pk)} updates are ready. Run sudo dnf upgrade when you like."
            show = f"{len(pk)} updates · sudo dnf upgrade"
        else:
            msg, show = "I couldn't check for updates.", "update check failed"
        ctx.feedback.indicator("done", show)
        ctx.feedback.speak(msg, kind="answer")
        ctx.log(f"updates: {show}")
    threading.Thread(target=work, daemon=True).start()
    return Result(show="checking for updates…", say="Checking, this takes a minute.")


@cmd("battery_health", "battery (health|condition|wear|capacity)", "how (healthy|good) is [my|the] battery",
     group="system")
def battery_health(ctx):
    for bat in sorted(Path("/sys/class/power_supply").glob("BAT*")):
        def r(name):
            try:
                return int((bat / name).read_text().strip())
            except (OSError, ValueError):
                return None
        full = r("energy_full") or r("charge_full")
        design = r("energy_full_design") or r("charge_full_design")
        cycles = r("cycle_count")
        if full and design:
            pct = round(100 * full / design)
            c = f" · {cycles} cycles" if cycles else ""
            return Result(show=f"battery health {pct}%{c}",
                          say=f"Your battery holds {pct} percent of its original charge" +
                              (f", after {cycles} charge cycles." if cycles else "."))
    raise Fail("I can't read the battery health")


def _du(path: Path) -> int:
    rc, out = sy.run(["du", "-sk", str(path)], timeout=20)
    try:
        return int(out.split()[0]) * 1024
    except (ValueError, IndexError):
        return 0


@cmd("free_space", "(how can i|help me) (free|clean) up [disk|storage] space", "what is (taking|using) [up] [all] [the|my] (space|storage|disk)",
     "storage (tips|cleanup)", "(clean up|free up) [some] (space|storage)", group="system")
def free_space(ctx):
    spots = [("cache", HOME / ".cache"), ("trash", HOME / ".local/share/Trash"), ("downloads", HOME / "Downloads"),
             ("videos", HOME / "Videos"), ("flatpak", HOME / ".var/app")]
    sizes = sorted(((n, _du(p)) for n, p in spots if p.exists()), key=lambda x: -x[1])
    top = [(n, s) for n, s in sizes if s > 200 * 1024 ** 2][:3]
    free = sy.disk_free()
    if not top:
        return Result(show=f"{free} · nothing big to clean", say=f"{free}. Nothing big to clean up.")
    s = " · ".join(f"{n} {sz / 1024 ** 3:.1f} GB" for n, sz in top)
    return Result(show=f"{free} · {s}",
                  say=f"{free}. The biggest are " + _say_list([f"{n}, {sz / 1024 ** 3:.1f} gigabytes" for n, sz in top]) +
                      ". Say empty the trash, or clear old downloads yourself.")


# ====================================================================== smart mode
@cmd("brain_on", "(turn|switch) on [the] (smart mode|ai|brain)", "(enable|start) [the] (smart mode|ai|brain)",
     "smart mode on", group="assistant", help="smart mode on / off (understands any sentence; uses about 1.9 GB while on)")
def brain_on(ctx):
    brain = getattr(ctx, "brain", None)
    if not brain:
        raise Fail("Smart mode isn't set up")
    ok, why = brain.available()
    if not ok:
        raise Fail(f"Smart mode can't start: {why}")
    brain.set_enabled(True)
    return Result(show="smart mode on", say="Smart mode on.")


@cmd("brain_off", "(turn|switch) off [the] (smart mode|ai|brain)", "(disable|stop) [the] (smart mode|ai|brain)",
     "smart mode off", group="assistant")
def brain_off(ctx):
    brain = getattr(ctx, "brain", None)
    if not brain:
        raise Fail("Smart mode isn't set up")
    brain.set_enabled(False)
    return Result(show="smart mode off · memory freed", say="Smart mode off.")


@cmd("brain_status", "is smart mode on", "smart mode status", group="assistant")
def brain_status(ctx):
    brain = getattr(ctx, "brain", None)
    if not brain or not brain.enabled:
        return Result(show="smart mode off", say="Smart mode is off.")
    ok, why = brain.available()
    if not ok:
        return Result(show=f"smart mode on, but {why}", say=f"Smart mode is on, but {why}.")
    if not brain.ready:
        return Result(show="smart mode starting…", say="Smart mode is still starting.")
    mb = brain.ram_mb()
    if brain.device:
        return Result(show=f"smart mode on · {brain.where()} · {mb} MB RAM",
                      say=f"Smart mode is on, running on {brain.where().split(' (')[0]}.")
    return Result(show=f"smart mode on · {mb} MB", say=f"Smart mode is on, using {mb} megabytes.")


@cmd("brain_reply", group="assistant")
def brain_reply(ctx, text):
    """An answer from the language model (never matched from speech)."""
    return Result(show=text, say=text)


def _calc_fits(slots) -> bool:
    """ "what is the capital of japan" is not arithmetic: leave it to smart mode."""
    from .commands_more import MATH_WORDS
    t = slots.get("text", "")
    # A sum has a number in it ("memory usage by app" is not "divided by").
    if not re.search(r"\d|\b(zero|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|"
                     r"thirteen|fourteen|fifteen|sixteen|seventeen|eighteen|nineteen|twenty|thirty|forty|"
                     r"fifty|sixty|seventy|eighty|ninety|hundred|thousand|million|half|quarter|dozen)\b", t):
        return False
    return bool(MATH_WORDS.search(t)) or any(re.search(rf"\b{u}s?\b", t) for u in UNITS)


for _c in __import__("fedora.commands", fromlist=["COMMANDS"]).COMMANDS:
    if _c.name == "calc":
        _c.check = _calc_fits


def _convert_fits(slots) -> bool:
    """ "how many legs does a spider have" has no units: not a conversion."""
    t = slots.get("text", "")
    units = {m.group(1) for m in re.finditer(UNIT_ALT_RE, t)}
    units |= {u for u in UNITS if re.search(rf"\b{u}s?\b", t)}
    units = {re.sub(r"(es|s)$", "", u) for u in units}       # "days" and "day" are one unit
    number = re.search(r"\d|\b(a|an|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|"
                       r"fifteen|twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety|hundred|thousand|half)\b", t)
    # "grams in a pound", "ten miles": two units, or a number and a unit.
    return len(units) >= 2 or (bool(units) and bool(number))


UNIT_ALT_RE = r"\b(miles|kilometers|kilometres|km|feet|foot|meters|metres|inches|centimeters|pounds|kilos|kilograms|grams|ounces|celsius|fahrenheit|kelvin|liters|litres|gallons|cups|mph|kmph|megabytes|gigabytes|hours|minutes|seconds|days|weeks)\b"

for _c in __import__("fedora.commands", fromlist=["COMMANDS"]).COMMANDS:
    if _c.name == "convert":
        _c.check = _convert_fits


def _alarm_fits(slots) -> bool:
    """ "wake me up at seven and then ..." is not a time: let it split."""
    return parse_clock(slots.get("text", "")) is not None


for _c in __import__("fedora.commands", fromlist=["COMMANDS"]).COMMANDS:
    if _c.name == "alarm":
        _c.check = _alarm_fits


def _date_fits(slots) -> bool:
    """ "christmas and then open files" is not a date: let it split."""
    return parse_date(slots.get("text", "")) is not None


for _c in __import__("fedora.commands", fromlist=["COMMANDS"]).COMMANDS:
    if _c.name == "days_until":
        _c.check = _date_fits
