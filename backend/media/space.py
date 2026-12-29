"""Space used, and the only code that removes files. Each removal needs its own confirmations."""
import hashlib
import os
import shutil
from datetime import datetime
from pathlib import Path

from django.conf import settings
from django.core import signing
from django.db.models import Count, Q, Sum

from . import choices, files, finish, google, helper
from .auth import UserError
from .models import Media, Source, Vote

STEPS = 3
AT_ONCE = 20


def folder_size(path):
    """Total size of the files in a folder. Returns (bytes, count)."""
    size = count = 0
    try:
        with os.scandir(path) as entries:
            for e in entries:
                if e.is_dir(follow_symlinks=False):
                    s, c = folder_size(e.path)
                    size, count = size + s, count + c
                elif e.is_file(follow_symlinks=False):
                    size, count = size + e.stat(follow_symlinks=False).st_size, count + (not e.name.startswith("."))
    except FileNotFoundError:
        pass
    return size, count


def rejects(trip):
    """Rejected imports the owner still says no to. One that anybody rescued, or that only someone else rejected, must not go to the Trash."""
    no = choices.confirmed_rejects(trip)
    return trip.media.filter(Q(id__in=no) | Q(still__in=no), state=Media.REJECTED, managed=True)


def unconfirmed(trip):
    """Photos in Rejects that can't go to the Trash until the owner looks at them and says no too."""
    against = [i for i, c in choices.decided(trip).items() if c == Vote.REJECT]
    return trip.media.filter(id__in=against, state=Media.REJECTED, managed=True, still=None).exclude(id__in=rejects(trip).values("id"))


def usage(trip):
    photo, video = files.photo_dir(trip), files.video_dir(trip)
    disk = shutil.disk_usage(settings.WORKSPACE)
    media = trip.media.aggregate(linked=Sum("size", filter=Q(managed=False)))
    gone = rejects(trip).aggregate(count=Count("id", filter=Q(still=None)), size=Sum("size"))
    photos, title_pictures = finish.album_files(trip)
    return {
        "originals": folder_size(photo / "Originals")[0] + folder_size(video / "Video" / "Media")[0],
        "rejects": folder_size(photo / "Rejects")[0] + folder_size(video / "Rejects")[0],
        "album": folder_size(photo / "Album")[0], "album_files": len(photos), "titles": len(title_pictures), "share": folder_size(photo / "Share")[0],
        "previews": sum(folder_size(settings.CACHE_DIR / str(i))[0] for i in trip.media.values_list("id", flat=True)),
        "linked": media["linked"] or 0, "free": disk.free, "disk": disk.total, "rejected_count": gone["count"], "rejected_size": gone["size"] or 0, "rejected_unconfirmed": unconfirmed(trip).count(),
        "removable": removable(trip).count(), "locked": lock(trip) if trip.finished_at else "", "later": removable(trip).exclude(id__in=freeable(trip).values("id")).count(), "album_verified": bool(trip.album_verified_at),
    }


def trash_rejects(trip):
    """Move rejected imports to the Mac's Trash, where they can still be recovered."""
    ids, gone, problems = list(rejects(trip).values_list("id", flat=True)), 0, []
    # A few at a time, asking again just before, because someone may rescue one meanwhile.
    for i in range(0, len(ids), AT_ONCE):
        n, bad = trash_some(trip, [m for m in rejects(trip).filter(id__in=ids[i:i + AT_ONCE]) if Path(m.path).parent.name == "Rejects"])
        gone, problems = gone + n, problems + bad
    return {"trashed": gone, "problems": problems}


def trash_some(trip, items):
    gone, problems = 0, []
    # One that didn't move to Rejects is still used by another photo.
    owners = {p: m for m in items for p in [m.path, *m.companions] if Path(p).parent.name == "Rejects"}
    if not owners:
        return gone, problems
    for out in helper.stream("trash", lines=owners):
        if "error" in out:
            problems.append({"file": Path(out["key"]).name, "problem": out["error"]})
        elif out["trashed"] == owners[out["trashed"]].path:
            m = owners[out["trashed"]]
            m.state = Media.TRASHED
            m.save(update_fields=["state"])
            gone += not m.still_id
    choices.touch(trip.id, [m.id for m in items])
    return gone, problems


def removable(trip):
    """What's still on a card or camera as far as the app knows. `freeable` says what may go."""
    return trip.media.filter(source__kind__in=[Source.CARD, Source.CAMERA], managed=True, source_deleted_at=None)


def freeable(trip):
    """Without photos that were added after the last finish: nobody sorted them when Google confirmed the album. Rejects in the Trash were in an earlier one."""
    return removable(trip).filter(Q(id__in=map(int, finish.made_from(trip) or ())) | Q(state=Media.TRASHED))


def without_copy(trip):
    """Photos chosen for the album that have no file in Album, although they need one. Google confirms every file that is there, so it's missing these."""
    decided, there = choices.decided(trip), {files.same(p.stem) for p in finish.album_files(trip)[0]}
    have = {i for name, i in finish.album_names(trip).items() if files.same(name) in there}
    return [m for m in trip.media.select_related("source", "lut").defer("fingerprint").filter(still=None).exclude(state=Media.TRASHED)
            if decided.get(m.id) in choices.KEPT and m.id not in have and finish.copied(m, decided[m.id])]


