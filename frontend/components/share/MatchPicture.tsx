"use client";

import { useEffect, useMemo, useRef, useState, type CSSProperties } from "react";
import { api, messageOf, type Item } from "@/lib/api";
import { useStore } from "@/lib/hooks";
import { matchOf, referencesStore, referenceUrl, sendPicture, type Amounts, type Match, type Reference } from "@/lib/match";
import type { Size, Where } from "@/lib/share";
import { Dialog } from "../Dialog";
import { CloseIcon } from "../Icons";
import { Button, IconButton, Message } from "../ui";
import { Editing } from "./Editing";
import { Frame, partsOf, placeAt, PostPicture, ShownProvider, StoryPicture, useShown } from "./Frame";
import styles from "./share.module.css";
import { Working } from "./Working";

type Props = {
  where: Where;
  /** All of the trip. Any photo of it can be the picture. */ items: Item[];
  /** With the photos that stay as they are. Nothing takes it off. */ onUse: (how: Match | null) => void;
  onClose: () => void;
};

const SQUARE: Size = [1, 1];
/** How many photos of the trip show at first, and how many more each time. */
const SOME = 60;
/** The Mac makes each photo again for another amount, so it waits until a finger has settled. */
const SETTLED = 250;
const AMOUNTS: [keyof Amounts, string][] = [
  ["strength", "Strength"],
  ["glow", "Glow"],
  ["grain", "Grain"],
];

/** Matches the feed or the stories to one picture: which one first, and then how much of it, on the real photos. */
export function MatchPicture({ where, items, onUse, onClose }: Props) {
  const shown = useShown();
  const { share } = shown;
  const saved = share.match[where];
  const [trying, setTrying] = useState<Match | null>(saved && !saved.gone ? saved : null);
  const [choosing, setChoosing] = useState(!trying);
  const [plain, setPlain] = useState(false);
  const settled = useSettled(trying);
  const place = where === "story" ? "stories" : "feed";
  // Everything here shows what's being tried, and not what's saved.
  const tried = useMemo(() => ({ ...shown, share: { ...share, match: { ...share.match, [where]: plain ? null : settled } } }), [shown, share, where, plain, settled]);
  const untouched = useMemo(() => ({ ...shown, share: { ...share, match: { feed: null, story: null } } }), [shown, share]);
  const title = `Match the ${place}`;
  return (
    <Dialog title={title} onClose={onClose} full color={items.find((m) => share.shared.includes(m.id))?.color}>
      <div className={styles.browse}>
        <div className={styles.browseTop}>
          <p className={`display ${styles.choosing}`}>{title}</p>
          <IconButton className="over" aria-label="Close" onClick={onClose}>
            <CloseIcon />
          </IconButton>
        </div>
        {choosing || !trying ? (
          <ShownProvider value={untouched}>
            <Choose
              where={where}
              items={items}
              onBack={trying ? () => setChoosing(false) : undefined}
              onPick={(found) => {
                // Another picture has its own glow and grain. How strong it is is up to the owner.
                setTrying({ ...found, strength: trying?.strength ?? 100, out: saved?.out ?? [] });
                setPlain(false);
                setChoosing(false);
              }}
            />
          </ShownProvider>
        ) : (
          <ShownProvider value={tried}>
            <Try
              where={where}
              value={trying}
              plain={plain}
              soon={!plain && settled !== trying}
              onPlain={setPlain}
              onChange={(amounts) => {
                setTrying({ ...trying, ...amounts });
                setPlain(false);
              }}
              onAnother={() => setChoosing(true)}
              onUse={() => onUse(trying)}
              onOff={saved ? () => onUse(null) : undefined}
            />
          </ShownProvider>
        )}
      </div>
    </Dialog>
  );
}

function useSettled<T>(value: T) {
  const [settled, setSettled] = useState(value);
  useEffect(() => {
    const timer = setTimeout(() => setSettled(value), SETTLED);
    return () => clearTimeout(timer);
  }, [value]);
  return settled;
}

type ChooseProps = { where: Where; items: Item[]; onPick: (found: Reference) => void; onBack?: () => void };

