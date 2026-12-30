"use client";

import Link from "next/link";
import { useEffect, useMemo, useSyncExternalStore, type CSSProperties, type ReactNode } from "react";
import { useSession } from "@/components/App";
import { ContactStrip } from "@/components/ContactStrip";
import { ChoiceLinks } from "@/components/FilterBar";
import { BackIcon, NextIcon, PlaceIcon, PlusIcon } from "@/components/Icons";
import { JobProgress } from "@/components/JobProgress";
import { MissedChoices } from "@/components/MissedChoices";
import { Notices } from "@/components/Notices";
import { Page } from "@/components/Page";
import { Picture } from "@/components/Photo";
import { ReviewLists } from "@/components/ReviewLists";
import { ReviewMode } from "@/components/ReviewMode";
import { Empty, ErrorNote, Loading } from "@/components/States";
import { TripNav } from "@/components/TripNav";
import { ButtonLink, IconLink, NextLink } from "@/components/ui";
import type { Item } from "@/lib/api";
import { toneStyle } from "@/lib/color";
import { NO_PART, NO_PART_NAME } from "@/lib/filter";
import { behind, count, daysInShort, number, shortDay } from "@/lib/format";
import { useMedia, useReloadAfterJobs, useStore, useTitle, useTrip, useTripId } from "@/lib/hooks";
import { looksStore, lookInWords } from "@/lib/looks";
import { byDay, countChoices, coverOf, dayOf, groupsOf, swipesSaved } from "@/lib/media";
import { nextSteps, stateOf } from "@/lib/next";
import { keepInView, pictureOf } from "@/lib/picture";
import { useTaken } from "@/lib/taken";
import styles from "./home.module.css";

const NOTHING: Item[] = [];
const back = { href: "/", label: "trips" };

/** A place, or a day of a trip that has no places yet. */
type Band = { key: string; name: string; about: string; shots: Item[]; query: string };

const UPRIGHT = "(max-width: 759px)";
const watch = (changed: () => void) => {
  const query = window.matchMedia(UPRIGHT);
  query.addEventListener("change", changed);
  return () => query.removeEventListener("change", changed);
};
/** Whether the cover is shown tall, as on a phone. */
const useUpright = () =>
  useSyncExternalStore(
    watch,
    () => window.matchMedia(UPRIGHT).matches,
    () => true,
  );

