// Fedora Voice: the GNOME side of the offline "Fedora" voice assistant
// (~/Projects/fedora-assistant).
//
// GNOME on Wayland does not let outside programs move, close or focus
// windows, take screenshots or type, so the assistant asks this extension
// over a session D-Bus interface (org.sagar.FedoraVoice). The extension also
// draws the black-and-white listening box and a top-bar mode menu.
// It never opens the microphone; the assistant daemon does that.

import Clutter from 'gi://Clutter';
import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import GObject from 'gi://GObject';
import Meta from 'gi://Meta';
import Shell from 'gi://Shell';
import St from 'gi://St';

import {Extension} from 'resource:///org/gnome/shell/extensions/extension.js';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import * as PanelMenu from 'resource:///org/gnome/shell/ui/panelMenu.js';
import * as PopupMenu from 'resource:///org/gnome/shell/ui/popupMenu.js';
import * as Screenshot from 'resource:///org/gnome/shell/ui/screenshot.js';

const BUS_NAME = 'org.sagar.FedoraVoice';
const OBJECT_PATH = '/org/sagar/FedoraVoice';

const IFACE = `
<node>
  <interface name="org.sagar.FedoraVoice">
    <method name="Windows"><arg type="s" direction="out" name="json"/></method>
    <method name="App">
      <arg type="s" direction="in" name="action"/>
      <arg type="s" direction="in" name="appId"/>
      <arg type="s" direction="out" name="result"/>
    </method>
    <method name="Window">
      <arg type="s" direction="in" name="action"/>
      <arg type="s" direction="in" name="target"/>
      <arg type="s" direction="in" name="arg"/>
      <arg type="s" direction="out" name="result"/>
    </method>
    <method name="Workspace">
      <arg type="s" direction="in" name="action"/>
      <arg type="i" direction="in" name="n"/>
      <arg type="s" direction="out" name="result"/>
    </method>
    <method name="Overview"><arg type="s" direction="in" name="action"/></method>
    <method name="Screenshot">
      <arg type="s" direction="in" name="mode"/>
      <arg type="s" direction="out" name="path"/>
    </method>
    <method name="Osd">
      <arg type="s" direction="in" name="icon"/>
      <arg type="s" direction="in" name="label"/>
      <arg type="d" direction="in" name="level"/>
    </method>
    <method name="Brightness">
      <arg type="d" direction="in" name="value"/>
      <arg type="d" direction="out" name="now"/>
    </method>
    <method name="Type"><arg type="s" direction="in" name="text"/></method>
    <method name="Keys"><arg type="s" direction="in" name="combo"/></method>
    <method name="Indicator">
      <arg type="s" direction="in" name="state"/>
      <arg type="s" direction="in" name="text"/>
      <arg type="d" direction="in" name="level"/>
    </method>
    <method name="Help">
      <arg type="s" direction="in" name="title"/>
      <arg type="s" direction="in" name="text"/>
    </method>
    <method name="SetMode"><arg type="s" direction="in" name="mode"/></method>
    <property name="Version" type="s" access="read"/>
  </interface>
</node>`;

const CTL = GLib.build_filenamev([GLib.get_home_dir(), '.local', 'bin', 'fedora-ctl']);

const STATE_GLYPH = {
    listening: '●', thinking: '…', done: '✓', error: '✗',
    confirm: '?', typing: '⌨', timer: '◷', idle: '',
};

const MODE_ICON = {
    wake: 'audio-input-microphone-symbolic',
    ptt: 'input-keyboard-symbolic',
    off: 'microphone-disabled-symbolic',
};

const MODE_NAME = {wake: 'Wake word "Fedora"', ptt: 'Push to talk', off: 'Off', auto: 'Auto'};

// ------------------------------------------------------------------ helpers
// Timestamp for window actions. Calls arrive over D-Bus, where there is no
// current input event, so fall back to the monotonic clock in milliseconds
// (the clock Wayland and Xwayland event times use), a little in the past so
// Xwayland never sees it as a future time. Never use
// display.get_current_time_roundtrip(): it waits on an X11 round trip, and if
// Xwayland doesn't answer the whole desktop freezes.
function now() {
    return global.get_current_time() ||
        Math.max(1, Math.floor(GLib.get_monotonic_time() / 1000) - 10) >>> 0;
}

