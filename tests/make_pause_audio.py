"""Make a spoken test recording with pauses inside sentences (Piper voice),
for tests/replay.py:

  python tests/make_pause_audio.py /path/out.wav
"""
import glob
import io
import subprocess
import sys
import wave
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from fedora import config  # noqa: E402

try:
    from piper_tts import PiperVoice
except ImportError:
    from piper import PiperVoice

SCENES = [  # text, or a pause in seconds
    ["Fedora.", 0.6, "set the volume", 1.9, "to thirty", 3.0],
    ["Fedora.", 0.6, "move this", 1.8, "to workspace two", 3.0],
    ["Fedora.", 0.8, "set the volume", 1.1, "to forty", 3.0],
    ["Fedora,", 0.4, "move brave", 1.3, "to workspace three", 3.0],
    ["Fedora", 0.5, "open files", 0.9, "and then", 1.2, "take a screenshot", 3.0],
    ["Fedora.", 0.7, "what's the weather", 3.5],
    ["Fedora.", 0.6, "turn the brightness up a little bit please and also", 1.0, "mute the sound", 4.0],
]
EXPECT = 7


def main():
    voice = PiperVoice.load(sorted(glob.glob(str(config.MODELS / "piper" / "*.onnx")))[0])

    def say(text):
        b = io.BytesIO()
        with wave.open(b, "wb") as w:
            voice.synthesize_wav(text, w)
        return subprocess.run(["sox", "-t", "wav", "-", "-r", "16000", "-c", "1", "-b", "16", "-t", "raw", "-"],
                              input=b.getvalue(), capture_output=True).stdout

    data = b"\0\0" * 16000
    for scene in SCENES:
        for x in scene:
            data += b"\0\0" * int(16000 * x) if isinstance(x, float) else say(x)
    with wave.open(sys.argv[1], "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(16000), w.writeframes(data)
    print(f"{len(data) / 32000:.0f} s, {len(SCENES)} commands")


if __name__ == "__main__":
    main()
