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

export const clock = (taken: string | null) => taken?.slice(11, 16) ?? "";
