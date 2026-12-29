"""Turns votes into folders: Album, Share/Feed, Share/Stories and Rejects.

Album can be divided into numbered folders, one for each part of the trip or each day, that start with a title picture.
What the owner put together, like "Portugal tiles", then has a folder too. Each photo is in one of them only.
"""
import csv
import hashlib
import json
import logging
import os
import secrets
from bisect import bisect_left
from collections import Counter
from contextlib import suppress
from datetime import datetime
from functools import cache
from pathlib import Path

from PIL import Image

from . import analysis, away, choices, clips, collect, export, files, formats, helper, looks, platforms, titles, video
from . import parts as splitting
from .ahead import Ahead
from .auth import UserError
from .files import same
from .inuse import InUse
from .models import Action, Media, Source, Trip, Vote

logger = logging.getLogger(__name__)
FEED, STORY = platforms.LIMITS[platforms.FEED].photo, platforms.LIMITS[platforms.STORY].photo
CROPS = ("feed_file", "story_file")
PARTS, DAYS = "parts", "days"
DIVISIONS = ("", PARTS, DAYS)
# How the hidden folder starts where files are made. They only get their place and their name once they're in the log.
MAKING = ".making"
# Part of what every file is made from. It goes up when the app starts making the same file differently.
RECIPE = 1


def sharing(trip):
    """Trips with the same folder as this one. New ones can't have it, but an earlier version of the app allowed names that only differ in capitals or accents."""
    return [t.name for t in Trip.objects.exclude(id=trip.id).order_by("id") if files.one_folder(trip, t)]


def on_its_own(trip):
    """Raises UserError if another trip has the same folder. Whose file is whose can't be told there, so nothing in it is moved or removed."""
    if names := sharing(trip):
        raise UserError(f"This trip and {', '.join(names)} have the same folder on this Mac, so the app doesn't move or remove anything in it. "
                        "All photos are still there. To go on, add a trip with another name and import them into that one.")


def outcome(m, choice):
    """What the folders hold for a photo with this choice: share, album, reject or nothing."""
    if choice == Vote.REJECT:
        return choice if m.managed else ""
    return choice if choice in (Vote.SHARE, Vote.ALBUM) and not m.error else ""


def made_from(trip):
    """The choice, rotation, picked frame and look each photo had when the folders were made, or None when that isn't known."""
    action = trip.finished_at and trip.actions.filter(kind="finish", undone_at=None).order_by("-id").first()
    return action.details.get("used") if action else None


def capture_exif(m, place):
    exif = Image.Exif()
    exif[272] = m.camera
    detail = exif.get_ifd(34665)
    if m.taken_at:
        stamp = m.taken_at.strftime("%Y:%m:%d %H:%M:%S")
        exif[306] = stamp
        detail[36867] = detail[36868] = stamp
    if m.iso:
        detail[34855] = m.iso
    if place and m.latitude is not None and m.longitude is not None:
        def dms(v):
            v = abs(v)
            return (float(int(v)), float(int(v * 60 % 60)), round(v * 3600 % 60, 3))
        gps = exif.get_ifd(34853)
        gps[1], gps[2] = "N" if m.latitude >= 0 else "S", dms(m.latitude)
        gps[3], gps[4] = "E" if m.longitude >= 0 else "W", dms(m.longitude)
    return exif


def save_jpeg(im, m, out, place, quality=93, target=None):
    """With a target it's as good as that takes."""
    out.parent.mkdir(parents=True, exist_ok=True)
    details = {"icc_profile": files.srgb_profile(), "exif": capture_exif(m, place)}
    if target:
        export.save(im, out, target, **details)
    else:
        im.save(out, "JPEG", quality=quality, subsampling=0, **details)
    if m.taken_at and m.taken_at.year > 1970:
        os.utime(out, (m.taken_at.timestamp(),) * 2)


def facts_of(m):
    """What a video is like, looked up once."""
    if m.facts is None:
        m.facts = video.about(m.path)
        Media.objects.filter(id=m.id).update(facts=m.facts)
    return m.facts


def clip_crop(m, target):
    """The automatic crop of a video, and whether a face doesn't fit."""
    return crop_box(*facts_of(m)["size"], platforms.LIMITS[target].shape, subject(m))


