"""Every voice command: its phrases (templates) and what it does."""
from __future__ import annotations

import datetime as dt
import re
import time
import urllib.parse
from dataclasses import dataclass, field
from typing import Callable

from . import config, system as sy
from .desktops import Unsupported
from .numbers import to_words


@dataclass
class Result:
    ok: bool = True
    show: str = ""                     # short text for the indicator
    say: str | None = None             # spoken answer (only for answers)
    undo: Callable | None = None       # reverses the action
    adjust: tuple | None = None        # ("volume", +5): for "more" / "less"
    quiet: bool = False                # no chime / indicator


class Fail(Exception):
    """A command could not be done; the message is shown and said."""


@dataclass
class Command:
    name: str
    templates: list[str]
    func: Callable
    group: str = ""
    help: str = ""
    check: Callable | None = None      # slots -> bool: does this match really fit?


COMMANDS: list[Command] = []


def cmd(name: str, *templates: str, group: str = "", help: str = ""):
    def deco(f):
        COMMANDS.append(Command(name, list(templates), f, group, help))
        return f
    return deco


THIS = "(this|it|that|the window|this window|current window|the current window)"


# ====================================================================== helpers
def _app(ctx, app_id: str):
    a = ctx.apps.get(app_id)
    if not a:
        raise Fail("I don't know that app")
    return a


def _keys(ctx, app_id):
    return _app(ctx, app_id).window_keys()


def _desk_app(ctx, method: str, app_id: str):
    fn = getattr(ctx.desk, method)
    if ctx.desk.name == "hyprland":
        return fn(app_id, _keys(ctx, app_id))
    return fn(app_id)


def _wait_new_window(ctx, app_id: str, before: set, timeout=6.0):
    """After launching, find the app's new window (for "it")."""
    keys = _keys(ctx, app_id)
    end = time.time() + timeout
    while time.time() < end:
        try:
            for w in ctx.desk.windows():
                if w["id"] not in before and (w["app"] == app_id or w["app"].lower() in keys
                                              or w["app"].lower().removesuffix(".desktop") in keys):
                    return w
        except Exception:
            return None
        time.sleep(0.25)
    return None


def _target(ctx, explicit_it: bool) -> str:
    if explicit_it and ctx.it:
        try:
            if any(ctx.desk.window_target(w) == ctx.it for w in ctx.desk.windows()):
                return ctx.it
        except Exception:
            return ctx.it
        ctx.it = ""          # that window is gone: "it" is now the one in front
    return ""


def _win(ctx, action, it=True, arg=""):
    w = ctx.desk.window(action, _target(ctx, it), arg)
    if w is None:
        raise Fail("No window to do that to")
    ctx.it = ctx.desk.window_target(w)
    return w


def pct_text(n: int) -> str:
    return f"{n} percent"


# ====================================================================== apps
@cmd("open_app", "(open|launch|start|run) [the] {app} [app]", "[show me] my {app}",
     group="apps", help="open brave · open files")
def open_app(ctx, app):
    a = _app(ctx, app)
    try:
        if _desk_app(ctx, "app_running", app) and _desk_app(ctx, "focus_app", app):
            w = [x for x in ctx.desk.windows() if x.get("focused")]
            ctx.it = ctx.desk.window_target(w[0]) if w else ctx.it
            return Result(show=a.name)
    except Unsupported:
        pass
    before = set()
    try:
        before = {w["id"] for w in ctx.desk.windows()}
    except Exception:
        pass
    ctx.desk.launch(app)
    if ctx.chained_next:          # "open chrome and move it ..." needs the window
        w = _wait_new_window(ctx, app, before)
        if w:
            ctx.it = ctx.desk.window_target(w)
    else:
        ctx.it = ""
    return Result(show=f"opening {a.name}")


@cmd("new_window", "(open|launch|start) [a] new {app} [window]", group="apps",
     help="open a new kitty window")
def new_window(ctx, app):
    a = _app(ctx, app)
    ctx.desk.launch(app)
    return Result(show=f"new {a.name}")


@cmd("close_app", "(close|quit|exit) [the] {app} [app]", "close all {app} windows", group="apps",
     help="close brave")
def close_app(ctx, app):
    a = _app(ctx, app)
    if not _desk_app(ctx, "close_app", app):
        raise Fail(f"{a.name} is not open")
    return Result(show=f"closed {a.name}")


@cmd("switch_app", "(switch to|go to|focus|bring up|show) [the] {app} [window]", group="apps",
     help="switch to chrome")
def switch_app(ctx, app):
    a = _app(ctx, app)
    if not _desk_app(ctx, "focus_app", app):
        raise Fail(f"{a.name} is not open. Say open {a.name.lower()}")
    w = [x for x in ctx.desk.windows() if x.get("focused")]
    ctx.it = ctx.desk.window_target(w[0]) if w else ""
    return Result(show=a.name)


@cmd("close_window", f"(close|kill) {THIS}", "close window", group="windows", help="close this")
def close_window(ctx):
    w = _win(ctx, "close")
    ctx.it = ""
    return Result(show=f"closed {w.get('name') or 'window'}".lower())


# ====================================================================== windows
@cmd("move_to_ws", f"(move|send|put) {THIS} to [the] workspace {{n}}",
     "(move|send|put) [the] {app} [window] to [the] workspace {n}", group="windows",
     help="move this to workspace 3")
