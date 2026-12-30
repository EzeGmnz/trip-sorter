"""The picture that a feed or its stories should look like: keeping a small copy of it, and putting its light and color on a photo. `match.py` has the sums.

Good to know:
- A reference is a small JPEG in `data/references`, named by its sum. It's a copy also when it was a photo of the trip, made the way that photo looked at that moment, so nothing that happens to
  the photo or the trip changes a feed. It has no details about where or when it was taken, and never leaves the Mac.
- `Arrangement.matches` says which one a place has and how strongly, and `arrange.Plan.match` which photos and videos get it, and only in their previews there and their copies in `Share`.
- It comes after everything else: look, crop, light. `seen` is a photo with those. What's measured of a photo is always measured on its preview, so a copy at full size gets exactly the change
  that the page showed.
- `dress` is the one function that puts it on, for a preview and for a copy. It gets the part that's left after cropping for the feed, at its last size, because that's a tenth of the photo's pixels.
- A video gets one change from start to end, measured on `FRAMES` of its frames, as a table of colors that `ffmpeg.py` puts on. So it can't flicker, but it also can't know where a sky or somebody is
  (`match.table` says what it does instead). It has no glow or grain: those would have to be worked out for every frame, and Instagram takes grain out again. And its copy has normal colors, because
  a match is worked out for those. What macOS makes of HDR for the previews is about 10 levels off from what `ffmpeg.py` makes of it for the copy. So those, log and looks are measured
  and shown on frames that went the copy's way (`looks.stored_frames`).
- One that no place uses is offered for a month, and then goes.
- What takes long in a preview is light and color, not the amounts: at 1440 pixels it's most of a fifth of a second, and mixing in a strength, glow and grain is a quarter of that. So `changed`
  keeps it for a moment. A page asks for all of its pictures on each stop of a control, so those that nobody waits for anymore aren't made (`NobodyWaits`).
- To make any of it quicker, compare every byte of what comes out with what came out before: `cv2.pow` and NumPy's `**` round a little differently by how many values they get at once.
"""
import errno
import hashlib
import io
import re
import threading
import time
from collections import OrderedDict
from contextlib import suppress
from functools import lru_cache

import numpy as np
from django.conf import settings
from PIL import Image

from . import adobe, analysis, arrange, cube, files, formats, looks, match, still, tone, trim
from .auth import UserError
from .models import Arrangement, Media

# The longest side of the copy. Large enough to still see grain in it.
LONGEST = match.GRAIN_AT
# What a phone can send at once. A larger picture is made smaller before it's sent.
MOST_BYTES = 5_000_000
# How long one that nothing uses is still offered, in seconds, and how many are.
KEPT, OFFERED = 30 * 86400, 12
GONE = "The app's copy of the picture to match is missing or damaged. Pick it again in Stories and feed, or take it off."
CONTROLS = ("strength", "glow", "grain")
# The longest side of each preview. "mid" is only for these: a list on a sharp screen shows them just over the size of a thumbnail, and "phone" is twice the work.
SIZES = {"thumb": 520, "mid": 960, "phone": analysis.PHONE, "view": LONGEST}
# How many frames of a video its previews have, which one stands for it, and which one its faces were found in.
FRAMES, SHOWN, FACES = 6, 2, 3


def folder():
    return settings.DATA_DIR / "references"


def path(ref):
    if not isinstance(ref, str) or not re.fullmatch(r"[0-9a-f]{24}", ref):
        raise UserError("Unknown picture")
    return folder() / f"{ref}.jpg"


# Keeping one

def keep(im):
    """Keep a picture that's upright and in normal colors as a reference. Returns its name."""
    out = io.BytesIO()
    files.shrunk(im.convert("RGB"), LONGEST).save(out, "JPEG", quality=95, icc_profile=files.srgb_profile())
    data = out.getvalue()
    ref = hashlib.sha256(data).hexdigest()[:24]
    tidy(but=ref)
    kept = path(ref)
    if kept.exists() and not is_good(kept):
        kept.unlink()
    files.save_stream(io.BytesIO(data), folder(), kept.name)
    # It was just asked for, so it isn't an old one.
    kept.touch()
    measured.cache_clear()
    return ref


