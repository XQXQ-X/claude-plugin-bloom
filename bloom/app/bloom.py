"""Bloom: Claude with its own cursor on your screen."""
import collections
import contextlib
import math
import os
import queue
import re
import threading
import time
import traceback

from PIL import Image

from system import MAC, win  # before any window exists: sets real-pixel mode
import art
import brain as brain_mod
import keys
import link
import models
from art import S, px
from hands import Hands, serve
from voice import Voice

if MAC:
    import mac_tk as tk
    from mac import MENU, OPEN, Shield, Tray
    WHERE = "in the menu bar"
else:
    import tkinter as tk
    from shield import Shield
    from tray import MENU, OPEN, Tray
    WHERE = "beside the clock"

PLACEHOLDER = "Ask Claude to do something"
TICK = 0.045  # seconds for each bar of the sound meter
TAP = 0.3     # letting go of the push-to-talk key sooner than this was only a tap
TAIL = 0.2    # people let go a moment before their last word ends
TURN = 1.0    # seconds for the loading flower to go round once


def hexcolor(c):
    return "#%02x%02x%02x" % tuple(c)


class Answer:
    def __init__(self, question):
        self.question, self.yes, self.done = question, False, threading.Event()


class Cursor:
    """Claude's cursor. It sets off fast, lands softly, leans into its movement, and floats a little while it waits."""

    def __init__(self):
        self.layer = win.Layer((px(art.BOX),) * 2)
        self.pos = None                      # where the tip belongs
        self.path = None
        self.alpha = 0.0
        self.lean = self.lean_speed = 0.0    # in degrees
        self.speed = (0.0, 0.0)
        self.calm = 0.0                      # 0 while moving, 1 when it has settled and may float
        self.before = None
        self.ripple_at = None
        self.last = None

    def go(self, x, y, start, arrived, speed):
        if self.pos is None or self.alpha < 0.05:
            self.pos = start
        self.pos = self.before = tuple(p + d for p, d in zip(self.pos, self.drift()))
        self.calm = 0.0
        (x0, y0), dist = self.pos, math.hypot(x - self.pos[0], y - self.pos[1])
        bend = min(64 * S, dist * 0.11)
        nx, ny = (-(y - y0) / dist, (x - x0) / dist) if dist else (0, 0)
        if ny > 0:
            nx, ny = -nx, -ny  # the arc of a hand: over the top
        mid = ((x0 + x) / 2 + nx * bend, (y0 + y) / 2 + ny * bend)
        length = (0.17 + 0.078 * math.log2(1 + dist / (60 * S))) / max(0.2, speed)
        self.path = (time.monotonic(), length, (x0, y0), mid, (x, y), arrived)

    def halt(self):
        if self.path:
            self.path[5].set()
            self.path = None

    def drift(self):
        t, k = time.monotonic(), 2.4 * S * self.calm
        return math.sin(t * 1.3) * k, math.sin(t * 1.9 + 1) * k

    def step(self, dt, want, thinking, load):
        """load: how far round the loading flower is, or None when Bloom isn't working."""
        self.alpha += max(-dt / 0.35, min(dt / 0.12, want - self.alpha))
        if self.path:
            t0, length, a, b, c, arrived = self.path
            t = min(1, (time.monotonic() - t0) / length)
            e = 1 - (1 - t) ** 4 * (1 + 4 * t)  # fastest a quarter of the way in, then a long soft landing
            self.pos = tuple((1 - e) ** 2 * a[i] + 2 * (1 - e) * e * b[i] + e * e * c[i] for i in (0, 1))
            if t >= 0.9:
                arrived.set()  # within half a pixel: the click needn't wait for the rest
            if t >= 1:
                self.pos, self.path = c, None
        if self.alpha <= 0.01 or not self.pos:
            self.layer.hide()
            self.last = self.before = None
            self.lean = self.lean_speed = self.calm = 0.0
            return

        # lean: the tip leads and the tail follows, then swings back past the middle when it lands
        old = self.before or self.pos
        self.before = self.pos
        k = min(1, dt * 30)
        self.speed = tuple(v + ((p - o) / max(dt, 0.001) - v) * k for v, p, o in zip(self.speed, self.pos, old))
        fast = math.hypot(*self.speed) / (2600 * S)
        heading = math.atan2(self.speed[1], self.speed[0]) + math.radians(135)  # at rest the arrow points up and left
        goal = 30 * min(1, fast) * math.sin(heading)
        if thinking:
            goal += 5 * self.calm * math.sin(time.monotonic() * 2.4)
        for _ in range(4):
            self.lean_speed += ((goal - self.lean) * 420 - self.lean_speed * 19) * dt / 4
            self.lean += self.lean_speed * dt / 4
        moving = self.path or fast > 0.02 or self.ripple_at
        self.calm += (0 - self.calm) * min(1, dt * 12) if moving else (1 - self.calm) * min(1, dt * 2.5)

        ripple, press = None, 0
        if self.ripple_at:
            age = time.monotonic() - self.ripple_at
            if age < 0.55:
                ripple = age / 0.55
                press = math.sin(min(1, age / 0.22) * math.pi)
            else:
                self.ripple_at = None
        x, y = (p + d - px(art.TIP) for p, d in zip(self.pos, self.drift()))
        fx, fy = round((x % 1) * 4) / 4, round((y % 1) * 4) / 4
        reach = min(0.16, fast * 0.12)
        stretch = tuple(round(v / (2600 * S) / fast * reach, 2) for v in self.speed) if fast > 0.05 else (0.0, 0.0)
        key = (round(self.lean * 2) / 2, load, round(press, 2), ripple, stretch, (fx, fy))
        if key != self.last:
            self.last = key
            self.layer.picture(art.cursor(*key))
        self.layer.move(math.floor(x), math.floor(y))
        self.layer.fade(self.alpha)


