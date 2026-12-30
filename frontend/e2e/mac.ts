import { test as base, type Locator, type Page, type Route } from "@playwright/test";
import type { Account, AirDrop, Archives, Choice, CollectionsAnswer, Developed, Division, Divisions, Downloads, Folder, Google, Https, InstagramPlan, Item, Job, Journey, Look, Looks, MapAnswer, Mode, Named, Notice, PartsAnswer, Person, Picking, Place, SavedVote, SearchAnswer, SearchStatus, SetUndo, Source, Space, TidyDrive, Trip, Turned, WhoAnswer } from "../lib/api";
import type { AssistantSettings } from "../lib/assistant";
import { correctedAt, saidAt, type Camera, type ClocksAnswer } from "../lib/clock";
import { decision, isKept, type Change } from "../lib/media";
import type { Known } from "../lib/send";
import type { Amounts, Reference } from "../lib/match";
import type { Crop, Share, ShareAnswer, Story, Where } from "../lib/share";
import type { Tone } from "../lib/tone";
import { wholeSize, type Trim } from "../lib/trim";

const COLORS = ["#8a5a44", "#4f6d7a", "#7a7a3f", "#6b4f7a", "#3f7a5c", "#a0683f"];

const picture = (id: number, name: string) =>
  `<svg xmlns="http://www.w3.org/2000/svg" width="600" height="400"><rect width="600" height="400" fill="${COLORS[id % COLORS.length]}"/><text x="40" y="220" font-size="90" fill="#fff">${id} ${name}</text></svg>`;

/** One decision for a photo, by whom and what it's called. */
type Step = { choice: Choice | ""; by: number; tag: string };

const OWNER: Person = { id: 1, name: "Sam", role: "owner" };
const VOTER: Person = { id: 2, name: "Alex", role: "voter" };

/** The time here, without a zone, as the Mac writes it. In UTC it would be another day around midnight. */
const now = () => new Date(Date.now() - new Date().getTimezoneOffset() * 60000).toISOString().slice(0, 19);

/** Stands in for the backend: same addresses, same shapes, everything in memory. */
export class Mac {
  signedIn = true;
  /** Other trips with the same folder. */
  sharesFolder: string[] = [];
  /** What the owner hasn't seen yet. */
  notices: Notice[] = [];
  offline = false;
  me = OWNER;
  code = "ABCD2345";
  people = [OWNER, VOTER];
  trip = { id: 1, name: "Test trip", finished: false, album_url: "", album_verified: false };
  sources: Source[] = [{ id: 1, kind: "card", label: "Card", managed: true, count: 6, problems: [] }];
  items: Item[] = [];
  groups: Record<string, boolean> = {};
  jobs: Job[] = [];
  space: Space = {
    originals: 9e9,
    rejects: 1.5e9,
    album: 2e8,
    album_files: 143,
    titles: 0,
    share: 1e7,
    previews: 5e7,
    linked: 0,
    free: 1e11,
    disk: 5e11,
    rejected_count: 2,
    rejected_size: 1.5e9,
    rejected_unconfirmed: 0,
    removable: 3,
    leftovers: 0,
    card_hidden: [],
    locked: "",
    later: 0,
    only_there: 0,
    rejects_there: 0,
    linked_rejects: { places: [], stay: [], count: 0, size: 0, token: "" },
    album_verified: false,
  };
  /** Drives that are connected, and where the trip was archived. */
  archives: Archives = {
    cant: "",
    drives: [],
    archives: [],
    sizes: { album: { files: 143, bytes: 2e8 }, originals: { files: 420, bytes: 9e9 } },
    left_out: { unsure: 1, unsorted: 2, later: 0 },
    on_camera: 0,
    offered: null,
    others: [],
  };
  google: Google = { configured: false, connected: false, account: "" };
  uploadResult: Job["result"] = { album_url: "https://photos.google.com/album/1", uploaded: 140, already: 3, removed: 0, count: 143, bytes: 2e8, problems: [] };
  division: Divisions = {
    by: "",
    made: null,
    changed: 0,
    parts: [],
    days: [
      { folder: "01 Friday 1 May", count: 1 },
      { folder: "02 Saturday 2 May", count: 1 },
    ],
  };
  instagram: InstagramPlan = { hdr: true, photos: 0, counts: { feed: 0, reels: 0, stories: 0 }, feed: [1440, 1800], story: [1440, 2560], clips: [], changed: 0 };
  dropbox: Account = { configured: true, connected: false, name: "", callback: "http://localhost:3000/api/sources/dropbox/callback" };
  /** For choosing in Google Photos. Uploading has its own sign-in, in `google`. */
  picker: Account = { configured: true, connected: false, name: "", callback: "http://127.0.0.1:8000/api/sources/google/callback" };
  picking: Picking = { page: "https://photos.google.com/picker/1", session: "s1", picked: false, every: 0.1 };
  pickerProblem = "";
  drive: Account = { configured: true, connected: false, name: "", callback: "http://127.0.0.1:8000/api/sources/drive/callback" };
  /** The folder in Google Drive the trip came from, and what was asked to do there. */
  tidy: TidyDrive = {
    configured: true, connected: false, account: "", open: 0, album: 3,
    folders: [{ id: 2, label: "Lisbon", url: "https://drive.google.com/drive/folders/1lisbon", rejected: 2, gone: 0, trash: { photos: 0, files: 0, since: null }, finished: null }],
  };
  canGo: Job["result"] = { photos: 2, files: 3, bytes: 24e6, shared: 0, last: 0, problems: [] };
  /** Why Google Drive doesn't answer, or nothing. */
  driveProblem = "";
  /** Folders in Google Drive by their ID or link. Nothing is the top. */
  inDrive: Record<string, Folder> = {
    "": { folders: [{ id: "root", name: "My Drive" }, { id: "shared", name: "Shared with me" }], photos: 0, whole: false },
    shared: { folders: [], photos: 0, whole: false },
    root: { folders: [{ id: "1lisbon", name: "Lisbon" }], photos: 0 },
    "1lisbon": { folders: [{ id: "1day2", name: "Day 2" }], photos: 212 },
    "1day2": { folders: [], photos: 40 },
    "https://drive.google.com/drive/folders/1lisbon": { folders: [], photos: 212, id: "1lisbon", name: "Lisbon" },
  };
  /** Folders in Dropbox by their ID. Nothing is the top. */
  cloud: Record<string, Folder> = {
    "": { folders: [{ id: "id:1", name: "Camera Uploads" }, { id: "id:2", name: "Trips" }], photos: 0 },
    "id:1": { folders: [], photos: 38 },
    "id:2": { folders: [{ id: "id:3", name: "Lisbon" }], photos: 0 },
    "id:3": { folders: [], photos: 1 },
  };
  downloads: Downloads = { folder: "Downloads", days: ["2026-05-01", "2026-05-03"], found: [] };
  airdrop: AirDrop = { folder: "", deliveries: [] };
  importResult: Job["result"] = { added: 4, duplicates: 1, problems: [] };
  /** What phones sent, by its ID, and what to say about it. */
  received = new Map<string, { name: string; size: number; have: number }>();
  outcome: Partial<Known> = {};
  inviteWorks = true;
  /** The import of what phones send was stopped. */
  paused = false;
  /** People found in the photos: which faces are whose. A face has the id of its photo. */
  found: { id: number; name: string; of: number[]; maybe?: number }[] = [];
  finding: WhoAnswer["job"] | "off" = "off";
  /** Places and activities. Without a name they're suggestions. */
  parts: Named[] = [];
  partsChanged = false;
  collections: { id: number; name: string; section: boolean }[] = [];
  /** What a search finds, best first, by its words. */
  shows: Record<string, number[]> = {};
  search: SearchStatus = { on: true, left: 0, size: 0, job: null };
  /** The moving map. Its page is made for real by the backend, so here it only says that it's there. */
  journey: Journey = { land: false, missing: 21, near: "near", places: [], left: { photos: 0, loose: 0, lost: 0, nowhere: [] }, seconds: 30, video: true, made: [], job: null };
  looks: Look[] = [];
  /** Photos and presets Photoshop already put together, as "photo-look". And what it says instead, or about a photo without a person. */
  developed = new Set<string>();
  photoshop = "";
  nobody = new Set<number>();
  nearby: Looks["nearby"] = [];
  look: Trip["look"] = { id: null, strength: 100 };
  splitting: PartsAnswer["job"] | "off" = "off";
  /** Images that fail to load, by id. */
  broken = new Set<number>();
  /** Originals that are on a drive that isn't connected, by id. */
  missing = new Set<number>();
  /** Every change asked for, in order. */
  requests: { path: string; body: Record<string, unknown> }[] = [];

