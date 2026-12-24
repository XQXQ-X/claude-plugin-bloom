"""The panel behind the model button: the model, its version, how hard it thinks, and the key to hold for talking.

Pictures and places only, like art.py. bloom.py shows it in a window of its own, so it never covers the message box."""
import functools

from PIL import Image, ImageDraw

import art
import icons
import models
from art import CREAM, CREAM_DEEP, DOWN, EMBER, HAIR, INK, MUTED, WARN, WHITE, font, pill, px

WIDE, PAD, INSET = 400, 20, 8      # the panel, where words start, and where rows start
ROW, CONTROL, STEP = 52, 32, 44    # heights: a model, a control, and from one control to the next
SIDE = 88                          # where the controls start
GAP, EDGE = 10, 8                  # space between the panel and the bar, and to the edge of the screen
ROOM = (px(2 * WIDE + 2 * art.BAR_M), px(470 + 2 * art.BAR_M))    # the window
STOPS = tuple(f"family:{f}" for f in models.FAMILIES)


def stops(model):
    """What the arrow keys go through."""
    family, _ = models.split(model)
    some = ("versions",) if len(models.FAMILIES.get(family, ("", ()))[1]) > 1 else ()
    return (*STOPS, *some, *(("efforts",) if models.efforts(model) else ()), "talk")


def places(model, effort):
    """Which version and which effort are chosen, counted from the left. The marker slides there."""
    family, version = models.split(model)
    versions, levels = models.FAMILIES.get(family, ("", ()))[1], [k for k, _ in models.efforts(model)]
    now = models.effort(model, effort)
    return (versions.index(version) if version in versions else -1), (levels.index(now) if now in levels else -1)


def _note(problem, choosing, talk):
    text = problem or ("Esc keeps the old key. Delete turns this off" if choosing else
                       "Works in any app. Let go to send" if talk else "Pick a key to talk from any app")
    return [" ".join(word for word, _ in line) for line in art.wrap(text, font(12, False), px(WIDE - 2 * PAD))]


def size(problem="", choosing=False, talk="", two=False):
    """The panel without its shadow, in real pixels. two: in two columns, for when there is little height."""
    models_h, rest = 36 + len(STOPS) * ROW, 2 * STEP + 24 + 13 + STEP + 16 * len(_note(problem, choosing, talk))
    return (px(2 * WIDE), px(max(models_h + 10, 14 + rest + 10))) if two else (px(WIDE), px(models_h + 9 + 12 + rest + 10))


def place(bar, button, screen, one, two):
    """Where the panel goes: under the bar, or above it when there is no room, and always on the screen.
    bar, screen: left, top, right, bottom. button: the right edge of the model button. one, two: its size in one and in two columns.
    Returns x, y, whether it is above the bar, and whether it has two columns."""
    left, top, right, bottom = (v + d for v, d in zip(screen, (px(EDGE), px(EDGE), -px(EDGE), -px(EDGE))))
    under, over = bottom - bar[3] - px(GAP), bar[1] - px(GAP) - top
    for columns, (wd, h) in enumerate((one, two)):
        if h <= max(under, over) or columns:
            up = h > under and over > under
            y = bar[1] - px(GAP) - h if up else bar[3] + px(GAP)
            return max(left, min(button - wd, right - wd)), max(top, min(y, bottom - h)), up, bool(columns)


@functools.lru_cache(8)
def _fade_side(wd, h, up):
    """Keeps the panel's shadow off the bar."""
    m, gap = px(art.BAR_M), px(GAP)
    side = Image.new("L", (1, h), 255)
    for i in range(m):
        side.putpixel((0, h - 1 - i if up else i), max(0, min(255, round(255 * (i - m + gap) / gap))))
    return side.resize((wd, h))


@functools.lru_cache(16)
def _empty(wd, h, up):
    img = art._sheet(wd, h).copy()
    img.putalpha(art.ImageChops.multiply(img.getchannel("A"), _fade_side(*img.size, up)))
    return img


def _choice(img, box, options, chosen, spot, warm, kind, areas):
    """A row of options with a pale marker that slides to the chosen one."""
    x0, y0, x1, y1 = box
    e, r, bold = px(3), (y1 - y0) / 2, font(13)
    words = [bold.getlength(shown) for _, shown in options]
    spare, edges = (x1 - x0 - sum(words)) / len(options), [x0]      # the same space around every word
    for wide in words:
        edges.append(edges[-1] + wide + spare)
    pill(img, box, r, CREAM_DEEP)
    for i, (value, _) in enumerate(options):
        a, b = round(edges[i]), round(edges[i + 1])
        areas[f"{kind}:{value}"] = (a, y0, b, y1)
        if (on := warm.get(f"{kind}:{value}", 0)) and value != chosen:
            pill(img, (a + e, y0 + e, b - e, y1 - e), r - e, DOWN, on)
    if spot >= 0:
        i = min(int(spot), len(options) - 1)
        t = min(spot, len(options) - 1) - i
        a, b = (edges[i + k] + ((edges[i + 1 + k] - edges[i + k]) * t if t else 0) for k in (0, 1))
        a, b = a + e, b - e
        body = art.rounded(b - a, y1 - y0 - 2 * e, r - e)
        art.quick_shadow(img, body, 2, 1, 0.20, (round(a), y0 + e))
        pill(img, (a, y0 + e, b, y1 - e), r - e, WHITE)
    d = ImageDraw.Draw(img)
    for i, (value, shown) in enumerate(options):
        on = value == chosen
        d.text(((edges[i] + edges[i + 1]) / 2, (y0 + y1) / 2), shown, font=font(13, on), fill=INK if on else MUTED, anchor="mm")