class Captions:
    """Words appear one after another beside the cursor."""

    PACE = 0.085  # seconds between words

    WIDE = px(art.CAP_W + 2 * art.PAD_X)
    TALL = px(art.CAP_LINES * art.LINE + 2 * art.PAD_Y)

    def __init__(self):
        self.layer = win.Layer((self.WIDE + 2 * px(art.CAP_M) + 4, self.TALL + 2 * px(art.CAP_M) + 4))
        self.last = None
        self.text, self.born = "", []
        self.box, self.alpha, self.at = None, 0.0, None
        self.next = self.end = 0.0
        self.live = False

    def set(self, text, live=False):
        self.text, self.born, self.live = clean(text), [], live
        self.next = 0
        self.end = time.monotonic() + 2

    def add(self, more):
        self.text += more

    def showing(self):
        return time.monotonic() < self.end

    def step(self, dt, tip, bounds):
        now = time.monotonic()
        words = clean(self.text).split()
        # the last word may still be arriving
        ready = len(words) - (1 if self.live and words and not self.text[-1:].isspace() else 0)
        if len(self.born) < ready and now >= self.next:
            self.born.append(now)
            self.next = now + self.PACE
        if len(self.born) < ready or self.live:
            self.end = now + 2.2 + min(4, 0.18 * len(words))
        want = 1 if self.born and now < self.end else 0
        self.alpha += max(-dt / 0.3, min(dt / 0.12, want - self.alpha))
        if self.alpha <= 0.01 or not self.born or not tip:
            self.layer.hide()
            self.box = self.at = self.last = None
            return
        lines, first, goal = art.caption_layout(words[:len(self.born)])
        if not self.box:
            self.box = goal
        else:
            k = min(1, dt * 16)
            self.box = tuple(g if abs(g - b) < 1.5 else b + (g - b) * k for b, g in zip(self.box, goal))
        # beside the cursor, on whichever side has room for the widest caption
        left, top, right, bottom = bounds
        flip_x = tip[0] + px(72) + self.WIDE > right
        flip_y = tip[1] + px(40) + self.TALL > bottom
        wd, h = self.layer.size
        x = tip[0] - px(22) + px(art.CAP_M) - wd if flip_x else max(left, tip[0] + px(62) - px(art.CAP_M))
        y = tip[1] - px(20) + px(art.CAP_M) - h if flip_y else max(top, tip[1] + px(30) - px(art.CAP_M))
        k = min(1, dt * 14)
        self.at = (x, y) if not self.at else tuple(a + (g - a) * k for a, g in zip(self.at, (x, y)))
        self.layer.move(*self.at)
        # redraw only while a word is still settling or the box is changing size
        key = (len(self.born), first, tuple(map(round, self.box)), flip_x, flip_y, id(self.born))
        if key != self.last or now - self.born[-1] < 0.8:
            self.last = key
            img = art.caption(lines, first, [now - b for b in self.born], self.box)
            self.layer.picture(img, wd - img.width if flip_x else 0, h - img.height if flip_y else 0)
        self.layer.fade(self.alpha)


