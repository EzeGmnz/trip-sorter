// Brings the review page to life: the mockups start when they come near, and open at full size.
import { A } from "./a";
import { B } from "./b";
import { Mock, setData, type Data, type Device, type Screen } from "./kit";

const SIZE = { phone: [390, 844], mac: [1440, 900] } as const;
const data = JSON.parse(document.querySelector("#data")!.textContent!) as Data;
// Blobs instead of long addresses, which would be copied into every picture on the page.
const blob = (url: string) => {
  const bytes = Uint8Array.from(atob(url.split(",")[1]), (c) => c.charCodeAt(0));
  return URL.createObjectURL(new Blob([bytes], { type: "image/webp" }));
};
for (const p of data.photos) [p.full, p.thumb] = [blob(p.full), blob(p.thumb)];
setData(data);

function fill(frame: HTMLElement) {
  if (frame.firstElementChild) return;
  const { dir, screen, device } = frame.dataset as { dir: string; screen: Screen; device: Device };
  const [w, h] = SIZE[device];
  const host = document.createElement("div");
  host.style.cssText = `width:${w}px;height:${h}px`;
  frame.append(host);
  const fit = () => (host.style.transform = `scale(${frame.clientWidth / w})`);
  fit();
  new ResizeObserver(fit).observe(frame);
  new Mock(host, dir === "A" ? A : B, device, screen, screen === "finish");
}
const near = new IntersectionObserver((all) => all.forEach((e) => e.isIntersecting && (near.unobserve(e.target), fill(e.target as HTMLElement))), { rootMargin: "500px" });
document.querySelectorAll<HTMLElement>(".frame[data-dir]").forEach((f) => near.observe(f));

document.querySelectorAll<HTMLButtonElement>("[data-switch]").forEach((b) =>
  b.addEventListener("click", () => {
    // Stays at the same screen, although everything above it changes height.
    const now = [...document.querySelectorAll<HTMLElement>(".screen")].findLast((s) => s.getBoundingClientRect().top < innerHeight * 0.5);
    const before = now?.getBoundingClientRect().top ?? 0;
    document.body.dataset.device = b.dataset.switch;
    document.querySelectorAll("[data-switch]").forEach((x) => x.setAttribute("aria-pressed", String(x === b)));
    if (now) scrollBy({ top: now.getBoundingClientRect().top - before, behavior: "instant" });
  }),
);

const dialog = document.querySelector("dialog")!;
const room = dialog.querySelector<HTMLElement>(".room")!;
document.querySelectorAll<HTMLButtonElement>("[data-open]").forEach((b) =>
  b.addEventListener("click", () => {
    const [dir, screen, device] = b.dataset.open!.split(" ") as [string, Screen, Device];
    dialog.querySelector("h2")!.textContent = `${dir}: ${b.dataset.name}`;
    dialog.showModal();
    const [w, h] = SIZE[device];
    const host = document.createElement("div");
    // On a phone it takes the whole screen, as it would in the app.
    const own = device === "phone" && innerWidth < 600;
    const [fw, fh] = own ? [room.clientWidth, room.clientHeight] : [w, h];
    const k = own ? 1 : Math.min(room.clientWidth / w, (room.clientHeight - 8) / h, device === "mac" ? 1.4 : 1);
    host.style.cssText = `position:absolute;top:50%;left:50%;width:${fw}px;height:${fh}px;transform:translate(-50%, -50%) scale(${k});border-radius:${device === "phone" && !own ? 40 : 0}px;overflow:hidden`;
    room.replaceChildren(host);
    const mock = new Mock(host, dir === "A" ? A : B, device, screen, screen === "finish");
    setTimeout(() => mock.app.focus({ preventScroll: true }), 60);
  }),
);
dialog.querySelector("button")!.addEventListener("click", () => dialog.close());
dialog.addEventListener("close", () => room.replaceChildren());
