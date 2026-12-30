"use client";

import { useCallback, useEffect, useState } from "react";
import { useSession } from "@/components/App";
import { instagramStore } from "@/components/ForInstagram";
import { SeveralIcon } from "@/components/Icons";
import { JobProgress } from "@/components/JobProgress";
import { Page } from "@/components/Page";
import { ChoosePhotos } from "@/components/share/ChoosePhotos";
import { Editing } from "@/components/share/Editing";
import { Editor } from "@/components/share/Editor";
import { FeedView } from "@/components/share/FeedView";
import { cutsFace, isReel, partsOf, PostPicture, postSize, ShownProvider, shotOf, StoryPicture, type Shown } from "@/components/share/Frame";
import { MatchPicture } from "@/components/share/MatchPicture";
import { PickPhotos } from "@/components/share/PickPhotos";
import { StoryPlayer } from "@/components/share/StoryPlayer";
import { Tiles } from "@/components/share/Tiles";
import styles from "@/components/share/share.module.css";
import { Empty, ErrorNote, Loading } from "@/components/States";
import { Button, ButtonLink, Message, Segmented } from "@/components/ui";
import { fileUrl, type Item } from "@/lib/api";
import { useShare } from "@/lib/arrange";
import { count, duration, number } from "@/lib/format";
import { useMedia, useReloadAfterJobs, useStore, useTrip, useTripId } from "@/lib/hooks";
import { looksStore } from "@/lib/looks";
import { changedSince, photoName } from "@/lib/media";
import { matchOf, playAt, referenceUrl } from "@/lib/match";
import { usePresets } from "@/lib/presets";
import { joinPosts, joinStories, moved, suggestions, type Where } from "@/lib/share";

type Open = { what: "play"; at: number } | { what: "browse"; view: "feed" | "profile" } | { what: "edit"; id: number } | { what: "pick"; now?: number[] } | { what: "choose" } | { what: "match" };

