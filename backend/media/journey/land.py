"""Gets what a map is drawn from: OpenStreetMap by way of Protomaps, and the height of the land.

Apple's maps are only for looking at, so what the owner keeps and sends is drawn from these. Nothing is fetched before the owner asks for it.
Whole areas are asked for and never one spot, so the servers learn which region a trip was in and nothing about its photos. Everything stays
in `data/cache/journey` under names that say nothing.

Good to know:
- OpenStreetMap is one file by Protomaps, of which `Planet` reads only some squares, like `pmtiles extract`. The heights are Terrain Tiles on AWS. Both
  need their credit: "OpenStreetMap" in a corner all the time, its address in the page and at the end of the video, and the list of height sources in the
  page.
- Nothing is fetched before `Trip.journey["land"]`, and never less than a square of level 11 (`AREA`), so nobody learns a spot.
- The towns to look up a name in are a list from GeoNames that's searched here. Some of its places are far off, so the owner always confirms on the map.
  Don't use Nominatim for names, its rules don't allow it here.
"""
import gzip
import hmac
import http.client
import json
import threading
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from io import BytesIO
from urllib.parse import urlsplit

import numpy as np
from django.conf import settings

from .. import files, stop
from ..auth import UserError

BUILDS, PLANET = "https://build-metadata.protomaps.dev/builds.json", "https://build.protomaps.com/"
HEIGHTS = "https://s3.amazonaws.com/elevation-tiles-prod/terrarium/"
TOWNS = "https://download.geonames.org/export/dump/cities500.zip"
WHO = "TripSorter/1.0 (one trip's own map, kept on this computer)"
# Nothing smaller than one of these squares is ever asked for: about 15 km across in Europe and 20 km at the equator.
AREA = 11
# The closest squares there are, for the map and for the heights.
CLOSEST, HIGHEST = 13, 12
# Levels that mostly show while the map moves.
PASSED = (9, 10)
# The bottom of the sea is only known this well, and the closest heights leave it out. So its shape always comes from here.
DEEP = 8
# Days that something nobody used stays.
KEEP = 90
AT_ONCE, PATIENCE = 8, 25
# Pieces of the planet closer together than this are fetched as one.
GAP = 64 << 10
OFFLINE = "The map couldn't be fetched. Check the connection and try again."


def folder():
    return settings.CACHE_DIR / "journey"


def path(kind, name, ending=""):
    """Where something is kept. Named with the app's secret, so the name doesn't say where a trip was."""
    return folder() / kind / (hmac.digest(settings.SECRET_KEY.encode(), f"{kind} {name}".encode(), "sha256").hex()[:32] + ending)


def save(p, data):
    p.parent.mkdir(parents=True, exist_ok=True)
    part = p.with_name(f".{p.name}.part")
    part.write_bytes(data)
    part.replace(p)


def tidy():
    """Forget maps nobody used for a while, and what an interruption left."""
    for p in folder().glob("*/*"):
        try:
            if p.name.endswith(".part") or time.time() - p.stat().st_mtime > KEEP * 86400:
                p.unlink()
        except OSError:
            pass


lines = threading.local()


def ask(url, headers):
    """One answer over a connection that stays open, because there are hundreds of small ones. Returns its status and what it holds."""
    where = urlsplit(url)
    known = lines.__dict__.setdefault("open", {})
    line = known.get(where.netloc) or http.client.HTTPSConnection(where.netloc, timeout=PATIENCE)
    try:
        line.request("GET", where.path, headers=headers)
        r = line.getresponse()
        known[where.netloc], data = line, r.read()
        return r.status, data
    except BaseException:
        known.pop(where.netloc, None)
        line.close()
        raise


def get(url, start=None, length=None):
    """What's at an address, or part of it. Nothing if there's nothing there."""
    headers = {"User-Agent": WHO, **({} if start is None else {"Range": f"bytes={start}-{start + length - 1}"})}
    for last in (False, False, True):
        try:
            status, data = ask(url, headers)
        except (OSError, http.client.HTTPException) as e:
            if last:
                raise UserError(OFFLINE) from e
        else:
            if status in (403, 404):
                return None
            if status == (200 if start is None else 206) and length in (None, len(data)):
                return data
            if last or status < 500 and status != 429:
                raise UserError(f"The map's server answered with a problem ({status}). Try again later.")
        time.sleep(1)


