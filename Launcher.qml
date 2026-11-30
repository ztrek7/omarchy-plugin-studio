import QtQuick
import Quickshell

Item {
    property var shell: null
    function open() {
        Quickshell.execDetached(["bash", decodeURIComponent(Qt.resolvedUrl("run").toString().replace(/^file:\/\//, ""))])
        if (shell) Qt.callLater(function() { shell.hide("io.github.ztrek7.plugin-studio") })
    }
    function close() {}
}
