"""Space used, and the only code that removes files. Each removal needs its own confirmations.

Good to know:
- Notes in `data/to-trash` say which files the helper was asked to move, from before it's asked until all of them are settled.
"""
import hashlib
import json
import os
import secrets
import shutil
from datetime import datetime
from pathlib import Path

from django.conf import settings
from django.core import signing
from django.db import transaction
from django.db.models import Count, Q, Sum

from . import away, choices, drives, files, folders, google, helper, linked, pairs, tell
from .auth import UserError
from .drives import hash_there
from .inuse import InUse
from .models import Action, Media, Source, Trip, Vote

STEPS = 3
FREES = [Source.CARD, Source.CAMERA]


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


def linked_rejects(trip):
    """The same for photos that are read where they are. Nothing moved when the trip was finished, so they have to have been there then, and not been kept."""
    made, no = folders.made_from(trip) or {}, choices.confirmed_rejects(trip)
    there = [int(i) for i, was in made.items() if was[0] == ""]
    return trip.media.filter(Q(id__in=no, still=None) | Q(still__in=no), managed=False, state=Media.ACTIVE, id__in=there)


def units(rows):
    """Photos with the clip that belongs to each, so both go or both stay. [(photo or lone clip, [all of it])]"""
    found = {m.id: m for m in rows}
    return [(m, [m, *(c for c in found.values() if c.still_id == m.id)]) for m in found.values() if m.still_id not in found]


def linked_files(all_of_it):
    """{path: what has to be in it}, with nothing when the app never read it."""
    return {p: m.sha256 if p == m.path else m.beside.get(Path(p).suffix.lower(), {}).get("sha", "") for m in all_of_it for p in (m.path, *m.companions)}


def linked_places(trip):
    """Rejected originals that could go to the Trash from where they are, by folder, for the owner to read. And how many have to stay, by why."""
    users, others, places, stay, seen, size = InUse(), linked.folders_of_others(trip), {}, {}, {}, 0
    for m, all_of_it in units(linked_rejects(trip)):
        known = linked_files(all_of_it)
        why = next((w for p in known if (w := linked.refusal(p, trip, users, {x.id for x in all_of_it}, others))), "")
        if not why and not all(known.values()):
            # From before that was noted. Better said here than for each photo after the owner said yes.
            why = "has a JPEG or sidecar that the app hasn't read yet. Import the folder again to change that"
        if why:
            stay[why] = stay.get(why, 0) + 1
            continue
        seen[m.id] = snapshot(all_of_it)
        # A JPEG that came later can be in another folder than its RAW, so each folder that loses something is there.
        for p in known:
            folder = str(Path(p).parent)
            at = places.setdefault(folder, {"folder": folder, "synced": linked.synced(folder), "files": 0, "size": 0})
            at["files"] += 1
            at["size"] += os.path.getsize(p)
            size += os.path.getsize(p)
    return {"places": list(places.values()), "stay": [{"why": w, "count": n} for w, n in stay.items()], "count": len(seen), "size": size, "token": sign_linked(trip, seen)}


def snapshot(all_of_it):
    """Stands for exactly these files with these contents, so what the owner says yes to is what goes."""
    return hashlib.sha256(json.dumps(sorted(linked_files(all_of_it).items())).encode()).hexdigest()[:32]


def sign_linked(trip, seen):
    return signing.dumps({"trip": trip.id, "seen": {str(i): s for i, s in seen.items()}}, salt="linked", compress=True)


def unconfirmed(trip):
    """Photos in Rejects that can't go to the Trash until the owner looks at them and says no too."""
    against = [i for i, c in choices.decided(trip).items() if c == Vote.REJECT]
    return trip.media.filter(id__in=against, state=Media.REJECTED, managed=True, still=None).exclude(id__in=rejects(trip).values("id"))


def usage(trip):
    photo, video = files.photo_dir(trip), files.video_dir(trip)
    disk = shutil.disk_usage(settings.WORKSPACE)
    media = trip.media.aggregate(linked=Sum("size", filter=Q(managed=False)))
    gone = rejects(trip).aggregate(count=Count("id", filter=Q(still=None)), size=Sum("size"))
    photos, title_pictures = folders.album_files(trip)
    return {
        "originals": folder_size(photo / "Originals")[0] + folder_size(video / "Video" / "Media")[0],
        "rejects": folder_size(photo / "Rejects")[0] + folder_size(video / "Rejects")[0],
        "album": folder_size(photo / "Album")[0], "album_files": len(photos), "titles": len(title_pictures), "share": folder_size(photo / "Share")[0],
        "previews": sum(folder_size(settings.CACHE_DIR / str(i))[0] for i in trip.media.values_list("id", flat=True)),
        "linked": media["linked"] or 0, "free": disk.free, "disk": disk.total, "rejected_count": gone["count"], "rejected_size": gone["size"] or 0, "rejected_unconfirmed": unconfirmed(trip).count(),
        "removable": removable(trip).exclude(state=Media.TRASHED).filter(source_deleted_at=None).count(), "leftovers": leftovers(trip).count(), "card_hidden": on_card_hidden(trip), "locked": lock(trip, photos) if trip.finished_at else "", "later": removable(trip).filter(source_deleted_at=None).exclude(state=Media.TRASHED).exclude(id__in=freeable(trip).values("id")).count(),
        "only_there": only_there(trip).count(), "rejects_there": rejects(trip).filter(id__in=removable(trip).values("id"), still=None).count(), "album_verified": bool(trip.album_verified_at),
        "linked_rejects": linked_places(trip),
    }


