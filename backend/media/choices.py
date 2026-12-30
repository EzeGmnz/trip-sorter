"""What was decided for each photo, in both ways of reviewing a trip. Nothing else works that out for itself.

Good to know:
- `Vote` is each person's own record and `Decision` is what a split deck decided. `Decision.tag` names one exact decision, so a late vote, a repeated
  request or an undo can't hit a newer one. The rules are in `resolve`, and `decidedAfter` in `frontend/lib/media.ts` follows them to show the result
  before the Mac answers.
- `Trip.revision` goes up with every change someone could see, and `Media.changed` holds the revision of its last one. Phones ask `changes?since=` every 2
  seconds. Call `touch` after changing anything the photo list shows.
- A choice that waited on a phone without the Mac says what it was made over (`saw`), and `overtaken` leaves anything newer as it is. Never compare clocks
  for that: a phone's can be wrong.
- A `Rescue` says that someone other than the owner kept a photo in a split deck. It outlives the decision and the way of reviewing, and only a new No of
  one of those two ends it. What goes to the Trash counts on `confirmed_rejects`.
- `left` counts what's left for one person in the list of trips, the same way as `decision` and `countChoices` do in the browser.
"""
import re
import secrets
from datetime import datetime
from types import SimpleNamespace

from django.db import transaction
from django.db.models import Count, F, Q

from .auth import UserError
from .models import Decision, Media, Person, Rescue, Trip, Vote

KEPT = (Vote.SHARE, Vote.ALBUM)
FIRM = (*KEPT, Vote.REJECT)
UNSAID = "unsaid"
PERSON, CHOICE, TAG = range(3)
# How many changes of mind about one photo can be undone.
REMEMBERED = 20


def decided(trip):
    """The choice that makes the folders, for each photo that has one."""
    if trip.mode == Trip.SPLIT:
        return dict(Decision.objects.filter(media__trip=trip).exclude(choice="").values_list("media_id", "choice"))
    return dict(Vote.objects.filter(media__trip=trip, person__role=Person.OWNER).values_list("media_id", "choice"))


def confirmed_rejects(trip):
    """Photos that were decided against and that the owner said no to as well. Only these may ever go to the Trash."""
    # One that somebody rescued from a split deck stays safe until the owner looks at it again, whatever was decided since.
    no = Vote.objects.filter(media__trip=trip, person__role=Person.OWNER, choice=Vote.REJECT, media__rescue=None)
    return (no.filter(media__decision__choice=Vote.REJECT) if trip.mode == Trip.SPLIT else no).values("media")


def kept_by_others(trip):
    """What someone else's choice to keep it still decides, or would in a split deck."""
    return Decision.objects.filter(media__trip=trip, choice__in=KEPT).exclude(person__role=Person.OWNER)


def reviewers():
    """Everyone whose choice can count. An assistant's is only advice, so it never decides anything or stands in for a person."""
    return Person.objects.exclude(role=Person.ASSISTANT)


def touch(trip_id, ids=None):
    """Tell every phone that these photos changed, or the whole trip. Call it after the change, or together with it."""
    with transaction.atomic():
        Trip.objects.filter(id=trip_id).update(revision=F("revision") + 1)
        now = Trip.objects.values_list("revision", flat=True).get(id=trip_id)
        if ids is None:
            Trip.objects.filter(id=trip_id).update(reset=now)
        else:
            Media.objects.filter(trip=trip_id, id__in=ids).update(changed=now)


def new_tag():
    return secrets.token_urlsafe(9)


