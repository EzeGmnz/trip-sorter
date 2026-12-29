"use client";

import type { Item, MapAnswer } from "@/lib/api";
import { count } from "@/lib/format";
import { Dialog } from "./Dialog";
import { Dot, TripMap } from "./TripMap";
import { Button, ButtonLink } from "./ui";

/** How sure the place is: the photo's own, borrowed, or none. */
function said(item: Item, { map, minutes }: MapAnswer) {
  const it = item.kind === "video" ? "video" : "photo";
  if (!map) return `This ${it} doesn't say where it was taken, and nothing else from around then does either.`;
  if (minutes == null) return `Where this ${it} was taken.`;
  return `This ${it} doesn't say where it was taken. The ring is where something else was taken ${minutes ? `${count(minutes, "minute")} apart from it` : "within the same minute"}, so this one was probably close.`;
}

/** Where one photo was. */
export function PhotoMap({ trip, item, onClose }: { trip: number; item: Item; onClose: () => void }) {
  return (
    <Dialog title="Where it was" onClose={onClose}>
      <TripMap trip={trip} ask={`photo=${item.id}`} label={`Map of where ${item.file} was taken`} pin={(p) => <Dot pin={p} />}>
        {(answer) =>
          answer.off ? (
            <div className="stack">
              <p>To see photos on a map, find the parts of the trip first. From then on Apple is asked for maps and the names of places. It gets no photos.</p>
              <ButtonLink href={`/trips/${trip}/parts`}>Go to parts</ButtonLink>
            </div>
          ) : (
            <p>{said(item, answer)}</p>
          )
        }
      </TripMap>
      <div className="dialog-actions">
        <Button data-autofocus onClick={onClose}>
          Done
        </Button>
      </div>
    </Dialog>
  );
}
