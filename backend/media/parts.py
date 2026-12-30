"""Splits a trip into parts, like Sintra: the photos of one place or activity, over several days or a few hours of one.

Nothing starts until the owner asks. Photos are grouped on this Mac. Only the middle of each place, rounded to about 100 m, goes to
Apple, to ask what it's called. A part without a name is a suggestion. What the owner changes stays, and a part never makes a choice.

How it works, in order:
1. A camera whose photos only line up with the phone's a few hours or some days later or earlier has its clock off by that much (`clocks`).
2. A photo without a place gets the one of a photo taken around the same time (`borrow`).
3. Photos close in both time and place are one moment. What counts as close follows how that moment was going: a hike goes on
   where a museum visit has ended (`moments`). What moves fast, or was over at once, was on the way.
4. Moments around the same spot are one activity, also on other days. How far around grows with the distances of the trip (`scale`).
   Only a long break in one place on one day makes two of it (`activities`).

Good to know:
- Only the owner sees suggestions.
- Only a break of 3 to 6 hours in one spot on one day makes two activities of it. Those two can't share a name, so the owner names them.
- When a camera's clock is off, the page says so, and `taken_at` never changes for it here. Only the owner changes that, in `clock.py`. Hours only count in halves, and a wrong date needs photos from 3
  days. On 1,800 made-up trips 75% of wrong dates were found, and none of 800 cameras that were right was moved.
- `Media.part_fixed` means the owner put a photo there, and nothing found later moves it. "Look again" starts over with parts the owner never changed,
  unless they have an album in Google Photos. An import never does.
- `Part.spot` is where the owner said a part was. It wins over the photos' own places, and counts as a change, so "Look again" keeps the part.
- `tests/made_up.py` has made-up trips with known activities, and `test_activities.py` prints how well they're found. Look at those numbers after changing
  anything here. They're made up, so also check real trips. The only real trip so far has no GPS.
"""
import math
from collections import Counter
from datetime import datetime, timedelta
from statistics import median

import numpy as np
from django.db import transaction
from django.db.models import Count

from . import choices, helper
from .auth import UserError
from .models import Job, Media, Trip

# Kilometers. Photos of one place are never this far apart, and never told apart when they're closer than NEAR.
REACH, NEAR = 3, .3
# A place is about this much of the usual distance between the places of a trip.
SHARE = .05
# How much longer than usual a pause or a step has to be to end a moment.
LONGER, FARTHER = 15, 8
# Kilometers an hour. Nobody walks this fast, so these photos were taken on the way.
FAST = 25
# A camera without GPS was where the phone was, if both took a photo within this time.
BORROW = timedelta(minutes=45)
# Or within this time of two photos in the same place, one before and one after.
STAYED = timedelta(hours=3)
# A break in one place ends an activity somewhere between these, and without any place between the shorter ones.
BREAK, LOST_BREAK = (timedelta(hours=3), timedelta(hours=6)), (timedelta(minutes=75), timedelta(hours=4))
# Fewer photos than this, or all within this time, were most likely taken on the way. Many at once can still be something.
ENOUGH, SHORT, MANY = 3, timedelta(minutes=10), 12
# A night out belongs to the day it started.
NIGHT = timedelta(hours=4)
# Clocks are compared in steps of half an hour, which every time zone is a number of, and photos within ALIKE of each other line up.
STEPS, ALIKE = [timedelta(minutes=30 * n) for n in range(-28, 29)], timedelta(minutes=20)
# A camera can also have a wrong date. Then every time in steps of this size is tried, and it needs photos from this many days and to stand out by this much.
# Of 600 made-up cameras that were right but used on other days, 19 in 20 stood out by less than .1. With only two days of photos some did by .2.
FINE, DAYS, CLEAR = timedelta(minutes=10), 3, .2
# Apple only answers so many questions a minute.
MOST = 40
LONGEST = 80


class Shot:
    """What matters about a photo here. `spot` is where it was, its own or borrowed, and `at` is when, by the clock of the phone."""

    def __init__(self, id, at, latitude, longitude, part, fixed, camera=""):
        self.id, self.at, self.part, self.fixed, self.camera = id, at, part, fixed, camera
        self.spot = (latitude, longitude) if latitude is not None and longitude is not None else None
        self.lent = None


