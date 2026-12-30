import json
import os
import shutil
import zipfile
from datetime import datetime
from pathlib import Path
from unittest import mock

from django.conf import settings

from media import files, importer
from media.auth import UserError
from media.models import Media, Source, Vote

from .base import SorterTest, quiet, write_jpeg, write_nef


class ImportTest(SorterTest):
    def test_card_files_are_copied_exactly_and_left_alone(self):
        originals = {p: p.read_bytes() for p in self.photos(3)}
        self.assertEqual(self.bring_in()["added"], 3)
        for p, data in originals.items():
            self.assertEqual(p.read_bytes(), data)
        for m in Media.objects.all():
            self.assertEqual(Path(m.path).read_bytes(), originals[Path(m.origin)])
            self.assertIn("Lisbon/Originals", m.path)

    def test_importing_again_adds_only_new_files(self):
        self.photos(2)
        self.bring_in()
        write_nef(self.card / "DCIM/DSC_0009.NEF", 9)
        self.assertEqual(self.bring_in()["added"], 1)
        self.assertEqual(len(list(files.originals_dir(self.trip, "photo").iterdir())), 3)

    def test_identical_file_from_another_source_is_skipped(self):
        p = self.photos(1)[0]
        self.bring_in()
        other = self.root / "other/copy.NEF"
        other.parent.mkdir()
        other.write_bytes(p.read_bytes())
        self.assertEqual(self.bring_in(Source.FOLDER, other.parent), {"added": 0, "duplicates": 1, "problems": []})

    def test_same_name_different_photo_keeps_both(self):
        write_nef(self.card / "DCIM/100/DSC_0001.NEF", 1)
        write_nef(self.card / "DCIM/101/DSC_0001.NEF", 2)
        self.bring_in()
        self.assertEqual({m.filename for m in Media.objects.all()}, {"DSC_0001.NEF", "DSC_0001-2.NEF"})

    def test_raw_with_jpeg_and_sidecar_is_one_photo(self):
        write_nef(self.card / "A.NEF", 1)
        write_jpeg(self.card / "A.JPG", 1)
        (self.card / "A.xmp").write_text('<x tiff:Orientation="8"/>')
        self.bring_in()
        m = Media.objects.get()
        self.assertEqual({Path(c).suffix.lower() for c in m.companions}, {".jpg", ".xmp"})
        self.assertEqual((m.orientation, m.orientation_source), (8, "sidecar"))

    def test_a_jpeg_and_a_sidecar_that_come_later_join_their_raw(self):
        for managed in (True, False):
            with self.subTest(managed=managed):
                folder = self.root / f"folder {managed}"
                write_nef(folder / "A.NEF", 1 + managed)
                add = lambda: self.bring_in(Source.FOLDER, folder, managed=managed, analyze=False)  # noqa: B023
                add()
                jpeg = write_jpeg(folder / "A.JPG", 1 + managed)
                (folder / "A.xmp").write_text("<x/>")
                self.assertEqual(add(), {"added": 0, "duplicates": 0, "problems": [], "attached": 2})
                m = Media.objects.latest("id")
                self.assertEqual({Path(c).suffix: Path(c).read_bytes() for c in m.companions}, {".JPG": jpeg.read_bytes(), ".xmp": b"<x/>"})
                self.assertEqual({str(folder) in c for c in m.companions}, {not managed})
                self.assertEqual(add(), {"added": 0, "duplicates": 0, "problems": []})
                # Another version of the sidecar doesn't replace the one the trip has. A linked one is the file itself.
                (folder / "A.xmp").write_text("<edited/>")
                left = add()["problems"]
                self.assertEqual([(p["file"], p["left"]) for p in left], [("A.xmp", True)] if managed else [])
                # One whose copy is gone comes back.
                if managed:
                    (folder / "A.xmp").unlink()
                    Path(next(c for c in m.companions if c.endswith(".JPG"))).unlink()
                    self.assertEqual(add()["attached"], 1)

    def test_a_raw_from_elsewhere_brings_its_jpeg_too(self):
        write_nef(self.root / "a/A.NEF", 1)
        self.bring_in(Source.FOLDER, self.root / "a")
        write_nef(self.card / "A.NEF", 1)
        write_jpeg(self.card / "A.JPG", 1)
        self.assertEqual(self.bring_in(), {"added": 0, "duplicates": 1, "problems": [], "attached": 1})
        self.assertEqual(self.bring_in()["duplicates"], 1)
        self.assertEqual(len(Media.objects.get().companions), 1)

    def test_a_file_that_isnt_whole_or_changes_meanwhile_isnt_added(self):
        """The copy matches what was read, but that isn't what was listed."""
        def cut(p):
            p.write_bytes(p.read_bytes()[:-1000])

        def grown(p):
            p.write_bytes(p.read_bytes() + b"more")

        def rewritten(p):
            p.write_bytes(p.read_bytes()[:-1] + b"x")
            os.utime(p, (1, 1))
        for change in (cut, grown, rewritten):
            for managed in (True, False):
                with self.subTest(change=change.__name__, managed=managed):
                    folder = self.root / f"{change.__name__} {managed}"
                    p = write_jpeg(folder / "a.jpg", 1)
                    data, at = p.read_bytes(), p.stat().st_mtime
                    source = Source.objects.create(trip=self.trip, kind=Source.FOLDER, managed=managed, location=str(folder))
                    items = list(importer.folder_items(folder))
                    change(p)
                    imp = importer.Importer(source, quiet)
                    imp.run(items)
                    self.assertEqual((imp.added, [x["problem"] for x in imp.problems]), (0, [importer.CHANGED]))
                    self.assertEqual([p for p in files.originals_dir(self.trip, "photo").glob("*")], [])
                    p.write_bytes(data)
                    os.utime(p, (at, at))
                    self.assertEqual(importer.run(source, quiet)["added"], 1)
                    for m in Media.objects.all():
                        if m.managed:
                            Path(m.path).unlink()
                        m.delete()

    def test_a_raw_counts_when_its_sidecar_cant_be_read(self):
        write_nef(self.card / "A.NEF", 1)
        sidecar = self.card / "A.xmp"
        sidecar.write_text("<x/>")
        real = files.save_stream

        def cut(stream, folder, name, *args, **more):
            if name.endswith(".xmp"):
                sidecar.write_text("")
            return real(stream, folder, name, *args, **more)
        with mock.patch("media.files.save_stream", cut):
            result = self.bring_in(analyze=False)
        self.assertEqual((result["added"], [p["file"] for p in result["problems"]], Media.objects.get().companions), (1, ["A.xmp"], []))
        sidecar.write_text("<x/>")
        self.assertEqual(self.bring_in(analyze=False)["attached"], 1)

    def test_bad_copy_is_reported_and_removed(self):
        self.photos(2)
        real, calls = files.hash_file, []

        def corrupted(path):
            calls.append(path)
            return "wrong" if len(calls) == 1 else real(path)
        with mock.patch("media.files.hash_file", corrupted):
            result = self.bring_in()
        self.assertEqual((result["added"], len(result["problems"])), (1, 1))
        folder = files.originals_dir(self.trip, "photo")
        self.assertEqual(len(list(folder.iterdir())), 1)
        self.assertEqual(self.bring_in()["added"], 1)

    def test_a_file_that_is_already_there_only_counts_if_it_is_the_same(self):
        """A copy that an interruption left is used. Another file with its name and size is somebody's own, and the photo goes next to it."""
        same, other = self.photos(2)
        os.utime(other, (1e9, 1e9))
        folder = files.originals_dir(self.trip, "photo")
        folder.mkdir(parents=True)
        shutil.copy2(same, folder)
        mine = other.read_bytes()[:-1] + b"x"
        (folder / other.name).write_bytes(mine)
        self.assertEqual(self.bring_in()["added"], 2)
        self.assertEqual((folder / other.name).read_bytes(), mine)
        paths = {Path(m.origin): Path(m.path) for m in Media.objects.all()}
        self.assertEqual(paths, {same: folder / same.name, other: folder / f"{other.stem}-2{other.suffix}"})
        self.assertEqual(paths[other].read_bytes(), other.read_bytes())
        self.assertEqual(paths[other].stat().st_mtime, 1e9)

    def test_linked_folder_is_not_copied(self):
        folder = self.root / "library"
        self.photos(2, folder)
        self.bring_in(Source.FOLDER, folder, managed=False)
        self.assertEqual({Path(m.path).parent for m in Media.objects.all()}, {folder})
        self.assertFalse(files.photo_dir(self.trip).exists())

    def test_the_very_first_import_makes_the_folders(self):
        shutil.rmtree(settings.WORKSPACE)
        self.photos(1)
        self.assertEqual(self.bring_in(analyze=False)["added"], 1)

    def test_one_linked_file_that_cannot_be_read_does_not_stop_the_rest(self):
        folder = self.root / "library"
        paths, real = self.photos(4, folder), files.hash_file

        def hash_file(path):
            if Path(path) == paths[1]:
                raise OSError("Lost connection")
            return real(path)
        with mock.patch("media.files.hash_file", hash_file):
            result = self.bring_in(Source.FOLDER, folder, managed=False)
        self.assertEqual((result["added"], result["problems"]), (3, [{"file": "DSC_0001.NEF", "problem": "Lost connection"}]))
        self.assertEqual({m.sha256 for m in Media.objects.all()}, {real(p) for i, p in enumerate(paths) if i != 1})
        self.assertEqual(self.bring_in(Source.FOLDER, folder, managed=False)["added"], 1)

    def test_the_earliest_photos_come_in_first(self):
        """Sorting starts on the ones that are in, so two cameras shouldn't come one after the other."""
        for i, name in enumerate(("A/1.NEF", "B/2.NEF", "A/3.NEF", "B/4.NEF")):
            os.utime(write_nef(self.card / name, i), (1777630000 + i * 60,) * 2)
        self.bring_in()
        self.assertEqual(list(Media.objects.order_by("id").values_list("filename", flat=True)), ["1.NEF", "2.NEF", "3.NEF", "4.NEF"])

    def test_stops_before_filling_the_disk(self):
        self.photos(1)
        with mock.patch("shutil.disk_usage", return_value=mock.Mock(free=5e9)), self.assertRaisesMessage(UserError, "free"):
            self.bring_in()
        self.assertFalse(Media.objects.exists())

    def test_missing_card(self):
        with self.assertRaisesMessage(UserError, "connect it again"):
            self.bring_in(location=self.root / "gone")

    def test_a_card_that_is_pulled_out_halfway(self):
        """It's said once, and not as a problem with each photo that was still on it."""
        self.photos(4)
        real, away = importer.Importer.save, self.root / "pulled out"

        def save(imp, item):
            real(imp, item)
            if imp.added == 2:
                (self.card / "DCIM").rename(away)
        with mock.patch.object(importer.Importer, "save", save), self.assertRaisesMessage(importer.Lost, "Test was disconnected. 2 added so far. Import again to carry on."):
            self.bring_in()
        self.assertEqual(Source.objects.get().skipped, [])
        away.rename(self.card / "DCIM")
        result = self.bring_in()
        self.assertEqual((result["added"], result["problems"], Media.objects.count()), (2, [], 4))

    def test_a_photo_that_goes_away_does_not_stop_the_rest(self):
        paths, real = self.photos(4), importer.Importer.save

        def save(imp, item):
            real(imp, item)
            paths[2].unlink(missing_ok=True)
        with mock.patch.object(importer.Importer, "save", save):
            result = self.bring_in()
        self.assertEqual((result["added"], [p["file"] for p in result["problems"]]), (3, ["DSC_0002.NEF"]))

    def test_camera_download(self):
        data = self.photos(3)[0].read_bytes()

        def stream(command, device, folder, lines=()):
            self.assertEqual(command, "camera-fetch")
            yield {"total": 3}
            for i, (size, extra) in enumerate([(len(data), {}), (len(data) + 5, {}), (0, {"error": "Lost connection"})]):
                p = Path(folder) / f"{i}.NEF"
                p.write_bytes(data)
                yield {"key": f"DCIM/{i}.NEF", "name": f"{i}.NEF", "size": size, "path": str(p), **extra}
        with mock.patch("media.helper.stream", stream):
            result = self.bring_in(Source.CAMERA, "camera-1")
        self.assertEqual((result["added"], [p["problem"] for p in result["problems"]]), (1, ["The download was incomplete", "Lost connection"]))
        self.assertEqual(Media.objects.get().origin, "DCIM/0.NEF")


    def test_a_camera_that_uses_a_name_and_size_again(self):
        """After formatting its card. The helper leaves out what was imported by name, size and time, as `known` does here."""
        size, start = 1_000_000, datetime(2026, 5, 1, 10).timestamp()
        camera = {}

        def shoot(n, seed, at):
            p = write_nef(self.root / "camera" / f"{n}.NEF", seed, when=datetime.fromtimestamp(at))
            camera[f"DCIM/DSC_{n}.NEF"] = p.read_bytes().ljust(size, b"\0"), at

        def stream(command, device, folder, lines=()):
            known = {}
            for line in lines:
                bytes_, key, times = line.split("\t")
                known.setdefault((int(bytes_), key), []).extend(map(float, times.split(",")))
            for key, (data, at) in camera.items():
                if not any(abs(at - t) <= 2 for t in known.get((len(data), key), [])):
                    p = Path(folder) / Path(key).name
                    p.write_bytes(data)
                    yield {"key": key, "name": p.name, "size": len(data), "path": str(p), "created": at}

        def add():
            with mock.patch("media.helper.stream", stream):
                return self.bring_in(Source.CAMERA, "camera-1")
        shoot(1, 1, start)
        shoot(2, 2, start + 60)
        self.assertEqual(add()["added"], 2)
        self.assertEqual(add(), {"added": 0, "duplicates": 0, "problems": []})
        shoot(1, 3, start + 86400)
        self.assertEqual(add()["added"], 1)
        # One whose copy is gone from the Mac is fetched again, unless it was rejected and is in the Trash.
        gone = Media.objects.get(origin="DCIM/DSC_2.NEF")
        Path(gone.path).unlink()
        self.assertEqual(add(), {"added": 0, "duplicates": 0, "problems": [], "restored": 1})
        gone.refresh_from_db()
        Path(gone.path).unlink()
        Media.objects.filter(id=gone.id).update(state=Media.TRASHED)
        self.assertEqual(add(), {"added": 0, "duplicates": 0, "problems": []})

    def test_a_phone_on_a_cable_says_what_it_keeps_back(self):
        def stream(command, device, folder, lines=()):
            yield {"total": 0, "icloud": True, "empty": True}
        with mock.patch("media.helper.stream", stream):
            self.assertEqual(self.bring_in(Source.CAMERA, "phone-1"), {"added": 0, "duplicates": 0, "problems": [], "icloud": True, "empty": True})

    def test_interrupted_before_recording_leaves_no_second_copy(self):
        self.photos(1)
        with mock.patch("media.importer.Media.objects.create", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            self.bring_in()
        self.assertEqual(self.bring_in()["added"], 1)
        self.assertEqual([p.name for p in files.originals_dir(self.trip, "photo").iterdir()], ["DSC_0000.NEF"])

    def test_a_bad_copy_of_a_raws_jpeg_is_noticed_too(self):
        write_nef(self.card / "A.NEF", 1)
        jpeg = write_jpeg(self.card / "A.JPG", 1)
        real, seen = files.hash_file, []

        def corrupted(path):
            if str(path).upper().endswith((".JPG", ".JPG.PART")) and not seen:
                seen.append(path)
                return "wrong"
            return real(path)
        with mock.patch("media.files.hash_file", corrupted):
            result = self.bring_in()
        self.assertEqual((result["added"], result["problems"]), (1, [{"file": "A.JPG", "problem": "A.JPG didn't copy correctly"}]))
        self.assertEqual(self.bring_in()["attached"], 1)
        self.assertEqual(sorted(p.name for p in files.originals_dir(self.trip, "photo").iterdir()), ["A.JPG", "A.NEF"])
        self.assertEqual(Path(Media.objects.get().companions[0]).read_bytes(), jpeg.read_bytes())

    def test_a_link_is_never_taken_for_a_copy_that_was_made(self):
        """It has the right name, size and contents, but it leads back to the card."""
        a, b = self.photos(2)
        folder = files.originals_dir(self.trip, "photo")
        folder.mkdir(parents=True)
        (folder / a.name).symlink_to(a)
        (folder / b.name).symlink_to(self.root / "nowhere")
        (folder / f".{b.name}.part").symlink_to(a)
        before = a.read_bytes()
        self.assertEqual(self.bring_in()["added"], 2)
        for m in Media.objects.all():
            self.assertTrue(files.own(m.path))
            self.assertFalse(os.path.samefile(m.path, m.origin))
        self.assertEqual(a.read_bytes(), before)

    def test_a_photo_whose_copy_is_gone_comes_back(self):
        """Moved away, damaged or replaced in Finder: the database knowing it isn't a reason to throw the good one away."""
        def moved(p):
            p.rename(self.root / f"{p.name} away")

        def damaged(p):
            p.write_bytes(p.read_bytes()[:-1] + b"x")

        def linked(p):
            moved(p)
            p.symlink_to(self.root / f"{p.name} away")
        a, *_ = self.photos(1)
        self.bring_in()
        m = Media.objects.get()
        Vote.objects.create(person=self.owner, media=m, choice="share")
        before = Path(m.path).name
        for n, (gone, managed) in enumerate(((moved, True), (damaged, True), (linked, True), (moved, False))):
            with self.subTest(gone=gone.__name__, managed=managed):
                m.refresh_from_db()
                gone(Path(m.path))
                other = self.root / f"other{n}"
                other.mkdir()
                shutil.copy2(a, other / "copy.NEF")
                self.assertEqual(self.bring_in(Source.FOLDER, other, managed=managed), {"added": 0, "duplicates": 0, "problems": [], "restored": 1})
                m.refresh_from_db()
                self.assertTrue(files.own(m.path))
                self.assertEqual((files.hash_file(m.path), m.state, m.votes.get().choice), (m.sha256, Media.ACTIVE, "share"))
                # Under its own name, if nothing else is there.
                self.assertEqual(Path(m.path).name == before, gone is moved)
                before = Path(m.path).name
        self.assertEqual(self.bring_in(Source.FOLDER, other), {"added": 0, "duplicates": 1, "problems": []})

    def test_one_from_a_drive_that_isnt_there_is_never_a_duplicate(self):
        drive = self.root / "drive"
        self.photos(1, drive)
        self.bring_in(Source.FOLDER, drive, managed=False)
        (self.root / "in").mkdir()
        shutil.copy2(drive / "DSC_0000.NEF", self.root / "in")
        drive.rename(self.root / "unplugged")
        result = self.bring_in(Source.FOLDER, self.root / "in", analyze=False)
        self.assertEqual((result["added"], result["duplicates"], len(result["problems"])), (0, 0, 1))
        self.assertIn("Connect the drive", result["problems"][0]["problem"])
        (self.root / "unplugged").rename(drive)
        self.assertEqual(self.bring_in(Source.FOLDER, self.root / "in", analyze=False)["duplicates"], 1)

    def test_rejects_in_the_trash_arent_added_again(self):
        self.photos(2)
        self.bring_in()
        m = Media.objects.first()
        Path(m.path).unlink()
        Media.objects.filter(id=m.id).update(state=Media.TRASHED)
        self.assertEqual(self.bring_in(), {"added": 0, "duplicates": 0, "problems": [], "rejected_before": 1})

    def test_new_photo_with_an_old_name_is_imported(self):
        p = self.photos(1)[0]
        self.bring_in()
        write_nef(p, 7, size=(1200, 800))
        self.assertEqual(self.bring_in()["added"], 1)
        self.assertEqual(Media.objects.count(), 2)

    def test_new_photo_with_an_old_name_and_size_is_imported(self):
        """After formatting a card a camera can start its numbers over, and many make every RAW the same size."""
        p, room = self.photos(1)[0], 1_000_000
        p.write_bytes(p.read_bytes().ljust(room, b"\0"))
        self.bring_in()
        self.assertEqual(self.bring_in(), {"added": 0, "duplicates": 0, "problems": []})
        write_nef(p, 7)
        p.write_bytes(p.read_bytes().ljust(room, b"\0"))
        os.utime(p, (p.stat().st_mtime + 86400,) * 2)
        self.assertEqual(self.bring_in()["added"], 1)
        self.assertEqual(Media.objects.count(), 2)


class TakeoutTest(SorterTest):
    def details(self, title, stamp=1777630000, lat=0.0):
        return json.dumps({"title": title, "photoTakenTime": {"timestamp": str(stamp)}, "geoData": {"latitude": lat, "longitude": lat}})

    def test_zip_with_details(self):
        src, z = self.root / "src", self.root / "takeout.zip"
        a, b, c = write_jpeg(src / "a.jpg", 1), write_jpeg(src / "b.jpg", 2), write_jpeg(src / "c.jpg", 3)
        with zipfile.ZipFile(z, "w") as f:
            f.write(a, "Takeout/Trip/IMG_1.jpg")
            f.writestr("Takeout/Trip/IMG_1.jpg.supplemental-metadata.json", self.details("IMG_1.jpg", lat=41.5))
            f.write(b, "Takeout/Trip/IMG_1(1).jpg")
            f.writestr("Takeout/Trip/IMG_1.jpg.supplemental-metadata(1).json", self.details("IMG_1.jpg", lat=12.5))
            f.write(c, "Takeout/Trip/IMG_1-edited.jpg")
            f.writestr("Takeout/Trip/metadata.json", '{"title": "Trip"}')
        self.assertEqual(self.bring_in(Source.TAKEOUT, z, analyze=False)["added"], 3)
        places = {m.origin.split("/")[-1]: m.latitude for m in Media.objects.all()}
        self.assertEqual(places, {"IMG_1.jpg": 41.5, "IMG_1(1).jpg": 12.5, "IMG_1-edited.jpg": 41.5})

    def test_shortened_names(self):
        title = "a" * 60 + ".jpg"
        index = importer.takeout_index([("T/x.json", lambda: self.details(title).encode())])
        self.assertEqual(importer.match(index, "T/" + "a" * 47 + ".jpg")["title"], title)
        self.assertEqual(importer.match(index, "T/other.jpg"), {})

    def test_damaged_zip(self):
        z = self.root / "bad.zip"
        z.write_bytes(b"not a zip")
        with self.assertRaisesMessage(UserError, "damaged or still downloading"):
            self.bring_in(Source.TAKEOUT, z)

    def test_notes_that_make_no_sense_dont_stop_the_rest(self):
        time, place = {"timestamp": "1777630000"}, {"latitude": 41.5, "longitude": 12.5}
        bad = [{"title": 5, "photoTakenTime": time}, {"title": None, "photoTakenTime": time}, {"title": "0.jpg", "photoTakenTime": "x"}, {"title": "0.jpg", "photoTakenTime": [1]},
               {"title": "0.jpg", "photoTakenTime": {"timestamp": "9" * 30}}, {"title": "0.jpg", "photoTakenTime": time, "geoData": [1]},
               *({"title": "0.jpg", "photoTakenTime": time, "geoData": {**place, "latitude": x}} for x in (None, "x", [1], True, float("nan"), 1e300, 91))]
        for n, notes in enumerate([*map(json.dumps, bad), "[" * 200_000]):
            with self.subTest(notes=notes[:80]):
                folder = self.root / f"t{n}"
                write_jpeg(folder / "0.jpg", 2 * n)
                write_jpeg(folder / "1.jpg", 2 * n + 1)
                (folder / "0.jpg.json").write_text(notes)
                (folder / "1.jpg.json").write_text(json.dumps({"title": "1.jpg", "photoTakenTime": time, "geoData": place}))
                result = self.bring_in(Source.TAKEOUT, folder, analyze=False)
                self.assertEqual((result["added"], result["problems"]), (2, []))
                self.assertEqual([m.latitude for m in Media.objects.filter(source__location=str(folder)).order_by("filename")], [None, 41.5])

    def test_camera_date_wins_over_takeout(self):
        write_jpeg(self.root / "t/a.jpg", when=datetime(2026, 5, 3, 9))
        (self.root / "t/a.jpg.json").write_text(self.details("a.jpg"))
        self.bring_in(Source.TAKEOUT, self.root / "t")
        self.assertEqual(Media.objects.get().taken_at, datetime(2026, 5, 3, 9))
