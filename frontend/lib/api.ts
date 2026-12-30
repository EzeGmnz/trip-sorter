import type { Tone } from "./tone";
import type { Trim } from "./trim";
import type { Color } from "./color";
import type { ClockHint } from "./clock";
import { AWAY, forget, fromPhone, isAway, leaving, lost, taken } from "./taken";

export type Choice = "share" | "album" | "maybe" | "reject";
export type Votes = Record<string, Choice>;
export type Box = [number, number, number, number];

/** One decision for a photo. `tag` names it, so a change can say which one it replaces. */
export type Decided = { choice: Choice; by: number; tag: string };
/** Everyone reviews everything and the owner decides, or the deck is split and the first decision stands. */
export type Mode = "everyone" | "split";
/** What the Mac answers for a choice. `kept` means an earlier decision stood. */
export type SavedVote = { votes: Votes; /** What this person's own vote is called now. */ mine: string; split?: { decided: Decided | null; stuck: boolean; kept: boolean }; /** A later choice of their own, from another device, stood. */ newer?: boolean };

export type Person = { id: number; name: string; role: "owner" | "voter" | "assistant" };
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
  /** Away means that only a drive has the original. */ state: "active" | "rejected" | "away";
  place: boolean;
  source: number;
  /** The part of the trip it belongs to, once that has a name. */
  part: number | null;
  /** People the owner named who are in it. */
  who: number[];
  /** Collections it's in. */
  in: number[];
  votes: Votes;
  /** Names this person's own vote, so a phone that was away can say which one it knew. */
  mine: string;
  /** In a split deck only: the decision everyone shares, or null while there isn't one. */
  decided?: Decided | null;
  /** In a split deck only: two people weren't sure, so it waits for the owner. */
  stuck?: boolean;
  /** Someone else kept it in a split deck, so it can't go to the Trash until the owner says no again. Only the owner knows. */
  rescued?: boolean;
  /** The rotation, as cameras number it. */
  o: number;
  /** A Live Photo, so one of its frames can stand for it. */
  live: boolean;
  /** Seconds into its clip, when a frame was picked over the photo itself. */
  frame: number | null;
  /** What color it is. Nothing while that isn't known. */
  color: Color | null;
  /** The look its copies get. Only the owner knows. */
  look: ItemLook | null;
  /** The kind of log a video is in, or nothing. */
  log: string;
  /** How many seconds later it was taken than its camera says, because the owner put the clock right. `taken` has that already. */
  shift: number;
  /** The choice, rotation, frame, look and `shift` the folders were made from. Nothing if the trip isn't finished or it isn't known. */
  made: [Choice | "", number, number | null, string, number?] | null;
};

/** What a look is made for. Nothing until the owner says, when its file doesn't. */
/** The last two are Lightroom presets, which Photoshop puts on. `adobelens` also corrects the lens. */
export type Takes = "" | "rec709" | "srgb" | "applelog" | "other" | "adobe" | "adobelens";
/** What Photoshop made of a photo: whether a person was found, or null if the preset doesn't ask, and whether the photo stayed as it was for lack of one. */
export type Developed = { person: boolean | null; plain: boolean };
/** `key` changes with the file, `said` are the words in it about what it's made for, and `trips` and `photos` how many were given it. */
export type Look = { id: number; key: string; name: string; file: string; takes: Takes; said: string; size: string; trips: number; photos: number };
export type Looks = { looks: Look[]; /** On the Mac, not loaded yet. */ nearby: { path: string; file: string; folder: string }[]; problems: Problem[]; added: number | null };
export type PickedLook = { id: number | null; strength: number };
/** `own` was picked for this one, whatever the trip has. `key` is what the look does to its copies, or nothing when they get none. */
export type ItemLook = PickedLook & { own: boolean; /** What its copies get, with the look, the crop and the light. Empty when they're as it was taken. */ key: string; tone: Tone | null; trim: Trim | null };

/** What turning a photo or picking a frame can change. */
export type Turned = Pick<Item, "id" | "v" | "w" | "h" | "o" | "face" | "faces" | "soft" | "guessed" | "unsure" | "frame" | "color">;
/** A Live Photo's frames, by their seconds into the clip. */
export type Frames = { at: number[]; size: [number, number]; main: [number, number]; frame: number | null };

/** What it takes to undo settling a set of similar shots. Only the Mac reads it. */
export type SetUndo = { votes: Record<string, [Choice, Choice | null]>; tags: Record<string, string | null>; made?: Record<string, string>; resolved: boolean };

