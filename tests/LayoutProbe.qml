import QtQuick
import QtTest as Test
import Quickshell
import "file:///usr/share/omarchy/shell/Commons" as Omarchy
import "."

App {
    id: app
    property bool clickedRow: false
    property int phase: 0
    property int ticks: 0
    property string capture: Quickshell.env("STUDIO_CAPTURE")
    Item { parent: app.windowItem; Test.TestEvent { id: input } }
    function named(name, item = windowItem) {
        if (item.objectName === name) return item
        for (let child of item.children || []) {
            let found = named(name, child)
            if (found) return found
        }
        return null
    }
    function require(value, message) {
        if (!value) { console.error("LAYOUT FAILED", phase, message); Qt.exit(1); throw new Error(message) }
    }
    function click(item) {
        require(item && item.visible && item.enabled, "clickable control")
        input.mouseClick(item, item.width / 2, item.height / 2, Qt.LeftButton, 0, 5)
    }
    function shot(name) {
        if (capture) windowItem.grabToImage(result => result.saveToFile(capture + "/" + name + ".png"))
    }
    Component.onCompleted: {
        let directory = Quickshell.env("HOME")
        Omarchy.Color.colorsFile.path = directory + "/colors.toml"
        Omarchy.Color.shellFile.path = directory + "/theme.toml"
        Omarchy.Color.userShellFile.path = directory + "/theme.toml"
    }
    Timer {
        interval: 120; repeat: true; running: true
        onTriggered: {
            app.require(++app.ticks < 100, "timeout: " + app.status)
            let editor = app.named("barEditor"), row = app.named("barRow-left/0")
            if (app.busy) return
            switch (app.phase) {
            case 0:
                if (!app.plugins.length) return
                if (Quickshell.env("SMALL") === "1") {
                    app.windowItem.Window.window.width = 920
                    app.windowItem.Window.window.height = 640
                }
                app.require(app.typeOptions.includes("Unknown"), "unknown manifest type")
                app.typeSelection = "Unknown"
                app.named("origin").currentIndex = 0
                app.require(app.filtered.length === 1 && !app.filtered[0].kinds.length, "unknown type filter")
                app.typeSelection = "All types"
                app.named("origin").currentIndex = 2
                let type = app.named("typeFilter")
                type.activated(app.typeOptions.indexOf("panel"))
                app.named("search").text = "Forecast"
                app.named("stateFilter").currentIndex = 1
                app.require(app.filtered.length === 1 && app.filtered[0].id === "example.weather", "combined multi-kind filter")
                Qt.callLater(() => app.shot("types"))
                app.phase++; break
            case 1:
                app.resetFilters()
                app.click(app.named("nav-bar")); app.phase++; break
            case 2:
                if (!row || row.width <= 1 || row.height <= 1) return
                app.require(!editor.dirty && editor.groups.center.length === 1, "effective layout")
                if (!app.clickedRow) {
                    app.shot("layout")
                    app.click(row)
                    app.clickedRow = true
                    return
                }
                app.require(row.activeFocus && editor.selected === row.modelData.key, "row took keyboard focus")
                input.keyClick(Qt.Key_Down, 0, 5)
                app.phase++; break
            case 3:
                app.require(editor.dirty && editor.groups.left[1].key === "left/0", "keyboard reorder")
                app.click(app.named("layoutReset")); app.phase++; break
            case 4:
                app.require(!editor.dirty && editor.groups.left[0].key === "left/0", "cancel draft")
                input.mousePress(row, 10, 10, Qt.LeftButton, 0, 5)
                input.mouseMove(row, 30, 12, 20, Qt.LeftButton, 0)
                app.phase++; break
            case 5:
                app.require(editor.dragging === "left/0", "mouse drag started")
                let target = app.named("barDrop-centerEnd")
                input.mouseMove(target, target.width/2, target.height/2, 20, Qt.LeftButton, 0)
                app.phase++; break
            case 6:
                let dest = app.named("barDrop-centerEnd")
                input.mouseRelease(dest, dest.width/2, dest.height/2, Qt.LeftButton, 0, 5)
                app.phase++; break
            case 7:
                app.require(editor.groups.centerEnd[0]?.key === "left/0" && editor.dirty, "drop into empty section")
                app.click(app.named("layoutApply")); app.phase++; break
            case 8:
                if (Quickshell.env("LATE_BAR_EDIT") === "1") {
                    app.require(app.failed && editor.dirty && editor.notice.includes("Save conflict") &&
                        editor.notice.includes(".plugin-studio-recovery/"), "conflict and recovery path visible")
                } else {
                    app.require(!editor.dirty && editor.notice.includes("Backup:"), "verified Apply: " + editor.notice)
                }
                app.click(app.named("nav-settings")); app.phase++; break
            case 9:
                app.require(!app.automaticChecks && app.checkHours === 6, "opt-in defaults")
                app.shot("settings")
                app.click(app.named("autoCheck")); app.phase++; break
            case 10:
                if (!app.automaticChecks) return
                app.named("autoInterval").activated(1); app.phase++; break
            case 11:
                if (app.checkHours !== 3) return
                app.click(app.named("autoCheck")); app.phase++; break
            case 12:
                if (app.automaticChecks) return
                app.click(app.named("nav-updates"))
                app.named("updateView").currentIndex = 1
                app.require(app.filtered.length === 1 && app.filtered[0].id === "example.weather", "failed results from closed-window check")
                app.require(!app.checks["example.metrics"] && app.scheduledSummary.includes("failed"), "stale revision excluded")
                app.shot("updates")
                app.phase++; break
            case 13:
                console.log("LAYOUT AND SETTINGS PASSED")
                Qt.quit()
            }
        }
    }
}
