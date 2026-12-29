from datetime import datetime, timedelta
from unittest import mock

from media import finish, parts
from media.auth import UserError
from media.models import Job, Media, Part, Source, Trip

from .base import SorterTest, quiet

# Made up, about 25 km from each other.
CITY, HILLS, COAST = (10.0, 20.0), (10.2, 20.1), (10.0, 20.3)
NAMES = {CITY: "Old town", HILLS: "Hills", COAST: "Coast"}
DAY = datetime(2026, 5, 1, 9)


def by_name(*args, lines=()):
    """Stands in for asking Apple."""
    for n, line in enumerate(lines):
        at = tuple(map(float, line.split("\t")))
        yield {"key": n, "name": next((name for spot, name in NAMES.items() if parts.apart(at, spot) < 2), "")}


class PartsTest(SorterTest):
    def setUp(self):
        super().setUp()
        self.source = Source.objects.create(trip=self.trip, kind=Source.FOLDER, label="Test", location="/nowhere")
        Trip.objects.update(find_parts=True)
        self.made = 0
        p = mock.patch("media.parts.helper.stream", side_effect=by_name)
        self.apple = p.start()
        self.addCleanup(p.stop)

    def shoot(self, hour, spot=None, n=4, every=5, **fields):
        """A few photos taken from an hour after the start of the trip, some minutes apart."""
        out = []
        for i in range(n):
            self.made += 1
            lat, lon = spot or (None, None)
            out.append(Media.objects.create(trip=self.trip, source=self.source, filename=f"P{self.made}.jpg", path=f"/nowhere/{self.made}", sha256=str(self.made), analyzed=True,
                                            taken_at=DAY + timedelta(hours=hour, minutes=i * every), latitude=spot and lat + i * .001, longitude=lon, **fields).id)
        return out

    def find(self):
        return parts.find(self.trip, quiet)

    def where(self):
        """{name: photos}, with suggestions under an empty name."""
        out = {}
        for i, name in Media.objects.exclude(part=None).order_by("id").values_list("id", "part__name"):
            out.setdefault(name, []).append(i)
        return out

    def correct(self, action, **data):
        parts.correct(self.trip, action, data)

    def test_several_places_in_a_day_and_one_place_over_days(self):
        morning, noon, evening = self.shoot(0, CITY), self.shoot(3, HILLS), self.shoot(8, CITY)
        later = self.shoot(48, CITY) + self.shoot(50, COAST)
        self.assertEqual(self.find(), {"parts": 3, "unnamed": 0})
        self.assertEqual(self.where(), {"Old town": morning + evening + later[:4], "Hills": noon, "Coast": later[4:]})
        self.assertEqual(list(parts.named(self.trip).values()), ["Old town", "Hills", "Coast"])

    def test_a_camera_without_gps_follows_the_phone(self):
        self.shoot(0, CITY)
        self.shoot(3, HILLS)
        near, between = self.shoot(3.5, every=1), self.shoot(1.8, n=2, every=1)
        self.find()
        self.assertTrue(set(near) <= set(self.where()["Hills"]))
        # Too long after one place and too long before the next to say.
        self.assertFalse(Media.objects.filter(id__in=between).exclude(part=None).exists())

    def test_without_any_place_long_breaks_split_it_into_suggestions(self):
        a, b, c = self.shoot(0), self.shoot(5), self.shoot(24)
        self.shoot(30, n=2)
        self.assertEqual(self.find(), {"parts": 0, "unnamed": 3})
        self.assertEqual([p["count"] for p in parts.parts_in(self.trip)], [4, 4, 4])
        self.assertEqual(self.where()[""], a + b + c)
        self.assertEqual(parts.named(self.trip), {})
        self.apple.assert_not_called()

    def test_only_rounded_places_are_sent(self):
        self.shoot(0, (10.123456, 20.654321))
        self.find()
        self.assertEqual(self.apple.call_args.kwargs["lines"], ["10.125\t20.654"])

    def test_apple_out_of_reach_leaves_places_to_name(self):
        self.shoot(0, CITY)
        self.shoot(3, HILLS)
        with mock.patch("media.parts.helper.stream", side_effect=UserError("Offline")):
            self.assertEqual(self.find(), {"parts": 0, "unnamed": 2})
        # Looking again asks again, and doesn't suggest the same ones twice.
        self.assertEqual(self.find(), {"parts": 2, "unnamed": 0})
        self.assertEqual(Part.objects.count(), 2)

    def test_what_the_owner_changed_stays_after_an_import(self):
        city, hills, coast = self.shoot(0, CITY), self.shoot(3, HILLS), self.shoot(6, COAST)
        self.find()
        ids = {p.name: p.id for p in Part.objects.all()}
        self.correct("name", part=ids["Hills"], name="  Palace   day ")
        self.correct("put", part=ids["Hills"], media=[city[0]])
        self.correct("take", media=[city[1]])
        self.correct("remove", part=ids["Coast"])
        new = self.shoot(3.4, HILLS) + self.shoot(0.5, CITY)
        self.find()
        self.assertEqual(self.where(), {"Old town": city[2:] + new[4:], "Palace day": [city[0], *hills, *new[:4]]})
        self.assertFalse(Media.objects.filter(id__in=coast).exclude(part=None).exists())

    def test_new_photos_join_a_merged_part_by_the_photos_in_it(self):
        self.shoot(0, HILLS)
        self.shoot(3, COAST)
        self.find()
        hills, coast = Part.objects.get(name="Hills"), Part.objects.get(name="Coast")
        self.correct("merge", part=hills.id, into=coast.id)
        new = self.shoot(72, HILLS)
        self.find()
        self.assertEqual(list(self.where()), ["Coast"])
        self.assertTrue(set(new) <= set(self.where()["Coast"]))

    def test_the_same_name_joins_and_keeps_an_album(self):
        a, b = self.shoot(0, CITY), self.shoot(3, HILLS)
        self.find()
        old = Part.objects.get(name="Old town")
        Part.objects.filter(id=old.id).update(google_album_id="A2", google_album_url="https://photos.google.com/a")
        self.correct("name", part=old.id, name="hills")
        self.assertEqual(self.where(), {"Hills": a + b})
        self.assertEqual(Part.objects.get().google_album_id, "A2")

    def test_wrong_changes_are_refused_and_change_nothing(self):
        photos = self.shoot(0, CITY)
        self.find()
        part = Part.objects.get()
        for action, data, words in (("name", {"part": part.id, "name": "  "}, "Enter a name"), ("name", {"part": 999, "name": "x"}, "changed meanwhile"),
                                    ("merge", {"part": part.id, "into": part.id}, "different"), ("put", {"media": photos}, "Enter a name"), ("nope", {}, "Unknown")):
            with self.assertRaisesMessage(UserError, words):
                self.correct(action, **data)
        self.assertEqual(self.where(), {"Old town": photos})
        # Photos of another trip are left alone.
        other = Trip.objects.create(name="Other")
        parts.correct(other, "take", {"media": photos})
        self.assertEqual(self.where(), {"Old town": photos})

    def test_clips_rejects_and_broken_files(self):
        photos = self.shoot(0, CITY)
        clip = Media.objects.create(trip=self.trip, source=self.source, filename="c.mov", path="/nowhere/c", sha256="c", analyzed=True, kind="video", still_id=photos[0], latitude=10, longitude=20, taken_at=DAY)
        broken = self.shoot(0, CITY, n=1, error="Damaged")
        self.find()
        self.assertEqual(self.where(), {"Old town": photos})
        self.assertFalse(Media.objects.filter(id__in=[clip.id, *broken]).exclude(part=None).exists())

    def test_runs_after_imports_only_once_asked_for(self):
        Trip.objects.update(find_parts=False)
        self.shoot(0, CITY)
        parts.later(self.trip)
        self.assertFalse(Job.objects.exists())
        self.sign_in()
        self.assertEqual(self.post(f"/api/trips/{self.trip.id}/parts", {"action": "find"}).json()["job"]["state"], "queued")
        Job.objects.all().delete()
        parts.later(self.trip)
        parts.later(self.trip)
        self.assertEqual([j.kind for j in Job.objects.all()], ["parts"])

    def test_what_each_person_hears(self):
        photos = self.shoot(0, CITY)
        self.shoot(24)
        self.sign_in()
        before = self.trip.revision
        self.find()
        url = f"/api/trips/{self.trip.id}"
        shown = self.client.get(f"{url}/parts").json()
        self.assertEqual([(p["name"], p["count"], p["days"]) for p in shown["parts"]], [("Old town", 4, ["2026-05-01"]), ("", 4, ["2026-05-02"])])
        self.assertNotIn("latitude", str(shown))
        self.sign_in(self.friend)
        self.assertEqual([p["name"] for p in self.client.get(url).json()["parts"]], ["Old town"])
        news = self.client.get(f"{url}/changes?since={before}").json()["media"]
        # A suggestion without a name is only for the owner.
        self.assertEqual([m["id"] for m in news if m["part"]], photos)
        for r in (self.client.get(f"{url}/parts"), self.post(f"{url}/parts", {"action": "take", "media": photos})):
            self.assertEqual(r.status_code, 403)

    def test_albums_are_behind_only_when_a_named_part_changes(self):
        self.shoot(0)
        self.find()
        self.trip.refresh_from_db()
        self.assertFalse(self.trip.parts_changed)
        self.correct("name", part=Part.objects.get().id, name="Walk")
        self.trip.refresh_from_db()
        self.assertTrue(self.trip.parts_changed)

    def test_finishing_remembers_which_file_is_which_photo(self):
        Media.objects.all().delete()
        self.photos(3)
        self.bring_in()
        self.vote(["album", "share", "reject"])
        first = self.trip.media.order_by("taken_at").first()
        self.correct("put", media=[first.id], name="Walk")
        finish.finish(self.trip, quiet)
        self.assertEqual(finish.album_names(self.trip)["DSC_0000"], first.id)
        self.assertEqual(len(finish.album_names(self.trip)), 2)
        finish.undo_last(self.trip)
        self.assertEqual(finish.album_names(self.trip), {})
