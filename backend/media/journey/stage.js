{
// ---- The trip. `story.py` puts it together, `make.py` puts it here. ----
const said = (id) => JSON.parse(document.getElementById(id).textContent || 'null');
const { title: TITLE, dates: DATES, places: STOPS, photos: PHOTOS, warm: WARM, scenes: SCENES, whole: WHOLE, towns: TOWNS, seconds: T, count: COUNT } = said('story');
const LAND = said('land'), FILM = said('film');
const BY = { walk: 'on foot', bike: 'by bike', car: 'by car', bus: 'by bus', train: 'by train', boat: 'by boat', plane: 'by plane' };
const GLYPH = {
  plane: 'M21 16v-2l-8-5V3.5a1.5 1.5 0 0 0-3 0V9l-8 5v2l8-2.5V19l-2 1.5V22l3.5-1 3.5 1v-1.5L13 19v-5.5z',
  boat: 'M3 13.5h18l-3 6H6zM7 12V7.5h7.5L17 12zM9 6.500V4h2.500v2.500z',
  // From the side, with two windows and wheels that stand apart, so it can't be taken for a face.
  car: 'M1.200 15.800v-3.300q0-1.300 1.300-1.600l3-.7 2.700-3.500q.8-1 2.100-1h4.500q1.200 0 2 .9l3 3.500 1.900.5q1.300.4 1.300 1.700v3.500h-1.900a2.900 2.900 0 0 0-5.700 0H8.900a2.900 2.900 0 0 0-5.700 0zM7.600 10.100h3.600V7.300h-1.100q-.5 0-.8.4zM12.700 10.100h4.300l-2-2.400q-.3-.4-.8-.4h-1.500zM8.100 16.300a2 2 0 1 1-4 0 2 2 0 0 1 4 0zM19.400 16.300a2 2 0 1 1-4 0 2 2 0 0 1 4 0z',
  bus: 'M2 7.500q0-1.500 1.500-1.500h16q1.500 0 1.900 1.500l.9 4v4.500h-2.100a2.300 2.300 0 0 0-4.400 0H9a2.300 2.300 0 0 0-4.400 0H2zM3.800 7.800v3h3.700v-3zM9 7.800v3h3.700v-3zM14.200 7.800v3h6l-.7-3zM8.500 16.700a1.700 1.700 0 1 1-3.400 0 1.700 1.700 0 0 1 3.400 0zM19.700 16.700a1.700 1.700 0 1 1-3.400 0 1.700 1.700 0 0 1 3.400 0z',
  train: 'M7.500 3h9q2.500 0 2.500 2.500v9q0 2.500-2.500 2.500l2 3h-2.300l-1.300-2H9.100l-1.300 2H5.500l2-3Q5 17 5 14.500v-9Q5 3 7.500 3zM7 6v4.500h10V6zM8.500 12.700a1.300 1.300 0 1 0 0 2.600 1.300 1.300 0 0 0 0-2.600zM15.500 12.700a1.300 1.300 0 1 0 0 2.600 1.300 1.300 0 0 0 0-2.600z',
  bike: 'M5.500 11.500a4 4 0 1 0 0 8 4 4 0 0 0 0-8zM5.500 13.300a2.200 2.200 0 1 1 0 4.400 2.200 2.200 0 0 1 0-4.400zM18.500 11.500a4 4 0 1 0 0 8 4 4 0 0 0 0-8zM18.500 13.300a2.200 2.200 0 1 1 0 4.400 2.200 2.200 0 0 1 0-4.400zM8.500 6h4l-.4 1.600h-.9l.8 2h4l-.9-2.800h-1.700V5.200h3l2.700 8-1.600.5-.7-2.300-3.900 4.700H4.900v-1.700h1.400l3.100-4.700-.8-2h-.5zM10.500 11.400l-2 3h3.500zM12.700 11.300l1 2.500 2.100-2.500z',
  walk: 'M13.500 2a2 2 0 1 1 0 4 2 2 0 0 1 0-4zM10 6.800h3q1 0 1.500.9l1.300 2.300 2.700 1.100-.7 1.700-3.300-1.300-.9-1.500-.7 3.300 2.200 2.400 1 5.700h-2l-.9-4.800-2.900-2.800-1.200 3.300L6 21.500 4.500 20.200 7.400 17l1.500-7-1.500.9-.6 2.700-1.800-.4.8-3.500z',
};
const MARKS = Object.fromEntries(Object.entries(GLYPH).map(([k, d]) => [k, new Path2D(d)]));

// ---- Places on a flat world from 0 to 1, as web maps have it. ----
const clamp = (v, a = 0, b = 1) => Math.min(b, Math.max(a, v)), mix = (a, b, u) => a + (b - a) * u;
const ease = (u) => (u < .5 ? 4 * u ** 3 : 1 - (2 - 2 * u) ** 3 / 2), out = (u) => 1 - (1 - clamp(u)) ** 3, soft = (u) => { const v = clamp(u); return v * v * (3 - 2 * v); };
for (const s of STOPS) {
  if (!s.line) continue;
  // How far along the line each point is.
  let sum = 0;
  s.line = s.line.map((q, i) => [q[0], q[1], (sum += i ? Math.hypot(q[0] - s.line[i - 1][0], q[1] - s.line[i - 1][1]) : 0)]);
  s.line.forEach((q) => { q[2] /= sum || 1; });
}
let sofar = 0;
const HEAT = WARM.map(([x, y, n, i, photos]) => ({ x, y, n, i, photos, before: (sofar += n) - n }));
// The busiest place is as warm as it gets, whether that's 20 photos or 400.
const busiest = Math.max(1, ...STOPS.map((_, i) => HEAT.reduce((n, d) => n + (d.i === i ? d.n : 0), 0)));
const until = STOPS.map((_, i) => HEAT.reduce((n, d) => n + (d.i <= i ? d.n : 0), 0));

// ---- Time: a look at the whole, then each place and the way to the next, then the whole again. ----
const still = matchMedia('(prefers-reduced-motion: reduce)').matches;
/** What happens at a moment: going to place i (u from 0 to 1), being there, or seeing everything. */
function moment(t) {
  let k = SCENES.length - 1;
  while (k && SCENES[k].at > t) k--;
  const s = SCENES[k];
  return { is: s.is, i: s.i, u: clamp((t - s.at) / s.for), sec: clamp(t - s.at, 0, s.for), long: s.for };
}
const stays = STOPS.map((_, i) => SCENES.find((s) => s.is === 'stay' && s.i === i));
const taken = (m) => { if (m.i < 0) return 0; const was = m.i ? until[m.i - 1] : 0, own = until[m.i] - was; return was + (m.is === 'go' ? own * .2 * ease(m.u) : m.is === 'stay' ? own * (.2 + .8 * clamp(m.u * 1.4)) : own); };

// ---- The camera: a middle, a zoom, and how far down the screen that middle is. `story.py` moves the same way to know which squares it needs. ----
const wide = (w, h) => ({ x: (WHOLE[0][0] + WHOLE[1][0]) / 2, y: (WHOLE[0][1] + WHOLE[1][1]) / 2, z: Math.min(9, Math.log2(Math.min((w * .76) / Math.max(WHOLE[1][0] - WHOLE[0][0], 1e-9), (h * .5) / Math.max(WHOLE[1][1] - WHOLE[0][1], 1e-9)) / 256)), d: .5 });
const near = (i, w, h) => { const s = STOPS[i]; return { x: s.x, y: s.y, z: Math.min(s.z, clamp(11 + Math.log2(Math.min(w, h * 1.1) / 390), 10.6, 11.9) + (s.z > 11.9 ? 1 : 0)), d: h < 420 ? .8 : .84 }; };
const between = (a, b, e, dip = 0, level = 0) => ({ x: mix(a.x, b.x, e), y: mix(a.y, b.y, e), z: mix(a.z, b.z, e) - dip, d: mix(mix(a.d, b.d, e), .5, level) });
function camera(m, w, h) {
  if (m.is === 'start') { const c = wide(w, h); return { ...c, z: c.z - .12 + .12 * out(m.u) }; }
  if (m.is === 'stay') { const c = near(m.i, w, h); return { ...c, z: c.z + .08 * m.u }; }
  if (m.is === 'end') { const c = near(m.i, w, h); return between({ ...c, z: c.z + .08 }, wide(w, h), ease(clamp(m.u * 2))); }
  const a = m.i ? near(m.i - 1, w, h) : wide(w, h), b = near(m.i, w, h);
  if (m.i) a.z += .08;
  const fits = Math.log2((Math.min(w, h) * .55) / Math.max(Math.hypot(a.x - b.x, a.y - b.y), 1e-9) / 256), hump = Math.sin(Math.PI * m.u);
  return between(a, b, ease(m.u), m.i ? Math.max(0, (a.z + b.z) / 2 - fits) * hump ** .75 : 0, m.i ? hump ** .6 : 0);
}

// ---- Pictures. Each is only opened once it's needed, and the map forgets the squares it hasn't shown for the longest time. ----
const opened = new Map(), KEPT = 220;
const pause = (ms) => new Promise((done) => setTimeout(done, ms));
let waiting = [], changed = () => {}, film = false;
function picture(key, src) {
  let p = opened.get(key);
  if (p) { opened.delete(key); opened.set(key, p); if (!p.ok && !p.bad) waiting.push(p); return p.ok ? p.im : null; }
  p = { im: new Image(), ok: false };
  opened.set(key, p);
  const here = new Promise((done, bad) => { p.im.onload = done; p.im.onerror = bad; });
  p.im.src = src;
  // Opened before it's drawn, so nothing stutters. A page nobody sees, like the one the video is made from, can wait for that forever.
  p.done = here.then(() => (film ? 0 : Promise.race([p.im.decode().catch(() => {}), pause(400)]))).then(() => { p.ok = true; changed(); }, () => { p.bad = true; });
  waiting.push(p);
  return null;
}
function forget() { for (const key of opened.keys()) { if (opened.size <= KEPT) break; if (key[0] !== 'p') opened.delete(key); } }
const srcOf = (i) => document.getElementById(`p${i}`)?.getAttribute('src');
const photo = (i) => { const src = srcOf(i); return src ? picture(`p${i}`, src) : null; };
const square = (key) => { const src = LAND[key]; return src ? picture(key, src.length > 200 ? `data:image/webp;base64,${src}` : src) : null; };

// ---- Drawing. The page and the video use the same. ----
const DARK = '#0b2b38', DEEPEST = 13;
/** One level of the map. Where a square isn't there, or not opened yet, a piece of a larger one stands in for it. */
function land(g, w, h, cam, level, alpha, px) {
  const n = 2 ** level, size = (256 * 2 ** cam.z) / n, x0 = cam.x * n - w / 2 / size, y0 = cam.y * n - (h * cam.d) / size;
  g.globalAlpha = alpha;
  for (let j = Math.max(0, Math.floor(y0)); j < Math.min(n, y0 + h / size); j++)
    for (let i = Math.floor(x0); i < x0 + w / size; i++) {
      const c = ((i % n) + n) % n, x = (i - x0) * size, y = (j - y0) * size, im = square(`${level}/${c}/${j}`);
      if (im) g.drawImage(im, x, y, size + px, size + px);
      else if (alpha === 1)
        for (let k = 1; k <= level; k++) {
          const up = square(`${level - k}/${c >> k}/${j >> k}`);
          if (!up) continue;
          const part = up.naturalWidth / 2 ** k;
          g.drawImage(up, (c - ((c >> k) << k)) * part, (j - ((j >> k) << k)) * part, part, part, x, y, size + px, size + px);
          break;
        }
    }
  g.globalAlpha = 1;
}
const COLORS = (() => { const c = document.createElement('canvas'); c.width = 256; c.height = 1; const g = c.getContext('2d'), l = g.createLinearGradient(0, 0, 256, 0);
  for (const [at, color] of [[0, 'rgba(190,40,90,0)'], [.12, 'rgba(200,44,92,.35)'], [.35, 'rgba(240,76,80,.72)'], [.65, 'rgba(255,160,72,.88)'], [1, 'rgba(255,244,205,.96)']]) l.addColorStop(at, color);
  g.fillStyle = l; g.fillRect(0, 0, 256, 1); return g.getImageData(0, 0, 256, 1).data; })();
const warm = document.createElement('canvas'), warmth = warm.getContext('2d', { willReadFrequently: true }), dot = document.createElement('canvas');
{ dot.width = dot.height = 64; const g = dot.getContext('2d'), r = g.createRadialGradient(32, 32, 0, 32, 32, 32); r.addColorStop(0, 'rgba(0,0,0,1)'); r.addColorStop(.4, 'rgba(0,0,0,.5)'); r.addColorStop(1, 'rgba(0,0,0,0)'); g.fillStyle = r; g.fillRect(0, 0, 64, 64); }
let warmKey = '';
/** Where photos were. It's soft, so a small picture is enough, and one that would come out the same isn't drawn again. */
function heat(g, w, h, to, cam, count, alpha) {
  const k = Math.min(.2, 150 / Math.max(w, h)), r = clamp(20 + (cam.z - 7) * 6, 18, 44) * k * 1.3, W = Math.max(1, Math.round(w * k)), H = Math.max(1, Math.round(h * k)), key = [W, H, cam.x, cam.y, cam.z, cam.d, count].join();
  if (key !== warmKey) {
    warmKey = key;
    if (warm.width !== W || warm.height !== H) { warm.width = W; warm.height = H; } else warmth.clearRect(0, 0, W, H);
    const each = clamp(.022 + (cam.z - 7) * .02, .022, .12) * clamp(70 / busiest, .15, 5);
    let any = false;
    for (const d of HEAT) {
      const n = Math.min(d.n, count - d.before);
      if (n <= 0) break;
      const [x, y] = to(d.x, d.y);
      if (x < -60 || y < -60 || x > w + 60 || y > h + 60) continue;
      warmth.globalAlpha = 1 - (1 - Math.min(.5, each)) ** n; warmth.drawImage(dot, x * k - r, y * k - r, r * 2, r * 2); any = true;
    }
    if (any) {
      const px = warmth.getImageData(0, 0, W, H), p = px.data;
      for (let i = 3; i < p.length; i += 4) if (p[i]) { const c = p[i] * 4; p[i - 3] = COLORS[c]; p[i - 2] = COLORS[c + 1]; p[i - 1] = COLORS[c + 2]; p[i] = COLORS[c + 3]; }
      warmth.putImageData(px, 0, 0);
    }
  }
  g.globalAlpha = alpha; g.imageSmoothingQuality = 'high'; g.drawImage(warm, 0, 0, w, h); g.globalAlpha = 1;
}
const NAME = (size, weight) => `${weight} ${size}px "Avenir Next Condensed","Roboto Condensed","Arial Narrow",sans-serif`;
const word = (g, text, x, y, size, color = '#fff', weight = 700) => { g.font = NAME(size, weight); g.lineJoin = 'round'; g.lineWidth = Math.max(3, size / 7); g.strokeStyle = DARK; g.strokeText(text, x, y); g.fillStyle = color; g.fillText(text, x, y); };
const lengths = new Map(), long = (g, text, size, weight) => { const key = `${size} ${weight} ${text}`; if (!lengths.has(key)) { g.font = NAME(size, weight); lengths.set(key, g.measureText(text).width); } return lengths.get(key); };
/** A name in as few lines as it takes, smaller when it has to be. */
function lines(g, text, width, size, most) {
  for (; ; size -= 2) {
    const made = [''];
    for (const one of text.split(' ')) { const more = made.at(-1) ? `${made.at(-1)} ${one}` : one; if (made.at(-1) && long(g, more, size, 700) > width) made.push(one); else made[made.length - 1] = more; }
    if (size <= 20 || (made.length <= most && made.every((l) => long(g, l, size, 700) <= width))) return { made: made.slice(0, most), size };
  }
}
/** How much a name may show: nothing while it touches the photos, the title or the credit, and it comes and goes along with them. */
const free = (clear, a, b, c, d) => clear.reduce((n, o) => (a < o.x1 && c > o.x0 && b < o.y1 && d > o.y0 ? Math.min(n, 1 - o.see) : n), 1);
/** The names on the map itself. Each shows from as close as it has room next to the more important ones, so none jumps in and out. */
let shown = null;
function towns(g, w, h, to, cam, clear) {
  shown ??= (() => {
    const taken = STOPS.map((s) => ({ x: s.x, y: s.y, w: 2 * (long(g, s.name, 17, 600) + 18), h: 20, z: 0 })), all = [];
    for (const [x, y, name, first, country] of TOWNS) {
      const size = country ? 14 : 12.5, box = { x, y, w: long(g, name, size, 600) + 14, h: size + 6, z: first };
      for (const o of [...taken, ...all]) {
        const wants = Math.min(Math.log2((box.w + o.w) / 2 / 256 / Math.max(Math.abs(o.x - x), 1e-12)), Math.log2((box.h + o.h) / 2 / 256 / Math.max(Math.abs(o.y - y), 1e-12)));
        box.z = Math.max(box.z, wants);
      }
      if (box.z < 14) all.push({ ...box, name, size, country });
    }
    return all;
  })();
  g.textAlign = 'center'; g.lineJoin = 'round';
  for (const o of shown) {
    const see = clamp((cam.z - o.z) * 3) * (o.country ? clamp(7.5 - cam.z) : 1);
    if (!see) continue;
    const [x, y] = to(o.x, o.y);
    if (x < -40 || y < 0 || x > w + 40 || y > h) continue;
    const show = see * free(clear, x - o.w / 2 + 4, y - o.h / 2, x + o.w / 2 - 4, y + o.h / 2);
    if (!show) continue;
    g.font = NAME(o.size, 600); g.globalAlpha = show * .55; g.lineWidth = 2.5; g.strokeStyle = 'rgba(11,43,56,.55)'; g.strokeText(o.name, x, y); g.globalAlpha = show * .72; g.fillStyle = '#e6eee6'; g.fillText(o.name, x, y);
  }
  g.globalAlpha = 1;
}
function way(g, to, s, until, done) {
  const line = s.line;
  g.beginPath(); g.moveTo(...to(line[0][0], line[0][1]));
  for (let i = 1; i < line.length; i++) {
    const a = line[i - 1], b = line[i];
    if (b[2] > until) { const u = clamp((until - a[2]) / (b[2] - a[2] || 1)); g.lineTo(...to(mix(a[0], b[0], u), mix(a[1], b[1], u))); break; }
    g.lineTo(...to(b[0], b[1]));
  }
  g.setLineDash(s.how === 'plane' ? [9, 7] : s.how === 'boat' ? [1, 7] : []); g.lineCap = g.lineJoin = 'round'; g.lineWidth = 3; g.strokeStyle = done ? 'rgba(255,255,255,.62)' : '#fff'; g.stroke(); g.setLineDash([]);
}
const along = (line, u) => { let i = 1; while (i < line.length - 1 && line[i][2] < u) i++; const a = line[i - 1], b = line[i], v = clamp((u - a[2]) / (b[2] - a[2] || 1)); return { x: mix(a[0], b[0], v), y: mix(a[1], b[1], v), turn: Math.atan2(b[1] - a[1], b[0] - a[0]) }; };
// The photos of a place lie on one panel in the dark color of the page, which also shows between them. The curves inside run along the one outside.
const PANEL = '#0a2632', EDGE = 6, ROUND = 14, INNER = ROUND - EDGE, REST = 24;
/** The photos of a place as large as there's room for, whole, in rows. */
function layout(names, w, h) {
  const shape = (n) => PHOTOS[n].w / PHOTOS[n].h, most = h * (h < 420 ? .64 : .7);
  const ways = names.length === 1 ? [[1]] : names.length === 2 ? [[2], [1, 1]] : [[3], [1, 2], [2, 1]];
  let best = null;
  for (const cut of ways) {
    let at = 0; const rows = cut.map((n) => names.slice(at, (at += n)));
    const high = (r, width) => (width - EDGE * (r.length - 1)) / r.reduce((a, n) => a + shape(n), 0), tall = (width) => rows.reduce((s, r) => s + high(r, width), EDGE * (rows.length - 1));
    let width = Math.min(w - 28, 980); while (tall(width) > most + .5) width *= Math.min(.999, most / tall(width));
    if (!best || width * tall(width) > best.area * 1.02) best = { rows, width, high, area: width * tall(width) };
  }
  const boxes = []; let y = EDGE;
  for (const r of best.rows) { const height = best.high(r, best.width); let x = EDGE; for (const n of r) { boxes.push({ n, x, y, w: height * shape(n), h: height }); x += height * shape(n) + EDGE; } y += height + EDGE; }
  return { boxes, w: best.width + 2 * EDGE, h: y };
}
const sheets = new Map();
/** The panel with its photos, drawn once. After that it moves and fades as one picture, so the map never shows through half of it. */
function sheet(names, w, h, dots) {
  const ims = names.map(photo), key = [names, w, h, dots, ims.map((im) => (im ? 1 : 0))].join('|');
  let s = sheets.get(key);
  if (s) return s;
  const l = layout(names, w, h), c = document.createElement('canvas');
  c.width = Math.ceil(l.w * dots); c.height = Math.ceil(l.h * dots);
  const g = c.getContext('2d'); g.scale(dots, dots); g.imageSmoothingQuality = 'high';
  g.fillStyle = PANEL; g.beginPath(); g.roundRect(0, 0, l.w, l.h, ROUND); g.fill();
  l.boxes.forEach((b, i) => { if (ims[i]) g.drawImage(ims[i], b.x, b.y, b.w, b.h); else { g.fillStyle = '#17404f'; g.fillRect(b.x, b.y, b.w, b.h); } });
  // The corners of the photos are covered with the panel's own color, which costs less than cutting each photo.
  g.fillStyle = PANEL; g.beginPath();
  for (const { x, y, w: a, h: b } of l.boxes) for (const [cx, cy, sx, sy] of [[x, y, 1, 1], [x + a, y, -1, 1], [x, y + b, 1, -1], [x + a, y + b, -1, -1]]) { g.moveTo(cx - sx * .5, cy - sy * .5); g.lineTo(cx + sx * INNER, cy - sy * .5); g.lineTo(cx + sx * INNER, cy); g.arcTo(cx, cy, cx, cy + sy * INNER, INNER); g.lineTo(cx - sx * .5, cy + sy * INNER); g.closePath(); }
  g.fill();
  s = { ...l, c };
  if (sheets.size > 5) sheets.delete(sheets.keys().next().value);
  sheets.set(key, s);
  return s;
}
/** The panels of a place at this moment: the one that's on, and for a moment the one before it, which stays until it's covered. */
function plan(m, [x, y], w, h, dots) {
  const { pages } = STOPS[m.i], each = m.long / pages.length, k = Math.min(pages.length - 1, Math.floor(m.sec / each)), sec = m.sec - k * each, begun = sec - (k ? 0 : .1);
  const put = (names, see, up) => { const l = sheet(names, w, h, dots); return { l, see, up, left: clamp(x - l.w / 2, 8, Math.max(8, w - l.w - 8)), top: y - REST - l.h + up }; };
  return [...(k && sec < .35 ? [put(pages[k - 1], 1 - clamp((sec - .15) / .2), 0)] : []), put(pages[k], clamp(begun / .18) * (k === pages.length - 1 ? clamp((each - sec) / .18) : 1), (1 - out(begun / .45)) * 26)];
}
/** The title of a place in the video: its lines, and the room it takes. */
function titled(g, w, h, m) {
  const s = STOPS[m.i], l = lines(g, s.name, w - 40, 36, 2), y = h - 58 - (l.made.length - 1) * l.size;
  return { ...l, y, x0: 12, y0: y - l.size * .6, x1: 28 + Math.max(...l.made.map((t) => long(g, t, l.size, 700)), long(g, s.when, 18, 600)), y1: h - 16, see: clamp(m.sec / .4) * clamp((m.long - m.sec) / .35) };
}
/** The room that the words at the start and at the end of the video take. */
function headed(g, w, h, m) {
  const y = h * (h < 420 ? .17 : .13), end = m.is === 'end', l = lines(g, end ? COUNT : TITLE, w - 44, end ? 36 : 46, end ? 1 : 3);
  return { x0: 12, y0: y - l.size * .6, x1: 30 + Math.max(...l.made.map((t) => long(g, t, l.size, 700)), end ? 0 : long(g, DATES, 19, 600)), y1: y + (l.made.length - .3) * l.size + (end ? 0 : 14), see: end ? clamp((m.u - .4) * 5) : m.is === 'go' ? 1 - clamp(m.u * 4) : clamp(m.u * 5) };
}
function mover(g, x, y, s, turn, alpha) {
  const mark = MARKS[s.how];
  g.save(); g.globalAlpha = alpha; g.translate(x, y); g.beginPath(); g.arc(0, 0, mark ? 20 : 8, 0, 7); g.fillStyle = '#fff'; g.fill(); g.lineWidth = 2.5; g.strokeStyle = DARK; g.stroke();
  if (mark) { if (s.how === 'plane') g.rotate(turn + Math.PI / 2); else if (Math.cos(turn) < 0) g.scale(-1, 1); g.scale(1.26, 1.26); g.translate(...(s.how === 'plane' ? [-11.5, -12.5] : [-12, -12])); g.fillStyle = '#0a2632'; g.fill(mark, 'evenodd'); }
  g.restore();
}
function draw(g, w, h, t, { cam, view = 'journey', film = false, dots = 2 } = {}) {
  const m = moment(t); cam ??= camera(m, w, h);
  const S = 256 * 2 ** cam.z, to = (x, y) => [(x - cam.x) * S + w / 2, (y - cam.y) * S + h * cam.d];
  g.fillStyle = '#0e3445'; g.fillRect(0, 0, w, h); g.imageSmoothingEnabled = true; g.imageSmoothingQuality = film ? 'high' : 'medium';
  const level = clamp(cam.z - 1 + Math.log2(dots), 0, DEEPEST), low = Math.floor(level);
  land(g, w, h, cam, low, 1, 1 / dots);
  if (low < DEEPEST && level - low > .12) land(g, w, h, cam, low + 1, soft((level - low - .12) / .5), .5 / dots);
  const all = view === 'heat', count = Math.round(taken(m)), spots = STOPS.map((s) => to(s.x, s.y));
  // Where the photos, the title and the credit are, before anything else, so names and lines stay clear of them.
  const panels = m.is === 'stay' && !all && cam.z > STOPS[m.i].z - 2 ? plan(m, spots[m.i], w, h, dots) : [], title = film && m.is === 'stay' ? titled(g, w, h, m) : null;
  const clear = [...panels.map((p) => ({ x0: p.left - 4, y0: p.top - 4, x1: p.left + p.l.w + 4, y1: p.top + p.l.h + 6, see: p.see })), ...(title ? [title] : []), ...(film && (m.is === 'end' || m.i < 1) && m.is !== 'stay' ? [headed(g, w, h, m)] : []), { x0: w - (film ? 78 : 104), y0: h - (film ? 22 : 24), x1: w, y1: h, see: 1 }];
  towns(g, w, h, to, cam, clear);
  heat(g, w, h, to, cam, count, all ? 1 : m.is === 'end' ? mix(.6, .95, clamp(m.u * 2)) : .6);
  // The way so far, and who's moving on it.
  const ways = () => STOPS.forEach((s, i) => { if (s.line && i <= m.i) way(g, to, s, i === m.i && m.is === 'go' ? ease(m.u) : 1, i < m.i || all); });
  if (title?.see) {
    // The line makes room for the title, or the date couldn't be read.
    const box = [title.x0, title.y0, title.x1 - title.x0, title.y1 - title.y0, 10], round = new Path2D(), rest = new Path2D();
    round.roundRect(...box); rest.rect(0, 0, w, h); rest.roundRect(...box);
    g.save(); g.clip(rest, 'evenodd'); ways(); g.restore();
    if (title.see < 1) { g.save(); g.clip(round); g.globalAlpha = 1 - title.see; ways(); g.restore(); }
  } else ways();
  const going = m.is === 'go' && m.i && !all ? along(STOPS[m.i].line, ease(m.u)) : null, moving = going && to(going.x, going.y), named = [];
  g.textBaseline = 'middle';
  STOPS.forEach((s, i) => {
    const here = i === m.i && m.is === 'stay', been = i < m.i || (i === m.i && m.is !== 'go') || m.is === 'start' || all; const [x, y] = spots[i];
    if (x < -90 || x > w + 90 || y < -40 || y > h + 40) return;
    g.beginPath(); g.arc(x, y, here ? 7 : 4.5, 0, 7); g.fillStyle = been ? '#fff' : '#b9d3da'; g.fill(); g.lineWidth = 2.5; g.strokeStyle = DARK; g.stroke();
    if (film && here) return;
    // A name goes right of its place, or left of it, or stays out where there's no room.
    const wide = long(g, s.name, 17, 600), side = [1, -1].find((d) => {
      const a = d > 0 ? x + 9 : x - 12 - wide, box = [a, y - 9, a + wide + 3, y + 9];
      return a > 4 && box[2] < w - 4 && !spots.some(([ox, oy], j) => j !== i && ox > box[0] - 6 && ox < box[2] + 6 && oy > box[1] - 5 && oy < box[3] + 5)
        && !named.some((n) => n[0] < box[2] && n[2] > box[0] && n[1] < box[3] && n[3] > box[1]) && !(moving && moving[0] > box[0] - 20 && moving[0] < box[2] + 20 && Math.abs(moving[1] - y) < 28) && named.push(box);
    });
    if (!side) return;
    g.globalAlpha = free(clear, side > 0 ? x + 9 : x - 12 - wide, y - 9, side > 0 ? x + 12 + wide : x - 9, y + 9);
    if (g.globalAlpha) { g.textAlign = side > 0 ? 'left' : 'right'; word(g, s.name, x + side * 12, y, 17, '#fff', 600); }
    g.globalAlpha = 1;
  });
  if (going) mover(g, ...moving, STOPS[m.i], going.turn, clamp(Math.min(m.u, 1 - m.u) * 12));
  draw.boxes = [];
  for (const { l, left, top, up, see } of panels) {
    if (!see) continue;
    // A point on the panel says which place it belongs to.
    const [x, y] = spots[m.i], at = clamp(x, left + ROUND + 9, left + l.w - ROUND - 9);
    g.globalAlpha = see; g.fillStyle = PANEL; g.beginPath(); g.moveTo(at - 9, top + l.h - 1); g.lineTo(x, y - 10 + up); g.lineTo(at + 9, top + l.h - 1); g.fill();
    g.drawImage(l.c, left, top, l.w, l.h); g.globalAlpha = 1;
    draw.boxes = l.boxes.map((b) => ({ ...b, x: b.x + left, y: b.y + top }));
  }
  // Open the next photos before they're needed.
  const next = m.is === 'go' ? m.i : m.is === 'start' ? 0 : m.i + 1;
  STOPS[next]?.pages[0].forEach(photo);
  if (film) words(g, w, h, m);
  if (opened.size > KEPT + 40) forget();
}
/** What the video says itself, because it has no page around it. */
function words(g, w, h, m) {
  const say = (text, x, y, size, color, weight) => word(g, text, x, y, size, color, weight), quiet = '#d6e6ea';
  g.textAlign = 'left';
  const top = h * (h < 420 ? .17 : .13);
  if (m.is === 'start' || (m.is === 'go' && !m.i)) {
    g.globalAlpha = m.is === 'go' ? 1 - clamp(m.u * 4) : clamp(m.u * 5);
    const { made, size } = lines(g, TITLE, w - 44, 46, 3);
    made.forEach((l, i) => say(l, 22, top + i * size, size)); say(DATES, 22, top + made.length * size - size * .22, 19, quiet, 600);
  }
  if (m.is === 'stay') {
    const { made, size, y, see } = titled(g, w, h, m);
    g.globalAlpha = see;
    made.forEach((l, i) => say(l, 20, y + i * size, size)); say(STOPS[m.i].when, 20, h - 30, 18, quiet, 600);
  }
  if (m.is === 'end') {
    g.globalAlpha = clamp((m.u - .4) * 5);
    say(COUNT, 22, top, lines(g, COUNT, w - 44, 36, 1).size);
    ['Map data from OpenStreetMap', 'openstreetmap.org/copyright', 'Heights: Mapzen Terrain Tiles and their sources'].forEach((l, i) => say(l, 22, h - 60 + i * 18, 14, quiet, 600));
  } else {
    g.globalAlpha = 1; g.textAlign = 'right'; say('OpenStreetMap', w - 10, h - 11, 11, quiet, 600);
  }
  g.globalAlpha = 1;
}

// ---- The page. ----
const $ = (id) => document.getElementById(id), map = $('map'), g = map.getContext('2d', { alpha: false }), app = $('app');
let view = 'journey', t = still ? stays[0].at + 1.6 : 0, playing = false, own = null, back = 1, size = { w: 1, h: 1 }, dots = 1, last = 0, says = '', dirty = true;
changed = () => { dirty = true; };
const scene = () => camera(moment(t), size.w, size.h), now = () => (own ? (back < 1 ? between(own, scene(), ease(back)) : own) : view === 'heat' ? wide(size.w, size.h) : scene());
const ICON = { play: '<svg viewBox="0 0 24 24"><path d="M7 4.500v15l12.500-7.500z"/></svg>', pause: '<svg viewBox="0 0 24 24"><path d="M6 5h4.500v14H6zM13.500 5H18v14h-4.500z"/></svg>' };
const many = (n) => `${n.toLocaleString('en')} ${n === 1 ? 'photo' : 'photos'}`;
const made = (tag, text = '', more = {}) => Object.assign(document.createElement(tag), { textContent: text, ...more });
$('stops').append(...STOPS.map((s, i) => { const li = made('li'), b = made('button'); b.dataset.i = i; b.append(made('img', '', { src: srcOf(s.pages[0][0]) ?? '', alt: '', loading: 'lazy' }), made('b', s.name), made('span', [s.when.replace(/^(\w{3})\w*day /, '$1 '), many(s.count)].filter(Boolean).join(', '))); li.append(b); return li; }));
/** The place a moment is about. */
const stopOf = (m) => clamp(m.i ?? 0, 0, STOPS.length - 1);
function about() {
  const m = moment(t), s = STOPS[m.i], key = [view, m.is, m.i, playing].join();
  $('seek').value = Math.round((t / T) * 1000);
  if (key === says) return; says = key;
  $('play').innerHTML = ICON[playing ? 'pause' : 'play']; $('play').setAttribute('aria-label', playing ? 'Pause' : 'Play');
  const how = BY[s?.how], [name, more] = view === 'video' ? ['As a video', FILM?.about ?? ''] : view === 'heat' ? ['The warmest places', 'Press one to see its photos'] : m.is === 'start' ? [STOPS.length > 1 ? `${STOPS.length} places` : STOPS[0].name, DATES] : m.is === 'end' ? ['The whole trip', COUNT]
    : m.is === 'go' ? [`To ${s.name}`, how ? how[0].toUpperCase() + how.slice(1) : s.when] : [s.name, [s.when, many(s.count)].filter(Boolean).join(', ')];
  $('place').parentNode.ariaLive = playing ? 'off' : 'polite'; $('map').setAttribute('aria-label', `Map of the trip. Open the photos of ${STOPS[stopOf(m)].name}`);
  $('place').textContent = name; $('about').textContent = more; $('seek').setAttribute('aria-valuetext', name);
  document.querySelectorAll('#stops button').forEach((b, i) => { const on = view === 'journey' && i === m.i && m.is !== 'end'; if (on === b.hasAttribute('aria-current')) return; if (!on) b.removeAttribute('aria-current'); else b.setAttribute('aria-current', 'true'); if (on) { const box = innerWidth < 900 ? $('stops') : document.querySelector('aside'), to = { behavior: still ? 'auto' : 'smooth' }; if (innerWidth < 900) box.scrollTo({ left: b.offsetLeft - box.offsetLeft - 16, ...to }); else if (b.offsetTop < box.scrollTop || b.offsetTop + b.offsetHeight > box.scrollTop + box.clientHeight) box.scrollTo({ top: b.offsetTop - box.clientHeight / 2, ...to }); } });
}
// A tick for each photo in its own color, where it comes in the journey, as high as what was chosen. Drawn once dim and once lit.
const TICKS = STOPS.flatMap((s, i) => s.ticks.map(([color, up], k) => ({ at: (stays[i].at + ((k + .5) / s.ticks.length) * stays[i].for) / T, up, color, thin: stays[i].for / T / s.ticks.length })));
const strips = [];
function strip() {
  const c = $('ticks'), w = c.clientWidth, h = c.clientHeight, d = devicePixelRatio || 1; if (!w) return;
  const W = Math.round(w * d), H = Math.round(h * d);
  if (c.width !== W || !strips.length) {
    c.width = W; c.height = H;
    [.34, 1].forEach((lit, n) => { const s = strips[n] = document.createElement('canvas'); s.width = W; s.height = H; const p = s.getContext('2d'); p.fillStyle = '#17404f'; p.fillRect(0, H - 2 * d, W, 2 * d); p.globalAlpha = lit;
      for (const k of TICKS) { const wide = clamp(k.thin * W * .72, d * .75, 6 * d); p.fillStyle = k.color; p.fillRect(k.at * W - wide / 2, H - k.up * (H - 2 * d), wide, k.up * (H - 2 * d)); } });
  }
  const p = c.getContext('2d'), x = Math.round(clamp(t / T) * W); p.clearRect(0, 0, W, H);
  if (x) p.drawImage(strips[1], 0, 0, x, H, 0, 0, x, H);
  if (x < W) p.drawImage(strips[0], x, 0, W - x, H, x, 0, W - x, H);
  p.fillStyle = '#fff'; p.fillRect(clamp(x - 1.5 * d, 0, W - 3 * d), 0, 3 * d, H);
}
function frame(at) {
  requestAnimationFrame(frame);
  if (film) return;
  const dt = Math.min(.1, (at - last) / 1000); last = at;
  if (playing) { t += dt; if (t >= T) { t = T; playing = false; } dirty = true; }
  if (own && back < 1) { back = Math.min(1, back + dt / .7); if (back === 1) own = null; dirty = true; }
  if (dirty) { dirty = false; waiting = []; if (view !== 'video') { g.setTransform(dots, 0, 0, dots, 0, 0); draw(g, size.w, size.h, t, { cam: now(), view, dots }); strip(); } about(); }
}
// A very large screen gets a little less detail than it has, so moving stays smooth.
const fit = () => { size = { w: map.clientWidth, h: map.clientHeight }; if (!size.w) return; dots = Math.min(2, devicePixelRatio || 1, Math.max(1, Math.sqrt(3.2e6 / (size.w * size.h)))); map.width = Math.round(size.w * dots); map.height = Math.round(size.h * dots); strips.length = 0; dirty = true; };
function show(next) {
  view = next; app.dataset.view = next; own = null; back = 1; $('near').hidden = true; dirty = true;
  document.querySelectorAll('#views button').forEach((b) => b.setAttribute('aria-pressed', b.dataset.to === next));
  $('video').hidden = next !== 'video'; $('zoom').hidden = map.hidden = $('credit').hidden = next === 'video';
  if (next === 'heat') { playing = false; t = T; } else if (next === 'video') playing = false; else { if (t >= T) t = 0; playing = !still; }
  if (next === 'video') { const v = $('video'); if (!v.src) v.src = FILM.url ?? URL.createObjectURL(new Blob([Uint8Array.from(atob(FILM.data), (c) => c.charCodeAt(0))], { type: 'video/mp4' })); v.play().catch(() => {}); } else $('video').pause();
}
$('views').onclick = (e) => { const to = e.target.dataset.to; if (to && to !== view) show(to); };
function toggle() { if (view === 'heat') { show('journey'); playing = true; return; } if (view === 'video') return; playing = !playing; $('near').hidden = true; if (playing && t >= T) t = 0; if (playing && own) back = 0; dirty = true; }
$('play').onclick = toggle;
function jump(i) { if (view !== 'journey') show('journey'); playing = false; own = null; $('near').hidden = true; const s = stays[clamp(i, 0, STOPS.length - 1)]; t = s.at + Math.min(1.5, s.for / STOPS[s.i].pages.length * .55); dirty = true; }
$('stops').onclick = (e) => { const b = e.target.closest('button'); if (b) jump(+b.dataset.i); };
$('seek').oninput = (e) => { t = (e.target.value / 1000) * T; playing = false; if (view === 'journey') own = null; $('near').hidden = true; dirty = true; };
addEventListener('keydown', (e) => { if ((e.target.matches('input,video,#stops *') && e.key !== ' ') || $('full').open || e.metaKey || e.ctrlKey) return; const m = moment(t); if (e.key === ' ' && !e.target.closest('button,summary,a')) { e.preventDefault(); toggle(); } else if (e.key === 'ArrowRight') jump(m.is === 'go' ? m.i : m.i + 1); else if (e.key === 'ArrowLeft') jump(m.i - 1); else if (e.key === 'Escape' && !$('near').hidden) $('close').click(); });

// Moving the map by hand.
const least = () => Math.max(Math.log2(size.h / 256), Math.min(5, wide(size.w, size.h).z - 1.5));
function keep(c) { c.z = clamp(c.z, least(), 13.5); const S = 256 * 2 ** c.z; c.y = clamp(c.y, (size.h * c.d) / S, 1 - (size.h * (1 - c.d)) / S); return c; }
function take() { if (!own || back < 1) { own = { ...now() }; back = 1; } playing = false; dirty = true; }
function zoomAt(px, py, by) { take(); const a = 256 * 2 ** own.z, x = own.x + (px - size.w / 2) / a, y = own.y + (py - size.h * own.d) / a; own.z = clamp(own.z + by, least(), 13.5); const b = 256 * 2 ** own.z; own.x = x - (px - size.w / 2) / b; own.y = y - (py - size.h * own.d) / b; keep(own); }
const fingers = new Map(); let moved = 0;
const spot = (e) => { const r = map.getBoundingClientRect(); return [e.clientX - r.left, e.clientY - r.top]; };
map.onpointerdown = (e) => { map.setPointerCapture(e.pointerId); fingers.set(e.pointerId, spot(e)); if (fingers.size === 1) moved = 0; };
map.onpointermove = (e) => {
  const was = fingers.get(e.pointerId); if (!was) return; const is = spot(e), other = [...fingers].find(([id]) => id !== e.pointerId)?.[1];
  moved += Math.hypot(is[0] - was[0], is[1] - was[1]); fingers.set(e.pointerId, is); if (moved < 5) return;
  if (other) zoomAt((is[0] + other[0]) / 2, (is[1] + other[1]) / 2, Math.log2(Math.hypot(is[0] - other[0], is[1] - other[1]) / Math.max(1, Math.hypot(was[0] - other[0], was[1] - other[1]))));
  take(); const S = 256 * 2 ** own.z, part = other ? .5 : 1; own.x -= ((is[0] - was[0]) * part) / S; own.y -= ((is[1] - was[1]) * part) / S; keep(own);
};
map.onpointercancel = (e) => fingers.delete(e.pointerId);
map.onpointerup = (e) => { const alone = fingers.size === 1; fingers.delete(e.pointerId); if (alone && moved < 5) press(...spot(e)); };
// What's drawn on the map can't be reached with a key or a screen reader, so for them it opens the photos of the place it's at. A finger has a click as well, after its own press.
const all = () => { list(HEAT.filter((d) => d.i === stopOf(moment(t)))); $('shots').querySelector('button')?.focus(); };
map.onkeydown = (e) => { if (e.key !== 'Enter') return; e.preventDefault(); all(); };
map.onclick = (e) => { if (!e.detail) all(); };
map.addEventListener('wheel', (e) => { e.preventDefault(); zoomAt(...spot(e), -e.deltaY * (e.ctrlKey ? .01 : .0025)); }, { passive: false });
$('in').onclick = () => zoomAt(size.w / 2, size.h * now().d, .7); $('out').onclick = () => zoomAt(size.w / 2, size.h * now().d, -.7); $('whole').onclick = () => { take(); own = wide(size.w, size.h); };
/** Pressing opens a photo, or shows what was taken around that spot. */
function press(px, py) {
  const hit = (draw.boxes ?? []).find((b) => px >= b.x && px <= b.x + b.w && py >= b.y && py <= b.y + b.h); if (hit) { playing = false; dirty = true; return open(hit.n, STOPS[moment(t).i].name); }
  const c = now(), S = 256 * 2 ** c.z, count = taken(moment(t)), close = HEAT.filter((d) => d.before < count && Math.hypot((d.x - c.x) * S + size.w / 2 - px, (d.y - c.y) * S + size.h * c.d - py) < 36);
  if (close.length) list(close); else $('near').hidden = true;
}
/** Shows the photos of these spots below the map. */
function list(here) {
  playing = false; dirty = true;
  const sum = here.reduce((n, d) => n + d.n, 0), by = new Map(); for (const d of here) by.set(d.i, (by.get(d.i) ?? 0) + d.n);
  const found = [...by].sort((a, b) => b[1] - a[1]), some = found.flatMap(([i]) => here.filter((d) => d.i === i).flatMap((d) => d.photos)).slice(0, 60);
  $('nearname').textContent = STOPS[found[0][0]].name + (found.length > 1 ? ` and ${found.length - 1} more` : ''); $('nearcount').textContent = many(sum) + (some.length < sum ? `, ${some.length} of them in this page` : '');
  $('shots').replaceChildren(...some.map((p, k) => { const b = made('button', '', { ariaLabel: [`Photo ${k + 1} of ${some.length}`, PHOTOS[p].day].filter(Boolean).join(', ') }); b.dataset.p = p; b.append(made('img', '', { src: srcOf(p) ?? '', alt: '', width: PHOTOS[p].w, height: PHOTOS[p].h, loading: 'lazy' })); return b; })); $('shots').scrollLeft = 0; $('near').hidden = false;
}
const open = (p, name) => { $('big').src = srcOf(p); $('big').alt = [`Photo from ${name}`, PHOTOS[p].day].filter(Boolean).join(', '); $('full').showModal(); };
$('shots').onclick = (e) => { const b = e.target.closest('button'); if (b) open(b.dataset.p, $('nearname').textContent); };
$('close').onclick = () => { $('near').hidden = true; map.focus({ preventScroll: true }); }; $('shut').onclick = () => $('full').close(); $('full').onclick = (e) => { if (e.target === $('full')) $('full').close(); };

// The video is drawn with this, one frame at a time, and each only once all of its pictures are open.
const page = document.createElement('canvas');
window.film = {
  seconds: T,
  async frame(at, w, h, dots, quality = .95) {
    film = true;
    if (page.width !== w * dots || page.height !== h * dots) { page.width = w * dots; page.height = h * dots; }
    const p = page.getContext('2d', { alpha: false }); p.setTransform(dots, 0, 0, dots, 0, 0);
    for (let tries = 0; ; tries++) {
      waiting = []; draw(p, w, h, at, { film: true, dots });
      if (!waiting.length) break;
      if (tries > 20) throw new Error('A picture didn\'t open');
      await Promise.race([Promise.all(waiting.map((o) => o.done)), pause(1000)]);
    }
    return page.toDataURL('image/jpeg', quality).slice(23);
  },
};
$('plain').hidden = true; app.hidden = false; document.body.classList.add('moving');
if (FILM) document.querySelector('[data-to=video]').hidden = false;
new ResizeObserver(fit).observe(map); fit();
STOPS[0].pages[0].forEach(photo);
document.fonts?.ready.then(() => { lengths.clear(); shown = null; dirty = true; });
playing = !still;
requestAnimationFrame((at) => { last = at; frame(at); });
}
