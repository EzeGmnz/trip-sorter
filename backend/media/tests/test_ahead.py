"""Finishing draws several photos at once. What comes out, and what's safe, must not depend on that."""
import itertools
import random
import threading
import time
from pathlib import Path
from unittest import mock

from django.db.backends.utils import CursorWrapper
from django.test import SimpleTestCase

from media import ahead, files, finish, folders, formats, making, undo
from media.models import Action, Media, Trip

from .base import SorterTest, quiet
from .test_finish import FinishTest as Base


class AheadTest(SimpleTestCase):
    def go(self, work, jobs):
        a = ahead.Ahead(work, jobs)
        self.addCleanup(a.close)
        return a

    def test_only_a_few_ahead_and_only_asked_for_in_order(self):
        read, done, who = [], [], set()

        def jobs():
            for n in range(40):
                who.add(threading.current_thread())
                read.append(n)
                yield n, 1, (n,)
        a = self.go(lambda n: done.append(n) or n * 2, jobs())
        for n in range(40):
            self.assertEqual(a.take(n).result(), n * 2)
            self.assertLessEqual(len(read), n + 1 + ahead.THREADS + ahead.READY)
        self.assertEqual((sorted(done), who, a.take(99)), (list(range(40)), {threading.current_thread()}, None))

    def test_large_pictures_wait_for_room(self):
        """Also while each of them opens a photo, which has a limit of its own."""
        busy, most, lock = [], [0], threading.Lock()

        def work(pixels):
            with lock:
                busy.append(pixels)
                most[0] = max(most[0], sum(busy))
                self.assertTrue(sum(busy) <= ahead.MOST or len(busy) == 1)
            with formats.room((pixels // 1000, 1000)):
                time.sleep(.005)
            with lock:
                busy.remove(pixels)
            return pixels
        sizes = [24_000_000, 48_000_000, 12_000_000, 200_000_000, 24_000_000, 249_000_000, 249_000_000, 60_000_000] * 4
        a = self.go(work, ((n, size, (size,)) for n, size in enumerate(sizes)))
        self.assertEqual([a.take(n).result(timeout=20) for n in range(len(sizes))], sizes)
        self.assertGreaterEqual(most[0], 200_000_000)

    def test_closing_leaves_the_rest(self):
        done = []
        a = self.go(lambda n: time.sleep(.02) or done.append(n), ((n, 1, (n,)) for n in range(30)))
        a.close()
        self.assertLessEqual(len(done), ahead.THREADS)


class Killed(BaseException):
    pass


class DrawTest(SorterTest):
    names = Base.names

    def setUp(self):
        super().setUp()
        self.base = files.photo_dir(self.trip)
        for name in ("finish.FEED", "finish.STORY", "making.FEED", "making.STORY"):
            p = mock.patch(f"media.{name}", (54, 96))
            p.start()
            self.addCleanup(p.stop)

    def trip_of(self, choices):
        self.photos(len(choices))
        self.bring_in()
        self.vote(choices)

    def finish(self, by=None):
        self.trip = Trip.objects.get()
        return finish.finish(self.trip, quiet, by)

    def files(self):
        """{file: its sum} of everything the app made, without hidden files."""
        return {str(p.relative_to(self.base)): files.hash_file(p) for top in ("Album", "Share") for p in sorted((self.base / top).rglob("*")) if p.is_file() and not p.name.startswith(".")}

    def outcome(self, by):
        result, details = self.finish(by), folders.finishes(self.trip).first().details
        return self.files(), {k: details[k] for k in ("created", "moves", "names", "used", "sections")}, result, (self.base / "Review/To edit.json").read_text(), (self.base / "Review/Picks.csv").read_text()

    def test_the_same_whatever_finishes_first(self):
        self.trip_of(["share", "album", "album", "share", "reject", "album", "share", "album", "album", "share", "album", "reject"])
        Path(self.trip.media.all()[5].path).write_bytes(b"damaged since")
        real, rng = making.upright, random.Random(4)

        def late(m):
            time.sleep(rng.random() * .05)
            return real(m)
        for by in ("", "days"):
            with mock.patch("media.ahead.THREADS", 1), mock.patch("media.ahead.READY", 0):
                one = self.outcome(by)
            self.assertEqual([p["file"] for p in one[2]["problems"]], ["DSC_0005.NEF"])
            for _ in range(3):
                undo.undo_last(self.trip)
                with mock.patch("media.making.upright", late):
                    self.assertEqual(self.outcome(by), one)
            undo.undo_last(self.trip)

    def test_one_that_fails_leaves_the_others_as_they_are(self):
        self.trip_of(["share"] * 5)
        third, real = self.trip.media.all()[2], making.save_jpeg

        def full(im, m, out, place, **more):
            if m == third and "story" in out.name:
                raise OSError(28, "No space left on device")
            real(im, m, out, place, **more)
        with mock.patch("media.making.save_jpeg", full):
            result = self.finish()
        self.assertEqual(result["problems"], [{"file": third.filename, "problem": "[Errno 28] No space left on device"}])
        # What was made of it before that stays and is known, as when they were made one by one.
        self.assertEqual((len(self.names("Album")), len(self.names("Share/Feed")), len(self.names("Share/Stories")), result["share"]), (5, 5, 4, 4))
        self.assertEqual({str(self.base / f) for f in self.files()}, {c["path"] for c in folders.finishes(self.trip).first().details["created"] if "Review" not in c["path"]})

    def test_threads_never_use_the_database_or_give_names(self):
        self.trip_of(["share", "album", "album", "share", "album"])
        asked, named, execute, rename = set(), set(), CursorWrapper.execute, finish.os.rename
        give = files.give_name
        with mock.patch.object(CursorWrapper, "execute", lambda *a, **k: asked.add(threading.current_thread()) or execute(*a, **k)), \
             mock.patch("media.finish.os.rename", lambda a, b: named.add(threading.current_thread()) or rename(a, b)), \
             mock.patch("media.finish.files.give_name", lambda a, b: named.add(threading.current_thread()) or give(a, b)):
            self.assertEqual(self.finish()["problems"], [])
        self.assertEqual((asked, named), ({threading.current_thread()}, {threading.current_thread()}))

    def test_nothing_is_drawn_twice_or_for_nothing(self):
        self.trip_of(["share", "album", "share", "album", "album", "album", "album", "album", "album", "album", "album"])
        for wanted in (range(11), ()):
            with mock.patch("media.making.upright", side_effect=making.upright) as opened:
                self.finish()
            self.assertEqual(sorted(c.args[0].id for c in opened.call_args_list), [self.trip.media.all()[n].id for n in wanted])

    def test_several_are_drawn_at_once(self):
        self.trip_of(["album"] * 6)
        together, real = threading.Barrier(ahead.THREADS), making.upright
        met, came = [], itertools.count()

        def wait(m):
            # By who came and not by who met: a quick one can be back before the others have said that they did, and would wait for nobody.
            if next(came) < ahead.THREADS:
                met.append(together.wait(20))
            return real(m)
        with mock.patch("media.making.upright", wait):
            self.assertEqual(self.finish()["problems"], [])
        self.assertGreaterEqual(len(met), ahead.THREADS)

    def hidden(self):
        return [p.name for p in self.base.glob(".*")]

    def stop_at(self, step):
        """End it at one of the moments something is saved or gets a name. From then on nothing is written, as when the window closes. Says whether it got there."""
        n, main = [0], threading.current_thread()

        def once(real):
            def run(*a, **k):
                if threading.current_thread() is main:
                    n[0] += 1
                    if n[0] >= step:
                        raise Killed
                return real(*a, **k)
            return run
        patches = [mock.patch("media.finish.os.rename", once(finish.os.rename)), mock.patch("media.finish.files.give_name", once(files.give_name)), mock.patch.object(Action, "save", once(Action.save)), mock.patch.object(Media, "save", once(Media.save)),
                   mock.patch("media.undo.clear", return_value=([], []))]
        for p in patches:
            p.start()
        try:
            self.finish()
        except Killed:
            return True
        finally:
            for p in patches:
                p.stop()
        return False

    def test_stopping_at_every_step(self):
        self.stop_at_every_step()

    def test_stopping_at_every_step_while_the_log_is_put_together(self):
        """It's saved in small pieces, and as a whole again after some."""
        with mock.patch.object(Action, "MOST", 2):
            self.stop_at_every_step()

    def stop_at_every_step(self):
        self.trip_of(["share", "album", "reject", "album", "share", "reject"])
        originals = {files.hash_file(m.path) for m in self.trip.media.all()}
        self.finish()
        whole = self.files()
        undo.undo_last(self.trip)
        step = 1
        while self.stop_at(step):
            with self.subTest(step=step):
                last = folders.finishes(self.trip).filter(undone_at=None).first()
                known = {c["path"]: c["sha256"] for c in last.details["created"]} if last else {}
                # Everything that can be seen is in the log, whole.
                self.assertLessEqual({(str(self.base / f), sha) for f, sha in self.files().items()}, set(known.items()))
                moved = {new for e in last.details["moves"] for _, new in e["files"]} if last else set()
                self.assertLessEqual({str(self.base / "Rejects" / n) for n in self.names("Rejects")}, moved)
                undo.undo_last(self.trip)
                self.assertEqual((self.files(), self.names("Rejects")), ({}, []))
                self.assertEqual({files.hash_file(m.path) for m in Media.objects.all()}, originals)
            step += 1
        self.assertGreater(step, 20)
        self.assertEqual(self.files(), whole)
        # What was half made stays hidden, and goes with the next undo.
        undo.undo_last(self.trip)
        self.assertEqual(self.hidden(), [])


# Otherwise all of its tests run here once more.
del Base
