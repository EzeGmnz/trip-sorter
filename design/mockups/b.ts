// Direction B. The trip's own colors: each place takes its color from its photos, the choices are solid blocks
// placed where the swipes go, and names are set large. No glass.
import { ARROW, count, data, find, icon, kept, LABEL, n, ORDER, photoOf, pic, plain, rows, type Choice, type Direction, type IconName, type Mock, type Photo, type Shot } from "./kit";

const css = `
.app, [style*='--fh'] { --field:oklch(.27 var(--fc,.03) var(--fh,250)); --deep:oklch(.19 var(--fc,.03) var(--fh,250)); --band:oklch(.41 var(--bc,.07) var(--fh,250)); --soft:oklch(.89 .035 var(--fh,250)); } .app { background:var(--deep); } .app > [style*='--fh']:not(.photos, .top, .split, .end) { position:absolute; inset:0; background:var(--deep); }
.name { font-family:"Avenir Next Condensed","Avenir Next",system-ui,sans-serif; font-weight:800; letter-spacing:-.012em; text-wrap:balance; }
.round { display:grid; place-items:center; flex:none; width:48px; height:48px; border-radius:16px; background:var(--field); color:#fff; } .round:disabled > svg { opacity:.4; }
.top { position:absolute; z-index:6; top:12px; left:12px; right:12px; display:flex; align-items:center; gap:8px; } .top > .gap { flex:1; }
.go { display:flex; align-items:center; justify-content:space-between; width:100%; min-height:64px; padding:0 24px; border-radius:20px; background:#f5f5f6; color:var(--ink); font-size:19px; font-weight:650; } .go:active { transform:scale(.985); } .go small { font-size:15px; font-weight:500; color:#4c4c50; } .go:disabled { background:#9b9ba0; }
.nav { position:absolute; z-index:6; left:0; right:0; bottom:0; display:flex; padding:6px 8px 14px; background:var(--deep); } .nav button { flex:1; height:52px; display:grid; justify-items:center; align-content:center; gap:3px; border-radius:16px; font-size:12px; line-height:16px; font-weight:500; } .nav [aria-current] { background:var(--soft); color:var(--ink); font-weight:650; }
.mac .nav { left:50%; right:auto; top:12px; bottom:auto; translate:-50% 0; padding:2px; border-radius:16px; background:var(--field); } .mac .nav button { height:44px; padding:0 18px; border-radius:14px; font-size:14px; } .mac .nav svg { display:none; }

/* Trip */
.hero { position:relative; height:calc(100% - 128px); min-height:500px; } .hero { display:flex; flex-direction:column; } .hero > .crop { flex:1; min-height:0; width:100%; } .hero > .crop img { object-position:50% 60%; }
.over { padding:18px 20px 20px; background:var(--field); } .over .name { font-size:60px; line-height:54px; }
.over .strip { height:36px; margin:14px 0 8px; } .over p { font-size:15px; line-height:22px; color:var(--soft); margin-bottom:14px; display:flex; justify-content:space-between; }
.bands { display:grid; } .band { position:relative; display:grid; grid-template-columns:1fr 148px; width:100%; min-height:148px; background:var(--band); overflow:hidden; } .band .words { padding:16px 8px 14px 20px; display:flex; flex-direction:column; min-width:0; } .band .name { font-size:34px; line-height:33px; } .band .words p { margin-top:4px; font-size:14px; line-height:20px; color:var(--soft); } .band .strip { height:22px; margin-top:auto; } .band > .crop { height:100%; } .band .left { font-weight:650; color:#fff; }
.rest { padding:28px 20px 120px; background:var(--deep); } .rest .name { font-size:34px; line-height:36px; margin-bottom:6px; } .rest button { display:flex; align-items:center; justify-content:space-between; width:100%; min-height:56px; font-weight:550; border-bottom:1px solid rgb(255 255 255 / .12); } .rest button span { font-weight:400; font-size:15px; color:var(--soft); }
.mac .cols { position:absolute; inset:0 0 176px; display:flex; } .mac .col { position:relative; flex:1; overflow:hidden; background:var(--band); transition:flex-grow 260ms cubic-bezier(.2,.8,.2,1); display:flex; flex-direction:column; } .mac .col:hover, .mac .col:focus-visible { flex-grow:1.5; outline-offset:-4px; } .mac .col > .crop { flex:1; min-height:0; } .mac .col .words { padding:16px 20px 20px; width:20vw; min-width:230px; } .mac .col .name { font-size:40px; line-height:42px; } .mac .col p { color:var(--soft); font-size:15px; margin-top:4px; } .mac .col .strip { height:24px; margin-top:10px; width:calc(100% - 8px); }
.mac .base { position:absolute; left:0; right:0; bottom:0; height:176px; display:grid; grid-template-columns:auto 1fr 320px; gap:40px; align-items:center; padding:0 32px; background:var(--field); } .mac .base .name { font-size:72px; line-height:62px; max-width:420px; } .mac .base .strip { height:52px; } .mac .base p { font-size:15px; color:var(--soft); margin-top:8px; display:flex; gap:20px; } .mac .base p button { text-decoration:underline; text-underline-offset:4px; min-height:44px; margin:-10px 0; }

/* Sort */
.app > .sorting[style] { background:var(--field); } .card { border-radius:0; } .after { position:absolute; overflow:hidden; visibility:hidden; } .app[data-hint] .after { visibility:visible; opacity:.45; }
.wash { position:absolute; inset:0; opacity:0; pointer-events:none; } ${ORDER.map((c) => `.app[data-hint=${c}] .wash { background:var(--w); }`).slice(0, 1).join("")} .app[data-hint] .wash { opacity:.55; transition:opacity 90ms; } ${ORDER.map((c) => `.app[data-hint=${c}] { --w:var(--${c}); }`).join(" ")}
.where { flex:1; min-width:0; height:48px; padding:4px 14px 0; border-radius:16px; background:var(--deep); } .where canvas { height:16px !important; margin-top:2px !important; } .stage > .top .round { background:var(--deep); } .where p { display:flex; justify-content:space-between; font-size:14px; line-height:20px; font-weight:600; color:#fff; } .where p span { font-weight:500; color:var(--soft); } .where canvas { height:20px; margin-top:4px; }
.pad { position:absolute; z-index:5; left:12px; right:12px; bottom:14px; height:128px; display:grid; grid-template:"no up yes" 1fr "no down yes" 1fr / 1fr 1.05fr 1fr; gap:6px; } .pad button { position:relative; display:flex; align-items:center; justify-content:center; gap:8px; border-radius:18px; background:var(--choice); color:var(--ink); font-size:17px; font-weight:700; } .pad button:active { transform:scale(.96); } .pad [data-choice=reject] { grid-area:no; } .pad [data-choice=share] { grid-area:up; } .pad [data-choice=maybe] { grid-area:down; } .pad [data-choice=album] { grid-area:yes; } .pad [data-choice=reject], .pad [data-choice=album] { flex-direction:column; gap:4px; }
.app[data-hint] .pad button { opacity:.35; } ${ORDER.map((c) => `.app[data-hint=${c}] .pad [data-choice=${c}]`).join(",")} { opacity:1 !important; }
.who { font-size:12px; line-height:16px; font-weight:600; } .pad .who { position:absolute; bottom:8px; } .pad [data-choice=share] .who, .pad [data-choice=maybe] .who { position:static; font-size:12px; }
.tools { position:absolute; z-index:5; left:12px; right:12px; bottom:150px; display:flex; gap:8px; align-items:center; } .tools .gap { flex:1; } .tools .round { background:var(--deep); } .tools .undo { display:flex; align-items:center; gap:8px; width:auto; padding:0 16px 0 12px; font-size:15px; font-weight:600; } .chip { display:flex; align-items:center; height:48px; padding:0 14px; border-radius:16px; background:var(--deep); font-size:14px; font-weight:600; white-space:nowrap; }
.mac .edge { position:absolute; z-index:5; display:flex; align-items:center; justify-content:center; gap:10px; background:var(--deep); color:var(--choice); font-size:17px; font-weight:700; border-radius:18px; } .mac .edge:hover, .mac .edge:active { background:var(--choice); color:var(--ink); } .mac .edge:active { transform:scale(.985); } .mac .edge kbd { font:inherit; font-weight:500; } .app.mac[data-hint] .edge { opacity:.35; } ${ORDER.map((c) => `.app.mac[data-hint=${c}] .edge[data-choice=${c}]`).join(",")} { opacity:1 !important; background:var(--choice); color:var(--ink); }
.mac .edge[data-choice=reject], .mac .edge[data-choice=album] { top:68px; bottom:68px; width:60px; font-size:15px; flex-direction:column; } .mac .edge[data-choice=reject] { left:12px; } .mac .edge[data-choice=album] { right:12px; } .mac .edge[data-choice=share], .mac .edge[data-choice=maybe] { left:50%; width:360px; height:48px; translate:-50% 0; } .mac .edge[data-choice=share] { top:10px; } .mac .edge[data-choice=maybe] { bottom:10px; }
.mac .cornr { position:absolute; z-index:5; display:flex; gap:8px; align-items:center; } .mac .cornr .undo { display:flex; align-items:center; gap:8px; width:auto; padding:0 16px 0 12px; font-weight:600; } .mac .cornr .round, .mac .cornr .chip { background:var(--deep); } .mac .cornr .where { width:330px; flex:none; margin-left:8px; }
.end { position:absolute; inset:0; display:grid; align-content:center; justify-items:center; gap:14px; padding:24px; text-align:center; } .end .name { font-size:64px; line-height:58px; } .end .go { width:auto; gap:16px; }

/* Grid */
.photos { padding:0 0 84px; } .sec { background:var(--deep); } .sec header { position:sticky; z-index:3; top:0; display:flex; align-items:flex-end; gap:10px; min-height:72px; padding:14px 68px 8px 72px; background:var(--band); } .sec header .name { font-size:32px; line-height:32px; } .sec header p { font-size:13px; line-height:20px; padding-bottom:3px; color:var(--soft); } .line { display:flex; gap:3px; margin-bottom:3px; } .lines { padding-top:3px; } .shot { position:relative; flex:none; overflow:hidden; } .shot[data-choice=reject] img { opacity:.3; } .tag { position:absolute; left:0; bottom:0; display:grid; place-items:center; width:26px; height:26px; border-radius:0 9px 0 0; background:var(--choice); color:var(--ink); } .shot[data-choice=reject] .tag { background:var(--deep); color:var(--reject); }
.split { position:absolute; z-index:6; left:0; right:0; bottom:0; display:flex; gap:3px; padding:8px 8px 14px; background:var(--deep); } .split button { min-width:58px; height:58px; border-radius:14px; display:grid; justify-items:center; align-content:center; gap:1px; background:var(--choice,var(--field)); color:var(--ink); font-size:12px; line-height:16px; font-weight:650; } .split button b { font-size:17px; line-height:20px; } .split .plain { color:#fff; } .split[data-some] button:not([aria-pressed=true]) { opacity:.38; }
.mac .photos { padding:72px 0 88px; } .mac .sec { display:grid; grid-template-columns:260px 1fr; } .mac .sec header { top:0; align-self:start; display:block; height:auto; padding:20px 20px 24px; background:none; } .mac .sec { background:var(--band); border-top:3px solid var(--deep); } .mac .sec header .name { font-size:52px; line-height:47px; } .mac .sec header p { font-size:15px; margin-top:6px; } .mac .sec header .strip { height:28px; margin-top:16px; } .mac .lines { padding:3px 3px 0 0; background:var(--deep); } .mac .split { left:50%; right:auto; width:760px; translate:-50% 0; bottom:12px; padding:8px; border-radius:22px; }

/* Finish */
.fin { padding-bottom:180px; } .mosaic .line:last-child { margin-bottom:0; } .mosaic { height:208px; overflow:hidden; } .big { padding:18px 20px 0; } .big .num { font-size:112px; line-height:92px; } .big .name + p { font-size:19px; line-height:26px; font-weight:550; color:#fff; margin-top:2px; } .big .strip { height:36px; margin-top:16px; }
.stops { margin-top:24px; } .stop { position:relative; padding:18px 20px 20px; background:var(--band); overflow:hidden; } .stop.wait { background:var(--field); } .stop.ok { background:var(--album); color:var(--ink); } .stop + .stop { border-top:3px solid var(--deep); } .stop > i { inset:auto 0 0; height:8px; background:var(--soft); transform-origin:0 0; transform:scaleX(0); transition:transform 90ms linear; } .stop > * { position:relative; } .stop > i { position:absolute; } .stop .name { font-size:30px; line-height:32px; } .stop.wait .name { color:rgb(255 255 255 / .66); } .stop p { margin-top:4px; font-size:15px; line-height:22px; color:var(--soft); } .stop.ok p { color:#22392b; } .stop dl { display:flex; gap:20px; margin-top:12px; } .stop dd { font-size:26px; line-height:30px; font-weight:700; } .stop dt { font-size:13px; line-height:18px; color:var(--soft); }
.pick { display:flex; gap:6px; margin-top:14px; } .pick button { flex:1; height:46px; border-radius:14px; background:rgb(0 0 0 / .28); font-size:14px; font-weight:600; text-align:center; } .pick [aria-pressed=true] { background:var(--soft); color:var(--ink); } .fold { min-height:44px; font-size:15px; text-decoration:underline; text-underline-offset:4px; }
.stick { position:absolute; z-index:5; left:0; right:0; bottom:72px; padding:12px 16px; background:var(--deep); } .foot { padding:8px 20px; }
.mac .mosaic { position:absolute; inset:0 520px 0 0; height:auto; } .mac .big { padding-top:0 !important; } .mac .right { position:absolute; right:0; top:0; bottom:0; width:520px; overflow:auto; background:var(--deep); padding-top:76px; scrollbar-width:none; } .mac .big { margin:0; padding:0 28px; } .mac .big .num { font-size:168px; line-height:132px; } .mac .stop { padding-left:28px; padding-right:28px; } .mac .stick { position:static; padding:20px 28px; } .mac .foot { padding:0 28px 20px; }
`;

