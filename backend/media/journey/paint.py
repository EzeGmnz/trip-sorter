"""Draws the map in squares: land by its height with the sun from the northwest, then water, forests, towns, roads and borders.

A square is 512 pixels. Neighbors have to match at their edges, so what's drawn never depends on where a square ends.
"""
import gzip
import io
import json
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache

import cv2
import numpy as np
from PIL import Image

from .. import stop
from . import land

SIZE, FINE = 512, 2
AT_ONCE = 4
QUALITY = 66
# How soft the shapes of the sea are, in pixels of its heights.
SOFT = 5
# It goes up when squares are drawn differently, so old ones aren't used again.
METHOD = 2
# Colors by meters above the sea, and for the bottom of it.
LAND = [(0, "#4f7d62"), (250, "#5f8a63"), (700, "#87966c"), (1200, "#a39a80"), (1800, "#b8a99a"), (2400, "#e4dcd2"), (4500, "#f0ece8")]
SEA = [(-3500, "#0c2f3f"), (-1500, "#11404f"), (-300, "#175565"), (0, "#1f6474")]
WATER = "#1d6070"
# What covers the land, and how much of its own color shows through the shape of the hills.
COVER = {"forest": ("#40704f", .3), "wood": ("#40704f", .3), "barren": ("#b7a684", .55), "glacier": ("#edf2f4", .8), "urban_area": ("#8b8f84", .35), "beach": ("#cdbf98", .6), "sand": ("#cdbd94", .6),
         "residential": ("#8f9486", .42), "commercial": ("#94978b", .42), "industrial": ("#8c9086", .42), "park": ("#54835a", .35), "wetland": ("#587f6b", .4)}
# From which level a road shows, how wide it is there and at the closest one, its color and how strong that is. They stay quiet: the way of the trip is what counts.
ROADS = {"minor_road": (12, .5, 1.3, "#dfe0cf", .3), "rail": (11, .5, 1, "#3c5348", .35), "major_road": (9, .6, 2.4, "#e6e3cf", .42), "highway": (7, .7, 3, "#efe6c8", .5)}


def rgb(color):
    return tuple(int(color[i:i + 2], 16) for i in (1, 3, 5))


# Reading a square of the map

def fields(data):
    """The parts of a message, as (number, value), where a value is a number or bytes."""
    at, end = 0, len(data)
    while at < end:
        tag = shift = 0
        while True:
            b = data[at]
            at += 1
            tag |= (b & 127) << shift
            shift += 7
            if b < 128:
                break
        kind = tag & 7
        if kind in (0, 2):
            n = shift = 0
            while True:
                b = data[at]
                at += 1
                n |= (b & 127) << shift
                shift += 7
                if b < 128:
                    break
            if kind == 2:
                n, at = data[at:at + n], at + n
        elif kind in (1, 5):
            k = 8 if kind == 1 else 4
            n, at = data[at:at + k], at + k
        else:
            raise ValueError("Unknown kind of field")
        yield tag >> 3, n


POINT, LINE, AREA = 1, 2, 3


def shapes(data):
    """The points of a shape, in pieces."""
    v = land.numbers(data)
    starts, takes, at, n = [], [], 0, 0
    while at < len(v):
        what, count = int(v[at]) & 7, int(v[at]) >> 3
        at += 1
        if what in (1, 2):
            if what == 1:
                starts.append(n)
            takes.append((at, at + 2 * count))
            at, n = at + 2 * count, n + count
    if not takes:
        return []
    steps = np.concatenate([v[a:b] for a, b in takes])
    return np.split(np.cumsum(((steps >> 1) ^ -(steps & 1)).reshape(-1, 2), axis=0), starts[1:])


WANTED = {"earth", "landcover", "landuse", "water", "roads", "boundaries", "places"}
TOLD = {"kind", "kind_detail", "name", "name:en", "min_zoom", "population_rank", "is_tunnel"}


class Missing(Exception):
    """It isn't here yet. Raised, because what a function returns is remembered, and it may arrive any moment."""


def layers(tile):
    """{layer: [(what kind of shape, what's said about it, its pieces)]} of a square of the map, in shares of its width."""
    try:
        return layers_here(tile)
    except Missing:
        return {}


