import { fileUrl, type Item, type Look } from "./api";
import { tryUrl } from "./looks";

/**
 * Where to cut a photo that has to fill a space of another shape, so the face stays in view. The middle of the face alone isn't enough:
 * one near an edge would stay as near to it, and lose its other half. This puts it in the middle when a third of the photo shows.
 */
export function keepInView({ face }: Pick<Item, "face">) {
  if (!face) return undefined;
  const at = (middle: number) => `${Math.round(100 * Math.min(1, Math.max(0, 1.5 * middle - 0.25)))}%`;
  return `${at(face[0] + face[2] / 2)} ${at(face[1] + face[3] / 2)}`;
}

/** The longest side of each size the Mac makes. */
export const LARGE = 2048;
export const PHONE = 1440;
/** Only for pictures that are matched, because each is made when it's asked for. */
export const MID = 960;

export type Source = { src: string; srcSet?: string; sizes?: string };

/** The still image that stands for a photo or video. */
export const poster = (item: Item) => fileUrl(item, item.kind === "video" ? "frame2" : "view");

export const widthAt = ({ w, h }: Item, longest: number) => Math.round(w * Math.min(1, longest / Math.max(w, h)));

/**
 * What to load for a photo that fills the screen. A phone takes the smaller one, which is a third of the bytes,
 * and a larger screen the large one. Phones claim 0.7 of the room, because a third pixel for each point can't be seen.
 * Preloading has to ask the same way, or it would fetch the other one.
 */
export function pictureOf(item: Item): Source {
  const src = poster(item);
  if (item.kind === "video" || !item.w || !item.h || Math.max(item.w, item.h) <= PHONE) return { src };
  const shape = item.w / item.h;
  const room = (share: number) => `min(${100 * share}vw, ${Math.round(shape * 70 * share)}vh)`;
  return {
    src,
    srcSet: `${fileUrl(item, "phone")} ${widthAt(item, PHONE)}w, ${src} ${widthAt(item, LARGE)}w`,
    sizes: `((max-width: 760px) or (max-height: 500px)) ${room(0.7)}, ${room(1)}`,
  };
}

/** The longest side of a thumbnail. */
export const SMALL = 520;

/** A phone claims less room, like in `pictureOf`. */
export const sizesAt = (width: string) => `((max-width: 760px) or (max-height: 500px)) calc(0.7 * ${width}), ${width}`;

/** The longest side of a small picture with a look. */
const TINY = 360;

/** The same with its look. `more` goes on each address. */
export function lookAt(item: Item, look: Look, width: string, more = ""): Source {
  const at = (size?: "small" | "large") => tryUrl(item, look, size) + more;
  if (!item.w || !item.h) return { src: at() };
  return { src: at(), srcSet: `${at("small")} ${widthAt(item, TINY)}w, ${at()} ${widthAt(item, PHONE)}w, ${at("large")} ${widthAt(item, LARGE)}w`, sizes: sizesAt(width) };
}

/** What to load for a photo or video that's drawn this wide, as a length in CSS. */
export function sourceAt(item: Item, width: string): Source {
  const src = poster(item);
  const small = fileUrl(item, "thumb");
  if (!item.w || !item.h) return { src };
  const sizes = sizesAt(width);
  if (item.kind === "video") return { src, srcSet: `${small} ${widthAt(item, SMALL)}w, ${src} ${widthAt(item, LARGE)}w`, sizes };
  return { src, srcSet: `${small} ${widthAt(item, SMALL)}w, ${fileUrl(item, "phone")} ${widthAt(item, PHONE)}w, ${src} ${widthAt(item, LARGE)}w`, sizes };
}
