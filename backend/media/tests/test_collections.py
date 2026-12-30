from pathlib import Path

from media import finish, folders, google
from media.models import Collection, Source, Upload

from .base import SorterTest, quiet, write_jpeg


class CollectionsTest(SorterTest):
    def setUp(self):
        super().setUp()
        self.photos(4)
        self.bring_in()
        self.items = list(self.trip.media.order_by("taken_at"))
        self.sintra = self.trip.parts.create(name="Sintra")
        self.trip.media.filter(id__in=[m.id for m in self.items[:2]]).update(part=self.sintra)
        self.vote(["album"] * 4)
        self.sign_in()

    def change(self, action, **data):
        return self.post(f"/api/trips/{self.trip.id}/collections", {"action": action, **data})

    def put(self, name, *which):
        return self.change("put", name=name, media=[self.items[i].id for i in which]).json()["made"]

    def folders(self, by):
        finish.finish(self.trip, quiet, by)
        album = finish.files.photo_dir(self.trip) / "Album"
        return {p.name: sorted(q.name for q in p.iterdir() if not q.name.startswith("0")) for p in sorted(album.iterdir()) if p.is_dir()}

    def test_a_photo_can_be_in_several_and_stays_in_its_part(self):
        tiles, blue = self.put("Portugal tiles", 0, 2), self.put("Blue", 0)
        self.assertEqual(self.put("portugal TILES", 3), tiles)
        listed = {m["id"]: m for m in self.client.get(f"/api/trips/{self.trip.id}/media").json()["media"]}
        self.assertEqual([listed[m.id]["in"] for m in self.items], [[tiles, blue], [], [tiles], [tiles]])
        self.assertEqual(listed[self.items[0].id]["part"], self.sintra.id)
        self.change("take", collection=tiles, media=[self.items[3].id])
        rows = self.client.get(f"/api/trips/{self.trip.id}/collections").json()["collections"]
        self.assertEqual([(r["name"], r["count"]) for r in rows], [("Blue", 1), ("Portugal tiles", 2)])
        self.assertIn("already", self.change("name", collection=blue, name="Portugal tiles").json()["error"])

    def test_a_divided_album_has_every_photo_once(self):
        self.put("Portugal tiles", 0, 2)
        self.put("Blue", 0)
        self.assertEqual(self.folders("parts"), {"01 Sintra": ["DSC_0001.jpg"], "02 Portugal tiles": ["DSC_0000.jpg", "DSC_0002.jpg"], "03 Other photos": ["DSC_0003.jpg"]})
        self.assertEqual(list(self.folders("days").items())[1], ("02 Portugal tiles", ["DSC_0000.jpg", "DSC_0002.jpg"]))
        self.assertEqual(self.folders(""), {})

    def test_without_a_section_photos_stay_in_their_part(self):
        self.change("section", collection=self.put("Portugal tiles", 0, 2), on=False)
        self.assertEqual(self.folders("parts"), {"01 Sintra": ["DSC_0000.jpg", "DSC_0001.jpg"], "02 Other photos": ["DSC_0002.jpg", "DSC_0003.jpg"]})

    def test_a_collection_is_enough_to_divide_by_and_changes_show(self):
        self.trip.media.update(part=None)
        tiles = self.put("Portugal tiles", 0)
        self.assertEqual(list(self.folders("parts")), ["01 Portugal tiles", "02 Other photos"])
        self.trip.refresh_from_db()
        self.assertEqual(folders.divisions(self.trip)["changed"], 0)
        self.change("put", collection=tiles, media=[self.items[1].id])
        self.assertEqual(folders.divisions(self.trip)["changed"], 1)

    def test_removing_one_changes_no_photo_and_no_choice(self):
        before = list(self.trip.media.values_list("id", "path", "state", "part", "votes__choice"))
        tiles = self.put("Portugal tiles", 0, 2)
        self.assertIsNone(self.change("remove", collection=tiles).json()["made"])
        self.assertFalse(Collection.objects.exists())
        self.assertEqual(list(self.trip.media.values_list("id", "path", "state", "part", "votes__choice")), before)
        self.assertIn("changed meanwhile", self.change("take", collection=tiles, media=[]).json()["error"])

    def test_photos_of_another_trip_are_never_put_in(self):
        other = type(self.trip).objects.create(name="Other")
        source = Source.objects.create(trip=other, kind=Source.FOLDER, label="x", location=str(self.root / "more"))
        write_jpeg(self.root / "more/A.jpg", 9)
        from media import importer
        importer.run(source, quiet)
        self.change("put", name="Tiles", media=[other.media.get().id])
        self.assertEqual(Collection.objects.get().media.count(), 0)

    def test_only_the_owner_changes_them_and_everyone_may_filter(self):
        self.put("Portugal tiles", 0)
        self.sign_in(self.friend)
        self.assertEqual(self.change("put", name="Mine", media=[self.items[0].id]).status_code, 403)
        self.assertEqual([c["name"] for c in self.client.get(f"/api/trips/{self.trip.id}").json()["collections"]], ["Portugal tiles"])

    def test_google_gets_an_album_with_the_photos_that_are_already_there(self):
        self.put("Portugal tiles", 0, 2)
        self.folders("parts")
        self.trip.refresh_from_db()
        photos, _ = google.album_files(self.trip)
        for n, name in enumerate(photos):
            Upload.objects.create(trip=self.trip, name=name, sha256=str(n), google_id=f"g{Path(name).stem}")
        asked = []

        class Fake:
            def json(self, method, path, body=None):
                asked.append((method, path, body))
                if path == "albums" and method == "POST":
                    return {"id": f"a{len(asked)}", "productUrl": "https://photos.example/a"}
                return {"mediaItems": [{"id": f"gDSC_000{i}"} for i in range(4)]} if (body or {}).get("albumId") == "trip" else {}
        self.trip.google_album_id = "trip"
        self.trip.save()
        self.assertEqual(google.part_albums(self.trip, Fake(), photos), [])
        made = {b["album"]["title"]: asked[i + 1][2]["mediaItemIds"] for i, (m, p, b) in enumerate(asked) if m == "POST" and p == "albums"}
        # The part's own album still has the tiles that were taken there.
        self.assertEqual(made, {"Sintra (Lisbon)": ["gDSC_0000", "gDSC_0001"], "Portugal tiles (Lisbon)": ["gDSC_0000", "gDSC_0002"]})
        self.assertTrue(Collection.objects.get().google_album_url)
