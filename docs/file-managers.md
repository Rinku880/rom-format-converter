# File manager test guide

Use the last feature branch to test all five menus together. The earlier branches are cumulative checkpoints. Report native Dolphin, Fedora in Distrobox and each native desktop separately. An automated test or a successful launch inside a container cannot establish native desktop compatibility.

## Fedora 45 in Distrobox

On the KDE host, enter the existing container with its own home.

```bash
distrobox enter file-manager-test
```

Run the rest **inside the container**. Check that the home is the separate one you configured. Use the container's own checkout, Python, file managers and plugins. The optional helper needs `dbus-run-session` for opening a manager. Normal installations do not need Distrobox or this helper.

```bash
cd "$HOME"
printf 'Home = %s\n' "$HOME"
rpm -q nautilus nautilus-python nemo Thunar cosmic-files
command -v dbus-run-session
git clone --branch feature/file-manager-documentation --single-branch https://github.com/Rinku880/rom-format-converter.git rfc-menu-source
cd rfc-menu-source
git rev-parse --short HEAD
python3 scripts/menu_test.py check
python3 scripts/menu_test.py install
python3 scripts/menu_test.py doctor
```

For a later test, return to that checkout and use `git pull --ff-only` before rerunning the helper. The installer uses a compatible PySide6 or downloads a private Qt runtime. You can test menu launches without installing any conversion engines. The `doctor` heading **Dolphin** refers to the disc engine, independent of the Dolphin file manager.

The helper creates a profile under `$HOME/.rfc-menu-test`. It sets HOME and the XDG data, config, cache and state directories for its children. Each manager gets a separate D-Bus session so another process cannot claim the request on the normal session bus. The test uses the existing display. Programs still have normal access to files and system resources. Don't run the normal installer or `--migrate` for this test.

### Test one manager at a time

Run one command, complete the checklist, then close the converter and the file manager before the next command. Keep the manager open until the converter closes.

```bash
python3 scripts/menu_test.py nautilus
python3 scripts/menu_test.py nemo
python3 scripts/menu_test.py thunar
python3 scripts/menu_test.py cosmic
```

1. In **Samples**, right-click the ISO. Look for exactly one **Convert ROM format…** action. It should open one Qt window with one row.
2. Close that window. Select the ISO and the mixed-case `.rVz` together. Expect one window with two separate rows. Select each row and compare the path, including the leading dashes, accents, quotes, dollar sign, percent sign and Unicode characters.
3. Both tiny samples are intentionally invalid. Expect **Skip** and a header or format error. There should be no output and no changes to the samples.
4. Right-click `unrelated.txt` alone. Nautilus, Nemo and Thunar should hide the action. COSMIC Files shows it for any files. Launching it on this file should give a skipped row. Dolphin uses the detected MIME type.
5. For a real conversion, use a **copy** of one known-good supported image with its required engine available in the test environment. Leave deletion off. Check the detected platform and targets, verification results and original file. Engine configuration for the test profile lives under `~/.rfc-menu-test/.config/rom-format-converter`. Never include keys in feedback.
6. Rerun `python3 scripts/menu_test.py install`, reopen each manager and check for duplicates. In Thunar and COSMIC you can also check that another custom action survives installation and removal.

If the menu never opens, run `python3 scripts/menu_test.py gui`. If this also fails, investigate Qt and display access first. A private D-Bus session might lack desktop services such as portals or theme watchers. On a non-COSMIC desktop, note any theme watcher or NVIDIA/Mesa warnings separately from whether the menu appears, the queue opens and the paths arrive intact.

### Logs and cleanup

Each helper command prints its own log path in `~/.rfc-menu-test/Logs`. Use **Show logs → Copy logs** inside the converter for job details. Include the commit, package versions, test environment, manager, number of selected files and what actually happened. Redact personal paths and never send ROMs or key files.

```bash
python3 scripts/menu_test.py uninstall
```

Open each manager through the helper again and confirm that the converter entry is gone. Cleanup removes the managed test installation. It leaves the checkout, samples, logs, settings and anything you added. Keep this profile for retests. The helper never recursively deletes it.

## Native Dolphin on Bazzite or SteamOS

Outside the box, use a separate checkout of the same branch and run these commands from its root. The helper installs **only Dolphin** in its test profile. Use the same checklist. If an invalid sample has a generic MIME type and no menu, try a recognized local image and record its type with `xdg-mime query filetype "/path/to/image"`.

```bash
python3 scripts/menu_test.py install-dolphin
python3 scripts/menu_test.py dolphin
python3 scripts/menu_test.py uninstall
```

