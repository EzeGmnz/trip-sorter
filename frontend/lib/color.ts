import type { CSSProperties } from "react";

/** What color a photo is, as the Mac saw it: lightness and strength from 0, and hue in degrees (OKLCH). */
export type Color = [lightness: number, strength: number, hue: number];
type Rgb = [number, number, number];

export const WHITE: Rgb = [255, 255, 255];
/** Text on light surfaces, the same as --on-light. */
export const INK: Rgb = [20, 20, 20];
/** What text needs against what's behind it. */
export const ENOUGH = 4.5;

const linear = (v: number) => (v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4);
const coded = (v: number) => (v <= 0.0031308 ? 12.92 * v : 1.055 * v ** (1 / 2.4) - 0.055);

/** How bright a color looks, for contrast. */
const brightness = (rgb: Rgb) => {
  const [r, g, b] = rgb.map((v) => linear(v / 255));
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
};

export function contrast(a: Rgb, b: Rgb) {
  const [x, y] = [brightness(a), brightness(b)];
  return (Math.max(x, y) + 0.05) / (Math.min(x, y) + 0.05);
}

/** The nearest color a screen can show, losing strength rather than hue. */
export function rgbOf([l, c, h]: Color): Rgb {
  const angle = (h * Math.PI) / 180;
  for (let strength = c; ; strength = strength < 0.002 ? 0 : strength * 0.92) {
    const [a, b] = [strength * Math.cos(angle), strength * Math.sin(angle)];
    const [x, y, z] = [l + 0.3963377774 * a + 0.2158037573 * b, l - 0.1055613458 * a - 0.0638541728 * b, l - 0.0894841775 * a - 1.291485548 * b].map((v) => v ** 3);
    const light = [4.0767416621 * x - 3.3077115913 * y + 0.2309699292 * z, -1.2684380046 * x + 2.6097574011 * y - 0.3413193965 * z, -0.0041960863 * x - 0.7034186147 * y + 1.707614701 * z];
    if (!strength || light.every((v) => v > -0.0005 && v < 1.0005)) return light.map((v) => Math.round(255 * coded(Math.min(1, Math.max(0, v))))) as Rgb;
  }
}

const hex = (rgb: Rgb) => `#${rgb.map((v) => v.toString(16).padStart(2, "0")).join("")}`;

/** Dark yellow is only a muddy brown, so warm colors lean to red. */
const lean = (hue: number) => (hue > 42 && hue < 112 ? 42 - (hue - 42) * 0.1 : hue);
/** Gray, fog and black and white have a hue that means nothing, so it fades out with their strength. */
const FAINT = 0.03;

/** The surfaces of an area, darkest first: how light each is, and how much of the photo's strength it takes. */
const SURFACES = { background: [0.19, 0.5, 0.05], surface: [0.26, 0.5, 0.05], raised: [0.335, 0.6, 0.06], hover: [0.38, 0.6, 0.06], band: [0.41, 0.9, 0.1] } as const;
/** Text that matters less, and what's selected. */
const LIGHT = { muted: [0.8, 0.03], soft: [0.89, 0.035] } as const;

export type Tones = Record<keyof typeof SURFACES | keyof typeof LIGHT, Rgb>;

/** The colors around a photo or a place. White and muted text can be read on all of them, whatever the photo is. */
export function tonesOf(color?: Color | null): Tones {
  const [, strength, hue] = color ?? [0, 0, 0];
  const known = Math.min(1, strength / FAINT);
  const at = color ? lean(hue) : 0;
  const [muted, soft] = [LIGHT.muted, LIGHT.soft].map(([l, c]) => rgbOf([l, c * known, at]));
  const dark = Object.entries(SURFACES).map(([name, [light, share, most]]) => {
    const amount = known * Math.min(most, strength * share + 0.012);
    let l: number = light;
    let rgb = rgbOf([l, amount, at]);
    while (contrast(muted, rgb) < ENOUGH && l > 0) rgb = rgbOf([(l -= 0.01), amount, at]);
    return [name, rgb];
  });
  return { ...Object.fromEntries(dark), muted, soft } as Tones;
}

const made = new Map<string, CSSProperties>();

/** For the `style` of anything with `data-tone`. `globals.css` puts them to use, and leaves them out for someone who asked for more contrast. */
export function toneStyle(color?: Color | null): CSSProperties | undefined {
  if (!color) return undefined;
  const key = color.join();
  if (!made.has(key)) made.set(key, Object.fromEntries(Object.entries(tonesOf(color)).map(([name, rgb]) => [`--tone-${name}`, hex(rgb)])) as CSSProperties);
  return made.get(key);
}

/** By the color itself, because the strip asks for hundreds of them after every choice. */
const ticks = new WeakMap<Color, string>();

/** A photo's own color for its tick in the strip, light enough to see on every surface. */
export function tickOf(color?: Color | null) {
  if (!color) return "#9a9ca3";
  if (!ticks.has(color)) ticks.set(color, hex(rgbOf([Math.min(0.84, Math.max(0.62, color[0] + 0.18)), Math.min(0.16, color[1] * 1.6), color[2]])));
  return ticks.get(color)!;
}
