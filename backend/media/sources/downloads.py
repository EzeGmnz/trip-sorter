"""What the owner downloaded from Google Photos in their browser. No app can read a library there, but its website hands over what's selected as a zip.

This only finds those zips, in the folder where AirDrop saves too, or else in Downloads. They're imported like one from Takeout, and only ever read.

Good to know:
- macOS writes down where a download came from, in `com.apple.metadata:kMDItemWhereFroms`. Not every browser does, so the name counts as well.
- Safari opens a zip by itself and leaves a folder with the zip's name.
- A browser gives a file its name once all of it is there. One that still can't be opened is left out until it can.
- The same name comes again once the earlier zip was thrown away, so when it arrived says whether it was added.
"""
import plistlib
import re
import zipfile
from datetime import datetime
from pathlib import Path, PurePosixPath
from urllib.parse import urlsplit

from .. import files, importer
from ..auth import UserError
from ..google import load
from ..models import Job, Media, Source
from .airdrop import note

NAMED = re.compile(r"Photos-\d[\d-]*(?: ?\(\d+\))?", re.I)
HOSTS = ("photos.google.com", "photos.fife.usercontent.google.com", "googleusercontent.com")
SHOWN = 6


def folder():
    return Path((load("airdrop.json") or {}).get("folder") or Path.home() / "Downloads")


def from_google(path):
    """Whether it's from Google Photos, by where macOS says it came from or else by its name."""
    try:
        came = plistlib.loads(note(path, "com.apple.metadata:kMDItemWhereFroms"))
        hosts = [urlsplit(str(address)).hostname or "" for address in came]
    except Exception:
        hosts = []
    # Without a place, or with one that says nothing, the name is all there is.
    return any(h == g or h.endswith(f".{g}") for h in hosts for g in HOSTS) or bool(NAMED.fullmatch(path.stem if path.is_file() else path.name))


def inside(path):
    """How many photos and videos it has and their size, or nothing while it isn't whole."""
    if path.is_dir():
        found = [(p.name, p.stat().st_size) for p in importer.visible_files(path)]
    else:
        try:
            with zipfile.ZipFile(path) as z:
                found = [(PurePosixPath(i.filename).name, i.file_size) for i in z.infolist() if not i.is_dir()]
        except (zipfile.BadZipFile, OSError):
            return None
    sizes = [size for name, size in found if files.kind_of(name)]
    return (len(sizes), sum(sizes)) if sizes else None


def new(trip):
    """Downloads this trip doesn't have yet, the latest first."""
    at = folder()
    try:
        there = [(p.stat().st_mtime, p) for p in at.iterdir() if not p.name.startswith(".") and (p.is_dir() or p.suffix.lower() == ".zip") and from_google(p)]
    except PermissionError:
        raise UserError("macOS doesn't let Trip Sorter look in that folder. Allow it in System Settings, under Privacy & Security, Files & Folders.")
    except OSError:
        raise UserError("That folder isn't available")
    sources = dict(trip.sources.filter(kind=Source.TAKEOUT).values_list("id", "location"))
    # One that failed or was stopped is offered again: what arrived by then is passed over.
    added = {}
    for job in trip.jobs.filter(kind="import").exclude(state__in=(Job.FAILED, Job.STOPPED)).order_by("created_at"):
        if job.params.get("source") in sources:
            added[sources[job.params["source"]]] = job.created_at
    out = []
    for when, p in sorted(there, reverse=True):
        if str(p) in added and added[str(p)].timestamp() >= when:
            continue
        if has := inside(p):
            out.append({"path": str(p), "name": p.name, "count": has[0], "size": has[1], "at": datetime.fromtimestamp(when).isoformat()})
        if len(out) == SHOWN:
            break
    return out


def look(trip):
    """What was downloaded, and the days the trip has so far, to begin the search with."""
    days = [t.date().isoformat() for t in trip.media.exclude(state=Media.TRASHED).exclude(taken_at=None).values_list("taken_at", flat=True)]
    return {"folder": folder().name, "days": [min(days), max(days)] if days else [], "found": new(trip)}
