import os
import subprocess
import time
from pathlib import Path
from unittest import mock

from django.core.management import call_command
from django.test import override_settings

from media import archive, drives, files, finish, stop, system
from media.auth import UserError
from media.management.commands import worker
from media.models import Archived, Job, Media, Source, Trip, Vote
from media.system import linux, mac

from .base import quiet, write_jpeg, write_nef
from .images import DriveTest

HOME = "Trip archive/Lisbon"


class ArchiveTest(DriveTest):
    def setUp(self):
        super().setUp()
        self.photos(4)
        write_jpeg(self.card / "DCIM" / "DSC_0000.JPG", 0)
        self.bring_in()
        self.vote(["share", "album", "reject", "maybe"])
        finish.finish(self.trip, quiet)
        self.trip.refresh_from_db()

    def archive(self, image=None, originals=True, folder="Trip archive"):
        return archive.archive(self.trip, quiet, self.id_of(image), folder, originals)

    def on_drive(self, image=None, home=HOME):
        """What's in the trip's folder there, without the lists."""
        return {p.removeprefix(f"{home}/"): b for p, b in (image or self.disk).files().items() if "Checksums" not in p}

    def check_known(self, image=None):
        """Every file there is listed with the right sum, and nothing hidden is left."""
        a = self.trip.archives.get(drive=self.id_of(image))
        there = {files.same(f"{p}"): files.hashlib.sha256(b).hexdigest() for p, b in (image or self.disk).files().items()}
        self.assertEqual({files.same(f"{a.folder}/{f.path}"): f.sha256 for f in a.files.all()}, there)
        self.assertFalse(a.files.filter(named=False).exists())
        return a

    def test_album_and_originals_of_the_picks(self):
        out = self.archive()
        self.assertEqual((out["copied"], out["problems"], out["there"]), (5, [], 0))
        there = self.on_drive()
        self.assertEqual(sorted(there), ["Album/DSC_0000.jpg", "Album/DSC_0001.jpg", "Originals/DSC_0000.JPG", "Originals/DSC_0000.NEF", "Originals/DSC_0001.NEF"])
        self.assertEqual(there["Originals/DSC_0001.NEF"], (self.card / "DCIM/DSC_0001.NEF").read_bytes())
        self.check_known()
        # Anybody can check it later, without this app.
        home = self.disk.at / HOME
        lists = list(home.glob("Checksums*.txt"))
        r = subprocess.run(["shasum", "-a", "256", "-c", lists[0].name], cwd=home, capture_output=True, text=True)
        self.assertEqual((r.returncode, r.stdout.count(": OK"), r.stderr), (0, 5, ""))
        a = self.trip.archives.get()
        self.assertTrue(a.whole and a.archived_at and not a.making)

    def test_again_only_brings_what_is_new(self):
        self.archive(originals=False)
        self.assertEqual(len(self.on_drive()), 2)
        with mock.patch.object(drives, "hash_there", side_effect=AssertionError("Nothing has to be read")):
            again = self.archive(originals=False)
        self.assertEqual((again["copied"], again["there"]), (0, 2))
        self.assertEqual(len(list((self.disk.at / HOME).glob("Checksums*"))), 1)
        self.assertEqual(self.archive()["copied"], 3)
        self.assertEqual(len(list((self.disk.at / HOME).glob("Checksums*"))), 2)
        self.vote(["share", "album", "album", "maybe"])
        # Until the folders are made again, they say what's archived.
        self.assertEqual((self.archive()["copied"], archive.picks(self.trip)[1]), (0, {"unsure": 1, "unsorted": 0, "later": 1}))
        finish.finish(self.trip, quiet)
        self.trip.refresh_from_db()
        self.assertEqual(self.archive()["copied"], 2)
        self.check_known()

    def test_a_reject_stays_out_also_when_its_copy_is_still_there(self):
        self.vote(["share", "reject"])
        self.archive()
        self.assertEqual(sorted(self.on_drive()), ["Album/DSC_0000.jpg", "Originals/DSC_0000.JPG", "Originals/DSC_0000.NEF"])

    def test_what_changed_here_goes_next_to_what_is_there(self):
        self.archive()
        before = self.on_drive()
        m = self.trip.media.order_by("taken_at")[1]
        Media.objects.filter(id=m.id).update(orientation=6, orientation_source="manual")
        finish.finish(self.trip, quiet)
        self.assertEqual(self.archive()["copied"], 1)
        after = self.on_drive()
        self.assertEqual({p: after[p] for p in before}, before)
        self.assertEqual(after.keys() - before.keys(), {"Album/DSC_0001-2.jpg"})
        self.assertEqual(self.archive()["copied"], 0)
        self.assertEqual(self.guess(), 0)
        self.check_known()

    def guess(self):
        """What the page says would still be copied."""
        return next(d for d in archive.overview(self.trip)["drives"] if d["id"] == self.id_of())["left"]["originals"]

    def test_edited_on_the_drive(self):
        self.archive()
        home = self.disk.at / HOME
        (home / "Album/DSC_0001.jpg").write_bytes(b"edited")
        (home / "Originals/DSC_0001.NEF").write_bytes(b"damaged")
        (home / "Originals/DSC_0000.JPG").unlink()
        a = self.trip.archives.get()
        out = archive.check(self.trip, quiet, a.id)
        self.assertEqual((out["checked"], out["missing"], out["different"]), (6, 1, 2))
        self.assertEqual([p["file"] for p in out["problems"]], ["Album/DSC_0001.jpg", "Originals/DSC_0000.JPG", "Originals/DSC_0001.NEF"])
        # The owner's edit counts as the photo's, and an original has to be there as it was.
        again = self.archive()
        self.assertEqual((again["copied"], again["edited"]), (2, 1))
        there = self.on_drive()
        self.assertEqual((there["Album/DSC_0001.jpg"], there["Originals/DSC_0001.NEF"]), (b"edited", b"damaged"))
        self.assertEqual(there["Originals/DSC_0001-2.NEF"], (self.card / "DCIM/DSC_0001.NEF").read_bytes())
        self.assertIn("Originals/DSC_0000.JPG", there)
        self.assertEqual(self.archive()["copied"], 0)

    def test_check_reads_even_what_looks_the_same(self):
        self.archive()
        p = self.disk.at / HOME / "Originals/DSC_0001.NEF"
        st, data = p.stat(), bytearray(p.read_bytes())
        data[100] ^= 1
        p.write_bytes(data)
        os.utime(p, ns=(st.st_mtime_ns, st.st_mtime_ns))
        self.assertEqual(self.archive()["copied"], 0)
        self.assertEqual(archive.check(self.trip, quiet, self.trip.archives.get().id)["different"], 1)

    def test_a_divided_album_keeps_its_folders(self):
        finish.finish(self.trip, quiet, "days")
        self.archive(originals=False)
        self.assertEqual(sorted(self.on_drive()), ["Album/01 Friday 1 May/00 Friday 1 May.jpg", "Album/01 Friday 1 May/DSC_0000.jpg", "Album/01 Friday 1 May/DSC_0001.jpg"])
        finish.finish(self.trip, quiet, "")
        out = self.archive(originals=False)
        self.assertEqual((out["copied"], out["elsewhere"]), (0, 2))
        self.check_known()

    def test_a_folder_that_is_somebody_elses(self):
        theirs = self.disk.at / HOME / "Album/DSC_0000.jpg"
        theirs.parent.mkdir(parents=True)
        theirs.write_bytes(b"theirs")
        self.archive()
        self.assertEqual(self.trip.archives.get().folder, "Trip archive/Lisbon-2")
        self.assertEqual(theirs.read_bytes(), b"theirs")
        # A name taken in the trip's own folder is left alone too.
        own = self.disk.at / "Trip archive/Lisbon-2/Album/DSC_0002.jpg"
        own.write_bytes(b"mine")
        self.vote(["share", "album", "album"])
        finish.finish(self.trip, quiet)
        self.archive()
        self.assertEqual(own.read_bytes(), b"mine")
        self.assertTrue(own.with_name("DSC_0002-2.jpg").exists())

    def test_a_link_never_leads_back_to_this_mac(self):
        elsewhere = self.root / "elsewhere"
        elsewhere.mkdir()
        (self.disk.at / "Trip archive").symlink_to(elsewhere)
        with self.assertRaisesMessage(UserError, "isn't a folder there"):
            self.archive()
        (self.disk.at / "Trip archive").unlink()
        self.archive(originals=False)
        (self.disk.at / HOME / "Originals").symlink_to(elsewhere)
        self.assertEqual(len(self.archive()["problems"]), 3)
        self.assertEqual(list(elsewhere.iterdir()), [])

    def test_a_file_that_changes_while_it_is_copied(self):
        m = self.trip.media.order_by("taken_at")[1]
        real = system.settle

        def meanwhile(f):
            if not isinstance(f, int) and f.tell() == m.size:
                with open(m.path, "ab") as g:
                    g.write(b"more")
            real(f)
        with mock.patch.object(system, "settle", meanwhile):
            out = self.archive()
        self.assertEqual([p["file"] for p in out["problems"]], ["DSC_0001.NEF"])
        self.assertNotIn("Originals/DSC_0001.NEF", self.on_drive())
        self.assertFalse(self.trip.archives.get().whole)
        # It isn't what was imported anymore, whenever it's tried.
        self.assertIn("isn't the file that was imported", self.archive()["problems"][0]["problem"])
        self.check_known()

    def test_a_drive_that_gives_back_something_else(self):
        real = drives.hash_there
        with mock.patch.object(drives, "hash_there", lambda p: "0" * 64 if Path(p).name.startswith(".trip") else real(p)):
            out = self.archive()
        self.assertEqual((out["copied"], self.on_drive()), (0, {}))
        self.assertIn("may be failing", out["problems"][0]["problem"])

    def test_an_original_that_is_not_here(self):
        linked = self.root / "linked"
        write_nef(linked / "A.NEF", 30)
        self.bring_in(Source.FOLDER, linked, managed=False)
        m = Media.objects.get(filename="A.NEF")
        Vote.objects.create(person=self.owner, media=m, choice="album")
        finish.finish(self.trip, quiet)
        os.rename(linked, self.root / "away")
        out = self.archive()
        self.assertEqual([p["file"] for p in out["problems"]], ["A.NEF"])
        os.rename(self.root / "away", linked)
        self.assertEqual((self.archive()["copied"], self.trip.archives.get().whole), (1, True))
        # Once it's there, it doesn't matter that this one is away.
        os.rename(linked, self.root / "away")
        self.assertEqual(self.archive()["problems"], [])

    # The drive itself

    def pulled(self, after, do):
        """Archive, with something happening to the drive in the middle of a file."""
        real, seen = system.settle, []

        def settle(f):
            seen.append(f)
            if len(seen) == after:
                do()
            real(f)
        with mock.patch.object(system, "settle", settle):
            return self.archive()

    def test_pulled_out_halfway(self):
        drive = self.id_of()
        for after in (1, 3):
            with self.assertRaisesMessage(UserError, "was disconnected"):
                self.pulled(after, self.disk.pull_out)
            # Its folder is an ordinary one on this Mac now, and nothing may be written there.
            self.assertEqual(list(self.disk.at.iterdir()), [])
            with self.assertRaisesMessage(UserError, "isn't connected"):
                archive.archive(self.trip, quiet, drive, "Trip archive", True)
            self.assertFalse(self.trip.archives.get().whole)
            self.disk.plug_in()
        self.assertEqual(self.archive()["problems"], [])
        self.assertEqual(len(self.on_drive()), 5)
        self.check_known()

    def test_another_drive_with_the_same_name(self):
        other = self.drive("Old photos", at="Old photos 1")
        self.assertNotEqual(self.id_of(), self.id_of(other))

        def swap():
            self.disk.pull_out()
            other.pull_out()
            other.plug_in(at=self.disk.at.name)
        with self.assertRaisesMessage(UserError, "was disconnected"):
            self.pulled(2, swap)
        self.assertEqual(other.files(), {})
        # In its place, it isn't taken for it later either.
        a = self.trip.archives.get()
        with self.assertRaisesMessage(UserError, "isn't connected"):
            archive.check(self.trip, quiet, a.id)
        self.assertFalse(archive.overview(self.trip)["archives"][0]["connected"])
        other.pull_out()
        self.disk.plug_in()
        self.assertEqual(self.archive()["problems"], [])
        self.check_known()

    def test_renamed(self):
        image = self.drive("Before")
        self.archive(image)
        subprocess.run(["diskutil", "rename", str(image.at), "After"], check=True, capture_output=True)
        self.asked_again()
        # Only its ID counts, wherever it shows up.
        image.pull_out()
        image.plug_in(at="After")
        self.assertEqual(self.archive(image)["copied"], 0)
        self.assertEqual(self.trip.archives.get().name, "After")

    def test_full(self):
        with mock.patch.object(archive, "SPARE", 1 << 40), self.assertRaisesMessage(UserError, "Nothing was copied"):
            self.archive()
        self.assertEqual(self.on_drive(), {})
        image = self.drive("SMALL", "msdos", size="40m")

        def fill():
            with open(image.at / "big", "wb") as f:
                try:
                    while True:
                        f.write(b"x" * (1 << 20))
                        f.flush()
                except OSError:
                    pass
        with mock.patch.object(archive, "SPARE", 0):
            original, seen = drives.Drive.folder, []

            def folder(drive, at, make=True):
                seen.append(at)
                if len(seen) == 5:
                    fill()
                return original(drive, at, make)
            with mock.patch.object(drives.Drive, "folder", folder), self.assertRaisesMessage(UserError, "SMALL is full"):
                self.archive(image)
            (image.at / "big").unlink()
            self.assertEqual(self.archive(image)["problems"], [])
        self.check_known(image)

    def test_formats_from_windows(self):
        """Names, exact times and large files are different there."""
        odd = self.root / "odd"
        write_jpeg(odd / 'Who? "me" 1:2.JPG', 40)
        write_jpeg(odd / "Café.JPG", 41)
        self.bring_in(Source.FOLDER, odd)
        for m in Media.objects.filter(source__location=str(odd)):
            Vote.objects.create(person=self.owner, media=m, choice="album")
        finish.finish(self.trip, quiet)
        for kind in ("msdos", "exfat"):
            with self.subTest(kind):
                image = self.drive(f"Win {kind}", kind)
                self.assertEqual(self.archive(image)["problems"], [])
                a = self.check_known(image)
                self.assertTrue(a.files.filter(path__startswith="Album/Who- -me- 1-2").exists(), list(a.files.values_list("path", flat=True)))
                image.pull_out()
                image.plug_in()
                self.assertEqual((self.archive(image)["copied"], len(list((image.at / HOME).glob("Checksums*")))), (0, 1))
        with mock.patch.dict(drives.MOST, {"msdos": 1000}):
            image = self.drive("TINY", "msdos")
            about = next(d for d in archive.overview(self.trip)["drives"] if d["name"] == "TINY")
            out = self.archive(image)
        self.assertGreater(about["too_big"], 5)
        self.assertEqual((out["copied"], len(out["problems"])), (0, about["too_big"]))
        self.assertIn("takes files up to 4 GB", out["problems"][0]["problem"])

    # Interruptions

    def test_the_app_closing_at_any_point(self):
        """After each step that leaves a trace, on the drive or in the database."""
        steps = [(system, "settle"), (os, "utime"), (Archived, "save"), (files, "give_name"), (files, "sync_folder"), (archive.Copying, "record")]
        for owner, name in steps:
            for after in (False, True):
                for nth in (1, 4):
                    with self.subTest(name, after=after, nth=nth):
                        real, seen = getattr(owner, name), []

                        def closing(*args, **kwargs):
                            seen.append(1)
                            if len(seen) == nth and not after:
                                raise KeyboardInterrupt
                            out = real(*args, **kwargs)
                            if len(seen) == nth:
                                raise KeyboardInterrupt
                            return out
                        # A process that's killed cleans nothing up.
                        with mock.patch.object(owner, name, closing), mock.patch.object(Path, "unlink", lambda *a, **k: None), self.assertRaises(KeyboardInterrupt):
                            self.archive()
                        self.assertEqual(self.archive()["problems"], [])
                        self.assertEqual(len(self.on_drive()), 5)
                        self.check_known()
                        self.empty()
                        self.trip.archives.all().delete()

    def test_stopping(self):
        real, seen = stop.check, []

        def check():
            seen.append(1)
            if len(seen) == limit:
                raise stop.Stopped
            real()
        limit, stopped = 1, True
        while stopped:
            seen.clear()
            with mock.patch.object(stop, "check", check):
                stopped = self.archive()["stopped"]
            self.assertEqual(self.trip.archives.get().whole, not stopped, limit)
            self.check_known()
            self.assertEqual((self.archive()["problems"], len(self.on_drive())), ([], 5))
            self.check_known()
            self.empty()
            self.trip.archives.all().delete()
            limit += 3
        self.assertGreater(limit, 20)

    def test_a_live_photo_stays_together(self):
        stills = self.trip.media.order_by("taken_at")
        photo, clip = stills[0], stills[3]
        clip.still, clip.kind = photo, Media.VIDEO
        clip.save()
        finish.finish(self.trip, quiet)
        self.archive()
        self.assertEqual({p for p in self.on_drive() if "0000" in p}, {"Album/DSC_0000.jpg", *(f"Originals/DSC_0000{e}" for e in (".NEF", ".JPG"))} | {"Originals/DSC_0000-2.NEF"})

    def test_two_photos_with_one_name(self):
        other = self.root / "other"
        write_nef(other / "DSC_0001.NEF", 60)
        (other / "DSC_0001.xmp").write_text("notes")
        self.bring_in(Source.FOLDER, other, managed=False)
        m = Media.objects.get(source__location=str(other))
        Vote.objects.create(person=self.owner, media=m, choice="album")
        finish.finish(self.trip, quiet)
        self.archive()
        there = self.on_drive()
        self.assertEqual(there[f"Originals/DSC_0001-{m.id}.xmp"], b"notes")
        self.assertEqual(files.hashlib.sha256(there[f"Originals/DSC_0001-{m.id}.NEF"]).hexdigest(), m.sha256)
        self.check_known()