def move_to_ws(ctx, n, app=None):
    if app:
        wins = [w for w in ctx.desk.windows()
                if w["app"] == app or w["app"].lower() in _keys(ctx, app)]
        if not wins:
            raise Fail(f"{_app(ctx, app).name} is not open")
        ctx.it = ctx.desk.window_target(wins[0])
    w0 = [x for x in ctx.desk.windows() if ctx.desk.window_target(x) == ctx.it] if ctx.it else []
    before = w0[0]["workspace"] if w0 else None
    _win(ctx, "move-workspace", arg=str(n - 1))
    undo = None
    if before is not None and ctx.desk.name == "gnome":
        t = ctx.it
        undo = lambda: ctx.desk.window("move-workspace", t, str(before))
    return Result(show=f"→ workspace {n}", undo=undo)


@cmd("fullscreen", f"[make] [{THIS}] (fullscreen|full screen)", "toggle (fullscreen|full screen)",
     "(fullscreen|full screen) [mode] on", group="windows", help="fullscreen")
def fullscreen(ctx):
    w = _win(ctx, "fullscreen", arg="toggle")
    on = w.get("fullscreen")
    return Result(show="fullscreen" if on else "fullscreen off",
                  undo=lambda: ctx.desk.window("fullscreen", "", "toggle"))


@cmd("unfullscreen", "(exit|leave|quit) (fullscreen|full screen)", "(fullscreen|full screen) off",
     group="windows")
def unfullscreen(ctx):
    _win(ctx, "fullscreen", arg="off")
    return Result(show="fullscreen off")


@cmd("maximize", f"maximize [{THIS}]", f"make {THIS} (big|bigger)", group="windows", help="maximize")
def maximize(ctx):
    _win(ctx, "maximize", arg="on")
    return Result(show="maximized", undo=lambda: ctx.desk.window("restore"))


@cmd("minimize", f"(minimize|hide) [{THIS}]", group="windows", help="minimize")
def minimize(ctx):
    w = _win(ctx, "minimize")
    t = ctx.desk.window_target(w)
    return Result(show="minimized", undo=lambda: ctx.desk.window("restore", t))


@cmd("restore", f"(restore|unmaximize|un maximize) [{THIS}]", "(normal|regular) size", group="windows")
def restore(ctx):
    _win(ctx, "restore")
    return Result(show="restored")


@cmd("float", f"float [{THIS}]", f"make {THIS} (float|floating)", "toggle (float|floating)",
     group="windows", help="float · tile (hyprland)")
def float_(ctx):
    ctx.desk.float("toggle", _target(ctx, True))
    return Result(show="floating toggled", undo=lambda: ctx.desk.float("toggle"))


@cmd("tile", f"tile [{THIS}]", f"make {THIS} (tiled|tile)", group="windows")
def tile(ctx):
    ctx.desk.float("disable", _target(ctx, True))
    return Result(show="tiled")


@cmd("snap", f"(snap|move|put) [{THIS}] [to] [the] {{dir}} [half|side]", group="windows",
     help="snap left · move it to the right")
def snap(ctx, dir):
    _win(ctx, "snap", arg=dir)
    return Result(show=f"snapped {dir}")


@cmd("center", f"(center|centre) [{THIS}]", group="windows")
def center(ctx):
    _win(ctx, "center")
    return Result(show="centered")


@cmd("focus_dir", "(focus|go|look) [the] [window] [to the|on the] {dir}", "{dir} window",
     group="windows", help="focus left")
def focus_dir(ctx, dir):
    w = ctx.desk.window("focus-direction", "", dir)
    if not w:
        raise Fail(f"No window to the {dir}")
    ctx.it = ctx.desk.window_target(w)
    return Result(show=(w.get("name") or dir).lower())


@cmd("cycle", "(next|other) window", "switch (window|windows)", "previous window", group="windows")
def cycle(ctx):
    w = ctx.desk.window("cycle", "", "previous" if "previous" in ctx.heard else "next")
    if not w:
        raise Fail("No other window here")
    ctx.it = ctx.desk.window_target(w)
    return Result(show=(w.get("name") or "window").lower())


# ====================================================================== workspaces
@cmd("goto_ws", "[(go|switch|move) to] [the] workspace {n}", "(show|open) [the] workspace {n}",
     "desktop {n}", group="workspaces", help="workspace 2")
def goto_ws(ctx, n):
    before = ctx.desk.workspace("current")
    ctx.desk.workspace("goto", n - 1)
    undo = (lambda: ctx.desk.workspace("goto", before)) if before is not None else None
    return Result(show=f"workspace {n}", undo=undo)


@cmd("next_ws", "next (workspace|desktop)", "(workspace|desktop) (right|forward)",
     group="workspaces", help="next / previous workspace")
def next_ws(ctx):
    i = ctx.desk.workspace("next")
    return Result(show=f"workspace {i + 1}" if i is not None else "workspace",
                  undo=lambda: ctx.desk.workspace("previous"))


@cmd("prev_ws", "(previous|last) (workspace|desktop)", "(workspace|desktop) (left|back)",
     group="workspaces")
def prev_ws(ctx):
    i = ctx.desk.workspace("previous")
    if i is None:
        raise Fail("Already on the first workspace")
    return Result(show=f"workspace {i + 1}", undo=lambda: ctx.desk.workspace("next"))


@cmd("overview", "[show] [the] overview", "show [all] (windows|workspaces)", "(activities|activity)",
     group="workspaces", help="overview · show apps")
def overview(ctx):
    ctx.desk.overview("toggle")
    return Result(show="overview")


@cmd("show_apps", "show [all] [the] (apps|applications)", "(app|application) (grid|menu|launcher)",
     group="workspaces")
