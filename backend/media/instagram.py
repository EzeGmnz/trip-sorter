"""Where each picture goes in its frame, for posts, stories and layouts. `platforms.py` has the sizes.

`frontend/lib/share.ts` works out the same places to show them. `backend/media/tests/crops.json` has examples that both are tested with.
Nothing is ever sent to Instagram, and none of this touches a file.

Good to know:
- After changing where pictures go on purpose, write `test_arrange.examples()` to `crops.json` and make the page follow.
- Only cut faces are marked: of a landscape something is nearly always cut.
"""
import math
import re

from PIL import Image

from . import export, match, platforms
from .platforms import around_whole, whole_box, whole_number

FEED, STORY = platforms.LIMITS[platforms.FEED].photo, platforms.LIMITS[platforms.STORY].photo

# The most a picture can be enlarged in its frame, from the largest part of it that fits.
CLOSEST = 5
# The space between the photos of a layout, as a share of the width, and its color.
SPACE, SPACE_COLOR = .011, "#ffffff"
# The least a line can leave of a layout for the photos on one side of it.
LEAST = .15
# Photos in rows or in columns, with how many go in each. How large each row or column is follows, when that isn't the same for all.
LAYOUTS = {
    "columns-1-1": None, "rows-1-1": None,
    "columns-1-1-1": None, "rows-1-1-1": None, "rows-1-2": [.6, .4], "rows-2-1": [.4, .6], "columns-1-2": None, "columns-2-1": None,
    "rows-2-2": None, "rows-1-1-1-1": None, "rows-1-3": [.65, .35],
    "rows-2-2-2": None, "rows-3-3": None,
}


def counts(layout):
    return [int(n) for n in layout.split("-")[1:]]


def usual_lines(layout):
    """Where the lines are until the owner drags one: the size of each row or column, and of each photo in it, as shares."""
    n = counts(layout)
    return {"bands": LAYOUTS[layout] or [round(1 / len(n), 4)] * len(n), "cells": [[round(1 / k, 4)] * k for k in n]}


def read_lines(layout, sent):
    """Lines as they were sent, or nothing if they don't belong to this layout."""
    def shares(values, count):
        if not isinstance(values, list) or len(values) != count or not all(type(v) in (int, float) and math.isfinite(v) and v > 0 for v in values):
            raise ValueError("Unknown lines")
        out = [v / sum(values) for v in values]
        # A little room for rounding.
        if count > 1 and min(out) < LEAST - .002:
            raise ValueError("Unknown lines")
        return [round(v, 4) for v in out]
    n = counts(layout)
    if len(sent["cells"]) != len(n):
        raise ValueError("Unknown lines")
    return {"bands": shares(sent["bands"], len(n)), "cells": [shares(c, k) for c, k in zip(sent["cells"], n)]}


def cuts(shares, length, space):
    """A length in parts of whole pixels, with a space between them."""
    free, at, out = length - space * (len(shares) - 1), 0, []
    for n, share in enumerate(shares):
        start, at = whole_number(free * at) + n * space, at + share
        out.append((start, whole_number(free * at) + n * space))
    return out


def frames(layout, size, lines=None, gap=True):
    """Where each photo of a layout goes, as (left, top, right, bottom) in pixels, one row or column after another."""
    rows, lines, space = layout.startswith("rows"), lines or usual_lines(layout), whole_number(size[0] * SPACE) if gap else 0
    along, across = (size[1], size[0]) if rows else size
    return [(a, start, b, stop) if rows else (start, a, stop, b)
            for (start, stop), shares in zip(cuts(lines["bands"], along, space), lines["cells"]) for a, b in cuts(shares, across, space)]


def usual_layout(photos):
    """A layout for photos that lost theirs, because one of them left. Given as (width, height). Wide ones go on top of each other."""
    wide = sum(w > h for w, h in photos) * 2 >= len(photos)
    return {2: "rows-1-1" if wide else "columns-1-1", 3: "rows-1-1-1" if wide else "rows-1-2", 4: "rows-1-1-1-1" if wide else "rows-2-2", 6: "rows-2-2-2"}[len(photos)]


