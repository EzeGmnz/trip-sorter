"""Shows the owner where the parts of a trip and its photos are.

The Swift helper asks Apple for a map of the area and draws it. The browser only gets that picture and where the pins are on it, in
pixels, never coordinates. Nothing is asked for before the owner has asked for parts.

Good to know:
- Maps are kept in `data/cache/maps` for 30 days, named so the name says nothing.
- Apple's snapshots show at most about 178 degrees of longitude, and macOS counts their points from the bottom. The helper turns that around and answers
  nothing for a pin that doesn't fit.
- They're never in what's exported: nobody could confirm that's allowed. `journey/` draws its own.
"""
import hmac
import json
import threading
import time
from collections import Counter

from django.conf import settings

from . import helper, parts
from .auth import UserError

# Pins closer than this, in pixels, are one that says how many it stands for. A finger needs the room.
APART, DOTS_APART = 44, 26
# How long a map is kept, in days. One that's nearly empty may have been drawn without a connection, so it's kept for minutes.
KEEP, KEEP_EMPTY = 30, 10
EMPTY = .03
DRAWING = threading.Lock()


def folder():
    return settings.CACHE_DIR / "maps"


def path(trip, key):
    return folder() / f"{trip.id}-{key}.jpg"


def fresh(picture, size):
    try:
        s = picture.stat()
    except OSError:
        return False
    # A pixel of the map is four on a Mac's screen.
    almost_empty = s.st_size < EMPTY * size[0] * size[1] * 4
    return time.time() - s.st_mtime < (KEEP_EMPTY * 60 if almost_empty else KEEP * 86400)


def draw(trip, spots, width):
    """{key, w, h} of a map with these places on it, and where each is on it. Nothing for one that doesn't fit."""
    width = parts.between(280, round(width / 40) * 40, 1000)
    size = width, round(width * (.75 if width < 560 else .5))
    lines = [f"{lat:.6f}\t{lon:.6f}" for lat, lon in spots]
    # Named with the app's secret, so the name doesn't say where it is.
    key = hmac.digest(settings.SECRET_KEY.encode(), "\n".join([f"{size}", *lines]).encode(), "sha256").hex()[:32]
    picture = path(trip, key)
    pins = picture.with_suffix(".json")
    with DRAWING:
        if not fresh(picture, size) or not pins.exists():
            folder().mkdir(exist_ok=True)
            for old in folder().iterdir():
                if time.time() - old.stat().st_mtime > KEEP * 86400:
                    old.unlink(missing_ok=True)
            pins.write_text(json.dumps(helper.run("map", picture, *size, lines=lines)[-1]["pins"]))
        return {"key": key, "w": size[0], "h": size[1]}, json.loads(pins.read_text())


def together(pins, near):
    """Pins that would cover each other become one, where the one that stands for the most photos was."""
    out = []
    for pin in sorted(pins, key=lambda p: -p["count"]):
        other = next((o for o in out if max(abs(o["x"] - pin["x"]), abs(o["y"] - pin["y"])) < near), None)
        if other:
            other["count"] += pin["count"]
            other["lent"] += pin["lent"]
            other["parts"] += [p for p in pin["parts"] if p not in other["parts"]]
        else:
            out.append(pin)
    return out


def answer(trip, places, width, near, **more):
    """The map with a pin for each (spot, parts, photos, how many of those borrowed their place)."""
    if not places:
        return {"map": None, "pins": [], **more}
    drawn, at = draw(trip, [p[0] for p in places], width)
    pins = [{"x": round(xy[0], 1), "y": round(xy[1], 1), "parts": ids, "count": count, "lent": lent} for (_, ids, count, lent), xy in zip(places, at) if xy]
    return {"map": drawn, "pins": together(pins, near), "outside": len(places) - len(pins), **more}


def allowed(trip):
    if not trip.find_parts:
        raise UserError("Find the parts of the trip first. Until then, nothing about its places is sent to Apple.")


def counted(shots):
    """What the photos know about where they were: their own place, one they borrowed, or none."""
    return {"own": sum(1 for s in shots if s.spot and not s.lent), "lent": sum(1 for s in shots if s.lent), "none": sum(1 for s in shots if not s.spot)}


def of_parts(trip, width, only=()):
    """One pin for each part, in the middle of its photos. Parts without any place are named, so nobody looks for them on the map."""
    allowed(trip)
    inside = {}
    for s in parts.shots_of(trip)[0]:
        if s.part and (not only or s.part in only):
            inside.setdefault(s.part, []).append(s)
    places, nowhere = [], []
    for part, shots in inside.items():
        own = [s for s in shots if s.spot and not s.lent]
        placed = own or [s for s in shots if s.spot]
        if placed:
            places.append((parts.middle(parts.spots_of(placed)), [part], len(shots), 0 if own else len(shots)))
        else:
            nowhere.append(part)
    return answer(trip, places, width, APART, nowhere=nowhere)


def of_part(trip, part, width):
    """Where each photo of a part was."""
    allowed(trip)
    shots = [s for s in parts.shots_of(trip)[0] if s.part == part]
    # To about 10 m, which is as exact as a phone is.
    seen = Counter((round(s.spot[0], 4), round(s.spot[1], 4), bool(s.lent)) for s in shots if s.spot)
    places = [((lat, lon), [], n, n if lent else 0) for (lat, lon, lent), n in seen.items()]
    return answer(trip, places, width, DOTS_APART, **counted(shots))


def of_photo(trip, media, width):
    """Where one photo was. A borrowed place says from how many minutes away."""
    if not trip.find_parts:
        return {"map": None, "pins": [], "off": True}
    shot = next((s for s in parts.shots_of(trip)[0] if s.id == media), None)
    if not shot or not shot.spot:
        return {"map": None, "pins": [], "minutes": None}
    minutes = shot.lent and round(abs(shot.lent.at - shot.at).total_seconds() / 60)
    return answer(trip, [(shot.spot, [], 1, int(bool(shot.lent)))], width, APART, minutes=minutes)
