"""Brings files in from folders, cards, USB cameras and Google Takeout."""
import json
import os
import re
import shutil
import zipfile
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager, nullcontext
from datetime import datetime
from pathlib import Path, PurePosixPath

from django.conf import settings

from . import files, helper, system, titles
from .auth import UserError
from .models import Media, Source

# Linked files are only read. Reading several at once takes under half the time.
READERS = 4
SKIP_DIRS = {"Rejects", "Album", "Share", "Review", "My Picks", "@eaDir", "THMBNL"}


class Lost(UserError):
    """The whole source stopped answering, so there's no use in trying its other files. Importing again carries on from there."""


class Item:
    """One photo or video waiting to be imported."""
    def __init__(self, name, origin, opener, mtime=None, companions=(), extra=None, path=None, size=None, fetch=nullcontext, same=None):
        self.name, self.origin, self.opener, self.mtime = name, origin, opener, mtime
        self.companions, self.extra, self.path, self.size = list(companions), extra or {}, path, size
        # Being worked out ahead of time, for linked files.
        self.sha = None
        # For a source that isn't here: brings the file and its companions over while they're copied, and tells if a file here is the same one.
        self.fetch, self.same = fetch, same

    def when(self):
        """About when it was taken, without opening it. Cameras set it on the file."""
        taken = self.extra.get("taken_at")
        return taken.timestamp() if taken else self.mtime if self.mtime is not None else float("inf")


def visible_files(root):
    for folder, dirs, names in os.walk(root):
        dirs[:] = sorted(d for d in dirs if not d.startswith(".") and d not in SKIP_DIRS and not d.endswith((".photoslibrary", ".lrlibrary", ".lrdata")))
        for name in sorted(names):
            if not name.startswith("."):
                yield Path(folder) / name


def together(paths):
    """Each photo and video with the files that belong to it. A RAW and its JPEG or XMP count as one photo."""
    sets = defaultdict(list)
    for p in paths:
        sets[p.parent, p.stem.lower()].append(p)
    for paths in sets.values():
        raws = [p for p in paths if p.suffix.lower() in files.RAW]
        xmp = [p for p in paths if p.suffix.lower() == ".xmp"]
        jpegs = [p for p in paths if p.suffix.lower() in (".jpg", ".jpeg")]
        extras = xmp + jpegs if raws else []
        for p in paths:
            if files.kind_of(p.name) and p not in extras:
                yield p, extras if p in raws else xmp


def folder_items(root):
    """Photos and videos in a folder."""
    root = Path(root)
    if not root.is_dir():
        raise UserError("That folder isn't available. If it's on a card or drive, connect it again.")
    for p, companions in together(visible_files(root)):
        st = p.stat()
        yield Item(p.name, str(p), lambda p=p: open(p, "rb"), st.st_mtime, companions, path=p, size=st.st_size)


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
    opened = []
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
                if info.filename.endswith(".json"):
                    entries.append((info.filename, lambda a=archive, i=info: a.read(i)))
                elif files.kind_of(info.filename):
                    media.append((info.filename, f"{z}::{info.filename}", lambda a=archive, i=info: a.open(i), info.file_size))
        if location.is_dir():
            for p in visible_files(location):
                if p.suffix.lower() == ".json":
                    entries.append((p.as_posix(), p.read_bytes))
                elif files.kind_of(p.name):
                    media.append((p.as_posix(), str(p), lambda p=p: open(p, "rb"), p.stat().st_size))
        index = takeout_index(entries)
        yield [Item(PurePosixPath(path).name, origin, opener, extra=match(index, path), size=size) for path, origin, opener, size in media]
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


class Importer:
    def __init__(self, source, progress):
        self.source, self.trip, self.progress = source, source.trip, progress
        self.known = set(self.trip.media.values_list("sha256", flat=True))
        # Cameras can reuse a name after a card is formatted, so the size has to match too.
        self.origins = set(self.trip.media.filter(source__location=source.location).values_list("origin", "size"))
        self.added, self.duplicates, self.problems = 0, 0, []
        # Anything else worth telling about where the files came from.
        self.notes = {}

    def save(self, item):
        kind = files.kind_of(item.name)
        if self.source.kind in (Source.FOLDER, Source.TAKEOUT) and item.name.lower().endswith((".jpg", ".jpeg")):
            with item.opener() as stream:
                if titles.marked(stream.read(titles.HEAD)):
                    # The app made it for an album, so it isn't anybody's photo.
                    return
        if self.source.managed:
            folder = files.originals_dir(self.trip, kind)
            with item.opener() as stream:
                path, sha, size = files.save_stream(stream, folder, item.name, item.mtime, lambda s: s in self.known)
        else:
            path, size = item.path, item.size
            sha = item.sha.result() if item.sha else files.hash_file(path)
        if sha in self.known:
            self.duplicates += 1
            return
        companions = []
        for c in item.companions:
            if self.source.managed:
                dst = files.free_path(folder, path.stem + c.suffix)
                files.clone(c, dst)
                companions.append(str(dst))
            else:
                companions.append(str(c))
        extra = {k: v for k, v in item.extra.items() if k != "title"}
        Media.objects.create(trip=self.trip, source=self.source, kind=kind, managed=self.source.managed, filename=path.name, path=str(path),
                             origin=item.origin, companions=companions, size=size, sha256=sha, **extra)
        self.known.add(sha)
        self.added += 1

    def run(self, items):
        # The earliest first, because photos can be sorted while the rest are still coming in.
        items = sorted((i for i in items if (i.origin, i.size) not in self.origins), key=Item.when)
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

    def have(self, item):
        """Whether the trip already has this exact file, for a source that can tell without sending it."""
        paths = self.trip.media.filter(size=item.size).values_list("path", flat=True)
        return bool(item.same) and any(Path(p).exists() and item.same(p) for p in paths)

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
        temp = settings.DATA_DIR / "camera"
        shutil.rmtree(temp, ignore_errors=True)
        temp.mkdir(parents=True)
        total = n = 0
        try:
            for out in helper.stream("camera-fetch", self.source.location, temp, lines=[f"{size}\t{key}" for key, size in self.origins]):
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
                elif files.kind_of(out["name"]):
                    self.attempt(Item(out["name"], out["key"], lambda: open(path, "rb"), out.get("created")))
                path.unlink(missing_ok=True)
        finally:
            shutil.rmtree(temp, ignore_errors=True)


def run(source, progress, only=None):
    # They describe their files with what's in here.
    from . import sources
    kind, imp, lost = sources.get(source.kind), Importer(source, progress), None
    source.only, before = only, source.media.order_by("-id").values_list("id", flat=True).first() or 0
    try:
        kind.bring(imp)
    except Lost as e:
        lost = e
    source.skipped = imp.problems
    source.save()
    if lost:
        raise Lost(f"{lost} {f'{imp.added:,} added so far.' if imp.added else 'Nothing was added.'} Import again to carry on.")
    left_out = kind.phone and sources.lost.summary(source.trip, source.media.filter(id__gt=before), source.kind == Source.PHONE)
    return {"added": imp.added, "duplicates": imp.duplicates, "problems": imp.problems, **imp.notes, **({"lost": left_out} if left_out else {})}
