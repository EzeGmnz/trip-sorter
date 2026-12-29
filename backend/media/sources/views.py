"""Connecting to clouds and looking for a folder in them."""
import subprocess

from django.conf import settings
from django.http import HttpResponse, HttpResponseRedirect

from ..auth import UserError, api
from . import KINDS, get


def cloud(kind):
    found = get(kind)
    if not found.account:
        raise UserError(f"{found.name} doesn't need connecting")
    return found


@api("GET", owner=True)
def sources(request):
    """Everything photos can come from, what each can do, and whether it's connected."""
    return {"sources": [k.about() for k in KINDS.values()]}


@api("POST", owner=True)
def account(request, kind):
    kind, action = cloud(kind), request.data.get("action")
    if action == "setup":
        kind.setup(request.data.get("key", ""))
    elif action == "connect":
        page = kind.start(int(request.data["trip"]))
        # The service only sends people back to one address. A phone on the same Wi-Fi isn't there, so the page opens on this Mac instead.
        if request.data.get("from") == (settings.ADDRESS or "http://localhost:3000"):
            return {"page": page}
        subprocess.run(["open", page], check=True)
        return {"opened": True}
    elif action == "disconnect":
        kind.disconnect()
    else:
        raise UserError("Unknown action")
    return kind.about()


@api("GET", owner=True)
def folder(request, kind):
    kind = cloud(kind)
    return kind.browse(request.GET.get("at", ""))


def callback(request, kind):
    """The service sends the browser here after signing in. It comes from another site, so there's no cookie: the one-time state is what counts."""
    try:
        kind = cloud(kind)
    except UserError:
        return HttpResponse(status=404)
    trip, problem = kind.finish(request.GET)
    if trip is None:
        return HttpResponse("<!doctype html><meta charset=utf-8><title>Trip Sorter</title><p>This sign-in has expired. Start again from Trip Sorter.</p>", status=400)
    home = settings.ADDRESS or "http://localhost:3000"
    return HttpResponseRedirect(f"{home}/trips/{trip}/add?connected={kind.id}{f'&problem={problem}' if problem else ''}")
