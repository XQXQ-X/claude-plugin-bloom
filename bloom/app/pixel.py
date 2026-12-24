"""Bloom's little pixel character, drawn in code on a grid of 26 by 20.

Every square of the grid becomes a whole number of real pixels, so its edges are clean at every display scale. It only has to be drawn
again when a square changes, a few times a second at most. How it is held is a "look": a short tuple that says everything there is
to draw, so two equal looks are the same picture."""
import functools

import numpy as np
from PIL import Image

W, H = 26, 20
BRIM = 5                           # rows a hat adds on top
CLEAR, BODY, SHADE, INK, PAPER, LINE, AMBER, RED, BLUE, GREEN, PURPLE = range(11)
COLORS = np.array([(0, 0, 0, 0), (217, 119, 87, 255), (182, 90, 62, 255), (30, 21, 17, 255), (253, 251, 248, 255),
                   (158, 144, 133, 255), (242, 158, 56, 255), (222, 62, 36, 255),
                   (58, 120, 214, 255), (62, 150, 98, 255), (138, 92, 204, 255)], np.uint8)
FULL = 4                           # steps in which it takes something up or puts it away
RATE = {"idle": 10, "listening": 8, "thinking": 8, "typing": 9, "writing": 8}      # pictures a second, at most
TAKE, PUT, STAY = 0.24, 0.16, 0.7  # seconds to take something up, to put it away, and to keep at it before the next thing


# ---------------------------------------------------------------- what it does, picture by picture

def _blink(n, every):
    return n % every in (every - 3, every - 2)


def _idle(n, loud):
    """Breathes, and blinks now and then."""
    return int(n % 34 >= 18), int(_blink(n, 47))


def _listening(n, loud):
    """Leans in further while there is a voice, and little waves reach its hand."""
    speaks = loud > 0.22
    return 2 if speaks else 1, 1 + n // 2 % 3 if speaks else 0, int(_blink(n, 37))


SMASH = (1, 2, 2, 3, 4, 3, 4, 3, 4, 4, 5, 5)    # button up, arm up, arm up, hit, lift, hit, lift, hit, ...


def _thinking(n, loud):
    """The dots move all the time. Every seven seconds or so it hits its button a few times."""
    n %= 56
    return n // 2 % 4, SMASH[n - 30] if 30 <= n < 30 + len(SMASH) else 0, int(_blink(n, 26))


def _typing(n, loud):
    """Both hands, not quite evenly, with a short rest. The lines on the screen move up."""
    beat = n % 18
    return (0 if beat > 15 else 1 + n % 2), n // 3 % 6, int(_blink(n, 41))


def _writing(n, loud):
    """Along a line, then on to the next one. When the paper is full it takes a new one."""
    n %= 24
    return n // 8, n % 8, int(n == 14)


ACTS = {"idle": _idle, "listening": _listening, "thinking": _thinking, "typing": _typing, "writing": _writing}
STILL = {"idle": 0, "listening": 0, "thinking": 6, "typing": 0, "writing": 20}      # the picture that says it best, for when nothing may move
IDLE = ("idle", 0, 0, 0)

# what the character does while the pill says this. Anything else that is work makes it think.
SHOWS = {"One moment": "listening", "Listening": "listening", "No sound": "listening", "Sending": "listening",
        "Writing it down": "writing", "Writing": "writing", "Answering": "writing",
        "Coding": "typing", "Typing": "typing", "Pressing keys": "typing", "Clicking": "typing", "Scrolling": "typing",
        "Dragging": "typing", "Opening a page": "typing",
        "Waiting its turn": "idle", "Stopping": "idle", "Waiting for you": "idle", "Needs you": "idle"}


def act(status, working):
    """What the character does for a status, such as "Clicking"."""
    return SHOWS.get(status, "thinking" if working else "idle")


class Buddy:
    """Follows what Bloom is doing, and puts one thing away before it takes up the next."""

    def __init__(self):
        self.state, self.since, self.held, self.changing = "idle", 0.0, 0.0, False

    def step(self, now, dt, want, loud=0.0, smooth=True):
        """want: what Bloom is doing. loud: 0 to 1, the voice. smooth: whether things may move. Returns the look."""
        if not smooth:
            self.state, self.held, self.changing = want, 1.0, False
            return (want, FULL, *ACTS[want](STILL[want], 0.0))
        self.changing = want != self.state and (now - self.since > STAY or want in ("idle", "listening") or self.state == "idle")
        if self.changing:
            self.held -= dt / PUT
            if self.held <= 0 or self.state == "idle":
                self.state, self.since, self.held = want, now, 0.0
        elif self.held < 1:
            self.held, self.changing = min(1.0, self.held + dt / TAKE), True
        n = int((now - self.since) * RATE[self.state])
        held = FULL if self.state == "idle" else max(0, round(self.held * FULL))
        return (self.state, held, *ACTS[self.state](n, loud))


