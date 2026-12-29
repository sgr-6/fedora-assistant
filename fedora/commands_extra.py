"""More everyday commands: closing many apps at once, force quit, what's on
screen, notifications, shuffle and repeat, sleep timers ("stop the music in
twenty minutes"), world clock, browser keys, system facts and small helpers
(coin, dice, random numbers, jokes). Registered with @cmd like the rest."""
from __future__ import annotations

import datetime as dt
import os
import platform
import random
import re
import threading
import time
from pathlib import Path

from . import system as sy
from .commands import Fail, Result, _app, _app_windows, cmd
from .commands_more import _key
from .desktops import Unsupported
from .numbers import to_words


# ====================================================================== many windows
def _closable(ctx) -> list[dict]:
    """Every normal window: not the hidden drop-down terminal / scratchpads."""
    return [w for w in ctx.desk.windows()
            if not str(w.get("workspace_name", "")).startswith("special:")]


def _close_windows(ctx, wins: list[dict]) -> int:
    n = 0
    for w in wins:
        try:
            ctx.desk.window("close", ctx.desk.window_target(w))
            n += 1
        except Exception:
            pass
    return n


@cmd("close_all", "close (all|every|everything) [the] [open] (apps|applications|windows|programs)",
     "close (all|everything)", "close all of (them|it)", "shut (all|everything) [down] [the] (apps|windows)",
     "quit (all|everything) [the] [apps|windows]", "get rid of (all|every) [the] (apps|windows)",
     "clear [the] (screen|desktop) [of] [all] [windows]",
     group="windows", help="close all apps · close the other windows · force quit brave")
def close_all(ctx):
    wins = _closable(ctx)
    if not wins:
        return Result(show="nothing open", say="Nothing is open.")
    if not ctx.confirm(f"Close all {len(wins)} windows? Unsaved work may ask first. Say yes."):
        return Result(show="kept open", say="Okay, leaving them.")
    n = _close_windows(ctx, wins)
    return Result(show=f"closed {n} windows")


@cmd("close_others", "close (all|every|everything) [the] (other|others) [apps|windows]",
     "close (the|all the) other (apps|windows)", "close everything (else|except this) [one]",
     "close (all|everything) but (this|this one|this window)", "keep (only|just) this [one|window] [open]",
     group="windows")
def close_others(ctx):
    wins = [w for w in _closable(ctx) if not w.get("focused")]
    if not wins:
        return Result(show="nothing else open", say="Nothing else is open.")
    if not ctx.confirm(f"Close the {len(wins)} other windows? Say yes."):
        return Result(show="kept open", say="Okay, leaving them.")
    n = _close_windows(ctx, wins)
    return Result(show=f"closed {n} other windows")


def _proc_names(a) -> set[str]:
    exe = os.path.basename((a.exec or "").split()[0]) if a.exec else ""
    names = {exe, exe.removesuffix("-browser"), exe.removesuffix("-stable"),
             a.base.split(".")[-1].lower().removesuffix(".desktop")}
    return {n for n in names if n and n not in ("env", "flatpak", "sh", "bash", "gtk-launch")}


@cmd("force_quit", "(force|forced) (quit|close|kill) [the] {app} [app]", "kill [the] {app} [app]",
     "{app} (is|has) (frozen|stuck|not responding|hung)", "{app} (froze|crashed|hung|is stuck)",
     "(end|kill) [the] {app} (process|task)", group="apps")
def force_quit(ctx, app):
    a = _app(ctx, app)
    names = _proc_names(a)
    rc, out = sy.run(["ps", "-eo", "comm", "--no-headers"], timeout=3)
    running = {l.strip() for l in out.splitlines()}
    hit = sorted(n for n in names if n in running)
    if not hit:
        raise Fail(f"{a.name} is not running")
    if not ctx.confirm(f"Force quit {a.name}? Unsaved work is lost. Say yes."):
        return Result(show="left running", say="Okay, leaving it.")
    for n in hit:
        sy.run(["pkill", "-KILL", "-x", n], timeout=3)
    return Result(show=f"force quit {a.name}")


