"""The apps Downloadal can install: the IPA files the user brought, none built in.

Downloadal holds no app list. The user downloads an app's IPA (from the app's page, or anywhere) and Downloadal
picks it up from the Downloads folder by itself, or the user adds a file by hand. Each IPA is copied into the
library (%LOCALAPPDATA%\\Downloadal\\library), so renewals keep working after the download is deleted, and is known
by its bundle id: a newer file of the same app replaces the older one, and an older file found by itself never does.

An app added by hand has a folder of its own: Downloadal takes later versions of that app from there too. A copy is
checked against its source, and against the `<file>.ipa.sha256` beside it when there is one.
"""
from __future__ import annotations

import ctypes
import hashlib
import json
import logging
import os
import plistlib
import re
import shutil
import struct
import threading
import time
import uuid
import zipfile
import zlib
from pathlib import Path, PurePosixPath

from .paths import DATA

log = logging.getLogger("dl.library")

LIBRARY = DATA / "library"
INDEX = LIBRARY / "library.json"
OLD_CACHE = DATA / "apps"          # where Downloadal 1.1 kept the IPAs it downloaded itself
MAX_IPA = 2 << 30                  # 2 GB
MAX_PLIST = 1 << 20
ICON_PX = 96
SETTLE_S = 2.0                     # a file must stay unchanged this long before it is read (still downloading)


def downloads_folder() -> Path:
    """The user's Downloads folder (DOWNLOADAL_WATCH overrides it, for checks)."""
    forced = os.environ.get("DOWNLOADAL_WATCH")
    if forced:
        return Path(forced)
    if os.name != "nt":
        return Path.home() / "Downloads"
    try:
        class GUID(ctypes.Structure):
            _fields_ = [("d1", ctypes.c_uint32), ("d2", ctypes.c_uint16), ("d3", ctypes.c_uint16), ("d4", ctypes.c_ubyte * 8)]
        g = uuid.UUID("374DE290-123F-4565-9164-39C4925E467B")
        guid = GUID(g.fields[0], g.fields[1], g.fields[2], (ctypes.c_ubyte * 8)(*g.bytes[8:]))
        out = ctypes.c_wchar_p()
        if ctypes.windll.shell32.SHGetKnownFolderPath(ctypes.byref(guid), 0, None, ctypes.byref(out)) == 0:
            path = Path(out.value)
            ctypes.windll.ole32.CoTaskMemFree(out)
            return path
    except Exception:  # noqa: BLE001
        pass
    return Path.home() / "Downloads"


def same_folder(a, b) -> bool:
    return os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))


def version_key(version: str) -> tuple:
    """1.10 is newer than 1.9, and 1.2 is the same version as 1.2.0."""
    numbers = [int(n) for n in re.findall(r"\d+", version or "")]
    while numbers and numbers[-1] == 0:
        numbers.pop()
    return tuple(numbers)


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def published_sha256(path: Path) -> str | None:
    """The checksum published for this very file, in `<name>.ipa.sha256` beside it."""
    try:
        with open(path.with_name(path.name + ".sha256"), encoding="utf-8", errors="ignore") as f:
            found = re.search(r"\b[0-9a-fA-F]{64}\b", f.read(4096))
    except OSError:
        return None
    return found.group(0).lower() if found else None


# ---------- reading an IPA ----------
def _app_dir(names: list[str]) -> str:
    for name in names:
        parts = PurePosixPath(name).parts
        if len(parts) >= 3 and parts[0] == "Payload" and parts[1].endswith(".app") and parts[2] == "Info.plist":
            return f"Payload/{parts[1]}/"
    raise ValueError("not an iPhone app (no Payload/*.app/Info.plist)")


def read_ipa(path: Path) -> dict:
    """The app's name, bundle id and version, and its icon as PNG bytes (or None)."""
    if path.stat().st_size > MAX_IPA:
        raise ValueError("file too large")
    with zipfile.ZipFile(path) as z:
        names = z.namelist()
        base = _app_dir(names)
        info_entry = z.getinfo(base + "Info.plist")
        if info_entry.file_size > MAX_PLIST:
            raise ValueError("Info.plist too large")
        info = plistlib.loads(z.read(info_entry))
        bundle = str(info.get("CFBundleIdentifier") or "").strip()
        if not bundle or "/" in bundle or "\\" in bundle or len(bundle) > 200:
            raise ValueError("the app has no valid bundle id")
        name = str(info.get("CFBundleDisplayName") or info.get("CFBundleName") or bundle)[:80]
        version = str(info.get("CFBundleShortVersionString") or info.get("CFBundleVersion") or "")[:40]
        build = str(info.get("CFBundleVersion") or "")[:40]
        return {"bundle_id": bundle, "name": name, "version": version, "build": build, "icon": _icon(z, names, base, info)}


