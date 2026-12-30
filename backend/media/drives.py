"""External drives: which are connected, why one can't hold an archive, and staying sure that it's the same one while files go there.

A drive can be pulled out at any moment. What was its folder can then be an ordinary one on this Mac, or another drive with the same name. So nothing
here trusts a path: `Drive` keeps the drive's own folder open, and compares.

Good to know:
- `there()` is asked around each file, because a drive that's pulled out leaves an ordinary folder on the Mac that would take the files.
"""
import os
import re
import stat
from pathlib import Path, PurePosixPath

from django.conf import settings

from . import files, system
from .auth import UserError
from .models import Source

# The largest file a format takes. FAT32 counts sizes in 32 bits.
MOST = {"msdos": (1 << 32) - 1}
FORMATS = {"msdos": "FAT32", "exfat": "exFAT", "ntfs": "NTFS"}
# These come from Windows, which can't open names with some characters. A Mac writes them anyway, in a way that only a Mac reads.
WINDOWS = {"msdos", "exfat", "ntfs"}
# Where photos came from a disk, so a drive could be the one.
ON_DISK = (Source.CARD, Source.FOLDER, Source.TAKEOUT, Source.AIRDROP)


class Gone(UserError):
    """The drive isn't there anymore, so there's no use in trying other files."""


def found(quick=False):
    return system.externals(quick)


def device(path):
    try:
        return os.stat(path).st_dev
    except OSError:
        return None


def share_a_disk(d, paths, all_):
    """Whether any of these paths is on the same device as this drive, also when it's another volume on it."""
    there = {device(p) for p in paths} - {None}
    return any(set(d["disks"]) & set(o["disks"]) for o in all_ if device(o["path"]) in there)


def places(trip):
    """Everywhere the app or this trip has something. Any of these folders, or a single file, can be a link to another disk."""
    tops = [settings.WORKSPACE, settings.DATA_DIR, settings.PHOTO_TRIPS, settings.VIDEO_TRIPS, files.photo_dir(trip), files.video_dir(trip)]
    return [*tops, *(p for top in tops[4:] if top.is_dir() for p in top.iterdir()), *(p for path, more in trip.media.values_list("path", "companions") for p in (path, *more))]


