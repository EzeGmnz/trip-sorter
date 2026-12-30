"""The power goes, and the disk forgets what the Mac hadn't made it write yet.

On APFS a rename waits in the Mac's memory for some seconds, and fsync doesn't change that, also not on its folder. What SQLite saves can be on the disk before
that, because it writes over an earlier part of its log. So after a power cut the database can know of a move that never happened. Here that's always so:
everything that was saved stays, and every move since the last `system.settle` is taken back. `test_whole_life.py` does it with a real disk image."""
import os
from contextlib import contextmanager
from pathlib import Path
from unittest import mock

from django.db import connection

from media import away, files, finish, trash, undo
from media.management.commands import worker
from media.models import Media, Source, Vote

from .base import SorterTest, quiet, write_jpeg, write_nef
from .test_away import AwayCase


class PowerCut(BaseException):
    """Nothing after this happens."""


class Forgetful:
    """The disk."""

    def __init__(self, test):
        self.moves, self.left, self.off, self.limbo = [], None, False, test.root / "limbo"
        # How many of the moves it forgets, or nothing for all: the disk can have got halfway.
        self.only = None
        self.limbo.mkdir()
        real, unlink = files.system.rename_new, Path.unlink

        def rename_new(src, dst):
            self.alive()
            real(src, dst)
            self.moves.append((str(src), str(dst)))

        def gone(path, missing_ok=False):
            self.alive()
            if path.is_file() and self.limbo not in path.parents:
                kept = self.limbo / str(len(list(self.limbo.iterdir())))
                os.link(path, kept)
                self.moves.append((str(path), str(kept)))
            unlink(path, missing_ok=missing_ok)
        for what, value in (("media.system.rename_new", rename_new), ("media.system.settle", lambda f: self.moves.clear()), ("media.system.in_order", lambda f: self.moves.clear()), ("pathlib.Path.unlink", gone)):
            p = mock.patch(what, value)
            p.start()
            test.addCleanup(p.stop)

    def alive(self):
        if self.off:
            raise PowerCut

    def saved(self, execute, sql, params, many, context):
        """Each time something is saved, the power can go right after it."""
        write = sql.startswith(("INSERT", "UPDATE", "DELETE", "RELEASE"))
        if write:
            self.alive()
        out = execute(sql, params, many, context)
        if write and self.left is not None:
            self.left -= 1
            if not self.left:
                self.off = True
                raise PowerCut
        return out

    @contextmanager
    def cut(self, at):
        """The power goes after the nth thing that's saved in here. Says if it did."""
        self.moves.clear()
        self.left, went = at, []
        try:
            with connection.execute_wrapper(self.saved):
                yield went
        except PowerCut:
            went.append(True)
        finally:
            self.left, self.off = None, False
            connection.needs_rollback = False
        if went:
            for src, dst in reversed(self.moves[-self.only:] if self.only else self.moves):
                Path(src).parent.mkdir(parents=True, exist_ok=True)
                os.rename(dst, src)
        self.moves.clear()


def every(disk, run):
    """Calls `run` with 1, 2, 3 and so on until the power didn't go anymore, for a disk that forgets all it can and one that forgets the last move. Returns how
    often it went."""
    for disk.only in (None, 1):
        at = 1
        while run(at):
            at += 1
    return at - 1


