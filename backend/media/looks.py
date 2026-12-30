"""The owner's looks: loading .cube files, which look each photo and video gets, and trying one on.

The colors are worked out in `cube.py`. A look only ever goes in the copies for Album and Share. Nothing here writes to an original,
or to the file a look came from.

Good to know:
- In the code a look is a `Lut`, because `Look` was already about faces. The app keeps a copy of its file in `data/looks`, named by its sum.
- Sort, Grid and downloads show photos without them, so they cost nothing there. The page to try them lays the picture with the look over the one without,
  so its strength changes without asking the Mac.
- A photo from Google that gets a look is copied, because Google has it without. With a look, what Google gets isn't a backup of the original, like the
  JPEG of a RAW. `key` names what a look does to a photo, and is in `used` like the rotation.
"""
import hashlib
import io
import os
import re
import threading
from functools import lru_cache
from pathlib import Path

import cv2
import numpy as np
from django.conf import settings
from django.db import transaction
from django.db.models import Count
from PIL import Image

from . import analysis, away, choices, cube, files, formats, system, video
from .auth import UserError
from .models import Lut, Media, Trip

# How far to look for .cube files near the trips, and where not to: those folders hold photos.
DEPTH, MOST_FOLDERS, MOST_FOUND = 7, 5000, 60
AWAY = {"01 Inbox", "02 Trips", "node_modules", "Library", "data"}
# The frame of a video that looks are tried on is the one that stands for it everywhere, as a share of its length.
FRAME = 2.5 / 6
SMALL = 360
# Words in a file's name about what a look takes, which the app shows on its own.
TECHNICAL = r"\b(?:(?:rec|bt)[-. ]?709|g(?:amma)? ?2[. ]?[246]|apple ?log|s ?rgb)\b"


# Loading

def folder():
    return settings.DATA_DIR / "looks"


def short_name(name):
    """"01_High_Meadow_Rec709_G24_v2" as "High Meadow v2"."""
    plain = re.sub(r"[_\s]+", " ", Path(name).stem).strip()
    short = re.sub(r"^\d{1,3}[ .-]+", "", " ".join(re.sub(TECHNICAL, "", plain, flags=re.I).split()).strip(" -"))
    return (short or plain or "Look")[:80]


def add(path):
    """Keep a checked copy of a look. One that's already here stays as the owner has it."""
    path = Path(path)
    if path.suffix.lower() != ".cube" or not system.may_import(path):
        raise UserError("That isn't a .cube file")
    try:
        with open(path, "rb") as f:
            data = f.read(cube.MOST_BYTES + 1)
        found = cube.read(data)
    except cube.Broken as e:
        raise UserError(f"{path.name} can't be used. {e}") from None
    except OSError:
        raise UserError(f"{path.name} can't be read. If it's on a drive, connect it and try again.") from None
    sha = hashlib.sha256(data).hexdigest()
    kept = folder() / f"{sha}.cube"
    if kept.exists() and files.hash_file(kept) != sha:
        kept.unlink()
    files.save_stream(io.BytesIO(data), folder(), kept.name)
    takes, said = cube.says(found, path.name)
    size = f"{found.points} points, {'curves' if found.curves else '3D'}"
    return Lut.objects.get_or_create(sha256=sha, defaults={"name": short_name(path.name), "file": path.name[:255], "takes": takes, "said": said[:300], "size": size})[0]


def add_all(path):
    """Every look in a folder. Returns (how many are here now, [{"file", "problem"}])."""
    if not system.may_import(path):
        raise UserError("Looks can't be loaded from there")
    found, problems = cubes_in(Path(path)), []
    if not found:
        raise UserError("There are no .cube files in that folder")
    for p in found:
        try:
            add(p)
        except UserError as e:
            problems.append({"file": p.name, "problem": str(e)})
    return len(found) - len(problems), problems


def cubes_in(top):
    out, seen = [], 0
    for home, inside, names in os.walk(top):
        seen += 1
        if seen > MOST_FOLDERS or len(out) >= MOST_FOUND:
            break
        deep = len(Path(home).relative_to(top).parts)
        inside[:] = sorted(d for d in inside if not d.startswith(".") and d not in AWAY and deep < DEPTH and Path(home, d) != folder())
        out += [Path(home) / n for n in sorted(names) if n.lower().endswith(".cube") and not n.startswith(".")]
    return out[:MOST_FOUND]


