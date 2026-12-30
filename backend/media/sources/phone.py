"""A phone sends files from its browser, straight to this computer. Works the same on the same Wi-Fi and over the internet.

Files come in pieces, each with its sum, and wait in the data folder until they're whole. Then they're imported like files from a card,
and only after that is the copy that waited removed. A file is known by its contents, so choosing the same photos again after the browser
was closed goes on where it stopped, whatever they're called by then.

Good to know:
- A phone sends from `/send` without being paired. The code it scanned lets it add to one trip for 12 hours and nothing else. The `X-Invite` header holds
  it, and it's after the # in the address, so it's in no log. Pieces are `PUT` as `application/octet-stream`, the only requests besides JSON that are
  taken.
- A phone that sends can be anyone's, so what it hears about a problem goes through `look.plain` like for assistants: errors can name folders on the Mac.
- Files wait in `data/received`. The worker imports them when nothing else is waiting, and goes back to the same import while a phone keeps sending. A file
  is named by its size and the sums of its first and last pieces: `fingerprint` here and `nameOf` in `lib/send.ts` have to agree.
- A phone whose import was stopped waits, and what it sent is kept. Only the owner's "Import again", or a phone that scans a code made later, carries on.
"""
import fcntl
import hashlib
import json
import os
import re
import time
from contextlib import contextmanager
from pathlib import Path, PurePosixPath

from django.conf import settings
from django.core import signing
from django.db import transaction

from .. import files, importer, stop
from ..auth import UserError
from ..models import Job, Source
from .base import Kind
from .lost import has_clip, left_out

PIECE = 4 << 20
HOURS = 12
DAY = 24 * 3600
# Import once this many are waiting, or when nothing has arrived for a moment, so the first photos can be sorted while others are sent.
MANY, QUIET = 25, 3


class Paused(UserError):
    """The owner stopped this phone's import, so it has to wait."""