def clip_job(m, target, crop=None, piece=None, hdr=True):
    return clips.job(facts_of(m), target, crop or clip_crop(m, target)[0], piece, m.slow, hdr, looks.for_video(m))


def share_clip(m, crop, target, out, piece=None, hdr=True):
    """Make a video for Instagram: cropped, at a steady rate and within every limit, without the place or the date.

    `crop` is (left, top, right, bottom) in pixels of the upright picture, or None for the automatic one. `piece` is a part of a long one, from `clips.pieces`.
    """
    out.parent.mkdir(parents=True, exist_ok=True)
    part = out.with_name(f".{out.stem}.part.mov")
    try:
        video.share(m.path, part, clip_job(m, target, crop, piece, hdr))
        os.rename(part, out)
    finally:
        part.unlink(missing_ok=True)


def clip_files(m, name, hdr):
    """The videos made of one that's shared, as (target, file name, piece, what it's made from)."""
    out = []
    for target in (platforms.REEL, platforms.STORY):
        found = clips.pieces(facts_of(m), target, m.slow)
        for n, piece in enumerate(found, 1):
            made_from = {k: v for k, v in clip_job(m, target, None, piece, hdr).items() if k != "look"}
            out.append((target, f"{name}{f'-{n}' if len(found) > 1 else ''}.mov", piece, recipe(m, "clip", clips.VERSION, made_from)))
    return out


def shared_from(m, hdr):
    """Names what the files in Share are made from, to tell whether they still match."""
    if m.kind == Media.VIDEO:
        return [of for *_, of in clip_files(m, "", hdr)]
    return [crop_recipe(m, what) for what in CROPS]


def crop_recipe(m, what):
    return recipe(m, what, subject(m), export.VERSION, crop_size(what))


def album_video(m, out):
    """A video with a look, or one that Google Photos can't take as it is, as one that it can."""
    out.parent.mkdir(parents=True, exist_ok=True)
    part = out.with_name(f".{out.stem}.part{out.suffix}")
    part.unlink(missing_ok=True)
    look = looks.for_video(m)
    try:
        video.convert(m.path, part, private=False, created=m.taken_at, look=look, place=(m.latitude, m.longitude) if look and m.latitude is not None else None)
        os.utime(part, (m.taken_at.timestamp(),) * 2)
        os.rename(part, out)
    finally:
        part.unlink(missing_ok=True)


def upright(m):
    with analysis.open_full(m) as im:
        return files.rotated(files.to_srgb(im), m.orientation)


def workshop(trip):
    """A new hidden folder in the trip to make files in. Its name can't be guessed, and it's in the log before the folder is there, so only the app's own is ever cleared."""
    return files.photo_dir(trip) / f"{MAKING}-{secrets.token_hex(8)}"


def clear(trip):
    """Remove what was made for a finish and didn't get a name, also by one that was interrupted. Returns where files went that someone had edited.

    One that was set aside was in the folders before, so an editor can still have it open and save it. Each is compared with the log just before it goes.
    """
    back = []
    for name in set(finishes(trip).values_list("details__making", flat=True)) - {None, ""}:
        folder, known = files.photo_dir(trip) / name, {}
        if not folder.is_dir():
            continue
        # The first finish with this folder is the one the files were set aside from.
        for created in finishes(trip).filter(details__making=name).order_by("id").values_list("details__created", flat=True):
            for c in created:
                known.setdefault(c.get("of"), c)
        for p in list(folder.iterdir()):
            try:
                c = known.get(p.name)
                if c and files.hash_file(p) != c["sha256"]:
                    back.append(str(put_back(p, c["path"])))
                else:
                    p.unlink()
            except OSError:
                logger.exception("Something in %s can't be cleared now. The next finish or undo tries again.", name)
        with suppress(OSError):
            folder.rmdir()
    return back


def put_back(hidden, path):
    """Give a file that was edited while it was set aside its name again, or the nearest one that's free. Returns where it is."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    return files.give_free_name(hidden, path.parent, path.name, InUse().taken)


def recipe(m, what, *more):
    """Names everything a file is made from. As long as that stays the same, the file is right and isn't made again."""
    details = [RECIPE, what, m.sha256, m.orientation, m.frame, m.frame is not None and m.clip.sha256, looks.key(m), str(m.taken_at), m.camera, m.iso, m.latitude, m.longitude, *more]
    return hashlib.sha256(json.dumps(details).encode()).hexdigest()


