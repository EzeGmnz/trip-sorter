"""Brings files in from folders, cards, USB cameras and Google Takeout."""
import json
import os
import re
import shutil
import zipfile
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager, nullcontext
from datetime import datetime
from pathlib import Path, PurePosixPath

from django.conf import settings

from . import choices, files, formats, helper, pairs, stop, system, titles
from .auth import UserError
from .inuse import InUse
from .models import Job, Media, Source

# Linked files are only read. Reading several at once takes under half the time.
READERS = 4
OURS = {"Rejects", "Album", "Share", "Review", "My Picks"}
# Google's notes about a photo are about 1 KB each. A huge one is something else, or a trap.
DETAILS = 1 << 20
SKIP_DIRS = OURS | {"@eaDir", "THMBNL"}
LIBRARIES = (".photoslibrary", ".lrlibrary", ".lrdata")
# What macOS and Windows leave in every folder for themselves. Everything else that's left out is listed.
SYSTEM = {".DS_Store", ".localized", ".nomedia", ".apdisk", "Thumbs.db", "desktop.ini", "Icon\r", ".Spotlight-V100", ".fseventsd", ".Trashes", ".TemporaryItems",
          ".DocumentRevisions-V100", ".VolumeIcon.icns", ".com.apple.timemachine.donotpresent", ".metadata_never_index"}
# How many files to list for one reason, before only counting them.
LISTED = 100
# Where files from a camera wait, one at a time.
CAMERA = "camera"


class Lost(UserError):
    """The whole source stopped answering, so there's no use in trying its other files. Importing again carries on from there."""


class Item:
    """One photo or video waiting to be imported."""
    def __init__(self, name, origin, opener, mtime=None, companions=(), extra=None, path=None, size=None, fetch=nullcontext, same=None, left="", leave=None):
        self.name, self.origin, self.opener, self.mtime = name, origin, opener, mtime
        self.companions, self.extra, self.path, self.size = list(companions), extra or {}, path, size
        # Being worked out ahead of time, for linked files.
        self.sha = None
        # For a source that isn't here: brings the file and its companions over while they're copied, and tells if a file here is the same one.
        self.fetch, self.same = fetch, same
        # Why it's left out, and what it is once somebody looked inside.
        self.left, self.kind = left, None
        # Tells the source that it stays out, and why, so it isn't offered again and again.
        self.leave = leave

    def when(self):
        """About when it was taken, without opening it. Cameras set it on the file."""
        taken = self.extra.get("taken_at")
        return taken.timestamp() if taken else self.mtime if self.mtime is not None else float("inf")

    def head(self):
        """Its first bytes, or None when it can't be read yet."""
        try:
            with self.opener() as f:
                return f.read(formats.HEAD)
        except Exception:
            return None


def visible_files(root, left=None):
    """Every file in a folder and the ones inside it. What's passed over goes in `left` as (path, why)."""
    left = [] if left is None else left

    def enter(folder, d):
        if d in SYSTEM:
            return False
        reason = ("It has the name of a folder this app makes, so it may hold copies. Rename the folder to add what's in it" if d in OURS else
                  "It holds small previews a camera or a drive made" if d in SKIP_DIRS else
                  "It's the library of another app. Export the photos from that app into a folder, then add that" if d.endswith(LIBRARIES) else
                  "It's a hidden folder" if d.startswith(".") else "")
        if reason:
            left.append((Path(folder) / d, reason))
        return not reason

    for folder, dirs, names in os.walk(root, onerror=lambda e: left.append((Path(e.filename), "This folder couldn't be read"))):
        dirs[:] = sorted(d for d in dirs if enter(folder, d))
        for name in sorted(names):
            if not name.startswith("."):
                if name not in SYSTEM:
                    yield Path(folder) / name
            elif name not in SYSTEM and not name.startswith("._"):
                left.append((Path(folder) / name, "It was in the phone's trash" if name.startswith(".trashed-") else
                             "It wasn't finished saving when it was copied" if name.startswith(".pending-") else "It's a hidden file"))


