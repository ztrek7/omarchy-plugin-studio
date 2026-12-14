import QtQuick
import Quickshell
import qs.Ui
import "ui" as UI

BarWidget {
    id: root
    property var shell: null
    moduleName: "io.github.ztrek7.plugin-studio"
    implicitWidth: button.implicitWidth
    implicitHeight: button.implicitHeight
    function open() {
        Quickshell.execDetached(["bash", decodeURIComponent(Qt.resolvedUrl("run").toString().replace(/^file:\/\//, ""))])
    }
    function close() {}
    Component.onCompleted: UI.UpdateTimer.attach()
    Component.onDestruction: UI.UpdateTimer.detach()
    BarIconButton {
        id: button
        anchors.fill: parent
        bar: root.bar
        text: "󰏖"
        tooltipText: "Plugin Studio"
        onPressed: function(mouseButton) {
            if (mouseButton === Qt.LeftButton) root.open()
        }
    }
}