/** Dark yellow is only a muddy brown, so warm colors lean to red. */
const lean = (h: number) => (h > 32 && h < 112 ? 32 - (h - 32) * 0.12 : h);
const tone = (p: Photo) => `--fh:${lean(p.h)};--fc:${Math.min(0.05, p.c * 0.5 + 0.012)};--bc:${Math.min(0.1, p.c * 0.9 + 0.025)}`;
const toneOf = (part: number) => tone(data.photos[find(data.parts[part]?.cover ?? "d6-x01")]);
const NAV: [string, IconName, string][] = [["Trip", "trip", "trip"], ["Similar", "similar", ""], ["Sort", "sort", "sort"], ["Grid", "grid", "grid"], ["Finish", "finish", "finish"]];
const nav = (on: string) => `<nav class="nav">${NAV.map(([name, i, go]) => `<button ${go ? `data-go="${go}" ${go === "grid" ? 'data-part="-1" data-show="all"' : ""}` : 'data-do="none"'} ${name === on ? "aria-current=page" : ""}>${icon(i, 20)}${name}</button>`).join("")}</nav>`;
const round = (name: IconName, label: string, more = 'data-do="none"') => `<button class="round" aria-label="${label}" ${more}>${icon(name)}</button>`;
const strip = (more = "") => `<canvas class="strip" data-colors="photo" ${more}></canvas>`;
const COVER = "d4-b02";

