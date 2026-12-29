#!/usr/bin/env bash
# Hyprland side of the Fedora voice assistant.
#   install-hyprland.sh           add the keybind, startup lines, Quickshell box, Waybar module
#   install-hyprland.sh --remove  take them out again
# Every change sits between "fedora-assistant" marker comments, so it can be removed cleanly.
# These files live in ~/dotfiles (Stow): the changes are left uncommitted.
set -euo pipefail
REPO="$(cd "$(dirname "$0")/.." && pwd)"
H="$HOME/.config/hypr"
KEYS="$H/UserConfigs/user_keybinds.lua"
START="$H/UserConfigs/user_startup.lua"
QS="$HOME/.config/quickshell/fedora"
WB_MODULES="$H/waybar/UserModules"
WB_LAYOUT="$(readlink -f "$H/waybar/config")"
WB_CSS="$(readlink -f "$H/waybar/style.css")"
BEGIN="-- >>> fedora-assistant"
END="-- <<< fedora-assistant"

strip_block() {  # file begin end
  [[ -f "$1" ]] || return 0
  python3 - "$1" "$2" "$3" <<'PY'
import sys, re
p, b, e = sys.argv[1:]
s = open(p).read()
s2 = re.sub(r"\n?[ \t]*" + re.escape(b) + r".*?" + re.escape(e) + r"[^\n]*", "", s, flags=re.S)
if s2 != s:
    open(p, "w").write(s2)
PY
}

remove() {
  strip_block "$KEYS" "$BEGIN" "$END"
  strip_block "$START" "$BEGIN" "$END"
  strip_block "$WB_MODULES" "// >>> fedora-assistant" "// <<< fedora-assistant"
  strip_block "$WB_LAYOUT" "// >>> fedora-assistant" "// <<< fedora-assistant"
  strip_block "$WB_CSS" "/* >>> fedora-assistant */" "/* <<< fedora-assistant */"
  [[ -L "$QS" ]] && rm -f "$QS"
  pkill -f "qs -c fedora" 2>/dev/null || true
  echo "Hyprland parts removed."
}

if [[ "${1:-}" == "--remove" ]]; then remove; exit 0; fi
remove >/dev/null   # start clean, so running twice changes nothing

# Push to talk: Super+Alt+Space
cat >>"$KEYS" <<EOF2

$BEGIN (voice assistant; remove with ~/Projects/fedora-assistant/uninstall.sh)
-- KooL binds Super+Alt+Space to "float all windows"; without this both would run on every press
unbind("SUPER ALT", "SPACE")
bind("SUPER ALT", "space", exec_cmd("\$HOME/.local/bin/fedora-ctl listen"), { description = "Fedora: push to talk" })
$END
EOF2

# Startup: the box, and the service (Hyprland does not start graphical-session.target)
python3 - "$START" "$BEGIN" "$END" <<'PY'
import sys
p, b, e = sys.argv[1:]
s = open(p).read()
anchor = '  "qs -c musiccard -n",\n'
block = (f"  {b} (voice assistant)\n"
         '  -- each line does nothing on a machine without the assistant\n'
         '  "[ -d ~/.config/quickshell/fedora ] && qs -c fedora -n",\n'
         '  "systemctl --user -q is-enabled fedora-assistant.service && sleep 2 && systemctl --user restart fedora-assistant.service",\n'
         f"  {e}\n")
if anchor not in s:
    sys.exit("user_startup.lua: anchor line not found; add the lines by hand")
open(p, "w").write(s.replace(anchor, anchor + block, 1))
PY

# Quickshell box
mkdir -p "$HOME/.config/quickshell"
ln -sfn "$REPO/hyprland/quickshell/fedora" "$QS"

# Waybar module, next to the fan
python3 - "$WB_MODULES" "$WB_LAYOUT" "$WB_CSS" "$REPO" <<'PY'
import sys
import os
mods, layout, css, repo = sys.argv[1:]
home = os.path.expanduser("~")
script = f"{repo}/hyprland/waybar-fedora.sh"
if script.startswith(home + "/"):   # ~ keeps the dotfiles free of this machine's home path
    script = "~" + script[len(home):]
s = open(mods).read()
block = ('// >>> fedora-assistant\n'
         '"custom/fedora": {\n'
         f'\t"exec-if": "[ -x {script} ]",   // no module where the assistant is missing\n'
         f'\t"exec": "{script}",\n'
         '\t"return-type": "json",\n'
         '\t"interval": "once",\n'
         '\t"signal": 13,\n'
         '\t"format": "{}",\n'
         '\t"tooltip": true,\n'
         '\t"on-click": "$HOME/.local/bin/fedora-ctl mode cycle",\n'
         '\t"on-click-right": "$HOME/.local/bin/fedora-ctl listen"\n'
         '},\n'
         '// <<< fedora-assistant\n')
i = s.index("{") + 1
open(mods, "w").write(s[:i] + "\n" + block + s[i:])
s = open(layout).read()
anchor = '\t"custom/fan",\n'
if anchor in s:
    s = s.replace(anchor, '\t// >>> fedora-assistant\n\t"custom/fedora",\n\t// <<< fedora-assistant\n' + anchor, 1)
    open(layout, "w").write(s)
c = open(css).read()
c += ("\n/* >>> fedora-assistant */\n"
      "#custom-fedora { padding: 0px 6px; }\n"
      "#custom-fedora.ptt, #custom-fedora.off, #custom-fedora.stopped { opacity: 0.5; }\n"
      "/* <<< fedora-assistant */\n")
open(css, "w").write(c)
PY

echo "Hyprland parts installed: Super+Alt+Space, startup lines, Quickshell box, Waybar module."