class PowerTest(SorterTest):
    def setUp(self):
        super().setUp()
        self.disk, self.bin = Forgetful(self), self.root / "bin"
        self.bin.mkdir()
        write_nef(self.card / "DCIM/DSC_1.NEF", 1)
        write_jpeg(self.card / "DCIM/DSC_1.JPG", 1)
        write_jpeg(self.card / "DCIM/DSC_2.JPG", 2)
        self.bring_in()
        self.m, self.other = self.trip.media.get(filename="DSC_1.NEF"), self.trip.media.get(filename="DSC_2.JPG")
        folder = files.originals_dir(self.trip, Media.VIDEO)
        folder.mkdir(parents=True)
        (folder / "DSC_1.MOV").write_bytes(b"the clip")
        self.clip = Media.objects.create(trip=self.trip, source=self.m.source, kind=Media.VIDEO, filename="DSC_1.MOV", path=str(folder / "DSC_1.MOV"), size=8,
                                         sha256=files.hash_file(folder / "DSC_1.MOV"), still=self.m, analyzed=True)
        self.choose("reject", "album")
        self.meanwhile, self.fails = lambda path: None, set()
        for what, value in (("media.helper.stream", self.trash), ("media.helper.build", lambda: None)):
            p = mock.patch(what, value)
            p.start()
            self.addCleanup(p.stop)

    def trash(self, command, *args, lines=()):
        for path in lines:
            self.meanwhile(path)
            if Path(path).name in self.fails:
                yield {"key": path, "error": "It's locked"}
                continue
            to = self.bin / Path(path).name
            os.rename(path, to)
            self.disk.moves.append((path, str(to)))
            yield {"trashed": path, "to": str(to)}

    def choose(self, *choices):
        for m, c in zip((self.m, self.other), choices):
            Vote.objects.update_or_create(person=self.owner, media=m, defaults={"choice": c})

    def finish(self):
        self.trip.refresh_from_db()
        return finish.finish(self.trip, quiet)

    def undo(self):
        self.trip.refresh_from_db()
        return undo.undo_last(self.trip)

    def known(self):
        """Every photo is where the app says and whole. Halfway back from Rejects its clip can still be there, but both are in the Trash or neither."""
        for m in self.trip.media.all():
            if m.state == Media.TRASHED:
                self.assertEqual(files.hash_file(self.bin / Path(m.path).name), m.sha256)
                self.assertFalse(Path(m.path).exists(), m.path)
                continue
            self.assertTrue(Path(m.path).exists(), f"{m.path} is {m.state}, and it's in {[str(p.parent) for p in self.root.rglob(m.filename)]}")
            self.assertEqual(files.hash_file(m.path), m.sha256)
            for c in m.companions:
                self.assertEqual(files.hash_file(c), m.beside[Path(c).suffix.lower()]["sha"])
        self.m.refresh_from_db()
        self.clip.refresh_from_db()
        self.assertEqual(self.m.state == Media.TRASHED, self.clip.state == Media.TRASHED)

    def album(self):
        return sorted(p.name for p in (files.photo_dir(self.trip) / "Album").glob("*"))

    def test_while_finishing(self):
        def run(at):
            with self.subTest(at=at, only=self.disk.only):
                self.choose("reject", "album")
                self.finish()
                with self.disk.cut(at) as went:
                    self.finish()
                worker.recover()
                self.known()
                self.choose("album", "reject")
                self.assertEqual(self.finish()["problems"], [])
                self.known()
                self.assertEqual((self.m.state, self.album()), (Media.ACTIVE, ["DSC_1.jpg"]))
                return went
        self.assertGreater(every(self.disk, run), 10)

    def test_while_undoing(self):
        def run(at):
            with self.subTest(at=at, only=self.disk.only):
                self.choose("reject", "album")
                self.finish()
                with self.disk.cut(at) as went:
                    self.undo()
                worker.recover()
                self.known()
                self.choose("album", "reject")
                self.assertEqual(self.finish()["problems"], [])
                self.known()
                self.assertEqual(self.album(), ["DSC_1.jpg"])
                self.undo()
                self.assertEqual(self.album(), [])
                return went
        self.assertGreater(every(self.disk, run), 5)

    def trashing(self, at, before=lambda: None, act=None):
        """Finish with a reject, cut the power while it goes to the Trash, and see that all of it went or none of it."""
        with self.subTest(at=at, only=self.disk.only):
            self.choose("reject", "album")
            self.assertEqual(self.finish()["problems"], [])
            before()
            with self.disk.cut(at) as went:
                (act or (lambda: trash.trash_rejects(self.trip)))()
            self.meanwhile, self.fails = lambda path: None, set()
            worker.recover()
            self.known()
            kept = Vote.objects.get(media=self.m).choice != "reject"
            self.assertFalse(kept and list(self.bin.iterdir()), "Something of a photo that's kept is in the Trash")
            if self.m.state == Media.TRASHED:
                for m in (self.m, self.clip):
                    for p in (m.path, *m.companions):
                        os.rename(self.bin / Path(p).name, p)
                    m.state = Media.REJECTED
                    m.save()
            self.undo()
            self.known()
            return went

    def test_while_rejects_go_to_the_trash(self):
        self.assertGreater(every(self.disk, self.trashing), 2)

    def test_while_a_photo_comes_back_because_its_clip_could_not_go(self):
        def fails():
            self.fails = {"DSC_1.MOV"}
        self.assertGreater(every(self.disk, lambda at: self.trashing(at, fails)), 2)

    def test_while_a_photo_that_was_chosen_comes_back_after_an_interruption(self):
        """The app closed when all of it was in the Trash, and someone chose the photo before it was opened again."""
        def closed():
            with mock.patch("media.trash.is_other", mock.Mock(side_effect=[False, False, PowerCut])), self.assertRaises(PowerCut):
                trash.trash_rejects(self.trip)
            self.assertEqual(len(list(self.bin.iterdir())), 3)
            self.choose("album", "album")
        self.assertGreater(every(self.disk, lambda at: self.trashing(at, closed, lambda: trash.recover(self.trip))), 1)

    def test_while_importing(self):
        n = iter(range(10, 100))

        def run(at):
            with self.subTest(at=at, only=self.disk.only):
                i = next(n)
                write_nef(self.card / f"DCIM/DSC_{i}.NEF", i)
                write_jpeg(self.card / f"DCIM/DSC_{i}.JPG", i)
                with self.disk.cut(at) as went:
                    self.bring_in(analyze=False)
                worker.recover()
                self.known()
                self.bring_in()
                self.assertTrue(self.trip.media.filter(filename=f"DSC_{i}.NEF").exists())
                self.known()
                return went
        self.assertGreater(every(self.disk, run), 1)


