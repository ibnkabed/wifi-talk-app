"""What Downloadal does: installs the apps the user brought, remembers them, and renews them before Apple's 7 days end.

Downloadal holds no apps of its own: the library (library.py) is the IPA files the user downloaded, picked up from
the Downloads folder by itself or added by hand.

An app installed with a free Apple Account stops opening 7 days after it was signed. Downloadal renews each
app it installed every `renew_every_days` days (a setting, 5 by default, 1 to 6), whenever the iPhone can be reached
(on the same Wi-Fi once Wi-Fi sync was switched on at the first install, or by cable). A renewal round goes over every
app that is due: one that fails never keeps the others from being renewed. The setting `auto_renew` turns this off.

Installing and renewing use the password kept in Windows Credential Manager or the macOS Keychain ("remember"). If
Apple wants a new sign-in, an install asks for the password in the window, while a renewal never does: it marks the
apps of that account and waits for the user, because each try would send a code to the user's devices. A sign-in that
Apple refuses is never sent again by itself: repeating it could lock the account.

`autostart` keeps Downloadal running and starts it with the computer. Without it a daily task of the system opens
Downloadal hidden (`--renew-due`), which renews what would be due before the next day's run and closes again.
"""
from __future__ import annotations

import json
import logging
import re
import threading
import time
from datetime import datetime, timedelta

from . import core, reconnect
from .library import Library, version_key
from .paths import DATA, SERVICE, VERSION

log = logging.getLogger("dl.manager")

DAY = 86_400
VALID_S = 7 * DAY
RENEW_EVERY_DAYS = 5     # default for the setting renew_every_days
RENEW_DAYS_RANGE = range(1, 7)   # renewing on day 7 or later would be too late: the app stops at 7
CHECK_EVERY_S = 20 * 60
WATCH_EVERY_S = 2
TASK_HOUR = 14           # when the daily task runs
RETRY_FAILED_S = 3600    # a renewal that failed on the iPhone or at Apple is tried again after this long
RECONNECT_EVERY_S = 12 * 3600    # a renewal round restarts Apple's device service at most this often
LOOKS, LOOK_GAP_S = 7, 15        # after that restart the iPhone is looked for this many times, this far apart
SHORT_LOOKS, SHORT_GAP_S = 3, 4  # and without a restart
SUCCESS_S = 5            # the tray icon stays green this long after a renewal
SETTINGS = DATA / "settings.json"
INSTALLED = DATA / "installed.json"
SETTING_KEYS = ("apple_id", "remember", "autostart", "auto_renew", "renew_every_days", "paid_account", "saved_accounts",
                "wrong_passwords")
APPLE_LIMIT = 3          # apps a free Apple Account may keep on one iPhone at a time
WARN_LEFT_S = 12 * 3600  # an app that is about to stop (or stopped) without being renewed turns the tray red
NOT_CONNECTED = "the iPhone is not connected"


WRONG_PASSWORD = -22406   # Apple checked the password and refused it
OLD_ENGINE = -20970       # Apple refused the first request, which carries no password: the engine must follow a change


def auth_code(error) -> int | None:
    """Apple's own refusal of a sign-in (the engine's «Auth error <code>»), or None: a network fault has no code."""
    found = re.search(r"Auth error (-?\d+)", str(error or ""))
    return int(found.group(1)) if found else None


def asks_password(error) -> bool:
    """Whether typing the password can help: Apple wants a new sign-in, none is saved, or the saved one is wrong."""
    return classify(error) == "needs-sign-in" and auth_code(error) in (None, WRONG_PASSWORD)


def classify(error) -> str | None:
    """A failed renewal's error as what the user sees: a new sign-in (any refusal by Apple too), or None for a passing failure (the iPhone out
    of reach) that is simply tried again, or the error itself."""
    text = str(error or "")
    if text in ("needs-sign-in", "no password") or text.startswith("no saved sign-in") or auth_code(text) is not None:
        return "needs-sign-in"
    if "not connected" in text:
        return None
    return text or "failed"


def same_account(a, b) -> bool:
    return str(a or "").strip().lower() == str(b or "").strip().lower()


