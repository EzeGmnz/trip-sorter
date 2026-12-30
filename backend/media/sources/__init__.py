"""Every place photos can come from. `base.py` says what they have in common, and `importer.py` copies and checks what they offer.

To add one, write a `Kind` (or a `Cloud`, for a service someone signs in to), list it here, and give it a name in `Source`.
"""
from .. import system
from ..auth import UserError
from . import lost
from .airdrop import AirDrop
from .drive import Drive
from .dropbox import Dropbox
from .local import Camera, Card, Folder, Takeout
from .phone import Phone
from .picker import GooglePhotos

KINDS = {k.id: k for k in (Phone(), AirDrop(), Card(), Camera(), Dropbox(), Drive(), Folder(), GooglePhotos(), Takeout())}


def get(kind):
    if kind not in KINDS:
        raise UserError("Unknown source")
    return KINDS[kind]


def offered():
    """What can be used here. A server on the internet has nobody next to it to plug something in."""
    return [k for k in KINDS.values() if not k.nearby or system.MAC]


def attached():
    """Cards and cameras that are plugged in now."""
    return [d for k in KINDS.values() for d in k.attached()]
