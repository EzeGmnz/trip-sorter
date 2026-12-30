"""What the app asks about looks, and about pictures that the feed is matched to. Only the owner sees and chooses them."""
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404

from . import adobe, editors, looks, making, match, reference, system, views
from .auth import UserError, api
from .models import Lut, Media, Trip


@api("GET", "POST", owner=True)
def every(request):
    """The looks the owner has and the ones found nearby, and loading, naming, correcting and removing them."""
    problems, added = [], None
    if request.method == "POST":
        action, lut = request.data.get("action"), None
        if action in ("name", "takes", "remove"):
            lut = get_object_or_404(Lut, id=int(request.data["id"]))
        if action == "add":
            added = looks.add(str(request.data.get("path", ""))).id
        elif action == "pick":
            path = system.choose("look")
            # A server has one folder to load from, and nobody at it to pick a file.
            if path and path.lower().endswith(looks.ENDINGS):
                added = looks.add(path).id
            elif path:
                _, problems = looks.add_all(path)
        elif action == "folder":
            path = system.choose("looks")
            if path:
                _, problems = looks.add_all(path)
        elif action == "name":
            looks.rename(lut, request.data.get("name", ""))
        elif action == "takes":
            looks.correct(lut, request.data.get("takes"))
        elif action == "remove":
            looks.remove(lut)
        else:
            raise UserError("Unknown action")
    return {"looks": looks.listed(), "nearby": looks.nearby(), "problems": problems, "added": added}


@api("POST", owner=True)
def choose(request, trip_id):
    """The look for a trip, or for some photos in it. No look is null, and `follow` gives photos what the trip has."""
    t, data = get_object_or_404(Trip, id=trip_id), request.data
    lut = get_object_or_404(Lut, id=int(data["look"])) if data.get("look") else None
    ids = [int(i) for i in data["ids"][:5000]] if "ids" in data else None
    return {"left": looks.choose(t, lut, data.get("strength", 100), ids, bool(data.get("follow")))}


@api("POST", owner=True)
def develop(request, media_id):
    """Have Photoshop put a preset on a photo, so its picture can be asked for. Takes some seconds the first time. Says whether somebody was found in it."""
    m = get_object_or_404(Media.objects.exclude(state=Media.TRASHED), id=media_id, analyzed=True, error="")
    lut = get_object_or_404(Lut, id=int(request.data["look"]), takes__in=adobe.KINDS)
    if why := looks.why_not(lut, m):
        raise UserError(why)
    return adobe.develop(m, lut, looks.open_look(lut))


@api("POST", owner=True)
def adjust(request, trip_id):
    """Brightness, contrast and a curve for the copies of some photos, and a crop for one. Null takes them off, and what isn't sent stays."""
    t, data = get_object_or_404(Trip, id=trip_id), request.data
    ids = [int(i) for i in data["ids"][:5000]]
    if "trim" in data:
        if len(ids) != 1:
            raise UserError("Only one photo can be cropped at a time")
        looks.cut(t, data["trim"], ids[0])
    return {"left": looks.adjust(t, data["tone"], ids) if "tone" in data else 0}


@api("POST", owner=True)
def open_in(request, media_id):
    """Show an original in the Finder, or open a copy of it in Lightroom or Photoshop, on the Mac."""
    m = get_object_or_404(Media.objects.exclude(state=Media.TRASHED).select_related("trip"), id=media_id)
    copy = editors.open_in(m, request.data.get("app"))
    return {"copy": copy and copy.name, "folder": copy and str(copy.parent.relative_to(copy.parents[3]))}