  mode: Mode = "everyone";
  /** Photos someone else is on. */
  others: number[] = [];
  /** The photos this phone last said it's on. */
  holding: number[] = [];
  revision = 1;
  private reset = 1;
  private known = new Map<number, { text: string; at: number }>();
  private knownGroups = "";

  /** What the owner arranged for Instagram. Without it, everything's on its own in the order it was taken. */
  posts?: number[][];
  stories?: Story[];
  crops: Share["crops"] = { feed: {}, story: {} };
  picks: Partial<Record<Where, number[]>> = {};
  /** Pictures that a place was matched to. The number of a photo names the one that was made of it. */
  references: Reference[] = [];
  /** What's sent can't be opened. WebKit doesn't tell a test what was in it. */ unreadable = false;
  matches: Partial<Record<Where, { ref: string; out: number[] } & Amounts>> = {};
  shareRevision = 0;
  shareChanged = false;
  /** Every matched photo that was asked for: which one, and how much of each. */ shown: string[] = [];
  /** The same for each small copy of a matched video, and what comes of asking for one. */
  played: string[] = [];
  copies: "made" | "being made" | "none" = "made";
  /** Whether the copies of videos follow the preview. */
  private shareAnswer(body: Record<string, unknown>): ShareAnswer | string {
    const on = (m: Item) => (m.decided === undefined ? m.votes[1] : m.decided?.choice) === "share" && !m.error;
    if (this.me.role !== "owner" && this.mode === "everyone" && this.items.some((m) => !this.vote(m.id))) return { wait: true };
    const about = this.items.filter(on);
    if (body.action === "crop") {
      const { id, where, crop } = body as { id: number; where: Where; crop: Crop | null };
      if (crop && "whole" in crop) this.crops[where][id] = { whole: true };
      else if (crop) this.crops[where][id] = { x: crop.x, y: crop.y, z: crop.z };
      else delete this.crops[where][id];
    }
    if (body.action === "pick") {
      if (body.seen !== this.shareRevision) return "This was just changed on another device. Take another look and try again.";
      if (body.ids) this.picks[body.where as Where] = body.ids as number[];
      else delete this.picks[body.where as Where];
    }
    if (body.action === "order") {
      if (body.seen !== this.shareRevision) return "This was just changed on another device. Take another look and try again.";
      if ("posts" in body) this.posts = (body.posts as number[][] | null) ?? undefined;
      if ("stories" in body) this.stories = (body.stories as Story[] | null) ?? undefined;
    }
    if (body.action === "match" || body.action === "leave") {
      if (body.seen !== this.shareRevision) return "This was just changed on another device. Take another look and try again.";
      const where = body.where as Where;
      const now = this.matches[where];
      if (body.action === "leave") {
        if (!now) return "Nothing is matched there now";
        now.out = [...now.out.filter((i) => i !== body.id), ...(body.out ? [body.id as number] : [])];
      } else if (body.match) this.matches[where] = { out: now?.out ?? [], ...(body.match as { ref: string } & Amounts) };
      else delete this.matches[where];
    }
    if (body.action) {
      this.shareRevision += 1;
      this.shareChanged = this.trip.finished;
    }
    const matched = (where: Where) => {
      const now = this.me.role === "owner" ? this.matches[where] : undefined;
      return now ? { ...now, gone: !!this.references.find((r) => r.ref === now.ref)?.gone, made: 1 } : null;
    };
    const goes = (where: Where) => about.filter((m) => this.picks[where]?.includes(m.id) ?? true);
    return {
      shared: about.map((m) => m.id),
      chosen: { feed: !!this.picks.feed, story: !!this.picks.story },
      posts: this.posts ?? goes("feed").map((m) => [m.id]),
      stories: this.stories ?? goes("story").map((m) => ({ photos: [m.id], layout: "", lines: null, gap: true })),
      crops: structuredClone(this.crops),
      about: Object.fromEntries(about.map((m) => [m.id, { subject: m.face, around: "#203040" }])),
      match: { feed: matched("feed"), story: matched("story") },
      revision: this.shareRevision,
      sizes: { feed: [400, 500], story: [900, 1600], grid: [3, 4], covered: { top: 0.14, bottom: 0.13 }, seconds: 1, most: 20, closest: 5, space: 0.011, space_color: "#ffffff", least: 0.15 },
      layouts: [
        { key: "columns-1-1", bands: [0.5, 0.5], cells: [[1], [1]] },
        { key: "rows-1-1", bands: [0.5, 0.5], cells: [[1], [1]] },
        { key: "rows-1-1-1", bands: [0.3333, 0.3333, 0.3333], cells: [[1], [1], [1]] },
        { key: "rows-1-2", bands: [0.6, 0.4], cells: [[1], [0.5, 0.5]] },
        { key: "rows-2-2", bands: [0.5, 0.5], cells: [[0.5, 0.5], [0.5, 0.5]] },
        { key: "rows-2-2-2", bands: [0.3333, 0.3333, 0.3333], cells: [[0.5, 0.5], [0.5, 0.5], [0.5, 0.5]] },
      ],
    };
  }

  assistants: AssistantSettings = { on: false, changes: false, setup: { command: "/opt/homebrew/bin/uv", args: ["--directory", "/Trip Sorter/mcp-server", "run", "server.py"], env: {} }, log: [], older: 0 };

  constructor(count = 6) {
    for (let id = 1; id <= count; id++) this.items.push(this.item(id));
  }

  item(id: number, changes: Partial<Item> = {}): Item {
    return {
      id,
      kind: "photo",
      file: `P${id}.jpg`,
      taken: `2026-05-01T10:00:${String(id).padStart(2, "0")}`,
      w: 6000,
      h: 4000,
      v: 1,
      group: null,
      soft: false,
      sharp: 0.1,
      faces: 0,
      face: [0.4, 0.4, 0.1, 0.1],
      guessed: false,
      unsure: false,
      seconds: null,
      error: "",
      state: "active",
      place: false,
      source: 1,
      who: [],
      in: [],
      part: null,
      votes: {},
      mine: "",
      o: 1,
      shift: 0,
      made: null,
      live: false,
      frame: null,
      color: null,
      look: { id: null, strength: 100, own: false, key: "", tone: null, trim: null },
      log: "",
      ...changes,
    };
  }

  change(id: number, changes: Partial<Item>) {
    Object.assign(
      this.items.find((m) => m.id === id)!,
      changes,
    );
  }

  vote(id: number) {
    return this.items.find((m) => m.id === id)?.votes[this.me.id] ?? null;
  }

  split() {
    this.mode = "split";
    for (const m of this.items) Object.assign(m, { decided: null, stuck: false });
    this.reset = ++this.revision;
  }

