import shutil
from datetime import datetime
from pathlib import Path
from unittest import mock

from media import files, finish, space
from media.auth import UserError
from media.models import Job, Media, Source, Vote

from .base import SorterTest, quiet, write_jpeg, write_nef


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
