"""Whisper (faster-whisper, int8 on CPU) for free text: dictation, search,
reminders, and a second opinion when Vosk is unsure. Loaded on first use,
unloaded after a minute of not being used, so it costs no memory normally."""
from __future__ import annotations

import threading
import time

from . import config


MIN_LOGPROB = -0.75
MAX_NO_SPEECH = 0.5


class Whisper:
    def __init__(self, model_name: str = "base.en", idle_unload: float = 60.0):
        self.model_name = model_name
        self.idle_unload = idle_unload
        self._model = None
        self._last = 0.0
        self._lock = threading.Lock()
        self._timer: threading.Timer | None = None

    def available(self) -> bool:
        try:
            import faster_whisper  # noqa: F401
        except ImportError:
            return False
        return (config.MODELS / "whisper" / self.model_name).exists()

    def _load(self):
        if self._model is None:
            from faster_whisper import WhisperModel
            self._model = WhisperModel(str(config.MODELS / "whisper" / self.model_name),
                                       device="cpu", compute_type="int8", cpu_threads=8)
        return self._model

    def _schedule_unload(self):
        if self._timer:
            self._timer.cancel()
        self._timer = threading.Timer(self.idle_unload, self._unload)
        self._timer.daemon = True
        self._timer.start()

    def _unload(self):
        with self._lock:
            if time.time() - self._last >= self.idle_unload - 1:
                self._model = None

    def preload(self):
        threading.Thread(target=lambda: (self._lock.acquire(), self._load(), self._lock.release()),
                         daemon=True).start()

    def transcribe(self, pcm16: bytes, prompt: str = "", max_seconds: int = 10) -> str:
        import numpy as np
        audio = np.frombuffer(pcm16, dtype=np.int16).astype(np.float32) / 32768.0
        if len(audio) < 1600:
            return ""
        audio = audio[-max_seconds * 16000:]   # a command is short; keep it fast
        with self._lock:
            model = self._load()
            segments, _ = model.transcribe(
                audio, language="en", beam_size=1, vad_filter=True,
                initial_prompt=prompt or None, condition_on_previous_text=False,
                without_timestamps=True, max_new_tokens=80)
            kept, self.last_stats = [], []
            for seg in segments:
                self.last_stats.append((round(seg.avg_logprob, 2), round(seg.no_speech_prob, 2)))
                # Real commands score avg_logprob >= -0.4 and no_speech <= 0.05
                # on this voice; music with singing scores far lower.
                if seg.avg_logprob >= MIN_LOGPROB and seg.no_speech_prob <= MAX_NO_SPEECH:
                    kept.append(seg.text.strip())
            text = " ".join(kept).strip()
            self._last = time.time()
        self._schedule_unload()
        return text
