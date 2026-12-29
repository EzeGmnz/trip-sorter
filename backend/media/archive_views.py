"""What the app asks about archives on external drives. Only the owner makes and sees them."""
from django.shortcuts import get_object_or_404

from . import archive, drives, system
from .auth import UserError, api
from .models import Trip
from .views import queue


@api("GET", "POST", owner=True)
def archives(request, trip_id):
    """The drives and archives of a trip, picking a folder, archiving, checking an archive and showing it in the Finder."""
    t = get_object_or_404(Trip, id=trip_id)
    if request.method == "GET":
        return archive.overview(t)
    data, action = request.data, request.data.get("action")
    if action == "folder":
        path = system.choose("archive")
        if not path:
            return {"drive": None}
        d, folder = drives.chosen(path)
        drives.usable(t, d["id"])
        return {"drive": d["id"], "folder": folder}
    if action == "start":
        if not t.finished_at:
            raise UserError("Finish the trip first")
        d = drives.usable(t, str(data.get("drive", "")))
        return queue(t, "archive", drive=d["id"], folder=drives.inside(str(data.get("folder", ""))), originals=data.get("originals") is not False)
    if action not in ("check", "show"):
        raise UserError("Unknown action")
    a = get_object_or_404(t.archives, id=int(data.get("archive", 0)))
    if action == "check":
        archive.connected(a)
        return queue(t, "archive-check", archive=a.id)
    archive.show(a)
    return {"ok": True}
