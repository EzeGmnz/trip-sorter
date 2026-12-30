"""Archives a finished trip on an external drive, and reads it again later to say if everything is still there.

On the drive a trip is an ordinary folder that needs no app: `Album` as the finish made it, `Originals` and `Videos` with the originals of what was
picked, and a list of checksums. Nothing on the drive is ever moved, overwritten or removed, except the one hidden file that's being written. So a
file that changed here goes next to the one from before, and one that was edited there stays.

Good to know:
- An archive is known by the drive's volume UUID and its folder on it, never by the drive's name or where it's mounted.
- The app's own hidden file is in `Archive.making` before it exists. A file that changed goes next to the older one with `-2`, so each new list of
  checksums is a file of its own too, and `shasum -a 256 -c` reads it.
- Every file is read back from the drive and not from memory (`system.past_cache`). exFAT and FAT have no exclusive rename, keep times in steps of up to 2
  s, and give accents back in another form, so copies are compared by contents and names with `files.same`.
- Notes on edits next to two photos with one name can be about either. The drive gets them, and they stay on the Mac too (`Wish.unsure`).
- After changing anything here, run the random test that `away.py` describes.
"""
import errno
import hashlib
import io
import os
import shutil
import stat
from collections import defaultdict
from contextlib import suppress
from datetime import datetime
from pathlib import Path, PurePosixPath
from secrets import token_hex

from . import away, choices, drives, files, folders, formats, importer, pairs, stop, system, undo
from .auth import UserError
from .drives import Drive
from .files import same
from .models import Archive, Archived, Media, Vote

ALBUM, ORIGINAL, BESIDE, LIST = Archived.ALBUM, Archived.ORIGINAL, Archived.BESIDE, Archived.LIST
# Where trips go on a drive until the owner picks another folder.
FOLDER = "Trip archive"
# What stays free on a drive, because the drive needs some room for itself too.
SPARE = 200 << 20
FULL = (errno.ENOSPC, errno.EDQUOT)
SAME, CHANGED, MISSING = "same", "changed", "missing"


def look_here(path):
    """What stays the same as long as nobody writes to a file on this Mac."""
    st = os.stat(path)
    return [st.st_size, st.st_mtime_ns, st.st_ino]


class Wish:
    """A file that should be on the drive."""

    def __init__(self, role, source, folder, name, media=None, sha="", size=0, title=False, unsure=False):
        # `unsure` is for notes on edits that can be about another photo as well, so they're copied and also stay here.
        self.role, self.source, self.media, self.sha, self.title, self.unsure = role, source, media, sha, title, unsure
        self.plain = self.folder, self.name = folder, name
        try:
            self.look = look_here(source)
            self.size = self.look[0]
        except OSError:
            # Its drive may be somewhere else. Said when its turn comes.
            self.look, self.size = None, size

    def fit(self, drive):
        """Take names that this drive's format can have."""
        folder, name = self.plain
        self.folder, self.name = "/".join(map(drive.name_for, PurePosixPath(folder).parts)), drive.name_for(name)
        return self

    @property
    def path(self):
        return f"{self.folder}/{self.name}" if self.folder else self.name

    @property
    def kind(self):
        """Contents are looked for among the finished copies or among the originals, never across."""
        return kind_of(self.role)

    def open(self):
        return open(self.source, "rb")


def kind_of(role):
    return ORIGINAL if role == BESIDE else role


def picks(trip):
    """The photos that are archived, and how many others there are: ones nobody is sure about, ones nobody sorted, and ones chosen since the finish."""
    made, votes, chosen = folders.made_from(trip) or {}, choices.decided(trip), []
    left = {"unsure": 0, "unsorted": 0, "later": 0}
    for m in trip.media.filter(still=None).exclude(state=Media.TRASHED).select_related("clip").defer("fingerprint", "clip__fingerprint"):
        choice, then = votes.get(m.id), made.get(str(m.id), [""])[0]
        if choice in choices.KEPT:
            # One that can't be opened is in no folder, but it was picked, and the drive may have the last copy one day.
            if then in choices.KEPT or m.error and str(m.id) in made:
                chosen.append(m)
            else:
                left["later"] += 1
        elif choice != Vote.REJECT:
            left["unsure" if choice == Vote.MAYBE else "unsorted"] += 1
    return chosen, left


def tail(name, stem):
    """What a file's name adds to its photo's: ".NEF", ".NEF.xmp" or ".xmp"."""
    return name[len(stem):] if same(name[:len(stem)]) == same(stem) else Path(name).suffix


