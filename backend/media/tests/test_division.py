"""Dividing the album by part or by day, in Finder and in Google Photos."""
import copy
import os
import zipfile
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

from PIL import Image

from media import camera, files, finish, folders, google, importer, titles, undo
from media.auth import UserError
from media.management.commands import worker
from media.models import Job, Media, Part, Source, Upload

from . import samples
from .base import SorterTest, quiet, write_jpeg, write_nef
from .test_google import FakeGoogle


class Killed(BaseException):
    """The window was closed. Nothing after it runs, not even what cleans up."""


class DivisionTest(SorterTest):
    def setUp(self):
        super().setUp()
        self.album = files.photo_dir(self.trip) / "Album"
        # Two days: 0 and 1 on the first, 2 and 3 on the second, 4 on the third.
        for i, day in enumerate((1, 1, 2, 2, 3)):
            write_nef(self.card / f"DCIM/DSC_{i:04}.NEF", i, when=datetime(2026, 5, day, 10 + i), gps=True)
        self.bring_in()
        self.vote(["album"] * 5)
        self.google = FakeGoogle()
        for p in (mock.patch("media.google.send", self.google), mock.patch("media.google.time.sleep")):
            p.start()
            self.addCleanup(p.stop)
        google.store("google-app.json", {"client_id": "id", "client_secret": "s"})
        google.store("google-login.json", {"refresh_token": "r"})

    def split(self, **parts):
        for name, numbers in parts.items():
            part = Part.objects.get_or_create(trip=self.trip, name=name)[0]
            self.trip.media.filter(filename__in=[f"DSC_{n:04}.NEF" for n in numbers]).update(part=part)

    def finish(self, by=None):
        self.trip.refresh_from_db()
        return finish.finish(self.trip, quiet, by)

    def tree(self):
        """Everything in Album that isn't hidden, as {folder: names}."""
        out = {}
        for p in sorted(self.album.rglob("*")):
            if p.is_dir():
                out.setdefault(str(p.relative_to(self.album)), [])
            elif not p.name.startswith("."):
                out.setdefault(str(p.parent.relative_to(self.album)), []).append(p.name)
        return out

    def copies(self):
        """Every file that isn't a title picture, by name, wherever it is."""
        return sorted(p.name for p in self.album.rglob("*") if p.is_file() and not titles.is_title(p) and not p.name.startswith("."))

    def upload(self):
        self.trip.refresh_from_db()
        return google.upload(self.trip, quiet)

    def verified(self):
        self.trip.refresh_from_db()
        return bool(self.trip.album_verified_at)

    def online(self, album="A1"):
        """What someone sees in the Google album, from start to end."""
        return [name.removeprefix("DSC_000").removesuffix(".jpg") for name in (self.google.names[i] for i in self.google.albums[album])]

    PARTS = {"01 Sintra": ["00 Sintra.jpg", "DSC_0001.jpg", "DSC_0002.jpg"], "02 Belém": ["00 Belém.jpg", "DSC_0003.jpg"], "03 Other photos": ["00 Other photos.jpg", "DSC_0000.jpg", "DSC_0004.jpg"]}
    DAYS = {"01 Friday 1 May": ["00 Friday 1 May.jpg", "DSC_0000.jpg", "DSC_0001.jpg"], "02 Saturday 2 May": ["00 Saturday 2 May.jpg", "DSC_0002.jpg", "DSC_0003.jpg"],
            "03 Sunday 3 May": ["00 Sunday 3 May.jpg", "DSC_0004.jpg"]}
    NAMES = [f"DSC_{i:04}.jpg" for i in range(5)]

    # In Finder

    def test_a_converted_video_goes_in_its_section_and_undo_takes_it_out(self):
        clip = samples.clip(self.root / "web.webm", "libvpx-vp9")
        before = clip.read_bytes()
        Media.objects.create(trip=self.trip, source=self.trip.sources.first(), filename=clip.name, path=str(clip), origin=str(clip), sha256=files.hash_file(clip), size=len(before), kind="video",
                             width=640, height=480, analyzed=True, orientation=1, orientation_source="camera", taken_at=datetime(2026, 5, 2, 23))
        self.vote(["album"] * 6)
        result = self.finish("day")
        self.assertEqual(result["problems"], [])
        folder = next(p for p in self.album.iterdir() if (p / "web.mp4").exists())
        self.assertTrue(folder.name.startswith("02 "))
        self.assertEqual(self.finish("day")["problems"], [])
        self.assertEqual(self.copies().count("web.mp4"), 1)
        undo.undo_last(self.trip)
        self.assertEqual(self.copies() if self.album.exists() else [], [])
        self.assertEqual(clip.read_bytes(), before)

    def test_not_divided_unless_asked(self):
        self.split(Sintra=[1, 2])
        self.finish()
        self.assertEqual(self.tree(), {".": self.NAMES})

    def test_by_part_by_day_and_back(self):
        self.split(Sintra=[1, 2], Belém=[3])
        Part.objects.create(trip=self.trip, name="")
        r = self.finish("parts")
        self.assertEqual((self.tree(), r["album"], r["problems"]), (self.PARTS, 5, []))
        self.finish("days")
        self.assertEqual(self.tree(), self.DAYS)
        # Finishing again without saying how keeps what the owner chose last.
        self.finish()
        self.assertEqual(self.tree(), self.DAYS)
        self.finish("")
        self.assertEqual(self.tree(), {".": self.NAMES})

    def test_only_sections_with_something_in_them_count(self):
        self.split(Sintra=[0], Belém=[1], Porto=[2, 3])
        self.vote(["reject", "maybe", "album", None, None])
        Media.objects.filter(filename="DSC_0003.NEF").first().votes.all().delete()
        Media.objects.filter(filename="DSC_0004.NEF").first().votes.all().delete()
        self.finish("parts")
        self.assertEqual(self.tree(), {"01 Porto": ["00 Porto.jpg", "DSC_0002.jpg"]})

    def test_parts_without_a_name_divide_nothing(self):
        self.split(**{"": [0, 1]})
        self.finish("parts")
        self.assertEqual(self.tree(), {".": self.NAMES})

    def test_names_that_are_hard_to_store(self):
        self.split(**{"Tapas / wine: night": [0], "京" * 80: [1], "..": [2], "sintra ": [3]})
        r = self.finish("parts")
        self.assertEqual((r["problems"], self.copies()), ([], self.NAMES))
        self.assertEqual(sorted(self.tree())[0], "01 Tapas - wine- night")
        self.assertTrue(all(p.parent.parent == self.album for p in self.album.rglob("*.jpg")))

    def test_a_photo_with_the_name_of_a_title_picture_keeps_it(self):
        write_nef(self.root / "phone/00 Sintra.NEF", 9, when=datetime(2026, 5, 1, 9))
        self.bring_in(Source.FOLDER, self.root / "phone")
        self.vote(["album"] * 6)
        self.trip.media.filter(filename="00 Sintra.NEF").update(part=Part.objects.create(trip=self.trip, name="Sintra"))
        self.finish("parts")
        self.assertEqual(self.tree()["01 Sintra"], ["00 Sintra.jpg", "000 Sintra.jpg"])
        self.assertFalse(titles.is_title(self.album / "01 Sintra/00 Sintra.jpg"))

    def test_a_title_never_takes_a_photos_name_written_in_another_way(self):
        """An accent can be a letter of its own or part of one, and to the disk that's the same name."""
        for n, name in enumerate(("00 Cafe\u0301", "000 CAF\u00c9")):
            write_nef(self.root / f"phone/{name}.NEF", 20 + n, when=datetime(2026, 5, 1, 12 + n))
        self.bring_in(Source.FOLDER, self.root / "phone")
        self.vote(["album"] * 7)
        self.trip.media.filter(filename__startswith="00").update(part=Part.objects.create(trip=self.trip, name="Caf\u00e9"))
        result = self.finish("parts")
        photos, cards = folders.album_files(self.trip)
        self.assertEqual((result["album"], result["problems"], len(photos), len(cards)), (7, [], 7, 2))
        self.assertEqual(len(self.tree()["01 Caf\u00e9"]), 3)

    def test_two_files_with_one_name_are_reported(self):
        """It shouldn't happen. If it does, nothing is left out without a word."""
        real = folders.output_names

        def twins(trip, chosen):
            names = real(trip, chosen)
            return {**names, chosen[1].id: names[chosen[0].id].lower()}
        with mock.patch("media.folders.output_names", twins):
            result = self.finish("")
        self.assertEqual((result["album"], [p["file"] for p in result["problems"]]), (4, ["DSC_0001.NEF"]))
        self.assertIn("already got the name dsc_0000.jpg", result["problems"][0]["problem"])

    def test_names_that_came_back_with_other_accents_are_still_known(self):
        """Some disks and apps write an accent as a letter of its own."""
        write_nef(self.root / "phone/Praia\u00e3.NEF", 9, when=datetime(2026, 5, 1, 12))
        self.bring_in(Source.FOLDER, self.root / "phone")
        self.vote(["album"] * 6)
        self.split(Sintra=[2, 3])
        self.trip.media.filter(filename__startswith="Praia").update(part=Part.objects.get(name="Sintra"))
        self.finish("days")
        there = self.album / "01 Friday 1 May"
        os.rename(there / "Praia\u00e3.jpg", there / "passing.jpg")
        os.rename(there / "passing.jpg", there / "Praiaa\u0303.jpg")
        self.assertEqual([files.same(p.stem) for p in folders.album_files(self.trip)[0]][:3], ["dsc_0000", "dsc_0001", "praia\u00e3"])
        self.upload()
        part = Part.objects.get(name="Sintra")
        self.assertEqual(len(self.google.albums[part.google_album_id]), 3)
        # Edited and put in another section: it's brought along, and not made again next to it.
        os.rename(there / "Praiaa\u0303.jpg", self.album / "02 Saturday 2 May/Praiaa\u0303.jpg")
        (self.album / "02 Saturday 2 May/Praiaa\u0303.jpg").write_bytes(b"edited")
        self.finish("")
        self.assertEqual([p.read_bytes() for p in self.album.rglob("Praia*")], [b"edited"])
        self.assertEqual(len(folders.album_files(self.trip)[0]), 6)

    def test_title_pictures_say_when_but_never_where(self):
        self.split(Sintra=[1, 2])
        with mock.patch("media.titles.picture", wraps=titles.picture) as drawn:
            self.finish("parts")
        self.assertEqual(sorted(c.args for c in drawn.call_args_list), [("Other photos", "1 to 3 May 2026"), ("Sintra", "1 and 2 May 2026")])
        with Image.open(self.album / "01 Sintra/00 Sintra.jpg") as im:
            exif = im.getexif()
            self.assertEqual((im.size, exif[272], dict(exif.get_ifd(34853))), (titles.SIZE, titles.MARK, {}))
            # Just before the first photo, for wherever they're sorted by date.
            self.assertEqual(exif.get_ifd(34665)[36867], "2026:05:01 10:59:59")

    def test_undo_removes_title_pictures_and_folders_but_nothing_edited(self):
        self.split(Sintra=[1, 2])
        self.finish("parts")
        (self.album / "01 Sintra/.DS_Store").write_bytes(b"finder")
        (self.album / "02 Other photos/00 Other photos.jpg").write_bytes(b"my own title")
        (self.album / "02 Other photos/notes.txt").write_text("mine")
        self.assertEqual([Path(p).name for p in undo.undo_last(self.trip)["kept_edited"]], ["00 Other photos.jpg"])
        self.assertEqual(self.tree(), {"02 Other photos": ["00 Other photos.jpg", "notes.txt"]})

    def test_undo_finds_a_title_picture_that_was_moved(self):
        self.finish("days")
        (self.album / "01 Friday 1 May/00 Friday 1 May.jpg").rename(self.album / "02 Saturday 2 May/00 Friday 1 May.jpg")
        self.assertEqual(undo.undo_last(self.trip), {"kept_edited": []})
        self.assertEqual(self.tree(), {})

    def test_a_photo_where_a_title_picture_was_is_a_photo(self):
        """The disk ignores capitals, so a part that was called "sintra" had its title where a photo called "00 Sintra" goes now."""
        self.split(sintra=[1])
        self.finish("parts")
        self.assertTrue((self.album / "01 sintra/00 sintra.jpg").exists())
        self.trip.parts.update(name="Sintra")
        Media.objects.filter(filename="DSC_0001.NEF").update(filename="00 Sintra.NEF")
        self.finish("parts")
        photos, cards = folders.album_files(self.trip)
        self.assertIn("00 Sintra.jpg", [p.name for p in photos])
        self.assertEqual((len(photos), cards[0][1].name), (5, "000 Sintra.jpg"))

    def test_a_folder_the_owner_made_is_never_removed(self):
        self.album.mkdir(parents=True)
        (self.album / "01 Friday 1 May").mkdir()
        self.finish("days")
        undo.undo_last(self.trip)
        self.assertEqual(self.tree(), {"01 Friday 1 May": []})

    def test_edited_files_move_along_when_the_division_changes(self):
        self.finish()
        (self.album / "DSC_0002.jpg").write_bytes(b"edited")
        for by, folder in (("days", "02 Saturday 2 May"), ("parts", "01 Sintra"), ("", "."), ("days", "02 Saturday 2 May")):
            self.split(Sintra=[1, 2])
            self.finish(by)
            with self.subTest(by=by):
                self.assertEqual((self.copies(), (self.album / folder / "DSC_0002.jpg").read_bytes()), (self.NAMES, b"edited"))
        # The edited file isn't the app's, so undoing leaves it.
        undo.undo_last(self.trip)
        self.assertEqual(self.tree(), {"02 Saturday 2 May": ["DSC_0002.jpg"]})

    def test_an_edited_title_picture_follows_its_part(self):
        self.split(Sintra=[1, 2])
        self.finish("parts")
        (self.album / "01 Sintra/00 Sintra.jpg").write_bytes(b"my own title")
        # Another part comes first now.
        self.split(Belém=[0])
        self.finish()
        self.assertEqual((self.album / "02 Sintra/00 Sintra.jpg").read_bytes(), b"my own title")
        self.assertEqual(self.tree()["01 Belém"], ["00 Belém.jpg", "DSC_0000.jpg"])
        # Without parts it's kept where it was, and it isn't taken for a photo.
        self.finish("")
        self.assertEqual(self.tree(), {".": self.NAMES, "02 Sintra": ["00 Sintra.jpg"]})
        self.assertEqual([p.name for p in folders.album_files(self.trip)[0]], self.NAMES)
        self.finish("parts")
        self.assertEqual((self.album / "02 Sintra/00 Sintra.jpg").read_bytes(), b"my own title")

    def test_a_photo_moved_by_hand_isnt_made_twice_or_left_behind(self):
        self.finish("days")
        moved = self.album / "03 Sunday 3 May/DSC_0000.jpg"
        os.rename(self.album / "01 Friday 1 May/DSC_0000.jpg", moved)
        self.finish("days")
        self.assertEqual(self.tree(), self.DAYS)
        os.rename(self.album / "01 Friday 1 May/DSC_0000.jpg", moved)
        moved.write_bytes(b"moved and edited")
        self.finish("days")
        self.assertEqual((self.copies(), (self.album / "01 Friday 1 May/DSC_0000.jpg").read_bytes()), (self.NAMES, b"moved and edited"))

    def test_a_title_picture_that_cant_be_made_stops_nothing(self):
        with mock.patch("media.titles.picture", side_effect=OSError("no font")):
            r = self.finish("days")
        self.assertEqual((len(r["problems"]), r["album"], self.copies()), (3, 5, self.NAMES))

    def interrupt(self, by, at, after):
        """Close the window at one of the moments a file gets its name. Nothing is saved or cleaned up from then on."""
        rename, save, n = finish.os.rename, finish.Action.save, []

        def dies(a, b):
            if n and n[-1] == "dead":
                raise Killed
            n.append(1)
            if len(n) == at:
                if after:
                    rename(a, b)
                n.append("dead")
                raise Killed
            rename(a, b)

        def quietly(action, *args, **kwargs):
            if not n or n[-1] != "dead":
                save(action, *args, **kwargs)
        with mock.patch("media.finish.os.rename", dies), mock.patch("media.finish.files.give_name", dies), mock.patch.object(finish.Action, "save", quietly):
            try:
                self.finish(by)
            except Killed:
                return True
        return False

    def test_an_interruption_at_any_point_loses_and_duplicates_nothing(self):
        self.split(Sintra=[1, 2], Belém=[3])
        self.vote(["share", "album", "album", "album", "album"])
        # Small crops, because this makes the folders many times.
        for name in ("finish.FEED", "finish.STORY", "making.FEED", "making.STORY"):
            p = mock.patch(f"media.{name}", (54, 96))
            p.start()
            self.addCleanup(p.stop)
        for at in range(1, 30):
            if at > 1 and not cut:
                break
            for after in (False, True):
                with self.subTest(at=at, after=after):
                    self.finish("")
                    # Edited, so it has to be brought along.
                    (self.album / "DSC_0002.jpg").write_bytes(b"edited")
                    cut = self.interrupt("parts", at, after)
                    self.finish("days")
                    self.assertEqual((self.tree(), (self.album / "02 Saturday 2 May/DSC_0002.jpg").read_bytes()), (self.DAYS, b"edited"))
                    self.interrupt("parts", at, after)
                    undo.undo_last(self.trip)
                    self.assertEqual(self.copies(), ["DSC_0002.jpg"])
                    self.assertEqual(len([p for p in self.album.rglob("*") if p.is_dir()]), int((self.album / "DSC_0002.jpg").exists() is False))
                    self.assertTrue(all(Path(m.path).exists() for m in Media.objects.all()))
        self.assertTrue(10 < at < 29)

    def test_an_interrupted_undo_can_be_undone_again(self):
        self.vote(["album", "album", "album", "reject", "reject"])
        self.finish("days")
        with mock.patch.object(Media, "save", side_effect=Killed), self.assertRaises(Killed):
            undo.undo_last(self.trip)
        undo.undo_last(self.trip)
        self.assertTrue(all(Path(m.path).exists() for m in Media.objects.all()))
        self.assertEqual((self.tree(), Media.objects.filter(state="active").count()), ({}, 5))

    # Title pictures aren't photos

    def test_title_pictures_never_become_photos(self):
        self.finish("days")
        card = self.album / "01 Friday 1 May/00 Friday 1 May.jpg"
        takeout = self.root / "takeout.zip"
        photo = write_jpeg(self.root / "new.jpg", 50)
        with zipfile.ZipFile(takeout, "w") as z:
            z.write(card, "Takeout/Google Photos/Lisbon/00 Friday 1 May.jpg")
            z.write(photo, "Takeout/Google Photos/Lisbon/new.jpg")
        folder = self.root / "copy"
        folder.mkdir()
        (folder / "renamed.JPG").write_bytes(card.read_bytes())
        before = Media.objects.count()
        for kind, location, managed in ((Source.TAKEOUT, takeout, True), (Source.FOLDER, folder, True), (Source.FOLDER, folder, False)):
            source = Source.objects.create(trip=self.trip, kind=kind, location=str(location), managed=managed, label="Test")
            self.assertEqual(importer.run(source, quiet)["problems"], [])
        self.assertEqual(Media.objects.count(), before + 1)
        self.assertEqual(sorted(p.name for p in files.originals_dir(self.trip, "photo").iterdir()), [f"DSC_{i:04}.NEF" for i in range(5)] + ["new.jpg"])

    def test_title_pictures_arent_counted(self):
        self.finish("days")
        self.sign_in()
        used = self.client.get(f"/api/trips/{self.trip.id}/space").json()
        self.assertEqual((used["album_files"], used["titles"]), (5, 3))
        self.assertEqual(len(self.client.get(f"/api/trips/{self.trip.id}/media").json()["media"]), 5)

    def test_title_pictures_never_unlock_the_camera(self):
        self.finish("days")
        self.upload()
        self.assertTrue(self.verified())
        # All that's left are title pictures, one of them edited and one in a folder with another name.
        for p in list(self.album.rglob("DSC*")):
            p.unlink()
        (self.album / "02 Saturday 2 May/00 Saturday 2 May.jpg").write_bytes(b"my own title")
        os.rename(self.album / "01 Friday 1 May", self.album / "Friday")
        with self.assertRaisesMessage(UserError, "Upload the album"):
            camera.check(self.trip, quiet)
        with self.assertRaisesMessage(UserError, "empty"):
            self.upload()
        self.assertFalse(self.verified())

    def test_photos_in_a_folder_with_another_name_still_have_to_arrive(self):
        self.finish("days")
        os.rename(self.album / "01 Friday 1 May", self.album / "First day")
        self.google.fail = [(":batchCreate", 403)]
        with self.assertRaises(UserError):
            self.upload()
        self.assertEqual((self.upload()["count"], self.verified()), (5, True))
        self.google.albums["A1"].remove(Upload.objects.get(name="DSC_0000.jpg").google_id)
        with self.assertRaisesMessage(UserError, "missing"):
            camera.check(self.trip, quiet)

    # In Google Photos

    BY_DAY = ["00 Friday 1 May", "0", "1", "00 Saturday 2 May", "2", "3", "00 Sunday 3 May", "4"]
    BY_PART = ["00 Sintra", "1", "2", "00 Belém", "3", "00 Other photos", "0", "4"]

    def test_the_album_online_has_the_same_order(self):
        self.finish("days")
        r = self.upload()
        self.assertEqual((r["uploaded"], r["count"], r["titles"], r["problems"], self.online()), (5, 5, 3, [], self.BY_DAY))
        self.assertTrue(self.verified())
        self.assertEqual(self.google.names[self.google.covers["A1"]], "DSC_0000.jpg")

    def moves(self):
        return [u for m, u in self.google.calls if ":batchRemove" in u]

    def test_changing_the_division_sends_no_photo_again(self):
        self.split(Sintra=[1, 2], Belém=[3])
        self.finish()
        self.upload()
        self.assertEqual(self.online(), ["0", "1", "2", "3", "4"])
        self.finish("days")
        r = self.upload()
        self.assertEqual((r["uploaded"], r["already"], r["removed"], r["problems"], self.online()), (0, 5, 0, [], self.BY_DAY))
        # Title pictures go in between, so no photo had to move and lose its comments.
        self.assertEqual(self.moves(), [])
        for by, there in (("parts", self.BY_PART), ("days", self.BY_DAY), ("", ["0", "1", "2", "3", "4"])):
            self.finish(by)
            r = self.upload()
            with self.subTest(by=by):
                self.assertEqual((r["uploaded"], r["removed"], r["problems"], self.online(), self.verified()), (0, 0, [], there, True))
        self.assertEqual(sum(name.startswith("DSC") for name in self.google.names.values()), 5)

    def test_part_albums_stay_as_they_are_and_have_no_title_pictures(self):
        self.split(Sintra=[1, 2], Belém=[3])
        self.finish("parts")
        self.assertEqual(self.upload()["problems"], [])
        self.assertEqual({self.google.titles[a]: self.online(a) for a in list(self.google.albums)[1:]}, {"Sintra (Lisbon)": ["1", "2"], "Belém (Lisbon)": ["3"]})

    def test_an_album_that_was_never_divided_keeps_its_order(self):
        self.finish()
        self.upload()
        self.google.albums["A1"].reverse()
        (self.album / "DSC_0002.jpg").write_bytes(b"edited")
        self.upload()
        self.assertEqual(self.online(), ["4", "3", "1", "0", "2"])

    def test_an_edited_photo_takes_the_place_of_the_old_one(self):
        self.finish("days")
        self.upload()
        (self.album / "01 Friday 1 May/DSC_0001.jpg").write_bytes(b"edited")
        r = self.upload()
        self.assertEqual((r["uploaded"], r["removed"], self.online(), len(self.moves())), (1, 1, self.BY_DAY, 1))

    def test_the_owners_own_files_come_before_the_first_title(self):
        self.finish("days")
        write_jpeg(self.album / "map.jpg", 70)
        # A second file with the name of a photo in the album must not stand in for it.
        write_jpeg(self.album / "DSC_0003.jpg", 71)
        r = self.upload()
        self.assertEqual((r["count"], r["problems"], self.online()), (7, [], ["3", "map", *self.BY_DAY]))
        self.assertTrue(self.verified())

    def test_an_upload_interrupted_anywhere_ends_up_the_same(self):
        self.split(Sintra=[1, 2], Belém=[3])
        real = self.google.__class__.__call__
        for start, by in ((None, "days"), ("days", "parts"), ("parts", ""), ("", "parts")):
            self.google.__init__()
            Upload.objects.all().delete()
            Part.objects.update(google_album_id="")
            self.trip.google_album_id = ""
            self.trip.save()
            if start is not None:
                self.finish(start)
                self.upload()
            self.finish(by)
            self.trip.refresh_from_db()
            online, rows, parts, trip = copy.deepcopy(self.google.__dict__), list(Upload.objects.all()), list(Part.objects.all()), copy.copy(self.trip)
            for at in range(1, 80):
                self.google.__dict__.update(copy.deepcopy(online))
                Upload.objects.all().delete()
                Upload.objects.bulk_create(rows)
                for row in (*parts, trip):
                    row.save()
                n = []

                def dies(request, timeout=0):
                    n.append(1)
                    # Google did it, but the answer never came.
                    out = real(self.google, request, timeout)
                    if len(n) == at:
                        raise Killed
                    return out
                with mock.patch("media.google.BATCH", 2), mock.patch("media.google.send", dies):
                    try:
                        self.upload()
                    except Killed:
                        pass
                if len(n) < at:
                    break
                with self.subTest(start=start, by=by, at=at):
                    r = self.upload()
                    self.assertEqual((r["problems"], self.online()), ([], {"days": self.BY_DAY, "parts": self.BY_PART, "": ["0", "1", "2", "3", "4"]}[by]))
                    self.assertTrue(self.verified())
                    self.assertEqual(sum(name.startswith("DSC") for name in self.google.names.values()), 5)
                    self.assertEqual([self.online(a) for a in list(self.google.albums)[1:]], [["1", "2"], ["3"]])
            # It got to the end, so there's no request it wasn't cut off at.
            self.assertTrue(15 < at < 79)

    def test_a_version_replaced_just_before_an_interruption_is_taken_out(self):
        self.finish("days")
        self.upload()
        (self.album / "01 Friday 1 May/DSC_0001.jpg").write_bytes(b"edited")
        with mock.patch("media.google.remove", side_effect=Killed), self.assertRaises(Killed):
            self.upload()
        self.assertEqual(len(self.online()), 9)
        self.upload()
        self.assertEqual(self.online(), self.BY_DAY)

    def test_what_the_owner_added_to_the_album_online_stays(self):
        self.finish("days")
        self.upload()
        self.google.items["mine"], self.google.names["mine"] = b"mine", "sunset.jpg"
        self.google.albums["A1"].append("mine")
        self.finish("")
        self.upload()
        self.assertEqual(sorted(self.online()), ["0", "1", "2", "3", "4", "sunset"])

    def test_a_refused_title_picture_neither_blocks_nor_unlocks(self):
        self.finish("days")
        for p in self.album.rglob("00 Saturday*"):
            os.rename(p, p.with_name("00 broken.jpg"))
        action = self.trip.actions.get(undone_at=None)
        action.details["sections"][1]["picture"] = "00 broken.jpg"
        action.save()
        r = self.upload()
        self.assertEqual(([p["file"] for p in r["problems"]], self.verified(), self.trip.parts_changed), (["00 broken.jpg"], True, True))

    def test_a_problem_with_the_order_is_reported_and_tried_again(self):
        self.split(Sintra=[1, 2], Belém=[3])
        self.finish("days")
        self.upload()
        self.finish("parts")
        self.google.fail = [(":batchRemoveMediaItems", 403)]
        r = self.upload()
        self.assertEqual(([p["file"] for p in r["problems"]], self.verified(), self.trip.parts_changed), (["Order of the album"], True, True))
        self.assertEqual((self.upload()["problems"], self.online()), ([], self.BY_PART))
        self.trip.refresh_from_db()
        self.assertFalse(self.trip.parts_changed)

    def test_a_place_google_wont_take_is_put_right_afterwards(self):
        self.finish()
        self.upload()
        self.finish("days")
        self.google.fail = [(":batchCreate", 400)]
        self.assertEqual((self.upload()["problems"], self.online(), self.verified()), ([], self.BY_DAY, True))

    # Asking for it

    def test_the_owner_chooses_and_hears_when_the_parts_changed(self):
        self.split(Sintra=[1, 2])
        url = f"/api/trips/{self.trip.id}/finish"
        self.sign_in(self.friend)
        self.assertEqual((self.client.get(url).status_code, self.post(url, {"by": "days"}).status_code), (403, 403))
        self.sign_in()
        plan = {"parts": [{"folder": "01 Sintra", "count": 2}, {"folder": "02 Other photos", "count": 3}],
                "days": [{"folder": "01 Friday 1 May", "count": 2}, {"folder": "02 Saturday 2 May", "count": 2}, {"folder": "03 Sunday 3 May", "count": 1}]}
        self.assertEqual(self.client.get(url).json(), {"by": "", "made": None, "changed": 0, **plan})
        self.assertEqual(self.post(url, {"by": "weeks"}).status_code, 400)
        self.assertEqual(self.post(url, {"by": "parts"}).status_code, 200)
        worker.run(Job.objects.get())
        Job.objects.all().delete()
        self.assertEqual(self.client.get(url).json(), {"by": "parts", "made": "parts", "changed": 0, **plan})
        self.split(Belém=[3])
        self.assertEqual(self.client.get(url).json()["changed"], 1)
        Part.objects.filter(name="Sintra").update(name="The palace")
        self.assertEqual(self.client.get(url).json()["changed"], 3)
        Part.objects.all().delete()
        self.assertEqual(self.client.get(url).json()["changed"], 5)
        # An older page doesn't say how, so it stays as it was.
        self.post(url)
        self.assertEqual(Job.objects.get().params, {"by": None})
        self.trip.refresh_from_db()
        undo.undo_last(self.trip)
        self.assertEqual({k: v for k, v in self.client.get(url).json().items() if k in ("by", "made")}, {"by": "parts", "made": None})


