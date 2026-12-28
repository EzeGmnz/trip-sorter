import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError, type Choice, type Votes } from "@/lib/api";
import { deviceStorage, VoteQueue } from "@/lib/votes";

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
  localStorage.clear();
});
afterEach(() => vi.useRealTimers());

describe("vote queue", () => {
  it("keeps a vote until the Mac confirms it", async () => {
    const { queue, calls } = setup();
    const saved = vi.fn();
    queue.onSaved = saved;
    queue.push(7, "album");
    expect(queue.state()).toEqual({ pending: 1, failing: false });
    expect(localStorage.length).toBe(1);
    calls[0].ok();
    await settle();
    expect(queue.state()).toEqual({ pending: 0, failing: false });
    expect(localStorage.length).toBe(0);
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

  it("still works when the browser blocks storage", async () => {
    const blocked = vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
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
});
