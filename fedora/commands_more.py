"""More commands: windows by app, desktop, tabs and pages, folders and settings
pages, audio output, power mode, clipboard, media seeking, system info,
weather and a calculator. Registered with the same @cmd as commands.py."""
from __future__ import annotations

import ast
import json
import math
import operator
import os
import re
import time
import urllib.parse
from pathlib import Path

from . import system as sy
from .commands import THIS, Fail, Result, _app, _app_windows, _keys, cmd


# ====================================================================== windows by app
def _wins(ctx, app):
    a = _app(ctx, app)
    w = _app_windows(ctx, app)
    if not w:
        raise Fail(f"{a.name} is not open")
    return a, w


@cmd("minimize_app", "(minimize|hide) [the] {app} [app|window|windows]", group="windows",
     help="minimize youtube music · show the desktop · bring back all windows")
def minimize_app(ctx, app):
    a, wins = _wins(ctx, app)
    shown = [w for w in wins if not w.get("minimized")]
    for w in shown:
        ctx.desk.window("minimize", ctx.desk.window_target(w))
    t = [ctx.desk.window_target(w) for w in shown]
    return Result(show=f"minimized {a.name}",
                  undo=lambda: [ctx.desk.window("focus", x) for x in t])


@cmd("maximize_app", "maximize [the] {app} [app|window]", group="windows")
def maximize_app(ctx, app):
    a, wins = _wins(ctx, app)
    t = ctx.desk.window_target(wins[0])
    ctx.desk.window("focus", t)
    ctx.desk.window("maximize", t, "on")
    ctx.it = t
    return Result(show=f"maximized {a.name}")


@cmd("restore_app", "(unminimize|un minimize|restore|bring back) [the] {app} [app|window|windows]",
     group="windows")
def restore_app(ctx, app):
    a, wins = _wins(ctx, app)
    for w in reversed(wins):
        ctx.desk.window("focus", ctx.desk.window_target(w))
    ctx.it = ctx.desk.window_target(wins[0])
    return Result(show=a.name)


@cmd("fullscreen_app", "(make|put) [the] {app} (fullscreen|full screen)", group="windows")
def fullscreen_app(ctx, app):
    a, wins = _wins(ctx, app)
    t = ctx.desk.window_target(wins[0])
    ctx.desk.window("focus", t)
    ctx.desk.window("fullscreen", t, "on")
    return Result(show=f"{a.name} fullscreen")


_hidden: list[str] = []


def _current_ws(ctx):
    cur = ctx.desk.workspace("current")
    return (cur + 1) if ctx.desk.name == "hyprland" else cur


@cmd("show_desktop", "show [the] desktop", "(minimize|hide) (all|everything|all windows|all the windows)",
     "clear the screen", group="windows")
def show_desktop(ctx):
    cur = _current_ws(ctx)
    wins = [w for w in ctx.desk.windows() if w["workspace"] == cur and not w.get("minimized")]
    if not wins:
        raise Fail("No windows to hide")
    _hidden[:] = [ctx.desk.window_target(w) for w in wins]
    for t in _hidden:
        ctx.desk.window("minimize", t)
    return Result(show=f"desktop · {len(wins)} hidden", undo=lambda: _bring_back(ctx))


def _bring_back(ctx):
    for t in reversed(_hidden):
        try:
            ctx.desk.window("focus", t)
        except Exception:
            pass
    n = len(_hidden)
    _hidden.clear()
    return n


@cmd("restore_all", "(bring back|restore|unminimize|un minimize) (all|everything|all windows|my windows)",
     "show my windows again", group="windows")
def restore_all(ctx):
    if not _hidden:
        cur = _current_ws(ctx)
        _hidden[:] = [ctx.desk.window_target(w) for w in ctx.desk.windows()
                      if w.get("minimized") and w["workspace"] in (cur, -1)]
    n = _bring_back(ctx)
    if not n:
        raise Fail("No hidden windows")
    return Result(show=f"{n} windows back")


@cmd("on_top", f"(keep|put|make) {THIS} [always] on top", "always on top", f"pin {THIS}",
     group="windows", help="keep this on top · move this to the other screen")
def on_top(ctx):
    w = ctx.desk.window("above", ctx.it if ctx.it else "", "on")
    if w is None:
        raise Fail("No window to do that to")
    t = ctx.desk.window_target(w)
    return Result(show="always on top · say “not on top” to undo",
                  undo=lambda: ctx.desk.window("above", t, "off"))


