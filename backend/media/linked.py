"""Photos that are read where they are, and when a rejected one may go to the Trash from there. Often it's the only original there is, so when anything can't
be told, it stays. Nothing here moves a file: `trash.py` does, and asks this first."""
import os
import stat
from functools import lru_cache
from pathlib import Path

from django.conf import settings

from . import helper, system
from .auth import UserError
from .files import same
from .models import Source

ELSEWHERE = "isn't on this Mac's own disk"


def folders_of_others(trip):
    """[(name, folder)] that other trips read their photos from."""
    return list(Source.objects.filter(managed=False).exclude(trip=trip).values_list("trip__name", "location"))


def refusal(path, trip, users, mine, others):
    """Why this file stays where it is, or an empty string. `mine` are the photos it may belong to: itself, and its Live Photo's other half. `others` is
    `folders_of_others`."""
    p = Path(path)
    try:
        if not stat.S_ISREG(p.lstat().st_mode) or p.resolve(strict=True) != p:
            return "is a link, or in a folder that is one"
    except OSError:
        return "isn't there anymore"
    if any(within(p, top) for top in (settings.PHOTO_TRIPS, settings.VIDEO_TRIPS, settings.DATA_DIR)):
        return "is in a folder of the app"
    if not system.on_own_disk(p):
        return ELSEWHERE
    if in_package(p.parent):
        return "is inside a library of another app"
    if used := {i: t for i, t in users.others(p).items() if i not in mine}:
        names = users.elsewhere(p, trip)
        return f"is also used in {names}" if names else f"is used by {len(used)} other photos of this trip" if len(used) > 1 else "is used by another photo of this trip"
    return next((f"is in a folder that {name} is linked to" for name, folder in others if within(p, folder)), "")


def within(path, folder):
    """Whether a file is in a folder, also when that's written another way or is a link."""
    return any(one_folder(up, folder) for up in Path(path).parents)


def one_folder(a, b):
    """Whether two folders are one, however each is written. To the disk "photos" and "Photos" are."""
    try:
        return same(a) == same(b) or os.path.samefile(a, b)
    except OSError:
        return False


@lru_cache(4096)
def in_package(folder):
    """Whether a folder is, or is in, something that looks like one file in Finder, such as a Photos library. If the Mac can't tell, it is."""
    try:
        return bool(helper.run("packages", lines=[str(folder)])[-1]["inside"])
    except (UserError, LookupError):
        return True


def synced(folder):
    """The service that also has what's in this folder, going by where it is, or an empty string. What goes to the Trash here goes from there too."""
    home, up = Path.home(), [Path(folder), *Path(folder).parents]
    cloud, storage = home / "Library/Mobile Documents", home / "Library/CloudStorage"

    def part(top):
        """The name of the folder in `top` that this is, or is in."""
        return next((p.name for p in up if one_folder(p.parent, top) and p != p.parent), "")
    if any(one_folder(p, cloud) for p in up) or any(same(part(home)) == same(name) and (cloud / "com~apple~CloudDocs" / name).exists() for name in ("Desktop", "Documents")):
        return "iCloud Drive"
    if name := part(storage):
        return name.split("-")[0]
    top = same(part(home))
    return next((name for name in ("Dropbox", "Google Drive", "OneDrive", "Box") if top == same(name) or top.startswith((f"{same(name)} ", f"{same(name)}-"))), "")
