"""Which files in a folder belong together. A name is never enough to hide a photo: a camera can use one again."""
from collections import defaultdict
from pathlib import Path

from . import files, formats

# A RAW's other half, as the camera saved it in the same press.
READY = {".jpg", ".jpeg", ".heic", ".heif", ".hif"}


def stem(p):
    """The name it shares with its photo. Some apps write IMG_1.NEF.xmp and others IMG_1.xmp."""
    return files.same(Path(p.stem if formats.ending(p) in formats.SIDECARS and formats.kind_of(p.stem) else p.name).stem)


def same_shot(raw, ready):
    """Whether both were taken in the same second with the same camera, by what's in them."""
    try:
        a, b = files.read_exif(raw), files.read_exif(ready)
    except Exception:
        return False
    return bool(a.get("taken_at")) and a["taken_at"].replace(microsecond=0) == (b.get("taken_at") or a["taken_at"].min).replace(microsecond=0) and a["camera"] == b["camera"]


def together(paths, same_shot=same_shot):
    """(file, the files that belong to it) for each file. A RAW and the JPEG or HEIC of the same shot count as one photo, and notes on edits go with their photo.
    `same_shot` tells, for files that aren't here to look at."""
    sets = defaultdict(list)
    for p in paths:
        sets[p.parent, stem(p)].append(p)
    for near in sets.values():
        raws = [p for p in near if formats.ending(p) in formats.RAW]
        ready = {r: [p for p in near if formats.ending(p) in READY and same_shot(r, p)] for r in raws}
        hidden = {p for ps in ready.values() for p in ps}
        media = [p for p in near if formats.kind_of(p.name) and p not in hidden]
        notes = [p for p in near if formats.ending(p) in formats.SIDECARS] if media else []
        photos = [p for p in media if formats.kind_of(p.name) == "photo"]
        for p in near:
            if p in hidden or p in notes:
                continue
            # A Live Photo's edits are about the photo, not its clip.
            mine = notes if p in (raws or photos or media) else []
            yield p, [n for n in mine if formats.ending(n) == ".xmp"] + ready.get(p, []) + [n for n in mine if formats.ending(n) == ".aae"]
