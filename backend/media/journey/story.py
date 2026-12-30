"""What goes in the moving map of a trip: its places in order, their photos, how they went, how long each takes, and what's left out and why.

Only photos that were decided for Album or Share go in, and never one the owner said no to. Someone who gets the page can read where each place is
from it, so spots are moved to the middle of a square of about 1 km, unless the owner says otherwise. A place they leave out also
takes away the photos near it that belong to no place, because those would give it away.

Good to know:
- This is the only place where coordinates reach a browser. `blurred` always gives the same square, or many photos would give away more than one. A place
  that's left out takes away photos in no place within 2 km of it.
- There's one stop for each named part, in the order they were first visited. `how` is only what the owner said, and an unknown way is a plain line.
"""
import math
from datetime import timedelta

import numpy as np
from django.db import transaction

from .. import choices, parts, titles
from ..auth import UserError
from ..models import Media, Person, Vote
from . import land, tones

NEAR, PLACE, EXACT = "near", "place", "exact"
# How they went somewhere, if the owner said so. Nothing is ever guessed.
WAYS = ("walk", "bike", "car", "bus", "train", "boat", "plane")
# The size in kilometers of the squares that hide where exactly something was.
BLUR = 1
# Photos in no place that are this close to one that's left out are left out too.
AROUND = 2
# Photos shown at once, and how many get a large copy.
PAGE, LARGE = 3, 90
# How many photos can be looked at in the page. Beyond that there are only numbers.
MOST = 420
# How far apart two photos of a place have to look, as Apple Vision sees them. Shots of one scene are closer than .42.
DIFFERENT = .7
# Seconds: at the start, on the way, for each three photos of a place, and at the end. With many places both go by faster, at most this much.
START, GO, STAY, END, WISH, HURRY = 2.6, 3, 3.4, 5, 60, .4
FPS = 30


# What the owner set

def wishes(trip):
    said = trip.journey or {}
    return {"land": bool(said.get("land")), "near": said.get("near", NEAR), "parts": set(said.get("parts", [])), "media": set(said.get("media", [])),
            "how": {int(k): v for k, v in said.get("how", {}).items()}}


def change(trip, data):
    """Save what the owner changed. Only what's named changes."""
    with transaction.atomic():
        trip.refresh_from_db(fields=["journey"])
        said = dict(trip.journey)
        if "near" in data:
            if data["near"] not in (NEAR, PLACE, EXACT):
                raise UserError("Unknown way to show where it was")
            said["near"] = data["near"]
        if "how" in data:
            part, how = int(data["part"]), data["how"]
            if how not in ("", *WAYS):
                raise UserError("Unknown way to go somewhere")
            said["how"] = {**{k: v for k, v in said.get("how", {}).items() if k != str(part)}, **({str(part): how} if how else {})}
        for key in ("parts", "media"):
            if key in data:
                ids, out = {int(i) for i in data[key]}, bool(data["out"])
                known = set((trip.parts if key == "parts" else trip.media).filter(id__in=ids).values_list("id", flat=True))
                old = set(said.get(key, []))
                said[key] = sorted(old | known if out else old - ids)
        if "spot" in data:
            part = trip.parts.filter(id=int(data["part"])).first()
            if not part:
                raise UserError("That part changed meanwhile. Take another look.")
            part.spot = spot_from(data["spot"])
            part.save(update_fields=["spot"])
        trip.journey = said
        trip.save(update_fields=["journey"])


def spot_from(value):
    if value is None:
        return None
    x, y = (float(v) for v in value)
    if not (math.isfinite(x) and 0 <= y <= 1):
        raise UserError("That isn't a place on the map")
    return [round(land.latitude(y), 6), round((x % 1) * 360 - 180, 6)]


# Where

def blurred(spot, near, km=BLUR):
    """The middle of the square a spot is in. Always the same one, so many photos together don't give away more than one does."""
    lat, lon = spot
    if near == EXACT:
        return round(lat, 5), round(lon, 5)
    step = km / 111.2
    row = math.floor(lat / step)
    lat = (row + .5) * step
    wide = 360 / max(1, math.floor(360 / (step / max(.02, math.cos(math.radians(lat))))))
    return round(lat, 5), round((math.floor(lon / wide) + .5) * wide, 5)


