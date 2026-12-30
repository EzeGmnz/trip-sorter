"""Taking a trip along on a phone, to sort it without Wi-Fi: how much that is, and the certificate it takes. The page does the rest (`frontend/lib/take.ts`).

Safari only keeps a page for later that came over HTTPS. So the Mac makes a certificate for its own name, once the owner asks, and `frontend/https.mjs` serves the
app with it. What a phone has to trust for that can only vouch for this Mac's name, and nobody has the key to make another with it (`system.certify`).
"""
import base64
import json
import os
import plistlib
import uuid
from datetime import date, timedelta
from pathlib import Path

from django.conf import settings
from django.shortcuts import get_object_or_404

from . import analysis, system
from .auth import UserError, api
from .models import Media, Person, Trip

# Apple refuses anything over 825 days.
DAYS = 820
# Making it again means trusting it again on every phone, so only near the end.
RENEW = 30
PORT = 3443
# What a phone's picture is of the large one it's made from, while nobody has asked for it yet.
SMALLER = .25


def folder():
    return settings.DATA_DIR / "https"


def about():
    """The certificate there is, as {"name", "until"}, or nothing. One for a name this Mac doesn't have anymore is of no use."""
    try:
        known = json.loads((folder() / "about.json").read_text())
        until = date.fromisoformat(known["until"])
    except (OSError, ValueError, KeyError, TypeError):
        return None
    ready = (folder() / "server.pem").exists() and until > date.today() and known["name"] == system.local_name()
    return {"name": known["name"], "until": until} if ready else None


def put(name, text):
    """Only for this user, and whole or not at all, because the page is served with it from the moment it's there."""
    part = folder() / f".{uuid.uuid4().hex}"
    with os.fdopen(os.open(part, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as f:
        f.write(text)
    os.replace(part, folder() / name)


def profile():
    return folder() / "Trip Sorter.mobileconfig"


def make():
    name = system.local_name()
    if not name:
        raise UserError("This only works on a Mac that has a name on its network. See System Settings, General, Sharing.")
    folder().mkdir(mode=0o700, parents=True, exist_ok=True)
    root, page = system.certify(name, DAYS)
    until = date.today() + timedelta(days=DAYS - 1)
    # The same Mac always gets the same names here, so a newer one takes the place of the older on a phone.
    ids = [str(uuid.uuid5(uuid.NAMESPACE_DNS, f"{part}.trip-sorter.{name}")).upper() for part in ("profile", "root")]
    says = f"Lets this phone keep trips from {name} for when there's no Wi-Fi. It can only vouch for that Mac and ends on {until:%-d %B %Y}. Remove it here whenever you like."
    put(profile().name, plistlib.dumps({
        "PayloadType": "Configuration", "PayloadVersion": 1, "PayloadIdentifier": f"trip-sorter.{name}", "PayloadUUID": ids[0], "PayloadDisplayName": "Trip Sorter", "PayloadDescription": says,
        "PayloadContent": [{"PayloadType": "com.apple.security.root", "PayloadVersion": 1, "PayloadIdentifier": f"trip-sorter.{name}.root", "PayloadUUID": ids[1],
                            "PayloadDisplayName": f"Trip Sorter {name}", "PayloadContent": plain(root)}]}))
    put("about.json", json.dumps({"name": name, "until": until.isoformat()}).encode())
    put("server.pem", page.encode())


def plain(pem):
    return base64.b64decode("".join(line for line in pem.splitlines() if not line.startswith("-----")))


def status(person):
    known = about()
    owner = person.role == Person.OWNER
    return {"address": f"https://{known['name']}:{PORT}" if known else "", "until": known["until"].isoformat() if known else None,
            "possible": bool(system.local_name()), "old": owner and bool(known) and known["until"] - date.today() < timedelta(days=RENEW)}


@api("GET", "POST")
def https(request):
    """Whether phones can open the app over HTTPS. The owner turns that on and off, and gets the file for the phone shown on the Mac."""
    if request.method == "POST":
        if request.person.role != Person.OWNER:
            raise UserError("Only the trip owner can do this")
        if request.data.get("action") == "off":
            for f in ("server.pem", "about.json", profile().name):
                (folder() / f).unlink(missing_ok=True)
        elif request.data.get("action") == "on":
            now = status(request.person)
            if not now["address"] or now["old"] or not profile().exists():
                make()
            system.reveal(profile())
        else:
            raise UserError("Unknown action")
    return status(request.person)


@api("GET")
def size(request, trip_id):
    """How much it is to take a trip along, in bytes: the photos, and the videos on top of that."""
    t = get_object_or_404(Trip, id=trip_id)
    out = {"photos": 0, "videos": 0}
    for i, version, kind in t.media.filter(analyzed=True, still=None, error="").exclude(state=Media.TRASHED).values_list("id", "version", "kind"):
        home = analysis.folder(i)
        if kind == Media.PHOTO:
            out["photos"] += weight(home / f"phone-{version}.jpg") or round(weight(home / "view.jpg") * SMALLER)
        else:
            # One picture stands for a video that stays on the Mac.
            out["photos"] += weight(home / "frame2.jpg")
            out["videos"] += weight(home / "play.mp4")
    return out


def weight(path: Path):
    try:
        return path.stat().st_size
    except OSError:
        return 0
