import gzip
import io
import json
import re
import threading
import zipfile
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock, skipUnless

import av
import numpy as np
from django.core.management import call_command
from PIL import Image

from media import analysis, files, finish, folders, parts, stop, system, tell, undo
from media.auth import UserError
from media.journey import land, make, paint, places, story, tones
from media.management.commands import worker
from media.models import Group, Job, Media, Source, Trip, Vote

from .base import SorterTest, quiet

NOON = datetime(2026, 5, 1, 12)
OFFLINE = mock.Mock(side_effect=OSError("No connection"))


def tiny(z, x, y):
    out = io.BytesIO()
    Image.new("RGB", (8, 8), "#1c6472").save(out, "WEBP")
    return out.getvalue()


def varint(n):
    out = b""
    while n > 127:
        out, n = out + bytes([n & 127 | 128]), n >> 7
    return out + bytes([n])


def field(n, value):
    return varint(n << 3) + varint(value) if isinstance(value, int) else varint(n << 3 | 2) + varint(len(value)) + value


class JourneyTest(SorterTest):
    def setUp(self):
        super().setUp()
        self.sign_in()
        self.source = Source.objects.create(trip=self.trip, kind=Source.FOLDER, label="Phone", location=str(self.root), managed=False)
        # Nothing here may reach a real server.
        p = mock.patch.object(land, "ask", OFFLINE)
        p.start()
        self.addCleanup(p.stop)
        OFFLINE.reset_mock()

    def photo(self, spot=None, part=None, at=NOON, choice=Vote.ALBUM, trip=None, **more):
        n = Media.objects.count() + 1
        trip = trip or self.trip
        m = Media.objects.create(trip=trip, source=self.source, filename=f"SECRET_{n}.JPG", path=str(self.root / f"SECRET_{n}.JPG"), sha256=f"{n:064}", taken_at=at, camera="Phone", analyzed=True, width=60, height=40,
                                 latitude=spot and spot[0], longitude=spot and spot[1], managed=False, color=[.6, .12, 30],
                                 part=part and trip.parts.get_or_create(name=part)[0], **{"part_fixed": bool(part), **more})
        home = analysis.folder(m.id)
        home.mkdir(parents=True, exist_ok=True)
        im = Image.new("RGB", (60, 40), (n * 40 % 255, 90, 120))
        exif = Image.Exif()
        exif[272] = "SECRET CAM"
        im.save(home / "view.jpg", exif=exif)
        if choice:
            Vote.objects.create(person=self.owner, media=m, choice=choice)
        return m

    def visits(self, *spots, trip=None, each=2):
        for k, spot in enumerate(spots):
            for n in range(each):
                self.photo(spot, f"Stop {k + 1}", NOON + timedelta(days=k, hours=n), trip=trip)

    def with_land(self):
        """The map is there already, without asking anyone."""
        self.trip.journey = {**self.trip.journey, "land": True}
        self.trip.save()
        for t in story.tiles_for(story.tell(self.trip)):
            land.save(paint.path(*t), tiny(*t))

    def ask(self, **data):
        r = self.post(f"/api/trips/{self.trip.id}/journey", data)
        self.assertEqual(r.status_code, 200, r.content)
        self.trip.refresh_from_db()
        return r.json()

    def work(self):
        with mock.patch("media.helper.build"):
            call_command("worker", once=True)
        return self.trip.jobs.order_by("-id").first()

    def made_page(self):
        """The page, without the video that a Mac would put in it."""
        with mock.patch.object(system, "MAC", False):
            made = make.make(self.trip, make.PAGE, quiet)
        return Path(made["file"])


