"""The Fedora voice assistant service.

One thread owns the microphone and runs everything that listens or acts
(wake word, commands, confirmations, dictation). Other threads only queue
work for it: the control socket (fedora-ctl, push-to-talk key, top-bar
menu), timers, and watchers for battery and screen lock.
"""
from __future__ import annotations

import json
import os
import queue
import re
import signal
import socket
import subprocess
import sys
import threading
import time
from concurrent.futures import Future

import vosk

from . import config, desktops, hypr_indicator, system as sy
from .audio import RATE, Ducker, Mic, level
from .brain import Brain, build_catalog
from .commands import COMMANDS, Result
from .engine import WHISPER_PROMPT, Ctx, Engine
from .feedback import Feedback, make_chimes
from .timers import Timers
from .whisper_stt import Whisper

YES = {"yes", "yeah", "yep", "sure", "do it", "confirm", "okay", "ok", "go ahead", "yes please"}
NO = {"no", "nope", "cancel", "stop", "don't", "never mind", "wait"}
STOP_WORDS = {"no", "nope", "cancel", "stop", "wait"}
DECOYS = {"fedora", "the", "and", "it", "go", "is", "what", "oh", "so", "yesterday", "now"}
STOP_DICTATION = re.compile(r"\b(stop|end|finish|exit) (dictation|dictating|typing)\b")
MODES = ["auto", "wake", "ptt", "off"]
SPEECH_LEVEL = 0.3   # meter level (0..1 above room noise) that counts as talking
MAX_LISTEN = 20.0    # longest one listening window can be stretched
MEDIA_COMMANDS = {"play", "pause", "next_track", "prev_track", "youtube", "youtube_music",
                  "seek_fwd", "seek_back", "restart_track"}
# Gluing fragments: the recogniser ends an utterance at short pauses, so a
# sentence said with a breath in the middle arrived as two commands. Hold a
# fragment this long for more words before acting on it.
GLUE_SHORT = 0.35    # it is already a clear, complete command
GLUE_PREFIX = 2.2    # the start of a longer command ("set the volume ...")
GLUE_LONG = 1.0      # it is not (yet) a command, or ends mid-phrase ("... and", "... to the")
CONNECTORS = {"and", "then", "to", "the", "a", "an", "of", "on", "in", "for", "with", "my", "is", "what",
              "what's", "how", "set", "open", "play", "turn", "switch", "move", "put", "go", "at", "by", "into"}
WAKE_GAP = 0.3   # seconds of pause needed before a "Fedora" in mid-sentence
# Short commands that make sense right after another one, without "Fedora".
FOLLOW_UP = {"more", "less", "again", "undo", "next_track", "prev_track", "pause", "play",
             "vol_up", "vol_down", "bright_up", "bright_down", "cancel", "thanks", "correction", "same_for",
             "what_did", "sleep_cancel", "timer_cancel"}
# Commands that type or press keys in the app in front, and a word one of
# which the other recogniser must also hear before Whisper alone may run them.
KEY_WORDS = {"type": {"type", "write", "typing"}, "keys": {"press", "hit", "push"}, "cut": {"cut"},
             "paste": {"paste"}, "copy": {"copy"}, "select_all": {"select", "all"}, "save": {"save"},
             "undo_typing": {"undo"}, "redo": {"redo"}, "close_tab": {"tab"}, "close_window_key": {"tabs", "window"},
             "print_page": {"print"}, "rename_key": {"rename"}, "new_document": {"new"}}
# Stopping something is never ignored as chatter, by either recogniser.
CANCELS = {"cancel", "sleep_cancel", "timer_cancel"}


def log(msg: str):
    print(msg, flush=True)


def _sounds_alike(a: str, b: str) -> float:
    """How alike two transcripts are, letters only ("Idaps" ~ "hide apps")."""
    import difflib
    a, b = re.sub(r"[^a-z]", "", a.lower()), re.sub(r"[^a-z]", "", b.lower())
    a = a.removeprefix("fedora")
    b = b.removeprefix("fedora")
    if not a or not b:
        return 0.0
    return difflib.SequenceMatcher(None, a, b).ratio()