def left_items(root, left):
    """Files and folders to show as left out, by where they are in what was added."""
    for p, reason in left:
        yield Item(str(p.relative_to(root)) if p != root else p.name, str(p), None, left=reason)


def folder_items(root):
    """Everything in a folder, with what belongs together as one, and what's left out with the reason."""
    root, left = Path(root), []
    if not root.is_dir():
        raise UserError("That folder isn't available. If it's on a card or drive, connect it again.")
    for p, companions in pairs.together(visible_files(root, left)):
        stop.check()
        try:
            st = p.stat()
        except OSError:
            left.append((p, "It's a link to a file that isn't there"))
            continue
        yield Item(p.name, str(p), lambda p=p: open(p, "rb"), st.st_mtime, companions, path=p, size=st.st_size)
    yield from left_items(root, left)


# Google Takeout: details live in a JSON file next to each photo

def takeout_details(raw):
    try:
        d = json.loads(raw)
    except ValueError:
        return None
    if not isinstance(d, dict) or "photoTakenTime" not in d:
        return None
    out = {"title": d.get("title", "")}
    try:
        out["taken_at"] = datetime.fromtimestamp(int(d["photoTakenTime"]["timestamp"]))
    except (KeyError, ValueError, OSError):
        pass
    geo = d.get("geoData") or {}
    if geo.get("latitude") or geo.get("longitude"):
        out["latitude"], out["longitude"] = geo["latitude"], geo["longitude"]
    return out


def number(name):
    m = re.search(r"\((\d+)\)(?=\.[^.]*$|$)", name)
    return m[1] if m else ""


def takeout_index(entries):
    """Map (folder, photo title, copy number) to details. entries: (posix path, read function)."""
    index = {}
    for path, read in entries:
        stop.check()
        d = takeout_details(read())
        if d:
            p = PurePosixPath(path)
            index[str(p.parent), d["title"].lower(), number(p.name)] = d
    return index


def match(index, path):
    p = PurePosixPath(path)
    n = number(p.name)
    plain = p.name.replace(f"({n})", "") if n else p.name
    folder, plain = str(p.parent), plain.lower()
    found = index.get((folder, plain, n))
    if not found:
        # Takeout shortens long names, and edited copies share the original's details.
        stem, ext = os.path.splitext(plain)
        stem = re.sub(r"-(edited|editado|modifié|bearbeitet)$", "", stem)
        options = [d for (f, title, k), d in index.items() if f == folder and k == n and title.endswith(ext)
                   and (title == stem + ext or (len(stem) >= 40 and title.startswith(stem)))]
        found = options[0] if len(options) == 1 else None
    return found or {}


@contextmanager
def takeout_items(location):
    location = Path(location)
    zips = [location] if location.suffix.lower() == ".zip" else sorted(location.glob("*.zip")) if location.is_dir() else []
    opened, left = [], []
    try:
        entries, media = [], []
        for z in zips:
            try:
                archive = zipfile.ZipFile(z)
            except zipfile.BadZipFile:
                raise UserError(f"{z.name} is damaged or still downloading")
            opened.append(archive)
            for info in archive.infolist():
                if info.is_dir():
                    continue
                if info.filename.endswith(".json") and info.file_size < DETAILS:
                    entries.append((info.filename, lambda a=archive, i=info: a.read(i)))
                else:
                    media.append((info.filename, f"{z}::{info.filename}", lambda a=archive, i=info: a.open(i), info.file_size))
        if location.is_dir():
            for p in visible_files(location, left):
                if p in zips:
                    continue
                if p.suffix.lower() == ".json" and p.stat().st_size < DETAILS:
                    entries.append((p.as_posix(), p.read_bytes))
                else:
                    media.append((p.as_posix(), str(p), lambda p=p: open(p, "rb"), p.stat().st_size))
        index = takeout_index(entries)
        yield [Item(PurePosixPath(path).name, origin, opener, extra=match(index, path), size=size) for path, origin, opener, size in media] + list(left_items(location, left))
    finally:
        for a in opened:
            a.close()


