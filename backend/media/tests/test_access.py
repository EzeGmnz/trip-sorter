"""Who may use each address. One that's added has to be listed here, or these tests fail."""
from unittest import mock

from django.db import transaction
from django.test import override_settings

from config.urls import urlpatterns
from media import maps, reference
from media.assistant import access
from media.auth import UserError
from media.google import load
from media.journey import make, paint
from media.models import Assistant, Face, Group, Job, Person, Source
from media.sources import get

from .base import SorterTest

# Everyone who could come by. A guest is a phone that scanned a code to send photos and isn't paired, and a trusted assistant may also change things.
VISITORS = NOBODY, GUEST, FRIEND, OWNER_, ASSISTANT, TRUSTED = "nobody", "guest", "friend", "owner", "assistant", "trusted assistant"
# An assistant's token is refused even where nobody has to sign in.
ANYONE, SENDERS, PEOPLE, OWNER = {NOBODY, GUEST, FRIEND, OWNER_}, {GUEST, OWNER_}, {FRIEND, OWNER_}, {OWNER_}
LOOKING, CHANGING = {ASSISTANT, TRUSTED}, {TRUSTED}
METHODS = "GET", "POST", "PUT", "PATCH", "DELETE"
# These only ever read, so how they're asked makes no difference.
READS = METHODS