def crop_place(width, height, target, boxes, crop=None):
    """Largest crop of the target shape, centered on the subject, or the owner's, as (left, top, right, bottom). Says if a face doesn't fit."""
    ratio = target[0] / target[1]
    w, h = (width, width / ratio) if width / height < ratio else (height * ratio, height)
    if boxes:
        x0, y0 = min(b[0] for b in boxes) * width, min(b[1] for b in boxes) * height
        x1, y1 = max(b[0] + b[2] for b in boxes) * width, max(b[1] + b[3] for b in boxes) * height
        # Faces sit better a little above the middle.
        cx, cy = (x0 + x1) / 2, (y0 + y1) / 2 + h * .08
    else:
        x0, y0, x1, y1, cx, cy = 0, 0, 0, 0, width / 2, height / 2
    if crop:
        w, h, cx, cy = w / crop["z"], h / crop["z"], crop["x"] * width, crop["y"] * height
    left, top = min(max(cx - w / 2, 0), width - w), min(max(cy - h / 2, 0), height - h)
    cut = bool(boxes) and (x0 < left - 1 or y0 < top - 1 or x1 > left + w + 1 or y1 > top + h + 1)
    return (left, top, min(left + w, width), min(top + h, height)), cut


def crop_box(width, height, target, boxes, crop=None):
    """The same in whole pixels."""
    box, cut = crop_place(width, height, target, boxes, crop)
    return tuple(round(v) for v in box), cut


def is_whole(crop):
    return bool(crop and crop.get("whole"))


def cuts_a_face(width, height, target, faces, crop=None):
    """Only faces are worth saying: of a landscape something is nearly always cut off."""
    return not is_whole(crop) and crop_box(width, height, target, faces, crop)[1]


def picture(im, size, boxes, crop=None, around="#000000", exact=False, dress=None):
    """What a frame shows of a photo, at this size or less when the photo has less. `around` is what's next to one that shows whole.

    A place in a layout has to be `exact`, because the others are at that size too. `dress` changes the photo once it's cut and at its size, as `reference.dress` says.
    """
    def cut(box, to):
        if not dress:
            return export.resized(im, box, to)
        return match.as_picture(dress(export.values(im, box, to), tuple(v / side for v, side in zip(box, (*im.size, *im.size)))))
    if not is_whole(crop):
        # Exact for the owner's, so it's what they saw.
        box = (crop_place if crop else crop_box)(*im.size, size, boxes, crop)[0]
        return cut(box, size if exact else platforms.fit(size, box[2] - box[0], box[3] - box[1]))
    size = size if exact else platforms.fit(size, *around_whole(*im.size, size))
    left, top, right, bottom = whole_box(*im.size, size)
    out = Image.new("RGB", size, around)
    out.paste(cut((0, 0, *im.size), (right - left, bottom - top)), (left, top))
    return out


def read_crop(sent):
    """A crop as it was sent: its middle, how close it is and the rotation it was made in, or that all of the photo shows."""
    if sent is None:
        return None
    if sent.get("whole") is True:
        return {"whole": True}
    x, y, z, o = (sent[k] for k in "xyzo")
    if not all(type(v) in (int, float) and math.isfinite(v) for v in (x, y, z)) or not (0 <= x <= 1 and 0 <= y <= 1 and 1 <= z <= CLOSEST) or o not in range(1, 9):
        raise ValueError("Unknown crop")
    return {"x": round(x, 5), "y": round(y, 5), "z": round(z, 4), "o": o}


def around(color):
    """The color next to a photo that shows whole: its own, dark enough to leave the attention to the photo. Colors are as in `analysis.main_color`."""
    _, strength, hue = color or (0, 0, 0)
    # A gray photo has a hue that means nothing.
    c, angle = min(.08, strength * .9) * min(1, strength / .03), math.radians(hue)
    while True:
        a, b = c * math.cos(angle), c * math.sin(angle)
        x, y, z = ((.32 + p * a + q * b) ** 3 for p, q in ((.3963377774, .2158037573), (-.1055613458, -.0638541728), (-.0894841775, -1.291485548)))
        light = (4.0767416621 * x - 3.3077115913 * y + .2309699292 * z, -1.2684380046 * x + 2.6097574011 * y - .3413193965 * z, -.0041960863 * x - .7034186147 * y + 1.707614701 * z)
        if c < .002 or all(-.0005 < v < 1.0005 for v in light):
            return "#" + "".join(f"{round(255 * (12.92 * v if v <= .0031308 else 1.055 * v ** (1 / 2.4) - .055)):02x}" for v in (min(1, max(0, v)) for v in light))
        # Less strength rather than another hue.
        c *= .92


def is_layout(name):
    return isinstance(name, str) and re.fullmatch(r"[a-z]+(-\d)+", name) is not None and name in LAYOUTS
