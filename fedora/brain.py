"""The "brain": a small offline language model (Qwen2.5 1.5B) that
turns any sentence the built-in phrasings don't know into phrasings they do.

    "it's way too loud in here"      -> ["volume down"]
    "do the same for chrome"          -> ["minimize chrome"]   (with context)
    "what's the capital of france"   -> reply: "Paris."

It never runs anything itself: its output goes through the normal command
parser, so it can only ask for things Fedora already knows how to do (power
commands still ask first). llama-server runs as a child process only while
the brain is on; turning it off frees its memory (about 1.5 GB).

It runs on the CPU and leaves the GPU asleep, unless brain_gpu in
config.toml says otherwise: "on" offloads the model to the GPU (an NVIDIA
card through a CUDA or Vulkan build of llama.cpp), "ac" does that only while
the laptop is plugged in. With no usable GPU it falls back to the CPU.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import socket
import subprocess
import threading
import time
import urllib.request
from pathlib import Path

from . import config

DEFAULT_MODEL = "qwen2.5-1.5b-instruct-q4_k_m.gguf"
STATE = config.STATE_DIR / "brain.json"
PORT = 8763

SLOT_WORDS = {
    "app": "<app>", "n": "<number>", "pct": "<number>", "delay": "<seconds>", "dur": "<time like 10 minutes>",
    "text": "<words>", "dir": "<left/right/up/down>", "fanmode": "<auto/quiet/full>",
    "network": "<wifi name>", "device": "<bluetooth device>", "site": "<website>", "routine": "<routine>",
    "keyname": "<key>", "folder": "<folder>", "panel": "<settings page>", "profile": "<power saver/balanced/performance>",
    "output": "<speaker or headphones>", "unit": "<unit>",
}

SYSTEM = """You are the language part of "Fedora", an offline voice assistant that controls a Linux laptop.
You get what the user said (from speech recognition, words may be slightly wrong) and some context.
Decide the type:
- "command": they want the laptop to do something. Write it as commands from the COMMAND LIST, filling <...> from their words, in order.
- "answer": a question no command answers (facts, meanings, advice). Answer in one short sentence.
- "ignore": talk not meant for the assistant, or unclear. Never guess.
Reply with JSON only: {"type": "...", "commands": [...], "answer": "..."}. Use [] and "" for the unused fields.
Commands must be written exactly like a line of the list with <...> replaced. Wishes count: too dark / can't see = brightness up, too bright = brightness down, can't hear / too quiet = volume up, too loud = volume down.
Never use power off, restart or log out unless they clearly ask for exactly that. Statements about their day are "ignore".
Context: "it", "that", "the same", "too", "no I meant ..." refer to the last command or the focused window.

COMMAND LIST:
{catalog}

