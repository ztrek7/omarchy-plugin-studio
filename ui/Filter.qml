pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls

ComboBox {
    id: root
    implicitHeight: 38
    implicitWidth: 158
    leftPadding: 12
    rightPadding: 28
    contentItem: Label {
        color: StudioTheme.foreground
        textFormat: Text.PlainText
        text: root.displayText
        verticalAlignment: Text.AlignVCenter
        font.pixelSize: 12
        elide: Text.ElideRight
    }
    indicator: Label { x: root.width - 23; y: 9; text: "⌄"; color: StudioTheme.muted }
    background: Rectangle {
        color: StudioTheme.surface
        radius: 8
        border.color: root.activeFocus ? StudioTheme.accent : StudioTheme.border
    }
    delegate: ItemDelegate {
        id: option
        required property var modelData
        required property int index
        width: root.width
        highlighted: root.highlightedIndex === index
        contentItem: Label { color: StudioTheme.foreground; textFormat: Text.PlainText; text: option.modelData; font.pixelSize: 12 }
        background: Rectangle { color: option.highlighted ? StudioTheme.selected : StudioTheme.surface; radius: 6 }
    }
    popup: Popup {
        y: root.height + 5
        width: root.width
        padding: 5
        implicitHeight: contentItem.implicitHeight + 10
        background: Rectangle { color: StudioTheme.surface; border.color: StudioTheme.border; radius: 9 }
        contentItem: ListView {
            clip: true
            implicitHeight: contentHeight
            model: root.popup.visible ? root.delegateModel : null
            currentIndex: root.highlightedIndex
        }
    }
}
