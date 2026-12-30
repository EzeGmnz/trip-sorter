"""What a picture feels like, as numbers, and how to bring other pictures closer to it: light, color, glow and grain. `reference.py` knows which picture that is.

It does what a person would do in Lightroom with the reference next to it. Only light and color change and nothing moves, so faces and bodies keep
their shape. All of it is worked out in OKLab, where equal steps look equally different, and in floats until the end.

Good to know:
- What's measured is measured on a small copy (`SMALL`), so a preview and a copy at full size come out the same. The same function makes both.
- How strong it is mixes the result with the photo. Glow and grain go on after that, so they're as strong as their own controls say. A page only shows what this made:
  a browser's own sums, done on a picture of 8 bits, come out a little different from the copy.
- It isn't matching histograms. That puts a beach's tones on a night and paints skies orange. Each part moves only so far (`tanh`), and less where a photo has little
  to go by.
- `tint` goes by two things. What's nearly gray is the color balance, for dark, middle and light parts of its own, trusted only as far as there's enough of it. And the mean of
  all colors (`mood`) is what makes a picture of wood and skin feel warm, although its white is white. Without that a sea and a dune got the reference's light but none of its
  feel, and still looked like two trips. It stops before white, spares skin and has a limit, or skies would turn orange.
- Photoshop's own Match Color was tried on the same photos. It moves the whole picture by its mean and spread, so skies turned yellow, a sunset purple and sand pink.
- A video has no maps (`feel_of_clip`, `table`): it's measured on several frames at once and gets one table of colors. On 55 photos that came out .2 to 1 apart from what the photo got, where the
  match itself moves colors by about 10. What's missing is only what skies need of their own, and with a face in it everything like skin is spared, sand too.
- What's burnt out in a reference, or black, isn't counted as light. Or a white sky behind somebody would burn out the next photo.
- Skin keeps most of its own hue and strength (`SKIN`) where a face says somebody is. Sand, wood and brick have the same color, so elsewhere that's less, and less again when a
  photo is full of it. Or dunes stay pink next to a reference that's all gold. How light a face is moves by less than the rest.
- Strong colors are something's own (`OWN_HUE`): a red sari turned orange next to a reference full of wood, and beige next to a muted one. A deep blue isn't spared, because it's nearly
  always sky or sea, and those have to belong to the set.
- A reference in red or purple light says little about other light (`light_like`). At full strength it painted snow, clouds and skin pink. What it gives is its contrast, its deep colors and some warmth.
- A sky takes the color of the reference's sky (`sky_of`), because that's what stands out first between two photos in a feed. It's the only thing that goes by where something is.
  It keeps its own contrast. Its edges go by color: whatever isn't like the sky around it isn't touched, so there's no halo around a branch or a hat. Sunsets and nights stay as they are, also the blue part
  of a sunset: changed alone, it looks like a cloud.
- Colors move to the nearest ones in the reference (`KIND`), not to the ones in the same slice of the color wheel. With slices, sand at 44 degrees never met gold at 46.
- A reference without color makes photos without color, and as brown or blue as it is when it's toned. In between there's no step. Little color isn't none: a gray station with a blue wall has a look,
  and only counts as black and white if things as light as each other have the same color (`colors_in`).
- Grain is one square of noise that's repeated, always as large in its frame, and starts at another spot for each photo. It's as fine as a real scan of 35 mm film is at that size:
  a little coarser looked like dirt next to it, and finer turns to mud when Instagram compresses it.
"""
import hashlib
import math
from dataclasses import dataclass, field
from functools import lru_cache

import cv2
import numpy as np
from PIL import Image

from . import color, cube, platforms
from .analysis import CONES, OKLAB

# Part of what every picture is made from. It goes up when the same reference on the same photo comes out differently.
VERSION = 3
SMALL = 256
STEPS = 1024
# Goes up when only videos come out differently, so photos aren't made again. And how many points a side their table has: on average it's off by less than a tenth of a level.
CLIPS, POINTS = 1, 65
LEVELS = np.linspace(0, 1, STEPS, dtype=np.float32)
SHARES = (2, 10, 25, 50, 75, 90, 98)
# How far each of those can move.
REACH = np.float32((.13, .20, .24, .25, .23, .16, .085))
GENTLEST, STEEPEST = .5, 1.65
# Where color balance is looked at, from dark to light, and how far it can go.
ZONES = np.float32((.06, .2, .35, .5, .66, .82, .95))
CAST = .05
# How much of the difference between the means of all colors is taken over, and how far that goes. A picture that's all wood and skin has a warm mean, which is what makes it feel
# that way, but a photo of the sea can only follow so far.
MOOD, FURTHEST = .8, .055
# How much calmer a color gets that a photo has a lot of and the reference has none of, or it would stand out in a feed.
CALMER = .38
# Warm light on a blue sky would make it mauve. On film it leans to teal, so blue is turned that way, by this many degrees at most.
BLUE, TEAL = 255, -24
HUES = 36
AROUND = np.arange(HUES) * 360 / HUES
# Colors that are this near to each other, in degrees, count as the same kind of color, and how far one can be turned to another.
KIND, TURN = 20, 9
# How far a sky can get closer to another one, in light and in color.
SKY_LIGHT, SKY_COLOR = .13, .055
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

