import { createHash, randomBytes } from "node:crypto";
import { describe, expect, it, vi } from "vitest";
import { ApiError } from "@/lib/api";
import { lostLines } from "@/lib/lost";
import { nameOf, Sender, type Known, type Link } from "@/lib/send";
import { sha256, sum } from "@/lib/sum";

const PIECE = 1000;
const real = (data: Uint8Array) => createHash("sha256").update(data).digest("hex");
const file = (name: string, size: number) => new File([randomBytes(size)], name, { lastModified: 5 });

/** Keeps what arrives, the way the Mac does. */
class Mac implements Link {
  got = new Map<string, Uint8Array[]>();
  about = new Map<string, Partial<Known>>();
  sizes = new Map<string, number>();
  trouble: (Error | undefined)[] = [];
  puts: number[] = [];
  private fail() {
    const e = this.trouble.shift();
    if (e) throw e;
  }
  have = (id: string) => (this.got.get(id) ?? []).reduce((n, d) => n + d.length, 0);
  offer: Link["offer"] = async (files) => {
    this.fail();
    const known = files.map(({ id, size }): [string, Known] => {
      this.sizes.set(id, size);
      const whole = this.got.has(id) && this.have(id) === size;
      return [id, { have: this.have(id), state: whole ? "added" : "", ...this.about.get(id) }];
    });
    return { trip: "Test", piece: PIECE, files: Object.fromEntries(known) };
  };
  put: Link["put"] = async (id, at, data, total) => {
    this.fail();
    this.puts.push(at);
    expect(total).toBe(real(data));
    if (at === this.have(id)) this.got.set(id, [...(this.got.get(id) ?? []), data]);
    return this.have(id);
  };
  whole = (id: string) => Buffer.concat(this.got.get(id) ?? []);
}

async function send(mac: Mac, files: File[], waits: number[] = []) {
  const sender = new Sender(mac, PIECE, async (ms) => void waits.push(ms));
  sender.add(files);
  await vi.waitFor(() => expect(sender.state().finished || sender.state().refused).toBeTruthy());
  return sender;
}

describe("sums", () => {
  it("match the usual ones, with or without the browser's help", async () => {
    for (const size of [0, 1, 55, 56, 63, 64, 65, 119, 120, 1000, 70000]) {
      const data = new Uint8Array(randomBytes(size));
      expect(Buffer.from(sha256(data)).toString("hex"), `${size}`).toBe(real(data));
      expect(await sum(data)).toBe(real(data));
    }
  });

  it("name a file by its contents, the way the Mac does", async () => {
    const data = randomBytes(2500);
    const id = real(Buffer.from(`2500 ${real(data.subarray(0, 1000))} ${real(data.subarray(1500))}`));
    expect(await nameOf(new File([data], "a.jpg"), PIECE)).toBe(id);
    expect(await nameOf(new File([data], "renamed.jpg", { lastModified: 9 }), PIECE)).toBe(id);
  });
});

