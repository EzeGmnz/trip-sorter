"""Made-up trips where it's known which activity each photo is from, and a score for how well a method finds them.

Everything is in the middle of nowhere. `python manage.py test media.tests.test_activities` prints the scores.
"""
import math
import random
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from media import parts
from media.models import Media, Source, Trip

DAY = datetime(2026, 5, 1)
MIDDLE = (10.0, 20.0)
# Which activity a photo is from. Nothing for photos taken on the way.
WAY = None


def spot(east, north=0.0):
    """A place this many kilometers from the middle."""
    return MIDDLE[0] + north / 111.2, MIDDLE[1] + east / (111.2 * math.cos(math.radians(MIDDLE[0])))


@dataclass
class Taken:
    at: datetime
    where: tuple
    truth: str | None
    camera: str
    gps: bool


@dataclass
class Plan:
    """Adds photos the way people take them: a few at once, then a pause."""
    rng: random.Random
    shots: list = field(default_factory=list)
    towns: dict = field(default_factory=dict)

    def near(self, where, km):
        a, r = self.rng.uniform(0, 2 * math.pi), km * math.sqrt(self.rng.random())
        return where[0] + r * math.sin(a) / 111.2, where[1] + r * math.cos(a) / (111.2 * math.cos(math.radians(where[0])))

    def path(self, truth, stops, day, hour, minutes, every=6, wide=.1, camera="phone", gps=True):
        """Photos along a way from stop to stop. One stop is staying there."""
        start, t = DAY + timedelta(days=day, hours=hour, minutes=self.rng.uniform(-10, 10)), 0.0
        while t < minutes:
            k = t / minutes * (len(stops) - 1)
            i = min(int(k), len(stops) - 2) if len(stops) > 1 else 0
            a, b = stops[i], stops[min(i + 1, len(stops) - 1)]
            here = tuple(p + (q - p) * (k - i) for p, q in zip(a, b))
            for n in range(self.rng.choice((1, 1, 2, 3, 5))):
                self.shots.append(Taken(start + timedelta(minutes=t, seconds=n * 4), self.near(self.near(here, wide), .015), truth, camera, gps and self.rng.random() > .04))
            t += self.rng.expovariate(1 / every) + .3

    def stay(self, truth, where, day, hour, minutes, **how):
        self.path(truth, [where], day, hour, minutes, **how)

    def follow(self, camera="camera", behind=timedelta(0), share=.6):
        """Some of the photos so far were taken with a camera without GPS, whose clock may be behind."""
        for s in self.shots:
            if self.rng.random() < share:
                s.camera, s.gps, s.at = camera, False, s.at - behind

    def town(self, name, where):
        self.towns[name] = where


def places_in_a_day(p):
    p.town("Port", spot(0))
    for d in range(2):
        for n, (hour, minutes) in enumerate(((9.5, 80), (12, 60), (14.5, 100), (18, 70))):
            p.stay(f"sight {d} {n}", spot(1.6 * n - 2, 1.1 * d * (1 + n % 2)), d, hour, minutes, wide=.12)


def one_after_another_in_one_place(p):
    p.town("Beach", spot(0))
    p.town("Hill town", spot(30))
    p.stay("surf lesson", spot(0), 0, 9.5, 110, every=5)
    p.stay("concert", spot(.1), 0, 18.5, 150, every=3)
    p.stay("castle", spot(30), 1, 11, 150)


def next_door(p):
    p.town("Port", spot(0))
    p.stay("aquarium", spot(0), 0, 10, 100, every=3, wide=.05)
    p.stay("tower", spot(.9), 0, 12.3, 70, every=4, wide=.05)
    p.stay("market", spot(1.9, .5), 0, 14.2, 60, every=4, wide=.05)


def several_days_with_nights_elsewhere(p):
    p.town("Fair", spot(0))
    p.town("Village", spot(12))
    for d in range(3):
        p.stay("festival", spot(0), d, 12 + d, 420, every=9, wide=.3)
        p.stay("night", spot(12), d, 23, 12, every=5, wide=.03)


