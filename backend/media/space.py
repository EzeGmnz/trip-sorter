"""How much space a trip uses, and what could be freed. `trash.py`, `camera.py` and `away.py` free it."""
import os
import shutil

from django.conf import settings
from django.db.models import Count, Q, Sum

from . import camera, files, folders, trash
from .models import Media


def folder_size(path):
    """Total size of the files in a folder. Returns (bytes, count)."""
    size = count = 0
    try:
        with os.scandir(path) as entries:
            for e in entries:
                if e.is_dir(follow_symlinks=False):
                    s, c = folder_size(e.path)
                    size, count = size + s, count + c
                elif e.is_file(follow_symlinks=False):
                    size, count = size + e.stat(follow_symlinks=False).st_size, count + (not e.name.startswith("."))
    except FileNotFoundError:
        pass
    return size, count


def usage(trip):
    photo, video = files.photo_dir(trip), files.video_dir(trip)
    disk = shutil.disk_usage(settings.WORKSPACE)
    media = trip.media.aggregate(linked=Sum("size", filter=Q(managed=False)))
    gone = trash.rejects(trip).aggregate(count=Count("id", filter=Q(still=None)), size=Sum("size"))
    photos, title_pictures = folders.album_files(trip)
    return {
        "originals": folder_size(photo / "Originals")[0] + folder_size(video / "Video" / "Media")[0],
        "rejects": folder_size(photo / "Rejects")[0] + folder_size(video / "Rejects")[0],
        "album": folder_size(photo / "Album")[0], "album_files": len(photos), "titles": len(title_pictures), "share": folder_size(photo / "Share")[0],
        "previews": sum(folder_size(settings.CACHE_DIR / str(i))[0] for i in trip.media.values_list("id", flat=True)),
        "linked": media["linked"] or 0, "free": disk.free, "disk": disk.total, "rejected_count": gone["count"], "rejected_size": gone["size"] or 0, "rejected_unconfirmed": trash.unconfirmed(trip).count(),
        "removable": camera.removable(trip).exclude(state=Media.TRASHED).filter(source_deleted_at=None).count(), "leftovers": camera.leftovers(trip).count(), "card_hidden": camera.on_card_hidden(trip), "locked": camera.lock(trip, photos) if trip.finished_at else "", "later": camera.removable(trip).filter(source_deleted_at=None).exclude(state=Media.TRASHED).exclude(id__in=camera.freeable(trip).values("id")).count(),
        "only_there": camera.only_there(trip).count(), "rejects_there": trash.rejects(trip).filter(id__in=camera.removable(trip).values("id"), still=None).count(), "album_verified": bool(trip.album_verified_at),
        "linked_rejects": trash.linked_places(trip),
    }