class DrivesTest(DriveTest):
    """Which drives can be used."""
    def about(self, image=None, **changes):
        all_ = [{**d, **(changes if d["path"] == str((image or self.disk).at) else {})} for d in system.externals()]
        with mock.patch.object(system, "externals", lambda quick=False: all_):
            d = next(d for d in all_ if d["path"] == str((image or self.disk).at))
            why = drives.why_not(self.trip, d, all_)
            if why:
                # The same ID twice and none at all are told in other words.
                with self.assertRaisesMessage(UserError, "same ID" if "same ID" in why else why if d["id"] else "isn't connected"):
                    drives.usable(self.trip, d["id"])
            return why

    def test_what_macos_says(self):
        d = next(iter(system.externals()))
        self.assertEqual((d["name"], d["path"], d["format"], d["writable"], d["inside"], d["image"], d["backup"]), ("Old photos", str(self.disk.at), "apfs", True, False, False, False))
        self.assertRegex(d["id"], r"^[0-9A-F-]{36}$")
        self.assertRegex(d["disks"][0], r"^disk\d+$")
        self.assertEqual(self.about(), "")
        # The app itself has no way to take a disk image for a drive.
        self.asked_again()
        with mock.patch.object(mac, "IMAGES", False):
            self.assertIn("disk image", self.about())

    def test_refused(self):
        for changes, why in (({"inside": True}, "own disk"), ({"backup": True}, "Time Machine"), ({"backup": None}, "couldn't find out"), ({"id": ""}, "no ID"),
                             ({"writable": False, "format": "ntfs"}, "NTFS")):
            with self.subTest(why):
                self.assertIn(why, self.about(**changes))
        with override_settings(WORKSPACE=self.disk.at):
            self.assertIn("keeps its trips on it", self.about())
        (self.disk.at / "Backups.backupdb").mkdir()
        self.asked_again()
        self.assertIn("Time Machine", self.about())

    def test_only_read(self):
        image = self.drive("Locked")
        image.pull_out()
        image.plug_in("-readonly")
        self.assertIn("only read it", self.about(image))

    def test_two_with_the_same_id(self):
        image = self.drive("Clone")
        self.assertIn("same ID", self.about(image, id=self.id_of()))

    def test_where_the_photos_came_from(self):
        self.photos(3, self.disk.at / "DCIM")
        self.bring_in(location=self.disk.at)
        self.assertIn("imported from it", self.about())
        # Also when it's called something else by now, and only that one.
        for what in (self.trip.sources, self.trip.media):
            for row in what.all():
                name = "location" if hasattr(row, "location") else "origin"
                setattr(row, name, getattr(row, name).replace("Old photos", "Before"))
                row.save()
        self.assertIn("imported from it", self.about())
        self.assertEqual(self.about(self.drive("Another")), "")

    def test_folders(self):
        self.assertEqual([drives.inside(f) for f in ("", "Trips", "A/B c")], ["", "Trips", "A/B c"])
        for bad in ("/etc", "../x", "A/../../x", ".Trashes", "A/.hidden"):
            with self.subTest(bad), self.assertRaises(UserError):
                drives.inside(bad)
        (self.disk.at / "A").mkdir()
        self.assertEqual([drives.chosen(p)[1] for p in (self.disk.at, self.disk.at / "A")], ["", "A"])
        with self.assertRaisesMessage(UserError, "isn't on an external drive"):
            drives.chosen(self.root)


