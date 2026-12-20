import { screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import {
  api,
  DEFAULT_ME,
  djangoValidation,
  http,
  HttpResponse,
  NO_CAPABILITIES,
  server,
  useMe,
} from "../../test/server";
import { currentUrl, renderRoute, renderWithApp } from "../../test/utils";
import { NotificationOptOutFlow } from "../public/flows/NotificationOptOut";

const TRIGGERS = [
  {
    name: "registration.ready",
    label: "Neue Anmeldung",
    duty: true,
    dynamic: [],
  },
  {
    name: "statement.submitted",
    label: "Abrechnung eingereicht",
    duty: false,
    dynamic: [
      { name: "leaders_of_object", label: "Jugendleiter*innen des Objekts" },
    ],
  },
];
const DUTY = {
  id: 1,
  trigger: "registration.ready",
  label: "Neue Anmeldung",
  duty: true,
  dynamic: ["leaders_of_object"],
  mode: "immediate",
  to_groups: [],
  to_members: [],
  created_by: null,
  opt_out_allowed: false,
  active: true,
  without_account: 0,
  permissions: { change: false, delete: false },
};
const RULE = {
  ...DUTY,
  id: 2,
  trigger: "statement.submitted",
  label: "Abrechnung eingereicht",
  duty: false,
  dynamic: [],
  mode: "daily",
  to_groups: [{ id: 5, name: "Vorstand" }],
  to_members: [{ id: 9, name: "Ida Kasse" }],
  opt_out_allowed: true,
  active: false,
  without_account: 2,
  permissions: { change: true, delete: true },
};

function base() {
  server.use(
    http.get(api("/api/notify/triggers"), () => HttpResponse.json(TRIGGERS)),
    http.get(api("/api/notify/rules"), () => HttpResponse.json([DUTY, RULE])),
    http.get(api("/api/notify/rules/1"), () => HttpResponse.json(DUTY)),
    http.get(api("/api/notify/rules/2"), () => HttpResponse.json(RULE)),
    http.get(api("/api/members/groups"), () =>
      HttpResponse.json([{ id: 5, name: "Vorstand" }]),
    ),
    http.get(api("/api/members/"), () => HttpResponse.json([])),
  );
}

describe("notification rules", () => {
  it("lists the rules, the duty ones marked", async () => {
    base();
    const { user } = renderRoute("/kompass/notifications/rules");
    const row = (await screen.findByText("Neue Anmeldung")).closest(
      "tr",
    ) as HTMLElement;
    expect(within(row).getByText("Pflicht")).toBeInTheDocument();
    expect(screen.getByText("Vorstand, Ida Kasse")).toBeInTheDocument();
    expect(screen.getByText("Inaktiv")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Neue Regel" }));
    expect(currentUrl()).toBe("/kompass/notifications/rules/new");
  });

  it("is closed to those without the capability", async () => {
    useMe({ capabilities: { ...NO_CAPABILITIES } });
    renderRoute("/kompass/notifications/rules");
    expect(
      await screen.findByText("Du darfst keine Benachrichtigungen verwalten."),
    ).toBeInTheDocument();
  });

  it("is closed in the editor too", async () => {
    useMe({ capabilities: { ...NO_CAPABILITIES } });
    renderRoute("/kompass/notifications/rules/2");
    expect(
      await screen.findByText("Du darfst keine Benachrichtigungen verwalten."),
    ).toBeInTheDocument();
  });

  it("shows a duty rule read-only, with why", async () => {
    base();
    renderRoute("/kompass/notifications/rules/1");
    expect(
      await screen.findByText(/Pflichtbenachrichtigung/),
    ).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Speichern" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Löschen" })).toBeNull();
    expect(screen.queryByText("Gruppen")).toBeNull();
  });

  it("creates a rule for a configurable trigger", async () => {
    base();
    let sent: unknown = null;
    server.use(
      http.post(api("/api/notify/rules"), async ({ request }) => {
        sent = await request.json();
        return HttpResponse.json({ ...RULE, id: 3 }, { status: 201 });
      }),
    );
    const { user } = renderRoute("/kompass/notifications/rules/new");
    const select = await screen.findByRole("combobox", { name: "Auslöser" });
    // Only the configurable trigger is offered.
    expect(within(select).queryByText("Neue Anmeldung")).toBeNull();
    await user.selectOptions(select, "statement.submitted");
    const leaders = screen.getByRole("checkbox", {
      name: "Jugendleiter*innen des Objekts",
    });
    await user.click(leaders);
    await user.click(leaders);
    await user.click(leaders);
    await user.selectOptions(
      screen.getByRole("combobox", { name: "Versand" }),
      "daily",
    );
    await user.click(
      screen.getByRole("checkbox", {
        name: "Empfänger*innen dürfen abbestellen",
      }),
    );
    await user.click(screen.getByRole("checkbox", { name: "Aktiv" }));
    await user.click(screen.getByRole("button", { name: "Speichern" }));
    expect(await screen.findByText("Regel gespeichert.")).toBeInTheDocument();
    expect(sent).toEqual({
      trigger: "statement.submitted",
      dynamic: ["leaders_of_object"],
      to_groups: [],
      to_members: [],
      mode: "daily",
      opt_out_allowed: false,
      active: false,
    });
    await waitFor(() =>
      expect(currentUrl()).toBe("/kompass/notifications/rules/3"),
    );
  });

  it("edits a rule, shows the field errors and deletes it", async () => {
    base();
    let deleted = false;
    server.use(
      http.put(api("/api/notify/rules/2"), () =>
        djangoValidation({ trigger: ["Unbekannter Auslöser."] }),
      ),
      http.delete(api("/api/notify/rules/2"), () => {
        deleted = true;
        return new HttpResponse(null, { status: 204 });
      }),
    );
    const { user } = renderRoute("/kompass/notifications/rules/2");
    expect(
      await screen.findByText(/2 der gewählten Personen haben kein Konto/),
    ).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Speichern" }));
    expect(
      (await screen.findAllByText("Unbekannter Auslöser.")).length,
    ).toBeGreaterThan(0);
    await user.click(screen.getByRole("button", { name: "Löschen" }));
    await user.click(
      within(screen.getByRole("dialog")).getByRole("button", {
        name: "Löschen",
      }),
    );
    await waitFor(() => expect(deleted).toBe(true));
    await waitFor(() =>
      expect(currentUrl()).toBe("/kompass/notifications/rules"),
    );
  });

  it("opens a rule from the list and changes who receives it", async () => {
    base();
    let put: Record<string, unknown> | null = null;
    server.use(
      http.get(api("/api/members/"), () =>
        HttpResponse.json([
          { id: 9, name: "Ida Kasse" },
          { id: 10, name: "Jonas Pult" },
        ]),
      ),
      http.put(api("/api/notify/rules/2"), async ({ request }) => {
        put = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json(RULE);
      }),
    );
    const { user } = renderRoute("/kompass/notifications/rules");
    await user.click(await screen.findByText("Abrechnung eingereicht"));
    expect(currentUrl()).toBe("/kompass/notifications/rules/2");

    await user.click(await screen.findByRole("button", { name: "Vorstand entfernen" }));
    await user.click(screen.getByRole("button", { name: "+ Person hinzufügen" }));
    await user.click(screen.getByRole("button", { name: "Jonas Pult" }));
    await user.click(screen.getByRole("button", { name: "Speichern" }));
    await waitFor(() => expect(put).not.toBeNull());
    expect(put).toMatchObject({ to_groups: [], to_members: [9, 10] });
  });

  it("goes back and reports a refused deletion", async () => {
    base();
    server.use(
      http.put(api("/api/notify/rules/2"), () => HttpResponse.json(RULE)),
      http.delete(api("/api/notify/rules/2"), () =>
        HttpResponse.json({ detail: "Nein." }, { status: 403 }),
      ),
    );
    const { user } = renderRoute("/kompass/notifications/rules/2");
    await screen.findByText("Abrechnung eingereicht", { selector: "option" });
    await user.click(screen.getByRole("button", { name: "Speichern" }));
    expect(await screen.findByText("Regel gespeichert.")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Löschen" }));
    await user.click(
      within(screen.getByRole("dialog")).getByRole("button", {
        name: "Löschen",
      }),
    );
    expect(
      await screen.findByText("Dazu fehlt dir die Berechtigung."),
    ).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Zurück" }));
    expect(currentUrl()).toBe("/kompass/notifications/rules");
  });
});

