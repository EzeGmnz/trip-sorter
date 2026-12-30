"""Moves a finished trip's photos from this Mac to its Trash, once their copies on an external drive were read again, and brings them back.

Afterwards the drive has the only original, so nothing here trusts what was true before. A file goes only while the drive is held open, right after
both files were read and are the same, and only if no other photo of any trip uses it. Everything the drive doesn't have stays. One photo at a time,
with the files next to it and a Live Photo's clip, or one file in Album. The owner says yes to exact files with exact contents, and what arrives in the
Trash has to be the very file that was read, or all of it comes back. Each file is written down first (`Away`), and `recover` settles what an interruption
left. Nothing on the drive is ever changed.

Originals in a folder the trip is linked to only go if the owner includes them, and only from where `linked.refusal` lets a rejected one go too.

Good to know:
- A photo that only a drive has is `Media.AWAY`, with a row in `Away` for each of its files. It's shown, sorted and searched like any other, because
  previews stay. So leave out `TRASHED` to get what the owner sees, and ask for `ACTIVE` only to open files. Anything new that needs an original calls
  `needed`.
- Finishing, undoing and uploading refuse while files they need are away, before touching anything: to them those files would look deleted. A photo that
  became a No can stay away, so a drive that's lost for good doesn't block a trip forever.
- Only the owner brings photos back, on the Finish page or with Put Back in the Trash, which `recover` notices.
- An edited photo of Album that can't be brought back stays in `Away` until the owner goes on without it. One the app made is forgotten, because finishing
  makes it again (`made_again`). A file that stood next to a photo that's here again holds nothing up either, but stays listed (`beside`). Once nothing
  else is needed from a drive, the trip isn't finished anymore (`let_go`), or an upload would take those photos out of Google's album.
- `SORTER_RANDOM=60 uv run python manage.py test media.tests.test_away.RandomTest` archives, changes, removes and brings back for a minute, while the app
  closes and the drive is pulled out at random. It prints its seed, and `SORTER_SEED` repeats one. Run it after changing this file, `archive.py` or how
  files move.
"""
import hashlib
import json
import os
import shutil
import stat
import time
from pathlib import Path

from django.conf import settings

from django.core import signing
from django.db import transaction
from django.db.models import Q, Sum

from . import archive, camera, choices, drives, files, folders, helper, importer, linked, stop, system, tell, trash
from .auth import UserError
from .drives import Drive
from .files import same
from .inuse import InUse
from .models import Archive, Archived, Away, Job, Media, Source, Trip, Vote

ALBUM, ORIGINAL, BESIDE = Archived.ALBUM, Archived.ORIGINAL, Archived.BESIDE
STEPS, SALT = 3, "away"
# How many seconds after the last file went to the Trash each is looked at once more. An app that had one open can still save it there.
LATE = 1
# How many files of a kind that stays are listed by name.
NAMED = 50


# What's away

def names(rows):
    """Which drives have these files, in words."""
    return " and ".join(Archive.objects.filter(files__away__in=rows).order_by("id").values_list("name", flat=True).distinct())


def where(rows):
    return f"only on {names(rows)}. Connect it, then bring the photos back on the Finish page."


def needed(m):
    """Raises UserError when something needs the original of a photo that's only on a drive."""
    if m.state == Media.AWAY:
        raise UserError(f"The original is {where(m.away.all())}")


def good_there(m):
    """Whether the original that's only on a drive was read there just now, and is what was imported. Not if that drive isn't connected."""
    row = m.away.filter(gone=True, path=m.path, copy__sha256=m.sha256).select_related("copy__archive").first()
    if not row:
        return False
    try:
        with Drive(archive.connected(row.copy.archive)) as held:
            good = drives.hash_there(held.folder(row.copy.archive.folder, make=False) / row.copy.path) == m.sha256
            held.there()
            return good
    except (OSError, UserError):
        return False


def all_here(rows):
    """Raises UserError while any of these files are only on a drive, before something that needs them or would take them for deleted ones."""
    if n := rows.count():
        raise UserError(f"{n:,} {'file' if n == 1 else 'files'} of this trip {'is' if n == 1 else 'are'} {where(rows)}")


def made(trip):
    """The sums of everything the app ever made for this trip."""
    return {c["sha256"] for a in folders.finishes(trip) for c in a.details["created"]}


def made_again(trip):
    """The app's own copies in Album that aren't needed from a drive, because their originals are here and finishing makes them again. As ids of rows."""
    rows, known = trip.away.filter(gone=True, copy__role=ALBUM).exclude(media__state=Media.AWAY).select_related("copy", "media"), made(trip)
    return [r.id for r in rows if r.copy.sha256 in known and (not r.media or os.path.exists(r.media.path))]


def beside(trip):
    """Files that stood next to a photo that's here itself, like notes from Lightroom. Nothing waits for those, but they're still only on a drive, so they stay
    listed until they're back or the owner goes on without them. As ids of rows."""
    rows = trip.away.filter(gone=True, copy__role=BESIDE).exclude(media__state=Media.AWAY).select_related("media")
    return [r.id for r in rows if r.media.state == Media.TRASHED or os.path.exists(r.media.path)]


def still_needed(trip, live, votes):
    """What finishing needs from a drive. A photo that's a No by now can stay there, so a drive that's lost doesn't stop everything for good. What was in
    Album for it isn't needed anymore."""
    no = [m.id for m in live if m.state == Media.AWAY and votes.get(m.still_id or m.id) == Vote.REJECT]
    rows = trip.away.exclude(media__in=no).exclude(id__in=[*made_again(trip), *beside(trip)])
    # A title picture alone is only made again.
    return rows if not no or rows.exclude(media=None).exists() else rows.none()


def before_finish(trip, live, votes):
    """Everything that's kept has to be here to make the folders."""
    all_here(still_needed(trip, live, votes))
    trip.away.filter(copy__role=ALBUM).delete()


def let_go(trip):
    """Once nothing is needed from a drive anymore, what was in Album is only made again. It isn't there until then, so the trip isn't finished now, and an
    upload can't take those photos out of the album in Google."""
    if not still_needed(trip, trip.media.filter(state=Media.AWAY), choices.decided(trip)).exists() and trip.away.filter(id__in=made_again(trip)).delete()[0]:
        trip.finished_at = trip.album_verified_at = None
        trip.save(update_fields=["finished_at", "album_verified_at"])


# Finding out what may go

class Unit:
    """What goes together or not at all: a photo with the files next to it and its clip, or one file in Album."""

    def __init__(self, key, name, m=None):
        self.key, self.name, self.wishes, self.linked, self.ids = key, name, [], {}, set()
        # Notes that stay, because they can be about another photo too.
        self.leaves = set()
        if m and not m.managed:
            # A photo that's read where it is: {file: what the app read in it}, and the photos those may belong to.
            all_of_it = [m, m.clip] if hasattr(m, "clip") else [m]
            self.linked, self.ids = trash.linked_files(all_of_it), {x.id for x in all_of_it}

    @property
    def size(self):
        return sum(w.size for w in self.wishes)

    def paths(self):
        return {str(w.source) for w in self.wishes}

    def exact(self):
        """{file: what's in it}, once they were read. That's what the owner says yes to."""
        return {str(w.source): w.sha for w in self.wishes}


def why_stays(m, originals):
    """Why the files of a photo can't go, whatever is on the drive, or an empty string. `originals` is whether the owner included the ones in linked folders."""
    if m.error:
        return "It can't be opened, so nobody can say if this is the good copy"
    if not m.managed and not originals:
        return f"It's an original in {m.source.label}, a folder this trip is linked to, and those weren't included"
    return ""


def units(trip, originals=False):
    """(what could go, [what stays and why])"""
    chosen, _ = archive.picks(trip)
    photos = {m.id: m for m in chosen}
    # The clip of a Live Photo goes with its photo.
    of = {**{i: i for i in photos}, **{m.clip.id: m.id for m in chosen if hasattr(m, "clip")}}
    out, stays = {}, left_behind(trip, photos)
    every = archive.wishes(trip, chosen, True)
    for w in every:
        if w.role == ALBUM:
            if w.media is None and not w.title:
                stays.append({"file": w.name, "problem": "It was put in Album by hand, so the app leaves it there"})
                continue
            key = f"album:{w.path}"
        else:
            key = f"photo:{of[w.media]}"
            if photos[of[w.media]].state == Media.AWAY:
                continue
            if why := why_stays(photos[of[w.media]], originals):
                if w.media in photos and w.role == ORIGINAL:
                    stays.append({"file": photos[w.media].filename, "problem": why})
                continue
            if w.role == BESIDE and not w.look and photos[of[w.media]].managed:
                # It was gone from this Mac before, so there's nothing to move.
                continue
        if key not in out:
            out[key] = Unit(key, w.source.name, None if w.role == ALBUM else photos[of[w.media]])
        if w.unsure:
            out[key].leaves.add(str(w.source))
            stays.append({"file": w.source.name, "problem": "It's copied to the drive, but another photo there has the same name, so it can be about that one"})
            continue
        out[key].wishes.append(w)
    return list(out.values()), stays + importer.shorten(archive.others(trip, every))


