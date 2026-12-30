"use client";

import { useCallback, useEffect, useEffectEvent, useLayoutEffect, useRef, useState, type KeyboardEvent, type PointerEvent } from "react";
import type { Item, PickedLook } from "@/lib/api";
import { land } from "@/lib/focus";
import { hasModifier, useKeys } from "@/lib/hooks";
import { say } from "@/lib/say";
import { fitting, framesOf, holds, isWhole, leavePost, leaveStory, linesOf, moveCrop, moved, moveLine, spotOf, swapped, type Crop, type Line, type Lines, type Place, type Size, type Story, type Where } from "@/lib/share";
import type { Vector } from "@/lib/swipe";
import { Dialog } from "../Dialog";
import { BackIcon, CloseIcon, FitIcon, LargerIcon, NextIcon, SmallerIcon, SwapIcon } from "../Icons";
import { LookPicker } from "../LookPicker";
import { OpenIn } from "../OpenIn";
import { PhotoEdit } from "../PhotoEdit";
import { Button, IconButton, Segmented } from "../ui";
import { clipSays, Frame, isCut, isReel, partsOf, placeAt, postSize, shotOf, useShown } from "./Frame";
import styles from "./share.module.css";
import { Working } from "./Working";

/** What the controls are about. A phone shows one group at a time, so the photo gets the room. */
const GROUPS = { frame: "Frame", photo: "Look and edit", order: "Order" };
export type Group = keyof typeof GROUPS;
type Over = "look" | "edit" | "open";

type Props = {
  trip: number;
  /** The look the trip has. */ usual: PickedLook | null;
  where: Where;
  /** The photo it's on. The story or post around it follows. */ open: number;
  onOpen: (id: number) => void;
  /** Stays from one photo to the next. */ group: Group;
  onGroup: (group: Group) => void;
  onClose: () => void;
  onCrop: (item: Item, crop: Crop | null) => void;
  onStories: (stories: Story[]) => void;
  onPosts: (posts: number[][]) => void;
  /** Picks more to go with these. */ onAdd: (ids: number[]) => void;
  /** Takes one out of the feed or the stories. It stays Share. */ onLeave: (id: number) => void;
  /** Leaves a photo as it is when the others are matched to a picture. */ onUnmatched: (id: number, out: boolean) => void;
  /** The photo got another look, crop or light. */ onEdited: () => void;
};

/** How much closer one press of a button or a key gets. */
const STEP = 1.25;
/** How far an arrow key moves a picture, as a share of its frame. */
const NUDGE = 0.04;
const MIDDLE = { x: 0.5, y: 0.5 };