  /** What someone on another phone does. */
  decide(id: number, person: number, choice: Choice, tag = `p${person}-${id}-${choice}`) {
    this.change(id, { decided: { choice, by: person, tag }, ...(person !== OWNER.id && isKept(choice) && { rescued: true }), votes: { ...this.items.find((m) => m.id === id)!.votes, [person]: choice } });
  }

  addLook(changes: Partial<Look> = {}) {
    const id = this.looks.length + 1;
    this.looks.push({ id, key: `k${id}`, name: `Look ${id}`, file: `Look_${id}.cube`, takes: "rec709", said: "Its notes say “Rec.709 gamma 2.4”", size: "33 points, 3D", trips: 0, photos: 0, ...changes });
    return id;
  }

  /** What a look does to a photo's copies, the way the Mac works it out. */
  private dress(m: Item) {
    const picked = m.look!.own ? m.look! : this.look!;
    const look = this.looks.find((l) => l.id === picked.id);
    const { own, tone, trim } = m.look!;
    const dressed = look && picked.strength && (look.takes === "applelog" ? m.log === "apple" : look.takes.startsWith("adobe") ? m.file.endsWith(".NEF") : look.takes) ? `${look.key}${look.takes.startsWith("adobe") ? `:${look.takes}` : ""}:${picked.strength}` : "";
    const key = [dressed, trim && `trim1:${trim.angle}:${trim.box.join(":")}`, tone && `tone1:${tone.brightness}:${tone.contrast}:${tone.curve}`].filter(Boolean).join("+");
    m.look = { ...picked, own, tone, trim, key };
  }

  private lookAnswer(body: Record<string, unknown>) {
    const look = this.looks.find((l) => l.id === body.id);
    let added: number | null = null;
    if (body.action === "add") {
      added = this.addLook({ name: "Hill", file: "Hill.cube" });
      this.nearby = this.nearby.filter((f) => f.path !== body.path);
    }
    if (body.action === "name") look!.name = body.name as string;
    if (body.action === "takes") look!.takes = body.takes as Look["takes"];
    if (body.action === "remove") this.looks = this.looks.filter((l) => l !== look);
    return { looks: this.looks, nearby: this.nearby, problems: [], added } satisfies Looks;
  }

  /** Whatever a test did to the photos becomes a change to tell about. */
  private notice() {
    const groups = JSON.stringify(this.groups);
    const changed = this.items.filter((m) => this.known.get(m.id)?.text !== JSON.stringify(m));
    const gone = [...this.known.keys()].filter((id) => !this.items.some((m) => m.id === id));
    if (!changed.length && !gone.length && groups === this.knownGroups) return;
    this.revision += 1;
    if (gone.length || groups !== this.knownGroups) this.reset = this.revision;
    for (const m of changed) this.known.set(m.id, { text: JSON.stringify(m), at: this.revision });
    for (const id of gone) this.known.delete(id);
    this.knownGroups = groups;
  }

  /** What this person may know about a photo. */
  private seen = (m: Item): Item => ({ ...m, mine: this.called(m), ...(this.me.role === "owner" ? { rescued: !!m.rescued } : { votes: m.votes[this.me.id] ? m.votes : {}, rescued: false, look: null, made: null }) });
  /** What this person's vote is called. */
  private called = (m: Item) => (m.votes[this.me.id] ? (this.tags.get(`${this.me.id} ${m.id}`) ?? "") : "");

  /** How many choices were made in sets, so each has a name of its own. */
  private sets = 0;
  /** Every decision there was for a photo, the newest last. An empty choice opened it again. */
  private steps = new Map<number, Step[]>();
  /** What each vote that came from a page was called, and who keeps a photo from going to the Trash. */
  private tags = new Map<string, string>();
  private rescuer = new Map<number, number>();

  /** Also what a test decided by itself. */
  private stepsOf({ id, decided }: Item): Step[] {
    const steps = this.steps.get(id) ?? [];
    const now = steps.at(-1);
    if (decided) return now?.tag === decided.tag ? steps : [...steps, decided];
    return now?.choice ? [] : steps;
  }

  /** The decisions after a change, or nothing if the one there stands. */
  private resolve(steps: Step[], { choice, tag, seen = [], undo }: Change): Step[] | null {
    const now = steps.at(-1);
    const me = this.me.id;
    const firm = !!choice && choice !== "maybe";
    const mine: Step = { choice: firm ? choice : "", by: me, tag: tag ?? "" };
    if (undo) {
      if (now && now.tag !== tag && !seen.includes(now.tag)) return null;
      const there = !!tag && steps.some((s) => s.tag === tag);
      let left = steps;
      for (let last = left.at(-1); last && last.tag !== tag && (there || seen.includes(last.tag)) && (tag || last.choice); last = left.at(-1)) {
        if (last.by !== me) {
          if (there || !tag) return null;
          break;
        }
        left = left.slice(0, -1);
      }
      if (!tag || there) return left;
      return firm ? [...left, mine] : null;
    }
    if (steps.some((s) => s.tag === tag)) return steps;
    if (now?.choice && !seen.includes(now.tag)) return null;
    if (firm) return now?.choice === choice ? steps : [...steps, mine];
    return !now?.choice || (choice === null && now.by !== me) ? steps : [...steps, mine];
  }

  /** Saves a choice by the same rules as the real one. `tests/mac.test.ts` compares them. */
  private save(item: Item, change: Change): SavedVote {
    const { choice, tag, seen = [], undo, saw } = change;
    const me = this.me.id;
    const split = item.decided !== undefined;
    const [has, name] = [item.votes[me] ?? null, this.called(item)];
    if (saw && (has !== saw.choice || name !== (saw.choice ? saw.tag : "")) && !(name && [tag, ...seen].includes(name))) {
      // They chose again on another device, which this phone didn't know.
      const told = choice !== has && choice !== saw.choice;
      return { votes: this.seen(item).votes, mine: name, ...(split && { split: { decided: item.decided!, stuck: !!item.stuck, kept: told } }), ...(told && !item.decided && { newer: true }) };
    }
    const before = split ? this.stepsOf(item) : [];
    const after = split ? this.resolve(before, change) : before;
    const vote = item.votes[me] ?? null;
    const called = this.tags.get(`${me} ${item.id}`) ?? "";
    const late = undo ? !(vote && (!called || seen.includes(called))) && change.from !== vote : before.slice(0, -1).some((s) => s.tag === tag) && !(vote && called === tag);
    if (!late) {
      item.votes = { ...item.votes, [me]: choice as Choice };
      if (!choice) delete item.votes[me];
      this.tags.set(`${me} ${item.id}`, undo ? "" : (tag ?? ""));
    }
    if (after) this.steps.set(item.id, after);
    if (item.rescued && !this.rescuer.has(item.id)) this.rescuer.set(item.id, VOTER.id);
    const now = after?.at(-1);
    if (split && after) item.decided = now?.choice ? { ...now, choice: now.choice } : null;
    if (after !== before && now && now.by !== OWNER.id && isKept(now.choice || null)) this.rescuer.set(item.id, now.by);
    if (!late && after && choice === "reject" && !undo && (!saw || saw.rescued) && (me === OWNER.id || this.rescuer.get(item.id) === me)) this.rescuer.delete(item.id);
    item.rescued = this.rescuer.has(item.id);
    if (!split) return { votes: this.seen(item).votes, mine: this.called(item) };
    item.stuck = !item.decided && Object.values(item.votes).filter((c) => c === "maybe").length > 1;
    return { votes: this.seen(item).votes, mine: this.called(item), split: { decided: item.decided!, stuck: item.stuck, kept: !after }, ...(!after && !item.decided && { newer: true }) };
  }

  sent(path: string) {
    return this.requests.filter((r) => r.path === path).map((r) => r.body);
  }

