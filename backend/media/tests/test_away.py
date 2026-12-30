import itertools
import json
import os
import random
import shutil
import threading
import time
from datetime import datetime
from pathlib import Path
from unittest import mock

from django.conf import settings
from django.core.management import call_command

from media import analysis, archive, arrange, away, camera, choices, drives, files, finish, folders, google, importer, looks, making, sources, stop, system, tell, trash, undo
from media.auth import UserError
from media.management.commands import worker
from media.models import Archived, Away, Job, Media, Source, Trip, Vote
from media.sources.phone import fingerprint
from media.system import linux

from .base import quiet, write_jpeg, write_nef
from .images import DriveTest
from .test_google import FakeGoogle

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
        self.trashed, self.meanwhile, self.notes = [], lambda path: None, {}
        forget = trash.forget

        def noted(key):
            # What the notes said, for a test about the app closing before they went.
            if (at := trash.sent_note(key)).exists():
                self.notes[at] = at.read_text()
            forget(key)
        for what, value in (("media.helper.stream", self.trash), ("media.helper.build", lambda: None), ("media.importer.check_space", lambda size: None), ("media.trash.forget", noted), ("media.away.LATE", 0)):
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

    def link(self, *votes):
        """Photos in a folder of the owner that the trip reads where they are, each with a sidecar, and the first with a JPEG too."""
        self.folder = self.root.resolve() / "pictures"
        for what, value in (("media.system.on_own_disk", lambda p: "drive" not in Path(p).parts), ("media.linked.in_package", mock.Mock(return_value=False))):
            p = mock.patch(what, value)
            p.start()
            self.addCleanup(p.stop)
        for i in range(len(votes)):
            write_nef(self.folder / f"L{i}.NEF", 20 + i, when=datetime(2026, 6, 1, 10 + i))
            (self.folder / f"L{i}.xmp").write_text(f"sidecar {i}")
        write_jpeg(self.folder / "L0.JPG", 20, when=datetime(2026, 6, 1, 10))
        self.bring_in(Source.FOLDER, self.folder, managed=False)
        rows = list(self.trip.media.filter(managed=False).order_by("path"))
        choices.save(self.owner, {m.id: choices.read_change({"choice": c}) for m, c in zip(rows, votes) if c})
        self.trip.refresh_from_db()
        self.assertEqual(finish.finish(self.trip, quiet)["problems"], [])
        self.trip.refresh_from_db()
        return rows

    def agreed(self, a, m):
        """What the owner says yes to for one photo."""
        key = f"photo:{m.id}"
        return {key: away.check(self.trip, quiet, a, True)[1][key]}

    def there(self):
        """{name: contents} of the owner's own folder."""
        return {p.name: p.read_bytes() for p in self.folder.iterdir()}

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
        self.assertEqual(archive.overview(self.trip)["archives"][0]["away"], {"files": 5, "bytes": sum(len(before[n]) for n in gone), "lost": 0, "without": [], "needed": True})
        # Nothing's left to do, and doing it again does nothing.
        self.assertEqual(self.remove(a)["removed"], 0)
        times = {r.path: r.changed for r in self.trip.away.all()}
        out = away.bring_back(self.trip, quiet, a)
        self.assertEqual((out["back"], out["problems"], self.here(), Away.objects.count()), (5, [], before, 0))
        self.assertEqual({p: os.stat(p).st_mtime_ns for p in times}, times)
        self.nothing_lost(before)
        self.assertEqual(self.disk.files(), there)
        # The drive has all of it, so nothing has to be archived again.
        self.assertEqual(next(d["left"] for d in archive.overview(self.trip)["drives"] if not d["why"]), {"album": 0, "originals": 0})
        # It's as if nothing happened: finishing knows its own files again.
        self.assertEqual(finish.finish(self.trip, quiet)["problems"], [])
        self.assertEqual(len([n for n in self.here() if n.startswith("Album")]), 2)

    def test_never_without_an_archive_of_the_originals(self):
        a = self.archive(originals=False)
        with self.assertRaisesRegex(UserError, "originals first"):
            away.check(self.trip, quiet, a)
        with self.assertRaisesRegex(UserError, "originals first"):
            away.remove(self.trip, quiet, a, {"photo:1": {}})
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

    def test_one_that_cannot_be_opened_stays(self):
        """It's archived, but the copy on the drive may be just as bad, and nobody could tell which of the two to keep."""
        m = self.trip.media.get(filename="DSC_0001.NEF")
        a = self.archive()
        agreed = away.check(self.trip, quiet, a)[1]
        self.trip.media.filter(id=m.id).update(error="Damaged")
        out, now = away.check(self.trip, quiet, a)
        self.assertIn("can't be opened", self.why(out, m.filename))
        self.assertNotIn(f"photo:{m.id}", now)
        # Also if it was found out after the owner said yes.
        self.assertIn(f"photo:{m.id}", agreed)
        self.remove(a, agreed)
        self.assertTrue(self.trashed)
        self.assertNotIn(m.path, self.trashed)
        self.assertTrue(Path(m.path).exists())

    def test_an_original_that_was_changed_stays_and_archiving_again_is_no_way_around_it(self):
        m = self.trip.media.get(filename="DSC_0001.NEF")
        p = Path(m.path)
        p.write_bytes(p.read_bytes()[:-1] + b"x")
        a = archive.archive(self.trip, quiet, self.id_of(), "Trip archive", True)["archive"]
        out, agreed = away.check(self.trip, quiet, a)
        self.assertNotIn(f"photo:{m.id}", agreed)
        self.assertIn("isn't the file that was imported anymore", self.why(out, m.filename))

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
        source = Source.objects.create(trip=other, kind=Source.FOLDER, label="Linked", location=str(self.root / "elsewhere"), managed=False)
        Media.objects.create(trip=other, source=source, managed=False, filename="DSC_0001.NEF", path=str(originals / "DSC_0001.NEF"), sha256="x")
        out = self.remove(a)
        self.assertNotIn(str(originals / "DSC_0001.NEF"), self.trashed)
        self.assertEqual(out["removed"], 4)
        self.assertIn("Porto uses DSC_0001.NEF", self.why(self.check(a)[0], "DSC_0001.NEF"))

    def test_linked_files_stay_unless_they_are_included(self):
        Media.objects.filter(filename="DSC_0001.NEF").update(managed=False)
        a = self.archive()
        out, keys = self.check(a)
        self.assertIn("weren't included", self.why(out, "DSC_0001.NEF"))
        m = Media.objects.get(filename="DSC_0001.NEF")
        self.remove(a, {**keys, f"photo:{m.id}": {m.path: m.sha256}})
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

    def test_never_two_copies_on_one_disk(self):
        """The trips' folder, one inside it or a single file becomes a link to the drive, before archiving or after it was checked."""
        m, base = self.trip.media.get(filename="DSC_0001.NEF"), files.photo_dir(self.trip)

        def linked(p, to):
            shutil.move(p, to)
            p.symlink_to(to)

            def back():
                p.unlink()
                shutil.move(to, p)
            return back
        d = next(d for d in system.externals() if d["path"] == str(self.disk.at))
        for p in (settings.PHOTO_TRIPS, base, base / "Originals", Path(m.path)):
            with self.subTest(p=p.name):
                back = linked(p, self.disk.at / "Moved")
                try:
                    self.assertIn("still be in one place", drives.why_not(self.trip, d, system.externals()))
                finally:
                    back()
        self.assertEqual(drives.why_not(self.trip, d, system.externals()), "")
        a = self.archive()
        _, keys = self.check(a)
        for p in (settings.PHOTO_TRIPS, Path(m.path)):
            with self.subTest(after=p.name):
                back = linked(p, self.disk.at / "Moved")
                try:
                    with self.assertRaisesRegex(UserError, "still be in one place"):
                        away.remove(self.trip, quiet, a, keys)
                    # Each file is asked about as well, right before it goes.
                    with mock.patch.object(drives, "why_not", return_value=""):
                        out = away.remove(self.trip, quiet, a, {f"photo:{m.id}": keys[f"photo:{m.id}"]})
                    self.assertEqual((out["removed"], self.trashed), (0, []))
                finally:
                    back()
        # In between reading both copies and moving the file.
        real = away.Comparing.unchanged

        def late(look, unit, found):
            back = linked(settings.PHOTO_TRIPS, self.disk.at / "Moved")
            try:
                return real(look, unit, found)
            finally:
                back()
        with mock.patch.object(away.Comparing, "unchanged", late):
            self.assertEqual((away.remove(self.trip, quiet, a, keys)["removed"], self.trashed), (0, []))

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

    def test_an_app_that_had_it_open_saves_it_after_it_went(self):
        """What it saved is only in the Trash then, and the drive has the version before. So all of it comes back, also when the app closed in between."""
        a, base = self.archive(), files.photo_dir(self.trip)
        for name, closed in itertools.product(("Album/DSC_0001.jpg", "Originals/DSC_0000.JPG"), (False, True)):
            with self.subTest(name=name, closed=closed):
                _, keys = self.check(a)
                keys, before, held = {k: v for k, v in keys.items() if str(base / name) in v}, self.here(), []

                def opens(path):
                    if path.endswith(name):
                        held.append(open(path, "r+b"))

                def save():
                    with held.pop() as f:
                        f.write(b"edited")
                self.meanwhile = opens
                if closed:
                    away.remove(self.trip, quiet, a, keys)
                    # As if it had closed before it looked again.
                    self.assertTrue(held)
                    trash.sent_note("x").parent.mkdir(exist_ok=True)
                    for at, note in self.notes.items():
                        at.write_text(note)
                    save()
                    worker.recover()
                    self.assertIn("saved it", tell.unseen(self.trip)[-1]["problem"])
                else:
                    late = threading.Timer(.1, save)
                    with mock.patch.object(away, "LATE", .5):
                        late.start()
                        out = away.remove(self.trip, quiet, a, keys)
                    self.assertEqual(out["removed"], 0)
                    self.assertIn("saved it", self.why(out, Path(name).name))
                self.meanwhile = lambda path: None
                now = self.here()
                self.assertEqual(now[name][:6], b"edited")
                self.assertEqual({k: v for k, v in now.items() if k != name}, {k: v for k, v in before.items() if k != name})
                self.assertFalse(self.trip.away.exists())
                self.assertEqual(self.trip.media.filter(state=Media.AWAY).count(), 0)
                (base / name).write_bytes(before[name])
                self.assertFalse(list(trash.sent_note("x").parent.glob("away-*")))
                archive.archive(self.trip, quiet, self.id_of(None), "Trip archive", True)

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
        # Only one of its files went, so that one is back, and the owner hears so until they've seen it.
        self.assertEqual((self.trip.media.get(filename="DSC_0000.NEF").state, self.trip.away.filter(media__filename="DSC_0000.NEF").exclude(copy__role="album").count()), (Media.ACTIVE, 0))
        self.assertIn("all of it is back", tell.unseen(self.trip)[0]["problem"])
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
        for act in (lambda: finish.finish(self.trip, quiet), lambda: undo.undo_last(self.trip), lambda: google.upload(self.trip, quiet, client=object()), lambda: google.verify(self.trip, client=object()),
                    lambda: away.needed(self.trip.media.filter(state=Media.AWAY).first()), lambda: looks.stored_frames(self.trip.media.filter(state=Media.AWAY).first())):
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
        self.assertIn("only on Old photos", camera.lock(self.trip))
        with self.assertRaisesRegex(UserError, "only on Old photos"):
            camera.unlocked(self.trip)
        m = self.trip.media.get(filename="DSC_0001.NEF")
        self.assertFalse(camera.on_mac(m))
        # Also not through a link to the drive.
        Path(m.path).symlink_to(self.disk.at / HOME / "Originals/DSC_0001.NEF")
        self.assertFalse(camera.on_mac(m))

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
            # The owner hears that they aren't copies on this Mac.
            self.assertEqual((out["on_drive"], out["duplicates"]), ({"count": 2, "name": "Old photos"}, 0 if place == self.card else 3))

    def again(self, **more):
        return importer.run(self.trip.sources.get(kind=Source.CARD), quiet, **more)

    def test_from_the_card_instead_of_a_drive_that_is_lost(self):
        before, a = self.here(), self.archive()
        self.remove(a)
        self.assertIsNone(away.offered(self.trip))
        self.disk.pull_out()
        (self.card / "DCIM/DSC_0002.NEF").write_bytes((self.card / "DCIM/DSC_0002.NEF").read_bytes() + b"another photo")
        write_nef(self.card / "DCIM/NEW.NEF", 70, when=datetime(2026, 6, 1))
        self.assertEqual(self.ask(action="instead").status_code, 400)
        source = self.trip.sources.get(kind=Source.CARD)
        self.assertEqual(self.client.post(f"/api/trips/{self.trip.id}/import", json.dumps({"again": source.id}), content_type="application/json").status_code, 200)
        self.assertEqual(self.imported().result["on_drive"]["count"], 2)
        count = self.trip.media.count()
        self.assertEqual(self.client.get(f"/api/trips/{self.trip.id}/archive").json()["offered"], {"source": source.id, "label": "Test"})
        self.assertEqual(self.ask(action="instead").status_code, 200)
        job = self.imported()
        self.assertEqual((job.result["restored"], job.result["added"], self.trip.media.count()), (2, 0, count))
        # Its originals are the very same again, with the file next to one of them. What was in Album is only made again, so nobody needs the drive for it.
        self.assertEqual({n: b for n, b in self.here().items() if n.startswith("Originals") and "NEW" not in n and n in before}, {n: b for n, b in before.items() if n.startswith("Originals")})
        self.assertFalse(self.trip.away.exists() or self.trip.media.filter(state=Media.AWAY).exists())
        self.assertIsNone(away.offered(self.trip))
        # Until it is, uploading would take those photos out of the album in Google.
        self.trip.refresh_from_db()
        self.assertEqual((self.trip.finished_at, self.trip.album_verified_at), (None, None))
        with self.assertRaisesRegex(UserError, "Finish the trip"):
            google.upload(self.trip, quiet)
        self.assertEqual(finish.finish(self.trip, quiet)["problems"], [])
        self.assertEqual({n: b for n, b in self.here().items() if n in before}, before)
        self.disk.plug_in()
        self.asked_again()

    def test_the_drive_is_lost_for_good(self):
        """Photos from the card, finishing, undoing and finishing again, uploading and then freeing the card, all without the drive."""
        for p in (mock.patch("media.google.send", FakeGoogle()), mock.patch("media.google.time.sleep")):
            p.start()
            self.addCleanup(p.stop)
        google.store("google-app.json", {"client_id": "id", "client_secret": "s"})
        google.store("google-login.json", {"refresh_token": "r"})
        album = lambda: {n: b for n, b in self.here().items() if not n.startswith("Originals") and b != b"edited"}  # noqa: E731
        edited = files.photo_dir(self.trip) / "Album/DSC_0001.jpg"
        before = album()
        edited.write_bytes(b"edited")
        a = self.archive()
        self.remove(a)
        self.disk.pull_out()
        self.again(away=True)
        # The one that was edited can't be made again, so the owner has to say that it's lost. Until then the page still shows what's on the drive.
        self.trip.refresh_from_db()
        self.assertTrue(self.trip.finished_at)
        with self.assertRaisesRegex(UserError, "1 file of this trip is only on"):
            finish.finish(self.trip, quiet)
        mine, = self.client.get(f"/api/trips/{self.trip.id}/archive").json()["archives"]
        self.assertEqual((mine["connected"], mine["away"]["lost"], mine["away"]["files"]), (False, 1, 2))
        self.assertEqual(self.ask(action="without", archive=a).status_code, 200)
        self.trip.refresh_from_db()
        self.assertEqual((self.trip.finished_at, self.trip.away.count()), (None, 0))
        for step in (finish.finish, None, finish.finish):
            self.trip.refresh_from_db()
            out = step(self.trip, quiet) if step else undo.undo_last(self.trip)
            self.assertEqual((out.get("problems", []), self.trip.away.count()), ([], 0))
            self.assertEqual({n for n in album() if n.startswith("Album")}, {n for n in before if n.startswith("Album")} if step else set())
        self.vote(["share", "album", "reject", "album", "album"])
        self.trip.refresh_from_db()
        finish.finish(self.trip, quiet)
        self.trip.refresh_from_db()
        self.assertEqual(google.upload(self.trip, quiet)["problems"], [])
        self.trip.refresh_from_db()
        found = camera.check(self.trip, quiet)
        ids = [int(i) for i in found["files"]]
        self.assertGreaterEqual(len(ids), 3)
        camera.erase(self.trip, found["files"], quiet)
        self.assertEqual(self.trip.media.filter(id__in=ids, source_deleted_at=None).count(), 0)
        self.disk.plug_in()
        self.asked_again()

    def test_a_lost_drive_has_files_that_stood_next_to_photos(self):
        """The card never had Lightroom's note, and a JPEG isn't on it anymore. Nothing waits for them once their photos are here, and they aren't forgotten."""
        for p in (mock.patch("media.google.send", FakeGoogle()), mock.patch("media.google.time.sleep")):
            p.start()
            self.addCleanup(p.stop)
        google.store("google-app.json", {"client_id": "id", "client_secret": "s"})
        google.store("google-login.json", {"refresh_token": "r"})
        originals = files.photo_dir(self.trip) / "Originals"
        note, jpeg = originals / "DSC_0001.xmp", originals / "DSC_0000.JPG"
        note.write_text("<edits/>")
        was = {p: p.read_bytes() for p in (note, jpeg)}
        a = self.archive()
        self.remove(a)
        self.disk.pull_out()
        (self.card / "DCIM/DSC_0000.JPG").unlink()
        self.again(away=True)

        def listed():
            mine, = self.client.get(f"/api/trips/{self.trip.id}/archive").json()["archives"]
            return {p["file"] for p in mine["away"]["without"]}, mine["away"]["lost"], mine["away"]["needed"]
        self.vote(["share", "album", "reject", "album", "album"])
        for step in (finish.finish, None, finish.finish):
            self.trip.refresh_from_db()
            out = step(self.trip, quiet) if step else undo.undo_last(self.trip)
            self.assertEqual(out.get("problems", []), [])
            self.assertEqual(set(self.trip.away.values_list("path", flat=True)), {str(note), str(jpeg)})
            self.assertEqual(listed(), ({note.name, jpeg.name}, 2, False))
        self.trip.refresh_from_db()
        self.assertEqual(google.upload(self.trip, quiet)["problems"], [])
        self.trip.refresh_from_db()
        self.assertEqual(camera.lock(self.trip), "")
        raw = self.trip.media.get(filename="DSC_0001.NEF")
        found = camera.check(self.trip, quiet)
        self.assertIn(raw.id, found["ids"])
        camera.erase(self.trip, found["files"], quiet)
        raw.refresh_from_db()
        self.assertTrue(raw.source_deleted_at)
        # The drive turns up after all.
        self.disk.plug_in()
        self.asked_again()
        self.assertEqual(listed()[1], 0)
        out = away.bring_back(self.trip, quiet, a)
        self.assertEqual((out["back"], out["problems"], self.trip.away.count()), (2, [], 0))
        self.assertEqual({p: p.read_bytes() for p in was}, was)

    def test_going_on_without_a_file_that_stood_next_to_a_photo(self):
        """Because the drive is lost, or because what's on it is damaged."""
        note = files.photo_dir(self.trip) / "Originals/DSC_0001.xmp"
        note.write_text("<edits/>")
        a = self.archive()
        self.remove(a)
        there = self.disk.at / HOME / "Originals/DSC_0001.xmp"
        there.write_text("damaged")
        # While its photo is away too, there's nothing to go on without.
        self.assertEqual(away.lost(self.trip.archives.get(), False).count(), 0)
        self.assertEqual(self.ask(action="back", archive=a).status_code, 200)
        job = self.work()
        self.assertEqual([p["file"] for p in job.result["problems"]], [note.name])
        self.assertEqual([r.path for r in away.lost(self.trip.archives.get(), True)], [str(note)])
        self.assertEqual(self.ask(action="without", archive=a).status_code, 200)
        self.assertEqual((self.trip.away.count(), there.read_text()), (0, "damaged"))
        self.trip.refresh_from_db()
        self.assertTrue(self.trip.finished_at)

    def test_the_drive_is_lost_and_the_card_has_only_some(self):
        """Then the rest is still offered, until the owner says No to it."""
        a = self.archive()
        self.remove(a)
        self.disk.pull_out()
        (self.card / "DCIM/DSC_0001.NEF").unlink()
        self.assertEqual(self.again(away=True)["restored"], 1)
        self.trip.refresh_from_db()
        self.assertTrue(self.trip.finished_at)
        with self.assertRaisesRegex(UserError, "of this trip are only on"):
            finish.finish(self.trip, quiet)
        self.vote(["share", "reject", "reject", "album"])
        self.assertEqual(finish.finish(self.trip, quiet)["problems"], [])
        self.assertEqual({r.media.filename for r in self.trip.away.all()}, {"DSC_0001.NEF"})
        self.disk.plug_in()
        self.asked_again()

    def test_a_copy_in_album_is_only_let_go_with_its_original_here(self):
        a = self.archive()
        self.remove(a)
        self.disk.pull_out()
        self.again(away=True)
        self.disk.plug_in()
        self.asked_again()
        # As after a phone sent one: it's here, but its row stayed.
        m = self.trip.media.get(filename="DSC_0001.NEF")
        row = Away.objects.create(trip=self.trip, media=m, gone=True, path=str(files.photo_dir(self.trip) / "Album/DSC_0001.jpg"), changed=1, copy=Archived.objects.get(archive=a, role="album", path__endswith="DSC_0001.jpg"))
        self.assertEqual(away.made_again(self.trip), [row.id])
        Path(m.path).rename(self.root / "aside.NEF")
        self.assertEqual(away.made_again(self.trip), [])
        with self.assertRaisesRegex(UserError, "1 file of this trip"):
            finish.finish(self.trip, quiet)
        (self.root / "aside.NEF").rename(m.path)
        self.assertEqual((finish.finish(self.trip, quiet)["problems"], self.trip.away.count()), ([], 0))

    def imported(self):
        """The last import, once it's done."""
        for _ in range(5):
            job = self.trip.jobs.filter(kind="import").latest("id")
            if job.state == Job.DONE:
                break
            self.work()
        return job

    def test_only_the_very_same_comes_from_the_card(self):
        a, m = self.archive(), self.trip.media.get(filename="DSC_0001.NEF")
        self.remove(a)
        p = Path(m.origin)
        st, data = p.stat(), bytearray(p.read_bytes())
        data[len(data) // 2] ^= 1
        p.write_bytes(data)
        os.utime(p, ns=(st.st_atime_ns, st.st_mtime_ns))
        out = self.again(away=True)
        self.assertEqual((out["restored"], out["added"], out["on_drive"]["count"]), (1, 0, 1))
        self.assertEqual((self.trip.media.get(id=m.id).state, self.trip.away.filter(path=m.path).count(), Path(m.path).exists()), (Media.AWAY, 1, False))

    def test_a_phone_sends_one_that_only_a_drive_has(self):
        before, a = self.here(), self.archive()
        self.remove(a)
        m = self.trip.media.get(filename="DSC_0001.NEF")
        data, key, phone = Path(m.origin).read_bytes(), fingerprint(m.origin), sources.get(Source.PHONE)
        offer = [{"id": key, "name": m.filename, "size": len(data)}]
        self.assertEqual(phone.offer(self.trip, "Phone", offer)["files"][key]["state"], "")
        phone.receive(self.trip, "Phone", key, 0, files.hashlib.sha256(data).hexdigest(), data)
        self.assertEqual(importer.run(Source.objects.get(kind=Source.PHONE), quiet)["restored"], 1)
        self.assertEqual(phone.offer(self.trip, "Phone", offer)["files"][key]["state"], "there")
        self.assertEqual((Path(m.path).read_bytes(), self.trip.media.get(id=m.id).state, self.trip.away.filter(path=m.path).count()), (data, Media.ACTIVE, 0))
        self.assertEqual(away.bring_back(self.trip, quiet, a)["problems"], [])
        self.assertEqual(self.here(), before)

    def test_a_sidecar_that_was_edited_while_its_photo_is_away(self):
        note = self.card / "DCIM/DSC_0001.xmp"
        note.write_text("first")
        self.bring_in()
        finish.finish(self.trip, quiet)
        self.trip.refresh_from_db()
        a = self.archive()
        self.remove(a)
        self.assertEqual(self.again()["problems"], [])
        note.write_text("the owner's edits")
        (self.card / "DCIM/DSC_0000.xmp").write_text("new")
        said = {p["file"]: p["problem"] for p in self.again()["problems"]}
        self.assertIn("another version than the one on Old photos", said["DSC_0001.xmp"])
        self.assertIn("only on a drive now", said["DSC_0000.xmp"])
        # Also when the photo comes from the card: the drive's version isn't forgotten.
        self.assertIn("DSC_0001.xmp", [p["file"] for p in self.again(away=True)["problems"]])
        self.assertTrue(self.trip.away.filter(path__endswith="DSC_0001.xmp").exists())
        away.bring_back(self.trip, quiet, a)
        self.assertEqual((files.originals_dir(self.trip, "photo") / "DSC_0001.xmp").read_text(), "first")

    def ask(self, **body):
        return self.client.post(f"/api/trips/{self.trip.id}/archive", json.dumps(body), content_type="application/json")

    def work(self):
        call_command("worker", once=True)
        return self.trip.jobs.order_by("-id").first()

    def test_notes_that_lightroom_wrote_after_the_import(self):
        """They go along, and one the drive doesn't have keeps its photo here."""
        note = files.originals_dir(self.trip, "photo") / "DSC_0000.xmp"
        note.write_text("<edits/>")
        first, a = self.here(), self.archive()
        self.assertEqual(self.disk.files()[f"{HOME}/Originals/DSC_0000.xmp"], b"<edits/>")
        _, keys = self.check(a)
        note.write_text("<more edits/>")
        other = note.with_name("DSC_0001.NEF.xmp")

        def writes(look, unit, found, real=away.Comparing.unchanged):
            # Lightroom saves one between reading and moving.
            if unit.name == "DSC_0001.NEF":
                other.write_text("<new/>")
            return real(look, unit, found)
        with mock.patch.object(away.Comparing, "unchanged", writes):
            out = away.remove(self.trip, quiet, a, keys)
        here = self.here()
        self.assertTrue({"Originals/DSC_0000.NEF", "Originals/DSC_0000.JPG", "Originals/DSC_0000.xmp", "Originals/DSC_0001.NEF", "Originals/DSC_0001.NEF.xmp"} <= here.keys(), out)
        # Once the drive has them, everything goes and comes back.
        before, a = {**first, **self.here()}, self.archive()
        self.assertEqual(self.remove(a)["problems"], [])
        self.assertFalse(note.exists() or other.exists())
        self.assertEqual(away.bring_back(self.trip, quiet, a)["problems"], [])
        self.assertEqual(self.here(), before)

    def test_other_files_are_named(self):
        base = files.photo_dir(self.trip)
        self.assertEqual(archive.overview(self.trip)["others"], [])
        (base / "Album/DSC_0001-Edit.psd").write_bytes(b"8BPS layers")
        (base / "Originals/Exports").mkdir()
        write_jpeg(base / "Originals/Exports/a.jpg", 7)
        share = next((base / "Share/Feed").iterdir())
        share.write_bytes(b"edited")
        os.utime(share, (time.time() + 60,) * 2)
        (base / ".hidden").write_text("?")
        a = self.archive()
        names = {"Album/DSC_0001-Edit.psd", "Originals/Exports/a.jpg", f"Share/Feed/{share.name}"}
        self.assertEqual({p["file"] for p in archive.overview(self.trip)["others"]}, names)
        self.assertTrue(names <= {p["file"] for p in self.check(a)[0]["problems"]})
        self.assertFalse([p for p in self.disk.files() if "Edit" in p or "Exports" in p])

    def test_an_edited_album_photo_whose_copy_went_bad(self):
        album = files.photo_dir(self.trip) / "Album"
        (album / "DSC_0001.jpg").write_bytes(b"the owner's edit")
        a = self.archive()
        self.remove(a)
        for name in ("DSC_0000.jpg", "DSC_0001.jpg"):
            (self.disk.at / HOME / "Album" / name).write_bytes(b"damaged")
        self.ask(action="back", archive=a)
        self.assertEqual(self.work().result["problems"][0]["file"], "DSC_0000.jpg")
        # The one the app made can be made again, and the edited one can't.
        self.assertEqual([Path(p).name for p in self.trip.away.values_list("path", flat=True)], ["DSC_0001.jpg"])
        self.assertEqual(self.client.get(f"/api/trips/{self.trip.id}/archive").json()["archives"][0]["away"]["lost"], 1)
        with self.assertRaisesRegex(UserError, "only on Old photos"):
            finish.finish(self.trip, quiet)
        self.assertEqual(self.ask(action="without", archive=a).status_code, 200)
        self.assertEqual((self.trip.away.count(), finish.finish(self.trip, quiet)["album"]), (0, 2))

    def test_a_camera_has_them_too(self):
        """The helper passes over what was imported, and says so. When asked for them, it hands those over and nothing else is kept."""
        camera = {f"DCIM/DSC_{n}.NEF": write_nef(self.root / "camera" / f"DSC_{n}.NEF", 50 + n, when=datetime(2026, 5, 3, 10, n)) for n in (1, 2)}
        given = []

        def stream(command, device, folder, lines=()):
            known = {tuple(line.split("\t")[:2]) for line in lines}
            for key, p in camera.items():
                size = p.stat().st_size
                if (str(size), key) in known:
                    yield {"skipped": key, "size": size}
                    continue
                given.append(p.name)
                to = Path(shutil.copy(p, folder))
                yield {"key": key, "name": p.name, "size": size, "path": str(to), "created": datetime(2026, 5, 3, 10).timestamp()}

        def add(**more):
            given.clear()
            source, _ = Source.objects.get_or_create(trip=self.trip, kind=Source.CAMERA, location="camera-1", defaults={"label": "D5600"})
            with mock.patch("media.helper.stream", stream):
                return importer.run(source, quiet, **more)
        self.assertEqual(add()["added"], 2)
        # What getting them ready finds. A camera's photo is known by when it was taken once its copy isn't here.
        self.trip.media.filter(source__kind=Source.CAMERA).update(taken_at=datetime(2026, 5, 3, 10), analyzed=True)
        m = self.trip.media.get(filename="DSC_1.NEF", origin="DCIM/DSC_1.NEF")
        choices.save(self.owner, {m.id: choices.read_change({"choice": "album"})})
        finish.finish(self.trip, quiet)
        self.trip.refresh_from_db()
        a = self.archive()
        self.remove(a)
        count = self.trip.media.count()
        self.assertEqual((add()["on_drive"], given), ({"count": 1, "name": "Old photos"}, []))
        out = add(away=True)
        self.assertEqual((out["restored"], out["added"], self.trip.media.count()), (1, 0, count))
        m.refresh_from_db()
        self.assertEqual((m.state, Path(m.path).read_bytes()), (Media.ACTIVE, camera["DCIM/DSC_1.NEF"].read_bytes()))

    def test_copies_of_a_no_whose_original_is_only_on_the_drive(self):
        """They go once its original was read there and is good. Until then they're kept, but not in Share."""
        m, share = self.trip.media.get(filename="DSC_0000.NEF"), files.photo_dir(self.trip) / "Share"
        a = self.archive()
        yes = self.check(a)[1]
        away.remove(self.trip, quiet, a, {k: v for k, v in yes.items() if k in (f"photo:{m.id}", "album:Album/DSC_0000.jpg")})
        there, original = self.disk.at / HOME / "Originals/DSC_0000.NEF", None
        kept = files.photo_dir(self.trip) / "Kept copies"
        made = {files.hash_file(p) for p in share.rglob("*") if p.is_file()}
        self.assertEqual(len(made), 2)
        self.vote(["reject", "album", "reject", "maybe"])
        self.disk.pull_out()
        out = finish.finish(self.trip, quiet)
        self.disk.plug_in()
        self.asked_again()
        self.assertEqual(([p for p in share.rglob("*") if p.is_file()], {files.hash_file(p) for p in kept.iterdir()}), ([], made))
        self.assertEqual([p["file"] for p in out["problems"]], [m.filename])
        original = there.read_bytes()
        there.write_bytes(b"\0" * len(original))
        self.trip.refresh_from_db()
        self.assertEqual((finish.finish(self.trip, quiet)["problems"], len(list(kept.iterdir()))), ([], 2))
        there.write_bytes(original)
        self.trip.refresh_from_db()
        self.assertEqual((finish.finish(self.trip, quiet)["problems"], kept.exists()), ([], False))

    def test_notes_that_can_be_about_another_photo_stay(self):
        """DSC_0001.JPG isn't the NEF's: it's another photo with its name, and nobody picked it. The note next to them doesn't say whose it is."""
        base = files.originals_dir(self.trip, "photo")
        write_jpeg(base / "DSC_0001.JPG", 77, when=datetime(2026, 5, 2, 9))
        note, own = base / "DSC_0001.xmp", base / "DSC_0000.xmp"
        note.write_text("<edits/>")
        own.write_text("<more/>")
        a = self.archive()
        out, keys = self.check(a)
        self.assertIn("another photo there has the same name", self.why(out, note.name))
        self.assertEqual(self.remove(a)["problems"], [])
        self.assertEqual({p.name for p in base.glob("DSC_000[01].*")}, {"DSC_0001.JPG", "DSC_0001.xmp"})
        # But the drive has it, because the photo there may need it.
        there = self.disk.files()
        self.assertEqual((there[f"{HOME}/Originals/DSC_0001.xmp"], there[f"{HOME}/Originals/DSC_0000.xmp"]), (b"<edits/>", b"<more/>"))
        away.bring_back(self.trip, quiet, a)
        self.assertEqual((note.read_text(), own.read_text()), ("<edits/>", "<more/>"))

    def test_an_older_version_of_an_album_photo_has_its_place(self):
        photo = files.photo_dir(self.trip) / "Album/DSC_0001.jpg"
        photo.write_bytes(b"the newer edit")
        a = self.archive()
        self.remove(a)
        photo.write_bytes(b"the older edit")
        out = away.bring_back(self.trip, quiet, a)
        self.assertEqual((photo.read_bytes(), self.trip.away.get().path), (b"the older edit", str(photo)))
        self.assertIn("Move the other one somewhere else first", out["problems"][0]["problem"])
        photo.rename(self.root / "older.jpg")
        self.assertEqual((away.bring_back(self.trip, quiet, a)["problems"], photo.read_bytes()), ([], b"the newer edit"))

    def test_another_file_has_the_name_when_the_app_starts_again(self):
        """It closed right after a photo went to the Trash."""
        a, m = self.archive(), self.trip.media.get(filename="DSC_0001.NEF")
        key, was = f"photo:{m.id}", Path(m.path).read_bytes()

        def dies(command, *args, lines=()):
            list(self.trash(command, *args, lines=lines))
            raise Closed
            yield
        with mock.patch("media.helper.stream", dies), self.assertRaises(Closed):
            away.remove(self.trip, quiet, a, {key: self.check(a)[1][key]})
        Path(m.path).write_bytes(b"something else")
        worker.recover()
        m.refresh_from_db()
        self.assertEqual((m.state, self.trip.away.filter(gone=True).count()), (Media.AWAY, 1))
        out = away.bring_back(self.trip, quiet, a)
        m.refresh_from_db()
        self.assertEqual((out["back"], out["problems"], Path(m.path).read_bytes(), m.state), (1, [], was, Media.ACTIVE))
        self.assertEqual((files.originals_dir(self.trip, "photo") / "DSC_0001.NEF").read_bytes(), b"something else")

    def test_edited_after_the_app_closed_and_before_the_helper_heard(self):
        """Nothing ever left, so nothing is away, whichever file it was. An app can save in the file itself, or put a new one in its place."""
        base = files.photo_dir(self.trip)
        note = base / "Originals/DSC_0001.xmp"
        note.write_text("<edits/>")
        a = self.archive()
        keys = self.check(a)[1]

        def dies(*args, **k):
            raise Closed
            yield
        raw = self.trip.media.get(filename="DSC_0001.NEF")
        for key, path, new in (("album:Album/DSC_0001.jpg", base / "Album/DSC_0001.jpg", False), ("album:Album/DSC_0000.jpg", base / "Album/DSC_0000.jpg", True),
                               (f"photo:{raw.id}", note, False), (f"photo:{raw.id}", note, True), (f"photo:{raw.id}", Path(raw.path), False)):
            with self.subTest(file=path.name, new=new):
                was = path.read_bytes()
                with mock.patch("media.helper.stream", dies), self.assertRaises(Closed):
                    away.remove(self.trip, quiet, a, {key: keys[key]})
                self.assertTrue(self.trip.away.exists())
                if new:
                    (self.root / "new").write_bytes(b"the owner's edit")
                    os.replace(self.root / "new", path)
                else:
                    path.write_bytes(b"the owner's edit")
                worker.recover()
                raw.refresh_from_db()
                self.assertEqual((self.trip.away.count(), raw.state, path.read_bytes()), (0, Media.ACTIVE, b"the owner's edit"))
                path.write_bytes(was)

    def test_nothing_hidden_is_left_when_the_app_closes_while_bringing_back(self):
        a = self.archive()
        self.remove(a, self.check(a)[1])
        album = files.photo_dir(self.trip) / "Album"
        # Another file that's hidden isn't the app's to remove.
        (album / ".note.part").write_bytes(b"mine")
        with mock.patch.object(files, "give_free_name", side_effect=Closed), mock.patch.object(Path, "unlink"), self.assertRaises(Closed):
            away.bring_back(self.trip, quiet, a)
        left = {p.name for p in files.photo_dir(self.trip).rglob(".*.part")}
        self.assertEqual(len(left), 2)
        away.recover(self.trip)
        self.assertEqual({p.name for p in files.photo_dir(self.trip).rglob(".*.part")}, {".note.part"})
        out = away.bring_back(self.trip, quiet, a)
        self.assertEqual((out["back"], out["problems"]), (5, []))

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
        # Their copies in Album are the last ones, so those stay, but not where they'd be uploaded.
        self.assertEqual({n for n in self.here() if n.startswith("Album")}, {f"Album/DSC_000{n}.jpg" for n in (3, 4)})
        self.assertTrue({f"Kept copies/DSC_000{n}.jpg" for n in (0, 1)} <= self.here().keys())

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


class LinkedTest(AwayCase):
    """Originals in a folder the trip is linked to. They're the owner's own files, so everything here is about what must stay."""

    def test_only_when_the_owner_includes_them(self):
        kept, no, open_ = self.link("album", "reject", None)
        before, a = self.there(), self.archive()
        out, keys = self.check(a)
        self.assertIn("weren't included", self.why(out, "L0.NEF"))
        self.assertEqual((out["places"], f"photo:{kept.id}" in keys), ([], False))
        away.remove(self.trip, quiet, a, keys)
        self.assertEqual(self.there(), before)
        out, keys = away.check(self.trip, quiet, a, True)
        size = sum(len(before[n]) for n in ("L0.NEF", "L0.JPG", "L0.xmp"))
        self.assertEqual((list(keys), out["files"], out["places"]), ([f"photo:{kept.id}"], 3, [{"folder": str(self.folder), "synced": "", "files": 3, "size": size}]))
        self.assertEqual((self.why(out, "L1.NEF") != "", self.why(out, "L2.NEF") != ""), (True, True))
        self.assertEqual(self.there(), before)
        out = away.remove(self.trip, quiet, a, keys)
        self.assertEqual((out["removed"], out["problems"]), (3, []))
        # Only what the owner kept, with what belongs to it. A reject has a rule of its own.
        self.assertEqual(before.keys() - self.there().keys(), {"L0.NEF", "L0.JPG", "L0.xmp"})
        kept.refresh_from_db()
        self.assertEqual(kept.state, Media.AWAY)
        times = {r.path: r.changed for r in self.trip.away.filter(media=kept)}
        out = away.bring_back(self.trip, quiet, a)
        kept.refresh_from_db()
        self.assertEqual((out["problems"], self.there(), kept.state, self.trip.away.count()), ([], before, Media.ACTIVE, 0))
        self.assertEqual({p: os.stat(p).st_mtime_ns for p in times}, times)
        self.assertFalse((settings.DATA_DIR / "back").exists())

    def test_a_live_photo_goes_whole(self):
        kept, clip = self.link("album", None)
        Media.objects.filter(id=clip.id).update(still=kept)
        finish.finish(self.trip, quiet)
        self.trip.refresh_from_db()
        a, before = self.archive(), self.there()
        out, keys = away.check(self.trip, quiet, a, True)
        key = f"photo:{kept.id}"
        self.assertEqual((len(keys[key]), out["files"] >= 5), (5, True))
        # Its clip changed, so the photo stays too.
        (self.folder / "L1.NEF").write_bytes(b"other")
        self.assertIn("L1.NEF was changed", self.why(away.remove(self.trip, quiet, a, keys), "L0.NEF"))
        self.assertNotIn(kept.path, self.trashed)
        self.assertEqual(self.there().keys(), before.keys())
        (self.folder / "L1.NEF").write_bytes(before["L1.NEF"])
        self.assertEqual(away.remove(self.trip, quiet, a, {key: keys[key]})["problems"], [])
        self.assertEqual(self.there(), {})

    def test_what_has_to_stay_where_it_is(self):
        kept, = self.link("album")
        a, key = self.archive(), f"photo:{kept.id}"
        yes = self.agreed(a, kept)
        other = Trip.objects.create(name="Porto")
        sidecar, at, beside = self.folder / "L0.xmp", Path(kept.path), kept.beside

        def on_another_disk():
            p = mock.patch("media.system.on_own_disk", lambda p: False)
            p.start()
            return p.stop

        def in_a_library():
            p = mock.patch("media.linked.in_package", mock.Mock(return_value=True, cache_clear=lambda: None))
            p.start()
            return p.stop

        def behind_a_link():
            self.folder.rename(self.root / "moved")
            self.folder.symlink_to(self.root / "moved")
            return lambda: (self.folder.unlink(), (self.root / "moved").rename(self.folder))

        def a_link_itself():
            at.rename(self.root / "x.NEF")
            at.symlink_to(self.root / "x.NEF")
            return lambda: (at.unlink(), (self.root / "x.NEF").rename(at))

        def another_trip_reads_the_folder():
            s = Source.objects.create(trip=other, kind=Source.FOLDER, managed=False, location=str(self.folder.parent), label="all")
            return s.delete

        def another_trip_uses_it():
            s = Source.objects.create(trip=other, kind=Source.FOLDER, managed=False, location=str(self.root / "else"), label="all")
            Media.objects.create(trip=other, source=s, managed=False, filename="b", path=str(at), sha256="b")
            return s.delete

        def another_photo_has_its_sidecar():
            m = Media.objects.create(trip=self.trip, source=kept.source, managed=False, filename="b", path=str(sidecar), sha256="b")
            return m.delete

        def its_sidecar_changed():
            was = sidecar.read_bytes()
            sidecar.write_bytes(b"edited")
            return lambda: sidecar.write_bytes(was)

        def its_sidecar_is_gone():
            was = sidecar.read_bytes()
            sidecar.unlink()
            return lambda: sidecar.write_bytes(was)

        def nobody_noted_its_sidecar():
            Media.objects.filter(id=kept.id).update(beside={k: v for k, v in beside.items() if k != ".xmp"})
            return lambda: Media.objects.filter(id=kept.id).update(beside=beside)
        for case in (on_another_disk, in_a_library, behind_a_link, a_link_itself, another_trip_reads_the_folder, another_trip_uses_it, another_photo_has_its_sidecar, its_sidecar_changed, its_sidecar_is_gone, nobody_noted_its_sidecar):
            with self.subTest(case=case.__name__):
                back, before = case(), None
                before = self.there()
                out, keys = away.check(self.trip, quiet, a, True)
                self.assertNotIn(key, keys)
                self.assertNotEqual(self.why(out, "L0.NEF"), "")
                # Also if it was fine when the owner said yes.
                out = away.remove(self.trip, quiet, a, yes)
                self.assertEqual((out["removed"], self.there(), self.trashed, self.trip.away.count()), (0, before, [], 0))
                back()
        self.assertEqual(away.remove(self.trip, quiet, a, yes)["removed"], 3)

    def test_asked_again_right_before_it_moves(self):
        kept, = self.link("album")
        a, before, real, other = self.archive(), self.there(), choices.decided, Trip.objects.create(name="Porto")

        def meanwhile(trip):
            # Comes after both copies were read.
            if not other.sources.exists() and trip.away.exists():
                Source.objects.create(trip=other, kind=Source.FOLDER, managed=False, location=str(self.folder), label="all")
            return real(trip)
        with mock.patch.object(choices, "decided", meanwhile):
            out = away.remove(self.trip, quiet, a, self.agreed(a, kept))
        self.assertEqual((other.sources.count(), out["removed"], self.there(), self.trashed, self.trip.away.count()), (1, 0, before, [], 0))
        self.assertIn("changed just now", self.why(out, "L0.NEF"))

    def test_all_of_a_photo_comes_back_if_one_file_cannot_go(self):
        kept, = self.link("album")
        a, before = self.archive(), self.there()

        def stuck(command, *args, lines=()):
            yield from self.trash(command, lines=lines[:1])
            yield {"key": lines[1], "error": "It's locked"}
        with mock.patch("media.helper.stream", stuck):
            out = away.remove(self.trip, quiet, a, self.agreed(a, kept))
        self.assertEqual((out["removed"], self.why(out, "L0.NEF"), self.there(), self.trip.away.count()), (0, "L0.xmp: It's locked. All of it stays.", before, 0))

    def test_back_into_the_folder_of_the_owner(self):
        kept, = self.link("album")
        a, before = self.archive(), self.there()
        away.remove(self.trip, quiet, a, self.agreed(a, kept))
        # Something else has a name by now, also a hidden one that looks like the app's.
        (self.folder / "L0.NEF").write_bytes(b"new")
        (self.folder / ".L0.NEF.part").write_bytes(b"theirs")
        self.assertEqual(away.bring_back(self.trip, quiet, a)["problems"], [])
        self.assertEqual(self.there(), {**before, "L0.NEF": b"new", ".L0.NEF.part": b"theirs", "L0-2.NEF": before["L0.NEF"]})
        kept.refresh_from_db()
        self.assertEqual((Path(kept.path).name, kept.state), ("L0-2.NEF", Media.ACTIVE))

    def test_the_folder_is_a_link_or_gone(self):
        kept, = self.link("album")
        a, before, moved = self.archive(), self.there(), self.root.resolve() / "moved"
        away.remove(self.trip, quiet, a, self.agreed(a, kept))
        self.folder.rename(moved)
        self.folder.symlink_to(moved)
        out = away.bring_back(self.trip, quiet, a)
        self.assertIn("is a link or on another disk", self.why(out, "L0.NEF"))
        self.assertEqual((list(moved.iterdir()), self.trip.away.count()), ([], 3))
        self.folder.unlink()
        self.assertEqual(away.bring_back(self.trip, quiet, a)["problems"], [])
        self.assertEqual(self.there(), before)

    def test_put_back_by_hand_or_just_before_the_app_closed(self):
        kept, = self.link("album")
        a, before = self.archive(), self.there()
        away.remove(self.trip, quiet, a, self.agreed(a, kept))
        with mock.patch.object(away, "returned", mock.Mock(side_effect=Closed)), self.assertRaises(Closed):
            away.bring_back(self.trip, quiet, a)
        self.assertEqual(self.trip.away.count(), 3)
        for n, path in enumerate(self.trashed):
            if not Path(path).exists():
                os.rename(self.bin / f"{n}-{Path(path).name}", path)
        worker.recover()
        kept.refresh_from_db()
        self.assertEqual((self.there(), kept.state, self.trip.away.count()), (before, Media.ACTIVE, 0))

    def test_never_on_linux(self):
        kept, = self.link("album")
        a, before = self.archive(), self.there()
        with mock.patch("media.system.on_own_disk", linux.on_own_disk):
            self.assertEqual(away.check(self.trip, quiet, a, True)[1], away.check(self.trip, quiet, a)[1])
        self.assertEqual(self.there(), before)


class ArrangedTest(AwayCase):
    """Share, and everything else that looks at photos, while the originals are only on a drive."""

    def gone(self):
        a = self.archive()
        self.assertEqual(self.remove(a)["problems"], [])
        return a

    def test_arranging_goes_on_and_finishing_waits(self):
        a, trip = self.gone(), self.trip
        m = trip.media.get(filename="DSC_0000.NEF")
        self.assertEqual(m.state, Media.AWAY)
        share, before = {n: b for n, b in self.here().items() if n.startswith("Share/")}, self.here()
        self.assertTrue(share)
        made = arrange.as_json(trip)
        self.assertEqual(made["posts"], [[m.id]])
        arrange.crop(trip, m.id, arrange.FEED, {"x": .3, "y": .4, "z": 2, "o": m.orientation})
        self.assertTrue(arrange.changed(trip))
        self.assertEqual((finish.for_instagram(trip)["photos"], finish.for_instagram(trip)["changed"]), (1, 1))
        for run in (lambda: finish.finish(trip, quiet), lambda: undo.undo_last(trip)):
            with self.assertRaisesRegex(UserError, "Connect it, then bring the photos back"):
                run()
            self.assertEqual(self.here(), before)
        self.assertEqual(away.bring_back(trip, quiet, a)["problems"], [])
        self.assertEqual(finish.finish(trip, quiet)["problems"], [])
        now = self.here()
        self.assertNotEqual({n: now.get(n) for n in share if "Feed" in n}, {n: b for n, b in share.items() if "Feed" in n})
        self.assertFalse(arrange.changed(trip))

    def test_every_page_still_opens(self):
        self.gone()
        m = self.trip.media.get(filename="DSC_0000.NEF")
        for page in ("", "/media", "/instagram", "/share", "/space", "/parts", "/collections", "/search", "/journey", "/archive"):
            with self.subTest(page=page):
                self.assertEqual(self.client.get(f"/api/trips/{self.trip.id}{page}").status_code, 200)

    def test_a_video(self):
        """What wasn't made or looked up yet can't be, and nothing tries to open a file that isn't there."""
        self.gone()
        m = self.trip.media.get(filename="DSC_0000.NEF")
        Media.objects.filter(id=m.id).update(kind=Media.VIDEO, facts=None, log=None)
        m.refresh_from_db()
        with mock.patch("media.video.about", side_effect=AssertionError), mock.patch("media.video.share", side_effect=AssertionError), mock.patch("media.formats.video_look", side_effect=AssertionError):
            self.assertIsNone(making.hdr_view(m))
            self.assertEqual((looks.log_of(m), finish.for_instagram(self.trip)["clips"]), ("", []))
            with self.assertRaisesRegex(UserError, "only on Old photos"):
                making.facts_of(m)
            # One that was made before still shows.
            out = analysis.folder(m.id) / "hdr.mov"
            out.write_bytes(b"made before")
            self.assertEqual(making.hdr_view(m), out)


class LastMomentTest(AwayCase):
    """What the owner said yes to is exact, also when files change right while they move."""

    def raw(self, name="DSC_0001.NEF"):
        return files.photo_dir(self.trip) / "Originals" / name

    def swapping(self, path, new):
        """Someone puts another file at its name after the last look, when the helper already has the list."""
        def meanwhile(p):
            if new.exists():
                os.rename(path, self.root / "aside")
                os.rename(new, path)
        self.meanwhile = meanwhile

    def test_another_file_at_its_name(self):
        for linked in (False, True):
            with self.subTest(linked=linked):
                self.trip.away.all().delete()
                m = self.link("album")[0] if linked else self.trip.media.get(filename="DSC_0001.NEF")
                a, path = self.archive(), Path(m.path)
                yes, new = self.agreed(a, m), write_nef(self.root / "new.NEF", 77)
                was, theirs, moves = path.read_bytes(), new.read_bytes(), len(self.trashed)
                self.swapping(path, new)
                out = away.remove(self.trip, quiet, a, yes)
                self.assertEqual((out["removed"], path.read_bytes(), (self.root / "aside").read_bytes()), (0, theirs, was))
                self.assertGreater(len(self.trashed), moves)
                self.assertIn("Another file had this name", self.why(out, m.filename))
                self.assertEqual((self.trip.away.count(), list(self.bin.iterdir())), (0, []))
                m.refresh_from_db()
                self.assertEqual((m.state, all(Path(c).exists() for c in m.companions)), (Media.ACTIVE, True))
                os.replace(self.root / "aside", path)

    def test_the_second_file_changes_while_the_first_moves(self):
        m = self.link("album")[0]
        a, before = self.archive(), self.there()
        yes, sidecar = self.agreed(a, m), self.folder / "L0.xmp"

        def edit(path):
            if path == m.path:
                sidecar.write_bytes(b"edited just now")
        self.meanwhile = edit
        out = away.remove(self.trip, quiet, a, yes)
        self.assertEqual((out["removed"], self.there(), self.trip.away.count()), (0, {**before, "L0.xmp": b"edited just now"}, 0))

    def test_its_name_is_taken_before_it_can_come_back(self):
        m, a = self.trip.media.get(filename="DSC_0001.NEF"), self.archive()
        yes, path = self.agreed(a, m), Path(m.path)
        was = path.read_bytes()

        def failing(command, *args, lines=()):
            yield from self.trash(command, lines=lines)
            path.write_bytes(b"newer")
            yield {"key": str(path), "error": "It broke"}
        with mock.patch("media.helper.stream", failing):
            out = away.remove(self.trip, quiet, a, yes)
        self.assertIn("DSC_0001.NEF is in the Trash. Put it back from there.", self.why(out, m.filename))
        self.assertEqual((path.read_bytes(), [p.read_bytes() for p in self.bin.iterdir()], self.trip.away.count()), (b"newer", [was], 1))

    def test_the_helper_knows_exactly_which_file_is_meant(self):
        m = self.link("album")[0]
        a, asked = self.archive(), []
        yes = self.agreed(a, m)

        def helper(command, looks, lines=()):
            asked.append((json.loads(looks), {p: [(st := os.lstat(p)).st_ino, st.st_size, st.st_mtime_ns] for p in lines}))
            # Like the real one, when another file had the name: it's back already.
            yield {"key": lines[0], "error": "Another file had this name by then, so it was put back"}
            yield from self.trash(command, looks, lines=lines[1:])
        before = self.there()
        with mock.patch("media.helper.stream", helper):
            out = away.remove(self.trip, quiet, a, yes)
        self.assertEqual(len(asked[0][0]), 3)
        self.assertEqual(*asked[0])
        self.assertEqual((out["removed"], self.there(), self.trip.away.count(), list(self.bin.iterdir())), (0, before, 0, []))
        self.assertIn("so it was put back. All of it stays.", self.why(out, m.filename))

    def test_a_yes_never_covers_what_came_later(self):
        m = self.link("album")[0]
        a, extra = self.archive(), self.folder / "L0.JPG"
        extra.rename(self.root / "L0.JPG")
        Media.objects.filter(id=m.id).update(companions=[c for c in m.companions if not c.endswith("JPG")])
        yes = self.agreed(a, m)
        self.assertEqual(len(yes[f"photo:{m.id}"]), 2)
        # Its JPEG comes in, and is archived too. Everything about it is fine, but the owner never saw it.
        (self.root / "L0.JPG").rename(extra)
        self.bring_in(Source.FOLDER, self.folder, managed=False)
        self.archive()
        before = self.there()
        out = away.remove(self.trip, quiet, a, yes)
        self.assertEqual((out["removed"], self.there(), self.trashed), (0, before, []))
        self.assertIn("Check again", self.why(out, "L0.NEF"))
        self.assertEqual(away.remove(self.trip, quiet, a, self.agreed(a, m))["removed"], 3)

    def test_a_yes_never_covers_other_contents(self):
        a, p = self.archive(), files.photo_dir(self.trip) / "Album/DSC_0001.jpg"
        _, keys = self.check(a)
        p.write_bytes(b"edited")
        self.archive()
        out = away.remove(self.trip, quiet, a, keys)
        self.assertEqual((p.read_bytes(), "Check again" in self.why(out, p.name)), (b"edited", True))

    def test_every_folder_is_listed(self):
        """What belongs to a photo can be in another folder than the photo itself."""
        m, other = self.link("album")[0], self.root.resolve() / "other"
        (self.folder / "L0.JPG").unlink()
        Media.objects.filter(id=m.id).update(companions=[c for c in m.companions if not c.endswith("JPG")])
        other.mkdir()
        shutil.copy2(m.path, other)
        jpeg = write_jpeg(other / "L0.JPG", 20, when=datetime(2026, 6, 1, 10))
        self.bring_in(Source.FOLDER, other, managed=False)
        m.refresh_from_db()
        self.assertIn(str(jpeg), m.companions)
        out, _ = away.check(self.trip, quiet, self.archive(), True)
        self.assertEqual([(p["folder"], p["files"]) for p in out["places"]], [(str(self.folder), 2), (str(other), 1)])

    def test_a_folder_that_any_trip_reads_stays(self):
        """Also this trip's own, and also when what's in it was left out as a duplicate, so no photo says that it's used."""
        a = self.archive()
        _, keys = self.check(a)
        for trip in (self.trip, Trip.objects.create(name="Porto")):
            with self.subTest(trip=trip.name):
                s = Source.objects.create(trip=trip, kind=Source.FOLDER, managed=False, location=str(files.photo_dir(self.trip) / "Album"), label="Album")
                before = self.here()
                out = away.remove(self.trip, quiet, a, {k: v for k, v in keys.items() if k.startswith("album:")})
                self.assertEqual((out["removed"], self.here()), (0, before))
                self.assertIn(f"in a folder that {trip.name} is linked to", self.why(out, "DSC_0001.jpg"))
                s.delete()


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

    def test_linked_originals_need_a_yes_of_their_own(self):
        self.link("album")
        a = self.archive()
        for said, there in (({}, 0), ({"linked": "yes"}, 0), ({"linked": True}, 1)):
            self.ask(action="remove", archive=a, **said)
            self.assertEqual(len(self.work().result["places"]), there)



class RandomTest(AwayCase):
    """Everything that can happen, in any order. A few seconds by default: SORTER_RANDOM=60 runs it for a minute, and SORTER_SEED repeats one."""
    # Where the app can close, right before or right after.
    POINTS = [(files, "give_name"), (files, "sync_folder"), (away, "settle"), (away, "states"), (away, "returned"), (away, "to_trash"), (archive.Copying, "record"), (undo, "remove_made"), (folders, "tidy")]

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
        self.link("album", "share", "reject")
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
                here = self.sums()
                if self.disk.device:
                    now = self.disk.files()
                    self.assertEqual({p: files.hashlib.sha256(now.get(p, b"")).hexdigest() for p in there}, there)
                    there = {p: files.hashlib.sha256(b).hexdigest() for p, b in now.items() if "/.trip-sorter-" not in p}
                self.assertEqual(originals - here - set(there.values()), set())
                for m in self.trip.media.all():
                    self.assertEqual(m.state == Media.AWAY, not Path(m.path).exists(), f"{m.filename} is {m.state}")
                # Only another version of an album photo can have the name of one that's away.
                self.assertEqual([r.path for r in self.trip.away.all() if os.path.lexists(r.path) and (r.copy.role != "album" or files.hash_file(r.path) == r.copy.sha256)], [])
        # In the end everything can come back, once an older version that has its place in Album is out of the way.
        for r in self.trip.away.filter(copy__role="album"):
            Path(r.path).unlink(missing_ok=True)
        if not self.disk.device:
            self.disk.plug_in()
        self.assertEqual(away.bring_back(self.trip, quiet, self.trip.archives.get().id)["problems"], [])
        self.assertEqual(originals - self.sums(), set())
        self.assertFalse(self.trip.media.filter(state=Media.AWAY).exists())
        print(f"\n{sum(done.values())} random steps with seed {seed}: {dict(sorted(done.items()))}")

    def sums(self):
        return {files.hashlib.sha256(b).hexdigest() for b in [*self.here().values(), *self.there().values()]}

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
            run = {"archive": lambda: archive.archive(self.trip, quiet, self.trip.archives.get().drive, "Trip archive", True), "check": lambda: away.check(self.trip, quiet, a, dice.random() < .5), "finish": lambda: finish.finish(self.trip, quiet),
                   "remove": lambda: away.remove(self.trip, quiet, a, away.check(self.trip, quiet, a, dice.random() < .7)[1]), "back": lambda: away.bring_back(self.trip, quiet, a)}[act]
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
