import json
import os
import random
import shutil
import time
from datetime import datetime
from pathlib import Path
from unittest import mock

from django.core.management import call_command

from media import archive, away, choices, drives, files, finish, google, importer, looks, space, stop, system
from media.auth import UserError
from media.management.commands import worker
from media.models import Archived, Away, Job, Media, Source, Trip, Vote

from .base import quiet, write_jpeg
from .images import DriveTest

HOME = "Trip archive/Lisbon"


class Closed(BaseException):
    """The app ends right here, so nothing after it runs."""


class AwayCase(DriveTest):
    def setUp(self):
        super().setUp()
        self.photos(5)
        write_jpeg(self.card / "DCIM" / "DSC_0000.JPG", 0)
        self.bring_in()
        self.vote(["share", "album", "reject", "maybe"])
        finish.finish(self.trip, quiet)
        self.trip.refresh_from_db()
        self.sign_in()
        self.bin = self.root / "Trash"
        self.bin.mkdir()
        self.trashed, self.meanwhile = [], lambda path: None
        for what, value in (("media.helper.stream", self.trash), ("media.helper.build", lambda: None), ("media.importer.check_space", lambda size: None)):
            p = mock.patch(what, value)
            p.start()
            self.addCleanup(p.stop)

    def trash(self, command, *args, lines=()):
        """Like the helper, but into a folder of the test."""
        self.assertEqual(command, "trash")
        for path in lines:
            self.meanwhile(path)
            to = self.bin / f"{len(self.trashed)}-{Path(path).name}"
            os.rename(path, to)
            self.trashed.append(path)
            yield {"trashed": path, "to": str(to)}

    def archive(self, image=None, **more):
        out = archive.archive(self.trip, quiet, self.id_of(image), "Trip archive", more.get("originals", True))
        self.assertEqual(out["problems"], [])
        return out["archive"]

    def check(self, a=None):
        return away.check(self.trip, quiet, a or self.archive())

    def remove(self, a=None, keys=None):
        a = a or self.archive()
        return away.remove(self.trip, quiet, a, away.check(self.trip, quiet, a)[1] if keys is None else keys)

    def here(self):
        """{path: contents} of everything in the trip's folders."""
        base = files.photo_dir(self.trip)
        return {p.relative_to(base).as_posix(): p.read_bytes() for p in base.rglob("*") if p.is_file()}

    def why(self, out, name):
        return " ".join(p["problem"] for p in out["problems"] if p["file"] == name)

    def nothing_lost(self, before):
        """Everything there was is still in its place, or in the Trash with a copy on the drive that's the same."""
        now, base = self.here(), files.photo_dir(self.trip)
        sums = {files.hashlib.sha256(b).hexdigest() for b in self.disk.files().values()} if self.disk.device else None
        for name, data in before.items():
            if name not in now:
                self.assertIn(str(base / name), self.trashed)
                if sums is not None:
                    self.assertIn(files.hashlib.sha256(data).hexdigest(), sums, name)
            else:
                self.assertEqual(now[name], data)
        # And the app knows of each.
        self.assertEqual({str(base / n) for n in before if n not in now}, set(self.trip.away.filter(gone=True).values_list("path", flat=True)))
        self.assertFalse(self.trip.away.filter(gone=False).exists())
        for m in self.trip.media.all():
            self.assertEqual(m.state == Media.AWAY, not Path(m.path).exists(), m.filename)