class StoryTest(JourneyTest):
    def test_only_chosen_photos_go_in(self):
        self.visits((10, 20), (10, 21))
        self.photo((10, 20), "Stop 1", choice=Vote.REJECT)
        self.photo((10, 20), "Stop 1", choice=Vote.MAYBE)
        self.photo((10, 20), "Stop 1", choice=None)
        self.photo((10, 20), "Stop 1", state=Media.TRASHED)
        # In a split deck someone rescued it, but the owner said no.
        rescued = self.photo((10, 20), "Stop 1", choice=None)
        self.photo((10, 20), "Stop 1", error="Damaged")
        told = story.tell(self.trip)
        self.assertEqual([p["count"] for p in told["places"]], [2, 2])
        from media import choices
        self.trip.mode = Trip.SPLIT
        self.trip.save()
        with mock.patch.object(choices, "decided", return_value={rescued.id: Vote.ALBUM}):
            self.assertEqual(sum(p["count"] for p in story.tell(self.trip)["places"]), 1)
            Vote.objects.create(person=self.owner, media=rescued, choice=Vote.REJECT)
            self.assertEqual(story.tell(self.trip)["places"], [])

    def test_spots_are_blurred_unless_asked_otherwise(self):
        for spot in ((38.71667, -9.13333), (-16.85, -179.97), (69.65, 18.96), (0, 0)):
            blurred = story.blurred(spot, story.NEAR)
            self.assertLess(parts.apart(spot, blurred), .8)
            # Everything in the same square is in the same spot, so many photos don't say more than one.
            self.assertEqual(story.blurred(blurred, story.NEAR), blurred)
        self.assertEqual(story.blurred((38.716671, -9.1), story.EXACT), (38.71667, -9.1))
        self.visits((38.71667, -9.13333), (38.8, -9.4))
        at = lambda: {w[1] for w in story.tell(self.trip)["warm"]}
        exact = round(land.down(38.71667), 7)
        self.assertNotIn(exact, at())
        story.change(self.trip, {"near": story.EXACT})
        self.assertIn(exact, at())
        with self.assertRaises(UserError):
            story.change(self.trip, {"near": "everything"})

    def test_a_place_left_out_takes_what_gives_it_away(self):
        self.visits((10, 20), (10, 21), (10, 22))
        # On the way out of the door, in no place, and somewhere else.
        door, far = self.photo((10.005, 21), at=NOON + timedelta(days=1, hours=8)), self.photo((10, 21.5), at=NOON + timedelta(days=1, hours=9))
        home = self.trip.parts.get(name="Stop 2")
        self.assertEqual(story.tell(self.trip)["counts"]["loose"], 2)
        story.change(self.trip, {"parts": [home.id], "out": True})
        told = story.tell(self.trip)
        self.assertEqual([p["name"] for p in told["places"]], ["Stop 1", "Stop 3"])
        self.assertEqual(told["counts"]["loose"], 1)
        shown = {p["media"].id for p in told["photos"]}
        self.assertNotIn(door.id, shown)
        self.assertIn(far.id, shown)
        # The line goes by the one far away, because someone was there.
        self.assertTrue(told["places"][1]["known"])
        story.change(self.trip, {"media": [far.id], "out": True})
        self.assertFalse(story.tell(self.trip)["places"][1]["known"])

    def test_a_place_borrowed_from_a_photo_left_out_is_forgotten(self):
        phone = self.photo((10, 20), "Stop 1")
        camera = self.photo(None, "Stop 1", NOON + timedelta(minutes=5))
        self.assertEqual(sum(w[2] for w in story.tell(self.trip)["warm"]), 2)
        story.change(self.trip, {"media": [phone.id], "out": True})
        self.assertEqual(story.tell(self.trip)["counts"]["nowhere"], [{"id": camera.part_id, "name": "Stop 1", "count": 1}])

    def test_without_any_place_the_owner_says_where_once(self):
        self.visits(None, None)
        answer = self.client.get(f"/api/trips/{self.trip.id}/journey").json()
        self.assertEqual([p["placed"] for p in answer["places"]], [False, False])
        with self.assertRaisesMessage(UserError, "no place to show"):
            make.make(self.trip, make.PAGE, quiet)
        part = answer["places"][0]["id"]
        answer = self.ask(action="change", part=part, spot=story.world((38.8, -9.39)))
        self.assertEqual([p["placed"] for p in answer["places"]], [True, False])
        self.assertAlmostEqual(self.trip.parts.get(id=part).spot[0], 38.8, 4)
        self.assertEqual(answer["left"]["nowhere"][0]["count"], 2)
        # It stays when parts are looked for again, and when it's joined with another.
        self.trip.media.update(part_fixed=False)
        other = answer["places"][1]["id"]
        self.assertEqual(list(parts.untouched(self.trip).values_list("id", flat=True)), [other])
        parts.correct(self.trip, "merge", {"part": part, "into": other})
        self.assertAlmostEqual(self.trip.parts.get(id=other).spot[0], 38.8, 4)

    def test_over_the_date_line_it_takes_the_short_way(self):
        self.visits((-17.8, 177.4), (-16.8, -179.9), (-13.8, -171.8))
        told = story.tell(self.trip)
        xs = [p["x"] for p in told["places"]]
        self.assertLess(max(xs) - min(xs), .05)
        self.assertEqual(sorted(xs), xs)
        for p in told["places"][1:]:
            self.assertLess(max(q[0] for q in p["line"]) - min(q[0] for q in p["line"]), .05)
        tiles = story.tiles_for(told)
        self.assertTrue(all(0 <= x < 1 << z and 0 <= y < 1 << z for z, x, y in tiles))
        # From both ends of the map, and not everything in between.
        self.assertEqual({x for z, x, _ in tiles if z == 6} & {0, 63, 30}, {0, 63})

    def test_one_place_and_a_hundred(self):
        self.visits((10, 20))
        told = story.tell(self.trip)
        self.assertEqual([s["is"] for s in told["scenes"]], ["start", "go", "stay", "end"])
        self.assertNotIn("line", told["places"][0])
        self.assertEqual(told["count"], "2 photos")
        many = Trip.objects.create(name="Many")
        self.visits(*((40 + k % 7, k / 4) for k in range(100)), trip=many, each=1)
        told = story.tell(many)
        self.assertEqual(len(told["places"]), 100)
        self.assertLessEqual(len(story.tiles_for(told)), story.SQUARES)
        self.assertLess(told["seconds"], 280)
        for a, b in zip(told["scenes"], told["scenes"][1:]):
            self.assertAlmostEqual(a["at"] + a["for"], b["at"], 3)
            self.assertAlmostEqual(b["at"] * story.FPS, round(b["at"] * story.FPS), 1)

    def test_how_they_went_is_only_what_the_owner_said(self):
        self.visits((10, 20), (10, 21))
        self.assertEqual([p["how"] for p in story.tell(self.trip)["places"]], ["", ""])
        for part in self.trip.parts.all():
            story.change(self.trip, {"part": part.id, "how": "train"})
        # Nobody went to the first one.
        self.assertEqual([p["how"] for p in story.tell(self.trip)["places"]], ["", "train"])
        with self.assertRaises(UserError):
            story.change(self.trip, {"part": part.id, "how": "rocket"})

    def test_photos_of_a_place_differ(self):
        rng = np.random.default_rng(1)
        looks = [v / np.linalg.norm(v) for v in rng.normal(size=(3, 768)).astype(np.float32)]
        same = lambda k, n: (looks[k] + looks[2] * .1 * n).astype(np.float32).tobytes()
        group = Group.objects.create(trip=self.trip)
        door = [self.photo((10, 20), "Stop 1", NOON + timedelta(minutes=40 * n), Vote.SHARE, fingerprint=same(0, n), sharpness=n) for n in range(4)]
        bowls = [self.photo((10, 20), "Stop 1", NOON + timedelta(hours=5, seconds=n), fingerprint=looks[1].tobytes(), group=group) for n in range(2)]
        people = self.photo((10, 20), "Stop 1", NOON + timedelta(hours=8), fingerprint=looks[2].tobytes(), faces=[[.1, .1, .2, .2]])
        shots, _ = story.shots_in(self.trip, story.wishes(self.trip))
        chosen = [s.id for s in story.best(shots, 6)]
        # Fewer than there was room for, because the rest would only repeat them.
        self.assertEqual(len(chosen), 3)
        self.assertEqual(sum(m.id in chosen for m in door), 1)
        self.assertEqual(sum(m.id in chosen for m in bowls), 1)
        self.assertIn(people.id, chosen)
        self.assertEqual(len(story.best(shots, 1)), 1)

    def test_ticks_have_the_colors_of_the_app(self):
        # What `tickOf` in `frontend/lib/color.ts` gives.
        for color, tick in ((None, "#9a9ca3"), ([.6, .12, 30], "#fd9887"), ([.5, .2, 140], "#5daf4a"), ([.7, .05, 250], "#a3cffd"), ([.4, .01, 80], "#8b857c"), ([.8, .15, 95], "#ebc831")):
            self.assertEqual(tones.tick(color), tick)


