import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import type { Item, Mode, SavedVote } from "@/lib/api";
import { choosing, undoing, untouched, withChange, type Change } from "@/lib/media";
import { Mac } from "../e2e/mac";

/** What kind of answer it is: `test_stand_in.py` says how it's written. */
type Shape = null | string | Shape[] | { [key: string]: Shape };
type Step = { person: number; photo: number; change: Change; answer: SavedVote; /** Whether it can't go to the Trash, because someone else kept it. */ rescued: boolean };
/** What the real backend answers to the same questions. */
const real = JSON.parse(readFileSync(new URL("../../backend/media/tests/answers.json", import.meta.url), "utf8")) as Record<Mode, Step[]> & { answers: Record<string, Shape>; friend: Record<"trip" | "photo", object> };

const ask = (mac: Mac, path: string, body?: object, method = body ? "POST" : "GET") => {
  const [address, query] = path.split("?");
  const answer = mac["answer"](address, method, structuredClone(body ?? {}) as Record<string, unknown>, new URLSearchParams(query));
  if (typeof answer === "string") throw new Error(`${path}: ${answer}`);
  // As it arrives in the page.
  return JSON.parse(JSON.stringify(answer));
};

/** Where an answer isn't what the real one is like. Nothing says nothing about what it could have been. */
function differences(wanted: Shape, got: unknown, at: string): string[] {
  if (wanted === null || got === null || wanted === "any") return [];
  if (Array.isArray(wanted)) return !Array.isArray(got) ? [`${at} should be a list`] : wanted.length ? got.flatMap((g) => differences(wanted[0], g, `${at}[]`)) : [];
  if (typeof wanted === "string") return typeof got === wanted ? [] : [`${at} should be a ${wanted}`];
  if (typeof got !== "object" || Array.isArray(got)) return [`${at} should be an object`];
  const there = got as Record<string, unknown>;
  if ("*" in wanted) return Object.entries(there).flatMap(([k, v]) => (/^\d+$/.test(k) ? differences(wanted["*"], v, `${at}.*`) : [`${at}.${k} should be a number`]));
  const known = Object.entries(wanted).map(([k, v]) => [k.replace("?", ""), v, k.endsWith("?")] as const);
  return [
    ...known.flatMap(([k, v, optional]) => (k in there ? differences(v, there[k], `${at}.${k}`) : optional ? [] : [`${at}.${k} is missing`])),
    ...Object.keys(there).flatMap((k) => (known.some(([name]) => name === k) ? [] : [`${at}.${k} isn't in the real one`])),
  ];
}

describe("the browser tests' stand-in, compared with the real backend", () => {
  for (const mode of ["everyone", "split"] as const)
    it(`saves choices by the same rules (${mode})`, () => {
      const mac = new Mac(4);
      if (mode === "split") mac.split();
      real[mode].forEach(({ person, photo, change, answer, rescued }, n) => {
        mac.me = mac.people[person - 1];
        expect([n, ask(mac, `media/${photo}/vote`, change), !!mac.items[photo - 1].rescued]).toEqual([n, answer, rescued]);
      });
    });

  it("answers everything in the same form", () => {
    const mac = new Mac();
    const got: Record<string, unknown> = {};
    got.votes = ask(mac, "votes", { votes: (["album", "share", "reject", "maybe"] as const).map((choice, i) => ({ id: i + 1, choice, tag: `v${i}` })) });
    for (const id of [1, 2]) mac.change(id, { group: 5 });
    mac.groups = { 5: false };
    got.settle = ask(mac, "trips/1/groups/5", { keep: [1], choice: "album" });
    got.put = ask(mac, "trips/1/collections", { action: "put", name: "Tiles", media: [1] });
    ask(mac, "trips/1/parts", { action: "put", part: 0, name: "Sintra", media: [1, 2] });
    mac.found = [{ id: 1, name: "Maria", of: [1] }];
    mac.notices = [{ id: 1, file: "a.jpg", problem: "It stays" }];
    got.division = ask(mac, "trips/1/finish");
    ask(mac, "trips/1/finish", {});
    got.reference = ask(mac, "references", { media: 1 });
    ask(mac, "trips/1/share", { action: "match", where: "feed", seen: 0, match: { ref: (got.reference as { ref: string }).ref, strength: 80, glow: 20, grain: 10 } });
    ask(mac, "trips/1/share", { action: "leave", where: "feed", seen: 1, id: 2, out: true });
    for (const [name, path] of Object.entries({ references: "references", me: "me", people: "people", trips: "trips", trip: "trips/1", media: "trips/1/media", mode: "trips/1/mode", who: "trips/1/who", parts: "trips/1/parts", clocks: "trips/1/clocks", search: "trips/1/search", looks: "looks", share: "trips/1/share", space: "trips/1/space", instagram: "trips/1/instagram", google: "google", sources: "sources", divided: "trips/1/finish", journey: "trips/1/journey", assistant: "assistant", https: "https", size: "trips/1/size" })) got[name] = ask(mac, path);
    delete (got.assistant as { setup?: object }).setup;
    const since = mac.revision;
    got.changes = ask(mac, `trips/1/changes?since=${since}`);
    got.vote = ask(mac, "media/3/vote", { choice: "maybe", tag: "last" });
    got.changed = ask(mac, `trips/1/changes?since=${since}`);
    got.turned = ask(mac, "media/rotate", { ids: [1], turns: 1 });
    got.notices = ask(mac, "trips/1/notices", { seen: [] });
    got.undo = ask(mac, "trips/1/undo", {});
    mac.split();
    got.split = ask(mac, "trips/1/media");
    expect(Object.keys(got).sort()).toEqual(Object.keys(real.answers).sort());
    expect(Object.entries(real.answers).flatMap(([name, wanted]) => differences(wanted, got[name], name))).toEqual([]);
  });

  it("makes the folders from what was decided", () => {
    const mac = new Mac(5);
    mac.split();
    mac.sources = [mac.sources[0], { ...mac.sources[0], id: 2, managed: false }];
    mac.change(5, { source: 2 });
    (["album", "reject", "share", null, "reject"] as const).forEach((choice, i) => choice && mac.decide(i + 1, 2, choice));
    ask(mac, "trips/1/finish", {});
    // As in `outcome` in finish.py: a linked photo is never moved to Rejects.
    expect(mac.items.map((m) => m.made?.[0])).toEqual(["album", "reject", "share", "", ""]);
  });

  it("keeps from others what only the owner knows", () => {
    const mac = new Mac();
    mac.notices = [{ id: 1, file: "a.jpg", problem: "It stays" }];
    mac.sharesFolder = ["LISBON"];
    ask(mac, "media/1/vote", { choice: "album", tag: "a" });
    ask(mac, "trips/1/finish", {});
    mac.shareChanged = true;
    mac.change(1, { rescued: true });
    mac.me = mac.people[1];
    expect(ask(mac, "trips/1")).toMatchObject(real.friend.trip);
    expect(ask(mac, "trips/1/media").media[0]).toMatchObject(real.friend.photo);
  });
});