class AwayTest(AwayCase):
    def test_only_what_is_archived_goes_and_comes_back(self):
        before, a = self.here(), self.archive()
        there = self.disk.files()
        out, keys = self.check(a)
        self.assertEqual((out["files"], len(keys), self.here()), (5, 4, before))
        # Anything that isn't archived is listed.
        self.assertIn("reject", self.why(out, "DSC_0002.NEF"))
        self.assertIn("not sure", self.why(out, "DSC_0003.NEF"))
        self.assertIn("isn't sorted", self.why(out, "DSC_0004.NEF"))
        out = self.remove(a, keys)
        self.assertEqual((out["removed"], out["problems"]), (5, []))
        gone = {"Album/DSC_0000.jpg", "Album/DSC_0001.jpg", "Originals/DSC_0000.JPG", "Originals/DSC_0000.NEF", "Originals/DSC_0001.NEF"}
        self.assertEqual(before.keys() - self.here().keys(), gone)
        self.nothing_lost(before)
        self.assertEqual(self.disk.files(), there)
        self.assertEqual(archive.overview(self.trip)["archives"][0]["away"], {"files": 5, "bytes": sum(len(before[n]) for n in gone)})
        # Nothing's left to do, and doing it again does nothing.
        self.assertEqual(self.remove(a)["removed"], 0)
        times = {r.path: r.changed for r in self.trip.away.all()}
        out = away.bring_back(self.trip, quiet, a)
        self.assertEqual((out["back"], out["problems"], self.here(), Away.objects.count()), (5, [], before, 0))
        self.assertEqual({p: os.stat(p).st_mtime_ns for p in times}, times)
        self.nothing_lost(before)
        self.assertEqual(self.disk.files(), there)
        # It's as if nothing happened: finishing knows its own files again.
        self.assertEqual(finish.finish(self.trip, quiet)["problems"], [])
        self.assertEqual(len([n for n in self.here() if n.startswith("Album")]), 2)

    def test_never_without_an_archive_of_the_originals(self):
        a = self.archive(originals=False)
        with self.assertRaisesRegex(UserError, "originals first"):
            away.check(self.trip, quiet, a)
        with self.assertRaisesRegex(UserError, "originals first"):
            away.remove(self.trip, quiet, a, {"photo:1"})
        self.assertEqual(self.trashed, [])

    def test_each_file_is_read_again_just_before(self):
        a, home, originals = self.archive(), self.disk.at / HOME, files.photo_dir(self.trip) / "Originals"
        _, keys = self.check(a)
        before = self.here()
        # The same size and time, so only reading shows it.
        p = home / "Originals/DSC_0001.NEF"
        st, data = p.stat(), bytearray(p.read_bytes())
        data[50] ^= 1
        p.write_bytes(data)
        os.utime(p, ns=(st.st_mtime_ns, st.st_mtime_ns))
        (home / "Album/DSC_0001.jpg").unlink()
        # A photo goes with the files next to it, or not at all.
        side = originals / "DSC_0000.JPG"
        side.write_bytes(side.read_bytes() + b"edited")
        out = self.remove(a, keys)
        self.assertEqual((out["removed"], self.trashed), (1, [str(files.photo_dir(self.trip) / "Album/DSC_0000.jpg")]))
        self.assertIn("missing or different", self.why(out, "DSC_0001.NEF"))
        self.assertIn("missing or different", self.why(out, "DSC_0001.jpg"))
        self.assertIn("changed since", self.why(out, "DSC_0000.NEF"))
        self.nothing_lost({**before, "Originals/DSC_0000.JPG": side.read_bytes()})

    def test_edited_album_files_stay(self):
        a, album = self.archive(), files.photo_dir(self.trip) / "Album"
        (album / "DSC_0001.jpg").write_bytes(b"edited")
        write_jpeg(album / "Added by hand.jpg", 9)
        self.archive()
        (album / "DSC_0000.jpg").write_bytes(b"edited later")
        out, keys = self.check(a)
        self.assertIn("changed since", self.why(out, "DSC_0000.jpg"))
        self.assertIn("by hand", self.why(out, "Added by hand.jpg"))
        self.remove(a, keys)
        self.assertEqual({n for n in self.here() if n.startswith("Album")}, {"Album/DSC_0000.jpg", "Album/Added by hand.jpg"})
        away.bring_back(self.trip, quiet, a)
        # The owner's version, from the drive.
        self.assertEqual((album / "DSC_0001.jpg").read_bytes(), b"edited")

    def test_a_file_something_else_uses_stays(self):
        a, originals = self.archive(), files.photo_dir(self.trip) / "Originals"
        other = Trip.objects.create(name="Porto")
        source = Source.objects.create(trip=other, kind=Source.FOLDER, label="Linked", location=str(originals), managed=False)
        Media.objects.create(trip=other, source=source, managed=False, filename="DSC_0001.NEF", path=str(originals / "DSC_0001.NEF"), sha256="x")
        out = self.remove(a)
        self.assertNotIn(str(originals / "DSC_0001.NEF"), self.trashed)
        self.assertEqual(out["removed"], 4)
        self.assertIn("Porto uses DSC_0001.NEF", self.why(self.check(a)[0], "DSC_0001.NEF"))

    def test_linked_files_stay_until_there_is_a_rule_for_them(self):
        Media.objects.filter(filename="DSC_0001.NEF").update(managed=False)
        a = self.archive()
        out, keys = self.check(a)
        self.assertIn("read where it is", self.why(out, "DSC_0001.NEF"))
        self.remove(a, [*keys, f"photo:{Media.objects.get(filename='DSC_0001.NEF').id}"])
        self.assertTrue((files.photo_dir(self.trip) / "Originals/DSC_0001.NEF").exists())

    def test_a_link_is_never_the_copy(self):
        a, home, originals = self.archive(), self.disk.at / HOME, files.photo_dir(self.trip) / "Originals"
        _, keys = self.check(a)
        shutil.rmtree(home / "Originals")
        (home / "Originals").symlink_to(originals)
        out = self.remove(a, keys)
        self.assertEqual((out["removed"], len(out["problems"])), (2, 2))
        self.assertTrue(all("/Album/" in p for p in self.trashed))
        # The other way around: what's here is only a link to somewhere else.
        (home / "Originals").unlink()
        away.bring_back(self.trip, quiet, a)
        self.archive()
        os.rename(originals / "DSC_0001.NEF", self.root / "elsewhere.NEF")
        (originals / "DSC_0001.NEF").symlink_to(self.root / "elsewhere.NEF")
        self.assertIn("file of its own", self.why(self.check(a)[0], "DSC_0001.NEF"))

    def test_only_on_that_very_drive(self):
        a = self.archive()
        _, keys = self.check(a)
        with mock.patch.object(system.mac, "IMAGES", False):
            self.asked_again()
            with self.assertRaises(UserError):
                away.remove(self.trip, quiet, a, keys)
        self.asked_again()
        self.disk.pull_out()
        # Another one with the same name, folders and files.
        other = self.drive("Old photos", at="Old photos")
        with self.assertRaisesRegex(UserError, "isn't connected"):
            away.remove(self.trip, quiet, a, keys)
        other.pull_out()
        self.disk.plug_in()
        self.assertEqual(self.trashed, [])

    def test_a_choice_that_changes_meanwhile(self):
        a = self.archive()
        _, keys = self.check(a)
        real, m = away.to_trash, self.trip.media.get(filename="DSC_0001.NEF")

        def changing(trip, look, unit, *args):
            if unit.key == f"photo:{m.id}":
                choices.save(self.owner, {m.id: choices.read_change({"choice": Vote.REJECT})})
            return real(trip, look, unit, *args)
        with mock.patch.object(away, "to_trash", changing):
            out = away.remove(self.trip, quiet, a, keys)
        self.assertIn("choice changed", self.why(out, "DSC_0001.NEF"))
        self.assertTrue(Path(m.path).exists())

    def test_a_file_that_is_written_to_at_the_last_moment(self):
        for where in ("here", "there"):
            with self.subTest(where):
                a = self.archive()
                _, keys = self.check(a)
                p = (files.photo_dir(self.trip) if where == "here" else self.disk.at / HOME) / "Originals/DSC_0001.NEF"
                real, data = away.to_trash, p.read_bytes()

                def changing(trip, look, unit, *args, p=p, real=real):
                    if unit.name == "DSC_0001.NEF":
                        p.write_bytes(b"saved just now")
                    return real(trip, look, unit, *args)
                with mock.patch.object(away, "to_trash", changing):
                    out = away.remove(self.trip, quiet, a, keys)
                self.assertIn("changed just now", self.why(out, "DSC_0001.NEF"))
                self.assertTrue((files.photo_dir(self.trip) / "Originals/DSC_0001.NEF").exists())
                p.write_bytes(data)
                self.assertEqual(away.bring_back(self.trip, quiet, a)["problems"], [])

    def test_pulled_out(self):
        before, a = self.here(), self.archive()
        _, keys = self.check(a)
        # While a file is on its way, so its copy may not be safe after all.
        self.meanwhile = lambda path: len(self.trashed) == 2 and self.disk.pull_out()
        out = away.remove(self.trip, quiet, a, keys)
        self.assertIn("disconnected", out["problems"][-1]["problem"])
        self.assertEqual(self.trip.away.count(), 2 if out["removed"] == 2 else out["removed"])
        self.disk.plug_in()
        self.nothing_lost(before)
        self.meanwhile = lambda path: None
        self.assertEqual(self.remove(a)["removed"] + out["removed"], 5)
        self.nothing_lost(before)
        real = away.copy_back

        def pulled(row, *args):
            if self.trip.away.count() == 3:
                self.disk.pull_out()
            return real(row, *args)
        with mock.patch.object(away, "copy_back", pulled), self.assertRaisesRegex(UserError, "disconnected"):
            away.bring_back(self.trip, quiet, a)
        with self.assertRaisesRegex(UserError, "isn't connected"):
            away.bring_back(self.trip, quiet, a)
        self.disk.plug_in()
        self.nothing_lost(before)
        self.assertEqual((away.bring_back(self.trip, quiet, a)["back"], self.here()), (3, before))

    def test_the_app_closes_at_any_point(self):
        before, a = self.here(), self.archive()
        _, keys = self.check(a)

        def once(real, after):
            left = [1]

            def run(*args, **kw):
                if left and not after:
                    left.pop()
                    raise Closed
                out = real(*args, **kw)
                if left:
                    left.pop()
                    raise Closed
                return out
            return run
        for owner, what in ((away, "settle"), (away, "states"), (away.Comparing, "unchanged")):
            for after in (False, True):
                with self.subTest(what=what, after=after):
                    real = getattr(owner, what)
                    wrapped = once(real, after)
                    with mock.patch.object(owner, what, lambda *args, wrapped=wrapped: wrapped(*args)), self.assertRaises(Closed):
                        away.remove(self.trip, quiet, a, keys)
                    worker.recover()
                    self.nothing_lost(before)
                    away.bring_back(self.trip, quiet, a)
        # In the middle of a photo with a file next to it.

        def close(path):
            if path.endswith("DSC_0000.JPG"):
                raise Closed
        self.meanwhile = close
        with self.assertRaises(Closed):
            away.remove(self.trip, quiet, a, keys)
        worker.recover()
        self.nothing_lost(before)
        self.assertEqual(self.trip.media.get(filename="DSC_0000.NEF").state, Media.AWAY)
        self.meanwhile = lambda path: None
        for what in ("returned", "states"):
            for after in (False, True):
                with self.subTest(back=what, after=after):
                    away.remove(self.trip, quiet, a, keys)
                    wrapped = once(getattr(away, what), after)
                    with mock.patch.object(away, what, wrapped), self.assertRaises(Closed):
                        away.bring_back(self.trip, quiet, a)
                    worker.recover()
                    self.assertEqual(away.bring_back(self.trip, quiet, a)["problems"], [])
                    self.assertEqual(self.here(), before)
                    self.nothing_lost(before)

    def test_the_trash_says_no(self):
        before, a = self.here(), self.archive()

        def refuses(command, *args, lines=()):
            for n, p in enumerate(lines):
                if n:
                    yield {"key": p, "error": "Not allowed"}
                else:
                    yield from self.trash(command, lines=[p])
        with mock.patch("media.helper.stream", refuses):
            out = self.remove(a)
        # The photo with a file next to it is whole again.
        self.assertIn("Not allowed", self.why(out, "DSC_0000.NEF"))
        self.assertTrue({"Originals/DSC_0000.NEF", "Originals/DSC_0000.JPG"} <= self.here().keys())
        self.assertEqual(self.trip.media.get(filename="DSC_0000.NEF").state, Media.ACTIVE)
        self.assertEqual({n: b for n, b in before.items() if n in self.here()}, self.here())

    def test_a_live_photo_goes_whole(self):
        photo = self.trip.media.get(filename="DSC_0001.NEF")
        path = files.photo_dir(self.trip) / "Originals/DSC_0001.MOV"
        path.write_bytes(b"clip")
        clip = Media.objects.create(trip=self.trip, source=photo.source, kind=Media.VIDEO, filename=path.name, path=str(path), sha256=files.hash_file(path), size=4, still=photo, analyzed=True)
        a = self.archive()
        self.assertEqual(self.remove(a)["problems"], [])
        self.assertEqual({m.state for m in (Media.objects.get(id=photo.id), Media.objects.get(id=clip.id))}, {Media.AWAY})
        self.assertIn("only on Old photos", self.client.get(f"/api/media/{photo.id}/frame").json()["error"])
        away.bring_back(self.trip, quiet, a)
        self.assertEqual((path.read_bytes(), Media.objects.get(id=clip.id).state), (b"clip", Media.ACTIVE))

    def test_what_needs_the_originals_says_where_they_are(self):
        a = self.archive()
        self.remove(a)
        before, says = self.here(), "only on Old photos. Connect it"
        for act in (lambda: finish.finish(self.trip, quiet), lambda: finish.undo_last(self.trip), lambda: google.upload(self.trip, quiet, client=object()), lambda: google.verify(self.trip, client=object()),
                    lambda: away.needed(self.trip.media.filter(state=Media.AWAY).first()), lambda: looks.stored_frame(self.trip.media.filter(state=Media.AWAY).first())):
            with self.assertRaisesRegex(UserError, says):
                act()
        self.assertEqual(self.here(), before)
        # Another drive couldn't get everything, and this one still can.
        other = self.drive("Second")
        with self.assertRaisesRegex(UserError, says):
            archive.archive(self.trip, quiet, self.id_of(other), "", True)
        self.assertIn(says, next(d["why"] for d in archive.overview(self.trip)["drives"] if d["name"] == "Second"))
        self.assertEqual(archive.archive(self.trip, quiet, self.id_of(), "Trip archive", True)["problems"], [])
        self.assertEqual(archive.check(self.trip, quiet, a)["problems"], [])

    def test_a_camera_is_never_freed_against_a_drive(self):
        Source.objects.update(kind=Source.CARD, location=str(self.card))
        Trip.objects.update(album_verified_at=datetime.now())
        self.trip.refresh_from_db()
        a = self.archive()
        self.assertGreater(away.on_camera(self.trip), 0)
        self.remove(a)
        self.assertIn("only on Old photos", space.lock(self.trip))
        with self.assertRaisesRegex(UserError, "only on Old photos"):
            space.unlocked(self.trip)
        m = self.trip.media.get(filename="DSC_0001.NEF")
        self.assertFalse(space.on_mac(m))
        # Also not through a link to the drive.
        Path(m.path).symlink_to(self.disk.at / HOME / "Originals/DSC_0001.NEF")
        self.assertFalse(space.on_mac(m))

    def test_sorting_goes_on(self):
        a = self.archive()
        m = self.trip.media.get(filename="DSC_0001.NEF")
        seen = self.client.get(f"/api/trips/{self.trip.id}/changes?since=0").json()["revision"]
        self.remove(a)
        t = f"/api/trips/{self.trip.id}"
        shown = next(x for x in self.client.get(f"{t}/media").json()["media"] if x["id"] == m.id)
        self.assertEqual((shown["state"], shown["error"]), ("away", ""))
        self.assertGreater(self.client.get(f"{t}/changes?since={seen}").json()["revision"], seen)
        for size in ("thumb", "view", "phone"):
            self.assertEqual(self.client.get(f"/files/{m.id}/{size}").status_code, 200, size)
        self.assertEqual(self.client.post("/api/media/rotate", {"ids": [m.id], "turns": 1}, content_type="application/json").status_code, 200)
        self.assertEqual(self.client.post(f"/api/media/{m.id}/vote", {"choice": "share"}, content_type="application/json").status_code, 200)
        # A new analysis doesn't look for it.
        from media import analysis
        analysis.analyze(self.trip, quiet)
        self.assertEqual(Media.objects.values_list("state", "error").get(id=m.id), (Media.AWAY, ""))

    def test_importing_again_knows_them(self):
        a, count = self.archive(), self.trip.media.count()
        self.remove(a)
        before = self.here()
        for place in (self.card, shutil.copytree(self.card, self.root / "again")):
            source = Source.objects.create(trip=self.trip, kind=Source.FOLDER, label="Again", location=str(place))
            out = importer.run(source, quiet)
            self.assertEqual((out["added"], out["problems"], self.trip.media.count(), self.here()), (0, [], count, before))

    def test_put_back_from_the_trash_by_hand(self):
        before, a = self.here(), self.archive()
        self.remove(a)
        for n, path in enumerate(self.trashed):
            os.rename(self.bin / f"{n}-{Path(path).name}", path)
        self.disk.pull_out()
        self.assertEqual((away.bring_back(self.trip, quiet, a)["back"], self.here()), (5, before))
        self.nothing_lost(before)
        self.disk.plug_in()

    def test_the_copy_on_the_drive_is_damaged_later(self):
        a, home = self.archive(), self.disk.at / HOME
        self.remove(a)
        (home / "Originals/DSC_0001.NEF").write_bytes(b"damaged")
        (home / "Originals/DSC_0000.NEF").unlink()
        self.assertIn("still in the Trash", archive.check(self.trip, quiet, a)["problems"][0]["problem"])
        out = away.bring_back(self.trip, quiet, a)
        self.assertEqual((out["back"], len(out["problems"])), (3, 2))
        self.assertNotIn(b"damaged", self.here().values())
        self.assertEqual({m.filename for m in self.trip.media.filter(state=Media.AWAY)}, {"DSC_0000.NEF", "DSC_0001.NEF"})
        # The archive doesn't forget them either.
        archive.archive(self.trip, quiet, self.id_of(), "Trip archive", True)
        self.assertEqual(self.trip.away.count(), 2)
        with self.assertRaisesRegex(UserError, "2 files of this trip"):
            finish.finish(self.trip, quiet)
        # Lost for good, so the owner lets go of them and the rest goes on.
        self.vote(["reject", "reject", "reject", "album", "album"])
        self.assertEqual(finish.finish(self.trip, quiet)["album"], 2)
        self.assertEqual(self.trip.media.filter(state=Media.AWAY).count(), 2)
        self.assertEqual({n for n in self.here() if n.startswith("Album")}, {"Album/DSC_0003.jpg", "Album/DSC_0004.jpg"})

    def test_another_file_took_the_place(self):
        a, base = self.archive(), files.photo_dir(self.trip)
        self.remove(a)
        (base / "Originals/DSC_0001.NEF").write_bytes(b"new")
        (base / "Album/DSC_0001.jpg").write_bytes(b"mine")
        out = away.bring_back(self.trip, quiet, a)
        self.assertIn("was kept", self.why(out, "DSC_0001.jpg"))
        self.assertEqual(((base / "Originals/DSC_0001.NEF").read_bytes(), (base / "Album/DSC_0001.jpg").read_bytes()), (b"new", b"mine"))
        m = self.trip.media.get(filename="DSC_0001.NEF")
        self.assertEqual((Path(m.path).name, files.hash_file(m.path), m.state), ("DSC_0001-2.NEF", m.sha256, Media.ACTIVE))
        self.assertFalse(Away.objects.exists())

    def test_stopping(self):
        before, a = self.here(), self.archive()
        _, keys = self.check(a)
        self.addCleanup(stop.asked.clear)
        # Asked in the middle of a photo with a file next to it, which goes whole.
        self.meanwhile = lambda path: path.endswith("DSC_0000.NEF") and stop.asked.set()
        out = away.remove(self.trip, quiet, a, keys)
        stop.asked.clear()
        self.assertTrue(out["stopped"] and 2 <= out["removed"] < 5)
        self.nothing_lost(before)
        away.remove(self.trip, quiet, a, keys)
        self.assertEqual(self.trip.away.count(), 5)
        real = away.returned

        def asking(*args):
            real(*args)
            stop.asked.set()
        with mock.patch.object(away, "returned", asking):
            out = away.bring_back(self.trip, quiet, a)
        stop.asked.clear()
        self.assertEqual((out["stopped"], out["back"]), (True, 1))
        self.nothing_lost(before)
        self.assertEqual((away.bring_back(self.trip, quiet, a)["back"], self.here()), (4, before))


