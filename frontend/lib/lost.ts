import type { Lost } from "./api";
import { count } from "./format";

/** What a phone left out, in words. */
export function lostLines({ format = 0, clip = 0, place = 0 }: Lost): string[] {
  return [
    clip > 0 && `${count(clip, "Live Photo")} arrived without ${clip === 1 ? "its" : "their"} video.`,
    place > 0 && `${count(place, "photo")} ${place === 1 ? "doesn't" : "don't"} say where ${place === 1 ? "it was" : "they were"} taken.`,
    format > 0 && `${count(format, "photo")} arrived as JPEG. If the iPhone takes HEIC, ${format === 1 ? "that's a converted copy" : "those are converted copies"}.`,
  ].filter((line) => line !== false);
}

export const FULLER = "To keep everything from an iPhone, use AirDrop with All Photos Data turned on, or a cable. Sending those again that way adds them as new photos.";
