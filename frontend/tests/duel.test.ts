import { describe, expect, it } from "vitest";
import type { Outcome } from "@/lib/compare";
import { arrange, describeResult, isOver, keptIn, mark, play, startDuel, type Duel } from "@/lib/duel";

const ids = (n: number) => Array.from({ length: n }, (_, i) => i + 1);
const run = (n: number, ...outcomes: Outcome[]) => outcomes.reduce(play, startDuel(ids(n)));
const pairs = (n: number, ...outcomes: Outcome[]) => {
  const seen: Duel["pair"][] = [];
  outcomes.reduce(
    (d, o) => {
      seen.push(d.pair);
      return play(d, o);
    },
    startDuel(ids(n)),
  );
  return seen;
};

describe("comparing two at a time", () => {
  it("settles two shots with one pick", () => {
    for (const [outcome, kept] of [
      ["first", [1]],
      ["second", [2]],
      ["both", [1, 2]],
      ["neither", []],
    ] as const) {
      const d = run(2, outcome);
      expect([isOver(d), keptIn(d)]).toEqual([true, kept]);
    }
  });

  it("lets the winner stay where it is and meet the next shot", () => {
    expect(pairs(4, "first", "second", "second")).toEqual([
      [1, 2],
      [1, 3],
      [4, 3],
    ]);
    expect(keptIn(run(4, "first", "second", "second"))).toEqual([3]);
  });

  it("keeps both and goes on with the later one", () => {
    expect(pairs(3, "both", "second")).toEqual([
      [1, 2],
      [3, 2],
    ]);
    expect(keptIn(run(3, "both", "second"))).toEqual([1, 2]);
  });

  it("brings two new shots after rejecting both, or the last one alone", () => {
    expect(pairs(5, "neither", "neither", "first")).toEqual([
      [1, 2],
      [3, 4],
      [5, null],
    ]);
    expect(keptIn(run(5, "neither", "neither", "first"))).toEqual([5]);
    expect(keptIn(run(3, "neither", "neither"))).toEqual([]);
  });

  it("gets through thirteen shots, each seen and each with a mark", () => {
    let d = startDuel(ids(13));
    const seen = new Set<number>();
    for (let i = 0; !isOver(d); i++) {
      d.pair.forEach((id) => id !== null && seen.add(id));
      expect(i).toBeLessThan(13);
      d = play(d, (["first", "both", "second", "neither"] as const)[i % 4]);
    }
    expect(seen.size).toBe(13);
    expect(Object.keys(d.marks)).toHaveLength(13);
  });

  it("starts at the result when every shot already has a mark, and lets any of them change", () => {
    const d = startDuel([1, 2], { 1: true, 2: false });
    expect(isOver(d)).toBe(true);
    expect(keptIn(mark(d, 2, true))).toEqual([1, 2]);
    expect(startDuel([1, 2], { 1: true }).pair).toEqual([1, 2]);
    expect(startDuel([7]).pair).toEqual([7, null]);
    expect(isOver(startDuel([]))).toBe(true);
  });

  it("says what saving would do", () => {
    expect([describeResult(2, 3), describeResult(2, 0), describeResult(0, 3)]).toEqual(["Keep 2, reject 3", "Keep all 2", "Reject all 3"]);
  });
});

describe("placing two photos", () => {
  const wide = { w: 6000, h: 4000 };
  const tall = { w: 4000, h: 6000 };

  it("puts them the way that makes them larger", () => {
    const phone = { w: 390, h: 560 };
    const turned = { w: 640, h: 320 };
    expect(arrange([wide, wide], phone, 60)).toBe("column");
    expect(arrange([tall, tall], phone, 60)).toBe("row");
    expect(arrange([wide, wide], turned, 60)).toBe("row");
    expect(arrange([tall, tall], turned, 60)).toBe("row");
  });
});