def trash_rejects(trip):
    """Move rejected imports to the Mac's Trash, where they can still be recovered. One photo at a time, so a choice made meanwhile always counts."""
    folders.on_its_own(trip)
    recover(trip)
    problems = []
    # Nothing is imported while this runs, so what other trips use stays the same.
    gone, sums, users = 0, companion_sums(trip), InUse()
    # Compiling it takes a while, and nobody can vote while a photo moves.
    helper.build()
    for m, whole in units(rejects(trip).order_by("id")):
        parts = trip.media.filter(Q(id=m.still_id) | Q(still=m)).exclude(state=Media.TRASHED)
        if any(Path(x.path).parent.name != "Rejects" for x in whole) or parts.exclude(id__in=[x.id for x in whole]).exists():
            # One that didn't move to Rejects is still used by another photo, or couldn't be moved. What belongs to it waits.
            continue
        try:
            why = trash_one(trip, whole, sums, users)
        except UserError as e:
            # It would fail for the others too.
            if not gone:
                raise
            problems.append({"file": m.filename, "problem": str(e)})
            break
        gone += not why and not m.still_id
        problems += [{"file": m.filename, "problem": why}] if why else []
    return {"trashed": gone, "problems": problems}


def trash_linked(trip, token):
    """Move rejected originals to the Trash from where they are: exactly those files the owner was shown and said yes to, if everything about them still holds."""
    try:
        said = signing.loads(token, salt="linked", max_age=3600)
    except signing.BadSignature:
        raise UserError("That list is too old. Look at it again.")
    if said["trip"] != trip.id:
        raise UserError("That list is of another trip")
    seen = {int(i): s for i, s in said["seen"].items()}
    folders.on_its_own(trip)
    recover(trip)
    problems, gone, users = [], 0, InUse()
    helper.build()
    linked.in_package.cache_clear()
    found = {m.id: (m, all_of_it) for m, all_of_it in units(linked_rejects(trip).order_by("id")) if m.id in seen}
    names = dict(trip.media.filter(id__in=seen.keys() - found.keys()).values_list("id", "filename"))
    problems += [{"file": name, "problem": "It isn't on the list anymore, so it stays"} for name in names.values()]
    for m, all_of_it in found.values():
        try:
            same = snapshot(all_of_it) == seen[m.id]
            why = trash_unit(trip, m, all_of_it, users) if same else "What belongs to it changed since you saw the list, so all of it stays. Look at the list again"
        except UserError as e:
            if not gone:
                raise
            problems.append({"file": m.filename, "problem": str(e)})
            break
        gone += not why
        problems += [{"file": m.filename, "problem": why}] if why else []
    return {"trashed": gone, "problems": problems}


def trash_unit(trip, m, all_of_it, users):
    """A linked photo with everything that belongs to it. If one of its files can't go, all stay. Returns why, or an empty string."""
    files_, before, others = linked_files(all_of_it), {}, linked.folders_of_others(trip)
    for p, sha in files_.items():
        if why := linked.refusal(p, trip, users, {x.id for x in all_of_it}, others):
            return f"{Path(p).name} {why}, so it stays"
        if not sha:
            return f"The app never noted what's in {Path(p).name}, so all of it stays. Import the folder again, then try once more"
        before[p] = look_of(os.lstat(p))
        if files.hash_file(p) != sha:
            return f"{Path(p).name} was changed since the app read it, so all of it stays. To let it go anyway, import the folder again first"

    def unchanged():
        return before if all(not linked.refusal(p, trip, users, {x.id for x in all_of_it}, others) and look_of(os.lstat(p)) == before[p] for p in files_) else None
    return to_trash(trip, all_of_it, list(files_), unchanged)


def companion_sums(trip):
    """What was in the files next to each photo when they moved to Rejects. A finish from before this was noted says nothing."""
    last = folders.finishes(trip).filter(undone_at=None).first()
    return {p: sha for e in (last.details["moves"] if last else []) for p, sha in e.get("sums", {}).items()}


def trash_one(trip, whole, sums, users):
    """Move one photo, its clip and the files next to them to the Trash. Returns why not, or an empty string."""
    own = {m.path: m for m in whole}
    whose = {p: m for m in whole for p in [m.path, *m.companions] if Path(p).parent.name == "Rejects" and (p in own or os.path.lexists(p))}
    paths = list(whose)
    # Reading them takes a while, so that's done before anybody has to wait.
    before = {}
    for p in paths:
        if names := users.who(p, trip, whose[p].id):
            return f"{names} uses {Path(p).name} where it is, so it stays in Rejects"
        if not files.own(p):
            return f"{Path(p).name} isn't in Rejects anymore, so nothing was moved"
        if p not in own and p not in sums:
            return f"The app doesn't know if {Path(p).name} is still the file it put there. Finish again, then try once more"
        before[p] = look_of(os.lstat(p))
        if files.hash_file(p) != (own[p].sha256 if p in own else sums[p]):
            return f"{Path(p).name} is another file now, so it stays in Rejects"

    def unchanged():
        return before if all(files.own(p) and look_of(os.lstat(p)) == before[p] for p in paths) else None
    return to_trash(trip, whole, paths, unchanged)


