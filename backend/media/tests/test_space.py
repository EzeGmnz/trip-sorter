import os
import shutil
from datetime import datetime
from pathlib import Path
from unittest import mock

from django.conf import settings

from media import camera, choices, files, finish, folders, google, importer, making, space, tell, trash, undo
from media.auth import UserError
from media.management.commands import worker
from media.models import Job, Media, Source, Trip, Vote

from .base import SorterTest, quiet, write_jpeg, write_nef
from .test_google import FakeGoogle


def fake_trash(command, *args, lines=()):
    assert command == "trash"
    for p in lines:
        Path(p).unlink()
        yield {"trashed": p}


class FakeCamera:
    """Answers `camera-check` and `camera-free` like the helper: the first only hands files over, the second waits after each and deletes that very one. Files are
    (name, size, contents), without contents for one that can't be read."""
    def __init__(self, files, unplugged_after=None, meanwhile=lambda key: None):
        self.files, self.after, self.meanwhile = list(files), unplugged_after, meanwhile

    def __enter__(self):
        self.mock = mock.patch.multiple("media.helper", talk=self.talk, stream=self.stream)
        self.mock.start()
        return self

    def __exit__(self, *args):
        self.mock.stop()

    def stream(self, command, device, folder, lines=()):
        assert command == "camera-check"
        wanted = set(lines)
        yield {"total": len(self.files), "icloud": False, "empty": not self.files}
        for n, (key, size, data) in enumerate(self.files):
            if f"{size}\t{key}" in wanted:
                p = Path(folder) / f"{n}-{Path(key).name}"
                if data is not None:
                    p.write_bytes(data)
                yield {"key": key, "name": Path(key).name, "size": size, **({"error": "It can't be read"} if data is None else {"path": str(p)})}
        yield {"finished": True}

    def talk(self, command, device, folder, lines=()):
        assert command == "camera-free"
        wanted, here = set(lines), list(self.files)
        for n, f in enumerate(here):
            key, size, data = f
            if n == self.after:
                raise UserError("The camera was disconnected")
            if f"{size}\t{key}" not in wanted:
                continue
            about, said = {"key": key, "size": size}, []
            if sum(other[:2] == f[:2] for other in here) > 1:
                yield {**about, "twice": True}, None
                continue
            p = Path(folder) / f"{n}-{Path(key).name}"
            p.write_bytes(data)
            self.meanwhile(key)
            yield {**about, "path": str(p)}, said.append
            if said == ["delete"]:
                self.files.remove(f)
                yield {**about, "deleted": True}, None


