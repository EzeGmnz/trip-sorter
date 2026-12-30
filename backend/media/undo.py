"""Takes back what finishing did: rejects go back to where they were, and files the app made are removed unless they were edited or are the last good copy.
It also settles what an interruption left, and sets files aside so finishing again doesn't have to make them anew.

Good to know:
- An editor can still have a file open that was set aside in the hidden folder (`workshop`), and save it. So `clear` compares each with the log just before removing it, also
  after an interruption. An edited one gets its name back, or the nearest free one (`put_back`), and is reported. One that can't be read stays.
"""
import hashlib
import logging
import os
import re
import secrets
import stat
from contextlib import suppress
from datetime import datetime
from functools import cached_property
from pathlib import Path

from . import away, choices, files, folders, tell
from .files import same
from .inuse import InUse
from .models import Action, Media, Vote

logger = logging.getLogger(__name__)
# How the hidden folder starts where files are made. They only get their place and their name once they're in the log.
MAKING = ".making"
# For copies of photos that aren't chosen, which stay because their original isn't good.
KEPT = "Kept copies"


def workshop(trip):
    """A new hidden folder in the trip to make files in. Its name can't be guessed, and it's in the log before the folder is there, so only the app's own is ever cleared."""
    return files.photo_dir(trip) / f"{MAKING}-{secrets.token_hex(8)}"


class Originals:
    """Asked before a copy that the app made is removed for good. If its photo's original isn't there and good now, that copy can be the last one, so it stays.

    It stays where it is as long as its photo is chosen for that. Otherwise it goes to a folder of its own, where it's never uploaded or shared."""

    def __init__(self, trip):
        self.trip, self.photos, self.sums, self.names = trip, {}, {}, {}
        self.folder = files.photo_dir(trip) / KEPT

    @cached_property
    def votes(self):
        return choices.decided(self.trip)

    def in_place(self, c, details):
        """Whether a copy that has to stay can do that where it is."""
        ids, path = self.made_from(c, details), Path(c["path"])
        wanted = [Vote.SHARE] if path.is_relative_to(files.photo_dir(self.trip) / "Share") else choices.KEPT
        # A Live Photo's clip has no choice of its own.
        return path.parent == self.folder or bool(ids) and all((m := self.photos.get(i)) and (m.still_id or self.votes.get(i) in wanted) for i in ids)

    def said(self, c, details, why, now=None):
        """What the owner hears about a copy that stays. Nothing about one that was kept before. `now` is where it went."""
        if Path(c["path"]).parent == self.folder:
            return []
        so = f"a copy the app made of it is in {KEPT} now" if now and now.parent == self.folder else "the copies the app made of it stay"
        return [{"file": why["file"], "problem": f"{why['problem']}, so {so}"}]

    def missing(self, c, details):
        """The photo whose original isn't good and why, for a file from the log that has to stay, or None. `details` is the finish that made it."""
        ids = self.made_from(c, details)
        if ids is None:
            return None
        for i in ids:
            if i not in self.photos:
                self.photos[i] = Media.objects.filter(id=i).first()
        if not ids or None in (found := [self.photos[i] for i in ids]):
            return {"file": Path(c["path"]).name, "problem": "The app can't tell which photo this was made from"}
        return next(({"file": m.filename, "problem": why} for m in found if (why := self.why(m))), None)

    def made_from(self, c, details):
        """The ids of its photos. None for a title picture or a list, which can always be made again, and nothing if it can't be told."""
        if c.get("title") is not None or Path(c["path"]).parent.name == "Review":
            return None
        if "media" in c:
            return c["media"]
        # From before the log said it.
        if c.get("share"):
            return [int(i) for i in c["share"].split(":")[1].split("-")]
        if id(details) not in self.names:
            self.names[id(details)] = {same(name): int(i) for i, name in details.get("names", {}).items()}
        names, stem = self.names[id(details)], same(Path(c["path"]).stem)
        # A long video had a number for each piece.
        i = names.get(stem) or names.get(re.sub(r"-\d+$", "", stem))
        return [i] if i else []

    def why(self, m):
        if m.state == Media.TRASHED:
            return "Its original is in the Trash"
        if m.state == Media.AWAY:
            if m.id not in self.sums:
                self.sums[m.id] = away.good_there(m)
            return "" if self.sums[m.id] else f"Its original is only on {away.names(m.away.all())}"
        try:
            st = os.stat(m.path)
            if not stat.S_ISREG(st.st_mode) or st.st_size != m.size or self.sum(m, [st.st_size, st.st_mtime_ns, st.st_ino]) != m.sha256:
                return f"Its original in {Path(m.path).parent} isn't the file it was"
        except FileNotFoundError:
            return f"Its original isn't in {Path(m.path).parent} now"
        except OSError as e:
            return f"Its original in {Path(m.path).parent} can't be read ({e.strerror})"
        return ""

    def sum(self, m, look):
        """What's in an original now, read from its disk once. One that went bad there still looks as it did, and this Mac may remember it as it was."""
        key = (m.path, *look)
        if key not in self.sums:
            with open(m.path, "rb") as f:
                self.sums[key] = files.hash_on_disk(f)
        return self.sums[key]


