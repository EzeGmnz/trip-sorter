"""Choices that were made on a phone away from the Mac, and what it takes to have a trip on one."""
import plistlib
import re
import subprocess
import tempfile
from datetime import date, timedelta
from pathlib import Path
from unittest import mock, skipUnless

from django.conf import settings
from PIL import Image

from media import analysis, choices, offline, system
from media.models import Decision, Media, Rescue, Trip, Vote

from .base import SorterTest, write_jpeg

NAME = "test-mac.local"


class LateTest(SorterTest):
    """`saw` is what the phone knew when it left, so whatever is different by the time it's back was made since."""

    def setUp(self):
        super().setUp()
        self.photos(4)
        self.bring_in()
        self.ids = list(self.trip.media.values_list("id", flat=True))

    def send(self, person, votes):
        self.sign_in(person)
        return self.post("/api/votes", {"votes": [{"id": i, **v} for i, v in votes.items()]}).json()

    def now(self, person):
        return dict(Vote.objects.filter(person=person).values_list("media", "choice"))

    def late(self, choice, saw=None, tag="late", saw_tag="", **more):
        return {"choice": choice, "tag": tag, "saw": {"choice": saw, "tag": saw_tag, **({"rescued": True} if more.pop("rescued", False) else {})}, **more}

    def split(self):
        choices.switch(self.trip, Trip.SPLIT)

    def test_what_nobody_touched_is_saved(self):
        a, b, *_ = self.ids
        self.send(self.owner, {a: {"choice": "album", "tag": "home"}})
        r = self.send(self.owner, {a: self.late("reject", "album", saw_tag="home"), b: self.late("share", tag="late2")})
        self.assertEqual((self.now(self.owner), r["newer"]), ({a: "reject", b: "share"}, []))
        self.assertEqual(r["mine"], {str(a): "late", str(b): "late2"})

    def test_a_newer_choice_of_ones_own_stays_and_is_named(self):
        a, b, c, d = self.ids
        self.send(self.owner, {a: {"choice": "album", "tag": "home"}, b: {"choice": "album", "tag": "home2"}})
        # On the Mac, after the phone left: changed, taken back, chosen for the first time, and chosen the same as on the phone.
        self.send(self.owner, {a: {"choice": "share", "tag": "mac"}, b: {"choice": None, "tag": "mac2"}, c: {"choice": "maybe", "tag": "mac3"}, d: {"choice": "reject", "tag": "mac4"}})
        r = self.send(self.owner, {a: self.late("reject", "album", saw_tag="home"), b: self.late("reject", "album", saw_tag="home2"), c: self.late("reject"), d: self.late("reject")})
        self.assertEqual(self.now(self.owner), {a: "share", c: "maybe", d: "reject"})
        self.assertEqual(sorted(r["newer"]), [a, b, c])
        self.assertEqual(r["votes"][str(a)], {str(self.owner.id): "share"}, "So the phone can say what stayed")

    def test_changed_and_changed_back_is_newer_too(self):
        a = self.ids[0]
        for tag, choice in (("home", "album"), ("mac", "reject"), ("mac2", "album")):
            self.send(self.owner, {a: {"choice": choice, "tag": tag}})
        self.assertEqual(self.send(self.owner, {a: self.late("reject", "album", saw_tag="home")})["newer"], [a])
        self.assertEqual(self.now(self.owner), {a: "album"})

    def test_sending_twice_does_nothing_twice(self):
        a, b, *_ = self.ids
        sent = {a: self.late("reject"), b: self.late("album", tag="late2")}
        self.assertEqual(self.send(self.owner, sent)["newer"], [])
        self.assertEqual(self.send(self.owner, sent)["newer"], [])
        self.assertEqual(self.now(self.owner), {a: "reject", b: "album"})
        # The answer got lost and the owner changed one on the Mac before the phone asked again.
        self.send(self.owner, {a: {"choice": "share", "tag": "mac"}})
        self.assertEqual(self.send(self.owner, sent)["newer"], [a])
        self.assertEqual(self.now(self.owner), {a: "share", b: "album"})

    def test_a_choice_that_took_the_place_of_one_that_did_arrive(self):
        a = self.ids[0]
        self.send(self.owner, {a: self.late("reject", tag="first")})
        self.assertEqual(self.send(self.owner, {a: self.late("album", tag="second", seen=["first"])})["newer"], [])
        self.assertEqual(self.now(self.owner), {a: "album"})

    def test_undo(self):
        a, b, c, d = self.ids
        self.send(self.owner, {i: {"choice": "album", "tag": f"home{i}"} for i in (a, b)})
        self.send(self.owner, {b: {"choice": "share", "tag": "mac"}, d: {"choice": "share", "tag": "mac2"}})
        undo = {"undo": True, "tag": None}
        r = self.send(self.owner, {a: {**self.late(None, "album", saw_tag=f"home{a}", seen=[f"home{a}"]), **undo}, b: {**self.late(None, "album", saw_tag=f"home{b}", seen=[f"home{b}"]), **undo},
                                   # Chosen and undone on the phone, so there's nothing left of it to say anything about.
                                   c: {**self.late(None, seen=["x"]), "from": None, **undo}, d: {**self.late(None, seen=["y"]), "from": None, **undo}})
        self.assertEqual(self.now(self.owner), {b: "share", d: "share"})
        self.assertEqual(r["newer"], [b])

    def test_someone_elses_vote_never_gets_in_the_way_of_ones_own(self):
        a = self.ids[0]
        self.send(self.owner, {a: {"choice": "reject", "tag": "o"}})
        self.assertEqual(self.send(self.friend, {a: self.late("album")})["newer"], [])
        self.assertEqual((self.now(self.owner), self.now(self.friend)), ({a: "reject"}, {a: "album"}))

    def test_in_a_split_deck_the_first_stands_unless_the_phone_knew_of_it(self):
        a, b, c, _ = self.ids
        self.split()
        self.send(self.friend, {a: {"choice": "album", "tag": "f1"}, b: {"choice": "album", "tag": "f2"}})
        r = self.send(self.owner, {a: self.late("reject"), b: self.late("reject", seen=["f2"], tag="late2", rescued=True), c: self.late("share", tag="late3")})
        self.assertEqual({i: s["kept"] for i, s in r["split"].items()}, {str(a): True, str(b): False, str(c): False})
        self.assertEqual(choices.decided(self.trip), {a: "album", b: "reject", c: "share"})
        self.assertEqual(r["newer"], [], "Those are told with the name of who decided")

    def test_the_way_of_reviewing_changed_meanwhile(self):
        a, b, c, _ = self.ids
        self.send(self.friend, {a: {"choice": "album", "tag": "f"}})
        self.split()
        r = self.send(self.owner, {a: self.late("reject"), b: self.late("album", tag="late2")})
        self.assertEqual((r["split"][str(a)]["kept"], choices.decided(self.trip)), (True, {a: "album", b: "album"}))
        # And the other way round: what it saw of the split deck means nothing anymore.
        choices.switch(self.trip, Trip.EVERYONE)
        r = self.send(self.owner, {c: self.late("reject", seen=["gone"], tag="late3")})
        self.assertEqual((r["newer"], r["split"], self.now(self.owner)[c]), ([], {}, "reject"))

    def test_a_newer_not_sure_in_a_split_deck_stays(self):
        a = self.ids[0]
        self.split()
        self.send(self.owner, {a: {"choice": "maybe", "tag": "mac"}})
        self.assertEqual(self.send(self.owner, {a: self.late("reject")})["newer"], [a])
        self.assertFalse(Decision.objects.exists())

    def test_a_late_no_never_ends_a_rescue_it_didnt_know_of(self):
        a, b, *_ = self.ids
        self.split()
        self.send(self.friend, {a: {"choice": "album", "tag": "f1"}, b: {"choice": "album", "tag": "f2"}})
        choices.switch(self.trip, Trip.EVERYONE)
        self.send(self.owner, {a: self.late("reject"), b: self.late("reject", tag="late2", rescued=True)})
        self.assertEqual(self.now(self.owner), {a: "reject", b: "reject"})
        self.assertEqual(list(Rescue.objects.values_list("media", flat=True)), [a])
        self.assertEqual([m["media"] for m in choices.confirmed_rejects(self.trip)], [b], "Only this one may go to the Trash")

    def test_a_photo_that_was_removed_is_missing_from_the_answer(self):
        a, b, *_ = self.ids
        Media.objects.filter(id=a).update(state=Media.TRASHED)
        r = self.send(self.owner, {a: self.late("album"), b: self.late("album", tag="late2")})
        self.assertEqual((r["votes"].keys(), self.now(self.owner)), ({str(b)}, {b: "album"}))

    def test_a_photo_that_was_turned_or_moved_to_another_trip_gets_its_choice(self):
        a, b, *_ = self.ids
        self.sign_in()
        self.post("/api/media/rotate", {"ids": [a], "turns": 1})
        Media.objects.filter(id=b).update(trip=Trip.objects.create(name="Porto"))
        self.send(self.owner, {a: self.late("album"), b: self.late("share", tag="late2")})
        self.assertEqual(self.now(self.owner), {a: "album", b: "share"})

    def test_a_phone_that_was_signed_out_can_send_after_pairing_again(self):
        a = self.ids[0]
        self.sign_in(self.friend)
        self.friend.devices.all().delete()
        self.assertEqual(self.post("/api/votes", {"votes": [{"id": a, **self.late("album")}]}).status_code, 401)
        self.assertFalse(Vote.objects.exists())
        self.send(self.friend, {a: self.late("album")})
        self.assertEqual(self.now(self.friend), {a: "album"})

    def test_nonsense_is_refused(self):
        a = self.ids[0]
        self.sign_in()
        for saw in ("x", {}, {"choice": "yes"}, {"choice": "album", "tag": 5}):
            self.assertEqual(self.post("/api/votes", {"votes": [{"id": a, "choice": "album", "saw": saw}]}).status_code, 400)
        self.assertFalse(Vote.objects.exists())

    def test_the_name_of_a_vote_is_only_for_who_made_it(self):
        a = self.ids[0]
        self.send(self.owner, {a: {"choice": "album", "tag": "secret"}})
        self.send(self.friend, {a: {"choice": "album", "tag": "theirs"}})
        self.sign_in(self.friend)
        media = self.client.get(f"/api/trips/{self.trip.id}/media").json()["media"]
        self.assertEqual([m["mine"] for m in media], ["theirs", "", "", ""])
        self.assertNotIn("secret", str(media))