def crop_box(width, height, target, boxes):
    """Largest crop of the target shape, centered on the subject. Says if a face doesn't fit."""
    ratio = target[0] / target[1]
    w, h = (width, width / ratio) if width / height < ratio else (height * ratio, height)
    if boxes:
        x0, y0 = min(b[0] for b in boxes) * width, min(b[1] for b in boxes) * height
        x1, y1 = max(b[0] + b[2] for b in boxes) * width, max(b[1] + b[3] for b in boxes) * height
        # Faces sit better a little above the middle.
        cx, cy = (x0 + x1) / 2, (y0 + y1) / 2 + h * .08
    else:
        x0, y0, x1, y1, cx, cy = 0, 0, 0, 0, width / 2, height / 2
    left, top = min(max(cx - w / 2, 0), width - w), min(max(cy - h / 2, 0), height - h)
    cut = bool(boxes) and (x0 < left - 1 or y0 < top - 1 or x1 > left + w + 1 or y1 > top + h + 1)
    return (round(left), round(top), round(left + w), round(top + h)), cut


def crop_size(what):
    return FEED if what == "feed_file" else STORY


def subject(m):
    return m.faces or ([m.focus] if m.focus else [])


def draw(m, folder, wanted):
    """Make the pictures of one photo that are wanted, under hidden names. Each of them, and the photo's "size", is a path or what went wrong.

    Several of these run at the same time, so it doesn't ask the database or write anywhere else.
    """
    try:
        image = looks.on_photo(upright(m), m)
    except Exception as e:
        return dict.fromkeys((*wanted, "size"), e)
    out = {"size": image.size}
    for what in wanted:
        path = folder / f"{m.id}-{what}.jpg"
        try:
            if what == "album":
                save_jpeg(image, m, path, place=True)
            else:
                box = crop_box(*image.size, crop_size(what), subject(m))[0]
                size = platforms.fit(crop_size(what), box[2] - box[0], box[3] - box[1])
                save_jpeg(export.resized(image, box, size), m, path, place=False, target=platforms.FEED if what == "feed_file" else platforms.STORY)
            out[what] = path
        except Exception as e:
            out[what] = e
    return out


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
    """Whether a photo gets a file in Album. One that came from Google Photos is already there, unless it's shared or has another frame or a look."""
    return choice == Vote.SHARE or m.source.kind not in (Source.TAKEOUT, Source.GOOGLE) or m.frame is not None or looks.used(m) is not None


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
    for details in finishes(trip).values_list("details", flat=True):
        for path, key in [(c["path"], c.get("title")) for c in details["created"]] + [(new, key) for _, new, key in details.get("carried", [])]:
            # The latest finish counts, because a photo can be where a title picture was before. Also when only the capitals differ.
            if same(path).startswith(album) and same(path) not in seen:
                seen.add(same(path))
                out[path] = key
    return out


def section_folders(trip):
    """Folders the app made in Album, now or for an earlier finish."""
    return sorted({f for d in finishes(trip).values_list("details", flat=True) for f in d.get("folders", [])})


def listed(folder):
    return [p for p in Path(folder).iterdir() if p.is_file()] if Path(folder).is_dir() else []


def left_in_album(trip):
    """Files from an earlier finish that are still there, because they were edited or put in another section by hand. Like made_in_album."""
    made = made_in_album(trip)
    names, places = {same(Path(p).name) for p, key in made.items() if key is None}, [files.photo_dir(trip) / "Album", *section_folders(trip)]
    moved = {str(p): None for folder in places for p in listed(folder) if same(p.name) in names and not titles.is_title(p)}
    return {**moved, **{p: key for p, key in made.items() if Path(p).exists()}}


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
            for p in left:
                p.unlink()
            folder.rmdir()


def keeps_hdr(trip):
    """Whether HDR videos stay HDR for Instagram, as the owner last chose. They do until then."""
    action = finishes(trip).first()
    return action.details.get("hdr", True) if action else True


def shared(trip):
    votes = choices.decided(trip)
    return [m for m in trip.media.select_related("lut", "clip").defer("fingerprint").exclude(state=Media.TRASHED) if votes.get(m.id) == Vote.SHARE and not m.still_id and not m.error]


