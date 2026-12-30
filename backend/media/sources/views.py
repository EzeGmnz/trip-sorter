"""Connecting to clouds, receiving from phones, and looking at what AirDrop brought."""
import time

from django.conf import settings
from django.db import transaction
from django.http import HttpResponse, HttpResponseRedirect, JsonResponse
from django.shortcuts import get_object_or_404

from .. import importer, system
from ..assistant.look import plain
from ..auth import UserError, api
from ..models import Job, Person, Source, Trip
from . import downloads, get, offered
from .phone import PIECE, Paused


def cloud(kind):
    found = get(kind)
    if not found.account:
        raise UserError(f"{found.name} doesn't need connecting")
    return found


@api("GET", owner=True)
def sources(request):
    """Everything photos can come from, what each can do, and whether it's connected."""
    return {"sources": [k.about() for k in offered()]}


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
        system.open_page(page)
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


@api("GET", "POST", owner=True)
def picker(request, trip_id):
    """A page of Google Photos where the owner chooses photos for this trip, and whether they're done there, which is asked every few seconds."""
    trip, kind = get_object_or_404(Trip, id=trip_id), get(Source.GOOGLE)
    return kind.begin(trip) if request.method == "POST" else kind.look(trip)


@api("GET", "POST", owner=True)
def airdrop(request, trip_id):
    """What AirDrop brought that isn't in a trip yet, and the folder to look in."""
    trip, kind = get_object_or_404(Trip, id=trip_id), get(Source.AIRDROP)
    if request.method == "POST":
        kind.use(str(request.data.get("folder", "")))
    return {"folder": kind.folder, "deliveries": kind.new(trip)}


@api("GET", owner=True)
def downloaded(request, trip_id):
    """What the owner downloaded from Google Photos' website and this trip doesn't have yet."""
    return downloads.look(get_object_or_404(Trip, id=trip_id))


@api("POST", owner=True)
def invite(request, trip_id):
    """A link for a phone to send photos to this trip. It goes after the #, which browsers never send to a server."""
    return {"address": f"{system.address()}/send?trip={trip_id}#{get(Source.PHONE).invite(get_object_or_404(Trip, id=trip_id))}"}


@api("POST", owner=True)
def stop_import(request, job_id):
    """Also stops making the map, page or video of a journey, which leaves nothing behind, and what's done with an archive or in Google Drive."""
    return {"state": stop_job(kind__in=("import", Job.LAND, Job.JOURNEY, *Job.STOPPABLE), id=job_id)}


def stop_job(**which):
    """Stop a task, or take it out of the line. Asking again changes nothing. Says how it is then."""
    with transaction.atomic():
        job = get_object_or_404(Job, **which)
        waiting = job.state == Job.QUEUED
        if waiting or job.state == Job.RUNNING:
            job.state, job.params = Job.STOPPING, {**job.params, "stopped": time.time()}
            job.save(update_fields=["state", "params"])
        if waiting and job.kind != "import":
            job.state = Job.STOPPED
            job.save(update_fields=["state"])
        elif waiting:
            # The worker hasn't seen it, so nobody else would end it.
            importer.stopped(job)
            job.refresh_from_db()
    return job.state


def sender(request, trip):
    """What to call the phone and when its code was made, if it may send to this trip: the owner's, or one that scanned the owner's code."""
    owner = request.person and request.person.role == Person.OWNER
    made = get(Source.PHONE).invited(trip, request.headers.get("X-Invite", ""))
    if not owner and not made:
        raise UserError("This link has expired. Scan the code on the Mac again.")
    agent = request.headers.get("User-Agent", "")
    model = next((name for sign, name in (("iPhone", "iPhone"), ("iPad", "iPad"), ("Android", "Android phone"), ("Mobile", "phone")) if sign in agent), "computer")
    return f"{request.person.name}'s {model}" if request.person else {"phone": "Phone", "computer": "Computer"}.get(model, model), made


@api("POST", public=True)
def send(request, trip_id):
    """A phone says what it wants to send, and hears what's still missing. Without files it only asks where it is."""
    trip = get_object_or_404(Trip, id=trip_id)
    (label, made), phone = sender(request, trip), get(Source.PHONE)
    phone.welcome(trip, label, made)
    answer = phone.offer(trip, label, list(request.data.get("files", []))[:200])
    for f in answer["files"].values():
        if f.get("problem"):
            # It can name a folder on the Mac, and this phone may be anyone's.
            f["problem"] = plain(f["problem"])
    return {"trip": trip.name, "piece": PIECE, **answer}


def piece(request, trip_id, key):
    """One piece of a file, as it is."""
    if request.method != "PUT":
        return JsonResponse({"error": "Method not allowed"}, status=405)
    trip = get_object_or_404(Trip, id=trip_id)
    try:
        label, _ = sender(request, trip)
        if int(request.headers.get("Content-Length") or 0) > PIECE:
            raise UserError("That piece is too big")
        have = get(Source.PHONE).receive(trip, label, key, int(request.GET["at"]), request.headers.get("X-Sum", ""), request.read())
    except UserError as e:
        return JsonResponse({"error": str(e)}, status=409 if isinstance(e, Paused) else 400)
    except (KeyError, ValueError):
        return JsonResponse({"error": "That request didn't make sense"}, status=400)
    return JsonResponse({"have": have})
