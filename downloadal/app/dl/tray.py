"""Tray icon: Downloadal's master switch.

The whole mark takes the colour of the state, and the tip says why: white, all is well; blue, installing or renewing;
green, just renewed; orange, a renewal waits for the iPhone and is tried again by itself; red, an app needs the user (a
renewal failed, Apple wants a new sign-in, or an app stops within 12 hours because its iPhone could not be reached).
Left click toggles the window. Menu: open, renew now, then Quit last (at once).
"""
from __future__ import annotations

import ctypes
import logging
import os
import threading
import uuid

from PIL import Image, ImageDraw

from .lang import names, ui_language
from .paths import APP_NAME, ASSETS

log = logging.getLogger("dl.tray")

TRAY_SIZE = 48
# Downloadal's own tray identity; never reuse elsewhere. Development runs pass a throwaway one.
ICON_GUID = os.environ.get("DOWNLOADAL_TRAY_GUID") or "c3f1a6e2-7b84-4d59-9e0a-61d2f8b4a7c5"
NIF_GUID = 0x20
NIM_ADD, NIM_DELETE = 0, 2
MARK = ASSETS / "tray-mark.png"


COLOURS = {"white": (255, 255, 255), "blue": (10, 132, 255), "green": (52, 199, 89), "orange": (242, 162, 58),
           "red": (255, 59, 48)}
TIPS = {
    "working": ("installing or renewing", "جارٍ التثبيت أو التجديد"),
    "renewed": ("your apps were renewed", "تم تجديد التطبيقات"),
    "waiting": ("waiting for your iPhone to renew", "ينتظر الآيفون ليجدد"),
    "sign-in": ("Apple asks you to sign in again", "تطلب Apple تسجيل الدخول من جديد"),
    "update": ("Apple refused the sign-in, an update is needed", "رفضت Apple الدخول، ويلزم تحديث البرنامج"),
    "refused": ("Apple refused the sign-in", "رفضت Apple تسجيل الدخول"),
    "failed": ("could not renew", "تعذّر تجديد"),
    "stopping": ("stops soon, connect your iPhone", "يتوقف قريبًا، صِل الآيفون"),
}


def tray_image(colour: str = "white", size: int = TRAY_SIZE) -> Image.Image:
    """The mark's own shape filled with one colour."""
    try:
        shape = Image.open(MARK).convert("RGBA").getchannel("A").resize((size, size), Image.LANCZOS)
    except OSError:
        shape = Image.new("L", (size, size), 0)
        ImageDraw.Draw(shape).rounded_rectangle((4, 4, size - 4, size - 4), 10, outline=255, width=4)
    img = Image.new("RGBA", (size, size), (*COLOURS[colour], 255))
    img.putalpha(shape)
    return img


def tip(reason: str, apps: list[str], lang: str) -> str:
    """Windows shows at most 127 characters."""
    if not reason:
        return APP_NAME
    text = f"{APP_NAME} — {TIPS[reason][lang == 'ar']}"
    return (text + (f": {names(apps, lang)}" if apps else ""))[:120]


def confirm_close() -> bool:
    """No box: closing happens at once (owner, 2026-12-16; it asked Yes/No before)."""
    return True


def _icon_class(pystray):
    """pystray Icon registered with Downloadal's own GUID, so it never sticks to another app's icon."""
    base = pystray.Icon
    if not hasattr(base, "_message"):
        return base
    raw = uuid.UUID(ICON_GUID)

    class Icon(base):
        def _message(self, code, flags, **kwargs):
            from pystray._util import win32

            value = win32.NOTIFYICONDATAW.GUID(raw.time_low, raw.time_mid, raw.time_hi_version,
                                               (ctypes.c_ubyte * 8)(*raw.bytes[8:]))

            def send(message, message_flags, **extra):
                if getattr(self, "_no_guid", False):
                    identity = {"uID": 0}
                else:
                    identity = {"uFlags": message_flags | NIF_GUID, "guidItem": value}
                return win32.Shell_NotifyIcon(message, win32.NOTIFYICONDATAW(
                    cbSize=ctypes.sizeof(win32.NOTIFYICONDATAW), hWnd=self._hwnd,
                    **{"uFlags": message_flags, **identity}, **extra))

            if code == NIM_ADD and not getattr(self, "_no_guid", False):
                send(NIM_DELETE, 0)
            if not send(code, flags, **kwargs) and code == NIM_ADD and not getattr(self, "_no_guid", False):
                self._no_guid = True
                send(code, flags, **kwargs)

    return Icon


class Tray:
    def __init__(self, on_open, on_renew, on_stop, confirm=confirm_close) -> None:
        self.on_open, self.on_renew, self.on_stop, self.confirm = on_open, on_renew, on_stop, confirm
        self.icon = None
        self.shown = ("white", APP_NAME)
        self.lang = ui_language()
        self._lock = threading.Lock()
        self._asking = False

    def entries(self):
        ar = self.lang == "ar"
        return [
            (f"افتح {APP_NAME}" if ar else f"Open {APP_NAME}", self.on_open),
            ("جدّد التطبيقات الآن" if ar else "Renew apps now", self.on_renew),
            (None, None),
            (f"إغلاق {APP_NAME}" if ar else f"Quit {APP_NAME}", self.stop_clicked),
        ]

    def stop_clicked(self) -> None:
        if self._asking:
            return
        self._asking = True
        threading.Thread(target=self.confirm_then_stop, name="tray-confirm", daemon=True).start()

    def confirm_then_stop(self) -> bool:
        try:
            if not self.confirm():
                return False
            self.on_stop()
            return True
        finally:
            self._asking = False

    def start(self) -> bool:
        import pystray

        items = []
        for i, (label, handler) in enumerate(self.entries()):
            if label is None:
                items.append(pystray.Menu.SEPARATOR)
            else:
                items.append(pystray.MenuItem(label, (lambda h: lambda icon, item: h())(handler), default=(i == 0)))
        try:
            self.icon = _icon_class(pystray)("downloadal", tray_image(), APP_NAME, pystray.Menu(*items))
        except Exception as error:  # noqa: BLE001
            log.warning("tray create failed: %s", error)
            return False
        ready = threading.Event()
        threading.Thread(target=self.icon.run, kwargs={"setup": lambda icon: (setattr(icon, "visible", True), ready.set())},
                         name="tray", daemon=True).start()
        return ready.wait(10)

    def update(self, manager) -> None:
        colour, reason, apps = manager.status()
        look = (colour, tip(reason, apps, self.lang))
        with self._lock:
            if look == self.shown or self.icon is None:
                return
            try:
                if look[0] != self.shown[0]:
                    self.icon.icon = tray_image(colour)
                self.icon.title = look[1]
                self.shown = look
            except Exception as error:  # noqa: BLE001
                log.warning("tray paint failed: %s", error)

    def stop(self) -> None:
        if self.icon is not None:
            try:
                self.icon.stop()
            except Exception:  # noqa: BLE001
                pass