def for_instagram(trip, hdr=None):
    """What finishing makes for Instagram, for the owner to read first: sizes, colors, and what's wrong with the length of a clip."""
    hdr, found = keeps_hdr(trip) if hdr is None else hdr, shared(trip)
    action = finishes(trip).filter(undone_at=None).first() if trip.finished_at else None
    before, rows, changed = action.details.get("shared") if action else None, [], 0
    for m in found:
        try:
            if m.kind == Media.VIDEO:
                facts = facts_of(m)
                job = clip_job(m, platforms.REEL, hdr=hdr)
                rows.append({"id": m.id, "file": m.filename, "seconds": round(clips.length(facts, m.slow), 1), "size": job["size"], "hdr": job["hdr"], "can_hdr": clips.stays_hdr(facts, True, looks.for_video(m)),
                             "fast": facts["rate"] >= clips.FAST, "slow": clips.pace(facts, m.slow)[1] > 1, "says": clips.warnings(facts, m.slow)})
            changed += bool(action) and (before or {}).get(str(m.id)) != shared_from(m, hdr)
        except (UserError, OSError):
            # It can't be read now. Finishing says so.
            continue
    return {"hdr": hdr, "photos": sum(m.kind == Media.PHOTO for m in found), "feed": FEED, "story": STORY, "clips": rows, "changed": changed}


def ready_to_move(trip):
    """Before files move: the folder is this trip's alone, and what an interruption left on its way to the Trash is settled."""
    from . import space
    on_its_own(trip)
    return space.recover(trip)


