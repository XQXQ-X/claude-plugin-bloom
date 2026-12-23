"""What Claude can do on the screen. The user's own mouse always wins."""
import base64
import io
import json
import secrets
import socketserver
import threading
import time
import webbrowser

import mss
import numpy as np
from PIL import Image

import win
from link import LINK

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
            "screenshot", "click", "type", "press", "scroll", "drag", "point", "open_url", "confirm", "say", "ask")}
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
            win.u32.SetCursorPos(int(x), int(y))
            self.expected = win.cursor_pos()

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

    def _settle(self, epoch, screen, before, most=1.3):
        """Waits until the screen has reacted and then stopped changing, so that quick steps don't wait like slow ones."""
        self._sleep(0.12, epoch)
        end, last, calm_since = time.monotonic() + most, None, 0.0
        while time.monotonic() < end:
            self._check(epoch)
            now = self._glance(screen)
            if last is None or self._differs(now, last):
                calm_since = time.monotonic()
            elif time.monotonic() - calm_since > 0.25 and self._differs(now, before):
                return
            last = now
            time.sleep(0.03)

    def _glance(self, screen):
        """A sprinkling of the screen's pixels, without Bloom's own."""
        mon, _ = self._screen(screen)
        win.hide_from_capture(self.ui.hwnds, True)
        with mss.MSS() as m:
            return np.frombuffer(m.grab(mon).bgra, np.uint8)[::101].astype(np.int16)

    @staticmethod
    def _differs(a, b):
        return a.shape != b.shape or float(np.mean(np.abs(a - b) > 12)) > 0.0006  # a blinking text cursor is less

    # -- helpers
    def _screens(self):
        with mss.MSS() as m:
            mons = m.monitors[1:]
        return sorted(mons, key=lambda r: (r["left"], r["top"]) != (0, 0))  # main screen first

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

    def _look(self, screen, text="Done."):
        mon, count = self._screen(screen)
        win.hide_from_capture(self.ui.hwnds, True)
        try:
            with mss.MSS() as m:
                shot = m.grab(mon)
        finally:
            win.hide_from_capture(self.ui.hwnds, False)
        img = Image.frombytes("RGB", shot.size, shot.bgra, "raw", "BGRX")
        if img.width > MAX_WIDTH:
            img = img.resize((MAX_WIDTH, round(img.height * MAX_WIDTH / img.width)), Image.LANCZOS)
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
        if cmd not in self.actions:
            return {"ok": False, "text": f"Unknown command {cmd}"}
        epoch = self.epoch
        with self.lock:
            self.doing = epoch
            try:
                self._check(epoch)
                if args.get("caption"):
                    self.ui.post("caption", args["caption"])
                args.pop("caption", None)
                return self.actions[cmd](epoch, **args)
            except Stopped:
                return {"ok": False, "text": "The user pressed stop. Don't do anything else."}
            except TookOver:
                return self._look(args.get("screen", 1),
                                  "The user took over the mouse, so this action was NOT done. Here is the screen now.")
            except (ValueError, TypeError, KeyError, RuntimeError) as e:
                return {"ok": False, "text": str(e)}

    def do_screenshot(self, epoch, screen=1, wait=0):
        self._sleep(min(wait, 10), epoch)
        return self._look(screen, "Here is the screen.")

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
        win.mouse(0x2)
        try:
            for i in range(1, 41):
                self._check(epoch)
                t = i / 40
                p = [a[k] + (b[k] - a[k]) * t * t * (3 - 2 * t) for k in (0, 1)]
                self._place(*p)
                self.ui.post("jump", tuple(p))
                time.sleep(0.012)
        finally:
            win.mouse(0x4)
        self._sleep(0.5, epoch)
        return self._look(screen)

    def do_scroll(self, epoch, x, y, amount, screen=1):
        px, py = self._to_pixels(x, y, screen)
        self._glide(px, py, epoch)
        self._place(px, py)
        amount = max(-50, min(50, amount))
        for _ in range(abs(amount)):
            self._check(epoch)
            win.mouse(0x800, -120 if amount > 0 else 120)
            time.sleep(0.03)
        self._sleep(0.5, epoch)
        return self._look(screen)

    def do_type(self, epoch, text, screen=1):
        self._yield_to_user(epoch)
        self.ui.give_focus_back()
        for ch in text.replace("\r\n", "\n"):
            self._check(epoch)
            win.type_char(ch)
            time.sleep(0.006)
        self._sleep(0.3, epoch)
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

    def do_open_url(self, epoch, url, screen=1):
        if not url.lower().startswith(("https://", "http://")):
            raise ValueError("Only http and https addresses can be opened.")
        webbrowser.open(url)
        self._sleep(2.5, epoch)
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
