"""Cameras whose clock was wrong. The owner says how far off one was, and its photos get the right time everywhere.

Good to know:
- No file changes. `Media.taken_at` is the right time, which everything sorts and groups by, and `Media.read_at` is the one in the file, only while the two
  differ. `settle` always starts from that one, so changing a clock again never adds up, and taking it off brings back exactly what was there.
- What tells files apart, like whether a card's file was imported before, has to go by `Media.said_at`, the time in the file.
- A camera is its model and its serial number. Files that don't say the number, like videos or JPEGs from another app, belong to the only one of that model.
  With two of a model they're listed on their own. `Clock.serials` keeps which ones the owner said it for, so a second one that shows up later isn't moved.
- Files that name no camera, like the videos of many cameras, are one for each source.
- An import works with the times in the files and calls `put_right` in the same transaction that saves them. So it can't matter who comes first.
- A clip goes with its Live Photo.
- `redate.py` puts the right time in the copies in Album.
"""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta

from django.db import transaction
from django.db.models import Count, F, Max

from . import analysis, choices, files, parts
from .auth import UserError
from .models import Clock, Job, Media

# No camera is off by more than this. They start at 1970 at the earliest.
MOST = 100 * 366 * 86400
READERS = 6
# A camera is only said to have a wrong date without knowing by how much when it has this many photos, the others have this many, and none are this close.
SOME, OTHERS, FAR = 5, 20, timedelta(days=30)


def key_of(camera, serial, source):
    return (camera, serial or "") if camera else ("", f"source:{source}")


class Clocks:
    """The clocks of a trip, and whose they are."""

    def __init__(self, trip, more=()):
        self.clocks, self.serials = list(trip.clocks.order_by("id")), {}
        for camera, serial in [*trip.media.exclude(camera="").order_by().values_list("camera", "serial").distinct(), *more]:
            self.serials.setdefault(camera, set()).add(serial or "")

    def only_one(self, camera):
        """Whether all files of this model are from one camera, as far as they say."""
        return len({s for s in self.serials.get(camera, ()) if s} | {s for c in self.clocks if c.camera == camera for s in c.serials if s}) <= 1

    def find(self, key):
        camera, serial = key
        own = [c for c in self.clocks if c.camera == camera]
        return next((c for c in own if serial in c.serials), None) or (own[0] if own and camera and self.only_one(camera) else None)

    def claim(self, key):
        """The clock for a file that gets its time now. From here on its camera counts as that one, also when another of the model shows up."""
        found = self.find(key)
        if found and key[1] not in found.serials:
            found.serials = sorted([*found.serials, key[1]])
            found.save(update_fields=["serials"])
        return found


def right(clock, said, of=None):
    """When something was taken that says this time, or nothing if that's right. A clip goes by the day `of` its photo, because it can start on the one before."""
    day = said and (of or said).date()
    if not clock or not clock.seconds or not said or clock.since and day < clock.since or clock.until and day > clock.until:
        return None
    try:
        return said + timedelta(seconds=clock.seconds)
    except OverflowError:
        return None


def put_right(trip, photos):
    """Give photos that are about to be saved the right time. They come with the one in their files. Call it in the transaction that saves them."""
    if not trip.clocks.exists():
        return
    clocks = Clocks(trip, [(m.camera, m.serial) for m in photos if m.camera])
    stills = Media.objects.in_bulk([m.still_id for m in photos if m.still_id])
    for m in photos:
        of = stills.get(m.still_id) or m
        clock, said = clocks.claim(key_of(of.camera, of.serial, of.source_id)), m.said_at
        now = right(clock, said, of.said_at)
        m.taken_at, m.read_at = (now, said) if now else (said, None)