def decode(v):
    """What a screen's values from 0 to 1 are as amounts of light."""
    return np.where(v <= .04045, v / 12.92, cv2.pow((np.maximum(v, 0) + .055) / 1.055, 2.4).reshape(v.shape)).astype(np.float32)


def encode(light):
    return np.where(light <= .0031308, light * 12.92, 1.055 * cv2.pow(np.maximum(light, 0), 1 / 2.4).reshape(light.shape) - .055).astype(np.float32)


def lab_of(rgb):
    """RGB as 8 bits, or as floats from 0 to 1, in OKLab, but with the value that a gray as light as this has on a screen for its lightness.

    OKLab's own is so steep near black that shadows made brighter would come apart in bands."""
    light = cv2.LUT(rgb, LINEAR) if rgb.dtype == np.uint8 else decode(rgb)
    level, a, b = cv2.split(cv2.transform(cv2.pow(np.maximum(cv2.transform(light, TO_CONES), 0), 1 / 3), TO_LAB))
    return cv2.merge([encode(level ** 3), a, b])


def rgb_of(lab):
    """OKLab as RGB from 0 to 1. A color a screen can't show gets less strength and keeps its hue, so nothing is cut off."""
    level, a, b = cv2.split(lab)
    light = decode(np.clip(level, 0, 1))
    cones = cv2.transform(cv2.merge([cv2.pow(light, 1 / 3).reshape(light.shape), a, b]), FROM_LAB)
    planes = cv2.split(cv2.transform(cones * cones * cones, FROM_CONES))
    least, most = np.minimum(np.minimum(*planes[:2]), planes[2]), np.maximum(np.maximum(*planes[:2]), planes[2])
    share = np.minimum(1, np.minimum(light / np.maximum(light - least, 1e-6), (1 - light) / np.maximum(most - light, 1e-6)))
    return encode(cv2.merge([np.clip(light + (c - light) * share, 0, 1) for c in planes]))


# Measuring

@dataclass
class Feel:
    """What a picture is like. `shares` are how light its parts are, `ends` its darkest and lightest, `cast` the color of what's nearly gray in each zone, with how much that says."""
    shares: np.ndarray
    ends: tuple
    cast: np.ndarray
    # The mean of all of its colors, with everything in it.
    mood: np.ndarray
    # How strong its colors are without that, and how colorful the most colorful tenth is.
    strength: float
    vivid: float
    # For each hue how much of the picture has it, how strong it is, how light, and where in it.
    hues: np.ndarray
    grain: float
    glow: float
    # How light the faces in it are, or nothing without any.
    faces: float
    # All of it, small, to work out where light spreads.
    small: np.ndarray | None = field(default=None, repr=False)
    # Its sky, if there's one: how sure that is and its color at each spot of `small`, and all of it as one color.
    sky: np.ndarray | None = field(default=None, repr=False)
    sky_color: np.ndarray | None = None
    # Where people are, from 0 to 1, or nothing without any, and how much of the picture has the color of skin.
    people: np.ndarray | None = field(default=None, repr=False)
    like_skin: float = 0
    # How much of it is black, like the background of a studio or a night.
    black: float = 0
    # The mean color at each lightness, for a picture that's toned in one.
    toned: np.ndarray | None = field(default=None, repr=False)
    # How much colors differ where it's as light. Next to nothing means black and white, also when all of it is toned brown or blue.
    colorful: float = 1
    # A video, measured on several of its frames. Where its sky and its people are changes all the time, so it says nothing about that.
    clip: bool = False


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


def turned(hue, other):
    """How far one hue is from another, from -180 to 180. Both can be up to half a turn outside of 0 to 360. The same as with `% 360`, which is several times as slow."""
    far = hue - other + 180
    return np.where(far < 0, far + 360, np.where(far >= 360, far - 360, far)) - 180


def around_hue(turn):
    """The same for hues, by how far each is from those of `AROUND`. They add up to 1."""
    return np.maximum(0, 1 - np.abs(turn) / (360 / HUES))


def face_light(lab, faces):
    """How light the middle of the faces is, as the larger ones have it. Hair and what's behind them doesn't count."""
    h, w = lab.shape[:2]
    found = [lab[int((y + .25 * tall) * h):int((y + .8 * tall) * h) + 1, int((x + .25 * wide) * w):int((x + .75 * wide) * w) + 1, 0].ravel() for x, y, wide, tall in faces]
    return float(np.median(np.concatenate(found))) if found else None


def colors_in(lab):
    light, *colors = lab.reshape(-1, 3).T
    level = np.clip(light * 48, 0, 47).astype(int)
    much = np.maximum(np.bincount(level, minlength=48), 1)
    own = [c - (np.bincount(level, c, 48) / much)[level] for c in colors]
    return float(np.percentile(np.hypot(*own), 98))


def skin_of(chroma, hue):
    """How much a color is like skin. Sand, wood and brick are too."""
    return np.exp(-.5 * (turned(hue, SKIN) / WIDE) ** 2) * between(.015, .045, chroma) * (1 - between(.14, .2, chroma))


