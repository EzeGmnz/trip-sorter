import { describe, expect, it } from "vitest";
import type { MediaList } from "@/lib/api";
import { whyNot } from "@/lib/missed";
import { filesOf, forPhone } from "@/lib/take";
import { make } from "./make";

describe("what goes along", () => {
  it("is one picture of each, and the clip only if asked for", () => {
    const [photo, video, broken] = [make(1, { v: 3 }), make(2, { kind: "video" }), make(3, { error: "Damaged" })];
    expect([photo, video, broken].map((m) => filesOf(m, false).length)).toEqual([1, 1, 0]);
    expect(filesOf(photo, true)).toEqual(["/files/1/phone?v=3"]);
    expect(filesOf(video, true)[1]).toMatch(/^\/files\/2\/play/);
  });

  it("has nobody else's votes, except for the owner", () => {
    const list = { media: [make(1, { votes: { 1: "album", 2: "reject" } }), make(1, { votes: { 1: "share" } })] } as unknown as MediaList;
    expect(forPhone(list, 2, false).media.map((m) => m.votes)).toEqual([{ 2: "reject" }, {}]);
    expect(forPhone(list, 1, true)).toBe(list);
  });
});

describe("why a choice wasn't taken", () => {
  it("says what stands instead", () => {
    expect(whyNot({ gone: true }, 1)).toBe("it isn't in the trip anymore");
    expect(whyNot({ newer: "share" }, 1)).toBe("you chose Share on another device");
    expect(whyNot({ newer: null }, 1)).toBe("you cleared your choice on another device");
    expect(whyNot({ decided: { choice: "reject", by: 1, tag: "a" } }, 1)).toBe("you chose No on another device");
    expect(whyNot({ decided: { choice: "reject", by: 2, tag: "a" } }, 1)).toMatch(/ chose No$/);
  });
});
