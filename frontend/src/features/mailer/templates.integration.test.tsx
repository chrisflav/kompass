import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";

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
import { currentUrl, renderRoute, sortByEveryColumn } from "../../test/utils";

const dropdown = () => within(document.querySelector(".ms-dropdown") as HTMLElement);
const modal = () => within(document.querySelector(".modal") as HTMLElement);

const GROUPS = [
  { id: 5, name: "Klettergruppe" },
  { id: 6, name: "Boulderbande" },
];
const EXCURSIONS = [{ id: 3, code: "F26-01", name: "Skifreizeit" }];

const TEMPLATE = {
  id: 11,
  name: "Gruppenstunde fällt aus",
  subject: "{group} fällt aus",
  body: "Hallo {prename},\nheute keine {group}.",
  context_kind: "group",
  shared: false,
  archived: false,
  created_by: { id: 7, name: "Hannah Beckers" },
};
const SHARED = {
  id: 12,
  name: "Ausfahrt-Infos",
  subject: "Infos zu {excursion}",
  body: "Wir fahren nach {place}.",
  context_kind: "excursion",
  shared: true,
  archived: false,
  created_by: null,
};
const PLAIN = {
  id: 13,
  name: "Jahresversammlung",
  subject: "JVV",
  body: "Liebe {prename}",
  context_kind: "none",
  shared: false,
  archived: true,
  created_by: { id: 7, name: "Hannah Beckers" },
};

const PLACEHOLDERS = [
  {
    context_kind: "none",
    label: "Kein Objekt",
    placeholders: [{ name: "prename", label: "Vorname" }],
  },
  {
    context_kind: "group",
    label: "Gruppe",
    placeholders: [
      { name: "prename", label: "Vorname" },
      { name: "group", label: "Name der Gruppe" },
    ],
  },
  {
    context_kind: "excursion",
    label: "Ausfahrt",
    placeholders: [{ name: "excursion", label: "Name der Ausfahrt" }],
  },
];

function base() {
  server.use(
    http.get(api("/api/mailer/templates/placeholders"), () => HttpResponse.json(PLACEHOLDERS)),
    http.get(api("/api/members/groups"), () => HttpResponse.json(GROUPS)),
    http.get(api("/api/mailer/recipient-groups"), () => HttpResponse.json(GROUPS)),
    http.get(api("/api/members/excursions"), () => HttpResponse.json(EXCURSIONS)),
    http.get(api("/api/members/"), () => HttpResponse.json([])),
    http.get(api("/api/mailer/email-addresses"), () => HttpResponse.json([])),
  );
}

function templateReturns(template: Record<string, unknown>) {
  server.use(
    http.get(api(`/api/mailer/templates/${template.id}`), () => HttpResponse.json(template)),
  );
}

/* --- list ------------------------------------------------------------------ */

