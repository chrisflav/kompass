import { describe, expect, it } from "vitest";

import { offerOf, suggestEventType, suggestSeason } from "./excursionAnnouncement";

const termin = (date: string, end = "", date_time = "", end_time = "") => ({
  date,
  end,
  date_time,
  end_time,
});

describe("suggestEventType", () => {
  it("needs a day", () => {
    expect(suggestEventType(termin(""))).toBeNull();
  });

  it("calls one day with a time an Einzeltermin, a whole day a Tagesevent", () => {
    expect(suggestEventType(termin("2026-03-04", "2026-03-04", "19:00", "21:00"))).toBe(
      "Einzeltermin",
    );
    expect(suggestEventType(termin("2026-03-04", "2026-03-04"))).toBe("Tagesevent");
    expect(suggestEventType(termin("2026-03-04"))).toBe("Tagesevent");
  });

  it("calls Friday or Saturday to Sunday a Wochenendevent", () => {
    expect(suggestEventType(termin("2026-03-06", "2026-03-08"))).toBe("Wochenendevent");
    expect(suggestEventType(termin("2026-03-07", "2026-03-08"))).toBe("Wochenendevent");
  });

  it("calls anything else over several days a Mehrtagesevent", () => {
    expect(suggestEventType(termin("2026-03-05", "2026-03-08"))).toBe("Mehrtagesevent");
    expect(suggestEventType(termin("2026-03-07", "2026-03-09"))).toBe("Mehrtagesevent");
  });
});

describe("suggestSeason", () => {
  it("goes by the month: December to March is winter", () => {
    expect(suggestSeason("2026-12-01", undefined)).toBe("Winter");
    expect(suggestSeason("2026-03-31", "Klettern")).toBe("Winter");
    expect(suggestSeason("2026-04-01", "Klettern")).toBe("Sommer");
    expect(suggestSeason("2026-11-30", undefined)).toBe("Sommer");
  });

  it("puts a winter sport in winter whatever the month", () => {
    expect(suggestSeason("2026-07-01", "Skibergsteigen")).toBe("Winter");
    expect(suggestSeason("", "Winter")).toBe("Winter");
  });

  it("needs a day otherwise", () => {
    expect(suggestSeason("", "Klettern")).toBeNull();
  });
});

describe("offerOf", () => {
  it("reads the offer from the kind and the tour type", () => {
    expect(offerOf("course", 0)).toBe("course");
    expect(offerOf("tour", "2")).toBe("training_tour");
    expect(offerOf("tour", 1)).toBe("guided");
    expect(offerOf("tour", 0)).toBe("community");
    expect(offerOf("event", 1)).toBe("event");
    expect(offerOf("", 0)).toBe("");
  });
});
