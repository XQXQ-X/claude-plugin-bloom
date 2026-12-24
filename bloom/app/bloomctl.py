"""Drive the open Bloom app from a terminal, or from a Claude Code session.

  python bloomctl.py say "Hello"
  python bloomctl.py screenshot --out screen.jpg
  python bloomctl.py click x=400 y=300 caption="Opening the menu"
  python bloomctl.py ask "Open Notepad and write a haiku"
  python bloomctl.py guide "marks=[{\"kind\": \"step\", \"x\": 400, \"y\": 300, \"label\": \"Click here\"}]" seconds=10
  python bloomctl.py captions size=large place=bottom
  python bloomctl.py show            (or minimise, or quit)
"""
import base64
import json
import sys

from link import call


NUMBERS = {"x", "y", "to_x", "to_y", "screen", "count", "amount", "wait", "seconds"}
OPTIONS = NUMBERS | {"caption", "button", "text", "keys", "url", "question", "marks", "steps", "size", "place", "tasks", "who"}


def main(argv):
    if not argv:
        sys.exit(__doc__)
    cmd, rest, out, args = argv[0], argv[1:], None, {}
    if "--out" in rest:
        i = rest.index("--out")
        out = rest[i + 1]
        del rest[i:i + 2]
    default = {"say": "text", "ask": "text", "type": "text", "press": "keys",
               "open_url": "url", "confirm": "question"}.get(cmd)
    for part in rest:
        key, eq, value = part.partition("=")
        if not eq or key not in OPTIONS:
            if not default:
                sys.exit(f"I don't understand '{part}'. Use name=value, such as x=400.")
            key, value = default, part
        args[key] = int(value) if key in NUMBERS else json.loads(value) if key in ("marks", "steps", "tasks") else value
    try:
        reply = call(cmd, **args)
    except RuntimeError as e:
        sys.exit(str(e))
    if out and reply.get("image"):
        with open(out, "wb") as f:
            f.write(base64.b64decode(reply["image"]))
    print(reply["text"])
    sys.exit(0 if reply["ok"] else 1)


if __name__ == "__main__":
    main(sys.argv[1:])
