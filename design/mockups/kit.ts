// What both directions share: the invented trip, the choices, and a small app around four screens.
export type Choice = "reject" | "maybe" | "share" | "album";
export type Photo = { name: string; tall: boolean; full: string; thumb: string; /** Its most telling color: hue and strength. */ h: number; c: number; l: number };
export type Shot = { photo: number; round: number; day: number; time: string; part: number; mine: Choice | null; theirs: Choice | null; similar: number; soft: boolean; copied: boolean };
export type Data = { photos: Photo[]; shots: Shot[]; parts: { name: string; cover: string }[]; days: string[] };
export type Screen = "trip" | "sort" | "grid" | "finish";
export type Device = "phone" | "mac";
export type Direction = { css: string; screens: Record<Screen, (m: Mock) => string>; /** Movement or drawing that needs the page to be there. */ after?: (m: Mock) => void };

export const ORDER: Choice[] = ["reject", "maybe", "share", "album"];
export const LABEL: Record<Choice, string> = { reject: "No", maybe: "Not sure", share: "Share", album: "Album" };
export const ARROW: Record<Choice, string> = { reject: "←", maybe: "↓", share: "↑", album: "→" };
const KEYS: Record<string, Choice> = { ArrowLeft: "reject", ArrowDown: "maybe", ArrowUp: "share", ArrowRight: "album" };
export const n = (x: number) => x.toLocaleString("en-US");

const PATHS = {
  reject: "M6 6l12 12M18 6L6 18",
  maybe: "M8.5 9a3.5 3.5 0 1 1 5.6 2.8c-1.3 1-2.1 1.6-2.1 3.2M12 19v.01",
  share: "M12 3.6l2.6 5.4 5.9.8-4.3 4.1 1 5.9-5.2-2.8-5.2 2.8 1-5.9L3.5 9.8l5.9-.8z",
  album: "M5 12.5l4.5 4.5L19 7.5",
  back: "M15 5l-7 7 7 7",
  next: "M9 5l7 7-7 7",
  undo: "M8 5L4 9l4 4M4 9h10a5 5 0 0 1 0 10h-3",
  right: "M19 12a7 7 0 1 1-2.5-5.4M17 3v4h-4",
  left: "M5 12a7 7 0 1 0 2.5-5.4M7 3v4h4",
  save: "M12 4v11M7.5 10.5L12 15l4.5-4.5M5 19.5h14",
  plus: "M12 6v12M6 12h12",
  fit: "M7 3.5h10v17H7zM7 8h10M7 16h10",
  filter: "M4 7h16M7 12h10M10 17h4",
  trip: "M4 7.5h16v12H4zM9 7.5V5h6v2.5",
  similar: "M4 8.5h11.5V20H4zM8.5 8.5V4H20v11.5h-4.5",
  sort: "M7 4h10v16H7zM3.5 7v10M20.5 7v10",
  grid: "M4.5 4.5h6v6h-6zM13.5 4.5h6v6h-6zM4.5 13.5h6v6h-6zM13.5 13.5h6v6h-6z",
  finish: "M12 4a8 8 0 1 0 0 16 8 8 0 0 0 0-16zM8.5 12.2l2.4 2.4 4.6-4.8",
  more: "M6 12h.01M12 12h.01M18 12h.01",
  lock: "M7 11V8a5 5 0 0 1 10 0v3M5.5 11h13v9h-13z",
};
export type IconName = keyof typeof PATHS;
export const icon = (name: IconName, size = 22) =>
  `<svg viewBox="0 0 24 24" width="${size}" height="${size}" fill="${name === "share" ? "currentColor" : "none"}" stroke="currentColor" stroke-width="${name === "more" ? 3 : 1.75}" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="${PATHS[name]}"/></svg>`;

