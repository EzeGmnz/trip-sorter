"""Space used, and the only code that removes files. Each removal needs its own confirmations."""
import hashlib
import os
import shutil
from datetime import datetime
from pathlib import Path

from django.conf import settings
from django.core import signing

from . import files, helper
from .auth import UserError
from .models import Media, Source

STEPS = 3


def folder_size(path):
    return sum(p.stat().st_size for p in Path(path).rglob("*") if p.is_file() and not p.is_symlink()) if Path(path).exists() else 0


def usage(trip):
    photo, video = files.photo_dir(trip), files.video_dir(trip)
    disk = shutil.disk_usage(settings.WORKSPACE)
    return {
        "originals": folder_size(photo / "Originals") + folder_size(video / "Video" / "Media"),
        "rejects": folder_size(photo / "Rejects") + folder_size(video / "Rejects"),
        "album": folder_size(photo / "Album"), "share": folder_size(photo / "Share"),
        "previews": sum(folder_size(settings.CACHE_DIR / str(i)) for i in trip.media.values_list("id", flat=True)),
        "linked": sum(trip.media.filter(managed=False).values_list("size", flat=True)),
        "free": disk.free, "disk": disk.total,
        "rejected_count": trip.media.filter(state=Media.REJECTED, managed=True).count(),
        "removable": removable(trip).count(), "album_verified": bool(trip.album_verified_at),
    }


def trash_rejects(trip):
    """Move rejected imports to the Mac's Trash, where they can still be recovered."""
    gone, problems = 0, []
    items = [m for m in trip.media.filter(state=Media.REJECTED, managed=True) if Path(m.path).parent.name == "Rejects"]
    owners = {p: m for m in items for p in [m.path, *m.companions]}
    for out in helper.stream("trash", lines=owners):
        if "error" in out:
            problems.append({"file": Path(out["key"]).name, "problem": out["error"]})
        elif out["trashed"] == owners[out["trashed"]].path:
            m = owners[out["trashed"]]
            m.state = Media.TRASHED
            m.save()
            gone += 1
    return {"trashed": gone, "problems": problems}


def removable(trip):
    return trip.media.filter(source__kind__in=[Source.CARD, Source.CAMERA], managed=True, source_deleted_at=None)


def on_mac(m):
    """A kept photo must still have its exact original on this Mac."""
    if m.state == Media.TRASHED:
        return True
    return Path(m.path).exists() and files.hash_file(m.path) == m.sha256


def digest(ids):
    return hashlib.sha256(",".join(map(str, sorted(ids))).encode()).hexdigest()


def matches(source, items, tick):
    """The items whose card or camera file and Mac copy are both identical to what was imported."""
    good = []
    if source.kind == Source.CARD:
        root = Path(source.location).resolve()
        for m in items:
            tick(m)
            p = Path(m.origin)
            if p.exists() and p.resolve().is_relative_to(root) and files.hash_file(p) == m.sha256 and on_mac(m):
                good.append(m)
        return good
    temp, by_key = settings.DATA_DIR / "check", {m.origin: m for m in items}
    shutil.rmtree(temp, ignore_errors=True)
    temp.mkdir(parents=True)
    try:
        for out in helper.stream("camera-check", source.location, temp, lines=by_key):
            m = by_key.get(out.get("key"))
            if not m:
                continue
            tick(m)
            if "path" in out:
                if files.hash_file(out["path"]) == m.sha256 and on_mac(m):
                    good.append(m)
                Path(out["path"]).unlink(missing_ok=True)
    finally:
        shutil.rmtree(temp, ignore_errors=True)
    return good


def by_source(items):
    out = {}
    for m in items:
        out.setdefault(m.source, []).append(m)
    return out.items()


def ticker(progress, total):
    seen = 0

    def tick(m):
        nonlocal seen
        progress(seen, total, m.filename)
        seen += 1
    return tick


def check(trip, progress):
    """Compare every camera file with the Mac's copy, byte for byte. Deletes nothing."""
    if not trip.album_verified_at:
        raise UserError("Confirm the Google Photos album first")
    items = list(removable(trip).select_related("source"))
    tick = ticker(progress, len(items))
    good = [m for source, mine in by_source(items) for m in matches(source, mine, tick)]
    ids = [m.id for m in good]
    return {"ids": ids, "skipped": len(items) - len(ids), "bytes": sum(m.size for m in good), "token": sign(trip, ids, 0)}


def sign(trip, ids, step):
    return signing.dumps({"trip": trip.id, "files": digest(ids), "step": step}, salt="cleanup")


def confirm(trip, ids, token, answer):
    """Three separate confirmations, each only valid after the one before it, for 15 minutes."""
    try:
        t = signing.loads(token, salt="cleanup", max_age=900)
    except signing.BadSignature:
        raise UserError("That check has expired. Run it again.")
    if t["trip"] != trip.id or t["files"] != digest(ids) or not trip.album_verified_at:
        raise UserError("The list changed since the check. Run it again.")
    step = t["step"] + 1
    if step == STEPS and answer.strip() != trip.name:
        raise UserError(f"Type the trip name exactly: {trip.name}")
    if step < STEPS and answer != "yes":
        raise UserError("Not confirmed")
    return step, sign(trip, ids, step)


def erase(trip, ids, progress):
    """Delete checked files from the card or camera, comparing each with the Mac's copy once more first."""
    if not trip.album_verified_at:
        raise UserError("Confirm the Google Photos album first")
    items, gone, problems = list(removable(trip).filter(id__in=ids).select_related("source")), 0, []
    tick = ticker(progress, len(items))

    def mark(m):
        m.source_deleted_at = datetime.now()
        m.save()

    for source, mine in by_source(items):
        good = matches(source, mine, tick)
        problems += [{"file": m.filename, "problem": "Didn't match the copy on this Mac, so it was left alone"} for m in mine if m not in good]
        if source.kind == Source.CARD:
            for m in good:
                try:
                    os.remove(m.origin)
                except OSError as e:
                    problems.append({"file": m.filename, "problem": str(e)})
                else:
                    mark(m)
                    gone += 1
        elif good:
            by_key = {m.origin: m for m in good}
            out = helper.run("camera-delete", source.location, lines=by_key)[-1]
            for key in out["deleted"]:
                mark(by_key[key])
                gone += 1
            if out["problem"]:
                problems.append({"file": source.label, "problem": out["problem"]})
    return {"deleted": gone, "problems": problems}
