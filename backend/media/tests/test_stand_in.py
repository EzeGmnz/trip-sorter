"""What the browser tests' stand-in for the backend (`frontend/e2e/mac.ts`) is compared with. `frontend/tests/mac.test.ts` asks it the same as this asks the
real one, so a test in a browser never passes because of an answer that the app can't give."""
import json
import os
import random
from pathlib import Path

from media import finish, tell
from media.models import Face, Group, Rescue, Trip, Vote

from .base import SorterTest, quiet

ANSWERS = Path(__file__).with_name("answers.json")
CHOICES = (*Vote.CHOICES, None)


def shape(v):
    """What kind of answer it is, without what's in it. Lists have one of what's in them, and so do the ones that go by number."""
    if isinstance(v, dict):
        if v and all(k.isdigit() for k in v):
            return {"*": merged([shape(x) for x in v.values()])}
        return {k: shape(x) for k, x in sorted(v.items())}
    if isinstance(v, list):
        return [merged([shape(x) for x in v])] if v else []
    return None if v is None else "boolean" if isinstance(v, bool) else "number" if isinstance(v, (int, float)) else "string"


def merged(shapes):
    """One for all of them. Where one has nothing, another may say what it can be."""
    first = next((s for s in shapes if s not in (None, [], {})), shapes[0])
    if isinstance(first, dict):
        # Nobody voted on this one, which says nothing about how votes look.
        rest = [s for s in shapes if isinstance(s, dict) and s] or [{}]
        # What only some have ends in a question mark.
        return {k if all(k in s for s in rest) else f"{k}?": merged([s[k] for s in rest if k in s]) for k in sorted({k for s in rest for k in s})}
    # As in a list that says several things about one photo.
    return "any" if isinstance(first, str) and any(isinstance(s, str) and s != first for s in shapes) else first


