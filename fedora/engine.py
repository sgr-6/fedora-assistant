"""Builds the speech grammar from the command table and turns text into actions."""
from __future__ import annotations

import re
import threading
import time
from dataclasses import dataclass, field
from typing import Callable

from . import apps as apps_mod, config, system as sy
from .commands import COMMANDS, Command, Fail, Result
from .desktops import Unsupported
from .grammar import FREE_TEXT, SlotTable, Template, Vocab, normalize
from .numbers import spoken_range, to_words

FILLERS = ["please", "can you please", "could you please", "would you please", "can you", "could you",
           "would you", "will you", "would you mind", "i want you to", "i need you to", "i'd like you to",
           "i would like you to", "go ahead and", "kindly", "quickly", "real quick", "right now", "for me please",
           "for me", "hey", "hi", "okay", "ok", "alright", "all right", "um", "uh", "hmm", "so", "yeah", "now",
           "just", "fedora", "thanks", "thank you", "please fedora", "can i get you to"]
FILLERS_LONGEST_FIRST = sorted(FILLERS, key=len, reverse=True)
GERUNDS = {"closing": "close", "opening": "open", "turning": "turn", "switching": "switch", "taking": "take",
           "playing": "play", "pausing": "pause", "muting": "mute", "unmuting": "unmute", "setting": "set",
           "moving": "move", "showing": "show", "hiding": "hide", "locking": "lock", "minimizing": "minimize",
           "maximizing": "maximize", "starting": "start", "stopping": "stop", "making": "make", "putting": "put",
           "connecting": "connect", "disconnecting": "disconnect", "checking": "check", "reading": "read",
           "launching": "launch", "skipping": "skip", "going": "go", "bringing": "bring", "emptying": "empty"}
SEPARATORS = (" and then ", " then ", " and also ", " and ", " after that ", " also ", " plus ",
              " and finally ", " finally ", " fedora ")
# Words around a command inside a longer sentence ("... a little bit please",
# "and also ...", "let's ..."): tried only when the piece as said matches nothing.
LEAD_WORDS = ["also", "and also", "plus", "and", "then", "and then", "next", "maybe", "lets", "let us",
              "let's", "can we", "could we", "i want to", "i wanna", "i'd like to", "i would like to",
              "i need to", "try to", "try and", "make sure to", "make sure you", "remember to",
              "don't forget to", "do not forget to", "do me a favor and", "do me a favour and",
              "be a dear and", "you can", "you should", "simply", "finally", "first", "first of all",
              "after that", "and after that", "at last", "lastly", "oh", "well", "actually", "right",
              "listen", "hey there", "hello", "excuse me", "sorry", "and please", "please also",
              "can you also", "could you also", "you know what", "on second thought",
              # questions about one thing: "what's my battery level" -> "battery level"
              "what is the", "what is my", "what is", "tell me the", "tell me my", "tell me", "check the",
              "check my", "check", "give me the", "give me my", "show me the", "how is the", "how is my",
              "i want to know the", "i want to know", "do you know the", "can you tell me the",
              "can you tell me", "can you check the", "could you tell me the", "let me know the",
              "let me see the", "let me see my", "let me see", "i want to see", "i wanna see"]
TRAIL_WORDS = ["a little bit", "a little", "a bit", "a tad", "a touch", "slightly", "for a bit", "if you can",
               "if you could", "if possible", "if you don't mind", "right away", "immediately", "asap",
               "already", "as soon as possible", "buddy", "mate", "dude", "bro", "for now", "too please",
               "would you", "will you", "won't you", "okay", "ok", "thanks a lot", "thank you so much",
               "please and thank you", "real fast", "fast", "now please", "today",
               "right now", "at the moment", "currently", "at all", "for me", "on this laptop",
               "on this computer", "on my laptop", "on my computer", "on this machine", "in here",
               "on this screen", "on the screen", "over here", "here"]
# Never guessed from a near-miss: these must be heard exactly.
NO_FUZZY = {"more", "less", "again", "undo", "thanks", "close_tab", "cut", "paste", "save",
            "screen_off", "show_desktop", "power_mode", "clip_clear", "audio_output", "calc",
            "logout", "reboot", "poweroff", "suspend", "close_app", "close_window", "wifi_off",
            "airplane_on", "bt_off", "mic_mute", "mode_ptt", "routine", "alias", "keys", "cancel"}
