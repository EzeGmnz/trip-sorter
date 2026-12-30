import io
import logging
import os
import re
from pathlib import Path

from django.conf import settings
from django.db import transaction
from django.db.models import Case, Count, F, FilteredRelation, IntegerField, Q, Value, When, Window
from django.db.models.functions import RowNumber
from django.http import FileResponse, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404
from django.utils.html import escape

from . import analysis, arrange, auth, away, choices, clock, collect, deal, faces, files, google, looks, maps, reference, search, system, tell
from . import folders, making, finish as finishing, undo as undoing
from . import parts as splitting
from . import camera, space as storage, trash as trashing
from . import sources as kinds
from .auth import UserError, api
from .models import Face, Job, Media, Person, Rescue, Source, Trip, Vote


logger = logging.getLogger(__name__)
BUSY = "Wait for the current task to finish"


def queue(trip, kind, **params):
    with transaction.atomic():
        if trip.jobs.filter(state__in=[Job.QUEUED, Job.RUNNING, Job.STOPPING]).exclude(kind__in=Job.QUIET).exists():
            raise UserError(BUSY)
        return {"job": Job.objects.create(trip=trip, kind=kind, params=params).id}


def alone(action, trip):
    """Run something that moves files, unless a task is already doing so."""
    with files.exclusive() as free:
        if not free:
            raise UserError(BUSY)
        return action(trip)


def person_json(p):
    return {"id": p.id, "name": p.name, "role": p.role}


def people_in(trip):
    """Who can sort, and the assistant once it suggested something here. Until then nobody needs to hear about it."""
    return Person.objects.exclude(~Q(id__in=Vote.objects.filter(media__trip=trip).values("person")), role=Person.ASSISTANT).order_by("id")


@api("GET")
def me(request):
    return person_json(request.person)


@api("POST", public=True)
def pair(request):
    found = auth.redeem(str(request.data.get("code", "")), request.headers.get("User-Agent", ""))
    if not found:
        raise UserError("That code is wrong or has expired. Ask for a new one.")
    person, token = found
    response = JsonResponse(person_json(person))
    response.set_cookie(auth.COOKIE, token, max_age=int(auth.MAX_AGE.total_seconds()), httponly=True, samesite="Strict", secure=settings.ADDRESS.startswith("https:"))
    return response


@api("GET", "POST", owner=True)
def people(request):
    if request.method == "POST":
        if "person" in request.data:
            p = get_object_or_404(choices.reviewers(), id=int(request.data["person"]))
        else:
            name = str(request.data.get("name", "")).strip()[:60]
            if not name:
                raise UserError("Enter a name")
            # A code for someone who's here signs in as them, and as the owner it can do everything. So that takes the button next to their name.
            known = next((p for p in Person.objects.all() if files.same(p.name) == files.same(name)), None)
            if known:
                raise UserError("That's what assistants are called here. Choose another name." if known.role == Person.ASSISTANT else
                                f"{known.name} is already here. Use “Connect a device” next to that name, or enter another one.")
            p = Person.objects.create(name=name, role=Person.VOTER)
        return {"person": person_json(p), "code": auth.new_code(p), "address": system.address()}
    return {"people": [{**person_json(p), "devices": p.devices.count()} for p in choices.reviewers()], "address": system.address()}


@api("DELETE", owner=True)
def person(request, person_id):
    """Sign out all of a person's devices, also ones that have a code and didn't use it yet. Their votes stay."""
    p = get_object_or_404(Person, id=person_id)
    p.paircode_set.all().delete()
    p.devices.all().delete()
    return {"ok": True}


@api("GET", owner=True)
def connected(request):
    return {"devices": kinds.attached()}


@api("POST", owner=True)
def choose(request):
    return {"path": system.choose("zip" if request.data.get("zip") else "folder")}


@api("GET", "POST", owner=True)
def google_account(request):
    if request.method == "POST":
        action = request.data.get("action")
        if action == "setup":
            path = system.choose("google")
            if path:
                google.configure(path)
        elif action == "connect":
            google.start_login()
            return {"opened": True}
        elif action == "disconnect":
            google.disconnect()
        else:
            raise UserError("Unknown action")
    return google.status()


def google_callback(request):
    """Google sends the Mac's browser here after signing in."""
    try:
        google.finish_login(request.GET)
        message = "Signed in. You can close this tab and go back to Trip Sorter."
    except UserError as e:
        message = str(e)
    return HttpResponse(f"<!doctype html><meta charset=utf-8><title>Trip Sorter</title><p>{escape(message)}</p>")