  job(kind: Job["kind"], result: Job["result"]) {
    const job: Job = { id: this.jobs.length + 1, kind, state: "running", done: 1, total: 2, message: "", error: "", result: {} };
    this.jobs.unshift(job);
    // Done by the second time the page asks.
    let asked = 0;
    Object.defineProperty(job, "state", { enumerable: true, get: () => (asked++ > 0 ? "done" : "running") });
    Object.defineProperty(job, "result", { enumerable: true, get: () => (asked > 1 ? result : {}) });
    return job.id;
  }

  private correct({ action, who, into, faces = [], name }: { action: string; who: number; into: number; faces: number[]; name: string }) {
    const person = this.found.find((p) => p.id === who);
    const other = this.found.find((p) => p.id === into);
    if (action === "find") this.finding = { state: "running", done: 2, total: 6, error: "" };
    if (action === "name") person!.name = name;
    if (action === "merge") other!.of.push(...person!.of);
    if (action === "merge" || action === "ignore") this.found = this.found.filter((p) => p !== person);
    if (["remove", "move", "split"].includes(action)) for (const p of this.found) p.of = p.of.filter((f) => !faces.includes(f));
    if (action === "move") other!.of.push(...faces);
    if (action === "split") this.found.push({ id: 90 + this.found.length, name: "", of: faces });
    this.found = this.found.filter((p) => p.of.length);
    for (const m of this.items) m.who = this.found.filter((p) => p.name && p.of.includes(m.id)).map((p) => p.id);
  }

  private correctParts({ action, part, into, media = [], name = "" }: { action: string; part: number; into: number; media: number[]; name: string }) {
    const same = this.parts.find((p) => p.name && p.name === name.trim() && p.id !== part);
    const move = (from: (m: Item) => boolean, to: number | null) => this.items.filter(from).forEach((m) => (m.part = to));
    if (action === "find") this.splitting = { state: "running", error: "" };
    if (action === "name" && !same) this.parts.find((p) => p.id === part)!.name = name.trim();
    if (action === "merge" || (action === "name" && same)) move((m) => this.placed(m) === part, same?.id ?? into);
    if (action === "remove") move((m) => this.placed(m) === part, null);
    if (action === "take") move((m) => media.includes(m.id), null);
    if (action === "put") {
      if (!part && !same) this.parts.push({ id: 50 + this.parts.length, name: name.trim() });
      move((m) => media.includes(m.id), part || (same?.id ?? this.parts.at(-1)!.id));
    }
    for (const [id, to] of this.guesses) if (this.parts.find((p) => p.id === to)?.name) this.change(id, { part: to });
    if (action !== "find") this.parts = this.parts.filter((p) => this.items.some((m) => this.placed(m) === p.id));
  }
  /** Photos of a suggestion. The list of photos doesn't mention a part before it has a name. */
  guesses = new Map<number, number>();
  /** What else is known about a part. */
  about = new Map<number, Partial<PartsAnswer["parts"][number]>>();
  clocks: PartsAnswer["clocks"] = [];
  places = true;
  /** Answers for each thing a map was asked for, by its address without the width. A message is a problem. */
  maps: Record<string, Partial<MapAnswer> | string> = {};
  private map(query: URLSearchParams): MapAnswer | string {
    const { wide, ...ask } = Object.fromEntries(query);
    if (!Number(wide)) throw new Error("A map needs a width");
    const found = this.maps[new URLSearchParams(ask).toString()] ?? { map: null };
    return typeof found === "string" ? found : { map: { key: "m1", w: 400, h: 300 }, pins: [], ...found };
  }
  private placed = (m: Item) => m.part ?? this.guesses.get(m.id) ?? null;

  private partsAnswer(): PartsAnswer {
    const parts = this.parts.map((p) => {
      const own = this.items.filter((m) => this.placed(m) === p.id);
      return { ...p, count: own.length, days: [...new Set(own.map((m) => m.taken!.slice(0, 10)))], from: own[0].taken, to: own.at(-1)!.taken, album: "", near: "", why: "place" as const, ...this.about.get(p.id), photos: own.slice(0, 4).map(({ id, v, color }) => ({ id, v, color })) };
    });
    return { on: this.splitting !== "off", parts, left: this.items.filter((m) => this.placed(m) === null).length, places: this.places, clocks: this.clocks, job: this.splitting === "off" ? null : this.splitting };
  }

  private clockHint(): Trip["clock"] {
    const it = this.cameras.find((c) => c.hint);
    return it ? { photo: it.ids[0], name: it.name ?? "iPhone 16", seconds: it.hint!.seconds } : null;
  }
  /** The cameras, by who took what. Without any it's all one. */
  cameras: (Pick<Camera, "ids"> & Partial<Camera>)[] = [];
  private clocksAnswer({ photo, seconds, since = null, until = null }: { photo?: number; seconds?: number | null; since?: string | null; until?: string | null }): ClocksAnswer {
    if (!this.cameras.length) this.cameras = [{ ids: this.items.map((m) => m.id) }];
    const it = photo === undefined ? undefined : this.cameras.find((c) => c.ids.includes(photo));
    if (it) Object.assign(it, { seconds, since: seconds ? since : null, until: seconds ? until : null, hint: null });
    let moved = 0;
    for (const m of this.items.filter((m) => it?.ids.includes(m.id))) {
      const [said, taken] = [saidAt(m), correctedAt(m, { seconds: seconds ?? 0, since, until })];
      if (taken === saidAt({ ...m, shift: 0 })) continue;
      Object.assign(m, { taken, shift: taken === said ? 0 : seconds });
      moved++;
    }
    this.items.sort((a, b) => (a.taken! < b.taken! ? -1 : a.taken! > b.taken! ? 1 : a.id - b.id));
    return { cameras: this.cameras.map((c) => ({ photo: c.ids[0], name: "iPhone 16", number: "", source: "", seconds: null, since: null, until: null, hint: null, ...c })), moved };
  }

  private collect({ action, collection, name = "", media = [], on }: { action?: string; collection?: number; name?: string; media?: number[]; on?: boolean }): CollectionsAnswer {
    let it = this.collections.find((c) => (collection ? c.id === collection : c.name === name.trim()));
    if (action === "put" && !it) this.collections.push((it = { id: 70 + this.collections.length, name: name.trim(), section: true }));
    for (const m of this.items.filter((m) => media.includes(m.id))) m.in = action === "put" ? [...new Set([...m.in, it!.id])] : m.in.filter((c) => c !== it!.id);
    if (action === "name") it!.name = name.trim();
    if (action === "section") it!.section = on!;
    if (action === "remove") {
      this.collections = this.collections.filter((c) => c !== it);
      for (const m of this.items) m.in = m.in.filter((c) => c !== it!.id);
    }
    return { collections: this.collections.map((c) => ({ ...c, count: this.items.filter((m) => m.in.includes(c.id)).length, album: "" })), made: it?.id ?? null };
  }

  private turned = ({ id, v, w, h, o, face, faces, soft, guessed, unsure, frame, color }: Item): Turned => ({ id, v, w, h, o, face, faces, soft, guessed, unsure, frame, color });

  private turn(items: Item[], turns: number) {
    const right = [1, 6, 3, 8];
    for (const { id, w, h, v, o } of items) this.change(id, { guessed: false, unsure: false, v: v + Number(turns > 0), o: right[(right.indexOf(o) + turns) % 4], ...(turns % 2 && { w: h, h: w }) });
    return { media: items.map(this.turned) };
  }

