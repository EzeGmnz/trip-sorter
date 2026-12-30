"""What assistants may know. Every answer is built from the names below, so something new in the app stays private until it's added here.

Left out on purpose: votes on photos they haven't chosen for (as for anyone else), who is in a photo and where faces are, coordinates,
searching by what photos show, collections, full paths, album links, looks, and anything that gives away a single choice of the owner, like the name of the file a task is on.

Good to know:
- What gives away a choice is also `state` after finishing, and errors from tasks that work on chosen photos. `plain` drops any message with a path in it.
"""
import io
import re
from collections import Counter

import numpy as np
from PIL import Image

from .. import analysis, choices, folders
from .. import parts as splitting
from .. import sources as kinds
from ..auth import UserError
from ..models import Job, Media, Person, Source, Trip, Vote

LIMIT, SETS, IN_SET = 50, 20, 30
# The longest side in pixels, and about the most bytes. Eight small or four large ones then fit in the 1 MB that some programs take.
SIZES = {"small": (512, 90_000), "large": (1024, 180_000)}
# A path that starts at the top of a disk, a home folder or a Windows drive.
PATH = re.compile(r"(?<![\w.])(?:~|[A-Za-z]:)?[/\\]+[^\s/\\]")
VAGUE = "Something went wrong on the Mac. The owner can see what in Trip Sorter."
# These tasks work on chosen photos, and their problems name one.
TELLS = ("import", "analyze", Job.PARTS)
RESULTS = ("added", "duplicates", "analyzed", "unreadable", "album", "share", "rejected", "parts", "unnamed", "waiting")


def plain(text):
    """A message without any place on this Mac. When in doubt it says nothing."""
    text = re.sub(r"""(['"])[/~][^'"]*/([^'"/]+)\1""", r"\1\2\1", str(text))
    return VAGUE if PATH.search(text) else text


def name_of(file):
    return re.split(r"[/\\]", str(file).rstrip("/\\"))[-1]


def rows(trip, person, **only):
    """The trip's photos the way this assistant may see them."""
    # Imported here, because the app's own views come first.
    from ..views import list_json
    return list_json(trip, person, trip.media.filter(**only))


# Finding photos, with the same filters as `frontend/lib/filter.ts`

def kept(choice):
    return choice in choices.KEPT


def passed(choice):
    return choice in (Vote.MAYBE, Vote.REJECT)


def mine(m, me):
    return m["votes"].get(me)


def others(m, me):
    return [c for p, c in m["votes"].items() if p != me]


def decision(m, me):
    """What was decided, as far as this assistant is concerned. Follows `decision` in `lib/media.ts`."""
    if "decided" not in m:
        return mine(m, me)
    return m["decided"]["choice"] if m["decided"] else Vote.MAYBE if m["stuck"] or mine(m, me) == Vote.MAYBE else None


def shape(m):
    return "vertical" if m["h"] > m["w"] else "horizontal"


def day(m):
    return "" if m["error"] or not m["taken"] else m["taken"][:10]


FLAGS = {
    "maybe_blurry": lambda m, me, similar: m["soft"],
    "rotation_to_check": lambda m, me, similar: m["unsure"],
    "similar_shots": lambda m, me, similar: m["group"] in similar,
    "with_people": lambda m, me, similar: m["faces"] > 0,
    "could_not_open": lambda m, me, similar: bool(m["error"]),
    "others_kept_you_did_not": lambda m, me, similar: passed(mine(m, me)) and any(map(kept, others(m, me))),
    "you_kept_others_did_not": lambda m, me, similar: kept(mine(m, me)) and any(map(passed, others(m, me))),
    "someone_not_sure": lambda m, me, similar: not m.get("decided") and (bool(m.get("stuck")) or Vote.MAYBE in m["votes"].values()),
    "disagree": lambda m, me, similar: mine(m, me) is not None and any(c != mine(m, me) for c in others(m, me)),
    "someone_kept": lambda m, me, similar: kept((m.get("decided") or {}).get("choice")) or any(map(kept, m["votes"].values())),
}
ORDERS = {
    "oldest": (lambda m: (m["taken"] or "", m["file"], m["id"]), False),
    "newest": (lambda m: (m["taken"] or "", m["file"], m["id"]), True),
    "least_sharp": (lambda m: (float("inf") if m["sharp"] is None else m["sharp"], m["taken"] or "", m["id"]), False),
}
OPTIONS = {"choice": ("todo", *Vote.CHOICES), "kind": (Media.PHOTO, Media.VIDEO), "shape": ("horizontal", "vertical"), "only": tuple(FLAGS)}


