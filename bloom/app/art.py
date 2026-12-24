"""Everything Bloom looks like: the cursor, the captions and the bar. Pictures only, no windows."""
import functools
import math
from pathlib import Path

import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

import icons
import models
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

FLOWER = Image.open(Path(__file__).parent / "assets" / "bloom.webp").convert("RGBA")
FLOWER = FLOWER.crop(FLOWER.getchannel("A").point(lambda a: 255 if a > 40 else 0).getbbox())


def px(n):
    return round(n * S)


def font(size, bold=True):
    return font_px(px(size), bold)


@functools.cache
def font_px(pixels, bold=True):
    if MAC:
        return win.font(pixels, bold)
    return ImageFont.truetype("seguisb.ttf" if bold else "segoeui.ttf", pixels)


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


@functools.cache
def _hanging_flower():
    big = Image.new("RGBA", (px(38) * 2,) * 2)
    big.alpha_composite(_flower_big(30), (px(38) - px(30),) * 2)
    return big.filter(SOFT)


DOTS = 24                   # steps in one round of the typing icon


@functools.lru_cache(DOTS)
def _typing(step):
    """The typing icon, twice as large as it is shown: on a small dark disc, a pen that writes a line of ink."""
    k, wide = S * 2, 36
    n = math.ceil((wide + 14) * k)
    c, r = n / 2, wide / 2 * k
    img = Image.new("RGBA", (n, n))
    shadow(img, rounded(r * 2, r * 2, r), 6, 3, 0.30, (round(c - r),) * 2)
    pill(img, (c - r, c - r, c + r, c + r), r, (92, 74, 64))
    r -= k
    pill(img, (c - r, c - r, c + r, c + r), r, NIGHT)
    size, t = round(23 * k), step / DOTS
    pen, ink = icons.parts("typing", size)
    x, y = round(c - size / 2), round(c - size / 2)
    # the line runs from left to right in the first three quarters, stays a moment and fades
    grown, fade = min(1.0, t / 0.72), 1 - max(0.0, (t - 0.86) / 0.14)
    left, right = size * INKED[0] / icons.GRID, size * INKED[1] / icons.GRID
    tip = left + (right - left) * (1 - (1 - grown) ** 1.6)
    ink = ink.copy()
    ink.paste(0, (round(tip), 0, size, size))
    paint(img, ink, GLOW, fade, (x, y))
    sway = (tip - right) * 0.42 * fade + size * 0.02 * math.sin(t * math.tau * 5) * (grown < 1)
    paint(img, pen, CREAM, at=(round(x + sway + size * 0.09), y))
    return img.filter(SOFT)


INKED = 4, 20               # from where to where the line runs in typing.svg


