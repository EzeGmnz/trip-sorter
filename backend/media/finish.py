"""Turns votes into folders: Album, Share/Feed, Share/Stories and Rejects."""
import csv
import json
import os
from collections import Counter
from datetime import datetime
from pathlib import Path

from PIL import Image

from . import analysis, choices, files, formats, helper, video
from .auth import UserError
from .models import Action, Media, Source, Vote

FEED, STORY = (1080, 1350), (1080, 1920)


def outcome(m, choice):
    """What the folders hold for a photo with this choice: share, album, reject or nothing."""
    if choice == Vote.REJECT:
        return choice if m.managed else ""
    return choice if choice in (Vote.SHARE, Vote.ALBUM) and not m.error else ""


def made_from(trip):
    """The choice, rotation and picked frame each photo had when the folders were made, or None when that isn't known."""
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


def save_jpeg(im, m, out, place, quality=93):
    out.parent.mkdir(parents=True, exist_ok=True)
    part = out.with_name(f".{out.name}.part")
    im.save(part, "JPEG", quality=quality, subsampling=0, icc_profile=files.srgb_profile(), exif=capture_exif(m, place))
    if m.taken_at and m.taken_at.year > 1970:
        os.utime(part, (m.taken_at.timestamp(),) * 2)
    if out.exists():
        part.unlink()
        raise FileExistsError(out)
    os.rename(part, out)


def share_video(m, out):
    """A copy without the location, at the original quality when it plays everywhere. HDR, log and editing formats get normal colors."""
    out.parent.mkdir(parents=True, exist_ok=True)
    part = out.with_name(f".{out.stem}.part.mov")
    part.unlink(missing_ok=True)
    try:
        if formats.shares(m.path):
            helper.run("video-share", m.path, part)
        else:
            video.convert(m.path, part, private=True)
        os.rename(part, out)
    finally:
        part.unlink(missing_ok=True)


def album_video(m, out):
    """A video that Google Photos can't take as it is, as one that it can."""
    out.parent.mkdir(parents=True, exist_ok=True)
    part = out.with_name(f".{out.stem}.part.mp4")
    part.unlink(missing_ok=True)
    try:
        video.convert(m.path, part, private=False, created=m.taken_at)
        os.utime(part, (m.taken_at.timestamp(),) * 2)
        os.rename(part, out)
    finally:
        part.unlink(missing_ok=True)


def upright(m):
    with analysis.open_full(m) as im:
        return files.rotated(files.to_srgb(im), m.orientation)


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


def output_names(trip, chosen):
    stems = Counter(Path(m.filename).stem.lower() for m in trip.media.filter(still=None))
    return {m.id: Path(m.filename).stem + (f"-{m.id}" if stems[Path(m.filename).stem.lower()] > 1 else "") for m in chosen}


def album_names(trip):
    """{name in Album without its ending: photo}, as it was when the folders were made."""
    action = trip.actions.filter(kind="finish", undone_at=None).order_by("-id").first()
    return {name: int(i) for i, name in action.details.get("names", {}).items()} if action else {}