@api("POST", owner=True)
def upload(request, trip_id):
    t = get_object_or_404(Trip, id=trip_id)
    if not t.finished_at:
        raise UserError("Finish the trip first")
    if not google.status()["connected"]:
        raise UserError("Sign in to Google first")
    return queue(t, "upload", **({"check": True} if request.data.get("check") is True else {}))


@api("GET", "POST")
def trips(request):
    if request.method == "POST":
        if request.person.role != Person.OWNER:
            raise UserError("Only the trip owner can add trips")
        name = files.safe_name(str(request.data.get("name", "")).strip())
        # By how the disk compares names, because each trip needs a folder of its own. Of two people adding one at the same moment, the second waits
        # here until the first one's is there.
        with transaction.atomic():
            new = Trip(name=name)
            if any(files.one_folder(new, t) for t in Trip.objects.all()) or os.path.lexists(files.photo_dir(new)):
                raise UserError("A trip with that name already exists")
            new.save()
        return {"id": new.id}
    # Files that can't be opened aren't counted anywhere else either.
    rows = Trip.objects.annotate(total=Count("media", filter=~Q(media__state=Media.TRASHED) & Q(media__still=None, media__error=""))).order_by("-id")
    shown, left = covers(request.person, rows), choices.left_in(request.person, rows)
    return {"trips": [{"id": t.id, "name": t.name, "total": t.total, "left": left[t.id], "finished": bool(t.finished_at), "uploaded": bool(t.album_verified_at),
                       "cover": view_json(shown[t.id]) if t.id in shown else None} for t in rows]}


def covers(person, some):
    """The photo that stands for each of these trips, as one person sees it."""
    # Their own favorites come first, and photos they said no to only when there's nothing else.
    mine = FilteredRelation("votes", condition=Q(votes__person=person))
    liking = Case(*[When(own__choice=c, then=Value(n)) for n, c in enumerate((Vote.SHARE, Vote.ALBUM, None, Vote.MAYBE, Vote.REJECT)) if c],
                  default=Value(2), output_field=IntegerField())
    # A cover is wide, and a tall photo would lose most of itself.
    tall = Q(orientation__lt=5, height__gt=F("width")) | Q(orientation__gte=5, width__gt=F("height"))
    # All trips in one go. One by one, each would go through the whole library.
    first = Window(RowNumber(), partition_by="trip", order_by=("liking", "kind", "tall", "taken_at", "id"))
    best = (Media.objects.filter(trip__in=[t.id for t in some], still=None, analyzed=True, error="").exclude(state=Media.TRASHED)
            .annotate(own=mine, liking=liking, tall=tall, place=first).filter(place=1))
    found = Media.objects.defer("fingerprint").in_bulk(best.values_list("id", flat=True))
    return {m.trip_id: m for m in found.values()}


@api("GET")
def trip(request, trip_id):
    t = get_object_or_404(Trip, id=trip_id)
    owner = request.person.role == Person.OWNER
    # Errors and problems can name folders on the Mac, so only the owner sees them.
    jobs = [{"id": j.id, "kind": j.kind, "state": j.state, "done": j.done, "total": j.total, "message": j.message if owner else "",
             "error": j.error if owner or not j.error else "Something went wrong on the Mac", "result": j.result if owner else {}} for j in t.jobs.order_by("-id")[:12]]
    cover = covers(request.person, [t]).get(t.id)
    return {"id": t.id, "name": t.name, "mode": t.mode, "finished": bool(t.finished_at), "album_url": t.google_album_url, "album_verified": bool(t.album_verified_at), "jobs": jobs,
            "color": cover.color or None if cover else None,
            "parts": [{"id": i, "name": name} for i, name in splitting.named(t).items()],
            "collections": [{"id": c.id, "name": c.name} for c in t.collections.order_by("name", "id")],
            "look": {"id": t.lut_id, "strength": t.lut_strength} if owner else None,
            # The order, the crops or the stories with several photos aren't as they were when the folders were made.
            "share_changed": owner and arrange.changed(t),
            # Only once there's an album, because the first upload makes them all.
            "parts_changed": t.parts_changed and bool(t.google_album_id),
            "ready": t.media.filter(analyzed=True, still=None).exclude(state=Media.TRASHED).count(),
            "clock": clock.hint(t) if owner else None,
            "shares_folder": folders.sharing(t) if owner else [], "notices": tell.unseen(t) if owner else [],
            "people": [person_json(p) for p in people_in(t)], "who": [{"id": w.id, "name": w.name} for w in t.lookalikes.exclude(name="").order_by("name")],
            "sources": [{"id": s.id, "kind": s.kind, "label": s.label, "managed": s.managed, "count": s.count, "problems": s.skipped if owner else [],
                         "again": owner and s.kind in kinds.KINDS and kinds.get(s.kind).again(s)}
                        for s in t.sources.annotate(count=Count("media", filter=Q(media__still=None))).order_by("id")]}