@cmd("not_on_top", f"(stop keeping|don't keep) {THIS} on top", f"unpin {THIS}",
     f"[make] {THIS} not on top", "not (on top|always on top)", group="windows")
def not_on_top(ctx):
    if ctx.desk.window("above", "", "off") is None:
        raise Fail("No window to do that to")
    return Result(show="not on top")


def _move_ws_by(ctx, delta):
    w = next((x for x in ctx.desk.windows() if x["focused"]), None)
    if not w:
        raise Fail("No window to move")
    base = w["workspace"] - (1 if ctx.desk.name == "hyprland" else 0)
    n = base + delta
    if n < 0:
        raise Fail("Already on the first workspace")
    ctx.desk.window("move-workspace", ctx.desk.window_target(w), str(n))
    ctx.it = ctx.desk.window_target(w)
    return Result(show=f"→ workspace {n + 1}")


@cmd("move_ws_next", f"(move|send|put) {THIS} to the next (workspace|desktop)", group="windows")
def move_ws_next(ctx):
    return _move_ws_by(ctx, 1)


@cmd("move_ws_prev", f"(move|send|put) {THIS} to the (previous|last) (workspace|desktop)", group="windows")
def move_ws_prev(ctx):
    return _move_ws_by(ctx, -1)


@cmd("move_monitor", f"(move|send|put) {THIS} to the (other|next|second) (screen|monitor|display)",
     group="windows")
def move_monitor(ctx):
    if ctx.desk.window("monitor", "", "next") is None:
        raise Fail("There is only one screen")
    return Result(show="moved to the other screen")


@cmd("empty_ws", "[go to] [a|an] (new|empty) (workspace|desktop)", group="workspaces")
def empty_ws(ctx):
    if ctx.desk.name == "hyprland":
        ctx.desk.dispatch('hl.dsp.focus({ workspace = "empty" })')
        return Result(show="empty workspace")
    used = {w["workspace"] for w in ctx.desk.windows()}
    n = next(i for i in range(0, 50) if i not in used)
    ctx.desk.workspace("goto", n)
    return Result(show=f"workspace {n + 1} (empty)")


# ====================================================================== tabs, pages, editing keys
def _key(name, combo, *templates, show="", group="keys", help=""):
    def f(ctx):
        ctx.desk.keys(combo)
        return Result(show=show or name.replace("_", " "))
    f.__name__ = name
    cmd(name, *templates, group=group, help=help)(f)


_key("new_tab", "ctrl+t", "[open] [a] new tab", show="new tab",
     help="new tab · close tab · next tab · reload · go back a page · zoom in · scroll down · copy · paste")
_key("close_tab", "ctrl+w", "close [the|this] tab", show="tab closed")
_key("reopen_tab", "ctrl+shift+t", "(reopen|re open|bring back|restore) [the] [last] [closed] tab",
     "open [the] closed tab [again]", show="tab reopened")
_key("next_tab", "ctrl+tab", "next tab", "(go to|switch to) [the] next tab", show="next tab")
_key("prev_tab", "ctrl+shift+tab", "previous tab", "(go to|switch to) [the] previous tab", show="previous tab")
_key("reload", "ctrl+r", "(reload|refresh) [the|this] [page|tab]", show="reloaded")
_key("page_back", "alt+left", "(go back|back) [a|one] page", "previous page", "go to the previous page",
     show="back")
_key("page_forward", "alt+right", "(go forward|forward) [a|one] page", "next page", show="forward")
_key("zoom_in", "ctrl+=", "zoom in", "(make|make the) (text|page|it) bigger", show="zoom in")
_key("zoom_out", "ctrl+minus", "zoom out", "(make|make the) (text|page|it) smaller", show="zoom out")
_key("zoom_reset", "ctrl+0", "(reset|normal) zoom", "zoom (reset|normal)", show="zoom reset")
_key("scroll_down", "page_down", "scroll down", "page down", show="scrolled down")
_key("scroll_up", "page_up", "scroll up", "page up", show="scrolled up")
_key("scroll_top", "ctrl+home", "(scroll|go) to the top", "top of the page", show="top")
_key("scroll_bottom", "ctrl+end", "(scroll|go) to the bottom", "bottom of the page", show="bottom")
_key("copy", "ctrl+c", "copy [that|it|this]", show="copied")
_key("paste", "ctrl+v", "paste [that|it|here]", show="pasted")
_key("cut", "ctrl+x", "cut [that|it|this]", show="cut")
_key("select_all", "ctrl+a", "select (all|everything)", show="selected all")
_key("save", "ctrl+s", "save [that|it|this|the file]", show="saved")
_key("escape", "escape", "escape", "press escape", show="escape")


