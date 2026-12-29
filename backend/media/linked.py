"""Photos that are read where they are, and when a rejected one may go to the Trash from there. Often it's the only original there is, so when anything can't
be told, it stays. Nothing here moves a file: `space.py` does, and asks this first."""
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
    if any(p.is_relative_to(top.resolve()) for top in (settings.PHOTO_TRIPS, settings.VIDEO_TRIPS, settings.DATA_DIR)):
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
    top = same(folder)
    for up in Path(path).parents:
        try:
            if same(up) == top or os.path.samefile(up, folder):
                return True
        except OSError:
            continue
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
    home, p = Path.home(), Path(folder)
    cloud = home / "Library/Mobile Documents"
    if p.is_relative_to(cloud) or any(p.is_relative_to(home / name) and (cloud / "com~apple~CloudDocs" / name).exists() for name in ("Desktop", "Documents")):
        return "iCloud Drive"
    storage = home / "Library/CloudStorage"
    if p.is_relative_to(storage) and p != storage:
        return p.relative_to(storage).parts[0].split("-")[0]
    top = p.relative_to(home).parts[0] if p.is_relative_to(home) and p != home else ""
    return next((name for name in ("Dropbox", "Google Drive", "OneDrive", "Box") if top == name or top.startswith((f"{name} ", f"{name}-"))), "")