def read_change(data):
    """One choice as it was sent: the choice, a name for it, the decisions it may replace, and whether it's an undo.

    For an undo, `tag` is the decision to go back to and `seen` names what it takes back. `from` is there if that may never have got here: because it was
    still waiting to be sent, or because it cleared a vote, which leaves nothing with a name. It's the vote there was, or None, before any of it.

    `saw` comes with a choice that waited on a phone away from the Mac: the vote of their own it was made over, and whether the phone knew somebody had
    rescued the photo. Nothing here goes by the phone's clock, which may be wrong.
    """
    choice, tag, seen, start, saw = data["choice"], data.get("tag"), data.get("seen") or [], data.get("from", UNSAID), data.get("saw")
    if choice is not None and choice not in Vote.CHOICES or start not in (UNSAID, None, *Vote.CHOICES):
        raise UserError("Unknown choice")
    if not isinstance(seen, list) or not all(isinstance(t, str) and re.fullmatch(r"[\w-]{1,40}", t) for t in [*seen, *([tag] if tag else [])]):
        raise UserError("Unknown decision")
    if saw is not None:
        if saw["choice"] not in (None, *Vote.CHOICES) or not isinstance(saw.get("tag", ""), str):
            raise UserError("Unknown choice")
        saw = SimpleNamespace(vote=(saw["choice"], saw.get("tag", "") if saw["choice"] else ""), rescued=saw.get("rescued") is True)
    undo = bool(data.get("undo"))
    return SimpleNamespace(choice=choice, tag=tag or (None if undo else new_tag()), seen=set(seen), undo=undo, start=start, saw=saw)


def steps_of(decision):
    return [*decision.earlier, [decision.person_id, decision.choice, decision.tag, decision.decided_at.isoformat()]] if decision else []


def taken_back(steps, change, me):
    """The decisions after an undo. It only counts while the newest is one it takes back, or the one it goes back to. Any other was made since, by whoever."""
    if steps and steps[-1][TAG] not in {*change.seen, change.tag}:
        return None
    there = change.tag in [s[TAG] for s in steps]
    while steps and steps[-1][TAG] != change.tag and (there or steps[-1][TAG] in change.seen) and (change.tag or steps[-1][CHOICE]):
        if steps[-1][PERSON] != me:
            if there or not change.tag:
                return None
            break
        steps = steps[:-1]
    if not change.tag or there:
        return steps
    # The choice it goes back to isn't known: it never got here, because the next one replaced it while it waited to be sent, or it's too long ago.
    return [*steps, step(me, change)] if change.choice in FIRM else None


def resolve(steps, change, me):
    """The decisions a photo has after one person's change, newest last. None means the one it has stands."""
    now = steps[-1] if steps else None
    if change.undo:
        return taken_back(steps, change, me)
    if any(s[TAG] == change.tag for s in steps):
        # Sent twice, because the answer got lost.
        return steps
    open_ = not now or not now[CHOICE]
    if not open_ and now[TAG] not in change.seen:
        return None
    if change.choice in FIRM:
        return steps if now and now[CHOICE] == change.choice else [*steps, step(me, change)]
    # Not being sure isn't a decision, and clearing someone else's only takes back agreeing with it.
    if open_ or (change.choice is None and now[PERSON] != me):
        return steps
    return [*steps, step(me, change)]


def step(me, change):
    return [me, change.choice if change.choice in FIRM else "", change.tag, datetime.now().isoformat()]


def may_change(vote, change, steps):
    """Whether someone's own vote, as (choice, tag), can become this. Not by an undo of an older one, or by an older one that's sent again."""
    if not change.undo:
        return not any(s[TAG] == change.tag for s in steps[:-1]) or bool(vote) and vote[1] == change.tag
    if vote and (not vote[1] or vote[1] in change.seen):
        return True
    return change.start == (vote[0] if vote else None)


def overtaken(vote, change):
    """Whether someone chose again on another device, which this choice from a phone that was away didn't know of. Then the one that's here stays."""
    now = vote or (None, "")
    return bool(change.saw) and now != change.saw.vote and not (now[1] and now[1] in {change.tag, *change.seen})


