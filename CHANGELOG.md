# Changelog

## Unreleased

- Added user-local Nautilus, Nemo, Thunar and COSMIC Files actions alongside Dolphin. All five use the existing Qt queue and verification rules.
- Detect file managers independently of the desktop, support exclusions and preserve unrelated actions during updates and removal.
- Added an isolated manual test profile with sample files and per-command logs. Desktop testing is pending.

- Added shared detection, sequential jobs, no-overwrite publication, cancellation and headless commands.
- Integrated Wii and GameCube conversion with DolphinTool, GameTDB naming and optional WIT loader output.
- Added NSZ to NSP and experimental XCI secure-content conversion with per-file verification.
- Unified file selection, progress, logs, original retention and per-file results in PySide6.
- Added Linux user-local installation, one KDE service menu, optional legacy migration and shared engine configuration.
