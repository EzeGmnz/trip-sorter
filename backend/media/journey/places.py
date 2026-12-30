"""Finds a place by its name, in lists from GeoNames that are kept on this computer, so nobody hears what's looked for.

There's one list of every town in the world with 500 people or more, and one for each country with everything that has a name: villages, dunes, gardens, mountains.
The second is only fetched for the countries a trip was in (`countries_of`), so GeoNames learns that much and no more.

Good to know:
- People spell places the way they heard them. `sound` leaves out vowels and doubled letters, so "Syntra" and "Lissabon" are the same as "Sintra" and "Lisbon". What's
  only alike that way comes after what's spelled the same.
- Words like "desert" are left out in a second try, because "Sintra old town" isn't anything's name.
- A hamlet can have the same name as the famous place. That one has many other names, in more languages, which counts like people who live there (`fame`).
- Lists are kept as lines of text and only looked through, because all their words as Python objects would take several hundred MB. Raise `METHOD` after changing what's in a line.
- A list that can't be fetched is left out, and tried again the next time.
"""
import io
import math
import re
import unicodedata
import zipfile
from collections import Counter
from difflib import SequenceMatcher
from functools import lru_cache

import numpy as np

from ..auth import UserError
from . import land

METHOD = 1
DUMP = "https://download.geonames.org/export/dump/"
EVERY = "all"
# What people add to a name, in the languages of this app's owners and the ones signs are in.
EXTRA = set("the of in at old new town city village medina desert desierto dunes dunas dune sahara beach playa plage mountain mountains montanas valley valle gorge gorges garden gardens jardin jardins"
            " market souk souks airport hotel riad ruins castle palace mosque museum park national lake river island".split())
# Hotels, houses, farms and the like would bury what's looked for.
LEFT_OUT = {"HTL", "HTLA", "GHSE", "BLDG", "FRM", "SCH", "HSE", "SHRN", "TMB"}
# These count without another name too.
SIGHTS = {"MSQE", "MUS", "PAL", "CSTL", "RUIN", "ANS", "GDN", "MKT", "SQR", "MNMT", "HSTS", "CH", "TMPL", "OBPT", "PRK", "BCH", "ERG", "DSRT", "DUNE", "FLLS", "PK", "MTS"}
# How alike a name has to be that sounds the same. More so when there's little to hear, as in "Oslo".
CLOSE, CLOSER = .6, .75


def plain(name):
    """A name without capitals, accents or signs."""
    name = "".join(c for c in unicodedata.normalize("NFKD", name) if not unicodedata.combining(c)).casefold()
    return " ".join(re.sub(r"[^\w]+", " ", name.replace("'", "").replace("’", "")).split())


def sound(name):
    """What's left of a name when it's written the way it's heard. Nothing for one in letters this doesn't know."""
    s = plain(name).replace(" ", "")
    if not re.fullmatch(r"[a-z0-9]+", s):
        return ""
    for a, b in (("ph", "f"), ("ch", "x"), ("sh", "x"), ("ck", "k"), ("qu", "k"), ("c", "k"), ("q", "k"), ("z", "s")):
        s = s.replace(a, b)
    s = re.sub(r"[aeiouywh]", "", s)
    return re.sub(r"(.)\1+", r"\1", s)


def line_of(r, country):
    """One place, with everything it can be found by before the tab: names between commas, and sounds between semicolons."""
    names = list(dict.fromkeys(filter(None, map(plain, (r[1], r[2], *r[3].split(","))))))
    sounds = dict.fromkeys(filter(None, map(sound, names)))
    others = len(set(filter(None, r[3].split(","))))
    return "\t".join((f",{','.join(names)},", f";{';'.join(sounds)};", r[1], country or r[8], r[14] or "0", str(others), r[4], r[5], r[7]))


def wanted(r, country):
    if len(r) < 15:
        return False
    # In a country's own list, something without another name is a hill or a well that nobody looks for.
    return not country or r[6] == "P" or (r[6] in "TLHVS" and r[7] not in LEFT_OUT and (bool(r[3]) or r[7] in SIGHTS))


def fetched(which):
    """The lines of one list. Everything in it is kept, so it's only fetched once."""
    p = land.path("places", f"{which} {METHOD}")
    if not p.exists():
        country, old = "" if which == EVERY else which, land.path("towns", "all")
        if not country and old.exists():
            # From before there were lists of countries.
            raw = io.StringIO(old.read_text())
        else:
            data = land.get(land.TOWNS if not country else f"{DUMP}{country}.zip")
            if not data:
                raise UserError("The list of places couldn't be fetched. You can still move the map to the place.")
            raw = io.TextIOWrapper(zipfile.ZipFile(io.BytesIO(data)).open("cities500.txt" if not country else f"{country}.txt"), "utf-8")
        rows = (line.rstrip("\n").split("\t") for line in raw)
        land.save(p, "\n".join(line_of(r, country) for r in rows if wanted(r, country)).encode())
        old.unlink(missing_ok=True) if not country else None
    p.touch()
    return lines(p)


@lru_cache(4)
def lines(p):
    return p.read_text().split("\n")


def every_country():
    """{name or code: code}"""
    p = land.path("places", "countries")
    if not p.exists():
        land.save(p, land.get(f"{DUMP}countryInfo.txt") or b"")
    rows = (line.split("\t") for line in p.read_text().splitlines() if not line.startswith("#"))
    return {plain(name): r[0] for r in rows if len(r) > 4 for name in (r[4], r[0])}


