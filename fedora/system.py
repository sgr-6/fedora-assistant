"""Desktop-independent system actions. Nothing here uses sudo."""
from __future__ import annotations

import datetime as dt
import glob
import os
import re
import shutil
import subprocess
import threading

from jeepney import DBusAddress, MessageType, new_method_call
from jeepney.io.blocking import open_dbus_connection


def run(cmd: list[str], timeout: float = 6.0, env: dict | None = None) -> tuple[int, str]:
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout,
                           env={**os.environ, **(env or {})})
        return p.returncode, (p.stdout + p.stderr).strip()
    except FileNotFoundError:
        return 127, f"{cmd[0]} not installed"
    except subprocess.TimeoutExpired:
        return 124, f"{cmd[0]} timed out"


def spawn(cmd: list[str]) -> None:
    """Start something that outlives us, in its own systemd scope."""
    subprocess.Popen(["systemd-run", "--user", "--scope", "--collect", "--quiet", *cmd],
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL, start_new_session=True)


# ------------------------------------------------------------------ D-Bus
class Bus:
    """Small thread-safe wrapper around one jeepney connection."""

    def __init__(self, bus: str):
        self.bus = bus
        self._conn = None
        self._lock = threading.Lock()

    def call(self, dest: str, path: str, iface: str, method: str,
             sig: str = "", args: tuple = (), timeout: float = 5.0):
        with self._lock:
            for attempt in (0, 1):
                try:
                    if self._conn is None:
                        self._conn = open_dbus_connection(bus=self.bus)
                    addr = DBusAddress(path, bus_name=dest, interface=iface)
                    msg = new_method_call(addr, method, sig or None, args)
                    reply = self._conn.send_and_get_reply(msg, timeout=timeout)
                    if reply.header.message_type == MessageType.error:
                        raise RuntimeError(f"{method}: {reply.body[0] if reply.body else 'D-Bus error'}")
                    return reply.body
                except (OSError, ConnectionError):
                    self._conn = None
                    if attempt:
                        raise

    def get_prop(self, dest, path, iface, prop):
        return self.call(dest, path, "org.freedesktop.DBus.Properties", "Get",
                         "ss", (iface, prop))[0][1]

    def set_prop(self, dest, path, iface, prop, sig, value):
        self.call(dest, path, "org.freedesktop.DBus.Properties", "Set",
                  "ssv", (iface, prop, (sig, value)))

    def has_name(self, name: str) -> bool:
        try:
            return bool(self.call("org.freedesktop.DBus", "/org/freedesktop/DBus",
                                  "org.freedesktop.DBus", "NameHasOwner", "s", (name,))[0])
        except Exception:
            return False


SESSION = Bus("SESSION")
SYSTEM = Bus("SYSTEM")


# ------------------------------------------------------------------ audio
SINK = "@DEFAULT_AUDIO_SINK@"
SOURCE = "@DEFAULT_AUDIO_SOURCE@"


def volume(dev: str = SINK) -> tuple[int, bool]:
    _, out = run(["wpctl", "get-volume", dev])
    m = re.search(r"Volume:\s*([\d.]+)", out)
    return (round(float(m.group(1)) * 100) if m else 0), "MUTED" in out


def set_volume(pct: int, dev: str = SINK) -> int:
    pct = max(0, min(100, int(pct)))
    run(["wpctl", "set-volume", "-l", "1.0", dev, f"{pct / 100:.2f}"])
    if pct > 0:
        run(["wpctl", "set-mute", dev, "0"])
    return pct


def set_mute(on: bool | None, dev: str = SINK) -> bool:
    run(["wpctl", "set-mute", dev, "toggle" if on is None else ("1" if on else "0")])
    return volume(dev)[1]


# ------------------------------------------------------------------ brightness
def brightness() -> int:
    _, out = run(["brightnessctl", "-m", "-c", "backlight"])
    m = re.search(r",(\d+)%", out)
    return int(m.group(1)) if m else 0


def set_brightness(pct: int) -> int:
    pct = max(1, min(100, int(pct)))
    run(["brightnessctl", "-q", "-c", "backlight", "set", f"{pct}%"])
    return pct


# ------------------------------------------------------------------ media
def media(action: str) -> tuple[bool, str]:
    rc, out = run(["playerctl", action])
    return rc == 0, out


def now_playing() -> str | None:
    rc, out = run(["playerctl", "metadata", "--format", "{{status}}|{{artist}}|{{title}}"])
    if rc != 0 or not out or "|" not in out:
        return None
    status, artist, title = (out.splitlines()[0].split("|", 2) + ["", ""])[:3]
    if not title:
        return None
    what = f"{title} by {artist}" if artist else title
    return what if status == "Playing" else f"{what}, paused"


# ------------------------------------------------------------------ network
def wifi(on: bool | None) -> bool:
    if on is not None:
        run(["nmcli", "radio", "wifi", "on" if on else "off"])
    _, out = run(["nmcli", "radio", "wifi"])
    return out.strip() == "enabled"


