"""The language of the window, the tray icon and the notifications."""
from __future__ import annotations

import ctypes
import os
import subprocess
import sys
from datetime import datetime

MONTHS = {"en": "January February March April May June July August September October November December".split(),
          "ar": "يناير فبراير مارس أبريل مايو يونيو يوليو أغسطس سبتمبر أكتوبر نوفمبر ديسمبر".split()}
DAYS = {"en": "Monday Tuesday Wednesday Thursday Friday Saturday Sunday".split(),
        "ar": "الاثنين الثلاثاء الأربعاء الخميس الجمعة السبت الأحد".split()}


def ui_language() -> str:
    """Arabic when Windows (or macOS) speaks Arabic, English otherwise (DOWNLOADAL_LANG overrides, for checks)."""
    forced = os.environ.get("DOWNLOADAL_LANG")
    if forced in ("ar", "en"):
        return forced
    if sys.platform == "darwin":
        try:
            out = subprocess.run(["defaults", "read", "-g", "AppleLanguages"], capture_output=True, timeout=5).stdout
            first = out.decode("utf-8", "replace").replace("(", "").strip().split(",")[0].strip(' "\n')
            return "ar" if first.startswith("ar") else "en"
        except (OSError, subprocess.SubprocessError):
            return "en"
    try:
        return "ar" if ctypes.windll.kernel32.GetUserDefaultUILanguage() & 0x3FF == 0x01 else "en"
    except Exception:  # noqa: BLE001
        return "en"


def when(ts: float, lang: str) -> str:
    """Friday 2 January, 14:00"""
    t = datetime.fromtimestamp(ts)
    comma = "،" if lang == "ar" else ","
    return f"{DAYS[lang][t.weekday()]} {t.day} {MONTHS[lang][t.month - 1]}{comma} {t:%H:%M}"


def names(items: list[str], lang: str) -> str:
    return ("، " if lang == "ar" else ", ").join(items)
