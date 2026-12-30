"""Photos the owner put together under a name, like "Portugal tiles". Only the owner makes and changes them.

A part of the trip is one place for each photo. A collection isn't: tiles are all over Portugal, so a photo can be in several and in its part.
Each one gets an album of its own in Google Photos, with the photos that are already in the trip's album, so nothing is sent twice.

Good to know:
- When the album is divided, those with `section` come after the parts or days, and a photo in one is only there, so the trip's album never has it twice.
  In two, it goes with the one made first. The part's own Google album still has it.
"""
from django.db import transaction
from django.db.models import Count

from . import choices
from .auth import UserError
from .models import Collection, Media, Trip
from .parts import clean


def usable(trip):
    return trip.media.filter(still=None).exclude(state=Media.TRASHED)


def every(trip):
    rows = trip.collections.order_by("name", "id")
    inside = dict(usable(trip).exclude(collections=None).values("collections").annotate(n=Count("id")).order_by().values_list("collections", "n"))
    return [{"id": c.id, "name": c.name, "count": inside.get(c.id, 0), "section": c.section, "album": c.google_album_url} for c in rows]


def inside(trip):
    """{photo: [collections it's in]}"""
    out = {}
    for media, collection in Collection.media.through.objects.filter(collection__trip=trip).order_by("collection").values_list("media", "collection"):
        out.setdefault(media, []).append(collection)
    return out


def sections(trip):
    """{photo: (key, title)} for the ones with a section of their own in a divided album. A photo in several goes in the one that was made first."""
    out = {}
    for c in trip.collections.filter(section=True).order_by("id"):
        for media in c.media.values_list("id", flat=True):
            out.setdefault(media, (f"collection:{c.id}", c.name))
    return dict(sorted(out.items(), key=lambda x: int(x[1][0].split(":")[1])))


def correct(trip, action, data):
    """One change by the owner. Returns the id of the collection it was about. No photo is ever moved, chosen or rejected here."""
    with transaction.atomic():
        def existing():
            found = trip.collections.filter(id=int(data["collection"])).first()
            if not found:
                raise UserError("That collection changed meanwhile. Take another look.")
            return found
        photos = list(usable(trip).filter(id__in=[int(i) for i in data.get("media", [])]).values_list("id", flat=True))
        if action == "put":
            if data.get("collection"):
                it = existing()
            else:
                name = clean(data.get("name", ""))
                it = trip.collections.filter(name__iexact=name).first() or trip.collections.create(name=name)
            it.media.add(*photos)
            touched = photos
        elif action == "take":
            it, touched = existing(), photos
            it.media.remove(*photos)
        elif action == "name":
            it, name = existing(), clean(data["name"])
            if trip.collections.filter(name__iexact=name).exclude(id=it.id).exists():
                raise UserError("There's already a collection with that name")
            it.name, touched = name, []
            it.save(update_fields=["name"])
        elif action == "section":
            it, touched = existing(), []
            it.section = bool(data["on"])
            it.save(update_fields=["section"])
        elif action == "remove":
            it = existing()
            touched = list(it.media.values_list("id", flat=True))
            it.delete()
            choices.touch(trip.id, touched)
            Trip.objects.filter(id=trip.id).update(parts_changed=True)
            return None
        else:
            raise UserError("Unknown action")
        choices.touch(trip.id, touched)
        Trip.objects.filter(id=trip.id).update(parts_changed=True)
        return it.id
