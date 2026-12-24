"""Bloom: Claude with its own cursor on your screen."""
import collections
import contextlib
import math
import queue
import re
import threading
import time
import traceback

from system import MAC, win  # before any window exists: sets real-pixel mode
import art
import brain as brain_mod
import keys
import link
import marks
import models
import panel
import pixel
from art import px
from crew import Crew
from cursors import Captions, Cursor
from hands import DOING, Hands, serve
from voice import Voice

if MAC:
    import mac_tk as tk
    from mac import MENU, OPEN, Shield, Tray
else:
    import tkinter as tk
    from shield import Shield
    from tray import MENU, OPEN, Tray

PLACEHOLDER = "Ask Claude to do something"
TICK = 0.045  # seconds for each bar of the sound meter
TAP = 0.3     # letting go of the push-to-talk key sooner than this was only a tap
TAIL = 0.2    # people let go a moment before their last word ends
USAGE = 60, 300  # seconds between looks at how much usage is left: while Claude works, and otherwise
SHRINK = 0.34 # seconds between the bar and the small character
OPEN_IN, SHUT_IN = 0.18, 0.12  # seconds for the model panel to open and to close
SIZES = {"small": 18, "medium": 23, "large": 30, "huge": 40}  # of the captions
PLACES = ("cursor", "top", "bottom", "middle", "left", "right", "top left", "top right", "bottom left", "bottom right")
HOLD = 0.45   # what Bloom is doing stays readable at least this long


def hexcolor(c):
    return "#%02x%02x%02x" % tuple(c)


class Answer:
    def __init__(self, question):
        self.question, self.yes, self.done = question, False, threading.Event()


