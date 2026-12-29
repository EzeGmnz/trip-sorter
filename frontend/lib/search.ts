import type { Item, Named } from "./api";
import type { Filter } from "./filter";
import { shortDay } from "./format";
import { dayOf } from "./media";

/** What the trip has names for. Everything else someone types describes what's in a photo. */
export type Names = { people: Named[]; parts: Named[]; collections: Named[]; days: string[] };
type Facets = Pick<Filter, "who" | "part" | "set" | "day" | "type">;
export type Understood = Facets & { words: string };
export type Suggestion = { kind: "Person" | "Part" | "Collection" | "Day"; name: string; facet: "who" | "part" | "set" | "day"; value: number | string; /** What was typed besides it. */ rest: string };

/** Without capitals and accents, so "peña" is found by "Pena". */
export const fold = (text: string) => text.normalize("NFD").replace(/\p{M}/gu, "").toLowerCase();

/** Words as they go in the address, where these signs mean something else. */
export const tidy = (text: string) => text.replace(/[&+#%=]/g, " ").replace(/\s+/g, " ").trim().slice(0, 120);

const MONTHS = ["january enero", "february febrero", "march marzo", "april abril", "may mayo", "june junio", "july julio", "august agosto", "september septiembre setiembre", "october octubre", "november noviembre", "december diciembre"].map((m) => m.split(" "));
const WEEKDAYS = ["sunday domingo", "monday lunes", "tuesday martes", "wednesday miercoles", "thursday jueves", "friday viernes", "saturday sabado"].map((d) => d.split(" "));
/** These only tie a name to the rest, as in "Ana in Sintra" or "Ana con perro". */
const TIES = new Set("in at on with and of from near en con y e de del por the a la el los las".split(" "));

/** The days of the trip that some words name, like "3 May", "3 de mayo", "May 3" or "lunes". Nothing when they name none. */
function daysOf(words: string[], days: string[]): string[] {
  const text = words.join(" ");
  if (/^\d{4}-\d\d-\d\d$/.test(text)) return days.filter((d) => d === text);
  const weekday = WEEKDAYS.findIndex((names) => names.includes(text));
  if (weekday >= 0) return days.filter((d) => new Date(`${d}T12:00`).getDay() === weekday);
  const [, first, second] = /^(\S+)(?: de)? (\S+)$/.exec(text) ?? [];
  if (!first) return [];
  const [number, name] = /^\d/.test(first) ? [first, second] : [second, first];
  const date = Number(/^(\d{1,2})(?:st|nd|rd|th)?$/.exec(number)?.[1]);
  // "Mar 3" is enough, but "ma" isn't.
  const month = name.length >= 3 ? MONTHS.findIndex((names) => names.some((n) => n.startsWith(name))) : -1;
  return date && month >= 0 ? days.filter((d) => Number(d.slice(8)) === date && Number(d.slice(5, 7)) === month + 1) : [];
}

/** Takes the names out of what someone typed. What's left describes the photos: "Ana beach" is Ana, and "beach". */
export function understand(text: string, { people, parts, collections, days }: Names): Understood {
  const out: Understood = { who: [], part: [], set: [], day: [], type: [], words: "" };
  const typed = tidy(text).split(" ").filter(Boolean);
  const plain = typed.map(fold);
  const names = ([["who", people], ["part", parts], ["set", collections]] as const).flatMap(([facet, all]) => all.map(({ id, name }) => ({ facet, id, words: fold(tidy(name)).split(" ") })));
  const left: string[] = [];
  let found = false;
  for (let at = 0; at < typed.length; ) {
    const starts = (words: string[]) => words.every((w, i) => plain[at + i] === w);
    const best = Math.max(0, ...names.filter((n) => starts(n.words)).map((n) => n.words.length));
    if (best) {
      for (const { facet, id, words } of names) if (words.length === best && starts(words)) out[facet].push(id);
      at += best;
      found = true;
      continue;
    }
    const long = [3, 2, 1].find((n) => at + n <= typed.length && daysOf(plain.slice(at, at + n), days).length);
    if (long) {
      out.day.push(...daysOf(plain.slice(at, at + long), days));
      at += long;
      found = true;
      continue;
    }
    if (plain[at] === "videos") {
      out.type = ["video"];
      found = true;
    } else left.push(typed[at]);
    at += 1;
  }
  if (found) {
    while (left.length && TIES.has(fold(left[0]))) left.shift();
    while (left.length && TIES.has(fold(left[left.length - 1]))) left.pop();
  }
  return { ...out, day: [...new Set(out.day)], words: left.join(" ") };
}

const MOST = 6;

/** Names that what's being typed could become. Only the last words count, so "beach an" still offers Ana. */
export function suggest(text: string, { people, parts, collections, days }: Names): Suggestion[] {
  const typed = tidy(text).split(" ").filter(Boolean);
  const kinds = [
    ...people.map((p) => ({ kind: "Person", facet: "who", value: p.id, name: p.name }) as const),
    ...parts.map((p) => ({ kind: "Part", facet: "part", value: p.id, name: p.name }) as const),
    ...collections.map((c) => ({ kind: "Collection", facet: "set", value: c.id, name: c.name }) as const),
    ...days.map((d) => ({ kind: "Day", facet: "day", value: d, name: shortDay(d, true) }) as const),
  ];
  // With nothing typed yet it shows what there is, but not every day.
  if (!typed.length) return kinds.filter((k) => k.kind !== "Day").slice(0, MOST).map((k) => ({ ...k, rest: "" }));
  const out: Suggestion[] = [];
  for (let from = 0; from < typed.length; from++) {
    const end = fold(typed.slice(from).join(" "));
    for (const k of kinds) {
      const name = fold(tidy(k.name));
      const fits = name.startsWith(end) || (from === typed.length - 1 && name.split(" ").some((w) => w.startsWith(end)));
      if (fits && !out.some((o) => o.facet === k.facet && o.value === k.value)) out.push({ ...k, rest: typed.slice(0, from).join(" ") });
    }
  }
  return out.slice(0, MOST);
}

/** Whether these words are in the name of a photo's file. Two letters would be in too many. */
export const isNamed = (item: Item, words: string) => words.length > 2 && fold(item.file).includes(fold(words));

export const daysIn = (items: Item[]) => [...new Set(items.map(dayOf))].filter(Boolean).sort();
