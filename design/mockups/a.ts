// Direction A. The look of today, with the photos and the next step brought forward. Changes no rule.
import { ARROW, count, data, icon, kept, LABEL, n, ORDER, photoOf, pic, plain, type Direction, type IconName, type Mock, type Shot } from "./kit";

const css = `
.app { --surface:#1c1c1e; --raised:#2c2c2f; --line:rgb(245 245 246 / .1); --glass:rgb(20 21 23 / .6); --rim:inset 0 0 0 1px rgb(255 255 255 / .14); --on:#48484c; }
.glass { background:var(--glass); -webkit-backdrop-filter:blur(24px) saturate(1.6); backdrop-filter:blur(24px) saturate(1.6); box-shadow:var(--rim); color:#fff; }
.round { display:grid; place-items:center; flex:none; width:48px; height:48px; border-radius:24px; }
.round:disabled > svg { opacity:.4; }
h1 { font-size:34px; line-height:40px; font-weight:700; letter-spacing:-.022em; }
h2 { font-size:22px; line-height:28px; font-weight:650; letter-spacing:-.012em; }
.top { position:absolute; z-index:6; top:12px; left:12px; right:12px; display:flex; align-items:center; gap:8px; } .top > .gap { flex:1; }
.nav { position:absolute; z-index:6; left:12px; right:12px; bottom:12px; display:flex; padding:4px; border-radius:32px; }
.nav button { flex:1; height:56px; border-radius:28px; display:grid; justify-items:center; align-content:center; gap:2px; font-size:12px; line-height:16px; font-weight:500; } .nav [aria-current] { background:var(--on); font-weight:600; }
.mac .nav { top:12px; bottom:auto; left:50%; right:auto; translate:-50% 0; padding:2px; border-radius:24px; } .mac .nav button { height:44px; padding:0 18px; font-size:14px; line-height:20px; } .mac .nav svg { display:none; }

/* Trip */
.cover { height:352px; overflow:hidden; } .cover img { object-position:50% 40%; }
.sheet { position:relative; margin-top:-28px; padding:24px 0 112px; border-radius:28px 28px 0 0; background:#0b0b0c; } .sheet > * { padding-left:20px; padding-right:20px; }
.sub { margin-top:2px; color:var(--muted); font-size:15px; }
.when { position:relative; margin-top:18px; } .when canvas { height:44px; } .when ol { display:flex; justify-content:space-between; margin-top:6px; color:var(--muted); font-size:12px; line-height:16px; }
.next { display:flex; align-items:center; gap:14px; width:100%; margin:20px 0 0; padding:8px 20px 8px 8px; border-radius:22px; background:#f5f5f6; color:var(--ink); font-size:18px; font-weight:650; } .next:active { transform:scale(.98); } .next .crop { width:72px; height:56px; border-radius:15px; } .next span:nth-child(2) { flex:1; } .next small { font-size:14px; font-weight:500; color:#4c4c50; }
.then { margin:8px 0 0; } .then li + li button { border-top:1px solid var(--line); } .then button { display:flex; align-items:center; gap:14px; width:100%; min-height:56px; font-weight:550; } .then button > span:nth-child(2) { flex:1; } .then button > :last-child { color:var(--muted); font-weight:400; font-size:15px; }
.dot { width:24px; height:24px; border-radius:12px; box-shadow:inset 0 0 0 2px #6b6b70; display:grid; place-items:center; } .dot.on { background:var(--album); box-shadow:none; color:var(--ink); }
.places { margin-top:36px; padding:0 !important; } .places > h2 { padding:0 20px 4px; } .place { display:block; width:100%; padding:14px 0 10px; }
.place .row { display:flex; gap:3px; height:112px; overflow:hidden; padding-left:20px; } .place .row .crop { flex:none; height:112px; } .place .row .crop:first-child { border-radius:14px 0 0 14px; }
.place .words { display:flex; align-items:baseline; gap:10px; padding:10px 20px 0; } .place .words strong { font-size:17px; font-weight:650; } .place .words :last-child { margin-left:auto; }
.place canvas { height:12px; margin:8px 20px 0; width:calc(100% - 40px); }
.more { margin-top:32px; } .more ul { margin-top:8px; border-radius:16px; background:var(--surface); } .more li + li { border-top:1px solid var(--line); } .more button { display:flex; justify-content:space-between; align-items:center; width:100%; min-height:56px; padding:0 16px; font-weight:550; } .more button span { color:var(--muted); font-size:13px; font-weight:400; }
.mac .two { display:grid; grid-template-columns:400px minmax(0,1fr); gap:48px; max-width:1376px; margin:0 auto; padding:84px 32px 48px; } .mac .two > div:first-child > * { padding-left:0; padding-right:0; } .mac .next { padding:8px 20px 8px 8px !important; } .mac h1 { font-size:44px; line-height:50px; }
.mac .big { height:440px; border-radius:24px; overflow:hidden; } .mac .big img { object-position:50% 38%; }
.mac .places { display:grid; grid-template-columns:repeat(3,minmax(0,1fr)); gap:28px 20px; margin-top:28px; } .mac .place { padding:0; } .mac .place .row { padding:0; border-radius:16px; height:150px; } .mac .place .row .crop { flex:1 1 auto; height:150px; border-radius:0 !important; } .mac .place .words { padding:10px 0 0; } .mac .place canvas { margin:8px 0 0; width:100%; }

/* Sort */
.stage { position:absolute; inset:0; overflow:hidden; } .back { position:absolute; inset:-8%; } .back img { filter:blur(36px) saturate(1.25) brightness(.62); }
.after { position:absolute; overflow:hidden; visibility:hidden; opacity:.5; } .app[data-hint] .after { visibility:visible; }
.says { flex:1; min-width:0; padding:7px 18px 9px; border-radius:24px; font-size:13px; line-height:18px; font-weight:550; text-align:center; } .says canvas { height:12px; margin-top:3px; }
.under { position:absolute; z-index:5; left:12px; right:12px; bottom:12px; display:grid; gap:8px; } .tools { display:flex; align-items:center; gap:8px; } .tools .mid { flex:1; display:flex; justify-content:center; }
.alike { display:flex; align-items:center; gap:10px; height:48px; padding:0 16px 0 6px; border-radius:24px; font-size:14px; font-weight:600; } .alike .crop { width:36px; height:36px; border-radius:18px; } .alike .crop + .crop { margin-left:-24px; box-shadow:0 0 0 2px #1a1b1d; } .blurry { height:48px; padding:0 16px; border-radius:24px; font-size:14px; font-weight:550; line-height:48px; }
.bar { display:flex; padding:6px; border-radius:30px; } .bar button { position:relative; flex:1; height:68px; border-radius:24px; display:grid; justify-items:center; align-content:center; gap:3px; font-size:13px; line-height:18px; font-weight:500; } .bar button:active { background:var(--on); } .bar .undo { flex:.86; } .bar .undo:disabled { opacity:.4; }
.bar em { position:absolute; top:4px; right:50%; margin-right:-26px; width:18px; height:18px; border-radius:9px; background:#f5f5f6; color:var(--ink); font:600 11px/18px -apple-system,system-ui; text-align:center; }
.app[data-hint] .bar [data-choice] { opacity:.5; } ${ORDER.map((c) => `.app[data-hint=${c}] .bar [data-choice=${c}]`).join(",")} { background:var(--choice); color:var(--ink); opacity:1; }
.mac .rail { position:absolute; z-index:5; top:50%; right:12px; translate:0 -50%; width:88px; flex-direction:column; } .mac .rail button { flex:none; height:84px; } .mac .rail .undo { height:64px; } .mac .rail kbd { font:inherit; color:#fff; }
.mac .corner { position:absolute; z-index:5; right:32px; display:grid; gap:8px; } .mac .line { position:absolute; z-index:5; left:12px; right:112px; bottom:8px; } .mac .line canvas { height:14px; }
.mac .tl { position:absolute; z-index:5; left:12px; top:12px; display:flex; gap:8px; } .mac .tl .says { padding:0 18px; line-height:48px; }
.end { position:absolute; inset:0; display:grid; align-content:center; justify-items:center; gap:12px; padding:24px; text-align:center; }

/* Grid */
.photos { padding:72px 0 92px; } .day { position:sticky; z-index:3; top:0; display:flex; align-items:center; gap:8px; height:0; } .head { padding:14px 16px 10px; } .head h2 { font-size:20px; line-height:26px; } .head p { color:var(--muted); font-size:13px; line-height:18px; }
.tiles { display:grid; grid-template-columns:repeat(3,1fr); gap:2px; } .mac .tiles { grid-template-columns:repeat(6,1fr); gap:3px; } .tile { position:relative; aspect-ratio:1; overflow:hidden; background:var(--raised); } .tile[data-choice=reject] img { opacity:.32; }
.mark { position:absolute; right:6px; bottom:6px; width:22px; height:22px; border-radius:11px; display:grid; place-items:center; background:var(--choice); color:var(--ink); } .tile[data-choice=reject] .mark { background:#2c2c2f; color:var(--reject); }
.low { position:absolute; z-index:6; left:12px; right:12px; bottom:12px; display:flex; gap:8px; } .low .round { width:60px; height:60px; border-radius:30px; } .tabs { flex:1; min-width:0; display:flex; padding:4px; border-radius:30px; } .tabs button { flex:1 1 auto; min-width:44px; height:52px; white-space:nowrap; letter-spacing:-.01em; border-radius:26px; font-size:12px; line-height:16px; font-weight:550; text-align:center; } .tabs span { display:block; font-weight:400; } .tabs [aria-pressed=true] { background:var(--on); }
.title { height:48px; padding:0 18px; border-radius:24px; line-height:48px; font-weight:650; font-size:15px; }
.mac .side { position:absolute; z-index:4; left:0; top:0; bottom:0; width:248px; padding:84px 16px 16px; background:#131315; overflow:auto; } .side h3 { margin:20px 12px 4px; font-size:13px; color:var(--muted); } .side button { display:flex; align-items:center; gap:10px; width:100%; min-height:44px; padding:0 12px; border-radius:12px; font-weight:500; font-size:15px; } .side button span:last-child { margin-left:auto; color:var(--muted); font-size:13px; } .side [aria-pressed=true] { background:var(--raised); } .side svg { color:var(--choice); } .side .crop { width:32px; height:32px; border-radius:8px; }
.mac .photos { left:248px; padding:76px 16px 40px; } .mac .head { padding-left:4px; }

/* Finish */
.fin { padding-bottom:108px; } .wall { display:grid; grid-template-columns:repeat(6,1fr); grid-auto-rows:64px; grid-auto-flow:dense; gap:2px; height:196px; overflow:hidden; } .wall .crop { min-height:0; } .wall .b { grid-column:span 2; grid-row:span 2; }
.fin h1 { padding:16px 20px 0; } .fin > .sub { padding:0 20px; } .steps { margin:16px 20px 0; display:grid; gap:10px; } .step { padding:16px; border-radius:20px; background:var(--surface); } .step.wait { background:none; box-shadow:inset 0 0 0 1px var(--line); }
.step > div:first-child { display:flex; align-items:center; gap:12px; } .step h2 { font-size:17px; line-height:24px; flex:1; } .step.wait h2 { color:var(--muted); font-weight:550; } .step p { color:var(--muted); font-size:14px; line-height:20px; margin-top:6px; } .num { flex:none; width:28px; height:28px; border-radius:14px; display:grid; place-items:center; background:#f5f5f6; color:var(--ink); font-size:14px; font-weight:700; } .wait .num { background:var(--raised); color:var(--muted); } .ok .num { background:var(--album); }
.goes { margin-top:12px; } .goes li { display:flex; justify-content:space-between; padding:7px 0; border-top:1px solid var(--line); font-size:15px; line-height:22px; } .goes small { display:block; color:var(--muted); font-size:13px; line-height:18px; }
.seg { display:flex; margin-top:10px; padding:3px; border-radius:22px; background:var(--raised); } .seg button { flex:1; height:44px; border-radius:20px; text-align:center; font-size:14px; font-weight:550; } .seg [aria-pressed=true] { background:#f5f5f6; color:var(--ink); }
.prog { height:8px; margin-top:12px; border-radius:4px; background:var(--raised); overflow:hidden; } .prog i { display:block; height:100%; background:var(--album); transform-origin:0 0; transition:transform 90ms linear; }
.go { display:block; width:100%; margin-top:14px; height:56px; border-radius:28px; background:#f5f5f6; color:var(--ink); font-size:18px; font-weight:650; text-align:center; } .go:disabled { background:#6b6b70; }
.fold { min-height:44px; font-size:14px; text-decoration:underline; text-underline-offset:4px; }
.mac .fin { padding:0; } .mac .wall { position:absolute; left:0; top:0; bottom:0; width:calc(100% - 540px); height:auto; grid-template-columns:repeat(7,1fr); grid-auto-rows:127px; } .mac .talk { position:absolute; right:0; top:0; bottom:0; width:540px; padding:84px 40px 24px; overflow:auto; } .mac .talk h1, .mac .talk .sub { padding:0; } .mac .talk .steps { margin:24px 0 0; }
`;