function trip(m: Mock) {
  const mac = m.device === "mac";
  const c = count(m.shots);
  const go = c.todo
    ? `<button class="go" data-go="sort" data-part="-1">${c.todo < m.shots.length ? "Keep sorting" : "Start sorting"}<small>${n(c.todo)} left</small></button>`
    : `<button class="go" data-go="finish">Finish the trip<small>${n(c.album + c.share)} to keep</small></button>`;
  const places = data.parts.map((p, i) => {
    const own = m.shots.filter((s) => s.part === i);
    const left = count(own).todo;
    return { p, i, left, day: data.days[own[0].day - 1], own, to: `data-go="${left ? "sort" : "grid"}" data-show="all" data-part="${i}" style="${toneOf(i)}"` };
  });
  if (mac)
    return `<div style="${tone(data.photos[find(COVER)])}"><div class="cols">${places.map(({ p, i, left, day, own, to }) => `<button class="col" ${to}><span class="crop">${plain(p.cover)}</span><span class="words"><span class="name" style="display:block">${p.name}</span><p>${day}, ${left ? `${n(left)} left` : `${n(own.length)}, all sorted`}</p>${strip(`data-part="${i}"`)}</span></button>`).join("")}</div>
      <div class="base"><h1 class="name">Azores, September</h1><div>${strip()}<p><span>${n(m.shots.length)} photos</span><button data-do="none">3 similar sets</button><button data-go="grid" data-show="maybe" data-part="-1">${n(c.maybe)} not sure</button><button data-do="none">People and more</button></p></div>${go}</div>
      <div class="top">${round("back", "Back to trips")}<span class="gap"></span>${round("plus", "Add photos")}</div>${nav("Trip")}</div>`;
  return `<div style="${tone(data.photos[find(COVER)])}"><div class="scroll"><div class="hero"><button class="crop" data-go="grid" data-part="-1" data-show="all" aria-label="See all photos">${plain(COVER)}</button><div class="over"><h1 class="name">Azores, September</h1>${strip()}<p><span>5 to 10 September</span><span>${n(m.shots.length - c.todo)} of ${n(m.shots.length)} sorted</span></p>${go}</div></div>
    <div class="bands">${places.map(({ p, i, left, day, own, to }) => `<button class="band" ${to}><span class="words"><span class="name">${p.name}</span><p>${day}, <span class="${left ? "left" : ""}">${left ? `${n(left)} left` : `${n(own.length)} sorted`}</span></p>${strip(`data-part="${i}"`)}</span><span class="crop">${plain(p.cover)}</span></button>`).join("")}</div>
    <div class="rest"><h2 class="name">Still open</h2>${[["Similar shots", "3 sets"], ["Not sure", n(c.maybe)], ["Alex sees it differently", "23"], ["People in photos", "Alba and Teo"], ["How you review", "Everyone, everything"]].map(([a, b]) => `<button data-do="none">${a}<span>${b}</span></button>`).join("")}</div></div>
    <div class="top">${round("back", "Back to trips")}<span class="gap"></span>${round("plus", "Add photos")}</div>${nav("Trip")}</div>`;
}

