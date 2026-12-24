"""What Claude can do on the screen. The user's own mouse always wins."""
import base64
import io
import json
import secrets
import socketserver
import threading
import time
import webbrowser

import numpy as np
from PIL import Image

import marks as marks_mod
from link import LINK
from system import win

CHANGES = {"click", "type", "press", "scroll", "drag", "open_url", "steps"}  # after these, marks would point at the wrong things
MAX_WIDTH = 1440  # screenshots are scaled down to this before Claude sees them


class Stopped(Exception):
    pass


class TookOver(Exception):
    pass


class Hands:
    def __init__(self, ui):
        self.ui = ui
        self.lock = threading.Lock()          # one action at a time
        self.mouse_lock = threading.Lock()
        self.epoch = 0                        # goes up each time the user presses stop
        self.doing = 0                        # the epoch of the latest action; an older one is only winding down
        self.expected = win.cursor_pos()      # where the pointer is if nobody touched it
        self.user_moved = 0.0
        self.sent_esc = 0.0
        self.actions = {n: getattr(self, "do_" + n) for n in (
            "screenshot", "click", "type", "press", "scroll", "drag", "point", "guide", "open_url", "confirm", "say", "ask", "steps",
            "captions")}
        self.now = None                       # the action being done
        self.quiet = False                    # in the middle of several steps: only the last one needs a picture
        self.shown = {}                       # by screen, the picture Claude saw last
        threading.Thread(target=self._watch_mouse, daemon=True).start()

    # -- the user's mouse
    def _watch_mouse(self):
        while True:
            with self.mouse_lock:
                pos = win.cursor_pos()
                if abs(pos[0] - self.expected[0]) + abs(pos[1] - self.expected[1]) > 3:
                    self.user_moved = time.monotonic()
                    self.expected = pos
            time.sleep(0.02)

    def _place(self, x, y):
        with self.mouse_lock:
            self.expected = win.place(x, y)

    def _check(self, epoch):
        if epoch != self.epoch:
            raise Stopped

    def _yield_to_user(self, epoch):
        """Waits while the user is using the mouse. After a longer takeover the plan is out of date."""
        start = time.monotonic()
        told = False
        while time.monotonic() - self.user_moved < 0.7:
            self._check(epoch)
            if not told and time.monotonic() - start > 0.4:
                self.ui.post("caption", "You have the mouse. I'll wait.")
                told = True
            time.sleep(0.03)
        if time.monotonic() - start > 2:
            raise TookOver
        self._check(epoch)

    def _sleep(self, seconds, epoch):
        end = time.monotonic() + seconds
        while (left := end - time.monotonic()) > 0:
            self._check(epoch)
            time.sleep(min(left, 0.05))

    def _settle(self, epoch, screen, before, most=0.9, calm=0.18):
        """Waits until the screen has reacted and then stopped changing, so that quick steps don't wait like slow ones."""
        self._sleep(0.08, epoch)
        end, last, calm_since = time.monotonic() + most, None, 0.0
        while time.monotonic() < end:
            self._check(epoch)
            now = self._glance(screen)
            if last is None or self._differs(now, last):
                calm_since = time.monotonic()
            elif time.monotonic() - calm_since > calm and self._differs(now, before):
                return
            last = now
            time.sleep(0.03)

    def _glance(self, screen):
        """A sprinkling of the screen's pixels, without Bloom's own."""
        mon, _ = self._screen(screen)
        win.hide_from_capture(self.ui.hwnds, True)
        return win.glance_at(mon)

    @staticmethod
    def _differs(a, b):
        return a.shape != b.shape or float(np.mean(np.abs(a - b) > 12)) > 0.0006  # a blinking text cursor is less

    # -- helpers
    def _screens(self):
        return sorted(win.screens(), key=lambda r: (r["left"], r["top"]) != (0, 0))  # main screen first

    def _screen(self, n):
        mons = self._screens()
        if not 1 <= n <= len(mons):
            raise ValueError(f"There are {len(mons)} screens; {n} isn't one of them.")
        return mons[n - 1], len(mons)

    def _to_pixels(self, x, y, screen):
        mon, _ = self._screen(screen)
        k = max(1, mon["width"] / MAX_WIDTH)
        px, py = mon["left"] + round(x * k), mon["top"] + round(y * k)
        if not (mon["left"] <= px < mon["left"] + mon["width"] and mon["top"] <= py < mon["top"] + mon["height"]):
            raise ValueError(f"({x}, {y}) is outside the screenshot.")
        return px, py

    def _look(self, screen, text="Done.", always=False):
        """always: send the picture even if it is the one Claude has just seen."""
        if self.quiet:
            return {"ok": True, "text": text}
        mon, count = self._screen(screen)
        win.hide_from_capture(self.ui.hwnds, True)
        try:
            img = win.picture_of(mon)
        finally:
            win.hide_from_capture(self.ui.hwnds, False)
        # what Claude measures in the picture has to match _to_pixels, whatever size the picture arrived in
        wide = min(MAX_WIDTH, mon["width"])
        if img.width != wide:
            img = img.resize((wide, round(mon["height"] * wide / mon["width"])), Image.LANCZOS)
        small = np.asarray(img.convert("L"), np.int16)
        old, self.shown[screen] = self.shown.get(screen), small
        if not always and old is not None and old.shape == small.shape and np.count_nonzero(np.abs(small - old) > 10) < 40:
            return {"ok": True, "text": f"{text} Screen {screen} looks exactly the same as in your latest screenshot of it."}
        buf = io.BytesIO()
        img.save(buf, "JPEG", quality=85)
        return {"ok": True, "image": base64.b64encode(buf.getvalue()).decode(),
                "text": f"{text} Screen {screen} of {count}, {img.width}x{img.height}."}

    def _glide(self, x, y, epoch):
        arrived = self.ui.glide(x, y)
        while not arrived.wait(0.03):
            self._check(epoch)
        self._yield_to_user(epoch)

    # -- actions
    def run(self, cmd, args):
        if cmd in ("show", "minimise", "quit"):  # for the icon in Claude; it never waits for what Claude is doing
            self.ui.post("window", cmd)
            return {"ok": True, "text": "Done."}
        if cmd == "hello":  # is Bloom open?
            return {"ok": True, "text": "Bloom is open."}
        if cmd not in self.actions:
            return {"ok": False, "text": f"Unknown command {cmd}"}
        if why := win.blocked(cmd):
            return {"ok": False, "text": why}
        epoch = self.epoch
        with self.lock:
            self.doing = epoch
            try:
                self._check(epoch)
                if args.get("caption"):
                    self.ui.post("caption", args["caption"])
                args.pop("caption", None)
                if cmd in CHANGES:
                    self.ui.post("marks", None)
                self.now = cmd
                return self.actions[cmd](epoch, **args)
            except Stopped:
                return {"ok": False, "text": "The user pressed stop. Don't do anything else."}
            except TookOver:
                self.quiet = False
                return self._look(args.get("screen", 1),
                                  "The user took over the mouse, so this action was NOT done. Here is the screen now.", True)
            except (ValueError, TypeError, KeyError, RuntimeError) as e:
                return {"ok": False, "text": str(e)}
            finally:
                self.now, self.quiet = None, False

    def do_screenshot(self, epoch, screen=1, wait=0):
        if wait:  # once something has changed and come to rest, there is no need to wait any longer
            self._settle(epoch, screen, self._glance(screen), min(wait, 10), 0.5)
        return self._look(screen, "Here is the screen.", True)

    def do_steps(self, epoch, steps):
        """Several actions in a row, with one picture at the end. It stops at the first one that doesn't work."""
        if not isinstance(steps, list) or not 1 <= len(steps) <= 12:
            raise ValueError("steps must be a list of 1 to 12.")
        screen = 1
        for i, step in enumerate(steps, 1):
            args = dict(step) if isinstance(step, dict) else {}
            name, caption = args.pop("do", None), args.pop("caption", None)
            self._check(epoch)
            screen = args.get("screen", 1)
            if caption:
                self.ui.post("caption", caption)
            self.now, self.quiet = "screenshot" if name == "wait" else name, True
            try:
                if name == "wait":
                    self._settle(epoch, screen, self._glance(screen), min(float(args.get("seconds", 1)), 10), 0.4)
                elif name in ("click", "type", "press", "scroll", "drag", "open_url"):
                    self.actions[name](epoch, **args)
                else:
                    raise ValueError("do must be click, type, press, scroll, drag, open_url or wait.")
            except (ValueError, TypeError, KeyError, RuntimeError) as e:
                self.quiet = False
                screen = screen if screen in range(1, len(self._screens()) + 1) else 1
                return {**self._look(screen, f"Step {i} didn't work: {e} The steps after it were not done.", True), "ok": False}
        self.quiet = False
        return self._look(screen, f"All {len(steps)} steps were done.")

    def do_captions(self, epoch, size=None, place=None, x=None, y=None, screen=1):
        if size is None and place is None and x is None:
            raise ValueError("Give a size, a place, or x and y.")
        spot = self._to_pixels(x, y, screen) if x is not None and y is not None else None
        return {"ok": True, "text": self.ui.change_captions(size, spot or place)}

    def do_click(self, epoch, x, y, screen=1, button="left", count=1):
        px, py = self._to_pixels(x, y, screen)
        self._glide(px, py, epoch)
        before = self._glance(screen)
        with self.ui.out_of_the_way(px, py):
            self._place(px, py)
            self.ui.post("ripple")
            time.sleep(0.04)
            win.click(button, count)
            time.sleep(0.05)
        self._settle(epoch, screen, before)
        return self._look(screen)

    def do_drag(self, epoch, x, y, to_x, to_y, screen=1):
        a, b = self._to_pixels(x, y, screen), self._to_pixels(to_x, to_y, screen)
        self._glide(*a, epoch)
        self._place(*a)
        win.hold_button(True)
        try:
            for i in range(1, 41):
                self._check(epoch)
                t = i / 40
                p = [a[k] + (b[k] - a[k]) * t * t * (3 - 2 * t) for k in (0, 1)]
                self._place(*p)
                self.ui.post("jump", tuple(p))
                time.sleep(0.012)
        finally:
            win.hold_button(False)
        self._sleep(0.3, epoch)
        return self._look(screen)

    def do_scroll(self, epoch, x, y, amount, screen=1):
        px, py = self._to_pixels(x, y, screen)
        self._glide(px, py, epoch)
        self._place(px, py)
        amount, before = max(-50, min(50, amount)), self._glance(screen)
        for _ in range(abs(amount)):
            self._check(epoch)
            win.wheel(amount > 0)
            time.sleep(0.015)
        self._settle(epoch, screen, before)
        return self._look(screen)

    def do_type(self, epoch, text, screen=1):
        self._yield_to_user(epoch)
        self.ui.give_focus_back()
        for ch in text.replace("\r\n", "\n"):
            self._check(epoch)
            win.type_char(ch)
            time.sleep(0.004)
        self._sleep(0.15, epoch)
        return self._look(screen)

    def do_press(self, epoch, keys, screen=1):
        self._yield_to_user(epoch)
        self.ui.give_focus_back()
        if "esc" in keys.lower():
            self.sent_esc = time.monotonic()
        before = self._glance(screen)
        win.press(keys)
        self._settle(epoch, screen, before)
        return self._look(screen)

    def do_point(self, epoch, x, y, screen=1):
        self._glide(*self._to_pixels(x, y, screen), epoch)
        for _ in range(3):
            self.ui.post("ripple")
            self._sleep(0.6, epoch)
        return {"ok": True, "text": "Shown."}

    def do_guide(self, epoch, marks, screen=1, seconds=20):
        """Draws arrows, lines, boxes and numbered steps. They go away by themselves."""
        if not isinstance(marks, list) or not 1 <= len(marks) <= marks_mod.MOST:
            raise ValueError(f"marks must be a list of 1 to {marks_mod.MOST}.")
        out, step = [], 0
        for m in marks:
            if not isinstance(m, dict) or m.get("kind") not in marks_mod.KINDS:
                raise ValueError(f"Each mark needs a kind: {', '.join(marks_mod.KINDS)}.")
            n = m.get("screen", screen)
            mon, _ = self._screen(n)
            at, to = self._to_pixels(m["x"], m["y"], n), None
            if m.get("to_x") is not None and m.get("to_y") is not None:
                to = self._to_pixels(m["to_x"], m["to_y"], n)
            elif m["kind"] in ("line", "box"):
                raise ValueError(f"A {m['kind']} needs to_x and to_y.")
            if m["kind"] == "arrow" and m.get("from_x") is not None and m.get("from_y") is not None:
                to = self._to_pixels(m["from_x"], m["from_y"], n)
            if m["kind"] == "step":
                step = int(m.get("number") or step + 1)
                if not 1 <= step <= 99:
                    raise ValueError("Step numbers go from 1 to 99.")
            out.append({"kind": m["kind"], "at": at, "to": to, "number": step, "label": str(m.get("label") or "")[:60],
                        "screen": (mon["left"], mon["top"], mon["left"] + mon["width"], mon["top"] + mon["height"]),
                        "k": win.scale_of(mon)})
        seconds = max(2, min(60, float(seconds)))
        self._check(epoch)
        self.ui.post("marks", (out, seconds))
        return {"ok": True, "text": f"Shown for {seconds:g} seconds. The marks also go away when you click, type or scroll, and "
                                    "they never appear in your screenshots."}

    def do_open_url(self, epoch, url, screen=1):
        if not url.lower().startswith(("https://", "http://")):
            raise ValueError("Only http and https addresses can be opened.")
        before = self._glance(screen)
        webbrowser.open(url)
        self._settle(epoch, screen, before, 3.5, 0.5)
        return self._look(screen)

    def do_confirm(self, epoch, question):
        answer = self.ui.ask(question)
        end = time.monotonic() + 300
        try:
            while not answer.done.wait(0.1):
                self._check(epoch)
                if time.monotonic() > end:
                    return {"ok": True, "text": "No answer after five minutes. Treat that as a no."}
        finally:
            self.ui.post("ask_done", answer)
        return {"ok": True, "text": "The user said yes. Go ahead with exactly that."
                if answer.yes else "The user said no. Don't do it."}

    def do_say(self, epoch, text):
        self.ui.post("caption", text)
        return {"ok": True, "text": "Shown."}

    def do_ask(self, epoch, text):
        self.ui.post("submit", text)
        return {"ok": True, "text": "Sent to Claude."}


def serve(hands):
    """Local connection for the MCP server and bloomctl. A random token keeps other programs out."""
    token = secrets.token_hex(24)

    class Handler(socketserver.StreamRequestHandler):
        def handle(self):
            try:
                req = json.loads(self.rfile.readline(1_000_000))
                if not secrets.compare_digest(str(req.get("token")), token):
                    return
                out = hands.run(req["cmd"], req.get("args") or {})
                self.wfile.write(json.dumps(out).encode() + b"\n")
            except (ValueError, KeyError, AttributeError, OSError):
                pass

    class Server(socketserver.ThreadingTCPServer):
        daemon_threads = True

    srv = Server(("127.0.0.1", 0), Handler)
    LINK.write_text(json.dumps({"port": srv.server_address[1], "token": token}), "utf-8")
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv
