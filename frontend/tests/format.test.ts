import { expect, it } from "vitest";
import { arrival, behind, cleanCode, count, daysInShort, duration, formatSize, showCode } from "@/lib/format";

it("cleans up typed and pasted codes", () => {
  expect(cleanCode("abcd-efgh")).toBe("ABCDEFGH");
  expect(cleanCode(" ab cd 23\n45 ")).toBe("ABCD2345");
  expect(cleanCode("ABCDEFGHJK")).toBe("ABCDEFGH");
  expect(showCode("ABCDEFGH")).toBe("ABCD EFGH");
});

it("shows sizes the way the Mac does", () => {
  expect(formatSize(0)).toBe("0 MB");
  expect(formatSize(4000)).toBe("Under 1 MB");
  expect(formatSize(24.6e6)).toBe("25 MB");
  expect(formatSize(999.9e6)).toBe("1.0 GB");
  expect(formatSize(31.24e9)).toBe("31.2 GB");
  expect(formatSize(512e9)).toBe("512 GB");
});

it("uses the singular for one", () => {
  expect(count(1, "file")).toBe("1 file");
  expect(count(1200, "file")).toBe("1,200 files");
  expect(count(2, "copy", "copies")).toBe("2 copies");
});

it("shows video lengths", () => {
  expect(duration(9.2)).toBe("0:09");
  expect(duration(59.8)).toBe("1:00");
});

it.each([
  [["2026-05-01"], "Fri 1 May"],
  [["2026-05-01", "2026-05-02"], "1 and 2 May"],
  [["2026-05-01", "2026-05-02", "2026-05-03"], "1 to 3 May"],
  [["2026-05-01", "2026-05-04", "2026-05-06"], "1, 4 and 6 May"],
  [["2026-04-30", "2026-05-01", "2026-05-02"], "30 Apr to 2 May"],
  [["2026-05-01", "2026-05-03", "2026-05-05", "2026-05-07"], "4 days, 1 to 7 May"],
  [[], "No date"],
])("says %j as %s", (days, said) => expect(daysInShort(days)).toBe(said));

it("how far off a clock is", () => {
  expect([120, -60, 90, -30].map(behind)).toEqual(["2 h behind", "1 h ahead", "1 h 30 min behind", "30 min ahead"]);
  // A camera with the wrong date.
  expect([1445, -4400, 1440 * 640, 1440 * 4138].map(behind)).toEqual(["about 1 day behind", "about 3 days ahead", "about 640 days behind", "about 11 years behind"]);
});

it("says when something arrived", () => {
  const now = new Date("2026-05-03T09:00:00");
  expect(arrival("2026-05-03T00:05:00", now)).toBe("today at 00:05");
  expect(arrival("2026-05-02T23:50:00", now)).toBe("yesterday at 23:50");
  expect(arrival("2026-04-28T14:32:00", now)).toBe("28 Apr at 14:32");
  expect(arrival("2024-04-28T14:32:00", now)).toBe("28 Apr 2024 at 14:32");
});
