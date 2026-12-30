import errno
import hashlib
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from django.conf import settings
from django.core.management import call_command
from django.db import OperationalError
from django.test import SimpleTestCase

from media import camera, files, making, sources, stop, titles
from media.management.commands import worker
from media.models import Job, Media, Source
from media.sources.phone import PIECE, clean, fingerprint

from .base import SorterTest, exif_for, picture, without_early_previews, write_jpeg

IPHONE = "Mozilla/5.0 (iPhone; CPU iPhone OS 27_0 like Mac OS X) AppleWebKit/605.1.15 Version/27.0 Mobile/15E148 Safari/604.1"


def from_iphone(path, seed=0, live="", gps=True):
    """A photo with what an iPhone writes in it, including the ID both halves of a Live Photo share."""
    exif = exif_for(gps=gps, when=datetime(2026, 5, 1, 10, seed))
    exif[272] = "iPhone 15 Pro"
    if live:
        text = live.encode() + b"\0"
        exif.get_ifd(34665)[37500] = b"Apple iOS\0\0\x01MM" + struct.pack(">HHHII", 1, 17, 2, len(text), 32) + b"\0\0\0\0" + text
    picture(seed).save(path, "JPEG", quality=92, exif=exif)
    return path


class PhoneTest(SorterTest):
    def setUp(self):
        super().setUp()
        without_early_previews(self)
        self.url = f"/api/trips/{self.trip.id}"
        self.sign_in()
        address = self.post(f"{self.url}/invite").json()["address"]
        self.assertIn(f"/send?trip={self.trip.id}#", address)
        self.invite = address.split("#")[1]
        self.client.cookies.clear()
        p = mock.patch("media.sources.phone.QUIET", -1)
        p.start()
        self.addCleanup(p.stop)

    # What the page on the phone does

    def ask(self, *paths, url=None, invite=None):
        wanted = [{"id": fingerprint(p), "name": p.name, "size": p.stat().st_size, "modified": 1777630000000} for p in paths]
        return self.client.post(f"{url or self.url}/send", {"files": wanted}, content_type="application/json", headers={"X-Invite": self.invite if invite is None else invite, "User-Agent": IPHONE})

    def about(self, p):
        return self.ask(p).json()["files"][fingerprint(p)]

    def put(self, p, at, data=None, total=None, key=None):
        data = p.read_bytes()[at:at + PIECE] if data is None else data
        return self.client.put(f"{self.url}/send/{key or fingerprint(p)}?at={at}", data, content_type="application/octet-stream",
                               headers={"X-Invite": self.invite, "User-Agent": IPHONE, "X-Sum": total or hashlib.sha256(data).hexdigest()})

    def give(self, *paths):
        for p in paths:
            have = self.about(p)["have"]
            while have < p.stat().st_size:
                have = self.put(p, have).json()["have"]

    def work(self):
        with mock.patch("media.helper.build"), mock.patch("media.analysis.analyze", return_value={}):
            call_command("worker", once=True)

    def waiting(self):
        return [p for p in (settings.DATA_DIR / "received").rglob("*") if p.suffix != ".json" and p.is_file()]

    def long(self, size=2 * PIECE + 1000, name="long.mov"):
        p = self.root / name
        p.write_bytes(os.urandom(1000) * (size // 1000) + b"x" * (size % 1000))
        return p

    # Sending

    def test_a_problem_doesnt_name_folders_on_the_mac(self):
        photo = from_iphone(self.root / "IMG_1.jpeg", 1)
        self.give(photo)
        with mock.patch("media.files.save_stream", side_effect=OSError(errno.EACCES, "Permission denied", "/Users/someone/Trips/IMG_1.jpeg")):
            self.work()
        about = self.about(photo)
        self.assertEqual(about["state"], "problem")
        self.assertNotIn("someone", about["problem"])
        # The owner does see it.
        self.assertIn("/Users/someone", Source.objects.get().skipped[0]["problem"])

    def test_sending_never_fills_the_disk(self):
        """Each file fits when it's offered, but not all of them together."""
        p = self.long()
        self.about(p)
        self.put(p, 0)
        with mock.patch("media.importer.shutil.disk_usage", return_value=SimpleNamespace(free=5e9)):
            self.assertContains(self.put(p, PIECE), "free", status_code=400)
        self.assertEqual(self.about(p)["have"], PIECE)

    def test_a_name_that_isnt_text_doesnt_hold_up_the_rest(self):
        """Half of an emoji can be sent, but not saved as a name or in the database. Every import from this phone would fail on it again."""
        photo = from_iphone(self.root / "IMG_1.jpeg", 1)
        offer = [{"id": fingerprint(photo), "name": "\ud83d.jpeg", "size": photo.stat().st_size}]
        self.client.post(f"{self.url}/send", {"files": offer}, content_type="application/json", headers={"X-Invite": self.invite, "User-Agent": IPHONE})
        self.put(photo, 0)
        self.work()
        self.assertEqual((Job.objects.get(kind="import").state, Media.objects.get().filename), (Job.DONE, "?.jpeg"))

    def test_files_arrive_exactly(self):
        photo, clip = from_iphone(self.root / "IMG_1.jpeg", 1), self.long()
        self.give(photo, clip)
        self.work()
        self.assertEqual({m.filename: Path(m.path).read_bytes() for m in Media.objects.all()}, {p.name: p.read_bytes() for p in (photo, clip)})
        self.assertEqual((self.about(photo)["state"], self.waiting()), ("added", []))
        source = Source.objects.get()
        self.assertEqual((source.kind, source.label, source.managed), ("phone", "iPhone", True))
        self.assertEqual(Job.objects.get(kind="import").result["added"], 2)
        self.assertFalse(camera.removable(self.trip).exists())

    def test_what_is_already_there_isnt_sent(self):
        p = self.photos(1, maker=write_jpeg)[0]
        self.bring_in()
        self.assertEqual(self.about(p)["state"], "there")
        renamed = self.root / "IMG_9.jpeg"
        renamed.write_bytes(p.read_bytes())
        self.assertEqual(self.about(renamed)["state"], "there")
        self.assertFalse(Source.objects.filter(kind="phone").exists())

    def test_goes_on_after_the_screen_locks(self):
        p = self.long()
        self.about(p)
        self.assertEqual(self.put(p, 0).json()["have"], PIECE)
        self.work()
        self.assertFalse(Job.objects.exists())
        # The browser was closed, and the same video now has another name.
        again = self.root / "IMG_0042.MOV"
        again.write_bytes(p.read_bytes())
        self.assertEqual(self.about(again)["have"], PIECE)
        self.give(again)
        self.work()
        self.assertEqual(Path(Media.objects.get().path).read_bytes(), p.read_bytes())

    def test_a_piece_sent_twice_or_out_of_turn(self):
        p = self.long()
        self.about(p)
        self.assertEqual(self.put(p, PIECE).json()["have"], 0)
        self.put(p, 0)
        self.assertEqual(self.put(p, 0).json()["have"], PIECE)
        self.give(p)
        self.assertEqual(self.put(p, 0).json()["have"], p.stat().st_size)
        self.work()
        self.assertEqual(self.put(p, 0).json()["have"], p.stat().st_size)
        self.work()
        self.assertEqual((Media.objects.count(), self.waiting()), (1, []))

    def test_pieces_that_arrive_wrong_are_refused(self):
        p = self.long()
        self.about(p)
        self.assertContains(self.put(p, 0, total="0" * 64), "damaged", status_code=400)
        self.assertContains(self.put(p, 0, data=b"short"), "damaged", status_code=400)
        self.assertEqual(self.put(p, 0, data=b"x" * (PIECE + 1)).status_code, 400)
        self.assertEqual(self.about(p)["have"], 0)

    def test_a_piece_cut_off_by_a_power_cut_is_sent_again(self):
        p = self.long()
        self.about(p)
        self.put(p, 0)
        with open(next(w for w in self.waiting() if w.suffix == ".mov"), "ab") as f:
            f.write(b"half a piece")
        self.assertEqual(self.about(p)["have"], PIECE)
        self.give(p)
        self.work()
        self.assertEqual(Path(Media.objects.get().path).read_bytes(), p.read_bytes())

    def test_damage_while_waiting_is_noticed(self):
        p = from_iphone(self.root / "IMG_1.jpeg")
        self.give(p)
        part = next(w for w in self.waiting() if w.suffix == ".jpeg")
        part.write_bytes(part.read_bytes()[:-1] + b"?")
        self.work()
        self.assertEqual((Media.objects.count(), Job.objects.get(kind="import").result["problems"][0]["problem"]), (0, "It arrived damaged. Send it again."))
        self.assertEqual(self.about(p)["have"], 0)
        self.give(p)
        self.work()
        self.assertEqual(Path(Media.objects.get().path).read_bytes(), p.read_bytes())

    def test_a_copy_that_goes_wrong_keeps_what_was_sent(self):
        p = from_iphone(self.root / "IMG_1.jpeg")
        self.give(p)
        with mock.patch("media.files.save_stream", side_effect=OSError("No space left on device")):
            self.work()
        self.assertEqual(self.about(p)["state"], "problem")
        jobs = Job.objects.count()
        self.work()
        self.assertEqual(Job.objects.count(), jobs)
        self.sign_in()
        source = next(s for s in self.client.get(self.url).json()["sources"])
        self.assertTrue(source["again"])
        self.assertEqual(self.post(f"{self.url}/import", {"again": source["id"]}).status_code, 200)
        self.work()
        self.assertEqual((Media.objects.count(), self.waiting()), (1, []))
        self.assertFalse(self.client.get(self.url).json()["sources"][0]["again"])

    def test_one_transfer_is_one_import(self):
        a, b = from_iphone(self.root / "a.jpeg", 1), from_iphone(self.root / "b.jpeg", 2)
        for p in (a, b):
            self.give(p)
            self.work()
        self.assertEqual(sorted(Job.objects.values_list("kind", flat=True)), ["analyze", "import"])
        self.assertEqual(Job.objects.get(kind="import").result["added"], 2)
        Job.objects.create(trip=self.trip, kind="finish", state="done")
        self.give(from_iphone(self.root / "c.jpeg", 3))
        self.work()
        self.assertEqual(Job.objects.filter(kind="import").count(), 2)

    def test_waits_a_moment_for_more(self):
        self.give(from_iphone(self.root / "a.jpeg"))
        with mock.patch("media.sources.phone.QUIET", 60):
            self.work()
            self.assertFalse(Job.objects.exists())
            with mock.patch("media.sources.phone.MANY", 1):
                self.work()
        self.assertEqual(Media.objects.count(), 1)

    def test_a_clock_that_was_set_back_doesnt_keep_photos_waiting(self):
        self.give(from_iphone(self.root / "a.jpeg"))
        with mock.patch("media.sources.phone.time.time", return_value=time.time() - 3600), mock.patch("media.sources.phone.QUIET", 60):
            self.work()
        self.assertEqual(Media.objects.count(), 1)

    def test_a_failed_import_isnt_tried_over_and_over(self):
        self.give(from_iphone(self.root / "a.jpeg", 1))
        with mock.patch("media.importer.check_space", side_effect=OSError("full")):
            self.work()
            self.work()
        self.assertEqual(Job.objects.filter(kind="import").count(), 1)
        self.give(from_iphone(self.root / "b.jpeg", 2))
        self.work()
        self.assertEqual(Media.objects.count(), 2)

    def test_a_disk_too_full_to_put_an_import_in_line(self):
        """Once there's space, that isn't something it tried already. The second goes in the import that's there."""
        phone = sources.get("phone")
        for n, there in ((1, "create"), (2, "filter")):
            self.give(from_iphone(self.root / f"{n}.jpeg", n))
            with mock.patch.object(Job.objects, there, side_effect=OperationalError("disk I/O error")), self.assertRaises(OperationalError):
                # It asks for the last import in the same way, so only the import itself can't be noted.
                with mock.patch.object(phone, "last", return_value=self.trip.jobs.filter(kind="import").last()):
                    phone.queue()
            self.work()
            self.assertEqual(Media.objects.count(), n)

    def test_an_import_goes_on_by_itself_after_a_disk_too_full_to_note_that_it_failed(self):
        """The worker starts over then, as if the app had been closed, but it still remembered what it tried."""
        self.give(from_iphone(self.root / "a.jpeg"))
        full, saved = [True], worker.end

        def end(*args, **how):
            if full:
                raise OperationalError("database or disk is full")
            saved(*args, **how)

        def wait(seconds):
            if not full:
                raise SystemExit
            full.clear()
        with mock.patch("media.helper.build"), mock.patch("media.analysis.analyze", return_value={}), mock.patch.object(worker, "end", end), \
                mock.patch.object(worker.time, "sleep", wait), self.assertRaises(SystemExit):
            with mock.patch("media.importer.check_space", side_effect=[OperationalError("database or disk is full"), None]):
                call_command("worker")
        self.assertEqual((Media.objects.count(), self.waiting()), (1, []))

    def test_an_import_that_was_interrupted_goes_on_by_itself(self):
        self.give(from_iphone(self.root / "a.jpeg"))
        with mock.patch("media.files.save_stream", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            self.work()
        sources.get("phone").tried.clear()
        self.work()
        self.assertEqual((Media.objects.count(), self.waiting()), (1, []))

    # Stopping

    def make(self):
        self.sent = [from_iphone(self.root / f"IMG_{i}.jpeg", i) for i in range(4)]

    def as_owner(self, url, data=None):
        kept = dict(self.client.cookies)
        self.sign_in()
        try:
            return self.post(url, data).json()
        finally:
            self.client.cookies.clear()
            self.client.cookies.update(kept)

    def stopped_after_one(self):
        """Two photos arrived, and Stop was pressed when the first one was in the trip."""
        self.make()
        self.give(*self.sent[:2])
        real, calls = files.save_stream, []

        def save(*args):
            calls.append(args)
            if len(calls) == 2:
                self.as_owner(f"/api/jobs/{Job.objects.get(kind='import').id}/stop")
                stop.asked.set()
            return real(*args)
        with mock.patch("media.files.save_stream", save):
            self.work()
        job = Job.objects.get(kind="import")
        self.assertEqual((job.state, job.result["added"], job.result["phone"], job.result["waiting"], Media.objects.count()), ("stopped", 1, "iPhone", 1, 1))
        return job

    def test_it_waits_until_the_owner_carries_on(self):
        self.stopped_after_one()
        self.work()
        self.assertEqual((Job.objects.filter(kind="import").count(), Media.objects.count()), (1, 1))
        new = self.ask(self.sent[2]).json()
        self.assertEqual((new["stopped"], new["files"]), (True, {}))
        self.assertEqual(self.ask(self.sent[0]).json()["files"].popitem()[1]["state"], "added")
        source = Source.objects.get()
        self.as_owner(f"{self.url}/import", {"again": source.id})
        self.assertFalse(self.ask(self.sent[2]).json()["stopped"])
        self.give(*self.sent[2:])
        self.work()
        self.assertEqual((Media.objects.count(), self.waiting()), (4, []))

    def test_in_the_middle_of_sending_a_long_video(self):
        long = self.long()
        self.about(long)
        self.put(long, 0)
        self.stopped_after_one()
        self.assertEqual(self.put(long, PIECE).status_code, 409)
        self.as_owner(f"{self.url}/import", {"again": Source.objects.get().id})
        self.assertEqual(self.about(long)["have"], PIECE)

    def test_a_new_code_carries_on_but_an_old_one_doesnt(self):
        self.stopped_after_one()
        # Only looking at a code changes nothing.
        code = self.as_owner(f"{self.url}/invite")["address"].split("#")[1]
        self.assertTrue(self.ask(self.sent[2]).json()["stopped"])
        self.assertFalse(self.ask(self.sent[2], invite=code).json()["stopped"])
        self.give(self.sent[2])
        self.work()
        self.assertEqual(Media.objects.count(), 3)

    def test_carrying_on_with_nothing_waiting(self):
        self.make()
        self.give(self.sent[0])
        self.work()
        job = Job.objects.get(kind="import")
        Job.objects.filter(id=job.id).update(state="queued")
        self.as_owner(f"/api/jobs/{job.id}/stop")
        job.refresh_from_db()
        self.assertEqual((job.state, job.result["added"], job.result["waiting"]), ("stopped", 1, 0))
        self.sign_in()
        self.assertTrue(self.client.get(self.url).json()["sources"][0]["again"])
        self.assertEqual(self.post(f"{self.url}/import", {"again": Source.objects.get().id}).status_code, 200)
        self.work()
        self.client.cookies.clear()
        self.assertFalse(self.ask(self.sent[1]).json()["stopped"])

    def test_closed_between_adding_a_photo_and_noting_it(self):
        self.make()
        self.give(self.sent[0])
        with mock.patch("media.sources.phone.Waiting.drop", side_effect=KeyboardInterrupt), mock.patch("media.sources.phone.Waiting.note"), self.assertRaises(KeyboardInterrupt):
            self.work()
        sources.get("phone").tried.clear()
        self.work()
        self.assertEqual((Media.objects.count(), self.waiting()), (1, []))
        jobs = Job.objects.count()
        self.work()
        self.assertEqual(Job.objects.count(), jobs)

    # What was lost

    def lost(self, *paths):
        self.give(*paths)
        self.work()
        return [self.about(p)["lost"] for p in paths]

    def test_says_what_the_phone_left_out(self):
        whole = self.root / "IMG_1.HEIC"
        exif = exif_for(gps=True)
        exif[272] = "iPhone 15 Pro"
        picture(9).save(whole, "HEIF", exif=exif)
        found = self.lost(from_iphone(self.root / "IMG_2.jpeg", 2, live="A-B-C", gps=False), whole)
        self.assertEqual(found, [["format", "clip", "place"], []])
        self.assertEqual(Job.objects.get(kind="import").result["lost"], {"format": 1, "clip": 1, "place": 1})

    def test_a_live_photo_that_came_whole(self):
        photo, clip = from_iphone(self.root / "IMG_3.jpeg", live="A-B-C"), self.long(5000, "IMG_3.MOV")
        self.assertEqual(self.lost(photo, clip), [["format"], []])

    def test_android_drops_the_place(self):
        self.assertEqual(self.lost(write_jpeg(self.root / "PXL_1.jpg")), [["place"]])

    def test_a_camera_without_gps_left_nothing_out(self):
        self.photos(1, maker=write_jpeg)
        self.assertEqual(sources.lost.summary(self.trip, Media.objects.all()), {})
        self.assertNotIn("lost", self.bring_in())

    # Who may

    def test_the_code_only_lets_a_phone_send_to_one_trip(self):
        p = from_iphone(self.root / "a.jpeg")
        other = type(self.trip).objects.create(name="Porto")
        self.assertContains(self.ask(p, url=f"/api/trips/{other.id}"), "expired", status_code=400)
        for bad in ("", "made-up", self.invite[:-1]):
            self.assertContains(self.ask(p, invite=bad), "expired", status_code=400)
        with mock.patch("django.core.signing.time.time", return_value=time.time() + 13 * 3600):
            self.assertContains(self.ask(p), "expired", status_code=400)
        for url in (self.url, f"{self.url}/media", "/api/me", "/api/sources"):
            self.assertEqual(self.client.get(url, headers={"X-Invite": self.invite}).status_code, 401, url)
        self.assertEqual(self.post(f"{self.url}/import", {}).status_code, 401)

    def test_someone_else_needs_the_code_too(self):
        p = from_iphone(self.root / "a.jpeg")
        self.sign_in(self.friend)
        self.assertEqual(self.post(f"{self.url}/invite").status_code, 403)
        self.assertEqual(self.ask(p, invite="").status_code, 400)
        self.assertEqual(self.ask(p).status_code, 200)
        self.assertEqual(Source.objects.get().label, "Friend's iPhone")
        self.sign_in()
        self.assertEqual(self.ask(p, invite="").status_code, 200)

    def test_other_sites_cannot_send(self):
        self.sign_in()
        for kind in ("text/plain", "application/x-www-form-urlencoded", "application/json"):
            self.assertEqual(self.client.put(f"{self.url}/send/{'0' * 64}?at=0", b"x", content_type=kind).status_code, 415)
        self.assertEqual(self.client.post(f"{self.url}/send", b"{}", content_type="application/octet-stream").status_code, 415)

    def test_names_cant_leave_the_folder(self):
        for name, safe in (("../../etc/a.jpg", "a.jpg"), ("..\\..\\b.jpg", "b.jpg"), (".hidden.jpg", "hidden.jpg"), ("a:b.JPG", "a-b.JPG"), ("x\0y.jpg", "x-y.jpg"), ("n" * 300 + ".heic", "n" * 100 + ".heic")):
            self.assertEqual(clean(name), safe)
        p = from_iphone(self.root / "a.jpeg")
        self.client.post(f"{self.url}/send", {"files": [{"id": fingerprint(p), "name": "../../../a.jpeg", "size": p.stat().st_size}]}, content_type="application/json", headers={"X-Invite": self.invite, "User-Agent": IPHONE})
        self.give(p)
        self.work()
        self.assertEqual(Path(Media.objects.get().path).parent, files.originals_dir(self.trip, "photo"))
        for key in ("../../x", "0" * 63, "Z" * 64):
            self.assertIn(self.put(p, 0, key=key).status_code, (400, 404))

    def test_what_was_sent_again_is_never_thrown_away_for_a_copy_thats_gone(self):
        """From a card, sent before, and rejected and in the Trash: each time the only good one here is what the phone just sent."""
        card = write_jpeg(self.card / "IMG_1.jpg", 1)
        self.bring_in(analyze=False)
        m = Media.objects.get()
        for state in (Media.ACTIVE, Media.ACTIVE, Media.TRASHED):
            m.refresh_from_db()
            Path(m.path).unlink()
            Media.objects.filter(id=m.id).update(state=state)
            self.assertEqual(self.about(card)["state"], "")
            self.give(card)
            self.work()
            m.refresh_from_db()
            self.assertEqual((m.state, files.hash_file(m.path), self.waiting()), (Media.ACTIVE, m.sha256, []))
            self.assertEqual(self.about(card)["state"], "there")
        self.assertEqual(Media.objects.count(), 1)

    def test_the_same_phone_sends_a_photo_again_that_went_to_the_trash_or_is_gone(self):
        """It was passed over without a word, so it still waited, and the worker went back to the same import forever."""
        photo = from_iphone(self.root / "IMG_1.jpeg", 1)
        for gone in (Media.TRASHED, Media.ACTIVE):
            self.give(photo)
            self.work()
            m = Media.objects.get()
            Path(m.path).unlink()
            Media.objects.filter(id=m.id).update(state=gone)
            self.assertEqual(self.about(photo)["have"], 0)
            self.give(photo)
            with mock.patch.object(worker, "start", side_effect=[*[True] * 6, SystemExit]), mock.patch.object(worker, "run", wraps=worker.run) as run:
                self.work()
            self.assertLess(run.call_count, 5)
            m.refresh_from_db()
            self.assertEqual((m.state, Path(m.path).read_bytes(), Media.objects.count()), (Media.ACTIVE, photo.read_bytes(), 1))
            self.assertEqual((self.about(photo)["state"], self.waiting()), ("added", []))

    def test_an_import_that_leaves_something_waiting_isnt_started_over_and_over(self):
        self.give(from_iphone(self.root / "a.jpeg", 1))
        with mock.patch("media.importer.Importer.run"), mock.patch.object(worker, "start", side_effect=[*[True] * 6, SystemExit]):
            self.work()
        self.assertEqual(Job.objects.filter(kind="import").count(), 1)
        # It isn't forgotten: another photo brings it along.
        self.give(from_iphone(self.root / "b.jpeg", 2))
        self.work()
        self.assertEqual((Media.objects.count(), self.waiting()), (2, []))

    def test_what_a_phone_sent_waits_while_the_drive_with_the_trips_copy_is_away(self):
        drive = self.root / "drive"
        p = write_jpeg(drive / "IMG_1.jpg", 1)
        self.bring_in(Source.FOLDER, drive, managed=False, analyze=False)
        sent = self.root / "sent" / p.name
        sent.parent.mkdir()
        shutil.copy2(p, sent)
        drive.rename(self.root / "unplugged")
        self.give(sent)
        self.work()
        self.assertEqual((self.about(sent)["state"], len(self.waiting())), ("problem", 2))
        self.assertIn("Connect the drive", self.about(sent)["problem"])

    def test_a_title_picture_isnt_a_photo(self):
        p = self.root / "00 Sintra.jpg"
        making.save_jpeg(titles.picture("Sintra", ""), titles.details(None), p, place=False)
        self.give(p)
        self.work()
        self.assertEqual((Media.objects.count(), self.about(p)["state"], self.waiting()), (0, "there", []))

    def test_only_photos_and_videos(self):
        p = self.root / "notes.txt"
        p.write_text("x")
        self.assertIn("Only photos", self.about(p)["problem"])

    def test_no_space(self):
        with mock.patch("shutil.disk_usage", return_value=mock.Mock(free=5e9)):
            self.assertContains(self.ask(from_iphone(self.root / "a.jpeg")), "free", status_code=400)

    def test_old_parts_are_cleared(self):
        a, b, c = from_iphone(self.root / "a.jpeg", 1), self.long(), from_iphone(self.root / "c.jpeg", 3)
        self.give(a)
        self.work()
        self.about(b)
        self.put(b, 0)
        for p in (settings.DATA_DIR / "received").rglob("*.json"):
            os.utime(p, (0, 0))
        self.give(c)
        self.work()
        self.assertEqual((len(list((settings.DATA_DIR / "received").rglob("*.json"))), self.waiting()), (1, []))
        self.assertEqual(self.about(a)["state"], "there")
        self.assertEqual(self.about(b)["have"], 0)

    def test_a_file_that_turns_out_not_to_be_a_photo_says_so_and_isnt_tried_forever(self):
        p = self.root / "song.mp4"
        p.write_bytes(b"\0\0\0\x18ftypM4A \0\0\0\0" + bytes(5000))
        self.give(p)
        self.work()
        self.assertEqual(Media.objects.count(), 0)
        self.assertEqual(self.about(p)["state"], "problem")
        self.assertTrue(self.about(p)["problem"])
        self.assertIsNone(sources.get(Source.PHONE).queue())


TOGETHER = """
import hashlib, time
from concurrent.futures import ThreadPoolExecutor
import django
django.setup()
from django.core.management import call_command
from django.db import connections
from media.models import Source, Trip
from media.sources.phone import Phone
call_command("migrate", verbosity=0)
trip, phone, real = Trip.objects.create(name="Lisbon"), Phone(), Source.save
def slowly(source, *args, **more):
    time.sleep(.4)
    real(source, *args, **more)
Source.save = slowly
def send(data):
    one = hashlib.sha256(data).hexdigest()
    key = hashlib.sha256(f"{len(data)} {one} {one}".encode()).hexdigest()
    try:
        phone.offer(trip, "iPhone", [{"id": key, "name": "IMG_0001.JPG", "size": len(data)}])
        return phone.receive(trip, "iPhone", key, 0, one, data)
    except Exception as e:
        return str(e)
    finally:
        connections.close_all()
with ThreadPoolExecutor(2) as pool:
    print(list(pool.map(send, [b"one", b"other"])), Source.objects.count())
"""


class TogetherTest(SimpleTestCase):
    def test_the_first_two_photos_of_a_phone_arrive_at_once(self):
        """The page sends two at a time. In a program of its own with a real database file, because the one that tests have has no lock to wait for."""
        with tempfile.TemporaryDirectory() as d:
            more = {"SORTER_DATA": f"{d}/data", "SORTER_WORKSPACE": f"{d}/ws", "DJANGO_SETTINGS_MODULE": "config.settings"}
            out = subprocess.run([sys.executable, "-c", TOGETHER], cwd=settings.BASE_DIR, env={**os.environ, **more}, capture_output=True, text=True)
        self.assertEqual(out.stdout.strip(), "[3, 5] 1", out.stderr[-800:])
