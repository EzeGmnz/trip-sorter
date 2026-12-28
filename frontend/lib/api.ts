export type Choice = "share" | "album" | "maybe" | "reject";
export type Votes = Record<string, Choice>;
export type Box = [number, number, number, number];

export type Person = { id: number; name: string; role: "owner" | "voter" };
export type PersonRow = Person & { devices: number };

export type Item = {
  id: number;
  kind: "photo" | "video";
  file: string;
  taken: string | null;
  w: number;
  h: number;
  v: number;
  group: number | null;
  soft: boolean;
  sharp: number | null;
  faces: number;
  face: Box | null;
  /** The app worked out the rotation, because the camera didn't record one. */
  guessed: boolean;
  /** Guessed, and not surely enough to skip a look. */
  unsure: boolean;
  seconds: number | null;
  error: string;
  state: "active" | "rejected";
  place: boolean;
  source: number;
  votes: Votes;
  /** The rotation, as cameras number it. */
  o: number;
  /** A Live Photo, so one of its frames can stand for it. */
  live: boolean;
  /** Seconds into its clip, when a frame was picked over the photo itself. */
  frame: number | null;
  /** The choice, rotation and frame the folders were made from. Nothing if the trip isn't finished or it isn't known. */
  made: [Choice | "", number, number | null] | null;
};

/** What turning a photo or picking a frame can change. */
export type Turned = Pick<Item, "id" | "v" | "w" | "h" | "o" | "face" | "faces" | "soft" | "guessed" | "unsure" | "frame">;
/** A Live Photo's frames, by their seconds into the clip. */
export type Frames = { at: number[]; size: [number, number]; main: [number, number]; frame: number | null };

/** What it takes to undo settling a set of similar shots. Only the Mac reads it. */
export type SetUndo = { votes: Record<string, [Choice, Choice | null]>; resolved: boolean };

export type MediaList = { media: Item[]; groups: Record<string, boolean>; me: number };
export type Problem = { file: string; problem: string };

export type JobResult = {
  added?: number;
  duplicates?: number;
  problems?: Problem[];
  analyzed?: number;
  unreadable?: number;
  live?: number;
  album?: number;
  share?: number;
  rejected?: number;
  check_crop?: number;
  in_google?: string[];
  folder?: string;
  ids?: number[];
  skipped?: number;
  bytes?: number;
  token?: string;
  deleted?: number;
  trashed?: number;
  album_url?: string;
  uploaded?: number;
  already?: number;
  removed?: number;
  count?: number;
};

export type Job = {
  id: number;
  kind: "import" | "analyze" | "finish" | "upload" | "check" | "erase";
  state: "queued" | "running" | "done" | "failed";
  done: number;
  total: number;
  message: string;
  error: string;
  result: JobResult;
};

export type SourceKind = "folder" | "card" | "camera" | "takeout" | "google";
export type Source = { id: number; kind: SourceKind; label: string; managed: boolean; count: number; problems: Problem[] };
export type TripRow = { id: number; name: string; total: number; cover: number | null; cover_v: number; finished: boolean };
export type Trip = { id: number; name: string; finished: boolean; album_url: string; album_verified: boolean; /** Photos and videos that can be sorted by now. */ ready: number; jobs: Job[]; people: Person[]; sources: Source[] };
export type Device = { kind: "card" | "camera"; id: string; name: string };

export type Space = {
  originals: number;
  rejects: number;
  album: number;
  album_files: number;
  share: number;
  previews: number;
  linked: number;
  free: number;
  disk: number;
  /** Rejects that would go to the Trash. */
  rejected_count: number;
  rejected_size: number;
  removable: number;
  album_verified: boolean;
};

export type Google = { configured: boolean; connected: boolean; account: string };

export const UNREACHABLE = "Can't reach your Mac. Check that it's awake and on the same Wi-Fi.";
export const NOT_RUNNING = "Something went wrong on your Mac. Check that Trip Sorter is running there, then try again.";

export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
  ) {
    super(message);
  }
}

export const messageOf = (e: unknown) => (e instanceof ApiError ? e.message : NOT_RUNNING);

export async function api<T>(path: string, body?: object, options: { method?: string; timeout?: number } = {}): Promise<T> {
  const method = options.method ?? (body ? "POST" : "GET");
  let response: Response;
  try {
    response = await fetch(`/api/${path}`, {
      method,
      headers: method === "GET" ? undefined : { "Content-Type": "application/json" },
      body: method === "GET" ? undefined : JSON.stringify(body ?? {}),
      cache: "no-store",
      signal: options.timeout ? AbortSignal.timeout(options.timeout) : undefined,
    });
  } catch {
    throw new ApiError(0, UNREACHABLE);
  }
  if (response.status === 401 && window.location.pathname !== "/pair") {
    // A full load also clears everything the previous person had on screen.
    window.location.replace("/pair");
  }
  const data = await response.json().catch(() => null);
  if (response.ok && data) return data as T;
  throw new ApiError(response.status, data?.error ?? NOT_RUNNING);
}

type FileName = "thumb" | "view" | "full" | "still" | "play" | `moment-${number}` | `frame${0 | 1 | 2 | 3 | 4 | 5}`;
export const fileUrl = (item: { id: number; v: number }, name: FileName) => `/files/${item.id}/${name}?v=${item.v}`;