export type MediaList = { media: Item[]; groups: Record<string, boolean>; me: number; mode: Mode; revision: number };
/** What changed since a revision. `full` means the whole list has to be loaded again. `others` are photos someone else is on. */
export type Changes = { revision: number; full?: boolean; media?: Item[]; gone?: number[]; groups?: Record<string, boolean>; others?: number[] };
/** A file that something went wrong with, or that was left out on purpose when `left`. A long list ends in a line that stands for `more` files. */
export type Problem = { file: string; problem: string; left?: boolean; more?: number };

export type JobResult = {
  added?: number;
  duplicates?: number;
  /** Photos whose copy was gone from the Mac and is back. */ restored?: number;
  /** Files that came later than the photo they belong to, like a RAW's JPEG. */ attached?: number;
  /** Rejects that went to the Trash before, so they weren't added again. */ rejected_before?: number;
  /** Photos that were offered and that only a drive has. */ on_drive?: { count: number; name: string };
  /** From Google Photos: how many look like a photo that was here already, and Live Photos without their video. */ google?: { alike: number; still: number };
  problems?: Problem[];
  /** Folders with originals that can go to the Trash. */ places?: { folder: string; synced: string; files: number; size: number }[];
  analyzed?: number;
  unreadable?: number;
  live?: number;
  album?: number;
  share?: number;
  rejected?: number;
  check_crop?: number;
  in_google?: string[];
  /** Photos whose preset works around a person, and nobody was found. */ nobody?: string[];
  folder?: string;
  ids?: number[];
  skipped?: number;
  bytes?: number;
  token?: string;
  deleted?: number;
  album_url?: string;
  uploaded?: number;
  already?: number;
  removed?: number;
  count?: number;
  /** Videos that Google received but can't play yet, so the album isn't confirmed. */ processing?: number;
  /** Title pictures that went with the photos. They're never part of the other numbers. */
  titles?: number;
  /** What a phone left out of the photos it handed over. */ lost?: Lost;
  /** The phone keeps some originals only in iCloud. */ icloud?: boolean;
  /** Nothing could be seen on it at all. */ empty?: boolean;
  /** The phone whose import was stopped, and how many files it sent that aren't in the trip. */ phone?: string;
  waiting?: number;
  /** Files copied to a drive this time, moved to the Trash, or copied back. */ copied?: number;
  back?: number;
  files?: number;
  /** In Google Drive: which folder, how many photos go or went, how many of the files are shared, and how many photos aren't on the Mac anymore. */ source?: number;
  photos?: number;
  shared?: number;
  last?: number;
  /** How many finished files there should be. */ total?: number;
};
/** A folder in Google Drive that a trip came from, and what the app did there. */
export type DriveFolder = {
  id: number;
  label: string;
  url: string;
  /** Photos that were turned down and may still be there. */ rejected: number;
  /** The same, but the Mac doesn't have them anymore. */ gone: number;
  trash: { photos: number; files: number; since: string | null };
  finished: { files: number; url: string; name: string } | null;
};
/** `open` is how many photos were on their way to the trash there when something interrupted it. */
export type TidyDrive = { configured: boolean; connected: boolean; account: string; folders: DriveFolder[]; open: number; album: number };
/** How many photos may be converted copies, are Live Photos without their video, and don't say where they were taken. */
export type Lost = { format?: number; clip?: number; place?: number };

export type Job = {
  id: number;
  kind: "import" | "analyze" | "finish" | "upload" | "check" | "erase" | "faces" | "things" | "parts" | "land" | "journey" | "archive" | "archive-check" | "remove-check" | "remove" | "bring-back" | "drive-check" | "drive-trash" | "drive-settle" | "drive-back" | "drive-add";
  /** Stopping lasts until the Mac notices. Stopped is how it ended, because the owner asked. */
  state: "queued" | "running" | "done" | "failed" | "stopping" | "stopped";
  done: number;
  total: number;
  message: string;
  error: string;
  result: JobResult;
};

