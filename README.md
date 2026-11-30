# Plugin Studio

Browse the Omarchy Marketplace, manage installed plugins, and compare updates with the versions on your machine.

![Plugin Studio showing an example plugin inventory](preview.png)

## Install

Requires Omarchy Quattro with its shell and plugin commands (including `omarchy-plugin-catalog`), Quickshell, Qt 6 Quick Controls, Bash, Git, and Python 3.11 or newer. Run in an Omarchy terminal:

```sh
omarchy plugin add https://github.com/ztrek7/omarchy-plugin-studio --enable
```

Click **Plugin Studio** in the bar. To open it from a terminal, run `omarchy-shell shell summon io.github.ztrek7.plugin-studio '{}'`. To remove it:

```sh
omarchy plugin remove io.github.ztrek7.plugin-studio
```

If you used the earlier local build, disable its `local.plugin-gui` widget before enabling the public version to avoid two launcher buttons.

## Settings

Choose **Settings** in the sidebar to change the opening page or whether Marketplace starts with **Verified only** selected. Both preferences are saved for your user. You can still change the filter while browsing.

## Verification and updates

**Verified** means the installed checkout matched the marketplace’s reviewed commit and passed the local file checks at the last refresh. **Differs from verified** means the commits differ. **Local changes** means the installed files have edits. A local copy without Git history can show **Verification unknown**.

Plugin Studio fetches the catalog and preview images from `plugins.omarchy.org` and popularity counts from `api.omarchyplugins.com`. It matches them to your plugins locally. Update checks contact your plugins’ Git remotes when requested. Source scans run locally and flag patterns for inspection. Plugins you enable run with your user account’s permissions.

New installations start disabled. Plugin Studio asks for confirmation if a listing has neither a verified commit nor a scan, if the scan is incomplete or flags serious warnings, or if the scanned commit differs from the verified one. Review an update’s incoming commits, changed files, and scan results before installing. Omarchy fetches again during an update. If the remote changes during that fetch, an enabled plugin can reload the newer commit before Plugin Studio reports the mismatch. Built-in plugins update with Omarchy.

## Development

Run `./run` from the checkout. For a read-only example inventory, run `PLUGIN_STUDIO_DEMO=1 ./run`. Validate the manifest with `omarchy plugin validate .`. After the first launch, run the test suite:

```sh
QML_IMPORT_PATH="$XDG_RUNTIME_DIR/plugin-studio-qml" python3 -B -m unittest discover -s tests
```

[Report a security issue](SECURITY.md) · [MIT license](LICENSE)
