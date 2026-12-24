"""Everything Bloom looks like: the cursor, the captions and the bar. Pictures only, no windows."""
import functools
import math

import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

import icons
import pixel
from system import MAC, win

S = win.scale()                     # display scaling

CREAM = (253, 251, 248)             # porcelain: the bar and its cards
CREAM_DEEP = (243, 238, 232)
HAIR = (222, 211, 200)              # the fine line around things
INK = (44, 32, 27)                  # espresso: words, icons and the main buttons
MUTED = (132, 116, 106)
EMBER = (243, 72, 20)
AMBER = (255, 180, 92)
NIGHT = (30, 21, 17)
GLOW = (255, 138, 60)               # where Bloom's orange ends
WHITE = (255, 255, 255)             # words and icons on a dark or orange button
RIM = (92, 74, 64)                  # the fine line around dark things
PICKED = (255, 214, 178)            # behind words that are selected
WARN = (176, 40, 6)                 # something went wrong
OVER, DOWN = CREAM_DEEP, (232, 224, 215)  # behind a button that is pointed at, and one that is held down

# Everything is laid out in steps of 4. Panels have corners of 20, what lies inside them 12; buttons and bars are round.
CARD_R, ROW_R = 20, 12


def px(n):
    return round(n * S)


def font(size, bold=True):
    return font_px(px(size), bold)


@functools.cache
def font_px(pixels, bold=True):
    if MAC:
        return win.font(pixels, bold)
    return ImageFont.truetype("seguisb.ttf" if bold else "segoeui.ttf", pixels)


def squares(size):
    """How many real pixels each square of the character takes, always a whole number. size: the same at 100 percent."""
    return max(1, int(size * S + 0.25))


def gradient(size, start, end, angle=0.8):
    """Colour running from the top left (start) to the bottom right (end)."""
    x, y = np.meshgrid(np.linspace(0, 1, size[0]), np.linspace(0, 1, size[1]))
    t = np.clip(x * (1 - angle / 2) + y * angle / 2, 0, 1)[..., None]
    rgb = np.array(start) * (1 - t) + np.array(end) * t
    return Image.fromarray(rgb.astype(np.uint8), "RGB").convert("RGBA")


@functools.lru_cache(400)
def rounded(wd, h, r, fx=0.0, fy=0.0):
    """Smooth-edged mask of a rounded rectangle, worked out from distances rather than drawn large and shrunk.
    fx, fy: how far into its first pixel the shape starts."""
    n, h1 = int(np.ceil(wd + fx)) + 1, int(np.ceil(h + fy)) + 1
    # away from the corners every column is the same, so of a wide shape only the ends are worked out
    end = int(np.ceil(r + max(fx, 1))) + 2
    whole = n <= 2 * end + 1
    columns = np.arange(n) if whole else np.r_[:end + 1, n - end:n]
    x = np.abs(columns + 0.5 - fx - wd / 2) - (wd / 2 - r)
    y = np.abs(np.arange(h1) + 0.5 - fy - h / 2) - (h / 2 - r)
    gx, gy = np.maximum(x, 0)[None, :], np.maximum(y, 0)[:, None]
    d = np.sqrt(gx * gx + gy * gy) + np.minimum(np.maximum(x[None, :], y[:, None]), 0) - r
    part = (np.clip(0.5 - d, 0, 1) * 255).astype(np.uint8)
    if not whole:
        part = np.hstack([part[:, :end], np.repeat(part[:, end:end + 1], n - 2 * end, 1), part[:, end + 1:]])
    return Image.fromarray(part, "L")


def pill(img, box, r, color, opacity=1.0):
    """color: an RGB colour, or a picture the size of the box."""
    x, y = int(box[0]), int(box[1])
    mask = rounded(box[2] - box[0], box[3] - box[1], r, box[0] - x, box[1] - y)
    if opacity < 1:
        mask = mask.point(lambda v: int(v * opacity))
    if isinstance(color, Image.Image):
        layer = color.resize(mask.size)
    else:
        layer = Image.new("RGBA", mask.size, (*color, 255))
    layer.putalpha(mask)
    img.alpha_composite(layer, (x, y))


def paint(img, mask, color, opacity=1.0, at=(0, 0)):
    if opacity < 1:
        mask = mask.point(lambda v: int(v * opacity))
    layer = Image.new("RGBA", mask.size, (*color, 255))
    layer.putalpha(mask)
    img.alpha_composite(layer, at)


def shadow(img, mask, blur, dy, opacity, at=(0, 0)):
    """The mask is placed at `at`; the shadow spreads around it."""
    big = Image.new("L", img.size)
    big.paste(mask, (at[0], at[1] + px(dy)))
    paint(img, big.filter(ImageFilter.GaussianBlur(px(blur))), NIGHT, opacity)