def from_file(data):
    """A picture someone sent from their Mac or phone."""
    if not data:
        raise UserError("That picture is empty")
    if len(data) > MOST_BYTES:
        raise UserError("That picture is too large")
    folder().mkdir(parents=True, exist_ok=True)
    part = folder() / f".sent-{hashlib.sha256(data).hexdigest()[:16]}-{time.monotonic_ns()}.part"
    try:
        part.write_bytes(data)
        with still.opened(part) as im:
            if min(im.size) < 64:
                raise UserError("That picture is too small to go by")
            # A RAW's own JPEG doesn't always say how it was held, so this asks the file.
            how = files.read_exif(part)["orientation"] if formats.is_raw(part) else im.getexif().get(274, 1)
            return keep(files.rotated(files.to_srgb(im), how if how in range(1, 9) else 1))
    except (UserError, OSError) as e:
        if isinstance(e, UserError) or e.errno == errno.ENOSPC:
            raise
        raise UserError("That picture can't be opened. Try a JPEG or a PNG.") from e
    except Exception as e:
        raise UserError("That picture can't be opened. Try a JPEG or a PNG.") from e
    finally:
        part.unlink(missing_ok=True)


def from_photo(m):
    """A photo of a trip, the way its copies look now."""
    if m.kind != Media.PHOTO or m.still_id or m.error or not m.analyzed:
        raise UserError("Only photos can be matched")
    try:
        return keep(seen(m, "view"))
    except OSError:
        raise UserError("That photo has no preview now. Try another one.") from None


def used():
    return {how["ref"] for matches in Arrangement.objects.values_list("matches", flat=True) for how in matches.values()}


def tidy(but=""):
    """Remove those that nothing uses and that nobody picked for a month."""
    for p in folder().glob("*.jpg"):
        with suppress(OSError):
            if p.stem != but and time.time() - p.stat().st_mtime > KEPT and p.stem not in used():
                p.unlink()


def offered():
    """Pictures that were matched before, the last first."""
    found = []
    for p in folder().glob("*.jpg"):
        with suppress(OSError):
            found.append((p.stat().st_mtime, p.stem))
    return [as_json(ref) for _, ref in sorted(found, reverse=True)[:OFFERED]]


def is_good(p):
    with suppress(OSError):
        return hashlib.sha256(p.read_bytes()).hexdigest()[:24] == p.stem
    return False


def as_json(ref):
    """A reference with where its controls start, or nothing for those when it can't be opened."""
    try:
        feel = measured(ref)
        return {"ref": ref, "glow": match.start_glow(feel), "grain": match.start_grain(feel), "gone": False}
    except UserError:
        return {"ref": ref, "glow": 0, "grain": 0, "gone": True}


@lru_cache(16)
def measured(ref):
    """What a reference is like. Raises UserError when it's gone or isn't what was kept anymore."""
    kept = path(ref)
    try:
        data = kept.read_bytes()
        if hashlib.sha256(data).hexdigest()[:24] != ref:
            raise ValueError("changed")
        with Image.open(io.BytesIO(data), formats=("JPEG",)) as im:
            return match.feel(im.convert("RGB"))
    except (OSError, ValueError):
        raise UserError(GONE) from None


def check(refs):
    """Every reference that's needed can be opened. Asked again each time, because one can go missing while the app runs."""
    for ref in refs:
        measured.cache_clear()
        measured(ref)


# What's saved for a place

def clean(sent):
    """What was sent to match, or nothing to take it off."""
    if sent is None:
        return None
    if not isinstance(sent, dict) or set(sent) - {"out"} != {"ref", *CONTROLS} or any(type(sent[k]) is not int or not 0 <= sent[k] <= 100 for k in CONTROLS):
        raise UserError("Strength, glow and grain go from 0 to 100")
    measured(sent["ref"])
    return {k: sent[k] for k in ("ref", *CONTROLS)}


def left_out(trip, ids):
    """Which of these can stay as they are: photos and videos of this trip."""
    if not isinstance(ids, list) or any(type(i) is not int for i in ids):
        raise UserError("Unknown photo")
    here = set(trip.media.filter(id__in=ids, still=None).values_list("id", flat=True))
    return [i for i in dict.fromkeys(ids) if i in here]


# Putting it on

