"use client";

import { useSearchParams } from "next/navigation";
import { useMemo, useState } from "react";
import { useSession } from "@/components/App";
import { LookList } from "@/components/LookList";
import { LookTry, type Trying } from "@/components/LookTry";
import { Page } from "@/components/Page";
import { ErrorNote, Loading } from "@/components/States";
import { Button } from "@/components/ui";
import { count } from "@/lib/format";
import { useLoadWhenVisible, useLook, useMedia, useStore, useTrip, useTripId } from "@/lib/hooks";
import { looksStore, lookInWords, whyNot } from "@/lib/looks";
import { highlights } from "@/lib/media";
import styles from "./look.module.css";

/** How many photos to try a look on. */
const SOME = 12;

export default function LookPage() {
  const id = useTripId();
  const { me, owner } = useSession();
  const { trip, error, reload } = useTrip(id);
  const { items, error: mediaError, reload: reloadMedia } = useMedia(id);
  const { data, error: looksError } = useStore(looksStore);
  const { choose, busy } = useLook(id);
  const [picked, setPicked] = useState<Trying>();
  useLoadWhenVisible(looksStore.refresh);
  const readable = useMemo(() => (items ?? []).filter((m) => !m.error), [items]);
  // Photos that stand for the trip and a few videos, because a look can be for one kind only.
  const samples = useMemo(() => {
    const videos = readable.filter((m) => m.kind === "video");
    return [...highlights(readable, me.id, SOME), ...videos.filter((m) => m.log).slice(0, 2), ...videos.filter((m) => !m.log).slice(0, 2)];
  }, [readable, me.id]);
  // Someone who came from a photo goes back to where it is.
  const from = useSearchParams().get("from");
  const back = from === "share" ? { href: `/trips/${id}/share`, label: "stories and feed" } : from === "grid" ? { href: `/trips/${id}/grid`, label: "grid" } : { href: `/trips/${id}`, label: "trip" };

  if (!owner)
    return (
      <Page title="Look" back={back}>
        <p>Only the trip owner chooses looks.</p>
      </Page>
    );
  const failed = (!trip && error) || (!items && mediaError) || (!data && looksError);
  if (failed || !trip || !items || !data)
    return (
      <Page title="Look" back={back}>
        {failed ? <ErrorNote error={failed} retry={() => void Promise.all([reload(), reloadMedia(), looksStore.load()])} /> : <Loading label="Loading looks" />}
      </Page>
    );

  const now = trip.look ?? { id: null, strength: 100 };
  const value = picked && (picked.id === null || data.looks.some((l) => l.id === picked.id)) ? picked : now;
  const look = data.looks.find((l) => l.id === value.id);
  const same = value.id === now.id && (value.id === null || value.strength === now.strength);
  const follow = items.filter((m) => !m.error && !m.look?.own);
  const able = look ? follow.filter((m) => !whyNot(look, m)).length : 0;
  const own = items.filter((m) => m.look?.own).length;

  async function use() {
    if (await choose({ look: value.id, strength: value.strength })) setPicked(undefined);
  }

  return (
    <Page title="Look" back={back} wide="medium" color={trip.color}>
      <div className={styles.page}>
        {data.looks.length > 0 && samples.length > 0 && (
          <section className={styles.trip} aria-label="The trip's look">
            <LookTry items={samples} looks={data.looks} value={value} onChange={setPicked}>
              {look && (
                <p className="small">
                  {able ? `It goes on ${count(able, "item")} of the trip.` : "It can't go on anything in the trip."}
                  {able > 0 && able < follow.length && ` The other ${follow.length - able} can't take it and stay as they are.`}
                </p>
              )}
              {own > 0 && <p className="muted small">{count(own, "item has", "items have")} a look of their own, or none, and won&apos;t change.</p>}
              <Button kind="primary" big disabled={busy || same || (!!look && !able)} onClick={() => void use()}>
                {same ? (now.id ? `The trip has ${lookInWords(data.looks, now) || "no look"}` : "The trip has no look") : look ? "Use it for the trip" : "Use no look for the trip"}
              </Button>
              {trip.finished && <p className="muted small">After changing a look, finish again to update the folders.</p>}
            </LookTry>
          </section>
        )}
        {!data.looks.length && <p>A look gives the copies in Album and Share other colors, from a .cube file or a Lightroom preset. Add one to try it on your photos.</p>}
        <LookList data={data} onAdded={(added) => setPicked({ id: added, strength: 100 })} onChanged={() => void Promise.all([reload(), reloadMedia()])} />
      </div>
    </Page>
  );
}
