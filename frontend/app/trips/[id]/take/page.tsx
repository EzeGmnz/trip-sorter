"use client";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { useSession } from "@/components/App";
import { Page } from "@/components/Page";
import { QrCode } from "@/components/QrCode";
import { Landing } from "@/components/States";
import { Button, Message, NextLink } from "@/components/ui";
import { api, type Https, type TripSize } from "@/lib/api";
import { arrival, count, formatSize, number } from "@/lib/format";
import { useAction, useTrip, useTripId } from "@/lib/hooks";
import { say } from "@/lib/say";
import { lasts, take } from "@/lib/take";
import { forget, useAway, useTaken } from "@/lib/taken";
import styles from "./take.module.css";

const onMac = () => ["localhost", "127.0.0.1"].includes(window.location.hostname);

/** Takes a trip along, to sort it without Wi-Fi. On the Mac and on a phone that can't do it yet, this says how to get there. */
export default function TakePage() {
  const id = useTripId();
  const { trip } = useTrip(id);
  return (
    <Page title="Take it with you" back={{ href: `/trips/${id}`, label: "trip" }} color={trip?.color}>
      <div className={styles.page}>{onMac() ? <SetUp /> : window.isSecureContext && "serviceWorker" in navigator ? <OnPhone trip={id} /> : <NotYet trip={id} />}</div>
    </Page>
  );
}

function OnPhone({ trip }: { trip: number }) {
  const { me, queue, notify } = useSession();
  const { busy, run } = useAction();
  const here = useTaken()?.trips[trip];
  const away = useAway();
  const [size, setSize] = useState<TripSize>();
  const [clips, setClips] = useState(false);
  const [step, setStep] = useState<{ done: number; total: number }>();
  const [safe, setSafe] = useState(true);
  const stop = useRef<AbortController>(undefined);

  useEffect(() => {
    if (!away) api<TripSize>(`trips/${trip}/size`).then(setSize, notify);
  }, [trip, away, notify]);
  useEffect(() => {
    if (here?.ready) void lasts().then(setSafe);
  }, [here?.ready]);
  useEffect(() => () => stop.current?.abort(), []);

  const go = (withClips: boolean) =>
    run(async () => {
      const { signal } = (stop.current = new AbortController());
      setStep({ done: 0, total: 0 });
      // Safari stops loading once the screen goes dark.
      const light = await navigator.wakeLock?.request("screen").catch(() => undefined);
      try {
        await take(trip, withClips, me, (done, total) => setStep({ done, total }), signal);
        say("Ready without Wi-Fi.");
      } catch (e) {
        if (!signal.aborted) throw e;
        if (!here?.ready) await forget(trip);
      } finally {
        setStep(undefined);
        void light?.release();
      }
    });

  const remove = () =>
    run(async () => {
      await forget(trip);
      const { pending } = queue.state();
      notify(pending ? `Removed. ${count(pending, "choice", "choices")} that your Mac doesn't have yet ${pending === 1 ? "stays" : "stay"} here until it does.` : "Removed from this phone.");
    });

  if (step)
    return (
      <section>
        <Landing className="display">Getting it ready</Landing>
        <p className={styles.row}>
          <span>Keep this page open</span>
          <span className="muted">{step.total > 0 && `${number(step.done)} of ${number(step.total)}`}</span>
        </p>
        <progress aria-label="Getting the trip ready" max={step.total || 1} value={step.done} />
        <Button onClick={() => stop.current?.abort()}>{here?.ready ? "Stop" : "Stop and remove"}</Button>
      </section>
    );

  if (here?.ready)
    return (
      <section>
        <Landing className="display">Ready without Wi-Fi</Landing>
        <p>
          {[here.photos && count(here.photos, "photo"), here.videos && `${count(here.videos, "video")}${here.clips ? "" : " as pictures"}`].filter(Boolean).join(" and ")}, {formatSize(here.bytes)}, as of {arrival(local(here.at))}.
        </p>
        <p>
          Open Trip Sorter the same way as now and sort as always. Your choices stay on this phone and go to your Mac by themselves the next time you open the app on its Wi-Fi.
        </p>
        {!safe && (
          <Message>
            <p>
              Your browser may remove this when the phone runs out of room, and Safari also after a week of browsing without opening it. An app on your Home Screen keeps it: press Share, then Add to Home Screen, and take the trip along from there.
            </p>
          </Message>
        )}
        <NextLink href={`/trips/${trip}/sort`}>Sort</NextLink>
        <div className="panel column">
          {!here.clips && here.videos > 0 && !away && (
            <Button disabled={busy} onClick={() => void go(true)}>
              Add the videos{size ? `, ${formatSize(size.videos)}` : ""}
            </Button>
          )}
          <Button disabled={busy} onClick={() => void remove()}>
            Remove from this phone
          </Button>
        </div>
      </section>
    );

  return (
    <section>
      <Landing className="display">Sort without Wi-Fi</Landing>
      <p>This puts a smaller copy of each photo on this phone. You can sort them anywhere, and your choices go to your Mac when you&apos;re back.</p>
      {size && size.videos > 0 && (
        <label className={styles.videos}>
          <input type="checkbox" checked={clips} onChange={(e) => setClips(e.target.checked)} />
          <span>Videos too, {formatSize(size.videos).replace("Under", "under")} more</span>
        </label>
      )}
      <Button kind="primary" big className="next" disabled={busy || away || !size} onClick={() => void go(clips)}>
        {here ? "Go on" : "Take it with you"}
        {size && <small>{formatSize(size.photos + (clips ? size.videos : 0))}</small>}
      </Button>
    </section>
  );
}