describe("my notifications", () => {
  const MINE = [
    {
      id: 1,
      label: "Neue Anmeldung",
      duty: true,
      opt_out_allowed: false,
      opted_out: false,
    },
    {
      id: 2,
      label: "Abrechnung eingereicht",
      duty: false,
      opt_out_allowed: true,
      opted_out: false,
    },
    {
      id: 3,
      label: "Ohne Abbestellen",
      duty: false,
      opt_out_allowed: false,
      opted_out: false,
    },
  ];

  it("opts out of a notification, but not of a duty", async () => {
    let sent: unknown = null;
    server.use(
      http.get(api("/api/notify/me"), () => HttpResponse.json(MINE)),
      http.put(api("/api/notify/me/2"), async ({ request }) => {
        sent = await request.json();
        return HttpResponse.json({ ...MINE[1], opted_out: true });
      }),
    );
    const { user } = renderRoute("/kompass/notifications/mine");
    const duty = await screen.findByRole("checkbox", {
      name: /Neue Anmeldung/,
    });
    expect(duty).toBeDisabled();
    expect(screen.getByText(/wegen deiner Aufgabe/)).toBeInTheDocument();
    expect(
      screen.getByText("Diese Benachrichtigung kann nicht abbestellt werden."),
    ).toBeInTheDocument();
    await user.click(
      screen.getByRole("checkbox", { name: /Abrechnung eingereicht/ }),
    );
    expect(
      await screen.findByText("Benachrichtigung abbestellt."),
    ).toBeInTheDocument();
    expect(sent).toEqual({ opted_out: true });
  });

  it("opts back in, and reports a refusal", async () => {
    server.use(
      http.get(api("/api/notify/me"), () =>
        HttpResponse.json([{ ...MINE[1], opted_out: true }]),
      ),
      http.put(api("/api/notify/me/2"), () => HttpResponse.json(MINE[1]), {
        once: true,
      }),
      http.put(api("/api/notify/me/2"), () =>
        HttpResponse.json({ detail: "Geht nicht." }, { status: 403 }),
      ),
    );
    const { user } = renderRoute("/kompass/notifications/mine");
    const box = await screen.findByRole("checkbox", {
      name: /Abrechnung eingereicht/,
    });
    await user.click(box);
    expect(
      await screen.findByText("Benachrichtigung bestellt."),
    ).toBeInTheDocument();
    await waitFor(() => expect(box).toBeEnabled());
    await user.click(box);
    expect(
      await screen.findByText("Dazu fehlt dir die Berechtigung."),
    ).toBeInTheDocument();
  });

  it("needs a member", async () => {
    useMe({ member_id: null as unknown as number });
    renderRoute("/kompass/notifications/mine");
    expect(
      await screen.findByText("Dein Konto ist mit keinem Mitglied verknüpft."),
    ).toBeInTheDocument();
  });

  it("is linked from the user menu", async () => {
    useMe({ ...DEFAULT_ME });
    const { user } = renderRoute("/kompass");
    await user.click(
      await screen.findByRole("button", { name: /Hannah Beckers/ }),
    );
    expect(
      screen.getByRole("link", { name: "Benachrichtigungen" }),
    ).toHaveAttribute("href", "/kompass/notifications/mine");
  });
});

