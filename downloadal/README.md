# Downloadal

This folder is a copy of the source of `Downloadal.exe`, attached to this repository's Releases (GPL: the source goes
where the exe goes). Downloadal installs iPhone apps from Windows with your own free Apple Account; its home is
https://github.com/ibnkabed/downloadal-desktop and the apps are on https://downloadal.pages.dev

Build: `cargo build --release` in `core/`, then `python tools/build_downloadal.py` with the packages in
`app/requirements.txt`. Tests: `python -m pytest app/tests`.

GPL-3.0-or-later (see `LICENSE`). Copyright (c) 2026 IbnKabed
