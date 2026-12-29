"""Desktop-specific actions: GNOME (through the fedora-voice extension) and
Hyprland 0.57 with a Lua config (through `hyprctl dispatch <lua>`)."""
from __future__ import annotations

import glob
import json
import os
import subprocess
import time
from pathlib import Path

from . import system as sy
from .system import SESSION, SYSTEM, run, spawn

HYPR_SCRIPTS = Path.home() / ".config/hypr/scripts"
# Keys the GNOME extension knows only from version 2.
NEW_KEYS = {"page_up", "page_down", "insert", *(f"f{i}" for i in range(1, 13))}
GNOME_PANELS = {"wifi": "wifi", "network": "network", "bluetooth": "bluetooth", "sound": "sound",
                "display": "display", "power": "power", "wallpaper": "background",
                "notifications": "notifications", "keyboard": "keyboard", "mouse": "mouse",
                "privacy": "privacy", "apps": "applications", "system": "system",
                "multitasking": "multitasking", "accessibility": "universal-access",
                "printers": "printers", "online accounts": "online-accounts", "sharing": "sharing",
                "color": "color", "date and time": "system", "users": "system", "about": "system"}
HYPR_PANELS = {"wifi": "nm-connection-editor", "network": "nm-connection-editor",
               "sound": "pavucontrol", "display": "nwg-displays",
               "bluetooth": "kitty -e bluetoothctl"}
HYPR_USER_SCRIPTS = Path.home() / ".config/hypr/UserScripts"


class Unsupported(Exception):
    """This desktop cannot do that (the message is said to the user)."""