def sidecars(path, inside):
    """Notes on edits next to a photo that have its name, like the ones Lightroom writes after an import. `inside` remembers what's in each folder."""
    if path.parent not in inside:
        by_name = inside[path.parent] = defaultdict(list)
        with suppress(OSError):
            for p in path.parent.iterdir():
                if formats.kind_of(p.name) or formats.ending(p) in formats.SIDECARS and p.is_file() and not p.is_symlink():
                    by_name[pairs.stem(p)].append(p)
    return sorted(p for p in inside[path.parent].get(same(path.stem), []) if formats.ending(p) in formats.SIDECARS)


def namesakes(path, inside, mine):
    """Whether another photo or video in its folder has its name, so those notes don't say which one they're about. Ask `sidecars` first."""
    return any(same(p) not in mine for p in inside[path.parent].get(same(path.stem), []) if formats.ending(p) not in formats.SIDECARS)


def new_sidecar(path, known):
    """Whether one of those is there by now that isn't among the `known` files. Quick, because it's asked right before each photo moves."""
    path, known = Path(path), {same(p) for p in known}
    return any(same(p) not in known and os.path.lexists(p) for ending in formats.SIDECARS for p in (path.with_suffix(ending), path.with_name(path.name + ending)))


def others(trip, every):
    """Files in the trip's folders that aren't archived, because the app didn't make or import them. Only named, because nobody said what they are."""
    if not trip.finished_at or folders.sharing(trip):
        return []
    known = {same(w.source) for w in every} | {same(p) for path, more in trip.media.values_list("path", "companions") for p in (path, *more)}
    last = folders.finishes(trip).filter(undone_at=None).first()
    made = {same(c["path"]) for a in filter(None, (last, trip.actions.filter(kind="journey").order_by("-id").first())) for c in a.details["created"]}
    # Of what the app made, Share can be edited, and a later finish brings those along.
    share, edited = files.photo_dir(trip) / "Share", {same(new) for _, new, _ in last.details.get("carried", [])} if last else set()
    out = []
    for top in (files.photo_dir(trip), files.video_dir(trip)):
        for folder, dirs, names in os.walk(top):
            dirs[:] = sorted(d for d in dirs if not d.startswith("."))
            for p in (Path(folder) / n for n in sorted(names) if not n.startswith(".")):
                if same(p) in known:
                    continue
                why = "" if same(p) in made else "The app didn't import or make it, so it isn't copied to the drive"
                with suppress(OSError):
                    if p.parent == top / undo.KEPT:
                        why = "It's a copy that was kept because its original isn't good, and it isn't copied to the drive"
                    elif p.is_relative_to(share) and (same(p) in edited or same(p) in made and p.stat().st_mtime > trip.finished_at.timestamp() + 2):
                        why = "It was edited, and Share isn't copied to the drive"
                if why:
                    out.append({"file": p.relative_to(top).as_posix(), "problem": why, "left": True})
    return out


def wishes(trip, chosen, originals):
    """Every file that should be on the drive, in the order they go there."""
    album, ids, mine = files.photo_dir(trip) / "Album", {same(name): i for name, i in folders.album_names(trip).items()}, {m.id for m in chosen}
    photos, titles = folders.album_files(trip)
    out = []
    for p, title in [*((p, False) for p in photos), *((p, True) for _, p in titles)]:
        media = None if title else ids.get(same(p.stem))
        # One that's a reject or in doubt by now stays out, although its copy is there until the next finish.
        if media is None or media in mine:
            at = p.relative_to(album)
            out.append(Wish(ALBUM, p, "/".join(("Album", *at.parts[:-1])), p.name, media, title=title))
    if not originals:
        return out
    names, inside, seen = folders.output_names(trip, chosen), {}, {same(c) for more in trip.media.values_list("companions", flat=True) for c in more}
    for m in chosen:
        # A Live Photo's clip stays next to its photo, with the same name.
        folder, clip = "Originals" if m.kind == Media.PHOTO else "Videos", getattr(m, "clip", None)
        mine = {same(p) for x in (m, clip) if x for p in (x.path, *x.companions)}
        for x in filter(None, (m, clip)):
            stem = Path(x.path).stem
            out.append(Wish(ORIGINAL, Path(x.path), folder, names[m.id] + Path(x.path).suffix, x.id, x.sha256, x.size))
            more = [p for p in sidecars(Path(x.path), inside) if same(p) not in seen]
            seen |= {same(p) for p in more}
            unsure = bool(more) and namesakes(Path(x.path), inside, mine)
            out += [Wish(BESIDE, Path(c), folder, names[m.id] + tail(Path(c).name, stem), x.id, unsure=unsure and c in more) for c in (*x.companions, *more)]
    return out


