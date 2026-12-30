"""What's in a trip's folders and in which order, going by the log of what was finished.

Album can be divided into numbered folders, one for each part of the trip or each day, that start with a title picture.
What the owner put together, like "Portugal tiles", then has a folder too. Each photo is in one of them only.

Good to know:
- Every name in `Album` has to be its own (`output_names`), or the second photo passes for an edited version of the first and is left out without a word.
- The owner can divide `Album` by part or by day. It's off until they do, and stays with the finish (`details["by"]`), so a later finish that doesn't say
  keeps it. Sections get folders like `01 Sintra` that start with `00 Sintra.jpg`. Photos in no named part go in `Other photos`, last. Only `album_files`
  knows the order, and Finder, Google and the counts all follow it.
"""
import os
from bisect import bisect_left
from collections import Counter
from contextlib import suppress
from pathlib import Path

from . import arrange, choices, collect, files, looks, platforms, titles
from . import parts as splitting
from .auth import UserError
from .files import same
from .models import Media, Source, Trip, Vote

PARTS, DAYS = "parts", "days"
DIVISIONS = ("", PARTS, DAYS)


def sharing(trip):
    """Trips with the same folder as this one. New ones can't have it, but an earlier version of the app allowed names that only differ in capitals or accents."""
    return [t.name for t in Trip.objects.exclude(id=trip.id).order_by("id") if files.one_folder(trip, t)]


def on_its_own(trip):
    """Raises UserError if another trip has the same folder. Whose file is whose can't be told there, so nothing in it is moved or removed."""
    if names := sharing(trip):
        raise UserError(f"This trip and {', '.join(names)} have the same folder on this Mac, so the app doesn't move or remove anything in it. "
                        "All photos are still there. To go on, add a trip with another name and import them into that one.")


def made_from(trip):
    """The choice, rotation, picked frame and look each photo had when the folders were made, or None when that isn't known."""
    action = trip.finished_at and trip.actions.filter(kind="finish", undone_at=None).order_by("-id").first()
    return action.details.get("used") if action else None


def output_names(trip, chosen):
    """What each photo is called in the folders, without its ending. Never the same twice, or the second would pass for an edited version of the first."""
    stems, out = Counter(same(Path(m.filename).stem) for m in trip.media.filter(still=None)), {}
    for m in chosen:
        name = Path(m.filename).stem
        if stems[same(name)] > 1 or len(name) > 240:
            name = f"{name[:220]}-{m.id}"
            # Another photo can have that very name, because imports also add numbers.
            while same(name) in stems:
                name += f"-{m.id}"
        out[m.id] = name
    return out


def album_names(trip):
    """{name in Album without its ending: photo}, as it was when the folders were made."""
    action = trip.actions.filter(kind="finish", undone_at=None).order_by("-id").first()
    return {name: int(i) for i, name in action.details.get("names", {}).items()} if action else {}


# Dividing the album

def finishes(trip):
    return trip.actions.filter(kind="finish").order_by("-id")


def division(trip):
    """How the owner last divided the album. Not at all until they choose something."""
    action = finishes(trip).first()
    return action.details.get("by", "") if action else ""


def copied(m, choice):
    """Whether a photo gets a file in Album. One that came from Google Photos is already there, unless it's shared or has another frame, a look or adjustments."""
    return choice == Vote.SHARE or m.source.kind not in (Source.TAKEOUT, Source.GOOGLE) or m.frame is not None or looks.changed(m)


def sections(trip, photos, by):
    """The album in order, as [{"key", "title", "folder", "ids", "days", "first"}]. Without anything that has a name there's nothing to divide by."""
    named, own = splitting.named(trip) if by == PARTS else {}, collect.sections(trip) if by else {}
    if not by or (by == PARTS and not named and not own):
        return []
    found = {}
    for m in photos:
        day = m.taken_at and m.taken_at.date()
        if m.id in own:
            # Not in its part or day as well, because then the album would have it twice.
            key, title = own[m.id]
        elif by == PARTS:
            key, title = (f"part:{m.part_id}", named[m.part_id]) if m.part_id in named else ("", "Other photos")
        else:
            key, title = (f"day:{day}", titles.day_name(day)) if day else ("", "No date")
        s = found.setdefault(key, {"key": key, "title": title, "ids": [], "days": set(), "first": m.taken_at})
        s["ids"].append(m.id)
        s["days"] |= {day} if day else set()
        s["first"] = min(filter(None, (s["first"], m.taken_at)), default=None)
    order = [f"part:{i}" for i in named] if by == PARTS else sorted(k for k in found if k.startswith("day:"))
    out = [found[k] for k in [*order, *dict.fromkeys(key for key, _ in own.values()), ""] if k in found]
    for n, s in enumerate(out, 1):
        s["folder"] = f"{n:0{max(2, len(str(len(out))))}} {files.safe_name(s['title'])[:60].strip(' .')}"
    return out