const NAV: [string, IconName, string][] = [["Trip", "trip", "trip"], ["Similar", "similar", ""], ["Sort", "sort", "sort"], ["Grid", "grid", "grid"], ["Finish", "finish", "finish"]];
const nav = (on: string) => `<nav class="nav glass">${NAV.map(([name, i, go]) => `<button ${go ? `data-go="${go}" ${go === "grid" ? 'data-part="-1" data-show="all"' : ""}` : 'data-do="none"'} ${name === on ? "aria-current=page" : ""}>${icon(i, 20)}${name}</button>`).join("")}</nav>`;
const round = (name: IconName, label: string, more = 'data-do="none"') => `<button class="round glass" aria-label="${label}" ${more}>${icon(name)}</button>`;

function trip(m: Mock) {
  const c = count(m.shots);
  const mac = m.device === "mac";
  const next = m.shots[m.next(-1)];
  const go = c.todo
    ? `<button class="next" data-go="sort" data-part="-1"><span class="crop">${pic(next)}</span><span>${m.history.length || c.todo < m.shots.length ? "Keep sorting" : "Start sorting"}</span><small>${n(c.todo)} left</small></button>`
    : `<button class="next" data-go="finish"><span class="crop">${pic(m.shots.find((s) => s.mine === "share")!)}</span><span>Finish the trip</span><small>${n(c.album + c.share)} to keep</small></button>`;
  const steps = [
    { name: "Similar shots", left: "3 sets", on: false, do: 'data-do="none"' },
    { name: "Not sure", left: c.maybe ? n(c.maybe) : "None", on: !c.maybe, do: `data-go="grid" data-show="maybe" data-part="-1"` },
    { name: "Finish", left: "Folders and Google Photos", on: m.done > 0, do: 'data-go="finish"' },
  ];
  const intro = `<h1>Azores, September</h1><p class="sub">5 to 10 September 2026, ${n(m.shots.length)} photos</p>
    <div class="when"><canvas class="strip"></canvas><ol>${data.days.map((d) => `<li>${d}</li>`).join("")}</ol></div>${go}
    <ul class="then">${steps.map((s) => `<li><button ${s.do}><span class="dot ${s.on ? "on" : ""}">${s.on ? icon("album", 16) : ""}</span><span>${s.name}</span><span>${s.left}</span></button></li>`).join("")}</ul>`;
  const places = data.parts
    .map((p, i) => {
      const own = m.shots.filter((s) => s.part === i);
      const left = count(own).todo;
      const pick = [...own.filter((s) => s.mine === "share"), ...own.filter((s) => s.mine === "album"), ...own.filter((s) => !s.mine)].filter((s, at, all) => all.findIndex((o) => o.photo === s.photo) === at).slice(0, mac ? 2 : 5);
      const h = mac ? 150 : 112;
      return `<button class="place" data-go="${left ? "sort" : "grid"}" data-show="all" data-part="${i}"><span class="row">${pick.map((s) => `<span class="crop" style="width:${h * (photoOf(s).tall ? 0.75 : 1.4)}px">${pic(s)}</span>`).join("")}</span>
        <span class="words"><strong>${p.name}</strong><span class="muted small">${data.days[own[0].day - 1]}</span><span class="small ${left ? "" : "muted"}">${left ? `${n(left)} left` : "Sorted"}</span></span><canvas class="strip" data-part="${i}"></canvas></button>`;
    })
    .join("");
  const more = `<div class="more"><h2>More</h2><ul>${[["People in photos", "Alba and Teo"], ["Each other's choices", "23 you see differently"], ["How you review", "Everyone reviews everything"], ["Add photos", ""]].map(([a, b]) => `<li><button data-do="none">${a}<span>${b}</span></button></li>`).join("")}</ul></div>`;
  if (mac)
    return `<div class="scroll"><div class="two"><div>${intro}${more}</div><div><button class="big crop" style="width:100%" data-go="grid" data-part="-1" data-show="all" aria-label="See all photos">${plain("d4-b06")}</button><div class="places">${places}</div></div></div></div><div class="top">${round("back", "Back to trips")}<span class="gap"></span>${round("plus", "Add photos")}</div>${nav("Trip")}`;
  return `<div class="scroll"><button class="cover crop" style="width:100%" data-go="grid" data-part="-1" data-show="all" aria-label="See all photos">${plain("d4-b06")}</button><div class="sheet"><div>${intro}</div><div class="places"><h2>Places</h2>${places}</div>${more}</div></div><div class="top">${round("back", "Back to trips")}<span class="gap"></span>${round("plus", "Add photos")}</div>${nav("Trip")}`;
}