class LandTest(JourneyTest):
    def test_nothing_is_asked_before_the_owner_says_so(self):
        self.visits((10, 20), (10, 21))
        base = f"/api/trips/{self.trip.id}/journey"
        self.assertEqual(self.client.get(base).json()["land"], False)
        self.assertEqual(self.client.get(f"{base}/preview").status_code, 200)
        self.assertEqual(self.client.get(f"{base}/square/3/1/1").status_code, 404)
        self.ask(action="make", what="page")
        self.assertIn("Get the map first", self.work().error)
        OFFLINE.assert_not_called()

    def test_only_whole_areas_are_asked_for(self):
        for z in (12, 13):
            area = set(land.around(z, 3901, 3150, land.CLOSEST))
            self.assertEqual(len(area), 4 ** (z - land.AREA))
            for x, y in {(x, y) for _, x, y in area}:
                # Whichever of them it was, it's the same question.
                self.assertEqual(set(land.around(z, x, y, land.CLOSEST)), area)
        self.assertEqual(land.around(9, 5, 6, land.CLOSEST), [(9, 5, 6)])
        self.assertTrue(all(z <= land.HIGHEST for z, _, _ in land.heights_for(13, 3901, 3150)[1]))
        # Files in the cache don't say where a trip was.
        self.assertNotRegex(str(paint.path(13, 3901, 3150).name), "3901|3150")

    def test_without_a_connection_it_says_so_and_can_go_on(self):
        self.visits((10, 20), (10, 21))
        with mock.patch.object(land.time, "sleep"):
            self.ask(action="land")
            job = self.work()
        self.assertEqual((job.state, job.error), (Job.FAILED, land.OFFLINE))
        self.with_land()
        # With the map here, it needs no connection any more.
        self.assertTrue(self.made_page().exists())

    def test_the_planet_is_read_the_way_it_is_written(self):
        # The example in the description of the format.
        self.assertEqual(land.tile_id(12, 3423, 1763), 19078479)
        self.assertEqual([land.tile_id(1, *t) for t in ((0, 0), (0, 1), (1, 1), (1, 0))], [1, 2, 3, 4])
        self.assertEqual(list(land.numbers(varint(5) + varint(300) + varint(2 ** 40))), [5, 300, 2 ** 40])
        entries = lambda rows: gzip.compress(b"".join(map(varint, [len(rows), *(b - a for a, b in zip([0] + [r[0] for r in rows], [r[0] for r in rows])), *(r[1] for r in rows), *(r[2] for r in rows), *(r[3] for r in rows)])))
        # Number, how many, length, and where: 0 is right behind the one before. The last is another list.
        leaf = entries([(5, 1, 3, 1)])
        root = entries([(0, 1, 4, 1), (1, 2, 2, 0), (5, 0, len(leaf), 1)])
        head = bytearray(127)
        head[:8], head[97], head[98] = b"PMTiles\x03", 2, 2
        for i, n in enumerate((127, len(root), 0, 0, 127 + len(root), len(leaf), 127 + len(root) + len(leaf))):
            head[8 + 8 * i:16 + 8 * i] = n.to_bytes(8, "little")
        file = bytes(head) + root + leaf + b"oneTWO"
        def get(url, start=None, length=None):
            return json.dumps([{"key": "20260101.pmtiles", "version": "4.1.0"}]).encode() if start is None else file[start:start + length]
        with mock.patch.object(land, "get", get):
            planet = land.Planet()
            self.assertEqual([planet.find(*t) for t in ((0, 0, 0), (1, 0, 0), (1, 0, 1), (1, 1, 1), (2, 0, 0))], [(0, 4), (4, 2), (4, 2), None, (0, 3)])

    def test_a_square_is_drawn_from_shapes_and_heights(self):
        """A square with land on its left half, a town, and heights that say the same everywhere."""
        zig = lambda n: (n << 1) ^ (n >> 31)
        shape = b"".join(map(varint, [9, 0, 0, 26, zig(2048), 0, 0, zig(4096), zig(-2048), 0, 15]))
        point = b"".join(map(varint, [9, zig(1024), zig(1024)]))
        def layer(called, form, geometry, **said):
            keys, values = list(said), list(said.values())
            tags = b"".join(varint(n) for k in range(len(keys)) for n in (k, k))
            return field(3, field(1, called.encode()) + field(2, field(2, tags) + field(3, form) + field(4, geometry)) + b"".join(field(3, k.encode()) for k in keys) + b"".join(field(4, field(1, v.encode())) for v in values) + field(5, 4096))
        land.save(land.path("map", (3, 4, 3)), gzip.compress(layer("earth", 3, shape, kind="earth") + layer("places", 1, point, kind="locality", name="Town")))
        out = io.BytesIO()
        Image.new("RGB", (256, 256), (128, 50, 0)).save(out, "PNG")
        for t in land.heights_for(3, 4, 3)[1]:
            land.save(land.path("heights", t), out.getvalue())
        paint.layers_here.cache_clear()
        a = np.asarray(Image.open(paint.square(3, 4, 3)).convert("RGB")).astype(int)
        self.assertEqual(a.shape, (512, 512, 3))
        left, right = a[200:300, 50:200].mean((0, 1)), a[200:300, 320:480].mean((0, 1))
        self.assertGreater(left[1], left[2])
        self.assertGreater(right[2], right[0] + 30)
        self.assertEqual([n[2] for n in paint.named({(3, 4, 3)})], ["Town"])

    def test_what_arrives_later_is_drawn(self):
        """Drawing a square asks for what's under the ones next to it, which may only be fetched with the next few."""
        t = 5, 7, 9
        self.assertIsNone(paint.heights(*t))
        self.assertEqual(paint.layers(t), {})
        out = io.BytesIO()
        Image.new("RGB", (256, 256), (130, 0, 0)).save(out, "PNG")
        land.save(land.path("heights", t), out.getvalue())
        land.save(land.path("map", t), gzip.compress(field(3, field(1, b"earth") + field(5, 4096))))
        self.assertEqual(paint.heights(*t).max(), 512)
        self.assertEqual(paint.layers(t), {"earth": []})

    def test_a_few_squares_come_with_the_heights_next_to_them(self):
        """Or a line would show where they meet the next few, and stay."""
        def fetched(few):
            got = []
            with mock.patch.object(land, "planet"), mock.patch.object(land, "height", lambda *t: got.append(t)):
                land.collect([(9, 100, 200)], lambda *_: None, few=few)
            return {t[1:] for t in got if t[0] == 9}
        self.assertEqual(fetched(False), {(100, 200)})
        self.assertEqual(fetched(True), {(x, y) for x in (99, 100, 101) for y in (199, 200, 201)})
        self.assertIn((3, 7, 0), land.beside([(3, 0, 0)]))

    def lists(self, **more):
        """What GeoNames would answer, and what it was asked."""
        def row(name, others="", lat=0., lon=0., kind="P", what="PPL", country="", people=0):
            return "\t".join(["1", name, name, others, str(lat), str(lon), kind, what, country, "", "", "", "", "", str(people), "", "", "", ""])
        towns = [row("Porto", "Oporto,Porto", 41.1, -8.6, country="PT", people=230000), row("Porto", "", -3.9, -42.7, country="BR", people=9000), row("Portoferraio", "", 42.8, 10.3, country="IT", people=11000),
                 row("Assouria", "Asuria,Port Asu", 31.5, -9.76, country="IS", people=69000), row("Tarmona", "", 31.3, -4.3, country="IS", people=20000), row("Oslo", "", 59.9, 10.7, country="NO", people=700000)]
        iceland = [row("Tarquena", "Tarquena,Torquena,Torquenna,Торкена,a,b,c", 31.099, -4.013, people=500), row("Torquena", "", 31.33, -4.28), row("Mount Chalden", "Mount Chalden", 31.15, -3.97, "T", "ERG"),
                   row("Torquena Hotel", "Hotel Torquena", 31.1, -4., "S", "HTL"), row("Rio Torquena", "", 31.1, -4., "H", "WAD"), row("Cöl Dan Marreddo", "Col Danmarreddo", 31.05, -7.13)]
        def zipped(name, rows):
            out = io.BytesIO()
            with zipfile.ZipFile(out, "w") as z:
                z.writestr(name, "\n".join(rows))
            return out.getvalue()
        have = {"cities500.zip": zipped("cities500.txt", towns), "IS.zip": zipped("IS.txt", iceland), "countryInfo.txt": b"#ISO\nIS\tISL\t354\tIC\tIceland\nBR\tBRA\t1\tBR\tBrazil\nPT\tPRT\t1\tPO\tPortugal\n", **more}
        asked = []
        def get(url, start=None, length=None):
            asked.append(url.rsplit("/", 1)[1])
            if asked[-1] not in have:
                raise UserError(land.OFFLINE)
            return have[asked[-1]]
        p = mock.patch.object(land, "get", get)
        p.start()
        self.addCleanup(p.stop)
        for cache in (places.lines, places.grid):
            cache.cache_clear()
            self.addCleanup(cache.cache_clear)
        return asked

    def test_towns_are_looked_up_here(self):
        asked = self.lists()
        self.assertEqual([t["country"] for t in places.search("porto")], ["PT", "BR", "IT"])
        self.assertEqual(places.search("Oporto")[0]["country"], "PT")
        self.assertEqual([t["country"] for t in places.search("Porto, BR")], ["BR"])
        self.assertEqual([t["country"] for t in places.search("Porto, Brazil")], ["BR"])
        self.assertEqual(places.search("x"), [])
        # Each list is fetched once, except for Brazil's, which wasn't there.
        self.assertEqual({n: asked.count(n) for n in asked}, {"cities500.zip": 1, "countryInfo.txt": 1, "BR.zip": 2})

    def test_small_places_and_other_spellings_are_found_in_the_country_of_the_trip(self):
        self.lists()
        first = lambda name: next(((p["name"], p["near"]) for p in places.search(name, countries=["IS"])), None)
        for name in ("Torquena", "torquena desert", "Torkena", "TORQUENA DUNES"):
            self.assertEqual(places.search(name, countries=["IS"])[0]["spot"], [31.099, -4.013], name)
        self.assertEqual(first("Torquena"), ("Torquena (Tarquena)", "Tarmona"))
        self.assertEqual(first("mount shalden")[0], "Mount Chalden")
        self.assertEqual(first("Aisouria"), ("Assouria", ""))
        self.assertEqual(first("col dan maredu")[0], "Cöl Dan Marreddo")
        self.assertIsNone(first("Nowhere at all"))
        self.assertNotIn("Torquena Hotel", [p["name"] for p in places.search("Torquena", countries=["IS"])])

    def test_which_country_a_trip_was_in(self):
        self.lists()
        self.assertEqual(places.countries_of("Iceland 2026"), ["IS"])
        self.assertEqual(places.countries_of("Holiday", [[31.4, -9.7], [31.2, -4.2]]), ["IS"])
        # "ASL" sounds like Oslo, which is no reason to look in Norway.
        self.assertEqual(places.countries_of("Holiday", [], ["Assouria", "ASL"]), ["IS"])
        self.assertEqual(places.countries_of("Holiday"), [])

    def test_a_list_that_cant_be_fetched_is_left_out(self):
        self.lists(**{"IS.zip": None})
        self.assertEqual(places.search("Assouria", countries=["IS"])[0]["name"], "Assouria")
        with mock.patch.object(land, "get", side_effect=UserError(land.OFFLINE)):
            self.assertEqual(places.countries_of("Holiday"), [])

    def test_the_owner_searches_and_nobody_hears_the_name(self):
        asked = self.lists()
        self.trip.name = "Iceland"
        self.trip.save()
        found = self.ask(action="search", name="Torkena")["towns"][0]
        self.assertEqual((found["name"], found["near"], found["country"]), ("Torquena (Tarquena)", "Tarmona", "Iceland"))
        self.assertEqual(sorted(set(asked)), ["IS.zip", "cities500.zip", "countryInfo.txt"])

    def test_the_planet_is_only_opened_once_an_hour(self):
        with mock.patch.object(land, "Planet") as planet:
            self.assertIs(land.planet(), land.planet())
            self.assertEqual(planet.call_count, 1)
            with mock.patch.object(land.time, "time", return_value=land.time.time() + 3700):
                land.planet()
            self.assertEqual(planet.call_count, 2)
        land.KNOWN.clear()