export let data: Data;
export const setData = (d: Data) => (data = d);
export const photoOf = (s: Shot) => data.photos[s.photo];
export const find = (name: string) => data.photos.findIndex((p) => p.name === name);
/** Repeats of a photo are cut another way, so the trip looks as large as it is. */
export const pic = (s: Shot, size: "full" | "thumb" = "thumb", alt = "") => `<img class="r${s.round}" src="${photoOf(s)[size]}" alt="${alt}" draggable="false">`;
export const plain = (name: string, size: "full" | "thumb" = "full") => `<img src="${data.photos[find(name)][size]}" alt="" draggable="false">`;
export const kept = (c: Choice | null) => c === "album" || c === "share";
export const count = (shots: Shot[]) => {
  const c = { reject: 0, maybe: 0, share: 0, album: 0, todo: 0 };
  for (const s of shots) c[s.mine ?? "todo"]++;
  return c;
};
/** Photos in rows of one height, each in its own shape. Every row but the last is as wide as the page. */
export function rows(shots: Shot[], width: number, height: number, gap: number) {
  const out: { shot: Shot; w: number }[][] = [];
  let row: { shot: Shot; w: number }[] = [];
  const heights: number[] = [];
  const shape = (s: Shot) => (photoOf(s).tall ? 0.75 : 1.5);
  let sum = 0;
  const close = (last: boolean) => {
    const h = Math.min((width - gap * (row.length - 1)) / sum, last ? height : Infinity);
    heights.push(h);
    out.push(row.map((r) => ({ ...r, w: r.w * h })));
    [row, sum] = [[], 0];
  };
  for (const shot of shots) {
    row.push({ shot, w: shape(shot) });
    sum += shape(shot);
    if (sum * height + gap * (row.length - 1) >= width) close(false);
  }
  if (row.length) close(true);
  return out.map((r, i) => ({ h: heights[i], shots: r }));
}

export const BASE = `
:host { display:block; width:100%; height:100%; }
* , *::before, *::after { box-sizing:border-box; }
.app { position:relative; width:100%; height:100%; overflow:hidden; color:#f5f5f6; background:#0b0b0c; font:16px/24px -apple-system, BlinkMacSystemFont, system-ui, sans-serif; font-variant-numeric:tabular-nums; -webkit-font-smoothing:antialiased; user-select:none; -webkit-user-select:none; text-align:left;
  --reject:#ff9b8a; --maybe:#d6d8db; --share:#ffcf66; --album:#8fe0ac; --ink:#141414; --muted:#a5a6ab; --accent:#a9c8f0; }
h1,h2,h3,p,ul,ol,dl,dd { margin:0; padding:0; font-weight:inherit; font-size:inherit; } ul,ol { list-style:none; }
button { font:inherit; color:inherit; background:none; border:0; padding:0; cursor:pointer; text-align:inherit; touch-action:manipulation; }
:focus-visible { outline:2px solid var(--accent); outline-offset:2px; }
img { display:block; width:100%; height:100%; object-fit:cover; -webkit-user-drag:none; }
.crop { overflow:hidden; display:block; }
.r1 { transform:scaleX(-1) scale(1.25); transform-origin:50% 60%; } .r2 { transform:scale(1.45); transform-origin:75% 40%; } .r3 { transform:scaleX(-1) scale(1.12); } .r4 { transform:scale(1.6); transform-origin:20% 70%; } .r5 { transform:scaleX(-1) scale(1.38); transform-origin:50% 30%; }
.scroll { position:absolute; inset:0; overflow-y:auto; overflow-x:hidden; overscroll-behavior:contain; scrollbar-width:none; } .scroll::-webkit-scrollbar { display:none; }
[data-choice=reject] { --choice:var(--reject); } [data-choice=maybe] { --choice:var(--maybe); } [data-choice=share] { --choice:var(--share); } [data-choice=album] { --choice:var(--album); }
.muted { color:var(--muted); } .small { font-size:13px; line-height:20px; }
.strip { display:block; width:100%; }
.card { position:absolute; touch-action:none; cursor:grab; overflow:hidden; will-change:transform; } .card:active { cursor:grabbing; }
.fly { position:absolute; inset:0; pointer-events:none; z-index:3; overflow:hidden; }
.note { position:absolute; z-index:40; left:50%; top:76px; translate:-50% 0; width:max-content; max-width:86%; padding:12px 18px; border-radius:22px; background:#f5f5f6; color:#141414; font-size:14px; line-height:20px; font-weight:600; text-align:center; }
`;

