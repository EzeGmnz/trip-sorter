import { describe, expect, it } from "vitest";
import type { Look, Takes } from "@/lib/api";
import { developing, lookInWords, tryUrl, whatsLost, whyNot } from "@/lib/looks";
import { make } from "./make";

const look = (takes: Takes): Look => ({ id: 3, key: "abc", name: "Haze", file: "Haze.cube", takes, said: "", size: "33 points, 3D", trips: 0, photos: 0 });
const [photo, log, log2, video] = [make(1), make(2, { kind: "video", log: "apple" }), make(3, { kind: "video", log: "apple2" }), make(4, { kind: "video" })];

describe("where a look can go", () => {
  it("puts looks for normal pictures on everything", () => {
    for (const takes of ["rec709", "srgb"] as const) for (const item of [photo, log, log2, video]) expect(whyNot(look(takes), item)).toBe("");
  });

  it("puts one for Apple Log only on that, and says why", () => {
    expect([photo, log, log2, video].map((m) => whyNot(look("applelog"), m))).toEqual([expect.stringContaining("this is a photo"), "", expect.stringContaining("Apple Log 2"), expect.stringContaining("this one isn't")]);
  });

  it("puts Lightroom presets only on RAW photos from a Nikon", () => {
    const [nef, clip] = [make(5, { file: "DSC_1.NEF" }), make(6, { kind: "video", file: "a.nef" })];
    for (const takes of ["adobe", "adobelens"] as const) expect([nef, photo, clip].map((m) => whyNot(look(takes), m))).toEqual(["", expect.stringContaining("RAW photos from a Nikon"), expect.stringContaining("this is a video")]);
  });

  it("never uses one nobody explained", () => {
    expect(whyNot(look(""), photo)).toContain("Say what");
    expect(whyNot(look("other"), log)).toContain("can't give it");
  });
});

it("asks for another picture when the photo, the file or what it's made for changes", () => {
  const urls = [tryUrl(photo, look("rec709")), tryUrl(photo, look("srgb")), tryUrl({ ...photo, v: 2 }, look("srgb")), tryUrl(photo, { ...look("srgb"), key: "def" }), tryUrl(photo, null), tryUrl(photo, null, "small"), tryUrl(photo, null, "whole")];
  expect(new Set(urls).size).toBe(urls.length);
});

it("says what copies with a look don't have", () => {
  expect(whatsLost([photo])).toBe("Photos with a look are JPEGs, without HDR, motion or a Live Photo's video.");
  expect(whatsLost([photo, video])).toContain("Videos with a look are encoded again");
});

it("says how long Photoshop needs", () => {
  expect([1, 15, 200].map(developing)).toEqual(["about a minute", "about a minute", "about 14 minutes"]);
});

it("names a look that does something", () => {
  expect(lookInWords([look("rec709")], { id: 3, strength: 70 })).toBe("Haze, 70%");
  expect(lookInWords([look("rec709")], { id: 3, strength: 0 })).toBe("");
  expect(lookInWords(undefined, { id: 3, strength: 70 })).toBe("");
});