def settle(trip):
    """Work out every time in a trip again, from the ones in the files. Returns the photos that have another one now."""
    clocks, found = Clocks(trip), {}
    rows = {r[0]: r[1:] for r in trip.media.exclude(taken_at=None).order_by().values_list("id", "camera", "serial", "source_id", "still_id", "taken_at", "read_at")}
    moved = {}
    for i, (camera, serial, source, still, taken, read) in rows.items():
        of = rows.get(still) or (camera, serial, source, None, taken, read)
        key = key_of(*of[:3])
        clock = found[key] if key in found else found.setdefault(key, clocks.claim(key))
        now = right(clock, read or taken, of[5] or of[4])
        if (now or read or taken) != taken:
            moved.setdefault(clock.seconds if now else 0, []).append(i)
    for seconds, ids in moved.items():
        for n in range(0, len(ids), 500):
            some = Media.objects.filter(id__in=ids[n:n + 500])
            some.filter(read_at=None).update(read_at=F("taken_at"))
            if seconds:
                some.update(taken_at=F("read_at") + timedelta(seconds=seconds))
            else:
                some.update(taken_at=F("read_at"), read_at=None)
    return {i for ids in moved.values() for i in ids}


def read_serials(trip, camera=None):
    """Look for the serial numbers in photos from before the app did. One that can't be read now is tried again the next time."""
    left = trip.media.filter(serial=None).exclude(camera="").exclude(state__in=(Media.TRASHED, Media.AWAY))
    if camera is not None:
        left = left.filter(camera=camera)
    left.filter(kind=Media.VIDEO).update(serial="")

    def look(row):
        try:
            with open(row[1], "rb"):
                return row[0], files.read_exif(row[1]).get("serial", "")
        except OSError:
            return row[0], None
    with ThreadPoolExecutor(READERS) as pool:
        said = {}
        for i, serial in pool.map(look, list(left.values_list("id", "path"))):
            said.setdefault(serial, []).append(i)
    with transaction.atomic():
        for serial, ids in said.items():
            for n in range(0, len(ids) if serial is not None else 0, 500):
                Media.objects.filter(id__in=ids[n:n + 500]).update(serial=serial)


class Camera:
    """One camera of a trip, with its photos in the order of its own clock."""

    def __init__(self, model, clock):
        self.model, self.clock, self.serials, self.source, self.photos = model, clock, set(), None, []

    def as_json(self, several, labels):
        number = next((s for s in sorted(self.serials) if s), "") if self.model else ""
        return {"photo": self.photos[0][0], "name": self.model, "number": number[-4:] if several else "", "source": "" if self.model else labels.get(self.source, ""),
                "ids": [i for i, _, _ in self.photos], "seconds": self.clock.seconds if self.clock else None,
                "since": self.clock and self.clock.since and self.clock.since.isoformat(), "until": self.clock and self.clock.until and self.clock.until.isoformat()}


def cameras(trip):
    """Every camera with photos that say when they were taken, the one with the most first."""
    clocks, found = Clocks(trip), {}
    rows = parts.usable(trip).exclude(taken_at=None).order_by("taken_at", "id").values_list("id", "camera", "serial", "source_id", "taken_at", "read_at", "latitude")
    for i, camera, serial, source, taken, read, latitude in rows:
        key = key_of(camera, serial, source)
        clock = clocks.find(key)
        c = found.setdefault(("clock", clock.id) if clock else (camera,) if camera and clocks.only_one(camera) else key, Camera(camera, clock))
        c.serials.add(key[1])
        c.source = source
        c.photos.append((i, read or taken, latitude is not None))
    for c in found.values():
        c.photos.sort(key=lambda p: (p[1], p[0]))
    return sorted(found.values(), key=lambda c: (not c.model, -len(c.photos), c.photos[0][0]))


