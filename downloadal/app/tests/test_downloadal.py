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

from dl import core, lang, library, manager, notify, paths, reconnect, server  # noqa: E402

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
    m.settings.update(autostart=True, renew_every_days=5, auto_renew=True)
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
    assert manager.classify(refusal(-20970)) == manager.classify(refusal(-22406)) == "needs-sign-in"
    assert manager.classify(NETWORK) == NETWORK                    # a network fault is tried again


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


def refusal(code):
    """The engine's text for a sign-in Apple refused."""
    return (f"Apple Account sign-in failed: \n ● Failed to log in to Apple ID\n ● GrandSlam error during initial login request\n"
            f" ● Auth error {code}: Your account information was entered incorrectly.\n")


NETWORK = "Apple Account sign-in failed: Failed to fetch URL Bag"


# ---------- renewal rounds, with an engine and an iPhone that are not real ----------
class FakeJob:
    """dlcore's place: `answers` says how each app ends, the last answer repeating."""
    answers: dict = {}
    log: list = []

    def __init__(self, app_key, udid, apple_id, ipa, service, remember, saved, on_end=None):
        self.app_key, self.udid, self.apple_id, self.running = app_key, udid, apple_id, False
        FakeJob.log.append((app_key, udid, saved))
        plan = FakeJob.answers.get(app_key, [None])
        error = plan.pop(0) if len(plan) > 1 else plan[0]
        self.state = {"app": app_key, "error": error, "started": time.time(), "step": "installing",
                      "done": None if error else {"bundle_id": app_key + ".TEAM"}}
        import threading
        self.ended = threading.Event()
        self.ended.set()

    def snapshot(self):
        return dict(self.state)

    def cancel(self):
        pass


def _manager(monkeypatch, apps=("a", "b", "c"), phones=("P",), **settings):
    monkeypatch.setattr(manager, "SETTINGS", Path(tempfile.mkdtemp()) / "settings.json")
    monkeypatch.setattr(manager, "INSTALLED", Path(tempfile.mkdtemp()) / "installed.json")
    folder = Path(tempfile.mkdtemp())
    monkeypatch.setattr(library, "LIBRARY", folder / "library")
    monkeypatch.setattr(library, "INDEX", folder / "library" / "library.json")
    FakeJob.answers, FakeJob.log = {}, []
    monkeypatch.setattr(core, "Job", FakeJob)
    monkeypatch.setattr(core, "run_simple", lambda *a, **k: {})
    monkeypatch.setattr(core, "devices", lambda: [{"udid": p, "name": "iPhone"} for p in phones])
    monkeypatch.setattr(reconnect, "restart_service", lambda *a, **k: False)
    monkeypatch.setattr(manager, "SHORT_GAP_S", 0)
    monkeypatch.setattr(manager, "LOOK_GAP_S", 0)
    m = manager.Manager(library=library.Library(watch=folder / "downloads"))
    m.settings.update(autostart=True, auto_renew=True, renew_every_days=5, **settings)
    for name in apps:
        m.library.add(_ipa(folder / f"{name}.ipa", bundle=name, name=name.upper()))
    m.told = []
    m.tell = m.told.append
    return m


def _wait(m):
    end = time.time() + 10
    while m.busy():
        assert time.time() < end, "the worker did not end"
        time.sleep(0.01)


def _rec(app, days_ago, udid="P", apple_id="x@y.z", **more):
    at = time.time() - days_ago * manager.DAY
    return {"app": app, "udid": udid, "apple_id": apple_id, "saved": True, "installed_at": at,
            "expires_at": at + manager.VALID_S, "attention": None, **more}


def test_one_failing_app_does_not_keep_the_others_from_being_renewed(monkeypatch):
    m = _manager(monkeypatch)
    m.installed = [_rec("a", 6), _rec("b", 5.5), _rec("c", 1)]
    FakeJob.answers = {"a": ["install failed: no"]}
    assert m.renew_now() == 2
    _wait(m)
    assert [j[0] for j in FakeJob.log] == ["a", "b"] and all(j[2] for j in FakeJob.log)
    left = {r["app"]: r for r in m.installed}
    assert left["a"]["attention"] == "install failed: no" and time.time() - left["b"]["installed_at"] < 60
    assert m.told[0]["done"] == ["B"] and m.told[0]["failed"] == ["A"]
    assert m.due() == [] and [r["app"] for r in m.due(pause=False)] == ["a"]      # again in an hour, not at once
    assert m.status()[:2] == ("red", "failed") and not m.finished()