def _icon(z: zipfile.ZipFile, names: list[str], base: str, info: dict) -> bytes | None:
    prefixes = []
    for key in ("CFBundleIcons", "CFBundleIcons~ipad"):
        files = ((info.get(key) or {}).get("CFBundlePrimaryIcon") or {}).get("CFBundleIconFiles") or []
        prefixes += [str(f) for f in files]
    prefixes += ["AppIcon"]
    found = [n for n in names if n.startswith(base) and "/" not in n[len(base):] and n.lower().endswith(".png")
             and any(n[len(base):].startswith(p) for p in prefixes)]
    for name in sorted(found, key=lambda n: z.getinfo(n).file_size, reverse=True):
        try:
            return _to_png(z.read(name))
        except Exception as error:  # noqa: BLE001
            log.info("icon %s: %s", name, error)
    return None


def _chunk(kind: bytes, data: bytes) -> bytes:
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)


def uncrush(data: bytes) -> bytes:
    """Apple's CgBI PNG (raw deflate, BGRA) as a standard PNG; other PNGs come back unchanged."""
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("not a PNG")
    pos, chunks, cgbi = 8, [], False
    while pos + 8 <= len(data):
        length, kind = struct.unpack(">I4s", data[pos:pos + 8])
        chunks.append((kind, data[pos + 8:pos + 8 + length]))
        cgbi |= kind == b"CgBI"
        pos += 12 + length
    if not cgbi:
        return data
    ihdr = next(c for k, c in chunks if k == b"IHDR")
    width, height, depth, colour = struct.unpack(">IIBB", ihdr[:10])
    if depth != 8 or colour != 6:
        raise ValueError("unexpected CgBI format")
    raw = bytearray(zlib.decompressobj(-15).decompress(b"".join(c for k, c in chunks if k == b"IDAT")))
    stride = width * 4 + 1
    if len(raw) < stride * height:
        raise ValueError("short image data")
    for row in range(height):          # BGRA -> RGBA; filters work per channel, so the swap is safe before unfiltering
        start = row * stride + 1
        line = raw[start:start + width * 4]
        line[0::4], line[2::4] = line[2::4], line[0::4]
        raw[start:start + width * 4] = line
    return (b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", ihdr) + _chunk(b"IDAT", zlib.compress(bytes(raw[:stride * height])))
            + _chunk(b"IEND", b""))


def _to_png(data: bytes) -> bytes:
    import io

    from PIL import Image

    image = Image.open(io.BytesIO(uncrush(data))).convert("RGBA")
    image.thumbnail((ICON_PX, ICON_PX))
    out = io.BytesIO()
    image.save(out, "PNG")
    return out.getvalue()