def picture(request, media_id, look_id, size):
    """A photo with a look at full strength, for the owner to try. The app shows other strengths by laying it over the one without."""
    if not request.person:
        return HttpResponse(status=401)
    if request.person.role != request.person.OWNER:
        return HttpResponse(status=404)
    m = get_object_or_404(Media.objects.exclude(state=Media.TRASHED), id=media_id, analyzed=True, error="")
    lut = get_object_or_404(Lut, id=look_id) if look_id else None
    if lut and looks.why_not(lut, m):
        return HttpResponse(status=404)
    try:
        data = looks.try_on(m, lut, size)
    except (OSError, UserError):
        # It may be there in a moment.
        return HttpResponse(status=404, headers={"Cache-Control": "no-store"})
    return HttpResponse(data, content_type="image/jpeg", headers={"Cache-Control": "private, max-age=31536000, immutable"})


FOREVER = {"Cache-Control": "private, max-age=31536000, immutable"}


@api("GET", "POST", owner=True)
def references(request):
    """Pictures that a feed was matched to before, and keeping a photo of a trip as another one."""
    if request.method == "POST":
        m = get_object_or_404(Media.objects.exclude(state=Media.TRASHED).select_related("trip"), id=int(request.data["media"]))
        return {**reference.as_json(reference.from_photo(m)), "made": match.VERSION}
    return {"references": [{**r, "made": match.VERSION} for r in reference.offered() if not r["gone"]]}


def send_reference(request):
    """Keep a picture that comes from the Mac or a phone, as it is."""
    if request.method != "PUT":
        return HttpResponse(status=405)
    if not request.person:
        return HttpResponse(status=401)
    if request.person.role != request.person.OWNER:
        return HttpResponse(status=404)
    try:
        if int(request.headers.get("Content-Length") or 0) > reference.MOST_BYTES:
            raise UserError("That picture is too large")
        return JsonResponse({**reference.as_json(reference.from_file(request.read())), "made": match.VERSION})
    except UserError as e:
        return JsonResponse({"error": str(e)}, status=400)
    except OSError:
        return JsonResponse({"error": "That picture couldn't be saved. The Mac's disk may be full."}, status=400)


def one_reference(request, ref):
    """A picture that something is matched to, to see."""
    if request.method != "GET":
        return HttpResponse(status=405)
    if not request.person:
        return HttpResponse(status=401)
    if request.person.role != request.person.OWNER:
        return HttpResponse(status=404)
    try:
        data = reference.path(ref).read_bytes()
    except (OSError, UserError):
        return HttpResponse(status=404, headers={"Cache-Control": "no-store"})
    return HttpResponse(data, content_type="image/jpeg", headers=FOREVER)


def matched(request, media_id, ref):
    """A photo or a video the way its copy will look in a place that's matched to this picture. How strongly is in the address, so other strengths can be tried.

    With `play` it's a small copy of the video, which takes a while to make the first time."""
    if not request.person:
        return HttpResponse(status=401)
    if request.person.role != request.person.OWNER:
        return HttpResponse(status=404)
    m = get_object_or_404(Media.objects.exclude(state=Media.TRASHED).select_related("trip__lut", "lut", "clip"), id=media_id, analyzed=True, error="")
    # The server knows when a page went on to something else, if it's told to look (`--channel-request-lookahead`). A page that moves a control asks for all of its pictures each time.
    gone = request.environ.get("waitress.client_disconnected", lambda: False)
    try:
        how = {"ref": ref, **{k: min(100, max(0, int(request.GET[k]))) for k in reference.CONTROLS}}
        if "play" in request.GET:
            clip = making.matched_view(m, how, gone) if m.kind == Media.VIDEO and how["strength"] else None
            return views.ranged(request, clip) if clip else HttpResponse(status=404, headers={"Cache-Control": "no-store"})
        data = reference.preview(m, how, next((size for word, size in (("small", "thumb"), ("mid", "mid"), ("large", "view")) if word in request.GET), "phone"), gone)
    except reference.NobodyWaits:
        return HttpResponse(status=404, headers={"Cache-Control": "no-store"})
    except (KeyError, ValueError):
        return HttpResponse(status=400)
    except (OSError, UserError):
        # Its preset may be there in a moment.
        return HttpResponse(status=404, headers={"Cache-Control": "no-store"})
    return HttpResponse(data, content_type="image/jpeg", headers=FOREVER)