def to_trash(trip, all_of_it, paths, unchanged):
    """Move a photo and all that belongs to it to the Trash, or nothing. `unchanged` is asked last, and gives {path: look_of} of what was compared, or nothing
    if something's different. What arrives in the Trash has to be exactly that."""
    # Written down before anything moves. `recover` finishes it if the app closes in between.
    action = Action.objects.create(trip=trip, kind="trash", details={"media": [m.id for m in all_of_it], "files": paths, "done": False, "noted": True})
    try:
        # Every vote and every change in how the trip is reviewed waits for this, or comes first and is seen here.
        with transaction.atomic():
            why, moved = move_to_trash(trip, all_of_it, paths, unchanged, action.id)
            action.details.update(done=True, to=moved)
            action.save()
    except UserError:
        recover(trip)
        raise
    forget(action.id)
    return why


def still_no(trip, m):
    trip.refresh_from_db(fields=["mode"])
    return (rejects(trip) if m.managed else linked_rejects(trip)).filter(id=m.id, path=m.path).exists()


def move_to_trash(trip, all_of_it, paths, unchanged, key):
    if not all(still_no(trip, m) for m in all_of_it):
        return "It was chosen again meanwhile, so it stays", {}
    looks = unchanged()
    if not looks:
        return "It changed just now, so it stays", {}
    moved, why = send(key, paths, looks)
    if why or all_of_it[0].path not in moved:
        # What went before it comes back, so everything that belongs together stays together.
        return " ".join([f"{why or 'It could not be moved to the Trash'}. All of it stays.", *put_back(moved)]), moved
    if not all(still_no(trip, m) for m in all_of_it):
        return " ".join(["It was chosen again meanwhile, so it stays.", *put_back(moved)]), moved
    ids = [m.id for m in all_of_it if m.path in moved]
    Media.objects.filter(id__in=ids).update(state=Media.TRASHED)
    choices.touch(trip.id, ids)
    return why, moved


def sent_note(key):
    return settings.DATA_DIR / "to-trash" / f"{key}.json"


def send(key, paths, looks):
    """Hand files to the helper, which only touches the ones in `looks` and compares what arrived. Returns ({file: where it is in the Trash}, what went wrong).

    Where each one went is noted as soon as the helper says so, for when the app closes before the rest is done. That's in a small file, because the
    database only keeps it once everything is done and the votes that wait can go on.
    """
    note, why = {"looks": {p: looks[p][1:] for p in paths}, "to": {}}, ""
    moved = note["to"]

    def save():
        at = sent_note(key)
        at.parent.mkdir(parents=True, exist_ok=True)
        temp = at.with_suffix(".part")
        with open(temp, "w") as f:
            json.dump(note, f)
            f.flush()
            os.fsync(f.fileno())
        os.replace(temp, at)
    save()
    for out in helper.stream("trash", json.dumps(note["looks"]), lines=paths):
        if (p := out.get("trashed")) in looks:
            moved[p] = out.get("to", "")
            save()
            if is_other(moved[p], looks[p]):
                why = why or f"{Path(p).name}: Another file had this name by then"
        else:
            why = why or f"{Path(out.get('key', paths[0])).name}: {out.get('error', 'It could not be moved to the Trash')}"
    return moved, why


def sent(key):
    """What was noted then: {"looks": {file: how it looked}, "to": {file: where it is in the Trash}}. None if the helper was never asked."""
    try:
        return json.loads(sent_note(key).read_text())
    except (OSError, ValueError):
        return None


def forget(key):
    sent_note(key).unlink(missing_ok=True)


def missing(note, paths):
    """The ones that aren't where they were, also when another file has the name by now."""
    def here(p):
        try:
            return p not in note["to"] or list(look_of(os.lstat(p))[2:]) == list(note["looks"][p][1:])
        except (OSError, KeyError):
            return False
    return [p for p in paths if not os.path.lexists(p) or not here(p)]


def bring_back(note, paths):
    """Put these files back, if it's noted where they went and that's still the very same file there. Returns the ones that are still gone."""
    def same_one(p):
        try:
            return list(look_of(os.lstat(note["to"][p]))[1:]) == list(note["looks"][p])
        except (OSError, KeyError):
            return False
    put_back({p: note["to"][p] for p in paths if same_one(p)})
    return missing(note, paths)


def is_other(path, look):
    """Whether a file in the Trash isn't the one that was meant. The helper looks too, and this app may not be allowed to look in there."""
    try:
        return look_of(os.lstat(path)) != look
    except OSError:
        return False


def put_back(moved):
    """Give files in the Trash their place again. Returns what the owner has to do for any that couldn't get it."""
    left = []
    for path, to in moved.items():
        try:
            files.give_name(to, path)
        except OSError:
            left.append(f"{Path(path).name} is in the Trash. Put it back from there.")
    return left


