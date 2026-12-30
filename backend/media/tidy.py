"""Tidies the folder in Google Drive that a trip was imported from: rejected photos go to Drive's own trash, and come back out of it. Rule 13 in AGENTS.md says
when. Everything that asks Google for it is in `sources/drive_changes.py`, and `finished.py` adds the finished photos.

Good to know:
- `check` only reads. Its list stays with the task, and the owner's yes names exactly that list (`sign`). `remove` asks everything once more for each photo.
- A photo is written down as an `Action` before its first file is asked for, with each file before that one is. So `recover` knows which files the app
  can have moved, and never brings back one that somebody else put in the trash.
- A note has to be on the disk itself (`files.settled`) before Drive is asked. A power cut takes back what the Mac only had in memory, and not what Drive did.
- Drive can't hold a file still while it's looked at. So what's in the trash is compared as well, and comes back if it's another file by then. The same goes for a
  choice that was made meanwhile.
- After the app closed in between, `later` puts a task in line that settles it, because that needs a connection.
"""
import hashlib
import json
from collections import defaultdict
from pathlib import Path

from django.core import signing
from django.db import transaction

from . import choices, files, finished, folders, formats, pairs, stop, tell
from .auth import UserError
from .importer import Lost
from .models import Action, DriveFile, Job, Media, Source, Trip, Vote
from .sources.cloud import CloudError
from .sources.drive import called
from .sources.drive_changes import DriveChanges, signed_in

KIND, SALT = "drive-trash", "drive-trash"
CHOSEN = "It was chosen again meanwhile, so it stays"


def run(job, progress):
    trip = job.trip
    if job.kind == "drive-settle":
        return settle_all(trip)
    if job.kind == "drive-trash":
        listed = trip.jobs.get(id=job.params["check"], kind="drive-check")
        return remove(source_of(trip, listed.params["source"]), progress, listed.params["units"], listed.params["gone"])
    source = source_of(trip, job.params["source"])
    if job.kind == "drive-back":
        return put_back(source, progress)
    if job.kind == "drive-add":
        return finished.add(source, progress)
    out, agreed = check(source, progress, job.params["gone"])
    job.params = {**job.params, "units": agreed}
    job.save(update_fields=["params"])
    return {**out, "token": "" if out["stopped"] else sign(job)}


def source_of(trip, id):
    source = trip.sources.filter(id=id, kind=Source.DRIVE).first()
    if not source:
        raise UserError("That folder isn't part of this trip")
    return source


# What may go

class Unit:
    """A rejected photo with everything of it that was imported from Drive: its clip, its JPEG and the notes on edits next to it."""
    def __init__(self, whole):
        self.whole, self.photo = whole, whole[0]
        # The photo goes last, so an interruption leaves the one that counts.
        self.rows = sorted(((m, row) for m in whole for row in m.in_drive.all()), key=lambda r: (r[0] is self.photo and not r[1].ending, r[1].id))
        self.key, self.name = str(self.photo.id), self.photo.filename
        self.size = sum(row.size for _, row in self.rows)

    def exact(self):
        """Stands for exactly these files with these contents, where they were, and whether the Mac has them."""
        return [[row.file, row.name, row.digest, row.size, row.folder, m.id, m.state] for m, row in self.rows]


def units(source, gone=False):
    """What the owner said no to in this folder. Returns ([Unit], [what stays although it was turned down]). With `gone` also what isn't on the Mac anymore."""
    trip = source.trip
    no = set(choices.confirmed_rejects(trip).values_list("media", flat=True))
    against = {i for i, c in choices.decided(trip).items() if c == Vote.REJECT}
    rows, clips = trip.media.filter(source=source).defer("fingerprint").prefetch_related("in_drive").order_by("id"), defaultdict(list)
    for m in rows:
        if m.still_id:
            clips[m.still_id].append(m)
    out, stays = [], []
    for m in rows:
        if m.still_id or m.id not in against:
            continue
        unit = Unit([m, *clips[m.id]])
        why = refusal(unit, gone) if m.id in no else "It needs your own No too"
        if why:
            stays.append({"file": m.filename, "problem": why, "left": True})
        else:
            out.append(unit)
    return out, stays