def show_apps(ctx):
    if ctx.desk.name == "hyprland":
        ctx.desk.overview("hide")
        sy.spawn(["rofi", "-show", "drun"])
    else:
        ctx.desk.overview("apps")
    return Result(show="apps")


@cmd("hide_overview", "(close|hide|exit) [the] (overview|activities)",
     "(close|hide|exit) [the] (apps|applications|app grid|app menu|app launcher)",
     "back to [the] (workspace|desktop|windows)", "(go|take me) back to [the] (workspace|desktop|windows)", group="workspaces",
     help="hide apps · empty workspace")
def hide_overview(ctx):
    ctx.desk.overview("hide")
    return Result(show="overview closed")


# ====================================================================== volume
def _set_vol(ctx, pct):
    old, _ = sy.volume()
    pct = sy.set_volume(pct)
    ctx.desk.osd("volume", pct / 100)
    # adjust: so "more" / "less" right after "volume thirty" step the volume
    return Result(show=f"volume {pct}", undo=lambda: (sy.set_volume(old), ctx.desk.osd("volume", old / 100)),
                  adjust=("volume", ctx.cfg["step_volume"]))


def _step_vol(ctx, delta):
    cur, _ = sy.volume()
    r = _set_vol(ctx, cur + delta)
    r.adjust = ("volume", delta)
    return r


@cmd("vol_up", "[turn] [the] (volume|sound) up [a bit|a little]", "(louder|increase [the] volume)",
     "turn it up", group="volume", help="volume up / down · volume 40 · mute")
def vol_up(ctx):
    return _step_vol(ctx, ctx.cfg["step_volume"])


@cmd("vol_down", "[turn] [the] (volume|sound) down [a bit|a little]",
     "(quieter|softer|decrease [the] volume|lower [the] volume)", "turn it down", group="volume")
def vol_down(ctx):
    return _step_vol(ctx, -ctx.cfg["step_volume"])


@cmd("vol_up_by", "[turn] [the] volume up by {pct} [percent]", group="volume")
def vol_up_by(ctx, pct):
    return _step_vol(ctx, pct)


@cmd("vol_down_by", "[turn] [the] volume down by {pct} [percent]", group="volume")
def vol_down_by(ctx, pct):
    return _step_vol(ctx, -pct)


@cmd("vol_set", "[set] [the] (volume|sound) [to] {pct} [percent]", group="volume")
def vol_set(ctx, pct):
    return _set_vol(ctx, pct)


@cmd("vol_max", "(max|maximum|full) volume", "volume (max|maximum|full)", group="volume")
def vol_max(ctx):
    return _set_vol(ctx, 100)


@cmd("mute", "mute", "mute [the] (sound|audio|volume|speakers)", "(sound|audio) off", group="volume")
def mute(ctx):
    sy.set_mute(True)
    ctx.desk.osd("muted", 0)
    return Result(show="muted", undo=lambda: sy.set_mute(False))


@cmd("unmute", "unmute", "unmute [the] (sound|audio|volume|speakers)", "(sound|audio) on", group="volume")
def unmute(ctx):
    sy.set_mute(False)
    v, _ = sy.volume()
    ctx.desk.osd("volume", v / 100)
    return Result(show=f"volume {v}", undo=lambda: sy.set_mute(True))


@cmd("mic_mute", "mute [the] (mic|microphone)", "(mic|microphone) off", group="volume",
     help="mute the mic (fedora can't hear you then)")
def mic_mute(ctx):
    sy.set_mute(True, sy.SOURCE)
    ctx.desk.osd("mic-muted", 0)
    return Result(show="mic muted · fedora can't hear you",
                  say="Microphone muted. I can't hear you until you unmute it.")


@cmd("mic_unmute", "unmute [the] (mic|microphone)", "(mic|microphone) on", group="volume")
def mic_unmute(ctx):
    sy.set_mute(False, sy.SOURCE)
    ctx.desk.osd("mic", 1)
    return Result(show="mic on")


# ====================================================================== brightness
def _set_bright(ctx, pct):
    old = ctx.desk.get_brightness()
    pct = ctx.desk.set_brightness(pct)
    return Result(show=f"brightness {pct}", undo=lambda: ctx.desk.set_brightness(old),
                  adjust=("brightness", ctx.cfg["step_brightness"]))


def _step_bright(ctx, delta):
    r = _set_bright(ctx, ctx.desk.get_brightness() + delta)
    r.adjust = ("brightness", delta)
    return r


@cmd("bright_up", "[turn] [the] brightness up [a bit|a little]", "(brighter|increase [the] brightness)",
     "[make] [the] screen brighter", group="brightness", help="brightness up / down · brightness 60")
def bright_up(ctx):
    return _step_bright(ctx, ctx.cfg["step_brightness"])


@cmd("bright_down", "[turn] [the] brightness down [a bit|a little]",
     "(dimmer|darker|decrease [the] brightness|lower [the] brightness)", "[make] [the] screen (dimmer|darker)",
     "dim [the] screen", group="brightness")
def bright_down(ctx):
    return _step_bright(ctx, -ctx.cfg["step_brightness"])


@cmd("bright_set", "[set] [the] brightness [to] {pct} [percent]", group="brightness")
def bright_set(ctx, pct):
    return _set_bright(ctx, pct)


@cmd("bright_max", "(max|maximum|full) brightness", "brightness (max|maximum|full)", group="brightness")
def bright_max(ctx):
    return _set_bright(ctx, 100)


