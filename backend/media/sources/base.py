"""What every source of photos has in common.

A source only finds files and hands them over. Copying them, comparing the copy and leaving out what's already in the trip is
`importer.py`'s work, the same for a card and for a cloud. Nothing here writes to a source. Freeing a camera is up to `space.py`,
which asks only for the kinds that say `frees`.
"""
from ..auth import UserError


class Kind:
    id = name = ""
    # How someone says what to import: something "attached", in a "window" of this computer, or in its "folders", shown by the app.
    choose = ""
    # Someone signs in to it first.
    account = False
    # Its files can be used where they are, without copying them.
    link = False
    # Its files can ever be deleted. By space.py only, after everything it asks for. Never true for a cloud.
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

    # Importing

    def items(self, source):
        """A context manager with everything to import, as `importer.Item`s. Files stay open or reachable until it ends."""
        raise NotImplementedError

    def bring(self, importer):
        with self.items(importer.source) as items:
            importer.run(items)