describe("what a page shows before the Mac answers", () => {
  for (const mode of ["everyone", "split"] as const)
    it(`is what the Mac then decides (${mode})`, () => {
      const items = new Mac(4).items.map((m): Item => (mode === "split" ? { ...m, decided: null, stuck: false } : m));
      const before = new Map<string, Item["decided"]>();
      const called = new Map<string, string>();
      for (const { person, photo, change, answer, rescued } of real[mode]) {
        const now = items[photo - 1];
        if (change.undo) change.back = before.get(change.seen![0]);
        else before.set(change.tag!, now.decided);
        // Undoing something that never counted, or without having seen the latest: what's left then only the Mac can tell.
        const late = !!change.saw && (change.saw.choice !== (now.votes[person] ?? null) || change.saw.tag !== (called.get(`${person} ${photo}`) ?? ""));
        called.set(`${person} ${photo}`, answer.mine);
        const unknown = late || (change.undo && (change.back?.tag !== (change.tag ?? undefined) || (!now.decided && answer.split?.kept)));
        if (!unknown) {
          // Only the owner hears that someone else kept it, and for an undo or a choice that came too late not before the Mac says so.
          const mine = person === 1 && !change.undo && !change.saw && !answer.split?.kept;
          const shown = withChange(now, person, change, person === 1);
          expect([change, shown.decided, shown.votes[person], shown.stuck, mine && !!shown.rescued]).toEqual([change, answer.split?.decided, answer.votes[person], answer.split?.stuck ?? now.stuck, mine && rescued]);
        }
        items[photo - 1] = { ...now, votes: answer.votes, rescued, ...(answer.split && { decided: answer.split.decided, stuck: answer.split.stuck }) };
      }
    });

  it("takes back a change on purpose, and only that", () => {
    const mac = new Mac(2);
    mac.split();
    mac.decide(1, 2, "reject");
    const list = () => ask(mac, "trips/1/media").media as Item[];
    const before = list();
    const { step, change } = choosing(before[0], 1, "album", before[0].decided!.tag);
    ask(mac, "media/1/vote", change);
    expect(list()[0].decided).toMatchObject({ by: 1, choice: "album" });
    expect(untouched(list()[0], step)).toBe(true);
    ask(mac, "media/1/vote", undoing(step));
    expect(list()).toEqual(before);
    // Choosing without having seen what's there never replaces it, and undoing that leaves it alone too.
    const late = choosing(before[1], 1, "album");
    mac.decide(2, 2, "reject");
    const theirs = list()[1].decided;
    expect(ask(mac, "media/2/vote", late.change).split).toMatchObject({ kept: true, decided: theirs });
    expect(untouched(list()[1], late.step)).toBe(false);
    ask(mac, "media/2/vote", undoing(late.step));
    expect(list()[1]).toMatchObject({ decided: theirs, votes: { 2: "reject" } });
  });
});