# ====================================================================== more / less / again / undo
@cmd("more", "more", "(a bit|a little|little) more", "(higher|up) [more]", "increase [it]",
     "(raise|turn) it up", "raise it", group="assistant",
     help="more · less · again · undo")
def more(ctx):
    if not ctx.last_adjust:
        raise Fail("More of what?")
    kind, delta = ctx.last_adjust
    return (_step_vol if kind == "volume" else _step_bright)(ctx, abs(delta))


@cmd("less", "less", "(a bit|a little|little) less", "lower [it]", "(decrease|reduce) [it]",
     "turn it down", group="assistant")
def less(ctx):
    if not ctx.last_adjust:
        raise Fail("Less of what?")
    kind, delta = ctx.last_adjust
    return (_step_vol if kind == "volume" else _step_bright)(ctx, -abs(delta))


@cmd("again", "again", "(do it|do that|repeat) again", "repeat [that]", "one more time", group="assistant")
def again(ctx):
    if not ctx.last_command:
        raise Fail("Nothing to repeat")
    return ctx.engine.execute_one(*ctx.last_command, ctx)


@cmd("undo", "undo [that|it]", "go back", "(put|change) it back", group="assistant")
def undo(ctx):
    while ctx.undo_stack:
        name, fn = ctx.undo_stack.pop()
        fn()
        return Result(show=f"undone", quiet=False)
    raise Fail("Nothing to undo")


# ====================================================================== media
@cmd("play", "play", "(resume|continue) [the] [music|song|video]", "play [the] (music|song|video)",
     group="media", help="play · pause · next · previous · what's playing")
def play(ctx):
    ok, out = sy.media("play")
    if not ok:
        raise Fail("Nothing to play")
    return Result(show="play")


@cmd("pause", "pause [the] [music|song|video]", "stop [the] (music|song|video|playback)", group="media")
def pause(ctx):
    ok, _ = sy.media("pause")
    if not ok:
        raise Fail("Nothing is playing")
    return Result(show="paused", undo=lambda: sy.media("play"))


@cmd("next_track", "next [song|track|video]", "skip [this] [song|track]", "play [the] next [song|track]",
     group="media")
def next_track(ctx):
    ok, _ = sy.media("next")
    if not ok:
        raise Fail("Nothing is playing")
    return Result(show="next")


@cmd("prev_track", "previous [song|track|video]", "play [the] previous [song|track]", "last (song|track)",
     group="media")
def prev_track(ctx):
    ok, _ = sy.media("previous")
    if not ok:
        raise Fail("Nothing is playing")
    return Result(show="previous")


@cmd("now_playing", "what is playing", "what's playing", "what (song|music) is (this|playing)",
     "what am i listening to", group="media")
def now_playing(ctx):
    t = sy.now_playing()
    if not t:
        return Result(show="nothing playing", say="Nothing is playing.")
    return Result(show=t[:60], say=t)


# ====================================================================== wifi / bluetooth
@cmd("wifi_on", "(turn|switch) [the] wifi on", "(turn|switch) on [the] wifi", "(enable|connect) [the] wifi",
     "wifi on", "(turn|switch) on [the] internet", group="network",
     help="wifi on / off · connect to <saved network> · bluetooth on / off · connect my <device>")
def wifi_on(ctx):
    sy.wifi(True)
    return Result(show="wi-fi on", undo=lambda: sy.wifi(False))


@cmd("wifi_off", "(turn|switch) [the] wifi off", "(turn|switch) off [the] wifi", "(disable) [the] wifi",
     "wifi off", "(turn|switch) off [the] internet", group="network")
def wifi_off(ctx):
    sy.wifi(False)
    return Result(show="wi-fi off", undo=lambda: sy.wifi(True))


@cmd("wifi_connect", "connect [to] [the] {network} [network|wifi]", "(join|use) [the] {network} [network|wifi]",
     group="network")
def wifi_connect(ctx, network):
    sy.wifi(True)
    ctx.feedback.indicator("thinking", f"connecting to {network}")
    ok, out = sy.wifi_connect(network)
    if not ok:
        raise Fail(f"Could not connect to {network}")
    return Result(show=f"connected · {network}")


@cmd("wifi_disconnect", "disconnect [from] [the] wifi", "disconnect [from] [the] (network|internet)",
     group="network")
def wifi_disconnect(ctx):
    if not sy.wifi_disconnect():
        raise Fail("Wi-Fi is not connected")
    return Result(show="wi-fi disconnected")


@cmd("network_name", "(what|which) (wifi|network) am i (on|connected to)", "what is my (wifi|network)",
     "am i connected", group="network")
def network_name(ctx):
    n = sy.network_name()
    return Result(show=n or "not connected", say=f"You are connected to {n}." if n else "You are not connected.")


@cmd("bt_on", "(turn|switch) [the] bluetooth on", "(turn|switch) on [the] bluetooth", "(enable) [the] bluetooth",
     "bluetooth on", group="network")
def bt_on(ctx):
    ctx.desk.bluetooth(True)
    return Result(show="bluetooth on", undo=lambda: ctx.desk.bluetooth(False))


@cmd("bt_off", "(turn|switch) [the] bluetooth off", "(turn|switch) off [the] bluetooth",
     "(disable) [the] bluetooth", "bluetooth off", group="network")
def bt_off(ctx):
    ctx.desk.bluetooth(False)
    return Result(show="bluetooth off", undo=lambda: ctx.desk.bluetooth(True))


