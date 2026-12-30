"""What a picture feels like, as numbers, and how to bring other pictures closer to it: light, color, glow and grain. `reference.py` knows which picture that is.

It does what a person would do in Lightroom with the reference next to it, and nothing that depends on where something is in the picture, so faces and bodies keep
their shape. All of it is worked out in OKLab, where equal steps look equally different, and in floats until the end.

Good to know:
- What's measured is measured on a small copy (`SMALL`), so a preview and a copy at full size come out the same. The same function makes both.
- How strong it is only mixes the result with the photo, as a browser does with `opacity`. Glow is laid over it as `mix-blend-mode: screen` and grain as `overlay`.
  So a page can change all three without asking the Mac, and `finished` does the same sums for a copy.
- It isn't matching histograms. That puts a beach's tones on a night and paints skies orange. Each part moves only so far (`tanh`), and less where a photo has little
  to go by.
- A reference full of wood and skin has warm subjects, and that's not its color balance. `tint` goes by what's nearly gray, for dark, middle and light parts of its own, and
  trusts that only as far as there's enough of it. What's an object's own color stays with that object.
- What's burnt out in a reference, or black, isn't counted as light. Or a white sky behind somebody would burn out the next photo.
- Skin keeps most of its own hue and strength (`SKIN`), all the more when somebody is in the photo. How light a face is moves by less than the rest.
- A reference without color makes photos without color. In between there's no step: what's nearly gray takes nearly all of the color out.
- Grain is one square of noise that's repeated, always as large in its frame, and starts at another spot for each photo. It's a little coarser than film would be at that size, because
  Instagram makes pictures 1080 wide and compresses them, and finer grain turns to mud there.
"""
import hashlib
from dataclasses import dataclass, field
from functools import lru_cache

import cv2
import numpy as np
from PIL import Image

from . import color
from .analysis import CONES, OKLAB

# Part of what every picture is made from. It goes up when the same reference on the same photo comes out differently.
VERSION = 1
SMALL = 256
STEPS = 1024
LEVELS = np.linspace(0, 1, STEPS, dtype=np.float32)
SHARES = (2, 10, 25, 50, 75, 90, 98)
# How far each of those can move.
REACH = np.float32((.07, .10, .115, .12, .11, .08, .05))
GENTLEST, STEEPEST = .5, 1.65
# Where color balance is looked at, from dark to light, and how far it can go.
ZONES = np.float32((.12, .27, .42, .57, .72, .86, .96))
CAST = .035
HUES = 12
# The hue of skin of every color, how wide that is, and how much of a change it's spared.
SKIN, WIDE = 52, 26
TO_CONES, FROM_CONES = CONES, np.linalg.inv(CONES).astype(np.float32)
TO_LAB, FROM_LAB = OKLAB, np.linalg.inv(OKLAB).astype(np.float32)
LINEAR = color.decode(np.arange(256) / 255, None).astype(np.float32)


def between(low, high, v):
    """0 up to `low`, 1 from `high`, and smooth from one to the other."""
    t = np.clip((v - low) / (high - low), 0, 1)
    return t * t * (3 - 2 * t)


def smooth(table, width, around=False):
    n = max(1, round(3 * width))
    k = np.exp(-.5 * (np.arange(-n, n + 1) / width) ** 2)
    return np.convolve(np.pad(table, n, "wrap" if around else "edge"), k / k.sum(), "valid")


# Between a screen's values and OKLab

def lab_of(rgb):
    """RGB as 8 bits, or as floats from 0 to 1, in OKLab."""
    if rgb.dtype == np.uint8:
        light = cv2.LUT(rgb, LINEAR)
    else:
        light = np.where(rgb <= .04045, rgb / 12.92, cv2.pow((np.maximum(rgb, 0) + .055) / 1.055, 2.4))
    return cv2.transform(cv2.pow(np.maximum(cv2.transform(light.astype(np.float32), TO_CONES), 0), 1 / 3), TO_LAB)