def test_renew_now_takes_every_app_whatever_its_age(monkeypatch):
    m = _manager(monkeypatch)
    m.installed = [_rec("a", 1), _rec("b", 0.1), _rec("c", 1, saved=False, apple_id="other@y.z")]
    assert m.renew_now() == 0 and m.renew_now(force=True) == 2
    _wait(m)
    assert sorted(j[0] for j in FakeJob.log) == ["a", "b"]
    assert m.status()[0] == "green" and m.told[0]["next"] > time.time() + 4 * manager.DAY


def test_a_new_sign_in_stops_that_account_only_and_heals_all_its_apps(monkeypatch):
    m = _manager(monkeypatch)
    m.installed = [_rec("a", 6), _rec("b", 5.8), _rec("c", 5.5, apple_id="other@y.z")]
    FakeJob.answers = {"a": ["needs-sign-in"]}
    m.renew_now()
    _wait(m)
    assert [j[0] for j in FakeJob.log] == ["a", "c"]               # b would send another code: not tried
    assert m.told[0]["signin"] == ["A", "B"] and m.status()[1] == "sign-in"
    FakeJob.answers = {"a": [None]}
    assert m.install("a", "P", "X@y.z", True) is None
    _wait(m)
    assert not any(r["attention"] for r in m.installed)


def test_an_install_uses_the_saved_password_then_asks(monkeypatch):
    m = _manager(monkeypatch)
    m.install("a", "P", "x@y.z", True)
    _wait(m)
    m.install("a", "P", "x@y.z", True)
    _wait(m)
    FakeJob.answers = {"a": [refusal(-22406), None]}
    m.install("a", "P", "x@y.z", True)
    _wait(m)
    assert [j[2] for j in FakeJob.log] == [False, True, True, False]
    m.install("a", "P", "x@y.z", False)                            # «remember» is off: the password is asked
    _wait(m)
    assert FakeJob.log[-1][2] is False


def test_a_refused_renewal_is_sent_once_for_the_whole_account(monkeypatch):
    m = _manager(monkeypatch)
    m.installed = [_rec("a", 6), _rec("b", 5.8), _rec("c", 1)]
    FakeJob.answers = {k: [refusal(-20970)] for k in "abc"}
    m.renew_now()
    _wait(m)
    assert [j[0] for j in FakeJob.log] == ["a"] and m.told[0]["signin"] == ["A", "B"]
    assert {(r["attention"], r["refusal"]) for r in m.installed} == {("needs-sign-in", -20970)}   # c too, though not due
    assert m.status()[1] == "update" and m.due(pause=False) == [] and m.renew_now(force=True) == 0
    assert len(FakeJob.log) == 1
    for language in ("en", "ar"):
        assert "Downloadal" in notify.text(m.told[0], language)[1] and "GrandSlam" not in str(notify.text(m.told[0], language))
    assert m.told[-1]["refusal"] == -20970


def test_an_update_tries_again_what_the_engine_was_refused(monkeypatch):
    m = _manager(monkeypatch)
    m.installed = [_rec("a", 6, attention="needs-sign-in", refusal=-20970, refused_by="0"),
                   _rec("b", 6, attention="needs-sign-in", refusal=-22406, refused_by="0")]
    assert m._updated() and [r["app"] for r in m.due()] == ["a"]


def test_an_install_asks_for_the_password_only_when_it_can_help(monkeypatch):
    m = _manager(monkeypatch)
    for error, runs in ((refusal(-20970), [True]), (refusal(-20209), [True]), (NETWORK, [True]),
                        ("needs-sign-in", [True, False]), ("no saved sign-in: sign in again", [True, False]),
                        (refusal(-22406), [True, False])):
        m.installed = [_rec("a", 1), _rec("b", 1)]
        m.save_settings(saved_accounts=["x@y.z"], wrong_passwords=[])
        FakeJob.log, FakeJob.answers = [], {"a": [error]}
        assert m.install("a", "P", "x@y.z", True) is None
        _wait(m)
        assert [j[2] for j in FakeJob.log] == runs, error
        assert [r["attention"] for r in m.installed] == [None if error == NETWORK else "needs-sign-in"] * 2
    FakeJob.log = []
    m.install("a", "P", "x@y.z", True)                             # the saved password is known to be wrong: not sent again
    _wait(m)
    assert [j[2] for j in FakeJob.log] == [False]
    FakeJob.answers = {}
    m.install("a", "P", "X@y.z", True)
    _wait(m)
    assert m.password_saved("x@y.z") and not any(r["attention"] for r in m.installed) and m.settings["wrong_passwords"] == []