class ConfirmTest(AwayCase):
    """Three confirmations in the browser, with the worker doing the rest."""

    def ask(self, **body):
        return self.client.post(f"/api/trips/{self.trip.id}/archive", json.dumps(body), content_type="application/json")

    def work(self):
        call_command("worker", once=True)
        return self.trip.jobs.order_by("-id").first()

    def test_three_times(self):
        a = self.archive()
        self.assertEqual(self.ask(action="remove", archive=a).status_code, 200)
        job = self.work()
        self.assertEqual((job.kind, job.state, job.result["files"], self.trashed), ("remove-check", Job.DONE, 5, []))
        token = job.result["token"]
        self.assertEqual(self.ask(action="confirm", token="x", answer="yes").status_code, 400)
        self.assertEqual(self.ask(action="confirm", token=token, answer="no").status_code, 400)
        one = self.ask(action="confirm", token=token, answer="yes").json()
        two = self.ask(action="confirm", token=one["token"], answer="yes").json()
        self.assertEqual((one["step"], two["step"], self.trip.jobs.filter(kind="remove").count()), (1, 2, 0))
        self.assertEqual(self.ask(action="confirm", token=two["token"], answer="yes").status_code, 400)
        three = self.ask(action="confirm", token=two["token"], answer="Lisbon").json()
        self.assertEqual((three["step"], "token" in three), (3, False))
        job = self.work()
        self.assertEqual((job.kind, job.state, job.result["removed"], len(self.trashed)), ("remove", Job.DONE, 5, 5))
        self.ask(action="back", archive=a)
        self.assertEqual(self.work().result["back"], 5)

    def test_a_check_only_counts_for_what_it_saw(self):
        a = self.archive()
        self.ask(action="remove", archive=a)
        token = self.work().result["token"]
        with mock.patch("django.core.signing.time.time", lambda: datetime.now().timestamp() + 1000):
            self.assertIn("expired", self.ask(action="confirm", token=token, answer="yes").json()["error"])
        finish.finish(self.trip, quiet)
        self.assertIn("changed since", self.ask(action="confirm", token=token, answer="yes").json()["error"])
        self.assertEqual(self.ask(action="remove", archive=999).status_code, 404)



