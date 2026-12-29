"""Space used, and the only code that removes files. Each removal needs its own confirmations."""
import hashlib
import os
import shutil
from datetime import datetime
from pathlib import Path

from django.conf import settings
from django.core import signing
from django.db import transaction
from django.db.models import Count, Q, Sum

from . import away, choices, files, finish, google, helper
from .auth import UserError
from .inuse import InUse
from .models import Action, Media, Source, Trip, Vote

STEPS = 3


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
        "removable": removable(trip).exclude(state=Media.TRASHED).count(), "locked": lock(trip) if trip.finished_at else "", "later": removable(trip).exclude(state=Media.TRASHED).exclude(id__in=freeable(trip).values("id")).count(),
        "only_there": only_there(trip).count(), "rejects_there": rejects(trip).filter(id__in=removable(trip).values("id"), still=None).count(), "album_verified": bool(trip.album_verified_at),
    }


def trash_rejects(trip):
    """Move rejected imports to the Mac's Trash, where they can still be recovered. One photo at a time, so a choice made meanwhile always counts."""
    finish.on_its_own(trip)
    problems = recover(trip)
    # Nothing is imported while this runs, so what other trips use stays the same.
    gone, sums, users = 0, companion_sums(trip), InUse()
    # Compiling it takes a while, and nobody can vote while a photo moves.
    helper.build()
    for m in rejects(trip).order_by("id"):
        if Path(m.path).parent.name != "Rejects":
            # One that didn't move to Rejects is still used by another photo.
            continue
        try:
            why = trash_one(trip, m, sums, users)
        except UserError as e:
            # It would fail for the others too.
            if not gone:
                raise
            problems.append({"file": m.filename, "problem": str(e)})
            break
        gone += not why and not m.still_id
        problems += [{"file": m.filename, "problem": why}] if why else []
    return {"trashed": gone, "problems": problems}


def companion_sums(trip):
    """What was in the files next to each photo when they moved to Rejects. A finish from before this was noted says nothing."""
    last = finish.finishes(trip).filter(undone_at=None).first()
    return {p: sha for e in (last.details["moves"] if last else []) for p, sha in e.get("sums", {}).items()}


def trash_one(trip, m, sums, users):
    """Move one photo and the files next to it to the Trash. Returns why not, or an empty string."""
    paths = [p for p in [m.path, *m.companions] if Path(p).parent.name == "Rejects" and (p == m.path or os.path.lexists(p))]
    # Reading them takes a while, so that's done before anybody has to wait.
    before = {}
    for p in paths:
        if names := users.elsewhere(p, trip, m.id):
            return f"{names} uses {Path(p).name} where it is, so it stays in Rejects"
        if not files.own(p):
            return f"{Path(p).name} isn't in Rejects anymore, so nothing was moved"
        if p != m.path and p not in sums:
            return f"The app doesn't know if {Path(p).name} is still the file it put there. Finish again, then try once more"
        before[p] = look_of(os.lstat(p))
        if files.hash_file(p) != sums.get(p, m.sha256):
            return f"{Path(p).name} is another file now, so it stays in Rejects"
    # Written down before anything moves. `recover` finishes it if the app closes in between.
    action = Action.objects.create(trip=trip, kind="trash", details={"media": m.id, "files": paths, "done": False})
    try:
        # Every vote and every change in how the trip is reviewed waits for this, or comes first and is seen here.
        with transaction.atomic():
            why, moved = move_to_trash(trip, m, paths, before)
            action.details.update(done=True, to=moved)
            action.save()
    except UserError:
        recover(trip)
        raise
    return why


def still_no(trip, m):
    trip.refresh_from_db(fields=["mode"])
    return rejects(trip).filter(id=m.id, path=m.path).exists()


def move_to_trash(trip, m, paths, before):
    if not still_no(trip, m):
        return "It was chosen again meanwhile, so it stays", {}
    if any(not files.own(p) or look_of(os.lstat(p)) != before[p] for p in paths):
        return "It changed just now, so it stays", {}
    moved, why = {}, ""
    for out in helper.stream("trash", lines=paths):
        if "error" in out:
            why = why or out["error"]
        else:
            moved[out["trashed"]] = out.get("to", "")
    if m.path not in moved:
        return why or "It couldn't be moved to the Trash", moved
    if not still_no(trip, m):
        put_back(moved)
        return "It was chosen again meanwhile. If it isn't in Rejects, put it back from the Trash", moved
    Media.objects.filter(id=m.id).update(state=Media.TRASHED)
    choices.touch(trip.id, [m.id])
    return why, moved


