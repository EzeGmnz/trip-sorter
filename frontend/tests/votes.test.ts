import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError, type Choice, type SavedVote, type Votes } from "@/lib/api";
import type { Change } from "@/lib/media";
import { deviceStorage, VoteQueue } from "@/lib/votes";

/** The browser's storage, as far as the queue uses it. */
class MemoryStorage {
  [key: string]: unknown;
  getItem(key: string) {
    return (this[key] as string | undefined) ?? null;
  }
  setItem(key: string, value: string) {
    this[key] = value;
  }
  removeItem(key: string) {
    delete this[key];
  }
}

const stored = () => Object.keys(localStorage).length;

type Call = { id: number; choice: Choice | null; change: Change; ok: (split?: SavedVote["split"]) => void; fail: (status?: number) => void };

function setup(person = 1) {
  const calls: Call[] = [];
  const queue = new VoteQueue({
    person,
    storage: deviceStorage(),
    wait: () => 1000,
    send: (id, change) =>
      new Promise<SavedVote>((resolve, reject) => {
        const { choice } = change;
        calls.push({ id, choice, change, ok: (split) => resolve({ votes: choice ? { [person]: choice } : {}, mine: "", split }), fail: (status = 0) => reject(new ApiError(status, "No")) });
      }),
  });
  const sent = () => calls.map((c) => [c.id, c.choice]);
  return { queue, calls, sent };
}

const settle = () => vi.advanceTimersByTimeAsync(0);

beforeEach(() => {
  vi.useFakeTimers();
  vi.stubGlobal("localStorage", new MemoryStorage());
});
afterEach(() => vi.useRealTimers());