def people_of(lab, faces):
    """Where somebody's face, arms and body can be, going by how large each face is, with soft edges."""
    if not len(faces):
        return None
    h, w = lab.shape[:2]
    out = np.zeros((h, w), np.float32)
    for x, y, wide, tall in faces:
        left, right, top, bottom = ((x - 1.6 * wide) * w, (x + 2.6 * wide) * w, (y - .4 * tall) * h, (y + 6 * tall) * h)
        cv2.rectangle(out, (round(left), round(top)), (round(right), round(bottom)), 1, -1)
    return cv2.GaussianBlur(out, (0, 0), max(h, w) * .025)


def sky_of(lab, faces=()):
    """Where a small picture has sky, and its color. Only a sky by day that's blue, gray or pale: a sunset or a night is what a photo is about.

    It goes by what a sky is like: smooth, cool or gray, not dark, and there at the top edge. A plain gray wall can be like that too, which is why skies only move so far."""
    h, w = lab.shape[:2]
    light, a, b = cv2.split(lab.astype(np.float32))
    chroma, hue = np.hypot(a, b), np.degrees(np.arctan2(b, a)) % 360
    mean = cv2.blur(light, (5, 5))
    rough = np.sqrt(np.maximum(cv2.blur(light * light, (5, 5)) - mean * mean, 0))
    cool = (chroma < .03) | ((hue > 165) & (hue < 315))
    could = (cool & (rough < .014) & (light > .33)).astype(np.uint8)
    n, parts, stats, _ = cv2.connectedComponentsWithStats(could, connectivity=4)
    # What goes over somebody's face is a wall, or the face itself.
    over = set()
    for x, y, wide, tall in faces:
        there = parts[int((y + .2 * tall) * h):int((y + .8 * tall) * h) + 1, int((x + .2 * wide) * w):int((x + .8 * wide) * w) + 1]
        over |= {int(i) for i in np.flatnonzero(np.bincount(there.ravel(), minlength=n) > .1 * there.size)}
    if n < 2:
        return None, None
    means = np.stack([np.bincount(parts.ravel(), c.ravel(), n) / np.maximum(stats[:, cv2.CC_STAT_AREA], 1) for c in (light, a, b)], 1)
    top = [i for i in range(1, n) if i not in over and stats[i, cv2.CC_STAT_TOP] <= max(3, .04 * h) and stats[i, cv2.CC_STAT_AREA] > .004 * h * w]
    # A wall goes down to the ground.
    top = [i for i in top if stats[i, cv2.CC_STAT_TOP] + stats[i, cv2.CC_STAT_HEIGHT] < .97 * h]
    if not top:
        return None, None
    main = max(top, key=lambda i: stats[i, cv2.CC_STAT_AREA])
    low = max(stats[i, cv2.CC_STAT_TOP] + stats[i, cv2.CC_STAT_HEIGHT] for i in top)
    # What branches cut off belongs to it as well, if it looks the same.
    same = [i for i in range(1, n) if i not in over and np.linalg.norm((means[i] - means[main]) * (.5, 1, 1)) < .05 and (i in top or stats[i, cv2.CC_STAT_TOP] + stats[i, cv2.CC_STAT_HEIGHT] < low)]
    found = np.isin(parts, same).astype(np.float32)
    share = float(found.mean())
    if share < .05 or found[:max(4, h // 20)].mean() < .2:
        return None, None
    # The color it has around each spot, also a little outside of it, so its edge can be told by color and not by where it is.
    wide = max(h, w) * .03
    much = cv2.GaussianBlur(found, (0, 0), wide)
    local = np.stack([cv2.GaussianBlur(c * found, (0, 0), wide) / np.maximum(much, 1e-4) for c in (light, a, b)], 2)
    color = np.array([(c * found).sum() for c in (light, a, b)]) / found.sum()
    # Where it turns into the colors of a sunset without an edge, it isn't a sky by day. Its blue part alone would stand out like a cloud.
    n, parts = cv2.connectedComponents(((rough < .014) & (light > .33)).astype(np.uint8), connectivity=4)
    joined = np.bincount(parts.ravel(), found.ravel(), n) > .02 * found.sum()
    joined[0] = False
    warm = joined[parts] & (chroma > .03) & ~cool
    sure = between(.05, .3, much) * between(.05, .12, share) * (1 - between(.08, .35, float(warm.sum()) / float(found.sum())))
    return np.dstack([sure, np.where(much[..., None] > 1e-3, local, color)]).astype(np.float32), color


def feel(im, faces=()):
    """Measure a picture the way it looks. `faces` are boxes in shares of it. For grain it has to be large (`GRAIN_AT`)."""
    small = small_of(im)
    lab = lab_of(small)
    found = measure(lab, middle_of(small), face_light(lab, faces))
    found.grain, found.glow, found.small, found.people = grain_of(im), glow_of(small), small, people_of(lab, faces)
    found.sky, found.sky_color = sky_of(lab, faces)
    return found


def feel_of_clip(frames, faces=(), of=0):
    """Measure a video by some of its frames, all of them together, so it gets one change from start to end. `faces` are where they are in one of them, `of`."""
    small = [small_of(im) for im in frames]
    found = measure(np.concatenate([lab_of(a) for a in small]), np.concatenate([middle_of(a) for a in small]), face_light(lab_of(small[of]), faces))
    found.clip = True
    return found


def middle_of(small):
    """What's in the middle says a little more about how a picture looks than its corners."""
    h, w = small.shape[:2]
    y, x = np.mgrid[:h, :w]
    return np.exp(-1.2 * (((x + .5) / w - .5) ** 2 + ((y + .5) / h - .5) ** 2) * 2).ravel()


def measure(lab, middle, faces):
    light, a, b = lab.reshape(-1, 3).T
    # Not what's burnt out or black, unless that's nearly all there is.
    seen = middle * (.02 + between(.003, .02, light) * (1 - between(.955, .99, light)))
    shares = at_shares(light, seen, SHARES)
    ends = tuple(float(v) for v in np.percentile(light, (.4, 99.7)))
    in_zone, chroma = zones(light), np.hypot(a, b)
    gray = np.exp(-(chroma / .04) ** 2)
    much, some = in_zone.T @ gray, in_zone.sum(0)
    found = np.stack([in_zone.T @ (gray * a), in_zone.T @ (gray * b)], 1) / np.maximum(much, 1e-3)[:, None]
    # Only as far as there's enough that's nearly gray, of the picture and of what's this light.
    sure = between(.002, .02, much / len(light)) * between(.06, .45, much / np.maximum(some, 1e-3))
    cast = found * sure[:, None]
    # A little towards gray, so a lightness that's hardly there says nothing.
    toned = np.stack([in_zone.T @ a, in_zone.T @ b], 1) / (some + .002 * len(light))[:, None]
    ta, tb = (np.interp(light, ZONES, c) for c in cast.T)
    told = middle * between(.02, .15, light) * (1 - between(.93, .985, light))
    told = told if told.sum() > .01 * len(light) else middle
    mood = np.array([(told * v).sum() / told.sum() for v in (a, b)])
    hues_of = np.degrees(np.arctan2(b, a)) % 360
    a, b = a - ta, b - tb
    own, hue = np.hypot(a, b), np.degrees(np.arctan2(b, a)) % 360
    counted = middle * (1 - between(.92, .98, light)) * between(.02, .1, light)
    counted = counted if counted.sum() > .01 * len(light) else middle
    strength = float((own * counted).sum() / counted.sum())
    vivid = float(at_shares(own, counted, [95])[0])
    turn = turned(hue[:, None], AROUND)
    near = around_hue(turn) * (counted * between(.012, .035, own))[:, None]
    much = near.sum(0)
    hues = np.stack([much / counted.sum(), *((near * v).sum(0) / np.maximum(much, 1e-3) for v in (own[:, None], light[:, None], turn))], 1)
    return Feel(shares, ends, cast, mood, strength, vivid, hues, 0, 0, faces, like_skin=float((skin_of(chroma, hues_of) * middle).sum() / middle.sum()), black=float((light < .06).mean()), toned=toned, colorful=colors_in(lab))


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
    # The same for what's like skin where nobody is.
    elsewhere: float
    # What's added to a sky, and how light that was.
    sky: np.ndarray | None = None
    calm: float = 0
    # How much strong colors are spared. Not at all by a picture without any color.
    own: float = 1


def far(v, reach):
    """Nearly all of a small step, and never more than this."""
    return reach * np.tanh(v / reach)


def tone_for(photo, wanted, faces):
    reach = REACH.copy()
    # A night stays a night: what's dark in it is dark on purpose, and full of noise.
    night = 1 - between(.14, .36, photo.shares[3])
    # Something lit in front of black is as light as it was meant to be, even if that's little.
    up = (1 - .75 * night) * (1 - .6 * float(between(.12, .45, photo.black)))
    move = far(wanted.shares - photo.shares, reach)
    move = np.where(move > 0, move * up, move * .85)
    # Black is only lifted, and white only toned down, if the reference has neither.
    low = .85 * max(0, wanted.ends[0] - max(.05, photo.ends[0]))
    high = -.8 * max(0, min(.95, photo.ends[1]) - wanted.ends[1])
    at = np.concatenate([[0], np.maximum.accumulate(photo.shares) + np.arange(len(SHARES)) * 1e-4, [1.001]])
    table = np.interp(LEVELS, at, [min(low, .16), *move, max(high, -.12)])
    if faces is not None:
        # A face takes about half of it.
        there = float(np.interp(faces, LEVELS, table))
        allowed = far(there * .7, .085)
        table = table + (allowed - there) * np.exp(-.5 * ((LEVELS - faces) / .16) ** 2)
    curve = LEVELS + smooth(table, .045 * STEPS)
    steps = np.clip(np.diff(curve) * (STEPS - 1), GENTLEST, STEEPEST)
    new = np.concatenate([[0], np.cumsum(steps)]) / (STEPS - 1)
    # It passes through where the middle was meant to go, and whatever would leave the ends is pressed together and not cut.
    middle = int(np.clip(photo.shares[3], .08, .9) * (STEPS - 1))
    new += curve[middle] - new[middle]
    bottom, top = max(0, curve[0]), min(1, curve[-1])
    under, over = LEVELS[:middle + 1] / LEVELS[middle], (LEVELS[middle:] - LEVELS[middle]) / (1 - LEVELS[middle])
    new[:middle + 1] += (bottom - new[0]) * (1 - under) ** 2
    new[middle:] += (top - new[-1]) * over ** 2
    # Black only gets as light as the reference's own. What the rest does would carry it along, and a black background would turn gray.
    toe = between(0, .19, LEVELS)
    new = toe * new + (1 - toe) * np.minimum(new, LEVELS + min(low, .16))
    return np.maximum.accumulate(np.clip(new, 0, 1)).astype(np.float32)


def light_like(a, b):
    """How much a tint is like light that things are seen in, from 0 to 1, and the tint as such light would be.

    Lamps and the sun are yellow to orange, and shade is blue. Red, pink and purple all over are what somebody took a picture of, or a stage: on a sky, snow and people they look like a
    mistake. What's near warm light turns into it, and the rest gets less."""
    hue, size = math.degrees(math.atan2(b, a)), math.hypot(a, b)
    warm = math.exp(-.5 * (float(turned(hue, 66)) / 30) ** 2)
    cold = .8 * math.exp(-.5 * (float(turned(hue, 245)) / 45) ** 2)
    red = math.exp(-.5 * (float(turned(hue, 15)) / 28) ** 2)
    hue = math.radians(hue + .55 * red * float(turned(58, hue)))
    return .36 + .64 * max(warm, cold), size * math.cos(hue), size * math.sin(hue)


def change(photo, wanted):
    """How a photo gets closer to a reference."""
    tone = tone_for(photo, wanted, photo.faces)
    # Without color itself, a reference takes it away. And a photo without any only gets a little of its tint.
    # A picture that's all wood has one color as well, but a strong one.
    gray, plain = (1 - max(float(between(low, 2 * low, x.colorful)), float(between(*strong, x.vivid))) for low, strong, x in ((.008, (.06, .085), wanted), (.0065, (.022, .04), photo)))
    became = np.interp(ZONES, LEVELS, tone)
    # The photo's own balance, where its tones are after the change.
    own = np.stack([np.interp(ZONES, became, c) for c in photo.cast.T], 1)
    # Only so much of it is taken out. More than that is rarely the light: it's a red dune or a yellow wall.
    size = np.hypot(*own.T)[:, None]
    own = own * far(size, .02) / np.maximum(size, 1e-6)
    # What's nearly gray in a red picture is still pink.
    like = [light_like(*c) for c in wanted.cast]
    move = np.array([[a * share, b * share] for share, a, b in like]) - own * (1 - gray)
    size = np.hypot(*move.T)[:, None]
    move = move * far(size, CAST) / np.maximum(size, 1e-6) * (1 - .6 * plain)
    # Most in the middle. White stays clean, and a night only gets a little.
    share, *shift = light_like(*((wanted.mood - photo.mood * (1 - gray)) * MOOD))
    shift = np.array(shift)
    size = max(float(np.hypot(*shift)), 1e-6)
    furthest = FURTHEST * share
    # A photo that's further that way already, like a sunset, isn't pulled back as much.
    back = .35 if np.hypot(*photo.mood) > np.hypot(*wanted.mood) else 1
    move = move + shift * back * far(size, furthest) / size * (between(0, .45, became) * (1 - between(.75, .96, became)) * between(.14, .36, photo.shares[3]) * (1 - .6 * plain))[:, None]
    # A sepia is as brown as it is, and there's no own color left to spare.
    move = move * (1 - gray) + wanted.toned * gray
    tint = np.stack([smooth(np.interp(LEVELS, [0, *ZONES, 1], [move[0, i] * .3, *move[:, i], move[-1, i] * .5]), .05 * STEPS) for i in (0, 1)], 1)
    # By how colorful all of it is and how colorful the strongest colors are. One of them alone mostly says what somebody took a picture of.
    strength = np.clip(((wanted.strength + .03) / (photo.strength + .03)) ** .4 * ((wanted.vivid + .05) / (photo.vivid + .05)) ** .5, .55, 1.4)
    # Colors come closer to the ones of the same kind in the reference, by the means around each hue, so an orange that's between two others has no step.
    kind = np.exp(-.5 * (turned(AROUND[:, None], AROUND) / KIND) ** 2)

    def by_kind(hues):
        much = kind @ hues[:, 0]
        at = turned(AROUND + hues[:, 3], AROUND[:, None])
        return much, *((kind * hues[:, 0] * v).sum(1) / np.maximum(much, 1e-4) for v in (at, hues[:, 1], hues[:, 2]))
    mine, his = by_kind(photo.hues), by_kind(wanted.hues)
    sure = between(.01, .10, np.minimum(mine[0], his[0]))
    more = np.clip((his[2] + .02) / (mine[2] + .02) / strength, .72, 1.35) - 1
    alone = (1 - between(.004, .05, his[0])) * between(.01, .08, mine[0]) * (1 - gray)
    warmer = float(between(.004, .03, shift[1] * back))
    toward = TEAL * warmer * np.exp(-.5 * (turned(AROUND, BLUE) / 32) ** 2) * (1 - gray)
    lift = far((his[3] - np.interp(mine[3], LEVELS, tone)) * .5, .04)
    lift = np.where(lift > 0, lift * float(between(.1, .4, photo.shares[3])), lift)
    turn = far(his[1] - mine[1], TURN)

    def by_hue(v):
        found = smooth(np.interp(np.arange(360), np.arange(HUES + 1) * 360 / HUES, [*v, v[0]]), 8, around=True).astype(np.float32)
        # OpenCV sometimes calls the last one 360 instead of 0.
        return np.append(found, found[0])
    how = Change(tone, tint.astype(np.float32), by_hue(turn * sure + toward * (1 - sure)), by_hue(more * sure - CALMER * alone), by_hue(lift * sure), float(strength), gray, .8, .5 * (1 - .4 * float(between(.1, .35, photo.like_skin))), own=1 - gray)
    if photo.clip:
        # A table of colors can't know where somebody is. So with a face in it everything like skin is spared, and else a little more than in a photo, because someone can walk in.
        how.elsewhere = how.spared if photo.faces is not None else .6
    if photo.sky is not None:
        how.sky, how.calm = np.zeros(3, np.float32), float(photo.sky_color[0])
    if photo.sky is not None and wanted.sky is not None:
        now = lab_of(changed(rgb_of(np.float32(photo.sky_color)[None, None]), how))[0, 0]
        light, *colors = wanted.sky_color - now
        size = max(float(np.hypot(*colors)), 1e-6)
        # A burnt out sky has nothing in it to make darker. It only gets a little, so it can take on any color at all.
        light = far(light, SKY_LIGHT) * (1 if light > 0 else 1 - .7 * float(between(.85, .96, now[0])))
        how.sky = np.float32([light, *(np.array(colors) * far(size, SKY_COLOR) / size * (1 - gray))])
    return how


def table(how, strength, points=POINTS):
    """A change as a table of colors with this many points a side, red first, for a video. All that it does then goes by color alone, so nothing can flicker or jump."""
    v = cube.grid(points).reshape(points, -1, 3)
    return (v + (changed(v, how) - v) * np.float32(strength)).reshape(-1, 3)


def changed(rgb, how, sky=None, people=None):
    """A picture with a change, as floats from 0 to 1. A strip at a time, because that stays in the processor's own memory. `sky` and `people` are the ones of `Feel` at its size.

    One color at a time where it can, because NumPy takes several times as long with three next to each other. `encode` still gets all three, because `cv2.pow` rounds by what's around a value."""
    out = np.empty(rgb.shape, np.float32)
    for i in range(0, len(rgb), 64):
        out[i:i + 64] = some(rgb[i:i + 64], how, *(None if m is None else m[i:i + 64] for m in (sky, people)))
    return out


BY_HUE = np.arange(361) % 360
SKIN_WAY = np.float32((math.cos(math.radians(SKIN)), math.sin(math.radians(SKIN))))
SKIN_HUE = np.exp(-.5 * (((BY_HUE - SKIN + 180) % 360 - 180) / WIDE) ** 2).astype(np.float32)

# How much a strong color is something's own. Red and pink are clothes, signs and flowers. A deep blue is mostly sky or sea, and plants are everywhere: those have the light of the day.
OWN_HUE = np.interp(BY_HUE, [0, 45, 80, 130, 190, 230, 265, 300, 360], [1, 1, .7, .5, .35, .1, .1, .9, 1]).astype(np.float32)


def some(rgb, how, sky=None, people=None):
    lab = lab_of(rgb)
    light, a, b = cv2.split(lab)
    chroma, hue = cv2.cartToPolar(a, b, angleInDegrees=True)
    at, hue_at = np.clip(light * (STEPS - 1) + .5, 0, STEPS - 1).astype(np.int32), np.clip(hue, 0, 360).astype(np.int32)
    new = plain = how.tone[at] + (light - LEVELS[at])
    colorful = between(.01, .05, chroma)
    # A strong color is something's own: a sari, a sign, a flower. The light hardly changes it, so it keeps its hue and most of its strength.
    strong = how.own * OWN_HUE[hue_at] * between(.09, .17, chroma)
    skin = SKIN_HUE[hue_at] * between(.015, .045, chroma) * (1 - between(.14, .2, chroma)) * between(.1, .25, light) * (how.elsewhere if people is None else how.elsewhere + (how.spared - how.elsewhere) * people)
    free = 1 - skin
    more = how.strength * (1 + how.more[hue_at] * colorful * free)
    # Stronger colors gain less, and skin loses or gains less than anything else.
    more = np.where(more > 1, 1 + (more - 1) * np.exp(-(chroma / .16) ** 2), 1 + (more - 1) * (1 - .5 * strong))
    more = 1 + (more - 1) * (1 - .75 * skin)
    # What gets darker or lighter keeps how colorful it looks.
    more *= np.sqrt(np.clip((new + .05) / (light + .05), .6, 1.5)) * (1 - how.gray)
    a, b = cv2.polarToCart(chroma * more, hue + how.turn[hue_at] * colorful * free * (1 - .7 * strong), angleInDegrees=True)
    keeps = (1 - .62 * skin * (1 - how.gray)) * (1 - .65 * strong)
    tint = how.tint.take(at, 0) * cv2.merge([keeps, keeps])
    # Green or blue light takes the color out of skin, dark skin most of all, and it looks gray and ill.
    against = np.minimum(0, tint @ SKIN_WAY) * .75 * skin * (1 - how.gray)
    to_a, to_b = (t - against * way for t, way in zip(cv2.split(tint), SKIN_WAY))
    new = new + how.lift[hue_at] * colorful * free * (1 - how.gray)
    # The cyan of a reference's light would take the warmth out of sand and wood, and they'd turn olive.
    warm = SKIN_HUE[hue_at] * between(.04, .09, chroma) * (1 - how.gray)
    a, b = a + to_a * np.where(to_a < 0, 1 - .7 * warm, 1), b + to_b
    if sky is not None:
        # What's near it and has its color is sky, so every branch and roof keeps its own.
        off = lab - sky[..., 1:]
        there = sky[..., 0] * np.exp(-((off[..., 0] / .11) ** 2 + (off[..., 1] ** 2 + off[..., 2] ** 2) / .035 ** 2))
        # More contrast makes the light rim that a lens or a phone leaves around a head twice as strong, and noise as well. A sky keeps its own steps from light to dark.
        middle, own = np.interp(how.calm, LEVELS, how.tone).astype(np.float32), light - how.calm
        # By the tones alone. With what its hue adds, it got darker where the sky gets lighter, and had a line across it.
        new = new + there * np.where(np.abs(own) < np.abs(plain - middle), middle + own - plain, 0)
        new, a, b = (c + there * by for c, by in zip((new, a, b), how.sky))
    return rgb_of(cv2.merge([np.clip(new, 0, 1), a, b]))


# Glow

def light_of(small):
    """The light that bright parts of a picture spread around them, like a mist filter on the lens, for all of it and small. `small` is the picture as it's seen, from 0 to 1.

    Only light is added and nothing is blurred, so a face keeps every detail. It's wide and has no edge of its own, so no line goes around a roof."""
    h, w = small.shape[:2]
    side = max(h, w)
    level = cv2.transform(small, np.float32([[.2126, .7152, .0722]]))[..., None]
    # Lamps far away at night aren't white anymore in a small copy.
    level = level / np.clip(np.percentile(level, 99.9), .55, 1)
    bright = small * between(.7, .97, level)
    # A lamp glows. A white sky is no lamp: all of it together would only turn the rest gray.
    lamp = 1 / (1 + float(bright.mean()) / .06)
    # What's burnt out was a lot brighter than a screen's white.
    bright = bright * (1 + 7 * lamp * between(.9, 1, level))
    spread = sum(share * cv2.GaussianBlur(bright, (0, 0), side * wide, borderType=cv2.BORDER_REPLICATE) for share, wide in ((.35, .012), (.35, .035), (.3, .09)))
    # Close to a lamp it gets less with every step, instead of being cut off at one level.
    return .8 * (1 - np.exp(-spread * 3 * (.2 + .8 * lamp)))


def glow_of(small):
    """How much lighter dark things are right next to something bright than further away, which is what glow does. 0 when nothing dark is there to tell by.

    A scene can be like that on its own, so this is only good for where the control starts."""
    v = cv2.transform(small.astype(np.float32) / 255, np.float32([[.2126, .7152, .0722]]))
    # A single light pixel is a reflection.
    bright = cv2.morphologyEx((v > max(.78, .95 * float(np.percentile(v, 99.5)))).astype(np.uint8), cv2.MORPH_OPEN, np.ones((2, 2), np.uint8))
    if not .0008 < bright.mean() < .6:
        return 0.
    apart = cv2.distanceTransform(1 - bright, cv2.DIST_L2, 5) / max(v.shape)
    near, away = v[(apart > .012) & (apart < .03)], v[(apart > .1) & (apart < .2)]
    if min(len(near), len(away)) < 60:
        return 0.
    near, away = (float(np.percentile(x, 8)) for x in (near, away))
    return max(0., near - away) if near < .45 else 0.


# Grain

TILE = 512
# How large a post is, which is what grain is measured by.
POST = platforms.LIMITS[platforms.FEED].photo
# What the noise is worth at 100%, as the share of what's there in the middle tones.
MOST = .16


@lru_cache(1)
def noise():
    """A square of noise that fits itself on every side, as 8 bits around 128. The same on every Mac, so a copy that's made again is the same file."""
    a = np.frombuffer(hashlib.shake_256(b"grain").digest(TILE * TILE), np.uint8).reshape(TILE, TILE).astype(np.float32) - 127.5
    a = np.pad(a, 32, "wrap")
    # As coarse as what's left at the size Instagram shows, and without anything larger, which would show when it repeats.
    a = (cv2.GaussianBlur(a, (0, 0), .7) - cv2.GaussianBlur(a, (0, 0), 2.6))[32:-32, 32:-32]
    return np.clip(a / a.std() * MOST * 255 + 128, 0, 255).round().astype(np.uint8)


def start_of(name):
    """Where the noise starts for a photo, as shares of the square, so two photos next to each other don't have the same."""
    a, b = hashlib.sha256(f"grain {name}".encode()).digest()[:2]
    return a / 256, b / 256


@lru_cache(4)
def smaller_noise(times):
    """The noise from -1 to 1, this many times smaller. What averages out is gone, as when a picture is made smaller."""
    tile = noise().astype(np.float32) / 127.5 - 128 / 127.5
    return cv2.resize(tile, None, fx=1 / times, fy=1 / times, interpolation=cv2.INTER_AREA) if times > 1 else tile


def grain_over(v, amount, start, scale, at=(0, 0)):
    """Grain on a picture from 0 to 1: most in the middle tones, and none in black or white. `scale` is how large it is in this picture, from what it is in a post at full size.
    `at` is where the picture starts in its photo, in its own pixels, so a part of a photo has the same grain as all of it."""
    h, w = v.shape[:2]
    times = next((n for n in (8, 4, 2) if scale * n <= 1), 1)
    tile, step = smaller_noise(times), 1 / (scale * times)
    side = len(tile)
    x, y = start[0] * side + at[0] * step, start[1] * side + at[1] * step
    if abs(step - 1) < .01:
        there = tile[np.ix_((np.arange(h) + round(y)) % side, (np.arange(w) + round(x)) % side)]
    else:
        x, y = x % side, y % side
        rows, cols = int(y + h * step) + 3, int(x + w * step) + 3
        large = tile[np.ix_(np.arange(rows) % side, np.arange(cols) % side)]
        # From the middle of one pixel to the middle of another.
        there = cv2.warpAffine(large, np.float32([[step, 0, x + step / 2 - .5], [0, step, y + step / 2 - .5]]), (w, h), flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP, borderMode=cv2.BORDER_REPLICATE)
    return v + amount * np.minimum(v, 1 - v) * there[..., None]


def grain_of(im):
    """How much grain or noise a picture has already, on the scale of `grain_over`. In its flattest parts, because anywhere else it can't be told from detail."""
    a = np.asarray(im.convert("L"))
    if max(a.shape) < 700 or min(a.shape) < 64:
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
    middle = blocks(v).mean(1)
    room = np.minimum(middle, 1 - middle)
    # Black and white have none to go by.
    usable = room > .12
    if usable.sum() < 24:
        return 0.
    flat = np.sort(blocks(fine)[usable].std(1) / room[usable])
    return float(flat[:max(8, len(flat) // 8)].mean() / WORTH)


# The size a picture is looked at for grain, and what `grain_over` comes to there at 100%.
GRAIN_AT, WORTH = 2048, .24


# All of it

def start_glow(reference):
    """Where the control for glow starts, from 0 to 100. Never high, because what it goes by can also be a soft sky."""
    return round(8 * float(between(.1, .35, reference.glow))) * 5


def start_grain(reference):
    """The same for grain. What any camera has isn't a look."""
    return round(20 * min(1, reference.grain)) * 5 if reference.grain > .09 else 0


def spread_over(light, size, box, how=cv2.INTER_CUBIC):
    """The part of a small picture that `box` says, at this size."""
    (h, w), (wide, tall), (left, top, right, bottom) = light.shape[:2], size, box
    x, y = (right - left) * w / wide, (bottom - top) * h / tall
    return cv2.warpAffine(light, np.float32([[x, 0, left * w + x / 2 - .5], [0, y, top * h + y / 2 - .5]]), size, flags=how | cv2.WARP_INVERSE_MAP, borderMode=cv2.BORDER_REPLICATE)


def all_of_it(v, photo, how, box=(0, 0, 1, 1)):
    """A picture of a photo, or of a part of it, with its light and color changed as far as that goes. It's most of the work, and the same for any strength, glow and grain."""
    sky, people = (None if m is None else spread_over(m, v.shape[1::-1], box, cv2.INTER_LINEAR) for m in (None if how.sky is None else photo.sky, photo.people))
    return changed(v, how, sky, people)


def finished(v, photo, how, strength, glow, grain, name="", box=(0, 0, 1, 1), full=None):
    """A picture of a photo, or of a part of it, with everything from a reference. Values and amounts are from 0 to 1. `box` is which part, in shares, and `name` says which grain it gets.
    `full` is what `all_of_it` gave for it, if that's there already."""
    def mixed(a, box, full=None):
        return a + ((all_of_it(a, photo, how, box) if full is None else full) - a) * np.float32(strength) if strength else a
    h, w = v.shape[:2]
    v = v.astype(np.float32, copy=False)
    out = mixed(v, box, full)
    if glow:
        # Worked out from all of the photo, so moving the frame doesn't change it.
        light = light_of(mixed(photo.small.astype(np.float32) / 255, (0, 0, 1, 1)))
        out = 1 - (1 - out) * (1 - np.float32(glow) * spread_over(light, (w, h), box))
    # Only what it doesn't have yet. Two kinds of noise add up by their squares, and what's measured is a little low.
    more = math.sqrt(max(0, grain ** 2 - (1.25 * photo.grain) ** 2))
    if more:
        whole = w / (box[2] - box[0]), h / (box[3] - box[1])
        # As large as it is in the part of the photo that a post shows of its own accord.
        scale = min(whole[0], whole[1] * POST[0] / POST[1]) / POST[0]
        out = grain_over(out, np.float32(more), start_of(name), scale, (box[0] * whole[0], box[1] * whole[1]))
    return out


def as_picture(v):
    """Values from 0 to 1 as an image. Less than one level of noise keeps a sky from getting bands."""
    h, w = v.shape[:2]
    tile = smaller_noise(1) / MOST
    dots = tile[np.ix_(np.arange(h) % TILE, np.arange(w) % TILE)][..., None]
    return Image.fromarray(np.clip(v * 255 + .5 + np.clip(dots * .3, -.5, .5), 0, 255).astype(np.uint8))