describe("mailer — Vorlagen list", () => {
  it("lists the shared and own templates and opens one", async () => {
    base();
    const seen: string[] = [];
    server.use(
      http.get(api("/api/mailer/templates"), ({ request }) => {
        seen.push(new URL(request.url).search);
        return HttpResponse.json([TEMPLATE, SHARED]);
      }),
    );
    templateReturns(TEMPLATE);
    const { user } = renderRoute("/kompass/mailer/templates");

    expect(await screen.findByText("Gruppenstunde fällt aus")).toBeInTheDocument();
    expect(screen.getByText("Geteilt")).toBeInTheDocument();
    expect(screen.getAllByText("Persönlich").length).toBeGreaterThan(0);
    expect(seen).toEqual(["?archived=false&others=false"]);
    await sortByEveryColumn(user);

    // The search and the "Bezug"/"Freigabe" filters narrow the list client-side.
    await user.type(screen.getByPlaceholderText("Suchen…"), "Gruppenstunde");
    expect(screen.queryByText("Ausfahrt-Infos")).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Filter zurücksetzen" }));

    await user.click(screen.getByText("Bezug:"));
    await user.click(dropdown().getByText("Gruppe"));
    expect(screen.getByText("Gruppenstunde fällt aus")).toBeInTheDocument();
    expect(screen.queryByText("Ausfahrt-Infos")).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Filter zurücksetzen" }));

    await user.click(screen.getByText("Freigabe:"));
    await user.click(dropdown().getByText("Geteilt"));
    expect(screen.queryByText("Gruppenstunde fällt aus")).not.toBeInTheDocument();
    expect(screen.getByText("Ausfahrt-Infos")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Filter zurücksetzen" }));

    // Archived ones and, for managers, the personal templates of others on request.
    await user.click(screen.getByRole("checkbox", { name: /Archivierte zeigen/ }));
    await user.click(screen.getByRole("checkbox", { name: /anderer zeigen/ }));
    await waitFor(() => expect(seen).toContain("?archived=true&others=true"));

    await user.click(screen.getByText("Gruppenstunde fällt aus"));
    await waitFor(() => expect(currentUrl()).toBe("/kompass/mailer/templates/11"));
  });

  it("marks archived templates and starts a new one", async () => {
    base();
    server.use(http.get(api("/api/mailer/templates"), () => HttpResponse.json([PLAIN])));
    const { user } = renderRoute("/kompass/mailer/templates");
    expect(await screen.findByText("Archiviert")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Neue Vorlage" }));
    await waitFor(() => expect(currentUrl()).toBe("/kompass/mailer/templates/new"));
  });

  it("offers others' personal templates to managers only", async () => {
    base();
    useMe({ capabilities: { ...DEFAULT_ME.capabilities, manage_mail_templates: false } });
    server.use(http.get(api("/api/mailer/templates"), () => HttpResponse.json([SHARED])));
    renderRoute("/kompass/mailer/templates");
    await screen.findByText("Ausfahrt-Infos");
    expect(screen.getByText("—")).toBeInTheDocument();
    expect(screen.queryByRole("checkbox", { name: /anderer zeigen/ })).not.toBeInTheDocument();
  });

  it("refuses whoever may not write messages", async () => {
    useMe({ capabilities: NO_CAPABILITIES });
    renderRoute("/kompass/mailer/templates");
    expect(await screen.findByText("Du darfst keine Nachrichten verfassen.")).toBeInTheDocument();
  });
});

/* --- editor ---------------------------------------------------------------- */

describe("mailer — Vorlage editor", () => {
  it("creates a shared template with the registry's placeholders as help", async () => {
    base();
    let body: Record<string, unknown> | null = null;
    server.use(
      http.post(api("/api/mailer/templates"), async ({ request }) => {
        body = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json({ ...TEMPLATE, id: 20 });
      }),
    );
    templateReturns({ ...TEMPLATE, id: 20 });
    const { user } = renderRoute("/kompass/mailer/templates/new");

    await user.type(await screen.findByLabelText(/^Name/), "Absage");
    await user.selectOptions(screen.getByLabelText(/^Bezug/), "group");
    expect(await screen.findByText("{group}")).toBeInTheDocument();
    expect(screen.getByText("Name der Gruppe")).toBeInTheDocument();
    await user.type(screen.getByLabelText("Betreff"), "Heute frei");
    await user.type(screen.getByLabelText("Text"), "Hallo");
    await user.click(screen.getByRole("checkbox", { name: /Geteilt/ }));
    // A new template is not archived yet, so there is nothing to tick.
    expect(screen.queryByRole("checkbox", { name: /Archiviert/ })).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Speichern" }));

    await waitFor(() => expect(currentUrl()).toBe("/kompass/mailer/templates/20"));
    expect(body).toEqual({
      name: "Absage",
      subject: "Heute frei",
      body: "Hallo",
      context_kind: "group",
      shared: true,
      archived: false,
    });
    expect(await screen.findByText("Vorlage gespeichert.")).toBeInTheDocument();
  });

  it("offers no sharing without mail_templates.manage", async () => {
    base();
    useMe({ capabilities: { ...DEFAULT_ME.capabilities, manage_mail_templates: false } });
    renderRoute("/kompass/mailer/templates/new");
    await screen.findByLabelText(/^Name/);
    expect(screen.queryByRole("checkbox", { name: /Geteilt/ })).not.toBeInTheDocument();
  });

  it("always sends archived on save, and archives on request", async () => {
    base();
    templateReturns(TEMPLATE);
    const bodies: Record<string, unknown>[] = [];
    server.use(
      http.put(api("/api/mailer/templates/11"), async ({ request }) => {
        bodies.push((await request.json()) as Record<string, unknown>);
        return HttpResponse.json(TEMPLATE);
      }),
    );
    const { user } = renderRoute("/kompass/mailer/templates/11");

    await user.clear(await screen.findByLabelText(/^Name/));
    await user.type(screen.getByLabelText(/^Name/), "Neu");
    await user.click(screen.getByRole("button", { name: "Speichern" }));
    await waitFor(() => expect(bodies).toHaveLength(1));
    expect(bodies[0]).toMatchObject({ name: "Neu", archived: false, shared: false });

    await user.click(screen.getByRole("checkbox", { name: /Archiviert/ }));
    await user.click(screen.getByRole("button", { name: "Speichern" }));
    await waitFor(() => expect(bodies).toHaveLength(2));
    expect(bodies[1]).toMatchObject({ archived: true });
  });

  it("keeps an archived template archived when it is saved", async () => {
    base();
    templateReturns(PLAIN);
    let body: Record<string, unknown> | null = null;
    server.use(
      http.put(api("/api/mailer/templates/13"), async ({ request }) => {
        body = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json(PLAIN);
      }),
    );
    const { user } = renderRoute("/kompass/mailer/templates/13");
    await user.click(await screen.findByRole("button", { name: "Speichern" }));
    await waitFor(() => expect(body).toMatchObject({ archived: true, context_kind: "none" }));
  });

  it("shows the server's verdict under the field", async () => {
    base();
    templateReturns(TEMPLATE);
    server.use(
      http.put(api("/api/mailer/templates/11"), () =>
        djangoValidation({ body: ["Unbekannter Platzhalter {gruppe}."] }),
      ),
    );
    const { user } = renderRoute("/kompass/mailer/templates/11");
    await user.click(await screen.findByRole("button", { name: "Speichern" }));
    expect(
      (await screen.findAllByText("Unbekannter Platzhalter {gruppe}.")).length,
    ).toBeGreaterThan(0);
  });

  it("reports a save that never reached the server, without touching field errors", async () => {
    base();
    templateReturns(TEMPLATE);
    server.use(http.put(api("/api/mailer/templates/11"), () => HttpResponse.error()));
    const { user } = renderRoute("/kompass/mailer/templates/11");
    await user.click(await screen.findByRole("button", { name: "Speichern" }));
    expect(await screen.findByText(/Keine Verbindung zum Server/)).toBeInTheDocument();
    // Not an ApiError, so there is no per-field verdict to show instead.
    expect(screen.queryByText(/Unbekannter Platzhalter/)).not.toBeInTheDocument();
  });

  it("leaves no placeholders listed for a kind the registry does not cover", async () => {
    // `excursion_invitation` is one of the four context kinds the form
    // offers, but the fixture answer from the registry only names "none",
    // "group" and "excursion" — the shape of a kind nobody has used yet.
    base();
    const { user } = renderRoute("/kompass/mailer/templates/new");
    await user.selectOptions(await screen.findByLabelText(/^Bezug/), "excursion_invitation");
    const section = await screen.findByRole("region", { name: "Platzhalter" });
    const placeholders = within(section);
    // The explanatory paragraph is always there; only the list of actual
    // placeholders (one <dt>/<dd> pair each) is empty for an uncovered kind.
    await placeholders.findByText(/Andere Namen in geschweiften Klammern/);
    expect(section.querySelectorAll("dt")).toHaveLength(0);
  });

  it("shows a template the user may not change read-only", async () => {
    base();
    useMe({ capabilities: { ...DEFAULT_ME.capabilities, manage_mail_templates: false } });
    templateReturns({ ...SHARED, permissions: denying("change", "delete") });
    renderRoute("/kompass/mailer/templates/12");
    expect(await screen.findByLabelText(/^Name/)).toBeDisabled();
    expect(screen.getByRole("checkbox", { name: /Geteilt/ })).toBeDisabled();
    expect(screen.queryByRole("button", { name: "Speichern" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Löschen" })).not.toBeInTheDocument();
  });

  it("deletes (or archives) a template after asking", async () => {
    base();
    templateReturns(TEMPLATE);
    let deleted = false;
    server.use(
      http.delete(api("/api/mailer/templates/11"), () => {
        deleted = true;
        return new HttpResponse(null, { status: 204 });
      }),
      http.get(api("/api/mailer/templates"), () => HttpResponse.json([])),
    );
    const { user } = renderRoute("/kompass/mailer/templates/11");
    await user.click(await screen.findByRole("button", { name: "Löschen" }));
    await user.click(modal().getByRole("button", { name: "Löschen" }));
    await waitFor(() => expect(deleted).toBe(true));
    await waitFor(() => expect(currentUrl()).toBe("/kompass/mailer/templates"));
    expect(await screen.findByText("Vorlage entfernt.")).toBeInTheDocument();
  });

  it("reports a failed deletion", async () => {
    base();
    templateReturns(TEMPLATE);
    server.use(
      http.delete(api("/api/mailer/templates/11"), () =>
        HttpResponse.json({ detail: "Nicht erlaubt." }, { status: 403 }),
      ),
    );
    const { user } = renderRoute("/kompass/mailer/templates/11");
    await user.click(await screen.findByRole("button", { name: "Löschen" }));
    await user.click(modal().getByRole("button", { name: "Löschen" }));
    expect(await screen.findByText("Dazu fehlt dir die Berechtigung.")).toBeInTheDocument();
    expect(currentUrl()).toBe("/kompass/mailer/templates/11");
  });

  it("does nothing when the deletion is declined", async () => {
    base();
    templateReturns(TEMPLATE);
    let deleted = false;
    server.use(
      http.delete(api("/api/mailer/templates/11"), () => {
        deleted = true;
        return new HttpResponse(null, { status: 204 });
      }),
    );
    const { user } = renderRoute("/kompass/mailer/templates/11");
    await user.click(await screen.findByRole("button", { name: "Löschen" }));
    await user.click(modal().getByRole("button", { name: "Abbrechen" }));
    expect(deleted).toBe(false);
    expect(currentUrl()).toBe("/kompass/mailer/templates/11");
  });

  it("previews the saved template against a sample group", async () => {
    base();
    templateReturns(TEMPLATE);
    let body: Record<string, unknown> | null = null;
    server.use(
      http.post(api("/api/mailer/templates/11/render"), async ({ request }) => {
        body = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json({ subject: "Klettergruppe fällt aus", body: "Hallo {prename}" });
      }),
    );
    const { user } = renderRoute("/kompass/mailer/templates/11");
    const preview = within(await screen.findByRole("region", { name: "Vorschau" }));
    expect(preview.getByRole("button", { name: "Vorschau anzeigen" })).toBeDisabled();
    await user.click(preview.getByRole("button", { name: /^Gruppe wählen…/  }));
    await user.click(dropdown().getByRole("button", { name: "Klettergruppe" }));
    await user.click(preview.getByRole("button", { name: "Vorschau anzeigen" }));
    expect(await preview.findByText("Klettergruppe fällt aus")).toBeInTheDocument();
    expect(preview.getByText("Hallo {prename}")).toBeInTheDocument();
    expect(body).toEqual({ group_id: 5 });
  });

  it("offers the groups one may address, as the render accepts them", async () => {
    base();
    templateReturns(TEMPLATE);
    // Viewable and addressable groups differ: the picker takes the latter.
    server.use(
      http.get(api("/api/members/groups"), () => HttpResponse.json([GROUPS[1]])),
      http.get(api("/api/mailer/recipient-groups"), () => HttpResponse.json([GROUPS[0]])),
    );
    const { user } = renderRoute("/kompass/mailer/templates/11");
    const preview = within(await screen.findByRole("region", { name: "Vorschau" }));
    await user.click(preview.getByRole("button", { name: /^Gruppe wählen…/ }));
    expect(await dropdown().findByRole("button", { name: "Klettergruppe" })).toBeInTheDocument();
    expect(dropdown().queryByRole("button", { name: "Boulderbande" })).not.toBeInTheDocument();
  });

  it("previews a template without an object, and reports a failed render", async () => {
    base();
    templateReturns(PLAIN);
    server.use(
      http.post(api("/api/mailer/templates/13/render"), () =>
        HttpResponse.json({ detail: "Vorlage fehlerhaft." }, { status: 422 }),
      ),
    );
    const { user } = renderRoute("/kompass/mailer/templates/13");
    await user.click(await screen.findByRole("button", { name: "Vorschau anzeigen" }));
    expect(await screen.findByText("Vorlage fehlerhaft.")).toBeInTheDocument();
  });

  it("refuses whoever may not write messages", async () => {
    useMe({ capabilities: NO_CAPABILITIES });
    renderRoute("/kompass/mailer/templates/11");
    expect(await screen.findByText("Du darfst keine Nachrichten verfassen.")).toBeInTheDocument();
  });
});

/* --- composer picker ------------------------------------------------------- */

describe("mailer — Vorlage im Composer", () => {
  const MESSAGE = {
    id: 4,
    subject: "x",
    content: "y",
    sent: false,
    recipients: "",
    created_by: null,
    to_groups: [],
    to_members: [],
    to_freizeit: null,
    reply_to: [],
    reply_to_email_address: [],
    attachments: [],
    template: { id: 11, name: "Gruppenstunde fällt aus" },
    personalised: false,
    permissions: denying("view_history"),
  };

  it("fills the draft from a template and the single group it goes to", async () => {
    base();
    let rendered: Record<string, unknown> | null = null;
    let posted: Record<string, unknown> | null = null;
    server.use(
      http.get(api("/api/mailer/templates"), () => HttpResponse.json([TEMPLATE, SHARED])),
      http.post(api("/api/mailer/templates/11/render"), async ({ request }) => {
        rendered = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json({
          subject: "Klettergruppe fällt aus, und zwar heute leider ganz und gar ohne Ersatz",
          body: "Hallo {prename},\nheute keine Klettergruppe.",
        });
      }),
      http.post(api("/api/mailer/messages"), async ({ request }) => {
        posted = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json(MESSAGE);
      }),
      http.get(api("/api/mailer/messages/4"), () => HttpResponse.json(MESSAGE)),
      http.get(api("/api/mailer/messages/4/attachments"), () => HttpResponse.json([])),
    );
    const { user } = renderRoute("/kompass/mailer/messages/new");

    await user.click(await screen.findByRole("button", { name: "+ Gruppe hinzufügen" }));
    await user.click(dropdown().getByRole("button", { name: "Klettergruppe" }));
    await user.click(screen.getByRole("button", { name: /^Vorlage wählen…/  }));
    expect(dropdown().getByRole("button", { name: "Ausfahrt-Infos (Ausfahrt)" })).toBeInTheDocument();
    await user.click(
      dropdown().getByRole("button", { name: "Gruppenstunde fällt aus (Gruppe)" }),
    );
    // The group comes from the recipients (named once the dialog's list loads).
    await waitFor(() => expect(screen.getAllByText("Klettergruppe").length).toBeGreaterThan(1));
    await user.click(screen.getByRole("button", { name: "Einsetzen" }));

    await waitFor(() => expect(rendered).toEqual({ group_id: 5 }));
    // Longer than the old limit of 50 characters, and kept whole.
    expect(screen.getByLabelText("Betreff")).toHaveValue(
      "Klettergruppe fällt aus, und zwar heute leider ganz und gar ohne Ersatz",
    );
    expect(screen.getByText("71/255 Zeichen")).toBeInTheDocument();
    expect(screen.getByLabelText("Inhalt")).toHaveValue(
      "Hallo {prename},\nheute keine Klettergruppe.",
    );

    await user.click(screen.getByRole("button", { name: "Als Entwurf speichern" }));
    await waitFor(() => expect(posted).toMatchObject({ template: 11, to_groups: [5] }));
  });

  it("keeps a rendered subject past the limit whole and asks to shorten it", async () => {
    base();
    let posted = false;
    server.use(
      http.get(api("/api/mailer/templates"), () => HttpResponse.json([PLAIN])),
      http.post(api("/api/mailer/templates/13/render"), () =>
        HttpResponse.json({ subject: "→".repeat(260), body: "Hallo" }),
      ),
      http.post(api("/api/mailer/messages"), () => {
        posted = true;
        return HttpResponse.json(MESSAGE);
      }),
    );
    const { user } = renderRoute("/kompass/mailer/messages/new");
    await user.click(await screen.findByRole("button", { name: /^Vorlage wählen…/ }));
    await user.click(dropdown().getByRole("button", { name: "Jahresversammlung (Ohne Bezug)" }));
    await user.click(screen.getByRole("button", { name: "Einsetzen" }));
    expect(
      await screen.findByText(
        "Der Betreff ist länger als 255 Zeichen. Bitte kürze ihn vor dem Senden.",
      ),
    ).toBeInTheDocument();
    expect(screen.getByLabelText("Betreff")).toHaveValue("→".repeat(260));
    expect(
      screen.getByText(
        "5 Zeichen zu viel: Der Betreff darf höchstens 255 Zeichen lang sein.",
      ),
    ).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Als Entwurf speichern" }));
    expect(
      await screen.findByText("Der Betreff darf höchstens 255 Zeichen lang sein."),
    ).toBeInTheDocument();
    expect(posted).toBe(false);
  });

  it("asks before replacing typed text, and leaves it on no", async () => {
    base();
    let rendered = 0;
    server.use(
      http.get(api("/api/mailer/templates"), () => HttpResponse.json([PLAIN])),
      http.post(api("/api/mailer/templates/13/render"), () => {
        rendered += 1;
        return HttpResponse.json({ subject: "JVV", body: "Liebe {prename}" });
      }),
    );
    const { user } = renderRoute("/kompass/mailer/messages/new");
    await user.type(await screen.findByLabelText("Betreff"), "Eigenes");
    await user.click(screen.getByRole("button", { name: /^Vorlage wählen…/  }));
    await user.click(dropdown().getByRole("button", { name: "Jahresversammlung (Ohne Bezug)" }));

    await user.click(screen.getByRole("button", { name: "Einsetzen" }));
    await user.click(modal().getByRole("button", { name: "Abbrechen" }));
    expect(screen.getByLabelText("Betreff")).toHaveValue("Eigenes");

    await user.click(screen.getByRole("button", { name: "Einsetzen" }));
    await user.click(modal().getByRole("button", { name: "Bestätigen" }));
    await waitFor(() => expect(screen.getByLabelText("Betreff")).toHaveValue("JVV"));
    expect(rendered).toBe(1);
  });

  it("asks for the excursion when the message goes to none", async () => {
    base();
    let rendered: Record<string, unknown> | null = null;
    server.use(
      http.get(api("/api/mailer/templates"), () => HttpResponse.json([SHARED])),
      http.post(api("/api/mailer/templates/12/render"), async ({ request }) => {
        rendered = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json({ detail: "Keine Berechtigung." }, { status: 422 });
      }),
    );
    const { user } = renderRoute("/kompass/mailer/messages/new");
    await user.click(await screen.findByRole("button", { name: /^Vorlage wählen…/  }));
    await user.click(dropdown().getByRole("button", { name: "Ausfahrt-Infos (Ausfahrt)" }));
    expect(screen.getByRole("button", { name: "Einsetzen" })).toBeDisabled();
    await user.click(screen.getByRole("button", { name: /^Ausfahrt wählen…/  }));
    await user.click(dropdown().getByRole("button", { name: "F26-01 · Skifreizeit" }));
    await user.click(screen.getByRole("button", { name: "Einsetzen" }));
    await waitFor(() => expect(rendered).toEqual({ excursion_id: 3 }));
    expect(await screen.findByText("Keine Berechtigung.")).toBeInTheDocument();
    expect(screen.getByLabelText("Betreff")).toHaveValue("");
  });

  it("comes from an excursion addressed to it, with its templates", async () => {
    base();
    const seen: string[] = [];
    let rendered: Record<string, unknown> | null = null;
    server.use(
      http.get(api("/api/mailer/templates"), ({ request }) => {
        seen.push(new URL(request.url).search);
        return HttpResponse.json([SHARED]);
      }),
      http.post(api("/api/mailer/templates/12/render"), async ({ request }) => {
        rendered = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json({ subject: "Infos zu Skifreizeit", body: "Wir fahren." });
      }),
    );
    const { user } = renderRoute("/kompass/mailer/messages/new?excursion=3");
    await user.click(await screen.findByRole("button", { name: /^Vorlage wählen…/  }));
    await user.click(dropdown().getByRole("button", { name: "Ausfahrt-Infos" }));
    await user.click(screen.getByRole("button", { name: "Einsetzen" }));
    await waitFor(() => expect(rendered).toEqual({ excursion_id: 3 }));
    expect(seen).toEqual(["?context_kind=excursion"]);
    expect(await screen.findByDisplayValue("Infos zu Skifreizeit")).toBeInTheDocument();
  });

  it("names the template in the message and keeps it on edit", async () => {
    base();
    let body: Record<string, unknown> | null = null;
    server.use(
      http.get(api("/api/mailer/messages/4"), () => HttpResponse.json(MESSAGE)),
      http.get(api("/api/mailer/messages/4/attachments"), () => HttpResponse.json([])),
      http.put(api("/api/mailer/messages/4"), async ({ request }) => {
        body = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json(MESSAGE);
      }),
    );
    const { user } = renderRoute("/kompass/mailer/messages/4");
    expect(await screen.findByText("Gruppenstunde fällt aus")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Bearbeiten" }));
    await user.click(screen.getByRole("button", { name: "Speichern" }));
    await waitFor(() => expect(body).toMatchObject({ template: 11 }));
  });

  it("saves the excursion of \"Mail an Teilnehmende\" with the message", async () => {
    base();
    let posted: Record<string, unknown> | null = null;
    server.use(
      http.get(api("/api/mailer/templates"), () => HttpResponse.json([SHARED])),
      http.post(api("/api/mailer/templates/12/render"), () =>
        HttpResponse.json({ subject: "Infos zu Skifreizeit", body: "Hallo {prename}" }),
      ),
      http.post(api("/api/mailer/messages"), async ({ request }) => {
        posted = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json(MESSAGE);
      }),
      http.get(api("/api/mailer/messages/4"), () => HttpResponse.json(MESSAGE)),
      http.get(api("/api/mailer/messages/4/attachments"), () => HttpResponse.json([])),
    );
    const { user } = renderRoute("/kompass/mailer/messages/new?excursion=3");
    await user.click(await screen.findByRole("button", { name: /^Vorlage wählen…/ }));
    await user.click(dropdown().getByRole("button", { name: "Ausfahrt-Infos" }));
    await user.click(screen.getByRole("button", { name: "Einsetzen" }));
    expect(await screen.findByDisplayValue("Infos zu Skifreizeit")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Als Entwurf speichern" }));
    await waitFor(() => expect(posted).toMatchObject({ to_freizeit: 3, template: 12 }));
  });

  it("lets the object taken from the recipients be cleared", async () => {
    base();
    server.use(http.get(api("/api/mailer/templates"), () => HttpResponse.json([TEMPLATE])));
    const { user } = renderRoute("/kompass/mailer/messages/new");
    await user.click(await screen.findByRole("button", { name: "+ Gruppe hinzufügen" }));
    await user.click(dropdown().getByRole("button", { name: "Klettergruppe" }));
    await user.click(screen.getByRole("button", { name: /^Vorlage wählen…/ }));
    await user.click(
      dropdown().getByRole("button", { name: "Gruppenstunde fällt aus (Gruppe)" }),
    );
    expect(screen.getByRole("button", { name: "Einsetzen" })).toBeEnabled();
    // The group picker shows the group of the recipients: clear it.
    await user.click(await screen.findByRole("button", { name: /^Klettergruppe\s*▾/ }));
    await user.click(dropdown().getByRole("button", { name: "Gruppe wählen…" }));
    expect(screen.getByRole("button", { name: "Einsetzen" })).toBeDisabled();
  });

  it("drops the template when its whole text is replaced, and warns before sending it", async () => {
    base();
    let posted: Record<string, unknown> | null = null;
    server.use(
      http.get(api("/api/mailer/templates"), () => HttpResponse.json([PLAIN])),
      http.post(api("/api/mailer/templates/13/render"), () =>
        HttpResponse.json({ subject: "JVV", body: "Liebe {prename}" }),
      ),
      http.post(api("/api/mailer/messages"), async ({ request }) => {
        posted = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json(MESSAGE);
      }),
      http.post(api("/api/mailer/messages/4/submit"), () =>
        HttpResponse.json({ ...MESSAGE, send_state: "queued" }),
      ),
      http.get(api("/api/mailer/messages/4"), () => HttpResponse.json(MESSAGE)),
      http.get(api("/api/mailer/messages/4/attachments"), () => HttpResponse.json([])),
    );
    const { user } = renderRoute("/kompass/mailer/messages/new");
    await user.click(await screen.findByRole("button", { name: /^Vorlage wählen…/ }));
    await user.click(dropdown().getByRole("button", { name: "Jahresversammlung (Ohne Bezug)" }));
    await user.click(screen.getByRole("button", { name: "Einsetzen" }));
    const content = await screen.findByDisplayValue("Liebe {prename}");

    // Personalised: {prename} is filled in, so sending asks the plain question.
    await user.click(screen.getByRole("button", { name: "Senden" }));
    expect(
      modal().getByText("Nachricht jetzt an alle Empfänger*innen versenden?"),
    ).toBeInTheDocument();
    await user.click(modal().getByRole("button", { name: "Abbrechen" }));

    // Editing part of the text keeps the template.
    fireEvent.change(content, { target: { value: "Liebe {prename}, hallo {excursion}" } });
    await user.click(screen.getByRole("button", { name: "Senden" }));
    expect(
      modal().getByText(/Platzhalter, die nicht ersetzt werden: \{excursion\}\./),
    ).toBeInTheDocument();
    await user.click(modal().getByRole("button", { name: "Abbrechen" }));

    // Replacing all of it makes the message the user's own: {prename} stays as written.
    fireEvent.change(content, { target: { value: "Hallo {prename} und {prename}" } });
    await user.click(screen.getByRole("button", { name: "Senden" }));
    expect(
      modal().getByText(/Platzhalter, die nicht ersetzt werden: \{prename\}\./),
    ).toBeInTheDocument();
    await user.click(modal().getByRole("button", { name: "Bestätigen" }));
    await waitFor(() => expect(posted).toMatchObject({ template: null }));
  });

  it("warns before sending a saved draft with placeholders that stay as written", async () => {
    base();
    let submitted = false;
    server.use(
      http.get(api("/api/mailer/messages/4"), () =>
        HttpResponse.json({ ...MESSAGE, content: "Hallo {name}", template: null }),
      ),
      http.get(api("/api/mailer/messages/4/attachments"), () => HttpResponse.json([])),
      http.post(api("/api/mailer/messages/4/submit"), () => {
        submitted = true;
        return HttpResponse.json({ ...MESSAGE, send_state: "queued" });
      }),
    );
    const { user } = renderRoute("/kompass/mailer/messages/4");
    await user.click(await screen.findByRole("button", { name: /Aktionen/ }));
    await user.click(screen.getByRole("button", { name: "Versenden" }));
    expect(modal().getByText(/nicht ersetzt werden: \{name\}\./)).toBeInTheDocument();
    await user.click(modal().getByRole("button", { name: "Bestätigen" }));
    await waitFor(() => expect(submitted).toBe(true));
  });

  it("does not name somebody else's personal template", async () => {
    base();
    server.use(
      http.get(api("/api/mailer/messages/4"), () =>
        HttpResponse.json({
          ...MESSAGE,
          content: "Hallo {prename}",
          template: { id: 11, name: null },
          personalised: true,
        }),
      ),
      http.get(api("/api/mailer/messages/4/attachments"), () => HttpResponse.json([])),
    );
    renderRoute("/kompass/mailer/messages/4");
    expect(await screen.findByText("Persönliche Vorlage · personalisiert")).toBeInTheDocument();
  });
});

describe("mailer — Vorlage editor, unsaved input", () => {
  it("asks before leaving with unsaved changes, and not after saving", async () => {
    base();
    server.use(
      http.put(api("/api/mailer/templates/11"), async ({ request }) =>
        HttpResponse.json({ ...TEMPLATE, ...((await request.json()) as object) }),
      ),
    );
    templateReturns({ ...TEMPLATE, permissions: { change: true, delete: true } });
    const { user } = renderRoute("/kompass/mailer/templates/11");
    await user.type(await screen.findByLabelText(/^Name/), "!");

    await user.click(screen.getByRole("button", { name: "Zurück" }));
    expect(modal().getByText("Änderungen verwerfen?")).toBeInTheDocument();
    await user.click(modal().getByRole("button", { name: "Abbrechen" }));
    expect(currentUrl()).toBe("/kompass/mailer/templates/11");

    await user.click(screen.getByRole("button", { name: "Speichern" }));
    expect(await screen.findByText("Vorlage gespeichert.")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Zurück" }));
    await waitFor(() => expect(currentUrl()).toBe("/kompass/mailer/templates"));
  });
});