@cmd("bt_connect", "connect [to] [my] [the] {device}", "pair [with] [my] [the] {device}", group="network")
def bt_connect(ctx, device):
    mac = sy.bt_devices().get(device) or device
    name = next((n for n, m in sy.bt_devices().items() if m == mac), device)
    ctx.desk.bluetooth(True)
    ctx.feedback.indicator("thinking", f"connecting {name}")
    ok, _ = sy.bt_connect(mac, True)
    if not ok:
        raise Fail(f"Could not connect {name}")
    return Result(show=f"connected · {name}")


@cmd("bt_disconnect", "disconnect [from] [my] [the] {device}", group="network")
def bt_disconnect(ctx, device):
    mac = sy.bt_devices().get(device) or device
    sy.bt_connect(mac, False)
    return Result(show="disconnected")


@cmd("airplane_on", "airplane mode [on]", "(turn|switch) on airplane mode", "(enable) airplane mode",
     "flight mode [on]", group="network")
def airplane_on(ctx):
    ctx.desk.airplane(True)
    return Result(show="airplane mode on", undo=lambda: ctx.desk.airplane(False))


@cmd("airplane_off", "airplane mode off", "(turn|switch) off airplane mode", "(disable) airplane mode",
     "flight mode off", group="network")
def airplane_off(ctx):
    ctx.desk.airplane(False)
    return Result(show="airplane mode off", undo=lambda: ctx.desk.airplane(True))


# ====================================================================== screenshots
@cmd("shot_full", "[take a] screenshot", "[take a] screenshot [of] [the] (whole|full|entire) screen",
     "capture [the] screen", group="screenshots",
     help="screenshot · screenshot area · screenshot window · screenshot in 5 seconds")
def shot_full(ctx):
    return _shot(ctx, "full")


@cmd("shot_area", "[take a] screenshot [of] [an|a|the] (area|region|part|selection)",
     "(area|region|partial) screenshot", group="screenshots")
def shot_area(ctx):
    return _shot(ctx, "area")


@cmd("shot_window", f"[take a] screenshot [of] {THIS}", "window screenshot", group="screenshots")
def shot_window(ctx):
    return _shot(ctx, "window")


@cmd("shot_delay", "[take a] screenshot in {delay} [seconds|second]", group="screenshots")
def shot_delay(ctx, delay):
    for i in range(delay, 0, -1):
        ctx.feedback.indicator("timer", f"screenshot in {i}")
        time.sleep(1)
    ctx.feedback.indicator("hide")
    time.sleep(0.25)
    return _shot(ctx, "full")


def _shot(ctx, mode):
    ctx.feedback.indicator("hide")    # keep the box out of the picture
    time.sleep(0.25)
    path = ctx.desk.screenshot(mode)
    if mode == "area":
        return Result(quiet=True)
    return Result(show="screenshot saved" if path or ctx.desk.name == "hyprland" else "screenshot")


# ====================================================================== session / power
@cmd("lock", "lock [the] (screen|computer|laptop|system)", "lock", "lock it", group="power",
     help="lock · suspend · log out · restart · power off · cancel")
def lock(ctx):
    ctx.desk.lock()
    return Result(show="locked")


@cmd("suspend", "suspend [the] [computer|laptop|system]", "(go to|put [the] (computer|laptop) to) sleep",
     "sleep [now]", group="power")
def suspend(ctx):
    if ctx.cfg["dry_run_power"]:
        return Result(show="(dry run) suspend")
    ctx.after(lambda: ctx.desk.suspend(), 0.8)
    return Result(show="suspending")


def _power(ctx, label, question, fn):
    if not ctx.confirm(question):
        return Result(show="cancelled", say="Cancelled.")
    if not ctx.countdown(label):
        return Result(show="cancelled", say="Cancelled.")
    if ctx.cfg["dry_run_power"]:
        return Result(show=f"(dry run) {label}")
    ctx.after(fn, 0.5)
    return Result(show=label)


@cmd("logout", "(log out|logout|sign out|log off)", "end [the] session", group="power")
def logout(ctx):
    return _power(ctx, "logging out", "Log out? Say yes.", ctx.desk.logout)


@cmd("reboot", "(restart|reboot) [the] [computer|laptop|system|pc]", group="power")
def reboot(ctx):
    return _power(ctx, "restarting", "Restart? Say yes.", ctx.desk.reboot)


@cmd("poweroff", "(power off|shut down|shutdown|turn off|switch off) [the] [computer|laptop|system|pc]",
     group="power")
def poweroff(ctx):
    return _power(ctx, "powering off", "Power off? Say yes.", ctx.desk.poweroff)


# ====================================================================== fan
@cmd("fan_mode", "[set] [the] (fan|fans) [to] {fanmode} [mode|speed]", "{fanmode} fan [mode]",
     group="system", help="fan auto / full / quiet · fan status")
def fan_mode(ctx, fanmode):
    ok, out = sy.fan(fanmode)
    if not ok:
        raise Fail("Fan control is not available")
    return Result(show=f"fan {fanmode}")


@cmd("fan_status", "fan status", "(how fast|what speed) is the fan", "what is the fan (mode|doing)",
     group="system")
def fan_status(ctx):
    s = sy.fan_status()
    return Result(show=s.lower(), say=s + ".")


# ====================================================================== desktop settings
@cmd("night_on", "night light [on]", "(turn|switch) on [the] night light", "(enable|start) [the] night light",
     group="system", help="night light on / off · do not disturb · dark mode · keep awake")
def night_on(ctx):
    ctx.desk.night_light(True)
    return Result(show="night light on", undo=lambda: ctx.desk.night_light(False))


