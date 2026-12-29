"""Which files belong to which photo, in every trip. Ask this before giving a photo a file or a name, and before moving or removing one."""
import os

from .files import same
from .models import Action, Media, Trip


class InUse:
    """Files are known by their name, so also when they're gone for now, and by the file itself, so also through a link or another way there."""

    def __init__(self):
        self.names, self.files, self.moving = {}, {}, set()
        for media, trip, path, companions in Media.objects.values_list("id", "trip_id", "path", "companions"):
            for p in (path, *companions):
                self.add(p, media, trip)
        for details in Action.objects.filter(kind="finish", undone_at=None).values_list("details", flat=True):
            # On its way when the app closed, maybe. Neither the old name nor the new one is free.
            for entry in details.get("moves", []):
                self.moving.update(map(same, [p for pair in entry["files"] for p in pair] + list(entry.get("back", {}).values())))

    def add(self, path, media, trip):
        self.names.setdefault(same(path), {})[media] = trip
        if key := inode(path):
            self.files.setdefault(key, {})[media] = trip

    def others(self, path, media=None):
        """{photo: trip} of the other photos that use this file."""
        found = {**self.names.get(same(path), {}), **self.files.get(inode(path), {})}
        found.pop(media, None)
        return found

    def elsewhere(self, path, trip, media=None):
        """Which other trips use this file, in words, or an empty string."""
        found = {t for t in self.others(path, media).values() if t != trip.id}
        return " and ".join(Trip.objects.filter(id__in=found).order_by("id").values_list("name", flat=True)) if found else ""

    def who(self, path, trip, media=None):
        """Who else uses this file, in words, or an empty string. Another photo of this trip counts as much as another trip."""
        return self.elsewhere(path, trip, media) or ("Another photo in this trip" if self.others(path, media) else "")

    def claimed(self, path):
        """Whether the name belongs to a photo, even if there's nothing there now."""
        return bool(self.names.get(same(path))) or same(path) in self.moving

    def taken(self, path):
        """Whether a new file can't have this name."""
        return os.path.lexists(path) or self.claimed(path)


def inode(path):
    try:
        st = os.stat(path)
        return st.st_dev, st.st_ino
    except OSError:
        return None