@cmd("window_name", "what (app|application|window|program) is (this|that|open)",
     "which (app|application|window|program) is (this|that|open|focused)", "what am i (looking at|using)",
     "what is (this|this window|this app)", "what is (in front|on top|focused)", group="windows")
def window_name(ctx):
    w = next((x for x in ctx.desk.windows() if x.get("focused")), None)
    if not w:
        return Result(show="no window in front", say="No window is in front.")
    name = w.get("name") or w.get("app") or "a window"
    title = (w.get("title") or "").strip()
    show = f"{name} · {title}" if title and title.lower() != name.lower() else name
    return Result(show=show.lower()[:90], say=f"That's {name}." + (f" {title[:80]}." if title and title.lower() != name.lower() else ""))


@cmd("count_windows", "how many (windows|apps|applications) (are|do i have) open",
     "how many (windows|apps) [are] open", "what (apps|windows) (are|do i have) open",
     "(list|which) [the] (open|running) (apps|windows)", "(which|what) (apps|windows) are (open|running)", "what is (open|running)", group="windows")
def count_windows(ctx):
    wins = _closable(ctx)
    if not wins:
        return Result(show="nothing open", say="Nothing is open.")
    names: dict[str, int] = {}
    for w in wins:
        n = w.get("name") or w.get("app") or "window"
        names[n] = names.get(n, 0) + 1
    parts = [f"{n}" + (f" ×{k}" if k > 1 else "") for n, k in names.items()]
    say = ", ".join(n for n in names)
    return Result(show=f"{len(wins)} open · " + ", ".join(parts).lower(), say=f"{len(wins)} open: {say}.")


@cmd("open_on_ws", "(open|launch|start) [the] {app} [app] (on|in) [the] (workspace|desktop) {n}",
     "(open|launch|start) [the] {app} [app] (on|in) [the] {n} (workspace|desktop)", group="apps")
def open_on_ws(ctx, app, n):
    from .commands import open_app
    ctx.desk.workspace("goto", n - 1)
    time.sleep(0.3)
    r = open_app(ctx, app)
    return Result(show=f"{r.show} · workspace {n}")


@cmd("close_this_app", "close [the] (current|this|that) (app|application|program)",
     "(quit|exit) [the] (current|this|that) (app|application|program)", "close (the|this) app i am (in|using|on)",
     group="windows")
def close_this_app(ctx):
    w = next((x for x in ctx.desk.windows() if x.get("focused")), None)
    if not w:
        raise Fail("No app is in front")
    a = next((a for k, a in ctx.apps.items() if w["app"] == k or w["app"].lower().removesuffix(".desktop")
              in a.window_keys()), None)
    if a is None:
        ctx.desk.window("close", ctx.desk.window_target(w))
        return Result(show=f"closed {w.get('name') or 'window'}".lower())
    ctx.desk.close_app(next(k for k, v in ctx.apps.items() if v is a), a.window_keys())
    return Result(show=f"closed {a.name}")


# ====================================================================== notifications
@cmd("notif_show", "(show|open) [me] [my|the] notifications", "(show|open) [the] notification (center|centre|panel|list)",
     "any (new) notifications", "do i have [any] [new] notifications", "check [my] notifications",
     group="system", help="show notifications · clear notifications")
def notif_show(ctx):
    if ctx.desk.name == "hyprland":
        if sy.run(["swaync-client", "-op"], timeout=3)[0] != 0:
            raise Fail("The notification panel is not running")
    else:
        ctx.desk.keys("super+v")
    return Result(show="notifications")


@cmd("notif_hide", "(close|hide) [my|the] notifications [panel|list|center|centre]",
     "(close|hide) [the] notification (panel|list|center|centre)", group="system")
