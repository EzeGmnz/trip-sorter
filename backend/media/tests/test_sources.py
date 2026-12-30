from unittest import mock

from media import camera, importer, sources
from media.models import Source

from .base import SorterTest, quiet


class SourcesTest(SorterTest):
    def test_each_says_what_it_can_do(self):
        about = {k.id: k.about() for k in sources.KINDS.values()}
        self.assertEqual({k for k, a in about.items() if a["link"]}, {Source.FOLDER})
        self.assertEqual({k for k, a in about.items() if a["choose"] == "attached"}, {Source.CARD, Source.CAMERA})
        for k in sources.KINDS.values():
            self.assertFalse(k.account and k.frees, f"{k.name} is a cloud, so nothing in it can ever be deleted")

    def test_only_what_says_so_can_be_freed(self):
        """camera.py decides by itself. This makes sure that what a source says about it is true."""
        self.photos(1)
        self.bring_in()
        for k in sources.KINDS.values():
            Source.objects.update(kind=k.id)
            self.assertEqual(camera.removable(self.trip).exists(), k.frees, k.name)

    def test_unknown_sources(self):
        self.sign_in()
        for kind in ("icloud", "nope", None):
            self.assertContains(self.post(f"/api/trips/{self.trip.id}/import", {"kind": kind, "location": "/"}), "Unknown source", status_code=400)

    def test_attached(self):
        self.sign_in()
        with mock.patch("media.importer.cards", return_value=[{"kind": "card", "id": "/Volumes/A", "name": "A"}]), mock.patch("media.helper.run", return_value=[{"cameras": [{"id": "1", "name": "D5600"}]}]):
            self.assertEqual(self.client.get("/api/connected").json(), {"devices": [{"kind": "card", "id": "/Volumes/A", "name": "A"}, {"kind": "camera", "id": "1", "name": "D5600"}]})

    def test_import_again(self):
        self.photos(2)
        self.bring_in()
        self.sign_in()
        url, source = f"/api/trips/{self.trip.id}/import", Source.objects.get()
        self.post(url, {"again": source.id})
        self.assertEqual(self.trip.jobs.get().params, {"source": source.id})
        self.assertEqual(importer.run(source, quiet), {"added": 0, "duplicates": 0, "problems": []})
        self.assertEqual(self.post(url, {"again": 99}).status_code, 404)
