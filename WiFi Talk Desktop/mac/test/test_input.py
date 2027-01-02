"""Checks what a phone's actions really do on a Mac: every key, click, drag and scroll is sent to the running companion
over the network and read back from a window that writes down what it received (probe.swift).

    python3 "WiFi Talk Desktop/mac/test/test_input.py" <probe binary> denied    before Accessibility is allowed: a clear refusal
    python3 "WiFi Talk Desktop/mac/test/test_input.py" <probe binary> allowed   after: keyboard, mouse, sound out and microphone in
"""
import json
import math
import queue
import struct
import subprocess
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "windows"))
import companion_link as link  # noqa: E402

PROBE, MODE = sys.argv[1], sys.argv[2]
failed = False


def check(name, ok, detail=""):
    global failed
    failed |= not ok
    print(("PASS " if ok else "FAIL ") + name + ("" if ok else "  " + str(detail)), flush=True)


sock = link.connect()
link.send_json(sock, {"hello": {"pin": link.settings_pin()}})
welcome = link.read_json(sock).get("welcome") or {}
check("the welcome says it is a Mac", welcome.get("os") == "mac", welcome)
ids = iter(range(1, 10_000))


def run(*actions):
    n = next(ids)
    link.send_json(sock, {"id": n, "do": list(actions)})
    while True:
        r = link.read_json(sock)
        if r.get("done") == n:
            return r


if MODE == "denied":
    r = run({"t": "keys", "k": "a"})
    check("typing without permission is refused, saying where to allow it", not r["ok"] and "Accessibility" in r["error"], r)
    r = run({"t": "ping"})
    check("the rest still works", r["ok"], r)
    asked = time.time()
    r, p = run({"t": "speaker", "on": True}), run({"t": "ping"})
    check("a permission question on the Mac does not hold the phone back", r["ok"] and p["ok"] and time.time() - asked < 5, (r, time.time() - asked))
    r = run({"t": "speaker", "on": False})
    check("the sound can be turned off while the question waits", r["ok"], r)
    sys.exit(failed)

probe = subprocess.Popen([PROBE], stdout=subprocess.PIPE, text=True)
events = queue.Queue()
threading.Thread(target=lambda: [events.put(json.loads(x)) for x in probe.stdout], daemon=True).start()


def heard(wait=0.8):
    """Everything the window received until it was quiet for `wait` seconds."""
    got = []
    while True:
        try:
            got.append(events.get(timeout=wait))
        except queue.Empty:
            return got


ready = events.get(timeout=30)
check("the probe window is in front", ready.get("key") is True, ready)


def keys(*actions):
    r = run(*actions)
    if not r["ok"]:
        return r
    return [e for e in heard() if e["e"] == "key"]


text = "Hello, Mac ✓ اختبار é 👍🏽"
got = keys({"t": "text", "s": text})
check("typed text arrives whole (Arabic and emoji too)", isinstance(got, list) and "".join(e["chars"] for e in got) == text, got)
long = "".join(chr(97 + i % 26) for i in range(1500))
got = keys({"t": "text", "s": long})
check("a long saved text loses nothing", isinstance(got, list) and "".join(e["chars"] for e in got) == long, len(got))
got = keys({"t": "text", "s": "a\nb\tc"})
check("a new line is Return and a tab is Tab", [e["code"] for e in got if e["code"]] == [36, 48], got)
for combo, code, plain, mods in [("cmd+c", 8, "c", "cmd"), ("shift+cmd+k", 40, None, "shift+cmd"), ("alt+left", 123, None, "alt"),
                                 ("ctrl+a", 0, "a", "ctrl"), ("backspace", 51, None, ""), ("delete", 117, None, ""),
                                 ("escape", 53, None, ""), ("up", 126, None, ""), ("shift+tab", 48, None, "shift"), ("cmd++", 24, None, "cmd"), ("f5", 96, None, "")]:
    got = keys({"t": "keys", "k": combo})
    e = got[0] if isinstance(got, list) and got else {}
    check("key " + combo, len(got) == 1 and e.get("code") == code and e.get("mods") == mods and plain in (None, e.get("plain")), got)
got = keys({"t": "keys", "k": "a"})
check("no modifier stays down", bool(got) and got[0]["mods"] == "" and got[0]["chars"] == "a", got)
r = run({"t": "keys", "k": "nokey"})
check("an unknown key is refused", not r["ok"] and "unknown key" in r["error"], r)

