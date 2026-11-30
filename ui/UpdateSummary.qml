import QtQuick
import QtQuick.Layouts

ColumnLayout {
    id: root
    objectName: "updateSummary"
    property var evidence: null
    property string legacyChanges: ""
    property bool expanded: false
    readonly property var commits: evidence?.commits || []
    onEvidenceChanged: expanded = false
    onLegacyChangesChanged: expanded = false
    spacing: 7
    Label { text: "CHANGES"; color: StudioTheme.muted; font.pixelSize: 9; font.letterSpacing: 1.5 }
    Label {
        Layout.fillWidth: true
        text: root.commits.length ? root.evidence.source : "Update descriptions unavailable. Check the source before updating."
        font.pixelSize: 10; color: StudioTheme.muted; wrapMode: Text.Wrap
    }
    Repeater {
        model: root.commits.slice(0, 3)
        delegate: Label {
            required property var modelData
            Layout.fillWidth: true
            text: "• " + (modelData.kind === "Change" ? "" : modelData.kind + ": ") + modelData.description + (modelData.breaking ? " (author marks a breaking change)" : "")
            wrapMode: Text.Wrap; font.pixelSize: 12
        }
    }
    Label {
        objectName: "updateMoreChanges"
        visible: (root.evidence?.commitCount || 0) > 3
        text: Math.max(0, (root.evidence?.commitCount || 0) - 3) + " more commits · see details"
        font.pixelSize: 10; color: StudioTheme.muted
    }
    Repeater {
        model: root.evidence?.facts || []
        delegate: Label {
            required property string modelData
            Layout.fillWidth: true; text: modelData; wrapMode: Text.Wrap; font.pixelSize: 11
        }
    }
    Repeater {
        model: root.evidence?.limitations || []
        delegate: Label {
            required property string modelData
            Layout.fillWidth: true; text: modelData; wrapMode: Text.Wrap; font.pixelSize: 11; color: StudioTheme.warning
        }
    }
    ActionButton {
        objectName: "updateDetailsToggle"
        visible: !!root.evidence || !!root.legacyChanges
        text: root.expanded ? "Hide details" : "View details"
        implicitHeight: 30
        onClicked: root.expanded = !root.expanded
    }
    Label {
        objectName: "updateTechnicalDetails"
        visible: root.expanded
        Layout.fillWidth: true; font.family: "Adwaita Mono"; font.pixelSize: 10; color: StudioTheme.muted; wrapMode: Text.WrapAnywhere
        text: root.evidence ? "Installed: " + root.evidence.baseRevision + "\nIncoming: " + root.evidence.revision
            + "\n\n" + root.commits.map(c => c.revision.slice(0, 8) + " " + c.subject + (c.truncated ? " [subject truncated]" : "")).join("\n")
            + ((root.evidence.omittedCommits || 0) > 0 ? "\n" + root.evidence.omittedCommits + " older commit descriptions omitted." : "")
            + "\n\n" + (root.evidence.fileCount === undefined ? "" : root.evidence.fileCount + " changed files · statistics show up to 20 paths\n") + (root.evidence.statistics || "")
            : root.legacyChanges
    }
}
