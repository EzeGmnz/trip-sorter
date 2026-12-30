"""Cameras whose clock was wrong: what gets another time, that taking it off is exact, and what's in the copies."""
import os
import struct
from datetime import date, datetime, timedelta
from pathlib import Path
from unittest import mock

import pillow_heif
from PIL import Image

from media import analysis, away, choices, clock, files, finish, folders, formats, google, importer, parts, redate, undo
from media.auth import UserError
from media.google import store
from media.models import Clock, Job, Media, Source, Trip, Upload, Vote

from .base import SorterTest, picture, quiet
from .samples import clip
from .test_away import AwayCase
from .test_google import FakeGoogle

NIGHT = datetime(2026, 4, 30, 23, 30)
# Each with what it becomes: over midnight and a month's end, the hour that summer time skips, a leap day, and a year's end.
MOMENTS = [(NIGHT, timedelta(hours=1), datetime(2026, 5, 1, 0, 30)), (datetime(2026, 3, 29, 1, 30), timedelta(hours=2), datetime(2026, 3, 29, 3, 30)),
           (datetime(2028, 2, 28, 23, 59, 59), timedelta(seconds=1), datetime(2028, 2, 29)), (datetime(2028, 3, 1, 5), timedelta(days=-1), datetime(2028, 2, 29, 5)),
           (datetime(2027, 1, 1, 2), timedelta(hours=-3), datetime(2026, 12, 31, 23)), (datetime(2000, 1, 1), timedelta(days=9617, minutes=7), datetime(2026, 5, 1, 0, 7))]


def shot(path, when, seed=0, camera="TEST CAM", serial="", zone="", maker="JPEG", notes=""):
    """A photo as a camera makes it, with its number and time zone if it has them."""
    path.parent.mkdir(parents=True, exist_ok=True)
    exif = Image.Exif()
    exif[272], exif[274], exif[306] = camera, 1, when.strftime("%Y:%m:%d %H:%M:%S")
    detail = exif.get_ifd(34665)
    detail[36867] = detail[36868] = exif[306]
    detail[37521] = "25"
    if serial:
        detail[42033] = serial
    if zone:
        detail[36880] = detail[36881] = detail[36882] = zone
    im = picture(seed)
    if maker == "HEIF":
        pillow_heif.from_pillow(im).save(path, quality=80, exif=exif.tobytes())
    else:
        im.save(path, "JPEG", quality=92, exif=exif, **({"xmp": notes.encode()} if notes else {}))
    return path


def starts(path):
    """The seconds since 1904 in the header of a video."""
    with open(path, "rb") as f:
        (a, b), = formats.inside(f, (0, formats.size_of(f)), b"moov", b"mvhd")
        data = formats.read(f, (a, b))
    return int.from_bytes(data[4:12] if data[0] else data[4:8], "big")


