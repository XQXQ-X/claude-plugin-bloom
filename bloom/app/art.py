"""Everything Bloom looks like: the cursor, the captions and the bar. Pictures only, no windows."""
import functools
import math
from pathlib import Path

import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

import models
from system import MAC, win

S = win.scale()                     # display scaling
SS = 4                              # draw this much larger, then shrink for smooth edges

CREAM = (255, 247, 239)
CREAM_DEEP = (252, 232, 216)
INK = (58, 23, 12)
MUTED = (143, 94, 74)
EMBER = (243, 72, 20)
AMBER = (255, 180, 92)
NIGHT = (43, 17, 9)

FLOWER = Image.open(Path(__file__).parent / "assets" / "bloom.webp").convert("RGBA")
FLOWER = FLOWER.crop(FLOWER.getchannel("A").point(lambda a: 255 if a > 40 else 0).getbbox())


def px(n):
    return round(n * S)


@functools.cache
def font(size, bold=True):
    if MAC:
        return win.font(px(size), bold)
    return ImageFont.truetype("seguisb.ttf" if bold else "segoeui.ttf", px(size))


@functools.cache
def _flower_big(size):
    return FLOWER.resize((px(size) * 2,) * 2, Image.LANCZOS)


@functools.cache
def flower(size, angle=0):
    big = _flower_big(size)
    if angle:
        big = big.rotate(-angle, Image.BICUBIC)
    return big.resize((px(size),) * 2, Image.LANCZOS)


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
    x = np.abs(np.arange(int(np.ceil(wd + fx)) + 1) + 0.5 - fx - wd / 2) - (wd / 2 - r)
    y = np.abs(np.arange(int(np.ceil(h + fy)) + 1) + 0.5 - fy - h / 2) - (h / 2 - r)
    gx, gy = np.maximum(x, 0)[None, :], np.maximum(y, 0)[:, None]
    d = np.sqrt(gx * gx + gy * gy) + np.minimum(np.maximum(x[None, :], y[:, None]), 0) - r
    return Image.fromarray((np.clip(0.5 - d, 0, 1) * 255).astype(np.uint8), "L")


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


# ---------------------------------------------------------------- the loading flower

CORAL = (252, 98, 50)
# Half a petal, pointing up from the middle of a flower with a radius of 1: a start, then curves (two handles, an end).
PETAL = ((0, -1), ((0.137, -1), (0.245, -0.89), (0.245, -0.74)), ((0.245, -0.55), (0.08, -0.31), (0, -0.31)))
# How solid a petal is, by how many eighths of a turn ago the fade was at its strongest there.
FADE = (1, 0.92, 0.79, 0.60, 0.34, 0.16, 0.28, 0.62)


@functools.cache
def _petal():
    points, start = [PETAL[0]], PETAL[0]
    for a, b, end in PETAL[1:]:
        for t in np.linspace(0, 1, 25)[1:]:
            points.append(tuple((1 - t) ** 3 * p + 3 * (1 - t) ** 2 * t * q + 3 * (1 - t) * t * t * r + t ** 3 * s
                                for p, q, r, s in zip(start, a, b, end)))
        start = end
    return points + [(-x, y) for x, y in reversed(points[1:-1])]


@functools.lru_cache(128)
def _petals(size, fx=0.0, fy=0.0):
    """The eight petals, clockwise from the top, drawn for exactly this size in real pixels so that they stay sharp.
    fx, fy: how far their middle is from the middle of the picture."""
    n, k, masks = math.ceil(size / 2) * 2 + 4, 8, []
    slim = 0.88 if size < 24 else 1  # keeps the gaps open when there are only a few pixels
    for i in range(8):
        c, s = math.cos(i * math.pi / 4), math.sin(i * math.pi / 4)
        m = Image.new("L", (n * k, n * k))
        ImageDraw.Draw(m).polygon([((n / 2 + fx + (x * slim * c - y * s) * size / 2) * k - 0.5,
                                    (n / 2 + fy + (x * slim * s + y * c) * size / 2) * k - 0.5) for x, y in _petal()], fill=255)
        masks.append(np.asarray(m.resize((n, n), Image.BOX), np.float32))
    return np.stack(masks)