def test_a_mistyped_password_leaves_the_saved_one_alone(monkeypatch):
    m = _manager(monkeypatch)
    m.installed = [_rec("a", 1)]
    m.save_settings(saved_accounts=["x@y.z"])
    FakeJob.answers = {"a": [refusal(-22406)]}
    m.install("a", "P", "x@y.z", False)
    _wait(m)
    assert m.password_saved("x@y.z") and not m.installed[0]["attention"]


def test_the_page_hides_the_engines_words_about_a_sign_in():
    page = (paths.STATIC / "index.html").read_text(encoding="utf-8")
    assert "Auth error (-?" in page and "esc(ask.error)" not in page


def test_an_iphone_out_of_reach_is_looked_for_and_waited_for(monkeypatch):
    m = _manager(monkeypatch, phones=())
    seen, tries = [], []

    def restart():
        tries.append(1)
        return True
    monkeypatch.setattr(reconnect, "restart_service", restart)
    monkeypatch.setattr(core, "devices", lambda: seen.append(1) or [])
    m.installed = [_rec("a", 6)]
    m.renew_now()
    _wait(m)
    assert tries == [1] and len(seen) == 1 + manager.LOOKS and FakeJob.log == []
    assert m.status()[:2] == ("orange", "waiting") and m.told == []     # by itself: no notification
    m.renew_now()
    _wait(m)
    assert tries == [1]                                             # Apple's service is not restarted every round
    monkeypatch.setattr(core, "devices", lambda: [{"udid": "P"}])
    m.renew_now()
    _wait(m)
    assert m.told[0]["done"] == ["A"] and not m.waiting


def test_an_install_says_when_the_iphone_is_not_found(monkeypatch):
    m = _manager(monkeypatch, phones=())
    assert m.install("a", "P", "x@y.z", True) is None
    _wait(m)
    assert m.phase["error"] == manager.NOT_CONNECTED and FakeJob.log == []


def test_a_fourth_app_is_refused_before_it_starts(monkeypatch):
    m = _manager(monkeypatch, apps=("a", "b", "c", "d"))
    m.installed = [_rec("a", 1), _rec("b", 1), _rec("c", 1), _rec("d", 1, udid="Q")]
    assert m.install("d", "P", "x@y.z", True) == "full" and FakeJob.log == []
    assert m.install("a", "P", "x@y.z", True) is None              # one that is there already may be reinstalled
    _wait(m)
    assert m.install("d", "P", "x@y.z", True, paid=True) is None   # a paid account has no such limit
    _wait(m)
    assert m.settings["paid_account"] and len([r for r in m.installed if r["udid"] == "P"]) == 4


def test_the_window_knows_a_later_version_than_the_iphones(monkeypatch):
    m = _manager(monkeypatch, apps=("a",))
    m.install("a", "P", "x@y.z", True)
    _wait(m)
    assert m.state()["installed"][0]["version"] == "1.0" and not m.state()["installed"][0]["update"]
    folder = Path(tempfile.mkdtemp())
    m.library.add(_ipa(folder / "a2.ipa", bundle="a", version="1.10"))
    assert m.state()["installed"][0]["update"]
    m.library.add(_ipa(folder / "a0.ipa", bundle="a", version="0.9"))       # an older one chosen by hand is no update
    assert not m.state()["installed"][0]["update"]


def test_records_of_an_earlier_version_learn_what_is_installed(monkeypatch):
    m = _manager(monkeypatch, apps=("a", "b"))
    old, late = _rec("a", -0.01), _rec("b", 2)                     # b's file came after its install
    manager._write(manager.INSTALLED, [old, late])
    again = manager.Manager(library=m.library)
    a, b = again.installed
    assert a["version"] == "1.0" and a["sha256"] and not again.update_for(a)
    assert "sha256" not in b and again.update_for(b)
    assert again.password_saved("X@Y.Z")