def cards():
    out = []
    for v in system.drives():
        try:
            if (v / "DCIM").is_dir() and not v.is_symlink():
                out.append({"kind": Source.CARD, "id": str(v), "name": v.name})
        except OSError:
            pass
    return out


def check_space(needed):
    # The very first import has no folder yet.
    settings.PHOTO_TRIPS.mkdir(parents=True, exist_ok=True)
    free = shutil.disk_usage(settings.PHOTO_TRIPS).free
    if needed > free - 5e9:
        raise UserError(f"This needs {needed / 1e9:.1f} GB and only {free / 1e9:.1f} GB is free. The app keeps 5 GB spare.")


def saved(path):
    """When a file was last changed, in a list, which is empty when it's gone."""
    try:
        return [os.stat(path).st_mtime]
    except OSError:
        return []


class Importer:
    def __init__(self, source, progress):
        self.source, self.trip, self.progress = source, source.trip, progress
        self.known = set(self.trip.media.values_list("sha256", flat=True))
        self.used = InUse()
        # Cameras can reuse a name after a card is formatted, and even a size, so the time has to match too where there's one: {(origin, size): [(copy, when it was taken)]}.
        self.origins = {}
        for origin, size, path, taken, state in self.trip.media.filter(source__location=source.location).values_list("origin", "size", "path", "taken_at", "state"):
            # Without the copy, when it was taken still says which photo it was. One that's gone without having been rejected is fetched again.
            self.origins.setdefault((origin, size), []).append((path, taken if state == Media.TRASHED or Path(path).exists() else None))
        self.added, self.duplicates, self.problems = 0, 0, []
        # Photos whose copy was gone and is back, and rejects in the Trash that were left out.
        self.restored, self.rejected = 0, 0
        # Anything else worth telling about where the files came from.
        self.notes = {}

    def save(self, item):
        kind = item.kind or formats.accept(item.name, item.head())[0] or files.kind_of(item.name)
        if item.name.lower().endswith((".jpg", ".jpeg")):
            with item.opener() as stream:
                if titles.marked(stream.read(titles.HEAD)):
                    # The app made it for an album, so it isn't anybody's photo, whoever it went around with.
                    return
        if self.source.managed:
            folder = files.originals_dir(self.trip, kind)
            with item.opener() as stream:
                path, sha, size = files.save_stream(stream, folder, item.name, item.mtime, self.held, self.used)
        else:
            path, size = item.path, item.size
            sha = item.sha.result() if item.sha else files.hash_file(path)
        if sha in self.known:
            m = self.trip.media.get(sha256=sha)
            if (path is None or not self.source.managed) and self.held(sha):
                self.duplicates += m.state != Media.TRASHED
                self.rejected += m.state == Media.TRASHED
            else:
                self.bring_back(m, item, path)
            return
        companions = []
        for c in item.companions:
            if self.source.managed:
                # The JPEG of a RAW is an original too, so it's copied and compared just as carefully. The RAW has its name by now, so there's no stopping here.
                with stop.after(), open(c, "rb") as stream:
                    companions.append(str(files.save_stream(stream, folder, path.stem + c.suffix, c.stat().st_mtime, used=self.used)[0]))
            else:
                companions.append(str(c))
        extra = {k: v for k, v in item.extra.items() if k != "title"}
        m = Media.objects.create(trip=self.trip, source=self.source, kind=kind, managed=self.source.managed, filename=path.name, path=str(path),
                             origin=item.origin, companions=companions, size=size, sha256=sha, **extra)
        self.known.add(sha)
        for p in (path, *companions):
            self.used.add(p, m.id, self.trip.id)
        self.added += 1

    def held(self, sha):
        """Whether a file with these contents can be left out, because the trip has it. The database saying so isn't enough: its copy has to be here and still be the same."""
        if sha not in self.known:
            return False
        m = self.trip.media.get(sha256=sha)
        if m.state == Media.TRASHED:
            # The owner didn't want it, and it's still where this came from. What a phone sent is only here, so that comes back instead of being thrown away.
            return self.source.kind != Source.PHONE
        try:
            if (files.own(m.path) if m.managed else Path(m.path).is_file()) and os.path.getsize(m.path) == m.size and files.hash_file(m.path) == sha:
                return True
        except OSError:
            pass
        if not m.managed:
            raise UserError(f"The trip already has this one from {m.source.label}, where it can't be read now. Connect that and try again, so nothing gets lost")
        return False

    def bring_back(self, m, item, path):
        """Give a photo whose copy is gone from this Mac its file again. Its choices and everything else about it stay."""
        if not self.source.managed:
            with open(item.path, "rb") as stream:
                path = files.save_stream(stream, files.originals_dir(self.trip, m.kind), item.name, item.mtime, used=self.used)[0]
        m.path, m.state = str(path), Media.ACTIVE
        m.save(update_fields=["path", "state"])
        self.used.add(path, m.id, self.trip.id)
        choices.touch(self.trip.id, [m.id])
        self.restored += 1

    def told(self):
        """What the owner hears about it."""
        return {"added": self.added, "duplicates": self.duplicates, "problems": self.problems, **self.notes,
                **{k: n for k, n in (("restored", self.restored), ("rejected_before", self.rejected)) if n}}

    def run(self, items):
        # The earliest first, because photos can be sorted while the rest are still coming in.
        items = sorted((i for i in items if not self.here(i) and self.wanted(i)), key=Item.when)
        if self.source.managed:
            check_space(sum(i.size or 0 for i in items))
        with ThreadPoolExecutor(READERS) as pool:
            try:
                if not self.source.managed:
                    for item in items:
                        item.sha = pool.submit(files.hash_file, item.path)
                for n, item in enumerate(items):
                    self.progress(n, len(items), item.name)
                    self.attempt(item)
            finally:
                pool.shutdown(cancel_futures=True)
        self.progress(len(items), len(items), "")

    def here(self, item):
        """Whether this very file was imported before. RAW files can all have one size, so a file on a disk needs the same time too, or it's compared by its contents."""
        known = self.origins.get((item.origin, item.size), [])
        if not item.path or any(item.path == Path(path) for path, _ in known):
            return bool(known)
        # Cards keep times in steps of two seconds.
        return any(abs(t - item.mtime) <= 2 for path, _ in known for t in saved(path))

    def on_camera(self):
        """What the helper needs to leave out what was imported, as "size, name, times"."""
        times = {k: [str(t) for path, taken in known for t in [*saved(path), *([taken.timestamp()] if taken else [])]] for k, known in self.origins.items()}
        return [f"{size}\t{key}\t{','.join(at)}" for (key, size), at in times.items() if at]

    def have(self, item):
        """Whether the trip already has this exact file, for a source that can tell without sending it."""
        paths = self.trip.media.filter(size=item.size).values_list("path", flat=True)
        return bool(item.same) and any(Path(p).exists() and item.same(p) for p in paths)

    def wanted(self, item):
        """Whether a file is a photo or a video, by what's inside it. The person gets to see each one that isn't, and why."""
        stop.check()
        first = None if item.left else item.head()
        item.kind, reason = (None, item.left) if item.left else formats.accept(item.name, first)
        if not item.kind:
            self.problems.append({"file": item.name, "problem": reason, "left": True})
            if item.leave:
                item.leave(reason)
        elif first is None:
            # Looked at again once it's here.
            item.kind = None
            return True
        return bool(item.kind)

    def attempt(self, item):
        try:
            if self.have(item):
                self.duplicates += 1
                return
            with item.fetch():
                self.save(item)
        except Lost:
            raise
        except Exception as e:
            self.problems.append({"file": item.name, "problem": str(e) or type(e).__name__})

    def from_camera(self):
        """Download over USB one file at a time, then store each like any other import."""
        temp = settings.DATA_DIR / CAMERA
        shutil.rmtree(temp, ignore_errors=True)
        temp.mkdir(parents=True)
        total = n = 0
        coming = stop.arriving(helper.stream("camera-fetch", self.source.location, temp, lines=self.on_camera()))
        try:
            for out in coming:
                if "total" in out:
                    total, self.notes = out["total"], {k: True for k in ("icloud", "empty") if out.get(k)}
                if "key" not in out:
                    continue
                self.progress(n, total, out["name"])
                n += 1
                if "error" in out:
                    self.problems.append({"file": out["name"], "problem": out["error"]})
                    continue
                path = Path(out["path"])
                if path.stat().st_size != out["size"]:
                    self.problems.append({"file": out["name"], "problem": "The download was incomplete"})
                else:
                    item = Item(out["name"], out["key"], lambda: open(path, "rb"), out.get("created"))
                    if self.wanted(item):
                        self.attempt(item)
                path.unlink(missing_ok=True)
        finally:
            # First, so nothing is still being saved in there.
            coming.close()
            shutil.rmtree(temp, ignore_errors=True)


