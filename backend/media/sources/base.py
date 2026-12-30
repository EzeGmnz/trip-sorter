"""What every source of photos has in common.

A source only finds files and hands them over. Copying them, comparing the copy and leaving out what's already in the trip is
`importer.py`'s work, the same for a card and for a cloud. Nothing here writes to a source. Freeing a camera is up to `camera.py`,
which asks only for the kinds that say `frees`.
"""
from ..auth import UserError


class Kind:
    id = name = ""
    # How someone says what to import: something "attached", in a "window" of this computer, in its "folders", shown by the app,
    # or it was "sent" from a phone or "arrived" by AirDrop.
    choose = ""
    # Only works next to the computer that runs the app, so not when that's a server on the internet.
    nearby = False
    # It's a phone or comes from one, so something may have been left out on the way.
    phone = False
    # Someone signs in to it first.
    account = False
    # Its files can be used where they are, without copying them.
    link = False
    # Its files can ever be deleted. By `camera.py` only, after everything it asks for. Never true for a cloud.
    frees = False

    def about(self):
        """What the app needs to know to offer it."""
        return {"kind": self.id, "name": self.name, "choose": self.choose, "link": self.link, "frees": self.frees}

    # Choosing what to import

    def attached(self):
        return []

    def browse(self, at):
        """One folder: the folders in it and how many photos it has. Nothing means the top."""
        raise UserError(f"{self.name} has no folders to show")

    def check(self, location):
        """Raises UserError if there's nothing to import from there."""

    def again(self, source):
        """Whether importing from the same place later makes sense to offer."""
        return False

    # Importing

    def gone(self, source):
        """Whether all of it went away, like a card that was pulled out, so trying its other files is no use."""
        return False

    def seen(self, source):
        """Which photos of a trip came from the same place, so what it offers again is known by where it came from."""
        return {"source__location": source.location}

    def left(self, source):
        """What to tell about the rest when an import was stopped."""
        return {}

    def clear(self, source):
        """Remove what an import that was stopped had only partly brought here."""

    def items(self, source):
        """A context manager with everything to import, as `importer.Item`s. Files stay open or reachable until it ends.

        `source.only` is what someone picked from it, in the source's own terms, or nothing for all of it.
        """
        raise NotImplementedError

    def bring(self, importer):
        with self.items(importer.source) as items:
            importer.run(items)
