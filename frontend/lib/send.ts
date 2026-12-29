import { ApiError, NOT_RUNNING, UNREACHABLE, type Lost } from "./api";
import { sum } from "./sum";

/** What the Mac knows about a file. `have` is how much of it arrived, which is where to go on. */
export type Known = { have: number; state: "" | "added" | "there" | "problem"; problem?: string; lost?: (keyof Lost)[] };
type Offer = { id: string; name: string; size: number; modified: number };
export type Link = {
  /** Says which files there are, and hears what the Mac has of each. */
  offer: (files: Offer[]) => Promise<{ trip: string; piece: number; files: Record<string, Known>; /** The owner stopped the import, so nothing new is taken. */ stopped?: boolean }>;
  /** Sends one piece. Returns how much the Mac has then. */
  put: (id: string, at: number, data: Uint8Array<ArrayBuffer>, total: string) => Promise<number>;
};

/** `gone` means the browser can't read it anymore, so it has to be chosen again. */
type State = "waiting" | "sending" | "sent" | "added" | "there" | "problem" | "gone";
type Row = { file: File; offer?: Offer; /** The sum of its first piece, which for most photos is all of it. */ first?: string; have: number; state: State; problem: string; lost: (keyof Lost)[] };
export type Progress = {
  files: number;
  bytes: number;
  /** Bytes the Mac has. */ done: number;
  /** Files the Mac has, in the trip or about to be. */ arrived: number;
  added: number;
  there: number;
  gone: number;
  problems: { file: string; problem: string }[];
  lost: Lost;
  /** Nothing gets through now, but it keeps trying. */ stuck: boolean;
  /** The owner stopped the import. It goes on once they carry on with it. */ paused: boolean;
  /** It won't work again by itself, like after the link expired. */ refused: string;
  finished: boolean;
};

const LANES = 2;
const SLOWEST = 15000;
const EVERY = 2000;
const AT_ONCE = 200;
/** The Mac answers with this while the import is stopped, and how often to ask whether it still is. */
const STOPPED = 409;
const PAUSED = 5000;

/** A phone's connection to the Mac. It isn't signed in: the link it scanned lets it add to one trip. */
export function connect(trip: number, invite: string): Link {
  async function ask<T>(path: string, options: RequestInit): Promise<T> {
    let response: Response;
    try {
      response = await fetch(`/api/trips/${trip}/send${path}`, { ...options, cache: "no-store", signal: AbortSignal.timeout(60000), headers: { ...options.headers, "X-Invite": invite } });
    } catch {
      throw new ApiError(0, UNREACHABLE);
    }
    const data = await response.json().catch(() => null);
    if (response.ok && data) return data as T;
    throw new ApiError(response.status, data?.error ?? NOT_RUNNING);
  }
  return {
    offer: (files) => ask("", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ files }) }),
    put: async (id, at, data, total) => (await ask<{ have: number }>(`/${id}?at=${at}`, { method: "PUT", headers: { "Content-Type": "application/octet-stream", "X-Sum": total }, body: data })).have,
  };
}

/** Reading fails after the phone took a file back, and then nothing here can bring it back. */
class Unreadable extends Error {}

async function read(file: File, from: number, to: number) {
  try {
    return new Uint8Array(await file.slice(from, to).arrayBuffer());
  } catch {
    throw new Unreadable();
  }
}

/** Names a file by its size and the sums of its first and last pieces, so it's recognized after the browser was closed, whatever it's called. */
export async function nameOf(file: File, piece: number, first?: string) {
  first ??= await sum(await read(file, 0, piece));
  const last = file.size > piece ? await sum(await read(file, file.size - piece, file.size)) : first;
  return sum(new TextEncoder().encode(`${file.size} ${first} ${last}`));
}

/** Sends files to the Mac, a few at a time, and keeps going through lost connections and a locked screen. */
export class Sender {
  private rows: Row[] = [];
  private listeners = new Set<() => void>();
  private snapshot: Progress;
  private failures = 0;
  private refused = "";
  private paused = false;
  private lanes = 0;
  private asking = false;
  private waking: (() => void)[] = [];

  constructor(
    private link: Link,
    private piece: number,
    private wait = (ms: number) => new Promise<void>((done) => setTimeout(done, ms)),
  ) {
    this.snapshot = this.measure();
  }

  subscribe = (listener: () => void) => {
    this.listeners.add(listener);
    return () => void this.listeners.delete(listener);
  };

  state = () => this.snapshot;

