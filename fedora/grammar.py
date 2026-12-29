"""Phrase templates shared by the speech grammar and the text parser.

A template is a small pattern language:
    words            literal words
    (a|b c)          one of the alternatives
    [a b]            optional
    {slot}           a slot filled from a value table (apps, numbers, ...)
    {text}           free text (Vosk hears it as [unk]; Whisper fills it in)

The same template is expanded into every phrase the recogniser may hear
(Vosk grammar) and compiled into a regex that turns recognised text back
into an intent and slot values. Words the speech model does not know are
rewritten into words it does know ("fullscreen" -> "full screen"); phrases
that still contain unknown words are left out of the grammar.
"""
from __future__ import annotations

import itertools
import re
from dataclasses import dataclass, field

FREE_TEXT = "text"


# ---------------------------------------------------------------- template AST
@dataclass
class Word:
    w: str


@dataclass
class Slot:
    name: str


@dataclass
class Seq:
    items: list


@dataclass
class Alt:
    options: list  # list[Seq]
    optional: bool = False


def _tokenize(src: str):
    return re.findall(r"\(|\)|\[|\]|\||\{[a-z_]+\}|[^\s()\[\]|{}]+", src)


def parse_template(src: str) -> Seq:
    toks = _tokenize(src.lower())
    pos = 0

    def seq(stop):
        nonlocal pos
        alts, cur = [], []
        while pos < len(toks) and toks[pos] not in stop:
            t = toks[pos]
            pos += 1
            if t == "|":
                alts.append(Seq(cur))
                cur = []
            elif t in "([":
                close = ")" if t == "(" else "]"
                inner = seq({close})
                if pos >= len(toks) or toks[pos] != close:
                    raise ValueError(f"unbalanced {t} in {src!r}")
                pos += 1
                inner.optional = t == "["
                cur.append(inner)
            elif t.startswith("{"):
                cur.append(Slot(t[1:-1]))
            else:
                cur.append(Word(t))
        alts.append(Seq(cur))
        return Alt(alts)

    top = seq(set())
    if pos != len(toks):
        raise ValueError(f"unbalanced brackets in {src!r}")
    return Seq([top])


# ---------------------------------------------------------------- vocabulary
class Vocab:
    """Knows which words the speech model has, and respells unknown ones."""

    # Hand respellings tried before automatic splitting.
    RESPELL = {
        "fullscreen": ["full screen"],
        "unmute": ["un mute", "unmute"],
        "logout": ["log out"],
        "wifi": ["wi fi", "why fi", "wireless"],
        "libreoffice": ["libre office", "office"],
        "github": ["git hub"],
        "hyprland": ["hyper land"],
        "bluetooth": ["blue tooth"],
        "firefox": ["fire fox"],
        "youtube": ["you tube"],
        "screenshot": ["screen shot"],
        "vscode": ["vs code", "v s code", "visual studio code"],
        "nautilus": ["files"],
        "obsidian": ["obsidian"],
    }

    def __init__(self, model=None):
        self.model = model
        self._cache: dict[str, str | None] = {}

    def known(self, word: str) -> bool:
        if self.model is None:
            return True
        return self.model.vosk_model_find_word(word) >= 0

    def _split(self, word: str) -> str | None:
        # Greedy longest-prefix split into known words, at most 3 pieces.
        n = len(word)
        best = None

        def rec(i, parts):
            nonlocal best
            if i == n:
                if best is None or len(parts) < len(best):
                    best = list(parts)
                return
            if len(parts) >= 3:
                return
            for j in range(n, i + 1, -1):
                piece = word[i:j]
                if len(piece) >= 2 and self.known(piece):
                    rec(j, parts + [piece])
                    if best is not None and len(best) <= len(parts) + 1:
                        return

        rec(0, [])
        return " ".join(best) if best else None

    def spell(self, word: str) -> str | None:
        """Spoken form of one written word, or None if it cannot be said."""
        if word in self._cache:
            return self._cache[word]
        out = None
        if word == "[unk]" or self.known(word):
            out = word
        else:
            for alt in self.RESPELL.get(word, []):
                if all(self.known(p) for p in alt.split()):
                    out = alt
                    break
            if out is None and word.isalpha():
                out = self._split(word)
        self._cache[word] = out
        return out

    def spell_phrase(self, phrase: str) -> str | None:
        words = []
        for w in re.sub(r"[^a-z0-9' ]+", " ", phrase.lower()).split():
            s = self.spell(w)
            if s is None:
                return None
            words.append(s)
        return " ".join(words) if words else None


# ---------------------------------------------------------------- slot tables
@dataclass
class SlotTable:
    """Spoken phrase -> value. Built per vocabulary so phrases are sayable."""
    values: dict[str, object] = field(default_factory=dict)

    def add(self, phrase: str, value, vocab: Vocab):
        sp = vocab.spell_phrase(phrase)
        if sp and sp not in self.values:
            self.values[sp] = value

    def regex(self) -> str:
        keys = sorted(self.values, key=len, reverse=True)
        return "|".join(re.escape(k) for k in keys) or "(?!)"


# ---------------------------------------------------------------- compile
class Template:
    def __init__(self, src: str):
        self.src = src
        self.ast = parse_template(src)
        self.slots = sorted({m for m in re.findall(r"\{([a-z_]+)\}", src)})
        self.free_text = FREE_TEXT in self.slots

    def regex(self, vocab: Vocab, tables: dict[str, SlotTable]) -> re.Pattern:
        """Regex to fullmatch against ' ' + normalized text (every token
        carries its own leading space, so optional parts need no care)."""
        used = set()

        def node(n):
            if isinstance(n, Word):
                sp = vocab.spell(n.w)
                return " " + re.escape(sp) if sp else "(?!)"
            if isinstance(n, Slot):
                body = ".+?" if n.name == FREE_TEXT else tables[n.name].regex()
                if n.name in used:
                    return f" (?:{body})"
                used.add(n.name)
                return f" (?P<{n.name}>{body})"
            if isinstance(n, Seq):
                return "".join(node(i) for i in n.items)
            if isinstance(n, Alt):
                body = "|".join(node(o) for o in n.options)
                return f"(?:{body})?" if n.optional else f"(?:{body})"
            raise TypeError(n)

        return re.compile(node(self.ast))

    def expand(self, vocab: Vocab, tables: dict[str, SlotTable], limit=20000) -> list[str]:
        def node(n) -> list[list[str]]:
            if isinstance(n, Word):
                sp = vocab.spell(n.w)
                return [[sp]] if sp else []
            if isinstance(n, Slot):
                if n.name == FREE_TEXT:
                    return [["[unk]"]]
                return [[k] for k in tables[n.name].values]
            if isinstance(n, Seq):
                out = [[]]
                for item in n.items:
                    opts = node(item)
                    out = [a + b for a, b in itertools.product(out, opts)]
                    if len(out) > limit:
                        raise ValueError(f"template too large: {self.src}")
                return out
            if isinstance(n, Alt):
                out = []
                for o in n.options:
                    out.extend(node(o))
                if n.optional:
                    out.append([])
                return out
            raise TypeError(n)

        return [" ".join(p) for p in node(self.ast) if p]


def normalize(text: str) -> str:
    text = text.lower().replace("[unk]", " ")
    text = re.sub(r"[^a-z0-9' ]+", " ", text)
    return re.sub(r"\s+", " ", text).strip()
