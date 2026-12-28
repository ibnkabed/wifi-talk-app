"""Runs the signing engine (dlcore.exe) and follows its JSON-lines conversation.

One job at a time: install (or renew) one app on one iPhone. The page reads the job's state and answers its
questions (the password, a two-factor code); the answers go to dlcore's stdin and nowhere else.
"""
from __future__ import annotations

import json
import os
import logging
import subprocess
import threading
import time
from pathlib import Path

from .paths import core_exe

log = logging.getLogger("dl.core")
NO_WINDOW = 0x08000000 if os.name == "nt" else 0     # creationflags exist on Windows only


def run_simple(args: list[str], timeout: float = 60) -> dict:
    """A one-shot command (devices, wifi, forget): its last event."""
    try:
        done = subprocess.run([str(core_exe()), *args], capture_output=True, timeout=timeout,
                              creationflags=NO_WINDOW, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired) as error:
        return {"event": "error", "message": str(error)}
    last: dict = {"event": "error", "message": "no answer from dlcore"}
    for line in done.stdout.decode("utf-8", "replace").splitlines():
        try:
            last = json.loads(line)
        except ValueError:
            continue
    return last


def fix_text(text):
    """A non-Latin iPhone name (Arabic, Chinese, ...) reaches dlcore as UTF-8 read as cp1252 («Ø§Ø¨Ù…»): undo that
    when it undoes cleanly. Bytes cp1252 leaves undefined (0x81, 0x8D, ...) come through as U+0081 and the like."""
    if not isinstance(text, str):
        return text
    raw = bytearray()
    for ch in text:
        try:
            raw += ch.encode("cp1252")
        except UnicodeEncodeError:
            if ord(ch) > 0xFF:
                return text
            raw.append(ord(ch))
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return text


def devices() -> list[dict]:
    result = run_simple(["devices"], timeout=30)
    found = result.get("devices", []) if result.get("event") == "devices" else []
    return [{**d, "name": fix_text(d.get("name"))} for d in found]


class Job:
    """An install or renewal in progress."""

    def __init__(self, app_key: str, udid: str, apple_id: str, ipa: Path, service: str,
                 remember: bool, saved: bool, on_end=None) -> None:
        self.app_key, self.udid, self.apple_id = app_key, udid, apple_id
        self.state: dict = {"app": app_key, "udid": udid, "step": "starting", "progress": 0.0,
                            "ask": None, "error": None, "done": None, "started": time.time()}
        self.on_end = on_end
        self.ended = threading.Event()
        self.cancelled = False
        args = [str(core_exe()), "install", "--udid", udid, "--ipa", str(ipa), "--apple-id", apple_id,
                "--service", service]
        if remember:
            args.append("--remember")
        if saved:
            args.append("--saved")
        self.proc = subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                     creationflags=NO_WINDOW)
        self._lock = threading.Lock()
        threading.Thread(target=self._read, name="dlcore-out", daemon=True).start()
        threading.Thread(target=self._drain, name="dlcore-err", daemon=True).start()

    @property
    def running(self) -> bool:
        return self.proc.poll() is None

    def _drain(self) -> None:
        for raw in self.proc.stderr:
            line = raw.decode("utf-8", "replace").rstrip()
            if line and "password" not in line.lower():
                log.info("dlcore: %s", line[:400])

    def _read(self) -> None:
        for raw in self.proc.stdout:
            try:
                event = json.loads(raw.decode("utf-8", "replace"))
            except ValueError:
                continue
            kind = event.get("event")
            with self._lock:
                if kind == "password":
                    self.state["ask"] = {"kind": "password"}
                elif kind == "2fa":
                    self.state["ask"] = {"kind": "2fa", **{k: event.get(k) for k in ("sms", "unknown", "error", "numbers", "selected")}}
                elif kind == "needs-sign-in":
                    self.state["error"] = "needs-sign-in"
                elif kind == "status":
                    self.state["step"] = event.get("step")
                    self.state["ask"] = None
                elif kind == "progress":
                    self.state["progress"] = float(event.get("value") or 0)
                elif kind == "error":
                    self.state["error"] = self.state["error"] or event.get("message")
                elif kind == "done":
                    self.state["done"] = event
        self.proc.wait()
        with self._lock:
            if self.cancelled and not self.state["done"]:
                self.state["error"] = "aborted"
            elif not self.state["done"] and not self.state["error"]:
                self.state["error"] = "the signing engine stopped"
            self.state["ask"] = None
        try:
            if self.on_end:
                self.on_end(self)
        except Exception:  # noqa: BLE001
            log.exception("job end")
        finally:
            self.ended.set()

    def answer(self, payload: dict) -> None:
        """Sends the page's answer (password or two-factor choice) to dlcore."""
        with self._lock:
            self.state["ask"] = None
        try:
            self.proc.stdin.write((json.dumps(payload) + "\n").encode("utf-8"))
            self.proc.stdin.flush()
        except OSError:
            pass

    def cancel(self) -> None:
        if self.running:
            self.cancelled = True
            self.answer({"abort": True})
            try:
                self.proc.wait(5)
            except subprocess.TimeoutExpired:
                self.proc.kill()

    def snapshot(self) -> dict:
        with self._lock:
            return dict(self.state)