def _outline(img, box, r):
    """Shows where the arrow keys are."""
    e, x, y = max(1.5, 1.6 * art.S), box[0], box[1]
    mask = art.rounded(box[2] - x, box[3] - y, r)
    inner = Image.new("L", mask.size)
    inner.paste(art.rounded(box[2] - x - 2 * e, box[3] - y - 2 * e, r - e, e % 1, e % 1), (int(e), int(e)))
    art.paint(img, art.ImageChops.subtract(mask, inner), EMBER, 0.85, (x, y))


@functools.lru_cache(64)
def draw(model, effort, talk, choosing, problem, warm=(), ticks=(), spots=None, at=None, up=False, two=False):
    """warm: ((area, 0 to 1), ...) for what is or was just pointed at. ticks: the same for the ticks beside the models.
    spots: where the two markers are. at: what the arrow keys are on.
    Returns the picture and its clickable areas, measured from the picture's own corner."""
    family, version = models.split(model)
    wd, h = size(problem, choosing, talk, two)
    img, m, areas = _empty(wd, h, up).copy(), px(art.BAR_M), {}
    warm, ticks = dict(warm), dict(ticks) if ticks else {family: 1}
    spots, d = spots or places(model, effort), ImageDraw.Draw(img)
    title, line = font(12), max(1, px(1))
    d.text((m + px(PAD), m + px(24)), "Model", font=title, fill=MUTED, anchor="lm")
    right = m + px(WIDE)
    for i, (key, (name, versions, _)) in enumerate(models.FAMILIES.items()):
        y, on = m + px(36 + i * ROW), key == family
        box = areas[f"family:{key}"] = (m + px(INSET), y, right - px(INSET), y + px(ROW))
        if warm.get(f"family:{key}"):
            pill(img, box, px(art.ROW_R), CREAM_DEEP, warm[f"family:{key}"])
        shown = version if on and version else versions[0]
        d.text((m + px(PAD), y + px(18)), f"{name} {shown.replace('-', '.')}", font=font(15), fill=INK, anchor="lm")
        d.text((m + px(PAD), y + px(36)), models.about(key, shown), font=font(13, False), fill=MUTED, anchor="lm")
        if ticks.get(key):
            n = px(20)
            art.paint(img, icons.mask("check", n), EMBER, ticks[key], (right - px(PAD) - n, y + (px(ROW) - n) // 2))

    x, y = m, m + px(36 + len(STOPS) * ROW + 9)
    if two:
        x, y = right, m + px(14)
        pill(img, (x, m + px(PAD), x + line, m + h - px(PAD)), 0, HAIR)
    else:
        pill(img, (x + px(PAD), y, right - px(PAD), y + line), 0, HAIR)
        y += px(12)
    end = x + px(WIDE - PAD)

    def label(text, top):
        d.text((x + px(PAD), top + px(CONTROL) / 2), text, font=font(14, False), fill=INK, anchor="lm")
        return x + px(SIDE), top, end, top + px(CONTROL)
    chosen = models.effort(model, effort)
    rows = (("versions", "Version", "model", [(f"claude-{family}-{v}", v.replace("-", ".")) for v in
                                              models.FAMILIES.get(family, ("", ()))[1]], model, spots[0]),
            ("efforts", "Effort", "effort", models.efforts(model), chosen, spots[1]))
    groups = {}
    for i, (group, words, kind, options, now, spot) in enumerate(rows):
        groups[group] = box = label(words, y + i * px(STEP))
        if options:
            _choice(img, box, options, now, spot, warm, kind, areas)
        else:
            d.text((box[0], (box[1] + box[3]) / 2), "This version has no effort setting" if kind == "effort" else version,
                   font=font(13, False), fill=MUTED, anchor="lm")
    y += 2 * px(STEP)
    d.text((x + px(PAD), y + px(4)), "More effort is slower and uses more of your plan", font=font(12, False), fill=MUTED, anchor="lm")
    y += px(24)
    pill(img, (x + px(PAD), y, x + px(WIDE - PAD), y + line), 0, HAIR)
    y += px(13)
    box = label("Hold to talk", y)
    box = areas["talk"] = groups["talk"] = (x + px(SIDE + 24), *box[1:])
    mid = (box[1] + box[3]) / 2
    if choosing:
        pill(img, box, px(CONTROL) / 2, INK)
        d.text(((box[0] + box[2]) / 2, mid), "Press the key you want", font=font(13), fill=WHITE, anchor="mm")
    else:
        pill(img, box, px(CONTROL) / 2, CREAM_DEEP)
        if warm.get("talk"):
            pill(img, box, px(CONTROL) / 2, DOWN, warm["talk"])
        d.text((box[0] + px(14), mid), talk or "Off", font=font(13), fill=INK, anchor="lm")
        d.text((box[2] - px(14), mid), "Change", font=font(13), fill=WARN, anchor="rm")
    for i, words in enumerate(_note(problem, choosing, talk)):
        d.text((x + px(PAD), y + px(STEP + 4 + 16 * i)), words, font=font(12, False), fill=WARN if problem else MUTED, anchor="lm")
    if at in areas or at in groups:
        _outline(img, groups.get(at) or areas[at], px(art.ROW_R) if at.startswith("family:") else px(CONTROL) / 2)
    areas["panel"] = (m, m, m + wd, m + h)
    return img, areas
