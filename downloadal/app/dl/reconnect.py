"""Brings back an iPhone that Apple's device service stopped seeing.

On Windows the service (AppleMobileDeviceProcess) belongs to the Apple Devices app and sometimes loses an iPhone on
Wi-Fi until it is started again. It is started again the only way Windows allows: by opening Apple Devices, whose
window is closed again afterwards. Nothing is touched while the user has Apple Devices or iTunes open (a backup or a
sync may be running), nor when Apple Devices is not installed. A Mac looks after its own service, so nothing is done there.
"""
from __future__ import annotations

import ctypes
import logging
import os
import subprocess
import sys
import time

log = logging.getLogger("dl.reconnect")

SERVICE, APP, ITUNES = "AppleMobileDeviceProcess.exe", "AppleDevices.exe", "iTunes.exe"
AUMID = r"shell:AppsFolder\AppleInc.AppleDevices_nzyj5cx40ttqa!App"
PACKAGES = r"Software\Classes\Local Settings\Software\Microsoft\Windows\CurrentVersion\AppModel\Repository\Packages"
WINDOWS = os.environ.get("SystemRoot", r"C:\Windows")
NO_WINDOW = 0x08000000


def running() -> set[str]:
    """The names of the running programs, in lower case."""
    from ctypes import wintypes as wt

    class Entry(ctypes.Structure):
        _fields_ = [("dwSize", wt.DWORD), ("cntUsage", wt.DWORD), ("th32ProcessID", wt.DWORD),
                    ("th32DefaultHeapID", ctypes.c_size_t), ("th32ModuleID", wt.DWORD), ("cntThreads", wt.DWORD),
                    ("th32ParentProcessID", wt.DWORD), ("pcPriClassBase", wt.LONG), ("dwFlags", wt.DWORD),
                    ("szExeFile", ctypes.c_wchar * 260)]

    kernel32 = ctypes.WinDLL("kernel32")
    kernel32.CreateToolhelp32Snapshot.restype = wt.HANDLE
    kernel32.Process32FirstW.argtypes = kernel32.Process32NextW.argtypes = [wt.HANDLE, ctypes.POINTER(Entry)]
    kernel32.CloseHandle.argtypes = [wt.HANDLE]
    names: set[str] = set()
    snapshot = kernel32.CreateToolhelp32Snapshot(2, 0)       # TH32CS_SNAPPROCESS
    if not snapshot or snapshot == wt.HANDLE(-1).value:
        return names
    try:
        entry = Entry()
        entry.dwSize = ctypes.sizeof(entry)
        more = kernel32.Process32FirstW(snapshot, ctypes.byref(entry))
        while more:
            names.add(entry.szExeFile.lower())
            more = kernel32.Process32NextW(snapshot, ctypes.byref(entry))
    finally:
        kernel32.CloseHandle(snapshot)
    return names


def installed() -> bool:
    """Apple Devices from the Microsoft Store is on this PC."""
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, PACKAGES) as key:
            for index in range(winreg.QueryInfoKey(key)[0]):
                if winreg.EnumKey(key, index).startswith("AppleInc.AppleDevices_"):
                    return True
    except OSError:
        pass
    return False


def _end(name: str, force: bool = False) -> None:
    args = [os.path.join(WINDOWS, "System32", "taskkill.exe"), *(["/F"] if force else []), "/IM", name]
    try:
        done = subprocess.run(args, capture_output=True, timeout=30, creationflags=NO_WINDOW)
        log.info("ended %s: exit %s", name, done.returncode)
    except (OSError, subprocess.SubprocessError) as error:
        log.warning("could not end %s: %s", name, error)


def restart_service(sleep=time.sleep) -> bool:
    """Starts Apple's device service again. True when it was done, so the iPhone is worth waiting for."""
    if sys.platform != "win32":
        return False
    names = running()
    if APP.lower() in names or ITUNES.lower() in names:
        log.info("Apple's own app is open: its service is left alone")
        return False
    if not installed():
        return False
    log.info("starting Apple's device service again")
    if SERVICE.lower() in names:
        _end(SERVICE, force=True)
        sleep(2)
    try:
        subprocess.Popen([os.path.join(WINDOWS, "explorer.exe"), AUMID])
    except OSError as error:
        log.warning("could not open Apple Devices: %s", error)
        return False
    for _ in range(30):
        sleep(1)
        names = running()
        if SERVICE.lower() in names and APP.lower() in names:
            break
    if APP.lower() in names:
        sleep(5)                          # the service settles before the window goes
        _end(APP)
        sleep(3)
        if APP.lower() in running():
            _end(APP, force=True)
    up = SERVICE.lower() in running()
    log.info("Apple's device service runs: %s", up)
    return up
