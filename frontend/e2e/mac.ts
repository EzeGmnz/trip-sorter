import { test as base, type Page, type Route } from "@playwright/test";
import type { Choice, Google, Item, Job, Person, SetUndo, Source, Space, Turned } from "../lib/api";

const COLORS = ["#8a5a44", "#4f6d7a", "#7a7a3f", "#6b4f7a", "#3f7a5c", "#a0683f"];

const picture = (id: number, name: string) =>
  `<svg xmlns="http://www.w3.org/2000/svg" width="600" height="400"><rect width="600" height="400" fill="${COLORS[id % COLORS.length]}"/><text x="40" y="220" font-size="90" fill="#fff">${id} ${name}</text></svg>`;

const OWNER: Person = { id: 1, name: "Sam", role: "owner" };
const VOTER: Person = { id: 2, name: "Alex", role: "voter" };

/** Stands in for the backend: same addresses, same shapes, everything in memory. */
export class Mac {
  signedIn = true;
  offline = false;
  me = OWNER;
  code = "ABCD2345";
  trip = { id: 1, name: "Test trip", finished: false, album_url: "", album_verified: false };
  sources: Source[] = [{ id: 1, kind: "card", label: "Card", managed: true, count: 6, problems: [] }];
  items: Item[] = [];
  groups: Record<string, boolean> = {};
  jobs: Job[] = [];
  space: Space = { originals: 9e9, rejects: 1.5e9, album: 2e8, album_files: 143, share: 1e7, previews: 5e7, linked: 0, free: 1e11, disk: 5e11, rejected_count: 2, rejected_size: 1.5e9, removable: 3, album_verified: false };
  google: Google = { configured: false, connected: false, account: "" };
  uploadResult: Job["result"] = { album_url: "https://photos.google.com/album/1", uploaded: 140, already: 3, removed: 0, count: 143, bytes: 2e8, problems: [] };
  trashed = 0;
  /** Images that fail to load, by id. */
  broken = new Set<number>();
  /** Every change asked for, in order. */
  requests: { path: string; body: Record<string, unknown> }[] = [];

  constructor(count = 6) {
    for (let id = 1; id <= count; id++) this.items.push(this.item(id));
  }

  item(id: number, changes: Partial<Item> = {}): Item {
    return {
      id, kind: "photo", file: `P${id}.jpg`, taken: `2026-05-01T10:00:${String(id).padStart(2, "0")}`, w: 6000, h: 4000, v: 1, group: null, soft: false, sharp: 0.1,
      faces: 0, face: [0.4, 0.4, 0.1, 0.1], guessed: false, unsure: false, seconds: null, error: "", state: "active", place: false, source: 1, votes: {}, o: 1, made: null, live: false, frame: null, ...changes,
    };
  }

  change(id: number, changes: Partial<Item>) {
    Object.assign(this.items.find((m) => m.id === id)!, changes);
  }

  vote(id: number) {
    return this.items.find((m) => m.id === id)?.votes[this.me.id] ?? null;
  }

  sent(path: string) {
    return this.requests.filter((r) => r.path === path).map((r) => r.body);
  }

  private job(kind: Job["kind"], result: Job["result"]) {
    const job: Job = { id: this.jobs.length + 1, kind, state: "running", done: 1, total: 2, message: "", error: "", result: {} };
    this.jobs.unshift(job);
    // Done by the second time the page asks.
    let asked = 0;
    Object.defineProperty(job, "state", { enumerable: true, get: () => (asked++ > 0 ? "done" : "running") });
    Object.defineProperty(job, "result", { enumerable: true, get: () => (asked > 1 ? result : {}) });
    return job.id;
  }

  private turned = ({ id, v, w, h, o, face, faces, soft, guessed, unsure, frame }: Item): Turned => ({ id, v, w, h, o, face, faces, soft, guessed, unsure, frame });

  private turn(items: Item[], turns: number) {
    const right = [1, 6, 3, 8];
    for (const { id, w, h, v, o } of items) this.change(id, { guessed: false, unsure: false, v: v + Number(turns > 0), o: right[(right.indexOf(o) + turns) % 4], ...(turns % 2 && { w: h, h: w }) });
    return { media: items.map(this.turned) };
  }