class Desktop:
    name = "unknown"

    def __init__(self):
        self._awake: subprocess.Popen | None = None

    # Every desktop: defaults built on desktop-independent tools.
    def available(self) -> bool:
        return True

    def osd(self, kind: str, level: float, label: str = ""):
        pass

    def get_brightness(self) -> int:
        return sy.brightness()

    def set_brightness(self, pct: int) -> int:
        pct = sy.set_brightness(pct)
        self.osd("brightness", pct / 100)
        return pct

    def dark_mode(self, on: bool):
        sy.gsettings_set("org.gnome.desktop.interface", "color-scheme",
                         "'prefer-dark'" if on else "'default'")

    def suspend(self):
        sy.systemctl_power("suspend")

    def reboot(self):
        sy.systemctl_power("reboot")

    def poweroff(self):
        sy.systemctl_power("poweroff")

    def keep_awake(self, on: bool):
        if on and not (self._awake and self._awake.poll() is None):
            self._awake = subprocess.Popen(
                ["systemd-inhibit", "--what=idle:sleep", "--who=Fedora voice assistant",
                 "--why=Asked to keep awake", "sleep", "infinity"],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        elif not on and self._awake:
            self._awake.terminate()
            self._awake = None

    def type_text(self, text: str):
        raise Unsupported("Typing is not available here")

    def keys(self, combo: str):
        raise Unsupported("Key presses are not available here")

    def screen_off(self):
        raise Unsupported("Turning the screen off is not available here")

    def settings_panel(self, panel: str):
        raise Unsupported("Settings pages are not available here")


# ====================================================================== GNOME
class Gnome(Desktop):
    name = "gnome"
    DEST = "org.sagar.FedoraVoice"
    PATH = "/org/sagar/FedoraVoice"

    def available(self) -> bool:
        return SESSION.has_name("org.gnome.Shell")

    def ext_ready(self) -> bool:
        return SESSION.has_name(self.DEST)

    def _ext(self, method, sig="", args=(), timeout=5.0):
        if not self.ext_ready():
            raise Unsupported("The Fedora Voice GNOME extension is not running. Log out and in once")
        return SESSION.call(self.DEST, self.PATH, self.DEST, method, sig, args, timeout)

    # ---- apps and windows
    def windows(self) -> list[dict]:
        return json.loads(self._ext("Windows")[0])

    def app_running(self, app_id: str) -> bool:
        return int(self._ext("App", "ss", ("running", app_id))[0]) > 0

    def launch(self, app_id: str):
        if self.ext_ready() and self._ext("App", "ss", ("launch", app_id))[0] == "ok":
            return
        spawn(["gtk-launch", app_id])

    def focus_app(self, app_id: str) -> bool:
        return self._ext("App", "ss", ("focus", app_id))[0] == "ok"

    def close_app(self, app_id: str) -> bool:
        return self._ext("App", "ss", ("close", app_id))[0] == "ok"

    def window(self, action: str, target: str = "", arg: str = "") -> dict | None:
        out = self._ext("Window", "sss", (action, target, arg))[0]
        if out == "none":
            return None
        if out == "unknown":
            if self.ext_version() < 2:
                raise Unsupported("That works after you log out and back in once")
            raise Unsupported(f"GNOME cannot {action} windows")
        return json.loads(out)

    def window_target(self, w: dict | None) -> str:
        return f"id:{w['id']}" if w else ""

    def float(self, mode: str, target=""):
        raise Unsupported("GNOME has no floating or tiling mode")

    # ---- workspaces
    def workspace(self, action: str, n: int = 0) -> int | None:
        out = self._ext("Workspace", "si", (action, n))[0]
        return None if out == "none" else int(out)

    def overview(self, action="toggle"):
        self._ext("Overview", "s", (action,))

    # ---- feedback
    def osd(self, kind: str, level: float, label: str = ""):
        icons = {
            "volume": "audio-volume-high-symbolic" if level > 0.66 else
                      "audio-volume-medium-symbolic" if level > 0.33 else
                      "audio-volume-low-symbolic" if level > 0 else "audio-volume-muted-symbolic",
            "muted": "audio-volume-muted-symbolic",
            "mic": "audio-input-microphone-symbolic",
            "mic-muted": "microphone-disabled-symbolic",
            "brightness": "display-brightness-symbolic",
        }
        if self.ext_ready():
            try:
                self._ext("Osd", "ssd", (icons.get(kind, kind), label, float(level)))
            except Exception:
                pass

    def indicator(self, state: str, text: str = "", level: float = 0.0):
        if self.ext_ready():
            try:
                self._ext("Indicator", "ssd", (state, text, float(level)), timeout=1.0)
            except Exception:
                pass

    def help(self, title: str, text: str):
        self._ext("Help", "ss", (title, text))

    def set_mode_icon(self, mode: str):
        if self.ext_ready():
            try:
                self._ext("SetMode", "s", (mode,), timeout=1.0)
            except Exception:
                pass

    # ---- brightness through GNOME, so its slider stays in step
    def get_brightness(self) -> int:
        if self.ext_ready():
            v = self._ext("Brightness", "d", (-1.0,))[0]
            if v >= 0:
                return round(v * 100)
        return sy.brightness()

    def set_brightness(self, pct: int) -> int:
        pct = max(1, min(100, int(pct)))
        if self.ext_ready():
            v = self._ext("Brightness", "d", (pct / 100,))[0]
            if v >= 0:
                self.osd("brightness", pct / 100)
                return pct
        return super().set_brightness(pct)

    # ---- screenshots, typing
    def screenshot(self, mode: str) -> str:
        return self._ext("Screenshot", "s", (mode,), timeout=15)[0]

    def type_text(self, text: str):
        self._ext("Type", "s", (text,), timeout=30)

    def ext_version(self) -> int:
        try:
            return int(SESSION.get_prop(self.DEST, self.PATH, self.DEST, "Version"))
        except Exception:
            return 0

    def keys(self, combo: str):
        key = combo.lower().split("+")[-1]
        if key in NEW_KEYS and self.ext_version() < 2:
            raise Unsupported("That key works after you log out and back in once")
        self._ext("Keys", "s", (combo,))

    def screen_off(self):
        """Blank the screen (no lock); it comes back at the next key press or
        mouse move."""
        dc = ("org.gnome.Mutter.DisplayConfig", "/org/gnome/Mutter/DisplayConfig",
              "org.gnome.Mutter.DisplayConfig")
        idle = ("org.gnome.Mutter.IdleMonitor", "/org/gnome/Mutter/IdleMonitor/Core",
                "org.gnome.Mutter.IdleMonitor")

        def idletime():
            return SESSION.call(*idle, "GetIdletime")[0]

        def watch():
            time.sleep(1.0)
            SESSION.set_prop(*dc, "PowerSaveMode", "i", 1)
            prev = idletime()
            end = time.time() + 6 * 3600
            while time.time() < end:
                time.sleep(0.25)
                try:
                    t = idletime()
                except Exception:
                    break
                if t < prev:          # someone touched the keyboard or mouse
                    break
                prev = t
            try:
                SESSION.set_prop(*dc, "PowerSaveMode", "i", 0)
            except Exception:
                pass

        import threading
        threading.Thread(target=watch, daemon=True).start()

    def settings_panel(self, panel: str):
        spawn(["gnome-control-center", GNOME_PANELS.get(panel, panel)])

    # ---- settings
    def night_light(self, on: bool):
        sy.gsettings_set("org.gnome.settings-daemon.plugins.color", "night-light-enabled",
                         "true" if on else "false")

    def dnd(self, on: bool):
        sy.gsettings_set("org.gnome.desktop.notifications", "show-banners",
                         "false" if on else "true")

    def airplane(self, on: bool):
        SESSION.set_prop("org.gnome.SettingsDaemon.Rfkill", "/org/gnome/SettingsDaemon/Rfkill",
                         "org.gnome.SettingsDaemon.Rfkill", "AirplaneMode", "b", on)

    def bluetooth(self, on: bool):
        try:
            SESSION.set_prop("org.gnome.SettingsDaemon.Rfkill", "/org/gnome/SettingsDaemon/Rfkill",
                             "org.gnome.SettingsDaemon.Rfkill", "BluetoothAirplaneMode", "b", not on)
        except Exception:
            pass
        if on:
            for _ in range(10):  # the adapter takes a moment to come back
                if sy.bt_power(True):
                    break
                time.sleep(0.3)
        else:
            sy.bt_power(False)

    # ---- session
    def lock(self):
        run(["loginctl", "lock-session"])

    def logout(self):
        run(["gnome-session-quit", "--logout", "--no-prompt"])


# ====================================================================== Hyprland
def _lua_str(s: str) -> str:
    return "[==[" + s.replace("]==]", "") + "]==]"


class Hyprland(Desktop):
    name = "hyprland"

    def __init__(self):
        super().__init__()
        self.env: dict = {}

    def available(self) -> bool:
        rt = os.environ.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")
        socks = sorted(glob.glob(f"{rt}/hypr/*/.socket.sock"), key=os.path.getmtime, reverse=True)
        for s in socks:
            sig = s.split("/")[-2]
            rc, _ = run(["hyprctl", "-j", "version"], timeout=2,
                        env={"HYPRLAND_INSTANCE_SIGNATURE": sig})
            if rc == 0:
                self.env = {"HYPRLAND_INSTANCE_SIGNATURE": sig}
                try:
                    inst = json.loads(run(["hyprctl", "-j", "instances"], timeout=2)[1])
                    wl = next((i["wl_socket"] for i in inst if i.get("instance") == sig), None)
                    if wl:
                        self.env["WAYLAND_DISPLAY"] = wl
                except (ValueError, KeyError, TypeError):
                    pass
                return True
        return False

    def _ctl(self, *args, timeout=5.0) -> str:
        rc, out = run(["hyprctl", *args], timeout=timeout, env=self.env)
        return out

    def _j(self, what: str):
        try:
            return json.loads(self._ctl("-j", what))
        except json.JSONDecodeError:
            return None

    def dispatch(self, lua: str) -> str:
        out = self._ctl("dispatch", lua)
        if out and out.strip() not in ("ok", ""):
            raise RuntimeError(f"hyprctl: {out.strip()[:200]}")
        return out

    def _script(self, path: Path, *args):
        return run([str(path), *args], timeout=15, env=self.env)

    # ---- apps and windows
    def windows(self) -> list[dict]:
        clients = self._j("clients") or []
        active = (self._j("activewindow") or {}).get("address")
        out = []
        for c in sorted(clients, key=lambda c: c.get("focusHistoryID", 99)):
            ws = c.get("workspace", {})
            out.append({
                "id": c["address"], "app": c.get("class", ""), "name": c.get("class", ""),
                "title": c.get("title", ""), "workspace": ws.get("id", -1),
                "workspace_name": ws.get("name", ""),
                "focused": c["address"] == active, "minimized": ws.get("name", "").startswith("special:"),
                # Hyprland: fullscreen 1 = maximized, 2 = real fullscreen.
                "fullscreen": c.get("fullscreen", 0) == 2, "maximized": c.get("fullscreen", 0) == 1,
                "floating": c.get("floating", False), "pinned": c.get("pinned", False),
            })
        return out

    def _windows_of(self, keys: set[str]) -> list[dict]:
        return [w for w in self.windows() if w["app"].lower() in keys
                or w["app"].lower().split(".")[-1] in keys]

    def launch(self, app_id: str):
        self.dispatch(f"hl.dsp.exec_cmd({_lua_str('gtk-launch ' + app_id.removesuffix('.desktop'))})")

    def focus_window(self, addr: str):
        self.dispatch(f'hl.dsp.focus({{ window = "address:{addr}" }})')

    def window(self, action: str, target: str = "", arg: str = "") -> dict | None:
        wins = self.windows()
        if target:
            w = next((x for x in wins if x["id"] == target), None)
        else:
            w = next((x for x in wins if x["focused"]), None)
        if not w:
            return None
        addr = w["id"]
        win = f'window = "address:{addr}"'
        if action == "close":
            self.dispatch(f"hl.dsp.window.close({{ {win} }})")
        elif action == "move-workspace":
            self.dispatch(f"hl.dsp.window.move({{ workspace = {int(arg) + 1}, follow = false, {win} }})")
        elif action == "minimize":
            self.dispatch(f'hl.dsp.window.move({{ workspace = "special:minimized", follow = false, {win} }})')
        elif action in ("restore", "focus"):
            if w["minimized"]:
                cur = (self._j("activeworkspace") or {}).get("id", 1)
                self.dispatch(f"hl.dsp.window.move({{ workspace = {cur}, follow = true, {win} }})")
            self.focus_window(addr)
            if action == "restore":
                self._unfull(w)
        else:
            if not w["focused"]:
                self.focus_window(addr)
            if action == "fullscreen":
                want = {"on": True, "off": False}.get(arg, not w["fullscreen"])
                if want != w["fullscreen"]:
                    if w.get("maximized"):
                        self._unfull(w)
                    self.dispatch('hl.dsp.window.fullscreen({ mode = "fullscreen" })')
            elif action == "maximize":
                if not w.get("maximized"):
                    if w["fullscreen"]:
                        self._unfull(w)
                    self.dispatch('hl.dsp.window.fullscreen({ mode = "maximized" })')
            elif action == "center":
                self._unfull(w)
                if not w.get("floating"):
                    self.dispatch('hl.dsp.window.float({ action = "enable" })')
                self.dispatch("hl.dsp.window.center()")
            elif action == "snap":
                self._unfull(w)
                self.dispatch(f'hl.dsp.window.move({{ direction = "{arg}" }})')
            elif action == "focus-direction":
                self.dispatch(f'hl.dsp.focus({{ direction = "{arg}" }})')
            elif action == "cycle":
                self.dispatch("hl.dsp.window.cycle_next()" if arg != "previous"
                              else "hl.dsp.window.cycle_next({ next = false })")
            elif action == "above":
                # Hyprland pins floating windows (shown on every workspace, on top).
                want = {"on": True, "off": False}.get(arg, not w.get("pinned"))
                if want != w.get("pinned"):
                    if want and not w.get("floating"):
                        self.dispatch('hl.dsp.window.float({ action = "enable" })')
                    self.dispatch("hl.dsp.window.pin()")
                    if not want and w.get("floating"):
                        self.dispatch('hl.dsp.window.float({ action = "disable" })')
            elif action == "monitor":
                if len(self._j("monitors") or []) < 2:
                    return None
                self.dispatch('hl.dsp.window.move({ monitor = "%s" })' % ("-1" if arg == "previous" else "+1"))
            elif action == "unminimize":
                pass
            else:
                raise Unsupported(f"Cannot {action} windows")
        time.sleep(0.05)
        new = [x for x in self.windows() if x["focused"]]
        return new[0] if new else w

    def _unfull(self, w: dict):
        """Leave maximized/fullscreen (each mode toggles itself off)."""
        if w.get("maximized"):
            self.dispatch('hl.dsp.window.fullscreen({ mode = "maximized" })')
        elif w.get("fullscreen"):
            self.dispatch('hl.dsp.window.fullscreen({ mode = "fullscreen" })')

    def window_target(self, w: dict | None) -> str:
        return w["id"] if w else ""

    def float(self, mode: str, target=""):
        w = self.window("focus", target) if target else None
        self.dispatch(f'hl.dsp.window.float({{ action = "{mode}" }})')

    def app_running(self, app_id: str, keys: set[str] | None = None) -> bool:
        return bool(self._windows_of(keys or {app_id.removesuffix(".desktop").lower()}))

    def focus_app(self, app_id: str, keys: set[str] | None = None) -> bool:
        wins = self._windows_of(keys or {app_id.removesuffix(".desktop").lower()})
        if not wins:
            return False
        self.window("focus", wins[0]["id"])
        return True

    def close_app(self, app_id: str, keys: set[str] | None = None) -> bool:
        wins = self._windows_of(keys or {app_id.removesuffix(".desktop").lower()})
        for w in wins:
            self.dispatch(f'hl.dsp.window.close({{ window = "address:{w["id"]}" }})')
        return bool(wins)

    # ---- workspaces (Hyprland ids start at 1; we speak 0-based indexes)
    def workspace(self, action: str, n: int = 0) -> int | None:
        if action == "goto":
            self.dispatch(f"hl.dsp.focus({{ workspace = {n + 1} }})")
        elif action == "next":
            self.dispatch('hl.dsp.focus({ workspace = "+1" })')
        elif action == "previous":
            cur = (self._j("activeworkspace") or {}).get("id", 1)
            if cur <= 1:
                return None
            self.dispatch('hl.dsp.focus({ workspace = "-1" })')
        cur = (self._j("activeworkspace") or {}).get("id", 1)
        return cur - 1

    def overview(self, action="toggle"):
        # The Quickshell overview has open/close, so "hide" never opens it.
        call = {"show": "open", "hide": "close"}.get(action, "toggle")
        if action == "hide":
            run(["pkill", "-x", "rofi"], timeout=2)          # the app list ("show apps")
        rc, _ = run(["qs", "ipc", "-c", "overview", "call", "overview", call], timeout=3, env=self.env)
        if rc != 0 and action != "hide":
            self._script(HYPR_SCRIPTS / "OverviewToggle.sh")

    # ---- feedback (the Quickshell box is driven by the daemon's state file)
    def osd(self, kind: str, level: float, label: str = ""):
        pass

    def indicator(self, state: str, text: str = "", level: float = 0.0):
        from . import hypr_indicator
        hypr_indicator.update(state, text, level, self.env)

    def help(self, title: str, text: str):
        from . import hypr_indicator
        hypr_indicator.help(title, text, self.env)

    def set_mode_icon(self, mode: str):
        from . import hypr_indicator
        hypr_indicator.set_mode(mode)

    # ---- screenshots, typing
    def screenshot(self, mode: str) -> str:
        flag = {"full": "--now", "area": "--area", "window": "--active"}[mode]
        spawn([str(HYPR_SCRIPTS / "ScreenShot.sh"), flag])
        return ""

    def type_text(self, text: str):
        if run(["which", "wtype"])[0] != 0:
            raise Unsupported("Typing needs wtype. Run: sudo dnf install wtype")
        run(["wtype", "--", text], timeout=30, env=self.env)

    def keys(self, combo: str):
        if run(["which", "wtype"])[0] != 0:
            raise Unsupported("Key presses need wtype. Run: sudo dnf install wtype")
        parts = combo.lower().split("+")
        key = parts.pop()
        names = {"enter": "Return", "return": "Return", "tab": "Tab", "backspace": "BackSpace",
                 "escape": "Escape", "delete": "Delete", "space": "space", "page_up": "Page_Up",
                 "page_down": "Page_Down", "insert": "Insert", "up": "Up", "down": "Down",
                 "left": "Left", "right": "Right", "home": "Home", "end": "End",
                 **{f"f{i}": f"F{i}" for i in range(1, 13)}}
        cmd = ["wtype"]
        for m in parts:
            cmd += ["-M", {"super": "logo"}.get(m, m)]
        cmd += ["-k", names.get(key, key)] if len(key) > 1 or key in names else [key]
        for m in reversed(parts):
            cmd += ["-m", {"super": "logo"}.get(m, m)]
        run(cmd, env=self.env)

    def screen_off(self):
        # Wake on the next key press or mouse move, like GNOME.
        run(["hyprctl", "eval", "hl.config({ misc = { key_press_enables_dpms = true, "
             "mouse_move_enables_dpms = true } })"], env=self.env)
        time.sleep(1.0)
        self.dispatch('hl.dsp.dpms({ action = "off" })')

    def settings_panel(self, panel: str):
        tool = HYPR_PANELS.get(panel)
        if not tool:
            raise Unsupported(f"No {panel} settings app on Hyprland")
        self.dispatch(f"hl.dsp.exec_cmd({_lua_str(tool)})")

    # ---- settings
    def set_brightness(self, pct: int) -> int:
        return sy.set_brightness(pct)

    def night_light(self, on: bool):
        self._script(HYPR_SCRIPTS / "Hyprsunset.sh", "on" if on else "off")

    def dnd(self, on: bool):
        run(["swaync-client", "-dn" if on else "-df"])

    def airplane(self, on: bool):
        run(["rfkill", "block" if on else "unblock", "all"])

    def bluetooth(self, on: bool):
        sy.bt_power(on)

    def keep_awake(self, on: bool):
        self._script(HYPR_SCRIPTS / "IdleInhibit.sh", "on" if on else "off")

    # ---- session
    def lock(self):
        spawn([str(HYPR_SCRIPTS / "LockScreen.sh")])

    def logout(self):
        spawn([str(HYPR_SCRIPTS / "Logout.sh")])


def detect() -> Desktop:
    h = Hyprland()
    if h.available():
        return h
    g = Gnome()
    if g.available():
        return g
    return Desktop()