  add(files: File[]) {
    // Choosing again brings back the ones the browser could no longer read.
    this.rows = this.rows.filter((r) => r.state !== "gone");
    this.rows.push(...files.map((file): Row => ({ file, have: 0, state: "waiting", problem: "", lost: [] })));
    this.tell();
    // Counted first, because a lane without anything to do ends at once.
    for (let free = LANES - this.lanes; free > 0; free--) {
      this.lanes++;
      void this.run();
    }
  }

  /** Someone came back to the page or the network did, so there's no need to wait any longer. */
  wake = () => {
    this.waking.splice(0).forEach((go) => go());
  };

  private async run() {
    for (let row; (row = !this.refused && this.rows.find((r) => r.state === "waiting"));) {
      row.state = "sending";
      try {
        await this.send(row);
      } catch (e) {
        if (e instanceof Unreadable) row.state = "gone";
        else if (e instanceof ApiError && e.status === 400) {
          row.state = "problem";
          row.problem = e.message;
          // The same answer to every file is about the link or the disk, not about this one.
          if (/expired|free/.test(e.message)) this.refused = e.message;
        } else {
          row.state = "waiting";
          if (e instanceof ApiError && e.status === STOPPED) this.paused = true;
          else this.failures++;
          this.tell();
          await Promise.race([this.wait(this.paused ? PAUSED : Math.min(SLOWEST, 500 * 2 ** this.failures)), new Promise<void>((go) => this.waking.push(go))]);
        }
      }
      this.tell();
    }
    this.lanes--;
    void this.follow();
  }

  private async send(row: Row) {
    const { file } = row;
    row.first ??= await sum(await read(file, 0, this.piece));
    row.offer ??= { id: await nameOf(file, this.piece, row.first), name: file.name, size: file.size, modified: file.lastModified };
    const { id } = row.offer;
    const { files, stopped } = await this.link.offer([row.offer]);
    if (stopped && !files[id]?.state) throw new ApiError(STOPPED, "");
    this.learn(row, files[id]);
    this.paused = !!stopped;
    this.arrived();
    if (row.state !== "sending") return;
    do {
      const data = await read(file, row.have, Math.min(file.size, row.have + this.piece));
      row.have = await this.link.put(id, row.have, data, row.have ? await sum(data) : row.first);
      this.arrived();
    } while (row.have < file.size);
    row.state = "sent";
  }

  private arrived() {
    this.failures = 0;
    this.tell();
  }

  private learn(row: Row, known: Known) {
    row.have = known.have;
    if (known.state) row.state = known.state;
    if (known.state === "problem") row.problem = known.problem ?? "";
    row.lost = known.lost ?? [];
  }

  /** Asks what became of what was sent, until all of it is in the trip. */
  private async follow() {
    if (this.asking) return;
    this.asking = true;
    for (let sent; (sent = this.rows.filter((r) => r.state === "sent").slice(0, AT_ONCE)).length && !this.refused;) {
      await Promise.race([this.wait(EVERY), new Promise<void>((go) => this.waking.push(go))]);
      try {
        const { files, stopped } = await this.link.offer(sent.map((r) => r.offer!));
        this.paused = !!stopped;
        for (const row of sent) {
          const known = files[row.offer!.id];
          this.learn(row, known);
          // It arrived damaged, so it goes again.
          if (!known.state && known.have < row.file.size) row.state = "waiting";
        }
        this.arrived();
        if (this.rows.some((r) => r.state === "waiting")) this.add([]);
      } catch {
        this.failures++;
        this.tell();
      }
    }
    this.asking = false;
  }

  private measure(): Progress {
    const of = (...states: State[]) => this.rows.filter((r) => states.includes(r.state));
    const lost: Lost = {};
    for (const r of this.rows) for (const what of r.lost) lost[what] = (lost[what] ?? 0) + 1;
    return {
      files: this.rows.length,
      bytes: this.rows.reduce((n, r) => n + r.file.size, 0),
      done: this.rows.reduce((n, r) => n + Math.min(r.have, r.file.size), 0),
      arrived: of("sent", "added", "there").length,
      added: of("added").length,
      there: of("there").length,
      gone: of("gone").length,
      problems: of("problem").map((r) => ({ file: r.file.name, problem: r.problem })),
      lost,
      stuck: this.failures > 1,
      paused: this.paused,
      refused: this.refused,
      finished: this.rows.length > 0 && !of("waiting", "sending", "sent").length,
    };
  }

  private tell() {
    this.snapshot = this.measure();
    this.listeners.forEach((listener) => listener());
  }
}