def finish(trip, progress, by=None, hdr=None):
    ready_to_move(trip)
    by, hdr = division(trip) if by is None else by, keeps_hdr(trip) if hdr is None else hdr
    votes = choices.decided(trip)

    def load():
        live = list(trip.media.select_related("source", "lut", "clip").exclude(state=Media.TRASHED))
        return live, [m for m in live if not m.still_id and votes.get(m.id) in (Vote.SHARE, Vote.ALBUM) and not m.error]

    live, chosen = load()
    if not chosen:
        raise UserError("Nothing is marked for the album yet")
    away.before_finish(trip, live, votes)
    # One that an interrupted finish was moving to Rejects is still there, and comes back below.
    last = finishes(trip).filter(undone_at=None).first()
    entries = last.details["moves"] if last else []
    # And one that an interrupted undo was moving is already back.
    moving = {**{old: new for e in entries for old, new in e["files"]}, **{new: e.get("back", {}).get(new, old) for e in entries for old, new in e["files"]}}
    missing = [x.filename for m in chosen for x in ([m] if m.frame is None else [m, m.clip]) if not Path(x.path).exists() and not Path(moving.get(x.path, x.path)).exists()]
    if missing:
        raise UserError(f"{len(missing)} originals aren't available, starting with {missing[0]}. Reconnect the drive and try again.")
    # A look that can't be opened stops it here, while the folders are still as they were.
    for lut, strength in {looks.used(m) for m in chosen} - {None}:
        looks.open_look(lut, strength)
    # Start clean, so changed votes bring photos back from Rejects. Files that would come out the same are set aside and put back.
    aside, work = {}, workshop(trip)
    undo_last(trip, aside, work)
    live, chosen = load()
    names, base = output_names(trip, chosen), files.photo_dir(trip)
    album, feed, stories, review = base / "Album", base / "Share" / "Feed", base / "Share" / "Stories", base / "Review"
    reels = base / "Share" / "Reels"
    plan = sections(trip, [m for m in chosen if copied(m, votes[m.id])], by)
    for s in plan:
        n, title = s["folder"].split(" ", 1)
        zeros, taken = "0" * len(n), {same(names[i]) for i in s["ids"]}
        while same(f"{zeros} {title}") in taken:
            zeros += "0"
        s["picture"] = f"{zeros} {title}.jpg"
    section_of, titled = {i: s for s in plan for i in s["ids"]}, set()
    left = left_in_album(trip)
    action = Action.objects.create(trip=trip, kind="finish", details={
        "by": by, "hdr": hdr, "shared": {}, "making": work.name, "sections": [{k: s[k] for k in ("key", "title", "folder", "picture", "ids")} for s in plan],
        "folders": [str(album / s["folder"]) for s in plan if not (album / s["folder"]).exists()], "carried": [],
        "moves": [], "created": [], "names": {str(m.id): names[m.id] for m in chosen}, "used": {str(m.id): [outcome(m, votes.get(m.id)), m.orientation, m.frame, looks.key(m)] for m in live}})
    work.mkdir(parents=True, exist_ok=True)
    parts, given = dict(trip.parts.values_list("id", "name")), set()
    moves, created, rows, in_google, problems = action.details["moves"], action.details["created"], [], [], []

    def carry(path, title):
        """Bring the edited version of a file along when the album is divided in another way, instead of making another one next to it."""
        old = next((p for p, key in left.items() if key == title and (title is not None or same(Path(p).name) == same(path.name))), None)
        if old and not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            action.details["carried"].append([old, str(path), title])
            action.save()
            try:
                files.give_name(old, path)
                del left[old]
            except FileExistsError:
                action.details["carried"].pop()

    def make(path, write, title=None, **known):
        """Write a file unless an edited version from an earlier finish is already there. `known` is what the log keeps about it, like what it's made from."""
        if same(path) in given:
            # The second would pass for an edited version of the first, and be left out without a word.
            raise UserError(f"Another file already got the name {path.name}, so this one wasn't made")
        given.add(same(path))
        if left and path.is_relative_to(album):
            carry(path, title)
        if not path.exists():
            temp, old = work / f"file{path.suffix}", aside.pop(known.get("of"), None)
            taken = UserError(f"Another app saved {path.name} there while the folders were being made. That file was kept. Finish again to use it.")
            if old and files.hash_file(old["path"]) != old["sha256"]:
                # An editor that had it open saved it meanwhile, so it's the owner's now.
                if put_back(old["path"], path) != path:
                    raise taken
                return str(path)
            if old:
                # It keeps its hidden name until then, so an edit in between is still noticed.
                temp = Path(old["path"])
            else:
                temp.unlink(missing_ok=True)
                write(temp)
            path.parent.mkdir(parents=True, exist_ok=True)
            # In the log before it gets its name, so a file that can be seen is never unknown, or half written. Saved each time, because one that's
            # forgotten in an interruption would look edited, and never be removed or updated.
            created.append({"path": str(path), "sha256": old["sha256"] if old else files.hash_file(temp), **({} if title is None else {"title": title}), **known})
            action.save()
            try:
                files.give_name(temp, path)
            except FileExistsError:
                created.pop()
                action.save()
                raise taken from None
        return str(path)

    def put(m, name, write, of):
        """Put a photo in the album, in its section if there are any. The first one brings the title picture."""
        s = section_of.get(m.id)
        out = make((album / s["folder"] if s else album) / name, write, of=recipe(m, of))
        if not s:
            return out
        if s["key"] not in titled:
            titled.add(s["key"])
            try:
                make(album / s["folder"] / s["picture"], lambda p: save_jpeg(
                    titles.picture(s["title"], str(m.taken_at.year) if s["key"].startswith("day:") else titles.days_in_short(s["days"])), titles.details(s["first"]), p, place=False), s["key"])
            except Exception as e:
                problems.append({"file": f"Title picture for {s['title']}", "problem": str(e) or type(e).__name__})
        return out

    @cache
    def way(m):
        """The ending an exact copy would have, its look, and whether it can be one."""
        ext, look = formats.travels(m.path, m.kind), looks.used(m)
        return ext, look, bool(ext) and not look and (m.kind == Media.VIDEO or (m.orientation_source != "manual" and m.frame is None))

    def pictures():
        """What to draw a little ahead. It only guesses: an edited file is found later, and a problem shows when its turn comes."""
        for m in chosen:
            try:
                wanted = [] if m.kind == Media.VIDEO else [
                    *(["album"] if copied(m, votes[m.id]) and not way(m)[2] and recipe(m, "album") not in aside else []),
                    *([what for what in CROPS if crop_recipe(m, what) not in aside] if votes[m.id] == Vote.SHARE else [])]
            except Exception:
                continue
            if wanted:
                yield m.id, m.width * m.height, (m, work, wanted)

    # A Live Photo's clip goes wherever its photo goes.
    rejected = [m for m in live if votes.get(m.still_id or m.id) == Vote.REJECT and m.managed and m.state != Media.AWAY]
    total = len(chosen) + len(rejected)
    ahead = Ahead(draw, pictures())
    try:
        for n, m in enumerate(chosen):
            progress(n, total, m.filename)
            begun = ahead.take(m.id)
            share, name = votes[m.id] == Vote.SHARE, names[m.id]
            row = {"id": m.id, "file": m.filename, "kind": m.kind, "original": m.path, "orientation": m.orientation, "part": parts.get(m.part_id, ""),
                   "share": share, "look": looks.in_words(m), "album_file": "", "feed_file": "", "reel_file": "", "story_file": "", "note": ""}
            try:
                ext, look, as_is = way(m)

                def drawn(what):
                    found = begun.result() if begun else {}
                    if what not in found:
                        found = draw(m, work, [what] if what != "size" else [])
                    if isinstance(found[what], Exception):
                        raise found[what]
                    return found[what]

                def ready(what):
                    """Gives a picture that was drawn the name it's asked for."""
                    return lambda p: os.rename(drawn(what), p)
                if not copied(m, votes[m.id]):
                    in_google.append(m.filename)
                    row["note"] = "Already in Google Photos"
                elif as_is:
                    row["album_file"] = put(m, name + ext, lambda p: files.clone(m.path, p), "copy")
                elif m.kind == Media.VIDEO:
                    # In a MOV the place it was taken stays readable.
                    row["album_file"] = put(m, name + (".mov" if look else ".mp4"), lambda p: album_video(m, p), "album")
                else:
                    row["album_file"] = put(m, f"{name}.jpg", ready("album"), "album")
                if share and m.kind == Media.VIDEO:
                    reel = None
                    for target, called, piece, of in clip_files(m, name, hdr):
                        job, folder = clip_job(m, target, None, piece, hdr), reels if target == platforms.REEL else stories
                        # Most clips are short enough to be the same file for both. Only one that was made just now: an edited one isn't in the log.
                        again = reel and reel[0] == job and next((c["path"] for c in created if c["path"] == reel[1]), None)
                        path = make(folder / called, lambda p: files.clone(again, p) if again else share_clip(m, None, target, p, piece, hdr), of=of)
                        reel = reel or (job, path)
                        key = "reel_file" if target == platforms.REEL else "story_file"
                        row[key] = row[key] or path
                    row["note"] = "check crop" if clip_crop(m, platforms.REEL)[1] else ""
                elif share:
                    notes = []
                    for key, folder in (("feed_file", feed), ("story_file", stories)):
                        of = crop_recipe(m, key)
                        cut = aside[of]["cut"] if of in aside else crop_box(*drawn("size"), crop_size(key), subject(m))[1]
                        if cut:
                            notes.append(f"check {'feed' if key == 'feed_file' else 'story'} crop")
                        row[key] = make(folder / f"{name}.jpg", ready(key), of=of, cut=cut)
                    row["note"] = ", ".join(notes)
            except Exception as e:
                problems.append({"file": m.filename, "problem": str(e) or type(e).__name__})
                continue
            rows.append(row)
            if share:
                action.details["shared"][str(m.id)] = shared_from(m, hdr)
        users = InUse()
        for n, m in enumerate(rejected):
            progress(len(chosen) + n, total, m.filename)
            folder = files.rejects_dir(trip, m.kind)
            folder.mkdir(parents=True, exist_ok=True)
            entry = {"media": m.id, "files": []}
            moves.append(entry)
            for p in [m.path, *m.companions]:
                # The photo's own sum is known. Those of the files next to it are noted here, so nothing else can go to the Trash in their place.
                if not Path(p).exists():
                    continue
                # A file that another photo uses too stays, whichever trip that's in and however it gets there.
                if users.others(p, m.id):
                    if names := users.elsewhere(p, trip, m.id):
                        problems.append({"file": Path(p).name, "problem": f"{names} uses this file where it is, so it wasn't moved to Rejects"})
                else:
                    # Written down before it happens, so an interruption at any point can be undone.
                    look, sha, before = look_of(p), files.hash_file(p) if p != m.path else None, list(entry["files"])

                    def note(target, p=p, look=look, sha=sha, before=before, entry=entry):
                        entry["files"] = [*before, [p, str(target)]]
                        entry.setdefault("looks", {})[str(target)] = look
                        if sha:
                            entry.setdefault("sums", {})[str(target)] = sha
                        action.save()
                    files.give_free_name(p, folder, Path(p).name, users.taken, note)
            moved = dict(entry["files"])
            m.path, m.companions, m.state = moved.get(m.path, m.path), [moved.get(c, c) for c in m.companions], Media.REJECTED
            m.save(update_fields=["path", "companions", "state"])
        try:
            write_lists(trip, review, rows, in_google, make)
        except UserError as e:
            problems.append({"file": "Lists in Review", "problem": str(e)})
    finally:
        ahead.close()
        action.save()
        # Whatever's still aside isn't part of the folders any more.
        for p in clear(trip):
            problems.append({"file": Path(p).name, "problem": f"An app saved a new version while the folders were being made. It was kept as {os.path.relpath(p, base)}"})
        looks.every_color.cache_clear()
    tidy(trip)
    trip.finished_at, trip.album_verified_at = datetime.now(), None
    trip.save(update_fields=["finished_at", "album_verified_at"])
    choices.touch(trip.id)
    progress(total, total, "")
    return {"album": sum(bool(r["album_file"]) for r in rows), "share": sum(r["share"] for r in rows), "rejected": sum(not m.still_id for m in rejected),
            "check_crop": sum("crop" in r["note"] and "check" in r["note"] for r in rows), "in_google": in_google,
            "problems": problems, "folder": str(base), "edit_list": str(review / "To edit.json")}