def notif_hide(ctx):
    if ctx.desk.name == "hyprland":
        sy.run(["swaync-client", "-cp"], timeout=3)
    else:
        ctx.desk.keys("escape")
    return Result(show="notifications closed")


@cmd("notif_clear", "(clear|dismiss|delete|remove) [all] [my|the] notifications",
     "get rid of [all] [the|my] notifications", group="system")
def notif_clear(ctx):
    if ctx.desk.name != "hyprland":
        ctx.desk.keys("super+v")
        return Result(show="notifications open · press clear", say="Here they are. Press clear to remove them.")
    if sy.run(["swaync-client", "-C"], timeout=3)[0] != 0:
        raise Fail("The notification panel is not running")
    sy.run(["swaync-client", "-cp"], timeout=3)
    return Result(show="notifications cleared")


# ====================================================================== media extras
def _pc(*args) -> tuple[int, str]:
    return sy.run(["playerctl", *args], timeout=3)


@cmd("shuffle_on", "(turn on|switch on|enable|start) shuffle", "shuffle [on] [the] [songs|music|playlist]",
     "shuffle (it|this|these)", "play [in] (random|shuffle) [order]", "mix (it|them) up", group="media",
     help="shuffle on · repeat this song · stop the music in twenty minutes")
def shuffle_on(ctx):
    if _pc("shuffle", "On")[0] != 0:
        raise Fail("This player can't shuffle")
    return Result(show="shuffle on")


@cmd("shuffle_off", "(turn off|switch off|disable|stop) shuffle", "shuffle off", "(no|don't) shuffle",
     "play in order", group="media")
def shuffle_off(ctx):
    if _pc("shuffle", "Off")[0] != 0:
        raise Fail("This player can't change shuffle")
    return Result(show="shuffle off")


@cmd("repeat_on", "(repeat|loop) (this|the) (song|track)", "(repeat|loop) (it|this|this one)",
     "(turn on|enable) (repeat|loop)", "put (this|it) on (repeat|loop)", "(repeat|loop) [the] (playlist|all)",
     group="media")
def repeat_on(ctx):
    whole = "playlist" in ctx.heard or " all" in ctx.heard
    if _pc("loop", "Playlist" if whole else "Track")[0] != 0:
        raise Fail("This player can't repeat")
    return Result(show="repeat playlist" if whole else "repeat this song")


@cmd("repeat_off", "(turn off|disable|stop) (repeat|repeating|loop|looping)", "(repeat|loop) off",
     "(no|don't) (repeat|loop)", group="media")
def repeat_off(ctx):
    if _pc("loop", "None")[0] != 0:
        raise Fail("This player can't change repeat")
    return Result(show="repeat off")


# ====================================================================== sleep timers
_SLEEP: dict[str, threading.Timer] = {}


def _later(kind: str, seconds: int, fn, label: str):
    old = _SLEEP.pop(kind, None)
    if old:
        old.cancel()
    t = threading.Timer(seconds, fn)
    t.daemon = True
    t.start()
    _SLEEP[kind] = t
    from .commands import _dur_text
    return Result(show=f"{label} in {_dur_text(seconds)}", say=f"Okay, {label} in {_dur_text(seconds)}.")


@cmd("sleep_music", "(stop|pause|turn off) the (music|song|songs|video|playback) (in|after) {dur}",
     "(stop|pause) playing (in|after) {dur}", "(in|after) {dur} (stop|pause) the (music|video)",
     "sleep timer [for] {dur}", "(set|start) [a] sleep timer [for] {dur}", group="timers")
def sleep_music(ctx, dur):
    return _later("music", int(dur), lambda: sy.run(["playerctl", "-a", "pause"], timeout=3),
                  "music stops")


@cmd("sleep_lock", "lock [the] (screen|computer|laptop|pc) (in|after) {dur}",
     "(in|after) {dur} lock [the] (screen|computer|laptop)", group="timers")
def sleep_lock(ctx, dur):
    return _later("lock", int(dur), ctx.desk.lock, "locking")