@cmd("find_text", "find {text} on [the|this] page", "(find|search for) {text} on [the|this] page",
     group="keys")
def find_text(ctx, text):
    ctx.desk.keys("ctrl+f")
    time.sleep(0.25)
    ctx.desk.type_text(text)
    return Result(show=f"finding · {text[:40]}")


# ====================================================================== folders and settings pages
FOLDERS = {
    "downloads": "DOWNLOAD", "download": "DOWNLOAD", "documents": "DOCUMENTS", "document": "DOCUMENTS",
    "pictures": "PICTURES", "photos": "PICTURES", "music": "MUSIC", "videos": "VIDEOS",
    "desktop": "DESKTOP", "home": "HOME", "screenshots": "SCREENSHOTS", "trash": "TRASH",
    "projects": "~/Projects", "dotfiles": "~/dotfiles",
}


def _folder_path(key: str) -> str:
    if key == "HOME":
        return str(Path.home())
    if key == "TRASH":
        return "trash:///"
    if key == "SCREENSHOTS":
        rc, pics = sy.run(["xdg-user-dir", "PICTURES"])
        return str(Path(pics.strip() or Path.home() / "Pictures") / "Screenshots")
    if key.startswith("~"):
        return os.path.expanduser(key)
    rc, out = sy.run(["xdg-user-dir", key])
    return out.strip() or str(Path.home())


@cmd("open_folder", "(open|show) [my|the] {folder} folder", "(open|show) [my|the] {folder}",
     "(go to|take me to) [my|the] {folder} [folder]", group="apps",
     help="open downloads · open my pictures folder · open wifi settings")
def open_folder(ctx, folder):
    path = _folder_path(folder)
    if not path.startswith("trash:") and not Path(path).exists():
        raise Fail(f"{Path(path).name} folder doesn't exist")
    sy.spawn(["xdg-open", path])
    return Result(show=f"opening {Path(path).name if not path.startswith('trash:') else 'trash'}")


@cmd("settings_panel", "(open|show) [the] {panel} settings", "(open|show) [the] settings for {panel}",
     "{panel} settings", group="apps")
def settings_panel(ctx, panel):
    ctx.desk.settings_panel(panel)
    return Result(show=f"{panel} settings")


# ====================================================================== audio output
def _sinks():
    rc, out = sy.run(["pactl", "-f", "json", "list", "sinks"])
    try:
        return json.loads(out) if rc == 0 else []
    except ValueError:
        return []


def _move_streams(sink: str):
    sy.run(["pactl", "set-default-sink", sink])
    rc, out = sy.run(["pactl", "-f", "json", "list", "sink-inputs"])
    try:
        for si in json.loads(out) if rc == 0 else []:
            sy.run(["pactl", "move-sink-input", str(si["index"]), sink], timeout=2)
    except ValueError:
        pass


@cmd("audio_output", "(switch|change|move|send) [the] (audio|sound|output|music) to [my|the] {output}",
     "(use|play [the] sound (on|through)|play through) [my|the] {output}", "sound (on|through) [my|the] {output}",
     group="volume", help="switch audio to my speaker · use laptop speakers · where is the sound playing")
def audio_output(ctx, output):
    kind, _, ident = output.partition(":")
    if kind == "builtin":
        sink = next((s for s in _sinks() if s["name"].startswith("alsa_output")), None)
        if not sink:
            raise Fail("Laptop speakers not found")
        port = {"speakers": "analog-output-speaker", "headphones": "analog-output-headphones"}[ident]
        if any(p["name"] == port for p in sink.get("ports", [])):
            sy.run(["pactl", "set-sink-port", sink["name"], port])
        _move_streams(sink["name"])
        return Result(show="sound → laptop " + ident)
    mac = ident
    want = "bluez_output." + mac.replace(":", "_")
    sink = next((s for s in _sinks() if s["name"].startswith(want)), None)
    if sink is None:
        ctx.feedback.indicator("thinking", "connecting…")
        if not sy.bt_powered():
            ctx.desk.bluetooth(True)
        sy.bt_connect(mac)
        for _ in range(40):
            time.sleep(0.25)
            sink = next((s for s in _sinks() if s["name"].startswith(want)), None)
            if sink:
                break
    if sink is None:
        raise Fail("Couldn't connect to it")
    _move_streams(sink["name"])
    return Result(show=f"sound → {sink.get('description', 'bluetooth')}")


