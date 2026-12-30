"""Frees a camera or card, once Google has the album and this Mac the originals. Rule 4 in AGENTS.md says when, and every condition is asked again right before a file goes.
"""
import os
import secrets
import shutil
from datetime import datetime
from pathlib import Path

from django.conf import settings
from django.core import signing
from django.db import transaction
from django.db.models import Q

from . import away, choices, drives, files, folders, google, helper, linked, pairs, tell
from .auth import UserError
from .drives import hash_there
from .inuse import InUse
from .models import Action, Media, Source, Trip

STEPS = 3
FREES = [Source.CARD, Source.CAMERA]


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
            return self.look is not None and files.look_of(os.lstat(self.origin)) == self.look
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
        f.look = files.look_of(os.lstat(f.origin))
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
            before = files.look_of(os.fstat(held.fileno()))
            if before[0] != disk:
                return "Another card is there now"
            mac = files.look_of(os.lstat(f.path))
            if files.hash_on_disk(held) != f.sha or not f.on_mac():
                return "Didn't match the copy on this Mac, so it was left alone"
            now = [files.look_of(os.fstat(held.fileno())), files.look_of(os.stat(there.name, dir_fd=folder, follow_symlinks=False)), files.look_of(os.lstat(there))]
            if now != [before] * 3 or os.stat(root).st_dev != disk:
                return changed
            hidden = there.with_name(f".deleting-{secrets.token_hex(6)}{there.suffix}")
            action = Action.objects.create(trip=f.m.trip, kind="card", details={"origin": str(there), "hidden": str(hidden), "sha": f.sha, "disk": named, "done": False})
            why = changed
            try:
                files.give_name(there, hidden)
                claimed, mine = (files.look_of(st) for st in (os.stat(hidden.name, dir_fd=folder, follow_symlinks=False), os.fstat(held.fileno())))
                # On a card a file's number can change with its name, so both are asked for it now.
                # And the Mac's copy once more, because reading a large file took a while.
                if claimed == mine and mine[2:] == before[2:] and files.look_of(os.lstat(f.path)) == mac:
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
                looks = {m.id: files.look_now(m.path) for m in named}
                offered = next((m for m in named if m.sha256 == sha and on_mac(m)), None)
                if offered:
                    allowed()
                    # Once more, because reading a large file took a while.
                    if files.look_now(offered.path) != looks[offered.id]:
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