export default function TripPage() {
  const id = useTripId();
  const { me, owner } = useSession();
  const { trip, error, busy, reload } = useTrip(id);
  const { items, groups, split, error: mediaError, reload: reloadMedia } = useMedia(id);
  useReloadAfterJobs(trip, reloadMedia);
  const upright = useUpright();
  const here = useTaken()?.trips[id]?.ready;
  useTitle(trip?.name ?? "Trip");

  const { data: known } = useStore(looksStore);
  const looks = known?.looks;
  // Its name, which only a trip with a look needs.
  const named = owner && !!trip?.look?.id;
  useEffect(() => {
    if (named) void looksStore.refresh();
  }, [named]);

  const readable = useMemo(() => (items ?? NOTHING).filter((m) => !m.error), [items]);
  const cover = useMemo(() => coverOf(readable, me.id, upright), [readable, me.id, upright]);
  const parts = trip?.parts;
  const bands = useMemo((): Band[] => {
    const days = byDay(readable);
    const inParts = (parts ?? []).map((p) => ({ ...p, shots: readable.filter((m) => m.part === p.id) })).filter((p) => p.shots.length);
    if (!inParts.length) return days.map(({ day, items: shots }) => ({ key: day, name: shortDay(day, true), about: "", shots, query: day && `day=${day}` }));
    const rest = readable.filter((m) => !inParts.some((p) => p.id === m.part));
    return [
      ...inParts.map((p) => ({ key: `part-${p.id}`, name: p.name, about: daysInShort([...new Set(p.shots.map(dayOf))]), shots: p.shots, query: `part=${p.id}` })),
      ...(rest.length ? [{ key: "rest", name: "Everything else", about: NO_PART_NAME, shots: rest, query: `part=${NO_PART}` }] : []),
    ];
  }, [readable, parts]);

  const failed = (!trip && error) || (!items && mediaError);
  if (failed)
    return (
      <Page title="Trip" back={back}>
        <ErrorNote error={failed} retry={() => void Promise.all([reload(), reloadMedia()])} />
      </Page>
    );
  if (!trip || !items || !groups)
    return (
      <Page title={trip?.name ?? ""} back={back} color={trip?.color}>
        <Loading label="Loading trip" />
      </Page>
    );

  const state = stateOf({ items, groups, me: me.id, owner, split, trip });
  const { counts, sets: open, unsure, changed } = state;
  const saved = swipesSaved(groupsOf(items, groups, me.id, owner), me.id);
  const base = `/trips/${id}`;
  const guesses = readable.filter((m) => m.unsure).length;

  if (!counts.total)
    return (
      <Page title={trip.name} back={back}>
        <JobProgress jobs={trip.jobs} />
        <Empty title={busy ? "Getting your photos ready" : "No photos yet"}>
          <p className="muted">{busy ? "You can start sorting in a moment, while the rest are made." : owner ? "Bring in photos from a phone, a camera, a folder or the cloud." : "Photos show up here once the owner adds them."}</p>
          {owner && !busy && (
            <ButtonLink kind="primary" big href={`${base}/add`}>
              Add photos
            </ButtonLink>
          )}
        </Empty>
      </Page>
    );

  const [next] = nextSteps(state);
  const inParts = bands.some((b) => b.key.startsWith("part-"));
  return (
    <div className="ground" data-tone style={toneStyle(cover?.color ?? trip.color)}>
      <main className={styles.trip}>
        <div className={styles.top}>
          <IconLink className="over" href={back.href} aria-label="Back to trips">
            <BackIcon />
          </IconLink>
          {owner && (
            <IconLink className="over" href={`${base}/add`} aria-label="Add photos">
              <PlusIcon />
            </IconLink>
          )}
        </div>

        <section className={styles.hero}>
          {upright && (
            <Link className={styles.cover} href={`${base}/grid`} aria-label="See all photos">
              {cover && <Picture {...pictureOf(cover)} alt="" style={{ objectPosition: keepInView(cover) }} />}
            </Link>
          )}
          <div className={styles.start} data-ground="surface">
            <h1 style={{ "--letters": trip.name.length || 1, "--longest": Math.max(1, ...trip.name.split(/[\s-]+/).map((word) => word.length)) } as CSSProperties}>{trip.name}</h1>
            <div className={styles.strip}>
              <ContactStrip items={readable} me={me.id} />
              <p>
                <span>{daysInShort(byDay(readable).flatMap(({ day }) => day || []))}</span>
                <span>{counts.todo ? `${number(counts.todo)} of ${number(counts.total)} left to sort` : `All ${number(counts.total)} sorted`}</span>
              </p>
            </div>
            <div className={styles.go}>
              <Notices trip={trip} reload={reload} />
              <MissedChoices />
              <JobProgress jobs={trip.jobs} />
              <NextLink href={`${base}/${next.href}`} left={next.left}>
                {next.label}
              </NextLink>
              {saved > 1 && counts.todo > counts.total / 2 && (
                <p className="small">
                  <Link href={`${base}/duplicates`}>Choose between similar shots first</Link>, it saves about {number(saved)} swipes
                </p>
              )}
            </div>
          </div>
        </section>

        <ul className={styles.bands} aria-label={inParts ? "Parts of the trip" : "Days"}>
          {bands.map(({ key, name, about, shots, query }) => {
            const left = countChoices(shots, me.id).todo;
            const shown = coverOf(shots, me.id, !upright && bands.length > 2) ?? shots[0];
            const said = left ? `${number(left)} left` : `${number(shots.length)} sorted`;
            return (
              <li key={key} data-tone style={toneStyle(shown.color)}>
                <Link href={`${base}/${left ? "sort" : "grid"}${query && `?${query}`}`}>
                  <span className={styles.words}>
                    <strong className="display">{name}</strong>
                    <span className={styles.about}>
                      {about && `${about}, `}
                      <span data-left={left > 0 || undefined}>{said}</span>
                    </span>
                    <ContactStrip items={shots} me={me.id} />
                  </span>
                  <span className={styles.shot}>
                    <Picture {...pictureOf(shown)} sizes={SMALL} alt="" lazy style={{ objectPosition: keepInView(shown) }} />
                  </span>
                </Link>
              </li>
            );
          })}
        </ul>

        <div className={styles.rest}>
          <section aria-labelledby="open">
            <h2 id="open" className="display">
              Around this trip
            </h2>
            <ChoiceLinks counts={counts} href={`${base}/grid`} />
            {!trip.parts.length && owner && (
              <Link className={styles.find} href={`${base}/parts`}>
                <PlaceIcon />
                <span>
                  <strong>Find the places and activities</strong>
                  <span className="muted small">Sort, filter and upload by part, like Sintra</span>
                </span>
                <NextIcon />
              </Link>
            )}
            <nav className="list" aria-label="Trip">
              {/* First what there's something to do about. */}
              {trip.clock && (
                <Row href={`${base}/clock`} name="Camera clock">
                  {trip.clock.seconds === null ? `${trip.clock.name} has a wrong date` : `${trip.clock.name} looks ${behind(Math.round(trip.clock.seconds / 60))}`}
                </Row>
              )}
              {open > 0 && (
                <Row href={`${base}/duplicates`} name="Similar shots">
                  {count(open, "set")} to choose from
                </Row>
              )}
              {unsure > 0 && (
                <Row href={`${base}/compare`} name="Compare">
                  {number(unsure)} not sure
                </Row>
              )}
              {guesses > 0 && (
                <Row href={`${base}/grid?unsure=1`} name="Rotation">
                  {number(guesses)} to check
                </Row>
              )}
              {owner && trip.parts.length > 0 && (
                <Row href={`${base}/parts`} name="Edit parts">
                  {count(trip.parts.length, "part")}, and a map
                </Row>
              )}
              {trip.collections.map((c) => (
                <Row key={c.id} href={`${base}/grid?set=${c.id}`} name={c.name}>
                  {count(readable.filter((m) => m.in.includes(c.id)).length, "item")}
                </Row>
              ))}
              {owner && trip.parts.length > 0 && (
                <Row href={`${base}/journey`} name="Journey">
                  A moving map to keep or send
                </Row>
              )}
              {owner && (
                <Row href={`${base}/who`} name="People in photos">
                  {trip.who.length ? count(trip.who.length, "person", "people") : "Filter by who's in them"}
                </Row>
              )}
              {owner && (
                <Row href={`${base}/look`} name="Look">
                  {lookInWords(looks, trip.look) || "Colors for the copies, from a .cube file or a Lightroom preset"}
                </Row>
              )}
              {owner && !trip.clock && (
                <Row href={`${base}/clock`} name="Camera clock">
                  Fix one that was wrong
                </Row>
              )}
              {counts.share > 0 && (
                <Row href={`${base}/share`} name="Stories and feed">
                  {owner ? "See and arrange what you share" : "See what's shared"}
                </Row>
              )}
              <Row href={`${base}/take`} name="Take it with you">
                {here ? "Ready without Wi-Fi" : "Sort without Wi-Fi"}
              </Row>
              {owner && (
                <Row href={`${base}/finish`} name="Finish">
                  {!trip.finished ? "Make the folders" : trip.share_changed && !changed ? "Share was arranged again" : changed ? `${count(changed, "change")} not in the folders` : trip.album_verified ? "Album is in Google Photos" : "Folders made, album not uploaded"}
                </Row>
              )}
            </nav>
            {counts.unreadable > 0 && (
              <p className="muted small">
                {count(counts.unreadable, "file")} couldn&apos;t be opened. <Link href={`${base}/grid?broken=1`}>See {counts.unreadable === 1 ? "why" : "which"}</Link>
              </p>
            )}
          </section>
          <ReviewLists trip={id} items={readable} me={me.id} split={split} people={trip.people} />
          {(split || trip.people.some((p) => p.id !== me.id && p.role !== "assistant")) && <ReviewMode trip={id} mode={split ? "split" : "everyone"} reload={() => Promise.all([reload(), reloadMedia()])} />}
        </div>
        <TripNav trip={id} on="Trip" />
      </main>
    </div>
  );
}

/** These are small on a phone, and a column of the screen on a Mac. */
const SMALL = "(max-width: 759px) 160px, 30vw";

const Row = ({ href, name, children }: { href: string; name: string; children: ReactNode }) => (
  <Link className={styles.row} href={href}>
    {name} <span>{children}</span>
  </Link>
);

