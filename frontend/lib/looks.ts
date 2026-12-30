import { api, type Item, type Look, type Looks, type Takes } from "./api";
import { Store } from "./store";

export const looksStore = new Store(() => api<Looks>("looks"));

export const TAKES: Record<Exclude<Takes, "" | "adobe" | "adobelens">, { label: string; about: string }> = {
  rec709: { label: "Rec.709, gamma 2.4", about: "Takes normal video and gives the same back. Most looks for DaVinci Resolve do." },
  srgb: { label: "sRGB", about: "Takes a normal photo and gives the same back. Looks from photo apps often do." },
  applelog: { label: "Apple Log", about: "Takes Apple Log video and gives Rec.709, gamma 2.4. It can't go on photos or other videos." },
  other: { label: "Something else", about: "Like another camera's log. The app can't use it." },
};

/** Lightroom presets. Photoshop on the Mac has to put them on, which takes a few seconds for each photo. */
export const byAdobe = (look: Pick<Look, "takes">) => look.takes === "adobe" || look.takes === "adobelens";

/** Whether it's all or nothing: one that corrects the lens moves the edges, so mixing it with the photo would show them twice. */
export const isWhole = (look: Pick<Look, "takes">) => look.takes === "adobelens";

/** How long Photoshop needs for this many photos, in words. */
export const developing = (n: number) => (n < 20 ? "about a minute" : `about ${Math.ceil((n * 4) / 60)} minutes`);

/** Why a look can't go on this one, or nothing when it can. The Mac follows the same rules. */
export function whyNot(look: Look, item: Item): string {
  if (!look.takes) return "Say what this look is made for first.";
  if (look.takes === "other") return "This look is made for a kind of picture the app can't give it.";
  if (byAdobe(look)) return item.kind !== "photo" ? "Lightroom presets only work on photos, and this is a video." : /\.(nef|nrw)$/i.test(item.file) ? "" : "Lightroom presets only work on RAW photos from a Nikon for now.";
  if (look.takes !== "applelog") return "";
  if (item.kind === "photo") return "This look only works on Apple Log video, and this is a photo.";
  if (item.log === "apple2") return "This look only works on Apple Log video. This one is Apple Log 2, which has other colors.";
  return item.log === "apple" ? "" : "This look only works on Apple Log video, and this one isn't.";
}

/** A photo, or a frame of a video, with a look at full strength. Without one it's the same picture as it is, so both line up. */
export const tryUrl = (item: Item, look: Look | null, small = false) => `/files/${item.id}/look-${look?.id ?? 0}${small ? "-small" : ""}?v=${item.v}${look ? `&of=${look.key}-${look.takes}` : ""}`;

/** What copies with a look don't have, for the kinds of photos and videos these are. */
export function whatsLost(items: Item[]): string {
  const photos = items.some((m) => m.kind === "photo");
  const videos = items.some((m) => m.kind === "video");
  return [photos && "Photos with a look are JPEGs, without HDR, motion or a Live Photo's video.", videos && "Videos with a look are encoded again in normal colors, without HDR."].filter(Boolean).join(" ");
}

/** "High Meadow, 70%", or nothing without a look. */
export const lookInWords = (looks: Look[] | undefined, picked: { id: number | null; strength: number } | null | undefined) => {
  const look = looks?.find((l) => l.id === picked?.id);
  return look && picked?.strength ? `${look.name}, ${picked.strength}%` : "";
};
