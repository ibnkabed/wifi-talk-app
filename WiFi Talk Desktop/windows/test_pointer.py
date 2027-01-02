"""Checks where the running WiFiTalk.exe puts the pointer, at every display scale this screen allows.

It moves the pointer and changes the display scale, so it is meant for a test machine (build.yml), not for a desk in use:
    python "WiFi Talk Desktop/windows/test_pointer.py" [folder for a picture at each scale]
    python "WiFi Talk Desktop/windows/test_pointer.py" <folder> picture      only a picture, at the scale it finds
"""
import ctypes
import os
import subprocess
import sys
import time
from ctypes import wintypes

import companion_link as link

user32 = ctypes.WinDLL("user32")
user32.SetProcessDpiAwarenessContext.argtypes = [ctypes.c_void_p]
user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))   # real pixels, as the companion sees them
user32.MonitorFromPoint.argtypes = [wintypes.POINT, wintypes.DWORD]
user32.MonitorFromPoint.restype = ctypes.c_void_p
ctypes.WinDLL("shcore").GetDpiForMonitor.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p]
STEPS = [100, 125, 150, 175, 200, 225, 250, 300, 350, 400, 450, 500]
failed = False


def check(name, ok, got=""):
    global failed
    failed |= not ok
    print(("PASS " if ok else "FAIL ") + name, got)


def where():
    p = wintypes.POINT()
    user32.GetCursorPos(ctypes.byref(p))
    return p.x, p.y


def scale():
    x, y = wintypes.UINT(), wintypes.UINT()
    ctypes.WinDLL("shcore").GetDpiForMonitor(user32.MonitorFromPoint(wintypes.POINT(0, 0), 2), 0, ctypes.byref(x), ctypes.byref(y))
    return x.value / 96


# ---- the display's scale, the way the Settings page changes it (DisplayConfig types -3 and -4)

class Header(ctypes.Structure):
    _fields_ = [("type", ctypes.c_int), ("size", ctypes.c_uint), ("low", ctypes.c_uint), ("high", ctypes.c_int), ("id", ctypes.c_uint)]


class GetScale(ctypes.Structure):
    _fields_ = [("h", Header), ("min", ctypes.c_int), ("now", ctypes.c_int), ("max", ctypes.c_int)]


class SetScale(ctypes.Structure):
    _fields_ = [("h", Header), ("rel", ctypes.c_int)]


def source():
    n, m = ctypes.c_uint(), ctypes.c_uint()
    if user32.GetDisplayConfigBufferSizes(2, ctypes.byref(n), ctypes.byref(m)) or not n.value:
        return None
    paths, modes = (ctypes.c_uint * (18 * n.value))(), (ctypes.c_uint * (16 * m.value))()   # 72 and 64 bytes each
    if user32.QueryDisplayConfig(2, ctypes.byref(n), paths, ctypes.byref(m), modes, None):
        return None
    return paths[0], ctypes.c_int(paths[1]).value, paths[2]


def scales():
    """The scales this screen allows, each with the number that sets it."""
    s = source()
    if not s:
        return []
    g = GetScale(Header(-3, ctypes.sizeof(GetScale), *s))
    if user32.DisplayConfigGetDeviceInfo(ctypes.byref(g)):
        return []
    return [(STEPS[i], g.min + i) for i in range(min(len(STEPS), g.max - g.min + 1))]


def set_scale(rel):
    p = SetScale(Header(-4, ctypes.sizeof(SetScale), *source()), rel)
    return user32.DisplayConfigSetDeviceInfo(ctypes.byref(p)) == 0


def biggest_screen():
    """The more pixels, the more scales Windows allows."""
    class Mode(ctypes.Structure):
        _fields_ = [("name", wintypes.WCHAR * 32), ("v", wintypes.WORD * 2), ("size", wintypes.WORD), ("extra", wintypes.WORD), ("fields", wintypes.DWORD),
                    ("a", ctypes.c_byte * 16), ("b", ctypes.c_short * 5), ("form", wintypes.WCHAR * 32), ("log", wintypes.WORD), ("bits", wintypes.DWORD),
                    ("w", wintypes.DWORD), ("h", wintypes.DWORD), ("flags", wintypes.DWORD), ("hz", wintypes.DWORD), ("rest", wintypes.DWORD * 8)]
    best, i = None, 0
    while True:
        m = Mode(size=ctypes.sizeof(Mode))
        if not user32.EnumDisplaySettingsW(None, i, ctypes.byref(m)):
            break
        if m.bits == 32 and (best is None or m.w * m.h > best.w * best.h):
            best = m
        i += 1
    if best is not None:
        print("screen %dx%d:" % (best.w, best.h), user32.ChangeDisplaySettingsW(ctypes.byref(best), 0))
        time.sleep(3)


