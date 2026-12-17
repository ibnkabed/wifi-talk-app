# Downloadal

A free Windows tool for installing iOS apps from Windows. Connect the iPhone, type your Apple Account (a free one is enough) and press Install: it downloads the app, checks its SHA-256, signs it and installs it. With a free Apple Account an app works for 7 days, so Downloadal renews it by itself every 5 days (a setting from 1 to 6 days, or off) while it runs and the iPhone is on the same Wi-Fi or on the cable. Your password goes to Apple only; with "remember" it is kept in Windows Credential Manager.

Download `Downloadal.exe` from the latest Release of this repository.

## Source

This folder is the full source of `Downloadal.exe`:

- `app/` — the program (Python): tray icon, flyout window and a local server on 127.0.0.1.
- `core/` — `dlcore`, the signing engine (Rust), built on isideload.
- `tools/build_downloadal.py` — builds the one exe: `cargo build --release` in `core/`, then `python tools/build_downloadal.py` with the packages in `app/requirements.txt`.

Tests: `python -m pytest app/tests`.

## License

GPL-3.0-or-later (see `LICENSE`). Copyright (c) 2026 IbnKabed