def refusal(unit, gone):
    """Why a photo that was turned down stays, going by what the app knows itself."""
    states = {m.state for m in unit.whole}
    if any(not any(not row.ending for row in m.in_drive.all()) for m in unit.whole):
        return "The app doesn't know which file in Google Drive it came from. Import the folder again first"
    if Media.objects.filter(still=unit.photo).exclude(id__in=[m.id for m in unit.whole]).exists():
        return "Part of it came from somewhere else"
    if Media.ACTIVE in states:
        return "You said no after the trip was finished. Finish again first"
    if not states <= {Media.REJECTED, Media.TRASHED}:
        return "It isn't on this Mac now, only on an external drive"
    if Media.TRASHED in states and not gone:
        return "It isn't on this Mac anymore, so the one in Google Drive can be the last"
    return ""


class Folder:
    """What's in the folder in Drive now, and who uses it here. Read once before going through the photos."""
    def __init__(self, drive, source):
        self.drive, self.source, self.top = drive, source, drive.about_folder(source.location)["id"]
        self.there, self.near = {}, defaultdict(list)
        for f in drive.files(source.location):
            self.there[f.id] = f
            if formats.kind_of(called(f.about)) or formats.ending(f.path) in formats.SIDECARS:
                self.near[f.folder, pairs.stem(Path(called(f.about)))].append(f)
        self.users = defaultdict(set)
        for media, file in DriveFile.objects.values_list("media", "file"):
            self.users[file].add(media)
        for media, origin in Media.objects.filter(source__kind=Source.DRIVE).values_list("id", "origin"):
            self.users[origin.partition(" ")[0]].add(media)

    def refusal(self, unit):
        """Why a photo stays, going by what's in Drive and who else uses it."""
        mine, own = {m.id for m in unit.whole}, {row.file for _, row in unit.rows}
        for _, row in unit.rows:
            if self.users[row.file] - mine:
                return "Another photo or trip uses the same file in Google Drive"
            f = self.there.get(row.file)
            if not f or f.folder != row.folder:
                return f"{it(row)} isn't in that folder in Google Drive anymore"
            if why := changed(row, f.about) or not_ours(row, f.about):
                return why
            for other in self.near[f.folder, pairs.stem(Path(called(f.about)))]:
                if other.id not in own and not self.users[other.id]:
                    return f"{other.about['name']} next to it in Google Drive wasn't imported, so it may belong to it"
        return ""

    def shared(self, unit):
        """How many of its files disappear for other people too."""
        return sum(bool(a.get("shared") or a.get("driveId")) for a in (self.there[row.file].about for _, row in unit.rows))

    def still_there(self, row):
        """Asks Drive about one file right before it goes. Returns why it stays, or an empty string."""
        now = self.drive.look(row.file)
        if not now or now.get("trashed") or now.get("parents") != [row.folder]:
            return f"{it(row)} isn't in that folder in Google Drive anymore"
        # The folder it's in can have been moved somewhere else.
        at = row.folder
        for _ in range(100):
            if at == self.top:
                return changed(row, now) or not_ours(row, now)
            at = self.parent(at)
            if not at:
                break
        return f"{it(row)} isn't in that folder in Google Drive anymore"

    def parent(self, folder):
        return ((self.drive.look(folder) or {}).get("parents") or [""])[0]


def it(row):
    """What to call a file next to the name of its photo."""
    return row.name if row.ending or row.media.still_id else "It"


def changed(row, about):
    same = row.digest in (about.get("sha256Checksum"), about.get("md5Checksum")) and str(row.size) == about.get("size")
    return "" if same else f"{it(row)} was changed in Google Drive since it was imported"


def not_ours(row, about):
    if about.get("ownedByMe") is False:
        return f"{it(row)} belongs to somebody else, so only they can remove it"
    return "" if (about.get("capabilities") or {}).get("canTrash") else f"This account may not remove {it(row).replace('It', 'it', 1)} in Google Drive"


