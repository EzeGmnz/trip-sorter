import os
import shutil
from datetime import datetime
from pathlib import Path
from unittest import mock

from media import choices, files, finish, google, space
from media.auth import UserError
from media.models import Job, Media, Source, Vote

from .base import SorterTest, quiet, write_jpeg, write_nef
from .test_google import FakeGoogle


def fake_trash(command, *args, lines=()):
    assert command == "trash"
    for p in lines:
        Path(p).unlink()
        yield {"trashed": p}


class SpaceTest(SorterTest):
    def setUp(self):
        super().setUp()
        # Google's side has its own tests, so here it only answers yes once the album is confirmed.
        def verify(trip, client=None):
            if not trip.album_verified_at:
                raise UserError("Upload the album to Google Photos first")
        p = mock.patch("media.google.verify", verify)
        p.start()
        self.addCleanup(p.stop)
        self.originals = self.photos(3)
        self.bring_in()

    def verified(self):
        """After a finish, and an upload that Google confirmed."""
        if not finish.finishes(self.trip).exists():
            self.vote(["album"] * 3)
            finish.finish(self.trip, quiet)
        self.trip.refresh_from_db()
        self.trip.album_verified_at = datetime.now()
        self.trip.save()

    def test_only_rejected_imports_go_to_the_trash(self):
        self.vote(["album", "reject", None])
        finish.finish(self.trip, quiet)
        with mock.patch("media.helper.stream", fake_trash):
            self.assertEqual(space.trash_rejects(self.trip)["trashed"], 1)
        self.assertEqual(list(Media.objects.order_by("taken_at").values_list("state", flat=True)), ["active", "trashed", "active"])
        self.assertEqual(len(list(files.originals_dir(self.trip, "photo").iterdir())), 2)

    def raw_rejected_jpeg_kept(self, shared):
        """The same JPEG next to a RAW and exported somewhere else is two photos. Rejects the first and empties Rejects."""
        pair, alone = self.root / "pair", self.root / "alone"
        write_nef(pair / "IMG_1.NEF", 50)
        alone.mkdir()
        shutil.copy2(write_jpeg(pair / "IMG_1.JPG", 50), alone)
        self.bring_in(Source.FOLDER, pair)
        self.bring_in(Source.FOLDER, alone)
        raw, jpeg = Media.objects.order_by("id")[3:]
        if shared:
            Media.objects.filter(id=jpeg.id).update(path=raw.companions[0])
        Vote.objects.create(person=self.owner, media=raw, choice="reject")
        Vote.objects.create(person=self.owner, media=jpeg, choice="album")
        finish.finish(self.trip, quiet)
        with mock.patch("media.helper.stream", fake_trash):
            self.assertEqual(space.trash_rejects(self.trip)["trashed"], 1)
        jpeg.refresh_from_db()
        self.assertTrue(Path(jpeg.path).exists())
        self.assertEqual(files.hash_file(jpeg.path), jpeg.sha256)

    def test_a_jpeg_that_also_came_on_its_own_outlives_its_raw(self):
        self.raw_rejected_jpeg_kept(shared=False)

    def test_a_file_two_photos_share_stays_as_long_as_one_is_kept(self):
        """An earlier version of the importer let them."""
        self.raw_rejected_jpeg_kept(shared=True)

    def test_locked_until_the_album_is_confirmed(self):
        for step in (lambda: space.check(self.trip, quiet), lambda: space.erase(self.trip, [1], quiet), lambda: space.confirm(self.trip, [], space.sign(self.trip, [], 0), "yes")):
            with self.assertRaises(UserError):
                step()
        self.assertTrue(all(p.exists() for p in self.originals))

    def test_finishing_again_locks_it_again(self):
        self.verified()
        self.vote(["album"])
        finish.finish(self.trip, quiet)
        self.trip.refresh_from_db()
        self.assertIsNone(self.trip.album_verified_at)

    def test_three_confirmations_in_order(self):
        self.verified()
        found = space.check(self.trip, quiet)
        ids, t0 = found["ids"], found["token"]
        self.assertEqual(len(ids), 3)
        with self.assertRaises(UserError):
            space.confirm(self.trip, ids, t0, "Lisbon")
        _, t1 = space.confirm(self.trip, ids, t0, "yes")
        _, t2 = space.confirm(self.trip, ids, t1, "yes")
        for ids_, token, answer in ((ids, t2, "yes"), (ids, t2, "lisbon"), (ids[:2], t2, "Lisbon"), (ids, t2 + "x", "Lisbon")):
            with self.assertRaises(UserError):
                space.confirm(self.trip, ids_, token, answer)
        self.assertEqual(space.confirm(self.trip, ids, t2, "Lisbon")[0], 3)

    def test_expired_check(self):
        self.verified()
        with mock.patch("django.core.signing.time.time", return_value=0):
            token = space.sign(self.trip, [], 0)
        with self.assertRaisesMessage(UserError, "expired"):
            space.confirm(self.trip, [], token, "yes")

    def test_changed_or_missing_copies_are_never_erased(self):
        self.verified()
        a, b, c = Media.objects.order_by("taken_at")
        ids = space.check(self.trip, quiet)["ids"]
        Path(a.path).write_bytes(b"damaged on the Mac")
        Path(b.origin).write_bytes(b"new photo with the same name")
        result = space.erase(self.trip, ids, quiet)
        self.assertEqual((result["deleted"], len(result["problems"])), (1, 2))
        self.assertEqual([p.exists() for p in self.originals], [True, True, False])
        self.assertTrue(Path(c.path).exists())

    def test_file_outside_the_card_is_never_erased(self):
        self.verified()
        outside = self.root / "outside.NEF"
        m = Media.objects.first()
        outside.write_bytes(Path(m.path).read_bytes())
        Path(m.origin).unlink()
        Path(m.origin).symlink_to(outside)
        self.assertNotIn(m.id, space.check(self.trip, quiet)["ids"])

    def test_folder_imports_are_never_removable(self):
        Source.objects.update(kind=Source.FOLDER)
        self.assertFalse(space.removable(self.trip).exists())

    def test_camera_erase_checks_again_first(self):
        self.verified()
        Source.objects.update(kind=Source.CAMERA)
        items, deleted = list(Media.objects.all()), []

        def stream(command, device, temp, lines=()):
            for i, m in enumerate(items):
                p = Path(temp) / str(m.id)
                p.write_bytes(Path(m.path).read_bytes() if i else b"different")
                yield {"key": m.origin, "name": m.filename, "path": str(p)}

        def run(command, device, lines=()):
            lines = list(lines)
            deleted.extend(lines)
            return [{"deleted": [l.split("\t")[1] for l in lines], "problem": ""}]
        with mock.patch("media.helper.stream", stream), mock.patch("media.helper.run", run):
            self.assertEqual(space.erase(self.trip, [m.id for m in items], quiet)["deleted"], 2)
        self.assertEqual(deleted, [f"{m.size}\t{m.origin}" for m in items[1:]])

    def test_only_the_photo_that_is_on_the_camera_now_is_freed(self):
        """Two photos can have the same name and size there, one after the other. Or at once, on two cards: then neither is touched."""
        self.verified()
        Source.objects.update(kind=Source.CAMERA)
        Media.objects.update(origin="DCIM/DSC_1.NEF", size=5)
        items, deleted = list(Media.objects.all()), []

        def on_camera(*contents):
            def stream(command, device, temp, lines=()):
                for i, data in enumerate(contents):
                    p = Path(temp) / str(i)
                    p.write_bytes(data)
                    yield {"key": "DCIM/DSC_1.NEF", "name": "DSC_1.NEF", "path": str(p)}
            return mock.patch("media.helper.stream", stream)

        def run(command, device, lines=()):
            deleted.extend(lines)
            return [{"deleted": ["DCIM/DSC_1.NEF"], "problem": ""}]
        with mock.patch("media.helper.run", run):
            for here in ([b"new"], [Path(items[2].path).read_bytes(), b"new"], [Path(m.path).read_bytes() for m in items[1:]]):
                with on_camera(*here):
                    self.assertEqual(space.erase(self.trip, [m.id for m in items], quiet)["deleted"], 0)
            self.assertEqual(deleted, [])
            for m in items[:2]:
                with on_camera(Path(m.path).read_bytes()):
                    self.assertEqual(space.erase(self.trip, [m.id for m in items], quiet)["deleted"], 1)
                m.refresh_from_db()
                self.assertIsNotNone(m.source_deleted_at)
        self.assertEqual(deleted, ["5\tDCIM/DSC_1.NEF"] * 2)

    def test_through_the_api(self):
        self.sign_in()
        url = f"/api/trips/{self.trip.id}/cleanup"
        self.assertEqual(self.post(url, {"start": True}).status_code, 400)
        self.verified()
        self.assertIn("job", self.post(url, {"start": True}).json())
        Job.objects.all().delete()
        found = space.check(self.trip, quiet)
        token = found["token"]
        for answer in ("yes", "yes"):
            token = self.post(url, {"ids": found["ids"], "token": token, "answer": answer}).json()["token"]
            self.assertFalse(Job.objects.exists())
        self.assertEqual(self.post(url, {"ids": found["ids"], "token": token, "answer": "Lisbon"}).json()["step"], 3)
        self.assertEqual(Job.objects.get().kind, "erase")
        self.assertTrue(all(p.exists() for p in self.originals))

    def test_a_reject_you_changed_your_mind_about_is_never_trashed(self):
        self.vote(["album", "reject", "reject"])
        finish.finish(self.trip, quiet)
        rejects = Media.objects.filter(state=Media.REJECTED)
        self.assertEqual(space.usage(self.trip)["rejected_count"], 2)
        Vote.objects.filter(media__in=rejects).update(choice=Vote.ALBUM)
        self.assertEqual((space.usage(self.trip)["rejected_count"], space.usage(self.trip)["rejected_size"]), (0, 0))
        with mock.patch("media.helper.stream", fake_trash):
            self.assertEqual(space.trash_rejects(self.trip)["trashed"], 0)
        self.assertTrue(all(Path(m.path).exists() for m in rejects))
        self.assertEqual(rejects.count(), 2)


