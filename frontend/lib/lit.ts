import { useLayoutEffect, type CSSProperties } from "react";
import { changes, levels, toneId, type Tone } from "./tone";

const SVG = "http://www.w3.org/2000/svg";
const used = new Map<string, { filter: Element; by: number }>();
let home: Element | undefined;

/** One filter for each tone that's on the page, however many photos have it. They live outside of React, because an open dialog and the grid behind it share them. */
function hold(id: string, tone: Tone) {
  const found = used.get(id);
  if (found) {
    found.by += 1;
    return;
  }
  if (!home?.isConnected) {
    home = document.createElementNS(SVG, "svg");
    home.setAttribute("aria-hidden", "true");
    // Not `display: none`, which would turn the filters off in Safari.
    home.setAttribute("style", "position:absolute;width:0;height:0;overflow:hidden");
    document.body.append(home);
  }
  const table = levels(tone)
    .map((v) => v.toFixed(4))
    .join(" ");
  const filter = document.createElementNS(SVG, "filter");
  // Browsers would mix in linear light otherwise, and copies are made without that.
  for (const [k, v] of Object.entries({ id, x: "0", y: "0", width: "100%", height: "100%", "color-interpolation-filters": "sRGB" })) filter.setAttribute(k, v);
  const all = filter.appendChild(document.createElementNS(SVG, "feComponentTransfer"));
  for (const c of ["R", "G", "B"]) {
    const f = all.appendChild(document.createElementNS(SVG, `feFunc${c}`));
    f.setAttribute("type", "table");
    f.setAttribute("tableValues", table);
  }
  home.append(filter);
  used.set(id, { filter, by: 1 });
}

function release(id: string) {
  const found = used.get(id);
  if (!found || (found.by -= 1)) return;
  found.filter.remove();
  used.delete(id);
}

/** The style that shows a picture as bright as its copies will be. Nothing for one without adjustments. */
export function useLit(tone: Tone | null | undefined): CSSProperties | undefined {
  const [brightness, contrast, curve] = changes(tone) ? [tone.brightness, tone.contrast, tone.curve] : [0, 0, "" as const];
  const id = brightness || contrast || curve ? toneId({ brightness, contrast, curve }) : "";
  useLayoutEffect(() => {
    if (!id) return;
    hold(id, { brightness, contrast, curve });
    return () => release(id);
  }, [id, brightness, contrast, curve]);
  return id ? { filter: `url(#${id})` } : undefined;
}