def save(person, wanted):
    """Save one person's choices, given as {photo: change}. Returns the ids of photos where an earlier decision stood, or a newer vote of their own.

    Every write in SQLite waits for the one before it, so of two people deciding at once the second sees the first.
    """
    kept, touched = [], {}
    with transaction.atomic():
        found = list(Media.objects.exclude(state=Media.TRASHED).filter(id__in=wanted).values_list("id", "trip_id", "trip__mode"))
        shared = [i for i, _, mode in found if mode == Trip.SPLIT]
        if person.role == Person.ASSISTANT and any(wanted[i].choice for i in shared):
            raise UserError("This trip is a split deck, where the first choice stands. Assistants can't choose in it.")
        before = {d.media_id: steps_of(d) for d in Decision.objects.filter(media__in=shared)}
        mine = {i: (choice, tag) for i, choice, tag in Vote.objects.filter(person=person, media__in=wanted).values_list("media_id", "choice", "tag")}
        votes, decisions, open_ = {}, [], []
        owner = Person.objects.filter(role=Person.OWNER).values_list("id", flat=True).first()
        for i, trip_id, mode in found:
            change = wanted[i]
            touched.setdefault(trip_id, []).append(i)
            if overtaken(mine.get(i), change):
                # Somebody who changed their mind back, or chose the same on both, has nothing to hear.
                if change.choice not in (mine.get(i, (None, ""))[0], change.saw.vote[0]):
                    kept.append(i)
                continue
            if mode == Trip.SPLIT:
                old = before.get(i, [])
                steps = resolve(old, change, person.id)
                if steps is None:
                    # It came too late to count, but their vote is still their own, to make or to take back.
                    kept.append(i)
                elif steps and steps != old:
                    decisions.append(row(i, steps))
                elif not steps and old:
                    open_.append(i)
            if may_change(mine.get(i), change, before.get(i, [])):
                votes[i] = change.choice
        Decision.objects.filter(media__in=open_).delete()
        Decision.objects.bulk_create(decisions, update_conflicts=True, unique_fields=["media"], update_fields=["person", "choice", "tag", "decided_at", "earlier"])
        write_votes(person, votes, {i: "" if wanted[i].undo else wanted[i].tag for i in votes})
        rescues = [Rescue(media_id=d.media_id, person_id=d.person_id) for d in decisions if d.choice in KEPT and d.person_id != owner]
        Rescue.objects.bulk_create(rescues, update_conflicts=True, unique_fields=["media"], update_fields=["person"])
        # Once the owner looks again and says no, or whoever rescued it does, that no longer protects it. A No that came too late in a split deck was
        # said without knowing, and an undo says nothing new.
        # The same goes for one from a phone that was away and hadn't heard of the rescue.
        again = [i for i, c in votes.items() if c == Vote.REJECT and i not in kept and not wanted[i].undo and (not wanted[i].saw or wanted[i].saw.rescued)]
        for ended in (Rescue.objects.filter(media__in=again), Decision.objects.filter(media__in=[i for i in again if i not in shared])):
            (ended if person.role == Person.OWNER else ended.filter(person=person)).delete()
        for trip_id, ids in touched.items():
            touch(trip_id, ids)
    return kept


def row(media_id, steps):
    who, choice, tag, at = steps[-1]
    return Decision(media_id=media_id, person_id=who, choice=choice, tag=tag, decided_at=datetime.fromisoformat(at), earlier=steps[-1 - REMEMBERED:-1])


def write_votes(person, votes, tags):
    Vote.objects.filter(person=person, media__in=[i for i, c in votes.items() if c is None]).delete()
    Vote.objects.bulk_create([Vote(person=person, media_id=i, choice=c, tag=tags[i], updated_at=datetime.now()) for i, c in votes.items() if c],
                             update_conflicts=True, unique_fields=["person", "media"], update_fields=["choice", "tag", "updated_at"])


