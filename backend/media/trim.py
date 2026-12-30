"""Cropping and straightening a photo's previews and copies. Doesn't use Django. `frontend/lib/trim.ts` has the same numbers for the page.

Good to know:
- A trim is {"angle": degrees to the right, "box": [left, top, width, height]}. The photo turns around its middle and keeps its size, and the box is a part of that,
  in shares of the photo the way it stands now. So a quarter turn turns the box like any other (`analysis.turn_box`), and the angle stays.
- No corner of the box may be outside the turned photo, or the copy would have empty corners. `fitted` makes a box smaller around its middle until that's true, and does so
  for whatever a page sends.
- `Media.faces` and `Media.focus` are always about the whole photo, because they come from it and a trim can change. `inside` says where they are in what's left.
- Only previews, `Album` and `Share` are trimmed. What looks for faces, people or a place for a mask gets the whole photo (`analysis.whole_view`).
"""
import math

import cv2
import numpy as np
from PIL import Image

VERSION = 1
STEEPEST = 20
LEAST = .1


def clean(sent, size):
    """What was sent for a photo of this size, or None when all of it stays. Raises ValueError for anything that isn't a trim."""
    if sent is None:
        return None
    if not isinstance(sent, dict) or set(sent) != {"angle", "box"} or not isinstance(sent["box"], list) or len(sent["box"]) != 4:
        raise ValueError("Unknown crop")
    angle, box = sent["angle"], sent["box"]
    if any(type(v) not in (int, float) or not math.isfinite(v) for v in (angle, *box)) or abs(angle) > STEEPEST:
        raise ValueError("Unknown crop")
    left, top, width, height = box
    if min(left, top) < -.001 or left + width > 1.001 or top + height > 1.001 or min(width, height) < LEAST - .001:
        raise ValueError("Unknown crop")
    angle, box = round(float(angle), 1) + 0., fitted(box, angle, size)
    if not angle and min(box[2:]) > .999:
        return None
    return {"angle": angle, "box": box}


def fitted(box, angle, size):
    """The same box, smaller around its middle if a corner would be outside the photo turned this far."""
    w, h = size
    left, top, width, height = box
    turn = math.radians(angle)
    # From the middle of the photo, in pixels, and turned back to where that is on the photo itself.
    x, y = (left + width / 2 - .5) * w, (top + height / 2 - .5) * h
    cx, cy = x * math.cos(turn) + y * math.sin(turn), y * math.cos(turn) - x * math.sin(turn)
    a, b = abs(width * w / 2 * math.cos(turn)) + abs(height * h / 2 * math.sin(turn)), abs(width * w / 2 * math.sin(turn)) + abs(height * h / 2 * math.cos(turn))
    share = min(1, (w / 2 - abs(cx)) / a, (h / 2 - abs(cy)) / b)
    if share <= .02:
        # Its middle is outside. That only comes from something other than the page.
        return fitted([.5 - width / 2, .5 - height / 2, width, height], angle, size)
    width, height, mx, my = width * share, height * share, left + width / 2, top + height / 2
    return [round(v, 5) + 0. for v in (mx - width / 2, my - height / 2, width, height)]


def size_of(size, trim):
    """How large what's left of a photo is."""
    return tuple(max(1, round(side * share)) for side, share in zip(size, trim["box"][2:])) if trim else tuple(size)


def on_photo(im, trim):
    """What's left of a photo, or of a smaller picture of all of it."""
    if not trim:
        return im
    w, h = im.size
    left, top, width, height = trim["box"]
    out = size_of(im.size, trim)
    if not trim["angle"]:
        x, y = min(round(left * w), w - out[0]), min(round(top * h), h - out[1])
        return im.crop((x, y, x + out[0], y + out[1]))
    turn = math.radians(trim["angle"])
    c, s = math.cos(turn), math.sin(turn)
    # Where each pixel of the copy comes from. Half a pixel, because a pixel's place is its middle.
    x, y = left * w + .5 - w / 2, top * h + .5 - h / 2
    back = np.float64([[c, s, c * x + s * y + w / 2 - .5], [-s, c, c * y - s * x + h / 2 - .5]])
    a = cv2.warpAffine(np.asarray(im.convert("RGB")), back, out, flags=cv2.INTER_CUBIC | cv2.WARP_INVERSE_MAP, borderMode=cv2.BORDER_REPLICATE)
    return Image.fromarray(a)


def inside(box, trim, size):
    """Where a box of the whole photo is in what's left of it, or None when its middle was cut off."""
    if not trim:
        return box
    w, h = size
    turn = math.radians(trim["angle"])
    c, s = math.cos(turn), math.sin(turn)
    x, y = (box[0] + box[2] / 2 - .5) * w, (box[1] + box[3] / 2 - .5) * h
    # A little larger than it was if it's turned, so all of it is still in there.
    bw, bh = box[2] * w * abs(c) + box[3] * h * abs(s), box[2] * w * abs(s) + box[3] * h * abs(c)
    left, top, width, height = trim["box"]
    mx, my = ((c * x - s * y) / w + .5 - left) / width, ((s * x + c * y) / h + .5 - top) / height
    if not (0 <= mx <= 1 and 0 <= my <= 1):
        return None
    bw, bh = bw / w / width, bh / h / height
    x0, y0, x1, y1 = max(0, mx - bw / 2), max(0, my - bh / 2), min(1, mx + bw / 2), min(1, my + bh / 2)
    return [round(v, 4) for v in (x0, y0, x1 - x0, y1 - y0)]


def key(trim):
    return f"trim{VERSION}:{trim['angle']}:{':'.join(str(v) for v in trim['box'])}" if trim else ""
