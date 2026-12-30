"""The owner's looks: loading .cube files and Lightroom presets, which look each photo and video gets, and trying one on.

The colors of a .cube are worked out in `cube.py`, and Photoshop puts on a preset (`adobe.py`). A look only ever goes in the copies for Album and Share. Nothing here writes to an original,
or to the file a look came from.

Good to know:
- In the code a look is a `Lut`, because `Look` was already about faces. The app keeps a copy of its file in `data/looks`, named by its sum.
- Sort, Grid and downloads show photos without them, so they cost nothing there. The page to try them lays the picture with the look over the one without,
  so its strength changes without asking the Mac.
- A photo from Google that gets a look is copied, because Google has it without. With a look, what Google gets isn't a backup of the original, like the
  JPEG of a RAW. `key` names what a look and the photo's own adjustments (`tone.py`) do to it, and is in `used` like the rotation.
- A photo can have adjustments without a look, so ask `changed` whether its copies differ from the original, and `used` only for the look.
- `on_photo` never asks Photoshop for one at full size, because it runs on several threads. `develop` has to come before it.
"""
import hashlib
import io
import os
import re
import threading
from collections import Counter
from functools import lru_cache
from pathlib import Path

import cv2
import numpy as np
from django.conf import settings
from django.db import transaction
from django.db.models import Count, Q
from PIL import Image

from . import adobe, analysis, arrange, away, choices, cube, files, formats, preset, stop, system, tone, trim, video
from .auth import UserError
from .models import Lut, Media, Trip

ENDINGS = (".cube", ".xmp")
# How far to look for looks near the trips, and where not to: those folders hold photos.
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
    ending = path.suffix.lower()
    if ending not in ENDINGS or not system.may_import(path):
        raise UserError("That isn't a .cube file or a Lightroom preset")
    try:
        with open(path, "rb") as f:
            data = f.read(cube.MOST_BYTES + 1)
        found = cube.read(data) if ending == ".cube" else preset.read(data)
    except (cube.Broken, preset.Broken) as e:
        raise UserError(f"{path.name} can't be used. {e}") from None
    except OSError:
        raise UserError(f"{path.name} can't be read. If it's on a drive, connect it and try again.") from None
    sha = hashlib.sha256(data).hexdigest()
    kept = folder() / f"{sha}{ending}"
    if kept.exists() and files.hash_file(kept) != sha:
        kept.unlink()
    files.save_stream(io.BytesIO(data), folder(), kept.name)
    if ending == ".xmp":
        about = {"name": found.name[:80] or short_name(path.name), "file": path.name[:255], "takes": adobe.kind_of(found), "size": "Lightroom preset"}
        return Lut.objects.get_or_create(sha256=sha, defaults=about)[0]
    takes, said = cube.says(found, path.name)
    size = f"{found.points} points, {'curves' if found.curves else '3D'}"
    return Lut.objects.get_or_create(sha256=sha, defaults={"name": short_name(path.name), "file": path.name[:255], "takes": takes, "said": said[:300], "size": size})[0]


def add_all(path):
    """Every look in a folder. Returns (how many are here now, [{"file", "problem"}])."""
    if not system.may_import(path):
        raise UserError("Looks can't be loaded from there")
    found, problems = files_in(Path(path)), []
    if not found:
        raise UserError("There are no .cube files or Lightroom presets in that folder")
    for p in found:
        try:
            add(p)
        except UserError as e:
            problems.append({"file": p.name, "problem": str(e)})
    return len(found) - len(problems), problems


def is_look(path):
    """Lightroom also keeps the edits of each photo in an .xmp, so only the start of one says whether it's a preset."""
    if path.suffix.lower() != ".xmp":
        return path.suffix.lower() == ".cube"
    try:
        with open(path, "rb") as f:
            return b"PresetType" in f.read(4096)
    except OSError:
        return False


def files_in(top):
    out, seen = [], 0
    for home, inside, names in os.walk(top):
        seen += 1
        if seen > MOST_FOLDERS or len(out) >= MOST_FOUND:
            break
        deep = len(Path(home).relative_to(top).parts)
        inside[:] = sorted(d for d in inside if not d.startswith(".") and d not in AWAY and deep < DEPTH and Path(home, d) != folder())
        out += [Path(home) / n for n in sorted(names) if n.lower().endswith(ENDINGS) and not n.startswith(".") and is_look(Path(home, n))]
    return out[:MOST_FOUND]


def nearby():
    """Looks next to the trips that aren't loaded yet. They're only listed, and nothing but the start of a preset is read until the owner picks one."""
    have, top = set(Lut.objects.values_list("file", flat=True)), settings.INBOX or settings.WORKSPACE
    # The newest first, because older versions of a look often stay around.
    found = sorted((p for p in files_in(top) if p.name not in have and p.exists()), key=lambda p: -p.stat().st_mtime)
    # A look is often kept in more than one place. One of each is enough.
    found = list({(p.name, p.stat().st_size): p for p in reversed(found)}.values())[::-1]
    return [{"path": str(p), "file": p.name, "folder": str(p.parent.relative_to(top))} for p in found]