def _solid(ago):
    """FADE as a smooth curve without a beginning or an end. ago: 0 to 1, in turns."""
    i, t = int(ago * 8), ago * 8 % 1
    a, b, c, d = (FADE[(i + k) % 8] for k in (-1, 0, 1, 2))
    return max(0.0, min(1.0, b + t * (c - a + t * (2 * a - 5 * b + 4 * c - d + t * (3 * (b - c) + d - a))) / 2))


def loader(size, turn=0.0, fx=0.0, fy=0.0):
    """Shows that Bloom is working: the fade runs clockwise from petal to petal.
    turn: 0 to 1, how far round it is. 0 is also how it looks when it stands still."""
    alpha = np.tensordot([_solid((turn - i / 8) % 1) for i in range(8)], _petals(size, fx, fy), 1)
    img = Image.new("RGBA", alpha.shape[::-1], (*CORAL, 255))
    img.putalpha(Image.fromarray(np.clip(alpha + 0.5, 0, 255).astype(np.uint8), "L"))
    return img


# ---------------------------------------------------------------- cursor

BOX, TIP = 150, 56          # cursor picture size, and where the tip sits in it
LOADER, LOADER_SMALL = 36, 18  # how wide the loading flower is: beside the cursor, and in the line under the bar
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
    outer, inner = shape(10), shape(5.4)
    shadow(img, outer, 9, 6, 0.40)
    paint(img, outer, CREAM)
    side = px(80)
    fill = Image.new("RGBA", (n, n), (*AMBER, 255))
    fill.paste(gradient((side, side), EMBER, AMBER, 1.0), (px(TIP) * 2 - 4, px(TIP) * 2 - 4))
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


@functools.cache
def _hanging_flower():
    big = Image.new("RGBA", (px(38) * 2,) * 2)
    big.alpha_composite(_flower_big(34), (px(38) - px(34),) * 2)
    return big.filter(SOFT)