SET_ASIDE = re.compile(r"gone|[0-9a-f]{64}$")


def leaving(c):
    """The hidden name of a file in the log while it's being removed. It says which one it is, so after an interruption it's compared before it goes."""
    return f"gone-{hashlib.sha256(c['path'].encode()).hexdigest()}"


def clear(trip):
    """Remove what was made for a finish and didn't get a name, also by one that was interrupted. Returns where files went that someone had edited, and what
    the owner has to hear about copies that stay because their original isn't there.

    One that was set aside was in the folders before, so an editor can still have it open and save it. Each is compared with the log just before it goes.
    """
    back, lost, originals, users = [], [], Originals(trip), None
    for name in set(folders.finishes(trip).values_list("details__making", flat=True)) - {None, ""}:
        folder, known = files.photo_dir(trip) / name, {}
        if not folder.is_dir():
            continue
        # The first finish with this folder is the one the files were set aside from.
        for details in (a.details for a in folders.finishes(trip).filter(details__making=name).order_by("id")):
            for c in [*details["created"], *details.get("stayed", [])]:
                known.setdefault(c.get("of"), (c, details))
                known.setdefault(leaving(c), (c, details))
        for p in list(folder.iterdir()):
            try:
                c, details = known.get(p.name, (None, None))
                if not c and SET_ASIDE.match(p.name):
                    # It was in the folders, and the log doesn't say what it is.
                    logger.warning("%s in %s stays, because nothing says which file it was.", p.name, name)
                    continue
                edited = c and files.hash_file(p) != c["sha256"]
                why = c and not edited and originals.missing(c, details)
                if edited or why:
                    users = users or InUse()
                    if edited:
                        back.append(str(put_back(p, c["path"], users)))
                        continue
                    folder_of = Path(c["path"]).parent if originals.in_place(c, details) else originals.folder
                    folder_of.mkdir(parents=True, exist_ok=True)
                    # In the log before it has the name, so it's still known as the app's.
                    now = files.give_free_name(p, folder_of, Path(c["path"]).name, users.taken, lambda at, c=c: keep_known(trip, [{**c, "path": str(at)}]))
                    lost += originals.said(c, details, why, now)
                else:
                    p.unlink()
            except OSError:
                logger.exception("Something in %s can't be cleared now. The next finish or undo tries again.", name)
        with suppress(OSError):
            folder.rmdir()
    with suppress(OSError):
        originals.folder.rmdir()
    return back, lost


def keep_known(trip, stay):
    """Keep files that stayed in the log, so the next finish or undo still knows them as the app's and not as edited ones."""
    if stay and (action := folders.finishes(trip).first()):
        there = {same(c["path"]) for c in stay}
        for key in ["stayed"] if action.undone_at else ["created", "stayed"]:
            action.details[key] = [c for c in action.details.get(key, []) if same(c["path"]) not in there]
        action.details["stayed" if action.undone_at else "created"] += stay
        action.save(update_fields=["details"])