def erase(trip, ids, progress):
    """As if everything of these photos was confirmed."""
    return camera.erase(trip, {i: ["", ".jpg", ".xmp"] for i in ids}, progress)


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
        if not folders.finishes(self.trip).exists():
            self.vote(["album"] * 3)
            finish.finish(self.trip, quiet)
        self.trip.refresh_from_db()
        self.trip.album_verified_at = datetime.now()
        self.trip.save()

    def test_only_rejected_imports_go_to_the_trash(self):
        self.vote(["album", "reject", None])
        finish.finish(self.trip, quiet)
        with mock.patch("media.helper.stream", fake_trash):
            self.assertEqual(trash.trash_rejects(self.trip)["trashed"], 1)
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
            self.assertEqual(trash.trash_rejects(self.trip)["trashed"], 1)
        jpeg.refresh_from_db()
        self.assertTrue(Path(jpeg.path).exists())
        self.assertEqual(files.hash_file(jpeg.path), jpeg.sha256)

    def test_a_jpeg_that_also_came_on_its_own_outlives_its_raw(self):
        self.raw_rejected_jpeg_kept(shared=False)

    def test_a_file_two_photos_share_stays_as_long_as_one_is_kept(self):
        """An earlier version of the importer let them."""
        self.raw_rejected_jpeg_kept(shared=True)

    def test_folders_made_again_after_the_trash_was_interrupted(self):
        """The part that empties Rejects died and the rest of the app went on, so nothing was settled by starting again."""
        def dies(command, *args, lines=()):
            for p in lines:
                Path(p).unlink()
            raise KeyboardInterrupt
            yield
        for again in (lambda: finish.finish(self.trip, quiet), lambda: undo.undo_last(self.trip)):
            m = self.in_rejects(*("album" if x.state == Media.TRASHED or n == 0 else "reject" for n, x in enumerate(Media.objects.order_by("taken_at"))))[0]
            with mock.patch("media.helper.stream", dies), self.assertRaises(KeyboardInterrupt):
                trash.trash_rejects(self.trip)
            again()
            m.refresh_from_db()
            self.assertEqual(m.state, Media.TRASHED)
            self.assertTrue(all(Path(x.path).exists() for x in Media.objects.exclude(state=Media.TRASHED)))

    def in_rejects(self, *votes):
        self.vote(votes)
        finish.finish(self.trip, quiet)
        return list(Media.objects.filter(state=Media.REJECTED).order_by("taken_at"))

    def test_a_choice_that_comes_first_keeps_a_photo_out_of_the_trash(self):
        """It's looked at again for each photo, whatever was true when the list was made."""
        a, b = self.in_rejects("album", "reject", "reject")

        def chosen(command, *args, lines=()):
            choices.save(self.owner, {b.id: choices.read_change({"choice": "album"})})
            yield from fake_trash(command, *args, lines=lines)
        with mock.patch("media.helper.stream", chosen):
            result = trash.trash_rejects(self.trip)
        self.assertEqual((result["trashed"], [p["file"] for p in result["problems"]]), (1, [b.filename]))
        self.assertTrue(Path(b.path).exists())
        self.assertEqual(list(Media.objects.filter(state=Media.TRASHED)), [a])

    def test_a_choice_made_while_it_moves_puts_it_back(self):
        """The database makes votes wait for this, so here one comes from inside."""
        a, = self.in_rejects("album", "reject", "album")

        def chosen(command, *args, lines=()):
            choices.save(self.owner, {a.id: choices.read_change({"choice": "album"})})
            for p in lines:
                to = self.root / Path(p).name
                Path(p).rename(to)
                yield {"trashed": p, "to": str(to)}
        with mock.patch("media.helper.stream", chosen):
            self.assertEqual(trash.trash_rejects(self.trip)["trashed"], 0)
        a.refresh_from_db()
        self.assertEqual((a.state, files.hash_file(a.path)), (Media.REJECTED, a.sha256))

    def test_not_where_it_was_is_not_in_the_trash(self):
        """The app closes right before the helper hears of a photo, and the owner moves it, or its whole folder has another name."""
        a, b = self.in_rejects("album", "reject", "reject")
        with mock.patch("media.trash.sent_note", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            trash.trash_rejects(self.trip)
        Path(a.path).rename(self.root / "mine.NEF")
        self.assertEqual(trash.recover(self.trip), [])
        a.refresh_from_db()
        self.assertEqual(a.state, Media.REJECTED)
        (self.root / "mine.NEF").rename(a.path)
        rejects = Path(a.path).parent
        with mock.patch("media.helper.stream", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            trash.trash_rejects(self.trip)
        rejects.rename(rejects.with_name("Elsewhere"))
        self.assertEqual(trash.recover(self.trip), [])
        self.assertEqual(self.trip.media.filter(state=Media.TRASHED).count(), 0)
        rejects.with_name("Elsewhere").rename(rejects)
        self.assertEqual(trash.recover(self.trip), [])
        self.assertFalse(list((settings.DATA_DIR / "to-trash").iterdir()))
        with mock.patch("media.helper.stream", fake_trash):
            self.assertEqual(trash.trash_rejects(self.trip)["trashed"], 2)

    def test_another_file_with_the_name_of_a_reject_stays(self):
        write_nef(self.root / "more/PAIR.NEF", 80, when=datetime(2026, 5, 2))
        write_jpeg(self.root / "more/PAIR.JPG", 80, when=datetime(2026, 5, 2))
        self.bring_in(Source.FOLDER, self.root / "more")
        a, b, pair = self.in_rejects("album", "reject", "reject", "reject")
        Path(a.path).rename(self.root / "taken out.NEF")
        write_nef(Path(a.path), 81)
        Path(b.path).rename(self.root / "too.NEF")
        Path(b.path).symlink_to(self.root / "too.NEF")
        write_jpeg(Path(pair.companions[0]), 82)
        with mock.patch("media.helper.stream", side_effect=AssertionError):
            result = trash.trash_rejects(self.trip)
        self.assertEqual((result["trashed"], len(result["problems"])), (0, 3))
        self.assertFalse(Media.objects.filter(state=Media.TRASHED).exists())

    def test_a_pair_from_before_its_files_were_noted_has_to_be_finished_again(self):
        write_nef(self.root / "more/PAIR.NEF", 80, when=datetime(2026, 5, 2))
        write_jpeg(self.root / "more/PAIR.JPG", 80, when=datetime(2026, 5, 2))
        self.bring_in(Source.FOLDER, self.root / "more")
        self.in_rejects("album", "album", "album", "reject")
        action = folders.finishes(self.trip).first()
        del action.details["moves"][0]["sums"]
        action.save()
        with mock.patch("media.helper.stream", fake_trash):
            self.assertIn("Finish again", trash.trash_rejects(self.trip)["problems"][0]["problem"])
            finish.finish(self.trip, quiet)
            self.assertEqual(trash.trash_rejects(self.trip), {"trashed": 1, "problems": []})

    def test_closing_the_app_while_a_photo_goes_to_the_trash(self):
        a, b = self.in_rejects("album", "reject", "reject")

        def dies(command, *args, lines=()):
            for p in lines:
                Path(p).unlink()
            raise KeyboardInterrupt
            yield
        for m, then in ((a, "reject"), (b, "album")):
            with mock.patch("media.helper.stream", dies), self.assertRaises(KeyboardInterrupt):
                trash.trash_rejects(self.trip)
            m.refresh_from_db()
            self.assertEqual((m.state, Path(m.path).exists()), (Media.REJECTED, False))
            Vote.objects.filter(media=m).update(choice=then)
            problems = trash.recover(self.trip)
            m.refresh_from_db()
            # One that was chosen since is still in the trip, and the owner hears where it is.
            self.assertEqual((m.state, len(problems)), (Media.TRASHED, 0) if then == "reject" else (Media.REJECTED, 1))
        Path(b.path).write_bytes(Path(b.origin).read_bytes())
        # It's said until the owner has seen it, and not twice.
        self.assertEqual(trash.recover(self.trip), problems)
        tell.seen(self.trip, [p["id"] for p in problems])
        self.assertEqual(trash.recover(self.trip), [])

    def test_locked_until_the_album_is_confirmed(self):
        for step in (lambda: camera.check(self.trip, quiet), lambda: erase(self.trip, [1], quiet), lambda: camera.confirm(self.trip, [], camera.sign(self.trip, {}, 0), "yes")):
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
        found = camera.check(self.trip, quiet)
        ids, t0 = found["ids"], found["token"]
        self.assertEqual(len(ids), 3)
        with self.assertRaises(UserError):
            camera.confirm(self.trip, ids, t0, "Lisbon")
        _, t1 = camera.confirm(self.trip, ids, t0, "yes")
        _, t2 = camera.confirm(self.trip, ids, t1, "yes")
        for ids_, token, answer in ((ids, t2, "yes"), (ids, t2, "lisbon"), (ids[:2], t2, "Lisbon"), (ids, t2 + "x", "Lisbon")):
            with self.assertRaises(UserError):
                camera.confirm(self.trip, ids_, token, answer)
        self.assertEqual(camera.confirm(self.trip, ids, t2, "Lisbon")[0], 3)

    def test_expired_check(self):
        self.verified()
        with mock.patch("django.core.signing.time.time", return_value=0):
            token = camera.sign(self.trip, {}, 0)
        with self.assertRaisesMessage(UserError, "expired"):
            camera.confirm(self.trip, [], token, "yes")

    def test_changed_or_missing_copies_are_never_erased(self):
        self.verified()
        a, b, c = Media.objects.order_by("taken_at")
        ids = camera.check(self.trip, quiet)["ids"]
        Path(a.path).write_bytes(b"damaged on the Mac")
        Path(b.origin).write_bytes(b"new photo with the same name")
        result = erase(self.trip, ids, quiet)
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
        self.assertNotIn(m.id, camera.check(self.trip, quiet)["ids"])

    def test_folder_imports_are_never_removable(self):
        Source.objects.update(kind=Source.FOLDER)
        self.assertFalse(camera.removable(self.trip).exists())

    def test_camera_erase_checks_again_first(self):
        self.verified()
        Source.objects.update(kind=Source.CAMERA)
        items = list(Media.objects.all())
        usb_camera = FakeCamera([(m.origin, m.size, Path(m.path).read_bytes() if i else b"different") for i, m in enumerate(items)])
        with usb_camera:
            result = erase(self.trip, [m.id for m in items], quiet)
        self.assertEqual((result["deleted"], [p["file"] for p in result["problems"]]), (2, [items[0].filename]))
        self.assertEqual([key for key, *_ in usb_camera.files], [items[0].origin])

    def test_the_check_only_offers_what_is_the_same_on_a_usb_camera(self):
        """The owner confirms this list three times, so nothing may be on it that isn't safely on the Mac."""
        self.verified()
        Source.objects.update(kind=Source.CAMERA)
        items = list(Media.objects.all())
        there = [(m.origin, m.size, Path(m.path).read_bytes()) for m in items]
        changed, unread, twice = (there[0][0], there[0][1], b"new"), (*there[0][:2], None), (*there[0][:2], b"another card")
        for name, here, ids in (("all the same", there, [m.id for m in items]), ("a new photo with that name", [changed, *there[1:]], [m.id for m in items[1:]]), ("can't be read", [unread, *there[1:]], [m.id for m in items[1:]]),
                                ("two with one name", [*there, twice], [m.id for m in items[1:]]), ("not there anymore", there[1:], [m.id for m in items[1:]])):
            with self.subTest(name), FakeCamera(here) as usb_camera:
                found = camera.check(self.trip, quiet)
                self.assertEqual((found["ids"], found["count"], found["skipped"]), (ids, len(ids), 3 - len(ids)))
                self.assertEqual(usb_camera.files, here)
        # The Mac's copy is what makes it safe.
        Path(items[1].path).write_bytes(b"damaged")
        with FakeCamera(there):
            self.assertNotIn(items[1].id, camera.check(self.trip, quiet)["ids"])

    def test_only_the_photo_that_is_on_the_camera_now_is_freed(self):
        """Two photos can have the same name and size there, one after the other. Or at once, on two cards: then neither is touched."""
        self.verified()
        Source.objects.update(kind=Source.CAMERA)
        Media.objects.update(origin="DCIM/DSC_1.NEF", size=5)
        items = list(Media.objects.all())
        for here in ([b"new"], [Path(items[2].path).read_bytes(), b"new"], [Path(m.path).read_bytes() for m in items[1:]]):
            with FakeCamera([("DCIM/DSC_1.NEF", 5, data) for data in here]) as usb_camera:
                self.assertEqual(erase(self.trip, [m.id for m in items], quiet)["deleted"], 0)
            self.assertEqual(len(usb_camera.files), len(here))
        for m in items[:2]:
            with FakeCamera([("DCIM/DSC_1.NEF", 5, Path(m.path).read_bytes())]) as usb_camera:
                self.assertEqual(erase(self.trip, [m.id for m in items], quiet)["deleted"], 1)
            self.assertEqual(usb_camera.files, [])
            m.refresh_from_db()
            self.assertIsNotNone(m.source_deleted_at)

    def test_what_a_camera_freed_before_it_was_unplugged_counts(self):
        self.verified()
        Source.objects.update(kind=Source.CAMERA)
        items = list(Media.objects.all())
        with FakeCamera([(m.origin, m.size, Path(m.path).read_bytes()) for m in items], unplugged_after=1):
            result = erase(self.trip, [m.id for m in items], quiet)
        self.assertEqual((result["deleted"], result["problems"]), (1, [{"file": "Test", "problem": "The camera was disconnected"}]))
        self.assertEqual(Media.objects.exclude(source_deleted_at=None).count(), 1)

    def test_through_the_api(self):
        self.sign_in()
        url = f"/api/trips/{self.trip.id}/cleanup"
        self.assertEqual(self.post(url, {"start": True}).status_code, 400)
        self.verified()
        self.assertIn("job", self.post(url, {"start": True}).json())
        Job.objects.all().delete()
        found = camera.check(self.trip, quiet)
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
            self.assertEqual(trash.trash_rejects(self.trip)["trashed"], 0)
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

    def test_a_kept_copy_of_a_no_never_goes_to_google(self):
        self.finish_and_upload("album", "album", "album")
        m = self.trip.media.order_by("taken_at").first()
        name = google.album_files(self.trip)[0].keys() - {f"{p.stem}.jpg" for p in self.originals[1:]}
        self.assertEqual(len(name), 1)
        Path(m.path).unlink()
        self.trip.uploads.all().delete()
        self.finish_and_upload("reject", "album", "album")
        self.assertEqual(self.trip.uploads.filter(name__in=name).count(), 0)
        self.assertEqual({p.name for p in (files.photo_dir(self.trip) / "Kept copies").iterdir()}, name)

    def ids(self):
        return list(self.trip.media.order_by("taken_at").values_list("id", flat=True))

    def assert_locked(self, words):
        """Everywhere it can be asked, and nothing leaves the card."""
        ids, there = self.ids(), {p for p in self.card.rglob("*") if p.is_file()}
        self.assertIn(words, space.usage(self.trip)["locked"])
        for step in (lambda: camera.check(self.trip, quiet), lambda: camera.confirm(self.trip, ids, camera.sign(self.trip, dict.fromkeys(ids, [""]), 2), self.trip.name), lambda: erase(self.trip, ids, quiet)):
            with self.assertRaisesMessage(UserError, words):
                step()
        self.sign_in()
        self.assertIn(words, self.post(f"/api/trips/{self.trip.id}/cleanup", {"start": True}).json()["error"])
        self.assertEqual({p for p in self.card.rglob("*") if p.is_file()}, there)

    def assert_freed(self, count):
        self.assertEqual(space.usage(self.trip)["locked"], "")
        found = camera.check(self.trip, quiet)
        self.assertEqual(found["count"], count)
        self.assertEqual(camera.erase(self.trip, found["files"], quiet), {"deleted": count, "problems": []})

    def test_a_copy_that_failed_locks_it_until_it_arrives(self):
        real = making.save_jpeg

        def fails(im, m, *a, **k):
            if getattr(m, "filename", "") == "DSC_0001.NEF":
                raise OSError(28, "No space left on device")
            real(im, m, *a, **k)
        with mock.patch("media.making.save_jpeg", fails):
            self.assertEqual([p["file"] for p in self.finish_and_upload("album", "album", "album")], ["DSC_0001.NEF"])
        self.assert_locked("DSC_0001.NEF is chosen for the album but not in Google Photos yet")
        # Only finishing isn't enough.
        finish.finish(self.trip, quiet)
        with self.assertRaisesMessage(UserError, "Upload the album"):
            camera.check(self.trip, quiet)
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
        found = camera.check(self.trip, quiet)["ids"]
        self.assertEqual((len(found), new.id in found), (3, False))
        # Also when it's asked for by name.
        self.assertEqual(erase(self.trip, [*found, new.id], quiet)["deleted"], 3)
        self.assertEqual([p.exists() for p in (*self.originals, later)], [False, False, False, True])
        self.assert_locked("Everything left on the camera was added after the trip was finished")
        # Choosing it isn't enough, and neither is the upload that's there.
        self.vote([None, None, None, "album"])
        self.assert_locked("DSC_0009.NEF is chosen")
        self.finish_and_upload("album", "album", "reject", "album")
        self.assert_freed(1)

    def test_rejects_in_the_trash_stay_on_the_camera(self):
        """The Mac's copy can be gone at any moment. Freeing the camera first avoids it."""
        self.finish_and_upload("album", "album", "reject")
        self.assertEqual(space.usage(self.trip)["rejects_there"], 1)
        with mock.patch("media.helper.stream", fake_trash):
            self.assertEqual(trash.trash_rejects(self.trip)["trashed"], 1)
        for _ in range(2):
            used = space.usage(self.trip)
            self.assertEqual((used["only_there"], used["removable"], used["rejects_there"], used["locked"], used["later"]), (1, 2, 0, "", 0))
            self.assertNotIn(self.ids()[2], camera.check(self.trip, quiet)["ids"])
            self.finish_and_upload("album", "album")
        self.assertEqual(erase(self.trip, self.ids(), quiet), {"deleted": 2, "problems": []})
        self.assertEqual([p.exists() for p in self.originals], [False, False, True])
        self.assertEqual(space.usage(self.trip)["locked"], "")

    def test_rejects_that_are_still_in_rejects_can_be_freed(self):
        self.finish_and_upload("album", "album", "reject")
        self.assert_freed(3)
        with mock.patch("media.helper.stream", fake_trash):
            self.assertEqual(trash.trash_rejects(self.trip)["trashed"], 1)

    # What belongs to a RAW

    def pair(self, name="PAIR", seed=60, **when):
        """A RAW with a JPEG and a sidecar on the card."""
        when = when or {"when": datetime(2026, 5, 2)}
        raw = write_nef(self.card / f"DCIM/{name}.NEF", seed, **when)
        jpeg = write_jpeg(self.card / f"DCIM/{name}.JPG", seed, **when)
        (raw.with_suffix(".xmp")).write_text("<x/>")
        return raw, jpeg, raw.with_suffix(".xmp")

    def confirmed(self):
        """Everything the owner does, from the check to the last answer. Returns what the task was given."""
        self.sign_in()
        url, found = f"/api/trips/{self.trip.id}/cleanup", camera.check(self.trip, quiet)
        token = found["token"]
        for answer in ("yes", "yes", self.trip.name):
            token = self.post(url, {"ids": found["ids"], "token": token, "answer": answer}).json().get("token")
        return found, Job.objects.latest("id").params["files"]

    def test_the_jpeg_and_the_sidecar_of_a_raw_go_with_it(self):
        """Picks and rejects alike, so the card is empty after."""
        self.pair(), self.pair("OTHER", 61, when=datetime(2026, 5, 3))
        self.bring_in()
        self.finish_and_upload("album", "reject", "album", "album", "reject")
        found, which = self.confirmed()
        on_card = [p for p in self.card.rglob("*") if p.is_file()]
        self.assertEqual((len(found["ids"]), found["count"], found["bytes"]), (5, 9, sum(p.stat().st_size for p in on_card)))
        self.assertEqual(camera.erase(self.trip, which, quiet), {"deleted": 9, "problems": []})
        self.assertEqual([p for p in self.card.rglob("*") if p.is_file()], [])
        self.assertFalse(camera.removable(self.trip).exists())
        for m in Media.objects.all():
            self.assertTrue(all(files.own(p) for p in (m.path, *m.companions)))

    def test_what_wasnt_noted_is_only_taken_when_its_the_very_same_file(self):
        """Photos from before, when it wasn't written down where a JPEG came from."""
        raw, jpeg, note = self.pair()
        self.bring_in()
        Media.objects.update(beside={})
        self.finish_and_upload(*["album"] * 4)
        data = jpeg.read_bytes()
        jpeg.write_bytes(data + b"edited")
        found = camera.check(self.trip, quiet)
        self.assertEqual((len(found["ids"]), found["skipped"], [p["file"] for p in found["problems"]]), (3, 1, ["PAIR.NEF"]))
        self.assertIn("PAIR.JPG next to it isn't the same", found["problems"][0]["problem"])
        jpeg.write_bytes(data)
        self.assert_freed(6)
        self.assertFalse(raw.exists() or jpeg.exists() or note.exists())

    def test_when_two_could_be_it_all_stay(self):
        raw, jpeg, note = self.pair()
        self.bring_in()
        Media.objects.update(beside={})
        shutil.copy2(note, raw.with_name("PAIR.NEF.xmp"))
        self.finish_and_upload(*["album"] * 4)
        self.assertIn("more than one .xmp", camera.check(self.trip, quiet)["problems"][0]["problem"])
        self.assertEqual(erase(self.trip, [self.ids()[3]], quiet)["deleted"], 0)
        self.assertTrue(all(p.exists() for p in (raw, jpeg, note, raw.with_name("PAIR.NEF.xmp"))))

    def test_a_pair_goes_whole_or_not_at_all(self):
        """A JPEG that was changed on the card, or whose copy is gone from the Mac, keeps the RAW there too."""
        raw, jpeg, note = self.pair()
        self.bring_in()
        self.finish_and_upload(*["album"] * 4)
        m, data = Media.objects.get(filename="PAIR.NEF"), jpeg.read_bytes()
        copy = Path(next(c for c in m.companions if c.endswith(".JPG")))
        which = {m.id: ["", ".jpg", ".xmp"]}

        def changed():
            jpeg.write_bytes(data[:-1] + b"x")

        def gone_from_the_mac():
            copy.rename(self.root / "away.JPG")

        def a_link_on_the_mac():
            copy.symlink_to(jpeg)
        for change in (changed, gone_from_the_mac, a_link_on_the_mac):
            with self.subTest(change=change.__name__):
                change()
                self.assertNotIn(m.id, camera.check(self.trip, quiet)["ids"])
                result = camera.erase(self.trip, which, quiet)
                self.assertEqual((result["deleted"], len(result["problems"])), (0, 1))
                self.assertTrue(raw.exists() and jpeg.exists() and note.exists())
                jpeg.write_bytes(data)
                if copy.is_symlink():
                    copy.unlink()
        (self.root / "away.JPG").rename(copy)
        self.assert_freed(6)

    def test_one_that_was_half_done_is_finished_later(self):
        raw, jpeg, note = self.pair()
        self.bring_in()
        self.finish_and_upload(*["album"] * 4)
        real, m = camera.remove_from_card, Media.objects.get(filename="PAIR.NEF")
        for name, left in ((".JPG", [True, True]), (".NEF", [True, False])):
            def fails(f, *card, name=name):
                if f.name.endswith(name):
                    raise OSError(5, "Input/output error")
                return real(f, *card)
            with mock.patch("media.camera.remove_from_card", fails):
                result = camera.erase(self.trip, {m.id: ["", ".jpg", ".xmp"]}, quiet)
            self.assertIn("Input/output error", result["problems"][0]["problem"])
            self.assertEqual(([raw.exists(), jpeg.exists()], note.exists()), (left, False))
            m.refresh_from_db()
            self.assertIsNone(m.source_deleted_at)
        self.assert_freed(4)
        m.refresh_from_db()
        self.assertIsNotNone(m.source_deleted_at)

    def test_a_file_that_wasnt_confirmed_stays(self):
        raw, jpeg, _ = self.pair()
        self.bring_in()
        self.finish_and_upload(*["album"] * 4)
        result = camera.erase(self.trip, {self.ids()[3]: ["", ".xmp"]}, quiet)
        self.assertEqual((result["deleted"], raw.exists(), jpeg.exists()), (0, True, True))

    def test_a_jpeg_that_was_left_by_an_earlier_version_can_go(self):
        raw, jpeg, note = self.pair()
        self.bring_in()
        Media.objects.update(beside={}, source_deleted_at=datetime.now())
        for p in (*self.originals, raw):
            p.unlink()
        self.finish_and_upload(*["album"] * 4)
        used = space.usage(self.trip)
        self.assertEqual((used["removable"], used["leftovers"], used["later"], used["locked"]), (0, 1, 0, ""))
        self.assert_freed(2)
        self.assertFalse(jpeg.exists() or note.exists())
        self.assertEqual(space.usage(self.trip)["leftovers"], 0)

    def test_looking_for_what_was_left_settles_it_when_nothing_was(self):
        raw, jpeg, note = self.pair()
        self.bring_in()
        Media.objects.update(beside={}, source_deleted_at=datetime.now())
        self.finish_and_upload(*["album"] * 4)
        for p in (raw, jpeg, note):
            p.unlink()
        found = camera.check(self.trip, quiet)
        self.assertEqual((found["ids"], found["skipped"], space.usage(self.trip)["leftovers"]), ([], 0, 0))

    def two_cards(self):
        """The RAW and its sidecar on one card, its JPEG on another."""
        raw, jpeg, note = self.pair()
        second = self.root / "CARD2/DCIM"
        second.mkdir(parents=True)
        jpeg = jpeg.rename(second / jpeg.name)
        self.bring_in()
        shutil.copy2(raw, second)
        self.bring_in("card", second.parent)
        self.finish_and_upload(*["album"] * 4)
        return raw, jpeg, note, {Media.objects.get(filename="PAIR.NEF").id: ["", ".jpg", ".xmp"]}

    def test_what_isnt_right_on_one_card_keeps_all_of_it_on_the_others(self):
        raw, jpeg, note, which = self.two_cards()
        card, data = jpeg.parent.parent, jpeg.read_bytes()

        def changed():
            jpeg.write_bytes(data[:-1] + b"x")
            return lambda: jpeg.write_bytes(data)

        def not_connected():
            card.rename(self.root / "in a drawer")
            return lambda: (self.root / "in a drawer").rename(card)

        def fails_at_the_end():
            real = camera.remove_from_card
            p = mock.patch("media.camera.remove_from_card", lambda f, *more: "Input/output error" if f.ending == ".jpg" else real(f, *more))
            p.start()
            return p.stop
        for case in (changed, not_connected):
            with self.subTest(case=case.__name__):
                back = case()
                self.assertFalse(which.keys() & set(camera.check(self.trip, quiet)["ids"]))
                result = camera.erase(self.trip, which, quiet)
                self.assertEqual((result["deleted"], len(result["problems"]), raw.exists(), note.exists()), (0, 1, True, True))
                self.assertIsNone(Media.objects.get(filename="PAIR.NEF").source_deleted_at)
                back()
        # Only then something of it can be gone, but never the RAW before its JPEG.
        back = fails_at_the_end()
        camera.erase(self.trip, which, quiet)
        self.assertEqual((raw.exists(), jpeg.exists()), (True, True))
        back()
        camera.erase(self.trip, camera.check(self.trip, quiet)["files"], quiet)
        self.assertEqual((raw.exists(), jpeg.exists(), note.exists()), (False, False, False))
        self.assertIsNotNone(Media.objects.get(filename="PAIR.NEF").source_deleted_at)

    def test_a_file_that_gets_the_name_after_the_last_look_stays(self):
        self.finish_and_upload("album", "album", "album")
        which, a, real = camera.check(self.trip, quiet)["files"], self.originals[0], files.give_name
        new = write_nef(self.root / "new.NEF", 72).read_bytes()

        def swapped(temp, path):
            if Path(temp) == a and not (self.root / "old.NEF").exists():
                a.rename(self.root / "old.NEF")
                a.write_bytes(new)
            return real(temp, path)
        with mock.patch("media.files.give_name", swapped):
            result = camera.erase(self.trip, which, quiet)
        self.assertEqual((result["deleted"], [p["file"] for p in result["problems"]]), (2, [a.name]))
        self.assertEqual([(p.name, p.read_bytes() == new) for p in a.parent.iterdir()], [(a.name, True)])

    def test_nothing_stays_hidden_on_a_card_without_a_word(self):
        """The app closes, or the card is pulled out, between hiding a file and deleting it."""
        self.finish_and_upload("album", "album", "album")
        which, a = camera.check(self.trip, quiet)["files"], self.originals[0]
        away = self.root / "pulled out"

        def closes(*args, **more):
            raise KeyboardInterrupt

        def pulled(*args, **more):
            self.card.rename(away)
            raise OSError(6, "Device not configured")
        for then in (closes, pulled):
            with self.subTest(then=then.__name__):
                with mock.patch("media.space.os.remove", then):
                    if then is closes:
                        with self.assertRaises(KeyboardInterrupt):
                            camera.erase(self.trip, which, quiet)
                    else:
                        self.assertIn("Connect the card and check it again", camera.erase(self.trip, which, quiet)["problems"][0]["problem"])
                        camera.recover_card(self.trip)
                        self.assertEqual(tell.unseen(self.trip), [])
                self.assertEqual(space.usage(self.trip)["card_hidden"], [a.name])
                if away.exists():
                    away.rename(self.card)
                found = camera.check(self.trip, quiet)
                told, = tell.unseen(self.trip)
                self.assertIn("It has its name on the card back", told["problem"])
                self.assertEqual((told["file"], len(found["ids"]), a.exists(), space.usage(self.trip)["card_hidden"]), (a.name, 3, True, []))
                tell.seen(self.trip, [told["id"]])
        self.assert_freed(3)
        self.assertEqual([p for p in self.card.rglob("*") if p.is_file()], [])

    def test_a_card_that_was_formatted_is_let_go(self):
        """The app can't see that itself, so the owner says it. A card that's there after all gets its file back."""
        self.finish_and_upload("album", "album", "album")
        which, a, away = camera.check(self.trip, quiet)["files"], self.originals[0], self.root / "pulled out"
        self.sign_in()

        def pulled(*args, **more):
            self.card.rename(away)
            raise OSError(6, "Device not configured")

        def say():
            return self.post(f"/api/trips/{self.trip.id}/cleanup", {"formatted": True}).status_code
        with mock.patch("media.space.os.remove", pulled):
            camera.erase(self.trip, which, quiet)
        self.assertEqual(space.usage(self.trip)["card_hidden"], [a.name])
        with files.exclusive():
            self.assertEqual((say(), space.usage(self.trip)["card_hidden"]), (400, [a.name]))
        self.assertEqual((say(), space.usage(self.trip)["card_hidden"]), (200, []))
        # Nothing on that card was touched, and nothing counts as freed because of it.
        self.assertEqual(len([p for p in away.rglob("*") if p.is_file()]), 3)
        self.assertFalse(self.trip.media.exclude(source_deleted_at=None).exists())
        away.rename(self.card)
        next(self.card.rglob(".deleting-*")).rename(a)
        with mock.patch("media.space.os.remove", pulled):
            camera.erase(self.trip, camera.check(self.trip, quiet)["files"], quiet)
        away.rename(self.card)
        # It's there, but locked, so it still has the hidden name.
        with mock.patch("media.files.give_free_name", side_effect=OSError(30, "Read-only file system")):
            self.assertEqual((say(), space.usage(self.trip)["card_hidden"]), (200, [a.name]))
        self.assertEqual((say(), a.exists(), space.usage(self.trip)["card_hidden"]), (200, True, []))

    def test_a_card_that_was_not_formatted_after_all(self):
        """The owner said so by mistake, and it comes back later. Its hidden file gets its name back, also when it's locked at first."""
        self.finish_and_upload("album", "album", "album")
        which, a, away = camera.check(self.trip, quiet)["files"], self.originals[0], self.root / "drawer"
        self.sign_in()

        def pulled(*args, **more):
            self.card.rename(away)
            raise OSError(6, "Device not configured")
        with mock.patch("media.space.os.remove", pulled):
            camera.erase(self.trip, which, quiet)
        self.post(f"/api/trips/{self.trip.id}/cleanup", {"formatted": True})
        # Another card, or none, doesn't bring it up again.
        worker.recover()
        self.assertEqual((space.usage(self.trip)["card_hidden"], tell.unseen(self.trip)), ([], []))
        away.rename(self.card)
        with mock.patch("media.files.give_free_name", side_effect=OSError(30, "Read-only file system")):
            worker.recover()
        self.assertEqual((space.usage(self.trip)["card_hidden"], a.exists()), ([a.name], False))
        found = camera.check(self.trip, quiet)
        told, = tell.unseen(self.trip)
        self.assertIn("It has its name on the card back", told["problem"])
        self.assertEqual((len(found["ids"]), a.exists(), space.usage(self.trip)["card_hidden"]), (3, True, []))
        self.assertEqual(camera.erase(self.trip, found["files"], quiet)["deleted"], 3)
        self.assertEqual([p for p in self.card.rglob("*") if p.is_file()], [])

    def test_a_pair_on_two_cards_of_one_name(self):
        """The camera saved the RAW on one card and its JPEG on the other. Which card is in doesn't say which one the missing file is on."""
        raw, jpeg, note = self.pair()
        note.unlink()
        self.bring_in()
        other = self.root / "OTHER" / "DCIM"
        other.mkdir(parents=True)
        jpeg.rename(other / jpeg.name)
        self.finish_and_upload(*["album"] * 4)
        for missing in (jpeg.name, raw.name):
            with self.subTest(missing=missing):
                there = {p for p in self.root.rglob("PAIR.*") if "ws" not in p.parts}
                found = camera.check(self.trip, quiet)
                self.assertEqual(found["count"], 3)
                self.assertIn({"file": raw.name, "problem": f"{missing} isn't on this card. It may be on another card, so all of it stays"}, [{k: p[k] for k in ("file", "problem")} for p in found["problems"]])
                self.assertEqual({p for p in self.root.rglob("PAIR.*") if "ws" not in p.parts}, there)
                if missing == jpeg.name:
                    self.card.rename(self.root / "FIRST")
                    (self.root / "OTHER").rename(self.card)
                    for p in self.originals:
                        shutil.copy2(self.root / "FIRST/DCIM" / p.name, self.card / "DCIM")

    def test_a_hidden_name_is_only_forgotten_once_the_file_was_seen(self):
        """The card is pulled out while a file has its hidden name, and another card of the same camera is in when the app starts."""
        self.finish_and_upload("album", "album", "album")
        which, a, first = camera.check(self.trip, quiet)["files"], self.originals[0], self.root / "first"
        real = files.give_name

        def pulled(temp, path):
            real(temp, path)
            if Path(path).name.startswith(".deleting-"):
                raise KeyboardInterrupt
        for disk, other, closed in (("", b"", False), ("A", b"", False), ("A", b"another photo", False), ("", b"another photo", False)):
            with self.subTest(disk=disk, other=other), mock.patch("media.camera.disk_of", lambda folder: disk):
                with mock.patch("media.files.give_name", pulled), self.assertRaises(KeyboardInterrupt):
                    camera.erase(self.trip, which, quiet)
                self.card.rename(first)
                a.parent.mkdir(parents=True)
                if other:
                    a.write_bytes(other)
                with mock.patch("media.camera.disk_of", lambda folder: disk and "B"):
                    camera.recover_card(self.trip)
                self.assertEqual((space.usage(self.trip)["card_hidden"], tell.unseen(self.trip)), ([a.name], []))
                shutil.rmtree(self.card)
                first.rename(self.card)
                camera.recover_card(self.trip)
                told, = tell.unseen(self.trip)
                tell.seen(self.trip, [told["id"]])
                self.assertEqual((a.exists(), space.usage(self.trip)["card_hidden"]), (True, []))
        # Deleted right before the app closed: on that very card, it's really gone.
        with mock.patch("media.camera.disk_of", lambda folder: "A"):
            with mock.patch("media.camera.settle_card", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
                camera.erase(self.trip, which, quiet)
            camera.recover_card(self.trip)
        self.assertIn("isn't on the card anymore", tell.unseen(self.trip)[0]["problem"])
        self.assertEqual((a.exists(), space.usage(self.trip)["card_hidden"]), (False, []))

    def test_the_macs_copy_changes_while_the_cards_is_read(self):
        """Each has been compared by then, so only one more look tells."""
        self.finish_and_upload("album", "album", "album")
        which, m, real = camera.check(self.trip, quiet)["files"], Media.objects.order_by("taken_at").first(), files.give_name

        def gone(temp, path):
            real(temp, path)
            if Path(temp).name == m.filename and Path(m.path).exists():
                Path(m.path).unlink()
        with mock.patch("media.files.give_name", gone):
            result = camera.erase(self.trip, which, quiet)
        self.assertEqual((result["deleted"], [p["file"] for p in result["problems"]], self.originals[0].exists()), (2, [m.filename], True))

    def test_a_jpeg_from_another_card_goes_from_that_one(self):
        raw, jpeg, _ = self.pair()
        second = self.root / "CARD2/DCIM"
        second.mkdir(parents=True)
        jpeg.rename(second / jpeg.name)
        self.bring_in()
        shutil.copy2(raw, second)
        self.bring_in("card", self.root / "CARD2")
        self.finish_and_upload(*["album"] * 4)
        self.assert_freed(6)
        self.assertEqual([p.name for p in second.iterdir()], ["PAIR.NEF"])

    def test_a_jpeg_that_came_from_a_folder_is_no_reason_to_keep_the_raw_on_the_card(self):
        """Nothing in a folder is ever freed. Only what's on the card counts, and once that's gone the photo is done."""
        raw, jpeg, note = self.pair()
        folder = self.root / "folder"
        folder.mkdir()
        jpeg.rename(folder / jpeg.name)
        note.unlink()
        self.bring_in()
        shutil.copy2(raw, folder)
        self.bring_in(Source.FOLDER, folder)
        self.finish_and_upload(*["album"] * 4)
        self.assertEqual(self.trip.media.get(filename="PAIR.NEF").beside[".jpg"]["source"], self.trip.sources.get(kind=Source.FOLDER).id)
        self.assert_freed(4)
        self.assertEqual({p.name for p in folder.iterdir()}, {"PAIR.NEF", "PAIR.JPG"})
        self.assertFalse(camera.removable(self.trip).exists())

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
        self.assertEqual(camera.check(self.trip, quiet)["ids"], [])
        self.assertEqual(erase(self.trip, self.ids(), quiet)["deleted"], 0)
        self.assertTrue(all(p.exists() for p in self.originals))

    def test_a_finish_that_didnt_note_what_was_there_frees_nothing(self):
        self.finish_and_upload("album", "album", "album")
        action = folders.finishes(self.trip).first()
        del action.details["used"]
        action.save()
        self.assert_locked("doesn't know which photos were there")

    def test_a_choice_made_while_files_are_compared_stops_it_before_the_next_one(self):
        def choose(*_):
            choices.save(self.owner, {self.ids()[2]: choices.read_change({"choice": "album"})})
        self.finish_and_upload("album", "album", None)
        ids, real = camera.check(self.trip, quiet)["ids"], camera.on_card

        def slowly(*args):
            good = real(*args)
            choose()
            return good
        for kind in (Source.CARD, Source.CAMERA):
            Source.objects.update(kind=kind)
            Vote.objects.filter(media=self.ids()[2]).delete()
            choices.touch(self.trip.id)
            usb_camera = FakeCamera([(m.origin, m.size, Path(m.path).read_bytes()) for m in Media.objects.all()], meanwhile=choose)
            with self.subTest(kind=kind), mock.patch("media.camera.on_card", slowly), usb_camera:
                result = erase(self.trip, ids, quiet)
                self.assertEqual(result["deleted"], 0)
                self.assertIn("DSC_0002.NEF is chosen", result["problems"][-1]["problem"])
                self.assertEqual(len(usb_camera.files), 3)
        self.assertTrue(all(p.exists() for p in self.originals))
        self.assertFalse(Media.objects.exclude(source_deleted_at=None).exists())

    def test_what_changes_on_the_card_after_the_comparison_stays(self):
        """Each case happens between comparing everything and removing the first file."""
        self.finish_and_upload("album", "album", "album")
        ids, real = camera.check(self.trip, quiet)["ids"], camera.on_card
        a, copy = self.originals[0], Path(Media.objects.order_by("taken_at").first().path)
        data = a.read_bytes()

        def replaced():
            write_nef(self.root / "other.NEF", 70).rename(a)

        def rewritten():
            a.write_bytes(data[:-1] + b"x")

        def linked():
            a.rename(self.root / "aside.NEF")
            a.symlink_to(self.root / "aside.NEF")

        def copy_lost():
            copy.rename(self.root / "copy.NEF")

        def copy_went_bad():
            # Like on a disk that's failing: the size and the time still are what they were.
            was = copy.stat()
            with open(copy, "r+b") as f:
                f.seek(-1, os.SEEK_END)
                f.write(b"x")
            os.utime(copy, ns=(was.st_atime_ns, was.st_mtime_ns))
        for change in (replaced, rewritten, linked, copy_lost, copy_went_bad):
            def then(*args, change=change):
                good = real(*args)
                change()
                return good
            with self.subTest(change=change.__name__), mock.patch("media.camera.on_card", then):
                result = erase(self.trip, [i for i in ids if i == self.ids()[0]], quiet)
                self.assertEqual((result["deleted"], len(result["problems"])), (0, 1))
                self.assertTrue(os.path.lexists(a))
            if (self.root / "copy.NEF").exists():
                (self.root / "copy.NEF").rename(copy)
            a.unlink()
            a.write_bytes(data)
            copy.write_bytes(data)
        self.assert_freed(3)

    def test_nothing_goes_once_google_no_longer_has_a_confirmed_album(self):
        self.finish_and_upload("album", "album", "album")
        ids, real = camera.check(self.trip, quiet)["ids"], camera.on_card

        def then(*args):
            Trip.objects.filter(id=self.trip.id).update(album_verified_at=None)
            return real(*args)
        with mock.patch("media.camera.on_card", then):
            result = erase(self.trip, ids, quiet)
        self.assertEqual((result["deleted"], result["problems"][-1]["problem"]), (0, "Confirm the Google Photos album first"))
        self.assertTrue(all(p.exists() for p in self.originals))

    def test_a_raw_on_a_camera_and_its_jpeg_on_a_card_go_whole_or_not_at_all(self):
        raw, jpeg, note = self.pair()
        self.bring_in()
        m = Media.objects.get(filename=raw.name)
        usb_camera = Source.objects.create(trip=self.trip, kind=Source.CAMERA, location="usb", label="Nikon")
        Media.objects.filter(id=m.id).update(source=usb_camera)
        raw.unlink()
        self.finish_and_upload(*["album"] * 4)
        data, real = jpeg.read_bytes(), camera.on_card

        def then(*args):
            good = real(*args)
            jpeg.write_bytes(data[:-1] + b"x")
            return good
        with FakeCamera([(m.origin, m.size, Path(m.path).read_bytes())]) as usb:
            # Everything was the same, and then the JPEG changes before it's its turn.
            with mock.patch("media.camera.on_card", then):
                result = erase(self.trip, [m.id], quiet)
            self.assertEqual((result["deleted"], [p["file"] for p in result["problems"]], len(usb.files)), (0, [raw.name], 1))
            self.assertTrue(jpeg.exists() and note.exists())
            jpeg.write_bytes(data)
            self.assertEqual(erase(self.trip, [m.id], quiet), {"deleted": 3, "problems": []})
            self.assertEqual(usb.files, [])
        self.assertFalse(jpeg.exists() or note.exists())
        self.assertIsNotNone(Media.objects.get(id=m.id).source_deleted_at)

    def test_what_changes_while_a_file_is_compared_for_the_last_time_stays(self):
        self.finish_and_upload("album", "album", "album")
        ids, real, a = camera.check(self.trip, quiet)["ids"], files.hash_open, self.originals[0]

        def swapped(f):
            sha = real(f)
            if isinstance(f.name, int) and not swapped.done:
                swapped.done = True
                write_nef(self.root / "other.NEF", 71).rename(a)
            return sha
        swapped.done = False
        with mock.patch("media.files.hash_open", swapped):
            result = erase(self.trip, ids, quiet)
        self.assertEqual((result["deleted"], [p["file"] for p in result["problems"]]), (2, [a.name]))
        self.assertTrue(a.exists())

    def test_what_another_trip_reads_from_the_card_stays_on_it(self):
        other = Trip.objects.create(name="Porto")
        self.originals[0].parent.rename(self.root / "apart")
        self.originals[0].parent.mkdir()
        (self.root / "apart" / self.originals[0].name).rename(self.originals[0])
        importer.run(Source.objects.create(trip=other, kind=Source.FOLDER, managed=False, location=str(self.card)), quiet)
        for p in (self.root / "apart").iterdir():
            p.rename(self.originals[0].parent / p.name)
        self.finish_and_upload("album", "album", "album")
        result = erase(self.trip, camera.check(self.trip, quiet)["ids"], quiet)
        self.assertEqual((result["deleted"], result["problems"]), (2, [{"file": self.originals[0].name, "problem": "Porto uses this file on the card, so it was left alone"}]))
        self.assertTrue(self.originals[0].exists())

    def test_another_card_in_its_place_is_left_alone(self):
        self.finish_and_upload("album", "album", "album")
        ids, real = camera.check(self.trip, quiet)["ids"], camera.on_card

        def then(*args):
            good = real(*args)
            self.card.rename(self.root / "pulled out")
            shutil.copytree(self.root / "pulled out", self.card)
            return good
        with mock.patch("media.camera.on_card", then), mock.patch("media.files.look_of", lambda st: (st.st_dev + (st.st_ino in self.new_disk()), st.st_ino, st.st_size, st.st_mtime_ns)):
            self.assertEqual(erase(self.trip, ids, quiet)["deleted"], 0)
        self.assertTrue(all(p.exists() for p in self.originals))

    def new_disk(self):
        """Files that are there after the cards were changed. Both are folders here, so they'd have the same number for the disk."""
        return {p.stat().st_ino for p in self.card.rglob("*")} if (self.root / "pulled out").exists() else set()