EXAMPLES:
"it's way too loud" -> {"type": "command", "commands": ["volume down"], "answer": ""}
"I can't see a thing" -> {"type": "command", "commands": ["brightness up"], "answer": ""}
"make the screen a lot brighter" -> {"type": "command", "commands": ["brightness up", "brightness up"], "answer": ""}
"can i get some music going" -> {"type": "command", "commands": ["play"], "answer": ""}
"throw firefox onto the third desktop" -> {"type": "command", "commands": ["move firefox to workspace three"], "answer": ""}
"I'm done for today, shut it all down" -> {"type": "command", "commands": ["power off"], "answer": ""}
"get rid of this window" -> {"type": "command", "commands": ["close this window"], "answer": ""}
"do the same for chrome" (last command: minimize files) -> {"type": "command", "commands": ["minimize chrome"], "answer": ""}
"and brightness too" (last command: volume fifty) -> {"type": "command", "commands": ["brightness fifty"], "answer": ""}
"no I meant four" (last command: go to workspace two) -> {"type": "command", "commands": ["go to workspace four"], "answer": ""}
"what's the capital of france" -> {"type": "answer", "commands": [], "answer": "Paris."}
"who wrote hamlet" -> {"type": "answer", "commands": [], "answer": "William Shakespeare."}
"I'm heading to bed" -> {"type": "command", "commands": ["lock"], "answer": ""}
"is it going to rain in pune" -> {"type": "command", "commands": ["weather in pune"], "answer": ""}
"yeah so then he told me that" -> {"type": "ignore", "commands": [], "answer": ""}
"I'm going to grab some lunch" -> {"type": "ignore", "commands": [], "answer": ""}
"it was fine I guess" -> {"type": "ignore", "commands": [], "answer": ""}
"""

SCHEMA = {
    "type": "object",
    "properties": {
        "type": {"type": "string", "enum": ["command", "answer", "ignore"]},
        "commands": {"type": "array", "items": {"type": "string", "maxLength": 80}, "maxItems": 4},
        "answer": {"type": "string", "maxLength": 200},
    },
    "required": ["type", "commands", "answer"],
}


def canonical(template: str) -> str:
    """One plain phrase from a template: first choice of every (a|b), no
    optional [parts], slots as <placeholders>."""
    t = template
    for _ in range(10):
        t2 = re.sub(r"\[[^\[\]]*\]", "", t)
        t2 = re.sub(r"\(([^()|]*)(?:\|[^()]*)?\)", r"\1", t2)
        if t2 == t:
            break
        t = t2
    t = re.sub(r"\{(\w+)\}", lambda m: SLOT_WORDS.get(m.group(1), "<" + m.group(1) + ">"), t)
    return re.sub(r"\s+", " ", t).strip()


def build_catalog(commands) -> str:
    lines, seen = [], set()
    for c in commands:
        if c.name in ("routine", "alias"):
            continue
        phrases = [canonical(c.templates[0])] if c.templates else []
        for h in (c.help or "").split(" · "):
            h = h.strip()
            if h and "(" not in h and "…" not in h and "<" not in h and len(h) < 45:
                phrases.append(h)
        for p in phrases:
            if p and p not in seen:
                seen.add(p)
                lines.append(p)
    return "\n".join(lines)


GPU_MODES = ("off", "on", "ac")


def parse_devices(text: str) -> list[tuple[str, str]]:
    """Devices from `llama-server --list-devices`, e.g.
    "  Vulkan1: NVIDIA GeForce RTX 3050 Laptop GPU (4096 MiB, 3900 MiB free)"."""
    devs, seen = [], False
    for line in text.splitlines():
        if line.strip().lower().startswith("available devices"):
            seen = True
            continue
        m = re.match(r"^\s+([A-Za-z]+\d+):\s+(.+)$", line)
        if seen and m:
            devs.append((m.group(1), m.group(2).strip()))
    return devs


def pick_device(devs: list[tuple[str, str]]) -> tuple[str, str] | None:
    """Prefer the NVIDIA GPU (a hybrid laptop also lists its Intel iGPU)."""
    for d in devs:
        if "nvidia" in d[1].lower():
            return d
    return devs[0] if devs else None


class Brain:
    def __init__(self, log=print, model: str = "", server: str = "", threads: int = 0,
                 gpu: str = "off", gpu_layers: int = 99):
        # brain_model / brain_server in config.toml: full paths (they may be on
        # an external drive), or a file name in ~/.local/share/fedora-assistant/models/.
        m = Path(model or DEFAULT_MODEL).expanduser()
        self.model = m if m.is_absolute() else config.DATA_DIR / "models" / m
        self.server = Path(server).expanduser() if server else None
        self.threads = threads
        # brain_gpu: "off" keeps the model on the CPU and the GPU asleep;
        # "on" offloads it to the GPU (needs a CUDA or Vulkan build of
        # llama.cpp); "ac" uses the GPU only while the laptop is plugged in.
        self.gpu = gpu if gpu in GPU_MODES else "off"
        self.gpu_layers = max(1, int(gpu_layers or 99))
        self.device: tuple[str, str] | None = None   # the GPU in use, None = CPU
        self._devices: dict[str, list[tuple[str, str]]] = {}
        self._gpu_failed = False   # the GPU start crashed once: stay on the CPU
        self.log = log
        self.proc: subprocess.Popen | None = None
        self.lock = threading.Lock()
        self.catalog = ""
        self.ready = False
        self.enabled = self._load_state()

    # ---- on / off
    def server_path(self) -> str | None:
        if self.server:
            return str(self.server) if os.access(self.server, os.X_OK) else None
        return shutil.which("llama-server")

    def gpu_devices(self) -> list[tuple[str, str]]:
        """GPUs this llama.cpp build can use (cached per program)."""
        server = self.server_path()
        if not server:
            return []
        if server not in self._devices:
            try:
                r = subprocess.run([server, "--list-devices"], capture_output=True, text=True, timeout=30)
                self._devices[server] = parse_devices(r.stdout + r.stderr)
            except (OSError, subprocess.TimeoutExpired) as e:
                self.log(f"brain: could not list GPUs: {e!r}")
                self._devices[server] = []
        return self._devices[server]

    def wanted_device(self, on_ac: bool | None = None) -> tuple[str, str] | None:
        if self.gpu == "off" or self._gpu_failed:
            return None
        if self.gpu == "ac":
            if on_ac is None:
                from .system import on_ac as _on_ac
                on_ac = _on_ac()
            if not on_ac:
                return None
        dev = pick_device(self.gpu_devices())
        if dev is None:
            self.log("brain: no GPU in this llama.cpp build (CUDA or Vulkan needed); using the CPU")
        return dev

    def command(self, device: tuple[str, str] | None) -> tuple[list[str], dict]:
        env = dict(os.environ)
        # 4 threads measured as fast as 6 here, and leaves the rest free.
        threads = self.threads or max(2, min(4, (os.cpu_count() or 4) // 2))
        if device:
            offload = ["-ngl", str(self.gpu_layers), "--device", device[0]]
        else:
            # CPU only: never touch the NVIDIA GPU (or any GPU).
            env.update({"CUDA_VISIBLE_DEVICES": "", "GGML_VK_VISIBLE_DEVICES": "",
                        "HIP_VISIBLE_DEVICES": ""})
            offload = ["-ngl", "0", "--device", "none"]
        # Small context, one slot, little prompt cache: keeps memory near
        # the model's own size. --no-mmap reads the model into RAM once
        # (faster than paging it from an NTFS drive).
        cmd = [self.server_path(), "-m", str(self.model), "--host", "127.0.0.1", "--port", str(PORT),
               "-c", "3072", "-t", str(threads), "-tb", str(os.cpu_count() or threads),
               *offload, "-np", "1", "-cram", "256", "-b", "512", "-ub", "256",
               "--no-webui", "--log-disable"]
        return cmd, env

    def where(self) -> str:
        """Where the model runs, for status answers."""
        return f"the GPU ({self.device[1].split(' (')[0]})" if self.device else "the CPU"

    def power_changed(self, on_ac: bool):
        """brain_gpu = "ac": move the model between GPU and CPU on plug/unplug."""
        if self.gpu != "ac" or not self.proc or self.proc.poll() is not None:
            return
        if self.wanted_device(on_ac) != self.device:
            self.log(f"brain: {'on AC, moving to the GPU' if on_ac else 'on battery, moving to the CPU'}")
            self.stop()
            self.start(on_ac=on_ac)

    def _mount(self):
        """The model may live on a drive that is only mounted on demand
        (/run/media/<user>/<LABEL>/...): mount it by label, no password."""
        for p in (self.model, self.server):
            if not p or p.exists():
                continue
            parts = p.parts
            if len(parts) > 4 and parts[1:3] == ("run", "media"):
                dev = Path("/dev/disk/by-label") / parts[4]
                if dev.exists():
                    r = subprocess.run(["udisksctl", "mount", "-b", str(dev), "--no-user-interaction"],
                                       capture_output=True, text=True, timeout=20)
                    self.log(f"brain: mounting {parts[4]}: {(r.stdout or r.stderr).strip()[:120]}")

    def available(self) -> tuple[bool, str]:
        if not self.model.exists() or (self.server and not self.server.exists()):
            try:
                self._mount()
            except Exception as e:
                self.log(f"brain: mount failed: {e!r}")
        if not self.model.exists():
            return False, f"the language model isn't there ({self.model.parent})"
        if not self.server_path():
            return False, "the llama.cpp runner isn't there"
        return True, ""

    def _load_state(self) -> bool:
        try:
            return bool(json.loads(STATE.read_text())["on"])
        except (OSError, ValueError, KeyError):
            return True

    def set_enabled(self, on: bool):
        self.enabled = on
        STATE.parent.mkdir(parents=True, exist_ok=True)
        STATE.write_text(json.dumps({"on": on}))
        if on:
            self.start()
        else:
            self.stop()

    def ram_mb(self) -> int:
        if not self.proc or self.proc.poll() is not None:
            return 0
        try:
            for line in Path(f"/proc/{self.proc.pid}/status").read_text().splitlines():
                if line.startswith("VmRSS:"):
                    return int(line.split()[1]) // 1024
        except OSError:
            pass
        return 0

    def start(self, catalog: str | None = None, on_ac: bool | None = None):
        if catalog is not None:
            self.catalog = catalog
        ok, why = self.available()
        if not self.enabled or not ok:
            if self.enabled and not ok:
                self.log(f"brain off: {why}")
            return
        with self.lock:
            if self.proc and self.proc.poll() is None:
                return
            self.device = self.wanted_device(on_ac)
            cmd, env = self.command(self.device)
            self.proc = subprocess.Popen(cmd, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                         start_new_session=True)
            self.ready = False
            self.log(f"brain starting: {self.model.name} (pid {self.proc.pid}, on {self.where()}, "
                     f"{cmd[cmd.index('-t') + 1]} threads)")
        threading.Thread(target=self._warm, daemon=True).start()

    def stop(self):
        with self.lock:
            if self.proc and self.proc.poll() is None:
                self.proc.terminate()
                try:
                    self.proc.wait(5)
                except subprocess.TimeoutExpired:
                    self.proc.kill()
                self.log("brain stopped")
            self.proc, self.ready = None, False

    def _up(self) -> bool:
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{PORT}/health", timeout=1) as r:
                return r.status == 200
        except Exception:
            return False

    def _warm(self):
        """Wait for the server, then process the long fixed prompt once so it
        is cached and real requests only process the new words."""
        end = time.time() + 120
        while time.time() < end:
            proc = self.proc
            if not proc:
                return                      # stopped on purpose
            if proc.poll() is not None:
                if self.device:
                    # Out of video memory, a driver mismatch…: use the CPU.
                    self.log(f"brain: llama-server exited on the GPU (code {proc.returncode}); "
                             "falling back to the CPU")
                    self._gpu_failed = True
                    self.start()
                return
            if self._up():
                break
            time.sleep(0.5)
        t = time.time()
        try:
            self._ask("hello", "", n_predict=8, timeout=180)
            self.ready = True
            self.log(f"brain ready (warm-up {time.time() - t:.1f}s)")
        except Exception as e:
            self.log(f"brain warm-up failed: {e!r}")

    # ---- asking
    def _ask(self, said: str, context: str, n_predict=90, timeout=12.0, system: str | None = None) -> dict:
        # The chat endpoint applies the model's own chat template, so any
        # instruct model works. The long system text stays identical between
        # requests, so the server reuses it and only reads the new words.
        user = (f"Context: {context}\n" if context else "") + f'said "{said}"'
        body = {"messages": [{"role": "system", "content": system or SYSTEM.replace("{catalog}", self.catalog)},
                             {"role": "user", "content": user}],
                "max_tokens": n_predict, "temperature": 0.0, "cache_prompt": True,
                "response_format": {"type": "json_schema", "json_schema": {"name": "reply", "schema": SCHEMA}}}
        req = urllib.request.Request(f"http://127.0.0.1:{PORT}/v1/chat/completions",
                                     data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            out = json.loads(r.read())
        try:
            return json.loads(out["choices"][0]["message"]["content"])
        except (ValueError, KeyError, IndexError, TypeError):
            return {"commands": [], "reply": ""}

    def answer(self, question: str, timeout=15.0) -> str:
        """A short plain answer (definitions, general questions)."""
        if not self._ensure_ready():
            return ""
        sys_ = ("You are Fedora, a helpful offline assistant. Answer in one or two short sentences, "
                'as JSON {"type": "answer", "commands": [], "answer": "..."}. If you do not know, say so.')
        try:
            return (self._ask(question, "", n_predict=150, timeout=timeout, system=sys_).get("answer") or "").strip()
        except Exception as e:
            self.log(f"brain failed: {e!r}")
            return ""

    def _ensure_ready(self) -> bool:
        if not self.enabled or not self.proc or self.proc.poll() is not None:
            return False
        end = time.time() + 25
        while not self.ready and time.time() < end and self.proc and self.proc.poll() is None:
            time.sleep(0.2)
        return self.ready

    def understand(self, said: str, context: str = "", timeout=12.0) -> tuple[list[str], str]:
        """-> (command phrases, reply). Empty when off, not ready or unsure."""
        if not self._ensure_ready():
            return [], ""
        try:
            d = self._ask(said, context, timeout=timeout)
        except Exception as e:
            self.log(f"brain failed: {e!r}")
            return [], ""
        kind = d.get("type")
        cmds = [c.strip() for c in d.get("commands", []) if isinstance(c, str) and c.strip()]
        if kind == "command":
            return cmds[:4], ""
        if kind == "answer":
            return [], (d.get("answer") or "").strip()
        return [], ""


def port_free() -> bool:
    with socket.socket() as s:
        return s.connect_ex(("127.0.0.1", PORT)) != 0


GROUNDED_SLOTS = ("app", "text", "folder", "site", "device", "network", "output", "routine", "panel", "dir",
                  "n", "pct", "fanmode", "profile", "keyname")


# Only ever from an exact phrasing, never from the model's guess.
NEVER_FROM_MODEL = {"poweroff", "reboot", "logout", "suspend", "close_all", "close_others", "force_quit",
                    "empty_trash", "close_heaviest", "delete_note", "clip_clear", "airplane_on", "wifi_off",
                    "bt_off", "routine", "alias"}
# Wishes that rarely share a word with the command ("I can't see a thing").
WISHES = {"vol_up", "vol_down", "mute", "unmute", "bright_up", "bright_down", "lock", "pause", "play",
          "next_track", "prev_track", "weather", "time", "date", "night_on", "night_off", "dark", "light",
          "dnd_on", "dnd_off", "battery", "temp", "cpu", "ram", "top_cpu", "top_mem", "joke", "screen_off",
          "awake_on", "awake_off", "now_playing", "uptime", "online", "disk", "free_space", "bright_max",
          "vol_max", "show_desktop", "shot_full", "power_mode"}
COMMON = {"this", "that", "with", "what", "your", "from", "into", "onto", "turn", "make", "please", "show",
          "open", "close", "the", "them", "they", "then", "there", "have", "will", "would", "could", "about",
          "some", "more", "less", "back", "again", "start", "stop", "tell", "give", "need", "want"}


def grounded(parsed, said: str, context: str, engine) -> bool:
    """A command the model made up from chatter names things nobody said
    ("note that the meeting is at 5"). Keep a command only if every named
    thing in it (app, file, text, device...) was in the sentence or context."""
    refers = re.search(r"\b(it|same|too|again|also|as well|instead|meant)\b", said.lower())
    # The context (last command, open windows) only counts when they point at it.
    hay = " " + re.sub(r"[^a-z0-9 ]", " ", (said + (" " + context if refers else "")).lower()) + " "
    hay = re.sub(r"\s+", " ", hay)

    def present(spoken: str) -> bool:
        words = [w for w in re.sub(r"[^a-z0-9 ]", " ", spoken.lower()).split() if len(w) > 2 or w.isdigit()]
        if not words:
            return True
        hit = sum(1 for w in words if f" {w}" in hay)
        return hit / len(words) >= 0.6

    name_ = parsed.command.name
    if name_ in NEVER_FROM_MODEL:
        return False
    if not parsed.slots and name_ not in WISHES:
        # "You'll be safe" -> show apps: nothing in common, so drop it.
        own = {w[:4] for t in parsed.command.templates
               for w in re.findall(r"[a-z]+", t.lower()) if len(w) > 3 and w not in COMMON}
        said_w = {w[:4] for w in re.findall(r"[a-z]+", said.lower()) if len(w) > 3}
        if own and not (own & said_w):
            return False
    for name in GROUNDED_SLOTS:
        if name not in parsed.slots:
            continue
        val = parsed.slots[name]
        if name == "text":
            spoken = [str(val)]
        elif name in ("n", "pct"):
            from .numbers import to_words
            spoken = [to_words(int(val)), str(val)]
            if name == "n":     # "third desktop", "second workspace"
                spoken += [{1: "first", 2: "second", 3: "third", 4: "fourth", 5: "fifth", 6: "sixth",
                            7: "seventh", 8: "eighth", 9: "ninth", 10: "tenth"}.get(int(val), "")]
        elif name == "app":
            a = engine.apps.get(val)
            spoken = list(getattr(a, "names", []) or []) + ([a.name] if a else [])
        else:
            table = engine.tables.get(name)
            spoken = [k for k, v in (table.values.items() if table else []) if v == val]
        if spoken and not any(present(sp) for sp in spoken):
            return False
    return True