def world(spot):
    return land.across(spot[1]), land.down(spot[0])


def beside(x, other):
    """The same place on the world, on the side of the other that's nearer. So a line over the date line doesn't go all the way around."""
    return x + round(other - x)


# What's in it

class Shot:
    def __init__(self, m, at, spot, lent, choice):
        self.m, self.id, self.at, self.spot, self.lent, self.choice = m, m.id, at, spot, lent, choice


def shots_in(trip, wish):
    """The photos that may go in, in order, each with where it was as far as anybody knows."""
    decided = choices.decided(trip)
    no = set(Vote.objects.filter(media__trip=trip, person__role=Person.OWNER, choice=Vote.REJECT).values_list("media", flat=True))
    known = {s.id: s for s in parts.shots_of(trip)[0]}
    gone = wish["media"] | {i for i, s in known.items() if s.part in wish["parts"]}
    out = []
    for m in parts.usable(trip).select_related("lut"):
        if decided.get(m.id) not in choices.KEPT or m.id in no or m.id in gone or m.part_id in wish["parts"]:
            continue
        s = known.get(m.id)
        spot = s.spot if s else (m.latitude, m.longitude) if m.latitude is not None and m.longitude is not None else None
        lent = bool(s and s.lent)
        if lent and s.lent.id in gone:
            # It was only known from a photo that's left out.
            spot, lent = None, False
        out.append(Shot(m, s.at if s else None, spot, lent, decided[m.id]))
    return sorted(out, key=lambda s: (s.at is None, s.at or 0, s.id)), known


def places_in(trip, wish, shots, known):
    """The named parts that have photos to show, in the order they were visited: [{"part", "shots", "spot"}]. One nobody knows the place of has none."""
    found = {}
    names = {p.id: p for p in trip.parts.exclude(name="")}
    for s in shots:
        if s.m.part_id in names:
            found.setdefault(s.m.part_id, []).append(s)
    out = []
    for part, some in found.items():
        spot = names[part].spot
        if not spot:
            own = [s.spot for s in some if s.spot and not s.lent] or [s.spot for s in some if s.spot]
            # Then from the rest of its photos, but none that the owner took out.
            own = own or [s.spot for s in known.values() if s.part == part and s.spot and not {s.id, s.lent and s.lent.id} & wish["media"] and not (s.lent and s.lent.part in wish["parts"])]
            spot = parts.middle(own) if own else None
        out.append({"part": names[part], "shots": some, "spot": tuple(spot) if spot else None})
    return out


def hidden_from(trip, wish, known):
    """What says whether a spot is near a place that's left out."""
    hidden = [s.spot for s in known.values() if s.spot and s.part in wish["parts"]] + [tuple(p.spot) for p in trip.parts.filter(id__in=wish["parts"]) if p.spot]
    hidden += [s.spot for s in known.values() if s.spot and s.id in wish["media"]]
    if not hidden:
        return lambda spot: False
    return lambda spot: bool((parts.all_apart([spot], hidden) < AROUND).any())


def best(shots, most):
    """The photos that show a place: shared ones before the rest, no two that look alike, from all of the time there, and someone in one of them if there's anyone.

    When what's left only repeats what's there already, it's fewer.
    """
    sets = {}
    for s in sorted(shots, key=lambda s: (s.choice != Vote.SHARE, s.m.kind == Media.VIDEO, not s.m.faces, -(s.m.sharpness or 0))):
        sets.setdefault(s.m.group_id or -s.id, s)
    left, times = list(sets.values()), [s.at for s in shots if s.at]
    long = max((times[-1] - times[0]).total_seconds() if times else 0, 1)
    seen = {s.id: np.frombuffer(s.m.fingerprint, np.float32) for s in left if s.m.fingerprint}
    # Someone first, a shared one if possible. Otherwise it's the first of the best.
    out = [left.pop(next((n for n, s in enumerate(left) if s.m.faces), 0))]

    def new(s):
        """How much it adds to what's chosen already, or nothing for one that repeats it."""
        near = []
        for o in out:
            hours = abs((s.at - o.at).total_seconds()) if s.at and o.at else long
            alike = float(np.linalg.norm(seen[s.id] - seen[o.id])) if s.id in seen and o.id in seen else None
            if alike is not None and alike < DIFFERENT or alike is None and hours < 180:
                return None
            near.append((alike or 1) + .5 * min(1, hours * most / long))
        return min(near)
    while left and len(out) < most:
        worth = [(s.choice == Vote.SHARE, s.m.kind == Media.PHOTO, n, s) for s in left if (n := new(s)) is not None]
        if not worth:
            break
        out.append(max(worth, key=lambda w: (*w[:3], -w[3].id))[3])
        left.remove(out[-1])
    return sorted(out, key=lambda s: (s.at is None, s.at or 0, s.id))


