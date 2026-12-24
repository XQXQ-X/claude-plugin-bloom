"""Bloom's icons. They are SVG files in assets/icons, all on a 24 by 24 grid with the same fine, round 1.7-unit line.

Each one is worked out for exactly the pixels it will be shown on, so it is sharp at every display scale. This reads only the
part of SVG that those files use: path (M L H V C Z), rect, circle, and fill="currentColor"."""
import functools
import math
import re
import xml.etree.ElementTree as ET
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

FOLDER = Path(__file__).parent / "assets" / "icons"
GRID, LINE = 24, 1.7
ROUND = 0.5523  # how far a curve's handles are from its ends, for a quarter of a circle


def curve(a, b, c, d, n=16):
    """The points of a cubic curve after its start."""
    return [tuple((1 - t) ** 3 * p + 3 * (1 - t) ** 2 * t * q + 3 * (1 - t) * t * t * r + t ** 3 * s
                  for p, q, r, s in zip(a, b, c, d)) for t in (i / n for i in range(1, n + 1))]


def _path(d):
    lines, at, start = [], (0.0, 0.0), (0.0, 0.0)
    for op, rest in re.findall(r"([A-Za-z])([^A-Za-z]*)", d):
        v = [float(n) for n in re.findall(r"-?\d*\.?\d+", rest)]
        if op == "M":
            at = start = (v[0], v[1])
            lines.append([at])
        elif op == "L":
            lines[-1] += list(zip(v[::2], v[1::2]))
        elif op == "H":
            lines[-1] += [(x, at[1]) for x in v]
        elif op == "V":
            lines[-1] += [(at[0], y) for y in v]
        elif op == "C":
            for i in range(0, len(v), 6):
                lines[-1] += curve(lines[-1][-1], v[i:i + 2], v[i + 2:i + 4], v[i + 4:i + 6])
        elif op == "Z":
            lines[-1].append(start)
        else:
            raise ValueError(f"icons.py can't draw the path command {op}")
        at = lines[-1][-1]
    return lines


def round_box(x0, y0, x1, y1, r):
    """The outline of a rounded rectangle, clockwise from its top left, ending where it began."""
    k, out = r * (1 - ROUND), [(x0 + r, y0), (x1 - r, y0)]
    out += curve((x1 - r, y0), (x1 - k, y0), (x1, y0 + k), (x1, y0 + r)) + [(x1, y1 - r)]
    out += curve((x1, y1 - r), (x1, y1 - k), (x1 - k, y1), (x1 - r, y1)) + [(x0 + r, y1)]
    out += curve((x0 + r, y1), (x0 + k, y1), (x0, y1 - k), (x0, y1 - r)) + [(x0, y0 + r)]
    return out + curve((x0, y0 + r), (x0, y0 + k), (x0 + k, y0), (x0 + r, y0))


@functools.cache
def _shapes(name):
    """[(lines, whether it is filled, its class)]"""
    out = []
    for e in ET.parse(FOLDER / f"{name}.svg").getroot():
        kind, get = e.tag.rsplit("}", 1)[-1], lambda key: float(e.get(key))
        if kind == "path":
            lines = _path(e.get("d"))
        elif kind == "rect":
            lines = [round_box(get("x"), get("y"), get("x") + get("width"), get("y") + get("height"), get("rx"))]
        elif kind == "circle":
            x, y, r = get("cx"), get("cy"), get("r")
            lines = [round_box(x - r, y - r, x + r, y + r, r)]
        else:
            raise ValueError(f"icons.py can't draw <{kind}>")
        out.append((lines, e.get("fill") == "currentColor", e.get("class")))
    return out


def distance(size, lines, reach):
    """How far each pixel of a picture is from the nearest line. Only right up to `reach`; further away it is just large."""
    wd, h = size
    out = np.full((h, wd), 1e6, np.float32)
    for line in lines:
        for (ax, ay), (bx, by) in zip(line, line[1:]):
            x0, x1 = max(0, math.floor(min(ax, bx) - reach)), min(wd, math.ceil(max(ax, bx) + reach))
            y0, y1 = max(0, math.floor(min(ay, by) - reach)), min(h, math.ceil(max(ay, by) + reach))
            if x0 >= x1 or y0 >= y1:
                continue
            x = np.arange(x0, x1, dtype=np.float32)[None, :] + 0.5 - ax
            y = np.arange(y0, y1, dtype=np.float32)[:, None] + 0.5 - ay
            dx, dy = bx - ax, by - ay
            t = np.clip((x * dx + y * dy) / max(dx * dx + dy * dy, 1e-9), 0, 1)
            part = out[y0:y1, x0:x1]
            np.minimum(part, np.hypot(x - t * dx, y - t * dy), out=part)
    return out


def cover(d, half):
    """How much of each pixel a line covers, 0 to 1. half: half its width."""
    return np.clip(half - d + 0.5, 0, 1)


def _draw(shapes, size):
    k = size / GRID
    out = np.zeros((size, size), np.float32)
    for lines, filled, _ in shapes:
        lines = [[(x * k, y * k) for x, y in line] for line in lines]
        out = np.maximum(out, cover(distance((size, size), lines, LINE * k), LINE * k / 2))
        if filled:
            big = Image.new("L", (size * 8,) * 2)
            for line in lines:
                ImageDraw.Draw(big).polygon([(x * 8 - 0.5, y * 8 - 0.5) for x, y in line], fill=255)
            out = np.maximum(out, np.asarray(big.resize((size, size), Image.BOX), np.float32) / 255)
    return Image.fromarray((out * 255).round().astype(np.uint8), "L")


@functools.cache
def mask(name, size):
    """The whole icon as a mask, `size` real pixels wide."""
    return _draw(_shapes(name), size)


@functools.cache
def parts(name, size):
    """The icon without its moving parts, then each of those, for icons that move."""
    shapes = _shapes(name)
    return [_draw([s for s in shapes if s[2] != "moves"], size)] + [_draw([s], size) for s in shapes if s[2] == "moves"]
