import re
import subprocess
from datetime import datetime
from pathlib import Path

from django.db import transaction
from django.db.models import Count, Q
from django.http import FileResponse, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404
from django.utils.html import escape

from . import analysis, auth, files, google, helper, importer
from . import finish as finishing
from . import space as storage
from .auth import UserError, api
from .models import Job, Media, Person, Source, Trip, Vote


BUSY = "Wait for the current task to finish"


def queue(trip, kind, **params):
    with transaction.atomic():
        if trip.jobs.filter(state__in=[Job.QUEUED, Job.RUNNING]).exists():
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
    response.set_cookie(auth.COOKIE, token, max_age=int(auth.MAX_AGE.total_seconds()), httponly=True, samesite="Strict")
    return response


@api("GET", "POST", owner=True)
def people(request):
    if request.method == "POST":
        name = str(request.data.get("name", "")).strip()[:60]
        if not name:
            raise UserError("Enter a name")
        p, _ = Person.objects.get_or_create(name=name, defaults={"role": Person.VOTER})
        return {"person": person_json(p), "code": auth.new_code(p), "address": f"http://{lan_address()}:3000"}
    return {"people": [{**person_json(p), "devices": p.devices.count()} for p in Person.objects.all()], "address": f"http://{lan_address()}:3000"}


@api("DELETE", owner=True)
def person(request, person_id):
    """Sign out all of a person's devices. Their votes stay."""
    get_object_or_404(Person, id=person_id).devices.all().delete()
    return {"ok": True}


def lan_address():
    for card in ("en0", "en1"):
        out = subprocess.run(["ipconfig", "getifaddr", card], capture_output=True, text=True).stdout.strip()
        if out:
            return out
    return "localhost"


@api("GET", owner=True)
def connected(request):
    cameras = [{"kind": Source.CAMERA, **c} for c in helper.run("camera-list")[-1]["cameras"]]
    return {"devices": importer.cards() + cameras}


@api("POST", owner=True)
def choose(request):
    return {"path": pick('file of type {"zip"} with prompt "Choose a Google Takeout zip"' if request.data.get("zip") else 'folder with prompt "Choose a folder of photos"')}


def pick(what):
    """Open the Mac's own file picker. Returns an empty string if it's cancelled."""
    r = subprocess.run(["osascript", "-e", "activate", "-e", f"POSIX path of (choose {what})"], capture_output=True, text=True)
    return r.stdout.strip().rstrip("/")


@api("GET", "POST", owner=True)
def google_account(request):
    if request.method == "POST":
        action = request.data.get("action")
        if action == "setup":
            path = pick('file of type {"json"} with prompt "Choose the file you downloaded from Google"')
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
    return queue(t, "upload")


@api("GET", "POST")
def trips(request):
    if request.method == "POST":
        if request.person.role != Person.OWNER:
            raise UserError("Only the trip owner can add trips")
        name = files.safe_name(str(request.data.get("name", "")).strip())
        if Trip.objects.filter(name__iexact=name).exists() or files.photo_dir(Trip(name=name)).exists():
            raise UserError("A trip with that name already exists")
        return {"id": Trip.objects.create(name=name).id}
    rows = Trip.objects.annotate(total=Count("media", filter=~Q(media__state=Media.TRASHED))).order_by("-id")
    covers = {t: (i, v) for t, i, v in Media.objects.filter(analyzed=True, error="").exclude(state=Media.TRASHED).order_by("-id").values_list("trip_id", "id", "version")}
    return {"trips": [{"id": t.id, "name": t.name, "total": t.total, "cover": covers.get(t.id, [None])[0], "cover_v": covers.get(t.id, [0, 0])[1], "finished": bool(t.finished_at)} for t in rows]}


@api("GET")
def trip(request, trip_id):
    t = get_object_or_404(Trip, id=trip_id)
    owner = request.person.role == Person.OWNER
    # Errors and problems can name folders on the Mac, so only the owner sees them.
    jobs = [{"id": j.id, "kind": j.kind, "state": j.state, "done": j.done, "total": j.total, "message": j.message if owner else "",
             "error": j.error if owner or not j.error else "Something went wrong on the Mac", "result": j.result if owner else {}} for j in t.jobs.order_by("-id")[:12]]
    return {"id": t.id, "name": t.name, "finished": bool(t.finished_at), "album_url": t.google_album_url, "album_verified": bool(t.album_verified_at), "jobs": jobs,
            "people": [person_json(p) for p in Person.objects.all()],
            "sources": [{"id": s.id, "kind": s.kind, "label": s.label, "managed": s.managed, "count": s.count, "problems": s.skipped if owner else []}
                        for s in t.sources.annotate(count=Count("media")).order_by("id")]}


