import { expect, it } from "vitest";
import { pictureOf } from "@/lib/picture";
import { Preloader } from "@/lib/preload";
import { make } from "./make";

function setup() {
  const images: { src: string; srcset?: string; onload?: () => void; onerror?: () => void; removeAttribute: () => void; decode: () => Promise<void> }[] = [];
  const loader = new Preloader(() => {
    const image = { src: "", removeAttribute: () => {}, decode: async () => {} };
    images.push(image);
    return image as unknown as HTMLImageElement;
  });
  return { loader, asked: () => images.map((i) => i.src), done: (n: number) => images[n].onload?.(), fail: (n: number) => images[n].onerror?.() };
}
const small = (src: string) => ({ source: { src } });
const large = (src: string) => ({ source: { src }, large: true });

it("loads the next photo before any after it", () => {
  const { loader, asked, done, fail } = setup();
  loader.want([small("t1"), large("v1"), small("t2"), large("v2"), large("v3")]);
  expect(asked()).toEqual(["t1", "v1", "t2"]);
  done(0);
  expect(asked()).toHaveLength(3);
  done(1);
  expect(asked()).toEqual(["t1", "v1", "t2", "v2"]);
  fail(3);
  expect(asked().at(-1)).toBe("v3");
});

it("stops what's no longer needed, and keeps the last one for undo", () => {
  const { loader, asked, done } = setup();
  loader.want([large("v1"), small("t2"), small("t3")]);
  done(0);
  loader.want([large("v9")], ["v1"]);
  // The two that were on their way were stopped.
  expect(asked()).toEqual(["v1", "", "", "v9"]);
  loader.want([large("v1"), large("v9")]);
  expect(asked()).toHaveLength(4);
});

it("offers phones a smaller picture, with the version in both addresses", () => {
  const { src, srcSet, sizes } = pictureOf(make(7, { v: 3, w: 4000, h: 6000 }));
  expect(src).toBe("/files/7/view?v=3");
  expect(srcSet).toBe("/files/7/phone?v=3 960w, /files/7/view?v=3 1365w");
  expect(sizes).toContain("(max-width: 760px)");
  expect(pictureOf(make(7, { w: 1000, h: 800 })).srcSet).toBeUndefined();
  expect(pictureOf(make(7, { kind: "video" }))).toEqual({ src: "/files/7/frame2?v=1" });
});
