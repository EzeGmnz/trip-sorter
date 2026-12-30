"""Shows an original in the Finder, or opens a copy of a photo in Lightroom or Photoshop for the owner to edit there.

Good to know:
- Neither ever gets an original. Lightroom writes its notes inside a JPEG, and Photoshop saves over what it opened. A copy is made like an import, in `Photos/Edited RAW`
  of the trip, where the owner's guide for photos keeps them. The next time the same copy opens, with what was done to it, and it's never replaced.
- The app doesn't use what's edited there by itself. A JPEG that's saved over the photo's file in `Album` is kept from then on (`finish.py`).
- Lightroom opens a file in "Local", without importing it, but only from a folder inside the owner's home folder. In any other it says that the folder isn't supported.
- A RAW of a camera that doesn't know which side was up gets a note about that next to its copy, or it would open on its side.
- `adobe.py` closes a Photoshop that it opened after a while, also with a RAW still in Camera Raw, which doesn't count as open. So it forgets that it did.
"""
import os
import threading
from pathlib import Path

from . import adobe, away, files, formats, system
from .auth import UserError
from .models import Media

APPS = {"lightroom": "Lightroom", "photoshop": "Photoshop"}
FOLDER = Path("Photos", "Edited RAW")
NOTE = ('<x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#"><rdf:Description rdf:about="" '
        'xmlns:tiff="http://ns.adobe.com/tiff/1.0/" tiff:Orientation="{}"/></rdf:RDF></x:xmpmeta>\n')
COPYING = threading.Lock()


def open_in(m, app):
    """Returns the path of the copy that opened, or nothing when it's only shown."""
    away.needed(m)
    if app == "files":
        if not os.path.exists(m.path):
            raise UserError(f"{m.filename} isn't where it was. If it's on a drive, connect it and try again.")
        system.reveal(m.path)
        return None
    if app not in APPS:
        raise UserError("Unknown app")
    if m.kind != Media.PHOTO:
        raise UserError("Only photos can be edited there")
    with COPYING:
        copy = working_copy(m)
    if app == "photoshop":
        adobe.leave_open()
    system.edit(app, copy)
    return copy


def working_copy(m):
    folder = files.photo_dir(m.trip) / FOLDER
    copy = folder / called(m)
    if copy.is_file():
        return copy
    try:
        folder.mkdir(parents=True, exist_ok=True)
        # The copy is only there once everything that belongs to it is.
        raw = formats.is_raw(m.path)
        note = next((c for c in m.companions if c.lower().endswith(".xmp") and os.path.isfile(c)), None) if raw else None
        if note:
            bring(note, copy.with_suffix(".xmp"))
        elif raw and m.orientation != files.read_exif(m.path).get("orientation", 1):
            put(copy.with_suffix(".xmp"), lambda part: part.write_text(NOTE.format(m.orientation)))
        bring(m.path, copy, m.sha256)
    except OSError as e:
        raise UserError(f"{m.filename} couldn't be copied. {formats.why(e) or e.strerror or e}") from None
    return copy


def called(m):
    """A name of its own in that folder, which stays the same when more photos come."""
    first = m.trip.media.filter(filename__iexact=m.filename, kind=Media.PHOTO).order_by("id").values_list("id", flat=True).first()
    name = Path(m.filename)
    return m.filename if first == m.id else f"{name.stem[:240]}-{m.id}{name.suffix}"


def bring(source, path, sha256=None):
    def copy(part):
        files.clone(source, part)
        if files.hash_file(part) != (sha256 or files.hash_file(source)):
            raise UserError(f"{Path(source).name} isn't the file that was imported anymore, so it wasn't copied" if sha256 else f"{Path(source).name} couldn't be copied")
    put(path, copy)


def put(path, make):
    """Make a file under a hidden name first, and never replace one that's there."""
    part = path.with_name(f".{path.name}.part")
    try:
        part.unlink(missing_ok=True)
        make(part)
        if not os.path.lexists(path):
            files.give_name(part, path)
    except FileExistsError:
        pass
    finally:
        part.unlink(missing_ok=True)
