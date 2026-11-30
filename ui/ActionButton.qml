import QtQuick
import QtQuick.Controls

Button {
    id: root
    property bool primary: false
    property bool danger: false
    implicitHeight: 38
    implicitWidth: label.implicitWidth + 28
    hoverEnabled: true
    focusPolicy: Qt.StrongFocus
    opacity: enabled ? 1 : 0.38
    contentItem: Label {
        id: label
        text: root.text
        color: root.primary ? StudioTheme.accentText : root.danger ? StudioTheme.danger : StudioTheme.foreground
        font.pixelSize: 13
        font.weight: Font.DemiBold
        horizontalAlignment: Text.AlignHCenter
        verticalAlignment: Text.AlignVCenter
    }
    background: Rectangle {
        radius: 9
        color: root.primary ? (root.hovered ? StudioTheme.accentHover : StudioTheme.accent) : root.hovered ? StudioTheme.hover : StudioTheme.surface
        border.width: 1
        border.color: root.activeFocus ? StudioTheme.accent : root.primary ? "transparent" : StudioTheme.border
        Behavior on color { ColorAnimation { duration: 100 } }
    }
}
