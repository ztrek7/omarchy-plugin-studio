import QtQuick
import QtCore as Core
import QtQuick.Controls
import QtQuick.Layouts
import Quickshell
import Quickshell.Io
import "ui" as UI

Scope {
    id: app
    property alias windowItem: mainSurface
    property var plugins: []
    property var checks: ({})
    property var engagement: ({})
    property var verification: ({})
    function verificationFor(plugin) {
        if (!plugin || plugin.firstParty) return null
        let entry = verification[plugin.id]
        if (entry && entry.remote === plugin.remote && entry.commit === (plugin.commit || "") && entry.dirty === plugin.dirty) return entry
        return {state: "unknown", label: communityWorker.running ? "Checking verification…" : "Verification unavailable",
                message: "Refresh to check this installation against the marketplace.", snapshotCommit: "", url: ""}
    }
    function verificationColor(plugin) {
        let state = verificationFor(plugin)?.state
        return state === "verified" ? UI.StudioTheme.accent : state === "modified" ? UI.StudioTheme.foreground
            : state === "different" ? UI.StudioTheme.warning : UI.StudioTheme.muted
    }
    property var marketplaceCatalog: []
    property alias marketView: marketplaceView
    property string communityMessage: ""
    property string communityOutput: ""
    property string communityFetchedAt: ""
    property bool communityRefreshPending: false
    function communityFor(plugin) {
        let entry = plugin ? engagement[plugin.id] : null
        return entry && entry.remote === plugin.remote ? entry : null
    }
    function communityText(plugin) {
        let entry = communityFor(plugin)
        if (!entry) return ""
        return "♥ " + (entry.hearts === null ? "—" : entry.hearts.toLocaleString())
            + "   ★ " + (entry.stars === null ? "—" : entry.stars.toLocaleString())
    }
    property string communityMode: ""
    property string pendingMode: ""
    property bool communityStarted: false
    property string lastInventoryKey: ""
    property bool catalogStale: false
    property double currentTime: Date.now()
    Timer { interval: 60000; repeat: true; running: true; onTriggered: app.currentTime = Date.now() }
    readonly property int catalogMinutes: communityFetchedAt ? Math.max(0, Math.floor((currentTime - Date.parse(communityFetchedAt)) / 60000)) : 0
    readonly property string catalogAgeLabel: !communityFetchedAt ? "" : catalogMinutes < 1 ? "Updated just now" : catalogMinutes < 60 ? "Updated " + catalogMinutes + " min ago" : "Updated " + Math.floor(catalogMinutes / 60) + " h ago"
    function loadCommunity(mode = "refresh") {
        if (demo) return
        if (communityWorker.running) {
            communityRefreshPending = true
            if (pendingMode !== "refresh") pendingMode = mode
            return
        }
        communityMode = mode
        pendingMode = ""
        communityStarted = true
        communityRefreshPending = false
        communityOutput = ""
        if (mode !== "local") communityMessage = "Loading marketplace counts…"
        communityWorker.command = ["python3", "-B", decodeURIComponent(Qt.resolvedUrl("marketplace.py").toString().replace(/^file:\/\//, "")), mode]
        communityWorker.input = JSON.stringify(plugins.map(p => ({id: p.id, remote: p.remote, firstParty: p.firstParty, commit: p.commit || "", dirty: p.dirty})))
        communityWorker.running = true
    }
    property var events: []
    property string selectedId: ""
    property string page: "library"
    readonly property var startPages: ["library", "marketplace", "updates"]
    Core.Settings {
        id: preferences
        location: Core.StandardPaths.writableLocation(Core.StandardPaths.GenericConfigLocation)
                  + (app.demo ? "/plugin-studio/demo.ini" : "/plugin-studio/settings.ini")
        property string startPage: "library"
        property bool verifiedOnly: true
    }
    property string status: "Connecting to Omarchy…"
    property bool failed: false
    readonly property int managedCount: plugins.filter(p => p.managed).length
    readonly property int checkedCount: managedCount - uncheckedCount - checkErrorCount
    readonly property string updateCountLabel: !managedCount ? "No Git checkouts" : uncheckedCount === managedCount ? "Not checked" : availableIds.length + " available · " + checkedCount + " checked" + (checkErrorCount ? " · " + checkErrorCount + " failed" : "") + (uncheckedCount ? " · " + uncheckedCount + " unchecked" : "")
    property var pendingInstall: null
    property string inspectId: ""
    property string installNotice: ""
    property var undiscovered: ({})
    property var request: ({})
    property string output: ""
    property string errors: ""
    property var operationProgress: null
    function receiveWorkerLine(line) {
        let data
        try { data = JSON.parse(line) }
        catch (e) { output += line + "\n"; return }
        if (data.event !== "progress") { output += line + "\n"; return }
        if (data.action !== request.action) return
        operationProgress = data
        status = data.message
        if (data.check) {
            let next = Object.assign({}, checks)
            next[data.check.id] = data.check
            checks = next
        }
    }
    property string dialogAction: ""
    property var dialogTarget: ({})
    property var pendingIds: []
    property bool uninstallMode: false
    property var uninstallIds: []
    readonly property var removableVisible: filtered.filter(p => !p.firstParty).map(p => p.id)
    function toggleUninstall(id) {
        if (busy || removableVisible.indexOf(id) < 0) return
        uninstallIds = uninstallIds.indexOf(id) >= 0 ? uninstallIds.filter(value => value !== id) : uninstallIds.concat([id])
    }
    function confirmUninstallSelected() {
        if (busy || uninstallIds.length === 0) return
        confirmAction("remove_many", null)
        pendingIds = uninstallIds.slice()
    }
    function uninstallNames() {
        return pendingIds.map(id => (plugins.find(p => p.id === id)?.name || id) + " (" + id + ")").join("\n")
    }
    property bool demo: Quickshell.env("PLUGIN_STUDIO_DEMO") === "1"
    property bool processingResult: false
    readonly property bool busy: processingResult || worker.running
    readonly property var selected: plugins.find(p => p.id === selectedId) || null
    readonly property var availableIds: plugins.filter(p => p.managed && checks[p.id] && checks[p.id].state === "available").map(p => p.id)
    readonly property int uncheckedCount: plugins.filter(p => p.managed && !checks[p.id]).length
    readonly property int checkErrorCount: plugins.filter(p => p.managed && checks[p.id]?.state === "error").length
    readonly property int enabledCount: plugins.filter(p => p.enabled).length
    property string typeSelection: "All types"
    readonly property var typeOptions: {
        let kinds = []
        for (let plugin of plugins)
            for (let kind of plugin.kinds?.length ? plugin.kinds : ["Unknown"])
                if (!kinds.includes(kind)) kinds.push(kind)
        return ["All types"].concat(kinds.sort())
    }
    function resetFilters() {
        search.text = ""
        origin.currentIndex = 0
        stateFilter.currentIndex = 0
        typeSelection = "All types"
    }
    onTypeOptionsChanged: if (!typeOptions.includes(typeSelection)) typeSelection = "All types"
    readonly property var filtered: plugins.filter(function(p) {
        let q = search.text.toLowerCase()
        return (!q || (p.name + " " + p.id + " " + p.description).toLowerCase().indexOf(q) >= 0)
            && (page === "updates" || origin.currentIndex === 0 || (origin.currentIndex === 1 ? p.firstParty : !p.firstParty))
            && (page === "updates" || stateFilter.currentIndex === 0 || (stateFilter.currentIndex === 1 ? p.enabled : !p.enabled))
            && (page !== "library" || typeSelection === "All types" || (p.kinds?.length ? p.kinds : ["Unknown"]).includes(typeSelection))
            && (page !== "updates" || (updateView.currentIndex === 0 ? availableIds.includes(p.id)
                : updateView.currentIndex === 1 ? checks[p.id]?.state === "error" : p.managed))
    })
    onPageChanged: {
        uninstallMode = false
        uninstallIds = []
        if (page === "updates") search.text = ""
    }
    onFilteredChanged: {
        uninstallIds = uninstallIds.filter(id => filtered.some(p => p.id === id && !p.firstParty))
        if (!filtered.some(p => p.id === selectedId)) selectedId = filtered.length ? filtered[0].id : ""
    }

    function checkAllUpdates() {
        page = "updates"
        search.text = ""
        execute({action: "check"})
    }
    function emptyMessage() {
        if (busy) return request.action === "check" ? "Checking for updates…" : "Loading…"
        if (plugins.length === 0) return "No plugins loaded.\nUse Refresh to reconnect to Omarchy."
        if (page === "updates" && updateView.currentIndex === 1 && !checkErrorCount) return "No failed checks."
        if (page !== "updates" || updateView.currentIndex !== 0 || availableIds.length > 0) return "No matching plugins.\nTry another search or filter."
        if (checkErrorCount > 0) return "No available updates confirmed.\n" + checkErrorCount + " plugins could not be checked. Choose Failed checks for details."
        if (uncheckedCount > 0) return "Click Check updates to find available updates."
        return "No updates available."
    }

    function log(message, error) {
        status = message
        failed = !!error
        events = [{time: new Date().toLocaleTimeString(), message: message, error: !!error}].concat(events).slice(0, 80)
    }
    function execute(data) {
        if (busy) return
        if (demo) { log("Preview mode — plugin changes are disabled.", false); return }
        if (data.action === "install") {
            if (undiscovered[marketplaceView.repoKey(data.url)]) { log("This checkout is on disk. Refresh the installed inventory.", true); return }
            if (pendingInstall) { log("Refresh the installed inventory before another install.", true); return }
            installNotice = ""
            inspectId = ""
            pendingInstall = {url: data.url, listingId: data.listingId || "", before: plugins.map(p => p.id)}
        }
        request = data
        operationProgress = null
        if (data.action === "check") {
            let next = Object.assign({}, checks)
            if (data.id) delete next[data.id]
            else next = {}
            checks = next
        }
        output = ""
        errors = ""
        failed = false
        status = data.action === "list" ? "Reading your plugins…" : data.action === "check" ? "Checking updates…" : "Working · " + data.action + "…"
        worker.command = ["python3", "-B", decodeURIComponent(Qt.resolvedUrl("backend.py").toString().replace(/^file:\/\//, ""))]
        worker.input = JSON.stringify(Object.assign({}, data, {stream: true}))
        processingResult = true
        worker.running = true
    }
    function confirmAction(action, plugin) {
        dialogAction = action
        dialogTarget = plugin || {}
        pendingIds = action === "updateAll" ? availableIds.slice() : plugin ? [plugin.id] : []
        installUrl.text = ""
        confirmDialog.restoreItem = mainSurface.Window.window?.activeFocusItem || null
        confirmDialog.open()
    }
    function dismissDialog() { confirmDialog.close() }
    function togglePlugin(p) {
        if (!p.enabled && !p.firstParty) confirmAction("enable", p)
        else if (p.enabled && (p.kinds.indexOf("service") >= 0 || p.id === "omarchy.menu")) confirmAction("disable", p)
        else execute({action: p.enabled ? "disable" : "enable", id: p.id})
    }
    function checkLabel(p) {
        if (p.firstParty) return "Included with Omarchy"
        if (!p.managed) return "Local installation"
        return checks[p.id]?.message || "Not checked yet"
    }
    function checkedRevisions(ids) {
        let revisions = {}
        ids.forEach(id => { if (checks[id]?.revision) revisions[id] = checks[id].revision })
        return revisions
    }
    function dialogTitle() {
        if (dialogAction === "marketInstall") return "Install this plugin?"
        if (dialogAction === "install") return "Add a plugin"
        if (dialogAction === "remove") return "Uninstall " + dialogTarget.name + "?"
        if (dialogAction === "remove_many") return "Uninstall " + pendingIds.length + " plugins?"
        if (dialogAction === "enable") return "Enable " + dialogTarget.name + "?"
        if (dialogAction === "disable") return "Disable " + dialogTarget.name + "?"
        return "Install " + pendingIds.length + " update" + (pendingIds.length === 1 ? "?" : "s?")
    }
    function dialogMessage() {
        if (dialogAction === "marketInstall") return dialogTarget.warning + " Studio will check the resulting installed state."
        if (dialogAction === "install") return "Paste the HTTPS Git repository of a plugin you trust. Studio will validate it and report its installed state."
        if (dialogAction === "remove_many") return "These plugins will be removed from your shell and their installed folders. Local changes, stashes or unpublished commits keep that plugin installed. Other removals continue with a recovery copy. Omarchy backs up non-Git folders."
        if (dialogAction === "remove") return "This removes the plugin from your shell and its installed folder. Local changes, stashes and unpublished commits block uninstall. A recovery copy is kept for Git checkouts. Omarchy backs up non-Git folders."
        if (dialogAction === "enable") return (verificationFor(dialogTarget)?.label || "Third-party plugin") + ". Plugins run with your user account’s access inside the Omarchy shell. Enable this plugin only if you trust its source."
        if (dialogAction === "disable") return "This turns off the plugin’s functionality immediately. You can enable it again here."
        return "Only the reviewed commits will be installed. Enabled plugins reload after updating.\n\n"
            + pendingIds.map(id => plugins.find(p => p.id === id)?.name || id).join("\n")
    }
    function refreshedAfterChange(message, error) {
        refreshStatus = message
        refreshFailed = error
        Qt.callLater(function() { execute({action: "list"}) })
    }
    function inspectInstalled() {
        if (!inspectId) return
        marketplaceView.closeDetails()
        page = "library"
        origin.currentIndex = 0
        stateFilter.currentIndex = 0
        search.text = inspectId
        selectedId = inspectId
    }
    function finish(code) {
        operationProgress = null
        let data
        try { data = JSON.parse(output) }
        catch (e) { data = {ok: false, error: errors || "The helper did not return a valid response (exit " + code + ")."} }
        if (request.action === "install" && pendingInstall) pendingInstall.checkoutId = data.checkoutId || ""
        if (!data.ok || code !== 0) {
            let message = data.error || "Operation failed."
            if (String(request.action).startsWith("bar_")) barEditor.notice = message
            if (request.action === "list" && refreshStatus) message = refreshStatus + " · Inventory refresh failed: " + message
            log(message, true)
            if (request.action === "install" || request.action === "remove") refreshedAfterChange(message, true)
            return
        }
        let action = request.action
        if (action.startsWith("bar_")) { barEditor.load(data); status = data.message || "Layout loaded"; return }
        if (action === "schedule_config") { scheduleOptions.reload(); log(data.message, false); return }
        if (action === "list") {
            let retained = {}
            data.plugins.forEach(p => {
                let old = plugins.find(previous => previous.id === p.id)
                if (old && old.commit === p.commit && old.remote === p.remote && old.managed === p.managed && !p.gitError && p.dirty === false && old.dirty === false && checks[p.id]) retained[p.id] = checks[p.id]
            })
            checks = retained
            plugins = data.plugins
            restoreChecks()
            let key = JSON.stringify(plugins.map(p => [p.id, p.remote, p.commit, p.dirty]))
            if (!communityStarted || key !== lastInventoryKey) loadCommunity(communityStarted ? "local" : "auto")
            lastInventoryKey = key
            if (!filtered.some(p => p.id === selectedId)) selectedId = filtered.length ? filtered[0].id : ""
            status = plugins.length + " plugins loaded · " + enabledCount + " enabled"
            let waiting = Object.assign({}, undiscovered)
            for (let key of Object.keys(waiting)) {
                if (plugins.some(p => p.id === waiting[key])) delete waiting[key]
            }
            if (pendingInstall) {
                let matching = plugins.filter(p => p.remote && marketplaceView.repoKey(p.remote) === marketplaceView.repoKey(pendingInstall.url))
                let added = matching.filter(p => !pendingInstall.before.includes(p.id))
                let found = pendingInstall.checkoutId ? plugins.find(p => p.id === pendingInstall.checkoutId)
                    : pendingInstall.listingId ? marketplaceView.installedMatch({id: pendingInstall.listingId, repo: pendingInstall.url})
                    : added.length === 1 ? added[0] : matching.length === 1 ? matching[0] : null
                inspectId = found?.id || ""
                if (found) {
                    let state = found.enabled === true ? "enabled" : found.enabled === false ? "disabled" : "state unknown"
                    let verifiedAdd = added.length === 1 && added[0].id === found.id && typeof found.enabled === "boolean"
                    refreshStatus = (refreshFailed ? refreshStatus + " · " : verifiedAdd ? "" : "New installation unconfirmed · ") + found.name + " is installed · " + state
                    refreshFailed = refreshFailed || !verifiedAdd || found.enabled === true
                } else if (pendingInstall.checkoutId) {
                    waiting[marketplaceView.repoKey(pendingInstall.url)] = pendingInstall.checkoutId
                    refreshStatus = (refreshFailed ? refreshStatus + " · " : "") + pendingInstall.checkoutId + " is on disk. Refresh the installed inventory to check its state."
                    refreshFailed = true
                } else if (!refreshFailed) {
                    refreshStatus = "Add completed, but a new installation could not be confirmed. Inspect My plugins."
                    refreshFailed = true
                }
                installNotice = refreshStatus
                log(refreshStatus, refreshFailed)
                pendingInstall = null
            }
            undiscovered = waiting
        } else if (action === "check") {
            let next = request.id ? Object.assign({}, checks) : {}
            data.checks.forEach(c => next[c.id] = c)
            checks = next
            let count = data.checks.filter(c => c.state === "available").length
            let failures = data.checks.filter(c => c.state === "error")
            failures.forEach(c => log(c.id + ": " + c.message, true))
            log("Checked " + data.checks.length + " repositories · " + count + " updates · " + failures.length + " errors", failures.length > 0)
        } else if (action === "remove_many") {
            let removed = data.results.filter(r => r.ok).map(r => r.id)
            data.results.forEach(r => log(r.id + ": " + r.message, !r.ok))
            plugins = plugins.filter(p => removed.indexOf(p.id) < 0)
            let next = Object.assign({}, checks)
            removed.forEach(id => delete next[id])
            checks = next
            uninstallIds = uninstallIds.filter(id => removed.indexOf(id) < 0)
            let failures = data.results.length - removed.length
            log(removed.length + " plugins uninstalled · " + failures + " failed. See Activity for details.", failures > 0)
            uninstallMode = uninstallIds.length > 0
            if (removed.indexOf("io.github.ztrek7.plugin-studio") >= 0) {
                log(status + " Plugin Studio was uninstalled. You can close this window.", failures > 0)
                return
            }
            refreshStatus = status
            refreshFailed = failed
            Qt.callLater(function() { execute({action: "list"}) })
        } else {
            if (data.results) {
                let next = Object.assign({}, checks)
                data.results.forEach(r => { delete next[r.id]; log(r.id + ": " + r.message, !r.ok) })
                checks = next
                let failures = data.results.filter(r => !r.ok).length
                log((data.results.length - failures) + " updates completed · " + failures + " failed. See Activity for details.", failures > 0)
            } else if (action === "install") { status = "Checking installed state…"; failed = false }
            else log(data.message || "Done.", false)
            if (action === "remove" && request.id === "io.github.ztrek7.plugin-studio") {
                log("Plugin Studio was uninstalled. You can close this window.", false)
                return
            }
            // Keep failures visible after refreshing the actual installed state.
            let previousStatus = status
            let previousFailed = failed
            refreshStatus = previousStatus
            refreshFailed = previousFailed
            Qt.callLater(function() { execute({action: "list"}) })
        }
        if (action === "list" && refreshStatus) {
            status = refreshStatus
            failed = refreshFailed
            refreshStatus = ""
        }
    }
    property bool automaticChecks: false
    property int checkHours: 6
    property var scheduleState: ({})
    readonly property var hourOptions: [1, 3, 6, 12, 24]
    readonly property string scheduledSummary: scheduleState.at
        ? (scheduleState.source || "") + " · " + new Date(scheduleState.at).toLocaleString() + " · " + (scheduleState.message || "") : "Not checked yet"
    function restoreChecks() {
        if (demo || !scheduleState.checks || scheduleState.status === "running") return
        let next = Object.assign({}, checks)
        for (let p of plugins) {
            let result = scheduleState.checks[p.id]
            let fingerprint = [p.commit, p.remote, p.dirty, p.gitError || ""]
            if (result && p.managed && p.commit && JSON.stringify(result.fingerprint) === JSON.stringify(fingerprint)
                    && (!next[p.id] || String(result.checkedAt) >= String(next[p.id].checkedAt)))
                next[p.id] = result
        }
        checks = next
    }
    function setSchedule(enabled, hours) { execute({action:"schedule_config", enabled, hours}) }
    FileView {
        id: scheduleOptions
        path: (Quickshell.env("XDG_CONFIG_HOME") || Quickshell.env("HOME") + "/.config") + "/plugin-studio/schedule.json"
        watchChanges: true; printErrors: false
        onFileChanged: reload()
        onLoadFailed: { app.automaticChecks = false; app.checkHours = 6 }
        onLoaded: {
            try {
                let value = JSON.parse(text())
                app.automaticChecks = value.enabled === true
                app.checkHours = app.hourOptions.includes(value.hours) ? value.hours : 6
            } catch (_) { app.automaticChecks = false; app.checkHours = 6 }
        }
    }
    FileView {
        id: storedResults
        path: (Quickshell.env("XDG_STATE_HOME") || Quickshell.env("HOME") + "/.local/state") + "/plugin-studio/update-state.json"
        watchChanges: true; printErrors: false
        onFileChanged: reload()
        onLoaded: {
            try { app.scheduleState = JSON.parse(text()); if (!app.busy) app.restoreChecks() } catch (_) {}
        }
    }
    Timer {
        interval: 5000; repeat: true; running: !app.demo && (app.page === "settings" || app.page === "updates")
        onTriggered: { storedResults.reload(); scheduleOptions.reload() }
    }
    property string refreshStatus: ""
    property bool refreshFailed: false

    Component.onCompleted: {
        // This window lives outside omarchy-shell so managing its own bar
        // widget never tears down an in-flight command. Apply GUI code on reopen.
        Quickshell.watchFiles = false
        if (startPages.includes(preferences.startPage)) page = preferences.startPage
        marketplaceView.verifiedOnly = preferences.verifiedOnly
        if (demo) {
            demoFile.path = Qt.resolvedUrl("tests/demo.json")
        } else execute({action: "list"})
    }
    FileView {
        id: demoFile
        onLoaded: {
            let data = JSON.parse(text())
            app.plugins = data.plugins
            app.checks = data.checks
            app.engagement = data.engagement || {}
            app.verification = data.verification || {}
            app.marketplaceCatalog = data.catalog || []
            app.selectedId = "example.weather"
            app.status = "Preview mode · example data · changes disabled"
        }
    }
    Process {
        id: communityWorker
        property string input: ""
        stdinEnabled: true
        onStarted: { write(input + "\n"); input = "" }
        stdout: SplitParser { onRead: data => app.communityOutput += data + "\n" }
        onExited: exitCode => {
            try {
                if (exitCode !== 0) throw new Error("Counts unavailable")
                let data = JSON.parse(app.communityOutput)
                app.engagement = data.engagement
                app.verification = data.verification || {}
                if (app.communityMode !== "local") {
                    app.marketplaceCatalog = data.catalog || []
                    app.communityMessage = data.message
                    app.communityFetchedAt = data.fetchedAt
                    app.catalogStale = !!data.stale
                }
            } catch (e) {
                app.engagement = {}
                app.verification = {}
                app.catalogStale = true
                app.communityMessage = "Marketplace unavailable. Refresh to retry."
            }
            if (app.communityRefreshPending) Qt.callLater(function() {
                if (app.communityRefreshPending) app.loadCommunity(app.pendingMode || "local")
            })
        }
    }
    Process {
        id: worker
        property string input: ""
        stdinEnabled: true
        onStarted: { write(input + "\n"); input = "" }
        stdout: SplitParser { onRead: data => app.receiveWorkerLine(data) }
        stderr: SplitParser { onRead: data => app.errors += data + "\n" }
        onExited: exitCode => {
            try { app.finish(exitCode) } finally { app.processingResult = false }
        }
    }

    FloatingWindow {
        id: window
        title: "Plugin Studio"
        visible: true
        implicitWidth: 1140
        implicitHeight: 760
        minimumSize: Qt.size(920, 640)
        color: UI.StudioTheme.background
        onVisibleChanged: {
            if (!visible) {
                if (app.busy) { visible = true; app.status = "An operation is running. Close when it finishes." }
                else Qt.quit()
            }
        }

        Shortcut { sequence: "Ctrl+F"; enabled: !confirmDialog.opened && !marketplaceView.detailsOpen && ["library", "updates", "marketplace"].includes(app.page); onActivated: { if (app.page === "marketplace") marketplaceView.focusSearch(); else search.forceActiveFocus() } }
        Shortcut { sequence: "Ctrl+R"; enabled: !confirmDialog.opened && !marketplaceView.detailsOpen && app.page !== "settings"; onActivated: { if (app.page === "marketplace") app.loadCommunity(); else if (app.page === "bar") { if (!barEditor.dirty) barEditor.readRequested() } else app.execute({action: "list"}) } }
        Shortcut {
            sequence: "Escape"
            enabled: !marketplaceView.detailsOpen && !confirmDialog.opened
            onActivated: {
                if (app.page === "bar" && barEditor.dragging) barEditor.cancelDrag()
                else if (app.page === "bar" && barEditor.dirty && !app.busy) barEditor.resetDraft()
                else if (search.activeFocus && search.text) search.text = ""
                else if (app.page === "marketplace" && marketplaceView.clearSearch()) return
                else if (!app.busy) Qt.quit()
            }
        }

        Rectangle {
            id: mainSurface
            anchors.fill: parent
            color: window.color
        RowLayout {
            id: mainLayout
            anchors.fill: parent
            spacing: 0
            Rectangle {
                Layout.preferredWidth: 190
                Layout.fillHeight: true
                color: UI.StudioTheme.background
                ColumnLayout {
                    anchors.fill: parent
                    anchors.margins: 18
                    spacing: 9
                    Rectangle {
                        Layout.topMargin: 12
                        implicitWidth: 43; implicitHeight: 43; radius: 13
                        color: UI.StudioTheme.accent
                        UI.Label { anchors.centerIn: parent; text: "󰏖"; font.family: "JetBrainsMono Nerd Font"; font.pixelSize: 24; color: UI.StudioTheme.accentText }
                    }
                    UI.Label { text: "PLUGIN\nSTUDIO"; font.pixelSize: 20; font.weight: Font.Bold; font.letterSpacing: 1.8; lineHeight: 1.12; Layout.topMargin: 8 }
                    Item { Layout.preferredHeight: 24 }
                    Repeater {
                        model: [{key: "library", icon: "▦", name: "My plugins"}, {key: "marketplace", icon: "◈", name: "Marketplace"},
                                {key: "bar", icon: "☷", name: "Bar layout"}, {key: "updates", icon: "↻", name: "Updates"}, {key: "activity", icon: "≡", name: "Activity"},
                                {key: "settings", icon: "󰒓", name: "Settings"}]
                        delegate: AbstractButton {
                            id: nav
                            required property var modelData
                            Layout.fillWidth: true
                            implicitHeight: 42
                            objectName: "nav-" + modelData.key
                            Accessible.name: modelData.name
                            onClicked: app.page = modelData.key
                            leftPadding: 12
                            contentItem: RowLayout {
                                spacing: 8
                                UI.Label {
                                    Layout.preferredWidth: 16
                                    text: nav.modelData.icon
                                    font.family: "JetBrainsMono Nerd Font"
                                    color: navLabel.color
                                    Accessible.ignored: true
                                }
                                UI.Label {
                                    id: navLabel
                                    Layout.fillWidth: true
                                    text: nav.modelData.name
                                    font.pixelSize: 13
                                    color: app.page === nav.modelData.key ? UI.StudioTheme.accent : UI.StudioTheme.muted
                                }
                            }
                            background: Rectangle { radius: 8; color: app.page === nav.modelData.key ? UI.StudioTheme.selected : nav.hovered ? UI.StudioTheme.hover : "transparent"; border.color: nav.activeFocus ? UI.StudioTheme.accent : "transparent" }
                        }
                    }
                    Item { Layout.fillHeight: true }
                }
            }
            ColumnLayout {
                Layout.fillWidth: true
                Layout.fillHeight: true
                Layout.margins: 28
                spacing: 18
                RowLayout {
                    Layout.fillWidth: true
                    UI.Label { text: app.page === "settings" ? "Settings" : app.page === "marketplace" ? "Marketplace" : app.page === "bar" ? "Bar layout" : app.page === "updates" ? "Updates" : app.page === "activity" ? "Activity" : "My plugins"; font.pixelSize: 28; font.weight: Font.DemiBold }
                    Item { Layout.fillWidth: true }
                    UI.ActionButton { objectName: "addPluginButton"; visible: app.page !== "settings" && app.page !== "bar"; text: "Add from URL…"; primary: app.page === "library"; enabled: !app.busy && !app.pendingInstall; onClicked: app.confirmAction("install", null) }
                }
                RowLayout {
                    Layout.fillWidth: true
                    spacing: 10
                    visible: app.page !== "marketplace" && app.page !== "settings" && app.page !== "bar"
                    UI.Pill { visible: app.page !== "marketplace"; text: app.plugins.length + " installed"; ink: UI.StudioTheme.foreground }
                    UI.Pill { visible: app.page !== "marketplace"; text: app.enabledCount + " enabled"; ink: UI.StudioTheme.accent }
                    UI.Pill { visible: app.page !== "marketplace"; text: app.updateCountLabel; ink: UI.StudioTheme.warning }
                    Item { Layout.fillWidth: true }
                    UI.ActionButton { text: "↻  Check updates"; enabled: !app.busy; onClicked: app.checkAllUpdates() }
                    UI.ActionButton { text: "Update all"; enabled: !app.busy && app.availableIds.length > 0; onClicked: app.confirmAction("updateAll", null) }
                }
                Rectangle { Layout.fillWidth: true; implicitHeight: 1; color: UI.StudioTheme.border }
                RowLayout {
                    visible: app.page === "library" || app.page === "updates"
                    Layout.fillWidth: true
                    spacing: 10
                    TextField {
                        id: search
                        objectName: "search"
                        Layout.fillWidth: true
                        implicitHeight: 38
                        selectionColor: UI.StudioTheme.selected
                        selectedTextColor: UI.StudioTheme.foreground
                        placeholderText: "Search plugins…"
                        placeholderTextColor: UI.StudioTheme.muted
                        color: UI.StudioTheme.foreground
                        font.family: "Adwaita Sans"
                        font.pixelSize: 13
                        leftPadding: 13
                        selectByMouse: true
                        background: Rectangle { color: UI.StudioTheme.background; radius: 8; border.color: search.activeFocus ? UI.StudioTheme.accent : UI.StudioTheme.border }
                    }
                    UI.Filter {
                        id: updateView; objectName: "updateView"; visible: app.page === "updates"; Accessible.name: "Update results"
                        model: ["Available updates", "Failed checks", "All repositories"]
                    }
                    UI.Filter { id: origin; objectName: "origin"; currentIndex: 2; visible: app.page !== "updates"; model: ["All sources", "Built-in", "Third-party"] }
                    UI.Filter {
                        objectName: "typeFilter"; visible: app.page === "library"; implicitWidth: 134
                        model: app.typeOptions; currentIndex: app.typeOptions.indexOf(app.typeSelection)
                        Accessible.name: "Plugin type"; onActivated: index => app.typeSelection = app.typeOptions[index]
                    }
                    UI.Filter { id: stateFilter; objectName: "stateFilter"; visible: app.page !== "updates"; model: ["Any status", "Enabled", "Disabled"]; implicitWidth: 125 }
                }
                UI.ActionButton {
                    visible: app.page === "library" && app.plugins.length > 0 && app.filtered.length === 0
                    text: "Clear filters"; onClicked: app.resetFilters()
                }
                UI.Label { visible: app.page === "updates" && !!app.scheduleState.at; text: app.scheduledSummary; Layout.fillWidth: true; wrapMode: Text.WordWrap }
                RowLayout {
                    visible: app.page === "library" && app.uninstallMode
                    Layout.fillWidth: true
                    spacing: 8
                    UI.ActionButton {
                        objectName: "selectUninstallButton"
                        text: app.uninstallMode ? "Cancel selection" : "Select to uninstall…"
                        enabled: !app.busy && (app.uninstallMode || app.removableVisible.length > 0)
                        onClicked: { app.uninstallMode = !app.uninstallMode; app.uninstallIds = [] }
                    }
                    UI.ActionButton {
                        text: "Select all shown"
                        visible: app.uninstallMode
                        enabled: !app.busy && app.removableVisible.length > 0
                        onClicked: app.uninstallIds = app.removableVisible.slice()
                    }
                    Item { Layout.fillWidth: true }
                    UI.ActionButton {
                        objectName: "uninstallSelectedButton"
                        text: "Uninstall selected (" + app.uninstallIds.length + ")…"
                        visible: app.uninstallMode
                        danger: true
                        enabled: !app.busy && app.uninstallIds.length > 0
                        onClicked: app.confirmUninstallSelected()
                    }
                }
                RowLayout {
                    visible: app.page === "library" || app.page === "updates"
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    spacing: 18
                    ColumnLayout {
                        Layout.fillWidth: true
                        Layout.fillHeight: true
                        spacing: 10
                        RowLayout {
                            UI.ActionButton {
                                id: manageButton
                                objectName: "managePlugins"
                                visible: app.page === "library" && !app.uninstallMode
                                text: "Manage ▾"
                                implicitHeight: 30
                                enabled: !app.busy && app.removableVisible.length > 0
                                onClicked: managementMenu.open()
                                Menu {
                                    id: managementMenu
                                    y: manageButton.height
                                    MenuItem { text: "Uninstall selected plugin…"; enabled: !!app.selected && !app.selected.firstParty; onTriggered: app.confirmAction("remove", app.selected) }
                                    MenuItem { text: "Select multiple to uninstall…"; onTriggered: { app.uninstallIds = []; app.uninstallMode = true } }
                                }
                            }
                            UI.Label { text: app.page === "updates" ? updateView.currentText.toUpperCase() : "INSTALLED PLUGINS"; color: UI.StudioTheme.muted; font.pixelSize: 9; font.letterSpacing: 1.5 }
                            Item { Layout.fillWidth: true }
                            UI.Label { text: app.page === "library" ? app.filtered.length + " of " + app.plugins.length + " shown" : app.filtered.length + " shown"; color: UI.StudioTheme.muted; font.pixelSize: 11 }
                        }
                        ListView {
                            id: pluginList
                            Layout.fillWidth: true
                            Layout.fillHeight: true
                            clip: true
                            spacing: 7
                            model: app.filtered
                            ScrollBar.vertical: UI.ScrollBar { policy: ScrollBar.AsNeeded }
                            delegate: Rectangle {
                                id: row
                                required property var modelData
                                activeFocusOnTab: true
                                Accessible.role: Accessible.ListItem
                                Accessible.name: modelData.name + ", " + (modelData.enabled ? "enabled" : "disabled")
                                Keys.onReturnPressed: app.selectedId = modelData.id
                                Keys.onSpacePressed: app.selectedId = modelData.id
                                width: pluginList.width - 10
                                height: app.page === "updates" ? 76 : 66
                                radius: 10
                                color: app.selectedId === modelData.id ? UI.StudioTheme.selected : rowMouse.containsMouse ? UI.StudioTheme.hover : UI.StudioTheme.surface
                                border.color: activeFocus ? UI.StudioTheme.accent : app.selectedId === modelData.id ? UI.StudioTheme.accent : UI.StudioTheme.border
                                Rectangle { width: 3; anchors.left: parent.left; anchors.verticalCenter: parent.verticalCenter; height: parent.height - 18; visible: app.selectedId === row.modelData.id; color: UI.StudioTheme.accent; radius: 2 }
                                MouseArea { id: rowMouse; anchors.fill: parent; hoverEnabled: true; onClicked: app.selectedId = row.modelData.id }
                                RowLayout {
                                    anchors.fill: parent
                                    anchors.margins: 9
                                    spacing: 12
                                    Rectangle {
                                        implicitWidth: 38; implicitHeight: 38; radius: 10
                                        color: UI.StudioTheme.hover
                                        UI.Label { anchors.centerIn: parent; text: row.modelData.name.slice(0, 1).toUpperCase(); font.pixelSize: 19; font.weight: Font.Medium; color: row.modelData.firstParty ? UI.StudioTheme.foreground : UI.StudioTheme.warning }
                                    }
                                    ColumnLayout {
                                        Layout.fillWidth: true
                                        spacing: 4
                                        UI.Label { Layout.fillWidth: true; text: row.modelData.name; elide: Text.ElideRight; font.weight: Font.DemiBold }
                                        UI.Label {
                                            Layout.fillWidth: true
                                            text: row.modelData.firstParty ? "Built-in  ·  " + row.modelData.kinds.join(", ") : [row.modelData.version, "Third-party", app.verificationFor(row.modelData)?.label].filter(Boolean).join("  ·  ")
                                            color: UI.StudioTheme.muted; font.pixelSize: 11; elide: Text.ElideRight
                                        }
                                        UI.Label { visible: app.page === "updates"; Layout.fillWidth: true; text: app.checkLabel(row.modelData); color: UI.StudioTheme.accent; font.pixelSize: 11; elide: Text.ElideRight }
                                    }
                                    CheckBox {
                                        visible: app.uninstallMode && !row.modelData.firstParty
                                        checked: app.uninstallIds.indexOf(row.modelData.id) >= 0
                                        enabled: !app.busy
                                        Accessible.name: "Select " + row.modelData.name + " for uninstall"
                                        implicitWidth: 28
                                        implicitHeight: 32
                                        indicator: Rectangle {
                                            x: 3; y: 6; width: 20; height: 20; radius: 4
                                            color: parent.checked ? UI.StudioTheme.accent : UI.StudioTheme.background
                                            border.color: parent.activeFocus ? UI.StudioTheme.accent : UI.StudioTheme.border
                                            UI.Label { anchors.centerIn: parent; text: parent.parent.checked ? "✓" : ""; color: UI.StudioTheme.accentText }
                                        }
                                        onClicked: app.toggleUninstall(row.modelData.id)
                                    }
                                    UI.Toggle {
                                        visible: app.page !== "updates" && !app.uninstallMode
                                        value: row.modelData.enabled
                                        enabled: !app.busy && (!value || row.modelData.canDisable !== false)
                                        Accessible.name: (value ? "Disable " : "Enable ") + row.modelData.name
                                        onClicked: { app.selectedId = row.modelData.id; app.togglePlugin(row.modelData) }
                                    }
                                    UI.ActionButton {
                                        text: "Update"
                                        visible: app.page === "updates" && app.checks[row.modelData.id]?.state === "available"
                                        enabled: !app.busy
                                        onClicked: { app.selectedId = row.modelData.id; app.confirmAction("update", row.modelData) }
                                    }
                                }
                            }
                            UI.Label {
                                anchors.centerIn: parent
                                width: parent.width - 24
                                visible: app.filtered.length === 0
                                text: app.emptyMessage()
                                horizontalAlignment: Text.AlignHCenter
                                wrapMode: Text.WordWrap
                                lineHeight: 1.5
                                color: UI.StudioTheme.muted
                            }
                        }
                    }
                    Rectangle {
                        visible: !!app.selected
                        Layout.preferredWidth: app.page === "updates" ? 400 : 310
                        Layout.fillHeight: true
                        radius: 13
                        color: UI.StudioTheme.background
                        border.color: UI.StudioTheme.border
                        ScrollView {
                            id: detailScroll
                            anchors.top: parent.top
                            anchors.left: parent.left
                            anchors.right: parent.right
                            anchors.bottom: parent.bottom
                            anchors.margins: 20
                            clip: true
                            contentWidth: availableWidth
                            ScrollBar.vertical: UI.ScrollBar {
                                parent: detailScroll
                                anchors.right: parent.right
                                anchors.top: parent.top
                                anchors.bottom: parent.bottom
                            }
                            ColumnLayout {
                                width: parent.width
                                spacing: 15
                                UI.Label { text: app.page === "updates" ? "UPDATE DETAILS" : "PLUGIN DETAILS"; color: UI.StudioTheme.muted; font.pixelSize: 9; font.letterSpacing: 1.5 }
                                UI.Label { Layout.fillWidth: true; text: app.selected ? app.selected.name : "Select a plugin"; font.pixelSize: 23; font.weight: Font.DemiBold; wrapMode: Text.Wrap }
                                UI.Label { visible: app.page !== "updates"; Layout.fillWidth: true; text: app.selected ? app.selected.id : "Inspect its source and manage it here."; font.pixelSize: 10; color: UI.StudioTheme.muted; wrapMode: Text.WrapAnywhere; font.family: "Adwaita Mono" }
                                RowLayout {
                                    visible: !!app.selected && app.page !== "updates"
                                    UI.Pill { text: app.selected?.firstParty ? "Built-in" : "Third-party"; ink: UI.StudioTheme.foreground }
                                    UI.Pill { text: app.selected?.enabled ? "Enabled" : "Disabled"; ink: app.selected?.enabled ? UI.StudioTheme.accent : UI.StudioTheme.muted }
                                }
                                ColumnLayout {
                                    Layout.fillWidth: true
                                    visible: !!app.selected && !app.selected.firstParty && app.page !== "updates"
                                    spacing: 8
                                    UI.Pill { objectName: "verificationBadge"; text: app.verificationFor(app.selected)?.label || ""; ink: app.verificationColor(app.selected) }
                                    UI.Label { Layout.fillWidth: true; text: app.verificationFor(app.selected)?.message || ""; font.pixelSize: 11; color: UI.StudioTheme.muted; wrapMode: Text.Wrap }
                                    UI.Label { objectName: "verificationSnapshot"; Layout.fillWidth: true; visible: !!app.verificationFor(app.selected)?.snapshotCommit; text: "Verified snapshot: " + (app.verificationFor(app.selected)?.snapshotCommit || "").slice(0, 12); font.pixelSize: 10; color: UI.StudioTheme.muted }
                                    UI.ActionButton { text: "Listing checks ↗"; visible: !!app.verificationFor(app.selected)?.url; onClicked: Qt.openUrlExternally(app.verificationFor(app.selected).url + "#verification") }
                                }
                                UI.Label { objectName: "communityCounts"; visible: app.page !== "updates" && !!app.communityFor(app.selected); Layout.fillWidth: true; text: app.communityText(app.selected) + "\nMarketplace hearts · GitHub stars"; color: UI.StudioTheme.foreground; font.pixelSize: 12; wrapMode: Text.Wrap }
                                UI.ActionButton { visible: app.page !== "updates" && !!app.communityFor(app.selected); text: "Marketplace ↗"; onClicked: Qt.openUrlExternally(app.communityFor(app.selected).url) }
                                UI.Label { visible: app.page !== "updates" && !!app.communityMessage; Layout.fillWidth: true; text: app.communityMessage; color: UI.StudioTheme.muted; font.pixelSize: 10; wrapMode: Text.Wrap }
                                UI.Label { visible: app.page !== "updates"; Layout.fillWidth: true; text: app.selected?.description || ""; wrapMode: Text.WordWrap; font.pixelSize: 12; color: UI.StudioTheme.muted; lineHeight: 1.4 }
                                Rectangle { visible: app.page !== "updates"; Layout.fillWidth: true; implicitHeight: 1; color: UI.StudioTheme.border }
                                UI.Label { visible: app.page !== "updates"; Layout.fillWidth: true; text: app.selected ? "Version  " + app.selected.version + "\nAuthor   " + app.selected.author : ""; font.pixelSize: 11; lineHeight: 1.7; color: UI.StudioTheme.muted; wrapMode: Text.Wrap }
                                UI.Label { visible: app.page !== "updates"; text: "SOURCE"; color: UI.StudioTheme.muted; font.pixelSize: 9; font.letterSpacing: 1.5 }
                                UI.Label { visible: app.page !== "updates"; Layout.fillWidth: true; text: app.selected?.remote || (app.selected?.firstParty ? "Shipped with Omarchy" : "Local files · no Git remote"); color: UI.StudioTheme.foreground; font.pixelSize: 11; wrapMode: Text.WrapAnywhere }
                                RowLayout {
                                    visible: app.page !== "updates"
                                    UI.ActionButton { text: "Open files ↗"; enabled: !!app.selected?.path; onClicked: Qt.openUrlExternally("file://" + app.selected.path) }
                                    UI.ActionButton { text: "Source ↗"; visible: !!app.selected?.remote && app.selected.remote.indexOf("https://") === 0; onClicked: Qt.openUrlExternally(app.selected.remote) }
                                }
                                Rectangle { Layout.fillWidth: true; implicitHeight: 1; color: UI.StudioTheme.border }
                                UI.Label { visible: app.page !== "updates"; text: "UPDATES"; color: UI.StudioTheme.muted; font.pixelSize: 9; font.letterSpacing: 1.5 }
                                UI.Label { visible: !!app.selected; Layout.fillWidth: true; text: app.selected ? app.checkLabel(app.selected) : ""; color: UI.StudioTheme.warning; font.pixelSize: 12; wrapMode: Text.WordWrap }
                                UI.Label {
                                    Layout.fillWidth: true
                                    visible: !!app.selected
                                    text: app.selected?.firstParty ? "Built-in plugins update together with Omarchy. They can be toggled here, but not uninstalled individually." : !app.selected?.managed ? "This plugin was installed locally. Replace its source files to update it." : "Installed commit: " + app.selected.revision + "\nLast check: " + (app.checks[app.selectedId]?.checkedAt ? new Date(app.checks[app.selectedId].checkedAt).toLocaleString() : "Not checked")
                                    font.pixelSize: 11; color: UI.StudioTheme.muted; wrapMode: Text.WordWrap; lineHeight: 1.4
                                }
                                UI.Label { visible: !!app.selected?.gitError; Layout.fillWidth: true; text: "Git problem: " + (app.selected?.gitError || ""); color: UI.StudioTheme.danger; font.pixelSize: 11; wrapMode: Text.Wrap }
                                RowLayout {
                                    visible: !!app.selected?.managed && app.page !== "updates"
                                    UI.ActionButton { text: "Check"; enabled: !app.busy; onClicked: app.execute({action: "check", id: app.selected.id}) }
                                    UI.ActionButton { text: "Install update"; primary: true; enabled: !app.busy && app.checks[app.selectedId]?.state === "available"; onClicked: app.confirmAction("update", app.selected) }
                                }
                                UI.UpdateSummary {
                                    Layout.fillWidth: true
                                    visible: app.checks[app.selectedId]?.state === "available"
                                    evidence: app.checks[app.selectedId]?.evidence ?? null
                                    legacyChanges: app.checks[app.selectedId]?.changes || ""
                                }
                                UI.Label { visible: app.page === "updates"; Layout.fillWidth: true; text: app.selected?.remote || ""; color: UI.StudioTheme.foreground; font.pixelSize: 11; wrapMode: Text.WrapAnywhere }
                                RowLayout {
                                    visible: app.page === "updates"
                                    UI.ActionButton { text: "Open files ↗"; enabled: !!app.selected?.path; onClicked: Qt.openUrlExternally("file://" + app.selected.path) }
                                    UI.ActionButton { text: "Source ↗"; visible: !!app.selected?.remote && app.selected.remote.indexOf("https://") === 0; onClicked: Qt.openUrlExternally(app.selected.remote) }
                                }
                                UI.Label { Layout.fillWidth: true; visible: app.selected?.canDisable === false; text: "A bar is always active. Enable a different bar to replace this one."; font.pixelSize: 11; color: UI.StudioTheme.muted; wrapMode: Text.WordWrap }
                            }
                        }

                    }
                }
                ColumnLayout {
                    visible: app.page === "settings"
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    Rectangle {
                        Layout.fillWidth: true
                        Layout.maximumWidth: 600
                        implicitHeight: settingsRows.implicitHeight + 36
                        radius: 13
                        color: UI.StudioTheme.surface
                        border.color: UI.StudioTheme.border
                        ColumnLayout {
                            id: settingsRows
                            anchors.fill: parent
                            anchors.margins: 18
                            spacing: 14
                            RowLayout {
                                Layout.fillWidth: true
                                UI.Label { Layout.fillWidth: true; text: "Automatic update checks" }
                                UI.Toggle {
                                    Accessible.role: Accessible.CheckBox; Accessible.checkable: true; Accessible.checked: value
                                    objectName: "autoCheck"; Accessible.name: "Automatic update checks"; value: app.automaticChecks
                                    enabled: !app.busy; onClicked: app.setSchedule(!value, app.checkHours)
                                }
                                UI.Filter {
                                    objectName: "autoInterval"; Accessible.name: "Check interval"; enabled: !app.busy
                                    model: app.hourOptions.map(h => h + (h === 1 ? " hour" : " hours"))
                                    currentIndex: app.hourOptions.indexOf(app.checkHours)
                                    onActivated: index => app.setSchedule(app.automaticChecks, app.hourOptions[index])
                                }
                            }
                            UI.Label { Layout.fillWidth: true; wrapMode: Text.WordWrap; color: UI.StudioTheme.muted
                                text: "When the Studio bar widget is loaded, checks contact installed Git remotes. Updates require your approval." }
                            UI.Label { Layout.fillWidth: true; wrapMode: Text.WordWrap; text: app.scheduledSummary }
                            Rectangle { Layout.fillWidth: true; implicitHeight: 1; color: UI.StudioTheme.border }
                            RowLayout {
                                Layout.fillWidth: true
                                UI.Label { id: startLabel; text: "Page at startup"; Layout.fillWidth: true }
                                UI.Filter {
                                    objectName: "startPageSetting"
                                    Accessible.name: startLabel.text
                                    model: ["My plugins", "Marketplace", "Updates"]
                                    currentIndex: Math.max(0, app.startPages.indexOf(preferences.startPage))
                                    onActivated: index => { preferences.startPage = app.startPages[index]; preferences.sync() }
                                }
                            }
                            Rectangle { Layout.fillWidth: true; implicitHeight: 1; color: UI.StudioTheme.border }
                            RowLayout {
                                Layout.fillWidth: true
                                UI.Label {
                                    id: verifiedDefaultLabel
                                    Layout.fillWidth: true
                                    text: "Start Marketplace with verified listings only"
                                    wrapMode: Text.WordWrap
                                    TapHandler { onTapped: verifiedDefault.click() }
                                }
                                UI.Toggle {
                                    id: verifiedDefault
                                    objectName: "verifiedDefaultSetting"
                                    Accessible.name: verifiedDefaultLabel.text
                                    Accessible.role: Accessible.CheckBox
                                    Accessible.checkable: true
                                    Accessible.checked: value
                                    value: preferences.verifiedOnly
                                    onClicked: {
                                        preferences.verifiedOnly = !value
                                        marketplaceView.verifiedOnly = preferences.verifiedOnly
                                        preferences.sync()
                                    }
                                }
                            }
                        }
                    }
                    Item { Layout.fillHeight: true }
                }
                UI.BarLayout {
                    id: barEditor; visible: app.page === "bar"; busy: app.busy; inventory: app.plugins
                    Layout.fillWidth: true; Layout.fillHeight: true
                    onReadRequested: if (app.page === "bar" && !app.demo) app.execute({action:"bar_read"})
                    onBusyChanged: if (visible && !busy && !token && !notice && !app.demo)
                        Qt.callLater(function() { if (barEditor.visible && !barEditor.token && !barEditor.notice) barEditor.readRequested() })
                    onApplyRequested: draft => app.execute(draft)
                }
                MarketplaceView {
                    id: marketplaceView
                    objectName: "marketplaceView"
                    visible: app.page === "marketplace"
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    catalog: app.marketplaceCatalog
                    installed: app.plugins
                    busy: app.busy || !!app.pendingInstall
                    loading: communityWorker.running || (!app.communityFetchedAt && app.busy && app.request.action === "list")
                    loadMessage: [app.communityMessage, app.catalogAgeLabel ? (app.catalogStale ? "Offline copy · " : app.catalogMinutes >= 15 ? "Cached · " : "") + app.catalogAgeLabel : ""].filter(Boolean).join("  ·  ")
                    undiscovered: app.undiscovered
                    onInventoryRequested: app.execute({action: "list"})
                    inspectId: app.inspectId
                    installNotice: app.installNotice
                    onInspectRequested: app.inspectInstalled()
                    operation: app.request.action || ""
                    operationUrl: app.request.url || ""
                    onRefreshRequested: app.loadCommunity()
                    onInstallRequested: (url, revision, warning, listingId, observedCommit) => {
                        if (warning) app.confirmAction("marketInstall", {remote: url, revision, warning, listingId, observedCommit})
                        else app.execute({action: "install", url, revision, listingId, observedCommit})
                    }
                }
                ListView {
                    visible: app.page === "activity"
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    clip: true
                    spacing: 10
                    model: app.events
                    ScrollBar.vertical: UI.ScrollBar {}
                    delegate: Rectangle {
                        id: eventRow
                        required property var modelData
                        width: ListView.view.width - 12
                        height: eventColumn.implicitHeight + 26
                        radius: 10
                        color: UI.StudioTheme.surface
                        ColumnLayout {
                            id: eventColumn
                            anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top; anchors.margins: 13
                            UI.Label { text: eventRow.modelData.time; color: UI.StudioTheme.muted; font.pixelSize: 10 }
                            UI.Label { Layout.fillWidth: true; text: eventRow.modelData.message; color: eventRow.modelData.error ? UI.StudioTheme.danger : UI.StudioTheme.foreground; wrapMode: Text.Wrap; font.pixelSize: 12 }
                        }
                    }
                    UI.Label { anchors.centerIn: parent; visible: app.events.length === 0; text: "Your next action will appear here."; color: UI.StudioTheme.muted }
                }
                ProgressBar {
                    id: operationProgressBar
                    objectName: "operationProgressBar"
                    Layout.fillWidth: true
                    visible: app.busy
                    from: 0
                    to: Math.max(1, app.operationProgress?.total || 0)
                    value: app.operationProgress?.completed || 0
                    indeterminate: !(app.operationProgress?.total > 0)
                    Accessible.name: app.status
                    implicitHeight: 4
                    background: Rectangle { color: UI.StudioTheme.border; radius: 2 }
                    contentItem: Item {
                        clip: true
                        Rectangle {
                            id: progressFill
                            width: parent.width * (operationProgressBar.indeterminate ? 0.25 : operationProgressBar.visualPosition)
                            height: parent.height
                            radius: 2
                            color: UI.StudioTheme.accent
                            x: operationProgressBar.indeterminate ? progressTravel * parent.width : 0
                            property real progressTravel: -0.25
                            NumberAnimation on progressTravel {
                                running: app.busy && !(app.operationProgress?.total > 0)
                                from: -0.25; to: 1; duration: 1100; loops: Animation.Infinite
                            }
                        }
                    }
                }
                RowLayout {
                    Layout.fillWidth: true
                    Rectangle { implicitWidth: 6; implicitHeight: 6; radius: 3; color: app.failed ? UI.StudioTheme.danger : app.busy ? UI.StudioTheme.warning : UI.StudioTheme.accent }
                    UI.Label { Layout.fillWidth: true; text: app.status.replace(/\n/g, " · "); elide: Text.ElideRight; font.pixelSize: 11; color: app.failed ? UI.StudioTheme.danger : UI.StudioTheme.muted; UI.Tooltip { visible: statusHover.hovered; text: app.status } HoverHandler { id: statusHover } }
                    UI.ActionButton { text: "Inspect installed plugin"; visible: !!app.inspectId && app.page !== "library" && !marketplaceView.detailsOpen; onClicked: app.inspectInstalled() }
                    UI.ActionButton { text: "Refresh"; visible: app.page !== "bar" && app.page !== "settings" && (app.page !== "marketplace" || !!app.pendingInstall || Object.keys(app.undiscovered).length > 0); enabled: !app.busy; implicitHeight: 30; onClicked: app.execute({action: "list"}) }
                }
            }
        }

        }

        Popup {
            id: confirmDialog
            property Item restoreItem: null
            onOpened: (installUrl.visible ? installUrl : cancelDialogButton).forceActiveFocus(Qt.PopupFocusReason)
            onClosed: { if (restoreItem && restoreItem.visible && restoreItem.enabled) restoreItem.forceActiveFocus(Qt.PopupFocusReason) }
            anchors.centerIn: parent
            width: 510
            padding: 26
            modal: true
            focus: true
            closePolicy: Popup.CloseOnEscape
            background: Rectangle { radius: 16; color: UI.StudioTheme.surface; border.color: UI.StudioTheme.accent }
            Overlay.modal: Rectangle { color: UI.StudioTheme.scrim }
            contentItem: ColumnLayout {
                spacing: 18
                UI.Label { Layout.fillWidth: true; text: app.dialogTitle(); font.pixelSize: 24; font.weight: Font.DemiBold; wrapMode: Text.WordWrap }
                UI.Label { Layout.fillWidth: true; text: app.dialogMessage(); font.pixelSize: 13; color: UI.StudioTheme.muted; wrapMode: Text.Wrap; lineHeight: 1.4 }
                ScrollView {
                    id: removalScroll
                    visible: app.dialogAction === "remove_many"
                    Layout.fillWidth: true
                    Layout.preferredHeight: Math.min(160, uninstallNamesLabel.implicitHeight + 12)
                    contentWidth: availableWidth
                    clip: true
                    ScrollBar.vertical: UI.ScrollBar {
                        parent: removalScroll
                        anchors.right: parent.right
                        anchors.top: parent.top
                        anchors.bottom: parent.bottom
                    }
                    UI.Label { id: uninstallNamesLabel; width: parent.width; text: app.uninstallNames(); wrapMode: Text.Wrap; font.pixelSize: 12 }
                }
                TextField {
                    id: installUrl
                    KeyNavigation.tab: cancelDialogButton
                    KeyNavigation.backtab: confirmButton.enabled ? confirmButton : cancelDialogButton
                    selectionColor: UI.StudioTheme.selected
                    selectedTextColor: UI.StudioTheme.foreground
                    visible: app.dialogAction === "install"
                    Layout.fillWidth: true
                    implicitHeight: 43
                    placeholderText: "https://github.com/author/plugin"
                    placeholderTextColor: UI.StudioTheme.muted
                    color: UI.StudioTheme.foreground
                    selectByMouse: true
                    font.pixelSize: 12
                    onAccepted: { if (confirmButton.enabled) confirmButton.clicked() }
                    background: Rectangle { color: UI.StudioTheme.background; radius: 8; border.color: installUrl.activeFocus ? UI.StudioTheme.accent : UI.StudioTheme.border }
                }
                UI.Label { Layout.fillWidth: true; visible: !!app.dialogTarget.remote; text: app.dialogTarget.remote || ""; color: UI.StudioTheme.foreground; font.pixelSize: 11; wrapMode: Text.WrapAnywhere }
                UI.Label { visible: app.demo; text: "Preview only. Actions are disabled."; color: UI.StudioTheme.warning; font.pixelSize: 12 }
                RowLayout {
                    Item { Layout.fillWidth: true }
                    UI.ActionButton {
                        id: cancelDialogButton; text: "Cancel"; onClicked: confirmDialog.close()
                        nextTabItem: confirmButton.enabled ? confirmButton : installUrl.visible ? installUrl : cancelDialogButton
                        previousTabItem: installUrl.visible ? installUrl : confirmButton.enabled ? confirmButton : cancelDialogButton
                    }
                    UI.ActionButton {
                        id: confirmButton
                        nextTabItem: installUrl.visible ? installUrl : cancelDialogButton
                        previousTabItem: cancelDialogButton
                        text: (app.dialogAction === "install" || app.dialogAction === "marketInstall") ? "Install plugin" : app.dialogAction === "remove_many" ? "Uninstall " + app.pendingIds.length + " plugins" : app.dialogAction === "remove" ? "Uninstall plugin" : app.dialogAction === "enable" ? "Enable plugin" : app.dialogAction === "disable" ? "Disable plugin" : "Install updates"
                        primary: app.dialogAction !== "remove" && app.dialogAction !== "remove_many"
                        danger: app.dialogAction === "remove" || app.dialogAction === "remove_many"
                        enabled: !app.demo && !app.busy && (app.dialogAction !== "install" || installUrl.text.trim().length > 0)
                        onClicked: {
                            let action = app.dialogAction
                            confirmDialog.close()
                            if (action === "marketInstall") app.execute({action: "install", url: app.dialogTarget.remote, revision: app.dialogTarget.revision, listingId: app.dialogTarget.listingId, observedCommit: app.dialogTarget.observedCommit})
                            else if (action === "install") app.execute({action: "install", url: installUrl.text})
                            else if (action === "remove_many") app.execute({action: "remove_many", ids: app.pendingIds.slice()})
                            else if (action === "update" || action === "updateAll") app.execute({action: "update", ids: app.pendingIds, revisions: app.checkedRevisions(app.pendingIds)})
                            else app.execute({action: action, id: app.dialogTarget.id})
                        }
                    }
                }
            }
        }
    }
}