/** Where a photo goes: a tall one fills a phone, and anything else shows whole in the room there is. */
function place(m: Mock, s: Shot, room: { x: number; y: number; w: number; h: number }) {
  const shape = photoOf(s).tall ? 0.75 : 1.5;
  if (m.device === "phone" && shape < 1) return { x: 0, y: 0, w: m.w, h: m.h };
  const w = Math.min(room.w, room.h * shape);
  return { x: room.x + (room.w - w) / 2, y: room.y + (room.h - w / shape) / 2, w, h: w / shape };
}
const box = ({ x, y, w, h }: ReturnType<typeof place>) => `left:${x}px;top:${y}px;width:${w}px;height:${h}px`;

function sort(m: Mock) {
  const mac = m.device === "mac";
  const s = m.current;
  const c = count(m.shots);
  const room = mac ? { x: 0, y: 0, w: m.w - 112, h: m.h - 34 } : { x: 0, y: 72, w: m.w, h: m.h - 72 - 160 };
  const choice = (ch: (typeof ORDER)[number]) => `<button data-choice="${ch}" data-do="choose" data-value="${ch}">${icon(ch)}<span>${LABEL[ch]}${mac ? ` <kbd>${ARROW[ch]}</kbd>` : ""}</span>${s?.theirs === ch ? `<em aria-label="Alex chose this">A</em>` : ""}</button>`;
  const bar = `<div class="bar glass ${mac ? "rail" : ""}" role="group" aria-label="Your choice"><button class="undo" data-do="undo" ${m.history.length ? "" : "disabled"}>${icon("undo")}<span>Undo</span></button>${ORDER.map(choice).join("")}</div>`;
  if (!s) return `<div class="end"><h1>All sorted</h1><p class="muted">${n(c.album + c.share)} to keep, ${n(c.maybe)} not sure</p><button class="next" data-go="finish" style="margin:12px 0 0;width:auto;padding-left:24px"><span>Finish the trip</span></button></div>${nav("Sort")}`;
  const after = m.shots[m.next()];
  const alike = s.similar > 1 ? `<button class="alike glass" data-do="none"><span class="crop">${pic(s)}</span><span class="crop">${pic(s)}</span>${s.similar} similar</button>` : s.soft ? `<span class="blurry glass">May be blurry</span>` : "";
  const said = `${data.parts[s.part]?.name ?? "Last day"}, ${n(m.shots.length - c.todo)} of ${n(m.shots.length)}`;
  const cards = `<div class="stage"><div class="back">${pic(s)}</div>${after ? `<div class="after" style="${box(place(m, after, room))}">${pic(after, "full")}</div>` : ""}</div><div class="card" style="${box(place(m, s, room))};z-index:2">${pic(s, "full", `Photo from ${s.time}`)}</div>`;
  if (mac)
    return `${cards}<div class="tl">${round("back", "Back to trip", 'data-go="trip"')}<p class="says glass">${said}</p>${alike}</div>${bar}<div class="corner" style="top:12px">${round("filter", "Filters")}</div><div class="corner" style="bottom:12px">${round("left", "Turn left")}${round("right", "Turn right")}</div><div class="line"><canvas class="strip"></canvas></div>`;
  return `${cards}<div class="top">${round("back", "Back to trip", 'data-go="trip"')}<div class="says glass"><p>${said}</p><canvas class="strip"></canvas></div>${round("filter", "Filters")}</div>
    <div class="under"><div class="tools">${round("left", "Turn left")}${round("right", "Turn right")}<span class="mid">${alike}</span>${photoOf(s).tall ? round("fit", "Show the whole photo") : ""}${round("save", "Download")}</div>${bar}</div>`;
}

