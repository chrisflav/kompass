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
const ACTIVITY_CATEGORIES = [{ id: 1, name: "Klettern" }];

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
};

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
    listReturns([
      BRIEF,
      { ...BRIEF, id: 4, code: "F26-02", name: "", place: "", approved: null },
      { ...BRIEF, id: 5, code: "F26-03", approved: false },
    ]);
    const { user } = renderRoute("/kompass/excursions");
    await screen.findByText("F26-01");
    await sortByEveryColumn(user);
    expect(screen.getAllByRole("row")).toHaveLength(4);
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

  it("creates an excursion, sending choices as numbers and dates as ISO", async () => {
    listReturns();
    let body: Record<string, unknown> | null = null;
    server.use(
      http.post(api("/api/members/excursions"), async ({ request }) => {
        body = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json(EXCURSION);
      }),
    );
    detailReturns();
    const { user } = renderRoute("/kompass/excursions");
    await user.click(await screen.findByRole("button", { name: "Neue Ausfahrt" }));

    const dialog = within(await screen.findByRole("dialog"));
    await user.type(dialog.getByLabelText("Aktivität"), "Skifreizeit");
    await user.type(dialog.getByLabelText(/Stützpunkt/), "Südtirol");
    await user.type(dialog.getByLabelText("Von"), "2026-02-14T08:00");
    await user.click(dialog.getByRole("button", { name: "Schwierigkeit" }));
    await user.click(dropdown().getByRole("button", { name: "schwer" }));
    await user.click(dialog.getByRole("button", { name: "Tourtyp" }));
    await user.click(dropdown().getByRole("button", { name: "Ausbildung" }));
    await user.click(dialog.getByRole("button", { name: "+ Gruppe hinzufügen…" }));
    await user.click(dropdown().getByRole("button", { name: "Klettergruppe" }));
    // Whoever creates the excursion leads it, until the field says otherwise.
    const leaders = within(dialog.getByRole("group", { name: "Leiter*innen" }));
    expect(leaders.getByRole("button", { name: "Hannah Beckers entfernen" })).toBeInTheDocument();
    await user.click(dialog.getByRole("button", { name: "+ Leiter*in hinzufügen…" }));
    await user.click(dropdown().getByRole("button", { name: "Anna Ärmel" }));
    await user.click(dialog.getByRole("button", { name: "Anlegen" }));

    await waitFor(() => expect(body).not.toBeNull());
    expect(body).toMatchObject({
      name: "Skifreizeit",
      place: "Südtirol",
      difficulty: 3,
      tour_type: 2,
      group_ids: [5],
      jugendleiter_ids: [7, 42],
      activity_ids: [],
      // An empty "Bis" is null, and "Von" becomes a full ISO timestamp.
      end: null,
    });
    expect(String(body!.date)).toMatch(/^\d{4}-\d{2}-\d{2}T/);
    expect(await screen.findByText("Ausfahrt angelegt.")).toBeInTheDocument();
  });

  it("opens the create form with the member list's selection as participants", async () => {
    listReturns();
    let body: Record<string, unknown> | null = null;
    server.use(
      http.post(api("/api/members/excursions"), async ({ request }) => {
        body = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json(EXCURSION);
      }),
    );
    detailReturns();
    // "Ausfahrt aus Auswahl" hands the selection over as ?members=.
    const { user } = renderRoute("/kompass/excursions?members=42,43");

    const dialog = within(await screen.findByRole("dialog"));
    const participants = within(dialog.getByRole("group", { name: "Teilnehmende" }));
    expect(participants.getByRole("button", { name: "Anna Ärmel entfernen" })).toBeInTheDocument();
    await user.click(participants.getByRole("button", { name: "Mila Nowak entfernen" }));
    await user.type(dialog.getByLabelText("Aktivität"), "Aus Auswahl");
    await user.click(dialog.getByRole("button", { name: "Anlegen" }));

    await waitFor(() => expect(body).not.toBeNull());
    expect(body).toMatchObject({ name: "Aus Auswahl", participant_ids: [42] });
    expect(await screen.findByText("Ausfahrt angelegt.")).toBeInTheDocument();
  });

  it("searches every member for the create form's participants, as the admin's inline did", async () => {
    listReturns();
    detailReturns();
    const searches: URLSearchParams[] = [];
    let body: Record<string, unknown> | null = null;
    server.use(
      // The user may list no one; the search still finds every member.
      http.get(api("/api/members/"), () => HttpResponse.json([])),
      memberRefsFrom([...MEMBERS, { id: 50, name: "Zora Zett" }], searches),
      http.post(api("/api/members/excursions"), async ({ request }) => {
        body = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json(EXCURSION);
      }),
    );
    const { user } = renderRoute("/kompass/excursions");
    await user.click(await screen.findByRole("button", { name: "Neue Ausfahrt" }));
    const dialog = within(await screen.findByRole("dialog"));
    const participants = within(dialog.getByRole("group", { name: "Teilnehmende" }));
    // No search before the picker opens.
    expect(searches).toHaveLength(0);
    await user.click(participants.getByRole("button", { name: "+ Teilnehmer*in hinzufügen…" }));
    await user.keyboard("zett");
    await user.click(await dropdown().findByRole("button", { name: "Zora Zett" }));
    await user.keyboard("mila");
    await waitFor(() => expect(dropdown().queryByRole("button", { name: /Zora/ })).toBeNull());
    await user.click(dropdown().getByRole("button", { name: "Mila Nowak" }));
    await user.click(participants.getByRole("button", { name: "Suche schließen" }));

    // Zora is no longer among the matches, and still named.
    expect(participants.getByRole("button", { name: "Zora Zett entfernen" })).toBeInTheDocument();
    expect(searches.map((p) => p.get("q"))).toContain("mila");
    // A new excursion's search names no list.
    expect(searches.every((p) => !p.has("excursion_id") && !p.has("notelist_id"))).toBe(true);
    await user.type(dialog.getByLabelText("Aktivität"), "Für alle");
    await user.click(dialog.getByRole("button", { name: "Anlegen" }));
    await waitFor(() => expect(body).not.toBeNull());
    expect(body).toMatchObject({ participant_ids: [50, 43] });
  });

  it("shows a refused participant on the create form", async () => {
    listReturns();
    server.use(
      http.post(api("/api/members/excursions"), () =>
        djangoValidation({ participant_ids: ["Unbekannte Mitglieder: 43"] }),
      ),
    );
    const { user } = renderRoute("/kompass/excursions?members=43");
    const dialog = within(await screen.findByRole("dialog"));
    await user.click(dialog.getByRole("button", { name: "Anlegen" }));
    // On the field as well as in the toast.
    expect(await screen.findAllByText("Unbekannte Mitglieder: 43")).toHaveLength(2);
  });

  it("drops the selection once the pre-filled create form is closed", async () => {
    listReturns();
    const { user } = renderRoute("/kompass/excursions?members=42");
    const dialog = within(await screen.findByRole("dialog"));
    await user.click(dialog.getByRole("button", { name: "Abbrechen" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    // A new excursion afterwards starts without participants.
    await user.click(screen.getByRole("button", { name: "Neue Ausfahrt" }));
    const again = within(await screen.findByRole("dialog"));
    const participants = within(again.getByRole("group", { name: "Teilnehmende" }));
    expect(participants.queryByRole("button", { name: /entfernen/ })).not.toBeInTheDocument();
  });

  it("opens the create form from the start page's ?new=1, and drops it once closed", async () => {
    listReturns();
    const { user } = renderRoute("/kompass/excursions?new=1");
    const dialog = within(await screen.findByRole("dialog", { name: "Neue Ausfahrt" }));
    await user.click(dialog.getByRole("button", { name: "Abbrechen" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    expect(currentUrl()).toBe("/kompass/excursions");
  });

  it("ignores ?new=1 without the create permission", async () => {
    useMe({ capabilities: NO_CAPABILITIES });
    listReturns();
    renderRoute("/kompass/excursions?new=1");
    await screen.findByText("F26-01");
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("ignores a selection without the create permission", async () => {
    useMe({ capabilities: NO_CAPABILITIES });
    listReturns();
    renderRoute("/kompass/excursions?members=42");
    await screen.findByText("F26-01");
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("keeps the picked groups and leaders when their field is clicked", async () => {
    // Feedback #13: the pickers sat inside the field's <label>, so a click on
    // its caption or on a picked name "activated" the first badge's remove ×.
    listReturns();
    let body: Record<string, unknown> | null = null;
    server.use(
      http.post(api("/api/members/excursions"), async ({ request }) => {
        body = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json(EXCURSION);
      }),
    );
    detailReturns();
    const { user } = renderRoute("/kompass/excursions");
    await user.click(await screen.findByRole("button", { name: "Neue Ausfahrt" }));

    const dialog = within(await screen.findByRole("dialog"));
    await user.type(dialog.getByLabelText("Aktivität"), "Skifreizeit");
    await user.click(dialog.getByRole("button", { name: "+ Gruppe hinzufügen…" }));
    await user.click(dropdown().getByRole("button", { name: "Klettergruppe" }));
    await user.click(dropdown().getByRole("button", { name: "Bouldergruppe" }));
    await user.click(dialog.getByRole("button", { name: "+ Leiter*in hinzufügen…" }));
    await user.click(dropdown().getByRole("button", { name: "Anna Ärmel" }));
    await user.click(dialog.getByLabelText("Aktivität"));

    const groups = within(dialog.getByRole("group", { name: "Gruppen" }));
    const leaders = within(dialog.getByRole("group", { name: "Leiter*innen" }));
    // Clicks on the field's caption and on a picked name leave the picks alone.
    await user.click(dialog.getByText("Gruppen"));
    await user.click(groups.getByText("Klettergruppe"));
    await user.click(dialog.getByText("Leiter*innen"));
    await user.click(leaders.getByText("Anna Ärmel"));
    expect(groups.getByRole("button", { name: "Klettergruppe entfernen" })).toBeInTheDocument();
    expect(groups.getByRole("button", { name: "Bouldergruppe entfernen" })).toBeInTheDocument();
    expect(leaders.getByRole("button", { name: "Anna Ärmel entfernen" })).toBeInTheDocument();

    await user.click(dialog.getByRole("button", { name: "Anlegen" }));
    await waitFor(() => expect(body).not.toBeNull());
    expect(body).toMatchObject({ group_ids: [5, 6], jugendleiter_ids: [7, 42] });
  });

  it("creates an excursion without its creator as leader once removed", async () => {
    listReturns();
    let body: Record<string, unknown> | null = null;
    server.use(
      http.post(api("/api/members/excursions"), async ({ request }) => {
        body = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json(EXCURSION);
      }),
    );
    detailReturns();
    const { user } = renderRoute("/kompass/excursions");
    await user.click(await screen.findByRole("button", { name: "Neue Ausfahrt" }));

    const dialog = within(await screen.findByRole("dialog"));
    await user.type(dialog.getByLabelText("Aktivität"), "Skifreizeit");
    await user.click(await dialog.findByRole("button", { name: "Hannah Beckers entfernen" }));
    await user.click(dialog.getByRole("button", { name: "Anlegen" }));
    await waitFor(() => expect(body).not.toBeNull());
    expect(body).toMatchObject({ jugendleiter_ids: [] });
  });

  it("sends a null place when it is left blank", async () => {
    listReturns();
    let body: Record<string, unknown> | null = null;
    server.use(
      http.post(api("/api/members/excursions"), async ({ request }) => {
        body = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json(EXCURSION);
      }),
    );
    detailReturns();
    const { user } = renderRoute("/kompass/excursions");
    await user.click(await screen.findByRole("button", { name: "Neue Ausfahrt" }));

    const dialog = within(await screen.findByRole("dialog"));
    await user.type(dialog.getByLabelText("Aktivität"), "Ohne Ort");
    await user.click(dialog.getByRole("button", { name: "Anlegen" }));

    await waitFor(() => expect(body).not.toBeNull());
    expect(body).toMatchObject({ place: null, date: null, end: null });
  });

  it("shows a rejected create and closes on Abbrechen", async () => {
    listReturns();
    server.use(
      http.post(api("/api/members/excursions"), () =>
        djangoValidation({ name: ["Der Name fehlt."] }),
      ),
    );
    const { user } = renderRoute("/kompass/excursions");
    await user.click(await screen.findByRole("button", { name: "Neue Ausfahrt" }));

    const dialog = within(screen.getByRole("dialog"));
    await user.click(dialog.getByRole("button", { name: "Anlegen" }));
    expect(await screen.findAllByText("Der Name fehlt.")).not.toHaveLength(0);

    await user.click(dialog.getByRole("button", { name: "Abbrechen" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  });

  it("reports a network failure on create without field errors", async () => {
    listReturns();
    server.use(http.post(api("/api/members/excursions"), () => HttpResponse.error()));
    const { user } = renderRoute("/kompass/excursions");
    await user.click(await screen.findByRole("button", { name: "Neue Ausfahrt" }));

    const dialog = within(screen.getByRole("dialog"));
    await user.type(dialog.getByLabelText("Aktivität"), "Skifreizeit");
    await user.click(dialog.getByRole("button", { name: "Anlegen" }));
    // A network failure (no response at all) isn't an ApiError, so there is no
    // field to blame — just a toast naming the failure generically.
    expect(await screen.findByText(/Keine Verbindung zum Server/)).toBeInTheDocument();
    expect(dialog.queryByText(/fehlt/)).not.toBeInTheDocument();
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
    expect(screen.getByText("Südtirol")).toBeInTheDocument();

    await user.click(screen.getByRole("tab", { name: "Genehmigung" }));
    expect(screen.getAllByText("Genehmigt").length).toBeGreaterThan(0);

    await user.click(screen.getByRole("tab", { name: /Teilnehmer/ }));
    expect(
      await screen.findByText(/Gib hier bitte alle Personen an, die bei der Ausfahrt dabei sind/),
    ).toBeInTheDocument();
  });

  it("opens the composer addressed to the trip from „Mail an Teilnehmende“", async () => {
    detailReturns();
    // The composer it opens loads its pickers.
    server.use(
      http.get(api("/api/members/"), () => HttpResponse.json([])),
      http.get(api("/api/members/groups"), () => HttpResponse.json([])),
      http.get(api("/api/members/excursions"), () => HttpResponse.json([])),
      http.get(api("/api/mailer/email-addresses"), () => HttpResponse.json([])),
    );
    const { user } = renderRoute("/kompass/excursions/3");
    await user.click(await screen.findByRole("button", { name: "Mail an Teilnehmende" }));
    await waitFor(() => expect(currentUrl()).toBe("/kompass/mailer/messages/new?excursion=3"));
  });

  it("offers no „Mail an Teilnehmende“ to whoever may not write messages", async () => {
    useMe({ capabilities: { ...DEFAULT_ME.capabilities, create_message: false } });
    detailReturns();
    renderRoute("/kompass/excursions/3");
    await screen.findAllByText("F26-01");
    expect(screen.queryByRole("button", { name: "Mail an Teilnehmende" })).not.toBeInTheDocument();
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

  it("edits a previously rejected excursion, clearing its comment to null", async () => {
    useMe({ permissions: APPROVER });
    detailReturns({ approved: false, approval_comments: "Zu riskant" });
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
    // The edit form starts on the record's own "Abgelehnt", not the default.
    expect(panel.getByRole("button", { name: /Abgelehnt/ })).toBeInTheDocument();
    await user.clear(panel.getByDisplayValue("Zu riskant"));
    await user.click(screen.getByRole("button", { name: "Speichern" }));

    await waitFor(() => expect(patched).not.toBeNull());
    // Unchanged "Abgelehnt" is left out of the PATCH; the cleared comment is
    // sent as null rather than an empty string.
    expect(patched).not.toHaveProperty("approved");
    expect(patched).toMatchObject({ approval_comments: null });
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
          {
            id: 3,
            comments: "",
            member: { id: 44, name: "Ole Olsen" },
            birth_date: "2008-01-01",
            age: 18,
            age_at_excursion: 18,
            may_view_member: true,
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
    // Under 18 on the trip's first day is marked; 18 and an unknown age are not.
    const marker = table.getByText("U18");
    expect(marker.closest("tr")).toHaveTextContent("Anna Ärmel");
    expect(marker.parentElement).toHaveAttribute("title", expect.stringMatching(/unter 18/));
    expect(table.getAllByText("U18")).toHaveLength(1);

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
    // Cleared out entirely: sent as null, not as an empty string.
    await user.clear(screen.getByDisplayValue("Gipfel"));
    await user.click(screen.getByRole("button", { name: "Speichern" }));

    await waitFor(() => expect(patched).not.toBeNull());
    expect(patched).toMatchObject({
      place: "Tirol",
      destination: null,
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

  it("reports a network failure on save without routing it onto a field", async () => {
    detailReturns();
    server.use(http.patch(api("/api/members/excursions/3"), () => HttpResponse.error()));
    const { user } = renderRoute("/kompass/excursions/3");
    await user.click(await screen.findByRole("button", { name: "Bearbeiten" }));
    await user.click(screen.getByRole("button", { name: "Speichern" }));
    // Not an ApiError, so no field error — just the generic network toast —
    // and editing stays on so the unsaved changes are not lost.
    expect(await screen.findAllByText(/Keine Verbindung zum Server/)).not.toHaveLength(0);
    expect(screen.getByDisplayValue("Südtirol")).toBeInTheDocument();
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

  it("reports a failed delete instead of leaving the page", async () => {
    useMe({ permissions: ["members.delete_global_freizeit"] });
    detailReturns();
    server.use(
      http.delete(api("/api/members/excursions/3"), () =>
        HttpResponse.json({ detail: "Es gibt noch eine Abrechnung." }, { status: 409 }),
      ),
    );
    const { user } = renderRoute("/kompass/excursions/3");
    await user.click(await screen.findByRole("button", { name: "Löschen" }));
    await user.click(
      within(await screen.findByRole("dialog")).getByRole("button", { name: "Löschen" }),
    );
    expect(await screen.findByText("Es gibt noch eine Abrechnung.")).toBeInTheDocument();
    // Still on the detail page, not navigated away as on success.
    expect(screen.getByText("Südtirol")).toBeInTheDocument();
  });

  it("hides the delete button without the permission", async () => {
    detailReturns({ permissions: denying("delete") });
    renderRoute("/kompass/excursions/3");
    await screen.findByText("Südtirol");
    expect(screen.queryByRole("button", { name: "Löschen" })).not.toBeInTheDocument();
  });

  it("goes back through the browser history", async () => {
    detailReturns();
    const { user } = renderRoute("/kompass/excursions/3");
    await user.click(await screen.findByRole("button", { name: "Zurück" }));
    expect(screen.getByRole("button", { name: "Zurück" })).toBeInTheDocument();
  });

  it("shows the excursion's history on the Verlauf tab", async () => {
    detailReturns();
    server.use(
      http.get(api("/api/audit/actions"), () =>
        HttpResponse.json([{ name: "create", label: "Angelegt", kind: "write" }]),
      ),
      http.get(api("/api/audit/history/members.freizeit/3"), ({ request }) => {
        expect(new URL(request.url).searchParams.get("before_id")).toBeNull();
        return HttpResponse.json({
          items: [
            {
              id: 1,
              timestamp: "2026-01-02T10:00:00Z",
              kind: "write",
              action: "create",
              model: "members.freizeit",
              object_id: "3",
              actor_id: 7,
              actor_label: "Hannah Beckers",
              client: "kompass",
              ip: "10.0.0.1",
              user_agent: "",
              request_id: "req-1",
              path: "/api/members/excursions",
              data: {},
            },
          ],
          more: false,
        });
      }),
    );
    const { user } = renderRoute("/kompass/excursions/3");
    await screen.findByText("Südtirol");
    await user.click(screen.getByRole("tab", { name: "Verlauf" }));
    expect(await screen.findByText("Angelegt")).toBeInTheDocument();
    expect(screen.queryByText("IP")).not.toBeInTheDocument();
  });

  it("hides the Verlauf tab without the view_history flag", async () => {
    detailReturns({ permissions: denying("view_history") });
    renderRoute("/kompass/excursions/3");
    await screen.findByText("Südtirol");
    expect(screen.queryByRole("tab", { name: "Verlauf" })).not.toBeInTheDocument();
  });

  it("hides the Anmeldung tab without the change flag", async () => {
    detailReturns({ permissions: denying("change") });
    renderRoute("/kompass/excursions/3");
    await screen.findByText("Südtirol");
    expect(screen.queryByRole("tab", { name: "Anmeldung" })).not.toBeInTheDocument();
  });

  it("loads the Anmeldung tab once it is opened", async () => {
    detailReturns();
    let loaded = 0;
    server.use(
      http.get(api("/api/members/excursions/3/registration"), () => {
        loaded += 1;
        return HttpResponse.json({
          open: false,
          deadline: null,
          effective_deadline: "2026-02-14T08:00:00Z",
          capacity: null,
          question: "",
          registered: 0,
          full: false,
        });
      }),
      http.get(api("/api/members/excursions/3/invitations"), () => HttpResponse.json([])),
      http.get(api("/api/members/note-lists"), () => HttpResponse.json([])),
    );
    const { user } = renderRoute("/kompass/excursions/3");
    await screen.findByText("Südtirol");
    expect(loaded).toBe(0);
    await user.click(screen.getByRole("tab", { name: "Anmeldung" }));
    expect(await screen.findByText("Noch niemand eingeladen.")).toBeInTheDocument();
    expect(loaded).toBe(1);
  });

  it("shows the Verlauf tab via the view_history flag alone", async () => {
    // Without the change permission and without the audit capability.
    detailReturns({ permissions: denying("change") });
    server.use(
      http.get(api("/api/audit/actions"), () => HttpResponse.json([])),
      http.get(api("/api/audit/history/members.freizeit/3"), () => HttpResponse.json({ items: [], more: false })),
    );
    const { user } = renderRoute("/kompass/excursions/3");
    await screen.findByText("Südtirol");
    await user.click(screen.getByRole("tab", { name: "Verlauf" }));
    // Its (empty) history, beside the other tabs' own empty lists.
    expect((await screen.findAllByText("Keine Einträge.")).length).toBeGreaterThan(0);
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

  it("moves an entry whose start is cleared to the end, out of the overlap check", async () => {
    detailReturns({}, {
      ...LJP,
      interventions: [
        { id: 7, date_start: "2026-02-14T09:00:00Z", duration: 2, activity: "Materialkunde" },
        { id: 8, date_start: "2026-02-14T10:00:00Z", duration: 1, activity: "Knoten" },
      ],
    });
    const { user } = renderRoute("/kompass/excursions/3");
    await user.click(await screen.findByRole("button", { name: "Bearbeiten" }));
    await user.click(screen.getByRole("tab", { name: "LJP-Antrag" }));
    await screen.findByDisplayValue("Materialkunde");
    expect(screen.getByText(/Überschneidung im Zeitplan/)).toBeInTheDocument();

    const first = screen.getByDisplayValue("Materialkunde").closest("tr") as HTMLElement;
    await user.clear(first.querySelector('input[type="datetime-local"]') as HTMLInputElement);

    // Without a start it can neither be placed nor overlap: it waits at the end.
    const rows = screen.getAllByRole("row");
    expect(within(rows[rows.length - 1]).getByDisplayValue("Materialkunde")).toBeInTheDocument();
    expect(screen.queryByText(/Überschneidung im Zeitplan/)).not.toBeInTheDocument();

    // The large activity editor's "Abbrechen" discards like its ×.
    await user.click(
      within(rows[1]).getByRole("button", { name: "Aktion / Methode im großen Fenster bearbeiten" }),
    );
    const dialog = within(await screen.findByRole("dialog", { name: "Aktion / Methode" }));
    await user.type(dialog.getByLabelText("Aktion / Methode"), " und mehr");
    await user.click(dialog.getByRole("button", { name: "Abbrechen" }));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(screen.getByDisplayValue("Knoten")).toBeInTheDocument();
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

    // Cleared back out: the duration is optional, so blurring an empty field
    // leaves it empty rather than turning it into "0".
    await user.clear(duration);
    await user.tab();
    expect(duration.value).toBe("");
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
    // Closed via the dialog's own × rather than "Abbrechen" — same discard.
    await user.click(dialog.getByRole("button", { name: "Schließen" }));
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
    );
    renderRoute("/kompass/excursions/3");
    // The page still renders; only the LJP section is missing its data.
    expect(await screen.findByText("Südtirol")).toBeInTheDocument();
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
    await screen.findByText("Südtirol");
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
    await user.type(within(dialog).getByLabelText("Bis"), "2026-02-16T18:00");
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

    for (const tab of ["Allgemein", "Genehmigung", "LJP-Antrag"]) {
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
      kilometers_traveled: 3,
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

    for (const tab of ["Allgemein", "Genehmigung"]) {
      await user.click(screen.getByRole("tab", { name: tab }));
      const panel = document.querySelector(".tab-panel:not([hidden])") as HTMLElement;
      expect(panel.textContent).toContain("—");
    }
  });
});

describe("excursions — hidden fields ([fields] excursion_exclude)", () => {
  const hiding = (...fields: string[]) =>
    useMe({
      permissions: APPROVER,
      hidden_fields: { ...DEFAULT_ME.hidden_fields, excursion: fields },
    });

  it("leaves a hidden field out of the create form", async () => {
    hiding("place");
    listReturns();
    const { user } = renderRoute("/kompass/excursions");
    await user.click(await screen.findByRole("button", { name: "Neue Ausfahrt" }));
    const dialog = within(await screen.findByRole("dialog"));
    expect(dialog.getByLabelText("Aktivität")).toBeInTheDocument();
    expect(dialog.queryByLabelText(/Stützpunkt/)).not.toBeInTheDocument();
  });

  it("drops hidden rows, an emptied tab, and their values from the save", async () => {
    hiding("postcode", "approved", "approval_comments", "approved_extra_youth_leader_count");
    detailReturns({ approved: true, approval_comments: "Passt so." });
    let patched: Record<string, unknown> | null = null;
    server.use(
      http.patch(api("/api/members/excursions/3"), async ({ request }) => {
        patched = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json(EXCURSION);
      }),
    );
    const { user } = renderRoute("/kompass/excursions/3");
    await user.click(await screen.findByRole("button", { name: "Bearbeiten" }));
    expect(screen.queryByText("PLZ")).not.toBeInTheDocument();
    expect(screen.queryByRole("tab", { name: "Genehmigung" })).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Speichern" }));

    await waitFor(() => expect(patched).not.toBeNull());
    expect(patched).toHaveProperty("name");
    for (const field of [
      "postcode",
      "approved",
      "approval_comments",
      "approved_extra_youth_leader_count",
    ]) {
      expect(patched).not.toHaveProperty(field);
    }
  });
  it("leaves the columns and filter of hidden fields out of the list", async () => {
    hiding("place", "approved");
    listReturns();
    renderRoute("/kompass/excursions");
    await waitFor(() => expect(screen.getAllByRole("columnheader").length).toBeGreaterThan(0));
    const headers = screen.getAllByRole("columnheader").map((th) => th.textContent);
    expect(headers.some((h) => h?.includes("Datum"))).toBe(true);
    expect(headers.some((h) => h?.includes("Ort"))).toBe(false);
    expect(headers.some((h) => h?.includes("Genehmigt"))).toBe(false);
    expect(screen.queryByRole("button", { name: /Genehmigt/ })).not.toBeInTheDocument();
  });

  it("leaves the age column out of the participants with the birth date hidden", async () => {
    useMe({ hidden_fields: { ...DEFAULT_ME.hidden_fields, member: ["birth_date"] } });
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
    const link = await screen.findByRole("link", { name: "Anna Ärmel" });
    const table = within(link.closest("table") as HTMLElement);
    expect(table.queryByRole("button", { name: /^Alter/ })).toBeNull();
    expect(table.queryByText("13")).toBeNull();
    // The under-18 marker is taken from the birth date, so it is hidden with it.
    expect(table.queryByText("U18")).toBeNull();
  });
});
