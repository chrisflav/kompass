import { screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import {
  api,
  DEFAULT_ME,
  denying,
  djangoValidation,
  http,
  HttpResponse,
  memberRefsFrom,
  NO_CAPABILITIES,
  server,
  useMe,
} from "../../test/server";
import {
  currentSearch,
  currentUrl,
  fillEveryField,
  pickEverySelect,
  renderRoute,
  sortByEveryColumn,
} from "../../test/utils";

const dropdown = () => within(document.querySelector(".ms-dropdown") as HTMLElement);

/** Stub the object-URL pair so DownloadButton can run in jsdom. */
function stubDownloads() {
  Object.defineProperty(URL, "createObjectURL", {
    configurable: true,
    writable: true,
    value: () => "blob:x",
  });
  Object.defineProperty(URL, "revokeObjectURL", {
    configurable: true,
    writable: true,
    value: () => {},
  });
  vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {});
}

const GROUPS = [
  { id: 5, name: "Klettergruppe" },
  { id: 6, name: "Bouldergruppe" },
];
const MEMBERS = [
  { id: 42, name: "Anna Ärmel" },
  { id: 43, name: "Mila Nowak" },
];

/** The leader pickers offer the youth leaders: the signed-in user and the members. */
const LEADERS = [{ id: DEFAULT_ME.member_id, name: DEFAULT_ME.name }, ...MEMBERS];
const ACTIVITY_CATEGORIES = [
  { id: 1, name: "Klettern", ljp_category: "Klettern" },
  { id: 2, name: "Skitour", ljp_category: "Skibergsteigen" },
];

const BRIEF = {
  id: 3,
  code: "F26-01",
  name: "Skifreizeit",
  date: "2026-02-14T08:00:00Z",
  place: "Südtirol",
  approved: true,
  groups: [{ id: 5, name: "Klettergruppe" }],
  participant_ids: [42],
};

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
  // The announcement following the DAV website: an excursion from before it.
  kind: "",
  subtitle: "",
  with_time: true,
  date_text: "",
  course_level_id: null,
  technique_id: null,
  fitness_id: null,
  venue_id: null,
  season_id: null,
  event_type_id: null,
  elevation_gain: null,
  distance: null,
  stage_duration: null,
  course_goal: "",
  course_content: "",
  prerequisites: "",
  equipment: "",
  max_participants: null,
  booking_status: "",
  ljp_category: "",
  prices: "",
  pre_meeting: "",
  meeting_point: "",
  public_transport: null,
  travel_notes: "",
};

/** One entry per selection list, as the categories page maintains them. */
const OPTIONS = [
  { id: 11, kind: "course_level", name: "Einsteiger", position: 0, active: true },
  { id: 12, kind: "technique", name: "mittel", position: 0, active: true },
  { id: 13, kind: "fitness", name: "gut", position: 0, active: true },
  { id: 14, kind: "season", name: "Sommer", position: 0, active: true },
  { id: 15, kind: "event_type", name: "Mehrtagestour", position: 0, active: true },
  {
    id: 16,
    kind: "venue",
    name: "Kletterhalle",
    place: "Stuttgart",
    postcode: "70376",
    position: 0,
    active: true,
  },
  { id: 18, kind: "venue", name: "Wiese", position: 1, active: true },
  { id: 17, kind: "technique", name: "alt", position: 1, active: false },
];

/** No text blocks unless a test brings its own. */
const TEXT_BLOCKS: unknown[] = [];

/** A card of the create dialog, once it can be chosen (the leaders have loaded). */
async function enabledCard(dialog: ReturnType<typeof within>, name: RegExp) {
  const card = dialog.getByRole("button", { name });
  await waitFor(() => expect(card).toBeEnabled());
  return card;
}

function listReturns(rows: unknown[] = [BRIEF]) {
  server.use(
    http.get(api("/api/members/excursions"), () => HttpResponse.json(rows)),
    http.get(api("/api/members/"), () => HttpResponse.json(MEMBERS)),
    memberRefsFrom(MEMBERS),
    http.get(api("/api/members/youth-leaders/options"), () => HttpResponse.json(LEADERS)),
    http.get(api("/api/members/groups"), () => HttpResponse.json(GROUPS)),
  );
}

function detailReturns(overrides: Record<string, unknown> = {}, ljp: unknown = null) {
  server.use(
    http.get(api("/api/members/excursions/3"), () =>
      HttpResponse.json({ ...EXCURSION, ...overrides }),
    ),
    http.get(api("/api/members/excursions/3/participants"), () => HttpResponse.json([])),
    http.get(api("/api/members/excursions/3/ljp-proposal"), () =>
      ljp === null
        ? HttpResponse.json({ detail: "Kein LJP-Antrag" }, { status: 404 })
        : HttpResponse.json(ljp),
    ),
    http.get(api("/api/members/groups"), () => HttpResponse.json(GROUPS)),
    memberRefsFrom(MEMBERS),
    http.get(api("/api/members/youth-leaders/options"), () => HttpResponse.json(LEADERS)),
    http.get(api("/api/members/activity-categories"), () =>
      HttpResponse.json(ACTIVITY_CATEGORIES),
    ),
    http.get(api("/api/members/excursion-options"), () => HttpResponse.json(OPTIONS)),
    http.get(api("/api/members/excursion-text-blocks"), () => HttpResponse.json(TEXT_BLOCKS)),
  );
}