def hints(trip, found=None):
    """{photo of a camera: how many seconds its clock seems to be behind, or nothing if only its date is surely wrong}. Only for ones the owner said nothing about."""
    found = cameras(trip) if found is None else found
    named = [c for c in found if c.model]
    if len(named) < 2:
        return {}
    shots = [parts.Shot(i, right(c.clock, at) or at, None, None, None, False, n + 1) for n, c in enumerate(named) for i, at, _ in c.photos]
    spots = {i: (lat, lon) for i, lat, lon in trip.media.exclude(latitude=None).exclude(longitude=None).values_list("id", "latitude", "longitude")}
    for s in shots:
        s.spot = spots.get(s.id)
    out = {named[n - 1].photos[0][0]: round(by.total_seconds()) for n, by in parts.clocks(shots).items() if not named[n - 1].clock}
    # Phones know the time and where they are, so the one with the most places is right.
    best = max(named, key=lambda c: (sum(place for _, _, place in c.photos), len(c.photos)))
    times = [right(best.clock, at) or at for _, at, _ in best.photos]
    for c in named:
        first, last = c.photos[0][1], c.photos[-1][1]
        if c is not best and not c.clock and c.photos[0][0] not in out and len(c.photos) >= SOME and len(times) >= OTHERS and (first - max(times) > FAR or min(times) - last > FAR):
            out[c.photos[0][0]] = None
    return out


def every(trip):
    """What the page asks: each camera, and how its clock looks."""
    read_serials(trip)
    found = cameras(trip)
    models, labels, seem = Counter(c.model for c in found), dict(trip.sources.values_list("id", "label")), hints(trip, found)
    return [{**c.as_json(models[c.model] > 1, labels), "hint": {"seconds": seem[c.photos[0][0]]} if c.photos[0][0] in seem else None} for c in found]


# What the trip page says, so it isn't worked out again every second.
KNOWN = {}


def hint(trip):
    """The first camera whose clock looks wrong, for one line on the page of the trip. Nothing while photos are still coming in."""
    if trip.jobs.filter(kind__in=("import", "analyze"), state__in=(Job.QUEUED, Job.RUNNING, Job.STOPPING)).exists():
        return None
    about = parts.usable(trip).aggregate(n=Count("id"), last=Max("id"))
    key = (about["n"], about["last"], tuple(trip.clocks.order_by("id").values_list("id", "seconds", "since", "until")))
    known = KNOWN.get(trip.id)
    if not known or known[0] != key:
        found = cameras(trip)
        seem = hints(trip, found)
        c = next((c for c in found if c.photos[0][0] in seem), None)
        known = KNOWN[trip.id] = key, c and {"photo": c.photos[0][0], "name": c.model, "seconds": seem[c.photos[0][0]]}
    return known[1]


def day(said):
    if said is None:
        return None
    try:
        return date.fromisoformat(said)
    except (TypeError, ValueError):
        raise UserError("Unknown day") from None


def save(trip, photo, seconds, since=None, until=None):
    """The owner says how much later the photos of a camera were taken than they say, or that its clock was right (0), or nothing anymore (None).

    `photo` is any of that camera. Only the times change: choices, sets that were settled, and what the owner put in a part or in order all stay.
    """
    if seconds is not None and (type(seconds) is not int or abs(seconds) > MOST):
        raise UserError("That's more than any clock is off")
    since, until = day(since), day(until)
    if since and until and since > until:
        raise UserError("The first day is after the last one")
    one = trip.media.filter(id=photo).exclude(state=Media.TRASHED).first()
    if not one:
        raise UserError("That photo isn't in this trip anymore")
    # Or two of one model would pass for the same.
    read_serials(trip, one.camera)
    with transaction.atomic():
        found = next((c for c in cameras(trip) if any(i == photo for i, _, _ in c.photos)), None)
        if not found:
            raise UserError("That photo doesn't say when it was taken")
        clock = found.clock
        if seconds is None:
            if clock:
                clock.delete()
        else:
            clock = clock or Clock(trip=trip, camera=found.model)
            clock.serials = sorted({*clock.serials, *found.serials})
            clock.seconds, clock.since, clock.until = seconds, *((since, until) if seconds else (None, None))
            clock.save()
        moved = settle(trip)
        if moved:
            choices.touch(trip.id, moved)
    if moved:
        if sets := analysis.regroup(trip):
            choices.touch(trip.id, sets)
        parts.later(trip, moved)
    return moved