def nearby():
    """Looks next to the trips that aren't loaded yet. They're only listed: nothing is opened until the owner picks one."""
    have, top = set(Lut.objects.values_list("file", flat=True)), settings.INBOX or settings.WORKSPACE
    # The newest first, because older versions of a look often stay around.
    found = sorted((p for p in cubes_in(top) if p.name not in have and p.exists()), key=lambda p: -p.stat().st_mtime)
    # A look is often kept in more than one place. One of each is enough.
    found = list({(p.name, p.stat().st_size): p for p in reversed(found)}.values())[::-1]
    return [{"path": str(p), "file": p.name, "folder": str(p.parent.relative_to(top))} for p in found]


def listed():
    """The owner's looks for the app, with how many trips and photos were given each."""
    found = Lut.objects.annotate(on_trips=Count("trips", distinct=True), on_media=Count("media", distinct=True)).order_by("name", "id")
    return [{"id": x.id, "key": x.sha256[:12], "name": x.name, "file": x.file, "takes": x.takes, "said": x.said, "size": x.size, "trips": x.on_trips, "photos": x.on_media} for x in found]


def rename(lut, name):
    name = " ".join(str(name).split())[:80]
    if not name:
        raise UserError("Enter a name")
    Lut.objects.filter(id=lut.id).update(name=name)


def correct(lut, takes):
    """What a look is made for, when its file doesn't say or says it wrong."""
    if takes not in cube.TAKES:
        raise UserError("Unknown kind of look")
    using = users(lut)
    Lut.objects.filter(id=lut.id).update(takes=takes)
    for trip_id in using:
        choices.touch(trip_id)


def users(lut):
    return {*lut.trips.values_list("id", flat=True), *lut.media.values_list("trip", flat=True)}


def remove(lut):
    """Forget a look and the app's own copy of it. The file it came from isn't touched. What used it has no look from then on."""
    using = users(lut)
    lut.delete()
    (folder() / f"{lut.sha256}.cube").unlink(missing_ok=True)
    for trip_id in using:
        choices.touch(trip_id)


@lru_cache(8)
def table_of(sha256):
    """The app's copy, checked again each time it's opened."""
    data = (folder() / f"{sha256}.cube").read_bytes()
    if hashlib.sha256(data).hexdigest() != sha256:
        raise ValueError("changed")
    return cube.read(data)


def open_look(lut, strength=100):
    try:
        return cube.Look(table_of(lut.sha256), lut.takes, strength)
    except (OSError, ValueError):
        raise UserError(f"The app's copy of the look {lut.name} is missing or damaged. Load its .cube file again.") from None


# Which look each one gets

def log_of(m):
    """The kind of log a video is in. Ones from before this was kept are looked at once."""
    if m.log is None and m.kind == Media.VIDEO and m.state != Media.AWAY:
        try:
            m.log = formats.video_look(m.path).log
        except OSError:
            return ""
        Media.objects.filter(id=m.id).update(log=m.log)
    return m.log or ""


def why_not(lut, m):
    """Why a look can't go on this one, or nothing when it can. `whyNot` in `lib/looks.ts` says the same."""
    if not lut.takes:
        return "Say what this look is made for first"
    if lut.takes == cube.OTHER:
        return "This look is made for a kind of picture the app can't give it"
    if lut.takes == cube.APPLE and (m.kind == Media.PHOTO or log_of(m) != "apple"):
        return "This look only works on Apple Log video"
    return ""


def chosen(m):
    """The look the owner wants for this one and its strength: its own, or the trip's."""
    return (m.lut, m.lut_strength) if m.lut_own else (m.trip.lut, m.trip.lut_strength)


def used(m):
    """The look and strength the copies of this one get, or None when they get none."""
    lut, strength = chosen(m)
    return (lut, strength) if lut and strength and not m.still_id and not why_not(lut, m) else None


def key(m):
    """Names exactly what a look does to this one, to tell whether a copy that was made still matches."""
    found = used(m)
    return f"{found[0].sha256[:16]}:{found[0].takes}:{found[1]}" if found else ""


def as_json(m):
    """What the owner chose for this one, and what that does to its copies, or nothing."""
    lut, strength = chosen(m)
    return {"id": lut and lut.id, "strength": strength, "own": m.lut_own, "key": key(m)}


def in_words(m):
    found = used(m)
    return f"{found[0].name}, {found[1]}%" if found else ""