class FoundAgainTest(PowerTest):
    """What an older version left after a power cut: the last finish is undone, the photo is still in Rejects, and the app thinks it's back in Originals."""
    test_while_finishing = test_while_undoing = test_while_rejects_go_to_the_trash = test_while_importing = None
    test_while_a_photo_comes_back_because_its_clip_could_not_go = test_while_a_photo_that_was_chosen_comes_back_after_an_interruption = None

    def setUp(self):
        super().setUp()
        self.finish()
        self.undo()
        self.moved = {}
        for m in (self.m, self.clip):
            m.refresh_from_db()
            for p in map(Path, (m.path, *m.companions)):
                self.moved[p] = files.rejects_dir(self.trip, m.kind) / p.name
        for old, new in self.moved.items():
            new.parent.mkdir(exist_ok=True)
            os.rename(old, new)

    def paths(self):
        out = {}
        for m in self.trip.media.filter(id__in=[self.m.id, self.clip.id]):
            out |= {Path(p).name: Path(p).parent.name for p in (m.path, *m.companions)}
        return out

    def lost(self):
        worker.recover()
        self.assertEqual(self.paths(), {"DSC_1.NEF": "Originals", "DSC_1.JPG": "Originals", "DSC_1.MOV": "Media"})

    def test_when_the_app_starts(self):
        worker.recover()
        self.known()
        self.assertEqual(set(self.paths().values()), {"Rejects"})
        # Nothing goes to the Trash before the folders are made again.
        self.trip.refresh_from_db()
        self.assertEqual((self.m.state, trash.trash_rejects(self.trip)["trashed"]), (Media.ACTIVE, 0))
        self.choose("album", "reject")
        self.assertEqual(self.finish()["problems"], [])
        self.known()
        self.assertEqual((self.album(), Path(self.m.path).parent.name), (["DSC_1.jpg"], "Originals"))

    def test_when_the_trip_is_finished(self):
        self.choose("album", "album")
        self.assertEqual(self.finish()["problems"], [])
        self.known()
        self.assertEqual(set(self.paths().values()), {"Originals", "Media"})

    def test_whatever_it_is_called(self):
        for new in self.moved.values():
            os.rename(new, new.with_name(f"other{new.suffix}"))
        worker.recover()
        self.known()

    def test_never_something_else_with_its_name(self):
        for new in self.moved.values():
            data = new.read_bytes()
            new.write_bytes(data[:-1] + bytes([data[-1] ^ 1]))
        self.lost()

    def test_never_a_file_that_something_else_uses(self):
        other = type(self.trip).objects.create(name="Porto")
        source = Source.objects.create(trip=other, kind=Source.FOLDER, managed=False, location="x", label="x")
        for m, p in ((self.m, self.moved[Path(self.m.path)]), (self.clip, self.moved[Path(self.clip.path)])):
            Media.objects.create(trip=other, source=source, kind=m.kind, managed=False, filename=p.name, path=str(p), size=m.size, sha256=m.sha256)
        jpeg = self.moved[Path(self.m.companions[0])]
        kept = self.root / "elsewhere"
        os.rename(jpeg, kept)
        jpeg.symlink_to(kept)
        self.lost()
        self.assertTrue(all(os.path.lexists(p) for p in self.moved.values()))


