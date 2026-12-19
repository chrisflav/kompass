import { screen, waitFor, within } from "@testing-library/react";
import type { UserEvent } from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import {
  api,
  DEFAULT_ME,
  http,
  HttpResponse,
  memberRefsFrom,
  NO_CAPABILITIES,
  server,
  useMe,
} from "../../test/server";
import { formatDateTime } from "../../components/ui";
import { renderWithApp } from "../../test/utils";
import { ExcursionRegistrationTab } from "./ExcursionRegistration";

const BASE = "/api/members/excursions/3";
const SETTINGS = {
  open: true,
  deadline: null,
  effective_deadline: "2026-02-14T08:00:00Z",
  capacity: 12,
  question: "Essenswünsche?",
  consent_text: "",
  registered: 2,
  full: false,
};
const INVITATIONS = [
  {
    id: 71,
    member: { id: 42, name: "Anna Ärmel" },
    status: "registered",
    sent_at: "2026-01-10T09:00:00Z",
    responded_at: "2026-01-11T09:00:00Z",
    answer: "vegetarisch",
    consent_at: "2026-01-11T09:00:00Z",
    created_by: null,
  },
  {
    id: 72,
    member: { id: 43, name: "Mila Nowak" },
    status: "pending",
    sent_at: null,
    responded_at: null,
    answer: "",
    created_by: null,
  },
  {
    id: 73,
    member: { id: 44, name: "Olaf Ohne" },
    status: "declined",
    sent_at: null,
    responded_at: null,
    answer: "",
    created_by: null,
  },
];
const MEMBERS = [
  { id: 43, name: "Mila Nowak" },
  { id: 45, name: "Paul Pause" },
];
const TEMPLATES = [{ id: 9, name: "Einladung Hüttentour", context_kind: "excursion_invitation" }];

function returns(settings: Record<string, unknown> = {}, invitations: unknown[] = INVITATIONS) {
  server.use(
    http.get(api(`${BASE}/registration`), () => HttpResponse.json({ ...SETTINGS, ...settings })),
    http.get(api(`${BASE}/invitations`), () => HttpResponse.json(invitations)),
    http.get(api("/api/mailer/recipient-groups"), () =>
      HttpResponse.json([{ id: 5, name: "Klettergruppe" }]),
    ),
    http.get(api("/api/members/note-lists"), () =>
      HttpResponse.json([{ id: 8, title: "Kletterkurs" }]),
    ),
    http.get(api("/api/mailer/templates"), () => HttpResponse.json(TEMPLATES)),
    memberRefsFrom(MEMBERS),
  );
}

function renderTab() {
  return renderWithApp(<ExcursionRegistrationTab excursionId={3} />);
}

const dropdown = () => within(document.querySelector(".ms-dropdown") as HTMLElement);

/** Choose `option` in the single select whose trigger reads `trigger`. */
async function pick(user: UserEvent, trigger: RegExp, option: string) {
  await user.click(await screen.findByRole("button", { name: trigger }));
  await user.click(await dropdown().findByRole("button", { name: option }));
}

