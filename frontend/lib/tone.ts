/** Brightness, contrast and a ready-made curve for a photo's copies. The same numbers as in `media/tone.py`: change both, and `tests/tones.json` checks them. */

export type Curve = "" | "soft" | "strong" | "faded" | "shadows" | "highlights";
export type Tone = { brightness: number; contrast: number; curve: Curve };

export const AS_IT_IS: Tone = { brightness: 0, contrast: 0, curve: "" };
export const CURVES: Record<Curve, string> = { "": "No curve", soft: "Soft contrast", strong: "Strong contrast", faded: "Faded", shadows: "Open shadows", highlights: "Calm highlights" };

const bend = (v: number, k: number) => (Math.tanh(k * (v - 0.5)) / Math.tanh(k / 2) + 1) / 2;
const flatten = (v: number, k: number) => 0.5 + Math.atanh((2 * v - 1) * Math.tanh(k / 2)) / k;
const openShadows = (v: number) => v + 0.8 * v * (1 - v) ** 3;

function brighter(v: number, amount: number) {
  const p = 2 ** (0.9 * Math.abs(amount));
  return amount > 0 ? 1 - (1 - v) ** p : v ** p;
}

const SHAPES: Record<Curve, (v: number) => number> = {
  "": (v) => v,
  soft: (v) => bend(v, 1.6),
  strong: (v) => bend(v, 2.6),
  faded: (v) => 0.06 + 0.9 * bend(v, 1.2),
  shadows: openShadows,
  highlights: (v) => 1 - openShadows(1 - v),
};

/** What each of the 256 levels becomes, from 0 to 1. */
export function levels({ brightness, contrast, curve }: Tone): number[] {
  const c = contrast / 100;
  return Array.from({ length: 256 }, (_, i) => {
    const v = brighter(i / 255, brightness / 100);
    return SHAPES[curve](c > 0 ? bend(v, 3.5 * c) : c < 0 ? flatten(v, -2.5 * c) : v);
  });
}

export const changes = (tone: Tone | null | undefined): tone is Tone => !!tone && (!!tone.brightness || !!tone.contrast || !!tone.curve);
export const sameTone = (a: Tone | null | undefined, b: Tone | null | undefined) => {
  const [x, y] = [a ?? AS_IT_IS, b ?? AS_IT_IS];
  return x.brightness === y.brightness && x.contrast === y.contrast && x.curve === y.curve;
};
/** Another name for each tone, because Safari keeps a filter that only changed inside. */
export const toneId = (t: Tone) => `tone-${t.brightness}-${t.contrast}-${t.curve || "none"}`.replaceAll("--", "-m");
