"""The whole life of two trips, in any order, while everything around the app goes wrong. Whatever happens, no photo may be lost and nothing may get stuck.

The real server and worker run as processes of their own (`stage.py`) and are really killed. The Mac's disk, a card and two drives are small disk images,
so they can be full, pulled out, or lose what wasn't written yet like in a power cut. What's checked is never asked of the app: this has its own list of
what's in every file, and looks for each of them on every disk after each step.

A few steps by default. SORTER_RANDOM=600 runs it for ten minutes, and SORTER_SEED repeats the choices of one run. Kills come at another moment each time.
"""
import collections
import contextlib
import fcntl
import hashlib
import http.client
import json
import os
import random
import re
import signal
import shutil
import sqlite3
import stat
import subprocess
import sys
import tempfile
import threading
import time
import traceback
import unicodedata
from datetime import datetime, timedelta
from pathlib import Path
from unittest import TestCase

from PIL import Image as Picture

from . import images
from .base import write_jpeg, write_nef
from .fake_drive import CHANGING, READING, FakeDrive

HERE = Path(__file__).resolve().parent
BACKEND = HERE.parent.parent
KEPT = ("share", "album")
PIECE = 4 << 20
LIVE = "0A1B2C3D-0000-4000-8000-{:012}"


class Dead(Exception):
    """The server closed in the middle of a request, so nobody knows if it did it."""


def sha_of(data):
    return hashlib.sha256(data).hexdigest()


def plain(name):
    return unicodedata.normalize("NFC", str(name)).casefold()


