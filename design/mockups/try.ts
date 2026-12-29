// Pictures of every mockup, to look at while making them: design/run.sh design/mockups/try.ts [out] [names]
import { existsSync, mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { chromium } from "@playwright/test";
import { buildSync } from "esbuild";
import { build } from "./data";

const root = process.env.ROOT!;
const out = process.argv[2] ?? "/tmp/ts-design/mock";
const only = process.argv[3] && new RegExp(process.argv[3]);
mkdirSync(out, { recursive: true });
const browser = await chromium.launch({ channel: "chrome", args: ["--use-angle=metal"] });
const cache = "/tmp/ts-design/data.json";
if (!existsSync(cache) || process.argv.includes("--data")) writeFileSync(cache, JSON.stringify(await build(await browser.newPage())));
const code = buildSync({ stdin: { contents: `import { Mock, setData } from "./kit"; import { A } from "./a"; import { B } from "./b"; Object.assign(window, { Mock, setData, A, B });`, resolveDir: join(root, "design/mockups") }, bundle: true, write: false, format: "iife", target: "es2022" }).outputFiles[0].text;
const data = readFileSync(cache, "utf8");
const problems: string[] = [];
for (const [device, viewport, scale] of [["phone", { width: 390, height: 844 }, 2], ["mac", { width: 1440, height: 900 }, 1]] as const)
  for (const dir of ["A", "B"])
    for (const screen of ["trip", "sort", "grid", "finish"]) {
      const name = `${dir}-${screen}-${device}`;
      if (only && !only.test(name)) continue;
      const page = await browser.newPage({ viewport, deviceScaleFactor: scale });
      page.on("pageerror", (e) => problems.push(`${name}: ${e.message}`));
      await page.setContent(`<!doctype html><body style="margin:0"><div id="m" style="height:100vh"></div>`);
      await page.addScriptTag({ content: code });
      await page.evaluate(([d, dir, device, screen]) => { const w = window as never as Record<string, never>; (w.setData as (d: object) => void)(JSON.parse(d)); (w as never as { mock: unknown }).mock = new (w.Mock as new (...a: unknown[]) => unknown)(document.querySelector("#m"), w[dir], device, screen, screen === "finish"); }, [data, dir, device, screen] as const);
      await page.waitForTimeout(500);
      await page.screenshot({ path: `${out}/${name}.png` });
      const small = await page.evaluate(() => [...document.querySelector("#m")!.shadowRoot!.querySelectorAll("button")].map((b) => ({ t: (b.getAttribute("aria-label") ?? b.textContent ?? "").trim().slice(0, 24), r: b.getBoundingClientRect() })).filter(({ r }) => r.width < 44 || r.height < 44).map(({ t, r }) => `${t} ${Math.round(r.width)}x${Math.round(r.height)}`));
      if (small.length) problems.push(`${name} small: ${small.join(", ")}`);
      await page.close();
    }
await browser.close();
console.log(problems.join("\n") || "No problems");
