"""Bloom's agents: several Claudes at work at the same time. Each has its own cursor, hat, captions and part of the screen."""
import re
import threading
import time

import art
import pixel
from art import px
from brain import Brain
from cursors import Captions, Cursor
from hands import DOING, Hands
from system import win

NAMES = tuple(pixel.HATS)
LINGER = 5       # seconds that the row stays after the last one has finished
HOLD = 0.45      # what an agent is doing stays readable at least this long


def places(count, screens):
    """[(screen number, (left, top, right, bottom))], a part of the screens for each agent. screens: what the taskbars leave free.
    Two share a screen side by side; more spread over the other screens first, and only then get smaller parts."""
    used = min(len(screens), max(1, -(-count // 2)))
    out = []
    for s in range(used):
        n = count // used + (s < count % used)
        left, top, right, bottom = screens[s]
        across = n if n <= 3 else -(-n // 2)
        down = -(-n // across)
        for i in range(n):
            col, row = i % across, i // across
            wide = across if row < down - 1 or not n % across else n % across
            out.append((s + 1, (left + (right - left) * col // wide, top + (bottom - top) * row // down,
                                left + (right - left) * (col + 1) // wide, top + (bottom - top) * (row + 1) // down)))
    return out


class Agent:
    """One of them. To its hands it looks like Bloom itself, but what they show goes to its own cursor and captions."""

    def __init__(self, bloom, number, name, task, place, start):
        self.bloom, self.number, self.name, self.task = bloom, number, name, task
        self.cursor, self.captions = Cursor(name), Captions(bloom.captions.size, "cursor")
        self.cursor.pos = start
        self.buddy, self.look = pixel.Buddy(), pixel.IDLE
        self.making, self.status, self.status_at = "", "Thinking", 0.0
        self.state, self.ended = "busy", 0.0        # then done, stopped or failed
        self.brain = Brain(bloom.settings, lambda kind, value: self.post("brain", (kind, value)), number, name)
        self.brain.chat = bloom.brain.chat
        self.hands = Hands(self, bloom.hands.desk, *place)
        (_, (left, top, right, bottom)) = place
        self.cursor.go((left + right) / 2 - px(60), top + (bottom - top) * 0.42, start, threading.Event(), 0.6)

    # -- called by its hands, from other threads
    @property
    def hwnds(self):
        return self.bloom.hwnds

    def post(self, kind, value=None):
        if kind == "marks":
            self.bloom.post(kind, value)
        else:
            self.bloom.post("crew", (self, kind, value))

    def glide(self, x, y):
        arrived = threading.Event()
        self.post("glide", (x, y, arrived))
        return arrived

    def ask(self, question):
        return self.bloom.ask(f"{self.name}: {question}")

    def out_of_the_way(self, x, y):
        return self.bloom.out_of_the_way(x, y)

    def give_focus_back(self):
        self.bloom.give_focus_back()

    # -- on the main thread
    def work(self, wish):
        text = f"Your part, as {self.name}: {self.task}\n\nThe user asked for this: \"{wish[:1500]}\"\nThe others do the rest of it."
        if self.hands.screen != 1:
            text += f"\nYour windows are on screen {self.hands.screen}, so look at that one."

        def go():
            try:
                self.brain.send(text, wanted=lambda: self.state == "busy")
            except OSError as e:
                self.post("brain", ("error", f"This agent couldn't start: {e}"))
                self.post("brain", ("done", ""))
        threading.Thread(target=go, daemon=True).start()

    def end(self, state):
        if self.state != "busy":
            return
        self.state, self.ended = state, time.monotonic()
        self.hands.epoch += 1
        self.cursor.halt()
        self.brain.stop()
        self.hands.desk.leave(self.hands)

    def handle(self, kind, v):
        if kind == "ask_done":
            self.bloom.handle(kind, v)
        elif self.state != "busy":
            if kind == "glide":
                v[2].set()
        elif kind == "glide":
            self.cursor.go(v[0], v[1], self.cursor.pos, v[2], self.bloom.settings["cursor_speed"])
        elif kind == "jump":
            self.cursor.pos = v
        elif kind == "ripple":
            self.cursor.ripple_at = time.monotonic()
        elif kind == "caption":
            self.captions.set(v)
        elif kind == "brain":
            event, value = v
            if event in ("text_start", "making"):
                self.making = value
            if event == "text_start":
                self.captions.set("", live=True)
            elif event == "text":
                self.captions.add(value)
            elif event in ("error", "limit"):
                self.captions.set("I've reached your Claude usage limit." if event == "limit" else value[:220])
                self.end("failed")
            elif event == "done" and not self.brain.busy:
                self.captions.live = False
                self.end("done")

    def doing(self):
        if self.state != "busy":
            return {"done": "Done", "stopped": "Stopped"}.get(self.state, "Couldn't finish")
        if self.hands.waiting:
            return "Waiting its turn"
        if self.hands.now:
            return DOING.get(self.hands.now, "Working")
        return self.making or ("Answering" if self.captions.live else "Thinking")

    def step(self, now, dt, taken):
        is_now = self.doing()
        if is_now != self.status and (self.state != "busy" or now - self.status_at > HOLD):
            self.status, self.status_at = is_now, now
        busy = self.state == "busy"
        self.look = self.buddy.step(now, dt, pixel.act(self.status, busy), 0.0, win.animations())
        self.cursor.step(dt, 1 if busy or self.captions.showing() else 0, False, self.look)
        self.captions.step(dt, self.cursor.pos, self.bloom.screen_at(self.cursor.pos), None, taken)

    def moving(self):
        return self.cursor.alpha > 0.01 or self.captions.alpha > 0.01

    def close(self):
        self.end("stopped")
        self.cursor.layer.close()
        self.captions.layer.close()


class Crew:
    """All of them, and the row under the bar that shows who is doing what. Each has a stop button there."""

    def __init__(self, bloom):
        self.bloom, self.agents, self.number = bloom, [], 0
        self.layer = win.Layer(art.CREW)
        self.areas, self.key, self.alpha, self.at, self.end = {}, None, 0.0, None, 0
        self.taken = None       # where the row and the agents' captions are, which Claude's own have to leave free
        self.told = True        # Claude has been told what they did

    def busy(self):
        return [a for a in self.agents if a.state == "busy"]

    def windows(self):
        return [self.layer.hwnd] + [h for a in self.agents for h in (a.captions.layer.hwnd, a.cursor.layer.hwnd)]

    def start(self, tasks, wish):
        """Returns their names. The first ones start together."""
        busy = self.busy()
        if len(busy) + len(tasks) > len(NAMES):
            raise ValueError(f"Bloom can have {len(NAMES)} agents at work, and {len(busy) or 'none'} of them already are. "
                             "Tell the user, and start fewer if they agree.")
        for agent in [a for a in self.agents if a.state != "busy"]:
            agent.close()
        self.agents, desk = list(busy), self.bloom.hands.desk
        if not busy:
            desk.gather()
        free = [n for n in NAMES if n not in [a.name for a in busy]]
        screens = [self.bloom.free_screen(s) for s in self.bloom.all_screens()]
        spots = places(len(busy) + len(tasks), screens)[len(busy):]
        x, y = self.bloom.home()
        for i, (task, place) in enumerate(zip(tasks, spots)):
            self.number += 1
            self.agents.append(Agent(self.bloom, self.number, free[i], task, place, (x + i * px(110), y + px(60))))
        self.told = False
        for agent in self.agents[len(busy):]:
            agent.work(wish)
        return [a.name for a in self.agents[len(busy):]]

    def stop(self, who="all"):
        """who: a name or "all". Returns what happened, in words."""
        found = [a for a in self.busy() if who.lower() in ("all", a.name.lower())]
        for agent in found:
            agent.captions.set("Stopped.")
            agent.end("stopped")
        left = [a.name for a in self.busy()]
        return (f"Stopped: {', '.join(a.name for a in found)}." if found else "No agent with that name is at work.") + \
            (f" Still at work: {', '.join(left)}." if left else "")

    def meant(self, text):
        """Whom the user wants to stop, if that is all they say. Then Claude needn't be asked."""
        said = re.sub(r"[^a-z ]", "", text.lower())
        said = re.sub(r"^(please |ok |okay |hey )*|( please| now)*$", "", said).strip()
        if not self.busy() or not (m := re.fullmatch(r"(?:stop|cancel) (?:the )?(.+?)(?: agents?)?", said)):
            return None
        if m[1] in ("all", "everyone", "everything", "everybody", "both", "them", "them all", "all of them", "both of them", "all the", "agents"):
            return "all"
        return next((a.name for a in self.busy() if a.name.lower() == m[1]), None)

    def news(self):
        """For Claude, in front of the user's next message."""
        if self.told or not self.agents:
            return ""
        self.told = not self.busy()
        return "\n".join(["[About the agents you started]", *(
            f"- {a.name} ({a.task[:200]}): " + ("still at work" if a.state == "busy" else f"{a.doing().lower()}. {a.brain.said[:600]}".strip())
            for a in self.agents), "[The user's new message]", ""])

    def label(self):
        n = len(self.busy())
        return f"{n} agent{'s' if n > 1 else ''}" if n else ""

    def mouse(self, msg, x, y):
        hit = next((n for n, (a, b, c, d) in self.areas.items() if a <= x < c and b <= y < d), None)
        if msg == 0x201 and hit and hit.startswith("stop:"):
            self.stop(hit[5:])

    def step(self, now, dt, x, y, room, over_panel):
        """x, y: the middle of the row's top. room: the screen it has to stay on. Returns whether anything moves."""
        self.taken = None
        if not self.agents:
            return False
        busy = self.busy()
        if not busy and self.bloom.hands.desk.crowded:      # the last one has just ended
            desk = self.bloom.hands.desk
            desk.crowded, desk.last = False, None
            states = {a.state for a in self.agents}
            if len(self.agents) > 1 and not self.bloom.busy() and self.bloom.mic == "off":
                self.bloom.say(("Both" if len(self.agents) == 2 else f"All {len(self.agents)}") + " agents are done." if states == {"done"}
                               else "Stopped." if states == {"stopped"} else "Your agents have finished.")
        self.taken = [self.box()]
        for agent in self.agents:
            agent.step(now, dt, self.taken)
        moving = any(a.moving() for a in self.agents)
        show = bool(busy) or now - max(a.ended for a in self.agents) < LINGER
        self.alpha += max(-dt / 0.25, min(dt / 0.18, (1 if show else 0) - self.alpha)) if win.animations() else (1 if show else 0) - self.alpha
        if not show and self.alpha <= 0.01 and not moving:
            if self.bloom.brain.agent == 0 and not self.told:
                self.bloom.brain.news = self.news()     # kept for later; they themselves can go
            for agent in self.agents:
                agent.close()
            self.agents, self.key, self.at = [], None, None
            self.layer.hide()
            return False
        mx, my = win.cursor_pos()
        inside = self.at and not over_panel and show
        over = next((n for n, (a, b, c, d) in self.areas.items()
                     if inside and a <= mx - self.at[0] < c and b <= my - self.at[1] < d), None)
        if not self.bloom.yielding:
            self.layer.let_clicks_through(not over)
        key = tuple((a.name, a.status, a.state == "busy") for a in self.agents), over
        if key != self.key:
            self.key = key
            img, self.areas, self.end = art.crew(*key)
            self.layer.picture(img)
        top = y + px(4)
        if top + self.end > room[3]:
            top = self.bloom.by + (px(art.BAR_M) if self.bloom.bar_shown else 0) - self.end - px(4)
        self.at = round(x - art.CREW[0] / 2), round(top)
        self.layer.move(*self.at)
        self.layer.fade(self.alpha)
        return moving or 0 < self.alpha < 1

    def box(self):
        """What the row covers on the screen."""
        if not self.agents or not self.at or not self.areas:
            return None
        x, y = self.at
        return (x + min(a[0] for a in self.areas.values()), y, x + max(a[2] for a in self.areas.values()), y + self.end)

    def close(self):
        for agent in self.agents:
            agent.brain.stop()