function appOf(win) {
    return Shell.WindowTracker.get_default().get_window_app(win);
}

function userWindows() {
    return global.display.list_all_windows().filter(w =>
        !w.skip_taskbar && w.get_window_type() === Meta.WindowType.NORMAL);
}

// Most recently used first.
function byRecency(list) {
    return list.sort((a, b) => b.get_user_time() - a.get_user_time());
}

function sameApp(win, appId) {
    const a = appOf(win);
    if (a && a.get_id() === appId)
        return true;
    const base = appId.replace(/\.desktop$/, '').toLowerCase();
    const cls = (win.get_wm_class() || '').toLowerCase();
    const gtkId = (win.get_gtk_application_id() || '').toLowerCase();
    return cls === base || gtkId === base || base.endsWith(`.${cls}`);
}

function findTarget(target) {
    if (!target)
        return global.display.focus_window;
    if (target.startsWith('id:')) {
        const seq = Number(target.slice(3));
        return userWindows().find(w => w.get_stable_sequence() === seq) ?? null;
    }
    if (target.startsWith('app:')) {
        const appId = target.slice(4);
        return byRecency(userWindows().filter(w => sameApp(w, appId)))[0] ?? null;
    }
    return null;
}

function describe(w) {
    const a = appOf(w);
    return {
        id: w.get_stable_sequence(),
        app: a ? a.get_id() : '',
        name: a ? a.get_name() : (w.get_wm_class() || ''),
        title: w.get_title() || '',
        workspace: w.get_workspace()?.index() ?? -1,
        focused: w === global.display.focus_window,
        minimized: w.minimized,
        fullscreen: w.is_fullscreen(),
        maximized: w.is_maximized(),
    };
}

// ------------------------------------------------------------------ indicator
const Indicator = GObject.registerClass(
class FedoraIndicator extends St.BoxLayout {
    _init() {
        super._init({
            style_class: 'fedora-voice-box',
            reactive: false,
            visible: false,
            opacity: 0,
        });
        this._state = new St.Label({style_class: 'fedora-voice-state', y_align: Clutter.ActorAlign.CENTER});
        this._meter = new St.BoxLayout({style_class: 'fedora-voice-meter', y_align: Clutter.ActorAlign.CENTER});
        this._bars = [];
        for (let i = 0; i < 5; i++) {
            const bar = new St.Widget({style_class: 'fedora-voice-bar off', height: 3,
                y_align: Clutter.ActorAlign.END});
            this._bars.push(bar);
            this._meter.add_child(bar);
        }
        this._meterBox = new St.Bin({height: 14, child: this._meter});
        this._label = new St.Label({style_class: 'fedora-voice-label', y_align: Clutter.ActorAlign.CENTER});
        this.add_child(this._state);
        this.add_child(this._meterBox);
        this.add_child(this._label);
        this._hideId = 0;
    }

    _place() {
        const m = Main.layoutManager.primaryMonitor;
        if (!m)
            return;
        const [, natW] = this.get_preferred_width(-1);
        this.set_position(Math.round(m.x + (m.width - natW) / 2),
            Math.round(m.y + Main.panel.height + 10));
    }

    update(state, text, level) {
        if (this._hideId) {
            GLib.source_remove(this._hideId);
            this._hideId = 0;
        }
        if (state === 'idle' || state === 'hide') {
            this.ease({opacity: 0, duration: 150, onComplete: () => this.hide()});
            return;
        }
        this._state.text = STATE_GLYPH[state] ?? '';
        this._label.text = (text || '').toLowerCase();
        this._meterBox.visible = state === 'listening';
        if (state === 'listening') {
            const lv = Math.max(0, Math.min(1, level));
            this._bars.forEach((b, i) => {
                const on = lv * 5 > i;
                b.height = on ? 3 + Math.round(11 * Math.min(1, lv * 5 - i)) : 3;
                b.style_class = on ? 'fedora-voice-bar' : 'fedora-voice-bar off';
            });
        }
        if (state === 'listening' && level === 0 && !text)
            this.add_style_class_name('dim');
        else
            this.remove_style_class_name('dim');
        this.show();
        this._place();
        if (this.opacity !== 255)
            this.ease({opacity: 255, duration: 120});
        // Results fade away by themselves; live states stay until replaced.
        if (state === 'done' || state === 'error') {
            this._hideId = GLib.timeout_add(GLib.PRIORITY_DEFAULT, state === 'error' ? 2500 : 1600, () => {
                this._hideId = 0;
                this.update('hide', '', 0);
                return GLib.SOURCE_REMOVE;
            });
        }
    }

    destroy() {
        if (this._hideId)
            GLib.source_remove(this._hideId);
        super.destroy();
    }
});