@api("POST", owner=True)
def start_import(request, trip_id):
    t = get_object_or_404(Trip, id=trip_id)
    if "again" in request.data:
        s = get_object_or_404(t.sources, id=request.data["again"])
        kinds.get(s.kind).check(s.location)
    else:
        kind, location = kinds.get(request.data.get("kind")), str(request.data.get("location", ""))
        kind.check(location)
        managed = not kind.link or bool(request.data.get("managed", True))
        label = str(request.data.get("label") or Path(location).name)[:200]
        s, _ = Source.objects.get_or_create(trip=t, kind=kind.id, location=location, managed=managed, defaults={"label": label})
    only = {"only": [float(n) for n in request.data["only"]][:2]} if "only" in request.data else {}
    return {"job": Job.objects.create(trip=t, kind="import", params={"source": s.id, **only}).id}


def view_json(m):
    """What turning a photo or picking a frame can change."""
    (w, h), (faces, focus) = analysis.shown_size(m), analysis.subjects(m)
    return {"id": m.id, "v": m.version, "w": w, "h": h, "o": m.orientation, "face": faces[0] if faces else focus or None,
            "guessed": m.orientation_source in ("guessed", "likely"), "unsure": m.orientation_source == "guessed", "frame": m.frame,
            # Measured on the photo itself, so it says nothing about a frame.
            "soft": m.soft and m.frame is None, "faces": len(faces), "color": m.color or None}


def list_json(trip, person, media):
    """Photos as one person may see them, without the ones that aren't shown at all."""
    owner = person.role == Person.OWNER
    # Only the owner needs to know when the folders no longer match the choices.
    made, items = folders.made_from(trip) if owner else None, []
    media = media.filter(analyzed=True, still=None).exclude(state=Media.TRASHED)
    known, inside, parts, together = choices.shown(person, media), faces.named(trip), splitting.named(trip), collect.inside(trip)
    # Only the owner has to look at those again.
    rescued = set(Rescue.objects.filter(media__trip=trip).values_list("media", flat=True)) if owner else ()
    for m in media.select_related("clip", "lut").defer("fingerprint", "clip__fingerprint"):
        if m.id not in known:
            continue
        items.append({**view_json(m), "kind": m.kind, "file": m.filename, "taken": m.taken_at and m.taken_at.isoformat(), "shift": m.shift,
                      "group": m.group_id, "sharp": m.sharpness, "live": hasattr(m, "clip"), "seconds": m.duration, "error": m.error if owner or not m.error else "It may be damaged.",
                      "rescued": m.id in rescued,
                      # A photo in Rejects gives away the owner's No, so it says so only where that shows too.
                      "state": m.state if owner or trip.mode == Trip.SPLIT or known[m.id]["votes"] else Media.ACTIVE,
                      "place": m.latitude is not None, "source": m.source_id, "part": m.part_id if m.part_id in parts else None, "who": inside.get(m.id, []), "in": together.get(m.id, []), **known[m.id],
                      "look": looks.as_json(m) if owner else None, "log": looks.log_of(m), "made": None if made is None else was(made, m)})
    return items


def was(made, m):
    """What the folders were made from. Before there were looks, frames or clocks, nothing was said about them."""
    found = made.get(str(m.id), ["", m.orientation])
    return found + [None, "", 0][len(found) - 2:]


def groups_json(trip):
    return {g.id: g.resolved for g in trip.groups.all()}


@api("GET")
def media_list(request, trip_id):
    # The revision is read first. A change that lands meanwhile is then only sent again, never missed.
    t = get_object_or_404(Trip, id=trip_id)
    return {"media": list_json(t, request.person, t.media.all()), "groups": groups_json(t), "me": request.person.id, "mode": t.mode, "revision": t.revision}