def rgb_of(lab):
    """OKLab as RGB from 0 to 1. A color a screen can't show gets less strength and keeps its hue, so nothing is cut off."""
    light = np.clip(lab[..., 0], 0, 1) ** 3
    cones = cv2.transform(lab, FROM_LAB)
    rgb = cv2.transform(cones * cones * cones, FROM_CONES)
    least, most = rgb.min(-1), rgb.max(-1)
    share = np.minimum(1, np.minimum(light / np.maximum(light - least, 1e-6), (1 - light) / np.maximum(most - light, 1e-6)))
    rgb = np.clip(light[..., None] + (rgb - light[..., None]) * share[..., None], 0, 1)
    return np.where(rgb <= .0031308, rgb * 12.92, 1.055 * cv2.pow(rgb, 1 / 2.4) - .055).astype(np.float32)


# Measuring

@dataclass
class Feel:
    """What a picture is like. `shares` are how light its parts are, `ends` its darkest and lightest, `cast` the color of what's nearly gray in each zone, with how much that says."""
    shares: np.ndarray
    ends: tuple
    cast: np.ndarray
    # How strong its colors are without that, and how colorful the most colorful tenth is.
    strength: float
    vivid: float
    # For each hue how much of the picture has it, how strong it is, how light, and where in it.
    hues: np.ndarray
    grain: float = 0
    glow: float = 0
    small: np.ndarray = field(default=None, repr=False)


def small_of(im):
    """All of a picture, small. The mean of the pixels that become one, so it hardly matters how large it was."""
    a = np.asarray(im.convert("RGB"))
    scale = SMALL / max(a.shape[:2])
    return cv2.resize(a, [max(1, round(side * scale)) for side in a.shape[1::-1]], interpolation=cv2.INTER_AREA) if scale < 1 else a


def at_shares(v, weights, shares):
    order = np.argsort(v)
    total = np.cumsum(weights[order])
    return v[order][np.minimum(np.searchsorted(total, np.float64(shares) / 100 * total[-1]), len(v) - 1)]


def zones(light):
    """How much each lightness belongs to each zone."""
    return np.exp(-.5 * ((light[:, None] - ZONES) / .085) ** 2)


def around_hue(hue):
    """The same for hues. They add up to 1."""
    near = np.maximum(0, 1 - np.abs((hue[:, None] - np.arange(HUES) * 360 / HUES + 180) % 360 - 180) / (360 / HUES))
    return near


def feel(im):
    """Measure a picture the way it looks."""
    small = small_of(im)
    lab = lab_of(small)
    h, w = small.shape[:2]
    y, x = np.mgrid[:h, :w]
    # What's in the middle says a little more about how it looks than its corners.
    middle = np.exp(-1.2 * (((x + .5) / w - .5) ** 2 + ((y + .5) / h - .5) ** 2) * 2).ravel()
    light, a, b = lab.reshape(-1, 3).T
    # Not what's burnt out or black, unless that's nearly all there is.
    seen = middle * (.02 + between(.005, .03, light) * (1 - between(.965, .995, light)))
    shares = at_shares(light, seen, SHARES)
    ends = tuple(float(v) for v in np.percentile(light, (.4, 99.7)))
    in_zone, chroma = zones(light), np.hypot(a, b)
    gray = np.exp(-(chroma / .045) ** 2)
    much, some = in_zone.T @ gray, in_zone.sum(0)
    found = np.stack([in_zone.T @ (gray * a), in_zone.T @ (gray * b)], 1) / np.maximum(much, 1e-3)[:, None]
    # Only as far as there's enough that's nearly gray, of the picture and of what's this light.
    sure = between(.002, .03, much / len(light)) * between(.05, .45, much / np.maximum(some, 1e-3))
    cast = found * sure[:, None]
    ta, tb = (np.interp(light, ZONES, c) for c in cast.T)
    a, b = a - ta, b - tb
    own, hue = np.hypot(a, b), np.degrees(np.arctan2(b, a)) % 360
    counted = middle * (1 - between(.93, .99, light)) * between(.04, .12, light)
    counted = counted if counted.sum() > .01 * len(light) else middle
    strength = float((own * counted).sum() / counted.sum())
    vivid = float(at_shares(own, counted, [95])[0])
    near = around_hue(hue) * (counted * between(.012, .035, own))[:, None]
    much = near.sum(0)
    turn = np.radians((hue[:, None] - np.arange(HUES) * 360 / HUES + 180) % 360 - 180)
    hues = np.stack([much / counted.sum(), *((near * v).sum(0) / np.maximum(much, 1e-3) for v in (own[:, None], light[:, None], np.degrees(turn)))], 1)
    return Feel(shares, ends, cast, strength, vivid, hues, small=small)