@lru_cache(12)
def layers_here(tile):
    data, out = land.read("map", tile), {}
    if data is None:
        raise Missing
    if not data:
        return out
    for n, layer in fields(gzip.decompress(data)):
        if n != 3:
            continue
        name, keys, values, found, extent = "", [], [], [], 4096
        for k, x in fields(layer):
            if k == 1:
                name = x.decode()
                if name not in WANTED:
                    break
            elif k == 2:
                found.append(x)
            elif k == 3:
                keys.append(x.decode())
            elif k == 4:
                values.append(x)
            elif k == 5:
                extent = x
        if name in WANTED:
            out[name] = list(features(found, keys, values, extent))
    return out


def value(data):
    for n, x in fields(data):
        return x.decode() if n == 1 else float(np.frombuffer(x, "<f4" if n == 2 else "<f8")[0]) if n in (2, 3) else (x >> 1) ^ -(x & 1) if n == 6 else x
    return None


def features(found, keys, values, extent):
    read = {}
    for data in found:
        kind, tags, shape = 0, b"", b""
        for n, x in fields(data):
            if n == 2:
                tags = x
            elif n == 3:
                kind = x
            elif n == 4:
                shape = x
        said, t = {}, land.numbers(tags)
        for k, v in zip(t[::2], t[1::2]):
            if keys[k] in TOLD:
                if v not in read:
                    read[v] = value(values[v])
                said[keys[k]] = read[v]
        yield kind, said, [p / extent for p in shapes(shape)]


# Heights

def heights(z, x, y):
    """Meters in a square of 256 by 256, or None if it isn't here."""
    n = 1 << z
    try:
        return heights_here(z, x % n, y) if 0 <= y < n else None
    except Missing:
        return None


@lru_cache(64)
def heights_here(z, x, y):
    data = land.read("heights", (z, x, y))
    if data is None:
        raise Missing
    if not data:
        return None
    p = np.asarray(Image.open(io.BytesIO(data)).convert("RGB")).astype(np.float32)
    return p[..., 0] * 256 + p[..., 1] + p[..., 2] / 256 - 32768