def left_behind(trip, picked):
    """Photos that aren't archived, by the reason."""
    votes, found = choices.decided(trip), {}
    for i, name in trip.media.filter(still=None).exclude(state__in=[Media.TRASHED, Media.AWAY]).exclude(id__in=picked).values_list("id", "filename"):
        why = {Vote.REJECT: "It's a reject, so it isn't on the drive", Vote.MAYBE: "It's marked not sure, so it isn't on the drive", None: "It isn't sorted yet"}.get(
            votes.get(i), "It was chosen after the trip was finished")
        found.setdefault(why, []).append(name)
    out = []
    for why, those in found.items():
        out += [{"file": name, "problem": why} for name in those[:NAMED]]
        if more := len(those) - NAMED:
            out += [{"file": f"{more:,} more", "problem": why, "more": more}] if more > 0 else []
    return out


class Comparing:
    """An archive on a drive that's held open, and what's on this Mac."""

    def __init__(self, trip, a, held):
        held.folder(a.folder, make=False)
        self.trip, self.held, self.work, self.users = trip, held, archive.Copying(a, held), InUse()

    def refused(self, unit):
        """Why a photo's files can't go from where they are, or an empty string. For originals in a linked folder it's the same rule as for rejected ones."""
        if unit.linked:
            others = linked.folders_of_others(self.trip)
            return next((f"{Path(p).name} {why}, so it stays" for p in unit.linked if (why := linked.refusal(p, self.trip, self.users, unit.ids, others))), "")
        # A file of the app can be in a folder that a trip reads, also this one. It may have been left out there as a duplicate, so no photo says so.
        reads = list(Source.objects.filter(managed=False).values_list("trip__name", "location"))
        return next((f"{Path(p).name} is in a folder that {name} is linked to, so it stays" for p in sorted(unit.paths()) for name, folder in reads if linked.within(p, folder)), "")

    def compare(self, unit):
        """Read both copies of every file. Returns (why it stays, or an empty string, [(file, its copy on the drive, how both looked)])."""
        out, copies = [], self.work.copies
        try:
            if why := self.refused(unit):
                return why, []
            for w in unit.wishes:
                self.held.there()
                if unit.linked:
                    if not unit.linked.get(str(w.source)):
                        return f"The app never noted what's in {w.source.name}. Import the folder again, then check once more", []
                elif not files.own(w.source):
                    return f"{w.source.name} isn't there as a file of its own", []
                if self.held.shares([w.source]):
                    return f"{w.source.name} is on the same disk as the archive, so there's no other copy", []
                me = None if w.role == ALBUM else w.media
                if names := self.users.who(w.source, self.trip, me):
                    return f"{names} uses {w.source.name} too", []
                before = files.look_of(os.lstat(w.source))
                sha = files.hash_file(w.source)
                if unit.linked and unit.linked[str(w.source)] != sha:
                    return f"{w.source.name} was changed since the app read it. Import the folder again and archive again first", []
                if w.sha and w.sha != sha and w.role == ORIGINAL:
                    return f"{w.source.name} isn't the file that was imported anymore", []
                w.sha = sha
                rows = copies.of(w)
                if not rows:
                    return f"{w.source.name} changed since it was archived, or wasn't archived yet. Archive again first", []
                row = next((r for r in rows if self.work.state(r, read=True) == archive.SAME), None)
                self.held.there()
                if not row:
                    return f"The copy of {w.source.name} on the drive is missing or different", []
                copies.taken.add(row.id)
                out.append((w, row, before, files.look_of(os.lstat(self.work.home / row.path))))
        except drives.Gone:
            raise
        except (OSError, UserError) as e:
            self.held.there()
            return (e.strerror if isinstance(e, OSError) else "") or str(e) or type(e).__name__, []
        return "", out

    def unchanged(self, unit, found):
        """{path: how it looked when it was read}, if nobody wrote to either copy since and the one on the drive still is on it. Nothing otherwise."""
        try:
            self.held.there()
            if any(archive.new_sidecar(w.source, unit.paths() | unit.leaves) for w in unit.wishes if w.role == ORIGINAL):
                return None
            same_still = not self.refused(unit) and not self.held.shares([w.source for w, *_ in found]) and all((unit.linked or files.own(w.source)) and files.look_of(os.lstat(w.source)) == here and files.look_of(os.lstat(self.work.home / row.path)) == there
                                                        and self.held.holds(os.lstat(self.work.home / row.path)) for w, row, here, there in found)
        except OSError:
            return None
        return {str(w.source): here for w, _, here, _ in found} if same_still else None