def here(drive, unit):
    """Whether the Mac has what's about to go, read from its disk. Returns why not, or an empty string."""
    for m, row in unit.rows:
        if m.state == Media.TRASHED:
            continue
        path = next((p for p in m.companions if formats.ending(Path(p)) == row.ending), "") if row.ending else m.path
        if not path or not files.own(path):
            return f"{it(row)} isn't in the trip's folder on this Mac anymore"
        try:
            with open(path, "rb") as f:
                sha = files.hash_on_disk(f)
        except OSError as e:
            return f"{it(row)} can't be read on this Mac ({e.strerror or e})"
        known = m.beside.get(row.ending, {}).get("sha") if row.ending else m.sha256
        if sha != known or not (sha == row.digest if len(row.digest) == 64 else drive.sums(path) == row.digest):
            return "What's on this Mac isn't the same file anymore"
    return ""


def check(source, progress, gone=False):
    """Read both sides and say what may go to Drive's trash, and what stays. Changes nothing. Returns (what the owner hears, {photo: its exact files})."""
    trip, drive = source.trip, signed_in(source)
    if not trip.finished_at:
        raise UserError("Finish the trip first")
    agreed, count, size, shared, out = {}, 0, 0, 0, {"stopped": False, "source": source.id}
    try:
        recover(source, drive)
        folder, (every, stays), went = Folder(drive, source), units(source, gone), {i for a in in_trash(source) for i in a.details["media"]}
        for n, u in enumerate(every):
            stop.check()
            progress(n, len(every), u.name)
            if u.photo.id in went and not any(row.file in folder.there for _, row in u.rows):
                continue
            if why := folder.refusal(u) or here(drive, u):
                stays.append({"file": u.name, "problem": why, "left": True})
                continue
            agreed[u.key] = u.exact()
            count, size, shared = count + len(u.rows), size + u.size, shared + folder.shared(u)
    except stop.Stopped:
        return {"stopped": True, "problems": [], "source": source.id}, {}
    # Asked for apart, because then Drive's trash can have the last one.
    last = trip.media.filter(id__in=[int(k) for k in agreed], state=Media.TRASHED).count()
    return {**out, "photos": len(agreed), "files": count, "bytes": size, "shared": shared, "last": last, "problems": stays}, agreed


# The owner's yes

def digest(agreed):
    return hashlib.sha256(json.dumps(agreed, sort_keys=True).encode()).hexdigest()


def sign(job):
    """Names one list of exact files. The list itself stays on this Mac, so nobody can hand in another one."""
    return signing.dumps({"trip": job.trip_id, "check": job.id, "files": digest(job.params["units"]), "made": str(job.trip.finished_at)}, salt=SALT)


def confirm(trip, token):
    """The check whose list the owner said yes to."""
    try:
        said = signing.loads(token, salt=SALT, max_age=3600)
    except signing.BadSignature:
        raise UserError("That list is too old. Look at it again.") from None
    job = trip.jobs.filter(id=said["check"], kind="drive-check", state=Job.DONE).first()
    if not job or said != {"trip": trip.id, "check": job.id, "files": digest(job.params.get("units", {})), "made": str(trip.finished_at)}:
        raise UserError("Something changed since you saw the list. Look at it again.")
    if not job.params["units"]:
        raise UserError("There's nothing to remove")
    return job


# To Drive's trash

def remove(source, progress, agreed, gone):
    """Move exactly what the owner said yes to, one photo at a time. All of it is asked and read once more right before each."""
    trip, drive = source.trip, signed_in(source)
    photos, count, size, problems, out = 0, 0, 0, [], {"stopped": False, "source": source.id}
    try:
        recover(source, drive)
        folder, every = Folder(drive, source), {u.key: u for u in units(source, gone)[0]}
        names = dict(trip.media.filter(id__in=[int(k) for k in agreed]).values_list("id", "filename"))
        for n, key in enumerate(agreed):
            stop.check()
            u = every.get(key)
            progress(n, len(agreed), names.get(int(key), ""))
            if not u or u.exact() != agreed[key]:
                why = "It isn't what it was on the list, so it stays"
            else:
                why = folder.refusal(u) or here(drive, u) or to_trash(folder, u)
            if why:
                problems.append({"file": names.get(int(key), "A photo"), "problem": why})
            else:
                photos, count, size = photos + 1, count + len(u.rows), size + u.size
    except stop.Stopped:
        out["stopped"] = True
    except Lost as e:
        # The connection or the sign-in, so it would go wrong for the others too.
        tell.say(trip, problems)
        raise Lost(f"{e} {f'{photos:,} photos are in' if photos != 1 else '1 photo is in'} Drive's trash.") if photos else e
    tell.say(trip, problems)
    progress(len(agreed), len(agreed), "")
    return {**out, "photos": photos, "files": count, "bytes": size, "problems": problems}


