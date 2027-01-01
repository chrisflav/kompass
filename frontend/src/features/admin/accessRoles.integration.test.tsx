import { screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { api, djangoValidation, http, HttpResponse, server, useMe, grant } from "../../test/server";
import { renderRoute, sortByEveryColumn } from "../../test/utils";

const REGISTRY = {
  capabilities: [
    { name: "kompass.use", label: "Kompass benutzen", section: "kompass", scopes: [] },
    { name: "members.view", label: "Mitglieder ansehen", section: "members", scopes: ["all", "led_groups", "groups", "self"] },
    { name: "ledgers.manage", label: "Kassen verwalten", section: "finance", scopes: [] },
    { name: "events.manage", label: "Termine verwalten", section: "activities", scopes: [] },
  ],
  sections: [
    { key: "kompass", label: "Kompass" },
    { key: "members", label: "Mitglieder" },
    { key: "activities", label: "Aktivitäten" },
    { key: "finance", label: "Finanzen" },
  ],
  scopes: [
    { scope: "all", label: "alle" },
    { scope: "led_groups", label: "meine Gruppen" },
    { scope: "led_excursions", label: "meine Ausfahrten" },
    { scope: "own", label: "eigene" },
    { scope: "self", label: "nur ich selbst" },
    { scope: "groups", label: "bestimmte Gruppen" },
  ],
  templates: [
    {
      key: "jugendleiter",
      name: "Jugendleiter*in",
      description: "Leitet Gruppen.",
      grants: [{ capability: "members.view", scope: "led_groups", groups: [] }],
    },
  ],
  groups: [
    { id: 3, name: "Kletterkobolde" },
    { id: 4, name: "Gipfelstürmer" },
  ],
};

const BRIEF = {
  id: 1,
  name: "Kasse",
  description: "Die Kasse",
  imported: false,
  held_by: null,
  key: null,
  assign_on_signup: false,
  oidc_groups: [],
  grant_count: 2,
  holder_count: 1,
};

const ASSIGNMENT = {
  id: 9,
  subject: { kind: "member", id: 42, name: "Anna Alpin" },
  valid_from: "2026-01-01",
  valid_to: null,
  active: true,
  source: "manual",
  comment: "Saison",
  permissions: { change: true, delete: true },
};

const ROLE = {
  ...BRIEF,
  grants: [
    { capability: "ledgers.manage", scope: null, groups: [] },
    { capability: "members.view", scope: "groups", groups: [{ id: 3, name: "Kletterkobolde" }] },
  ],
  assignments: [ASSIGNMENT],
  permissions: { change: true, delete: true, assign: true },
};

const BASE = {
  ...BRIEF,
  id: 2,
  name: "Kompass",
  description: "",
  imported: true,
  held_by: "staff",
  key: "kompass",
  assign_on_signup: true,
  oidc_groups: ["jdav-staff"],
  grant_count: 20,
  holder_count: 0,
};

// A refusal written for the user (`Forbidden`), which the SPA shows as it is.
const REFUSAL = {
  displayable: true,
  detail: "Du kannst keine Rechte vergeben, die du selbst nicht hast: Termine verwalten",
};

function registryReturns() {
  server.use(http.get(api("/api/access/capabilities"), () => HttpResponse.json(REGISTRY)));
}

function roleReturns(role: object = ROLE, id = 1) {
  registryReturns();
  server.use(http.get(api(`/api/access/roles/${id}`), () => HttpResponse.json(role)));
}

describe("Rollen — list", () => {
  it("lists the roles with what they grant and who holds them", async () => {
    server.use(http.get(api("/api/access/roles"), () => HttpResponse.json([BRIEF, BASE])));
    roleReturns();
    const { user } = renderRoute("/kompass/roles");
    expect(await screen.findByText("Kasse")).toBeInTheDocument();
    expect(screen.getByText("alle Konten mit Kompass-Zugang")).toBeInTheDocument();
    expect(screen.getByText("übernommen")).toBeInTheDocument();
    expect(screen.getByText("in Kompass")).toBeInTheDocument();
    expect(screen.getByText("jdav-staff")).toBeInTheDocument();
    await sortByEveryColumn(user);
    await user.click(screen.getByText("Kasse"));
    expect(await screen.findByRole("heading", { name: "Rechte" })).toBeInTheDocument();
  });

  it("searches the roles, and closes the new role's dialog with ×", async () => {
    server.use(http.get(api("/api/access/roles"), () => HttpResponse.json([BRIEF, BASE])));
    registryReturns();
    const { user } = renderRoute("/kompass/roles");
    await screen.findByText("Kasse");
    await user.type(screen.getByPlaceholderText("Suchen…"), "kass");
    expect(screen.queryByText("alle Konten mit Kompass-Zugang")).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Neue Rolle" }));
    await user.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "Schließen" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  });

  it("offers a new role only with roles.manage", async () => {
    useMe({ grants: grant("roles.view") });
    server.use(http.get(api("/api/access/roles"), () => HttpResponse.json([BRIEF])));
    renderRoute("/kompass/roles");
    await screen.findByText("Kasse");
    expect(screen.queryByRole("button", { name: "Neue Rolle" })).not.toBeInTheDocument();
  });

  it("is in the Verwaltung menu with roles.view", async () => {
    useMe({ grants: grant("roles.view") });
    server.use(http.get(api("/api/access/roles"), () => HttpResponse.json([])));
    const { user } = renderRoute("/kompass/roles");
    expect(await screen.findByText("Keine Rollen.")).toBeInTheDocument();
    await user.click(screen.getAllByRole("button", { name: /Verwaltung/ })[0]);
    expect(screen.getAllByRole("link", { name: "Rollen" }).length).toBeGreaterThan(0);
  });

  it("creates a role from a template and opens it", async () => {
    server.use(http.get(api("/api/access/roles"), () => HttpResponse.json([])));
    registryReturns();
    let body: Record<string, unknown> | null = null;
    server.use(
      http.post(api("/api/access/roles"), async ({ request }) => {
        body = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json({ ...ROLE, id: 5, name: "Leitung" }, { status: 201 });
      }),
      http.get(api("/api/access/roles/5"), () => HttpResponse.json({ ...ROLE, id: 5, name: "Leitung" })),
    );
    const { user } = renderRoute("/kompass/roles");
    await user.click(await screen.findByRole("button", { name: "Neue Rolle" }));
    const dialog = within(await screen.findByRole("dialog"));
    await user.type(dialog.getByLabelText(/Name/), "Leitung");
    await user.click(dialog.getByRole("button", { name: /ohne Vorlage/ }));
    await user.click(await screen.findByRole("button", { name: "Jugendleiter*in" }));
    await user.click(dialog.getByRole("button", { name: "Anlegen" }));
    await waitFor(() => expect(body).not.toBeNull());
    expect(body).toEqual({
      name: "Leitung",
      description: "Leitet Gruppen.",
      grants: [{ capability: "members.view", scope: "led_groups", groups: [] }],
      template: "jugendleiter",
    });
    expect(await screen.findByText("Rolle angelegt.")).toBeInTheDocument();
    expect(await screen.findAllByText("Leitung")).not.toHaveLength(0);
  });

  it("shows why a new role was refused, and its field errors", async () => {
    server.use(http.get(api("/api/access/roles"), () => HttpResponse.json([])));
    registryReturns();
    server.use(
      http.post(api("/api/access/roles"), () => djangoValidation({ name: ["Rolle mit diesem Name existiert bereits."] })),
    );
    const { user } = renderRoute("/kompass/roles");
    await user.click(await screen.findByRole("button", { name: "Neue Rolle" }));
    const dialog = within(await screen.findByRole("dialog"));
    await user.type(dialog.getByLabelText(/Name/), "Kasse");
    await user.type(dialog.getByLabelText("Beschreibung"), "Zweite");
    await user.click(dialog.getByRole("button", { name: "Anlegen" }));
    expect(await dialog.findByRole("alert")).toHaveTextContent("existiert bereits");
    expect(dialog.getAllByText(/existiert bereits/).length).toBeGreaterThan(1);
    await user.click(dialog.getByRole("button", { name: "Abbrechen" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  });
});

describe("Rollen — a role's rights", () => {
  it("shows the grants by section, with their scopes and groups", async () => {
    roleReturns();
    renderRoute("/kompass/roles/1");
    expect(await screen.findByText("Kassen verwalten")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Finanzen" })).toBeInTheDocument();
    expect(screen.getByText(/bestimmte Gruppen: Kletterkobolde/)).toBeInTheDocument();
    // Sections without a grant are left out.
    expect(screen.queryByRole("heading", { name: "Aktivitäten" })).not.toBeInTheDocument();
  });

  it("says when a role grants nothing, and names an implicit role's holders", async () => {
    roleReturns({ ...ROLE, ...BASE, grants: [], assignments: [], permissions: { change: false, delete: false, assign: false } }, 2);
    renderRoute("/kompass/roles/2");
    expect(await screen.findByText("Diese Rolle gibt keine Rechte.")).toBeInTheDocument();
    expect(screen.getByText(/Übernommen aus den Rechtegruppen/)).toBeInTheDocument();
    expect(screen.getByText("ohne Zuweisung: alle Konten mit Kompass-Zugang")).toBeInTheDocument();
    expect(screen.getByText("kompass")).toBeInTheDocument();
    expect(screen.getByText("Jedes neue Konto bekommt diese Rolle.")).toBeInTheDocument();
    expect(screen.getByText("jdav-staff")).toBeInTheDocument();
    expect(screen.getByText("Niemand hat diese Rolle durch eine Zuweisung.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Bearbeiten" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Löschen" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Rolle vergeben" })).not.toBeInTheDocument();
  });

  it("edits the name, description and grants, scope by scope", async () => {
    roleReturns();
    let body: Record<string, unknown> | null = null;
    server.use(
      http.patch(api("/api/access/roles/1"), async ({ request }) => {
        body = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json(ROLE);
      }),
    );
    const { user } = renderRoute("/kompass/roles/1");
    await user.click(await screen.findByRole("button", { name: "Bearbeiten" }));
    const name = screen.getByDisplayValue("Kasse");
    await user.clear(name);
    await user.type(name, "Kasse neu");
    await user.type(screen.getByDisplayValue("Die Kasse"), "!");
    // Kompass access is not a role's to give: no checkbox for it.
    expect(screen.queryByText("Kompass benutzen")).not.toBeInTheDocument();
    await user.click(screen.getByLabelText("Kassen verwalten"));
    await user.click(screen.getByLabelText("Termine verwalten"));
    await user.click(screen.getByLabelText("Mitglieder ansehen: meine Gruppen"));
    // Another group for "bestimmte Gruppen".
    await user.click(screen.getByRole("button", { name: /Gruppen wählen/ }));
    await user.click(within(document.querySelector(".ms-dropdown") as HTMLElement).getByText("Gipfelstürmer"));
    await user.click(screen.getByRole("button", { name: "Speichern" }));
    await waitFor(() => expect(body).not.toBeNull());
    expect(body).toEqual({
      name: "Kasse neu",
      description: "Die Kasse!",
      grants: [
        { capability: "members.view", scope: "groups", groups: [3, 4] },
        { capability: "events.manage", scope: null, groups: [] },
        { capability: "members.view", scope: "led_groups", groups: [] },
      ],
    });
    expect(await screen.findByText("Gespeichert.")).toBeInTheDocument();
  });

  it("marks what the caller does not hold itself", async () => {
    useMe({ grants: { ...grant("roles.manage", "ledgers.manage", "members.view@led_groups"), "members.view": [{ scope: "groups", groups: [3] }, { scope: "led_groups", groups: [] }] } });
    roleReturns();
    const { user } = renderRoute("/kompass/roles/1");
    await user.click(await screen.findByRole("button", { name: "Bearbeiten" }));
    const row = (label: string) => screen.getByLabelText(label, { exact: false }).closest("label") as HTMLElement;
    expect(row("Kassen verwalten")).not.toHaveTextContent("hast du nicht");
    expect(row("Termine verwalten")).toHaveTextContent("hast du nicht");
    expect(row("Mitglieder ansehen: meine Gruppen")).not.toHaveTextContent("hast du nicht");
    expect(row("Mitglieder ansehen: alle")).toHaveTextContent("hast du nicht");
    // Kletterkobolde is held; adding Gipfelstürmer is not.
    expect(row("Mitglieder ansehen: bestimmte Gruppen")).not.toHaveTextContent("hast du nicht");
    await user.click(screen.getByRole("button", { name: /Gruppen wählen/ }));
    await user.click(within(document.querySelector(".ms-dropdown") as HTMLElement).getByText("Gipfelstürmer"));
    expect(row("Mitglieder ansehen: bestimmte Gruppen")).toHaveTextContent("hast du nicht");
  });

  it("shows the refusal of a change on the page, and leaves editing on Abbrechen", async () => {
    roleReturns();
    server.use(http.patch(api("/api/access/roles/1"), () => HttpResponse.json(REFUSAL, { status: 403 })));
    const { user } = renderRoute("/kompass/roles/1");
    await user.click(await screen.findByRole("button", { name: "Bearbeiten" }));
    await user.click(screen.getByLabelText("Mitglieder ansehen: bestimmte Gruppen"));
    await user.click(screen.getByRole("button", { name: "Speichern" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Termine verwalten");
    await user.click(screen.getByRole("button", { name: "Abbrechen" }));
    expect(screen.getByRole("button", { name: "Bearbeiten" })).toBeInTheDocument();
  });

  it("deletes a role once confirmed", async () => {
    roleReturns();
    let deleted = false;
    server.use(
      http.delete(api("/api/access/roles/1"), () => {
        deleted = true;
        return new HttpResponse(null, { status: 204 });
      }),
      http.get(api("/api/access/roles"), () => HttpResponse.json([])),
    );
    const { user } = renderRoute("/kompass/roles/1");
    await user.click(await screen.findByRole("button", { name: "Löschen" }));
    await user.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "Löschen" }));
    await waitFor(() => expect(deleted).toBe(true));
    expect(await screen.findByText("Keine Rollen.")).toBeInTheDocument();
  });

  it("reports a refused delete", async () => {
    roleReturns();
    server.use(http.delete(api("/api/access/roles/1"), () => HttpResponse.json(REFUSAL, { status: 403 })));
    const { user } = renderRoute("/kompass/roles/1");
    await user.click(await screen.findByRole("button", { name: "Löschen" }));
    await user.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "Löschen" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Termine verwalten");
  });

  it("goes back to the list", async () => {
    roleReturns();
    server.use(http.get(api("/api/access/roles"), () => HttpResponse.json([BRIEF])));
    const { user } = renderRoute("/kompass/roles/1");
    await user.click(await screen.findByRole("button", { name: "Zurück" }));
    expect(await screen.findByRole("button", { name: "Neue Rolle" })).toBeInTheDocument();
  });
});

describe("Rollen — holders", () => {
  it("lists the holders with their validity and source", async () => {
    roleReturns({
      ...ROLE,
      assignments: [
        ASSIGNMENT,
        {
          ...ASSIGNMENT,
          id: 10,
          subject: { kind: "group", id: 3, name: "Kletterkobolde" },
          valid_to: "2026-06-30",
          active: false,
          source: "migration",
          comment: "",
          permissions: { change: false, delete: false },
        },
        // An account the caller may not see: the API sends no name.
        { ...ASSIGNMENT, id: 11, subject: { kind: "user", id: 12, name: null }, source: "oidc", permissions: { change: false, delete: false } },
      ],
    });
    renderRoute("/kompass/roles/1");
    expect(await screen.findByText("Mitglied: Anna Alpin")).toBeInTheDocument();
    expect(screen.getByText("Gruppe: Kletterkobolde")).toBeInTheDocument();
    expect(screen.getByText("Konto: nicht sichtbar (#12)")).toBeInTheDocument();
    expect(screen.getByText("übernommen")).toBeInTheDocument();
    expect(screen.getByText("von Hand")).toBeInTheDocument();
    // Only the assignment made by hand has actions.
    expect(screen.getAllByRole("button", { name: "Beenden" })).toHaveLength(1);
  });

  it("assigns the role to an account found by name, with dates", async () => {
    roleReturns();
    let body: Record<string, unknown> | null = null;
    server.use(
      http.get(api("/api/access/subjects"), () =>
        HttpResponse.json({
          users: [{ kind: "user", id: 7, name: "hannah.becker" }],
          members: [{ kind: "member", id: 42, name: "Hannah Beckers" }],
          groups: [],
        }),
      ),
      http.post(api("/api/access/roles/1/assignments"), async ({ request }) => {
        body = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json(ROLE, { status: 201 });
      }),
    );
    const { user } = renderRoute("/kompass/roles/1");
    await user.click(await screen.findByRole("button", { name: "Rolle vergeben" }));
    const dialog = within(await screen.findByRole("dialog"));
    await user.click(dialog.getByRole("button", { name: /Mitglied/ }));
    await user.click(await screen.findByRole("button", { name: "Konto" }));
    await user.type(dialog.getByPlaceholderText("Name"), "hannah");
    await user.click(await dialog.findByRole("button", { name: "hannah.becker" }));
    expect(dialog.getByText("hannah.becker")).toBeInTheDocument();
    // Picked, then changed, then picked again.
    await user.click(dialog.getByRole("button", { name: "Ändern" }));
    await user.click(await dialog.findByRole("button", { name: "hannah.becker" }));
    await user.type(dialog.getByLabelText(/Gültig ab/), "2027-02-01");
    await user.type(dialog.getByLabelText(/Gültig bis/), "2027-12-31");
    await user.type(dialog.getByLabelText("Kommentar"), "Vertretung");
    await user.click(dialog.getByRole("button", { name: "Vergeben" }));
    await waitFor(() => expect(body).not.toBeNull());
    expect(body).toEqual({ user_id: 7, valid_from: "2027-02-01", valid_to: "2027-12-31", comment: "Vertretung" });
    expect(await screen.findByText("Rolle vergeben.")).toBeInTheDocument();
  });

  it("says when nobody matches, and shows a refused assignment", async () => {
    roleReturns();
    server.use(
      http.get(api("/api/access/subjects"), ({ request }) =>
        HttpResponse.json({
          users: [],
          members: new URL(request.url).searchParams.get("q") === "x" ? [] : [{ kind: "member", id: 42, name: "Anna Alpin" }],
          groups: [],
        }),
      ),
      http.post(api("/api/access/roles/1/assignments"), () =>
        djangoValidation({ valid_to: ["Das Ende darf nicht vor dem Beginn liegen."] }),
      ),
    );
    const { user } = renderRoute("/kompass/roles/1");
    await user.click(await screen.findByRole("button", { name: "Rolle vergeben" }));
    const dialog = within(await screen.findByRole("dialog"));
    await user.type(dialog.getByPlaceholderText("Name"), "x");
    expect(await dialog.findByText("Keine Treffer.")).toBeInTheDocument();
    await user.clear(dialog.getByPlaceholderText("Name"));
    await user.type(dialog.getByPlaceholderText("Name"), "anna");
    await user.click(await dialog.findByRole("button", { name: "Anna Alpin" }));
    await user.click(dialog.getByRole("button", { name: "Vergeben" }));
    expect(await dialog.findByRole("alert")).toHaveTextContent("Das Ende darf nicht vor dem Beginn liegen.");
    await user.click(dialog.getByRole("button", { name: "Abbrechen" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  });

  it("closes the dialogs of the holders with ×", async () => {
    roleReturns();
    const { user } = renderRoute("/kompass/roles/1");
    for (const name of ["Rolle vergeben", "Ändern"]) {
      await user.click(await screen.findByRole("button", { name }));
      await user.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "Schließen" }));
      await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    }
  });

  it("ends an assignment today", async () => {
    roleReturns();
    let body: Record<string, unknown> | null = null;
    server.use(
      http.patch(api("/api/access/roles/1/assignments/9"), async ({ request }) => {
        body = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json(ROLE);
      }),
    );
    const { user } = renderRoute("/kompass/roles/1");
    await user.click(await screen.findByRole("button", { name: "Beenden" }));
    await waitFor(() => expect(body).not.toBeNull());
    expect(body).toEqual({ valid_to: new Date().toLocaleDateString("sv") });
    expect(await screen.findByText("Zuweisung beendet.")).toBeInTheDocument();
  });

  it("changes an assignment's dates and comment", async () => {
    roleReturns({ ...ROLE, assignments: [{ ...ASSIGNMENT, valid_to: "2026-12-31" }] });
    let body: Record<string, unknown> | null = null;
    server.use(
      http.patch(api("/api/access/roles/1/assignments/9"), async ({ request }) => {
        body = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json(ROLE);
      }),
    );
    const { user } = renderRoute("/kompass/roles/1");
    await user.click(await screen.findByRole("button", { name: "Ändern" }));
    const dialog = within(await screen.findByRole("dialog", { name: "Zuweisung bearbeiten" }));
    await user.clear(dialog.getByLabelText(/Gültig bis/));
    await user.clear(dialog.getByLabelText("Kommentar"));
    await user.type(dialog.getByLabelText("Kommentar"), "offen");
    await user.click(dialog.getByRole("button", { name: "Speichern" }));
    await waitFor(() => expect(body).not.toBeNull());
    expect(body).toEqual({ valid_from: "2026-01-01", valid_to: null, comment: "offen" });
  });

  it("shows a refused change of an assignment, and closes on Abbrechen", async () => {
    roleReturns();
    server.use(
      http.patch(api("/api/access/roles/1/assignments/9"), () => djangoValidation({ valid_to: ["Das Ende darf nicht vor dem Beginn liegen."] })),
    );
    const { user } = renderRoute("/kompass/roles/1");
    await user.click(await screen.findByRole("button", { name: "Ändern" }));
    const dialog = within(await screen.findByRole("dialog", { name: "Zuweisung bearbeiten" }));
    await user.clear(dialog.getByLabelText(/Gültig ab/));
    await user.click(dialog.getByRole("button", { name: "Speichern" }));
    expect(await dialog.findByRole("alert")).toHaveTextContent("Das Ende darf nicht vor dem Beginn liegen.");
    await user.click(dialog.getByRole("button", { name: "Abbrechen" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  });

  it("deletes an assignment once confirmed, and shows a refusal", async () => {
    roleReturns();
    let calls = 0;
    server.use(
      http.delete(api("/api/access/roles/1/assignments/9"), () => {
        calls += 1;
        return calls === 1 ? HttpResponse.json(REFUSAL, { status: 403 }) : HttpResponse.json(ROLE);
      }),
    );
    const { user } = renderRoute("/kompass/roles/1");
    await user.click(await screen.findByRole("button", { name: "Entfernen" }));
    await user.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "Löschen" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Termine verwalten");
    await user.click(screen.getByRole("button", { name: "Entfernen" }));
    await user.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "Löschen" }));
    expect(await screen.findByText("Zuweisung gelöscht.")).toBeInTheDocument();
  });
});
