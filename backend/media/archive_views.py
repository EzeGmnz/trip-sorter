"""What the app asks about archives on external drives. Only the owner makes and sees them."""
from django.shortcuts import get_object_or_404

from . import archive, away, drives, sources, system
from .auth import UserError, api
from .models import Trip
from .views import queue


@api("GET", "POST", owner=True)
def archives(request, trip_id):
    """The drives and archives of a trip, picking a folder, archiving, checking an archive and showing it in the Finder. Then moving what's on a drive
    from this Mac to the Trash, after a check and three confirmations, and bringing it back from there or from the card it came from."""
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
    if action == "confirm":
        step, token, job = away.confirm(t, str(data.get("token", "")), str(data.get("answer", "")))
        return {"step": step, **(queue(t, "remove", archive=job.params["archive"], check=job.id) if step >= away.STEPS else {"token": token})}
    if action == "instead":
        # What only a drive has, from the card or folder that offered it.
        s = t.sources.filter(id=(away.offered(t) or {}).get("source")).first()
        if not s:
            raise UserError("Nothing offered these photos. Import the card or folder they came from first")
        sources.get(s.kind).check(s.location)
        return queue(t, "import", source=s.id, away=True)
    if action not in ("check", "show", "remove", "back", "without"):
        raise UserError("Unknown action")
    a = get_object_or_404(t.archives, id=int(data.get("archive", 0)))
    if action == "check":
        archive.connected(a)
        return queue(t, "archive-check", archive=a.id)
    if action == "remove":
        # Only reads. What it finds has to be confirmed.
        away.ready(t, a.id)
        return queue(t, "remove-check", archive=a.id, linked=data.get("linked") is True)
    if action == "without":
        # Only what the app knows of it. The drive and the Trash keep whatever they have.
        away.lost(a, any(d["id"] == a.drive for d in drives.found())).delete()
        away.let_go(t)
        return {"ok": True}
    if action == "back":
        return queue(t, "bring-back", archive=a.id)
    archive.show(a)
    return {"ok": True}