const HelpCard = GObject.registerClass(
class FedoraHelpCard extends St.BoxLayout {
    _init() {
        super._init({style_class: 'fedora-voice-help', orientation: Clutter.Orientation.VERTICAL,
            visible: false, reactive: true});
        this._title = new St.Label({style_class: 'fedora-voice-help-title'});
        this._text = new St.Label({style_class: 'fedora-voice-help-text'});
        this._text.clutter_text.line_wrap = true;
        this.add_child(this._title);
        this.add_child(this._text);
        this.connect('button-press-event', () => {
            this.hide();
            return Clutter.EVENT_STOP;
        });
        this._hideId = 0;
    }

    present(title, text) {
        this._title.text = title.toLowerCase();
        this._text.text = text;
        this.show();
        const m = Main.layoutManager.primaryMonitor;
        const [, w] = this.get_preferred_width(-1);
        const [, h] = this.get_preferred_height(w);
        this.set_position(Math.round(m.x + (m.width - w) / 2), Math.round(m.y + (m.height - h) / 2));
        if (this._hideId)
            GLib.source_remove(this._hideId);
        this._hideId = GLib.timeout_add_seconds(GLib.PRIORITY_DEFAULT, 20, () => {
            this._hideId = 0;
            this.hide();
            return GLib.SOURCE_REMOVE;
        });
    }

    destroy() {
        if (this._hideId)
            GLib.source_remove(this._hideId);
        super.destroy();
    }
});

const ModeButton = GObject.registerClass(
class FedoraModeButton extends PanelMenu.Button {
    _init() {
        super._init(0.5, 'Fedora Voice');
        this._icon = new St.Icon({icon_name: MODE_ICON.off, style_class: 'system-status-icon'});
        this.add_child(this._icon);
        this._items = {};
        for (const mode of ['auto', 'wake', 'ptt', 'off']) {
            const item = new PopupMenu.PopupMenuItem(mode === 'auto'
                ? 'Auto (wake word on AC, push to talk on battery)' : MODE_NAME[mode]);
            item.connect('activate', () => runCtl(['mode', mode]));
            this.menu.addMenuItem(item);
            this._items[mode] = item;
        }
        this.menu.addMenuItem(new PopupMenu.PopupSeparatorMenuItem());
        const help = new PopupMenu.PopupMenuItem('Show commands');
        help.connect('activate', () => runCtl(['help']));
        this.menu.addMenuItem(help);
        this.setMode('off');
    }

    // mode is "<chosen>:<effective>", e.g. "auto:ptt".
    setMode(mode) {
        const [chosen, effective = chosen] = mode.split(':');
        this._icon.icon_name = MODE_ICON[effective] ?? MODE_ICON.off;
        this._icon.opacity = effective === 'off' ? 120 : 255;
        for (const [m, item] of Object.entries(this._items))
            item.setOrnament(m === chosen ? PopupMenu.Ornament.CHECK : PopupMenu.Ornament.NONE);
    }
});

function runCtl(args) {
    try {
        Gio.Subprocess.new([CTL, ...args], Gio.SubprocessFlags.NONE);
    } catch (e) {
        console.error('fedora-voice: cannot run fedora-ctl', e);
    }
}

