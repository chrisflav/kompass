import { describe, expect, it } from "vitest";
import { fromDatetimeLocal, toDatetimeLocal } from "./_controls";

describe("datetime-local conversion", () => {
  it("leaves the field empty for a missing or unparseable value", () => {
    expect(toDatetimeLocal(null)).toBe("");
    expect(toDatetimeLocal("not a date")).toBe("");
    expect(fromDatetimeLocal("")).toBeNull();
    expect(fromDatetimeLocal("2026-13-45T99:99")).toBeNull();
  });

  it("round-trips a value through the input's local format", () => {
    const iso = "2026-02-14T09:30:00.000Z";
    expect(fromDatetimeLocal(toDatetimeLocal(iso))).toBe(iso);
  });
});