const reduced = () => matchMedia("(prefers-reduced-motion: reduce)").matches;

/** One mockup: a phone or a Mac showing one direction, with choices of its own. */
export class Mock {
  root: ShadowRoot;
  app: HTMLElement;
  shots: Shot[];
  history: { at: number; was: Choice | null }[] = [];
  at: number;
  show: Choice | "todo" | "all" = "all";
  part = -1;
  selecting = new Set<number>();
  /** Steps of finishing: folders, Google, camera. */
  done = 0;
  working = 0;
  by = 1;
  open = "";
  w = 0;
  h = 0;
  /** Where the grid was scrolled to. */
  private scrolled = 0;
  private timer = 0;

  constructor(host: HTMLElement, readonly dir: Direction, readonly device: Device, public screen: Screen, all = false) {
    this.shots = data.shots.map((s) => ({ ...s, mine: s.mine ?? (all ? (s.theirs ?? "album") : null) }));
    this.at = this.shots.findIndex((s) => !s.mine);
    this.root = host.attachShadow({ mode: "open" });
    this.root.innerHTML = `<style>${BASE}${dir.css}</style><div class="app ${device}" tabindex="-1"></div>`;
    this.app = this.root.querySelector(".app")!;
    this.root.addEventListener("click", (e) => this.press(e as MouseEvent));
    this.root.addEventListener("pointerdown", (e) => this.grab(e as PointerEvent));
    this.app.addEventListener("keydown", (e) => {
      if (this.screen !== "sort") return;
      if (KEYS[e.key]) this.choose(KEYS[e.key]);
      else if (e.key === "z") this.undo();
      else return;
      e.preventDefault();
    });
    this.app.addEventListener("scroll", (e) => (e.target as Element).classList.contains("photos") && (this.scrolled = (e.target as Element).scrollTop), true);
    new ResizeObserver(() => {
      const { clientWidth: w, clientHeight: h } = host;
      if (w && h && (w !== this.w || h !== this.h)) {
        [this.w, this.h] = [w, h];
        this.render();
      }
    }).observe(host);
  }

  get current() {
    return this.shots[this.at] as Shot | undefined;
  }
  next(from = this.at, own = this.part) {
    return this.shots.findIndex((s, i) => i > from && !s.mine && (own < 0 || s.part === own));
  }
  get visible() {
    return this.shots.filter((s) => (this.show === "all" || (s.mine ?? "todo") === this.show) && (this.part < 0 || s.part === this.part));
  }

  render(keepScroll = false) {
    if (!this.w) return;
    const top = this.app.querySelector(".scroll")?.scrollTop ?? 0;
    this.app.innerHTML = this.dir.screens[this.screen](this);
    const scroller = this.app.querySelector(".scroll");
    if (scroller && keepScroll) scroller.scrollTop = top;
    else if (scroller?.classList.contains("photos") && this.scrolled) scroller.scrollTop = this.scrolled;
    this.app.querySelectorAll<HTMLCanvasElement>("canvas.strip").forEach((c) => this.draw(c));
    this.dir.after?.(this);
  }

  go(screen: Screen) {
    this.screen = screen;
    this.open = "";
    if (screen === "sort" && (this.at < 0 || this.current?.mine)) this.at = this.next(-1);
    this.render();
    if (!reduced()) this.app.animate([{ opacity: 0.3 }, { opacity: 1 }], { duration: 140 });
    this.app.focus({ preventScroll: true });
  }

