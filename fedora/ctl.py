"""fedora-ctl: talk to the running Fedora voice assistant.

  fedora-ctl listen                 push to talk (bind this to a key)
  fedora-ctl say "volume 40"        run a command as if spoken (--yes skips confirmations)
  fedora-ctl parse "open chrome"    show what a sentence means, do nothing
  fedora-ctl mode auto|wake|ptt|off|cycle
  fedora-ctl status | reload | help
  fedora-ctl brain on|off|status    smart mode (the language model; off frees ~1.5 GB)
  fedora-ctl selftest               try every safe command on this desktop
  fedora-ctl calibrate [--apply]    measure your mic and suggest its input level
  fedora-ctl accent-test            compare the speech models on your voice
"""
from __future__ import annotations

import json
import socket
import sys

from . import config


def request(payload: dict, timeout: float = 130) -> dict:
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.settimeout(timeout)
    s.connect(str(config.SOCKET))
    s.sendall((json.dumps(payload) + "\n").encode())
    data = b""
    while not data.endswith(b"\n"):
        part = s.recv(65536)
        if not part:
            break
        data += part
    return json.loads(data or b"{}")


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__.strip())
        return 0
    cmd, rest = argv[0], argv[1:]
    if cmd in ("selftest", "calibrate", "accent-test"):
        from . import tools
        return getattr(tools, cmd.replace("-", "_"))(rest)
    yes = "--yes" in rest
    rest = [r for r in rest if r != "--yes"]
    payload = {"cmd": cmd}
    if cmd in ("say", "parse"):
        payload["text"] = " ".join(rest)
    elif cmd == "mode":
        payload["mode"] = rest[0] if rest else "--refresh"
    elif cmd == "brain":
        payload["state"] = rest[0] if rest else "status"
    elif cmd == "help":
        payload = {"cmd": "say", "text": "help"}
    if yes:
        payload["yes"] = True
    try:
        out = request(payload)
    except (FileNotFoundError, ConnectionRefusedError):
        if cmd == "mode" and payload.get("mode") == "--refresh":
            return 0
        print("Fedora is not running. Start it: systemctl --user start fedora-assistant", file=sys.stderr)
        return 2
    print(json.dumps(out, indent=2, ensure_ascii=False))
    return 0 if out.get("ok", True) else 1


if __name__ == "__main__":
    sys.exit(main())