class RedateTest(SorterTest):
    """The time inside a copy."""

    def test_every_kind_of_day(self):
        for maker, name in (("JPEG", "a.jpg"), ("HEIF", "a.heic")):
            for n, (was, by, now) in enumerate(MOMENTS):
                with self.subTest(maker=maker, now=now):
                    p = shot(self.root / f"{n}-{name}", was, maker=maker)
                    before = p.read_bytes()
                    changes = redate.put(p, was, now)
                    self.assertEqual(was + by, now)
                    found = files.read_exif(p)
                    self.assertEqual((found["taken_at"], found["camera"]), (now + timedelta(milliseconds=250), "TEST CAM"))
                    after = p.read_bytes()
                    # Only the letters of the times are others. Each of the three is there once.
                    self.assertEqual(len(after), len(before))
                    self.assertEqual((len(changes), sum(a != b for a, b in zip(before, after)) <= 57), (3, True))
                    self.assertEqual(redate.same_but(p, changes), (files.hash_file(p), files.hashlib.sha256(before).hexdigest()))
                    self.assertTrue(redate.put(p, now, was))
                    self.assertEqual(p.read_bytes(), before)

    def test_the_time_zone_moves_along_only_when_it_was_what_was_wrong(self):
        for zone, by, then in (("+01:00", timedelta(hours=8), b"+09:00"), ("-03:00", timedelta(hours=-1, minutes=-30), b"-04:30"), ("+01:00", timedelta(minutes=7), b"+01:00"),
                               ("+01:00", timedelta(days=30), b"+01:00"), ("+01:00", timedelta(hours=-14), b"+01:00"), ("+01:00", timedelta(hours=-1), b"+00:00")):
            with self.subTest(zone=zone, by=by):
                p = shot(self.root / f"{abs(hash((zone, by)))}.jpg", NIGHT, zone=zone)
                self.assertTrue(redate.put(p, NIGHT, NIGHT + by))
                with Image.open(p) as im:
                    self.assertEqual(im.getexif().get_ifd(34665)[36881].encode(), then)

    def test_notes_of_an_editor_get_it_too_and_a_later_edit_stays(self):
        notes = '<x:xmpmeta xmlns:x="adobe:ns:meta/"><a exif:DateTimeOriginal="2026-04-30T23:30:00.25+01:00" xmp:ModifyDate="2026-06-01T09:00:00+01:00"/></x:xmpmeta>'
        p = shot(self.root / "a.jpg", NIGHT, notes=notes)
        redate.put(p, NIGHT, NIGHT + timedelta(hours=1))
        self.assertIn(b'DateTimeOriginal="2026-05-01T00:30:00.25+02:00" xmp:ModifyDate="2026-06-01T09:00:00+01:00"', p.read_bytes())

    def test_a_read_only_copy(self):
        p = shot(self.root / "a.jpg", NIGHT)
        p.chmod(0o444)
        self.assertTrue(redate.put(p, NIGHT, NIGHT + timedelta(hours=1)))
        self.assertEqual(p.stat().st_mode & 0o777, 0o444)

    def test_what_it_does_not_know_stays_as_it_is(self):
        other, link = shot(self.root / "a.jpg", NIGHT), self.root / "link.jpg"
        cut, bare, png, wrong = self.root / "cut.jpg", self.root / "bare.jpg", self.root / "a.png", self.root / "wrong.jpg"
        cut.write_bytes(other.read_bytes()[:90])
        picture().save(bare)
        picture().save(png)
        # A list of tags that says it starts behind the end of the file.
        data = bytearray(other.read_bytes())
        at = data.index(b"Exif\0\0") + 6
        data[at + 4:at + 8] = b"\xff\xff\xff\x7f"
        wrong.write_bytes(data)
        link.symlink_to(other)
        for p in (cut, bare, png, wrong, link):
            before = p.read_bytes()
            self.assertEqual(redate.put(p, NIGHT, NIGHT + timedelta(hours=1)), [], p.name)
            self.assertEqual(p.read_bytes(), before)
        # Not the time that the app went by.
        self.assertEqual(redate.put(other, NIGHT + timedelta(days=1), NIGHT), [])
        # Another name of an original is that original.
        twin = self.root / "twin.jpg"
        os.link(other, twin)
        self.assertEqual(redate.put(twin, NIGHT, NIGHT + timedelta(hours=1)), [])

    def test_videos(self):
        for name in ("a.mp4", "a.mov"):
            for n, (was, _, now) in enumerate(MOMENTS):
                with self.subTest(name=name, now=now):
                    p = clip(self.root / f"{n}-{name}", about={"creation_time": was.astimezone().isoformat()})
                    before = p.read_bytes()
                    changes = redate.put(p, was, now)
                    self.assertEqual(redate.START + timedelta(seconds=starts(p)), now.astimezone())
                    self.assertEqual(redate.same_but(p, changes)[1], files.hashlib.sha256(before).hexdigest())
                    self.assertEqual(analysis.video.about(p)["seconds"], 1)
        # One that doesn't say has nothing to put right.
        self.assertEqual(redate.put(clip(self.root / "none.mp4"), NIGHT, NIGHT + timedelta(hours=1)), [])


class ClockCase(SorterTest):
    def setUp(self):
        super().setUp()
        self.phone, self.camera = self.root / "phone", self.root / "camera"

    def bring(self):
        """Import both and get them ready the way the app does."""
        for folder in (self.phone, self.camera):
            if folder.exists():
                self.bring_in(Source.FOLDER, folder, analyze=False)
        analysis.analyze(self.trip, quiet)

    def two(self, behind=timedelta(hours=2), n=6, **more):
        """A phone with a photo each hour, and a camera with one ten minutes after each, by a clock that's behind."""
        for i in range(n):
            shot(self.phone / f"P{i}.jpg", NIGHT + timedelta(hours=i), i, "Phone 1")
            shot(self.camera / f"C{i}.jpg", NIGHT + timedelta(hours=i, minutes=10) - behind, 50 + i, "CAM", **more)
        self.bring()

    def names(self):
        return [m.filename[:2] for m in self.trip.media.all()]

    def times(self):
        return {m.filename: (m.taken_at, m.read_at) for m in self.trip.media.all()}

    def of(self, name):
        return self.trip.media.get(filename=name)

    def save(self, name, hours, **more):
        return clock.save(self.trip, self.of(name).id, hours if hours is None else round(hours * 3600), **more)