@cmd("sleep_screen", "turn off [the] (screen|display|monitor) (in|after) {dur}",
     "(in|after) {dur} turn off [the] (screen|display)", group="timers")
def sleep_screen(ctx, dur):
    return _later("screen", int(dur), ctx.desk.screen_off, "screen off")


def power_pending() -> bool:
    t = _SLEEP.get("power")
    return bool(t and t.is_alive())


def cancel_sleep_timers() -> list[str]:
    names = {"power": "power off", "lock": "lock", "screen": "screen off", "music": "music stop"}
    done = [names.get(k, k) for k, t in _SLEEP.items() if t.is_alive() and k in names]
    for t in _SLEEP.values():
        t.cancel()
    _SLEEP.clear()
    return done


@cmd("sleep_power", "(power off|shut down|shutdown|turn off|switch off) [the] [computer|laptop|system|pc] (in|after) {dur}",
     "(in|after) {dur} (power off|shut down|turn off) [the] [computer|laptop|system|pc]", group="power")
def sleep_power(ctx, dur):
    from .commands import _dur_text
    seconds = int(dur)
    if not ctx.confirm(f"Power off in {_dur_text(seconds)}? Say yes."):
        return Result(show="cancelled", say="Cancelled.")
    dry = ctx.cfg["dry_run_power"]
    post = ctx.post or (lambda fn: fn())

    def warn():
        msg = "Powering off in 1 minute. Say: Fedora, cancel."
        sy.run(["notify-send", "-u", "critical", "-a", "Fedora", "Fedora", msg], timeout=3)
        post(lambda: ctx.feedback.speak(msg, kind="must"))

    def final():
        # On the main loop: the usual spoken countdown, "stop" still saves it.
        if not ctx.countdown("powering off", 15):
            return {"ok": True}
        if dry:
            sy.run(["notify-send", "-a", "Fedora", "Fedora", "(dry run) powering off now"], timeout=3)
        else:
            ctx.desk.poweroff()
        return {"ok": True}

    def go():
        _SLEEP.pop("power_warn", None)
        post(final)
    if seconds > 90:
        w = threading.Timer(seconds - 60, warn)
        w.daemon = True
        w.start()
        _SLEEP["power_warn"] = w
    return _later("power", seconds, go, "powering off" + (" (dry run)" if dry else ""))


@cmd("sleep_cancel", "cancel [the] sleep timer", "(cancel|stop) [the] (lock|screen|music|power off|shutdown|shut down) timer",
     "(cancel|stop|abort|undo) [the] (power off|shutdown|shut down|shutting down|powering off) [timer]",
     "(don't|do not|never mind) (power off|shut down|turn off) [the] [computer|laptop]", "keep [the] (computer|laptop) on",
     "(don't|do not) (stop the music|lock the screen|turn off the screen)", group="timers")
def sleep_cancel(ctx):
    done = cancel_sleep_timers()
    if not done:
        return Result(show="no sleep timer", say="There's no sleep timer.")
    what = " and ".join(done)
    return Result(show=f"cancelled · {what}", say=f"Cancelled the {what}.")


# ====================================================================== any folder
def _find_dirs(name: str, limit: int = 8) -> list[Path]:
    """Folders called (about) this, in home and on mounted drives."""
    import difflib
    want = re.sub(r"[^a-z0-9]", "", name.lower())
    roots = [Path.home()] + sorted(Path(f"/run/media/{os.environ.get('USER', '')}").glob("*"))
    hits: list[tuple[float, int, Path]] = []
    seen = 0
    for root in roots:
        stack = [(root, 0)]
        while stack and seen < 40000:
            d, depth = stack.pop()
            try:
                kids = [k for k in d.iterdir() if k.is_dir() and not k.name.startswith(".")]
            except OSError:
                continue
            for k in kids:
                seen += 1
                key = re.sub(r"[^a-z0-9]", "", k.name.lower())
                if key:
                    r = 1.0 if key == want else difflib.SequenceMatcher(None, key, want).ratio()
                    if r >= 0.8 or (len(want) >= 4 and want in key):
                        hits.append((r, depth, k))
                if depth < 4 and k.name not in ("node_modules", "__pycache__", "site-packages", ".git"):
                    stack.append((k, depth + 1))
    hits.sort(key=lambda h: (-h[0], h[1]))
    return [h[2] for h in hits[:limit]]


