"""Every place photos can come from. `base.py` says what they have in common, and `importer.py` copies and checks what they offer.

To add one, write a `Kind` (or a `Cloud`, for a service someone signs in to), list it here, and give it a name in `Source`.
"""
from ..auth import UserError
from .dropbox import Dropbox
from .local import Camera, Card, Folder, Takeout

KINDS = {k.id: k for k in (Card(), Camera(), Dropbox(), Folder(), Takeout())}


def get(kind):
    if kind not in KINDS:
        raise UserError("Unknown source")
    return KINDS[kind]


def attached():
    """Cards and cameras that are plugged in now."""
    return [d for k in KINDS.values() for d in k.attached()]
