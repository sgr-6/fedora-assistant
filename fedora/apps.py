"""Installed applications (.desktop files) and the names you can call them by."""
from __future__ import annotations

import configparser
import os
import re
import shlex
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class App:
    id: str                 # desktop file id, e.g. org.gnome.Nautilus.desktop
    name: str               # display name
    path: str
    exec: str = ""
    wm_class: str = ""
    names: set = field(default_factory=set)   # spoken names (written form)

    @property
    def base(self) -> str:
        return self.id.removesuffix(".desktop")

    def window_keys(self) -> set[str]:
        """Lower-case strings a window class / app id of this app may equal."""
        keys = {self.base.lower(), self.base.split(".")[-1].lower()}
        if self.wm_class:
            keys.add(self.wm_class.lower())
        if self.exec:
            try:
                prog = os.path.basename(shlex.split(self.exec)[0])
                if prog not in ("env", "flatpak", "sh", "bash"):
                    keys.add(prog.lower())
            except ValueError:
                pass
        return keys


def _data_dirs() -> list[Path]:
    home = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local/share"))
    dirs = [home] + [Path(d) for d in os.environ.get(
        "XDG_DATA_DIRS", "/usr/local/share:/usr/share").split(":") if d]
    extra = [home / "flatpak/exports/share", Path("/var/lib/flatpak/exports/share")]
    out = []
    for d in dirs + extra:
        if d not in out:
            out.append(d)
    return out


def _clean_name(name: str) -> str:
    name = re.sub(r"\(.*?\)", " ", name)
    name = name.replace("&", " and ").replace("+", " plus ")
    name = re.sub(r"[^A-Za-z0-9' ]+", " ", name)
    return re.sub(r"\s+", " ", name).strip().lower()


def scan(desktop: str | None = None) -> dict[str, App]:
    """All visible applications, keyed by desktop id (first one found wins)."""
    desktop = (desktop or os.environ.get("XDG_CURRENT_DESKTOP", "")).lower()
    apps: dict[str, App] = {}
    hidden: set[str] = set()
    for d in _data_dirs():
        root = d / "applications"
        if not root.is_dir():
            continue
        for p in sorted(root.rglob("*.desktop")):
            app_id = str(p.relative_to(root)).replace("/", "-")
            if app_id in apps or app_id in hidden:
                continue
            cp = configparser.RawConfigParser(strict=False, interpolation=None)
            cp.optionxform = str
            try:
                cp.read(p, encoding="utf-8")
                e = cp["Desktop Entry"]
            except Exception:
                continue
            if (e.get("Type") != "Application" or e.get("NoDisplay") == "true"
                    or e.get("Hidden") == "true"):
                hidden.add(app_id)  # a user override hides the system file too
                continue
            only = [x.lower() for x in e.get("OnlyShowIn", "").split(";") if x]
            if only and not any(o in desktop for o in only):
                continue
            name = e.get("Name", app_id)
            app = App(app_id, name, str(p), e.get("Exec", ""), e.get("StartupWMClass", ""))
            clean = _clean_name(name)
            if clean:
                app.names.add(clean)
                # "Google Chrome" -> also "chrome"; "GNOME Text Editor" -> "text editor"
                words = clean.split()
                if len(words) > 1 and words[0] in ("google", "gnome", "mozilla", "visual", "libreoffice"):
                    app.names.add(" ".join(words[1:]))
                if clean.endswith(" web browser") and len(words) > 2:
                    app.names.add(words[0])
            tail = app.base.split(".")[-1]
            if tail.isalpha() and len(tail) > 2:
                app.names.add(tail.lower())
            apps[app_id] = app
    return apps


def name_table(apps: dict[str, App], aliases: dict[str, str]) -> dict[str, str]:
    """Spoken (written) name -> desktop id. Aliases win over names."""
    table: dict[str, str] = {}
    clash: set[str] = set()
    for a in apps.values():
        for n in a.names:
            if n in table and table[n] != a.id:
                clash.add(n)
            table.setdefault(n, a.id)
    for n in clash:
        # Ambiguous short names (e.g. two "settings") resolve to the app whose
        # full name is exactly that, else are dropped.
        exact = sorted((a.id for a in apps.values() if _clean_name(a.name) == n),
                       key=lambda i: re.match(r"(brave|chrome|chromium|msedge)-[a-z]{32}", i) is not None)
        if exact:
            table[n] = exact[0]
        else:
            del table[n]
    for spoken, target in aliases.items():
        target_id = target if target.endswith(".desktop") else target + ".desktop"
        if target_id in apps:
            table[spoken.lower()] = target_id
    return table
