#!/usr/bin/env bash
# Waybar custom/fedora: the voice assistant's listening mode.
# Left click: cycle mode (auto -> wake word -> push to talk -> off).
# Right click: push to talk.
RT="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}"
f="$RT/fedora-assistant/mode.json"
if [[ ! -S "$RT/fedora-assistant.sock" ]]; then
  printf '{"text":"󰍭","tooltip":"Fedora is not running","class":"stopped"}\n'
  exit 0
fi
mode=auto eff=wake
if [[ -r "$f" ]]; then
  mode=$(sed -n 's/.*"mode": *"\([a-z]*\)".*/\1/p' "$f")
  eff=$(sed -n 's/.*"effective": *"\([a-z]*\)".*/\1/p' "$f")
fi
case "$eff" in
  wake) icon="󰍬"; what="listening for “Fedora”" ;;
  ptt)  icon="󰌌"; what="push to talk: Super+Alt+Space" ;;
  *)    icon="󰍭"; what="off" ;;
esac
[[ "$mode" == auto ]] && what="$what (auto)"
printf '{"text":"%s","tooltip":"Fedora voice: %s\\nclick: change mode · right click: talk","class":"%s"}\n' "$icon" "$what" "$eff"
