import QtQuick
import QtQuick.Layouts

// Shows a scan's verdict (safe, risky, or signs of malicious behaviour),
// the plain-language reasons, and optionally where each concern was found.
ColumnLayout {
    id: root
    property var scan: null
    property bool showWhere: false
    readonly property string verdict: scan?.verdict || ""
    readonly property var findings: scan?.findings || []
    onScanChanged: showWhere = false
    spacing: 9

    Label {
        Layout.fillWidth: true
        wrapMode: Text.Wrap
        font.weight: Font.DemiBold
        objectName: "securityVerdict"
        text: StudioTheme.verdictText(root.scan)
        color: StudioTheme.verdictColor(root.verdict)
    }
    Label {
        visible: root.verdict === "safe" && root.scan?.complete !== false
        Layout.fillWidth: true
        text: "Pattern check only; dependencies, downloaded code, and runtime behavior are not audited."
        color: StudioTheme.muted
        font.pixelSize: 12
        wrapMode: Text.Wrap
    }
    Repeater {
        model: root.scan?.reasons || []
        delegate: Label {
            required property string modelData
            Layout.fillWidth: true
            text: "•  " + modelData
            font.pixelSize: 12
            wrapMode: Text.Wrap
        }
    }
    ActionButton {
        objectName: "securityWhereToggle"
        visible: root.findings.length > 0
        implicitHeight: 30
        text: root.showWhere ? "Hide where" : "Show where"
        onClicked: root.showWhere = !root.showWhere
    }
    Repeater {
        model: root.showWhere ? root.findings : []
        delegate: Label {
            required property var modelData
            Layout.fillWidth: true
            text: (modelData.path ? modelData.path + (modelData.line ? ":" + modelData.line : "") + "  ·  " : "") + modelData.title
            color: modelData.verdict === "malicious" ? StudioTheme.malicious : StudioTheme.muted
            font.family: "Adwaita Mono"
            font.pixelSize: 10
            wrapMode: Text.WrapAnywhere
        }
    }
    Label {
        objectName: "securityOmittedLocations"
        visible: root.showWhere && (root.scan?.omittedFindings || 0) > 0
        Layout.fillWidth: true
        text: (root.scan?.omittedFindings || 0) + " additional locations omitted from this list. All findings are included in the verdict and reasons."
        color: StudioTheme.muted
        font.pixelSize: 10
        wrapMode: Text.Wrap
    }
    Repeater {
        model: root.scan?.limitations || []
        delegate: Label {
            required property string modelData
            Layout.fillWidth: true
            text: modelData
            color: StudioTheme.muted
            font.pixelSize: 10
            wrapMode: Text.Wrap
        }
    }
    Label {
        visible: !!root.scan?.revision
        Layout.fillWidth: true
        text: "Checked " + (root.scan?.revision || "").slice(0, 12) + " · static patterns, not a safety guarantee"
        color: StudioTheme.muted
        font.pixelSize: 10
        wrapMode: Text.Wrap
    }
}
