// Makes the trip as large as a real one: crops and mirror images of the made-up photos, thumbnails and faces.
import { mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { chromium } from "@playwright/test";
import { COVERS, SHOTS } from "./shots.ts";

const out = process.argv[2] ?? "/tmp/ts-design/photos";
mkdirSync(join(out, "small"), { recursive: true });
/** How each repeat is cut: mirrored or not, how much is left, and where. */
const CUTS = [
  [false, 1, 0.5, 0.5],
  [true, 0.8, 0.3, 0.6],
  [false, 0.68, 0.75, 0.4],
  [true, 0.9, 0.9, 0.2],
  [false, 0.6, 0.2, 0.7],
  [true, 0.72, 0.5, 0.3],
] as const;
/** Faces in the portraits, as parts of the width and height. */
const FACES: Record<string, [number, number, number]> = { "d2-c08": [0.37, 0.02, 0.36], "d2-c09": [0.22, 0.2, 0.56], "d2-c10": [0.2, 0.2, 0.62], "d3-n06": [0.62, 0.2, 0.34], "d2-c11": [0.3, 0.2, 0.6] };

const browser = await chromium.launch({ channel: "chrome" });
const page = await browser.newPage();
const cut = (name: string, jobs: { to: string; box: [number, number, number, number]; flip: boolean; size: number; quality: number }[]) =>
  page.evaluate(
    async ([src, jobs]) => {
      const img = new Image();
      img.src = src;
      await img.decode();
      return jobs.map(({ box: [x, y, w, h], flip, size, quality }) => {
        const c = document.createElement("canvas");
        const [sw, sh] = [w * img.width, h * img.height];
        const scale = size / Math.max(sw, sh);
        [c.width, c.height] = [Math.round(sw * scale), Math.round(sh * scale)];
        const pen = c.getContext("2d")!;
        if (flip) pen.setTransform(-1, 0, 0, 1, c.width, 0);
        pen.imageSmoothingQuality = "high";
        pen.drawImage(img, x * img.width, y * img.height, sw, sh, 0, 0, c.width, c.height);
        return c.toDataURL("image/jpeg", quality);
      });
    },
    [`data:image/jpeg;base64,${readFileSync(join(out, `${name}.jpg`)).toString("base64")}`, jobs] as const,
  );
for (const { name, tall } of [...SHOTS, ...COVERS]) {
  const jobs = CUTS.flatMap(([flip, part, x, y], i) => {
    const box: [number, number, number, number] = [(1 - part) * x, (1 - part) * y, part, part];
    return [...(i ? [{ to: `${name}~${i}`, box, flip, size: 1200, quality: 0.8 }] : []), { to: `small/${name}${i ? `~${i}` : ""}`, box, flip, size: 480, quality: 0.76 }];
  });
  if (FACES[name]) jobs.push({ to: `face-${name}`, box: [FACES[name][0], FACES[name][1], FACES[name][2], FACES[name][2] * (tall ? 0.75 : 1.5)], flip: false, size: 240, quality: 0.85 });
  const made = await cut(name, jobs);
  made.forEach((url, i) => writeFileSync(join(out, `${jobs[i].to}.jpg`), Buffer.from(url.split(",")[1], "base64")));
}
await browser.close();
