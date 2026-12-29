"""Splits a trip into parts, like Sintra: the photos of one place or activity, over several days or a few hours of one.

Nothing starts until the owner asks. Photos are grouped on this Mac. Only the middle of each place, rounded to about 100 m, goes to
Apple, to ask what it's called. A part without a name is a suggestion. What the owner changes stays, and a part never makes a choice.
"""
import math
from collections import Counter
from datetime import timedelta

from django.db import transaction
from django.db.models import Count

from . import choices, helper
from .auth import UserError
from .models import Job, Media, Part, Trip

# Kilometers between photos of the same place. Places with one name become one part, so this can be small.
REACH = 3
# A camera without GPS was where the phone was, if both took a photo within this time.
BORROW = timedelta(minutes=45)
# Without any place, a break this long starts something else.
PAUSE = timedelta(hours=3)
# Fewer photos than this were most likely taken on the way.
ENOUGH = 3
# Apple only answers so many questions a minute.
MOST = 40
LONGEST = 80


class Shot:
    """What matters about a photo here. `spot` is where it was, its own or borrowed."""

    def __init__(self, id, at, latitude, longitude, part, fixed):
        self.id, self.at, self.part, self.fixed = id, at, part, fixed
        self.spot = (latitude, longitude) if latitude is not None and longitude is not None else None


def usable(trip):
    """Clips go with their photo, so they're never counted on their own."""
    return trip.media.filter(analyzed=True, error="", still=None).exclude(state=Media.TRASHED)


def shots_of(trip):
    rows = usable(trip).exclude(taken_at=None).order_by("taken_at", "id")
    return [Shot(*r) for r in rows.values_list("id", "taken_at", "latitude", "longitude", "part_id", "part_fixed")]


def apart(a, b):
    """Kilometers between two places."""
    (lat1, lon1), (lat2, lon2) = (map(math.radians, p) for p in (a, b))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 12742 * math.asin(min(1, math.sqrt(h)))


def nearest(shots, wanted):
    """For each shot, the closest one in time that's wanted, or nothing within BORROW."""
    before, after, last = [], [None] * len(shots), None
    for s in shots:
        before.append(last)
        last = s if wanted(s) else last
    last = None
    for i in range(len(shots) - 1, -1, -1):
        after[i] = last
        last = shots[i] if wanted(shots[i]) else last
    out = {}
    for s, b, a in zip(shots, before, after):
        near = min((x for x in (b, a) if x), key=lambda x: abs(x.at - s.at), default=None)
        out[s.id] = near if near and abs(near.at - s.at) <= BORROW else None
    return out


def borrow(shots):
    """Give shots without a place the one of a shot taken around the same time. Lent ones aren't lent on."""
    near = nearest(shots, lambda s: s.spot)
    lent = {s.id: near[s.id].spot for s in shots if not s.spot and near[s.id]}
    for s in shots:
        s.spot = s.spot or lent.get(s.id)


def known(shots, loose):
    """The part each loose shot joins, for the ones that belong with photos already in one: first by time, then by place."""
    inside = [s for s in shots if s.part]
    near, placed, out = nearest(shots, lambda s: s.part), [s for s in inside if s.spot], {}
    for s in loose:
        by_time = near[s.id]
        if by_time and (not s.spot or not by_time.spot or apart(s.spot, by_time.spot) <= REACH):
            out[s.id] = by_time.part
        elif s.spot and placed:
            closest = min(placed, key=lambda p: apart(s.spot, p.spot))
            if apart(s.spot, closest.spot) <= REACH:
                out[s.id] = closest.part
    return out


def places(shots):
    """Shots around the same spot, as [(middle, shots)]. Coming back another day adds to the same place."""
    out = []
    for s in shots:
        best = min(out, key=lambda p: apart(p[0], s.spot), default=None)
        if best and apart(best[0], s.spot) <= REACH:
            best[1].append(s)
            n = len(best[1])
            best[0] = tuple(m + (v - m) / n for m, v in zip(best[0], s.spot))
        else:
            out.append([s.spot, [s]])
    return out


def outings(shots):
    """Shots without a place, split wherever there was a long break or a new day."""
    out = []
    for s in shots:
        if out and s.at - out[-1][-1].at <= PAUSE and s.at.date() == out[-1][-1].at.date():
            out[-1].append(s)
        else:
            out.append([s])
    return out


def names_of(middles):
    """What Apple calls each place, or nothing when it doesn't know or can't be reached."""
    if not middles:
        return []
    names = [""] * len(middles)
    try:
        for out in helper.stream("places", lines=[f"{lat:.3f}\t{lon:.3f}" for lat, lon in middles]):
            names[out["key"]] = out.get("name", "").strip()[:LONGEST]
    except UserError:
        pass  # The places still show, ready to be named by hand.
    return names


