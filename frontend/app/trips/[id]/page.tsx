"use client";

import Link from "next/link";
import { useEffect, useMemo } from "react";
import { useSession } from "@/components/App";
import { ContactStrip } from "@/components/ContactStrip";
import { ChoiceIcon, NextIcon, PlaceIcon, PlusIcon } from "@/components/Icons";
import { JobProgress } from "@/components/JobProgress";
import { Page } from "@/components/Page";
import { ReviewLists } from "@/components/ReviewLists";
import { ReviewMode } from "@/components/ReviewMode";
import { Picture } from "@/components/Photo";
import { Empty, ErrorNote, Loading } from "@/components/States";
import { ButtonLink, IconLink } from "@/components/ui";
import { fileUrl, type Item } from "@/lib/api";
import { count, number, shortDay } from "@/lib/format";
import { useMedia, useReloadAfterJobs, useStore, useTrip, useTripId } from "@/lib/hooks";
import { looksStore, lookInWords } from "@/lib/looks";
import { byDay, changedSince, CHOICES, countChoices, groupsOf, highlights, swipesSaved } from "@/lib/media";
import { pictureOf } from "@/lib/picture";
import styles from "./home.module.css";

const SHOWN = ["share", "album", "maybe", "reject"] as const;
const NOTHING: Item[] = [];
const back = { href: "/", label: "trips" };