def clean(text):
    """Captions are plain words."""
    return re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", re.sub(r"[*`#]+", "", text))


class Bloom:
    def __init__(self):
        self.settings = brain_mod.setup_folder()
        self.inbox = queue.SimpleQueue()
        self.brain = brain_mod.Brain(self.settings, lambda kind, value: self.post("brain", (kind, value)))
        self.cursor, self.captions = Cursor(), Captions()
        self.bar = win.Layer(art.WINDOW)
        self.bar_shown = True
        self.note = win.Layer(art.NOTE)  # shows that Bloom is listening while the bar is minimised
        self.tuck = False       # minimise again once a question has been answered
        self.told = False       # has said where it goes when it is minimised
        self.hover = None
        self.areas = {}
        self.bar_key = None
        self.sending = 0        # requests on their way to Claude
        self.load = self.load_at = None  # how far round the loading flower is, and when it started; None while not working
        self.load_drawn = self.load_spot = self.load_back = None  # the one in the bar: its state, place and background
        self.card = None        # (text, buttons)
        self.need, self.later, self.need_at = None, set(), 0.0  # a permission the system still has to give, and those put off
        self.picking = False    # the model and effort panel is open
        self.shown_card, self.opened = None, 0.0
        self.yielding = False   # clicks go through the bar to what is behind it
        self.bottom = px(art.BAR_M + art.BAR_H + 38)
        self.voice = Voice(brain_mod.APP, lambda kind, text: self.post("voice", (kind, text)))
        self.mic = "off"        # off, starting, on, finishing
        self.mics, self.mic_name, self.deaf = [], "", False
        self.mic_at = self.ear_at = 0.0
        self.said, self.before = "", ""
        self.again = False      # start listening again straight away
        self.after = "edit"     # what to do with the words once they are ready: send, edit or drop
        self.send_at = None     # when what was heard will be sent, unless something happens first
        self.hold = keys.Hold(self.bar.hwnd)
        self.shield = Shield()
        self.holding = False    # the push-to-talk key is down
        self.solo = False       # listening because of that key, so only what is said gets sent, not a draft in the box
        self.wants = False      # the key is down, but the last message is still being written down
        self.hold_at, self.let_go = 0.0, None
        self.choosing = None    # the keys pressed so far for a new push-to-talk key
        self.problem = ""       # why the last one couldn't be used
        self.meter = collections.deque([0.0] * art.WAVE_BARS, art.WAVE_BARS)
        self.level = self.peak = self.tick_at = 0.0
        self.answer = None
        self.signed_in = None
        self.signing_in = False
        self.queued = None
        self.drag = None
        self.prev_window = None
        self.esc_down, self.esc_at = False, 0.0
        self.last_frame = time.monotonic()

        self.root = tk.Tk()
        self.root.title("Bloom")
        self.root.overrideredirect(True)
        self.root.attributes("-topmost", True, "-alpha", 0.999)  # see-through, so that it can also be hidden
        self.root.configure(bg=hexcolor(art.CREAM))
        self.entry = tk.Entry(self.root, bd=0, highlightthickness=0, relief="flat",
                              font=("Segoe UI", -px(17)), bg=hexcolor(art.CREAM),
                              fg=hexcolor(art.MUTED), insertbackground=hexcolor(art.EMBER),
                              selectbackground=hexcolor(art.AMBER), selectforeground=hexcolor(art.INK),
                              insertwidth=max(2, px(2)))
        self.entry.pack(fill="both", expand=True)
        self.entry.insert(0, PLACEHOLDER)
        self.empty = True
        self.entry.bind("<Button-1>", lambda e: self.focus())
        self.entry.bind("<FocusIn>", self._focus_in)
        self.entry.bind("<FocusOut>", self._focus_out)
        self.entry.bind("<Return>", lambda e: self.send())
        self.entry.bind("<Key>", self._typed)
        self.entry.bind("<Control-a>", lambda e: (self.entry.select_range(0, "end"), "break")[1])
        # while a push-to-talk key is being chosen, keys do nothing else
        self.entry.bindtags(("Choosing", *self.entry.bindtags()))
        self.root.bind_class("Choosing", "<Key>", lambda e: "break" if self.choosing is not None else None)
        self.root.protocol("WM_DELETE_WINDOW", lambda: None if self.choosing is not None else self.quit())

        screen_w = win.main_width()
        self.bx = (screen_w - px(art.BAR_W + 2 * art.BAR_M)) // 2
        self.by = px(-4) + win.top()
        self.root.update()
        self.entry_hwnd = int(self.root.wm_frame(), 16)
        win.set_owner(self.entry_hwnd, self.bar.hwnd)
        self.hwnds = [self.bar.hwnd, self.cursor.layer.hwnd, self.captions.layer.hwnd, self.entry_hwnd,
                      self.note.hwnd]
        self.draw_bar()
        self.place_entry()

        self.hotkey_ok = self._hotkey(self.settings["hotkey"])
        self.settings["talk_key"] = str(self.settings["talk_key"] or "").lower()
        self.problem = self.hold.use(self.settings["talk_key"], self.settings["hotkey"])
        if self.problem:
            self.post("caption", f"Push to talk is off. {self.problem}")
        self.tray = Tray(self.bar.hwnd, brain_mod.APP, self.tray_tip())
        self.menu = tk.Menu(self.root, tearoff=0)
        self.menu.add_command(label="New conversation", command=self.new_chat)
        self.menu.add_command(label="Open this conversation's transcript", command=self.open_transcript)
        self.mic_menu, self.mic_choice = tk.Menu(self.menu, tearoff=0), tk.StringVar()
        self.menu.add_cascade(label="Microphone", menu=self.mic_menu)
        self.menu.add_command(label="Open Bloom's folder", command=lambda: win.open_path(brain_mod.HOME))
        self.menu.add_command(label="Push-to-talk key", command=self.choose_key)
        self.menu.add_command(label="Minimise", command=self.toggle_bar)
        self.menu.add_separator()
        self.menu.add_command(label="Quit Bloom", command=self.quit)

        # draw one of everything now, so that the first real one isn't slow
        art.caption(*art.caption_layout(["Hi"])[:2], [1], (px(200), px(60)))
        art.cursor(10)
        self.hands = Hands(self)
        self.server = serve(self.hands)
        self.check_sign_in()
        threading.Thread(target=self._open_voice, daemon=True).start()
        self.root.after(10, self.frame)

    def _open_voice(self):
        self.ear_at = time.monotonic()
        try:
            self.voice.open()
        except OSError as e:
            with open(brain_mod.APP / "bloom.log", "a", encoding="utf-8") as f:
                f.write(f"{e}\n")

    # -- called from other threads
    def post(self, kind, value=None):
        self.inbox.put((kind, value))

    def glide(self, x, y):
        arrived = threading.Event()
        self.post("glide", (x, y, arrived))
        return arrived

    def ask(self, question):
        answer = Answer(question)
        self.post("ask", answer)
        return answer

    @contextlib.contextmanager
    def out_of_the_way(self, x, y):
        """If the bar covers the spot Claude wants to click, let the click through to what is behind."""
        self.yielding = True
        self.bar.let_clicks_through(True)
        win.pass_clicks(self.entry_hwnd, True)
        try:
            yield
        finally:
            win.pass_clicks(self.entry_hwnd, False)
            self.yielding = False

    def give_focus_back(self):
        """Claude's typing must land in the user's app, never in Bloom's own box."""
        if win.front() == self.entry_hwnd:
            if self.prev_window:
                win.bring_front(self.prev_window)
                time.sleep(0.12)
            if win.front() == self.entry_hwnd:
                raise RuntimeError("No app has the keyboard focus. Click where the text should go first.")

    # -- the text box
    def focus(self):
        self.root.focus_force()
        self.entry.focus_set()

    def _focus_in(self, _):
        if self.empty:
            self.write("")

    def _focus_out(self, _):
        if not self.typed():
            self.hint(PLACEHOLDER)

    def _typed(self, event):
        """Typing takes over from the microphone and keeps what was heard."""
        if self.mic in ("starting", "on") and event.char and event.char.isprintable():
            self.stop_listening()
        if self.empty and event.char and event.char.isprintable():
            self.write("")

    def typed(self):
        return "" if self.empty else self.entry.get().strip()

    def write(self, text):
        self.entry.delete(0, "end")
        self.entry.insert(0, text)
        self.entry.configure(fg=hexcolor(art.INK))
        self.entry.xview_moveto(1)
        self.empty = False

    def hint(self, text):
        self.write(text)
        self.entry.xview_moveto(0)
        self.entry.configure(fg=hexcolor(art.MUTED))
        self.empty = True

    # -- the microphone
    def start_listening(self, solo=False):
        """solo: with the push-to-talk key. A draft in the box then stays where it is."""
        self.solo = solo
        self.mic, self.mic_at = "starting", time.monotonic()
        self.before, self.said, self.send_at = self.typed(), "", None
        self.after, self.deaf, self.mic_name = "edit", False, ""
        self.picking = False
        self.meter.extend([0.0] * art.WAVE_BARS)
        self.level = self.peak = 0.0
        self.root.attributes("-alpha", 0.0)  # the sound meter takes the place of the text box
        self.voice.tell("start", mic=self.settings["microphone"], hold=solo)

    def stop_listening(self, then="edit"):
        """then: "send" the words, leave them in the box to "edit", or "drop" them."""
        if self.mic in ("starting", "on"):
            self.mic, self.mic_at = "finishing", time.monotonic()
            self.after, self.send_at = then, None
            self.voice.tell("cancel" if then == "drop" else "stop")

    def mic_off(self):
        self.mic, self.send_at = "off", None
        self.root.attributes("-alpha", 0.999)

    def heard(self, kind, value):
        if kind == "mics":
            self.mics = value
        elif kind == "closed":
            # get a fresh helper ready, unless this one couldn't even start
            again = time.monotonic() - self.ear_at > 10
            if self.mic != "off":
                self.mic_failed("The microphone stopped. Press it to try again.")
            if again:
                threading.Thread(target=self._open_voice, daemon=True).start()
        elif self.mic == "off":
            pass
        elif kind == "listening":
            if self.mic == "starting":
                self.mic = "on"
            self.mic_name = re.sub(r"^[^(]*\((.+)\)$", r"\1", value or "")
        elif kind == "level":
            self.peak = max(self.peak, value)
        elif kind == "text":
            self.said, self.deaf = value["text"], False
            wait = self.settings["send_after"]
            paused = not value["speaking"] and self.mic == "on" and not self.solo and not self.holding
            self.send_at = time.monotonic() + wait if paused and wait > 0 else None
        elif kind == "hold" and self.send_at:
            self.send_at = max(self.send_at, time.monotonic() + 1.3)
        elif kind == "silent":
            self.deaf = True
        elif kind == "nothing":
            self.mic_off()
            self.ensure_cursor()
            self.captions.set("I didn't hear anything, so I turned the microphone off.")
        elif kind == "done":
            self.words_ready(value)
        elif kind == "error":
            self.mic_failed("I couldn't use the microphone. Check that it's plugged in and allowed in "
                            + ("System Settings." if MAC else "Windows settings."))
            with open(brain_mod.APP / "bloom.log", "a", encoding="utf-8") as f:
                f.write(f"microphone: {value}\n")

    def words_ready(self, said):
        self.mic_off()
        if self.solo and self.after == "send":
            self.solo = False
            if said:
                self.submit(said, spoken=True)
            else:
                self.say(f"I didn't hear anything. Hold {keys.label(self.hold.combo)} while you talk.")
            return
        self.solo = False
        extra = self.typed()[len(self.before):]  # typed while the last words were being written down
        text = " ".join(t for t in (self.before, said, extra.strip()) if t)
        if self.after == "drop":
            text = self.before
        elif self.after == "send" and text:
            self.hint(PLACEHOLDER)
            self.submit(text, spoken=bool(said))
            return
        if text:
            self.write(text)
            if self.after == "edit":
                self.focus()
        else:
            self.hint(PLACEHOLDER)
        if self.again:
            self.again = False
            self.start_listening()

    def mic_failed(self, why):
        words = self.said
        self.mic_off()
        if words:
            self.write(f"{self.before} {words}".strip())
        self.ensure_cursor()
        self.captions.set(why)

    def speech_card(self):
        """What the microphone has heard, shown under the bar so that it can be checked before it is sent."""
        text = " ".join(t for t in (self.before if not self.solo else "", self.said) if t)
        name = self.mic_name or ("your microphones" if len(self.mics) > 1 else "your microphone")
        if self.mic == "starting":
            return "speech", text or "One moment\u2026", "Opening the microphone", ()
        if self.deaf:
            return "speech", "I'm getting no sound. Is it muted?", f"Listening on {name}", ("Choose microphone",)
        if not self.said and self.mic == "on" and not self.solo:
            return "speech", text or "Say what you need. I'll notice when you stop.", f"Listening on {name}", ()
        if self.mic == "finishing":
            return "speech", text or "\u2026", "Writing it down", ()
        if self.holding or self.solo:
            return "speech", text or "Go ahead, I'm listening.", \
                f"Let go of {keys.label(self.hold.combo)} to send. Esc cancels.", ()
        note = "Sending. Talk to add more, or press Esc to cancel." if self.send_at else f"Listening on {name}"
        return "speech", text, note, ("Edit", "Send now")

    # -- push to talk
    def talk(self, event, now):
        """The push-to-talk key went down ("press"), came up ("release"), or was part of a shortcut ("cancel")."""
        if event == "press":
            if self.let_go:             # it only slipped
                self.holding, self.let_go = True, None
            else:
                self.wants, self.hold_at = True, now
        elif self.wants:
            self.wants = False
        elif self.holding:
            self.holding = False
            if event == "cancel":
                self.stop_listening("drop")
            elif now - self.hold_at < TAP and self.solo:
                self.stop_listening("drop")
                if self.hold.main:
                    self.say(f"Hold {keys.label(self.hold.combo)} while you talk, then let go to send.")
            else:
                self.let_go = now + TAIL

    def follow_talk(self, now):
        if self.wants and self.mic != "finishing":
            self.wants, self.holding = False, True
            if self.mic == "off":
                self.start_listening(solo=True)
            self.send_at = None         # the key decides now, also when the microphone button started it
        if self.let_go and now >= self.let_go:
            self.let_go = None
            self.stop_listening("send")

    def choose_key(self):
        """Opens the settings panel and waits for a new push-to-talk key."""
        self.show_bar()
        self.stop_listening("drop")
        self.picking, self.choosing, self.problem = True, set(), ""
        self.hold.let_go_of_key()       # so that it can be picked again
        self.wants = self.holding = False
        self.stuck = keys.pressed()     # whatever is already down doesn't count until it has been let go
        self.focus()                    # keeps the keys out of other apps

    def follow_choice(self):
        """Takes the most keys that were down together, as soon as one of them comes up."""
        down = keys.pressed()
        self.stuck &= down
        down -= self.stuck
        if not self.picking or not self.bar_shown or 0x1B in down:
            self.set_key(self.settings["talk_key"])
        elif len(down) == 1 and down <= keys.OFF:
            self.set_key("")
        elif down >= self.choosing:
            self.choosing = down
        elif self.choosing:
            combo = keys.name(self.choosing)
            if combo:
                self.set_key(combo)
            else:
                self.problem = f"I can't use that key. {keys.SUGGEST}"
                self.choosing, self.stuck = set(), keys.pressed()

    def set_key(self, combo):
        self.problem = self.hold.use(combo, self.settings["hotkey"])
        if self.problem and combo != self.settings["talk_key"]:
            self.choosing, self.stuck = set(), keys.pressed()   # stay, and let them try another
            return
        self.choosing = None
        self.brain.choose("talk_key", combo)
        self.tray.tip(self.tray_tip())
        self.root.focus_set()

    def tray_tip(self):
        return f"Bloom: hold {keys.label(self.hold.combo)} to talk" if self.hold.combo else "Bloom"

    def choose_mic(self):
        self.brain.choose("microphone", self.mic_choice.get() or None)
        if self.mic in ("starting", "on"):
            self.stop_listening("drop")
            self.again = True  # carry on with the new one

    def fill_mic_menu(self):
        self.mic_menu.delete(0, "end")
        self.mic_choice.set(self.settings["microphone"] or "")
        for title, value in [("Automatic: whichever hears you", ""), *((m, m) for m in self.mics)]:
            self.mic_menu.add_radiobutton(label=title, value=value, variable=self.mic_choice, command=self.choose_mic)

    def open_transcript(self):
        if self.brain.chat and self.brain.chat.exists():
            win.open_path(self.brain.chat)
        else:
            win.open_path(brain_mod.CHATS)

    def place_entry(self):
        x, y, wd, h = art.ENTRY
        self.root.geometry(f"{px(wd)}x{px(h)}+{self.bx + px(art.BAR_M + x)}+{self.by + px(art.BAR_M + y)}")

    def _hotkey(self, combo):
        mods = {"alt": 1, "ctrl": 2, "shift": 4, "win": 8, "cmd": 8}
        parts = combo.lower().split("+")
        flags = sum(mods.get(p, 0) for p in parts)
        key = parts[-1]
        vk = win.KEYS.get(key) or (ord(key.upper()) if len(key) == 1 else 0)
        return bool(vk and win.add_hotkey(self.bar.hwnd, 1, flags, vk))

    # -- what the user does
    def send(self):
        if self.mic != "off":
            self.stop_listening("send")
            return
        text = self.typed()
        if not text:
            self.focus()
            return
        self.picking = False
        if win.front() == self.entry_hwnd and self.prev_window:
            self.write("")
            win.bring_front(self.prev_window)
        else:
            self.hint(PLACEHOLDER)
        self.submit(text)

    def submit(self, text, spoken=False):
        if not self.signed_in:
            self.queued = (text, spoken)
            self.check_sign_in()
            return
        self.captions.set("On it.")
        self.ensure_cursor()
        self.sending += 1
        threading.Thread(target=self._send, args=(text, spoken), daemon=True).start()

    def _send(self, text, spoken):
        try:
            self.brain.send(text, spoken)
        except OSError as e:
            self.brain.busy = False
            self.post("brain", ("error", f"Claude couldn't start: {e}"))
        finally:
            self.post("sent")

    def stop(self):
        self.hands.epoch += 1
        self.cursor.halt()
        self.brain.stop()
        self.captions.set("Stopped.")

    def new_chat(self):
        self.hands.epoch += 1
        self.brain.new_chat()
        self.captions.set("New conversation.")
        self.ensure_cursor()

    def say(self, text):
        self.ensure_cursor()
        self.captions.set(text)

    def toggle_bar(self):
        self.minimise() if self.bar_shown else self.show_bar()

    def show_bar(self):
        self.tuck = False
        if not self.bar_shown:
            self.bar_shown = True
            self.note.hide()
            self.bar_key = None
            self.draw_bar()
            self.root.deiconify()
            self.root.attributes("-topmost", True)
        self.focus()

    def minimise(self):
        """Out of the way, but still running: the push-to-talk key and the icon beside the clock keep working."""
        self.bar_shown = False
        if not self.solo:
            self.stop_listening("drop")
        self.picking = False
        if self.prev_window and win.front() == self.entry_hwnd:
            win.bring_front(self.prev_window)  # or Windows may give the keyboard to something hidden
        self.root.withdraw()
        self.bar.hide()
        if not self.told and self.tray.shown:
            self.told = True
            self.say(f"I'm {WHERE} if you need me." + (
                f" Hold {keys.label(self.hold.combo)} to talk." if self.hold.combo else ""))

    def tray_menu(self):
        self.fill_menus()
        win.bring_front(self.bar.hwnd)  # or the menu wouldn't close when they click somewhere else
        self.menu.tk_popup(*win.cursor_pos())

    def fill_menus(self):
        self.fill_mic_menu()
        self.menu.entryconfigure(4, label="Push-to-talk key: " + (keys.label(self.hold.combo) or "off"))
        self.menu.entryconfigure(5, label="Minimise" if self.bar_shown else "Open Bloom")

    def quit(self):
        self.brain.stop()
        self.voice.close()
        self.tray.close()
        with contextlib.suppress(OSError):
            brain_mod.APP.joinpath("link.json").unlink()
        self.root.destroy()

    def ensure_cursor(self):
        if self.cursor.pos is None or self.cursor.alpha < 0.05:
            self.cursor.pos = self.home()

    def home(self):
        return self.bx + px(art.BAR_M + 40), self.by + self.bottom + px(14)  # below any open card

    # -- sign-in
    def check_sign_in(self):
        def look():
            try:
                ok = self.brain.signed_in()
            except OSError:
                ok = False
            self.post("signed_in", ok)
        threading.Thread(target=look, daemon=True).start()

    def follow_permissions(self, now):
        """Asks for one missing permission at a time, and takes the card away as soon as it is there."""
        if now < self.need_at or not self.signed_in or self.answer:
            return
        self.need_at = now + 2
        need = next((n for n in win.missing() if n["name"] not in self.later), None)
        if need:
            self.need, self.card = need, (need["text"], need["buttons"])
        elif self.need:
            self.need = self.card = None

    def start_sign_in(self):
        if self.signing_in:
            return
        self.signing_in = True
        self.card = ("Finish signing in using the page that just opened." if MAC else
                     "Finish signing in using the window that just opened.", ())

        def wait():
            with contextlib.suppress(OSError):
                self.brain.sign_in().wait()
            self.signing_in = False
            self.check_sign_in()
        threading.Thread(target=wait, daemon=True).start()

    # -- messages
    def handle(self, kind, v):
        if kind == "glide":
            x, y, arrived = v
            self.cursor.go(x, y, self.home(), arrived, self.settings["cursor_speed"])
        elif kind == "jump":
            self.cursor.pos = v
        elif kind == "ripple":
            self.cursor.ripple_at = time.monotonic()
        elif kind == "caption":
            self.ensure_cursor()
            self.captions.set(v)
        elif kind == "voice":
            self.heard(*v)
        elif kind == "submit":
            self.submit(v)
        elif kind == "sent":
            self.sending -= 1
        elif kind == "ask":
            self.answer = v
            self.card = (v.question, ("Don't allow", "Allow"))
            if not self.bar_shown:
                self.show_bar()
                self.tuck = True
        elif kind == "ask_done" and self.answer is v:
            self.answer = self.card = None
            if not self.signed_in:
                self.check_sign_in()
            elif self.tuck and self.bar_shown and self.mic == "off" and not self.typed():
                self.minimise()
            self.tuck = False
        elif kind == "window":
            {"show": self.show_bar, "minimise": self.minimise, "quit": self.quit}[v]()
        elif kind == "signed_in":
            self.signed_in = v
            if not v and self.queued and not self.bar_shown:
                self.show_bar()  # they are waiting for an answer, and this needs them
            if v:
                self.card = None
                if self.queued:
                    waiting, self.queued = self.queued, None
                    self.submit(*waiting)
            elif not self.brain.exe:
                self.card = ("Bloom needs Claude Code. Install it from claude.com/claude-code, then reopen Bloom.", ())
            else:
                self.card = ("Sign in with your Claude account to start. Bloom uses your plan's usage.", ("Sign in",))
        elif kind == "brain":
            event, value = v
            if event == "text_start":
                self.ensure_cursor()
                self.captions.set("", live=True)
            elif event == "text":
                self.captions.add(value)
            elif event == "limit":
                when = time.strftime("%H:%M", time.localtime(value)) if value else "later"
                self.captions.set(f"You've reached your Claude usage limit. It resets at {when}.")
            elif event == "error":
                self.ensure_cursor()
                self.captions.set(value[:220])
                if "login" in value.lower() or "authenticat" in value.lower():
                    self.check_sign_in()
            elif event == "done":
                self.captions.live = False

    def mouse(self, msg, x, y):
        hit = next((n for n, (a, b, c, d) in self.areas.items() if a <= x < c and b <= y < d), None)
        if msg == 0x201:
            if hit == "send":
                self.stop() if self.action() == "stop" else self.send()
            elif hit == "mic":
                if self.mic == "off":
                    self.start_listening()
                else:
                    self.stop_listening()
            elif hit == "picker":
                self.picking = not self.picking
            elif hit == "minimise":
                self.minimise()
            elif hit == "talk" and self.choosing is None:
                self.choose_key()
            elif hit and hit.startswith(("model:", "effort:")) and self.picking:
                self.brain.choose(*hit.split(":"))
            elif hit and hit.startswith("family:") and self.picking:
                family = hit.split(":")[1]
                if models.split(self.settings["model"])[0] != family:
                    self.brain.choose("model", models.newest(family))
            elif hit == "Edit":
                self.stop_listening("edit")
            elif hit == "Send now":
                self.stop_listening("send")
            elif hit == "Choose microphone":
                self.fill_mic_menu()
                self.mic_menu.tk_popup(*win.cursor_pos())
            elif hit == "Sign in":
                self.start_sign_in()
            elif hit == "Open Settings" and self.need:
                win.ask_for(self.need)
            elif hit == "Reopen Bloom" and self.need:
                win.reopen()
                self.quit()
            elif hit == "Not now" and self.need:
                self.later.add(self.need["name"])
                self.need = self.card = None
            elif hit in ("Allow", "Don't allow") and self.answer:
                self.answer.yes = hit == "Allow"
                self.answer.done.set()
            elif hit == "flower":
                px_, py_ = win.cursor_pos()
                self.drag = (px_ - self.bx, py_ - self.by)
                win.follow_drag(self.bar.hwnd, True)
        elif msg == 0x202 and self.drag:
            self.drag = None
            win.follow_drag(self.bar.hwnd, False)
        elif msg == 0x200 and self.drag:
            cx, cy = win.cursor_pos()
            self.bx, self.by = cx - self.drag[0], cy - self.drag[1]
            self.bar.move(self.bx, self.by)
            self.place_entry()
        elif msg == 0x205:
            self.focus()
            self.fill_menus()
            self.menu.tk_popup(*win.cursor_pos())

    def working(self):
        """From the moment a request is sent until Claude finishes, fails or is stopped."""
        return bool(self.sending or self.brain.busy or
                    self.hands.lock.locked() and self.hands.doing == self.hands.epoch)

    def follow_work(self, now):
        """Runs the loading flower while there is work, always starting with the top petal."""
        if not self.working():
            self.load = self.load_at = None
            return
        if self.load_at is None:
            self.load_at = now
        self.load = round((now - self.load_at) / TURN % 1, 3) % 1 if win.animations() else 0.0

    def action(self):
        """While Claude works the round button stops it, unless there is something new to send."""
        return "stop" if self.working() and not self.typed() and self.mic == "off" else "send"

    # -- drawing
    def chip(self):
        n = self.brain.tokens
        used = f"{n / 1000:.1f}k tokens used" if n else ""
        if self.load is not None:
            return "Working  ·  press Esc twice to stop" + (f"  ·  {used}" if used else "")
        if used:
            return used
        tips = [f"Hold {keys.label(self.hold.combo)} to talk"] if self.hold.combo else []
        if getattr(self, "hotkey_ok", False):
            tips.append(f"{keys.label(self.settings['hotkey'])} hides or shows this bar")
        return "  ·  ".join(tips)

    def draw_bar(self, dt=1.0):
        ready, now = hasattr(self, "hands"), time.monotonic()
        model, effort = self.settings["model"], self.settings["effort"]
        effort = models.effort(model, effort)
        label = models.name(model) + (f" \u00b7 {dict(models.EFFORTS).get(effort, effort)}" if effort else "")
        card = ("message", *self.card) if self.card else self.speech_card() if self.mic != "off" else \
            ("picker", model, effort, keys.label(self.hold.combo), self.choosing is not None, self.problem) \
            if self.picking else None
        if card:
            if not self.shown_card:
                self.opened = 0.0
            self.shown_card = card
        self.opened = max(0.0, min(1.0, self.opened + (dt if card else -dt) / 0.14))
        if not card and self.opened == 0:
            self.shown_card = None
        sound = self.sound(now, dt) if self.mic != "off" else None
        left = max(0.0, min(1.0, (self.send_at - now) / self.settings["send_after"])) if self.send_at else None
        eased = 1 - (1 - self.opened) ** 3
        key = (self.action() if ready else "send", self.hover, label, self.chip() if ready else "",
               self.shown_card, round(eased, 2), sound, left, self.load is not None)
        self.bar.move(self.bx, self.by)
        img = None
        if key != self.bar_key:
            self.bar_key = key
            img, self.areas, self.bottom, self.load_spot = art.bar(*key)
            self.load_back = img.crop(self.load_spot) if self.load_spot else None
        if self.load_spot and (img or self.load != self.load_drawn):
            self.load_drawn = self.load
            flower = Image.alpha_composite(self.load_back, art.loader(px(art.LOADER_SMALL), self.load))
            if img:
                img.paste(flower, self.load_spot)
            else:
                self.bar.patch(flower, *self.load_spot[:2])
        if img:
            self.bar.picture(img)
        self.bar.fade(1)

    def draw_note(self, now, dt):
        """While the bar is minimised, this shows that the microphone is on and what it heard."""
        if self.mic == "off":
            self.note.fade(self.note.alpha / 255 - dt / 0.15)
            if not self.note.alpha:
                self.note.hide()
            return
        levels, shift, _ = self.sound(now, dt)
        status = {"starting": "One moment", "on": "No sound" if self.deaf else "Listening"}.get(self.mic, "Writing it down")
        self.note.picture(art.note(status, self.said, levels, shift))
        self.note.move(self.bx + (art.WINDOW[0] - art.NOTE[0]) // 2, self.by)
        self.note.fade(min(1, self.note.alpha / 255 + dt / 0.1))

    def sound(self, now, dt):
        """What the sound meter shows: its bars, how far they have moved towards the next one, and how loud it is now."""
        # a new bar on the right every tick; in between, all of them slide to the left
        if now - self.tick_at > 1:
            self.tick_at = now
        while now - self.tick_at >= TICK:
            self.tick_at += TICK
            self.meter.append(self.peak if self.peak > self.meter[-1] else (self.peak + self.meter[-1]) / 2)
            self.peak = 0.0
        self.level += (self.meter[-1] - self.level) * min(1, dt * 14)
        return tuple(self.meter), (now - self.tick_at) / TICK, self.level

    def frame(self):
        moving = False
        try:
            moving = self._frame()
        except tk.TclError:
            return  # the app is closing
        except Exception:
            with open(brain_mod.APP / "bloom.log", "a", encoding="utf-8") as f:
                traceback.print_exc(file=f)
        if moving:
            win.next_frame()
        self.root.after(1 if moving else 15, self.frame)

    def _frame(self):
        """Returns whether anything is moving."""
        now = time.monotonic()
        dt, self.last_frame = min(0.05, now - self.last_frame), now
        while win.events:
            _, msg, wp, x, y = win.events.pop(0)
            if msg == 0x312:
                if wp == 1 and self.choosing is None:  # the push-to-talk key is followed below
                    self.toggle_bar()
            elif msg == win.TRAY:
                if x in OPEN:
                    self.show_bar()
                elif x in MENU:
                    self.root.after(1, self.tray_menu)
            elif msg == win.NEW_TASKBAR:
                self.tray.show()
            else:
                self.mouse(msg, x, y)
        while not self.inbox.empty():
            self.handle(*self.inbox.get())
        if self.choosing is not None:
            self.follow_choice()
        elif event := self.hold.step(now, win.pressed_at):
            self.talk(event, now)
        self.follow_talk(now)
        if self.mic == "on" and self.send_at and now >= self.send_at:
            self.stop_listening("send")
        if self.mic in ("starting", "finishing") and now - self.mic_at > 20:
            self.voice.close()  # it's stuck; "closed" follows, and with it a fresh one
            self.mic_at = now

        front = win.front()
        if front and front != self.prev_window and front not in self.hwnds and not win.is_taskbar(front):
            self.prev_window = front

        self.shield.want(self.holding or self.shield.down)
        esc = win.is_down(0x1B) or self.shield.down
        if esc and not self.esc_down and now - self.hands.sent_esc > 0.5 and self.choosing is None:
            if self.mic in ("starting", "on"):
                self.stop_listening("drop")
            elif now - self.esc_at < 1 and self.working():
                self.stop()
            self.esc_at = now
        self.esc_down = esc

        self.follow_work(now)
        self.follow_permissions(now)
        if self.bar_shown:
            mx, my = win.cursor_pos()
            mx, my = mx - self.bx, my - self.by
            over = [n for n, (a, b, c, d) in self.areas.items() if a <= mx < c and b <= my < d]
            self.hover = next((n for n in over if n not in ("flower", "bar", "card")), None)
            if not self.yielding:
                self.bar.let_clicks_through(not over and not self.drag)
            if self.picking and not over and win.is_down(1):
                self.picking = False
            self.draw_bar(dt)
        elif self.mic != "off" or self.note.visible:
            self.draw_note(now, dt)

        on = self.load is not None or self.captions.showing() or self.cursor.path
        self.cursor.step(dt, 1 if on else 0, self.brain.busy and not self.cursor.path, self.load)
        self.captions.step(dt, self.cursor.pos, self.bounds())
        return bool(on or self.cursor.alpha > 0.01 or self.captions.alpha > 0.01 or self.drag
                    or self.mic != "off" or self.note.visible or 0 < self.opened < 1)

    def bounds(self):
        """The screen Claude's cursor is on."""
        if not hasattr(self, "screens"):
            self.screens = [(m["left"], m["top"], m["left"] + m["width"], m["top"] + m["height"])
                            for m in self.hands._screens()]
        x, y = self.cursor.pos or (0, 0)
        return next((s for s in self.screens if s[0] <= x < s[2] and s[1] <= y < s[3]), self.screens[0])


if __name__ == "__main__":
    if not win.only_one():
        # bring back the one that is running
        for _ in range(20):
            with contextlib.suppress(RuntimeError, OSError, ValueError):
                link.call("show")
                raise SystemExit
            time.sleep(0.25)
        raise SystemExit("Bloom is already open.")
    Bloom().root.mainloop()