def ready(trip, archive_id):
    """(the archive, its drive) if this trip's files could go at all. Raises UserError otherwise."""
    trip.refresh_from_db()
    folders.on_its_own(trip)
    if not trip.finished_at:
        raise UserError("Finish the trip first")
    a = trip.archives.get(id=archive_id)
    if not a.archived_at or not a.originals:
        raise UserError("Archive the album and the originals first")
    # Also that it's an external one still, and not where the photos came from.
    return a, drives.usable(trip, a.drive)


def check(trip, progress, archive_id, originals=False):
    """Read everything here and on the drive, and say what may go and what stays. Moves nothing. Returns (what the owner hears, {unit: its exact files}).

    With `originals` also those in linked folders. The owner sees which folders, before saying yes to any of it."""
    recover(trip)
    a, d = ready(trip, archive_id)
    every, stays = units(trip, originals)
    good, size, count, places, out = {}, 0, 0, {}, {"stopped": False}
    with Drive(d) as held:
        look = opened(trip, a, held)
        try:
            for n, u in enumerate(every):
                stop.check()
                progress(n, len(every), u.name)
                why, _ = look.compare(u)
                if why:
                    stays.append({"file": u.name, "problem": why})
                else:
                    good[u.key] = u.exact()
                    size, count = size + u.size, count + len(u.wishes)
                    # What belongs to a photo can be in another folder than the photo.
                    for w in u.wishes if u.linked else ():
                        folder = str(w.source.parent)
                        at = places.setdefault(folder, {"folder": folder, "synced": linked.synced(folder), "files": 0, "size": 0})
                        at["files"], at["size"] = at["files"] + 1, at["size"] + w.size
        except stop.Stopped:
            return {"stopped": True, "problems": [], "archive": a.id}, {}
    left = [{**p, "left": True} for p in stays]
    return {**out, "files": count, "bytes": size, "problems": left, "archive": a.id, "places": list(places.values())}, good


def opened(trip, a, held):
    linked.in_package.cache_clear()
    try:
        return Comparing(trip, a, held)
    except FileNotFoundError:
        raise UserError(f"{a.folder} isn't on {held.name}. If you moved or renamed it, put it back, then try again.") from None


# Three confirmations, like for a camera

def digest(units):
    """Names every file that was checked, with what was in it and what it belongs to."""
    return hashlib.sha256(json.dumps(units, sort_keys=True).encode()).hexdigest()


def sign(trip, job, step):
    """Names one check of one finish, and how often the owner said yes. What was found stays on this Mac, so nobody can hand in another list."""
    return signing.dumps({"trip": trip.id, "check": job.id, "archive": job.params["archive"], "files": digest(job.params["units"]), "made": str(trip.finished_at), "step": step}, salt=SALT)


def confirm(trip, token, answer):
    """Returns (step, the next token, the check). Each is only valid after the one before it, for 15 minutes."""
    try:
        t = signing.loads(token, salt=SALT, max_age=900)
    except signing.BadSignature:
        raise UserError("That check has expired. Run it again.") from None
    job = trip.jobs.filter(id=t["check"], kind="remove-check", state=Job.DONE).first()
    if not job or t != {"trip": trip.id, "check": job.id, "archive": job.params["archive"], "files": digest(job.params.get("units", {})), "made": str(trip.finished_at), "step": t["step"]}:
        raise UserError("Something changed since the check. Run it again.")
    if not job.params["units"]:
        raise UserError("Nothing can go to the Trash")
    ready(trip, job.params["archive"])
    step = t["step"] + 1
    if step >= STEPS and answer.strip() != trip.name:
        raise UserError(f"Type the trip name exactly: {trip.name}")
    if step < STEPS and answer != "yes":
        raise UserError("Not confirmed")
    return step, sign(trip, job, step), job


# Moving to the Trash

