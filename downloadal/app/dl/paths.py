"""Where Downloadal keeps its files.

Program files (page, icons, the signing engine dlcore.exe) sit beside the code, or inside the bundle when frozen.
User data (the list of installed apps, the library of IPA files the user added, logs) lives in %LOCALAPPDATA%\\Downloadal,
or ~/Library/Application Support/Downloadal on a Mac. The Apple Account password is never written here: with
"remember" it goes to Windows Credential Manager, or the macOS Keychain.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

APP_NAME = "Downloadal"
VERSION = "1.3.2"


def support(lang: str) -> str:
    """The support page, told which app, version, system and language it is opened from. Nothing else is sent."""
    system = "mac" if sys.platform == "darwin" else "windows"
    return f"https://ibnkabed-support.pages.dev/?app=downloadal&v={VERSION}&os={system}&lang={lang}"

APP_ID = "IbnKabed.Downloadal"
SERVICE = "Downloadal"          # the name dlcore keeps its sign-in data under, in Windows Credential Manager

if getattr(sys, "frozen", False):
    ROOT = Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
else:
    ROOT = Path(__file__).resolve().parents[1]

if sys.platform == "darwin":
    _HOME = Path.home() / "Library" / "Application Support"
else:
    _HOME = Path(os.environ.get("LOCALAPPDATA", Path.home()))
DATA = Path(os.environ.get("DOWNLOADAL_DATA") or (_HOME / APP_NAME))
CORE_NAME = "dlcore.exe" if os.name == "nt" else "dlcore"
LOGS = DATA / "logs"
CACHE = DATA / "apps"
STATIC = ROOT / "static"
ASSETS = ROOT / "assets"


def core_exe() -> Path:
    """The signing engine: bundled in bin/, or the developer build of ../core."""
    for candidate in (ROOT / "bin" / CORE_NAME,
                      ROOT.parent / "core" / "target" / "release" / CORE_NAME):
        if candidate.exists():
            return candidate
    return ROOT / "bin" / CORE_NAME


def ensure() -> None:
    for folder in (DATA, LOGS, CACHE):
        folder.mkdir(parents=True, exist_ok=True)