class MakeTest(JourneyTest):
    def setUp(self):
        super().setUp()
        self.visits((10.1234, 20.5678), (10, 21))
        self.trip.name = "Nice </script><b>"
        self.with_land()

    def test_the_page_holds_everything_and_gives_nothing_else_away(self):
        path = self.made_page()
        page = path.read_text()
        self.assertEqual(path.parent, make.folder(self.trip))
        for secret in ("SECRET", "20.5678", "10.1234", str(self.root)):
            self.assertNotIn(secret, page)
        # Nothing is loaded from anywhere. Links are only followed by someone who presses them.
        self.assertEqual(set(re.findall(r'(?:src|href)="(https?:[^"]+)"', page)), {"https://www.openstreetmap.org/copyright", "https://github.com/tilezen/joerd/blob/master/docs/attribution.md"})
        self.assertIn("default-src 'none'", page)
        self.assertIn("OpenStreetMap", page)
        self.assertNotIn("<b>", page)
        said = json.loads(re.search(r'id="story">(.*?)</script>', page)[1])
        self.assertEqual(said["title"], self.trip.name)
        self.assertEqual(len(json.loads(re.search(r'id="land">(.*?)</script>', page)[1])), len(story.tiles_for(story.tell(self.trip))))
        pictures = re.findall(r'src="data:image/jpeg;base64,([^"]+)"', page)
        self.assertEqual(len(pictures), 4)
        import base64
        for p in pictures:
            with Image.open(io.BytesIO(base64.b64decode(p))) as im:
                self.assertFalse(im.getexif() or im.info.get("icc_profile"))

    def test_the_page_can_be_used_without_seeing_or_touching_the_map(self):
        path = self.made_page()
        page = path.read_text()
        # What's drawn on the map is a picture, so the map itself opens the photos of the place it's at.
        self.assertRegex(page, r'<canvas id="map" role="button" tabindex="0" aria-label="[^"]+"')
        self.assertIn("map.onkeydown", page)
        self.assertIn("Open the photos of", page)
        self.assertRegex(page, r'<video id="video" aria-label="[^"]+"')
        # Without a value it says nothing, so nobody hears which place is on.
        self.assertNotIn("toggleAttribute('aria-current'", page)

    def test_an_edited_page_stays(self):
        first = self.made_page()
        self.assertEqual(self.made_page(), first)
        self.assertEqual(len(list(first.parent.iterdir())), 1)
        first.write_text("Mine now")
        with self.assertRaisesMessage(UserError, "was edited"):
            make.remove(self.trip, make.PAGE)
        second = self.made_page()
        self.assertNotEqual(second, first)
        self.assertEqual(first.read_text(), "Mine now")
        make.remove(self.trip, make.PAGE)
        self.assertEqual([p.name for p in first.parent.iterdir()], [first.name])
        # Something of the owner's with the same name is never replaced either.
        first.unlink()
        make.folder(self.trip).mkdir(exist_ok=True)
        (make.folder(self.trip) / first.name).write_text("Theirs")
        self.assertNotEqual(self.made_page().read_text(), "Theirs")
        self.assertEqual((make.folder(self.trip) / first.name).read_text(), "Theirs")

    def test_a_page_saved_while_the_new_one_gets_its_name_stays(self):
        """An editor still had it open, so it writes to the file under its hidden name."""
        first, real = self.made_page(), files.sync_folder
        story.change(self.trip, {"near": story.EXACT})
        self.with_land()

        def saves(folder, *args):
            for p in folder.glob(f"{make.EARLIER}*"):
                p.write_text("Mine now")
            return real(folder, *args)
        with mock.patch.object(make.files, "sync_folder", saves):
            second = self.made_page()
        self.assertEqual(second, first)
        mine = [p for p in first.parent.iterdir() if p != first]
        self.assertEqual([p.read_text() for p in mine], ["Mine now"])
        self.assertFalse(mine[0].name.startswith("."))
        self.assertIn(f"your version is {mine[0].name} now", tell.unseen(self.trip)[0]["problem"])

    def test_a_crash_between_the_log_and_the_name_leaves_the_old_one(self):
        first = self.made_page()
        old = first.read_text()
        story.change(self.trip, {"near": story.EXACT})
        self.with_land()
        with mock.patch.object(make.files, "give_free_name", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            self.made_page()
        self.assertFalse(first.exists())
        # Making it again, or opening the app, gives the old one its name back.
        make.clear(self.trip)
        self.assertEqual(first.read_text(), old)
        self.assertEqual(self.made_page(), first)
        self.assertEqual(list(first.parent.iterdir()), [first])

    def test_one_that_an_editor_saves_at_the_last_moment_stays(self):
        first = self.made_page()
        story.change(self.trip, {"near": story.EXACT})
        self.with_land()
        real = make.files.give_name

        def saved(temp, path):
            real(temp, path)
            if path.name.startswith(make.EARLIER):
                first.write_text("Saved just now")
        with mock.patch.object(make.files, "give_name", saved):
            second = self.made_page()
        self.assertNotEqual(first, second)
        self.assertEqual(first.read_text(), "Saved just now")

    def test_a_file_that_a_trip_uses_is_never_replaced_or_removed(self):
        page = self.made_page()
        m = self.photo(None, choice=None)
        Media.objects.filter(id=m.id).update(path=str(page))
        with self.assertRaisesMessage(UserError, "a trip uses it"):
            make.remove(self.trip, make.PAGE)
        story.change(self.trip, {"near": story.EXACT})
        self.with_land()
        old = page.read_text()
        self.assertNotEqual(self.made_page(), page)
        self.assertEqual(page.read_text(), old)

    def test_it_says_when_the_trip_changed(self):
        self.made_page()
        made = lambda: self.client.get(f"/api/trips/{self.trip.id}/journey").json()["made"]
        self.assertEqual([(m["what"], m["changed"], m["edited"]) for m in made()], [("page", False, False)])
        Vote.objects.filter(media=self.trip.media.first()).update(choice=Vote.REJECT)
        self.assertEqual([m["changed"] for m in made()], [True])

    def test_finishing_and_undoing_leave_it_alone(self):
        page = self.made_page()
        for m in self.trip.media.all():
            Image.new("RGB", (60, 40), (m.id * 9 % 255, 5, 5)).save(m.path)
        finish.finish(self.trip, quiet)
        self.assertTrue(page.exists())
        # It isn't in the album, so it never uploads and unlocks nothing.
        self.assertFalse([p for p in folders.album_files(self.trip)[0] if "Journey" in str(p)])
        self.assertTrue(undo.undo_last(self.trip))
        self.assertTrue(page.exists())
        self.assertIsNone(self.trip.album_verified_at)

    def test_stopping_halfway_leaves_only_what_was_there(self):
        first = self.made_page()
        old = first.read_text()
        story.change(self.trip, {"near": story.EXACT})
        self.with_land()
        self.ask(action="make", what="page")
        job, flag = self.trip.jobs.get(), threading.Event()
        real = make.copy_of

        def halfway(*args):
            self.assertEqual(self.post(f"/api/jobs/{job.id}/stop").json(), {"state": "stopping"})
            flag.set()
            # Until the thread that watches has seen it.
            stop.asked.wait(5)
            return real(*args)
        with mock.patch.object(worker, "asked", lambda j: flag.is_set()), mock.patch.object(stop, "EVERY", .02), mock.patch.object(system, "MAC", False), mock.patch.object(make, "copy_of", halfway):
            self.work()
        job.refresh_from_db()
        self.assertEqual((job.state, job.error), (Job.STOPPED, ""))
        self.assertEqual(first.read_text(), old)
        self.assertEqual(list(first.parent.iterdir()), [first])

    def test_one_that_waits_is_taken_out_of_the_line(self):
        self.ask(action="make", what="page")
        job = self.trip.jobs.get()
        self.assertEqual(self.post(f"/api/jobs/{job.id}/stop").json(), {"state": "stopped"})
        self.work()
        self.assertFalse(make.folder(self.trip).exists())

    def test_closing_the_app_halfway_is_tidied_up(self):
        for state, ends in ((Job.RUNNING, Job.FAILED), (Job.STOPPING, Job.STOPPED)):
            job = Job.objects.create(trip=self.trip, kind=Job.JOURNEY, state=state, params={"what": "page"})
            make.folder(self.trip).mkdir(parents=True, exist_ok=True)
            half = make.folder(self.trip) / f"{make.MAKING}.html"
            half.write_text("half")
            worker.recover()
            job.refresh_from_db()
            self.assertEqual((job.state, half.exists()), (ends, False))

    def test_a_server_without_webkit_says_so(self):
        with mock.patch.object(system, "MAC", False), self.assertRaisesMessage(UserError, "only be made on a Mac"):
            make.make(self.trip, make.TALL, quiet)
        self.assertFalse(make.folder(self.trip).exists())

    @skipUnless(system.MAC, "Needs WebKit")
    def test_the_video_plays_from_start_to_end(self):
        told = {**story.tell(self.trip), "seconds": 1}
        with mock.patch.dict(make.SHAPES, {make.TALL: (360, 640, 1)}):
            out = self.root / "out.mp4"
            make.film_of(told, make.TALL, out, quiet)
        with av.open(str(out)) as v:
            s = v.streams.video[0]
            frames = [f.to_ndarray(format="rgb24") for f in v.decode(s)]
            self.assertEqual((s.codec_context.name, s.codec_context.width, s.codec_context.height, s.average_rate, len(frames)), ("h264", 360, 640, 30, 30))
        # The sea is there from the first frame, and the title fades in.
        self.assertGreater(frames[0].mean(), 40)
        self.assertGreater(int(frames[-1][60:110, 20:200].max()), int(frames[0][60:110, 20:200].max()) + 60)