ADDRESSES = {
    "api/me": {"GET": PEOPLE},
    "api/pair": {"POST": ANYONE},
    "api/people": {"GET": OWNER, "POST": OWNER},
    "api/people/<int:person_id>": {"DELETE": OWNER},
    "api/connected": {"GET": OWNER},
    "api/choose": {"POST": OWNER},
    "api/google": {"GET": OWNER, "POST": OWNER},
    "api/sources": {"GET": OWNER},
    "api/jobs/<int:job_id>/stop": {"POST": OWNER},
    "api/trips/<int:trip_id>/airdrop": {"GET": OWNER, "POST": OWNER},
    "api/trips/<int:trip_id>/downloads": {"GET": OWNER},
    "api/trips/<int:trip_id>/picker": {"GET": OWNER, "POST": OWNER},
    "api/trips/<int:trip_id>/invite": {"POST": OWNER},
    "api/trips/<int:trip_id>/send": {"POST": SENDERS},
    "api/trips/<int:trip_id>/send/<slug:key>": {"PUT": SENDERS},
    "api/sources/<slug:kind>": {"POST": OWNER},
    "api/sources/<slug:kind>/folder": {"GET": OWNER},
    # Dropbox and Google send a browser here without its cookie. Only the state it brings along counts.
    "api/sources/<slug:kind>/callback": dict.fromkeys(READS, ANYONE),
    "google/callback": dict.fromkeys(READS, ANYONE),
    "api/drive/callback": dict.fromkeys(READS, ANYONE),
    "api/trips/<int:trip_id>/drive": {"GET": OWNER, "POST": OWNER},
    "api/trips": {"GET": PEOPLE, "POST": OWNER},
    "api/trips/<int:trip_id>": {"GET": PEOPLE},
    "api/trips/<int:trip_id>/import": {"POST": OWNER},
    "api/trips/<int:trip_id>/media": {"GET": PEOPLE},
    "api/trips/<int:trip_id>/changes": {"GET": PEOPLE},
    "api/trips/<int:trip_id>/who": {"GET": OWNER, "POST": OWNER},
    "api/trips/<int:trip_id>/who/<int:who_id>": {"GET": OWNER},
    "api/trips/<int:trip_id>/parts": {"GET": OWNER, "POST": OWNER},
    "api/trips/<int:trip_id>/clocks": {"GET": OWNER, "POST": OWNER},
    "api/trips/<int:trip_id>/collections": {"GET": OWNER, "POST": OWNER},
    "api/trips/<int:trip_id>/search": {"GET": OWNER, "POST": OWNER},
    "api/trips/<int:trip_id>/map": {"GET": OWNER},
    "api/trips/<int:trip_id>/map/<slug:key>": {"GET": OWNER},
    "api/trips/<int:trip_id>/journey": {"GET": OWNER, "POST": OWNER},
    "api/trips/<int:trip_id>/journey/preview": {"GET": OWNER},
    "api/trips/<int:trip_id>/journey/square/<int:z>/<int:x>/<int:y>": {"GET": OWNER},
    "api/trips/<int:trip_id>/journey/file/<slug:what>": {"GET": OWNER},
    "api/faces": {"DELETE": OWNER},
    "api/faces/<int:face_id>": {"GET": OWNER},
    "api/trips/<int:trip_id>/mode": {"GET": OWNER, "POST": OWNER},
    "api/trips/<int:trip_id>/groups/<int:group_id>": {"POST": PEOPLE},
    "api/trips/<int:trip_id>/finish": {"GET": OWNER, "POST": OWNER},
    "api/trips/<int:trip_id>/share": {"GET": PEOPLE, "POST": OWNER},
    "api/trips/<int:trip_id>/upload": {"POST": OWNER},
    "api/trips/<int:trip_id>/undo": {"POST": OWNER},
    "api/trips/<int:trip_id>/folder": {"POST": OWNER},
    "api/trips/<int:trip_id>/notices": {"POST": OWNER},
    "api/trips/<int:trip_id>/space": {"GET": OWNER},
    "api/trips/<int:trip_id>/trash": {"POST": OWNER},
    "api/trips/<int:trip_id>/cleanup": {"POST": OWNER},
    "api/trips/<int:trip_id>/archive": {"GET": OWNER, "POST": OWNER},
    # Anyone hears where it is. Turning it on or off is only for the owner.
    "api/https": {"GET": PEOPLE, "POST": OWNER},
    "api/trips/<int:trip_id>/size": {"GET": PEOPLE},
    "api/looks": {"GET": OWNER, "POST": OWNER},
    "api/trips/<int:trip_id>/look": {"POST": OWNER},
    "api/trips/<int:trip_id>/instagram": {"GET": OWNER, "POST": OWNER},
    "api/trips/<int:trip_id>/adjust": {"POST": OWNER},
    "api/media/<int:media_id>/develop": {"POST": OWNER},
    "files/<int:media_id>/look-<int:look_id>": dict.fromkeys(READS, OWNER),
    "files/<int:media_id>/look-<int:look_id>-small": dict.fromkeys(READS, OWNER),
    "files/<int:media_id>/look-<int:look_id>-whole": dict.fromkeys(READS, OWNER),
    "api/references": {"GET": OWNER, "POST": OWNER},
    "api/references/new": {"PUT": OWNER},
    "api/references/<slug:ref>": {"GET": OWNER},
    "files/<int:media_id>/match-<slug:ref>": dict.fromkeys(READS, OWNER),
    "files/<int:media_id>/look-<int:look_id>-large": dict.fromkeys(READS, OWNER),
    "api/media/<int:media_id>/open": {"POST": OWNER},
    "api/votes": {"POST": PEOPLE},
    "api/media/<int:media_id>/vote": {"POST": PEOPLE},
    "api/media/rotate": {"POST": PEOPLE},
    "api/media/<int:media_id>/rotate": {"POST": PEOPLE},
    "api/media/<int:media_id>/frame": {"GET": OWNER, "POST": OWNER},
    "api/media/<int:media_id>/prepare": {"GET": PEOPLE},
    "files/<int:media_id>/<slug:name>": dict.fromkeys(READS, PEOPLE),
    "api/assistant": {"GET": OWNER, "POST": OWNER},
    "assistant/trips": {"GET": LOOKING},
    "assistant/trips/<int:trip_id>": {"GET": LOOKING},
    "assistant/trips/<int:trip_id>/photos": {"GET": LOOKING},
    "assistant/trips/<int:trip_id>/sets": {"GET": LOOKING},
    "assistant/trips/<int:trip_id>/problems": {"GET": LOOKING},
    "assistant/trips/<int:trip_id>/suggest": {"POST": LOOKING},
    "assistant/trips/<int:trip_id>/parts": {"POST": CHANGING},
    "assistant/trips/<int:trip_id>/turn": {"POST": CHANGING},
    "assistant/trips/<int:trip_id>/import": {"POST": CHANGING},
    "assistant/trips/<int:trip_id>/stop": {"POST": CHANGING},
    "assistant/trips/<int:trip_id>/finish": {"POST": CHANGING},
    "assistant/trips/<int:trip_id>/undo": {"POST": CHANGING},
    "assistant/photos/<int:media_id>/picture": {"GET": LOOKING},
}
# How the few that don't answer with 401, 403, 404 or 405 say no.
NO = b"Only the trip owner", b"This link has expired"