class LockTest(SorterTest):
    """The camera stays locked while Google misses something the owner wants, or something nobody sorted yet."""
    def setUp(self):
        super().setUp()
        for p in (mock.patch("media.google.send", FakeGoogle()), mock.patch("media.google.time.sleep")):
            p.start()
            self.addCleanup(p.stop)
        google.store("google-app.json", {"client_id": "id", "client_secret": "s"})
        google.store("google-login.json", {"refresh_token": "r"})
        self.originals = self.photos(3)
        self.bring_in()

    def finish_and_upload(self, *votes):
        self.vote(votes)
        self.trip.refresh_from_db()
        problems = finish.finish(self.trip, quiet)["problems"]
        self.assertEqual(google.upload(self.trip, quiet)["problems"], [])
        self.trip.refresh_from_db()
        self.assertTrue(self.trip.album_verified_at)
        return problems

    def ids(self):
        return list(self.trip.media.order_by("taken_at").values_list("id", flat=True))

    def assert_locked(self, words):
        """Everywhere it can be asked, and nothing leaves the card."""
        ids, there = self.ids(), {p for p in self.card.rglob("*") if p.is_file()}
        self.assertIn(words, space.usage(self.trip)["locked"])
        for step in (lambda: space.check(self.trip, quiet), lambda: space.confirm(self.trip, ids, space.sign(self.trip, ids, 2), self.trip.name), lambda: space.erase(self.trip, ids, quiet)):
            with self.assertRaisesMessage(UserError, words):
                step()
        self.sign_in()
        self.assertIn(words, self.post(f"/api/trips/{self.trip.id}/cleanup", {"start": True}).json()["error"])
        self.assertEqual({p for p in self.card.rglob("*") if p.is_file()}, there)

    def assert_freed(self, count):
        self.assertEqual(space.usage(self.trip)["locked"], "")
        found = space.check(self.trip, quiet)
        self.assertEqual(len(found["ids"]), count)
        self.assertEqual(space.erase(self.trip, found["ids"], quiet), {"deleted": count, "problems": []})

    def test_a_copy_that_failed_locks_it_until_it_arrives(self):
        real = finish.save_jpeg

        def fails(im, m, *a, **k):
            if getattr(m, "filename", "") == "DSC_0001.NEF":
                raise OSError(28, "No space left on device")
            real(im, m, *a, **k)
        with mock.patch("media.finish.save_jpeg", fails):
            self.assertEqual([p["file"] for p in self.finish_and_upload("album", "album", "album")], ["DSC_0001.NEF"])
        self.assert_locked("DSC_0001.NEF is chosen for the album but not in Google Photos yet")
        # Only finishing isn't enough.
        finish.finish(self.trip, quiet)
        with self.assertRaisesMessage(UserError, "Upload the album"):
            space.check(self.trip, quiet)
        self.finish_and_upload("album", "album", "album")
        self.assert_freed(3)

    def test_one_that_was_chosen_later_locks_it_and_lets_go_when_its_taken_back(self):
        self.finish_and_upload("album", "reject", None)
        self.assertEqual(space.usage(self.trip)["locked"], "")
        self.vote(["share", "album", "album"])
        self.assert_locked("DSC_0001.NEF and 1 more are chosen")
        self.vote(["share", "reject", "maybe"])
        self.assert_freed(3)

    def test_what_a_split_deck_decided_counts_too(self):
        self.finish_and_upload("album", "reject", None)
        choices.switch(self.trip, "split")
        choices.save(self.friend, {self.ids()[2]: choices.read_change({"choice": "album"})})
        self.assert_locked("DSC_0002.NEF is chosen")

    def test_what_is_already_in_google_photos_locks_nothing(self):
        write_jpeg(self.root / "takeout/a.jpg", 40, when=datetime(2026, 5, 2))
        self.bring_in(Source.TAKEOUT, self.root / "takeout")
        self.finish_and_upload("album", "album", "album", "album")
        self.assertFalse((files.photo_dir(self.trip) / "Album/a.jpg").exists())
        self.assertEqual(space.usage(self.trip)["locked"], "")
        # A share needs a copy of its own.
        self.vote([None, None, None, "share"])
        self.assert_locked("a.jpg is chosen")
        self.vote([None, None, None, "album"])
        self.assert_freed(3)

    def test_one_that_cant_be_opened_keeps_what_may_be_the_only_good_one(self):
        self.finish_and_upload("album", "album", None)
        Media.objects.filter(id=self.ids()[2]).update(error="It's damaged")
        self.vote([None, None, "album"])
        self.assert_locked("DSC_0002.NEF is chosen for the album but can't be opened")
        self.vote([None, None, "reject"])
        self.assert_freed(3)

    def test_photos_that_came_later_wait_for_the_next_upload(self):
        self.finish_and_upload("album", "album", "reject")
        later = write_nef(self.card / "DCIM/DSC_0009.NEF", 9, when=datetime(2026, 5, 3))
        self.bring_in()
        new = Media.objects.get(filename="DSC_0009.NEF")
        used = space.usage(self.trip)
        self.assertEqual((used["removable"], used["later"], used["locked"]), (4, 1, ""))
        found = space.check(self.trip, quiet)["ids"]
        self.assertEqual((len(found), new.id in found), (3, False))
        # Also when it's asked for by name.
        self.assertEqual(space.erase(self.trip, [*found, new.id], quiet)["deleted"], 3)
        self.assertEqual([p.exists() for p in (*self.originals, later)], [False, False, False, True])
        self.assert_locked("Everything left on the camera was added after the trip was finished")
        # Choosing it isn't enough, and neither is the upload that's there.
        self.vote([None, None, None, "album"])
        self.assert_locked("DSC_0009.NEF is chosen")
        self.finish_and_upload("album", "album", "reject", "album")
        self.assert_freed(1)

    def test_rejects_that_left_for_the_trash_before_a_later_finish_can_still_go(self):
        self.finish_and_upload("album", "album", "reject")
        with mock.patch("media.helper.stream", fake_trash):
            self.assertEqual(space.trash_rejects(self.trip)["trashed"], 1)
        self.finish_and_upload("album", "album")
        self.assert_freed(3)

    def test_the_macs_copy_has_to_be_a_file_of_its_own(self):
        """A link to the card, a hard link, and a folder that leads there all read the same as a copy."""
        self.finish_and_upload("album", "album", "album")
        a, b, c = Media.objects.order_by("taken_at")
        for m, link in ((a, os.symlink), (b, os.link)):
            Path(m.path).unlink()
            link(m.origin, m.path)
        elsewhere = self.root / "elsewhere"
        elsewhere.mkdir()
        Path(c.path).rename(elsewhere / "c.NEF")
        (Path(c.path).parent / "linked").symlink_to(elsewhere)
        Media.objects.filter(id=c.id).update(path=str(Path(c.path).parent / "linked/c.NEF"))
        self.assertEqual(space.check(self.trip, quiet)["ids"], [])
        self.assertEqual(space.erase(self.trip, self.ids(), quiet)["deleted"], 0)
        self.assertTrue(all(p.exists() for p in self.originals))

    def test_a_finish_that_didnt_note_what_was_there_frees_nothing(self):
        self.finish_and_upload("album", "album", "album")
        action = finish.finishes(self.trip).first()
        del action.details["used"]
        action.save()
        self.assert_locked("doesn't know which photos were there")

    def test_a_choice_made_while_files_are_compared_stops_it_just_before_deleting(self):
        self.finish_and_upload("album", "album", None)
        ids, real = space.check(self.trip, quiet)["ids"], space.matches

        def slowly(source, items, tick):
            good = real(source, items, tick) if source.kind == Source.CARD else items
            self.vote([None, None, "album"])
            return good
        for kind in (Source.CARD, Source.CAMERA):
            Source.objects.update(kind=kind)
            Vote.objects.filter(media=self.ids()[2]).delete()
            with self.subTest(kind=kind), mock.patch("media.space.matches", slowly), mock.patch("media.helper.run") as asked:
                result = space.erase(self.trip, ids, quiet)
                self.assertEqual(result["deleted"], 0)
                self.assertIn("DSC_0002.NEF is chosen", result["problems"][0]["problem"])
                asked.assert_not_called()
        self.assertTrue(all(p.exists() for p in self.originals))
        self.assertFalse(Media.objects.exclude(source_deleted_at=None).exists())
