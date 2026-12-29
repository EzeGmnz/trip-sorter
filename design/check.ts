// Checks what the review says with numbers, instead of by eye.
import { chromium } from "@playwright/test";
import { idOf, Trip } from "./trip";

const browser = await chromium.launch({ channel: "chrome", args: ["--use-angle=metal"] });
const phone = { viewport: { width: 390, height: 844 }, deviceScaleFactor: 2, isMobile: true, hasTouch: true, baseURL: "http://localhost:3205" };
async function open(path: string, trip: Trip, options: object = phone) {
  const page = await (await browser.newContext(options)).newPage();
  await page.addInitScript(() => { localStorage.setItem("trip-sorter:learned", "1"); localStorage.setItem("trip-sorter:similar", "pairs"); });
  await trip.connect(page);
  await page.goto(path);
  await page.waitForTimeout(900);
  return page;
}
const job = { id: 1, kind: "import" as const, state: "running" as const, done: 121, total: 318, message: "", error: "", result: {} };

let t = new Trip(); t.jobs = [job];
let p = await open("/trips/1/add", t);
console.log("progress bar during an import:", await p.evaluate(() => { const e = document.querySelector("progress"); return e && { display: getComputedStyle(e).display, height: e.getBoundingClientRect().height }; }));

p = await open("/trips/1/sort", new Trip());
const where = (sel: string) => p.evaluate((s) => { const r = document.querySelector(s)!.getBoundingClientRect(); return { x: Math.round(r.x + r.width / 2), fromBottom: Math.round(innerHeight - r.y - r.height / 2), w: r.width, h: r.height }; }, sel);
for (const label of ["Undo", "Download", "Turn right", "Filters", "Back to trip"]) console.log(label, await where(`[aria-label^="${label}"]`).catch(() => "none"));
console.log("choices", await where("[aria-label='Your choice']"));
console.log("wide photo's share of a phone:", Math.round((390 / 1.5 / 844) * 100), "%");

p = await open("/trips/1", new Trip().withParts().withPeople());
console.log("trip page: screens tall", (await p.evaluate(() => document.documentElement.scrollHeight / innerHeight)).toFixed(2), "sections:", await p.evaluate(() => [...document.querySelectorAll("main h2, main nav[aria-label=Trip] a")].map((e) => `${e.textContent!.slice(0, 34)} @${Math.round(e.getBoundingClientRect().y)}`)));
p = await open("/trips/1/grid", new Trip().withParts());
console.log("grid: first photo starts at", await p.evaluate(() => Math.round(document.querySelector("li[data-id]")!.getBoundingClientRect().y)), "bars at the bottom start at", await p.evaluate(() => Math.round(document.querySelector("[aria-label=Choice]")!.getBoundingClientRect().y)));

for (const [name, size] of [["phone", phone], ["mac", { viewport: { width: 1440, height: 900 }, baseURL: "http://localhost:3205" }]] as const) {
  const tall = new Trip("all");
  for (const m of tall.items) if (m.votes[1] === "share") m.votes[1] = "album";
  tall.items[idOf("d2-c09") - 1].votes[1] = "share";
  p = await open("/trips/1", tall, size);
  console.log(`tall cover on ${name}: part of the photo that shows`, await p.evaluate(() => { const i = document.querySelector<HTMLImageElement>("a[aria-label='See all photos'] img")!; const r = i.getBoundingClientRect(); const k = Math.max(r.width / i.naturalWidth, r.height / i.naturalHeight); return Math.round((100 * r.width * r.height) / (i.naturalWidth * k * i.naturalHeight * k)); }), "%");
  await p.screenshot({ path: `/tmp/ts-design/shots/cover-tall.${name}.png` });
}
p = await open("/pair", new Trip());
await p.getByRole("textbox").fill("WRNG1234"); await p.getByRole("button", { name: "Connect" }).click(); await p.waitForTimeout(500);
await p.screenshot({ path: "/tmp/ts-design/shots/pair-wrong.phone.png" });
// What a press changes on screen while the Mac works, on the finish page.
t = new Trip("all").withParts();
p = await open("/trips/1/finish", t);
console.log("finish page: photos on it:", await p.locator("main img").count(), "font sizes:", await p.evaluate(() => [...new Set([...document.querySelectorAll("main h1, main h2, main p, main strong, main dd")].map((e) => getComputedStyle(e).fontSize))]));
await browser.close();