def came_from(trip, d, all_):
    """Whether photos of this trip were imported from this drive or card, also when it has another name now."""
    sources = trip.sources.filter(kind__in=ON_DISK)
    if share_a_disk(d, [s.location for s in sources], all_):
        return True
    top = Path(d["path"])
    for s in sources:
        some = list(s.media.exclude(origin="").order_by("id").values_list("origin", "size"))
        for origin, size in some[:2] + some[len(some) // 2:][:2] + some[-2:]:
            p = Path(origin)
            if not p.is_relative_to(top.parent) or len(p.relative_to(top.parent).parts) < 2:
                continue
            try:
                if os.path.getsize(top.joinpath(*p.relative_to(top.parent).parts[1:])) == size:
                    return True
            except OSError:
                pass
    return False


def why_not(trip, d, all_):
    """Why this trip can't be archived on a drive, or an empty string."""
    if d["image"]:
        return "It's a disk image, so a file on some other disk"
    if d["inside"]:
        return "It's part of this Mac's own disk, so everything would still be in one place"
    if share_a_disk(d, places(trip), all_):
        return "Photos of this trip or Trip Sorter's own files are on it, so everything would still be in one place"
    if d["backup"]:
        return "Time Machine uses it for backups"
    if d["backup"] is None:
        return "The app couldn't find out if Time Machine uses it"
    if not d["writable"]:
        return "This Mac can only read it, because it has a Windows format (NTFS)" if "ntfs" in d["format"].lower() else "This Mac can only read it"
    if not d["id"]:
        return "It has no ID, so the app couldn't recognize it later"
    if sum(o["id"] == d["id"] for o in all_) > 1:
        return "Another drive that's connected has the same ID, as a clone does. Disconnect one of them"
    if came_from(trip, d, all_):
        return "Photos of this trip were imported from it, so it wouldn't be another copy"
    return ""


def one(drive, all_):
    """The connected drive with this ID. Raises UserError when there's none, or when two of them can't be told apart."""
    same = [d for d in all_ if drive and d["id"] == drive]
    if len(same) > 1:
        raise UserError(f"Two drives that are connected have the same ID as {same[0]['name']}, as a clone does. Disconnect one of them.")
    return same[0] if same else None


def usable(trip, drive):
    """The drive, looked for again and fit for an archive of this trip. Raises UserError otherwise."""
    all_ = found()
    d = one(drive, all_)
    if not d:
        raise UserError("That drive isn't connected")
    if why := why_not(trip, d, all_):
        raise UserError(f"{d['name']} can't be used. {why}.")
    return d


def inside(folder):
    """A folder on a drive as it was asked for, seen from the top. Never one outside it, or a hidden one."""
    parts = PurePosixPath(folder).parts
    if any(p.startswith(".") or p == "/" or "\0" in p for p in parts):
        raise UserError("That folder can't be used")
    return "/".join(parts)


def chosen(path):
    """(the drive, the folder on it) for a folder that was picked on this Mac."""
    path, all_ = Path(path).resolve(), found()
    d = next((d for d in all_ if path.is_relative_to(Path(d["path"]).resolve())), None)
    if not d:
        raise UserError("That folder isn't on an external drive")
    return d, inside(path.relative_to(Path(d["path"]).resolve()).as_posix() if path != Path(d["path"]).resolve() else "")


class Drive:
    """A connected drive, held so that nothing else is ever taken for it. While it's open, macOS doesn't eject it."""

    def __init__(self, d):
        self.about, self.name, self.path, self.format = d, d["name"], Path(d["path"]), d["format"]

    def __enter__(self):
        try:
            self.top = os.open(self.path, os.O_RDONLY | os.O_DIRECTORY)
        except OSError:
            raise Gone(f"{self.name} was disconnected. Connect it and try again.") from None
        self.key = self.key_of(os.fstat(self.top))
        return self

    def __exit__(self, *args):
        try:
            os.close(self.top)
        except OSError:
            # It went with the drive.
            pass

    @staticmethod
    def key_of(st):
        return st.st_dev, st.st_ino

    def there(self):
        """Raises Gone unless the drive is still connected. What was opened on one that was pulled out never works again, so another one can't pass for it."""
        try:
            same = self.key_of(os.fstat(self.top)) == self.key == self.key_of(os.stat(self.path))
        except OSError:
            same = False
        if not same:
            raise Gone(f"{self.name} was disconnected. What was copied is still on it. Connect it and start again to go on.")

    def shares(self, paths):
        """Whether any of these files is on this very disk, also on another volume of it. Asked again each time, because folders can become links."""
        return share_a_disk(self.about, paths, found(quick=True))

    def holds(self, st):
        return st.st_dev == self.key[0]

    def name_for(self, name):
        """A name every computer that reads this drive's format can open."""
        if self.format not in WINDOWS:
            return name
        stem, ext = os.path.splitext(re.sub(r'[*?"<>|:\\]', "-", name))
        return f"{stem}{ext}".rstrip(" .") or "-"

    def folder(self, at, make=True):
        """A folder on the drive, made if it isn't there. It has to be a real one, because a link could lead back to this Mac."""
        self.there()
        path = self.path
        for part in PurePosixPath(at).parts:
            path = path / part
            if make:
                try:
                    os.mkdir(path)
                except FileExistsError:
                    pass
                except PermissionError:
                    raise UserError(f"This Mac isn't allowed to write in {path.parent.name} on {self.name}. Choose another folder.") from None
            st = os.lstat(path)
            if not stat.S_ISDIR(st.st_mode) or not self.holds(st):
                self.there()
                raise UserError(f"{part} on {self.name} isn't a folder there, but a link or a file. Choose another folder.")
        return path

    def too_big(self, size):
        """Why a file of this size can't go on it, or an empty string."""
        most = MOST.get(self.format)
        return f"It's {size / 1e9:.1f} GB, and {self.name} has a format ({FORMATS[self.format]}) that takes files up to 4 GB" if most and size > most else ""


def hash_there(path):
    """The sum of a file as it's on the drive itself, and not as this Mac remembers it."""
    with open(os.open(path, os.O_RDONLY | os.O_NOFOLLOW), "rb") as f:
        return files.hash_on_disk(f)