def still_no(trip, media):
    """Whether it's decided No, and No in the owner's own vote too, right now."""
    trip.refresh_from_db(fields=["mode"])
    return choices.confirmed_rejects(trip).filter(media__in=media, media__still=None).exists()


def to_trash(folder, unit):
    """Move one photo with all that belongs to it, or nothing. Returns why not, or an empty string."""
    trip, drive = folder.source.trip, folder.drive
    try:
        for _, row in unit.rows:
            if why := folder.still_there(row):
                return why
    except CloudError as e:
        return str(e)
    media = [m.id for m in unit.whole]
    if not still_no(trip, media):
        return CHOSEN
    action = Action.objects.create(trip=trip, kind=KIND, details={"source": folder.source.id, "media": media, "files": [[row.file, row.name, row.digest] for _, row in unit.rows],
                                                                "asked": [], "gone": [], "done": False})
    why = ""
    with stop.after():
        for _, row in unit.rows:
            if not still_no(trip, media):
                why = CHOSEN
                break
            action.details["asked"].append(row.file)
            action.save(update_fields=["details"])
            # Drive remembers it after a power cut, so this Mac has to as well.
            files.settled()
            try:
                now = drive.trash(row.file)
            except CloudError as e:
                why = f"{e}. All of it stays"
                break
            if not now.get("trashed") or changed(row, now):
                why = f"{it(row)} was changed in Google Drive just then, so all of it stays"
                break
        if not why and not still_no(trip, media):
            why = CHOSEN
        left = bring_back(drive, action) if why else []
        close(action, [f for f, _, _ in left] if why else action.details["asked"])
    return " ".join([f"{why}.", *said(left)]) if left else why


def close(action, gone):
    """Note which of its files are in Drive's trash now, and that nothing's left open."""
    action.details.update(gone=gone, done=True)
    action.save(update_fields=["details"])


def bring_back(drive, action):
    """Take the files the app asked for out of the trash again. Returns the ones that are still in there."""
    left = []
    for file, name, sums in action.details["files"]:
        if file not in action.details["asked"]:
            continue
        try:
            now = drive.look(file)
            if now and now.get("trashed"):
                now = drive.put_back(file)
            if now and now.get("trashed"):
                left.append((file, name, sums))
        except CloudError:
            left.append((file, name, sums))
    return left


def said(left):
    return [f"{name} is in Drive's trash. Put it back from there." for _, name, _ in left]


# After an interruption

def open_ones(trip):
    return trip.actions.filter(kind=KIND, details__done=False).order_by("id")


def later():
    """What to do after the app was closed in between: ask Drive what became of it. That needs a connection, so it's a task."""
    for trip in Trip.objects.filter(actions__in=Action.objects.filter(kind=KIND, details__done=False)).distinct():
        if not trip.jobs.filter(kind="drive-settle", state=Job.QUEUED).exists():
            Job.objects.create(trip=trip, kind="drive-settle")


def settle_all(trip):
    try:
        for source in trip.sources.filter(id__in=[a.details["source"] for a in open_ones(trip)]):
            recover(source, signed_in(source))
    except stop.Stopped:
        return {"stopped": True, "problems": []}
    return {"stopped": False, "problems": []}


def recover(source, drive):
    """Settle what was on its way when the app closed or the connection ended."""
    for action in open_ones(source.trip).filter(details__source=source.id):
        stop.check()
        with stop.after():
            settle(source.trip, drive, action)