// ------------------------------------------------------------------ service
class Service {
    constructor(ext) {
        this._ext = ext;
        this._vkbd = null;
    }

    get Version() {
        return String(this._ext.metadata.version);
    }

    Windows() {
        return JSON.stringify(byRecency(userWindows()).map(describe));
    }

    App(action, appId) {
        const app = Shell.AppSystem.get_default().lookup_app(appId);
        const wins = byRecency(userWindows().filter(w => sameApp(w, appId)));
        switch (action) {
        case 'running':
            return String(wins.length);
        case 'focus':
            if (!wins.length)
                return 'none';
            Main.activateWindow(wins[0], now());
            return 'ok';
        case 'close':
            if (!wins.length)
                return 'none';
            // Ask nicely: the app may prompt about unsaved work.
            if (app && app.get_n_windows() > 0 && app.request_quit())
                return 'ok';
            wins.forEach(w => w.delete(now()));
            return 'ok';
        case 'launch':
            if (!app)
                return 'none';
            app.open_new_window(-1);
            return 'ok';
        }
        return 'unknown';
    }

    Window(action, target, arg) {
        const w = findTarget(target);
        if (!w)
            return 'none';
        const ws = global.workspace_manager;
        switch (action) {
        case 'close':
            w.delete(now());
            break;
        case 'fullscreen':
            if (arg === 'off' || (arg !== 'on' && w.is_fullscreen()))
                w.unmake_fullscreen();
            else
                w.make_fullscreen();
            break;
        case 'maximize':
            if (arg === 'off' || (arg === 'toggle' && w.is_maximized()))
                w.unmaximize();
            else
                w.maximize();
            break;
        case 'minimize':
            w.minimize();
            break;
        case 'unminimize':
            w.unminimize();
            break;
        case 'above':
            if (arg === 'off' || (arg !== 'on' && w.is_above()))
                w.unmake_above();
            else
                w.make_above();
            break;
        case 'monitor': {
            const n = global.display.get_n_monitors();
            if (n < 2)
                return 'none';
            const cur = w.get_monitor();
            w.move_to_monitor(arg === 'previous' ? (cur + n - 1) % n : (cur + 1) % n);
            break;
        }
        case 'restore':
            if (w.minimized)
                w.unminimize();
            if (w.is_fullscreen())
                w.unmake_fullscreen();
            if (w.is_maximized())
                w.unmaximize();
            Main.activateWindow(w, now());
            break;
        case 'focus':
            Main.activateWindow(w, now());
            break;
        case 'move-workspace': {
            const n = Number(arg);
            while (ws.n_workspaces <= n)
                ws.append_new_workspace(false, now());
            w.change_workspace_by_index(n, false);
            break;
        }
        case 'snap':
        case 'center': {
            const area = w.get_work_area_current_monitor();
            if (w.is_fullscreen())
                w.unmake_fullscreen();
            if (w.is_maximized())
                w.unmaximize();
            let x = area.x, y = area.y, wd = area.width, ht = area.height;
            if (action === 'center') {
                const r = w.get_frame_rect();
                wd = Math.min(r.width, area.width);
                ht = Math.min(r.height, area.height);
                x = area.x + Math.round((area.width - wd) / 2);
                y = area.y + Math.round((area.height - ht) / 2);
            } else if (arg === 'left') {
                wd = Math.floor(area.width / 2);
            } else if (arg === 'right') {
                wd = Math.floor(area.width / 2);
                x = area.x + area.width - wd;
            } else if (arg === 'up') {
                ht = Math.floor(area.height / 2);
            } else if (arg === 'down') {
                ht = Math.floor(area.height / 2);
                y = area.y + area.height - ht;
            }
            w.move_resize_frame(true, x, y, wd, ht);
            break;
        }
        case 'focus-direction': {
            // Nearest window in that direction on the current workspace.
            const cur = w.get_frame_rect();
            const cx = cur.x + cur.width / 2, cy = cur.y + cur.height / 2;
            const active = ws.get_active_workspace();
            let best = null, bestD = Infinity;
            for (const o of userWindows()) {
                if (o === w || o.minimized || o.get_workspace() !== active)
                    continue;
                const r = o.get_frame_rect();
                const ox = r.x + r.width / 2, oy = r.y + r.height / 2;
                const dx = ox - cx, dy = oy - cy;
                const ok = {left: dx < -1, right: dx > 1, up: dy < -1, down: dy > 1}[arg];
                if (!ok)
                    continue;
                const main = arg === 'left' || arg === 'right' ? Math.abs(dx) : Math.abs(dy);
                const side = arg === 'left' || arg === 'right' ? Math.abs(dy) : Math.abs(dx);
                const d = main + 2 * side;
                if (d < bestD) {
                    bestD = d;
                    best = o;
                }
            }
            if (!best)
                return 'none';
            Main.activateWindow(best, now());
            return JSON.stringify(describe(best));
        }
        case 'cycle': {
            const active = ws.get_active_workspace();
            const list = byRecency(userWindows().filter(o => o.get_workspace() === active && !o.minimized));
            if (list.length < 2)
                return 'none';
            const pick = arg === 'previous' ? list[list.length - 1] : list[1];
            Main.activateWindow(pick, now());
            return JSON.stringify(describe(pick));
        }
        default:
            return 'unknown';
        }
        return JSON.stringify(describe(w));
    }