def remove(trip, progress, archive_id, agreed):
    """Move what was checked and confirmed to the Trash: `agreed` is what `check` found. Everything is asked and read once more right before each photo."""
    recover(trip)
    a, d = ready(trip, archive_id)
    known, kept = None, set()
    every, gone, size, problems, out = [u for u in units(trip, True)[0] if u.key in agreed], 0, 0, [], {"stopped": False}

    def allowed(unit):
        """Whether the owner still keeps the photo, asked inside the transaction that votes wait for. Finding out only takes long when something changed."""
        nonlocal known, kept
        now = Trip.objects.values_list("revision", "mode", "finished_at").get(id=trip.id)
        if now != known:
            trip.refresh_from_db()
            known, kept = now, {i for i, c in choices.decided(trip).items() if c in choices.KEPT}
        photos = {w.media for w in unit.wishes if w.media}
        clips = dict(trip.media.filter(id__in=photos).exclude(still=None).values_list("id", "still"))
        return all(clips.get(i, i) in kept for i in photos)
    # It takes a while, and nobody can vote while a photo moves.
    helper.build()
    with Drive(d) as held:
        look = opened(trip, a, held)
        try:
            for n, u in enumerate(every):
                stop.check()
                progress(n, len(every), u.name)
                other = "It isn't what it was when it was checked, so it stays. Check again first"
                why, found = look.compare(u) if u.paths() == agreed[u.key].keys() else (other, [])
                if not why and u.exact() != agreed[u.key]:
                    why = other
                if not why:
                    with stop.after():
                        why = to_trash(trip, look, u, found, allowed)
                if why:
                    problems.append({"file": u.name, "problem": why})
                else:
                    gone, size = gone + len(found), size + u.size
        except stop.Stopped:
            out["stopped"] = True
        except UserError as e:
            # The drive, or the helper: it would go wrong for the others too. What went is on the drive, so the owner hears how much that is.
            if not gone:
                raise
            problems.append({"file": u.name, "problem": str(e)})
    ended, said = look_again(trip)
    gone, size, problems = gone - len(ended), size - sum(r.copy.size for r in ended), problems + said
    progress(len(every), len(every), "")
    return {**out, "removed": gone, "bytes": size, "problems": problems, "archive": a.id}


def to_trash(trip, look, unit, found, allowed):
    """Move one unit, which was read just now. Returns why not, or an empty string."""
    # Written down before anything moves. `recover` settles it if the app closes in between.
    rows = Away.objects.bulk_create([Away(trip=trip, media_id=w.media, copy=row, path=str(w.source), changed=here[-1]) for w, row, here, _ in found])
    paths, key, there = [r.path for r in rows], f"away-{rows[0].id}", set()
    try:
        with transaction.atomic():
            if not allowed(unit):
                why = "Its choice changed just now, so it stays"
            elif not (looks := look.unchanged(unit, found)):
                look.held.there()
                why = "It changed just now, so it stays"
            else:
                moved, why = trash.send(key, paths, looks)
                if not why and moved.keys() != set(paths):
                    why = "It couldn't be moved to the Trash"
                try:
                    look.held.there()
                except drives.Gone as e:
                    # Pulled out in this very moment. The copy was fine, but both have to be sure.
                    why = why or str(e)
                if why:
                    why = " ".join([f"{why}. All of it stays.", *trash.put_back(moved)])
                there = {p for p, to in moved.items() if not why or os.path.lexists(to)}
                if moved:
                    # Nobody looks for these anymore once it's saved where they are.
                    files.settled(*trash.folders_of(paths))
            settle(trip, rows, there)
    except UserError:
        recover(trip)
        raise
    if why or not there:
        # What went keeps its note until `saved_since`.
        trash.forget(key)
    look.held.there()
    return why


def saved_since(trip, key, note):
    """Bring back what an app saved after it had gone to the Trash, because it still had it open. The drive only has the version before, so what was saved is
    nowhere else. What belongs together comes back with it. Then the note is done with. Returns (the rows that ended, what the owner has to hear)."""
    def look(path):
        try:
            return list(files.look_of(os.lstat(path))[1:])
        except OSError:
            # Emptied, or this app may not look in there.
            return None

    def saved(p, at):
        """The very same file, but written to since. If the app closed while it came back, it's in its old place already."""
        now, then = look(at), note["looks"][p]
        return bool(now) and now[0] == then[0] and now != then
    rows = {r.path: r for r in trip.away.filter(path__in=note["to"], gone=True).select_related("copy", "media")}
    changed = [p for p in rows if saved(p, note["to"][p]) or saved(p, p)]
    ended, said = [], []
    if changed:
        trash.put_back({p: note["to"][p] for p in rows if look(note["to"][p])})
        for p, r in rows.items():
            if (now := look(p)) and now[0] == note["looks"][p][0]:
                returned(trip, r, p)
                ended.append(r)
        for p in changed:
            back = rows[p] in ended
            said.append({"file": Path(p).name, "problem": f"An app saved it just after it went to the Trash, so {'it is back where it was' if back else 'put it back from there'}"})
    trash.forget(key)
    return ended, said