class Copies:
    """The files an archive has by now, found by what's in them."""

    def __init__(self, archive):
        self.paths, self.sums, self.looks, self.sizes, self.taken = {}, defaultdict(list), {}, set(), set()
        for row in archive.files.filter(named=True).order_by("id") if archive else ():
            self.add(row)

    def add(self, row):
        self.paths[same(row.path)] = row
        self.sums[kind_of(row.role), row.sha256].append(row)
        self.looks[kind_of(row.role), row.media_id, *row.source] = row
        self.sizes.add(row.size)

    def drop(self, row):
        self.paths.pop(same(row.path), None)
        self.sums[kind_of(row.role), row.sha256].remove(row)

    def of(self, wish, read=False):
        """Copies of this very file that no other one counts on, the one with its own name first. Without `read` it's a quick guess."""
        at = self.paths.get(same(wish.path))
        # Nobody wrote to it since it was copied, or it isn't here now to compare and the drive has it.
        before = self.looks.get((wish.kind, wish.media, *wish.look)) if wish.look else at if at and at.media_id == wish.media else None
        if not wish.sha and before:
            wish.sha = before.sha256
        if not wish.sha and read and wish.look and wish.size in self.sizes:
            wish.sha = files.hash_file(wish.source)
        return sorted((r for r in self.sums.get((wish.kind, wish.sha), []) if r.id not in self.taken), key=lambda r: r is not at) if wish.sha else []