export default function SharePage() {
  const id = useTripId();
  const { owner, me } = useSession();
  const { trip, error, reload } = useTrip(id);
  const { items, byId, error: mediaError, reload: reloadMedia } = useMedia(id);
  const saved = useCallback(() => void reload(), [reload]);
  const { share, wait, error: shareError, reload: reloadShare, crop, order, reset, pick, match, leave } = useShare(id, items, saved);
  const { data: known } = useStore(looksStore);
  const presets = usePresets();
  const [where, setWhere] = useState<Where>("story");
  const [open, setOpen] = useState<Open>();
  /** Suggestions that were turned down, until the page is loaded again. */
  const [no, setNo] = useState<ReadonlySet<string>>(new Set());
  const making = instagramStore(id);
  const { data: made } = useStore(making);
  const clips = owner ? made?.clips : undefined;
  const videos = owner && !!share?.posts.some((post) => byId.get(post[0])?.kind === "video");
  useEffect(() => {
    if (videos) void making.refresh();
  }, [videos, making]);
  /** Each video in the stories or the feed, with how it's matched there. */
  const played = (["story", "feed"] as const).flatMap((there) =>
    (!share ? [] : there === "story" ? share.stories.flatMap((s) => s.photos) : share.posts.flat()).flatMap((one) => {
      const item = byId.get(one);
      return item?.kind === "video" ? { item, how: matchOf(share!, item, there) } : [];
    }),
  );
  // A matched one never plays in HDR, and the Mac makes these copies one after another.
  const bright = useBright(clips?.filter((c) => c.hdr && played.some(({ item, how }) => item.id === c.id && !how)).flatMap((c) => byId.get(c.id) ?? []) ?? []);
  const { found: copies, first } = useCopies(played.flatMap(({ item, how }) => (how ? playAt(item, how) : [])));
  useReloadAfterJobs(trip, () => void Promise.all([reloadMedia(), reloadShare(), videos && making.load()]));
  const looked = owner && !!items?.some((m) => m.look?.key);
  useEffect(() => {
    if (looked) void looksStore.refresh();
  }, [looked]);
  const back = { href: `/trips/${id}`, label: "trip" };

  if (wait)
    return (
      <Page title="Stories and feed" back={back} color={trip?.color}>
        <Empty title="Not yet">
          <p className="muted">You can see what&apos;s going to be shared once you&apos;ve chosen for every photo.</p>
          <ButtonLink kind="primary" big href={`/trips/${id}/sort`}>
            Keep sorting
          </ButtonLink>
        </Empty>
      </Page>
    );
  if (!trip || !items || !share) {
    const failed = (!trip && error) || (!items && mediaError) || (!share && shareError);
    return (
      <Page title="Stories and feed" back={back} color={trip?.color}>
        {failed ? <ErrorNote error={failed} retry={() => void Promise.all([reload(), reloadMedia(), reloadShare()])} /> : <Loading label="Loading stories" />}
      </Page>
    );
  }
  if (!share.shared.length)
    return (
      <Page title="Stories and feed" back={back} color={trip.color}>
        <Empty title="Nothing to share yet">
          <p className="muted">Photos marked Share show up here.</p>
          <ButtonLink kind="primary" big href={`/trips/${id}/sort`}>
            Go to sorting
          </ButtonLink>
        </Empty>
      </Page>
    );

  const itemOf = (one: number) => byId.get(one);
  const calledOf = (one: number) => (itemOf(one) ? photoName(itemOf(one)!, trip) : "");
  const shown: Shown = { share, itemOf, nameOf: calledOf, looks: known?.looks, presets, clips, bright, copies, first };
  const { stories, posts, sizes } = share;
  const story = where === "story";
  const like = share.match[where];
  const close = () => setOpen(undefined);
  const shot = (one: number) => shotOf(shown, one);
  const name = trip.name;
  const extra = (ids: number[]) => {
    const first = itemOf(ids[0]);
    return ids.length > 1 ? `${ids.length} photos` : first?.kind === "video" ? `Video, ${duration(first.seconds ?? 0)}` : "";
  };
  const pieces = (one: number) => clips?.find((c) => c.id === one)?.stories ?? 1;
  const files = stories.reduce((sum, s) => sum + pieces(s.photos[0]), 0);
  const tiles = story
    ? stories.map((s, i) => ({
        key: s.photos.join(),
        label: `Story ${i + 1}, ${extra(s.photos) || calledOf(s.photos[0])}`,
        note: partsOf(s, share).some((p) => cutsFace(shown, p.id, p.target, "story")) ? "Check crop" : pieces(s.photos[0]) > 1 ? `${pieces(s.photos[0])} stories` : extra(s.photos),
        picture: <StoryPicture story={s} width="min(33vw, 160px)" lazy />,
      }))
    : posts.map((post, i) => ({
        key: post.join(),
        label: `Post ${i + 1}, ${extra(post) || calledOf(post[0])}`,
        note: post.some((one) => cutsFace(shown, one, postSize(post, shown), "feed")) ? "Check crop" : isReel(post, itemOf) ? "Reel" : extra(post),
        picture: (
          <>
            <PostPicture id={post[0]} post={post} shape={sizes.feed} width="min(33vw, 160px)" lazy />
            {post.length > 1 && (
              <span className={styles.kind}>
                <SeveralIcon />
              </span>
            )}
          </>
        ),
      }));
  const [idea] = owner && story ? suggestions(stories, itemOf, shot, share).filter((s) => !no.has(s.ids.join())) : [];
  const editing = open?.what === "edit" && (story ? stories.some((s) => s.photos.includes(open.id)) : posts.some((p) => p.includes(open.id))) && itemOf(open.id) ? open.id : undefined;
  const inIt = story ? stories.flatMap((s) => s.photos) : posts.flat();
  const changed = owner && trip.finished ? changedSince(items.filter((m) => share.shared.includes(m.id)), trip.sources, me.id).length : 0;
  const join = (ids: number[]) => {
    if (story) void order({ stories: joinStories(stories, ids, shot, share) });
    else void order({ posts: joinPosts(posts, ids) });
    setOpen({ what: "edit", id: ids[0] });
  };

  return (
    <Page title="Stories and feed" back={back} wide="medium" color={trip.color}>
      <ShownProvider value={shown}>
        <div className={styles.page}>
          <JobProgress jobs={trip.jobs} kinds={["finish"]} />
          <div className={styles.head}>
            <Segmented
              label="Show"
              value={where}
              onChange={setWhere}
              options={[
                { value: "story", label: `Stories ${number(stories.length)}` },
                { value: "feed", label: `Feed ${number(posts.length)}` },
              ]}
            />
            <div className={`panel ${styles.short}`}>
              {story ? (
                <Button disabled={!stories.length} onClick={() => setOpen({ what: "play", at: 0 })}>
                  Play the stories
                </Button>
              ) : (
                <>
                  <Button disabled={!posts.length} onClick={() => setOpen({ what: "browse", view: "feed" })}>
                    See the feed
                  </Button>
                  <Button disabled={!posts.length} onClick={() => setOpen({ what: "browse", view: "profile" })}>
                    See the profile
                  </Button>
                </>
              )}
              {owner && tiles.length > 1 && <Button onClick={() => setOpen({ what: "pick" })}>{story ? "Put photos in one story" : "Put photos in one post"}</Button>}
            </div>
          </div>
          {owner && (
            <div className={styles.which}>
              <p>
                {share.chosen[where] ? `${number(inIt.length)} of the ${number(share.shared.length)} you marked Share` : `All ${number(share.shared.length)} you marked Share`} {(share.chosen[where] ? inIt.length : share.shared.length) === 1 ? "is" : "are"} in the {story ? "stories" : "feed"}.
              </p>
              {/* eslint-disable-next-line @next/next/no-img-element */}
              {like && !like.gone && <img src={referenceUrl(like)} alt={`The ${story ? "stories are" : "feed is"} matched to this picture`} />}
              <div className={`panel ${styles.short}`}>
                <Button onClick={() => setOpen({ what: "choose" })}>{story ? "Choose the stories" : "Choose the feed"}</Button>
                {tiles.length > 0 && <Button onClick={() => setOpen({ what: "match" })}>{like ? "Change the match" : "Match a picture"}</Button>}
              </div>
            </div>
          )}
          {like?.gone && (
            <Message
              role="status"
              actions={
                <>
                  <Button onClick={() => setOpen({ what: "match" })}>Pick another</Button>
                  <Button onClick={() => void match(where, null)}>Take it off</Button>
                </>
              }
            >
              <p>The picture that the {story ? "stories were" : "feed was"} matched to is gone, so the photos show without it. Pick another one or take it off before you finish.</p>
            </Message>
          )}
          <Editing />
          {owner && trip.finished && (trip.share_changed || changed > 0) && (
            <Message role="status" actions={<ButtonLink href={`/trips/${id}/finish`}>Go to Finish</ButtonLink>}>
              <p>{trip.share_changed ? "The folders aren't arranged like this yet." : `${count(changed, "item")} changed since you finished.`} Finish again to update them.</p>
            </Message>
          )}
          {idea && (
            <section className={styles.suggest} data-ground="surface" aria-label="Suggestion" style={{ "--shape": sizes.story.join(" / ") } as React.CSSProperties}>
              <span>
                <StoryPicture story={idea.story} width="84px" lazy />
              </span>
              <div>
                <p>
                  These {idea.ids.length} belong together. In one story, less of them is cut off.
                </p>
                <div className={`panel ${styles.short}`}>
                  <Button onClick={() => join(idea.ids)}>Put together</Button>
                  <Button onClick={() => setNo(new Set(no).add(idea.ids.join()))}>No</Button>
                </div>
              </div>
            </section>
          )}
          {tiles.length ? (
            <Tiles
              label={story ? "Stories in order" : "Posts in order"}
              tiles={tiles}
              shape={story ? sizes.story : sizes.feed}
              onOpen={(at) => setOpen(owner ? { what: "edit", id: story ? stories[at].photos[0] : posts[at][0] } : story ? { what: "play", at } : { what: "browse", view: "feed" })}
              onMove={owner ? (from, to) => void order(story ? { stories: moved(stories, from, to) } : { posts: moved(posts, from, to) }) : undefined}
            />
          ) : (
            <p className="muted">Nothing here yet.</p>
          )}
          {owner && tiles.length > 0 && (
            <p className="muted small">
              Press one to move the photo in it. Drag one, or hold it on a phone, to change the order.{" "}
              <Button kind="text" onClick={() => void reset(where)}>
                Put them back in the order they were taken
              </Button>
            </p>
          )}
          <p className="muted small">
            {count(share.posts.flat().length, "item")} in the feed and {count(files, "story", "stories")}. Finishing makes the files like this. Nothing is posted for you.
          </p>
        </div>

        {open?.what === "play" && stories.length > 0 && <StoryPlayer start={open.at} name={name} onClose={close} />}
        {open?.what === "browse" && posts.length > 0 && <FeedView start={open.view} name={name} onClose={close} />}
        {open?.what === "choose" && (
          <ChoosePhotos
            where={where}
            onPick={(ids) => {
              void pick(where, ids);
              close();
            }}
            onClose={close}
          />
        )}
        {open?.what === "match" && (
          <MatchPicture
            where={where}
            items={items}
            onUse={(how) => {
              void match(where, how);
              close();
            }}
            onClose={close}
          />
        )}
        {open?.what === "pick" && <PickPhotos where={where} now={open.now} onPick={join} onClose={() => (open.now ? setOpen({ what: "edit", id: open.now[0] }) : close())} />}
        {editing !== undefined && (
          <Editor
            trip={id}
            usual={trip.look}
            where={where}
            open={editing}
            onOpen={(next) => setOpen({ what: "edit", id: next })}
            onClose={close}
            onCrop={(item, made) => void crop(item, where, made)}
            onStories={(next) => void order({ stories: next })}
            onPosts={(next) => void order({ posts: next })}
            onLeave={(one) =>
              void pick(
                where,
                inIt.filter((i) => i !== one),
              )
            }
            onAdd={(now) => setOpen({ what: "pick", now })}
            onUnmatched={(one, out) => void leave(one, where, out)}
            onEdited={saved}
          />
        )}
      </ShownProvider>
    </Page>
  );
}