def write_lists(trip, review, rows, in_google, make):
    for f in ("To edit.json", "Picks.csv"):
        # Undoing already removed the app's own. One that's left was edited, so it stays under a new name.
        if (review / f).exists():
            files.give_name(review / f, files.free_path(review, f))
    make(review / "To edit.json", lambda p: p.write_text(json.dumps({"trip": trip.name, "photos": [r for r in rows if r["share"]],
                                                                     "already_in_google_photos": in_google}, indent=2, ensure_ascii=False)))

    def picks(p):
        with open(p, "w", newline="") as f:
            out = csv.DictWriter(f, rows[0].keys()) if rows else None
            if out:
                out.writeheader()
                out.writerows(rows)
    make(review / "Picks.csv", picks)


def look_of(path):
    """What stays the same when a file moves, and changes when it's written to or replaced."""
    st = os.lstat(path)
    return [st.st_size, st.st_mtime_ns, st.st_ino]


def whereabouts(m, entry, old, new, users):
    """Where a file is that was moved to Rejects, whenever that or moving it back was interrupted. Nothing if it's gone, or if what's there is something else."""
    back = entry.get("back", {}).get(new)
    main, known = m.path in (old, new, back), entry.get("sums", {}).get(new)

    def ours(p):
        if not Path(p).is_file():
            return False
        if entry.get("looks", {}).get(new) == look_of(p):
            return True
        # From before that was noted, or something happened to it.
        wanted = m.sha256 if main else known
        return not wanted or files.hash_file(p) == wanted
    # Another photo of this trip can have the name by now. A trip that reads the file where it is doesn't make it any less this photo's.
    return next((p for p in (new, back, old) if p and (p == new or m.trip_id not in users.others(p, m.id).values()) and ours(p)), None)