describe("excursion — Anmeldung tab", () => {
  it("shows the settings and the invitations with their status", async () => {
    returns();
    renderTab();

    expect(await screen.findByText("Geöffnet")).toBeInTheDocument();
    expect(screen.getByText(/2 von 12 angemeldet/)).toBeInTheDocument();
    expect(screen.getByLabelText(/^Frage/)).toHaveValue("Essenswünsche?");
    expect(await screen.findByText("Anna Ärmel")).toBeInTheDocument();
    expect(screen.getByText("Angemeldet")).toBeInTheDocument();
    expect(screen.getByText("Offen")).toBeInTheDocument();
    expect(screen.getByText("Abgesagt")).toBeInTheDocument();
    expect(screen.getByText("vegetarisch")).toBeInTheDocument();
    // When Anna ticked the consent box, and that the others did not.
    const anna = screen.getByText("Anna Ärmel").closest("tr") as HTMLElement;
    expect(anna).toHaveTextContent(formatDateTime("2026-01-11T09:00:00Z"));
  });

  it("says when registration is closed or full, and when nobody is invited", async () => {
    returns({ open: false, capacity: null, full: true }, []);
    renderTab();

    expect(await screen.findByText("Geschlossen")).toBeInTheDocument();
    expect(screen.getByText("Ausgebucht")).toBeInTheDocument();
    expect(screen.getByText(/2 angemeldet/)).toBeInTheDocument();
    expect(await screen.findByText("Noch niemand eingeladen.")).toBeInTheDocument();
  });

  it("saves the settings", async () => {
    returns();
    let body: unknown;
    server.use(
      http.put(api(`${BASE}/registration`), async ({ request }) => {
        body = await request.json();
        return HttpResponse.json({ ...SETTINGS, open: false });
      }),
    );
    const { user } = renderTab();

    await user.click(await screen.findByLabelText("Anmeldung geöffnet"));
    const deadline = screen.getByLabelText(/^Anmeldeschluss/);
    await user.clear(deadline);
    await user.type(deadline, "2026-02-10T18:00");
    const capacity = screen.getByLabelText(/^Höchstzahl Teilnehmende/);
    await user.clear(capacity);
    await user.type(capacity, "20");
    await user.clear(screen.getByLabelText(/^Frage/));
    await user.type(screen.getByLabelText(/^Frage/), "Abfahrtsort?");
    await user.type(
      screen.getByLabelText(/^Einverständnis/),
      "Meine Eltern sind einverstanden.",
    );
    await user.click(screen.getByRole("button", { name: "Speichern" }));

    expect(await screen.findByText("Anmeldung gespeichert.")).toBeInTheDocument();
    expect(body).toEqual({
      open: false,
      deadline: new Date("2026-02-10T18:00").toISOString(),
      capacity: 20,
      question: "Abfahrtsort?",
      consent_text: "Meine Eltern sind einverstanden.",
    });
  });

  it("clears the capacity and the deadline", async () => {
    returns({ deadline: "2026-02-10T18:00:00Z" });
    let body: unknown;
    server.use(
      http.put(api(`${BASE}/registration`), async ({ request }) => {
        body = await request.json();
        return HttpResponse.json(SETTINGS);
      }),
    );
    const { user } = renderTab();

    await user.clear(await screen.findByLabelText(/^Höchstzahl Teilnehmende/));
    await user.clear(screen.getByLabelText(/^Anmeldeschluss/));
    // Enter saves the settings (the tab sits inside the excursion's form).
    await user.type(screen.getByLabelText(/^Frage/), "{Enter}");
    await waitFor(() => expect(body).toMatchObject({ capacity: null, deadline: null }));
  });

  it("shows a refused deadline at its field", async () => {
    returns();
    server.use(
      http.put(api(`${BASE}/registration`), () =>
        HttpResponse.json(
          {
            detail: "Validierungsfehler",
            errors: { deadline: ["Der Anmeldeschluss darf nicht nach dem Ende liegen."] },
          },
          { status: 422 },
        ),
      ),
    );
    const { user } = renderTab();

    await user.click(await screen.findByRole("button", { name: "Speichern" }));
    expect(
      await screen.findByText("Der Anmeldeschluss darf nicht nach dem Ende liegen."),
    ).toBeInTheDocument();
  });

  it("reports a failed save that is no validation error", async () => {
    returns();
    server.use(
      http.put(api(`${BASE}/registration`), () => HttpResponse.error()),
    );
    const { user } = renderTab();

    await user.click(await screen.findByRole("button", { name: "Speichern" }));
    await waitFor(() => expect(document.querySelector(".field-error")).toBeNull());
    expect(await screen.findByRole("alert")).toBeInTheDocument();
  });

  it("counts first, confirms, then invites groups, members and a note list with a template", async () => {
    returns();
    const bodies: unknown[] = [];
    server.use(
      http.post(api(`${BASE}/invitations`), async ({ request }) => {
        const body = (await request.json()) as { dry_run: boolean };
        bodies.push(body);
        return HttpResponse.json({
          invited: 3,
          already_invited: 1,
          skipped: 1,
          skipped_members: [{ id: 46, name: "Nina Nie" }],
          dry_run: body.dry_run,
        });
      }),
    );
    const { user } = renderTab();

    const invite = await screen.findByRole("button", { name: "Einladen…" });
    expect(invite).toBeDisabled();
    const groups = screen.getByRole("group", { name: "Gruppen" });
    await user.click(within(groups).getByRole("button", { name: /Gruppe hinzufügen/ }));
    await user.click(await dropdown().findByText("Klettergruppe"));
    const members = screen.getByRole("group", { name: "Mitglieder" });
    await user.click(within(members).getByRole("button", { name: /Mitglied hinzufügen/ }));
    await user.click(await dropdown().findByText("Paul Pause"));
    await pick(user, /^Notizliste/, "Kletterkurs");
    await pick(user, /^Vorlage/, "Einladung Hüttentour");
    await user.click(invite);

    const dialog = await screen.findByRole("dialog");
    expect(
      within(dialog).getByText(
        /3 neu einzuladen, 1 schon eingeladen, 1 ohne Newsletter oder Adresse \(Nina Nie\)/,
      ),
    ).toBeInTheDocument();
    await user.click(within(dialog).getByRole("button", { name: "Einladen" }));
    expect(await screen.findByText("3 Einladungen werden gesendet.")).toBeInTheDocument();
    const recipients = { groups: [5], members: [45], notelist: 8 };
    expect(bodies).toEqual([
      { recipients, template_id: 9, dry_run: true },
      { recipients, template_id: 9, dry_run: false },
    ]);
    await waitFor(() => expect(screen.getByRole("button", { name: "Einladen…" })).toBeDisabled());
  });

  it("invites nobody when the confirmation is cancelled", async () => {
    returns();
    const dryRuns: boolean[] = [];
    server.use(
      http.post(api(`${BASE}/invitations`), async ({ request }) => {
        const body = (await request.json()) as { dry_run: boolean };
        dryRuns.push(body.dry_run);
        return HttpResponse.json({
          invited: 1,
          already_invited: 0,
          skipped: 0,
          skipped_members: [],
          dry_run: body.dry_run,
        });
      }),
    );
    const { user } = renderTab();

    await pick(user, /^Notizliste/, "Kletterkurs");
    await user.click(screen.getByRole("button", { name: "Einladen…" }));
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByText(/^1 neu einzuladen\. /)).toBeInTheDocument();
    await user.click(within(dialog).getByRole("button", { name: "Abbrechen" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(dryRuns).toEqual([true]);
  });

  it("says so when nobody is new, and reports a refused invitation", async () => {
    returns();
    let refuse = false;
    server.use(
      http.post(api(`${BASE}/invitations`), () =>
        refuse
          ? HttpResponse.json({ detail: "Die Anmeldung ist nicht geöffnet." }, { status: 422 })
          : HttpResponse.json({
              invited: 0,
              already_invited: 2,
              skipped: 0,
              skipped_members: [],
              dry_run: true,
            }),
      ),
    );
    const { user } = renderTab();

    await pick(user, /^Notizliste/, "Kletterkurs");
    await user.click(screen.getByRole("button", { name: "Einladen…" }));
    expect(
      await screen.findByText("Niemand neu einzuladen: 0 neu einzuladen, 2 schon eingeladen."),
    ).toBeInTheDocument();
    expect(screen.queryByRole("dialog")).toBeNull();

    refuse = true;
    await user.click(screen.getByRole("button", { name: "Einladen…" }));
    expect(await screen.findByText("Die Anmeldung ist nicht geöffnet.")).toBeInTheDocument();
  });

  it("offers no note list without the permission to view them", async () => {
    useMe({ capabilities: { ...NO_CAPABILITIES } });
    returns();
    renderTab();

    expect(await screen.findByRole("button", { name: /^Vorlage/ })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^Notizliste/ })).toBeNull();
    expect(DEFAULT_ME.capabilities.view_note_lists).toBe(true);
  });

  it("resends an invitation with the chosen template", async () => {
    returns();
    let body: unknown;
    server.use(
      http.post(api("/api/members/excursion-invitations/72/resend"), async ({ request }) => {
        body = await request.json();
        return HttpResponse.json(INVITATIONS[1]);
      }),
    );
    const { user } = renderTab();

    await pick(user, /^Vorlage/, "Einladung Hüttentour");
    await user.click(
      await screen.findByRole("button", { name: "Einladung an Mila Nowak erneut senden" }),
    );
    expect(
      await screen.findByText("Einladung an Mila Nowak wird erneut gesendet."),
    ).toBeInTheDocument();
    expect(body).toEqual({ template_id: 9 });
  });

  it("reports a refused resend (the rate limit)", async () => {
    returns();
    server.use(
      http.post(api("/api/members/excursion-invitations/72/resend"), () =>
        HttpResponse.json({ detail: "Zu viele Anfragen." }, { status: 429 }),
      ),
    );
    const { user } = renderTab();

    await user.click(
      await screen.findByRole("button", { name: "Einladung an Mila Nowak erneut senden" }),
    );
    expect(await screen.findByText(/Zu viele Anfragen/)).toBeInTheDocument();
  });

  it("revokes an invitation after asking", async () => {
    returns();
    let revoked = 0;
    server.use(
      http.delete(api("/api/members/excursion-invitations/72"), () => {
        revoked += 1;
        return new HttpResponse(null, { status: 204 });
      }),
    );
    const { user } = renderTab();

    const revoke = await screen.findByRole("button", { name: "Einladung an Mila Nowak widerrufen" });
    await user.click(revoke);
    await user.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "Abbrechen" }));
    expect(revoked).toBe(0);

    await user.click(revoke);
    await user.click(
      within(await screen.findByRole("dialog")).getByRole("button", { name: "Widerrufen" }),
    );
    expect(await screen.findByText("Einladung an Mila Nowak widerrufen.")).toBeInTheDocument();
    expect(revoked).toBe(1);
  });

  it("reports a refused revocation", async () => {
    returns();
    server.use(
      http.delete(api("/api/members/excursion-invitations/72"), () =>
        HttpResponse.json({ detail: "Nicht gefunden." }, { status: 404 }),
      ),
    );
    const { user } = renderTab();

    await user.click(
      await screen.findByRole("button", { name: "Einladung an Mila Nowak widerrufen" }),
    );
    await user.click(
      within(await screen.findByRole("dialog")).getByRole("button", { name: "Widerrufen" }),
    );
    expect(await screen.findByRole("alert")).toBeInTheDocument();
  });
});
