"""Extra everyday ways of saying commands, collected from testing real
sentences (tests/sentences.txt). Matching these is instant; anything still
unknown goes to smart mode. Imported after all commands are registered."""
from __future__ import annotations

from .commands import COMMANDS, THIS

T = f"[{THIS}]"

EXTRA = {
    "open_app": ["(open|launch|start|run|fire|boot) up [the] {app} [app]", "(fire up|get me|i need|give me) [the] {app} [app]",
                 "(open|launch|start) [the] {app} (app|application|for me)"],
    "close_app": ["(get rid of|kill|shut|shut down|close down) [the] {app} [app]", "(stop|end) [the] {app} app"],
    "switch_app": ["(switch|go) (over|back) to [the] {app}", "take me to [the] {app}", "(show me|open up) my {app} window",
                   "jump to [the] {app}"],
    "restore": [f"(shrink|make) {T} (back|smaller|normal)", f"(un maximise|unmaximise) {T}"],
    "minimize": [f"(minimise|tuck away|put away) {T}"],
    "maximize": [f"(maximise|make) {T} (bigger|big|large|full size)"],
    "snap": [f"(snap|move|put|push) {T} (on|onto|to) [the] {{dir}} [half|side]"],
    "move_to_ws": [f"(move|send|put|throw|take) {THIS} (to|onto|on|over to) [the] (workspace|desktop) {{n}}",
                   "(throw|take) [the] {app} (to|onto) [the] (workspace|desktop) {n}"],
    "show_desktop": ["show me [the] desktop", "(go|take me) to [the] desktop", "(hide|minimize|minimise) everything"],
    "restore_all": ["bring (all|all my|my) windows back", "bring everything back"],
    "prev_ws": ["(go|switch) (to|back to) [the] (previous|last) (workspace|desktop)"],
    "next_ws": ["(go|switch|move) to [the] next (workspace|desktop)"],
    "overview": ["show me (all|all my|my) (windows|workspaces)", "show everything"],
    "show_apps": ["show me [all] [my|the] (apps|applications)", "(open|show) [the] (app grid|app menu|app launcher|launcher)"],
    "hide_overview": ["(go|take me) back to my (workspace|desktop|windows)", "(close|hide) [the] (app list|launcher)"],
    "empty_ws": ["(give me|open|make) [a|an] (new|empty|fresh|blank) (workspace|desktop)"],
    "vol_down": ["[it is] (too|way too|really) loud", "(lower|reduce) [the] (sound|volume|audio)", "not so loud",
                 "turn [the] (sound|music|audio) down"],
    "vol_up": ["i (cannot|can't|cant) hear [anything|it|that|you]", "[it is] (too|way too|really) (quiet|soft|low)",
               "(raise|boost) [the] (sound|volume|audio)", "turn [the] (sound|music|audio) up", "make it louder"],
    "mute": ["(silence|silent) [the] [sound|audio|computer|laptop]", "kill the sound", "no sound"],
    "unmute": ["(sound|audio) (on|back)", "turn [the] (sound|audio) back on", "bring [the] sound back"],
    "mic_mute": ["(turn off|disable|switch off) [the] (mic|microphone)"],
    "bright_up": ["[it is] (too|way too|really) dark", "i (cannot|can't|cant) see [anything]",
                  "(raise|boost) [the] brightness", "make it brighter"],
    "bright_down": ["[the] screen is too bright", "[it is] (too|way too|really) bright", "(reduce|lower) [the] brightness",
                    "(dim|darken) [the] (display|screen)", "make it darker"],
    "play": ["play [some] (music|songs|tunes)", "put on [some] (music|songs)", "(start|resume) [the] (music|playback)",
             "unpause [the] [music|song]"],
    "pause": ["(stop|pause) [the] (music|song|playback|video)", "hold the music"],
    "next_track": ["skip [this|the] (song|track)", "next (song|track) [please]", "(play|go to) [the] next (song|track)",
                   "change the song"],
    "prev_track": ["(go back to|play) [the] (previous|last) (song|track)", "(previous|last) song again"],
    "now_playing": ["who (is singing|sings) [this|that] [song]", "what is this song", "(name|title) of [this|the] song",
                    "what song is (this|that|playing)"],
    "seek_fwd": ["skip ahead [by] {delay} (seconds|second)", "skip ahead [a bit]"],
    "seek_back": ["rewind [a bit|a little]", "go back a (bit|little)"],
    "youtube_music": ["(play|put on) {text} on (youtube music|you tube music)", "put on {text} on youtube music"],
    "youtube": ["put on {text} on (youtube|you tube)"],
    "shot_area": ["(grab|capture|snip) [a] (part|area|region|bit) of the screen", "snip [the] screen"],
    "lock": ["lock [my] (computer|laptop|pc|screen|machine)", "lock (it|this) up"],
    "logout": ["log me out", "sign me out", "log out of [the] (computer|session)"],
    "power_mode": ["(switch|change|go) to {profile} [mode]", "(use|turn on|enable) {profile} [mode]"],
    "battery": ["how much (charge|battery|power) (is left|do i have|is remaining)", "battery (left|level)",
                "how (much|long) [will] [the] battery (last|left)"],
    "date": ["what is [the] date today", "what is today's date", "today's date", "which day is it today"],
    "ram": ["how much (memory|ram) (am i using|is in use|is being used|do i have)"],
    "top_cpu": ["why is [my] (laptop|computer|pc|system) [so] slow", "what is making [my] (laptop|computer|pc) slow"],
    "network_name": ["what (wifi|network) is this"],
    "close_window": ["get rid of (this|that|it) [window]", "close (this|that) [thing]"],
    "time": ["(do you know|tell me) what time it is", "what is the time now"],
}

