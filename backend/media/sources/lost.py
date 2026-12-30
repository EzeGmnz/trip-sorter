"""What a phone left out when it handed over a photo, judged by the file that arrived.

Browsers and AirDrop may convert a photo, drop where it was taken, or keep the video of a Live Photo to themselves, and none of them says so.

Good to know:
- iPhones do it over USB unless `mediaPresentation` asks for originals, and in Safari unless the person changes the picker's options. This can only judge
  by the file, so "came as JPEG" is a maybe.
"""
from pathlib import Path

from .. import files, formats
from ..models import Media

APPLE = ("iPhone", "iPad")


def left_out(path, any_phone=False):
    """Some of "format" (perhaps converted to JPEG), "clip" (the video of a Live Photo) and "place". A camera without GPS leaves nothing out."""
    if files.kind_of(Path(path).name) != "photo":
        return []
    try:
        exif, jpeg = files.read_exif(path), formats.what(path) == "jpeg"
    except Exception:
        return []
    apple = exif.get("camera", "").startswith(APPLE)
    return [what for what, gone in (
        # An iPhone set to "Most Compatible" takes JPEGs itself, so this is only a maybe.
        ("format", apple and jpeg),
        ("clip", bool(exif.get("live_id"))),
        ("place", "latitude" not in exif and (apple or any_phone and exif.get("camera")))) if gone]


def has_clip(trip, name):
    """Whether the video of a Live Photo came as a file of its own. An iPhone gives both the same name."""
    return trip.media.filter(kind=Media.VIDEO, filename__istartswith=f"{Path(name).stem}.").exists()


def summary(trip, media, any_phone=False):
    """How many photos are missing each thing, without the things that none is."""
    found = [what for m in media for what in left_out(m.path, any_phone) if what != "clip" or not has_clip(trip, m.filename)]
    return {what: found.count(what) for what in dict.fromkeys(found)}