class DrivePowerTest(AwayCase):
    """The same while photos go from the Mac to a drive's keeping, and back."""

    def setUp(self):
        super().setUp()
        self.disk_here = Forgetful(self)
        self.a = self.archive()
        self.keys = self.check(self.a)[1]
        self.before = self.here()

    def trash(self, command, *args, lines=()):
        for out in super().trash(command, *args, lines=lines):
            self.disk_here.moves.append((out["trashed"], out["to"]))
            yield out

    def cut(self, at, act):
        self.trashed = [p for p in self.trashed if not Path(p).exists()]
        with self.disk_here.cut(at) as went:
            act()
        self.meanwhile = lambda path: None
        worker.recover()
        self.nothing_lost(self.before)
        return went

    def test_while_they_go(self):
        def run(at):
            with self.subTest(at=at, only=self.disk_here.only):
                went = self.cut(at, lambda: away.remove(self.trip, quiet, self.a, self.keys))
                away.bring_back(self.trip, quiet, self.a)
                self.assertEqual(self.here(), self.before)
                return went
        self.assertGreater(every(self.disk_here, run), 5)

    def test_while_they_come_back_from_the_trash(self):
        """The JPEG next to a RAW can't go, so the RAW comes back."""
        def refuse(path):
            if path.endswith("DSC_0000.JPG"):
                raise OSError("It's locked")

        def refuses(command, *args, lines=()):
            for path in lines:
                try:
                    yield from self.trash(command, *args, lines=[path])
                except OSError:
                    yield {"key": path, "error": "It's locked"}

        def run(at):
            with self.subTest(at=at, only=self.disk_here.only), mock.patch("media.helper.stream", refuses):
                self.meanwhile = refuse
                went = self.cut(at, lambda: away.remove(self.trip, quiet, self.a, {k: v for k, v in self.keys.items() if any("DSC_0000.JPG" in p for p in v)}))
                self.assertEqual(self.here(), self.before)
                return went
        self.assertGreater(every(self.disk_here, run), 1)

    def test_while_they_come_back_from_the_drive(self):
        def run(at):
            with self.subTest(at=at, only=self.disk_here.only):
                away.remove(self.trip, quiet, self.a, self.keys)
                went = self.cut(at, lambda: away.bring_back(self.trip, quiet, self.a))
                self.assertEqual(away.bring_back(self.trip, quiet, self.a)["problems"], [])
                self.assertEqual(self.here(), self.before)
                self.nothing_lost(self.before)
                return went
        self.assertGreater(every(self.disk_here, run), 5)