/** How they went to a place, if the owner said so. */
export type Way = "" | "walk" | "bike" | "car" | "bus" | "train" | "boat" | "plane";
/** How exact the spots in a journey are: in a square of about 1 km, all in the middle of their place, or as they are. */
export type Near = "near" | "place" | "exact";
export type JourneyFile = "page" | "tall" | "wide";
export type JourneyPlace = {
  id: number;
  name: string;
  when: string;
  out: boolean;
  /** Somebody knows where it was. Without that it can't be on the map. */ placed: boolean;
  by_hand: boolean;
  how: Way;
  /** The journey starts here, so nobody went to it. */ first: boolean;
  photos: { id: number; v: number; color: Color | null; out: boolean; /** One of the few that open above the place. */ large: boolean }[];
};
export type MadeFile = { what: JourneyFile; name: string; size: number; seconds: number | null; at: string; key: string; edited: boolean; changed: boolean };
export type Journey = {
  /** The owner agreed to get the map. */ land: boolean;
  /** How many squares of the map aren't here yet. */ missing: number;
  near: Near;
  places: JourneyPlace[];
  left: { photos: number; loose: number; lost: number; nowhere: { id: number; name: string; count: number }[] };
  seconds: number | null;
  /** This computer can make the video. */ video: boolean;
  made: MadeFile[];
  job: (Pick<Job, "id" | "state" | "done" | "total" | "message" | "error"> & { kind: "land" | "journey"; what: JourneyFile | null }) | null;
};
/** A town and where it is, as shares of the world's width and height on a web map. */
export type Town = { name: string; country: string; /** A larger town, to tell places with the same name apart. */ near: string; at: [number, number] };

export type SourceKind = "folder" | "card" | "camera" | "takeout" | "google" | "dropbox" | "drive" | "phone" | "airdrop";
/** Several files can come from one message, which is seen as a whole. */
export type Notice = { id: number; file: string; problem: string };
export type Source = { id: number; kind: SourceKind; label: string; managed: boolean; count: number; problems: Problem[]; /** There may be more to import from it. */ again?: boolean };
/** A service someone signs in to. `callback` is the address to give it when setting it up. */
export type Account = { configured: boolean; connected: boolean; name: string; callback: string };
/** Somewhere photos can come from here. */
export type Place = { kind: SourceKind; name: string; account?: Account };
/** How far the owner is with choosing in Google's own page. `every` is how many seconds Google wants between questions. */
export type Picking = { page: string; session: string; picked: boolean; every: number } | { /** Google stopped waiting. */ over: true };
export type Folder = { folders: { id: string; name: string }[]; /** Directly in it. */ photos: number; /** It only shows what's in it, so it can't be imported as a whole. */ whole?: false; /** Where a link that was pasted leads. */ id?: string; name?: string };
/** What AirDrop brought together that isn't in a trip yet. */
export type Delivery = { from: number; to: number; at: string; count: number };
/** Zips from Google Photos' website that aren't in the trip yet, and the first and last day the trip has. */
export type Downloads = { folder: string; days: string[]; found: { path: string; name: string; count: number; size: number; at: string }[] };
export type AirDrop = { folder: string; deliveries: Delivery[] };
export type TripRow = { id: number; name: string; total: number; /** How many this person still has to look at. */ left: number; cover: Turned | null; finished: boolean; /** The album is confirmed in Google Photos. */ uploaded: boolean };
export type Trip = {
  id: number;
  name: string;
  mode: Mode;
  finished: boolean;
  /** The color of its cover, for every page of the trip. */ color: Color | null;
  album_url: string;
  album_verified: boolean;
  /** Photos and videos that can be sorted by now. */ ready: number;
  /** What the owner has to hear and hasn't yet. */ notices: Notice[];
  /** Other trips with the same folder on the Mac, which an earlier version allowed. Nothing in it is moved or removed. */ shares_folder: string[];
  jobs: Job[];
  people: Person[];
  /** People found in the photos, not users of the app. */ who: Named[];
  /** Places and activities, in the order they were visited. */ parts: Named[];
  /** What the owner put together under a name, like "Portugal tiles". */ collections: Named[];
  /** The parts changed since their albums were last uploaded. */ parts_changed: boolean;
  /** A camera whose clock looks wrong. Only the owner knows. */ clock: ClockHint | null;
  /** Only the owner knows. */ look: PickedLook | null;
  /** What's in Share was arranged another way since the folders were made. Only the owner knows. */ share_changed?: boolean;
  sources: Source[];
};
export type Named = { id: number; name: string };
/** Someone found in the photos. Without a name it's only a suggestion. `faces` are a few to show. */
/** `maybe` is who a suggestion could be as well. Only the owner says whether it is. */
export type Found = Named & { media: number; faces: number[]; maybe: number | null };
export type WhoAnswer = { on: boolean; people: Found[]; left: number; job: Pick<Job, "state" | "done" | "total" | "error"> | null };
/** A place or an activity in the trip. Without a name it's only a suggestion. `photos` are a few to show. */
export type TripPart = Named & { count: number; days: string[]; from: string | null; to: string | null; album: string; /** What Apple calls where it was. */ near: string; /** Why these are together, by the way they were found. */ why: "" | "place" | "days" | "break" | "base" | "time"; photos: { id: number; v: number; color: Color | null }[] };
export type PartsAnswer = { on: boolean; parts: TripPart[]; /** Photos in none of them. */ left: number; /** Whether any photo says where it was taken. */ places: boolean; /** Cameras whose clock was off, by how many minutes behind. */ clocks: { camera: string; minutes: number }[]; job: Pick<Job, "state" | "error"> | null };
/** `section` gives it a place of its own in a divided album. */
export type Collected = Named & { count: number; section: boolean; album: string };
export type CollectionsAnswer = { collections: Collected[]; /** The one that was just made or changed. */ made: number | null };
/** Finding photos by what's in them. `left` photos weren't looked at yet, and `size` is what it downloads, in MB. */
export type SearchStatus = { on: boolean; left: number; size: number; job: Pick<Job, "state" | "done" | "total" | "message" | "error"> | null };
/** `ids` are all of the trip's photos, best first, and the first `likely` of them probably match. */
export type SearchAnswer = { on: boolean; ids: number[]; likely: number; left: number };
/** A spot on a map in pixels from its top left corner. `lent` of its photos borrowed their place from another. */
export type MapPin = { x: number; y: number; parts: number[]; count: number; lent: number };
/** A map the Mac drew. There's none when nothing says where it was. */
export type MapAnswer = {
  map: { key: string; w: number; h: number } | null;
  pins: MapPin[];
  /** Pins that didn't fit. */ outside?: number;
  /** Parts without any place. */ nowhere?: number[];
  /** Photos of one part with a place, a borrowed one and none. */ own?: number;
  lent?: number;
  none?: number;
  /** The owner hasn't asked to find parts, so Apple isn't asked for maps. */ off?: boolean;
  /** For one photo: how long before or after it the one that lent its place was taken. */ minutes?: number | null;
};
export type Device = { kind: "card" | "camera"; id: string; name: string; /** A phone that hasn't been unlocked or doesn't trust this Mac. */ locked?: boolean };