    Workspace(action, n) {
        const ws = global.workspace_manager;
        const cur = ws.get_active_workspace_index();
        let idx = cur;
        if (action === 'goto')
            idx = n;
        else if (action === 'next')
            idx = cur + 1;
        else if (action === 'previous')
            idx = cur - 1;
        else if (action === 'current')
            return String(cur);
        else if (action === 'count')
            return String(ws.n_workspaces);
        if (idx < 0)
            return 'none';
        while (ws.n_workspaces <= idx)
            ws.append_new_workspace(false, now());
        ws.get_workspace_by_index(idx).activate(now());
        return String(idx);
    }

    Overview(action) {
        if (action === 'apps')
            Main.overview.showApps();
        else if (action === 'hide')
            Main.overview.hide();
        else if (action === 'show')
            Main.overview.show();
        else
            Main.overview.toggle();
    }

    async ScreenshotAsync(params, invocation) {
        const [mode] = params;
        try {
            let file = null;
            if (mode === 'area') {
                Screenshot.showScreenshotUI();
            } else if (mode === 'window') {
                const w = global.display.focus_window;
                if (!w)
                    throw new Error('no focused window');
                const content = w.get_compositor_private().paint_to_content(null);
                file = await Screenshot.captureScreenshot(content.get_texture(), null, 1, null);
            } else {
                const shooter = new Shell.Screenshot();
                const [content] = await shooter.screenshot_stage_to_content();
                file = await Screenshot.captureScreenshot(content.get_texture(), null, 1, null);
            }
            invocation.return_value(new GLib.Variant('(s)', [file ? file.get_path() : '']));
        } catch (e) {
            invocation.return_error_literal(Gio.DBusError, Gio.DBusError.FAILED, String(e.message ?? e));
        }
    }

    Osd(icon, label, level) {
        Main.osdWindowManager.showAll(Gio.ThemedIcon.new(icon), label || null,
            level < 0 ? null : level, 1);
    }

    Brightness(value) {
        const scale = Main.brightnessManager?.globalScale;
        if (!scale)
            return -1;
        if (value >= 0)
            scale.value = Math.max(0, Math.min(1, value));
        return scale.value;
    }

    _keyboard() {
        if (!this._vkbd) {
            const seat = Clutter.get_default_backend().get_default_seat();
            this._vkbd = seat.create_virtual_device(Clutter.InputDeviceType.KEYBOARD_DEVICE);
        }
        return this._vkbd;
    }

    _tap(keyval, mods = []) {
        const k = this._keyboard();
        const t = GLib.get_monotonic_time();
        for (const m of mods)
            k.notify_keyval(t, m, Clutter.KeyState.PRESSED);
        k.notify_keyval(t, keyval, Clutter.KeyState.PRESSED);
        k.notify_keyval(t, keyval, Clutter.KeyState.RELEASED);
        for (const m of mods.slice().reverse())
            k.notify_keyval(t, m, Clutter.KeyState.RELEASED);
    }

