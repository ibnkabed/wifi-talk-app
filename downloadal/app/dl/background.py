"""How apps are renewed without the user on Windows.

Either Downloadal starts with Windows and stays (the Run key), or a daily task of Task Scheduler opens it hidden with
`--renew-due`, and it closes again once nothing is left to renew. Only one of the two exists at a time, and neither
when automatic renewal is off.
"""
from __future__ import annotations

import logging
import os
import subprocess
import sys
import tempfile
import winreg
from datetime import datetime
from pathlib import Path
from xml.sax.saxutils import escape

from .manager import TASK_HOUR
from .paths import APP_NAME

log = logging.getLogger("dl.background")

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
TASK = "Downloadal renewals"
NO_WINDOW = 0x08000000


def task_xml(exe: str, user: str, day: datetime) -> str:
    return f"""<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo><Description>Renews the iPhone apps installed with Downloadal, then closes.</Description></RegistrationInfo>
  <Triggers><CalendarTrigger><StartBoundary>{day:%Y-%m-%d}T{TASK_HOUR:02d}:00:00</StartBoundary>
    <ScheduleByDay><DaysInterval>1</DaysInterval></ScheduleByDay></CalendarTrigger></Triggers>
  <Principals><Principal id="Author"><UserId>{escape(user)}</UserId><LogonType>InteractiveToken</LogonType>
    <RunLevel>LeastPrivilege</RunLevel></Principal></Principals>
  <Settings><MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries><StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <StartWhenAvailable>true</StartWhenAvailable><ExecutionTimeLimit>PT0S</ExecutionTimeLimit></Settings>
  <Actions Context="Author"><Exec><Command>{escape(exe)}</Command><Arguments>--renew-due</Arguments></Exec></Actions>
</Task>
"""


def _schtasks(*args: str) -> int:
    exe = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "schtasks.exe")
    try:
        done = subprocess.run([exe, *args], capture_output=True, timeout=30, creationflags=NO_WINDOW)
    except (OSError, subprocess.SubprocessError) as error:
        log.warning("schtasks %s: %s", args[0], error)
        return 1
    if done.returncode and args[0] != "/Query":
        log.warning("schtasks %s: %s", args[0], done.stderr.decode("mbcs", "replace").strip())
    return done.returncode


def set_task(on: bool, exe: str | None = None) -> bool:
    if not on:
        return _schtasks("/Query", "/TN", TASK) != 0 or _schtasks("/Delete", "/TN", TASK, "/F") == 0
    user = f"{os.environ.get('USERDOMAIN', '.')}\\{os.environ.get('USERNAME', '')}"
    handle, path = tempfile.mkstemp(suffix=".xml")
    os.close(handle)
    try:
        Path(path).write_text(task_xml(exe or sys.executable, user, datetime.now()), encoding="utf-16")
        return _schtasks("/Create", "/TN", TASK, "/XML", path, "/F") == 0
    finally:
        os.unlink(path)


def set_run(on: bool) -> None:
    try:
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
            if on:
                winreg.SetValueEx(key, APP_NAME, 0, winreg.REG_SZ, f'"{sys.executable}" --background')
            else:
                try:
                    winreg.DeleteValue(key, APP_NAME)
                except FileNotFoundError:
                    pass
    except OSError as error:
        log.warning("start with Windows: %s", error)


def apply(manager) -> None:
    """Puts the settings into effect. A PC that refuses the task falls back to starting with Windows."""
    if not getattr(sys, "frozen", False):
        return
    stay, renew = bool(manager.settings.get("autostart")), bool(manager.settings.get("auto_renew", True))
    if not set_task(renew and not stay) and renew and not stay:
        log.warning("the daily task could not be made: Downloadal starts with Windows instead")
        manager.save_settings(autostart=True)
        stay = True
    set_run(stay)
