"""Builds Downloadal as one exe: dist/Downloadal.exe (with its SHA-256 beside it).

    python tools/build_downloadal.py

Needs the signing engine built first: cargo build --release in core/ (core/target/release/dlcore.exe).
"""
from __future__ import annotations

import hashlib
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC, DIST, WORK = ROOT / "app", ROOT / "dist", ROOT / "build"
CORE = ROOT / "core" / "target" / "release" / "dlcore.exe"


def main() -> None:
    subprocess.run([sys.executable, str(ROOT / "ci" / "version_guard.py"), "build", "Desktop"], check=True)
    if not CORE.exists():
        raise SystemExit("dlcore.exe is missing: run cargo build --release in core/ first.")
    subprocess.run([
        sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--onefile", "--windowed", "--name", "Downloadal",
        "--icon", str(SRC / "assets" / "app.ico"), "--version-file", str(ROOT / "tools" / "version_info_downloadal.txt"),
        "--add-data", f"{SRC / 'static'};static", "--add-data", f"{SRC / 'assets'};assets",
        "--add-binary", f"{CORE};bin",
        "--collect-submodules", "uvicorn", "--hidden-import", "pystray._win32",
        "--exclude-module", "pytest", "--exclude-module", "IPython", "--exclude-module", "tkinter",
        "--exclude-module", "pymobiledevice3", "--exclude-module", "av", "--exclude-module", "numpy",
        "--distpath", str(DIST), "--workpath", str(WORK), "--specpath", str(WORK), str(SRC / "main.py"),
    ], check=True, cwd=SRC)
    exe = DIST / "Downloadal.exe"
    digest = hashlib.sha256(exe.read_bytes()).hexdigest()
    (DIST / "Downloadal.exe.sha256").write_text(f"{digest}  Downloadal.exe\n", encoding="utf-8")
    print(exe, exe.stat().st_size, digest)


if __name__ == "__main__":
    main()
