"""Brings files in from folders, cards, USB cameras and Google Takeout."""
import json
import os
import re
import shutil
import zipfile
from collections import Counter
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path, PurePosixPath

from django.conf import settings

from . import files, formats, helper, pairs
from .auth import UserError
from .models import Media, Source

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


class Item:
    """One photo or video waiting to be imported."""
    def __init__(self, name, origin, opener, mtime=None, companions=(), extra=None, path=None, size=None, left=""):
        self.name, self.origin, self.opener, self.mtime = name, origin, opener, mtime
        self.companions, self.extra, self.path, self.size = list(companions), extra or {}, path, size
        # Why it's left out, and what it is once somebody looked inside.
        self.left, self.kind = left, None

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
    for v in Path("/Volumes").iterdir():
        try:
            if (v / "DCIM").is_dir() and not v.is_symlink():
                out.append({"kind": Source.CARD, "id": str(v), "name": v.name})
        except OSError:
            pass
    return out


def check_space(needed):
    free = shutil.disk_usage(settings.PHOTO_TRIPS.parent).free
    if needed > free - 5e9:
        raise UserError(f"This needs {needed / 1e9:.1f} GB and only {free / 1e9:.1f} GB is free. The app keeps 5 GB spare.")


class Importer:
    def __init__(self, source, progress):
        self.source, self.trip, self.progress = source, source.trip, progress
        self.known = set(self.trip.media.values_list("sha256", flat=True))
        # Cameras can reuse a name after a card is formatted, so the size has to match too.
        self.origins = set(self.trip.media.filter(source__location=source.location).values_list("origin", "size"))
        self.added, self.duplicates, self.problems = 0, 0, []

    def save(self, item):
        kind = item.kind or formats.accept(item.name, item.head())[0] or files.kind_of(item.name)
        if self.source.managed:
            folder = files.originals_dir(self.trip, kind)
            with item.opener() as stream:
                path, sha, size = files.save_stream(stream, folder, item.name, item.mtime, lambda s: s in self.known)
        else:
            path, size = item.path, item.size
            sha = files.hash_file(path)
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
        items = [i for i in items if (i.origin, i.size) not in self.origins and self.wanted(i)]
        if self.source.managed:
            check_space(sum(i.size or 0 for i in items))
        for n, item in enumerate(items):
            self.progress(n, len(items), item.name)
            self.attempt(item)
        self.progress(len(items), len(items), "")

    def wanted(self, item):
        """Whether a file is a photo or a video, by what's inside it. The person gets to see each one that isn't, and why."""
        first = None if item.left else item.head()
        item.kind, reason = (None, item.left) if item.left else formats.accept(item.name, first)
        if not item.kind:
            self.problems.append({"file": item.name, "problem": reason, "left": True})
        elif first is None:
            # Looked at again once it's here.
            item.kind = None
            return True
        return bool(item.kind)

    def attempt(self, item):
        try:
            self.save(item)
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
                    total = out["total"]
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
            shutil.rmtree(temp, ignore_errors=True)


def shorten(problems):
    """The whole list, except when hundreds were left out for the same reason, like a camera's own files. Then the rest are only counted."""
    out, count = [], Counter()
    for p in problems:
        count[p["problem"]] += 1
        if not p.get("left") or count[p["problem"]] <= LISTED:
            out.append(p)
    return out + [{"file": f"{n - LISTED:,} more", "problem": reason, "left": True, "more": n - LISTED} for reason, n in count.items()
                  if n > LISTED and any(p.get("left") and p["problem"] == reason for p in out)]


def run(source, progress):
    imp = Importer(source, progress)
    if source.kind == Source.CAMERA:
        imp.from_camera()
    elif source.kind == Source.TAKEOUT:
        with takeout_items(source.location) as items:
            imp.run(items)
    else:
        imp.run(list(folder_items(source.location)))
    imp.problems = shorten(imp.problems)
    source.skipped = imp.problems
    source.save()
    return {"added": imp.added, "duplicates": imp.duplicates, "problems": imp.problems}