/** One story or post, to move what's in it. */
export function Editor({ trip, usual, where, open, onOpen, group, onGroup, onClose, onCrop, onStories, onPosts, onAdd, onLeave, onUnmatched, onEdited }: Props) {
  const shown = useShown();
  const { share, itemOf, nameOf } = shown;
  const { sizes, posts, stories } = share;
  const [swapping, setSwapping] = useState(false);
  const [over, setOver] = useState<Over>();
  /** What was open last, which has the keyboard again after. */
  const [was, setWas] = useState<Over>();
  const isStory = where === "story";
  const at = isStory ? stories.findIndex((s) => s.photos.includes(open)) : posts.findIndex((p) => p.includes(open));
  const item = itemOf(open)!;
  const ids = isStory ? stories[at].photos : posts[at];
  const all = isStory ? stories.length : posts.length;
  const story: Story | undefined = isStory ? stories[at] : undefined;
  const reel = !isStory && isReel(ids, itemOf);
  const size = isStory ? sizes.story : postSize(ids, shown);
  const ratio = size[0] / size[1];
  const width = `min(100vw, ${(100 * ratio).toFixed(2)}vh)`;
  const parts = story ? partsOf(story, share) : [{ id: open, target: size, spot: { left: 0, top: 0, width: 1, height: 1 } }];
  const target = parts.find((p) => p.id === open)!.target;
  const crop = share.crops[where][open];
  const match = share.match[where];
  const inPost = ids.indexOf(open);
  const what = isStory ? "story" : "post";

  const replace = (next: Story) => onStories(stories.map((s, i) => (i === at ? next : s)));
  const go = (by: number) => (isStory ? onStories(moved(stories, at, at + by)) : onPosts(moved(posts, at, at + by)));
  const zoom = (by: number) => onCrop(item, moveCrop([item.w, item.h], target, share.about[open]?.subject ?? null, crop, MIDDLE, MIDDLE, by, sizes.closest));
  const pick = (id: number) => {
    if (swapping && id !== open) replace({ ...story!, photos: swapped(ids, open, id) });
    else onOpen(id);
    setSwapping(false);
  };
  const leave = () => {
    if (isStory) onStories(leaveStory(stories, open, (id) => shotOf(shown, id), share));
    else onPosts(leavePost(posts, open));
    onOpen(ids.find((i) => i !== open)!);
  };
  const leaveAll = () => {
    onLeave(open);
    const next = ids.find((i) => i !== open) ?? (isStory ? (stories[at + 1] ?? stories[at - 1])?.photos[0] : (posts[at + 1] ?? posts[at - 1])?.[0]);
    if (next === undefined) onClose();
    else onOpen(next);
  };
  // Another story or post in the same view, without going back to the list.
  const turn = (by: number) => {
    const next = isStory ? stories[at + by]?.photos[0] : posts[at + by]?.[0];
    if (next === undefined) return;
    setSwapping(false);
    onOpen(next);
  };
  useKeys((e) => {
    if (over || hasModifier(e) || (e.key !== "PageDown" && e.key !== "PageUp")) return;
    e.preventDefault();
    turn(e.key === "PageDown" ? 1 : -1);
  }, true);

  const told = useRef(at);
  const tell = useEffectEvent(() => say(`${isStory ? "Story" : "Post"} ${at + 1} of ${all}.`));
  useEffect(() => {
    if (told.current === at) return;
    told.current = at;
    tell();
    // At either end, the button that got there can't be pressed anymore.
    land();
  }, [at]);

  const cut = isCut(shown, open, target, where);
  const says = swapping
    ? "Press the photo to swap it with"
    : [
        reel && "A video is posted as a reel. The feed shows its middle.",
        ...(item.kind === "video" ? clipSays(shown, item, where) : []),
        cut && "Something may be cut off. Move the photo or show all of it.",
      ]
        .filter(Boolean)
        .join(" ") || (ids.length > 1 ? "Press a photo to move it. Drag and pinch it in its frame." : "Drag and pinch it in its frame.");
  const place = isStory ? "stories" : "feed";
  const matches = match && !match.gone;
  // A video has no Edit. Its look goes in Album as well.
  const reach = `${item.kind === "photo" ? "Look and Edit change" : "Look changes"} Album too${matches ? `, Match only the ${place}` : ""}.`;

  const show = (what: Over) => {
    setOver(what);
    setWas(what);
  };
  const back = () => setOver(undefined);
  const first = (what: Over) => was === what || undefined;
  if (over === "look") return <LookPicker trip={trip} items={[item]} usual={usual} onClose={back} onDone={onEdited} />;
  if (over === "edit") return <PhotoEdit trip={trip} items={[item]} onClose={back} onDone={onEdited} />;
  if (over === "open") return <OpenIn item={item} onClose={back} />;
  return (
    <Dialog title={`${isStory ? "Story" : "Post"} ${at + 1} of ${all}`} onClose={onClose} full color={item.color}>
      <div className={styles.editor}>
        <div className={styles.editorTop}>
          <IconButton className="over" aria-label="Close" onClick={onClose}>
            <CloseIcon />
          </IconButton>
          <p className="display">
            {isStory ? "Story" : "Post"} {at + 1} <span className="muted">of {all}</span>
          </p>
          <div className={`panel ${styles.short}`}>
            <IconButton aria-label={`The ${what} before`} disabled={at === 0} onClick={() => turn(-1)}>
              <BackIcon />
            </IconButton>
            <IconButton aria-label={`The next ${what}`} disabled={at === all - 1} onClick={() => turn(1)}>
              <NextIcon />
            </IconButton>
          </div>
        </div>
        <div className={styles.stage}>
          <Working says="Getting it ready">
            <div className={styles.canvas} style={{ "--ratio": ratio, background: story?.layout ? sizes.space_color : undefined } as React.CSSProperties} data-testid="canvas">
              {parts.map(({ id, target, spot }) => {
                const one = itemOf(id);
                return (
                  one && (
                    <div key={id} className={styles.part} style={placeAt(spot)}>
                      <Cropper
                        item={one}
                        where={where}
                        target={target}
                        crop={share.crops[where][id]}
                        width={`calc(${width} * ${spot.width.toFixed(3)})`}
                        on={parts.length > 1 && id === open}
                        still={swapping}
                        onPick={() => pick(id)}
                        onCrop={(made) => {
                          onCrop(one, made);
                          if (id !== open) onOpen(id);
                        }}
                      />
                    </div>
                  )
                );
              })}
              {story?.layout && !swapping && <Dividers key={story.layout} story={story} onChange={(lines) => replace({ ...story, lines })} />}
            </div>
          </Working>
        </div>
        <div className={styles.controls}>
          {!isStory && ids.length > 1 && (
            <ul className={styles.several} aria-label="In this post">
              {ids.map((id, i) => {
                const one = itemOf(id);
                return (
                  one && (
                    <li key={id} style={{ aspectRatio: sizes.feed.join(" / ") }}>
                      <button aria-pressed={id === open} aria-label={`${i + 1}, ${nameOf(id)}`} onClick={() => onOpen(id)}>
                        <Frame item={one} where="feed" target={sizes.feed} crop={share.crops.feed[id]} width="60px" lazy />
                      </button>
                    </li>
                  )
                );
              })}
            </ul>
          )}
          <Segmented label="What to change" value={group} onChange={onGroup} options={Object.entries(GROUPS).map(([value, label]) => ({ value: value as Group, label }))} />
          <div className={styles.groups} data-on={group}>
            <section aria-label={GROUPS.frame}>
              <h3>{GROUPS.frame}</h3>
              <p className="small" role="status">
                {says}
              </p>
              {story?.layout && (
                <div className={styles.layouts} role="group" aria-label="Layout">
                  {fitting(ids.map((id) => shotOf(shown, id)), share)
                    .sort((a, b) => share.layouts.findIndex((l) => l.key === a.key) - share.layouts.findIndex((l) => l.key === b.key))
                    .map(({ key, bands, cells }) => (
                      <button key={key} aria-pressed={key === story.layout} aria-label={inWords(key)} onClick={() => key !== story.layout && replace({ ...story, layout: key, lines: { bands, cells } })}>
                        <Drawing layout={key} lines={{ bands, cells }} shape={sizes.story} />
                      </button>
                    ))}
                </div>
              )}
              <div className={`panel ${styles.short}`} role="group" aria-label="Crop">
                <IconButton aria-label="Smaller" disabled={isWhole(crop) || (crop?.z ?? 1) <= 1} onClick={() => zoom(1 / STEP)}>
                  <SmallerIcon />
                </IconButton>
                <IconButton aria-label="Larger" disabled={!isWhole(crop) && (crop?.z ?? 1) >= sizes.closest} onClick={() => zoom(STEP)}>
                  <LargerIcon />
                </IconButton>
                <Button aria-pressed={!crop} onClick={() => crop && onCrop(item, null)}>
                  Automatic
                </Button>
                <Button aria-pressed={isWhole(crop)} onClick={() => onCrop(item, isWhole(crop) ? null : { whole: true })}>
                  <FitIcon />
                  All of it
                </Button>
              </div>
              {story && ids.length > 1 && (
                <div className={`panel ${styles.short}`}>
                  <Button aria-pressed={story.gap} onClick={() => replace({ ...story, gap: !story.gap })}>
                    Space between
                  </Button>
                  <Button aria-pressed={swapping} onClick={() => setSwapping(!swapping)}>
                    <SwapIcon />
                    Swap
                  </Button>
                </div>
              )}
            </section>
            <section aria-label={GROUPS.photo}>
              <h3>{GROUPS.photo}</h3>
              <p className="small">{reach}</p>
              <div className={`panel ${styles.short}`} role="group" aria-label={item.kind === "photo" ? "Photo" : "Video"}>
                <Button data-autofocus={first("look")} onClick={() => show("look")}>
                  Look
                </Button>
                {item.kind === "photo" && (
                  <Button data-autofocus={first("edit")} onClick={() => show("edit")}>
                    Edit
                  </Button>
                )}
                {matches && (
                  <Button aria-pressed={!match.out.includes(open)} onClick={() => onUnmatched(open, !match.out.includes(open))}>
                    Match
                  </Button>
                )}
                <Button data-autofocus={first("open")} onClick={() => show("open")}>
                  {item.kind === "photo" ? "Open in" : "Show in Finder"}
                </Button>
              </div>
            </section>
            <section aria-label={GROUPS.order}>
              <h3>{GROUPS.order}</h3>
              <p className="small">{`When it comes in the ${place}, and what's with it.`}</p>
              <div className={`panel ${styles.short}`}>
                {ids.length > 1 && !isStory && (
                  <>
                    <Button disabled={!inPost} onClick={() => onPosts(posts.map((p, i) => (i === at ? moved(p, inPost, inPost - 1) : p)))}>
                      Photo earlier
                    </Button>
                    <Button disabled={inPost === ids.length - 1} onClick={() => onPosts(posts.map((p, i) => (i === at ? moved(p, inPost, inPost + 1) : p)))}>
                      Photo later
                    </Button>
                  </>
                )}
                <Button disabled={at === 0} onClick={() => go(-1)}>
                  {ids.length > 1 ? `${isStory ? "Story" : "Post"} earlier` : "Earlier"}
                </Button>
                <Button disabled={at === all - 1} onClick={() => go(1)}>
                  {ids.length > 1 ? `${isStory ? "Story" : "Post"} later` : "Later"}
                </Button>
                {ids.length > 1 && <Button onClick={leave}>On its own</Button>}
                {(!isStory || item.kind === "photo") && all > 1 && <Button onClick={() => onAdd(ids)}>{ids.length > 1 ? "Change photos" : "Add photos"}</Button>}
                <Button aria-label={`Leave out of the ${place}`} onClick={leaveAll}>
                  Leave out
                </Button>
              </div>
            </section>
          </div>
        </div>
      </div>
    </Dialog>
  );
}

