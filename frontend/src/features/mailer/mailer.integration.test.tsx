import { screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import {
  api,
  denying,
  djangoValidation,
  http,
  HttpResponse,
  multipartFilenames,
  NO_CAPABILITIES,
  server,
  useMe,
} from "../../test/server";
import {
  fillEveryField,
  pickEverySelect,
  renderRoute,
  sortByEveryColumn,
} from "../../test/utils";

const dropdown = () => within(document.querySelector(".ms-dropdown") as HTMLElement);

const MEMBERS = [
  { id: 7, name: "Hannah Beckers" },
  { id: 9, name: "Tobias Werner" },
];
const GROUPS = [{ id: 5, name: "Klettergruppe" }];
const EXCURSIONS = [{ id: 3, code: "F26-01", name: "Skifreizeit" }];

/* --- E-Mail-Adressen ------------------------------------------------------ */

const ADDRESS_BRIEF = {
  id: 2,
  name: "jugend",
  email: "jugend@example.org",
  external_email: "",
  internal_only: true,
};

const ADDRESS = {
  ...ADDRESS_BRIEF,
  to_members: [{ id: 7, name: "Hannah Beckers" }],
  to_groups: [{ id: 5, name: "Klettergruppe" }],
  to_external: [],
  allowed_senders: [],
};

function addressBase() {
  server.use(
    http.get(api("/api/members/"), () => HttpResponse.json(MEMBERS)),
    http.get(api("/api/members/groups"), () => HttpResponse.json(GROUPS)),
  );
}

describe("mailer — E-Mail-Adressen", () => {
  function listReturns(rows = [ADDRESS_BRIEF]) {
    addressBase();
    server.use(http.get(api("/api/mailer/email-addresses"), () => HttpResponse.json(rows)));
  }

  it("lists the managed addresses", async () => {
    listReturns();
    renderRoute("/kompass/mailer/addresses");
    expect(await screen.findByText("jugend@example.org")).toBeInTheDocument();
    expect(screen.getByText("1 / 1")).toBeInTheDocument();
  });

  it("marks an address that also accepts external senders", async () => {
    addressBase();
    server.use(
      http.get(api("/api/mailer/email-addresses/2"), () =>
        HttpResponse.json({ ...ADDRESS, internal_only: false }),
      ),
    );
    renderRoute("/kompass/mailer/addresses/2");
    await screen.findAllByText("jugend");
    expect(screen.getAllByText("Nein").length).toBeGreaterThan(0);
  });

  it("marks an external address in the list", async () => {
    listReturns([
      ADDRESS_BRIEF,
      { ...ADDRESS_BRIEF, id: 3, name: "kontakt", email: "kontakt@verein.de", external_email: "kontakt@verein.de" },
    ]);
    renderRoute("/kompass/mailer/addresses");
    expect(await screen.findByText("kontakt@verein.de")).toBeInTheDocument();
    expect(screen.getAllByText("Extern")).toHaveLength(1);
  });

  it("creates an external address without forwarding targets", async () => {
    useMe({ permissions: ["mailer.add_emailaddress"] });
    listReturns();
    let body: Record<string, unknown> | null = null;
    const created = {
      ...ADDRESS,
      id: 9,
      name: "kontakt",
      email: "kontakt@verein.de",
      external_email: "kontakt@verein.de",
      to_members: [],
      to_groups: [],
    };
    server.use(
      http.post(api("/api/mailer/email-addresses"), async ({ request }) => {
        body = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json(created);
      }),
      http.get(api("/api/mailer/email-addresses/9"), () => HttpResponse.json(created)),
    );
    const { user } = renderRoute("/kompass/mailer/addresses");
    await user.click(await screen.findByRole("button", { name: "Neue Adresse" }));

    const dialog = within(await screen.findByRole("dialog"));
    await user.type(dialog.getByLabelText(/^Name/), "kontakt");
    await user.type(dialog.getByLabelText(/^Externe E-Mail-Adresse/), "kontakt@verein.de");
    await user.click(dialog.getByRole("button", { name: "Anlegen" }));

    await waitFor(() => expect(body).not.toBeNull());
    expect(body).toMatchObject({
      name: "kontakt",
      external_email: "kontakt@verein.de",
      to_groups: [],
      to_members: [],
    });
    expect(await screen.findAllByText("kontakt@verein.de")).toHaveLength(2);
  });

  it("shows the backend's rejection of an external address with forwarding targets", async () => {
    useMe({ permissions: ["mailer.add_emailaddress"] });
    listReturns();
    server.use(
      http.post(api("/api/mailer/email-addresses"), () =>
        djangoValidation({
          external_email: ["Für externe E-Mail-Adressen findet keine Weiterleitung statt."],
        }),
      ),
    );
    const { user } = renderRoute("/kompass/mailer/addresses");
    await user.click(await screen.findByRole("button", { name: "Neue Adresse" }));

    const dialog = within(await screen.findByRole("dialog"));
    await user.type(dialog.getByLabelText(/^Name/), "kontakt");
    await user.type(dialog.getByLabelText(/^Externe E-Mail-Adresse/), "kontakt@verein.de");
    await user.click(dialog.getByRole("button", { name: "Anlegen" }));

    expect(
      await dialog.findByText("Für externe E-Mail-Adressen findet keine Weiterleitung statt."),
    ).toBeInTheDocument();
  });

  it("reports a creation that never reached the server, keeping the form filled in", async () => {
    useMe({ permissions: ["mailer.add_emailaddress"] });
    listReturns();
    server.use(http.post(api("/api/mailer/email-addresses"), () => HttpResponse.error()));
    const { user } = renderRoute("/kompass/mailer/addresses");
    await user.click(await screen.findByRole("button", { name: "Neue Adresse" }));

    const dialog = within(await screen.findByRole("dialog"));
    await user.type(dialog.getByLabelText(/^Name/), "kontakt");
    await user.click(dialog.getByRole("button", { name: "Anlegen" }));

    expect(await screen.findByText(/Keine Verbindung zum Server/)).toBeInTheDocument();
    // Not an ApiError, so there is nothing to attach to a field: the typed
    // name just stays, ready for another try.
    expect(dialog.getByDisplayValue("kontakt")).toBeInTheDocument();
  });

  it("shows and edits the external address of an alias", async () => {
    addressBase();
    let put: Record<string, unknown> | null = null;
    const external = {
      ...ADDRESS,
      email: "kontakt@verein.de",
      external_email: "kontakt@verein.de",
      to_members: [],
      to_groups: [],
    };
    server.use(
      http.get(api("/api/mailer/email-addresses/2"), () => HttpResponse.json(external)),
      http.put(api("/api/mailer/email-addresses/2"), async ({ request }) => {
        put = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json(external);
      }),
    );
    const { user } = renderRoute("/kompass/mailer/addresses/2");
    expect(await screen.findAllByText("kontakt@verein.de")).toHaveLength(2);

    await user.click(screen.getByRole("button", { name: "Bearbeiten" }));
    expect(screen.getByText(/Für externe E-Mail-Adressen findet keine Weiterleitung statt/)).toBeInTheDocument();
    const input = screen.getByDisplayValue("kontakt@verein.de");
    await user.clear(input);
    await user.type(input, "info@verein.de");
    await user.click(screen.getByRole("button", { name: "Speichern" }));

    await waitFor(() => expect(put).not.toBeNull());
    expect(put).toMatchObject({ external_email: "info@verein.de", to_members: [], to_groups: [] });
  });

  it("shows and edits the external forwarding targets of an alias", async () => {
    addressBase();
    let put: Record<string, unknown> | null = null;
    const forwarding = { ...ADDRESS, to_external: ["anmeldung@verein.de"] };
    server.use(
      http.get(api("/api/mailer/email-addresses/2"), () => HttpResponse.json(forwarding)),
      http.put(api("/api/mailer/email-addresses/2"), async ({ request }) => {
        put = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json(forwarding);
      }),
    );
    const { user } = renderRoute("/kompass/mailer/addresses/2");
    expect(await screen.findByText("anmeldung@verein.de")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Bearbeiten" }));
    const input = screen.getByRole("textbox", { name: "Externe Adressen" });
    await user.clear(input);
    await user.type(input, "anmeldung@verein.de{enter}jugend@verein.de");
    await user.click(screen.getByRole("button", { name: "Speichern" }));

    await waitFor(() => expect(put).not.toBeNull());
    expect(put).toMatchObject({
      to_external: ["anmeldung@verein.de", "jugend@verein.de"],
      to_members: [7],
    });
  });

  it("creates an alias forwarding to external addresses only", async () => {
    useMe({ permissions: ["mailer.add_emailaddress"] });
    listReturns();
    let body: Record<string, unknown> | null = null;
    server.use(
      http.post(api("/api/mailer/email-addresses"), async ({ request }) => {
        body = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json(
          { errors: { to_external: ["info@example.org ist eine Adresse des Kompass selbst."] } },
          { status: 422 },
        );
      }),
    );
    const { user } = renderRoute("/kompass/mailer/addresses");
    await user.click(await screen.findByRole("button", { name: "Neue Adresse" }));

    const dialog = within(await screen.findByRole("dialog"));
    await user.type(dialog.getByLabelText(/^Name/), "anmeldung");
    await user.type(dialog.getByRole("textbox", { name: "Externe Adressen" }), "info@example.org");
    await user.click(dialog.getByRole("button", { name: "Anlegen" }));

    await waitFor(() => expect(body).not.toBeNull());
    expect(body).toMatchObject({ name: "anmeldung", to_external: ["info@example.org"] });
    expect(
      await dialog.findByText("info@example.org ist eine Adresse des Kompass selbst."),
    ).toBeInTheDocument();
  });

  it("says so when there are none", async () => {
    listReturns([]);
    renderRoute("/kompass/mailer/addresses");
    expect(await screen.findByText("Keine E-Mail-Adressen vorhanden.")).toBeInTheDocument();
  });

  it("sorts by every column in both directions", async () => {
    listReturns([ADDRESS_BRIEF, { ...ADDRESS_BRIEF, id: 3, name: "vorstand", internal_only: false }]);
    const { user } = renderRoute("/kompass/mailer/addresses");
    await screen.findByText("jugend");
    await sortByEveryColumn(user);
    expect(screen.getAllByRole("row")).toHaveLength(3);
  });

  it("hides the create button without the permission", async () => {
    useMe({ permissions: [] });
    listReturns();
    renderRoute("/kompass/mailer/addresses");
    await screen.findByText("jugend@example.org");
    expect(screen.queryByRole("button", { name: "Neue Adresse" })).not.toBeInTheDocument();
  });

  it("creates an address with its forwarding targets", async () => {
    useMe({ permissions: ["mailer.add_emailaddress"] });
    listReturns();
    let body: Record<string, unknown> | null = null;
    server.use(
      http.post(api("/api/mailer/email-addresses"), async ({ request }) => {
        body = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json({ ...ADDRESS, id: 9 });
      }),
      http.get(api("/api/mailer/email-addresses/9"), () =>
        HttpResponse.json({ ...ADDRESS, id: 9 }),
      ),
    );
    const { user } = renderRoute("/kompass/mailer/addresses");
    await user.click(await screen.findByRole("button", { name: "Neue Adresse" }));

    const dialog = within(await screen.findByRole("dialog"));
    await user.type(dialog.getByLabelText(/^Name/), "vorstand");
    await user.click(dialog.getByLabelText(/Nur interne Absender/));
    await user.click(
      within(dialog.getByRole("group", { name: /Weiterleiten an Gruppen/ })).getByRole("button", {
        name: /^\+ /,
      }),
    );
    await user.click(dropdown().getByRole("button", { name: "Klettergruppe" }));
    await user.click(
      within(dialog.getByRole("group", { name: "Weiterleiten an Teilnehmende" })).getByRole("button", {
        name: /^\+ /,
      }),
    );
    await user.click(dropdown().getByRole("button", { name: "Tobias Werner" }));
    await user.click(dialog.getByRole("button", { name: "Anlegen" }));

    await waitFor(() => expect(body).not.toBeNull());
    expect(body).toMatchObject({
      name: "vorstand",
      internal_only: true,
      to_groups: [5],
      to_members: [9],
    });
    expect(await screen.findByText("Gespeichert.")).toBeInTheDocument();
  });

  it("shows the backend's 'group or member required' rule on the form", async () => {
    useMe({ permissions: ["mailer.add_emailaddress"] });
    listReturns();
    server.use(
      http.post(api("/api/mailer/email-addresses"), () =>
        djangoValidation({
          to_groups: ["Gruppe oder Teilnehmende sind erforderlich."],
          to_members: ["Gruppe oder Teilnehmende sind erforderlich."],
          allowed_senders: ["Ungültig."],
          name: ["Diesen Namen gibt es schon."],
        }),
      ),
    );
    const { user } = renderRoute("/kompass/mailer/addresses");
    await user.click(await screen.findByRole("button", { name: "Neue Adresse" }));

    const dialog = within(await screen.findByRole("dialog"));
    await user.type(dialog.getByLabelText(/^Name/), "jugend");
    await user.click(dialog.getByRole("button", { name: "Anlegen" }));

    expect(
      await screen.findAllByText("Gruppe oder Teilnehmende sind erforderlich."),
    ).toHaveLength(2);
    expect(screen.getByText("Ungültig.")).toBeInTheDocument();
    expect(screen.getByText("Diesen Namen gibt es schon.")).toBeInTheDocument();
  });

  it("closes the create modal on Abbrechen", async () => {
    useMe({ permissions: ["mailer.add_emailaddress"] });
    listReturns();
    const { user } = renderRoute("/kompass/mailer/addresses");
    await user.click(await screen.findByRole("button", { name: "Neue Adresse" }));
    await user.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Abbrechen" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  });

  it("marks an internal-only address in the list", async () => {
    addressBase();
    server.use(
      http.get(api("/api/mailer/email-addresses"), () =>
        HttpResponse.json([ADDRESS_BRIEF, { ...ADDRESS_BRIEF, id: 3, internal_only: false }]),
      ),
    );
    renderRoute("/kompass/mailer/addresses");
    await screen.findAllByText("jugend@example.org");
    expect(screen.getByText("Ja")).toBeInTheDocument();
    expect(screen.getByText("Nein")).toBeInTheDocument();
  });

  it("edits every forwarding list of an address", async () => {
    addressBase();
    let put: Record<string, unknown> | null = null;
    server.use(
      http.get(api("/api/mailer/email-addresses/2"), () => HttpResponse.json(ADDRESS)),
      http.put(api("/api/mailer/email-addresses/2"), async ({ request }) => {
        put = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json(ADDRESS);
      }),
    );
    const { user } = renderRoute("/kompass/mailer/addresses/2");
    await user.click(await screen.findByRole("button", { name: "Bearbeiten" }));

    await user.click(screen.getByRole("checkbox"));
    await user.click(screen.getByRole("button", { name: "+ Teilnehmende hinzufügen" }));
    await user.click(dropdown().getByRole("button", { name: "Tobias Werner" }));
    // Two rows offer "+ Gruppe hinzufügen"; the second is "Erlaubte Absender*innen".
    const groupPickers = screen.getAllByRole("button", { name: "+ Gruppe hinzufügen" });
    await user.click(groupPickers[groupPickers.length - 1]);
    await user.click(dropdown().getByRole("button", { name: "Klettergruppe" }));
    await user.click(screen.getByRole("button", { name: "Speichern" }));

    await waitFor(() => expect(put).not.toBeNull());
    expect(put).toMatchObject({
      external_email: "",
      internal_only: false,
      to_members: [7, 9],
      allowed_senders: [5],
    });
  });

  it("shows the address read-only, naming its recipients, with its recovered help text while editing", async () => {
    addressBase();
    server.use(
      http.get(api("/api/mailer/email-addresses/2"), () => HttpResponse.json(ADDRESS)),
    );
    const { user } = renderRoute("/kompass/mailer/addresses/2");

    expect(await screen.findByText("Hannah Beckers")).toBeInTheDocument();
    expect(screen.getByText("Klettergruppe")).toBeInTheDocument();
    // The alias names its recipients; their private addresses are not served.
    expect(screen.queryByText("Weiterleitungen")).not.toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Bearbeiten" }));
    expect(screen.getByText(/Leite nur E-Mails weiter, die von einer der internen Domains/)).toBeInTheDocument();
  });

  it("names the groups allowed to send through an alias, read-only and in the edit form", async () => {
    addressBase();
    const withSenders = { ...ADDRESS, allowed_senders: [{ id: 6, name: "Materialteam" }] };
    server.use(
      http.get(api("/api/mailer/email-addresses/2"), () => HttpResponse.json(withSenders)),
    );
    const { user } = renderRoute("/kompass/mailer/addresses/2");

    expect(await screen.findByText("Materialteam")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Bearbeiten" }));
    // Carried into the form's own selection, not just echoed back read-only.
    expect(screen.getAllByText("Materialteam").length).toBeGreaterThan(0);
  });

  it("saves an edit and reports a rejected one", async () => {
    addressBase();
    let put: Record<string, unknown> | null = null;
    let attempt = 0;
    server.use(
      http.get(api("/api/mailer/email-addresses/2"), () => HttpResponse.json(ADDRESS)),
      http.put(api("/api/mailer/email-addresses/2"), async ({ request }) => {
        attempt += 1;
        if (attempt === 1) return djangoValidation({ name: ["Ungültiger Name."] });
        put = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json(ADDRESS);
      }),
    );
    const { user } = renderRoute("/kompass/mailer/addresses/2");
    await user.click(await screen.findByRole("button", { name: "Bearbeiten" }));
    await user.click(screen.getByRole("button", { name: "Speichern" }));
    expect(await screen.findAllByText("Ungültiger Name.")).not.toHaveLength(0);

    // Still in edit mode, so a corrected second attempt is possible.
    const name = screen.getByDisplayValue("jugend");
    await user.clear(name);
    await user.type(name, "jugendreferat");
    await user.click(screen.getByRole("button", { name: "Speichern" }));

    await waitFor(() => expect(put).not.toBeNull());
    expect(put).toMatchObject({ name: "jugendreferat" });
  });

  it("reports an edit that never reached the server, staying in edit mode", async () => {
    addressBase();
    server.use(
      http.get(api("/api/mailer/email-addresses/2"), () => HttpResponse.json(ADDRESS)),
      http.put(api("/api/mailer/email-addresses/2"), () => HttpResponse.error()),
    );
    const { user } = renderRoute("/kompass/mailer/addresses/2");
    await user.click(await screen.findByRole("button", { name: "Bearbeiten" }));
    await user.click(screen.getByRole("button", { name: "Speichern" }));

    expect(await screen.findByText(/Keine Verbindung zum Server/)).toBeInTheDocument();
    // Not an ApiError, so there are no field errors to show instead.
    expect(screen.getByDisplayValue("jugend")).toBeInTheDocument();
  });

  it("leaves edit mode on Abbrechen", async () => {
    addressBase();
    server.use(
      http.get(api("/api/mailer/email-addresses/2"), () => HttpResponse.json(ADDRESS)),
    );
    const { user } = renderRoute("/kompass/mailer/addresses/2");
    await user.click(await screen.findByRole("button", { name: "Bearbeiten" }));
    await user.click(screen.getByRole("button", { name: "Abbrechen" }));
    expect(screen.queryByDisplayValue("jugend")).not.toBeInTheDocument();
  });

  it("deletes an address once confirmed, and reports a refusal", async () => {
    addressBase();
    let attempt = 0;
    server.use(
      http.get(api("/api/mailer/email-addresses/2"), () => HttpResponse.json(ADDRESS)),
      http.get(api("/api/mailer/email-addresses"), () => HttpResponse.json([])),
      http.delete(api("/api/mailer/email-addresses/2"), () => {
        attempt += 1;
        if (attempt === 1) {
          return HttpResponse.json({ detail: "mailer.delete_emailaddress" }, { status: 403 });
        }
        return new HttpResponse(null, { status: 204 });
      }),
    );
    const { user } = renderRoute("/kompass/mailer/addresses/2");

    await user.click(await screen.findByRole("button", { name: "Löschen" }));
    await user.click(
      within(await screen.findByRole("dialog")).getByRole("button", { name: "Löschen" }),
    );
    expect(await screen.findByText("Dazu fehlt dir die Berechtigung.")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Löschen" }));
    await user.click(
      within(await screen.findByRole("dialog")).getByRole("button", { name: "Löschen" }),
    );
    expect(await screen.findByText("Adresse gelöscht.")).toBeInTheDocument();
  });

  it("does nothing when the delete is cancelled", async () => {
    addressBase();
    let deleted = false;
    server.use(
      http.get(api("/api/mailer/email-addresses/2"), () => HttpResponse.json(ADDRESS)),
      http.delete(api("/api/mailer/email-addresses/2"), () => {
        deleted = true;
        return new HttpResponse(null, { status: 204 });
      }),
    );
    const { user } = renderRoute("/kompass/mailer/addresses/2");
    await user.click(await screen.findByRole("button", { name: "Löschen" }));
    await user.click(
      within(await screen.findByRole("dialog")).getByRole("button", { name: "Abbrechen" }),
    );
    expect(deleted).toBe(false);
  });

  it("goes back through the browser history", async () => {
    addressBase();
    server.use(
      http.get(api("/api/mailer/email-addresses/2"), () => HttpResponse.json(ADDRESS)),
    );
    const { user } = renderRoute("/kompass/mailer/addresses/2");
    await user.click(await screen.findByRole("button", { name: "Zurück" }));
    expect(screen.getByRole("button", { name: "Zurück" })).toBeInTheDocument();
  });
});

/* --- Nachrichten ---------------------------------------------------------- */

const MESSAGE_BRIEF: Record<string, unknown> = {
  id: 4,
  subject: "Sommerfahrt",
  sent: false,
  send_state: "",
  recipients: "Klettergruppe",
  created_by: { id: 7, name: "Hannah Beckers" },
  created_at: "2026-05-01T10:00:00Z",
};

const MESSAGE = {
  id: 4,
  subject: "Sommerfahrt",
  content: "Bitte anmelden.",
  sent: false,
  send_state: "",
  recipients: "Klettergruppe",
  created_by: { id: 7, name: "Hannah Beckers" },
  created: "2026-05-01T10:00:00Z",
  to_groups: [{ id: 5, name: "Klettergruppe" }],
  to_members: [],
  to_freizeit: null,
  reply_to: [],
  reply_to_email_address: [],
};

function messageBase() {
  server.use(
    http.get(api("/api/members/"), () => HttpResponse.json(MEMBERS)),
    http.get(api("/api/mailer/recipient-groups"), () => HttpResponse.json(GROUPS)),
    http.get(api("/api/members/excursions"), () => HttpResponse.json(EXCURSIONS)),
    http.get(api("/api/mailer/email-addresses"), () => HttpResponse.json([ADDRESS_BRIEF])),
  );
}

describe("mailer — Nachrichten", () => {
  function listReturns(rows = [MESSAGE_BRIEF]) {
    messageBase();
    server.use(http.get(api("/api/mailer/messages"), () => HttpResponse.json(rows)));
  }

  /** The message is queued when first loaded, and `then` once the task is done (D-T3). */
  function sendingThen(then: Record<string, unknown>) {
    let loads = 0;
    return http.get(api("/api/mailer/messages/4"), () =>
      HttpResponse.json(
        loads++ === 0 ? { ...MESSAGE, send_state: "queued" } : { ...MESSAGE, ...then },
      ),
    );
  }

  function detailReturns(overrides: Record<string, unknown> = {}) {
    messageBase();
    server.use(
      http.get(api("/api/mailer/messages/4"), () =>
        HttpResponse.json({ ...MESSAGE, ...overrides }),
      ),
      http.get(api("/api/mailer/messages/4/attachments"), () => HttpResponse.json([])),
    );
  }

  it("lists messages and filters by sent status", async () => {
    listReturns([MESSAGE_BRIEF, { ...MESSAGE_BRIEF, id: 5, subject: "Alt", sent: true }]);
    const { user } = renderRoute("/kompass/mailer/messages");
    await screen.findByText("Sommerfahrt");

    await user.click(screen.getByRole("button", { name: /Status:/ }));
    await user.click(dropdown().getByRole("button", { name: "Gesendet" }));

    await waitFor(() => expect(screen.queryByText("Sommerfahrt")).not.toBeInTheDocument());
    expect(screen.getByText("Alt")).toBeInTheDocument();
    expect(screen.getByText("1 / 2")).toBeInTheDocument();
  });

  it("says so when there are none", async () => {
    listReturns([]);
    renderRoute("/kompass/mailer/messages");
    expect(await screen.findByText("Keine Nachrichten vorhanden.")).toBeInTheDocument();
  });

  it("searches by subject and names an untitled message", async () => {
    listReturns([{ ...MESSAGE_BRIEF, subject: "" }, { ...MESSAGE_BRIEF, id: 5, subject: "Alt" }]);
    const { user } = renderRoute("/kompass/mailer/messages");
    await screen.findByText("(ohne Betreff)");

    await user.type(screen.getByPlaceholderText("Suchen…"), "alt");
    await waitFor(() => expect(screen.queryByText("(ohne Betreff)")).not.toBeInTheDocument());
  });

  it("sorts by every column in both directions", async () => {
    listReturns([MESSAGE_BRIEF, { ...MESSAGE_BRIEF, id: 5, subject: "Alt", created_by: null }]);
    const { user } = renderRoute("/kompass/mailer/messages");
    await screen.findByText("Sommerfahrt");
    await sortByEveryColumn(user);
    expect(screen.getAllByRole("row")).toHaveLength(3);
  });

  describe("window of the past 12 months", () => {
    afterEach(() => {
      vi.useRealTimers();
    });

    const OLD = {
      ...MESSAGE_BRIEF,
      id: 2,
      subject: "Herbstfahrt 2024",
      sent: true,
      created_at: "2024-09-01T10:00:00Z",
    };

    /** Answers with the recent rows for `?since=…` and with all rows otherwise. */
    function windowReturns() {
      messageBase();
      const requested: (string | null)[] = [];
      server.use(
        http.get(api("/api/mailer/messages"), ({ request }) => {
          const since = new URL(request.url).searchParams.get("since");
          requested.push(since);
          return HttpResponse.json(since ? [MESSAGE_BRIEF] : [MESSAGE_BRIEF, OLD]);
        }),
      );
      return requested;
    }

    it("asks for the past 12 months by default and says so", async () => {
      vi.useFakeTimers({ toFake: ["Date"] });
      vi.setSystemTime(new Date(2026, 9, 12, 9, 30));
      const requested = windowReturns();
      renderRoute("/kompass/mailer/messages");
      await screen.findByText("Sommerfahrt");

      expect(requested).toEqual(["2025-10-12"]);
      expect(screen.queryByText("Herbstfahrt 2024")).not.toBeInTheDocument();
      expect(
        screen.getByText("Zeigt Nachrichten der letzten 12 Monate und alle Entwürfe."),
      ).toBeInTheDocument();
      expect(screen.getByText("1 / 1")).toBeInTheDocument();
    });

    it("loads the older messages on request and keeps them for the session", async () => {
      const requested = windowReturns();
      const { user, unmount } = renderRoute("/kompass/mailer/messages");
      await screen.findByText("Sommerfahrt");

      await user.click(screen.getByRole("button", { name: "Ältere Nachrichten laden" }));
      expect(await screen.findByText("Herbstfahrt 2024")).toBeInTheDocument();
      expect(screen.getByText("2 / 2")).toBeInTheDocument();
      expect(
        screen.queryByRole("button", { name: "Ältere Nachrichten laden" }),
      ).not.toBeInTheDocument();
      expect(requested).toHaveLength(2);
      expect(requested[1]).toBeNull();

      // Coming back to the list later in the session loads everything again.
      unmount();
      renderRoute("/kompass/mailer/messages");
      expect(await screen.findByText("Herbstfahrt 2024")).toBeInTheDocument();
      expect(requested).toHaveLength(3);
      expect(requested[2]).toBeNull();
      expect(screen.queryByText(/letzten 12 Monate/)).not.toBeInTheDocument();
    });

    it("searches the loaded messages, older ones included", async () => {
      windowReturns();
      const { user } = renderRoute("/kompass/mailer/messages");
      await screen.findByText("Sommerfahrt");
      await user.click(screen.getByRole("button", { name: "Ältere Nachrichten laden" }));
      await screen.findByText("Herbstfahrt 2024");

      await user.type(screen.getByPlaceholderText("Suchen…"), "herbst");
      await waitFor(() => expect(screen.queryByText("Sommerfahrt")).not.toBeInTheDocument());
      expect(screen.getByText("Herbstfahrt 2024")).toBeInTheDocument();
      expect(screen.getByText("1.9.2024")).toBeInTheDocument();
    });

    it("falls back to the 12 months when the older messages fail to load", async () => {
      messageBase();
      server.use(
        http.get(api("/api/mailer/messages"), ({ request }) =>
          new URL(request.url).searchParams.get("since")
            ? HttpResponse.json([MESSAGE_BRIEF])
            : HttpResponse.json({ detail: "boom" }, { status: 500 }),
        ),
      );
      const { user } = renderRoute("/kompass/mailer/messages");
      await screen.findByText("Sommerfahrt");

      await user.click(screen.getByRole("button", { name: "Ältere Nachrichten laden" }));
      expect(
        await screen.findByText("Ältere Nachrichten konnten nicht geladen werden."),
      ).toBeInTheDocument();
      // The recent rows and the button are back, and the failed choice isn't kept.
      expect(screen.getByText("Sommerfahrt")).toBeInTheDocument();
      expect(
        await screen.findByRole("button", { name: "Ältere Nachrichten laden" }),
      ).toBeInTheDocument();
      expect(sessionStorage.getItem("mailer:messages:all")).toBeNull();
    });
  });

  it("hides the compose button without the permission", async () => {
    useMe({ capabilities: NO_CAPABILITIES });
    listReturns();
    renderRoute("/kompass/mailer/messages");
    await screen.findByText("Sommerfahrt");
    expect(screen.queryByRole("button", { name: "Neue Nachricht" })).not.toBeInTheDocument();
  });

  it("composes a new message on a page of its own", async () => {
    useMe({ permissions: ["mailer.add_global_message"] });
    listReturns();
    const { user } = renderRoute("/kompass/mailer/messages");
    await user.click(await screen.findByRole("button", { name: "Neue Nachricht" }));

    // The detail page's layout in edit mode, not a dialog: the fields, and the
    // attachments tab right next to them.
    expect(await screen.findByLabelText("Betreff")).toBeInTheDocument();
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(screen.getByRole("tab", { name: "Anhänge" })).toBeInTheDocument();
    // The read-only rows wait for the message to exist.
    expect(screen.queryByText("Erstellt von")).not.toBeInTheDocument();
  });

  it("starts with the member list's selection as recipients", async () => {
    useMe({ permissions: ["mailer.add_global_message"] });
    messageBase();
    let body: Record<string, unknown> | null = null;
    server.use(
      http.post(api("/api/mailer/messages"), async ({ request }) => {
        body = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json(MESSAGE);
      }),
      http.get(api("/api/mailer/messages/4"), () => HttpResponse.json(MESSAGE)),
      http.get(api("/api/mailer/messages/4/attachments"), () => HttpResponse.json([])),
    );
    // "Nachricht an Auswahl" hands the selection over as ?members=, a
    // malformed entry is dropped.
    const { user } = renderRoute("/kompass/mailer/messages/new?members=9,x");

    expect(await screen.findByRole("button", { name: "Tobias Werner entfernen" })).toBeInTheDocument();
    await user.type(screen.getByLabelText("Betreff"), "Treffpunkt");
    await user.type(screen.getByLabelText("Inhalt"), "Um acht.");
    await user.click(screen.getByRole("button", { name: "Als Entwurf speichern" }));

    await waitFor(() => expect(body).not.toBeNull());
    expect(body).toMatchObject({ subject: "Treffpunkt", to_members: [9] });
  });

  it("starts with the start page's group as recipient", async () => {
    useMe({ permissions: ["mailer.add_global_message"] });
    messageBase();
    let body: Record<string, unknown> | null = null;
    server.use(
      http.post(api("/api/mailer/messages"), async ({ request }) => {
        body = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json(MESSAGE);
      }),
      http.get(api("/api/mailer/messages/4"), () => HttpResponse.json(MESSAGE)),
      http.get(api("/api/mailer/messages/4/attachments"), () => HttpResponse.json([])),
    );
    const { user } = renderRoute("/kompass/mailer/messages/new?group=5");

    expect(await screen.findByRole("button", { name: "Klettergruppe entfernen" })).toBeInTheDocument();
    await user.type(screen.getByLabelText("Betreff"), "Treffpunkt");
    await user.type(screen.getByLabelText("Inhalt"), "Um acht.");
    await user.click(screen.getByRole("button", { name: "Als Entwurf speichern" }));

    await waitFor(() => expect(body).not.toBeNull());
    expect(body).toMatchObject({ to_groups: [5] });
  });

  it("leaves the start page's preset group without asking, as nothing was entered", async () => {
    useMe({ permissions: ["mailer.add_global_message"] });
    messageBase();
    listReturns();
    const { user } = renderRoute("/kompass/mailer/messages/new?group=5");
    await screen.findByRole("button", { name: "Klettergruppe entfernen" });
    await user.click(screen.getByRole("button", { name: "Abbrechen" }));
    expect(await screen.findByRole("button", { name: "Neue Nachricht" })).toBeInTheDocument();
    expect(screen.queryByText("Änderungen verwerfen?")).not.toBeInTheDocument();
  });

  it("asks before leaving once the start page's preset group is removed", async () => {
    useMe({ permissions: ["mailer.add_global_message"] });
    listReturns();
    const { user } = renderRoute("/kompass/mailer/messages/new?group=5");
    await user.click(await screen.findByRole("button", { name: "Klettergruppe entfernen" }));
    await user.click(screen.getByRole("button", { name: "Abbrechen" }));
    expect(await screen.findByText("Änderungen verwerfen?")).toBeInTheDocument();
  });

  it("offers the groups one may address, not those one may open", async () => {
    // A leader with list rights on the youth leader group: not among the
    // groups of `GET /api/members/groups`, but a recipient the server accepts.
    useMe({ permissions: ["mailer.add_global_message"] });
    listReturns();
    server.use(
      http.get(api("/api/members/groups"), () => HttpResponse.json([])),
      http.get(api("/api/mailer/recipient-groups"), () =>
        HttpResponse.json([{ id: 8, name: "Jugendleiter" }]),
      ),
    );
    const { user } = renderRoute("/kompass/mailer/messages/new?group=8");
    expect(await screen.findByRole("button", { name: "Jugendleiter entfernen" })).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Jugendleiter entfernen" }));
    await user.click(screen.getByRole("button", { name: "+ Gruppe hinzufügen" }));
    expect(dropdown().getByRole("button", { name: "Jugendleiter" })).toBeInTheDocument();
  });

  it("ignores a preset group the user may not address", async () => {
    useMe({ permissions: ["mailer.add_global_message"] });
    listReturns();
    const { user } = renderRoute("/kompass/mailer/messages/new?group=99");
    await screen.findByLabelText("Betreff");
    // No bare id as a recipient, and nothing entered, so leaving does not ask.
    expect(screen.queryByText("99")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /entfernen$/ })).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Abbrechen" }));
    expect(await screen.findByRole("button", { name: "Neue Nachricht" })).toBeInTheDocument();
    expect(screen.queryByText("Änderungen verwerfen?")).not.toBeInTheDocument();
  });

  it("ignores the preset group when the groups cannot be loaded", async () => {
    useMe({ permissions: ["mailer.add_global_message"] });
    listReturns();
    server.use(
      http.get(api("/api/mailer/recipient-groups"), () =>
        HttpResponse.json({ detail: "kaputt" }, { status: 500 }),
      ),
    );
    renderRoute("/kompass/mailer/messages/new?group=5");
    await screen.findByLabelText("Betreff");
    expect(screen.queryByText("5")).not.toBeInTheDocument();
  });

  it("shows a rejected content on the compose form", async () => {
    useMe({ permissions: ["mailer.add_global_message"] });
    listReturns();
    server.use(
      http.post(api("/api/mailer/messages"), () =>
        djangoValidation({ content: ["Der Inhalt ist zu lang."] }),
      ),
    );
    const { user } = renderRoute("/kompass/mailer/messages");
    await user.click(await screen.findByRole("button", { name: "Neue Nachricht" }));

    await screen.findByLabelText("Betreff");
    await user.type(screen.getByLabelText("Betreff"), "S");
    await user.type(screen.getByLabelText("Inhalt"), "I");
    await user.click(screen.getByRole("button", { name: "Als Entwurf speichern" }));
    expect(await screen.findAllByText("Der Inhalt ist zu lang.")).not.toHaveLength(0);
  });

  it("names the linked excursion on the detail page", async () => {
    detailReturns({ to_freizeit: { id: 3, code: "F26-01", name: "Skifreizeit" } });
    renderRoute("/kompass/mailer/messages/4");
    expect(await screen.findByText("F26-01 · Skifreizeit")).toBeInTheDocument();
  });

  it("loads the picker lists only once the message is edited", async () => {
    detailReturns();
    const pickerLists = [
      "/api/members/",
      "/api/mailer/recipient-groups",
      "/api/members/excursions",
      "/api/mailer/email-addresses",
    ];
    const requested: string[] = [];
    const record = ({ request }: { request: Request }) => {
      requested.push(new URL(request.url).pathname);
    };
    server.events.on("request:start", record);
    try {
      const { user } = renderRoute("/kompass/mailer/messages/4");
      // The read-only view names its recipients from the message itself.
      expect(await screen.findAllByText("Sommerfahrt")).not.toHaveLength(0);
      expect(screen.getAllByText("Klettergruppe")).not.toHaveLength(0);
      expect(requested.filter((p) => pickerLists.includes(p))).toEqual([]);

      await user.click(screen.getByRole("button", { name: "Bearbeiten" }));
      await waitFor(() => expect(requested).toEqual(expect.arrayContaining(pickerLists)));
    } finally {
      server.events.removeListener("request:start", record);
    }
  });

  it("names the current recipients in edit mode before the lists arrive", async () => {
    detailReturns({ to_members: [{ id: 9, name: "Tobias Werner" }] });
    // Hold the picker lists back: the badges must not fall back to bare ids.
    const held = new Promise<void>(() => {});
    server.use(
      http.get(api("/api/members/"), async () => {
        await held;
        return HttpResponse.json(MEMBERS);
      }),
      http.get(api("/api/mailer/recipient-groups"), async () => {
        await held;
        return HttpResponse.json(GROUPS);
      }),
    );
    const { user } = renderRoute("/kompass/mailer/messages/4");
    await user.click(await screen.findByRole("button", { name: "Bearbeiten" }));

    const badges = [...document.querySelectorAll(".ms-badge")].map((b) => b.textContent);
    expect(badges).toEqual(expect.arrayContaining(["Klettergruppe×", "Tobias Werner×"]));
    expect(badges).not.toContain("5×");
    expect(badges).not.toContain("9×");
  });

  it("refuses to save a message without subject and content", async () => {
    useMe({ permissions: ["mailer.add_global_message"] });
    listReturns();
    let posted = false;
    server.use(
      http.post(api("/api/mailer/messages"), () => {
        posted = true;
        return HttpResponse.json(MESSAGE);
      }),
    );
    const { user } = renderRoute("/kompass/mailer/messages");
    await user.click(await screen.findByRole("button", { name: "Neue Nachricht" }));
    await user.click(await screen.findByRole("button", { name: "Als Entwurf speichern" }));

    expect(await screen.findByText("Betreff und Inhalt sind erforderlich.")).toBeInTheDocument();
    expect(posted).toBe(false);
  });

  it("saves a draft and opens it", async () => {
    useMe({ permissions: ["mailer.add_global_message"] });
    listReturns();
    let body: Record<string, unknown> | null = null;
    server.use(
      http.post(api("/api/mailer/messages"), async ({ request }) => {
        body = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json(MESSAGE);
      }),
      http.get(api("/api/mailer/messages/4"), () => HttpResponse.json(MESSAGE)),
      http.get(api("/api/mailer/messages/4/attachments"), () => HttpResponse.json([])),
    );
    const { user } = renderRoute("/kompass/mailer/messages");
    await user.click(await screen.findByRole("button", { name: "Neue Nachricht" }));

    await screen.findByLabelText("Betreff");
    await user.type(screen.getByLabelText("Betreff"), "Sommerfahrt");
    await user.type(screen.getByLabelText("Inhalt"), "Bitte anmelden.");
    await user.click(screen.getByRole("button", { name: "+ Gruppe hinzufügen" }));
    await user.click(dropdown().getByRole("button", { name: "Klettergruppe" }));
    await user.click(screen.getByRole("button", { name: /^—/ }));
    await user.click(dropdown().getByRole("button", { name: "F26-01 · Skifreizeit" }));
    await user.click(screen.getByRole("button", { name: "+ Adresse hinzufügen" }));
    await user.click(dropdown().getByRole("button", { name: "jugend@example.org" }));
    await user.click(screen.getByRole("button", { name: "Als Entwurf speichern" }));

    await waitFor(() => expect(body).not.toBeNull());
    expect(body).toMatchObject({
      subject: "Sommerfahrt",
      content: "Bitte anmelden.",
      to_groups: [5],
      to_freizeit: 3,
      reply_to_email_address: [2],
    });
    expect(await screen.findByText("Als Entwurf gespeichert.")).toBeInTheDocument();
  });

  it("asks before sending, then creates and submits in one step", async () => {
    useMe({ permissions: ["mailer.add_global_message"] });
    listReturns();
    let submitted = false;
    server.use(
      http.post(api("/api/mailer/messages"), () => HttpResponse.json(MESSAGE)),
      http.post(api("/api/mailer/messages/4/submit"), () => {
        submitted = true;
        return HttpResponse.json({ ...MESSAGE, send_state: "queued" });
      }),
      sendingThen({ sent: true, send_state: "sent" }),
      http.get(api("/api/mailer/messages/4/attachments"), () => HttpResponse.json([])),
    );
    const { user } = renderRoute("/kompass/mailer/messages");
    await user.click(await screen.findByRole("button", { name: "Neue Nachricht" }));

    await screen.findByLabelText("Betreff");
    await user.type(screen.getByLabelText("Betreff"), "Sommerfahrt");
    await user.type(screen.getByLabelText("Inhalt"), "Bitte anmelden.");
    await user.click(screen.getByRole("button", { name: "Senden" }));

    const confirmDialog = await screen.findByText(
      "Nachricht jetzt an alle Empfänger*innen versenden?",
    );
    expect(confirmDialog).toBeInTheDocument();
    expect(submitted).toBe(false);

    await user.click(
      within(confirmDialog.closest(".modal") as HTMLElement).getByRole("button", {
        name: "Bestätigen",
      }),
    );
    await waitFor(() => expect(submitted).toBe(true));
    expect(await screen.findByText("Nachricht wird versendet.")).toBeInTheDocument();
    expect(await screen.findByText("Wird versendet")).toBeInTheDocument();
    // The page looks again until the task is done, then tells how it went.
    expect(await screen.findByText("Nachricht versendet.", {}, { timeout: 3000 })).toBeInTheDocument();
    expect(screen.getByText("Gesendet")).toBeInTheDocument();
  });

  it("reports a composed message that could not be sent, and opens the draft", async () => {
    useMe({ permissions: ["mailer.add_global_message"] });
    listReturns();
    server.use(
      http.post(api("/api/mailer/messages"), () => HttpResponse.json(MESSAGE)),
      http.post(api("/api/mailer/messages/4/submit"), () =>
        HttpResponse.json({ ...MESSAGE, send_state: "queued" }),
      ),
      sendingThen({ send_state: "failed" }),
      http.get(api("/api/mailer/messages/4/attachments"), () => HttpResponse.json([])),
    );
    const { user } = renderRoute("/kompass/mailer/messages");
    await user.click(await screen.findByRole("button", { name: "Neue Nachricht" }));
    await user.type(await screen.findByLabelText("Betreff"), "Sommerfahrt");
    await user.type(screen.getByLabelText("Inhalt"), "Bitte anmelden.");
    await user.click(screen.getByRole("button", { name: "Senden" }));
    const confirmText = await screen.findByText("Nachricht jetzt an alle Empfänger*innen versenden?");
    await user.click(
      within(confirmText.closest(".modal") as HTMLElement).getByRole("button", {
        name: "Bestätigen",
      }),
    );
    expect(
      await screen.findByText("Die Nachricht konnte nicht versendet werden.", {}, { timeout: 3000 }),
    ).toBeInTheDocument();
    expect(screen.getByText("Versand fehlgeschlagen")).toBeInTheDocument();
    expect(await screen.findByRole("button", { name: "Bearbeiten" })).toBeInTheDocument();
  });

  it("does not send when the confirmation is declined", async () => {
    useMe({ permissions: ["mailer.add_global_message"] });
    listReturns();
    let posted = false;
    server.use(
      http.post(api("/api/mailer/messages"), () => {
        posted = true;
        return HttpResponse.json(MESSAGE);
      }),
    );
    const { user } = renderRoute("/kompass/mailer/messages");
    await user.click(await screen.findByRole("button", { name: "Neue Nachricht" }));

    await screen.findByLabelText("Betreff");
    await user.type(screen.getByLabelText("Betreff"), "S");
    await user.type(screen.getByLabelText("Inhalt"), "I");
    await user.click(screen.getByRole("button", { name: "Senden" }));

    const confirmText = await screen.findByText("Nachricht jetzt an alle Empfänger*innen versenden?");
    await user.click(
      within(confirmText.closest(".modal") as HTMLElement).getByRole("button", {
        name: "Abbrechen",
      }),
    );
    expect(posted).toBe(false);
  });

  it("asks before discarding an edited draft, and keeps it when declined", async () => {
    useMe({ permissions: ["mailer.add_global_message"] });
    listReturns();
    const { user } = renderRoute("/kompass/mailer/messages");
    await user.click(await screen.findByRole("button", { name: "Neue Nachricht" }));

    await screen.findByLabelText("Betreff");
    await user.type(screen.getByLabelText("Betreff"), "Angefangen");
    await user.click(screen.getByRole("button", { name: "Abbrechen" }));

    const confirmText = await screen.findByText("Änderungen verwerfen?");
    await user.click(
      within(confirmText.closest(".modal") as HTMLElement).getByRole("button", {
        name: "Abbrechen",
      }),
    );
    expect(screen.getByDisplayValue("Angefangen")).toBeInTheDocument();
  });

  it("leaves an untouched compose page without asking", async () => {
    useMe({ permissions: ["mailer.add_global_message"] });
    listReturns();
    const { user } = renderRoute("/kompass/mailer/messages");
    await user.click(await screen.findByRole("button", { name: "Neue Nachricht" }));
    await user.click(await screen.findByRole("button", { name: "Abbrechen" }));
    // Back on the list, without a confirmation in between.
    expect(await screen.findByText("Sommerfahrt")).toBeInTheDocument();
    expect(screen.queryByText("Änderungen verwerfen?")).not.toBeInTheDocument();
  });

  it("reports a rejected create on the compose form", async () => {
    useMe({ permissions: ["mailer.add_global_message"] });
    listReturns();
    server.use(
      http.post(api("/api/mailer/messages"), () =>
        djangoValidation({ subject: ["Der Betreff ist zu lang."] }),
      ),
    );
    const { user } = renderRoute("/kompass/mailer/messages");
    await user.click(await screen.findByRole("button", { name: "Neue Nachricht" }));

    await screen.findByLabelText("Betreff");
    await user.type(screen.getByLabelText("Betreff"), "S");
    await user.type(screen.getByLabelText("Inhalt"), "I");
    await user.click(screen.getByRole("button", { name: "Als Entwurf speichern" }));

    expect(await screen.findAllByText("Der Betreff ist zu lang.")).not.toHaveLength(0);
  });

  it("counts the subject and sends brackets, arrows and emoji as typed", async () => {
    useMe({ permissions: ["mailer.add_global_message"] });
    listReturns();
    let body: Record<string, unknown> | null = null;
    server.use(
      http.post(api("/api/mailer/messages"), async ({ request }) => {
        body = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json(MESSAGE);
      }),
      http.get(api("/api/mailer/messages/4"), () => HttpResponse.json(MESSAGE)),
      http.get(api("/api/mailer/messages/4/attachments"), () => HttpResponse.json([])),
    );
    const { user } = renderRoute("/kompass/mailer/messages/new?members=9");
    const subject = await screen.findByLabelText("Betreff");
    expect(screen.getByText("0/255 Zeichen")).toBeInTheDocument();
    // Past the old limit of 50; an emoji counts as one character, as for the API.
    const text = "[Jugend] Ausfahrt (Allgäu) → Treffpunkt & Ausrüstung 👍";
    await user.click(subject);
    await user.paste(text);
    expect(screen.getByText("54/255 Zeichen")).toBeInTheDocument();
    await user.type(screen.getByLabelText("Inhalt"), "Grüße → bis bald 👍");
    await user.click(screen.getByRole("button", { name: "Als Entwurf speichern" }));

    await waitFor(() => expect(body).not.toBeNull());
    expect(body).toMatchObject({ subject: text, content: "Grüße → bis bald 👍" });
  });

  it("refuses a subject past the limit before saving, and says why", async () => {
    useMe({ permissions: ["mailer.add_global_message"] });
    listReturns();
    let posted = false;
    server.use(
      http.post(api("/api/mailer/messages"), () => {
        posted = true;
        return HttpResponse.json(MESSAGE);
      }),
    );
    const { user } = renderRoute("/kompass/mailer/messages/new?members=9");
    await user.click(await screen.findByLabelText("Betreff"));
    await user.paste("x".repeat(256));
    await user.type(screen.getByLabelText("Inhalt"), "I");
    expect(
      screen.getByText("1 Zeichen zu viel: Der Betreff darf höchstens 255 Zeichen lang sein."),
    ).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Senden" }));
    expect(
      await screen.findByText("Der Betreff darf höchstens 255 Zeichen lang sein."),
    ).toBeInTheDocument();
    expect(posted).toBe(false);
  });

  it("reports a rejected send without leaving the compose page", async () => {
    useMe({ permissions: ["mailer.add_global_message"] });
    listReturns();
    server.use(
      http.post(api("/api/mailer/messages"), () =>
        djangoValidation({ subject: ["Der Betreff ist zu lang."] }),
      ),
    );
    const { user } = renderRoute("/kompass/mailer/messages");
    await user.click(await screen.findByRole("button", { name: "Neue Nachricht" }));

    await screen.findByLabelText("Betreff");
    await user.type(screen.getByLabelText("Betreff"), "S");
    await user.type(screen.getByLabelText("Inhalt"), "I");
    await user.click(screen.getByRole("button", { name: "Senden" }));

    const confirmText = await screen.findByText("Nachricht jetzt an alle Empfänger*innen versenden?");
    await user.click(
      within(confirmText.closest(".modal") as HTMLElement).getByRole("button", {
        name: "Bestätigen",
      }),
    );

    expect(await screen.findAllByText("Der Betreff ist zu lang.")).not.toHaveLength(0);
    expect(screen.getByDisplayValue("S")).toBeInTheDocument();
  });

  /** Opens the compose page, fills subject and content and stages one file. */
  async function composeWithAttachment(user: ReturnType<typeof renderRoute>["user"]) {
    await user.click(await screen.findByRole("button", { name: "Neue Nachricht" }));
    await user.type(await screen.findByLabelText("Betreff"), "Sommerfahrt");
    await user.type(screen.getByLabelText("Inhalt"), "Bitte anmelden.");
    await user.click(screen.getByRole("tab", { name: "Anhänge" }));
    await user.click(await screen.findByRole("button", { name: "+ Anhang" }));
    const dialog = within(await screen.findByRole("dialog"));
    await user.upload(
      dialog.getByLabelText(/^Datei/),
      new File(["x"], "Programm.pdf", { type: "application/pdf" }),
    );
    await user.click(dialog.getByRole("button", { name: "Hinzufügen" }));
    expect(screen.getByText("(neu)")).toBeInTheDocument();
  }

  it("uploads an attachment staged while composing to the new draft", async () => {
    useMe({ permissions: ["mailer.add_global_message"] });
    listReturns();
    const calls: string[] = [];
    server.use(
      http.post(api("/api/mailer/messages"), () => {
        calls.push("create");
        return HttpResponse.json(MESSAGE);
      }),
      http.post(api("/api/mailer/messages/4/attachments"), async ({ request }) => {
        calls.push(`upload ${(await multipartFilenames(request)).join()}`);
        return HttpResponse.json({ id: 9, filename: "Programm.pdf", url: "/media/p.pdf" });
      }),
      http.get(api("/api/mailer/messages/4"), () => HttpResponse.json(MESSAGE)),
      http.get(api("/api/mailer/messages/4/attachments"), () =>
        HttpResponse.json([{ id: 9, filename: "Programm.pdf", url: "/media/p.pdf" }]),
      ),
    );
    const { user } = renderRoute("/kompass/mailer/messages");
    await composeWithAttachment(user);
    expect(calls).toEqual([]);

    await user.click(screen.getByRole("button", { name: "Als Entwurf speichern" }));
    expect(await screen.findByText("Als Entwurf gespeichert.")).toBeInTheDocument();
    expect(calls).toEqual(["create", "upload Programm.pdf"]);
    // On to the draft's own page.
    expect(await screen.findByRole("button", { name: "Bearbeiten" })).toBeInTheDocument();
  });

  it("sends only once the attachments are up", async () => {
    useMe({ permissions: ["mailer.add_global_message"] });
    listReturns();
    const calls: string[] = [];
    server.use(
      http.post(api("/api/mailer/messages"), () => {
        calls.push("create");
        return HttpResponse.json(MESSAGE);
      }),
      http.post(api("/api/mailer/messages/4/attachments"), () => {
        calls.push("upload");
        return HttpResponse.json({ id: 9, filename: "Programm.pdf", url: "/media/p.pdf" });
      }),
      http.post(api("/api/mailer/messages/4/submit"), () => {
        calls.push("submit");
        return HttpResponse.json({ ...MESSAGE, send_state: "queued" });
      }),
      http.get(api("/api/mailer/messages/4"), () => HttpResponse.json({ ...MESSAGE, sent: true })),
      http.get(api("/api/mailer/messages/4/attachments"), () => HttpResponse.json([])),
    );
    const { user } = renderRoute("/kompass/mailer/messages");
    await composeWithAttachment(user);

    await user.click(screen.getByRole("button", { name: "Senden" }));
    const confirmText = await screen.findByText("Nachricht jetzt an alle Empfänger*innen versenden?");
    await user.click(
      within(confirmText.closest(".modal") as HTMLElement).getByRole("button", {
        name: "Bestätigen",
      }),
    );
    expect(await screen.findByText("Nachricht wird versendet.")).toBeInTheDocument();
    expect(calls).toEqual(["create", "upload", "submit"]);
  });

  it("carries on from the created draft when an attachment fails to upload", async () => {
    useMe({ permissions: ["mailer.add_global_message"] });
    listReturns();
    let creates = 0;
    let submitted = false;
    server.use(
      http.post(api("/api/mailer/messages"), () => {
        creates += 1;
        return HttpResponse.json(MESSAGE);
      }),
      http.post(api("/api/mailer/messages/4/attachments"), () =>
        djangoValidation({ f: ["Die Datei ist zu groß."] }),
      ),
      http.post(api("/api/mailer/messages/4/submit"), () => {
        submitted = true;
        return HttpResponse.json({ ...MESSAGE, sent: true, result: "sent" });
      }),
      http.get(api("/api/mailer/messages/4"), () => HttpResponse.json(MESSAGE)),
      http.get(api("/api/mailer/messages/4/attachments"), () => HttpResponse.json([])),
    );
    const { user } = renderRoute("/kompass/mailer/messages");
    await composeWithAttachment(user);

    await user.click(screen.getByRole("button", { name: "Senden" }));
    const confirmText = await screen.findByText("Nachricht jetzt an alle Empfänger*innen versenden?");
    await user.click(
      within(confirmText.closest(".modal") as HTMLElement).getByRole("button", {
        name: "Bestätigen",
      }),
    );

    expect(await screen.findByText(/„Programm\.pdf“: Die Datei ist zu groß\./)).toBeInTheDocument();
    // The draft exists, so a retry happens on its page rather than creating a
    // second one; and nothing went out without its attachment.
    expect(await screen.findByRole("button", { name: "Bearbeiten" })).toBeInTheDocument();
    expect(creates).toBe(1);
    expect(submitted).toBe(false);
  });

  it("carries on from the created draft when the send is refused", async () => {
    useMe({ permissions: ["mailer.add_global_message"] });
    listReturns();
    let creates = 0;
    server.use(
      http.post(api("/api/mailer/messages"), () => {
        creates += 1;
        return HttpResponse.json(MESSAGE);
      }),
      http.post(api("/api/mailer/messages/4/submit"), () =>
        HttpResponse.json({ detail: "Keine Berechtigung zum Versenden." }, { status: 403 }),
      ),
      http.get(api("/api/mailer/messages/4"), () => HttpResponse.json(MESSAGE)),
      http.get(api("/api/mailer/messages/4/attachments"), () => HttpResponse.json([])),
    );
    const { user } = renderRoute("/kompass/mailer/messages");
    await user.click(await screen.findByRole("button", { name: "Neue Nachricht" }));
    await user.type(await screen.findByLabelText("Betreff"), "Sommerfahrt");
    await user.type(screen.getByLabelText("Inhalt"), "Bitte anmelden.");
    await user.click(screen.getByRole("button", { name: "Senden" }));
    const confirmText = await screen.findByText("Nachricht jetzt an alle Empfänger*innen versenden?");
    await user.click(
      within(confirmText.closest(".modal") as HTMLElement).getByRole("button", {
        name: "Bestätigen",
      }),
    );

    expect(await screen.findByRole("button", { name: "Bearbeiten" })).toBeInTheDocument();
    expect(creates).toBe(1);
  });

  it("asks before discarding a page whose only input is a staged attachment", async () => {
    useMe({ permissions: ["mailer.add_global_message"] });
    listReturns();
    const { user } = renderRoute("/kompass/mailer/messages");
    await user.click(await screen.findByRole("button", { name: "Neue Nachricht" }));
    await user.click(await screen.findByRole("tab", { name: "Anhänge" }));
    await user.click(await screen.findByRole("button", { name: "+ Anhang" }));
    const dialog = within(await screen.findByRole("dialog"));
    await user.upload(
      dialog.getByLabelText(/^Datei/),
      new File(["x"], "Programm.pdf", { type: "application/pdf" }),
    );
    await user.click(dialog.getByRole("button", { name: "Hinzufügen" }));

    await user.click(screen.getByRole("button", { name: "Abbrechen" }));
    expect(await screen.findByText("Änderungen verwerfen?")).toBeInTheDocument();
  });

  it("warns before the tab is closed only while there is unsaved input", async () => {
    useMe({ permissions: ["mailer.add_global_message"] });
    listReturns();
    const { user } = renderRoute("/kompass/mailer/messages");
    await user.click(await screen.findByRole("button", { name: "Neue Nachricht" }));
    const unload = () => {
      const e = new Event("beforeunload", { cancelable: true });
      window.dispatchEvent(e);
      return e.defaultPrevented;
    };
    expect(unload()).toBe(false);

    await user.type(await screen.findByLabelText("Betreff"), "Angefangen");
    expect(unload()).toBe(true);
  });

  it("refuses an attachment over the 10 MiB limit when it is picked", async () => {
    useMe({ permissions: ["mailer.add_global_message"] });
    listReturns();
    const { user } = renderRoute("/kompass/mailer/messages");
    await user.click(await screen.findByRole("button", { name: "Neue Nachricht" }));
    await user.click(await screen.findByRole("tab", { name: "Anhänge" }));
    await user.click(await screen.findByRole("button", { name: "+ Anhang" }));
    const dialog = within(await screen.findByRole("dialog"));
    const big = new File(["x"], "Video.mp4", { type: "video/mp4" });
    Object.defineProperty(big, "size", { value: 12.5 * 1024 * 1024 });
    await user.upload(dialog.getByLabelText(/^Datei/), big);

    expect(
      dialog.getByText("Die Datei ist 12,5 MiB groß; erlaubt sind höchstens 10 MiB."),
    ).toBeInTheDocument();
    expect(dialog.getByRole("button", { name: "Hinzufügen" })).toBeDisabled();
  });

  it("does not offer the compose page without the permission", async () => {
    useMe({ capabilities: NO_CAPABILITIES });
    listReturns();
    renderRoute("/kompass/mailer/messages/new");
    expect(
      await screen.findByText("Du darfst keine Nachrichten verfassen."),
    ).toBeInTheDocument();
    expect(screen.queryByLabelText("Betreff")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Senden" })).not.toBeInTheDocument();
  });

  it("offers editing, sending and deleting on an unsent message", async () => {
    detailReturns();
    const { user } = renderRoute("/kompass/mailer/messages/4");

    expect(await screen.findByRole("button", { name: "Bearbeiten" })).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /Aktionen/ }));
    expect(screen.getByRole("button", { name: "Versenden" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Löschen" })).toBeInTheDocument();
  });

  it("freezes a sent message", async () => {
    // As the API answers for a sent message: no change, still deletable.
    detailReturns({ sent: true, permissions: denying("change") });
    const { user } = renderRoute("/kompass/mailer/messages/4");
    await screen.findByText("Bitte anmelden.");
    expect(screen.queryByRole("button", { name: "Bearbeiten" })).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /Aktionen/ }));
    expect(screen.queryByRole("button", { name: "Versenden" })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Löschen" })).toBeInTheDocument();
  });

  it("sends an existing draft after confirmation", async () => {
    detailReturns();
    let submitted = false;
    server.use(
      http.post(api("/api/mailer/messages/4/submit"), () => {
        submitted = true;
        return HttpResponse.json({ ...MESSAGE, send_state: "queued" });
      }),
    );
    const { user } = renderRoute("/kompass/mailer/messages/4");
    await user.click(await screen.findByRole("button", { name: /Aktionen/ }));
    await user.click(screen.getByRole("button", { name: "Versenden" }));

    const confirmText = await screen.findByText("Nachricht jetzt an alle Empfänger*innen versenden?");
    await user.click(
      within(confirmText.closest(".modal") as HTMLElement).getByRole("button", {
        name: "Bestätigen",
      }),
    );
    await waitFor(() => expect(submitted).toBe(true));
    expect(await screen.findByText("Nachricht wird versendet.")).toBeInTheDocument();
  });

  it("offers a draft only the actions its permissions allow", async () => {
    detailReturns({ permissions: denying("send") });
    const { user } = renderRoute("/kompass/mailer/messages/4");
    await user.click(await screen.findByRole("button", { name: /Aktionen/ }));
    expect(screen.queryByRole("button", { name: "Versenden" })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Löschen" })).toBeInTheDocument();
  });

  it("offers no actions on a message the permissions refuse them for", async () => {
    detailReturns({ permissions: denying("change", "delete", "send") });
    renderRoute("/kompass/mailer/messages/4");
    await screen.findByText("Bitte anmelden.");
    expect(screen.queryByRole("button", { name: /Aktionen/ })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Bearbeiten" })).not.toBeInTheDocument();
  });

  it.each([
    [{ sent: true, send_state: "sent" }, "Nachricht versendet.", "Gesendet"],
    [{ send_state: "failed" }, "Die Nachricht konnte nicht versendet werden.", "Versand fehlgeschlagen"],
    [
      { sent: true, send_state: "partly_sent" },
      "Die Nachricht konnte nicht an alle Empfänger*innen versendet werden.",
      "Teilweise gesendet",
    ],
  ])("shows a message being sent until it is done: %o", async (then, text, badge) => {
    messageBase();
    server.use(
      sendingThen(then),
      http.get(api("/api/mailer/messages/4/attachments"), () => HttpResponse.json([])),
    );
    renderRoute("/kompass/mailer/messages/4");
    expect(await screen.findByText("Wird versendet")).toBeInTheDocument();
    expect(await screen.findByText(text, {}, { timeout: 3000 })).toBeInTheDocument();
    expect(screen.getByText(badge)).toBeInTheDocument();
  });

  it("shows a failed message as such, without reporting it again", async () => {
    detailReturns({ send_state: "failed" });
    renderRoute("/kompass/mailer/messages/4");
    expect(await screen.findByText("Versand fehlgeschlagen")).toBeInTheDocument();
    expect(screen.queryByText("Die Nachricht konnte nicht versendet werden.")).not.toBeInTheDocument();
  });

  it("looks at the list again until no message is being sent", async () => {
    messageBase();
    let loads = 0;
    server.use(
      http.get(api("/api/mailer/messages"), () =>
        HttpResponse.json([
          { ...MESSAGE_BRIEF, ...(loads++ === 0 ? { send_state: "queued" } : { sent: true, send_state: "sent" }) },
        ]),
      ),
    );
    renderRoute("/kompass/mailer/messages");
    expect(await screen.findByText("Wird versendet")).toBeInTheDocument();
    expect(await screen.findByText("Gesendet", {}, { timeout: 3000 })).toBeInTheDocument();
  });

  it("reports a refused send", async () => {
    detailReturns();
    server.use(
      http.post(api("/api/mailer/messages/4/submit"), () =>
        HttpResponse.json({ detail: "Es fehlen Empfänger." }, { status: 422 }),
      ),
    );
    const { user } = renderRoute("/kompass/mailer/messages/4");
    await user.click(await screen.findByRole("button", { name: /Aktionen/ }));
    await user.click(screen.getByRole("button", { name: "Versenden" }));
    const confirmText = await screen.findByText("Nachricht jetzt an alle Empfänger*innen versenden?");
    await user.click(
      within(confirmText.closest(".modal") as HTMLElement).getByRole("button", {
        name: "Bestätigen",
      }),
    );
    expect(await screen.findByText("Es fehlen Empfänger.")).toBeInTheDocument();
  });

  it("saves an inline edit of the message", async () => {
    detailReturns();
    let put: Record<string, unknown> | null = null;
    server.use(
      http.put(api("/api/mailer/messages/4"), async ({ request }) => {
        put = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json(MESSAGE);
      }),
    );
    const { user } = renderRoute("/kompass/mailer/messages/4");
    await user.click(await screen.findByRole("button", { name: "Bearbeiten" }));

    const subject = screen.getByDisplayValue("Sommerfahrt");
    await user.clear(subject);
    await user.type(subject, "Sommerfahrt 2026");
    await user.click(screen.getByRole("button", { name: "Speichern" }));

    await waitFor(() => expect(put).not.toBeNull());
    expect(put).toMatchObject({ subject: "Sommerfahrt 2026", to_groups: [5] });
    expect(await screen.findByText("Gespeichert.")).toBeInTheDocument();
  });

  it("reports a rejected inline save without leaving edit mode", async () => {
    detailReturns();
    server.use(
      http.put(api("/api/mailer/messages/4"), () =>
        djangoValidation({ content: ["Der Inhalt fehlt."] }),
      ),
    );
    const { user } = renderRoute("/kompass/mailer/messages/4");
    await user.click(await screen.findByRole("button", { name: "Bearbeiten" }));
    await user.click(screen.getByRole("button", { name: "Speichern" }));

    expect(await screen.findAllByText("Der Inhalt fehlt.")).not.toHaveLength(0);
    expect(screen.getByRole("button", { name: "Speichern" })).toBeInTheDocument();
  });

  it("shows the reply addresses and keeps them on save", async () => {
    detailReturns({
      reply_to: [{ id: 9, name: "Tobias Werner" }],
      reply_to_email_address: [{ id: 2, email: "jugend@example.org" }],
    });
    let patched: Record<string, unknown> | null = null;
    server.use(
      http.put(api("/api/mailer/messages/4"), async ({ request }) => {
        patched = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json(MESSAGE);
      }),
    );
    const { user } = renderRoute("/kompass/mailer/messages/4");
    expect(await screen.findByText("Tobias Werner")).toBeInTheDocument();
    expect(screen.getByText("jugend@example.org")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Bearbeiten" }));
    await user.click(screen.getByRole("button", { name: "Speichern" }));
    await waitFor(() => expect(patched).not.toBeNull());
    expect(patched).toMatchObject({ reply_to: [9], reply_to_email_address: [2] });
  });

  it("goes back from a message through the browser history", async () => {
    detailReturns();
    const back = vi.spyOn(history, "back").mockImplementation(() => {});
    const { user } = renderRoute("/kompass/mailer/messages/4");
    await user.click(await screen.findByRole("button", { name: "Zurück" }));
    expect(back).toHaveBeenCalled();
  });

  it("reports a refused delete and keeps the message", async () => {
    detailReturns();
    server.use(
      http.delete(api("/api/mailer/messages/4"), () =>
        HttpResponse.json({ detail: "Wird gerade gesendet." }, { status: 409 }),
      ),
    );
    const { user } = renderRoute("/kompass/mailer/messages/4");
    await user.click(await screen.findByRole("button", { name: /Aktionen/ }));
    await user.click(screen.getByRole("button", { name: "Löschen" }));
    await user.click(
      within(await screen.findByRole("dialog")).getByRole("button", { name: "Löschen" }),
    );
    expect(await screen.findByText("Wird gerade gesendet.")).toBeInTheDocument();
    expect(screen.queryByText("Nachricht gelöscht.")).not.toBeInTheDocument();
  });

  it("leaves edit mode on Abbrechen", async () => {
    detailReturns();
    const { user } = renderRoute("/kompass/mailer/messages/4");
    await user.click(await screen.findByRole("button", { name: "Bearbeiten" }));
    await user.click(screen.getByRole("button", { name: "Abbrechen" }));
    expect(screen.queryByDisplayValue("Sommerfahrt")).not.toBeInTheDocument();
  });

  it("deletes a draft once confirmed", async () => {
    detailReturns();
    let deleted = false;
    server.use(
      http.get(api("/api/mailer/messages"), () => HttpResponse.json([])),
      http.delete(api("/api/mailer/messages/4"), () => {
        deleted = true;
        return new HttpResponse(null, { status: 204 });
      }),
    );
    const { user } = renderRoute("/kompass/mailer/messages/4");
    await user.click(await screen.findByRole("button", { name: /Aktionen/ }));
    await user.click(screen.getByRole("button", { name: "Löschen" }));
    await user.click(
      within(await screen.findByRole("dialog")).getByRole("button", { name: "Löschen" }),
    );
    await waitFor(() => expect(deleted).toBe(true));
    expect(await screen.findByText("Nachricht gelöscht.")).toBeInTheDocument();
  });

  it("lists existing attachments and links them", async () => {
    detailReturns();
    server.use(
      http.get(api("/api/mailer/messages/4/attachments"), () =>
        HttpResponse.json([{ id: 8, filename: "Programm.pdf", url: "/media/programm.pdf" }]),
      ),
    );
    const { user } = renderRoute("/kompass/mailer/messages/4");
    await user.click(await screen.findByRole("tab", { name: "Anhänge" }));

    expect(await screen.findByRole("link", { name: "Programm.pdf" })).toHaveAttribute(
      "href",
      "http://localhost:8000/media/programm.pdf",
    );
  });

  it("says so when there are no attachments", async () => {
    detailReturns();
    const { user } = renderRoute("/kompass/mailer/messages/4");
    await user.click(await screen.findByRole("tab", { name: "Anhänge" }));
    expect(await screen.findByText("Keine Anhänge.")).toBeInTheDocument();
  });

  it("stages an attachment and uploads it only on save", async () => {
    detailReturns();
    let uploaded: string | undefined;
    server.use(
      http.put(api("/api/mailer/messages/4"), () => HttpResponse.json(MESSAGE)),
      http.post(api("/api/mailer/messages/4/attachments"), async ({ request }) => {
        [uploaded] = await multipartFilenames(request);
        return HttpResponse.json({ id: 9, filename: "Programm.pdf", url: "/media/p.pdf" });
      }),
    );
    const { user } = renderRoute("/kompass/mailer/messages/4");
    await user.click(await screen.findByRole("button", { name: "Bearbeiten" }));
    await user.click(screen.getByRole("tab", { name: "Anhänge" }));
    await user.click(await screen.findByRole("button", { name: "+ Anhang" }));

    const dialog = within(await screen.findByRole("dialog"));
    expect(dialog.getByRole("button", { name: "Hinzufügen" })).toBeDisabled();
    await user.upload(
      dialog.getByLabelText(/^Datei/),
      new File(["x"], "Programm.pdf", { type: "application/pdf" }),
    );
    await user.click(dialog.getByRole("button", { name: "Hinzufügen" }));

    expect(uploaded).toBeUndefined();
    expect(screen.getByText("(neu)")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Speichern" }));
    await waitFor(() => expect(uploaded).toBe("Programm.pdf"));
  });

  it("drops a staged attachment again without uploading it", async () => {
    detailReturns();
    const { user } = renderRoute("/kompass/mailer/messages/4");
    await user.click(await screen.findByRole("button", { name: "Bearbeiten" }));
    await user.click(screen.getByRole("tab", { name: "Anhänge" }));
    await user.click(await screen.findByRole("button", { name: "+ Anhang" }));

    const dialog = within(await screen.findByRole("dialog"));
    await user.upload(
      dialog.getByLabelText(/^Datei/),
      new File(["x"], "Falsch.pdf", { type: "application/pdf" }),
    );
    await user.click(dialog.getByRole("button", { name: "Abbrechen" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    expect(screen.queryByText(/Falsch\.pdf/)).not.toBeInTheDocument();
  });

  it("removes an existing attachment on save", async () => {
    detailReturns();
    let deleted = false;
    server.use(
      http.get(api("/api/mailer/messages/4/attachments"), () =>
        HttpResponse.json([{ id: 8, filename: "Alt.pdf", url: "/media/alt.pdf" }]),
      ),
      http.put(api("/api/mailer/messages/4"), () => HttpResponse.json(MESSAGE)),
      http.delete(api("/api/mailer/attachments/8"), () => {
        deleted = true;
        return new HttpResponse(null, { status: 204 });
      }),
    );
    const { user } = renderRoute("/kompass/mailer/messages/4");
    await user.click(await screen.findByRole("button", { name: "Bearbeiten" }));
    await user.click(screen.getByRole("tab", { name: "Anhänge" }));
    await user.click(await screen.findByRole("button", { name: "Entfernen" }));
    expect(deleted).toBe(false);

    await user.click(screen.getByRole("button", { name: "Speichern" }));
    await waitFor(() => expect(deleted).toBe(true));
  });

  it("shows the message's history on the Verlauf tab", async () => {
    detailReturns();
    server.use(
      http.get(api("/api/audit/actions"), () =>
        HttpResponse.json([{ name: "mailer.message.submitted", label: "Versendet", kind: "event" }]),
      ),
      http.get(api("/api/audit/history/mailer.message/4"), ({ request }) => {
        expect(new URL(request.url).searchParams.get("before_id")).toBeNull();
        return HttpResponse.json({
          items: [
            {
              id: 1,
              timestamp: "2026-01-02T10:00:00Z",
              kind: "event",
              action: "mailer.message.submitted",
              model: "mailer.message",
              object_id: "4",
              actor_id: 7,
              actor_label: "Hannah Beckers",
              client: "kompass",
              ip: "10.0.0.1",
              user_agent: "",
              request_id: "req-1",
              path: "/api/mailer/messages/4/submit",
              data: { ids: [5, 9] },
            },
          ],
          more: false,
        });
      }),
    );
    const { user } = renderRoute("/kompass/mailer/messages/4");
    await screen.findByText("Bitte anmelden.");
    await user.click(screen.getByRole("tab", { name: "Verlauf" }));
    expect(await screen.findByText("Versendet")).toBeInTheDocument();
    expect(screen.getByText("2 Einträge")).toBeInTheDocument();
    expect(screen.queryByText("IP")).not.toBeInTheDocument();
  });

  it("hides the Verlauf tab without the view_history flag", async () => {
    detailReturns({ permissions: denying("view_history") });
    renderRoute("/kompass/mailer/messages/4");
    await screen.findByText("Bitte anmelden.");
    expect(screen.queryByRole("tab", { name: "Verlauf" })).not.toBeInTheDocument();
  });

  it("shows the Verlauf tab via the view_history flag alone", async () => {
    // Without the change permission and without the audit capability.
    detailReturns({ permissions: denying("change") });
    server.use(
      http.get(api("/api/audit/actions"), () => HttpResponse.json([])),
      http.get(api("/api/audit/history/mailer.message/4"), () =>
        HttpResponse.json({ items: [], more: false }),
      ),
    );
    const { user } = renderRoute("/kompass/mailer/messages/4");
    await screen.findByText("Bitte anmelden.");
    await user.click(screen.getByRole("tab", { name: "Verlauf" }));
    expect(await screen.findByText("Keine Einträge.")).toBeInTheDocument();
  });
});

/* --- exhaustive field passes ---------------------------------------------- */

describe("mailer — remaining paths", () => {
  /** The message list, for the tests below that live outside its describe. */
  function messageListReturns(rows: unknown[] = [MESSAGE_BRIEF]) {
    messageBase();
    server.use(http.get(api("/api/mailer/messages"), () => HttpResponse.json(rows)));
  }

  it("opens a message from its row and shows an em dash for a missing author", async () => {
    messageListReturns();
    server.use(
      http.get(api("/api/mailer/messages/4"), () =>
        HttpResponse.json({ ...MESSAGE, created_by: null }),
      ),
      http.get(api("/api/mailer/messages/4/attachments"), () => HttpResponse.json([])),
    );
    const { user } = renderRoute("/kompass/mailer/messages");
    await user.click(await screen.findByText("Sommerfahrt"));

    expect(await screen.findByRole("button", { name: "Bearbeiten" })).toBeInTheDocument();
    // "Erstellt von" falls back to an em dash rather than showing "undefined".
    expect(screen.getAllByText("—").length).toBeGreaterThan(0);
  });

  it("reports a rejected save whose body is not JSON", async () => {
    messageBase();
    server.use(
      http.get(api("/api/mailer/messages/4"), () => HttpResponse.json(MESSAGE)),
      http.get(api("/api/mailer/messages/4/attachments"), () => HttpResponse.json([])),
      http.put(api("/api/mailer/messages/4"), () =>
        new HttpResponse("<html>500</html>", { status: 500 }),
      ),
    );
    const { user } = renderRoute("/kompass/mailer/messages/4");
    await user.click(await screen.findByRole("button", { name: "Bearbeiten" }));
    await user.click(screen.getByRole("button", { name: "Speichern" }));
    expect(
      await screen.findByText(/Serverfehler — die Aktion konnte nicht ausgeführt werden/),
    ).toBeInTheDocument();
  });

  it("closes the attachment dialog with × and clears a chosen file", async () => {
    messageBase();
    server.use(
      http.get(api("/api/mailer/messages/4"), () => HttpResponse.json(MESSAGE)),
      http.get(api("/api/mailer/messages/4/attachments"), () => HttpResponse.json([])),
    );
    const { user } = renderRoute("/kompass/mailer/messages/4");
    await user.click(await screen.findByRole("button", { name: "Bearbeiten" }));
    await user.click(screen.getByRole("tab", { name: "Anhänge" }));
    await user.click(await screen.findByRole("button", { name: "+ Anhang" }));

    const dialog = await screen.findByRole("dialog");
    const file = within(dialog).getByLabelText(/^Datei/);
    await user.upload(file, new File(["x"], "a.pdf", { type: "application/pdf" }));
    await user.upload(file, []);
    expect(within(dialog).getByRole("button", { name: "Hinzufügen" })).toBeDisabled();

    await user.click(within(dialog).getByRole("button", { name: "Schließen" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  });

  it("saves without uploading when an attachment row carries no file", async () => {
    messageBase();
    let uploaded = false;
    server.use(
      http.get(api("/api/mailer/messages/4"), () => HttpResponse.json(MESSAGE)),
      http.get(api("/api/mailer/messages/4/attachments"), () =>
        HttpResponse.json([{ id: 8, filename: "Alt.pdf", url: null }]),
      ),
      http.put(api("/api/mailer/messages/4"), () => HttpResponse.json(MESSAGE)),
      http.post(api("/api/mailer/messages/4/attachments"), () => {
        uploaded = true;
        return HttpResponse.json({ id: 9 });
      }),
    );
    const { user } = renderRoute("/kompass/mailer/messages/4");
    await user.click(await screen.findByRole("button", { name: "Bearbeiten" }));
    await user.click(screen.getByRole("tab", { name: "Anhänge" }));
    // A row the API returned without a URL still renders as staged.
    expect(await screen.findByText(/\(neu\)/)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Speichern" }));
    await waitFor(() =>
      expect(screen.getByRole("button", { name: "Bearbeiten" })).toBeInTheDocument(),
    );
    expect(uploaded).toBe(false);
  });

  it("opens an address from its row and closes the create modal with ×", async () => {
    useMe({ permissions: ["mailer.add_emailaddress"] });
    addressBase();
    server.use(
      http.get(api("/api/mailer/email-addresses"), () => HttpResponse.json([ADDRESS_BRIEF])),
      http.get(api("/api/mailer/email-addresses/2"), () => HttpResponse.json(ADDRESS)),
    );
    const { user } = renderRoute("/kompass/mailer/addresses");

    await user.click(await screen.findByRole("button", { name: "Neue Adresse" }));
    await user.click(
      within(await screen.findByRole("dialog")).getByRole("button", { name: "Schließen" }),
    );
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());

    await user.click(screen.getByText("jugend@example.org"));
    expect(await screen.findByRole("button", { name: "Bearbeiten" })).toBeInTheDocument();
  });
});

describe("mailer — every field", () => {
  it("Nachricht: carries every edited field into the PUT", async () => {
    messageBase();
    server.use(
      http.get(api("/api/mailer/messages/4"), () => HttpResponse.json(MESSAGE)),
      http.get(api("/api/mailer/messages/4/attachments"), () => HttpResponse.json([])),
    );
    let put: Record<string, unknown> | null = null;
    server.use(
      http.put(api("/api/mailer/messages/4"), async ({ request }) => {
        put = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json(MESSAGE);
      }),
    );
    const { user } = renderRoute("/kompass/mailer/messages/4");
    await user.click(await screen.findByRole("button", { name: "Bearbeiten" }));

    const panel = document.querySelector(".tab-panel:not([hidden])") as HTMLElement;
    await fillEveryField(user, panel);
    await pickEverySelect(user, panel);
    await user.click(screen.getByRole("button", { name: "Speichern" }));

    await waitFor(() => expect(put).not.toBeNull());
    expect(put).toMatchObject({ subject: "Text", content: "Text" });
  });

  it("Nachricht: shows an em dash for the optional fields left empty", async () => {
    messageBase();
    server.use(
      http.get(api("/api/mailer/messages/4"), () =>
        HttpResponse.json({
          ...MESSAGE,
          content: "",
          recipients: "",
          created_by: null,
          to_groups: [],
          to_members: [],
          to_freizeit: null,
          reply_to: [],
          reply_to_email_address: [],
        }),
      ),
      http.get(api("/api/mailer/messages/4/attachments"), () => HttpResponse.json([])),
    );
    renderRoute("/kompass/mailer/messages/4");
    await screen.findAllByText("Sommerfahrt");
    expect((document.querySelector("form") as HTMLElement).textContent).toContain("—");
  });

  it("Nachricht: fills every field of the compose form", async () => {
    useMe({ permissions: ["mailer.add_global_message"] });
    messageBase();
    server.use(http.get(api("/api/mailer/messages"), () => HttpResponse.json([])));
    let body: Record<string, unknown> | null = null;
    server.use(
      http.post(api("/api/mailer/messages"), async ({ request }) => {
        body = (await request.json()) as Record<string, unknown>;
        return djangoValidation({ subject: ["Stop."] });
      }),
    );
    const { user } = renderRoute("/kompass/mailer/messages");
    await user.click(await screen.findByRole("button", { name: "Neue Nachricht" }));

    const panel = (await screen.findByLabelText("Betreff")).closest(".tab-panel") as HTMLElement;
    await fillEveryField(user, panel);
    await pickEverySelect(user, panel);
    await user.click(screen.getByRole("button", { name: "Als Entwurf speichern" }));

    await waitFor(() => expect(body).not.toBeNull());
    expect(body).toMatchObject({
      subject: "Text",
      content: "Text",
      to_groups: [5],
      to_members: [7],
    });
  });

  it("E-Mail-Adresse: carries every edited field into the PUT", async () => {
    addressBase();
    server.use(
      http.get(api("/api/mailer/email-addresses/2"), () => HttpResponse.json(ADDRESS)),
    );
    let put: Record<string, unknown> | null = null;
    server.use(
      http.put(api("/api/mailer/email-addresses/2"), async ({ request }) => {
        put = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json(ADDRESS);
      }),
    );
    const { user } = renderRoute("/kompass/mailer/addresses/2");
    await user.click(await screen.findByRole("button", { name: "Bearbeiten" }));

    const form = document.querySelector("form") as HTMLElement;
    await fillEveryField(user, form);
    await pickEverySelect(user, form);
    await user.click(screen.getByRole("button", { name: "Speichern" }));

    await waitFor(() => expect(put).not.toBeNull());
    expect(put).toMatchObject({ name: "Text", internal_only: false });
  });

  it("E-Mail-Adresse: shows an em dash for the optional lists left empty", async () => {
    addressBase();
    server.use(
      http.get(api("/api/mailer/email-addresses/2"), () =>
        HttpResponse.json({
          ...ADDRESS,
          to_members: [],
          to_groups: [],
          allowed_senders: [],
        }),
      ),
    );
    renderRoute("/kompass/mailer/addresses/2");
    await screen.findAllByText("jugend");
    expect((document.querySelector("form") as HTMLElement).textContent).toContain("—");
  });

  it("E-Mail-Adresse: fills every field of the create form", async () => {
    useMe({ permissions: ["mailer.add_emailaddress"] });
    addressBase();
    server.use(http.get(api("/api/mailer/email-addresses"), () => HttpResponse.json([])));
    let body: Record<string, unknown> | null = null;
    server.use(
      http.post(api("/api/mailer/email-addresses"), async ({ request }) => {
        body = (await request.json()) as Record<string, unknown>;
        return djangoValidation({ name: ["Stop."] });
      }),
    );
    const { user } = renderRoute("/kompass/mailer/addresses");
    await user.click(await screen.findByRole("button", { name: "Neue Adresse" }));

    const dialog = await screen.findByRole("dialog");
    await fillEveryField(user, dialog);
    await pickEverySelect(user, dialog);
    await user.click(within(dialog).getByRole("button", { name: "Anlegen" }));

    await waitFor(() => expect(body).not.toBeNull());
    expect(body).toMatchObject({ name: "Text", internal_only: true });
  });
});