@cmd("audio_query", "where is the (sound|audio|music) (playing|going)", "(which|what) (speaker|output) is (on|in use|playing)",
     "what is the (audio|sound) output", group="info")
def audio_query(ctx):
    rc, default = sy.run(["pactl", "get-default-sink"])
    s = next((x for x in _sinks() if x["name"] == default.strip()), None)
    d = s.get("description", default) if s else default.strip()
    if s and s["name"].startswith("alsa_output"):
        d = "laptop " + ("headphones" if "headphones" in (s.get("active_port") or "") else "speakers")
    return Result(show=f"sound → {d}", say=f"Sound is playing on {d}.")


# ====================================================================== power mode, screen
PP = ("org.freedesktop.UPower.PowerProfiles", "/org/freedesktop/UPower/PowerProfiles",
      "org.freedesktop.UPower.PowerProfiles")


@cmd("power_mode", "{profile} mode [on]", "(switch|change|set) [the] power (mode|profile) to {profile}",
     "(turn|switch) on {profile} mode", group="power",
     help="power saver mode · balanced mode · performance mode · turn off the screen")
def power_mode(ctx, profile):
    old = sy.SYSTEM.get_prop(*PP, "ActiveProfile")
    sy.SYSTEM.set_prop(*PP, "ActiveProfile", "s", profile)
    names = {"power-saver": "power saver", "balanced": "balanced", "performance": "performance"}
    return Result(show=f"{names[profile]} mode",
                  undo=lambda: sy.SYSTEM.set_prop(*PP, "ActiveProfile", "s", old))


@cmd("power_query", "(what|which) power (mode|profile) [is on|am i in]", "what is the power (mode|profile)",
     group="info")
def power_query(ctx):
    p = sy.SYSTEM.get_prop(*PP, "ActiveProfile").replace("-", " ")
    return Result(show=f"{p} mode", say=f"{p.capitalize()} mode.")


@cmd("screen_off", "(turn|switch) off the (screen|display|monitor)", "(turn|switch) the (screen|display|monitor) off",
     "(screen|display) off", "blank the screen", group="power")
def screen_off(ctx):
    ctx.desk.screen_off()
    return Result(show="screen off · touch a key to wake")


# ====================================================================== clipboard
@cmd("clip_read", "read [me] [my|the] clipboard", "what is (in|on) [my|the] clipboard", "what did i copy",
     group="info", help="read my clipboard · clear the clipboard")
def clip_read(ctx):
    rc, out = sy.run(["wl-paste", "-n", "-t", "text"], timeout=3)
    text = out.strip() if rc == 0 else ""
    if not text:
        raise Fail("The clipboard has no text")
    short = text if len(text) <= 300 else text[:300] + "…"
    return Result(show=short[:60], say=short)


@cmd("clip_clear", "(clear|empty) [my|the] clipboard", group="info")
def clip_clear(ctx):
    sy.run(["wl-copy", "--clear"])
    return Result(show="clipboard cleared")


# ====================================================================== media seeking
def _seek(ctx, secs):
    rc, _ = sy.run(["playerctl", "position", f"{abs(secs)}{'+' if secs > 0 else '-'}"])
    if rc != 0:
        raise Fail("Nothing is playing")
    return Result(show=f"{'+' if secs > 0 else '−'}{abs(secs)} s")


@cmd("seek_fwd", "(skip|go|jump|fast) forward [by] {delay} (seconds|second)", "forward {delay} seconds",
     "(skip|go|jump|fast) forward", "fast forward", group="media",
     help="skip forward 30 seconds · go back 10 seconds · start the song again")
def seek_fwd(ctx, delay=10):
    return _seek(ctx, delay)


@cmd("seek_back", "(go|skip|jump) back [by] {delay} (seconds|second)", "rewind [by] {delay} (seconds|second)",
     "back {delay} seconds", "rewind", group="media")
def seek_back(ctx, delay=10):
    return _seek(ctx, -delay)


@cmd("restart_track", "(start|play) [the|this] (song|track|video) (again|from the start|from the beginning)",
     "(restart|replay) [the|this] (song|track|video)", group="media")
