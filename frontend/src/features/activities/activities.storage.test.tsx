import { screen, within } from "@testing-library/react";
import { beforeAll, describe, expect, it, vi } from "vitest";

import { api, http, HttpResponse, server } from "../../test/server";
import { renderRoute } from "../../test/utils";

// The workspace is a lazily loaded chunk; load it once up front so its cold
// import does not eat into the first test's budget for finding the page.
beforeAll(async () => {
  await import("../../kompassRoutes");
}, 60_000);

const BIRTH_COLUMN_KEY = "kompass.participants.birthColumn";

const EXCURSION = {
  id: 3,
  code: "F26-01",
  name: "Skifreizeit",
  date: "2026-02-14T08:00:00Z",
  end: "2026-02-16T18:00:00Z",
  tour_type: 0,
  tour_type_str: "Gemeinschaftstour",
  tour_approach: 2,
  tour_approach_str: "Fahrgemeinschaften",
  difficulty: 2,
  difficulty_str: "mittel",
  night_count: 2,
  duration: 3,
  staff_count: 2,
  participant_count: 8,
  head_count: 10,
  statement_id: null,
  groups: [{ id: 5, name: "Klettergruppe" }],
  jugendleiter: [{ id: 42, name: "Anna Ärmel" }],
  activity: [{ id: 1, name: "Klettern" }],
  place: "Südtirol",
  postcode: "39030",
  destination: "Gipfel",
  description: "Drei Tage im Schnee.",
  kilometers_traveled: 420,
  approved: true,
  approval_comments: "",
  approved_extra_youth_leader_count: 0,
};

function excursionReturns() {
  server.use(
    http.get(api("/api/members/excursions/3"), () => HttpResponse.json(EXCURSION)),
    http.get(api("/api/members/excursions/3/participants"), () =>
      HttpResponse.json([
        {
          id: 1,
          comments: "",
          member: { id: 42, name: "Anna Ärmel" },
          birth_date: "2012-02-20",
          age: 14,
          age_at_excursion: 13,
          may_view_member: true,
        },
      ]),
    ),
    http.get(api("/api/members/excursions/3/ljp-proposal"), () =>
      HttpResponse.json({ detail: "Kein LJP-Antrag" }, { status: 404 }),
    ),
    http.get(api("/api/members/groups"), () => HttpResponse.json([{ id: 5, name: "Klettergruppe" }])),
    http.get(api("/api/members/"), () => HttpResponse.json([{ id: 42, name: "Anna Ärmel" }])),
    http.get(api("/api/members/activity-categories"), () =>
      HttpResponse.json([{ id: 1, name: "Klettern" }]),
    ),
    http.get(api("/api/members/excursion-options"), () => HttpResponse.json([])),
    http.get(api("/api/members/excursion-text-blocks"), () => HttpResponse.json([])),
  );
}

/** Makes the browser refuse the remembered column choice, reading and writing. */
function refuseBirthColumnStorage() {
  const realGet = Storage.prototype.getItem;
  const realSet = Storage.prototype.setItem;
  vi.spyOn(Storage.prototype, "getItem").mockImplementation(function (this: Storage, key) {
    if (key === BIRTH_COLUMN_KEY) throw new DOMException("denied", "SecurityError");
    return realGet.call(this, key);
  });
  return vi
    .spyOn(Storage.prototype, "setItem")
    .mockImplementation(function (this: Storage, key, value) {
      if (key === BIRTH_COLUMN_KEY) throw new DOMException("denied", "SecurityError");
      realSet.call(this, key, value);
    });
}

describe("activities — participants without storage", () => {
  it("still shows the participants and switches the age column when the browser refuses storage", async () => {
    excursionReturns();
    const { user } = renderRoute("/kompass/excursions/3?tab=teilnehmer");
    const setItem = refuseBirthColumnStorage();

    // Unreadable storage opens on the age, the default.
    const toggle = await screen.findByRole("button", { name: /^Alter zu Beginn der Ausfahrt/ });
    const table = within(toggle.closest("table") as HTMLElement);
    expect(table.getByText("Anna Ärmel")).toBeInTheDocument();
    expect(table.getByText("13")).toBeInTheDocument();

    // The switch still works for this page, though it cannot be remembered.
    await user.click(toggle);
    expect(table.getByText("20.2.2012")).toBeInTheDocument();
    expect(table.queryByText("13")).toBeNull();
    expect(setItem).toHaveBeenCalledWith(BIRTH_COLUMN_KEY, "birth_date");
    vi.restoreAllMocks();
    expect(localStorage.getItem(BIRTH_COLUMN_KEY)).toBeNull();
  });
});