@api("GET")
def changes(request, trip_id):
    """What changed since a revision. Someone sorting a split deck also says which photos they're on, and hears what others are on."""
    t = get_object_or_404(Trip, id=trip_id)
    since, out = int(request.GET["since"]), {"revision": t.revision}
    if t.mode == Trip.SPLIT and "hold" in request.GET:
        out["others"] = deal.hold(t, request.person, [int(i) for i in request.GET["hold"].split(",") if i])
    if not t.reset <= since <= t.revision:
        return {**out, "full": True}
    ids = set(t.media.filter(changed__gt=since).values_list("id", flat=True))
    if ids:
        out["media"] = list_json(t, request.person, t.media.filter(changed__gt=since))
        out["gone"] = sorted(ids - {m["id"] for m in out["media"]})
        out["groups"] = groups_json(t)
    return out


@api("GET", "POST", owner=True)
def mode(request, trip_id):
    """How the trip is reviewed. Asking says what a split deck would start with."""
    t = get_object_or_404(Trip, id=trip_id)
    if request.method == "POST":
        choices.switch(t, request.data.get("mode"))
        return {"mode": t.mode}
    plan, me = choices.split_plan(t), request.person.id
    unsure = Vote.objects.filter(person=request.person, choice=Vote.MAYBE, media__in=t.media.filter(still=None)).count()
    return {"mine": sum(p == me for p, _ in plan.values()), "theirs": sum(p != me for p, _ in plan.values()), "unsure": unsure}


@api("GET", "POST", owner=True)
def who(request, trip_id):
    """Who was found in the photos, and the owner's corrections."""
    t = get_object_or_404(Trip, id=trip_id)
    if request.method == "POST":
        action = request.data.get("action")
        if action == "find":
            Trip.objects.filter(id=t.id).update(find_faces=True)
            faces.later(t)
        else:
            faces.correct(t, action, request.data)
        t.refresh_from_db()
    job = t.jobs.filter(kind=Job.FACES).order_by("-id").first()
    return {"on": t.find_faces, "people": faces.people_in(t), "left": len(faces.waiting(t)) if t.find_faces else 0,
            "job": job and {"state": job.state, "done": job.done, "total": job.total, "error": job.error}}


@api("GET", owner=True)
def who_faces(request, trip_id, who_id):
    found = Face.objects.filter(media__trip=trip_id, who=who_id).exclude(media__state=Media.TRASHED).order_by("media__taken_at", "id")
    return {"faces": [{"id": i, "media": m} for i, m in found.values_list("id", "media")]}


@api("GET", "POST", owner=True)
def parts(request, trip_id):
    """The parts of a trip, and the owner's changes to them."""
    t = get_object_or_404(Trip, id=trip_id)
    if request.method == "POST":
        action = request.data.get("action")
        if action == "find":
            # Asked for by hand, so parts nobody changed start over too.
            queue(t, Job.PARTS, again=True)
            Trip.objects.filter(id=t.id).update(find_parts=True)
        else:
            splitting.correct(t, action, request.data)
        t.refresh_from_db()
    job = t.jobs.filter(kind=Job.PARTS).order_by("-id").first()
    return {"on": t.find_parts, "parts": splitting.parts_in(t), "left": splitting.usable(t).filter(part=None).count(),
            "places": splitting.usable(t).exclude(latitude=None).exists(), "clocks": job.result.get("clocks", []) if job else [],
            "job": job and {"state": job.state, "error": job.error}}


@api("GET", "POST", owner=True)
def clocks(request, trip_id):
    """The cameras of a trip, and what the owner said about their clocks."""
    t = get_object_or_404(Trip, id=trip_id)
    moved = clock.save(t, int(request.data["photo"]), request.data["seconds"], request.data.get("since"), request.data.get("until")) if request.method == "POST" else ()
    return {"cameras": clock.every(t), "moved": len(moved)}


@api("GET", "POST", owner=True)
def collections(request, trip_id):
    """What the owner put together under a name, and their changes to it."""
    t = get_object_or_404(Trip, id=trip_id)
    made = collect.correct(t, request.data.get("action"), request.data) if request.method == "POST" else None
    return {"collections": collect.every(t), "made": made}