  private travel(method: string, body: Record<string, unknown>): object {
    const j = this.journey;
    if (method === "GET") return j;
    if (body.action === "search") return { towns: body.name === "Sintra" ? [{ name: "Sintra", country: "Portugal", near: "", at: [0.474, 0.383] }] : [] };
    if (body.action === "squares") return { drawn: 2 };
    if (body.action === "land") Object.assign(j, { land: true, job: { id: 9, kind: "land", what: null, state: "running", done: 1, total: 4, message: "Getting the map", error: "" } });
    if (body.action === "make") j.job = { id: 9, kind: "journey", what: body.what as "page", state: "running", done: 1, total: 4, message: "", error: "" };
    if (body.action === "remove") j.made = j.made.filter((m) => m.what !== body.what);
    if (body.action === "change") {
      if (body.near) j.near = body.near as Journey["near"];
      for (const p of j.places) {
        if ((body.parts as number[] | undefined)?.includes(p.id)) p.out = body.out as boolean;
        if (body.part === p.id && "how" in body) p.how = body.how as "car";
        if (body.part === p.id && "spot" in body) Object.assign(p, { placed: !!body.spot, by_hand: !!body.spot });
        for (const m of p.photos) if ((body.media as number[] | undefined)?.includes(m.id)) m.out = body.out as boolean;
      }
    }
    return j;
  }

  https: Https = { address: "", until: null, possible: true, old: false };

  /** A photo as a reference, or a picture that was sent. Its glow and grain are where the controls start. */
  private keep(name: number): Reference {
    const ref = String(name).padStart(24, "0");
    const kept = { ref, glow: 20, grain: 10, gone: false, made: 1 };
    this.references = [kept, ...this.references.filter((r) => r.ref !== ref)];
    return kept;
  }