def look_again(trip):
    """Once apps had time to finish saving, see if any wrote to a file that's in the Trash now. Returns what `saved_since` does, for all of them."""
    ended, said = [], []
    if keys := [at.stem for at in sorted(trash.sent_note("x").parent.glob("away-*.json"))]:
        time.sleep(LATE)
    for key in keys:
        note = trash.sent(key)
        if note and trip.away.filter(path__in=note["to"], gone=True).exists():
            rows, more = saved_since(trip, key, note)
            ended, said = ended + rows, said + more
    return ended, said


def is_another(path, looks):
    """Whether there's a file at this place that isn't the one that was there when it was written down. One that was saved again in place still is."""
    try:
        return os.lstat(path).st_ino != looks[path][0]
    except (OSError, KeyError):
        return False


def settle(trip, rows, went):
    """Say of each file that was written down whether it's gone, by looking. `went` are the ones that may be in the Trash: if there's another file at their place
    now, the photo's own is still gone."""
    changed = set()
    for r in rows:
        if os.path.lexists(r.path) and (r.path not in went or is_back(r)):
            r.delete()
        elif r.path in went or Path(r.path).parent.is_dir():
            r.gone = True
            r.save(update_fields=["gone"])
        # Otherwise its folder isn't there, which says nothing about the file.
        changed.add(r.media_id)
    states(trip, changed - {None})


def waiting(trip):
    """The files that were handed to the helper and can't be looked at now."""
    paths = [p for at in trash.sent_note("x").parent.glob("away-*.json") for p in (trash.sent(at.stem) or {"looks": ()})["looks"]]
    return list(trip.away.filter(path__in=paths, gone=False).values_list("id", flat=True))


def states(trip, ids):
    """A photo is away as long as its own file is. What stands next to it doesn't count."""
    if not ids:
        return
    away = {(i, same(p)) for i, p in trip.away.filter(media__in=ids, gone=True).values_list("media", "path")}
    for m in trip.media.filter(id__in=ids, state__in=[Media.ACTIVE, Media.AWAY]).only("id", "path", "state"):
        state = Media.AWAY if (m.id, same(m.path)) in away else Media.ACTIVE
        if m.state != state:
            Media.objects.filter(id=m.id).update(state=state)
    choices.touch(trip.id, ids)


def recover(trip):
    """Settle what was on its way to the Trash or back when the app closed, and see what the owner put back from the Trash."""
    left = sorted(trash.sent_note("x").parent.glob("away-*.json"))
    if left:
        trash.helper_done()
    for at in left:
        note = trash.sent(at.stem) or {"looks": {}, "to": {}}
        rows = list(trip.away.filter(path__in=list(note["looks"]), gone=False).select_related("copy", "media"))
        if rows and all(r.path in note["to"] or Path(r.path).parent.is_dir() for r in rows):
            gone, said = trash.missing(note, [r.path for r in rows]), []
            if 0 < len(gone) < len(rows):
                # A photo only goes with everything that belongs to it.
                still = trash.bring_back(note, gone)
                said = [{"file": Path(rows[0].path).name, "problem": f"Moving it to the Trash was interrupted, and {' and '.join(Path(p).name for p in still)} couldn't be put back. "
                         f"It's on {names(trip.away.filter(path__in=still))}, so bring it back from there on the Finish page" if still else
                         "Moving it to the Trash was interrupted, so all of it is back where it was"}]
            files.settled(*trash.folders_of(note["looks"]))
            with transaction.atomic():
                tell.say(trip, said)
                # Only what the helper said it moved, or what isn't there. An original can also have gone right before the app closed, and another file took
                # its place since: then that one is a file of its own.
                settle(trip, rows, {*trash.missing(note, [r.path for r in rows]), *(r.path for r in rows if r.copy.role == ORIGINAL and is_another(r.path, note["looks"]))})
        there = Away.objects.filter(path__in=list(note["looks"]))
        if not there.filter(gone=False).exists() and not there.exclude(trip=trip).exists():
            tell.say(trip, saved_since(trip, at.stem, note)[1])
    if rows := list(trip.away.filter(gone=False).exclude(id__in=waiting(trip)).select_related("copy", "media")):
        # The app closed before the helper heard of these.
        with transaction.atomic():
            settle(trip, rows, ())
    for r in trip.away.filter(gone=True).select_related("copy", "media"):
        if is_back(r):
            returned(trip, r, r.path)
        elif not in_linked(r):
            # What `files.save_stream` was making when the app closed while bringing it back. `importer.clear` does the same in Originals.
            files.part_of(Path(r.path)).unlink(missing_ok=True)


