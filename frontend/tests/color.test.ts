import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { contrast, ENOUGH, INK, rgbOf, tickOf, tonesOf, toneStyle, WHITE, type Color } from "@/lib/color";

const css = readFileSync("app/globals.css", "utf8");
const token = (name: string) => css.match(new RegExp(`--${name}: (#[0-9a-f]{6});`))![1];
const read = (hex: string) => [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16)) as [number, number, number];

/** Every hue, from gray to stronger than any screen can show, dark and light. */
const every = [0, 0.5, 1].flatMap((l) => [0, 0.004, 0.02, 0.08, 0.2, 0.4].flatMap((c) => Array.from({ length: 72 }, (_, i): Color => [l, c, i * 5])));

describe("text on a color taken from a photo", () => {
  it("can be read, whatever the photo", () => {
    for (const color of every) {
      const { muted, soft, ...surfaces } = tonesOf(color);
      for (const [name, surface] of Object.entries(surfaces)) {
        expect(contrast(WHITE, surface), `white on ${name} of ${color}`).toBeGreaterThanOrEqual(ENOUGH);
        expect(contrast(muted, surface), `muted on ${name} of ${color}`).toBeGreaterThanOrEqual(ENOUGH);
      }
      expect(contrast(INK, soft), `ink on soft of ${color}`).toBeGreaterThanOrEqual(ENOUGH);
    }
  });

  it("also in the colors that mean something", () => {
    for (const color of every) {
      const { background, surface, raised, hover } = tonesOf(color);
      for (const name of ["danger", "share", "album", "reject", "maybe"]) for (const under of [background, surface, raised, hover]) expect(contrast(read(token(name)), under), `${name} of ${color}`).toBeGreaterThanOrEqual(ENOUGH);
    }
    for (const name of ["share", "album", "reject", "maybe", "accent"]) expect(contrast(INK, read(token(name)))).toBeGreaterThanOrEqual(ENOUGH);
  });

  it("and white on a choice with a pointer over it, which shows a little of its color", () => {
    const share = Number(readFileSync("components/ChoiceBar.module.css", "utf8").match(/var\(--choice\) (\d+)%, var\(--control\)/)![1]) / 100;
    for (const color of every) {
      const { background, surface, raised } = tonesOf(color);
      for (const name of ["share", "album", "reject", "maybe"]) for (const under of [background, surface, raised]) expect(contrast(WHITE, under.map((v, i) => v + (read(token(name))[i] - v) * share) as [number, number, number]), `${name} of ${color}`).toBeGreaterThanOrEqual(ENOUGH);
    }
  });

  it("stays gray for gray photos and fog, whose hue is only noise", () => {
    for (const hue of [0, 90, 200, 300]) {
      const { surface, band } = tonesOf([0.6, 0.002, hue]);
      for (const rgb of [surface, band]) expect(Math.max(...rgb) - Math.min(...rgb)).toBeLessThanOrEqual(4);
    }
  });

  it("keeps the hue of a strong one, and turns dark yellow into something nicer than mud", () => {
    const [r, g, b] = tonesOf([0.5, 0.12, 250]).band;
    expect(b).toBeGreaterThan(g);
    expect(g).toBeGreaterThan(r);
    const yellow = tonesOf([0.8, 0.15, 95]).band;
    expect(yellow[0] - yellow[1]).toBeGreaterThan(yellow[1] - yellow[2]);
  });
});

it("a photo without a color yet gets the usual one from the style sheet", () => {
  expect(toneStyle(null)).toBeUndefined();
  const usual = tonesOf(null);
  for (const [name, rgb] of Object.entries(usual)) expect(read(token(`tone-${name}`)), name).toEqual(rgb);
});

it("ticks can be told from every surface", () => {
  for (const color of every) for (const surface of [tonesOf(color).surface, tonesOf(color).background]) expect(contrast(read(tickOf(color)), surface)).toBeGreaterThanOrEqual(3);
});

it("shows a color a screen can't as the nearest it can, with the same hue", () => {
  expect(rgbOf([1, 0, 0])).toEqual([255, 255, 255]);
  expect(rgbOf([0.7, 0.4, 145]).every((v) => v >= 0 && v <= 255)).toBe(true);
});