def cursor(turn=0.0, load=None, press=0.0, ripple=None, stretch=(0.0, 0.0), offset=(0.0, 0.0), typing=None):
    """turn: how far the arrow leans. press: 0 to 1, pushed down by a click.
    load: while Bloom works, how far round the loading flower is, 0 to 1. Otherwise None, for Bloom's own flower.
    ripple: 0 to 1 through the click ring, or None. offset: the part of a pixel left over from its position.
    typing: while Bloom types, the step of the typing icon, which then takes the flower's place."""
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
    if load is None or typing is not None:
        big = _hanging_flower() if typing is None else _typing(typing)
        img.alpha_composite(_placed(big, (big.width / 2,) * 2, at, 0, size=size))
        return img
    wide = round(LOADER * S * size * 2) / 2
    corner = [math.floor(v) - math.ceil(wide / 2) - 2 for v in at]
    img.alpha_composite(loader(wide, load, *(round((v % 1) * 4) / 4 for v in at)), corner)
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
    m, r = px(CAP_M), min(px(22), h // 2)
    img = Image.new("RGBA", (wd + 2 * m, h + 2 * m))
    shadow(img, rounded(wd, h, r), 9, 5, 0.28, (m, m))
    pill(img, (m, m, m + wd, m + h), r, (92, 74, 64))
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

FACE = 38                  # the flower on the bar
METER_W = 28               # the usage ring beside the microphone
BAR_W, BAR_H, BAR_M = 712 + METER_W + 10, 60, 26
END = BAR_W - 32           # the round button ends here; after it comes the one that minimises
CARD_W = 500
PICK_W = 166
ENTRY = (66, 14, END - 66 - 116 - METER_W - 10 - PICK_W - 8, 32)  # x, y, w, h inside the bar
WINDOW = (px(BAR_W + 2 * BAR_M), px(2 * BAR_M + BAR_H + 296))
WAVE_STEP = 5              # space between the bars of the sound meter
WAVE_BARS = (END - 66 - 118 - METER_W - 10) // WAVE_STEP


def icon(img, name, cx, cy, color, size=20):
    n = px(size)
    paint(img, icons.mask(name, n), color, at=(round(cx - n / 2), round(cy - n / 2)))


OVER, DOWN = (243, 238, 232), (232, 224, 215)   # behind a button that is pointed at, and one that is held down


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
    img.alpha_composite(flower(FACE), (m + px(32 - FACE / 2), m + h // 2 - px(FACE / 2)))
    return img


@functools.cache
def _send_fill(hover):
    return gradient((px(40) + 1,) * 2, EMBER, (255, 122, 48)) if hover else gradient((px(40) + 1,) * 2, (66, 49, 42), INK)


def _panel(h):
    m, wd = px(BAR_M), px(CARD_W)
    img = Image.new("RGBA", (wd + 2 * m, h + 2 * m))
    body, e = rounded(wd, h, px(20)), max(1, px(1))
    shadow(img, body, 10, 6, 0.18, (m, m))
    shadow(img, body, 2, 1, 0.12, (m, m))
    pill(img, (m, m, m + wd, m + h), px(20), HAIR)
    pill(img, (m + e, m + e, m + wd - e, m + h - e), px(20) - e, CREAM)
    return img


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
                pill(img, box, px(16), INK if on else CREAM)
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
        pill(img, box, px(19), INK)
        d.text(((box[0] + box[2]) / 2, y + px(19)), "Press the key you want", font=f, fill=(255, 255, 255), anchor="mm")
    else:
        pill(img, box, px(19), DOWN if hover == "talk" else CREAM_DEEP)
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


CARDS = {"message": _message, "picker": _picker, "speech": _speech}


def _countdown(img, box, name, left):
    """The main button fills up while Bloom waits to send."""
    b, f = box, font(15)
    mask = rounded(b[2] - b[0], b[3] - b[1], px(19))
    paint(img, mask, (158, 143, 134), at=(b[0], b[1]))
    done = mask.copy()
    done.paste(0, (round((b[2] - b[0]) * (1 - left)), 0, *mask.size))
    paint(img, done, INK, at=(b[0], b[1]))
    ImageDraw.Draw(img).text(((b[0] + b[2]) / 2, (b[1] + b[3]) / 2), name, font=f, anchor="mm", fill=(255, 255, 255))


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
    icon(img, action, cx, cy, (255, 255, 255), 20 if press == "send" else 22)
    cx = m + px(END + 6)
    if hover == "minimise":
        _disc(img, cx, cy, px(14), DOWN if press == "minimise" else CREAM_DEEP)
    icon(img, "minimise", cx, cy, INK if hover == "minimise" else MUTED, 16 if press == "minimise" else 18)
    return img


def bar(action, hover, label, chip, card, opened, sound=None, left=None, working=False, press=None, used=None):
    """action: "send" or "stop". card: None or (its kind, its arguments...). opened: 0 to 1, how far it has appeared.
    sound: while listening, (levels, shift, level now). left: how much of the countdown to sending is left, 0 to 1.
    used: how much of the plan is used, 0 to 100, or None if that isn't known. press: the button that is held down.
    working: leaves room in the line under the bar for the loading flower.
    Returns the picture, the clickable areas, where the contents end, and the box for the loading flower or None."""
    img = _bar(action, hover if hover in ("mic", "send", "picker", "minimise") else None, label, bool(sound), press).copy()
    m, wd, h = px(BAR_M), px(BAR_W), px(BAR_H)
    cy, x1, end = m + h // 2, m + px(END - 124 - METER_W), m + px(END)
    areas = {"flower": (m, m, m + px(60), m + h),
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
        icon(img, "stop", cx, cy, (255, 255, 255), 20)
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
        small = font(13, False)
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


# ---------------------------------------------------------------- minimised

BLOB = 44                  # the flower
BLOB_Y = BAR_M + 10        # its middle, from the top of the window
PILL_Y, PILL_H = BLOB_Y + 21, 26   # the pill tucks in just under it
MINI = (px(440), px(150))  # the picture: the flower, the pill, and up to two lines under it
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
        icon(layer, "stop", sx, cy, (255, 255, 255), 14)
        areas["stop"] = (x1 - px(28), y0 - px(2), x1 + px(3), y0 + h + px(4))
    if layer is not img:
        layer.putalpha(layer.getchannel("A").point(lambda a: int(a * opacity)))
        img.alpha_composite(layer)
    areas["usage"] = (x0, y0, x0 + px(SPOT), y0 + h)
    areas["pill"] = (x0, y0, x1, y0 + h)
    return areas


@functools.lru_cache(32)
def _blob(size, working):
    """The flower and its shadow. While Bloom works, a pale disc for the loading flower."""
    n = px(size) + px(20)
    img, c = Image.new("RGBA", (n, n)), n / 2
    if working:
        r = px(size) / 2 - px(2)
        shadow(img, rounded(r * 2, r * 2, r), 5, 3, 0.32, (round(c - r),) * 2)
        pill(img, (c - r, c - r, c + r, c + r), r, HAIR)
        r -= max(1, S)
        pill(img, (c - r, c - r, c + r, c + r), r, CREAM)
        return img
    shape = flower(size)
    at = ((n - shape.width) // 2,) * 2
    shadow(img, shape.getchannel("A"), 5, 3, 0.36, at)
    img.alpha_composite(shape, at)
    return img


@functools.lru_cache(64)
def _glow(r):
    """Soft light around the flower while it hears something. r: real pixels."""
    d = np.hypot(np.arange(2 * r)[None, :] + 0.5 - r, np.arange(2 * r)[:, None] + 0.5 - r) / r
    img = Image.new("RGBA", (2 * r, 2 * r), (*AMBER, 255))
    img.putalpha(Image.fromarray((np.clip(1 - d, 0, 1) ** 0.7 * 235).astype(np.uint8), "L"))
    return img


def _put_blob(img, cx, cy, size, load=None, loud=0.0):
    if loud:
        glow = _glow(px(size / 2 + 3 + 9 * loud))
        img.alpha_composite(glow, (cx - glow.width // 2, cy - glow.height // 2))
    pic = _blob(size, load is not None)
    img.alpha_composite(pic, (round(cx - pic.width / 2), round(cy - pic.height / 2)))
    if load is not None:
        turning = loader(px(size - 14), load)
        img.alpha_composite(turning, (round(cx - turning.width / 2), round(cy - turning.height / 2)))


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


def mini(label, stop, hover, press, used, wide, load, loud, note):
    """Bloom while it is minimised: a small flower, and under it a pill with the usage ring, what Bloom is doing and a stop button.
    wide: the pill's width now. load: how far round the loading flower is, or None. loud: 0 to 1, how loud it is while listening.
    note: lines to show under the pill. Returns the picture, its clickable areas and where it ends."""
    img = Image.new("RGBA", MINI)
    cx, cy = MINI[0] // 2, px(BLOB_Y)
    areas = _mini_pill(img, cx, label, stop, hover, press, used, wide)
    size = BLOB - 2 if press == "flower" else BLOB + 2 if hover in ("flower", "pill") else BLOB
    _put_blob(img, cx, cy, size, load, loud)
    r = px(BLOB) // 2 - px(1)
    areas["flower"] = (cx - r, cy - r, cx + r, cy + r)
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


def content(img):
    """What is on the bar, without the bar itself and the flower, for the moment it shrinks."""
    m, wd, h = px(BAR_M), px(BAR_W), px(BAR_H)
    e = px(4)
    pic = img.crop((m, m, m + wd, m + h))
    keep = Image.new("L", pic.size)
    keep.paste(rounded(wd - 2 * e, h - 2 * e, h / 2 - e), (e, e))
    keep.paste(0, (0, 0, px(58), h))
    pic.putalpha(ImageChops.multiply(pic.getchannel("A"), keep))
    return pic


def morph(t, inside, used):
    """Between the bar (t = 0) and the small flower (t = 1). inside: what content() gave."""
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
    size = FACE + (BLOB - FACE) * t + 3 * math.sin(math.pi * max(0.0, t - 0.6) / 0.4)   # a little spring as it lands
    x = m + px(32) + (mid - m - px(32)) * t
    pic = flower(round(size))
    img.alpha_composite(pic, (round(x - pic.width / 2), round(cy - pic.height / 2)))
    return img


def save_icon(path):
    """The flower as a Windows icon, for the tray."""
    n = max(FLOWER.size)
    img = Image.new("RGBA", (n, n))
    img.alpha_composite(FLOWER, ((n - FLOWER.width) // 2, (n - FLOWER.height) // 2))
    img.save(path, sizes=[(k, k) for k in (16, 20, 24, 32, 48, 256)])
