import { screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import {
  api,
  DEFAULT_ME,
  denying,
  djangoValidation,
  http,
  HttpResponse,
  NO_CAPABILITIES,
  server,
  useMe,
} from "../../test/server";
import {
  currentSearch,
  fillEveryField,
  pickEverySelect,
  renderRoute,
  sortByEveryColumn,
} from "../../test/utils";
import { dateBucket } from "./Klettertreff";
import { todayInputValue } from "./_controls";

const dropdown = () => within(document.querySelector(".ms-dropdown") as HTMLElement);

const GROUPS = [
  { id: 5, name: "Klettergruppe" },
  { id: 6, name: "Bouldergruppe" },
];

const MEMBERS = [
  { id: 42, name: "Anna Ärmel" },
  { id: 43, name: "Mila Nowak" },
  { id: 44, name: "Jonas Berg" },
];

/** The leader pickers offer the youth leaders: the signed-in user and the members. */
const LEADERS = [{ id: DEFAULT_ME.member_id, name: DEFAULT_ME.name }, ...MEMBERS];

/** An ISO date `days` before today, so the date-bucket filters are testable. */
function isoDaysAgo(days: number): string {
  const d = new Date();
  d.setDate(d.getDate() - days);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(
    d.getDate(),
  ).padStart(2, "0")}`;
}

const TODAY = isoDaysAgo(0);

// The list carries leader names as plain strings; the detail carries objects.
const KT_BRIEF = {
  id: 9,
  group: { id: 5, name: "Klettergruppe" },
  date: TODAY,
  location: "Kletterhalle",
  topic: "Vorstieg",
  jugendleiter: ["Anna Ärmel"],
};

const KT = {
  ...KT_BRIEF,
  jugendleiter: [{ id: 42, name: "Anna Ärmel" }],
  attendees: [],
  jugendleiter_ids: [42],
};

function listReturns(rows: unknown[] = [KT_BRIEF]) {
  server.use(
    http.get(api("/api/members/klettertreff"), () => HttpResponse.json(rows)),
    http.get(api("/api/members/groups"), () => HttpResponse.json(GROUPS)),
    // The create form lists members for its leader picker.
    http.get(api("/api/members/"), () => HttpResponse.json(MEMBERS)),
    http.get(api("/api/members/youth-leaders/options"), () => HttpResponse.json(LEADERS)),
  );
}

function detailReturns(overrides: Record<string, unknown> = {}) {
  server.use(
    http.get(api("/api/members/klettertreff/9"), () => HttpResponse.json({ ...KT, ...overrides })),
    http.get(api("/api/members/groups"), () => HttpResponse.json(GROUPS)),
    http.get(api("/api/members/"), () => HttpResponse.json(MEMBERS)),
    http.get(api("/api/members/youth-leaders/options"), () => HttpResponse.json(LEADERS)),
  );
}

describe("activities — Klettertreff list", () => {
  it("lists the dates with group, place, topic and leaders", async () => {
    listReturns();
    renderRoute("/kompass/klettertreff");
    expect(await screen.findByText("Kletterhalle")).toBeInTheDocument();
    expect(screen.getByText("Vorstieg")).toBeInTheDocument();
    expect(screen.getByText("Klettergruppe")).toBeInTheDocument();
    expect(screen.getByText("Anna Ärmel")).toBeInTheDocument();
  });

  it("says so when there are none", async () => {
    listReturns([]);
    renderRoute("/kompass/klettertreff");
    expect(await screen.findByText("Keine Klettertreff-Termine sichtbar.")).toBeInTheDocument();
  });

  it("shows an em dash for missing place, topic and leaders", async () => {
    listReturns([{ ...KT_BRIEF, location: "", topic: "", jugendleiter: [], date: null }]);
    renderRoute("/kompass/klettertreff");
    await screen.findByText("Klettergruppe");
    expect(screen.getAllByText("—").length).toBeGreaterThanOrEqual(3);
  });

  it("searches over date, place, topic and group", async () => {
    listReturns([KT_BRIEF, { ...KT_BRIEF, id: 10, location: "Fels", topic: "Sichern" }]);
    const { user } = renderRoute("/kompass/klettertreff");
    await screen.findByText("Kletterhalle");

    await user.type(screen.getByPlaceholderText("Suchen…"), "fels");
    await waitFor(() => expect(screen.queryByText("Kletterhalle")).not.toBeInTheDocument());
    expect(screen.getByText("Fels")).toBeInTheDocument();
  });

  it("filters by group and by each date bucket", async () => {
    listReturns([
      KT_BRIEF,
      { ...KT_BRIEF, id: 10, group: { id: 6, name: "Bouldergruppe" }, date: isoDaysAgo(3) },
      { ...KT_BRIEF, id: 11, date: isoDaysAgo(200), location: "Alt" },
      { ...KT_BRIEF, id: 12, date: null, location: "Datumslos" },
      { ...KT_BRIEF, id: 13, date: "irgendwann", location: "Kaputt" },
    ]);
    const { user } = renderRoute("/kompass/klettertreff");
    await screen.findAllByText("Kletterhalle");

    const pickDate = async (label: string) => {
      await user.click(screen.getByRole("button", { name: /Datum:/ }));
      await user.click(dropdown().getByRole("button", { name: label }));
    };

    await pickDate("Heute");
    await waitFor(() => expect(screen.getByText("1 / 5")).toBeInTheDocument());

    await pickDate("Letzte 7 Tage");
    await waitFor(() => expect(screen.getByText("2 / 5")).toBeInTheDocument());

    await pickDate("Ohne Datum");
    // A date that cannot be parsed is not "without a date"; only the null one is.
    await waitFor(() => expect(screen.getByText("1 / 5")).toBeInTheDocument());
    expect(screen.getByText("Datumslos")).toBeInTheDocument();

    await pickDate("Dieses Jahr");
    await waitFor(() => expect(screen.queryByText("Datumslos")).not.toBeInTheDocument());

    await pickDate("Dieser Monat");
    await waitFor(() => expect(screen.getAllByText("Kletterhalle").length).toBeGreaterThan(0));

    await user.click(screen.getByRole("button", { name: "Filter zurücksetzen" }));
    await user.click(await screen.findByRole("button", { name: /Gruppe:/ }));
    await user.click(dropdown().getByRole("button", { name: "Bouldergruppe" }));
    await waitFor(() => expect(screen.getByText("1 / 5")).toBeInTheDocument());
  });

  it("sorts by every column in both directions", async () => {
    listReturns([KT_BRIEF, { ...KT_BRIEF, id: 10, location: "", topic: "", date: null }]);
    const { user } = renderRoute("/kompass/klettertreff");
    await screen.findByText("Kletterhalle");
    await sortByEveryColumn(user);
    expect(screen.getAllByRole("row")).toHaveLength(3);
  });

  it("opens the create form with the start page's group and today's date preset", async () => {
    listReturns();
    let body: unknown = null;
    server.use(
      http.post(api("/api/members/klettertreff"), async ({ request }) => {
        body = await request.json();
        return HttpResponse.json(KT);
      }),
    );
    detailReturns();
    const { user } = renderRoute("/kompass/klettertreff?new=1&group=5");

    const dialog = within(await screen.findByRole("dialog", { name: "Neuer Klettertreff" }));
    expect(dialog.getByLabelText("Datum")).toHaveValue(todayInputValue());
    await waitFor(() => expect(dialog.getByRole("button", { name: "Anlegen" })).toBeEnabled());
    await user.type(dialog.getByLabelText("Ort"), "Kletterhalle");
    await user.click(dialog.getByRole("button", { name: "Anlegen" }));
    // Not created in one click: the entry exists only once the form is sent.
    await waitFor(() =>
      expect(body).toMatchObject({ group_id: 5, date: todayInputValue(), location: "Kletterhalle" }),
    );
  });

  it.each([
    ["an unknown group", "99"],
    ["no group id", "x"],
  ])("ignores a preset of %s", async (_case, group) => {
    listReturns();
    const { user } = renderRoute(`/kompass/klettertreff?new=1&group=${group}`);
    const dialog = within(await screen.findByRole("dialog", { name: "Neuer Klettertreff" }));
    // Once the groups have loaded, none is chosen, so nothing can be sent.
    await user.click(dialog.getByRole("button", { name: "Gruppe" }));
    await dropdown().findByRole("button", { name: "Klettergruppe" });
    expect(dialog.getByRole("button", { name: "Anlegen" })).toBeDisabled();
  });

  it("drops the start page's preset once the form is closed", async () => {
    listReturns();
    const { user } = renderRoute("/kompass/klettertreff?new=1&group=5");
    const dialog = within(await screen.findByRole("dialog"));
    await user.click(dialog.getByRole("button", { name: "Abbrechen" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    await user.click(screen.getByRole("button", { name: "Neuer Klettertreff" }));
    const again = within(await screen.findByRole("dialog"));
    expect(again.getByRole("button", { name: "Anlegen" })).toBeDisabled();
  });

  it("ignores ?new=1 without the create permission", async () => {
    useMe({ capabilities: NO_CAPABILITIES });
    listReturns();
    renderRoute("/kompass/klettertreff?new=1&group=5");
    await screen.findByText("Kletterhalle");
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("hides the create button without the permission", async () => {
    useMe({ capabilities: NO_CAPABILITIES });
    listReturns();
    renderRoute("/kompass/klettertreff");
    await screen.findByText("Kletterhalle");
    expect(screen.queryByRole("button", { name: "Neuer Klettertreff" })).not.toBeInTheDocument();
  });

  it("offers only youth leaders and presets no leader for a creator who is none", async () => {
    useMe({ permissions: ["members.add_klettertreff"] });
    listReturns();
    let body: unknown = null;
    detailReturns();
    server.use(
      // The signed-in user (7) is not in the youth leader group.
      http.get(api("/api/members/youth-leaders/options"), () =>
        HttpResponse.json([{ id: 43, name: "Mila Nowak" }]),
      ),
      http.post(api("/api/members/klettertreff"), async ({ request }) => {
        body = await request.json();
        return HttpResponse.json(KT);
      }),
    );
    const { user } = renderRoute("/kompass/klettertreff");
    await user.click(await screen.findByRole("button", { name: "Neuer Klettertreff" }));

    const dialog = within(await screen.findByRole("dialog"));
    await user.click(dialog.getByRole("button", { name: "Gruppe" }));
    await user.click(dropdown().getByRole("button", { name: "Klettergruppe" }));
    const leaders = within(dialog.getByRole("group", { name: "Leiter*innen" }));
    await user.click(dialog.getByRole("button", { name: "+ Leiter*in hinzufügen…" }));
    await user.click(await dropdown().findByRole("button", { name: "Mila Nowak" }));
    expect(dropdown().queryByRole("button", { name: "Anna Ärmel" })).not.toBeInTheDocument();
    expect(
      leaders.queryByRole("button", { name: "Hannah Beckers entfernen" }),
    ).not.toBeInTheDocument();
    await user.click(dialog.getByRole("button", { name: "Anlegen" }));

    await waitFor(() => expect(body).toMatchObject({ jugendleiter_ids: [43] }));
  });

  it("creates a date, requiring a group, with today and the creator as leader preset", async () => {
    useMe({ permissions: ["members.add_klettertreff"] });
    listReturns();
    let body: unknown = null;
    server.use(
      http.post(api("/api/members/klettertreff"), async ({ request }) => {
        body = await request.json();
        return HttpResponse.json(KT);
      }),
    );
    detailReturns();
    const { user } = renderRoute("/kompass/klettertreff");
    await user.click(await screen.findByRole("button", { name: "Neuer Klettertreff" }));

    const dialog = within(await screen.findByRole("dialog"));
    expect(dialog.getByRole("button", { name: "Anlegen" })).toBeDisabled();
    await user.click(dialog.getByRole("button", { name: "Gruppe" }));
    await user.click(dropdown().getByRole("button", { name: "Klettergruppe" }));
    await user.type(dialog.getByLabelText("Ort"), "Kletterhalle");
    await user.type(dialog.getByLabelText("Thema"), "Vorstieg");
    expect(dialog.getByLabelText("Datum")).toHaveValue(todayInputValue());
    const leaders = within(dialog.getByRole("group", { name: "Leiter*innen" }));
    expect(
      await leaders.findByRole("button", { name: "Hannah Beckers entfernen" }),
    ).toBeInTheDocument();
    await user.click(dialog.getByRole("button", { name: "Anlegen" }));

    await waitFor(() =>
      expect(body).toEqual({
        group_id: 5,
        date: todayInputValue(),
        location: "Kletterhalle",
        topic: "Vorstieg",
        jugendleiter_ids: [7],
      }),
    );
    expect(await screen.findByText("Klettertreff angelegt.")).toBeInTheDocument();
  });

  it("needs a date, and sends no leader for an account without a member", async () => {
    // A Klettertreff always has a date: the backend refuses null, so a cleared
    // date blocks Anlegen instead of failing on the server.
    useMe({ permissions: ["members.add_klettertreff"], member_id: null as unknown as number });
    listReturns();
    let body: unknown = null;
    server.use(
      http.post(api("/api/members/klettertreff"), async ({ request }) => {
        body = await request.json();
        return HttpResponse.json(KT);
      }),
    );
    detailReturns();
    const { user } = renderRoute("/kompass/klettertreff");
    await user.click(await screen.findByRole("button", { name: "Neuer Klettertreff" }));

    const dialog = within(await screen.findByRole("dialog"));
    await user.click(dialog.getByRole("button", { name: "Gruppe" }));
    await user.click(dropdown().getByRole("button", { name: "Klettergruppe" }));
    const date = dialog.getByLabelText("Datum");
    await user.clear(date);
    expect(dialog.getByRole("button", { name: "Anlegen" })).toBeDisabled();
    await user.type(date, "2026-03-04");
    expect(
      within(dialog.getByRole("group", { name: "Leiter*innen" })).queryByRole("button", {
        name: /entfernen$/,
      }),
    ).toBeNull();
    await user.click(dialog.getByRole("button", { name: "Anlegen" }));

    await waitFor(() =>
      expect(body).toEqual({
        group_id: 5,
        date: "2026-03-04",
        location: "",
        topic: "",
        jugendleiter_ids: [],
      }),
    );
  });

  it("takes today's date in local time", () => {
    expect(todayInputValue(new Date(2026, 0, 5, 23, 30))).toBe("2026-01-05");
    expect(todayInputValue(new Date(2026, 11, 31, 0, 5))).toBe("2026-12-31");
  });

  it("fills every field of the create form", async () => {
    useMe({ permissions: ["members.add_klettertreff"] });
    listReturns();
    let body: Record<string, unknown> | null = null;
    server.use(
      http.post(api("/api/members/klettertreff"), async ({ request }) => {
        body = (await request.json()) as Record<string, unknown>;
        return djangoValidation({ topic: ["Stop."] });
      }),
    );
    const { user } = renderRoute("/kompass/klettertreff");
    await user.click(await screen.findByRole("button", { name: "Neuer Klettertreff" }));

    const dialog = await screen.findByRole("dialog");
    await fillEveryField(user, dialog);
    await pickEverySelect(user, dialog);
    await user.click(within(dialog).getByRole("button", { name: "Anlegen" }));

    await waitFor(() => expect(body).not.toBeNull());
    expect(body).toMatchObject({
      group_id: 5,
      date: "2026-03-04",
      location: "Text",
      topic: "Text",
    });
  });

  it("shows every server field error on the create form", async () => {
    useMe({ permissions: ["members.add_klettertreff"] });
    listReturns();
    server.use(
      http.post(api("/api/members/klettertreff"), () =>
        djangoValidation({
          group_id: ["Unbekannte Gruppe."],
          date: ["Ungültiges Datum."],
          location: ["Zu lang."],
          topic: ["Zu lang."],
        }),
      ),
    );
    const { user } = renderRoute("/kompass/klettertreff");
    await user.click(await screen.findByRole("button", { name: "Neuer Klettertreff" }));

    const dialog = within(screen.getByRole("dialog"));
    await user.click(dialog.getByRole("button", { name: "Gruppe" }));
    await user.click(dropdown().getByRole("button", { name: "Klettergruppe" }));
    await user.click(dialog.getByRole("button", { name: "Anlegen" }));

    expect(await screen.findAllByText("Unbekannte Gruppe.")).not.toHaveLength(0);
    expect(screen.getByText("Ungültiges Datum.")).toBeInTheDocument();
    expect(screen.getAllByText("Zu lang.")).toHaveLength(2);

    await user.click(dialog.getByRole("button", { name: "Abbrechen" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  });

  it("reports a create that never reached the server", async () => {
    useMe({ permissions: ["members.add_klettertreff"] });
    listReturns();
    server.use(http.post(api("/api/members/klettertreff"), () => HttpResponse.error()));
    const { user } = renderRoute("/kompass/klettertreff");
    await user.click(await screen.findByRole("button", { name: "Neuer Klettertreff" }));

    const dialog = within(screen.getByRole("dialog"));
    await user.click(dialog.getByRole("button", { name: "Gruppe" }));
    await user.click(dropdown().getByRole("button", { name: "Klettergruppe" }));
    await user.click(dialog.getByRole("button", { name: "Anlegen" }));
    expect(await screen.findByText(/Keine Verbindung zum Server/)).toBeInTheDocument();
  });

  it("selects and deselects every row with the header checkbox", async () => {
    listReturns([
      KT_BRIEF,
      { ...KT_BRIEF, id: 10, location: "Fels" },
    ]);
    const { user } = renderRoute("/kompass/klettertreff");
    await screen.findByText("Kletterhalle");
    const selectAll = screen.getByRole("checkbox", { name: "Alle auswählen" });

    await user.click(selectAll);
    expect(screen.getByRole("button", { name: "Übersicht (2)" })).toBeInTheDocument();
    expect(
      screen.getAllByRole("checkbox", { name: "Zeile auswählen" }).every((c) => (c as HTMLInputElement).checked),
    ).toBe(true);

    await user.click(selectAll);
    expect(screen.queryByRole("button", { name: /Übersicht/ })).not.toBeInTheDocument();
  });
});

describe("activities — Klettertreff detail", () => {
  it("shows the date and its leaders", async () => {
    detailReturns();
    renderRoute("/kompass/klettertreff/9");
    expect(await screen.findByText("Kletterhalle")).toBeInTheDocument();
    expect(screen.getByText("Anna Ärmel")).toBeInTheDocument();
  });

  it("shows an em dash for missing place, topic and leaders", async () => {
    detailReturns({ location: "", topic: "", jugendleiter: [], jugendleiter_ids: [] });
    renderRoute("/kompass/klettertreff/9");
    await screen.findByRole("button", { name: "Bearbeiten" });
    expect(screen.getAllByText("—").length).toBeGreaterThanOrEqual(3);
  });

  it("saves an inline edit with the group and leaders as ids", async () => {
    detailReturns();
    let patched: Record<string, unknown> | null = null;
    server.use(
      http.patch(api("/api/members/klettertreff/9"), async ({ request }) => {
        patched = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json(KT);
      }),
    );
    const { user } = renderRoute("/kompass/klettertreff/9");
    await user.click(await screen.findByRole("button", { name: "Bearbeiten" }));

    const topic = screen.getByDisplayValue("Vorstieg");
    await user.clear(topic);
    await user.type(topic, "Nachstieg");
    await user.click(screen.getByRole("button", { name: /Klettergruppe/ }));
    await user.click(dropdown().getByRole("button", { name: "Bouldergruppe" }));
    await user.click(screen.getByRole("button", { name: "+ Auswählen…" }));
    await user.click(dropdown().getByRole("button", { name: "Mila Nowak" }));
    await user.click(screen.getByRole("button", { name: "Speichern" }));

    await waitFor(() => expect(patched).not.toBeNull());
    expect(patched).toMatchObject({
      topic: "Nachstieg",
      group_id: 6,
      jugendleiter_ids: [42, 43],
    });
    expect(await screen.findByText("Gespeichert.")).toBeInTheDocument();
  });

  it("renders a fresh, red delete button after a save", async () => {
    // Feedback #25: the "Speichern" <button> must not be reused as "Löschen",
    // or the tap's sticky hover and the focus carry over onto the delete.
    useMe({ permissions: ["members.delete_klettertreff", "members.change_klettertreff"] });
    detailReturns();
    server.use(http.patch(api("/api/members/klettertreff/9"), () => HttpResponse.json(KT)));
    const { user } = renderRoute("/kompass/klettertreff/9");
    await user.click(await screen.findByRole("button", { name: "Bearbeiten" }));
    const save = screen.getByRole("button", { name: "Speichern" });
    await user.click(save);
    expect(await screen.findByText("Gespeichert.")).toBeInTheDocument();

    const remove = await screen.findByRole("button", { name: "Löschen" });
    expect(remove).not.toBe(save);
    expect(remove).toHaveClass("btn", "danger");
  });

  it("reports a rejected save and leaves edit mode on Abbrechen", async () => {
    detailReturns();
    server.use(
      http.patch(api("/api/members/klettertreff/9"), () =>
        djangoValidation({ topic: ["Das Thema fehlt."] }),
      ),
    );
    const { user } = renderRoute("/kompass/klettertreff/9");
    await user.click(await screen.findByRole("button", { name: "Bearbeiten" }));
    await user.click(screen.getByRole("button", { name: "Speichern" }));
    expect(await screen.findAllByText("Das Thema fehlt.")).not.toHaveLength(0);

    await user.click(screen.getByRole("button", { name: "Abbrechen" }));
    expect(screen.queryByDisplayValue("Vorstieg")).not.toBeInTheDocument();
  });

  it("stages an attendee and creates it on save", async () => {
    detailReturns();
    let created: Record<string, unknown> | null = null;
    server.use(
      http.patch(api("/api/members/klettertreff/9"), () => HttpResponse.json(KT)),
      http.post(api("/api/members/klettertreff/9/attendees"), async ({ request }) => {
        created = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json({ id: 30 });
      }),
    );
    const { user } = renderRoute("/kompass/klettertreff/9");
    await user.click(await screen.findByRole("button", { name: "Bearbeiten" }));
    await user.click(screen.getByRole("tab", { name: /Teilnehmer/ }));
    await user.click(await screen.findByRole("button", { name: "+ Teilnehmende hinzufügen" }));
    await user.click(dropdown().getByRole("button", { name: "Mila Nowak" }));

    // The pick lands in the list at once, but is only staged.
    const panel = within(document.querySelector(".tab-panel:not([hidden])") as HTMLElement);
    expect(panel.getByRole("cell", { name: "Mila Nowak" })).toBeInTheDocument();
    expect(created).toBeNull();
    await user.click(screen.getByRole("button", { name: "Speichern" }));
    await waitFor(() => expect(created).toMatchObject({ member_id: 43 }));
  });

  it("adds attendees one after another, without offering one already there", async () => {
    detailReturns({
      attendees: [{ id: 30, klettertreff_id: 9, member: { id: 42, name: "Anna Ärmel" } }],
    });
    const created: unknown[] = [];
    server.use(
      http.patch(api("/api/members/klettertreff/9"), () => HttpResponse.json(KT)),
      http.post(api("/api/members/klettertreff/9/attendees"), async ({ request }) => {
        created.push(await request.json());
        return HttpResponse.json({ id: 31 });
      }),
    );
    const { user } = renderRoute("/kompass/klettertreff/9");
    await user.click(await screen.findByRole("button", { name: "Bearbeiten" }));
    await user.click(screen.getByRole("tab", { name: /Teilnehmer/ }));
    const toggle = await screen.findByRole("button", {
      name: "+ Teilnehmende hinzufügen",
    });
    await user.click(toggle);
    expect(dropdown().queryByRole("button", { name: "Anna Ärmel" })).not.toBeInTheDocument();
    await user.click(dropdown().getByRole("button", { name: "Mila Nowak" }));
    // The search stays open for the next one; a staged pick is not offered again.
    expect(dropdown().queryByRole("button", { name: "Mila Nowak" })).not.toBeInTheDocument();
    await user.click(dropdown().getByRole("button", { name: "Jonas Berg" }));

    const panel = within(document.querySelector(".tab-panel:not([hidden])") as HTMLElement);
    expect(panel.getByText("Mila Nowak")).toBeInTheDocument();
    expect(panel.getByText("Jonas Berg")).toBeInTheDocument();
    expect(dropdown().getByText("Alle Mitglieder sind bereits eingetragen.")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Speichern" }));
    await waitFor(() => expect(created).toHaveLength(2));
    expect(created).toEqual([{ member_id: 43 }, { member_id: 44 }]);
  });

  it("retries a Save that failed partway with only what is still outstanding", async () => {
    const name = (id: number) => MEMBERS.find((m) => m.id === id)!.name;
    let attendees = [{ id: 30, klettertreff_id: 9, member: { id: 42, name: "Anna Ärmel" } }];
    const posted: number[] = [];
    let deletes = 0;
    detailReturns();
    server.use(
      http.get(api("/api/members/klettertreff/9"), () => HttpResponse.json({ ...KT, attendees })),
      http.patch(api("/api/members/klettertreff/9"), () => HttpResponse.json(KT)),
      http.delete(api("/api/members/attendees/:id"), ({ params }) => {
        deletes += 1;
        attendees = attendees.filter((a) => a.id !== Number(params.id));
        return new HttpResponse(null, { status: 204 });
      }),
      http.post(api("/api/members/klettertreff/9/attendees"), async ({ request }) => {
        const { member_id } = (await request.json()) as { member_id: number };
        posted.push(member_id);
        // Jonas fails the first time only.
        if (member_id === 44 && posted.filter((id) => id === 44).length === 1) {
          return djangoValidation({ member: ["Gerade nicht möglich."] });
        }
        const row = {
          id: 30 + posted.length,
          klettertreff_id: 9,
          member: { id: member_id, name: name(member_id) },
        };
        attendees = [...attendees, row];
        return HttpResponse.json(row, { status: 201 });
      }),
    );
    const { user } = renderRoute("/kompass/klettertreff/9");
    await user.click(await screen.findByRole("button", { name: "Bearbeiten" }));
    await user.click(screen.getByRole("tab", { name: /Teilnehmer/ }));
    const panel = within(document.querySelector(".tab-panel:not([hidden])") as HTMLElement);
    await panel.findByText("Anna Ärmel");
    await user.click(panel.getByRole("button", { name: "Entfernen" }));
    await user.click(screen.getByRole("button", { name: "+ Teilnehmende hinzufügen" }));
    await user.click(dropdown().getByRole("button", { name: "Mila Nowak" }));
    await user.click(dropdown().getByRole("button", { name: "Jonas Berg" }));

    await user.click(screen.getByRole("button", { name: "Speichern" }));
    expect(await screen.findByText(/Gerade nicht möglich\./)).toBeInTheDocument();
    expect(posted).toEqual([43, 44]);
    // Mila is saved and comes back from the server, but is listed once.
    await waitFor(() => expect(attendees.map((a) => a.member.id)).toEqual([43]));
    await waitFor(() => expect(panel.getAllByText("Mila Nowak")).toHaveLength(1));
    expect(panel.getAllByText("Jonas Berg")).toHaveLength(1);
    expect(panel.queryByText("Anna Ärmel")).not.toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Speichern" }));
    expect(await screen.findByText("Gespeichert.")).toBeInTheDocument();
    expect(posted).toEqual([43, 44, 44]);
    expect(deletes).toBe(1);
    await waitFor(() => expect(panel.getAllByText("Jonas Berg")).toHaveLength(1));
    expect(panel.getAllByText("Mila Nowak")).toHaveLength(1);
  });

  it("removes and re-adds the same attendee in one edit, deleting first", async () => {
    detailReturns({
      attendees: [{ id: 30, klettertreff_id: 9, member: { id: 42, name: "Anna Ärmel" } }],
    });
    const calls: string[] = [];
    server.use(
      http.patch(api("/api/members/klettertreff/9"), () => HttpResponse.json(KT)),
      http.delete(api("/api/members/attendees/30"), () => {
        calls.push("delete 30");
        return new HttpResponse(null, { status: 204 });
      }),
      http.post(api("/api/members/klettertreff/9/attendees"), async ({ request }) => {
        const { member_id } = (await request.json()) as { member_id: number };
        calls.push(`create ${member_id}`);
        return HttpResponse.json({ id: 31 });
      }),
    );
    const { user } = renderRoute("/kompass/klettertreff/9");
    await user.click(await screen.findByRole("button", { name: "Bearbeiten" }));
    await user.click(screen.getByRole("tab", { name: /Teilnehmer/ }));
    const panel = within(document.querySelector(".tab-panel:not([hidden])") as HTMLElement);
    await panel.findByText("Anna Ärmel");
    await user.click(panel.getByRole("button", { name: "Entfernen" }));

    // Once removed, Anna is offered again.
    await user.click(screen.getByRole("button", { name: "+ Teilnehmende hinzufügen" }));
    await user.click(dropdown().getByRole("button", { name: "Anna Ärmel" }));

    await user.click(screen.getByRole("button", { name: "Speichern" }));
    expect(await screen.findByText("Gespeichert.")).toBeInTheDocument();
    expect(calls).toEqual(["delete 30", "create 42"]);
  });

  it("removes an attendee on save", async () => {
    detailReturns({
      attendees: [{ id: 30, klettertreff_id: 9, member: { id: 43, name: "Mila Nowak" } }],
    });
    let deleted = false;
    server.use(
      http.patch(api("/api/members/klettertreff/9"), () => HttpResponse.json(KT)),
      http.delete(api("/api/members/attendees/30"), () => {
        deleted = true;
        return new HttpResponse(null, { status: 204 });
      }),
    );
    const { user } = renderRoute("/kompass/klettertreff/9");
    await user.click(await screen.findByRole("button", { name: "Bearbeiten" }));
    await user.click(screen.getByRole("tab", { name: /Teilnehmer/ }));

    expect(await screen.findByText("Mila Nowak")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Entfernen" }));
    expect(deleted).toBe(false);

    await user.click(screen.getByRole("button", { name: "Speichern" }));
    await waitFor(() => expect(deleted).toBe(true));
  });

  it("closes the attendee search with its own button and with Escape", async () => {
    detailReturns();
    const { user } = renderRoute("/kompass/klettertreff/9");
    await user.click(await screen.findByRole("button", { name: "Bearbeiten" }));
    await user.click(screen.getByRole("tab", { name: /Teilnehmer/ }));
    await user.click(await screen.findByRole("button", { name: "+ Teilnehmende hinzufügen" }));
    await user.click(screen.getByRole("button", { name: "Suche schließen" }));
    expect(document.querySelector(".ms-dropdown")).toBeNull();

    await user.click(screen.getByRole("button", { name: "+ Teilnehmende hinzufügen" }));
    await user.keyboard("{Escape}");
    expect(document.querySelector(".ms-dropdown")).toBeNull();
    expect(screen.getByRole("button", { name: "+ Teilnehmende hinzufügen" })).toBeInTheDocument();
  });

  it("deletes a date once confirmed, and reports a refusal", async () => {
    useMe({ permissions: ["members.delete_klettertreff", "members.change_klettertreff"] });
    detailReturns();
    let attempt = 0;
    server.use(
      http.get(api("/api/members/klettertreff"), () => HttpResponse.json([])),
      http.delete(api("/api/members/klettertreff/9"), () => {
        attempt += 1;
        if (attempt === 1) {
          return HttpResponse.json({ detail: "members.delete_klettertreff" }, { status: 403 });
        }
        return new HttpResponse(null, { status: 204 });
      }),
    );
    const { user } = renderRoute("/kompass/klettertreff/9");

    await user.click(await screen.findByRole("button", { name: "Löschen" }));
    await user.click(
      within(await screen.findByRole("dialog")).getByRole("button", { name: "Löschen" }),
    );
    expect(await screen.findByText("Dazu fehlt dir die Berechtigung.")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Löschen" }));
    await user.click(
      within(await screen.findByRole("dialog")).getByRole("button", { name: "Löschen" }),
    );
    expect(await screen.findByText("Klettertreff gelöscht.")).toBeInTheDocument();
  });

  it("hides the edit button without the change permission", async () => {
    detailReturns({ permissions: denying("change") });
    renderRoute("/kompass/klettertreff/9");
    await screen.findByRole("button", { name: "Löschen" });
    expect(screen.queryByRole("button", { name: "Bearbeiten" })).not.toBeInTheDocument();
  });

  it("hides the delete button without the permission", async () => {
    detailReturns({ permissions: denying("delete") });
    renderRoute("/kompass/klettertreff/9");
    await screen.findByText("Kletterhalle");
    expect(screen.queryByRole("button", { name: "Löschen" })).not.toBeInTheDocument();
  });

  it("offers neither editing nor deleting without `change` and `delete`", async () => {
    detailReturns({ permissions: denying("change", "delete") });
    renderRoute("/kompass/klettertreff/9");
    await screen.findByText("Kletterhalle");
    expect(screen.getByRole("button", { name: "Zurück" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Bearbeiten" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Löschen" })).not.toBeInTheDocument();
  });

  it("goes back through the browser history", async () => {
    detailReturns();
    const { user } = renderRoute("/kompass/klettertreff/9");
    await user.click(await screen.findByRole("button", { name: "Zurück" }));
    expect(screen.getByRole("button", { name: "Zurück" })).toBeInTheDocument();
  });
});

describe("activities — Klettertreff overview", () => {
  const OVERVIEW = {
    klettertreffs: [
      { ...KT_BRIEF, id: 9, date: "2026-03-01", location: "Kletterhalle" },
      { ...KT_BRIEF, id: 10, date: "2026-03-08", location: "" },
    ],
    youth_leaders: [{ member: { id: 42, name: "Anna Ärmel" }, klettertreff_ids: [9] }],
    members: [
      { member: { id: 43, name: "Mila Nowak" }, klettertreff_ids: [9, 10] },
      { member: { id: 44, name: "Jonas Berg" }, klettertreff_ids: [] },
    ],
  };

  it("opens the overview of the selected dates with the filtered group", async () => {
    listReturns([
      KT_BRIEF,
      { ...KT_BRIEF, id: 10, location: "Fels" },
      { ...KT_BRIEF, id: 11, location: "Wand", group: { id: 6, name: "Bouldergruppe" } },
    ]);
    let query: URLSearchParams | null = null;
    server.use(
      http.get(api("/api/members/klettertreff/overview"), ({ request }) => {
        query = new URL(request.url).searchParams;
        return HttpResponse.json(OVERVIEW);
      }),
    );
    const { user } = renderRoute("/kompass/klettertreff");
    await screen.findByText("Fels");
    expect(screen.queryByRole("button", { name: /Übersicht/ })).not.toBeInTheDocument();
    await user.click(await screen.findByRole("button", { name: /Gruppe:/ }));
    await user.click(dropdown().getByRole("button", { name: "Klettergruppe" }));
    const rows = screen.getAllByRole("checkbox", { name: "Zeile auswählen" });
    await user.click(rows[0]);
    await user.click(rows[1]);
    await user.click(screen.getByRole("button", { name: "Übersicht (2)" }));

    expect(await screen.findByText("Mila Nowak")).toBeInTheDocument();
    expect(query!.getAll("ids").sort()).toEqual(["10", "9"]);
    expect(query!.get("group_id")).toBe("5");
    sessionStorage.clear();
  });

  it("opens the overview without a group when the list is not filtered", async () => {
    listReturns();
    const { user } = renderRoute("/kompass/klettertreff");
    await screen.findByText("Kletterhalle");
    await user.click(screen.getByRole("checkbox", { name: "Zeile auswählen" }));
    await user.click(screen.getByRole("button", { name: "Übersicht (1)" }));
    await waitFor(() => expect(currentSearch()).toBe("?ids=9"));
  });

  it("marks who led and who attended each date", async () => {
    let query: URLSearchParams | null = null;
    server.use(
      http.get(api("/api/members/klettertreff/overview"), ({ request }) => {
        query = new URL(request.url).searchParams;
        return HttpResponse.json(OVERVIEW);
      }),
    );
    renderRoute("/kompass/klettertreff/overview?ids=9,10");
    const anna = (await screen.findByRole("rowheader", { name: "Anna Ärmel" })).closest("tr")!;
    expect(within(anna).getAllByRole("cell").map((c) => c.getAttribute("aria-label"))).toEqual([
      "dabei",
      "nicht dabei",
    ]);
    const mila = screen.getByRole("rowheader", { name: "Mila Nowak" }).closest("tr")!;
    expect(within(mila).getAllByText("✓")).toHaveLength(2);
    const jonas = screen.getByRole("rowheader", { name: "Jonas Berg" }).closest("tr")!;
    expect(within(jonas).queryByText("✓")).toBeNull();
    expect(screen.getByRole("columnheader", { name: "Jugendleiter*innen" })).toBeInTheDocument();
    expect(screen.getByRole("columnheader", { name: "Teilnehmende" })).toBeInTheDocument();
    expect(screen.getByText("Kletterhalle")).toBeInTheDocument();
    expect(screen.getByText("—")).toBeInTheDocument();
    expect(query!.getAll("ids")).toEqual(["9", "10"]);
    expect(query!.has("group_id")).toBe(false);
  });
});

describe("dateBucket", () => {
  const iso = (days: number) => {
    const d = new Date();
    d.setDate(d.getDate() - days);
    return d.toISOString();
  };

  it("matches only rows without a date for 'none'", () => {
    expect(dateBucket(null, "none")).toBe(true);
    expect(dateBucket("", "none")).toBe(true);
    expect(dateBucket(iso(0), "none")).toBe(false);
  });

  it("rejects a missing or unparseable date for every dated bucket", () => {
    expect(dateBucket(null, "today")).toBe(false);
    expect(dateBucket("irgendwann", "today")).toBe(false);
  });

  it("matches today, the last seven days, the month and the year", () => {
    expect(dateBucket(iso(0), "today")).toBe(true);
    expect(dateBucket(iso(3), "today")).toBe(false);
    expect(dateBucket(iso(3), "7days")).toBe(true);
    expect(dateBucket(iso(30), "7days")).toBe(false);
    // A future date is not "the last seven days".
    expect(dateBucket(iso(-2), "7days")).toBe(false);
    expect(dateBucket(iso(0), "month")).toBe(true);
    expect(dateBucket(iso(0), "year")).toBe(true);
    expect(dateBucket("2000-01-01", "year")).toBe(false);
  });

  it("keeps every row for a bucket it does not know", () => {
    expect(dateBucket(iso(0), "quatsch")).toBe(true);
  });

  // The API sends bare "YYYY-MM-DD" dates. These pin the system clock to just
  // after local midnight, so the old `new Date("YYYY-MM-DD")` (UTC midnight)
  // and the local "now" it was compared against would land on different
  // calendar days (taxis #507). Built from local date parts, not a fixed
  // string, so the assertions hold under any machine TZ — run this file with
  // TZ=Europe/Berlin and TZ=America/New_York to see both sides of the bug.
  describe("just after local midnight", () => {
    afterEach(() => {
      vi.useRealTimers();
    });

    const dateOnly = (d: Date) =>
      `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(
        d.getDate(),
      ).padStart(2, "0")}`;

    it("still counts today's date as 'today' and within the last 7 days", () => {
      const now = new Date();
      now.setHours(0, 10, 0, 0);
      vi.useFakeTimers();
      vi.setSystemTime(now);

      const today = dateOnly(now);
      expect(dateBucket(today, "today")).toBe(true);
      expect(dateBucket(today, "7days")).toBe(true);
    });

    it("compares calendar days, not elapsed hours, at the 7-day edge", () => {
      const now = new Date();
      now.setHours(23, 50, 0, 0);
      vi.useFakeTimers();
      vi.setSystemTime(now);

      const sevenDaysAgo = new Date(now);
      sevenDaysAgo.setDate(sevenDaysAgo.getDate() - 7);
      const eightDaysAgo = new Date(now);
      eightDaysAgo.setDate(eightDaysAgo.getDate() - 8);

      expect(dateBucket(dateOnly(sevenDaysAgo), "7days")).toBe(true);
      expect(dateBucket(dateOnly(eightDaysAgo), "7days")).toBe(false);
    });
  });
});

describe("activities — Klettertreff: remaining paths", () => {
  it("opens a date from its row and closes the create modal with ×", async () => {
    useMe({ permissions: ["members.add_klettertreff", "members.change_klettertreff"] });
    listReturns();
    detailReturns();
    const { user } = renderRoute("/kompass/klettertreff");

    await user.click(await screen.findByRole("button", { name: "Neuer Klettertreff" }));
    await user.click(
      within(await screen.findByRole("dialog")).getByRole("button", { name: "Schließen" }),
    );
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());

    await user.click(screen.getByText("Kletterhalle"));
    expect(await screen.findByRole("button", { name: "Bearbeiten" })).toBeInTheDocument();
  });

  it("names a date by its group when it has no topic", async () => {
    useMe({ permissions: ["members.delete_klettertreff"] });
    detailReturns({ topic: "" });
    const { user } = renderRoute("/kompass/klettertreff/9");
    await user.click(await screen.findByRole("button", { name: "Löschen" }));
    expect(
      within(await screen.findByRole("dialog")).getByText(/„Klettergruppe“ wirklich löschen\?/),
    ).toBeInTheDocument();
  });

  it("copes with an API that sends null for every optional field", async () => {
    detailReturns({ date: null, location: null, topic: null, jugendleiter: [] });
    const { user } = renderRoute("/kompass/klettertreff/9");
    await user.click(await screen.findByRole("button", { name: "Bearbeiten" }));
    expect(screen.getAllByDisplayValue("").length).toBeGreaterThan(0);
  });

  it("sends an empty date as null when saving", async () => {
    detailReturns();
    let patched: Record<string, unknown> | null = null;
    server.use(
      http.patch(api("/api/members/klettertreff/9"), async ({ request }) => {
        patched = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json(KT);
      }),
    );
    const { user } = renderRoute("/kompass/klettertreff/9");
    await user.click(await screen.findByRole("button", { name: "Bearbeiten" }));
    await user.clear(screen.getByDisplayValue(TODAY));
    await user.click(screen.getByRole("button", { name: "Speichern" }));
    await waitFor(() => expect(patched).toMatchObject({ date: null }));
  });

  it("says so when there are no attendees, and shows an em dash for a nameless one", async () => {
    detailReturns({ attendees: [{ id: 30, klettertreff_id: 9, member: { id: 43, name: "" } }] });
    const { user } = renderRoute("/kompass/klettertreff/9");
    await user.click(await screen.findByRole("tab", { name: /Teilnehmer/ }));
    const panel = document.querySelector(".tab-panel:not([hidden])") as HTMLElement;
    await waitFor(() => expect(panel.textContent).toContain("—"));
  });

  it("shows and edits the attendees from the detail alone", async () => {
    let details = 0;
    let attendeeLists = 0;
    let deleted: number | null = null;
    detailReturns();
    server.use(
      http.get(api("/api/members/klettertreff/9"), () => {
        details += 1;
        return HttpResponse.json({
          ...KT,
          attendees: [
            { id: 30, klettertreff_id: 9, member: { id: 43, name: "Mila Nowak" } },
            { id: 31, klettertreff_id: 9, member: { id: 43, name: "Mila Nowak" } },
          ],
        });
      }),
      http.get(api("/api/members/klettertreff/9/attendees"), () => {
        attendeeLists += 1;
        return HttpResponse.json([]);
      }),
      http.patch(api("/api/members/klettertreff/9"), () => HttpResponse.json(KT)),
      http.delete(api("/api/members/attendees/:id"), ({ params }) => {
        deleted = Number(params.id);
        return new HttpResponse(null, { status: 204 });
      }),
    );
    const { user } = renderRoute("/kompass/klettertreff/9");
    await user.click(await screen.findByRole("tab", { name: /Teilnehmer/ }));
    // The same member listed twice still renders as two rows.
    expect(await screen.findAllByText("Mila Nowak")).toHaveLength(2);
    expect(details).toBe(1);

    // Editing shows the same rows at once, without a loading state, and
    // removes one by its own row id.
    await user.click(screen.getByRole("button", { name: "Bearbeiten" }));
    expect(screen.queryByText("Lädt…")).not.toBeInTheDocument();
    expect(screen.getAllByText("Mila Nowak")).toHaveLength(2);
    await user.click(screen.getAllByRole("button", { name: "Entfernen" })[1]);
    await user.click(screen.getByRole("button", { name: "Speichern" }));
    await waitFor(() => expect(deleted).toBe(31));
    await screen.findByRole("button", { name: "Bearbeiten" });
    expect(attendeeLists).toBe(0);
  });

  it("refreshes the shown attendees after adding and removing one", async () => {
    let attendees = [{ id: 30, klettertreff_id: 9, member: { id: 42, name: "Anna Ärmel" } }];
    detailReturns();
    server.use(
      http.get(api("/api/members/klettertreff/9"), () => HttpResponse.json({ ...KT, attendees })),
      http.patch(api("/api/members/klettertreff/9"), () => HttpResponse.json(KT)),
      http.post(api("/api/members/klettertreff/9/attendees"), async ({ request }) => {
        const { member_id } = (await request.json()) as { member_id: number };
        const member = MEMBERS.find((m) => m.id === member_id)!;
        attendees = [...attendees, { id: 31, klettertreff_id: 9, member }];
        return HttpResponse.json({ id: 31, klettertreff_id: 9, member }, { status: 201 });
      }),
      http.delete(api("/api/members/attendees/:id"), ({ params }) => {
        attendees = attendees.filter((a) => a.id !== Number(params.id));
        return new HttpResponse(null, { status: 204 });
      }),
    );
    const { user } = renderRoute("/kompass/klettertreff/9");
    await user.click(await screen.findByRole("tab", { name: /Teilnehmer/ }));
    const panel = () => within(document.querySelector(".tab-panel:not([hidden])") as HTMLElement);
    expect(await panel().findByText("Anna Ärmel")).toBeInTheDocument();

    // Add Mila.
    await user.click(screen.getByRole("button", { name: "Bearbeiten" }));
    await user.click(await screen.findByRole("button", { name: "+ Teilnehmende hinzufügen" }));
    await user.click(dropdown().getByRole("button", { name: "Mila Nowak" }));
    await user.click(screen.getByRole("button", { name: "Speichern" }));
    await screen.findByRole("button", { name: "Bearbeiten" });
    expect(await panel().findByText("Mila Nowak")).toBeInTheDocument();
    expect(panel().getByText("Anna Ärmel")).toBeInTheDocument();

    // Remove Anna: the refreshed detail carries Mila's new row with its id.
    await user.click(screen.getByRole("button", { name: "Bearbeiten" }));
    await panel().findByText("Mila Nowak");
    await user.click(panel().getAllByRole("button", { name: "Entfernen" })[0]);
    await user.click(screen.getByRole("button", { name: "Speichern" }));
    await screen.findByRole("button", { name: "Bearbeiten" });
    await waitFor(() => expect(panel().queryByText("Anna Ärmel")).not.toBeInTheDocument());
    expect(panel().getByText("Mila Nowak")).toBeInTheDocument();
    expect(attendees.map((a) => a.id)).toEqual([31]);
  });
});

describe("activities — Klettertreff: every field", () => {
  it("carries every edited field into the PATCH", async () => {
    detailReturns();
    let patched: Record<string, unknown> | null = null;
    server.use(
      http.patch(api("/api/members/klettertreff/9"), async ({ request }) => {
        patched = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json(KT);
      }),
    );
    const { user } = renderRoute("/kompass/klettertreff/9");
    await user.click(await screen.findByRole("button", { name: "Bearbeiten" }));

    const panel = document.querySelector(".tab-panel:not([hidden])") as HTMLElement;
    await fillEveryField(user, panel);
    await pickEverySelect(user, panel);
    await user.click(screen.getByRole("button", { name: "Speichern" }));

    await waitFor(() => expect(patched).not.toBeNull());
    expect(patched).toMatchObject({
      date: "2026-03-04",
      location: "Text",
      topic: "Text",
      group_id: 5,
    });
  });
});