function sort(m: Mock) {
  const mac = m.device === "mac";
  const s = m.current;
  const c = count(m.shots);
  if (!s) return `<div class="end" style="${toneOf(3)}"><h1 class="name">All sorted</h1><p>${n(c.album + c.share)} to keep, ${n(c.maybe)} not sure</p><button class="go" data-go="finish">Finish the trip</button></div>${nav("Sort")}`;
  const after = m.shots[m.next()];
  const room = mac ? { x: 84, y: 68, w: m.w - 168, h: m.h - 136 } : { x: 0, y: 76, w: m.w, h: m.h - 76 - 206 };
  const box = (x: Shot) => {
    const shape = photoOf(x).tall ? 0.75 : 1.5;
    if (!mac && shape < 1) return "inset:0";
    const w = Math.min(room.w, room.h * shape);
    return `left:${room.x + (room.w - w) / 2}px;top:${room.y + (room.h - w / shape) / 2}px;width:${w}px;height:${w / shape}px`;
  };
  const who = (ch: Choice) => (s.theirs === ch ? `<span class="who">Alex</span>` : "");
  const button = (ch: Choice, cls = "") => `<button ${cls} data-choice="${ch}" data-do="choose" data-value="${ch}">${icon(ch, 24)}<span>${LABEL[ch]}</span>${mac ? `<kbd>${ARROW[ch]}</kbd>` : ""}${who(ch)}</button>`;
  const undo = `<button class="round undo" data-do="undo" ${m.history.length ? "" : "disabled"}>${icon("undo")}Undo</button>`;
  const chip = s.similar > 1 ? `<button class="chip" data-do="none">${s.similar} similar</button>` : s.soft ? `<span class="chip">Blurry?</span>` : "";
  const where = `<div class="where"><p>${data.parts[s.part]?.name ?? "Last day"}<span>${n(m.shots.length - c.todo)} of ${n(m.shots.length)}</span></p>${strip()}</div>`;
  const photo = `<div class="wash"></div>${after ? `<div class="after" style="${box(after)}">${pic(after, "full")}</div>` : ""}<div class="card" style="${box(s)};z-index:2">${pic(s, "full", `Photo from ${s.time}`)}</div>`;
  if (mac)
    return `<div class="stage sorting" style="position:absolute;inset:0;${tone(photoOf(s))}">${photo}${ORDER.map((ch) => button(ch, 'class="edge"')).join("")}
      <div class="cornr" style="left:12px;top:10px">${round("back", "Back to trip", 'data-go="trip"')}${where}</div><div class="cornr" style="right:12px;top:10px">${chip}${round("filter", "Filters")}</div><div class="cornr" style="left:12px;bottom:10px">${undo}</div><div class="cornr" style="right:12px;bottom:10px">${round("left", "Turn left")}${round("right", "Turn right")}${round("save", "Download")}</div></div>`;
  return `<div class="stage sorting" style="position:absolute;inset:0;${tone(photoOf(s))}">${photo}<div class="top">${round("back", "Back to trip", 'data-go="trip"')}${where}${round("filter", "Filters")}</div>
    <div class="tools">${undo}<span class="gap"></span>${chip}${round("left", "Turn left")}${round("right", "Turn right")}${chip ? "" : round("save", "Download")}</div><div class="pad" role="group" aria-label="Your choice">${ORDER.map((ch) => button(ch)).join("")}</div></div>`;
}