def _read(path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def _write(path, value) -> None:
    DATA.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


class Manager:
    def __init__(self, listeners=None, library: Library | None = None) -> None:
        # A first start leaves nothing running; an earlier version that kept Downloadal running still does.
        self.settings: dict = {"apple_id": "", "remember": True, "autostart": SETTINGS.exists(), "auto_renew": True,
                               "renew_every_days": RENEW_EVERY_DAYS, "paid_account": False, **_read(SETTINGS, {})}
        self.installed: list[dict] = _read(INSTALLED, [])
        self.settings.setdefault("saved_accounts", sorted({r["apple_id"] for r in self.installed
                                                           if r.get("saved") and r.get("apple_id")}))
        self.library = library or Library()
        if self.library.migrate(self.installed) | self._fill_versions() | self._updated():
            _write(INSTALLED, self.installed)
        self.on_added = []                    # called with the apps just picked up from Downloads
        self.job: core.Job | None = None
        self.phase: dict | None = None        # what the window shows while no engine job runs: looking for the iPhone
        self.devices: list[dict] = []
        self.listeners = listeners or []
        self.tell = None                      # tell(report): the notification at the end of a renewal round
        self.waiting: set[tuple[str, str]] = set()      # (app, udid) due, but the iPhone was not reached
        self.renewing = False
        self.searching = False
        self.success_until = 0.0
        self.rounds = 0                       # renewal rounds finished since the start
        self._reconnected_at = float("-inf")
        self._working = False
        self._again = False                   # «Renew now» was pressed during other work
        self._asked = False                   # the round that runs was asked for by the user
        self._lock = threading.RLock()
        self._stop = threading.Event()
        self._cancel = threading.Event()

    def _fill_versions(self) -> bool:
        """Records of an earlier version do not say which version is on the iPhone: it is the copy kept, unless that
        copy came after the install."""
        changed = False
        for r in self.installed:
            app = self.library.get(r.get("app") or "")
            if r.get("sha256") or not app or app.get("added_at", 0) > r.get("installed_at", 0):
                continue
            digest = self.library.digest(app["key"])
            if digest:
                r.update(version=app.get("version"), build=app.get("build", ""), sha256=digest)
                changed = True
        return changed

    def _updated(self) -> bool:
        """A sign-in Apple refused because of the engine is tried again once Downloadal was updated."""
        stuck = [r for r in self.installed if r.get("refusal") == OLD_ENGINE and r.get("refused_by") != VERSION]
        for r in stuck:
            r.update(attention=None, refusal=None)
        return bool(stuck)

    # ---------- state for the page ----------
    def _stopping(self, r: dict, now: float) -> bool:
        return bool(r.get("saved") and self.settings.get("auto_renew", True)
                    and r.get("expires_at", now + VALID_S) <= now + WARN_LEFT_S)

    def attention(self) -> bool:
        """An app needs the user: a renewal stopped, or it ends within 12 hours (or ended) though it is renewed."""
        now = time.time()
        with self._lock:
            return any(r.get("attention") or self._stopping(r, now) for r in self.installed)

    def status(self, now: float | None = None) -> tuple[str, str, list[str]]:
        """(colour, reason, app names) for the tray icon."""
        now = now or time.time()
        with self._lock:
            if self.busy():
                key = self.job.app_key if self.job and self.job.running else (self.phase or {}).get("app")
                return "blue", "working", [self.name(key)] if key else []
            signin = lambda r: r.get("attention") == "needs-sign-in"  # noqa: E731
            for reason, test in (("update", lambda r: signin(r) and r.get("refusal") == OLD_ENGINE),
                                 ("refused", lambda r: signin(r) and r.get("refusal") not in (None, WRONG_PASSWORD)),
                                 ("sign-in", signin),
                                 ("failed", lambda r: r.get("attention")),
                                 ("stopping", lambda r: self._stopping(r, now))):
                names = [self.name(r["app"]) for r in self.installed if test(r)]
                if names:
                    return "red", reason, names
            names = [self.name(r["app"]) for r in self.installed if (r["app"], r["udid"]) in self.waiting]
            if names:
                return "orange", "waiting", names
            return ("green", "renewed", []) if self.success_until > now else ("white", "", [])

    def name(self, app_key: str) -> str:
        return (self.library.get(app_key) or {}).get("name") or app_key

    def update_for(self, r: dict) -> bool:
        """The copy kept is a later one than the app on the iPhone (a rebuild of the same version counts)."""
        app = self.library.get(r["app"])
        if not app:
            return False
        if r.get("sha256") and (self.library.digest(r["app"]) == r["sha256"]
                                or version_key(app.get("version", "")) < version_key(r.get("version") or "")):
            return False
        return True

    def state(self) -> dict:
        with self._lock:
            now = time.time()
            installed = [{**r, "left_s": max(0, r.get("expires_at", 0) - now), "update": self.update_for(r),
                          "waiting": (r["app"], r["udid"]) in self.waiting} for r in self.installed]
            job = self.job.snapshot() if self.job else None
            return {"settings": {k: self.settings.get(k) for k in SETTING_KEYS} | {"renew_every_days": self.renew_days()},
                    "apps": self.library.apps(), "watch": str(self.library.watch), "installed": installed, "devices": self.devices,
                    "job": job and {**job, "renewal": getattr(self.job, "renewal", False)}, "phase": self.phase,
                    "limit": APPLE_LIMIT, "busy": self.busy(), "renewing": self.renewing, "searching": self.searching,
                    "next_renewal": self.next_renewal(now), "skipped": self.library.skipped}

    def busy(self) -> bool:
        return self._working or bool(self.job and self.job.running)

    def _notify(self) -> None:
        for listener in self.listeners:
            try:
                listener(self)
            except Exception:  # noqa: BLE001
                log.exception("listener")

    # ---------- settings ----------
    def save_settings(self, **changes) -> None:
        with self._lock:
            if "renew_every_days" in changes:
                try:
                    days = int(changes["renew_every_days"])
                except (TypeError, ValueError):
                    days = RENEW_EVERY_DAYS
                changes["renew_every_days"] = days if days in RENEW_DAYS_RANGE else RENEW_EVERY_DAYS
            self.settings.update({k: v for k, v in changes.items() if k in SETTING_KEYS})
            _write(SETTINGS, self.settings)

    def renew_days(self) -> int:
        days = self.settings.get("renew_every_days", RENEW_EVERY_DAYS)
        return days if isinstance(days, int) and days in RENEW_DAYS_RANGE else RENEW_EVERY_DAYS

    def password_saved(self, apple_id: str) -> bool:
        """A password is kept for this account, and Apple did not refuse it as wrong."""
        kept, wrong = (any(same_account(apple_id, a) for a in self.settings.get(key) or [])
                       for key in ("saved_accounts", "wrong_passwords"))
        return kept and not wrong

    def sign_out(self) -> None:
        for apple_id in {*(self.settings.get("saved_accounts") or []), self.settings.get("apple_id")} - {None, ""}:
            core.run_simple(["forget", "--apple-id", apple_id, "--service", SERVICE])
        with self._lock:
            for r in self.installed:
                r["saved"] = False
            _write(INSTALLED, self.installed)
            self.save_settings(apple_id="", saved_accounts=[], wrong_passwords=[], paid_account=False)

    def forget_app(self, app_key: str, udid: str) -> str | None:
        """The app is no longer counted on that iPhone nor renewed; its file stays, ready to be installed again."""
        with self._lock:
            if self.busy():
                return "busy"
            self.installed = [r for r in self.installed if not (r["app"] == app_key and r["udid"] == udid)]
            self.waiting.discard((app_key, udid))
            _write(INSTALLED, self.installed)
        self._notify()
        return None

    # ---------- the library ----------
    def add_file(self, path) -> tuple[dict | None, str | None]:
        from pathlib import Path
        try:
            return self.library.add(Path(path)), None
        except (ValueError, OSError) as error:
            return None, str(error)

    def remove_app(self, app_key: str) -> str | None:
        """Takes the app out of Downloadal: it is no longer renewed (it keeps working on the iPhone until it expires)."""
        with self._lock:
            if self.busy():
                return "busy"
            self.installed = [r for r in self.installed if r["app"] != app_key]
            self.waiting = {w for w in self.waiting if w[0] != app_key}
            _write(INSTALLED, self.installed)
            self.library.remove(app_key)
        self._notify()
        return None

    def watch_once(self) -> list[dict]:
        added = self.library.scan()
        fresh = [a for a in added if a.get("origin") == "downloads"]
        if fresh:                             # the window opens for a download, never for a later version in a folder
            for listener in self.on_added:
                try:
                    listener(fresh)
                except Exception:  # noqa: BLE001
                    log.exception("on_added")
        if added:
            self._notify()
        return added

    def run_watch(self) -> None:
        while not self._stop.wait(WATCH_EVERY_S):
            try:
                self.watch_once()
            except Exception:  # noqa: BLE001
                log.exception("watch")

    # ---------- devices ----------
    def refresh_devices(self) -> list[dict]:
        found = core.devices()
        with self._lock:
            self.devices = found
        return found

    def _seen(self, udids: set[str]) -> set[str]:
        """Which of these iPhones are reachable now; with none named, every iPhone that is."""
        found = {d["udid"] for d in self.refresh_devices()}
        return found & udids if udids else found

    def find(self, udids: set[str], asked: bool = True) -> set[str]:
        """The reachable iPhones among `udids`. When none is seen, Apple's device service is started again (when the
        user asked, or at most every few hours by itself) and they are looked for several times: the service needs
        about a minute to pick up an iPhone on Wi-Fi."""
        seen = self._seen(udids)
        if seen or self._cancel.is_set():
            return seen
        restarted = False
        # Another iPhone in sight means the service works: restarting it would only disturb that one.
        if not self.devices and (asked or time.monotonic() - self._reconnected_at >= RECONNECT_EVERY_S):
            self._reconnected_at = time.monotonic()
            restarted = reconnect.restart_service()
        if not restarted and not asked:
            return seen
        looks, gap = (LOOKS, LOOK_GAP_S) if restarted else (SHORT_LOOKS, SHORT_GAP_S)
        for _ in range(looks):
            if self._cancel.wait(gap):
                break
            seen = self._seen(udids)
            if seen:
                break
        return seen

    def search(self) -> str | None:
        """The window's «look for iPhones» when none is seen."""
        return self._begin(self._search, name="search")

    def find_and_wait(self) -> None:
        if self.search() is None:
            while self.busy() and not self._stop.wait(0.3):
                pass

    def _search(self) -> None:
        self.searching = True
        try:
            self.find(set())
        finally:
            self.searching = False

    # ---------- the one worker: an install or a renewal round ----------
    def _begin(self, target, *args, name: str) -> str | None:
        with self._lock:
            if self.busy() or self._stop.is_set():
                return "busy"
            self._working = True
            self._cancel.clear()

        def work():
            try:
                target(*args)
            except Exception:  # noqa: BLE001
                log.exception(name)
            finally:
                with self._lock:
                    self._working = False
                    again, self._again = self._again, False
                if again and not self._stop.is_set():
                    self.renew_now(force=True)
                self._notify()
        threading.Thread(target=work, name=name, daemon=True).start()
        self._notify()
        return None

    def _run(self, app_key: str, udid: str, apple_id: str, remember: bool, saved: bool, renewal: bool) -> str | None:
        """Signs and installs one app and waits for the end: None, or the error."""
        app = self.library.get(app_key)
        ipa = self.library.ipa(app_key)
        if app is None or not ipa.exists():
            return "missing-ipa"
        app["sha256"] = self.library.digest(app_key)
        with self._lock:
            self.job = core.Job(app_key, udid, apple_id, ipa, SERVICE, remember=remember, saved=saved)
            self.job.renewal = renewal
            self.phase = None
        if self._cancel.is_set():
            self.job.cancel()
        self._notify()
        self.job.ended.wait()
        snap = self.job.snapshot()
        if not snap.get("done"):
            log.warning("%s: %s", app_key, snap.get("error"))
            return str(snap.get("error") or "failed")
        self._record(app, udid, apple_id, snap["done"], bool(remember or saved))
        return None

    def _record(self, app: dict, udid: str, apple_id: str, done: dict, saved: bool) -> None:
        now = time.time()
        with self._lock:
            device = next((d.get("name") for d in self.devices if d.get("udid") == udid), None)
            self.installed = [r for r in self.installed if not (r["app"] == app["key"] and r["udid"] == udid)]
            self.installed.append({"app": app["key"], "udid": udid, "device": device, "apple_id": apple_id,
                                   "bundle_id": done.get("bundle_id"), "installed_at": now, "expires_at": now + VALID_S,
                                   "saved": saved, "attention": None, "version": app.get("version"),
                                   "build": app.get("build", ""), "sha256": app.get("sha256")})
            self.waiting.discard((app["key"], udid))
            if saved:
                for r in self.installed:          # the sign-in works again for every app of this account
                    if same_account(r.get("apple_id"), apple_id) and r.get("attention") == "needs-sign-in":
                        r.update(attention=None, refusal=None)
                if any(same_account(a, apple_id) for a in self.settings.get("wrong_passwords") or []):
                    self.save_settings(wrong_passwords=[a for a in self.settings["wrong_passwords"]
                                                        if not same_account(a, apple_id)])
                if not self.password_saved(apple_id):
                    self.save_settings(saved_accounts=[*(self.settings.get("saved_accounts") or []), apple_id])
            _write(INSTALLED, self.installed)

    def _refused(self, apple_id: str, error: str, saved: bool) -> None:
        """Apple did not take the sign-in: nothing of this account is renewed by itself until the user signs in again.
        A password mistyped in the window says nothing about the saved one."""
        code = auth_code(error)
        if classify(error) != "needs-sign-in" or not saved and code in (None, WRONG_PASSWORD):
            return
        with self._lock:
            kept = self.password_saved(apple_id)
            for r in self.installed:
                if same_account(r.get("apple_id"), apple_id) and (kept or r.get("saved")):
                    r.update(attention="needs-sign-in", refusal=code, refused_by=VERSION, last_try=time.time())
                    self.waiting.discard((r["app"], r["udid"]))
            _write(INSTALLED, self.installed)
            if saved and code == WRONG_PASSWORD:
                self.save_settings(wrong_passwords=[*(self.settings.get("wrong_passwords") or []), apple_id])

    # ---------- install ----------
    def full(self, app_key: str, udid: str) -> bool:
        """A free Apple Account keeps at most three apps on one iPhone; a paid one has no such limit."""
        others = {r["app"] for r in self.installed if r["udid"] == udid and r["app"] != app_key}
        return not self.settings.get("paid_account") and len(others) >= APPLE_LIMIT

    def install(self, app_key: str, udid: str, apple_id: str, remember: bool, paid: bool = False) -> str | None:
        """Starts an install from the window; returns an error code, or None when it started."""
        if self.library.get(app_key) is None or not self.library.ipa(app_key).exists():
            return "unknown-app"
        with self._lock:
            if self.busy():
                return "busy"
            if paid:
                self.save_settings(paid_account=True)
            if self.full(app_key, udid):
                return "full"
            self.save_settings(apple_id=apple_id, remember=remember)
            self.phase = {"app": app_key, "udid": udid, "step": "looking", "progress": 0, "started": time.time()}
            return self._begin(self._install, app_key, udid, apple_id, remember, name="install")

    def _install(self, app_key: str, udid: str, apple_id: str, remember: bool) -> None:
        if not self.find({udid}):
            self.phase = {**self.phase, "step": "failed",
                          "error": "aborted" if self._cancel.is_set() else NOT_CONNECTED}
            return
        saved = remember and self.password_saved(apple_id)
        error = self._run(app_key, udid, apple_id, remember, saved, renewal=False)
        self._refused(apple_id, error, saved)
        if saved and asks_password(error) and not self._cancel.is_set():
            # Apple wants a code, or the password changed: the window asks for it, once.
            error = self._run(app_key, udid, apple_id, remember, False, renewal=False)
            self._refused(apple_id, error, False)
        if error is None:
            # Wi-Fi sync lets later renewals reach the iPhone without the cable.
            threading.Thread(target=core.run_simple, args=(["wifi", "--udid", udid],), daemon=True).start()

    def answer(self, payload: dict) -> None:
        if self.job and self.job.running:
            self.job.answer(payload)

    def cancel(self) -> None:
        self._cancel.set()
        if self.job:
            self.job.cancel()

    # ---------- renewals ----------
    def due(self, now: float | None = None, pause: bool = True) -> list[dict]:
        """Apps signed `renew_every_days` days ago or more (none while automatic renewal is off). When only the daily
        task renews, also those that would become due before its next run. `pause` leaves out what failed just now."""
        now = now or time.time()
        with self._lock:
            if not self.settings.get("auto_renew", True):
                return []
            every = self.renew_days() * DAY - (0 if self.settings.get("autostart", True) else DAY)
            return sorted((r for r in self.installed
                           if r.get("saved") and now - r.get("installed_at", r.get("expires_at", 0) - VALID_S) >= every
                           and r.get("attention") not in ("needs-sign-in", "missing-ipa")
                           and not (pause and r.get("attention") and now - r.get("last_try", 0) < RETRY_FAILED_S)),
                          key=lambda r: r.get("expires_at", 0))

    def next_renewal(self, now: float | None = None) -> float | None:
        """When the next app is renewed, or None when none is."""
        now = now or time.time()
        if not self.settings.get("auto_renew", True):
            return None
        resident = self.settings.get("autostart", True)
        every = self.renew_days() * DAY - (0 if resident else DAY)
        times = [r.get("installed_at", 0) + every for r in self.installed
                 if r.get("saved") and r.get("attention") not in ("needs-sign-in", "missing-ipa")]
        if not times:
            return None
        first = max(now, min(times))
        if resident:
            return first
        run = datetime.fromtimestamp(first).replace(hour=TASK_HOUR, minute=0, second=0, microsecond=0)
        return (run if run.timestamp() >= first else run + timedelta(days=1)).timestamp()

    def renew_now(self, force: bool = False) -> int:
        """Starts a renewal round over the apps that are due, or with `force` («Renew now») over every app whose
        password is saved, however long it has left. Returns how many apps the round takes."""
        with self._lock:
            if force and self.busy() and not (self.renewing and self._asked):
                self._again = True            # after the install or the round of its own that runs now
            if force:
                records = sorted((r for r in self.installed if r.get("attention") != "needs-sign-in"
                                  and (r.get("saved") or self.password_saved(r.get("apple_id")))),
                                 key=lambda r: r.get("expires_at", 0))
            else:
                records = self.due()
            if not records:
                if force:
                    stuck = [r for r in self.installed if r.get("attention") == "needs-sign-in"]
                    self._report([], [], [], [self.name(r["app"]) for r in stuck], True,
                                 next((r["refusal"] for r in stuck if r.get("refusal")), None))
                return 0
            if self.busy():
                return len(records)
            self._begin(self._renew, [(r["app"], r["udid"]) for r in records], force, name="renewals")
            return len(records)

    def _renew(self, keys: list[tuple[str, str]], asked: bool) -> None:
        done, failed, waiting, signin, refusal = [], [], [], [], None
        self.renewing, self._asked = True, asked
        try:
            reachable: set[str] = set()
            for udid in dict.fromkeys(u for _, u in keys):
                reachable |= self.find({udid}, asked)
            blocked: list[str] = []
            for app_key, udid in keys:
                with self._lock:
                    r = next((r for r in self.installed if r["app"] == app_key and r["udid"] == udid), None)
                if r is None or self._cancel.is_set():
                    continue
                if any(same_account(r["apple_id"], b) for b in blocked):
                    signin.append(app_key)              # already marked with its account
                    continue
                error = NOT_CONNECTED if udid not in reachable else \
                    self._run(app_key, udid, r["apple_id"], True, True, renewal=True)
                if error is None:
                    done.append(app_key)
                    continue
                if error == "aborted":
                    break
                what = classify(error)
                if what is None:
                    waiting.append(app_key)
                    with self._lock:
                        self.waiting.add((app_key, udid))
                    continue
                if what == "needs-sign-in":
                    blocked.append(r["apple_id"])
                    signin.append(app_key)
                    refusal = refusal or auth_code(error)
                    self._refused(r["apple_id"], error, True)
                    continue
                if r.get("attention") != what or asked:
                    failed.append(app_key)              # the same failure an hour later is not told again
                self._mark(app_key, udid, what)
        finally:
            self.renewing = False
            self.rounds += 1
        if done and not (failed or waiting or signin):
            self.success_until = time.time() + SUCCESS_S
        if not self._stop.is_set():
            self._report(*([self.name(k) for k in names] for names in (done, failed, waiting, signin)), asked, refusal)

    def _report(self, done, failed, waiting, signin, asked: bool, refusal: int | None = None) -> None:
        """One notification per round. An iPhone out of reach is told only when the user asked for the round."""
        if not self.tell or not (done or failed or signin or asked):
            return
        try:
            self.tell({"done": done, "failed": failed, "waiting": waiting, "signin": signin, "asked": asked,
                       "refusal": refusal,
                       "next": self.next_renewal()})
        except Exception:  # noqa: BLE001
            log.exception("notification")

    def _mark(self, app_key, udid, attention) -> None:
        with self._lock:
            for r in self.installed:
                if r["app"] == app_key and r["udid"] == udid:
                    r["attention"] = attention
                    r["last_try"] = time.time()
            self.waiting.discard((app_key, udid))
            _write(INSTALLED, self.installed)

    def run_renewals(self) -> None:
        while not self._stop.wait(5):
            try:
                if not self.renew_now():
                    self.rounds += 1
            except Exception:  # noqa: BLE001
                log.exception("renewal round")
            self._notify()
            if self._stop.wait(CHECK_EVERY_S):
                return

    def finished(self) -> bool:
        """A copy the daily task opened has nothing left to do: a round ended, nothing waits and no app needs the user."""
        return self.rounds > 0 and not self.busy() and not self.due(pause=False) and not self.attention()

    def stop(self) -> None:
        self._stop.set()
        self.cancel()
