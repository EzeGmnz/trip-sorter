"""The owner's side of a trip's moving map: what goes in it, a preview, and the files. Only the owner gets to any of it.

The preview is the page itself, with addresses instead of pictures. It's the only thing in the app that has coordinates in it, the same
blurred ones that the finished page has.
"""
from django.http import FileResponse, HttpResponse
from django.shortcuts import get_object_or_404

from .. import parts, system, titles
from ..auth import UserError, api
from ..models import Job, Trip
from ..views import alone, queue, ranged
from . import land, make, paint, places, story


def answer(trip):
    """Everything the page of the app shows, also about what's left out."""
    wish, told = story.wishes(trip), story.tell(trip)
    placed = {p["id"]: p for p in told["places"]}
    shown = {p["media"].id for p in told["photos"] if p["large"]}
    everything, _ = story.shots_in(trip, {**wish, "parts": set(), "media": set()})
    rows = {}
    for s in everything:
        if s.m.part_id:
            rows.setdefault(s.m.part_id, []).append(s)
    spots = dict(trip.parts.values_list("id", "spot"))
    out = []
    for part, name in parts.named(trip).items():
        some = rows.get(part)
        if some:
            days = {s.m.taken_at.date() for s in some if s.m.taken_at}
            out.append({"id": part, "name": name, "when": titles.days_in_short(days), "out": part in wish["parts"], "placed": part in placed or part in wish["parts"], "by_hand": bool(spots.get(part)),
                        "how": wish["how"].get(part, ""), "first": bool(told["places"]) and told["places"][0]["id"] == part,
                        "photos": [{"id": s.id, "v": s.m.version, "color": s.m.color or None, "out": s.id in wish["media"], "large": s.id in shown} for s in some]})
    # In the order of the journey, which photos without a time of their own can change.
    order = {p: n for n, p in enumerate(placed)}
    out.sort(key=lambda p: order.get(p["id"], len(order)))
    job = trip.jobs.filter(kind__in=(Job.LAND, Job.JOURNEY)).order_by("-id").first()
    return {"land": wish["land"], "missing": len(make.missing(told)) if told["places"] else 0, "near": wish["near"], "places": out, "left": told["counts"], "seconds": told.get("seconds"),
            "video": system.MAC, "made": make.made(trip, told),
            "job": job and {"id": job.id, "kind": job.kind, "what": job.params.get("what"), "state": job.state, "done": job.done, "total": job.total, "message": job.message, "error": job.error}}


@api("GET", "POST", owner=True)
def journey(request, trip_id):
    trip = get_object_or_404(Trip, id=trip_id)
    if request.method == "POST":
        action = request.data.get("action")
        if action == "change":
            story.change(trip, request.data)
        elif action == "land":
            agree(trip)
            queue(trip, Job.LAND)
        elif action == "make":
            if request.data.get("what") not in make.KINDS:
                raise UserError("Unknown kind of file")
            queue(trip, Job.JOURNEY, what=request.data["what"])
        elif action == "remove":
            alone(lambda t: make.remove(t, request.data.get("what")), trip)
        elif action == "search":
            return {"towns": [{"name": t["name"], "country": places.country_name(t["country"]), "near": t["near"], "at": list(story.world(t["spot"]))} for t in found(trip, str(request.data.get("name", ""))[:80])]}
        elif action == "squares":
            return look(trip, request.data.get("squares", []))
        else:
            raise UserError("Unknown action")
        trip.refresh_from_db()
    return answer(trip)


def found(trip, name):
    """Places with a name, first of all in the countries this trip was in."""
    spots = [s for s in trip.parts.values_list("spot", flat=True) if s]
    # A few of the photos are enough to tell.
    seen = list(trip.media.exclude(latitude=None).values_list("latitude", "longitude"))
    spots += seen[::max(1, len(seen) // 12)]
    names = [n for n in parts.named(trip).values()]
    return places.search(name, countries=places.countries_of(trip.name, spots, names))


def agree(trip):
    """The owner read what's asked of the map's servers, and wants the map."""
    trip.journey = {**trip.journey, "land": True}
    trip.save(update_fields=["journey"])


def look(trip, wanted):
    """Get a few squares of the map right away, for finding a place by hand."""
    tiles = []
    for z, x, y in wanted[:24]:
        if not (0 <= z <= land.CLOSEST and 0 <= x < 1 << z and 0 <= y < 1 << z):
            raise UserError("That isn't on the map")
        tiles.append((z, x, y))
    tiles = [t for t in tiles if not paint.path(*t).exists()]
    if tiles:
        agree(trip)
        land.collect(tiles, lambda *_: None, few=True)
        paint.squares(tiles, lambda *_: None)
    # Browsers keep a square forever, so its address has to change with how it's drawn.
    return {"drawn": paint.METHOD}


@api("GET", owner=True)
def preview(request, trip_id):
    """The page as it would be made now. The app shows it in a frame of its own."""
    trip = get_object_or_404(Trip, id=trip_id)
    told = story.tell(trip)
    if not told["places"]:
        raise UserError("There's no place to show yet")
    base = f"/api/trips/{trip.id}/journey"
    squares = {f"{z}/{x}/{y}": f"{base}/square/{z}/{x}/{y}?v={paint.METHOD}" for z, x, y in story.tiles_for(told) if paint.path(z, x, y).exists()}
    photos = [f"/files/{p['media'].id}/{'phone' if p['large'] else 'thumb'}?v={p['media'].version}" for p in told["photos"]]
    film = next(({"url": f"{base}/file/{m['what']}?v={m['key']}", "about": "Upright, for Stories"} for m in make.made(trip, told) if m["what"] == make.TALL), None)
    return {"page": make.compose(told, squares, photos, film, make.OPEN), "same": make.recipe(told, "preview")}


@api("GET", owner=True)
def square(request, trip_id, z, x, y):
    p = paint.path(z, x, y)
    if not p.exists():
        return HttpResponse(status=404)
    return HttpResponse(p.read_bytes(), content_type="image/webp", headers={"Cache-Control": "private, max-age=31536000, immutable"})


@api("GET", owner=True)
def file(request, trip_id, what):
    """A finished file, to watch or to keep."""
    path = make.file_of(get_object_or_404(Trip, id=trip_id), what)
    if not path:
        return HttpResponse(status=404)
    if "keep" in request.GET or path.suffix != ".mp4":
        return FileResponse(open(path, "rb"), as_attachment=True, filename=path.name, content_type="video/mp4" if path.suffix == ".mp4" else "text/html; charset=utf-8")
    return ranged(request, path)