def lock(trip):
    """Why nothing on a card or camera may be freed, whatever Google confirmed, or an empty string. The owner reads it."""
    again = "Finish again and upload the album, then the camera can be freed."
    if finish.made_from(trip) is None:
        return f"The app doesn't know which photos were there when the trip was finished. {again}"
    missing = without_copy(trip)
    if broken := [m for m in missing if m.error]:
        return f"{broken[0].filename} is chosen for the album but can't be opened, so Google Photos has no copy of it. The camera may have the only good one. Change its choice first."
    if missing:
        rest = f" and {len(missing) - 1:,} more" if len(missing) > 1 else ""
        return f"{missing[0].filename}{rest} {'are' if rest else 'is'} chosen for the album but not in Google Photos yet. {again}"
    if removable(trip).exists() and not freeable(trip).exists():
        return f"Everything left on the camera was added after the trip was finished. {again}"
    return ""


def unlocked(trip):
    """Raises UserError while the camera is locked. Reads everything again, because someone can change a choice while files are compared."""
    trip.refresh_from_db()
    if not trip.album_verified_at:
        raise UserError("Confirm the Google Photos album first")
    if reason := lock(trip):
        raise UserError(reason)


def camera_line(m):
    return f"{m.size}\t{m.origin}"


def on_mac(m):
    """A kept photo must still have its exact original on this Mac, as a file of its own. Rejects already in the Trash don't."""
    if m.state == Media.TRASHED:
        return True
    return files.own(m.path) and files.hash_file(m.path) == m.sha256


def apart(m, root):
    """Whether the card's file is a real one on that card, and the Mac's copy is another one somewhere else."""
    here, there = Path(m.path), Path(m.origin)
    try:
        return (not there.is_symlink() and there.resolve(strict=True).is_relative_to(root)
                and (m.state == Media.TRASHED or not here.resolve().is_relative_to(root) and not os.path.samefile(here, there)))
    except OSError:
        return False


def digest(ids):
    return hashlib.sha256(",".join(map(str, sorted(ids))).encode()).hexdigest()


def matches(source, items, tick):
    """The items whose card or camera file and Mac copy are both identical to what was imported."""
    good = []
    if source.kind == Source.CARD:
        root = Path(source.location).resolve()
        for m in items:
            tick(m)
            if apart(m, root) and files.hash_file(m.origin) == m.sha256 and on_mac(m):
                good.append(m)
        return good
    # A camera can use a name again, so several photos may have had the same one. Only the one that's there now matches.
    temp, by_key, found = settings.DATA_DIR / "check", {}, {}
    for m in items:
        by_key.setdefault(m.origin, []).append(m)
    shutil.rmtree(temp, ignore_errors=True)
    temp.mkdir(parents=True)
    try:
        for out in helper.stream("camera-check", source.location, temp, lines=map(camera_line, items)):
            named = by_key.get(out.get("key"))
            if not named:
                continue
            tick(named[0])
            if "path" in out:
                sha = files.hash_file(out["path"])
                found.setdefault(out["key"], []).append(next((m for m in named if m.sha256 == sha and on_mac(m)), None))
                Path(out["path"]).unlink(missing_ok=True)
            else:
                found.setdefault(out["key"], []).append(None)
    finally:
        shutil.rmtree(temp, ignore_errors=True)
    # The camera deletes by name, so with two files of one name, as on two cards, both would go.
    return [m for here in found.values() if len(here) == 1 for m in here if m]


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
    google.verify(trip)
    unlocked(trip)
    items = list(freeable(trip).select_related("source"))
    tick = ticker(progress, len(items))
    good = [m for source, mine in by_source(items) for m in matches(source, mine, tick)]
    ids = [m.id for m in good]
    return {"ids": ids, "skipped": len(items) - len(ids), "trashed": sum(m.state == Media.TRASHED for m in good), "bytes": sum(m.size for m in good), "token": sign(trip, ids, 0)}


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
    unlocked(trip)
    step = t["step"] + 1
    if step == STEPS and answer.strip() != trip.name:
        raise UserError(f"Type the trip name exactly: {trip.name}")
    if step < STEPS and answer != "yes":
        raise UserError("Not confirmed")
    return step, sign(trip, ids, step)


def erase(trip, ids, progress):
    """Delete checked files from the card or camera, comparing each with the Mac's copy once more first."""
    google.verify(trip)
    unlocked(trip)
    items, gone, problems = list(freeable(trip).filter(id__in=ids).select_related("source")), 0, []
    tick = ticker(progress, len(items))

    def mark(m):
        m.source_deleted_at = datetime.now()
        m.save(update_fields=["source_deleted_at"])

    for source, mine in by_source(items):
        good = matches(source, mine, tick)
        problems += [{"file": m.filename, "problem": "Didn't match the copy on this Mac, so it was left alone"} for m in mine if m not in good]
        # Comparing takes a while, so this is asked once more with nothing left to do but delete.
        try:
            unlocked(trip)
        except UserError as e:
            problems.append({"file": source.label, "problem": str(e)})
            break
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
            out = helper.run("camera-delete", source.location, lines=map(camera_line, good))[-1]
            for key in out["deleted"]:
                mark(by_key[key])
                gone += 1
            if out["problem"]:
                problems.append({"file": source.label, "problem": out["problem"]})
    return {"deleted": gone, "problems": problems}
