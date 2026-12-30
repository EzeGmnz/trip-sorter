"""What the app asks about tidying the folder in Google Drive that a trip came from. Only the owner may, and nothing changes there without a yes to an exact list."""
from django.conf import settings
from django.http import HttpResponse, HttpResponseRedirect
from django.shortcuts import get_object_or_404

from . import system, tidy
from .auth import UserError, api
from .models import Trip
from .sources.drive_changes import DriveChanges, signed_in
from .views import queue


@api("GET", "POST", owner=True)
def drive(request, trip_id):
    """How the folder is, and the names on a list. Then signing in, looking at what may go, moving that to Drive's trash, putting it back, and adding the finished photos."""
    t = get_object_or_404(Trip, id=trip_id)
    if request.method == "GET":
        return tidy.listed(t, int(request.GET["list"])) if request.GET.get("list", "").isdigit() else tidy.overview(t)
    data, action = request.data, request.data.get("action")
    if action == "connect":
        page = DriveChanges().start(t.id)
        # Google only sends people back to this Mac. A phone isn't there, so the page opens here instead.
        if data.get("from") == (settings.ADDRESS or "http://localhost:3000"):
            return {"page": page}
        system.open_page(page)
        return {"opened": True}
    if action == "disconnect":
        DriveChanges().disconnect()
        return tidy.overview(t)
    if action == "trash":
        job = tidy.confirm(t, str(data.get("token", "")))
        signed_in(tidy.source_of(t, job.params["source"]))
        return queue(t, "drive-trash", check=job.id)
    if action == "settle":
        return queue(t, "drive-settle")
    if action not in ("check", "back", "add"):
        raise UserError("Unknown action")
    source = tidy.source_of(t, int(data.get("folder", 0)))
    signed_in(source)
    if action != "back" and not t.finished_at:
        raise UserError("Finish the trip first")
    return queue(t, f"drive-{action}", source=source.id, **({"gone": data.get("gone") is True} if action == "check" else {}))


def callback(request):
    """Google sends the Mac's browser here after signing in. It comes from another site, so there's no cookie: the one-time state is what counts."""
    trip, problem = DriveChanges().finish(request.GET)
    if trip is None:
        return HttpResponse("<!doctype html><meta charset=utf-8><title>Trip Sorter</title><p>This sign-in has expired. Start again from Trip Sorter.</p>", status=400)
    return HttpResponseRedirect(f"{settings.ADDRESS or 'http://localhost:3000'}/trips/{trip}/finish?drive={problem or 'connected'}")
