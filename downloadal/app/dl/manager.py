"""What Downloadal does: installs the apps the user brought, remembers them, and renews them before Apple's 7 days end.

Downloadal holds no apps of its own: the library (library.py) is the IPA files the user downloaded, picked up from
the Downloads folder by itself or added by hand.

An app installed with a free Apple Account stops opening 7 days after it was signed. Downloadal renews each
app it installed every `renew_every_days` days (a setting, 5 by default, 1 to 6; owner 2026-12-17), whenever the
iPhone can be reached (on the same Wi-Fi once Wi-Fi sync was switched on at the first install, or by cable).
The setting `auto_renew` turns this off; an app is then renewed only by installing it again. Renewing uses the password kept in
Windows Credential Manager ("remember"); if Apple asks for a two-factor code again, the app is marked and the
user signs in from the window.
"""
from __future__ import annotations

import json
import logging
import threading
import time

from . import core
from .library import Library
from .paths import DATA, SERVICE

log = logging.getLogger("dl.manager")

DAY = 86_400
VALID_S = 7 * DAY
RENEW_EVERY_DAYS = 5     # default for the setting renew_every_days
RENEW_DAYS_RANGE = range(1, 7)   # renewing on day 7 or later would be too late: the app stops at 7
CHECK_EVERY_S = 20 * 60
WATCH_EVERY_S = 2
SETTINGS = DATA / "settings.json"
INSTALLED = DATA / "installed.json"
SETTING_KEYS = ("apple_id", "remember", "autostart", "auto_renew", "renew_every_days")
APPLE_LIMIT = 3          # apps a free Apple Account may keep on one iPhone at a time
WARN_LEFT_S = 12 * 3600  # an app that is about to stop (or stopped) without being renewed turns the tray red


