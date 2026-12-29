// Uses the mockups the way a person would, takes pictures of it, and measures contrast.
import { readFileSync, mkdirSync } from "node:fs";
import { join } from "node:path";
import { chromium } from "@playwright/test";
import { buildSync } from "esbuild";

const out = "/tmp/ts-design/behave";
mkdirSync(out, { recursive: true });
const code = buildSync({ stdin: { contents: `import { Mock, setData } from "./kit"; import { A } from "./a"; import { B } from "./b"; Object.assign(window, { Mock, setData, A, B });`, resolveDir: join(process.env.ROOT!, "design/mockups") }, bundle: true, write: false, format: "iife", target: "es2022" }).outputFiles[0].text;
const data = readFileSync("/tmp/ts-design/data.json", "utf8");
const browser = await chromium.launch({ channel: "chrome", args: ["--use-angle=metal"] });
type M = { shots: { mine: string | null; photo: number }[]; at: number; done: number; history: unknown[]; go: (s: string) => void; app: HTMLElement };
for (const [device, viewport] of [["phone", { width: 390, height: 844 }], ["mac", { width: 1440, height: 900 }]] as const)
  for (const dir of ["A", "B"]) {
    const page = await browser.newPage({ viewport, deviceScaleFactor: device === "phone" ? 2 : 1 });
    page.on("pageerror", (e) => console.log(dir, device, e.message));
    await page.setContent(`<!doctype html><body style="margin:0"><div id="m" style="height:100vh"></div>`);
    await page.addScriptTag({ content: code });
    await page.evaluate(([d, dir, device]) => { const w = window as never as Record<string, never>; (w.setData as (d: object) => void)(JSON.parse(d)); (w as never as { mock: unknown }).mock = new (w.Mock as new (...a: unknown[]) => unknown)(document.querySelector("#m"), w[dir], device, "trip"); }, [data, dir, device] as const);
    const mock = <T,>(f: (m: M) => T) => page.evaluate(`(${f})(window.mock)`) as Promise<T>;
    const shot = (name: string) => page.screenshot({ path: `${out}/${dir}-${name}-${device}.png` });
    await page.waitForTimeout(300);
    await page.mouse.move(viewport.width * 0.5, viewport.height * 0.6);
    await page.mouse.wheel(0, 560);
    await page.waitForTimeout(250);
    await shot("trip2");
    await page.evaluate("mock.app.querySelector('.scroll')?.scrollTo(0, 0)");
    await page.getByRole("button", { name: /Keep sorting/ }).click();
    const start = await mock((m) => m.at);
    // Swiping with a pointer, stopping half way for a picture.
    const drag = async (dx: number, dy: number, name?: string) => {
      const [x, y] = [viewport.width / 2, viewport.height * 0.42];
      await page.mouse.move(x, y); await page.mouse.down(); await page.mouse.move(x + dx, y + dy, { steps: 6 });
      if (name) await shot(name);
      await page.mouse.up(); await page.waitForTimeout(280);
    };
    await drag(130, 4, "swipe");
    await drag(-130, 0); await drag(0, -120); await drag(0, 120);
    await page.keyboard.press("ArrowRight");
    const made = await mock((m) => m.history.length);
    await page.keyboard.press("z");
    await page.getByRole("button", { name: "Undo" }).click();
    await page.waitForTimeout(350);
    console.log(dir, device, "choices by swipe and key:", made, "after two undos:", await mock((m) => m.history.length), "tiny drag chooses:", await (async () => { await drag(20, 3); return (await mock((m) => m.history.length)) - 3; })());
    // On to a tall photo.
    await page.evaluate("(() => { const m = window.mock; m.at = m.shots.findIndex((s, i) => !s.mine && s.similar > 1 && ['d4-b10','d4-b09','d5-f05'].length && i > 0 && m.shots[i].photo === 45) ; if (m.at < 0) m.at = m.shots.findIndex((s) => !s.mine); m.render(); })()");
    await shot("tall");
    await page.getByRole("button", { name: "Back to trip" }).click();
    await page.getByRole("button", { name: "Finish", exact: true }).first().click();
    await page.getByRole("button", { name: "Make the folders" }).click();
    await page.waitForTimeout(1300); await shot("making");
    await page.getByRole("button", { name: "Upload the album" }).click({ timeout: 8000 });
    await page.getByRole("button", { name: "Check the camera" }).waitFor({ timeout: 8000 });
    await page.waitForTimeout(200); await shot("done");
    // Contrast of all text that has a solid color behind it.
    for (const screen of ["trip", "sort", "grid", "finish"]) {
      const low = await page.evaluate((screen) => {
        const m = (window as never as { mock: M }).mock;
        m.go(screen);
        const pen = document.createElement("canvas").getContext("2d", { willReadFrequently: true })!;
        const rgb = (c: string, under = [0, 0, 0]) => { pen.clearRect(0, 0, 1, 1); pen.fillStyle = `rgb(${under})`; pen.fillRect(0, 0, 1, 1); pen.fillStyle = c; pen.fillRect(0, 0, 1, 1); return [...pen.getImageData(0, 0, 1, 1).data.slice(0, 3)]; };
        const lum = (c: number[]) => { const [r, g, b] = c.map((v) => ((v /= 255) <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4)); return 0.2126 * r + 0.7152 * g + 0.0722 * b; };
        const found: string[] = []; let least = 99;
        for (const e of m.app.querySelectorAll<HTMLElement>("*")) {
          if (![...e.childNodes].some((n) => n.nodeType === 3 && n.textContent!.trim()) || (e.closest("button") as HTMLButtonElement | null)?.disabled) continue;
          const back: string[] = []; let at: HTMLElement | null = e, over = false;
          while (at) { const c = getComputedStyle(at).backgroundColor; if (c !== "rgba(0, 0, 0, 0)") { back.unshift(c); if (!/\/ 0?\.|, 0?\.\d+\)$/.test(c)) break; if (at.classList.contains("glass")) { over = true; break; } } at = at.parentElement; }
          // Glass can have anything under it, so the worst case is pure white.
          let under = over ? [255, 255, 255] : [0, 0, 0]; for (const c of back) under = rgb(c, under);
          const [x, y] = [lum(rgb(getComputedStyle(e).color, under)), lum(under)];
          const ratio = (Math.max(x, y) + 0.05) / (Math.min(x, y) + 0.05);
          least = Math.min(least, ratio);
          if (ratio < 4.5) found.push(`${e.textContent!.trim().slice(0, 20)} ${ratio.toFixed(2)}`);
        }
        return `${least.toFixed(2)}${found.length ? ` LOW ${[...new Set(found)].slice(0, 6).join("; ")}` : ""}`;
      }, screen);
      console.log(dir, device, screen, "lowest contrast", low);
    }
    await page.close();
  }
await browser.close();
