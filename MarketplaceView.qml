pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "ui" as UI

Item {
    id: root
    property var catalog: []
    property var installed: []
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
    property string inspectId: ""
    property string installNotice: ""
    signal inspectRequested()
    property var undiscovered: ({})
    signal inventoryRequested()
    signal refreshRequested()
    signal installRequested(string url, string revision, string warning, string listingId, string observedCommit)
    property Item detailsOrigin: null
    readonly property var categoryNames: {
        let names = []
        catalog.forEach(p => p.categories.forEach(c => { if (names.indexOf(c) < 0) names.push(c) }))
        return names.sort((a, b) => a.localeCompare(b))
    }
    readonly property var indexed: catalog.map(p => ({
        plugin: p, search: [p.name, p.id, p.repo, p.description, p.author, ...(p.tags || [])].join(" ").toLowerCase()
    }))
    readonly property var ordered: indexed.slice().sort((x, y) => {
        let a = x.plugin, b = y.plugin
        if (sortIndex === 0) return (b.stars ?? -1) - (a.stars ?? -1) || a.name.localeCompare(b.name)
        if (sortIndex === 1) return (b.hearts ?? -1) - (a.hearts ?? -1) || a.name.localeCompare(b.name)
        if (sortIndex === 2) return b.updated.localeCompare(a.updated) || a.name.localeCompare(b.name)
        return a.name.localeCompare(b.name)
    })
    readonly property var results: {
        let term = query.toLowerCase().trim()
        return ordered.filter(row => (!verifiedOnly || row.plugin.verified)
            && (!term || row.search.includes(term))
            && (!selectedCategories.length || row.plugin.categories.some(c => selectedCategories.includes(c))))
            .map(row => row.plugin)
    }
    readonly property var repositoryCounts: {
        let counts = Object.create(null)
        for (let p of catalog) {
            let key = repoKey(p.repo)
            counts[key] = (counts[key] || 0) + 1
        }
        return counts
    }
    function toggleCategory(category) {
        selectedCategories = selectedCategories.indexOf(category) >= 0 ? selectedCategories.filter(c => c !== category) : selectedCategories.concat([category])
    }
    function repoKey(value) {
        let key = String(value || "")
        if (key.startsWith("git@github.com:")) key = "https://github.com/" + key.slice("git@github.com:".length)
        else if (key.startsWith("ssh://git@github.com/")) key = "https://github.com/" + key.slice("ssh://git@github.com/".length)
        if (key.endsWith("/")) key = key.slice(0, -1)
        if (key.endsWith(".git")) key = key.slice(0, -4)
        return key.startsWith("https://github.com/") ? key.toLowerCase() : key
    }
    function installedMatch(plugin) {
        let exact = installed.find(p => p.id === plugin.id)
        if (exact) return exact
        let key = repoKey(plugin.repo)
        if (repositoryCounts[key] !== 1) return null
        let matches = installed.filter(p => p.remote && repoKey(p.remote) === key)
        return matches.length === 1 ? matches[0] : null
    }
    function isInstalled(plugin) { return !!installedMatch(plugin) }
    function social(plugin) { return "♥ " + (plugin.hearts === null ? "—" : plugin.hearts.toLocaleString()) + "   ★ " + (plugin.stars === null ? "—" : plugin.stars.toLocaleString()) }
    function installLabel(plugin) {
        if (undiscovered[repoKey(plugin.repo)]) return "Refresh inventory"
        return isInstalled(plugin) ? "Installed" : busy && operation === "install" && operationUrl === plugin.repo ? "Installing…" : plugin.installAvailable ? "Install" : "Manual setup"
    }
    function install(plugin) {
        if (busy || isInstalled(plugin) || !plugin.installAvailable) return
        if (undiscovered[repoKey(plugin.repo)]) { inventoryRequested(); return }
        const verified = plugin.verified ? plugin.verificationCommit || "" : ""
        installRequested(plugin.repo, verified, verified ? "" : "This listing has no verified commit.", plugin.id, plugin.observedCommit || "")
    }
    function closeDetails() { details.close() }
    function focusSearch() { marketSearch.forceActiveFocus() }
    // Returns true when there was a search to clear, so Escape doesn't also close the window.
    function clearSearch() {
        if (!marketSearch.activeFocus || !query) return false
        query = ""
        return true
    }
    function openDetails(plugin, origin) {
        detailsOrigin = origin || marketSearch
        selectedPlugin = plugin
        details.open()
    }
    onCatalogChanged: {
        if (selectedPlugin) {
            selectedPlugin = catalog.find(p => p.id === selectedPlugin.id) || null
            if (!selectedPlugin) details.close()
        }
    }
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
        RowLayout {
            Layout.fillWidth: true
            UI.ActionButton {
                id: categoriesButton
                objectName: "marketCategories"
                text: root.selectedCategories.length ? "Categories (" + root.selectedCategories.length + ") ▾" : "Categories ▾"
                implicitHeight: 32
                onClicked: categoriesMenu.open()
                Menu {
                    id: categoriesMenu
                    y: categoriesButton.height
                    MenuItem { text: "All categories"; onTriggered: root.selectedCategories = [] }
                    Instantiator {
                        model: root.categoryNames
                        delegate: MenuItem {
                            required property string modelData
                            text: modelData
                            contentItem: UI.Label { text: parent.text; leftPadding: 24; verticalAlignment: Text.AlignVCenter }
                            checkable: true
                            checked: root.selectedCategories.includes(modelData)
                            onTriggered: root.toggleCategory(modelData)
                        }
                        onObjectAdded: (index, item) => categoriesMenu.insertItem(index + 1, item)
                        onObjectRemoved: (index, item) => categoriesMenu.removeItem(item)
                    }
                }
            }
            UI.Label { Layout.fillWidth: true; text: root.results.length + " plugins" + (root.selectedCategories.length ? " · " + root.selectedCategories.join(" or ") : ""); font.pixelSize: 11; color: UI.StudioTheme.muted; elide: Text.ElideRight }
            UI.ActionButton { text: root.loading ? "Loading…" : "Refresh catalog"; implicitHeight: 30; enabled: !root.loading; onClicked: root.refreshRequested() }
        }
        UI.Label { Layout.fillWidth: true; text: "Verified describes the marketplace's listed commit, not a security audit. Review installed plugins in My plugins."; font.pixelSize: 10; color: UI.StudioTheme.muted; wrapMode: Text.Wrap }
        UI.Label { visible: !!root.loadMessage && !root.loading; Layout.fillWidth: true; text: root.loadMessage; font.pixelSize: 11; color: UI.StudioTheme.muted; wrapMode: Text.Wrap }
        GridView {
            id: grid
            objectName: "marketGrid"
            Layout.fillWidth: true
            Layout.fillHeight: true
            clip: true
            cellWidth: Math.max(1, width / Math.max(1, Math.floor(width / 285)))
            cellHeight: 330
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
                Button {
                    id: cardDetails
                    objectName: "marketCardDetails"
                    anchors.fill: parent
                    flat: true
                    Accessible.name: "Details for " + card.modelData.name
                    focusPolicy: Qt.StrongFocus
                    background: Rectangle {
                        color: "transparent"
                        radius: 10
                        border.color: cardDetails.activeFocus ? UI.StudioTheme.accent : "transparent"
                    }
                    onClicked: root.openDetails(card.modelData, cardDetails)
                    Keys.onReturnPressed: root.openDetails(card.modelData, cardDetails)
                }
                ColumnLayout {
                    anchors.fill: parent
                    anchors.margins: 10
                    spacing: 7
                    Rectangle {
                        Layout.fillWidth: true
                        Layout.preferredHeight: 158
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
                        UI.ActionButton {
                            id: cardAction
                            text: !card.modelData.installAvailable && !root.isInstalled(card.modelData) ? "Setup instructions" : root.installLabel(card.modelData)
                            primary: card.modelData.installAvailable && !root.isInstalled(card.modelData)
                            implicitHeight: 32
                            enabled: !root.busy && !root.isInstalled(card.modelData)
                            onClicked: {
                                if (card.modelData.installAvailable) root.install(card.modelData)
                                else root.openDetails(card.modelData, cardAction)
                            }
                        }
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
        focus: true
        onOpened: closeDetailsButton.forceActiveFocus(Qt.PopupFocusReason)
        onClosed: {
            let target = root.detailsOrigin
            if (root.visible) (target && target.visible && target.enabled ? target : marketSearch).forceActiveFocus(Qt.PopupFocusReason)
        }
        padding: 20
        closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutside
        Overlay.modal: Rectangle { color: UI.StudioTheme.scrim }
        background: Rectangle { color: UI.StudioTheme.background; border.color: UI.StudioTheme.border; radius: 14 }
        contentItem: ColumnLayout {
            spacing: 12
            RowLayout {
                Layout.fillWidth: true
                UI.Label { Layout.fillWidth: true; text: root.selectedPlugin?.name || ""; font.pixelSize: 23; font.weight: Font.DemiBold; elide: Text.ElideRight }
                UI.ActionButton {
                    id: closeDetailsButton
                    text: "Close"
                    onClicked: details.close()
                    nextTabItem: inspectButton.visible ? inspectButton : installDetailsButton.enabled ? installDetailsButton : listingLink
                    previousTabItem: listingLink
                }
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
                    UI.Label { Layout.fillWidth: true; text: [root.selectedPlugin?.version ? "Version " + root.selectedPlugin.version : "", root.selectedPlugin?.verified && root.selectedPlugin?.verificationCommit ? "Verified commit " + root.selectedPlugin.verificationCommit.slice(0, 12) : ""].filter(Boolean).join("  ·  "); color: UI.StudioTheme.muted; font.pixelSize: 12 }
                    UI.Label { Layout.fillWidth: true; text: root.selectedPlugin?.description || ""; wrapMode: Text.Wrap }
                    UI.Label { Layout.fillWidth: true; text: root.selectedPlugin?.verification || ""; color: UI.StudioTheme.muted; font.pixelSize: 12; wrapMode: Text.Wrap }
                    UI.Label { visible: inspectButton.visible && !!root.installNotice; Layout.fillWidth: true; text: root.installNotice; wrapMode: Text.Wrap }
                    RowLayout {
                        UI.ActionButton {
                            id: inspectButton
                            visible: !!root.inspectId && !!root.selectedPlugin && root.installedMatch(root.selectedPlugin)?.id === root.inspectId
                            text: "Inspect installed plugin"
                            onClicked: root.inspectRequested()
                            nextTabItem: listingLink
                            previousTabItem: closeDetailsButton
                        }
                        UI.ActionButton {
                            id: installDetailsButton
                            objectName: "marketInstall"
                            text: root.selectedPlugin ? root.installLabel(root.selectedPlugin) : "Install"
                            primary: enabled
                            enabled: !!root.selectedPlugin?.installAvailable && !root.busy && !root.isInstalled(root.selectedPlugin)
                            onClicked: root.install(root.selectedPlugin)
                            nextTabItem: listingLink
                            previousTabItem: closeDetailsButton
                        }
                        UI.ActionButton {
                            id: listingLink
                            text: root.selectedPlugin?.installAvailable ? "Marketplace listing ↗" : "Setup instructions ↗"
                            primary: !root.selectedPlugin?.installAvailable
                            onClicked: Qt.openUrlExternally(root.selectedPlugin.url)
                            nextTabItem: closeDetailsButton
                            previousTabItem: inspectButton.visible ? inspectButton : installDetailsButton.enabled ? installDetailsButton : closeDetailsButton
                        }
                    }
                    UI.Label { Layout.fillWidth: true; text: root.selectedPlugin?.installAvailable ? "Studio requests installation without enabling the plugin. Review its state in My plugins." : root.selectedPlugin?.installNote || "This listing requires manual setup. Open its website for instructions."; color: UI.StudioTheme.muted; font.pixelSize: 11; wrapMode: Text.Wrap }
                    UI.Label { Layout.fillWidth: true; text: root.selectedPlugin?.repo || ""; font.pixelSize: 11; color: UI.StudioTheme.muted; wrapMode: Text.WrapAnywhere }
                }
            }
        }
    }
}