# From tests/sentences_more.txt (kept apart: a name may appear in both tables).
MORE = {
    "close_app": ["(close|quit|exit|shut) [the] {app} (browser|window|windows)", "i am done with [the] {app} [close it]",
                  "close {app} please", "(close|quit) [the] {app} (now|already)"],
    "switch_app": ["bring [the] {app} (to the front|forward|up)", "(show|give) me [the] {app}",
                   "(focus on|go into) [the] {app}"],
    "minimize": [f"tuck {THIS} away", f"put {THIS} away", f"(hide|send) {THIS} (away|down)"],
    "goto_ws": ["(go|switch|move|take me) to [the] desktop {n}", "(take me|bring me) to [the] workspace {n}",
                "(go|switch) to [the] {n} (workspace|desktop)"],
    "vol_down": ["make (it|the sound|the music|everything) (quieter|softer|less loud)", "(turn|bring) (it|the volume) down",
                 "(lower|reduce|decrease) (it|the volume|the sound) [a bit|a little]", "too loud", "quieter please",
                 "make (it|everything|the sound) [a little|a bit] less (noisy|loud)", "(it is|it's) [way] too noisy"],
    "vol_up": ["make (it|the sound|the music|everything) louder", "(turn|bring|pump) (it|the volume|the sound) up",
               "(raise|increase|boost) (it|the volume|the sound) [a bit|a little]", "too quiet", "i can't hear [it|anything]", "(it is|it's) [way] too quiet"],
    "vol_set": ["(put|set|make) [the] (volume|sound) (at|to|on) {pct} [percent]", "(volume|sound) (at|to|on) {pct} [percent]",
                "{pct} percent volume"],
    "vol_max": ["(turn|crank|put) [the] (volume|sound|it) all the way up", "(volume|sound) (all the way up|to the max)",
                "(as loud as|loudest) (possible|it goes|you can)"],
    "vol_query": ["how loud is it", "what is the volume [at|level]", "(volume|sound) level"],
    "mic_mute": ["mute my (mic|microphone)", "(turn|switch) [off] my (mic|microphone) [off]"],
    "mic_unmute": ["unmute my (mic|microphone)", "(turn|switch) my (mic|microphone) [back] on"],
    "bright_down": ["turn down the brightness", "(turn|bring) the (brightness|screen) down", "lower the screen [brightness]",
                    "(dimmer|darker) (screen|please)", "(dim|darken) (it|the screen) [a bit|a little]"],
    "bright_up": ["turn up the brightness", "(turn|bring) the (brightness|screen) up", "(brighter|more bright) (screen|please)",
                  "(brighten|light up) (it|the screen) [a bit|a little]", "(it is|it's) too dark [in here]",
                  "i can't see [the screen|anything|a thing]", "i can (barely|hardly) see [the screen|anything]"],
    "prev_track": ["go back a (song|track)", "(back|go back) one (song|track)", "the (song|track) before"],
    "restart_track": ["play (that|it|this) again", "(again|one more time) (that|this) (song|track)",
                      "(play|start) (this|it) from the (start|beginning)"],
    "next_track": ["skip (it|this|that) [song|track]", "(next|another) one", "change the song"],
    "bt_query": ["is [the] bluetooth (on|off|connected)", "(bluetooth|bluetooth status)"],
    "battery": ["(my|the) battery (level|percentage|status)", "how much (battery|charge) (do i have|is there|have i got) left",
                "how much (battery|charge) (left|remaining)", "how long (will|does) [my|the] battery last", "how much (charge|battery)", "is [the] (laptop|battery) charging",
                "battery"],
    "cpu": ["[the] (cpu|processor) (usage|load|use)", "how (busy|loaded) is [the|my] (cpu|processor)"],
    "temp": ["[the] temperature of the (cpu|laptop|computer|processor)", "(cpu|laptop|computer) (temperature|temp|heat)",
             "is [the] (laptop|computer|cpu) (hot|too hot|overheating)"],
    "disk": ["how much (disk|storage) [space] (do i have|is free|is left|is there)", "(disk|storage) space",
             "how full is [my|the] (disk|drive|storage)"],
    "free_space": ["how much free space (is left|do i have|is there)", "free (space|storage)"],
    "top_cpu": ["what is using the most (cpu|processor)", "(which|what) (app|program) is using the most (cpu|processor)"],
    "top_mem": ["what is using the most (memory|ram)", "(which|what) (app|program) is using the most (memory|ram)"],
    "awake_off": ["let the (screen|computer|laptop) sleep [again]", "(stop|turn off) keep awake", "(screen|computer) can sleep [again]"],
    "awake_on": ["(don't|do not) let the (screen|computer|laptop) sleep", "keep (it|the screen) on"],
    "date": ["what day is it today", "what is the day today", "which date is it [today]", "(today's|todays) (day|date)"],
    "timer": ["(set|start) [a|an] {dur} timer", "(set|start) [a] timer for {dur}", "count down {dur}", "{dur} countdown"],
    "timer_left": ["how (much time|long) is left on [the] timer", "how much (longer|time) (on|for) [the] timer",
                   "(when|how soon) will the timer (end|go off|ring)"],
    "weather_in": ["(is it|will it be) (going to|gonna) (be|rain|snow) [hot|cold|warm|rainy|sunny|windy] in {text}",
                   "will it (rain|snow|be hot|be cold|be sunny) in {text} [today|tomorrow]",
                   "how (hot|cold|warm) is it in {text}", "(weather|forecast|temperature) (for|in) {text}",
                   "is it (raining|hot|cold|sunny) in {text}"],
    "weather": ["how is the weather [today|outside]", "(is it|will it) (rain|raining|going to rain) [today|outside]",
                "(what is it|how is it) (like )?outside", "do i need an umbrella [today]", "(today's|the) forecast"],
    "open_folder": ["[my|the] {folder} folder", "(show me|let me see|what is in) [my|the] {folder} [folder]",
                    "(open|show) [me] [the] {folder} (folder|directory) [please]", "(browse|look at) [my] {folder}"],
    "play": ["play [some|a little] (music|songs|tunes)", "put [some] music on", "(start|resume) [the] (playback|music|song)"],
    "lock": ["(i am|i'm|im) (going|heading|off) to (bed|sleep)", "good night", "(i am|i'm) (leaving|going out|stepping out|off)",
             "(i'll|i will) be right back", "be right back", "time to sleep", "(i am|i'm) done for (today|the day|tonight)"],
    "move_to_ws": ["(chuck|send|move|put|throw|take) [the] {app} (to|onto|on) [the] (workspace|desktop) {n}"],
    "youtube_music": ["(play|put on) [some|a few] {text}", "play [some] (songs|music) (by|from|of) {text}",
                      "(i want to|i wanna|let me|let us|lets) listen to {text}", "listen to {text}",
                      "play [some] {text} (songs|music)", "(play|put on) [the] song {text}"],
}