def test_stopping_an_app_keeps_its_file(monkeypatch):
    m = _manager(monkeypatch, apps=("a",))
    m.installed = [_rec("a", 1)]
    m.forget_app("a", "P")
    assert m.installed == [] and m.library.ipa("a").exists()
    m.remove_app("a")
    assert m.library.apps() == [] and not library.LIBRARY.joinpath("a.ipa").exists()


def test_the_daily_task_renews_what_is_due_before_its_next_run(monkeypatch):
    m = _manager(monkeypatch)
    m.settings.update(autostart=False, renew_every_days=6)
    m.installed = [_rec("a", 5.1), _rec("b", 4.9)]
    assert [r["app"] for r in m.due()] == ["a"]
    m.installed = [_rec("b", 1)]
    nxt = m.next_renewal()
    assert time.localtime(nxt).tm_hour == manager.TASK_HOUR and nxt - m.installed[0]["installed_at"] <= 6 * manager.DAY + 3700
    assert not m.finished()
    m.rounds = 1
    assert m.finished()


def test_a_first_start_does_not_stay_and_an_earlier_one_still_does(monkeypatch):
    monkeypatch.setattr(manager, "SETTINGS", Path(tempfile.mkdtemp()) / "settings.json")
    assert manager.Manager().settings["autostart"] is False
    manager._write(manager.SETTINGS, {"apple_id": "a@b.c"})
    assert manager.Manager().settings["autostart"] is True


# ---------- the library ----------
def _settled(lib, t0=None):
    t0 = t0 or time.time()
    lib.scan(t0)
    return lib.scan(t0 + library.SETTLE_S + 1)


def test_an_older_file_is_not_taken_by_itself():
    folder = Path(tempfile.mkdtemp())
    lib = library.Library(watch=folder)
    _ipa(folder / "x10.ipa", bundle="com.example.old", version="1.10")
    assert len(_settled(lib)) == 1
    _ipa(folder / "x9.ipa", bundle="com.example.old", version="1.9")
    assert _settled(lib) == [] and lib.skipped["version"] == "1.9"
    assert lib.get("com.example.old")["version"] == "1.10"
    lib.add(folder / "x9.ipa")                                      # by hand it is the user's choice
    assert lib.get("com.example.old")["version"] == "1.9" and lib.skipped is None
    assert _settled(lib) == []                                      # and the later file does not undo it
    assert library.version_key("1.2") == library.version_key("1.2.0")


def test_an_app_added_by_hand_follows_its_folder():
    folder, watch = Path(tempfile.mkdtemp()), Path(tempfile.mkdtemp())
    lib = library.Library(watch=watch)
    lib.add(_ipa(folder / "one.ipa", bundle="com.example.follow", version="1.0"))
    assert lib.get("com.example.follow")["folder"] == str(folder)
    _ipa(folder / "two.ipa", bundle="com.example.follow", version="1.1")
    _ipa(folder / "stranger.ipa", bundle="com.example.stranger")
    added = _settled(lib)
    assert [(a["key"], a["version"], a["origin"]) for a in added] == [("com.example.follow", "1.1", "folder")]
    assert lib.get("com.example.follow")["folder"] == str(folder) and lib.get("com.example.stranger") is None


def test_a_damaged_file_is_refused():
    folder = Path(tempfile.mkdtemp())
    lib = library.Library(watch=folder)
    path = _ipa(folder / "d.ipa", bundle="com.example.damaged")
    (folder / "d.ipa.sha256").write_text("0" * 64 + "  d.ipa")
    try:
        lib.add(path)
        raise AssertionError("accepted a damaged file")
    except ValueError as error:
        assert str(error) == "checksum"
    (folder / "d.ipa.sha256").write_text(library.sha256_of(path).upper() + "  d.ipa")
    assert lib.add(path)["sha256"] == library.sha256_of(path)


