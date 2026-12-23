# ROM Format Converter

Convert Wii, GameCube and Nintendo Switch images from a Linux file manager, the desktop window or the command line. Each file gets its own compatible destinations and verification checks. Jobs run one at a time and write beside the source. **Originals stay in place by default.**

This is a development build. Start with a known-good backup and leave deletion off. XCI support is experimental.

![The Qt batch window showing Wii, GameCube, NSZ and XCI jobs and a skipped generic ISO](docs/queue.png)

*Example queue with synthetic files and simulated engine availability.*

## Install on Linux

Run these commands as your regular user **where your file manager runs**. For a native desktop on Bazzite or SteamOS, run them on the host. Distrobox is optional. To try the four new menus inside a separate Fedora home, skip to [Distrobox testing](#distrobox-testing).

```bash
python3 scripts/install.py --list-file-managers
python3 scripts/install.py
~/.local/bin/rom-format-converter doctor
~/.local/bin/rom-format-converter
```

Use Python 3.11+ with venv and pip. The desktop installer reuses a compatible PySide6 or installs PySide6 Essentials (6.6 to below 7) in a private environment from PyPI. The converter needs no sudo, system image changes or previous installation. The installer leaves conversion engines to you. See [engine setup](docs/engines.md) for DolphinTool, WIT, NSZ and NSCB Rust. Missing engines affect only their routes.

### File managers

Select one or more local files, right-click and choose **Convert ROM format…**. Each adapter passes the selection to the same Qt queue. The converter checks actual file contents before offering a destination. Menu visibility by itself says nothing about whether an image is valid. You can also drag files into the window.

| File manager | Integration and requirements | If the action is missing |
|---|---|---|
| KDE Dolphin | KIO service menu for Plasma 6, `update-mime-database` from shared-mime-info | Reopen Dolphin. Check Configure Dolphin → Context Menu and the file's MIME type. |
| GNOME Files (Nautilus) | Files 43+, nautilus-python 4.x (`nautilus-python` on Fedora, `python3-nautilus` on Debian) | Run `nautilus -q` and reopen. Check that the Python extension loader is installed for that copy of Files. |
| Cinnamon Nemo | Native action, Nemo 5.4.2+ for filename quoting | Run `nemo --version` in a graphical session. Check the Actions preferences, then quit with `nemo -q` and reopen. |
| Xfce Thunar | Custom Actions plugin (thunar-uca), targeting 4.18+ | Run `thunar -q` and reopen. Check Edit → Configure Custom Actions. |
| COSMIC Files | Custom context actions from upstream `epoch-1.0.10` onward | Check the package version and restart. Older builds lack the native preset mechanism. |

Dolphin filters by MIME type, including generic ISOs. It reuses existing registrations and adds low-priority globs for missing uncommon extensions. Nautilus, Nemo and Thunar filter by filename. COSMIC Files can distinguish files from folders but cannot filter by extension. Its action appears on unrelated files too. Use local files throughout. Desktop integration and native distribution compatibility are still awaiting manual verification.

### Installation options

The installer checks executables on `PATH` independently of the active desktop. All detected integrations are enabled together by default. Detection cannot check every plugin or distro backport. The installer skips Nemo if it cannot confirm safe quoting support. Close active jobs and quit the affected file managers before changing the installation.

| Option for `python3 scripts/install.py` | Effect |
|---|---|
| `--list-file-managers` | Print detection results, requirements and destination paths without installing |
| `--no-dolphin` or `--no-kde` | Exclude the KDE menu only. DolphinTool remains available for conversions. |
| `--no-nautilus`, `--no-nemo`, `--no-thunar`, `--no-cosmic` (alias `--no-cosmic-files`) | Exclude individual integrations. Combine flags as needed. |
| `--no-file-managers` | Install the GUI and CLI without menus |
| `--headless` | CLI only, no Qt or menus |
| `--migrate` | With Dolphin enabled, back up and disable recognized legacy actions and launchers |
| `--uninstall` | Remove the managed installation and restore unchanged migration backups to free paths |

To update, rerun the installer with your preferred flags. Each run replaces the previous selection, including removal of previously managed integrations now excluded or unavailable. For example, `python3 scripts/install.py --no-nemo --no-cosmic` keeps the remaining detected integrations. Use the same home and XDG directories for installation, updates and removal.

The launcher lives in `~/.local/bin`. Builds and ownership records live under `$XDG_DATA_HOME/rom-format-converter` (normally `~/.local/share/rom-format-converter`). Thunar and COSMIC share configuration with other actions under `$XDG_CONFIG_HOME` (normally `~/.config`). The installer checks ownership and edits only the converter entries. It stops on conflicts or unrecognized settings. Uninstall leaves unrelated menus, user settings, thumbnailers, engines and games in place. Optional migration keeps a `.rfc-disabled` backup if the original path is occupied or the backup changed.

### Distrobox testing

From the host, enter the existing test box created with a separate `--home`.

```bash
distrobox enter file-manager-test
```

Inside the box, from this checkout, run the following. The optional helper requires `dbus-run-session` to open file managers. It creates a separate test profile under `~/.rfc-menu-test` and excludes Dolphin from this install.

```bash
python3 scripts/menu_test.py check
python3 scripts/menu_test.py install
python3 scripts/menu_test.py nautilus
```

Right-click one sample, then both image samples. Expect one converter window per invocation and one skipped row per invalid image. Close both windows before repeating the last command with `nemo`, `thunar` and `cosmic`. Finish with `python3 scripts/menu_test.py uninstall`. A successful run establishes behavior in that container only.

See the [manual test guide](docs/file-managers.md) for a fresh checkout, isolated native Dolphin testing, logs, configuration paths, limitations and upstream references.

## Supported conversions

Each input can use the outputs on its row except its own format. WBI is a CISO input alias. GameCube ISO and GCM are distinct filename choices for the same raw layout.

| Platform | Inputs | Outputs | Required engine |
|---|---|---|---|
| Wii | ISO, RVZ, GCZ, WIA, WBFS, CISO/WBI | ISO, RVZ, GCZ, WIA, WBFS, CISO | DolphinTool and English GameTDB. WIT for WBFS/CISO output |
| GameCube | ISO, GCM, RVZ, GCZ, WIA, CISO/WBI | ISO, GCM, RVZ, GCZ, WIA, CISO | DolphinTool and English GameTDB. WIT for CISO output |
| Nintendo Switch | NSZ | NSP | NSZ 5.0.0 and local keys |
| Nintendo Switch, experimental | XCI | NSP, secure content only | Pinned NSCB Rust 0.1.18 Linux amd64 and local keys |

Excluded formats include NKit restoration, WDF, TGC, WiiWare/WAD, Wii U/NFS/eShop containers, directories, split ISO/WBFS (including standalone `.wbf1`), multi-disc WBFS, PSP CSO, XCZ and all reverse Switch conversions. Switch paths containing line breaks are rejected. There is no standalone rename command. [Issue #1](https://github.com/Rinku880/rom-format-converter/issues/1) tracks WDF, RVM, NKit v1 ISO/GCZ and split WBFS.

## Use the queue

Choose **Convert to** per row or select **Skip**. The common selector appears only if every recognized file has a destination in common. A missing dependency or ambiguous GameTDB title appears in the details. Select a row for its path, warnings, and completed output size. **Show logs** and **Copy logs** expose the latest 20,000 lines in memory. Review paths before sharing them.

**Cancel** stops queued work and asks the running job to stop safely. A Distrobox invocation can finish its current step first. Completed outputs remain. A failed file does not prevent subsequent jobs.

## Command line

Add `~/.local/bin` to PATH or use the full launcher path. Quote filenames. Put `--` before names that begin with a dash.

```bash
rom-format-converter doctor
rom-format-converter inspect --json -- "Disc 1.iso" "Package.nsz"
rom-format-converter gui --to rvz -- "Disc 1.iso" "Disc 2.gcm"
rom-format-converter convert --to rvz --verbose -- "Disc 1.iso" "Disc 2.gcm"
rom-format-converter convert --to nsp --json -- "Package.nsz" "Cartridge.xci"
```

`inspect` reads bounded metadata and checks available routes without converting. The GUI accepts a preselection and leaves incompatible rows on Skip. Headless `convert` requires one target and reports each file separately. Use separate invocations for different headless targets. `--json` produces one record per file on stdout. `--verbose` sends progress to stderr.

Exit codes are 0 for success, 1 for any skipped or failed file, 2 for invalid usage or configuration, and 130 for interruption. `doctor` reports optional tools separately and can exit 0 with some unavailable.

## Verification and original files

| Route | Evidence required before publishing | Original |
|---|---|---|
| Native disc to native disc | Clean Dolphin checks, matching reconstructed SHA-1, platform, game ID, disc number, revision and logical size where recorded | Kept unless permanent deletion is explicitly enabled |
| Loader input to native disc | Matching reconstructed data, identity and strict warning policy | Always kept |
| Loader output | Verified temporary ISO when needed, disc identity, Dolphin checks, WIT DIFF with all partitions and a positive Wii DATA partition checksum report for Wii | Always kept |
| NSZ to NSP | Successful content verification on both files, a completed decompression and both reconstructed SHA-256 values matching the actual NSP on disk | Separate, confirmed **Trash original** action only |
| XCI to NSP | Two complete level-3 reports, positive ordered verdicts, one-to-one NCA coverage and unchanged or restored-header SHA-256 matches | Separate, individually confirmed Trash action with a cartridge-data warning |

**WBFS and CISO are loader copies.** Unused data can be discarded. **An NSP cannot reconstruct the original XCI.** The GUI uses the host's `gio trash` and rechecks both files before a manual Trash action. No Switch or loader route is eligible for automatic deletion. `--delete-lossless` permanently removes only an eligible verified native disc original after successful publication and sync. This bypasses Trash.

The default warning policy is strict. `--allow-loader-warnings` enables only known Low warnings for detected loader inputs. The exact conditions, compression defaults, naming and disk requirements are in [verification notes](docs/verification.md).

## Development and test status

```bash
PYTHONPATH=src QT_QPA_PLATFORM=offscreen python3 -m unittest discover -v
ruff check src scripts tests
ruff format --check src scripts tests
```

Install PySide6 Essentials to include the offscreen widget tests. See [test coverage and architecture](docs/verification.md#test-coverage) for the limits of these checks. Real-game conversion, Wii hardware and an interactive Bazzite desktop still need validation.

[Changelog](CHANGELOG.md) · [Dependency and licensing notes](docs/engines.md#licensing-and-distribution)

## License

Copyright (c) 2026 Alexandru Bira. The original code and documentation are available under the [MIT License](LICENSE).

Third-party tools and libraries retain their own licenses. This repository contains no ROMs, keys or third-party engine binaries.
