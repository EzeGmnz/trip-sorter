"use client";

import { createContext, useContext, useEffect, useLayoutEffect, useRef, useState, type ComponentProps, type ReactNode, type Ref } from "react";
import { fileUrl, type InstagramPlan, type Item, type Look } from "@/lib/api";
import { useLit } from "@/lib/lit";
import { byAdobe, lookOf, tryUrl } from "@/lib/looks";
import type { Presets } from "@/lib/presets";
import { matchedAt, matchOf, playAt, type Match } from "@/lib/match";
import { lookAt, sourceAt, type Source } from "@/lib/picture";
import { framesOf, isWhole, spotOf, type Crop, type Share, type Shot, type Size, type Spot, type Story, type Where } from "@/lib/share";
import { Picture } from "../Photo";
import styles from "./share.module.css";

/** What every picture here needs to know. */
export type Shown = { share: Share; itemOf: (id: number) => Item | undefined; /** Only the owner knows these. */ looks?: Look[]; /** Puts Lightroom presets on what's shown. */ presets?: Presets; /** What a photo is called for someone who can't see it. */ nameOf: (id: number) => string; /** How each video will be made. */ clips?: InstagramPlan["clips"]; /** Those with a small HDR copy to play. */ bright?: ReadonlySet<number>; /** Whether there's a small copy of a matched video, by its address. Nothing while it's being made. */ copies?: ReadonlyMap<string, boolean>; /** Asks for one of those before the others. */ first?: (copy: string) => void };
const ShownContext = createContext<Shown | null>(null);
export const ShownProvider = ({ value, children }: { value: Shown; children: ReactNode }) => <ShownContext value={value}>{children}</ShownContext>;
export const useShown = () => useContext(ShownContext)!;

export const shotOf = ({ share, itemOf }: Shown, id: number): Shot => {
  const item = itemOf(id);
  return { id, size: [item?.w || 1, item?.h || 1], subject: share.about[id]?.subject ?? null };
};

const percent = (v: number) => `${100 * v}%`;
export const placeAt = ({ left, top, width, height }: Spot) => ({ left: percent(left), top: percent(top), width: percent(width), height: percent(height) });

/** What's different about a video's copy, or can't be shown here. */
export function clipSays({ share, clips, bright, copies }: Shown, item: Item, where: Where) {
  const match = matchOf(share, item, where);
  const copy = match && copies?.get(playAt(item, match));
  const clip = clips?.find((c) => c.id === item.id);
  return [
    ...(clip?.says.map((s) => `It ${s}.`) ?? []),
    clip?.slow && "It's in slow motion, without sound.",
    !match && clip?.hdr && (bright?.has(item.id) ? "It's HDR, and its copy stays that way." : "Its copy is HDR. Here it has normal colors."),
    !match && clip?.can_hdr && !clip.hdr && "Its copy gets normal colors, as chosen in Finish.",
    !match && item.look?.key && "It plays without its look here.",
    match && copy === undefined && "It's getting ready to play.",
    copy === false && "It plays without its match here.",
  ].filter((s) => typeof s === "string");
}

/** What plays a video: whether it's playing now, and with sound. */
export type Playing = { on: boolean; sound: boolean };

type FrameProps = {
  item: Item;
  /** The feed and the stories can each be matched to a picture of their own. */ where: Where;
  /** The shape and size its copy has. */ target: Size;
  crop?: Crop;
  /** How wide the frame is, as a length in CSS, so only as much is loaded as shows. */ width: string;
  lazy?: boolean;
  /** For where the picture is all there is. In a button, that says it. */ alt?: string;
  /** Moved directly while a finger drags it. */ layer?: Ref<HTMLSpanElement>;
  play?: Playing;
  onReady?: () => void;
};

/** One photo or video as its frame cuts it. */
export function Frame({ item, where, target, crop, width, lazy, alt = "", layer, play, onReady }: FrameProps) {
  const { share, looks } = useShown();
  const about = share.about[item.id];
  const spot = spotOf([item.w || 1, item.h || 1], target, about?.subject ?? null, crop);
  const look = lookOf(item, looks);
  const lit = useLit(item.look?.tone);
  const match = matchOf(share, item, where);
  /** The picture with everything on it isn't there, so its look shows on its own. */
  const [without, setWithout] = useState(false);
  // Ready once it shows the way its copy will be, or when that isn't there yet.
  const waiting = useRef(look || match ? 2 : 1);
  const part = () => void ((waiting.current -= 1) || onReady?.());
  const drawn = `calc(${width} * ${spot.width.toFixed(3)})`;
  return (
    <span className={styles.frame} style={{ background: isWhole(crop) ? about?.around : undefined }}>
      <span ref={layer} className={styles.layer} style={placeAt(spot)}>
        <span className={styles.lit} style={lit}>
          <Picture {...sourceAt(item, drawn)} alt={alt} lazy={lazy} onReady={onReady && part} />
          {look && (!match || without) && <WithLook key={tryUrl(item, look)} item={item} look={look} width={drawn} lazy={lazy} onReady={onReady && !match ? part : undefined} />}
          {play && item.kind === "video" && !match && <Clip item={item} {...play} />}
        </span>
        {match && <Matched item={item} match={match} look={look} width={drawn} lazy={lazy} onWithout={setWithout} onReady={onReady && part} />}
        {play && item.kind === "video" && match && <MatchedClip item={item} match={match} {...play} />}
      </span>
    </span>
  );
}