def picture(percent):
    if len(sys.argv) < 2:
        return
    os.makedirs(sys.argv[1], exist_ok=True)
    path = os.path.abspath(os.path.join(sys.argv[1], "%s-%s.png" % ("started" if sys.argv[2:] == ["picture"] else "window", percent)))
    subprocess.run(["powershell", "-NoProfile", "-Command",
                    "Add-Type -AssemblyName System.Drawing; $b = New-Object Drawing.Bitmap %d, %d; "
                    "[Drawing.Graphics]::FromImage($b).CopyFromScreen(0, 0, 0, 0, $b.Size); $b.Save('%s')"
                    % (user32.GetSystemMetrics(0), user32.GetSystemMetrics(1), path)])


if sys.argv[2:] == ["picture"]:
    picture(round(scale() * 100))
    sys.exit(0)

# ---- the phone

sock = link.connect()
link.send_json(sock, {"hello": {"pin": link.settings_pin()}})
link.read_json(sock)
ids = iter(range(1, 10 ** 6))


def move(*steps):
    """Each step a packet of its own, sent without waiting, as the trackpad does; then wait for the last to be done."""
    for dx, dy in steps:
        link.send_json(sock, {"id": next(ids), "q": True, "do": [{"t": "move", "dx": dx, "dy": dy}]})
    link.send_json(sock, {"id": next(ids), "do": [{"t": "ping"}]})
    link.read_json(sock)
    time.sleep(.15)
    return where()


def trial(percent):
    s, w, h = scale(), user32.GetSystemMetrics(0), user32.GetSystemMetrics(1)
    name = "at %d%%: " % percent
    check(name + "Windows uses that scale", abs(s * 100 - percent) < 1, s)
    check(name + "the corner stops the pointer", move((-99999, -99999)) == (0, 0), where())
    got = move(*[(w / s / 200, h / s / 200)] * 100)
    check(name + "a hundred small moves reach the middle", abs(got[0] - w / 2) <= 2 and abs(got[1] - h / 2) <= 2, (got, w, h))
    check(name + "the far corner stops it too", move((99999, 99999)) == (w - 1, h - 1), where())
    for fx, fy in [(.3, .3), (.7, .7), (.9, .2), (.95, .95)]:
        move((-99999, -99999))
        start = move((w * fx / s, h * fy / s))
        check(name + "it lands where it was sent", abs(start[0] - w * fx) <= 1 and abs(start[1] - h * fy) <= 1, start)
        end = move(*[(.4, 0), (-.4, 0), (0, .4), (0, -.4)] * 40)
        check(name + "trembling in place does not carry it away", abs(end[0] - start[0]) <= 1 and abs(end[1] - start[1]) <= 1, (start, end))
    start = move((-99999, -99999), (w / 2 / s, h / 2 / s))
    end = move(*[(.25, 0)] * 40)
    check(name + "forty nudges of a quarter make ten", abs(end[0] - start[0] - 10 * s) <= 1 and end[1] == start[1], (start, end))


# pointer precision is Windows' own acceleration; with it on, a relative move would fail these checks
user32.SystemParametersInfoW(4, 0, (ctypes.c_int * 3)(6, 10, 1), 0)
biggest_screen()
allowed = scales()
print("scales:", allowed)
if not allowed:
    trial(round(scale() * 100))
    picture(round(scale() * 100))
for percent, rel in allowed:
    if set_scale(rel):
        time.sleep(3)
        trial(percent)
        picture(percent)
    else:
        print("SKIP %d%%: this machine refused it" % percent)
sock.close()
sys.exit(1 if failed else 0)