function grid(m: Mock) {
  const mac = m.device === "mac";
  const inPart = m.shots.filter((s) => m.part < 0 || s.part === m.part);
  const c = count(inPart);
  const groups = [...new Set(m.visible.map((s) => s.day))].map((day) => m.visible.filter((s) => s.day === day));
  const tile = (s: Shot) => `<div class="tile" ${s.mine ? `data-choice="${s.mine}"` : ""}>${pic(s)}${s.mine ? `<span class="mark">${icon(s.mine, 14)}</span>` : ""}</div>`;
  const list = groups.map((g) => `<section><header class="head"><h2>${data.parts[g[0].part]?.name ?? "Last day"}</h2><p>${data.days[g[0].day - 1]}, ${n(g.length)} photos</p></header><div class="tiles">${g.map(tile).join("")}</div></section>`).join("") || `<div class="end"><p>Nothing here yet</p></div>`;
  const tabs = [["all", "All", inPart.length], ["todo", "To sort", c.todo], ["album", "Album", c.album], ["share", "Share", c.share], ["maybe", "Not sure", c.maybe], ["reject", "No", c.reject]] as const;
  if (mac)
    return `<div class="scroll photos">${list}</div><aside class="side"><h3>Choice</h3>${tabs.map(([v, name, x]) => `<button data-do="show" data-value="${v}" aria-pressed="${m.show === v}" ${v !== "all" && v !== "todo" ? `data-choice="${v}"` : ""}>${v === "all" ? icon("grid", 18) : v === "todo" ? icon("sort", 18) : icon(v, 18)}<span>${name}</span><span>${n(x)}</span></button>`).join("")}<h3>Place</h3>${data.parts.map((p, i) => `<button data-do="part" data-value="${i}" aria-pressed="${m.part === i}"><span class="crop">${plain(p.cover, "thumb")}</span><span>${p.name}</span><span>${n(m.shots.filter((s) => s.part === i).length)}</span></button>`).join("")}</aside>
      <div class="top">${round("back", "Back to trip", 'data-go="trip"')}<span class="gap"></span><button class="title glass" data-do="none">Select</button>${round("filter", "All filters")}</div>${nav("Grid")}`;
  return `<div class="scroll photos">${list}</div><div class="top">${round("back", "Back to trip", 'data-go="trip"')}<span class="title glass">${m.part < 0 ? "All photos" : data.parts[m.part].name}</span><span class="gap"></span><button class="title glass" data-do="none">Select</button>${round("filter", "Filters")}</div>
    ${m.open === "nav" ? nav("Grid") : `<div class="low"><button class="round glass" data-do="open" data-value="nav" aria-label="Around the trip">${icon("grid")}</button><div class="tabs glass">${tabs.map(([v, name, x]) => `<button data-do="show" data-value="${v}" aria-pressed="${m.show === v}">${name}<span>${n(x)}</span></button>`).join("")}</div></div>`}`;
}