WHISPER_PROMPT = ("Fedora, open files. Fedora, close this window. Fedora, bluetooth on. Fedora, lock the "
                  "screen. Fedora, night light on. Fedora, volume forty. Fedora, go to workspace three. "
                  "Fedora, take a screenshot. Fedora, what time is it? Fedora, fan quiet. "
                  "Fedora, open files and move it to workspace two. Fedora, turn the brightness "
                  "down. Fedora, bluetooth off. Fedora, wifi on. Fedora, play Believer on YouTube. More. Undo. "
                  "Fedora, open YouTube. Fedora, open Flipkart. Fedora, caffeine mode on.")
NO_MEMORY = {"again", "undo", "more", "less", "help", "cancel", "thanks", "what_did", "same_for", "correction",
             "brain_reply", "brain_status"}

KEYNAMES = {
    "enter": "enter", "return": "enter", "tab": "tab", "escape": "escape", "backspace": "backspace",
    "back space": "backspace", "delete": "delete", "space": "space",
    "control c": "ctrl+c", "copy": "ctrl+c", "control v": "ctrl+v", "paste": "ctrl+v",
    "control x": "ctrl+x", "cut": "ctrl+x", "control z": "ctrl+z", "control s": "ctrl+s",
    "save": "ctrl+s", "control a": "ctrl+a", "select all": "ctrl+a", "control t": "ctrl+t",
    "new tab": "ctrl+t", "control w": "ctrl+w", "close tab": "ctrl+w", "alt tab": "alt+tab",
    "up": "up", "down": "down", "left": "left", "right": "right", "home": "home", "end": "end",
}

DEFAULT_SITES = {
    "youtube": "https://www.youtube.com", "github": "https://github.com",
    "gmail": "https://mail.google.com", "google": "https://www.google.com",
    "wikipedia": "https://en.wikipedia.org", "whatsapp": "https://web.whatsapp.com",
    "amazon": "https://www.amazon.in", "flipkart": "https://www.flipkart.com", "flip kart": "https://www.flipkart.com",
    "instagram": "https://www.instagram.com", "facebook": "https://www.facebook.com",
    "netflix": "https://www.netflix.com", "spotify": "https://open.spotify.com", "reddit": "https://www.reddit.com",
    "linkedin": "https://www.linkedin.com", "linked in": "https://www.linkedin.com", "twitter": "https://x.com",
    "google maps": "https://maps.google.com", "maps": "https://maps.google.com",
    "google drive": "https://drive.google.com", "drive": "https://drive.google.com",
    "google docs": "https://docs.google.com", "chat gpt": "https://chatgpt.com",
    "stack overflow": "https://stackoverflow.com", "outlook": "https://outlook.live.com",
    "prime video": "https://www.primevideo.com", "hotstar": "https://www.hotstar.com",
    "swiggy": "https://www.swiggy.com", "zomato": "https://www.zomato.com", "myntra": "https://www.myntra.com",
}

PUNCT = [("new paragraph", "\n\n"), ("new line", "\n"), ("next line", "\n"),
         ("full stop", "."), ("period", "."), ("comma", ","), ("question mark", "?"),
         ("exclamation mark", "!"), ("colon", ":"), ("semicolon", ";")]


BROWSERS = ["brave-browser.desktop", "google-chrome.desktop", "firefox.desktop", "org.mozilla.firefox.desktop",
            "chromium-browser.desktop", "microsoft-edge.desktop"]
BRANDS = ("brave", "chrome", "firefox", "chromium", "edge")
# Never reached by guessing (dropped stray words, near-miss spelling, smart mode).
DANGEROUS = {"poweroff", "reboot", "logout", "suspend", "sleep_power", "close_all", "close_others",
             "force_quit", "empty_trash", "close_heaviest", "delete_note"}


def _running_browser(slots: dict, ctx) -> dict:
    """ "close the browser" means the browser that is open, whichever it is."""
    app = slots.get("app")
    heard = (getattr(ctx, "heard", "") or "").lower()
    if app not in BROWSERS or "browser" not in heard or any(b in heard for b in BRANDS):
        return slots
    try:
        wins = ctx.desk.windows()
    except Exception:
        return slots
    open_ids = [a for a in BROWSERS if a in ctx.engine.apps and any(
        w["app"].lower().removesuffix(".desktop") in ctx.engine.apps[a].window_keys()
        or w["app"] == a for w in wins)]
    if app in open_ids or not open_ids:
        return slots
    return {**slots, "app": open_ids[0]}