function grid(m: Mock) {
  const mac = m.device === "mac";
  const inPart = m.shots.filter((s) => m.part < 0 || s.part === m.part);
  const c = count(inPart);
  const groups = [...new Set(m.visible.map((s) => s.day))].map((day) => m.visible.filter((s) => s.day === day));
  const shot = (s: Shot, w: number, h: number) => `<div class="shot" style="width:${w}px;height:${h}px" ${s.mine ? `data-choice="${s.mine}"` : ""}>${pic(s)}${s.mine ? `<span class="tag">${icon(s.mine, 16)}</span>` : ""}</div>`;
  const list = groups.map((g) => `<section class="sec" style="${toneOf(g[0].part)}"><header><h2 class="name">${data.parts[g[0].part]?.name ?? "Last day"}</h2><p>${data.days[g[0].day - 1]}, ${n(g.length)}</p>${mac ? strip(`data-day="${g[0].day}"`) : ""}</header><div class="lines">${rows(g, mac ? m.w - 263 : m.w, mac ? 190 : 128, 3).map((r) => `<div class="line">${r.shots.map((x) => shot(x.shot, x.w, r.h)).join("")}</div>`).join("")}</div></section>`).join("");
  const parts = [["todo", "To sort", c.todo], ["album", "Album", c.album], ["share", "Share", c.share], ["maybe", "Not sure", c.maybe], ["reject", "No", c.reject]] as const;
  const first = toneOf(groups[0]?.[0].part ?? 0);
  return `<div class="scroll photos" style="${first}">${list || `<div class="end"><p>Nothing here yet</p></div>`}</div><div class="top" style="${first}">${round("back", "Back to trip", 'data-go="trip"')}<span class="gap"></span>${mac ? round("album", "Select") : ""}${round("filter", "Filters and selecting")}</div>${mac ? nav("Grid") : ""}
    <div class="split" ${m.show === "all" ? "" : "data-some"} style="${first}" role="group" aria-label="Choice">${parts.map(([v, name, x]) => `<button class="${v === "todo" ? "plain" : ""}" style="flex:${Math.max(x, 1)} 1 0" data-do="show" data-value="${v}" aria-pressed="${m.show === v}" ${v !== "todo" ? `data-choice="${v}"` : ""}><b>${n(x)}</b>${name}</button>`).join("")}</div>`;
}

