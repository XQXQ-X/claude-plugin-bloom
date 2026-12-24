"""What Bloom draws on the screen to show someone the way: arrows, lines, boxes and numbered steps.

Every mark has a small see-through window of its own that clicks go straight through. Places are real pixels, so they line up on
every screen; only the size of a mark follows the scale of the screen it is on."""
import functools
import math
import time

import numpy as np
from PIL import Image, ImageDraw

import art
from icons import cover, curve, distance, round_box
from system import win

KINDS = ("arrow", "line", "box", "step")
MOST = 12                       # marks at once
DRAW, APART, FADE = 0.42, 0.16, 0.25   # seconds to draw one, between two, and to fade away
CORE, RIM = 5.0, 9.0            # how thick a line is, without and with its pale edge
SOFT = 9.0                      # how far the shadow reaches
HEAD = 15.0
GAP = 7.0                       # an arrow stops just short of what it points at


def _partial(points, part):
    """The first part of a line, 0 to 1 by length."""
    lengths = [math.dist(a, b) for a, b in zip(points, points[1:])]
    left, out = sum(lengths) * part, [points[0]]
    for a, b, n in zip(points, points[1:], lengths):
        if n >= left:
            t = left / n if n else 0
            return out + [(a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t)]
        out.append(b)
        left -= n
    return out


def _strokes(size, lines, k):
    """Lines in Bloom's colours with a pale edge and a soft shadow, so that they show up on anything."""
    reach = (RIM / 2 + SOFT) * k + 2
    d = distance(size, lines, reach)
    down = np.full_like(d, 1e6)
    dy = max(1, round(2 * k))
    down[dy:] = d[:-dy]
    core, rim = cover(d, CORE * k / 2), cover(d, RIM * k / 2)
    dark = 0.34 * np.clip(1 - (down - RIM * k / 2) / (SOFT * k), 0, 1) ** 2
    rim, dark = rim * (1 - core), dark * (1 - np.maximum(rim, core))
    alpha = core + rim + dark
    x, y = np.linspace(0, 1, size[0])[None, :], np.linspace(0, 1, size[1])[:, None]
    t = ((x + y) / 2)[..., None]
    color = np.array(art.EMBER) * (1 - t) + np.array((255, 138, 60)) * t
    rgb = color * core[..., None] + np.array(art.CREAM) * rim[..., None] + np.array(art.NIGHT) * dark[..., None]
    rgb /= np.maximum(alpha, 1e-6)[..., None]
    return Image.fromarray(np.dstack([rgb, alpha * 255]).round().clip(0, 255).astype(np.uint8), "RGBA")


def _bounds(points, room):
    xs, ys = [p[0] for p in points], [p[1] for p in points]
    return (math.floor(min(xs) - room), math.floor(min(ys) - room), math.ceil(max(xs) + room), math.ceil(max(ys) + room))


class Item:
    """One window's worth. box: where it is on the screen. draw(part): its picture when it is 0 to 1 drawn."""

    def __init__(self, box, draw, delay):
        self.box, self.draw, self.delay = box, draw, delay
        self.layer = self.drawn = None


def _line(points, k, delay, head=False):
    room = (RIM / 2 + SOFT + 3) * k + (HEAD * k if head else 0)
    box = _bounds(points, room)
    size = box[2] - box[0], box[3] - box[1]
    here = [(x - box[0], y - box[1]) for x, y in points]

    def draw(part):
        line = _partial(here, max(part, 0.02))
        lines = [line]
        if head:
            end = line[-1]
            back = next((p for p in reversed(line) if math.dist(p, end) > 3 * k), line[0])
            turn, long = math.atan2(end[1] - back[1], end[0] - back[0]), HEAD * k * min(1, part * 3)
            lines.append([(end[0] - long * math.cos(turn + a), end[1] - long * math.sin(turn + a)) if a else end
                          for a in (0.62, 0, -0.62)])
        return _strokes(size, lines, k)
    return Item(box, draw, delay)


@functools.lru_cache(64)
def _disc(number, k):
    """A numbered step at its full size."""
    r, edge = 16 * k, 2.5 * k
    n = math.ceil((r + SOFT * k + 3) * 2)
    img, c = Image.new("RGBA", (n, n)), n / 2
    x, y = np.arange(n)[None, :] + 0.5 - c, np.arange(n)[:, None] + 0.5 - c
    dark = 0.36 * np.clip(1 - (np.hypot(x, y - 2 * k) - r) / (SOFT * k), 0, 1) ** 2
    img.paste((*art.NIGHT, 0), (0, 0, n, n))
    img.putalpha(Image.fromarray((dark * 255).astype(np.uint8), "L"))
    art.pill(img, (c - r, c - r, c + r, c + r), r, art.CREAM)
    r -= edge
    art.pill(img, (c - r, c - r, c + r, c + r), r, art.gradient((math.ceil(r * 2) + 2,) * 2, art.EMBER, (255, 122, 48)))
    ImageDraw.Draw(img).text((c, c), str(number), font=art.font_px(round((17 if number < 10 else 14) * k)),
                             fill=(255, 255, 255), anchor="mm")
    return img


def _step(at, number, k, delay):
    full = _disc(number, k)
    half = full.width // 2
    x, y = round(at[0]) - half, round(at[1]) - half

    def draw(part):
        if part >= 1:
            return full
        grown = 1 + 2.2 * (part - 1) ** 3 + 1.2 * (part - 1) ** 2  # a little too large, then right
        n = max(2, round(full.width * max(0.05, grown)))
        out, small = Image.new("RGBA", full.size), full.resize((n, n), Image.BICUBIC)
        at = (full.width - n) // 2
        if at >= 0:
            out.paste(small, (at, at))
            return out
        return small.crop((-at, -at, full.width - at, full.width - at))
    return Item((x, y, x + full.width, y + full.height), draw, delay)


