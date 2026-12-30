"""Brightness, contrast and a ready-made curve for a photo's copies, as one curve for all three colors.

Doesn't use Django. `frontend/lib/tone.ts` draws the same curve in the browser, so what's seen while a slider moves is what the copies get.

Good to know:
- Change both together. `tests/tones.json` holds the numbers, and each side is tested against it. `VERSION` goes up when they change, so copies are made again.
- It goes on after the look, on the finished picture. So it can't bring back what a RAW still has in burnt-out light: that's for Lightroom.
- Black stays black and white stays white, except with `faded`, which is about that. Every curve only goes up, so tones never swap places.
- What a photo has is in `Media.tone`, and nothing when it's as it was. It's part of `looks.key`, so everything that knows a changed look knows this too.
"""
import cv2
import numpy as np
from PIL import Image

VERSION = 1
CURVES = ("", "soft", "strong", "faded", "shadows", "highlights")
MOST = 100


def bend(v, k):
    """An S that's steeper in the middle."""
    return (np.tanh(k * (v - .5)) / np.tanh(k / 2) + 1) / 2


def flatten(v, k):
    """The other way around: `bend` undone."""
    return .5 + np.arctanh((2 * v - 1) * np.tanh(k / 2)) / k


def brighter(v, amount):
    """Mostly the middle, and gently towards white, like more light would."""
    p = 2 ** (.9 * abs(amount))
    return 1 - (1 - v) ** p if amount > 0 else v ** p


def open_shadows(v):
    return v + .8 * v * (1 - v) ** 3


SHAPES = {"": lambda v: v, "soft": lambda v: bend(v, 1.6), "strong": lambda v: bend(v, 2.6), "faded": lambda v: .06 + .9 * bend(v, 1.2),
          "shadows": open_shadows, "highlights": lambda v: 1 - open_shadows(1 - v)}


def curve(tone):
    """What each of the 256 levels becomes, from 0 to 1."""
    v = brighter(np.arange(256) / 255, tone["brightness"] / MOST)
    c = tone["contrast"] / MOST
    v = bend(v, 3.5 * c) if c > 0 else flatten(v, -2.5 * c) if c < 0 else v
    return SHAPES[tone["curve"]](v)


def clean(sent):
    """What was sent as a tone, or None when it changes nothing. Raises ValueError for anything else."""
    if sent is None:
        return None
    if not isinstance(sent, dict) or set(sent) != {"brightness", "contrast", "curve"} or sent["curve"] not in CURVES:
        raise ValueError("Unknown adjustment")
    if any(type(sent[k]) is not int or abs(sent[k]) > MOST for k in ("brightness", "contrast")):
        raise ValueError("Brightness and contrast go from -100 to 100")
    return {k: sent[k] for k in ("brightness", "contrast", "curve")} if any(sent.values()) else None


def key(tone):
    return f"tone{VERSION}:{tone['brightness']}:{tone['contrast']}:{tone['curve']}" if tone else ""


def in_words(tone):
    return ", ".join(filter(None, (*(f"{k} {tone[k]:+}" for k in ("brightness", "contrast") if tone[k]), tone["curve"] and f"curve {tone['curve']}")))


def on_photo(im, tone):
    if not tone:
        return im
    levels = np.clip(curve(tone) * 255 + .5, 0, 255).astype(np.uint8)
    return Image.fromarray(cv2.LUT(np.asarray(im.convert("RGB")), levels))