describe("the public opt-out page", () => {
  const INFO = {
    rule: "Abrechnung eingereicht",
    name: "Bea",
    opt_out_allowed: true,
    opted_out: false,
  };

  function renderFlow(key: string | null) {
    return renderWithApp(<NotificationOptOutFlow />, {
      route: key === null ? "/flow" : `/flow?key=${key}`,
      authenticated: false,
    });
  }

  it("opts out and back in with the key", async () => {
    const posted: unknown[] = [];
    server.use(
      http.get(api("/api/notify/public/opt-out"), () =>
        HttpResponse.json(INFO),
      ),
      http.post(api("/api/notify/public/opt-out"), async ({ request }) => {
        const body = (await request.json()) as { opted_out: boolean };
        posted.push(body);
        return HttpResponse.json({ ...INFO, opted_out: body.opted_out });
      }),
    );
    const { user } = renderFlow("GEHEIM");
    await user.click(
      await screen.findByRole("button", { name: "Abbestellen" }),
    );
    expect(
      await screen.findByText(/erhältst die Benachrichtigung/),
    ).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Wieder erhalten" }));
    expect(
      await screen.findByRole("button", { name: "Abbestellen" }),
    ).toBeInTheDocument();
    expect(posted).toEqual([
      { key: "GEHEIM", opted_out: true },
      { key: "GEHEIM", opted_out: false },
    ]);
  });

  it("reports a refusal", async () => {
    server.use(
      http.get(api("/api/notify/public/opt-out"), () =>
        HttpResponse.json(INFO),
      ),
      http.post(api("/api/notify/public/opt-out"), () =>
        HttpResponse.json({ detail: "Zu viele Versuche." }, { status: 429 }),
      ),
    );
    const { user } = renderFlow("GEHEIM");
    await user.click(
      await screen.findByRole("button", { name: "Abbestellen" }),
    );
    expect(await screen.findByText("Zu viele Versuche.")).toBeInTheDocument();
  });

  it("says a duty cannot be opted out of", async () => {
    server.use(
      http.get(api("/api/notify/public/opt-out"), () =>
        HttpResponse.json({ ...INFO, opt_out_allowed: false }),
      ),
    );
    renderFlow("GEHEIM");
    expect(
      await screen.findByText(/kann nicht abbestellt werden/),
    ).toBeInTheDocument();
  });

  it("needs a key", () => {
    renderFlow(null);
    expect(
      screen.getByText("Dieser Link ist ungültig (kein Schlüssel angegeben)."),
    ).toBeInTheDocument();
  });

  it("is the footer link's address", async () => {
    server.use(
      http.get(api("/api/notify/public/opt-out"), () =>
        HttpResponse.json(INFO),
      ),
    );
    renderRoute("/benachrichtigung/abbestellen?key=GEHEIM", {
      authenticated: false,
    });
    expect(
      await screen.findByRole("button", { name: "Abbestellen" }),
    ).toBeInTheDocument();
  });
});