def seen(m, size):
    """A photo in its preview the way its copies look before this: with its own look, crop and light. `size` is one of `SIZES`.

    Raises `adobe.NotYet` when Photoshop has to put a preset on it first."""
    if m.kind == Media.VIDEO:
        return files.shrunk(seen_frames(m, [SHOWN])[0], SIZES[size])
    found, longest = looks.used(m), SIZES[size]
    if found and looks.by_adobe(found[0]):
        with Image.open(analysis.whole_view(m)) as im:
            im = im.convert("RGB")
        im = adobe.on_photo(im if m.trim else files.shrunk(im, longest), m, *found, full=False)
        im = files.shrunk(trim.on_photo(im, m.trim), longest)
    else:
        with Image.open(analysis.phone_view(m) if size == "phone" else analysis.folder(m.id) / ("thumb.jpg" if size == "thumb" else "view.jpg")) as im:
            im = files.shrunk(im.convert("RGB"), longest)
        if found:
            im = looks.open_look(*found).on_image(im)
    return tone.on_photo(im, m.tone)


def seen_frames(m, which):
    """These frames of a video the way its copy looks before this."""
    from . import making
    found, facts = looks.used(m), making.facts_of(m)
    if not found and not facts["hdr"] and not facts["log"]:
        # The ones for its previews are what the copy has.
        with suppress(OSError):
            return [Image.open(analysis.folder(m.id) / f"frame{n}.jpg").convert("RGB") for n in which]
    several = len(which) > 1
    frames, shot = looks.stored_frames(m, *(("measured", [(n + .5) / FRAMES for n in which]) if several else ()))
    look = looks.open_look(*found) if found else None
    return [Image.fromarray((np.clip(looks.on_stored(frame, shot, look), 0, 1) * 255 + .5).astype(np.uint8)) for frame in frames]


# What photos are like, by everything that changes how they look. With a small copy of each, so there can't be too many.
KNOWN, MOST_KNOWN = {}, 400


def about(m, whole=None):
    """What a photo is like with its own look, crop and light. `whole` is the photo itself, for when its preview is gone."""
    faces = analysis.subjects(m)[0]
    name = m.id, m.version, m.frame, looks.key(m), str(faces)
    if name not in KNOWN and m.kind == Media.VIDEO:
        frames = seen_frames(m, range(FRAMES))
        # One that couldn't be read is missing, and then nobody knows which one has the faces.
        KNOWN[name] = match.feel_of_clip(frames, faces if len(frames) == FRAMES else (), FACES)
    if name not in KNOWN:
        try:
            im = seen(m, "view")
        except (OSError, UserError):
            if whole is None:
                raise
            im = files.shrunk(whole, LONGEST)
        if len(KNOWN) >= MOST_KNOWN:
            KNOWN.clear()
        KNOWN[name] = match.feel(im, faces)
    return KNOWN[name]


def amounts(m, how):
    """Strength, glow and grain from 0 to 1. A video only gets the first."""
    return [how[k] / 100 * (k == "strength" or m.kind == Media.PHOTO) for k in CONTROLS]


def dress(m, how, whole=None):
    """What puts a reference on a part of a photo: a function that takes values from 0 to 1 and which part of the photo they are, as shares, and returns them the same way."""
    feel, wanted = about(m, whole), measured(how["ref"])
    change = match.change(feel, wanted)
    return lambda v, box=(0, 0, 1, 1): match.finished(v, feel, change, *amounts(m, how), name=m.sha256, box=box)


def table(m, how, path):
    """The same for a video, as a table that `ffmpeg.py` puts on each of its frames."""
    change = match.change(about(m), measured(how["ref"]))
    return cube.write(path, match.table(change, how["strength"] / 100), match.POINTS)


def key(how):
    """Names what it does to a photo, for everything that has to know whether a copy still matches."""
    return [match.VERSION, how["ref"], *(how[k] for k in CONTROLS)]


# Pictures that amounts are being tried on, each with all of the change, so another strength, glow or grain only has to be mixed. They're large, so only this many bytes of them are
# kept, and none once nobody asked for this many seconds.
TRYING, ROOM, REST, SORTING = OrderedDict(), 250_000_000, 90, threading.Lock()
# A page asks for all of its pictures again, in the same order. If it has more than there's room for, the first ones stay: with only the last ones, none would be there when it's their turn.
STAYS = 10
# How many are made at once. More wouldn't be there any sooner, and someone's choice would wait for them to be saved.
MAKING = threading.BoundedSemaphore(4)