def recover(trip):
    """Settle what was on its way to the Trash when the app closed or the helper stopped. Returns everything the owner has to know and hasn't seen yet."""
    for action in trip.actions.filter(kind="trash", details__done=False).order_by("id"):
        paths, note = action.details["files"], sent(action.id)
        if note is None and action.details.get("noted"):
            # It closed before the helper heard of them, so wherever they are, this app didn't move them.
            problems, done = [], True
        else:
            note = note or {"looks": {}, "to": {}}
            if not all(p in note["to"] or Path(p).parent.is_dir() for p in paths):
                # Its folder was renamed, or is on a disk that isn't here. That says nothing about the file, so it's looked at again later.
                continue
            problems, done = None, None
        with transaction.atomic():
            if problems is None:
                problems, done = settle(trip, action, note)
            tell.say(trip, [] if action.details.get("told") else problems)
            action.details.update(done=done, told=True)
            action.save()
        if done:
            forget(action.id)
    return tell.unseen(trip)


def settle(trip, action, note):
    """Look what became of a photo and what belongs to it, which only goes as a whole. Returns (what the owner has to know, whether that's the end of it)."""
    ids, paths = action.details["media"], action.details["files"]
    # Only one photo in what was noted before linked ones could go too.
    whose = list(trip.media.filter(id__in=ids if isinstance(ids, list) else [ids]).exclude(state=Media.TRASHED))
    gone, no = missing(note, paths), {m.id for m in whose if still_no(trip, m)}
    if not whose or not gone:
        return [], True
    if len(gone) < len(paths) or len(no) < len(whose):
        gone = bring_back(note, gone)
        if not gone:
            why = "Moving it to the Trash was interrupted" if len(no) == len(whose) else "It was chosen just before it went to the Trash"
            return [{"file": next((m for m in whose if not m.still_id), whose[0]).filename, "problem": f"{why}, so all of it is back where it was"}], True
    out, done = [], True
    for m in whose:
        if m.path not in gone:
            out += [{"file": Path(c).name, "problem": "It went to the Trash just before the app closed, but its photo is still here. Put it back from there"} for c in m.companions if c in gone]
        elif m.id in no:
            Media.objects.filter(id=m.id).update(state=Media.TRASHED)
            choices.touch(trip.id, [m.id])
            out += [{"file": Path(c).name, "problem": "Its photo went to the Trash just before the app closed, and this file is still where it was"} for c in m.companions if c in paths and c not in gone]
        elif m.state == (Media.REJECTED if m.managed else Media.ACTIVE):
            place = "Rejects" if m.managed else Path(m.path).parent.name
            out.append({"file": m.filename, "problem": f"It went to the Trash just before the app closed, and was chosen since. Put it back from there into {place}"})
            done = False
    return out, done


def removable(trip):
    """Photos that still have something on a card or camera, as far as the app knows. `freeable` says what may go."""
    kinds = dict(trip.sources.values_list("id", "kind"))
    here = trip.media.filter(source__kind__in=FREES, managed=True)
    done = [m.id for m in here.exclude(source_deleted_at=None).only("companions", "beside", "source", "source_deleted_at") if not companions_there(m, kinds)]
    return here.exclude(id__in=done)


def companions_there(m, kinds):
    """[(ending, copy on the Mac, what's known of it)] of the files next to a photo that weren't deleted from the card yet.

    Where they came from wasn't always noted. Then there may be one next to the RAW, and `unnoted` looks for it.
    """
    out = []
    for c in m.companions:
        known = m.beside.get(Path(c).suffix.lower(), {})
        if not known.get("gone") and kinds.get(known.get("source", m.source_id)) == Source.CARD:
            out.append((Path(c).suffix.lower(), c, known))
    return out


def freeable(trip):
    """Without photos that were added after the last finish, because nobody sorted them when Google confirmed the album, and without rejects that went
    to the Trash: this Mac has no copy of those anymore."""
    return removable(trip).filter(id__in=map(int, folders.made_from(trip) or ())).exclude(state=Media.TRASHED)


def only_there(trip):
    """Rejects in the Trash whose file is still on the camera or card. They stay there."""
    return removable(trip).filter(state=Media.TRASHED, source_deleted_at=None)


def leftovers(trip):
    """Photos whose RAW was deleted from the card by a version of the app that left its JPEG there."""
    return freeable(trip).exclude(source_deleted_at=None)


def without_copy(trip, album=None):
    """Photos chosen for the album that have no file in Album, although they need one. Google confirms every file that is there, so it's missing these.
    `album` is what's in there, if it was just looked at."""
    decided, there = choices.decided(trip), {files.same(p.stem) for p in (folders.album_files(trip)[0] if album is None else album)}
    have = {i for name, i in folders.album_names(trip).items() if files.same(name) in there}
    shown = trip.media.filter(still=None).exclude(state=Media.TRASHED)
    # Nearly all of thousands have one, so only the others are loaded.
    ids = [i for i in shown.values_list("id", flat=True) if decided.get(i) in choices.KEPT and i not in have]
    rows = shown.select_related("source", "lut").defer("fingerprint").in_bulk(ids)
    return [m for m in (rows[i] for i in ids if i in rows) if folders.copied(m, decided[m.id])]