def usable(trip):
    """Clips go with their photo, so they're never counted on their own."""
    return trip.media.filter(analyzed=True, error="", still=None).exclude(state=Media.TRASHED)


def shots_of(trip):
    """The photos by when they were really taken, each where it was as far as that's known, and {camera: how far its clock is behind}."""
    rows = usable(trip).exclude(taken_at=None).order_by("taken_at", "id")
    shots = [Shot(*r) for r in rows.values_list("id", "taken_at", "latitude", "longitude", "part_id", "part_fixed", "camera")]
    # What the owner said about a clock counts, and those photos have the right time already.
    known = set(trip.clocks.values_list("camera", flat=True))
    behind = {camera: by for camera, by in clocks(shots).items() if camera not in known}
    for s in shots:
        s.at += behind.get(s.camera, timedelta(0))
    shots.sort(key=lambda s: (s.at, s.id))
    borrow(shots)
    return shots, behind


def apart(a, b):
    """Kilometers between two places."""
    (lat1, lon1), (lat2, lon2) = (map(math.radians, p) for p in (a, b))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 12742 * math.asin(min(1, math.sqrt(h)))


def all_apart(a, b):
    """Kilometers from each place in one list to each in the other."""
    a, b = np.radians(np.array(a))[:, None], np.radians(np.array(b))[None]
    h = np.sin((b[..., 0] - a[..., 0]) / 2) ** 2 + np.cos(a[..., 0]) * np.cos(b[..., 0]) * np.sin((b[..., 1] - a[..., 1]) / 2) ** 2
    return 12742 * np.arcsin(np.minimum(1, np.sqrt(h)))