class NobodyWaits(Exception):
    """Whoever asked for this went on to something else."""


class Tried:
    def __init__(self, feel, plain, full):
        self.feel, self.plain, self.full, self.asked = feel, plain, full, time.monotonic()
        self.size = plain.nbytes + full.nbytes


def changed(m, feel, ref, size):
    """(a preview of a photo as an array, the same with all of the change), the way they were worked out before if that was a moment ago."""
    name = m.id, size, m.version, m.frame, looks.key(m), ref
    with SORTING:
        # Measured again means that something about the photo is different.
        if (was := TRYING.get(name)) and was.feel is feel:
            was.asked = time.monotonic()
            TRYING.move_to_end(name)
            return was.plain, was.full
    plain = np.array(seen(m, size))
    made = Tried(feel, plain, match.all_of_it(np.asarray(plain, np.float32) / 255, feel, match.change(feel, measured(ref))))
    with SORTING:
        if not TRYING:
            later(REST)
        # What it looked like before isn't asked for anymore.
        for old in [other for other in TRYING if other[:2] == name[:2]]:
            del TRYING[old]
        TRYING[name] = made
        while len(TRYING) > 1 and sum(one.size for one in TRYING.values()) > ROOM:
            oldest = next(iter(TRYING))
            del TRYING[name if TRYING[oldest].asked > made.asked - STAYS else oldest]
    return plain, made.full


def later(seconds):
    timer = threading.Timer(seconds, empty)
    timer.daemon = True
    timer.start()


def empty():
    with SORTING:
        left = max((one.asked for one in TRYING.values()), default=0) + REST - time.monotonic()
        if left > 0:
            later(left)
        else:
            TRYING.clear()


def preview(m, how, size="phone", gone=lambda: False):
    """A photo as its copy will look, as a JPEG. `size` is one of `SIZES`, and `gone` says whether nobody waits for it anymore."""
    with MAKING:
        if gone():
            raise NobodyWaits
        # The same as `dress`, but most of it is only done once.
        feel, wanted = about(m), measured(how["ref"])
        plain, full = changed(m, feel, how["ref"], size) if how["strength"] else (seen(m, size), None)
        if gone():
            raise NobodyWaits
        v = match.finished(np.asarray(plain, np.float32) / 255, feel, match.change(feel, wanted), *amounts(m, how), name=m.sha256, full=full)
        out = io.BytesIO()
        match.as_picture(v).save(out, "JPEG", quality=88, icc_profile=files.srgb_profile())
        return out.getvalue()


def of_trip(trip):
    """What each place of a trip looks like, for the page. `made` is part of the address of each preview, because browsers keep them."""
    found = Arrangement.objects.filter(trip=trip).values_list("matches", flat=True).first() or {}
    return {where: found.get(where) and {**found[where], "gone": as_json(found[where]["ref"])["gone"], "made": match.VERSION} for where in arrange.WHERE}


def save(trip, where, seen_, sent):
    """Match a place to a reference, or stop doing that. Photos that were left as they are stay that way, unless `out` says which ones do now."""
    if where not in arrange.WHERE:
        raise UserError("Unknown place")
    how = clean(sent)
    out = left_out(trip, sent["out"]) if how and "out" in sent else None

    def change(found):
        arrange.check(found, seen_)
        rest = {w: x for w, x in found.matches.items() if w != where}
        found.matches = {**rest, where: {**how, "out": found.matches.get(where, {}).get("out", []) if out is None else out}} if how else rest
    arrange.save(trip, change)


def leave_out(trip, where, seen_, media_id, out):
    """Leave one photo or video as it is, or match it again."""
    if where not in arrange.WHERE:
        raise UserError("Unknown place")
    if not trip.media.filter(id=media_id, still=None).exists():
        raise UserError("That one isn't in this trip any more")

    def change(found):
        arrange.check(found, seen_)
        if where not in found.matches:
            raise UserError("Nothing is matched there now")
        ids = [i for i in found.matches[where]["out"] if i != media_id] + ([media_id] if out else [])
        found.matches = {**found.matches, where: {**found.matches[where], "out": ids}}
    arrange.save(trip, change)