def restart_track(ctx):
    if sy.run(["playerctl", "position", "0"])[0] != 0:
        raise Fail("Nothing is playing")
    return Result(show="from the start")


# ====================================================================== system info
@cmd("ram", "[how much] (memory|ram) [is] [used|free|left]", "(memory|ram) usage", group="info",
     help="memory usage · cpu usage · uptime · my ip address · am i online · weather")
def ram(ctx):
    info = {}
    for line in open("/proc/meminfo"):
        k, v = line.split(":")
        info[k] = int(v.split()[0]) / 1048576
    used = info["MemTotal"] - info["MemAvailable"]
    return Result(show=f"memory {used:.1f} of {info['MemTotal']:.0f} GB",
                  say=f"{used:.1f} of {info['MemTotal']:.0f} gigabytes used.")


@cmd("cpu", "(cpu|processor) (usage|load)", "how busy is the (cpu|processor|computer|laptop)", group="info")
def cpu(ctx):
    def snap():
        v = list(map(int, open("/proc/stat").readline().split()[1:]))
        return sum(v), v[3] + v[4]
    t1, i1 = snap()
    time.sleep(0.4)
    t2, i2 = snap()
    pct = round(100 * (1 - (i2 - i1) / max(1, t2 - t1)))
    return Result(show=f"cpu {pct}%", say=f"The processor is {pct} percent busy.")


@cmd("uptime", "uptime", "how long has the (computer|laptop|system) been (on|running|up)", group="info")
def uptime(ctx):
    s = int(float(open("/proc/uptime").read().split()[0]))
    h, m = divmod(s // 60, 60)
    txt = (f"{h} hour{'s' if h != 1 else ''} " if h else "") + f"{m} minute{'s' if m != 1 else ''}"
    return Result(show=f"up {h}h {m}m", say=f"Up for {txt}.")


@cmd("ip", "what is my ip [address]", "[my] ip address", group="info")
def ip(ctx):
    rc, out = sy.run(["ip", "-4", "-br", "addr"])
    addrs = [l.split()[2].split("/")[0] for l in out.splitlines() if l.split() and l.split()[0] != "lo"
             and len(l.split()) > 2 and l.split()[1] == "UP"]
    if not addrs:
        raise Fail("No network address")
    return Result(show=" · ".join(addrs), say="Your address is " + ", ".join(a.replace(".", " dot ") for a in addrs) + ".")


@cmd("online", "am i (online|connected) [to the internet]", "is the internet (working|on)",
     "(check|test) [the] internet", group="info")
def online(ctx):
    rc, out = sy.run(["nmcli", "networking", "connectivity", "check"], timeout=8)
    state = out.strip()
    if state == "full":
        return Result(show="online", say="Yes, the internet works.")
    if state in ("limited", "portal"):
        return Result(ok=False, show=f"internet {state}", say="Connected, but the internet isn't fully working.")
    raise Fail("No internet")


@cmd("weather", "[what is] the weather [like] [today|now|outside]", "weather [today]", "how is the weather [today]",
     "(is it|will it) (going to )?rain [today]", group="info")
def weather(ctx):
    return _weather(ctx, "")


@cmd("weather_in", "[what is] the weather [like] in {text}", "weather in {text}", "how is the weather in {text}",
     group="info")
def weather_in(ctx, text):
    return _weather(ctx, text)


def _weather(ctx, place):
    import urllib.request
    url = "https://wttr.in/" + urllib.parse.quote(place) + "?format=" + urllib.parse.quote("%C|%t|%f|%h")
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "curl/8"})
        out = urllib.request.urlopen(req, timeout=8).read().decode().strip()
        cond, temp, feels, hum = out.split("|")
    except Exception:
        raise Fail("Can't get the weather. Is the internet on?")
    cond, temp, feels = cond.strip(), temp.strip().replace("+", ""), feels.strip().replace("+", "")
    where = f" in {place.title()}" if place else ""
    return Result(show=f"{cond.lower()} · {temp}{where}",
                  say=f"{cond}{where}, {temp.replace('°C', ' degrees')}, feels like {feels.replace('°C', ' degrees')}.")