@cmd("open_any_folder", "(open|show me|show|find|go to) [the|my] {text} (folder|directory)",
     "(open|show me|show|find) [the|my] {text} (folder|directory) (on|in|from) [the|my] (drive|hard drive|hdd|disk|external drive|ssd|usb|pen drive)",
     group="apps")
def open_any_folder(ctx, text):
    found = _find_dirs(text)
    if not found:
        raise Fail(f"I couldn't find a folder called {text}")
    sy.run(["gio", "open", str(found[0])], timeout=5)
    where = str(found[0]).replace(str(Path.home()), "~")
    return Result(show=f"opening {where}"[:90])


# ====================================================================== world clock
CITY_TZ = {
    "india": "Asia/Kolkata", "pune": "Asia/Kolkata", "mumbai": "Asia/Kolkata", "delhi": "Asia/Kolkata",
    "new delhi": "Asia/Kolkata", "bangalore": "Asia/Kolkata", "bengaluru": "Asia/Kolkata",
    "chennai": "Asia/Kolkata", "hyderabad": "Asia/Kolkata", "kolkata": "Asia/Kolkata",
    "japan": "Asia/Tokyo", "china": "Asia/Shanghai", "beijing": "Asia/Shanghai",
    "korea": "Asia/Seoul", "south korea": "Asia/Seoul", "nepal": "Asia/Kathmandu",
    "dubai": "Asia/Dubai", "uae": "Asia/Dubai", "abu dhabi": "Asia/Dubai", "saudi arabia": "Asia/Riyadh",
    "uk": "Europe/London", "england": "Europe/London", "britain": "Europe/London", "scotland": "Europe/London",
    "france": "Europe/Paris", "germany": "Europe/Berlin", "italy": "Europe/Rome", "spain": "Europe/Madrid",
    "netherlands": "Europe/Amsterdam", "russia": "Europe/Moscow", "turkey": "Europe/Istanbul",
    "usa": "America/New_York", "america": "America/New_York", "new york": "America/New_York",
    "washington": "America/New_York", "boston": "America/New_York", "miami": "America/New_York",
    "california": "America/Los_Angeles", "san francisco": "America/Los_Angeles",
    "los angeles": "America/Los_Angeles", "seattle": "America/Los_Angeles", "silicon valley": "America/Los_Angeles",
    "texas": "America/Chicago", "dallas": "America/Chicago", "houston": "America/Chicago",
    "canada": "America/Toronto", "brazil": "America/Sao_Paulo", "mexico": "America/Mexico_City",
    "australia": "Australia/Sydney", "new zealand": "Pacific/Auckland", "egypt": "Africa/Cairo",
    "south africa": "Africa/Johannesburg", "kenya": "Africa/Nairobi", "nigeria": "Africa/Lagos",
    "pakistan": "Asia/Karachi", "bangladesh": "Asia/Dhaka", "sri lanka": "Asia/Colombo",
    "indonesia": "Asia/Jakarta", "philippines": "Asia/Manila", "vietnam": "Asia/Ho_Chi_Minh",
    "thailand": "Asia/Bangkok", "malaysia": "Asia/Kuala_Lumpur", "gmt": "Etc/UTC", "utc": "Etc/UTC",
}


def _zone(place: str):
    from zoneinfo import ZoneInfo, available_timezones
    p = re.sub(r"^(the|in)\s+", "", place.strip().lower())
    if p in CITY_TZ:
        return ZoneInfo(CITY_TZ[p]), p
    key = p.replace(" ", "_")
    for z in available_timezones():
        if z.split("/")[-1].lower() == key:
            return ZoneInfo(z), p
    return None, p


