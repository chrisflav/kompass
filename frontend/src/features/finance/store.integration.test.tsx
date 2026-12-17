import { screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { api, djangoValidation, http, HttpResponse, server, useMe } from "../../test/server";
import { renderRoute, sortByEveryColumn } from "../../test/utils";

// The finance store: Rollen (RoleAssignment CRUD) and Regelwerke (the stored
// ruleset versions, their import and the dry run).

const ROLE_PERMS = [
  "finance.view_roleassignment",
  "finance.add_roleassignment",
  "finance.change_roleassignment",
  "finance.delete_roleassignment",
];

const ASSIGNMENTS = [
  {
    id: 1,
    role: "kassenwart",
    member: { id: 7, name: "Hannah Beckers" },
    valid_from: "2026-01-01",
    valid_to: null,
    comment: "gewählt",
  },
  {
    id: 2,
    role: "vorsitz",
    member: { id: 9, name: "Mila Nowak" },
    valid_from: "2025-01-01",
    valid_to: "2025-12-31",
    comment: "",
  },
];

const OPTIONS = [
  { id: 7, name: "Hannah Beckers" },
  { id: 9, name: "Mila Nowak" },
];

function rolesReturn(rows = ASSIGNMENTS) {
  server.use(
    http.get(api("/api/finance/roles"), () => HttpResponse.json(rows)),
    http.get(api("/api/finance/roles/member-options"), () => HttpResponse.json(OPTIONS)),
  );
}

function roleReturns(row = ASSIGNMENTS[0]) {
  server.use(
    http.get(api("/api/finance/roles/1"), () => HttpResponse.json(row)),
    http.get(api("/api/finance/roles/member-options"), () => HttpResponse.json(OPTIONS)),
  );
}

async function pick(user: ReturnType<typeof renderRoute>["user"], trigger: HTMLElement, name: string) {
  await user.click(trigger);
  const dropdown = document.querySelector(".ms-dropdown") as HTMLElement;
  await user.click(within(dropdown).getByRole("button", { name }));
}

describe("finance — Rollen", () => {
  it("lists the assignments, searches, filters and sorts", async () => {
    useMe({ permissions: ["finance.view_roleassignment"] });
    rolesReturn();
    const { user } = renderRoute("/kompass/finance/roles");
    expect(await screen.findByText("kassenwart")).toBeInTheDocument();
    expect(screen.getByText("Mila Nowak")).toBeInTheDocument();
    expect(screen.getByText("2 / 2")).toBeInTheDocument();
    // Without add_roleassignment there is nothing to create.
    expect(screen.queryByRole("button", { name: "Rolle vergeben" })).not.toBeInTheDocument();

    await sortByEveryColumn(user);
    await user.click(screen.getByRole("button", { name: /Rolle:/ }));
    const dropdown = document.querySelector(".ms-dropdown") as HTMLElement;
    await user.click(within(dropdown).getByRole("button", { name: "vorsitz" }));
    await waitFor(() => expect(screen.queryByText("kassenwart")).not.toBeInTheDocument());

    await user.click(screen.getByRole("button", { name: /Rolle:/ }));
    await user.click(
      within(document.querySelector(".ms-dropdown") as HTMLElement).getByRole("button", {
        name: "alle",
      }),
    );
    await user.type(screen.getByPlaceholderText("Suchen…"), "hannah");
    await waitFor(() => expect(screen.queryByText("Mila Nowak")).not.toBeInTheDocument());
  });

  it("says when no role is assigned", async () => {
    rolesReturn([]);
    renderRoute("/kompass/finance/roles");
    expect(await screen.findByText("Keine Rollen vergeben.")).toBeInTheDocument();
  });

  it("assigns a role and opens it", async () => {
    useMe({ permissions: ROLE_PERMS });
    rolesReturn();
    roleReturns({ ...ASSIGNMENTS[0], id: 1 });
    let body: unknown = null;
    server.use(
      http.post(api("/api/finance/roles"), async ({ request }) => {
        body = await request.json();
        return HttpResponse.json(ASSIGNMENTS[0]);
      }),
    );
    const { user } = renderRoute("/kompass/finance/roles");
    await user.click(await screen.findByRole("button", { name: "Rolle vergeben" }));
    const dialog = within(await screen.findByRole("dialog"));
    expect(dialog.getByRole("button", { name: "Anlegen" })).toBeDisabled();
    await user.type(dialog.getByLabelText(/^Rolle/), "kassenwart");
    await pick(user, dialog.getByRole("button", { name: /Mitglied wählen/ }), "Hannah Beckers");
    await user.type(dialog.getByLabelText(/^Gültig bis/), "2026-12-31");
    await user.type(dialog.getByLabelText("Kommentar"), "gewählt");
    await user.click(dialog.getByRole("button", { name: "Anlegen" }));

    await waitFor(() =>
      expect(body).toEqual({
        role: "kassenwart",
        member_id: 7,
        valid_from: null,
        valid_to: "2026-12-31",
        comment: "gewählt",
      }),
    );
    expect(await screen.findByText("Rolle vergeben.")).toBeInTheDocument();
    expect(await screen.findByText("kassenwart: Hannah Beckers")).toBeInTheDocument();
  });

  it("shows a rejected assignment and closes on Abbrechen", async () => {
    useMe({ permissions: ROLE_PERMS });
    rolesReturn();
    server.use(
      http.post(api("/api/finance/roles"), () =>
        djangoValidation({
          role: ["Dieses Feld darf nicht leer sein."],
          member_id: ["Bitte eine gültige Auswahl treffen."],
          valid_from: ["Kein Datum."],
          valid_to: ["Auch kein Datum."],
        }),
      ),
    );
    const { user } = renderRoute("/kompass/finance/roles");
    await user.click(await screen.findByRole("button", { name: "Rolle vergeben" }));
    const dialog = within(await screen.findByRole("dialog"));
    await user.type(dialog.getByLabelText(/^Rolle/), "x");
    await pick(user, dialog.getByRole("button", { name: /Mitglied wählen/ }), "Mila Nowak");
    await user.type(dialog.getByLabelText(/^Gültig ab/), "2026-03-01");
    await user.click(dialog.getByRole("button", { name: "Anlegen" }));
    expect(await dialog.findByText("Dieses Feld darf nicht leer sein.")).toBeInTheDocument();
    expect(dialog.getByText("Bitte eine gültige Auswahl treffen.")).toBeInTheDocument();
    expect(dialog.getByText("Kein Datum.")).toBeInTheDocument();
    expect(dialog.getByText("Auch kein Datum.")).toBeInTheDocument();

    await user.click(dialog.getByRole("button", { name: "Abbrechen" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  });

  it("shows an assignment read-only without the permissions to change it", async () => {
    useMe({ permissions: ["finance.view_roleassignment"] });
    server.use(http.get(api("/api/finance/roles/1"), () => HttpResponse.json(ASSIGNMENTS[0])));
    renderRoute("/kompass/finance/roles/1");
    expect(await screen.findByText("kassenwart: Hannah Beckers")).toBeInTheDocument();
    expect(screen.getByText("gewählt")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Bearbeiten" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Entfernen" })).not.toBeInTheDocument();
  });

  it("changes an assignment and reports a rejected change", async () => {
    useMe({ permissions: ROLE_PERMS });
    roleReturns({ ...ASSIGNMENTS[1], id: 1 });
    let attempt = 0;
    let patched: unknown = null;
    server.use(
      http.patch(api("/api/finance/roles/1"), async ({ request }) => {
        attempt += 1;
        if (attempt === 1) return djangoValidation({ role: ["Zu lang."] });
        patched = await request.json();
        return HttpResponse.json(ASSIGNMENTS[0]);
      }),
    );
    const { user } = renderRoute("/kompass/finance/roles/1");
    await user.click(await screen.findByRole("button", { name: "Bearbeiten" }));
    await user.click(screen.getByRole("button", { name: "Speichern" }));
    expect(await screen.findAllByText("Zu lang.")).not.toHaveLength(0);

    const role = screen.getByDisplayValue("vorsitz");
    await user.clear(role);
    await user.type(role, "kassenwart");
    await pick(user, screen.getByRole("button", { name: /Mila Nowak/ }), "Hannah Beckers");
    await user.clear(screen.getByDisplayValue("2025-12-31"));
    await user.type(document.querySelector("textarea") as HTMLElement, "neu");
    await user.click(screen.getByRole("button", { name: "Speichern" }));
    await waitFor(() =>
      expect(patched).toEqual({
        role: "kassenwart",
        member_id: 7,
        valid_from: "2025-01-01",
        valid_to: null,
        comment: "neu",
      }),
    );
    expect(await screen.findByText("Gespeichert.")).toBeInTheDocument();
  });

  it("keeps an unconfirmed holder pickable and leaves edit mode on Abbrechen", async () => {
    useMe({ permissions: ROLE_PERMS });
    roleReturns({ ...ASSIGNMENTS[0], member: { id: 3, name: "Ehemals Bestätigt" } });
    const { user } = renderRoute("/kompass/finance/roles/1");
    await user.click(await screen.findByRole("button", { name: "Bearbeiten" }));
    await user.click(await screen.findByRole("button", { name: /Ehemals Bestätigt/ }));
    const dropdown = document.querySelector(".ms-dropdown") as HTMLElement;
    expect(within(dropdown).getByRole("button", { name: "Hannah Beckers" })).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Abbrechen" }));
    expect(screen.queryByDisplayValue("kassenwart")).not.toBeInTheDocument();
  });

  it("removes an assignment once confirmed, and reports a refusal", async () => {
    useMe({ permissions: ROLE_PERMS });
    roleReturns();
    let attempt = 0;
    server.use(
      http.get(api("/api/finance/roles"), () => HttpResponse.json([])),
      http.delete(api("/api/finance/roles/1"), () => {
        attempt += 1;
        if (attempt === 1) return HttpResponse.json({ detail: "Nein." }, { status: 409 });
        return new HttpResponse(null, { status: 204 });
      }),
    );
    const { user } = renderRoute("/kompass/finance/roles/1");
    await user.click(await screen.findByRole("button", { name: "Entfernen" }));
    await user.click(
      within(await screen.findByRole("dialog")).getByRole("button", { name: "Entfernen" }),
    );
    expect(await screen.findByText("Nein.")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Entfernen" }));
    await user.click(
      within(await screen.findByRole("dialog")).getByRole("button", { name: "Entfernen" }),
    );
    expect(await screen.findByText("Rolle entfernt.")).toBeInTheDocument();
  });

  it("opens an assignment from its row and goes back", async () => {
    rolesReturn();
    roleReturns();
    const { user } = renderRoute("/kompass/finance/roles");
    await user.click(await screen.findByText("kassenwart"));
    expect(await screen.findByText("kassenwart: Hannah Beckers")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Zurück" }));
  });

  it("closes the create modal with ×", async () => {
    useMe({ permissions: ROLE_PERMS });
    rolesReturn();
    const { user } = renderRoute("/kompass/finance/roles");
    await user.click(await screen.findByRole("button", { name: "Rolle vergeben" }));
    await user.click(
      within(await screen.findByRole("dialog")).getByRole("button", { name: "Schließen" }),
    );
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  });

  it("reports an assignment that never reached the server", async () => {
    useMe({ permissions: ROLE_PERMS });
    rolesReturn();
    server.use(http.post(api("/api/finance/roles"), () => HttpResponse.error()));
    const { user } = renderRoute("/kompass/finance/roles");
    await user.click(await screen.findByRole("button", { name: "Rolle vergeben" }));
    const dialog = within(await screen.findByRole("dialog"));
    await user.type(dialog.getByLabelText(/^Rolle/), "kassenwart");
    await pick(user, dialog.getByRole("button", { name: /Mitglied wählen/ }), "Hannah Beckers");
    await user.click(dialog.getByRole("button", { name: "Anlegen" }));
    expect(await screen.findByText(/Keine Verbindung zum Server/)).toBeInTheDocument();
    expect(dialog.getByDisplayValue("kassenwart")).toBeInTheDocument();
  });

  it("copes with no comment, and edits the start date", async () => {
    useMe({ permissions: ROLE_PERMS });
    roleReturns({ ...ASSIGNMENTS[0], comment: null });
    const { user } = renderRoute("/kompass/finance/roles/1");
    await screen.findByText("kassenwart: Hannah Beckers");
    expect(screen.getAllByText("—").length).toBeGreaterThan(0);

    let patched: unknown = null;
    server.use(
      http.patch(api("/api/finance/roles/1"), async ({ request }) => {
        patched = await request.json();
        return HttpResponse.json(ASSIGNMENTS[0]);
      }),
    );
    await user.click(await screen.findByRole("button", { name: "Bearbeiten" }));
    // The comment textarea is blank even though the assignment's is null.
    expect(document.querySelector("textarea")).toHaveValue("");
    const from = screen.getByDisplayValue("2026-01-01");
    await user.clear(from);
    await user.type(from, "2026-02-01");
    await user.click(screen.getByRole("button", { name: "Speichern" }));
    await waitFor(() => expect(patched).toMatchObject({ valid_from: "2026-02-01" }));
  });

  it("reports a change that never reached the server", async () => {
    useMe({ permissions: ROLE_PERMS });
    roleReturns();
    server.use(http.patch(api("/api/finance/roles/1"), () => HttpResponse.error()));
    const { user } = renderRoute("/kompass/finance/roles/1");
    await user.click(await screen.findByRole("button", { name: "Bearbeiten" }));
    await user.click(screen.getByRole("button", { name: "Speichern" }));
    expect(await screen.findByText(/Keine Verbindung zum Server/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Speichern" })).toBeInTheDocument();
  });

  it("does nothing when the removal is cancelled", async () => {
    useMe({ permissions: ROLE_PERMS });
    roleReturns();
    let deleted = false;
    server.use(
      http.delete(api("/api/finance/roles/1"), () => {
        deleted = true;
        return new HttpResponse(null, { status: 204 });
      }),
    );
    const { user } = renderRoute("/kompass/finance/roles/1");
    await user.click(await screen.findByRole("button", { name: "Entfernen" }));
    await user.click(
      within(await screen.findByRole("dialog")).getByRole("button", { name: "Abbrechen" }),
    );
    expect(deleted).toBe(false);
    expect(screen.getByRole("button", { name: "Entfernen" })).toBeInTheDocument();
  });
});

/* --- Regelwerke ------------------------------------------------------------ */

const VERSION = {
  id: 1,
  name: "heidelberg",
  hash: "a".repeat(64),
  short_hash: "aaaaaaaaaaaa",
  state: 1,
  state_display: "Aktiv",
  valid_from: "2026-01-01T00:00:00Z",
  valid_to: null,
  cases_passed_at: "2026-01-01T00:00:00Z",
  statement_count: 3,
};

const DRAFT = {
  ...VERSION,
  id: 2,
  name: "kaputt",
  hash: "b".repeat(64),
  short_hash: "bbbbbbbbbbbb",
  state: 0,
  state_display: "Entwurf (nicht aktiviert)",
  cases_passed_at: null,
  statement_count: 0,
};

const DETAIL = {
  ...VERSION,
  context_version: 2,
  revision: "",
  engine_version: "Kompass 2.1",
  imported_at: "2026-01-01T00:00:00Z",
  activated_at: "2026-01-01T00:00:00Z",
  retired_at: null,
  supersedes: null,
  params: { ALLOWANCE_PER_DAY: "22" },
  manifest: { "__init__.py": "abc" },
  problems: [],
};

const DRY_RUN = {
  ruleset_id: 1,
  statement_id: 5,
  transfers: [
    {
      source: { kind: "section", member: null },
      destination: { kind: "member", member: { id: 7, name: "Hannah Beckers" } },
      amount: 10,
      category: "bill",
      rule_id: "bills",
      label: "Seil",
      explanation: "Beleg",
      reference: "",
    },
  ],
  errors: ["Etwas ging schief."],
  inputs: [
    { key: "allowance_to", label: "Aufwandsentschädigung an", type: "member_set", required: false },
    { key: "nights", label: "Nächte", type: "int", required: true },
  ],
  checks: [
    { ok: true, message: "Belege vorhanden" },
    { ok: false, message: "Ausfahrt fehlt" },
  ],
  constraints: [
    { name: "Freigabe", description: "Kassenwart", applicable: true, required: 1 },
    { name: "Vorstand", description: "", applicable: false, required: 2 },
  ],
};

function rulesetsReturn(rows = [VERSION, DRAFT], exists = true) {
  server.use(
    http.get(api("/api/finance/rulesets"), () => HttpResponse.json(rows)),
    http.get(api("/api/finance/rulesets/configuration"), () =>
      HttpResponse.json({ directory: "/config/rulesets/heidelberg", exists }),
    ),
  );
}

describe("finance — Regelwerke", () => {
  it("lists the versions, filters and sorts", async () => {
    useMe({ permissions: ["finance.view_ruleset"] });
    rulesetsReturn();
    const { user } = renderRoute("/kompass/finance/rulesets");
    expect(await screen.findByText("heidelberg")).toBeInTheDocument();
    expect(screen.getByText("Aktiv")).toBeInTheDocument();
    expect(await screen.findByText("/config/rulesets/heidelberg")).toBeInTheDocument();
    // Searches by name (and would also match the hash).
    await user.type(screen.getByPlaceholderText("Suchen…"), "heidelberg");
    await waitFor(() => expect(screen.queryByText("kaputt")).not.toBeInTheDocument());
    await user.clear(screen.getByPlaceholderText("Suchen…"));
    await sortByEveryColumn(user);
    await user.click(screen.getByRole("button", { name: /Status:/ }));
    const dropdown = document.querySelector(".ms-dropdown") as HTMLElement;
    await user.click(within(dropdown).getByRole("button", { name: "Entwurf (nicht aktiviert)" }));
    await waitFor(() => expect(screen.queryByText("heidelberg")).not.toBeInTheDocument());
    expect(screen.getByText("kaputt")).toBeInTheDocument();
  });

  it("says when nothing is stored and the configuration is missing", async () => {
    rulesetsReturn([], false);
    renderRoute("/kompass/finance/rulesets");
    expect(await screen.findByText("Keine Regelwerke gespeichert.")).toBeInTheDocument();
    expect(await screen.findByText(/dort liegt kein Regelwerk/)).toBeInTheDocument();
  });

  it("offers no import with only the view permission", async () => {
    useMe({ permissions: ["finance.view_ruleset"] });
    rulesetsReturn();
    renderRoute("/kompass/finance/rulesets");
    expect(await screen.findByText("heidelberg")).toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "Aus der Konfiguration importieren" }),
    ).not.toBeInTheDocument();
  });

  it("imports from the configuration", async () => {
    useMe({ permissions: ["finance.change_ruleset"] });
    rulesetsReturn();
    server.use(
      http.post(api("/api/finance/rulesets/import"), () =>
        HttpResponse.json({
          ruleset: VERSION,
          active: true,
          message: "heidelberg@aaaaaaaaaaaa ist jetzt aktiv.",
          problems: [],
        }),
      ),
    );
    const { user } = renderRoute("/kompass/finance/rulesets");
    await user.click(
      await screen.findByRole("button", { name: "Aus der Konfiguration importieren" }),
    );
    expect(await screen.findByText("heidelberg@aaaaaaaaaaaa ist jetzt aktiv.")).toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("shows why an import was stored as a draft, and a refused import", async () => {
    useMe({ permissions: ["finance.change_ruleset"] });
    rulesetsReturn();
    let attempt = 0;
    server.use(
      http.post(api("/api/finance/rulesets/import"), () => {
        attempt += 1;
        if (attempt === 1) {
          return HttpResponse.json({
            ruleset: DRAFT,
            active: false,
            message: "kaputt@bbbbbbbbbbbb wurde als Entwurf gespeichert.",
            problems: ["may not import socket"],
          });
        }
        return djangoValidation({ __all__: ["Unter /nirgends liegt kein Regelwerk."] });
      }),
    );
    const { user } = renderRoute("/kompass/finance/rulesets");
    const button = await screen.findByRole("button", { name: "Aus der Konfiguration importieren" });
    await user.click(button);
    expect(await screen.findByText("may not import socket")).toBeInTheDocument();
    expect(screen.getAllByText("kaputt@bbbbbbbbbbbb wurde als Entwurf gespeichert.")).not.toHaveLength(0);
    await user.click(button);
    expect(await screen.findAllByText(/Unter \/nirgends liegt kein Regelwerk./)).not.toHaveLength(0);
  });

  it("opens a version from its row, read-only", async () => {
    useMe({ permissions: ["finance.change_ruleset"] });
    rulesetsReturn();
    server.use(
      http.get(api("/api/finance/rulesets/1"), () =>
        HttpResponse.json({
          ...DETAIL,
          supersedes: { id: 9, name: "heidelberg", short_hash: "cccccccccccc" },
          problems: ["zu alt"],
          revision: "abc123",
          engine_version: "",
        }),
      ),
    );
    const { user } = renderRoute("/kompass/finance/rulesets");
    await user.click(await screen.findByText("heidelberg"));
    expect(await screen.findByText("heidelberg@aaaaaaaaaaaa")).toBeInTheDocument();
    expect(screen.getByText("heidelberg@cccccccccccc")).toBeInTheDocument();
    expect(screen.getByText("zu alt")).toBeInTheDocument();
    expect(screen.getByText(/ALLOWANCE_PER_DAY/)).toBeInTheDocument();
    // No engine version reported falls back to the same dash as other optional fields.
    expect(screen.getAllByText("—").length).toBeGreaterThan(0);
    // `change_ruleset` admits the page, but the dry run asks for view.
    expect(screen.queryByText("Probelauf")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Bearbeiten" })).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Zurück" }));
  });

  it("runs a version against a statement", async () => {
    useMe({ permissions: ["finance.view_ruleset"] });
    let asked: string | null = null;
    server.use(
      http.get(api("/api/finance/rulesets/1"), () => HttpResponse.json(DETAIL)),
      http.get(api("/api/finance/statements"), () =>
        HttpResponse.json([
          { id: 5, title: "F26-05 Klettern", status_display: "Entwurf" },
        ]),
      ),
      http.get(api("/api/finance/rulesets/1/dry-run"), ({ request }) => {
        asked = new URL(request.url).searchParams.get("statement_id");
        return HttpResponse.json(DRY_RUN);
      }),
    );
    const { user } = renderRoute("/kompass/finance/rulesets/1");
    expect(await screen.findByRole("heading", { name: "Probelauf" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Probelauf" })).toBeDisabled();
    await pick(
      user,
      screen.getByRole("button", { name: /Abrechnung wählen/ }),
      "5 — F26-05 Klettern (Entwurf)",
    );
    await user.click(screen.getByRole("button", { name: "Probelauf" }));

    expect(await screen.findByText("Seil")).toBeInTheDocument();
    expect(asked).toBe("5");
    expect(screen.getByText("die Sektion")).toBeInTheDocument();
    expect(screen.getByText("Etwas ging schief.")).toBeInTheDocument();
    expect(screen.getByText(/Aufwandsentschädigung an/)).toBeInTheDocument();
    expect(screen.getByText(/member_set, optional/)).toBeInTheDocument();
    expect(screen.getByText(/✗ Ausfahrt fehlt/)).toBeInTheDocument();
    expect(screen.getByText(/✓ Belege vorhanden/)).toBeInTheDocument();
    expect(screen.getByText(/1 Unterschrift$/)).toBeInTheDocument();
    expect(screen.getByText(/2 Unterschriften \(trifft nicht zu\)/)).toBeInTheDocument();
  });

  it("says when a dry run has nothing to show, and shows a refusal", async () => {
    useMe({ permissions: ["finance.view_ruleset"] });
    let attempt = 0;
    server.use(
      http.get(api("/api/finance/rulesets/1"), () => HttpResponse.json(DETAIL)),
      http.get(api("/api/finance/statements"), () =>
        HttpResponse.json([
          { id: 5, title: "F26-05 Klettern", status_display: "Entwurf" },
          { id: 6, title: "F26-06 Kaputt", status_display: "Entwurf" },
        ]),
      ),
      http.get(api("/api/finance/rulesets/1/dry-run"), () => {
        attempt += 1;
        if (attempt === 1) {
          return HttpResponse.json({
            ...DRY_RUN,
            transfers: [],
            errors: [],
            inputs: [],
            checks: [],
            constraints: [],
          });
        }
        return djangoValidation({ __all__: ["does not export a ruleset"] });
      }),
    );
    const { user } = renderRoute("/kompass/finance/rulesets/1");
    await pick(
      user,
      await screen.findByRole("button", { name: /Abrechnung wählen/ }),
      "5 — F26-05 Klettern (Entwurf)",
    );
    await user.click(screen.getByRole("button", { name: "Probelauf" }));
    expect(await screen.findByText("Keine Zahlungen.")).toBeInTheDocument();
    expect(screen.getAllByText("Keine.")).toHaveLength(3);
    expect(screen.queryByRole("heading", { name: "Probleme" })).not.toBeInTheDocument();

    await pick(
      user,
      screen.getByRole("button", { name: /5 — F26-05 Klettern/ }),
      "6 — F26-06 Kaputt (Entwurf)",
    );
    await user.click(screen.getByRole("button", { name: "Probelauf" }));
    expect(await screen.findAllByText(/does not export a ruleset/)).not.toHaveLength(0);
  });
});
