import type { Item } from "@/lib/api";

export const make = (id: number, changes: Partial<Item> = {}): Item => ({
  id,
  kind: "photo",
  file: `P${id}.jpg`,
  taken: `2026-05-0${1 + Math.floor(id / 10)}T10:00:0${id % 10}`,
  w: 4000,
  h: 3000,
  v: 1,
  group: null,
  soft: false,
  sharp: null,
  faces: 0,
  face: null,
  unsure: false,
  seconds: null,
  error: "",
  state: "active",
  place: false,
  source: 1,
  votes: {},
  ...changes,
});