# ---------- notifications, icon, daily task ----------
def test_the_notification_says_what_happened():
    now = time.time()
    report = {"done": ["Sihha"], "failed": [], "waiting": [], "signin": [], "asked": False, "next": now}
    title, body = notify.text(report, "en")
    assert title == "Your iPhone apps were renewed" and "Renewed: Sihha" in body and "Next renewal: " in body
    assert notify.text({**report, "done": [], "signin": ["Sihha"]}, "en")[0] == "Apple asks you to sign in again"
    assert notify.text({**report, "done": [], "waiting": ["Sihha"]}, "ar")[0] == "لم يُعثر على الآيفون"
    assert "&lt;b&gt;" in notify.toast_xml("<b>", "x", "C:/i.png")
    assert lang.when(0, "ar")


def test_the_tray_icon_takes_the_colour_of_the_state():
    if sys.platform != "win32":
        return
    from dl import tray
    for colour, rgb in tray.COLOURS.items():
        image = tray.tray_image(colour)
        assert image.getpixel((0, 0))[3] == 0 and {p[:3] for p in image.getdata() if p[3] > 200} == {rgb}
    assert len(tray.tip("failed", ["A long app name"] * 20, "en")) <= 120


def test_the_daily_task_is_well_formed():
    if sys.platform != "win32":
        return
    from datetime import datetime
    from xml.etree import ElementTree

    from dl import background
    text = background.task_xml(r"C:\Apps & more\Downloadal.exe", r"PC\me", datetime(2026, 1, 2))
    root = ElementTree.fromstring(text.split("?>", 1)[1])
    values = {e.tag.split("}")[1]: e.text for e in root.iter()}
    assert values["Command"] == r"C:\Apps & more\Downloadal.exe" and values["Arguments"] == "--renew-due"
    assert values["StartBoundary"] == "2026-01-02T14:00:00" and values["StartWhenAvailable"] == "true"


def test_apples_service_is_left_alone_while_its_app_is_open(monkeypatch):
    ended = []
    monkeypatch.setattr(reconnect.sys, "platform", "win32")
    monkeypatch.setattr(reconnect, "installed", lambda: True)
    monkeypatch.setattr(reconnect, "_end", lambda *a, **k: ended.append(a))
    monkeypatch.setattr(reconnect, "running", lambda: {"applemobiledeviceprocess.exe", "appledevices.exe"})
    assert reconnect.restart_service(sleep=lambda s: None) is False and ended == []
    monkeypatch.setattr(reconnect, "running", lambda: set())
    monkeypatch.setattr(reconnect, "installed", lambda: False)
    assert reconnect.restart_service(sleep=lambda s: None) is False


def test_a_copy_with_nothing_left_closes_only_when_hidden_and_not_resident(monkeypatch):
    if sys.platform != "win32":
        return
    import main
    m = _manager(monkeypatch)
    window = type("W", (), {"visible": False})()
    m.settings["autostart"], m.rounds = False, 1
    now = time.time()
    assert main.may_close(m, window, {"seen": float("-inf")}, now)
    assert not main.may_close(m, window, {"seen": now - 60}, now)
    window.visible = True
    assert not main.may_close(m, window, {"seen": float("-inf")}, now)
    window.visible, m.settings["autostart"] = False, True
    assert not main.may_close(m, window, {"seen": float("-inf")}, now)


def test_the_page_can_ask_for_its_height(monkeypatch):
    from fastapi.testclient import TestClient
    asked = []
    window = type("W", (), {"fit": lambda self, height: asked.append(height)})()
    client = TestClient(server.build_app(_manager(monkeypatch), window=window, secret="s"))
    client.post("/api/window/height", json={"height": 512}, headers={"x-dl": "s"})
    client.post("/api/window/height", json={"height": "x"}, headers={"x-dl": "s"})
    assert asked == [512]


def test_support_opens_the_page_in_the_browser(monkeypatch):
    from fastapi.testclient import TestClient

    opened = []
    monkeypatch.setattr(server.webbrowser, "open", opened.append)
    client = TestClient(server.build_app(manager.Manager(), secret="k"))
    assert client.post("/api/support", json={}).status_code == 403 and not opened
    assert client.post("/api/support", headers={"x-dl": "k"}, json={}).status_code == 200
    assert opened and opened[0].startswith(f"https://ibnkabed-support.pages.dev/?app=downloadal&v={server.VERSION}&os=")
