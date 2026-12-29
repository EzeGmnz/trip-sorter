// Opens the finished page from disk, the way the owner will, and uses it.
import { mkdirSync } from "node:fs";
import { join } from "node:path";
import { chromium, webkit } from "@playwright/test";

const out = "/tmp/ts-design/page";
mkdirSync(out, { recursive: true });
const url = `file://${join(process.env.ROOT!, "DESIGN-REVIEW.html")}`;
for (const [name, type, options, size] of [
  ["chrome", chromium, { channel: "chrome", args: ["--use-angle=metal"] }, { width: 1440, height: 900 }],
  ["safari", webkit, {}, { width: 1440, height: 900 }],
  ["iphone", webkit, {}, { width: 390, height: 844 }],
] as const) {
  const browser = await type.launch(options as object);
  const page = await browser.newPage({ viewport: size, ...(name === "iphone" && { isMobile: true, hasTouch: true, deviceScaleFactor: 2 }) });
  page.on("pageerror", (e) => console.log(name, "error:", e.message));
  page.on("console", (m) => m.type() === "error" && console.log(name, "console:", m.text()));
  page.on("request", (r) => /^https?:/.test(r.url()) && console.log(name, "asks the network for", r.url()));
  await page.goto(url);
  for (const device of ["phone", "mac"]) {
    await page.locator(`[data-switch=${device}]`).click();
    for (const id of ["trip", "sort", "grid", "finish"]) {
      await page.locator(`#${id}`).scrollIntoViewIfNeeded();
      await page.evaluate((id) => document.getElementById(id)!.scrollIntoView(), id);
      await page.waitForTimeout(450);
    }
    if (name !== "iphone") {
      const height = await page.evaluate(() => document.documentElement.scrollHeight);
      if (name === "chrome") { await page.evaluate(() => scrollTo(0, 0)); await page.screenshot({ path: `${out}/${name}-${device}.png`, fullPage: true }); }
      else { await page.evaluate(() => document.getElementById("sort")!.scrollIntoView()); await page.waitForTimeout(300); await page.screenshot({ path: `${out}/${name}-${device}.png` }); }
      console.log(name, device, "mockups running:", await page.locator(".frame[data-dir] > div").count(), "height", height);
    } else { await page.evaluate(() => document.getElementById("sort")!.scrollIntoView()); await page.waitForTimeout(300); await page.screenshot({ path: `${out}/${name}-${device}.png` }); }
  }
  await page.evaluate(() => scrollTo(0, 0));
  if (name === "iphone") { await page.screenshot({ path: `${out}/${name}-top.png` }); await page.locator("[data-switch=phone]").click(); }
  const open = page.locator(`[data-open="B sort ${name === "iphone" ? "phone" : "mac"}"]`);
  await open.click();
  await page.waitForTimeout(600);
  if (name !== "iphone") { await page.keyboard.press("ArrowRight"); await page.keyboard.press("ArrowLeft"); await page.waitForTimeout(350); }
  await page.screenshot({ path: `${out}/${name}-open.png` });
  await page.locator("dialog header button").click();
  console.log(name, "sideways scrolling:", await page.evaluate(() => document.documentElement.scrollWidth > innerWidth), "closed:", !(await page.locator("dialog").isVisible()));
  await browser.close();
}