  private answer(path: string, method: string, body: Record<string, unknown>, query: URLSearchParams): object | string {
    const [, id, action, gid] = path.split("/");
    const owner = this.me.role === "owner";
    if (path === "pair") {
      if (body.code !== this.code) return "That code is wrong or has expired. Ask for a new one.";
      this.signedIn = true;
      return this.me;
    }
    if (path === "me") return this.me;
    if (path === "https") {
      if (body.action) Object.assign(this.https, body.action === "on" ? { address: "https://my-mac.local:3443", until: "2029-03-30", old: false } : { address: "", until: null });
      return this.https;
    }
    if (path === "trips/1/size") return { photos: 240000 * this.items.length, videos: 9000000 * this.items.filter((m) => m.kind === "video").length };
    if (path === "people") return method === "GET" ? { people: [{ ...OWNER, devices: 1 }], address: "http://192.168.1.5:3000" } : { person: VOTER, code: this.code, address: "http://192.168.1.5:3000" };
    if (path === "assistant") {
      const it = this.assistants;
      if (body.action === "on" || body.action === "off") Object.assign(it, { on: body.action === "on", changes: false });
      if (body.action === "changes") it.changes = body.allowed === true;
      if (body.action === "undo") Object.assign(it.log.find((c) => c.id === body.change)!, { undone: true, can_undo: false });
      return { name: "Assistant", ...it, ...(body.action === "undo" && { left: 1 }) };
    }
    if (path === "trips") return { trips: [{ id: 1, name: this.trip.name, total: this.items.length, left: this.items.filter((m) => !this.vote(m.id)).length, cover: this.items[0] ? this.turned(this.items[0]) : null, finished: this.trip.finished, uploaded: this.trip.album_verified }] };
    if (path === "trips/1/journey/preview") return { page: "<!DOCTYPE html><p>The journey itself</p>" };
    if (path === "trips/1/journey") return this.travel(method, body);
    if (path === "trips/1") return { ...this.trip, color: this.items[0]?.color ?? null, mode: this.mode, ready: this.items.length, clock: owner ? this.clockHint() : null, shares_folder: owner ? this.sharesFolder : [], notices: owner ? this.notices : [], jobs: this.jobs, people: this.people, who: this.found.filter((p) => p.name).map(({ id, name }) => ({ id, name })), sources: this.sources.map((s) => ({ again: false, ...s, problems: owner ? s.problems : [] })), parts: this.parts.filter((p) => p.name), parts_changed: this.partsChanged, collections: this.collections.map(({ id, name }) => ({ id, name })), look: owner ? this.look : null, share_changed: owner && this.shareChanged };
    if (path === "trips/1/share") return this.shareAnswer(body);
    if (path === "trips/1/parts") {
      if (body.action) this.correctParts(body as Parameters<Mac["correctParts"]>[0]);
      return this.partsAnswer();
    }
    if (path === "trips/1/search") {
      if (body.words !== undefined) {
        const likely = this.shows[body.words as string] ?? [];
        return { on: this.search.on, ids: this.search.on ? [...likely, ...this.items.map((m) => m.id).filter((m) => !likely.includes(m))] : [], likely: this.search.on ? likely.length : 0, left: this.search.left } satisfies SearchAnswer;
      }
      if (body.action === "on") this.search = { on: true, left: 6, size: 659, job: { state: "running", done: 120, total: 659, message: "download", error: "" } };
      if (body.action === "off") this.search = { on: false, left: 0, size: 659, job: null };
      return this.search;
    }
    if (path === "trips/1/clocks") return this.clocksAnswer(body as Parameters<Mac["clocksAnswer"]>[0]);
    if (path === "trips/1/collections") return this.collect(body as Parameters<Mac["collect"]>[0]);
    if (path === "references") return method === "POST" ? this.keep(body.media as number) : { references: this.references.filter((r) => !r.gone) };
    if (path === "looks") return this.lookAnswer(body);
    if (path === "trips/1/adjust") {
      const ids = body.ids as number[];
      const photos = this.items.filter((m) => ids.includes(m.id) && m.kind === "photo");
      for (const m of photos) {
        if ("trim" in body) {
          const [w, h] = wholeSize(m.w, m.h, m.look!.trim);
          const trim = body.trim as Trim | null;
          Object.assign(m, { v: m.v + 1, w: Math.round(w * (trim?.box[2] ?? 1)), h: Math.round(h * (trim?.box[3] ?? 1)) });
          m.look = { ...m.look!, trim };
          // They were made on what the photo was before.
          for (const crops of Object.values(this.crops)) delete crops[m.id];
        }
        if ("tone" in body) m.look = { ...m.look!, tone: body.tone as Tone | null };
        this.dress(m);
      }
      return { left: ids.length - photos.length };
    }
    if (path === "trips/1/look") {
      const picked = { id: (body.look as number | null) ?? null, strength: (body.strength as number) ?? 100 };
      if (!body.ids) this.look = picked;
      for (const m of this.items) {
        if ((body.ids as number[] | undefined)?.includes(m.id)) m.look = { ...m.look!, ...picked, own: !body.follow };
        this.dress(m);
      }
      return { left: 0 };
    }
    if (path === "trips/1/map") return this.map(query);
    if (path === "trips/1/media") {
      this.notice();
      return { media: this.items.map(this.seen), groups: this.groups, me: this.me.id, mode: this.mode, revision: this.revision };
    }
    if (path === "trips/1/changes") {
      this.notice();
      const since = Number(query.get("since"));
      const common = { revision: this.revision, ...(query.has("hold") && this.mode === "split" && { others: this.others }) };
      if (query.has("hold")) this.holding = query.get("hold")!.split(",").filter(Boolean).map(Number);
      if (since < this.reset) return { ...common, full: true };
      const media = this.items.filter((m) => this.known.get(m.id)!.at > since).map(this.seen);
      return media.length ? { ...common, media, gone: [], groups: this.groups } : common;
    }
    if (path === "trips/1/who") {
      if (body.action) this.correct(body as Parameters<Mac["correct"]>[0]);
      const people = this.found.map(({ of, maybe = null, ...p }) => ({ ...p, media: of.length, faces: of.slice(0, 4), maybe }));
      return { on: this.finding !== "off", people, left: 0, job: this.finding === "off" ? null : this.finding } satisfies WhoAnswer;
    }
    if (path.startsWith("trips/1/who/")) return { faces: this.found.find((p) => p.id === Number(gid))!.of.map((id) => ({ id, media: id })) };
    if (path === "faces" && method === "DELETE") {
      this.found = [];
      this.finding = "off";
      return { ok: true };
    }
    if (path === "trips/1/mode") {
      if (method === "GET") return { mine: this.items.filter((m) => m.votes[1] && m.votes[1] !== "maybe").length, theirs: this.items.filter((m) => !m.votes[1] && m.votes[2]).length, unsure: 0 };
      if (body.mode === "split") {
        this.split();
        for (const m of this.items) for (const p of [2, 1]) if (m.votes[p] && m.votes[p] !== "maybe") m.decided = { choice: m.votes[p], by: p, tag: `s${m.id}` };
      } else {
        this.mode = "everyone";
        for (const m of this.items) Object.assign(m, { decided: undefined, stuck: undefined });
        this.reset = ++this.revision;
      }
      return { mode: this.mode };
    }
    if (path === "choose") return { path: "/Pictures/Spring" };
    if (path === "connected") return { devices: [{ kind: "camera", id: "cam-1", name: "Test camera" }] };
    if (path === "trips/1/import") return { job: this.job("import", this.importResult) };
    if (path === "sources") {
      const about = { choose: "", link: false, frees: false };
      return { sources: [...(["phone", "airdrop", "card", "camera", "folder", "takeout"] as const).map((kind): Place => ({ ...about, kind, name: kind })), { ...about, kind: "dropbox", name: "Dropbox", account: this.dropbox }, { ...about, kind: "drive", name: "Google Drive", account: this.drive }, { ...about, kind: "google", name: "Google Photos", account: this.picker }] };
    }
    if (path === "sources/dropbox") {
      if (body.action === "setup") this.dropbox = { ...this.dropbox, configured: true };
      if (body.action === "disconnect") this.dropbox = { ...this.dropbox, connected: false, name: "" };
      if (body.action !== "connect") return this.dropbox;
      this.dropbox = { ...this.dropbox, connected: true, name: "sam@example.com" };
      // Dropbox's own page is skipped: it goes straight back to where it would send someone.
      return { page: "/trips/1/add?connected=dropbox" };
    }
    if (path === "sources/google") {
      if (body.action === "setup") this.picker = { ...this.picker, configured: true };
      if (body.action === "disconnect") this.picker = { ...this.picker, connected: false };
      if (body.action !== "connect") return this.picker;
      this.picker = { ...this.picker, connected: true };
      return { page: "/trips/1/add?connected=google" };
    }
    if (path === "trips/1/picker") {
      if (this.pickerProblem) return this.pickerProblem;
      if (method === "POST" && "over" in this.picking) this.picking = { page: "https://photos.google.com/picker/2", session: "s2", picked: false, every: 0.1 };
      return this.picking;
    }
    if (path === "sources/drive") {
      if (body.action === "setup") this.drive = { ...this.drive, configured: true };
      if (body.action === "disconnect") this.drive = { ...this.drive, connected: false, name: "" };
      if (body.action !== "connect") return this.drive;
      this.drive = { ...this.drive, connected: true, name: "sam@example.com" };
      return { page: "/trips/1/add?connected=drive" };
    }
    if (path === "sources/drive/folder") {
      const found = this.driveProblem ? undefined : this.inDrive[query.get("at") ?? ""];
      return found ?? (this.driveProblem || "That isn't a link to Google Drive. Open the folder there and copy its address");
    }
    if (path === "sources/dropbox/folder") return this.cloud[query.get("at") ?? ""];
    if (path.startsWith("jobs/")) {
      const job = this.jobs.find((j) => j.id === Number(id))!;
      job.state = job.state === "queued" ? "stopped" : "stopping";
      return { state: job.state };
    }
    if (path === "trips/1/airdrop") {
      if (method === "POST") this.airdrop = { ...this.airdrop, folder: (body.folder as string) || "/Users/sam/Downloads" };
      return this.airdrop.folder ? this.airdrop : { folder: "", deliveries: [] };
    }
    if (path === "trips/1/downloads") return this.downloads;
    if (path === "trips/1/invite") return { address: "http://192.168.1.5:3000/send?trip=1#pass" };
    if (path === "trips/1/send") {
      if (!this.inviteWorks) return "This link has expired. Scan the code on the Mac again.";
      const files = (body.files as { id: string; name: string; size: number }[]).map(({ id, name, size }): [string, Known] => {
        const file = this.received.get(id) ?? { name, size, have: 0 };
        this.received.set(id, file);
        return [id, { have: file.have, state: file.have === size ? "added" : "", ...(file.have === size && this.outcome) }];
      });
      return { trip: this.trip.name, piece: 1000, files: Object.fromEntries(this.paused ? files.filter(([, f]) => f.state) : files), stopped: this.paused };
    }
    if (path === "trips/1/notices") {
      this.notices = this.notices.filter((n) => !(body.seen as number[]).includes(n.id));
      return { notices: this.notices };
    }
    if (path === "trips/1/space") return this.space;
    if (path === "trips/1/drive") {
      const [folder] = this.tidy.folders;
      if (method === "GET") return query.has("list") ? { files: ["P1.jpg", "P2.NEF", "P2.xmp"] } : this.tidy;
      if (body.action === "connect") {
        Object.assign(this.tidy, { connected: true, account: "sam@example.com" });
        return { page: "/trips/1/finish?drive=connected" };
      }
      if (body.action === "disconnect") return Object.assign(this.tidy, { connected: false, account: "" });
      if (body.action === "check") return { job: this.job("drive-check", { ...this.canGo, source: 2, token: "exactly these" }) };
      if (body.action === "trash") {
        if (body.token !== "exactly these") return "That list is too old. Look at it again.";
        Object.assign(folder, { rejected: 0, trash: { photos: 2, files: 3, since: now() } });
        return { job: this.job("drive-trash", { source: 2, photos: 2, files: 3, bytes: 24e6, problems: [] }) };
      }
      if (body.action === "back") {
        Object.assign(folder, { rejected: 2, trash: { photos: 0, files: 0, since: null } });
        return { job: this.job("drive-back", { source: 2, back: 3, problems: [] }) };
      }
      if (body.action === "settle") {
        this.tidy.open = 0;
        return { job: this.job("drive-settle", { problems: [] }) };
      }
      folder.finished = { files: this.tidy.album, name: "Test trip", url: "https://drive.google.com/drive/folders/1made" };
      return { job: this.job("drive-add", { source: 2, added: this.tidy.album, already: 0, count: this.tidy.album, total: this.tidy.album, problems: [] }) };
    }
    if (path === "trips/1/archive") {
      const { drives, archives, sizes } = this.archives;
      if (method === "GET") return this.archives;
      if (body.action === "folder") return { drive: drives[0].id, folder: "Trips" };
      if (body.action === "show") return { ok: true };
      if (body.action === "check") {
        Object.assign(archives[0], { checked_at: now(), damage: [{ file: "Originals/P1.NEF", problem: "It isn't there anymore" }] });
        return { job: this.job("archive-check", { problems: archives[0].damage }) };
      }
      if (body.action === "remove") return { job: this.job("remove-check", { files: 400, bytes: 8e9, token: "t0", places: body.linked ? [{ folder: "/Users/test/Pictures/Trip", synced: "iCloud Drive", files: 12, size: 3e8 }] : [], problems: [{ file: "P9.NEF", problem: "It's a reject, so it isn't on the drive", left: true }] }) };
      if (body.action === "confirm") {
        const step = Number(String(body.token).slice(1)) + 1;
        if (step === 3 && body.answer !== "Test trip") throw new Error("Type the trip name exactly");
        if (step < 3) return { step, token: `t${step}` };
        archives[0].away = { files: 400, bytes: 8e9, lost: 0, without: [], needed: true };
        return { step, job: this.job("remove", { removed: 400, problems: [] }) };
      }
      if (body.action === "without") {
        Object.assign(archives[0].away, { lost: 0, without: [] });
        return { ok: true };
      }
      if (body.action === "instead") {
        archives[0].away = { files: 0, bytes: 0, lost: 0, without: [], needed: false };
        this.archives.offered = null;
        return { job: this.job("import", { added: 0, duplicates: 0, restored: 2, problems: [] }) };
      }
      if (body.action === "back") {
        archives[0].away = { files: 0, bytes: 0, lost: 0, without: [], needed: false };
        return { job: this.job("bring-back", { back: 400, problems: [] }) };
      }
      const drive = drives.find((d) => d.id === body.drive)!;
      drive.folder = String(body.folder);
      const { files } = sizes[body.originals ? "originals" : "album"];
      drive.left = { album: 0, originals: body.originals ? 0 : drive.left.originals };
      archives.unshift({ id: 1, drive: drive.id, name: drive.name, folder: `${body.folder}/Test trip`, connected: true, whole: true, files, originals: !!body.originals, archived_at: now(), checked_at: null, problems: [], damage: [], away: { files: 0, bytes: 0, lost: 0, without: [], needed: false } });
      return { job: this.job("archive", { copied: files }) };
    }
    if (path === "google") {
      if (body.action === "setup") this.google = { ...this.google, configured: true };
      if (body.action === "disconnect") this.google = { ...this.google, connected: false, account: "" };
      return body.action === "connect" ? { opened: true } : this.google;
    }
    if (action === "upload") {
      if (!this.trip.finished) return "Finish the trip first";
      this.trip.album_url = this.uploadResult.album_url!;
      this.trip.album_verified = this.space.album_verified = !this.uploadResult.problems!.length && !this.uploadResult.processing;
      return { job: this.job("upload", this.uploadResult) };
    }
    if (path === "votes") {
      const votes: Record<string, Item["votes"]> = {};
      const split: Record<string, SavedVote["split"]> = {};
      const mine: Record<string, string> = {};
      const newer: number[] = [];
      for (const { id: itemId, ...change } of body.votes as ({ id: number } & Change)[]) {
        const item = this.items.find((m) => m.id === itemId);
        // A photo that's gone is only missing from the answer.
        if (!item) continue;
        const saved = this.save(item, change);
        votes[itemId] = saved.votes;
        mine[itemId] = saved.mine;
        if (saved.newer) newer.push(itemId);
        if (saved.split) split[itemId] = saved.split;
      }
      return { votes, split, mine, newer };
    }
    if (path.startsWith("media/") && action === "vote")
      return this.save(
        this.items.find((m) => m.id === Number(id))!,
        body as Change,
      );
    if (path.startsWith("media/") && action === "frame") {
      const item = this.items.find((m) => m.id === Number(id))!;
      if (method === "GET") return { at: Array.from({ length: 30 }, (_, i) => i / 10), size: [1440, 1080], main: [4032, 3024], frame: item.frame };
      const seconds = body.seconds as number | null;
      Object.assign(item, { frame: seconds, v: item.v + 1, ...(seconds === null ? { w: 4032, h: 3024 } : { w: 1440, h: 1080 }) });
      return { media: [this.turned(item)] };
    }
    if (path.startsWith("media/") && action === "prepare") return this.missing.has(Number(id)) ? "The original isn't available on the Mac. If it's on a drive, connect it and try again." : { ok: true };
    if (path.startsWith("media/") && action === "open") {
      const item = this.items.find((m) => m.id === Number(id))!;
      return body.app === "files" ? { copy: null, folder: null } : { copy: item.file, folder: "Lisbon/Photos/Edited RAW" };
    }
    if (path.startsWith("media/") && action === "develop") {
      if (this.photoshop) return this.photoshop;
      this.developed.add(`${id}-${body.look}`);
      return { person: !this.nobody.has(Number(id)), plain: this.nobody.has(Number(id)) } satisfies Developed;
    }
    if (path === "media/rotate")
      return this.turn(
        this.items.filter((m) => (body.ids as number[]).includes(m.id)),
        body.turns as number,
      );
    if (path.startsWith("media/") && action === "rotate")
      return this.turn(
        this.items.filter((m) => m.id > Number(id) && m.guessed),
        body.turns as number,
      );
    if (action === "groups") {
      const undo = body.undo as SetUndo | undefined;
      if (undo) {
        for (const [itemId, [, old]] of Object.entries(undo.votes)) {
          this.save(
            this.items.find((i) => i.id === Number(itemId))!,
            { choice: old, tag: undo.tags[itemId], seen: [undo.made![itemId]], undo: true },
          );
        }
        this.groups[gid] = undo.resolved;
        return { ok: true };
      }
      const before = { votes: {}, tags: {}, made: {}, resolved: this.groups[gid] } as Required<SetUndo>;
      const kept: number[] = [];
      for (const m of this.items.filter((i) => i.group === Number(gid))) {
        const choice = (body.keep as number[]).includes(m.id) ? (body.choice as Choice) : "reject";
        if (m.decided && m.decided.by !== this.me.id) {
          kept.push(m.id);
          continue;
        }
        before.votes[m.id] = [choice, m.votes[this.me.id] ?? null];
        before.tags[m.id] = m.decided?.tag ?? null;
        before.made[m.id] = `g${gid}-${m.id}-${++this.sets}`;
        this.save(m, { choice, tag: before.made[m.id], seen: m.decided ? [m.decided.tag] : [] });
      }
      this.groups[gid] = true;
      return { undo: before, kept };
    }
    if (action === "instagram") {
      if (method === "POST") Object.assign(this.instagram.clips.find((c) => c.id === body.id)!, { slow: body.slow });
      const share = this.shareAnswer({});
      const kinds = "wait" in (share as object) || typeof share === "string" ? [] : (share as Share).posts.flat().map((id) => this.items.find((m) => m.id === id)?.kind);
      const counts = { feed: kinds.filter((k) => k === "photo").length, reels: kinds.filter((k) => k === "video").length, stories: typeof share === "object" && "stories" in share ? share.stories.flatMap((s) => s.photos).length : 0 };
      return { ...structuredClone(this.instagram), counts };
    }
    // The Mac always knows how a finished trip's album was divided.
    if (action === "finish" && method === "GET") return { ...this.division, made: this.trip.finished ? (this.division.made ?? "") : null };
    if (action === "finish") {
      const by = (body.by as Division) ?? this.division.by;
      this.division = { ...this.division, by, made: by, changed: 0 };
      this.space.titles = by ? this.division[by].length : 0;
      Object.assign(this.trip, { finished: true, album_verified: false });
      this.shareChanged = false;
      for (const m of this.items) {
        const choice = decision(m, OWNER.id);
        // A rejected one stays where it is when the app doesn't manage its folder.
        const there = isKept(choice) ? !m.error : choice === "reject" && this.sources.find((s) => s.id === m.source)?.managed;
        m.made = [there ? choice! : "", m.o, m.frame, m.look?.key ?? "", m.shift];
      }
      return { job: this.job("finish", { album: 2, share: 1, rejected: 1, check_crop: 1, in_google: ["G1.jpg"], problems: [], folder: "/Trips/Test trip" }) };
    }
    if (action === "folder") return { ok: true };
    if (action === "undo") {
      this.trip.finished = false;
      this.division.made = null;
      this.space.titles = 0;
      for (const m of this.items) m.made = null;
      return { kept_edited: ["/Trips/Test trip/Album/P1.jpg"] };
    }
    if (action === "trash") {
      if (body.linked) {
        const { count } = this.space.linked_rejects;
        this.space = { ...this.space, linked_rejects: { places: [], stay: [], count: 0, size: 0, token: "" } };
        return { trashed: count, problems: [] };
      }
      this.space = { ...this.space, rejects: 0, rejected_count: 0 };
      return { trashed: 2, problems: [] };
    }
    if (action === "cleanup") {
      if (!this.space.album_verified) return "Confirm the Google Photos album first";
      if (this.space.locked) return this.space.locked;
      if (body.formatted) {
        this.space = { ...this.space, card_hidden: [] };
        return { ok: true };
      }
      if (body.start) return { job: this.job("check", { ids: [1, 2, 3], count: 5, skipped: 1, bytes: 2.5e9, token: "t0" }) };
      const step = Number(String(body.token).slice(1)) + 1;
      if (body.answer !== (step === 3 ? this.trip.name : "yes")) return "Not confirmed";
      return step === 3 ? { step, job: this.job("erase", { deleted: 5, problems: [] }) } : { step, token: `t${step}` };
    }
    return "Not found";
  }