  say(text: string) {
    this.app.querySelector(".note")?.remove();
    this.app.insertAdjacentHTML("beforeend", `<p class="note" role="status">${text}</p>`);
    clearTimeout(this.timer);
    this.timer = window.setTimeout(() => this.app.querySelector(".note")?.remove(), 2200);
  }

  private press(e: MouseEvent) {
    const t = (e.composedPath()[0] as Element).closest<HTMLElement>("[data-go],[data-do]");
    if (!t) return;
    const { go, do: act, value = "" } = t.dataset;
    if (go) {
      if (t.dataset.part) this.part = Number(t.dataset.part);
      if (t.dataset.show) this.show = t.dataset.show as Choice;
      if (go === "sort" && t.dataset.part) this.at = this.next(-1);
      return this.go(go as Screen);
    }
    if (act === "choose") this.choose(value as Choice);
    if (act === "undo") this.undo();
    if (act === "show") {
      this.show = this.show === value ? "all" : (value as Choice);
      this.scrolled = 0;
      this.render();
    }
    if (act === "part") {
      this.part = this.part === Number(value) ? -1 : Number(value);
      this.scrolled = 0;
      this.render();
    }
    if (act === "by") {
      this.by = Number(value);
      this.render(true);
    }
    if (act === "open") {
      this.open = this.open === value ? "" : value;
      this.render(true);
    }
    if (act === "run") this.run();
    if (act === "none") this.say(value || "Not part of this mockup");
  }

  /** Pretends to do a step of finishing, with its progress. */
  private run() {
    if (this.working) return;
    this.working = 0.02;
    this.render(true);
    const step = setInterval(() => {
      this.working += 0.035;
      if (this.working < 1) {
        this.app.querySelectorAll<HTMLElement>("[data-fill]").forEach((b) => (b.style.transform = `scaleX(${this.working})`));
        this.app.querySelectorAll<HTMLElement>("[data-made]").forEach((b) => (b.textContent = n(Math.round(this.working * Number(b.dataset.made)))));
        return;
      }
      clearInterval(step);
      this.working = 0;
      this.done += 1;
      this.render(true);
    }, 90);
  }

  choose(choice: Choice, from?: DOMRect | null) {
    const shot = this.current;
    if (!shot) return;
    this.fly(choice, from);
    this.history.push({ at: this.at, was: shot.mine });
    shot.mine = choice;
    const next = this.next();
    this.at = next >= 0 ? next : this.next(-1);
    this.render();
  }

  undo() {
    const last = this.history.pop();
    if (!last) return this.say("Nothing to undo yet");
    const choice = this.shots[last.at].mine!;
    this.shots[last.at].mine = last.was;
    this.at = last.at;
    this.render();
    const card = this.app.querySelector<HTMLElement>(".card");
    if (card && !reduced()) card.animate([{ transform: this.away(choice), opacity: 0.6 }, { transform: "none", opacity: 1 }], { duration: 260, easing: "cubic-bezier(.2,.9,.2,1)" });
  }

  private away = (c: Choice) => ({ reject: "translate(-120%, 4%) rotate(-8deg)", album: "translate(120%, 4%) rotate(8deg)", share: "translate(0, -120%)", maybe: "translate(0, 120%)" })[c];

  private fly(choice: Choice, dragged?: DOMRect | null) {
    const card = this.app.querySelector<HTMLElement>(".card");
    if (!card || reduced()) return;
    const copy = card.cloneNode(true) as HTMLElement;
    const start = card.style.transform || "none";
    void dragged;
    const layer = document.createElement("div");
    layer.className = "fly";
    layer.append(copy);
    this.root.append(layer);
    copy.animate([{ transform: start, opacity: 1 }, { transform: this.away(choice), opacity: 0.4 }], { duration: 230, easing: "cubic-bezier(.3,.1,.6,1)", fill: "forwards" }).onfinish = () => layer.remove();
  }