@cmd("night_off", "night light off", "(turn|switch) off [the] night light", "(disable|stop) [the] night light",
     group="system")
def night_off(ctx):
    ctx.desk.night_light(False)
    return Result(show="night light off", undo=lambda: ctx.desk.night_light(True))


@cmd("dnd_on", "do not disturb [on]", "(turn|switch) on do not disturb", "(silence|mute) notifications",
     group="system")
def dnd_on(ctx):
    ctx.desk.dnd(True)
    return Result(show="do not disturb on", undo=lambda: ctx.desk.dnd(False))


@cmd("dnd_off", "do not disturb off", "(turn|switch) off do not disturb", "unmute notifications",
     "(allow|enable|turn on) notifications [again]",
     group="system")
def dnd_off(ctx):
    ctx.desk.dnd(False)
    return Result(show="do not disturb off", undo=lambda: ctx.desk.dnd(True))


@cmd("dark", "dark (mode|theme)", "(turn|switch) on dark (mode|theme)", "(go|switch to) dark [mode]",
     group="system")
def dark(ctx):
    ctx.desk.dark_mode(True)
    return Result(show="dark mode", undo=lambda: ctx.desk.dark_mode(False))


@cmd("light", "light (mode|theme)", "(turn|switch) off dark (mode|theme)", "(go|switch to) light [mode]",
     group="system")
def light(ctx):
    ctx.desk.dark_mode(False)
    return Result(show="light mode", undo=lambda: ctx.desk.dark_mode(True))


@cmd("awake_on", "keep [the] (screen|computer|laptop|system) awake", "(stay|keep) awake",
     "(caffeine|coffee) [mode] on", "don't (sleep|lock)", "(turn on|enable|start|switch on) (caffeine|coffee) [mode]",
     "(caffeine|coffee) [mode]", group="system")
def awake_on(ctx):
    ctx.desk.keep_awake(True)
    return Result(show="keeping awake", undo=lambda: ctx.desk.keep_awake(False))


@cmd("awake_off", "(stop keeping|don't keep) [the] (screen|computer|laptop|system) awake",
     "(caffeine|coffee) [mode] off", "allow sleep", group="system")
def awake_off(ctx):
    ctx.desk.keep_awake(False)
    return Result(show="normal sleep")


# ====================================================================== info
@cmd("battery", "[what is] [the] battery [level|percentage|status]", "how much battery [is left|do i have]",
     "(am i|is it) charging", group="info",
     help="battery · time · date · temperature · disk space · what network")
def battery(ctx):
    pct, status, ac = sy.battery()
    if pct is None:
        return Result(show="no battery", say="There is no battery.")
    s = f"Battery {pct} percent" + (", charging" if status == "Charging" else
                                     ", plugged in" if ac else "")
    return Result(show=s.lower(), say=s + ".")


@cmd("time", "what time is it", "[what is] the time", "time [please]", "tell me the time", group="info")
def time_(ctx):
    t = sy.time_text()
    return Result(show=dt.datetime.now().strftime("%-I:%M %p").lower(), say=f"It's {t}.")


@cmd("date", "what (day|date) is it", "[what is] [the|today's] date", "what is today", group="info")
def date(ctx):
    d = sy.date_text()
    return Result(show=d.lower(), say=f"It's {d}.")


@cmd("temp", "[what is] [the] [cpu] temperature", "how hot is (it|the (cpu|laptop|computer))",
     "cpu (temp|temperature)", group="info")
def temp(ctx):
    t = sy.cpu_temp()
    if t is None:
        raise Fail("I can't read the temperature")
    return Result(show=f"cpu {t}°c", say=f"The CPU is at {t} degrees.")


@cmd("disk", "[how much] (disk|storage) [space] [is] [free|left]", "how much space is left", group="info")
def disk(ctx):
    s = sy.disk_free()
    return Result(show=s.replace("gigabytes", "gb"), say=f"{s}.")


@cmd("vol_query", "what is the volume", "how loud is it", group="info")
def vol_query(ctx):
    v, m = sy.volume()
    s = "Muted" if m else f"Volume {v} percent"
    return Result(show=s.lower(), say=s + ".")


@cmd("bt_query", "what is connected", "(which|what) (devices|bluetooth) (are|is) connected", group="info")
def bt_query(ctx):
    c = sy.bt_connected()
    s = ("Connected: " + ", ".join(c)) if c else "No Bluetooth devices connected"
    return Result(show=s.lower(), say=s + ".")


# ====================================================================== timers
@cmd("timer", "(set|start) [a] timer [for] {dur}", "timer [for] {dur}", "{dur} timer", group="timers",
     help="timer 10 minutes · remind me in 20 minutes to … · cancel the timer · how long is left")
def timer(ctx, dur):
    ctx.timers.add(dur, "")
    return Result(show=f"timer {_dur_text(dur)}", say=f"Timer set for {_dur_text(dur)}.")


@cmd("remind", "remind me in {dur} to {text}", "remind me to {text} in {dur}", group="timers")
def remind(ctx, dur, text):
    ctx.timers.add(dur, text)
    return Result(show=f"in {_dur_text(dur)}: {text}", say=f"Okay, in {_dur_text(dur)}.")


@cmd("timer_cancel", "(cancel|stop|delete) [the|my|all] (timer|timers|reminder|reminders)", group="timers")
def timer_cancel(ctx):
    n = ctx.timers.cancel_all()
    if not n:
        raise Fail("There is no timer")
    return Result(show="timer cancelled", say="Cancelled.")


