"use client";

import { useState } from "react";
import type { Item } from "@/lib/api";
import { count } from "@/lib/format";
import { holds, type Where } from "@/lib/share";
import { Dialog } from "../Dialog";
import { Picture } from "../Photo";
import { Button } from "../ui";
import { fileUrl } from "@/lib/api";
import { useShown } from "./Frame";
import styles from "./share.module.css";

type Props = { where: Where; /** Already picked, when one gets more. */ now?: number[]; onPick: (ids: number[]) => void; onClose: () => void };

const orOf = (n: number[]) => `${n.slice(0, -1).join(", ")} or ${n.at(-1)}`;

/** Picks what goes together. The order they're pressed in is the order they'll have. */
export function PickPhotos({ where, now = [], onPick, onClose }: Props) {
  const { share, itemOf, nameOf } = useShown();
  const [picked, setPicked] = useState(now);
  const story = where === "story";
  const all = (story ? share.stories.flatMap((s) => s.photos) : share.posts.flat()).flatMap((id) => itemOf(id) ?? []).filter((m) => m.kind === "photo");
  const fits = story ? [...new Set(share.layouts.map((l) => holds(l.key)))].sort((a, b) => a - b) : [];
  const most = story ? fits.at(-1)! : share.sizes.most;
  const works = picked.length > 1 && (!story || fits.includes(picked.length));
  const toggle = ({ id }: Item) => setPicked(picked.includes(id) ? picked.filter((i) => i !== id) : [...picked, id]);
  return (
    <Dialog title={story ? "Photos for one story" : "Photos for one post"} onClose={onClose}>
      <p className="muted small">{story ? `Pick ${orOf(fits)}, in the order you want them.` : `Pick up to ${most}, in the order to swipe through them.`}</p>
      <ul className={styles.pick}>
        {all.map((m) => {
          const at = picked.indexOf(m.id);
          return (
            <li key={m.id}>
              <button aria-pressed={at >= 0} aria-label={at < 0 ? nameOf(m.id) : `${nameOf(m.id)}, number ${at + 1}`} disabled={at < 0 && picked.length >= most} onClick={() => toggle(m)}>
                <Picture src={fileUrl(m, "thumb")} alt="" lazy />
                {at >= 0 && <span className={styles.number}>{at + 1}</span>}
              </button>
            </li>
          );
        })}
      </ul>
      <div className="dialog-actions">
        <Button onClick={onClose} data-autofocus>
          Cancel
        </Button>
        <Button kind="primary" disabled={!works} onClick={() => onPick(picked)}>
          {picked.length > 1 && !works ? `${picked.length} don't fit in one story` : picked.length > 1 ? `Put ${picked.length} in one ${story ? "story" : "post"}` : "Put together"}
        </Button>
      </div>
      <p className="visually-hidden" role="status">
        {count(picked.length, "photo")} picked
      </p>
    </Dialog>
  );
}