# Working out the change

@dataclass
class Change:
    """Tables by lightness (`tone`, `tint`) and by hue (`turn`, `more`, `lift`), and one strength for all colors."""
    tone: np.ndarray
    tint: np.ndarray
    turn: np.ndarray
    more: np.ndarray
    lift: np.ndarray
    strength: float
    gray: float
    spared: float


def far(v, reach):
    """Nearly all of a small step, and never more than this."""
    return reach * np.tanh(v / reach)


def tone_for(photo, wanted, faces):
    reach = REACH.copy()
    # A night stays a night: what's dark in it is dark on purpose, and full of noise.
    night = 1 - between(.22, .45, photo.shares[3])
    up = 1 - .75 * night
    move = far(wanted.shares - photo.shares, reach)
    move = np.where(move > 0, move * up, move)
    # Black is only lifted, and white only toned down, if the reference has neither.
    low = .85 * max(0, wanted.ends[0] - max(.09, photo.ends[0]))
    high = -.8 * max(0, min(.95, photo.ends[1]) - wanted.ends[1])
    at = np.concatenate([[0], np.maximum.accumulate(photo.shares) + np.arange(len(SHARES)) * 1e-4, [1.001]])
    table = np.interp(LEVELS, at, [min(low, .16), *move, max(high, -.12)])
    if faces is not None:
        # A face takes about half of it.
        there = float(np.interp(faces, LEVELS, table))
        allowed = far(there * .6, .055)
        table = table + (allowed - there) * np.exp(-.5 * ((LEVELS - faces) / .16) ** 2)
    curve = LEVELS + smooth(table, .045 * STEPS)
    steps = np.clip(np.diff(curve) * (STEPS - 1), GENTLEST, STEEPEST)
    new = np.concatenate([[0], np.cumsum(steps)]) / (STEPS - 1)
    # It passes through where the middle was meant to go, and whatever would leave the ends is pressed together and not cut.
    middle = int(np.clip(photo.shares[3], .1, .9) * (STEPS - 1))
    new += curve[middle] - new[middle]
    bottom, top = max(0, curve[0]), min(1, curve[-1])
    under, over = LEVELS[:middle + 1] / LEVELS[middle], (LEVELS[middle:] - LEVELS[middle]) / (1 - LEVELS[middle])
    new[:middle + 1] += (bottom - new[0]) * (1 - under) ** 2
    new[middle:] += (top - new[-1]) * over ** 2
    return np.maximum.accumulate(np.clip(new, 0, 1)).astype(np.float32)


def change(photo, wanted, faces=None, people=False):
    """How a photo gets closer to a reference. `faces` is how light the faces in it are, and `people` whether there are any."""
    tone = tone_for(photo, wanted, faces)
    # Without color itself, a reference takes it away. And a photo without any only gets a little of its tint.
    gray = 1 - float(between(.012, .03, wanted.vivid))
    plain = 1 - float(between(.008, .02, photo.vivid))
    became = np.interp(ZONES, LEVELS, tone)
    # The photo's own balance, where its tones are after the change.
    own = np.stack([np.interp(ZONES, became, c) for c in photo.cast.T], 1)
    move = wanted.cast - own * (1 - gray)
    size = np.hypot(*move.T)[:, None]
    move = move * far(size, CAST) / np.maximum(size, 1e-6) * (1 - .6 * plain)
    tint = np.stack([smooth(np.interp(LEVELS, [0, *ZONES, 1], [move[0, i] * .3, *move[:, i], move[-1, i] * .5]), .05 * STEPS) for i in (0, 1)], 1)
    strength = np.clip(((wanted.strength + .02) / (photo.strength + .02)) ** .7, .55, 1.35)
    # Hues that both have come closer to each other. By how much depends on how much of them there is.
    both = np.minimum(photo.hues[:, 0], wanted.hues[:, 0])
    sure = between(.01, .10, both)
    more = np.clip((wanted.hues[:, 1] + .02) / (photo.hues[:, 1] + .02) / strength, .72, 1.3) - 1
    lift = far((wanted.hues[:, 2] - np.interp(photo.hues[:, 2], LEVELS, tone)) * .5, .04)
    turn = far(wanted.hues[:, 3] - photo.hues[:, 3], 12)

    def by_hue(v):
        return smooth(np.interp(np.arange(360), np.arange(HUES + 1) * 360 / HUES, [*(v * sure), (v * sure)[0]]), 12, around=True).astype(np.float32)
    return Change(tone, tint.astype(np.float32), by_hue(turn), by_hue(more), by_hue(lift), float(strength), gray, .8 if people else .5)