@cmd("time_in", "[what is] [the] time in {text}", "what time is it in {text}", "time in {text}",
     "what is the time (in|over in) {text} [right now]", "(tell me|check) the time in {text}", group="info",
     help="time in tokyo · flip a coin · roll a dice · pick a number between one and ten · tell me a joke")
def time_in(ctx, text):
    z, place = _zone(text)
    if z is None:
        raise Fail(f"I don't know the time zone of {text}")
    now = dt.datetime.now(z)
    here = dt.datetime.now().astimezone()
    diff = (now.utcoffset() - here.utcoffset()).total_seconds() / 3600
    when = now.strftime("%-I:%M %p").lower()
    day = "" if now.date() == here.date() else (" tomorrow" if now.date() > here.date() else " yesterday")
    ahead = "" if diff == 0 else (f" · {abs(diff):g} h {'ahead' if diff > 0 else 'behind'}")
    return Result(show=f"{place}: {when}{day}{ahead}", say=f"It's {when}{day} in {place.title()}.")


def _time_in_fits(slots) -> bool:
    return _zone(slots.get("text", ""))[0] is not None


# ====================================================================== small helpers
@cmd("coin", "(flip|toss) a coin", "heads or tails", "coin (flip|toss)", group="info")
def coin(ctx):
    side = random.choice(["heads", "tails"])
    return Result(show=side, say=f"{side.capitalize()}.")


@cmd("dice", "roll [a|the] (dice|die)", "roll (two|2) dice", "throw [a|the] (dice|die)", group="info")
def dice(ctx):
    k = 2 if re.search(r"\b(two|2) dice\b", ctx.heard) else 1
    r = [random.randint(1, 6) for _ in range(k)]
    show = " and ".join(str(x) for x in r) + (f" (total {sum(r)})" if k > 1 else "")
    return Result(show=show, say=show + ".")


@cmd("random_number", "(pick|give me|choose|say) a [random] number between {text}",
     "random number between {text}", "(pick|give me|choose) a random number", group="info")
def random_number(ctx, text="one and ten"):
    from .numbers import from_words
    nums = []
    for part in re.split(r"\s+(?:and|to|through)\s+", text.strip()):
        n = int(part) if part.strip().isdigit() else from_words(part.strip())
        if n is not None:
            nums.append(n)
    lo, hi = (min(nums[:2]), max(nums[:2])) if len(nums) >= 2 else (1, 10 if not nums else nums[0])
    n = random.randint(lo, hi)
    return Result(show=f"{n} ({lo}–{hi})", say=f"{n}.")


JOKES = [
    "I told my computer I needed a break. It said: no problem, I'll go to sleep.",
    "Why do programmers prefer dark mode? Because light attracts bugs.",
    "There are ten kinds of people: those who understand binary and those who don't.",
    "My Wi-Fi went down for five minutes, so I had to talk to my family. They seem nice.",
    "Why did the laptop get cold? It left its Windows open.",
    "I'd tell you a UDP joke, but you might not get it.",
    "Why was the computer tired when it got home? It had a hard drive.",
    "A SQL query walks into a bar, goes up to two tables and asks: can I join you?",
    "Why do Linux users never get lost? They always know where home is.",
    "I tried to catch fog yesterday. Mist.",
    "Why don't skeletons fight each other? They don't have the guts.",
    "What do you call a fake noodle? An impasta.",
]


@cmd("joke", "(tell me|say) [me] a joke", "[tell me] (something|anything) funny", "make me (laugh|smile)",
     "[do you] know any jokes", "another joke", group="info")
def joke(ctx):
    j = random.choice(JOKES)
    return Result(show=j.lower(), say=j)


