export function formatSize(bytes: number) {
  if (bytes >= 1e9) return `${(bytes / 1e9).toFixed(bytes >= 1e11 ? 0 : 1)} GB`;
  if (bytes >= 1e6) return bytes >= 999.5e6 ? "1.0 GB" : `${Math.round(bytes / 1e6)} MB`;
  return bytes > 0 ? "Under 1 MB" : "0 MB";
}

export const cleanCode = (text: string) =>
  text
    .toUpperCase()
    .replace(/[^A-Z0-9]/g, "")
    .slice(0, 8);

export const showCode = (code: string) => `${code.slice(0, 4)} ${code.slice(4)}`;

export const number = (n: number) => n.toLocaleString("en-US");

export const count = (n: number, one: string, many = `${one}s`) => `${number(n)} ${n === 1 ? one : many}`;

export const duration = (seconds: number) => `${Math.floor(Math.round(seconds) / 60)}:${String(Math.round(seconds) % 60).padStart(2, "0")}`;

// Photo times have no zone, so they're shown exactly as the camera recorded them.
export const dayName = (day: string) =>
  day ? new Date(`${day}T12:00:00`).toLocaleDateString("en-GB", { weekday: "long", day: "numeric", month: "long", year: "numeric" }) : "No date";

export const shortDay = (day: string, weekday = false) =>
  day ? new Date(`${day}T12:00:00`).toLocaleDateString("en-GB", { day: "numeric", month: "short", ...(weekday && { weekday: "short" }) }).replace(",", "") : "No date";

export const inWords = (words: string[]) => (words.length > 1 ? `${words.slice(0, -1).join(", ")} and ${words.at(-1)}` : (words[0] ?? ""));

/** Days as people say them: "1 to 3 May", "1 and 4 May", or how many there were when that gets long. */
export function daysInShort(days: string[]): string {
  if (days.length < 2) return days.length ? shortDay(days[0], true) : "No date";
  const [first, last] = [days[0], days.at(-1)!];
  const month = first.slice(0, 7) === last.slice(0, 7);
  const start = month ? String(Number(first.slice(8))) : shortDay(first);
  if ((Date.parse(last) - Date.parse(first)) / 864e5 === days.length - 1 && days.length > 2) return `${start} to ${shortDay(last)}`;
  if (days.length > 3) return `${days.length} days, ${start} to ${shortDay(last)}`;
  return inWords([...days.slice(0, -1).map((d) => (month ? String(Number(d.slice(8))) : shortDay(d))), shortDay(last)]);
}

export const clock = (taken: string | null) => taken?.slice(11, 16) ?? "";

/** How far off a clock is: "2 h behind", "30 min ahead" or, when it has the wrong date, "about 3 days behind". */
export function behind(minutes: number) {
  const days = Math.round(Math.abs(minutes) / 1440);
  if (Math.abs(minutes) > 1440) return `about ${days < 730 ? count(days, "day") : count(Math.round(days / 365.25), "year")} ${minutes < 0 ? "ahead" : "behind"}`;
  const [h, m] = [Math.floor(Math.abs(minutes) / 60), Math.abs(minutes) % 60];
  return `${[h && `${h} h`, m && `${m} min`].filter(Boolean).join(" ")} ${minutes < 0 ? "ahead" : "behind"}`;
}

/** When something arrived: "today at 14:32", or the day when it's longer ago, with the year when that's another one. */
export function arrival(at: string, now = new Date()) {
  const day = new Date(at);
  const days = Math.round((new Date(now).setHours(12, 0, 0, 0) - new Date(at).setHours(12, 0, 0, 0)) / 864e5);
  return `${days === 0 ? "today" : days === 1 ? "yesterday" : day.toLocaleDateString("en-GB", { day: "numeric", month: "short", ...(day.getFullYear() !== now.getFullYear() && { year: "numeric" }) })} at ${clock(at)}`;
}
