// How smooth sorting is on a slow phone: design/run.sh design/swipe.ts name. The app has to be running on 3205, built and not in development.
import { chromium } from "@playwright/test";
import { Trip } from "./trip";

const browser = await chromium.launch({ channel: "chrome", args: ["--use-angle=metal"] });
const KINDS = ["UpdateLayoutTree", "Layout", "PrePaint", "Paint", "Layerize", "Commit", "FunctionCall", "FireAnimationFrame", "EvaluateScript", "RunMicrotasks", "EventDispatch", "Decode Image", "HitTest"];
const work = new Map<string, number>();
const all: number[] = [], next: number[] = [], long: number[] = [];
for (let run = 0; run < 3; run++) {
  const context = await browser.newContext({ viewport: { width: 390, height: 844 }, deviceScaleFactor: 3, isMobile: true, hasTouch: true, baseURL: "http://localhost:3205" });
  const page = await context.newPage();
  await page.addInitScript(() => localStorage.setItem("trip-sorter:learned", "1"));
  await new Trip("none").withParts().connect(page);
  await page.goto("/trips/1/sort");
  await page.getByTestId("card").waitFor();
  await page.waitForTimeout(1500);
  const session = await context.newCDPSession(page);
  await session.send("Emulation.setCPUThrottlingRate", { rate: 6 });
  await page.evaluate(() => {
    const w = window as never as { frames: number[]; busy: number[] };
    w.frames = []; w.busy = [];
    new PerformanceObserver((l) => l.getEntries().forEach((e) => w.busy.push(e.duration))).observe({ entryTypes: ["longtask"] });
    let last = performance.now();
    const tick = (t: number) => { w.frames.push(t - last); last = t; requestAnimationFrame(tick); };
    requestAnimationFrame(tick);
  });
  // What the browser spends its time on, by kind of work.
  const events: { name: string; dur?: number; ph: string }[] = [];
  session.on("Tracing.dataCollected", ({ value }) => events.push(...(value as never[])));
  await session.send("Tracing.start", { transferMode: "ReportEvents", traceConfig: { includedCategories: ["devtools.timeline"] } });
  const touch = (type: string, points: { x: number; y: number }[]) => session.send("Input.dispatchTouchEvent", { type: type as "touchStart", touchPoints: points });
  for (let i = 0; i < 20; i++) {
    const id = await page.getByTestId("card").getAttribute("data-id");
    const way = i % 2 ? -1 : 1;
    await touch("touchStart", [{ x: 195, y: 380 }]);
    for (let k = 1; k <= 8; k++) { await touch("touchMove", [{ x: 195 + way * k * 18, y: 380 }]); await page.waitForTimeout(12); }
    const from = Date.now();
    await touch("touchEnd", []);
    await page.waitForFunction((id) => document.querySelector("[data-testid=card]")?.getAttribute("data-id") !== id, id, { polling: "raf" });
    next.push(Date.now() - from);
    await page.waitForTimeout(120);
  }
  const over = new Promise((done) => session.once("Tracing.tracingComplete", done));
  await session.send("Tracing.end");
  await over;
  for (const e of events) if (e.ph === "X" && KINDS.includes(e.name)) work.set(e.name, (work.get(e.name) ?? 0) + (e.dur ?? 0) / 1000);
  const got = await page.evaluate(() => { const w = window as never as { frames: number[]; busy: number[] }; return [w.frames.slice(5), w.busy]; });
  all.push(...got[0]); long.push(...got[1]);
  await context.close();
}
await browser.close();
const at = (list: number[], share: number) => [...list].sort((a, b) => a - b)[Math.floor(list.length * share)]?.toFixed(1);
console.log(process.argv[2], `frames: median ${at(all, 0.5)} ms, 95% ${at(all, 0.95)}, 99% ${at(all, 0.99)}; over 34 ms: ${((100 * all.filter((f) => f > 34).length) / all.length).toFixed(1)}%. Next card after ${at(next, 0.5)} ms (95%: ${at(next, 0.95)}). Long tasks: ${long.length}, ${Math.round(long.reduce((a, b) => a + b, 0))} ms`);
console.log([...work].sort((a, b) => b[1] - a[1]).map(([name, ms]) => `${name} ${Math.round(ms / 60)}`).join(", "), "ms a swipe");
