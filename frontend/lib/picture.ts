import { fileUrl, type Item } from "./api";

/** Where to cut a photo that has to fill a space of another shape, so the face or the subject stays in view. */
export const keepInView = ({ face }: Pick<Item, "face">) => (face ? `${Math.round((face[0] + face[2] / 2) * 100)}% ${Math.round((face[1] + face[3] / 2) * 100)}%` : undefined);

/** The longest side of each size the Mac makes. */
const LARGE = 2048;
export const PHONE = 1440;

export type Source = { src: string; srcSet?: string; sizes?: string };

/** The still image that stands for a photo or video. */
export const poster = (item: Item) => fileUrl(item, item.kind === "video" ? "frame2" : "view");

const widthAt = ({ w, h }: Item, longest: number) => Math.round(w * Math.min(1, longest / Math.max(w, h)));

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