def changed(rgb, how):
    """A picture with a change, as floats from 0 to 1. A strip at a time, because that stays in the processor's own memory."""
    out = np.empty(rgb.shape, np.float32)
    for i in range(0, len(rgb), 64):
        out[i:i + 64] = some(rgb[i:i + 64], how)
    return out


BY_HUE = np.arange(361) % 360
SKIN_HUE = np.exp(-.5 * (((BY_HUE - SKIN + 180) % 360 - 180) / WIDE) ** 2).astype(np.float32)


def some(rgb, how):
    lab = lab_of(rgb)
    light, a, b = cv2.split(lab)
    chroma, hue = cv2.cartToPolar(a, b, angleInDegrees=True)
    at, hue_at = np.clip(light * (STEPS - 1) + .5, 0, STEPS - 1).astype(np.int32), np.clip(hue, 0, 360).astype(np.int32)
    new = how.tone[at] + (light - LEVELS[at])
    colorful = between(.01, .05, chroma)
    skin = SKIN_HUE[hue_at] * between(.015, .045, chroma) * (1 - between(.14, .2, chroma)) * between(.2, .35, light) * how.spared
    free = 1 - skin
    more = how.strength * (1 + how.more[hue_at] * colorful * free)
    # Stronger colors gain less, and skin loses or gains less than anything else.
    more = np.where(more > 1, 1 + (more - 1) * np.exp(-(chroma / .16) ** 2), more)
    more = 1 + (more - 1) * (1 - .75 * skin)
    # What gets darker or lighter keeps how colorful it looks.
    more *= np.sqrt(np.clip((new + .05) / (light + .05), .6, 1.5)) * (1 - how.gray)
    a, b = cv2.polarToCart(chroma * more, hue + how.turn[hue_at] * colorful * free, angleInDegrees=True)
    tint = how.tint[at] * (1 - .45 * skin * (1 - how.gray))[..., None]
    return rgb_of(cv2.merge([np.clip(new + how.lift[hue_at] * colorful * free * (1 - how.gray), 0, 1), a + tint[..., 0], b + tint[..., 1]]))


# Glow

def light_of(small):
    """The light that bright parts of a picture spread around them, like a mist filter on the lens, for all of it and small. `small` is the picture as it's seen, from 0 to 1.

    Only light is added and nothing is blurred, so a face keeps every detail. It's wide and has no edge of its own, so no line goes around a roof."""
    h, w = small.shape[:2]
    side = max(h, w)
    bright = small * between(.7, .97, cv2.transform(small, np.float32([[.2126, .7152, .0722]])))[..., None]
    # A lamp glows. A white sky is no lamp: all of it together would only turn the rest gray.
    lamp = 1 / (1 + float(bright.mean()) / .06)
    spread = sum(share * cv2.GaussianBlur(bright, (0, 0), side * wide, borderType=cv2.BORDER_REPLICATE) for share, wide in ((.35, .012), (.35, .035), (.3, .09)))
    return np.clip(spread * 1.5 * (.35 + .65 * lamp), 0, .8)