/**
 * A picture that the Mac makes when it's asked for. A browser loads one to the end after it's gone from the page, and the Mac would go on making what nobody waits for:
 * moving a control asks for all of them each time. So one that isn't there yet lets go. A page that was hidden asks again once it shows. Safari loads them to the end anyway,
 * but only those near the screen.
 */
function MadePicture({ src, srcSet, sizes, ...rest }: Source & Omit<ComponentProps<"img">, "ref" | "alt">) {
  const ref = useRef<HTMLImageElement>(null);
  useLayoutEffect(() => {
    const image = ref.current!;
    if (!image.hasAttribute("src")) {
      if (srcSet) image.srcset = srcSet;
      image.src = src;
    }
    return () => {
      if (image.complete) return;
      image.removeAttribute("srcset");
      image.removeAttribute("src");
    };
  }, [src, srcSet]);
  // eslint-disable-next-line @next/next/no-img-element
  return <img ref={ref} srcSet={srcSet} sizes={sizes} src={src} alt="" draggable={false} {...rest} />;
}

/** The same picture with its look, over the one without. A preset that isn't on it yet is asked for, and shows once Photoshop is done. */
function WithLook({ item, look, width, lazy, onReady }: { item: Item; look: Look; width: string; lazy?: boolean; onReady?: () => void }) {
  const { presets } = useShown();
  const [failed, setFailed] = useState<string>();
  // As large as the photo under it, or it would cover that with a blurry one.
  const first = tryUrl(item, look);
  // Asked for again under another address, because a browser remembers that there was nothing.
  const source = lookAt(item, look, width, presets?.has(item, look) ? "&made=1" : "");
  const { src } = source;
  const settled = useRef(false);
  const settle = () => {
    if (!settled.current) onReady?.();
    settled.current = true;
  };
  if (failed === src) return null;
  return (
    <MadePicture
      {...source}
      loading={lazy ? "lazy" : undefined}
      data-testid="look"
      data-next
      style={{ opacity: item.look!.strength / 100 }}
      onLoad={settle}
      onError={() => {
        setFailed(src);
        settle();
        if (src === first && byAdobe(look)) presets?.want(item, look);
      }}
    />
  );
}

type MatchedProps = { item: Item; match: Match; look?: Look; width: string; lazy?: boolean; /** Whether there's no such picture now. */ onWithout: (without: boolean) => void; onReady?: () => void };

/** The same photo matched to a picture. The last one stays until the next is there, so nothing flashes while the strength changes. */
function Matched({ item, match, look, width, lazy, onWithout, onReady }: MatchedProps) {
  const { presets } = useShown();
  const next = matchedAt(item, match, width, !!look && presets?.has(item, look));
  const [shown, setShown] = useState<Source>();
  const [failed, setFailed] = useState<string>();
  const settled = useRef(false);
  const settle = (there: boolean) => {
    onWithout(!there);
    if (!settled.current) onReady?.();
    settled.current = true;
  };
  return [...(shown && shown.src !== next.src && failed !== next.src ? [shown] : []), ...(failed === next.src ? [] : [next])].map((source) => (
    <MadePicture
      key={source.src}
      {...source}
      loading={lazy ? "lazy" : undefined}
      data-testid="matched"
      data-next={source.src === next.src || undefined}
      style={{ opacity: source.src === shown?.src ? 1 : 0 }}
      onLoad={(e) => {
        if (source.src !== next.src) return;
        const done = () => {
          setShown(source);
          settle(true);
        };
        e.currentTarget.decode().then(done, done);
      }}
      onError={() => {
        if (source.src !== next.src) return;
        setFailed(source.src);
        settle(false);
      }}
    />
  ));
}

