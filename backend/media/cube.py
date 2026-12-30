"""Looks: tables of colors in .cube files, and how to put one on a picture or a video without shifting anything else.

A look only works on the kind of picture it was made for, so what goes in is converted to that first and what comes out is converted
back. Its numbers are read between points with tetrahedra, like DaVinci Resolve and FFmpeg can. Doesn't use Django, because `ffmpeg.py`
runs on its own.

Good to know:
- `says` reads what a look was made for from the notes, title or name in the file, and leaves it empty when they aren't clear, so the owner has to say.
  Never fill it in by guessing: the wrong answer gives wrong colors that look like a choice.
- Photos go in from sRGB, HDR and log by the light they show. SDR video already is Rec.709 with gamma 2.4, so it goes straight in, as in Resolve. Against
  stills that Resolve rendered with both of the owner's looks, that was off by 0.9 and 1.5 of 255 levels on average. A look for Apple Log gets the log
  itself, and only goes on that. Strength mixes in the values the look gives, like key output gain in Resolve.
- Converted HDR and log go back on the sRGB curve that `color.py` gives them, so a look at 0% is the same as none and a photo and a video of one scene
  match. Resolve writes gamma 2.4 there, so the same clip from Resolve has somewhat higher numbers in its middle tones.
- `Look.table` works a look out for all 16.7 million colors a photo can have (1 to 2 s, once for each look and strength) and then only looks pixels up:
  about .3 s for 24 megapixels instead of 8, with exactly the same numbers. `test_cube.py` compares everything with FFmpeg's `lut3d` and prints the
  difference. A preview has far fewer colors, so `Look.on_image` only works out those, once each: 67 ms instead of 294, and also the same numbers.
- FFmpeg ignores where a look's range starts, so `Look.filter` writes those again from 0 to 1. Don't hand it the owner's file.
"""
import re
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

from . import color, formats

# A look with 129 points a side is 60 MB of text. Usual ones have 17 to 65.
MOST_BYTES, MOST_3D, MOST_1D = 80_000_000, 129, 65536
# What a look can be made for. The last is anything the app can't give it, like another camera's log.
REC709, SRGB, APPLE, OTHER = "rec709", "srgb", "applelog", "other"
TAKES = (REC709, SRGB, APPLE, OTHER)
# Points of the tables that only change the curve, and a side of those that bring HDR and log to normal. More would be slower to write
# than it's worth: on colors a screen can show, 97 are off by .2 of 255 levels on average, and by up to 4 in 99 of 100.
FINE, WIDE = 65536, 97
# Pixels to work on at once.
SOME = 1 << 17

LOGS = r"s[-_ ]?log ?\d?|v[-_ ]?log|c[-_ ]?log ?\d?|canon ?log|log[-_ ]?c\d?|n[-_ ]?log|f[-_ ]?log ?\d?|d[-_ ]?log|l[-_ ]?log|z[-_ ]?log|log3g\d+|redlog\w*|blackmagic|bmd ?film|cineon"
OTHERS = rf"apple[-_ ]?log[-_ ]?2|{LOGS}|davinci[-_ ]?(?:wide|intermediate)[-_ ]?\w*|dwg|aces\w*|hlg|pq|st[-_ ]?2084|p3|rec[-_. ]?2020|bt[-_. ]?2020"
WORDS = {APPLE: r"apple[-_ ]?log(?![-_ ]?2)", REC709: r"(?:rec|bt)[-_. ]?709", SRGB: r"s[-_ ]?rgb", OTHER: OTHERS}
GAMMA = r"(?<![a-z0-9])(?:g|gamma)[-_ ]?2[-_. ]?4(?!\d)|bt[-_. ]?1886"


class Broken(formats.Unreadable):
    """Why a .cube file can't be used."""