def cursor(turn=0.0, load=None, press=0.0, ripple=None, stretch=(0.0, 0.0), offset=(0.0, 0.0)):
    """turn: how far the arrow leans. press: 0 to 1, pushed down by a click.
    load: while Bloom works, how far round the loading flower is, 0 to 1. Otherwise None, for Bloom's own flower.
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
    img.alpha_composite(_placed(_pointer(), (px(TIP) * 2,) * 2, tip, turn, stretch, size))
    # the flower hangs off the arrow, so it swings with it
    a, reach = math.radians(45 + turn), 57 * S * size
    at = tip[0] + reach * math.cos(a), tip[1] + reach * math.sin(a)
    if load is None:
        big = _hanging_flower()
        img.alpha_composite(_placed(big, (big.width / 2,) * 2, at, 0, size=size))
        return img
    wide = round(LOADER * S * size * 2) / 2
    corner = [math.floor(v) - math.ceil(wide / 2) - 2 for v in at]
    img.alpha_composite(loader(wide, load, *(round((v % 1) * 4) / 4 for v in at)), corner)
    return img


# ---------------------------------------------------------------- captions

CAP_W, CAP_LINES, CAP_SIZE, LINE = 400, 3, 19, 27
PAD_X, PAD_Y, CAP_M = 18, 12, 18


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


def caption_layout(words):
    f = font(CAP_SIZE)
    lines = wrap(" ".join(words), f, px(CAP_W))
    first = sum(len(line) for line in lines[:-CAP_LINES])
    lines = lines[-CAP_LINES:]
    wide = max((line[-1][1] + f.getlength(line[-1][0]) for line in lines if line), default=0)
    return lines, first, (min(px(CAP_W), wide) + 2 * px(PAD_X), len(lines) * px(LINE) + 2 * px(PAD_Y))


@functools.lru_cache(200)
def _caption_box(wd, h):
    m, r = px(CAP_M), min(px(20), h // 2)
    img = Image.new("RGBA", (wd + 2 * m, h + 2 * m))
    shadow(img, rounded(wd, h, r), 9, 4, 0.34, (m, m))
    pill(img, (m, m, m + wd, m + h), r, (118, 74, 42), 0.95)
    # clear the middle first so that the rim doesn't show through
    e = max(1, px(1))
    pill(img, (m + e, m + e, m + wd - e, m + h - e), r - e, NIGHT)
    return img


def caption(lines, first, ages, box):
    """ages: seconds since each word appeared. New words glow amber, then settle to cream."""
    img = _caption_box(round(box[0]), round(box[1])).copy()
    layer = Image.new("RGBA", img.size, (*CREAM, 0))
    d = ImageDraw.Draw(layer)
    f, i, m = font(CAP_SIZE), first, px(CAP_M)
    for row, line in enumerate(lines):
        for word, x in line:
            age = ages[i] if i < len(ages) else 1
            i += 1
            a = max(0.0, min(1.0, age / 0.16))
            warm = max(0.0, 1 - age / 0.7)
            color = tuple(round(c + (o - c) * warm) for c, o in zip(CREAM, AMBER))
            d.text((m + px(PAD_X) + x, m + px(PAD_Y) + row * px(LINE) + (1 - a) * 5 * S - S),
                   word, font=f, fill=(*color, int(255 * a)))
    # keep the words inside the box while it is still growing
    clip = Image.new("L", img.size)
    ImageDraw.Draw(clip).rectangle([m, m, m + box[0], m + box[1]], fill=255)
    layer.putalpha(ImageChops.multiply(layer.getchannel("A"), clip))
    img.alpha_composite(layer)
    return img


# ---------------------------------------------------------------- bar

BAR_W, BAR_H, BAR_M = 712, 60, 26
END = BAR_W - 32           # the round button ends here; after it comes the one that minimises
CARD_W = 500
PICK_W = 166
ENTRY = (66, 14, END - 66 - 116 - PICK_W - 8, 32)  # x, y, w, h inside the bar
WINDOW = (px(BAR_W + 2 * BAR_M), px(2 * BAR_M + BAR_H + 296))
WAVE_STEP = 5              # space between the bars of the sound meter
WAVE_BARS = (END - 66 - 118) // WAVE_STEP


@functools.cache
def _glyph(name):
    """A white-on-black icon mask, 28 units wide, with its middle in the middle."""
    n, k = px(28) * SS, S * SS
    m = Image.new("L", (n, n))
    d, c = ImageDraw.Draw(m), n / 2

    def stroke(points, wide):
        pts = [(c + x * k, c + y * k) for x, y in points]
        d.line(pts, fill=255, width=round(wide * k), joint="curve")
        for x, y in pts:
            d.ellipse([x - wide * k / 2, y - wide * k / 2, x + wide * k / 2, y + wide * k / 2], fill=255)
    if name == "mic":
        d.rounded_rectangle([c - 3.6 * k, c - 9 * k, c + 3.6 * k, c + 2.5 * k], 3.6 * k, fill=255)
        d.arc([c - 7 * k, c - 8 * k, c + 7 * k, c + 6 * k], 5, 175, fill=255, width=round(1.9 * k))
        stroke([(0, 5.5), (0, 9)], 1.9)
    elif name == "stop":
        d.rounded_rectangle([c - 6 * k, c - 6 * k, c + 6 * k, c + 6 * k], 2.4 * k, fill=255)
    elif name == "send":
        stroke([(0, 7), (0, -7)], 2.8)
        stroke([(-6, -1), (0, -7), (6, -1)], 2.8)
    elif name == "down":
        stroke([(-3.6, -1.8), (0, 1.8), (3.6, -1.8)], 1.8)
    elif name == "minimise":
        stroke([(-5, 0), (5, 0)], 2.2)
    return m.resize((px(28),) * 2, Image.LANCZOS)


def icon(img, name, cx, cy, color):
    paint(img, _glyph(name), color, at=(round(cx - px(14)), round(cy - px(14))))


def _disc(img, cx, cy, r, color, opacity=1.0):
    pill(img, (cx - r, cy - r, cx + r, cy + r), r, color, opacity)


@functools.cache
def _base():
    img = Image.new("RGBA", WINDOW)
    m, wd, h = px(BAR_M), px(BAR_W), px(BAR_H)
    shadow(img, rounded(wd, h, h / 2), 12, 7, 0.30, (m, m))
    pill(img, (m, m, m + wd, m + h), h / 2, gradient((wd + 1, h + 1), EMBER, AMBER))
    e = max(1, px(1.6))
    pill(img, (m + e, m + e, m + wd - e, m + h - e), h / 2 - e, CREAM)
    img.alpha_composite(flower(42), (m + px(11), m + h // 2 - px(21)))
    return img


@functools.cache
def _send_fill(hover):
    return gradient((px(40) + 1,) * 2, (222, 56, 8) if hover else EMBER, (255, 122, 48))


def _panel(h):
    m, wd = px(BAR_M), px(CARD_W)
    img = Image.new("RGBA", (wd + 2 * m, h + 2 * m))
    shadow(img, rounded(wd, h, px(20)), 10, 5, 0.26, (m, m))
    pill(img, (m, m, m + wd, m + h), px(20), CREAM)
    return img


def _buttons(img, names, y, hover):
    """Along the right edge, the main one last. Returns their areas."""
    d, f, areas = ImageDraw.Draw(img), font(15), {}
    right = px(BAR_M + CARD_W - 16)
    for i, name in enumerate(reversed(names)):
        b = (right - round(f.getlength(name)) - px(36), y, right, y + px(38))
        on = hover == name
        pill(img, b, px(19), ((205, 52, 8) if on else (226, 66, 16)) if i == 0 else
             ((248, 220, 200) if on else CREAM_DEEP))
        d.text(((b[0] + b[2]) / 2, (b[1] + b[3]) / 2), name, font=f, anchor="mm",
               fill=(255, 255, 255) if i == 0 else INK)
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


@functools.lru_cache(64)
def _picker(model, effort, talk, choosing, problem, hover):
    """talk: the push-to-talk key. choosing: waiting for a new one to be pressed. problem: why the last one can't be used."""
    family, version = models.split(model)
    versions = models.FAMILIES[family][1] if family in models.FAMILIES else ()
    levels = models.efforts(model)
    rows = (("Model", family, [(f"family:{k}", k, v[0]) for k, v in models.FAMILIES.items()]),
            ("Version", version, [(f"model:claude-{family}-{v}", v, v.replace("-", ".")) for v in versions]),
            ("Effort", models.effort(model, effort), [(f"effort:{k}", k, title) for k, title in levels]))
    img = _panel(px(284))
    m, wd, areas = px(BAR_M), px(CARD_W), {}
    f, small, d = font(15), font(13), ImageDraw.Draw(img)
    for row, (title, chosen, options) in enumerate(rows):
        y = m + px(16) + row * px(48)
        d.text((m + px(20), y + px(19)), title, font=f, fill=INK, anchor="lm")
        x0, x1 = m + px(92), m + wd - px(16)
        pill(img, (x0, y, x1, y + px(38)), px(19), CREAM_DEEP)
        if not options:
            d.text(((x0 + x1) / 2, y + px(19)), "This version has no effort setting", font=small, fill=MUTED, anchor="mm")
        for i, (area, value, shown) in enumerate(options):
            step = (x1 - x0) / len(options)
            box = (round(x0 + i * step) + px(3), y + px(3), round(x0 + (i + 1) * step) - px(3), y + px(35))
            on = value == chosen
            if on or hover == area:
                pill(img, box, px(16), (226, 66, 16) if on else CREAM)
            d.text(((box[0] + box[2]) / 2, y + px(19)), shown, font=small, anchor="mm",
                   fill=(255, 255, 255) if on else INK)
            areas[area] = (box[0] - px(3), y, box[2] + px(3), y + px(38))
    y = m + px(16) + 3 * px(48) + px(8)
    d.text((m + px(20), y), models.hint(model), font=font(13), fill=INK, anchor="lm")
    d.text((m + px(20), y + px(20)), "More effort is slower and uses more of your plan.", font=font(12, False),
           fill=MUTED, anchor="lm")
    y = m + px(214)
    d.text((m + px(20), y + px(19)), "Hold to talk", font=f, fill=INK, anchor="lm")
    box = areas["talk"] = (m + px(124), y, m + wd - px(16), y + px(38))
    if choosing:
        pill(img, box, px(19), (226, 66, 16))
        d.text(((box[0] + box[2]) / 2, y + px(19)), "Press the key you want", font=f, fill=(255, 255, 255), anchor="mm")
    else:
        pill(img, box, px(19), (248, 220, 200) if hover == "talk" else CREAM_DEEP)
        d.text((box[0] + px(18), y + px(19)), talk or "Off", font=f, fill=INK, anchor="lm")
        d.text((box[2] - px(18), y + px(19)), "Change", font=small, fill=(196, 52, 10), anchor="rm")
    note = problem or ("Esc keeps the old one. Delete turns this off." if choosing else
                       "Works in any app. Let go to send." if talk else "Pick a key to talk from any app.")
    d.text((m + px(20), y + px(50)), note, font=font(12, bool(problem)), fill=(176, 40, 6) if problem else MUTED, anchor="lm")
    return img, areas


