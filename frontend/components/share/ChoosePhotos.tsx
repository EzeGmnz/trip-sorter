"use client";

import { useState } from "react";
import { count, duration, number } from "@/lib/format";
import type { Where } from "@/lib/share";
import { Dialog } from "../Dialog";
import { CheckIcon, CloseIcon } from "../Icons";
import { Button, IconButton } from "../ui";
import { cutsFace, Frame, postSize, useShown } from "./Frame";
import { Editing } from "./Editing";
import styles from "./share.module.css";

type Props = { where: Where; /** Nothing means everything, also what's marked Share later. */ onPick: (ids: number[] | null) => void; onClose: () => void };

/** Everything that's Share, the way it would be posted, to choose which of it goes in the feed or the stories. */
export function ChoosePhotos({ where, onPick, onClose }: Props) {
  const shown = useShown();
  const { share, itemOf, nameOf } = shown;
  const story = where === "story";
  const place = story ? "stories" : "feed";
  const all = share.shared.flatMap((id) => itemOf(id) ?? []);
  // Picking a few out of many is less work than taking the rest out.
  const [picked, setPicked] = useState<ReadonlySet<number>>(() => new Set(share.chosen[where] ? (story ? share.stories.flatMap((s) => s.photos) : share.posts.flat()) : []));
  const toggle = (id: number) => {
    const next = new Set(picked);
    if (!next.delete(id)) next.add(id);
    setPicked(next);
  };
  const some = all.filter((m) => picked.has(m.id)).map((m) => m.id);
  const every = some.length === all.length;
  return (
    <Dialog title={story ? "Choose the stories" : "Choose the feed"} onClose={onClose} full color={all[0]?.color}>
      <div className={styles.browse}>
        <div className={styles.browseTop}>
          <p className={`display ${styles.choosing}`}>{story ? "Choose the stories" : "Choose the feed"}</p>
          <IconButton className="over" aria-label="Close" onClick={onClose}>
            <CloseIcon />
          </IconButton>
        </div>
        <div className={styles.choose}>
          <p className="muted small">
            {share.chosen[where] ? `Press the ones you want in the ${place}.` : `Everything you marked Share is in the ${place} now. Press the ones you want, and only those stay.`} The others stay marked Share.
          </p>
          <Editing />
          <ul style={{ "--shape": (story ? share.sizes.story : share.sizes.feed).join(" / ") } as React.CSSProperties}>
            {all.map((m) => {
              const target = story ? share.sizes.story : postSize([m.id], shown);
              const about = [m.kind === "video" && duration(m.seconds ?? 0), cutsFace(shown, m.id, target, where) && "Check crop"].filter(Boolean).join(", ");
              return (
                <li key={m.id}>
                  <button aria-pressed={picked.has(m.id)} aria-label={[nameOf(m.id), m.kind === "video" && "video", about].filter(Boolean).join(", ")} onClick={() => toggle(m.id)}>
                    <Frame item={m} where={where} target={story ? share.sizes.story : share.sizes.feed} crop={share.crops[where][m.id]} width="min(33vw, 220px)" lazy />
                    {about && <span className={styles.note}>{about}</span>}
                    {picked.has(m.id) && (
                      <span className={styles.tick}>
                        <CheckIcon />
                      </span>
                    )}
                  </button>
                </li>
              );
            })}
          </ul>
        </div>
        <div className={styles.use}>
          <p role="status">
            {number(some.length)} of {number(all.length)}
          </p>
          <Button onClick={() => setPicked(new Set(every ? [] : all.map((m) => m.id)))}>{every ? "Pick none" : "Pick all"}</Button>
          <Button kind="primary" disabled={!some.length} onClick={() => onPick(every ? null : some)}>
            {some.length ? `Use ${count(some.length, "item")}` : "Use these"}
          </Button>
        </div>
      </div>
    </Dialog>
  );
}