def _digits_to_words(text: str) -> str:
    def rep(m):
        n = int(m.group(0))
        return to_words(n) if n < 1000 else " ".join(to_words(int(d)) for d in m.group(0))
    return re.sub(r"\d+", rep, text)


def clean_spoken(name: str) -> str:
    name = name.replace("_", " ").replace("-", " ").replace("'", "")
    name = re.sub(r"[^A-Za-z0-9 ]+", " ", name)
    return re.sub(r"\s+", " ", _digits_to_words(name)).strip().lower()


@dataclass
class Parsed:
    command: Command
    slots: dict
    text: str
    needs_free_text: bool = False


class Engine:
    INLINE_SLOTS = 10000   # write every slot out in full

    def __init__(self, model=None, desktop: str = ""):
        self.vocab = Vocab(model)
        self.desktop = desktop
        self.lock = threading.RLock()
        self.rebuild()

    # ------------------------------------------------------------ build
    def rebuild(self):
        with self.lock:
            cfg = config.settings()
            aliases = config.aliases()
            self.apps = apps_mod.scan(self.desktop or None)
            v = self.vocab
            t: dict[str, SlotTable] = {k: SlotTable() for k in (
                "app", "n", "pct", "delay", "dir", "fanmode", "network", "device", "site",
                "routine", "dur", "keyname", "folder", "panel", "profile", "output")}
            for spoken, app_id in apps_mod.name_table(self.apps, aliases.get("apps", {})).items():
                t["app"].add(clean_spoken(spoken), app_id, v)
            for w, i in spoken_range(1, 10).items():
                t["n"].add(w, i, v)
            for w, i in spoken_range(0, 100).items():
                t["pct"].add(w, i, v)
            for w, i in spoken_range(1, 30).items():
                t["delay"].add(w, i, v)
            for d in ("left", "right", "up", "down"):
                t["dir"].add(d, d, v)
            for w, m in {"auto": "auto", "automatic": "auto", "normal": "auto", "full": "full",
                         "max": "full", "maximum": "full", "full speed": "full", "quiet": "quiet",
                         "silent": "quiet", "low": "quiet"}.items():
                t["fanmode"].add(w, m, v)
            for net in sy.saved_wifi():
                t["network"].add(clean_spoken(net), net, v)
            for spoken, net in aliases.get("networks", {}).items():
                t["network"].add(spoken, net, v)
            devs = sy.bt_devices()
            for name, mac in devs.items():
                t["device"].add(clean_spoken(name), mac, v)
                short = " ".join(clean_spoken(name).split()[:2])   # "realme buds"
                if short != clean_spoken(name) and len(short.split()) == 2:
                    t["device"].add(short, mac, v)
            for spoken, dev in aliases.get("devices", {}).items():
                t["device"].add(spoken, devs.get(dev, dev), v)
            for spoken, url in {**DEFAULT_SITES, **aliases.get("sites", {})}.items():
                t["site"].add(spoken, url, v)
            for key, r in config.routines().items():
                for phrase in r.get("phrases", [key.replace("_", " ")]):
                    t["routine"].add(phrase, key, v)
            self._durations(t["dur"])
            from .commands_more import FOLDERS
            from .desktops import GNOME_PANELS, HYPR_PANELS
            for spoken, key in FOLDERS.items():
                t["folder"].add(spoken, key, v)
            for spoken in {**GNOME_PANELS, **HYPR_PANELS}:
                t["panel"].add(spoken, spoken, v)
            for spoken, key in {"displays": "display", "screen": "display", "audio": "sound",
                                "battery": "power", "background": "wallpaper", "internet": "network",
                                "touchpad": "mouse", "applications": "apps"}.items():
                t["panel"].add(spoken, key, v)
            for spoken, prof in {"power saver": "power-saver", "power saving": "power-saver",
                                 "battery saver": "power-saver", "battery saving": "power-saver",
                                 "low power": "power-saver", "eco": "power-saver", "balanced": "balanced",
                                 "performance": "performance", "high performance": "performance",
                                 "turbo": "performance"}.items():
                t["profile"].add(spoken, prof, v)
            for spoken in ("laptop speakers", "laptop speaker", "speakers", "built in speakers",
                           "laptop", "computer speakers"):
                t["output"].add(spoken, "builtin:speakers", v)
            for spoken in ("headphone jack", "wired headphones", "laptop headphones"):
                t["output"].add(spoken, "builtin:headphones", v)
            for name, mac in devs.items():
                t["output"].add(clean_spoken(name), "bt:" + mac, v)
                short = " ".join(clean_spoken(name).split()[:2])
                if short != clean_spoken(name) and len(short.split()) == 2:
                    t["output"].add(short, "bt:" + mac, v)
            for spoken, dev in aliases.get("devices", {}).items():
                if dev in devs:
                    t["output"].add(spoken, "bt:" + devs[dev], v)
            for spoken, k in KEYNAMES.items():
                t["keyname"].add(spoken, k, v)
            self.tables = t

            self.compiled: list[tuple[Command, Template, "re.Pattern", "re.Pattern | None"]] = []
            for c in COMMANDS:
                for src in c.templates:
                    tp = Template(src)
                    if any(s != FREE_TEXT and not t[s].values for s in tp.slots):
                        continue  # e.g. no routines defined
                    rx = tp.regex(v, t)
                    loose = None
                    if tp.free_text:
                        loose = re.compile(rx.pattern.replace(" (?P<text>.+?)", "(?: (?P<text>.+?))?"))
                    self.compiled.append((c, tp, rx, loose))
            self.phrases = self._grammar_phrases()
            self.cfg = cfg

    def _durations(self, table: SlotTable):
        v = self.vocab
        for n in range(1, 91):
            w = to_words(n)
            table.add(f"{w} minute" if n == 1 else f"{w} minutes", n * 60, v)
            table.add(f"{w} second" if n == 1 else f"{w} seconds", n, v)
            if n > 1:   # "a five minute timer"
                table.add(f"{w} minute", n * 60, v)
                table.add(f"{w} second", n, v)
            table.add(f"{w} and a half minutes", n * 60 + 30, v)
        for n in range(1, 13):
            w = to_words(n)
            table.add(f"{w} hour" if n == 1 else f"{w} hours", n * 3600, v)
            if n > 1:
                table.add(f"{w} hour", n * 3600, v)
            table.add(f"{w} and a half hours", n * 3600 + 1800, v)
            for m in (10, 15, 20, 30, 40, 45):
                table.add(f"{w} hour {to_words(m)} minutes" if n == 1 else
                          f"{w} hours {to_words(m)} minutes", n * 3600 + m * 60, v)
        for phrase, s in {"a minute": 60, "half a minute": 30, "half an hour": 1800, "an hour": 3600,
                          "an hour and a half": 5400, "a second": 1, "a quarter of an hour": 900}.items():
            table.add(phrase, s, v)

    def _grammar_phrases(self) -> list[str]:
        """Phrase list for Vosk. Vosk lets phrases follow each other, so each
        template is cut at its slots and each slot value is listed once."""
        out: set[str] = set()
        # Small slot tables (workspace numbers, directions, fan modes) are
        # written out in full, so "workspace" must be followed by a number;
        # big ones (apps, percentages, durations) are cut out and listed once.
        mixed = {}
        for name, table in self.tables.items():
            if 0 < len(table.values) <= self.INLINE_SLOTS:
                mixed[name] = table
            else:
                mixed[name] = SlotTable({f"\x00{name}\x00": None})
        fuzzy: set[str] = set()
        for c, tp, _, _ in self.compiled:
            for phrase in tp.expand(self.vocab, mixed, limit=200000):
                if c.name not in NO_FUZZY and not tp.free_text and "\x00" not in phrase:
                    fuzzy.add(phrase)
                for piece in re.split(r"\x00\w+\x00|\[unk\]", phrase):
                    piece = piece.strip()
                    if piece:
                        out.add(piece)
            for s in tp.slots:
                if s != FREE_TEXT and len(self.tables[s].values) > self.INLINE_SLOTS:
                    out.update(self.tables[s].values)
        self.fuzzy = sorted(fuzzy)
        for f in FILLERS + ["and", "then", "and then", "after that"]:
            sp = self.vocab.spell_phrase(f)
            if sp:
                out.add(sp)
        return sorted(out)

    # ------------------------------------------------------------ parse
    def prepare(self, text: str) -> str:
        text = text.lower().replace("%", " percent").replace("wi-fi", "wifi")
        # Whisper writes separate commands as separate sentences.
        text = re.sub(r"[.!?;]+\s+(?=\w)", " and ", text)
        text = re.sub(r"\b(what|how|it|that|there|where|who)'s\b", r"\1 is", text)
        text = re.sub(r"\bi'm\b", "i am", text)
        # Workspace numbers as people (and Whisper) say them.
        for o, n in (("first", "one"), ("second", "two"), ("third", "three"), ("fourth", "four"),
                     ("fifth", "five"), ("sixth", "six"), ("seventh", "seven"), ("eighth", "eight"),
                     ("ninth", "nine"), ("tenth", "ten")):
            text = re.sub(rf"\b{o}\s+(workspace|desktop)\b", rf"\1 {n}", text)
            text = re.sub(rf"\b(workspace|desktop)\s+(number\s+)?{o}\b", rf"\1 {n}", text)
        # "workspace to" = two, "desktop for" = four, unless more words follow ("desktop for me").
        END = r"(?=\s*$|\s+(?:and|then|please|fedora|plus|also|after|thanks|thank)\b)"
        text = re.sub(r"\b(workspace|desktop)\s+(?:number\s+)?(to|too)\b" + END, r"\1 two", text)
        text = re.sub(r"\b(workspace|desktop)\s+(?:number\s+)?(for)\b" + END, r"\1 four", text)
        text = re.sub(r"\b(workspace|desktop)\s+(?:number\s+)?(won)\b", r"\1 one", text)
        text = re.sub(r"\b(workspace|desktop)\s+number\b", r"\1", text)
        text = normalize(_digits_to_words(text))
        words = []
        for w in text.split():
            words.append(self.vocab.spell(w) or w)
        text = " ".join(words)
        # "fedora X fedora Y" is two commands.
        # "fedora X fedora Y" is two commands: " fedora " is a separator (see
        # SEPARATORS), so it only splits when what comes before is a whole
        # command; inside typed text it stays a word.
        text = re.sub(r"\b(and|then) fedora\b", r"\1", text)
        text = re.sub(r"^(?:(?:and|then)\s+)+|(?:\s+(?:and|then|fedora))+$", "", text.strip())
        text = re.sub(r"\b(and )+(?=and\b)", "", text)          # "and and" -> "and"
        text = re.sub(r"\b(and|then) \1\b", r"\1", text)
        # Strip fillers and the wake word from both ends.
        changed = True
        while changed:
            changed = False
            for f in FILLERS_LONGEST_FIRST:
                if text.startswith(f + " "):
                    text = text[len(f) + 1:]
                    changed = True
                elif text.endswith(" " + f):
                    text = text[: -len(f) - 1]
                    changed = True
                if changed:
                    break       # start again from the longest ("would you mind" before "would you")
        # "(would you mind) closing this window" -> "close this window"
        first, _, rest = text.partition(" ")
        if first in GERUNDS:
            text = (GERUNDS[first] + " " + rest).strip()
        return "" if text in FILLERS and text not in ("thanks", "thank you") else text

    _lead: list | None = None
    _trail: list | None = None

    def _trims(self, text: str):
        """Shorter and shorter versions of one command piece, dropping polite
        and linking words one group at a time ("i want to see what is in my
        downloads" -> "what is in my downloads" -> ...)."""
        lead = self._lead or sorted(set(LEAD_WORDS + FILLERS), key=len, reverse=True)
        trail = self._trail or sorted(set(TRAIL_WORDS + FILLERS), key=len, reverse=True)
        self._lead, self._trail = lead, trail
        seen = {text}
        changed = True
        while changed and text:
            changed = False
            for f in trail:
                if text.endswith(" " + f):
                    text, changed = text[: -len(f) - 1], True
                    break
            if not changed:
                for f in lead:
                    if text.startswith(f + " "):
                        text, changed = text[len(f) + 1:], True
                        break
            for t in (text, self._ungerund(text)):
                if t and t not in seen:
                    seen.add(t)
                    yield t

    @staticmethod
    def _ungerund(text: str) -> str:
        first, _, rest = text.partition(" ")
        return (GERUNDS[first] + " " + rest).strip() if first in GERUNDS else text

    def _match_one(self, text: str, allow_partial_text=False) -> Parsed | None:
        p = self._match_raw(text, allow_partial_text)
        if p and not p.needs_free_text and FREE_TEXT not in p.slots:
            return p
        for t in self._trims(text):
            q = self._match_raw(t, allow_partial_text)
            if q and not q.needs_free_text:
                if p is None or FREE_TEXT not in q.slots:
                    return q
        return p

    def _match_raw(self, text: str, allow_partial_text=False) -> Parsed | None:
        best = None
        for c, tp, rx, loose in self.compiled:
            m = rx.fullmatch(" " + text)
            if m:
                slots = {k: self._slot_value(k, v) for k, v in m.groupdict().items() if v is not None}
                if c.check and not c.check(slots):
                    continue
                p = Parsed(c, slots, text)
                # Prefer templates without free text (more specific).
                if not tp.free_text:
                    return p
                best = best or p
            elif allow_partial_text and loose is not None:
                m = loose.fullmatch(" " + text)
                if m and not m.group("text"):
                    slots = {k: self._slot_value(k, v) for k, v in m.groupdict().items() if v is not None}
                    best = best or Parsed(c, slots, text, needs_free_text=True)
        return best

    def _slot_value(self, name, spoken):
        if name == FREE_TEXT:
            return spoken
        return self.tables[name].values.get(spoken, spoken)

    def parse(self, text: str, allow_partial_text=False) -> list[Parsed] | None:
        text = self.prepare(text)
        if not text:
            return None
        with self.lock:
            out = self._parse(text, allow_partial_text, depth=0)
        if out:
            # Whisper sometimes repeats itself ("close this window. close this
            # window."): the same command twice in a row runs once.
            dedup = [out[0]]
            for p in out[1:]:
                if (p.command.name, p.slots) != (dedup[-1].command.name, dedup[-1].slots):
                    dedup.append(p)
            out = dedup
        return out

    def _parse(self, text, allow_partial_text, depth):
        one = self._match_one(text, allow_partial_text)
        if one and not one.needs_free_text and FREE_TEXT not in one.slots:
            return [one]
        if depth < 3:
            # Split at a separator where every part is a command. First look
            # for a plain first part, then allow a free-text one ("play some
            # jazz and lock the screen", "open games folder and mute"); two
            # free-text parts in a row stay one ("search for rock and roll").
            for free_left_ok in (False, True):
                for sep in SEPARATORS:
                    start = 0
                    while (i := text.find(sep, start)) > 0:
                        start = i + 1
                        left = self._match_one(text[:i])
                        if not left or left.needs_free_text or (FREE_TEXT in left.slots and not free_left_ok):
                            continue
                        rest = self._parse(text[i + len(sep):], allow_partial_text, depth + 1)
                        free_rest = any(FREE_TEXT in r.slots for r in (rest or []))
                        # Two free-text parts only when nothing fits the whole.
                        if rest and not any(r.needs_free_text for r in rest) \
                                and not (FREE_TEXT in left.slots and free_rest and one is not None):
                            return [left] + rest
        return [one] if one else None

    def parse_loose(self, text: str) -> list[Parsed] | None:
        """For Whisper text: also find a command after a few stray words
        ("so, there, close this window"), and accept a near-miss of a
        harmless command ("open fails" -> "open files")."""
        p = self.parse(text)
        if p and not any(x.needs_free_text for x in p):
            return p
        words = self.prepare(text).split()
        for k in range(1, min(4, len(words))):
            p = self.parse(" ".join(words[k:]))
            # "excel the shutdown" must not become "shutdown".
            if p and not any(x.needs_free_text or x.command.name in DANGEROUS or x.command.name in NO_FUZZY
                             for x in p):
                return p
        cleaned = " ".join(words)
        if len(words) >= 3:
            import difflib
            m = difflib.get_close_matches(cleaned, self.fuzzy, n=1, cutoff=0.84)
            if m:
                p = self.parse(m[0])
                # A guess may fix a word ("open fails"), never add a number
                # nobody said ("set the volume" -> "set the volume to two").
                if p and any(k in ("pct", "n", "dur", "delay") for x in p for k in x.slots):
                    p = None
                if p and any(x.command.name in DANGEROUS for x in p):
                    p = None
                if p:
                    for x in p:
                        x.text = f"{m[0]} (from “{cleaned}”)"
                    return p
        return None

    def is_prefix(self, text: str) -> bool:
        """Is this the start of a longer command ("set the volume", "move this to")?"""
        import bisect
        t = self.prepare(text)
        if not t:
            return False
        i = bisect.bisect_left(self.fuzzy, t + " ")
        return i < len(self.fuzzy) and self.fuzzy[i].startswith(t + " ")

    def needs_free_text(self, text: str) -> bool:
        p = self.parse(text, allow_partial_text=True)
        return bool(p and any(x.needs_free_text for x in p))

    # ------------------------------------------------------------ execute
    def run_text(self, text: str, ctx, from_routine=False) -> list[Result]:
        parsed = self.parse(text)
        if not parsed:
            raise Fail("I didn't catch that")
        return self.run_parsed(parsed, ctx, from_routine)

    def run_parsed(self, parsed: list[Parsed], ctx, from_routine=False) -> list[Result]:
        results = []
        for i, p in enumerate(parsed):
            if from_routine and p.command.name in ("routine", "logout", "reboot", "poweroff"):
                ctx.log(f"routine step {p.text!r} skipped: not allowed inside routines")
                continue
            ctx.chained_next = i < len(parsed) - 1
            ctx.heard = p.text
            results.append(self.execute_one(p.command, p.slots, ctx))
            if not results[-1].ok:
                break
        return results

    def execute_one(self, command: Command, slots: dict, ctx) -> Result:
        slots = _running_browser(slots, ctx)
        try:
            r = command.func(ctx, **slots)
        except Fail as e:
            return Result(ok=False, show=str(e).lower(), say=str(e) + ".")
        except Unsupported as e:
            return Result(ok=False, show=str(e).lower(), say=str(e) + ".")
        except Exception as e:  # report, never crash the daemon
            ctx.log(f"{command.name} failed: {e!r}")
            return Result(ok=False, show=f"{command.name.replace('_', ' ')} failed", say="That didn't work.")
        if command.name not in NO_MEMORY:
            ctx.last_command = (command, slots)
        if r.undo:
            ctx.undo_stack.append((command.name, r.undo))
            del ctx.undo_stack[:-20]
        if r.adjust:
            ctx.last_adjust = r.adjust
        elif command.name not in ("more", "less", "again"):
            ctx.last_adjust = None
        return r

    # ------------------------------------------------------------ misc
    def punctuate(self, text: str) -> str:
        out = " " + text + " "
        for spoken, mark in PUNCT:
            out = re.sub(rf"\s*\b{spoken}\b[.,]?\s*", mark + (" " if mark not in "\n" else ""), out,
                         flags=re.I)
        out = re.sub(r" +", " ", out).strip(" ")
        return out

    def add_alias(self, name: str, app_id: str):
        path = config.CONFIG_DIR / "aliases.toml"
        config.CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        lines = path.read_text().splitlines() if path.exists() else []
        if "[apps]" not in lines:
            lines += ["", "[apps]"]
        idx = lines.index("[apps]") + 1
        lines.insert(idx, f'"{name}" = "{app_id.removesuffix(".desktop")}"')
        path.write_text("\n".join(lines).strip() + "\n")
        self.rebuild()

    def help_text(self) -> str:
        groups: dict[str, list[str]] = {}
        for c in COMMANDS:
            if c.help:
                groups.setdefault(c.group, []).append(c.help)
        order = ["apps", "windows", "workspaces", "volume", "brightness", "media", "network",
                 "screenshots", "power", "system", "info", "files", "timers", "typing", "keys", "routines", "assistant"]
        import textwrap
        lines = []
        for g in order:
            if g in groups:
                lines += textwrap.wrap(" · ".join(groups[g]), width=100, initial_indent=f"{g:<12} ",
                                       subsequent_indent=" " * 13, break_on_hyphens=False)
        return "\n".join(lines)


@dataclass
class Ctx:
    """State shared by commands during one daemon (or CLI) run."""
    engine: Engine
    desk: object
    feedback: object
    timers: object
    cfg: dict
    confirm: Callable[[str], bool]
    countdown: Callable[[str], bool]
    set_mode: Callable[[str], None]
    set_speak: Callable[[str], None]
    start_dictation: Callable[[], None]
    log: Callable[[str], None]
    post: Callable | None = None         # run a function on the daemon's main loop
    it: str = ""
    heard: str = ""
    chained_next: bool = False
    last_command: tuple | None = None
    last_adjust: tuple | None = None
    undo_stack: list = field(default_factory=list)
    brain: object = None
    last_show: str = ""
    last_heard: str = ""

    @property
    def apps(self):
        return self.engine.apps

    def after(self, fn, delay: float):
        threading.Timer(delay, fn).start()
