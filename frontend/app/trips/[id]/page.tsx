"use client";

import Link from "next/link";
import { useMemo } from "react";
import { useSession } from "@/components/App";
import { ContactStrip } from "@/components/ContactStrip";
import { ChoiceIcon } from "@/components/Icons";
import { JobProgress } from "@/components/JobProgress";
import { Page } from "@/components/Page";
import { PhotoSheet } from "@/components/PhotoSheet";
import { Empty, ErrorNote, Loading } from "@/components/States";
import type { Item } from "@/lib/api";
import { count, number, shortDay } from "@/lib/format";
import { useMedia, useReloadAfterJobs, useTrip, useTripId } from "@/lib/hooks";
import { byDay, changedSince, CHOICES, countChoices, disagree, groupsOf, highlights, swipesSaved } from "@/lib/media";
import styles from "./home.module.css";

const SHOWN = ["share", "album", "maybe", "reject"] as const;
const NOTHING: Item[] = [];
const back = { href: "/", label: "trips" };

export default function TripPage() {
  const id = useTripId();
  const { me, owner } = useSession();
  const { trip, error, busy, reload } = useTrip(id);
  const { items, groups, error: mediaError, reload: reloadMedia } = useMedia(id);
  useReloadAfterJobs(trip, reloadMedia);

  const readable = useMemo(() => (items ?? NOTHING).filter((m) => !m.error), [items]);
  const days = useMemo(() => byDay(readable), [readable]);
  const photos = useMemo(() => highlights(readable, me.id, 6), [readable, me.id]);

  const failed = (!trip && error) || (!items && mediaError);
  if (failed)
    return (
      <Page title="Trip" back={back}>
        <ErrorNote error={failed} retry={() => void Promise.all([reload(), reloadMedia()])} />
      </Page>
    );
  if (!trip || !items || !groups)
    return (
      <Page title={trip?.name ?? ""} back={back}>
        <Loading label="Loading trip" />
      </Page>
    );

  const counts = countChoices(items, me.id);
  const sets = groupsOf(items, groups, me.id, owner);
  const open = sets.filter((g) => !g.resolved).length;
  const saved = swipesSaved(sets, me.id);
  const base = `/trips/${id}`;
  const guesses = readable.filter((m) => m.unsure).length;
  const apart = owner ? readable.filter((m) => disagree(m, me.id)).length : 0;
  const changed = owner ? changedSince(readable, trip.sources, me.id).length : 0;
  const longest = Math.max(...days.map((d) => d.items.length), 1);

  if (!counts.total)
    return (
      <Page title={trip.name} back={back}>
        <JobProgress jobs={trip.jobs} />
        <Empty title={busy ? "Getting your photos ready" : "No photos yet"}>
          <p className="muted">
            {busy ? "You can start sorting in a moment, while the rest are made." : owner ? "Bring in photos from a camera, card, folder or Google Takeout." : "Photos show up here once the owner adds them."}
          </p>
          {owner && !busy && (
            <Link className="button primary" href={`${base}/add`}>
              Add photos
            </Link>
          )}
        </Empty>
      </Page>
    );

  return (
    <Page title={trip.name} back={back} wide="medium">
      <JobProgress jobs={trip.jobs} />
      <div className={styles.home}>
        <Link className={styles.sheet} href={`${base}/grid`} aria-label="See all photos">
          <PhotoSheet photos={photos} />
        </Link>

        <section className={styles.start}>
          <p>{counts.todo ? `${number(counts.todo)} of ${number(counts.total)} left to sort` : `All ${number(counts.total)} sorted`}</p>
          <Link className="button primary big" href={`${base}/sort${counts.todo ? "" : "?choice=all"}`}>
            {counts.todo === counts.total ? "Start sorting" : counts.todo ? "Keep sorting" : "Look through your choices"}
          </Link>
          {saved > 1 && counts.todo > counts.total / 2 && (
            <p className="muted">
              <Link href={`${base}/duplicates`}>Choose between similar shots first</Link>, it saves about {number(saved)} swipes
            </p>
          )}
        </section>

        <section className={styles.days} aria-labelledby="days">
          <h2 id="days" className="visually-hidden">
            Days
          </h2>
          <ul className={styles.choices}>
            {SHOWN.map((choice) => (
              <li key={choice} data-choice={choice}>
                <Link href={`${base}/grid?choice=${choice}`}>
                  <ChoiceIcon choice={choice} />
                  {CHOICES[choice].label} <span>{number(counts[choice])}</span>
                </Link>
              </li>
            ))}
          </ul>
          <ul>
            {days.map(({ day, items: shots }, i) => {
              const left = countChoices(shots, me.id).todo;
              return (
                <li key={`${day}-${i}`}>
                  <Link href={day ? `${base}/${left ? "sort" : "grid"}?day=${day}` : `${base}/grid`}>
                    <span className={styles.day}>{shortDay(day, true)}</span>
                    <span className={styles.ticks}>
                      <span style={{ width: `${(shots.length / longest) * 100}%` }}>
                        <ContactStrip items={shots} me={me.id} />
                      </span>
                    </span>
                    <span className={styles.left}>
                      {left ? `${number(left)} left` : "Sorted"}
                      <span className="visually-hidden">, {count(shots.length, "item")}</span>
                    </span>
                  </Link>
                </li>
              );
            })}
          </ul>
        </section>

        <nav className={styles.links} aria-label="Trip">
          <Link href={`${base}/duplicates`}>
            Duplicates <span>{open ? `${count(open, "set")} to choose from` : "Nothing left to choose"}</span>
          </Link>
          <Link href={`${base}/compare`}>
            Compare <span>{counts.maybe ? `${number(counts.maybe)} not sure` : "Nothing marked not sure"}</span>
          </Link>
          <Link href={`${base}/grid`}>
            Grid <span>{count(items.length, "item")}</span>
          </Link>
          {guesses > 0 && (
            <Link href={`${base}/grid?unsure=1`}>
              Rotation <span>{number(guesses)} to check</span>
            </Link>
          )}
          {apart > 0 && (
            <Link href={`${base}/grid?disagree=1`}>
              Second opinions <span>{number(apart)} differ from yours</span>
            </Link>
          )}
          {owner && (
            <Link href={`${base}/add`}>
              Add photos <span>{count(trip.sources.length, "source")}</span>
            </Link>
          )}
          {owner && (
            <Link href={`${base}/finish`}>
              Finish <span>{!trip.finished ? "Make the folders" : changed ? `${count(changed, "change")} not in the folders` : "Finished"}</span>
            </Link>
          )}
        </nav>
        {counts.unreadable > 0 && (
          <p className="muted small">
            {count(counts.unreadable, "file")} couldn&apos;t be opened. <Link href={`${base}/grid?broken=1`}>See {counts.unreadable === 1 ? "why" : "which"}</Link>
          </p>
        )}
      </div>
    </Page>
  );
}