def put_back(moved):
    for path, to in moved.items():
        if to and os.path.exists(to):
            try:
                files.give_name(to, path)
            except FileExistsError:
                pass


def recover(trip):
    """Settle what was on its way to the Trash when the app closed. Says what the owner has to know."""
    problems = []
    for action in trip.actions.filter(kind="trash", details__done=False).order_by("id"):
        with transaction.atomic():
            m = trip.media.filter(id=action.details["media"]).first()
            if m and m.state == Media.REJECTED and m.path in action.details["files"] and not os.path.lexists(m.path):
                if still_no(trip, m):
                    Media.objects.filter(id=m.id).update(state=Media.TRASHED)
                    choices.touch(trip.id, [m.id])
                else:
                    problems.append({"file": m.filename, "problem": "It went to the Trash just before the app closed, and was chosen since. Put it back from there into Rejects"})
                    continue
            action.details["done"] = True
            action.save()
    return problems


def removable(trip):
    """What's still on a card or camera as far as the app knows. `freeable` says what may go."""
    return trip.media.filter(source__kind__in=[Source.CARD, Source.CAMERA], managed=True, source_deleted_at=None)


def freeable(trip):
    """Without photos that were added after the last finish, because nobody sorted them when Google confirmed the album, and without rejects that went
    to the Trash: this Mac has no copy of those anymore."""
    return removable(trip).filter(id__in=map(int, finish.made_from(trip) or ())).exclude(state=Media.TRASHED)


def only_there(trip):
    """Rejects in the Trash whose file is still on the camera or card. They stay there."""
    return removable(trip).filter(state=Media.TRASHED)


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
    if rows := trip.away.filter(gone=True):
        return f"This Mac's copies are {away.where(rows)} The camera is only freed after comparing it with them here."
    missing = without_copy(trip)
    if broken := [m for m in missing if m.error]:
        return f"{broken[0].filename} is chosen for the album but can't be opened, so Google Photos has no copy of it. The camera may have the only good one. Change its choice first."
    if missing:
        rest = f" and {len(missing) - 1:,} more" if len(missing) > 1 else ""
        return f"{missing[0].filename}{rest} {'are' if rest else 'is'} chosen for the album but not in Google Photos yet. {again}"
    if removable(trip).exclude(state=Media.TRASHED).exists() and not freeable(trip).exists():
        return f"Everything left on the camera was added after the trip was finished. {again}"
    return ""


def unlocked(trip):
    """Raises UserError while the camera is locked. Reads everything again, because someone can change a choice while files are compared."""
    trip.refresh_from_db()
    finish.on_its_own(trip)
    if not trip.album_verified_at:
        raise UserError("Confirm the Google Photos album first")
    if reason := lock(trip):
        raise UserError(reason)


def camera_line(m):
    return f"{m.size}\t{m.origin}"


def on_mac(m):
    """Whether the exact original is on this Mac now, as a file of its own. What went to the Trash can be gone at any moment, so it doesn't count."""
    return files.own(m.path) and files.hash_file(m.path) == m.sha256


def apart(m, root):
    """Whether the card's file is a real one on that card, and the Mac's copy is another one somewhere else."""
    here, there = Path(m.path), Path(m.origin)
    try:
        return (not there.is_symlink() and there.resolve(strict=True).is_relative_to(root)
                and not here.resolve().is_relative_to(root) and not os.path.samefile(here, there))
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
    unlocked(trip)
    step = t["step"] + 1
    if step == STEPS and answer.strip() != trip.name:
        raise UserError(f"Type the trip name exactly: {trip.name}")
    if step < STEPS and answer != "yes":
        raise UserError("Not confirmed")
    return step, sign(trip, ids, step)


def look_of(st):
    """What tells one file from another, and whether it was written to."""
    return st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns


def remove_from_card(m, root, disk):
    """Delete one file from the card, compared once more while it's held open. Returns why not, or an empty string.

    The folder and the file stay open from comparing to deleting, so another file, card or folder with that name is never taken for this one.
    """
    changed = "It changed while it was being compared, so it was left alone"
    if not apart(m, root):
        return "It isn't on the card anymore, or the Mac's copy isn't a file of its own"
    there = Path(m.origin)
    folder = os.open(there.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        with open(os.open(there.name, os.O_RDONLY | os.O_NOFOLLOW, dir_fd=folder), "rb") as f:
            before = look_of(os.fstat(f.fileno()))
            if before[0] != disk:
                return "Another card is there now"
            if files.hash_open(f) != m.sha256 or not on_mac(m):
                return "Didn't match the copy on this Mac, so it was left alone"
            now = [look_of(os.fstat(f.fileno())), look_of(os.stat(there.name, dir_fd=folder, follow_symlinks=False)), look_of(os.lstat(there))]
            if now != [before] * 3 or os.stat(root).st_dev != disk:
                return changed
            os.remove(there.name, dir_fd=folder)
    finally:
        os.close(folder)
    return ""


def erase(trip, ids, progress):
    """Delete checked files from the card or camera, comparing each with the Mac's copy once more first."""
    google.verify(trip)
    items, gone, problems, known = [], 0, [], None

    def allowed():
        """Someone can change a choice at any moment, so this is asked before every single file. It only takes long when something did change."""
        nonlocal known
        now = Trip.objects.values_list("revision", "mode", "album_verified_at").get(id=trip.id)
        if now != known:
            unlocked(trip)
            known = now

    def mark(m):
        nonlocal gone
        m.source_deleted_at = datetime.now()
        m.save(update_fields=["source_deleted_at"])
        gone += 1

    def left(m, why):
        problems.append({"file": m.filename, "problem": why})

    allowed()
    items = list(freeable(trip).filter(id__in=ids).select_related("source"))
    for source, mine in by_source(items):
        try:
            erase_from(source, mine, progress, allowed, mark, left)
        except UserError as e:
            # What's gone is gone, so the owner has to hear how many that were.
            problems.append({"file": source.label, "problem": str(e)})
            break
    return {"deleted": gone, "problems": problems}


def erase_from(source, items, progress, allowed, mark, left):
    if source.kind == Source.CARD:
        root = Path(source.location).resolve()
        disk = os.stat(root).st_dev if root.exists() else None
        # Everything first, so a card that's going bad or was changed shows before anything is gone.
        good, users = matches(source, items, ticker(progress, 2 * len(items))), InUse()
        for n, m in enumerate(items):
            progress(len(items) + n, 2 * len(items), m.filename)
            if m not in good:
                left(m, "Didn't match the copy on this Mac, so it was left alone")
                continue
            allowed()
            try:
                names = users.elsewhere(m.origin, m.trip, m.id)
                why = f"{names} uses this file on the card, so it was left alone" if names else remove_from_card(m, root, disk)
            except OSError as e:
                why = e.strerror or str(e)
            left(m, why) if why else mark(m)
        return
    # The camera hands over each file and deletes that same one, in one session.
    temp, by_key, told, tick = settings.DATA_DIR / "check", {}, set(), ticker(progress, len(items))
    for m in items:
        by_key.setdefault((m.size, m.origin), []).append(m)
    shutil.rmtree(temp, ignore_errors=True)
    temp.mkdir(parents=True)
    offered = None
    try:
        for out, answer in helper.talk("camera-free", source.location, temp, lines=map(camera_line, items)):
            named = by_key.get((out.get("size"), out.get("key")))
            if not named:
                continue
            if "path" in out:
                tick(named[0])
                sha = files.hash_file(out["path"])
                Path(out["path"]).unlink(missing_ok=True)
                offered = next((m for m in named if m.sha256 == sha and on_mac(m)), None)
                if offered:
                    allowed()
                answer("delete" if offered else "keep")
            elif out.get("deleted") and offered:
                mark(offered)
                told.add(offered.id)
            elif "error" in out or "twice" in out:
                told |= {m.id for m in named}
                left(offered or named[0], out.get("error") or "The camera has two files with this name, so neither was touched")
    finally:
        shutil.rmtree(temp, ignore_errors=True)
    for m in items:
        if m.id not in told:
            left(m, "Didn't match the copy on this Mac, so it was left alone")