def wanted(query, key, allowed=None):
    values = [v for v in query.get(key, "").split(",") if v]
    if allowed and set(values) - set(allowed):
        raise UserError(f"Unknown {key}. It can be: {', '.join(allowed)}")
    return values


def similar_in(found):
    """Sets with at least two shots that can be shown."""
    sizes = Counter(m["group"] for m in found if m["group"] is not None and not m["error"])
    return {g for g, n in sizes.items() if n > 1}


def number(query, key, usual, least, most):
    return max(least, min(int(query.get(key) or usual), most))


def page(items, query, most, usual):
    """Part of a list, and where the next part starts."""
    start, limit = number(query, "start", 0, 0, 10 ** 9), number(query, "limit", usual, 1, most)
    end = start + limit
    return items[start:end], {"total": len(items), "start": start, "next": end if end < len(items) else None}


def find(trip, person, query):
    choice, kind, form, only = (wanted(query, k, allowed) for k, allowed in OPTIONS.items())
    days, inside, source = wanted(query, "day"), [int(p) for p in wanted(query, "part")], [int(s) for s in wanted(query, "source")]
    ids = {int(i) for i in wanted(query, "ids")}
    order = query.get("order") or "oldest"
    if order not in ORDERS:
        raise UserError(f"Unknown order. It can be: {', '.join(ORDERS)}")
    me, everything = person.id, rows(trip, person)
    similar = similar_in(everything)
    narrowed = any((choice, kind, form, only, days, inside, source))
    found = [m for m in everything if (not ids or m["id"] in ids) and (not narrowed or not m["error"] or "could_not_open" in only)
             and (not choice or (decision(m, me) or "todo") in choice) and (not kind or m["kind"] in kind) and (not form or shape(m) in form)
             and (not days or day(m) in days) and (not inside or (m["part"] or 0) in inside) and (not source or m["source"] in source)
             and all(FLAGS[f](m, me, similar) for f in only)]
    key, back = ORDERS[order]
    shown, where = page(sorted(found, key=key, reverse=back), query, LIMIT, 25)
    names, more = splitting.named(trip), details([m["id"] for m in shown])
    return {**where, "photos": [{**brief(m, person, names, similar), **more[m["id"]]} for m in shown]}


def details(ids):
    return {i: {k: v for k, v in (("camera", camera), ("iso", iso)) if v} for i, camera, iso in Media.objects.filter(id__in=ids).values_list("id", "camera", "iso")}


def brief(m, person, names, similar):
    """One photo. What doesn't apply is left out, so a long list stays short."""
    out = {"id": m["id"], "kind": m["kind"], "file": name_of(m["file"]), "taken": m["taken"], "width": m["w"], "height": m["h"], "source": m["source"],
           "your_choice": mine(m, person.id)}
    extra = {"part": m["part"] and names.get(m["part"]), "similar_set": m["group"] if m["group"] in similar else None, "seconds": m["seconds"], "sharpness": m["sharp"] and round(m["sharp"], 4),
             "maybe_blurry": m["soft"], "rotation_to_check": m["unsure"], "with_people": m["faces"] > 0, "live_photo": m["live"], "says_where": m["place"],
             "problem": plain(m["error"])}
    out |= {k: v for k, v in extra.items() if v}
    if len(m["votes"]) > (person.id in m["votes"]):
        owners = set(Person.objects.filter(role=Person.OWNER).values_list("id", flat=True))
        out["other_choices"] = [{"by": "owner" if p in owners else "someone else", "choice": c} for p, c in m["votes"].items() if p != person.id]
    if "decided" in m:
        out["decided"] = m["decided"] and m["decided"]["choice"]
        out |= {"waits_for_owner": True} if m["stuck"] else {}
    return out


