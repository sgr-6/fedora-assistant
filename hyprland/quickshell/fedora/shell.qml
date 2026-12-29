// Fedora voice assistant: the listening box and help card for Hyprland.
// Raw black and white, square corners, like the bar.
// It only watches small files the assistant writes in
// $XDG_RUNTIME_DIR/fedora-assistant/ (indicator.json, help.json), so no
// process is started per update.
// Start: qs -c fedora -n   (Hyprland starts it from user_startup.lua)
import Quickshell
import Quickshell.Io
import Quickshell.Wayland
import QtQuick

ShellRoot {
    id: root
    readonly property string dir: (Quickshell.env("XDG_RUNTIME_DIR") || "/run/user/1000") + "/fedora-assistant"
    readonly property string mono: "JetBrains Mono"

    property string state: "hide"
    property string text: ""
    property real level: 0
    readonly property var glyphs: ({ listening: "●", thinking: "…", done: "✓", error: "✗",
                                     confirm: "?", typing: "⌨", timer: "◷" })
    readonly property bool shown: state !== "hide" && state !== "idle"

    FileView {
        id: ind
        path: root.dir + "/indicator.json"
        watchChanges: true
        printErrors: false
        onFileChanged: reload()
        // The file may not exist yet (the box can start before the assistant
        // at login) and a missing file is not watched: retry until it loads.
        onLoadFailed: indRetry.start()
        onLoaded: {
            try {
                const d = JSON.parse(text());
                root.state = d.state; root.text = d.text || ""; root.level = d.level || 0;
                if (d.state === "done" || d.state === "error") {
                    hideTimer.interval = d.state === "error" ? 2500 : 1600;
                    hideTimer.restart();
                } else {
                    hideTimer.stop();
                }
            } catch (e) {}
        }
    }
    Timer { id: hideTimer; onTriggered: root.state = "hide" }
    Timer { id: indRetry; interval: 1000; onTriggered: ind.reload() }
    Timer { id: helpRetry; interval: 1000; onTriggered: help.reload() }

    PanelWindow {
        id: box
        visible: root.shown
        anchors { top: true }
        margins { top: 40 }
        exclusionMode: ExclusionMode.Ignore
        exclusiveZone: 0
        WlrLayershell.layer: WlrLayer.Overlay
        WlrLayershell.namespace: "fedora-voice"
        WlrLayershell.keyboardFocus: WlrKeyboardFocus.None
        mask: Region {}
        color: "transparent"
        implicitWidth: row.implicitWidth + 28
        implicitHeight: 32

        Rectangle {
            anchors.fill: parent
            color: "#000000"
            border.width: 1
            border.color: root.state === "listening" && root.level === 0 && root.text === "" ? "#3a3a3a" : "#ffffff"
            radius: 0

            Row {
                id: row
                anchors.centerIn: parent
                spacing: 10

                Text {
                    text: root.glyphs[root.state] || ""
                    color: "#ffffff"
                    font { family: root.mono; bold: true; pixelSize: 13 }
                    anchors.verticalCenter: parent.verticalCenter
                }
                Row {
                    visible: root.state === "listening"
                    spacing: 2
                    height: 14
                    anchors.verticalCenter: parent.verticalCenter
                    Repeater {
                        model: 5
                        Rectangle {
                            required property int index
                            readonly property bool on: root.level * 5 > index
                            width: 3
                            height: on ? 3 + Math.round(11 * Math.min(1, root.level * 5 - index)) : 3
                            anchors.bottom: parent.bottom
                            color: on ? "#ffffff" : "#3a3a3a"
                            radius: 0
                            Behavior on height { NumberAnimation { duration: 90 } }
                        }
                    }
                }
                Text {
                    visible: root.text !== ""
                    text: root.text
                    color: "#ffffff"
                    font { family: root.mono; bold: true; pixelSize: 13 }
                    anchors.verticalCenter: parent.verticalCenter
                }
            }
        }
    }

    // ---------- help card ----------
    property string helpTitle: ""
    property string helpText: ""
    property bool helpShown: false
    FileView {
        id: help
        path: root.dir + "/help.json"
        watchChanges: true
        printErrors: false
        readonly property real started: Date.now() / 1000
        onFileChanged: reload()
        onLoadFailed: helpRetry.start()
        onLoaded: {
            try {
                const d = JSON.parse(text());
                if (d.t < started) return;   // an old card from before this start
                root.helpTitle = d.title; root.helpText = d.text; root.helpShown = true;
                helpTimer.restart();
            } catch (e) {}
        }
    }
    Timer { id: helpTimer; interval: 20000; onTriggered: root.helpShown = false }

    PanelWindow {
        visible: root.helpShown
        exclusionMode: ExclusionMode.Ignore
        exclusiveZone: 0
        WlrLayershell.layer: WlrLayer.Overlay
        WlrLayershell.namespace: "fedora-help"
        WlrLayershell.keyboardFocus: WlrKeyboardFocus.None
        color: "transparent"
        implicitWidth: col.implicitWidth + 36
        implicitHeight: col.implicitHeight + 28

        Rectangle {
            anchors.fill: parent
            color: "#000000"
            border.width: 1
            border.color: "#ffffff"
            radius: 0
            Column {
                id: col
                anchors.centerIn: parent
                spacing: 6
                Text {
                    text: root.helpTitle
                    color: "#ffffff"
                    font { family: root.mono; bold: true; pixelSize: 13 }
                }
                Text {
                    text: root.helpText
                    color: "#cfcfcf"
                    font { family: root.mono; pixelSize: 12 }
                }
            }
            MouseArea { anchors.fill: parent; onClicked: root.helpShown = false }
        }
    }
}