def written(path, data, at=None):
    """Write a file so that it's really on its disk, like one that was there for a while."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    if at:
        os.utime(path, (at, at))
    settled(path.parent)
    return sha_of(data)


def settled(folder):
    """What the test itself does is there after a power cut."""
    fd = os.open(folder, os.O_RDONLY)
    fcntl.fcntl(fd, fcntl.F_FULLFSYNC)
    os.close(fd)


class Program:
    """The server or the worker."""

    def __init__(self, role, env, log):
        self.role, self.port, self.log = role, 0, log
        self.p = subprocess.Popen([sys.executable, "-m", "media.tests.stage", role], cwd=BACKEND, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=log, text=True)

    def tell(self, *words):
        with contextlib.suppress(BrokenPipeError):
            self.p.stdin.write(" ".join(map(str, words)) + "\n")
            self.p.stdin.flush()

    def hear(self, word):
        while said := self.p.stdout.readline():
            if said.startswith(word):
                return said.removeprefix(word).strip()
        raise Dead

    def go(self):
        self.hear("ready")
        self.tell("go")
        if self.role == "server":
            self.port = int(self.hear("port"))
        return self

    def alive(self):
        return self.p.poll() is None

    def kill(self):
        self.p.kill()
        self.p.wait()
        for pipe in (self.p.stdin, self.p.stdout):
            with contextlib.suppress(BrokenPipeError):
                pipe.close()


class Life:
    """The computer, what's plugged into it, and what its owner knows."""

    def __init__(self, dice, folder):
        self.dice, self.folder, self.shots, self.story, self.faults = dice, folder, 0, [], []
        self.programs, self.spare, self.log = {}, {}, open(folder / "log", "w")
        self.disk = self.card = self.drive = self.twin = None

    def set_up(self):
        dice, folder = self.dice, self.folder
        (folder / "volumes").mkdir()
        self.disk = images.Image(folder, "Mac", size="600m")
        self.disk.at = folder / "mac"
        self.disk.plug_in()
        self.card = images.Image(folder, "CARD", "exfat", "40m").plug_in()
        self.drive = images.Image(folder, "Old photos", dice.choice(["apfs", "exfat"]), "200m").plug_in()
        # Another drive with the same name.
        self.twin = images.Image(folder, "Old photos", "apfs", "40m")
        self.mac, self.camera, self.phone = self.disk.at, folder / "camera", folder / "phone"
        self.data, self.ws, self.pictures, self.trash = (self.mac / n for n in ("data", "ws", "pictures", "Trash"))
        for p in (self.data, self.ws, self.pictures, self.trash, self.camera / "DCIM", self.phone, self.card.at / "DCIM"):
            p.mkdir(parents=True)
        # The owner's Google Drive, with a folder of photos, and what each file in it has to be: {ID: (what's in it, name)}.
        self.cloud = FakeDrive()
        self.cloud.page = 50
        self.shelf, self.in_cloud, self.cloud_trash = self.cloud.add("Shots"), {}, set()
        # {what's in a file: what it is}, for every photo that ever was, and for what the owner changed in the app's folders.
        self.originals, self.edits = {}, {}
        # Contents that this test itself destroyed everywhere, and files here that it changed.
        self.hurt, self.touched = set(), set()
        # What the owner's things hold as far as nobody but the owner changed them, and what they held when they were last seen.
        self.on_card, self.on_camera, self.on_drive, self.last_seen = {}, {}, {}, {}
        self.said, self.typical, self.did, self.before, self.bad, self.clocks = {}, {}, collections.Counter(), {}, set(), {}
        # What became of each photo in the app, step by step, and the ones something's wrong with.
        self.past, self.wrong = collections.defaultdict(list), set()
        helper = folder / "helper"
        helper.write_text(f"#!{sys.executable} -IS\n{(HERE / 'stage_helper.py').read_text()}")
        helper.chmod(0o755)
        Picture.new("RGB", (320, 240), "gray").save(folder / "frame.jpg", quality=80)
        look = folder / "Warm Rec709.cube"
        look.write_text('TITLE "Warm Rec709"\nLUT_3D_SIZE 2\n' + "".join(f"{r} {g * .9} {b * .8}\n" for b in (0, 1) for g in (0, 1) for r in (0, 1)))
        about = {"mac": self.mac, "volumes": folder / "volumes", "trash": self.trash, "camera": self.camera, "google": folder / "google", "helper": helper, "look": look, "frame": folder / "frame.jpg", "cloud": json.dumps(self.cloud.addresses())}
        self.env = {**os.environ, "SORTER_DATA": str(self.data), "SORTER_WORKSPACE": str(self.ws), "STAGE": json.dumps({k: str(v) for k, v in about.items()}),
                    "DJANGO_SETTINGS_MODULE": "config.settings", "PYTHONWARNINGS": "ignore"}
        r = subprocess.run([sys.executable, "-m", "media.tests.stage", "setup"], cwd=BACKEND, env=self.env, stdin=subprocess.PIPE, capture_output=True, text=True)
        assert r.returncode == 0, r.stderr
        self.owner, self.friend = json.loads(r.stdout.splitlines()[-1])
        written(self.data / "google-app.json", b'{"client_id": "id", "client_secret": "s"}')
        written(self.data / "google-login.json", b'{"refresh_token": "r"}')
        for name, may in (("drive", READING), ("drive-tidy", CHANGING)):
            self.cloud.refresh[name] = may
            written(self.data / f"{name}-login.json", json.dumps({"refresh_token": name, "name": "sam@example.com"}).encode())

    def close(self):
        for p in [*self.programs.values(), *self.spare.values()]:
            p.kill()
        self.log.close()
        self.cloud.close()
        for i in filter(None, (self.twin, self.drive, self.card, self.disk)):
            with contextlib.suppress(RuntimeError):
                i.pull_out()

    def say(self, *words):
        self.story.append(" ".join(map(str, words)))
        if os.environ.get("SORTER_STORY"):
            print(f"{time.monotonic() % 1000:.2f}", self.story[-1], flush=True)

    # The app

    def start(self):
        """Whatever isn't running. The next one of each is already getting ready, because loading everything takes a second."""
        for role in ("server", "worker"):
            if role in self.programs and self.programs[role].alive():
                continue
            if role in self.programs:
                self.programs[role].kill()
            self.programs[role] = self.spare.pop(role, None) or Program(role, self.env, self.log)
        for p in self.programs.values():
            if not p.port and p.role == "server" or p.role == "worker" and not getattr(p, "begun", False):
                p.go()
                p.begun = True

    def warm(self):
        for role in ("server", "worker"):
            if role not in self.spare:
                self.spare[role] = Program(role, self.env, self.log)

    def died(self):
        return [role for role, p in self.programs.items() if not p.alive()]

    def ask(self, method, path, data=None, who=None, timeout=60, **headers):
        """Returns (status, answer)."""
        c = http.client.HTTPConnection("127.0.0.1", self.programs["server"].port, timeout=timeout)
        body = data if isinstance(data, bytes) else json.dumps(data or {}) if method != "GET" else None
        kind = "application/octet-stream" if isinstance(data, bytes) else "application/json"
        try:
            c.request(method, path, body, {"Cookie": f"trip_sorter={who or self.owner}", "Content-Type": kind, **{k.replace("_", "-"): v for k, v in headers.items()}})
            r = c.getresponse()
            text = r.read()
        except (OSError, http.client.HTTPException) as e:
            raise Dead(str(e)) from None
        finally:
            c.close()
        if r.status >= 500:
            self.say(f"{r.status} for {path}")
        try:
            return r.status, json.loads(text)
        except ValueError:
            return r.status, {}

    def rows(self, query, *args):
        """Straight from the database, without the app."""
        db = sqlite3.connect(self.data / "sorter.sqlite3", timeout=30)
        db.row_factory = sqlite3.Row
        try:
            return [dict(r) for r in db.execute(query, args)]
        finally:
            db.close()

    def finishes(self, trip=None):
        """The log of every finish that's in the database, the last one first. Its newest lines can still be in rows of their own, after an interruption."""
        out = []
        for a in self.rows("select id, trip_id, undone_at, details from media_action where kind = 'finish' order by id desc"):
            details = json.loads(a["details"])
            for step in self.rows("select details from media_action where kind = ? order by id", f"step:{a['id']}"):
                step = json.loads(step["details"])
                details[step["key"]] = details[step["key"]][:step["from"]] + step["rows"]
            if trip is None or a["trip_id"] == trip and a["undone_at"] is None:
                out.append(details)
        return out

    def settling(self):
        """Whether the worker is still busy with what an interruption left. Until then files can be on their way, and nothing the app says about them counts."""
        return not (self.folder / f"recovered-{self.programs['worker'].p.pid}").exists()

    def quiet(self, seconds=60):
        """Wait until no task is left. Returns the ones that never ended."""
        until = time.monotonic() + seconds
        while time.monotonic() < until and "worker" not in self.died():
            with contextlib.suppress(sqlite3.OperationalError):
                left = self.rows("select id, kind, state from media_job where state in ('queued', 'running', 'stopping')")
                if not left and not self.waiting() and not self.settling():
                    return []
            time.sleep(.05)
        if (self.mac / "filler").exists():
            # It can't even be read then.
            return []
        return self.rows("select id, kind, state from media_job where state in ('queued', 'running', 'stopping')") or \
            ([{"kind": "from the phone"}] if self.waiting() else [{"kind": "what an interruption left"}] if self.settling() and "worker" not in self.died() else [])

    def waiting(self):
        """Whether files from a phone still wait to be imported."""
        for p in (self.data / "received").glob("*/*.json"):
            about = json.loads(p.read_text())
            if not about["state"] and (p.with_suffix(".sums")).exists() and os.path.getsize(p.with_suffix(Path(about["name"]).suffix)) >= about["size"]:
                return True
        return False

    # The owner's things

    def new_shots(self, folder, n, tell=None):
        """Photos of every kind, as a camera or a phone would leave them. Returns {path: what's in it}."""
        out = {}
        for _ in range(n):
            self.shots += 1
            i, when = self.shots, datetime(2026, 5, 1, 9) + timedelta(minutes=17 * self.shots)
            # Cameras use names again.
            name = self.dice.choice([f"DSC_{i % 7:04}", f"DSC_{i:04}", f"Café {i % 5}", f"IMG_{i:04}"])
            kind = self.dice.choice(["jpeg", "jpeg", "raw", "raw and jpeg", "raw and all", "live"])
            made = {}
            work = self.folder / "work"
            shutil.rmtree(work, ignore_errors=True)
            if kind == "jpeg":
                write_jpeg(work / f"{name}.JPG", i, when=when)
            elif kind == "live":
                from .test_live import apple_note, write_clip
                from .base import exif_for, picture
                work.mkdir()
                exif = exif_for(when=when)
                exif.get_ifd(34665)[37500] = apple_note(LIVE.format(i))
                picture(i).save(work / f"{name}.JPG", "JPEG", quality=80, exif=exif)
                clip = self.folder / "clip.mp4"
                if not clip.exists():
                    write_clip(clip)
                said = f"LIVE:{LIVE.format(i)}".encode()
                (work / f"{name}.MP4").write_bytes(clip.read_bytes() + (len(said) + 8).to_bytes(4, "big") + b"free" + said)
            else:
                write_nef(work / f"{name}.NEF", i, when=when)
                if "and" in kind:
                    write_jpeg(work / f"{name}.JPG", i, when=when)
                if "all" in kind:
                    (work / f"{name}.xmp").write_text(f"<x>notes on {i}</x>")
            if any(plain(name) == plain(p.stem) for p in folder.iterdir()):
                # This folder has the name already, so the camera goes on to the next one.
                folder = folder.parent / f"{folder.name}-{i}"
                folder.mkdir()
            for p in sorted(work.iterdir()):
                data = p.read_bytes()
                made[folder / p.name] = written(folder / p.name, data, when.timestamp())
            for p, sha in made.items():
                self.originals[sha] = p.name
            out |= made
        return out

    def where(self):
        """{what's in it: [each file that has it]} on every disk. For one that isn't connected, what it had when it was last seen."""
        out = collections.defaultdict(list)
        places = {"mac": self.mac, "camera": self.camera, **({"card": self.card.at} if self.card.device else {}), **({"drive": self.drive.at} if self.drive.device else {})}
        for name, top in places.items():
            seen = self.last_seen[name] = {}
            for folder, dirs, names in os.walk(top):
                dirs[:] = [d for d in dirs if not d.startswith((".fsev", ".Spot", ".Trash", ".Temp")) and not (d == "cache" and folder == str(self.data))]
                for p in (Path(folder, n) for n in names if not n.startswith(("sorter.sqlite3", "._"))):
                    try:
                        if stat.S_ISREG(p.lstat().st_mode):
                            seen[p] = sha_of(p.read_bytes())
                    except FileNotFoundError:
                        # It moved just now.
                        continue
        for seen in self.last_seen.values():
            for p, sha in seen.items():
                out[sha].append(p)
        for f in list(self.cloud.files.values()):
            # What the app put there itself is no excuse for losing it here.
            if f["data"] is not None and not f.get("appProperties"):
                out[sha_of(f["data"])].append((self.trash if f["trashed"] else self.folder) / "google drive" / f["id"] / f["name"])
        return out

    def everywhere_else(self, sha, but):
        """Whether these contents are in another whole file with a name, so that one can be destroyed."""
        return [p for p in self.where().get(sha, []) if p != but and not p.name.startswith(".") and ".making-" not in str(p) and self.trash not in p.parents]

    def ours(self, *folders):
        """Files with a name in a trip's folders."""
        out = []
        for top in (self.ws / "Photos/02 Trips", self.ws / "Videos/02 Trips"):
            for folder, dirs, names in os.walk(top):
                dirs[:] = [d for d in dirs if not d.startswith(".")]
                if any(f"/{f}" in folder for f in folders):
                    out += [Path(folder, n) for n in names if not n.startswith(".")]
        return sorted(out)

    # What can go wrong

    def fill_up(self):
        """Leave the Mac's disk with next to nothing, or a little more."""
        # Taken first and given back after, because a full disk can't even make a file shorter.
        room = self.mac / "room"
        room.write_bytes(b"\0" * self.dice.choice([1, 1, 60_000, 300_000, 900_000]))
        settled(self.mac)
        with open(self.mac / "filler", "wb", buffering=0) as f:
            for size in (1 << 22, 1 << 16, 1 << 12):
                with contextlib.suppress(OSError):
                    while True:
                        f.write(b"\0" * size)
                        os.fsync(f.fileno())
        room.unlink()
        self.say(f"disk full: {shutil.disk_usage(self.mac).free >> 10} KB left")

    def lock(self):
        """Locked in Finder, or in a folder where nothing can be written."""
        there = [p for p in self.ours("Originals", "Rejects", "Album", "Share", "Media") if not p.is_symlink()]
        if not there:
            return
        p = self.dice.choice(there)
        if self.dice.random() < .5:
            os.chflags(p, stat.UF_IMMUTABLE)
            self.faults.append(lambda: p.exists() and os.chflags(p, 0))
        else:
            p = p.parent
            os.chmod(p, 0o555)
            self.faults.append(lambda: p.exists() and os.chmod(p, 0o755))
        self.say("locked", p.relative_to(self.ws))

    def unlock(self):
        for undo in self.faults:
            undo()
        self.faults = []
        # One that was locked can have another name by now.
        for p in self.mac.rglob("*"):
            with contextlib.suppress(OSError):
                if p.lstat().st_flags & stat.UF_IMMUTABLE:
                    os.chflags(p, 0)
        (self.mac / "filler").unlink(missing_ok=True)
        settled(self.mac)

    def power_cut(self):
        """What's on the disk at this moment is all there will be. What the Mac still had in memory is gone."""
        for p in self.programs.values():
            p.p.kill()
            p.p.wait()
        self.cut = self.folder / f"cut-{len(self.story)}.sparseimage"
        subprocess.run(["cp", "-c", self.disk.file, self.cut], check=True)

    def back_on(self):
        """The Mac starts with the disk it had when the power went."""
        self.disk.pull_out()
        os.replace(self.cut, self.disk.file)
        self.cut = None
        for p in self.spare.values():
            p.kill()
        self.spare.clear()
        self.disk.plug_in()

    cut = None

    def swap_drive(self):
        """Another drive with the same name is there instead."""
        self.drive.pull_out()
        self.twin.plug_in()

    def mend(self):
        """Everything is as it should be again, as after someone noticed."""
        if self.cut:
            self.back_on()
        self.unlock()
        if self.twin.device:
            self.twin.pull_out()
        for i in (self.card, self.drive):
            for _ in range(20):
                if i.device and os.path.ismount(i.at):
                    break
                # macOS can be busy with it and only let go of half of it.
                with contextlib.suppress(RuntimeError):
                    i.pull_out()
                    i.plug_in()
                    continue
                time.sleep(.5)

    # What the owner does to files without the app

    def new_edit(self, path=None):
        data = f"edited {len(self.edits)} {self.dice.random()}".encode()
        self.edits[sha_of(data)] = str(path)
        return data

    def overwritten(self, data, path):
        """These contents went from this place because of the test."""
        sha = sha_of(data)
        self.touched.add(plain(path))
        if sha in self.edits:
            del self.edits[sha]
        elif sha in self.originals and not self.everywhere_else(sha, path):
            self.hurt.add(sha)

    def edit(self):
        """Save another version of a file in the folders, the way different programs do it."""
        there = self.ours("Album", "Share", "Kept copies")
        if not there:
            return
        p = self.dice.choice(there)
        with contextlib.suppress(FileNotFoundError):
            if self.dice.random() < .5:
                with open(p, "r+b") as f:
                    old = f.read()
                    time.sleep(self.dice.choice([0, 0, .05]))
                    new = self.new_edit(p)
                    f.seek(0)
                    f.write(new)
                    f.truncate()
                    f.flush()
                    os.fsync(f.fileno())
            else:
                old, temp = p.read_bytes(), self.mac / "being saved"
                written(temp, new := self.new_edit(p))
                if not p.parent.is_dir():
                    del self.edits[sha_of(new)]
                    return
                # What had the name goes, whatever it was by then.
                with contextlib.suppress(FileNotFoundError):
                    old = p.read_bytes()
                os.replace(temp, p)
            settled(self.mac)
            self.overwritten(old, p)
            self.say("edited", p.relative_to(self.ws))

    def by_hand(self):
        """A file of the owner in a folder of the app, or notes that Lightroom writes next to an original."""
        there = [p for p in self.ours("Album", "Originals", "Media") if p.suffix.lower() in (".jpg", ".nef")]
        if there:
            p = self.dice.choice(there)
            p = p.with_suffix(".xmp") if "Originals" in p.parts else p.with_name(f"Mine {len(self.edits)}.jpg")
            if not p.exists():
                with contextlib.suppress(FileNotFoundError):
                    data = self.new_edit(p)
                    with open(p, "xb") as f:
                        f.write(data)
                        f.flush()
                        os.fsync(f.fileno())
                    settled(self.mac)
                    self.say("put there by hand", p.relative_to(self.ws))

    def elsewhere(self):
        """A file on the card or in the owner's own folder that isn't in the app's."""
        tops = [self.pictures] + ([self.card.at / "DCIM", self.card.at] if self.card.device else [])
        there = [p for top in tops for p in top.rglob("*") if p.is_file() and not p.name.startswith(".") and p.suffix.lower() in (".jpg", ".nef", ".xmp")]
        return self.dice.choice(sorted(there)) if there else None

    def replace(self):
        """Another file of the same size gets its place, sometimes with the same time, or it's cut short."""
        with contextlib.suppress(OSError):
            if p := self.elsewhere():
                old, st, cut = p.read_bytes(), p.stat(), self.dice.random() < .3
                new = old[:len(old) // 2] if cut else old[:-40] + os.urandom(38) + old[-2:]
                self.overwritten(old, p)
                sha = written(p, new, st.st_mtime if self.dice.random() < .5 else None)
                self.originals[sha] = f"{p.name} {'cut' if cut else 'replaced'}"
                if plain(p) in self.on_card:
                    self.on_card[plain(p)] = sha
                self.say("cut short" if cut else "replaced", p.relative_to(self.folder))

    def rename(self):
        """The same name to the disk, written in another way."""
        with contextlib.suppress(OSError):
            if (p := self.elsewhere()) and self.pictures in p.parents:
                name = self.dice.choice([p.name.lower(), p.name.upper(), unicodedata.normalize("NFD", p.name), unicodedata.normalize("NFC", p.name)])
                os.rename(p, p.with_name(name))
                settled(self.mac)
                self.say("renamed", p.name, name)

    def damage(self):
        """An original on this Mac is gone or goes bad. Then every other copy of it matters."""
        there = [p for p in self.ours("Originals", "Media") if not p.is_symlink() and p.suffix.lower() in (".jpg", ".nef")]
        self.dice.shuffle(there)
        for p in there[:6]:
            data = p.read_bytes()
            # One that goes bad without looking any different is only noticed by reading it.
            unseen = self.dice.random() < .4
            if sha_of(data) in self.originals and self.everywhere_else(sha_of(data), p):
                self.touched.add(plain(p))
                # Finishing can move one that went bad, and it's still the same photo.
                self.bad |= {m["id"] for m in self.rows("select id, path from media_media") if plain(m["path"]) == plain(p)}
                if not unseen and self.dice.random() < .5:
                    p.unlink()
                    settled(self.mac)
                else:
                    written(p, data[:-60] + b"\0" * 60, p.stat().st_mtime if unseen else None)
                self.say("lost here" if not p.exists() else "went bad here" + " and looks the same" * unseen, p.relative_to(self.ws))
                return

    # What the owner does with the app

    def wait(self, status, answer):
        """Until the task that a request started is over. Returns what it says, or nothing if it didn't start."""
        if status != 200 or "job" not in answer:
            return None
        until = time.monotonic() + 60
        while time.monotonic() < until:
            if self.died():
                raise Dead
            if (self.mac / "filler").exists() and time.monotonic() > until - 57:
                # Nothing can be noted while the disk is this full. `quiet` looks what comes of it once there's room.
                self.say("no room")
                return None
            try:
                job = self.rows("select * from media_job where id = ?", answer["job"])[0]
            except sqlite3.Error:
                # The power went while this looked.
                time.sleep(.1)
                continue
            if job["state"] in ("done", "failed", "stopped"):
                # An import is only over once what it brought can be sorted.
                left = job["kind"] == "import" and self.rows("select id from media_job where kind = 'analyze' and state in ('queued', 'running')")
                if not left:
                    self.say(job["kind"], job["state"], job["error"], job["result"][:0])
                    return {**job, "result": json.loads(job["result"])}
            time.sleep(.02)
        self.where_they_are()
        raise TimeoutError(f"{answer} never ended")

    def where_they_are(self):
        """Every thread of both programs, in the log."""
        for p in self.programs.values():
            if p.alive():
                p.p.send_signal(signal.SIGUSR1)
        time.sleep(.5)

    def sources(self, trip):
        out = [("card", self.card.at, True), ("folder", self.pictures, False), ("camera", "a camera", True), ("drive", self.shelf, True)] if trip == 1 else [("folder", self.pictures, self.dice.random() < .5), ("folder", self.ws / "Photos/02 Trips/Lisbon/Originals", False)]
        return out

    def bring_in(self, trip, which=None):
        kind, at, managed = which or self.dice.choice(self.sources(trip))
        if kind == "folder" and not Path(at).exists():
            return None
        return self.wait(*self.ask("POST", f"/api/trips/{trip}/import", {"kind": kind, "location": str(at), "managed": managed, "label": Path(at).name}))

    def from_drive(self, trip):
        # Something new most of the time, or soon there's nothing left to tidy.
        if self.dice.random() < .7:
            self.shoot(places=["drive"])
        # What another trip uses always stays in Drive, so that's rare here.
        return self.bring_in(2 if self.dice.random() < .02 else 1, ("drive", self.shelf, True))

    def ask_drive(self, action, **more):
        """Only the first trip came from there."""
        found = self.rows("select id from media_source where kind = 'drive' and trip_id = 1 order by id")
        return self.wait(*self.ask("POST", "/api/trips/1/drive", {"action": action, "folder": found[0]["id"], **more})) if found else None

    def tidy(self, trip):
        """What was turned down goes to Drive's trash, after a look at what that is."""
        found = self.ask_drive("check", gone=self.dice.random() < .3)
        if not found or found["state"] != "done" or not found["result"]["photos"]:
            self.say("nothing to tidy", found and found["result"])
            return None
        if self.dice.random() < .3 and (some := self.shown(1)):
            self.vote(self.dice.choice(some)["id"], "album", "Owner")
        out = self.wait(*self.ask("POST", "/api/trips/1/drive", {"action": "trash", "token": found["result"]["token"]}))
        self.did["in Drive's trash"] += out["result"].get("files", 0) if out else 0
        self.say("tidied", out and out["result"])
        return out

    def put_back(self, trip):
        out = self.ask_drive("back")
        self.did["back from Drive's trash"] += out["result"].get("back", 0) if out else 0
        return out

    def deliver(self, trip):
        out = self.ask_drive("add")
        self.did["finished ones in Drive"] += out["result"].get("added", 0) if out else 0
        self.say("delivered", out and out["result"])
        return out

    def bad_cloud(self):
        """Drive is slow, forgets to answer, or somebody puts another photo in the place of one while the app is busy with it."""
        dice, cloud = self.dice, self.cloud
        asked = ["files.get", "files.list", "files.update", "upload.start", "upload.put", "files.create", "files.generateIds"]
        cloud.lose = {dice.choice(asked): dice.choice([1, 2, 5]) for _ in range(2)}
        cloud.fail = {dice.choice(asked): [dice.choice([429, 500, 503, (403, "userRateLimitExceeded")]) for _ in range(dice.choice([1, 3, 6]))]}
        cloud.cut, cloud.garble = [dice.randint(0, 3000)], dice.choice([0, 0, 1, 3])
        there = [i for i, (sha, name) in self.in_cloud.items() if name.lower().endswith(".jpg") and not cloud.files[i]["trashed"] and self.everywhere_else(sha, self.folder / "google drive" / i / name)]
        if there and dice.random() < .5:
            i = dice.choice(there)
            self.shots += 1
            write_jpeg(self.folder / "work" / "other.jpg", self.shots, when=datetime(2026, 5, 9))
            data = (self.folder / "work" / "other.jpg").read_bytes()

            def other():
                if not cloud.files[i]["trashed"]:
                    cloud.replace(i, data)
                    self.originals[sha_of(data)] = "one that was put in Drive in the place of another"
                    self.in_cloud[i] = sha_of(data), self.in_cloud[i][1]
            cloud.meanwhile[dice.choice(["files.get", "files.update", "download"])] = [other]

    def good_cloud(self):
        self.cloud.lose, self.cloud.fail, self.cloud.meanwhile, self.cloud.cut, self.cloud.garble = {}, {}, {}, [], 0

    def cloud_problems(self, media):
        """Everything in the owner's Drive is what it was, except what the owner agreed to put in its trash."""
        bad = [f"FORBIDDEN: {f}" for f in self.cloud.forbidden]
        rows = self.rows("select media_id, file, name from media_drivefile")
        photo = {m["id"]: m["still_id"] or m["id"] for m in media}
        agreed, actions = set(), [json.loads(a["details"]) for a in self.rows("select details from media_action where kind = 'drive-trash'")]
        for j in self.rows("select c.params from media_job t join media_job c on c.id = json_extract(t.params, '$.check') where t.kind = 'drive-trash'"):
            agreed |= {row[0] for unit in json.loads(j["params"]).get("units", {}).values() for row in unit}
        noted = {f for a in actions for f in (a["gone"] if a["done"] else a["asked"])}
        trashed = {i for i in self.in_cloud if self.cloud.files[i]["trashed"]}
        for i, (sha, name) in self.in_cloud.items():
            f = self.cloud.files.get(i)
            if not f or (f["name"], f["parents"]) != (name, [self.shelf]) or sha_of(f["data"]) != sha:
                bad.append(f"DRIVE CHANGED: {name}")
        whose = collections.defaultdict(set)
        for r in rows:
            whose[r["file"]].add(photo[r["media_id"]])
        for i in trashed - self.cloud_trash:
            name = self.in_cloud[i][1]
            if i not in agreed or i not in noted:
                bad.append(f"DRIVE TRASH: nobody agreed to {name}, or it isn't noted")
            # Somebody can have chosen it a moment later.
            if not all(any(v["choice"] == "reject" for v in self.said.get(("Owner", p), [])) for p in whose[i]) or not whose[i]:
                bad.append(f"DRIVE TRASH: {name} went, and the owner's votes for it were {[self.said.get(('Owner', p)) for p in whose[i]]}")
        # A photo is there with all that belongs to it, or not at all.
        for a in actions:
            files = [f[0] for f in a["files"]]
            inside = [f for f in files if f in trashed]
            if a["done"] and inside and len(inside) < len(files) and set(inside) & set(a["gone"]) and not self.cloud_said(files):
                bad.append(f"DRIVE HALF: {a}")
        self.cloud_trash = trashed
        return bad

    def cloud_said(self, files):
        """Whether the owner heard about one that couldn't be put back."""
        names = {self.in_cloud[f][1] for f in files if f in self.in_cloud}
        said = [p for a in self.rows("select details from media_action where kind = 'notice'") for p in json.loads(a["details"])["problems"]]
        return any(p["file"] in names or any(n in p["problem"] for n in names) for p in said)

    def after_deliver(self, out):
        """Drive has exactly what's in Album, in the same order, and nothing twice."""
        top = self.rows("select file from media_finished where sha256 = ''")[0]["file"]
        there = sorted((f["name"], sha_of(f["data"])) for f in self.cloud.files.values() if f["parents"] == [top] and not f["trashed"])
        here = sorted(sha_of(p.read_bytes()) for p in self.ours("Album") if self.base(1) in p.parents and p.suffix.lower() in (".jpg", ".jpeg", ".mp4", ".mov", ".nef"))
        if sorted(sha for _, sha in there) != here or out["result"]["count"] != out["result"]["total"]:
            return [f"DELIVERED: {there} and Album has {here}: {out['result']}"]
        return []

    def send(self, trip):
        """A phone sends some photos, and once it hears that they're in the trip, its owner deletes them there."""
        from .test_phone import IPHONE
        from media.sources.phone import fingerprint
        status, answer = self.ask("POST", f"/api/trips/{trip}/invite")
        if status != 200:
            return None
        token = answer["address"].split("#")[1]
        more = {"X_Invite": token, "User_Agent": IPHONE}
        if len([p for p in self.phone.rglob("*") if p.is_file()]) < 3:
            folder = self.phone / f"{self.shots}"
            folder.mkdir()
            for p, sha in self.new_shots(folder, 2).items():
                # The phone has it, so until the app says it does too, that's all there is to know.
                del self.originals[sha]
                if p.suffix.lower() == ".xmp":
                    p.unlink()
        there = [p for p in self.phone.rglob("*") if p.is_file()]
        wanted = [{"id": fingerprint(p), "name": p.name, "size": p.stat().st_size, "modified": 1777630000000} for p in there]
        told = self.ask("POST", f"/api/trips/{trip}/send", {"files": wanted}, **more)[1].get("files", {})
        for p in there:
            data, key = p.read_bytes(), fingerprint(p)
            if told.get(key, {}).get("have", len(data)) < len(data):
                self.ask("PUT", f"/api/trips/{trip}/send/{key}?at=0", data, X_Sum=sha_of(data), **more)
        until = time.monotonic() + 20
        while time.monotonic() < until and not self.died():
            told = self.ask("POST", f"/api/trips/{trip}/send", {"files": wanted}, **more)[1].get("files", {})
            if all(f["state"] for f in told.values()):
                break
            time.sleep(.05)
        for p in there:
            if told.get(fingerprint(p), {}).get("state") in ("added", "there"):
                self.originals[sha_of(p.read_bytes())] = f"{p.name} from the phone"
                p.unlink()
        self.say("sent", {p.name: told.get(fingerprint(p) if p.exists() else "", {}).get("state", "added") for p in there})
        return True

    def shown(self, trip):
        return self.rows("select id from media_media where trip_id = ? and state != 'trashed' and still_id is null and analyzed = 1 order by id", trip)

    @property
    def votes(self):
        """What each vote can be now: of votes at the same moment either can be last, and one that got no answer may have been saved or not."""
        return {key: {v["choice"] for v in said if not any(o["ok"] and o["from"] > v["until"] for o in said)} for key, said in list(self.said.items())}

    def vote(self, media, choice, who):
        said = {"choice": choice, "from": time.monotonic(), "until": float("inf"), "ok": False}
        self.said.setdefault((who, media), [{"choice": None, "from": 0, "until": 0, "ok": True}]).append(said)
        status, _ = self.ask("POST", f"/api/media/{media}/vote", {"choice": choice}, self.owner if who == "Owner" else self.friend)
        said |= {"until": time.monotonic(), "ok": status == 200}
        if status != 200:
            self.say("vote", status, _)
        return status

    def sort(self, trip, share=.8):
        some = self.shown(trip)
        self.say(len(some), "photos", self.rows("select filename, error from media_media where trip_id = ? and error != ''", trip) or "")
        for m in some:
            if self.dice.random() < share:
                self.vote(m["id"], self.dice.choice(["share", "album", "album", "reject", "reject", "maybe"]), "Owner")
            if self.dice.random() < .15:
                self.vote(m["id"], self.dice.choice(["album", "reject"]), "Friend")
        return True

    def turn(self, trip):
        if some := self.shown(trip):
            self.ask("POST", "/api/media/rotate", {"ids": [self.dice.choice(some)["id"]], "turns": self.dice.choice([1, 2])})

    def look(self, trip):
        status, answer = self.ask("POST", "/api/looks", {"action": "pick"})
        if status == 200 and answer["added"] and (some := self.shown(trip)):
            self.ask("POST", f"/api/trips/{trip}/look", {"look": self.dice.choice([answer["added"], None]), "ids": [self.dice.choice(some)["id"]]})

    def adjust(self, trip):
        if some := self.shown(trip):
            angle, part = self.dice.choice([0, 1.5, -8]), self.dice.choice([.5, .8, 1])
            edit = self.dice.choice([{"tone": {"brightness": self.dice.choice([-30, 40]), "contrast": 10, "curve": self.dice.choice(["", "soft", "faded"])}}, {"tone": None},
                                     {"trim": {"angle": angle, "box": [(1 - part) / 2, (1 - part) / 2, part, part]}}, {"trim": None}])
            self.ask("POST", f"/api/trips/{trip}/adjust", {"ids": [self.dice.choice(some)["id"]], **edit})

    def clock(self, trip):
        """A camera's clock was wrong, or wasn't after all."""
        if some := self.shown(trip):
            seconds = self.dice.choice([None, 0, 3600, -90000, 7 * 86400 + 61])
            since = f"2026-05-0{self.dice.randint(1, 3)}" if self.dice.random() < .3 else None
            self.ask("POST", f"/api/trips/{trip}/clocks", {"photo": self.dice.choice(some)["id"], "seconds": seconds, "since": since})

    def choose(self, trip):
        status, share = self.ask("GET", f"/api/trips/{trip}/share")
        if status == 200 and share["shared"]:
            some = self.dice.choice([None, self.dice.sample(share["shared"], self.dice.randint(0, len(share["shared"])))])
            self.ask("POST", f"/api/trips/{trip}/share", {"action": "pick", "where": self.dice.choice(["feed", "story"]), "ids": some, "seen": share["revision"]})

    def match(self, trip):
        """The feed or the stories like a picture, or not anymore. Sometimes one photo stays as it is."""
        status, share = self.ask("GET", f"/api/trips/{trip}/share")
        where, some = self.dice.choice(["feed", "story"]), self.shown(trip)
        if status != 200 or not share["shared"] or not some:
            return
        how = None
        if self.dice.random() < .7:
            status, like = self.ask("POST", "/api/references", {"media": self.dice.choice(some)["id"]})
            how = {"ref": like["ref"], "strength": self.dice.choice([50, 100]), "glow": self.dice.choice([0, 40]), "grain": self.dice.choice([0, 40])} if status == 200 else None
        status, share = self.ask("POST", f"/api/trips/{trip}/share", {"action": "match", "where": where, "match": how, "seen": share["revision"]})
        if status == 200 and how and self.dice.random() < .4:
            self.ask("POST", f"/api/trips/{trip}/share", {"action": "leave", "where": where, "id": self.dice.choice(share["shared"]), "out": True, "seen": share["revision"]})

    def mode(self, trip):
        self.ask("POST", f"/api/trips/{trip}/mode", {"mode": self.dice.choice(["everyone", "split"])})

    def finish(self, trip):
        return self.wait(*self.ask("POST", f"/api/trips/{trip}/finish", {"by": self.dice.choice([None, "", "days"])}))

    def undo(self, trip):
        return self.ask("POST", f"/api/trips/{trip}/undo")[0] == 200

    def upload(self, trip):
        out = self.wait(*self.ask("POST", f"/api/trips/{trip}/upload"))
        self.did["uploaded"] += out["result"].get("uploaded", 0) if out else 0
        return out

    def to_trash(self, trip):
        status, space = self.ask("GET", f"/api/trips/{trip}/space")
        if status != 200:
            return None
        if self.dice.random() < .5 and space["linked_rejects"]["count"]:
            status, out = self.ask("POST", f"/api/trips/{trip}/trash", {"confirm": True, "linked": space["linked_rejects"]["token"]})
        else:
            status, out = self.ask("POST", f"/api/trips/{trip}/trash", {"confirm": True, "count": space["rejected_count"]})
        self.say("trash", status, out)
        self.did["rejects in the Trash"] += out.get("trashed", 0)
        return status == 200

    def free(self, trip):
        """Free the card and the camera, with all three confirmations."""
        found = self.wait(*self.ask("POST", f"/api/trips/{trip}/cleanup", {"start": True}))
        if not found or found["state"] != "done" or not found["result"]["ids"]:
            return None
        answer = {"token": found["result"]["token"]}
        for said in ("yes", "yes", "Lisbon" if trip == 1 else "Porto"):
            status, answer = self.ask("POST", f"/api/trips/{trip}/cleanup", {"ids": found["result"]["ids"], "token": answer["token"], "answer": said})
            if status != 200:
                return None
        done = self.wait(status, answer)
        self.say("freed", done and done["result"].get("deleted"))
        return done

    def archives(self, trip):
        status, about = self.ask("GET", f"/api/trips/{trip}/archive")
        return about if status == 200 else {"drives": [], "archives": []}

    def archive(self, trip):
        drives = [d for d in self.archives(trip)["drives"] if not d["why"] and d["name"] == "Old photos"]
        return self.wait(*self.ask("POST", f"/api/trips/{trip}/archive", {"action": "start", "drive": drives[0]["id"], "folder": "Trip archive"})) if drives else None

    def remove(self, trip):
        """Move what's on the drive from the Mac to its Trash, with all three confirmations."""
        path = f"/api/trips/{trip}/archive"
        found = [a for a in self.archives(trip)["archives"] if a["connected"]]
        if not found:
            return None
        check = self.wait(*self.ask("POST", path, {"action": "remove", "archive": found[0]["id"], "linked": self.dice.random() < .5}))
        if not check or check["state"] != "done" or not check["result"].get("token"):
            return None
        answer = check["result"]
        for said in ("yes", "yes", "Lisbon" if trip == 1 else "Porto"):
            status, answer = self.ask("POST", path, {"action": "confirm", "token": answer["token"], "answer": said})
            if status != 200:
                return None
        done = self.wait(status, answer)
        self.say("removed", done and done["result"].get("removed"))
        self.did["moved to the Trash with a copy on the drive"] += done["result"].get("removed", 0) if done else 0
        return done

    def back(self, trip):
        out = None
        for a in self.archives(trip)["archives"]:
            if a["connected"]:
                out = self.wait(*self.ask("POST", f"/api/trips/{trip}/archive", {"action": "back", "archive": a["id"]}))
                self.did["brought back"] += out["result"].get("back", 0) if out else 0
                self.say("back", out and out["result"].get("back"), out and out["result"].get("problems"))
        return out

    def shoot(self, trip=1, places=()):
        """New photos on the card, in the camera and in the owner's folder. A few on a card that has some already."""
        for place in places or self.dice.sample(["card", "pictures", "camera", "drive"], 2):
            if place == "drive":
                if len(self.in_cloud) < 60:
                    made = self.folder / "for the cloud"
                    made.mkdir()
                    for p in self.new_shots(made, 2):
                        self.in_cloud[self.cloud.add(p.name, p.read_bytes(), self.shelf)] = sha_of(p.read_bytes()), p.name
                    for p in self.folder.glob("for the cloud*"):
                        shutil.rmtree(p)
                continue
            top = {"card": self.card.at / "DCIM" / "100", "pictures": self.pictures, "camera": self.camera / "DCIM" / "100"}[place]
            top.mkdir(parents=True, exist_ok=True)
            if len(list(top.parent.rglob("*.*"))) > 24:
                continue
            made = self.new_shots(top, 2)
            if place == "camera":
                # What comes over USB has no files next to it, but the app sees each as a photo.
                self.on_camera |= {plain(p): sha for p, sha in made.items()}
            elif place == "card":
                self.on_card |= {plain(p): sha for p, sha in made.items()}
        return True

    def remember(self):
        """Note what changed about each photo since the last step. The story alone never says how a photo got where it is."""
        said = {(v["media_id"], v["role"]): v["choice"] for v in self.rows("select v.media_id, v.choice, p.role from media_vote v join media_person p on p.id = v.person_id")}
        for m in self.rows("select m.*, s.kind as via, s.location from media_media m join media_source s on s.id = m.source_id"):
            path = Path(m["path"])
            now = {"state": m["state"], "at": str(path.relative_to(self.folder)) if self.folder in path.parents else str(path), "there": path.exists(), "copied": bool(m["managed"]), "from": f"{m['via']} {Path(m['location']).name}",
                   "clip of": m["still_id"], "owner": said.get((m["id"], "owner")), "friend": said.get((m["id"], "voter"))}
            before = self.past[m["id"]][-1][2] if self.past[m["id"]] else {}
            if now != before:
                self.past[m["id"]].append((len(self.story), {k: v for k, v in now.items() if before.get(k, "") != v}, now))

    def history(self):
        """All that happened to the photos something's wrong with, and to their other halves."""
        media = {m["id"]: m for m in self.rows("select id, filename, trip_id, still_id, sha256, path from media_media")}
        ids = self.wrong | {m["still_id"] for i, m in media.items() if i in self.wrong and m["still_id"]} | {i for i, m in media.items() if m["still_id"] in self.wrong}
        out, steps = [], [n for n, line in enumerate(self.story) if line.startswith("-- ")]
        for i in sorted(ids & media.keys()):
            out.append(f"{i} is {media[i]['filename']} of trip {media[i]['trip_id']}, {media[i]['sha256'][:8]}:")
            for n, change, _ in self.past[i]:
                step = max((k for k in steps if k < n), default=0)
                out.append(f"    {' | '.join(self.story[step:n])[:300] if self.story else ''}: {change}")
        paths = {media[i]["path"] for i in ids & media.keys()}
        for a in self.rows("select id, kind, trip_id, undone_at, details from media_action where kind in ('trash', 'finish') order by id"):
            details = json.loads(a["details"])
            if a["kind"] == "trash" and (ids & set(details["media"]) or paths & set(details["files"])):
                out.append(f"  trash {a['id']} of trip {a['trip_id']}: {details}")
            elif moves := [e for e in details.get("moves", []) if e["media"] in ids]:
                out.append(f"  finish {a['id']} of trip {a['trip_id']}, {'undone' if a['undone_at'] else 'standing'}: {moves}")
        return out

    # What has to be true, whatever happened

    def trips(self):
        return self.rows("select * from media_trip order by id")

    def base(self, trip):
        return self.ws / "Photos/02 Trips" / ("Lisbon" if trip == 1 else "Porto")

    def decided(self, trip):
        if self.rows("select mode from media_trip where id = ?", trip)[0]["mode"] == "split":
            return {r["media_id"]: r["choice"] for r in self.rows("select d.media_id, d.choice from media_decision d join media_media m on m.id = d.media_id where m.trip_id = ?", trip)}
        return {r["media_id"]: r["choice"] for r in self.rows("select v.media_id, v.choice from media_vote v join media_media m on m.id = v.media_id join media_person p on p.id = v.person_id where p.role = 'owner' and m.trip_id = ?", trip)}

    def problems(self):
        """Everything that's wrong now, in words."""
        bad, there = [], self.where()
        media = self.rows("select * from media_media")
        owner = {r["media_id"]: r["choice"] for r in self.rows("select v.media_id, v.choice from media_vote v join media_person p on p.id = v.person_id where p.role = 'owner'")}
        self.wrong = set()
        in_trash = {m["sha256"] for m in media if m["state"] == "trashed"} | {b["sha"] for m in media if m["state"] == "trashed" for b in json.loads(m["beside"]).values() if "sha" in b}
        notes = [sha for sha, path in self.edits.items() if path.lower().endswith(".xmp")]

        def half(p):
            return p.name.endswith(".part") or self.data in p.parents and self.data / "received" not in p.parents
        for sha, name in [*self.originals.items(), *self.edits.items()]:
            if sha in self.hurt:
                continue
            at = [p for p in there.get(sha, []) if not half(p)]
            if not at:
                self.wrong |= {m["id"] for m in media if sha in m["beside"] or sha == m["sha256"]}
                was = [str(p.relative_to(self.folder)) for p in self.before.get(sha, [])]
                bad.append(f"LOST: {name} ({sha[:8]}) is nowhere. It was at {was}. The app has {[(m['id'], m['trip_id'], m['state'], m['path'], owner.get(m['id'])) for m in media if sha in (m['sha256'], *re.findall('[0-9a-f]{64}', m['beside']))]}")
            elif all(self.trash in p.parents for p in at) and sha not in in_trash and sha not in notes:
                bad.append(f"LOST: {name} ({sha[:8]}) is only in the Trash, and nobody rejected it")
                self.wrong |= {m["id"] for m in media if sha in m["beside"] or sha == m["sha256"]}
        # The card and the camera lose nothing that isn't here, as a file with a name in the trip's own folders.
        for what, seen in ((self.on_card, self.last_seen["card"] if self.card.device else None), (self.on_camera, self.last_seen["camera"])):
            seen = seen if seen is None else {plain(p): s for p, s in seen.items()}
            for p, sha in list(what.items()) if seen is not None else ():
                if seen.get(p) == sha:
                    continue
                if p in seen:
                    bad.append(f"CHANGED: {p}")
                elif not any(q.name.startswith(".deleting-") for q in there.get(sha, [])) and not [q for q in there.get(sha, []) if self.ws in q.parents and not half(q)]:
                    bad.append(f"FREED: {p} is gone and this Mac has no copy")
                self.did["freed"] += p not in seen
                del what[p]
        if self.drive.device:
            now = {p: sha for p, sha in self.last_seen["drive"].items() if ".trip-sorter-" not in p.name}
            bad += [f"DRIVE: {p} is {'different' if p in now else 'gone'}" for p, sha in self.on_drive.items() if now.get(p) != sha]
            self.on_drive = now
        here = {plain(p): sha for p, sha in self.last_seen["mac"].items()}
        drive = set(self.last_seen.get("drive", {}).values())
        for m in media:
            # The time in the file, whatever was said about the camera's clock.
            said = m["read_at"] or m["taken_at"]
            if m["analyzed"] and not m["error"] and said and self.clocks.setdefault((m["id"], m["sha256"]), said) != said:
                self.wrong.add(m["id"])
                bad.append(f"TIME: {m['filename']} said {self.clocks[m['id'], m['sha256']]} and now it says {said}")
            name, sha = f"{m['filename']} of trip {m['trip_id']}", here.get(plain(m["path"]))
            if m["state"] in ("active", "rejected") and plain(m["path"]) not in self.touched and m["id"] not in self.bad and self.mac in Path(m["path"]).parents and sha != m["sha256"] and m["sha256"] not in self.hurt:
                other = [p for p in there.get(m["sha256"], []) if self.mac in p.parents]
                actions = [(a["kind"], json.loads(a["details"])) for a in self.rows("select kind, details from media_action where trip_id = ? and kind in ('trash', 'notice')", m["trip_id"])]
                if any(k == "trash" and not d["done"] and m["path"] in d["files"] for k, d in actions) and any(p["file"] == m["filename"] and "went to the Trash" in p["problem"] for k, d in actions if k == "notice" for p in d["problems"]):
                    # It closed before the Mac said where it went, and someone chose it since. The owner heard that it has to be put back.
                    continue
                other.append([d for k, d in actions if k == "trash" and m["path"] in d["files"]])
                self.wrong.add(m["id"])
                bad.append(f"UNKNOWN: the app says {name} is {m['state']} at {m['path']}, but {'something else is' if sha else 'nothing is'} there. It's at {other}")
            if m["state"] == "away" and m["sha256"] not in drive:
                self.wrong.add(m["id"])
                bad.append(f"AWAY: {name} should be on the drive")
            if m["state"] == "trashed" and owner.get(m["still_id"] or m["id"]) != "reject":
                self.wrong.add(m["id"])
                bad.append(f"TRASH: {name} was {owner.get(m['still_id'] or m['id'])}")
        bad += self.cloud_problems(media)
        self.before = there
        for (who, i), could in self.votes.items():
            found = self.rows("select choice from media_vote v join media_person p on p.id = v.person_id where p.name = ? and media_id = ?", who, i)
            now = found[0]["choice"] if found else None
            state = next((m["state"] for m in media if m["id"] == i), "gone")
            if now not in could and state != "trashed":
                bad.append(f"VOTE: {who}'s for {i} is {now}, and the app said {could}")
            self.said[who, i] = [{"choice": now, "from": 0, "until": 0, "ok": True}]
        # Everything people can see in Album and Share is known: made by the app and whole, or the owner's.
        known = collections.defaultdict(set)
        for details in self.finishes():
            for c in details["created"] + details.get("stayed", []):
                known[c["sha256"]].add(c["path"])
        for p in self.ours("Album", "Share"):
            sha = here.get(plain(p))
            if sha and sha not in known and sha not in self.edits and sha not in self.originals:
                bad.append(f"BROKEN: {p.relative_to(self.ws)} ({p.stat().st_size} bytes) isn't what the app made, and nobody edited it")
        if (found := self.rows("pragma integrity_check")[0]["integrity_check"]) != "ok":
            bad.append(f"DATABASE: {found}")
        return bad

    def after_finish(self, trip, out):
        """Exactly what's chosen is in the folders, once finishing went well with nobody in between. What isn't, the owner heard about."""
        said = {p["file"] for p in out["result"]["problems"]}
        bad, votes = [], self.decided(trip)
        media = {m["id"]: m for m in self.rows("select * from media_media where trip_id = ?", trip)}
        details = self.finishes(trip)[0]
        edited = {plain(Path(p).stem) for sha, p in self.edits.items()} | {plain(p.stem) for p in self.ours("Album", "Share") if sha_of(p.read_bytes()) in self.edits}
        for c in details["created"]:
            # With another sum in the log it passes for an edited file, and is never updated or removed again.
            p = Path(c["path"])
            if p.is_file() and plain(p) not in self.touched and (sha := sha_of(p.read_bytes())) != c["sha256"] and sha not in self.edits:
                bad.append(f"{p.relative_to(self.ws)} is {sha[:8]} and the log says {str(c['sha256'])[:8]}, but nobody edited it")
        for folder, wanted in (("Album", KEPT), ("Share", ("share",))):
            made = collections.defaultdict(list)
            for c in details["created"]:
                if f"/{folder}/" in c["path"] and c.get("title") is None:
                    p = Path(c["path"])
                    if not p.exists():
                        # An edited one can have moved to another section.
                        if not any(plain(q.name) == plain(p.name) for q in self.ours(folder)):
                            bad.append(f"{p.name} is in the log and not in {folder}")
                        continue
                    if sha_of(p.read_bytes()) in self.edits:
                        # The owner's now, so it stays whatever they choose.
                        continue
                    if sha_of(p.read_bytes()) == c["sha256"]:
                        try:
                            if p.suffix.lower() in (".jpg", ".jpeg"):
                                with Picture.open(p) as im:
                                    im.load()
                                    when = im.getexif().get_ifd(34665).get(36867)
                                if folder == "Album" and len(c["media"]) == 1 and (m := media[c["media"][0]])["filename"] not in said and when and when.replace(":", "-", 2) != m["taken_at"][:19]:
                                    bad.append(f"{p.relative_to(self.ws)} says {when}, and it was taken at {m['taken_at']}")
                        except OSError as e:
                            if not any(media[i]["error"] for i in c["media"]):
                                bad.append(f"{p.relative_to(self.ws)} was made and can't be opened: {e}. It's of {[media[i]['path'] for i in c['media']]}")
                    for i in c["media"][:1]:
                        made[i].append(p.name)
            chosen = {i for i, m in media.items() if votes.get(i) in wanted and not m["still_id"] and not m["error"] and m["state"] in ("active", "rejected")}
            if folder == "Share":
                # Only what the owner picked for the feed or the stories.
                picks = [json.loads(a["picks"]) for a in self.rows("select picks from media_arrangement where trip_id = ?", trip)]
                chosen = {i for i in chosen if not picks or any(i in picks[0].get(where, [i]) for where in ("feed", "story"))}
            for i in chosen - made.keys():
                name = details["names"].get(str(i), "")
                # One that was there before the log knew of it, after an older copy of the database was put back, stays as it is.
                same = {media[i]["sha256"], *(c["sha256"] for d in self.finishes() for c in d["created"] if c.get("media") == [i])}
                if any(plain(p.stem) == plain(name) and sha_of(p.read_bytes()) in same for p in self.ours(folder)):
                    continue
                if media[i]["filename"] not in said and plain(name) not in edited and not any(e.endswith(plain(name)) for e in edited):
                    bad.append(f"{media[i]['filename']} ({i}) is chosen and not in {folder}")
            # A copy stays if its original went bad, because it may be the last good one, and the owner hears that.
            stays = {p["file"] for p in out["result"]["problems"] if "the copies the app made of it stay" in p["problem"]}
            # That's also one in a linked folder that somebody replaced or cut short there.
            worse = self.bad | {i for i, m in media.items() if plain(m["path"]) in self.touched}
            for i in (i for i in made.keys() - chosen if not (folder == "Share" and i in worse and media[i]["filename"] in stays)):
                bad.append(f"{media[i]['filename']} ({i}) is {votes.get(i)} and in {folder}: {made[i]}")
        rejects = [m for i, m in media.items() if votes.get(m["still_id"] or i) == "reject" and m["managed"] and m["state"] == "active"]
        uses = collections.Counter(plain(m["path"]) for m in self.rows("select path from media_media"))
        bad += [f"{m['filename']} is a no and still in Originals" for m in rejects if uses[plain(m["path"])] == 1]
        return bad


ACTS = {"shoot": 2, "bring_in": 5, "send": 1, "sort": 4, "turn": 1, "look": .5, "adjust": 1, "clock": 2, "choose": 2, "match": 2, "mode": .3, "finish": 6, "undo": 2, "upload": 2, "to_trash": 2, "free": 3, "archive": 2, "remove": 2, "back": 2,
        "from_drive": 2, "tidy": 3, "put_back": 1.5, "deliver": 2}
FAULTS = {"": 5, "kill worker": 4, "kill server": 1, "kill both": 2, "power": 1.5, "full": 2, "locked": 2, "pull card": 1, "pull drive": 1.5, "swap drive": .5, "busy": 4, "crowd": 3, "bad cloud": 6}
# Which of them can matter while it runs.
ONLY = {"pull card": ("bring_in", "free"), "pull drive": ("archive", "remove", "back"), "swap drive": ("archive", "remove", "back"), "bad cloud": ("from_drive", "tidy", "put_back", "deliver")}
# What makes sure that there's something to do for the ones that remove files, because those matter most.
FIRST = {"free": ("bring_in", "sort", "finish", "upload"), "to_trash": ("sort", "finish"), "remove": ("finish", "archive"), "back": ("archive", "remove"),
         "tidy": ("from_drive", "sort", "finish"), "put_back": ("tidy",), "deliver": ("finish",)}
ON_SERVER = ("sort", "undo", "to_trash", "turn", "send", "clock")


def pick(dice, weights):
    return dice.choices(list(weights), list(weights.values()))[0]


@images.ON_A_MAC
class WholeLifeTest(TestCase):
    maxDiff = None

    def setUp(self):
        self.seed = int(os.environ.get("SORTER_SEED") or time.time())
        self.dice = random.Random(self.seed)
        images.ROOT.mkdir(exist_ok=True)
        folder = Path(tempfile.mkdtemp(prefix="life-", dir=images.ROOT))
        self.addCleanup(shutil.rmtree, folder, ignore_errors=True)
        self.life = Life(self.dice, folder)
        self.addCleanup(self.life.close)
        self.life.set_up()
        self.done = collections.Counter()

    def fail_with(self, bad):
        story = "\n  ".join(self.life.story[-40:])
        try:
            story += "\n" + "\n".join(["What became of them:", *self.life.history()]) if self.life.wrong else ""
        except (sqlite3.Error, OSError, ValueError) as e:
            story += f"\nWhat became of them can't be told: {e}"
        self.life.log.flush()
        errors = Path(self.life.log.name).read_text()[-30000:] if os.environ.get("SORTER_RANDOM") else ""
        self.fail("\n".join([f"seed {self.seed}, step {sum(self.done.values())}:", *bad, "What happened:", f"  {story}", errors]))

    def check(self, more=()):
        bad = [*more, *self.life.problems()]
        self.life.remember()
        if bad:
            self.fail_with(bad)

    def step(self, act, trip, fault):
        life, dice = self.life, self.dice
        life.say(f"-- {act} {trip} {fault}")
        self.done[f"{act}{fault and ' + '}{fault}"] += 1
        on = {"kill worker": ["worker"], "kill server": ["server"], "kill both": ["server", "worker"], "power": ["server", "worker"]}.get(fault, [])
        victim = "server" if act in ON_SERVER else "worker"
        at_a_line = on and dice.random() < .7 and fault != "power" and victim in on
        for p in life.programs.values():
            p.tell("count", 0)
        if at_a_line:
            life.programs[victim].tell("count", dice.randint(1, life.typical.get(act, 3000)))
        if fault == "full":
            life.fill_up()
        elif fault == "locked":
            life.lock()
        elif fault == "bad cloud":
            life.bad_cloud()
        over, thread = threading.Event(), None

        def meanwhile():
            usual = life.typical.get(f"{act} seconds", .5)
            over.wait(dice.random() * usual)
            if fault == "power":
                life.power_cut()
            elif on and not at_a_line:
                for role in on:
                    life.programs[role].p.kill()
                    life.programs[role].p.wait()
            elif fault == "pull card":
                life.card.pull_out()
            elif fault == "pull drive":
                life.drive.pull_out()
            elif fault == "swap drive":
                life.swap_drive()
            elif fault == "busy":
                while not over.wait(dice.random() * usual / 2):
                    dice.choice([life.edit, life.edit, life.by_hand, life.replace, life.replace, life.rename])()
            elif fault == "crowd":
                self.crowd(trip)
        if fault and fault not in ("full", "locked", "bad cloud"):
            thread = threading.Thread(target=self.noting(meanwhile))
            thread.start()
        out, begun = None, time.monotonic()
        try:
            out = getattr(life, act)(trip)
        except Dead:
            life.say("closed")
            for _ in range(100):
                if life.died():
                    break
                time.sleep(.02)
        finally:
            over.set()
            if thread:
                thread.join()
        if not fault:
            life.typical[f"{act} seconds"] = time.monotonic() - begun
            life.programs[victim].tell("passed")
            life.typical[act] = max(50, int(life.programs[victim].hear("passed")))
        died = life.died()
        if died and not on:
            self.fail_with([f"The {' and '.join(f'{d} ({life.programs[d].p.returncode})' for d in died)} ended by itself"])
        if fault in ("full", "locked"):
            # The owner sees that something went wrong, and makes room.
            life.quiet(20)
        life.mend()
        life.good_cloud()
        if died == ["server"]:
            # Without it nothing works, so the owner closes the app and opens it again.
            life.programs["worker"].kill()
        if died:
            life.start()
            if dice.random() < .3:
                # And once more while it settles what was left.
                life.programs["worker"].tell("count", dice.randint(1, 1500))
                time.sleep(.4)
                if life.died():
                    life.say("closed again while starting")
                life.start()
        for p in life.programs.values():
            # Answered once it counts no longer, so a line that was waited for can't come later.
            p.tell("count", 0)
            p.tell("passed")
            try:
                p.hear("passed")
            except Dead:
                p.p.wait(10)
        if on and life.died():
            life.say("closed later")
            life.start()
        if fault == "full" and life.waiting():
            # After one that failed, the owner has to say that it can try again.
            for s in life.rows("select id, trip_id from media_source where kind = 'phone'"):
                life.wait(*life.ask("POST", f"/api/trips/{s['trip_id']}/import", {"again": s["id"]}))
        if more := [f"STUCK: {j}" for j in life.quiet()]:
            life.where_they_are()
        if not died and life.died():
            more.append(f"The {' and '.join(life.died())} ended by itself")
        if not fault and act == "finish" and out and out["state"] == "done":
            more += life.after_finish(trip, out)
            life.say(out["result"]["problems"])
        if not fault and act == "deliver" and out and out["state"] == "done":
            more += life.after_deliver(out)
        self.check(more)
        life.warm()

    def noting(self, run):
        """An error in another thread should be seen."""
        def noted():
            try:
                run()
            except Dead:
                pass
            except Exception as e:
                self.life.say(f"{type(e).__name__} meanwhile: {e}")
        return noted

    def crowd(self, trip):
        """Several people and pages at the same moment."""
        life, dice = self.life, self.dice
        some, asks = life.shown(trip), []
        for _ in range(dice.randint(2, 5)):
            what = dice.choice(["vote", "vote", "vote", "undo", "finish", "trash", "import", "clock"])
            if what == "vote" and some:
                i, who = dice.choice(some)["id"], dice.choice(["Owner", "Owner", "Friend"])
                asks.append(lambda i=i, who=who, c=dice.choice(["album", "share", "reject"]): life.vote(i, c, who))
            elif what == "trash":
                asks.append(lambda: life.ask("POST", f"/api/trips/{trip}/trash", {"confirm": True}))
            elif what == "import":
                kind, at, managed = dice.choice(life.sources(trip))
                asks.append(lambda kind=kind, at=at, managed=managed: life.ask("POST", f"/api/trips/{trip}/import", {"kind": kind, "location": str(at), "managed": managed}))
            elif what == "clock":
                asks.append(lambda: life.clock(trip))
            elif what != "vote":
                asks.append(lambda what=what: life.ask("POST", f"/api/trips/{trip}/{what}"))
        threads = [threading.Thread(target=self.noting(ask)) for ask in asks]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

    def test_whole_life(self):
        try:
            self.live()
        except (sqlite3.Error, OSError, Dead, KeyError, TypeError, ValueError):
            self.fail_with([traceback.format_exc()])

    def live(self):
        life, dice, until = self.life, self.dice, time.monotonic() + float(os.environ.get("SORTER_RANDOM") or 6)
        life.start()
        for name in ("Lisbon", "Porto"):
            self.assertEqual(life.ask("POST", "/api/trips", {"name": name})[0], 200)
        life.warm()
        for _ in range(2):
            life.shoot()
        life.shoot(places=["drive"])
        for act, trip in (("bring_in", 1), ("from_drive", 1), ("bring_in", 2), ("sort", 1), ("sort", 2), ("finish", 1)):
            self.step(act, trip, "")
        while time.monotonic() < until:
            act, trip = pick(dice, ACTS), dice.choice([1, 1, 2])
            trip = 1 if act in ONLY["bad cloud"] else trip
            fault = pick(dice, {f: w for f, w in FAULTS.items() if act in ONLY.get(f, (act,))}) if act not in ("shoot", "look", "adjust", "choose", "match", "mode") else ""
            if dice.random() < .5:
                for before in FIRST.get(act, ()):
                    self.step(before, trip, "")
            if dice.random() < (.4 if act == "free" else .12):
                life.damage()
            self.step(act, trip, fault)
        life.say("-- calm")
        self.calm()
        print(f"\n{sum(self.done.values())} steps with seed {self.seed}, {len(life.originals)} photos, {len(life.edits)} edits, {dict(life.did)}: {dict(sorted(self.done.items()))}")

    def test_a_vote_that_was_saved_is_there_after_a_power_cut(self):
        life = self.life
        life.start()
        life.ask("POST", "/api/trips", {"name": "Lisbon"})
        life.shoot()
        for which in life.sources(1):
            life.bring_in(1, which)
        for m in life.shown(1):
            self.assertEqual(life.vote(m["id"], "album", "Owner"), 200)
        self.assertTrue(life.votes)
        life.power_cut()
        life.back_on()
        self.assertEqual({(who, i): {c} for who, i, c in ((r["name"], r["media_id"], r["choice"]) for r in life.rows(
            "select p.name, v.media_id, v.choice from media_vote v join media_person p on p.id = v.person_id"))}, life.votes)

    def uploaded(self):
        """A trip with everything from the card and the owner's folder in Album and in Google, and one edited file."""
        life = self.life
        life.start()
        life.ask("POST", "/api/trips", {"name": "Lisbon"})
        for folder in (life.card.at / "DCIM/100", life.pictures):
            folder.mkdir(parents=True, exist_ok=True)
            made = life.new_shots(folder, 4)
            while not any(p.suffix == ".NEF" for p in made):
                made |= life.new_shots(folder, 1)
            if folder != life.pictures:
                life.on_card |= {plain(p): sha for p, sha in made.items()}
        for which in life.sources(1)[:2]:
            life.bring_in(1, which)
        for m in life.shown(1):
            life.vote(m["id"], "album", "Owner")
        self.assertEqual(life.finish(1)["state"], "done")
        self.assertEqual(life.upload(1)["state"], "done")
        self.check()

    def test_a_card_is_only_freed_of_what_is_still_good_here(self):
        """Right after the upload one copy here goes bad, just as large and with the same date, and one is gone."""
        life = self.life
        self.uploaded()
        # A RAW, because Album has an exact copy of a JPEG.
        bad, gone, *rest = [Path(m["path"]) for m in life.rows("select path from media_media where managed = 1 and still_id is null order by path like '%.NEF' desc, id")]
        written(bad, bad.read_bytes()[:-60] + bytes(60), bad.stat().st_mtime)
        gone.unlink()
        life.touched |= {plain(bad), plain(gone)}
        life.free(1)
        self.check()
        self.assertGreater(life.did["freed"], 0)

    def test_what_goes_wrong_is_noticed(self):
        """Each of these done by hand, as if the app had, because a check that can't fail says nothing."""
        life = self.life
        self.uploaded()
        # A RAW, because Album has an exact copy of a JPEG.
        m = life.rows("select * from media_media where managed = 1 and path like '%.NEF'")[0]
        here = Path(m["path"])
        there, album = Path(m["origin"]), next(p for p in life.ours("Album") if p.suffix == ".jpg")
        data, made = here.read_bytes(), album.read_bytes()

        def says(word, about):
            found = life.problems()
            self.assertTrue([b for b in found if b.startswith(word) and plain(about) in plain(b)], (word, found))
        here.unlink()
        says("UNKNOWN", here.name)
        # exFAT only removes a name with an accent in the form it was written in, but gives another any name.
        there.rename(there.with_name("other")).unlink()
        says("LOST", there.name)
        life.on_card[plain(there)] = m["sha256"]
        says("FREED", there.name)
        for p in (here, there):
            written(p, data)
        self.check()
        life.edits[sha_of(b"edited")] = "Album/mine.jpg"
        says("LOST", "mine.jpg")
        written(album.with_name("mine.jpg"), b"edited")
        written(album, made[:-100])
        says("BROKEN", album.name)
        written(album, made)
        self.check()
        life.said["Owner", m["id"]] = [{"choice": "share", "from": 0, "until": 0, "ok": True}]
        says("VOTE", "Owner")
        # And in Google Drive.
        life.shoot(places=["drive"])
        life.from_drive(1)
        i, (_, name) = next(iter(life.in_cloud.items()))
        life.cloud.files[i]["trashed"] = True
        says("DRIVE TRASH", name)
        life.cloud.files[i]["trashed"] = False
        life.cloud.replace(i, b"other")
        says("DRIVE CHANGED", name)

    def test_a_broken_database_and_the_copy_that_replaces_it(self):
        """As the owner would do it, following what the app says. Since that copy, photos came, some were freed from the card, and others went to Rejects and Trash."""
        life = self.life

        def stop():
            for p in [*life.programs.values(), *life.spare.values()]:
                p.kill()
            life.spare.clear()
        life.start()
        life.ask("POST", "/api/trips", {"name": "Lisbon"})
        for folder in (life.card.at / "DCIM/100", life.pictures):
            folder.mkdir(parents=True, exist_ok=True)
            life.new_shots(folder, 4)
        for which in life.sources(1)[:2]:
            life.bring_in(1, which)
        before = [m["id"] for m in life.shown(1)]
        for n, i in enumerate(before):
            life.vote(i, "reject" if n == 0 else "album", "Owner")
        self.assertEqual(life.finish(1)["state"], "done")
        stop()
        copies = life.data / "copies"
        for p in copies.iterdir():
            p.unlink()
        life.start()
        until = time.monotonic() + 20
        while not list(copies.glob("sorter-*")) and time.monotonic() < until:
            time.sleep(.05)
        votes = life.rows("select media_id, choice from media_vote order by media_id")
        # What the copy doesn't know.
        for folder in (life.card.at / "DCIM/101", life.pictures / "later"):
            folder.mkdir(parents=True, exist_ok=True)
            life.new_shots(folder, 3)
        for which in life.sources(1)[:2]:
            life.bring_in(1, which)
        for i in life.shown(1):
            if i["id"] not in before:
                life.vote(i["id"], "share", "Owner")
        life.vote(before[-1], "reject", "Owner")
        self.assertEqual(life.finish(1)["state"], "done")
        life.to_trash(1)
        self.assertEqual(life.upload(1)["state"], "done")
        life.free(1)
        self.check()
        stop()
        db = life.data / "sorter.sqlite3"
        # Otherwise what was saved last is in the file next to it, and that can be all of it.
        life.rows("pragma wal_checkpoint(truncate)")
        whole = db.read_bytes()
        db.write_bytes(whole[:len(whole) // 2])
        r = subprocess.run([sys.executable, "manage.py", "check_database", "--copy"], cwd=BACKEND, env=life.env, capture_output=True, text=True)
        self.assertEqual(r.returncode, 1)
        said = [line.strip() for line in r.stderr.splitlines()]
        old, copy = said[said.index(next(s for s in said if s.startswith("1. "))) + 1:said.index(next(s for s in said if s.startswith("2. ")))], next(s for s in said if s.startswith(str(copies)) and s.endswith(".sqlite3"))
        kept = life.folder / "damaged"
        kept.mkdir()
        for p in filter(os.path.exists, old):
            shutil.move(p, kept)
        shutil.copy(copy, db)
        self.assertEqual(subprocess.run([sys.executable, "manage.py", "check_database", "--copy"], cwd=BACKEND, env=life.env).returncode, 0)
        life.start()
        self.assertEqual(life.quiet(), [])
        self.assertEqual(life.rows("select media_id, choice from media_vote order by media_id"), votes)
        life.said.clear()
        # What the app made since is the owner's now, and what went to the Trash since comes back.
        known = {c["sha256"] for d in life.finishes() for c in d["created"]}
        life.edits |= {sha: str(p) for p in life.ours("Album", "Share") if (sha := sha_of(p.read_bytes())) not in known | life.originals.keys()}
        for m in life.rows("select path, companions from media_media"):
            for p in (Path(p) for p in (m["path"], *json.loads(m["companions"])) if not Path(p).exists()):
                for q in life.trash.glob(f"*-{p.name}"):
                    p.parent.mkdir(parents=True, exist_ok=True)
                    q.rename(p)
        self.check()
        # The card may be empty by now.
        for which in [*life.sources(1)[:2], ("folder", life.base(1) / "Originals", True), ("folder", life.ws / "Videos/02 Trips/Lisbon/Video/Media", True)]:
            if which[1].exists():
                self.assertEqual(life.bring_in(1, which)["state"], "done")
        self.check()
        # Every photo is in the trip again.
        rows = life.rows("select sha256, path, companions from media_media")
        known, there = {m["sha256"] for m in rows} | {sha_of(Path(c).read_bytes()) for m in rows for c in json.loads(m["companions"])}, life.where()
        self.assertEqual([(name, there[sha]) for sha, name in life.originals.items() if sha not in known], [])
        for m in life.shown(1):
            life.vote(m["id"], "album", "Owner")
        self.check(life.after_finish(1, life.finish(1)))
        life.undo(1)
        self.check()

    def calm(self):
        """In the end everything can be brought back, finished and undone, for both trips."""
        life = self.life
        if out := life.put_back(1):
            self.check([f"DRIVE: {life.in_cloud[i][1]} is still in Drive's trash: {out['result']}" for i in life.in_cloud if life.cloud.files[i]["trashed"]])
        for trip in (1, 2):
            life.ask("POST", f"/api/trips/{trip}/mode", {"mode": "everyone"})
            life.back(trip)
            for which in life.sources(trip):
                life.bring_in(trip, which)
            if some := life.shown(trip):
                life.vote(some[0]["id"], "album", "Owner")
            left = life.rows("select filename from media_media where trip_id = ? and state = 'away'", trip)
            life.say(f"finishing {trip}, away: {left}")
            out = life.finish(trip)
            if out and "t available. Reconnect" in out["error"]:
                # The test lost them here, and only a copy in Album or another trip still has them. The owner leaves them out.
                for m in life.rows("select id, path, still_id from media_media where trip_id = ? and state != 'trashed'", trip):
                    if not Path(m["path"]).exists():
                        life.vote(m["still_id"] or m["id"], "maybe", "Owner")
                out = life.finish(trip)
            self.check(life.after_finish(trip, out) if out and out["state"] == "done" else [f"STUCK: trip {trip} can't be finished: {out and out['error']}"] if some else [])
        for trip in (2, 1):
            life.undo(trip)
            self.check()
            hidden = [p for p in life.base(trip).rglob(".*") if p.name != ".DS_Store"] if life.base(trip).exists() else []
            self.assertEqual(hidden, [], "Something hidden was left")
        # What the app made is gone, unless its original is, because then it's the last copy.
        originals = {m["id"]: m for m in life.rows("select id, path, sha256 from media_media")}
        last = {c["path"] for d in life.finishes() for c in [*d["created"], *d.get("stayed", [])]
                if any(not Path(m["path"]).exists() or sha_of(Path(m["path"]).read_bytes()) != m["sha256"] for m in (originals[i] for i in c.get("media", ())))}
        if left := [str(p.relative_to(life.ws)) for p in life.ours("Album", "Share") if sha_of(p.read_bytes()) not in {**life.edits, **life.originals} and str(p) not in last]:
            self.fail_with([f"LEFT: {p} was made by the app, and undoing didn't take it back" for p in left])
