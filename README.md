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

**Verified** means the installed checkout matched the marketplace’s reviewed commit and passed the local file checks at the last refresh. **Differs from verified** means the commits differ. **Local changes** means the installed files have edits or extra files. An ignored Python cache passes the check when Plugin Studio can reproduce its bytecode from the corresponding tracked source using the current Python interpreter. A local copy without Git history can show **Verification unknown**.

Plugin Studio fetches the catalog and preview images from `plugins.omarchy.org` and popularity counts from `api.omarchyplugins.com`. It matches them to your plugins locally. Update checks and pre-uninstall checks for unpublished commits contact the selected Git remotes. Local inventory and verification data stay on your computer. Plugins you enable run with your user account’s permissions.

Studio requests installation without enabling the plugin. After an add it refreshes the local inventory and reports the actual enabled state. Marketplace installs recheck the current public listing and Git revision. Listings without a verified commit require confirmation. Cached catalog data is fresh for 15 minutes and can be browsed offline for up to seven days. Refresh catalog fetches a new copy.

Use **Manage** in My plugins to uninstall. Studio keeps checkouts containing local work, ignored user files, stashes or unpublished commits. Before removing a clean Git checkout or a local plugin folder it saves a private recovery copy under `$XDG_STATE_HOME/plugin-studio/removed` (normally `~/.local/state/plugin-studio/removed`). Activity shows the exact path.

Review the incoming commits and changed files before updating. Updates whose files require Git conversion filters need manual review. Plugin Studio validates the exact commit you reviewed in a temporary folder, updates your checkout to that commit, and asks Omarchy to reload it. Later upstream changes require a new update check. Built-in plugins update with Omarchy.

## Development

Run `./run` from the checkout. For a read-only example inventory, run `PLUGIN_STUDIO_DEMO=1 ./run`. Validate the manifest with `omarchy plugin validate .`. After the first launch, run the test suite:

```sh
QML_IMPORT_PATH="$XDG_RUNTIME_DIR/plugin-studio-qml" python3 -B -m unittest discover -s tests
```

[Report a security issue](SECURITY.md) · [MIT license](LICENSE)
