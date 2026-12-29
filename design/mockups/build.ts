// Puts the review, the mockups and every picture in one file: design/run.sh design/mockups/build.ts
import { existsSync, readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { chromium } from "@playwright/test";
import { buildSync } from "esbuild";
import { build } from "./data";
import { FOUND, page as content, SCREENS } from "./words";

const root = process.env.ROOT!;
const shots = process.env.SHOTS ?? "/tmp/ts-design/shots";
const cache = "/tmp/ts-design/data.json";
const browser = await chromium.launch({ channel: "chrome", args: ["--use-angle=metal"] });
const page = await browser.newPage();
if (!existsSync(cache)) writeFileSync(cache, JSON.stringify(await build(page)));

/** A part of a screenshot, made small. */
async function picture(name: string, crop?: readonly [number, number, number, number], size = 780) {
  const src = `data:image/png;base64,${readFileSync(join(shots, `${name}.png`)).toString("base64")}`;
  return page.evaluate(
    async ([src, crop, size, wide]) => {
      const img = new Image();
      img.src = src;
      await img.decode();
      const k = img.width / wide;
      const [x, y, w, h] = crop ? crop.map((v) => v * k) : [0, 0, img.width, img.height];
      const c = document.createElement("canvas");
      const s = Math.min(1, size / w);
      [c.width, c.height] = [Math.round(w * s), Math.round(h * s)];
      const pen = c.getContext("2d")!;
      pen.imageSmoothingQuality = "high";
      pen.drawImage(img, x, y, w, h, 0, 0, c.width, c.height);
      return c.toDataURL("image/webp", 0.82);
    },
    [src, crop ?? null, size, name.includes(".mac") ? 1440 : 390] as const,
  );
}

const before: Record<string, string> = {};
for (const s of SCREENS) for (const d of ["phone", "mac"]) before[`${s.shot}.${d}`] = await picture(`${s.shot}.${d}`, undefined, d === "mac" ? 1440 : 780);
const evidence: string[] = [];
for (const f of FOUND) evidence.push((await Promise.all(f.shots.map(async (s) => {
  const [, , w, h] = s.crop;
  const rings = (s.rings ?? []).map(([x, y, rw, rh]) => `<i class="ring" style="left:${((x - s.crop[0]) / w) * 100}%;top:${((y - s.crop[1]) / h) * 100}%;width:${(rw / w) * 100}%;height:${(rh / h) * 100}%"></i>`).join("");
  return `<div class="shot"><img src="${await picture(s.name, s.crop, 760)}" alt="${s.alt}">${rings}</div>`;
}))).join('<div style="height:10px"></div>'));

const js = buildSync({ entryPoints: [join(root, "design/mockups/review.ts")], bundle: true, write: false, minify: true, format: "iife", target: "es2022" }).outputFiles[0].text;
const css = readFileSync(join(root, "design/mockups/review.css"), "utf8");
const html = `<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><meta name="robots" content="noindex"><title>Trip Sorter design review</title><style>${css}</style></head>${content(before, evidence)}<script type="application/json" id="data">${readFileSync(cache, "utf8").replace(/</g, "\\u003c")}</script><script>${js.replace(/<\/script/g, "<\\/script")}</script></body></html>`;
writeFileSync(join(root, "DESIGN-REVIEW.html"), html);
console.log(`${(html.length / 1e6).toFixed(1)} MB`);
await browser.close();