@api("GET", "POST", owner=True)
def look_for(request, trip_id):
    """Finding photos by what's in them. The words come in the body, so they're never part of an address that something could log."""
    t = get_object_or_404(Trip, id=trip_id)
    if request.method == "POST":
        action = request.data.get("action")
        if action is None:
            return search.find(t, str(request.data["words"]))
        if action == "on":
            Trip.objects.filter(id=t.id).update(find_things=True)
            search.later(t)
        elif action == "off":
            search.forget_everything()
        else:
            raise UserError("Unknown action")
        t.refresh_from_db()
    return search.status(t)


@api("GET", owner=True)
def trip_map(request, trip_id):
    """A map of the parts, of the photos in one, or of a single photo. Coordinates stay here."""
    t, width = get_object_or_404(Trip, id=trip_id), int(request.GET.get("wide", 600))
    if "photo" in request.GET:
        return maps.of_photo(t, int(request.GET["photo"]), width)
    if "part" in request.GET:
        return maps.of_part(t, int(request.GET["part"]), width)
    return maps.of_parts(t, width, [int(i) for i in request.GET.get("only", "").split(",") if i])


@api("GET", owner=True)
def map_picture(request, trip_id, key):
    picture = maps.path(get_object_or_404(Trip, id=trip_id), key)
    if not picture.exists():
        return HttpResponse(status=404)
    return HttpResponse(picture.read_bytes(), content_type="image/jpeg")


@api("DELETE", owner=True)
def all_faces(request):
    faces.forget_everything()
    return {"ok": True}


@api("GET", owner=True)
def face_picture(request, face_id):
    face = get_object_or_404(Face.objects.select_related("media"), id=face_id)
    out = io.BytesIO()
    try:
        faces.picture(face).save(out, "JPEG", quality=85)
    except OSError:
        return HttpResponse(status=404)
    # Not kept by the browser, so deleting face data leaves none of these behind.
    return HttpResponse(out.getvalue(), content_type="image/jpeg")


def get_media(media_id):
    return get_object_or_404(Media.objects.exclude(state=Media.TRASHED), id=media_id)


def answer(person, ids, kept):
    """What a person sees of the photos they just chose for. `newer` are those where a later choice of their own, from another device, stood."""
    shown = choices.shown(person, Media.objects.filter(id__in=ids))
    split = {i: {"decided": s["decided"], "stuck": s["stuck"], "kept": i in kept} for i, s in shown.items() if "decided" in s}
    return {i: s["votes"] for i, s in shown.items()}, split, {i: s["mine"] for i, s in shown.items()}, [i for i in kept if i in shown and not (split.get(i) or {}).get("decided")]


@api("POST")
def vote(request, media_id):
    m = get_media(media_id)
    kept = choices.save(request.person, {m.id: choices.read_change(request.data)})
    votes, split, mine, newer = answer(request.person, [m.id], kept)
    return {"votes": votes[m.id], "mine": mine[m.id], **({"split": split[m.id]} if split else {}), **({"newer": True} if newer else {})}


@api("POST")
def votes(request):
    """Save many votes at once. Photos that are gone are skipped, so one can't hold up the rest."""
    wanted = {int(v["id"]): choices.read_change(v) for v in request.data["votes"][:500]}
    kept = choices.save(request.person, wanted)
    votes, split, mine, newer = answer(request.person, Media.objects.exclude(state=Media.TRASHED).filter(id__in=wanted).values("id"), kept)
    return {"votes": votes, "split": split, "mine": mine, "newer": newer}


def turns_in(request, least):
    turns = request.data.get("turns")
    if turns not in range(least, 4):
        raise UserError("Unknown turn")
    return turns


@api("POST")
def rotate(request):
    """Give photos quarter turns to the right. No turns confirms photos whose rotation was a guess."""
    turns, ids = turns_in(request, 0), [int(i) for i in request.data["ids"][:500]]
    with analysis.TURNING:
        found = list(Media.objects.exclude(state=Media.TRASHED).filter(id__in=ids, analyzed=True, error=""))
        photos = [m for m in found if m.kind == Media.PHOTO and (turns or m.orientation_source in ("guessed", "likely"))]
        if turns and found and not photos:
            raise UserError("Rotate videos in Resolve")
        analysis.rotate(photos, turns)
    return {"media": [view_json(m) for m in photos]}


def live_photo(media_id):
    m = get_media(media_id)
    if not hasattr(m, "clip"):
        raise UserError("This isn't a Live Photo")
    away.needed(m)
    if not (Path(m.path).exists() and Path(m.clip.path).exists()):
        raise UserError("This Live Photo's files aren't available. If they're on a drive, connect it and try again.")
    return m