def settle(trip, drive, action):
    asked, first = action.details["asked"], trip.media.filter(id__in=action.details["media"], still=None).first()
    name = first.filename if first else action.details["files"][-1][1]
    now = {file: drive.look(file) for file, _, _ in action.details["files"] if file in asked}
    inside = [f for f, about in now.items() if about and about.get("trashed")]
    if not inside:
        return close(action, [])
    # All of it has to be in there, be what was imported, and still be unwanted.
    whole = len(inside) == len(action.details["files"]) and all(sums in (now[f].get("sha256Checksum"), now[f].get("md5Checksum")) for f, _, sums in action.details["files"])
    wanted = not still_no(trip, action.details["media"])
    if whole and not wanted:
        return close(action, inside)
    left = bring_back(drive, action)
    why = "It was chosen just as it went to Drive's trash" if wanted else "Moving it to Drive's trash was interrupted"
    with transaction.atomic():
        tell.say(trip, [{"file": name, "problem": " ".join([f"{why}, so {'the rest of it is' if left else 'all of it is'} back in the folder.", *said(left)])}])
        close(action, [f for f, _, _ in left])


# Out of Drive's trash

def in_trash(source):
    """What the app moved to Drive's trash and didn't put back, as far as it knows."""
    return [a for a in source.trip.actions.filter(kind=KIND, details__done=True, details__source=source.id).order_by("id") if a.details["gone"]]


def put_back(source, progress):
    """Bring back everything of this folder that the app moved to Drive's trash and that's still in there."""
    trip, drive = source.trip, signed_in(source)
    problems, back, out = [], 0, {"stopped": False, "source": source.id}
    try:
        recover(source, drive)
        every = in_trash(source)
        for n, action in enumerate(every):
            stop.check()
            names = {file: name for file, name, _ in action.details["files"]}
            progress(n, len(every), next(iter(names.values())))
            for file in list(action.details["gone"]):
                stop.check()
                with stop.after():
                    why, done = "", True
                    try:
                        now = drive.look(file)
                        if not now:
                            why = "It isn't in Drive's trash anymore. Google deletes what's in there after 30 days"
                        elif now.get("trashed"):
                            now = drive.put_back(file)
                            back += not now.get("trashed")
                            if now.get("trashed"):
                                why, done = "The folder it was in is in Drive's trash too. Put that back there first", False
                    except CloudError as e:
                        why, done = str(e), False
                    if done:
                        action.details["gone"].remove(file)
                        action.save(update_fields=["details"])
                if why:
                    problems.append({"file": names[file], "problem": why})
    except stop.Stopped:
        out["stopped"] = True
    tell.say(trip, problems)
    return {**out, "back": back, "problems": problems}


# What the page shows

def overview(trip):
    drive, made = DriveChanges(), []
    for s in trip.sources.filter(kind=Source.DRIVE).order_by("id"):
        there = in_trash(s)
        went = {i for a in there for i in a.details["media"]}
        every = [u for u in units(s, True)[0] if u.photo.id not in went] if trip.finished_at else []
        last = sum(any(m.state == Media.TRASHED for m in u.whole) for u in every)
        made.append({"id": s.id, "label": s.label, "url": f"https://drive.google.com/drive/folders/{s.location.split('/')[0]}", "rejected": len(every) - last,
                     "gone": last,
                     "trash": {"photos": len(there), "files": sum(len(a.details["gone"]) for a in there), "since": min(a.created_at for a in there).isoformat() if there else None},
                     "finished": finished.about(s)})
    account = drive.about()["account"]
    return {"configured": account["configured"], "connected": account["connected"], "account": account["name"], "folders": made, "open": open_ones(trip).count(), "album": len(folders.album_files(trip)[0])}


def listed(trip, id):
    """The names of the files on a list, for the owner to read before saying yes."""
    job = trip.jobs.filter(id=id, kind="drive-check", state=Job.DONE).first()
    return {"files": [row[1] for rows in job.params.get("units", {}).values() for row in rows] if job else []}