class RandomTest(AwayCase):
    """Everything that can happen, in any order. A few seconds by default: SORTER_RANDOM=60 runs it for a minute, and SORTER_SEED repeats one."""
    # Where the app can close, right before or right after.
    POINTS = [(files, "give_name"), (files, "sync_folder"), (away, "settle"), (away, "states"), (away, "returned"), (away, "to_trash"), (archive.Copying, "record"), (finish, "remove_made"), (finish, "tidy")]

    def closing(self, dice):
        """Close the app at the nth time that any of these is passed."""
        left, after = [dice.randint(1, 9)], dice.random() < .5

        def through(real):
            def run(*args, **kw):
                left[0] -= 1
                if not left[0] and not after:
                    raise Closed
                out = real(*args, **kw)
                if not left[0] and after:
                    raise Closed
                return out
            return run
        return [mock.patch.object(owner, what, through(getattr(owner, what))) for owner, what in self.POINTS]

    def test_in_any_order(self):
        seed = int(os.environ.get("SORTER_SEED") or time.time())
        dice, until, done = random.Random(seed), time.monotonic() + float(os.environ.get("SORTER_RANDOM") or 4), {}
        originals = {files.hash_file(p) for m in self.trip.media.all() for p in (m.path, *m.companions)}
        there = {}
        self.archive()
        while time.monotonic() < until:
            act = dice.choice(["archive", "check", "remove", "remove", "remove", "back", "back", "finish", "vote", "turn", "edit", "put back", "plug", "empty"])
            how = dice.choice(["", "close", "close", "pull"]) if act in ("archive", "remove", "back", "finish") else ""
            with self.subTest(seed=seed, step=sum(done.values()), act=act, how=how):
                name = self.act(dice, act, how)
                done[name] = done.get(name, 0) + 1
                # No original is ever only in the Trash, and nothing on the drive changes.
                here = {files.hashlib.sha256(b).hexdigest() for b in self.here().values()}
                if self.disk.device:
                    now = self.disk.files()
                    self.assertEqual({p: files.hashlib.sha256(now.get(p, b"")).hexdigest() for p in there}, there)
                    there = {p: files.hashlib.sha256(b).hexdigest() for p, b in now.items() if "/.trip-sorter-" not in p}
                self.assertEqual(originals - here - set(there.values()), set())
                for m in self.trip.media.all():
                    self.assertEqual(m.state == Media.AWAY, not Path(m.path).exists(), f"{m.filename} is {m.state}")
                self.assertEqual({p for p in self.trip.away.values_list("path", flat=True) if os.path.lexists(p)}, set())
        # In the end everything can come back.
        if not self.disk.device:
            self.disk.plug_in()
        self.assertEqual(away.bring_back(self.trip, quiet, self.trip.archives.get().id)["problems"], [])
        self.assertEqual(originals - {files.hashlib.sha256(b).hexdigest() for b in self.here().values()}, set())
        self.assertFalse(self.trip.media.filter(state=Media.AWAY).exists())
        print(f"\n{sum(done.values())} random steps with seed {seed}: {dict(sorted(done.items()))}")

    def act(self, dice, act, how):
        """Do one thing, and say what came of it."""
        self.trip.refresh_from_db()
        if act != "plug" and not self.disk.device and dice.random() < .7:
            self.disk.plug_in()
            self.asked_again()
        a, m = self.trip.archives.get().id, dice.choice(list(self.trip.media.all()))
        if act == "plug":
            self.disk.pull_out() if self.disk.device else self.disk.plug_in()
            self.asked_again()
        elif act == "vote":
            choices.save(self.owner, {m.id: choices.read_change({"choice": dice.choice(["share", "album", "album", "maybe", "reject"])})})
        elif act == "turn":
            Media.objects.filter(id=m.id).update(orientation=dice.choice([1, 3, 6, 8]), orientation_source="manual")
            choices.touch(self.trip.id, [m.id])
        elif act == "edit":
            if album := sorted((files.photo_dir(self.trip) / "Album").glob("*.jpg")):
                dice.choice(album).write_bytes(b"edited " + str(dice.random()).encode())
        elif act == "empty":
            # Whatever the owner does with the Trash doesn't matter.
            for p in self.bin.iterdir():
                p.unlink()
        elif act == "put back":
            for n, path in enumerate(self.trashed):
                at = self.bin / f"{n}-{Path(path).name}"
                if at.exists() and not os.path.lexists(path) and self.trip.away.filter(path=path).exists() and dice.random() < .5:
                    os.rename(at, path)
            # Nothing says so until the app looks.
            worker.recover()
        else:
            run = {"archive": lambda: archive.archive(self.trip, quiet, self.trip.archives.get().drive, "Trip archive", True), "check": lambda: away.check(self.trip, quiet, a), "finish": lambda: finish.finish(self.trip, quiet),
                   "remove": lambda: away.remove(self.trip, quiet, a, away.check(self.trip, quiet, a)[1]), "back": lambda: away.bring_back(self.trip, quiet, a)}[act]
            patches = self.closing(dice) if how == "close" else []
            if how == "pull" and self.disk.device:
                left, real = [dice.randint(1, 12)], drives.Drive.there

                def there(drive):
                    left[0] -= 1
                    if not left[0]:
                        self.disk.pull_out()
                    return real(drive)
                patches = [mock.patch.object(drives.Drive, "there", there)]
            for p in patches:
                p.start()
            try:
                out = run()
                return f"{act} {'with problems' if (out[0] if act == 'check' else out)['problems'] else 'done'}"
            except UserError:
                return f"{act} refused"
            except Closed:
                return f"{act} closed"
            finally:
                for p in patches:
                    p.stop()
                self.asked_again()
                if how:
                    worker.recover()
        return act
