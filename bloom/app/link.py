"""Talks to the running Bloom app over a private local connection."""
import json
import socket
from pathlib import Path

LINK = Path.home() / "Bloom" / "app" / "link.json"


def call(cmd, **args):
    try:
        info = json.loads(LINK.read_text("utf-8"))
        s = socket.create_connection(("127.0.0.1", info["port"]), timeout=5)
    except (OSError, ValueError):
        raise RuntimeError("Bloom isn't open.") from None
    with s:
        s.settimeout(None)
        s.sendall(json.dumps({"token": info["token"], "cmd": cmd, "args": args}).encode() + b"\n")
        with s.makefile("rb") as f:
            line = f.readline()
    if not line:
        raise RuntimeError("Bloom closed the connection.")
    return json.loads(line)