def saved_wifi() -> list[str]:
    _, out = run(["nmcli", "-t", "-f", "NAME,TYPE", "connection", "show"])
    names = []
    for line in out.splitlines():
        name, _, typ = line.rpartition(":")
        if typ == "802-11-wireless":
            names.append(name.replace("\\:", ":"))
    return names


def wifi_connect(name: str) -> tuple[bool, str]:
    rc, out = run(["nmcli", "connection", "up", "id", name], timeout=30)
    return rc == 0, out


def wifi_disconnect() -> bool:
    _, out = run(["nmcli", "-t", "-f", "DEVICE,TYPE,STATE", "device"])
    for line in out.splitlines():
        dev, typ, state = (line.split(":") + ["", ""])[:3]
        if typ == "wifi" and state == "connected":
            return run(["nmcli", "device", "disconnect", dev])[0] == 0
    return False


def network_name() -> str | None:
    _, out = run(["nmcli", "-t", "-f", "NAME,TYPE", "connection", "show", "--active"])
    for line in out.splitlines():
        name, _, typ = line.rpartition(":")
        if typ in ("802-11-wireless", "802-3-ethernet"):
            return name.replace("\\:", ":")
    return None


def bt_devices() -> dict[str, str]:
    """Paired Bluetooth devices: name -> MAC."""
    _, out = run(["bluetoothctl", "devices", "Paired"])
    devs = {}
    for line in out.splitlines():
        m = re.match(r"Device ([0-9A-F:]{17}) (.+)", line.strip())
        if m:
            devs[m.group(2).strip()] = m.group(1)
    return devs


def bt_power(on: bool) -> bool:
    if on:
        run(["rfkill", "unblock", "bluetooth"])
    rc, _ = run(["bluetoothctl", "power", "on" if on else "off"])
    return rc == 0


def bt_powered() -> bool:
    _, out = run(["bluetoothctl", "show"])
    return "Powered: yes" in out


def bt_connect(mac: str, on: bool = True) -> tuple[bool, str]:
    if on and not bt_powered():
        bt_power(True)
    rc, out = run(["bluetoothctl", "connect" if on else "disconnect", mac], timeout=20)
    return rc == 0 and ("successful" in out.lower() or not on), out


def bt_connected() -> list[str]:
    _, out = run(["bluetoothctl", "devices", "Connected"])
    return [l.split(" ", 2)[2] for l in out.splitlines() if l.startswith("Device ")]


# ------------------------------------------------------------------ fan
def fan(mode: str) -> tuple[bool, str]:
    rc, out = run(["fan-guard", "--set", mode])
    return rc == 0, out


def fan_status() -> str:
    _, out = run(["fan-guard", "--status"])
    first = out.splitlines()[0] if out else ""
    m = re.search(r"mode:\s*(\w+)", first)
    rpm = re.search(r"fan1:\s*(\d+)\s*RPM", out)
    mode = m.group(1) if m else "unknown"
    speed = f", {rpm.group(1)} RPM" if rpm else ""
    return f"Fan mode {mode}{speed}"


# ------------------------------------------------------------------ power info
def battery() -> tuple[int | None, str, bool]:
    bats = sorted(glob.glob("/sys/class/power_supply/BAT*"))
    if not bats:
        return None, "", True
    read = lambda p: open(p).read().strip()
    pct = int(read(f"{bats[0]}/capacity"))
    status = read(f"{bats[0]}/status")
    return pct, status, on_ac()


def on_ac() -> bool:
    for p in glob.glob("/sys/class/power_supply/*/online"):
        try:
            if open(p).read().strip() == "1" and "BAT" not in p:
                return True
        except OSError:
            pass
    return False


def cpu_temp() -> int | None:
    for z in glob.glob("/sys/class/thermal/thermal_zone*"):
        try:
            if open(f"{z}/type").read().strip() == "x86_pkg_temp":
                return round(int(open(f"{z}/temp").read()) / 1000)
        except OSError:
            pass
    return None


def disk_free() -> str:
    u = shutil.disk_usage(os.path.expanduser("~"))
    return f"{u.free / 1e9:.0f} gigabytes free of {u.total / 1e9:.0f}"


def time_text() -> str:
    return dt.datetime.now().strftime("%-I:%M %p").replace("AM", "a m").replace("PM", "p m")


def date_text() -> str:
    return dt.datetime.now().strftime("%A, %-d %B")


# ------------------------------------------------------------------ session
def systemctl_power(action: str) -> bool:
    # logind/polkit allow the active local user; never sudo.
    return run(["systemctl", action], timeout=10)[0] == 0


def gsettings_get(schema: str, key: str) -> str:
    return run(["gsettings", "get", schema, key])[1]


def gsettings_set(schema: str, key: str, value: str) -> bool:
    return run(["gsettings", "set", schema, key, value])[0] == 0
