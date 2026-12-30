"""Moves rejects to the Trash, copies from `Rejects` and linked originals from where they are. Rules 2 and 3 in AGENTS.md say when.

Good to know:
- A Live Photo's halves can come from different imports, so one can be a copy of the app's and the other an original in a linked folder. No button takes both, so
  neither goes (`apart`). Only the photo has a choice: a clip can still have one of its own, said just before it was joined, and that means nothing anymore.
- Notes in `data/to-trash` say which files the helper was asked to move, from before it's asked until all of them are settled.
"""
import hashlib
import json
import os
from contextlib import suppress
from pathlib import Path

from django.conf import settings
from django.core import signing
from django.db import transaction
from django.db.models import Q

from . import choices, files, folders, helper, linked, tell
from .auth import UserError
from .inuse import InUse
from .models import Action, Media, Vote


def rejects(trip):
    """Rejected imports the owner still says no to. One that anybody rescued, or that only someone else rejected, must not go to the Trash."""
    no = choices.confirmed_rejects(trip)
    return trip.media.filter(Q(id__in=no, still=None) | Q(still__in=no), state=Media.REJECTED, managed=True)


def linked_rejects(trip):
    """The same for photos that are read where they are. Nothing moved when the trip was finished, so they have to have been there then, and not been kept."""
    made, no = folders.made_from(trip) or {}, choices.confirmed_rejects(trip)
    there = [int(i) for i, was in made.items() if was[0] == ""]
    return trip.media.filter(Q(id__in=no, still=None) | Q(still__in=no), managed=False, state=Media.ACTIVE, id__in=there)


def units(rows):
    """Photos with the clip that belongs to each, so both go or both stay. [(photo or lone clip, [all of it])]"""
    found = {m.id: m for m in rows}
    return [(m, [m, *(c for c in found.values() if c.still_id == m.id)]) for m in found.values() if m.still_id not in found]


def apart(trip, whole):
    """Whether these are only one half of a Live Photo, while the other is still here and wouldn't go along."""
    ids = {m.id for m in whole}
    return trip.media.filter(Q(id__in=[m.still_id for m in whole if m.still_id]) | Q(still__in=ids)).exclude(state=Media.TRASHED).exclude(id__in=ids).exists()


HALF = "is one half of a Live Photo, and the other half can't go with it"


def linked_files(all_of_it):
    """{path: what has to be in it}, with nothing when the app never read it."""
    return {p: m.sha256 if p == m.path else m.beside.get(Path(p).suffix.lower(), {}).get("sha", "") for m in all_of_it for p in (m.path, *m.companions)}


def linked_places(trip):
    """Rejected originals that could go to the Trash from where they are, by folder, for the owner to read. And how many have to stay, by why."""
    users, others, places, stay, seen, size = InUse(), linked.folders_of_others(trip), {}, {}, {}, 0
    for m, all_of_it in units(linked_rejects(trip)):
        known = linked_files(all_of_it)
        why = HALF if apart(trip, all_of_it) else next((w for p in known if (w := linked.refusal(p, trip, users, {x.id for x in all_of_it}, others))), "")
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
        if any(Path(x.path).parent.name != "Rejects" for x in whole) or apart(trip, whole):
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
    if apart(trip, all_of_it):
        return f"{m.filename} {HALF}, so it stays"
    for p, sha in files_.items():
        if why := linked.refusal(p, trip, users, {x.id for x in all_of_it}, others):
            return f"{Path(p).name} {why}, so it stays"
        if not sha:
            return f"The app never noted what's in {Path(p).name}, so all of it stays. Import the folder again, then try once more"
        before[p] = files.look_of(os.lstat(p))
        if files.hash_file(p) != sha:
            return f"{Path(p).name} was changed since the app read it, so all of it stays. To let it go anyway, import the folder again first"

    def unchanged():
        return before if all(not linked.refusal(p, trip, users, {x.id for x in all_of_it}, others) and files.look_of(os.lstat(p)) == before[p] for p in files_) else None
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
        before[p] = files.look_of(os.lstat(p))
        if files.hash_file(p) != (own[p].sha256 if p in own else sums[p]):
            return f"{Path(p).name} is another file now, so it stays in Rejects"

    def unchanged():
        return before if all(files.own(p) and files.look_of(os.lstat(p)) == before[p] for p in paths) else None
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
            if moved:
                # There and back again, before it's saved that this is over.
                files.settled(*folders_of(paths))
            action.details.update(done=True, to=moved)
            action.save()
    except UserError:
        recover(trip)
        raise
    forget(action.id)
    return why


def folders_of(paths):
    return {Path(p).parent for p in paths}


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
    with helper.holding(lock()):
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


def lock():
    """What the helper holds while it moves files."""
    return settings.DATA_DIR / "trash.lock"


def helper_done():
    """Wait until no helper that the app left behind moves files anymore. Before that, looking where they are says nothing."""
    if not helper.let_go(lock()):
        raise UserError("The Mac is still moving files to the Trash. Wait a moment, then try again.")


def forget(key):
    sent_note(key).unlink(missing_ok=True)


def missing(note, paths):
    """The ones that aren't where they were, also when another file has the name by now."""
    def here(p):
        try:
            return p not in note["to"] or list(files.look_of(os.lstat(p))[2:]) == list(note["looks"][p][1:])
        except (OSError, KeyError):
            return False
    return [p for p in paths if not os.path.lexists(p) or not here(p)]


def bring_back(note, paths):
    """Put these files back, if it's noted where they went and that's still the very same file there. Returns the ones that are still gone."""
    def same_one(p):
        try:
            return list(files.look_of(os.lstat(note["to"][p]))[1:]) == list(note["looks"][p])
        except (OSError, KeyError):
            return False
    note = {**note, "to": {**arrived(note, [p for p in paths if p not in note["to"]]), **note["to"]}}
    put_back({p: note["to"][p] for p in paths if same_one(p)})
    return missing(note, paths)


def arrived(note, paths):
    """Where files are that the helper moved without anybody left to hear it: next to the ones it did tell of, if this app may look there. By the file itself, as
    it was noted before, and never by its name."""
    looks, out = {tuple(note["looks"][p]): p for p in paths if p in note["looks"] and not os.path.lexists(p)}, {}
    for folder in {Path(to).parent for to in note["to"].values() if to} if looks else ():
        with suppress(OSError):
            for at in os.scandir(folder):
                with suppress(OSError):
                    if p := looks.get(files.look_of(at.stat(follow_symlinks=False))[1:]):
                        out[p] = at.path
    return out


def is_other(path, look):
    """Whether a file in the Trash isn't the one that was meant. The helper looks too, and this app may not be allowed to look in there."""
    try:
        return files.look_of(os.lstat(path)) != look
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
    left = list(trip.actions.filter(kind="trash", details__done=False).order_by("id"))
    if left:
        helper_done()
    for action in left:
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
                # Both what moved before the app closed, and what came back just now.
                files.settled(*folders_of(paths))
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
