pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "ui" as UI

Item {
    id: root
    property var catalog: []
    property var installed: []
    property var scans: ({})
    property bool busy: false
    property bool loading: false
    property string loadMessage: ""
    property string operation: ""
    property string operationUrl: ""
    property bool verifiedOnly: true
    property var selectedCategories: []
    property string query: ""
    property int sortIndex: 0
    property var selectedPlugin: null
    readonly property bool detailsOpen: details.opened
    signal refreshRequested()
    // revision is the scanned commit, if any, for a remote check before installation.
    signal installRequested(string url, string revision, string warning)
    signal scanRequested(string url)
    readonly property var categoryNames: {
        let names = []
        catalog.forEach(p => p.categories.forEach(c => { if (names.indexOf(c) < 0) names.push(c) }))
        return names.sort((a, b) => a.localeCompare(b))
    }
    readonly property var results: {
        let term = query.toLowerCase().trim()
        let found = catalog.filter(p => (!verifiedOnly || p.verified)
            && (!selectedCategories.length || p.categories.some(c => selectedCategories.indexOf(c) >= 0))
            && (!term || (p.name + " " + p.description + " " + p.author + " " + p.tags.join(" ")).toLowerCase().indexOf(term) >= 0))
        return found.sort((a, b) => {
            if (sortIndex === 0) return (b.stars ?? -1) - (a.stars ?? -1) || a.name.localeCompare(b.name)
            if (sortIndex === 1) return (b.hearts ?? -1) - (a.hearts ?? -1) || a.name.localeCompare(b.name)
            if (sortIndex === 2) return b.updated.localeCompare(a.updated) || a.name.localeCompare(b.name)
            return a.name.localeCompare(b.name)
        })
    }
    readonly property var selectedScan: selectedPlugin ? scans[selectedPlugin.repo] : null
    function toggleCategory(category) {
        selectedCategories = selectedCategories.indexOf(category) >= 0 ? selectedCategories.filter(c => c !== category) : selectedCategories.concat([category])
    }
    function repoKey(value) {
        return String(value || "").replace(/^git@github.com:/, "https://github.com/").replace(/^ssh:\/\/git@github.com\//, "https://github.com/").replace(/\/$/, "").replace(/\.git$/, "").replace(/^https:\/\/github.com\/(.*)$/, (all, path) => "https://github.com/" + path.toLowerCase())
    }
    function isInstalled(plugin) {
        return installed.some(p => (p.id === plugin.id) || (p.remote && repoKey(p.remote) === repoKey(plugin.repo)))
    }
    function social(plugin) { return "♥ " + (plugin.hearts === null ? "—" : plugin.hearts.toLocaleString()) + "   ★ " + (plugin.stars === null ? "—" : plugin.stars.toLocaleString()) }
    function installLabel(plugin) {
        return isInstalled(plugin) ? "Installed" : busy && operation === "install" && operationUrl === plugin.repo ? "Installing…" : plugin.installAvailable ? "Install" : "Manual setup"
    }
    function install(plugin) {
        if (busy || isInstalled(plugin) || !plugin.installAvailable) return
        const scan = scans[plugin.repo]
        const verified = plugin.verified ? plugin.verificationCommit || "" : ""
        const warnings = []
        if (scan?.verdict === "malicious") warnings.push("The source scan found serious warning patterns.")
        if (scan?.complete === false || scan?.error) warnings.push("The source scan did not finish.")
        if (!plugin.verified && !scan?.revision && !scan?.error) warnings.push("This listing has no verified commit or source scan.")
        if (verified && scan?.revision && scan.revision !== verified)
            warnings.push("The scanned commit differs from the verified marketplace listing.")
        if (plugin.verified && !verified) warnings.push("The marketplace did not provide a verified commit.")
        installRequested(plugin.repo, scan?.revision || verified, warnings.join(" "))
    }
    function closeDetails() { details.close() }
    function focusSearch() { marketSearch.forceActiveFocus() }
    // Returns true when there was a search to clear, so Escape doesn't also close the window.
    function clearSearch() {
        if (!marketSearch.activeFocus || !query) return false
        query = ""
        return true
    }
    function openDetails(plugin) { selectedPlugin = plugin; details.open() }
    onResultsChanged: grid.positionViewAtBeginning()
    ColumnLayout {
        anchors.fill: parent
        spacing: 10
        RowLayout {
            Layout.fillWidth: true
            TextField {
                id: marketSearch
                objectName: "marketSearch"
                Layout.fillWidth: true
                implicitHeight: 38
                placeholderText: "Search plugins, descriptions, or authors…"
                text: root.query
                onTextEdited: root.query = text
                color: UI.StudioTheme.foreground
                placeholderTextColor: UI.StudioTheme.muted
                selectionColor: UI.StudioTheme.selected
                selectedTextColor: UI.StudioTheme.foreground
                background: Rectangle { color: UI.StudioTheme.surface; border.color: UI.StudioTheme.border; radius: 8 }
            }
            CheckBox {
                id: verified
                objectName: "verifiedOnly"
                checked: root.verifiedOnly
                onToggled: root.verifiedOnly = checked
                text: "Verified only"
                contentItem: UI.Label { text: verified.text; leftPadding: 27; verticalAlignment: Text.AlignVCenter; font.pixelSize: 12 }
                indicator: Rectangle {
                    x: 3; y: (verified.height - 18) / 2
                    width: 18; height: 18; radius: 4
                    color: verified.checked ? UI.StudioTheme.accent : UI.StudioTheme.surface
                    border.color: verified.activeFocus ? UI.StudioTheme.foreground : UI.StudioTheme.border
                    UI.Label { anchors.centerIn: parent; text: verified.checked ? "✓" : ""; color: UI.StudioTheme.accentText; font.pixelSize: 13 }
                }
            }
            UI.Filter {
                objectName: "marketSort"
                model: ["Most starred", "Most hearts", "Recently updated", "Name A–Z"]
                currentIndex: root.sortIndex
                onActivated: root.sortIndex = currentIndex
            }
        }
        Flow {
            Layout.fillWidth: true
            spacing: 6
            UI.ActionButton { text: "All categories"; primary: !root.selectedCategories.length; implicitHeight: 28; onClicked: root.selectedCategories = [] }
            Repeater {
                model: root.categoryNames
                delegate: UI.ActionButton {
                    required property string modelData
                    text: modelData
                    primary: root.selectedCategories.indexOf(modelData) >= 0
                    implicitHeight: 28
                    onClicked: root.toggleCategory(modelData)
                }
            }
        }
        RowLayout {
            Layout.fillWidth: true
            UI.Label { Layout.fillWidth: true; text: root.results.length + " plugins" + (root.selectedCategories.length ? " · " + root.selectedCategories.join(" or ") : ""); font.pixelSize: 11; color: UI.StudioTheme.muted; elide: Text.ElideRight }
            UI.ActionButton { text: root.loading ? "Loading…" : "Refresh catalog"; implicitHeight: 30; enabled: !root.loading; onClicked: root.refreshRequested() }
        }
        UI.Label { Layout.fillWidth: true; text: "Verified describes the marketplace's listed commit, not a security audit. Installs start disabled; enable them in My plugins."; font.pixelSize: 10; color: UI.StudioTheme.muted; wrapMode: Text.Wrap }
        UI.Label { visible: !!root.loadMessage && !root.loading; Layout.fillWidth: true; text: root.loadMessage; font.pixelSize: 11; color: UI.StudioTheme.muted; wrapMode: Text.Wrap }
        GridView {
            id: grid
            objectName: "marketGrid"
            Layout.fillWidth: true
            Layout.fillHeight: true
            clip: true
            cellWidth: Math.max(1, width / Math.max(1, Math.floor(width / 285)))
            cellHeight: 322
            model: root.results
            cacheBuffer: 100
            ScrollBar.vertical: UI.ScrollBar {}
            delegate: Rectangle {
                id: card
                required property var modelData
                width: grid.cellWidth - 12
                height: grid.cellHeight - 12
                radius: 10
                color: UI.StudioTheme.surface
                border.color: UI.StudioTheme.border
                ColumnLayout {
                    anchors.fill: parent
                    anchors.margins: 10
                    spacing: 7
                    Rectangle {
                        Layout.fillWidth: true
                        Layout.preferredHeight: 120
                        radius: 6
                        color: UI.StudioTheme.hover
                        clip: true
                        Image {
                            id: thumbnail
                            objectName: "marketThumbnail"
                            anchors.fill: parent
                            source: root.visible ? card.modelData.thumbnail : ""
                            sourceSize: Qt.size(560, 320)
                            asynchronous: true
                            fillMode: Image.PreserveAspectFit
                        }
                        UI.Label { anchors.centerIn: parent; visible: thumbnail.status !== Image.Ready; text: card.modelData.name.slice(0, 1).toUpperCase(); font.pixelSize: 42; color: UI.StudioTheme.muted }
                        MouseArea { anchors.fill: parent; cursorShape: Qt.PointingHandCursor; onClicked: root.openDetails(card.modelData) }
                    }
                    UI.Label { Layout.fillWidth: true; text: card.modelData.name; font.weight: Font.DemiBold; elide: Text.ElideRight }
                    UI.Label { Layout.fillWidth: true; text: card.modelData.description; maximumLineCount: 2; wrapMode: Text.Wrap; elide: Text.ElideRight; font.pixelSize: 11; color: UI.StudioTheme.muted; Layout.preferredHeight: 32 }
                    RowLayout {
                        Layout.fillWidth: true
                        UI.Label { text: root.social(card.modelData); font.pixelSize: 11 }
                        Item { Layout.fillWidth: true }
                        UI.Label { text: card.modelData.verified ? "✓ Verified" : "Unverified"; font.pixelSize: 10; color: UI.StudioTheme.muted }
                    }
                    RowLayout {
                        Layout.fillWidth: true
                        UI.ActionButton { text: root.installLabel(card.modelData); primary: card.modelData.installAvailable && !root.isInstalled(card.modelData); implicitHeight: 32; enabled: !root.busy && card.modelData.installAvailable && !root.isInstalled(card.modelData); onClicked: root.install(card.modelData) }
                        UI.ActionButton { text: "Details"; implicitHeight: 32; onClicked: root.openDetails(card.modelData) }
                        UI.ActionButton { text: "Scan"; implicitHeight: 32; enabled: !root.busy; onClicked: { root.openDetails(card.modelData); root.scanRequested(card.modelData.repo) } }
                        Item { Layout.fillWidth: true }
                    }
                }
            }
            UI.Label {
                anchors.centerIn: parent
                width: parent.width - 40
                text: root.loading && !root.catalog.length ? "Loading the official marketplace…" : !root.catalog.length ? "The marketplace could not be loaded. Try Refresh catalog." : "No matches. Try turning off Verified only or clearing categories."
                visible: !root.results.length
                horizontalAlignment: Text.AlignHCenter
                wrapMode: Text.Wrap
                color: UI.StudioTheme.muted
            }
        }
    }
    Popup {
        id: details
        objectName: "marketDetails"
        parent: Overlay.overlay
        anchors.centerIn: parent
        width: Math.min(parent.width - 48, 860)
        height: Math.min(parent.height - 48, 740)
        modal: true
        padding: 20
        closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutside
        Overlay.modal: Rectangle { color: UI.StudioTheme.scrim }
        background: Rectangle { color: UI.StudioTheme.background; border.color: UI.StudioTheme.border; radius: 14 }
        contentItem: ColumnLayout {
            spacing: 12
            RowLayout {
                Layout.fillWidth: true
                UI.Label { Layout.fillWidth: true; text: root.selectedPlugin?.name || ""; font.pixelSize: 23; font.weight: Font.DemiBold; elide: Text.ElideRight }
                UI.ActionButton { text: "Close"; onClicked: details.close() }
            }
            ScrollView {
                id: listingScroll
                Layout.fillWidth: true
                Layout.fillHeight: true
                contentWidth: availableWidth
                clip: true
                ScrollBar.vertical: UI.ScrollBar {
                    parent: listingScroll
                    anchors.right: parent.right
                    anchors.top: parent.top
                    anchors.bottom: parent.bottom
                }
                ColumnLayout {
                    width: parent.width
                    spacing: 12
                    Rectangle {
                        Layout.fillWidth: true
                        Layout.preferredHeight: visible ? 270 : 0
                        visible: !!root.selectedPlugin?.image
                        color: UI.StudioTheme.surface
                        Image {
                            id: detailImage
                            anchors.fill: parent
                            source: details.opened ? root.selectedPlugin?.image || "" : ""
                            sourceSize: Qt.size(1500, 850)
                            asynchronous: true
                            fillMode: Image.PreserveAspectFit
                        }
                        UI.Label { anchors.centerIn: parent; visible: detailImage.status !== Image.Ready; text: detailImage.status === Image.Error ? "Preview unavailable" : "Loading preview…"; color: UI.StudioTheme.muted }
                    }
                    UI.Label { Layout.fillWidth: true; text: root.selectedPlugin ? "by " + root.selectedPlugin.author + " · " + root.selectedPlugin.categories.join(" · ") + "\n" + root.social(root.selectedPlugin) : ""; color: UI.StudioTheme.muted; font.pixelSize: 12; wrapMode: Text.Wrap }
                    UI.Label { Layout.fillWidth: true; text: root.selectedPlugin?.description || ""; wrapMode: Text.Wrap }
                    UI.Label { Layout.fillWidth: true; text: root.selectedPlugin?.verification || ""; color: UI.StudioTheme.muted; font.pixelSize: 12; wrapMode: Text.Wrap }
                    RowLayout {
                        UI.ActionButton { objectName: "marketInstall"; text: root.selectedPlugin ? root.installLabel(root.selectedPlugin) : "Install"; primary: true; enabled: !!root.selectedPlugin?.installAvailable && !root.busy && !root.isInstalled(root.selectedPlugin); onClicked: root.install(root.selectedPlugin) }
                        UI.ActionButton { objectName: "marketScan"; text: root.busy && root.operation === "market_scan" && root.operationUrl === root.selectedPlugin?.repo ? "Scanning…" : "Scan for security risk"; enabled: !!root.selectedPlugin && !root.busy; onClicked: root.scanRequested(root.selectedPlugin.repo) }
                        UI.ActionButton { text: "Website ↗"; onClicked: Qt.openUrlExternally(root.selectedPlugin.url) }
                    }
                    UI.Label { Layout.fillWidth: true; text: root.selectedPlugin?.installAvailable ? "Installed plugins start disabled. Enable them from My plugins when you're ready." : root.selectedPlugin?.installNote || "This listing requires manual setup. Open its website for instructions."; color: UI.StudioTheme.muted; font.pixelSize: 11; wrapMode: Text.Wrap }
                    UI.Label { visible: !!root.selectedScan?.revision; Layout.fillWidth: true; text: "We check that the remote still matches this scan before installing. Omarchy fetches again, so installation can still receive a newer commit."; color: UI.StudioTheme.muted; font.pixelSize: 11; wrapMode: Text.Wrap }
                    UI.Label { Layout.fillWidth: true; text: root.selectedPlugin?.repo || ""; font.pixelSize: 11; color: UI.StudioTheme.muted; wrapMode: Text.WrapAnywhere }
                    UI.Label { visible: !!root.selectedScan?.error; Layout.fillWidth: true; text: root.selectedScan?.error || ""; color: UI.StudioTheme.danger; wrapMode: Text.Wrap }
                    UI.SecurityVerdict {
                        visible: !!root.selectedScan?.verdict
                        Layout.fillWidth: true
                        scan: root.selectedScan?.verdict ? root.selectedScan : null
                    }
                }
            }
        }
    }
}