def settle(trip):
    """After the app closed while files were moving, so before anything else happens: every photo says where its files really are."""
    action = finishes(trip).filter(undone_at=None).first()
    users = InUse() if action else None
    for entry in action.details["moves"] if action else []:
        m = trip.media.filter(id=entry["media"]).exclude(state__in=[Media.TRASHED, Media.AWAY]).first()
        if not m or all(Path(p).exists() for p in [m.path, *m.companions]):
            continue
        now = {}
        for old, new in entry["files"]:
            if at := whereabouts(m, entry, old, new, users):
                now |= {old: at, new: at}
        m.path, m.companions = now.get(m.path, m.path), [now.get(c, c) for c in m.companions]
        m.state = Media.REJECTED if Path(m.path).parent.name == "Rejects" else Media.ACTIVE
        m.save(update_fields=["path", "companions", "state"])
        choices.touch(trip.id, [m.id])


def hide(p, sha, hidden):
    """Move a file out of sight if it's still what the app made. Only what's hidden may be removed, because an editor can save at any moment where people can see it."""
    before = look_of(p)
    if files.hash_file(p) != sha:
        return False
    hidden.parent.mkdir(exist_ok=True)
    os.rename(p, hidden)
    if before != look_of(hidden):
        # Edited in the moment between the two. It goes straight back, next to one that was saved there since.
        files.give_free_name(hidden, p.parent, p.name)
        return False
    return True