/** Which of these have a small HDR copy. */
function useBright(items: Item[]): ReadonlySet<number> {
  const { found } = useCopies(items.map((m) => fileUrl(m, "hdr")));
  return new Set(items.filter((m) => found.get(fileUrl(m, "hdr"))).map((m) => m.id));
}

/**
 * Asks for each of these small copies, one after another, and says whether they're there. The Mac makes them the first time, which takes seconds, so `first` lets one that someone
 * is looking at go next. One that's being made is finished before that, because it's needed too, and only stops once it isn't one of these anymore.
 */
function useCopies(urls: string[]) {
  const [found, setFound] = useState<ReadonlyMap<string, boolean>>(new Map());
  const [seen, first] = useState<string>();
  const left = urls.filter((url) => !found.has(url));
  const [now, setNow] = useState<string>();
  const next = [now, seen].find((url) => url && left.includes(url)) ?? left[0];
  if (next !== now) setNow(next);
  useEffect(() => {
    if (!next) return;
    const stop = new AbortController();
    void (async () => {
      // It's only to know that it's there, so nothing more is loaded.
      const answer = await fetch(next, { signal: stop.signal, headers: { Range: "bytes=0-0" } }).catch(() => undefined);
      if (!stop.signal.aborted) setFound((before) => new Map(before).set(next, !!answer?.ok));
    })();
    return () => stop.abort();
  }, [next]);
  // One that wasn't there is asked for again when the page comes back.
  useEffect(() => () => setFound((before) => new Map([...before].filter(([, there]) => there))), []);
  return { found, first };
}
