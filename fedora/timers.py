"""Timers and reminders that survive a restart of the assistant."""
from __future__ import annotations

import json
import threading
import time
import uuid

from . import config

FILE = config.STATE_DIR / "timers.json"


class Timers:
    def __init__(self, on_fire):
        self.on_fire = on_fire          # on_fire(text, late_seconds)
        self.items: dict[str, dict] = {}
        self._threads: dict[str, threading.Timer] = {}
        self._lock = threading.Lock()

    def load(self):
        try:
            data = json.loads(FILE.read_text())
        except (OSError, ValueError):
            data = []
        now = time.time()
        for it in data:
            if it["end"] <= now:
                # Went off while the assistant was not running.
                threading.Timer(3, self.on_fire, (it.get("text", ""), now - it["end"])).start()
            else:
                self._arm(it)

    def _save(self):
        config.STATE_DIR.mkdir(parents=True, exist_ok=True)
        FILE.write_text(json.dumps(list(self.items.values())))

    def _arm(self, it):
        t = threading.Timer(max(0, it["end"] - time.time()), self._fire, (it["id"],))
        t.daemon = True
        self.items[it["id"]] = it
        self._threads[it["id"]] = t
        t.start()

    def _fire(self, tid):
        with self._lock:
            it = self.items.pop(tid, None)
            self._threads.pop(tid, None)
            self._save()
        if it:
            self.on_fire(it.get("text", ""), 0)

    def add(self, seconds: int, text: str):
        with self._lock:
            self._arm({"id": uuid.uuid4().hex[:8], "end": time.time() + seconds, "text": text})
            self._save()

    def cancel_all(self) -> int:
        with self._lock:
            n = len(self.items)
            for t in self._threads.values():
                t.cancel()
            self.items.clear()
            self._threads.clear()
            self._save()
            return n

    def left(self) -> float | None:
        if not self.items:
            return None
        return min(it["end"] for it in self.items.values()) - time.time()
