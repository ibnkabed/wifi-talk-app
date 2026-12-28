"""The notification at the end of a renewal round: what was renewed, what was not, and the next date.

On Windows a toast under Downloadal's own name and icon, straight through WinRT's COM interfaces (no package needed);
on a Mac the system's own `osascript`.
"""
from __future__ import annotations

import ctypes
import logging
import shutil
import subprocess
import sys
import uuid
from xml.sax.saxutils import escape

from .lang import names, ui_language, when
from .manager import OLD_ENGINE, WRONG_PASSWORD
from .paths import APP_ID, APP_NAME, ASSETS, DATA

log = logging.getLogger("dl.notify")


def text(report: dict, lang: str) -> tuple[str, str]:
    """Title and body of a round's report (Manager._report)."""
    ar = lang == "ar"
    say = lambda en, arabic: arabic if ar else en  # noqa: E731
    done, failed, waiting, signin = (report[k] for k in ("done", "failed", "waiting", "signin"))
    code = report.get("refusal")
    refused = code not in (None, WRONG_PASSWORD)      # typing the password again would not help
    if done and not (failed or waiting or signin):
        title = say("Your iPhone apps were renewed", "تم تجديد تطبيقات الآيفون")
    elif done:
        title = say("Some iPhone apps were renewed", "تجدد بعض تطبيقات الآيفون")
    elif signin and refused:
        title = say("Apple refused the sign-in", "رفضت Apple تسجيل الدخول")
    elif signin:
        title = say("Apple asks you to sign in again", "تطلب Apple تسجيل الدخول من جديد")
    elif waiting:
        title = say("Your iPhone was not found", "لم يُعثر على الآيفون")
    elif failed:
        title = say("Your iPhone apps could not be renewed", "تعذّر تجديد تطبيقات الآيفون")
    else:
        title = say("There is no app to renew yet", "لا يوجد تطبيق للتجديد بعد")
    lines = []
    if done:
        lines.append(say("Renewed: ", "تجدد: ") + names(done, lang))
    if signin and code == OLD_ENGINE:
        lines.append(say("Your password is not the problem: Downloadal needs an update. Not renewed: ",
                         "كلمة مرورك ليست السبب: يلزم تحديث Downloadal. لم يتجدد: ") + names(signin, lang))
    elif signin and refused:
        lines.append(say(f"Code {code}. Check your account at account.apple.com. Not renewed: ",
                         f"الرمز {code}. تحقق من حسابك في account.apple.com. لم يتجدد: ") + names(signin, lang))
    elif signin:
        lines.append(say("Open Downloadal and press Install to sign in: ", "افتح Downloadal واضغط «ثبّت» لتسجيل الدخول: ")
                     + names(signin, lang))
    if waiting:
        lines.append(say("Waiting for the iPhone (same Wi-Fi or cable, unlocked): ",
                         "ينتظر الآيفون (شبكة Wi-Fi نفسها أو الكابل، وقفله مفتوح): ") + names(waiting, lang))
    if failed:
        lines.append(say("Not renewed: ", "لم يتجدد: ") + names(failed, lang))
    if report.get("next") and not (waiting or failed):
        lines.append(say("Next renewal: ", "التجديد القادم: ") + when(report["next"], lang))
    return title, "\n".join(lines)


def tell(report: dict) -> bool:
    return show(*text(report, ui_language()))


def show(title: str, body: str) -> bool:
    try:
        if sys.platform == "darwin":
            script = "on run a\ndisplay notification (item 2 of a) with title (item 1 of a)\nend run"
            return subprocess.run(["osascript", "-e", script, f"{APP_NAME}: {title}", body],
                                  capture_output=True, timeout=20).returncode == 0
        _toast(title, body)
        return True
    except Exception as error:  # noqa: BLE001 - a notification never stops a renewal
        log.warning("notification: %s", error)
        return False


# ---------- the Windows toast ----------
class _GUID(ctypes.Structure):
    _fields_ = [("d1", ctypes.c_uint32), ("d2", ctypes.c_uint16), ("d3", ctypes.c_uint16), ("d4", ctypes.c_ubyte * 8)]


def _guid(value: str) -> _GUID:
    u = uuid.UUID(value)
    return _GUID(u.time_low, u.time_mid, u.time_hi_version, (ctypes.c_ubyte * 8)(*u.bytes[8:]))


