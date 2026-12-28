import { expect, it } from "vitest";
import { cleanCode, count, duration, formatSize, showCode } from "@/lib/format";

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