def finish(trip, progress):
    votes = choices.decided(trip)

    def load():
        live = list(trip.media.select_related("source").exclude(state=Media.TRASHED))
        return live, [m for m in live if not m.still_id and votes.get(m.id) in (Vote.SHARE, Vote.ALBUM) and not m.error]

    live, chosen = load()
    if not chosen:
        raise UserError("Nothing is marked for the album yet")
    missing = [x.filename for m in chosen for x in ([m] if m.frame is None else [m, m.clip]) if not Path(x.path).exists()]
    if missing:
        raise UserError(f"{len(missing)} originals aren't available, starting with {missing[0]}. Reconnect the drive and try again.")
    # Start clean, so changed votes bring photos back from Rejects.
    undo_last(trip)
    live, chosen = load()
    names, base = output_names(trip, chosen), files.photo_dir(trip)
    album, feed, stories, review = base / "Album", base / "Share" / "Feed", base / "Share" / "Stories", base / "Review"
    action = Action.objects.create(trip=trip, kind="finish", details={
        "moves": [], "created": [], "names": {str(m.id): names[m.id] for m in chosen}, "used": {str(m.id): [outcome(m, votes.get(m.id)), m.orientation, m.frame] for m in live}})
    parts = dict(trip.parts.values_list("id", "name"))
    moves, created, rows, in_google, problems = action.details["moves"], action.details["created"], [], [], []

    def record(path):
        created.append({"path": str(path), "sha256": files.hash_file(path)})
        # Saved each time. A file that's forgotten in an interruption would look edited, and never be removed or updated.
        action.save()

    def make(path, write):
        """Write a file unless an edited version from an earlier finish is already there."""
        if not path.exists():
            write(path)
            record(path)
        return str(path)

    # A Live Photo's clip goes wherever its photo goes.
    rejected = [m for m in live if votes.get(m.still_id or m.id) == Vote.REJECT and m.managed]
    total = len(chosen) + len(rejected)
    try:
        for n, m in enumerate(chosen):
            progress(n, total, m.filename)
            share, name = votes[m.id] == Vote.SHARE, names[m.id]
            google = m.source.kind in (Source.TAKEOUT, Source.GOOGLE) and m.frame is None
            row = {"id": m.id, "file": m.filename, "kind": m.kind, "original": m.path, "orientation": m.orientation, "part": parts.get(m.part_id, ""),
                   "share": share, "album_file": "", "feed_file": "", "story_file": "", "note": ""}
            try:
                ext = formats.travels(m.path, m.kind)
                same = bool(ext) and (m.kind == Media.VIDEO or (m.orientation_source != "manual" and m.frame is None))
                image = None if m.kind == Media.VIDEO or (same and not share) else upright(m)
                if google and not share:
                    in_google.append(m.filename)
                    row["note"] = "Already in Google Photos"
                elif same:
                    row["album_file"] = make(album / (name + ext), lambda p: files.clone(m.path, p))
                elif m.kind == Media.VIDEO:
                    row["album_file"] = make(album / f"{name}.mp4", lambda p: album_video(m, p))
                else:
                    row["album_file"] = make(album / f"{name}.jpg", lambda p: save_jpeg(image, m, p, place=True))
                if share and m.kind == Media.VIDEO:
                    folder = stories if m.height > m.width else feed
                    row["story_file" if folder == stories else "feed_file"] = make(folder / f"{name}.mov", lambda p: share_video(m, p))
                    row["note"] = "Not cropped"
                elif share:
                    notes = []
                    for key, folder, size in (("feed_file", feed, FEED), ("story_file", stories, STORY)):
                        box, cut = crop_box(*image.size, size, m.faces or ([m.focus] if m.focus else []))
                        if cut:
                            notes.append(f"check {'feed' if key == 'feed_file' else 'story'} crop")
                        row[key] = make(folder / f"{name}.jpg", lambda p, box=box, size=size: save_jpeg(
                            image.resize(size, Image.Resampling.LANCZOS, box=box), m, p, place=False))
                    row["note"] = ", ".join(notes)
            except Exception as e:
                problems.append({"file": m.filename, "problem": str(e) or type(e).__name__})
                continue
            rows.append(row)
        for n, m in enumerate(rejected):
            progress(len(chosen) + n, total, m.filename)
            folder = files.rejects_dir(trip, m.kind)
            folder.mkdir(parents=True, exist_ok=True)
            entry = {"media": m.id, "files": []}
            moves.append(entry)
            for p in [m.path, *m.companions]:
                if Path(p).exists():
                    # Written down before it happens, so an interruption at any point can be undone.
                    target = str(files.free_path(folder, Path(p).name))
                    entry["files"].append([p, target])
                    action.save()
                    os.rename(p, target)
            moved = dict(entry["files"])
            m.path, m.companions, m.state = moved.get(m.path, m.path), [moved.get(c, c) for c in m.companions], Media.REJECTED
            m.save(update_fields=["path", "companions", "state"])
        write_lists(trip, review, rows, in_google, created, record)
    finally:
        action.save()
    trip.finished_at, trip.album_verified_at = datetime.now(), None
    trip.save(update_fields=["finished_at", "album_verified_at"])
    choices.touch(trip.id)
    progress(total, total, "")
    return {"album": sum(bool(r["album_file"]) for r in rows), "share": sum(r["share"] for r in rows), "rejected": sum(not m.still_id for m in rejected),
            "check_crop": sum("crop" in r["note"] and "check" in r["note"] for r in rows), "in_google": in_google,
            "problems": problems, "folder": str(base), "edit_list": str(review / "To edit.json")}


def write_lists(trip, review, rows, in_google, created, record):
    review.mkdir(parents=True, exist_ok=True)
    for f in ("To edit.json", "Picks.csv"):
        # Undoing already removed the app's own. One that's left was edited, so it stays under a new name.
        if (review / f).exists():
            os.rename(review / f, files.free_path(review, f))
    (review / "To edit.json").write_text(json.dumps({"trip": trip.name, "photos": [r for r in rows if r["share"]],
                                                     "already_in_google_photos": in_google}, indent=2, ensure_ascii=False))
    with open(review / "Picks.csv", "w", newline="") as f:
        out = csv.DictWriter(f, rows[0].keys()) if rows else None
        if out:
            out.writeheader()
            out.writerows(rows)
    record(review / "To edit.json")
    record(review / "Picks.csv")


def undo_last(trip):
    """Put rejects back and remove files the app made, keeping any that were edited since."""
    action = trip.actions.filter(kind="finish", undone_at=None).order_by("-id").first()
    if not action:
        return None
    kept = []
    for entry in action.details["moves"]:
        m = Media.objects.filter(id=entry["media"]).exclude(state=Media.TRASHED).first()
        if not m:
            continue
        back = {}
        for old, new in entry["files"]:
            if Path(new).exists():
                target = Path(old) if not Path(old).exists() else files.free_path(Path(old).parent, Path(old).name)
                target.parent.mkdir(parents=True, exist_ok=True)
                os.rename(new, target)
                back[new] = str(target)
        m.path, m.companions, m.state = back.get(m.path, m.path), [back.get(c, c) for c in m.companions], Media.ACTIVE
        m.save(update_fields=["path", "companions", "state"])
    for c in action.details["created"]:
        p = Path(c["path"])
        if p.exists():
            if files.hash_file(p) == c["sha256"]:
                p.unlink()
            else:
                kept.append(str(p))
    action.undone_at = datetime.now()
    action.save()
    trip.finished_at = trip.album_verified_at = None
    trip.save(update_fields=["finished_at", "album_verified_at"])
    choices.touch(trip.id)
    return {"kept_edited": kept}