def classify(error) -> str | None:
    """A failed renewal's error as what the user sees: a new sign-in, or None for a passing failure (the iPhone out
    of reach) that is simply tried again, or the error itself."""
    text = str(error or "")
    if text in ("needs-sign-in", "no password") or text.startswith("no saved sign-in"):
        return "needs-sign-in"
    if "not connected" in text:
        return None
    return text or "failed"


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
        self.settings: dict = {"apple_id": "", "remember": True, "autostart": True, "auto_renew": True,
                               "renew_every_days": RENEW_EVERY_DAYS, **_read(SETTINGS, {})}
        self.installed: list[dict] = _read(INSTALLED, [])
        self.library = library or Library()
        if self.library.migrate(self.installed):
            _write(INSTALLED, self.installed)
        self.on_added = []                    # called with the apps just picked up from Downloads
        self.job: core.Job | None = None
        self.phase: dict | None = None        # kept for the page; installs start at once (the IPA is local)
        self.devices: list[dict] = []
        self.listeners = listeners or []
        self._lock = threading.RLock()
        self._stop = threading.Event()

    # ---------- state for the page ----------
    def attention(self) -> bool:
        """An app needs the user: a renewal stopped, or it ends within 12 hours (or ended) though it is renewed."""
        soon = time.time() + WARN_LEFT_S
        return any(r.get("attention") or (r.get("saved") and self.settings.get("auto_renew", True)
                                          and r.get("expires_at", soon + 1) <= soon) for r in self.installed)

    def state(self) -> dict:
        with self._lock:
            now = time.time()
            installed = [{**r, "left_s": max(0, r.get("expires_at", 0) - now)} for r in self.installed]
            return {"settings": {k: self.settings.get(k) for k in SETTING_KEYS} | {"renew_every_days": self.renew_days()},
                    "apps": self.library.apps(), "watch": str(self.library.watch), "installed": installed, "devices": self.devices,
                    "job": self.job.snapshot() if self.job else None, "phase": self.phase,
                    "limit": APPLE_LIMIT, "busy": self.busy()}

    def busy(self) -> bool:
        return bool(self.phase) or bool(self.job and self.job.running)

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

    def sign_out(self) -> None:
        apple_id = self.settings.get("apple_id")
        if apple_id:
            core.run_simple(["forget", "--apple-id", apple_id, "--service", SERVICE])
        with self._lock:
            for r in self.installed:
                r["saved"] = False
            _write(INSTALLED, self.installed)
            self.save_settings(apple_id="")

    def forget_app(self, app_key: str, udid: str) -> None:
        with self._lock:
            self.installed = [r for r in self.installed if not (r["app"] == app_key and r["udid"] == udid)]
            _write(INSTALLED, self.installed)

    # ---------- the library ----------
    def add_file(self, path) -> tuple[dict | None, str | None]:
        from pathlib import Path
        try:
            return self.library.add(Path(path)), None
        except (ValueError, OSError) as error:
            return None, str(error)

    def remove_app(self, app_key: str) -> None:
        """Takes the app out of Downloadal: it is no longer renewed (it keeps working on the iPhone until it expires)."""
        with self._lock:
            if self.job and self.job.running and self.job.app_key == app_key:
                return
            self.installed = [r for r in self.installed if r["app"] != app_key]
            _write(INSTALLED, self.installed)
            self.library.remove(app_key)

    def watch_once(self) -> list[dict]:
        added = self.library.scan()
        if added:
            for listener in self.on_added:
                try:
                    listener(added)
                except Exception:  # noqa: BLE001
                    log.exception("on_added")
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

    # ---------- install / renew ----------
    def install(self, app_key: str, udid: str, apple_id: str, remember: bool, renewal: bool = False) -> str | None:
        """Starts an install; returns an error code, or None when it started."""
        app = self.library.get(app_key)
        ipa = self.library.ipa(app_key)
        if app is None or not ipa.exists():
            if renewal:
                self._mark(app_key, udid, "missing-ipa")
            return "unknown-app"
        with self._lock:
            if self.busy():
                return "busy"
            if not renewal:
                self.save_settings(apple_id=apple_id, remember=remember)
            self.job = core.Job(app_key, udid, apple_id, ipa, SERVICE, remember=remember, saved=renewal,
                                on_end=lambda job: self._ended(job, app, remember, renewal))
        self._notify()
        return None

    def _mark(self, app_key, udid, attention) -> None:
        with self._lock:
            for r in self.installed:
                if r["app"] == app_key and r["udid"] == udid:
                    r["attention"] = attention
                    r["last_try"] = time.time()
            _write(INSTALLED, self.installed)

    def _ended(self, job: core.Job, app: dict, remember: bool, renewal: bool) -> None:
        snap = job.snapshot()
        if snap.get("done"):
            name = next((d.get("name") for d in self.devices if d.get("udid") == job.udid), None)
            now = time.time()
            with self._lock:
                self.installed = [r for r in self.installed if not (r["app"] == app["key"] and r["udid"] == job.udid)]
                self.installed.append({"app": app["key"], "udid": job.udid, "device": name, "apple_id": job.apple_id,
                                       "bundle_id": snap["done"].get("bundle_id"), "installed_at": now,
                                       "expires_at": now + VALID_S, "saved": bool(remember or renewal),
                                       "attention": None})
                _write(INSTALLED, self.installed)
            if not renewal:
                # Wi-Fi sync lets later renewals reach the iPhone without the cable.
                threading.Thread(target=core.run_simple, args=(["wifi", "--udid", job.udid],), daemon=True).start()
            if renewal:
                threading.Timer(10, self.renew_now).start()     # the next app that is due, if any
        elif renewal:
            self._mark(app["key"], job.udid, classify(snap.get("error")))
        self._notify()

    def answer(self, payload: dict) -> None:
        if self.job and self.job.running:
            self.job.answer(payload)

    def cancel(self) -> None:
        if self.job:
            self.job.cancel()

    # ---------- renewals ----------
    def due(self, now: float | None = None) -> list[dict]:
        """Apps signed `renew_every_days` days ago or more (none while automatic renewal is off)."""
        now = now or time.time()
        with self._lock:
            if not self.settings.get("auto_renew", True):
                return []
            every = self.renew_days() * DAY
            return sorted((r for r in self.installed
                           if r.get("saved") and now - r.get("installed_at", r.get("expires_at", 0) - VALID_S) >= every
                           and r.get("attention") not in ("needs-sign-in", "missing-ipa")),
                          key=lambda r: r.get("expires_at", 0))

    def renew_now(self) -> int:
        """Starts the most urgent renewal whose iPhone can be reached; returns how many are due."""
        due = self.due()
        if not due or self.busy():
            return len(due)
        reachable = {d["udid"] for d in self.refresh_devices()}
        for record in due:
            if record["udid"] in reachable:
                self.install(record["app"], record["udid"], record["apple_id"], True, renewal=True)
                break
        return len(due)

    def run_renewals(self) -> None:
        while not self._stop.wait(5):
            try:
                self.renew_now()
            except Exception:  # noqa: BLE001
                log.exception("renewal round")
            self._notify()
            if self._stop.wait(CHECK_EVERY_S):
                return

    def stop(self) -> None:
        self._stop.set()
        self.cancel()
