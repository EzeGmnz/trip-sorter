"""Undoing and finishing again never remove the last good copy of a photo."""
import os
import shutil
from pathlib import Path
from unittest import mock

from media import files, finish, folders, importer, tell, undo
from media.models import Media, Source, Trip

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
        out = undo.undo_last(self.trip)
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
        undo.undo_last(self.trip)
        self.assertEqual(self.there(), {n: d for n, d in before.items() if Path(a.path).stem in n})
        self.assertIn("isn't the file it was", self.told()[0][1])

    def test_one_that_went_bad_without_changing_size(self):
        self.made("album", "album")
        a, b = self.all()
        p, was = Path(a.path), Path(a.path).read_bytes()
        p.write_bytes(was[:-9] + b"\0" * 9)
        undo.undo_last(self.trip)
        self.assertEqual(self.there(), {f"Album/{p.stem}.jpg": was})

    def goes_bad(self, m):
        """Its disk is failing, so it still looks exactly as it did."""
        p, was = Path(m.path), os.stat(m.path)
        with open(p, "r+b") as f:
            f.seek(-9, os.SEEK_END)
            f.write(b"\0" * 9)
        os.utime(p, ns=(was.st_atime_ns, was.st_mtime_ns))
        self.assertEqual(undo.look_of(p), [was.st_size, was.st_mtime_ns, was.st_ino])

    def test_one_that_went_bad_and_looks_as_it_did(self):
        for managed, maker in ((False, write_jpeg), (True, write_nef)):
            with self.subTest(managed=managed):
                self.made("share", "share", managed=managed, maker=maker)
                a, _ = self.all()
                before = self.there()
                self.goes_bad(a)
                undo.undo_last(self.trip)
                self.assertEqual(self.there(), {n: d for n, d in before.items() if Path(a.path).stem in n})
                self.assertEqual([(f, "isn't the file it was" in p) for f, p in self.told()], [(a.filename, True)])
                self.trip.media.all().delete()
                self.trip.actions.all().delete()
                shutil.rmtree(self.base)

    def test_one_that_went_bad_and_isnt_chosen_anymore(self):
        self.made("album", "share", "album")
        _, b, c = self.all()
        exact = Path(b.path).read_bytes()
        self.goes_bad(b)
        out = self.finish("album", "maybe", "album")
        self.assertIn(exact, self.there("Kept copies").values())
        self.assertEqual([p["file"] for p in out["problems"]], [b.filename])
        # They stay there, and are told apart from ones that somebody edited.
        for again in (lambda: self.finish("album", "maybe", "album"), lambda: undo.undo_last(self.trip)):
            self.assertEqual(again().get("kept_edited", []), [])
            self.assertIn(exact, self.there("Kept copies").values())

    def of_one_that_went_bad_before(self):
        """A copy of an original that wasn't what was imported anymore, so the log can't say what it's made from. It stayed when that was undone. Returns the photo, the copy and what's in it."""
        self.photos(2, maker=write_jpeg)
        self.bring_in(Source.FOLDER, managed=False)
        a, _ = self.all()
        with files.open_photo(a.path) as im:
            im.convert("L").save(a.path, "JPEG")
        self.finish("album", "album")
        name = f"Album/{Path(a.path).stem}.jpg"
        self.assertNotIn("of", next(c for c in folders.finishes(self.trip).first().details["created"] if c["path"].endswith(name)))
        undo.undo_last(self.trip)
        self.assertEqual(list(self.there()), [name])
        return a, name, self.there()[name]

    def test_one_that_was_made_from_a_bad_one_and_isnt_chosen_anymore(self):
        """Or it would be uploaded with the album."""
        a, name, data = self.of_one_that_went_bad_before()
        out = self.finish("reject", "album")
        self.assertNotIn(name, self.there())
        self.assertEqual(list(self.there("Kept copies").values()), [data])
        self.assertIn((a.filename, True), [(p["file"], p["problem"].endswith("in Kept copies now")) for p in out["problems"]])

    def test_one_that_was_made_from_a_bad_one_and_is_still_chosen(self):
        _, name, data = self.of_one_that_went_bad_before()
        self.finish("album", "album")
        self.assertEqual((self.there()[name], self.there("Kept copies")), (data, {}))

    def test_one_that_was_made_from_a_bad_one_and_another_trip_uses(self):
        _, name, data = self.of_one_that_went_bad_before()
        other = Trip.objects.create(name="Other")
        importer.run(Source.objects.create(trip=other, kind=Source.FOLDER, location=str(self.base / "Album"), managed=False), quiet)
        self.assertEqual(other.media.count(), 1)
        out = self.finish("reject", "album")
        self.assertEqual(self.there()[name], data)
        self.assertIn("Other uses this file where it is, so it wasn't removed", [p["problem"] for p in out["problems"]])

    def test_one_that_went_bad_and_was_turned(self):
        """Another file takes its copy's place then."""
        self.made("album", "album")
        a, _ = self.all()
        exact = Path(a.path).read_bytes()
        self.goes_bad(a)
        Media.objects.filter(id=a.id).update(orientation=6, orientation_source="manual")
        self.finish("album", "album")
        self.assertIn(exact, self.there().values())

    def test_an_original_that_cant_be_read_from_its_disk(self):
        self.made("album", "album")
        before = self.there()
        with mock.patch("media.system.past_cache", return_value=False):
            undo.undo_last(self.trip)
        self.assertEqual(self.there(), before)
        self.assertIn("only from this Mac's memory", self.told()[0][1])

    def test_a_raw_that_went_bad_without_changing_size(self):
        """Its JPEG isn't the same file, so only the original itself can say that it's bad."""
        self.made("share", "share", maker=write_nef)
        a, _ = self.all()
        before = self.there()
        mine = {n: d for n, d in before.items() if Path(a.path).stem in n}
        self.assertEqual(len(mine), 3)
        Path(a.path).write_bytes(b"\0" * a.size)
        self.finish("share", "share")
        self.assertEqual(self.there(), before)
        undo.undo_last(self.trip)
        self.assertEqual(self.there(), mine)
        self.assertIn("isn't the file it was", self.told()[0][1])

    def test_each_original_is_read_once_before_its_copies_go(self):
        """Finishing again reads none, because what comes out the same stays."""
        self.made("album", "share", "album")
        paths, read, real = {m.path for m in self.all()}, [], files.hash_on_disk
        with mock.patch("media.files.hash_on_disk", lambda f: (read.append(f.name), real(f))[1]):
            finish.finish(self.trip, quiet)
            self.assertEqual(read, [])
            self.trip.refresh_from_db()
            undo.undo_last(self.trip)
        self.assertEqual(sorted(read), sorted(paths))
        self.assertEqual(self.there(), {})

    def test_finishing_again_keeps_the_last_copy_until_the_original_is_back(self):
        """Not in Album, because the photo isn't chosen anymore, and uploading takes all of that."""
        self.made("album", "share", "album")
        a, b, c = self.all()
        before, away = self.there(), self.root / "away.jpg"
        mine = {n: d for n, d in before.items() if Path(b.path).stem in n}
        rest = {n: d for n, d in before.items() if n not in mine}
        # Something of the owner's has the name there already.
        kept = self.base / "Kept copies"
        kept.mkdir()
        theirs = kept / f"{Path(b.path).stem}.jpg"
        theirs.write_bytes(b"theirs")
        Path(b.path).rename(away)
        out = self.finish("album", "maybe", "album")
        self.assertEqual(self.there(), rest)
        held = {n: d for n, d in self.there("Kept copies").items() if d != b"theirs"}
        self.assertEqual((sorted(held.values()), theirs.read_bytes()), (sorted(mine.values()), b"theirs"))
        self.assertEqual([p["file"] for p in out["problems"]], [b.filename])
        self.assertIn("is in Kept copies now", out["problems"][0]["problem"])
        # Again, also after undoing, and they're still the app's own and not ones that somebody edited. It's only said once.
        for again in (lambda: self.finish("album", "maybe", "album"), lambda: undo.undo_last(self.trip), lambda: self.finish("album", "maybe", "album")):
            out = again()
            self.assertEqual((out.get("problems", []), out.get("kept_edited", []), self.told()), ([], [], []))
            self.assertEqual(sorted(d for d in self.there("Kept copies").values() if d != b"theirs"), sorted(mine.values()))
        self.assertEqual({str(p.relative_to(self.base)) for p in folders.album_files(self.trip)[0]}, {n for n in rest if n.startswith("Album")})
        away.rename(b.path)
        theirs.unlink()
        out = self.finish("album", "maybe", "album")
        self.assertEqual((self.there(), out["problems"], kept.exists()), (rest, [], False))

    def test_a_kept_copy_goes_back_when_its_photo_is_chosen_again(self):
        self.made("album", "share", maker=write_nef)
        a, b = self.all()
        before = self.there()
        Path(b.path).write_bytes(Path(b.path).read_bytes()[:-9] + b"\0" * 9)
        self.finish("album", "reject")
        self.assertEqual(len(self.there("Kept copies")), 3)
        out = self.finish("album", "share")
        self.assertEqual((self.there(), self.there("Kept copies"), out["problems"]), (before, {}, []))
        # Only what's shared leaves Share.
        self.finish("album", "album")
        self.assertEqual({n.split("/")[0]: 0 for n in self.there()}, {"Album": 0})
        self.assertEqual((len(self.there()), len(self.there("Kept copies"))), (2, 2))

    def test_an_edited_kept_copy_stays(self):
        self.made("album", "album")
        a, b = self.all()
        Path(b.path).unlink()
        self.finish("album", "reject")
        copy, = (self.base / "Kept copies").iterdir()
        copy.write_bytes(b"mine")
        self.finish("album", "reject")
        self.assertEqual(undo.undo_last(self.trip)["kept_edited"], [])
        self.assertEqual(copy.read_bytes(), b"mine")

    def test_kept_copies_are_never_imported(self):
        self.made("album", "album")
        Path(self.all()[1].path).unlink()
        self.finish("album", "reject")
        self.assertTrue(list((self.base / "Kept copies").iterdir()))
        self.assertTrue(importer.made_here(self.base / "Kept copies"))
        self.trip.name = "Another"
        result = importer.run(Source.objects.create(trip=self.trip, kind=Source.FOLDER, label="Trip", location=str(self.base)), quiet)
        self.assertIn("Kept copies", [p["file"] for p in result["problems"]])

    def closed(self, after):
        """The app closes right before or after a copy gets its name in Kept copies."""
        self.made("album", "album")
        b, real = self.all()[1], files.give_name
        was = Path(b.path).read_bytes()
        Path(b.path).unlink()

        def closes(temp, path):
            if "Kept copies" in str(path):
                if after:
                    real(temp, path)
                raise KeyboardInterrupt
            return real(temp, path)
        with mock.patch("media.files.give_name", closes), self.assertRaises(KeyboardInterrupt):
            self.finish("album", "reject")
        self.finish("album", "reject")
        self.assertTrue([d == was for d in self.there("Kept copies").values()] == [True])
        # It's still known as the app's, so it goes once its original is back.
        Path(b.path).write_bytes(was)
        self.finish("album", "reject")
        self.assertEqual(self.there("Kept copies").keys(), set())

    def test_closed_right_before_a_copy_gets_its_place(self):
        self.closed(after=False)

    def test_closed_right_after_a_copy_got_its_place(self):
        self.closed(after=True)

    def test_undone_and_finished_again_with_the_original_back(self):
        self.made("share", "album")
        a, b = self.all()
        before, away = self.there(), self.root / "away.jpg"
        Path(a.path).rename(away)
        undo.undo_last(self.trip)
        away.rename(a.path)
        Media.objects.filter(id=a.id).update(orientation=6, orientation_source="manual")
        out = self.finish("share", "album")
        # They're made again the way it was turned, and nothing counts as edited.
        now = self.there()
        self.assertEqual((out["problems"], now.keys()), ([], before.keys()))
        self.assertTrue(all((now[n] != before[n]) == (Path(a.path).stem in n) for n in now))
        self.assertEqual((undo.undo_last(self.trip)["kept_edited"], self.there()), ([], {}))

    def test_closed_while_files_were_set_aside(self):
        self.made("album", "album")
        a, _ = self.all()
        before = self.there()
        with mock.patch("media.folders.output_names", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            finish.finish(self.trip, quiet)
        self.assertEqual(self.there(), {})
        Path(a.path).unlink()
        undo.undo_last(self.trip)
        self.assertEqual(self.there(), {n: d for n, d in before.items() if Path(a.path).stem in n})
        self.assertEqual([f for f, _ in self.told()], [a.filename])

    def test_a_finish_from_before_the_log_said_whose_they_are(self):
        self.made("album", "share", "album")
        a, b, c = self.all()
        action, before = folders.finishes(self.trip).get(), self.there()
        for entry in action.details["created"]:
            for key in ("media", "of", *([] if "Stories" in entry["path"] else ["share"])):
                entry.pop(key, None)
        # One that nobody can say anything about, so it can't be told if it's chosen either.
        action.details["names"].pop(str(c.id))
        action.save()
        Path(b.path).unlink()
        undo.undo_last(self.trip)
        self.assertEqual(self.there(), {n: d for n, d in before.items() if Path(b.path).stem in n})
        self.assertEqual(self.there("Kept copies"), {n.replace("Album", "Kept copies"): d for n, d in before.items() if Path(c.path).stem in n})
        self.assertEqual({f: p.split(",")[0] for f, p in self.told()}, {b.filename: f"Its original isn't in {Path(b.path).parent} now", f"{Path(c.path).stem}.jpg": "The app can't tell which photo this was made from"})

    def test_titles_and_lists_always_go(self):
        self.made("album", "album")
        self.trip.refresh_from_db()
        finish.finish(self.trip, quiet, by=folders.DAYS)
        self.trip.refresh_from_db()
        self.assertTrue([n for n in self.there() if Path(n).name.startswith("0")])
        shutil.rmtree(self.card)
        undo.undo_last(self.trip)
        self.assertEqual(sorted(Path(n).name for n in self.there()), sorted(f"{Path(m.path).stem}.jpg" for m in self.all()))
        self.assertFalse((self.base / "Review/Picks.csv").exists())

    def test_the_owner_reads_them_once(self):
        self.made("album", "album")
        shutil.rmtree(self.card)
        self.sign_in()
        self.assertEqual(self.post(f"/api/trips/{self.trip.id}/undo").status_code, 200)
        said = self.client.get(f"/api/trips/{self.trip.id}").json()["notices"]
        self.assertEqual(len(said), 2)
        # One that comes while they read these is still to be read, and is only said once.
        for _ in range(2):
            tell.say(self.trip, [{"file": "later.jpg", "problem": "It stays"}])
        later = {"id": self.trip.actions.latest("id").id, "file": "later.jpg", "problem": "It stays"}
        self.assertEqual(self.post(f"/api/trips/{self.trip.id}/notices", {"seen": [said[0]["id"]]}).json(), {"notices": [later]})
        self.assertEqual(self.client.get(f"/api/trips/{self.trip.id}").json()["notices"], [later])