function finish(m: Mock) {
  const mac = m.device === "mac";
  const keep = m.shots.filter((s) => kept(s.mine));
  const c = count(m.shots);
  const gone = m.shots.filter((s) => s.mine === "reject" && s.copied).length;
  const seen = new Set<number>();
  const wall = [...keep.filter((s) => s.mine === "share"), ...keep].filter((s) => !seen.has(s.photo) && seen.add(s.photo)).sort((a, b) => a.day - b.day);
  const waiting = c.todo + c.maybe;
  const state = (i: number) => (m.done > i ? "ok" : m.done === i ? "" : "wait");
  const fill = (i: number) => (m.working && m.done === i ? `<i data-fill style="transform:scaleX(${m.working})"></i>` : "");
  const stops = `<div class="stops">
    <section class="stop ${state(0)}" style="${toneOf(3)}">${fill(0)}<h2 class="name">${m.done > 0 ? "Folders made" : "Folders"}</h2>${
      m.done > 0
        ? `<p>On your Mac, under Azores, September. <button class="fold" data-do="none" data-value="Undo asks first, then puts everything back">Undo</button></p>`
        : m.working
          ? `<p><span data-made="${keep.length}">0</span> of ${n(keep.length)} copied and checked</p>`
          : `<dl><div><dd>${n(keep.length)}</dd><dt>Album</dt></div><div><dd>${n(c.share)}</dd><dt>Instagram crops</dt></div><div><dd>${n(gone)}</dd><dt>Rejects, moved aside</dt></div></dl><div class="pick" role="group" aria-label="Divide the album">${["One folder", "By place", "By day"].map((b, i) => `<button data-do="by" data-value="${i}" aria-pressed="${m.by === i}">${b}</button>`).join("")}</div><p>Nothing is deleted.${waiting ? ` ${n(waiting)} you haven't decided stay where they are.` : ""}</p>`
    }</section>
    <section class="stop ${state(1)}" style="${toneOf(2)}">${fill(1)}<h2 class="name">${m.done > 1 ? "In Google Photos" : "Google Photos"}</h2>${m.done > 1 ? `<p>All ${n(keep.length)} arrived.</p>` : m.working && m.done === 1 ? `<p><span data-made="${keep.length}">0</span> of ${n(keep.length)}. You can leave this page.</p>` : m.done === 1 ? `<p>${n(keep.length)} files, 1.1 GB, in full quality.</p>` : ""}</section>
    <section class="stop ${state(2)}" style="${toneOf(1)}"><h2 class="name">Camera</h2>${m.done > 1 ? `<p>First every file is compared with this Mac's copy. Nothing is deleted until you confirm three times.</p>` : ""}</section></div>`;
  const label = m.working ? (m.done ? "Uploading" : "Making the folders") : ["Make the folders", "Upload the album", "Check the camera"][m.done] ?? "Check the camera";
  const go = `<div class="stick"><button class="go" ${m.working ? "disabled" : ""} ${m.done < 2 ? 'data-do="run"' : 'data-do="none" data-value="The check is the same as today"'}>${label}</button></div>`;
  const mosaic = `<div class="mosaic" aria-hidden="true">${rows(wall, mac ? m.w - 520 : m.w, mac ? 220 : 104, 3).filter((r) => mac || r.shots.length > 1).map((r) => `<div class="line">${r.shots.map((x) => `<span class="shot" style="width:${x.w}px;height:${r.h}px">${pic(x.shot, mac ? "full" : "thumb")}</span>`).join("")}</div>`).join("")}</div>`;
  const big = `<div class="big"><h1 class="name num">${n(keep.length)}</h1><p>${m.done > 1 ? "photos in the album. The originals stay on this Mac" : "photos to keep from the Azores"}</p>${strip()}</div>`;
  const foot = `<div class="foot"><button class="fold" data-do="none" data-value="Sizes, and moving rejects to the Trash">Space on this Mac, 100 GB free</button></div>`;
  const back = `<div class="top">${round("back", "Back to trip", 'data-go="trip"')}</div>${nav("Finish")}`;
  return mac ? `<div style="${toneOf(3)}">${mosaic}<div class="right">${big}${stops}${go}${foot}</div></div>${back}` : `<div style="${toneOf(3)}"><div class="scroll fin">${mosaic}${big}${stops}${foot}</div>${go}${back}</div>`;
}

export const B: Direction = { css, screens: { trip, sort, grid, finish } };