def coming_back(p):
    p.town("Lake", spot(0))
    p.town("Old town", spot(18))
    p.town("Coast", spot(-25))
    p.stay("lake", spot(0), 0, 17, 90)
    p.path("old town", [spot(18), spot(19, .6)], 1, 10, 200)
    p.stay("coast", spot(-25), 2, 11, 240, wide=.3)
    p.stay("lake", spot(.1), 3, 8, 90)


def home_base(p):
    p.town("City", spot(0))
    p.town("Palace town", spot(24))
    for d, (name, where, minutes) in enumerate((("museum", spot(2.1), 150), ("palace", spot(24, 2), 240), ("market", spot(-1.4, 1.3), 90), ("garden", spot(.9, -2), 120))):
        p.stay("hotel", spot(0), d, 8.3, 14, every=5, wide=.03)
        p.stay(name, where, d, 11, minutes, wide=.12)
        p.stay("hotel", spot(0), d, 20.5, 25, every=6, wide=.03)


def drive(p):
    p.town("North", spot(0, 180))
    p.town("South", spot(0))
    p.town("Halfway", spot(20, 90))
    p.stay("north", spot(0, 180), 0, 9, 120)
    p.path(WAY, [spot(2, 170), spot(20, 95)], 0, 12, 70, every=9, wide=.01)
    p.stay("halfway", spot(20, 90), 0, 13.6, 80)
    p.path(WAY, [spot(20, 85), spot(1, 6)], 0, 15.5, 70, every=9, wide=.01)
    p.stay("south", spot(0), 0, 18, 150)


def flight(p):
    p.town("Home", spot(0))
    p.town("Island", spot(1500, 300))
    p.stay("before", spot(0), 0, 9, 90)
    p.path(WAY, [spot(250, 50), spot(700, 140)], 0, 14, 35, every=3, wide=.01)
    p.stay("beach", spot(1500, 300), 1, 10, 200, wide=.3)
    p.stay("harbor", spot(1506, 303), 1, 18, 120)


def camera_without_gps(p):
    places_in_a_day(p)
    p.follow(share=.75)


def clock_behind(p):
    p.town("Port", spot(0))
    for d in range(3):
        for n, (hour, minutes) in enumerate(((9.5, 80), (13.5, 100), (18.5, 70))):
            p.stay(f"sight {d} {n}", spot(3 * n - 2, 2.2 * d), d, hour + p.rng.uniform(-.7, .7), minutes, wide=.12)
    p.follow(behind=timedelta(hours=p.rng.choice((-6, -2, -1, 1, 2, 5))))


def no_gps(p):
    for d in range(4):
        for n, (hour, minutes) in enumerate(((9.5, 100), (13.8, 60), (18, 130))):
            if (d + n) % 4:
                p.stay(f"outing {d} {n}", spot(0), d, hour, minutes, every=4, camera="camera", gps=False)


def no_gps_slowly(p):
    """Someone who takes a photo now and then, so a long break isn't the end of anything."""
    for d in range(3):
        p.stay(f"day {d}", spot(0), d, 9, 560, every=45, camera="camera", gps=False)


def no_gps_past_midnight(p):
    p.stay("dinner", spot(0), 0, 18, 80, every=4, camera="camera", gps=False)
    p.stay("party", spot(0), 0, 22.3, 210, every=6, camera="camera", gps=False)
    p.stay("walk", spot(0), 1, 13, 120, every=5, camera="camera", gps=False)


def road_trip(p):
    """A town a day or two, each walked through from sight to sight."""
    for d in range(7):
        town = spot(60 * d, 25 * (d % 3))
        p.town(f"Town {d}", town)
        p.path(f"town {d}", [town, spot(60 * d + .7, 25 * (d % 3) + .3), spot(60 * d + .4, 25 * (d % 3) + 1.1)], d, 11, 240, every=8)