# Bringing back

class Names:
    """For `files.save_stream`: every name that's taken, except that a photo gets its own back."""

    def __init__(self, users, row):
        self.users, self.path, self.media = users, row.path, row.media_id

    def claimed(self, path):
        return same(path) != same(self.path) and self.users.claimed(path)

    def others(self, path):
        return self.users.others(path, self.media)

    def taken(self, path):
        return os.path.lexists(path) or self.claimed(path)


def is_back(row):
    """Whether the file is where it was, like after Put Back in the Trash."""
    try:
        return (files.own(row.path) or in_linked(row) and plain(row.path)) and os.path.getsize(row.path) == row.copy.size and files.hash_file(row.path) == row.copy.sha256
    except OSError:
        return False


def in_linked(row):
    """Whether it's an original from a folder the trip is linked to, and not a file of the app."""
    return row.copy.role != ALBUM and bool(row.media) and not row.media.managed


def plain(path):
    """Whether it's a real file and nothing on the way to it is a link."""
    return stat.S_ISREG(os.lstat(path).st_mode) and Path(path).resolve(strict=True) == Path(path)


def returned(trip, row, path):
    """The file is on this Mac again."""
    files.settled(Path(path).parent)
    with transaction.atomic():
        if row.media_id and row.copy.role != ALBUM and str(path) != row.path:
            m = trip.media.get(id=row.media_id)
            m.path, m.companions = (str(path) if m.path == row.path else m.path), [str(path) if c == row.path else c for c in m.companions]
            m.save(update_fields=["path", "companions"])
        row.delete()
        states(trip, {row.media_id} - {None})


def bring_back(trip, progress, archive_id):
    """Copy what's only on this drive to where it was, compared like every import. The drive keeps its copy."""
    folders.on_its_own(trip)
    away_before = trip.away.count()
    recover(trip)
    a = trip.archives.get(id=archive_id)
    # Originals first, because Album can be made again from them.
    rows = sorted(trip.away.filter(copy__archive=a, gone=True).select_related("copy", "media"), key=lambda r: (r.copy.role == ALBUM, r.id))
    out, problems, total = {"back": away_before - trip.away.count(), "bytes": 0, "stopped": False, "lost": []}, [], len(rows)
    try:
        if rows:
            importer.check_space(sum(r.copy.size for r in rows))
            with Drive(archive.connected(a)) as held:
                fetch(trip, a, held, rows, progress, out, problems)
    except stop.Stopped:
        out["stopped"] = True
    progress(total, total, "")
    return {**out, "problems": problems, "archive": a.id}


def fetch(trip, a, held, rows, progress, out, problems):
    home, users, known = held.path / a.folder, InUse(), made(trip)
    for n, r in enumerate(rows):
        stop.check()
        progress(n, len(rows), Path(r.path).name)
        try:
            held.there()
            path = copy_back(r, home, held, users)
            with stop.after():
                returned(trip, r, path)
            users.add(path, r.media_id, trip.id)
            out["back"] += 1
            out["bytes"] += r.copy.size
        except (OSError, UserError) as e:
            # Pulled out, everything would look missing.
            held.there()
            why = "It isn't on the drive anymore" if isinstance(e, FileNotFoundError) else (e.strerror if isinstance(e, OSError) else "") or str(e) or type(e).__name__
            if r.copy.role == ALBUM and isinstance(e, (UserError, FileNotFoundError)):
                if r.copy.sha256 in known:
                    # Finishing again makes it from its original, so nobody has to wait for this one.
                    r.delete()
                else:
                    # Somebody edited it, and finishing would only make the one without that.
                    out["lost"].append(r.id)
                    why += ". It's a version you edited in Album. " + ("Move the other one somewhere else first, and then bring this one back" if os.path.lexists(r.path) else
                                                                       "If it's still in the Trash, put it back from there")
            elif r.copy.role == BESIDE and isinstance(e, (UserError, FileNotFoundError)):
                out["lost"].append(r.id)
            problems.append({"file": Path(r.path).name, "problem": why})