# A trip

def trips(person):
    voted = Counter(Vote.objects.filter(person=person).values_list("media__trip", flat=True))
    return {"trips": [{"id": t.id, "name": t.name, **progress(t), "your_suggestions": voted[t.id]} for t in Trip.objects.order_by("-id")]}


def ready(trip):
    return trip.media.filter(analyzed=True, still=None).exclude(state=Media.TRASHED)


def progress(trip):
    """How far everyone is. Only numbers, because which photos the owner chose is theirs to tell."""
    known = set(ready(trip).filter(error="").values_list("id", flat=True))
    firm = sum(i in known and c != Vote.MAYBE for i, c in choices.decided(trip).items())
    return {"photos_and_videos": len(known), "decided": firm, "still_to_decide": len(known) - firm, "finished": bool(trip.finished_at),
            "reviewing": "split deck, assistants can't choose" if trip.mode == Trip.SPLIT else "everyone reviews everything, the owner decides"}


def trip(t, person, may_change):
    found = rows(t, person)
    days = Counter(filter(None, map(day, found)))
    mine_ = Counter(decision(m, person.id) or "todo" for m in found if not m["error"])
    return {"id": t.id, "name": t.name, **progress(t), "your_choices": dict(mine_), "sets_of_similar_shots": len(similar_in(found)),
            "days": [{"day": d, "photos": n} for d, n in sorted(days.items())], **parts(t, may_change),
            "sources": [{"id": s.id, "kind": s.kind, "name": name_of(s.label), "photos": s.media.filter(still=None).count(), "problems": sum(p.get("more", 1) for p in s.skipped)} for s in t.sources.order_by("id")],
            "tasks": [task(j) for j in t.jobs.exclude(kind__in=Job.QUIET).order_by("-id")[:8]], "finishing": finishing(t), "you_may_change_things": may_change}


def parts(t, may_change):
    """Named parts. The ones without a name are only suggestions for the owner, so they show once assistants may name them."""
    out = {"parts": [], **({"parts_without_a_name": []} if may_change else {})}
    for p in splitting.parts_in(t):
        row = {"id": p["id"], "photos": p["count"], "days": p["days"]}
        if p["name"]:
            out["parts"].append({**row, "name": p["name"]})
        elif may_change:
            out["parts_without_a_name"].append({**row, "near": p["near"], "why": p["why"], "some_photos": [m["id"] for m in p["photos"]]})
    return out


def task(j):
    out = {"id": j.id, "kind": j.kind, "state": j.state, "done": j.done, "total": j.total}
    if j.error:
        out["error"] = plain(j.error) if j.kind in TELLS else VAGUE
    # Only numbers by name. A result also holds paths, and which files were chosen.
    return out | {k: v for k in RESULTS if type(v := j.result.get(k)) is int}


def finishing(t):
    """What finishing would do now, in numbers. Follows `finishPlan` in `lib/media.ts`, except that assistants hear nothing about looks.

    So a photo from Google that gets a copy because of its look still counts as already there.
    """
    votes, out = choices.decided(t), dict.fromkeys(("album", "share", "already_in_google_photos", "moved_to_rejects", "rejected_but_left_in_place"), 0)
    for i, error, frame, managed, source in ready(t).values_list("id", "error", "frame", "managed", "source__kind"):
        choice = votes.get(i)
        if choice == Vote.REJECT:
            out["moved_to_rejects" if managed else "rejected_but_left_in_place"] += 1
        elif kept(choice) and not error:
            out["already_in_google_photos" if choice == Vote.ALBUM and frame is None and source in (Source.TAKEOUT, Source.GOOGLE) else "album"] += 1
            out["share"] += choice == Vote.SHARE
    return {**out, "album_divided_by": folders.division(t) or "nothing", "replaces_the_folders_from_before": bool(t.finished_at), "can_be_undone_now": bool(t.finished_at)}