SPEECH_LINES = 5


@functools.lru_cache(32)
def _speech(text, note, buttons, hover):
    """What the microphone has heard so far."""
    f = font(17)
    lines = wrap(text, f, px(CARD_W - 44))
    more, lines = len(lines) > SPEECH_LINES, lines[-SPEECH_LINES:]
    img = _panel(px(44) + len(lines) * px(24) + (px(52) if buttons else px(6)))
    d, x, y = ImageDraw.Draw(img), px(BAR_M + 22), px(BAR_M + 14)
    d.text((x, y), note, font=font(13), fill=MUTED)
    y += px(22)
    for i, line in enumerate(lines):
        d.text((x, y), ("\u2026 " if more and i == 0 else "") + " ".join(word for word, _ in line), font=f, fill=INK)
        y += px(24)
    return img, _buttons(img, buttons, y + px(8), hover)


CARDS = {"message": _message, "picker": _picker, "speech": _speech}


def _countdown(img, box, name, left):
    """The main button fills up while Bloom waits to send."""
    b, f = box, font(15)
    mask = rounded(b[2] - b[0], b[3] - b[1], px(19))
    paint(img, mask, (238, 150, 112), at=(b[0], b[1]))
    done = mask.copy()
    done.paste(0, (round((b[2] - b[0]) * (1 - left)), 0, *mask.size))
    paint(img, done, (226, 66, 16), at=(b[0], b[1]))
    ImageDraw.Draw(img).text(((b[0] + b[2]) / 2, (b[1] + b[3]) / 2), name, font=f, anchor="mm", fill=(255, 255, 255))