class StandInTest(SorterTest):
    def setUp(self):
        super().setUp()
        self.photos(6)
        self.bring_in()
        self.ids = list(self.trip.media.order_by("taken_at").values_list("id", flat=True))

    def ask(self, person, path, data=None, method="post"):
        self.sign_in(person)
        r = self.client.get(f"/api/{path}") if data is None else self.post(f"/api/{path}", data, method)
        return json.loads(r.content)

    def choices(self, mode):
        """Two people who choose, change their mind and undo, each by what they last saw. That's not always what there is by then."""
        rng, steps, seen, knew, made = random.Random(f"{mode} 2"), [], {}, {}, {self.owner: [], self.friend: []}
        if mode == Trip.SPLIT:
            self.post_mode(mode)
        for n in range(120):
            who, at = rng.choice((self.owner, self.friend)), rng.randrange(4)
            i, own = self.ids[at], Vote.objects.filter(person=who, media=self.ids[at]).values_list("choice", flat=True).first()
            before = seen.get((who, i))
            if made[who] and rng.random() < .3:
                i, choice, previous, tag, back = made[who].pop()
                at = self.ids.index(i)
                change = {"choice": previous, "seen": [tag], "undo": True, **({"tag": back["tag"]} if back else {}), **({"from": None} if choice is None else {})}
            else:
                tag = f"t{n}"
                change = {"choice": rng.choice(CHOICES), "tag": tag, **({"seen": [before["tag"]]} if before and rng.random() < .6 else {})}
                made[who].append((i, change["choice"], own, tag, before))
            if rng.random() < .4:
                # From a phone that was away, and that only knows what it last heard.
                change["saw"] = knew.get((who, i), {"choice": None, "tag": ""})
            answer = self.ask(who, f"media/{i}/vote", change)
            if rng.random() < .8:
                knew[who, i] = {"choice": answer["votes"].get(str(who.id)), "tag": answer["mine"], "rescued": who == self.owner and Rescue.objects.filter(media=i).exists()}
                for p in (self.owner, self.friend) if rng.random() < .5 else (who,):
                    seen[p, i] = answer.get("split", {}).get("decided")
            steps.append({"person": 1 if who == self.owner else 2, "photo": at + 1, "change": change, "answer": self.plain(answer), "rescued": Rescue.objects.filter(media=i).exists()})
        return steps

    def post_mode(self, mode):
        self.ask(self.owner, f"trips/{self.trip.id}/mode", {"mode": mode})

    def plain(self, answer):
        """With the numbers that the stand-in has for these people."""
        number = {str(self.owner.id): 1, str(self.friend.id): 2}
        out = {**answer, "votes": {number[p]: c for p, c in answer["votes"].items()}}
        if split := answer.get("split"):
            decided = split["decided"]
            out["split"] = {**split, "decided": decided and {**decided, "by": number[str(decided["by"])]}}
        return out

    def answers(self):
        """Every kind of answer that the pages ask for, from a trip that has something of everything."""
        t = f"trips/{self.trip.id}"
        a, b, c, *_ = self.ids
        out = {"votes": self.ask(self.owner, "votes", {"votes": [{"id": i, "choice": x, "tag": f"v{i}"} for i, x in zip(self.ids, ("album", "share", "reject", "maybe"))]})}
        group = Group.objects.create(trip=self.trip)
        self.trip.media.filter(id__in=(a, b)).update(group=group)
        out["settle"] = self.ask(self.owner, f"{t}/groups/{group.id}", {"keep": [a], "choice": "album"})
        self.ask(self.owner, f"{t}/groups/{group.id}", {"undo": out["settle"]["undo"]})
        out["put"] = self.ask(self.owner, f"{t}/collections", {"action": "put", "name": "Tiles", "media": [a]})
        self.ask(self.owner, f"{t}/parts", {"action": "put", "part": 0, "name": "Sintra", "media": [a, b]})
        Face.objects.create(media=self.trip.media.get(id=a), box=[.2, .2, .4, .4], vector=b"", who=self.trip.lookalikes.create(name="Maria"))
        tell.say(self.trip, [{"file": "a.jpg", "problem": "It stays"}])
        out["division"] = self.ask(self.owner, f"{t}/finish")
        finish.finish(self.trip, quiet)
        out["reference"] = self.ask(self.owner, "references", {"media": a})
        self.ask(self.owner, f"{t}/share", {"action": "match", "where": "feed", "seen": 0, "match": {"ref": out["reference"]["ref"], "strength": 80, "glow": 20, "grain": 10}})
        self.ask(self.owner, f"{t}/share", {"action": "leave", "where": "feed", "seen": 1, "id": b, "out": True})
        for name, path in {"references": "references", "me": "me", "people": "people", "trips": "trips", "trip": t, "media": f"{t}/media", "mode": f"{t}/mode", "who": f"{t}/who", "parts": f"{t}/parts", "clocks": f"{t}/clocks", "search": f"{t}/search",
                           "looks": "looks", "share": f"{t}/share", "space": f"{t}/space", "instagram": f"{t}/instagram", "google": "google", "sources": "sources", "divided": f"{t}/finish",
                           "journey": f"{t}/journey", "assistant": "assistant", "https": "https", "size": f"{t}/size"}.items():
            out[name] = self.ask(self.owner, path)
        # Not there everywhere, like in a container.
        out["assistant"].pop("setup")
        since = Trip.objects.get(id=self.trip.id).revision
        out["changes"] = self.ask(self.owner, f"{t}/changes?since={since}")
        out["vote"] = self.ask(self.owner, f"media/{c}/vote", {"choice": "maybe", "tag": "last"})
        out["changed"] = self.ask(self.owner, f"{t}/changes?since={since}")
        out["turned"] = self.ask(self.owner, "media/rotate", {"ids": [a], "turns": 1})
        out["notices"] = self.ask(self.owner, f"{t}/notices", {"seen": []})
        out["undo"] = self.ask(self.owner, f"{t}/undo", {})
        self.post_mode(Trip.SPLIT)
        out["split"] = self.ask(self.owner, f"{t}/media")
        return {name: shape(answer) for name, answer in sorted(out.items())}

    def for_the_friend(self):
        """What only the owner knows, as someone else hears it."""
        self.post_mode(Trip.EVERYONE)
        finish.finish(self.trip, quiet)
        trip, media = self.ask(self.friend, f"trips/{self.trip.id}"), self.ask(self.friend, f"trips/{self.trip.id}/media")["media"]
        return {"trip": {k: trip[k] for k in ("look", "share_changed", "notices", "shares_folder")}, "photo": {k: media[0][k] for k in ("look", "made", "rescued", "votes")}}

    def test_the_answers_the_stand_in_is_compared_with(self):
        """After changing an answer on purpose: run this with STAND_IN=1, which writes the file again, and make the stand-in follow."""
        found = {}
        for mode in (Trip.EVERYONE, Trip.SPLIT):
            found[mode] = self.choices(mode)
            Vote.objects.all().delete()
            self.post_mode(Trip.EVERYONE)
        found["answers"] = self.answers()
        found["friend"] = self.for_the_friend()
        found = json.loads(json.dumps(found))
        if os.environ.get("STAND_IN"):
            # One choice on each line.
            ANSWERS.write_text("{" + ",\n".join(f'"{k}": ' + ("[\n" + ",\n".join(map(json.dumps, v)) + "\n]" if isinstance(v, list) else json.dumps(v)) for k, v in found.items()) + "}\n")
        self.assertEqual(json.loads(ANSWERS.read_text()), found)