@cmd("sysinfo", "(what|which) version of fedora [am i (on|running|using)|is this|do i have]",
     "(what|which) (fedora|linux|os) version [is this|am i on|do i have]",
     "(what|which) kernel [version] [am i (on|running|using)|is this|do i have]", "kernel version",
     "(system|computer|laptop) (info|information|details)", "(what is|tell me) my (hostname|computer name)",
     "about this (computer|laptop|pc)", group="system")
def sysinfo(ctx):
    osr = {}
    for line in Path("/etc/os-release").read_text().splitlines():
        k, _, v = line.partition("=")
        osr[k] = v.strip('"')
    name = osr.get("PRETTY_NAME", "Linux")
    kern = platform.release().split("-")[0]
    host = platform.node().split(".")[0]
    cpu = ""
    for line in Path("/proc/cpuinfo").read_text().splitlines():
        if line.startswith("model name"):
            cpu = re.sub(r"\s+", " ", line.split(":", 1)[1]).strip()
            break
    mem = 0
    for line in Path("/proc/meminfo").read_text().splitlines():
        if line.startswith("MemTotal"):
            mem = round(int(line.split()[1]) / 1048576)
    desk = ctx.desk.name.capitalize()
    show = f"{name} · kernel {kern} · {desk} · {host} · {mem} GB"
    return Result(show=show.lower(), say=f"{name}, kernel {kern}, on {desk}. {cpu}, {mem} gigabytes of memory.")


@cmd("how_long_on", "how long (have i been|was i) (on|using) (the|this) (computer|laptop|pc)",
     "how long (has|is) (the|this) (computer|laptop) been on", group="system")
def how_long_on(ctx):
    from .commands_more import uptime
    return uptime(ctx)


# ====================================================================== browser and editing keys
_key("bookmark", "ctrl+d", "bookmark (this|this page|it|the page)", "(add|save) [this|the] [page] [to] [my] bookmarks", show="bookmarked", help="bookmark this · print this · redo · history · downloads")
_key("print_page", "ctrl+p", "print (this|it|the page|this page|the document|this document)", show="print")
_key("redo", "ctrl+shift+z", "redo", "redo (that|it)", "(do|put) (that|it) back", show="redo")
_key("address_bar", "ctrl+l", "(go to|focus|select) [the] (address|url|search) bar", "address bar",
     show="address bar")
_key("history", "ctrl+h", "(show|open) [my|the] [browser|browsing] history", show="history")
_key("downloads_page", "ctrl+j", "(show|open) [my|the] downloads (page|list)", "what (am i|is) downloading",
     show="downloads")
_key("private_window", "ctrl+shift+n", "(open|new) [a|an] (private|incognito) (window|tab)",
     "go (incognito|private)", show="private window")
_key("close_window_key", "ctrl+shift+w", "close all [the] tabs", "close [the] whole (window|browser window)",
     show="window closed")
_key("find_next", "ctrl+g", "(find|search) next", "next (match|result)", show="next match")
_key("undo_typing", "ctrl+z", "undo [the|my] (typing|text|change|edit)", "undo in (the|this) (app|document)",
     show="undo")
_key("go_home", "alt+home", "(go to|open) [the] home page", show="home page")
_key("new_document", "ctrl+n", "(new|create a new|start a new) (document|file|note|page)", show="new")
_key("open_file_dialog", "ctrl+o", "open a file (dialog|picker)", show="open")
_key("rename_key", "f2", "rename (this|it|the file|this file)", show="rename")
_key("show_hidden", "ctrl+h", "(show|hide) hidden files", "toggle hidden files", show="hidden files")


def _install_checks():
    from .commands import COMMANDS
    for c in COMMANDS:
        if c.name == "time_in":
            c.check = _time_in_fits
        if c.name == "random_number":
            c.check = lambda s: not s.get("text") or bool(re.search(r"\d|one|two|three|four|five|six|seven|eight|nine|ten|twenty|hundred", s["text"]))


_install_checks()