@api("GET", "POST", owner=True)
def frame(request, media_id):
    """The frames of a Live Photo, and which of them stands for it. Nothing means the photo itself."""
    if request.method == "GET":
        m = live_photo(media_id)
        found = analysis.moments(m)
        return {"at": found["at"], "size": found["size"], "main": found["main"], "frame": m.frame}
    seconds = request.data["seconds"]
    if seconds is not None and not (type(seconds) in (int, float) and 0 <= seconds < 60):
        raise UserError("Unknown frame")
    with analysis.TURNING:
        m = live_photo(media_id)
        if seconds != m.frame:
            analysis.pick_frame(m, seconds)
            arrange.forget(m)
    return {"media": [view_json(m)]}


@api("POST")
def rotate_neighbors(request, media_id):
    """After turning a photo, give the same turns to the ones next to it that were guessed the same way."""
    turns, earlier = turns_in(request, 1), bool(request.data.get("earlier"))
    with analysis.TURNING:
        m = get_media(media_id)
        old, run = analysis.turned(m.orientation, -turns), []
        rows = list(m.trip.media.filter(Q(id=m.id) | Q(state__in=[Media.ACTIVE, Media.AWAY], kind=Media.PHOTO, analyzed=True, error="")))
        at = next(i for i, x in enumerate(rows) if x.id == m.id)
        for other in reversed(rows[:at]) if earlier else rows[at + 1:]:
            if other.orientation_source not in ("guessed", "likely") or other.orientation != old:
                break
            run.append(other)
        analysis.rotate(run, turns)
    return {"media": [view_json(x) for x in run]}


@api("POST")
def settle_group(request, trip_id, group_id):
    """Keep some shots in a group and reject the rest, as this person's votes. The answer holds what it takes to undo that."""
    t = get_object_or_404(Trip, id=trip_id)
    g = t.groups.filter(id=group_id).first()
    if "undo" in request.data:
        return unsettle(request.person, t, g, request.data["undo"])
    if not g:
        raise UserError("These shots were just put in different sets, because the trip changed. Take another look.")
    keep, choice, me = set(request.data.get("keep", [])), request.data.get("choice", Vote.ALBUM), request.person.id
    with transaction.atomic():
        known = choices.shown(request.person, g.media.all())
        if not keep <= known.keys() or choice not in (Vote.ALBUM, Vote.SHARE):
            raise UserError("Those photos aren't in this group")
        # In a split deck, the ones somebody else already decided stay as they are.
        before = {i: k.get("decided") for i, k in known.items()}
        kept = [i for i, d in before.items() if d and d["by"] != me]
        current = {i: k["votes"].get(me) for i, k in known.items() if i not in kept}
        new = {i: (c if c == Vote.SHARE else choice) if i in keep else Vote.REJECT for i, c in current.items()}
        made = {i: choices.read_change({"choice": c, "seen": [before[i]["tag"]] if before[i] else []}) for i, c in new.items()}
        choices.save(request.person, made)
        if request.person.role == Person.OWNER and not kept:
            # Not save(), which would bring back a set that was replaced meanwhile.
            t.groups.filter(id=g.id).update(resolved=True)
    return {"undo": {"votes": {i: [new[i], current[i]] for i in new}, "tags": {i: before[i] and before[i]["tag"] for i in new}, "made": {i: c.tag for i, c in made.items()}, "resolved": g.resolved}, "kept": kept}


def unsettle(person, trip, group, undo):
    """Put back the choices a set had before, except any that changed again since."""
    changes = {int(i): (new, old) for i, (new, old) in undo["votes"].items()}
    tags, made = ({int(i): tag for i, tag in undo.get(name, {}).items()} for name in ("tags", "made"))
    wanted = {i: choices.read_change({"choice": old, "tag": tags.get(i), "seen": [made[i]] if i in made else [], "undo": True}) for i, (_, old) in changes.items()}
    with transaction.atomic():
        same = [i for i, c in Vote.objects.filter(person=person, media__trip=trip, media__in=changes).values_list("media_id", "choice") if c == changes[i][0]]
        choices.save(person, {i: wanted[i] for i in same})
        if group and person.role == Person.OWNER:
            trip.groups.filter(id=group.id).update(resolved=bool(undo["resolved"]))
    return {"ok": True}