# ---------------------------------------------------------------- drawing

def _box(g, x, y, wd, h, color):
    g[max(0, y):max(0, min(H, y + h)), max(0, x):max(0, x + wd)] = color


def _body(g, x=6, lean=0, up=0, down=0, look=0, blink=False, left=True, right=True):
    """x: its left side. lean: how far its head is to the right of its feet. up, down: taller or flatter by a square.
    look: where its eyes go. left, right: whether that arm just hangs there. Returns the shift of a row, and where its head
    begins: the left end and the top row."""
    top = 9 - up + down

    def at(y):
        return x + round(lean * (16 - y) / 7)
    for y in range(top, 17):
        _box(g, at(y), y, 14, 1, BODY)
    for leg in (0, 3, 9, 12):
        _box(g, x + leg, 17, 2, 3, BODY)
    if left:
        _box(g, at(13) - 3, 12 - up + down, 3, 3, BODY)
    if right:
        _box(g, at(13) + 14, 12 - up + down, 3, 3, BODY)
    eye = at(top + 2) + look
    for dx in (2, 10):
        _box(g, eye + dx, top + (3 if blink else 2), 2, 1 if blink else 2, INK)
    return at, (at(top), top)


def _draw_idle(g, held, breath, blink):
    return _body(g, up=breath, blink=blink)[1]


