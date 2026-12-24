"""What Claude can do on the screen. The user's own mouse always wins."""
import base64
import contextlib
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
DOING = {"screenshot": "Looking", "click": "Clicking", "type": "Typing", "press": "Pressing keys", "scroll": "Scrolling",
         "drag": "Dragging", "point": "Showing you", "guide": "Showing you", "captions": "Changing captions", "open_url": "Opening a page",
         "confirm": "Waiting for you"}      # what an action is called on the screen
MAX_WIDTH = 1440  # screenshots are scaled down to this before Claude sees them


class Stopped(Exception):
    pass


class TookOver(Exception):
    pass


class Moved(Exception):
    """Another agent changed what this one was about to click on."""


class Desk:
    """What all agents share: the user's one mouse, keyboard and screen. Only the one whose turn it is may use them."""

    def __init__(self):
        self.turn = threading.Lock()
        self.last = None                      # whose hands had the latest turn
        self.crowded = False                  # there is more than one agent
        self.before = set()                   # the windows that were there when the agents started
        self.owners = {}                      # window: the hands that work in it
        self.asking = threading.Lock()        # one question to the user at a time
        self.mouse_lock = threading.Lock()
        self.expected = win.cursor_pos()      # where the pointer is if nobody touched it
        self.user_moved = 0.0
        self.sent_esc = 0.0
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

    def place(self, x, y):
        with self.mouse_lock:
            self.expected = win.place(x, y)

    def gather(self):
        """The first agents are about to start."""
        self.before, self.owners, self.crowded = win.windows(), {}, True

    def leave(self, hands):
        self.owners = {window: owner for window, owner in self.owners.items() if owner is not hands}