@api("GET", "POST", owner=True)
def finish(request, trip_id):
    """Make the folders. Asking says how the album could be divided."""
    t = get_object_or_404(Trip, id=trip_id)
    if request.method == "GET":
        return folders.divisions(t)
    by = request.data.get("by")
    if by not in (None, *folders.DIVISIONS):
        raise UserError("Unknown way to divide the album")
    hdr = request.data.get("hdr")
    if hdr not in (None, True, False):
        raise UserError("Unknown way to share HDR")
    return queue(t, "finish", by=by, **({} if hdr is None else {"hdr": hdr}))


@api("GET", "POST", owner=True)
def instagram(request, trip_id):
    """What finishing makes for Instagram, and whether a fast video is slow motion. Nothing means the way the phone meant it."""
    t = get_object_or_404(Trip, id=trip_id)
    if request.method == "POST":
        slow = request.data["slow"]
        if slow not in (None, True, False):
            raise UserError("Unknown speed")
        t.media.filter(id=int(request.data["id"]), kind=Media.VIDEO).update(slow=slow)
    hdr = request.GET.get("hdr")
    return finishing.for_instagram(t, None if hdr is None else hdr == "1")


@api("GET", "POST")
def share(request, trip_id):
    """How what's in Share is arranged for Instagram, and the owner's changes to it. Others only look, once it tells them no choice they may not know yet."""
    t, data = get_object_or_404(Trip, id=trip_id), getattr(request, "data", {})
    if request.method == "POST":
        if request.person.role != Person.OWNER:
            raise UserError("Only the trip owner can arrange this")
        if data.get("action") == "crop":
            arrange.crop(t, int(data["id"]), data.get("where"), data.get("crop"))
        elif data.get("action") == "order":
            arrange.order(t, data["seen"], **{what: data[what] for what in ("posts", "stories") if what in data})
        elif data.get("action") == "pick":
            arrange.pick(t, data.get("where"), data["seen"], data["ids"])
        elif data.get("action") == "match":
            reference.save(t, data.get("where"), data["seen"], data["match"])
        elif data.get("action") == "leave":
            reference.leave_out(t, data.get("where"), data["seen"], int(data["id"]), data["out"] is True)
        else:
            raise UserError("Unknown action")
    elif not arrange.may_look(request.person, t):
        return {"wait": True}
    # Like looks, only the owner sees what a place is matched to.
    return {**arrange.as_json(t), "match": reference.of_trip(t) if request.person.role == Person.OWNER else dict.fromkeys(arrange.WHERE)}


@api("POST", owner=True)
def undo(request, trip_id):
    result = alone(undoing.undo_last, get_object_or_404(Trip, id=trip_id))
    if result is None:
        raise UserError("There's nothing to undo")
    return result


@api("POST", owner=True)
def show_folder(request, trip_id):
    """Show what finishing made in the Finder. Only shown, never opened."""
    base = files.photo_dir(get_object_or_404(Trip, id=trip_id))
    # Album shows the folder it's in, with Share next to it.
    found = next((p for p in (base / "Album", base) if p.is_dir()), None)
    if not found:
        raise UserError(f"{base} isn't there anymore")
    system.reveal(found)
    return {"ok": True}


@api("POST", owner=True)
def notices(request, trip_id):
    """The owner has read these."""
    t = get_object_or_404(Trip, id=trip_id)
    tell.seen(t, [int(i) for i in request.data["seen"]])
    return {"notices": tell.unseen(t)}


@api("GET", owner=True)
def space(request, trip_id):
    return storage.usage(get_object_or_404(Trip, id=trip_id))


@api("POST", owner=True)
def trash(request, trip_id):
    if request.data.get("confirm") is not True:
        raise UserError("Not confirmed")
    t = get_object_or_404(Trip, id=trip_id)
    if "linked" in request.data:
        # Originals that are read where they are. Only the files that were on the page when the owner said yes.
        return alone(lambda trip: trashing.trash_linked(trip, str(request.data["linked"])), t)
    if "count" in request.data and request.data["count"] != trashing.rejects(t).filter(still=None).count():
        raise UserError("What can go to the Trash changed since you saw it. Take another look first.")
    return alone(trashing.trash_rejects, t)


