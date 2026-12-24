"""The companion's protocol for the tests, on Windows and on a Mac: frames, JSON and the PIN it keeps."""
import json
import os
import socket
import struct
import sys

PORT = 47831


def settings_pin():
    base = os.path.expanduser("~/Library/Application Support") if sys.platform == "darwin" else os.environ["APPDATA"]
    path = os.path.join(base, "WiFi Talk", "settings.txt")
    for line in open(path, encoding="utf-8"):
        if line.startswith("pin="):
            return line[4:].strip()
    raise SystemExit("no PIN in " + path)


def send(sock, kind, payload):
    sock.sendall(struct.pack(">BI", kind, len(payload)) + payload)


def send_json(sock, obj):
    send(sock, 1, json.dumps(obj).encode("utf-8"))


def read_exact(sock, n):
    buf = b""
    while len(buf) < n:
        chunk = sock.recv(n - len(buf))
        if not chunk:
            raise EOFError("closed")
        buf += chunk
    return buf


def read_frame(sock):
    kind, length = struct.unpack(">BI", read_exact(sock, 5))
    return kind, read_exact(sock, length)


def read_json(sock):
    while True:
        kind, payload = read_frame(sock)
        if kind == 1:
            return json.loads(payload)


def connect(host="127.0.0.1"):
    return socket.create_connection((host, PORT), timeout=10)