export type Space = {
  originals: number;
  rejects: number;
  album: number;
  /** Photos and videos only. */
  album_files: number;
  /** Title pictures the app made for a divided album. */
  titles: number;
  share: number;
  previews: number;
  linked: number;
  free: number;
  disk: number;
  /** Rejects that would go to the Trash. */
  rejected_count: number;
  rejected_size: number;
  /** Rejects that wait for the owner to say no too. */
  rejected_unconfirmed: number;
  removable: number;
  /** RAWs that an earlier version deleted from the card without the JPEG or sidecar next to them. Those may still be there. */
  leftovers: number;
  /** Files that may still have a hidden name on the card, because deleting them was interrupted. */
  card_hidden: string[];
  /** Why nothing on the camera can be freed although the album is confirmed, or nothing. */
  locked: string;
  /** Files on the camera that were added after the trip was finished, so they wait for the next upload. */
  later: number;
  /** Rejects in the Trash whose file is still on the camera. It stays there, because this Mac has no copy for sure. */
  only_there: number;
  /** Rejects that would stay on the camera if they went to the Trash now. */
  rejects_there: number;
  /** Rejected photos that are read where they are. `places` are folders on this Mac whose rejects may go to the Trash, with the service that syncs one, if any. */
  linked_rejects: { places: { folder: string; synced: string; files: number; size: number }[]; /** Photos, and the size of all their files. */ count: number; size: number; /** Stands for exactly these files. */ token: string; /** Those that can't, by why. */ stay: { why: string; count: number }[] };
  album_verified: boolean;
};

/** What finishing makes for Instagram. `says` is what's wrong with the length of a clip, and `changed` counts what would come out differently now. */
export type InstagramPlan = {
  hdr: boolean;
  photos: number;
  /** How many of what's Share go in each folder. */
  counts: { feed: number; reels: number; stories: number };
  feed: [number, number];
  story: [number, number];
  clips: { id: number; file: string; /** As it plays. */ seconds: number; size: [number, number]; hdr: boolean; can_hdr: boolean; /** Recorded fast enough for slow motion. */ fast: boolean; slow: boolean; /** How many files it is in Stories. */ stories: number; says: string[] }[];
  changed: number;
};