def lost(archive, connected):
    """What the owner can go on without: edited files of Album, and files that stood next to a photo that's here. Those that the last try couldn't bring back
    from this drive, and while it isn't connected all of them."""
    job = archive.trip.jobs.filter(kind="bring-back", state=Job.DONE, params__archive=archive.id).order_by("-id").first()
    near = beside(archive.trip)
    rows, ids = archive.trip.away.filter(Q(copy__role=ALBUM) | Q(id__in=near), copy__archive=archive), set((job.result or {}).get("lost", []) if job else [])
    if not connected and (here := rows.filter(gone=True, copy__role=ALBUM).exclude(media__state=Media.AWAY)).exists():
        known = made(archive.trip)
        ids |= {i for i, sha in here.values_list("id", "copy__sha256") if sha not in known}
    return rows.filter(id__in=ids if connected else ids | set(near))


def copy_back(row, home, held, users):
    """Copy one file from the drive. It only gets its name if it's exactly what went to the Trash."""
    home_here, there = Path(row.path), home / row.copy.path
    if row.copy.role == ALBUM and os.path.lexists(home_here):
        raise UserError("Another file has its place in Album, so that one was kept. This one is still on the drive")

    def exact(sha):
        if sha != row.copy.sha256:
            raise UserError("What's on the drive is different now, so it wasn't brought back. If this file is still in the Trash, put it back from there and try again")
        return False
    with open(os.open(there, os.O_RDONLY | os.O_NOFOLLOW), "rb") as stream:
        if not held.holds(os.fstat(stream.fileno())):
            raise FileNotFoundError(there)
        system.past_cache(stream)
        if in_linked(row):
            path = to_linked(stream, home_here, exact, Names(users, row))
        else:
            path = files.save_stream(stream, home_here.parent, home_here.name, known=exact, used=Names(users, row))[0]
    os.utime(path, ns=(row.changed, row.changed))
    # It's another file with the same contents, and without this it would look as if the drive didn't have it.
    Archived.objects.filter(id=row.copy_id).update(source=archive.look_here(path))
    return path


def to_linked(stream, path, exact, names):
    """Copy a file back into the owner's own folder. It's made and compared among the app's files first, so nothing half made is ever between theirs."""
    near = next(p for p in path.parents if os.path.lexists(p))
    if near.resolve() != near or not system.on_own_disk(near):
        raise UserError(f"{near} is a link or on another disk now, so it wasn't put there")
    work = settings.DATA_DIR / "back"
    shutil.rmtree(work, ignore_errors=True)
    try:
        made = files.save_stream(stream, work, path.name, known=exact)[0]
        path.parent.mkdir(parents=True, exist_ok=True)
        if made.stat().st_dev != path.parent.stat().st_dev:
            raise UserError(f"{path.parent} is on another disk than the app, so it can't be put there safely. Copy it from the drive yourself")
        out = files.give_free_name(made, path.parent, path.name, names.taken)
        files.sync_folder(path.parent)
        return out
    finally:
        shutil.rmtree(work, ignore_errors=True)


# For the page

def told(a, connected):
    """What's only on this archive's drive."""
    trip, rows = a.trip, a.trip.away.filter(copy__archive=a, gone=True)
    if not rows.exists():
        return {"files": 0, "bytes": 0, "lost": 0, "without": [], "needed": False}
    without = [{"file": Path(r.path).name, "problem": "You edited it in Album" if r.copy.role == ALBUM else "It stood next to a photo that's here", "left": True}
               for r in lost(a, connected).select_related("copy", "media").order_by("path")]
    return {"files": rows.count(), "bytes": rows.aggregate(size=Sum("copy__size"))["size"] or 0, "lost": len(without), "without": importer.shorten(without),
            "needed": still_needed(trip, trip.media.filter(state=Media.AWAY), choices.decided(trip)).filter(copy__archive=a).exists()}


def offered(trip):
    """Where photos that only a drive has can come from instead: the last card, camera or folder that offered some of them, or nothing. One that was just
    asked for them doesn't have the rest."""
    if not trip.away.filter(gone=True, media__state=Media.AWAY).exists():
        return None
    last = {}
    for job in trip.jobs.filter(kind="import", state=Job.DONE).order_by("id"):
        last[job.params.get("source")] = job
    for job in sorted(last.values(), key=lambda j: -j.id):
        if (job.result or {}).get("on_drive") and not job.params.get("away") and (s := trip.sources.filter(id=job.params["source"]).first()):
            return {"source": s.id, "label": s.label}
    return None


def on_camera(trip):
    """Photos that the app could still free from a camera or card. That needs this Mac's copies, so it comes first."""
    return camera.removable(trip).exclude(state__in=[Media.TRASHED, Media.AWAY]).count()
