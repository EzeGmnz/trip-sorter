// Turns the made-up photos into small files with their most telling color, and the trip into what the mockups need.
import { readFileSync } from "node:fs";
import { join } from "node:path";
import type { Page } from "@playwright/test";
import { SHOTS } from "../photos/shots";
import { ENTRIES, PARTS, Trip } from "../trip";
import type { Data, Photo } from "./kit";

const photos = process.env.PHOTOS ?? "/tmp/ts-design/photos";
export const DAYS = ["Sat 5", "Sun 6", "Mon 7", "Tue 8", "Wed 9", "Thu 10"];
const COVERS = ["d1-o07", "d2-c03", "d3-n02", "d4-b06", "d5-f02"];

export async function build(page: Page): Promise<Data> {
  await page.goto("about:blank");
  const made: Photo[] = [];
  for (const { name, tall } of SHOTS) {
    const source = `data:image/jpeg;base64,${readFileSync(join(photos, `${name}.jpg`)).toString("base64")}`;
    const rest = await page.evaluate(async (src) => {
      const img = new Image();
      img.src = src;
      await img.decode();
      const at = (size: number, quality: number) => {
        const c = document.createElement("canvas");
        const k = size / Math.max(img.width, img.height);
        [c.width, c.height] = [Math.round(img.width * k), Math.round(img.height * k)];
        const pen = c.getContext("2d")!;
        pen.imageSmoothingQuality = "high";
        pen.drawImage(img, 0, 0, c.width, c.height);
        return { url: c.toDataURL("image/webp", quality), pen, c };
      };
      const { pen, c } = at(64, 1);
      const px = pen.getImageData(0, 0, c.width, c.height).data;
      const lin = (v: number) => (v /= 255) <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4;
      const labs: [number, number, number][] = [];
      for (let i = 0; i < px.length; i += 4) {
        const [r, g, b] = [lin(px[i]), lin(px[i + 1]), lin(px[i + 2])];
        const l = Math.cbrt(0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b);
        const m = Math.cbrt(0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b);
        const s = Math.cbrt(0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b);
        labs.push([0.2104542553 * l + 0.793617785 * m - 0.0040720468 * s, 1.9779984951 * l - 2.428592205 * m + 0.4505937099 * s, 0.0259040371 * l + 0.7827717662 * m - 0.808675766 * s]);
      }
      // The hue most of the color belongs to. An average of opposite colors would only be gray.
      const bins = Array.from({ length: 18 }, () => [0, 0, 0]);
      for (const [, a, b] of labs) {
        const strong = Math.hypot(a, b);
        const bin = bins[Math.floor((((Math.atan2(b, a) * 180) / Math.PI + 360) % 360) / 20)];
        bin[0] += strong; bin[1] += a; bin[2] += b;
      }
      const best = bins.map((x, i) => bins[(i + 17) % 18].map((v, j) => v + x[j] + bins[(i + 1) % 18][j])).sort((x, y) => y[0] - x[0])[0];
      return {
        full: at(1180, 0.7).url,
        thumb: at(330, 0.66).url,
        l: labs.reduce((sum, x) => sum + x[0], 0) / labs.length,
        c: labs.reduce((sum, x) => sum + Math.hypot(x[1], x[2]), 0) / labs.length,
        h: Math.round(((Math.atan2(best[2], best[1]) * 180) / Math.PI + 360) % 360),
      };
    }, source);
    made.push({ name, tall: !!tall, ...rest, l: Number(rest.l.toFixed(3)), c: Number(rest.c.toFixed(3)) });
  }
  const { items } = new Trip("half");
  const sizes = new Map<number, number>();
  for (const e of ENTRIES) if (e.group !== null) sizes.set(e.group, (sizes.get(e.group) ?? 0) + 1);
  return {
    photos: made,
    parts: PARTS.map((name, i) => ({ name, cover: COVERS[i] })),
    days: DAYS,
    shots: ENTRIES.map((e, i) => ({ photo: SHOTS.findIndex((s) => s.name === e.name), round: e.round, day: e.at[0], time: items[i].taken!.slice(11, 16), part: e.part ? PARTS.indexOf(e.part) : -1, mine: items[i].votes[1] ?? null, theirs: items[i].votes[2] ?? null, similar: e.group === null ? 0 : sizes.get(e.group)!, soft: !!e.blur, copied: i % 3 > 0 })),
  };
}
