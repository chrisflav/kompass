import { screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it } from "vitest";

import { api, djangoValidation, http, HttpResponse, server, useMe } from "../../test/server";
import {
  fillEveryField,
  pickEverySelect,
  renderRoute,
  sortByEveryColumn,
} from "../../test/utils";

const USERS = [
  {
    id: 1,
    username: "jdav_admin",
    is_active: true,
    is_staff: true,
    is_superuser: true,
    last_login: "2026-07-12T09:00:00Z",
    groups: [],
    member_name: "Tobias Werner",
  },
  {
    id: 2,
    username: "hannah.becker",
    is_active: true,
    is_staff: true,
    is_superuser: false,
    last_login: null,
    groups: ["Standard"],
    member_name: "Hannah Beckers",
  },
];

const GROUPS = [{ id: 1, name: "Standard", permission_count: 15, user_count: 5 }];

describe("users list", () => {
  it("lists accounts with their linked member and rights", async () => {
    server.use(http.get(api("/api/logindata/users"), () => HttpResponse.json(USERS)));
    renderRoute("/kompass/users");

    expect(await screen.findByText("jdav_admin")).toBeInTheDocument();
    expect(screen.getByText("Tobias Werner")).toBeInTheDocument();
    expect(screen.getByText("Standard")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Neue*r Benutzer*in" })).toBeInTheDocument();
  });

  it("offers creating an account only with the change permission too", async () => {
    // Django's UserAdmin refuses its add view without it, and so does the API.
    useMe({ permissions: ["logindata.view_logindatum", "logindata.add_logindatum"] });
    server.use(http.get(api("/api/logindata/users"), () => HttpResponse.json(USERS)));
    renderRoute("/kompass/users");

    expect(await screen.findByText("jdav_admin")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Neue*r Benutzer*in" })).not.toBeInTheDocument();
  });

  it("explains a 403 without leaking the permission codename", async () => {
    useMe({ permissions: [] });
    server.use(
      http.get(api("/api/logindata/users"), () =>
        HttpResponse.json({ detail: "logindata.view_logindatum" }, { status: 403 }),
      ),
    );
    renderRoute("/kompass/users");

    expect(await screen.findByText("Dazu fehlt dir die Berechtigung.")).toBeInTheDocument();
    expect(screen.queryByText(/logindata\.view_logindatum/)).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Neue*r Benutzer*in" })).not.toBeInTheDocument();
  });

  it("surfaces Django's own password rules on create", async () => {
    server.use(
      http.get(api("/api/logindata/users"), () => HttpResponse.json(USERS)),
      http.post(api("/api/logindata/users"), () =>
        djangoValidation({ password2: ["Die beiden Passwörter stimmen nicht überein."] }),
      ),
    );
    const { user } = renderRoute("/kompass/users");
    await screen.findByText("jdav_admin");
    await user.click(screen.getByRole("button", { name: "Neue*r Benutzer*in" }));

    const dialog = within(await screen.findByRole("dialog"));
    await user.type(dialog.getByLabelText(/Benutzername/), "neu");
    await user.type(dialog.getByLabelText(/^Passwort \*/), "abc");
    await user.type(dialog.getByLabelText(/Passwort wiederholen/), "xyz");
    await user.click(dialog.getByRole("button", { name: "Anlegen" }));

    expect(
      await screen.findAllByText("Die beiden Passwörter stimmen nicht überein."),
    ).not.toHaveLength(0);
  });
});

describe("users list — search, filter and create", () => {
  function listReturns(rows = USERS) {
    server.use(http.get(api("/api/logindata/users"), () => HttpResponse.json(rows)));
  }

  it("searches by username and by linked member", async () => {
    listReturns();
    const { user } = renderRoute("/kompass/users");
    await screen.findByText("jdav_admin");

    await user.type(screen.getByPlaceholderText("Suchen…"), "hannah");
    await waitFor(() => expect(screen.queryByText("jdav_admin")).not.toBeInTheDocument());
    expect(screen.getByText("hannah.becker")).toBeInTheDocument();
  });

  it("searches by username, member and rights group, and filters by the flags", async () => {
    listReturns();
    const { user } = renderRoute("/kompass/users");
    await screen.findByText("jdav_admin");

    await user.type(screen.getByPlaceholderText("Suchen…"), "standard");
    await waitFor(() => expect(screen.queryByText("jdav_admin")).not.toBeInTheDocument());
    await user.clear(screen.getByPlaceholderText("Suchen…"));

    await user.click(await screen.findByRole("button", { name: /Aktiv:/ }));
    await user.click(
      within(document.querySelector(".ms-dropdown") as HTMLElement).getByRole("button", {
        name: "Nein",
      }),
    );
    await waitFor(() => expect(screen.getByText("0 / 2")).toBeInTheDocument());

    await user.click(screen.getByRole("button", { name: "Filter zurücksetzen" }));
    await user.click(await screen.findByRole("button", { name: /Kompass-Zugang:/ }));
    await user.click(
      within(document.querySelector(".ms-dropdown") as HTMLElement).getByRole("button", {
        name: "Nein",
      }),
    );
    await waitFor(() => expect(screen.getByText("0 / 2")).toBeInTheDocument());
  });

  it("sorts by every column in both directions", async () => {
    listReturns();
    const { user } = renderRoute("/kompass/users");
    await screen.findByText("jdav_admin");
    await sortByEveryColumn(user);
    expect(screen.getAllByRole("row")).toHaveLength(3);
  });

  it("hides the create button without the permission", async () => {
    useMe({ permissions: ["logindata.view_logindatum"] });
    listReturns();
    renderRoute("/kompass/users");
    await screen.findByText("jdav_admin");
    expect(screen.queryByRole("button", { name: "Neue*r Benutzer*in" })).not.toBeInTheDocument();
  });

  it("offers no create to holders of the unused auth.*_user permissions", async () => {
    // The API checks the admin's proxy permissions, logindata.*_logindatum;
    // Django's own auth.*_user grant nothing there.
    useMe({ permissions: ["auth.view_user", "auth.add_user"] });
    listReturns();
    renderRoute("/kompass/users");
    await screen.findByText("jdav_admin");
    expect(screen.queryByRole("button", { name: "Neue*r Benutzer*in" })).not.toBeInTheDocument();
  });

  it("says so when no account is visible", async () => {
    listReturns([]);
    renderRoute("/kompass/users");
    expect(await screen.findByText("Keine Benutzer*innen sichtbar.")).toBeInTheDocument();
  });

  it("creates an account and opens it", async () => {
    listReturns();
    let body: unknown = null;
    server.use(
      http.post(api("/api/logindata/users"), async ({ request }) => {
        body = await request.json();
        return HttpResponse.json({ ...USERS[1], id: 3, username: "neu" });
      }),
      http.get(api("/api/logindata/users/3"), () =>
        HttpResponse.json({
          id: 3,
          username: "neu",
          is_active: true,
          is_staff: true,
          is_superuser: false,
          last_login: null,
          date_joined: "2026-08-01T00:00:00Z",
          groups: [],
          member_id: null,
          member_name: null,
        }),
      ),
      http.get(api("/api/logindata/permission-groups"), () => HttpResponse.json(GROUPS)),
    );
    const { user } = renderRoute("/kompass/users");
    await user.click(await screen.findByRole("button", { name: "Neue*r Benutzer*in" }));

    const dialog = within(await screen.findByRole("dialog"));
    await user.type(dialog.getByLabelText(/Benutzername/), "neu");
    await user.type(dialog.getByLabelText(/^Passwort \*/), "Sup3rSecret!");
    await user.type(dialog.getByLabelText(/Passwort wiederholen/), "Sup3rSecret!");
    await user.click(dialog.getByRole("button", { name: "Anlegen" }));

    await waitFor(() =>
      expect(body).toEqual({
        username: "neu",
        password1: "Sup3rSecret!",
        password2: "Sup3rSecret!",
      }),
    );
    expect(await screen.findByText("Benutzer*in angelegt.")).toBeInTheDocument();
    // An account with no linked member shows an em dash, not a broken link.
    expect(await screen.findAllByText("—")).not.toHaveLength(0);
  });

  it("shows a rejected username on the create form and closes on Abbrechen", async () => {
    listReturns();
    server.use(
      http.post(api("/api/logindata/users"), () =>
        djangoValidation({
          username: ["Diesen Benutzernamen gibt es schon."],
          password1: ["Zu kurz."],
        }),
      ),
    );
    const { user } = renderRoute("/kompass/users");
    await user.click(await screen.findByRole("button", { name: "Neue*r Benutzer*in" }));

    const dialog = within(screen.getByRole("dialog"));
    await user.type(dialog.getByLabelText(/Benutzername/), "jdav_admin");
    await user.type(dialog.getByLabelText(/^Passwort \*/), "x");
    await user.type(dialog.getByLabelText(/Passwort wiederholen/), "x");
    await user.click(dialog.getByRole("button", { name: "Anlegen" }));

    expect(await screen.findAllByText("Diesen Benutzernamen gibt es schon.")).not.toHaveLength(0);
    expect(screen.getByText("Zu kurz.")).toBeInTheDocument();

    await user.click(dialog.getByRole("button", { name: "Abbrechen" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  });

  it("toasts a network failure on create without marking any field", async () => {
    listReturns();
    server.use(http.post(api("/api/logindata/users"), () => HttpResponse.error()));
    const { user } = renderRoute("/kompass/users");
    await user.click(await screen.findByRole("button", { name: "Neue*r Benutzer*in" }));

    const dialog = within(screen.getByRole("dialog"));
    await user.type(dialog.getByLabelText(/Benutzername/), "neu");
    await user.type(dialog.getByLabelText(/^Passwort \*/), "x");
    await user.type(dialog.getByLabelText(/Passwort wiederholen/), "x");
    await user.click(dialog.getByRole("button", { name: "Anlegen" }));
    expect(await screen.findByText(/Keine Verbindung zum Server/)).toBeInTheDocument();
    expect(screen.getByRole("dialog")).toBeInTheDocument();
  });
});

describe("users list — remaining paths", () => {
  it("closes the create modal with ×", async () => {
    server.use(http.get(api("/api/logindata/users"), () => HttpResponse.json(USERS)));
    const { user } = renderRoute("/kompass/users");
    await user.click(await screen.findByRole("button", { name: "Neue*r Benutzer*in" }));
    await user.click(
      within(await screen.findByRole("dialog")).getByRole("button", { name: "Schließen" }),
    );
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  });

  it("shows an em dash for an account that never signed in", async () => {
    server.use(
      http.get(api("/api/logindata/users"), () =>
        HttpResponse.json([{ ...USERS[1], last_login: null, member_name: null, groups: [] }]),
      ),
    );
    renderRoute("/kompass/users");
    await screen.findByText("hannah.becker");
    expect(screen.getAllByText("—").length).toBeGreaterThan(0);
  });

  it("finds and sorts an account with no linked member by its username alone", async () => {
    server.use(
      http.get(api("/api/logindata/users"), () =>
        HttpResponse.json([
          { ...USERS[1], id: 5, username: "bot_runner", member_name: null, groups: [] },
          USERS[0],
        ]),
      ),
    );
    const { user } = renderRoute("/kompass/users");
    await screen.findByText("jdav_admin");

    // No member to match on, but the username alone still finds it.
    await user.type(screen.getByPlaceholderText("Suchen…"), "bot_runner");
    expect(await screen.findByText("bot_runner")).toBeInTheDocument();
    expect(screen.queryByText("jdav_admin")).not.toBeInTheDocument();
    await user.clear(screen.getByPlaceholderText("Suchen…"));

    // Sorting by the linked member treats "none" as empty, so it sorts last.
    await user.click(screen.getByRole("button", { name: /^Teilnehmenden-Profil/ }));
    const rows = screen.getAllByRole("row");
    expect(within(rows[rows.length - 1]).getByText("bot_runner")).toBeInTheDocument();
  });
});

describe("user detail", () => {
  // The account shown is someone else's, unless a test says otherwise.
  beforeEach(() => useMe({ user_id: 1 }));

  const DETAIL = {
    id: 2,
    username: "hannah.becker",
    is_active: true,
    is_staff: true,
    is_superuser: false,
    last_login: null,
    date_joined: "2026-01-05T08:00:00Z",
    groups: [{ id: 1, name: "Standard", permission_count: 15, user_count: 5 }],
    member_id: 7,
    member_name: "Hannah Beckers",
  };

  function detailReturns() {
    server.use(
      http.get(api("/api/logindata/users/2"), () => HttpResponse.json(DETAIL)),
      http.get(api("/api/logindata/permission-groups"), () => HttpResponse.json(GROUPS)),
      // Refetched after a mutation invalidates the list.
      http.get(api("/api/logindata/users"), () => HttpResponse.json(USERS)),
    );
  }

  it("links the account to its member profile", async () => {
    detailReturns();
    renderRoute("/kompass/users/2");
    expect(await screen.findByRole("link", { name: "Hannah Beckers" })).toHaveAttribute(
      "href",
      "/kompass/members/7",
    );
  });

  it("shows an em dash for an account with no member profile or creation date, but a last login", async () => {
    server.use(
      http.get(api("/api/logindata/users/2"), () =>
        HttpResponse.json({
          ...DETAIL,
          member_id: null,
          member_name: null,
          date_joined: null,
          last_login: "2026-09-01T08:00:00Z",
        }),
      ),
      http.get(api("/api/logindata/permission-groups"), () => HttpResponse.json(GROUPS)),
    );
    renderRoute("/kompass/users/2");
    await screen.findByRole("button", { name: "Passwort setzen" });
    expect(screen.queryByRole("link", { name: /Beckers/ })).not.toBeInTheDocument();
    expect(screen.getAllByText("—").length).toBeGreaterThan(0);
    // No creation date on record, but the last login is still shown formatted.
    expect(screen.getByText(/1\.9\.2026/)).toBeInTheDocument();
  });

  it("never displays a password hash", async () => {
    detailReturns();
    renderRoute("/kompass/users/2");
    await screen.findByRole("button", { name: "Passwort setzen" });
    // Django's admin shows the encoded hash; this surface must not.
    expect(document.body.textContent).not.toMatch(/pbkdf2|argon2|bcrypt/i);
  });

  it("sets a password through its own dialog", async () => {
    detailReturns();
    let body: Record<string, unknown> | null = null;
    let savedUser = false;
    server.use(
      http.patch(api("/api/logindata/users/2"), () => {
        savedUser = true;
        return HttpResponse.json(DETAIL);
      }),
      http.post(api("/api/logindata/users/2/set-password"), async ({ request }) => {
        body = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json(DETAIL);
      }),
    );
    const { user } = renderRoute("/kompass/users/2");
    await user.click(await screen.findByRole("button", { name: "Passwort setzen" }));

    const dialog = within(await screen.findByRole("dialog"));
    await user.type(dialog.getByLabelText(/Neues Passwort/), "Sup3rSecret!x");
    await user.type(dialog.getByLabelText(/Passwort wiederholen/), "Sup3rSecret!x");
    await user.click(dialog.getByRole("button", { name: "Passwort setzen" }));

    await waitFor(() => expect(body).not.toBeNull());
    expect(body).toEqual({
      new_password1: "Sup3rSecret!x",
      new_password2: "Sup3rSecret!x",
    });
    expect(await screen.findByText("Passwort gesetzt.")).toBeInTheDocument();
    // The dialog is rendered from inside the detail page's <form>. Its submit
    // must not also save the account behind it.
    expect(savedUser).toBe(false);
  });

  it("resets the second factors of someone who lost them", async () => {
    let reset = false;
    server.use(
      http.get(api("/api/logindata/users/2"), () =>
        HttpResponse.json({ ...DETAIL, two_factor_enabled: !reset }),
      ),
      http.get(api("/api/logindata/permission-groups"), () => HttpResponse.json(GROUPS)),
      http.post(api("/api/logindata/users/2/reset-two-factor"), () => {
        reset = true;
        return HttpResponse.json({ ...DETAIL, two_factor_enabled: false });
      }),
    );
    const { user } = renderRoute("/kompass/users/2");
    expect(await screen.findByText("eingerichtet")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Zurücksetzen" }));
    const dialog = within(await screen.findByRole("dialog"));
    expect(dialog.getByText(/genügt wieder das Passwort/)).toBeInTheDocument();
    await user.click(dialog.getByRole("button", { name: "Zurücksetzen" }));
    expect(await screen.findByText("Zwei-Faktor-Authentifizierung zurückgesetzt.")).toBeInTheDocument();
    expect(await screen.findByText("nicht eingerichtet")).toBeInTheDocument();
  });

  it("says a reset leads to a new setup where a second factor is mandatory", async () => {
    server.use(
      http.get(api("/api/logindata/users/2"), () =>
        HttpResponse.json({ ...DETAIL, two_factor_enabled: true, two_factor_mandatory: true }),
      ),
      http.get(api("/api/logindata/permission-groups"), () => HttpResponse.json(GROUPS)),
    );
    const { user } = renderRoute("/kompass/users/2");
    await user.click(await screen.findByRole("button", { name: "Zurücksetzen" }));
    const dialog = within(await screen.findByRole("dialog"));
    expect(dialog.getByText(/bei der nächsten Anmeldung einen neuen ein/)).toBeInTheDocument();
  });

  it("offers neither a reset nor a password on one's own account", async () => {
    useMe({ user_id: 2 });
    server.use(
      http.get(api("/api/logindata/users/2"), () =>
        HttpResponse.json({ ...DETAIL, two_factor_enabled: true }),
      ),
      http.get(api("/api/logindata/permission-groups"), () => HttpResponse.json(GROUPS)),
    );
    renderRoute("/kompass/users/2");
    expect(await screen.findByText("eingerichtet")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Bearbeiten" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Zurücksetzen" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Passwort setzen" })).toBeNull();
  });

  it("offers no reset without the right to change accounts", async () => {
    useMe({ permissions: ["logindata.view_logindatum"] });
    server.use(
      http.get(api("/api/logindata/users/2"), () =>
        HttpResponse.json({ ...DETAIL, two_factor_enabled: true }),
      ),
      http.get(api("/api/logindata/permission-groups"), () => HttpResponse.json(GROUPS)),
    );
    renderRoute("/kompass/users/2");
    expect(await screen.findByText("eingerichtet")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Zurücksetzen" })).toBeNull();
  });

  it("edits an account's flags and rights groups", async () => {
    detailReturns();
    let patched: Record<string, unknown> | null = null;
    server.use(
      http.patch(api("/api/logindata/users/2"), async ({ request }) => {
        patched = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json(DETAIL);
      }),
    );
    const { user } = renderRoute("/kompass/users/2");
    await user.click(await screen.findByRole("button", { name: "Bearbeiten" }));

    const username = screen.getByDisplayValue("hannah.becker");
    await user.clear(username);
    await user.type(username, "hannah.b");
    // Aktiv / Kompass-Zugang; Administrator*in is a superuser's to change.
    const [active] = screen.getAllByRole("checkbox");
    await user.click(active);
    await user.click(screen.getByRole("button", { name: "+ Rechtegruppe hinzufügen" }));
    await user.click(
      within(document.querySelector(".ms-dropdown") as HTMLElement).getByRole("button", {
        name: /Standard/,
      }),
    );
    await user.click(screen.getByRole("button", { name: "Speichern" }));

    await waitFor(() => expect(patched).not.toBeNull());
    expect(patched).toMatchObject({ username: "hannah.b", is_active: false, group_ids: [] });
    expect(await screen.findByText("Gespeichert.")).toBeInTheDocument();
  });

  it("shows why a second factor is mandatory and changes the account's own setting", async () => {
    server.use(
      http.get(api("/api/logindata/users/2"), () =>
        HttpResponse.json({
          ...DETAIL,
          two_factor_requirement: "inherit",
          two_factor_mandatory: true,
          two_factor_source: "group",
          two_factor_groups: ["Jugendleitung"],
        }),
      ),
      http.get(api("/api/logindata/permission-groups"), () => HttpResponse.json(GROUPS)),
      http.get(api("/api/logindata/users"), () => HttpResponse.json(USERS)),
    );
    let patched: Record<string, unknown> | null = null;
    server.use(
      http.patch(api("/api/logindata/users/2"), async ({ request }) => {
        patched = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json(DETAIL);
      }),
    );
    const { user } = renderRoute("/kompass/users/2");
    expect(await screen.findByText("vorgeschrieben")).toBeInTheDocument();
    expect(screen.getByText(/durch die Rechtegruppe Jugendleitung/)).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Bearbeiten" }));
    await user.selectOptions(screen.getByLabelText("Zwei-Faktor-Pflicht"), "not_required");
    await user.click(screen.getByRole("button", { name: "Speichern" }));

    await waitFor(() => expect(patched).not.toBeNull());
    expect(patched).toMatchObject({ two_factor_requirement: "not_required" });
  });

  it("names the account's own setting as the reason", async () => {
    server.use(
      http.get(api("/api/logindata/users/2"), () =>
        HttpResponse.json({
          ...DETAIL,
          two_factor_requirement: "required",
          two_factor_mandatory: true,
          two_factor_source: "user",
          two_factor_groups: [],
        }),
      ),
      http.get(api("/api/logindata/permission-groups"), () => HttpResponse.json(GROUPS)),
    );
    renderRoute("/kompass/users/2");
    expect(await screen.findByText(/für dieses Konto/)).toBeInTheDocument();
  });

  it("reports a rejected save and leaves edit mode on Abbrechen", async () => {
    detailReturns();
    server.use(
      http.patch(api("/api/logindata/users/2"), () =>
        djangoValidation({ username: ["Ungültiger Benutzername."] }),
      ),
    );
    const { user } = renderRoute("/kompass/users/2");
    await user.click(await screen.findByRole("button", { name: "Bearbeiten" }));
    await user.click(screen.getByRole("button", { name: "Speichern" }));
    expect(await screen.findAllByText("Ungültiger Benutzername.")).not.toHaveLength(0);

    await user.click(screen.getByRole("button", { name: "Abbrechen" }));
    expect(screen.queryByDisplayValue("hannah.becker")).not.toBeInTheDocument();
  });

  it("reports a rejected password change", async () => {
    detailReturns();
    server.use(
      http.post(api("/api/logindata/users/2/set-password"), () =>
        djangoValidation({ new_password1: ["Zu kurz."], new_password2: ["Stimmt nicht überein."] }),
      ),
    );
    const { user } = renderRoute("/kompass/users/2");
    await user.click(await screen.findByRole("button", { name: "Passwort setzen" }));

    const dialog = within(await screen.findByRole("dialog"));
    await user.type(dialog.getByLabelText(/Neues Passwort/), "x");
    await user.type(dialog.getByLabelText(/Passwort wiederholen/), "x");
    await user.click(dialog.getByRole("button", { name: "Passwort setzen" }));
    expect(await screen.findAllByText("Zu kurz.")).not.toHaveLength(0);
    expect(screen.getByText("Stimmt nicht überein.")).toBeInTheDocument();

    await user.click(dialog.getByRole("button", { name: "Abbrechen" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  });

  it("toasts a network failure on save without marking any field", async () => {
    detailReturns();
    server.use(http.patch(api("/api/logindata/users/2"), () => HttpResponse.error()));
    const { user } = renderRoute("/kompass/users/2");
    await user.click(await screen.findByRole("button", { name: "Bearbeiten" }));
    await user.click(screen.getByRole("button", { name: "Speichern" }));
    expect(await screen.findByText(/Keine Verbindung zum Server/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Speichern" })).toBeInTheDocument();
  });

  it("toasts a network failure setting a password without marking any field", async () => {
    detailReturns();
    server.use(
      http.post(api("/api/logindata/users/2/set-password"), () => HttpResponse.error()),
    );
    const { user } = renderRoute("/kompass/users/2");
    await user.click(await screen.findByRole("button", { name: "Passwort setzen" }));
    const dialog = within(await screen.findByRole("dialog"));
    await user.type(dialog.getByLabelText(/Neues Passwort/), "x");
    await user.type(dialog.getByLabelText(/Passwort wiederholen/), "x");
    await user.click(dialog.getByRole("button", { name: "Passwort setzen" }));
    expect(await screen.findByText(/Keine Verbindung zum Server/)).toBeInTheDocument();
    expect(screen.getByRole("dialog")).toBeInTheDocument();
  });

  it("hides both edit actions from a read-only account", async () => {
    useMe({ permissions: ["logindata.view_logindatum"] });
    detailReturns();
    renderRoute("/kompass/users/2");
    // Breadcrumb plus the Benutzername row.
    await screen.findAllByText("hannah.becker");
    expect(screen.queryByRole("button", { name: "Bearbeiten" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Passwort setzen" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Löschen" })).not.toBeInTheDocument();
  });

  it("offers no changes to holders of the unused auth.*_user permissions", async () => {
    useMe({ permissions: ["auth.view_user", "auth.change_user", "auth.delete_user"] });
    detailReturns();
    renderRoute("/kompass/users/2");
    await screen.findAllByText("hannah.becker");
    expect(screen.queryByRole("button", { name: "Bearbeiten" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Passwort setzen" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Löschen" })).not.toBeInTheDocument();
  });

  it("leaves a superuser's account to superusers", async () => {
    server.use(
      http.get(api("/api/logindata/users/2"), () =>
        HttpResponse.json({ ...DETAIL, is_superuser: true }),
      ),
      http.get(api("/api/logindata/permission-groups"), () => HttpResponse.json(GROUPS)),
    );
    renderRoute("/kompass/users/2");
    await screen.findAllByText("hannah.becker");
    expect(screen.queryByRole("button", { name: "Bearbeiten" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Passwort setzen" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Löschen" })).not.toBeInTheDocument();
  });

  it("lets a superuser change a superuser's account and the flag itself", async () => {
    useMe({ is_superuser: true, user_id: 1 });
    server.use(
      http.get(api("/api/logindata/users/2"), () =>
        HttpResponse.json({ ...DETAIL, is_superuser: true }),
      ),
      http.get(api("/api/logindata/permission-groups"), () => HttpResponse.json(GROUPS)),
    );
    const { user } = renderRoute("/kompass/users/2");
    await user.click(await screen.findByRole("button", { name: "Bearbeiten" }));
    expect(screen.getAllByRole("checkbox")).toHaveLength(3);
  });

  it("goes back through the browser history", async () => {
    detailReturns();
    const { user } = renderRoute("/kompass/users/2");
    await user.click(await screen.findByRole("button", { name: "Zurück" }));
    expect(screen.getByRole("button", { name: "Zurück" })).toBeInTheDocument();
  });

  it("reports a refused delete", async () => {
    detailReturns();
    server.use(
      http.delete(api("/api/logindata/users/2"), () =>
        HttpResponse.json({ detail: "logindata.delete_logindatum" }, { status: 403 }),
      ),
    );
    const { user } = renderRoute("/kompass/users/2");
    await user.click(await screen.findByRole("button", { name: "Löschen" }));
    await user.click(
      within(await screen.findByRole("dialog")).getByRole("button", { name: "Löschen" }),
    );
    expect(await screen.findByText("Dazu fehlt dir die Berechtigung.")).toBeInTheDocument();
  });

  it("warns what deleting an account means before doing it", async () => {
    detailReturns();
    let deleted = false;
    server.use(
      http.delete(api("/api/logindata/users/2"), () => {
        deleted = true;
        return new HttpResponse(null, { status: 204 });
      }),
    );
    const { user } = renderRoute("/kompass/users/2");
    await user.click(await screen.findByRole("button", { name: "Löschen" }));

    const dialog = within(await screen.findByRole("dialog"));
    expect(dialog.getByText(/„hannah.becker“ wirklich löschen\?/)).toBeInTheDocument();
    await user.click(dialog.getByRole("button", { name: "Löschen" }));

    await waitFor(() => expect(deleted).toBe(true));
  });

  it("keeps the account when the delete is cancelled", async () => {
    detailReturns();
    let deleted = false;
    server.use(
      http.delete(api("/api/logindata/users/2"), () => {
        deleted = true;
        return new HttpResponse(null, { status: 204 });
      }),
    );
    const { user } = renderRoute("/kompass/users/2");
    await user.click(await screen.findByRole("button", { name: "Löschen" }));
    const dialog = within(await screen.findByRole("dialog"));
    await user.click(dialog.getByRole("button", { name: "Abbrechen" }));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(deleted).toBe(false);
  });
});

describe("permission groups", () => {
  const DETAIL = {
    id: 1,
    name: "Standard",
    user_count: 5,
    permissions: [
      {
        id: 10,
        codename: "finance.add_global_statement",
        label: "Can add_global Statement",
        app_label: "finance",
      },
    ],
  };

  const ALL_PERMISSIONS = [
    {
      id: 10,
      codename: "finance.add_global_statement",
      label: "Can add_global Statement",
      app_label: "finance",
    },
    { id: 11, codename: "logindata.view_logindatum", label: "Can view Login Datum", app_label: "logindata" },
  ];

  function listReturns(rows = GROUPS) {
    server.use(
      http.get(api("/api/logindata/permission-groups"), () => HttpResponse.json(rows)),
      http.get(api("/api/logindata/permissions"), () => HttpResponse.json(ALL_PERMISSIONS)),
    );
  }

  function detailReturns(overrides: Record<string, unknown> = {}) {
    // Editing and deleting a rights group are their own permissions.
    useMe({ permissions: ["logindata.change_authgroup", "logindata.delete_authgroup"] });
    server.use(
      http.get(api("/api/logindata/permission-groups/1"), () =>
        HttpResponse.json({ ...DETAIL, ...overrides }),
      ),
      http.get(api("/api/logindata/permissions"), () => HttpResponse.json(ALL_PERMISSIONS)),
      http.get(api("/api/logindata/permission-groups"), () => HttpResponse.json(GROUPS)),
    );
  }

  it("shows how many rights and users a group carries", async () => {
    listReturns();
    renderRoute("/kompass/permission-groups");

    expect(await screen.findByText("Standard")).toBeInTheDocument();
    expect(screen.getByText("15")).toBeInTheDocument();
    expect(screen.getByText("5")).toBeInTheDocument();
  });

  it("sorts by every column in both directions", async () => {
    listReturns([...GROUPS, { id: 2, name: "Kasse", permission_count: 2, user_count: 1 }]);
    const { user } = renderRoute("/kompass/permission-groups");
    await screen.findByText("Standard");
    await sortByEveryColumn(user);
    expect(screen.getAllByRole("row")).toHaveLength(3);
  });

  it("searches by name and opens a group from its row", async () => {
    listReturns([...GROUPS, { id: 2, name: "Kasse", permission_count: 2, user_count: 1 }]);
    detailReturns();
    const { user } = renderRoute("/kompass/permission-groups");
    await screen.findByText("Standard");

    await user.type(screen.getByPlaceholderText("Suchen…"), "kasse");
    await waitFor(() => expect(screen.queryByText("Standard")).not.toBeInTheDocument());
    await user.clear(screen.getByPlaceholderText("Suchen…"));

    await user.click(await screen.findByText("Standard"));
    expect(await screen.findByRole("button", { name: "Bearbeiten" })).toBeInTheDocument();
  });

  it("closes the create modal with ×", async () => {
    useMe({ permissions: ["logindata.add_authgroup"] });
    listReturns();
    const { user } = renderRoute("/kompass/permission-groups");
    await user.click(await screen.findByRole("button", { name: "Neue Rechtegruppe" }));
    await user.click(
      within(await screen.findByRole("dialog")).getByRole("button", { name: "Schließen" }),
    );
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  });

  it("says so when none are visible", async () => {
    listReturns([]);
    renderRoute("/kompass/permission-groups");
    expect(await screen.findByText("Keine Rechtegruppen sichtbar.")).toBeInTheDocument();
  });

  it("hides the create button without the permission", async () => {
    useMe({ permissions: [] });
    listReturns();
    renderRoute("/kompass/permission-groups");
    await screen.findByText("Standard");
    expect(screen.queryByRole("button", { name: "Neue Rechtegruppe" })).not.toBeInTheDocument();
  });

  it("offers no create to holders of the unused auth.*_group permissions", async () => {
    useMe({ permissions: ["auth.view_group", "auth.add_group"] });
    listReturns();
    renderRoute("/kompass/permission-groups");
    await screen.findByText("Standard");
    expect(screen.queryByRole("button", { name: "Neue Rechtegruppe" })).not.toBeInTheDocument();
  });

  it("creates a group with the rights it should carry", async () => {
    useMe({ permissions: ["logindata.add_authgroup"] });
    listReturns();
    let body: unknown = null;
    server.use(
      http.post(api("/api/logindata/permission-groups"), async ({ request }) => {
        body = await request.json();
        return HttpResponse.json({ ...DETAIL, id: 1 });
      }),
    );
    detailReturns();
    // detailReturns narrows the permissions; restore the create right.
    useMe({ permissions: ["logindata.add_authgroup", "logindata.change_authgroup"] });
    const { user } = renderRoute("/kompass/permission-groups");
    await user.click(await screen.findByRole("button", { name: "Neue Rechtegruppe" }));

    const dialog = within(await screen.findByRole("dialog"));
    expect(dialog.getByRole("button", { name: "Anlegen" })).toBeDisabled();
    await user.type(dialog.getByLabelText(/^Name/), "Kassenwart");
    await user.click(
      within(dialog.getByRole("group", { name: "Rechte" })).getByRole("button", {
        name: /^\+ /,
      }),
    );
    // The codename is shown alongside the label so it is recognisable.
    await user.click(
      within(document.querySelector(".ms-dropdown") as HTMLElement).getByRole("button", {
        name: /finance\.add_global_statement/,
      }),
    );
    await user.click(dialog.getByRole("button", { name: "Anlegen" }));

    await waitFor(() =>
      expect(body).toEqual({ name: "Kassenwart", permission_ids: [10] }),
    );
    expect(await screen.findByText("Rechtegruppe angelegt.")).toBeInTheDocument();
  });

  it("shows a rejected create and closes on Abbrechen", async () => {
    useMe({ permissions: ["logindata.add_authgroup"] });
    listReturns();
    server.use(
      http.post(api("/api/logindata/permission-groups"), () =>
        djangoValidation({ name: ["Diese Gruppe gibt es schon."] }),
      ),
    );
    const { user } = renderRoute("/kompass/permission-groups");
    await user.click(await screen.findByRole("button", { name: "Neue Rechtegruppe" }));

    const dialog = within(screen.getByRole("dialog"));
    await user.type(dialog.getByLabelText(/^Name/), "Standard");
    await user.click(dialog.getByRole("button", { name: "Anlegen" }));
    expect(await screen.findAllByText("Diese Gruppe gibt es schon.")).not.toHaveLength(0);

    await user.click(dialog.getByRole("button", { name: "Abbrechen" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  });

  it("toasts a network failure on create without marking any field", async () => {
    useMe({ permissions: ["logindata.add_authgroup"] });
    listReturns();
    server.use(http.post(api("/api/logindata/permission-groups"), () => HttpResponse.error()));
    const { user } = renderRoute("/kompass/permission-groups");
    await user.click(await screen.findByRole("button", { name: "Neue Rechtegruppe" }));

    const dialog = within(screen.getByRole("dialog"));
    await user.type(dialog.getByLabelText(/^Name/), "Standard");
    await user.click(dialog.getByRole("button", { name: "Anlegen" }));
    expect(await screen.findByText(/Keine Verbindung zum Server/)).toBeInTheDocument();
    // The dialog stays open — a network failure carries no field to mark.
    expect(screen.getByRole("dialog")).toBeInTheDocument();
  });

  it("lists a group's rights with their codenames", async () => {
    detailReturns();
    renderRoute("/kompass/permission-groups/1");
    // The codename is what an administrator recognises from the rules files.
    expect(await screen.findByText("finance.add_global_statement")).toBeInTheDocument();
    expect(screen.getByText("Can add_global Statement")).toBeInTheDocument();
  });

  it("shows an em dash for a group carrying no rights", async () => {
    detailReturns({ permissions: [] });
    renderRoute("/kompass/permission-groups/1");
    await screen.findByRole("button", { name: "Bearbeiten" });
    expect(screen.getByText("—")).toBeInTheDocument();
  });

  it("edits a group's name and rights", async () => {
    detailReturns();
    let patched: Record<string, unknown> | null = null;
    server.use(
      http.patch(api("/api/logindata/permission-groups/1"), async ({ request }) => {
        patched = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json(DETAIL);
      }),
    );
    const { user } = renderRoute("/kompass/permission-groups/1");
    await user.click(await screen.findByRole("button", { name: "Bearbeiten" }));

    const name = screen.getByDisplayValue("Standard");
    await user.clear(name);
    await user.type(name, "Standard 2026");
    await user.click(screen.getByRole("button", { name: "+ Recht hinzufügen" }));
    await user.click(
      within(document.querySelector(".ms-dropdown") as HTMLElement).getByRole("button", {
        name: /logindata\.view_logindatum/,
      }),
    );
    await user.click(screen.getByRole("button", { name: "Speichern" }));

    await waitFor(() => expect(patched).not.toBeNull());
    expect(patched).toEqual({ name: "Standard 2026", permission_ids: [10, 11] });
    expect(await screen.findByText("Gespeichert.")).toBeInTheDocument();
  });

  it("makes a second factor mandatory for a group's members", async () => {
    detailReturns({ two_factor_requirement: "not_required" });
    let patched: Record<string, unknown> | null = null;
    server.use(
      http.patch(api("/api/logindata/permission-groups/1"), async ({ request }) => {
        patched = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json(DETAIL);
      }),
    );
    const { user } = renderRoute("/kompass/permission-groups/1");
    expect(await screen.findByText("Nicht vorgeschrieben")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Bearbeiten" }));
    await user.selectOptions(screen.getByLabelText("Zwei-Faktor-Pflicht"), "required");
    await user.click(screen.getByRole("button", { name: "Speichern" }));

    await waitFor(() => expect(patched).not.toBeNull());
    expect(patched).toMatchObject({ two_factor_requirement: "required" });
  });

  it("reports a rejected save and leaves edit mode on Abbrechen", async () => {
    detailReturns();
    server.use(
      http.patch(api("/api/logindata/permission-groups/1"), () =>
        djangoValidation({ name: ["Der Name fehlt."] }),
      ),
    );
    const { user } = renderRoute("/kompass/permission-groups/1");
    await user.click(await screen.findByRole("button", { name: "Bearbeiten" }));
    await user.click(screen.getByRole("button", { name: "Speichern" }));
    expect(await screen.findAllByText("Der Name fehlt.")).not.toHaveLength(0);

    await user.click(screen.getByRole("button", { name: "Abbrechen" }));
    expect(screen.queryByDisplayValue("Standard")).not.toBeInTheDocument();
  });

  it("toasts a network failure on save without marking any field", async () => {
    detailReturns();
    server.use(http.patch(api("/api/logindata/permission-groups/1"), () => HttpResponse.error()));
    const { user } = renderRoute("/kompass/permission-groups/1");
    await user.click(await screen.findByRole("button", { name: "Bearbeiten" }));
    await user.click(screen.getByRole("button", { name: "Speichern" }));
    expect(await screen.findByText(/Keine Verbindung zum Server/)).toBeInTheDocument();
    // Still in edit mode — a network failure carries no field to mark.
    expect(screen.getByRole("button", { name: "Speichern" })).toBeInTheDocument();
  });

  it("keeps the group when the delete is cancelled", async () => {
    detailReturns();
    let deleted = false;
    server.use(
      http.delete(api("/api/logindata/permission-groups/1"), () => {
        deleted = true;
        return new HttpResponse(null, { status: 204 });
      }),
    );
    const { user } = renderRoute("/kompass/permission-groups/1");
    await user.click(await screen.findByRole("button", { name: "Löschen" }));
    const dialog = within(await screen.findByRole("dialog"));
    await user.click(dialog.getByRole("button", { name: "Abbrechen" }));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(deleted).toBe(false);
  });

  it("warns how many users a delete affects", async () => {
    detailReturns();
    let deleted = false;
    server.use(
      http.delete(api("/api/logindata/permission-groups/1"), () => {
        deleted = true;
        return new HttpResponse(null, { status: 204 });
      }),
    );
    const { user } = renderRoute("/kompass/permission-groups/1");
    await user.click(await screen.findByRole("button", { name: "Löschen" }));

    const dialog = within(await screen.findByRole("dialog"));
    expect(dialog.getByText(/5 Benutzer\*innen verlieren die darin enthaltenen Rechte/)).toBeInTheDocument();
    await user.click(dialog.getByRole("button", { name: "Löschen" }));

    await waitFor(() => expect(deleted).toBe(true));
    expect(await screen.findByText("Rechtegruppe gelöscht.")).toBeInTheDocument();
  });

  it("reports a refused delete", async () => {
    detailReturns();
    server.use(
      http.delete(api("/api/logindata/permission-groups/1"), () =>
        HttpResponse.json({ detail: "logindata.delete_authgroup" }, { status: 403 }),
      ),
    );
    const { user } = renderRoute("/kompass/permission-groups/1");
    await user.click(await screen.findByRole("button", { name: "Löschen" }));
    await user.click(
      within(await screen.findByRole("dialog")).getByRole("button", { name: "Löschen" }),
    );
    expect(await screen.findByText("Dazu fehlt dir die Berechtigung.")).toBeInTheDocument();
  });

  it("hides both edit actions from a read-only account", async () => {
    detailReturns();
    useMe({ permissions: [] });
    renderRoute("/kompass/permission-groups/1");
    await screen.findByText("finance.add_global_statement");
    expect(screen.queryByRole("button", { name: "Bearbeiten" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Löschen" })).not.toBeInTheDocument();
  });

  it("offers no changes to holders of the unused auth.*_group permissions", async () => {
    detailReturns();
    useMe({ permissions: ["auth.view_group", "auth.change_group", "auth.delete_group"] });
    renderRoute("/kompass/permission-groups/1");
    await screen.findByText("finance.add_global_statement");
    expect(screen.queryByRole("button", { name: "Bearbeiten" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Löschen" })).not.toBeInTheDocument();
  });

  it("goes back through the browser history", async () => {
    detailReturns();
    const { user } = renderRoute("/kompass/permission-groups/1");
    await user.click(await screen.findByRole("button", { name: "Zurück" }));
    expect(screen.getByRole("button", { name: "Zurück" })).toBeInTheDocument();
  });
});

describe("registration passwords", () => {
  const ALL = ["logindata.add_registrationpassword", "logindata.change_registrationpassword", "logindata.delete_registrationpassword"];

  function listReturns(rows: unknown[] = [{ id: 1, password: "testtest" }]) {
    server.use(
      http.get(api("/api/logindata/registration-passwords"), () => HttpResponse.json(rows)),
    );
  }

  it("explains what the shared secret is for and lists it", async () => {
    listReturns();
    renderRoute("/kompass/registration-passwords");

    expect(await screen.findByText("testtest")).toBeInTheDocument();
    expect(screen.getByText(/Wer per E-Mail eingeladen wird/)).toBeInTheDocument();
  });

  it("says so when none are set", async () => {
    listReturns([]);
    renderRoute("/kompass/registration-passwords");
    expect(
      await screen.findByText("Kein Registrierungspasswort hinterlegt."),
    ).toBeInTheDocument();
  });

  it("creates a password", async () => {
    useMe({ permissions: ALL });
    listReturns();
    let body: unknown = null;
    server.use(
      http.post(api("/api/logindata/registration-passwords"), async ({ request }) => {
        body = await request.json();
        return HttpResponse.json({ id: 2, password: "neuneu" });
      }),
    );
    const { user } = renderRoute("/kompass/registration-passwords");
    await user.click(await screen.findByRole("button", { name: "Neues Passwort" }));

    const dialog = within(await screen.findByRole("dialog"));
    expect(dialog.getByRole("button", { name: "Anlegen" })).toBeDisabled();
    await user.type(dialog.getByLabelText(/Passwort/), "neuneu");
    await user.click(dialog.getByRole("button", { name: "Anlegen" }));

    await waitFor(() => expect(body).toEqual({ password: "neuneu" }));
    expect(await screen.findByText("Passwort angelegt.")).toBeInTheDocument();
  });

  it("changes an existing password", async () => {
    useMe({ permissions: ALL });
    listReturns();
    let body: unknown = null;
    server.use(
      http.patch(api("/api/logindata/registration-passwords/1"), async ({ request }) => {
        body = await request.json();
        return HttpResponse.json({ id: 1, password: "anders" });
      }),
    );
    const { user } = renderRoute("/kompass/registration-passwords");
    await user.click(await screen.findByRole("button", { name: "Ändern" }));

    const dialog = within(await screen.findByRole("dialog"));
    // The dialog opens prefilled with the current value.
    const input = dialog.getByLabelText(/Passwort/);
    expect(input).toHaveValue("testtest");
    await user.clear(input);
    await user.type(input, "anders");
    await user.click(dialog.getByRole("button", { name: "Speichern" }));

    await waitFor(() => expect(body).toEqual({ password: "anders" }));
    expect(await screen.findByText("Passwort geändert.")).toBeInTheDocument();
  });

  it("fills the create form's only field", async () => {
    useMe({ permissions: ALL });
    listReturns();
    let body: unknown = null;
    server.use(
      http.post(api("/api/logindata/registration-passwords"), async ({ request }) => {
        body = await request.json();
        return djangoValidation({ password: ["Stop."] });
      }),
    );
    const { user } = renderRoute("/kompass/registration-passwords");
    await user.click(await screen.findByRole("button", { name: "Neues Passwort" }));
    const dialog = await screen.findByRole("dialog");
    await fillEveryField(user, dialog);
    await user.click(within(dialog).getByRole("button", { name: "Anlegen" }));
    await waitFor(() => expect(body).toEqual({ password: "Text" }));
  });

  it("fills every field of the rights-group create form", async () => {
    useMe({ permissions: ["logindata.add_authgroup"] });
    server.use(
      http.get(api("/api/logindata/permission-groups"), () => HttpResponse.json([])),
      http.get(api("/api/logindata/permissions"), () =>
        HttpResponse.json([
          { id: 10, codename: "logindata.view_logindatum", label: "Can view Login Datum", app_label: "logindata" },
        ]),
      ),
    );
    let body: unknown = null;
    server.use(
      http.post(api("/api/logindata/permission-groups"), async ({ request }) => {
        body = await request.json();
        return djangoValidation({ name: ["Stop."] });
      }),
    );
    const { user } = renderRoute("/kompass/permission-groups");
    await user.click(await screen.findByRole("button", { name: "Neue Rechtegruppe" }));
    const dialog = await screen.findByRole("dialog");
    await fillEveryField(user, dialog);
    await pickEverySelect(user, dialog);
    await user.click(within(dialog).getByRole("button", { name: "Anlegen" }));
    await waitFor(() => expect(body).toEqual({ name: "Text", permission_ids: [10] }));
  });

  it("shows a rejected password and closes on Abbrechen", async () => {
    useMe({ permissions: ALL });
    listReturns();
    server.use(
      http.post(api("/api/logindata/registration-passwords"), () =>
        djangoValidation({ password: ["Zu kurz."] }),
      ),
    );
    const { user } = renderRoute("/kompass/registration-passwords");
    await user.click(await screen.findByRole("button", { name: "Neues Passwort" }));

    const dialog = within(screen.getByRole("dialog"));
    await user.type(dialog.getByLabelText(/Passwort/), "x");
    await user.click(dialog.getByRole("button", { name: "Anlegen" }));
    expect(await screen.findAllByText("Zu kurz.")).not.toHaveLength(0);

    await user.click(dialog.getByRole("button", { name: "Abbrechen" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  });

  it("toasts a network failure without marking any field", async () => {
    useMe({ permissions: ALL });
    listReturns();
    server.use(http.post(api("/api/logindata/registration-passwords"), () => HttpResponse.error()));
    const { user } = renderRoute("/kompass/registration-passwords");
    await user.click(await screen.findByRole("button", { name: "Neues Passwort" }));

    const dialog = within(screen.getByRole("dialog"));
    await user.type(dialog.getByLabelText(/Passwort/), "x");
    await user.click(dialog.getByRole("button", { name: "Anlegen" }));
    expect(await screen.findByText(/Keine Verbindung zum Server/)).toBeInTheDocument();
    // Still open — a network failure carries no field to mark.
    expect(screen.getByRole("dialog")).toBeInTheDocument();
  });

  it("warns that deleting one invalidates open invitations", async () => {
    useMe({ permissions: ALL });
    listReturns();
    let deleted = false;
    server.use(
      http.delete(api("/api/logindata/registration-passwords/1"), () => {
        deleted = true;
        return new HttpResponse(null, { status: 204 });
      }),
    );
    const { user } = renderRoute("/kompass/registration-passwords");
    await user.click(await screen.findByRole("button", { name: "Entfernen" }));

    const dialog = within(await screen.findByRole("dialog"));
    expect(
      dialog.getByText(/Offene Einladungen damit funktionieren dann nicht mehr/),
    ).toBeInTheDocument();
    await user.click(dialog.getByRole("button", { name: "Löschen" }));

    await waitFor(() => expect(deleted).toBe(true));
    expect(await screen.findByText("Passwort gelöscht.")).toBeInTheDocument();
  });

  it("does nothing when the delete is cancelled", async () => {
    useMe({ permissions: ALL });
    listReturns();
    let deleted = false;
    server.use(
      http.delete(api("/api/logindata/registration-passwords/1"), () => {
        deleted = true;
        return new HttpResponse(null, { status: 204 });
      }),
    );
    const { user } = renderRoute("/kompass/registration-passwords");
    await user.click(await screen.findByRole("button", { name: "Entfernen" }));
    await user.click(
      within(await screen.findByRole("dialog")).getByRole("button", { name: "Abbrechen" }),
    );
    expect(deleted).toBe(false);
  });

  it("reports a refused delete", async () => {
    useMe({ permissions: ALL });
    listReturns();
    server.use(
      http.delete(api("/api/logindata/registration-passwords/1"), () =>
        HttpResponse.json({ detail: "logindata.delete_registrationpassword" }, { status: 403 }),
      ),
    );
    const { user } = renderRoute("/kompass/registration-passwords");
    await user.click(await screen.findByRole("button", { name: "Entfernen" }));
    await user.click(
      within(await screen.findByRole("dialog")).getByRole("button", { name: "Löschen" }),
    );
    expect(await screen.findByText("Dazu fehlt dir die Berechtigung.")).toBeInTheDocument();
  });

  it("hides every action from someone without the rights", async () => {
    useMe({ permissions: [] });
    listReturns();
    renderRoute("/kompass/registration-passwords");
    await screen.findByText("testtest");
    expect(screen.queryByRole("button", { name: "Neues Passwort" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Ändern" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Entfernen" })).not.toBeInTheDocument();
  });
});