function finish(m: Mock) {
  const mac = m.device === "mac";
  const keep = m.shots.filter((s) => kept(s.mine));
  const c = count(m.shots);
  const gone = m.shots.filter((s) => s.mine === "reject" && s.copied).length;
  const seen = new Set<number>();
  const wall = [...keep.filter((s) => s.mine === "share"), ...keep].filter((s) => !seen.has(s.photo) && seen.add(s.photo)).slice(0, mac ? 60 : 24).sort((a, b) => a.day - b.day);
  if (mac) wall.push(...keep.filter((s) => s.round === 2).slice(0, 20));
  const waiting = c.todo + c.maybe;
  const state = (i: number) => (m.done > i ? "ok" : m.done === i ? "" : "wait");
  const num = (i: number) => `<span class="num">${m.done > i ? icon("album", 16) : i + 1}</span>`;
  const bar = `<div class="prog"><i data-fill style="transform:scaleX(${m.working})"></i></div>`;
  const by = ["Not divided", "By place", "By day"];
  const go = (i: number) =>
    m.done !== i ? "" : `<button class="go" ${m.working ? "disabled" : ""} ${i < 2 ? 'data-do="run"' : 'data-do="none" data-value="The check is the same as today"'}>${m.working ? ["Making the folders", "Uploading"][i] : ["Make the folders", "Upload the album", "Check the camera"][i]}</button>`;
  const steps = `<div class="steps">
    <section class="step ${state(0)}"><div>${num(0)}<h2>${m.done > 0 ? "The folders are on your Mac" : "Make the folders"}</h2></div>${
      m.done > 0
        ? `<p>${n(keep.length)} in Album, ${n(c.share)} to share. Changed your mind? <button class="fold" data-do="none" data-value="Undo asks first, then puts everything back">Undo</button></p>`
        : m.working && m.done === 0
          ? `<p><span data-made="${keep.length}">0</span> of ${n(keep.length)} copied and checked</p>${bar}`
          : `<ul class="goes"><li><span>Album<small>For Google Photos</small></span><b>${n(keep.length)}</b></li><li><span>Share<small>Cropped for Instagram posts and stories</small></span><b>${n(c.share)}</b></li><li><span>Rejects<small>Moved aside. Nothing is deleted</small></span><b>${n(gone)}</b></li></ul><div class="seg" role="group" aria-label="Divide the album">${by.map((b, i) => `<button data-do="by" data-value="${i}" aria-pressed="${m.by === i}">${b}</button>`).join("")}</div>${waiting ? `<p>${n(waiting)} you haven't decided stay where they are.</p>` : ""}`
    }${go(0)}</section>
    <section class="step ${state(1)}"><div>${num(1)}<h2>${m.done > 1 ? "The album is in Google Photos" : "Upload to Google Photos"}</h2></div>${m.done > 1 ? `<p>All ${n(keep.length)} arrived.</p>` : m.working && m.done === 1 ? `<p><span data-made="${keep.length}">0</span> of ${n(keep.length)}. You can leave this page.</p>${bar}` : m.done === 1 ? `<p>${n(keep.length)} files, 1.1 GB, in full quality.</p>` : ""}${go(1)}</section>
    <section class="step ${state(2)}"><div>${num(2)}<h2>Free up the camera</h2></div>${m.done > 1 ? `<p>First every file is compared with this Mac's copy. Nothing is deleted until you confirm three times.</p>` : ""}${go(2)}</section>
    <button class="fold muted" data-do="none" data-value="Sizes, and moving rejects to the Trash">Space on this Mac, 100 GB free</button></div>`;
  const photos = `<div class="wall" aria-hidden="true">${wall.map((s, i) => `<span class="crop ${i % (mac ? 7 : 6) === 0 ? "b" : ""}">${pic(s, i % 6 === 0 ? "full" : "thumb")}</span>`).join("")}</div>`;
  const title = `<h1>${m.done > 1 ? "The album is ready" : `${n(keep.length)} photos to keep`}</h1><p class="sub">${m.done > 1 ? "The originals stay on this Mac" : `From the ${n(m.shots.length)} you took in the Azores`}</p>`;
  return mac ? `${photos}<div class="talk">${title}${steps}</div><div class="top">${round("back", "Back to trip", 'data-go="trip"')}</div>${nav("Finish")}` : `<div class="scroll fin">${photos}${title}${steps}</div><div class="top">${round("back", "Back to trip", 'data-go="trip"')}</div>${nav("Finish")}`;
}

export const A: Direction = { css, screens: { trip, sort, grid, finish } };
