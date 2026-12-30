import { expect, test } from "vitest";
import { searchPage, searchText } from "@/lib/googleSearch";

test("days, words or both", () => {
  expect(searchText("", "2026-09-12", "2026-09-20")).toBe("after:2026-09-11 before:2026-09-21");
  expect(searchText("  Torquena   camels ", "", "")).toBe("Torquena camels");
  expect(searchText("camels", "2026-03-01", "")).toBe("camels after:2026-02-28");
  expect(searchText("", "", "2026-12-31")).toBe("before:2027-01-01");
});

test("days the wrong way round still find the trip", () => {
  expect(searchText("", "2026-09-20", "2026-09-12")).toBe(searchText("", "2026-09-12", "2026-09-20"));
});

test("the address keeps every letter of a search", () => {
  expect(searchPage("São João / 50% & more?")).toBe("https://photos.google.com/search/S%C3%A3o%20Jo%C3%A3o%20%2F%2050%25%20%26%20more%3F");
  expect(searchPage("")).toBe("https://photos.google.com/");
});