class Phone(Kind):
    id, name, choose, phone = Source.PHONE, "Phone", "sent", True

    def __init__(self):
        # Which files were waiting when this worker last tried, by source. Forgotten when the app closes, so an interrupted import goes on.
        self.tried = {}

    # A phone that scanned the code can add to one trip, and see or do nothing else.

    def invite(self, trip):
        return signing.dumps([trip.id, time.time()], salt="send")

    def invited(self, trip, token):
        """When the code was made, or nothing if it isn't one for this trip."""
        try:
            to, made = signing.loads(token, salt="send", max_age=HOURS * 3600)
        except (signing.BadSignature, TypeError):
            return None
        return made if to == trip.id else None

    # Stopping

    def last(self, source):
        return source.trip.jobs.filter(kind="import", params__source=source.id).order_by("-id").first()

    def paused(self, source):
        """Whether its import was stopped. A phone that's still sending must not start it again by itself."""
        last = source and self.last(source)
        return bool(last) and last.state in (Job.STOPPING, Job.STOPPED) and not last.params.get("over")

    def welcome(self, trip, label, made):
        """A code that was made after the import was stopped means the owner wants photos from phones again."""
        source = trip.sources.filter(kind=self.id, label=label).first()
        if self.paused(source) and made and made > self.last(source).params.get("stopped", made):
            last = self.last(source)
            Job.objects.filter(id=last.id).update(params={**last.params, "over": True})

    def left(self, source):
        return {"phone": source.label, "waiting": len(self.ready(source))}

    # Receiving

    def folder(self, source):
        return settings.DATA_DIR / "received" / str(source.id)

    def offer(self, trip, label, wanted):
        """What the phone still has to send. Asking again later tells what became of each file. New ones aren't taken while it's paused."""
        source = trip.sources.filter(kind=self.id, label=label).first()
        out, paused = {}, self.paused(source)
        for f in wanted:
            key, name, size = str(f["id"]), str(f["name"]), int(f["size"])
            if not re.fullmatch(r"[0-9a-f]{64}", key) or size < 0:
                raise UserError("That file can't be read")
            if not files.kind_of(name):
                out[key] = {"have": 0, "state": "problem", "problem": "Only photos and videos can be sent"}
                continue
            waiting = Waiting(self.folder(source), key) if source else None
            # What became of it only counts while the trip still has it.
            if waiting and waiting.info and (waiting.info["state"] not in ("added", "there") or waiting.info.get("skipped") or self.known(trip, key, size)):
                out[key] = waiting.about(trip)
            elif self.known(trip, key, size):
                out[key] = {"have": size, "state": "there"}
            elif not paused:
                # Twice, because the copy that waits is only removed once the trip has its own.
                importer.check_space(size * 2)
                if not source:
                    # A phone sends two files at once, and with two of these it would look for one of them in the wrong folder.
                    with transaction.atomic():
                        source = Source.objects.get_or_create(trip=trip, kind=self.id, location=label, managed=True, defaults={"label": label})[0]
                waiting = Waiting(self.folder(source), key)
                waiting.note(name=clean(name), size=size, modified=float(f.get("modified") or 0) / 1000, state="")
                out[key] = waiting.about(trip)
        return {"stopped": paused, "files": out}

    def known(self, trip, key, size):
        """Whether the trip has this file, by looking at it."""
        return any(Path(p).is_file() and os.path.getsize(p) == size and fingerprint(p) == key for p in trip.media.filter(size=size).values_list("path", flat=True))

    def receive(self, trip, label, key, at, total, data):
        """Add a piece. Returns how much of the file is here, which is where the phone goes on."""
        source = trip.sources.filter(kind=self.id, label=label).first()
        waiting = Waiting(self.folder(source), key) if source and re.fullmatch(r"[0-9a-f]{64}", key) else None
        if not waiting or not waiting.info:
            raise UserError("Offer this file first")
        if self.paused(source):
            raise Paused("The import was stopped")
        # Each file fit when it was offered, but maybe not all of them together.
        importer.check_space(len(data))
        return waiting.add(at, total, data)

    # Importing

    def ready(self, source):
        """Files that are whole and not in the trip yet."""
        folder = self.folder(source)
        # Only a file that isn't in the trip yet still has its sums.
        found = [Waiting(folder, p.stem) for p in sorted(folder.glob("*.sums"))] if folder.exists() else []
        return [w for w in found if w.info and w.info["state"] in ("", "problem") and w.whole()]

    def again(self, source):
        return bool(self.ready(source)) or self.paused(source)

    def check(self, location):
        # Location is the phone's name. What it sent is already here.
        if not any(self.again(s) for s in Source.objects.filter(kind=self.id, location=location)):
            raise UserError("Nothing is waiting. Send photos from the phone.")

    def queue(self):
        """Called by the worker when it has nothing else to do. Returns an import if a phone sent something."""
        for source in Source.objects.filter(kind=self.id):
            ready = [w for w in self.ready(source) if not w.info["state"]]
            if not ready or self.paused(source) or len(ready) < MANY and 0 <= time.time() - max(w.part.stat().st_mtime for w in ready) < QUIET:
                continue
            last = self.last(source)
            # Trying the same thing right after it failed, or left it waiting, won't help. Another file, one that's sent again or the owner starts it again.
            now = {(w.key, w.part.stat().st_mtime_ns) for w in ready}
            if last and last.state in (Job.FAILED, Job.DONE) and now <= self.tried.get(source.id, set()):
                continue
            # One transfer is one import, however many times the worker goes back to it.
            if last and last.state == Job.DONE and not source.trip.jobs.filter(id__gt=last.id).exclude(kind__in=["analyze", *Job.QUIET, Job.PARTS]).exists():
                Job.objects.filter(id=last.id).update(state=Job.QUEUED)
            else:
                last = Job.objects.create(trip=source.trip, kind="import", params={"source": source.id})
            # Only now, because on a full disk it can't even be put in line, and then nothing was tried.
            self.tried[source.id] = now
            return last

    @contextmanager
    def items(self, source):
        folder = self.folder(source)
        self.tidy(folder)
        ready = []
        for w in self.ready(source):
            if source.trip.media.filter(origin=origin(w.key)).exists() and self.known(source.trip, w.key, w.info["size"]):
                # The app was closed right after it was added.
                w.note(state="added")
                w.drop()
            else:
                ready.append(w)
        yield [self.item(source.trip, w) for w in ready]

    def item(self, trip, waiting):
        info, key = waiting.info, waiting.key

        @contextmanager
        def fetch():
            if not waiting.intact(key):
                waiting.drop()
                waiting.note(state="damaged")
                raise UserError("It arrived damaged. Send it again.")
            missing = left_out(waiting.part, any_phone=True)
            try:
                yield
            except Exception as e:
                waiting.note(state="problem", problem=str(e))
                raise
            # The phone's owner may delete it there once they hear that it's here.
            files.settled()
            # One of the app's own title pictures is left out on purpose, so there's no use in sending it again.
            waiting.note(state="added" if trip.media.filter(origin=origin(key)).exists() else "there", lost=missing, skipped=not self.known(trip, key, info["size"]))
            waiting.drop()
        return importer.Item(info["name"], origin(key), lambda: open(waiting.part, "rb"), info["modified"] or None, size=info["size"], fetch=fetch,
                             leave=lambda why: waiting.note(state="problem", problem=why))

    def tidy(self, folder):
        """Forget what was dealt with a day ago, and parts nobody came back for in two weeks."""
        for p in folder.glob("*.json") if folder.exists() else ():
            w, age = Waiting(folder, p.stem), time.time() - p.stat().st_mtime
            done = w.info and w.info["state"] in ("added", "there")
            if done and age > DAY or not w.whole() and age > 14 * DAY:
                w.drop()
                p.unlink()