# From the voice tests on 16 Dec.
VOICE = {
    "fan_status": ["fan mode", "[the] fan (mode|speed|status)", "(which|what) fan mode [is it|am i on|is on]"],
    "site": ["(open|go to|show|load) [the] {site} (on|in) [my|the] (browser|brave|chrome|web browser)",
             "(open|go to) {site} (dot com|website|site|page)", "(take me to|i want to go to|let us go to) [the] {site} [website|site]"],
    "open_any_folder": ["(open|show me|show|find) [the|my] {text} (folder|directory) (on|in|and|from) [the|my|our] (drive|hard drive|hdd|disk|external drive|external disk|ssd|usb|pen drive)"],
    "top_cpu": ["(cpu|processor) (usage|use) (by|per|of|for) [the|each|every] (app|apps|application|applications|process|processes|program|programs)",
                "(which|what) (apps|programs|processes) (are|is) (using|eating) [the|my] (cpu|processor)"],
    "top_mem": ["(memory|ram) (usage|use) (by|per|of|for) [the|each|every] (app|apps|application|applications|process|processes|program|programs)",
                "(which|what) (apps|programs|processes) (are|is) (using|eating) [the|my] (memory|ram)"],
    "cpu": ["what is [the|my] (cpu|processor) [at|doing|usage|load]", "(cpu|processor) [usage|load] please", "how is [the|my] (cpu|processor) [doing]"],
}

# Short commands that must never be read as a song search ("play some music").
_NOT_SONGS = {"music", "the music", "some music", "the song", "a song", "song", "it", "this", "that", "again",
              "next", "previous", "the next song", "the previous song", "something", "anything", "video", "the video"}


def _song_fits(slots) -> bool:
    t = slots.get("text", "").strip()
    return bool(t) and t not in _NOT_SONGS and not t.startswith(("it ", "that ", "this "))


def _install():
    by_name = {c.name: c for c in COMMANDS}
    for name, extra in [*EXTRA.items(), *MORE.items(), *VOICE.items()]:
        c = by_name.get(name)
        if c:
            c.templates.extend(t for t in extra if t not in c.templates)
        if name == "youtube_music" and c and c.check is None:
            c.check = _song_fits


_install()