def _draw_listening(g, held, lean, wave, blink):
    lean = round(lean * held / FULL)
    x = 6 - held * 3 // FULL
    at, head = _body(g, x=x, lean=lean, look=held // 2 and 1, blink=blink, right=held < 2)
    if held < 2:
        return head
    x = at(10) + 14
    _box(g, at(13) + 13, 11, x + 3 - at(13) - 13, 3, BODY)     # the arm is up, and the hand makes a cup behind the ear that opens to the sound
    _box(g, x, 6, 3, 5, SHADE)
    _box(g, x + 2, 7, 1, 3, CLEAR)
    for i in range(min(wave, 2) if held == FULL else 0):
        _box(g, x + 4 + 2 * i, 8 - i, 1, 2 + 2 * i, AMBER)
    return head


def _draw_thinking(g, held, dot, hit, blink):
    down = int(hit in (3,))
    _, head = _body(g, down=down, blink=blink and not hit, look=1 if hit else 0, right=hit in (0, 1))
    if held >= 1:
        _box(g, 9, 7, 1, 1, LINE)
    if held >= 2:
        _box(g, 10, 6, 2, 1, LINE)
    if held >= 3:
        wide = 14 if held >= FULL else 8
        x = 13 - wide // 2 + 1
        _box(g, x + 1, 0, wide - 2, 6, LINE)
        _box(g, x, 1, wide, 4, LINE)
        _box(g, x + 1, 1, wide - 2, 4, PAPER)
    if held >= FULL:
        for i in range(3):
            _box(g, 10 + i * 3, 2 if dot == i else 3, 2, 1 if dot != i else 2, BODY if dot == i else LINE)
    if hit:
        _box(g, 20, 18, 6, 2, INK)     # the button
        _box(g, 21, 17 if hit != 3 else 18, 4, 1, RED)
        if hit in (2, 4, 5):
            high = 6 if hit == 2 else 9
            _box(g, 20, 12, 2, 2, BODY)
            _box(g, 21, high, 3, 14 - high, BODY)
            _box(g, 21, high, 3, 2, SHADE)
        elif hit == 3:
            _box(g, 20, 13, 3, 2, BODY)
            _box(g, 21, 14, 4, 2, BODY)
            _box(g, 21, 16, 4, 2, SHADE)
            for x, y in ((19, 16), (25, 15), (25, 12)):
                _box(g, x, y, 1, 1, AMBER)
    return head


CODE = (((0, 4), AMBER), ((1, 3), PAPER), ((1, 5), PAPER), ((2, 3), RED), ((1, 4), PAPER), ((0, 2), AMBER))


def _draw_typing(g, held, hands, scroll, blink):
    x = 6 - held
    _, head = _body(g, x=x, look=1, blink=blink, left=False, right=held < 2)
    if held < 2:
        return head
    y = 10 + (FULL - held) * 3         # the computer comes up from below
    _box(g, 16, y, 10, 8, INK)
    for i in range(3):
        (start, size), color = CODE[(i + scroll) % len(CODE)]
        _box(g, 18 + start, y + 2 + 2 * i, size, 1, color)
    _box(g, 13, y + 8, 13, 2, LINE)
    for i, hand in enumerate((12, 15)):
        _box(g, hand, y + (5 if hands == i + 1 else 6), 2, 2, SHADE)
    return head


def _draw_writing(g, held, row, along, blink):
    x = 6 - (held * 3 + 1) // FULL
    _, head = _body(g, x=x, look=1, blink=blink, right=held < 2)
    if held < 2:
        return head
    y = 8 + (FULL - held) * 4          # so does the paper
    _box(g, 17, y, 9, 12, LINE)
    _box(g, 18, y + 1, 7, 10, PAPER)
    for i in range(row + 1):
        _box(g, 19, y + 4 + 2 * i, min(5, along) if i == row else 5 - i % 2, 1, LINE)
    if held < FULL:
        _box(g, x + 14, 12, 2, 2, BODY)
        return head
    tip, line = 19 + (along if along < 6 else 3), y + 4 + 2 * row - int(along >= 6)     # lifted on its way to the next line
    hand = tip - 4, line - 5
    _box(g, x + 14, min(12, hand[1] + 1), 2, 3, BODY)
    _box(g, x + 14, hand[1] + 1, max(1, hand[0] + 1 - x - 14), 2, BODY)
    for i in range(1, 5):
        _box(g, tip - i, line - i, 2, 1, AMBER)
    _box(g, tip, line, 1, 1, INK)
    _box(g, *hand, 2, 3, SHADE)
    return head


DRAW = {"idle": _draw_idle, "listening": _draw_listening, "thinking": _draw_thinking, "typing": _draw_typing, "writing": _draw_writing}


# Bloom's helpers wear a hat, so that nobody mixes them up. Each one starts at the left end of the head, and its last row lies on the head.
HATS = {name: rows.split() for name, rows in {
    "Top Hat": """
....IIIIII....
....IIIIII....
....RRRRRR....
....IIIIII....
..IIIIIIIIII..
""", "Blue Cap": """
....UUUUUU......
..UUUUUUUUUU....
..UUPPUUUUUU....
..UUUUUUUUUU....
..UUUUUUUUUUUUUU
""", "Party Hat": """
.....AAAA.....
.....VVVV.....
....VVAAVV....
...VVVVVVVV...
..AAVVVVVVAA..
""", "Hard Hat": """
..............
.....AAAA.....
...AAPAAPAA...
...AAPAAPAA...
.AAAAAAAAAAAA.
""", "Green Beanie": """
......AA......
....GGGGGG....
..GGGGGGGGGG..
..GGGGGGGGGG..
..AAAAAAAAAA..
""", "Red Beret": """
..............
.........I....
...RRRRRRRR...
.RRRRRRRRRRRR.
...RRRRRRRR...
"""}.items()}
COLOR = {"I": INK, "R": RED, "U": BLUE, "P": PAPER, "A": AMBER, "V": PURPLE, "G": GREEN, "L": LINE}


def _wear(g, hat, head, bubble):
    """The same picture with room on top and the hat on its head. bubble: whether its thoughts have to move up."""
    tall = np.zeros((H + BRIM, W), np.uint8)
    tall[BRIM:] = g
    if bubble:
        tall[:BRIM + 8, :21] = 0
        tall[:8, :21] = g[:8, :21]
    x, top = head
    for y, row in enumerate(HATS[hat]):
        for i, c in enumerate(row):
            if c != "." and x + i < W:
                tall[top + y, x + i] = COLOR[c]
    return tall


@functools.lru_cache(1024)
def _grid(look, hat=""):
    g = np.zeros((H, W), np.uint8)
    head = DRAW[look[0]](g, *look[1:])
    return _wear(g, hat, head, look[0] == "thinking") if hat else g


def _paint(grid, k):
    return Image.fromarray(COLORS[grid].repeat(k, 0).repeat(k, 1), "RGBA")


@functools.lru_cache(400)
def draw(look, k, hat=""):
    """The whole grid, with k real pixels for each square. With a hat it is BRIM squares taller."""
    return _paint(_grid(look, hat), k)


SMALL = """
..BBBBBBBBBB..
..BBBBBBBBBB..
..BBIBBBBIBB..
BBBBIBBBBIBBBB
BBBBBBBBBBBBBB
..BBBBBBBBBB..
..BBBBBBBBBB..
..B.B....B.B..
..B.B....B.B..
"""


@functools.cache
def still(n):
    """The character standing still in a picture of n by n real pixels, for the tray and other small places."""
    small = np.array([[{"B": BODY, "I": INK}.get(c, CLEAR) for c in row] for row in SMALL.split()], np.uint8)
    whole = _grid(IDLE)[9:, 3:23]
    grid = whole if n >= 40 else max((small, whole), key=lambda g: (n // g.shape[1] * g.shape[1], g is small))
    pic = _paint(grid, max(1, n // grid.shape[1]))
    img = Image.new("RGBA", (n, n))
    img.alpha_composite(pic, ((n - pic.width) // 2, (n - pic.height + 1) // 2))
    return img
