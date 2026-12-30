"""Puts Lightroom presets on RAW photos, by asking Photoshop on this Mac to develop a copy of each. `preset.py` writes the notes that tell it how.

Adobe has to do it, because a preset only says what its sliders are set to, and only Adobe's programs know what those do.

Good to know:
- An original is never opened by Photoshop, and nothing is written next to it. It gets a clone in a folder of the app that nobody else uses, compared with
  what was imported. Edits that Lightroom keeps next to an original aren't used: a preset starts from the photo as the camera made it.
- It takes 2 to 3 s for each photo of 24 megapixels, at any size, and about 10 more when Photoshop has to start. So it's always made at full size: what's
  tried on is what comes out. Only one at a time, across the server and the worker.
- Each photo keeps a screen-size picture for each preset (`adobe-*.jpg`, like its other previews) and a note of whether somebody is in it. The one at full
  size is only there from before a finish until it's done, about 12 MB each. A finish that's interrupted finds them again.
- What Adobe makes lies exactly over the app's own picture, so a strength mixes the two. A preset that corrects the lens moves the corners by some 30
  pixels, and would show edges twice there. Those are all or nothing (`LENS`).
- What Photoshop makes lies the way the sensor does, whatever way the photo was held, and is turned after. So compare its shape with `width` and `height` as they are.
- It was only tried with Nikon's files. The start of an .acr names the kind of RAW, so others need a try before `RAW` gets longer.
- Someone may be working in Photoshop. With anything open there, the app leaves it alone and says so. It only closes a Photoshop that it opened itself, once
  nobody has used it for a while.
- Never let a photo pass without its preset unnoticed. When Photoshop can't be used, `UserError` says why, and finishing stops before it changes a folder.
"""
import fcntl
import hashlib
import json
import os
import shutil
import tempfile
import time
from contextlib import contextmanager
from functools import lru_cache
from pathlib import Path

import numpy as np
from django.conf import settings
from PIL import Image

from . import analysis, away, files, formats, helper, preset, system
from .auth import UserError

# Goes up when the same preset on the same photo comes out differently.
VERSION = 1
# In `Lut.takes`: a preset, and one that corrects the lens.
PRESET, LENS = "adobe", "adobelens"
KINDS = (PRESET, LENS)
RAW = {".nef", ".nrw"}
# As large as the app's other previews.
VIEW = 2048
# A thing in front is a person when at least this much of it is, and less than this share of a photo is nobody.
MOSTLY, SOMEBODY = .45, .002
# How long Photoshop stays open after the last photo, in seconds.
REST = 600
SCRIPT = """app.displayDialogs = DialogModes.NO;
(function () {
  if (app.documents.length) return "BUSY";
  var how = new CameraRAWOpenOptions(), jpeg = new JPEGSaveOptions();
  how.settings = CameraRAWSettingsType.SELECTEDIMAGE; how.colorSpace = ColorSpaceType.SRGB; how.bitsPerChannel = BitsPerChannelType.EIGHT; how.size = CameraRAWSize.MAXIMUM;
  jpeg.quality = 12; jpeg.embedColorProfile = true;
  var photo = app.open(new File(%s), how);
  try { photo.saveAs(new File(%s), jpeg, true); } finally { photo.close(SaveOptions.DONOTSAVECHANGES); }
  return "DONE";
})();"""


class NotYet(UserError):
    """Photoshop hasn't made this one."""


def home():
    return settings.DATA_DIR / "adobe"


@contextmanager
def alone():
    """Photoshop does one thing at a time, for the server and the worker."""
    home().mkdir(parents=True, exist_ok=True)
    with open(home() / "lock", "w") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        yield


@lru_cache(32)
def preset_of(path, sha256):
    data = Path(path).read_bytes()
    if hashlib.sha256(data).hexdigest() != sha256:
        raise ValueError("changed")
    return preset.read(data)


def kind_of(found):
    """What goes in `Lut.takes`."""
    s = found.settings
    return LENS if s.get("LensProfileEnable", "0") != "0" or any(k.startswith(("Perspective", "LensManualDistortion")) and preset.is_number(v) and float(v) not in (0, 100) for k, v in s.items()) else PRESET


# What there is of a photo

def paths(m, lut):
    """(the picture for a screen, the one at full size, the note about it). They're for one rotation, because it decides where up is."""
    name = f"adobe-{VERSION}-{lut.sha256[:16]}-{m.orientation}"
    return tuple(analysis.folder(m.id) / f"{name}{end}" for end in (".jpg", "-full.jpg", ".json"))


def about(m, lut):
    """{"person": whether somebody is in it, or None if the preset doesn't ask, "plain": whether the preset did nothing for that reason}, or None if it isn't made."""
    try:
        return json.loads(paths(m, lut)[2].read_text())
    except (OSError, ValueError):
        return None


def is_made(m, lut, full):
    view, whole, _ = paths(m, lut)
    found = about(m, lut)
    return bool(found) and (found["plain"] or view.exists() and (not full or whole.exists()))


def forget(lut):
    for p in settings.CACHE_DIR.glob(f"*/adobe-*-{lut.sha256[:16]}-*"):
        p.unlink(missing_ok=True)


def tidy(media):
    """The ones at full size aren't needed after a finish."""
    for m in media:
        for p in analysis.folder(m.id).glob("adobe-*-full.jpg"):
            p.unlink(missing_ok=True)


# Making it