describe("sending", () => {
  it("sends many files whole, in pieces", async () => {
    const mac = new Mac();
    const files = [0, 1, 999, 1000, 1001, 5300].map((size, i) => file(`${i}.jpg`, size));
    const { files: total, added, bytes, done, problems } = (await send(mac, files)).state();
    expect({ total, added, bytes, done, problems }).toEqual({ total: 6, added: 6, bytes: 8301, done: 8301, problems: [] });
    for (const f of files) expect(mac.whole(await nameOf(f, PIECE)).equals(Buffer.from(await f.arrayBuffer()))).toBe(true);
  });

  it("goes on where it stopped when the connection drops", async () => {
    const mac = new Mac();
    const off = new ApiError(0, "away");
    mac.trouble = [undefined, undefined, undefined, off, off, new ApiError(502, "restarting")];
    const waits: number[] = [];
    const f = file("a.mov", 5300);
    expect((await send(mac, [f], waits)).state().added).toBe(1);
    expect(mac.puts).toEqual([0, 1000, 2000, 3000, 4000, 5000]);
    expect(waits.slice(0, 3)).toEqual([1000, 2000, 4000]);
  });

  it("only sends what's missing when the same file is chosen again", async () => {
    const mac = new Mac();
    const f = file("a.mov", 5300);
    mac.got.set(await nameOf(f, PIECE), [new Uint8Array(await f.slice(0, 3000).arrayBuffer())]);
    await send(mac, [f]);
    expect(mac.puts).toEqual([3000, 4000, 5000]);
  });

  it("sends just one, which leaves a lane with nothing to do", async () => {
    expect((await send(new Mac(), [file("a.jpg", 10)])).state().added).toBe(1);
  });

  it("skips what the trip has, and says what was lost", async () => {
    const mac = new Mac();
    const [a, b] = [file("a.jpg", 10), file("b.jpg", 20)];
    mac.about.set(await nameOf(a, PIECE), { have: 10, state: "there" });
    mac.about.set(await nameOf(b, PIECE), { lost: ["clip", "place"] });
    const { there, added, lost } = (await send(mac, [a, b])).state();
    expect({ there, added, lost }).toEqual({ there: 1, added: 1, lost: { clip: 1, place: 1 } });
    expect(mac.puts).toEqual([0]);
  });

  it("sends one again that arrived damaged", async () => {
    const mac = new Mac();
    const f = file("a.jpg", 1500);
    const id = await nameOf(f, PIECE);
    const offer = mac.offer;
    let asked = 0;
    mac.offer = async (files) => {
      if (++asked === 2) mac.got.delete(id);
      return offer(files);
    };
    expect((await send(mac, [f])).state().added).toBe(1);
    expect(mac.puts).toEqual([0, 1000, 0, 1000]);
  });

  it("asks for files the phone took back, and forgets them once they're chosen again", async () => {
    const mac = new Mac();
    const f = file("a.jpg", 10);
    const lost = file("a.jpg", 10);
    lost.slice = () => ({ arrayBuffer: () => Promise.reject(new DOMException("", "NotReadableError")) }) as unknown as Blob;
    const sender = await send(mac, [lost]);
    expect(sender.state().gone).toBe(1);
    sender.add([f]);
    await vi.waitFor(() => expect(sender.state()).toMatchObject({ finished: true, gone: 0, files: 1, added: 1 }));
  });

  it("waits while the owner has stopped the import, then goes on where it was", async () => {
    const mac = new Mac();
    const f = file("a.mov", 5300);
    const offer = mac.offer;
    const put = mac.put;
    let stopped = false;
    let asked = 0;
    mac.put = async (...args) => {
      if (mac.puts.length === 2 && !asked) stopped = true;
      if (stopped) throw new ApiError(409, "The import was stopped");
      return put(...args);
    };
    mac.offer = async (files) => {
      if (stopped && ++asked === 3) stopped = false;
      return { ...(await offer(files)), stopped };
    };
    const seen: boolean[] = [];
    const sender = new Sender(mac, PIECE, async () => void seen.push(sender.state().paused));
    sender.add([f]);
    await vi.waitFor(() => expect(sender.state()).toMatchObject({ finished: true, added: 1, paused: false, stuck: false, problems: [] }));
    expect(seen.filter(Boolean).length).toBe(3);
    expect(mac.puts).toEqual([0, 1000, 2000, 3000, 4000, 5000]);
  });

  it("stops when the link expired, but not for one bad file", async () => {
    const mac = new Mac();
    mac.trouble = [new ApiError(400, "That file can't be read")];
    const one = (await send(mac, [file("a.jpg", 10), file("b.jpg", 10)])).state();
    expect([one.added, one.problems.length, one.refused]).toEqual([1, 1, ""]);
    mac.trouble = Array(9).fill(new ApiError(400, "This link has expired. Scan the code on the Mac again."));
    expect((await send(mac, [file("c.jpg", 10)])).state().refused).toContain("expired");
  });
});

it("says what was lost in words", () => {
  expect(lostLines({})).toEqual([]);
  expect(lostLines({ clip: 1, place: 2, format: 1 })).toEqual([
    "1 Live Photo arrived without its video.",
    "2 photos don't say where they were taken.",
    "1 photo arrived as JPEG. If the iPhone takes HEIC, that's a converted copy.",
  ]);
});