class AddressesTest(SorterTest):
    def setUp(self):
        super().setUp()
        self.photos(1)
        self.bring_in()
        media = self.trip.media.get()
        spare = Person.objects.create(name="Spare")
        lookalike = self.trip.lookalikes.create(name="Someone")
        face = Face.objects.create(media=media, box=[.2, .2, .4, .4], vector=b"", who=lookalike)
        job = Job.objects.create(trip=self.trip, kind="import", state=Job.DONE, params={"source": Source.objects.get().id})
        drawn = maps.path(self.trip, "abc")
        drawn.parent.mkdir(parents=True, exist_ok=True)
        drawn.write_bytes(b"map")
        self.ids = {"person_id": spare.id, "job_id": job.id, "trip_id": self.trip.id, "key": "abc", "kind": Source.DROPBOX, "who_id": lookalike.id, "face_id": face.id,
                    "group_id": Group.objects.create(trip=self.trip).id, "media_id": media.id, "look_id": 0, "name": "thumb", "ref": reference.from_photo(media)}
        square = paint.path(1, 0, 1)
        square.parent.mkdir(parents=True, exist_ok=True)
        square.write_bytes(b"map")
        make.put(self.trip, make.PAGE, lambda out: out.write_text("page") and None, "")
        self.ids |= {"z": 1, "x": 0, "y": 1, "what": make.PAGE}
        access.turn_on()
        token = {"Authorization": f"Bearer {load(access.FILE)['token']}"}
        self.headers = {NOBODY: {}, GUEST: {"X-Invite": get(Source.PHONE).invite(self.trip)}, FRIEND: {}, OWNER_: {}, ASSISTANT: token, TRUSTED: token}
        # Whatever they'd do on this computer or ask of another, they don't do it here.
        for what, how in (("media.system.choose", {"return_value": ""}), ("media.system.reveal", {}), ("media.system.open_page", {}), ("media.system.certify", {"return_value": ("", "")}), ("media.system.local_name", {"return_value": "test-mac.local"}), ("media.importer.cards", {"return_value": []}), ("media.system.externals", {"return_value": []}),
                          ("media.helper.run", {"side_effect": UserError("Not in this test")}), ("urllib.request.OpenerDirector.open", {"side_effect": AssertionError("Asked another computer")})):
            p = mock.patch(what, **how)
            p.start()
            self.addCleanup(p.stop)

    def address(self, route):
        for key, value in self.ids.items():
            for form in ("int", "slug"):
                route = route.replace(f"<{form}:{key}>", str(value))
        self.assertNotIn("<", route, "Say in setUp what to put there")
        return f"/{route}"

    def let_in(self, who, method, address):
        """Whether an address does anything for this visitor. What it would change is put back."""
        with transaction.atomic():
            self.client.cookies.clear()
            if who in (FRIEND, OWNER_):
                self.sign_in(self.friend if who == FRIEND else self.owner)
            Assistant.objects.update(may_change=who == TRUSTED)
            sent = {} if method == "GET" else {"data": "{}", "content_type": "application/octet-stream" if method == "PUT" else "application/json"}
            r = getattr(self.client, method.lower())(f"{address}?since=0&at=0", headers=self.headers[who], **sent)
            said = b"".join(r.streaming_content) if r.streaming else r.content
            transaction.set_rollback(True)
        self.assertLess(r.status_code, 500, (who, method, address))
        return r.status_code not in (401, 403, 404, 405) and not any(no in said for no in NO)

    def test_every_address_says_who_may_use_it(self):
        self.assertEqual({str(p.pattern) for p in urlpatterns}, ADDRESSES.keys())

    def test_nobody_else_gets_in(self):
        for route, methods in ADDRESSES.items():
            for method in METHODS:
                with self.subTest(route, method=method):
                    self.assertEqual({who for who in VISITORS if self.let_in(who, method, self.address(route))}, methods.get(method, set()))

    def test_a_code_to_send_opens_only_its_own_trip(self):
        self.trip.pk = None
        self.trip.name = "Another"
        self.trip.save()
        self.assertFalse(self.let_in(GUEST, "POST", f"/api/trips/{self.trip.id}/send"))

    @override_settings(ALLOWED_HOSTS=["127.0.0.1"])
    def test_other_names_for_this_computer_are_refused(self):
        """A page elsewhere can give this computer a name of its own, and then it counts as the same site."""
        self.sign_in()
        self.assertEqual([self.client.get("/api/me", headers={"host": h}).status_code for h in ("127.0.0.1", "elsewhere.example")], [200, 400])