place = subprocess.check_output([PROBE, "--pointer"], text=True)
x0, y0, scale, width, height = json.loads(place).values()
run({"t": "move", "dx": -99999, "dy": -99999})
time.sleep(.4)
corner = json.loads(subprocess.check_output([PROBE, "--pointer"], text=True))
check("the pointer stops at the corner of the screen", corner["x"] < 1 and corner["y"] < 1, corner)
for _ in range(100):   # the phone's own way: many small moves, no answers
    link.send_json(sock, {"id": next(ids), "q": True, "do": [{"t": "move", "dx": width * scale / 200, "dy": height * scale / 200}]})
run({"t": "ping"})
time.sleep(.4)
mid = json.loads(subprocess.check_output([PROBE, "--pointer"], text=True))
check("a hundred small moves add up to half the screen", abs(mid["x"] - width / 2) < 3 and abs(mid["y"] - height / 2) < 3, (mid, width, height))
heard()


def mouse(*actions):
    run(*actions)
    return [(e["e"], e["n"]) if e["e"] != "drag" else "drag" for e in heard() if e["e"] in ("down", "up", "right", "drag")]


got = mouse({"t": "click", "b": "left", "n": 1})
check("a click", got == [("down", 1), ("up", 1)], got)
time.sleep(1)
run({"t": "click", "b": "left", "n": 1})
got = mouse({"t": "click", "b": "left", "n": 1})
check("two taps are a double-click", got == [("down", 1), ("up", 1), ("down", 2), ("up", 2)], got)
time.sleep(1)
got = mouse({"t": "click", "b": "right", "n": 1})
check("a right click", got == [("right", 1)], got)
time.sleep(1)
got = mouse({"t": "down", "b": "left"}, {"t": "move", "dx": 30, "dy": 0}, {"t": "move", "dx": 30, "dy": 0}, {"t": "up", "b": "left"})
check("a drag", got[0][0] == "down" and "drag" in got and got[-1][0] == "up", got)
run({"t": "scroll", "dx": 0, "dy": -1.5})
got = [e for e in heard() if e["e"] == "scroll"]
check("scrolling down", sum(e["dy"] for e in got) < 0, got)
run({"t": "scroll", "dx": 1.5, "dy": 0})
got = [e for e in heard() if e["e"] == "scroll"]
check("scrolling right", sum(e["dx"] for e in got) < 0, got)
probe.kill()

# the Mac's sound on the phone: a tone the Mac plays comes back as float32 stereo at 48 kHz
player = subprocess.Popen(["bash", "-c", "for i in {1..12}; do afplay /System/Library/Sounds/Submarine.aiff; done"])
time.sleep(.5)
control = subprocess.check_output([PROBE, "--record", "2", "BlackHole2ch_UID"], text=True)
print("control, the tone on the output device itself:", control.replace("\n", " "), flush=True)
r = run({"t": "speaker", "on": True})
check("the sound starts", r["ok"], r)
sound, end = b"", time.time() + 4
sock.settimeout(1)
while time.time() < end:
    try:
        kind, payload = link.read_frame(sock)
    except TimeoutError:
        continue
    if kind == 3:
        sound += payload
sock.settimeout(30)
run({"t": "speaker", "on": False})
player.kill()
seconds = len(sound) / 8 / 48000
peak = max((abs(v) for v in struct.unpack("<%df" % (len(sound) // 4), sound)), default=0)
check("the sound comes at 48 kHz stereo (%.1f s in 4 s)" % seconds, 3 < seconds < 4.6)
check("the sound is not silence (peak %.3f)" % peak, peak > 0.01)

# the phone as the microphone: its tone comes out of the virtual cable's other end
r = run({"t": "mic", "on": True})
check("the microphone opens the virtual cable", r["ok"] and "BlackHole" in r.get("device", ""), r)
recorder = subprocess.Popen([PROBE, "--record", "3", "BlackHole2ch_UID"], stdout=subprocess.PIPE, text=True)
for n in range(250):
    link.send(sock, 2, struct.pack("<960f", *(0.5 * math.sin(2 * math.pi * 440 * (n * 960 + i) / 48000) for i in range(960))))
    time.sleep(.019)
heard_mic = [json.loads(x) for x in recorder.communicate()[0].splitlines()]
check("the phone's voice comes out of the cable", heard_mic[-1].get("peak", 0) > 0.2, heard_mic)
run({"t": "mic", "on": False})
sys.exit(failed)
