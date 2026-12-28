import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError, type Choice, type Votes } from "@/lib/api";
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

type Call = { id: number; choice: Choice | null; ok: () => void; fail: (status?: number) => void };

function setup(person = 1) {
  const calls: Call[] = [];
  const queue = new VoteQueue({
    person,
    storage: deviceStorage(),
    wait: () => 1000,
    send: (id, choice) =>
      new Promise<Votes>((resolve, reject) => {
        calls.push({ id, choice, ok: () => resolve(choice ? { [person]: choice } : {}), fail: (status = 0) => reject(new ApiError(status, "No")) });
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
    queue.push(7, "album");
    expect(queue.state()).toEqual({ pending: 1, failing: false });
    expect(stored()).toBe(1);
    calls[0].ok();
    await settle();
    expect(queue.state()).toEqual({ pending: 0, failing: false });
    expect(stored()).toBe(0);
    expect(saved).toHaveBeenCalledWith(7, { 1: "album" });
  });

  it("retries after a failure and accepts more votes meanwhile", async () => {
    const { queue, calls, sent } = setup();
    queue.push(1, "album");
    calls[0].fail();
    await settle();
    expect(queue.state()).toEqual({ pending: 1, failing: true });
    queue.push(2, "reject");
    expect(queue.state().pending).toBe(2);
    expect(calls).toHaveLength(1);
    await vi.advanceTimersByTimeAsync(1000);
    calls[1].ok();
    await settle();
    expect(queue.state().failing).toBe(false);
    calls[2].ok();
    await settle();
    expect(sent()).toEqual([[1, "album"], [1, "album"], [2, "reject"]]);
    expect(queue.state().pending).toBe(0);
  });

  it("sends votes left over from an earlier visit, in order", async () => {
    const before = setup();
    before.queue.push(5, "share");
    before.queue.push(3, "maybe");
    before.queue.push(4, null);
    before.queue.stop();

    const { queue, calls, sent } = setup();
    expect([...queue.pending()]).toEqual([[5, "share"], [3, "maybe"], [4, null]]);
    queue.kick();
    for (let i = 0; i < 3; i++) {
      calls[i].ok();
      await settle();
    }
    expect(sent()).toEqual([[5, "share"], [3, "maybe"], [4, null]]);
  });

  it("never sends one person's votes as another", () => {
    setup(1).queue.push(5, "share");
    expect(setup(2).queue.pending().size).toBe(0);
  });

  it("lets the second of two quick votes win, one request at a time", async () => {
    const { queue, calls, sent } = setup();
    const saved = vi.fn();
    queue.onSaved = saved;
    queue.push(1, "album");
    queue.push(1, "reject");
    expect(calls).toHaveLength(1);
    calls[0].ok();
    await settle();
    expect(saved).not.toHaveBeenCalled();
    expect(queue.pending().get(1)).toBe("reject");
    calls[1].ok();
    await settle();
    expect(sent()).toEqual([[1, "album"], [1, "reject"]]);
    expect(saved).toHaveBeenCalledTimes(1);
    expect(queue.state().pending).toBe(0);
  });

  it("sends an undo made while offline as the final word", async () => {
    const { queue, calls, sent } = setup();
    queue.push(1, "album");
    calls[0].fail();
    await settle();
    queue.push(1, null);
    expect(queue.pending().get(1)).toBeNull();
    await vi.advanceTimersByTimeAsync(1000);
    calls[1].ok();
    await settle();
    expect(sent()).toEqual([[1, "album"], [1, null]]);
  });

  it("drops a vote the Mac refuses and carries on", async () => {
    const { queue, calls, sent } = setup();
    const refused = vi.fn();
    queue.onRefused = refused;
    queue.push(1, "album");
    queue.push(2, "album");
    calls[0].fail(404);
    await settle();
    expect(refused).toHaveBeenCalledWith(1, "No");
    calls[1].ok();
    await settle();
    expect(sent()).toEqual([[1, "album"], [2, "album"]]);
    expect(queue.state().pending).toBe(0);
  });

  it("doesn't let one item the Mac can't handle block the others", async () => {
    const { queue, calls, sent } = setup();
    queue.push(1, "album");
    queue.push(2, "album");
    calls[0].fail(500);
    await settle();
    await vi.advanceTimersByTimeAsync(1000);
    calls[1].ok();
    await settle();
    expect(sent()).toEqual([[1, "album"], [2, "album"], [1, "album"]]);
  });

  it("keeps votes when the device is signed out", async () => {
    const { queue, calls } = setup();
    queue.push(1, "album");
    calls[0].fail(401);
    await settle();
    await vi.advanceTimersByTimeAsync(60000);
    expect(calls).toHaveLength(1);
    expect(queue.has(1)).toBe(true);
  });

  it("knows which votes a slow list request may have missed", async () => {
    const { queue, calls } = setup();
    queue.push(1, "album");
    calls[0].ok();
    await settle();
    vi.advanceTimersByTime(10);
    const since = Date.now();
    queue.push(2, "share");
    calls[1].ok();
    await settle();
    queue.push(3, "reject");
    expect([...queue.newerThan(since)]).toEqual([[2, "share"], [3, "reject"]]);
  });

  it("says whether everything was saved", async () => {
    const { queue, calls } = setup();
    expect(await queue.flush()).toBe(true);
    queue.push(1, "album");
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
    queue.pushAll([1, 2, 3].map((id) => ({ id, choice: "album" as const })));
    expect(queue.state().pending).toBe(3);
    // Undone while the first is still on its way.
    queue.pushAll([1, 2, 3].map((id) => ({ id, choice: null })));
    expect(queue.state().pending).toBe(3);
    for (let i = 0; i < 4; i++) {
      calls[i].ok();
      await settle();
    }
    expect(sent()).toEqual([[1, "album"], [1, null], [2, null], [3, null]]);
    expect(queue.state().pending).toBe(0);
  });

  it("follows votes made in another tab and doesn't send them twice", async () => {
    const here = setup();
    const there = setup();
    const other = vi.fn();
    here.queue.onOther = other;
    there.queue.push(4, "share");
    const key = "trip-sorter:vote:1:4";
    here.queue.otherTab(key, localStorage.getItem(key));
    expect(other).toHaveBeenCalledWith(4, "share");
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
    queue.push(1, "album");
    expect(queue.state().pending).toBe(1);
    calls[0].ok();
    await settle();
    expect(queue.state().pending).toBe(0);
    blocked.mockRestore();
  });

  describe("several at once", () => {
    function many() {
      const calls: { ids: number[]; ok: (votes?: Record<string, Votes>) => void; fail: (status?: number) => void }[] = [];
      const single = vi.fn(async (_: number, choice: Choice | null): Promise<Votes> => (choice ? { 1: choice } : {}));
      const queue = new VoteQueue({
        person: 1,
        storage: deviceStorage(),
        wait: () => 1000,
        send: single,
        sendMany: (votes) =>
          new Promise((resolve, reject) => {
            const all: Record<string, Votes> = {};
            for (const v of votes) all[v.id] = v.choice ? { 1: v.choice } : {};
            calls.push({ ids: votes.map((v) => v.id), ok: (answer = all) => resolve(answer), fail: (status = 0) => reject(new ApiError(status, "No")) });
          }),
      });
      return { queue, calls, single };
    }
    const votes = (n: number) => Array.from({ length: n }, (_, i) => ({ id: i + 1, choice: "album" as const }));

    it("goes in groups of 200, and a newer vote still wins", async () => {
      const { queue, calls, single } = many();
      queue.pushAll(votes(250));
      expect(calls[0].ids).toHaveLength(200);
      queue.push(1, "reject");
      calls[0].ok();
      await settle();
      expect(queue.state().pending).toBe(51);
      expect(calls[1].ids).toContain(1);
      calls[1].ok();
      await settle();
      expect(stored()).toBe(0);
      expect(single).not.toHaveBeenCalled();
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
      const { queue, calls, single } = many();
      queue.pushAll(votes(3));
      calls[0].fail(500);
      await vi.advanceTimersByTimeAsync(1000);
      expect(single).toHaveBeenCalledTimes(3);
      expect(queue.state()).toEqual({ pending: 0, failing: false });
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
});
