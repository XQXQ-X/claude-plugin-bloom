"""A cursor of Claude's and the captions that go with it. Claude has one of each, and so has every agent."""
import math
import re
import time

import art
from art import S, px
from system import win


class Cursor:
    """Claude's cursor. It sets off fast, lands softly, leans into its movement, and floats a little while it waits."""

    def __init__(self, hat=""):
        self.hat = hat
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

    def step(self, dt, want, thinking, look):
        """look: how the character beside it is held."""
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
        key = (round(self.lean * 2) / 2, look, round(press, 2), ripple, stretch, (fx, fy))
        if key != self.last:
            self.last = key
            self.layer.picture(art.cursor(*key, self.hat))
        self.layer.move(math.floor(x), math.floor(y))
        self.layer.fade(self.alpha)


class Captions:
    """Words appear one after another, beside the cursor or wherever the user wants them."""

    PACE = 0.06   # seconds between words

    def __init__(self, size, place):
        self.layer = None
        self.look(size, place)
        self.text, self.born = "", []
        self.box, self.alpha, self.at = None, 0.0, None
        self.next = self.end = 0.0
        self.live = False

    def look(self, size, place):
        """size: of the letters. place: one of PLACES, or the (x, y) of a spot in real pixels. The window is made anew to fit."""
        if self.layer:
            self.layer.close()
        self.size, self.place = size, place
        self.wide, self.tall = art.caption_room(size)
        self.layer = win.Layer((self.wide + 2 * px(art.CAP_M) + 4, self.tall + 2 * px(art.CAP_M) + 4))
        self.last = self.box = self.at = None

    def spot(self, bounds, box, bar):
        """Where the words' box belongs when it isn't beside the cursor. bar: Bloom's own place, which stays free."""
        left, top, right, bottom = bounds
        wd, h = box
        edge = px(28)
        if isinstance(self.place, str):
            x = left + edge if "left" in self.place else right - edge - wd if "right" in self.place else (left + right - wd) / 2
            y = top + edge if "top" in self.place else bottom - edge - px(44) - h if "bottom" in self.place else (top + bottom - h) / 2
        else:
            x, y = self.place[0] - wd / 2, self.place[1] - h / 2
            x, y = max(left + px(8), min(x, right - wd - px(8))), max(top + px(8), min(y, bottom - h - px(8)))
        if x < bar[2] and x + wd > bar[0] and y < bar[3] and y + h > bar[1]:
            y = bar[3] + px(10)
        return x, y

    def set(self, text, live=False):
        self.text, self.born, self.live = clean(text), [], live
        self.next = 0
        self.end = time.monotonic() + 2

    def add(self, more):
        self.text += more

    def showing(self):
        return time.monotonic() < self.end

    def step(self, dt, tip, bounds, bar, taken=None):
        """taken: places (left, top, right, bottom) where these words may not go. Theirs is added."""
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
        lines, first, goal = art.caption_layout(words[:len(self.born)], self.size)
        if not self.box:
            self.box = goal
        else:
            k = min(1, dt * 16)
            self.box = tuple(g if abs(g - b) < 1.5 else b + (g - b) * k for b, g in zip(self.box, goal))
        # beside the cursor, on whichever side has room for the widest caption
        left, top, right, bottom = bounds
        wd, h = self.layer.size
        beside = self.place == "cursor"
        flip_x = beside and tip[0] + px(82) + self.wide > right
        flip_y = beside and tip[1] + px(40) + self.tall > bottom
        if beside:
            x = tip[0] - px(22) + px(art.CAP_M) - wd if flip_x else max(left, tip[0] + px(72) - px(art.CAP_M))
            y = tip[1] - px(20) + px(art.CAP_M) - h if flip_y else max(top, tip[1] + px(30) - px(art.CAP_M))
        else:
            x, y = (v - px(art.CAP_M) for v in self.spot(bounds, self.box, bar))
        if taken is not None:
            m, (bw, bh) = px(art.CAP_M), goal
            dx, dy = wd - m - bw if flip_x else m, h - m - bh if flip_y else m
            for a, b, c, d in sorted((t for t in taken if t), key=lambda t: t[1]):
                if x + dx < c and x + dx + bw > a and y + dy < d + px(6) and y + dy + bh > b:
                    y = d + px(8) - dy
            if y + dy + bh > bottom:        # no room left below them
                y = min((t[1] for t in taken if t and x + dx < t[2] and x + dx + bw > t[0]), default=bottom) - px(8) - bh - dy
            taken.append((x + dx, y + dy, x + dx + bw, y + dy + bh))
        k = min(1, dt * 14)
        self.at = (x, y) if not self.at or not beside else tuple(a + (g - a) * k for a, g in zip(self.at, (x, y)))
        self.layer.move(*self.at)
        # redraw only while a word is still settling or the box is changing size
        key = (len(self.born), first, tuple(map(round, self.box)), flip_x, flip_y, id(self.born))
        if key != self.last or now - self.born[-1] < 0.8:
            self.last = key
            img = art.caption(lines, first, [now - b for b in self.born], self.box, self.size)
            self.layer.picture(img, wd - img.width if flip_x else 0, h - img.height if flip_y else 0)
        self.layer.fade(self.alpha)


def clean(text):
    """Captions are plain words."""
    return re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", re.sub(r"[*`#]+", "", text))
