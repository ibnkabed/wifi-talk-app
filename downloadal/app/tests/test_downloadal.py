"""Downloadal checks that need no iPhone and no Apple Account."""
from __future__ import annotations

import json
import os
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
os.environ["DOWNLOADAL_DATA"] = tempfile.mkdtemp(prefix="dl-test-")
WATCH = Path(tempfile.mkdtemp(prefix="dl-watch-"))
os.environ["DOWNLOADAL_WATCH"] = str(WATCH)
sys.path.insert(0, str(ROOT))

import io  # noqa: E402
import plistlib  # noqa: E402
import struct  # noqa: E402
import zipfile  # noqa: E402
import zlib  # noqa: E402

from dl import core, library, manager, paths, server  # noqa: E402

paths.ensure()


def _png(colour=(10, 20, 200, 255)) -> bytes:
    from PIL import Image
    out = io.BytesIO()
    Image.new("RGBA", (8, 8), colour).save(out, "PNG")
    return out.getvalue()


def _crush(png: bytes) -> bytes:
    """Apple's CgBI form of a PNG: raw deflate and BGRA, as Xcode writes app icons."""
    pos, chunks = 8, []
    while pos < len(png):
        length, kind = struct.unpack(">I4s", png[pos:pos + 8])
        chunks.append((kind, png[pos + 8:pos + 8 + length]))
        pos += 12 + length
    ihdr = chunks[0][1]
    width, height = struct.unpack(">II", ihdr[:8])
    raw = bytearray(zlib.decompress(b"".join(c for k, c in chunks if k == b"IDAT")))
    stride = width * 4 + 1
    for row in range(height):
        s = row * stride + 1
        line = raw[s:s + width * 4]
        line[0::4], line[2::4] = line[2::4], line[0::4]
        raw[s:s + width * 4] = line
    comp = zlib.compressobj(9, zlib.DEFLATED, -15)
    body = comp.compress(bytes(raw)) + comp.flush()
    ch = library._chunk
    return b"\x89PNG\r\n\x1a\n" + ch(b"CgBI", b"\x50\x00\x20\x06") + ch(b"IHDR", ihdr) + ch(b"IDAT", body) + ch(b"IEND", b"")


def _ipa(path: Path, bundle="com.example.demo", name="Demo", version="1.0", icon: bytes | None = None) -> Path:
    info = {"CFBundleIdentifier": bundle, "CFBundleDisplayName": name, "CFBundleShortVersionString": version,
            "CFBundleIcons": {"CFBundlePrimaryIcon": {"CFBundleIconFiles": ["AppIcon60x60"]}}}
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("Payload/Demo.app/Info.plist", plistlib.dumps(info, fmt=plistlib.FMT_BINARY))
        z.writestr("Payload/Demo.app/Demo", b"\0" * 64)
        if icon:
            z.writestr("Payload/Demo.app/AppIcon60x60@2x.png", icon)
    return path


def test_downloadal_holds_no_apps_of_its_own():
    lib = library.Library(watch=Path(tempfile.mkdtemp()))
    assert lib.apps() == []
    assert not (ROOT / "dl" / "catalog.py").exists() and not (ROOT / "static" / "apps").exists()


def test_reads_an_ipa_and_its_crushed_icon():
    from PIL import Image
    path = _ipa(Path(tempfile.mkdtemp()) / "Demo.ipa", icon=_crush(_png((200, 30, 40, 255))))
    meta = library.read_ipa(path)
    assert (meta["bundle_id"], meta["name"], meta["version"]) == ("com.example.demo", "Demo", "1.0")
    pixel = Image.open(io.BytesIO(meta["icon"])).convert("RGBA").getpixel((2, 2))
    assert pixel == (200, 30, 40, 255)          # BGRA put back in order


def test_a_file_that_is_not_an_iphone_app_is_refused():
    bad = Path(tempfile.mkdtemp()) / "fake.ipa"
    bad.write_bytes(b"not a zip")
    lib = library.Library(watch=bad.parent)
    try:
        lib.add(bad)
        raise AssertionError("accepted a file that is not an app")
    except ValueError:
        pass
    assert lib.apps() == []


def test_picks_up_an_ipa_once_it_finished_downloading():
    folder = Path(tempfile.mkdtemp())
    lib = library.Library(watch=folder)
    _ipa(folder / "Sihha-unsigned.ipa", bundle="com.example.sihha", name="Sihha", icon=_png())
    (folder / "notes.txt").write_text("x")
    t0 = time.time()
    assert lib.scan(t0) == []                       # first look: it may still be downloading
    assert lib.scan(t0 + 0.5) == []                 # not settled yet
    added = lib.scan(t0 + library.SETTLE_S + 1)
    assert [a["key"] for a in added] == ["com.example.sihha"]
    assert lib.ipa("com.example.sihha").exists() and lib.icon("com.example.sihha")
    assert lib.scan(t0 + 10) == []                  # read once
    (folder / "Sihha-unsigned.ipa").unlink()        # the download may be deleted: the library keeps its copy
    assert lib.ipa("com.example.sihha").exists()
    lib.remove("com.example.sihha")
    assert lib.apps() == [] and not lib.ipa("com.example.sihha").exists()


def test_a_newer_file_of_the_same_app_replaces_the_older():
    folder = Path(tempfile.mkdtemp())
    lib = library.Library(watch=folder)
    lib.add(_ipa(folder / "a.ipa", bundle="com.example.x", version="1.0"))
    lib.add(_ipa(folder / "b.ipa", bundle="com.example.x", version="1.1"))
    assert [(a["key"], a["version"]) for a in lib.apps()] == [("com.example.x", "1.1")]