def shown(person, media):
    """What this person may know about who chose what: {photo: {"votes", "mine", and in a split deck "decided" and "stuck"}}.

    `mine` names their own vote, so a phone that goes away can say later which one it knew.

    Votes stay hidden from everyone but the owner until they've made their own choice. A split deck's decisions are shared.
    """
    ids = {i: mode for i, mode in media.values_list("id", "trip__mode")}
    votes, out, mine = {}, {}, {}
    # Not by a list of ids, which gets slow for a whole trip.
    for media_id, person_id, choice, tag in Vote.objects.filter(media__in=media.order_by().values("id")).values_list("media_id", "person_id", "choice", "tag"):
        votes.setdefault(media_id, {})[person_id] = choice
        if person_id == person.id:
            mine[media_id] = tag
    made = {}
    if Trip.SPLIT in ids.values():
        made = {i: {"choice": c, "by": p, "tag": t} for i, c, p, t in
                Decision.objects.filter(media__in=media.order_by().values("id")).exclude(choice="").values_list("media_id", "choice", "person_id", "tag")}
    people = set(reviewers().values_list("id", flat=True))
    enough = min(2, len(people))
    for i, mode in ids.items():
        v = votes.get(i, {})
        out[i] = {"votes": v if person.role == Person.OWNER or person.id in v else {}, "mine": mine.get(i, "")}
        if mode == Trip.SPLIT:
            # Two people weren't sure, so it waits for the owner instead of going round again.
            out[i].update(decided=made.get(i), stuck=i not in made and sum(c == Vote.MAYBE for p, c in v.items() if p in people) >= enough)
    return out


def left_in(person, trips):
    """How many photos this person still has to look at, as {trip: count}. It asks once for all of them, because the list of trips would go through the whole library for each."""
    todo = Media.objects.filter(trip__in=[t.id for t in trips if t.mode == Trip.EVERYONE], analyzed=True, still=None, error="").exclude(state=Media.TRASHED)
    found = dict(todo.exclude(votes__person=person).values_list("trip").annotate(count=Count("id")).order_by())
    return {t.id: found.get(t.id, 0) if t.mode == Trip.EVERYONE else left(person, t) for t in trips}


def left(person, trip):
    """How many photos this person still has to look at. `decision` in `lib/media.ts` counts the same way."""
    if trip.mode == Trip.EVERYONE:
        return left_in(person, [trip])[trip.id]
    todo = trip.media.filter(analyzed=True, still=None, error="").exclude(state=Media.TRASHED)
    todo = todo.exclude(decision__choice__in=FIRM).exclude(id__in=Vote.objects.filter(person=person, choice=Vote.MAYBE).values("media"))
    return todo.annotate(unsure=Count("votes", filter=Q(votes__choice=Vote.MAYBE, votes__person__in=reviewers()))).filter(unsure__lt=min(2, reviewers().count())).count()


def split_plan(trip):
    """The decisions a split deck would start with, as {photo: (person, choice)}: the owner's, then others' where the owner has none."""
    owners, others = {}, {}
    # In the order people first chose, so the first of several stands.
    for media_id, person_id, role, choice in Vote.objects.filter(media__trip=trip, person__in=reviewers()).order_by("id").values_list("media_id", "person_id", "person__role", "choice"):
        if role == Person.OWNER:
            owners[media_id] = person_id, choice
        elif choice in FIRM:
            others.setdefault(media_id, (person_id, choice))
    plan = {**others, **owners}
    # A photo somebody rescued in an earlier split deck stays rescued until the owner looks at it again.
    plan.update((d.media_id, (d.person_id, d.choice)) for d in kept_by_others(trip) if plan.get(d.media_id, (0, ""))[1] == Vote.REJECT)
    return {i: (p, c) for i, (p, c) in plan.items() if c in FIRM}


def switch(trip, mode):
    """Change how a trip is reviewed. Votes are only read, never changed."""
    if mode not in (Trip.EVERYONE, Trip.SPLIT):
        raise UserError("Unknown way to review")
    with transaction.atomic():
        if Trip.objects.filter(id=trip.id, mode=mode).exists():
            return
        if mode == Trip.SPLIT:
            plan = split_plan(trip)
            Decision.objects.filter(media__trip=trip).delete()
            Decision.objects.bulk_create([Decision(media_id=i, person_id=p, choice=c, tag=new_tag(), decided_at=datetime.now()) for i, (p, c) in plan.items()])
        Trip.objects.filter(id=trip.id).update(mode=mode)
        touch(trip.id)
    trip.refresh_from_db()