def label_size(text, k):
    f = art.font_px(round(14 * k))
    return round(f.getlength(text) + 24 * k), round(28 * k)


def _label(text, x, y, k, delay, screen):
    """x, y: its top left. It is moved so that all of it is on the screen."""
    wd, h = label_size(text, k)
    edge, m = 6 * k, math.ceil(SOFT * k)
    x = round(max(screen[0] + edge, min(x, screen[2] - wd - edge)))
    y = round(max(screen[1] + edge, min(y, screen[3] - h - edge)))
    img = Image.new("RGBA", (wd + 2 * m, h + 2 * m))
    art.shadow(img, art.rounded(wd, h, h / 2), 4 * k / art.S, 2 * k / art.S, 0.34, (m, m))
    art.pill(img, (m, m, m + wd, m + h), h / 2, art.NIGHT, 0.95)
    ImageDraw.Draw(img).text((m + wd / 2, m + h / 2), text, font=art.font_px(round(14 * k)), fill=art.CREAM, anchor="mm")

    def draw(part):
        if part >= 1:
            return img
        out = img.copy()
        out.putalpha(img.getchannel("A").point(lambda a: int(a * part)))
        return out
    return Item((x - m, y - m, x + wd + m, y + h + m), draw, delay)


def plan(marks):
    """Turns marks into Items, those underneath first. A mark: {"kind", "at", "to" or None, "number", "label", "screen": its
    edges (left, top, right, bottom), "k": the scale of that screen}. All places are real pixels."""
    under, over = [], []
    for i, m in enumerate(marks):
        (x, y), k, screen, delay, kind = m["at"], m["k"], m["screen"], i * APART, m["kind"]
        text, to = m.get("label") or "", m.get("to")
        wd, h = label_size(text, k) if text else (0, 0)
        if kind == "step":
            over.append(_step((x, y), m["number"], k, delay))
            left = x + 23 * k if x + 23 * k + wd < screen[2] else x - 23 * k - wd
            spot = left, y - h / 2
        elif kind == "arrow":
            if not to:  # from the side with the most room
                mid = (screen[0] + screen[2]) / 2, (screen[1] + screen[3]) / 2
                to = x + (120 if x < mid[0] else -120) * k, y + (84 if y < mid[1] else -84) * k
            far = max(1.0, math.dist(to, (x, y)))
            ux, uy = (x - to[0]) / far, (y - to[1]) / far
            stop = min(GAP * k, far / 3)
            tip = x - ux * stop, y - uy * stop
            bend = min(34 * k, far * 0.16) * (1 if ux >= 0 else -1)
            handles = [(to[0] + (tip[0] - to[0]) * t + uy * bend, to[1] + (tip[1] - to[1]) * t - ux * bend) for t in (1 / 3, 2 / 3)]
            under.append(_line([tuple(to)] + curve(to, *handles, tip, 40), k, delay, True))
            spot = to[0] - wd / 2 - ux * wd * 0.5, to[1] - h / 2 - uy * (h / 2 + 10 * k)
        elif kind == "line":
            under.append(_line([(x, y), tuple(to)], k, delay))
            spot = (x + to[0] - wd) / 2, min(y, to[1]) - h - 10 * k if abs(y - to[1]) < 60 * k else (y + to[1] - h) / 2
        else:
            x0, x1, y0, y1 = min(x, to[0]), max(x, to[0]), min(y, to[1]), max(y, to[1])
            pad = 5 * k
            r = min(12 * k, (x1 - x0) / 2 + pad, (y1 - y0) / 2 + pad)
            under.append(_line(round_box(x0 - pad, y0 - pad, x1 + pad, y1 + pad, r), k, delay))
            above = y0 - pad - h - 9 * k
            spot = x0 - pad, above if above > screen[1] else y1 + pad + 9 * k
        if text:
            over.append(_label(text, *spot, k, delay + DRAW * 0.6, screen))
    return under + over


class Marks:
    """The marks on the screen now. Only for the main thread."""

    def __init__(self):
        self.items, self.since, self.until = [], 0.0, 0.0

    def show(self, marks, seconds, now=None):
        self.clear()
        self.since = now or time.monotonic()
        self.items = plan(marks)
        self.until = self.since + max((i.delay for i in self.items), default=0) + DRAW + seconds

    def windows(self):
        return [i.layer.hwnd for i in self.items if i.layer]

    def fade_away(self):
        self.until = min(self.until, time.monotonic())

    def clear(self):
        for i in self.items:
            if i.layer:
                i.layer.close()
        self.items = []

    def step(self, now):
        """Returns whether anything is moving."""
        if not self.items:
            return False
        if now >= self.until + FADE:
            self.clear()
            return False
        still, alpha = not win.animations(), min(1.0, 1 - (now - self.until) / FADE)
        moving = alpha < 1
        for i in self.items:
            part = 1.0 if still else max(0.0, min(1.0, (now - self.since - i.delay) / DRAW))
            if not part:
                moving = True
                continue
            if i.drawn != part:
                if not i.layer:
                    i.layer = win.Layer((i.box[2] - i.box[0], i.box[3] - i.box[1]))
                    i.layer.move(i.box[0], i.box[1])
                i.layer.picture(i.draw(1 - (1 - part) ** 3))
                i.drawn, moving = part, moving or part < 1
            i.layer.fade(alpha)
        return moving
