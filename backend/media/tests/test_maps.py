import os
from datetime import timedelta
from unittest import mock

from django.conf import settings

from media import maps, parts
from media.auth import UserError
from media.models import Media, Part, Source, Trip

from .base import SorterTest
from .test_parts import CITY, COAST, DAY, HILLS


class MapsTest(SorterTest):
    """The helper is faked, so nothing here asks Apple for anything. It puts the first place at 60, 60 and each next one 100 further."""

    def setUp(self):
        super().setUp()
        self.source = Source.objects.create(trip=self.trip, kind=Source.FOLDER, label="Test", location="/nowhere")
        Trip.objects.update(find_parts=True)
        self.asked, self.pins = [], None

        def run(name, out, w, h, lines=()):
            self.asked.append((name, w, h, lines))
            out.write_bytes(b"\xff\xd8" + bytes(w * h))
            return [{"pins": self.pins or [[60.04 + 100 * n, 60] for n in range(len(lines))]}]

        p = mock.patch("media.maps.helper.run", side_effect=run)
        p.start()
        self.addCleanup(p.stop)
        self.sign_in()
        self.url = f"/api/trips/{self.trip.id}/map"

    def shoot(self, minute, spot=None, part=None, **fields):
        n = Media.objects.count()
        lat, lon = spot or (None, None)
        return Media.objects.create(trip=self.trip, source=self.source, filename=f"{n}.jpg", path=f"/nowhere/{n}", sha256=str(n), analyzed=True, taken_at=DAY + timedelta(minutes=minute),
                                    latitude=lat, longitude=lon, part=part, **fields)

    def part(self, name):
        return Part.objects.create(trip=self.trip, name=name)

    def test_nothing_is_asked_before_the_owner_asks_for_parts(self):
        photo = self.shoot(0, CITY)
        Trip.objects.update(find_parts=False)
        self.assertEqual(self.client.get(f"{self.url}?photo={photo.id}").json(), {"map": None, "pins": [], "off": True})
        for query in ("", "?part=1"):
            r = self.client.get(self.url + query)
            self.assertEqual((r.status_code, "Find the parts" in r.json()["error"]), (400, True))
        self.assertEqual(self.asked, [])

    def test_only_the_owner_sees_maps(self):
        self.shoot(0, CITY, self.part("City"))
        key = self.client.get(self.url).json()["map"]["key"]
        self.assertEqual(self.client.get(f"{self.url}/{key}").status_code, 200)
        self.sign_in(self.friend)
        self.assertEqual([self.client.get(u).status_code for u in (self.url, f"{self.url}/{key}")], [403, 403])

    def test_parts_as_pins_and_the_ones_without_a_place(self):
        city, hills, lost = self.part("City"), self.part("Hills"), self.part("Cellar")
        for n in range(3):
            self.shoot(n, CITY, city)
        self.shoot(200, HILLS, hills)
        self.shoot(900, None, lost)
        got = self.client.get(self.url + "?wide=371").json()
        self.assertEqual(got["pins"], [{"x": 60.0, "y": 60, "parts": [city.id], "count": 3, "lent": 0}, {"x": 160.0, "y": 60, "parts": [hills.id], "count": 1, "lent": 0}])
        self.assertEqual((got["nowhere"], got["outside"], got["map"]["w"], got["map"]["h"]), ([lost.id], 0, 360, 270))
        # Only the ones asked for, which is how pins that were too close are told apart.
        self.client.get(f"{self.url}?only={hills.id}")
        self.assertEqual(self.asked[-1][3], ["10.200000\t20.100000"])

    def test_coordinates_stay_on_the_mac(self):
        part = self.part("City")
        photo = self.shoot(0, (10.123456, 20.654321), part)
        for query in ("", f"?part={part.id}", f"?photo={photo.id}"):
            r = self.client.get(self.url + query)
            self.assertEqual(r.status_code, 200)
            for piece in ("10.12", "20.65", "latitude", "longitude"):
                self.assertNotIn(piece, r.content.decode())
        names = [f.name for f in maps.folder().iterdir()]
        kept = "".join(names + [f.read_text() for f in maps.folder().glob("*.json")])
        self.assertNotIn("10.12", kept)

    def test_borrowed_places_and_none_are_told_apart(self):
        part = self.part("City")
        self.shoot(0, CITY, part)
        near, lost = self.shoot(12, None, part), self.shoot(600, None, part)
        got = self.client.get(f"{self.url}?part={part.id}").json()
        self.assertEqual((got["own"], got["lent"], got["none"]), (1, 1, 1))
        self.assertEqual([(p["count"], p["lent"]) for p in got["pins"]], [(1, 0), (1, 1)])
        self.assertEqual([self.client.get(f"{self.url}?photo={m.id}").json()["minutes"] for m in (near, lost)], [12, None])
        self.assertIsNone(self.client.get(f"{self.url}?photo={lost.id}").json()["map"])

    def test_a_part_that_only_borrowed_its_place_says_so(self):
        part = self.part("City")
        self.shoot(0, CITY)
        self.shoot(5, None, part)
        self.assertEqual(self.client.get(self.url).json()["pins"], [{"x": 60.0, "y": 60, "parts": [part.id], "count": 1, "lent": 1}])

    def test_pins_that_would_overlap_become_one(self):
        ids = [self.part(n).id for n in ("City", "Hills", "Coast")]
        for i, spot in zip(ids, (CITY, HILLS, COAST)):
            for n in range(1 + (i == ids[1])):
                self.shoot(100 * i + n, spot, Part.objects.get(id=i))
        self.pins = [[100, 100], [120, 110], None]
        got = self.client.get(self.url).json()
        self.assertEqual(got["pins"], [{"x": 120, "y": 110, "parts": [ids[1], ids[0]], "count": 3, "lent": 0}])
        self.assertEqual(got["outside"], 1)

    def test_a_map_is_drawn_once_until_it_changes_or_gets_old(self):
        part = self.part("City")
        self.shoot(0, CITY, part)
        first = self.client.get(self.url).json()["map"]["key"]
        self.assertEqual(self.client.get(self.url).json()["map"]["key"], first)
        self.assertEqual(len(self.asked), 1)
        os.utime(maps.path(self.trip, first), (0, 0))
        self.client.get(self.url)
        self.assertEqual(len(self.asked), 2)
        self.shoot(60, HILLS, self.part("Hills"))
        self.assertNotEqual(self.client.get(self.url).json()["map"]["key"], first)
        # One that's nearly empty is asked for again soon, because it may have been drawn without a connection.
        old = maps.path(self.trip, first)
        old.write_bytes(b"tiny")
        os.utime(old, (old.stat().st_mtime - 3600,) * 2)
        self.assertFalse(maps.fresh(old, (600, 300)))

    def test_apple_out_of_reach_says_so_and_keeps_nothing(self):
        self.shoot(0, CITY, self.part("City"))
        with mock.patch("media.maps.helper.run", side_effect=UserError("Apple didn't send the map")):
            r = self.client.get(self.url)
        self.assertEqual((r.status_code, r.json()["error"]), (400, "Apple didn't send the map"))
        self.assertEqual(self.client.get(self.url).status_code, 200)

    def test_a_trip_without_any_place_asks_for_nothing(self):
        part = self.part("Walk")
        photo = self.shoot(0, None, part)
        self.assertEqual(self.client.get(self.url).json(), {"map": None, "pins": [], "nowhere": [part.id]})
        self.assertEqual(self.client.get(f"{self.url}?part={part.id}").json(), {"map": None, "pins": [], "own": 0, "lent": 0, "none": 1})
        self.assertIsNone(self.client.get(f"{self.url}?photo={photo.id}").json()["map"])
        self.assertEqual(self.asked, [])

    def test_a_picture_of_another_trip_isnt_shown(self):
        self.shoot(0, CITY, self.part("City"))
        key = self.client.get(self.url).json()["map"]["key"]
        other = Trip.objects.create(name="Other", find_parts=True)
        self.assertEqual(self.client.get(f"/api/trips/{other.id}/map/{key}").status_code, 404)
        self.assertEqual(settings.CACHE_DIR / "maps", maps.folder())
        self.assertEqual(parts.usable(other).count(), 0)
