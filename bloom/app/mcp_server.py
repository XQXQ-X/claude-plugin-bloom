"""Gives Claude its hands: an MCP server that passes tool calls to the running Bloom app."""
import json
import sys

import link
from link import call

X = {"type": "integer", "description": "Pixels from the left of the latest screenshot"}
Y = {"type": "integer", "description": "Pixels from the top of the latest screenshot"}
SCREEN = {"type": "integer", "description": "Screen number, 1 is the main one. Default 1."}
CAPTION = {"type": "string", "description": "Two to seven words shown to the user"}


def tool(name, description, props, required=()):
    return {"name": name, "description": description,
            "inputSchema": {"type": "object", "properties": props, "required": list(required)}}


TOOLS = [
    tool("screenshot", "Look at the screen. Set wait to pause first while something loads.",
         {"screen": SCREEN, "wait": {"type": "number", "description": "Seconds to wait first, up to 10"}}),
    tool("click", "Move the cursor to a point and click.",
         {"x": X, "y": Y, "caption": CAPTION, "screen": SCREEN,
          "button": {"type": "string", "enum": ["left", "right", "middle"]},
          "count": {"type": "integer", "enum": [1, 2, 3], "description": "2 for a double click"}},
         ("x", "y", "caption")),
    tool("type", "Type text where the keyboard focus is. A newline presses Enter.",
         {"text": {"type": "string"}, "caption": CAPTION, "screen": SCREEN}, ("text", "caption")),
    tool("press", "Press a key or a shortcut, such as enter, " +
         ("cmd+s or cmd+tab." if sys.platform == "darwin" else "ctrl+s or alt+tab."),
         {"keys": {"type": "string"}, "caption": CAPTION, "screen": SCREEN}, ("keys", "caption")),
    tool("scroll", "Scroll at a point. Positive amounts go down, negative go up.",
         {"x": X, "y": Y, "amount": {"type": "integer", "description": "Wheel notches"},
          "caption": CAPTION, "screen": SCREEN}, ("x", "y", "amount", "caption")),
    tool("drag", "Hold the left button at one point and release it at another.",
         {"x": X, "y": Y, "to_x": X, "to_y": Y, "caption": CAPTION, "screen": SCREEN},
         ("x", "y", "to_x", "to_y", "caption")),
    tool("steps", "Do several actions in one go, in order, with one screenshot at the end. Faster and cheaper than one at a time. "
         "Coordinates are from the latest screenshot, so only click on things that won't have moved.",
         {"steps": {"type": "array", "minItems": 1, "maxItems": 12, "items": {"type": "object", "properties": {
             "do": {"type": "string", "enum": ["click", "type", "press", "scroll", "drag", "open_url", "wait"]},
             "x": X, "y": Y, "to_x": X, "to_y": Y, "text": {"type": "string"}, "keys": {"type": "string"},
             "amount": {"type": "integer"}, "url": {"type": "string"}, "button": {"type": "string", "enum": ["left", "right", "middle"]},
             "count": {"type": "integer", "enum": [1, 2, 3]},
             "seconds": {"type": "number", "description": "For wait: the longest to wait for the screen to change, up to 10"},
             "caption": CAPTION, "screen": SCREEN}, "required": ["do"]}}}, ("steps",)),
    tool("point", "Show the user where something is, without clicking.",
         {"x": X, "y": Y, "caption": CAPTION, "screen": SCREEN}, ("x", "y", "caption")),
    tool("guide", "Draw on the user's screen to show them the way: arrows, lines, boxes and numbered steps. Clicks go through "
         "them, and they clear themselves. Drawing again replaces what was there.",
         {"marks": {"type": "array", "minItems": 1, "maxItems": 12, "items": {"type": "object", "properties": {
             "kind": {"type": "string", "enum": ["arrow", "line", "box", "step"],
                      "description": "arrow points at x, y. step puts a numbered marker at x, y. line goes from x, y to to_x, to_y. "
                                     "box goes around the area between those two corners."},
             "x": X, "y": Y, "to_x": X, "to_y": Y,
             "from_x": {**X, "description": "Where an arrow starts. Leave out from_x and from_y to have Bloom choose."}, "from_y": Y,
             "number": {"type": "integer", "description": "For a step. Default: one more than the step before it."},
             "label": {"type": "string", "description": "Up to about six words beside the mark"},
             "screen": SCREEN}, "required": ["kind", "x", "y"]}},
          "seconds": {"type": "number", "description": "How long they stay, 2 to 60. Default 20."},
          "caption": CAPTION, "screen": SCREEN}, ("marks", "caption")),
    tool("open_url", "Open a web page in the user's browser.",
         {"url": {"type": "string"}, "caption": CAPTION, "screen": SCREEN}, ("url", "caption")),
    tool("captions", "Change how your own captions look from now on, when the user asks for it.",
         {"size": {"type": "string", "enum": ["smaller", "bigger", "small", "medium", "large", "huge"]},
          "place": {"type": "string", "enum": ["cursor", "top", "bottom", "middle", "left", "right", "top left", "top right",
                                               "bottom left", "bottom right"], "description": "cursor is beside your cursor"},
          "x": {**X, "description": "With y, the middle of the captions, for an exact spot instead of a place"}, "y": Y,
          "screen": SCREEN}),
    tool("confirm", "Ask the user to allow one specific action, and wait for the answer.",
         {"question": {"type": "string", "description": "Exactly what will happen, under 90 characters"}},
         ("question",)),
    tool("swarm", "Start several agents that work at the same time, each with its own cursor. Only when the user asks for more than one "
         "agent. Give exactly as many tasks as they asked for agents.",
         {"tasks": {"type": "array", "minItems": 1, "maxItems": 6, "items": {"type": "string"},
                    "description": "One for each agent: its own part of the work, complete in itself. The agents don't see this "
                                   "conversation or each other, so name the app, site, file and details."}}, ("tasks",)),
    tool("stop_agents", "Stop one of the agents you started, or all of them, when the user asks.",
         {"who": {"type": "string", "description": "The agent's name, such as Blue Cap, or all"}}, ("who",)),
]
AGENTS_LACK = {"swarm", "stop_agents", "captions", "guide"}     # only Claude itself has these
NAMES = {t["name"] for t in TOOLS}


