# Fedora: an offline AI voice assistant for GNOME and Hyprland

![License: MIT](https://img.shields.io/badge/license-MIT-green) ![Python 3.12](https://img.shields.io/badge/python-3.12-blue) ![Desktops: GNOME and Hyprland](https://img.shields.io/badge/desktops-GNOME%20%7C%20Hyprland-purple) ![100% offline](https://img.shields.io/badge/runs-100%25%20offline-black)

**Talk to your Linux desktop.** Say **"Fedora"** and a command, or press **Super+Alt+Space** and speak. Fedora understands everyday sentences and runs **200+ commands across 17 areas of the desktop**: apps and windows, workspaces, media, volume, Wi-Fi and Bluetooth, power, timers, notes, routines and more. Speech recognition, the language model and the voice all run on your own machine; no audio or text ever leaves it, and nothing uses sudo.

I built Fedora from scratch with Claude Code and released it under the [MIT License](LICENSE), so anyone can use it, change it and share it. My full Hyprland setup is public too, in [sgr-6/dotfiles](https://github.com/sgr-6/dotfiles).

## Highlights

- **Two-stage offline speech recognition:** a Vosk grammar built from every command phrase hears the wake word and the command in one pass; Whisper (base.en, int8) takes over for dictation, search and anything Vosk isn't sure about.
- **Smart mode with a local LLM:** Qwen2.5 1.5B on llama.cpp, listening only on 127.0.0.1, turns free-form sentences ("I can't see a thing", "do the same for chrome") into commands or answers short questions. It never runs anything itself: its answer goes through the same command parser, and power actions still ask first. One voice command frees its 1.9 GB of memory.
- **NVIDIA GPU offload, your choice:** by default the model runs on the CPU, so on a hybrid-graphics laptop (developed on an RTX 3050) the discrete GPU stays asleep and battery life holds up. Set `brain_gpu = "on"` to run it on the NVIDIA GPU through a CUDA or Vulkan build of llama.cpp, or `"ac"` to use the GPU only while plugged in and move back to the CPU the moment you unplug. Fedora picks the NVIDIA card over the integrated GPU, and falls back to the CPU if the build has no GPU or the GPU start fails.
- **Deep GNOME and Hyprland integration:** a custom GNOME Shell extension exposes a D-Bus service for window control, screenshots and typing, which GNOME on Wayland blocks for other programs. On Hyprland it drives `hyprctl`, with a Quickshell overlay and a Waybar microphone toggle.
- **Natural conversation:** several commands in one sentence, follow-ups without the wake word, "again", "undo", "no, I meant ...", and routines such as "work mode" and "good night".
- **Safe by design:** destructive actions ask first, power-off has a spoken countdown you can cancel, and the microphone closes whenever the screen locks.
- **Tested:** 450+ everyday sentences scored by the parser test suite, a stress test over thousands of generated phrasings (99.9 % correct, under 1 ms each), and a replay tool that runs recordings through the real listening loop.

| | |
| --- | --- |
| Code | About 7,500 lines of Python, a GNOME Shell extension, Quickshell and Waybar widgets |
| Speech | Vosk (grammar recognition), Whisper base.en (int8), Piper text-to-speech |
| Language model | Qwen2.5 1.5B through llama.cpp, fully local; CPU by default, optional NVIDIA GPU offload (CUDA or Vulkan) |
| Desktops | GNOME on Wayland, Hyprland |

## Try it

```
Fedora, open chrome and move it to workspace two
Fedora, volume forty            … more … more   (follow-up, no wake word)
Fedora, power off                → "Power off? Say yes." → yes → 3 s countdown ("stop" cancels)
```

## Commands

| Group | Say (after “Fedora”) |
|---|---|
| Apps | open / launch *app* · force quit *app* / *app* is frozen (asks first) · open a new *app* window · close *app* · switch to *app* · open downloads / documents / pictures / music folder / home / trash · open wifi / bluetooth / sound / display / power settings |
| Windows | close all apps (asks first) · close the other windows (asks first) · what app is this · which apps are open · close this · move this to workspace 3 · move *app* to workspace 2 · move this to the next workspace · fullscreen · exit fullscreen · maximize · minimize · restore · minimize / maximize / bring back *app* · show the desktop · bring back all windows · keep this on top · move this to the other screen · snap left/right · center · focus left/right/up/down · next window · float / tile (Hyprland) |
| Workspaces | workspace 2 · next / previous workspace · empty workspace · overview · show apps · hide apps |
| Volume | volume up / down · volume 40 · louder · quieter · mute · unmute · mute the mic · switch audio to my speaker / buds · use laptop speakers · where is the sound playing |
| Brightness | brightness up / down · brightness 60 · max brightness |
| Media | play · pause · next · previous · what's playing · skip forward 30 seconds · go back 10 seconds · rewind · start the song again · shuffle on / off · repeat this song · repeat off · stop the music in 20 minutes · play *anything* / put on some jazz / listen to *artist* (YouTube Music) · play *song* on YouTube · play *song* on YouTube Music (internet; plays in your YouTube apps, replacing the old window) |
| Network | wifi on / off · connect to *saved network* · disconnect wifi · bluetooth on / off · connect my *device* · airplane mode on / off · what network am I on |
| Screenshots | screenshot · screenshot area · screenshot this window · screenshot in 5 seconds |
| Power | lock · power off in 30 minutes (asks first, warns a minute before, then a 15 s spoken countdown; “cancel” or “stop” at any point stops it) · lock the screen in 10 minutes · turn off the screen in 5 minutes · cancel the sleep timer · suspend · log out · restart · power off (the last three ask first) · power saver / balanced / performance mode · turn off the screen (wakes on any key) |
| System | fan auto / full / quiet · fan status · night light on / off · do not disturb on / off · dark / light mode · keep the screen awake · allow sleep · what is using the cpu / memory · close the heaviest app (asks first) · empty the trash (asks first) · check for updates · battery health · how can I free up space · show / clear notifications · what version of Fedora / which kernel |
| Info | battery · what time is it · date · temperature · disk space · what's connected · memory usage · cpu usage · uptime · my ip address · am I online · weather · weather in *city* (internet) · calculate 25 times 4 · what is 12 into 8 · how much is 15 percent of 2000 · read my clipboard · clear the clipboard · how many days until Christmas · convert 5 km to miles · 30 celsius in fahrenheit · spell *word* · define *word* (smart mode) · time in Tokyo · flip a coin · roll two dice · pick a number between 1 and 50 · tell me a joke |
| Timers | timer 10 minutes · remind me in 20 minutes to … · how long is left · cancel the timer · alarm for 7:30 am · wake me up at six · start / check / stop the stopwatch |
| Files & notes | open my *name* file · find the file called *name* · open the latest download / screenshot · recent files · note that … · remember to … · read my last note · read my notes · open my notes · delete my last note |
| Typing | type … · start dictation … stop dictation · press enter · search for … · open youtube |
| Tabs & keys | new tab · close tab · reopen the closed tab · next / previous tab · reload · go back a page · next page · zoom in / out / reset · scroll up / down · scroll to the top / bottom · copy · paste · cut · select all · save · find *words* on this page · find next · redo · bookmark this · print this · go to the address bar · history · downloads page · open a private window · new document · rename this · show hidden files |
| Routines | work mode · movie mode · good night (edit `routines.toml`) |
| Assistant | help · more · less · again · undo · cancel · stop listening · start listening · be quiet · talk to me · call *app* *name* · do the same for *app* · *app* too · no, I meant … · what did you just do · go back to where I was · smart mode on / off · is smart mode on |

Several commands in one sentence work: “open files **and** go to workspace three”, “mute the sound **plus** lock the screen”, “first open files, then take a screenshot **and finally** lock the screen”, or “Fedora, open files, Fedora, what time is it”. Polite words around each part are ignored (“turn the brightness up a little bit please and also mute the sound”).

While Fedora listens, music in media players is paused and resumes afterwards (unless you asked it to pause or play something). A breath or short pause in the middle of a sentence doesn't cut it in two: Fedora waits up to a second for the rest when what it heard so far isn't a complete command. Listening ends after 4 s of silence; when time runs out while you are still talking, or you press Super+Alt+Space again mid-sentence, Fedora acts on what you said instead of dropping it (pressing it with nothing said cancels).

## Natural sentences and smart mode

Everyday phrasings work directly ("could you please open files", "it's too loud", "would you mind closing this window", "lock my computer"); `tests/sentences*.txt` hold 420+ such sentences, scored by `python tests/check_sentences.py` (add `--brain` to include smart mode). `python tests/stress.py 3000` wraps them in thousands of random polite openings, endings and joined pairs and reports accuracy and speed (99.9 %, under 1 ms each). `python tests/replay.py some.wav` plays a 16 kHz mono recording through the real listening loop with every action switched off, to check timing problems.

Anything no phrasing fits goes to **smart mode**: a small offline language model (Qwen2.5 1.5B, on the CPU or an NVIDIA GPU) that rewrites the sentence into commands Fedora knows ("I can't see a thing" → brightness up, "do the same for chrome" → minimize chrome), or answers a short question. It never runs anything by itself: its answer goes through the same command parser, and power commands still ask first. It is used only after a wake word or push-to-talk, never on follow-up chatter.

- On / off: say "turn smart mode on / off", or `fedora-ctl brain on|off|status`. Off frees its memory (about 1.9 GB).
- Where it lives: `brain_model` and `brain_server` in `config.toml` (full paths; they may be on another drive, which Fedora mounts by its label when needed).
- Fully offline: the model runs on this computer and only listens on 127.0.0.1; nothing is sent anywhere. (Only weather, YouTube and web search use the internet, as before.)
- Runner: the official llama.cpp CPU build (`llama-server`), or the `llama-cpp` package.
- GPU: `brain_gpu` in `config.toml` is `"off"` (default: CPU only, the GPU is never touched), `"on"` (all layers on the GPU; `brain_gpu_layers` lowers that if video memory is short) or `"ac"` (GPU on AC power, CPU on battery, switching live). It needs a CUDA or Vulkan build of `llama-server`; `llama-server --list-devices` shows which GPUs a build can use. With no usable GPU, or if the GPU start crashes, smart mode carries on on the CPU. "Is smart mode on" says where it is running. `python tests/check_gpu.py` checks this choice without a GPU.

## Listening modes

| Mode | What happens |
|---|---|
| auto (default) | wake word on AC power, push-to-talk on battery |
| wake | always listening for “Fedora” |
| ptt | microphone closed until Super+Alt+Space |
| off | microphone closed |

Change with the top-bar mic menu (GNOME), the Waybar mic icon (Hyprland: click), by voice
(“stop listening”, “start listening”), or `fedora-ctl mode auto|wake|ptt|off`.
The microphone is released whenever the screen is locked.

## How it works

```
pw-record (16 kHz) ─► Vosk small model, grammar of all command phrases ─► parser ─► actions
                         │ wake word "fedora" + command in one pass        │
                         └─ unsure / free text ─► Whisper base.en (int8) ──┘
actions ─► GNOME: fedora-voice@sagar.local extension (D-Bus org.sagar.FedoraVoice)
        ─► Hyprland: hyprctl dispatch 'hl.dsp.…' + KooL scripts
        ─► both: wpctl, brightnessctl, playerctl, nmcli, bluetoothctl, fan-guard, systemctl
feedback ─► black-and-white box (GNOME extension / Quickshell `fedora`), chimes, Piper voice
```

GNOME on Wayland does not let other programs move, close or focus windows, take
screenshots or type, so the small GNOME extension does those on request. It never
opens the microphone itself.

## Files

| Where | What |
|---|---|
| `~/Projects/fedora-assistant/` | this source (fedora/ Python package, gnome-extension/, hyprland/, systemd/) |
| `~/.config/fedora-assistant/` | `config.toml`, `aliases.toml` (extra names), `routines.toml` |
| `~/.local/share/fedora-assistant/` | Python 3.12 environment, speech models, chimes (~700 MB) |
| `~/.local/state/fedora-assistant/` | timers, test recordings |
| `~/.config/systemd/user/fedora-assistant.service` | the service (link) |

## Useful commands

```bash
fedora-ctl status
fedora-ctl say "volume 40"          # run a command by text
fedora-ctl parse "open files and go to workspace two"
fedora-ctl selftest                 # tries every safe command on this desktop
fedora-ctl calibrate [--apply]      # measure your mic, suggest (or set) its input level
fedora-ctl accent-test              # compare the en-US and en-IN models on your voice
journalctl --user -u fedora-assistant -f
```

## Install / remove

```bash
git clone https://github.com/sgr-6/fedora-assistant ~/Projects/fedora-assistant
cd ~/Projects/fedora-assistant
./install.sh          # no sudo; GNOME needs one log out / log in for the extension
./uninstall.sh        # lists everything, asks, then removes it (this folder stays)
```

Typing on Hyprland needs `wtype` (`sudo dnf install wtype`); GNOME types through its own
virtual keyboard.

## License

[MIT](LICENSE). Use it, change it and share it freely.
