"use client";

import { useRef, useState } from "react";
import { shortDay } from "@/lib/format";
import { dayOf } from "@/lib/media";
import { reducedMotion } from "@/lib/motion";
import { Dialog } from "../Dialog";
import { BackIcon, CloseIcon, NextIcon, PlayIcon, SeveralIcon } from "../Icons";
import { IconButton, Segmented } from "../ui";
import { PostPicture, useShown } from "./Frame";
import styles from "./share.module.css";

type View = "feed" | "profile";

/** The posts as others scroll past them, and as they show on the profile. */
export function FeedView({ name, start = "feed", onClose }: { name: string; start?: View; onClose: () => void }) {
  const { share, itemOf, nameOf } = useShown();
  const [view, setView] = useState<View>(start);
  const first = itemOf(share.posts[0]?.[0]);
  return (
    <Dialog title={view === "feed" ? "Feed" : "Profile"} onClose={onClose} full color={first?.color}>
      <div className={styles.browse}>
        <div className={styles.browseTop}>
          <Segmented
            label="Show"
            value={view}
            onChange={setView}
            options={[
              { value: "feed", label: "Feed" },
              { value: "profile", label: "Profile" },
            ]}
          />
          <IconButton className="over" aria-label="Close" onClick={onClose}>
            <CloseIcon />
          </IconButton>
        </div>
        <div className={styles.scroll} key={view}>
          {view === "feed" ? (
            <>
              <p className="muted small">In the order you post them.</p>
              {share.posts.map((post, i) => (
                <Post key={post.join()} post={post} n={i + 1} name={name} />
              ))}
            </>
          ) : (
            <>
              <p className="muted small">The newest is first, so the last post comes on top.</p>
              <ul className={styles.profile} style={{ "--shape": share.sizes.grid.join(" / ") } as React.CSSProperties}>
                {[...share.posts].reverse().map((post) => (
                  <li key={post.join()}>
                    <PostPicture id={post[0]} post={post} shape={share.sizes.grid} width="min(33vw, 200px)" alt={[nameOf(post[0]), post.length > 1 && `and ${post.length - 1} more`].filter(Boolean).join(", ")} lazy />
                    {(post.length > 1 || itemOf(post[0])?.kind === "video") && <span className={styles.kind}>{post.length > 1 ? <SeveralIcon /> : <PlayIcon />}</span>}
                  </li>
                ))}
              </ul>
            </>
          )}
        </div>
      </div>
    </Dialog>
  );
}

function Post({ post, n, name }: { post: number[]; n: number; name: string }) {
  const { share, itemOf, nameOf } = useShown();
  const { feed } = share.sizes;
  const row = useRef<HTMLDivElement>(null);
  const [at, setAt] = useState(0);
  const [playing, setPlaying] = useState<number>();
  const first = itemOf(post[0]);
  const go = (by: number) => row.current?.scrollTo({ left: (at + by) * row.current.clientWidth, behavior: reducedMotion() ? "auto" : "smooth" });
  return (
    <article className={styles.post} aria-label={`Post ${n}`}>
      <p className={styles.name}>
        <i />
        {name}
        <span className="muted">{first && shortDay(dayOf(first))}</span>
      </p>
      <div className={styles.swipes}>
        <div
          ref={row}
          className={styles.row}
          tabIndex={post.length > 1 ? 0 : undefined}
          role="group"
          aria-label={post.length > 1 ? `${post.length} in this post` : undefined}
          onScroll={(e) => {
            const now = Math.round(e.currentTarget.scrollLeft / Math.max(1, e.currentTarget.clientWidth));
            if (now !== at) {
              setAt(now);
              setPlaying(undefined);
            }
          }}
        >
          {post.map((id) => {
            const item = itemOf(id);
            return (
              <div key={id} className={styles.slide} style={{ aspectRatio: feed.join(" / ") }}>
                <PostPicture id={id} post={post} shape={feed} width="min(100vw, 470px)" alt={nameOf(id)} lazy play={playing === id ? { on: true, sound: true } : undefined} />
                {item?.kind === "video" && (
                  <button className={styles.start} aria-label={playing === id ? "Stop" : "Play"} onClick={() => setPlaying(playing === id ? undefined : id)}>
                    {playing !== id && (
                      <span>
                        <PlayIcon />
                      </span>
                    )}
                  </button>
                )}
              </div>
            );
          })}
        </div>
        {post.length > 1 && (
          <>
            <span className={styles.place}>
              {at + 1}/{post.length}
            </span>
            {at > 0 && (
              <IconButton className={`over ${styles.before}`} aria-label="The one before" onClick={() => go(-1)}>
                <BackIcon />
              </IconButton>
            )}
            {at < post.length - 1 && (
              <IconButton className={`over ${styles.after}`} aria-label="The next one" onClick={() => go(1)}>
                <NextIcon />
              </IconButton>
            )}
          </>
        )}
      </div>
      {post.length > 1 && (
        <p className={styles.dots} aria-hidden="true">
          {post.map((id, i) => (
            <i key={id} data-on={i === at || undefined} />
          ))}
        </p>
      )}
    </article>
  );
}