@api("POST", owner=True)
def start_import(request, trip_id):
    t = get_object_or_404(Trip, id=trip_id)
    kind, location = request.data.get("kind"), str(request.data.get("location", ""))
    if kind not in (Source.FOLDER, Source.CARD, Source.CAMERA, Source.TAKEOUT):
        raise UserError("Unknown source")
    if kind != Source.CAMERA and not Path(location).exists():
        raise UserError("That location isn't available")
    managed = kind != Source.FOLDER or bool(request.data.get("managed", True))
    label = str(request.data.get("label") or Path(location).name)[:200]
    s, _ = Source.objects.get_or_create(trip=t, kind=kind, location=location, managed=managed, defaults={"label": label})
    return {"job": Job.objects.create(trip=t, kind="import", params={"source": s.id}).id}


@api("GET")
def media_list(request, trip_id):
    t = get_object_or_404(Trip, id=trip_id)
    votes = {}
    for person_id, media_id, choice in Vote.objects.filter(media__trip=t).values_list("person_id", "media_id", "choice"):
        votes.setdefault(media_id, {})[person_id] = choice
    mine, owner = request.person.id, request.person.role == Person.OWNER
    items = []
    for m in t.media.filter(analyzed=True).exclude(state=Media.TRASHED).defer("fingerprint"):
        v = votes.get(m.id, {})
        # Votes stay hidden from the other person until they've made their own choice.
        items.append({"id": m.id, "kind": m.kind, "file": m.filename, "taken": m.taken_at and m.taken_at.isoformat(), "w": m.width if m.orientation in (1, 3) else m.height,
                      "h": m.height if m.orientation in (1, 3) else m.width, "v": m.version, "group": m.group_id, "soft": m.soft, "sharp": m.sharpness, "faces": len(m.faces),
                      "face": m.faces[0] if m.faces else m.focus or None, "unsure": m.orientation_source == "guessed", "seconds": m.duration, "error": m.error if owner or not m.error else "It may be damaged.", "state": m.state,
                      "place": m.latitude is not None, "source": m.source_id, "votes": v if owner or mine in v else {}})
    return {"media": items, "groups": {g.id: g.resolved for g in t.groups.all()}, "me": mine}


def get_media(media_id):
    return get_object_or_404(Media.objects.exclude(state=Media.TRASHED), id=media_id)


@api("POST")
def vote(request, media_id):
    m, choice = get_media(media_id), request.data.get("choice")
    if choice is None:
        Vote.objects.filter(person=request.person, media=m).delete()
    elif choice in Vote.CHOICES:
        Vote.objects.update_or_create(person=request.person, media=m, defaults={"choice": choice})
    else:
        raise UserError("Unknown choice")
    visible = choice is not None or request.person.role == Person.OWNER
    return {"votes": dict(m.votes.values_list("person_id", "choice")) if visible else {}}


@api("POST")
def votes(request):
    """Save many votes at once. Photos that are gone are skipped, so one can't hold up the rest."""
    wanted = {int(v["id"]): v["choice"] for v in request.data["votes"][:500]}
    if not set(wanted.values()) <= {None, *Vote.CHOICES}:
        raise UserError("Unknown choice")
    known = set(Media.objects.exclude(state=Media.TRASHED).filter(id__in=wanted).values_list("id", flat=True))
    with transaction.atomic():
        Vote.objects.filter(person=request.person, media__in=[i for i in known if wanted[i] is None]).delete()
        Vote.objects.bulk_create([Vote(person=request.person, media_id=i, choice=wanted[i], updated_at=datetime.now()) for i in known if wanted[i]],
                                 update_conflicts=True, unique_fields=["person", "media"], update_fields=["choice", "updated_at"])
    found = {i: {} for i in known}
    for media_id, person_id, choice in Vote.objects.filter(media__in=known).values_list("media_id", "person_id", "choice"):
        found[media_id][person_id] = choice
    owner = request.person.role == Person.OWNER
    return {"votes": {i: v if owner or wanted[i] else {} for i, v in found.items()}}


