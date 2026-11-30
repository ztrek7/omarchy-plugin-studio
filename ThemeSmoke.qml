import QtQuick
import Quickshell
import "ui" as UI
import "file:///usr/share/omarchy/shell/Commons" as Omarchy

App {
    id: app
    property int phase: 0
    property int ticks: 0
    function find(item, name) {
        if (item.objectName === name) return item
        for (let child of item.children || []) {
            let match = find(child, name)
            if (match) return match
        }
        return null
    }
    function require(value, message) {
        if (!value) { console.error("THEME FAILED: " + message); Qt.exit(1); throw new Error(message) }
    }
    Component.onCompleted: {
        let directory = Quickshell.env("PLUGIN_STUDIO_TEST_THEME_DIR")
        require(directory.indexOf("/tmp/") === 0, "isolated fixture directory")
        Omarchy.Color.colorsFile.path = directory + "/theme/colors.toml"
        Omarchy.Color.shellFile.path = directory + "/theme/shell.toml"
        Omarchy.Color.userShellFile.path = directory + "/user-shell.toml"
    }
    Timer {
        interval: 200
        repeat: true
        running: true
        onTriggered: {
            app.ticks++
            if (app.ticks > 50) { console.error("THEME FAILED: theme did not reload"); Qt.exit(1) }
            let button = app.find(app.windowItem, "addPluginButton")
            if (app.phase === 0 && app.windowItem.color.toString() === "#111111") {
                app.require(UI.StudioTheme.foreground.toString() === "#eeeeee", "dark foreground")
                app.require(button.background.color.toString() === "#dddddd", "dark primary button")
                app.require(button.contentItem.color.toString() === "#000000", "contrast on light accent")
                app.phase = 1
                console.log("THEME DARK PASSED")
            } else if (app.phase === 1 && app.windowItem.color.toString() === "#eee9f9" && button.background.color.toString() === "#442288") {
                app.require(UI.StudioTheme.foreground.toString() === "#222228", "light shell override")
                app.require(button.contentItem.color.toString() === "#ffffff", "contrast on dark accent")
                app.require(app.find(app.windowItem, "origin").currentIndex === 2, "theme switch preserves default filter")
                app.windowItem.grabToImage(function(result) {
                    result.saveToFile(Quickshell.env("PLUGIN_STUDIO_TEST_THEME_DIR") + "/light-preview.png")
                    console.log("THEME LIGHT PASSED")
                    Qt.quit()
                })
                app.phase = 2
            }
        }
    }
}
