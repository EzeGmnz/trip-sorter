"use client";

import Link from "next/link";
import { useSession } from "@/components/App";
import { ChoiceIcon } from "@/components/Icons";
import { JobProgress } from "@/components/JobProgress";
import { Page } from "@/components/Page";
import { Empty, ErrorNote, Loading } from "@/components/States";
import { count, number } from "@/lib/format";
import { useMedia, useReloadAfterJobs, useTrip, useTripId } from "@/lib/hooks";
import { CHOICES, countChoices, groupsOf } from "@/lib/media";
import styles from "./home.module.css";

const SHOWN = ["share", "album", "maybe", "reject"] as const;

export default function TripPage() {
  const id = useTripId();
  const { me, owner } = useSession();
  const { trip, error, busy, reload } = useTrip(id);
  const { items, groups, error: mediaError, reload: reloadMedia } = useMedia(id);
  useReloadAfterJobs(trip, reloadMedia);

  const failed = (!trip && error) || (!items && mediaError);
  if (failed)
    return (
      <Page title="Trip" back={{ href: "/", label: "trips" }}>
        <ErrorNote error={failed} retry={() => void Promise.all([reload(), reloadMedia()])} />
      </Page>
    );
  if (!trip || !items || !groups)
    return (
      <Page title={trip?.name ?? ""} back={{ href: "/", label: "trips" }}>
        <Loading label="Loading trip" />
      </Page>
    );

  const counts = countChoices(items, me.id);
  const open = groupsOf(items, groups, me.id, owner).filter((g) => !g.resolved).length;
  const base = `/trips/${id}`;

  return (
    <Page title={trip.name} back={{ href: "/", label: "trips" }}>
      <JobProgress jobs={trip.jobs} />
      {counts.total === 0 ? (
        <Empty title={busy ? "Getting your photos ready" : "No photos yet"}>
          <p className="muted">
            {busy ? "You can start sorting as soon as the previews are done." : owner ? "Bring in photos from a camera, card, folder or Google Takeout." : "Photos show up here once the owner adds them."}
          </p>
          {owner && !busy && (
            <Link className="button primary" href={`${base}/add`}>
              Add photos
            </Link>
          )}
        </Empty>
      ) : (
        <>
          <section className={styles.top}>
            <p className={styles.left}>
              <strong>{number(counts.todo)}</strong> {counts.todo ? "left to sort" : "left. All sorted."}
            </p>
            <progress max={counts.total} value={counts.total - counts.todo} aria-label="Sorted so far" />
            <Link className="button primary big" href={`${base}/sort`}>
              {counts.todo === counts.total ? "Start sorting" : counts.todo ? "Keep sorting" : "Look through your choices"}
            </Link>
          </section>
          <dl className={styles.counts}>
            {SHOWN.map((choice) => (
              <div key={choice} className={styles[choice]}>
                <dt>
                  <ChoiceIcon choice={choice} />
                  {CHOICES[choice].label}
                </dt>
                <dd>{number(counts[choice])}</dd>
              </div>
            ))}
          </dl>
          <nav className={styles.links} aria-label="Trip">
            <Link href={`${base}/duplicates`}>
              Duplicates <span className="muted">{open ? `${count(open, "set")} to choose from` : "Nothing left to choose"}</span>
            </Link>
            <Link href={`${base}/compare`}>
              Compare <span className="muted">{counts.maybe ? `${number(counts.maybe)} not sure` : "Nothing marked not sure"}</span>
            </Link>
            <Link href={`${base}/grid`}>
              Grid <span className="muted">{count(items.length, "item")}</span>
            </Link>
            {owner && (
              <Link href={`${base}/add`}>
                Add photos <span className="muted">{count(trip.sources.length, "source")}</span>
              </Link>
            )}
            {owner && (
              <Link href={`${base}/finish`}>
                Finish <span className="muted">{trip.finished ? "Finished" : "Make the folders"}</span>
              </Link>
            )}
          </nav>
          {counts.unreadable > 0 && (
            <p className="muted small">
              {count(counts.unreadable, "file")} couldn&apos;t be opened. {counts.unreadable === 1 ? "It's" : "They're"} listed in the grid.
            </p>
          )}
        </>
      )}
    </Page>
  );
}
