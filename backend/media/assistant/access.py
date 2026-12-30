"""Turning assistants on and off, and the log of what they changed."""
import os
import secrets
import shutil
from datetime import datetime, timedelta
from pathlib import Path

from django.conf import settings
from django.db import transaction

from .. import analysis, choices, files, undo as undoing
from ..auth import UserError, digest
from ..google import store
from ..models import Assistant, AssistantChange, Job, Media, Person, Vote

# Holds the token, readable only by whoever runs the app. The MCP server reads it each time it asks something.
FILE = "assistant.json"
NAME = "Assistant"
SERVER = settings.BASE_DIR.parent / "mcp-server"
# Several calls in a row to do one thing are one line in the log.
TOGETHER = timedelta(minutes=10)
SHOWN = 100


def current():
    return Assistant.objects.select_related("person").first()


def turn_on():
    """Give assistants a new token. They can only look and suggest until the owner says otherwise."""
    with transaction.atomic():
        found = current()
        if found and found.token_hash:
            return
        found = found or Assistant(person=Person.objects.create(name=free_name(), role=Person.ASSISTANT))
        token = secrets.token_urlsafe(32)
        store(FILE, {"token": token})
        found.token_hash, found.may_change = digest(token), False
        found.save()


def turn_off():
    """From the next request on, the token opens nothing. What they suggested stays until the owner removes it."""
    Assistant.objects.update(token_hash="", may_change=False)
    store(FILE, None)
    cancel_waiting()


def let_change(allowed):
    if not Assistant.objects.exclude(token_hash="").update(may_change=bool(allowed)):
        raise UserError("Turn assistants on first")
    if not allowed:
        cancel_waiting()


def cancel_waiting():
    """Tasks they asked for that haven't started yet."""
    ids = [c["job"] for c in AssistantChange.objects.filter(kind__in=[AssistantChange.IMPORT, AssistantChange.FINISH]).values_list("details", flat=True)]
    Job.objects.filter(id__in=ids, state=Job.QUEUED).update(state=Job.FAILED, error="An assistant asked for this, and the owner stopped assistants before it started")


def free_name():
    """Someone can already be called that."""
    names = (NAME, *(f"{NAME} {n}" for n in range(2, 100)))
    return next(n for n in names if not Person.objects.filter(name=n).exists())


def setup():
    """What starts the MCP server, for the owner to give to an assistant. Nothing where it isn't there, like in a container."""
    if not SERVER.is_dir():
        return None
    usual = settings.BASE_DIR.parent / "data"
    return {"command": shutil.which("uv") or os.environ.get("UV") or "uv", "args": ["--directory", str(SERVER), "run", "--frozen", "--no-dev", "server.py"],
            "env": {} if Path(settings.DATA_DIR).resolve() == usual.resolve() else {"SORTER_DATA": str(settings.DATA_DIR)}}


# The log

def note(trip, kind, **details):
    return AssistantChange.objects.create(trip=trip, kind=kind, details=details)


def latest(trip, kind):
    """The last thing they did, if this goes on from there."""
    last = AssistantChange.objects.order_by("-id").first()
    return last if last and last.trip_id == trip.id and last.kind == kind and not last.undone_at and last.created_at > datetime.now() - TOGETHER else None


def note_suggestions(trip, ids):
    last = latest(trip, AssistantChange.SUGGEST)
    if not last:
        return note(trip, AssistantChange.SUGGEST, photos=sorted(ids))
    last.details["photos"] = sorted({*last.details["photos"], *ids})
    last.save()


def note_turns(trip, turned):
    """`turned` is {photo: [rotation before, how it was known, rotation now]}."""
    last = latest(trip, AssistantChange.TURN)
    before = last.details["photos"] if last else {}
    # Someone else turned one in between, so what's undone has to stop there.
    if not last or any(str(i) in before and before[str(i)][2] != t[0] for i, t in turned.items()):
        return note(trip, AssistantChange.TURN, photos=turned)
    last.details["photos"] = {**before, **{str(i): [*before.get(str(i), t)[:2], t[2]] for i, t in turned.items()}}
    last.save()


def undoable(change):
    """Whether the app can take this back. It can't for parts and imports, so the log leads to where they can be corrected."""
    if change.undone_at:
        return False
    if change.kind == AssistantChange.SUGGEST:
        return Vote.objects.filter(person__role=Person.ASSISTANT, media__in=change.details["photos"]).exists()
    if change.kind == AssistantChange.FINISH:
        # Only while these are the folders that are there.
        last = change.trip.jobs.filter(kind="finish").order_by("-id").first()
        return bool(change.trip.finished_at and last and last.id == change.details["job"] and last.state == Job.DONE)
    return change.kind == AssistantChange.TURN


def shown(change):
    """One line of the log. Only the owner reads it."""
    d = change.details
    return {"id": change.id, "kind": change.kind, "trip": {"id": change.trip_id, "name": change.trip.name}, "at": change.created_at.isoformat(), "undone": bool(change.undone_at),
            "can_undo": undoable(change), "count": len(d["photos"]) if "photos" in d else d.get("count", 0), **{k: d[k] for k in ("action", "name", "into", "source") if k in d}}


def log():
    changes = AssistantChange.objects.select_related("trip").order_by("-id")
    return {"log": [shown(c) for c in changes[:SHOWN]], "older": max(0, changes.count() - SHOWN)}


def undo(change_id):
    """Take back one line of the log. Says how many photos it left alone, because someone changed them since."""
    change = AssistantChange.objects.select_related("trip").filter(id=change_id).first()
    if not change or not undoable(change):
        raise UserError("This can't be undone anymore")
    left = {AssistantChange.SUGGEST: undo_suggestions, AssistantChange.TURN: undo_turns, AssistantChange.FINISH: undo_finish}[change.kind](change)
    AssistantChange.objects.filter(id=change.id).update(undone_at=datetime.now())
    return {"left": left}


def undo_suggestions(change):
    ids = Media.objects.filter(id__in=change.details["photos"]).values_list("id", flat=True)
    choices.save(current().person, {i: choices.read_change({"choice": None}) for i in ids})
    return 0


def undo_turns(change):
    before, back = {int(i): t for i, t in change.details["photos"].items()}, {}
    with analysis.TURNING:
        for m in Media.objects.exclude(state=Media.TRASHED).filter(id__in=before):
            old, _, now = before[m.id]
            if m.orientation == now and m.orientation_source == "manual":
                back.setdefault(next(n for n in range(4) if analysis.turned(now, n) == old), []).append(m)
        for turns, photos in back.items():
            analysis.rotate(photos, turns)
        done = [m.id for photos in back.values() for m in photos]
        for i in done:
            # A guess is a guess again, so it still shows among the ones to check.
            Media.objects.filter(id=i).update(orientation_source=before[i][1])
        choices.touch(change.trip_id, done)
    return len(before) - len(done)


def undo_finish(change):
    with files.exclusive() as free:
        if not free:
            raise UserError("Wait for the current task to finish")
        undoing.undo_last(change.trip)
    return 0