# ---------- the library ----------
class Library:
    def __init__(self, watch: Path | None = None) -> None:
        self.watch = watch or downloads_folder()
        self._lock = threading.RLock()
        try:
            self.index: dict = json.loads(INDEX.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.index = {}
        self.index.setdefault("apps", {})
        self.index.setdefault("seen", {})    # a file already read (path -> "size:mtime"), so it is read once
        self._sizes: dict[str, tuple[int, float, float]] = {}
        self.skipped: dict | None = None     # the last older file that was not taken, for the window to say so

    def _save(self) -> None:
        LIBRARY.mkdir(parents=True, exist_ok=True)
        tmp = INDEX.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.index, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(INDEX)

    def apps(self) -> list[dict]:
        with self._lock:
            return sorted(self.index["apps"].values(), key=lambda a: a.get("added_at", 0), reverse=True)

    def get(self, key: str) -> dict | None:
        with self._lock:
            app = self.index["apps"].get(key)
            return dict(app) if app else None

    def ipa(self, key: str) -> Path:
        return LIBRARY / f"{key}.ipa"

    def icon(self, key: str) -> Path | None:
        path = LIBRARY / f"{key}.png"
        return path if key in self.index["apps"] and path.exists() else None

    def add(self, source: Path, origin: str = "file") -> dict:
        """Reads an IPA and keeps a checked copy of it. Raises ValueError when it is not an iPhone app or is damaged.
        An app added by hand from outside Downloads takes its later versions from that folder (`folder`)."""
        source = Path(source)
        try:
            meta = read_ipa(source)
        except (zipfile.BadZipFile, plistlib.InvalidFileException, KeyError) as error:
            raise ValueError(f"not an iPhone app: {error}") from error
        key = meta["bundle_id"]
        digest = sha256_of(source)
        published = published_sha256(source)
        if published and published != digest:
            raise ValueError("checksum")
        with self._lock:
            LIBRARY.mkdir(parents=True, exist_ok=True)
            tmp = LIBRARY / f"{key}.part"
            try:
                shutil.copyfile(source, tmp)
                if sha256_of(tmp) != digest:
                    raise ValueError("copy")
                tmp.replace(self.ipa(key))
            finally:
                tmp.unlink(missing_ok=True)
            icon = LIBRARY / f"{key}.png"
            if meta["icon"]:
                icon.write_bytes(meta["icon"])
            else:
                icon.unlink(missing_ok=True)
            folder = (self.index["apps"].get(key) or {}).get("folder")
            if origin == "file":
                folder = None if same_folder(source.parent, self.watch) else str(source.parent)
                # What is there now was the user's to choose from: only files that come later are taken by themselves.
                for path in self._ipas(source.parent):
                    self._mark_seen(path)
            self.index["apps"][key] = {"key": key, "name": meta["name"], "version": meta["version"],
                                       "build": meta["build"], "sha256": digest, "folder": folder,
                                       "file": source.name, "origin": origin, "added_at": time.time(),
                                       "icon": bool(meta["icon"])}
            if self.skipped and self.skipped["key"] == key:
                self.skipped = None
            self._save()
        log.info("added %s %s from %s", key, meta["version"], origin)
        return self.get(key)

    def digest(self, key: str) -> str | None:
        """The SHA-256 of the copy kept for this app (computed once for a copy an earlier version kept)."""
        with self._lock:
            app = self.index["apps"].get(key)
            if app is None:
                return None
            if not app.get("sha256"):
                try:
                    app["sha256"] = sha256_of(self.ipa(key))
                    app.setdefault("build", "")
                    self._save()
                except OSError:
                    return None
            return app["sha256"]

    def remove(self, key: str) -> None:
        with self._lock:
            if self.index["apps"].pop(key, None) is None:
                return
            self._save()
        for suffix in (".ipa", ".png"):
            (LIBRARY / f"{key}{suffix}").unlink(missing_ok=True)

    @staticmethod
    def _ipas(folder) -> list[Path]:
        try:
            return [p for p in Path(folder).iterdir() if p.suffix.lower() == ".ipa" and p.is_file()]
        except OSError:                          # a drive that is not there now
            return []

    def _mark_seen(self, path: Path) -> None:
        try:
            st = path.stat()
        except OSError:
            return
        self.index["seen"][str(path)] = f"{st.st_size}:{int(st.st_mtime)}"

    def scan(self, now: float | None = None) -> list[dict]:
        """Takes every IPA that finished downloading since the last look: any app from the Downloads folder, and from
        the folder of an app added by hand only that app. Returns what was taken."""
        now = now or time.time()
        with self._lock:
            own: dict[str, set[str]] = {}
            for app in self.index["apps"].values():
                if app.get("folder") and not same_folder(app["folder"], self.watch):
                    own.setdefault(app["folder"], set()).add(app["key"])
        added = self._scan_folder(self.watch, None, now)
        for folder, keys in own.items():
            added += self._scan_folder(Path(folder), keys, now)
        return added

    def _scan_folder(self, folder: Path, only: set[str] | None, now: float) -> list[dict]:
        added = []
        for path in self._ipas(folder):
            try:
                st = path.stat()
            except OSError:
                continue
            sign = f"{st.st_size}:{int(st.st_mtime)}"
            key = str(path)
            if self.index["seen"].get(key) == sign:
                continue
            last = self._sizes.get(key)
            if not last or last[0] != st.st_size or last[1] != st.st_mtime:
                self._sizes[key] = (st.st_size, st.st_mtime, now)     # first look, or still growing
                continue
            if now - last[2] < SETTLE_S:
                continue
            try:
                app = self._take(path, only)
            except (ValueError, zipfile.BadZipFile, plistlib.InvalidFileException, KeyError) as error:
                log.info("skipped %s: %s", path.name, error)
                app = None
            except OSError as error:             # in use now (an install reads the kept copy): looked at again later
                log.info("not read yet %s: %s", path.name, error)
                continue
            with self._lock:
                self.index["seen"][key] = sign
                self._save()
            if app:
                added.append(app)
        return added

    def _take(self, path: Path, only: set[str] | None) -> dict | None:
        """Adds a file found by itself, unless it is an older version than the one kept."""
        meta = read_ipa(path)
        if only is not None and meta["bundle_id"] not in only:
            return None
        have = self.get(meta["bundle_id"])
        if have and self.ipa(have["key"]).exists() and version_key(meta["version"]) < version_key(have["version"]):
            log.info("%s is older than the copy kept, not taken", path.name)
            self.skipped = {"key": have["key"], "name": have["name"], "version": meta["version"],
                            "have": have["version"], "at": time.time()}
            return None
        return self.add(path, origin="downloads" if only is None else "folder")

    def migrate(self, installed: list[dict]) -> bool:
        """Downloadal 1.1 downloaded its five apps itself: their IPAs come into the library under their bundle id,
        so apps installed before keep being renewed. Returns True when a record changed."""
        changed = False
        for record in installed:
            bundle = record.get("bundle_id")
            if not bundle or record.get("app") == bundle:
                continue
            if bundle not in self.index["apps"]:
                old = sorted(OLD_CACHE.glob(f"{record['app']}-*.ipa"), key=lambda p: p.stat().st_mtime, reverse=True)
                if not old:
                    continue
                try:
                    self.add(old[0], origin="earlier version")
                except (ValueError, OSError) as error:
                    log.info("migrate %s: %s", record["app"], error)
                    continue
            record["app"] = bundle
            changed = True
        return changed