def listed():
    """The owner's looks for the app, with how many trips and photos were given each. The ones that most photos and videos have now come first."""
    found = Lut.objects.annotate(on_trips=Count("trips", distinct=True), on_media=Count("media", distinct=True)).order_by("name", "id")
    dressed = Media.objects.exclude(state=Media.TRASHED).filter(Q(lut_own=True, lut__isnull=False) | Q(lut_own=False, trip__lut__isnull=False), still=None).select_related("lut", "trip__lut")
    most = Counter(got[0].id for m in dressed if (got := used(m)))
    found = sorted(found, key=lambda x: -most[x.id])
    return [{"id": x.id, "key": f"{x.sha256[:12]}{f'-{adobe.VERSION}' if by_adobe(x) else ''}", "name": x.name, "file": x.file, "takes": x.takes, "said": x.said, "size": x.size, "trips": x.on_trips, "photos": x.on_media} for x in found]


def rename(lut, name):
    name = " ".join(str(name).split())[:80]
    if not name:
        raise UserError("Enter a name")
    Lut.objects.filter(id=lut.id).update(name=name)


def correct(lut, takes):
    """What a look is made for, when its file doesn't say or says it wrong."""
    if takes not in cube.TAKES:
        raise UserError("Unknown kind of look")
    if by_adobe(lut):
        raise UserError("A Lightroom preset only goes on RAW photos")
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
    kept(lut).unlink(missing_ok=True)
    if by_adobe(lut):
        adobe.forget(lut)
    for trip_id in using:
        choices.touch(trip_id)


def by_adobe(lut):
    return lut.takes in adobe.KINDS


def kept(lut):
    return folder() / f"{lut.sha256}{'.xmp' if by_adobe(lut) else '.cube'}"


@lru_cache(8)
def table_of(sha256):
    """The app's copy, checked again each time it's opened."""
    data = (folder() / f"{sha256}.cube").read_bytes()
    if hashlib.sha256(data).hexdigest() != sha256:
        raise ValueError("changed")
    return cube.read(data)


def open_look(lut, strength=100):
    """What a look does: a `cube.Look`, or a `preset.Preset`."""
    try:
        return adobe.preset_of(str(kept(lut)), lut.sha256) if by_adobe(lut) else cube.Look(table_of(lut.sha256), lut.takes, strength)
    except (OSError, ValueError):
        raise UserError(f"The app's copy of the look {lut.name} is missing or damaged. Load its file again.") from None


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
    if by_adobe(lut) and m.kind != Media.PHOTO:
        return "Lightroom presets only work on photos"
    if by_adobe(lut) and formats.ending(m.filename) not in adobe.RAW:
        return "Lightroom presets only work on RAW photos from a Nikon for now"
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
    """Names exactly what a look and adjustments do to this one, to tell whether a copy that was made still matches."""
    found = used(m)
    return "+".join(filter(None, (look_key(found), trim.key(trim_of(m)), tone.key(tone_of(m)))))


def tone_of(m):
    return m.tone if m.kind == Media.PHOTO and not m.still_id else None


def trim_of(m):
    return m.trim if m.kind == Media.PHOTO and not m.still_id else None


def changed(m):
    """Whether the copies of this one look different from its original."""
    return bool(used(m) or trim_of(m) or tone_of(m))


def look_key(found):
    return f"{found[0].sha256[:16]}:{found[0].takes}:{found[1]}{f':{adobe.VERSION}' if by_adobe(found[0]) else ''}" if found else ""


def as_json(m):
    """What the owner chose for this one, and what that does to its copies, or nothing."""
    lut, strength = chosen(m)
    return {"id": lut and lut.id, "strength": strength, "own": m.lut_own, "key": key(m), "tone": tone_of(m), "trim": trim_of(m)}


def in_words(m):
    found, how, cut = used(m), tone_of(m), trim_of(m)
    return ", ".join(filter(None, (found and f"{found[0].name}, {found[1]}%", cut and "cropped", how and tone.in_words(how))))


def cut(trip, sent, media_id):
    """Crop and straighten a photo, or show all of it again."""
    with analysis.TURNING:
        m = trip.media.exclude(state=Media.TRASHED).filter(id=media_id, still=None, kind=Media.PHOTO, analyzed=True, error="").select_related("trip", "clip").first()
        if not m:
            raise UserError("Only photos can be cropped")
        try:
            to = trim.clean(sent, analysis.size_of(m))
        except ValueError as e:
            raise UserError(str(e)) from None
        if to != m.trim:
            analysis.cut(m, to)
            arrange.forget(m)


def adjust(trip, sent, ids):
    """Give photos a brightness, contrast and curve, or none. Returns how many were left out: only photos can have them."""
    try:
        found = tone.clean(sent)
    except ValueError as e:
        raise UserError(str(e)) from None
    with transaction.atomic():
        media = trip.media.exclude(state=Media.TRASHED).filter(id__in=ids, still=None)
        able = list(media.filter(kind=Media.PHOTO).values_list("id", flat=True))
        left = media.count() - len(able)
        if left and not able:
            raise UserError("Only photos can be adjusted")
        Media.objects.filter(id__in=able).update(tone=found)
        choices.touch(trip.id, able)
    return left