class SizeTest(SorterTest):
    def test_it_counts_what_a_phone_would_get(self):
        write_jpeg(self.card / "DCIM/A.JPG", gps=True)
        self.photos(2)
        self.bring_in()
        self.sign_in(self.friend)
        size = lambda: self.client.get(f"/api/trips/{self.trip.id}/size").json()  # noqa: E731
        guess = size()["photos"]
        self.assertGreater(guess, 0)
        for m in self.trip.media.all():
            self.assertEqual(self.client.get(f"/files/{m.id}/phone?v={m.version}").status_code, 200)
        self.assertEqual(size(), {"photos": sum(p.stat().st_size for p in settings.CACHE_DIR.rglob("phone-*.jpg")), "videos": 0})
        self.trip.media.update(state=Media.TRASHED)
        self.assertEqual(size(), {"photos": 0, "videos": 0})

    def test_a_picture_on_a_phone_never_says_where_it_was_taken(self):
        write_jpeg(self.card / "DCIM/A.JPG", gps=True)
        self.bring_in()
        m = self.trip.media.get()
        self.assertIsNotNone(m.latitude, "Or this proves nothing")
        self.sign_in(self.friend)
        r = self.client.get(f"/files/{m.id}/phone?v={m.version}")
        self.assertEqual(r.status_code, 200)
        r.close()
        with Image.open(analysis.phone_view(m)) as im:
            self.assertEqual((dict(im.getexif()), "xmp" in im.info), ({}, False))
        listed = self.client.get(f"/api/trips/{self.trip.id}/media").json()["media"][0]
        self.assertFalse({"latitude", "longitude", "lat", "lon"} & listed.keys())


