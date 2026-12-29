import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { Store } from "@/lib/store";

/** A Mac that answers when it's told to, in any order. */
function slowly() {
  const asked: { answer: (value: string) => void; fail: (e: Error) => void }[] = [];
  const store = new Store<string>(() => new Promise((answer, fail) => asked.push({ answer, fail })));
  const seen: unknown[] = [];
  store.subscribe(() => seen.push(store.state().data));
  return { store, asked, seen };
}

beforeEach(() => void vi.useFakeTimers());
afterEach(() => void vi.useRealTimers());

it("an answer that comes late never replaces a newer one, whether it's good or not", async () => {
  const { store, asked, seen } = slowly();
  const all = [store.load(), store.load(), store.load()];
  asked[1].fail(new Error("Not running"));
  asked[2].answer("new");
  asked[0].answer("old");
  await Promise.all(all);
  expect([store.state(), seen]).toEqual([{ data: "new" }, ["new"]]);
});

it("what's on screen stays when the Mac doesn't answer, and the error goes once it does", async () => {
  const { store, asked } = slowly();
  store.set({ data: "photos" });
  const failed = store.load();
  asked[0].fail(new Error("Not running"));
  await failed;
  expect(store.state()).toEqual({ data: "photos", error: new Error("Not running") });
  const again = store.load();
  // The very same, so only the error is new.
  asked[1].answer("photos");
  await again;
  expect(store.state()).toEqual({ data: "photos" });
});

it("asks once for everyone who wants it at the same time, and again after a while", async () => {
  const { store, asked, seen } = slowly();
  const all = [store.refresh(), store.refresh()];
  expect(asked).toHaveLength(1);
  asked[0].answer("photos");
  await Promise.all(all);
  await store.refresh();
  expect(asked).toHaveLength(1);
  vi.advanceTimersByTime(2000);
  void store.refresh();
  expect(asked).toHaveLength(2);
  expect(seen).toEqual(["photos"]);
});

it("a change shows at once, but not before there's something to change", () => {
  const { store, seen } = slowly();
  store.update((s) => `${s}!`);
  store.set({ data: "a" });
  store.update((s) => `${s}!`);
  store.update((s) => s);
  expect(seen).toEqual(["a", "a!"]);
});