def level(strength):
    if type(strength) is not int or not 0 <= strength <= 100:
        raise UserError("The strength has to be from 0 to 100")
    return strength


def choose(trip, lut, strength, ids=None, follow=False):
    """Pick a look for a trip, or for some of its photos. `follow` gives those what the trip has. Returns how many it can't go on."""
    if lut and not lut.takes:
        raise UserError("Say what this look is made for first")
    if lut and lut.takes == adobe.LENS and level(strength):
        # Mixed with the photo as it is, edges would show twice.
        strength = 100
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


def develop(media, progress=lambda *args: None):
    """Have Photoshop make those of these photos that get a preset, at full size. If one can't be made it stops there, before anything else changes."""
    media = [m for m in media if (found := used(m)) and by_adobe(found[0])]
    for n, m in enumerate(media):
        lut, _ = used(m)
        progress(n, len(media), "" if adobe.is_made(m, lut, True) else f"Photoshop is editing {m.filename}")
        stop.check()
        adobe.develop(m, lut, open_look(lut), full=True)


def nobody_in(media):
    """The names of those whose preset works around a person, and nobody was found."""
    return [m.filename for m in media if (found := used(m)) and by_adobe(found[0]) and (adobe.about(m, found[0]) or {}).get("person") is False]


def on_photo(im, m, full=True):
    """All of a photo in normal colors, given its look, cropped and then adjusted, at full size or as its preview. Photoshop is only asked for a preview."""
    return tone.on_photo(trim.on_photo(with_look(im, m, full), trim_of(m)), tone_of(m))


def with_look(im, m, full):
    found = used(m)
    if not found:
        return im
    lut, strength = found
    if by_adobe(lut):
        if not full:
            adobe.develop(m, lut, open_look(lut))
        return adobe.on_photo(im, m, lut, strength, full)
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

def stored_frames(m, name="tryon", shares=(FRAME,)):
    """Some frames of a video as they're stored, kept because reading them takes most of the time."""
    home = analysis.folder(m.id)
    out = home / f"{name}.npz"
    if not out.exists():
        away.needed(m)
        part = home / f".{name}-{os.getpid()}-{id(m)}.npy"
        try:
            about = video.frames(m.path, part, *shares)
            with open(part.with_suffix(".npz"), "wb") as f:
                np.savez(f, frame=np.load(part), about=np.array([about["transfer"], about["primaries"]]), log=np.array(about["log"]))
            os.replace(part.with_suffix(".npz"), out)
        finally:
            part.unlink(missing_ok=True)
            part.with_suffix(".npz").unlink(missing_ok=True)
        for old in analysis.too_old(out, out.name, 40):
            old.unlink(missing_ok=True)
    with np.load(out) as found:
        # Ones from before there could be several hold only that one.
        frames = found["frame"] if found["frame"].ndim == 4 else found["frame"][None]
        return frames, cube.Shot(*(int(n) for n in found["about"]), str(found["log"]))


def on_stored(frame, shot, look=None):
    """A stored frame as its copy shows it, from 0 to 1, with a look or in normal colors."""
    v = frame.astype(np.float32) / 65535
    return look.on_frame(v, shot) if look else shot.back(cube.coded(shot.light(v), cube.REC709), cube.REC709)


def try_on(m, lut, size=""):
    """A JPEG of a photo, or of a frame of a video, with a look at full strength. Without a look it's the same picture as it is.

    `size` is "small", "large" for one that's as large as the preview, "whole" for all of a photo that's cropped, or nothing.

    A preset has to be on it already (`adobe.develop`)."""
    look = None if lut and by_adobe(lut) else lut and open_look(lut)
    if m.kind == Media.PHOTO:
        # A preset is made for all of the photo.
        preset_on, longest = lut and by_adobe(lut), {"small": SMALL, "large": analysis.LARGE}.get(size, analysis.PHONE)
        with Image.open(analysis.whole_view(m) if size == "whole" or preset_on else analysis.folder(m.id) / "view.jpg" if size == "large" else analysis.folder(m.id) / "thumb.jpg" if size == "small" else analysis.phone_view(m)) as im:
            im = im.convert("RGB")
        if preset_on:
            im = adobe.on_photo(im if m.trim else files.shrunk(im, longest), m, lut, 100, full=False)
            im = im if size == "whole" else trim.on_photo(im, m.trim)
        im = files.shrunk(im, longest)
        v = np.asarray(im, np.float32) / 255
        v = look.on_photo(v) if look else v
    else:
        (frame,), shot = stored_frames(m)
        if size == "small":
            frame = frame[::(step := max(1, max(frame.shape) // SMALL)), ::step]
        v = on_stored(frame, shot, look)
    out = io.BytesIO()
    Image.fromarray((v * 255 + .5).astype(np.uint8)).save(out, "JPEG", quality=88, icc_profile=files.srgb_profile())
    return out.getvalue()