def quick_shadow(img, mask, blur, dy, opacity, at):
    """shadow() for a moving picture: blurred at a quarter of the size, which looks the same and takes a fraction of the time."""
    room = px(blur) * 3
    big = Image.new("L", (mask.width + 2 * room, mask.height + 2 * room))
    big.paste(mask, (room, room))
    small = big.reduce(4).filter(ImageFilter.GaussianBlur(px(blur) / 4))
    soft = small.resize((small.width * 4, small.height * 4), Image.BILINEAR)
    left, top = at[0] - room, at[1] + px(dy) - room
    x, y = max(0, left), max(0, top)
    soft = soft.crop((x - left, y - top, min(soft.width, img.width - left), min(soft.height, img.height - top)))
    paint(img, soft, NIGHT, opacity, (x, y))


# ---------------------------------------------------------------- cursor

BOX, TIP = 150, 56          # cursor picture size, and where the tip sits in it
BESIDE, TINY = 2, 18        # the character: its squares beside the cursor, and how wide it is in the line under the bar
SOFT = ImageFilter.GaussianBlur(0.8)  # keeps edges smooth when a double-size picture is turned and shrunk
ARROW = [(3, 3), (33, 13.5), (19.5, 20), (13.5, 34)]


@functools.cache
def _pointer():
    """The arrow, twice as large as it is shown, so that it stays sharp when it turns."""
    n, k = px(BOX) * 2, S * 2
    pts = [((px(TIP) * 2 + x * k) * 2, (px(TIP) * 2 + y * k) * 2) for x, y in ARROW]

    def shape(stroke):
        m = Image.new("L", (n * 2, n * 2))
        d = ImageDraw.Draw(m)
        d.polygon(pts, fill=255)
        wd = stroke * k * 2
        for a, b in zip(pts, pts[1:] + pts[:1]):
            d.line([a, b], fill=255, width=round(wd))
        for x, y in pts:
            d.ellipse([x - wd / 2, y - wd / 2, x + wd / 2, y + wd / 2], fill=255)
        return m.resize((n, n), Image.LANCZOS)

    img = Image.new("RGBA", (n, n))
    outer, inner = shape(8.6), shape(5)
    shadow(img, outer, 9, 6, 0.32)
    paint(img, outer, CREAM)
    side = px(80)
    fill = Image.new("RGBA", (n, n), (*GLOW, 255))
    fill.paste(gradient((side, side), EMBER, GLOW, 1.0), (px(TIP) * 2 - 4, px(TIP) * 2 - 4))
    fill.putalpha(inner)
    img.alpha_composite(fill)
    return img.filter(SOFT)


def _placed(big, about, at, turn, stretch=(0.0, 0.0), size=1.0):
    """Draws a double-size picture so that its point `about` lands on `at`, turned by `turn` degrees.
    stretch: how much longer it is along its direction of travel, as a vector."""
    n = px(BOX)
    c, s = math.cos(math.radians(turn)), math.sin(math.radians(turn))
    m = np.array([[c, -s], [s, c]]) * size
    amount = math.hypot(*stretch)
    if amount > 0.004:
        u = np.array(stretch)[:, None] / amount
        along = u @ u.T
        m = (np.eye(2) * (1 - amount * 0.5) + along * amount * 1.5) @ m
    back = np.linalg.inv(m) * 2
    shift = np.array(about) - back @ np.array(at)
    return big.transform((n, n), Image.AFFINE, (*back[0], shift[0], *back[1], shift[1]), Image.BICUBIC)


@functools.lru_cache(200)
def _arrow(tip, turn, stretch, size):
    """While it only floats, the same few come round again."""
    return _placed(_pointer(), (px(TIP) * 2,) * 2, tip, turn, stretch, size)


def cursor(turn=0.0, look=pixel.IDLE, press=0.0, ripple=None, stretch=(0.0, 0.0), offset=(0.0, 0.0), hat=""):
    """turn: how far the arrow leans. press: 0 to 1, pushed down by a click.
    look: how the character beside it is held, see pixel.py. hat: which one it wears, if any.
    ripple: 0 to 1 through the click ring, or None. offset: the part of a pixel left over from its position."""
    n = px(BOX)
    img = Image.new("RGBA", (n, n))
    if ripple is not None:
        r = (8 + 40 * (1 - (1 - ripple) ** 3)) * S
        c = px(TIP)
        m = Image.new("L", (n * 2, n * 2))
        ImageDraw.Draw(m).ellipse([(c - r) * 2, (c - r) * 2, (c + r) * 2, (c + r) * 2],
                                  outline=255, width=max(2, round(5 * S * 2 * (1 - ripple))))
        paint(img, m.resize((n, n), Image.LANCZOS), EMBER, 0.95 * (1 - ripple))
    size = 1 - 0.16 * press
    tip = (px(TIP) + offset[0], px(TIP) + offset[1])
    img.alpha_composite(_arrow(tip, turn, stretch, size))
    # the character hangs off the arrow, so it swings with it, but it always sits on whole pixels
    pic = pixel.draw(look, squares(BESIDE), hat)
    low = squares(BESIDE) * pixel.BRIM / 2 if hat else 0
    a, reach = math.radians(45 + turn), 60 * S * size
    img.alpha_composite(pic, (max(0, min(n - pic.width, round(tip[0] + reach * math.cos(a) - pic.width / 2))),
                              max(0, min(n - pic.height, round(tip[1] + reach * math.sin(a) - pic.height / 2 + low)))))
    return img