class ClockTest(ClockCase):
    def test_photos_go_between_the_others_and_taking_it_off_is_exact(self):
        self.two()
        before, sums = self.times(), {p: files.hash_file(p) for p in self.trip.media.values_list("path", flat=True)}
        self.assertNotEqual(self.names(), [f"{w}{i}" for i in range(6) for w in "PC"])
        self.assertEqual(len(self.save("C0.jpg", 2)), 6)
        self.assertEqual(self.names(), [f"{w}{i}" for i in range(6) for w in "PC"])
        m = self.of("C0.jpg")
        self.assertEqual((m.taken_at, m.read_at, m.shift), (NIGHT + timedelta(minutes=10, milliseconds=250), NIGHT - timedelta(hours=1, minutes=50) + timedelta(milliseconds=250), 7200))
        # Again and again, and it never adds up.
        self.assertEqual(self.save("C3.jpg", 2), set())
        for hours in (5, -30, .5, 24 * 400, 2):
            self.save("C1.jpg", hours)
            self.assertEqual(self.of("C2.jpg").taken_at, before["C2.jpg"][0] + timedelta(hours=hours))
        self.assertEqual(Clock.objects.count(), 1)
        self.save("C1.jpg", None)
        self.assertEqual((self.times(), Clock.objects.count()), (before, 0))
        self.assertEqual({p: files.hash_file(p) for p in sums}, sums)

    def test_times_come_out_as_the_ones_the_app_reads(self):
        """The database does the sums, so they have to look like any other there, or sorting would mix them up."""
        for n, (was, _, _) in enumerate(MOMENTS):
            shot(self.camera / f"{n}.jpg", was, n)
        self.bring()
        for n, (was, by, now) in enumerate(MOMENTS):
            clock.save(self.trip, self.of(f"{n}.jpg").id, round(by.total_seconds()))
            m = self.of(f"{n}.jpg")
            self.assertEqual(m.taken_at, now + timedelta(milliseconds=250))
            self.assertTrue(Media.objects.filter(id=m.id, taken_at=now + timedelta(milliseconds=250)).exists())

    def test_from_a_day_on_or_up_to_one(self):
        for d in range(1, 5):
            shot(self.camera / f"C{d}.jpg", datetime(2026, 5, d, 12), d, "CAM")
        self.bring()
        moved = lambda: [m.filename[:2] for m in self.trip.media.order_by("filename") if m.shift]  # noqa: E731
        self.save("C1.jpg", 1, since="2026-05-03")
        self.assertEqual(moved(), ["C3", "C4"])
        self.save("C1.jpg", 1, until="2026-05-02")
        self.assertEqual(moved(), ["C1", "C2"])
        self.save("C1.jpg", 24 * 30, since="2026-05-02", until="2026-05-02")
        self.assertEqual(moved(), ["C2"])
        for wrong in ({"since": "2026-05-03", "until": "2026-05-02"}, {"since": "soon"}):
            with self.assertRaises(UserError):
                self.save("C1.jpg", 1, **wrong)
        self.assertEqual(moved(), ["C2"])

    def test_two_of_the_same_model(self):
        for i in range(3):
            shot(self.camera / f"A{i}.jpg", NIGHT + timedelta(minutes=i), i, "CAM", "111")
            shot(self.camera / f"B{i}.jpg", NIGHT + timedelta(minutes=i), 10 + i, "CAM", "222")
        shot(self.camera / "X.jpg", NIGHT, 30, "CAM")
        self.bring()
        self.save("A1.jpg", 1)
        self.assertEqual({m.filename[0] for m in self.trip.media.all() if m.shift}, {"A"})
        self.assertEqual([(c["name"], c["number"], len(c["ids"]), c["seconds"]) for c in clock.every(self.trip)], [("CAM", "111", 3, 3600), ("CAM", "222", 3, None), ("CAM", "", 1, None)])

    def test_a_second_camera_that_shows_up_later_is_not_moved(self):
        shot(self.camera / "A0.jpg", NIGHT, 1, "CAM", "111")
        shot(self.camera / "X0.jpg", NIGHT, 2, "CAM")
        self.bring()
        # With one camera, a file that doesn't say its number is from that one.
        self.save("X0.jpg", 1)
        self.assertEqual({m.filename: m.shift for m in self.trip.media.all()}, {"A0.jpg": 3600, "X0.jpg": 3600})
        shot(self.camera / "A1.jpg", NIGHT + timedelta(hours=1), 3, "CAM", "111")
        shot(self.camera / "B1.jpg", NIGHT + timedelta(hours=1), 4, "CAM", "222")
        self.bring()
        self.assertEqual({m.filename: m.shift for m in self.trip.media.all()}, {"A0.jpg": 3600, "X0.jpg": 3600, "A1.jpg": 3600, "B1.jpg": 0})
        self.save("A0.jpg", None)
        self.assertFalse(any(m.shift for m in self.trip.media.all()))

    def test_numbers_of_photos_from_before_are_read_when_they_are_needed(self):
        for i, number in enumerate(("111", "222")):
            shot(self.camera / f"{i}.jpg", NIGHT, i, "CAM", number)
        self.bring()
        Media.objects.update(serial=None)
        gone = self.of("1.jpg")
        Path(gone.path).rename(self.root / "away.jpg")
        clock.read_serials(self.trip)
        self.assertEqual((self.of("0.jpg").serial, self.of("1.jpg").serial), ("111", None))
        (self.root / "away.jpg").rename(gone.path)
        self.save("0.jpg", 1)
        self.assertEqual((self.of("0.jpg").shift, self.of("1.jpg").shift), (3600, 0))

    def test_a_nikon_only_says_its_number_in_its_private_notes(self):
        tiff = b"MM\0*" + struct.pack(">I", 8) + struct.pack(">HHHII", 1, 29, 2, 8, 26) + bytes(4) + b"6012345\0"
        self.assertEqual(files.serial({}, {37500: b"Nikon\0\x02\x10\0\0" + tiff}), "6012345")
        for bad in (b"Nikon\0\x02\x10\0\0", b"Nikon\0\x02\x10\0\0MM\0*\xff\xff\xff\xff", b"Canon", None):
            self.assertEqual(files.serial({}, {37500: bad}), "")

    def test_files_that_name_no_camera_are_one_for_each_source(self):
        self.two(n=2)
        clip(self.camera / "V0.mp4", about={"creation_time": NIGHT.astimezone().isoformat()})
        clip(self.phone / "V1.mp4", about={"creation_time": NIGHT.astimezone().isoformat()}, seconds=2)
        self.bring()
        self.save("C0.jpg", 2)
        self.assertEqual((self.of("V0.mp4").shift, self.of("V1.mp4").shift), (0, 0))
        self.save("V0.mp4", 2)
        self.assertEqual((self.of("V0.mp4").shift, self.of("V1.mp4").shift, self.of("V0.mp4").taken_at), (7200, 0, NIGHT + timedelta(hours=2)))

    def test_a_clip_goes_with_its_live_photo(self):
        shot(self.camera / "L.jpg", datetime(2026, 5, 1, 23, 59, 59), 1, "CAM")
        clip(self.camera / "L.mov", about={"creation_time": datetime(2026, 5, 2).astimezone().isoformat()})
        self.bring()
        # Another time than its photo, on the next day.
        Media.objects.filter(filename="L.mov").update(still=self.of("L.jpg"))
        self.save("L.jpg", 1, until="2026-05-01")
        self.assertEqual((self.of("L.jpg").shift, self.of("L.mov").shift), (3600, 3600))
        self.assertEqual(self.of("L.mov").still, self.of("L.jpg"))
        self.save("L.jpg", None)
        self.assertEqual((self.of("L.jpg").read_at, self.of("L.mov").read_at), (None, None))

    def test_new_photos_get_it_and_a_file_that_was_imported_is_known(self):
        self.two(n=3)
        self.save("C0.jpg", 2)
        shot(self.camera / "C9.jpg", NIGHT, 90, "CAM")
        self.bring()
        m = self.of("C9.jpg")
        self.assertEqual((m.taken_at - m.read_at, self.trip.media.count()), (timedelta(hours=2), 7))
        # What a USB camera is told that the trip has goes by the camera's own time.
        source = Source.objects.create(trip=self.trip, kind=Source.CAMERA, label="USB", location="x")
        Media.objects.filter(id=m.id).update(source=source, origin="DCIM/C9.jpg")
        said = importer.Importer(source, quiet).on_camera()
        self.assertIn(str(m.read_at.timestamp()), said[0].split("\t")[2].split(","))
        self.assertNotIn(str(m.taken_at.timestamp()), said[0].split("\t")[2].split(","))

    def test_a_clock_that_changes_while_photos_are_made_ready(self):
        """The owner says it after the times were read and before they're saved."""
        self.two(n=2)
        for i in range(2, 5):
            shot(self.camera / f"C{i}.jpg", NIGHT + timedelta(hours=i, minutes=10), 60 + i, "CAM")
        self.bring_in(Source.FOLDER, self.camera, analyze=False)
        real, saved = analysis.pair_live, []

        def meanwhile(trip):
            if not saved:
                saved.append(self.save("C0.jpg", 2))
            return real(trip)
        with mock.patch("media.analysis.pair_live", meanwhile):
            analysis.analyze(self.trip, quiet)
        self.assertEqual({m.filename: m.shift for m in self.trip.media.filter(camera="CAM")}, {f"C{i}.jpg": 7200 for i in range(5)})
        self.save("C0.jpg", None)
        self.assertFalse(self.trip.media.exclude(read_at=None).exists())

    def test_a_photo_that_is_tried_again_does_not_get_it_twice(self):
        self.two(n=2)
        self.save("C0.jpg", 2)
        before = self.times()
        Media.objects.filter(filename="C1.jpg").update(error="It was unplugged")
        analysis.analyze(self.trip, quiet)
        self.assertEqual((self.times(), self.of("C1.jpg").error), (before, ""))
        # And also when it still can't be opened.
        Path(self.of("C1.jpg").path).rename(self.root / "elsewhere.jpg")
        Media.objects.filter(filename="C1.jpg").update(error="It was unplugged")
        analysis.analyze(self.trip, quiet)
        self.assertEqual(self.times(), before)

    def test_choices_sets_and_parts_by_hand_stay(self):
        self.two(n=3)
        ids = {m.filename[:2]: m.id for m in self.trip.media.all()}
        part, made = self.trip.parts.create(name="Beach"), self.trip.collections.create(name="Tiles")
        Media.objects.filter(id__in=[ids["C1"], ids["P1"]]).update(part=part, part_fixed=True)
        made.media.set([ids["C2"], ids["P0"]])
        # A set of the camera's own that the owner settled.
        group = self.trip.groups.create(resolved=True)
        Media.objects.filter(id__in=[ids["C0"], ids["C1"]]).update(group=group, taken_at=self.of("C0.jpg").taken_at)
        Media.objects.filter(id=ids["C1"]).update(fingerprint=self.of("C0.jpg").fingerprint)
        choices.save(self.owner, {ids["C0"]: choices.read_change({"choice": "share"})})
        choices.save(self.friend, {ids["C0"]: choices.read_change({"choice": "reject"})})
        votes = list(Vote.objects.order_by("id").values())
        self.save("C0.jpg", 2)
        self.assertEqual(list(Vote.objects.order_by("id").values()), votes)
        self.assertEqual((set(part.media.values_list("id", flat=True)), set(made.media.values_list("id", flat=True))), ({ids["C1"], ids["P1"]}, {ids["C2"], ids["P0"]}))
        self.assertEqual((self.of("C0.jpg").group_id, self.of("C1.jpg").group_id, self.trip.groups.get().resolved), (group.id, group.id, True))

    def test_similar_shots_of_both_come_together(self):
        self.two(n=2)
        alike = self.of("P0.jpg").fingerprint
        Media.objects.filter(filename__in=["P0.jpg", "C0.jpg"]).update(fingerprint=alike)
        Media.objects.filter(filename="P0.jpg").update(taken_at=self.of("C0.jpg").taken_at + timedelta(hours=2))
        analysis.regroup(self.trip)
        self.assertFalse(self.trip.groups.exists())
        self.save("C0.jpg", 2)
        self.assertEqual({m.filename for m in self.trip.groups.get().media.all()}, {"P0.jpg", "C0.jpg"})
        self.save("C0.jpg", None)
        self.assertFalse(self.trip.groups.exists())

    def test_everyone_who_is_sorting_hears_of_it(self):
        self.two(n=2)
        self.sign_in(self.friend)
        since = self.client.get(f"/api/trips/{self.trip.id}/media").json()["revision"]
        vote = {"id": self.of("C1.jpg").id, "choice": "album", "tag": "from-a-phone", "from": None, "saw": {"choice": None, "tag": ""}}
        self.save("C0.jpg", 2)
        said = self.client.get(f"/api/trips/{self.trip.id}/changes?since={since}").json()
        self.assertEqual({m["file"]: (m["taken"], m["shift"]) for m in said["media"]}, {f"C{i}.jpg": ((NIGHT + timedelta(hours=i, minutes=10, milliseconds=250)).isoformat(), 7200) for i in range(2)})
        # A phone that sorted without Wi-Fi meanwhile sends what it has, and that counts.
        self.assertEqual(self.post("/api/votes", {"votes": [vote]}).json()["newer"], [])
        self.assertEqual(self.of("C1.jpg").votes.get().choice, "album")
        self.assertEqual(self.of("C1.jpg").shift, 7200)

    def test_only_what_makes_sense_is_taken(self):
        self.two(n=2)
        self.sign_in()
        photo, before = self.of("C0.jpg").id, self.times()
        url = f"/api/trips/{self.trip.id}/clocks"
        for wrong in ({"photo": photo, "seconds": 1.5}, {"photo": photo, "seconds": "7200"}, {"photo": photo, "seconds": True}, {"photo": photo, "seconds": 10 ** 12}, {"photo": 999, "seconds": 60},
                      {"photo": photo}, {"photo": photo, "seconds": 60, "since": 5}):
            self.assertEqual(self.post(url, wrong).status_code, 400, wrong)
        other = Trip.objects.create(name="Other")
        self.assertEqual(self.post(f"/api/trips/{other.id}/clocks", {"photo": photo, "seconds": 60}).status_code, 400)
        self.assertEqual((self.times(), Clock.objects.count()), (before, 0))
        out = self.post(url, {"photo": photo, "seconds": 7200}).json()
        self.assertEqual((out["moved"], [(c["name"], c["seconds"]) for c in out["cameras"]]), (2, [("Phone 1", None), ("CAM", 7200)]))

    def test_the_download_says_the_right_time(self):
        self.two(n=1)
        self.save("C0.jpg", 2)
        self.sign_in(self.friend)
        data = b"".join(self.client.get(f"/files/{self.of('C0.jpg').id}/download").streaming_content)
        (self.root / "d.jpg").write_bytes(data)
        self.assertEqual(files.read_exif(self.root / "d.jpg")["taken_at"], NIGHT + timedelta(minutes=10))