# ====================================================================== calculator
_UNITS = {w: i for i, w in enumerate("zero one two three four five six seven eight nine ten eleven twelve "
                                     "thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split())}
_TENS = {w: 10 * (i + 2) for i, w in enumerate("twenty thirty forty fifty sixty seventy eighty ninety".split())}
_SCALES = {"hundred": 100, "thousand": 1000, "lakh": 100000, "lakhs": 100000, "million": 10 ** 6,
           "crore": 10 ** 7, "crores": 10 ** 7, "billion": 10 ** 9}
_OPS = [("multiplied by", "*"), ("divided by", "/"), ("to the power of", "**"), ("percent of", "/100*"),
        ("square root of", "sqrt "), ("times", "*"), ("into", "*"), ("x", "*"), ("over", "/"),
        ("by", "/"), ("plus", "+"), ("add", "+"), ("minus", "-"), ("less", "-"),
        ("squared", "**2"), ("cubed", "**3"), ("percent", "/100"), ("power", "**")]


def _words_to_expr(text: str) -> str:
    text = " " + text.lower().replace("-", " ").replace(",", " ") + " "
    for w, op in _OPS:
        text = re.sub(rf"(?<= ){w}(?= )", f" {op} ", text)
    out, num, cur, dec = [], None, 0, None
    last_digit = False      # "two zero zero zero" (how 2000 arrives) -> 2000

    def flush():
        nonlocal num, cur, dec
        if num is not None or cur:
            v = (num or 0) + cur
            out.append(f"{v}{'.' + dec if dec else ''}")
        num, cur, dec = None, 0, None

    for tok in text.split():
        was_digit, last_digit = last_digit, False
        if tok in _UNITS and was_digit:
            last_digit = True
        if re.fullmatch(r"\d+(\.\d+)?", tok):
            flush(); out.append(tok)
        elif tok in _UNITS or tok in _TENS:
            v = _UNITS.get(tok, _TENS.get(tok))
            if dec is not None:
                dec += str(v)
            elif last_digit and v < 10 and num is None:
                cur = cur * 10 + v
            else:
                cur += v
            last_digit = v < 10 and dec is None
            continue
        elif tok in _SCALES:
            if tok == "hundred":
                cur = max(cur, 1) * 100
            else:
                num = (num or 0) + max(cur, 1) * _SCALES[tok]
                cur = 0
        elif tok == "point":
            dec = ""
        elif tok in ("a", "an", "the", "is", "what", "of", "equals", "equal", "to", "and"):
            continue
        else:
            flush(); out.append(tok)
    flush()
    return " ".join(out)


_BIN = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv,
        ast.Pow: operator.pow, ast.Mod: operator.mod}


def _eval(node):
    if isinstance(node, ast.Expression):
        return _eval(node.body)
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
        return node.value
    if isinstance(node, ast.BinOp) and type(node.op) in _BIN:
        a, b = _eval(node.left), _eval(node.right)
        if isinstance(node.op, ast.Pow) and abs(b) > 100:
            raise ValueError("too big")
        return _BIN[type(node.op)](a, b)
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
        v = _eval(node.operand)
        return -v if isinstance(node.op, ast.USub) else v
    if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "sqrt" and len(node.args) == 1:
        return math.sqrt(_eval(node.args[0]))
    raise ValueError("not arithmetic")


def calculate(text: str) -> float:
    expr = _words_to_expr(text)
    expr = re.sub(r"sqrt\s+([\d.]+)", r"sqrt(\1)", expr)
    return _eval(ast.parse(expr, mode="eval"))


MATH_WORDS = re.compile(r"\b(plus|minus|times|into|x|over|by|multiplied|divided|percent|squared|cubed|"
                        r"square root|power|add|less)\b")


@cmd("calc", "(calculate|compute) {text}", "how much is {text}", "what is {text}",
     group="info", help="calculate 25 times 4 · how much is 15 percent of 2000 · what is 12 into 8")
def calc(ctx, text):
    from .commands_life import UNITS, convert_cmd
    if any(re.search(rf"\b{u}s?\b", text) for u in UNITS):
        return convert_cmd(ctx, text)
    if not MATH_WORDS.search(text):
        raise Fail("Sorry, I didn't catch that")
    try:
        v = calculate(text)
    except (ValueError, SyntaxError, ZeroDivisionError, TypeError, OverflowError):
        raise Fail("I couldn't work that out")
    s = f"{v:,.4f}".rstrip("0").rstrip(".") if isinstance(v, float) and not v.is_integer() else f"{int(v):,}"
    return Result(show=f"= {s}", say=s.replace(",", "") + ".")
