"""Turns votes into folders: Album, Share/Feed, Share/Reels, Share/Stories and Rejects. `making.py` makes each file, `folders.py` knows what's in them and in which
order, and `undo.py` takes it all back.

Good to know:
- What was done is in an `Action`. `details["used"]` holds the choice, rotation, frame, look and shift of the clock each photo had when the folders were made. The app compares
  it with the choices now to say when the folders are out of date. `details["shared"]` says what each file in Share was made from, and `details["share"]`
  how they were arranged. Finish says it once when either is out of date.
- Every file in the log has `of`, which names all it's made from (`recipe`). Finishing again sets files aside in the hidden folder and puts back those with
  the same `of`, so only what changed is made. Raise `RECIPE` when the app starts making the same file differently, and `export.VERSION` or `clips.VERSION`
  for photos or videos for Instagram.
- A file is made in a hidden folder and logged with its hash before it gets its place and name, so one that can be seen is always known. That folder is new
  for each finish, `.making-` and a random name, and it's in the log (`making`) before it exists. Only folders named there are ever cleared. Never remove a
  file because of how its name starts: it could be the owner's.
- A file that an editor saved where the app wanted to put one stays and is reported, and counts as the photo's edited version from the next finish on.
  Edited files, and photos moved to another section by hand, are brought along (`carried`) instead of made again next to it.
- Names in `Share` get a number in front only once the owner put posts or stories in order, and only if the names alone wouldn't give it. Posts and reels
  have one row of numbers, so `03` in `Reels` comes after `02` in `Feed`. `share` in the log says which post or story a file is, and which piece of a long
  one (`story:7:2/3`), so an edited one moves to its new number and is never made again next to it, unless `InUse` says another trip uses it: then it keeps
  its name.
- A story with several photos is put together after all photos are drawn, from pieces that `draw` left in the hidden folder. One photo that can't be drawn
  only costs that story.
- A Live Photo and its clip go to `Rejects` and to the Trash as one, or not at all. Finishing brings home what an undo had to leave in `Rejects`.
"""
import csv
import json
import os
from contextlib import suppress
from datetime import datetime
from functools import cache
from pathlib import Path

from . import adobe, analysis, arrange, away, choices, clips, files, folders, formats, instagram, looks, making, platforms, reference, titles, undo
from .ahead import Ahead
from .auth import UserError
from .files import same
from .instagram import FEED, STORY
from .inuse import InUse
from .models import Action, Media, Vote


def outcome(m, choice):
    """What the folders hold for a photo with this choice: share, album, reject or nothing."""
    if choice == Vote.REJECT:
        return choice if m.managed else ""
    return choice if choice in (Vote.SHARE, Vote.ALBUM) and not m.error else ""


def keeps_hdr(trip):
    """Whether HDR videos stay HDR for Instagram, as the owner last chose. They do until then."""
    action = folders.finishes(trip).first()
    return action.details.get("hdr", True) if action else True


def for_instagram(trip, hdr=None):
    """What finishing makes for Instagram, for the owner to read first: sizes, colors, and what's wrong with the length of a clip."""
    hdr, found = keeps_hdr(trip) if hdr is None else hdr, arrange.shared(trip)
    places = making.share_frames(arrange.plan(trip, found))
    action = folders.finishes(trip).filter(undone_at=None).first() if trip.finished_at else None
    before, rows, changed = action.details.get("shared") if action else None, [], 0
    for m in found:
        try:
            if m.kind == Media.VIDEO and m.id in places:
                facts = making.facts_of(m)
                job = making.clip_job(m, platforms.REEL, places[m.id].get(making.POST, (None, None, None))[1], hdr=hdr)
                # One that looks like a picture there has normal colors.
                can = clips.stays_hdr(facts, True, looks.for_video(m)) and not all(how for *_, how in places[m.id].values())
                rows.append({"id": m.id, "file": m.filename, "seconds": round(clips.length(facts, m.slow), 1), "size": job["size"], "hdr": can and job["hdr"], "can_hdr": can,
                             "fast": facts["rate"] >= clips.FAST, "slow": clips.pace(facts, m.slow)[1] > 1, "stories": len(clips.pieces(facts, platforms.STORY, m.slow)), "says": clips.warnings(facts, m.slow)})
            changed += bool(action) and ((before or {}).get(str(m.id)) or []) != making.shared_from(m, places.get(m.id, {}), hdr)
        except (UserError, OSError):
            # It can't be read now. Finishing says so.
            continue
    # Of what's Share, the owner can choose some for each.
    has = {m.id: (m.kind, making.POST in places.get(m.id, {}), len(places.get(m.id, {})) > (making.POST in places.get(m.id, {}))) for m in found}
    counts = {"feed": sum(post and kind == Media.PHOTO for kind, post, _ in has.values()), "reels": sum(post and kind == Media.VIDEO for kind, post, _ in has.values()), "stories": sum(story for *_, story in has.values())}
    return {"hdr": hdr, "counts": counts, "photos": sum(m.kind == Media.PHOTO and m.id in places for m in found), "feed": FEED, "story": STORY, "clips": rows, "changed": changed}


