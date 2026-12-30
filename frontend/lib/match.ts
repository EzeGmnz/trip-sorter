import { api, ApiError, messageOf, UNREACHABLE, type Item } from "./api";
import { LARGE, MID, PHONE, sizesAt, SMALL, widthAt, type Source } from "./picture";
import type { Share, Where } from "./share";
import { Store } from "./store";

/** How much of a picture's light and color, glow and grain a place gets, from 0 to 100. */
export type Amounts = { strength: number; glow: number; grain: number };
/** A picture to match, with the glow and grain it has itself. `made` goes up when the Mac works it out differently. */
export type Reference = { ref: string; glow: number; grain: number; gone: boolean; made: number };
/** What the feed or the stories are matched to. `out` are the photos that stay as they are. */
export type Match = Reference & Amounts & { out: number[] };

export const referencesStore = new Store(() => api<{ references: Reference[] }>("references"));
export const referenceUrl = ({ ref }: Pick<Reference, "ref">) => `/api/references/${ref}`;

/** What this photo or video gets there, or nothing when it stays as it is. A video has no glow or grain. */
export function matchOf(share: Share, item: Item, where: Where): Match | undefined {
  const match = share.match[where];
  if (!match || match.gone || match.out.includes(item.id)) return undefined;
  const gets = item.kind === "video" ? { ...match, glow: 0, grain: 0 } : match;
  return gets.strength || gets.glow || gets.grain ? gets : undefined;
}

/**
 * A photo the way its copy will look there. The Mac makes the whole picture, also the glow and the grain: mixed in the browser they'd come out a little different.
 * All that it's made from is in the address, because browsers keep pictures forever. `again` is for one that wasn't there the first time.
 */
export function matchedAt(item: Item, match: Match, width: string, again?: boolean): Source {
  const src = addressOf(item, match, again);
  return { src, srcSet: `${src}&small=1 ${widthAt(item, SMALL)}w, ${src}&mid=1 ${widthAt(item, MID)}w, ${src} ${widthAt(item, PHONE)}w, ${src}&large=1 ${widthAt(item, LARGE)}w`, sizes: sizesAt(width) };
}

/** A small copy of a video that's made like the ones in Share, to play. The Mac takes a while to make it the first time. */
export const playAt = (item: Item, match: Match) => `${addressOf(item, match)}&play=1`;

function addressOf(item: Item, { ref, strength, glow, grain, made }: Match, again?: boolean) {
  const query = new URLSearchParams({ v: `${item.v}`, of: item.look?.key ?? "", strength: `${strength}`, glow: `${glow}`, grain: `${grain}`, made: `${made}`, ...(again && { again: "1" }) });
  return `/files/${item.id}/match-${ref}?${query}`;
}

/** What the Mac takes at once, with some room, and how large a picture has to be to go by. */
const MOST = 4_500_000;
const ENOUGH = 2048;

/** Gives the Mac a picture from this phone or computer. One that's too large is made smaller first. */
export async function sendPicture(file: Blob): Promise<Reference> {
  const body = file.size > MOST ? await smaller(file) : file;
  let response: Response;
  try {
    response = await fetch("/api/references/new", { method: "PUT", headers: { "Content-Type": "application/octet-stream" }, body, signal: AbortSignal.timeout(60_000) });
  } catch {
    throw new ApiError(0, UNREACHABLE);
  }
  const answer = await response.json().catch(() => null);
  if (response.ok && answer) return answer as Reference;
  throw new ApiError(response.status, answer?.error ?? messageOf(undefined));
}

async function smaller(file: Blob): Promise<Blob> {
  try {
    // Not an image element: the page may only show pictures that come from the Mac.
    const image = await createImageBitmap(file, { imageOrientation: "from-image" });
    const scale = Math.min(1, ENOUGH / Math.max(image.width, image.height));
    const canvas = document.createElement("canvas");
    [canvas.width, canvas.height] = [Math.round(image.width * scale), Math.round(image.height * scale)];
    const context = canvas.getContext("2d")!;
    context.imageSmoothingQuality = "high";
    context.drawImage(image, 0, 0, canvas.width, canvas.height);
    image.close();
    const made = await new Promise<Blob | null>((done) => canvas.toBlob(done, "image/jpeg", 0.95));
    if (made) return made;
  } catch {
    // Said below.
  }
  throw new ApiError(0, "This picture is too large, and it can't be made smaller here. Try a JPEG, or a screenshot of it.");
}