def room(size, block):
    """What a file takes on a disk, which gives out whole blocks."""
    return -(-size // block) * block


# Before archiving

def parent_of(archive):
    at = PurePosixPath(archive.folder).parent
    return "" if at == PurePosixPath(".") else str(at)


def on(trip, drive, folder):
    """The archive of this trip in this folder, if there is one."""
    return next((a for a in trip.archives.filter(drive=drive).order_by("-id") if same(parent_of(a)) == same(folder)), None)


def usual_folder(trip, drive):
    last = trip.archives.filter(drive=drive).order_by("-id").first() or Archive.objects.filter(drive=drive).order_by("-id").first()
    return parent_of(last) if last else FOLDER


def overview(trip):
    """What the owner reads before and after archiving: the drives, how much would go there, and the archives there are."""
    cant, all_ = "", []
    try:
        all_ = drives.found(quick=True)
    except UserError as e:
        cant = str(e)
    chosen, left = picks(trip) if trip.finished_at else ([], {})
    every = wishes(trip, chosen, True) if trip.finished_at and not folders.sharing(trip) else []
    sizes = {"album": [w for w in every if w.role == ALBUM], "originals": every}
    out = []
    for d in all_:
        try:
            free, block = shutil.disk_usage(d["path"]).free, os.statvfs(d["path"]).f_frsize
        except OSError:
            continue
        why, folder = drives.why_not(trip, d, all_) or elsewhere(trip, d["id"]), usual_folder(trip, d["id"])
        archive = None if why else on(trip, d["id"], folder)
        # Quick, so without reading anything. Archiving itself looks properly before it begins.
        copies, drive = Copies(archive if archive and Path(d["path"], archive.folder).is_dir() else None), Drive(d)
        out.append({"id": d["id"], "name": d["name"], "free": max(0, free - SPARE), "why": why, "folder": folder,
                    "left": {} if why else {what: sum(room(w.size, block) for w in some if not copies.of(w.fit(drive))) for what, some in sizes.items()},
                    "too_big": 0 if why else sum(bool(drive.too_big(w.size)) for w in every)})
    return {"cant": cant, "drives": sorted(out, key=lambda d: (bool(d["why"]), d["name"])), "left_out": left,
            "sizes": {what: {"files": len(some), "bytes": sum(w.size for w in some)} for what, some in sizes.items()},
            "archives": [told(a, all_) for a in trip.archives.order_by("-id")], "on_camera": away.on_camera(trip), "others": importer.shorten(others(trip, every)), "offered": away.offered(trip)}


def elsewhere(trip, drive):
    """Why a trip can't go to a drive while another one has the only originals, or an empty string."""
    rows = trip.away.exclude(copy__archive__drive=drive)
    return f"The originals are {away.where(rows)}".rstrip(".") if rows.exists() else ""


def told(archive, all_):
    d = next((d for d in all_ if d["id"] == archive.drive), None)
    roles = set(archive.files.filter(named=True).values_list("role", flat=True).distinct())
    return {"id": archive.id, "drive": archive.drive, "name": d["name"] if d else archive.name, "folder": archive.folder, "connected": bool(d), "whole": archive.whole,
            "files": archive.files.filter(named=True).exclude(role=LIST).count(), "originals": bool(roles & {ORIGINAL, BESIDE}),
            "archived_at": archive.archived_at and archive.archived_at.isoformat(), "checked_at": archive.checked_at and archive.checked_at.isoformat(), "problems": archive.problems, "damage": archive.damage, "away": away.told(archive, bool(d))}


def connected(archive):
    """The drive an archive is on. Raises UserError when it isn't here."""
    if not (d := drives.one(archive.drive, drives.found())):
        raise UserError(f"{archive.name} isn't connected")
    return d


def show(archive):
    d = connected(archive)
    with Drive(d) as drive:
        try:
            system.reveal(drive.folder(archive.folder, make=False))
        except FileNotFoundError:
            raise UserError(f"{archive.folder} isn't on {d['name']} anymore") from None


# Archiving

class Copying:
    def __init__(self, archive, drive):
        self.archive, self.drive, self.home = archive, drive, drive.folder(archive.folder)
        self.tidy()
        self.copies, self.problems = Copies(archive), []

    def tidy(self):
        """Settle what an interruption left: the hidden file goes, and a file that was about to get its name counts if it did."""
        if self.archive.making:
            try:
                self.hidden().unlink(missing_ok=True)
            except OSError:
                self.drive.there()
                raise UserError(f"This Mac can't write on {self.drive.name} now, and an interrupted copy has to be cleared there first") from None
            self.archive.making = ""
            self.archive.save(update_fields=["making"])
        for row in self.archive.files.filter(named=False):
            try:
                whole = drives.hash_there(self.home / row.path) == row.sha256
            except FileNotFoundError:
                whole = False
            if whole:
                self.record(row)
            else:
                row.delete()

    def hidden(self):
        return self.home / self.archive.making

    def record(self, row):
        st = os.lstat(self.home / row.path)
        row.look, row.named = [st.st_size, st.st_mtime_ns], True
        row.save()

    def state(self, row, read=False):
        """How a file on the drive is now. It's only read when something about it is different, or when asked."""
        path = self.home / row.path
        try:
            st = os.lstat(path)
            if not stat.S_ISREG(st.st_mode) or not self.drive.holds(st):
                return CHANGED
            look = [st.st_size, st.st_mtime_ns]
            if look == row.look and not read:
                return SAME
            if st.st_size != row.size or drives.hash_there(path) != row.sha256:
                return CHANGED
        except (FileNotFoundError, NotADirectoryError):
            return MISSING
        if look != row.look:
            # Some formats keep local time, so all their files look different after the clocks change.
            row.look = look
            row.save(update_fields=["look"])
        return SAME

    def trouble(self, name, e):
        """Note why one file didn't go there. Raises when it's the drive, because then no other file would either."""
        self.drive.there()
        if isinstance(e, OSError) and e.errno in FULL:
            raise UserError(f"{self.drive.name} is full. What was copied stays on it. Make room there, then archive again to go on.") from None
        self.problems.append({"file": name, "problem": (e.strerror if isinstance(e, OSError) else "") or str(e) or type(e).__name__})

    def there(self, wish):
        """The copy that makes this file done, or None if it has to go there."""
        edited = None
        for row in self.copies.of(wish, read=True):
            state = self.state(row)
            if state == MISSING:
                self.copies.drop(row)
                # One that this Mac doesn't have either stays listed, so nobody forgets that it's lost.
                if not row.away.exists():
                    row.delete()
            elif state == SAME or wish.role == ALBUM:
                # An album photo that was edited on the drive is the owner's version of it. An original has to be the very same.
                if state == SAME:
                    self.copies.taken.add(row.id)
                    if wish.look and row.source != wish.look:
                        row.source = wish.look
                        row.save(update_fields=["source"])
                    return row, False
                edited = edited or row
        if edited:
            self.copies.taken.add(edited.id)
        return edited and (edited, True)

    def put(self, wish, stream=None):
        """Copy one file, read it again from the drive, and only then give it a name that's free."""
        self.drive.there()
        folder, h, size = self.drive.folder(f"{self.archive.folder}/{wish.folder}"), hashlib.sha256(), 0
        if not self.archive.making:
            self.archive.making = f".trip-sorter-{token_hex(8)}"
            self.archive.save(update_fields=["making"])
        temp, row = self.hidden(), None
        try:
            with stream or wish.open() as src, open(temp, "xb") as out:
                if not self.drive.holds(os.fstat(out.fileno())):
                    raise drives.Gone(f"{self.drive.name} was disconnected")
                system.past_cache(out)
                while b := src.read(files.CHUNK):
                    stop.check()
                    h.update(b)
                    out.write(b)
                    size += len(b)
                out.flush()
                system.settle(out)
            sha = h.hexdigest()
            if wish.look and (size != wish.look[0] or look_here(wish.source) != wish.look):
                raise UserError("It changed while it was being copied. Archive again to add it")
            if wish.sha and sha != wish.sha:
                raise UserError("It isn't the file that was imported anymore, so it wasn't archived")
            if drives.hash_there(temp) != sha:
                raise UserError("What's on the drive isn't what was copied to it. The drive or its cable may be failing")
            if wish.look:
                try:
                    os.utime(temp, ns=(wish.look[1], wish.look[1]))
                except OSError:
                    # Not every format knows every date.
                    pass
            row = Archived(archive=self.archive, media_id=wish.media, role=wish.role, sha256=sha, size=size, source=wish.look or [])

            def note(path):
                # Written down before it gets each name it tries, so an interruption never leaves a file nobody knows.
                row.path = path.relative_to(self.home).as_posix()
                row.save()
            path = files.give_free_name(temp, folder, wish.name, self.taken, note)
            files.sync_folder(folder)
            self.drive.there()
            self.record(row)
            self.copies.add(row)
            self.copies.taken.add(row.id)
            return path
        except BaseException:
            if row and row.id and not row.named and self.still_here() and not os.path.lexists(self.home / row.path):
                row.delete()
            raise
        finally:
            try:
                temp.unlink(missing_ok=True)
            except OSError:
                # The drive went away with it. It's cleared the next time, because its name was written down.
                pass

    def still_here(self):
        try:
            self.drive.there()
        except drives.Gone:
            return False
        return True

    def taken(self, path):
        """Names that aren't free: anything that's there, and what the archive had there before."""
        return os.path.lexists(path) or same(path.relative_to(self.home).as_posix()) in self.copies.paths

    def run(self, every, progress):
        """Bring over what isn't there yet. Returns what the owner hears."""
        out = {"files": len(every), "copied": 0, "bytes": 0, "there": 0, "edited": 0, "elsewhere": 0, "stopped": False}
        try:
            self.bring(self.missing(every, progress, out), progress, out)
            self.write_list()
            try:
                files.sync_folder(self.home, last=True)
            except OSError:
                self.drive.there()
        except stop.Stopped:
            out["stopped"] = True
        if not os.path.lexists(self.hidden()):
            self.archive.making = ""
        return {**out, "problems": self.problems}

    def missing(self, every, progress, out):
        todo, folders = [], set()
        for n, w in enumerate(every):
            stop.check()
            w.fit(self.drive)
            progress(n, len(every), w.name)
            try:
                if found := self.there(w):
                    row, edited = found
                    out["there"] += 1
                    out["edited"] += edited
                    out["elsewhere"] += not w.title and same(PurePosixPath(row.path).parent) != same(w.folder)
                    folders |= {same(PurePosixPath(row.path).parent)}
                elif not w.look:
                    raise UserError("It isn't available here. If it's on another drive, connect that one too, then archive again")
                elif why := self.drive.too_big(w.size):
                    raise UserError(why)
                else:
                    todo.append(w)
            except (OSError, UserError) as e:
                self.trouble(w.name, e)
        # A title picture only goes where photos are. When the album was divided again, photos on the drive stay where they were.
        folders |= {same(w.folder) for w in todo if not w.title}
        return [w for w in todo if not w.title or same(w.folder) in folders]

    def bring(self, todo, progress, out):
        block, free = os.statvfs(self.drive.path).f_frsize, shutil.disk_usage(self.drive.path).free
        need = sum(room(w.size, block) for w in todo)
        if need > max(0, free - SPARE):
            raise UserError(f"This needs {need / 1e9:.1f} GB more on {self.drive.name}, and {max(0, free - SPARE) / 1e9:.1f} GB is free there. Nothing was copied.")
        for n, w in enumerate(todo):
            stop.check()
            progress(n, len(todo), w.name)
            try:
                self.put(w)
                out["copied"] += 1
                out["bytes"] += w.size
            except (OSError, UserError) as e:
                self.trouble(w.name, e)
        progress(len(todo), len(todo), "")

    def write_list(self):
        """A new list of checksums when there's anything new. The ones from before stay, and are still right about their files."""
        rows, name = self.archive.files.filter(named=True), f"Checksums {datetime.now():%Y-%m-%d}.txt"
        last, listed = rows.filter(role=LIST).order_by("-id").first(), rows.exclude(role=LIST).order_by("path")
        try:
            state = self.state(last) if last else MISSING
            if not listed or state == SAME and not listed.filter(id__gt=last.id).exists():
                return
            if last and state == MISSING:
                self.copies.drop(last)
                last.delete()
            name, lines = files.free_path(self.home, name, self.taken).name, []
            for path, sha in listed.values_list("path", "sha256"):
                # As `shasum` writes names with these in them.
                odd = path.replace("\\", "\\\\").replace("\n", "\\n")
                lines.append(f"{'' if odd == path else chr(92)}{sha}  {odd}\n")
            text = (f"# {len(lines):,} files of the trip {self.archive.trip.name}, archived with Trip Sorter.\n# To check them on a Mac, open Terminal in this folder and run:\n"
                    f"# shasum -a 256 -c \"{name}\"\n#\n{''.join(lines)}")
            self.put(Wish(LIST, "", "", name), io.BytesIO(text.encode()))
        except (OSError, UserError) as e:
            self.trouble(name, e)


def archive(trip, progress, drive, folder, originals):
    """Copy a finished trip to a drive, or bring its archive up to date."""
    folders.on_its_own(trip)
    if not trip.finished_at:
        raise UserError("Finish the trip first")
    every, folder = wishes(trip, picks(trip)[0], originals), drives.inside(folder)
    if not every:
        raise UserError("There's nothing to archive yet")
    d = drives.usable(trip, drive)
    if why := elsewhere(trip, drive):
        raise UserError(f"{why}.")
    with Drive(d) as held:
        a = on(trip, drive, folder)
        if not a:
            parent, others = held.folder(folder), {same(f) for f in Archive.objects.filter(drive=drive).values_list("folder", flat=True)}

            def seen(path):
                return path.relative_to(held.path).as_posix()
            # A folder that's there and isn't this trip's stays out of it, whatever is in it.
            home = files.free_path(parent, held.name_for(files.safe_name(trip.name)), lambda p: os.path.lexists(p) or same(seen(p)) in others)
            a = Archive(trip=trip, drive=drive, folder=seen(home))
        a.name, a.originals, a.whole = d["name"], originals, False
        a.save()
        work = Copying(a, held)
        out = work.run(every, progress)
        a.problems = out["problems"]
        if not out["stopped"]:
            # What a check found is either put right by now, or still counts as edited until the next check.
            a.whole, a.archived_at, a.damage = not a.problems, datetime.now(), []
        a.save()
    return {**out, "archive": a.id}


def check(trip, progress, archive_id):
    """Read every file of an archive again and say what's missing or different. Changes nothing on the drive."""
    a = trip.archives.get(id=archive_id)
    d = connected(a)
    with Drive(d) as held:
        try:
            held.folder(a.folder, make=False)
        except FileNotFoundError:
            raise UserError(f"{a.folder} isn't on {d['name']}. If you moved or renamed it, put it back, then check again.") from None
        work, rows, out = Copying(a, held), a.files.filter(named=True).order_by("path"), {"checked": 0, "missing": 0, "different": 0, "stopped": False}
        total = rows.count()
        try:
            for n, row in enumerate(rows):
                stop.check()
                progress(n, total, PurePosixPath(row.path).name)
                try:
                    held.there()
                    state = work.state(row, read=True)
                except (OSError, UserError) as e:
                    work.trouble(row.path, e)
                    continue
                out["checked"] += 1
                if state != SAME:
                    # Pulled out just now, everything would look missing.
                    held.there()
                    out["missing" if state == MISSING else "different"] += 1
                    why = "It isn't there anymore" if state == MISSING else "It isn't what was archived anymore. It was edited since, or it's damaged"
                    if row.away.exists():
                        why += ". This Mac doesn't have it either. If it's still in the Trash, put it back from there now"
                    work.problems.append({"file": row.path, "problem": why})
        except stop.Stopped:
            out["stopped"] = True
        a.name = d["name"]
        if not out["stopped"]:
            a.checked_at, a.damage = datetime.now(), work.problems
        a.save()
    return {**out, "problems": work.problems, "archive": a.id}