def lock(trip, album=None):
    """Why nothing on a card or camera may be freed, whatever Google confirmed, or an empty string. The owner reads it."""
    again = "Finish again and upload the album, then the camera can be freed."
    if folders.made_from(trip) is None:
        return f"The app doesn't know which photos were there when the trip was finished. {again}"
    if rows := trip.away.filter(gone=True).exclude(id__in=away.beside(trip)):
        return f"This Mac's copies are {away.where(rows)} The camera is only freed after comparing it with them here."
    missing = without_copy(trip, album)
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
    folders.on_its_own(trip)
    if not trip.album_verified_at:
        raise UserError("Confirm the Google Photos album first")
    if reason := lock(trip):
        raise UserError(reason)


class OnCard:
    """One file of a photo on a card: the photo's own, with an empty `ending`, or one that belongs to it. `path` is the Mac's copy and `sha` what both have to be."""
    def __init__(self, m, ending, origin, path, sha, size):
        self.m, self.ending, self.origin, self.path, self.sha, self.size, self.name = m, ending, origin, path, sha, size, Path(origin).name
        # `look_of` when it was compared.
        self.look = None

    def as_compared(self):
        """A quick look, without reading it again."""
        try:
            return self.look is not None and look_of(os.lstat(self.origin)) == self.look
        except OSError:
            return False

    def on_mac(self):
        """Whether the exact original is on this Mac now, as a file of its own. What went to the Trash can be gone at any moment, so it doesn't count."""
        return files.own(self.path) and hash_there(self.path) == self.sha

    def missing(self):
        """Whether it's surely not there, and not only hard to read."""
        try:
            os.lstat(self.origin)
        except (FileNotFoundError, NotADirectoryError):
            return True
        except OSError:
            pass
        return False


def files_of(m, source, kinds):
    """The files a photo still has on this card, with the photo's own last. That one is the most important, and a JPEG without its RAW would come in as a new photo."""
    out = []
    for ending, path, known in companions_there(m, kinds):
        if known:
            if known["source"] == source.id:
                out.append(OnCard(m, ending, known["origin"], path, known["sha"], known["size"]))
        elif m.source_id == source.id and (p := unnoted(m, ending)):
            # What it has to be is what's on the Mac, so only the very same file counts.
            out.append(OnCard(m, ending, str(p), path, files.hash_file(path) if files.own(path) else "", p.lstat().st_size))
    if m.source_id == source.id and not m.source_deleted_at and not m.beside.get("", {}).get("gone"):
        out.append(OnCard(m, "", m.origin, m.path, m.sha256, m.size))
    return out


def near(m, ending):
    """The files next to a RAW on the card that have its name and this ending. None if its folder isn't there to look in."""
    try:
        return [p for p in Path(m.origin).parent.iterdir() if p.suffix.lower() == ending and pairs.stem(p) == Path(m.origin).stem.lower()]
    except OSError:
        return None


def unnoted(m, ending):
    """The one such file. Nothing if there are more, because then it can't be told which."""
    found = near(m, ending)
    return found[0] if found and len(found) == 1 else None


def same_as_mac(f, root):
    try:
        f.look = look_of(os.lstat(f.origin))
        return bool(f.sha) and apart(f, root) and hash_there(f.origin) == f.sha and f.on_mac()
    except OSError:
        return False


def note_gone(m, ending, kinds):
    """Note that a file isn't on the card anymore. The photo itself is only done once nothing of it is left there."""
    now = datetime.now()
    m.beside = {**m.beside, ending: {**m.beside.get(ending, {}), "gone": now.isoformat()}}
    if m.beside.get("", {}).get("gone") and not companions_there(m, kinds):
        m.source_deleted_at = m.source_deleted_at or now
    m.save(update_fields=["beside", "source_deleted_at"])


def note_missing(m, source, kinds):
    """After its RAW was deleted from this card, what isn't next to where that was isn't there either."""
    for ending, _, known in companions_there(m, kinds):
        if known and known["source"] == source.id and OnCard(m, ending, known["origin"], "", "", 0).missing() and Path(known["origin"]).parent.is_dir() or not known and near(m, ending) == []:
            note_gone(m, ending, kinds)


def camera_line(m):
    return f"{m.size}\t{m.origin}"


def on_mac(m):
    try:
        return OnCard(m, "", m.origin, m.path, m.sha256, m.size).on_mac()
    except OSError:
        return False


def apart(f, root):
    """Whether the card's file is a real one on that card, and the Mac's copy is another one somewhere else."""
    here, there = Path(f.path), Path(f.origin)
    try:
        return (not there.is_symlink() and there.resolve(strict=True).is_relative_to(root)
                and not linked.within(here.resolve(), root) and not os.path.samefile(here, there))
    except OSError:
        return False