const ONE = ["", "one", "two", "three", "four", "six"];
/** "Rows: one, two" says what the drawing shows. */
const inWords = (layout: string) => `${layout.startsWith("rows") ? "Rows" : "Columns"} of ${layout.split("-").slice(1).map((n) => ONE[Number(n)]).join(", ")}`;

/** A layout as a small drawing. */
function Drawing({ layout, lines, shape }: { layout: string; lines: Lines; shape: Size }) {
  const [w, h] = [18, Math.round((18 * shape[1]) / shape[0])];
  return (
    <svg viewBox={`0 0 ${w} ${h}`} width={w * 1.25} height={h * 1.25} aria-hidden="true" data-photos={holds(layout)}>
      {framesOf(layout, [w * 100, h * 100], lines, true, 0.09).map(([left, top, right, bottom]) => (
        <rect key={`${left}-${top}`} x={left / 100} y={top / 100} width={(right - left) / 100} height={(bottom - top) / 100} fill="currentColor" />
      ))}
    </svg>
  );
}

type CropperProps = { item: Item; where: Where; target: Size; crop?: Crop; width: string; on: boolean; still: boolean; onPick: () => void; onCrop: (crop: Place) => void };

/** Saved this long after the last turn of a wheel or press of a key. */
const SETTLED = 260;