class HintTest(SorterTest):
    def setUp(self):
        super().setUp()
        self.source, self.n = Source.objects.create(trip=self.trip, kind=Source.FOLDER, label="Test", location="/nowhere"), 0

    def add(self, camera, times, spot=None, **more):
        made = []
        for at in times:
            self.n += 1
            made.append(Media(trip=self.trip, source=self.source, filename=f"{self.n}.jpg", path=f"/nowhere/{self.n}", sha256=str(self.n), analyzed=True, camera=camera, serial="",
                              taken_at=at, latitude=spot, longitude=spot, **more))
        return Media.objects.bulk_create(made)

    def days(self, off=timedelta(0), days=4, every=17):
        return [datetime(2026, 5, 1 + d, 9) + timedelta(minutes=every * i + 40 * d * (i > 9)) + off for d in range(days) for i in range(20)]

    def test_a_clock_that_is_hours_off(self):
        self.add("Phone", self.days(), 38.7)
        photo = self.add("CAM", self.days(timedelta(hours=-3, minutes=1)))[0].id
        self.assertEqual(clock.hint(self.trip), {"photo": photo, "name": "CAM", "seconds": 3 * 3600})
        clock.save(self.trip, photo, 3 * 3600)
        self.assertIsNone(clock.hint(self.trip))
        # And finding parts doesn't move them once more.
        self.assertEqual(parts.shots_of(self.trip)[1], {})
        clock.save(self.trip, photo, None)
        self.assertIsNotNone(clock.hint(self.trip))
        # The owner says it was right, so it isn't said again, and parts go by that too.
        clock.save(self.trip, photo, 0)
        self.assertEqual((clock.hint(self.trip), parts.shots_of(self.trip)[1], self.trip.media.exclude(read_at=None).count()), (None, {}, 0))

    def test_a_date_that_was_never_set(self):
        self.add("Phone", self.days(), 38.7)
        photo = self.add("CAM", [datetime(2019, 1, 1, 0, i) for i in range(8)])[0].id
        self.assertEqual(clock.hint(self.trip), {"photo": photo, "name": "CAM", "seconds": None})

    def test_cameras_that_were_right_are_left_alone(self):
        self.add("Phone", self.days(), 38.7)
        self.add("CAM", self.days(timedelta(minutes=3)))
        # One that was used the week after, whenever.
        self.add("OTHER", [datetime(2026, 5, 9) + timedelta(minutes=n * n * 7 % 5700) for n in range(60)])
        self.add("", [datetime(2001, 1, 1, i) for i in range(9)])
        self.assertIsNone(clock.hint(self.trip))

    def test_nothing_while_photos_come_in_or_with_one_camera(self):
        self.add("Phone", self.days(), 38.7)
        self.assertIsNone(clock.hint(self.trip))
        self.add("CAM", self.days(timedelta(hours=-3)))
        job = Job.objects.create(trip=self.trip, kind="import")
        self.assertIsNone(clock.hint(self.trip))
        job.delete()
        self.assertIsNotNone(clock.hint(self.trip))

    def test_parts_are_looked_at_again(self):
        Trip.objects.update(find_parts=True)
        self.trip.refresh_from_db()
        beach, museum = (self.trip.parts.create(name=n) for n in ("Beach", "Museum"))
        day = datetime(2026, 5, 1, 9)
        self.add("Phone", [day + timedelta(minutes=5 * i) for i in range(8)], part=beach, part_fixed=True)
        self.add("Phone", [day + timedelta(hours=8, minutes=5 * i) for i in range(8)], part=museum, part_fixed=True)
        found = self.add("CAM", [day + timedelta(minutes=5 * i + 2) for i in range(4)], part=beach)
        hand = self.add("CAM", [day + timedelta(minutes=33)], part=beach, part_fixed=True)
        clock.save(self.trip, found[0].id, 8 * 3600)
        job = self.trip.jobs.get(kind=Job.PARTS)
        # Until the worker gets to it everything is where it was.
        self.assertEqual(self.trip.media.filter(camera="CAM", part=beach).count(), 5)
        parts.find(self.trip, quiet, moved=job.params["moved"])
        self.assertEqual(set(museum.media.filter(camera="CAM").values_list("id", flat=True)), {m.id for m in found})
        self.assertEqual(Media.objects.get(id=hand[0].id).part, beach)


