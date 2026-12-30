/** Finds the trip on Google Photos' website, by its days, by words, or both. */

const DAY = 864e5;
const move = (day: string, by: number) => new Date(Date.parse(`${day}T12:00:00Z`) + by * DAY).toISOString().slice(0, 10);

/** What goes in Google's search bar. A day more on each side, because Google doesn't say whether these days count too. */
export function searchText(words: string, from: string, to: string): string {
  const [first, last] = from && to && from > to ? [to, from] : [from, to];
  return [words.trim().replace(/\s+/g, " "), first && `after:${move(first, -1)}`, last && `before:${move(last, 1)}`].filter(Boolean).join(" ");
}

export const searchPage = (text: string) => (text ? `https://photos.google.com/search/${encodeURIComponent(text)}` : "https://photos.google.com/");