class HttpsTest(SorterTest):
    def setUp(self):
        super().setUp()
        self.name = NAME
        for what, how in (("local_name", {"side_effect": lambda: self.name}), ("reveal", {})):
            p = mock.patch(f"media.system.{what}", **how)
            setattr(self, what, p.start())
            self.addCleanup(p.stop)
        self.sign_in()

    def turn(self, action):
        return self.post("/api/https", {"action": action})

    def test_off_until_the_owner_asks(self):
        self.assertEqual(self.client.get("/api/https").json(), {"address": "", "until": None, "possible": True, "old": False})
        self.assertFalse(offline.folder().exists())
        self.sign_in(self.friend)
        self.assertEqual(self.turn("on").status_code, 400)
        self.assertFalse(offline.folder().exists())

    def test_without_a_name_there_is_none(self):
        self.name = ""
        self.assertEqual(self.turn("on").status_code, 400)
        self.assertFalse(self.client.get("/api/https").json()["possible"])

    @skipUnless(system.MAC, "Uses the Mac's openssl")
    def test_what_is_made_stays_private_and_has_no_key_to_make_more(self):
        self.assertEqual(self.turn("on").json()["address"], f"https://{NAME}:3443")
        files = {f.name: f for f in offline.folder().iterdir()}
        self.assertEqual(files.keys(), {"server.pem", "about.json", "Trip Sorter.mobileconfig"})
        self.assertEqual({f.stat().st_mode & 0o777 for f in files.values()}, {0o600})
        self.reveal.assert_called_once_with(files["Trip Sorter.mobileconfig"])
        profile = plistlib.loads(files["Trip Sorter.mobileconfig"].read_bytes())
        self.assertNotIn(b"PRIVATE", files["Trip Sorter.mobileconfig"].read_bytes())
        [only] = profile["PayloadContent"]
        self.assertEqual(only["PayloadType"], "com.apple.security.root")
        # The one key there is belongs to the page. The other one was never written down.
        page = files["server.pem"].read_text()
        self.assertEqual(page.count("PRIVATE KEY-----\n"), 2)
        key = lambda *args, given: subprocess.run(["/usr/bin/openssl", *args], input=given, capture_output=True).stdout  # noqa: E731
        ours = key("pkey", "-pubout", given=page[page.index("-----BEGIN PRIVATE"):].encode())
        self.assertTrue(ours)
        self.assertEqual(key("x509", "-noout", "-pubkey", given=page.encode()), ours)
        self.assertNotEqual(key("x509", "-inform", "DER", "-noout", "-pubkey", given=only["PayloadContent"]), ours)

    @skipUnless(system.MAC, "Uses what Safari decides with")
    def test_apple_only_trusts_it_for_this_mac(self):
        """`security verify-cert` asks the same code as Safari. Nothing is added to a keychain."""
        def trusted(root, page, name):
            with tempfile.TemporaryDirectory() as d:
                for n, text in (("root", root), ("page", page)):
                    (Path(d) / f"{n}.pem").write_text(re.search(r"-----BEGIN CERTIFICATE.*?END CERTIFICATE-----\n", text, re.S)[0])
                return not subprocess.run(["/usr/bin/security", "verify-cert", "-L", "-c", f"{d}/page.pem", "-r", f"{d}/root.pem", "-p", "ssl", "-n", name], capture_output=True).returncode
        root, page = system.certify(NAME, offline.DAYS)
        self.assertTrue(trusted(root, page, NAME))
        self.assertFalse(trusted(root, page, "bank.example"))
        self.assertFalse(trusted(*system.certify(NAME, 826), NAME), "Why it's made again before that")
        # Even if somebody had the key. Here the page's certificate is for another name than what the phone was told.
        real = subprocess.run

        def forged(args, **more):
            if "-extfile" in args:
                rules = Path(args[args.index("-extfile") + 1])
                rules.write_text(rules.read_text().replace(f"subjectAltName=DNS:{NAME}", f"subjectAltName={self.forge}"))
            return real(args, **more)

        for self.forge, name in (("DNS:bank.example", "bank.example"), ("DNS:other.local", "other.local"), ("IP:192.168.1.5", "192.168.1.5")):
            with mock.patch("media.system.mac.subprocess.run", forged):
                pair = system.certify(NAME, offline.DAYS)
            self.assertFalse(trusted(*pair, name), name)

    @skipUnless(system.MAC, "Uses the Mac's openssl")
    def test_it_is_only_made_again_when_it_has_to_be(self):
        self.turn("on")
        first = (offline.folder() / "server.pem").read_text()
        self.turn("on")
        self.assertEqual((offline.folder() / "server.pem").read_text(), first, "Or every phone would have to trust it again")
        # Another name means another address, which the old one can't vouch for.
        self.name = "renamed.local"
        self.assertEqual(self.client.get("/api/https").json()["address"], "")
        self.assertEqual(self.turn("on").json()["address"], "https://renamed.local:3443")
        with mock.patch("media.offline.date", mock.Mock(today=lambda: date.today() + timedelta(days=offline.DAYS - 10), fromisoformat=date.fromisoformat)):
            self.assertTrue(self.client.get("/api/https").json()["old"])
        self.assertEqual(self.turn("off").json()["address"], "")
        self.assertEqual(list(offline.folder().iterdir()), [])