def test_apps_installed_by_downloadal_1_1_keep_being_renewed():
    library.OLD_CACHE.mkdir(parents=True, exist_ok=True)
    _ipa(library.OLD_CACHE / "gradal-abcdef123456.ipa", bundle="io.github.ibnkabed.gradal", name="Gradal")
    lib = library.Library(watch=Path(tempfile.mkdtemp()))
    records = [{"app": "gradal", "udid": "A", "bundle_id": "io.github.ibnkabed.gradal", "saved": True}]
    assert lib.migrate(records)
    assert records[0]["app"] == "io.github.ibnkabed.gradal" and lib.get("io.github.ibnkabed.gradal")


def test_install_needs_an_app_in_the_library():
    m = manager.Manager(library=library.Library(watch=Path(tempfile.mkdtemp())))
    assert m.install("com.nowhere", "A", "x@y.z", False) == "unknown-app"


def test_engine_answers():
    assert core.run_simple(["version"]).get("event") == "version"
    assert isinstance(core.devices(), list)


def test_renewals_are_due_every_five_days_by_default():
    m = manager.Manager()
    now = time.time()
    D = manager.DAY
    m.installed = [
        {"app": "sihha", "udid": "A", "apple_id": "x@y.z", "saved": True, "installed_at": now - 4 * D, "expires_at": now + 3 * D},
        {"app": "gradal", "udid": "A", "apple_id": "x@y.z", "saved": True, "installed_at": now - 5 * D, "expires_at": now + 2 * D},
        {"app": "revisal", "udid": "A", "apple_id": "x@y.z", "saved": False, "installed_at": now - 6 * D, "expires_at": now + D},
        {"app": "wifi-talk", "udid": "A", "apple_id": "x@y.z", "saved": True, "installed_at": now - 7 * D, "expires_at": now,
         "attention": "needs-sign-in"},
    ]
    assert m.renew_days() == 5
    assert [r["app"] for r in m.due(now)] == ["gradal"]
    assert m.attention()
    m.save_settings(renew_every_days=3)
    assert [r["app"] for r in m.due(now)] == ["gradal", "sihha"]
    m.save_settings(auto_renew=False)
    assert m.due(now) == []


def test_renew_interval_stays_within_one_to_six_days():
    m = manager.Manager()
    for bad in (0, 7, 30, "x", None):
        m.save_settings(renew_every_days=bad)
        assert m.renew_days() == manager.RENEW_EVERY_DAYS
    m.save_settings(renew_every_days="6")
    assert m.renew_days() == 6


def test_settings_api_sets_renewals():
    from fastapi.testclient import TestClient

    client = TestClient(server.build_app(manager.Manager(), secret="r"))
    state = client.post("/api/settings", headers={"x-dl": "r"}, json={"auto_renew": False, "renew_every_days": 4}).json()
    assert state["settings"]["auto_renew"] is False and state["settings"]["renew_every_days"] == 4


def test_api_needs_the_window_secret():
    from fastapi.testclient import TestClient

    client = TestClient(server.build_app(manager.Manager(), secret="s3"))
    assert client.get("/api/state").status_code == 403
    state = client.get("/api/state", headers={"x-dl": "s3"}).json()
    assert state["limit"] == 3 and isinstance(state["apps"], list) and "watch" in state
    page = client.get("/").text
    assert 'content="s3"' in page and "{{" not in page
    bad = client.post("/api/install", headers={"x-dl": "s3"}, json={"app": "sihha", "udid": "A", "apple_id": "nope"})
    assert bad.status_code == 400 and bad.json()["error"] == "apple-id"


def test_answers_only_pass_known_fields():
    sent = []

    class FakeManager(manager.Manager):
        def answer(self, payload):
            sent.append(payload)

    from fastapi.testclient import TestClient

    client = TestClient(server.build_app(FakeManager(), secret="k"))
    client.post("/api/answer", headers={"x-dl": "k"}, json={"code": "123456", "evil": "x"})
    assert sent == [{"code": "123456"}]


def test_settings_never_hold_a_password():
    m = manager.Manager()
    m.save_settings(apple_id="a@b.c", remember=True, password="secret")
    saved = json.loads(manager.SETTINGS.read_text(encoding="utf-8"))
    assert "password" not in saved and saved["apple_id"] == "a@b.c"


def test_a_non_latin_iphone_name_is_read_back():
    name = "هاتفي الجديد"   # ف/ل bytes include 0x81, which cp1252 leaves undefined
    garbled = "".join(chr(b) if b in (0x81, 0x8D, 0x8F, 0x90, 0x9D) else bytes([b]).decode("cp1252")
                      for b in name.encode("utf-8"))
    assert core.fix_text(garbled) == name
    assert core.fix_text("My iPhone") == "My iPhone"
    assert core.fix_text("café") == "café"
    assert core.fix_text(None) is None


def test_a_renewal_error_is_classified():
    assert manager.classify("no saved sign-in: sign in again") == "needs-sign-in"
    assert manager.classify("no password") == "needs-sign-in"
    assert manager.classify("needs-sign-in") == "needs-sign-in"
    assert manager.classify("the iPhone is not connected") is None
    assert manager.classify("install failed") == "install failed"


def test_an_app_about_to_stop_turns_the_tray_red():
    m = manager.Manager()
    now = time.time()
    m.settings["auto_renew"] = True
    m.installed = [{"app": "sihha", "udid": "A", "apple_id": "x@y.z", "saved": True,
                    "installed_at": now - 6.8 * manager.DAY, "expires_at": now + 3600}]
    assert m.attention()
    m.installed[0]["expires_at"] = now + 2 * manager.DAY
    assert not m.attention()
    m.installed[0].update(expires_at=now + 3600, saved=False)
    assert not m.attention()
