"""What stands in the way of finishing and undoing: a file that's locked in Finder, and one that's saved at the worst moment."""
import os
import stat
import sys
from pathlib import Path
from unittest import mock, skipUnless

from media import files, finish
from media.models import Media, Source

from .base import SorterTest, quiet, write_jpeg

ON_A_MAC = skipUnless(sys.platform == "darwin", "Only a Mac locks files")


class InTheWay(SorterTest):
    def setUp(self):
        super().setUp()
        self.originals = self.photos(3, maker=write_jpeg)
        self.bring_in(Source.FOLDER)
        self.base = files.photo_dir(self.trip)
        self.addCleanup(lambda: [self.lock(p, False) for p in self.root.rglob("*") if p.is_file()] if sys.platform == "darwin" else None)

    def finish(self, *votes):
        self.vote(votes)
        self.trip.refresh_from_db()
        return finish.finish(self.trip, quiet)

    def lock(self, p, on=True):
        os.chflags(p, stat.UF_IMMUTABLE if on else 0)

    def names(self, folder="Album"):
        return sorted(p.name for p in (self.base / folder).iterdir()) if (self.base / folder).exists() else []

    def hidden(self):
        return [p.name for p in self.base.glob(".making-*/*")]


@ON_A_MAC
class LockedTest(InTheWay):
    def test_a_locked_copy_stays_and_the_rest_goes_on(self):
        self.finish("album", "reject", "album")
        a = self.base / "Album" / self.names()[0]
        self.lock(a)
        out = finish.undo_last(self.trip)
        self.assertEqual((out["kept_edited"], [p["file"] for p in out["problems"]], self.names(), self.names("Rejects"), self.hidden()), ([], [a.name], [a.name], [], []))
        self.assertIn("Unlock it there", out["problems"][0]["problem"])
        # Finishing says so as well, and still knows it as its own afterwards.
        self.assertEqual([p["file"] for p in self.finish("album", "reject", "album")["problems"]], [a.name])
        self.assertEqual((len(self.names()), self.names("Rejects")), (2, ["DSC_0001.JPG"]))
        out = self.finish("reject", "reject", "album")
        self.assertEqual(([p["file"] for p in out["problems"]], len(self.names())), ([a.name], 2))
        self.lock(a, False)
        self.assertEqual((self.finish("reject", "reject", "album")["problems"], len(self.names())), ([], 1))
        self.assertEqual((finish.undo_last(self.trip), self.names()), ({"kept_edited": []}, []))

    def test_a_locked_reject(self):
        self.finish("album", "album", "album")
        m = self.trip.media.order_by("taken_at")[1]
        self.lock(m.path)
        out = self.finish("album", "reject", "album")
        self.assertEqual(([p["file"] for p in out["problems"]], self.names("Rejects")), ([m.filename], []))
        m.refresh_from_db()
        self.assertEqual((m.state, Path(m.path).exists()), (Media.ACTIVE, True))
        self.lock(m.path, False)
        self.assertEqual((self.finish("album", "reject", "album")["problems"], self.names("Rejects")), ([], [m.filename]))
        m.refresh_from_db()
        self.lock(m.path)
        out = finish.undo_last(self.trip)
        m.refresh_from_db()
        self.assertEqual(([p["file"] for p in out["problems"]], Path(m.path).exists(), self.names()), ([m.filename], True, []))
        # It says so again while it's locked, also when it's a No once more.
        for vote in ("album", "reject"):
            out = self.finish("album", vote, "album")
            m.refresh_from_db()
            self.assertEqual(([p["file"] for p in out["problems"]], self.names("Rejects")), ([m.filename] if vote == "album" else [], [m.filename]))
        self.lock(m.path, False)
        # Unlocked, it's back with the others, with the file next to it, and undoing leaves it there.
        self.assertEqual(self.finish("album", "album", "album")["problems"], [])
        m.refresh_from_db()
        self.assertEqual((len(self.names()), Path(m.path).parent.name, Path(m.path).exists(), self.names("Rejects")), (3, "Originals", True, []))
        finish.undo_last(self.trip)
        m.refresh_from_db()
        self.assertEqual((Path(m.path).parent.name, Path(m.path).exists(), files.hash_file(m.path) == m.sha256), ("Originals", True, True))

    def test_a_reject_that_was_locked_and_is_still_a_no(self):
        self.finish("album", "reject", "album")
        m = self.trip.media.order_by("taken_at")[1]
        self.lock(m.path)
        finish.undo_last(self.trip)
        self.lock(m.path, False)
        self.assertEqual((self.finish("album", "reject", "album")["problems"], len(self.names("Rejects"))), ([], 1))
        self.assertEqual(finish.undo_last(self.trip)["kept_edited"], [])
        m.refresh_from_db()
        self.assertEqual((m.path, files.hash_file(m.path), self.names("Rejects")), (str(self.base / "Originals" / m.filename), m.sha256, []))

    def test_closed_while_an_original_comes_out_of_rejects(self):
        self.finish("album", "reject", "album")
        m = self.trip.media.order_by("taken_at")[1]
        note = Path(m.path).with_suffix(".xmp")
        note.write_text("<x/>")
        Media.objects.filter(id=m.id).update(companions=[str(note)])
        for p in (m.path, note):
            self.lock(p)
        finish.undo_last(self.trip)
        for p in (m.path, note):
            self.lock(p, False)
        real, left = files.give_name, [2]

        def closes(temp, path):
            real(temp, path)
            if Path(temp).parent.name == "Rejects":
                left[0] -= 1
                if not left[0]:
                    raise KeyboardInterrupt
        with mock.patch("media.files.give_name", closes), self.assertRaises(KeyboardInterrupt):
            self.finish("album", "album", "album")
        self.assertEqual(self.finish("album", "album", "album")["problems"], [])
        m.refresh_from_db()
        self.assertEqual(([Path(p).parent.name for p in (m.path, *m.companions)], [Path(p).exists() for p in (m.path, *m.companions)], self.names("Rejects")), (["Originals"] * 2, [True] * 2, []))

    def test_all_of_a_photo_stays_when_one_of_its_files_is_locked(self):
        m = self.trip.media.order_by("taken_at")[1]
        note = Path(m.path).with_suffix(".xmp")
        note.write_text("<x/>")
        Media.objects.filter(id=m.id).update(companions=[str(note)])
        self.lock(note)
        out = self.finish("album", "reject", "album")
        m.refresh_from_db()
        self.assertEqual(([p["file"] for p in out["problems"]], self.names("Rejects"), m.state, Path(m.path).exists()), ([note.name], [], Media.ACTIVE, True))
        self.lock(note, False)
        self.assertEqual((self.finish("album", "reject", "album")["problems"], len(self.names("Rejects"))), ([], 2))

    def test_an_edited_copy_that_is_locked_is_kept_once(self):
        self.finish("album", "album", "album")
        a = self.base / "Album" / self.names()[0]
        a.write_bytes(b"edited")
        self.lock(a)
        out = finish.finish(self.trip, quiet, "day")
        self.assertEqual([p["file"] for p in out["problems"]], [a.name])
        self.assertEqual((a.read_bytes(), len(list((self.base / "Album").rglob(a.name)))), (b"edited", 1))

    def test_the_copy_of_a_locked_original_is_not_locked(self):
        for m in self.trip.media.all():
            self.lock(m.path)
        self.finish("album", "album", "album")
        self.assertEqual([files.locks(p) for p in (self.base / "Album").iterdir()], [0, 0, 0])
        self.assertEqual({files.locks(m.path) for m in self.trip.media.all()}, {stat.UF_IMMUTABLE})
        self.assertEqual((finish.undo_last(self.trip), self.names()), ({"kept_edited": []}, []))