class Cube:
    """`table` holds colors by blue, green and red, or by step for a look with one curve for each color."""

    def __init__(self, table, low, high, title="", notes=()):
        self.table, self.low, self.high, self.title, self.notes = table, np.float32(low), np.float32(high), title, list(notes)
        self.flat, self.points, self.curves = table.reshape(-1, 3), len(table), table.ndim == 2

    @property
    def usual(self):
        """Whether it covers exactly 0 to 1."""
        return not self.low.any() and (self.high == 1).all()

    def at(self, rgb):
        """The colors this look gives for an array of colors, both from 0 to 1."""
        rgb = np.asarray(rgb, np.float32)
        flat, out = rgb.reshape(-1, 3), np.empty((rgb.size // 3, 3), np.float32)
        for i in range(0, len(flat), SOME):
            out[i:i + SOME] = self.some(flat[i:i + SOME])
        return out.reshape(rgb.shape)

    def some(self, rgb):
        n = self.points
        p = np.clip((rgb - self.low) / (self.high - self.low), 0, 1) * (n - 1)
        i = np.minimum(p.astype(np.int32), n - 2)
        f = p - i
        if self.curves:
            each = np.arange(3)
            return self.table[i, each] * (1 - f) + self.table[i + 1, each] * f
        # From one corner of the small cube to the opposite one, first along the color that's furthest, then the next.
        step = np.array([1, n, n * n], np.int32)
        start, most, least = i @ step, f.max(1), f.min(1)
        between = f.sum(1) - most - least
        corners = start, start + step[f.argmax(1)], start + step.sum(dtype=np.int32) - step[f.argmin(1)], start + step.sum(dtype=np.int32)
        shares = 1 - most, most - between, between - least, least
        return sum(self.flat.take(c, 0) * s[:, None] for c, s in zip(corners, shares))


def read(data):
    """A .cube file as a Cube. It comes from outside, so everything in it is checked before it's used."""
    if len(data) > MOST_BYTES:
        raise Broken("It's far larger than any look, so it wasn't opened")
    if b"\0" in data[:4096]:
        raise Broken("It isn't a .cube file, whatever its name says")
    found, title, notes, rows = {}, "", [], []
    for line in data.decode("utf-8-sig", errors="replace").splitlines():
        line = line.strip()
        if not line:
            continue
        if line[0] in "+-.0123456789":
            rows.append(line)
        elif line[0] == "#":
            if len(notes) < 40 and line.strip("# \t"):
                notes.append(line.strip("# \t")[:300])
        elif line.upper().startswith("TITLE"):
            title = line[5:].strip().strip('"').strip()[:120]
        else:
            word, *values = line.split()
            if word in found:
                raise Broken(f"It says {word[:40]} twice")
            found[word] = values
            if len(found) > 8:
                raise Broken("It isn't a .cube file, whatever its name says")
    return Cube(*numbers(found, rows), title, notes)


def numbers(found, rows):
    known = {"LUT_1D_SIZE", "LUT_3D_SIZE", "DOMAIN_MIN", "DOMAIN_MAX", "LUT_1D_INPUT_RANGE", "LUT_3D_INPUT_RANGE"}
    if not {"LUT_1D_SIZE", "LUT_3D_SIZE"} & found.keys():
        raise Broken("It doesn't say how many points it has, so it isn't a .cube file or its start is missing")
    if strange := found.keys() - known:
        # It could change what the numbers mean, and then the colors would be wrong without anyone knowing why.
        raise Broken(f"It has an instruction this app doesn't know: {sorted(strange)[0][:40]}")
    if {"LUT_1D_SIZE", "LUT_3D_SIZE"} <= found.keys():
        raise Broken("It holds two tables, one after the other, which this app can't use. Export it again as one 3D table.")
    kind = "3D" if "LUT_3D_SIZE" in found else "1D"
    size, most = found[f"LUT_{kind}_SIZE"], MOST_3D if kind == "3D" else MOST_1D
    if len(size) != 1 or not re.fullmatch(r"\d{1,6}", size[0]) or not 2 <= int(size[0]) <= most:
        raise Broken(f"It says it has {' '.join(size)[:20] or 'no'} points a side. This app takes from 2 to {most}.")
    n = int(size[0])
    low, high = domain(found, kind)
    if len(rows) != (wanted := n ** 3 if kind == "3D" else n):
        raise Broken(f"It should have {wanted:,} lines of colors and has {len(rows):,}, so it's cut off or damaged")
    values = [line.split() for line in rows]
    if any(len(v) != 3 for v in values):
        raise Broken("One of its lines doesn't have three numbers, so it's damaged")
    try:
        table = np.array(values, np.float64)
    except ValueError:
        raise Broken("One of its lines has something that isn't a number, so it's damaged") from None
    # Some go a little under black or over white. Far more than that is damage, or isn't a look for pictures.
    if not np.isfinite(table).all() or np.abs(table).max() > 100:
        raise Broken("Some of its colors make no sense, so it's damaged")
    table = table.astype(np.float32)
    return table.reshape(n, n, n, 3) if kind == "3D" else table, low, high


def domain(found, kind):
    """The lowest and highest values it's for, as three numbers each. Resolve writes them as one range for all."""
    span = found.get(f"LUT_{kind}_INPUT_RANGE")
    low, high = ([span[0]] * 3, [span[1]] * 3) if span and len(span) == 2 else (found.get("DOMAIN_MIN", [0] * 3), found.get("DOMAIN_MAX", [1] * 3))
    try:
        low, high = np.array(low, np.float32), np.array(high, np.float32)
        if (span and len(span) != 2) or low.shape != (3,) or high.shape != (3,) or not np.isfinite([low, high]).all() or (high - low < 1e-3).any():
            raise ValueError
    except ValueError:
        raise Broken("The range of values it's for makes no sense, so it's damaged") from None
    return low, high


def says(cube, name):
    """What a look seems to be made for and the words that say so, as (one of TAKES or "", words). Nothing when it isn't clear, so the owner has to say."""
    places = [("Its notes say", note) for note in cube.notes] + [("Its title says", cube.title), ("Its name says", Path(name).stem)]
    hint = ""
    for where, text in places:
        # Underscores count as spaces here, so words end where they look like they do.
        plain = re.sub(r"[_\s]+", " ", text).strip()
        found = {takes: at.start() for takes, words in WORDS.items() if (at := re.search(rf"(?<![a-z0-9])(?:{words})(?![a-z])", plain, re.I))}
        if not found:
            continue
        said = f"{where} “{plain[:140].rstrip('. ')}”"
        # A camera's look says what it takes and then what it gives, like "Apple Log to Rec.709". Said in another way it could mean anything.
        first = min(found, key=found.get)
        into = first in (APPLE, OTHER) and set(found) == {first, REC709} and re.search(r"\bto\b|2|->|→|>", plain[found[first]:found[REC709]])
        if re.search(r"\b(?:not|never|isn't|don't)\b", plain, re.I) or (len(found) > 1 and not into):
            hint = hint or said
        elif first == REC709 and not re.search(GAMMA, plain, re.I):
            hint = hint or f"{said}, but not which gamma"
        else:
            return first, said
    return "", hint


def coded(light, takes):
    return color.encode(light) if takes == SRGB else light ** np.float32(1 / 2.4)


def lit(code, takes):
    return color.decode(code, None) if takes == SRGB else code ** np.float32(2.4)


class Shot:
    """How a frame of video holds its colors: its transfer and primaries as numbers from ITU-T H.273, and its kind of log if it's one."""

    def __init__(self, transfer=1, primaries=1, log=""):
        self.log, self.transfer = log, log or (transfer if transfer in (formats.PQ, formats.HLG) else 0)
        self.primaries = color.LOGS.get(log) or (primaries if primaries in color.PRIMARIES else 9 if self.transfer else 1)
        self.normal = not self.transfer
        self.plain = self.normal and self.primaries == 1

    def light(self, v):
        """What it shows on a normal screen. Video is made for screens with a gamma of 2.4."""
        v = np.asarray(v, np.float32)
        light = v ** np.float32(2.4) if self.normal else color.decode(v, self.transfer).astype(np.float32)
        return color.light(light, self.primaries, 1 if self.normal else self.transfer).astype(np.float32)

    def back(self, code, takes):
        """Colors as a file holds them. HDR and log go on the curve that `color.py` gives them without a look, so both match."""
        return coded(lit(code, takes), REC709 if self.normal else SRGB)


# Each takes up to 80 MB.
AT_ONCE = threading.BoundedSemaphore(2)


class Look:
    """A cube with what it takes and how strongly it's used, from 0 to 100."""

    def __init__(self, cube, takes, strength=100):
        self.cube, self.takes, self.share = cube, takes, np.float32(strength / 100)
        # What a look for Apple Log gives is normal video.
        self.gives = REC709 if takes == APPLE else takes

    def mix(self, into, plain):
        """Part look and part picture, mixed the way Resolve does with a node's key output: in the values the look gives, not in light."""
        return np.clip(plain + self.share * (self.cube.at(into) - plain), 0, 1)

    def on_photo(self, v):
        """Colors of a normal photo, in sRGB from 0 to 1, with the look."""
        v = np.asarray(v, np.float32)
        x = v if self.takes == SRGB else coded(color.decode(v, None).astype(np.float32), self.takes)
        y = self.mix(x, x)
        return y if self.takes == SRGB else color.encode(lit(y, self.takes))

    def on_image(self, im):
        """The same for all of an RGB image. A photo has most of its colors many times, and each is only worked out once."""
        with AT_ONCE:
            return self.on_each_color(im)

    def on_each_color(self, im):
        a = cv2.cvtColor(np.asarray(im), cv2.COLOR_RGB2RGBA).view("<u4")[..., 0] & 0xFFFFFF
        # With a fourth byte each color is one number: its place in the table. Only what a photo has is written there, so most of its memory is never used.
        there, table = np.zeros(1 << 24, bool), np.empty(1 << 24, "<u4")
        there[a] = True
        found = np.flatnonzero(there).astype("<u4")
        for i in range(0, len(found), 1 << 15):
            some = found[i:i + (1 << 15)]
            v = self.on_photo(some.view(np.uint8).reshape(-1, 4)[:, :3].astype(np.float32) / 255)
            table[some] = cv2.cvtColor((v * 255 + .5).astype(np.uint8)[None], cv2.COLOR_RGB2RGBA).view("<u4")[0, :, 0]
        return Image.fromarray(cv2.cvtColor(table[a].view(np.uint8).reshape(*a.shape, 4), cv2.COLOR_RGBA2RGB))

    def on_frame(self, v, shot):
        """Values of a frame as they're stored, from 0 to 1, as a normal video with the look. It's converted once."""
        v = np.asarray(v, np.float32)
        if shot.plain and self.takes == REC709:
            return self.mix(v, v)
        x = coded(shot.light(v), self.gives)
        return shot.back(self.mix(v if self.takes == APPLE else x, x), self.gives)

    def table(self):
        """The look for every color a photo in 8 bits can have. Reading it is far quicker than working out each pixel, and gives the same."""
        steps, out = np.arange(256, dtype=np.float32) / 255, np.empty((256, 65536, 4), np.uint8)
        g, r = np.meshgrid(steps, steps, indexing="ij")

        def slab(b):
            v = self.on_photo(np.stack([r, g, np.full_like(r, steps[b])], -1).reshape(-1, 3))
            out[b, :, :3], out[b, :, 3] = v * 255 + .5, 0
        with ThreadPoolExecutor() as pool:
            list(pool.map(slab, range(256)))
        return out.reshape(-1, 4).view("<u4").ravel()

    def steps(self, folder, shot):
        """The same as on_frame, as filters for FFmpeg: (name, options) of each. Their tables are written to this folder."""
        folder, how = Path(folder), "interp=tetrahedral"
        curve = np.repeat(np.linspace(0, 1, FINE, dtype=np.float32)[:, None], 3, 1)
        if self.takes == APPLE:
            # At the points of both the look and the conversion, so mixing them adds no error to the look.
            n = (self.cube.points - 1) * -(-(WIDE - 1) // (self.cube.points - 1)) + 1
            v = grid(n)
            x = coded(shot.light(v), REC709)
            first = [("lut3d", f"file={write(folder / 'look.cube', self.mix(v, x), n)}:{how}")]
        else:
            first = [self.filter(folder, how)]
            if not shot.plain:
                v = grid(WIDE)
                first.insert(0, ("lut3d", f"file={write(folder / 'normal.cube', coded(shot.light(v), self.takes), WIDE)}:{how}"))
            elif self.takes != REC709:
                first.insert(0, ("lut1d", f"file={write(folder / 'before.cube', coded(shot.light(curve), self.takes))}"))
        if self.gives == (REC709 if shot.normal else SRGB):
            return first
        return [*first, ("lut1d", f"file={write(folder / 'after.cube', shot.back(curve, self.gives))}")]

    def filter(self, folder, how):
        """The look at this strength. FFmpeg misreads a range that doesn't start at 0, so those are written again from 0 to 1."""
        if self.cube.curves:
            v = np.repeat(np.linspace(0, 1, self.cube.points if self.cube.usual else MOST_1D // 4, dtype=np.float32)[:, None], 3, 1)
            return "lut1d", f"file={write(folder / 'look.cube', self.mix(v, v))}"
        n = self.cube.points if self.cube.usual else MOST_3D
        v = grid(n)
        return "lut3d", f"file={write(folder / 'look.cube', self.mix(v, v), n)}:{how}"


def grid(n):
    """Every point of a table with this many a side, red first."""
    side = np.linspace(0, 1, n, dtype=np.float32)
    b, g, r = np.meshgrid(side, side, side, indexing="ij")
    return np.stack([r, g, b], -1).reshape(-1, 3)


def write(path, rgb, n=0):
    """Save a table from 0 to 1. Without a number of points a side it's one curve for each color."""
    # Every number has six decimals, so they're put together digit by digit, all at once. Formatting them one by one takes 5 times as long.
    whole, text = np.rint(np.clip(rgb, 0, 1).astype(np.float64) * 1e6).astype(np.int32), np.empty((len(rgb), 3, 9), np.uint8)
    text[..., 0], text[..., 1], text[..., 8] = whole // 10 ** 6 + 48, ord("."), ord(" ")
    for k in range(6):
        text[..., 2 + k] = whole // 10 ** (5 - k) % 10 + 48
    text[:, 2, 8] = ord("\n")
    path.write_bytes(f"LUT_{'3D' if n else '1D'}_SIZE {n or len(rgb)}\n".encode() + text.tobytes())
    return path
