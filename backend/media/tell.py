"""What the owner has to hear although nobody was looking, like what was found after the app closed in the middle of something. It's kept in an `Action` until
they've seen it on the trip's page or on Finish."""
KIND = "notice"


def say(trip, problems):
    """Keep messages, each {"file", "problem"}. One that's still waiting to be seen isn't said twice."""
    waiting = [(p["file"], p["problem"]) for p in unseen(trip)]
    new = [{"file": f, "problem": p} for f, p in dict.fromkeys((p["file"], p["problem"]) for p in problems) if (f, p) not in waiting]
    if new:
        trip.actions.create(kind=KIND, details={"problems": new, "seen": False})


def unseen(trip):
    return [{"id": a.id, **p} for a in trip.actions.filter(kind=KIND, details__seen=False).order_by("id") for p in a.details["problems"]]


def seen(trip, ids):
    for a in trip.actions.filter(kind=KIND, id__in=ids):
        a.details["seen"] = True
        a.save(update_fields=["details"])