# ---------------------------------------------------------------- captions

CAP_LINES, CAP_M = 3, 18


def _cap(size):
    """For letters of this size: how wide the words may run, the height of a line, and the space beside and above them."""
    return min(px(size * 20), round(win.main_width() * 0.7)), px(size * 1.42), px(size * 0.95), px(size * 0.6)


def caption_room(size):
    """The width and height of the largest caption."""
    wide, line, pad_x, pad_y = _cap(size)
    return wide + 2 * pad_x, CAP_LINES * line + 2 * pad_y


def wrap(text, fnt, width):
    """[[(word, x), ...], ...]"""
    lines, x, space = [[]], 0, fnt.getlength(" ")
    for word in text.split():
        wide = fnt.getlength(word)
        if x and x + wide > width:
            lines.append([])
            x = 0
        lines[-1].append((word, x))
        x += wide + space
    return lines


def caption_layout(words, size):
    f, (most, tall, pad_x, pad_y) = font(size, False), _cap(size)
    lines = wrap(" ".join(words), f, most)
    first = sum(len(line) for line in lines[:-CAP_LINES])
    lines = lines[-CAP_LINES:]
    wide = max((line[-1][1] + f.getlength(line[-1][0]) for line in lines if line), default=0)
    return lines, first, (min(most, wide) + 2 * pad_x, len(lines) * tall + 2 * pad_y)


