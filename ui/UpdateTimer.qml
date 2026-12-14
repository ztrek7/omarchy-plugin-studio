pragma Singleton
import QtQuick
import Quickshell
import Quickshell.Io

Scope {
    id: root
    property int widgets: 0
    property bool optedIn: false
    property int hours: 6
    property double lastAll: 0
    function attach() { widgets++; if (widgets === 1) { options.reload(); journal.reload(); tick() } }
    function detach() { widgets = Math.max(0, widgets - 1) }
    readonly property string directory: (Quickshell.env("XDG_CONFIG_HOME") || Quickshell.env("HOME") + "/.config") + "/plugin-studio"
    function tick() {
        let elapsed = Date.now() / 1000 - lastAll
        if (widgets && optedIn && !job.running && (elapsed < 0 || elapsed >= hours * 3600)) job.running = true
    }
    FileView {
        id: options
        path: root.directory + "/schedule.json"
        watchChanges: true
        printErrors: false
        onFileChanged: reload()
        onLoadFailed: root.optedIn = false
        onLoaded: {
            try {
                let pref = JSON.parse(text())
                root.hours = pref.hours
                root.optedIn = pref.enabled === true && [1, 3, 6, 12, 24].includes(pref.hours)
            } catch (_) { root.optedIn = false }
        }
    }
    FileView {
        id: journal
        path: (Quickshell.env("XDG_STATE_HOME") || Quickshell.env("HOME") + "/.local/state") + "/plugin-studio/update-state.json"
        watchChanges: true; printErrors: false
        onFileChanged: reload()
        onLoaded: { try { root.lastAll = Number(JSON.parse(text()).lastAll) || 0 } catch (_) { root.lastAll = 0 } }
        onLoadFailed: root.lastAll = 0
    }
    onOptedInChanged: if (optedIn) tick()
    Timer {
        interval: 60000
        running: root.widgets > 0
        repeat: true
        onTriggered: { options.reload(); if (root.optedIn) journal.reload(); root.tick() }
    }
    Process {
        id: job
        command: ["python3", "-B", decodeURIComponent(Qt.resolvedUrl("../backend.py").toString().replace(/^file:\/\//, "")), '{"action":"scheduled"}']
    }
}
