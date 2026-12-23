# Engine setup

Install only the engines you plan to use. Check the result from a terminal with `~/.local/bin/rom-format-converter doctor`. For a desktop session, put your settings in `~/.config/rom-format-converter/engines.toml`, or under `$XDG_CONFIG_HOME/rom-format-converter` if you override the config directory. Create the directory first. Use a separate line for each setting. All are optional.

```toml
# Example for an existing Fedora Distrobox and venv
nsz = "~/.local/share/nsz-venv-314/bin/nsz"
nsz_box = "nsz-box"

# Uncomment only paths you have installed locally
# wit = "~/.local/bin/wit"
# gametdb = "~/Data/wiitdb-en.txt"
# nscb = "~/.local/bin/nscb"
# switch_keys = "~/.switch/prod.keys"
```

Keep **only paths and the box name** in this file. Values are strings. A leading tilde expands to your home directory. Shell substitutions are never evaluated. A malformed configuration blocks startup until corrected. Restart the app after editing it.

| Setting | Environment override | Default lookup |
|---|---|---|
| `wit` | `WIT_PATH` | PATH, `~/.local/bin/wit`, `~/bin/wit` |
| `gametdb` | `RVZ_GAMETDB` | Dolphin's English `wiitdb-en.txt` |
| `nsz` | `RFC_NSZ` | `nsz` on PATH with its sibling Python interpreter |
| `nsz_box` | `RFC_NSZ_BOX` | Native NSZ, no container |
| `nscb` | `RFC_NSCB` | `nscb` on PATH |
| `switch_keys` | `RFC_SWITCH_KEYS` | `prod.keys` or `keys.txt` in `~/.switch`, then in the XDG config directory's `nsz` folder |

Environment variables take precedence. For isolation, use separate Python environments for the Qt app and NSZ. Terminal exports may be absent from a running file manager.

## Wii and GameCube

Use either a native [Dolphin Emulator](https://dolphin-emu.org/) installation that includes `dolphin-tool` or the official [Flatpak](https://flathub.org/apps/org.DolphinEmu.dolphin-emu). The adapter prefers an installed Flatpak and otherwise tries PATH. The Flatpak gets a per-process directory grant for the conversion. No permanent Flatpak override is made.

```bash
flatpak install --user flathub org.DolphinEmu.dolphin-emu
flatpak run --command=dolphin-tool org.DolphinEmu.dolphin-emu --help
```

For native installations, try `dolphin-tool --help`. The adapter uses `header`, `convert` and `verify` and expects English reports. No particular native Dolphin version has been validated against real discs here.

To write WBFS/CISO, install [Wiimms ISO Tools](https://wit.wiimm.de/download.html) separately and check `wit --version`. Keep any required companion files with the executable. WIT is unnecessary for native output. Restart the converter to refresh cached tool discovery.

## Switch

Both engines need your existing local keys. The converter does not fetch, bundle, transmit or print them. It passes a local path to the engine and keeps the raw Switch engine output out of application logs. A readable file is a prerequisite. Only successful engine checks can establish that it works for a particular input.

### Native NSZ

Use [NSZ 5.0.0](https://pypi.org/project/nsz/5.0.0/) in a dedicated venv on a compatible system.

```bash
python3 -m venv "$HOME/.local/share/nsz-env"
"$HOME/.local/share/nsz-env/bin/python" -m pip install 'nsz==5.0.0'
RFC_NSZ="$HOME/.local/share/nsz-env/bin/nsz" ~/.local/bin/rom-format-converter doctor
```

Set `nsz = "~/.local/share/nsz-env/bin/nsz"` in the TOML file for desktop launches. Leave `nsz_box` unset for native use. The adapter checks package metadata in that venv and runs its console script with isolated Python.

### Existing Distrobox

For the existing `nsz-box` example above, verify that the venv is accessible inside the box.

```bash
distrobox enter --name nsz-box --no-tty -- "$HOME/.local/share/nsz-venv-314/bin/nsz" --help
```

Change both settings to match your box and venv. If creating a new venv inside your existing Fedora box, use the native venv commands there, then set the corresponding shared path and box name on the host. The host and box must see the same venv, input directory, temporary directory and key path. This includes any external disk containing the source. The UI, other adapters and Trash run on the host.

### Experimental XCI

Use the [NSCB Rust 0.1.18 release](https://github.com/cxfcxf/nscb_rust/releases/tag/v0.1.18). Only the Linux amd64 asset `nscb_rust-linux-amd64` with the following SHA-256 is accepted.

```text
de5e5078581fa2f86126e5280fb617b246bc349df4ca381ab00eb2c4265cf47b
```

Check the downloaded file with `sha256sum`, make it executable, and set `nscb` to its absolute path. An existing pinned executable from the older converter can also be selected. The adapter verifies its digest and rechecks its file identity before each invocation. No other version or architecture is currently enabled.

## Licensing and distribution

The [MIT License](../LICENSE) covers the original ROM Format Converter code and documentation. Keep the copyright and permission notice with copies or substantial portions of the software.

External tools and libraries retain their own licenses. If you redistribute any of them, review the terms for the specific components and versions you include.

- [Qt for Python](https://doc.qt.io/qtforpython-6/licenses.html) offers commercial and open-source licensing paths. Check the precise PySide6 Essentials wheel and its bundled Qt libraries before packaging them.
- [Dolphin's COPYING](https://github.com/dolphin-emu/dolphin/blob/master/COPYING) documents GPL and component-specific terms. [Wiimms ISO Tools](https://github.com/Wiimm/wiimms-iso-tools) specifies GPL version 2 or later.
- [NSZ 5.0.0](https://pypi.org/project/nsz/5.0.0/) identifies its license as MIT. Review transitive dependencies separately.
- Redistribution rights for [NSCB Rust](https://github.com/cxfcxf/nscb_rust) have not been established here. Keep it user-supplied. Keep the English title database external as well.