def country_name(code):
    try:
        return next((r[4] for r in (line.split("\t") for line in land.path("places", "countries").read_text().splitlines()) if r[0] == code and len(r) > 4), code)
    except OSError:
        return code


@lru_cache(1)
def grid(p):
    """Where the larger towns are, to say what a place is near: (their names, [latitude, longitude], country)."""
    rows = [r for r in (line.split("\t") for line in lines(p)) if int(r[4]) >= 5000 and r[8] != "PPLX"]
    return [r[2] for r in rows], np.array([[float(r[6]), float(r[7])] for r in rows]).reshape(-1, 2), [r[3] for r in rows]


def nearest(spot, not_called=""):
    """(name, country, km) of the closest larger town, or nothing."""
    names, at, lands = grid(land.path("places", f"{EVERY} {METHOD}"))
    if not names:
        return None
    lat, lon = spot
    away = np.hypot(at[:, 0] - lat, ((at[:, 1] - lon + 180) % 360 - 180) * math.cos(math.radians(lat))) * 111
    for i in np.argsort(away)[:3]:
        if names[i] != not_called and away[i] > .1 or not not_called:
            return names[i], lands[i], float(away[i])
    return None


def countries_of(name, spots=(), known=()):
    """The one or two countries a trip was in: by its own name, by where its photos were, or by the names of its parts."""
    try:
        codes, called = every_country(), f" {plain(name)} "
        said = [code for country, code in codes.items() if len(country) > 3 and f" {country} " in called]
        if not said:
            fetched(EVERY)
            said = [found[1] for found in map(nearest, spots) if found and found[2] < 150]
        if not said:
            # One is enough, because a part can have a name that's a town somewhere else. The largest is the one that's meant.
            sure = [found for found in (next(iter(search(part, 1)), None) for part in known) if found and found["sure"]]
            said = [max(sure, key=lambda f: f["people"])["country"]] if sure else []
        return [code for code, _ in Counter(said).most_common(2)]
    except UserError:
        return []


def search(name, most=6, countries=()):
    """Places with this name, the best first, as [{"name", "country", "spot", "near", "people", "sure"}]. Ones in the countries of the trip come before others."""
    town, _, land_said = (part.strip() for part in name.partition(","))
    town = plain(town)
    if len(town) < 2:
        return []
    only = None
    if land_said:
        try:
            only = every_country().get(plain(land_said), land_said.upper())
        except UserError:
            only = land_said.upper()
        countries = [only] if re.fullmatch("[A-Z]{2}", only) else []
    short = " ".join(w for w in town.split() if w not in EXTRA)
    tries = [(town, 0)] + ([(short, .5)] if len(short) > 2 and short != town else [])
    found = {}
    for which in (EVERY, *countries):
        try:
            some = fetched(which)
        except UserError:
            if which == EVERY:
                raise
            continue
        for words, extra in tries:
            for score, called, heard, r in matches(some, words):
                if only and r[3] != only:
                    continue
                key = plain(r[2]), round(float(r[6]), 1), round(float(r[7]), 1)
                score = score + extra + (0 if not countries or r[3] in countries else 3 if heard else 1.5), -int(r[4]), r[2]
                if key not in found or score < found[key][0]:
                    found[key] = score, called, r
    best = sorted(found.values(), key=lambda f: f[0])[:most]
    # Next to a good one, those that are only a little alike are in the way.
    best = [f for f in best if f[0][0] <= max(best[0][0][0], 0) + .9]
    out = []
    for (score, *_), called, r in best:
        spot, people = [float(r[6]), float(r[7])], int(r[4])
        near = nearest(spot, r[2]) if people < 50000 else None
        # What it's listed as can be a name nobody uses.
        shown = r[2] if sound(called) == sound(r[2]) and SequenceMatcher(None, called, plain(r[2])).ratio() > .9 or called in plain(r[2]) else f"{called.title()} ({r[2]})"
        out.append({"name": shown, "country": r[3], "spot": spot, "near": near[0] if near and near[2] < 200 and near[1] == r[3] else "", "people": people, "sure": score < 0 and called == town})
    return out


def matches(some, words):
    """(how good, the name that fits, if it only sounds like it, the place) for each that has this name, or one that starts with it, has it inside or sounds like it. Less is better."""
    heard = sound(words)
    heard, close = heard if len(heard) > 1 else "", CLOSE if len(heard) > 2 else CLOSER
    same, starts, inside, like = f",{words},", f",{words}", f" {words}", f";{heard};"
    for line in some:
        if words not in line and not (heard and like in line):
            continue
        r = line.split("\t")
        names, called, best = r[0], words, None
        if names.startswith(same):
            rank = 0
        elif same in names:
            rank = 1
        elif names.startswith(starts):
            rank, called = 2, plain(r[2])
        elif heard and like in r[1] and (most := max((SequenceMatcher(None, words, n).ratio(), n) for n in names.strip(",").split(",") if sound(n) == heard))[0] >= close:
            rank, called = 1 + 3 * (1 - most[0]), most[1]
            best = called
        elif inside in names.partition(",")[2].partition(",")[0]:
            rank, called = 3, plain(r[2])
        else:
            continue
        # A large or famous place that nearly has the name is meant more often than a hamlet that has it.
        fame = max(min(6, len(r[4])), min(6, int(r[5]) / 2))
        yield rank - fame * .45, called, called == best, r