  private answer(path: string, method: string, body: Record<string, unknown>): object | string {
    const [, id, action, gid] = path.split("/");
    if (path === "pair") {
      if (body.code !== this.code) return "That code is wrong or has expired. Ask for a new one.";
      this.signedIn = true;
      return this.me;
    }
    if (path === "me") return this.me;
    if (path === "people") return method === "GET" ? { people: [{ ...OWNER, devices: 1 }], address: "http://192.168.1.5:3000" } : { person: VOTER, code: this.code, address: "http://192.168.1.5:3000" };
    if (path === "trips") return { trips: [{ id: 1, name: this.trip.name, total: this.items.length, cover: 1, cover_v: 0, finished: this.trip.finished }] };
    if (path === "trips/1") return { ...this.trip, ready: this.items.length, jobs: this.jobs, people: [OWNER, VOTER], sources: this.sources };
    if (path === "trips/1/media") {
      const media = this.items.map((m) => ({ ...m, votes: this.me.role === "owner" || m.votes[this.me.id] ? m.votes : {} }));
      return { media, groups: this.groups, me: this.me.id };
    }
    if (path === "choose") return { path: "/Pictures/Spring" };
    if (path === "connected") return { devices: [{ kind: "camera", id: "cam-1", name: "Test camera" }] };
    if (path === "trips/1/import") return { job: this.job("import", { added: 4, duplicates: 1, problems: [] }) };
    if (path === "trips/1/space") return this.space;
    if (path === "google") {
      if (body.action === "setup") this.google = { ...this.google, configured: true };
      if (body.action === "disconnect") this.google = { ...this.google, connected: false, account: "" };
      return body.action === "connect" ? { opened: true } : this.google;
    }
    if (action === "upload") {
      if (!this.trip.finished) return "Finish the trip first";
      this.trip.album_url = this.uploadResult.album_url!;
      this.trip.album_verified = this.space.album_verified = !this.uploadResult.problems!.length;
      return { job: this.job("upload", this.uploadResult) };
    }
    if (path === "votes") {
      const saved: Record<string, Item["votes"]> = {};
      for (const { id: itemId, choice } of body.votes as { id: number; choice: Choice | null }[]) {
        const item = this.items.find((m) => m.id === itemId)!;
        item.votes = { ...item.votes, [this.me.id]: choice as Choice };
        if (!choice) delete item.votes[this.me.id];
        saved[itemId] = item.votes;
      }
      return { votes: saved };
    }
    if (path.startsWith("media/") && action === "vote") {
      const item = this.items.find((m) => m.id === Number(id))!;
      item.votes = { ...item.votes, [this.me.id]: body.choice as Choice };
      if (!body.choice) delete item.votes[this.me.id];
      return { votes: item.votes };
    }
    if (path.startsWith("media/") && action === "frame") {
      const item = this.items.find((m) => m.id === Number(id))!;
      if (method === "GET") return { at: Array.from({ length: 30 }, (_, i) => i / 10), size: [1440, 1080], main: [4032, 3024], frame: item.frame };
      const seconds = body.seconds as number | null;
      Object.assign(item, { frame: seconds, v: item.v + 1, ...(seconds === null ? { w: 4032, h: 3024 } : { w: 1440, h: 1080 }) });
      return { media: [this.turned(item)] };
    }
    if (path === "media/rotate") return this.turn(this.items.filter((m) => (body.ids as number[]).includes(m.id)), body.turns as number);
    if (path.startsWith("media/") && action === "rotate") return this.turn(this.items.filter((m) => m.id > Number(id) && m.guessed), body.turns as number);
    if (action === "groups") {
      const undo = body.undo as SetUndo | undefined;
      if (undo) {
        for (const [itemId, [, old]] of Object.entries(undo.votes)) {
          const m = this.items.find((i) => i.id === Number(itemId))!;
          m.votes = { ...m.votes, [this.me.id]: old! };
          if (!old) delete m.votes[this.me.id];
        }
        this.groups[gid] = undo.resolved;
        return { ok: true };
      }
      const before: SetUndo = { votes: {}, resolved: this.groups[gid] };
      for (const m of this.items.filter((i) => i.group === Number(gid))) {
        const choice = (body.keep as number[]).includes(m.id) ? (body.choice as Choice) : "reject";
        before.votes[m.id] = [choice, m.votes[this.me.id] ?? null];
        m.votes = { ...m.votes, [this.me.id]: choice };
      }
      this.groups[gid] = true;
      return { undo: before };
    }
    if (action === "finish") {
      Object.assign(this.trip, { finished: true, album_verified: false });
      for (const m of this.items) m.made = [m.votes[this.me.id] === "maybe" ? "" : (m.votes[this.me.id] ?? ""), m.o, m.frame];
      return { job: this.job("finish", { album: 2, share: 1, rejected: 1, check_crop: 1, in_google: ["G1.jpg"], problems: [], folder: "/Trips/Test trip" }) };
    }
    if (action === "undo") {
      this.trip.finished = false;
      for (const m of this.items) m.made = null;
      return { kept_edited: ["/Trips/Test trip/Album/P1.jpg"] };
    }
    if (action === "trash") {
      this.space = { ...this.space, rejects: 0, rejected_count: 0 };
      return { trashed: 2, problems: [] };
    }
    if (action === "cleanup") {
      if (!this.space.album_verified) return "Confirm the Google Photos album first";
      if (body.start) return { job: this.job("check", { ids: [1, 2, 3], skipped: 1, bytes: 2.5e9, token: "t0", trashed: this.trashed }) };
      const step = Number(String(body.token).slice(1)) + 1;
      if (body.answer !== (step === 3 ? this.trip.name : "yes")) return "Not confirmed";
      return step === 3 ? { step, job: this.job("erase", { deleted: 3, problems: [] }) } : { step, token: `t${step}` };
    }
    return "Not found";
  }

