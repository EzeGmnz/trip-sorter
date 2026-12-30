"""Puts the finished photos of a trip in the folder in Google Drive it was imported from: in a folder of their own there, edited, and in the order of the album.

Good to know:
- Nothing that's there is ever written over. A photo that was edited again goes in as a new file, and once Drive has all of the new ones the app's own old one
  goes to Drive's trash, if nobody changed it.
- Drive shows a folder by name, so each name starts with its place in the album.
- Each file is written down as a `Finished` with its ID before it's there, on the disk itself, so a power cut can't make this forget one. After an interruption or a lost answer Drive is asked for that ID, so nothing
  is there twice.
- The app marks what it makes there (`OURS`), so it's never imported as a photo.
"""
from . import away, files, folders, stop
from .auth import UserError
from .models import Finished
from .sources.cloud import CloudError
from .sources.drive import FOLDER, made_here
from .sources.drive_changes import signed_in

FEW = 100


def link(id):
    return f"https://drive.google.com/drive/folders/{id}"


def rows(source):
    return source.finished.exclude(sha256="")


def about(source):
    """What the app put there, as far as it knows."""
    top = source.finished.filter(sha256="", done=True).first()
    return {"files": rows(source).filter(done=True).count(), "url": link(top.file), "name": top.name} if top else None


def in_order(trip):
    """[(photo or title picture, whether it's a title)] in the order of the album."""
    photos, cards = folders.album_files(trip)
    out = [(p, False) for p in photos]
    for at, card in reversed(cards):
        out.insert(at, (card, True))
    return out


def ours(row, now, folder):
    """Whether a file is there just as the app put it. Not its number, because a new one can have arrived there right before the app closed."""
    return (bool(now) and not now.get("trashed") and now.get("parents") == [folder] and now["name"].partition(" ")[2] == row.name.partition(" ")[2]
            and now.get("sha256Checksum", row.sha256) == row.sha256)


def add(source, progress):
    """Make what's in the folder there the same as Album, by adding, renaming and removing only the app's own. Then compare every file with Drive's sum."""
    trip, drive = source.trip, signed_in(source)
    if not trip.finished_at:
        raise UserError("Finish the trip first")
    away.all_here(trip.away.filter(copy__role=away.ALBUM))
    wanted = in_order(trip)
    if not wanted:
        raise UserError("The Album folder is empty")
    out, problems, size = {"stopped": False, "source": source.id, "added": 0, "already": 0}, [], 0
    try:
        folder = place(source, drive)
        there, known, kept, width = {f["id"]: f for f in drive.inside(folder, keys=drive.keys)}, list(rows(source)), set(), max(3, len(str(len(wanted))))
        by_sum = {}
        for r in known:
            now = there.get(r.file)
            if r.done and not ours(r, now, folder):
                # Somebody changed, renamed, moved or removed it, so it's theirs now. It stays as it is.
                if now:
                    problems.append({"file": now["name"], "problem": "Somebody changed it in Google Drive, so it stays there as it is", "left": True})
                r.delete()
            else:
                by_sum.setdefault(r.sha256, []).append(r)
        spare = []
        for n, (path, title) in enumerate(wanted, 1):
            stop.check()
            progress(n - 1, len(wanted), path.name)
            name = f"{n:0{width}} {path.name}"
            try:
                sha = files.hash_file(path)
                row = next((r for r in by_sum.get(sha, []) if r.id not in kept), None)
                if row and row.done:
                    if row.name != name or there[row.file]["name"] != name:
                        with stop.after():
                            drive.rename(row.file, name)
                            row.name = name
                            row.save(update_fields=["name"])
                    out["already"] += 1
                else:
                    if not row:
                        spare = spare or drive.ids(FEW)
                        row = Finished.objects.create(source=source, file=spare.pop(), name=name, sha256=sha)
                    elif row.name != name:
                        row.name = name
                        row.save(update_fields=["name"])
                    send(drive, row, path, folder)
                    out["added"] += 1
                    size += path.stat().st_size
                kept.add(row.id)
            except (CloudError, OSError) as e:
                problems.append({"file": path.name, "problem": getattr(e, "strerror", None) or str(e)})
        if not any(not p.get("left") for p in problems):
            clear(source, drive, folder, kept, problems)
        now = {f["id"]: f for f in drive.inside(folder, keys=drive.keys)}
        good = sum(ours(r, now.get(r.file), folder) for r in rows(source).filter(id__in=kept))
        out |= {"count": good, "total": len(wanted), "url": link(folder)}
    except stop.Stopped:
        out["stopped"] = True
    progress(len(wanted), len(wanted), "")
    return {**out, "bytes": size, "problems": problems}


def place(source, drive):
    """The app's folder there, made if it isn't there or was put in the trash."""
    if row := source.finished.filter(sha256="").first():
        now = drive.look(row.file)
        if now and not now.get("trashed") and now["mimeType"] == FOLDER and made_here(now):
            row.done = True
            row.save(update_fields=["done"])
            return row.file
        if now or row.done:
            # What was in it went with it.
            source.finished.all().delete()
            row = None
    about = drive.about_folder(source.location)
    if not (about.get("capabilities") or {}).get("canAddChildren"):
        raise UserError("This account can't add anything to that folder in Google Drive")
    if not row:
        taken = {files.same(f["name"]) for f in drive.inside(about["id"], about.get("driveId", ""), drive.keys)}
        name = source.trip.name if files.same(source.trip.name) not in taken else f"{source.trip.name} (Trip Sorter)"
        row = Finished.objects.create(source=source, file=drive.ids(1)[0], name=name)
    files.settled()
    made = drive.make_folder(row.file, row.name, about["id"])
    if not made or not made_here(made):
        raise CloudError("Google Drive didn't make the folder. Try again")
    row.done = True
    row.save(update_fields=["done"])
    return row.file


def send(drive, row, path, folder):
    """Upload one file and compare what Drive has with what's here. One that arrived damaged goes to the trash and is sent once more under a new ID."""
    for again in (True, False):
        files.settled()
        now = drive.look(row.file) or drive.upload(row.file, path, row.name, folder)
        good = now and not now.get("trashed") and (now["sha256Checksum"] == row.sha256 if now.get("sha256Checksum") else now.get("md5Checksum") == drive.sums(path))
        if good:
            if now["name"] != row.name:
                drive.rename(row.file, row.name)
            row.done = True
            row.save(update_fields=["done"])
            return
        if now and not now.get("trashed"):
            drive.trash(row.file)
        row.file = drive.ids(1)[0]
        row.save(update_fields=["file"])
    raise CloudError("It arrived damaged twice, so it was left out")


def clear(source, drive, folder, kept, problems):
    """The app's own files that aren't in the album anymore go to Drive's trash, unless somebody changed them."""
    for r in rows(source).exclude(id__in=kept):
        stop.check()
        with stop.after():
            now = drive.look(r.file)
            if ours(r, now, folder) and not now.get("sha256Checksum"):
                problems.append({"file": r.name, "problem": "Google Drive doesn't say what's in it now, so it stays there", "left": True})
            elif ours(r, now, folder):
                now = drive.trash(r.file)
                if now.get("sha256Checksum") != r.sha256:
                    drive.put_back(r.file)
                    problems.append({"file": r.name, "problem": "Somebody changed it in Google Drive, so it stays there as it is", "left": True})
            r.delete()