describe("vote queue", () => {
  it("keeps a vote until the Mac confirms it", async () => {
    const { queue, calls } = setup();
    const saved = vi.fn();
    queue.onSaved = saved;
    queue.push(7, { choice: "album" });
    expect(queue.state()).toEqual({ pending: 1, failing: false });
    expect(stored()).toBe(1);
    calls[0].ok();
    await settle();
    expect(queue.state()).toEqual({ pending: 0, failing: false });
    expect(stored()).toBe(0);
    expect(saved).toHaveBeenCalledWith(7, { votes: { 1: "album" }, mine: "" });
  });

  it("retries after a failure and accepts more votes meanwhile", async () => {
    const { queue, calls, sent } = setup();
    queue.push(1, { choice: "album" });
    calls[0].fail();
    await settle();
    expect(queue.state()).toEqual({ pending: 1, failing: true });
    queue.push(2, { choice: "reject" });
    expect(queue.state().pending).toBe(2);
    expect(calls).toHaveLength(1);
    await vi.advanceTimersByTimeAsync(1000);
    calls[1].ok();
    await settle();
    expect(queue.state().failing).toBe(false);
    calls[2].ok();
    await settle();
    expect(sent()).toEqual([
      [1, "album"],
      [1, "album"],
      [2, "reject"],
    ]);
    expect(queue.state().pending).toBe(0);
  });

  it("sends votes left over from an earlier visit, in order", async () => {
    const before = setup();
    before.queue.push(5, { choice: "share" });
    before.queue.push(3, { choice: "maybe" });
    before.queue.push(4, { choice: null });
    before.queue.stop();

    const { queue, calls, sent } = setup();
    expect(queue.state().pending).toBe(3);
    expect([...queue.pending()].map(([id, c]) => [id, c.choice])).toEqual([
      [5, "share"],
      [3, "maybe"],
      [4, null],
    ]);
    queue.kick();
    for (let i = 0; i < 3; i++) {
      calls[i].ok();
      await settle();
    }
    expect(sent()).toEqual([
      [5, "share"],
      [3, "maybe"],
      [4, null],
    ]);
  });

  it("never sends one person's votes as another", () => {
    setup(1).queue.push(5, { choice: "share" });
    expect(setup(2).queue.pending().size).toBe(0);
  });

  it("lets the second of two quick votes win, one request at a time", async () => {
    const { queue, calls, sent } = setup();
    const saved = vi.fn();
    queue.onSaved = saved;
    queue.push(1, { choice: "album" });
    queue.push(1, { choice: "reject" });
    expect(calls).toHaveLength(1);
    calls[0].ok();
    await settle();
    expect(saved).not.toHaveBeenCalled();
    expect(queue.pending().get(1)?.choice).toBe("reject");
    calls[1].ok();
    await settle();
    expect(sent()).toEqual([
      [1, "album"],
      [1, "reject"],
    ]);
    expect(saved).toHaveBeenCalledTimes(1);
    expect(queue.state().pending).toBe(0);
  });

  it("sends an undo made while offline as the final word", async () => {
    const { queue, calls, sent } = setup();
    queue.push(1, { choice: "album" });
    calls[0].fail();
    await settle();
    queue.push(1, { choice: null });
    expect(queue.pending().get(1)?.choice).toBeNull();
    await vi.advanceTimersByTimeAsync(1000);
    calls[1].ok();
    await settle();
    expect(sent()).toEqual([
      [1, "album"],
      [1, null],
    ]);
  });

  it("drops a vote the Mac refuses and carries on", async () => {
    const { queue, calls, sent } = setup();
    const refused = vi.fn();
    queue.onRefused = refused;
    queue.push(1, { choice: "album" });
    queue.push(2, { choice: "album" });
    calls[0].fail(404);
    await settle();
    expect(refused).toHaveBeenCalledWith(1, "No");
    calls[1].ok();
    await settle();
    expect(sent()).toEqual([
      [1, "album"],
      [2, "album"],
    ]);
    expect(queue.state().pending).toBe(0);
  });

  it("never puts an older choice back over one made while the Mac was failing", async () => {
    for (const status of [404, 500]) {
      const { queue, calls } = setup();
      queue.push(status, { choice: "reject" });
      queue.push(status, { choice: "album" });
      calls[0].fail(status);
      await settle();
      expect(queue.pending().get(status)?.choice).toBe("album");
      await vi.advanceTimersByTimeAsync(1000);
      expect(calls[1].choice).toBe("album");
      calls[1].ok();
      await settle();
    }
  });

  it("doesn't let one item the Mac can't handle block the others", async () => {
    const { queue, calls, sent } = setup();
    queue.push(1, { choice: "album" });
    queue.push(2, { choice: "album" });
    calls[0].fail(500);
    await settle();
    await vi.advanceTimersByTimeAsync(1000);
    calls[1].ok();
    await settle();
    expect(sent()).toEqual([
      [1, "album"],
      [2, "album"],
      [1, "album"],
    ]);
  });

  it("keeps votes when the device is signed out", async () => {
    const { queue, calls } = setup();
    queue.push(1, { choice: "album" });
    calls[0].fail(401);
    await settle();
    await vi.advanceTimersByTimeAsync(60000);
    expect(calls).toHaveLength(1);
    expect(queue.has(1)).toBe(true);
  });

  it("knows which votes a slow list request may have missed", async () => {
    const { queue, calls } = setup();
    queue.push(1, { choice: "album" });
    calls[0].ok();
    await settle();
    vi.advanceTimersByTime(10);
    const since = Date.now();
    queue.push(2, { choice: "share" });
    calls[1].ok();
    await settle();
    queue.push(3, { choice: "reject" });
    expect([...queue.newerThan(since)].map(([id, c]) => [id, c.choice])).toEqual([
      [2, "share"],
      [3, "reject"],
    ]);
  });

  it("says whether everything was saved", async () => {
    const { queue, calls } = setup();
    expect(await queue.flush()).toBe(true);
    queue.push(1, { choice: "album" });
    const failed = queue.flush();
    calls[0].fail();
    await settle();
    // The first try was already on its way, so flushing gives it one more.
    calls[1].fail();
    expect(await failed).toBe(false);
    const worked = queue.flush();
    await settle();
    calls[2].ok();
    expect(await worked).toBe(true);
  });

  it("saves many votes at once without losing newer ones", async () => {
    const { queue, calls, sent } = setup();
    queue.pushAll([1, 2, 3].map((id) => ({ id, change: { choice: "album" as const } })));
    expect(queue.state().pending).toBe(3);
    // Undone while the first is still on its way.
    queue.pushAll([1, 2, 3].map((id) => ({ id, change: { choice: null } })));
    expect(queue.state().pending).toBe(3);
    for (let i = 0; i < 4; i++) {
      calls[i].ok();
      await settle();
    }
    expect(sent()).toEqual([
      [1, "album"],
      [1, null],
      [2, null],
      [3, null],
    ]);
    expect(queue.state().pending).toBe(0);
  });

  it("follows votes made in another tab and doesn't send them twice", async () => {
    const here = setup();
    const there = setup();
    const other = vi.fn();
    here.queue.onOther = other;
    there.queue.push(4, { choice: "share" });
    const key = "trip-sorter:vote:1:4";
    here.queue.otherTab(key, localStorage.getItem(key));
    expect(other).toHaveBeenCalledWith(4, expect.objectContaining({ choice: "share" }));
    expect(here.queue.state().pending).toBe(1);
    there.calls[0].ok();
    await settle();
    here.queue.otherTab(key, null);
    expect(here.queue.state().pending).toBe(0);
    here.queue.kick();
    await settle();
    expect(here.calls).toEqual([]);
    here.queue.otherTab("something else", "x");
    expect(other).toHaveBeenCalledTimes(1);
  });

  it("still works when the browser blocks storage", async () => {
    const blocked = vi.spyOn(MemoryStorage.prototype, "setItem").mockImplementation(() => {
      throw new Error("full");
    });
    const { queue, calls } = setup();
    queue.push(1, { choice: "album" });
    expect(queue.state().pending).toBe(1);
    calls[0].ok();
    await settle();
    expect(queue.state().pending).toBe(0);
    expect(calls).toHaveLength(1);
    // There's room again, so the newer one is stored. The older one must not come back from memory.
    queue.push(2, { choice: "album" });
    calls[1].fail();
    await settle();
    blocked.mockRestore();
    queue.push(2, { choice: "reject" });
    await vi.advanceTimersByTimeAsync(1000);
    expect(calls[2].choice).toBe("reject");
  });

  it("sends nothing more once someone else signed in here, and keeps the rest", async () => {
    const { queue, calls } = setup();
    queue.push(1, { choice: "album" });
    queue.push(2, { choice: "share" });
    queue.stop();
    calls[0].ok();
    await settle();
    queue.kick();
    await settle();
    expect(calls).toHaveLength(1);
    expect(setup().queue.pending().get(2)?.choice).toBe("share");
  });

  describe("in a split deck", () => {
    const by2 = { decided: { choice: "reject", by: 2, tag: "o1" }, stuck: false, kept: true } as const;

    it("says so when somebody else was first, but not when they agree", async () => {
      const { queue, calls } = setup();
      const stood = vi.fn();
      queue.onStood = stood;
      queue.push(1, { choice: "album", tag: "t1" });
      calls[0].ok(by2);
      await settle();
      expect(stood).toHaveBeenCalledWith([{ id: 1, change: expect.objectContaining({ choice: "album" }), decided: by2.decided, late: false }]);
      queue.push(2, { choice: "reject", tag: "t2" });
      calls[1].ok(by2);
      await settle();
      expect(stood).toHaveBeenCalledTimes(1);
    });

    it("may replace its own choices that are still on their way", async () => {
      const { queue, calls } = setup();
      queue.push(1, { choice: "album", tag: "t1" });
      // The Mac already has t1 by the time it hears of the undo, or of what came after it.
      queue.push(1, { choice: null, seen: ["t1"], undo: true });
      queue.push(1, { choice: "reject", tag: "t2" });
      // And somebody else's, which it saw and changes on purpose.
      queue.push(1, { choice: "share", tag: "t3", seen: ["o1"] });
      calls[0].ok();
      await settle();
      expect(calls[1].change).toEqual({ choice: "share", tag: "t3", seen: ["t1", "t2", "o1"] });
    });

    it("says what there was before choices that an undo takes back while they still wait", async () => {
      const { queue, calls } = setup();
      queue.push(1, { choice: "maybe", tag: "t0" });
      queue.push(2, { choice: "album", tag: "t1", from: "share" });
      queue.push(2, { choice: "reject", tag: "t2", seen: ["t1"], from: "album" });
      queue.push(2, { choice: "album", tag: "t1", seen: ["t2"], undo: true });
      calls[0].ok();
      await settle();
      expect(calls[1].change).toEqual({ choice: "album", tag: "t1", seen: ["t1", "t2"], undo: true, from: "share" });
    });

    it("keeps what's only for this phone to itself", async () => {
      const { queue, calls } = setup();
      queue.push(1, { choice: "album", tag: "t1", back: { choice: "reject", by: 2, tag: "o1" } });
      expect(calls[0].change).toEqual({ choice: "album", tag: "t1" });
      expect(queue.pending().get(1)?.back?.tag).toBe("o1");
    });
  });

  describe("several at once", () => {
    function many(late: Record<string, SavedVote["split"]> = {}) {
      const calls: { ids: number[]; votes: object[]; ok: (votes?: Record<string, Votes>) => void; fail: (status?: number) => void }[] = [];
      const single = vi.fn(async (_: number, { choice }: Change): Promise<SavedVote> => ({ votes: choice ? { 1: choice } : {}, mine: "" }));
      const queue = new VoteQueue({
        person: 1,
        storage: deviceStorage(),
        wait: () => 1000,
        send: single,
        sendMany: (votes) =>
          new Promise((resolve, reject) => {
            const all: Record<string, Votes> = {};
            const stood: Record<string, SavedVote["split"]> = late;
            for (const v of votes) all[v.id] = v.choice ? { 1: v.choice } : {};
            calls.push({
              ids: votes.map((v) => v.id),
              votes,
              ok: (answer = all) => resolve(Object.fromEntries(Object.entries(answer).map(([id, votes]) => [id, { votes, mine: "", split: stood[id] }]))),
              fail: (status = 0) => reject(new ApiError(status, "No")),
            });
          }),
      });
      return { queue, calls, single };
    }
    const votes = (n: number) => Array.from({ length: n }, (_, i) => ({ id: i + 1, change: { choice: "album" as const } }));

    it("goes in groups of 200, and a newer vote still wins", async () => {
      const { queue, calls, single } = many();
      queue.pushAll(votes(250));
      expect(calls[0].ids).toHaveLength(200);
      expect(calls[0].votes[0]).toEqual({ id: 1, choice: "album" });
      queue.push(1, { choice: "reject" });
      calls[0].ok();
      await settle();
      expect(queue.state().pending).toBe(51);
      expect(calls[1].votes).toContainEqual({ id: 1, choice: "reject" });
      // A list that was asked for before all this may not have them yet.
      expect(queue.newerThan(0).size).toBe(250);
      calls[1].ok();
      await settle();
      expect(stored()).toBe(0);
      expect(single).not.toHaveBeenCalled();
    });

    it("tells about all the ones that came too late in one message", async () => {
      const kept = { decided: { choice: "reject", by: 2, tag: "o1" }, stuck: false, kept: true } as const;
      const { queue, calls } = many({ 1: kept, 3: kept });
      const stood = vi.fn();
      queue.onStood = stood;
      queue.pushAll(votes(3));
      calls[0].ok();
      await settle();
      expect(stood).toHaveBeenCalledTimes(1);
      expect(stood.mock.calls[0][0].map((s: { id: number }) => s.id)).toEqual([1, 3]);
    });

    it("keeps everything when the connection drops", async () => {
      const { queue, calls } = many();
      queue.pushAll(votes(3));
      calls[0].fail();
      await settle();
      expect(queue.state()).toEqual({ pending: 3, failing: true });
      await vi.advanceTimersByTimeAsync(1000);
      expect(calls[1].ids).toEqual([1, 2, 3]);
    });

    it("tries one at a time when the Mac can't handle the group", async () => {
      for (const status of [400, 500]) {
        const { queue, calls, single } = many();
        queue.pushAll(votes(3));
        calls[0].fail(status);
        await vi.advanceTimersByTimeAsync(1000);
        expect(single).toHaveBeenCalledTimes(3);
        expect(queue.state()).toEqual({ pending: 0, failing: false });
      }
    });

    it("keeps everything when the device is signed out", async () => {
      const { queue, calls, single } = many();
      queue.pushAll(votes(3));
      calls[0].fail(401);
      await vi.advanceTimersByTimeAsync(60000);
      expect([calls.length, single.mock.calls.length, stored()]).toEqual([1, 0, 3]);
    });

    it("drops items that no longer exist", async () => {
      const { queue, calls } = many();
      const saved = vi.fn();
      queue.onSaved = saved;
      queue.pushAll(votes(2));
      calls[0].ok({ 1: { 1: "album" } });
      await settle();
      expect(queue.state().pending).toBe(0);
      expect(saved).toHaveBeenCalledTimes(1);
    });
  });

  describe("away from the Mac", () => {
    const saw = { choice: "maybe" as const, tag: "m1" };
    function phone(send = vi.fn<(id: number, change: Change) => Promise<SavedVote>>()) {
      const queue = new VoteQueue({ person: 1, storage: deviceStorage(), away: () => true, wait: () => 1000, send });
      const stood = vi.fn();
      queue.onStood = stood;
      return { queue, send, stood };
    }
    const off = () => Promise.reject(new ApiError(0, "No Mac"));

    it("says what a choice was made over only once it has waited", async () => {
      const { queue, send } = phone();
      send.mockImplementationOnce(off).mockResolvedValue({ votes: {}, mine: "t1" });
      queue.push(1, { choice: "album", tag: "t1", saw });
      await vi.advanceTimersByTimeAsync(1000);
      expect(send.mock.calls.map(([, change]) => change)).toEqual([{ choice: "album", tag: "t1" }, { choice: "album", tag: "t1", saw }]);
    });

    it("says the same from a page that was opened again, and for a choice that replaced it", async () => {
      const first = phone();
      first.send.mockImplementation(off);
      first.queue.push(1, { choice: "album", tag: "t1", saw });
      await settle();
      first.queue.stop();
      const { queue, send } = phone();
      send.mockResolvedValue({ votes: {}, mine: "t2" });
      queue.push(1, { choice: "reject", tag: "t2", saw: { choice: "album", tag: "t1" } });
      await settle();
      expect(send).toHaveBeenCalledWith(1, { choice: "reject", tag: "t2", seen: ["t1"], saw });
    });

    it("never says it on a device that took nothing along", async () => {
      const send = vi.fn<(id: number, change: Change) => Promise<SavedVote>>().mockImplementationOnce(off).mockResolvedValue({ votes: {}, mine: "t1" });
      const queue = new VoteQueue({ person: 1, storage: deviceStorage(), wait: () => 1000, send });
      queue.push(1, { choice: "album", tag: "t1", saw });
      await vi.advanceTimersByTimeAsync(1000);
      expect(send).toHaveBeenLastCalledWith(1, { choice: "album", tag: "t1" });
    });

    it("tells which ones weren't taken, and why", async () => {
      const { queue, send, stood } = phone();
      send
        .mockImplementationOnce(off)
        .mockResolvedValueOnce({ votes: { 1: "share" }, mine: "m2", newer: true })
        .mockRejectedValueOnce(new ApiError(404, "Not found"));
      const refused = vi.fn();
      queue.onRefused = refused;
      queue.push(1, { choice: "album", tag: "t1", saw, file: "P1.jpg" });
      queue.push(2, { choice: "reject", tag: "t2", saw, file: "P2.jpg" });
      await vi.advanceTimersByTimeAsync(1000);
      expect(stood.mock.calls[0][0]).toMatchObject([
        { id: 1, newer: "share", late: true, change: { file: "P1.jpg" } },
        { id: 2, gone: true, late: true, change: { file: "P2.jpg" } },
      ]);
      expect([refused.mock.calls.length, stored()]).toEqual([0, 0]);
    });

    it("says nothing about a choice that was undone before it got there", async () => {
      const { queue, send, stood } = phone();
      send.mockImplementationOnce(off).mockResolvedValue({ votes: { 1: "share" }, mine: "m2", newer: true });
      queue.push(1, { choice: "album", tag: "t1", from: null, saw });
      await settle();
      queue.push(1, { choice: null, seen: ["t1"], undo: true });
      await vi.advanceTimersByTimeAsync(1000);
      expect([stood.mock.calls.length, stored()]).toEqual([0, 0]);
    });

    it("can still undo in order after the page was closed", async () => {
      const first = phone();
      first.send.mockImplementation(off);
      first.queue.push(5, { choice: "album", tag: "t1", from: "maybe", file: "P5.jpg" });
      first.queue.push(3, { choice: "reject", tag: "t2", from: null });
      first.queue.push(4, { choice: null, seen: ["t0"], undo: true });
      await settle();
      first.queue.stop();
      const { queue, send } = phone();
      send.mockImplementation(off);
      expect(queue.made()).toMatchObject([
        { id: 5, choice: "album", previous: "maybe", tag: "t1", file: "P5.jpg" },
        { id: 3, choice: "reject", previous: null, tag: "t2" },
      ]);
    });

    it("knows when the phone is full", () => {
      const { queue } = phone();
      expect(queue.lasts()).toBe(true);
      const full = vi.spyOn(localStorage, "setItem").mockImplementation(() => {
        throw new DOMException("Full", "QuotaExceededError");
      });
      expect(queue.lasts()).toBe(false);
      full.mockRestore();
    });
  });
});