# Similar shots and problems

def sets(t, person, query):
    found, names = rows(t, person), splitting.named(t)
    similar, groups = similar_in(found), {}
    for m in found:
        if m["group"] in similar and not m["error"]:
            groups.setdefault(m["group"], []).append(m)
    shown, where = page(list(groups.items()), query, SETS, 10)

    def one(key, shots):
        rated = sorted((m for m in shots if m["sharp"] is not None), key=lambda m: -m["sharp"])
        clear = len(rated) > 1 and rated[0]["sharp"] > rated[1]["sharp"]
        return {"id": key, "shots": len(shots), "sharpest": rated[0]["id"] if clear else None, "you_chose_for_all": all(decision(m, person.id) not in (None, Vote.MAYBE) for m in shots),
                "photos": [brief(m, person, names, similar) for m in shots[:IN_SET]]}
    return {**where, "sets": [one(*g) for g in shown]}


def problems(t, query):
    """Files that couldn't be opened, and what an import left out or had trouble with."""
    out = [{"photo": i, "file": name_of(f), "problem": plain(e)} for i, f, e in ready(t).exclude(error="").values_list("id", "filename", "error")]
    for s in t.sources.order_by("id"):
        out += [{"source": s.id, "file": name_of(p["file"]), "problem": plain(p["problem"]), "left_out_on_purpose": bool(p.get("left"))} for p in s.skipped]
    shown, where = page(out, query, LIMIT, 25)
    return {**where, "problems": shown}


# Pictures

def picture(m, size):
    """A small copy with nothing but the pixels in it: no camera, time, place or notes."""
    view, (longest, most) = analysis.folder(m.id) / "view.jpg", SIZES[size]
    if m.error or not view.exists():
        raise UserError("There's no picture of this one, because it couldn't be opened")
    with Image.open(view) as im:
        im.thumbnail((longest,) * 2, Image.Resampling.LANCZOS)
        bare = Image.fromarray(np.array(im.convert("RGB")))
    for quality in (78, 65, 50, 35):
        out = io.BytesIO()
        bare.save(out, "JPEG", quality=quality, optimize=True)
        if out.tell() <= most:
            break
    return out.getvalue()


def importable(t, source_id):
    """A source the trip already has that can be imported from again. Never AirDrop's folder: that would bring in everything anyone sent."""
    s = t.sources.filter(id=source_id).first()
    if not s:
        raise UserError("This trip has no such source")
    if s.kind == Source.AIRDROP:
        raise UserError("The owner picks what comes from AirDrop, in the app")
    if s.kind == Source.DRIVE:
        raise UserError("Only the owner imports from Google Drive, in the app")
    if s.kind == Source.PHONE and kinds.get(s.kind).paused(s):
        raise UserError("This phone's import was stopped. Only the owner can carry on with it, in the app.")
    kinds.get(s.kind).check(s.location)
    return s


def in_trip(t, ids, most):
    """Checks a list of photos to change: all in this trip, and not too many at once."""
    ids = {int(i) for i in ids}
    if not 0 < len(ids) <= most:
        raise UserError(f"Give 1 to {most} photos at a time")
    found = set(ready(t).filter(id__in=ids).values_list("id", flat=True))
    if ids - found:
        raise UserError(f"These photos aren't in this trip: {', '.join(map(str, sorted(ids - found)[:10]))}")
    return ids


