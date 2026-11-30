import QtQuick
import QtQuick.Controls as Controls

Controls.ScrollBar {
    id: root
    contentItem: Rectangle {
        implicitWidth: 6
        implicitHeight: 6
        radius: 3
        color: root.pressed ? StudioTheme.accent : StudioTheme.muted
        visible: root.size < 1
        opacity: root.active ? 0.8 : 0.35
    }
    background: Rectangle { color: "transparent" }
}