/** A picture that moves with a finger, a wheel or the arrow keys. While it does only its transform changes. */
function Cropper({ item, where, target, crop, width, on, still, onPick, onCrop }: CropperProps) {
  const { share, nameOf } = useShown();
  const box = useRef<HTMLButtonElement>(null);
  const layer = useRef<HTMLSpanElement>(null);
  const live = useRef<Place>(undefined);
  const points = useRef(new Map<number, Vector>());
  const dragged = useRef(false);
  const timer = useRef<ReturnType<typeof setTimeout>>(undefined);
  const size: Size = [item.w || 1, item.h || 1];
  const subject = share.about[item.id]?.subject ?? null;

  function move(from: Vector, at: Vector, ratio: number) {
    // All of a photo has nothing to move. Getting closer is what starts a crop.
    if (isWhole(crop) && !live.current && ratio <= 1) return;
    live.current = moveCrop(size, target, subject, live.current ?? crop, from, at, ratio, share.sizes.closest);
    const [was, now] = [spotOf(size, target, subject, crop), spotOf(size, target, subject, live.current)];
    const { clientWidth: w, clientHeight: h } = box.current!;
    layer.current!.style.transform = `translate(${(now.left - was.left) * w}px, ${(now.top - was.top) * h}px) scale(${now.width / was.width})`;
  }
  const latest = useRef(onCrop);
  useEffect(() => {
    latest.current = onCrop;
  });
  const save = useCallback(() => {
    clearTimeout(timer.current);
    if (live.current) latest.current(live.current);
  }, []);
  const later = () => {
    clearTimeout(timer.current);
    timer.current = setTimeout(save, SETTLED);
  };
  // The new place is drawn in the same moment that the transform goes. Only for another place: the answer to the last change can come
  // while the next one is being made, and says the same as what's shown.
  const place = !crop ? "" : isWhole(crop) ? "whole" : `${crop.x} ${crop.y} ${crop.z}`;
  useLayoutEffect(() => {
    live.current = undefined;
    if (layer.current) layer.current.style.transform = "";
  }, [place, target[0], target[1]]); // eslint-disable-line react-hooks/exhaustive-deps

  const wheel = useEffectEvent((e: WheelEvent) => {
    e.preventDefault();
    if (still) return;
    const r = box.current!.getBoundingClientRect();
    const at = { x: (e.clientX - r.x) / r.width, y: (e.clientY - r.y) / r.height };
    move(at, at, Math.exp(-e.deltaY * (e.ctrlKey ? 0.01 : 0.002)));
    later();
  });
  useEffect(() => {
    const element = box.current;
    const listener = (e: WheelEvent) => wheel(e);
    element?.addEventListener("wheel", listener, { passive: false });
    return () => {
      element?.removeEventListener("wheel", listener);
      save();
    };
  }, [save]);

  const middle = () => {
    const all = [...points.current.values()];
    const at = { x: all.reduce((sum, p) => sum + p.x, 0) / all.length, y: all.reduce((sum, p) => sum + p.y, 0) / all.length };
    return { at, spread: all.length > 1 ? Math.hypot(all[0].x - all[1].x, all[0].y - all[1].y) : 0 };
  };
  const down = useRef<Vector>({ x: 0, y: 0 });

  function lift(e: PointerEvent) {
    if (!points.current.delete(e.pointerId) || points.current.size) return;
    save();
  }

  function onKeyDown(e: KeyboardEvent) {
    const by = { ArrowLeft: [-NUDGE, 0], ArrowRight: [NUDGE, 0], ArrowUp: [0, -NUDGE], ArrowDown: [0, NUDGE] }[e.key];
    const ratio = { "+": STEP, "=": STEP, "-": 1 / STEP }[e.key];
    if ((!by && !ratio) || e.metaKey || e.ctrlKey || still) return;
    e.preventDefault();
    move(MIDDLE, by ? { x: MIDDLE.x + by[0], y: MIDDLE.y + by[1] } : MIDDLE, ratio ?? 1);
    later();
  }

  return (
    <button
      ref={box}
      className={styles.cropper}
      aria-label={still ? `Swap with ${nameOf(item.id)}` : `${nameOf(item.id)}. Arrow keys move it, plus and minus change its size`}
      aria-pressed={on}
      data-testid="cropper"
      onClick={() => {
        if (!dragged.current) onPick();
        dragged.current = false;
      }}
      onKeyDown={onKeyDown}
      onContextMenu={(e) => e.preventDefault()}
      onPointerDown={(e) => {
        if (e.button || still) return;
        e.currentTarget.setPointerCapture(e.pointerId);
        if (!points.current.size) {
          dragged.current = false;
          down.current = { x: e.clientX, y: e.clientY };
        }
        points.current.set(e.pointerId, { x: e.clientX, y: e.clientY });
      }}
      onPointerMove={(e) => {
        if (!points.current.has(e.pointerId)) return;
        const before = middle();
        points.current.set(e.pointerId, { x: e.clientX, y: e.clientY });
        const after = middle();
        if (!dragged.current && points.current.size < 2 && Math.hypot(e.clientX - down.current.x, e.clientY - down.current.y) < 4) {
          // Not a drag yet, so nothing jumps by this much once it is.
          return;
        }
        dragged.current = true;
        const r = e.currentTarget.getBoundingClientRect();
        const share = ({ x, y }: Vector) => ({ x: (x - r.x) / r.width, y: (y - r.y) / r.height });
        move(share(before.at), share(after.at), before.spread && after.spread ? after.spread / before.spread : 1);
      }}
      onPointerUp={lift}
      onPointerCancel={lift}
    >
      <Frame item={item} where={where} target={target} crop={crop} width={width} layer={layer} />
    </button>
  );
}