def stopped(job, result=None):
    """End an import because its owner asked. What arrived stays. Without a result it hadn't begun, or the app was closed before it could tell."""
    from . import sources
    source = Source.objects.get(id=job.params["source"])
    if result is None:
        added = source.media.filter(id__gt=job.params["before"]).count() if "before" in job.params else job.result.get("added", 0)
        result = {"added": added, "duplicates": 0, "problems": []}
    Job.objects.filter(id=job.id).update(state=Job.STOPPED, message="", result={**result, **sources.get(source.kind).left(source)})


def clear(trip):
    """Remove the copy an import was making when the app closed. It never got its real name, so nothing refers to it."""
    for kind in ("photo", "video"):
        for p in files.originals_dir(trip, kind).glob(".*.part"):
            p.unlink(missing_ok=True)
    shutil.rmtree(settings.DATA_DIR / CAMERA, ignore_errors=True)


def shorten(problems):
    """The whole list, except when hundreds were left out for the same reason, like a camera's own files. Then the rest are only counted."""
    out, count = [], Counter()
    for p in problems:
        count[p["problem"]] += 1
        if not p.get("left") or count[p["problem"]] <= LISTED:
            out.append(p)
    return out + [{"file": f"{n - LISTED:,} more", "problem": reason, "left": True, "more": n - LISTED} for reason, n in count.items()
                  if n > LISTED and any(p.get("left") and p["problem"] == reason for p in out)]


def run(source, progress, only=None):
    # They describe their files with what's in here.
    from . import sources
    kind, imp, ended = sources.get(source.kind), Importer(source, progress), None
    source.only, before = only, source.media.order_by("-id").values_list("id", flat=True).first() or 0
    try:
        kind.bring(imp)
    except (Lost, stop.Stopped) as e:
        ended = e
    imp.problems = shorten(imp.problems)
    source.skipped = imp.problems
    source.save()
    if isinstance(ended, stop.Stopped):
        # Looking at what phones left out would only make someone wait who wants something else to happen.
        return imp.told()
    if ended:
        raise Lost(f"{ended} {f'{imp.added:,} added so far.' if imp.added else 'Nothing was added.'} Import again to carry on.")
    left_out = kind.phone and sources.lost.summary(source.trip, source.media.filter(id__gt=before), source.kind == Source.PHONE)
    return {**imp.told(), **({"lost": left_out} if left_out else {})}