class WorstMomentTest(InTheWay):
    def test_saved_between_the_look_and_the_move_and_then_closed(self):
        """Nobody compared it, so it's compared before anything is removed for good."""
        for again in (lambda: finish.undo_last(self.trip), lambda: finish.finish(self.trip, quiet)):
            with self.subTest():
                self.finish("album", "album", "album")
                a, real = self.base / "Album" / self.names()[0], files.give_name

                def saved(temp, path):
                    if Path(temp) == a and ".making-" in str(path):
                        a.write_bytes(b"the owner's edit")
                        real(temp, path)
                        raise KeyboardInterrupt
                    return real(temp, path)
                with mock.patch("media.files.give_name", saved), self.assertRaises(KeyboardInterrupt):
                    finish.undo_last(self.trip)
                self.assertFalse(a.exists())
                again()
                self.assertEqual((a.read_bytes(), self.hidden()), (b"the owner's edit", []))
                a.unlink()

    def test_what_nobody_knows_is_never_removed(self):
        self.finish("album", "album", "album")
        work = self.base / finish.finishes(self.trip).first().details["making"]
        work.mkdir()
        for name in ("gone", "a" * 64, "7-post.jpg"):
            (work / name).write_bytes(b"?")
        finish.undo_last(self.trip)
        self.assertEqual({p.name for p in work.iterdir()}, {"gone", "a" * 64})