def shown_at_each(places):
    return 12 if places < 3 else 6 if places < 5 else PAGE if places <= 30 else 2 if places <= 60 else 1


def ticks(shots, most=60):
    """[(color, how high)] for the strip: each photo in its own color, as high as what was chosen. A place with very many shows some of them."""
    some = shots if len(shots) <= most else [shots[k * len(shots) // most] for k in range(most)]
    return [(tones.tick(s.m.color), 1 if s.choice == Vote.SHARE else .66) for s in some]


def pages(shots):
    n = -(-len(shots) // PAGE)
    return [shots[len(shots) * k // n:len(shots) * (k + 1) // n] for k in range(n)]


def on_the_way(a, b, loose, near):
    """Where photos were taken between two places, as far as they say so themselves."""
    if not a["shots"][-1].at or not b["shots"][0].at:
        return []
    out = []
    for s in loose:
        if s.at and not s.lent and a["shots"][-1].at < s.at < b["shots"][0].at:
            spot = blurred(s.spot, near)
            if not out or parts.apart(out[-1], spot) > 2 * BLUR:
                out.append(spot)
    return out[::-(-len(out) // 40) or 1]


def curve(points, bent):
    """A smooth line through these points. With only two of them, it's a gentle bow: nobody knows the way they really took."""
    p = np.array(points, float)
    if len(p) == 2:
        t = np.linspace(0, 1, 33)[:, None]
        way = p[1] - p[0]
        # Always bends up, like a throw.
        side = np.array([way[1], -way[0]]) if way[0] >= 0 else np.array([-way[1], way[0]])
        line = p[0] + way * t + side * bent * 4 * t * (1 - t)
    else:
        q, line = np.vstack([2 * p[0] - p[1], p, 2 * p[-1] - p[-2]]), []
        t = np.linspace(0, 1, 9)[:, None]
        for a, b, c, d in zip(q, q[1:], q[2:], q[3:]):
            line.append(.5 * (2 * b + (c - a) * t + (2 * a - 5 * b + 4 * c - d) * t ** 2 + (3 * b - a - 3 * c + d) * t ** 3)[:-1])
        line = np.vstack([*line, p[-1:]])
    return [[round(float(x), 7), round(float(y), 7)] for x, y in line]


def scenes(places):
    """When each thing happens: [{"is", "i", "at", "for"}], in seconds."""
    hurry = max(HURRY, min(1, (WISH - START - END) / sum(GO + STAY * len(p["pages"]) for p in places)))
    said, at = [], 0
    for kind, i, t in [("start", -1, START), *(s for i, p in enumerate(places) for s in (("go", i, GO * hurry), ("stay", i, STAY * hurry * len(p["pages"])))), ("end", len(places) - 1, END)]:
        # Whole frames, so nothing falls between two.
        t = round(t * FPS) / FPS
        said.append({"is": kind, "i": i, "at": round(at, 4), "for": round(t, 4)})
        at += t
    return said


def tell(trip):
    """Everything about the journey except the map and the pictures themselves, with numbers for what's left out."""
    wish = wishes(trip)
    near = wish["near"]
    shots, known = shots_in(trip, wish)
    found = places_in(trip, wish, shots, known)
    placed, nowhere = [p for p in found if p["spot"]], [p for p in found if not p["spot"]]
    hides = hidden_from(trip, wish, known)
    inside = {s.id for p in found for s in p["shots"]}
    loose = [s for s in shots if s.id not in inside and s.spot and not hides(s.spot)]
    lost = len(shots) - len(inside) - len(loose)
    out = {"title": trip.name, "near": near, "places": [], "photos": [], "warm": [], "scenes": [], "counts": {
        "photos": sum(len(p["shots"]) for p in placed) + len(loose), "loose": len(loose), "lost": lost, "nowhere": [{"id": p["part"].id, "name": p["part"].name, "count": len(p["shots"])} for p in nowhere]}}
    if not placed:
        return out
    each, index = shown_at_each(len(placed)), {}

    def photo(s, large):
        """The number of a photo in the page. The app's own number for it stays out of what's sent."""
        if s.id not in index:
            index[s.id] = len(out["photos"])
            out["photos"].append({"media": s.m, "large": False, "day": s.m.taken_at and titles.day_name(s.m.taken_at.date())})
        out["photos"][index[s.id]]["large"] |= large
        return index[s.id]
    x = None
    for p in placed:
        part, some = p["part"], p["shots"]
        by_hand = bool(part.spot)
        spot = blurred(p["spot"], near)
        px, py = world(spot)
        x = px if x is None else beside(px, x)
        # Photos far from the rest of their place are on the map, but don't make it show half a country.
        spots = [spot] + [blurred(s.spot, near) for s in some if s.spot and not by_hand and near != PLACE and parts.apart(s.spot, p["spot"]) < 25]
        reach = max(parts.apart(spot, o) for o in spots)
        large = best(some, each)
        days = sorted({s.m.taken_at.date() for s in some if s.m.taken_at})
        out["places"].append({
            "id": part.id, "name": part.name, "days": days, "count": len(some), "by_hand": by_hand, "how": wish["how"].get(part.id, "") if out["places"] else "",
            "x": round(x, 7), "y": round(py, 7), "z": round(closest(reach, spot[0], near), 3), "ticks": ticks(some),
            "pages": [[photo(s, True) for s in g] for g in pages(large)]})
        p["x"], p["spots"] = x, {s.id: spot if by_hand or near == PLACE or not s.spot else blurred(s.spot, near) for s in some}
    for a, b, pa, pb in zip(out["places"], out["places"][1:], placed, placed[1:]):
        way, last = [], a["x"]
        for spot in on_the_way(pa, pb, loose, near):
            wx, wy = world(spot)
            last = beside(wx, last)
            way.append((last, wy))
        if way and abs(beside(b["x"], last) - b["x"]) > .5:
            way = []
        b["line"], b["known"] = curve([(a["x"], a["y"]), *way, (b["x"], b["y"])], .28 if b["how"] == "plane" else .12), bool(way)

    # Where photos were, together when they were in the same spot. In the order they were taken, so the map gets warm along the way.
    warm = {}
    for i, p in enumerate(placed):
        for s in p["shots"]:
            warm.setdefault((i, p["spots"][s.id]), []).append(s)
    for s in loose:
        # It shows along with the place they went to next.
        i = next((i for i, p in enumerate(placed) if s.at and p["shots"][0].at and p["shots"][0].at > s.at), len(placed) - 1)
        warm.setdefault((i, blurred(s.spot, near)), []).append(s)
    left = MOST - len(out["photos"])
    small = [s for some in warm.values() for s in some if s.id not in index]
    keep = {s.id for s in (small if len(small) <= left else [small[k * len(small) // left] for k in range(left)])}
    for (i, spot), some in sorted(warm.items(), key=lambda w: w[0][0]):
        wx, wy = world(spot)
        out["warm"].append([round(beside(wx, placed[i]["x"]), 7), round(wy, 7), len(some), i, [photo(s, False) for s in some if s.id in index or s.id in keep]])
    everything = [(p["x"], p["y"]) for p in out["places"]] + [(q[0], q[1]) for p in out["places"] for q in p.get("line", [])]
    out["whole"] = [[float(v) for v in f(everything, 0)] for f in (np.min, np.max)]
    out["scenes"] = scenes(out["places"])
    out["seconds"] = round(out["scenes"][-1]["at"] + END, 4)
    days = sorted({s.m.taken_at.date() for s in shots if s.m.taken_at})
    # The year is in the dates of the trip already.
    year = f" {days[-1].year}" if days and days[0].year == days[-1].year else None
    for p in out["places"]:
        p["when"] = titles.days_in_short(p.pop("days"))
        p["when"] = p["when"].removesuffix(year) if year else p["when"]
    total = sum(p["count"] for p in out["places"])
    out["count"] = ", ".join(([f"{len(placed)} places"] if len(placed) > 1 else []) + [f"{total:,} {'photo' if total == 1 else 'photos'}"])
    out["dates"] = titles.days_in_short(days) if len(days) < 4 or (days[-1] - days[0]).days == len(days) - 1 else span_of(days[0], days[-1])
    return out


def span_of(first, last):
    """From the first to the last day, also when there were days without photos in between."""
    days = [first + timedelta(days=k) for k in range((last - first).days + 1)]
    return titles.days_in_short(days)


# The camera, as `stage.js` moves it: a middle, how close it is as web maps count it, and how far down the picture that middle is

def closest(reach, lat, near):
    """How close a place may be shown, so all of it is in the picture. Exact spots are worth a closer look."""
    return min(13 if near == EXACT else 11.9, math.log2(300 / land.share(max(1, reach * 2.4), lat) / 256))


def whole(told, w, h):
    (x0, y0), (x1, y1) = told["whole"]
    return (x0 + x1) / 2, (y0 + y1) / 2, min(9, math.log2(min(w * .76 / max(x1 - x0, 1e-9), h * .5 / max(y1 - y0, 1e-9)) / 256)), .5


def at_place(p, w, h):
    return p["x"], p["y"], min(p["z"], min(11.9, max(10.6, 11 + math.log2(min(w, h * 1.1) / 390))) + (1 if p["z"] > 11.9 else 0)), .8 if h < 420 else .84


def between(a, b, e, dip, level):
    x, y, z, d = (p + (q - p) * e for p, q in zip(a, b))
    return x, y, z - dip, d + (.5 - d) * level


def eased(u):
    return 4 * u ** 3 if u < .5 else 1 - (2 - 2 * u) ** 3 / 2


# What it's looked at in: the two videos, a phone and a Mac, with how many pixels each point has.
FRAMES = ((360, 640, 3), (640, 360, 3), (390, 480, 3), (1100, 760, 2))
# How many squares of the map a page can hold, at about 10 KB each.
SQUARES = 1600


def views_of(told, w, h):
    """What the camera sees along the way in a picture of this size, as (where it is, whether it rests there)."""
    before = whole(told, w, h)
    yield before, True
    for i, p in enumerate(told["places"]):
        view, dip = at_place(p, w, h), 0
        if i:
            far = math.hypot(view[0] - before[0], view[1] - before[1])
            dip = max(0, (before[2] + view[2]) / 2 - math.log2(min(w, h) * .55 / max(far, 1e-9) / 256))
        for k in range(1, 24):
            yield between(before, view, eased(k / 24), dip * math.sin(math.pi * k / 24) ** .75, math.sin(math.pi * k / 24) ** .6 if i else 0), False
        yield view, True
        before = view


def tiles_for(told, most=SQUARES):
    """The squares of the map that show along the way: {(z, x, y)}. With too many places it's less sharp, mostly while it moves.

    The world from far away is always there, so nothing is ever blank.
    """
    need = {(z, x, y) for z in range(3) for x in range(1 << z) for y in range(1 << z)}
    seen = [(view, rests, w, h, z_of(view, dots)) for w, h, dots in FRAMES for view, rests in views_of(told, w, h)] if told["places"] else []
    # The most needed first: something for everywhere, then where it rests, then the way.
    for resting, sharper in ((None, -2), (True, 0), (False, -1), (True, .6), (False, 0), (False, .6)):
        more = set(need)
        for view, rests, w, h, level in seen:
            if resting is None or rests == resting:
                more |= under(view, w, h, math.floor(level + sharper))
        if len(more) > most and resting is not None:
            break
        need = more
    return need


def z_of(view, dots):
    """The level of squares that's as sharp as the screen. They're 512 pixels, and the camera counts by 256."""
    return view[2] - 1 + math.log2(dots)


def under(view, w, h, level):
    (x, y, z, d), level = view, min(land.CLOSEST, max(3, level))
    n, scale = 1 << level, 256 * 2 ** z
    return {(level, i % n, j) for j in range(max(0, math.floor((y - h * d / scale) * n)), min(n - 1, math.floor((y + h * (1 - d) / scale) * n)) + 1)
            for i in range(math.floor((x - w / 2 / scale) * n), math.floor((x + w / 2 / scale) * n) + 1)}
