# ROM Format Converter

Convert Wii, GameCube and Nintendo Switch images from one Linux desktop window or the command line. Each file gets its own compatible destinations and verification checks. Jobs run one at a time and write beside the source. **Originals stay in place by default.**

**v0.1.0-beta.1 · Linux**

Real-game validation is pending. Start with a copy of a known-good backup and leave deletion off. XCI support is experimental.

![The Qt batch window showing Wii, GameCube, NSZ and XCI jobs and a skipped generic ISO](docs/queue.png)

*Example queue with synthetic files and simulated engine availability.*

## Install on Linux

Extract the complete source ZIP or check out this version. Open a terminal in the folder containing this README and run the commands below as your regular user. On Bazzite, run the installer on the host, outside Distrobox.

```bash
python3 scripts/install.py
~/.local/bin/rom-format-converter doctor
~/.local/bin/rom-format-converter
```

Use Python 3.11+ with venv and pip. The desktop installer uses a compatible PySide6 already available to the chosen Python or installs PySide6 Essentials in a private environment from PyPI. KDE integration uses `update-mime-database`. The app and its runtime live under `$XDG_DATA_HOME/rom-format-converter` (normally `~/.local/share/rom-format-converter`). No sudo, system image changes or previous converter installation are needed.

The installer does not install conversion engines. See [engine setup](docs/engines.md) for native DolphinTool, Dolphin Flatpak, WIT, a native NSZ venv, an existing Fedora Distrobox or NSCB Rust. Missing engines affect only their routes.

| Command from the project folder | Result |
|---|---|
| `python3 scripts/install.py` | Install or update the GUI, CLI and one KDE action |
| `python3 scripts/install.py --no-kde` | GUI and CLI only |
| `python3 scripts/install.py --headless` | CLI only, no Qt required |
| `python3 scripts/install.py --migrate` | Install, then back up and disable recognized legacy actions and launchers |
| `python3 scripts/install.py --uninstall` | Remove the managed installation and restore unchanged migration backups to free paths |

Close running jobs before updating or uninstalling. To update, get the new source and rerun the installer with your preferred options. It tests a fresh build before activation and checks ownership of the launcher, service menu and MIME file. Updating with a different installation mode replaces the previous mode.

### KDE Plasma 6 and Dolphin file manager

Reopen Dolphin after installation. Select one or more local files, right-click and choose **Convert ROM format…**. You can also drag files into the window. Existing MIME types are reused. Only missing uncommon extensions get a low-priority fallback. A generic ISO can display the action, but it still has to pass Nintendo header checks.

Migration is optional. The installer checks action identifiers and command paths before renaming matching files with a `.rfc-disabled` suffix. Unrecognized or edited files may need manual review. Uninstall leaves an archived file alone if the original path is occupied or the backup has changed. Existing engines, old runtime directories, unrelated menus, thumbnailer registrations and game files are left in place.

## Supported conversions

Each input can use the outputs on its row except its own format. WBI is a CISO input alias. GameCube ISO and GCM are distinct filename choices for the same raw layout.

| Platform | Inputs | Outputs | Required engine |
|---|---|---|---|
| Wii | ISO, RVZ, GCZ, WIA, WBFS, CISO/WBI | ISO, RVZ, GCZ, WIA, WBFS, CISO | DolphinTool and English GameTDB. WIT for WBFS/CISO output |
| GameCube | ISO, GCM, RVZ, GCZ, WIA, CISO/WBI | ISO, GCM, RVZ, GCZ, WIA, CISO | DolphinTool and English GameTDB. WIT for CISO output |
| Nintendo Switch | NSZ | NSP | NSZ 5.0.0 and local keys |
| Nintendo Switch, experimental | XCI | NSP, secure content only | Pinned NSCB Rust 0.1.18 Linux amd64 and local keys |

Excluded formats include NKit restoration, WDF, TGC, WiiWare/WAD, Wii U/NFS/eShop containers, directories, split ISO/WBFS (including standalone `.wbf1`), multi-disc WBFS, PSP CSO, XCZ and all reverse Switch conversions. Switch paths containing line breaks are rejected. There is no standalone rename command.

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
