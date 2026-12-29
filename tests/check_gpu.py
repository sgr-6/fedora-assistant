"""Check how smart mode chooses between the CPU and the GPU (brain_gpu).

  python tests/check_gpu.py

Uses stand-in llama-server scripts, so it needs no model, no GPU and no
llama.cpp: one lists no devices (a CPU-only build), one lists an Intel and an
NVIDIA GPU (a Vulkan build on a hybrid laptop), and can crash when asked to
use a GPU.
"""
from __future__ import annotations

import os
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import fedora.brain as B  # noqa: E402

B.PORT = 8765   # Fedora itself may be using 8763

GPU_BUILD = """#!/bin/sh
if [ "$1" = "--list-devices" ]; then
  echo "Available devices:"
  echo "  Vulkan0: Intel(R) Graphics (15880 MiB, 14000 MiB free)"
  echo "  Vulkan1: NVIDIA GeForce RTX 3050 Laptop GPU (4096 MiB, 3900 MiB free)"
  exit 0
fi
echo "$* | CUDA=${CUDA_VISIBLE_DEVICES-unset}" >> "$FAKE_LOG"
case " $* " in *" --device none "*) ;; *) [ -n "$FAKE_GPU_CRASH" ] && exit 3 ;; esac
exec sleep 30
"""
CPU_BUILD = """#!/bin/sh
[ "$1" = "--list-devices" ] && { echo "Available devices:"; exit 0; }
exec sleep 30
"""

failures = 0


def check(name: str, ok) -> None:
    global failures
    print(("✓ " if ok else "✗ ") + name)
    failures += 0 if ok else 1


def brain(server: Path, gpu: str, log=None, **kw) -> B.Brain:
    b = B.Brain(log=log or (lambda *a: None), model="/models/test.gguf", server=str(server), gpu=gpu, **kw)
    b.enabled = True
    b.available = lambda: (True, "")
    b._ask = lambda *a, **k: {}      # no real model behind the stand-ins
    return b


def launches(log: Path) -> list[str]:
    return log.read_text().splitlines()


def main() -> int:
    tmp = Path(tempfile.mkdtemp(prefix="fedora-gpu-"))
    gpu_build, cpu_build, log = tmp / "gpu-llama-server", tmp / "cpu-llama-server", tmp / "launches.log"
    for path, text in ((gpu_build, GPU_BUILD), (cpu_build, CPU_BUILD)):
        path.write_text(text)
        path.chmod(0o755)
    os.environ["FAKE_LOG"] = str(log)
    for var in ("CUDA_VISIBLE_DEVICES", "GGML_VK_VISIBLE_DEVICES", "FAKE_GPU_CRASH"):
        os.environ.pop(var, None)

    # off (the default): CPU, GPUs hidden, the build is never even asked.
    b = brain(gpu_build, "off")
    cmd, env = b.command(b.wanted_device())
    check("off: runs on the CPU (-ngl 0 --device none)", cmd[cmd.index("-ngl") + 1] == "0"
          and cmd[cmd.index("--device") + 1] == "none")
    check("off: GPUs hidden from llama.cpp", env["CUDA_VISIBLE_DEVICES"] == "" and env["GGML_VK_VISIBLE_DEVICES"] == "")
    check("off: does not query the GPU", b._devices == {})
    check("unknown brain_gpu value means off", B.Brain(gpu="maybe").gpu == "off")

    # on: offloads to the NVIDIA GPU, not the integrated one.
    b = brain(gpu_build, "on")
    dev = b.wanted_device()
    cmd, env = b.command(dev)
    check("on: picks the NVIDIA GPU over the Intel one", dev is not None and dev[0] == "Vulkan1")
    check("on: all layers on the GPU (-ngl 99 --device Vulkan1)", cmd[cmd.index("-ngl") + 1] == "99"
          and cmd[cmd.index("--device") + 1] == "Vulkan1")
    check("on: GPUs visible to llama.cpp", "CUDA_VISIBLE_DEVICES" not in env)
    b.device = dev
    check("on: status names the GPU", b.where() == "the GPU (NVIDIA GeForce RTX 3050 Laptop GPU)")
    c2, _ = brain(gpu_build, "on", gpu_layers=20).command(dev)
    check("brain_gpu_layers sets -ngl", c2[c2.index("-ngl") + 1] == "20")

    # on, but the build has no GPU backend: CPU.
    msgs: list[str] = []
    b = brain(cpu_build, "on", log=msgs.append)
    check("on + CPU-only build: falls back to the CPU", b.wanted_device() is None
          and any("using the CPU" in m for m in msgs))

    # ac: GPU on AC power, CPU on battery, switching live.
    b = brain(gpu_build, "ac")
    check("ac + plugged in: GPU", (b.wanted_device(True) or ("",))[0] == "Vulkan1")
    check("ac + on battery: CPU", b.wanted_device(False) is None)
    log.write_text("")
    b.start(on_ac=True)
    time.sleep(0.3)
    b.power_changed(False)
    time.sleep(0.3)
    on_battery = b.device
    b.power_changed(True)
    time.sleep(0.3)
    b.stop()
    runs = launches(log)
    check("ac: unplug moves the model to the CPU, plugging in moves it back",
          on_battery is None and len(runs) == 3 and "--device Vulkan1" in runs[0]
          and "--device none" in runs[1] and runs[1].endswith("CUDA=") and "--device Vulkan1" in runs[2])

    # The GPU start crashes (no video memory, driver mismatch…): CPU, and it stays there.
    log.write_text("")
    os.environ["FAKE_GPU_CRASH"] = "1"
    msgs = []
    b = brain(gpu_build, "on", log=msgs.append)
    b.start()
    for _ in range(40):
        if len(launches(log)) >= 2:
            break
        time.sleep(0.1)
    time.sleep(0.3)
    runs = launches(log)
    check("GPU crash: restarted on the CPU", b.device is None and len(runs) == 2
          and "--device none" in runs[1] and b.proc is not None and b.proc.poll() is None)
    b.stop()
    b.start()
    time.sleep(0.3)
    check("after a GPU crash it stays on the CPU", b.device is None)
    b.stop()

    print(f"\n{'all right' if not failures else f'{failures} wrong'}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