class Bloom:
    def __init__(self):
        self.settings = brain_mod.setup_folder()
        self.inbox = queue.SimpleQueue()
        self.brain = brain_mod.Brain(self.settings, lambda kind, value: self.post("brain", (kind, value)))
        place = self.settings["caption_place"]
        self.cursor = Cursor()
        self.captions = Captions(max(14, min(48, self.settings["caption_size"])),
                                 place if place in PLACES or isinstance(place, list) and len(place) == 2 else "cursor")
        self.bar = win.Layer(art.WINDOW)
        self.crew = Crew(self)  # the agents, when the user asks for more than one
        self.wish = ""          # the user's latest message
        self.bar_shown = not self.settings["minimised"]  # or only the small character
        self.morph = 0.0 if self.bar_shown else 1.0      # 0 is the bar, 1 the small character, and in between it is changing
        self.inside = None      # what was on the bar, for while it changes
        self.slide = None       # from where to where it moves while it opens, to stay on the screen
        self.wide = float(px(art.SPOT))  # the pill under the small character grows and shrinks
        self.status, self.status_at = "", 0.0
        self.ring = None        # percent used as the ring shows it, on its way to the real figure
        self.marks = marks.Marks()
        self.tuck = False       # minimise again once a question has been answered
        self.hover = None
        self.press = "", 0.0    # the button that was pressed last, and when
        self.grabbed = None     # where the small character was pressed; it opens unless it is dragged
        self.areas = {}
        self.bar_key = None
        self.sending = 0        # requests on their way to Claude
        self.work_at = None     # when the work that is going on began
        self.making = ""        # what Claude is doing with its own files
        self.buddy, self.look, self.look_drawn = pixel.Buddy(), pixel.IDLE, None  # the character, how it is held, and how it was drawn
        self.card = None        # (text, buttons)
        self.need, self.later, self.need_at = None, set(), 0.0  # a permission the system still has to give, and those put off
        self.picking = False    # the model and effort panel is open
        self.pick = win.Layer(panel.ROOM)   # its window
        self.pick_open, self.pick_key, self.pick_on = 0.0, None, None  # how far it has opened, what it shows, where the arrow keys are
        self.pick_areas, self.bar_areas = {}, {}    # both measured from the corner of the bar's window
        self.free = {}          # what the taskbar leaves of each screen, and when that was looked up
        self.glow, self.ticks, self.spots = {}, {}, None  # what glides: hover colours, ticks and the two markers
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
        self.usage, self.usage_got = [], 0.0  # what is left of the plan, and when Claude Code said so
        self.usage_asked, self.asking_usage, self.usage_due = 0.0, False, True
        self.answer = None
        self.signed_in = None
        self.signing_in = False
        self.queued = None
        self.drag = None
        self.prev_window = self.last_front = None
        self.focus_try = 0      # a newer wish for the keyboard, or giving it away, ends an older one
        self.esc_down, self.esc_at = False, 0.0
        self.last_frame = time.monotonic()

        self.root = tk.Tk()
        self.root.title("Bloom")
        self.root.overrideredirect(True)
        self.root.attributes("-topmost", True, "-alpha", 0.999)  # see-through, so that it can also be hidden
        self.root.configure(bg=hexcolor(art.CREAM))
        self.entry = tk.Entry(self.root, bd=0, highlightthickness=0, relief="flat",
                              font=("Segoe UI", -px(18)), bg=hexcolor(art.CREAM),
                              fg=hexcolor(art.MUTED), insertbackground=hexcolor(art.EMBER),
                              selectbackground=hexcolor(art.PICKED), selectforeground=hexcolor(art.INK),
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
        # the panel gets keys first; and while a push-to-talk key is being chosen, they do nothing else
        self.entry.bindtags(("Choosing", *self.entry.bindtags()))
        self.root.bind_class("Choosing", "<Key>", lambda e: "break" if self.choosing is not None or self.panel_key(e) else None)
        self.root.protocol("WM_DELETE_WINDOW", lambda: None if self.choosing is not None else self.quit())

        screen_w = win.main_width()
        self.bx = (screen_w - px(art.BAR_W + 2 * art.BAR_M)) // 2
        self.by = px(-4) + win.top()
        self.root.update()
        self.entry_hwnd = int(self.root.wm_frame(), 16)
        win.set_owner(self.entry_hwnd, self.bar.hwnd)
        self.own = [self.bar.hwnd, self.cursor.layer.hwnd, self.captions.layer.hwnd, self.entry_hwnd, self.pick.hwnd]
        self.hwnds = self.own + self.crew.windows()   # with the marks on the screen
        if self.bar_shown:
            self.draw_bar()
        else:
            self.root.withdraw()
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
        self.cap_menu, self.cap_size, self.cap_place = tk.Menu(self.menu, tearoff=0), tk.StringVar(), tk.StringVar()
        self.menu.add_cascade(label="Captions", menu=self.cap_menu)
        self.menu.add_separator()
        self.menu.add_command(label="Quit Bloom", command=self.quit)

        # draw one of everything now, so that the first real one isn't slow
        art.caption(*art.caption_layout(["Hi"], self.captions.size)[:2], [1], (px(200), px(60)), self.captions.size)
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

    def all_windows(self):
        """Everything of Bloom's. Claude's pictures leave it out."""
        return self.own + self.crew.windows() + self.marks.windows()

    def on_main(self, fn):
        """Runs something where the windows live, and gives back what it returns."""
        box, done = {}, threading.Event()

        def go():
            try:
                box["out"] = fn()
            except ValueError as e:
                box["problem"] = e
            done.set()
        self.post("call", go)
        if not done.wait(20):
            raise RuntimeError("Bloom didn't answer.")
        if "problem" in box:
            raise box["problem"]
        return box["out"]

    def start_crew(self, tasks):
        return self.on_main(lambda: self.crew.start(tasks, self.wish))

    def stop_agents(self, who):
        return self.on_main(lambda: self.crew.stop(who))

    def hands_of(self, number):
        return next((a.hands for a in list(self.crew.agents) if a.number == number and a.state == "busy"), None)

    def glide(self, x, y):
        arrived = threading.Event()
        self.post("glide", (x, y, arrived))
        return arrived

    def ask(self, question):
        answer = Answer(question)
        self.post("ask", answer)
        return answer

    def change_captions(self, size=None, place=None):
        """size: a name in SIZES, "bigger" or "smaller". place: one of PLACES, or an (x, y). Returns what they are like now."""
        now = self.settings["caption_size"]
        if size in ("bigger", "smaller"):
            now = max(14, min(48, round(now * (1.25 if size == "bigger" else 0.8))))
        elif size is not None:
            if size not in SIZES:
                raise ValueError(f"size must be bigger, smaller or one of {', '.join(SIZES)}.")
            now = SIZES[size]
        if isinstance(place, str) and place not in PLACES:
            raise ValueError(f"place must be one of {', '.join(PLACES)}.")
        where = self.settings["caption_place"] if place is None else place if isinstance(place, str) else list(place)
        self.brain.choose("caption_size", now)
        self.brain.choose("caption_place", where)
        self.post("look", (now, where))
        return (f"Captions are now size {now} (small is 18, medium 23, large 30, huge 40; it goes from 14 to 48), "
                + ("beside the cursor." if where == "cursor" else f"at the {where} of the screen." if isinstance(where, str) else "at that spot."))

    @contextlib.contextmanager
    def out_of_the_way(self, x, y):
        """If the bar covers the spot Claude wants to click, let the click through to what is behind."""
        self.yielding = True
        self.bar.let_clicks_through(True)
        self.pick.let_clicks_through(True)
        self.crew.layer.let_clicks_through(True)
        win.pass_clicks(self.entry_hwnd, True)
        try:
            yield
        finally:
            win.pass_clicks(self.entry_hwnd, False)
            self.yielding = False

    def give_focus_back(self):
        """Claude's typing must land in the user's app, never in Bloom's own box."""
        self.focus_try += 1
        if win.front() == self.entry_hwnd:
            if self.prev_window:
                win.bring_front(self.prev_window)
                time.sleep(0.12)
            if win.front() == self.entry_hwnd:
                raise RuntimeError("No app has the keyboard focus. Click where the text should go first.")

    # -- the text box
    def focus(self, tries=6):
        """Puts the keyboard in the text box, and makes sure that it got there."""
        if tries == 6:
            self.focus_try += 1
        self.root.focus_force()
        self.entry.focus_set()
        mine = self.focus_try

        def look():
            if mine == self.focus_try and self.bar_shown and win.front() != self.entry_hwnd:
                win.bring_front(self.entry_hwnd)
                self.focus(tries - 1)
        if tries:
            self.root.after(30, look)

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
        self.warm()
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
        if then == "drop" and self.mic == "finishing":
            self.after = "drop"
            self.voice.tell("cancel")
        elif self.mic in ("starting", "on"):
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
                self.focus() if self.bar_shown else self.show_bar()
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

    # -- the model panel
    def panel_key(self, event):
        """Down opens the panel. In it, the arrows, Tab, Home and End move, Enter chooses and closes, Space chooses, and Esc closes.
        Returns whether the key was for the panel."""
        key = event.keysym
        if not self.picking:
            if key != "Down" or not self.bar_shown or self.card or self.mic != "off":
                return False
            self.picking, self.pick_on = True, f"family:{models.split(self.settings['model'])[0]}"
            return True
        stops, at = panel.stops(self.settings["model"]), self.pick_on
        i = stops.index(at) if at in stops else None
        if key == "Escape":
            self.picking = False
        elif key in ("Up", "Down"):
            now = f"family:{models.split(self.settings['model'])[0]}"
            self.pick_on = stops[(i + (1 if key == "Down" else -1)) % len(stops)] if i is not None else \
                now if now in stops else stops[0]
        elif key in ("Home", "End") and at:
            self.pick_on = stops[0 if key == "Home" else -1]
        elif key in ("Tab", "ISO_Left_Tab"):
            parts = [next(s for s in stops if s.startswith("family:")), *(s for s in stops if not s.startswith("family:"))]
            now = parts.index(at) if at in parts else 0 if at else -1
            back = key != "Tab" or getattr(event, "state", 0) & 1
            self.pick_on = parts[(now + (-1 if back else 1)) % len(parts)]
        elif key in ("Left", "Right") and at in ("versions", "efforts"):
            self.panel_step(1 if key == "Right" else -1)
        elif key in ("Return", "KP_Enter", "space") and at:
            if at == "talk":
                self.choose_key()
            else:
                if at.startswith("family:"):
                    self.pick_choose(at)
                self.picking = key == "space"
        elif key in ("Return", "KP_Enter") and not self.typed():
            self.picking = False
        else:
            if event.char and event.char.isprintable():
                self.picking = False    # they are writing a message
            return key in ("Left", "Right") and bool(at)
        return True

    def panel_step(self, by):
        """One version or effort level further, with the arrow keys."""
        model = self.settings["model"]
        family = models.split(model)[0]
        kind, options = ("effort", [k for k, _ in models.efforts(model)]) if self.pick_on == "efforts" else \
            ("model", [f"claude-{family}-{v}" for v in models.FAMILIES[family][1]])
        now = panel.places(model, self.settings["effort"])[kind == "effort"]
        self.brain.choose(kind, options[max(0, min(len(options) - 1, now + by))])

    def pick_choose(self, hit):
        kind, value = hit.split(":")
        if kind != "family":
            self.brain.choose(kind, value)
        elif models.split(self.settings["model"])[0] != value:
            self.brain.choose("model", models.newest(value))

    def follow_panel(self, now, dt):
        """Opens, moves, redraws and closes the model panel. Returns whether anything in it is moving."""
        want = self.picking and self.bar_shown and self.morph == 0 and not self.card and self.mic == "off"
        smooth = win.animations()
        if not want and not self.pick_open:
            if self.pick_areas:
                self.pick_areas = {}
            return False
        if want and not self.pick_open:
            self.glow, self.ticks, self.spots, self.pick_key = {}, {}, None, None
        self.pick_open = max(0.0, min(1.0, self.pick_open + (dt / OPEN_IN if want else -dt / SHUT_IN))) if smooth else float(want)
        if not self.pick_open:
            self.pick.hide()
            self.pick.let_clicks_through(True)
            self.pick_areas, self.pick_on = {}, None
            return False

        model, effort, moving = self.settings["model"], self.settings["effort"], False
        k = min(1.0, dt * 18) if smooth else 1.0

        def glide(a, b):
            """a, a little nearer to b."""
            nonlocal moving
            if abs(b - a) < 0.02:
                return float(b)
            moving = True
            return a + (b - a) * k
        for store, on in ((self.glow, self.hover if want and self.hover in self.pick_areas else None),
                          (self.ticks, models.split(model)[0])):
            for name in {*store, on} - {None}:
                first = store is self.ticks and not self.ticks
                store[name] = 1.0 if first else glide(store.get(name, 0.0), name == on)
                if not store[name]:
                    del store[name]
        goal = panel.places(model, effort)
        fresh = self.spots is None or self.spots[2] != models.split(model)[0]
        spots = [g if fresh or g < 0 or s < 0 else glide(s, g) for s, g in zip(goal if fresh else self.spots, goal)]
        self.spots = (*spots, models.split(model)[0])

        talk, choosing = keys.label(self.hold.combo), self.choosing is not None
        m, bx, by = px(art.BAR_M), self.bx, self.by
        bar = bx + m, by + m, bx + m + px(art.BAR_W), by + m + px(art.BAR_H)
        x, y, up, two = panel.place(bar, bx + self.bar_areas["picker"][2] if "picker" in self.bar_areas else bar[2],
                                    self.free_screen(bar), *(panel.size(self.problem, choosing, talk, n) for n in (False, True)))
        key = (model, effort, talk, choosing, self.problem, tuple(sorted((n, round(v, 1)) for n, v in self.glow.items())),
               tuple(sorted((n, round(v, 1)) for n, v in self.ticks.items())), tuple(round(s, 2) for s in spots), self.pick_on, up, two)
        if key != self.pick_key:
            opening, self.pick_key = self.pick_key is None, key
            img, self.pick_inner = panel.draw(*key)
            self.pick.picture(img)
            if opening:
                win.back_on_top([self.pick.hwnd, *self.marks.windows(), self.captions.layer.hwnd, self.cursor.layer.hwnd])
        gone = (1 - self.pick_open) ** 3 if want else 1 - self.pick_open
        self.pick.move(x - m, y - m + round(gone * px(8)) * (1 if up else -1))
        self.pick.fade(1 - gone)
        dx, dy = x - m - bx, y - m - by
        self.pick_areas = {n: (a + dx, b + dy, c + dx, d + dy) for n, (a, b, c, d) in self.pick_inner.items()} if want else {}
        return moving or self.pick_open < 1

    def free_screen(self, bar):
        """The screen that the middle of the bar is on, or the nearest one, without the taskbar."""
        x, y = (bar[0] + bar[2]) / 2, (bar[1] + bar[3]) / 2
        near = min(self.all_screens(), key=lambda s: max(s[0] - x, 0, x - s[2]) + max(s[1] - y, 0, y - s[3]))
        if near not in self.free or time.monotonic() - self.free[near][1] > 2:
            self.free[near] = win.free(near), time.monotonic()
        return self.free[near][0]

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

    def fill_cap_menu(self):
        self.cap_menu.delete(0, "end")
        size, place = self.settings["caption_size"], self.settings["caption_place"]
        self.cap_size.set(next((n for n, s in SIZES.items() if s == size), ""))
        self.cap_place.set(place if isinstance(place, str) else "")
        for name in SIZES:
            self.cap_menu.add_radiobutton(label=name.capitalize(), value=name, variable=self.cap_size,
                                          command=lambda n=name: self.preview_captions(size=n))
        self.cap_menu.add_separator()
        for name in PLACES:
            self.cap_menu.add_radiobutton(label="Beside the cursor" if name == "cursor" else name.capitalize(), value=name,
                                          variable=self.cap_place, command=lambda n=name: self.preview_captions(place=n))

    def preview_captions(self, **what):
        self.change_captions(**what)
        self.post("caption", "Captions look like this now.")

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
        self.focus_try += 1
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
        self.marks.fade_away()
        if who := self.crew.meant(text):
            self.crew.stop(who)
            return
        self.wish = text
        self.brain.news = self.crew.news() or self.brain.news
        self.captions.set("On it.")
        self.ensure_cursor()
        self.sending += 1
        threading.Thread(target=self._send, args=(text, spoken), daemon=True).start()

    def _send(self, text, spoken):
        try:
            epoch = self.hands.epoch
            self.hands.shown.clear()  # Claude may start afresh, without the pictures it has seen
            self.brain.send(text, spoken, lambda: epoch == self.hands.epoch)
        except OSError as e:
            self.brain.busy = False
            self.post("brain", ("error", f"Claude couldn't start: {e}"))
        finally:
            self.post("sent")

    def warm(self):
        """Has Claude ready and waiting, in the background."""
        def start():
            with contextlib.suppress(OSError):  # if it can't start, the next message says why
                self.brain.warm()
        threading.Thread(target=start, daemon=True).start()

    def stop_all(self):
        """The stop button on the pill: whatever is going on, it ends."""
        self.marks.fade_away()
        self.let_go, self.wants, self.again = None, False, False
        if self.mic != "off":
            self.stop_listening("drop")
        if self.working():
            self.stop()

    def stop(self):
        """Everyone stops: Claude and all its agents."""
        self.marks.fade_away()
        self.hands.epoch += 1
        self.cursor.halt()
        self.crew.stop()
        self.brain.stop()
        self.captions.set("Stopped.")
        self.warm()

    def new_chat(self):
        self.hands.epoch += 1
        self.crew.stop()
        self.crew.told = True
        self.brain.new_chat()
        self.captions.set("New conversation.")
        self.ensure_cursor()

    def say(self, text):
        self.ensure_cursor()
        self.captions.set(text)

    def toggle_bar(self):
        self.minimise() if self.bar_shown else self.show_bar()

    def show_bar(self, remember=True):
        self.tuck = False
        if not self.bar_shown:
            self.bar_shown = True
            self.bar_key = self.hover = None
            self.inside = self.face()
            self.slide = self.bx, self.on_screen()
            self.root.attributes("-alpha", 0.0)     # until the bar is there
            self.root.deiconify()
            self.root.attributes("-topmost", True)
        if remember:
            self.brain.choose("minimised", False)
        self.focus()

    def minimise(self, remember=True):
        """Shrinks to a small character, which shows what Bloom is doing. Everything keeps working."""
        self.focus_try += 1
        if self.bar_shown:
            self.bar_shown = False
            self.inside = self.face()
            self.hover = self.slide = None
            self.wide = float(px(art.SPOT))
            if self.mic != "off" and not self.solo and not self.settings["send_after"]:
                self.stop_listening("drop")  # it would wait for a button that is no longer there
        self.picking = False
        if remember:
            self.brain.choose("minimised", True)
        if self.prev_window and win.front() == self.entry_hwnd:
            win.bring_front(self.prev_window)  # or Windows may give the keyboard to something hidden
        self.root.withdraw()

    def face(self):
        """The bar's contents as they are now, for while it shrinks or grows."""
        return art.content(art.bar(self.action(), None, self.label(), "", None, 0, None, None, False, None, self.used())[0])

    def on_screen(self):
        """Where the bar has to be so that all of it is on the screen. The small character may have been dragged to an edge."""
        mid = self.bx + art.WINDOW[0] // 2, self.by + px(art.BLOB_Y)
        m, wide = px(art.BAR_M), px(art.BAR_W)
        for left, top, right, bottom in self.all_screens():
            if left <= mid[0] < right and top <= mid[1] < bottom:
                return max(left - m, min(self.bx, right - wide - m))
        return self.bx

    def tray_menu(self):
        self.fill_menus()
        win.bring_front(self.bar.hwnd)  # or the menu wouldn't close when they click somewhere else
        self.menu.tk_popup(*win.cursor_pos())

    def fill_menus(self):
        self.fill_mic_menu()
        self.fill_cap_menu()
        self.menu.entryconfigure(4, label="Push-to-talk key: " + (keys.label(self.hold.combo) or "off"))
        self.menu.entryconfigure(5, label="Minimise" if self.bar_shown else "Open Bloom")

    def quit(self):
        self.brain.stop()
        self.crew.close()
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

    # -- the usage meter
    def follow_usage(self, now):
        """Keeps the ring up to date: after every reply, and every few minutes for what other Claude apps use."""
        if self.asking_usage or not self.signed_in:
            return
        since = now - self.usage_asked
        if since < USAGE[0 if self.working() else 1] and not (self.usage_due and since > 5) and self.usage_asked:
            return
        self.asking_usage, self.usage_due, self.usage_asked = True, False, now
        threading.Thread(target=lambda: self.post("usage", self.brain.usage_left()), daemon=True).start()

    def usage_tightest(self):
        """The limit that will be reached first. Limits for one kind of model only count while that kind is chosen."""
        family = models.split(self.settings["model"])[0]
        mine = [u for u in self.usage if "(" not in u[0] or family in u[0].lower()]
        return min(mine, key=lambda u: u[1], default=None)

    def usage_lines(self):
        """The exact figures, one line for each limit."""
        if not self.usage:
            return ("Checking your usage" if self.asking_usage else "I can't see your usage right now",)
        return tuple(f"This {what}: {100 - left}% used, {left}% left" + (f", resets {when}" if when else "")
                     for what, left, when in self.usage[:2])

    def used(self):
        """What the ring shows now, in steps of half a percent."""
        return None if self.ring is None else round(self.ring * 2) / 2

    def follow_ring(self, dt):
        """Moves the ring smoothly to the real figure. Returns whether it is still moving."""
        limit = self.usage_tightest()
        if not limit:
            self.ring = None
            return False
        goal = 100 - limit[1]
        if self.ring is None:
            self.ring = 0.0
        far = goal - self.ring
        if abs(far) < 0.25 or not win.animations():
            self.ring = float(goal)
            return False
        self.ring += far * min(1, dt * 5)
        return True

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
        if kind == "crew":
            v[0].handle(*v[1:])
        elif kind == "call":
            v()
        elif kind == "glide":
            x, y, arrived = v
            self.cursor.go(x, y, self.home(), arrived, self.settings["cursor_speed"])
        elif kind == "jump":
            self.cursor.pos = v
        elif kind == "ripple":
            self.cursor.ripple_at = time.monotonic()
        elif kind == "look":
            self.captions.look(*v)
            self.own[2] = self.captions.layer.hwnd
            self.hwnds = self.all_windows()
        elif kind == "caption":
            self.ensure_cursor()
            self.captions.set(v)
        elif kind == "voice":
            self.heard(*v)
        elif kind == "submit":
            self.submit(v)
        elif kind == "usage":
            self.asking_usage, now = False, time.monotonic()
            if v:
                self.usage, self.usage_got = v, now
            elif now - self.usage_got > 900:
                self.usage = []  # too old to go by
        elif kind == "sent":
            self.sending -= 1
        elif kind == "ask":
            self.answer = v
            self.card = (v.question, ("Don't allow", "Allow"))
            if not self.bar_shown:
                self.show_bar(remember=False)
                self.tuck = True
        elif kind == "ask_done" and self.answer is v:
            self.answer = self.card = None
            if not self.signed_in:
                self.check_sign_in()
            elif self.tuck and self.bar_shown and self.mic == "off" and not self.typed():
                self.minimise(remember=False)
            self.tuck = False
        elif kind == "marks":
            self.marks.show(*v) if v else self.marks.fade_away()
        elif kind == "window":
            {"show": self.show_bar, "minimise": self.minimise, "quit": self.quit}[v]()
        elif kind == "signed_in":
            self.signed_in = v
            if v and not self.queued:
                self.warm()
            if not v and self.queued and not self.bar_shown:
                self.show_bar(remember=False)  # they are waiting for an answer, and this needs them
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
            if event in ("text_start", "making"):
                self.making = value     # nothing, or what it is doing with a file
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
                self.usage_due = True
                self.warm()

    def mouse(self, msg, x, y):
        hit = next((n for n, (a, b, c, d) in self.areas.items() if a <= x < c and b <= y < d), None)
        if msg == 0x201:
            self.press = hit, time.monotonic()
        if not self.bar_shown:
            self.mini_mouse(msg, hit)
        elif msg == 0x201:
            if hit == "send":
                self.stop() if self.action() == "stop" else self.send()
            elif hit == "mic":
                if self.mic == "off":
                    self.start_listening()
                else:
                    self.stop_listening()
            elif hit == "picker":
                self.picking, self.pick_on = not self.picking, None
                if self.picking:
                    self.focus()    # so that the arrow keys and Esc work too
            elif hit == "minimise":
                self.minimise()
            elif hit == "usage":
                self.usage_due = True
            elif hit == "talk" and self.choosing is None:
                self.choose_key()
            elif hit and hit.startswith(("model:", "effort:", "family:")) and self.picking:
                self.pick_on = None
                self.pick_choose(hit)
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
            elif hit == "buddy":
                self.start_drag()
            elif hit == "bar" and self.mic == "off":
                self.focus()
        elif msg == 0x202 and self.drag:
            self.end_drag()
        elif msg == 0x200 and self.drag:
            self.follow_drag()
        elif msg == 0x205:
            self.focus()
            self.fill_menus()
            self.menu.tk_popup(*win.cursor_pos())

    def start_drag(self):
        x, y = win.cursor_pos()
        self.drag = (x - self.bx, y - self.by)
        win.follow_drag(self.bar.hwnd, True)

    def end_drag(self):
        self.drag = None
        win.follow_drag(self.bar.hwnd, False)

    def follow_drag(self):
        x, y = win.cursor_pos()
        self.bx, self.by = x - self.drag[0], y - self.drag[1]
        self.bar.move(self.bx, self.by)
        self.place_entry()

    def mini_mouse(self, msg, hit):
        """The small character and its pill: one click opens Bloom, dragging moves it, and the stop button stops everything."""
        if msg == 0x201 and hit == "stop":
            self.stop_all()
        elif msg == 0x201 and hit:
            self.grabbed = win.cursor_pos()
            self.start_drag()
        elif msg == 0x200 and self.drag:
            if self.grabbed and math.dist(win.cursor_pos(), self.grabbed) > px(5):
                self.grabbed = None
            if not self.grabbed:
                self.follow_drag()
        elif msg == 0x202 and self.drag:
            self.end_drag()
            if self.grabbed:
                self.grabbed = None
                self.show_bar()
        elif msg == 0x205:
            self.tray_menu()

    def working(self):
        """Whether there is anything to stop: Claude itself or one of its agents."""
        return self.busy() or bool(self.crew.busy())

    def busy(self):
        """From the moment a request is sent until Claude finishes, fails or is stopped."""
        return bool(self.sending or self.brain.busy or
                    self.hands.lock.locked() and self.hands.doing == self.hands.epoch)

    def follow_work(self, now):
        """Notices when work begins and ends."""
        if not self.busy():
            self.work_at, self.making = None, ""
        elif self.work_at is None:
            self.work_at = now

    def follow_buddy(self, now, dt):
        """The character does what Bloom is really doing. Returns whether it is taking something up or putting it away."""
        want = pixel.act(self.status, self.work_at is not None)
        if self.status == "Showing you" and self.work_at is not None:
            want = "writing"            # it is drawing on the screen
        self.look = self.buddy.step(now, dt, want, self.level if self.mic == "on" else 0.0, win.animations())
        return self.buddy.changing

    def action(self):
        """While Claude works the round button stops it, unless there is something new to send."""
        return "stop" if self.working() and not self.typed() and self.mic == "off" else "send"

    # -- drawing
    def chip(self):
        if self.picking:
            return ""
        if self.hover == "usage":
            return "  \u00b7  ".join(self.usage_lines())
        if n := len(self.crew.busy()):
            return self.crew.label() + " working  \u00b7  press Esc twice to stop" + (" them all" if n > 1 else "")
        if self.work_at is not None:
            return "Working  ·  press Esc twice to stop"
        limit = self.usage_tightest()
        if limit and 100 - limit[1] >= art.LOW:
            return f"Only {limit[1]}% of this {limit[0]} left" + (f", resets {limit[2]}" if limit[2] else "")
        # otherwise the space under the bar stays empty, until a button is pointed at
        if self.hover == "mic":
            return "Talk" + (f"  ·  or hold {keys.label(self.hold.combo)} in any app" if self.hold.combo else "")
        if self.hover == "minimise":
            return "Minimise" + (f"  ·  {keys.label(self.settings['hotkey'])}" if self.hotkey_ok else "")
        return {"picker": "Model and effort", "send": "Send"}.get(self.hover, "")

    def label(self):
        """What the model button says."""
        model = self.settings["model"]
        effort = models.effort(model, self.settings["effort"])
        return models.name(model) + (f" \u00b7 {dict(models.EFFORTS).get(effort, effort)}" if effort else "")

    def pressed(self):
        """The button to draw as held down. A quick click is shown a little longer than it lasts."""
        name, at = self.press
        return name if name and name == self.hover and (time.monotonic() - at < 0.14 or win.is_down(1)) else None

    def draw_bar(self, dt=1.0):
        ready, now, label = hasattr(self, "hands"), time.monotonic(), self.label()
        card = ("message", *self.card) if self.card else self.speech_card() if self.mic != "off" else \
            None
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
               self.shown_card, round(eased, 2), sound, left, self.work_at is not None,
               "picker" if self.picking else self.pressed(), self.used())
        self.bar.move(self.bx, self.by)
        if key != self.bar_key:
            self.bar_key = key
            img, self.bar_areas, self.bottom = art.bar(*key, self.look)
            self.bar.picture(img)
        elif self.look != self.look_drawn:
            self.bar.patch(art.face(self.look), *art.face_spot())
        self.look_drawn = self.look
        self.bar.fade(1)
        self.areas = {**self.pick_areas, **self.bar_areas}

    def doing(self):
        """What Bloom is really doing now, in a word or two. "" while it only waits for something to do."""
        if self.mic == "starting":
            return "One moment"
        if self.mic == "on":
            return "No sound" if self.deaf else "Sending" if self.send_at else "Listening"
        if self.mic == "finishing":
            return "Stopping" if self.after == "drop" else "Writing it down"
        if self.hands.now and self.hands.doing == self.hands.epoch:
            return DOING.get(self.hands.now, "Working")
        if self.busy():
            return self.making or ("Answering" if self.captions.live else "Thinking")
        if self.marks.items:
            return "Showing you"
        return "Needs you" if self.card else ""

    def follow_status(self, now):
        """Quick steps would flicker past, so each one stays for a moment. Starting and stopping show at once."""
        is_now = self.doing()
        if is_now != self.status and (not is_now or not self.status or self.mic != "off" or now - self.status_at > HOLD):
            self.status, self.status_at = is_now, now

    def draw_mini(self, now, dt):
        """Returns whether the pill is changing size."""
        ending = self.mic == "finishing" and self.after == "drop"
        stop = self.working() or bool(self.marks.items) or self.mic != "off" and not ending
        label = self.status or self.crew.label() or ("Ready" if self.hover else "")
        if self.mic == "on":
            self.sound(now, dt)     # the character listens to how loud it is
        note = self.usage_lines() if self.hover == "usage" else (self.said,) if self.mic != "off" and self.said else ()
        goal = art.mini_width(label, stop)
        self.wide += (goal - self.wide) * min(1, dt * 16)
        if abs(goal - self.wide) < 1 or not win.animations():
            self.wide = float(goal)
        key = ("mini", label, stop, self.hover, self.pressed(), self.used(), round(self.wide),
               self.look, note)
        self.bar.move(self.bx, self.by)
        if key != self.bar_key:
            self.bar_key = key
            img, areas, self.bottom = art.mini(*key[1:])
            x = (art.WINDOW[0] - img.width) // 2
            self.areas = {n: (a + x, b, c + x, d) for n, (a, b, c, d) in areas.items()}
            self.bar.picture(img, x, 0)
        self.bar.fade(1)
        return self.wide != goal

    def draw_change(self, dt):
        """The bar shrinks to the small character, or grows back out of it."""
        goal = 0.0 if self.bar_shown else 1.0
        self.morph += max(-dt / SHRINK, min(dt / SHRINK, goal - self.morph)) if win.animations() else goal - self.morph
        t = self.morph
        eased = 4 * t ** 3 if t < 0.5 else 1 - (2 - 2 * t) ** 3 / 2
        if self.slide:
            a, b = self.slide
            self.bx = round(b + (a - b) * eased)
        self.areas, self.bar_key = {}, None
        self.bar.move(self.bx, self.by)
        if t != goal:
            self.bar.picture(art.morph(eased, self.inside, self.used(), self.look))
            self.bar.fade(1)
            return
        self.slide = self.inside = None
        if self.bar_shown:
            self.place_entry()
            self.draw_bar()
            if self.mic == "off":
                self.root.attributes("-alpha", 0.999)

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
            layer, msg, wp, x, y = win.events.pop(0)
            if layer is self.crew.layer:
                self.crew.mouse(msg, x, y)
                continue
            if layer is self.pick and self.pick.at:
                x, y = x + self.pick.at[0] - self.bx, y + self.pick.at[1] - self.by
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
        choosing = self.choosing is not None    # then Esc only keeps the old key
        if choosing:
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
        if front != self.last_front:
            self.last_front = front
            win.back_on_top([self.entry_hwnd if self.bar_shown else self.bar.hwnd, self.crew.layer.hwnd, *([self.pick.hwnd] if self.pick_open else []), *self.marks.windows(),
                              *self.crew.windows()[1:],
                              self.captions.layer.hwnd, self.cursor.layer.hwnd])

        self.shield.want(self.holding or self.shield.down)
        esc = win.is_down(0x1B) or self.shield.down
        if esc and not self.esc_down and now - self.hands.desk.sent_esc > 0.5 and not choosing:
            if self.picking:
                self.picking = False
            else:
                self.marks.fade_away()
            if self.mic in ("starting", "on"):
                self.stop_listening("drop")
            elif now - self.esc_at < 1 and self.working():
                self.stop()
            self.esc_at = now
        self.esc_down = esc

        self.follow_work(now)
        self.follow_permissions(now)
        self.follow_usage(now)
        moving = self.follow_ring(dt)
        self.follow_status(now)
        moving = self.follow_buddy(now, dt) or moving
        if self.morph != (0.0 if self.bar_shown else 1.0):
            self.draw_change(dt)
            moving = True
        mx, my = win.cursor_pos()
        mx, my = mx - self.bx, my - self.by
        over = [n for n, (a, b, c, d) in self.areas.items() if a <= mx < c and b <= my < d]
        self.hover = next((n for n in over if n not in (("buddy", "bar", "card", "panel") if self.bar_shown else ())), None)
        if not self.yielding:
            self.bar.let_clicks_through(not over and not self.drag)
            self.pick.let_clicks_through("panel" not in over)
        if self.bar_shown and self.morph == 0:
            if self.picking and win.is_down(1) and "panel" not in over and "picker" not in over:
                self.picking = False
            moving = self.follow_panel(now, dt) or moving
            self.draw_bar(dt)
        elif self.pick_open:
            moving = self.follow_panel(now, dt) or moving
        if not self.bar_shown and self.morph == 1:
            moving = self.draw_mini(now, dt) or moving

        moving = self.marks.step(now) or moving
        shown = self.all_windows()
        if shown != self.hwnds:
            self.hwnds = shown
        if self.status == "Typing":
            self.ensure_cursor()
        on = self.work_at is not None or self.captions.showing() or self.cursor.path
        self.cursor.step(dt, 1 if on else 0, self.brain.busy and not self.cursor.path, self.look)
        m = px(art.BAR_M)
        own = (self.bx + m, self.by, self.bx + art.WINDOW[0] - m, self.by + self.bottom) if self.bar_shown else \
            (self.bx + art.WINDOW[0] // 2 - px(70), self.by, self.bx + art.WINDOW[0] // 2 + px(70), self.by + self.bottom)
        if self.pick_open and self.pick.at:
            (x, y), (wd, h) = self.pick.at, panel.size(self.problem, self.choosing is not None, keys.label(self.hold.combo), self.pick_key[-1])
            own = min(own[0], x), min(own[1], y), max(own[2], x + wd + 2 * m), max(own[3], y + h + 2 * m)
        moving = self.crew.step(now, dt, self.bx + art.WINDOW[0] / 2, self.by + self.bottom, self.screen_at((self.bx + art.WINDOW[0] / 2, self.by + m)),
                                self.pick_open > 0 and "panel" in over) or moving
        if row := self.crew.box():
            own = min(own[0], row[0]), min(own[1], row[1]), max(own[2], row[2]), max(own[3], row[3])
        self.captions.step(dt, self.cursor.pos, self.bounds(), own, self.crew.taken if self.captions.place == "cursor" else None)
        return bool(on or moving or self.cursor.alpha > 0.01 or self.captions.alpha > 0.01 or self.drag
                    or self.mic != "off" or 0 < self.opened < 1)

    def bounds(self):
        """The screen Claude's cursor is on."""
        return self.screen_at(self.cursor.pos)

    def screen_at(self, spot):
        x, y = spot or (0, 0)
        every = self.all_screens()
        return next((s for s in every if s[0] <= x < s[2] and s[1] <= y < s[3]), every[0])

    def all_screens(self):
        """[(left, top, right, bottom)], the main one first."""
        if not hasattr(self, "screens"):
            self.screens = [(m["left"], m["top"], m["left"] + m["width"], m["top"] + m["height"])
                            for m in self.hands._screens()]
        return self.screens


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