@cmd("timer_left", "how (long|much time) is left", "(timer|time) left", "check [the] timer", group="timers")
def timer_left(ctx):
    left = ctx.timers.left()
    if left is None:
        return Result(show="no timer", say="There is no timer.")
    return Result(show=f"{_dur_text(left)} left", say=f"{_dur_text(left)} left.")


def _dur_text(seconds: int) -> str:
    seconds = int(round(seconds))
    h, rem = divmod(seconds, 3600)
    m, s = divmod(rem, 60)
    parts = []
    if h:
        parts.append(f"{h} hour" + ("s" if h > 1 else ""))
    if m:
        parts.append(f"{m} minute" + ("s" if m > 1 else ""))
    if s and not h:
        parts.append(f"{s} second" + ("s" if s > 1 else ""))
    return " ".join(parts) or "0 seconds"


# ====================================================================== typing / search / sites
@cmd("type", "type {text}", "write {text}", group="typing",
     help="type <words> · start dictation … stop dictation · search for <words> · open youtube")
def type_(ctx, text):
    ctx.desk.type_text(ctx.engine.punctuate(text))
    return Result(show=f"typed · {text[:40]}")


@cmd("dictation", "(start|begin) (dictation|dictating|typing)", "dictation mode", group="typing")
def dictation(ctx):
    ctx.start_dictation()
    return Result(show="dictation · say stop dictation to end", quiet=False)


@cmd("keys", "press {keyname}", group="typing")
def keys(ctx, keyname):
    ctx.desk.keys(keyname)
    return Result(show=f"pressed {keyname}")


def _youtube_first(query: str) -> str | None:
    """Video id of YouTube's top result for a search (needs internet)."""
    import json as _json
    import urllib.request
    url = "https://www.youtube.com/results?search_query=" + urllib.parse.quote_plus(query)
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0", "Accept-Language": "en"})
        html = urllib.request.urlopen(req, timeout=6).read().decode("utf-8", "replace")
        m = re.search(r'"videoRenderer":\{"videoId":"([\w-]{11})"', html) or \
            re.search(r'"videoId":"([\w-]{11})"', html)
        if m:
            return m.group(1)
    except Exception:
        pass
    rc, out = sy.run(["yt-dlp", "--no-warnings", "--get-id", f"ytsearch1:{query}"], timeout=15)
    out = out.strip().splitlines()
    return out[0] if rc == 0 and out and re.fullmatch(r"[\w-]{11}", out[0]) else None


def _app_windows(ctx, app_id: str) -> list[dict]:
    keys = _keys(ctx, app_id)
    return [w for w in ctx.desk.windows()
            if w["app"] == app_id or w["app"].lower() in keys
            or w["app"].lower().removesuffix(".desktop") in keys]


def _open_url_in_app(ctx, app_name: str, url: str) -> bool:
    """Open a link inside an installed web app (Brave/Chrome "install as app"),
    e.g. YouTube or YouTube Music, instead of a browser tab.

    These apps can only take a link by opening a new window, so the swap is
    made seamless: the old window is paused, the new one opens, takes the old
    one's place (workspace, maximized/fullscreen/minimized), then the old one
    closes. One window, no gap, nothing jumps to another workspace."""
    import shlex
    for a in ctx.apps.values() if isinstance(ctx.apps, dict) else ctx.apps:
        if a.name.lower() != app_name.lower() or "--app-id=" not in a.exec:
            continue
        argv = [x for x in shlex.split(a.exec) if not x.startswith("%")
                and not x.startswith("--app-launch-url-for-shortcuts-menu-item")]
        try:
            old = _app_windows(ctx, a.id)
            before = {w["id"] for w in ctx.desk.windows()}
        except Exception:
            old, before = [], set()
        if old:
            sy.run(["playerctl", "--player=brave,chromium,chrome", "pause"], timeout=2)
        sy.spawn(argv + [f"--app-launch-url-for-shortcuts-menu-item={url}"])
        if not old:
            return True
        new = _wait_new_window(ctx, a.id, before, timeout=10)
        if new is None:
            return True          # keep the old window rather than lose it
        o = old[0]
        t = ctx.desk.window_target(new)
        hypr = ctx.desk.name == "hyprland"
        try:
            if o.get("minimized"):
                ctx.desk.window("minimize", t)
            elif o["workspace"] != new["workspace"]:
                ctx.desk.window("move-workspace", t, str(o["workspace"] - (1 if hypr else 0)))
            if not hypr and not o.get("minimized"):
                if o.get("fullscreen"):
                    ctx.desk.window("fullscreen", t, "on")
                elif o.get("maximized") and not new.get("maximized"):
                    ctx.desk.window("maximize", t, "on")
            for w in old:
                ctx.desk.window("close", ctx.desk.window_target(w))
        except Exception:
            pass
        return True
    return False


def _play(ctx, app_name: str, url: str):
    if not _open_url_in_app(ctx, app_name, url):
        sy.spawn(["xdg-open", url])


def _ytmusic_song(query: str) -> str | None:
    """Top *song* on YouTube Music (the official track, not a lyrics video)."""
    try:
        from ytmusicapi import YTMusic
        for r in YTMusic().search(query, filter="songs", limit=1):
            if r.get("videoId"):
                return r["videoId"]
    except Exception:
        pass
    return None


@cmd("youtube", "play {text} on youtube", "(play|watch) {text} (on|from) you tube",
     "(youtube|you tube) {text}", "play {text} on you tube", group="typing",
     help="play <song> on youtube · play <song> on youtube music (needs internet)")