function Choose({ where, items, onPick, onBack }: ChooseProps) {
  const { share, nameOf } = useShown();
  const input = useRef<HTMLInputElement>(null);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState("");
  const [most, setMost] = useState(SOME);
  const { data: before } = useStore(referencesStore);
  useEffect(() => void referencesStore.load(), []);
  const photos = useMemo(() => {
    const all = items.filter((m) => m.kind === "photo" && !m.error);
    const shared = new Set(share.shared);
    return [...all.filter((m) => shared.has(m.id)), ...all.filter((m) => !shared.has(m.id))];
  }, [items, share.shared]);
  const get = async (ask: () => Promise<Reference>) => {
    setBusy(true);
    setProblem("");
    try {
      onPick(await ask());
    } catch (e) {
      setProblem(messageOf(e));
      setBusy(false);
    }
  };
  return (
    <>
      <div className={styles.choose}>
        <p className="muted small">Pick a picture you like the light and colors of. The photos in the {where === "story" ? "stories" : "feed"} will look more like it.</p>
        <input
          ref={input}
          className="visually-hidden"
          type="file"
          accept="image/*"
          tabIndex={-1}
          aria-label="Picture"
          onChange={(e) => {
            const file = e.target.files?.[0];
            e.target.value = "";
            if (file) void get(() => sendPicture(file));
          }}
        />
        <div className={styles.from}>
          <Button kind="primary" disabled={busy} onClick={() => input.current?.click()}>
            Choose a picture
          </Button>
          <p className="muted small" role="status">
            {busy ? "Looking at the picture" : ""}
          </p>
        </div>
        {problem && (
          <Message role="alert">
            <p>{problem}</p>
          </Message>
        )}
        {!!before?.references.length && (
          <>
            <h3>Used before</h3>
            <ul className={styles.few} aria-label="Used before">
              {before.references.map((r, i) => (
                <li key={r.ref}>
                  <button disabled={busy} aria-label={`Picture ${i + 1}`} onClick={() => onPick(r)}>
                    {/* eslint-disable-next-line @next/next/no-img-element */}
                    <img src={referenceUrl(r)} alt="" draggable={false} loading="lazy" />
                  </button>
                </li>
              ))}
            </ul>
          </>
        )}
        <h3>From this trip</h3>
        <ul className={styles.few} aria-label="From this trip">
          {photos.slice(0, most).map((m) => (
            <li key={m.id}>
              <button disabled={busy} aria-label={nameOf(m.id)} onClick={() => void get(() => api<Reference>("references", { media: m.id }, { timeout: 60_000 }))}>
                <Frame item={m} where={where} target={SQUARE} width="min(25vw, 140px)" lazy />
              </button>
            </li>
          ))}
        </ul>
        {photos.length > most && <Button onClick={() => setMost(most + SOME)}>Show more</Button>}
      </div>
      {onBack && (
        <div className={styles.use}>
          <Button onClick={onBack}>Keep the picture I had</Button>
        </div>
      )}
    </>
  );
}

type TryProps = { where: Where; value: Match; plain: boolean; /** The photos are about to be asked for again. */ soon: boolean; onPlain: (plain: boolean) => void; onChange: (change: Partial<Amounts & Pick<Match, "out">>) => void; onAnother: () => void; onUse: () => void; onOff?: () => void };

function Try({ where, value, plain, soon, onPlain, onChange, onAnother, onUse, onOff }: TryProps) {
  const { share, itemOf, nameOf } = useShown();
  const story = where === "story";
  const shape = story ? share.sizes.story : share.sizes.feed;
  const ids = story ? share.stories.flatMap((s) => s.photos) : share.posts.flat();
  const videos = ids.some((id) => itemOf(id)?.kind === "video");
  const left = ids.filter((id) => itemOf(id) && value.out.includes(id));
  const what = left.some((id) => itemOf(id)!.kind === "video") ? "item" : "photo";
  const none = !ids.some((id) => itemOf(id) && matchOf({ ...share, match: { ...share.match, [where]: value } }, itemOf(id)!, where));
  const says = [videos && "Videos get its light and colors. Their copies have no glow, grain or HDR.", left.length > 0 && `${left.length} ${left.length === 1 ? `${what} stays as it is` : `${what}s stay as they are`}.`].filter(Boolean).join(" ");
  const width = "min(50vw, 260px)";
  const leaves = (id: number, place?: CSSProperties) => {
    const out = value.out.includes(id);
    return (
      <button key={id} style={place ?? { inset: 0 }} aria-pressed={out} aria-label={`Leave ${nameOf(id)} as it is`} onClick={() => onChange({ out: out ? value.out.filter((i) => i !== id) : [...value.out, id] })}>
        {out && <span className={styles.note}>As it is</span>}
      </button>
    );
  };
  return (
    <div className={styles.match}>
      <Working says="Matching the photos" soon={soon}>
        <div className={styles.choose}>
          <Editing />
          <p className="muted small">Press one to leave it as it is.</p>
          <ul className={styles.tried} style={{ "--shape": shape.join(" / ") } as React.CSSProperties} aria-label={story ? "The stories" : "The feed"}>
            {story
              ? share.stories.map((s) => (
                  <li key={s.photos.join()}>
                    <StoryPicture story={s} width={width} lazy />
                    {partsOf(s, share).map((p) => leaves(p.id, placeAt(p.spot)))}
                  </li>
                ))
              : share.posts.flatMap((post) => post.map((id) => (
                    <li key={id}>
                      <PostPicture id={id} post={post} shape={shape} width={width} lazy />
                      {leaves(id)}
                    </li>
                  )))}
          </ul>
          {says && <p className="muted small">{says}</p>}
        </div>
      </Working>
      <div className={styles.amounts} data-ground="surface">
        <div className={styles.like}>
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img src={referenceUrl(value)} alt="The picture to match" draggable={false} />
          <div className={`panel ${styles.short}`}>
            <Button onClick={onAnother}>Another picture</Button>
            <Button aria-pressed={plain} onClick={() => onPlain(!plain)}>
              Before
            </Button>
          </div>
        </div>
        {AMOUNTS.map(([key, label]) => (
          <label key={key}>
            <span>{label}</span>
            <input type="range" min={0} max={100} step={5} value={value[key]} aria-valuetext={`${value[key]}%`} onChange={(e) => onChange({ [key]: Number(e.target.value) })} />
            <output>{value[key]}%</output>
          </label>
        ))}
        <div className={styles.done}>
          {onOff && <Button onClick={onOff}>Take it off</Button>}
          <Button kind="primary" disabled={none} onClick={onUse}>
            {story ? "Use it for the stories" : "Use it for the feed"}
          </Button>
        </div>
      </div>
    </div>
  );
}
