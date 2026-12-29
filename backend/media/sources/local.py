"""What's on this computer or plugged into it: folders, cards, USB cameras and Google Takeout."""
from contextlib import nullcontext
from pathlib import Path

from .. import helper, importer, system
from ..auth import UserError
from ..models import Source
from .base import Kind


class Folder(Kind):
    id, name, choose, link = Source.FOLDER, "Folder", "window", True

    def check(self, location):
        if not (system.may_import(location) and Path(location).exists()):
            raise UserError("That location isn't available")
        if importer.made_here(location):
            raise UserError("The app makes that folder, and changes what's in it. Choose the folder with the originals instead")

    def items(self, source):
        return nullcontext(list(importer.folder_items(source.location)))


class Card(Folder):
    id, name, choose, link, frees = Source.CARD, "Card", "attached", False, True
    nearby = True

    def attached(self):
        return importer.cards()


class Takeout(Folder):
    id, name, link = Source.TAKEOUT, "Google Takeout", False

    def items(self, source):
        return importer.takeout_items(source.location)


class Camera(Kind):
    id, name, choose, frees = Source.CAMERA, "Camera", "attached", True
    nearby = phone = True

    def attached(self):
        return [{"kind": self.id, **c} for c in helper.run("camera-list")[-1]["cameras"]]

    def bring(self, importer):
        # One session with the camera hands over every file in turn, so it can't be asked for them one by one.
        importer.from_camera()