def to_develop(trip, chosen, votes, last):
    """The photos with a preset whose files aren't all there from the last finish. One that an interruption left somewhere else is made in its turn."""
    chosen = [m for m in chosen if m.kind == Media.PHOTO and Path(m.path).exists()]
    if not any((found := looks.used(m)) and looks.by_adobe(found[0]) for m in chosen):
        return []
    there = {c.get("of") for c in last.details["created"] if Path(c["path"]).exists()} if last else set()
    share = arrange.plan(trip, [m for m in chosen if votes[m.id] == Vote.SHARE])
    shared = making.recipes(share, making.share_frames(share))
    return [m for m in chosen if not {making.recipe(m, "album"), *shared.get(m.id, [])} <= there]


def finish(trip, progress, by=None, hdr=None):
    from . import trash
    undo.ready_to_move(trip)
    undo.settle(trip)
    undo.find_lost(trip)
    by, hdr = folders.division(trip) if by is None else by, keeps_hdr(trip) if hdr is None else hdr
    votes = choices.decided(trip)

    def load():
        live = list(trip.media.select_related("source", "lut", "clip").exclude(state=Media.TRASHED))
        return live, [m for m in live if not m.still_id and votes.get(m.id) in (Vote.SHARE, Vote.ALBUM) and not m.error]

    live, chosen = load()
    if not chosen:
        raise UserError("Nothing is marked for the album yet")
    away.before_finish(trip, live, votes)
    # One that an interrupted finish was moving to Rejects is still there, and comes back below.
    last = folders.finishes(trip).filter(undone_at=None).first()
    entries = last.details["moves"] if last else []
    # And one that an interrupted undo was moving is already back.
    moving = {**{old: new for e in entries for old, new in e["files"]}, **{new: e.get("back", {}).get(new, old) for e in entries for old, new in e["files"]}}
    missing = [x for m in chosen for x in ([m] if m.frame is None else [m, m.clip]) if not Path(x.path).exists() and not Path(moving.get(x.path, x.path)).exists()]
    if missing:
        raise UserError(f"{len(missing)} {'original isn' if len(missing) == 1 else 'originals aren'}'t available. Reconnect the drive or put {'it' if len(missing) == 1 else 'them'} back, then try again.",
                        [{"file": x.filename, "problem": f"It isn't in {Path(x.path).parent} now"} for x in missing])
    # A look that can't be opened stops it here, while the folders are still as they were.
    for lut, strength in {looks.used(m) for m in chosen} - {None}:
        looks.open_look(lut, strength)
    # So does a picture to match that's gone.
    matched = arrange.plan(trip, [m for m in chosen if votes[m.id] == Vote.SHARE])
    reference.check({how["ref"] for frames in making.share_frames(matched).values() for *_, how in frames.values() if how})
    # Photoshop can be closed, busy or gone, so what it has to make is made first too.
    looks.develop(to_develop(trip, chosen, votes, last), progress)
    # Start clean, so changed votes bring photos back from Rejects. Files that would come out the same are set aside and put back.
    aside, work = {}, undo.workshop(trip)
    undone = undo.undo_last(trip, aside, work) or {}
    # Copies that stayed earlier because their original wasn't there, and couldn't be set aside now.
    before = folders.finishes(trip).first()
    stayed = [c for c in before.details.get("stayed", []) if Path(c["path"]).exists()] if before else []
    live, chosen = load()
    names, base = folders.output_names(trip, chosen), files.photo_dir(trip)
    album, feed, stories, review = base / "Album", base / "Share" / "Feed", base / "Share" / "Stories", base / "Review"
    reels = base / "Share" / "Reels"
    plan = folders.sections(trip, [m for m in chosen if folders.copied(m, votes[m.id])], by)
    for s in plan:
        n, title = s["folder"].split(" ", 1)
        zeros, taken = "0" * len(n), {same(names[i]) for i in s["ids"]}
        while same(f"{zeros} {title}") in taken:
            zeros += "0"
        s["picture"] = f"{zeros} {title}.jpg"
    section_of, titled = {i: s for s in plan for i in s["ids"]}, set()
    left, left_shared, in_use = folders.left_in_album(trip), folders.left_in_share(trip), InUse()
    share = arrange.plan(trip, [m for m in chosen if votes[m.id] == Vote.SHARE])
    frames, feed_names, story_names = making.share_frames(share), arrange.feed_names(share, names), arrange.story_names(share, names)
    # The name of each story with one photo or video in it. Those with several are made at the end.
    alone = {s.photos[0].id: name for s, name in zip(share.stories, story_names) if not s.layout}
    action = Action.objects.create(trip=trip, kind="finish", details={
        "by": by, "hdr": hdr, "shared": {}, "making": work.name, "sections": [{k: s[k] for k in ("key", "title", "folder", "picture", "ids")} for s in plan],
        "folders": [str(album / s["folder"]) for s in plan if not (album / s["folder"]).exists()], "carried": [],
        "moves": [], "created": stayed, "share": share.says(), "names": {str(m.id): names[m.id] for m in chosen}, "used": {str(m.id): [outcome(m, votes.get(m.id)), m.orientation, m.frame, looks.key(m), m.shift] for m in live}})
    work.mkdir(parents=True, exist_ok=True)
    parts, given = dict(trip.parts.values_list("id", "name")), set()
    moves, created, rows, in_google, problems = action.details["moves"], action.details["created"], [], [], undone.get("stuck", [])

    def carry(path, title):
        """Bring the edited version of a file along when the album is divided in another way, instead of making another one next to it."""
        old = next((p for p, key in left.items() if key == title and (title is not None or same(Path(p).name) == same(path.name))), None)
        if old and not path.exists() and not in_use.others(old):
            path.parent.mkdir(parents=True, exist_ok=True)
            action.details["carried"].append([old, str(path), title])
            action.save()
            try:
                files.give_name(old, path)
                del left[old]
            except OSError as e:
                action.details["carried"].pop()
                if not isinstance(e, FileExistsError):
                    problems.append({"file": path.name, "problem": files.not_moved(old, e, "it stays where it was")})
                    return old
        return None

    def come_home(m):
        """Move an original out of Rejects that an undo left there, because it was locked."""
        stuck_there = [p for p in [m.path, *m.companions] if same(Path(p).parent) == same(files.rejects_dir(trip, m.kind)) and Path(p).exists() and not in_use.who(p, trip, m.id)]
        if not stuck_there:
            return
        entry, home = {"media": m.id, "files": [], "back": {}, "looks": {p: undo.look_of(p) for p in stuck_there}, "sums": {p: files.hash_file(p) for p in stuck_there if p != m.path}}, files.originals_dir(trip, m.kind)
        moves.append(entry)
        home.mkdir(parents=True, exist_ok=True)
        for p in stuck_there:
            before = list(entry["files"])

            def note(target, p=p, before=before):
                # As if undoing had moved it, which is what the next undo or an interruption makes of it.
                entry["files"], entry["back"][p] = [*before, [str(target), p]], str(target)
                action.save()
            try:
                files.give_free_name(p, home, Path(p).name, in_use.taken, note)
            except OSError as e:
                entry["files"] = before
                entry["back"].pop(p)
                if votes.get(m.still_id or m.id) != Vote.REJECT:
                    problems.append({"file": Path(p).name, "problem": files.not_moved(p, e, "it stays in Rejects")})
        if entry["back"]:
            m.path, m.companions = entry["back"].get(m.path, m.path), [entry["back"].get(c, c) for c in m.companions]
            m.save(update_fields=["path", "companions"])
        action.save()
    for m in live:
        if m.managed and m.state != Media.AWAY:
            come_home(m)

    def make(path, write, title=None, **known):
        """Write a file unless an edited version from an earlier finish is already there. `known` is what the log keeps about it, like what it's made from.

        `write` can return the sum of what it wrote, if it knows it. Anything else it returns means nothing."""
        if same(path) in given:
            # The second would pass for an edited version of the first, and be left out without a word.
            raise UserError(f"Another file already got the name {path.name}, so this one wasn't made")
        given.add(same(path))
        imported = known.pop("imported", None)
        if left and path.is_relative_to(album):
            if stays := carry(path, title):
                return stays
        if not path.exists():
            temp, old = work / f"file{path.suffix}", aside.pop(known.get("of"), None)
            taken = UserError(f"Another app saved {path.name} there while the folders were being made. That file was kept. Finish again to use it.")
            if old and files.hash_file(old["path"]) != old["sha256"]:
                # An editor that had it open saved it meanwhile, so it's the owner's now.
                if undo.put_back(old["path"], path) != path:
                    raise taken
                if key := known.get("share"):
                    # So it still follows its post or story the next time.
                    action.details["carried"].append([old["path"], str(path), key])
                    action.save()
                return str(path)
            if old:
                # It keeps its hidden name until then, so an edit in between is still noticed.
                temp, sha = Path(old["path"]), old["sha256"]
            else:
                temp.unlink(missing_ok=True)
                sha = write(temp)
                if not isinstance(sha, str):
                    # `write_text` says how many letters it wrote.
                    sha = files.hash_file(temp)
                if imported and not imported():
                    # Not what it says it's made from, or it would be put back also once its original is good again.
                    del known["of"]
            path.parent.mkdir(parents=True, exist_ok=True)
            # In the log before it gets its name, so a file that can be seen is never unknown, or half written. Saved each time, because one that's
            # forgotten in an interruption would look edited, and never be removed or updated.
            created.append({"path": str(path), "sha256": sha, **({} if title is None else {"title": title}), **known})
            action.add("created")
            try:
                files.give_name(temp, path)
            except OSError as e:
                created.pop()
                action.add("created")
                raise (taken if isinstance(e, FileExistsError) else e) from None
        return str(path)

    def put_shared(path, key, write, **known):
        """Write a file in Share. `key` says what it shows. Its edited version gets the new name when the order changed, and one of something else is left alone.

        A file that another trip uses too keeps its name, whatever the order is."""
        old = next((p for p, k in left_shared.items() if k == key), None)
        there = next((k for p, k in left_shared.items() if same(p) == same(path)), key)
        ours = old and there == key and same(old) == same(path)
        if there != key or same(path) in given or not ours and (in_use.others(path) or in_use.claimed(path)):
            path = files.free_path(path.parent, path.name, lambda p: same(p) in given or in_use.taken(p))
        if ours or old and in_use.others(old):
            if same(old) != same(path):
                problems.append({"file": Path(old).name, "problem": f"{in_use.elsewhere(old, trip) or 'Another photo'} uses this file where it is, so it kept its name"})
            path = Path(old)
        elif old and not in_use.taken(path):
            action.details["carried"].append([old, str(path), key])
            action.save()
            try:
                files.give_name(old, path)
                left_shared[str(path)] = left_shared.pop(old)
            except OSError as e:
                action.details["carried"].pop()
                if not isinstance(e, FileExistsError):
                    problems.append({"file": Path(old).name, "problem": files.not_moved(old, e, "it kept its name")})
                    path = Path(old)
        return make(path, write, share=key, **known)

    def put(m, name, write, of):
        """Put a photo in the album, in its section if there are any. The first one brings the title picture. Without `write` it's an exact copy."""
        s, whole = section_of.get(m.id), []

        def copy(p):
            sha, good = making.exact(m, p, problems)
            whole.append(good)
            return sha
        out = make((album / s["folder"] if s else album) / name, write or copy, of=making.recipe(m, of), media=making.sources_of(m), imported=None if write else lambda: all(whole))
        if not s:
            return out
        if s["key"] not in titled:
            titled.add(s["key"])
            try:
                make(album / s["folder"] / s["picture"], lambda p: making.save_jpeg(
                    titles.picture(s["title"], str(m.taken_at.year) if s["key"].startswith("day:") else titles.days_in_short(s["days"])), titles.details(s["first"]), p, place=False), s["key"])
            except Exception as e:
                problems.append({"file": f"Title picture for {s['title']}", "problem": str(e) or type(e).__name__})
        return out

    @cache
    def way(m):
        """The ending an exact copy would have, its look, and whether it can be one."""
        ext, look = formats.travels(m.path, m.kind), looks.used(m)
        return ext, look, bool(ext) and not looks.changed(m) and (m.kind == Media.VIDEO or (m.orientation_source != "manual" and m.frame is None))

    def missing(m):
        """What still has to be drawn of a photo for Share, because it isn't set aside."""
        return {what: frame for what, frame in frames.get(m.id, {}).items() if (story_recipes[m.id] if what == making.PLACE else making.crop_recipe(m, what, *frame)) not in aside}

    story_recipes = {m.id: of for s in share.stories if s.layout for of in [making.story_recipe(s, frames)] for m in s.photos}

    def pictures():
        """What to draw a little ahead. It only guesses: an edited file is found later, and a problem shows when its turn comes."""
        for m in chosen:
            try:
                wanted = {} if m.kind == Media.VIDEO else {
                    **({"album": None} if folders.copied(m, votes[m.id]) and not way(m)[2] and making.recipe(m, "album") not in aside else {}),
                    **(missing(m) if votes[m.id] == Vote.SHARE else {})}
            except Exception:
                continue
            if wanted:
                yield m.id, m.width * m.height, (m, work, wanted)

    # A Live Photo's clip goes wherever its photo goes.
    rejected = [m for m in live if votes.get(m.still_id or m.id) == Vote.REJECT and m.managed and m.state != Media.AWAY]
    whole_ones = trash.units(rejected)
    total, sizes = len(chosen) + len(whole_ones), {}
    ahead = Ahead(making.draw, pictures())
    try:
        for n, m in enumerate(chosen):
            progress(n, total, m.filename)
            begun = ahead.take(m.id)
            is_shared, name = votes[m.id] == Vote.SHARE, names[m.id]
            # Nothing for one that's Share, but in neither the feed nor the stories.
            places = frames.get(m.id, {})
            row = {"id": m.id, "file": m.filename, "kind": m.kind, "original": m.path, "orientation": m.orientation, "part": parts.get(m.part_id, ""),
                   "share": is_shared, "look": looks.in_words(m), "album_file": "", "feed_file": "", "reel_file": "", "story_file": "", "note": ""}
            try:
                ext, look, as_is = way(m)

                def drawn(what):
                    found = begun.result() if begun else {}
                    if what not in found:
                        found = making.draw(m, work, {what: places.get(what)} if what != "size" else {})
                    if isinstance(found[what], adobe.NotYet):
                        # Its look changed after Photoshop was asked.
                        looks.develop([m])
                        found = making.draw(m, work, {what: places.get(what)})
                    if isinstance(found[what], Exception):
                        raise found[what]
                    return found[what]

                def ready(what):
                    """Gives a picture that was drawn the name it's asked for."""
                    return lambda p: os.rename(drawn(what), p)
                if not folders.copied(m, votes[m.id]):
                    in_google.append(m.filename)
                    row["note"] = "Already in Google Photos"
                elif as_is:
                    row["album_file"] = put(m, name + ext, None, "copy")
                elif m.kind == Media.VIDEO:
                    # In a MOV the place it was taken stays readable.
                    row["album_file"] = put(m, name + (".mov" if look else ".mp4"), lambda p: making.album_video(m, p), "album")
                else:
                    row["album_file"] = put(m, f"{name}.jpg", ready("album"), "album")
                if is_shared and m.kind == Media.VIDEO:
                    reel = None
                    for target, k, count, job, of in making.clip_files(m, places, hdr):
                        is_reel = target == platforms.REEL
                        folder, called, key = (reels, feed_names, "reel_file") if is_reel else (stories, alone, "story_file")
                        # Most clips are short enough to be the same file for both. Only one that was made just now: an edited one isn't in the log.
                        again = reel and reel[0] == job and next((c["path"] for c in created if c["path"] == reel[1]), None)
                        of_many = f"{k:0{len(str(count))}}" if count > 1 else ""
                        path = put_shared(folder / f"{called[m.id]}{of_many and f'-{of_many}'}.mov", f"{target}:{m.id}{of_many and f':{k}/{count}'}",
                                          lambda p: files.clone(again, p) if again else making.share_clip(m, job, p), of=of, media=making.sources_of(m))
                        reel = reel or (job, path)
                        row[key] = row[key] or path
                    row["note"] = ", ".join(f"check {where} crop" for what, where in ((making.POST, "reel"), (making.ALONE, "story"))
                                            if what in places and instagram.cuts_a_face(*making.facts_of(m)["size"], STORY, analysis.subjects(m)[0], places[what][1]))
                elif is_shared:
                    notes = []
                    if making.PLACE in missing(m):
                        # Drawn now, for the story it's in.
                        drawn(making.PLACE)
                        sizes[m.id] = drawn("size")
                    for what, folder, called, where in ((making.POST, feed, feed_names, arrange.FEED), (making.ALONE, stories, alone, arrange.STORY)):
                        if what not in places:
                            continue
                        of, (size, crop, _) = making.crop_recipe(m, what, *places[what]), places[what]
                        cut = aside[of]["cut"] if of in aside else instagram.cuts_a_face(*drawn("size"), size, analysis.subjects(m)[0], crop)
                        if cut:
                            notes.append(f"check {where} crop")
                        row[what] = put_shared(folder / f"{called[m.id]}.jpg", f"{where}:{m.id}", ready(what), of=of, cut=cut, media=making.sources_of(m))
                    row["note"] = ", ".join(notes)
            except Exception as e:
                problems.append({"file": m.filename, "problem": str(e) or type(e).__name__})
                continue
            rows.append(row)
            if is_shared:
                action.details["shared"][str(m.id)] = making.shared_from(m, places, hdr)
        by_id = {r["id"]: r for r in rows}
        for story, name in zip(share.stories, story_names):
            if not story.layout:
                continue
            of = story_recipes[story.photos[0].id]
            try:
                if of not in aside and (gone := [m.filename for m in story.photos if m.id not in sizes]):
                    raise UserError(f"This story wasn't made, because {gone[0]} couldn't be drawn")
                cut = aside[of]["cut"] if of in aside else [m.id for m in story.photos if instagram.cuts_a_face(*sizes[m.id], frames[m.id][making.PLACE][0], analysis.subjects(m)[0], frames[m.id][making.PLACE][1])]
                path = put_shared(stories / f"{name}.jpg", story.key, lambda p: making.put_together(story, work, p), of=of, cut=cut, media=[i for m in story.photos for i in making.sources_of(m)])
            except Exception as e:
                problems.append({"file": f"Story {name}", "problem": str(e) or type(e).__name__})
                for m in story.photos:
                    action.details["shared"].pop(str(m.id), None)
                continue
            for m in story.photos:
                if row := by_id.get(m.id):
                    row["story_file"], row["note"] = path, ", ".join(filter(None, [row["note"], "check story crop" if m.id in cut else ""]))
        users = InUse()
        for n, (first, whole) in enumerate(whole_ones):
            progress(len(chosen) + n, total, first.filename)
            entries, why = [], ""
            # A Live Photo moves with its clip or not at all, also when another photo uses one of them.
            shared = len(whole) > 1 and any(users.others(m.path, m.id) for m in whole)
            for m, p in ((m, p) for m in whole for p in [m.path, *m.companions]):
                folder = files.rejects_dir(trip, m.kind)
                folder.mkdir(parents=True, exist_ok=True)
                if p == m.path:
                    entries.append({"media": m.id, "files": []})
                    moves.append(entries[-1])
                # The photo's own sum is known. Those of the files next to it are noted here, so nothing else can go to the Trash in their place.
                if not Path(p).exists() or same(Path(p).parent) == same(folder):
                    # Gone, or still in Rejects from before because it's locked.
                    continue
                # A file that another photo uses too stays, whichever trip that's in and however it gets there.
                if shared or users.others(p, m.id):
                    if names := users.elsewhere(p, trip, m.id):
                        problems.append({"file": Path(p).name, "problem": f"{names} uses this file where it is, so it wasn't moved to Rejects"})
                    continue
                # Written down before it happens, so an interruption at any point can be undone.
                entry, look, sha = entries[-1], undo.look_of(p), files.hash_file(p) if p != m.path else None
                before = list(entry["files"])

                def note(target, p=p, look=look, sha=sha, before=before, entry=entry):
                    entry["files"] = [*before, [p, str(target)]]
                    entry.setdefault("looks", {})[str(target)] = look
                    if sha:
                        entry.setdefault("sums", {})[str(target)] = sha
                    action.add("moves")
                try:
                    files.give_free_name(p, folder, Path(p).name, users.taken, note)
                except OSError as e:
                    # A photo only moves with everything that belongs to it, so nothing of it is left behind later.
                    entry["files"] = before
                    why = files.not_moved(p, e, "it wasn't moved to Rejects" if m is first and p == m.path else "its photo stays where it was")
                    problems.append({"file": Path(p).name, "problem": why})
                    break
            if why:
                for entry in entries:
                    for old, new in entry["files"]:
                        with suppress(OSError):
                            files.give_name(new, old)
                    entry["files"] = [f for f in entry["files"] if not Path(f[0]).exists()]
                action.save()
            for m, entry in zip(whole, entries):
                moved = dict(entry["files"])
                m.path, m.companions, m.state = moved.get(m.path, m.path), [moved.get(c, c) for c in m.companions], Media.ACTIVE if why else Media.REJECTED
                m.save(update_fields=["path", "companions", "state"])
        try:
            write_lists(trip, review, rows, in_google, make, action, work, problems)
        except UserError as e:
            problems.append({"file": "Lists in Review", "problem": str(e)})
    finally:
        ahead.close()
        action.save()
        # Whatever's still aside isn't part of the folders any more.
        edited, lost = undo.clear(trip)
        problems += [{"file": Path(p).name, "problem": f"An app saved a new version while the folders were being made. It was kept as {os.path.relpath(p, base)}"} for p in edited]
        problems += undo.once(lost)
        looks.every_color.cache_clear()
    folders.tidy(trip)
    adobe.tidy(live)
    # Or after a power cut it says that it's finished, with files that never got their name.
    files.settled()
    trip.finished_at, trip.album_verified_at = datetime.now(), None
    trip.save(update_fields=["finished_at", "album_verified_at"])
    choices.touch(trip.id)
    progress(total, total, "")
    return {"album": sum(bool(r["album_file"]) for r in rows), "share": sum(r["share"] for r in rows), "rejected": sum(not m.still_id for m in rejected),
            "check_crop": sum("crop" in r["note"] and "check" in r["note"] for r in rows), "in_google": in_google, "nobody": looks.nobody_in(chosen),
            "problems": problems, "folder": str(base), "edit_list": str(review / "To edit.json")}


def write_lists(trip, review, rows, in_google, make, action, work, problems):
    for p in (review / "To edit.json", review / "Picks.csv"):
        if not p.exists():
            continue
        # Undoing already removed the app's own, unless it was locked or the disk was full. Any other was edited, so it stays under a new name.
        old = next((c for c in action.details["created"] if c["path"] == str(p)), None)
        try:
            if not old or not undo.remove_made(p, old, work):
                files.give_name(p, files.free_path(review, p.name))
        except OSError as e:
            if p.name not in [q["file"] for q in problems]:
                problems.append({"file": p.name, "problem": files.not_moved(p, e, "it stays as it is, from an earlier finish")})
            continue
        if old:
            action.details["created"].remove(old)
            action.save()
    make(review / "To edit.json", lambda p: p.write_text(json.dumps({"trip": trip.name, "photos": [r for r in rows if r["share"]],
                                                                     "already_in_google_photos": in_google}, indent=2, ensure_ascii=False)))

    def picks(p):
        with open(p, "w", newline="") as f:
            out = csv.DictWriter(f, rows[0].keys()) if rows else None
            if out:
                out.writeheader()
                out.writerows(rows)
    make(review / "Picks.csv", picks)
