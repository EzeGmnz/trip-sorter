"""The real helper, which only gets files on a disk image with a Trash of its own. Never the Mac's Trash."""
import json
import os
from datetime import datetime
from pathlib import Path
from unittest import mock

from media import files, finish, helper, importer, linked, trash
from media.models import Source

from .base import quiet, write_jpeg
from .images import DriveTest

NAMES = ("Beach\nevening.jpg", "\nstarts.jpg", "ends.jpg\n", "tab\there.jpg", 'quote " and \' and \\.jpg', "return\rhere.jpg", "both\r\n.jpg", "🏖️ 👩‍👩‍👧.jpg",
         "caf\u00e9.jpg", "tarde de man\u0303ana.jpg", " spaces .jpg", "%0A.jpg", "line\u2028separator.jpg", '{"key": "x"}.jpg')


class RealTrashTest(DriveTest):
    def setUp(self):
        super().setUp()
        self.folder = self.disk.at / "pictures"
        self.folder.mkdir()

    def asked(self, looks, lines):
        return helper.run("trash", json.dumps({str(p): look for p, look in looks.items()}), lines=lines)

    def look(self, p):
        return files.look_of(os.lstat(p))[1:]

    def in_trash(self):
        return sorted(p.name for p in (self.disk.at / f".Trashes/{os.getuid()}").rglob("*") if p.is_file() and p.name != ".DS_Store")

    def test_any_name_goes_and_comes_back(self):
        """Each has a folder next to it with every part of its name, which nobody said yes to."""
        for name in NAMES:
            with self.subTest(name=name):
                folder = self.folder / str(NAMES.index(name))
                folder.mkdir()
                p = folder / name
                p.write_bytes(name.encode())
                near = [folder / part for part in dict.fromkeys((*name.splitlines(), *name.split("\n"), *name.split("\t"))) if part and part != name]
                for n in near:
                    n.mkdir()
                    (n / "kept.jpg").write_bytes(b"kept")
                looks = {str(p): files.look_of(os.lstat(p))}
                moved, why = trash.send("test", [str(p)], looks)
                self.assertEqual((why, list(moved), p.exists()), ("", [str(p)], False))
                self.assertTrue(moved[str(p)].startswith(str(self.disk.at / ".Trashes")), moved)
                self.assertEqual(Path(moved[str(p)]).read_bytes(), name.encode())
                self.assertTrue(all((n / "kept.jpg").exists() for n in near))
                self.assertEqual((trash.put_back(moved), p.read_bytes()), ([], name.encode()))

    def test_only_what_is_on_the_list(self):
        a, b, folder = self.folder / "a.jpg", self.folder / "b.jpg", self.folder / "c"
        a.write_bytes(b"a"), b.write_bytes(b"b"), folder.mkdir()
        (folder / "d.jpg").write_bytes(b"d")
        for looks, lines in (({}, [a]), ({a: self.look(a)}, [b]), ({a: self.look(a)}, [self.folder / "./a.jpg/../a.jpg"]), ({folder: self.look(folder)}, [folder]), ({a: self.look(b)}, [a])):
            with self.subTest(looks=looks, lines=lines):
                out = self.asked(looks, lines)
                self.assertTrue(out and all("wasn't touched" in o["error"] for o in out), out)
        self.assertTrue(a.exists() and b.exists() and (folder / "d.jpg").exists())
        self.assertFalse({"a.jpg", "b.jpg", "c", "d.jpg"} & set(self.in_trash()))

    def test_a_folder_that_has_part_of_a_photos_name(self):
        write_jpeg(self.folder / "Beach\nevening.jpg", 1)
        write_jpeg(self.folder / "keep.jpg", 2, when=datetime(2026, 5, 2))
        others = [write_jpeg(self.folder / name / "1.jpg", 9) for name in ("Beach", "evening.jpg")]
        source = Source.objects.create(trip=self.trip, kind=Source.FOLDER, managed=False, location=str(self.folder), label="pictures")
        importer.run(source, quiet)
        photos = {m.filename: m for m in self.trip.media.all()}
        for m in photos.values():
            m.votes.create(person=self.owner, choice="reject" if "\n" in m.filename else "album")
        finish.finish(self.trip, quiet)
        self.trip.refresh_from_db()
        with mock.patch("media.system.on_own_disk", lambda p: True):
            linked.in_package.cache_clear()
            found = trash.linked_places(self.trip)
            self.assertEqual(found["count"], 1, found)
            self.assertEqual(trash.trash_linked(self.trip, found["token"]), {"trashed": 1, "problems": []})
        self.assertTrue(all(p.exists() for p in others))
        self.assertFalse((self.folder / "Beach\nevening.jpg").exists())
        self.assertIn("Beach\nevening.jpg", self.in_trash())

    def test_what_looks_like_one_file_in_finder(self):
        """A line break never makes it answer for another folder."""
        library = self.folder / "Mine\n.photoslibrary"
        library.mkdir()
        (self.folder / "Mine").mkdir()
        said = helper.run("packages", lines=[library, self.folder / "Mine"])
        self.assertEqual([(o["key"], o["inside"]) for o in said], [(str(library), True), (str(self.folder / "Mine"), False)])