@functools.cache
def _wave_color(wd, h):
    return gradient((wd, h), (222, 56, 8), AMBER, 0)


def _wave(img, levels, shift, left=None, top=None, tall_as=42):
    """The live sound meter. levels: 0 to 1, newest last. shift: 0 to 1, how far it has moved towards the next bar."""
    wd, h, step, r = px(len(levels) * WAVE_STEP), px(tall_as), WAVE_STEP * S, 1.45 * S
    left, top = left or px(BAR_M + 66), top or px(BAR_M) + (px(BAR_H) - h) // 2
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


@functools.lru_cache(96)
def _bar(action, hover, label, listening):
    img = _base().copy()
    m, wd, h = px(BAR_M), px(BAR_W), px(BAR_H)
    cy = m + h // 2
    if not listening:
        x1 = m + px(END - 114)
        box = (x1 - px(PICK_W), cy - px(17), x1, cy + px(17))
        pill(img, box, px(17), (248, 220, 200) if hover == "picker" else CREAM_DEEP)
        ImageDraw.Draw(img).text(((box[0] + box[2]) / 2 - px(8), cy), label, font=font(13), fill=INK, anchor="mm")
        icon(img, "down", box[2] - px(15), cy + px(1), MUTED)
        cx = m + px(END - 86)
        if hover == "mic":
            _disc(img, cx, cy, px(19), CREAM_DEEP)
        icon(img, "mic", cx, cy, INK)
    cx = m + px(END - 34)
    _disc(img, cx, cy, px(20), _send_fill(hover == "send"))
    icon(img, action, cx, cy, (255, 255, 255))
    cx = m + px(END + 6)
    if hover == "minimise":
        _disc(img, cx, cy, px(14), CREAM_DEEP)
    icon(img, "minimise", cx, cy, INK if hover == "minimise" else MUTED)
    return img


