"""Undoing and finishing again never remove the last good copy of a photo."""
import os
import shutil
from pathlib import Path
from unittest import mock

from media import choices, files, finish, tell
from media.models import Media, Source

from .base import SorterTest, quiet, write_jpeg, write_nef


class LastCopyTest(SorterTest):
    def setUp(self):
        super().setUp()
        self.base = files.photo_dir(self.trip)

    def made(self, *wanted, managed=False, n=None, maker=write_jpeg):
        self.photos(n or len(wanted), maker=maker)
        self.bring_in(Source.FOLDER, managed=managed)
        self.finish(*wanted)

    def finish(self, *wanted):
        self.vote(wanted)
        self.trip.refresh_from_db()
        out = finish.finish(self.trip, quiet)
        self.trip.refresh_from_db()
        return out

    def there(self, *folders):
        """{file in Album and Share: what's in it}"""
        return {str(p.relative_to(self.base)): p.read_bytes() for f in folders or ("Album", "Share") for p in sorted((self.base / f).rglob("*")) if p.is_file()}

    def all(self):
        return list(self.trip.media.order_by("taken_at"))

    def told(self):
        return [(p["file"], p["problem"]) for p in tell.unseen(self.trip)]

    def gone(self, managed):
        self.made("album", "share", "album", managed=managed)
        before, (a, b, c) = self.there(), self.all()
        a_path, b_path = Path(a.path), Path(b.path)
        a_path.unlink(), b_path.unlink()
        out = finish.undo_last(self.trip)
        # What's made from the one that's still there goes, and nothing else.
        self.assertEqual(self.there(), {n: d for n, d in before.items() if Path(c.path).stem not in n})
        self.assertEqual((out["kept_edited"], out["last_copies"]), ([], 2))
        self.assertEqual([f for f, _ in self.told()], [a.filename, b.filename])
        self.assertIn(f"isn't in {a_path.parent} now, so the copies the app made of it stay", self.told()[0][1])

    def test_originals_in_a_linked_folder_that_are_gone(self):
        self.gone(managed=False)

    def test_imported_originals_that_are_gone(self):
        self.gone(managed=True)

    def test_a_raw(self):
        self.made("album", "album", maker=write_nef)
        a, _ = self.all()
        before = self.there()
        self.assertNotEqual(files.hash_file(self.base / "Album" / f"{Path(a.path).stem}.jpg"), a.sha256)
        Path(a.path).write_bytes(Path(a.path).read_bytes()[:-1])
        finish.undo_last(self.trip)
        self.assertEqual(self.there(), {n: d for n, d in before.items() if Path(a.path).stem in n})
        self.assertIn("isn't the file it was", self.told()[0][1])

    def test_one_that_went_bad_without_changing_size(self):
        self.made("album", "album")
        a, b = self.all()
        p, was = Path(a.path), Path(a.path).read_bytes()
        p.write_bytes(was[:-9] + b"\0" * 9)
        finish.undo_last(self.trip)
        self.assertEqual(self.there(), {f"Album/{p.stem}.jpg": was})

    def test_a_raw_that_went_bad_without_changing_size(self):
        """Its JPEG isn't the same file, so only the original itself can say that it's bad."""
        self.made("share", "share", maker=write_nef)
        a, _ = self.all()
        before = self.there()
        mine = {n: d for n, d in before.items() if Path(a.path).stem in n}
        self.assertEqual(len(mine), 3)
        Path(a.path).write_bytes(b"\0" * a.size)
        self.finish("share", "share")
        # Nothing was made again, so they still say how the original looked when they were made.
        self.assertEqual(self.there(), before)
        finish.undo_last(self.trip)
        self.assertEqual(self.there(), mine)
        self.assertIn("isn't the file it was", self.told()[0][1])

    def test_a_log_that_never_said_how_a_raw_looked(self):
        self.made("album", "album", maker=write_nef)
        a, b = self.all()
        action, before = finish.finishes(self.trip).get(), self.there()
        for entry in action.details["created"]:
            entry.pop("was", None)
        action.save()
        Path(a.path).write_bytes(b"\0" * a.size)
        finish.undo_last(self.trip)
        self.assertEqual(self.there(), {n: d for n, d in before.items() if Path(a.path).stem in n})

    def test_only_what_changed_is_read(self):
        """Hashing every original again would take minutes for a big trip."""
        self.made("album", "share", "album")
        a, b, c = self.all()
        os.utime(b.path)
        read, real = [], files.hash_file
        with mock.patch("media.files.hash_file", lambda p: (read.append(str(p)), real(p))[1]):
            finish.finish(self.trip, quiet)
            self.assertFalse({a.path, b.path, c.path} & set(read))
            self.trip.refresh_from_db()
            finish.undo_last(self.trip)
        self.assertEqual([p for p in read if p in (a.path, b.path, c.path)], [b.path])
        self.assertEqual(self.there(), {})

    def test_finishing_again_keeps_the_last_copy_until_the_original_is_back(self):
        self.made("album", "album", "album")
        a, b, c = self.all()
        before, away = self.there(), self.root / "away.jpg"
        Path(b.path).rename(away)
        out = self.finish("album", "maybe", "album")
        self.assertEqual(self.there(), before)
        self.assertEqual([p["file"] for p in out["problems"]], [b.filename])
        # Again, and it's still the app's own file and not one that somebody edited.
        out = self.finish("album", "maybe", "album")
        self.assertEqual((self.there(), [p["file"] for p in out["problems"]]), (before, [b.filename]))
        away.rename(b.path)
        out = self.finish("album", "maybe", "album")
        self.assertEqual((self.there(), out["problems"]), ({n: d for n, d in before.items() if Path(b.path).stem not in n}, []))

    def test_undone_and_finished_again_with_the_original_back(self):
        self.made("share", "album")
        a, b = self.all()
        before, away = self.there(), self.root / "away.jpg"
        Path(a.path).rename(away)
        finish.undo_last(self.trip)
        away.rename(a.path)
        Media.objects.filter(id=a.id).update(orientation=6, orientation_source="manual")
        out = self.finish("share", "album")
        # They're made again the way it was turned, and nothing counts as edited.
        now = self.there()
        self.assertEqual((out["problems"], now.keys()), ([], before.keys()))
        self.assertTrue(all((now[n] != before[n]) == (Path(a.path).stem in n) for n in now))
        self.assertEqual((finish.undo_last(self.trip)["kept_edited"], self.there()), ([], {}))

    def test_closed_while_files_were_set_aside(self):
        self.made("album", "album")
        a, _ = self.all()
        before = self.there()
        with mock.patch("media.finish.output_names", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            finish.finish(self.trip, quiet)
        self.assertEqual(self.there(), {})
        Path(a.path).unlink()
        finish.undo_last(self.trip)
        self.assertEqual(self.there(), {n: d for n, d in before.items() if Path(a.path).stem in n})
        self.assertEqual([f for f, _ in self.told()], [a.filename])

    def test_a_finish_from_before_the_log_said_whose_they_are(self):
        self.made("album", "share", "album")
        a, b, c = self.all()
        action, before = finish.finishes(self.trip).get(), self.there()
        for entry in action.details["created"]:
            for key in ("media", "was", "of", *([] if "Stories" in entry["path"] else ["share"])):
                entry.pop(key, None)
        # One that nobody can say anything about.
        action.details["names"].pop(str(c.id))
        action.save()
        Path(b.path).unlink()
        finish.undo_last(self.trip)
        self.assertEqual(self.there(), {n: d for n, d in before.items() if Path(a.path).stem not in n})
        self.assertEqual({f: p.split(",")[0] for f, p in self.told()}, {b.filename: f"Its original isn't in {Path(b.path).parent} now", f"{Path(c.path).stem}.jpg": "The app can't tell which photo this is a copy of"})

    def test_titles_and_lists_always_go(self):
        self.made("album", "album")
        self.trip.refresh_from_db()
        finish.finish(self.trip, quiet, by=finish.DAYS)
        self.trip.refresh_from_db()
        self.assertTrue([n for n in self.there() if Path(n).name.startswith("0")])
        shutil.rmtree(self.card)
        finish.undo_last(self.trip)
        self.assertEqual(sorted(Path(n).name for n in self.there()), sorted(f"{Path(m.path).stem}.jpg" for m in self.all()))
        self.assertFalse((self.base / "Review/Picks.csv").exists())

    def test_the_owner_reads_them_once(self):
        self.made("album", "album")
        shutil.rmtree(self.card)
        self.sign_in()
        self.assertEqual(self.post(f"/api/trips/{self.trip.id}/undo").status_code, 200)
        said = self.client.get(f"/api/trips/{self.trip.id}").json()["notices"]
        self.assertEqual(len(said), 2)
        self.assertEqual(self.post(f"/api/trips/{self.trip.id}/notices", {"seen": [said[0]["id"]]}).json(), {"notices": []})
        self.assertEqual(self.client.get(f"/api/trips/{self.trip.id}").json()["notices"], [])