@functools.lru_cache(200)
def _caption_box(wd, h):
    m, r = px(CAP_M), min(px(CARD_R), h // 2)
    img = Image.new("RGBA", (wd + 2 * m, h + 2 * m))
    shadow(img, rounded(wd, h, r), 9, 5, 0.28, (m, m))
    pill(img, (m, m, m + wd, m + h), r, RIM)
    # clear the middle first so that the rim doesn't show through
    e = max(1, px(1))
    pill(img, (m + e, m + e, m + wd - e, m + h - e), r - e, NIGHT)
    return img


def caption(lines, first, ages, box, size):
    """ages: seconds since each word appeared. New words are a little warmer, then settle."""
    img = _caption_box(round(box[0]), round(box[1])).copy()
    layer = Image.new("RGBA", img.size, (*CREAM, 0))
    d = ImageDraw.Draw(layer)
    f, i, m = font(size, False), first, px(CAP_M)
    _, tall, pad_x, pad_y = _cap(size)
    for row, line in enumerate(lines):
        for word, x in line:
            age = ages[i] if i < len(ages) else 1
            i += 1
            a = max(0.0, min(1.0, age / 0.16))
            warm = max(0.0, 1 - age / 0.7)
            color = tuple(round(c + (o - c) * warm) for c, o in zip(CREAM, (255, 206, 160)))
            d.text((m + pad_x + x, m + pad_y + row * tall + (1 - a) * 4 * S - S),
                   word, font=f, fill=(*color, int(255 * a)))
    # keep the words inside the box while it is still growing
    clip = Image.new("L", img.size)
    ImageDraw.Draw(clip).rectangle([m, m, m + box[0], m + box[1]], fill=255)
    layer.putalpha(ImageChops.multiply(layer.getchannel("A"), clip))
    img.alpha_composite(layer)
    return img


# ---------------------------------------------------------------- bar

FACE = 2                   # the squares of the character on the bar
METER_W = 28               # the usage ring beside the microphone
BAR_W, BAR_H, BAR_M = 712 + METER_W + 10, 60, 26
END = BAR_W - 32           # the round button ends here; after it comes the one that minimises
CARD_W = 500
PICK_W = 166
ENTRY = (66, 14, END - 66 - 116 - METER_W - 10 - PICK_W - 8, 32)  # x, y, w, h inside the bar
WINDOW = (px(BAR_W + 2 * BAR_M), px(2 * BAR_M + BAR_H + 230))
WAVE_STEP = 5              # space between the bars of the sound meter
WAVE_BARS = (END - 66 - 118 - METER_W - 10) // WAVE_STEP


def icon(img, name, cx, cy, color, size=20):
    n = px(size)
    paint(img, icons.mask(name, n), color, at=(round(cx - n / 2), round(cy - n / 2)))


def _disc(img, cx, cy, r, color, opacity=1.0):
    pill(img, (cx - r, cy - r, cx + r, cy + r), r, color, opacity)


@functools.cache
def _base():
    img = Image.new("RGBA", WINDOW)
    m, wd, h = px(BAR_M), px(BAR_W), px(BAR_H)
    body = rounded(wd, h, h / 2)
    shadow(img, body, 11, 7, 0.20, (m, m))
    shadow(img, body, 2, 1, 0.14, (m, m))
    pill(img, (m, m, m + wd, m + h), h / 2, HAIR)
    e = max(1, px(1))
    pill(img, (m + e, m + e, m + wd - e, m + h - e), h / 2 - e, CREAM)
    return img


def face_spot():
    """Where the character's picture sits on the bar. It stands a little below the middle, so there is room for its thoughts."""
    k = squares(FACE)
    return px(BAR_M + 35) - pixel.W * k // 2, px(BAR_M) + px(BAR_H) // 2 + px(14) - pixel.H * k


def face(look=pixel.IDLE):
    """The character with the part of the bar behind it, to lay over the bar when it moves."""
    pic, (x, y) = pixel.draw(look, squares(FACE)), face_spot()
    img = _base().crop((x, y, x + pic.width, y + pic.height))
    img.alpha_composite(pic)
    return img


@functools.cache
def _send_fill(hover):
    return gradient((px(40) + 1,) * 2, EMBER, GLOW) if hover else gradient((px(40) + 1,) * 2, (66, 49, 42), INK)


@functools.lru_cache(16)
def _sheet(wd, h):
    """An empty panel."""
    m = px(BAR_M)
    img = Image.new("RGBA", (wd + 2 * m, h + 2 * m))
    body, e = rounded(wd, h, px(CARD_R)), max(1, px(1))
    shadow(img, body, 10, 6, 0.18, (m, m))
    shadow(img, body, 2, 1, 0.12, (m, m))
    pill(img, (m, m, m + wd, m + h), px(CARD_R), HAIR)
    pill(img, (m + e, m + e, m + wd - e, m + h - e), px(CARD_R) - e, CREAM)
    return img


def _panel(h):
    return _sheet(px(CARD_W), h).copy()


def _buttons(img, names, y, hover):
    """Along the right edge, the main one last. Returns their areas."""
    d, f, areas = ImageDraw.Draw(img), font(15), {}
    right = px(BAR_M + CARD_W - 16)
    for i, name in enumerate(reversed(names)):
        b = (right - round(f.getlength(name)) - px(36), y, right, y + px(38))
        on = hover == name
        pill(img, b, px(19), (EMBER if on else INK) if i == 0 else
             (DOWN if on else CREAM_DEEP))
        d.text(((b[0] + b[2]) / 2, (b[1] + b[3]) / 2), name, font=f, anchor="mm",
               fill=WHITE if i == 0 else INK)
        areas[name] = b
        right = b[0] - px(8)
    return areas


# Each card returns its picture and its clickable areas, measured from the picture's own corner.

@functools.lru_cache(32)
def _message(text, buttons, hover):
    f = font(15)
    lines = wrap(text, f, px(CARD_W - 44))
    img = _panel(px(30) + len(lines) * px(21) + (px(46) if buttons else 0))
    d, y = ImageDraw.Draw(img), px(BAR_M + 14)
    for line in lines:
        d.text((px(BAR_M + 22), y), " ".join(word for word, _ in line), font=f, fill=INK)
        y += px(21)
    return img, _buttons(img, buttons, y + px(8), hover)


SPEECH_LINES = 5


@functools.lru_cache(32)
def _speech(text, note, buttons, hover):
    """What the microphone has heard so far."""
    f = font(19, False)
    lines = wrap(text, f, px(CARD_W - 44))
    more, lines = len(lines) > SPEECH_LINES, lines[-SPEECH_LINES:]
    img = _panel(px(46) + len(lines) * px(27) + (px(52) if buttons else px(6)))
    d, x, y = ImageDraw.Draw(img), px(BAR_M + 22), px(BAR_M + 14)
    d.text((x, y), note, font=font(13), fill=MUTED)
    y += px(22)
    for i, line in enumerate(lines):
        d.text((x, y), ("\u2026 " if more and i == 0 else "") + " ".join(word for word, _ in line), font=f, fill=INK)
        y += px(27)
    return img, _buttons(img, buttons, y + px(8), hover)


CARDS = {"message": _message, "speech": _speech}


def _countdown(img, box, name, left):
    """The main button fills up while Bloom waits to send."""
    b, f = box, font(15)
    mask = rounded(b[2] - b[0], b[3] - b[1], px(19))
    paint(img, mask, (158, 143, 134), at=(b[0], b[1]))
    done = mask.copy()
    done.paste(0, (round((b[2] - b[0]) * (1 - left)), 0, *mask.size))
    paint(img, done, INK, at=(b[0], b[1]))
    ImageDraw.Draw(img).text(((b[0] + b[2]) / 2, (b[1] + b[3]) / 2), name, font=f, anchor="mm", fill=WHITE)


@functools.cache
def _wave_color(wd, h):
    return gradient((wd, h), EMBER, GLOW, 0)


def _wave(img, levels, shift):
    """The live sound meter. levels: 0 to 1, newest last. shift: 0 to 1, how far it has moved towards the next bar."""
    wd, h, step, r = px(len(levels) * WAVE_STEP), px(42), WAVE_STEP * S, 1.45 * S
    left, top = px(BAR_M + 66), px(BAR_M) + (px(BAR_H) - h) // 2
    x = (wd - np.arange(wd) - 0.5) / step - shift   # in bars from the right edge
    i = np.floor(x).astype(int)
    tall = np.array([*levels, 0.0])[np.clip(len(levels) - 1 - i, -1, len(levels) - 1)]
    tall = np.where(i < 0, 0, np.where(i == 0, tall * shift, tall)) * (h / 2 - r - 1)
    dx = (x - i - 0.5) * step
    y = np.abs(np.arange(h) + 0.5 - h / 2)[:, None]
    d = np.sqrt(dx * dx + np.maximum(y - tall, 0) ** 2) - r
    edge = np.clip(np.arange(wd) / px(50), 0, 1) * (i >= 0)
    mask = Image.fromarray((np.clip(0.5 - d, 0, 1) * edge * 255).astype(np.uint8), "L")
    layer = _wave_color(wd, h).copy()
    layer.putalpha(mask)
    img.alpha_composite(layer, (left, top))


TRACK, BLUE, NEARLY, RED = (208, 204, 200), (37, 125, 224), (240, 140, 0), (211, 38, 24)
NEAR, LOW = 80, 90         # percent used at which the ring changes colour


def used_color(used):
    return RED if used >= LOW else NEARLY if used >= NEAR else BLUE


@functools.lru_cache(256)
def _ring(size, line, used):
    """A grey ring, with an arc that runs clockwise from the top for how much is used. size and line: real pixels."""
    n, r = math.ceil(size) + 2, (size - line) / 2
    x, y = np.arange(n)[None, :] + 0.5 - n / 2, np.arange(n)[:, None] + 0.5 - n / 2
    track = icons.cover(np.abs(np.hypot(x, y) - r), line / 2)
    img = Image.new("RGBA", (n, n))
    paint(img, Image.fromarray((track * 255).round().astype(np.uint8), "L"), TRACK)
    if used:
        # round ends would make the arc look longer than it is, so it stops that much sooner
        whole, end = used >= 99.5, math.tau * used / 100
        start, end = (0, math.tau) if whole else sorted((min(line / 2 / r, end / 2), max(end - line / 2 / r, end / 2)))
        d = np.abs(np.hypot(x, y) - r)
        turn = np.arctan2(x, -y) % math.tau
        for a in (start, end):
            tip = np.hypot(x - r * math.sin(a), y + r * math.cos(a))
            d = np.where((turn < start) | (turn > end), 1e6, d) if a == start else d
            d = np.minimum(d, tip)
        paint(img, Image.fromarray((icons.cover(d, line / 2) * 255).round().astype(np.uint8), "L"), used_color(used))
    return img


def ring(img, cx, cy, size, used, hover=False):
    """How much of the plan is used. used: 0 to 100, or None while that isn't known."""
    if used is not None and used >= LOW:
        _disc(img, cx, cy, (size / 2 + 4) * S, RED, 0.24 if hover else 0.15)
    elif hover:
        _disc(img, cx, cy, (size / 2 + 4) * S, CREAM_DEEP)
    pic = _ring(size * S, max(1.5, size * 0.14 * S), used or 0)
    img.alpha_composite(pic, (round(cx - pic.width / 2), round(cy - pic.height / 2)))


@functools.lru_cache(96)
def _bar(action, hover, label, listening, press):
    img = _base().copy()
    m, wd, h = px(BAR_M), px(BAR_W), px(BAR_H)
    cy = m + h // 2
    if not listening:
        x1 = m + px(END - 124 - METER_W)
        box = (x1 - px(PICK_W), cy - px(17), x1, cy + px(17))
        if hover == "picker":
            pill(img, box, px(17), DOWN if press == "picker" else OVER)
        ImageDraw.Draw(img).text(((box[0] + box[2]) / 2 - px(8), cy), label, font=font(14, False), fill=INK, anchor="mm")
        icon(img, "up" if press == "picker" else "down", box[2] - px(16), cy, INK if hover == "picker" else MUTED, 18)
        cx = m + px(END - 86)
        if hover == "mic":
            _disc(img, cx, cy, px(19), DOWN if press == "mic" else CREAM_DEEP)
        icon(img, "mic", cx, cy, INK, 21 if press == "mic" else 23)
        x = x1 + px(5)      # a fine line between choosing a model and the rest
        pill(img, (x, cy - px(11), x + max(1, px(1)), cy + px(11)), 0, HAIR)
    cx = m + px(END - 34)
    _disc(img, cx, cy, px(17 if press == "send" else 19), _send_fill(hover == "send"))
    icon(img, action, cx, cy, WHITE, 20 if press == "send" else 22)
    cx = m + px(END + 6)
    if hover == "minimise":
        _disc(img, cx, cy, px(14), DOWN if press == "minimise" else CREAM_DEEP)
    icon(img, "minimise", cx, cy, INK if hover == "minimise" else MUTED, 16 if press == "minimise" else 18)
    return img


def bar(action, hover, label, chip, card, opened, sound=None, left=None, working=False, press=None, used=None, look=pixel.IDLE):
    """action: "send" or "stop". card: None or (its kind, its arguments...). opened: 0 to 1, how far it has appeared.
    sound: while listening, (levels, shift, level now). left: how much of the countdown to sending is left, 0 to 1.
    used: how much of the plan is used, 0 to 100, or None if that isn't known. press: the button that is held down.
    working: shows the character in the line under the bar. look: how the one on the bar is held, see pixel.py.
    Returns the picture, the clickable areas and where the contents end."""
    img = _bar(action, hover if hover in ("mic", "send", "picker", "minimise") else None, label, bool(sound), press).copy()
    img.paste(face(look), face_spot())
    m, wd, h = px(BAR_M), px(BAR_W), px(BAR_H)
    cy, x1, end = m + h // 2, m + px(END - 124 - METER_W), m + px(END)
    areas = {"buddy": (m, m, m + px(62), m + h),
             "mic": (end - px(108), cy - px(22), end - px(62), cy + px(22)),
             "usage": (end - px(114 + METER_W), cy - px(20), end - px(110), cy + px(20)),
             "send": (end - px(58), cy - px(24), end - px(12), cy + px(24)),
             "minimise": (end - px(12), cy - px(24), m + wd - px(2), cy + px(24)),
             "bar": (m, m, m + wd, m + h)}
    ring(img, end - px(114) - px(METER_W) / 2, cy, 19, used, hover == "usage")
    if sound:
        levels, shift, loud = sound
        _wave(img, levels, shift)
        cx = end - px(86)
        _disc(img, cx, cy, (18 + 6 * loud) * S, AMBER, 0.45)
        _disc(img, cx, cy, px(16 if press == "mic" else 18), EMBER if hover == "mic" else INK)
        icon(img, "stop", cx, cy, WHITE, 20)
    else:
        areas = {"picker": (x1 - px(PICK_W), cy - px(19), x1, cy + px(19)), **areas}
    top = m + h + px(10)
    end = top + px(28)
    if card:
        panel, inner = CARDS[card[0]](*card[1:], hover)
        x, y = (WINDOW[0] - panel.width) // 2, top - m - round((1 - opened) * px(12))
        if left is not None and "Send now" in inner:
            panel = panel.copy()
            _countdown(panel, inner["Send now"], "Send now", left)
        if opened < 1:
            panel = panel.copy()
            panel.putalpha(panel.getchannel("A").point(lambda v: int(v * opened)))
        img.alpha_composite(panel, (x, y))
        areas = {**{n: (a + x, b + y, c + x, d + y) for n, (a, b, c, d) in inner.items()}, **areas,
                 "card": (x + m, y + m, x + panel.width - m, y + panel.height - m)}
        end = areas["card"][3]
    elif chip:
        small = font(13, False)
        room = px(TINY + 5) if working else 0
        tw = round(small.getlength(chip)) + px(28) + room
        x0 = (WINDOW[0] - tw) // 2
        pill(img, (x0, top, x0 + tw, top + px(28)), px(14), NIGHT, 0.86)
        ImageDraw.Draw(img).text(((WINDOW[0] + room) / 2, top + px(14)), chip, font=small, fill=CREAM, anchor="mm")
        if working:
            img.alpha_composite(pixel.still(px(TINY)), (x0 + px(10), top + px(5)))
    return img, areas, end


# ---------------------------------------------------------------- minimised

SMALL = 3                  # the squares of the character when it stands on the pill
PILL_Y, PILL_H = 68, 26    # the pill, from the top of the window
BLOB_Y = PILL_Y - 18       # the middle of the character
MINI = (px(440), px(162))  # the picture: the character, the pill, and up to two lines under it
SPOT = 26                  # what the ring takes up in the pill


def mini_width(label, stop):
    """How wide the pill wants to be, in real pixels."""
    if not label and not stop:
        return px(SPOT)
    return px(SPOT + 1) + round(font(13).getlength(label)) + px(27 if stop else 11)


def _mini_pill(img, cx, label, stop, hover, press, used, wide, opacity=1.0):
    """Returns the clickable areas."""
    layer = img if opacity >= 1 else Image.new("RGBA", img.size)
    x0, y0, h = cx - round(wide) // 2, px(PILL_Y), px(PILL_H)
    x1, cy = x0 + round(wide), y0 + h / 2
    shadow(layer, rounded(x1 - x0, h, h / 2), 6, 3, 0.24, (x0, y0))
    pill(layer, (x0, y0, x1, y0 + h), h / 2, HAIR)
    e = max(1, px(1))
    pill(layer, (x0 + e, y0 + e, x1 - e, y0 + h - e), h / 2 - e, CREAM)
    ring(layer, x0 + px(SPOT) / 2, cy, 14, used)
    areas = {}
    if label:
        # while the pill grows or shrinks, the words stay inside it
        words = Image.new("L", (max(1, x1 - x0 - px(SPOT) - px(24 if stop else 6)), h))
        ImageDraw.Draw(words).text((px(1), h / 2), label, font=font(13), fill=255, anchor="lm")
        paint(layer, words, INK, at=(x0 + px(SPOT), y0))
    if stop:
        on, sx = hover == "stop", x1 - px(13)
        _disc(layer, sx, cy, (8.2 if press == "stop" else 9.6 if on else 9) * S, EMBER if on else INK)
        icon(layer, "stop", sx, cy, WHITE, 14)
        areas["stop"] = (x1 - px(28), y0 - px(2), x1 + px(3), y0 + h + px(4))
    if layer is not img:
        layer.putalpha(layer.getchannel("A").point(lambda a: int(a * opacity)))
        img.alpha_composite(layer)
    areas["usage"] = (x0, y0, x0 + px(SPOT), y0 + h)
    areas["pill"] = (x0, y0, x1, y0 + h)
    return areas


def tail(text, fnt, width):
    """The end of a text that is too long for its place."""
    if fnt.getlength(text) <= width:
        return text
    line = []
    for word in reversed(text.split()):
        if fnt.getlength(" ".join(["\u2026", word, *line])) > width:
            break
        line.insert(0, word)
    return " ".join(["\u2026", *line])


def mini(label, stop, hover, press, used, wide, look, note):
    """Bloom while it is minimised: its character, standing on a pill with the usage ring, what Bloom is doing and a stop button.
    wide: the pill's width now. look: how the character is held, see pixel.py.
    note: lines to show under the pill. Returns the picture, its clickable areas and where it ends."""
    img = Image.new("RGBA", MINI)
    cx = MINI[0] // 2
    areas = _mini_pill(img, cx, label, stop, hover, press, used, wide)
    k = squares(SMALL)
    pic, feet = pixel.draw(look, k), px(PILL_Y) + px(1)
    img.alpha_composite(pic, (cx - pic.width // 2, feet - pic.height))
    areas["buddy"] = (cx - 10 * k, feet - 12 * k, cx + 10 * k, feet)
    end = px(PILL_Y + PILL_H)
    if note:
        f = font(14, False)
        lines = [tail(line, f, MINI[0] - px(40)) for line in note]
        wd, h = round(max(f.getlength(line) for line in lines)) + px(26), px(21) * len(lines) + px(9)
        x, y = (MINI[0] - wd) // 2, end + px(6)
        pill(img, (x, y, x + wd, y + h), px(14), NIGHT, 0.88)
        for i, line in enumerate(lines):
            ImageDraw.Draw(img).text((cx, y + px(15) + i * px(21)), line, font=f, fill=CREAM, anchor="mm")
        end = y + h
    return img, areas, end


CREW = px(700), px(128)    # the picture of the row of agents
CHIP_H, CHIP_GAP = 42, 8


@functools.lru_cache(16)
def _hatted(name):
    """An agent as it stands in its chip: without the room for thoughts above it."""
    k = squares(BESIDE)
    return pixel.draw(pixel.IDLE, k, name).crop((3 * k, 8 * k, 23 * k, 25 * k))


def crew(agents, hover):
    """The row of agents under the bar. agents: (name, what it is doing, whether it is at work) for each.
    Returns the picture, its clickable areas and where it ends."""
    img, areas = Image.new("RGBA", CREW), {}
    big, small = font(13), font(12, False)
    chips = [(name, status, busy, px(62) + round(max(big.getlength(name), small.getlength("Waiting its turn"))) + px(36))
             for name, status, busy in agents]
    if sum(busy for _, _, busy in agents) > 1:
        chips.append(("", "", True, round(big.getlength("Stop all")) + px(56)))
    lines = [chips] if len(agents) <= 3 else [chips[:3], chips[3:]]
    h, e, y = px(CHIP_H), max(1, px(1)), px(8)
    for line in lines:
        x = (CREW[0] - sum(c[3] for c in line) - px(CHIP_GAP) * (len(line) - 1)) // 2
        for name, status, busy, wd in line:
            area = "stop:" + (name or "all")
            on = hover == area
            shadow(img, rounded(wd, h, h / 2), 6, 3, 0.22, (x, y))
            pill(img, (x, y, x + wd, y + h), h / 2, HAIR)
            pill(img, (x + e, y + e, x + wd - e, y + h - e), h / 2 - e, CREAM)
            write, cy = ImageDraw.Draw(img), y + h / 2
            if name:
                pic = _hatted(name)
                img.alpha_composite(pic, (x + px(12), y + (h - pic.height) // 2))
                write.text((x + px(62), cy - px(1)), name, font=big, fill=INK, anchor="ls")
                write.text((x + px(62), cy + px(13)), status, font=small, fill=MUTED, anchor="ls")
            else:
                write.text((x + px(16), cy), "Stop all", font=big, fill=EMBER if on else INK, anchor="lm")
            if busy:
                sx = x + wd - px(20)
                _disc(img, sx, cy, (10.6 if on else 10) * S, EMBER if on else INK)
                icon(img, "stop", sx, cy, WHITE, 15)
                areas[area] = (x + wd - px(38), y, x + wd, y + h) if name else (x, y, x + wd, y + h)
            areas["chip:" + (name or "all")] = (x, y, x + wd, y + h)
            x += wd + px(CHIP_GAP)
        y += h + px(CHIP_GAP)
    return img, areas, y


def content(img):
    """What is on the bar, without the bar itself and the character, for the moment it shrinks."""
    m, wd, h = px(BAR_M), px(BAR_W), px(BAR_H)
    e = px(4)
    pic = img.crop((m, m, m + wd, m + h))
    keep = Image.new("L", pic.size)
    keep.paste(rounded(wd - 2 * e, h - 2 * e, h / 2 - e), (e, e))
    keep.paste(0, (0, 0, px(64), h))
    pic.putalpha(ImageChops.multiply(pic.getchannel("A"), keep))
    return pic


def morph(t, inside, used, look=pixel.IDLE):
    """Between the bar (t = 0) and the small character (t = 1). inside: what content() gave."""
    m, wd, h = px(BAR_M), px(BAR_W), px(BAR_H)
    img = Image.new("RGBA", (WINDOW[0], 2 * m + h))
    mid, small = WINDOW[0] / 2, 32 * S
    w1, h1 = wd + (small - wd) * t, h + (small - h) * t
    cy = m + h / 2 + (px(BLOB_Y) - m - h / 2) * t
    box = (mid - w1 / 2, cy - h1 / 2, mid + w1 / 2, cy + h1 / 2)
    solid = min(1.0, (1 - t) / 0.2)
    if t > 0.7:
        _mini_pill(img, round(mid), "", False, None, None, used, px(SPOT), (t - 0.7) / 0.3)
    if solid > 0:
        body = rounded(w1, h1, h1 / 2)
        quick_shadow(img, body, 11, 7, 0.22 * solid, (round(box[0]), round(box[1])))
        pill(img, box, h1 / 2, HAIR, solid)
        e = max(1, px(1))
        pill(img, (box[0] + e, box[1] + e, box[2] - e, box[3] - e), h1 / 2 - e, CREAM, solid)
    shown = max(0.0, 1 - t / 0.35)
    if shown:
        mask = Image.new("L", inside.size)
        mask.paste(rounded(w1, h1, h1 / 2), (round(box[0] - m), round(box[1] - m)))
        part = inside.copy()
        part.putalpha(ImageChops.multiply(inside.getchannel("A"), mask).point(lambda a: int(a * shown)))
        img.alpha_composite(part, (m, m))
    # the character walks along, and grows on the way
    a, b, (x, y) = squares(FACE), squares(SMALL), face_spot()
    k = a + (b - a) * t
    pic = pixel.draw(look, b).resize((round(pixel.W * k), round(pixel.H * k)), Image.NEAREST)
    feet = y + pixel.H * a + (px(PILL_Y) + px(1) - y - pixel.H * a) * t - px(6) * math.sin(math.pi * t)
    img.alpha_composite(pic, (round(x + (mid - pixel.W * b / 2 - x) * t), max(0, round(feet - pic.height))))
    return img


def save_icon(path):
    """The character as a Windows icon, for the tray."""
    pics = [pixel.still(n) for n in (256, 64, 48, 40, 32, 28, 24, 20, 16)]    # each size drawn for itself, not shrunk
    pics[0].save(path, format="ICO", sizes=[p.size for p in pics], append_images=pics[1:])
