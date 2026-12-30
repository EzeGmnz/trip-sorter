"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useState } from "react";
import type { Item, PickedLook } from "@/lib/api";
import { count } from "@/lib/format";
import { useLoadWhenVisible, useLook, useStore } from "@/lib/hooks";
import { looksStore, whyNot } from "@/lib/looks";
import { useSession } from "./App";
import { Dialog } from "./Dialog";
import { CloseIcon } from "./Icons";
import { LookTry, type Trying } from "./LookTry";
import styles from "./LookPicker.module.css";
import { Empty, ErrorNote, Loading } from "./States";
import { Button, ButtonLink, IconButton } from "./ui";

type Props = { trip: number; items: Item[]; /** What the trip has. */ usual: PickedLook | null; onClose: () => void; onDone?: () => void };

/** Picks a look for some photos, none, or whatever the trip has. */
export function LookPicker({ trip, items, usual, onClose, onDone }: Props) {
  const { notify } = useSession();
  const { choose, busy } = useLook(trip);
  const { data, error } = useStore(looksStore);
  useLoadWhenVisible(looksStore.refresh);
  const first = items[0].look;
  const alike = items.every((m) => m.look?.own === first?.own && (!first?.own || (m.look?.id === first.id && m.look?.strength === first.strength)));
  const [value, setValue] = useState<Trying | undefined>(alike && first ? (first.own ? { id: first.id, strength: first.strength } : { id: null, strength: 100, follow: true }) : undefined);
  const looks = data?.looks ?? [];
  const has = looks.find((l) => l.id === usual?.id);
  const page = `/trips/${trip}/look?from=${usePathname().split("/").at(-1)}`;
  const trying = value ?? { id: null, strength: 100, follow: true };
  const look = trying.follow ? undefined : looks.find((l) => l.id === trying.id);
  const able = look ? items.filter((m) => !whyNot(look, m)).length : items.length;

  async function use() {
    const answer = await choose({ look: trying.follow ? null : trying.id, strength: trying.strength, ids: items.map((m) => m.id), follow: !!trying.follow || (!has && trying.id === null) });
    if (!answer) return;
    if (answer.left) notify(`${look?.name} can't go on ${count(answer.left, "item")}, so ${answer.left === 1 ? "it stays" : "they stay"} as before.`);
    onClose();
    onDone?.();
  }

  return (
    <Dialog title="Choose a look" onClose={onClose} full color={items[0]?.color}>
      <div className={styles.picker}>
        <header>
          <IconButton className="over" onClick={onClose} aria-label="Close without changing" data-autofocus>
            <CloseIcon />
          </IconButton>
          <p>{items.length === 1 ? items[0].file : `For ${count(items.length, "item")}`}</p>
          <Link href={page}>Your looks</Link>
        </header>
        {!data ? (
          error ? <ErrorNote error={error} retry={looksStore.load} /> : <Loading label="Loading looks" />
        ) : !looks.length ? (
          <Empty title="No looks yet">
            <p className="muted">A look gives the copies in Album and Share other colors, from a .cube file or a Lightroom preset.</p>
            <ButtonLink kind="primary" big href={page}>
              Add a look
            </ButtonLink>
          </Empty>
        ) : (
          <LookTry items={items} looks={looks} value={trying} onChange={setValue} trip={has && { look: has, strength: usual!.strength }}>
            {/* Its line is there for all looks if one of them needs it. */}
            {items.length > 1 && looks.some((l) => items.some((m) => whyNot(l, m))) && (
              <p className="small">{look && able < items.length ? `It can go on ${able ? `${able} of these ${items.length}` : "none of these"}.` : "\u00a0"}</p>
            )}
            <Button kind="primary" big disabled={busy || !able} onClick={() => void use()}>
              {trying.follow && has ? "Use what the trip has" : look ? "Use this look" : "Use no look"}
            </Button>
          </LookTry>
        )}
      </div>
    </Dialog>
  );
}