def on_card(source, items, tick):
    """What can go from a card, as {photo: its files}, and why others stay, as {photo: reason}.

    A photo goes as a whole or not at all. If its JPEG isn't the same as the Mac's, the RAW stays next to it, so the card keeps a pair that's complete.
    """
    root, kinds, good, why = Path(source.location).resolve(), dict(source.trip.sources.values_list("id", "kind")), {}, {}
    for m in items:
        tick(m)
        doubt = next((e for e, _, known in companions_there(m, kinds) if not known and m.source_id == source.id and len(near(m, e) or ()) > 1), None)
        every = files_of(m, source, kinds)
        there = [f for f in every if not f.missing()]
        gone = next((f for f in every if f not in there), None)
        bad = next((f for f in there if not same_as_mac(f, root)), None)
        if doubt:
            why[m] = f"There's more than one {doubt} file next to it, and the app can't tell which one this Mac has, so all of them stay"
        elif there and gone:
            # Cards of one camera have the same name, and it can save a RAW on one and its JPEG on the other.
            why[m] = f"{gone.name} isn't on this card. It may be on another card, so all of it stays"
        elif there and not bad:
            good[m] = there
        elif there:
            both = "so it stays" if len(there) == 1 else "so both stay" if len(there) == 2 else "so all of them stay"
            why[m] = f"{'The file there' if not bad.ending else f'{bad.name} next to it'} isn't the same as the copy on this Mac, {both}"
        elif m.source_deleted_at:
            note_missing(m, source, kinds)
    return good, why


def on_camera(source, items, tick):
    """The photos whose file on a USB camera and copy on the Mac are both identical to what was imported. What comes over USB has no files next to it."""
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


def survey(trip, by, tick, cameras=lambda m: True):
    """Every file of each photo, wherever it still is, before anything is deleted: {photo: [(source, file)], its own file last} and {photo: why all of it stays}.

    One that isn't the same, can't be read or is on a card that isn't here keeps the others, on whatever card or camera they are. `cameras` says for which
    photos a USB camera is asked, because it has to hand over each file.
    """
    kinds, good, why, errors = dict(trip.sources.values_list("id", "kind")), {}, {}, []
    for source, mine in by:
        there = [m for m in mine if m.source_id == source.id and not m.source_deleted_at and not m.beside.get("", {}).get("gone")]
        if source.kind == Source.CARD and Path(source.location).is_dir():
            found, bad = on_card(source, mine, tick)
            why.update(bad)
        elif source.kind == Source.CARD:
            found = {}
            why.update({m: f"{'Part of it' if len(m.companions) else 'It'} is on {source.label}, which isn't connected, so all of it stays" for m in mine
                        if m in there or any(known.get("source", m.source_id) == source.id for _, _, known in companions_there(m, kinds))})
        else:
            ask, found = [m for m in there if cameras(m)], {}
            try:
                found = {m: [OnCard(m, "", m.origin, m.path, m.sha256, m.size)] for m in on_camera(source, ask, tick)} if ask else {}
            except UserError as e:
                errors.append(e)
            why.update({m: f"Its file on {source.label} isn't the same as the copy on this Mac or can't be read, so all of it stays" for m in ask if m not in found})
        for m, files_ in found.items():
            good.setdefault(m, []).extend((source, f) for f in files_)
    good = {m: sorted(found, key=lambda x: x[1].ending == "") for m, found in good.items() if m not in why}
    if errors and not good:
        raise errors[0]
    return good, why


def by_source(trip, items):
    """[(source, photos with a file there)]. A JPEG that came later can be on another card than its RAW."""
    sources, out = {s.id: s for s in trip.sources.filter(kind__in=FREES)}, {}
    for m in items:
        for i in {m.source_id, *(known["source"] for _, _, known in companions_there(m, {i: s.kind for i, s in sources.items()}) if known)}:
            out.setdefault(sources[i], []).append(m)
    return list(out.items())


def ticker(progress, total):
    seen = 0

    def tick(m):
        nonlocal seen
        progress(seen, total, m.filename)
        seen += 1
    return tick


def check(trip, progress):
    """Compare every camera file with the Mac's copy, byte for byte. Deletes nothing."""
    recover_card(trip)
    problems = []
    google.verify(trip)
    unlocked(trip)
    by = by_source(trip, freeable(trip).select_related("source"))
    good, why = survey(trip, by, ticker(progress, sum(len(mine) for _, mine in by)))
    which = {m.id: [f.ending for _, f in found] for m, found in good.items()}
    problems += [{"file": m.filename, "problem": reason} for m, reason in why.items() if m.companions]
    # One whose RAW went before is only looked at in case its JPEG is still there.
    skipped = {m.id for _, mine in by for m in mine if m not in good and not m.source_deleted_at}
    return {"ids": sorted(which), "files": which, "count": sum(map(len, which.values())), "skipped": len(skipped), "bytes": sum(f.size for found in good.values() for _, f in found), "problems": problems,
            "token": sign(trip, which, 0)}


def sign(trip, which, step):
    return signing.dumps({"trip": trip.id, "which": {str(i): e for i, e in which.items()}, "step": step}, salt="cleanup", compress=True)


def signed(token):
    """What a token stands for, as {photo: endings of its files}."""
    return {int(i): e for i, e in signing.loads(token, salt="cleanup", max_age=900)["which"].items()}


