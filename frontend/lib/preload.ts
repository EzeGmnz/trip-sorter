import type { Source } from "./picture";

export type Want = { source: Source; /** Larger ones load one after another, so the next photo is never held up by those after it. */ large?: boolean };

const AT_ONCE = 3;

type Entry = { image: HTMLImageElement; large: boolean; state: "loading" | "done" };

/** Gets pictures ready in the order they're needed, and drops the ones that aren't any more. */
export class Preloader {
  private entries = new Map<string, Entry>();
  private wanted: Want[] = [];

  constructor(private create: () => HTMLImageElement = () => new Image()) {}

  /** `keep` stay loaded, in case someone goes back, but aren't fetched for that. */
  want(wanted: Want[], keep: string[] = []) {
    this.wanted = wanted;
    const stay = new Set([...wanted.map((w) => w.source.src), ...keep]);
    for (const [src, { image, state }] of this.entries) {
      if (stay.has(src)) continue;
      if (state === "loading") {
        image.onload = image.onerror = null;
        // This is what stops a download that's on its way.
        image.removeAttribute("srcset");
        image.src = "";
      }
      this.entries.delete(src);
    }
    this.next();
  }

  private next() {
    const loading = () => [...this.entries.values()].filter((e) => e.state === "loading");
    let waiting = false;
    for (const { source, large = false } of this.wanted) {
      const known = this.entries.get(source.src);
      if (large && known?.state !== "done") {
        if (waiting) continue;
        waiting = true;
      }
      if (known || loading().length >= AT_ONCE) continue;
      this.load(source, large);
    }
  }

  private load({ src, srcSet, sizes }: Source, large: boolean) {
    const image = this.create();
    const entry: Entry = { image, large, state: "loading" };
    this.entries.set(src, entry);
    image.onload = () => {
      entry.state = "done";
      // Ready to paint before it's on top.
      image.decode().catch(() => {});
      this.next();
    };
    image.onerror = () => {
      // Its own card tries again. Here it only makes room.
      entry.state = "done";
      this.next();
    };
    if (srcSet) {
      image.sizes = sizes!;
      image.srcset = srcSet;
    }
    image.src = src;
  }
}