@api("POST")
def rotate(request, media_id):
    """Turn a photo a quarter turn. Or, after turning it, give the same turns to later photos guessed the same way."""
    m = get_media(media_id)
    if m.kind != Media.PHOTO:
        raise UserError("Rotate videos in Resolve")
    right, left = {1: 6, 6: 3, 3: 8, 8: 1}, {6: 1, 3: 6, 8: 3, 1: 8}
    turns, changed = request.data.get("following"), []
    if turns is None:
        changed, new = [m], (left if request.data.get("left") else right).get(m.orientation, 1)
    elif turns in (1, 2, 3):
        old = new = m.orientation
        for _ in range(turns):
            old = left.get(old, 1)
        for other in m.trip.media.filter(state=Media.ACTIVE, kind=Media.PHOTO, taken_at__gt=m.taken_at).order_by("taken_at", "filename"):
            if other.orientation_source != "guessed" or other.orientation != old:
                break
            changed.append(other)
    else:
        raise UserError("Unknown turn")
    for x in changed:
        analysis.rotate(x, new)
    return {"changed": len(changed)}


@api("POST")
def settle_group(request, trip_id, group_id):
    """Keep some shots in a group and reject the rest, as this person's votes."""
    t = get_object_or_404(Trip, id=trip_id)
    g = get_object_or_404(t.groups, id=group_id)
    keep, choice = set(request.data.get("keep", [])), request.data.get("choice", Vote.ALBUM)
    members = list(g.media.all())
    if not keep <= {m.id for m in members} or choice not in (Vote.ALBUM, Vote.SHARE):
        raise UserError("Those photos aren't in this group")
    for m in members:
        current = Vote.objects.filter(person=request.person, media=m).values_list("choice", flat=True).first()
        new = (current if current == Vote.SHARE else choice) if m.id in keep else Vote.REJECT
        Vote.objects.update_or_create(person=request.person, media=m, defaults={"choice": new})
    if request.person.role == Person.OWNER:
        g.resolved = True
        g.save()
    return {"ok": True}


@api("POST", owner=True)
def finish(request, trip_id):
    return queue(get_object_or_404(Trip, id=trip_id), "finish")


@api("POST", owner=True)
def undo(request, trip_id):
    result = alone(finishing.undo_last, get_object_or_404(Trip, id=trip_id))
    if result is None:
        raise UserError("There's nothing to undo")
    return result


@api("GET", owner=True)
def space(request, trip_id):
    return storage.usage(get_object_or_404(Trip, id=trip_id))


@api("POST", owner=True)
def trash(request, trip_id):
    if request.data.get("confirm") is not True:
        raise UserError("Not confirmed")
    return alone(storage.trash_rejects, get_object_or_404(Trip, id=trip_id))


@api("POST", owner=True)
def cleanup(request, trip_id):
    t = get_object_or_404(Trip, id=trip_id)
    if request.data.get("start"):
        if not t.album_verified_at:
            raise UserError("Confirm the Google Photos album first")
        return queue(t, "check")
    ids = [int(i) for i in request.data.get("ids", [])]
    step, token = storage.confirm(t, ids, str(request.data.get("token", "")), str(request.data.get("answer", "")))
    if step == storage.STEPS:
        return {"step": step, **queue(t, "erase", ids=ids)}
    return {"step": step, "token": token}


NAMES = {"thumb": "thumb.jpg", "view": "view.jpg", "play": "play.mp4"}


def serve(request, media_id, name):
    if not request.person:
        return HttpResponse(status=401)
    m = get_media(media_id)
    if name == "full" and m.kind == Media.PHOTO:
        path = analysis.full_image(m)
    elif name in NAMES or re.fullmatch(r"frame[0-5]", name):
        path = analysis.folder(m.id) / NAMES.get(name, f"{name}.jpg")
    else:
        return HttpResponse(status=404)
    if not path.exists():
        return HttpResponse(status=404)
    return ranged(request, path)


def ranged(request, path):
    """Serve a file with byte ranges, which Safari needs for video."""
    size = path.stat().st_size
    kind = "video/mp4" if path.suffix == ".mp4" else "image/jpeg"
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