class CopiesTest(ClockCase):
    """What's in Album and Share, and finishing again."""

    def setUp(self):
        super().setUp()
        self.base = files.photo_dir(self.trip)

    def finish(self, **more):
        out = finish.finish(self.trip, quiet, **more)
        self.trip.refresh_from_db()
        return out

    def album(self):
        return {p.relative_to(self.base).as_posix(): (p.stat().st_ino, p.read_bytes()) for p in (self.base / "Album").rglob("*") if p.is_file()}

    def test_exact_copies_say_the_right_time_and_only_what_changed_is_made_again(self):
        self.two(n=3, zone="+01:00")
        choices.save(self.owner, {i: choices.read_change({"choice": "album"}) for i in self.trip.media.values_list("id", flat=True)})
        self.finish()
        first = self.album()
        self.assertEqual(first["Album/C0.jpg"][1], (self.camera / "C0.jpg").read_bytes())
        originals = {m.path: files.hash_file(m.path) for m in self.trip.media.all()}
        self.save("C0.jpg", 2)
        self.assertEqual(self.finish()["problems"], [])
        second = self.album()
        for i in range(3):
            self.assertEqual(second[f"Album/P{i}.jpg"], first[f"Album/P{i}.jpg"])
            found = files.read_exif(self.base / f"Album/C{i}.jpg")
            self.assertEqual(found["taken_at"], self.of(f"C{i}.jpg").taken_at)
            with Image.open(self.base / f"Album/C{i}.jpg") as im, Image.open(self.camera / f"C{i}.jpg") as was:
                self.assertEqual((im.tobytes(), im.getexif().get_ifd(34665)[36881]), (was.tobytes(), "+03:00"))
        self.assertEqual({p: files.hash_file(p) for p in originals}, originals)
        # Nothing changed, so nothing is made.
        with mock.patch("media.making.exact", side_effect=AssertionError("It was made again")):
            self.finish()
        self.assertEqual(self.album(), second)
        # Taken off, the copies are exact again.
        self.save("C0.jpg", None)
        self.finish()
        self.assertEqual({k: v[1] for k, v in self.album().items()}, {k: v[1] for k, v in first.items()})
        undo.undo_last(self.trip)
        self.assertEqual(self.album(), {})
        self.assertEqual({p: files.hash_file(p) for p in originals}, originals)

    def test_the_owner_hears_that_the_folders_have_the_old_times(self):
        self.two(n=1)
        self.vote(["album", "album"])
        self.finish()
        self.sign_in()
        made = lambda: {m["file"]: (m["made"][4], m["shift"]) for m in self.client.get(f"/api/trips/{self.trip.id}/media").json()["media"]}  # noqa: E731
        self.assertEqual(made(), {"P0.jpg": (0, 0), "C0.jpg": (0, 0)})
        self.save("C0.jpg", 2)
        self.assertEqual(made(), {"P0.jpg": (0, 0), "C0.jpg": (0, 7200)})
        # From before finishing noted it.
        action = folders.finishes(self.trip).first()
        action.details["used"] = {i: used[:4] for i, used in action.details["used"].items()}
        action.save()
        self.assertEqual(made(), {"P0.jpg": (0, 0), "C0.jpg": (0, 7200)})
        self.finish()
        self.assertEqual(made(), {"P0.jpg": (0, 0), "C0.jpg": (7200, 7200)})

    def test_share_has_the_right_time_and_its_videos_are_not_made_again(self):
        self.two(n=1)
        clip(self.camera / "V.mov", about={"creation_time": NIGHT.astimezone().isoformat()}, seconds=4)
        self.bring()
        choices.save(self.owner, {i: choices.read_change({"choice": "share"}) for i in self.trip.media.values_list("id", flat=True)})
        self.finish()
        reel = (self.base / "Share/Reels/V.mov").stat().st_ino
        self.save("C0.jpg", 2)
        self.save("V.mov", 2)
        with mock.patch("media.making.share_clip", side_effect=AssertionError("It was made again")):
            self.assertEqual(self.finish()["problems"], [])
        self.assertEqual((self.base / "Share/Reels/V.mov").stat().st_ino, reel)
        self.assertEqual(files.read_exif(self.base / "Share/Feed/C0.jpg")["taken_at"], NIGHT + timedelta(minutes=10))
        self.assertEqual(redate.START + timedelta(seconds=starts(self.base / "Album/V.mov")), (NIGHT + timedelta(hours=2)).astimezone())

    def test_days_of_the_album_follow(self):
        self.two(behind=timedelta(days=1), n=1)
        self.vote(["album", "album"])
        self.finish(by="days")
        self.assertEqual(len({Path(p).parent for p in self.album()}), 2)
        self.save("C0.jpg", 24)
        self.finish()
        self.assertEqual(len({Path(p).parent for p in self.album()}), 1)

    def test_a_kind_of_file_that_can_not_be_changed_is_said(self):
        self.camera.mkdir()
        clip(self.camera / "V.mkv", about={"creation_time": NIGHT.astimezone().isoformat()})
        self.bring()
        self.vote(["album"])
        self.save("V.mkv", 2)
        self.assertIn("still says the time from the camera", self.finish()["problems"][0]["problem"])
        self.assertEqual((self.base / "Album/V.mkv").read_bytes(), (self.camera / "V.mkv").read_bytes())

    def test_a_photo_without_any_time_in_it_is_copied_without_a_word(self):
        (self.camera).mkdir()
        picture().save(self.camera / "a.jpg")
        os.utime(self.camera / "a.jpg", (NIGHT.timestamp(),) * 2)
        self.bring()
        self.vote(["album"])
        self.save("a.jpg", 2)
        self.assertEqual(self.finish()["problems"], [])
        self.assertEqual((self.base / "Album/a.jpg").read_bytes(), (self.camera / "a.jpg").read_bytes())

    def test_an_original_that_changed_since_is_copied_as_it_is(self):
        self.two(n=1)
        self.vote(["album", "album"])
        self.save("C0.jpg", 2)
        m = self.of("C0.jpg")
        good = Path(m.path).read_bytes()
        shot(Path(m.path), m.read_at, 77, "CAM")
        self.assertIn("isn't the file that was imported", self.finish()["problems"][0]["problem"])
        self.assertEqual((self.base / "Album/C0.jpg").read_bytes(), Path(m.path).read_bytes())
        # Once it's good again, so is the copy.
        Path(m.path).write_bytes(good)
        self.assertEqual(self.finish()["problems"], [])
        self.assertEqual(files.read_exif(self.base / "Album/C0.jpg")["taken_at"], m.taken_at)

    def test_an_edited_copy_stays(self):
        self.two(n=1)
        self.vote(["album", "album"])
        self.finish()
        (self.base / "Album/C0.jpg").write_bytes(b"edited")
        self.save("C0.jpg", 2)
        self.finish()
        self.assertEqual((self.base / "Album/C0.jpg").read_bytes(), b"edited")

    def test_only_the_changed_ones_go_to_google_again(self):
        self.two(n=2)
        choices.save(self.owner, {i: choices.read_change({"choice": "album"}) for i in self.trip.media.values_list("id", flat=True)})
        self.finish()
        store("google-app.json", {"client_id": "id", "client_secret": "s"})
        store("google-login.json", {"refresh_token": "r"})
        fake = FakeGoogle()
        with mock.patch("media.google.send", fake):
            self.assertEqual(google.upload(self.trip, quiet)["uploaded"], 4)
            before = dict(Upload.objects.values_list("name", "google_id"))
            self.save("C0.jpg", 2)
            self.finish()
            out = google.upload(self.trip, quiet)
            after = dict(Upload.objects.values_list("name", "google_id"))
        self.assertEqual((out["uploaded"], out["already"], out["removed"], out["problems"]), (2, 2, 2, []))
        self.assertEqual({n for n in before if before[n] != after[n]}, {"C0.jpg", "C1.jpg"})


