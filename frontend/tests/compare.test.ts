import { describe, expect, it } from "vitest";
import { makePairs, settle } from "@/lib/compare";
import { make } from "./make";

describe("compare round", () => {
  it("pairs neighbors and leaves an odd one on its own", () => {
    expect(makePairs([1, 2, 3, 4, 5].map((id) => make(id)))).toEqual([[1, 2], [3, 4], [5]]);
    expect(makePairs([])).toEqual([]);
  });

  it("lets similar shots meet, even when that leaves another photo for later", () => {
    const similar = (id: number) => make(id, { group: 7 });
    expect(makePairs([make(1), similar(2), similar(3), make(4)])).toEqual([[1, 4], [2, 3]]);
    expect(makePairs([similar(1), similar(2), similar(3), make(4), make(5)])).toEqual([[1, 2], [3, 4], [5]]);
  });

  it("puts winners in the album and rejects losers", () => {
    expect(settle([1, 2], "first")).toEqual([{ id: 1, choice: "album" }, { id: 2, choice: "reject" }]);
    expect(settle([1, 2], "second")).toEqual([{ id: 1, choice: "reject" }, { id: 2, choice: "album" }]);
    expect(settle([1, 2], "both").map((v) => v.choice)).toEqual(["album", "album"]);
    expect(settle([1, 2], "neither").map((v) => v.choice)).toEqual(["reject", "reject"]);
  });

  it("settles one on its own", () => {
    expect(settle([5], "first")).toEqual([{ id: 5, choice: "album" }]);
    expect(settle([5], "neither")).toEqual([{ id: 5, choice: "reject" }]);
  });
});