def level(strength):
    if type(strength) is not int or not 0 <= strength <= 100:
        raise UserError("The strength has to be from 0 to 100")
    return strength


def choose(trip, lut, strength, ids=None, follow=False):
    """Pick a look for a trip, or for some of its photos. `follow` gives those what the trip has. Returns how many it can't go on."""
    if lut and not lut.takes:
        raise UserError("Say what this look is made for first")
    with transaction.atomic():
        if ids is None:
            Trip.objects.filter(id=trip.id).update(lut=lut, lut_strength=level(strength))
            choices.touch(trip.id)
            return 0
        found = list(trip.media.exclude(state=Media.TRASHED).filter(id__in=ids, still=None))
        able = [m for m in found if follow or not lut or not why_not(lut, m)]
        if found and not able:
            raise UserError(why_not(lut, found[0]))
        change = {"lut_own": False, "lut": None, "lut_strength": 100} if follow else {"lut_own": True, "lut": lut, "lut_strength": level(strength)}
        Media.objects.filter(id__in=[m.id for m in able]).update(**change)
        choices.touch(trip.id, [m.id for m in able])
    return len(found) - len(able)


# Putting it on

TABLES = threading.Lock()


@lru_cache(2)
def every_color(sha256, takes, strength):
    return cube.Look(table_of(sha256), takes, strength).table()


def on_photo(im, m):
    """A full-size photo in normal colors with its look."""
    found = used(m)
    if not found:
        return im
    lut, strength = found
    # Photos are drawn several at a time, and one table is enough for all of them.
    with TABLES:
        colors = every_color(lut.sha256, lut.takes, strength)
    a = np.array(im)
    # A strip at a time and in place, which takes less memory and is quicker. With a fourth byte each pixel is one number: its place in the table.
    for i in range(0, len(a), 64):
        strip = cv2.cvtColor(a[i:i + 64], cv2.COLOR_RGB2RGBA).view("<u4")[..., 0] & 0xFFFFFF
        a[i:i + 64] = cv2.cvtColor(colors[strip].view(np.uint8).reshape(*strip.shape, 4), cv2.COLOR_RGBA2RGB)
    return Image.fromarray(a)


def for_video(m):
    """What `ffmpeg.py` needs to put a look on a video, or nothing."""
    found = used(m)
    return found and {"path": str(folder() / f"{found[0].sha256}.cube"), "takes": found[0].takes, "strength": found[1]}


# Trying it on

def stored_frame(m):
    """One frame of a video as it's stored, kept because reading it takes most of the time."""
    home = analysis.folder(m.id)
    out = home / "tryon.npz"
    if not out.exists():
        away.needed(m)
        part = home / f".tryon-{os.getpid()}-{id(m)}.npy"
        try:
            about = video.frame(m.path, part, FRAME)
            with open(part.with_suffix(".npz"), "wb") as f:
                np.savez(f, frame=np.load(part), about=np.array([about["transfer"], about["primaries"]]), log=np.array(about["log"]))
            os.replace(part.with_suffix(".npz"), out)
        finally:
            part.unlink(missing_ok=True)
            part.with_suffix(".npz").unlink(missing_ok=True)
        for old in analysis.too_old(out, "tryon.npz", 40):
            old.unlink(missing_ok=True)
    with np.load(out) as found:
        return found["frame"], cube.Shot(*(int(n) for n in found["about"]), str(found["log"]))


def try_on(m, lut, small):
    """A JPEG of a photo, or of a frame of a video, with a look at full strength. Without a look it's the same picture as it is."""
    look = lut and open_look(lut)
    if m.kind == Media.PHOTO:
        with Image.open(analysis.folder(m.id) / "thumb.jpg" if small else analysis.phone_view(m)) as im:
            im = files.shrunk(im.convert("RGB"), SMALL) if small else im.convert("RGB")
        v = np.asarray(im, np.float32) / 255
        v = look.on_photo(v) if look else v
    else:
        frame, shot = stored_frame(m)
        if small:
            frame = frame[::(step := max(1, max(frame.shape) // SMALL)), ::step]
        v = frame.astype(np.float32) / 65535
        v = look.on_frame(v, shot) if look else shot.back(cube.coded(shot.light(v), cube.REC709), cube.REC709)
    out = io.BytesIO()
    Image.fromarray((v * 255 + .5).astype(np.uint8)).save(out, "JPEG", quality=88, icc_profile=files.srgb_profile())
    return out.getvalue()