def glow_of(small):
    """How much light bright parts of a picture spread already, from 0 to 1, by how gently it gets darker right next to them."""
    light = lab_of(small)[..., 0]
    bright = np.float32(light > max(.78, .93 * float(np.percentile(light, 99.5))))
    if not .0005 < bright.mean() < .6:
        return 0.
    far_off = cv2.distanceTransform(1 - bright.astype(np.uint8), cv2.DIST_L2, 5) / max(light.shape)
    near, away = light[(far_off > .012) & (far_off < .03)], light[(far_off > .08) & (far_off < .16)]
    if min(len(near), len(away)) < 40:
        return 0.
    near, away, top = (float(np.median(v)) for v in (near, away, light[bright > 0]))
    return (near - away) / max(top - away, .1)


# Grain

TILE = 512
# What the noise is worth at 100%, as the share of what's there in the middle tones.
MOST = .16


@lru_cache(1)
def noise():
    """A square of noise that fits itself on every side, as 8 bits around 128. The same on every Mac, because the page shows it as well."""
    a = np.frombuffer(hashlib.shake_256(b"grain").digest(TILE * TILE), np.uint8).reshape(TILE, TILE).astype(np.float32) - 127.5
    a = np.pad(a, 32, "wrap")
    # As coarse as what's left at the size Instagram shows, and without anything larger, which would show when it repeats.
    a = (cv2.GaussianBlur(a, (0, 0), .95) - cv2.GaussianBlur(a, (0, 0), 3.2))[32:-32, 32:-32]
    return np.clip(a / a.std() * MOST * 255 + 128, 0, 255).round().astype(np.uint8)


def start_of(name):
    """Where the noise starts for a photo, as shares of the square, so two photos next to each other don't have the same."""
    a, b = hashlib.sha256(f"grain {name}".encode()).digest()[:2]
    return a / 256, b / 256


def grain_over(v, amount, start, scale):
    """Grain on a picture from 0 to 1, as `overlay` mixes it: most in the middle, and none in black or white. `scale` is how large it is in this picture, from what it is at full size."""
    h, w = v.shape[:2]
    tile = noise().astype(np.float32) / 127.5 - 128 / 127.5
    x, y = start[0] * TILE, start[1] * TILE
    if scale == 1:
        x, y = round(x), round(y)
        there = tile[np.ix_((np.arange(h) + y) % TILE, (np.arange(w) + x) % TILE)]
    else:
        # Enough of it to cut the part from that's made smaller.
        rows, cols = int(h / scale) + 4, int(w / scale) + 4
        large = tile[np.ix_((np.arange(rows) + round(y)) % TILE, (np.arange(cols) + round(x)) % TILE)]
        there = cv2.warpAffine(cv2.GaussianBlur(large, (0, 0), max(.01, .45 * (1 / scale - 1))) if scale < .95 else large, np.float32([[1 / scale, 0, .5 / scale - .5], [0, 1 / scale, .5 / scale - .5]]), (w, h), flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP, borderMode=cv2.BORDER_REPLICATE)
    return v + amount * np.minimum(v, 1 - v) * there[..., None]


def grain_of(im):
    """How much grain or noise a picture has already, on the scale of `grain_over`. In its flattest parts, because anywhere else it can't be told from detail."""
    a = np.asarray(im.convert("L"))
    if max(a.shape) < 700:
        # Too small to still have any.
        return 0.
    scale = GRAIN_AT / max(a.shape)
    if scale < 1:
        a = cv2.resize(a, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    v = a.astype(np.float32) / 255
    fine = v - cv2.GaussianBlur(v, (0, 0), 2)
    n = 16
    rows, cols = v.shape[0] // n, v.shape[1] // n

    def blocks(x):
        return x[:rows * n, :cols * n].reshape(rows, n, cols, n).swapaxes(1, 2).reshape(rows * cols, -1)
    middle, room = blocks(v).mean(1), None
    room = np.minimum(middle, 1 - middle)
    # Black and white have none to go by.
    usable = room > .12
    if usable.sum() < 24:
        return 0.
    flat = np.sort(blocks(fine)[usable].std(1) / room[usable])
    return float(flat[:max(8, len(flat) // 8)].mean() / WORTH)


# The size a picture is looked at for grain, and what `grain_over` comes to there at 100%.
GRAIN_AT, WORTH = 2048, .24