class ArchiveTaskTest(DriveTest):
    """Through the app's own addresses and the worker."""
    def setUp(self):
        super().setUp()
        self.photos(2)
        self.bring_in()
        self.sign_in()
        self.url = f"/api/trips/{self.trip.id}/archive"
        self.flag = False
        for p in (mock.patch.object(worker, "asked", lambda job: self.flag), mock.patch.object(stop, "EVERY", .02), mock.patch("media.helper.build")):
            p.start()
            self.addCleanup(p.stop)

    def finished(self):
        self.vote(["album", "album"])
        finish.finish(self.trip, quiet)

    def work(self):
        call_command("worker", once=True)
        return self.trip.jobs.order_by("-id").first()

    def start(self, **more):
        return self.post(self.url, {"action": "start", "drive": self.id_of(), "folder": "Trip archive", **more})

    def test_from_start_to_finder(self):
        self.assertEqual((self.start().status_code, self.client.get(self.url).json()["left_out"]), (400, {}))
        self.finished()
        about = self.client.get(self.url).json()
        drive = about["drives"][0]
        self.assertEqual((about["cant"], drive["name"], drive["why"], drive["folder"], about["archives"]), ("", "Old photos", "", "Trip archive", []))
        self.assertEqual({k: s["files"] for k, s in about["sizes"].items()}, {"album": 2, "originals": 4})
        self.assertGreater(drive["left"]["originals"], drive["left"]["album"])
        self.assertEqual(self.start().status_code, 200)
        job = self.work()
        self.assertEqual((job.state, job.error, job.result["copied"]), ("done", "", 4))
        about = self.client.get(self.url).json()
        a = about["archives"][0]
        self.assertEqual((about["drives"][0]["left"], a["connected"], a["whole"], a["files"], a["originals"]), ({"album": 0, "originals": 0}, True, True, 4, True))
        self.assertEqual(self.post(self.url, {"action": "check", "archive": a["id"]}).status_code, 200)
        self.assertEqual((self.work().result["checked"], self.client.get(self.url).json()["archives"][0]["damage"]), (5, []))
        with mock.patch.object(system, "reveal") as reveal:
            self.assertEqual(self.post(self.url, {"action": "show", "archive": a["id"]}).status_code, 200)
        self.assertEqual(str(reveal.call_args[0][0]), f"{self.disk.at}/Trip archive/Lisbon")
        self.disk.pull_out()
        self.addCleanup(self.disk.plug_in)
        self.assertFalse(self.client.get(self.url).json()["archives"][0]["connected"])
        for action in ("check", "show"):
            self.assertIn("isn't connected", self.post(self.url, {"action": action, "archive": a["id"]}).json()["error"])

    def test_picking_a_folder(self):
        (self.disk.at / "Trips").mkdir()
        for path, answer in ((str(self.disk.at / "Trips"), {"drive": self.id_of(), "folder": "Trips"}), ("", {"drive": None})):
            with mock.patch.object(system, "choose", return_value=path):
                self.assertEqual(self.post(self.url, {"action": "folder"}).json(), answer)
        with mock.patch.object(system, "choose", return_value=str(self.root)):
            self.assertEqual(self.post(self.url, {"action": "folder"}).status_code, 400)
        self.finished()
        self.start(folder="Trips", originals=False)
        self.assertEqual((self.work().state, self.client.get(self.url).json()["drives"][0]["folder"]), ("done", "Trips"))
        self.assertEqual(self.start(folder="../x").status_code, 400)

    def test_another_trips_archive(self):
        self.finished()
        self.start()
        self.work()
        other = Trip.objects.create(name="Porto")
        r = self.post(f"/api/trips/{other.id}/archive", {"action": "check", "archive": self.trip.archives.get().id})
        self.assertEqual(r.status_code, 404)

    def test_stopping_a_task(self):
        self.finished()
        self.start()
        job = Job.objects.get(kind="archive")
        # Still in line.
        self.assertEqual(self.post(f"/api/jobs/{job.id}/stop").json(), {"state": "stopped"})
        self.assertEqual(self.disk.files(), {})
        self.start()
        real = archive.Copying.put

        def put(*args):
            out = real(*args)
            self.post(f"/api/jobs/{self.trip.jobs.order_by('-id').first().id}/stop")
            self.flag = True
            time.sleep(.2)
            return out
        with mock.patch.object(archive.Copying, "put", put):
            job = self.work()
        self.assertEqual((job.state, job.result["copied"], job.result["stopped"]), ("stopped", 1, True))
        # The app was closed before it noticed.
        self.flag = False
        Job.objects.filter(id=job.id).update(state=Job.STOPPING)
        worker.recover()
        job.refresh_from_db()
        self.assertEqual(job.state, "stopped")
        self.start()
        self.assertEqual((self.work().state, self.trip.archives.get().whole), ("done", True))

    def test_somewhere_without_drives(self):
        self.finished()
        with mock.patch.object(system, "externals", linux.externals):
            about = self.client.get(self.url).json()
            self.assertEqual((about["drives"], "can't archive" in about["cant"]), ([], True))
            self.assertEqual(self.post(self.url, {"action": "start", "drive": "x", "folder": ""}).status_code, 400)