def set_aside(c, aside, work):
    """Hide an unedited file and list it by what it's made from. False if it has to be looked at like any other."""
    if not c.get("of") or c["of"] in aside or not hide(Path(c["path"]), c["sha256"], work / c["of"]):
        return False
    aside[c["of"]] = {**c, "path": str(work / c["of"])}
    return True


def remove_made(p, sha, work):
    """Remove a file the app made. False if it's another one by now, which stays."""
    if not hide(p, sha, work / "gone"):
        return False
    (work / "gone").unlink()
    return True


def undo_last(trip, aside=None, work=None):
    """Put rejects back and remove files the app made, keeping any that were edited since.

    With `aside`, those go in the hidden folder `work` instead and are listed there by what they're made from, so finishing again can put them back.
    """
    unsettled = ready_to_move(trip)
    if aside is None:
        away.all_here(trip.away.all())
    kept = clear(trip)
    action = trip.actions.filter(kind="finish", undone_at=None).order_by("-id").first()
    if not action:
        return None
    problems, album, moves, users = unsettled, files.photo_dir(trip) / "Album", None, InUse()
    work = work or workshop(trip)
    action.details["making"] = work.name
    action.save()
    for entry in action.details["moves"]:
        m = Media.objects.filter(id=entry["media"]).exclude(state__in=[Media.TRASHED, Media.AWAY]).first()
        if not m:
            continue
        back = {}
        for old, new in entry["files"]:
            at, target, home = whereabouts(m, entry, old, new, users), old, Path(old)

            def taken(path, old=old, m=m):
                # Its old name is kept for it, unless a newer photo has that by now.
                return os.path.lexists(path) or bool(users.others(path, m.id)) if str(path) == old else users.taken(path)
            if at is None and taken(home):
                target = str(files.free_path(home.parent, home.name, taken))
            if at is None:
                if os.path.lexists(new):
                    problems.append({"file": Path(new).name, "problem": "Another file has its place in Rejects, so that one stays there. The photo that was in it isn't here anymore"})
            elif names := at == new and users.elsewhere(new, trip, m.id):
                problems.append({"file": Path(new).name, "problem": f"{names} uses this file where it is, so it stays in Rejects"})
                target = new
            elif at == new:
                home.parent.mkdir(parents=True, exist_ok=True)

                def note(path, old=old, new=new, entry=entry):
                    if str(path) != old:
                        # Written down before it happens, like every move.
                        entry.setdefault("back", {})[new] = str(path)
                        action.save()
                target = str(files.give_free_name(new, home.parent, home.name, taken, note))
            else:
                # An interrupted undo already moved it.
                target = at
            # Either can be in the database, depending on when an interruption came.
            back |= {old: target, new: target}
        m.path, m.companions, m.state = back.get(m.path, m.path), [back.get(c, c) for c in m.companions], Media.ACTIVE
        m.save(update_fields=["path", "companions", "state"])
    for c in action.details["created"]:
        p = Path(c["path"])
        if p.exists() and (names := users.elsewhere(p, trip)):
            problems.append({"file": p.name, "problem": f"{names} uses this file where it is, so it wasn't removed"})
            continue
        if p.exists() and aside is not None and set_aside(c, aside, work):
            continue
        if p.exists():
            if not remove_made(p, c["sha256"], work):
                kept.append(str(p))
        elif p.is_relative_to(album):
            # Put in another section by hand. Unless it was edited too, it's still the app's.
            if moves is None:
                moves = [q for folder in [album, *section_folders(trip)] for q in listed(folder)]
            for moved in (q for q in moves if q.name == p.name and q.exists() and not users.others(q)):
                if not remove_made(moved, c["sha256"], work) and c.get("title") is None:
                    kept.append(str(moved))
    if aside is None:
        kept += clear(trip)
    tidy(trip)
    action.undone_at = datetime.now()
    action.save()
    trip.finished_at = trip.album_verified_at = None
    trip.save(update_fields=["finished_at", "album_verified_at"])
    choices.touch(trip.id)
    return {"kept_edited": list(dict.fromkeys(kept)), **({"problems": problems} if problems else {})}