export default function TripPage() {
  const id = useTripId();
  const { me, owner } = useSession();
  const { trip, error, busy, reload } = useTrip(id);
  const { items, groups, split, error: mediaError, reload: reloadMedia } = useMedia(id);
  useReloadAfterJobs(trip, reloadMedia);

  const { data: known } = useStore(looksStore);
  const looks = known?.looks;
  // Its name, which only a trip with a look needs.
  const named = owner && !!trip?.look?.id;
  useEffect(() => {
    if (named) void looksStore.refresh();
  }, [named]);

  const readable = useMemo(() => (items ?? NOTHING).filter((m) => !m.error), [items]);
  const days = useMemo(() => byDay(readable), [readable]);
  const best = useMemo(() => highlights(readable, me.id, 1)[0] ?? readable[0], [readable, me.id]);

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
  const changed = owner ? changedSince(readable, trip.sources, me.id).length : 0;
  const unsure = split ? (owner ? readable.filter((m) => m.stuck).length : 0) : counts.maybe;
  const longest = Math.max(...days.map((d) => d.items.length), 1);

  if (!counts.total)
    return (
      <Page title={trip.name} back={back}>
        <JobProgress jobs={trip.jobs} />
        <Empty title={busy ? "Getting your photos ready" : "No photos yet"}>
          <p className="muted">{busy ? "You can start sorting in a moment, while the rest are made." : owner ? "Bring in photos from a camera, card, folder or Google Takeout." : "Photos show up here once the owner adds them."}</p>
          {owner && !busy && (
            <ButtonLink kind="primary" href={`${base}/add`}>
              Add photos
            </ButtonLink>
          )}
        </Empty>
      </Page>
    );

  const add = owner && (
    <IconLink className="glass" href={`${base}/add`} aria-label="Add photos">
      <PlusIcon />
    </IconLink>
  );
  const parts = trip.parts.map((p) => ({ ...p, shots: readable.filter((m) => m.part === p.id) })).filter((p) => p.shots.length);
  return (
    <Page
      title={trip.name}
      back={back}
      nav={{ trip: id, on: "Trip" }}
      action={add}
      cover={
        <Link className={styles.cover} href={`${base}/grid`} aria-label="See all photos">
          {best && <Picture {...pictureOf(best)} alt="" />}
        </Link>
      }
    >
      <div className={styles.sheet}>
        <section className={styles.start}>
          <h1>{trip.name}</h1>
          <JobProgress jobs={trip.jobs} />
          <ContactStrip className={styles.strip} items={readable} me={me.id} />
          <p className="muted">{counts.todo ? `${number(counts.todo)} of ${number(counts.total)} left to sort` : `All ${number(counts.total)} sorted`}</p>
          <ButtonLink kind="primary" big href={`${base}/sort${counts.todo ? "" : "?choice=all"}`}>
            {counts.todo === counts.total ? "Start sorting" : counts.todo ? "Keep sorting" : "Look through your choices"}
          </ButtonLink>
          {saved > 1 && counts.todo > counts.total / 2 && (
            <p className="muted small">
              <Link href={`${base}/duplicates`}>Choose between similar shots first</Link>, it saves about {number(saved)} swipes
            </p>
          )}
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
        </section>

        {(parts.length > 0 || owner) && (
          <section className={styles.parts} aria-labelledby="parts">
            <header>
              <h2 id="parts">Parts of the trip</h2>
              {owner && parts.length > 0 && <Link href={`${base}/parts`}>Edit parts</Link>}
            </header>
            {parts.length > 0 ? (
              <ul>
                {parts.map(({ id: part, name, shots }) => {
                  const left = countChoices(shots, me.id).todo;
                  const shown = highlights(shots, me.id, 1)[0] ?? shots[0];
                  return (
                    <li key={part}>
                      <Link href={`${base}/${left ? "sort" : "grid"}?part=${part}`}>
                        {/* eslint-disable-next-line @next/next/no-img-element */}
                        <img src={fileUrl(shown, "thumb")} alt="" loading="lazy" draggable={false} />
                        <strong>{name}</strong>
                        <span className="muted small">{left ? `${number(left)} left` : `${count(shots.length, "item")}, sorted`}</span>
                      </Link>
                    </li>
                  );
                })}
              </ul>
            ) : (
              <Link className={styles.find} href={`${base}/parts`}>
                <PlaceIcon />
                <span>
                  <strong>Find the places and activities</strong>
                  <span className="muted small">Sort, filter and upload by part, like Sintra</span>
                </span>
                <NextIcon />
              </Link>
            )}
          </section>
        )}

        <section className={styles.days} aria-labelledby="days">
          <h2 id="days">Days</h2>
          <ul className="list">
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

        <nav className={`list ${styles.links}`} aria-label="Trip">
          <Link href={`${base}/duplicates`}>
            Similar shots <span>{open ? `${count(open, "set")} to choose from` : "Nothing left to choose"}</span>
          </Link>
          {(!split || owner) && (
            <Link href={`${base}/compare`}>
              Compare <span>{unsure ? `${number(unsure)} not sure` : split ? "Nothing nobody was sure of" : "Nothing marked not sure"}</span>
            </Link>
          )}
          {guesses > 0 && (
            <Link href={`${base}/grid?unsure=1`}>
              Rotation <span>{number(guesses)} to check</span>
            </Link>
          )}
          {owner && (
            <Link href={`${base}/who`}>
              People in photos <span>{trip.who.length ? count(trip.who.length, "person", "people") : "Filter by who's in them"}</span>
            </Link>
          )}
          {owner && (
            <Link href={`${base}/look`}>
              Look <span>{lookInWords(looks, trip.look) || "Colors for the copies, from a .cube file"}</span>
            </Link>
          )}
          {owner && (
            <Link href={`${base}/finish`}>
              Finish <span>{!trip.finished ? "Make the folders" : changed ? `${count(changed, "change")} not in the folders` : "Finished"}</span>
            </Link>
          )}
        </nav>
        <ReviewLists trip={id} items={readable} me={me.id} split={split} people={trip.people} />
        <ReviewMode trip={id} mode={split ? "split" : "everyone"} reload={() => Promise.all([reload(), reloadMedia()])} />
        {counts.unreadable > 0 && (
          <p className="muted small">
            {count(counts.unreadable, "file")} couldn&apos;t be opened. <Link href={`${base}/grid?broken=1`}>See {counts.unreadable === 1 ? "why" : "which"}</Link>
          </p>
        )}
      </div>
    </Page>
  );
}