def put_back(hidden, path, users=None):
    """Give a file that was set aside its name again, or the nearest one that's free. Returns where it is."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    return files.give_free_name(hidden, path.parent, path.name, (users or InUse()).taken)


def once(problems):
    """Each message once, because a photo can have several copies."""
    return [{"file": f, "problem": p} for f, p in dict.fromkeys((p["file"], p["problem"]) for p in problems)]


def ready_to_move(trip):
    """Before files move: the folder is this trip's alone, and what an interruption left on its way to the Trash is settled."""
    from . import trash
    folders.on_its_own(trip)
    trash.recover(trip)


def look_of(path):
    """What stays the same when a file moves, and changes when it's written to or replaced."""
    st = os.lstat(path)
    return [st.st_size, st.st_mtime_ns, st.st_ino]


def whereabouts(m, entry, old, new, users):
    """Where a file is that was moved to Rejects, whenever that or moving it back was interrupted. Nothing if it's gone, or if what's there is something else."""
    back = entry.get("back", {}).get(new)
    main, known = m.path in (old, new, back), entry.get("sums", {}).get(new)

    def ours(p):
        if not Path(p).is_file():
            return False
        if entry.get("looks", {}).get(new) == look_of(p):
            return True
        # From before that was noted, or something happened to it.
        wanted = m.sha256 if main else known
        return not wanted or files.hash_file(p) == wanted
    # Another photo of this trip can have the name by now. A trip that reads the file where it is doesn't make it any less this photo's.
    return next((p for p in (new, back, old) if p and (p == new or m.trip_id not in users.others(p, m.id).values()) and ours(p)), None)


def settle(trip):
    """After the app closed while files were moving, so before anything else happens: every photo says where its files really are."""
    action = folders.finishes(trip).filter(undone_at=None).first()
    if action and action.details.get(Action.ADDING):
        # In one piece again, because a version of the app from before there were several would miss the newest files.
        action.save()
    users = InUse() if action else None
    for entry in action.details["moves"] if action else []:
        m = trip.media.filter(id=entry["media"]).exclude(state__in=[Media.TRASHED, Media.AWAY]).first()
        if not m or all(Path(p).exists() for p in [m.path, *m.companions]):
            continue
        now = {}
        for old, new in entry["files"]:
            if at := whereabouts(m, entry, old, new, users):
                now |= {old: at, new: at}
        m.path, m.companions = now.get(m.path, m.path), [now.get(c, c) for c in m.companions]
        m.state = Media.REJECTED if Path(m.path).parent.name == "Rejects" else Media.ACTIVE
        m.save(update_fields=["path", "companions", "state"])
        choices.touch(trip.id, [m.id])


def find_lost(trip):
    """Photos that aren't where the app says, although they're still in the trip's folders. Before moves waited for the disk (`files.settled`), a power cut could
    do that. Only a file with exactly what was imported counts, whatever its name is, and only if nothing else uses it."""
    lost = [m for m in trip.media.filter(managed=True, state__in=[Media.ACTIVE, Media.REJECTED]).only("path", "companions", "beside", "size", "sha256", "kind") if not all(Path(p).exists() for p in [m.path, *m.companions])]
    if not lost or folders.sharing(trip):
        return
    users, by_size = InUse(), {}
    for kind in (Media.PHOTO, Media.VIDEO):
        for folder in (files.originals_dir(trip, kind), files.rejects_dir(trip, kind)):
            for p in sorted(folder.iterdir()) if folder.is_dir() else ():
                if not p.name.startswith(".") and files.own(p):
                    by_size.setdefault(p.stat().st_size, []).append(p)

    def find(m, sha, size):
        for p in by_size.get(size, ()):
            with suppress(OSError):
                if not users.others(p) and files.hash_file(p) == sha:
                    users.add(p, m.id, trip.id)
                    return str(p)
        return None
    for m in lost:
        now = {}
        for p in (m.path, *m.companions):
            known = {"sha": m.sha256, "size": m.size} if p == m.path else m.beside.get(Path(p).suffix.lower(), {})
            if not Path(p).exists() and "sha" in known and (at := find(m, known["sha"], known["size"])):
                now[p] = at
        if now:
            # It isn't a reject that a finish moved, also when it's in Rejects. The next one brings it home first.
            m.path, m.companions, m.state = now.get(m.path, m.path), [now.get(c, c) for c in m.companions], Media.ACTIVE
            m.save(update_fields=["path", "companions", "state"])
            choices.touch(trip.id, [m.id])