class TitleTest(SorterTest):
    def test_days_in_short(self):
        def said(*days):
            return titles.days_in_short([datetime(2026, 5, 1).date() + timedelta(days=d - 1) for d in days])
        self.assertEqual([said(), said(1), said(3, 1, 2), said(1, 2), said(1, 4, 9), said(1, 4, 9, 20), said(-1, 1)],
                         ["", "Friday 1 May 2026", "1 to 3 May 2026", "1 and 2 May 2026", "1, 4 and 9 May 2026", "4 days, 1 to 20 May 2026", "29 April and 1 May 2026"])
        self.assertEqual(titles.days_in_short([datetime(2025, 12, 31).date(), datetime(2026, 1, 1).date()]), "31 December 2025 and 1 January 2026")

    def test_any_name_fits(self):
        for name in ("Sintra", "京" * 80, "W" * 80, "🏄", "a " * 40, ""):
            with self.subTest(name=name):
                im = titles.picture(name, "1 May 2026").convert("L")
                left, _, right, _ = im.point(lambda v: 255 * (v > 40)).getbbox()
                self.assertGreaterEqual(left, (titles.SIZE[0] - titles.SIZE[1]) / 2)
                self.assertLessEqual(right, (titles.SIZE[0] + titles.SIZE[1]) / 2)