def ground(z, x, y, edge, level):
    """Heights under a square at its full size, with some more around it so slopes and shadows go on into the next one."""
    # How many pixels of heights there are along one side, and where they start.
    k = 2. ** (level - z)
    side, left, top = 256 * k, x * 256 * k, y * 256 * k
    # Shapes of the sea are soft, so what's further away counts too.
    pad = max(3, edge * side / SIZE) + (SOFT * 3 if level < z + 1 and level == land.DEEP else 0)
    x0, y0, x1, y1 = (int(np.floor(v)) for v in (left - pad, top - pad, left + side + pad + 1, top + side + pad + 1))
    area, known = np.zeros((y1 - y0, x1 - x0), np.float32), np.zeros((y1 - y0, x1 - x0), np.uint8)
    for j in range(y0 // 256, (y1 - 1) // 256 + 1):
        for i in range(x0 // 256, (x1 - 1) // 256 + 1):
            h = heights(level, i, j)
            if h is None:
                continue
            a, b, c, d = max(y0, j * 256), min(y1, j * 256 + 256), max(x0, i * 256), min(x1, i * 256 + 256)
            area[a - y0:b - y0, c - x0:d - x0] = h[a - j * 256:b - j * 256, c - i * 256:d - i * 256]
            known[a - y0:b - y0, c - x0:d - x0] = 1
    if not known.any():
        return np.zeros((SIZE + 2 * edge, SIZE + 2 * edge), np.float32)
    if not known.all():
        # Beyond what was fetched the land goes on as it was at the edge.
        rows, cols = np.flatnonzero(known.any(1)), np.flatnonzero(known.any(0))
        area = np.pad(area[rows[0]:rows[-1] + 1, cols[0]:cols[-1] + 1], ((rows[0], len(area) - 1 - rows[-1]), (cols[0], area.shape[1] - 1 - cols[-1])), mode="edge")
    if level == land.DEEP and z >= land.DEEP:
        area = cv2.GaussianBlur(np.minimum(area, 0), (0, 0), SOFT)
    size, step = SIZE + 2 * edge, side / SIZE
    at = np.arange(size, dtype=np.float32)
    to_x, to_y = (left - x0 - .5 + (at - edge + .5) * step).astype(np.float32), (top - y0 - .5 + (at - edge + .5) * step).astype(np.float32)
    out = cv2.remap(area, *np.meshgrid(to_x, to_y), cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)
    # Made much larger it has tiny steps, which the light would show as lines.
    return cv2.GaussianBlur(out, (0, 0), .6 / step) if step <= .3 else out


def ramp(v, stops):
    at = [s[0] for s in stops]
    return np.stack([np.interp(v, at, [rgb(s[1])[i] for s in stops]).astype(np.float32) for i in range(3)], -1)


def lit(h, meters, strength):
    """How bright each spot is with the sun low in the northwest. Flat land is 1."""
    gx, gy = cv2.Sobel(h, cv2.CV_32F, 1, 0, scale=strength / 8 / meters), cv2.Sobel(h, cv2.CV_32F, 0, 1, scale=strength / 8 / meters)
    return (gx * .55 + gy * .55 + .63) / np.sqrt(gx * gx + gy * gy + 1) / .63


# Drawing

class Sheet:
    """Shapes drawn twice as large and then shrunk, so their edges are smooth. The square of the map can be a part of a larger one."""

    def __init__(self, z, x, y):
        level = min(z, land.CLOSEST)
        k = z - level
        self.tile, self.scale = (level, x >> k, y >> k), SIZE * FINE * (1 << k)
        self.move = np.array([(x & ((1 << k) - 1)) * SIZE * FINE, (y & ((1 << k) - 1)) * SIZE * FINE])
        self.layers = layers(self.tile)

    def points(self, pieces):
        return [np.round((p * self.scale - self.move) * 16).astype(np.int32) for p in pieces if len(p) > 1]

    def of(self, layer, *kinds):
        return [(said, pieces) for shape, said, pieces in self.layers.get(layer, []) if not kinds or shape in kinds]

    def filled(self, some):
        m = np.zeros((SIZE * FINE, SIZE * FINE), np.uint8)
        for pieces in some:
            if shown := [p for p in self.points(pieces) if len(p) > 2]:
                cv2.fillPoly(m, shown, 255, cv2.LINE_AA, 4)
        return self.small(m)

    def lined(self, some):
        m = np.zeros((SIZE * FINE, SIZE * FINE), np.uint8)
        for pieces, width in some:
            thick = max(1, round(width * FINE))
            # Thinner than a pixel is fainter instead.
            cv2.polylines(m, self.points(pieces), False, int(255 * min(1, width * FINE)), thick, cv2.LINE_AA, 4)
        return self.small(m)

    @staticmethod
    def small(m):
        return cv2.resize(m, (SIZE, SIZE), interpolation=cv2.INTER_AREA).astype(np.float32)[..., None] / 255


def width_of(kind, z):
    first, least, most = ROADS[kind][:3]
    return least + (most - least) * min(1, max(0, (z - first) / max(1, land.CLOSEST + 1 - first))) ** 1.5


def draw(z, x, y):
    s, edge = Sheet(z, x, y), 24
    meters = 40075017 * np.cos(np.radians(land.latitude((y + .5) / (1 << z)))) / (1 << z) / SIZE
    h = ground(z, x, y, edge, land.heights_for(z, x, y)[0])
    inside = np.s_[edge:-edge, edge:-edge]
    # Slopes look flatter from far away, so they're drawn steeper there.
    steep = float(np.interp(z, [0, 4, 8, 11, 13], [14, 9, 4, 2.6, 2.2]))
    hills = np.clip(lit(np.maximum(cv2.GaussianBlur(h, (0, 0), .8), -10), meters, steep), .42, 1.5)[inside][..., None]
    # From every level the sea looks the same, so it doesn't change while someone gets closer.
    deep = ground(z, x, y, edge, land.DEEP) if z >= land.DEEP else cv2.GaussianBlur(np.minimum(h, 0), (0, 0), float(np.interp(z, [3, 7], [1.5, SOFT])))
    waves = np.clip(lit(deep, meters, float(np.interp(z, [0, 4, 7], [11, 7, 3.4]))), .8, 1.2)[inside][..., None]
    earth, sea = ramp(h[inside], LAND), ramp(deep[inside], SEA) * waves

    covers = {}
    for layer in ("landcover", "landuse"):
        for said, pieces in s.of(layer, AREA):
            if said.get("kind") in COVER:
                covers.setdefault((layer, said["kind"]), []).append(pieces)
    for (layer, kind), some in covers.items():
        color, much = COVER[kind]
        earth += (np.array(rgb(color), np.float32) - earth) * (s.filled(some) * much)
    earth *= hills
    # Drawn as one shape, or the edge between two squares would show as a line.
    dry = s.filled(p for _, p in s.of("earth", AREA)) if s.layers.get("earth") else np.zeros((SIZE, SIZE, 1), np.float32)
    lakes = s.filled(p for said, p in s.of("water", AREA) if said.get("kind") != "ocean")
    rivers = s.lined((p, float(np.interp(z, [6, 9, 13], [.5, .9, 2.2])) * (.5 if said.get("kind_detail") == "stream" else 1)) for said, p in s.of("water", LINE) if z > 5)
    out = earth * dry + sea * (1 - dry)
    wet = np.maximum(lakes, rivers * .8) * dry
    out += (np.array(rgb(WATER), np.float32) - out) * wet

    roads = {}
    for said, pieces in s.of("roads", LINE):
        kind = said.get("kind")
        if kind in ROADS and z >= ROADS[kind][0] and not said.get("is_tunnel"):
            roads.setdefault(kind, []).append((pieces, width_of(kind, z)))
    for kind in ROADS:
        if kind in roads:
            color, much = ROADS[kind][3:]
            out += (np.array(rgb(color), np.float32) - out) * (s.lined(roads[kind]) * much)
    borders = [(p, 1.1) for said, p in s.of("boundaries", LINE) if said.get("kind") == "country"]
    out += (np.array([240, 236, 226], np.float32) - out) * (s.lined(borders) * .3 * dry)
    return Image.fromarray(np.clip(out + .5, 0, 255).astype(np.uint8))


def path(z, x, y):
    return land.path("squares", (METHOD, z, x, y), ".webp")


def square(z, x, y):
    """A finished square of the map, from what was fetched before. The names on it are kept beside it."""
    p = path(z, x, y)
    if not p.exists():
        out = io.BytesIO()
        draw(z, x, y).save(out, "WEBP", quality=QUALITY, method=4)
        land.save(land.path("names", (z, x, y), ".json"), json.dumps(names(z, x, y)).encode())
        land.save(p, out.getvalue())
    return p


def squares(tiles, progress):
    """Make every one of these squares, several at once."""
    tiles = sorted(tiles)
    with ThreadPoolExecutor(AT_ONCE) as pool:
        waiting = [pool.submit(square, *t) for t in tiles]
        try:
            for n, w in enumerate(waiting):
                w.result()
                stop.check()
                progress(n + 1, len(tiles))
        except BaseException:
            pool.shutdown(cancel_futures=True)
            raise


def names(z, x, y):
    """Towns and countries in a square: [x, y, name, from which level it shows, whether it's a country, how large it is]."""
    out, n = [], 1 << z
    for _, said, pieces in layers((z, x, y)).get("places", []) if z <= land.CLOSEST else ():
        name, kind = said.get("name:en") or said.get("name"), said.get("kind")
        if kind not in ("country", "locality") or not name or not pieces or not len(pieces[0]):
            continue
        px, py = pieces[0][0]
        if 0 <= px < 1 and 0 <= py < 1:
            out.append([round((x + px) / n, 7), round((y + py) / n, 7), name, said.get("min_zoom", z), kind == "country", said.get("population_rank") or 0])
    return out


def named(tiles, most=500):
    """The names in all of these squares, each once, countries and the largest towns first."""
    found = {}
    for t in sorted(tiles):
        p = land.path("names", t, ".json")
        for x, y, name, first, country, size in json.loads(p.read_text()) if p.exists() else ():
            same = next((o for o in found.setdefault(name, []) if abs(o[0] - x) < .001 and abs(o[1] - y) < .001), None)
            if same:
                same[3] = min(same[3], first)
            else:
                found[name].append([x, y, name, first, country, size])
    return sorted((o for some in found.values() for o in some), key=lambda o: (not o[4], o[3], -o[5], o[2]))[:most]