@api("POST", owner=True)
def cleanup(request, trip_id):
    t = get_object_or_404(Trip, id=trip_id)
    if request.data.get("start"):
        camera.unlocked(t)
        return queue(t, "check")
    if request.data.get("formatted") is True:
        return alone(camera.card_formatted, t)
    ids = [int(i) for i in request.data.get("ids", [])]
    step, token = camera.confirm(t, ids, str(request.data.get("token", "")), str(request.data.get("answer", "")))
    if step == camera.STEPS:
        return {"step": step, **queue(t, "erase", files=camera.signed(token))}
    return {"step": step, "token": token}


NAMES = {"thumb": "thumb.jpg", "view": "view.jpg", "still": "still.jpg", "play": "play.mp4"}


def serve(request, media_id, name):
    if not request.person:
        return HttpResponse(status=401)
    m = get_media(media_id)
    if name == "download":
        return download(request, m)
    if spot := re.fullmatch(r"spot-(\d{1,4})-(\d{1,4})", name):
        return loupe(m, *(min(1, int(n) / 1000) for n in spot.groups()))
    if name == "full" and m.kind == Media.PHOTO:
        path = full_or_none(m)
        if not path:
            return HttpResponse(status=404)
    elif name == "phone" and m.analyzed and not m.error:
        path = analysis.phone_view(m)
    elif name == "hdr":
        path = making.hdr_view(m)
        if not path:
            return HttpResponse(status=404)
    elif name in NAMES or re.fullmatch(r"frame[0-5]|moment-\d\d?", name):
        path = analysis.folder(m.id) / NAMES.get(name, f"{name}.jpg")
    else:
        return HttpResponse(status=404)
    if not path.exists():
        return HttpResponse(status=404)
    return ranged(request, path)


def loupe(m, x, y):
    """One spot of a photo at full size, so comparing several shots doesn't load all of them whole."""
    if m.kind != Media.PHOTO or m.error or not full_or_none(m):
        return HttpResponse(status=404)
    out = io.BytesIO()
    analysis.spot(m, x, y).save(out, "JPEG", quality=88)
    return HttpResponse(out.getvalue(), content_type="image/jpeg", headers={"Cache-Control": "private, max-age=31536000, immutable"})


def full_or_none(m):
    """The full-size JPEG, or nothing when its original is somewhere this Mac can't reach now."""
    try:
        return analysis.full_image(m)
    except (OSError, ValueError, UserError):
        logger.warning("Media %s has no full-size image, because its original can't be read", m.id)


@api("GET")
def prepare(request, media_id):
    """Get a photo ready to download, so any problem shows before the download starts."""
    m = get_media(media_id)
    if m.kind != Media.PHOTO or m.error or not full_or_none(m):
        away.needed(m)
        raise UserError("The original isn't available on the Mac. If it's on a drive, connect it and try again.")
    return {"ok": True}


def download(request, m):
    """The photo at full size as someone would share it: upright, with the date it was taken and without the place."""
    path = m.kind == Media.PHOTO and not m.error and full_or_none(m)
    if not path:
        return HttpResponse(status=404)
    data = files.with_exif(path.read_bytes(), making.capture_exif(m, place=False))
    # Phones that can only save what they show ask for it without a download.
    return FileResponse(io.BytesIO(data), as_attachment="show" not in request.GET, filename=f"{Path(m.filename).stem}.jpg", content_type="image/jpeg")


def ranged(request, path):
    """Serve a file with byte ranges, which Safari needs for video."""
    size = path.stat().st_size
    kind = "video/mp4" if path.suffix in (".mp4", ".mov") else "image/jpeg"
    wanted = re.fullmatch(r"bytes=(\d*)-(\d*)", request.headers.get("Range", ""))
    if wanted and (wanted[1] or wanted[2]):
        start = int(wanted[1]) if wanted[1] else max(0, size - int(wanted[2]))
        end = min(int(wanted[2]), size - 1) if wanted[1] and wanted[2] else size - 1
        if start > end:
            return HttpResponse(status=416, headers={"Content-Range": f"bytes */{size}"})
        end = min(end, start + (8 << 20) - 1)
        with open(path, "rb") as f:
            f.seek(start)
            response = HttpResponse(f.read(end - start + 1), status=206, content_type=kind)
        response["Content-Range"] = f"bytes {start}-{end}/{size}"
    else:
        response = FileResponse(open(path, "rb"), content_type=kind)
    response["Accept-Ranges"] = "bytes"
    response["Cache-Control"] = "private, max-age=31536000, immutable"
    return response