def fetch(jobs, done=lambda: None):
    """Run many downloads side by side. Stopping doesn't wait for the ones under way."""
    pool = ThreadPoolExecutor(AT_ONCE)
    try:
        for f in [pool.submit(*job) for job in jobs]:
            with stop.Cut():
                f.result()
            done()
    finally:
        pool.shutdown(wait=False, cancel_futures=True)


# The planet: one file on a server that says at its start where each square is.

def numbers(data):
    """The whole numbers in some bytes, 7 bits to each byte, the way map data stores them."""
    b = np.frombuffer(data, np.uint8)
    ends = np.flatnonzero(b < 128)
    if not len(ends):
        return np.zeros(0, np.int64)
    b = b[:ends[-1] + 1]
    starts = np.concatenate(([0], ends[:-1] + 1))
    shift = (np.arange(len(b)) - np.repeat(starts, ends - starts + 1)) * 7
    return np.add.reduceat((b & 127).astype(np.int64) << shift, starts)


def tile_id(z, x, y):
    """The number of a square: along a curve that keeps neighbors together, after all the squares of the levels above."""
    n, d = 1 << z, 0
    s = n >> 1
    while s:
        rx, ry = int(bool(x & s)), int(bool(y & s))
        d += s * s * ((3 * rx) ^ ry)
        if not ry:
            if rx:
                x, y = n - 1 - x, n - 1 - y
            x, y = y, x
        s >>= 1
    return ((1 << (2 * z)) - 1) // 3 + d


class Planet:
    """The latest map of the world, of which only some squares are read."""

    def __init__(self):
        builds = get(BUILDS)
        try:
            self.url = PLANET + max(b["key"] for b in json.loads(builds) if b["version"].startswith("4."))
        except (TypeError, ValueError, KeyError) as e:
            raise UserError("The map's server has no map this app can read. Try again later.") from e
        head = get(self.url, 0, 16384)
        if not head or head[:8] != b"PMTiles\x03" or head[97] != 2 or head[98] != 2:
            raise UserError("The map's server has no map this app can read. Try again later.")
        root, length, _, _, self.leaves, _, self.data = (int.from_bytes(head[8 + 8 * i:16 + 8 * i], "little") for i in range(7))
        self.root = self.entries(head[root:root + length])

    @staticmethod
    def entries(data):
        v = numbers(gzip.decompress(data))
        n = int(v[0])
        ids, runs, lengths, offsets = np.cumsum(v[1:n + 1]), v[n + 1:2 * n + 1], v[2 * n + 1:3 * n + 1], v[3 * n + 1:4 * n + 1] - 1
        # A 0 means it's right behind the one before.
        for i in np.flatnonzero(offsets < 0):
            offsets[i] = offsets[i - 1] + lengths[i - 1]
        return ids, runs, lengths, offsets

    @lru_cache(256)
    def leaf(self, offset, length):
        return self.entries(get(self.url, self.leaves + offset, length))

    def find(self, z, x, y):
        """Where in the file a square is, as (start, length), or None for one that's empty."""
        wanted, at = tile_id(z, x, y), self.root
        for _ in range(4):
            ids, runs, lengths, offsets = at
            i = int(np.searchsorted(ids, wanted, "right")) - 1
            if i < 0:
                return None
            if runs[i]:
                return (int(offsets[i]), int(lengths[i])) if wanted < ids[i] + runs[i] else None
            at = self.leaf(int(offsets[i]), int(lengths[i]))
        return None

    def squares(self, tiles, done):
        """Read these squares, neighbors together, and keep each."""
        places = {}
        with stop.Cut():
            for t in tiles:
                places.setdefault(self.find(*t), []).append(t)
        for t in places.pop(None, []):
            save(path("map", t), b"")
            done()
        runs = []
        for (start, length), some in sorted(places.items()):
            if runs and start - runs[-1][1] < GAP and start + length - runs[-1][0] < 8 << 20:
                runs[-1][1] = max(runs[-1][1], start + length)
                runs[-1][2].append((start, length, some))
            else:
                runs.append([start, start + length, [(start, length, some)]])

        def read(start, end, inside):
            data = get(self.url, self.data + start, end - start)
            if data is None:
                raise UserError("The map's server has no map this app can read. Try again later.")
            for at, length, some in inside:
                for t in some:
                    save(path("map", t), data[at - start:at - start + length])
        fetch([(read, *r) for r in runs], done)


def height(z, x, y):
    data = get(f"{HEIGHTS}{z}/{x}/{y}.png")
    save(path("heights", (z, x, y)), data or b"")


# What a picture of the map needs