def develop(m, lut, look, full=False):
    """Have Photoshop put a preset on a photo, unless it did before. `look` is what `preset_of` gives. Returns what `about` does."""
    if is_made(m, lut, full):
        return about(m, lut)
    away.needed(m)
    with alone():
        if is_made(m, lut, full):
            return about(m, lut)
        # Nobody else is here now, so whatever is left is from an interruption.
        for old in home().glob("photo-*"):
            shutil.rmtree(old, ignore_errors=True)
        with tempfile.TemporaryDirectory(prefix="photo-", dir=home()) as d:
            return in_photoshop(m, lut, look, full, Path(d))


def in_photoshop(m, lut, look, full, work):
    view, whole, note = paths(m, lut)
    person = find_person(m, work) if look.finds else None
    said = {"person": person is not None if look.finds else None, "plain": look.finds and person is None and not look.rest}
    if not said["plain"]:
        copy, out = work / f"photo{formats.ending(m.path)}", work / "made.jpg"
        try:
            files.clone(m.path, copy)
        except OSError:
            raise UserError(f"{m.filename} can't be read. If it's on a drive, connect it and try again.") from None
        if files.hash_file(copy) != m.sha256:
            raise UserError(f"{m.filename} isn't the file that was imported anymore, so no preset can go on it")
        xmp, acr = preset.notes(look, m.orientation, person)
        copy.with_suffix(".xmp").write_bytes(xmp)
        if acr:
            copy.with_suffix(".acr").write_bytes(acr)
        ask(SCRIPT % (json.dumps(str(copy)), json.dumps(str(out))))
        try:
            with Image.open(out) as im:
                # Both lie the way the sensor does. It's only turned after this.
                if abs(im.width / im.height - m.width / m.height) > .01:
                    raise UserError(f"Photoshop gave {m.filename} back in another shape, so it isn't used")
                small = files.rotated(files.shrunk(files.to_srgb(im), VIEW), m.orientation)
        except OSError:
            raise UserError(f"Photoshop didn't make a picture of {m.filename}. Try again.") from None
        analysis.save_whole(small, view, 88)
        if full:
            os.replace(out, whole)
    # Last, because it says that the others are there.
    part = work / "note.json"
    part.write_text(json.dumps(said))
    note.parent.mkdir(parents=True, exist_ok=True)
    os.replace(part, note)
    return said


def ask(script):
    ours, before = home() / "opened", system.photoshop_runs()
    try:
        answer = system.photoshop(script)
    finally:
        now = system.photoshop_runs()
        if now and not before:
            ours.write_text(str(now))
        elif ours.exists():
            ours.touch()
    if answer == "BUSY":
        raise UserError("Something is open in Photoshop. Save and close it there, then try again.")
    if answer != "DONE":
        raise UserError(f"Photoshop gave an answer the app doesn't know: {answer[:200]}")


def rest():
    """Close Photoshop if this app opened it and nobody has used it for a while."""
    ours = home() / "opened"
    if not ours.exists() or time.time() - ours.stat().st_mtime < REST:
        return
    with alone():
        if (found := ours.read_text()).isdigit() and system.photoshop_runs() == int(found):
            system.close_photoshop()
        ours.unlink(missing_ok=True)


def leave_open():
    """The owner is going to use Photoshop, so it isn't this app's to close anymore."""
    (home() / "opened").unlink(missing_ok=True)


def find_person(m, work):
    """The people in a photo as a mask the way the sensor lies, or None when nobody is in it."""
    source, found = analysis.whole_view(m), work / "found"
    found.mkdir()
    things = helper.run("person", source, found)[0]["things"]
    if things < 0:
        return None
    with Image.open(source) as im:
        size = im.size

    def opened(name):
        with Image.open(found / name) as im:
            return np.asarray(im.convert("L").resize(size, Image.Resampling.BILINEAR), np.float32) / 255
    people = opened("people.png")
    # Things have far cleaner edges than the picture of all people, but they can also be a camel.
    use = [a for a in (opened(f"thing{i}.png") for i in range(things)) if (a * people).sum() / max(1, a.sum()) > MOSTLY]
    mask = np.clip(sum(use), 0, 1) if use else people
    if (mask > .5).mean() < SOMEBODY:
        return None
    im = files.unrotated(Image.fromarray((mask * 255).astype(np.uint8)), m.orientation)
    scale = preset.MASK / max(im.size)
    a = np.asarray(im.resize([round(side * scale) for side in im.size], Image.Resampling.LANCZOS), np.float32)
    # As tight as Lightroom's own.
    return (np.clip((a - 90) / 130, 0, 1) * 255).astype(np.uint8)


# Using it

def picture(m, lut, full=False):
    """What Photoshop made, upright and in normal colors, or None when the preset left the photo as it was. It has to be there already."""
    if not is_made(m, lut, full):
        raise NotYet(f"{m.filename} doesn't have {lut.name} yet. Finish again")
    if about(m, lut)["plain"]:
        return None
    view, whole, _ = paths(m, lut)
    with Image.open(whole if full else view) as im:
        im.load()
        return im


def on_photo(im, m, lut, strength, full):
    """An upright photo with a preset. `full` is for the one at full size."""
    made = picture(m, lut, full)
    if made is None:
        return im
    if full:
        made = files.rotated(files.shrunk(files.to_srgb(made), max(im.size)), m.orientation)
    made = made.convert("RGB")
    if made.size != im.size:
        made = made.resize(im.size, Image.Resampling.LANCZOS)
    return made if strength == 100 else Image.blend(im, made, strength / 100)