def find(trip, progress):
    """Put photos that aren't in a part yet in the one they belong to, and suggest new ones."""
    # Suggestions nobody named start over, so a place that couldn't be looked up is asked for again.
    old = set(trip.parts.filter(name="").values_list("id", flat=True))
    shots = shots_of(trip)
    for s in shots:
        if s.part in old and not s.fixed:
            s.part = None
    progress(0, 2, "")
    borrow(shots)
    loose = [s for s in shots if not s.part and not s.fixed]
    joined = known(shots, loose)
    loose = [s for s in loose if s.id not in joined]
    found = sorted(places([s for s in loose if s.spot]), key=lambda p: -len(p[1]))
    progress(1, 2, "")
    names = names_of([middle for middle, _ in found[:MOST]])
    named, unnamed = {}, []
    for (_, group), name in zip(found, names + [""] * len(found)):
        if name:
            named.setdefault(name.casefold(), (name, []))[1].extend(group)
        else:
            unnamed.append(group)
    unnamed += outings([s for s in loose if not s.spot])

    with transaction.atomic():
        if not Trip.objects.filter(id=trip.id, find_parts=True).exists():
            return {"parts": 0, "unnamed": 0}
        before = filled(trip)
        trip.parts.filter(id__in=old, name="").exclude(media__part_fixed=True).delete()
        there = {p.name.casefold(): p for p in trip.parts.exclude(name="")}

        def fill(part, ids):
            # Whoever changed one meanwhile was right.
            Media.objects.filter(id__in=ids, part=None, part_fixed=False).update(part=part)

        for part_id in set(joined.values()) & set(trip.parts.values_list("id", flat=True)):
            fill(part_id, [i for i, p in joined.items() if p == part_id])
        for key, (name, group) in named.items():
            if key in there or len(group) >= ENOUGH:
                fill(there.get(key) or trip.parts.create(name=name), [s.id for s in group])
        for group in unnamed:
            if len(group) >= ENOUGH:
                fill(trip.parts.create(), [s.id for s in group])
        changed(trip, before)
    progress(2, 2, "")
    return {"parts": trip.parts.exclude(name="").count(), "unnamed": trip.parts.filter(name="").count()}


def filled(trip):
    """{photo: (part, name)} for the parts that have a name. The others are nobody's business yet."""
    return {i: (part, name) for i, part, name in trip.media.exclude(part=None).exclude(part__name="").values_list("id", "part_id", "part__name")}


def changed(trip, before):
    """Phones hear about what changed, and the albums in Google Photos are behind until the next upload."""
    after = filled(trip)
    ids = {i for i in before.keys() | after.keys() if before.get(i) != after.get(i)}
    if ids:
        Trip.objects.filter(id=trip.id).update(parts_changed=True)
        choices.touch(trip.id, ids)


def later(trip):
    """Look again after an import. Does nothing unless the owner asked for parts."""
    trip = Trip.objects.get(id=trip.id)
    if trip.find_parts and usable(trip).filter(part=None, part_fixed=False).exists() and not trip.jobs.filter(kind=Job.PARTS, state=Job.QUEUED).exists():
        Job.objects.create(trip=trip, kind=Job.PARTS)


def named(trip):
    """{id: name} in the order they were visited. Only these are shown to everyone, filtered by and sent to Google."""
    first = {}
    for part, name in usable(trip).exclude(part=None).exclude(part__name="").order_by("taken_at", "id").values_list("part_id", "part__name"):
        first.setdefault(part, name)
    return first


def parts_in(trip):
    """Every part with its photos in short, for the owner: what it's called, when it was, and a few pictures."""
    out = {}
    rows = usable(trip).exclude(part=None).order_by("taken_at", "filename", "id")
    for part, name, media, version, at in rows.values_list("part_id", "part__name", "id", "version", "taken_at"):
        p = out.setdefault(part, {"id": part, "name": name, "photos": [], "days": Counter(), "from": at, "to": at})
        p["photos"].append({"id": media, "v": version})
        if at:
            p["days"][at.date().isoformat()] += 1
            p["from"], p["to"] = p["from"] or at, at
    albums = dict(trip.parts.values_list("id", "google_album_url"))
    return [{"id": p["id"], "name": p["name"], "count": len(p["photos"]), "days": sorted(p["days"]), "album": albums.get(p["id"], ""),
             "from": p["from"] and p["from"].isoformat(), "to": p["to"] and p["to"].isoformat(),
             "photos": p["photos"] if len(p["photos"]) <= 4 else [p["photos"][len(p["photos"]) * k // 4] for k in range(4)]} for p in out.values()]


def clean(name):
    name = " ".join(str(name).split())[:LONGEST]
    if not name:
        raise UserError("Enter a name")
    return name


def correct(trip, action, data):
    """One change by the owner. Photos they place stay there, whatever is found later."""
    with transaction.atomic():
        before = filled(trip)

        def part(key):
            found = trip.parts.filter(id=int(data[key])).first()
            if not found:
                raise UserError("That part changed meanwhile. Take another look.")
            return found

        def join(old, into):
            old.media.update(part=into, part_fixed=True)
            if old.google_album_id and not into.google_album_id:
                into.google_album_id, into.google_album_url = old.google_album_id, old.google_album_url
                into.save()
            old.delete()

        photos = Media.objects.filter(trip=trip, id__in=[int(i) for i in data.get("media", [])], still=None)
        if action == "name":
            it, name = part("part"), clean(data["name"])
            same = trip.parts.filter(name__iexact=name).exclude(id=it.id).first()
            if same:
                # Two parts with one name are one part.
                join(it, same)
            else:
                it.name = name
                it.save()
                it.media.update(part_fixed=True)
        elif action == "merge":
            it, into = part("part"), part("into")
            if it == into:
                raise UserError("Choose two different parts")
            into.name = into.name or it.name
            into.save()
            join(it, into)
        elif action == "remove":
            it = part("part")
            it.media.update(part=None, part_fixed=True)
            it.delete()
        elif action == "put":
            if data.get("part"):
                into = part("part")
            else:
                name = clean(data.get("name", ""))
                into = trip.parts.filter(name__iexact=name).first() or trip.parts.create(name=name)
            photos.update(part=into, part_fixed=True)
        elif action == "take":
            photos.update(part=None, part_fixed=True)
        else:
            raise UserError("Unknown action")
        trip.parts.annotate(left=Count("media")).filter(left=0).delete()
        changed(trip, before)
