#!/usr/bin/env bash
# Remove the Fedora voice assistant. Lists everything first and asks.
# The source folder (~/Projects/fedora-assistant) is kept.
#   ./uninstall.sh [--keep-settings]
set -uo pipefail

REPO="$(cd "$(dirname "$0")" && pwd)"
DATA="${XDG_DATA_HOME:-$HOME/.local/share}/fedora-assistant"
CONF="${XDG_CONFIG_HOME:-$HOME/.config}/fedora-assistant"
STATE="${XDG_STATE_HOME:-$HOME/.local/state}/fedora-assistant"
UNIT="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user/fedora-assistant.service"
EXT_UUID="fedora-voice@sagar.local"
EXT_LINK="$HOME/.local/share/gnome-shell/extensions/$EXT_UUID"
KEY_PATH="/org/gnome/settings-daemon/plugins/media-keys/custom-keybindings/fedora-listen/"
KEEP_SETTINGS=0
[[ "${1:-}" == "--keep-settings" ]] && KEEP_SETTINGS=1

cat <<EOF
This removes:
  - service      $UNIT (stopped and disabled)
  - command      $HOME/.local/bin/fedora-ctl
  - GNOME        extension link $EXT_LINK, its entry in enabled-extensions,
                 and the Super+Alt+Space shortcut
  - Hyprland     the Fedora lines in UserConfigs/user_keybinds.lua and user_startup.lua,
                 the Quickshell config link ~/.config/quickshell/fedora,
                 and the Waybar custom/fedora module
  - programs     $DATA  (Python environment, speech models, chimes; ~$(du -sh "$DATA" 2>/dev/null | cut -f1))
  - state        $STATE (timers, test recordings)
EOF
(( KEEP_SETTINGS )) || echo "  - settings     $CONF"
echo "Kept: $REPO"
read -r -p "Remove all of this? [y/N] " a
[[ "$a" == [yY]* ]] || { echo "Nothing removed."; exit 0; }

systemctl --user disable --now fedora-assistant.service 2>/dev/null
rm -f "$UNIT"
systemctl --user daemon-reload
rm -f "$HOME/.local/bin/fedora-ctl"

rm -f "$EXT_LINK"
cur=$(gsettings get org.gnome.shell enabled-extensions)
gsettings set org.gnome.shell enabled-extensions \
  "$(python3 -c "import ast,sys; l=ast.literal_eval(sys.argv[1].replace('@as ','')); print([x for x in l if x != sys.argv[2]])" "$cur" "$EXT_UUID")"
keys=$(gsettings get org.gnome.settings-daemon.plugins.media-keys custom-keybindings)
gsettings set org.gnome.settings-daemon.plugins.media-keys custom-keybindings \
  "$(python3 -c "import ast,sys; l=ast.literal_eval(sys.argv[1].replace('@as ','')); print([x for x in l if x != sys.argv[2]])" "$keys" "$KEY_PATH")"
gsettings reset-recursively "org.gnome.settings-daemon.plugins.media-keys.custom-keybinding:$KEY_PATH" 2>/dev/null

[[ -x "$REPO/hyprland/install-hyprland.sh" ]] && "$REPO/hyprland/install-hyprland.sh" --remove

rm -rf "$DATA" "$STATE"
(( KEEP_SETTINGS )) || rm -rf "$CONF"
rm -rf "${XDG_RUNTIME_DIR:-/run/user/$(id -u)}/fedora-assistant" "${XDG_RUNTIME_DIR:-/run/user/$(id -u)}/fedora-assistant.sock"
echo "Removed. Log out and in once so GNOME drops the extension from memory."