  handle = async (route: Route) => {
    if (this.offline) return route.abort();
    const request = route.request();
    const url = new URL(request.url());
    if (url.pathname.startsWith("/files/")) {
      const [, , id, name] = url.pathname.split("/");
      if (!url.searchParams.has("v")) throw new Error(`No version in ${url}`);
      if (name === "play" || this.broken.has(Number(id))) return route.fulfill({ status: 404 });
      const look = this.looks.find((l) => l.id === Number(name.split("-")[1]));
      if (name.startsWith("look-") && look?.takes.startsWith("adobe") && !this.developed.has(`${id}-${look.id}`)) return route.fulfill({ status: 404 });
      if (name.startsWith("match-")) {
        const item = this.items.find((m) => m.id === Number(id))!;
        const preset = this.looks.find((l) => l.id === item.look?.id && l.takes.startsWith("adobe"));
        if (preset && !this.developed.has(`${id}-${preset.id}`)) return route.fulfill({ status: 404, headers: { "Cache-Control": "no-store" } });
        const asked = `${id} ${["strength", "glow", "grain"].map((k) => url.searchParams.get(k)).join(" ")}`;
        if (url.searchParams.has("play")) {
          this.played.push(asked);
          while (this.copies === "being made") await new Promise((done) => setTimeout(done, 50));
          if (item.kind !== "video" || this.copies === "none") return route.fulfill({ status: 404, headers: { "Cache-Control": "no-store" } });
          return route.fulfill({ status: 206, contentType: "video/mp4", body: "" }).catch(() => {});
        }
        this.shown.push(asked);
      }
      return route.fulfill({ contentType: "image/svg+xml", body: picture(Number(id), name) });
    }
    const path = url.pathname.replace("/api/", "");
    if (/^faces\/\d+$/.test(path)) return route.fulfill({ contentType: "image/svg+xml", body: picture(Number(path.split("/")[1]), "face") });
    if (path.startsWith("trips/1/journey/square/")) return route.fulfill({ contentType: "image/svg+xml", body: picture(1, "square") });
    if (/^jobs\/9\/stop$/.test(path)) {
      this.journey.job!.state = "stopped";
      return route.fulfill({ json: { state: "stopping" } });
    }
    if (path === "trips/1/map/m1") return route.fulfill({ contentType: "image/svg+xml", body: picture(1, "map") });
    if (!this.signedIn && path !== "pair" && !path.startsWith("trips/1/send")) return route.fulfill({ status: 401, json: { error: "Pair this device first" } });
    if (path.startsWith("references/") && request.method() === "GET") return route.fulfill({ contentType: "image/svg+xml", body: picture(Number(path.split("/")[1]) % 7, "view") });
    if (path === "references/new") {
      if (request.headers()["content-type"] !== "application/octet-stream") return route.fulfill({ status: 415, json: { error: "Not a file" } });
      return route.fulfill(this.unreadable ? { status: 400, json: { error: "That picture can't be opened. Try a JPEG or a PNG." } } : { json: this.keep(5) });
    }
    if (request.method() === "PUT") {
      const file = this.received.get(path.split("/")[3])!;
      if (Number(url.searchParams.get("at")) === file.have) file.have += request.postDataBuffer()?.length ?? 0;
      return route.fulfill({ json: { have: file.have } });
    }
    if (request.method() !== "GET") {
      if (request.headers()["content-type"] !== "application/json") return route.fulfill({ status: 415, json: { error: "JSON only" } });
      this.requests.push({ path, body: request.postDataJSON() });
    }
    const answer = this.answer(path, request.method(), request.postDataJSON() ?? {}, url.searchParams);
    return typeof answer === "string" ? route.fulfill({ status: 400, json: { error: answer } }) : route.fulfill({ json: answer });
  };