class DriveTest(AwayCase):
    def test_a_trip_that_is_only_on_a_drive(self):
        a = self.archive()
        self.remove(a)
        gone = self.trip.media.filter(state=Media.AWAY).order_by("id")
        self.assertTrue(gone)
        there, before = self.disk.files(), {m.id: m.taken_at for m in self.trip.media.all()}
        clock.save(self.trip, gone[0].id, 3600)
        self.assertEqual({m.id: m.taken_at for m in self.trip.media.all()}, {i: at + timedelta(hours=1) for i, at in before.items()})
        # Finishing needs the originals, and says where they are.
        with self.assertRaisesMessage(UserError, "Old photos"):
            finish.finish(self.trip, quiet)
        self.assertEqual(self.disk.files(), there)
        away.bring_back(self.trip, quiet, a)
        self.assertEqual(finish.finish(self.trip, quiet)["problems"], [])
        self.assertEqual(files.read_exif(files.photo_dir(self.trip) / "Album/DSC_0001.jpg")["taken_at"], datetime(2026, 5, 1, 12))
        self.assertEqual({m.id: m.taken_at for m in self.trip.media.all()}, {i: at + timedelta(hours=1) for i, at in before.items()})
        clock.save(self.trip, gone.model.objects.first().id, None)
        self.assertEqual({m.id: m.taken_at for m in self.trip.media.all()}, before)
        self.assertEqual(date(2026, 5, 1), before[min(before)].date())
