import QtQuick
import Quickshell
import "."

// Read-only integration check against the running Omarchy session.
App {
    id: app
    Timer {
        interval: 200
        running: true
        repeat: true
        property int attempts: 0
        onTriggered: {
            attempts++
            if ((app.busy || !app.communityFetchedAt) && attempts < 300) return
            stop()
            if (app.failed || app.plugins.length === 0) {
                console.error("LIVE VERIFY FAILED: " + app.status)
                Qt.exit(1)
                return
            }
            if (!app.communityFetchedAt || !app.marketView.results.length) {
                console.error("LIVE VERIFY FAILED: Marketplace has no visible listings. " + app.communityMessage)
                Qt.exit(1)
                return
            }
            const thirdParty = app.plugins.filter(p => !p.firstParty)
            for (const plugin of thirdParty) {
                const badge = app.verificationFor(plugin)
                if (badge.label === "Verification unavailable" || badge.label === "Checking verification…") {
                    console.error("LIVE VERIFY FAILED: missing catalog result for " + plugin.id)
                    Qt.exit(1)
                    return
                }
            }
            console.log("LIVE MARKETPLACE PASSED: " + app.marketView.results.length + " visible listings, "
                        + thirdParty.length + " installed third-party badges checked")
            Qt.quit()
        }
    }
}