/** The lines between the photos of a story. Only the line moves with the finger, and the photos follow once it's let go. */
function Dividers({ story, onChange }: { story: Story; onChange: (lines: Lines) => void }) {
  const { share } = useShown();
  const { least } = share.sizes;
  const box = useRef<HTMLDivElement>(null);
  const drag = useRef<{ x: number; y: number; by: number }>(undefined);
  const lines = story.lines!;
  /** How far a line really gets, because neither side can be too small. */
  const reach = (line: Line, by: number) => {
    const shares = line.band === null ? lines.bands : lines.cells[line.band];
    const next = moveLine(lines, line, by, least);
    return (line.band === null ? next.bands : next.cells[line.band])[line.at] - shares[line.at];
  };
  return (
    <div ref={box} className={styles.lines}>
      {linesOf(story.layout, lines).map((line) => (
        <div
          key={`${line.band}-${line.at}`}
          role="separator"
          tabIndex={0}
          aria-orientation={line.upright ? "vertical" : "horizontal"}
          aria-label="Line between the photos"
          aria-valuenow={Math.round(100 * (line.upright ? line.x : line.y))}
          data-upright={line.upright || undefined}
          data-long={line.band === null || undefined}
          style={{ left: `${100 * line.x}%`, top: `${100 * line.y}%`, [line.upright ? "height" : "width"]: `${100 * line.length}%` }}
          onPointerDown={(e) => {
            e.currentTarget.setPointerCapture(e.pointerId);
            drag.current = { x: e.clientX, y: e.clientY, by: 0 };
          }}
          onPointerMove={(e) => {
            const d = drag.current;
            if (!d) return;
            const { clientWidth: w, clientHeight: h } = box.current!;
            d.by = reach(line, line.upright ? (e.clientX - d.x) / w : (e.clientY - d.y) / h);
            e.currentTarget.style.transform = line.upright ? `translate(calc(-50% + ${d.by * w}px), 0)` : `translate(0, calc(-50% + ${d.by * h}px))`;
          }}
          onPointerUp={(e) => {
            const by = drag.current?.by;
            drag.current = undefined;
            e.currentTarget.style.transform = "";
            if (by) onChange(moveLine(lines, line, by, least));
          }}
          onPointerCancel={(e) => {
            drag.current = undefined;
            e.currentTarget.style.transform = "";
          }}
          onKeyDown={(e) => {
            const by = { ArrowLeft: -1, ArrowUp: -1, ArrowRight: 1, ArrowDown: 1 }[e.key];
            if (!by || line.upright !== (e.key === "ArrowLeft" || e.key === "ArrowRight")) return;
            e.preventDefault();
            onChange(moveLine(lines, line, by * 0.02, least));
          }}
        />
      ))}
    </div>
  );
}