For an ordinary installation in your regular desktop session, follow the [README](../README.md#install-on-linux). Close the affected file managers and finish any conversions first. To keep only Dolphin enabled when other programs are present, run `python3 scripts/install.py --no-nautilus --no-nemo --no-thunar --no-cosmic`. Use the same home and XDG environment for updates and removal.

## Integration details and troubleshooting

The installer generates all actions from `scripts/file_managers/`. Each starts the installed launcher with `gui --` and separate local path arguments. File filters are hints. Actual inspection, engine discovery, verification, output publication and deletion safeguards belong to the existing converter. Some virtual locations and remote URI selections have no usable local paths. Copy files locally first.

Paths below use `DATA` for `$XDG_DATA_HOME` (default `~/.local/share`) and `CONFIG` for `$XDG_CONFIG_HOME` (default `~/.config`). For helper runs, start at `~/.rfc-menu-test` instead of your normal home.

| Manager | Installed entry | Checks |
|---|---|---|
| Dolphin | `DATA/kio/servicemenus/rom-format-converter.desktop` | Check its executable bit, MIME association and Context Menu settings. The optional `DATA/mime/packages/rom-format-converter.xml` supplies only missing uncommon types. Check for `update-mime-database`. |
| Nautilus | `DATA/nautilus-python/extensions/rom_format_converter_menu.py` | Use Files 43+ with the 4.x Python loader in the same environment. Quit with `nautilus -q`. Run `NAUTILUS_PYTHON_DEBUG=misc nautilus` to check imports. Qt runs separately. |
| Nemo | `DATA/nemo/actions/rom-format-converter.nemo_action` | Requires 5.4.2+ for quoted paths. Run `nemo --version` with display access if detection fails. After `nemo -q`, use `NEMO_DEBUG=Actions nemo --debug`. A directory ending in a matching suffix may also be offered and then rejected. |
| Thunar | `CONFIG/Thunar/uca.xml` | Targets 4.18+ with thunar-uca. Quit with `thunar -q` before editing, then reopen. Check **Edit → Configure Custom Actions** and the **Appearance Conditions**. |
| COSMIC Files | `CONFIG/cosmic/com.system76.CosmicFiles/v1/context_actions` | Check for package support corresponding to upstream `epoch-1.0.10` or later. Run `cosmic-files --no-daemon` for output. The installer detects the executable only. Older versions can ignore the preset. No suffix filter is available. |

The manual debug commands in the table apply to a normal install. Use the helper for profile tests so the file manager reads the matching configuration. On Fedora, `rpm -q cosmic-files` reports the package version without launching a window.

### Protecting existing actions

The installer checks hashes for its own standalone files. For Thunar and COSMIC, it retains inherited actions on first use and records only the identity of the inserted entry and restoration metadata. It preserves unrelated actions, including later additions. It refuses to overwrite a conflicting or edited converter action. Close any settings editor and inspect the reported path before retrying. Do not delete the whole XML or RON file.

The shared editors accept UTF-8 Thunar XML and the documented COSMIC preset list format. Unrecognized syntax such as nested RON comments, unknown fields or entity declarations stops installation before activation. The installer also rejects symlinked destination files, symlinks below installation roots and managed settings over 1 MiB. On a first install, exclude an affected manager if you need the others while investigating. If the action is already managed, resolve the conflict first so the installer can remove it safely.

### Upstream contracts

- [KDE service menus](https://develop.kde.org/docs/apps/dolphin/service-menus/), [KIO selection logic](https://github.com/KDE/kio/blob/master/src/widgets/kfileitemactions.cpp) and [desktop entry Exec fields](https://specifications.freedesktop.org/desktop-entry/latest/exec-variables.html)
- [GNOME MenuProvider example](https://gnome.pages.gitlab.gnome.org/nautilus-python/nautilus-python-overview-example.html), [API 4 migration](https://gnome.pages.gitlab.gnome.org/nautilus-python/nautilus-python-migrating-to-4.html) and [Python extension loader](https://github.com/GNOME/nautilus-python/blob/master/src/nautilus-python.c)
- [Nemo action fields](https://github.com/linuxmint/nemo/blob/master/files/usr/share/nemo/action-info.md) and [Nemo 5.4.2 command expansion](https://github.com/linuxmint/nemo/blob/5.4.2/libnemo-private/nemo-action.c)
- [Thunar Custom Actions](https://docs.xfce.org/xfce/thunar/custom-actions) and [Thunar 4.20.5 XML model](https://github.com/xfce-mirror/thunar/blob/thunar-4.20.5/plugins/thunar-uca/thunar-uca-model.c)
- [COSMIC Files preset examples](https://github.com/pop-os/cosmic-files/pull/1728), [selection rules](https://github.com/pop-os/cosmic-files/blob/epoch-1.0.10/src/context_action.rs) and [argument expansion](https://github.com/pop-os/cosmic-files/blob/epoch-1.0.10/src/mime_app.rs)
- [XDG base directories](https://specifications.freedesktop.org/basedir/latest/), [Distrobox custom homes](https://distrobox.it/usage/distrobox-create/) and [entering a container](https://distrobox.it/usage/distrobox-enter/)