def hide(p, sha, hidden):
    """Move a file out of sight if it's still what the app made. Only what's hidden may be removed, because an editor can save at any moment where people can see it."""
    before = look_of(p)
    if files.hash_file(p) != sha:
        return False
    hidden.parent.mkdir(exist_ok=True)
    files.give_name(p, hidden)
    if before != look_of(hidden):
        # Edited in the moment between the two. It goes straight back, next to one that was saved there since.
        files.give_free_name(hidden, p.parent, p.name)
        return False
    return True


def set_aside(c, aside, work):
    """Hide an unedited file and list it by what it's made from. False if it has to be looked at like any other."""
    if not c.get("of") or c["of"] in aside or not hide(Path(c["path"]), c["sha256"], work / c["of"]):
        return False
    aside[c["of"]] = {**c, "path": str(work / c["of"])}
    return True


def remove_made(p, c, work):
    """Remove a file the app made. False if it's another one by now, which stays."""
    hidden = work / leaving(c)
    if not hide(p, c["sha256"], hidden):
        return False
    hidden.unlink()
    return True


def undo_last(trip, aside=None, work=None):
    """Put rejects back and remove files the app made, keeping any that were edited since, and any whose original isn't there and good now.

    With `aside`, those go in the hidden folder `work` instead and are listed there by what they're made from, so finishing again can put them back. Then it
    only says what couldn't be moved.
    """
    ready_to_move(trip)
    if aside is None:
        # The app's own copies that can be made again count like ones that are gone already.
        again = away.made_again(trip)
        away.all_here(trip.away.exclude(id__in=[*again, *away.beside(trip)]))
        trip.away.filter(id__in=again).delete()
    kept, lost = clear(trip)
    stuck = []

    def cannot(p, e):
        return {"file": p.name, "problem": files.not_moved(p, e, f"it stays in {p.parent.name} as it is")}
    action = trip.actions.filter(kind="finish", undone_at=None).order_by("-id").first()
    if not action:
        if aside is not None and (last := folders.finishes(trip).first()) and last.details.get("stayed"):
            # They stayed when that finish was undone. Now they're the app's like any other.
            last.details["making"] = work.name
            last.save()
            originals, users = Originals(trip), InUse()
            for c in last.details["stayed"]:
                p = Path(c["path"])
                try:
                    if not p.exists():
                        continue
                    if names := users.who(p, trip):
                        stuck.append({"file": p.name, "problem": f"{names} uses this file where it is, so it wasn't removed"})
                    elif not set_aside(c, aside, work) and not (originals.missing(c, last.details) and originals.in_place(c, last.details)):
                        # The log doesn't say what it's made from, so it can't be put back like the others. If its photo isn't chosen anymore, or its
                        # original is good again, it doesn't belong there. `clear` gives it its place or removes it.
                        hide(p, c["sha256"], work / leaving(c))
                except OSError as e:
                    stuck.append(cannot(p, e))
        tell.say(trip, lost)
        return {"stuck": stuck} if stuck else None
    problems, album, moves, users = [], files.photo_dir(trip) / "Album", None, InUse()
    work = work or workshop(trip)
    action.details["making"] = work.name
    action.save()
    for entry in action.details["moves"]:
        m = Media.objects.filter(id=entry["media"]).exclude(state__in=[Media.TRASHED, Media.AWAY]).first()
        if not m:
            continue
        back = {}
        for old, new in entry["files"]:
            at, target, home = whereabouts(m, entry, old, new, users), old, Path(old)

            def taken(path, old=old, m=m):
                # Its old name is kept for it, unless a newer photo has that by now.
                return os.path.lexists(path) or bool(users.others(path, m.id)) if str(path) == old else users.taken(path)
            if at is None and taken(home):
                target = str(files.free_path(home.parent, home.name, taken))
            if at is None:
                if os.path.lexists(new):
                    problems.append({"file": Path(new).name, "problem": "Another file has its place in Rejects, so that one stays there. The photo that was in it isn't here anymore"})
            elif names := at == new and users.who(new, trip, m.id):
                problems.append({"file": Path(new).name, "problem": f"{names} uses this file where it is, so it stays in Rejects"})
                target = new
            elif at == new:
                home.parent.mkdir(parents=True, exist_ok=True)

                def note(path, old=old, new=new, entry=entry):
                    if str(path) != old:
                        # Written down before it happens, like every move.
                        entry.setdefault("back", {})[new] = str(path)
                        action.save()
                try:
                    target = str(files.give_free_name(new, home.parent, home.name, taken, note))
                except OSError as e:
                    entry.get("back", {}).pop(new, None)
                    stuck.append({"file": Path(new).name, "problem": files.not_moved(new, e, "it stays in Rejects")})
                    target = new
            else:
                # An interrupted undo already moved it.
                target = at
            # Either can be in the database, depending on when an interruption came.
            back |= {old: target, new: target}
        m.path, m.companions, m.state = back.get(m.path, m.path), [back.get(c, c) for c in m.companions], Media.ACTIVE
        m.save(update_fields=["path", "companions", "state"])
    originals, stay = Originals(trip), []

    def last_one(p, c):
        """Whether a copy stays because its original isn't there. If its photo isn't chosen anymore it's only hidden here, and `clear` gives it its place."""
        if not (why := originals.missing(c, action.details)):
            return False
        if not originals.in_place(c, action.details):
            return hide(p, c["sha256"], work / leaving(c))
        lost.extend(originals.said(c, action.details, why))
        stay.append({**c, "path": str(p)})
        return True

    def leave(p, c, e):
        """It stays, and it's still the app's."""
        stuck.append(cannot(p, e))
        stay.append({**c, "path": str(p)})
    for c in action.details["created"]:
        p = Path(c["path"])
        if p.exists() and (names := users.who(p, trip)):
            problems.append({"file": p.name, "problem": f"{names} uses this file where it is, so it wasn't removed"})
            continue
        try:
            if p.exists() and aside is not None and set_aside(c, aside, work):
                continue
            if p.exists():
                # One that's the same as a file that was set aside just now isn't the last.
                if not ((aside is None or c.get("of") not in aside) and last_one(p, c)) and not remove_made(p, c, work):
                    kept.append(str(p))
                continue
        except OSError as e:
            leave(p, c, e)
            continue
        if p.is_relative_to(album):
            # Put in another section by hand. Unless it was edited too, it's still the app's.
            if moves is None:
                moves = [q for folder in [album, *folders.section_folders(trip)] for q in folders.listed(folder)]
            for moved in (q for q in moves if q.name == p.name and q.exists() and not users.others(q)):
                try:
                    if not last_one(moved, c) and not remove_made(moved, c, work) and c.get("title") is None:
                        kept.append(str(moved))
                except OSError as e:
                    leave(moved, c, e)
    folders.tidy(trip)
    # From here on nobody looks in this log anymore, so nothing in it may still be on its way to the disk.
    files.settled()
    action.undone_at = datetime.now()
    action.save()
    keep_known(trip, stay)
    if aside is None:
        edited, more = clear(trip)
        kept, lost = kept + edited, lost + more
    # Also kept until the owner sees it, because an assistant can ask for this too.
    tell.say(trip, once(lost))
    trip.finished_at = trip.album_verified_at = None
    trip.save(update_fields=["finished_at", "album_verified_at"])
    choices.touch(trip.id)
    if aside is not None:
        # Finishing says the rest itself.
        return {"stuck": stuck}
    problems += stuck
    return {"kept_edited": list(dict.fromkeys(kept)), **({"problems": problems} if problems else {}), **({"last_copies": len(once(lost))} if lost else {})}