/** Where phones open the app over HTTPS, which taking a trip along needs. `old` means the certificate ends soon. */
export type Https = { address: string; until: string | null; /** This computer can make one. */ possible: boolean; old: boolean };
/** How many bytes it is to take a trip along. Videos come on top. */
export type TripSize = { photos: number; videos: number };

/** How the album is divided: not at all, by part of the trip or by day. */
export type Division = "" | "parts" | "days";
/** `made` is how the folders are divided now, if there are any. `changed` counts photos whose part changed since. */
export type Divisions = { by: Division; made: Division | null; changed: number } & Record<"parts" | "days", { folder: string; count: number }[]>;

/** A disk that's connected. `why` says why it can't be used, or nothing. `left` is what isn't there yet, `folder` where trips go on it, and `too_big` how many files its format can't have. */
export type ArchiveDrive = { id: string; name: string; free: number; why: string; folder: string; left: Record<"album" | "originals", number>; too_big: number };
/** A copy of the trip on a drive. `problems` are files that couldn't be copied, `damage` what the last check found. */
export type Archive = { id: number; drive: string; name: string; folder: string; connected: boolean; whole: boolean; files: number; originals: boolean; archived_at: string | null; checked_at: string | null; problems: Problem[]; damage: Problem[]; /** What only this drive has. */ away: { files: number; bytes: number; /** Files the owner can go on without, and their names. */ lost: number; without: Problem[]; /** Whether finishing waits for any of it. */ needed: boolean } };
export type Archives = {
  /** Why this isn't possible at all here, or nothing. */ cant: string;
  drives: ArchiveDrive[];
  archives: Archive[];
  sizes: Record<"album" | "originals", { files: number; bytes: number }>;
  /** Photos that aren't archived. `later` were chosen after the trip was finished. */ left_out: { unsure?: number; unsorted?: number; later?: number };
  /** Files that the app could still free from a camera or card. */ on_camera: number;
  /** Files in the trip's folders that the app doesn't know, so they're never copied. */ others: Problem[];
  /** The card or folder that photos only a drive has can come from instead. */ offered: { source: number; label: string } | null;
};

export type Google = { configured: boolean; connected: boolean; account: string };

export const UNREACHABLE = "Can't reach your Mac. Check that it's awake and on the same Wi-Fi.";
export const NOT_RUNNING = "Something went wrong on your Mac. Check that Trip Sorter is running there, then try again.";

const GONE = "That isn't here anymore.";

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
  const here = taken();
  const onItsOwn = async () => {
    const found = method === "GET" ? await fromPhone<T>(path) : undefined;
    if (found) return found;
    throw new ApiError(0, AWAY);
  };
  if (here && isAway()) return onItsOwn();
  // Only someone who took a trip along has something to go on with, so for anyone else waiting stays as it is.
  const signals = [...(options.timeout ? [AbortSignal.timeout(options.timeout)] : []), ...(here && method === "GET" ? [leaving()] : [])];
  let response: Response;
  try {
    response = await fetch(`/api/${path}`, {
      method,
      headers: method === "GET" ? undefined : { "Content-Type": "application/json" },
      body: method === "GET" ? undefined : JSON.stringify(body ?? {}),
      cache: "no-store",
      signal: signals.length > 1 ? AbortSignal.any(signals) : signals[0],
    });
  } catch {
    if (here && (await lost(path === "me"))) return onItsOwn();
    throw new ApiError(0, UNREACHABLE);
  }
  if (response.status === 401 && window.location.pathname !== "/pair") {
    // Signed out on the Mac, so nothing of a trip stays. Choices that wait do, for when this person is back.
    if (here) await forget();
    // A full load also clears everything the previous person had on screen.
    window.location.replace("/pair");
  }
  const data = await response.json().catch(() => null);
  if (response.ok && data) return data as T;
  throw new ApiError(response.status, data?.error ?? (response.status === 404 ? GONE : NOT_RUNNING));
}

type FileName = "thumb" | "view" | "phone" | "full" | "still" | "play" | "hdr" | "download" | `moment-${number}` | `spot-${number}-${number}` | `frame${0 | 1 | 2 | 3 | 4 | 5}`;
export const fileUrl = (item: { id: number; v: number }, name: FileName) => `/files/${item.id}/${name}?v=${item.v}`;
