# Plugin Studio

Manage installed plugins, browse the Omarchy Marketplace, arrange bar widgets and review updates.

![Plugin Studio with the Bar layout editor open on an example configuration](preview.png)

## Install

Requires Omarchy Quattro with its shell and plugin commands (including `omarchy-plugin-catalog`), Quickshell, Qt 6 Quick Controls, Bash, Git, and Python 3.11 or newer. Bar layout saves to an existing file require Linux atomic file exchange on the configuration filesystem. Run in an Omarchy terminal:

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

**Automatic update checks** are off initially. Choose an interval of 1, 3, 6, 12 or 24 hours (initially 6). A loaded Studio bar widget checks installed Git remotes even with the window closed. Multiple monitors share a timer. Windows and background workers share the operation lock and the last full check. Opening the window alone does not start a scheduler. Failed attempts count toward the interval. Turning checks off stops future automatic checks; an in-flight check can finish. Apply updates explicitly in **Updates**, where you can also inspect failed checks and individual check times. Preferences and check results are private user files under the XDG config and state directories.

**My plugins** combines the type, source, status and search filters. A plugin can match more than one manifest kind. Entries without a usable kind appear under **Unknown**.

## Bar layout

Select **Bar layout** to read the running Omarchy 4.6.1 bar configuration. Drag a row onto a widget or section end, including an empty section. For keyboard use, Tab to a row and press Up or Down, or choose a destination and activate **Move to end**. The center start/end regions and the tray drawer are separate destinations. **Reset** discards the draft. **Apply** writes the complete reordered entries and checks the running shell's response.

Before Apply, Studio keeps an exact pre-save copy in `$XDG_STATE_HOME/plugin-studio/bar-backups` (normally `~/.local/state/plugin-studio/bar-backups`). It rechecks the file and effective configuration. When there was no user file, Studio saves the effective defaults as `inherited-*.json` and creates the override only if the path is still free. To resume inheritance later, preserve subsequent edits and move the override aside.

For an existing file, Studio exchanges a private, fully written replacement with `shell.json` in one filesystem operation. The actual displaced file stays under `~/.config/omarchy/.plugin-studio-recovery/shell-*.json`, with the same filename as the pre-save backup, including after a successful save. An editor holding the old file open can still write to that retained file. The new configuration and pre-save backup are owner-only. Linked paths and unsafe directories are refused. If exchange is unavailable, Studio leaves the existing file in place.

Another editor can save at any time. Studio checks the displaced file against the reviewed original and confirms the new file with the shell. If either check fails, read the reported paths before retrying. The live path may already contain Studio’s layout or another editor’s later save. Close or finish any open editors, compare the **live file**, the **displaced entry** and the **pre-save backup**, then merge the wanted changes yourself. Studio never swaps a conflicting file back automatically. After an interrupted save, inspect both directories. A recovery slot for an existing file contains the proposed file before the exchange and the displaced entry after it. You can remove old recovery files after closing editors and checking their contents.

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