def around(z, x, y, closest):
    """The square itself, or for a close one all that share its area, so nobody learns which of them it was."""
    z, x, y = (z, x, y) if z <= closest else (closest, x >> (z - closest), y >> (z - closest))
    if z <= AREA:
        return [(z, x, y)]
    k = z - AREA
    return [(z, i, j) for i in range(x >> k << k, (x >> k << k) + (1 << k)) for j in range(y >> k << k, (y >> k << k) + (1 << k))]


def heights_for(z, x, y):
    """The squares of heights under one of ours, which is as large as four of them. One is enough from far away, and for what's only passed on the way."""
    if z < 3 or z in PASSED:
        return z, around(z, x, y, HIGHEST)
    if z >= HIGHEST:
        return HIGHEST, around(z, x, y, HIGHEST)
    return z + 1, [t for i in (0, 1) for j in (0, 1) for t in around(z + 1, 2 * x + i, 2 * y + j, HIGHEST)]


def depths_for(z, x, y):
    """The squares that say how deep the sea is under one of ours, with the ones next to it, because their shapes are soft."""
    if z < DEEP:
        return []
    n, i, j = 1 << DEEP, x >> (z - DEEP), y >> (z - DEEP)
    return [(DEEP, (i + a) % n, j + b) for a in (-1, 0, 1) for b in (-1, 0, 1) if 0 <= j + b < n]


def collect(tiles, progress):
    """Fetch what these squares of the map are drawn from, unless it's here already."""
    maps = {t for z, x, y in tiles for t in around(z, x, y, CLOSEST)}
    heights = {t for tile in tiles for t in (*heights_for(*tile)[1], *depths_for(*tile))}
    maps, heights = ([t for t in sorted(some) if not path(kind, t).exists()] for kind, some in (("map", maps), ("heights", heights)))
    total, count = len(maps) + len(heights), 0

    def done():
        nonlocal count
        count += 1
        progress(min(count, total), total)
    progress(0, total)
    if maps:
        with stop.Cut():
            planet = Planet()
        planet.squares(maps, done)
    fetch([(height, *t) for t in heights], done)
    progress(total, total)


def read(kind, tile):
    """What was fetched for a square. Nothing for an empty one, or one that isn't here."""
    p = path(kind, tile)
    try:
        data = p.read_bytes()
    except FileNotFoundError:
        return None
    if time.time() - p.stat().st_mtime > 86400:
        # Used again, so it stays.
        p.touch()
    return data


# Towns, to say where a place was by its name. The whole list is fetched, so nobody hears what's looked for.

def towns():
    p = path("towns", "all")
    if not p.exists():
        data = get(TOWNS)
        if not data:
            raise UserError("The list of towns couldn't be fetched. You can still move the map to the place.")
        with zipfile.ZipFile(BytesIO(data)) as z:
            save(p, z.read("cities500.txt"))
    p.touch()
    return listed(p)


@lru_cache(1)
def listed(p):
    """[(name to compare, other names, name, country, how many live there, latitude, longitude)]"""
    rows = (line.split("\t") for line in p.read_text().splitlines())
    return [(files.same(r[1]), files.same(f",{r[2]},{r[3]},"), r[1], r[8], int(r[14] or 0), float(r[4]), float(r[5])) for r in rows if len(r) > 14]


def search(name, most=6):
    """Towns with this name, the best first."""
    wanted = " ".join(files.same(name).split())
    if len(wanted) < 2:
        return []
    town, _, land = (part.strip() for part in wanted.partition(","))
    found = []
    for own, others, shown, country, people, lat, lon in towns():
        if land and files.same(country) != land:
            continue
        rank = 0 if own == town else 1 if f",{town}," in others else 2 if own.startswith(town) else 3 if f" {town}" in own else None
        if rank is not None:
            # A large town that nearly has the name is meant more often than a hamlet that has it.
            found.append((rank - min(6, len(str(people))) * .45, -people, shown, country, lat, lon))
    return [{"name": shown, "country": country, "spot": [lat, lon]} for _, _, shown, country, lat, lon in sorted(found)[:most]]


# The world as a square from 0 to 1, as web maps see it

def across(lon):
    return (lon + 180) / 360


def down(lat):
    r = np.radians(np.clip(lat, -85.05, 85.05))
    return float((1 - np.arcsinh(np.tan(r)) / np.pi) / 2)


def latitude(y):
    return float(np.degrees(np.arctan(np.sinh(np.pi * (1 - 2 * y)))))


def share(km, lat):
    """How much of the world's width this many kilometers are at a latitude."""
    return km / (40075 * max(.09, float(np.cos(np.radians(lat)))))