def hike(p):
    p.town("Valley", spot(0))
    p.path("hike", [spot(0), spot(4, 3), spot(9, 4), spot(5, 1), spot(0)], 0, 8.5, 480, every=14, wide=.05)
    p.stay("dinner", spot(-6), 0, 20, 70, every=5, wide=.03)
    p.stay("chapel", spot(-3, 7), 1, 11, 60)


def apart_for_a_day(p):
    """Two people with a phone each, in different places at the same time."""
    p.town("Port", spot(0))
    p.town("Cape", spot(15))
    p.stay("both", spot(0), 0, 10, 120)
    for s in p.shots:
        s.camera = p.rng.choice(("phone", "phone 2"))
    p.stay("diving", spot(15), 1, 10, 240)
    p.stay("shopping", spot(1.5, 2), 1, 10.2, 220, camera="phone 2")


def a_bit_of_everything(p):
    """Two weeks at most: a base, days in town, a day trip, a fair on two days, a move and a camera that has no GPS."""
    p.town("City", spot(0))
    p.town("Palace town", spot(26, 5))
    p.town("Harbor", spot(-140, 60))
    sights = [spot(p.rng.uniform(1, 4) * p.rng.choice((-1, 1)), 1.8 * n - 3) for n in range(5)]
    for n, where in enumerate(sights):
        p.stay(f"sight {n}", where, n // 2, 10 + 5.5 * (n % 2), p.rng.uniform(50, 130), wide=.15)
    p.path("palaces", [spot(26, 5), spot(27, 5.4), spot(26.6, 6.5)], 3, 10.5, 330, every=8)
    for d in (4, 5):
        p.stay("fair", spot(5.5, 5.5), d, 14, 300, every=8, wide=.25)
    for d in range(6):
        p.stay("hotel", spot(0, .3), d, 21.5, 20, every=6, wide=.03)
    p.path(WAY, [spot(-10, 5), spot(-130, 55)], 6, 10, 90, every=14, wide=.01)
    p.stay("harbor", spot(-140, 60), 6, 13, 200, wide=.25)
    p.follow(share=.5)


def lunch_in_between(p):
    """A museum before and after lunch is one visit."""
    p.town("City", spot(0))
    p.stay("museum", spot(0), 0, 10, 110, every=4)
    p.stay("museum", spot(.05), 0, 13.7, 100, every=4)
    p.stay("river", spot(2), 0, 17, 90)


def walks_from_the_hotel(p):
    """Walks in different directions that all start at the door of the hotel."""
    p.town("Old town", spot(0))
    for d, (name, far) in enumerate((("north walk", spot(.3, 2.6)), ("east walk", spot(2.8, .2)), ("south walk", spot(-.4, -2.7)))):
        p.stay("hotel", spot(0), d, 8, 15, every=5, wide=.02)
        p.path(name, [spot(.15, .1), far], d, 10.5, 150, every=5, wide=.05)
        p.stay("hotel", spot(0), d, 21, 20, every=5, wide=.02)


def by_the_sea_all_week(p):
    """A week in one place, with one day somewhere else."""
    p.town("Resort", spot(0))
    p.town("Ruins", spot(40))
    for d in (0, 1, 3, 4, 5):
        p.stay("resort", spot(0), d, 11, 60, every=8, wide=.2)
        p.stay("resort", spot(.1), d, 19, 40, every=8, wide=.2)
    p.stay("ruins", spot(40), 2, 10.5, 180)


def anything(p):
    """Drawn at random, with nothing chosen to suit a method: where, when, how long, how often and with what."""
    r = p.rng
    base = spot(0)
    p.town("Base", base)
    camera, sights = r.random() < .5, []
    for d in range(r.randint(1, 8)):
        if r.random() < .15:
            base = spot(*(r.uniform(-300, 300) for _ in "xy"))
            p.town(f"Base {d}", base)
        away, hour, n = r.random() < .3, r.uniform(8.5, 11), 0
        middle = p.near(base, 60) if away else base
        if away:
            p.town(f"Away {d}", middle)
        if r.random() < .5:
            p.stay(f"hotel {base}", base, d, 7.8, 10, every=5, wide=.03)
        while hour < 20:
            minutes = r.choice((25, 50, 90, 150, 240))
            again = sights and not away and r.random() < .15
            name, where = r.choice(sights) if again else (f"visit {d} {n}", p.near(middle, r.choice((1.5, 3, 6))))
            if not away and apart_from(where, sights, name):
                sights.append((name, where))
            stops = [where, p.near(where, .8), p.near(where, 1)] if r.random() < .3 else [where]
            p.path(name, stops, d, hour, minutes, every=r.choice((3, 6, 12)), wide=r.choice((.04, .12, .25)))
            hour += minutes / 60 + r.uniform(.4, 2.5)
            n += 1
    if camera:
        p.follow(share=r.uniform(.3, .9), behind=timedelta(hours=r.choice((0, 0, 0, 1, -1, 7))))


def apart_from(where, sights, name):
    return all(parts.apart(where, other) > .8 for n, other in sights if n != name)


CASES = (places_in_a_day, one_after_another_in_one_place, next_door, several_days_with_nights_elsewhere, coming_back, home_base, drive, flight, camera_without_gps,
         clock_behind, no_gps, no_gps_slowly, no_gps_past_midnight, road_trip, hike, apart_for_a_day, lunch_in_between, walks_from_the_hotel,
         by_the_sea_all_week, a_bit_of_everything, anything)


def apple(plan):
    """Stands in for asking Apple: the town if there's one within 10 km, and a quarter of about 1.5 km across."""
    def stream(*args, lines=()):
        for n, line in enumerate(lines):
            at = tuple(map(float, line.split("\t")))
            name, where = min(plan.towns.items(), key=lambda t: parts.apart(t[1], at), default=("", at))
            quarter = "-".join(str(math.floor((v - m) * 111.2 / 1.5)) for v, m in zip(at, MIDDLE))
            yield {"key": n, "name": name if parts.apart(where, at) < 10 else "", "area": f"Quarter {quarter}" if name and parts.apart(where, at) < 10 else ""}
    return stream


def make(case, seed):
    plan = Plan(random.Random(f"{case.__name__} {seed}"))
    case(plan)
    return plan


def store(plan):
    """The trip as it is after an import, and {photo: activity}."""
    trip = Trip.objects.create(name=f"Made up {Trip.objects.count()} {id(plan)}", find_parts=True)
    source = Source.objects.create(trip=trip, kind=Source.FOLDER, label="Test", location="/nowhere")
    rows = [Media(trip=trip, source=source, filename=f"{n}.jpg", path=f"/nowhere/{n}", sha256=str(n), analyzed=True, taken_at=s.at, camera=s.camera,
                  latitude=s.where[0] if s.gps else None, longitude=s.where[1] if s.gps else None) for n, s in enumerate(plan.shots)]
    return trip, dict(zip((m.id for m in Media.objects.bulk_create(rows)), (s.truth for s in plan.shots)))


def score(truth, found):
    """How many photos are where they belong, how many activities were found, and how many parts are one too many.

    Each activity goes with the part it shares the most photos with, one to one. Photos taken on the way belong in no part.
    An activity counts as found when it and its part are mostly the same photos.
    """
    shared = Counter((t, found.get(i)) for i, t in truth.items() if t is not None and found.get(i) is not None)
    real, made = Counter(t for t in truth.values() if t is not None), Counter(p for p in found.values() if p is not None)
    pairs = {}
    for (t, p), n in shared.most_common():
        if t not in pairs and p not in pairs.values():
            pairs[t] = p
    right = sum(shared[pair] for pair in pairs.items()) + sum(t is None and found.get(i) is None for i, t in truth.items())
    good = sum(shared[t, p] / (real[t] + made[p] - shared[t, p]) >= .75 for t, p in pairs.items())
    return {"photos": right / len(truth), "activities": good / len(real), "extra": len(made) - len(pairs)}