describe("activities — Ausfahrten list", () => {
  it("lists the excursions with their approval state", async () => {
    listReturns();
    renderRoute("/kompass/excursions");
    expect(await screen.findByText("F26-01")).toBeInTheDocument();
    expect(screen.getByText("Skifreizeit")).toBeInTheDocument();
    expect(screen.getByText("Südtirol")).toBeInTheDocument();
  });

  it("says so when there are none", async () => {
    listReturns([]);
    renderRoute("/kompass/excursions");
    expect(await screen.findByText("Keine Ausfahrten sichtbar.")).toBeInTheDocument();
  });

  it("shows an em dash for a nameless excursion without a place", async () => {
    listReturns([{ ...BRIEF, name: "", place: "", date: null }]);
    renderRoute("/kompass/excursions");
    await screen.findByText("F26-01");
    expect(screen.getAllByText("—").length).toBeGreaterThanOrEqual(2);
  });

  it("searches by name, code and place", async () => {
    listReturns([BRIEF, { ...BRIEF, id: 4, code: "F26-02", name: "Sommerfahrt", place: "Allgäu" }]);
    const { user } = renderRoute("/kompass/excursions");
    await screen.findByText("Skifreizeit");

    await user.type(screen.getByPlaceholderText("Suchen…"), "allgäu");
    await waitFor(() => expect(screen.queryByText("Skifreizeit")).not.toBeInTheDocument());
    expect(screen.getByText("Sommerfahrt")).toBeInTheDocument();
  });

  it("filters by approval, group and participant", async () => {
    listReturns([
      BRIEF,
      {
        ...BRIEF,
        id: 4,
        code: "F26-02",
        name: "Abgelehnt",
        approved: false,
        groups: [{ id: 6, name: "Bouldergruppe" }],
        participant_ids: [43],
      },
      { ...BRIEF, id: 5, code: "F26-03", name: "Offen", approved: null, participant_ids: [] },
    ]);
    const { user } = renderRoute("/kompass/excursions");
    await screen.findByText("Skifreizeit");

    const pick = async (filter: RegExp, option: string) => {
      await user.click(screen.getByRole("button", { name: filter }));
      // `find`: the participant options only load once that filter opens.
      await user.click(await dropdown().findByRole("button", { name: option }));
    };

    await pick(/Genehmigt:/, "Abgelehnt");
    await waitFor(() => expect(screen.getByText("1 / 3")).toBeInTheDocument());
    await pick(/Genehmigt:/, "Unbekannt");
    await waitFor(() => expect(screen.getByText("Offen")).toBeInTheDocument());
    await pick(/Genehmigt:/, "Genehmigt");
    await waitFor(() => expect(screen.getByText("Skifreizeit")).toBeInTheDocument());

    await user.click(screen.getByRole("button", { name: "Filter zurücksetzen" }));
    await pick(/Gruppe:/, "Bouldergruppe");
    await waitFor(() => expect(screen.getByText("1 / 3")).toBeInTheDocument());

    await user.click(screen.getByRole("button", { name: "Filter zurücksetzen" }));
    await pick(/Teilnehmer\*in:/, "Mila Nowak");
    await waitFor(() => expect(screen.getByText("1 / 3")).toBeInTheDocument());
  });

  it("loads the members only once the participant filter opens", async () => {
    listReturns();
    let memberRequests = 0;
    server.use(
      http.get(api("/api/members/"), () => {
        memberRequests += 1;
        return HttpResponse.json(MEMBERS);
      }),
    );
    const { user } = renderRoute("/kompass/excursions");
    await screen.findByText("Skifreizeit");
    await user.click(screen.getByRole("button", { name: /Gruppe:/ }));
    expect(memberRequests).toBe(0);

    await user.click(screen.getByRole("button", { name: /Teilnehmer\*in:/ }));
    expect(await dropdown().findByRole("button", { name: "Mila Nowak" })).toBeInTheDocument();
    expect(memberRequests).toBe(1);
  });

  it("says the participant options are loading until they arrive", async () => {
    listReturns();
    let release!: () => void;
    const held = new Promise<void>((resolve) => (release = resolve));
    server.use(
      http.get(api("/api/members/"), async () => {
        await held;
        return HttpResponse.json(MEMBERS);
      }),
    );
    const { user } = renderRoute("/kompass/excursions");
    await screen.findByText("Skifreizeit");
    await user.click(screen.getByRole("button", { name: /Teilnehmer\*in:/ }));
    expect(await dropdown().findByText("Lädt …")).toBeInTheDocument();

    release();
    expect(await dropdown().findByRole("button", { name: "Mila Nowak" })).toBeInTheDocument();
    expect(dropdown().queryByText("Lädt …")).not.toBeInTheDocument();
  });

  it("loads the members at once when a participant filter is restored", async () => {
    listReturns();
    sessionStorage.setItem(
      "listview:" + window.location.pathname,
      JSON.stringify({ search: "", filterValues: { participant: "43" }, sort: null }),
    );
    try {
      renderRoute("/kompass/excursions");
      // The trigger names the restored member without the dropdown being opened.
      expect(await screen.findByText("Mila Nowak")).toBeInTheDocument();
    } finally {
      sessionStorage.clear();
    }
  });

  it("sorts by every column in both directions", async () => {
    listReturns([BRIEF, { ...BRIEF, id: 4, code: "F26-02", name: "", place: "", approved: null }]);
    const { user } = renderRoute("/kompass/excursions");
    await screen.findByText("F26-01");
    await sortByEveryColumn(user);
    expect(screen.getAllByRole("row")).toHaveLength(3);
  });

  it("crosses over to the activity categories", async () => {
    listReturns();
    server.use(
      http.get(api("/api/members/activity-categories"), () => HttpResponse.json([])),
    );
    const { user } = renderRoute("/kompass/excursions");
    await user.click(await screen.findByRole("button", { name: "Kategorien verwalten" }));
    expect(await screen.findByText("Keine Kategorien.")).toBeInTheDocument();
  });

  it("hides the create button without the permission", async () => {
    useMe({ capabilities: NO_CAPABILITIES });
    listReturns();
    renderRoute("/kompass/excursions");
    await screen.findByText("Skifreizeit");
    expect(screen.queryByRole("button", { name: "Neue Ausfahrt" })).not.toBeInTheDocument();
  });

  it("asks for the kind, then creates the excursion and opens it for editing", async () => {
    listReturns();
    let body: Record<string, unknown> | null = null;
    server.use(
      http.post(api("/api/members/excursions"), async ({ request }) => {
        body = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json({ ...EXCURSION, kind: "course" }, { status: 201 });
      }),
    );
    detailReturns({ kind: "course" });
    const { user } = renderRoute("/kompass/excursions");
    await user.click(await screen.findByRole("button", { name: "Neue Ausfahrt" }));

    const dialog = within(await screen.findByRole("dialog"));
    expect(dialog.getByText("Um welche Art von Angebot handelt es sich?")).toBeInTheDocument();
    // Each kind says what it is for.
    // The four offers, in the order the DAV explains them, each saying what it is.
    expect(
      [...document.querySelectorAll(".choice-card .choice-title")].map((t) => t.textContent),
    ).toEqual([
      "Gemeinschaftstour",
      "Ausbildung",
      "Führungstour",
      "Veranstaltung",
      "Bestehende duplizieren",
    ]);
    expect(dialog.getByRole("button", { name: /^Veranstaltung.*Vortrag/ })).toBeInTheDocument();
    // An Ausbildung is a Kurs or a tour; that is asked next.
    await user.click(dialog.getByRole("button", { name: /^Ausbildung/ }));
    expect(dialog.getByText("Ist die Ausbildung ein Kurs oder eine Tour?")).toBeInTheDocument();
    await user.click(dialog.getByRole("button", { name: /^Kurs/ }));

    await waitFor(() => expect(body).not.toBeNull());
    // Whoever creates the excursion leads it; the rest is filled in afterwards.
    expect(body).toEqual({
      kind: "course",
      with_time: false,
      difficulty: 1,
      // A Kurs is an Ausbildung.
      tour_type: 2,
      group_ids: [],
      jugendleiter_ids: [7],
      activity_ids: [],
      participant_ids: [],
    });
    expect(await screen.findByText("Ausfahrt angelegt.")).toBeInTheDocument();
    expect(await screen.findByRole("button", { name: "Entwurf speichern" })).toBeInTheDocument();
    expect(screen.getByRole("tab", { name: "Ausschreibung" })).toHaveAttribute(
      "aria-selected",
      "true",
    );
  });

  it("starts the excursion with the member list's selection as participants", async () => {
    listReturns();
    let body: Record<string, unknown> | null = null;
    server.use(
      http.post(api("/api/members/excursions"), async ({ request }) => {
        body = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json({ ...EXCURSION, kind: "event" }, { status: 201 });
      }),
    );
    detailReturns({ kind: "event" });
    // "Ausfahrt aus Auswahl" hands the selection over as ?members=.
    const { user } = renderRoute("/kompass/excursions?members=42,43");
    const dialog = within(await screen.findByRole("dialog"));
    expect(
      dialog.getByText("Die 2 ausgewählten Personen kommen gleich als Teilnehmer*innen dazu."),
    ).toBeInTheDocument();
    await user.click(await enabledCard(dialog, /^Veranstaltung/));
    await waitFor(() => expect(body).not.toBeNull());
    expect(body).toMatchObject({
      kind: "event",
      participant_ids: [42, 43],
      jugendleiter_ids: [DEFAULT_ME.member_id],
    });
    expect(await screen.findByText("Ausfahrt angelegt.")).toBeInTheDocument();
  });

  it("names a single selected member", async () => {
    listReturns();
    renderRoute("/kompass/excursions?members=42");
    const dialog = within(await screen.findByRole("dialog"));
    expect(
      dialog.getByText("Die ausgewählte Person kommt gleich als Teilnehmer*in dazu."),
    ).toBeInTheDocument();
  });

  it("shows a refused participant of the selection", async () => {
    listReturns();
    server.use(
      http.post(api("/api/members/excursions"), () =>
        djangoValidation({ participant_ids: ["Unbekannte Mitglieder: 43"] }),
      ),
    );
    const { user } = renderRoute("/kompass/excursions?members=43");
    const dialog = within(await screen.findByRole("dialog"));
    await user.click(await enabledCard(dialog, /^Veranstaltung/));
    expect(await screen.findAllByText(/Unbekannte Mitglieder: 43/)).not.toHaveLength(0);
  });

  it("drops the selection once the pre-filled create dialog is closed", async () => {
    listReturns();
    const { user } = renderRoute("/kompass/excursions?members=42");
    const dialog = within(await screen.findByRole("dialog"));
    await user.click(dialog.getByRole("button", { name: "Abbrechen" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    // A new excursion afterwards starts without participants.
    await user.click(screen.getByRole("button", { name: "Neue Ausfahrt" }));
    const again = within(await screen.findByRole("dialog"));
    expect(again.queryByText(/kommt gleich|kommen gleich/)).not.toBeInTheDocument();
  });

  it("ignores a selection without the create permission", async () => {
    useMe({ capabilities: NO_CAPABILITIES });
    listReturns();
    renderRoute("/kompass/excursions?members=42");
    await screen.findByText("F26-01");
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it.each([
    ["Gemeinschaftstour", [], { kind: "tour", tour_type: 0 }],
    ["Führungstour", [], { kind: "tour", tour_type: 1 }],
    ["Ausbildung", ["Ausbildungstour"], { kind: "tour", tour_type: 2 }],
  ])("creates a %s as the website's kind and tour type", async (card, then, expected) => {
    listReturns();
    let body: Record<string, unknown> | null = null;
    server.use(
      http.post(api("/api/members/excursions"), async ({ request }) => {
        body = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json(EXCURSION, { status: 201 });
      }),
    );
    detailReturns();
    const { user } = renderRoute("/kompass/excursions");
    await user.click(await screen.findByRole("button", { name: "Neue Ausfahrt" }));
    const dialog = within(await screen.findByRole("dialog"));
    await user.click(dialog.getByRole("button", { name: new RegExp(`^${card}`) }));
    for (const next of then) {
      await user.click(dialog.getByRole("button", { name: new RegExp(`^${next}`) }));
    }
    await waitFor(() => expect(body).not.toBeNull());
    expect(body).toMatchObject(expected);
  });

  it("goes back from the Ausbildung question to the four offers", async () => {
    listReturns();
    const { user } = renderRoute("/kompass/excursions");
    await user.click(await screen.findByRole("button", { name: "Neue Ausfahrt" }));
    const dialog = within(await screen.findByRole("dialog"));
    await user.click(dialog.getByRole("button", { name: /^Ausbildung/ }));
    await user.click(dialog.getByRole("button", { name: "Zurück" }));
    expect(dialog.getByRole("button", { name: /^Führungstour/ })).toBeInTheDocument();
  });

  it("asks before cancelling a new excursion and then discards it", async () => {
    listReturns();
    server.use(
      http.post(api("/api/members/excursions"), () =>
        HttpResponse.json({ ...EXCURSION, kind: "event" }, { status: 201 }),
      ),
    );
    let deleted = false;
    server.use(
      http.delete(api("/api/members/excursions/3"), () => {
        deleted = true;
        return new HttpResponse(null, { status: 204 });
      }),
    );
    detailReturns({ kind: "event" });
    const { user } = renderRoute("/kompass/excursions");
    await user.click(await screen.findByRole("button", { name: "Neue Ausfahrt" }));
    const picker = within(await screen.findByRole("dialog"));
    await user.click(picker.getByRole("button", { name: /^Veranstaltung/ }));
    await screen.findByRole("button", { name: "Entwurf speichern" });

    // Asked first; going on keeps the excursion and the form.
    await user.click(screen.getByRole("button", { name: "Abbrechen" }));
    let dialog = within(await screen.findByRole("dialog"));
    expect(dialog.getByText(/Wirklich abbrechen\?/)).toBeInTheDocument();
    await user.click(dialog.getByRole("button", { name: "Weiter bearbeiten" }));
    expect(deleted).toBe(false);
    expect(screen.getByRole("button", { name: "Entwurf speichern" })).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Abbrechen" }));
    dialog = within(await screen.findByRole("dialog"));
    await user.click(dialog.getByRole("button", { name: "Abbrechen und verwerfen" }));
    expect(await screen.findByText("Neue Ausfahrt verworfen.")).toBeInTheDocument();
    expect(deleted).toBe(true);
    await waitFor(() => expect(currentUrl()).toBe("/kompass/excursions"));
  });

  it("cancels the editing of a saved excursion without asking", async () => {
    listReturns();
    let patched = false;
    server.use(
      http.post(api("/api/members/excursions"), () =>
        HttpResponse.json({ ...EXCURSION, kind: "event" }, { status: 201 }),
      ),
      http.patch(api("/api/members/excursions/3"), () => {
        patched = true;
        return HttpResponse.json({ ...EXCURSION, kind: "event" });
      }),
    );
    detailReturns({ kind: "event" });
    const { user } = renderRoute("/kompass/excursions");
    await user.click(await screen.findByRole("button", { name: "Neue Ausfahrt" }));
    const picker = within(await screen.findByRole("dialog"));
    await user.click(picker.getByRole("button", { name: /^Veranstaltung/ }));
    await user.click(await screen.findByRole("button", { name: "Entwurf speichern" }));
    await waitFor(() => expect(patched).toBe(true));
    // Saved once, it is no longer new: Abbrechen only leaves the editing.
    await user.click(await screen.findByRole("button", { name: "Bearbeiten" }));
    await user.click(screen.getByRole("button", { name: "Abbrechen" }));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Bearbeiten" })).toBeInTheDocument();
  });

  it("duplicates an excursion found by its name and opens the copy for editing", async () => {
    listReturns([
      BRIEF,
      { ...BRIEF, id: 4, code: "F25-07", name: "", date: "2025-07-01T08:00:00Z" },
      { ...BRIEF, id: 5, name: "Sommerfahrt", date: "2025-08-01T08:00:00Z" },
    ]);
    let duplicated = 0;
    server.use(
      http.post(api("/api/members/excursions/:id/duplicate"), ({ params }) => {
        duplicated = Number(params.id);
        return HttpResponse.json(EXCURSION, { status: 201 });
      }),
    );
    detailReturns();
    const { user } = renderRoute("/kompass/excursions");
    await user.click(await screen.findByRole("button", { name: "Neue Ausfahrt" }));
    let dialog = within(await screen.findByRole("dialog"));
    await user.click(dialog.getByRole("button", { name: /^Bestehende duplizieren/ }));
    // Back to the offers, and in again.
    await user.click(dialog.getByRole("button", { name: "Zurück" }));
    await user.click(dialog.getByRole("button", { name: /^Bestehende duplizieren/ }));
    expect(dialog.getByText(/Die Kopie übernimmt die Beschreibung/)).toBeInTheDocument();
    expect(dialog.getByRole("button", { name: "Duplizieren" })).toBeDisabled();

    expect(dialog.getByText("Ausfahrt suchen…")).toBeInTheDocument();
    await user.click(document.querySelector(".modal .ss-trigger") as HTMLElement);
    // Newest first; one without a name goes by its code.
    expect(
      [...document.querySelectorAll(".ms-options .ms-opt")].map((o) => o.textContent),
    ).toEqual(["Skifreizeit (14.2.2026)", "Sommerfahrt (1.8.2025)", "F25-07 (1.7.2025)"]);
    await user.type(document.querySelector(".ms-search") as HTMLElement, "sommer");
    await user.click(screen.getByRole("button", { name: "Sommerfahrt (1.8.2025)" }));
    await user.click(dialog.getByRole("button", { name: "Duplizieren" }));

    await waitFor(() => expect(duplicated).toBe(5));
    expect(await screen.findByText("Ausfahrt dupliziert.")).toBeInTheDocument();
    // The copy opens like a new excursion: cancelling asks and discards it.
    await user.click(await screen.findByRole("button", { name: "Abbrechen" }));
    dialog = within(await screen.findByRole("dialog"));
    expect(dialog.getByText(/Wirklich abbrechen\?/)).toBeInTheDocument();
  });

  it("closes the duplicate step on Abbrechen", async () => {
    listReturns();
    const { user } = renderRoute("/kompass/excursions");
    await user.click(await screen.findByRole("button", { name: "Neue Ausfahrt" }));
    const dialog = within(await screen.findByRole("dialog"));
    await user.click(dialog.getByRole("button", { name: /^Bestehende duplizieren/ }));
    await user.click(dialog.getByRole("button", { name: "Abbrechen" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  });

  it("creates an excursion without a leader for an account without a member", async () => {
    useMe({ member_id: null as unknown as number });
    listReturns();
    let body: Record<string, unknown> | null = null;
    server.use(
      http.post(api("/api/members/excursions"), async ({ request }) => {
        body = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json(EXCURSION, { status: 201 });
      }),
    );
    detailReturns();
    const { user } = renderRoute("/kompass/excursions");
    await user.click(await screen.findByRole("button", { name: "Neue Ausfahrt" }));
    await user.click(
      within(await screen.findByRole("dialog")).getByRole("button", { name: /^Veranstaltung/ }),
    );
    await waitFor(() => expect(body).not.toBeNull());
    expect(body).toMatchObject({ kind: "event", jugendleiter_ids: [] });
  });

  it("shows a rejected create and closes on Abbrechen", async () => {
    listReturns();
    server.use(
      http.post(api("/api/members/excursions"), () =>
        djangoValidation({ tour_type: ["Kein gültiger Tourtyp."] }),
      ),
    );
    const { user } = renderRoute("/kompass/excursions");
    await user.click(await screen.findByRole("button", { name: "Neue Ausfahrt" }));

    const dialog = within(screen.getByRole("dialog"));
    await user.click(await enabledCard(dialog, /^Gemeinschaftstour/));
    expect(await screen.findAllByText(/Kein gültiger Tourtyp/)).not.toHaveLength(0);

    await user.click(dialog.getByRole("button", { name: "Abbrechen" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  });
});

const APPROVER = [
  ...DEFAULT_ME.permissions,
  "members.view_approval_excursion",
  "members.manage_approval_excursion",
];

describe("activities — Ausfahrt detail", () => {
  it("shows the excursion across its tabs", async () => {
    useMe({ permissions: [...DEFAULT_ME.permissions, "members.view_approval_excursion"] });
    detailReturns();
    const { user } = renderRoute("/kompass/excursions/3");

    // The code shows in the breadcrumb and in the Code row.
    expect(await screen.findAllByText("F26-01")).not.toHaveLength(0);
    expect(screen.getByText("39030 Südtirol")).toBeInTheDocument();

    await user.click(screen.getByRole("tab", { name: "Genehmigung" }));
    expect(screen.getAllByText("Genehmigt").length).toBeGreaterThan(0);

    await user.click(screen.getByRole("tab", { name: /Teilnehmer/ }));
    expect(
      await screen.findByText(/Gib hier bitte alle Personen an, die bei der Ausfahrt dabei sind/),
    ).toBeInTheDocument();
  });

  it("hides the approval status and comments without view_approval_excursion", async () => {
    // Like the admin's field_view_permissions, the API sends both as null.
    detailReturns({ approved: null, approval_comments: null });
    const { user } = renderRoute("/kompass/excursions/3");
    await user.click(await screen.findByRole("tab", { name: "Genehmigung" }));

    const panel = within(document.querySelector(".tab-panel:not([hidden])") as HTMLElement);
    expect(panel.queryByText("Genehmigt")).not.toBeInTheDocument();
    expect(panel.queryByText("Genehmigungskommentar")).not.toBeInTheDocument();
    // Never hidden in the admin either.
    expect(panel.getByText("Zusätzliche Leiter*innen")).toBeInTheDocument();
  });

  it("shows the approval status and comments with view_approval_excursion", async () => {
    useMe({ permissions: [...DEFAULT_ME.permissions, "members.view_approval_excursion"] });
    detailReturns({ approval_comments: "Passt so." });
    const { user } = renderRoute("/kompass/excursions/3");
    await user.click(await screen.findByRole("tab", { name: "Genehmigung" }));

    const panel = within(document.querySelector(".tab-panel:not([hidden])") as HTMLElement);
    expect(panel.getByText("Genehmigungskommentar")).toBeInTheDocument();
    expect(panel.getByText("Passt so.")).toBeInTheDocument();
  });

  it("keeps the approval status and comments read-only without manage_approval_excursion", async () => {
    // The API refuses to change them without it; the extra youth leader count
    // only needs the change permission on the excursion, as in the admin.
    useMe({ permissions: [...DEFAULT_ME.permissions, "members.view_approval_excursion"] });
    detailReturns({ approval_comments: "Passt so." });
    let patched: Record<string, unknown> | null = null;
    server.use(
      http.patch(api("/api/members/excursions/3"), async ({ request }) => {
        patched = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json(EXCURSION);
      }),
    );
    const { user } = renderRoute("/kompass/excursions/3");
    await user.click(await screen.findByRole("button", { name: "Bearbeiten" }));
    await user.click(screen.getByRole("tab", { name: "Genehmigung" }));

    const panel = within(document.querySelector(".tab-panel:not([hidden])") as HTMLElement);
    expect(panel.getByText("Passt so.")).toBeInTheDocument();
    expect(panel.queryByRole("textbox")).not.toBeInTheDocument();
    expect(panel.queryByRole("button", { name: /Genehmigt/ })).not.toBeInTheDocument();
    const extra = panel.getByRole("spinbutton");
    await user.clear(extra);
    await user.type(extra, "2");
    await user.click(screen.getByRole("button", { name: "Speichern" }));

    await waitFor(() => expect(patched).not.toBeNull());
    expect(patched).toMatchObject({ approved_extra_youth_leader_count: 2 });
    expect(patched).not.toHaveProperty("approved");
    expect(patched).not.toHaveProperty("approval_comments");
  });

  it("shows an em dash for an excursion with no leaders", async () => {
    detailReturns({ jugendleiter: [] });
    renderRoute("/kompass/excursions/3");
    await screen.findByRole("button", { name: "Bearbeiten" });
    expect(screen.getAllByText("—").length).toBeGreaterThan(0);
  });

  it("sends the approval fields only when they actually changed", async () => {
    useMe({ permissions: APPROVER });
    detailReturns();
    let patched: Record<string, unknown> | null = null;
    server.use(
      http.patch(api("/api/members/excursions/3"), async ({ request }) => {
        patched = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json(EXCURSION);
      }),
    );
    const { user } = renderRoute("/kompass/excursions/3");
    await user.click(await screen.findByRole("button", { name: "Bearbeiten" }));
    await user.click(screen.getByRole("button", { name: "Speichern" }));
    await waitFor(() => expect(patched).not.toBeNull());
    // Untouched: the approval fields are left out of the PATCH entirely.
    expect(patched).not.toHaveProperty("approved");
    expect(patched).not.toHaveProperty("approval_comments");
    expect(patched).not.toHaveProperty("approved_extra_youth_leader_count");

    patched = null;
    await user.click(await screen.findByRole("button", { name: "Bearbeiten" }));
    await user.click(screen.getByRole("tab", { name: "Genehmigung" }));

    const panel = within(document.querySelector(".tab-panel:not([hidden])") as HTMLElement);
    await user.click(panel.getByRole("button", { name: /Genehmigt/ }));
    await user.click(dropdown().getByRole("button", { name: "Abgelehnt" }));
    await user.type(panel.getAllByRole("textbox")[0], "Zu wenige Jugendleiter*innen");
    const extra = panel.getByRole("spinbutton");
    await user.clear(extra);
    await user.type(extra, "1");
    await user.click(screen.getByRole("button", { name: "Speichern" }));

    await waitFor(() => expect(patched).not.toBeNull());
    expect(patched).toMatchObject({
      approved: false,
      approval_comments: "Zu wenige Jugendleiter*innen",
      approved_extra_youth_leader_count: 1,
    });
  });

  it("clears the approval back to unknown", async () => {
    useMe({ permissions: APPROVER });
    detailReturns();
    let patched: Record<string, unknown> | null = null;
    server.use(
      http.patch(api("/api/members/excursions/3"), async ({ request }) => {
        patched = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json(EXCURSION);
      }),
    );
    const { user } = renderRoute("/kompass/excursions/3");
    await user.click(await screen.findByRole("button", { name: "Bearbeiten" }));
    await user.click(screen.getByRole("tab", { name: "Genehmigung" }));

    const panel = within(document.querySelector(".tab-panel:not([hidden])") as HTMLElement);
    await user.click(panel.getByRole("button", { name: /Genehmigt/ }));
    await user.click(dropdown().getByRole("button", { name: "Unbekannt" }));
    await user.click(screen.getByRole("button", { name: "Speichern" }));

    await waitFor(() => expect(patched).not.toBeNull());
    expect(patched).toMatchObject({ approved: null });
  });

  it("adds a participant on save", async () => {
    detailReturns();
    let created: Record<string, unknown> | null = null;
    server.use(
      http.patch(api("/api/members/excursions/3"), () => HttpResponse.json(EXCURSION)),
      http.post(api("/api/members/excursions/3/participants"), async ({ request }) => {
        created = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json({ id: 40 });
      }),
    );
    const { user } = renderRoute("/kompass/excursions/3");
    await user.click(await screen.findByRole("button", { name: "Bearbeiten" }));
    await user.click(screen.getByRole("tab", { name: /Teilnehmer/ }));
    await user.click(await screen.findByRole("button", { name: "+ Teilnehmende hinzufügen" }));
    await user.click(await dropdown().findByRole("button", { name: "Mila Nowak" }));
    await user.click(screen.getByRole("button", { name: "Speichern" }));

    await waitFor(() => expect(created).toMatchObject({ member_id: 43 }));
  });

  it("adds participants straight into the list, keeping the search open", async () => {
    detailReturns();
    const created: unknown[] = [];
    server.use(
      http.patch(api("/api/members/excursions/3"), () => HttpResponse.json(EXCURSION)),
      http.post(api("/api/members/excursions/3/participants"), async ({ request }) => {
        created.push(await request.json());
        return HttpResponse.json({ id: 40 });
      }),
    );
    const { user } = renderRoute("/kompass/excursions/3");
    await user.click(await screen.findByRole("button", { name: "Bearbeiten" }));
    await user.click(screen.getByRole("tab", { name: /Teilnehmer/ }));
    await user.click(await screen.findByRole("button", { name: "+ Teilnehmende hinzufügen" }));

    // A pick clears the search and leaves the cursor in it, so the next name
    // can be typed straight away; the person picked is not offered again.
    const search = dropdown().getByPlaceholderText("Suchen…");
    expect(search).toHaveFocus();
    await user.keyboard("ann");
    await user.click(await dropdown().findByRole("button", { name: "Anna Ärmel" }));
    expect(search).toHaveValue("");
    expect(search).toHaveFocus();
    expect(dropdown().queryByRole("button", { name: "Anna Ärmel" })).toBeNull();
    await user.keyboard("mila");
    await user.click(dropdown().getByRole("button", { name: "Mila Nowak" }));
    await user.click(screen.getByRole("button", { name: "Suche schließen" }));
    expect(document.querySelector(".ms-dropdown")).toBeNull();

    // Both are rows of the list already; a comment is typed per row.
    const panel = within(document.querySelector(".tab-panel:not([hidden])") as HTMLElement);
    expect(panel.getByRole("cell", { name: "Anna Ärmel" })).toBeInTheDocument();
    expect(panel.getByRole("cell", { name: "Mila Nowak" })).toBeInTheDocument();
    await user.type(panel.getAllByRole("textbox")[1], "Bus");
    await user.click(screen.getByRole("button", { name: "Speichern" }));

    await waitFor(() => expect(created).toHaveLength(2));
    expect(created).toEqual([
      { member_id: 42, comments: "" },
      { member_id: 43, comments: "Bus" },
    ]);
  });

  it("links the participants one may open and shows their age on the trip", async () => {
    detailReturns();
    server.use(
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
          {
            id: 2,
            comments: "",
            member: { id: 43, name: "Mila Nowak" },
            birth_date: null,
            age: null,
            age_at_excursion: null,
            may_view_member: false,
          },
        ]),
      ),
    );
    const { user } = renderRoute("/kompass/excursions/3");
    await user.click(await screen.findByRole("tab", { name: /Teilnehmer/ }));
    // The header says which age it is: the one on the trip, not today's.
    const toggle = await screen.findByRole("button", { name: /^Alter zu Beginn der Ausfahrt/ });
    const table = within(toggle.closest("table") as HTMLElement);

    // The tab is in the URL, so returning from a participant's record opens it.
    expect(currentSearch()).toBe("?tab=teilnehmer");
    expect(table.getByRole("link", { name: "Anna Ärmel" })).toHaveAttribute(
      "href",
      "/kompass/members/42",
    );
    // Leading the trip does not open every participant's record.
    expect(table.queryByRole("link", { name: "Mila Nowak" })).toBeNull();
    expect(table.getByText("Mila Nowak")).toBeInTheDocument();
    // The age on the trip, not today's.
    expect(table.getByText("13")).toBeInTheDocument();

    await user.click(toggle);
    expect(table.getByText("20.2.2012")).toBeInTheDocument();
    expect(table.queryByText("13")).toBeNull();
    expect(localStorage.getItem("kompass.participants.birthColumn")).toBe("birth_date");

    await user.click(table.getByRole("button", { name: /^Geburtsdatum/ }));
    expect(table.getByText("13")).toBeInTheDocument();
    expect(localStorage.getItem("kompass.participants.birthColumn")).toBe("age");
  });

  it("opens the participants on the birth date when that was the last choice", async () => {
    localStorage.setItem("kompass.participants.birthColumn", "birth_date");
    detailReturns();
    server.use(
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
    );
    const { user } = renderRoute("/kompass/excursions/3");
    await user.click(await screen.findByRole("tab", { name: /Teilnehmer/ }));
    expect(await screen.findByText("20.2.2012")).toBeInTheDocument();
  });

  it("does not link a participant while editing, where leaving drops the draft", async () => {
    detailReturns();
    server.use(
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
    );
    const { user } = renderRoute("/kompass/excursions/3?tab=teilnehmer");
    const table = within(
      (await screen.findByRole("button", { name: /^Alter/ })).closest("table") as HTMLElement,
    );
    expect(table.getByRole("link", { name: "Anna Ärmel" })).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Bearbeiten" }));
    expect(table.queryByRole("link", { name: "Anna Ärmel" })).toBeNull();
    expect(table.getByText("Anna Ärmel")).toBeInTheDocument();
  });

  it("offers every member, not only those one may list, as the admin's inline did", async () => {
    detailReturns();
    const searches: URLSearchParams[] = [];
    let created: Record<string, unknown> | null = null;
    server.use(
      http.get(api("/api/members/"), () => HttpResponse.json([])),
      memberRefsFrom([{ id: 50, name: "Zora Zett" }], searches),
      http.patch(api("/api/members/excursions/3"), () => HttpResponse.json(EXCURSION)),
      http.post(api("/api/members/excursions/3/participants"), async ({ request }) => {
        created = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json({ id: 40 });
      }),
    );
    const { user } = renderRoute("/kompass/excursions/3");
    await user.click(await screen.findByRole("button", { name: "Bearbeiten" }));
    await user.click(screen.getByRole("tab", { name: /Teilnehmer/ }));
    await user.click(await screen.findByRole("button", { name: "+ Teilnehmende hinzufügen" }));
    await user.keyboard("zora");
    await user.click(await dropdown().findByRole("button", { name: "Zora Zett" }));
    // Picked, the only match is on the list already.
    expect(await dropdown().findByText("Alle Treffer sind bereits eingetragen.")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Speichern" }));

    await waitFor(() => expect(created).toMatchObject({ member_id: 50 }));
    // The search is for this excursion, which the API gates it on.
    expect(searches.every((p) => p.get("excursion_id") === "3")).toBe(true);
  });

  it("does not reload the member search it just used for the picker on save", async () => {
    detailReturns();
    const searches: URLSearchParams[] = [];
    server.use(
      memberRefsFrom(MEMBERS, searches),
      http.patch(api("/api/members/excursions/3"), () => HttpResponse.json(EXCURSION)),
      http.post(api("/api/members/excursions/3/participants"), () =>
        HttpResponse.json({ id: 40 }),
      ),
    );
    const { user } = renderRoute("/kompass/excursions/3");
    await user.click(await screen.findByRole("button", { name: "Bearbeiten" }));
    await user.click(screen.getByRole("tab", { name: /Teilnehmer/ }));
    await user.click(await screen.findByRole("button", { name: "+ Teilnehmende hinzufügen" }));
    await user.click(await dropdown().findByRole("button", { name: "Mila Nowak" }));
    expect(searches).toHaveLength(1);

    await user.click(screen.getByRole("button", { name: "Speichern" }));
    expect(await screen.findByText("Gespeichert.")).toBeInTheDocument();
    // The save marks the list stale for the next page instead of refetching it
    // (once per mutation) while the edit-mode picker still observes it.
    await new Promise((resolve) => setTimeout(resolve, 50));
    expect(searches).toHaveLength(1);
  });

  it("saves an inline edit with ids and numbers", async () => {
    detailReturns();
    let patched: Record<string, unknown> | null = null;
    server.use(
      http.patch(api("/api/members/excursions/3"), async ({ request }) => {
        patched = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json(EXCURSION);
      }),
    );
    const { user } = renderRoute("/kompass/excursions/3");
    await user.click(await screen.findByRole("button", { name: "Bearbeiten" }));

    const place = screen.getByDisplayValue("Südtirol");
    await user.clear(place);
    await user.type(place, "Tirol");
    await user.click(screen.getByRole("button", { name: "Speichern" }));

    await waitFor(() => expect(patched).not.toBeNull());
    expect(patched).toMatchObject({
      place: "Tirol",
      difficulty: 2,
      tour_type: 0,
      group_ids: [5],
      jugendleiter_ids: [42],
    });
    expect(await screen.findByText("Gespeichert.")).toBeInTheDocument();
  });

  it("reports a rejected save and leaves edit mode on Abbrechen", async () => {
    detailReturns();
    server.use(
      http.patch(api("/api/members/excursions/3"), () =>
        djangoValidation({ place: ["Der Ort fehlt."] }),
      ),
    );
    const { user } = renderRoute("/kompass/excursions/3");
    await user.click(await screen.findByRole("button", { name: "Bearbeiten" }));
    await user.click(screen.getByRole("button", { name: "Speichern" }));
    expect(await screen.findAllByText("Der Ort fehlt.")).not.toHaveLength(0);

    await user.click(screen.getByRole("button", { name: "Abbrechen" }));
    expect(screen.queryByDisplayValue("Südtirol")).not.toBeInTheDocument();
  });

  it("offers every document download", async () => {
    stubDownloads();
    detailReturns();
    const requested: string[] = [];
    for (const doc of [
      "crisis-intervention-list",
      "notes-list",
      "seminar-vbk",
      "seminar-report-docx",
      "seminar-report-costs",
      "ljp-proofs",
    ]) {
      server.use(
        http.post(api(`/api/members/documents/excursions/3/${doc}`), () => {
          requested.push(doc);
          return HttpResponse.json({});
        }),
      );
    }
    const { user } = renderRoute("/kompass/excursions/3");

    for (const label of [
      "Kriseninterventionsliste",
      "Notizenliste",
      "Seminar V-BK",
      "Seminarbericht (docx)",
      "Seminar TN/Kosten",
      "LJP-Nachweis",
    ]) {
      await user.click(await screen.findByRole("button", { name: /Dokumente/ }));
      await user.click(screen.getByRole("button", { name: label }));
    }

    await waitFor(() => expect(requested).toHaveLength(6));
  });

  it("asks for the invoice before generating the SJR application", async () => {
    stubDownloads();
    detailReturns();
    const bodies: unknown[] = [];
    server.use(
      http.get(api("/api/members/documents/excursions/3/sjr-application/invoices"), () =>
        HttpResponse.json([
          { id: 11, label: "Hütte: Zwei Nächte (10.00€)" },
          { id: 12, label: "Bus: Hinfahrt (80.00€)" },
        ]),
      ),
      http.post(api("/api/members/documents/excursions/3/sjr-application"), async ({ request }) => {
        bodies.push(await request.json());
        return HttpResponse.json({});
      }),
    );
    const { user } = renderRoute("/kompass/excursions/3");
    await user.click(await screen.findByRole("button", { name: /Dokumente/ }));
    await user.click(screen.getByRole("button", { name: "SJR-Antrag" }));

    const dialog = within(await screen.findByRole("dialog", { name: "SJR-Antrag erstellen" }));
    const generate = await dialog.findByRole("button", { name: "PDF erzeugen" });
    expect(generate).toBeDisabled();
    await user.click(dialog.getByLabelText("Bus: Hinfahrt (80.00€)"));
    await user.click(generate);
    await waitFor(() => expect(bodies).toEqual([{ bill_id: 12 }]));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  });

  it("offers the documents its permissions allow", async () => {
    detailReturns({ permissions: denying("ljp_documents", "ljp_proofs") });
    const { user } = renderRoute("/kompass/excursions/3");
    await user.click(await screen.findByRole("button", { name: /Dokumente/ }));
    expect(screen.getByRole("button", { name: "Kriseninterventionsliste" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "SJR-Antrag" })).toBeInTheDocument();
    for (const label of ["Seminar V-BK", "Seminarbericht (docx)", "LJP-Nachweis"]) {
      expect(screen.queryByRole("button", { name: label })).not.toBeInTheDocument();
    }
  });

  it("offers no documents without every participant in view, and no editing", async () => {
    detailReturns({ permissions: denying("documents", "change") });
    renderRoute("/kompass/excursions/3");
    await screen.findByRole("button", { name: "Zurück" });
    expect(screen.queryByRole("button", { name: /Dokumente/ })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Bearbeiten" })).not.toBeInTheDocument();
  });

  it("makes the SJR application without an invoice when no bill has a proof", async () => {
    stubDownloads();
    detailReturns();
    const bodies: unknown[] = [];
    server.use(
      http.get(api("/api/members/documents/excursions/3/sjr-application/invoices"), () =>
        HttpResponse.json([]),
      ),
      http.post(api("/api/members/documents/excursions/3/sjr-application"), async ({ request }) => {
        bodies.push(await request.json());
        return HttpResponse.json({ detail: "Kaputt" }, { status: 422 });
      }),
    );
    const { user } = renderRoute("/kompass/excursions/3");
    await user.click(await screen.findByRole("button", { name: /Dokumente/ }));
    await user.click(screen.getByRole("button", { name: "SJR-Antrag" }));

    const dialog = within(await screen.findByRole("dialog", { name: "SJR-Antrag erstellen" }));
    expect(await dialog.findByText(/keine Rechnung mit Beleg/)).toBeInTheDocument();
    await user.click(dialog.getByRole("button", { name: "PDF erzeugen" }));
    await waitFor(() => expect(bodies).toEqual([{ bill_id: null }]));
    // A failed download keeps the dialog open; Abbrechen closes it.
    await user.click(dialog.getByRole("button", { name: "Abbrechen" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  });

  it("deletes an excursion once confirmed", async () => {
    useMe({ permissions: ["members.delete_global_freizeit"] });
    detailReturns();
    let deleted = false;
    server.use(
      http.get(api("/api/members/excursions"), () => HttpResponse.json([])),
      http.delete(api("/api/members/excursions/3"), () => {
        deleted = true;
        return new HttpResponse(null, { status: 204 });
      }),
    );
    const { user } = renderRoute("/kompass/excursions/3");
    await user.click(await screen.findByRole("button", { name: "Löschen" }));
    await user.click(
      within(await screen.findByRole("dialog")).getByRole("button", { name: "Löschen" }),
    );
    await waitFor(() => expect(deleted).toBe(true));
    expect(await screen.findByText("Ausfahrt gelöscht.")).toBeInTheDocument();
  });

  it("duplicates the open excursion and opens the copy", async () => {
    detailReturns();
    server.use(
      http.post(api("/api/members/excursions/3/duplicate"), () =>
        HttpResponse.json({ ...EXCURSION, id: 9 }, { status: 201 }),
      ),
      http.get(api("/api/members/excursions/9"), () => HttpResponse.json({ ...EXCURSION, id: 9 })),
      http.get(api("/api/members/excursions/9/participants"), () => HttpResponse.json([])),
      http.get(api("/api/members/excursions/9/ljp-proposal"), () =>
        HttpResponse.json({ detail: "Kein LJP-Antrag" }, { status: 404 }),
      ),
    );
    const { user } = renderRoute("/kompass/excursions/3");
    await user.click(await screen.findByRole("button", { name: "Duplizieren" }));
    expect(await screen.findByText("Ausfahrt dupliziert.")).toBeInTheDocument();
    await waitFor(() => expect(currentUrl()).toBe("/kompass/excursions/9"));
    // In edit mode, as a new excursion.
    expect(await screen.findByRole("button", { name: "Abbrechen" })).toBeInTheDocument();
  });

  it("shows a refused duplicate", async () => {
    detailReturns();
    server.use(
      http.post(api("/api/members/excursions/3/duplicate"), () =>
        HttpResponse.json({ detail: "Keine Berechtigung." }, { status: 403 }),
      ),
    );
    const { user } = renderRoute("/kompass/excursions/3");
    await user.click(await screen.findByRole("button", { name: "Duplizieren" }));
    expect(await screen.findByText("Dazu fehlt dir die Berechtigung.")).toBeInTheDocument();
    expect(currentUrl()).toBe("/kompass/excursions/3");
  });

  it("hides the delete button without the permission", async () => {
    detailReturns({ permissions: denying("delete") });
    renderRoute("/kompass/excursions/3");
    await screen.findByText("39030 Südtirol");
    expect(screen.queryByRole("button", { name: "Löschen" })).not.toBeInTheDocument();
  });

  it("goes back through the browser history", async () => {
    detailReturns();
    const { user } = renderRoute("/kompass/excursions/3");
    await user.click(await screen.findByRole("button", { name: "Zurück" }));
    expect(screen.getByRole("button", { name: "Zurück" })).toBeInTheDocument();
  });
});

describe("activities — Ausfahrt LJP-Antrag", () => {
  const LJP = {
    id: 4,
    excursion_id: 3,
    title: "Sportklettern",
    category: 2,
    category_display: "Themenorientierte Bildungsmaßnahme",
    goal: 1,
    goal_display: "Qualifizierung",
    goal_strategy: "Übungen am Fels",
    not_bw_reason: null,
    not_bw_reason_display: null,
    interventions: [],
  };

  it("says the proposal must be saved before a schedule can be added", async () => {
    detailReturns();
    const { user } = renderRoute("/kompass/excursions/3");
    await user.click(await screen.findByRole("tab", { name: "LJP-Antrag" }));
    expect(
      await screen.findByText(
        "Bitte zuerst den LJP-Antrag speichern, um Programmpunkte anzulegen.",
      ),
    ).toBeInTheDocument();
  });

  it("creates the proposal on the first save that fills it in", async () => {
    detailReturns();
    let created: Record<string, unknown> | null = null;
    server.use(
      http.patch(api("/api/members/excursions/3"), () => HttpResponse.json(EXCURSION)),
      http.post(api("/api/members/excursions/3/ljp-proposal"), async ({ request }) => {
        created = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json(LJP);
      }),
    );
    const { user } = renderRoute("/kompass/excursions/3");
    await user.click(await screen.findByRole("button", { name: "Bearbeiten" }));
    await user.click(screen.getByRole("tab", { name: "LJP-Antrag" }));

    const panel = document.querySelector(".tab-panel:not([hidden])") as HTMLElement;
    const titleRow = [...panel.querySelectorAll(".detail-row")].find((r) =>
      r.querySelector("dt")?.textContent?.startsWith("Titel"),
    ) as HTMLElement;
    await user.type(titleRow.querySelector("input") as HTMLInputElement, "Sportklettern");
    await user.click(screen.getByRole("button", { name: "Speichern" }));

    await waitFor(() => expect(created).not.toBeNull());
    expect(created).toMatchObject({
      title: "Sportklettern",
      category: 2,
      // `LJPProposal.goal` defaults to 1 (`Qualifizierung`) on the model; the
      // enums endpoint reports that default now, instead of the SPA's old
      // hardcoded (and wrong) "2".
      goal: 1,
      not_bw_reason: null,
    });
  });

  it("seeds the 'not in Baden-Württemberg' reason from the stored proposal", async () => {
    detailReturns({}, { ...LJP, not_bw_reason: 3, not_bw_reason_display: "Grenznähe" });
    let patched: Record<string, unknown> | null = null;
    server.use(
      http.patch(api("/api/members/excursions/3"), () => HttpResponse.json(EXCURSION)),
      http.patch(api("/api/members/ljp-proposals/4"), async ({ request }) => {
        patched = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json(LJP);
      }),
    );
    const { user } = renderRoute("/kompass/excursions/3");
    await user.click(await screen.findByRole("button", { name: "Bearbeiten" }));
    await user.click(screen.getByRole("tab", { name: "LJP-Antrag" }));
    await user.click(screen.getByRole("button", { name: "Speichern" }));

    await waitFor(() => expect(patched).not.toBeNull());
    expect(patched).toMatchObject({ not_bw_reason: 3 });
  });

  it("updates an existing proposal instead of creating a second one", async () => {
    detailReturns({}, LJP);
    let patched: Record<string, unknown> | null = null;
    server.use(
      http.patch(api("/api/members/excursions/3"), () => HttpResponse.json(EXCURSION)),
      http.patch(api("/api/members/ljp-proposals/4"), async ({ request }) => {
        patched = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json(LJP);
      }),
    );
    const { user } = renderRoute("/kompass/excursions/3");
    await user.click(await screen.findByRole("button", { name: "Bearbeiten" }));
    await user.click(screen.getByRole("tab", { name: "LJP-Antrag" }));

    const strategy = await screen.findByDisplayValue("Übungen am Fels");
    await user.clear(strategy);
    await user.type(strategy, "Toprope und Vorstieg");
    await user.click(screen.getByRole("button", { name: "Speichern" }));

    await waitFor(() => expect(patched).not.toBeNull());
    expect(patched).toMatchObject({
      title: "Sportklettern",
      goal_strategy: "Toprope und Vorstieg",
      category: 2,
      goal: 1,
    });
  });

  function ljpRow(label: string): HTMLElement {
    const panel = document.querySelector(".tab-panel:not([hidden])") as HTMLElement;
    return [...panel.querySelectorAll(".detail-row")].find(
      (r) => r.querySelector("dt")?.textContent?.startsWith(label),
    ) as HTMLElement;
  }

  it("shows methods and goals of a stored proposal", async () => {
    detailReturns({}, {
      ...LJP,
      methods: "Vormachen und Üben",
      pedagogical_goals: "Verantwortung übernehmen",
      alpine_goals: "Sicher sichern",
    });
    const { user } = renderRoute("/kompass/excursions/3");
    await user.click(await screen.findByRole("tab", { name: "LJP-Antrag" }));
    expect(await screen.findByText("Vormachen und Üben")).toBeInTheDocument();
    expect(screen.getByText("Verantwortung übernehmen")).toBeInTheDocument();
    expect(screen.getByText("Sicher sichern")).toBeInTheDocument();
  });

  it("explains and saves methods, pedagogical and alpine goals", async () => {
    detailReturns({}, { ...LJP, methods: "Kurzinput" });
    let patched: Record<string, unknown> | null = null;
    server.use(
      http.patch(api("/api/members/excursions/3"), () => HttpResponse.json(EXCURSION)),
      http.patch(api("/api/members/ljp-proposals/4"), async ({ request }) => {
        patched = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json(LJP);
      }),
    );
    const { user } = renderRoute("/kompass/excursions/3");
    await user.click(await screen.findByRole("button", { name: "Bearbeiten" }));
    await user.click(screen.getByRole("tab", { name: "LJP-Antrag" }));

    const methods = await screen.findByDisplayValue("Kurzinput");
    expect(ljpRow("Methoden").querySelector(".field-hint")?.textContent).toMatch(
      /Wie habt ihr die Inhalte vermittelt\?/,
    );
    expect(ljpRow("Pädagogische Ziele").querySelector(".field-hint")?.textContent).toMatch(
      /persönlich und als Gruppe mitnehmen/,
    );
    expect(ljpRow("Alpinsportliche Ziele").querySelector(".field-hint")?.textContent).toMatch(
      /bergsportlichen Fähigkeiten und Kenntnisse/,
    );

    await user.clear(methods);
    await user.type(methods, "Kleingruppen");
    await user.type(
      ljpRow("Pädagogische Ziele").querySelector("textarea") as HTMLTextAreaElement,
      "Mitbestimmung",
    );
    await user.type(
      ljpRow("Alpinsportliche Ziele").querySelector("textarea") as HTMLTextAreaElement,
      "Tourenplanung",
    );
    await user.click(screen.getByRole("button", { name: "Speichern" }));

    await waitFor(() => expect(patched).not.toBeNull());
    expect(patched).toMatchObject({
      methods: "Kleingruppen",
      pedagogical_goals: "Mitbestimmung",
      alpine_goals: "Tourenplanung",
    });
  });

  it.each([
    ["Methoden", "methods"],
    ["Pädagogische Ziele", "pedagogical_goals"],
    ["Alpinsportliche Ziele", "alpine_goals"],
  ])("creates the proposal when only %s is filled in", async (label, field) => {
    detailReturns();
    let created: Record<string, unknown> | null = null;
    server.use(
      http.patch(api("/api/members/excursions/3"), () => HttpResponse.json(EXCURSION)),
      http.post(api("/api/members/excursions/3/ljp-proposal"), async ({ request }) => {
        created = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json(LJP);
      }),
    );
    const { user } = renderRoute("/kompass/excursions/3");
    await user.click(await screen.findByRole("button", { name: "Bearbeiten" }));
    await user.click(screen.getByRole("tab", { name: "LJP-Antrag" }));
    await user.type(ljpRow(label).querySelector("textarea") as HTMLTextAreaElement, "Text");
    await user.click(screen.getByRole("button", { name: "Speichern" }));

    await waitFor(() => expect(created).not.toBeNull());
    expect(created).toMatchObject({ [field]: "Text" });
  });

  it("orders the schedule by time and warns about overlaps", async () => {
    detailReturns({}, {
      ...LJP,
      interventions: [
        // Deliberately out of order, and the second overlaps the first.
        { id: 7, date_start: "2026-02-14T09:00:00Z", duration: 2, activity: "Materialkunde" },
        { id: 9, date_start: "2026-02-14T14:00:00Z", duration: 1, activity: "Abschluss" },
        { id: 8, date_start: "2026-02-14T10:00:00Z", duration: 1, activity: "Knoten" },
      ],
    });
    const { user } = renderRoute("/kompass/excursions/3");
    await user.click(await screen.findByRole("tab", { name: "LJP-Antrag" }));
    await screen.findByText("Materialkunde");

    // Read in time order, not in the order the rows arrived.
    const panel = document.querySelector(".tab-panel:not([hidden])") as HTMLElement;
    const text = panel.textContent ?? "";
    expect(text.indexOf("Materialkunde")).toBeLessThan(text.indexOf("Knoten"));
    expect(text.indexOf("Knoten")).toBeLessThan(text.indexOf("Abschluss"));

    // 09:00 + 2h runs past the 10:00 entry, which is worth flagging.
    expect(screen.getByText(/Überschneidung im Zeitplan/)).toBeInTheDocument();
  });

  it("starts a new entry where the last one ended", async () => {
    detailReturns({}, {
      ...LJP,
      interventions: [
        { id: 7, date_start: "2026-02-14T09:00:00Z", duration: 2, activity: "Materialkunde" },
      ],
    });
    const { user } = renderRoute("/kompass/excursions/3");
    await user.click(await screen.findByRole("button", { name: "Bearbeiten" }));
    await user.click(screen.getByRole("tab", { name: "LJP-Antrag" }));
    await user.click(await screen.findByRole("button", { name: "+ Programmpunkt" }));

    const dialog = within(await screen.findByRole("dialog"));
    const begin = dialog.getByLabelText("Beginn") as HTMLInputElement;
    // 09:00 + 2h, in the browser's own timezone.
    const expected = new Date(Date.parse("2026-02-14T09:00:00Z") + 2 * 3600_000);
    const pad = (n: number) => String(n).padStart(2, "0");
    expect(begin.value).toBe(
      `${expected.getFullYear()}-${pad(expected.getMonth() + 1)}-${pad(expected.getDate())}T${pad(expected.getHours())}:${pad(expected.getMinutes())}`,
    );
  });

  it("rounds a duration the model could not store", async () => {
    detailReturns({}, { ...LJP, interventions: [] });
    const { user } = renderRoute("/kompass/excursions/3");
    await user.click(await screen.findByRole("button", { name: "Bearbeiten" }));
    await user.click(screen.getByRole("tab", { name: "LJP-Antrag" }));
    await user.click(await screen.findByRole("button", { name: "+ Programmpunkt" }));

    const dialog = within(await screen.findByRole("dialog"));
    const duration = dialog.getByLabelText(/Dauer/) as HTMLInputElement;
    await user.clear(duration);
    // 80 minutes as hours: three decimals, which DecimalField(4, 2) refuses.
    await user.type(duration, "1.333");
    await user.tab();
    expect(duration.value).toBe("1.33");

    await user.clear(duration);
    await user.type(duration, "250");
    await user.tab();
    expect(duration.value).toBe("99.99");
  });

  it("sends an entry without a duration as null and shows it as a dash", async () => {
    detailReturns({}, {
      ...LJP,
      interventions: [
        { id: 7, date_start: "2026-02-14T09:00:00Z", duration: null, activity: "Mittagspause" },
      ],
    });
    let created: Record<string, unknown> | null = null;
    server.use(
      http.patch(api("/api/members/excursions/3"), () => HttpResponse.json(EXCURSION)),
      http.patch(api("/api/members/ljp-proposals/4"), () => HttpResponse.json(LJP)),
      http.post(api("/api/members/ljp-proposals/4/interventions"), async ({ request }) => {
        created = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json({ id: 8 });
      }),
    );
    const { user } = renderRoute("/kompass/excursions/3");
    await user.click(await screen.findByRole("tab", { name: "LJP-Antrag" }));
    const row = (await screen.findByText("Mittagspause")).closest("tr") as HTMLElement;
    expect(within(row).getByText("—")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Bearbeiten" }));
    await user.click(screen.getByRole("tab", { name: "LJP-Antrag" }));
    await user.click(await screen.findByRole("button", { name: "+ Programmpunkt" }));
    const dialog = within(await screen.findByRole("dialog"));
    // The duration starts out empty and may stay so.
    expect((dialog.getByLabelText(/Dauer/) as HTMLInputElement).value).toBe("");
    await user.type(dialog.getByLabelText(/Aktion/), "Abendessen");
    await user.click(dialog.getByRole("button", { name: "Hinzufügen" }));
    await user.click(screen.getByRole("button", { name: "Speichern" }));

    await waitFor(() => expect(created).not.toBeNull());
    expect(created).toMatchObject({ activity: "Abendessen", duration: null });
  });

  it("adds, edits and removes a schedule entry", async () => {
    detailReturns({}, {
      ...LJP,
      interventions: [
        { id: 7, date_start: "2026-02-14T09:00:00Z", duration: 2, activity: "Materialkunde" },
      ],
    });
    let created: Record<string, unknown> | null = null;
    let patched: Record<string, unknown> | null = null;
    let deleted = false;
    server.use(
      http.patch(api("/api/members/excursions/3"), () => HttpResponse.json(EXCURSION)),
      http.patch(api("/api/members/ljp-proposals/4"), () => HttpResponse.json(LJP)),
      http.post(api("/api/members/ljp-proposals/4/interventions"), async ({ request }) => {
        created = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json({ id: 8 });
      }),
      http.patch(api("/api/members/interventions/7"), async ({ request }) => {
        patched = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json({ id: 7 });
      }),
      http.delete(api("/api/members/interventions/7"), () => {
        deleted = true;
        return new HttpResponse(null, { status: 204 });
      }),
    );
    const { user } = renderRoute("/kompass/excursions/3");
    await user.click(await screen.findByRole("button", { name: "Bearbeiten" }));
    await user.click(screen.getByRole("tab", { name: "LJP-Antrag" }));

    // Edit the existing row…
    const activity = await screen.findByDisplayValue("Materialkunde");
    await user.clear(activity);
    await user.type(activity, "Knotenkunde");

    // …and add a new one.
    await user.click(screen.getByRole("button", { name: "+ Programmpunkt" }));
    const dialog = within(await screen.findByRole("dialog"));
    // The start is prefilled with the end of the last entry, so it has to be
    // cleared before a different time can be typed.
    const begin = dialog.getByLabelText("Beginn") as HTMLInputElement;
    expect(begin.value).not.toBe("");
    await user.clear(begin);
    await user.type(begin, "2026-02-15T10:00");
    await user.clear(dialog.getByLabelText(/Dauer/));
    await user.type(dialog.getByLabelText(/Dauer/), "1.5");
    await user.type(dialog.getByLabelText(/Aktion/), "Standplatzbau");
    await user.click(dialog.getByRole("button", { name: "Hinzufügen" }));

    await user.click(screen.getByRole("button", { name: "Speichern" }));

    await waitFor(() => expect(created).not.toBeNull());
    expect(patched).toMatchObject({ activity: "Knotenkunde" });
    expect(created).toMatchObject({ activity: "Standplatzbau", duration: "1.5" });

    // Then remove the server-side row.
    await user.click(await screen.findByRole("button", { name: "Bearbeiten" }));
    await user.click(screen.getByRole("tab", { name: "LJP-Antrag" }));
    await user.click((await screen.findAllByRole("button", { name: "Entfernen" }))[0]);
    await user.click(screen.getByRole("button", { name: "Speichern" }));
    await waitFor(() => expect(deleted).toBe(true));
  });

  it("edits a schedule activity in a large dialog", async () => {
    detailReturns({}, {
      ...LJP,
      interventions: [
        { id: 7, date_start: "2026-02-14T09:00:00Z", duration: 2, activity: "Materialkunde" },
      ],
    });
    let patched: Record<string, unknown> | null = null;
    server.use(
      http.patch(api("/api/members/excursions/3"), () => HttpResponse.json(EXCURSION)),
      http.patch(api("/api/members/ljp-proposals/4"), () => HttpResponse.json(LJP)),
      http.patch(api("/api/members/interventions/7"), async ({ request }) => {
        patched = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json({ id: 7 });
      }),
    );
    const { user } = renderRoute("/kompass/excursions/3");
    await user.click(await screen.findByRole("button", { name: "Bearbeiten" }));
    await user.click(screen.getByRole("tab", { name: "LJP-Antrag" }));

    // The activity is a multi-line text area in the widest column, unlike the
    // narrow start and duration columns.
    const cell = (await screen.findByDisplayValue("Materialkunde")) as HTMLTextAreaElement;
    expect(cell.tagName).toBe("TEXTAREA");
    expect(cell.closest("td")).toHaveClass("schedule-activity");
    expect(screen.getByRole("columnheader", { name: "Beginn" })).toHaveClass("schedule-start");

    // Cancelling the dialog leaves the row as it was…
    const expand = screen.getByRole("button", {
      name: "Aktion / Methode im großen Fenster bearbeiten",
    });
    await user.click(expand);
    let dialog = within(await screen.findByRole("dialog", { name: "Aktion / Methode" }));
    await user.type(dialog.getByLabelText("Aktion / Methode"), " und Verworfenes");
    await user.click(dialog.getByRole("button", { name: "Abbrechen" }));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(cell.value).toBe("Materialkunde");

    // …applying it writes the longer text back to the row.
    await user.click(expand);
    dialog = within(await screen.findByRole("dialog", { name: "Aktion / Methode" }));
    const large = dialog.getByLabelText("Aktion / Methode") as HTMLTextAreaElement;
    expect(large.value).toBe("Materialkunde");
    // Opened with the caret after the text, so typing continues it.
    expect(large).toHaveFocus();
    expect(large.selectionStart).toBe("Materialkunde".length);
    await user.type(large, "{Enter}Seile, Karabiner und Gurte im Stationenbetrieb");
    await user.click(dialog.getByRole("button", { name: "Übernehmen" }));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(cell.value).toBe("Materialkunde\nSeile, Karabiner und Gurte im Stationenbetrieb");

    await user.click(screen.getByRole("button", { name: "Speichern" }));
    await waitFor(() =>
      expect(patched).toMatchObject({
        activity: "Materialkunde\nSeile, Karabiner und Gurte im Stationenbetrieb",
      }),
    );
  });

  it("edits the activity of an unsaved schedule entry in the large dialog", async () => {
    detailReturns({}, { ...LJP, interventions: [] });
    let created: Record<string, unknown> | null = null;
    server.use(
      http.patch(api("/api/members/excursions/3"), () => HttpResponse.json(EXCURSION)),
      http.patch(api("/api/members/ljp-proposals/4"), () => HttpResponse.json(LJP)),
      http.post(api("/api/members/ljp-proposals/4/interventions"), async ({ request }) => {
        created = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json({ id: 8 });
      }),
    );
    const { user } = renderRoute("/kompass/excursions/3");
    await user.click(await screen.findByRole("button", { name: "Bearbeiten" }));
    await user.click(screen.getByRole("tab", { name: "LJP-Antrag" }));

    await user.click(await screen.findByRole("button", { name: "+ Programmpunkt" }));
    let dialog = within(await screen.findByRole("dialog"));
    await user.type(dialog.getByLabelText("Beginn"), "2026-02-15T10:00");
    await user.type(dialog.getByLabelText(/Aktion/), "Standplatzbau");
    await user.click(dialog.getByRole("button", { name: "Hinzufügen" }));

    await user.click(
      screen.getByRole("button", { name: "Aktion / Methode im großen Fenster bearbeiten" }),
    );
    dialog = within(await screen.findByRole("dialog", { name: "Aktion / Methode" }));
    await user.type(dialog.getByLabelText("Aktion / Methode"), " an Bohrhaken");
    await user.click(dialog.getByRole("button", { name: "Übernehmen" }));
    expect(screen.getByDisplayValue("Standplatzbau an Bohrhaken")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Speichern" }));
    await waitFor(() => expect(created).toMatchObject({ activity: "Standplatzbau an Bohrhaken" }));
  });

  it("shows the schedule read-only outside edit mode", async () => {
    detailReturns({}, {
      ...LJP,
      interventions: [
        { id: 7, date_start: "2026-02-14T09:00:00Z", duration: 2, activity: "" },
      ],
    });
    const { user } = renderRoute("/kompass/excursions/3");
    await user.click(await screen.findByRole("tab", { name: "LJP-Antrag" }));

    // A schedule entry without an activity reads as an em dash.
    const panel = document.querySelector(".tab-panel:not([hidden])") as HTMLElement;
    await waitFor(() => expect(panel.textContent).toContain("—"));
  });

  it("says so when the proposal has no schedule yet", async () => {
    detailReturns({}, LJP);
    const { user } = renderRoute("/kompass/excursions/3");
    await user.click(await screen.findByRole("tab", { name: "LJP-Antrag" }));
    expect(await screen.findByText("Keine Programmpunkte.")).toBeInTheDocument();
  });

  it("surfaces a failing proposal lookup rather than swallowing it", async () => {
    server.use(
      http.get(api("/api/members/excursions/3"), () => HttpResponse.json(EXCURSION)),
      http.get(api("/api/members/excursions/3/participants"), () => HttpResponse.json([])),
      http.get(api("/api/members/excursions/3/ljp-proposal"), () =>
        new HttpResponse(null, { status: 500 }),
      ),
      http.get(api("/api/members/groups"), () => HttpResponse.json(GROUPS)),
      http.get(api("/api/members/"), () => HttpResponse.json(MEMBERS)),
      http.get(api("/api/members/activity-categories"), () =>
        HttpResponse.json(ACTIVITY_CATEGORIES),
      ),
      http.get(api("/api/members/excursion-options"), () => HttpResponse.json(OPTIONS)),
    );
    renderRoute("/kompass/excursions/3");
    // The page still renders; only the LJP section is missing its data.
    expect(await screen.findByText("39030 Südtirol")).toBeInTheDocument();
  });
});

/** A complete StatementOut; the Abrechnung tab stays mounted on every tab. */
const FULL_STATEMENT = {
    id: 1,
    title: "F26-01 Skifreizeit",
    status_display: "Entwurf",
    submitted: false,
    confirmed: false,
    is_valid: true,
    validity: 0,
    validity_display: "Gültig",
    transaction_issues: [],
    excursion: { id: 3, code: "F26-01", name: "Skifreizeit" },
    created_by: null,
    submitted_by: null,
    confirmed_by: null,
    subsidy_to: null,
    ljp_to: null,
    allowance_to: [],
    bills: [],
    total: 0,
    total_bills: 0,
    total_bills_theoretic: 0,
    total_bills_not_covered: 0,
    total_theoretic: 0,
    total_allowance: 0,
    allowance_per_yl: 0,
    allowances_paid: 0,
    total_subsidies: 0,
    subsidies_paid: 0,
    total_transportation: 0,
    transportation_per_yl: 0,
    total_nights: 0,
    nights_per_yl: 0,
    transfers: [],
    real_night_cost: 0,
    euro_per_km: 0.3,
    total_per_yl: 0,
    total_staff: 0,
    total_staff_paid: 0,
    theoretical_total_staff: 0,
    real_staff_count: 0,
    total_org_fee: 0,
    total_org_fee_theoretical: 0,
    paid_ljp_contributions: 0,
    short_description: "Skifreizeit",
    explanation: "",
    night_cost: 11,
    status: 0,
    submitted_date: null,
    confirmed_date: null,
  };

describe("activities — Ausfahrt Abrechnung", () => {
  it("has no statement tab: the statement is its own surface", async () => {
    detailReturns({ statement_id: 1 });
    renderRoute("/kompass/excursions/3");
    await screen.findByRole("button", { name: "Bearbeiten" });
    expect(screen.queryByRole("tab", { name: "Abrechnung" })).not.toBeInTheDocument();
  });

  it("opens the excursion's statement from the header", async () => {
    detailReturns({ statement_id: 1 });
    server.use(
      http.get(api("/api/finance/statements/1"), () => HttpResponse.json(FULL_STATEMENT)),
    );
    const { user } = renderRoute("/kompass/excursions/3");
    await user.click(await screen.findByRole("button", { name: "Abrechnung" }));

    expect(await screen.findByRole("button", { name: "Weiter bearbeiten" })).toBeInTheDocument();
  });

  it("starts a statement with this trip already chosen when there is none", async () => {
    detailReturns();
    server.use(http.get(api("/api/members/excursions"), () => HttpResponse.json([EXCURSION])));
    const { user } = renderRoute("/kompass/excursions/3");
    await user.click(await screen.findByRole("button", { name: "Abrechnung anlegen" }));

    // The flow opens on its first step, preselected — nothing is created until
    // the leader confirms it there.
    expect(
      await screen.findByRole("heading", { name: "Wofür ist diese Abrechnung?" }),
    ).toBeInTheDocument();
    expect(await screen.findByDisplayValue("Skifreizeit")).toBeInTheDocument();
  });

  it("offers no create button without the permission to start a statement", async () => {
    detailReturns({ permissions: denying("create_statement") });
    renderRoute("/kompass/excursions/3");
    await screen.findByRole("button", { name: "Zurück" });
    expect(screen.queryByRole("button", { name: "Abrechnung anlegen" })).not.toBeInTheDocument();
  });

  it("offers only the create button while the excursion has no statement", async () => {
    detailReturns();
    renderRoute("/kompass/excursions/3");
    await screen.findByRole("button", { name: "Abrechnung anlegen" });
    // The finance overview belongs to an existing statement.
    expect(screen.queryByRole("button", { name: "Finanzübersicht" })).not.toBeInTheDocument();
  });
});

describe("activities — Finanzübersicht", () => {
  const OVERVIEW = {
    statement_id: 1,
    excursion_name: "Skifreizeit",
    submitted: false,
    bills: [
      {
        short_description: "Verpflegung",
        explanation: "Einkauf",
        amount: 40,
        paid_by_name: "Anna Ärmel",
        paid_by_iban_valid: true,
      },
    ],
    total_bills_theoretic: 40,
    staff_count: 2,
    nights: 2,
    price_per_night: 11,
    nights_per_yl: 22,
    duration: 3,
    allowance_per_day: 10,
    allowance_per_yl: 30,
    kilometers_traveled: 420,
    means_of_transport: "Fahrgemeinschaften",
    euro_per_km: 0.3,
    transportation_per_yl: 126,
    allowances_paid: 60,
    real_staff_count: 2,
    allowance_to: [{ id: 42, name: "Anna Ärmel", iban_valid: true }],
    allowance_to_valid: true,
    subsidy_to: { id: 42, name: "Anna Ärmel", iban_valid: true },
    total_subsidies: 148,
    total_org_fee: 30,
    total_org_fee_theoretical: 30,
    org_fee: 5,
    old_participant_count: 2,
    ljp_to: { id: 42, name: "Anna Ärmel", iban_valid: true },
    ljp_contributions: 90,
    total_seminar_days: 3,
    ljp_participant_count: 8,
    theoretic_ljp_participant_count: 8,
    seminar_days: [{ day: "14.02.2026", total_duration: 6, sum_days: 1 }],
    total_relative_costs: -168,
  };

  function overviewReturns(overrides: Record<string, unknown> = {}) {
    detailReturns({ statement_id: 1 });
    server.use(
      http.get(api("/api/finance/statements/1"), () => HttpResponse.json(FULL_STATEMENT)),
      http.get(api("/api/finance/statements/1/overview"), () =>
        HttpResponse.json({ ...OVERVIEW, ...overrides }),
      ),
    );
  }

  it("estimates the costs and contributions", async () => {
    overviewReturns();
    const { user } = renderRoute("/kompass/excursions/3");
    await user.click(await screen.findByRole("button", { name: "Finanzübersicht" }));

    const dialog = within(await screen.findByRole("dialog"));
    expect(dialog.getByText("Verpflegung")).toBeInTheDocument();
    expect(dialog.getByText(/Erwartete Gesamtausgaben/)).toBeInTheDocument();
    // Once as a heading, once as a row in the summary table.
    expect(dialog.getAllByText("Organisationspauschale")).toHaveLength(2);
    expect(dialog.getByText(/Dokumentierte 3 Seminartage/)).toBeInTheDocument();
    expect(dialog.getByText("Zusammenfassung")).toBeInTheDocument();
    expect(dialog.getByText("2 Leiter*innen erhalten laut Richtlinien je:")).toBeInTheDocument();
  });

  it("names a single leader in the singular", async () => {
    overviewReturns({ staff_count: 1 });
    const { user } = renderRoute("/kompass/excursions/3");
    await user.click(await screen.findByRole("button", { name: "Finanzübersicht" }));
    const dialog = within(await screen.findByRole("dialog"));
    expect(dialog.getByText("1 Leiter*in erhält laut Richtlinien je:")).toBeInTheDocument();
  });

  it("shows an em dash for a bill nobody paid in the overview", async () => {
    overviewReturns({
      bills: [
        {
          short_description: "Verpflegung",
          explanation: "",
          amount: 40,
          paid_by_name: null,
          paid_by_iban_valid: false,
        },
      ],
    });
    const { user } = renderRoute("/kompass/excursions/3");
    await user.click(await screen.findByRole("button", { name: "Finanzübersicht" }));
    const dialog = within(await screen.findByRole("dialog"));
    expect(dialog.getAllByText("—").length).toBeGreaterThan(0);
    // The IBAN column reads as a tick or a cross, never as true/false.
    expect(dialog.getAllByText("✗").length).toBeGreaterThan(0);
  });

  it("names the gaps when nobody is set to receive the money", async () => {
    overviewReturns({
      allowances_paid: 0,
      allowance_to: [],
      allowance_to_valid: false,
      subsidy_to: null,
      ljp_to: null,
      total_org_fee: 0,
      theoretic_ljp_participant_count: 3,
      seminar_days: [],
    });
    const { user } = renderRoute("/kompass/excursions/3");
    await user.click(await screen.findByRole("button", { name: "Finanzübersicht" }));

    const dialog = within(await screen.findByRole("dialog"));
    expect(
      dialog.getByText("Keine Empfänger*innen der Aufwandsentschädigung."),
    ).toBeInTheDocument();
    expect(
      dialog.getByText(/Empfänger\*innen der Aufwandsentschädigung entsprechen nicht den/),
    ).toBeInTheDocument();
    expect(dialog.getByText("Keine Empfänger*in des Zuschusses.")).toBeInTheDocument();
    expect(dialog.getByText(/bislang keine\s+Empfänger\*in festgelegt/)).toBeInTheDocument();
    expect(dialog.getByText(/nur ab 5 Teilnehmenden möglich/)).toBeInTheDocument();
    // Only the summary row remains; the explanatory section is dropped.
    expect(dialog.getAllByText("Organisationspauschale")).toHaveLength(1);
  });


  it("never offers to submit: that belongs to the submission flow", async () => {
    overviewReturns({ submitted: false });
    const { user } = renderRoute("/kompass/excursions/3");
    await user.click(await screen.findByRole("button", { name: "Finanzübersicht" }));

    // The estimate is read-only even while the statement is still a draft.
    const dialog = within(await screen.findByRole("dialog"));
    expect(dialog.queryByRole("button", { name: "Einreichen" })).not.toBeInTheDocument();

    const closers = dialog.getAllByRole("button", { name: "Schließen" });
    await user.click(closers[closers.length - 1]);
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  });


  it("offers no finance overview without a statement", async () => {
    detailReturns();
    renderRoute("/kompass/excursions/3");
    await screen.findByText("39030 Südtirol");
    expect(screen.queryByRole("button", { name: "Finanzübersicht" })).not.toBeInTheDocument();
  });
});

describe("activities — Ausfahrt: remaining paths", () => {
  it("opens an excursion from its row and closes the create modal with ×", async () => {
    listReturns();
    detailReturns();
    const { user } = renderRoute("/kompass/excursions");

    await user.click(await screen.findByRole("button", { name: "Neue Ausfahrt" }));
    const dialog = await screen.findByRole("dialog");
    await user.click(within(dialog).getByRole("button", { name: "Schließen" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());

    await user.click(screen.getByText("Skifreizeit"));
    expect(await screen.findByRole("button", { name: "Bearbeiten" })).toBeInTheDocument();
  });

  it("passes an unparseable date through in the list", async () => {
    listReturns([{ ...BRIEF, date: "irgendwann" }]);
    renderRoute("/kompass/excursions");
    await screen.findByText("F26-01");
    expect(screen.getByText("irgendwann")).toBeInTheDocument();
  });

  it("copes with an API that sends null for every optional field", async () => {
    detailReturns({
      name: null,
      place: null,
      postcode: null,
      destination: null,
      description: null,
      date: null,
      end: null,
      kilometers_traveled: null,
      approval_comments: null,
      approved: null,
      difficulty_str: "",
      tour_type_str: "",
      tour_approach_str: "",
      approved_extra_youth_leader_count: null,
    });
    const { user } = renderRoute("/kompass/excursions/3");
    await user.click(await screen.findByRole("button", { name: "Bearbeiten" }));
    expect(screen.getAllByDisplayValue("").length).toBeGreaterThan(0);
  });

  it("sends null for the optional text fields cleared during an edit", async () => {
    useMe({ permissions: APPROVER });
    detailReturns({ postcode: "39030", description: "Drei Tage im Schnee." });
    let patched: Record<string, unknown> | null = null;
    server.use(
      http.patch(api("/api/members/excursions/3"), async ({ request }) => {
        patched = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json(EXCURSION);
      }),
    );
    const { user } = renderRoute("/kompass/excursions/3");
    await user.click(await screen.findByRole("button", { name: "Bearbeiten" }));
    await user.clear(screen.getByDisplayValue("39030"));
    const description = screen
      .getAllByRole("textbox")
      .find((el) => (el as HTMLTextAreaElement).value === "Drei Tage im Schnee.");
    if (description) await user.clear(description);
    await user.click(screen.getByRole("tab", { name: "Genehmigung" }));
    const panel = within(document.querySelector(".tab-panel:not([hidden])") as HTMLElement);
    await user.type(panel.getAllByRole("textbox")[0], "x");
    await user.clear(panel.getAllByRole("textbox")[0]);
    await user.click(screen.getByRole("button", { name: "Speichern" }));

    await waitFor(() => expect(patched).not.toBeNull());
    expect(patched).toMatchObject({ postcode: null, description: null });
  });

  it("names a nameless excursion by its code when deleting", async () => {
    useMe({ permissions: ["members.delete_global_freizeit"] });
    detailReturns({ name: "" });
    const { user } = renderRoute("/kompass/excursions/3");
    await user.click(await screen.findByRole("button", { name: "Löschen" }));
    expect(
      within(await screen.findByRole("dialog")).getByText(/„F26-01“ wirklich löschen\?/),
    ).toBeInTheDocument();
  });

  it("closes the schedule dialog with × and with Abbrechen", async () => {
    detailReturns({}, {
      id: 4,
      excursion_id: 3,
      title: "Sportklettern",
      category: 2,
      category_display: "",
      goal: 1,
      goal_display: "",
      not_bw_reason: null,
      not_bw_reason_display: null,
      goal_strategy: "",
      interventions: [],
    });
    const { user } = renderRoute("/kompass/excursions/3");
    await user.click(await screen.findByRole("button", { name: "Bearbeiten" }));
    await user.click(screen.getByRole("tab", { name: "LJP-Antrag" }));

    await user.click(await screen.findByRole("button", { name: "+ Programmpunkt" }));
    let dialog = await screen.findByRole("dialog");
    await user.type(within(dialog).getByLabelText(/Dauer/), "2");
    await user.click(within(dialog).getByRole("button", { name: "Abbrechen" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());

    await user.click(screen.getByRole("button", { name: "+ Programmpunkt" }));
    dialog = await screen.findByRole("dialog");
    await user.click(within(dialog).getByRole("button", { name: "Schließen" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  });

  it("edits a schedule entry's start and duration in the table", async () => {
    detailReturns({}, {
      id: 4,
      excursion_id: 3,
      title: "Sportklettern",
      category: 2,
      category_display: "",
      goal: 1,
      goal_display: "",
      not_bw_reason: null,
      not_bw_reason_display: null,
      goal_strategy: "",
      interventions: [
        { id: 7, date_start: "2026-02-14T09:00:00Z", duration: 2, activity: "Materialkunde" },
      ],
    });
    let patched: Record<string, unknown> | null = null;
    server.use(
      http.patch(api("/api/members/excursions/3"), () => HttpResponse.json(EXCURSION)),
      http.patch(api("/api/members/ljp-proposals/4"), () => HttpResponse.json({ id: 4 })),
      http.patch(api("/api/members/interventions/7"), async ({ request }) => {
        patched = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json({ id: 7 });
      }),
    );
    const { user } = renderRoute("/kompass/excursions/3");
    await user.click(await screen.findByRole("button", { name: "Bearbeiten" }));
    await user.click(screen.getByRole("tab", { name: "LJP-Antrag" }));

    const panel = within(document.querySelector(".tab-panel:not([hidden])") as HTMLElement);
    const start = panel.getByDisplayValue(/2026-02-14T/);
    await user.clear(start);
    await user.type(start, "2026-02-15T08:00");
    const duration = panel.getByDisplayValue("2");
    await user.clear(duration);
    await user.type(duration, "4");
    await user.click(screen.getByRole("button", { name: "Speichern" }));

    await waitFor(() => expect(patched).not.toBeNull());
    expect(patched).toMatchObject({ duration: "4" });
  });

  it("shows an em dash for a schedule entry with no start time", async () => {
    detailReturns({}, {
      id: 4,
      excursion_id: 3,
      title: "",
      category: 2,
      category_display: "",
      goal: 1,
      goal_display: "",
      not_bw_reason: null,
      not_bw_reason_display: null,
      goal_strategy: "",
      interventions: [{ id: 7, date_start: null, duration: 2, activity: "" }],
    });
    const { user } = renderRoute("/kompass/excursions/3");
    await user.click(await screen.findByRole("tab", { name: "LJP-Antrag" }));
    const panel = document.querySelector(".tab-panel:not([hidden])") as HTMLElement;
    await waitFor(() => expect(panel.textContent).toContain("—"));
  });
});

describe("activities — Ausfahrt: every field", () => {
  const LJP_FULL = {
    id: 4,
    excursion_id: 3,
    title: "Sportklettern",
    category: 2,
    category_display: "Themenorientierte Bildungsmaßnahme",
    goal: 1,
    goal_display: "Qualifizierung",
    goal_strategy: "Übungen am Fels",
    not_bw_reason: 1,
    not_bw_reason_display: "aufgrund der Lehrgangsinhalte",
    interventions: [],
  };

  it("carries every edited field into the PATCH", async () => {
    useMe({ permissions: APPROVER });
    detailReturns({}, LJP_FULL);
    let patched: Record<string, unknown> | null = null;
    let ljpPatched: Record<string, unknown> | null = null;
    server.use(
      http.patch(api("/api/members/excursions/3"), async ({ request }) => {
        patched = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json(EXCURSION);
      }),
      http.patch(api("/api/members/ljp-proposals/4"), async ({ request }) => {
        ljpPatched = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json(LJP_FULL);
      }),
    );
    const { user } = renderRoute("/kompass/excursions/3");
    await user.click(await screen.findByRole("button", { name: "Bearbeiten" }));

    // The Ausschreibung last: choosing an Art there makes the follow-up tabs
    // wait for a complete announcement; what was entered in them stays.
    for (const tab of ["Genehmigung", "LJP-Antrag", "Ausschreibung"]) {
      await user.click(screen.getByRole("tab", { name: tab }));
      const panel = document.querySelector(".tab-panel:not([hidden])") as HTMLElement;
      await fillEveryField(user, panel);
      await pickEverySelect(user, panel);
    }
    await user.click(screen.getByRole("button", { name: "Speichern" }));

    await waitFor(() => expect(patched).not.toBeNull());
    expect(patched).toMatchObject({
      name: "Text",
      place: "Text",
      postcode: "Text",
      destination: "Text",
      description: "Text",
      approval_comments: "Text",
      approved_extra_youth_leader_count: 3,
    });
    await waitFor(() => expect(ljpPatched).not.toBeNull());
    expect(ljpPatched).toMatchObject({
      title: "Text",
      goal_strategy: "Text",
      methods: "Text",
      pedagogical_goals: "Text",
      alpine_goals: "Text",
    });
  });

  it("shows an em dash for every optional field left empty", async () => {
    useMe({ permissions: [...DEFAULT_ME.permissions, "members.view_approval_excursion"] });
    detailReturns({
      name: "",
      place: "",
      postcode: "",
      destination: "",
      description: "",
      date: null,
      end: null,
      groups: [],
      jugendleiter: [],
      activity: [],
      kilometers_traveled: null,
      approval_comments: "",
      approved: null,
    });
    const { user } = renderRoute("/kompass/excursions/3");
    await screen.findByRole("button", { name: "Bearbeiten" });

    for (const tab of ["Ausschreibung", "Genehmigung"]) {
      await user.click(screen.getByRole("tab", { name: tab }));
      const panel = document.querySelector(".tab-panel:not([hidden])") as HTMLElement;
      expect(panel.textContent).toContain("—");
    }
  });
});

describe("activities — Ausfahrt: Ausschreibung in Schritten", () => {
  const tabNames = () => screen.getAllByRole("tab").map((t) => t.textContent);
  const openPanel = () =>
    within(document.querySelector(".tab-panel:not([hidden])") as HTMLElement);
  /** The select of the row labelled `label` in the open tab. */
  const selectOf = (label: string) =>
    openPanel()
      .getByText(label)
      .closest(".detail-row")!
      .querySelector(".ss-trigger") as HTMLElement;

  /** Everything a Kurs needs for its Ausschreibung, and nothing after it. */
  const COURSE = { kind: "course", course_level_id: 11 };

  function patchCaptured() {
    const sent: { body: Record<string, unknown> | null } = { body: null };
    server.use(
      http.patch(api("/api/members/excursions/3"), async ({ request }) => {
        sent.body = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json(EXCURSION);
      }),
    );
    return sent;
  }

  it("shows an excursion from before the kinds with what all kinds share", async () => {
    detailReturns();
    renderRoute("/kompass/excursions/3");
    await screen.findByRole("tab", { name: "Ausschreibung" });
    expect(await openPanel().findByText("Gipfel")).toBeInTheDocument();
    expect(tabNames()).toEqual([
      "Ausschreibung",
      "Genehmigung",
      "Teilnehmer*innen",
      "LJP-Antrag",
    ]);
    // Offered, the Ausschreibung carries a lock; the follow-up tabs do not.
    const locked = screen
      .getAllByRole("tab")
      .filter((t) => t.querySelector(".tab-lock"))
      .map((t) => t.textContent);
    expect(locked).toEqual(["Ausschreibung"]);
    expect(
      openPanel().getByText("Für den nächsten Schritt fehlt noch: Art."),
    ).toBeInTheDocument();
    expect(openPanel().queryByText("Kursstufe")).not.toBeInTheDocument();
    expect(openPanel().queryByText("Technik")).not.toBeInTheDocument();
    // The section's own fields sit in the Ausschreibung, in a sensible order.
    const labels = [...document.querySelectorAll(".tab-panel:not([hidden]) dt")].map(
      (dt) => dt.textContent,
    );
    expect(labels).toEqual([
      "Code",
      "Art *",
      "Titel",
      "Untertitel",
      "Sportart",
      "Termin",
      "Alternativer Termintext",
      "Veranstaltungsort oder Stützpunkt",
      "Zielort(e)",
      "Gruppen",
      "Leitung",
      "Beschreibung",
    ]);
    // Difficulty and travel are not asked here any more.
    expect(openPanel().queryByText("Schwierigkeit")).not.toBeInTheDocument();
    expect(openPanel().queryByText("Fahrgemeinschaften")).not.toBeInTheDocument();
  });

  it("asks PLZ and Ort in one row and shows a PLZ error under it", async () => {
    detailReturns({ postcode: "39030" });
    server.use(
      http.patch(api("/api/members/excursions/3"), () =>
        djangoValidation({ postcode: ["Die PLZ ist zu lang."] }),
      ),
    );
    const { user } = renderRoute("/kompass/excursions/3");
    expect(await screen.findByText("39030 Südtirol")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Bearbeiten" }));
    expect(openPanel().queryByText("PLZ", { selector: "dt" })).not.toBeInTheDocument();
    expect(openPanel().getByLabelText("PLZ")).toHaveValue("39030");
    expect(openPanel().getByLabelText("Ort")).toHaveValue("Südtirol");
    await user.click(screen.getByRole("button", { name: "Speichern" }));
    expect(await openPanel().findByText("Die PLZ ist zu lang.")).toBeInTheDocument();
  });

  it("names the destination so that several fit", async () => {
    detailReturns();
    const { user } = renderRoute("/kompass/excursions/3");
    await user.click(await screen.findByRole("button", { name: "Bearbeiten" }));
    expect(openPanel().getByText("Zielort(e)")).toBeInTheDocument();
    expect(openPanel().getByText(/durch Komma getrennt/)).toBeInTheDocument();
  });

  it("suggests Saison and Eventart from the termin and takes them on a click", async () => {
    detailReturns(COURSE);
    server.use(
      http.get(api("/api/members/excursion-options"), () =>
        HttpResponse.json([
          ...OPTIONS,
          { id: 18, kind: "season", name: "Winter", position: 1, active: true },
          { id: 19, kind: "event_type", name: "Mehrtagesevent", position: 1, active: true },
        ]),
      ),
    );
    const { user } = renderRoute("/kompass/excursions/3");
    await user.click(await screen.findByRole("button", { name: "Bearbeiten" }));
    await user.click(screen.getByRole("tab", { name: "Details" }));
    // 14. to 16. February: winter, and more than a weekend.
    expect(openPanel().getAllByText("Vorschlag:")).toHaveLength(2);
    expect(openPanel().getByText(/Winter übernehmen/)).toBeInTheDocument();
    await user.click(openPanel().getByRole("button", { name: "Vorschlag übernehmen: Winter" }));
    expect(selectOf("Saison/Programm *")).toHaveTextContent("Winter");
    expect(
      openPanel().queryByRole("button", { name: "Vorschlag übernehmen: Winter" }),
    ).not.toBeInTheDocument();
    await user.click(
      openPanel().getByRole("button", { name: "Vorschlag übernehmen: Mehrtagesevent" }),
    );
    expect(selectOf("Eventart")).toHaveTextContent("Mehrtagesevent");
  });

  it("suggests nothing its list does not offer", async () => {
    detailReturns(COURSE);
    const { user } = renderRoute("/kompass/excursions/3");
    await user.click(await screen.findByRole("button", { name: "Bearbeiten" }));
    await user.click(screen.getByRole("tab", { name: "Details" }));
    expect(openPanel().queryByText("Vorschlag:")).not.toBeInTheDocument();
  });

  it("suggests the LJP category from the sport and lets it be changed", async () => {
    detailReturns();
    let patched: Record<string, unknown> | null = null;
    server.use(
      http.patch(api("/api/members/excursions/3"), async ({ request }) => {
        patched = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json(EXCURSION);
      }),
    );
    const { user } = renderRoute("/kompass/excursions/3");
    // It sits with the LJP-Antrag; without its own, the excursion counts as its sport's.
    await user.click(await screen.findByRole("tab", { name: "LJP-Antrag" }));
    expect(await openPanel().findByText("wie die Sportart")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Bearbeiten" }));
    expect(openPanel().getByText(/Wird aus der Sportart vorgeschlagen/)).toBeInTheDocument();

    await user.click(screen.getByRole("tab", { name: "Ausschreibung" }));
    expect(openPanel().queryByText("LJP-Sportart")).not.toBeInTheDocument();
    await user.click(selectOf("Sportart"));
    await user.click(dropdown().getByRole("button", { name: "Skitour" }));
    await user.click(screen.getByRole("tab", { name: "LJP-Antrag" }));
    expect(selectOf("LJP-Sportart")).toHaveTextContent("Skibergsteigen");
    await user.click(selectOf("LJP-Sportart"));
    await user.click(dropdown().getByRole("button", { name: "Theorie" }));
    await user.click(screen.getByRole("button", { name: "Speichern" }));
    await waitFor(() => expect(patched).not.toBeNull());
    expect(patched).toMatchObject({ activity_ids: [2], ljp_category: "Theorie" });
  });

  it("takes a sport as free text and suggests Sonstiges for the LJP", async () => {
    detailReturns({ kind: "tour" });
    const sent = patchCaptured();
    const { user } = renderRoute("/kompass/excursions/3");
    await user.click(await screen.findByRole("button", { name: "Bearbeiten" }));
    // The sport is asked in the Details, with Technik and Kondition.
    expect(openPanel().queryByText(/Sportart/)).not.toBeInTheDocument();
    await user.click(screen.getByRole("tab", { name: "Details" }));
    await user.click(selectOf("Sportart *"));
    await user.click(dropdown().getByRole("button", { name: "Andere Sportart …" }));
    await user.type(openPanel().getByPlaceholderText("Sportart"), "Slackline");
    await user.click(screen.getByRole("button", { name: "Entwurf speichern" }));

    await waitFor(() => expect(sent.body).not.toBeNull());
    expect(sent.body).toMatchObject({
      activity_ids: [],
      sport_text: "Slackline",
      ljp_category: "Sonstiges",
    });
  });

  it("shows a sport given as free text", async () => {
    detailReturns({ kind: "tour", activity: [], sport_text: "Slackline" });
    const { user } = renderRoute("/kompass/excursions/3");
    await user.click(await screen.findByRole("tab", { name: "Details" }));
    expect(openPanel().getByText("Slackline")).toBeInTheDocument();
  });

  it("asks the LJP-Sportart under the title and offers the excursion's title", async () => {
    detailReturns();
    const { user } = renderRoute("/kompass/excursions/3");
    await user.click(await screen.findByRole("button", { name: "Bearbeiten" }));
    await user.click(screen.getByRole("tab", { name: "LJP-Antrag" }));
    const labels = [...document.querySelectorAll(".tab-panel:not([hidden]) dt")].map(
      (dt) => dt.textContent,
    );
    expect(labels.slice(0, 3)).toEqual(["Titel", "LJP-Sportart", "Kategorie"]);

    await user.click(
      openPanel().getByRole("button", { name: "Vorschlag übernehmen: Skifreizeit" }),
    );
    expect(openPanel().getByDisplayValue("Skifreizeit")).toBeInTheDocument();
    expect(openPanel().queryByText("Vorschlag:")).not.toBeInTheDocument();
  });

  it("shows the excursion's own LJP category", async () => {
    detailReturns({ ljp_category: "Theorie" });
    const { user } = renderRoute("/kompass/excursions/3");
    await user.click(await screen.findByRole("tab", { name: "LJP-Antrag" }));
    expect(await openPanel().findByText("Theorie")).toBeInTheDocument();
  });

  it("opens the follow-up tabs once a complete announcement is offered", async () => {
    detailReturns({ kind: "event" });
    let current: Record<string, unknown> = { ...EXCURSION, kind: "event" };
    server.use(
      http.get(api("/api/members/excursions/3"), () => HttpResponse.json(current)),
      http.patch(api("/api/members/excursions/3"), async ({ request }) => {
        current = { ...current, ...((await request.json()) as Record<string, unknown>) };
        return HttpResponse.json(current);
      }),
    );
    const tabs = () => screen.getAllByRole("tab").map((t) => t.textContent);
    const { user } = renderRoute("/kompass/excursions/3");
    await user.click(await screen.findByRole("tab", { name: "Organisation & Anmeldung" }));
    expect(tabs()).toEqual(["Ausschreibung", "Organisation & Anmeldung"]);
    expect(
      openPanel().getByText(
        "Für „Genehmigung“, „Teilnehmer*innen“ und den „LJP-Antrag“ fehlt noch: " +
          "Max. Teilnehmerzahl, Treffpunkt.",
      ),
    ).toBeInTheDocument();

    // Incomplete, it is saved as a draft.
    await user.click(screen.getByRole("button", { name: "Bearbeiten" }));
    expect(screen.getByRole("button", { name: "Entwurf speichern" })).toBeInTheDocument();
    await user.type(openPanel().getByRole("spinbutton"), "12");
    const [prices, , meetingPoint] = openPanel().getAllByRole("textbox");
    await user.type(prices, "20 €");
    await user.type(meetingPoint, "Bahnhof");
    // Complete, it can be offered; the follow-up tabs wait for that.
    expect(openPanel().getByText(/Nach „Anbieten“ folgen/)).toBeInTheDocument();
    expect(tabs()).toEqual(["Ausschreibung", "Organisation & Anmeldung"]);
    // Not offered yet: no lock.
    expect(document.querySelector(".tab-lock")).toBeNull();
    await user.click(screen.getByRole("button", { name: "Anbieten" }));
    expect(await screen.findByText("Angeboten.")).toBeInTheDocument();
    await waitFor(() =>
      expect(tabs()).toEqual([
        "Ausschreibung",
        "Organisation & Anmeldung",
        "Genehmigung",
        "Teilnehmer*innen",
        "LJP-Antrag",
      ]),
    );
    // The new tabs are marked until they are opened.
    const marked = () =>
      [...document.querySelectorAll(".tab.is-new")].map((t) => t.textContent);
    expect(marked()).toEqual(["Genehmigung", "Teilnehmer*innen", "LJP-Antrag"]);
    await user.click(screen.getByRole("tab", { name: "Genehmigung" }));
    expect(marked()).toEqual(["Teilnehmer*innen", "LJP-Antrag"]);
    // Once offered, a change is simply saved.
    await user.click(screen.getByRole("button", { name: "Bearbeiten" }));
    expect(screen.getByRole("button", { name: "Speichern" })).toBeInTheDocument();
  });

  it("names the button after the website once an offered excursion changes there", async () => {
    const OFFERED = {
      kind: "event",
      max_participants: 12,
      prices: "20 €",
      meeting_point: "Bahnhof",
    };
    // The approval comment is only shown, and editable, with the permissions for it.
    useMe({ permissions: APPROVER });
    detailReturns(OFFERED);
    server.use(
      http.patch(api("/api/members/excursions/3"), () =>
        HttpResponse.json({ ...EXCURSION, ...OFFERED }),
      ),
    );
    const { user } = renderRoute("/kompass/excursions/3");
    await user.click(await screen.findByRole("button", { name: "Bearbeiten" }));
    expect(screen.getByRole("button", { name: "Speichern" })).toBeInTheDocument();
    // Only the approval changes: a plain save.
    await user.click(screen.getByRole("tab", { name: "Genehmigung" }));
    await user.type(openPanel().getAllByRole("textbox")[0], "ok");
    expect(screen.getByRole("button", { name: "Speichern" })).toBeInTheDocument();
    // The price is on the website.
    await user.click(screen.getByRole("tab", { name: "Organisation & Anmeldung" }));
    await user.type(openPanel().getAllByRole("textbox")[0], " pro Person");
    await user.click(screen.getByRole("button", { name: "Webseite aktualisieren" }));
    expect(await screen.findByText("Webseitendaten aktualisiert.")).toBeInTheDocument();
  });

  it("saves a draft without a place", async () => {
    detailReturns({ kind: "event", place: "", postcode: "" });
    let patched: Record<string, unknown> | null = null;
    server.use(
      http.patch(api("/api/members/excursions/3"), async ({ request }) => {
        patched = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json(EXCURSION);
      }),
    );
    const { user } = renderRoute("/kompass/excursions/3");
    await user.click(await screen.findByRole("button", { name: "Bearbeiten" }));
    await user.click(screen.getByRole("button", { name: "Entwurf speichern" }));
    expect(await screen.findByText("Entwurf gespeichert.")).toBeInTheDocument();
    expect(patched).toMatchObject({ place: "" });
  });

  it("saves no draft without a leader", async () => {
    detailReturns({ kind: "event", place: "", postcode: "" });
    let patched: Record<string, unknown> | null = null;
    server.use(
      http.patch(api("/api/members/excursions/3"), async ({ request }) => {
        patched = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json(EXCURSION);
      }),
    );
    const { user } = renderRoute("/kompass/excursions/3");
    await user.click(await screen.findByRole("button", { name: "Bearbeiten" }));
    const leaders = openPanel()
      .getAllByRole("button")
      .filter((b) => /entfernen/i.test(b.getAttribute("aria-label") ?? ""));
    for (const remove of leaders) await user.click(remove);
    await user.click(screen.getByRole("button", { name: "Entwurf speichern" }));
    expect(await screen.findByText("Bitte mindestens eine Leitung eintragen.")).toBeInTheDocument();
    expect(patched).toBeNull();
  });

  it.each([
    [true, "Ja"],
    [false, "Nein"],
  ])("shows whether it is reachable by public transport (%s)", async (value, shown) => {
    detailReturns({
      kind: "event",
      max_participants: 12,
      prices: "20 €",
      meeting_point: "Bahnhof",
      public_transport: value,
    });
    const { user } = renderRoute("/kompass/excursions/3");
    await user.click(await screen.findByRole("tab", { name: "Organisation & Anmeldung" }));
    const row = openPanel().getByText("Öffentliche Anreise").closest("div") as HTMLElement;
    expect(within(row).getByText(shown)).toBeInTheDocument();
  });

  it("asks for the Stützpunkt", async () => {
    detailReturns({ kind: "event", place: "" });
    renderRoute("/kompass/excursions/3");
    await screen.findByRole("tab", { name: "Ausschreibung" });
    expect(await openPanel().findByText("Veranstaltungsort oder Stützpunkt *")).toBeInTheDocument();
    expect(
      openPanel().getByText(/fehlt noch: Veranstaltungsort oder Stützpunkt\./),
    ).toBeInTheDocument();
  });

  it("shows the booking status and a placeholder registration link", async () => {
    detailReturns({
      kind: "event",
      max_participants: 10,
      participant_count: 8,
      booking_status: "few",
      prices: "frei",
      meeting_point: "Halle",
    });
    const { user } = renderRoute("/kompass/excursions/3");
    await user.click(await screen.findByRole("tab", { name: "Organisation & Anmeldung" }));
    expect(openPanel().getByText("wenige frei (8 von 10 Plätzen belegt)")).toBeInTheDocument();
    expect(openPanel().getByText(/\/anmeldung\/F26-01$/)).toBeInTheDocument();
    expect(openPanel().getByText(/Platzhalter/)).toBeInTheDocument();
  });

  it("opens the Details of a Kurs once its Ausschreibung is complete", async () => {
    detailReturns(COURSE);
    const { user } = renderRoute("/kompass/excursions/3");
    await screen.findByRole("tab", { name: "Details" });
    expect(screen.queryByRole("tab", { name: "Organisation & Anmeldung" })).not.toBeInTheDocument();
    expect(openPanel().getByText("Kursstufe *")).toBeInTheDocument();
    expect(openPanel().getByText("Einsteiger")).toBeInTheDocument();
    expect(openPanel().queryByText("Technik")).not.toBeInTheDocument();

    await user.click(screen.getByRole("tab", { name: "Details" }));
    expect(
      openPanel().getByText(
        "Für „Organisation & Anmeldung“ fehlt noch: Saison/Programm, Kursziel, Inhalte, " +
          "Voraussetzungen, Ausrüstung.",
      ),
    ).toBeInTheDocument();
    expect(openPanel().queryByText(/Höhenmeter/)).not.toBeInTheDocument();
  });

  it("opens Organisation & Anmeldung once the Details are complete", async () => {
    detailReturns({
      ...COURSE,
      season_id: 14,
      course_goal: "**Sicher** vorsteigen",
      course_content: "Seiltechnik",
      prerequisites: "Toprope",
      equipment: "Gurt",
      max_participants: 8,
    });
    const { user } = renderRoute("/kompass/excursions/3");
    await user.click(await screen.findByRole("tab", { name: "Details" }));
    // Long texts are shown formatted.
    expect(openPanel().getByText("Sicher").tagName).toBe("STRONG");
    await user.click(screen.getByRole("tab", { name: "Organisation & Anmeldung" }));
    expect(openPanel().getByText("8")).toBeInTheDocument();
    expect(openPanel().getByText("Max. Teilnehmerzahl *")).toBeInTheDocument();

    // While editing, the finished Details point on to the organisation.
    await user.click(screen.getByRole("button", { name: "Bearbeiten" }));
    await user.click(screen.getByRole("tab", { name: "Details" }));
    expect(openPanel().getByText(/„Details“ ist vollständig, weiter mit/)).toBeInTheDocument();
    await user.click(openPanel().getByRole("button", { name: "Organisation & Anmeldung" }));
    expect(screen.getByRole("tab", { name: "Organisation & Anmeldung" })).toHaveAttribute(
      "aria-selected",
      "true",
    );
  });

  it("inserts text blocks and offers only with the required ones unchanged", async () => {
    const block = (over: Record<string, unknown>) => ({
      field: "prices",
      text: "",
      required: false,
      position: 0,
      active: true,
      ...over,
    });
    // Not offered yet: the Teilnehmerzahl is still open (Preise are optional).
    detailReturns({ kind: "event", max_participants: null, prices: "", meeting_point: "Halle" });
    server.use(
      http.get(api("/api/members/excursion-text-blocks"), () =>
        HttpResponse.json([
          block({ id: 1, title: "Mitgliedspreise", text: "Mitglieder 10 €", required: true }),
          block({ id: 2, field: "travel_notes", title: "Bahn", text: "Mit der S-Bahn." }),
          block({ id: 4, field: "travel_notes", title: "Alt", active: false }),
        ]),
      ),
    );
    const { user } = renderRoute("/kompass/excursions/3");
    await user.click(await screen.findByRole("button", { name: "Bearbeiten" }));
    await user.click(screen.getByRole("tab", { name: "Organisation & Anmeldung" }));
    const area = (label: string) =>
      openPanel().getByText(label).closest(".detail-row")!.querySelector("textarea")!;
    await user.type(openPanel().getByRole("spinbutton"), "12");
    expect(
      openPanel().getByText(/fehlt noch: Preise: „Mitgliedspreise“\./),
    ).toBeInTheDocument();
    // Only the active blocks are offered.
    expect(
      openPanel().getByRole("button", { name: "Textbaustein einfügen: Bahn" }),
    ).toBeInTheDocument();
    expect(openPanel().queryByRole("button", { name: /Alt/ })).not.toBeInTheDocument();

    await user.click(
      openPanel().getByRole("button", { name: "Textbaustein einfügen: Mitgliedspreise" }),
    );
    expect(area("Preise")).toHaveValue("Mitglieder 10 €");
    expect(
      openPanel().queryByRole("button", { name: /Mitgliedspreise/ }),
    ).not.toBeInTheDocument();
    expect(openPanel().queryByText(/fehlt noch/)).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Anbieten" })).toBeInTheDocument();

    // A block that is not required may be changed once it is in.
    await user.type(area("Anreisehinweise"), "Treffpunkt Gleis 1.");
    await user.click(openPanel().getByRole("button", { name: "Textbaustein einfügen: Bahn" }));
    expect(area("Anreisehinweise")).toHaveValue("Treffpunkt Gleis 1.\n\nMit der S-Bahn.");
    await user.type(area("Anreisehinweise"), " Ab 8 Uhr.");
    expect(screen.getByRole("button", { name: "Anbieten" })).toBeInTheDocument();

    // A required one has to stay as it is; added text around it is fine.
    await user.type(area("Preise"), " Kinder frei.");
    expect(screen.getByRole("button", { name: "Anbieten" })).toBeInTheDocument();
    await user.clear(area("Preise"));
    await user.type(area("Preise"), "Mitglieder 12 €");
    expect(
      openPanel().getByText(/fehlt noch: Preise: „Mitgliedspreise“\./),
    ).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Entwurf speichern" })).toBeInTheDocument();
  });

  it("goes straight from the Ausschreibung to the organisation for a Veranstaltung", async () => {
    detailReturns({ kind: "event", activity: [] });
    renderRoute("/kompass/excursions/3");
    await screen.findByRole("tab", { name: "Organisation & Anmeldung" });
    expect(screen.queryByRole("tab", { name: "Details" })).not.toBeInTheDocument();
    // A Veranstaltung has no sport.
    expect(openPanel().queryByText(/Sportart/)).not.toBeInTheDocument();
  });

  it("opens the next step while editing, as the last missing field is filled", async () => {
    detailReturns({ kind: "tour", description: "" });
    const { user } = renderRoute("/kompass/excursions/3");
    await user.click(await screen.findByRole("button", { name: "Bearbeiten" }));
    expect(screen.queryByRole("tab", { name: "Details" })).not.toBeInTheDocument();
    expect(
      openPanel().getByText("Für „Details“ fehlt noch: Beschreibung."),
    ).toBeInTheDocument();

    const description = openPanel()
      .getAllByRole("textbox")
      .find((el) => el.tagName === "TEXTAREA") as HTMLElement;
    await user.type(description, "Zwei Tage am Fels");
    const details = await screen.findByRole("tab", { name: "Details" });
    // The new tab is marked, and the finished step points to it.
    expect(details).toHaveClass("is-new");
    expect(openPanel().getByText(/„Ausschreibung“ ist vollständig, weiter mit/)).toBeInTheDocument();
    await user.click(openPanel().getByRole("button", { name: "Details" }));
    expect(details).toHaveAttribute("aria-selected", "true");
    expect(details).not.toHaveClass("is-new");
  });

  it("offers a list's active entries and keeps an inactive one already chosen", async () => {
    detailReturns({ kind: "tour", technique_id: 17 });
    const { user } = renderRoute("/kompass/excursions/3");
    await user.click(await screen.findByRole("tab", { name: "Details" }));
    expect(await openPanel().findByText("alt")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Bearbeiten" }));
    await user.click(selectOf("Technik"));
    const offered = [...document.querySelectorAll(".ms-dropdown .ms-opt")].map((o) =>
      o.textContent?.replace("✓", ""),
    );
    expect(offered).toEqual(["—", "mittel", "alt"]);
    expect(offered).not.toContain("Einsteiger");
  });

  it("saves the announcement with ids, numbers and empty values", async () => {
    detailReturns({ kind: "tour", distance: 12 });
    const sent = patchCaptured();
    const { user } = renderRoute("/kompass/excursions/3");
    await user.click(await screen.findByRole("button", { name: "Bearbeiten" }));

    await user.click(screen.getByRole("tab", { name: "Details" }));
    await user.click(selectOf("Technik"));
    await user.click(dropdown().getByRole("button", { name: "mittel" }));
    const [distance, duration] = openPanel().getAllByRole("spinbutton");
    // Höhenmeter are whole metres: anything but digits is dropped.
    const elevation = openPanel()
      .getByText("Höhenmeter pro Etappe")
      .closest(".detail-row")!
      .querySelector("input") as HTMLInputElement;
    expect(distance).toHaveClass("no-spin");
    await user.type(elevation, "1200.5");
    expect(elevation).toHaveValue("12005");
    await user.clear(elevation);
    await user.type(elevation, "1200");
    await user.clear(distance);
    await user.type(duration, "4");
    await user.click(screen.getByRole("button", { name: "Entwurf speichern" }));

    await waitFor(() => expect(sent.body).not.toBeNull());
    expect(sent.body).toMatchObject({
      kind: "tour",
      technique_id: 12,
      fitness_id: null,
      elevation_gain: 1200,
      distance: null,
      stage_duration: 4,
      max_participants: null,
      public_transport: null,
      with_time: true,
    });
  });

  it("takes over the venue's postcode and place", async () => {
    detailReturns({ kind: "event", place: "Tirol", postcode: "6020" });
    const sent = patchCaptured();
    const { user } = renderRoute("/kompass/excursions/3");
    await user.click(await screen.findByRole("button", { name: "Bearbeiten" }));
    // Without a venue, the Stützpunkt is typed in.
    const choice = () => selectOf("Veranstaltungsort oder Stützpunkt *");
    expect(choice()).toHaveTextContent("Eigener Stützpunkt …");
    // A venue without a place leaves the Stützpunkt as it is, to be typed.
    await user.click(choice());
    await user.click(dropdown().getByRole("button", { name: "Wiese" }));
    expect(openPanel().getByLabelText("Ort")).toHaveValue("Tirol");
    // A venue with a place brings it along instead.
    await user.click(choice());
    await user.click(dropdown().getByRole("button", { name: "Kletterhalle" }));
    expect(openPanel().queryByLabelText("Ort")).not.toBeInTheDocument();
    expect(
      openPanel().getByText("PLZ / Ort aus dem Veranstaltungsort: 70376 Stuttgart"),
    ).toBeInTheDocument();
    // Back to an own Stützpunkt, the place stays there to be changed.
    await user.click(choice());
    await user.click(dropdown().getByRole("button", { name: "Eigener Stützpunkt …" }));
    expect(openPanel().getByLabelText("Ort")).toHaveValue("Stuttgart");
    await user.click(choice());
    await user.click(dropdown().getByRole("button", { name: "Kletterhalle" }));
    await user.click(screen.getByRole("button", { name: /speichern|Webseite aktualisieren/i }));

    await waitFor(() => expect(sent.body).not.toBeNull());
    expect(sent.body).toMatchObject({ venue_id: 16, place: "Stuttgart", postcode: "70376" });
  });

  it("stores a date without a time of day as the whole day", async () => {
    detailReturns({ kind: "event" });
    const sent = patchCaptured();
    const { user } = renderRoute("/kompass/excursions/3");
    await user.click(await screen.findByRole("button", { name: "Bearbeiten" }));
    const [startTime, endTime] = openPanel().getAllByLabelText("Uhrzeit");
    expect(openPanel().getByLabelText("Von")).toHaveAttribute("type", "date");
    await user.clear(startTime);
    await user.clear(endTime);
    await user.click(screen.getByRole("button", { name: "Entwurf speichern" }));

    await waitFor(() => expect(sent.body).not.toBeNull());
    const start = new Date(String(sent.body!.date));
    const end = new Date(String(sent.body!.end));
    expect(sent.body!.with_time).toBe(false);
    expect([start.getHours(), start.getMinutes()]).toEqual([0, 0]);
    expect([end.getHours(), end.getMinutes()]).toEqual([23, 59]);
  });

  it("keeps the times of day that are given", async () => {
    detailReturns({ kind: "event", with_time: false });
    const sent = patchCaptured();
    const { user } = renderRoute("/kompass/excursions/3");
    await user.click(await screen.findByRole("button", { name: "Bearbeiten" }));
    const [startTime] = openPanel().getAllByLabelText("Uhrzeit");
    expect(startTime).toHaveValue("");
    await user.type(startTime, "09:30");
    await user.click(screen.getByRole("button", { name: "Entwurf speichern" }));

    await waitFor(() => expect(sent.body).not.toBeNull());
    const start = new Date(String(sent.body!.date));
    const end = new Date(String(sent.body!.end));
    expect(sent.body!.with_time).toBe(true);
    expect([start.getHours(), start.getMinutes()]).toEqual([9, 30]);
    // An end without its own time still runs to the end of its day.
    expect([end.getHours(), end.getMinutes()]).toEqual([23, 59]);
  });

  it("shows a whole-day excursion without times", async () => {
    detailReturns({ with_time: false, date: "2026-02-14T00:00:00", end: "2026-02-14T23:59:00" });
    renderRoute("/kompass/excursions/3");
    await screen.findByRole("tab", { name: "Ausschreibung" });
    expect(await openPanel().findByText("14.2.2026")).toBeInTheDocument();
  });

  it("shows the offer from the kind and the tour type", async () => {
    detailReturns({ kind: "tour", tour_type: 1, tour_type_str: "Führungstour" });
    renderRoute("/kompass/excursions/3");
    await screen.findByRole("tab", { name: "Ausschreibung" });
    expect(await openPanel().findByText("Führungstour")).toBeInTheDocument();
  });

  it("sets the kind and the tour type with one choice", async () => {
    detailReturns({ kind: "tour" });
    let patched: Record<string, unknown> | null = null;
    server.use(
      http.patch(api("/api/members/excursions/3"), async ({ request }) => {
        patched = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json(EXCURSION);
      }),
    );
    const { user } = renderRoute("/kompass/excursions/3");
    await user.click(await screen.findByRole("button", { name: "Bearbeiten" }));
    expect(selectOf("Art *")).toHaveTextContent("Gemeinschaftstour");
    expect(screen.queryByText("Tourtyp")).not.toBeInTheDocument();

    await user.click(selectOf("Art *"));
    const offered = [...document.querySelectorAll(".ms-dropdown .ms-opt")].map((o) =>
      o.textContent?.replace("✓", ""),
    );
    expect(offered).toEqual([
      "Gemeinschaftstour",
      "Ausbildung: Kurs",
      "Ausbildung: Tour",
      "Führungstour",
      "Veranstaltung",
    ]);
    await user.click(dropdown().getByRole("button", { name: "Ausbildung: Kurs" }));
    // A Kurs asks for its Kursstufe, which a tour does not.
    expect(openPanel().getByText("Kursstufe *")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Entwurf speichern" }));
    await waitFor(() => expect(patched).not.toBeNull());
    expect(patched).toMatchObject({ kind: "course", tour_type: 2 });
  });

  it("keeps the tour type when an excursion becomes a Veranstaltung", async () => {
    detailReturns({ kind: "tour", tour_type: 1, tour_type_str: "Führungstour" });
    let patched: Record<string, unknown> | null = null;
    server.use(
      http.patch(api("/api/members/excursions/3"), async ({ request }) => {
        patched = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json(EXCURSION);
      }),
    );
    const { user } = renderRoute("/kompass/excursions/3");
    await user.click(await screen.findByRole("button", { name: "Bearbeiten" }));
    await user.click(selectOf("Art *"));
    await user.click(dropdown().getByRole("button", { name: "Veranstaltung" }));
    await user.click(screen.getByRole("button", { name: "Entwurf speichern" }));
    await waitFor(() => expect(patched).not.toBeNull());
    expect(patched).toMatchObject({ kind: "event", tour_type: 1 });
  });

  it("explains the tour types in the DAV's order", async () => {
    detailReturns();
    const { user } = renderRoute("/kompass/excursions/3");
    await user.click(await screen.findByRole("button", { name: "Bearbeiten" }));
    const items = [...document.querySelectorAll(".tour-type-help li strong")].map(
      (s) => s.textContent,
    );
    expect(items).toEqual([
      "Gemeinschaftstour:",
      "Ausbildung:",
      "Führungstour:",
      "Veranstaltung:",
    ]);
    expect(openPanel().getByText(/auf eigene Verantwortung/)).toBeInTheDocument();
  });
});