  private handle = async (route: Route) => {
    if (this.offline) return route.abort();
    const request = route.request();
    const url = new URL(request.url());
    if (url.pathname.startsWith("/files/")) {
      const [, , id, name] = url.pathname.split("/");
      if (!url.searchParams.has("v")) throw new Error(`No version in ${url}`);
      if (name === "play" || this.broken.has(Number(id))) return route.fulfill({ status: 404 });
      return route.fulfill({ contentType: "image/svg+xml", body: picture(Number(id), name) });
    }
    const path = url.pathname.replace("/api/", "");
    if (!this.signedIn && path !== "pair") return route.fulfill({ status: 401, json: { error: "Pair this device first" } });
    if (request.method() !== "GET") {
      if (request.headers()["content-type"] !== "application/json") return route.fulfill({ status: 415, json: { error: "JSON only" } });
      this.requests.push({ path, body: request.postDataJSON() });
    }
    const answer = this.answer(path, request.method(), request.postDataJSON() ?? {});
    return typeof answer === "string" ? route.fulfill({ status: 400, json: { error: answer } }) : route.fulfill({ json: answer });
  };

  async connect(page: Page) {
    await page.route(/\/(api|files)\//, this.handle);
  }
}

export const test = base.extend<{ mac: Mac; learned: boolean }>({
  /** Whether this device has seen the swiping lesson. */
  learned: [true, { option: true }],
  mac: [
    async ({ page, learned }, use) => {
      if (learned) await page.addInitScript(() => localStorage.setItem("trip-sorter:learned", "1"));
      const mac = new Mac();
      await mac.connect(page);
      await use(mac);
    },
    { auto: true },
  ],
});

export { expect } from "@playwright/test";

export const card = (page: Page) => page.getByTestId("card");

type Touch = (type: "touchStart" | "touchMove" | "touchEnd", points: [number, number][]) => Promise<unknown>;

/**
 * Fingers on the screen. Chrome gets real touches. Playwright can't send those to WebKit,
 * so there the page gets the pointer events that touches would cause.
 */
export async function touches(page: Page): Promise<Touch> {
  if (page.context().browser()?.browserType().name() === "chromium") {
    const session = await page.context().newCDPSession(page);
    return (type, points) => session.send("Input.dispatchTouchEvent", { type, touchPoints: points.map(([x, y], id) => ({ x, y, id })) });
  }
  await page.evaluate(() => {
    Element.prototype.setPointerCapture = () => {};
  });
  let before: [number, number][] = [];
  return async (type, points) => {
    await page.evaluate(
      ({ before, points }) => {
        const target = document.querySelector("[data-testid=card]") ?? document.body;
        const send = (name: string, [x, y]: number[], id: number) =>
          (document.elementFromPoint(x, y)?.closest("[data-testid=card]") ?? target).dispatchEvent(
            new PointerEvent(name, { bubbles: true, cancelable: true, pointerId: id + 10, pointerType: "touch", isPrimary: id === 0, button: name === "pointermove" ? -1 : 0, clientX: x, clientY: y }),
          );
        points.forEach((p, id) => send(before[id] ? "pointermove" : "pointerdown", p, id));
        before.forEach((p, id) => points[id] || send("pointerup", p, id));
      },
      { before, points },
    );
    before = points;
  };
}

export async function drag(page: Page, dx: number, dy: number) {
  const box = (await card(page).boundingBox())!;
  const [x, y] = [box.x + box.width / 2, box.y + box.height / 2];
  await page.mouse.move(x, y);
  await page.mouse.down();
  await page.mouse.move(x + dx / 2, y + dy / 2, { steps: 4 });
  await page.mouse.move(x + dx, y + dy, { steps: 4 });
  await page.mouse.up();
}