def divisions(trip):
    """What the album would be divided into, for the owner to choose, and whether the folders still match the parts."""
    votes, by = choices.decided(trip), division(trip)
    photos = [m for m in trip.media.select_related("source", "lut").defer("fingerprint").exclude(state=Media.TRASHED)
              if not m.still_id and votes.get(m.id) in choices.KEPT and not m.error and copied(m, votes[m.id])]
    plan = {way: sections(trip, photos, way) for way in (PARTS, DAYS)}
    action = finishes(trip).filter(undone_at=None).first() if trip.finished_at else None

    def places(found):
        return {i: (s["key"], s["title"]) for s in found for i in s["ids"]}
    details = action.details if action else {}
    made, now = places(details.get("sections", [])), places(plan.get(by, []))
    return {"by": by, "made": by if action else None, "changed": sum(made.get(m.id) != now.get(m.id) for m in photos if str(m.id) in details.get("names", {})),
            **{way: [{"folder": s["folder"], "count": len(s["ids"])} for s in found] for way, found in plan.items()}}


def made_in_album(trip):
    """Every file the app ever put in Album, as {path: the section it's the title picture of, or None for a photo}."""
    out, seen, album = {}, set(), same(files.photo_dir(trip) / "Album") + "/"
    for details in (a.details for a in finishes(trip)):
        for path, key in [(c["path"], c.get("title")) for c in details["created"]] + [(new, key) for _, new, key in details.get("carried", [])]:
            # The latest finish counts, because a photo can be where a title picture was before. Also when only the capitals differ.
            if same(path).startswith(album) and same(path) not in seen:
                seen.add(same(path))
                out[path] = key
    return out


def section_folders(trip):
    """Folders the app made in Album, now or for an earlier finish."""
    return sorted({f for a in finishes(trip) for f in a.details.get("folders", [])})


def listed(folder):
    return [p for p in Path(folder).iterdir() if p.is_file()] if Path(folder).is_dir() else []


def left_in_album(trip):
    """Files from an earlier finish that are still there, because they were edited or put in another section by hand. Like made_in_album."""
    made = made_in_album(trip)
    names, places = {same(Path(p).name) for p, key in made.items() if key is None}, [files.photo_dir(trip) / "Album", *section_folders(trip)]
    moved = {str(p): None for folder in places for p in listed(folder) if same(p.name) in names and not titles.is_title(p)}
    return {**moved, **{p: key for p, key in made.items() if Path(p).exists()}}


def left_in_share(trip):
    """Files from an earlier finish that are still in Share because they were edited, as {path: what it shows}. That's "feed", "reel" or "story" and the number of the photo or video, and for one of several pieces also which one."""
    found, top = {}, same(files.photo_dir(trip) / "Share") + "/"

    def before(path, names):
        # From before files said what they show. Each had the name of its photo.
        i = names.get(same(Path(path).stem))
        return i and f"{arrange.FEED if Path(path).parent.name == 'Feed' else platforms.REEL if Path(path).parent.name == 'Reels' else arrange.STORY}:{i}"
    for details in (a.details for a in finishes(trip)):
        names = {same(name): i for i, name in details.get("names", {}).items()}
        for path, key in [(new, key) for _, new, key in details.get("carried", [])] + [(c["path"], c.get("share") or before(c["path"], names)) for c in details["created"]]:
            if same(path).startswith(top) and key:
                found.setdefault(same(path), (path, key))
    return {path: key for path, key in found.values() if Path(path).exists()}


def title_names(trip):
    """Title pictures by where they are in Album, including ones from before."""
    album = files.photo_dir(trip) / "Album"
    return {os.path.relpath(p, album) for p, key in made_in_album(trip).items() if key is not None}


def album_files(trip):
    """The photos in Album in the order of the album, and the title pictures: ([photo], [(how many photos come before it, title)]).

    Title pictures are known by where the app put them and by what's inside, so one that was edited or moved never passes for a photo.
    """
    album, action = files.photo_dir(trip) / "Album", finishes(trip).filter(undone_at=None).first()
    if not album.exists():
        return [], []
    details = action.details if action else {}
    found, made = details.get("sections", []), {same(p) for p, key in made_in_album(trip).items() if key is not None}
    if found:
        # Everything under it, so a folder that was renamed still counts as part of the album.
        paths = [Path(folder) / name for folder, dirs, names in os.walk(album) for name in names if "/." not in folder.removeprefix(str(album))]
    else:
        paths = [p for folder in [album, *section_folders(trip)] for p in listed(folder)]
    photos = [p for p in paths if not p.name.startswith(".") and files.kind_of(p.name) and same(p) not in made and not titles.is_title(p)]
    if not found:
        return sorted(photos, key=lambda p: (p.parent != album, p)), []
    by_folder, ids = {same(album / s["folder"]): n for n, s in enumerate(found)}, {same(name): int(i) for i, name in details["names"].items()}
    order = {i: (n, k) for n, s in enumerate(found) for k, i in enumerate(s["ids"])}

    def place(p):
        # Files the owner added to Album itself come before the first title.
        n, k = order.get(ids.get(same(p.stem)), (-1, len(order)))
        return by_folder.get(same(p.parent), -1 if p.parent == album else n), k, str(p)
    photos.sort(key=place)
    at, cards = [place(p)[0] for p in photos], [album / s["folder"] / s["picture"] for s in found]
    return photos, [(bisect_left(at, n), c) for n, c in enumerate(cards) if n in at and c.exists()]


def tidy(trip):
    """Remove folders for sections once nothing is in them. Anything the app doesn't know stays, whatever it's called."""
    for folder in map(Path, section_folders(trip)):
        left = list(folder.iterdir()) if folder.is_dir() else [folder]
        if all(p.name == ".DS_Store" for p in left):
            with suppress(OSError):
                for p in left:
                    p.unlink()
                folder.rmdir()
