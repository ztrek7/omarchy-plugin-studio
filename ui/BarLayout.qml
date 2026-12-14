pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts
import QtQuick.Controls as Controls

ColumnLayout {
    id: root
    objectName: "barEditor"
    property var original: ({})
    property var groups: ({})
    property string token: ""
    property string selected: ""
    property string dragging: ""
    property bool dirty: false
    property bool busy: false
    property string notice: ""
    property var inventory: []
    readonly property var zones: ["left", "centerBegin", "center", "centerEnd", "right", "tray"]
    readonly property var labels: ["Left", "Center start", "Center", "Center end", "Right", "Tray drawer"]
    signal readRequested()
    signal applyRequested(var draft)
    function load(data) {
        original = data.groups
        groups = data.groups
        token = data.token
        dirty = false
        selected = ""
        notice = data.message || ""
    }
    function resetDraft() { load({groups: original, token}) }
    function where(key) {
        for (let zone of zones) {
            let index = (groups[zone] || []).findIndex(e => e.key === key)
            if (index >= 0) return {zone, index}
        }
        return null
    }
    function move(key, zone, dest) {
        let from = where(key)
        if (!from || busy) return
        let next = Object.assign({}, groups)
        next[from.zone] = groups[from.zone].slice()
        let row = next[from.zone].splice(from.index, 1)[0]
        if (zone !== from.zone) next[zone] = (groups[zone] || []).slice()
        else if (dest > from.index) dest--
        next[zone].splice(dest, 0, row)
        groups = next
        selected = key
        dirty = JSON.stringify(groups) !== JSON.stringify(original)
        notice = ""
    }
    function step(amount) {
        let f = where(selected)
        if (f) move(selected, f.zone, Math.max(0,Math.min(groups[f.zone].length, f.index + (amount > 0 ? 2 : -1))))
    }
    function transfer(zone) { if (selected) move(selected, zone, (groups[zone] || []).length) }
    function draft() {
        let order = {}
        for (let z of zones) order[z] = (groups[z] || []).map(e => e.key)
        return {action:"bar_apply", token, order}
    }
    function name(entry) {
        let plugin = inventory.find(p => p.id === entry.id)
        return (plugin?.name || entry.id) + (entry.instance ? " · " + entry.instance : "")
    }
    function cancelDrag() {
        ghost.Drag.cancel()
        dragging = ""
    }
    onVisibleChanged: {
        if (!visible) cancelDrag()
        else if (!dirty) readRequested()
    }
    spacing: 9
    RowLayout {
        Layout.fillWidth: true
        Label { Layout.fillWidth: true; text: root.dirty ? "Unsaved changes" : "Drag widgets or select one to move it."; wrapMode: Text.WordWrap }
        ActionButton { text: "Reload"; enabled: !root.busy && !root.dirty; onClicked: root.readRequested() }
        ActionButton { objectName: "layoutReset"; text: "Reset"; enabled: root.dirty && !root.busy; onClicked: root.resetDraft() }
        ActionButton { objectName: "layoutApply"; text: "Apply"; primary: true; enabled: root.dirty && !root.busy; onClicked: root.applyRequested(root.draft()) }
    }
    Label { Layout.fillWidth: true; visible: !!root.notice; text: root.notice; wrapMode: Text.WrapAnywhere; font.pixelSize: 12 }
    Controls.ScrollView {
        id: scroller
        Layout.fillWidth: true; Layout.fillHeight: true
        clip: true
        contentWidth: availableWidth
        RowLayout {
            width: scroller.availableWidth
            spacing: 8
            Repeater {
                model: [["left"], ["centerBegin","center","centerEnd"], ["right","tray"]]
                delegate: ColumnLayout {
                    id: column
                    required property var modelData
                    required property int index
                    Layout.preferredWidth: 1; Layout.fillWidth: true; Layout.alignment: Qt.AlignTop
                    Label { text: ["Left","Center","Right"][column.index]; font.bold: true; font.pixelSize: 17 }
                    Repeater {
                        model: column.modelData
                        delegate: ColumnLayout {
                            id: zone
                            required property string modelData
                            Layout.fillWidth: true
                            spacing: 3
                            Label { visible: column.modelData.length > 1 && zone.modelData !== "right"; text: root.labels[root.zones.indexOf(zone.modelData)]; color: StudioTheme.muted; font.pixelSize: 11 }
                            Repeater {
                                model: root.groups[zone.modelData] || []
                                delegate: Rectangle {
                                    id: row
                                    required property var modelData
                                    required property int index
                                    objectName: "barRow-" + modelData.key
                                    Layout.fillWidth: true; implicitHeight: 36; radius: 5
                                    color: root.selected === modelData.key ? StudioTheme.selected : StudioTheme.surface
                                    border.color: over.containsDrag || activeFocus ? StudioTheme.accent : StudioTheme.border
                                    activeFocusOnTab: true
                                    Accessible.role: Accessible.ListItem
                                    Accessible.name: root.name(modelData)
                                    onActiveFocusChanged: if (activeFocus) root.selected = modelData.key
                                    Keys.onPressed: event => {
                                        if (event.key === Qt.Key_Escape) root.cancelDrag()
                                        else if (event.key === Qt.Key_Up || event.key === Qt.Key_Down) {
                                            let key = modelData.key
                                            root.selected = key
                                            root.step(event.key === Qt.Key_Up ? -1 : 1)
                                            Qt.callLater(() => root.focusRow(key))
                                        } else return
                                        event.accepted = true
                                    }
                                    Label { anchors.fill: parent; anchors.margins: 7; text: "⠿  " + root.name(row.modelData); font.pixelSize: 12; elide: Text.ElideRight; verticalAlignment: Text.AlignVCenter }
                                    MouseArea {
                                        anchors.fill: parent; preventStealing: true; enabled: !root.busy
                                        property point down
                                        onPressed: mouse => {
                                            row.forceActiveFocus()
                                            root.selected = row.modelData.key
                                            down = mapToItem(root,mouse.x,mouse.y)
                                        }
                                        onPositionChanged: mouse => {
                                            if (!pressed) return
                                            let p=mapToItem(root,mouse.x,mouse.y)
                                            if (!root.dragging && Math.abs(p.x-down.x)+Math.abs(p.y-down.y)<8) return
                                            let point = mapToItem(ghost.parent, mouse.x, mouse.y)
                                            ghost.x = point.x
                                            ghost.y = point.y
                                            root.dragging=row.modelData.key
                                            ghost.Drag.active=true
                                        }
                                        onReleased: { if (root.dragging) ghost.Drag.drop(); root.dragging="" }
                                        onCanceled: root.cancelDrag()
                                    }
                                    DropArea {
                                        id: over; anchors.fill: parent; keys: ["studioLayout"]
                                        onDropped: drop => {
                                            let key=root.dragging, dest=row.index+(drop.y>height/2?1:0), target=zone.modelData
                                            Qt.callLater(() => root.move(key,target,dest))
                                            drop.accept()
                                        }
                                    }
                                }
                            }
                            Rectangle {
                                objectName: "barDrop-" + zone.modelData
                                Layout.fillWidth: true; implicitHeight: root.dragging || !(root.groups[zone.modelData] || []).length ? 30 : 17
                                radius: 5; color: tail.containsDrag ? StudioTheme.selected : "transparent"
                                border.color: tail.containsDrag ? StudioTheme.accent : StudioTheme.border
                                Label { anchors.centerIn: parent; text: "Drop here"; font.pixelSize: 10; color: StudioTheme.muted }
                                DropArea {
                                    id: tail; anchors.fill: parent; keys: ["studioLayout"]
                                    onDropped: drop => {
                                        let key=root.dragging, target=zone.modelData
                                        Qt.callLater(() => root.move(key,target,(root.groups[target] || []).length))
                                        drop.accept()
                                    }
                                }
                            }
                        }
                    }
                }
            }
        }
    }
    function focusRow(key) {
        function find(item) {
            if (item.objectName === "barRow-"+key) { item.forceActiveFocus(); return true }
            for (let c of item.children || []) if (find(c)) return true
            return false
        }
        find(scroller)
    }
    RowLayout {
        enabled: !!root.selected && !root.busy
        ActionButton { text: "Up"; enabled: (root.where(root.selected)?.index || 0)>0; onClicked: root.step(-1) }
        ActionButton { text: "Down"; enabled: {let f=root.where(root.selected); return !!f && f.index+1<root.groups[f.zone].length}
            onClicked: root.step(1) }
        Filter {
            id: destination; objectName: "layoutDestination"; model: root.labels; Accessible.name: "Destination section"
        }
        ActionButton { objectName: "layoutMove"; text: "Move to end"; onClicked: root.transfer(root.zones[destination.currentIndex]) }
        Item { Layout.fillWidth: true }
    }
    Item { id: ghost; parent: root.Window.window?.contentItem || root; width: 1; height: 1; Drag.keys: ["studioLayout"]; Drag.hotSpot.x: 0; Drag.hotSpot.y: 0 }
}