/** Its time here, the way the Mac writes one. */
const local = (at: number) => new Date(at - new Date(at).getTimezoneOffset() * 60000).toISOString().slice(0, 19);

function useHttps() {
  const { notify } = useSession();
  const [https, setHttps] = useState<Https>();
  useEffect(() => {
    api<Https>("https").then(setHttps, notify);
  }, [notify]);
  return [https, setHttps] as const;
}

/** On a phone that opened the app over plain HTTP, where Safari keeps nothing. */
function NotYet({ trip }: { trip: number }) {
  const [https] = useHttps();
  if (!https) return null;
  return (
    <section>
      <h2 className="display">This phone needs setting up first</h2>
      <p>It&apos;s once for each phone and takes a few minutes at the Mac. Open this trip there and choose “Take it with you”. It shows what to do.</p>
      {https.address && (
        <p>
          Already done? Then open Trip Sorter from your Home Screen, or at <a href={`${https.address}/trips/${trip}/take`}>{https.address.replace("https://", "")}</a>
        </p>
      )}
    </section>
  );
}

/** On the Mac: what each phone needs once. */
function SetUp() {
  const { owner } = useSession();
  const { busy, run } = useAction();
  const [https, setHttps] = useHttps();
  const turn = (action: "on" | "off") => run(async () => setHttps(await api<Https>("https", { action })));
  if (!https) return null;
  if (!owner) return <p>Ask the trip owner to set this up on the Mac.</p>;
  if (!https.possible) return <p>This only works when Trip Sorter runs on a Mac that has a name on its network.</p>;
  if (!https.address || https.old)
    return (
      <section>
        <h2 className="display">{https.old ? "Time for a new certificate" : "Sort on a phone without Wi-Fi"}</h2>
        <p>An iPhone only keeps an app for later if it trusts where it comes from. So this Mac makes a certificate, and you tell your phone to trust it. It&apos;s once for each phone.</p>
        <p>The certificate can only vouch for this Mac, not for any other website. The key that made it is thrown away at once, so nobody can make another with it.</p>
        {https.old && <p>The one you have ends on {day(https.until)}. Each phone has to do the steps again.</p>}
        <Button kind="primary" big disabled={busy} onClick={() => void turn("on")}>
          Make the certificate
        </Button>
      </section>
    );
  const where = https.address.replace("https://", "");
  return (
    <>
      <section>
        <h2 className="display">On each phone, once</h2>
        <ol className={styles.steps}>
          <li>
            <p>Send “Trip Sorter.mobileconfig” to the phone with AirDrop. It&apos;s in Finder on this Mac.</p>
            <Button disabled={busy} onClick={() => void turn("on")}>
              Show it in Finder
            </Button>
          </li>
          <li>On the phone, open Settings, then General, then VPN &amp; Device Management. Choose Trip Sorter and press Install.</li>
          <li>In Settings, open General, then About, then Certificate Trust Settings at the bottom. Turn on Trip Sorter.</li>
          <li>
            <p>Scan this with the phone&apos;s camera to open {where} in Safari. Press Share, then Add to Home Screen.</p>
            <QrCode text={`${https.address}/pair`} />
          </li>
          <li>
            <p>
              Open Trip Sorter from the Home Screen. It asks for a code, which you get under <Link href="/people">People</Link> with “Connect a device”.
            </p>
          </li>
        </ol>
      </section>
      <section>
        <h2 className="display">For each trip</h2>
        <p>In that app on the phone, open the trip and press “Take it with you”. It says when it&apos;s ready.</p>
      </section>
      <section>
        <h2 className="display">If you don&apos;t want it anymore</h2>
        <p>First open Trip Sorter on each phone here at home, so your Mac gets every choice that still waits there.</p>
        <p>Then, on the phone, open Settings, then General, then VPN &amp; Device Management, choose Trip Sorter and press Remove Profile. It ends by itself on {day(https.until)}.</p>
        <Button disabled={busy} onClick={() => void turn("off")}>
          Turn it off on this Mac
        </Button>
      </section>
    </>
  );
}

const day = (date: string | null) => (date ? new Date(`${date}T12:00:00`).toLocaleDateString("en-GB", { day: "numeric", month: "long", year: "numeric" }) : "");