def confirm(trip, ids, token, answer):
    """Three separate confirmations, each only valid after the one before it, for 15 minutes."""
    try:
        t = signing.loads(token, salt="cleanup", max_age=900)
    except signing.BadSignature:
        raise UserError("That check has expired. Run it again.")
    which = {int(i): e for i, e in t["which"].items()}
    if t["trip"] != trip.id or set(which) != set(ids) or not trip.album_verified_at:
        raise UserError("The list changed since the check. Run it again.")
    unlocked(trip)
    step = t["step"] + 1
    if step == STEPS and answer.strip() != trip.name:
        raise UserError(f"Type the trip name exactly: {trip.name}")
    if step < STEPS and answer != "yes":
        raise UserError("Not confirmed")
    return step, sign(trip, which, step)


def look_of(st):
    """What tells one file from another, and whether it was written to."""
    return st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns


def look_now(path):
    try:
        return look_of(os.lstat(path))
    except OSError:
        return None


def remove_from_card(f, root, disk, named=""):
    """Delete one file from the card, compared once more while it's held open. Returns why not, or an empty string.

    A name can get another file at any moment, also after the last look. So the file first gets a hidden name that nobody else knows, and what has that name
    then is compared with the one that's held open. Only that one is deleted. Any other gets its name back. It's written down first, with `named` from `disk_of`,
    see `recover_card`.
    """
    changed = "It changed while it was being compared, so it was left alone"
    if not apart(f, root):
        return "It isn't on the card anymore, or the Mac's copy isn't a file of its own"
    there = Path(f.origin)
    folder = os.open(there.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        with open(os.open(there.name, os.O_RDONLY | os.O_NOFOLLOW, dir_fd=folder), "rb") as held:
            before = look_of(os.fstat(held.fileno()))
            if before[0] != disk:
                return "Another card is there now"
            mac = look_of(os.lstat(f.path))
            if files.hash_on_disk(held) != f.sha or not f.on_mac():
                return "Didn't match the copy on this Mac, so it was left alone"
            now = [look_of(os.fstat(held.fileno())), look_of(os.stat(there.name, dir_fd=folder, follow_symlinks=False)), look_of(os.lstat(there))]
            if now != [before] * 3 or os.stat(root).st_dev != disk:
                return changed
            hidden = there.with_name(f".deleting-{secrets.token_hex(6)}{there.suffix}")
            action = Action.objects.create(trip=f.m.trip, kind="card", details={"origin": str(there), "hidden": str(hidden), "sha": f.sha, "disk": named, "done": False})
            why = changed
            try:
                files.give_name(there, hidden)
                claimed, mine = (look_of(st) for st in (os.stat(hidden.name, dir_fd=folder, follow_symlinks=False), os.fstat(held.fileno())))
                # On a card a file's number can change with its name, so both are asked for it now.
                # And the Mac's copy once more, because reading a large file took a while.
                if claimed == mine and mine[2:] == before[2:] and look_of(os.lstat(f.path)) == mac:
                    os.remove(hidden.name, dir_fd=folder)
                    why = ""
            except OSError as e:
                why = e.strerror or str(e)
            return " ".join(filter(None, [why, settle_card(action, deleted=not why)[0]]))
    finally:
        os.close(folder)


def disk_of(folder):
    """What tells the disk a folder is on from another one, or "" when macOS doesn't say. Two cards of one camera have the same name and the same folders."""
    at = drives.device(folder)
    d = next((d for d in drives.found(quick=True) if at is not None and drives.device(d["path"]) == at), None)
    return f"{d['id']} {shutil.disk_usage(d['path']).total}" if d and d["id"] else ""


def settle_card(action, deleted=False):
    """Give a file on a card its name back if it still has the hidden one. Returns (what the owner has to do if that can't be done now, what became of it).

    That's only the end of it if this very file was seen again, or if it's surely that card and the file isn't on it.
    """
    about = action.details
    origin, hidden = Path(about["origin"]), Path(about["hidden"])
    found, became = False, ""
    if not deleted and os.path.lexists(hidden):
        try:
            name = files.give_free_name(hidden, origin.parent, origin.name).name
            found, became = True, "It has its name on the card back" if files.same(name) == files.same(origin.name) else f"It's on the card as {name}, because another file had its name by then"
        except OSError:
            pass
    if not (deleted or found):
        try:
            found = files.hash_file(origin) == about.get("sha")
        except OSError:
            pass
        if not found and not (about.get("disk") and origin.parent.is_dir() and not os.path.lexists(hidden) and disk_of(origin.parent) == about["disk"]):
            return f"{origin.name} may still be on the card with a hidden name. Connect the card and check it again, then it gets its name back.", ""
        became = "It's on the card as it was" if found else f"It isn't on the card anymore. If this is another card, look for {hidden.name} on the right one"
    about["done"] = True
    action.save(update_fields=["details"])
    return "", became


def on_card_hidden(trip):
    """Names of files that were about to be deleted from a card when the app closed or the card was pulled out."""
    return [Path(origin).name for origin in trip.actions.filter(kind="card", details__done=False).values_list("details__origin", flat=True)]


def recover_card(trip):
    """Settle those whose card is there, and say what became of each."""
    for action in trip.actions.filter(Q(details__done=False) | Q(details__formatted=True), kind="card").order_by("id"):
        if action.details.pop("formatted", False):
            if not os.path.lexists(action.details["hidden"]):
                continue
            # The owner said it's formatted, and it isn't.
            action.details["done"] = False
            action.save(update_fields=["details"])
        with transaction.atomic():
            left, became = settle_card(action)
            if not left:
                tell.say(trip, [{"file": Path(action.details["origin"]).name, "problem": f"Deleting it from the card was interrupted. {became}"}])


def card_formatted(trip):
    """The owner says that the card with those is formatted, which the app can't see itself. One that's there after all gets its name back first."""
    recover_card(trip)
    for action in trip.actions.filter(kind="card", details__done=False):
        if not os.path.lexists(action.details["hidden"]):
            action.details |= {"done": True, "formatted": True}
            action.save(update_fields=["details"])
    return {"ok": True}


def erase(trip, which, progress):
    """Delete checked files from the card or camera, comparing each with the Mac's copy once more first. `which` is {photo: endings of its files}, as confirmed."""
    which = {int(i): set(e) for i, e in which.items()}
    recover_card(trip)
    problems = []
    google.verify(trip)
    gone, known, users = 0, None, InUse()

    def allowed():
        """Someone can change a choice at any moment, so this is asked before every single file. It only takes long when something did change."""
        nonlocal known
        now = Trip.objects.values_list("revision", "mode", "album_verified_at").get(id=trip.id)
        if now != known:
            unlocked(trip)
            known = now

    def mark(m, ending=""):
        nonlocal gone
        note_gone(m, ending, kinds)
        gone += 1

    def left(m, why):
        problems.append({"file": m.filename, "problem": why})

    allowed()
    kinds, by = dict(trip.sources.values_list("id", "kind")), by_source(trip, freeable(trip).filter(id__in=which).select_related("source"))
    cards = {s.id: (root := Path(s.location).resolve(), *((os.stat(root).st_dev, disk_of(root)) if root.exists() else (None, ""))) for s, _ in by if s.kind == Source.CARD}
    whose = {}
    for source, mine in by:
        for m in mine:
            whose.setdefault(m, []).append(source)
    # Everything first, on every card, so what's going bad or was changed shows before anything is gone. A photo that's only on a camera is compared there.
    only_camera = {m for m, sources in whose.items() if [s.kind for s in sources] == [Source.CAMERA]}
    good, why = survey(trip, [(s, [m for m in mine if m not in only_camera]) for s, mine in by], ticker(progress, 2 * sum(len(mine) for _, mine in by)), lambda m: m not in only_camera)
    ready, label = set(only_camera), by[0][0].label if by else ""
    try:
        for n, m in enumerate(m for m in whose if m not in only_camera):
            progress(len(whose) + n, 2 * len(whose), m.filename)
            if reason := why.get(m) or refused(m, good.get(m), which[m.id], users):
                left(m, reason)
                continue
            label = good[m][0][0].label
            for source, f in good[m]:
                if source.kind == Source.CAMERA:
                    # Last, and only once everything that belongs to it is gone from the cards.
                    ready.add(m)
                    continue
                allowed()
                try:
                    reason = remove_from_card(f, *cards[source.id])
                except OSError as e:
                    reason = e.strerror or str(e)
                if reason:
                    # What comes after it stays too, so the RAW is never gone while its JPEG is still there.
                    left(m, f"{f.name}: {reason}" if f.ending else reason)
                    break
                mark(m, f.ending)
            else:
                for source in whose[m]:
                    if source.id in cards and m not in ready:
                        note_missing(m, source, kinds)
        for source, mine in by:
            if source.kind == Source.CAMERA and (mine := [m for m in mine if m in ready and "" in which[m.id]]):
                label = source.label
                erase_from_camera(source, mine, progress, allowed, mark, left)
    except UserError as e:
        # What's gone is gone, so the owner has to hear how many that were.
        problems.append({"file": label, "problem": str(e)})
    return {"deleted": gone, "problems": problems}


def refused(m, found, confirmed, users):
    """Why a photo that was compared can't go all the same, or an empty string."""
    if not found:
        return "It couldn't be found on the card"
    if not {f.ending for _, f in found} <= confirmed:
        return "There's another file next to it since the check, so it was left alone"
    if names := next((names for _, f in found if (names := users.who(f.origin, m.trip, m.id))), ""):
        return f"{names} uses this file on the card, so it was left alone"
    if not all(f.as_compared() for source, f in found if source.kind == Source.CARD):
        return "One of its files changed since it was compared, so all of it was left alone"
    return ""


def erase_from_camera(source, items, progress, allowed, mark, left):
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
                if "path" in out:
                    # It waits for an answer to each file.
                    answer("keep")
                continue
            if "path" in out:
                tick(named[0])
                sha = files.hash_file(out["path"])
                Path(out["path"]).unlink(missing_ok=True)
                looks = {m.id: look_now(m.path) for m in named}
                offered = next((m for m in named if m.sha256 == sha and on_mac(m)), None)
                if offered:
                    allowed()
                    # Once more, because reading a large file took a while.
                    if look_now(offered.path) != looks[offered.id]:
                        offered = None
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
