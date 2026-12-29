#!/usr/bin/env bash
# Install the Fedora offline voice assistant for this user. No sudo.
#   ./install.sh              everything (GNOME + Hyprland parts)
#   ./install.sh --no-hyprland
# Safe to run again: it only adds what is missing.
set -euo pipefail

REPO="$(cd "$(dirname "$0")" && pwd)"
DATA="${XDG_DATA_HOME:-$HOME/.local/share}/fedora-assistant"
CONF="${XDG_CONFIG_HOME:-$HOME/.config}/fedora-assistant"
MODELS="$DATA/models"
VENV="$DATA/venv"
UNIT_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"
EXT_UUID="fedora-voice@sagar.local"
EXT_DIR="$HOME/.local/share/gnome-shell/extensions"
KEY_PATH="/org/gnome/settings-daemon/plugins/media-keys/custom-keybindings/fedora-listen/"
HYPR=1
[[ "${1:-}" == "--no-hyprland" ]] && HYPR=0

say() { printf '\033[1m==> %s\033[0m\n' "$*"; }

say "Checking tools"
for t in pw-record pw-play wpctl pactl brightnessctl nmcli bluetoothctl playerctl gdbus gsettings uv curl unzip; do
  command -v "$t" >/dev/null || { echo "missing: $t"; exit 1; }
done

say "Python 3.12 environment ($VENV)"
uv python install 3.12 >/dev/null
[[ -x "$VENV/bin/python" ]] || uv venv --python 3.12 "$VENV" >/dev/null
VIRTUAL_ENV="$VENV" uv pip install --quiet vosk numpy jeepney piper-tts faster-whisper ytmusicapi

say "Speech models ($MODELS)"
mkdir -p "$MODELS/piper" "$MODELS/whisper"
for m in vosk-model-small-en-us-0.15; do
  if [[ ! -d "$MODELS/$m" ]]; then
    curl -sSfL -o "$MODELS/$m.zip" "https://alphacephei.com/vosk/models/$m.zip"
    unzip -q "$MODELS/$m.zip" -d "$MODELS" && rm "$MODELS/$m.zip"
  fi
done
V=en_US-lessac-medium
for f in "$V.onnx" "$V.onnx.json"; do
  [[ -f "$MODELS/piper/$f" ]] || curl -sSfL -o "$MODELS/piper/$f" \
    "https://huggingface.co/rhasspy/piper-voices/resolve/main/en/en_US/lessac/medium/$f"
done
if [[ ! -f "$MODELS/whisper/base.en/model.bin" ]]; then
  "$VENV/bin/python" -I -c "from huggingface_hub import snapshot_download as d; d('Systran/faster-whisper-base.en', local_dir='$MODELS/whisper/base.en')" >/dev/null
fi

say "Chimes"
"$VENV/bin/python" -c "import sys; sys.path.insert(0, '$REPO'); from fedora.feedback import make_chimes; make_chimes()"

say "Settings ($CONF) — existing files are kept"
mkdir -p "$CONF"
for f in config.toml aliases.toml routines.toml; do
  [[ -f "$CONF/$f" ]] || cp "$REPO/config/$f" "$CONF/$f"
done

say "Command: ~/.local/bin/fedora-ctl"
mkdir -p "$HOME/.local/bin"
ln -sfn "$REPO/bin/fedora-ctl" "$HOME/.local/bin/fedora-ctl"

say "GNOME extension $EXT_UUID (loads after you log out and in once)"
mkdir -p "$EXT_DIR"
ln -sfn "$REPO/gnome-extension/$EXT_UUID" "$EXT_DIR/$EXT_UUID"
cur=$(gsettings get org.gnome.shell enabled-extensions)
if [[ "$cur" != *"$EXT_UUID"* ]]; then
  gsettings set org.gnome.shell enabled-extensions \
    "$(python3 -c "import ast,sys; l=ast.literal_eval(sys.argv[1].replace('@as ','')); l.append(sys.argv[2]); print(l)" "$cur" "$EXT_UUID")"
fi

say "GNOME push-to-talk shortcut: Super+Alt+Space"
keys=$(gsettings get org.gnome.settings-daemon.plugins.media-keys custom-keybindings)
if [[ "$keys" != *"$KEY_PATH"* ]]; then
  gsettings set org.gnome.settings-daemon.plugins.media-keys custom-keybindings \
    "$(python3 -c "import ast,sys; l=ast.literal_eval(sys.argv[1].replace('@as ','')); l.append(sys.argv[2]); print(l)" "$keys" "$KEY_PATH")"
fi
S="org.gnome.settings-daemon.plugins.media-keys.custom-keybinding:$KEY_PATH"
gsettings set "$S" name 'Fedora: push to talk'
gsettings set "$S" command "$HOME/.local/bin/fedora-ctl listen"
gsettings set "$S" binding '<Super><Alt>space'

if (( HYPR )) && [[ -d "$HOME/.config/hypr" ]]; then
  "$REPO/hyprland/install-hyprland.sh"
fi

say "Service: fedora-assistant.service (systemd user)"
mkdir -p "$UNIT_DIR"
ln -sfn "$REPO/systemd/fedora-assistant.service" "$UNIT_DIR/fedora-assistant.service"
systemctl --user daemon-reload
systemctl --user enable fedora-assistant.service >/dev/null 2>&1
systemctl --user restart fedora-assistant.service || true

say "Done. Say “Fedora, help”, or press Super+Alt+Space and speak."
