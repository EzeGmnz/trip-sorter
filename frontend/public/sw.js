/**
 * Shows the app and the trips that were taken along when the Mac can't be reached. `lib/take.ts` registers it with the first of them and fills the caches,
 * and `lib/taken.ts` takes it away with the last. It never stores anything itself, and never touches a request that changes something.
 */
const APP = "trip-sorter:app";
/** As long as `PATIENCE` in `lib/taken.ts`. */
const WAIT = 3000;
/** After the Mac didn't answer, this long nothing waits for it that's here as well. */
let gone = 0;

self.addEventListener("install", () => self.skipWaiting());
self.addEventListener("activate", (e) => e.waitUntil(self.clients.claim()));

async function ask(request) {
  if (!navigator.onLine || Date.now() < gone) throw new Error("No Mac");
  try {
    return await Promise.race([fetch(request), new Promise((_, late) => setTimeout(late, WAIT, new Error("No answer")))]);
  } catch (e) {
    gone = Date.now() + 5000;
    throw e;
  }
}

async function page(request) {
  try {
    return await ask(request);
  } catch {
    const app = await caches.open(APP);
    return (await app.match(new URL(request.url).pathname)) ?? (await app.match("/offline")) ?? Response.error();
  }
}

/** One size of each photo is here, so it stands in for the others. */
async function picture(request) {
  const url = new URL(request.url);
  const here = await caches.match(url.pathname + url.search);
  if (here) return part(here, request.headers.get("Range"));
  const [, , id, name] = url.pathname.split("/");
  const other = async () => (["thumb", "view", "phone"].includes(name) ? ((await caches.match(`/files/${id}/phone${url.search}`)) ?? (await caches.match(`/files/${id}/frame2${url.search}`))) : undefined);
  if (!navigator.onLine || Date.now() < gone) return (await other()) ?? Response.error();
  try {
    return await fetch(request);
  } catch {
    gone = Date.now() + 5000;
    return (await other()) ?? Response.error();
  }
}

/** Safari asks for videos in pieces and doesn't play one that comes whole. */
async function part(response, range) {
  const wanted = /^bytes=(\d+)-(\d*)$/.exec(range ?? "");
  if (!wanted) return response;
  const file = await response.blob();
  const start = Number(wanted[1]);
  const end = Math.min(wanted[2] ? Number(wanted[2]) : Infinity, file.size - 1);
  if (start > end) return new Response(null, { status: 416, headers: { "Content-Range": `bytes */${file.size}` } });
  return new Response(file.slice(start, end + 1), { status: 206, headers: { "Content-Type": response.headers.get("Content-Type"), "Content-Range": `bytes ${start}-${end}/${file.size}`, "Accept-Ranges": "bytes" } });
}

self.addEventListener("fetch", (e) => {
  const { request } = e;
  const url = new URL(request.url);
  if (request.method !== "GET" || url.origin !== self.location.origin) return;
  if (url.pathname.startsWith("/files/")) e.respondWith(picture(request));
  else if (url.pathname.startsWith("/api/")) return;
  else if (request.mode === "navigate") e.respondWith(page(request));
  else if (url.pathname.startsWith("/_next/static/")) e.respondWith(caches.match(url.pathname).then((here) => here ?? fetch(request)));
  // The other part of a page that's here, or what a link asks for. When a link gets nothing, Next loads the whole page instead.
  else if (request.headers.has("RSC")) e.respondWith(ask(request).catch(async () => (await caches.match(url.pathname + url.search)) ?? Response.error()));
});