def bar(action, hover, label, chip, card, opened, sound=None, left=None, working=False):
    """action: "send" or "stop". card: None or (its kind, its arguments...). opened: 0 to 1, how far it has appeared.
    sound: while listening, (levels, shift, level now). left: how much of the countdown to sending is left, 0 to 1.
    working: leaves room in the line under the bar for the loading flower.
    Returns the picture, the clickable areas, where the contents end, and the box for the loading flower or None."""
    img = _bar(action, hover if hover in ("mic", "send", "picker", "minimise") else None, label, bool(sound)).copy()
    m, wd, h = px(BAR_M), px(BAR_W), px(BAR_H)
    cy, x1, end = m + h // 2, m + px(END - 114), m + px(END)
    areas = {"flower": (m, m, m + px(60), m + h),
             "mic": (end - px(108), cy - px(22), end - px(62), cy + px(22)),
             "send": (end - px(58), cy - px(24), end - px(12), cy + px(24)),
             "minimise": (end - px(12), cy - px(24), m + wd - px(2), cy + px(24)),
             "bar": (m, m, m + wd, m + h)}
    if sound:
        levels, shift, loud = sound
        _wave(img, levels, shift)
        cx = end - px(86)
        _disc(img, cx, cy, (18 + 6 * loud) * S, AMBER, 0.55)
        _disc(img, cx, cy, px(18), (96, 44, 26) if hover == "mic" else NIGHT)
        icon(img, "stop", cx, cy, (255, 255, 255))
    else:
        areas = {"picker": (x1 - px(PICK_W), cy - px(19), x1, cy + px(19)), **areas}
    top = m + h + px(10)
    end = top + px(28)
    spot = None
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
        small = font(13)
        room = px(LOADER_SMALL + 5) if working else 0
        tw = round(small.getlength(chip)) + px(28) + room
        x0 = (WINDOW[0] - tw) // 2
        pill(img, (x0, top, x0 + tw, top + px(28)), px(14), NIGHT, 0.86)
        ImageDraw.Draw(img).text(((WINDOW[0] + room) / 2, top + px(14)), chip, font=small, fill=CREAM, anchor="mm")
        if working:
            n = loader(px(LOADER_SMALL)).width
            x, y = x0 + px(10 + LOADER_SMALL / 2) - n // 2, top + px(14) - n // 2
            spot = (x, y, x + n, y + n)
    return img, areas, end, spot


# ---------------------------------------------------------------- while the bar is minimised

NOTE_W, NOTE_H = 420, 48                 # what shows that Bloom is listening
NOTE = (px(NOTE_W + 2 * BAR_M), px(2 * BAR_M + NOTE_H + 34))


@functools.cache
def _note_base(second):
    img = Image.new("RGBA", NOTE)
    m, wd, h = px(BAR_M), px(NOTE_W), px(NOTE_H) + (px(30) if second else 0)
    shadow(img, rounded(wd, h, px(24)), 11, 6, 0.30, (m, m))
    pill(img, (m, m, m + wd, m + h), px(24), gradient((wd + 1, h + 1), EMBER, AMBER))
    e = max(1, px(1.6))
    pill(img, (m + e, m + e, m + wd - e, m + h - e), px(24) - e, CREAM)
    img.alpha_composite(flower(34), (m + px(8), m + px(NOTE_H) // 2 - px(17)))
    return img


def note(status, words, levels, shift):
    """A small sign that Bloom is listening: the sound meter, and the end of what was heard."""
    img = _note_base(bool(words)).copy()
    d, m, f, small = ImageDraw.Draw(img), px(BAR_M), font(15), font(13)
    cy = m + px(NOTE_H) // 2
    room = px(NOTE_W - 66 - 18) - round(small.getlength(status))
    bars = min(len(levels), int(room / px(WAVE_STEP)))
    _wave(img, levels[-bars:], shift, px(BAR_M + 52), cy - px(17), 34)
    d.text((m + px(NOTE_W - 18), cy), status, font=small, fill=MUTED, anchor="rm")
    if words:
        line, wide = [], px(NOTE_W - 40)
        for word in reversed(words.split()):
            if f.getlength(" ".join([word, *line])) > wide - px(16):
                line.insert(0, "\u2026")
                break
            line.insert(0, word)
        d.text((m + px(20), m + px(NOTE_H + 11)), " ".join(line), font=f, fill=INK, anchor="lm")
    return img


def save_icon(path):
    """The flower as a Windows icon, for the tray."""
    n = max(FLOWER.size)
    img = Image.new("RGBA", (n, n))
    img.alpha_composite(FLOWER, ((n - FLOWER.width) // 2, (n - FLOWER.height) // 2))
    img.save(path, sizes=[(k, k) for k in (16, 20, 24, 32, 48, 256)])
