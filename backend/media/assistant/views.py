"""Every address that an assistant's token opens, and the one where the owner decides about them."""
from functools import wraps

from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404

from .. import analysis, choices, finish as finishing
from .. import parts as splitting
from ..auth import UserError, api
from ..models import AssistantChange, Job, Media, Source, Trip, Vote
from ..sources.views import stop_job
from ..views import alone, queue
from . import access, look

SUGGESTIONS, TURNS, PLACED = 50, 50, 200
WAYS = {"same_as_before": None, "nothing": "", "parts": finishing.PARTS, "days": finishing.DAYS}


@api("GET", "POST", owner=True)
def settings(request):
    """Turning assistants on and off, and what they changed. Only for the owner."""
    out = {}
    if request.method == "POST":
        action = request.data.get("action")
        if action == "on":
            access.turn_on()
        elif action == "off":
            access.turn_off()
        elif action == "changes":
            access.let_change(request.data.get("allowed") is True)
        elif action == "undo":
            out = access.undo(int(request.data["change"]))
        else:
            raise UserError("Unknown action")
    found = access.current()
    return {**out, "on": bool(found and found.token_hash), "changes": bool(found and found.may_change), "name": found.person.name if found else access.NAME, "setup": access.setup(), **access.log()}


def asked(*methods, change=False):
    """An address for assistants. With `change`, only while the owner also lets them change things."""
    def wrap(view):
        @api(*methods, assistant=True)
        @wraps(view)
        def inner(request, *args, **kwargs):
            if change and not request.person.assistant.may_change:
                return JsonResponse({"error": "The owner only lets assistants look and suggest. They can allow changes in Trip Sorter, under People, Assistants."}, status=403)
            try:
                return view(request, *args, **kwargs)
            except UserError as e:
                # Written for the owner, so it can name a folder.
                raise UserError(look.plain(e))
            except Http404:
                return JsonResponse({"error": "There's no such trip, photo or task. It may be gone."}, status=404)
        return inner
    return wrap


def trip_of(trip_id):
    return get_object_or_404(Trip, id=trip_id)


# Look

@asked("GET")
def trips(request):
    return look.trips(request.person)


@asked("GET")
def trip(request, trip_id):
    return look.trip(trip_of(trip_id), request.person, request.person.assistant.may_change)


@asked("GET")
def photos(request, trip_id):
    return look.find(trip_of(trip_id), request.person, request.GET)


@asked("GET")
def sets(request, trip_id):
    return look.sets(trip_of(trip_id), request.person, request.GET)


@asked("GET")
def problems(request, trip_id):
    return look.problems(trip_of(trip_id), request.GET)


@asked("GET")
def picture(request, media_id):
    size, m = request.GET.get("size", "small"), get_object_or_404(Media.objects.exclude(state=Media.TRASHED), id=media_id, analyzed=True, still=None)
    if size not in look.SIZES:
        raise UserError("Unknown size")
    return HttpResponse(look.picture(m, size), content_type="image/jpeg")


# Suggest

@asked("POST")
def suggest(request, trip_id):
    """The assistant's own votes. `choices.save` refuses them in a split deck."""
    t = trip_of(trip_id)
    wanted = {int(s["photo"]): s["choice"] for s in request.data["suggestions"]}
    look.in_trip(t, wanted, SUGGESTIONS)
    choices.save(request.person, {i: choices.read_change({"choice": c}) for i, c in wanted.items()})
    access.note_suggestions(t, wanted)
    return {"saved": len(wanted), "your_suggestions": Vote.objects.filter(person=request.person, media__trip=t).count()}


# Change

@asked("POST", change=True)
def parts(request, trip_id):
    """Naming and arranging. Looking for parts isn't here, because that asks Apple about places."""
    t, action, data = trip_of(trip_id), request.data.get("action"), request.data
    if action not in ("name", "merge", "remove", "put", "take"):
        raise UserError("Unknown action")
    names = dict(t.parts.values_list("id", "name"))
    ids = look.in_trip(t, data.get("photos", []), PLACED) if action in ("put", "take") else set()
    count = len(ids) if ids else t.media.filter(part=int(data["part"]), still=None).count()
    given = {k: data[k] for k in ("part", "into", "name") if data.get(k) is not None}
    splitting.correct(t, action, {**given, "media": sorted(ids)})
    part, into = (names.get(int(given[k]), "") if k in given else "" for k in ("part", "into"))
    now = str(given.get("name", "")).strip()[:splitting.LONGEST]
    # Merging keeps the name of the part that stays, or else of the other.
    details = {"name": {"name": part, "into": now}, "merge": {"name": part, "into": into or part}, "remove": {"name": part}, "put": {"into": part or now}, "take": {}}[action]
    access.note(t, AssistantChange.PARTS, action=action, count=count, **details)
    return look.parts(t, True)


@asked("POST", change=True)
def turn(request, trip_id):
    """Quarter turns to the right. None says that a guessed rotation is right."""
    t, turns = trip_of(trip_id), request.data.get("turns")
    if type(turns) is not int or turns not in range(4):
        raise UserError("Unknown turn")
    ids = look.in_trip(t, request.data.get("photos", []), TURNS)
    with analysis.TURNING:
        found = [m for m in t.media.filter(id__in=ids, kind=Media.PHOTO, error="") if turns or m.orientation_source in ("guessed", "likely")]
        before = {m.id: [m.orientation, m.orientation_source] for m in found}
        analysis.rotate(found, turns)
        if found:
            access.note_turns(t, {m.id: [*before[m.id], m.orientation] for m in found})
    return {"turned" if turns else "confirmed": sorted(before), "left_alone": sorted(ids - before.keys())}


@asked("POST", change=True)
def start_import(request, trip_id):
    t = trip_of(trip_id)
    s = look.importable(t, int(request.data["source"]))
    started = queue(t, "import", source=s.id)
    access.note(t, AssistantChange.IMPORT, source=s.label, **started)
    return {"task": started["job"]}


@asked("POST", change=True)
def stop_import(request, trip_id):
    """Stops an import of this trip, whoever started it. What it added stays."""
    t = trip_of(trip_id)
    job = get_object_or_404(Job, id=int(request.data["task"]), trip=t, kind="import")
    state = stop_job(kind="import", id=job.id, trip=t)
    if job.state in (Job.QUEUED, Job.RUNNING):
        access.note(t, AssistantChange.STOP, source=Source.objects.get(id=job.params["source"]).label)
    return {"task": job.id, "state": state}


@asked("POST", change=True)
def finish(request, trip_id):
    t, by = trip_of(trip_id), request.data.get("divide_by", "same_as_before")
    if by not in WAYS:
        raise UserError(f"Unknown way to divide the album. It can be: {', '.join(WAYS)}")
    plan = look.finishing(t)
    if not plan["album"] + plan["already_in_google_photos"]:
        raise UserError("Nothing is marked for the album yet. Only the owner's choices count.")
    started = queue(t, "finish", by=WAYS[by])
    access.note(t, AssistantChange.FINISH, **started)
    return {"task": started["job"], "doing": plan}


@asked("POST", change=True)
def undo(request, trip_id):
    t = trip_of(trip_id)
    result = alone(finishing.undo_last, t)
    if result is None:
        raise UserError("There's nothing to undo")
    access.note(t, AssistantChange.UNDO)
    # What stayed as a last copy is told to the owner. An assistant only hears for how many photos.
    lost = result.get("last_copies")
    return {"undone": True, "kept_because_edited": len(result["kept_edited"]), **({"photos_whose_copies_stayed_because_the_original_is_missing": lost} if lost else {})}
