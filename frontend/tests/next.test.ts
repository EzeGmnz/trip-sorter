import { describe, expect, it } from "vitest";
import { countChoices } from "@/lib/media";
import { nextSteps, stateOf } from "@/lib/next";
import type { Trip } from "@/lib/api";
import { make } from "./make";

const me = 1;
const counts = (...votes: (string | null)[]) => countChoices(votes.map((v, i) => make(i + 1, v ? { votes: { [me]: v as "album" } } : {})), me);
const trip = (finished = false, album_verified = false) => ({ finished, album_verified });
const first = (state: Partial<Parameters<typeof nextSteps>[0]>) => {
  const { href, label, left } = nextSteps({ counts: counts("album", "share", "reject"), sets: 0, unsure: 0, changed: 0, owner: true, trip: trip(), ...state })[0];
  return [href, label, left];
};

describe("the next step of a trip", () => {
  it("is to sort until everything has a choice", () => {
    expect(first({ counts: counts(null, null), sets: 2, unsure: 1 })).toEqual(["sort", "Start sorting", "2 left"]);
    expect(first({ counts: counts("album", null), sets: 2 })).toEqual(["sort", "Keep sorting", "1 left"]);
  });

  it("then goes on in order, and never stays at looking back while there's more to do", () => {
    expect(first({ sets: 2, unsure: 1 })).toEqual(["duplicates", "Choose between similar shots", "2 sets"]);
    expect(first({ unsure: 1 })).toEqual(["compare", "Compare the not sure ones", "1"]);
    expect(first({})).toEqual(["finish", "Finish the trip", "2 to keep"]);
    expect(first({ trip: trip(true), changed: 3 })).toEqual(["finish", "Update the folders", "3 changed"]);
    expect(first({ trip: { ...trip(true, true), share_changed: true } })).toEqual(["finish", "Update the folders", undefined]);
    expect(first({ trip: trip(true) })).toEqual(["finish", "Upload to Google Photos", undefined]);
    expect(first({ trip: trip(true, true) })).toEqual(["sort?choice=all", "Look through your choices", "3"]);
  });

  it("never offers someone else what only the owner can do", () => {
    for (const state of [trip(), trip(true), { ...trip(true), share_changed: true }]) expect(first({ owner: false, changed: 3, trip: state })[0]).toBe("sort?choice=all");
    expect(first({ owner: false, sets: 1, trip: trip(true) })[0]).toBe("duplicates");
    // The trip isn't here yet.
    expect(first({ trip: undefined })[0]).toBe("sort?choice=all");
  });

  it("puts the upload before what was left open on purpose when finishing", () => {
    const steps = nextSteps({ counts: counts("album"), sets: 2, unsure: 1, changed: 0, owner: true, trip: trip(true) });
    expect(steps.map((s) => s.href)).toEqual(["finish", "duplicates", "compare", "sort?choice=all"]);
  });

  it("only offers the owner what only the owner can do", () => {
    const steps = nextSteps({ counts: counts("album"), sets: 0, unsure: 0, changed: 2, owner: false, trip: trip(true) });
    expect(steps.map((s) => s.href)).toEqual(["sort?choice=all"]);
  });
});

it("knows where a trip stands from what a page has", () => {
  const whole = { finished: true, album_verified: false, sources: [{ id: 1, kind: "card", label: "", managed: true, count: 0, problems: [] }] } as unknown as Trip;
  const album = { [me]: "album" } as const;
  const items = [
    make(1, { group: 1, votes: album }),
    make(2, { group: 1 }),
    make(3, { group: 2, votes: album }),
    make(4, { group: 2, votes: { [me]: "reject" } }),
    make(5, { votes: { [me]: "maybe" } }),
    make(6, { votes: album, made: ["reject", 1, null, ""] }),
    make(7, { votes: album, made: ["reject", 1, null, ""], error: "Damaged" }),
  ];
  const state = (changes = {}) => stateOf({ items, groups: { 1: false, 2: false }, me, owner: true, split: false, trip: whole, ...changes });
  expect(state()).toMatchObject({ sets: 1, unsure: 1, changed: 1, owner: true });
  expect(state({ trip: undefined }).changed).toBe(0);
  expect(state({ owner: false }).changed).toBe(0);
  // In a split deck only the owner is asked about those that two people weren't sure of.
  const split = [make(1, { decided: null, stuck: true }), make(2, { decided: null, stuck: false, votes: { [me]: "maybe" } }), make(3, { decided: null, stuck: true, error: "Damaged" })];
  expect([true, false].map((owner) => state({ items: split, split: true, owner }).unsure)).toEqual([1, 0]);
});