    Type(text) {
        for (const ch of text) {
            if (ch === '\n')
                this._tap(Clutter.KEY_Return);
            else if (ch === '\t')
                this._tap(Clutter.KEY_Tab);
            else
                this._tap(Clutter.unicode_to_keysym(ch.codePointAt(0)));
        }
    }

    Keys(combo) {
        const MOD = {ctrl: Clutter.KEY_Control_L, shift: Clutter.KEY_Shift_L,
            alt: Clutter.KEY_Alt_L, super: Clutter.KEY_Super_L};
        const parts = combo.toLowerCase().split('+');
        const key = parts.pop();
        const NAMED = {enter: Clutter.KEY_Return, return: Clutter.KEY_Return, tab: Clutter.KEY_Tab,
            backspace: Clutter.KEY_BackSpace, escape: Clutter.KEY_Escape, delete: Clutter.KEY_Delete,
            space: Clutter.KEY_space, left: Clutter.KEY_Left, right: Clutter.KEY_Right,
            up: Clutter.KEY_Up, down: Clutter.KEY_Down, home: Clutter.KEY_Home, end: Clutter.KEY_End,
            page_up: Clutter.KEY_Page_Up, page_down: Clutter.KEY_Page_Down, insert: Clutter.KEY_Insert,
            f1: Clutter.KEY_F1, f2: Clutter.KEY_F2, f3: Clutter.KEY_F3, f4: Clutter.KEY_F4,
            f5: Clutter.KEY_F5, f6: Clutter.KEY_F6, f7: Clutter.KEY_F7, f8: Clutter.KEY_F8,
            f9: Clutter.KEY_F9, f10: Clutter.KEY_F10, f11: Clutter.KEY_F11, f12: Clutter.KEY_F12};
        const keyval = NAMED[key] ?? Clutter.unicode_to_keysym(key.codePointAt(0));
        this._tap(keyval, parts.map(p => MOD[p]).filter(Boolean));
    }

    Indicator(state, text, level) {
        this._ext._indicator?.update(state, text, level);
    }

    Help(title, text) {
        this._ext._help?.present(title, text);
    }

    SetMode(mode) {
        this._ext._button?.setMode(mode);
    }

    destroy() {
        this._vkbd = null;
    }
}

export default class FedoraVoiceExtension extends Extension {
    enable() {
        // D-Bus first: if a piece of UI fails on a future GNOME, voice
        // control of windows still works.
        this._service = new Service(this);
        this._dbus = Gio.DBusExportedObject.wrapJSObject(IFACE, this._service);
        this._dbus.export(Gio.DBus.session, OBJECT_PATH);
        this._nameId = Gio.bus_own_name_on_connection(Gio.DBus.session, BUS_NAME,
            Gio.BusNameOwnerFlags.REPLACE, null, null);

        try {
            // Not reactive, so it never takes clicks.
            this._indicator = new Indicator();
            Main.layoutManager.addTopChrome(this._indicator);
            this._help = new HelpCard();
            Main.layoutManager.addTopChrome(this._help);
        } catch (e) {
            console.error('fedora-voice: indicator failed', e);
        }
        try {
            this._button = new ModeButton();
            Main.panel.addToStatusArea(this.uuid, this._button, 0, 'right');
        } catch (e) {
            console.error('fedora-voice: top-bar button failed', e);
        }

        // Ask the daemon for its current mode so the icon is right after login.
        runCtl(['mode', '--refresh']);
    }

    disable() {
        if (this._nameId) {
            Gio.bus_unown_name(this._nameId);
            this._nameId = 0;
        }
        this._dbus?.unexport();
        this._dbus = null;
        this._service?.destroy();
        this._service = null;
        this._button?.destroy();
        this._button = null;
        this._help?.destroy();
        this._help = null;
        this._indicator?.destroy();
        this._indicator = null;
    }
}