/** A matched video over its picture. That stays until there's a copy to play, so its colors don't change in the middle. */
function MatchedClip({ match, ...clip }: { item: Item; match: Match } & Playing) {
  const { copies, first } = useShown();
  const src = playAt(clip.item, match);
  const there = copies?.get(src);
  useEffect(() => {
    if (clip.on) first?.(src);
  }, [clip.on, first, src]);
  return there === undefined ? null : <Clip key={src} {...clip} src={there ? src : undefined} />;
}

function Clip({ item, src, on, sound }: { item: Item; /** What to play instead of the video as it is. */ src?: string } & Playing) {
  const { clips, bright } = useShown();
  const video = useRef<HTMLVideoElement>(null);
  // The HDR one can be ready in the middle of playing. It waits for the next time.
  const [name, setName] = useState<"copy" | "hdr" | "play">(src ? "copy" : bright?.has(item.id) ? "hdr" : "play");
  const clip = clips?.find((c) => c.id === item.id);
  // Browsers don't go slower than a sixteenth.
  const speed = clip?.slow && item.seconds ? Math.max(item.seconds / clip.seconds, 0.0625) : 1;
  useEffect(() => {
    const player = video.current!;
    player.muted = !sound || speed < 1;
    player.defaultPlaybackRate = player.playbackRate = speed;
    if (on) player.play().catch(() => {});
    else player.pause();
  }, [on, sound, speed, name]);
  return <video ref={video} src={name === "copy" ? src : fileUrl(item, name)} playsInline loop muted preload="metadata" onError={() => setName("play")} />;
}

/** Where each photo of a story goes: its place as shares of the story, and the size its part is made at. */
export function partsOf(story: Story, { sizes }: Share) {
  const [w, h] = sizes.story;
  const edges = story.layout && story.lines ? framesOf(story.layout, sizes.story, story.lines, story.gap, sizes.space) : [[0, 0, w, h]];
  return story.photos.map((id, i) => {
    const [left, top, right, bottom] = edges[i];
    return { id, target: [right - left, bottom - top] as Size, spot: { left: left / w, top: top / h, width: (right - left) / w, height: (bottom - top) / h } };
  });
}

export const isCut = (shown: Shown, id: number, target: Size, where: Where) => {
  const { size, subject } = shotOf(shown, id);
  return spotOf(size, target, subject, shown.share.crops[where][id]).cut;
};

/** Only faces are worth a mark on a small picture. Of a landscape something is nearly always cut. */
export const cutsFace = (shown: Shown, id: number, target: Size, where: Where) => !!shown.itemOf(id)?.faces && isCut(shown, id, target, where);

type StoryProps = { story: Story; width: string; lazy?: boolean; play?: Playing; onReady?: () => void };

export function StoryPicture({ story, width, lazy, play, onReady }: StoryProps) {
  const { share, itemOf } = useShown();
  const left = useRef(story.photos.length);
  return (
    <span className={styles.frame} style={{ background: story.layout ? share.sizes.space_color : undefined }}>
      {partsOf(story, share).map(({ id, target, spot }) => {
        const item = itemOf(id);
        return (
          item && (
            <span key={id} className={styles.part} style={placeAt(spot)}>
              <Frame item={item} where="story" target={target} crop={share.crops.story[id]} width={`calc(${width} * ${spot.width.toFixed(3)})`} lazy={lazy} play={play} onReady={onReady && (() => void (--left.current || onReady()))} />
            </span>
          )
        );
      })}
    </span>
  );
}

/** A video is posted on its own, as a reel. That's as tall as a story. */
export const isReel = (post: number[], itemOf: Shown["itemOf"]) => itemOf(post[0])?.kind === "video";
export const postSize = (post: number[], { share, itemOf }: Shown) => (isReel(post, itemOf) ? share.sizes.story : share.sizes.feed);

type PostProps = { id: number; post: number[]; /** The shape it's seen in. The middle of the copy fills it, as Instagram does. */ shape: Size; width: string; lazy?: boolean; alt?: string; play?: Playing };

export function PostPicture({ id, post, shape, width, lazy, alt, play }: PostProps) {
  const shown = useShown();
  const item = shown.itemOf(id);
  const target = postSize(post, shown);
  const [made, seen] = [target[0] / target[1], shape[0] / shape[1]];
  const spot = made < seen ? { left: 0, width: 1, height: seen / made, top: (1 - seen / made) / 2 } : { top: 0, height: 1, width: made / seen, left: (1 - made / seen) / 2 };
  return (
    <span className={styles.frame}>
      <span className={styles.part} style={placeAt(spot)}>
        {item && <Frame item={item} where="feed" target={target} crop={shown.share.crops.feed[id]} width={`calc(${width} * ${spot.width.toFixed(3)})`} lazy={lazy} alt={alt} play={play} />}
      </span>
    </span>
  );
}