def run(name, args):
    if name not in NAMES or link.agent and name in AGENTS_LACK:
        raise RuntimeError(f"No tool called {name}")
    out = call(name, **args)
    content = [{"type": "text", "text": out["text"]}]
    if out.get("image"):
        content.append({"type": "image", "data": out["image"], "mimeType": "image/jpeg"})
    return {"content": content, "isError": not out["ok"]}


def handle(msg):
    method, params = msg.get("method"), msg.get("params") or {}
    if method == "initialize":
        return {"protocolVersion": params.get("protocolVersion", "2025-06-18"),
                "capabilities": {"tools": {}}, "serverInfo": {"name": "bloom", "version": "1.0"}}
    if method == "tools/list":
        return {"tools": [t for t in TOOLS if not link.agent or t["name"] not in AGENTS_LACK]}
    if method == "tools/call":
        try:
            return run(params["name"], params.get("arguments") or {})
        except Exception as e:
            return {"content": [{"type": "text", "text": str(e)}], "isError": True}
    return {} if method == "ping" else None


def main():
    if sys.argv[1:2] == ["--agent"]:
        link.agent = int(sys.argv[2])
    sys.stdin.reconfigure(encoding="utf-8")
    sys.stdout.reconfigure(encoding="utf-8", newline="\n")
    for line in sys.stdin:
        if not line.strip():
            continue
        msg = json.loads(line)
        if "id" not in msg or "method" not in msg:
            continue
        result = handle(msg)
        reply = {"jsonrpc": "2.0", "id": msg["id"]}
        if result is None:
            reply["error"] = {"code": -32601, "message": "Method not found"}
        else:
            reply["result"] = result
        print(json.dumps(reply), flush=True)


if __name__ == "__main__":
    main()