def squeeze_silence(audio: bytes, keep: float = 0.3) -> bytes:
    """Shorten long pauses inside joined speech: Whisper tends to stop
    transcribing at a long silence ("move brave ... to workspace three")."""
    import array
    a = array.array("h", audio)
    n = int(RATE * 0.03)                      # 30 ms frames
    frames = [a[i:i + n] for i in range(0, len(a), n)]
    if len(frames) < 20:
        return audio
    rms = [(sum(x * x for x in f[::4]) / max(1, len(f[::4]))) ** 0.5 for f in frames]
    floor = sorted(rms)[len(rms) // 5]
    quiet = max(floor * 3.0, floor + 150)
    out, run, limit = array.array("h"), 0, int(keep / 0.03)
    for f, r in zip(frames, rms):
        run = run + 1 if r < quiet else 0
        if run <= limit:
            out.extend(f)
    return out.tobytes()


class Assistant:
    def __init__(self):
        self.cfg = config.settings()
        vosk.SetLogLevel(-1)
        model_dir = config.MODELS / self.cfg["model"]
        log(f"fedora: loading {model_dir.name}")
        self.model = vosk.Model(str(model_dir))
        self.desk = desktops.detect()
        log(f"fedora: desktop {self.desk.name}")
        self.engine = Engine(self.model, os.environ.get("XDG_CURRENT_DESKTOP", self.desk.name))
        self.feedback = Feedback(lambda: self.desk, self.cfg)
        self.timers = Timers(lambda text, late: self.jobs.put(("timer", (text, late), None)))
        self.whisper = Whisper(self.cfg["whisper_model"]) if self.cfg["whisper"] else None
        if self.whisper and not self.whisper.available():
            log("fedora: whisper model not installed; free text disabled")
            self.whisper = None
        self.ducker = Ducker(self.cfg["duck_volume"])
        self.mic = Mic(self.cfg["mic"])
        self.jobs: queue.Queue = queue.Queue()
        self.wake_word = self.cfg["wake_word"]

        self.chosen_mode = self.cfg["mode"] if self.cfg["mode"] in MODES else "auto"
        self.on_ac = sy.on_ac()
        self.locked = False
        self.state = "idle"          # idle | command | followup | dictation
        self.listen_until = 0.0
        self.listen_started = 0.0
        self._last_partial = ""
        self.pend: dict | None = None     # fragment waiting for the rest of the sentence
        self._talking = False
        self._hold_text, self._hold_until, self._hold_refresh = "", 0.0, 0.0
        self.woke_partial = False
        self.auto_yes = False
        self.utt = bytearray()
        self.running = True
        self._last_meter = 0.0
        self._retried = False
        self._ptt_session = False

        self.ctx = Ctx(
            engine=self.engine, desk=self.desk, feedback=self.feedback, timers=self.timers,
            cfg=self.cfg, confirm=self.confirm, countdown=self.countdown,
            set_mode=self.set_mode, set_speak=self.set_speak,
            start_dictation=self.start_dictation, log=log,
            post=lambda fn: self.jobs.put(("call", fn, None)))
        self.rec = self._recognizer()
        # Smart mode: the small language model for sentences no phrasing fits.
        self.brain = Brain(log=log, model=self.cfg.get("brain_model", ""), server=self.cfg.get("brain_server", ""),
                           threads=int(self.cfg.get("brain_threads", 0)),
                           gpu=str(self.cfg.get("brain_gpu", "off")).lower(),
                           gpu_layers=int(self.cfg.get("brain_gpu_layers", 99)))
        self.ctx.brain = self.brain
        self.brain.start(build_catalog(COMMANDS))

    # ------------------------------------------------------------ recognisers
    def _new_wake(self):
        """Idle listening uses a recogniser that knows only the wake word: on
        this voice it catches "Fedora" far more often than the full command
        list, where it competes with "four", "for the", "timer"..."""
        self.wake_rec = vosk.KaldiRecognizer(self.model, RATE, json.dumps([self.wake_word, "[unk]"]))
        self.wake_rec.SetWords(True)
        self.wake_fed = 0.0       # seconds fed to wake_rec (its word times count from 0)
        self.utt_t0 = 0.0         # wake_rec time where self.utt starts

    def _recognizer(self, phrases: list[str] | None = None):
        rec = vosk.KaldiRecognizer(self.model, RATE,
                                   json.dumps((phrases or self.engine.phrases) + ["[unk]"]))
        rec.SetWords(True)
        return rec

    # ------------------------------------------------------------ modes
    def effective_mode(self) -> str:
        if self.locked:
            return "off"
        if self.chosen_mode == "auto":
            return "wake" if self.on_ac else "ptt"
        return self.chosen_mode

    def set_mode(self, mode: str):
        if mode == "cycle":
            mode = MODES[(MODES.index(self.chosen_mode) + 1) % len(MODES)]
        if mode in MODES:
            self.chosen_mode = mode
        self._publish_mode()

    def _publish_mode(self):
        m = f"{self.chosen_mode}:{self.effective_mode()}"
        try:
            self.desk.set_mode_icon(m)
        except Exception:
            pass
        hypr_indicator._write("mode.json", {"mode": self.chosen_mode, "effective": self.effective_mode()})
        if self.desk.name == "hyprland":
            hypr_indicator.set_mode(m)

    def set_speak(self, mode: str):
        self.cfg["speak"] = mode

    # ------------------------------------------------------------ main loop
    def run(self):
        config.STATE_DIR.mkdir(parents=True, exist_ok=True)
        if not (config.SOUNDS / "wake.wav").exists():
            make_chimes()
        self.timers.load()
        threading.Thread(target=self._socket_server, daemon=True).start()
        threading.Thread(target=self._watch_power, daemon=True).start()
        threading.Thread(target=self._watch_lock, daemon=True).start()
        self._publish_mode()
        log(f"fedora: ready, mode {self.chosen_mode} ({self.effective_mode()})")
        while self.running:
            self._do_jobs()
            self._refresh_answer()
            want = self.effective_mode() == "wake" or self.state != "idle"
            if want and not self.mic.is_open:
                self.mic.open()
                self.rec = self._recognizer()
                self._new_wake()
                self.utt.clear()
            elif not want and self.mic.is_open:
                self.mic.close()
            if not self.mic.is_open:
                try:
                    job = self.jobs.get(timeout=0.5)
                    self.jobs.put(job)
                except queue.Empty:
                    pass
                continue
            chunk = self.mic.read()
            now = time.time()
            if self.pend and now >= self.pend["due"] and not self._talking:
                self._flush_pending()
                continue
            if self.state in ("command", "followup", "dictation") and now > self.listen_until and not self.pend:
                # Time is up, but never drop words already said: act on them.
                if not self._finish_utterance():
                    self._end_listening()
                continue
            if chunk is None:
                continue
            if self.feedback.speaking.is_set():
                continue  # don't hear ourselves
            self.utt.extend(chunk)
            if len(self.utt) > RATE * 2 * 30:
                del self.utt[: len(self.utt) - RATE * 2 * 30]
            if self.state in ("command", "followup"):
                lv = level(chunk)
                if self.state == "command" and lv > SPEECH_LEVEL and now - self.listen_started < MAX_LISTEN:
                    # Still talking: keep the window open until they go quiet.
                    self.listen_until = max(self.listen_until, now + self.cfg["silence_seconds"])
                if now - self._last_meter > 0.12 and not (self.state == "followup" and self._hold_until):
                    self._last_meter = now
                    self.feedback.indicator("listening", "", lv)
            idle = self.state == "idle"
            rec = self.wake_rec if idle else self.rec
            if idle:
                self.wake_fed += len(chunk) / (RATE * 2)
            if rec.AcceptWaveform(chunk):
                res = json.loads(rec.Result())
                audio = bytes(self.utt)
                t0 = self.utt_t0
                self.utt.clear()
                self.utt_t0 = self.wake_fed
                self._on_final(res, audio, t0)
            else:
                partial = json.loads(rec.PartialResult()).get("partial", "")
                self._talking = bool([w for w in partial.split() if w != "[unk]"]) and not idle
                if self._talking and self.pend:
                    self.pend["due"] = max(self.pend["due"], now + GLUE_SHORT)
                self._on_partial(partial)

    def _do_jobs(self):
        while True:
            try:
                kind, arg, fut = self.jobs.get_nowait()
            except queue.Empty:
                return
            try:
                out = self._job(kind, arg)
                if fut:
                    fut.set_result(out)
            except Exception as e:
                log(f"fedora: job {kind} failed: {e!r}")
                if fut:
                    fut.set_result({"ok": False, "error": str(e)})

    def _job(self, kind, arg):
        if kind == "say":
            text, yes = arg
            self.auto_yes = yes
            try:
                return self._handle_text(text, None, source="text")
            finally:
                self.auto_yes = False
        if kind == "listen":
            return self._ptt()
        if kind == "mode":
            if arg != "--refresh":
                self.set_mode(arg)
            else:
                self._publish_mode()
            return {"ok": True, "mode": self.chosen_mode, "effective": self.effective_mode()}
        if kind == "power":
            self.on_ac = arg
            self._publish_mode()
            if self.brain.gpu == "ac":
                # Restarting the model takes a few seconds: not on this thread.
                threading.Thread(target=self.brain.power_changed, args=(bool(arg),), daemon=True).start()
            return None
        if kind == "lock":
            self.locked = arg
            if arg:
                self._end_listening(quiet=True)
            self._publish_mode()
            return None
        if kind == "call":
            return arg()
        if kind == "timer":
            text, late = arg
            msg = f"Reminder: {text}" if text else "Time's up"
            if late > 60:
                msg += f" (missed {int(late // 60)} minutes ago)"
            self.feedback.chime("timer")
            self.feedback.indicator("timer", msg)
            subprocess.Popen(["notify-send", "-a", "Fedora", "-i", "alarm-symbolic", "Fedora", msg])
            self.feedback.speak(msg + ".", kind="must")
            threading.Timer(6, lambda: self.jobs.put(("hide", None, None))).start()
            return None
        if kind == "hide":
            if self.state == "idle":
                self.feedback.indicator("hide")
            return None
        if kind == "reload":
            self.engine.rebuild()
            self.rec = self._recognizer()
            return {"ok": True, "phrases": len(self.engine.phrases)}
        if kind == "status":
            return {"ok": True, "desktop": self.desk.name, "mode": self.chosen_mode,
                    "effective": self.effective_mode(), "state": self.state,
                    "mic_open": self.mic.is_open, "model": self.cfg["model"],
                    "whisper": bool(self.whisper), "phrases": len(self.engine.phrases),
                    "apps": len(self.engine.apps), "timers": len(self.timers.items),
                    "smart_mode": self.brain.enabled, "smart_ready": self.brain.ready,
                    "smart_ram_mb": self.brain.ram_mb(), "smart_device": self.brain.where()}
        if kind == "brain":
            if arg in ("on", "off"):
                if arg == "on":
                    ok, why = self.brain.available()
                    if not ok:
                        return {"ok": False, "error": why}
                self.brain.set_enabled(arg == "on")
            return {"ok": True, "smart_mode": self.brain.enabled, "ready": self.brain.ready,
                    "ram_mb": self.brain.ram_mb(), "device": self.brain.where()}
        raise ValueError(kind)

    # ------------------------------------------------------------ listening states
    def _refresh_answer(self):
        """Keep an answer on screen: the box hides a result after ~2 s by
        itself, so it is shown again every second until its time is up."""
        now = time.time()
        if not self._hold_until or self.state in ("command", "dictation"):
            return
        if now >= self._hold_until:
            self._hold_until = 0.0
            return
        if now - self._hold_refresh >= 1.0:
            self._hold_refresh = now
            self.feedback.indicator("done", self._hold_text)

    def _start_listening(self, seconds: float, chime=True):
        self._hold_until = 0.0
        if self.state == "idle":
            self.rec.Reset()
            self._retried = False
        self.state = "command"
        self.listen_until = time.time() + seconds
        self.listen_started = time.time()
        if chime:
            self.feedback.chime("wake")
        self.ducker.duck()
        self.feedback.indicator("listening", "", 0)

    def _end_listening(self, quiet=False):
        was = self.state
        self.state = "idle"
        self.pend = None
        self.woke_partial = False
        self.ducker.restore()
        if was == "dictation":
            self.feedback.indicator("done", "dictation off")
            self.rec = self._recognizer()
        elif was in ("command",) and not quiet:
            self.feedback.indicator("hide")
        elif was == "followup" and not self._hold_until:
            self.feedback.indicator("hide")
        self.rec.Reset()
        self._new_wake()
        self.utt.clear()

    def _finish_utterance(self) -> bool:
        """Decide on what was said so far instead of throwing it away. False
        if nothing was said (then listening can simply end)."""
        if self.state not in ("command", "followup"):
            return False
        partial = json.loads(self.rec.PartialResult()).get("partial", "")
        said = [w for w in partial.split() if w != "[unk]"]
        if not said and not self.pend:
            return False
        res = json.loads(self.rec.FinalResult()) if said else {}
        audio, t0 = bytes(self.utt), self.utt_t0
        self.utt.clear()
        self.rec.Reset()
        self._last_partial = ""
        self._talking = False
        if res.get("text"):
            self._on_final(res, audio, t0)     # joins anything held
        if self.pend:
            self._flush_pending()
            return True
        return False

    def _ptt(self):
        # Pressed again while talking: "that's all", act on it now.
        if self.state in ("command", "followup") and self._finish_utterance():
            log("push to talk (finish)")
            return {"ok": True, "listening": False}
        log(f"push to talk ({'stop' if self.state in ('command', 'followup', 'dictation') else 'start'})")
        if self.state in ("command", "followup", "dictation"):
            self._end_listening()
            self.feedback.chime("cancel")
            return {"ok": True, "listening": False}
        if not self.mic.is_open:
            self.mic.open()
            self.rec = self._recognizer()
        self.mic.drain()
        self.utt.clear()
        self.rec.Reset()
        self._start_listening(self.cfg["command_seconds"])
        return {"ok": True, "listening": True}

    def _on_partial(self, partial: str):
        if not partial:
            return
        if self.state in ("command", "followup"):
            # Still talking: don't cut them off (but never forever).
            words = [w for w in partial.split() if w != "[unk]"]
            now = time.time()
            cap = MAX_LISTEN if self.state == "command" else self.cfg["follow_up_seconds"] + 4
            if words and partial != self._last_partial and now - self.listen_started < cap:
                self.listen_until = max(self.listen_until, now + 2.0)
            self._last_partial = partial
            return
        if self.state == "idle" and not self.woke_partial and partial.split()[:1] == [self.wake_word]:
            self.woke_partial = True
            self._hold_until = 0.0
            self.feedback.chime("wake")
            self.ducker.duck()
            self.feedback.indicator("listening", "", 0)

    def _on_final(self, res: dict, audio: bytes, t0: float = 0.0):
        words = [w for w in res.get("result", [])]
        text = res.get("text", "").strip()
        real = [w for w in words if w["word"] != "[unk]"]
        if self.state == "dictation":
            return self._dictation(text, audio)
        if self.state == "idle":
            return self._on_wake_final(words, audio, t0)
        # command / followup
        self._talking = False
        if not real and not self.pend:
            if self.state == "command" and len(audio) > RATE * 2 * 0.6 and self.whisper:
                return self._queue(text, audio, words)
            return
        return self._queue(text, audio, words)

    def _queue(self, text: str, audio: bytes, words):
        """Hold a finished fragment briefly: if they keep talking, the next
        fragment joins it and the whole sentence is decided at once."""
        # "Fedora ..." again starts a new command: act on what was held first.
        if self.pend and (text.split()[:1] == [self.wake_word]
                          or len(self.pend["audio"]) > RATE * 2 * 8):
            self._flush_pending()
            if self.state not in ("command", "followup"):
                self.state = "command"
                self.listen_started = time.time()
                self.listen_until = time.time() + self.cfg["command_seconds"]
        if self.pend:
            self.pend["text"] = (self.pend["text"] + " " + text).strip()
            self.pend["audio"] += audio
            self.pend["words"] += list(words or [])
        else:
            self.pend = {"text": text, "audio": bytearray(audio), "words": list(words or [])}
        t = self.pend["text"].split()
        complete = False
        if t and t[-1] not in CONNECTORS:
            p = self.engine.parse(self.pend["text"])
            real = [w for w in self.pend["words"] if w["word"] != "[unk]"]
            sure = real and min(w.get("conf", 1) for w in real) >= 0.85
            complete = bool(p) and not any(x.needs_free_text for x in p) and sure
        if time.time() - self.listen_started > MAX_LISTEN:
            complete = True
        wait = GLUE_SHORT if complete else GLUE_LONG
        if not complete and self.engine.is_prefix(self.pend["text"]):
            wait = GLUE_PREFIX
        self.pend["due"] = time.time() + wait
        self.listen_until = max(self.listen_until, self.pend["due"] + 0.5)
        return None

    def _flush_pending(self):
        p, self.pend = self.pend, None
        if not p:
            return None
        return self._handle_text(p["text"], squeeze_silence(bytes(p["audio"])), p["words"], "voice")

    def _on_wake_final(self, words, audio: bytes, t0: float):
        """A finished utterance while idle (wake recogniser: "fedora"/[unk]).
        "Fedora" counts when it starts the utterance or follows a pause: in
        tests that kept every real one and dropped sound-alikes inside other
        sentences ("...for the door", "Federico")."""
        idx = None
        for k, w in enumerate(words):
            if w["word"] != self.wake_word:
                continue
            gap = 9.0 if k == 0 else w["start"] - words[k - 1]["end"]
            ok = w.get("conf", 0) >= self.cfg["wake_confidence"] and gap >= WAKE_GAP
            if self.cfg["log_text"]:
                log(f"wake word: conf {w.get('conf', 0):.2f}, pause before {min(gap, 9):.2f}s"
                    f" -> {'yes' if ok else 'no'}")
            if ok:
                idx = k
                break
        if idx is None:
            if self.woke_partial:
                self.woke_partial = False
                self.ducker.restore()
                self.feedback.indicator("hide")
            return None
        chimed = self.woke_partial
        self.woke_partial = False
        after = words[idx + 1:]
        if not after:
            self._start_listening(self.cfg["command_seconds"], chime=not chimed)
            return None
        # "Fedora, open files" in one breath: the command recogniser reads the
        # audio after the wake word; Whisper gets the whole utterance.
        cut = max(0.0, words[idx]["end"] - t0 - 0.05)
        cmd_audio = audio[int(cut * RATE) * 2:]
        self.rec.Reset()
        self.rec.AcceptWaveform(cmd_audio)
        r = json.loads(self.rec.FinalResult())
        self.rec.Reset()
        self.ducker.duck()
        self.state = "command"
        self._retried = False
        self.listen_started = time.time()
        self.listen_until = time.time() + self.cfg["command_seconds"]
        self.feedback.indicator("listening", "", 0)
        # Whisper gets the whole utterance (wake word included); more may follow.
        return self._queue(r.get("text", ""), audio, r.get("result", []))

    # ------------------------------------------------------------ acting
    def _ensure_desktop(self):
        """The service can outlive a session (Hyprland does not stop it), so
        check the desktop is still there before acting."""
        if self.desk.available():
            return
        new = desktops.detect()
        if new.name != self.desk.name:
            log(f"fedora: desktop changed {self.desk.name} -> {new.name}")
        self.desk = new
        self.ctx.desk = new
        self._publish_mode()

    def _handle_text(self, text: str, audio: bytes | None, words=None, source="voice"):
        self._ensure_desktop()
        # Typed commands (fedora-ctl say) are always meant: never follow-up chatter.
        followup = self.state == "followup" and source != "text"
        if self.cfg["log_text"]:
            log(f"heard ({source}{', follow-up' if followup else ''}): {text}")
        parsed = self._decide(text, audio, words, followup)
        if parsed == "wake":
            # Only "Fedora" again: just keep listening for the command.
            self.mic.drain()
            self.rec.Reset()
            self.utt.clear()
            self._start_listening(self.cfg["command_seconds"], chime=followup)
            return {"ok": True, "listening": True}
        if parsed is None:
            if followup:
                return None  # chatter after a command; ignore
            self.feedback.chime("error")
            if audio is not None and not self._retried and self.mic.is_open:
                # Give one more go: they can simply say it again, no "Fedora".
                self._retried = True
                self.feedback.indicator("error", "didn't catch that · say it again")
                self.mic.drain()
                self.rec.Reset()
                self.utt.clear()
                self.state = "command"
                self.listen_until = time.time() + self.cfg["command_seconds"]
                self.listen_started = time.time()
            else:
                self.feedback.indicator("error", "didn't catch that")
                self._after_command(ok=False)
            return {"ok": False, "results": [{"ok": False, "show": "didn't catch that"}]}
        self._retried = False
        from .commands_extra import power_pending
        if power_pending() and any(p.command.name in ("poweroff", "reboot", "logout", "suspend") for p in parsed):
            # A timed power-off is waiting: "... the shutdown" is far more
            # likely "cancel the shutdown" than "shut down right now".
            parsed = self.engine.parse("cancel the sleep timer") or parsed
        self.feedback.indicator("thinking", parsed[0].text)
        if any(p.command.name in MEDIA_COMMANDS for p in parsed):
            self.ducker.keep_paused = True   # "pause" must not be undone by the resume
        results = self.engine.run_parsed(parsed, self.ctx)
        self._report(results)
        self._after_command(ok=all(r.ok for r in results))
        return {"ok": all(r.ok for r in results),
                "results": [{"ok": r.ok, "show": r.show, "say": r.say} for r in results]}

    def _decide(self, text, audio, words, followup):
        """Pick what was said. Whisper hears this voice best, Vosk is fast
        and only knows the commands: use Whisper when it makes sense of the
        audio, Vosk alone only when it is sure. After a command (follow-up,
        no wake word) both must agree, so nearby talk does nothing."""
        def ok(p):
            return bool(p) and not any(x.needs_free_text for x in p)

        def sig(p):
            return [(x.command.name, x.slots) for x in p]

        vosk_p = self.engine.parse(text, allow_partial_text=True)
        real = [w for w in (words or []) if w["word"] != "[unk]"]
        minconf = min((w.get("conf", 1.0) for w in real), default=0.0 if words else 1.0)
        avgconf = (sum(w.get("conf", 1.0) for w in real) / len(real)) if real else (0.0 if words else 1.0)
        if audio is None or self.whisper is None:
            if ok(vosk_p):
                return vosk_p
            # Typed (fedora-ctl say) or no Whisper: smart mode for the rest.
            if not followup and len(text.split()) >= 2:
                return self._ask_brain(text)
            return None
        self.feedback.indicator("thinking", "")
        wtext, whisper_p = "", None
        try:
            wtext = self.whisper.transcribe(audio, prompt=WHISPER_PROMPT)
        except Exception as e:
            log(f"whisper failed: {e!r}")
        if wtext:
            whisper_p = self.engine.parse(wtext)
            if not ok(whisper_p):
                whisper_p = self.engine.parse_loose(wtext) or whisper_p
            if ok(whisper_p):
                self._fix_type_text(whisper_p, wtext)
        log(f"whisper: {wtext!r} {getattr(self.whisper, 'last_stats', '')} -> {sig(whisper_p) if ok(whisper_p) else None}; "
            f"vosk -> {sig(vosk_p) if ok(vosk_p) else None} (conf min {minconf:.2f} avg {avgconf:.2f})")
        if re.fullmatch(r"\W*(fedora\W*)+", wtext or "", re.I) or (
                not wtext and text.strip() == self.wake_word):
            return "wake"
        agree = ok(whisper_p) and ok(vosk_p) and sig(whisper_p) == sig(vosk_p)
        # Same command, different words in a slot ("is it true" / "is it to"):
        # they agree on what to do, Whisper has the better words.
        same = ok(whisper_p) and ok(vosk_p) and \
            [x.command.name for x in whisper_p] == [x.command.name for x in vosk_p]
        # Whisper's text sounds like Vosk's ("Idaps" / "hide apps").
        alike = ok(vosk_p) and bool(wtext) and _sounds_alike(wtext, text) >= 0.6
        # A bare number right after "volume thirty" / "brightness fifty".
        if followup and not ok(whisper_p) and getattr(self.ctx, "last_adjust", None):
            n = re.sub(r"[^\w ]", "", wtext or "").strip().lower()
            if re.fullmatch(r"\d{1,3}|[a-z]+( [a-z]+)?", n):
                kind = self.ctx.last_adjust[0]
                p = self.engine.parse(f"{kind} {n}")
                if ok(p) and p[0].command.name in ("vol_set", "bright_set"):
                    return p
        if ok(whisper_p) and not self._keys_heard(whisper_p, text):
            log("whisper: typing/keys not confirmed by the other recogniser, ignored")
            whisper_p = None
        if followup and (re.match(r"^\W*fedora\b", wtext, re.I) or text.split()[:1] == [self.wake_word]):
            followup = False   # they said "Fedora" again: a new command, not a follow-up
        if followup:
            if agree or same:
                return whisper_p
            for p in (whisper_p, vosk_p):
                if ok(p) and all(x.command.name in CANCELS for x in p):
                    return p
            # "... and then take a screenshot": the rest of a sentence just
            # acted on, not chatter.
            if ok(whisper_p) and re.match(r"^(and|then|and then|also|and also|plus|after that)\b", text.strip()):
                return whisper_p
            if alike and minconf >= 0.9:
                return vosk_p
            if ok(vosk_p) and minconf >= 0.85 and all(x.command.name in FOLLOW_UP for x in vosk_p):
                return vosk_p
            if ok(whisper_p) and all(x.command.name in FOLLOW_UP for x in whisper_p) \
                    and len(wtext.split()) <= 3:
                return whisper_p
            return None
        if ok(vosk_p) and all(x.command.name in CANCELS for x in vosk_p) and avgconf >= 0.6:
            return vosk_p
        if ok(whisper_p) and not self._keys_heard(whisper_p, text):
            log("whisper: typing/keys not confirmed by the other recogniser, ignored")
            whisper_p = None
        if ok(whisper_p):
            return whisper_p
        if not ok(vosk_p) and len(text.split()) > len((wtext or "").split()) + 1 and avgconf >= 0.85:
            # Whisper stopped early and Vosk heard more, with a stray first
            # word ("throw move brave to workspace three").
            loose = self.engine.parse_loose(text)
            if ok(loose):
                vosk_p = loose
        vosk_sure = ok(vosk_p) and (minconf >= 0.85 or avgconf >= 0.8 or (alike and minconf >= 0.7))
        # A clear sentence none of the phrasings fit: ask the language model
        # (unless Vosk heard a command that sounds like it).
        # An unfinished command ("set the volume") is not guessed at: they get to say it again.
        if wtext and not alike and len(wtext.split()) >= 2 and not self.engine.is_prefix(wtext):
            smart = self._ask_brain(wtext)
            if smart:
                return smart
        if vosk_sure:
            return vosk_p
        return None

    def _keys_heard(self, parsed, vosk_text: str) -> bool:
        """Typing and key presses act inside whatever app is in front ("I'm
        done" -> "type done", then "press enter"). Whisper alone is not
        enough: the other recogniser must have heard the key word too."""
        words = set(vosk_text.split())
        for p in parsed:
            need = KEY_WORDS.get(p.command.name)
            if need and not (words & need):
                return False
        return True

    def _brain_context(self) -> str:
        parts = []
        try:
            wins = self.desk.windows()
            f = next((w for w in wins if w.get("focused")), None)
            if f:
                parts.append(f"focused window: {f.get('name') or f.get('app')}")
            names = sorted({w.get("name") or w.get("app") for w in wins if w.get("name") or w.get("app")})
            if names:
                parts.append("open: " + ", ".join(names[:8]))
        except Exception:
            pass
        if self.ctx.last_heard:
            parts.append(f"last command: {self.ctx.last_heard} ({self.ctx.last_show})")
        return "; ".join(parts)

    def _ask_brain(self, said: str):
        """Turn a free sentence into known commands with the language model."""
        if not self.brain.enabled:
            return None
        from .engine import Parsed
        self.feedback.indicator("thinking", "thinking…")
        t = time.time()
        context = self._brain_context()
        phrases, reply = self.brain.understand(said, context)
        parsed = []
        from .brain import grounded
        for ph in phrases:
            p = self.engine.parse(ph)
            if p and not any(x.needs_free_text for x in p):
                if all(grounded(x, said, context, self.engine) for x in p):
                    parsed += p
                else:
                    log(f"brain: dropped {ph!r} (names something not said)")
        log(f"brain ({time.time() - t:.1f}s): {said!r} -> {phrases} reply={reply!r} -> "
            f"{[(x.command.name, x.slots) for x in parsed]}")
        if parsed:
            return parsed
        # Only speak an answer to something that was asked (overheard talk
        # sometimes comes back as an "answer").
        asked = said.rstrip().endswith("?") or re.match(
            r"^\W*(fedora\W+)?(what|who|whom|whose|when|where|why|how|which|is|are|was|were|can|could|"
            r"should|would|will|do|does|did|tell me|explain|define|give me|name)\b", said, re.I)
        if reply and asked:
            cmd = next(c for c in COMMANDS if c.name == "brain_reply")
            return [Parsed(cmd, {"text": reply}, said)]
        return None

    @staticmethod
    def _fix_type_text(parsed, wtext: str):
        """Keep Whisper's capitals and punctuation for typed text."""
        for p in parsed:
            if p.command.name == "type" and "text" in p.slots:
                m = re.match(r"^\W*(?:fedora\W+)?(?:please\W+)?(?:type|write)\W+(.*)$", wtext, re.I | re.S)
                if m and m.group(1).strip():
                    p.slots["text"] = m.group(1).strip()

    def _report(self, results: list[Result]):
        last = results[-1] if results else Result(ok=False, show="nothing done")
        shows = " · ".join(r.show for r in results if r.show)
        if shows and getattr(self.ctx, "heard", "") and all(r.ok for r in results):
            self.ctx.last_show, self.ctx.last_heard = shows, self.ctx.heard
        if all(r.quiet for r in results):
            self._hold_until = 0.0          # "thanks" also closes a held answer
            self.feedback.indicator("hide")
            return
        ok = all(r.ok for r in results)
        self.feedback.chime("done" if ok else "error")
        self.feedback.indicator("done" if ok else "error", shows)
        if ok and any(r.say for r in results):
            # An answer (cpu usage, battery, weather…): leave it up to be read.
            secs = max(self.cfg["answer_seconds"], 4 + len(shows) / 8)
            self._hold_text, self._hold_until = shows, time.time() + secs
            self._hold_refresh = time.time()
        else:
            self._hold_until = 0.0
        for r in results:
            if r.say:
                self.feedback.speak(r.say, kind="answer" if r.ok else "always")
            elif r.show and self.cfg["speak"] == "always":
                self.feedback.speak(r.show, kind="always")
        log(f"done: {shows}")

    def _after_command(self, ok: bool):
        # No mic.drain(): what they started saying while the command ran is
        # the start of the next command.
        self.rec.Reset()
        self.utt.clear()
        self.ducker.restore()
        if self.state == "dictation":
            return
        if self.mic.is_open and self.cfg["follow_up_seconds"] > 0:
            self.state = "followup"
            self.listen_until = time.time() + self.cfg["follow_up_seconds"]
            self.listen_started = time.time()
        else:
            self.state = "idle"
            self._new_wake()

    # ------------------------------------------------------------ confirmation
    def _listen_for(self, options: set[str], seconds: float, min_conf: float = 0.8) -> str | None:
        """Wait for one of a few words. Other common words are in the list
        too, and a word must be clearly heard: with only "yes"/"no" to pick
        from, the recogniser would turn any noise into one of them."""
        rec = self._recognizer(sorted(options | DECOYS))
        end = time.time() + seconds
        if not self.mic.is_open:
            self.mic.open()
        self.mic.drain()

        def pick(res):
            words = [w["word"] for w in res.get("result", [])
                     if w.get("conf", 0) >= min_conf and w["word"] != "[unk]"]
            text = " ".join(words)
            for o in sorted(options, key=len, reverse=True):
                if re.search(rf"\b{re.escape(o)}\b", text):
                    return o
            if res.get("text", "").replace("[unk]", "").strip():
                log(f"listen: ignored {res.get('text')!r}")
            return None

        while time.time() < end:
            if self._cancel_requested():
                return "cancel"
            chunk = self.mic.read(0.3)
            if chunk is None or self.feedback.speaking.is_set():
                continue
            if rec.AcceptWaveform(chunk) and (got := pick(json.loads(rec.Result()))):
                return got
        return pick(json.loads(rec.FinalResult()))

    def _cancel_requested(self) -> bool:
        # A push-to-talk press during a question means "cancel".
        try:
            kind, arg, fut = self.jobs.get_nowait()
        except queue.Empty:
            return False
        if kind == "listen":
            if fut:
                fut.set_result({"ok": True, "cancelled": True})
            return True
        self.jobs.put((kind, arg, fut))
        return False

    def confirm(self, question: str) -> bool:
        if self.auto_yes:
            return True
        self.feedback.chime("confirm")
        self.feedback.indicator("confirm", question.replace(" Say yes.", " · say yes"))
        subprocess.Popen(["notify-send", "-u", "critical", "-a", "Fedora", "-t", "8000", "Fedora",
                          question])
        self.feedback.speak(question, kind="must", wait=True)
        ans = self._listen_for(YES | NO, self.cfg["confirm_seconds"])
        log(f"confirm {question!r}: {ans!r}")
        return bool(ans) and ans in YES

    def countdown(self, label: str, seconds: float | None = None) -> bool:
        """A few seconds to say "stop" before power actions. One recogniser
        for the whole countdown, with "yes" and other words as decoys, and
        only a clearly heard stop word counts: a small word list alone turns
        any noise into "no"."""
        if self.auto_yes:
            return True
        secs = int(seconds or self.cfg["power_countdown"])
        rec = self._recognizer(sorted(NO | YES | DECOYS))
        if not self.mic.is_open:
            self.mic.open()
        self.mic.drain()
        start = time.time()

        def stop_word(res):
            for w in res.get("result", []):
                if w["word"] in STOP_WORDS and w.get("conf", 0) >= 0.8:
                    log(f"countdown: heard {w['word']!r} ({w.get('conf', 0):.2f})")
                    return True
            return False

        while (left := secs - (time.time() - start)) > 0:
            self.feedback.indicator("confirm", f"{label} in {int(left) + 1} · say stop")
            if self._cancel_requested():
                self.feedback.chime("cancel")
                return False
            chunk = self.mic.read(0.3)
            if chunk is None or self.feedback.speaking.is_set():
                continue
            if rec.AcceptWaveform(chunk) and stop_word(json.loads(rec.Result())):
                self.feedback.chime("cancel")
                return False
        if stop_word(json.loads(rec.FinalResult())):
            self.feedback.chime("cancel")
            return False
        return True

    # ------------------------------------------------------------ dictation
    def start_dictation(self):
        self.state = "dictation"
        self.listen_until = time.time() + 30
        self.rec = vosk.KaldiRecognizer(self.model, RATE)   # open vocabulary, for pauses
        self.rec.SetWords(True)
        self.feedback.indicator("typing", "dictation · say stop dictation")

    def _dictation(self, text: str, audio: bytes):
        if not text or text == "[unk]":
            return
        self.listen_until = time.time() + 30
        if STOP_DICTATION.search(text) or text.strip() in ("stop", "stop dictation"):
            self._end_listening()
            self.feedback.chime("done")
            return
        typed = text
        if self.whisper:
            self.feedback.indicator("thinking", "")
            try:
                typed = self.whisper.transcribe(audio, max_seconds=30) or text
            except Exception as e:
                log(f"whisper failed: {e!r}")
            if STOP_DICTATION.search(typed.lower()):
                self._end_listening()
                self.feedback.chime("done")
                return
        typed = self.engine.punctuate(typed).strip()
        if typed:
            try:
                self.desk.type_text(typed + " ")
            except Exception as e:
                self.feedback.indicator("error", str(e).lower())
                self._end_listening(quiet=True)
                return
        if self.cfg["log_text"]:
            log(f"dictation typed: {typed}")
        self.feedback.indicator("typing", typed[-50:])
        self.mic.drain()

    # ------------------------------------------------------------ watchers
    def _watch_power(self):
        try:
            p = subprocess.Popen(["gdbus", "monitor", "--system", "--dest", "org.freedesktop.UPower",
                                  "--object-path", "/org/freedesktop/UPower"],
                                 stdout=subprocess.PIPE, text=True, stderr=subprocess.DEVNULL)
        except OSError:
            return
        for line in p.stdout:
            if "OnBattery" in line:
                ac = "'OnBattery': <false>" in line
                if ac != self.on_ac:
                    log(f"fedora: {'on AC' if ac else 'on battery'}")
                    self.jobs.put(("power", ac, None))

    def _session_path(self) -> str | None:
        try:
            uid = os.getuid()
            _, out = sy.run(["loginctl", "show-user", str(uid), "-p", "Display", "--value"])
            sid = out.strip()
            if not sid:
                return None
            return sy.SYSTEM.call("org.freedesktop.login1", "/org/freedesktop/login1",
                                  "org.freedesktop.login1.Manager", "GetSession", "s", (sid,))[0]
        except Exception:
            return None

    def _watch_lock(self):
        path = self._session_path()
        if not path:
            return
        p = subprocess.Popen(["gdbus", "monitor", "--system", "--dest", "org.freedesktop.login1",
                              "--object-path", path],
                             stdout=subprocess.PIPE, text=True, stderr=subprocess.DEVNULL)
        for line in p.stdout:
            if "'LockedHint': <true>" in line or ".Lock ()" in line:
                if not self.locked:
                    log("fedora: screen locked, microphone released")
                    self.jobs.put(("lock", True, None))
                    if self.desk.name == "hyprland":
                        threading.Thread(target=self._wait_hyprlock, daemon=True).start()
            elif "'LockedHint': <false>" in line or ".Unlock ()" in line:
                if self.locked:
                    log("fedora: unlocked")
                    self.jobs.put(("lock", False, None))

    def _wait_hyprlock(self):
        # hyprlock does not tell logind when it unlocks; watch the process.
        seen = False
        for _ in range(60):
            if sy.run(["pgrep", "-x", "hyprlock"])[0] == 0:
                seen = True
                break
            time.sleep(1)
        while seen and sy.run(["pgrep", "-x", "hyprlock"])[0] == 0:
            time.sleep(2)
        self.jobs.put(("lock", False, None))

    # ------------------------------------------------------------ control socket
    def _socket_server(self):
        path = config.SOCKET
        try:
            path.unlink()
        except FileNotFoundError:
            pass
        srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        srv.bind(str(path))
        os.chmod(path, 0o600)
        srv.listen(8)
        while self.running:
            conn, _ = srv.accept()
            threading.Thread(target=self._client, args=(conn,), daemon=True).start()

    def _client(self, conn: socket.socket):
        with conn:
            try:
                data = b""
                while not data.endswith(b"\n"):
                    part = conn.recv(65536)
                    if not part:
                        break
                    data += part
                req = json.loads(data or b"{}")
                kind = req.get("cmd")
                if kind == "parse":
                    p = self.engine.parse(req.get("text", ""), allow_partial_text=True)
                    out = {"ok": bool(p), "parsed": [
                        {"command": x.command.name, "slots": x.slots, "needs_text": x.needs_free_text}
                        for x in (p or [])]}
                else:
                    arg = {"say": (req.get("text", ""), bool(req.get("yes"))),
                           "mode": req.get("mode", ""), "brain": req.get("state", "")}.get(kind)
                    fut: Future = Future()
                    self.jobs.put((kind, arg, fut))
                    out = fut.result(timeout=120)
                conn.sendall((json.dumps(out) + "\n").encode())
            except Exception as e:
                try:
                    conn.sendall((json.dumps({"ok": False, "error": str(e)}) + "\n").encode())
                except OSError:
                    pass

    def stop(self, *_):
        self.running = False
        self.brain.stop()
        self.mic.close()
        self.ducker.restore()
        self.feedback.indicator("hide")
        try:
            config.SOCKET.unlink()
        except FileNotFoundError:
            pass
        sys.exit(0)


def main():
    a = Assistant()
    signal.signal(signal.SIGTERM, a.stop)
    signal.signal(signal.SIGINT, a.stop)
    a.run()


if __name__ == "__main__":
    main()