class Waiting:
    """A file on its way: its details, its pieces so far, and the sum of each one."""
    def __init__(self, folder, key):
        self.key, self.details, self.sums = key, folder / f"{key}.json", folder / f"{key}.sums"
        try:
            self.info = json.loads(self.details.read_text())
        except (OSError, ValueError):
            self.info = {}
        # With its own ending, because that's how photos and videos are told apart.
        self.part = folder / f"{key}{PurePosixPath(self.info.get('name', '')).suffix}"

    def note(self, **new):
        self.info = {**self.info, **new}
        self.details.parent.mkdir(parents=True, exist_ok=True)
        temp = self.details.with_suffix(".new")
        temp.write_text(json.dumps(self.info))
        os.replace(temp, self.details)
        self.part = self.details.with_suffix(PurePosixPath(self.info["name"]).suffix)

    def counted(self):
        return self.sums.read_text().split() if self.sums.exists() else []

    def have(self):
        """Only pieces whose sum was saved count. One that was cut off by a power cut is sent again."""
        size = self.part.stat().st_size if self.part.exists() else 0
        whole = len(self.counted())
        return self.info["size"] if size >= self.info["size"] and whole == pieces(self.info["size"]) else min(whole, size // PIECE) * PIECE

    def whole(self):
        return self.have() >= self.info.get("size", 0) and self.part.exists()

    def add(self, at, total, data):
        self.part.parent.mkdir(parents=True, exist_ok=True)
        with open(self.part, "ab") as out:
            # A phone that lost its connection can send a piece again while the first one is still being saved.
            fcntl.flock(out, fcntl.LOCK_EX)
            have, size = self.have(), self.info["size"]
            if self.info["state"] in ("added", "there"):
                self.part.unlink(missing_ok=True)
                return size
            if at != have or not data and size:
                return have
            if len(data) != min(PIECE, size - at) or hashlib.sha256(data).hexdigest() != total:
                raise UserError("That piece arrived damaged")
            out.truncate(have)
            out.write(data)
            out.flush()
            os.fsync(out.fileno())
            before = self.counted()[:have // PIECE]
            self.sums.write_text("\n".join([*before, total]))
            if self.info["state"]:
                self.note(state="")
            return have + len(data)

    def intact(self, key):
        """Compare the whole file on disk with what the phone read, piece by piece."""
        with open(self.part, "rb") as f:
            found = []
            while b := f.read(PIECE):
                found.append(hashlib.sha256(b).hexdigest())
                stop.check()
        return (found or [hashlib.sha256(b"").hexdigest()]) == self.counted() and fingerprint(self.part) == key

    def drop(self):
        self.part.unlink(missing_ok=True)
        self.sums.unlink(missing_ok=True)

    def about(self, trip):
        state = self.info["state"]
        if state in ("added", "there"):
            lost = [what for what in self.info.get("lost", []) if what != "clip" or not has_clip(trip, self.info["name"])]
            return {"have": self.info["size"], "state": state, "lost": lost if state == "added" else []}
        # A problem that's over once it's sent again, like damage on the way, isn't one to show.
        return {"have": self.have(), "state": state if state == "problem" and self.whole() else "", "problem": self.info.get("problem", "")}


def pieces(size):
    return max(1, -(-size // PIECE))


def origin(key):
    return f"phone {key}"


def clean(name):
    """A name that's safe to save under. It comes from outside."""
    # Half of an emoji can be sent, but neither a disk nor the database takes it.
    name = PurePosixPath(name.replace("\\", "/")).name.encode(errors="replace").decode()
    stem, suffix = os.path.splitext(name)
    return f"{files.safe_name(stem.lstrip('.') or 'Photo')[:100]}{suffix.lower() if len(suffix) > 5 else suffix}"


def fingerprint(path):
    """What names a file: its size and the sums of its first and last pieces. The phone works out the same without reading a long video twice."""
    size = os.path.getsize(path)
    with open(path, "rb") as f:
        first = hashlib.sha256(f.read(PIECE)).hexdigest()
        f.seek(max(0, size - PIECE))
        last = hashlib.sha256(f.read(PIECE)).hexdigest()
    return hashlib.sha256(f"{size} {first} {last}".encode()).hexdigest()