IID_XML_IO = "6cd0e74e-ee65-4489-9ebf-ca43e87ba637"
IID_XML = "f7f3a506-1e87-42d6-bcfb-b8c809fa5494"
IID_TOAST_FACTORY = "04124b20-82c6-4229-b109-fd9ed4662b53"
IID_TOAST_MANAGER = "50ac103f-d235-4598-bbef-98fe4d1a3ad4"


def _identity() -> str:
    """Registers the name and icon Windows shows on the toast; returns the icon's path."""
    import winreg

    icon = DATA / "icon.png"                  # the program's own files are in a temporary folder while it runs
    shutil.copyfile(ASSETS / "app.png", icon)
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, "Software\\Classes\\AppUserModelId\\" + APP_ID) as key:
        winreg.SetValueEx(key, "DisplayName", 0, winreg.REG_SZ, APP_NAME)
        winreg.SetValueEx(key, "IconUri", 0, winreg.REG_SZ, str(icon))
    return str(icon)


def toast_xml(title: str, body: str, icon: str) -> str:
    quote = {'"': "&quot;"}
    return (f'<toast><visual><binding template="ToastGeneric"><text>{escape(title)}</text><text>{escape(body)}</text>'
            f'<image placement="appLogoOverride" src="{escape(icon, quote)}"/></binding></visual></toast>')


def _toast(title: str, body: str) -> None:
    xml = toast_xml(title, body, _identity())
    combase = ctypes.WinDLL("combase")
    ptr, out = ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)
    combase.RoInitialize.argtypes = [ctypes.c_int]
    combase.WindowsCreateString.argtypes = [ctypes.c_wchar_p, ctypes.c_uint32, out]
    combase.WindowsDeleteString.argtypes = [ptr]
    combase.RoActivateInstance.argtypes = [ptr, out]
    combase.RoGetActivationFactory.argtypes = [ptr, ctypes.POINTER(_GUID), out]
    for name in ("RoInitialize", "WindowsCreateString", "WindowsDeleteString", "RoActivateInstance", "RoGetActivationFactory"):
        getattr(combase, name).restype = ctypes.c_long
    combase.RoInitialize(1)                   # already initialised in another mode is fine
    strings, objects = [], []

    def check(result: int) -> None:
        if result < 0:
            raise OSError(f"HRESULT 0x{result & 0xFFFFFFFF:08X}")

    def method(pointer, index: int, *args):
        """Calls method `index` of a COM interface; args are (ctype, value) pairs."""
        table = ctypes.cast(pointer, ctypes.POINTER(ctypes.POINTER(ptr))).contents
        return ctypes.WINFUNCTYPE(ctypes.c_long, ptr, *[a[0] for a in args])(table[index])(pointer, *[a[1] for a in args])

    def made(fill) -> ctypes.c_void_p:
        pointer = ptr()
        check(fill(ctypes.byref(pointer)))
        objects.append(pointer)
        return pointer

    def hstring(value: str) -> ctypes.c_void_p:
        handle = ptr()
        check(combase.WindowsCreateString(value, len(value.encode("utf-16-le")) // 2, ctypes.byref(handle)))
        strings.append(handle)
        return handle

    def query(pointer, iid: str):
        return made(lambda p: method(pointer, 0, (ctypes.POINTER(_GUID), ctypes.byref(_guid(iid))), (out, p)))

    def factory(name: str, iid: str):
        return made(lambda p: combase.RoGetActivationFactory(hstring(name), ctypes.byref(_guid(iid)), p))

    try:
        document = made(lambda p: combase.RoActivateInstance(hstring("Windows.Data.Xml.Dom.XmlDocument"), p))
        check(method(query(document, IID_XML_IO), 6, (ptr, hstring(xml))))
        toasts = factory("Windows.UI.Notifications.ToastNotification", IID_TOAST_FACTORY)
        toast = made(lambda p: method(toasts, 6, (ptr, query(document, IID_XML)), (out, p)))
        manager = factory("Windows.UI.Notifications.ToastNotificationManager", IID_TOAST_MANAGER)
        notifier = made(lambda p: method(manager, 7, (ptr, hstring(APP_ID)), (out, p)))
        check(method(notifier, 6, (ptr, toast)))
    finally:
        for pointer in reversed(objects):
            table = ctypes.cast(pointer, ctypes.POINTER(ctypes.POINTER(ptr))).contents
            ctypes.WINFUNCTYPE(ctypes.c_ulong, ptr)(table[2])(pointer)
        for handle in strings:
            combase.WindowsDeleteString(handle)
