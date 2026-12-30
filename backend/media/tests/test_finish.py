import errno
import json
import shutil
from datetime import datetime
from pathlib import Path
from unittest import mock

from django.core.management import call_command
from django.db import OperationalError, transaction
from PIL import Image

from media import analysis, files, finish, importer, space, tell
from media.auth import UserError
from media.inuse import InUse
from media.management.commands import worker
from media.models import Action, Job, Media, Source, Trip, Vote

from .base import SorterTest, quiet, without_early_previews, write_jpeg, write_nef


class FinishTest(SorterTest):
    def setUp(self):
        super().setUp()
        self.base = files.photo_dir(self.trip)

    def names(self, folder):
        return sorted(p.name for p in (self.base / folder).iterdir()) if (self.base / folder).exists() else []

    def test_folders_follow_the_votes(self):
        self.photos(5)
        self.bring_in()
        self.vote(["share", "album", "maybe", "reject", None])
        result = finish.finish(self.trip, quiet)
        self.assertEqual((result["album"], result["share"], result["rejected"], result["problems"]), (2, 1, 1, []))
        self.assertEqual(self.names("Album"), ["DSC_0000.jpg", "DSC_0001.jpg"])
        self.assertEqual(self.names("Share/Feed"), ["DSC_0000.jpg"])
        self.assertEqual(self.names("Share/Stories"), ["DSC_0000.jpg"])
        self.assertEqual(self.names("Rejects"), ["DSC_0003.NEF"])
        self.assertEqual(self.names("Originals"), ["DSC_0000.NEF", "DSC_0001.NEF", "DSC_0002.NEF", "DSC_0004.NEF"])
        listed = json.loads((self.base / "Review/To edit.json").read_text())
        self.assertEqual([p["file"] for p in listed["photos"]], ["DSC_0000.NEF"])

    def test_sizes_and_private_details(self):
        folder = self.root / "phone"
        write_jpeg(folder / "a.jpg", gps=True, orientation=6)
        self.bring_in(Source.FOLDER, folder)
        self.vote(["share"])
        finish.finish(self.trip, quiet)
        for sub, size in (("Feed", (600, 750)), ("Stories", (506, 900))):
            with Image.open(self.base / f"Share/{sub}/a.jpg") as im:
                self.assertEqual(im.size, size)
                self.assertFalse(im.getexif().get_ifd(34853))
                self.assertEqual(im.getexif().get_ifd(34665)[36867], "2026:05:01 10:00:00")
                self.assertIn("icc_profile", im.info)
        self.assertEqual((self.base / "Album/a.jpg").read_bytes(), (folder / "a.jpg").read_bytes())

    def test_raw_album_photo_keeps_place_and_date(self):
        from .base import write_nef
        write_nef(self.card / "a.NEF", gps=True)
        self.bring_in()
        self.vote(["album"])
        finish.finish(self.trip, quiet)
        with Image.open(self.base / "Album/a.jpg") as im:
            gps = im.getexif().get_ifd(34853)
            self.assertEqual((im.size, gps[1], float(gps[2][1]), gps[3]), ((900, 600), "N", 30.0, "W"))

    def test_linked_photos_never_move(self):
        folder = self.root / "library"
        before = {p: p.read_bytes() for p in self.photos(2, folder)}
        self.bring_in(Source.FOLDER, folder, managed=False)
        self.vote(["album", "reject"])
        self.assertEqual(finish.finish(self.trip, quiet)["rejected"], 0)
        self.assertEqual({p: p.read_bytes() for p in folder.iterdir()}, before)

    def test_turning_a_photo_while_finishing_is_kept(self):
        self.photos(2)
        self.bring_in()
        self.vote(["album", "reject"])

        def progress(done, total, name):
            Media.objects.filter(filename=name).update(orientation=6)
        finish.finish(self.trip, progress)
        m = Media.objects.get(filename="DSC_0001.NEF")
        self.assertEqual((m.orientation, m.state, Path(m.path).parent.name), (6, Media.REJECTED, "Rejects"))

    def test_the_folder_is_shown_with_share_next_to_it(self):
        self.photos(2)
        self.bring_in()
        self.vote(["share", "album"])
        self.sign_in()
        with mock.patch("media.system.reveal") as reveal:
            self.post(f"/api/trips/{self.trip.id}/folder")
            finish.finish(self.trip, quiet)
            self.post(f"/api/trips/{self.trip.id}/folder")
            shutil.rmtree(self.base)
            gone = self.post(f"/api/trips/{self.trip.id}/folder")
        self.assertEqual([c.args[0] for c in reveal.call_args_list], [self.base, self.base / "Album"])
        self.assertEqual(gone.status_code, 400)

    def test_undo_restores_everything(self):
        self.photos(3)
        (self.card / "DCIM/DSC_0002.xmp").write_text("edits")
        self.bring_in()
        before = self.names("Originals")
        self.vote(["share", "album", "reject"])
        finish.finish(self.trip, quiet)
        self.assertEqual(self.names("Rejects"), ["DSC_0002.NEF", "DSC_0002.xmp"])
        self.assertEqual(finish.undo_last(self.trip), {"kept_edited": []})
        self.assertEqual(self.names("Originals"), before)
        self.assertEqual(self.names("Album") + self.names("Share/Feed") + self.names("Rejects"), [])
        self.assertFalse(Media.objects.exclude(state="active").exists())
        self.assertTrue(all(Path(m.path).exists() for m in Media.objects.all()))
        self.assertIsNone(finish.undo_last(self.trip))

    def test_edited_files_survive_undo_and_finishing_again(self):
        self.photos(1)
        self.bring_in()
        self.vote(["share"])
        finish.finish(self.trip, quiet)
        edited = self.base / "Share/Feed/DSC_0000.jpg"
        edited.write_bytes(b"edited by hand")
        self.assertEqual(finish.undo_last(self.trip), {"kept_edited": [str(edited)]})
        finish.finish(self.trip, quiet)
        self.assertEqual(edited.read_bytes(), b"edited by hand")

    def test_finishing_again_follows_changed_votes(self):
        self.photos(3)
        self.bring_in()
        self.vote(["album", "reject", "reject"])
        finish.finish(self.trip, quiet)
        self.vote(["reject", "album", "reject"])
        finish.finish(self.trip, quiet)
        self.assertEqual(self.names("Album"), ["DSC_0001.jpg"])
        self.assertEqual(self.names("Rejects"), ["DSC_0000.NEF", "DSC_0002.NEF"])

    def test_missing_original_stops_before_changing_anything(self):
        self.photos(4)
        self.bring_in()
        self.vote(["album", "reject", "share", "album"])
        for name in ("DSC_0000.NEF", "DSC_0002.NEF"):
            (self.base / "Originals" / name).unlink()
        job = Job.objects.create(trip=self.trip, kind="finish")
        without_early_previews(self)
        with mock.patch("media.helper.build"):
            call_command("worker", once=True)
        job.refresh_from_db()
        self.assertEqual((job.state, job.error), (Job.FAILED, "2 originals aren't available. Reconnect the drive or put them back, then try again."))
        # Each is named, and not only the first.
        self.assertEqual(job.result, {"problems": [{"file": n, "problem": f"It isn't in {self.base / 'Originals'} now"} for n in ("DSC_0000.NEF", "DSC_0002.NEF")]})
        self.assertEqual(self.names("Rejects") + self.names("Album"), [])

    def test_crash_while_moving_can_be_undone(self):
        self.photos(4)
        self.bring_in()
        self.vote(["album", "reject", "reject", "reject"])
        real = files.give_name
        for after in (False, True):
            n = []

            def dies(a, b):
                if "Rejects" in str(b):
                    n.append(1)
                    if len(n) == 2:
                        if after:
                            real(a, b)
                        raise KeyboardInterrupt
                real(a, b)
            with self.subTest(after=after):
                with mock.patch("media.files.give_name", dies), mock.patch.object(finish.Action, "save", self.save_until_dead(n)), self.assertRaises(KeyboardInterrupt):
                    finish.finish(self.trip, quiet)
                self.assertEqual(len(self.names("Rejects")), 2 if after else 1)
                finish.undo_last(self.trip)
                self.assertEqual((len(self.names("Originals")), self.names("Rejects")), (4, []))
                self.assertTrue(all(Path(m.path).exists() for m in Media.objects.all()))

    def renamed_to(self, m, name):
        """What an earlier version did: a newer photo has the name that one in Rejects had."""
        path = Path(m.path).with_name(name)
        Path(m.path).rename(path)
        Media.objects.filter(id=m.id).update(path=str(path), filename=name)
        m.refresh_from_db()

    def test_undo_never_gives_a_photo_the_file_of_another(self):
        self.photos(2)
        self.bring_in()
        self.vote(["album", "reject"])
        finish.finish(self.trip, quiet)
        gone = Media.objects.get(state=Media.REJECTED)
        Path(gone.path).unlink()
        write_nef(self.root / "later" / gone.filename, 9)
        self.bring_in(Source.FOLDER, self.root / "later")
        later = Media.objects.order_by("-id").first()
        # The name stays taken while the photo that had it may come back.
        self.assertEqual(later.filename, "DSC_0001-2.NEF")
        self.renamed_to(later, gone.filename)
        finish.undo_last(self.trip)
        gone.refresh_from_db()
        self.assertNotEqual(gone.path, later.path)
        self.assertFalse(Path(gone.path).exists())

    def test_an_undo_interrupted_while_giving_a_file_another_name(self):
        """A newer photo took its old name while it was in Rejects."""
        self.photos(2)
        self.bring_in()
        self.vote(["album", "reject"])
        for again in (finish.undo_last, finish.settle, lambda trip: finish.finish(trip, quiet)):
            finish.finish(self.trip, quiet)
            old = Media.objects.get(state=Media.REJECTED)
            write_nef(self.root / "later" / Path(old.path).name, old.id + 90 + Media.objects.count())
            self.bring_in(Source.FOLDER, self.root / "later")
            self.renamed_to(Media.objects.order_by("-id").first(), Path(old.path).name)
            with mock.patch.object(Media, "save", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
                finish.undo_last(self.trip)
            # The owner changes their mind too, so finishing needs it.
            Vote.objects.filter(media=old).update(choice="album")
            again(self.trip)
            old.refresh_from_db()
            self.assertEqual((files.hash_file(old.path), Path(old.path).parent.name), (old.sha256, "Originals"))
            finish.undo_last(self.trip)
            Vote.objects.filter(media=old).update(choice="reject")

    def test_an_import_after_a_crash_never_takes_the_place_of_a_photo(self):
        """The app closed right after a pair moved to Rejects and before that was in the database. Then others with the same names arrive."""
        write_nef(self.root / "a/PAIR.NEF", 1)
        write_jpeg(self.root / "a/PAIR.JPG", 1)
        write_nef(self.root / "a/KEEP.NEF", 2, when=datetime(2026, 5, 2))
        self.bring_in(Source.FOLDER, self.root / "a")
        self.vote(["reject", "album"])
        for n, settled in enumerate((False, True)):
            with mock.patch.object(Media, "save", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
                finish.finish(self.trip, quiet)
            pair = Media.objects.get(filename="PAIR.NEF")
            self.assertFalse(Path(pair.path).exists() or Path(pair.companions[0]).exists())
            if settled:
                finish.settle(self.trip)
                pair.refresh_from_db()
                self.assertEqual((pair.state, Path(pair.path).parent.name, Path(pair.path).exists()), (Media.REJECTED, "Rejects", True))
            write_nef(self.root / f"b{n}/PAIR.NEF", 10 + n, when=datetime(2026, 5, 3 + n))
            write_jpeg(self.root / f"b{n}/PAIR.JPG", 10 + n, when=datetime(2026, 5, 3 + n))
            self.bring_in(Source.FOLDER, self.root / f"b{n}")
            finish.undo_last(self.trip)
            for m in Media.objects.all():
                self.assertEqual(files.hash_file(m.path), m.sha256)
            pair.refresh_from_db()
            self.assertEqual(Path(pair.companions[0]).read_bytes(), (self.root / "a/PAIR.JPG").read_bytes())
            everything = [p for m in Media.objects.all() for p in (m.path, *m.companions)]
            self.assertEqual(len(everything), len(set(map(files.same, everything))))

    def test_another_file_in_rejects_is_never_taken_for_the_photo(self):
        self.photos(2)
        self.bring_in()
        self.vote(["album", "reject"])
        finish.finish(self.trip, quiet)
        m = Media.objects.get(state=Media.REJECTED)
        Path(m.path).rename(self.root / "taken out.NEF")
        other = write_nef(Path(m.path), 77).read_bytes()
        self.assertEqual([p["file"] for p in finish.undo_last(self.trip)["problems"]], ["DSC_0001.NEF"])
        self.assertEqual((self.base / "Rejects/DSC_0001.NEF").read_bytes(), other)
        m.refresh_from_db()
        self.assertFalse(Path(m.path).exists())

    # Photos that another trip uses where they are

    def link(self, folder):
        """Another trip that reads its photos from there. Returns them."""
        other = Trip.objects.create(name=f"Other {Trip.objects.count()}")
        importer.run(Source.objects.create(trip=other, kind=Source.FOLDER, managed=False, location=str(folder)), quiet)
        return list(other.media.all())

    def in_between(self, name, data=b"saved by another app"):
        """Another app saves a file at the very moment the app gives a file the name it saw was free. Once, under the first name that's asked for."""
        real, saved = files.free_path, []

        def found(folder, wanted, *more):
            path = real(folder, wanted, *more)
            if not saved and path.name == name:
                path.write_bytes(data)
                saved.append(path)
            return path
        return mock.patch("media.files.free_path", found), saved

    def test_no_move_ever_replaces_a_file_that_shows_up_in_between(self):
        self.photos(2)
        with (while_copying := self.in_between("DSC_0000.NEF"))[0]:
            self.bring_in()
        self.vote(["album", "reject"])
        with (while_rejecting := self.in_between("DSC_0001.NEF"))[0]:
            finish.finish(self.trip, quiet)
        m = Media.objects.get(state=Media.REJECTED)
        self.assertEqual((Path(m.path).name, files.hash_file(m.path)), ("DSC_0001-2.NEF", m.sha256))
        with (while_undoing := self.in_between("DSC_0001.NEF"))[0]:
            finish.undo_last(self.trip)
        for _, saved in (while_copying, while_rejecting, while_undoing):
            self.assertEqual([p.read_bytes() for p in saved], [b"saved by another app"])
        for m in Media.objects.all():
            self.assertEqual((files.hash_file(m.path), Path(m.path).parent.name), (m.sha256, "Originals"))

    def test_an_edit_saved_while_undoing_is_kept(self):
        """Right after the app saw that the file is still its own."""
        self.photos(2)
        self.bring_in()
        self.vote(["share", "album"])
        finish.finish(self.trip, quiet)
        real, edits = files.hash_file, {}
        made = {c["path"] for c in finish.finishes(self.trip).first().details["created"]}

        def edited(path):
            sha = real(path)
            if str(path) in made and str(path) not in edits:
                edits[str(path)] = f"edited {len(edits)}".encode()
                Path(path).write_bytes(edits[str(path)])
            return sha
        with mock.patch("media.files.hash_file", edited):
            kept = finish.undo_last(self.trip)["kept_edited"]
        self.assertEqual(set(kept), made)
        self.assertEqual({str(p): Path(p).read_bytes() for p in made}, edits)
        self.assertEqual([p.name for p in self.base.iterdir() if p.name.startswith(".making")], [])

    def test_what_another_trip_uses_is_never_moved_or_removed(self):
        self.photos(3)
        self.bring_in()
        way_there = self.root / "way there"
        way_there.symlink_to(self.base / "Originals")
        for folder in (self.base / "Originals", way_there):
            with self.subTest(folder=folder.name):
                linked = self.link(folder)
                self.assertEqual(len(linked), 3)
                self.vote(["album", "reject", "reject"])
                result = finish.finish(self.trip, quiet)
                self.assertEqual([p["problem"] for p in result["problems"]], [f"{linked[0].trip.name} uses this file where it is, so it wasn't moved to Rejects"] * 2)
                self.assertEqual(space.trash_rejects(self.trip)["trashed"], 0)
                finish.undo_last(self.trip)
                self.assertTrue(all(files.hash_file(m.path) == m.sha256 for m in Media.objects.all()))
                Trip.objects.exclude(id=self.trip.id).delete()

    def test_a_photo_that_another_trip_links_to_after_a_crash_keeps_its_file(self):
        """Undoing was interrupted after the file moved back, and then another trip started reading it there."""
        self.photos(2)
        self.bring_in()
        self.vote(["album", "reject"])
        for again in (finish.undo_last, finish.settle, lambda trip: finish.finish(trip, quiet)):
            finish.finish(self.trip, quiet)
            with mock.patch.object(Media, "save", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
                finish.undo_last(self.trip)
            self.assertEqual(len(self.link(self.base / "Originals")), 2)
            again(self.trip)
            self.assertTrue(all(files.hash_file(m.path) == m.sha256 for m in Media.objects.all()))
            Trip.objects.exclude(id=self.trip.id).delete()

    def test_what_this_trip_links_to_itself_stays_too(self):
        """Its own Album. Choosing that is refused now, but a library can have it from before."""
        self.photos(3)
        self.bring_in()
        self.vote(["album", "reject", "album"])
        finish.finish(self.trip, quiet)
        importer.run(Source.objects.create(trip=self.trip, kind=Source.FOLDER, managed=False, location=str(self.base / "Album")), quiet)
        linked = list(self.trip.media.filter(managed=False))
        self.assertEqual(len(linked), 2)
        said = finish.undo_last(self.trip)["problems"]
        self.assertEqual({p["problem"] for p in said}, {"Another photo in this trip uses this file where it is, so it wasn't removed"})
        self.assertTrue(all(files.hash_file(m.path) == m.sha256 for m in Media.objects.all()))

    def test_folders_that_finishing_makes_cant_be_imported(self):
        self.photos(2)
        self.bring_in()
        self.vote(["album", "reject"])
        finish.finish(self.trip, quiet)
        (self.root / "way").symlink_to(self.base / "Album")
        self.sign_in()
        for folder, status in ((self.base / "Album", 400), (self.base / "Rejects", 400), (self.base / "Share/Feed", 400), (self.root / "way", 400), (self.base / "Originals", 200)):
            for managed in (True, False):
                Job.objects.all().delete()
                self.assertEqual(self.post(f"/api/trips/{self.trip.id}/import", {"kind": "folder", "location": str(folder), "managed": managed}).status_code, status, folder)

    def test_what_another_trip_uses_in_the_folders_that_were_made_stays(self):
        self.photos(3)
        self.bring_in()
        self.vote(["album", "reject", "album"])
        finish.finish(self.trip, quiet)
        linked = self.link(self.base / "Rejects") + self.link(self.base / "Album")
        self.assertEqual(len(linked), 3)
        with mock.patch("media.helper.stream", side_effect=AssertionError):
            self.assertIn("Other 1 uses DSC_0001.NEF", space.trash_rejects(self.trip)["problems"][0]["problem"])
        self.assertEqual(len(finish.undo_last(self.trip)["problems"]), 3)
        self.assertTrue(all(files.hash_file(m.path) == m.sha256 for m in Media.objects.all()))
        # It's still this trip's photo as well, and can be kept or rejected as before.
        for choice, count in (("reject", 2), ("album", 3)):
            self.vote([None, choice])
            self.assertEqual(finish.finish(self.trip, quiet)["album"], count)
            self.assertTrue(all(files.hash_file(m.path) == m.sha256 for m in Media.objects.all()))

    def save_until_dead(self, n):
        """A killed process never reaches its cleanup, so nothing is saved after the interruption."""
        real, before = finish.Action.save, []

        def save(action, *a, **k):
            if len(n) == 2 and before:
                return
            before.append(1)
            real(action, *a, **k)
        return save

    def test_google_photos_are_listed_not_duplicated(self):
        folder = self.root / "takeout"
        self.photos(2, folder, write_jpeg)
        self.bring_in(Source.TAKEOUT, folder)
        self.vote(["share", "album"])
        result = finish.finish(self.trip, quiet)
        self.assertEqual(result["in_google"], ["DSC_0001.JPG"])
        self.assertEqual(self.names("Album"), ["DSC_0000.jpg"])

    def test_only_the_owner_decides(self):
        self.photos(2)
        self.bring_in()
        self.vote(["album", "album"])
        self.vote(["reject", "share"], self.friend)
        result = finish.finish(self.trip, quiet)
        self.assertEqual((result["album"], result["share"], result["rejected"]), (2, 0, 0))

    def test_photos_whose_names_come_out_the_same_all_get_a_file(self):
        """Two cameras and a phone that all count from 1, and accents written in two ways."""
        for i, name in enumerate(("a/IMG_1.JPG", "b/IMG_1.NEF", "c/IMG_1.JPG")):
            (write_nef if name.endswith("NEF") else write_jpeg)(self.card / name, i, when=datetime(2026, 5, 1, 10 + i))
        self.bring_in()
        # The third is stored as IMG_1-2, which is also what the second would be called here.
        self.assertEqual(sorted(Media.objects.values_list("id", "filename"))[1:], [(2, "IMG_1.NEF"), (3, "IMG_1-2.JPG")])
        linked = self.root / "linked"
        for i, name in enumerate(("a/\u00e9.jpg", "b/e\u0301.jpg")):
            write_jpeg(linked / name, 10 + i, when=datetime(2026, 5, 2, 10 + i))
        self.bring_in(Source.FOLDER, linked, managed=False)
        self.vote(["share"] * 5)
        finish.finish(self.trip, quiet)
        self.assertEqual([len(self.names(f)) for f in ("Album", "Share/Feed", "Share/Stories")], [5, 5, 5])

    def test_the_longest_names_there_are(self):
        long = "x" * 251 + ".jpg"
        for i in (1, 2):
            write_jpeg(self.root / "in" / str(i) / long, i)
        self.assertEqual(self.bring_in(Source.FOLDER, self.root / "in"), {"added": 2, "duplicates": 0, "problems": []})
        self.vote(["share"] * 2)
        self.assertEqual(finish.finish(self.trip, quiet)["problems"], [])
        self.assertEqual([len(self.names(f)) for f in ("Originals", "Album", "Share/Feed")], [2, 2, 2])

    def test_a_full_disk_is_said_in_words_and_nothing_is_lost(self):
        self.photos(2)
        self.bring_in()
        self.vote(["album", "reject"])
        job = Job.objects.create(trip=self.trip, kind="finish")
        with mock.patch("media.helper.build"), mock.patch("media.finish.save_jpeg", side_effect=OSError(28, "No space left on device")), \
                mock.patch("media.finish.write_lists", side_effect=OSError(28, "No space left on device", "/a/b")):
            call_command("worker", once=True)
        job.refresh_from_db()
        self.assertEqual((job.state, job.error), ("failed", "The disk is full. Free some space, then try again."))
        for m in Media.objects.all():
            self.assertEqual(files.hash_file(m.path), m.sha256)

    def test_the_worker_goes_on_after_a_disk_so_full_that_it_could_not_even_note_that(self):
        self.photos(2)
        self.bring_in()
        self.vote(["album", "reject"])
        job, saved, waits = Job.objects.create(trip=self.trip, kind="finish"), worker.end, []

        def end(*args, **how):
            if not waits:
                raise OperationalError("database or disk is full")
            saved(*args, **how)

        def wait(seconds):
            waits.append(seconds)
            if len(waits) == 1:
                job.refresh_from_db()
                self.assertEqual(job.state, "running")
            elif len(waits) == 2:
                # Noted as interrupted, like after the app was closed, so the owner can start it again.
                job.refresh_from_db()
                self.assertEqual((job.state, job.error), ("failed", "Interrupted. Start it again to continue."))
                Job.objects.filter(id=job.id).update(state="queued")
            else:
                raise SystemExit
        with mock.patch("media.helper.build"), mock.patch.object(worker, "end", end), mock.patch.object(worker.time, "sleep", wait), self.assertRaises(SystemExit):
            call_command("worker")
        job.refresh_from_db()
        self.assertEqual((job.state, self.names("Album")), ("done", ["DSC_0000.jpg"]))

    def test_the_worker_waits_when_the_disk_is_full_as_it_starts(self):
        with mock.patch("media.helper.build"), mock.patch.object(worker, "recover", side_effect=[OperationalError("database or disk is full"), None]) as recover, \
                mock.patch.object(worker.time, "sleep", side_effect=[None, SystemExit]), self.assertRaises(SystemExit):
            call_command("worker")
        self.assertEqual(recover.call_count, 2)

    def test_an_original_that_was_cut_short_since_never_gets_into_the_album(self):
        self.photos(3, maker=write_jpeg)
        self.bring_in()
        self.vote(["album"] * 3)
        bad, edited, _ = self.trip.media.order_by("taken_at")
        Path(bad.path).write_bytes(Path(bad.path).read_bytes()[:-3000])
        write_jpeg(Path(edited.path), 9)
        problems = finish.finish(self.trip, quiet)["problems"]
        self.assertEqual(self.names("Album"), ["DSC_0001.jpg", "DSC_0002.jpg"])
        self.assertEqual([p["file"] for p in problems], [bad.filename, edited.filename])
        self.assertIn("copy it again", problems[0]["problem"])
        self.assertIn("isn't the file that was imported anymore", problems[1]["problem"])

    def test_a_copy_of_an_original_that_changed_is_made_again_once_the_original_is_good(self):
        """It has the name of a file that comes out the same, so it was put back each time, and nobody heard of it again."""
        self.photos(1, maker=write_jpeg)
        self.bring_in()
        self.vote(["album"])
        original, album = Path(self.trip.media.get().path), files.photo_dir(self.trip) / "Album/DSC_0000.JPG"
        good, changed = original.read_bytes(), write_jpeg(self.root / "other.jpg", 9).read_bytes()
        original.write_bytes(changed)
        self.assertEqual(len(finish.finish(self.trip, quiet)["problems"]), 1)
        self.assertEqual((finish.finish(self.trip, quiet)["problems"], album.read_bytes()), ([], changed))
        self.assertIn("isn't the file it was", tell.unseen(self.trip)[0]["problem"])
        original.write_bytes(good)
        self.assertEqual((finish.finish(self.trip, quiet)["problems"], album.read_bytes()), ([], good))
        self.assertIn("of", finish.finishes(self.trip).first().details["created"][0])
        self.assertEqual(finish.undo_last(self.trip), {"kept_edited": []})
        self.assertFalse(album.exists())

    def test_a_list_that_could_not_be_removed_is_written_again_later(self):
        """It was renamed as if someone had edited it, and the log had two sums for one file. A locked one stopped the whole finish at its end."""
        self.photos(3)
        self.bring_in()
        self.vote(["album", "share", "album"])
        finish.finish(self.trip, quiet)
        review, real = files.photo_dir(self.trip) / "Review", files.give_name

        def locked(a, b):
            if Path(a).name == "To edit.json" or review in Path(b).parents and Path(a).parent == review:
                raise PermissionError(errno.EPERM, "Operation not permitted")
            real(a, b)
        before = (review / "To edit.json").read_bytes()
        self.vote(["album"] * 3)
        with mock.patch("media.files.give_name", locked):
            self.assertEqual([p["file"] for p in finish.finish(self.trip, quiet)["problems"]], ["To edit.json"])
        self.assertEqual((review / "To edit.json").read_bytes(), before)
        with mock.patch("media.files.give_name", locked):
            finish.undo_last(self.trip)
        self.assertEqual(finish.finish(self.trip, quiet)["problems"], [])
        created = {c["path"]: c["sha256"] for c in finish.finishes(self.trip).first().details["created"]}
        self.assertEqual(len(created), len(finish.finishes(self.trip).first().details["created"]))
        self.assertEqual({p: files.hash_file(p) for p in created}, created)
        self.assertEqual(json.loads((review / "To edit.json").read_text())["photos"], [])
        # An edited one still stays.
        (review / "Picks.csv").write_text("mine")
        finish.finish(self.trip, quiet)
        self.assertEqual((self.names("Review"), (review / "Picks-2.csv").read_text()), (["Picks-2.csv", "Picks.csv", "To edit.json"], "mine"))

    def test_nothing_chosen(self):
        self.photos(1)
        self.bring_in()
        with self.assertRaisesMessage(UserError, "Nothing is marked"):
            finish.finish(self.trip, quiet)

    def test_crop_keeps_faces(self):
        box, cut = finish.crop_box(3000, 2000, finish.STORY, [[.8, .3, .1, .15]])
        self.assertFalse(cut)
        self.assertLessEqual(box[0], 2400)
        self.assertGreaterEqual(box[2], 2700)
        self.assertAlmostEqual((box[2] - box[0]) / (box[3] - box[1]), 9 / 16, 2)
        self.assertTrue(finish.crop_box(3000, 2000, finish.STORY, [[.05, .3, .1, .1], [.85, .3, .1, .1]])[1])

    def test_an_interruption_remembers_every_file_made_so_far(self):
        """Closing the window kills the worker. A forgotten file would look edited, and stay in the album for good."""
        self.photos(3)
        self.bring_in()
        self.vote(["share", "album", "album"])
        known = []

        def progress(done, total, name):
            known.append({Path(c["path"]).name for a in finish.finishes(self.trip) for c in a.details["created"]})
            if done == 2:
                self.assertEqual(self.names("Album"), ["DSC_0000.jpg", "DSC_0001.jpg"])
        finish.finish(self.trip, progress)
        self.assertEqual(known[1:3], [{"DSC_0000.jpg"}, {"DSC_0000.jpg", "DSC_0001.jpg"}])

    def test_the_log_is_whole_at_any_moment_and_saved_in_small_pieces(self):
        """Megabytes for each of thousands of files were more than half of a finish. Whoever loads the log gets all of it, also when the app closes right then."""
        self.photos(9)
        self.bring_in()
        self.vote(["share", "album", "album", "album", "album", "reject", "reject", "reject", "reject"])
        give, log, sizes = files.give_name, [], []

        def named(a, b):
            action = finish.finishes(self.trip).first()
            # This file is in it already, and so is everything before.
            log.append((str(b), [c["path"] for c in action.details["created"]], [new for e in action.details["moves"] for _, new in e["files"]]))
            sizes.append(action.steps().count())
            give(a, b)
        with mock.patch.object(Action, "MOST", 4), mock.patch("media.files.give_name", named), mock.patch("media.finish.files.give_name", named):
            finish.finish(self.trip, quiet)
        for n, (path, created, moved) in enumerate(log):
            self.assertIn(path, created[-1:] + moved[-1:])
            self.assertEqual(sorted(created + moved), sorted(p for p, _, _ in log[:n + 1]))
        self.assertGreater(len(log), 10)
        self.assertEqual((max(sizes), Action.objects.filter(kind__startswith=Action.STEP).count()), (4, 0))

    def test_the_log_is_whole_while_the_worker_puts_it_together(self):
        """Someone opens the trip right then. The log used to be read in two questions, and what was in rows of their own could be in neither."""
        rows = [{"path": f"{n}"} for n in range(9)]
        for begun, more in ((0, 2), (3, 2), (3, 0)):
            with self.subTest(begun=begun, more=more):
                Action.objects.all().delete()
                log = Action.objects.create(trip=self.trip, kind="finish", details={"created": [], "moves": []})

                def add(n):
                    for _ in range(n):
                        log.details["created"].append(rows[len(log.details["created"])])
                        log.add("created")
                add(begun)
                real, met = Action.from_db.__func__, []

                def from_db(cls, *args):
                    # The first question was answered, and this happens before the next.
                    if not met:
                        met.append(1)
                        add(1)
                        log.save()
                        add(more)
                    return real(cls, *args)
                with mock.patch.object(Action, "from_db", classmethod(from_db)):
                    seen = finish.finishes(self.trip).get().details["created"]
                self.assertEqual(seen, rows[:len(seen)])
                self.assertGreaterEqual(len(seen), begun)

    def test_the_log_after_a_disk_was_too_full_to_save_all_of_it(self):
        """The database only says so at the very end. What was counted as saved by then would be missing for good once there's space."""
        log = Action.objects.create(trip=self.trip, kind="finish", details={"created": [], "moves": []})

        def add(*names):
            for name in names:
                log.details["created"].append({"path": name})
                log.add("created")

        class Full:
            def __enter__(self):
                self.inside = transaction.atomic()
                self.inside.__enter__()

            def __exit__(self, *error):
                full = OperationalError("database or disk is full")
                self.inside.__exit__(type(full), full, None)
                raise full
        add("a", "b")
        # Another list changed too, so all of it is saved.
        log.details["moves"].append({"files": []})
        with mock.patch("media.models.transaction", mock.Mock(atomic=Full)), self.assertRaises(OperationalError):
            add("c")
        add("d", "e")
        now = Action.objects.get(id=log.id).details
        self.assertEqual(([c["path"] for c in now["created"]], len(now["moves"])), (["a", "b", "c", "d", "e"], 1))

    def test_the_log_after_the_app_closed(self):
        self.photos(4)
        self.bring_in()
        self.vote(["album", "album", "reject", "reject"])
        real = Action.save
        for cut in range(3, 7):
            with self.subTest(cut=cut):
                n = []

                def save(action, *args, **more):
                    n.append(1)
                    if len(n) > cut:
                        raise KeyboardInterrupt
                    real(action, *args, **more)
                with mock.patch.object(Action, "save", save), mock.patch("media.finish.clear", return_value=([], [])), self.assertRaises(KeyboardInterrupt):
                    finish.finish(self.trip, quiet)
                self.assertGreater(Action.objects.filter(kind__startswith=Action.STEP).count(), 0)
                action, moved = finish.finishes(self.trip).first(), {str(self.base / "Rejects" / name) for name in self.names("Rejects")}
                self.assertLessEqual({str(self.base / "Album" / name) for name in self.names("Album")}, {c["path"] for c in action.details["created"]})
                self.assertLessEqual(moved, {p for e in action.details["moves"] for _, p in e["files"]})
                self.assertLessEqual(set(map(files.same, moved)), InUse().moving)
                # Saving it puts the pieces in their place, and everything goes on as always.
                action.save()
                before = action.details
                self.assertEqual((Action.objects.get(id=action.id).details, Action.objects.filter(kind__startswith=Action.STEP).count()), (before, 0))
                finish.undo_last(self.trip)
                self.assertEqual((self.names("Album"), self.names("Rejects"), len(self.names("Originals"))), ([], [], 4))

    def test_the_log_is_in_one_piece_once_the_app_was_opened_again(self):
        """Then someone can go back to a version of the app from before it had several, which would take the newest files for edited ones and lose track of rejects."""
        log = Action.objects.create(trip=self.trip, kind="finish", details={"created": [], "moves": []})
        for n in range(3):
            log.details["created"].append({"path": str(n)})
            log.add("created")

        def saved():
            return [len(d["created"]) for d in Action.objects.filter(id=log.id).values_list("details", flat=True)], Action.objects.filter(kind__startswith=Action.STEP).count()
        self.assertEqual(saved(), ([1], 2))
        worker.recover()
        self.assertEqual(saved(), ([3], 0))

    def test_what_was_half_made_goes_away(self):
        self.photos(1)
        self.bring_in()
        self.vote(["share"])

        def dies(im, m, out, **more):
            out.write_bytes(b"half")
            raise KeyboardInterrupt
        # Closing the window in the middle of a file. Nothing is cleaned up then.
        with mock.patch("media.finish.save_jpeg", dies), mock.patch("media.finish.clear", return_value=([], [])), self.assertRaises(KeyboardInterrupt):
            finish.finish(self.trip, quiet)
        self.assertEqual([p.read_bytes() for p in self.base.glob(".*/*")], [b"half"])
        finish.undo_last(self.trip)
        self.assertEqual((list(self.base.glob(".*")), self.names("Album")), ([], []))

    def test_files_the_app_doesnt_know_are_never_removed(self):
        """Whatever they're called. Names like these were once taken for something half made."""
        self.photos(2)
        self.bring_in()
        self.vote(["share", "album"])
        finish.finish(self.trip, quiet, "days")
        section = next((self.base / "Album").iterdir())
        mine = [self.base / "Album/.making-of.jpg", self.base / "Album/.making.jpg", section / "..making.part.mp4", self.base / "Share/Feed/.making.mov", self.base / ".making/notes.txt", self.base / ".making-of/a.jpg"]
        for p in mine:
            p.parent.mkdir(exist_ok=True)
            p.write_bytes(b"the owner's")
        finish.finish(self.trip, quiet, "days")
        finish.undo_last(self.trip)
        finish.finish(self.trip, quiet, "")
        self.assertEqual([p.read_bytes() for p in mine], [b"the owner's"] * len(mine))

    def test_an_editor_that_saves_meanwhile_keeps_its_file(self):
        """It can save at the very name a file is about to get, while that one is still being made."""
        self.photos(3)
        self.bring_in()
        self.vote(["share", "album", "album"])
        real = finish.Action.save
        for where in ("Album/DSC_0001.jpg", "Share/Stories/DSC_0000.jpg", "Review/Picks.csv"):
            def save(action, *args, **more):
                # The last moment before it gets its name: it's in the log already.
                made = action.details.get("rows") or action.details.get("created")
                if made and made[-1].get("path", "").endswith(where) and not (self.base / where).exists():
                    (self.base / where).write_bytes(b"from the editor")
                real(action, *args, **more)
            with self.subTest(where=where):
                with mock.patch.object(finish.Action, "save", save):
                    problems = finish.finish(self.trip, quiet)["problems"]
                self.assertEqual((self.base / where).read_bytes(), b"from the editor")
                self.assertEqual(len(problems), 1)
                self.assertIn(f"Another app saved {Path(where).name}", problems[0]["problem"])
                self.assertNotIn(str(self.base / where), [c["path"] for c in finish.finishes(self.trip).first().details["created"]])
                # Next time it counts as the photo's edited version, like any other.
                self.assertEqual(finish.finish(self.trip, quiet)["problems"], [])
                finish.undo_last(self.trip)
                left = [p for p in self.base.rglob("*") if p.is_file() and p.parent.name != "Originals"]
                self.assertEqual([p.read_bytes() for p in left], [b"from the editor"])
                left[0].unlink()

    def test_an_edit_saved_while_files_are_set_aside_is_kept(self):
        self.photos(2)
        self.bring_in()
        self.vote(["album", "album"])
        finish.finish(self.trip, quiet)
        first, real = self.base / "Album/DSC_0000.jpg", files.give_name

        def rename(a, b):
            if Path(a) == first:
                first.write_bytes(b"edited just now")
            real(a, b)
        with mock.patch("media.files.give_name", rename):
            self.assertEqual(finish.finish(self.trip, quiet)["problems"], [])
        self.assertEqual(first.read_bytes(), b"edited just now")
        # And by an app that still had it open while it was hidden.
        second, load = self.base / "Album/DSC_0001.jpg", finish.left_in_album

        def late(trip):
            next(p for p in self.base.glob(".*/*") if p.stat().st_size > 100).write_bytes(b"saved late")
            return load(trip)
        with mock.patch("media.finish.left_in_album", late):
            self.assertEqual(finish.finish(self.trip, quiet)["problems"], [])
        self.assertEqual(second.read_bytes(), b"saved late")
        finish.undo_last(self.trip)
        self.assertEqual(self.names("Album"), ["DSC_0000.jpg", "DSC_0001.jpg"])

    def edit_hidden(self, name):
        """What an editor does that still had a file open when it was set aside: it saves into that very file."""
        made = {c.get("of") for a in finish.finishes(self.trip) for c in a.details["created"] if c["path"].endswith(name)}
        hidden = next(p for p in self.base.glob(".*/*") if p.name in made)
        hidden.write_bytes(b"saved late")
        return hidden

    def finish_while_editing(self, name):
        real = finish.left_in_album
        with mock.patch("media.finish.left_in_album", lambda trip: self.edit_hidden(name) and real(trip)):
            return finish.finish(self.trip, quiet)["problems"]

    def test_a_late_edit_of_a_photo_thats_out_now_is_kept(self):
        self.photos(2)
        self.bring_in()
        self.vote(["album", "album"])
        finish.finish(self.trip, quiet)
        self.vote(["album", "maybe"])
        problems = self.finish_while_editing("DSC_0001.jpg")
        self.assertEqual((self.base / "Album/DSC_0001.jpg").read_bytes(), b"saved late")
        self.assertEqual(problems, [{"file": "DSC_0001.jpg", "problem": "An app saved a new version while the folders were being made. It was kept as Album/DSC_0001.jpg"}])
        self.assertEqual((self.names("Album"), list(self.base.glob(".*"))), (["DSC_0000.jpg", "DSC_0001.jpg"], []))

    def test_a_late_edit_of_a_photo_that_was_turned_goes_next_to_the_new_one(self):
        self.photos(1)
        self.bring_in()
        self.vote(["album"])
        finish.finish(self.trip, quiet)
        Media.objects.update(orientation=6, orientation_source="manual")
        problems = self.finish_while_editing("DSC_0000.jpg")
        self.assertEqual((self.base / "Album/DSC_0000-2.jpg").read_bytes(), b"saved late")
        with Image.open(self.base / "Album/DSC_0000.jpg") as im:
            self.assertEqual(im.size, (600, 900))
        self.assertIn("kept as Album/DSC_0000-2.jpg", problems[0]["problem"])

    def test_a_late_edit_whose_name_was_taken_is_kept_too(self):
        """Two apps at once: one saves the file that's set aside, the other a new one at its name."""
        self.photos(1)
        self.bring_in()
        self.vote(["album"])
        finish.finish(self.trip, quiet)
        path, real = self.base / "Album/DSC_0000.jpg", files.give_name

        def give_name(temp, target):
            if Path(target) == path and not path.exists():
                path.write_bytes(b"the other app's")
            real(temp, target)
        with mock.patch("media.finish.files.give_name", give_name):
            problems = self.finish_while_editing("DSC_0000.jpg")
        self.assertEqual((path.read_bytes(), (self.base / "Album/DSC_0000-2.jpg").read_bytes()), (b"the other app's", b"saved late"))
        self.assertIn("Another app saved DSC_0000.jpg", problems[0]["problem"])

    def test_an_edit_whose_name_is_taken_while_its_set_aside_is_kept(self):
        self.photos(1)
        self.bring_in()
        self.vote(["album"])
        finish.finish(self.trip, quiet)
        path, real = self.base / "Album/DSC_0000.jpg", files.give_name

        def rename(a, b):
            if Path(a) == path:
                path.write_bytes(b"edited just now")
                real(a, b)
                path.write_bytes(b"the other app's")
            else:
                real(a, b)
        with mock.patch("media.files.give_name", rename):
            finish.finish(self.trip, quiet)
        self.assertEqual((path.read_bytes(), (self.base / "Album/DSC_0000-2.jpg").read_bytes()), (b"the other app's", b"edited just now"))

    def test_a_late_edit_after_an_interruption_is_kept(self):
        """The window was closed with files set aside, and the editor saved after that. Once before the new finish was in the log, and once after."""
        self.photos(3)
        self.bring_in()
        for stop in ("media.finish.output_names", "media.finish.save_jpeg"):
            for then in ("undo", "finish"):
                with self.subTest(stop=stop, then=then):
                    self.vote(["album"] * 3)
                    finish.finish(self.trip, quiet)
                    self.vote(["album", "maybe", "album"])
                    Media.objects.filter(filename="DSC_0002.NEF").update(iso=100 if then == "undo" else 50)
                    with mock.patch(stop, side_effect=KeyboardInterrupt), mock.patch("media.finish.clear", return_value=([], [])), self.assertRaises(KeyboardInterrupt):
                        finish.finish(self.trip, quiet)
                    out, changed = (self.edit_hidden(f"DSC_000{n}.jpg") for n in (1, 2))
                    if then == "undo":
                        finish.undo_last(self.trip)
                    else:
                        finish.finish(self.trip, quiet)
                    self.assertFalse(out.exists() or changed.exists())
                    kept = {p.name: p.read_bytes() for p in (self.base / "Album").iterdir() if p.read_bytes() == b"saved late"}
                    self.assertEqual(kept, dict.fromkeys(("DSC_0001.jpg", "DSC_0002.jpg"), b"saved late"))
                    self.assertEqual(self.names("Album"), ["DSC_0001.jpg", "DSC_0002.jpg"] if then == "undo" else ["DSC_0000.jpg", "DSC_0001.jpg", "DSC_0002.jpg"])
                    self.assertEqual(list(self.base.glob(".*")), [])
                    # Clean for the next round.
                    finish.undo_last(self.trip)
                    for name in kept:
                        (self.base / "Album" / name).unlink()

    def test_what_cant_be_checked_isnt_removed(self):
        self.photos(1)
        self.bring_in()
        self.vote(["album"])
        finish.finish(self.trip, quiet)
        with mock.patch("media.finish.output_names", side_effect=KeyboardInterrupt), mock.patch("media.finish.clear", return_value=([], [])), self.assertRaises(KeyboardInterrupt):
            finish.finish(self.trip, quiet)
        hidden = self.edit_hidden("DSC_0000.jpg")
        with mock.patch("media.finish.files.hash_file", side_effect=OSError(5, "Input/output error")), self.assertLogs("media.finish", "ERROR"):
            self.assertEqual(finish.clear(self.trip), ([], []))
        self.assertEqual(hidden.read_bytes(), b"saved late")
        self.assertEqual(finish.clear(self.trip), ([str(self.base / "Album/DSC_0000.jpg")], []))

    def test_a_disk_that_cant_rename_safely_in_one_step(self):
        """exFAT, for one. A name that's taken is still left alone."""
        a, b = self.root / "a", self.root / "b"
        a.write_text("new")
        for error, says in ((errno.ENOTSUP, None), (errno.EACCES, PermissionError)):
            with mock.patch("media.system.rename_new", side_effect=OSError(error, "no")):
                if says:
                    with self.assertRaises(says):
                        files.give_name(a, b)
                    continue
                b.write_text("there")
                with self.assertRaises(FileExistsError):
                    files.give_name(a, b)
                self.assertEqual((a.read_text(), b.read_text()), ("new", "there"))
                b.unlink()
                files.give_name(a, b)
                self.assertEqual(b.read_text(), "new")
                b.rename(a)
        # Another way to write the same name counts, as it does for the disk.
        (self.root / "Cafe\u0301").write_text("there")
        if (self.root / "caf\u00e9").exists():
            with self.assertRaises(FileExistsError):
                files.give_name(a, self.root / "caf\u00e9")

    def test_an_edited_list_is_kept_when_finishing_again(self):
        self.photos(1)
        self.bring_in()
        self.vote(["share"])
        finish.finish(self.trip, quiet)
        (self.base / "Review/Picks.csv").write_text("my notes")
        finish.finish(self.trip, quiet)
        self.assertEqual(self.names("Review"), ["Picks-2.csv", "Picks.csv", "To edit.json"])
        self.assertEqual((self.base / "Review/Picks-2.csv").read_text(), "my notes")

    def made(self):
        self.sign_in()
        return [m["made"] for m in self.client.get(f"/api/trips/{self.trip.id}/media").json()["media"]]

    def test_the_app_knows_what_the_folders_were_made_from(self):
        self.photos(4)
        self.bring_in()
        self.vote(["share", "album", "reject", "maybe"])
        self.assertEqual(self.made(), [None] * 4)
        finish.finish(self.trip, quiet)
        analysis.rotate([Media.objects.first()], 1)
        self.vote(["album", "reject", "album", None])
        self.assertEqual(self.made(), [["share", 1, None, ""], ["album", 1, None, ""], ["reject", 1, None, ""], ["", 1, None, ""]])
        finish.undo_last(self.trip)
        self.assertEqual(self.made(), [None] * 4)

    def test_a_finish_from_before_that_was_recorded_makes_no_claim(self):
        self.photos(1)
        self.bring_in()
        self.vote(["album"])
        finish.finish(self.trip, quiet)
        a = finish.Action.objects.get()
        del a.details["used"]
        a.save()
        self.assertEqual(self.made(), [None])
