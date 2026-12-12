import QtQuick
import Quickshell
import "."
import "ui" as UI

App {
    id: app
    demo: true
    function find(item, name) {
        if (item.objectName === name) return item
        for (let child of item.children || []) {
            let match = find(child, name)
            if (match) return match
        }
        return null
    }
    function assertThat(condition, message) {
        if (!condition) { console.error("SMOKE FAILED: " + message); Qt.exit(1); throw new Error(message) }
    }
    Timer {
        interval: 1200
        running: true
        onTriggered: {
            let originalChecks = app.checks
            app.request = {action: "check"}
            app.receiveWorkerLine(JSON.stringify({event: "progress", action: "check", message: "Checked 1 of 2", completed: 1, total: 2, check: {id: "example.focus", state: "available", message: "Update available"}}))
            app.assertThat(app.checks["example.focus"].state === "available" && app.operationProgress.completed === 1, "streamed checks appear before completion")
            app.assertThat(app.output === "", "progress is separate from final JSON")
            app.receiveWorkerLine(JSON.stringify({event: "progress", action: "update", message: "stale"}))
            app.assertThat(app.status === "Checked 1 of 2", "unrelated progress is ignored")
            app.receiveWorkerLine(JSON.stringify({ok: false, error: "Disconnected"}))
            app.finish(1)
            app.assertThat(app.failed && app.status === "Disconnected" && app.operationProgress === null, "terminal error clears progress")
            app.checks = originalChecks
            app.output = ""
            app.request = {}
            app.status = "Preview mode · example data · changes disabled"
            app.failed = false
            let origin = app.find(app.windowItem, "origin")
            let search = app.find(app.windowItem, "search")
            let state = app.find(app.windowItem, "stateFilter")
            app.assertThat(!!origin && !!search && !!state, "controls exist")
            app.assertThat(app.page === "library" && origin.currentIndex === 2 && state.currentIndex === 0, "opens My plugins with Third-party and Any status")
            app.assertThat(app.filtered.length === 4, "default view includes third-party plugins only")
            app.assertThat(app.communityText(app.plugins.find(p => p.id === "example.weather")) === "♥ 24   ★ 138", "listed plugin shows both counts")
            app.assertThat(app.communityText(app.plugins.find(p => p.id === "example.metrics")) === "♥ —   ★ 0", "unknown counts differ from zero")
            app.assertThat(app.communityText(app.plugins.find(p => p.id === "io.github.ztrek7.plugin-studio")) === "", "unlisted plugin has no invented counts")
            let verifiedPlugin = app.plugins.find(p => p.id === "example.weather")
            app.assertThat(app.verificationFor(verifiedPlugin).state === "verified", "installed commit verification is shown")
            app.assertThat(app.verificationFor(app.plugins.find(p => p.id === "example.metrics")).state === "different", "different installed commit is distinguished")
            app.assertThat(app.verificationFor(Object.assign({}, verifiedPlugin, {commit: "b".repeat(40)})).state !== "verified", "stale commit badge is rejected")
            app.assertThat(app.verificationFor(Object.assign({}, verifiedPlugin, {remote: "https://other/plugin"})).state !== "verified", "stale repository badge is rejected")
            app.assertThat(app.verificationFor(Object.assign({}, verifiedPlugin, {dirty: true})).state !== "verified", "stale clean-checkout badge is rejected after local edits")
            app.assertThat(app.verificationFor(Object.assign({}, verifiedPlugin, {dirty: null})).state !== "verified", "failed local file check cannot reuse verified badge")
            app.assertThat(app.verificationFor(app.plugins[0]) === null, "built-ins do not borrow community verification")
            app.assertThat(!!app.find(app.windowItem, "verificationBadge"), "verification badge is rendered in details")
            let snapshotLabel = app.find(app.windowItem, "verificationSnapshot")
            app.assertThat(!!snapshotLabel && snapshotLabel.visible && snapshotLabel.text.indexOf("Verified snapshot:") === 0, "verified snapshot evidence is displayed")
            let savedVerification = app.verification
            let savedPlugins = app.plugins
            let changedVerification = Object.assign({}, savedVerification)
            changedVerification[verifiedPlugin.id] = Object.assign({}, savedVerification[verifiedPlugin.id], {state: "unverified", label: "Unverified", snapshotCommit: ""})
            app.verification = changedVerification
            app.assertThat(!snapshotLabel.visible, "unverified listing does not claim a verified snapshot")
            app.plugins = savedPlugins.map(p => p.id === verifiedPlugin.id ? Object.assign({}, p, {dirty: true}) : p)
            changedVerification = Object.assign({}, savedVerification)
            changedVerification[verifiedPlugin.id] = Object.assign({}, savedVerification[verifiedPlugin.id], {state: "modified", label: "Local changes", dirty: true})
            app.verification = changedVerification
            app.assertThat(app.find(app.windowItem, "verificationBadge").text === "Local changes", "local changes badge is rendered")
            app.assertThat(app.verificationColor(app.selected) === UI.StudioTheme.foreground, "local changes use the caution color")
            app.assertThat(snapshotLabel.visible, "local changes can still show genuine verified snapshot evidence")
            app.assertThat(app.verificationFor(verifiedPlugin).state === "unknown", "stale modified badge is rejected after restoring clean files")
            app.plugins = savedPlugins
            app.verification = savedVerification
            origin.currentIndex = 1
            app.assertThat(app.filtered.length === 4, "built-in filter")
            origin.currentIndex = 2
            app.assertThat(app.filtered.length === 4, "third-party filter")
            state.currentIndex = 2
            app.assertThat(app.filtered.length === 1 && app.filtered[0].id === "example.focus", "combined status and source filters")
            origin.currentIndex = 0
            state.currentIndex = 0
            search.text = "FORECAST"
            app.assertThat(app.filtered.length === 1, "case-insensitive search")
            search.text = "no-such-plugin"
            app.assertThat(app.filtered.length === 0, "empty search")
            search.text = ""
            app.selectedId = "example.weather"
            let manage = app.find(app.windowItem, "managePlugins")
            app.assertThat(manage.visible && manage.enabled, "management actions are reachable")
            app.confirmAction("remove", app.selected)
            app.assertThat(app.dialogTitle() === "Uninstall Forecast?", "uninstall confirmation names the selected plugin")
            app.dismissDialog()
            let selectUninstall = app.find(app.windowItem, "selectUninstallButton")
            let uninstallSelected = app.find(app.windowItem, "uninstallSelectedButton")
            selectUninstall.clicked()
            app.toggleUninstall("example.weather")
            app.toggleUninstall("example.focus")
            app.toggleUninstall("omarchy.audio")
            app.assertThat(app.uninstallIds.length === 2 && uninstallSelected.enabled, "bulk selection excludes built-ins")
            uninstallSelected.clicked()
            app.assertThat(app.dialogAction === "remove_many" && app.pendingIds.length === 2, "bulk uninstall requires confirmation")
            app.assertThat(app.uninstallNames().indexOf("Forecast") >= 0 && app.uninstallNames().indexOf("example.focus") >= 0, "confirmation names every plugin")
            app.toggleUninstall("example.focus")
            app.assertThat(app.pendingIds.length === 2, "confirmation holds a fixed snapshot of selected IDs")
            app.dismissDialog()
            search.text = "focus"
            app.assertThat(app.uninstallIds.length === 0, "filter changes remove hidden selections")
            search.text = ""
            app.toggleUninstall("example.focus")
            selectUninstall.clicked()
            app.assertThat(!app.uninstallMode && app.uninstallIds.length === 0, "cancel selection clears targets")
            app.selectedId = "example.weather"
            app.confirmAction("update", app.selected)
            app.assertThat(app.pendingIds.length === 1 && app.pendingIds[0] === "example.weather", "individual update target")
            // Popup exercised in a separate render mode below; close before capture.
            app.confirmAction("updateAll", null)
            app.assertThat(app.pendingIds.length === 2, "batch update targets")
            let revisions = app.checkedRevisions(app.pendingIds)
            app.assertThat(revisions["example.metrics"] === "9999999999999999999999999999999999999999", "updates carry the full reviewed commit")
            // Closing via the popup's public parent overlay children keeps test hooks
            // out of the production controls.
            app.dialogAction = "install"
            if (Quickshell.env("PLUGIN_STUDIO_CAPTURE_DIALOG") !== "1") {
                app.dismissDialog()
            }
            if (app.plugins.length !== 8 || app.enabledCount !== 6 || app.availableIds.length !== 2) {
                console.error("SMOKE FAILED: inventory counts", app.plugins.length, app.enabledCount, app.availableIds.length)
                Qt.exit(1)
                return
            }
            app.page = "updates"
            app.assertThat(app.filtered.length === 2, "Updates must show only the two available updates, not the up-to-date Git plugin")
            app.assertThat(app.filtered.every(p => app.checks[p.id].state === "available"), "every update row has an available update")
            let savedChecks = app.checks
            let details = app.find(app.windowItem, "updateTechnicalDetails")
            let detailsToggle = app.find(app.windowItem, "updateDetailsToggle")
            app.assertThat(!!details && !details.visible, "technical evidence starts collapsed")
            detailsToggle.clicked()
            app.assertThat(details.visible && details.text.indexOf("Installed:") === 0 && details.text.indexOf("6666666") >= 0, "details identify exact commits")
            app.selectedId = "example.metrics"
            app.assertThat(!details.visible, "changing plugin collapses technical details")
            app.selectedId = "example.weather"
            let many = Object.assign({}, savedChecks[app.selectedId].evidence, {commitCount: 14, omittedCommits: 2})
            let manyChecks = Object.assign({}, savedChecks)
            manyChecks[app.selectedId] = Object.assign({}, savedChecks[app.selectedId], {evidence: many})
            app.checks = manyChecks
            app.assertThat(app.find(app.windowItem, "updateMoreChanges").text.indexOf("11 more") === 0, "compact preview discloses omitted descriptions")
            detailsToggle.clicked()
            app.assertThat(details.text.indexOf("2 older commit descriptions omitted") >= 0, "technical details disclose history limit")
            app.checks = savedChecks
            app.checks = {}
            app.assertThat(app.filtered.length === 0 && app.availableIds.length === 0, "unchecked plugins do not appear as updates")
            app.assertThat(!app.selected, "empty Updates page has no stale plugin details")
            app.assertThat(app.emptyMessage().indexOf("Click Check updates") >= 0, "unchecked state prompts a check")
            app.checks = {"example.focus": {state: "current"}, "example.weather": {state: "current"}, "example.metrics": {state: "error", message: "Offline"}}
            app.assertThat(app.filtered.length === 0 && app.availableIds.length === 0, "current and failed checks do not appear as updates")
            app.assertThat(app.emptyMessage().indexOf("could not be checked") >= 0, "failed checks are not described as up to date")
            app.checks = {"example.focus": {state: "current"}, "example.weather": {state: "current"}, "example.metrics": {state: "current"}}
            app.assertThat(app.emptyMessage() === "No updates available.", "successful zero-result check")
            origin.currentIndex = 1
            state.currentIndex = 2
            app.checks = savedChecks
            app.assertThat(app.filtered.length === 2, "library filters do not hide available updates")
            origin.currentIndex = 0
            state.currentIndex = 0
            app.selectedId = "example.weather"
            if (Quickshell.env("PLUGIN_STUDIO_CAPTURE_UPDATES") !== "1") { app.page = "library"; origin.currentIndex = 2 }
            let pluginsBeforeUninstall = app.plugins
            app.uninstallMode = true
            app.uninstallIds = ["example.focus", "example.weather"]
            app.request = {action: "remove_many"}
            app.output = JSON.stringify({ok: true, results: [{id: "example.focus", ok: true, message: "Removed"}, {id: "example.weather", ok: false, message: "Local changes"}]})
            app.finish(0)
            app.assertThat(!app.plugins.some(p => p.id === "example.focus") && app.plugins.some(p => p.id === "example.weather"), "only successful removals disappear")
            app.assertThat(app.uninstallIds.length === 1 && app.uninstallIds[0] === "example.weather", "failed removals remain selected")
            app.assertThat(app.failed && app.status.indexOf("1 failed") >= 0, "partial failure is visible")
            app.plugins = pluginsBeforeUninstall
            app.checks = savedChecks
            app.uninstallIds = []
            app.uninstallMode = false
            app.output = ""
            app.request = {}
            app.refreshStatus = ""
            app.failed = false
            let market = app.marketView
            let savedCatalog = app.marketplaceCatalog
            let savedInstalled = app.plugins
            let sample = Object.assign({}, savedCatalog[0], {id: "sample.primary", repo: "https://github.com/fixture/multi", name: "First"})
            let sibling = Object.assign({}, sample, {id: "sample.sibling", name: "Second"})
            app.marketplaceCatalog = [sample, sibling]
            app.plugins = [{id: sample.id, remote: sample.repo, name: "First", firstParty: false, enabled: false, kinds: []}]
            app.assertThat(market.isInstalled(sample) && !market.isInstalled(sibling), "shared repository preserves exact installation identity")
            app.assertThat(market.repoKey("git@github.com:FIXTURE/Multi.git") === sample.repo
                && market.repoKey("ssh://git@github.com/FIXTURE/Multi.git/") === sample.repo
                && market.repoKey("https://example.org/FiXtUrE.git") === "https://example.org/FiXtUrE",
                "repository keys preserve transport aliases and non-GitHub path case")
            market.query = "sample.sibling"
            app.assertThat(market.results.length === 1 && market.results[0].id === sibling.id, "find by listing ID")
            market.query = "fixture/multi"
            app.assertThat(market.results.length === 2, "find by repository")
            market.query = ""
            app.marketplaceCatalog = savedCatalog
            app.plugins = savedInstalled
            app.assertThat(market.verifiedOnly && market.sortIndex === 0, "marketplace defaults to verified and most starred")
            app.assertThat(market.results[0].id === "notes" && market.results.length === 4, "verified filter excludes unverified high-star entries")
            market.toggleCategory("Appearance")
            market.toggleCategory("System")
            app.assertThat(market.results.length === 3, "selected categories are combined with OR")
            market.sortIndex = 1
            app.assertThat(market.results[0].id === "dock", "most hearts sort works within categories")
            market.verifiedOnly = false
            app.assertThat(market.results[0].id === "unverified", "verified checkbox can be turned off")
            market.query = "wallpaper"
            app.assertThat(market.results.length === 1 && market.results[0].id === "wallpaper", "marketplace search combines with filters")
            let installedUrls = []
            let installedRevisions = []
            let warnings = []
            market.installRequested.connect(function(url, revision, warning) { installedUrls.push(url); installedRevisions.push(revision); warnings.push(warning) })
            market.install(market.results[0])
            app.assertThat(installedUrls.length === 1 && installedUrls[0] === market.results[0].repo, "one click requests install without confirmation")
            app.assertThat(installedRevisions[0] === market.results[0].verificationCommit && !warnings[0], "verified install checks the listed commit")
            market.install(app.marketplaceCatalog.find(p => p.id === "suite"))
            app.assertThat(installedUrls.length === 1, "manual-only listings cannot be installed")
            const unverifiedListing = app.marketplaceCatalog.find(p => p.id === "unverified")
            market.install(unverifiedListing)
            app.assertThat(warnings[1].includes("no verified commit"), "unreviewed install requests confirmation")
            app.dismissDialog()
            market.openDetails(market.results[0])
            market.selectedCategories = []
            market.query = ""
            market.verifiedOnly = true
            market.sortIndex = 0
            market.closeDetails()
            if (Quickshell.env("PLUGIN_STUDIO_CAPTURE_MARKET") === "1") app.page = "marketplace"
            app.windowItem.grabToImage(function(result) {
                if (app.page === "updates") {
                    let summary = app.find(app.windowItem, "updateSummary")
                    let position = summary.mapToItem(app.windowItem, 0, 0)
                    app.assertThat(summary.visible && position.y >= 0 && position.y + summary.height <= app.windowItem.height, "update summary is visible without scrolling")
                }
                const destination = Quickshell.env("PLUGIN_STUDIO_PREVIEW_FILE")
                if (destination) app.assertThat(result.saveToFile(destination), "could not save the preview")
                console.log("SMOKE PASSED: inventory, source/status filters, search, update targets, window render")
                Qt.quit()
            })
        }
    }
}