def middle(spots):
    """The one with the others around it. Unlike an average, it's never somewhere nobody was."""
    some = spots[::len(spots) // 200 + 1]
    return some[int(all_apart(some, some).sum(axis=0).argmin())]


def between(low, value, high):
    return max(low, min(value, high))


def day_of(at):
    return (at - NIGHT).date()


def clocks(shots):
    """How far behind the phone each camera's clock is, when that's clear from when both took photos. Nothing about the photos changes."""
    cameras = {}
    for s in shots:
        if s.camera:
            cameras.setdefault(s.camera, []).append(s)
    if len(cameras) < 2:
        return {}
    # Phones set their own clock and know where they are, so the camera with the most places is right.
    right = max(cameras, key=lambda c: (sum(1 for s in cameras[c] if s.spot), len(cameras[c])))
    # Counted from a day, because `timestamp` would take an hour off in summer.
    seconds = lambda s: (s.at - datetime(2000, 1, 1)).total_seconds()
    phone, out = sorted(cameras.pop(right), key=seconds), {}
    times = np.array([seconds(s) for s in phone])
    for camera, own in cameras.items():
        # One for each few minutes, so a burst doesn't count more than the rest of the day.
        some = list({int(seconds(s) // 300): s for s in own}.values())
        days, with_place = len({day_of(s.at) for s in some}), [(n, s.spot) for n, s in enumerate(some) if s.spot]
        if len(some) < 8 or days < 2:
            continue

        at_first = np.array([seconds(s) for s in some])

        def lines_up(step):
            """How well its photos go with the phone's when its clock is this far behind: 1 when each was taken right next to one."""
            at = at_first + step.total_seconds()
            i = np.searchsorted(times, at).clip(1, len(times) - 1) if len(times) > 1 else np.zeros(len(at), int)
            i = np.where(abs(times[i - 1] - at) < abs(times[i] - at), i - 1, i)
            close = np.maximum(0, 1 - abs(times[i] - at) / ALIKE.total_seconds())
            for n, spot in with_place:
                if phone[i[n]].spot and apart(spot, phone[i[n]].spot) > 1:
                    close[n] = 0
            return close.mean()

        def best_of(steps, clear):
            """The step that stands out from leaving the clock alone and from every other time."""
            lined = [lines_up(step) for step in steps]
            best = int(np.argmax(lined))
            others = [v for step, v in zip(steps, lined) if abs(step - steps[best]) > timedelta(hours=1)]
            if lined[best] > .5 and lined[best] - lines_up(timedelta(0)) > .2 and lined[best] - max(others, default=0) > clear:
                return steps[best]

        found = best_of(STEPS, .1)
        if not found and days >= DAYS and any(s.spot for s in phone):
            first, last = times[0] - at_first.max(), times[-1] - at_first.min()
            found = best_of([timedelta(seconds=float(s)) for s in np.arange(first, last, FINE.total_seconds())], CLEAR)
        if found:
            out[camera] = found
    return out


def nearest(shots, wanted):
    """For each shot, the closest one before and the closest one after that's wanted."""
    before, after, last = [], [None] * len(shots), None
    for s in shots:
        before.append(last)
        last = s if wanted(s) else last
    last = None
    for i in range(len(shots) - 1, -1, -1):
        after[i] = last
        last = shots[i] if wanted(shots[i]) else last
    return {s.id: (b, a) for s, b, a in zip(shots, before, after)}


def closest(shot, around):
    """The one closest in time, or nothing within BORROW."""
    near = min((x for x in around if x), key=lambda x: abs(x.at - shot.at), default=None)
    return near if near and abs(near.at - shot.at) <= BORROW else None


def borrow(shots):
    """Give shots without a place the one of a shot taken around the same time. Lent ones aren't lent on."""
    near, lent = nearest(shots, lambda s: s.spot), {}
    for s in shots:
        if s.spot:
            continue
        before, after = near[s.id]
        lender = closest(s, near[s.id])
        # Whoever has the phone was in one place before and after, so in between too.
        if not lender and before and after and max(s.at - before.at, after.at - s.at) <= STAYED and apart(before.spot, after.spot) <= NEAR:
            lender = min(before, after, key=lambda x: abs(x.at - s.at))
        if lender:
            lent[s.id] = lender, lender.spot
            hours = (after.at - before.at).total_seconds() / 3600 if before and after else 0
            if hours and (far := apart(before.spot, after.spot)) > REACH and far > FAST * hours:
                # On the way from one to the other, so somewhere between them.
                k = (s.at - before.at).total_seconds() / 3600 / hours
                lent[s.id] = lender, tuple(b + (a - b) * k for b, a in zip(before.spot, after.spot))
    for s in shots:
        if s.id in lent:
            s.lent, s.spot = lent[s.id]


class Moment:
    """Photos taken close in time and place, in order. It remembers how long the pauses and steps between them usually are."""

    def __init__(self, shot, pause, step):
        self.shots, self.pauses, self.steps = [shot], [math.log(pause)] * 2, [math.log(step)] * 2

    def add(self, shot):
        pause = (shot.at - self.shots[-1].at).total_seconds() / 60
        # Photos of one burst say nothing about either.
        if pause >= 1:
            self.pauses.append(math.log(pause))
            if shot.spot:
                self.steps.append(math.log(max(.03, apart(shot.spot, self.shots[-1].spot))))
        self.shots.append(shot)

    def goes_on(self, shot, breaks):
        """How far from the last few photos this one is, if it's from the same moment."""
        pause = shot.at - self.shots[-1].at
        if pause > between(breaks[0], timedelta(minutes=LONGER * math.exp(sum(self.pauses) / len(self.pauses))), breaks[1]):
            return None
        if not shot.spot:
            return 0
        far = min(apart(shot.spot, s.spot) for s in self.shots[-5:])
        if far > between(NEAR, FARTHER * math.exp(sum(self.steps) / len(self.steps)), REACH) or far > NEAR and far > FAST * pause.total_seconds() / 3600:
            return None
        return far


def enough(shots):
    """Whether these are more than a stop on the way. Coming back another day counts as staying."""
    times = {int(s.at.timestamp() // 60) for s in shots}
    stayed = len(times) >= ENOUGH and (max(times) - min(times)) * timedelta(minutes=1) >= SHORT
    return len(shots) >= ENOUGH and (stayed or len(shots) >= MANY)


def moments(shots, breaks):
    """Shots that go on from each other. Two people in different places at the same time each have their own."""
    pauses = [m for a, b in zip(shots, shots[1:]) if 1 <= (m := (b.at - a.at).total_seconds() / 60) <= 60]
    steps = [apart(a.spot, b.spot) for a, b in zip(shots, shots[1:]) if a.spot and b.spot and timedelta(minutes=1) <= b.at - a.at <= timedelta(hours=1)]
    usual = median(pauses or [5]), between(.03, median(steps or [.1]), .5)
    out, going = [], []
    for s in shots:
        going = [m for m in going if s.at - m.shots[-1].at <= breaks[1]]
        found = [(far, -n) for n, m in enumerate(going) if (far := m.goes_on(s, breaks)) is not None]
        if found:
            going[-min(found)[1]].add(s)
        else:
            going.append(Moment(s, *usual))
            out.append(going[-1])
    return out


def spots_of(shots):
    return [s.spot for s in shots]


def scale(found):
    """How far around a spot is still the same place on this trip: a few streets in a city, a whole town on a road trip."""
    middles = [middle(spots_of(m.shots)) for m in found if enough(m.shots)]
    hops = [d for a, b in zip(middles, middles[1:]) if (d := apart(a, b)) > NEAR]
    return between(NEAR, SHARE * median(hops), REACH) if hops else NEAR


def home(shots):
    """Where they seem to have stayed: the place where most days begin or end."""
    ends = {}
    for s in shots:
        ends.setdefault(day_of(s.at), [s.spot, s.spot])[1] = s.spot
    if len(ends) < 3:
        return None
    seen = lambda spot: sum(min(apart(spot, e) for e in pair) <= NEAR / 2 for pair in ends.values())
    best = max((e for pair in ends.values() for e in pair), key=seen)
    return best if seen(best) >= max(3, len(ends) / 2) else None


def leave_home(found, shots):
    """The moments at home and the others. A walk that starts or ends at the door is the walk, without the photos taken at home."""
    there = home(shots)
    if not there:
        return [], found
    out = []
    for m in found:
        far = [apart(s.spot, there) for s in m.shots]
        away = [n for n, d in enumerate(far) if d > NEAR / 2]
        if not away or median(far[away[0]:away[-1] + 1]) <= NEAR:
            out.append(m)
            continue
        for part in (m.shots[:away[0]], m.shots[away[0]:away[-1] + 1], m.shots[away[-1] + 1:]):
            if part:
                out.append(Moment(part[0], 5, .1))
                out[-1].shots = part
    inside = [m for m in out if median(apart(s.spot, there) for s in m.shots) <= NEAR]
    return inside, [m for m in out if m not in inside]


def activities(shots):
    """[(shots, why)] for what stands out among shots with a place."""
    stayed, others = leave_home(moments(shots, BREAK), shots)
    found = stayed + others
    around = scale(found)
    # The largest first, and only compared with that one, so a hotel doesn't tie together every walk that passes it.
    places = [stayed] if stayed else []
    for m in sorted(others, key=lambda m: -len(m.shots)):
        best, most = None, .5
        for p in places[bool(stayed):]:
            shared = (all_apart(spots_of(m.shots), spots_of(p[0].shots)).min(axis=1) <= around).mean()
            if shared >= most:
                best, most = p, shared
        if best:
            best.append(m)
        else:
            places.append([m])
    groups, few = [], []
    for p in places:
        shots_there = sorted((s for m in p for s in m.shots), key=lambda s: s.at)
        if not enough(shots_there):
            few += shots_there
        elif len({day_of(s.at) for s in shots_there}) > 1:
            groups.append((shots_there, "days"))
        else:
            runs = [[shots_there[0]]]
            for a, b in zip(shots_there, shots_there[1:]):
                remained = lambda: not any(m not in p and enough(m.shots) and any(a.at < s.at < b.at for s in m.shots) for m in found)
                if b.at - a.at > BREAK[0] and any(m.shots[0] is b for m in p) and remained():
                    runs.append([])
                runs[-1].append(b)
            groups += [(r, "break" if len(runs) > 1 else "place") for r in runs if enough(r)]
            few += [s for r in runs if not enough(r) for s in r]
    # A few photos next to something belong to it. The others were on the way.
    joining = {}
    for s in few:
        near = [(abs(o.at - s.at), n) for n, (group, _) in enumerate(groups) for o in group if abs(o.at - s.at) <= BORROW and apart(o.spot, s.spot) <= around]
        if near:
            joining.setdefault(min(near)[1], []).append(s)
    return [(sorted(group + joining.get(n, []), key=lambda s: s.at), why) for n, (group, why) in enumerate(groups)]


def outings(shots):
    """Shots without a place, split wherever a break stands out from how often photos were taken."""
    return [m.shots for m in moments(shots, LOST_BREAK) if enough(m.shots)]


def known(loose, inside, groups):
    """The part each loose shot joins, for the ones that go with photos already in one. The closest in time decides, then in place."""
    out, mates = {}, {}
    for group in groups:
        there = [s for s in group if s.part]
        mates.update((s.id, there) for s in group)
    for s in loose:
        near = mates.get(s.id)
        if near is None:
            # Not enough around it to be something, but it can still be from what's there.
            near = [o for o in inside if abs(o.at - s.at) <= BORROW and (not s.spot or not o.spot or apart(s.spot, o.spot) <= NEAR)]
        if near:
            by_time = min(near, key=lambda o: abs(o.at - s.at))
            placed = [o for o in near if o.spot] if s.spot and abs(by_time.at - s.at) > BORROW else []
            out[s.id] = (min(placed, key=lambda o: apart(o.spot, s.spot)) if placed else by_time).part
    return out


def names_of(middles):
    """What Apple calls each place and what's there, as (town, area, sight). Empty when it doesn't know or can't be reached."""
    names = [("", "", "")] * len(middles)
    if not middles:
        return names
    try:
        for out in helper.stream("places", lines=[f"{lat:.3f}\t{lon:.3f}" for lat, lon in middles]):
            names[out["key"]] = tuple(str(out.get(k, "")).strip()[:LONGEST] for k in ("name", "area", "sight"))
    except UserError:
        pass  # The places still show, ready to be named by hand.
    return names


def tell_apart(names, taken):
    """A name for each place that no other has: the town when it's the only one there, or else the area. Otherwise the owner names it."""
    towns, areas = (Counter(n[k].casefold() for n in names) for k in (0, 1))
    out = []
    for town, area, _ in names:
        fits = [n for n, seen in ((town, towns), (area, areas)) if n and seen[n.casefold()] == 1 and n.casefold() not in taken]
        # An area can be called the same as a town that's somewhere else in the trip.
        name = next((n for n in fits if n == town or n.casefold() not in towns), "")
        taken = taken | {name.casefold()}
        out.append(name)
    return out


def base(group):
    """Whether this may be where they stayed: there on several days, with photos in only a few hours of each."""
    days = {}
    for s in group:
        days.setdefault(day_of(s.at), []).append(s.at)
    return len(days) >= 3 and median(len({t.hour for t in times}) for times in days.values()) <= 3


def untouched(trip):
    """Parts that were only found: the owner changed nothing about them, not even on the map, and Google Photos has no album of them, which an app couldn't delete."""
    return trip.parts.filter(google_album_id="", spot__isnull=True).exclude(id__in=trip.media.filter(part_fixed=True).exclude(part=None).values("part"))


def find(trip, progress, again=False, moved=()):
    """Put photos that aren't in a part yet in the one they belong to, and suggest new ones.

    Suggestions nobody named start over, so a place that couldn't be looked up is asked for again. With `again` so do the parts
    that have a name but that the owner never changed. `moved` are photos that have another time now, so they're looked at again as well.
    """
    def over():
        return set((untouched(trip) if again else trip.parts.filter(name="")).values_list("id", flat=True))

    old, moved = over(), set(moved)
    shots, behind = shots_of(trip)
    for s in shots:
        if (s.part in old or s.id in moved) and not s.fixed:
            s.part = None
    progress(0, 2, "")
    # Photos the owner took out don't count for anything.
    shots = [s for s in shots if s.part or not s.fixed]
    loose = [s for s in shots if not s.part]
    placed = activities([s for s in shots if s.spot])
    lost = outings([s for s in shots if not s.spot])
    joined = known(loose, [s for s in shots if s.part], [g for g, _ in placed] + lost)
    fresh = lambda group: [s for s in group if not s.part and s.id not in joined]
    placed = sorted(((left, why) for group, why in placed if len(left := fresh(group)) >= ENOUGH), key=lambda g: -len(g[0]))
    lost = [left for group in lost if len(left := fresh(group)) >= ENOUGH]
    progress(1, 2, "")
    names = names_of([middle(spots_of([s for s in group if not s.lent] or group)) for group, _ in placed[:MOST]])
    names += [("", "", "")] * (len(placed) - len(names))

    with transaction.atomic():
        if not Trip.objects.filter(id=trip.id, find_parts=True).exists():
            return {"parts": 0, "unnamed": 0}
        before = filled(trip)
        # Only what's still as it was, because the owner may have changed something meanwhile.
        old &= over()
        Media.objects.filter(part__in=old, part_fixed=False).update(part=None)
        # Not by a list of ids, which can be longer than a question may be.
        again = [i for i in trip.media.exclude(part=None).filter(part_fixed=False).values_list("id", flat=True) if i in moved]
        for n in range(0, len(again), 500):
            Media.objects.filter(id__in=again[n:n + 500]).update(part=None)
        # One that has none left is over, unless the owner changed something about it.
        old |= set(untouched(trip).annotate(left=Count("media")).filter(left=0).values_list("id", flat=True)) if moved else set()
        there = {p.name.casefold(): p for p in trip.parts.exclude(name="")}

        def fill(part, ids):
            # Whoever changed one meanwhile was right.
            Media.objects.filter(id__in=ids, part=None, part_fixed=False).update(part=part)

        for part_id in set(joined.values()) & set(trip.parts.values_list("id", flat=True)):
            fill(part_id, [i for i, p in joined.items() if p == part_id])
        kept = {name for name, p in there.items() if p.id not in old}
        # What happened twice in one spot can't be told apart by the name of the spot.
        called = tell_apart([("", "", "") if why == "break" else said for (_, why), said in zip(placed, names)], kept)
        for (group, why), said, name in zip(placed, names, called):
            about = {"near": next((n for n in (said[2], said[1], said[0]) if n), ""), "why": "base" if why == "days" and base(group) else why}
            part = name and there.get(name.casefold()) or trip.parts.create(name=name)
            part.about = about
            part.save(update_fields=["about"])
            fill(part, [s.id for s in group])
        for group in lost:
            fill(trip.parts.create(about={"near": "", "why": "time"}), [s.id for s in group])
        trip.parts.filter(id__in=old).annotate(left=Count("media")).filter(left=0).delete()
        changed(trip, before)
    progress(2, 2, "")
    out = {"parts": trip.parts.exclude(name="").count(), "unnamed": trip.parts.filter(name="").count()}
    if behind:
        out["clocks"] = [{"camera": camera, "minutes": int(by.total_seconds() // 60)} for camera, by in sorted(behind.items())]
    return out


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


def later(trip, moved=()):
    """Look again after an import, or after a clock was put right, which `moved` these photos. Does nothing unless the owner asked for parts."""
    trip = Trip.objects.get(id=trip.id)
    if trip.find_parts and moved:
        Job.objects.create(trip=trip, kind=Job.PARTS, params={"moved": sorted(moved)})
    elif trip.find_parts and usable(trip).filter(part=None, part_fixed=False).exists() and not trip.jobs.filter(kind=Job.PARTS, state=Job.QUEUED).exists():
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
    for part, name, about, media, version, color, at in rows.values_list("part_id", "part__name", "part__about", "id", "version", "color", "taken_at"):
        p = out.setdefault(part, {"id": part, "name": name, "about": about, "photos": [], "days": Counter(), "from": at, "to": at})
        p["photos"].append({"id": media, "v": version, "color": color or None})
        if at:
            p["days"][at.date().isoformat()] += 1
            p["from"], p["to"] = p["from"] or at, at
    albums = dict(trip.parts.values_list("id", "google_album_url"))
    return [{"id": p["id"], "name": p["name"], "count": len(p["photos"]), "days": sorted(p["days"]), "album": albums.get(p["id"], ""),
             "near": p["about"].get("near", ""), "why": p["about"].get("why", ""),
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
            if old.spot and not into.spot:
                into.spot = old.spot
                into.save(update_fields=["spot"])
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