def youtube(ctx, text):
    text = re.sub(r"\b(the )?(song|video)\b$", "", text).strip() or text
    ctx.feedback.indicator("thinking", f"youtube · {text[:40]}")
    vid = _youtube_first(text)
    if vid is None:
        if sy.run(["nmcli", "networking", "connectivity"])[1].strip() not in ("full", "limited"):
            raise Fail("No internet, can't reach YouTube")
        _play(ctx, "YouTube", "https://www.youtube.com/results?search_query=" + urllib.parse.quote_plus(text))
        return Result(show=f"youtube results · {text[:40]}")
    _play(ctx, "YouTube", f"https://www.youtube.com/watch?v={vid}")
    return Result(show=f"playing on youtube · {text[:40]}")


@cmd("youtube_music", "play {text} on youtube music", "play {text} on you tube music", group="typing")
def youtube_music(ctx, text):
    ctx.feedback.indicator("thinking", f"youtube music · {text[:40]}")
    vid = _ytmusic_song(text) or _youtube_first(text + " song")
    if vid is None:
        raise Fail("No internet, can't reach YouTube")
    _play(ctx, "YouTube Music", f"https://music.youtube.com/watch?v={vid}")
    return Result(show=f"playing on youtube music · {text[:40]}")


@cmd("search", "(search|google) [for] {text}", "look up {text}", group="typing")
def search(ctx, text):
    url = ctx.cfg.get("search_url", "https://www.google.com/search?q={}").format(urllib.parse.quote_plus(text))
    sy.spawn(["xdg-open", url])
    return Result(show=f"searching · {text[:40]}")


@cmd("site", "(open|go to|show) [the] {site} [website|site]", group="typing")
def site(ctx, site):
    sy.spawn(["xdg-open", site])
    return Result(show=f"opening {urllib.parse.urlparse(site).netloc.removeprefix('www.')}")


# ====================================================================== routines / aliases
@cmd("routine", "{routine}", "(start|run|begin) [the] {routine} [routine|mode]", group="routines",
     help="your routines from routines.toml, e.g. work mode")
def routine(ctx, routine):
    r = config.routines().get(routine, {})
    steps = r.get("steps", [])
    done = 0
    for step in steps:
        ctx.feedback.indicator("thinking", step)
        try:
            results = ctx.engine.run_text(step, ctx, from_routine=True)
            done += all(x.ok for x in results)
        except Exception as e:  # keep going; report at the end
            ctx.log(f"routine {routine}: step {step!r} failed: {e}")
    name = r.get("name", routine.replace("_", " "))
    if done != len(steps):
        return Result(ok=False, show=f"{name}: {done}/{len(steps)} steps")
    return Result(show=name, say=r.get("say"))


@cmd("alias", "call {app} {text}", "(name|rename) {app} [to|as] {text}", group="routines",
     help="call google chrome browser (adds a name)")
def alias(ctx, app, text):
    name = re.sub(r"[^a-z0-9 ]", "", text.lower()).strip()
    if not name or ctx.engine.vocab.spell_phrase(name) is None:
        raise Fail("I can't learn that word")
    ctx.engine.add_alias(name, app)
    return Result(show=f"“{name}” = {_app(ctx, app).name}", say=f"Okay, {name} opens {_app(ctx, app).name}.")


# ====================================================================== assistant
@cmd("help", "help", "what can you do", "(show|list) [the|all] commands", "what can i say", group="assistant",
     help="help")
def help_(ctx):
    ctx.desk.help("fedora · say “fedora” then", ctx.engine.help_text())
    return Result(show="help", say="Here is what I can do.")


@cmd("mode_ptt", "push to talk [mode]", "stop listening", "(switch to|use) push to talk", group="assistant",
     help="stop listening · start listening · be quiet · talk to me")
def mode_ptt(ctx):
    ctx.set_mode("ptt")
    return Result(show="push to talk · super+alt+space")


@cmd("mode_wake", "(start|keep) listening", "wake word [mode]", "always listen", group="assistant")
def mode_wake(ctx):
    ctx.set_mode("wake")
    return Result(show="listening for “fedora”")


@cmd("mode_auto", "auto [listening] mode", "(automatic|auto) listening", group="assistant")
def mode_auto(ctx):
    ctx.set_mode("auto")
    return Result(show="auto mode")


@cmd("quiet", "be quiet", "(stop|don't) (talking|speaking)", "no (voice|talking)", "voice off", group="assistant")
def quiet(ctx):
    ctx.set_speak("never")
    return Result(show="voice off")


@cmd("talk", "talk to me", "(start|you can) (talking|speaking)", "voice on", group="assistant")
def talk(ctx):
    ctx.set_speak("answers")
    return Result(show="voice on", say="Okay.")


@cmd("cancel", "(cancel|never mind|nevermind|nothing|forget it|stop)", group="assistant")
def cancel(ctx):
    from .commands_extra import cancel_sleep_timers
    done = cancel_sleep_timers()
    if done:
        what = " and ".join(done)
        return Result(show=f"cancelled · {what}", say=f"Cancelled the {what}.")
    return Result(show="cancelled", quiet=False)


@cmd("thanks", "(thank you|thanks) [fedora]", "good job", group="assistant")
def thanks(ctx):
    return Result(show="☺", quiet=False)


# More commands live in their own file; importing registers them.
from . import commands_more  # noqa: E402,F401
from . import commands_life  # noqa: E402,F401
from . import commands_extra  # noqa: E402,F401
from . import phrasings  # noqa: E402,F401