  async connect(page: Page) {
    await page.route(/\/(api|files)\//, this.handle);
  }
}

export const test = base.extend<{ mac: Mac; learned: boolean; loupe: boolean }>({
  /** Whether similar shots open with the loupe, the way they do on a new device. */
  loupe: [false, { option: true }],
  /** Whether this device has seen the swiping lesson. */
  learned: [true, { option: true }],
  /** Looking for a text skips the line for screen readers, which says some of the same a moment later. `getByTestId("said")` finds that one. */
  page: async ({ page }, give) => {
    const shown = page.locator(":not([data-testid=said])");
    const locators: Locator = Object.getPrototypeOf(shown);
    for (const from of [page, locators]) {
      if (Object.hasOwn(from.getByText, "skips")) continue;
      const find = from.getByText;
      from.getByText = Object.assign(
        function (this: Page | Locator, ...what: Parameters<Page["getByText"]>) {
          const found: Locator = find.apply(this, what);
          return found.and(found.page().locator(":not([data-testid=said])"));
        },
        { skips: true },
      );
    }
    await give(page);
  },
  mac: [
    async ({ page, learned, loupe }, use) => {
      if (!loupe) await page.addInitScript(() => localStorage.getItem("trip-sorter:similar") ?? localStorage.setItem("trip-sorter:similar", "pairs"));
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

type Touch = (type: "touchStart" | "touchMove" | "touchEnd", points: [number, number][], at?: number) => Promise<unknown>;

/**
 * Fingers on the screen. Chrome gets real touches. Playwright can't send those to WebKit,
 * so there the page gets the pointer events that touches would cause.
 */
export async function touches(page: Page): Promise<Touch> {
  if (page.context().browser()?.browserType().name() === "chromium") {
    const session = await page.context().newCDPSession(page);
    return (type, points, at) => session.send("Input.dispatchTouchEvent", { type, touchPoints: points.map(([x, y], id) => ({ x, y, id })), timestamp: at && at / 1000 });
  }
  await page.evaluate(() => {
    Element.prototype.setPointerCapture = () => {};
  });
  let before: [number, number][] = [];
  return async (type, points, at) => {
    await page.evaluate(
      ({ before, points, at }) => {
        const target = document.querySelector("[data-testid=card]") ?? document.body;
        const send = (name: string, [x, y]: number[], id: number) => {
          const event = new PointerEvent(name, { bubbles: true, cancelable: true, pointerId: id + 10, pointerType: "touch", isPrimary: id === 0, button: name === "pointermove" ? -1 : 0, clientX: x, clientY: y });
          if (at) Object.defineProperty(event, "timeStamp", { value: at - performance.timeOrigin });
          (document.elementFromPoint(x, y)?.closest("[data-testid=card]") ?? target).dispatchEvent(event);
        };
        points.forEach((p, id) => send(before[id] ? "pointermove" : "pointerdown", p, id));
        before.forEach((p, id) => points[id] || send("pointerup", p, id));
      },
      { before, points, at },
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