class Hands:
    def __init__(self, ui, desk=None, screen=1, place=None):
        """screen: the one it works on unless it says otherwise. place: the part of it (left, top, right, bottom) for its windows."""
        self.ui, self.desk, self.screen, self.place = ui, desk or Desk(), screen, place
        self.lock = threading.Lock()          # one action at a time
        self.mine = False                     # it is this one's turn
        self.waiting = False                  # another agent has the turn
        self.window = self.root = None        # the window it works in, and the one that belongs to if it is a dialog
        self.unsure = False                   # the keyboard may be in another agent's window
        self.used = self.launching = False    # it touched something this turn; an app is on its way
        self.menu = False                     # it opened Start or Spotlight, to open an app from there
        self.epoch = 0                        # goes up each time the user presses stop
        self.doing = 0                        # the epoch of the latest action; an older one is only winding down
        self.actions = {n: getattr(self, "do_" + n) for n in (
            "screenshot", "click", "type", "press", "scroll", "drag", "point", "guide", "open_url", "confirm", "say", "ask", "steps",
            "captions", "swarm", "stop_agents")}
        self.now = None                       # the action being done
        self.quiet = False                    # in the middle of several steps: only the last one needs a picture
        self.shown = {}                       # by screen, the picture Claude saw last

    # -- taking turns
    @contextlib.contextmanager
    def _turn(self, epoch, screen=1, spot=None):
        """The real mouse, keyboard and screen, for one action or one row of steps. Its own window is in front by then.
        spot: where it is about to click. If another agent changed that part of the screen, nothing is clicked."""
        if self.mine:
            yield
            return
        desk = self.desk
        try:
            while not desk.turn.acquire(timeout=0.05):
                self.waiting = True
                self._check(epoch)
        finally:
            self.waiting = False
        self.mine, self.used = True, False
        try:
            self._check(epoch)
            if desk.last not in (None, self):
                self._yield_to_user(epoch)
                window = next((h for h in (self.window, self.root) if win.alive(h)), None)
                self.unsure = not window or desk.last.root == self.root
                if window and win.front() != window:
                    win.bring_front(window)
                    self._sleep(0.2, epoch)
                if spot and not self._as_i_saw(screen, spot):
                    raise Moved
            desk.last = self
            yield
        finally:
            try:
                self._keep_window(epoch)
            finally:
                self.mine = False
                desk.turn.release()

    def _keep_window(self, epoch):
        """Remembers which window it works in, and puts a new one in its own part of the screen."""
        desk = self.desk
        if not desk.crowded or not self.used:
            return
        end = time.monotonic() + (3 if self.launching else 0)
        while True:
            now = win.front()
            theirs = not now or now in self.ui.hwnds or win.is_shell(now)
            root = None if theirs else win.root_of(now)
            if desk.before is None:     # only apps are told apart here
                if root:
                    self.window = self.root = root
                return
            new = root and root not in desk.before and root not in desk.owners
            if new or root and desk.owners.get(root) is self:
                break
            if time.monotonic() > end or epoch != self.epoch:
                if self.launching and root and root not in desk.owners:
                    break                   # an app that was open already came to the front
                self.launching = False
                return
            time.sleep(0.05)
        self.window, self.root, self.launching = now, root, False
        desk.owners[root] = self
        if new:
            if self.place and win.put_window(root, self.place):
                time.sleep(0.25)

    def _claim(self, x, y):
        """Called just before a click: whose window is it?"""
        if not self.desk.crowded:
            return
        root = win.window_at(x, y)
        if not root or root in self.ui.hwnds or win.is_shell(root):
            return
        owner = self.desk.owners.setdefault(root, self)
        if owner is not self:
            raise RuntimeError(f"That window belongs to another agent, {owner.ui.name}, so nothing was clicked. Open a window of your own.")
        self.window = self.root = root

    def _as_i_saw(self, screen, spot):
        """Whether the screen around a spot still looks like the last picture this agent was given."""
        old = self.shown.get(screen)
        if old is None:
            return False
        mon, _ = self._screen(screen)
        new = np.asarray(self._shot(mon).convert("L"), np.int16)
        k = max(1, mon["width"] / MAX_WIDTH)
        x, y = round((spot[0] - mon["left"]) / k), round((spot[1] - mon["top"]) / k)
        part = np.s_[max(0, y - 22):y + 22, max(0, x - 60):x + 60]
        return old.shape == new.shape and float(np.mean(np.abs(old[part] - new[part]) > 25)) < 0.12

    def _keyboard(self):
        if self.unsure and self.desk.crowded:
            raise RuntimeError("Another agent used the keyboard in between, so nothing was typed. Click where it should go, or open your "
                               "app, and type in the same steps call.")

    def _place(self, x, y):
        self.used, self.unsure = True, False
        self.desk.place(x, y)

    def _check(self, epoch):
        if epoch != self.epoch:
            raise Stopped

    def _yield_to_user(self, epoch):
        """Waits while the user is using the mouse. After a longer takeover the plan is out of date."""
        start = time.monotonic()
        told = False
        while time.monotonic() - self.desk.user_moved < 0.7:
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

    def _shot(self, mon):
        """The screen without Bloom's own windows, in the size that Claude sees."""
        win.hide_from_capture(self.ui.hwnds, True)
        try:
            img = win.picture_of(mon)
        finally:
            win.hide_from_capture(self.ui.hwnds, False)
        # what Claude measures in the picture has to match _to_pixels, whatever size the picture arrived in
        wide = min(MAX_WIDTH, mon["width"])
        if img.width != wide:
            img = img.resize((wide, round(mon["height"] * wide / mon["width"])), Image.LANCZOS)
        return img

    def _look(self, screen, text="Done.", always=False):
        """always: send the picture even if it is the one Claude has just seen."""
        if self.quiet:
            return {"ok": True, "text": text}
        self._keep_window(self.epoch)
        mon, count = self._screen(screen)
        img = self._shot(mon)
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
                if self.screen != 1 and cmd not in ("confirm", "say", "ask"):
                    args.setdefault("screen", self.screen)
                return self.actions[cmd](epoch, **args)
            except Stopped:
                return {"ok": False, "text": "The user pressed stop. Don't do anything else."}
            except TookOver:
                return self._not_done(epoch, args, "The user took over the mouse, so this action was NOT done. Here is the screen now.")
            except Moved:
                return self._not_done(epoch, args, "Another agent changed this part of the screen, so this was NOT done. Here is the screen now.")
            except (ValueError, TypeError, KeyError, RuntimeError) as e:
                return {"ok": False, "text": str(e)}
            finally:
                self.now, self.quiet = None, False

    def _not_done(self, epoch, args, why):
        self.quiet = False
        try:
            with self._turn(epoch):
                return self._look(args.get("screen", self.screen), why, True)
        except (Stopped, TookOver, ValueError):
            return {"ok": False, "text": why.partition(" Here is")[0]}

    def do_screenshot(self, epoch, screen=1, wait=0):
        if wait and self.desk.crowded:
            self._sleep(min(wait, 10), epoch)     # the others can go on meanwhile
            wait = 0
        with self._turn(epoch):
            if wait:  # once something has changed and come to rest, there is no need to wait any longer
                self._settle(epoch, screen, self._glance(screen), min(wait, 10), 0.5)
            return self._look(screen, "Here is the screen.", True)

    def do_steps(self, epoch, steps, screen=1):
        """Several actions in a row, with one picture at the end. It stops at the first one that doesn't work."""
        if not isinstance(steps, list) or not 1 <= len(steps) <= 12:
            raise ValueError("steps must be a list of 1 to 12.")
        steps = [{"screen": screen, **s} if isinstance(s, dict) else s for s in steps]
        first, spot = steps[0], None
        if isinstance(first, dict) and "x" in first and "y" in first:
            screen = first["screen"]
            spot = self._to_pixels(first["x"], first["y"], screen)
        with self._turn(epoch, screen, spot):
            return self._steps(epoch, steps, screen)

    def _steps(self, epoch, steps, screen):
        for i, step in enumerate(steps, 1):
            args = dict(step) if isinstance(step, dict) else {}
            name, caption = args.pop("do", None), args.pop("caption", None)
            self._check(epoch)
            screen = args.get("screen", screen)
            if caption:
                self.ui.post("caption", caption)
            self.now, self.quiet = "screenshot" if name == "wait" else name, True
            try:
                if name == "wait":
                    self._settle(epoch, screen, self._glance(screen), min(float(args.get("seconds", 1)), 4 if self.desk.crowded else 10), 0.4)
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
        with self._turn(epoch, screen, (px, py)):
            before = self._glance(screen)
            with self.ui.out_of_the_way(px, py):
                self._claim(px, py)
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
        with self._turn(epoch, screen, a):
            self._claim(*a)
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
        with self._turn(epoch, screen, (px, py)):
            self._claim(px, py)
            self._place(px, py)
            amount, before = max(-50, min(50, amount)), self._glance(screen)
            for _ in range(abs(amount)):
                self._check(epoch)
                win.wheel(amount > 0)
                time.sleep(0.015)
            self._settle(epoch, screen, before)
            return self._look(screen)

    def do_type(self, epoch, text, screen=1):
        with self._turn(epoch):
            self._yield_to_user(epoch)
            self._keyboard()
            self.ui.give_focus_back()
            self.used = True
            for ch in text.replace("\r\n", "\n"):
                self._check(epoch)
                win.type_char(ch)
                time.sleep(0.004)
            if self.menu and text.endswith("\n"):
                self.launching, self.menu = True, False
            self._sleep(0.15, epoch)
            return self._look(screen)

    def do_press(self, epoch, keys, screen=1):
        with self._turn(epoch):
            self._yield_to_user(epoch)
            if keys.lower().replace(" ", "") in ("win", "win+r", "win+s", "cmd+space"):
                self.unsure, self.menu = False, True    # that has the keyboard wherever it was
            self._keyboard()
            self.ui.give_focus_back()
            self.used = True
            if "+n" in keys.lower() or self.menu and keys.lower() in ("enter", "return"):
                self.launching, self.menu = True, False
            if "esc" in keys.lower():
                self.desk.sent_esc = time.monotonic()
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
        with self._turn(epoch):
            before = self._glance(screen)
            self.used, self.unsure, self.launching = True, False, True
            if not self.desk.crowded or not win.open_window(url):
                webbrowser.open(url)
            self._settle(epoch, screen, before, 3.5, 0.5)
            return self._look(screen)

    def do_confirm(self, epoch, question):
        while not self.desk.asking.acquire(timeout=0.1):    # another agent is asking something
            self._check(epoch)
        try:
            return self._confirm(epoch, question)
        finally:
            self.desk.asking.release()

    def _confirm(self, epoch, question):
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

    def do_swarm(self, epoch, tasks):
        if not isinstance(tasks, list) or not tasks or not all(isinstance(t, str) and t.strip() for t in tasks):
            raise ValueError("tasks must be a list with a text for each agent.")
        names = self.ui.start_crew(tasks)
        return {"ok": True, "text": "Started: " + "; ".join(f"{n}: {t[:60]}" for n, t in zip(names, tasks)) + ". They are at work now, and the "
                                    "user sees them by their hats. Don't do any of it yourself. Say one short sentence and end your turn."}

    def do_stop_agents(self, epoch, who):
        return {"ok": True, "text": self.ui.stop_agents(who)}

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
                theirs = hands.ui.hands_of(req["agent"]) if req.get("agent") else hands
                out = theirs.run(req["cmd"], req.get("args") or {}) if theirs else \
                    {"ok": False, "text": "The user stopped you. Don't do anything else."}
                self.wfile.write(json.dumps(out).encode() + b"\n")
            except (ValueError, KeyError, AttributeError, OSError):
                pass

    class Server(socketserver.ThreadingTCPServer):
        daemon_threads = True

    srv = Server(("127.0.0.1", 0), Handler)
    LINK.write_text(json.dumps({"port": srv.server_address[1], "token": token}), "utf-8")
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv
