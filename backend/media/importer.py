"""Brings files in from folders, cards, USB cameras and Google Takeout.

Good to know:
- A card or USB camera can use a name again after it's formatted, and many cameras make every RAW the same size. So a file is only passed over when its
  time is the same too, and otherwise its contents are compared. On a USB camera this hasn't been tried with a real one.
- `Lost` means the whole source stopped answering. The import fails, what arrived is prepared, and importing again goes on from there.
- While files come in, `analysis.alongside` already gets full batches of photos ready, so sorting starts after the first 25 files and not after a whole
  card. The analysis after the import does the rest: videos, because a Live Photo's clip can't be told from an ordinary video until its photo is there, and
  files that couldn't be opened. A problem there is logged and never stops an import.
- Files that couldn't be opened are tried again after every import, because a drive may have been unplugged.
- A photo that's away (`Media.AWAY`) is passed over and not brought back: only the owner does that. An import that offers such photos doesn't count them as
  copies but says `on_drive`. Then the Finish page offers to take them from there, which is an import with `away`, and brings back only the very same
  contents. What a phone sends is always kept, so that photo is back.
- A RAW and a JPEG count as one photo only when they have the same name, camera and second. Every file that's left out is listed with the reason.
"""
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
from types import SimpleNamespace

from django.conf import settings
from django.db.models.functions import Coalesce

from . import choices, files, formats, helper, linked, pairs, stop, system, titles
from .auth import UserError
from .inuse import InUse
from .models import Archived, Job, Media, Source

# Linked files are only read. Reading several at once takes under half the time.
READERS = 4
OURS = {"Journey", "Kept copies", "Rejects", "Album", "Share", "Review", "My Picks"}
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
    """The whole source stopped answering, so there's no use in trying its other files. Importing again carries on from there, unless `then` says what does."""
    def __init__(self, message, then="Import again to carry on."):
        super().__init__(message)
        self.then = then


CHANGED = "It changed or was cut off while it was being read, so it wasn't added. Check the file and import again"


def still(path, size, mtime):
    """Whether a file is as it was when it was listed."""
    try:
        st = os.stat(path)
    except OSError:
        return False
    return (st.st_size, st.st_mtime) == (size, mtime)


def made_here(folder):
    """Whether it's in a folder that finishing a trip fills and empties, also through a link. Originals are fine: nothing that's used is ever moved out of those."""
    p = Path(folder).resolve()
    return any(files.same(up.name) in map(files.same, OURS) and any(linked.one_folder(up.parent.parent, top) for top in (settings.PHOTO_TRIPS, settings.VIDEO_TRIPS)) for up in (p, *p.parents))


class Item:
    """One photo or video waiting to be imported."""
    def __init__(self, name, origin, opener, mtime=None, companions=(), extra=None, path=None, size=None, fetch=nullcontext, same=None, left="", leave=None, beside=(), packed=False):
        self.name, self.origin, self.opener, self.mtime = name, origin, opener, mtime
        self.companions, self.extra, self.path, self.size = list(companions), extra or {}, path, size
        # Being worked out ahead of time, for linked files.
        self.sha = None
        # For a source that isn't here: brings the file and its companions over while they're copied, and tells if a file here is the same one.
        self.fetch, self.same = fetch, same
        # For such a source: (ending, size) of the files that belong to it, which aren't here to look at either.
        self.beside = beside
        # Why it's left out, and what it is once somebody looked inside.
        self.left, self.kind = left, None
        # Tells the source that it stays out, and why, so it isn't offered again and again.
        self.leave = leave
        # It's in a zip. Those get the name of an earlier one, so where it was says nothing about what it is.
        self.packed = packed

    def whole(self, size):
        """Raises if what was read isn't the file that was listed: cut off, still being written, or changed meanwhile."""
        if self.size is not None and size != self.size or self.path and not still(self.path, self.size, self.mtime):
            raise UserError(CHANGED)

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
    """What Google noted about a photo. It comes from outside, so anything in it can be missing or make no sense, and then only that is left out."""
    try:
        d = json.loads(raw)
    except (ValueError, RecursionError):
        return None
    if not isinstance(d, dict) or "photoTakenTime" not in d:
        return None
    out = {"title": d["title"] if isinstance(d.get("title"), str) else ""}
    try:
        out["taken_at"] = datetime.fromtimestamp(int(d["photoTakenTime"]["timestamp"]))
    except (KeyError, TypeError, ValueError, OverflowError, OSError):
        pass
    geo = d["geoData"] if isinstance(d.get("geoData"), dict) else {}
    place = [geo.get(k) for k in ("latitude", "longitude")]
    # Google writes zeros when it doesn't know.
    if all(type(v) in (int, float) and abs(v) <= most for v, most in zip(place, (90, 180))) and any(place):
        out["latitude"], out["longitude"] = place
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
                    media.append((info.filename, f"{z}::{info.filename}", lambda a=archive, i=info: a.open(i), info.file_size, True))
        if location.is_dir():
            for p in visible_files(location, left):
                if p in zips:
                    continue
                if p.suffix.lower() == ".json" and p.stat().st_size < DETAILS:
                    entries.append((p.as_posix(), p.read_bytes))
                else:
                    media.append((p.as_posix(), str(p), lambda p=p: open(p, "rb"), p.stat().st_size, False))
        index = takeout_index(entries)
        yield [Item(PurePosixPath(path).name, origin, opener, extra=match(index, path), size=size, packed=packed) for path, origin, opener, size, packed in media] + list(left_items(location, left))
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


def like(path, st):
    """Whether a copy here is most likely the file with these details, without reading either. Copies keep the time, which a cloud doesn't tell."""
    try:
        here = os.stat(path)
    except OSError:
        return False
    return here.st_size == st.st_size and (st.st_mtime is None or abs(here.st_mtime - st.st_mtime) <= 2)


def drives_with(trip, ids):
    """The drives that have these photos, in words."""
    from . import away
    return away.names(trip.away.filter(media__in=ids))


def its_own(used, row):
    """The names that are taken, except the one that a file on a drive had here."""
    from . import away
    return away.Names(used, row)


class Importer:
    """`away` means that the owner only wants the photos that a drive has now, from here instead."""
    def __init__(self, source, progress, away=False):
        from . import sources
        self.source, self.trip, self.progress, self.only_away = source, source.trip, progress, away
        self.known = set(self.trip.media.values_list("sha256", flat=True))
        # What's only on a drive: {photo: (its sum, its size)}, and the ones that were offered and stay there.
        self.away, self.stay = {i: (sha, size) for i, sha, size in self.trip.media.filter(state=Media.AWAY).values_list("id", "sha256", "size")}, set()
        self.used = InUse()
        # Cameras can reuse a name after a card is formatted, and even a size, so the time has to match too where there's one: {(origin, size): [(copy, when it was taken, photo)]}.
        # A source without times, like a cloud, has nothing but the copy to go by (`gone`).
        self.origins, self.gone = {}, set()
        for origin, size, path, taken, state, media in self.trip.media.filter(**sources.get(source.kind).seen(source)).values_list("origin", "size", "path", Coalesce("read_at", "taken_at"), "state", "id"):
            # Without the copy, when it was taken still says which photo it was. One that's gone without having been rejected is fetched again.
            if not (away and state == Media.AWAY):
                there = state in (Media.TRASHED, Media.AWAY) or Path(path).exists()
                self.origins.setdefault((origin, size), []).append((path, taken if there else None, media))
                if not there:
                    self.gone.add(media)
        self.added, self.duplicates, self.problems = 0, 0, []
        # Photos whose copy was gone and is back, and rejects in the Trash that were left out.
        self.restored, self.rejected = 0, 0
        # Files that came later than the photo they belong to, like the JPEG of a RAW.
        self.attached = 0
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
                path, sha, size = files.save_stream(stream, folder, item.name, item.mtime, self.held, self.used, item.whole)
        else:
            path, size = item.path, item.size
            sha = item.sha.result() if item.sha else files.hash_file(path)
            item.whole(size)
        if self.only_away and not self.wants(sha):
            return
        if sha in self.known:
            m = self.trip.media.get(sha256=sha)
            if (path is None or not self.source.managed) and self.held(sha):
                if m.state == Media.AWAY:
                    self.stay.add(m.id)
                self.duplicates += m.state not in (Media.TRASHED, Media.AWAY) and not self.here(item)
                self.rejected += m.state == Media.TRASHED
            else:
                self.bring_back(m, item, path)
            self.attach(m, item.companions)
            return
        companions, beside = [], {}
        for c in item.companions:
            if self.source.managed:
                # The JPEG of a RAW is an original too, so it's copied and compared just as carefully. The RAW has its name by now, so there's no stopping here.
                try:
                    with stop.after(), open(c, "rb") as stream:
                        copy, known = self.copy_companion(c, stream, folder, path.stem)
                        companions.append(copy)
                        beside |= known
                except (OSError, UserError) as e:
                    # The photo itself is here, so it counts. Importing again adds this one to it.
                    self.problems.append({"file": Path(c).name, "problem": str(e)})
            else:
                companions.append(str(c))
                beside |= self.noted(c, files.hash_file(c), Path(c).stat().st_size)
        extra = {k: v for k, v in item.extra.items() if k != "title"}
        m = Media.objects.create(trip=self.trip, source=self.source, kind=kind, managed=self.source.managed, filename=path.name, path=str(path),
                             origin=item.origin, companions=companions, beside=beside, size=size, sha256=sha, **extra)
        self.known.add(sha)
        for p in (path, *companions):
            self.used.add(p, m.id, self.trip.id)
        self.added += 1

    def wants(self, sha):
        """Whether these are the exact contents of a photo that only a drive has."""
        return any(sha == known for known, _ in self.away.values())

    def held(self, sha):
        """Whether a file with these contents can be left out, because the trip has it. The database saying so isn't enough: its copy has to be here and still be the same."""
        if self.only_away:
            return not self.wants(sha)
        if sha not in self.known:
            return False
        m = self.trip.media.get(sha256=sha)
        if m.state == Media.TRASHED:
            # The owner didn't want it, and it's still where this came from. What a phone sent is only here, so that comes back instead of being thrown away.
            return self.source.kind != Source.PHONE
        if m.state == Media.AWAY:
            # The owner moved it to a drive on purpose, so they say when it comes back. What a phone sent is only here, so that counts.
            return self.source.kind != Source.PHONE
        try:
            if (files.own(m.path) if m.managed else Path(m.path).is_file()) and os.path.getsize(m.path) == m.size and files.hash_file(m.path) == sha:
                return True
        except OSError:
            pass
        if not m.managed:
            # Whoever sends from a phone doesn't need to know the names of folders here.
            where = "" if self.source.kind == Source.PHONE else f" from {m.source.label}"
            raise UserError(f"The trip already has this one{where}, but its file can't be read now. Connect the drive it's on and try again, so nothing gets lost")
        return False

    def bring_back(self, m, item, path):
        """Give a photo whose copy is gone from this Mac its file again. Its choices and everything else about it stay."""
        if not self.source.managed:
            with open(item.path, "rb") as stream:
                path = files.save_stream(stream, files.originals_dir(self.trip, m.kind), item.name, item.mtime, used=self.used, whole=item.whole)[0]
        home = Path(m.path)
        if m.state == Media.AWAY:
            # The drive keeps its copy. What stood next to the photo is still only there.
            m.away.filter(path=m.path).delete()
            self.away.pop(m.id, None)
        if m.managed and home.parent == Path(path).parent and not os.path.lexists(home) and not self.used.others(home, m.id) and files.same(home) not in self.used.moving:
            # Its own name was kept for it.
            try:
                files.give_name(path, home)
                path = home
            except FileExistsError:
                pass
        if not m.managed:
            # It was linked, and its original went to the Trash. This one is a copy of the app's.
            m.managed, m.source, m.origin, m.companions, m.beside = True, self.source, item.origin, [], {}
            for row in m.away.filter(copy__role=Archived.BESIDE):
                row.path = str(Path(path).with_suffix(Path(row.path).suffix))
                row.save(update_fields=["path"])
                m.companions.append(row.path)
        m.path, m.state = str(path), Media.ACTIVE
        m.save(update_fields=["path", "state", "managed", "source", "origin", "companions", "beside"])
        self.used.add(path, m.id, self.trip.id)
        choices.touch(self.trip.id, [m.id])
        self.restored += 1

    def copy_companion(self, c, stream, folder, stem, used=None):
        st = os.fstat(stream.fileno())

        def whole(size):
            if size != st.st_size or not still(c, st.st_size, st.st_mtime):
                raise UserError(f"{c.name} next to it changed or was cut off while it was being read. Import again to add it")
        path, sha, size = files.save_stream(stream, folder, stem + c.suffix, st.st_mtime, used=used or self.used, whole=whole)
        return str(path), self.noted(c, sha, size)

    def noted(self, c, sha, size):
        """What to remember of a companion, so exactly that file can be removed from where it came from."""
        return {Path(c).suffix.lower(): {"sha": sha, "size": size, "source": self.source.id, "origin": str(c)}}

    def note_again(self, m, c, copy, size):
        """Remember what's in a file next to a photo from before that was noted. A linked one is read again, because the owner may have edited it since."""
        known = m.beside.get(c.suffix.lower())
        if known and (m.managed or known["source"] != self.source.id) or m.managed != self.source.managed:
            return
        sha = files.hash_file(c)
        if known and known["sha"] == sha or m.managed and files.hash_file(copy) != sha:
            return
        m.beside = {**m.beside, **self.noted(c, sha, size)}
        m.save(update_fields=["beside"])

    def attach(self, m, companions):
        """Add the files next to a photo that came later than the photo itself. A different one with the same ending is left out, and said so."""
        for c in map(Path, companions):
            if m.state == Media.TRASHED:
                return
            there = next((r for r in m.away.filter(copy__role=Archived.BESIDE).select_related("copy") if Path(r.path).suffix.lower() == c.suffix.lower()), None)
            if there or m.state == Media.AWAY:
                if there and files.hash_file(c) != there.copy.sha256:
                    self.problems.append({"file": c.name, "problem": f"It's another version than the one on {there.copy.archive.name}, so it was left out. Bring its photo back first, then import this again", "left": True})
                    continue
                if not there:
                    self.problems.append({"file": c.name, "problem": "It belongs to a photo that's only on a drive now. Bring that one back first, then import this again", "left": True})
                    continue
                if m.state == Media.AWAY:
                    continue
            st = c.stat()
            near = [p for p in m.companions if Path(p).suffix.lower() == c.suffix.lower() and Path(p).is_file()]
            if any(like(p, st) or files.hash_file(p) == files.hash_file(c) for p in near):
                self.note_again(m, c, near[0], st.st_size)
                continue
            if near or m.managed != self.source.managed:
                why = "the trip already has another version of it, and keeps that one" if near else f"the trip reads that photo where it is, in {m.source.label}" if not m.managed else "the trip has its own copy of that photo. Add this folder as copies to get this file too"
                self.problems.append({"file": c.name, "problem": f"It belongs to a photo that's here, but {why}", "left": True})
                continue
            if m.managed:
                with stop.after(), open(c, "rb") as stream:
                    path, known = self.copy_companion(c, stream, files.originals_dir(self.trip, m.kind), Path(m.path).stem, there and its_own(self.used, there))
            else:
                path, known = str(c), self.noted(c, files.hash_file(c), st.st_size)
            # In place of one with that ending that's gone.
            m.companions = [p for p in m.companions if Path(p).suffix.lower() != c.suffix.lower()] + [path]
            m.beside = {**m.beside, **known}
            m.save(update_fields=["companions", "beside"])
            if there:
                # The very same one that was only on the drive, so it's back with its photo.
                there.delete()
            self.used.add(path, m.id, self.trip.id)
            self.attached += not there

    def beside(self, media, item):
        """Whether something belongs to a photo that was imported before, and came since. Only a quick look: `attach` compares."""
        found = [(c.suffix, c.stat()) for c in item.companions] or [(ending, SimpleNamespace(st_size=size, st_mtime=None)) for ending, size in item.beside]
        if not found:
            return False
        near, known = self.trip.media.exclude(state=Media.TRASHED).filter(id=media).values_list("companions", "beside").first() or (None, {})
        if near is not None and item.companions and (not self.source.managed or any(c.suffix.lower() not in known for c in item.companions)):
            return True
        return near is not None and not all(any(Path(p).suffix.lower() == ending.lower() and like(p, st) for p in near) for ending, st in found)

    def told(self):
        """What the owner hears about it."""
        if self.only_away:
            # Whatever this didn't have.
            self.stay = set(self.away)
        on_drive = {"on_drive": {"count": len(self.stay), "name": drives_with(self.trip, self.stay)}} if self.stay else {}
        return {"added": self.added, "duplicates": self.duplicates, "problems": self.problems, **self.notes, **on_drive,
                **{k: n for k, n in (("restored", self.restored), ("rejected_before", self.rejected), ("attached", self.attached)) if n}}

    def run(self, items):
        # The earliest first, because photos can be sorted while the rest are still coming in.
        new, late, trashed = [], [], set(self.trip.media.filter(state=Media.TRASHED).values_list("id", flat=True))
        for i in items:
            if self.only_away and i.size is not None and i.size not in {size for _, size in self.away.values()}:
                continue
            # A phone only sends what the trip doesn't have anymore, and `save` says what happens then. Left out here, it would wait forever.
            known = None if self.source.kind == Source.PHONE else self.here(i)
            if known in self.away:
                self.stay.add(known)
            if known in trashed:
                # It's there again, or still. The owner hears that it stays out.
                self.rejected += 1
                continue
            if known and i.path and self.beside(known, i):
                late.append((known, i))
            # Files in a cloud come together, so the photo is fetched once more too.
            elif (not known or self.beside(known, i)) and self.wanted(i):
                new.append(i)
        items = sorted(new, key=Item.when)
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
            for known, item in late:
                try:
                    self.attach(self.trip.media.select_related("source").get(id=known), item.companions)
                except Exception as e:
                    self.problems.append({"file": item.name, "problem": str(e) or type(e).__name__})
        self.progress(len(items), len(items), "")

    def here(self, item):
        """The photo that this very file was imported as before, or nothing. RAW files can all have one size, so a file on a disk needs the same time too, or it's compared by its contents."""
        known = self.origins.get((item.origin, item.size), [])
        if known and item.packed:
            try:
                with item.opener() as f:
                    sha = files.hash_open(f)
            except Exception:
                # `attempt` says what's wrong with it.
                return None
            same = set(self.trip.media.filter(id__in=[media for *_, media in known], sha256=sha).values_list("id", flat=True))
            known = [k for k in known if k[2] in same]
        # Cards keep times in steps of two seconds.
        return next((media for path, _, media in known if (not item.path and media not in self.gone) or item.path == Path(path) or any(abs(t - item.mtime) <= 2 for t in saved(path))), None)

    def on_camera(self):
        """What the helper needs to leave out what was imported, as "size, name, times"."""
        times = {k: [str(t) for path, taken, _ in known for t in [*saved(path), *([taken.timestamp()] if taken else [])]] for k, known in self.origins.items()}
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
            if self.have(item) and not item.beside:
                self.duplicates += 1
                return
            with item.fetch():
                self.save(item)
        except Lost:
            raise
        except Exception as e:
            from . import sources
            if sources.get(self.source.kind).gone(self.source):
                raise Lost(f"{self.source.label} was disconnected.") from e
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
                if "skipped" in out:
                    # It was imported before, and the trip may only have it on a drive.
                    self.stay |= {m for _, _, m in self.origins.get((out["skipped"], out["size"]), []) if m in self.away}
                    continue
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
                    if (not self.only_away or self.wants(files.hash_file(path))) and self.wanted(item):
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


def run(source, progress, only=None, away=False):
    # They describe their files with what's in here.
    from . import sources
    kind, imp, ended = sources.get(source.kind), Importer(source, progress, away), None
    source.only, before = only, source.media.order_by("-id").values_list("id", flat=True).first() or 0
    try:
        kind.bring(imp)
    except (Lost, stop.Stopped) as e:
        ended = e
    imp.problems = shorten(imp.problems)
    source.skipped = imp.problems
    source.save()
    if imp.only_away:
        from . import away as away_files
        away_files.let_go(source.trip)
    if isinstance(ended, stop.Stopped):
        # Looking at what phones left out would only make someone wait who wants something else to happen.
        return imp.told()
    if ended:
        raise Lost(f"{ended} {f'{imp.added:,} added so far.' if imp.added else 'Nothing was added.'} {ended.then}", ended.then)
    left_out = kind.phone and sources.lost.summary(source.trip, source.media.filter(id__gt=before), source.kind == Source.PHONE)
    return {**imp.told(), **({"lost": left_out} if left_out else {})}