  private grab(e: PointerEvent) {
    const card = (e.composedPath()[0] as Element).closest<HTMLElement>(".card");
    if (!card || !this.app.contains(card) || e.button) return;
    // The mockup can be shown smaller than it is, and a finger moves in real pixels.
    const scale = this.app.getBoundingClientRect().width / this.w;
    const [x, y] = [e.clientX, e.clientY];
    card.setPointerCapture(e.pointerId);
    const toward = (dx: number, dy: number): Choice | undefined => (Math.max(Math.abs(dx), Math.abs(dy)) < 36 ? undefined : Math.abs(dx) > Math.abs(dy) ? (dx > 0 ? "album" : "reject") : dy < 0 ? "share" : "maybe");
    let hint: Choice | undefined;
    const move = (m: PointerEvent) => {
      const [dx, dy] = [(m.clientX - x) / scale, (m.clientY - y) / scale];
      card.style.transform = `translate(${dx}px, ${dy}px) rotate(${dx / 40}deg)`;
      hint = toward(dx, dy);
      if (hint) this.app.dataset.hint = hint;
      else delete this.app.dataset.hint;
    };
    const up = (m: PointerEvent) => {
      card.removeEventListener("pointermove", move);
      delete this.app.dataset.hint;
      const far = Math.hypot(m.clientX - x, m.clientY - y) / scale > 80;
      if (hint && far && m.type === "pointerup") return this.choose(hint);
      const from = card.style.transform;
      card.style.transform = "";
      if (from && !reduced()) card.animate([{ transform: from }, { transform: "none" }], { duration: 260, easing: "cubic-bezier(.2,1.3,.4,1)" });
    };
    card.addEventListener("pointermove", move);
    card.addEventListener("pointerup", up, { once: true });
    card.addEventListener("pointercancel", up, { once: true });
  }

  /** A tick for each photo. Height says what was chosen. Color says it too, or is the photo's own. */
  private draw(canvas: HTMLCanvasElement) {
    const { colors = "choice", part = "", day = "" } = canvas.dataset;
    const [w, h] = [canvas.clientWidth, canvas.clientHeight];
    const k = Math.max(2, devicePixelRatio || 1);
    [canvas.width, canvas.height] = [w * k, h * k];
    const pen = canvas.getContext("2d")!;
    pen.scale(k, k);
    const own = this.shots.map((s, i) => ({ s, i })).filter(({ s }) => (part === "" || s.part === Number(part)) && (day === "" || s.day === Number(day)));
    const breaks = own.filter(({ s }, i) => i && s.day !== own[i - 1].s.day).length;
    const gap = 4;
    const step = (w - breaks * gap) / own.length;
    const heights = { share: 1, album: 0.72, maybe: 0.48, reject: 0.22, todo: colors === "photo" ? 0.72 : 0.22 };
    const theme = getComputedStyle(this.app);
    let x = 0;
    own.forEach(({ s, i }, at) => {
      if (at && s.day !== own[at - 1].s.day) x += gap;
      const kind = s.mine ?? "todo";
      const tall = heights[kind] * h;
      const p = photoOf(s);
      if (colors === "photo") {
        pen.fillStyle = `oklch(${Math.min(0.82, Math.max(0.5, p.l + 0.18))} ${Math.min(0.16, p.c * 1.5 + 0.02)} ${p.h})`;
        pen.globalAlpha = s.mine ? 1 : 0.38;
      } else pen.fillStyle = s.mine ? theme.getPropertyValue(`--${s.mine}`) : "#55555a";
      pen.fillRect(x, h - tall, Math.max(step - (step > 3 ? 1 : 0.15), 0.7), tall);
      pen.globalAlpha = 1;
      if (i === this.at && this.screen === "sort") {
        pen.fillStyle = "#fff";
        pen.fillRect(x - 0.5, 0, 2, h);
      }
      x += step;
    });
  }
}
