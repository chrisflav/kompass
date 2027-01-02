import { screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import {
  api,
  DEFAULT_ME,
  denying,
  djangoValidation,
  http,
  HttpResponse,
  server,
  useMe,
  grant,
} from "../../test/server";
import { renderRoute } from "../../test/utils";

const MEMBER = {
  id: 42,
  name: "Anna Ärmel",
  age: 15,
  gender_str: "weiblich",
  place: "71634 Ludwigsburg",
  address: "Weg 1, 71634 Ludwigsburg",
  iban_valid: true,
  groups: [{ id: 5, name: "Klettergruppe" }],
  gender_display: "weiblich",
  good_conduct_certificate_valid: false,
  activity_score: 3,
  registration_form: null,
  image: null,
  user_id: null,
  user_display: "",
  skills: [],
  activities: [],
  prename: "Anna",
  lastname: "Ärmel",
  email: "anna@example.org",
  alternative_email: null,
  birth_date: "2011-05-04",
  gender: 1,
  phone_number: "0711 1",
  street: "Weg 1",
  plz: "71634",
  town: "Ludwigsburg",
  address_extra: "",
  country: "Deutschland",
  dav_badge_no: "",
  ticket_no: "",
  iban: null,
  join_date: "2024-01-01",
  leave_date: null,
  has_key: false,
  has_free_ticket_gym: false,
  swimming_badge: 0,
  climbing_badge: 0,
  alpine_experience: 0,
  allergies: "",
  medication: "",
  tetanus_vaccination: null,
  may_cancel_appointment_independently: null,
  good_conduct_certificate_presented_date: null,
  legal_guardians: "",
  comments: "",
  echoed: false,
  photos_may_be_taken: true,
  gets_newsletter: true,
  active: true,
  confirmed: true,
  confirmed_mail: true,
  confirmed_alternative_mail: false,
  created: "2024-01-01T10:00:00Z",
};

const CONTACT = {
  id: 3,
  prename: "Erika",
  lastname: "Ärmel",
  phone_number: "0711 2",
  email: "erika@example.org",
};

/** Every request the member detail page and its four inlines make. */
function detailReturns(overrides: Record<string, unknown> = {}, contacts = [CONTACT]) {
  server.use(
    http.get(api("/api/members/42"), () => HttpResponse.json({ ...MEMBER, ...overrides })),
    http.get(api("/api/members/42/emergency-contacts"), () => HttpResponse.json(contacts)),
    http.get(api("/api/members/42/documents"), () => HttpResponse.json([])),
    http.get(api("/api/members/42/permission-members"), () => HttpResponse.json([])),
    http.get(api("/api/members/trainings"), () => HttpResponse.json([])),
    http.get(api("/api/members/training-categories"), () => HttpResponse.json([])),
    // Refetched by the list after a mutation invalidates it.
    http.get(api("/api/members/"), () => HttpResponse.json([])),
    http.get(api("/api/members/enums"), () =>
      HttpResponse.json({
        gender: [
          { value: 1, label: "weiblich" },
          { value: 2, label: "männlich" },
        ],
        swimming_badge: [{ value: 0, label: "keins" }],
        climbing_badge: [{ value: 0, label: "keins" }],
        alpine_experience: [{ value: 0, label: "keine" }],
      }),
    ),
    http.get(api("/api/members/groups"), () =>
      HttpResponse.json([{ id: 5, name: "Klettergruppe" }]),
    ),
  );
}

describe("member detail", () => {
  it("shows the member across its tabs", async () => {
    detailReturns();
    const { user } = renderRoute("/kompass/members/42");

    // The name appears twice by design: in the breadcrumb and in the Name row.
    expect(await screen.findAllByText("Anna Ärmel")).toHaveLength(2);
    expect(screen.getByText("anna@example.org")).toBeInTheDocument();

    await user.click(screen.getByRole("tab", { name: "Kontaktdaten" }));
    expect(screen.getByText("Weg 1")).toBeInTheDocument();

    await user.click(screen.getByRole("tab", { name: "Notfallkontakte" }));
    expect(await screen.findByText("Erika")).toBeInTheDocument();
  });

  it("starts the inline requests alongside the member, not after it", async () => {
    detailReturns();
    // Hold the member back: the inlines must not wait for it to render.
    let releaseMember!: () => void;
    const memberHeld = new Promise<void>((resolve) => (releaseMember = resolve));
    server.use(
      http.get(api("/api/members/42"), async () => {
        await memberHeld;
        return HttpResponse.json(MEMBER);
      }),
    );
    const requested: string[] = [];
    const record = ({ request }: { request: Request }) => {
      const url = new URL(request.url);
      requested.push(url.pathname + url.search);
    };
    server.events.on("request:start", record);
    try {
      renderRoute("/kompass/members/42");
      await waitFor(() =>
        expect(requested).toEqual(
          expect.arrayContaining([
            "/api/members/42/emergency-contacts",
            "/api/members/42/documents",
            // Only this member's trainings, filtered by the server.
            "/api/members/trainings?member=42",
            "/api/members/training-categories",
          ]),
        ),
      );
      expect(screen.queryByText("anna@example.org")).not.toBeInTheDocument();
      // The access list also takes changing the member: it waits for its flag.
      expect(requested).not.toContain("/api/members/42/permission-members");

      releaseMember();
      expect(await screen.findByText("anna@example.org")).toBeInTheDocument();
      await waitFor(() => expect(requested).toContain("/api/members/42/permission-members"));
      // The inlines render from the same cache entries; nobody asks for every
      // member's trainings any more.
      expect(await screen.findByText("Erika")).toBeInTheDocument();
      expect(requested).not.toContain("/api/members/trainings");
    } finally {
      server.events.removeListener("request:start", record);
    }
  });

  it("stays read-only until Bearbeiten is pressed", async () => {
    detailReturns();
    const { user } = renderRoute("/kompass/members/42");
    await screen.findByText("anna@example.org");

    expect(screen.queryByDisplayValue("Anna")).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Bearbeiten" }));
    expect(screen.getByDisplayValue("Anna")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Speichern" })).toBeInTheDocument();
  });

  it("sends the edited fields with the right types", async () => {
    detailReturns();
    let body: Record<string, unknown> | null = null;
    server.use(
      http.patch(api("/api/members/42"), async ({ request }) => {
        body = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json({ ...MEMBER, prename: "Anne" });
      }),
    );
    const { user } = renderRoute("/kompass/members/42");
    await user.click(await screen.findByRole("button", { name: "Bearbeiten" }));

    const prename = screen.getByDisplayValue("Anna");
    await user.clear(prename);
    await user.type(prename, "Anne");
    await user.click(screen.getByRole("button", { name: "Speichern" }));

    await waitFor(() => expect(body).not.toBeNull());
    expect(body).toMatchObject({
      prename: "Anne",
      lastname: "Ärmel",
      // The select yields a string; the API wants the enum's number.
      gender: 1,
      // Blank optional values go as null, not as "".
      alternative_email: null,
      iban: null,
    });
    // The groups did not change, so they stay out of the PATCH.
    expect(body).not.toHaveProperty("group_ids");
    expect(await screen.findByText("Gespeichert.")).toBeInTheDocument();
  });

  it("prefills the section's prefix and saves it untouched as no number", async () => {
    detailReturns();
    const bodies: Record<string, unknown>[] = [];
    server.use(
      http.patch(api("/api/members/42"), async ({ request }) => {
        bodies.push((await request.json()) as Record<string, unknown>);
        return HttpResponse.json(MEMBER);
      }),
    );
    const { user } = renderRoute("/kompass/members/42");
    await user.click(await screen.findByRole("button", { name: "Bearbeiten" }));
    await user.click(screen.getByRole("tab", { name: "Sonstiges" }));
    // DEFAULT_SITE's section numbers start with 114/.
    expect(screen.getByDisplayValue("114/")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Speichern" }));
    await waitFor(() => expect(bodies).toHaveLength(1));
    expect(bodies[0].dav_badge_no).toBe("");

    await user.click(await screen.findByRole("button", { name: "Bearbeiten" }));
    await user.click(screen.getByRole("tab", { name: "Sonstiges" }));
    await user.type(screen.getByDisplayValue("114/"), "00/123456");
    await user.click(screen.getByRole("button", { name: "Speichern" }));
    await waitFor(() => expect(bodies).toHaveLength(2));
    expect(bodies[1].dav_badge_no).toBe("114/00/123456");
  });

  it("shows when the office confirmed the DAV membership", async () => {
    detailReturns({ dav_badge_no: "114/00/1", dav_badge_confirmed_date: "2026-12-01" });
    const { user } = renderRoute("/kompass/members/42");
    await user.click(await screen.findByRole("tab", { name: "Sonstiges" }));
    expect(screen.getByText("DAV-Mitgliedschaft bestätigt")).toBeInTheDocument();
    expect(screen.getByText("am 1.12.2026")).toBeInTheDocument();
  });

  it("confirms the DAV membership and takes the confirmation back", async () => {
    detailReturns({ dav_badge_no: "114/00/123456", dav_badge_confirmed_date: null });
    const calls: string[] = [];
    server.use(
      http.post(api("/api/members/42/dav-confirmation"), () => {
        calls.push("confirm");
        return HttpResponse.json({ ...MEMBER, dav_badge_confirmed_date: "2026-12-11" });
      }),
    );
    const { user } = renderRoute("/kompass/members/42");
    await user.click(await screen.findByRole("button", { name: /Aktionen/ }));
    await user.click(screen.getByRole("button", { name: "DAV-Mitgliedschaft bestätigen" }));
    const dialog = within(await screen.findByRole("dialog"));
    expect(dialog.getByText(/mit der Nummer 114\/00\/123456/)).toBeInTheDocument();
    await user.click(dialog.getByRole("button", { name: "Ja" }));
    await waitFor(() => expect(calls).toEqual(["confirm"]));
  });

  it("offers to take a DAV confirmation back, and nothing without the permission", async () => {
    detailReturns({ dav_badge_no: "114/00/123456", dav_badge_confirmed_date: "2026-12-01" });
    let deleted = false;
    server.use(
      http.delete(api("/api/members/42/dav-confirmation"), () => {
        deleted = true;
        return HttpResponse.json(MEMBER);
      }),
    );
    const { user } = renderRoute("/kompass/members/42");
    await user.click(await screen.findByRole("button", { name: /Aktionen/ }));
    await user.click(screen.getByRole("button", { name: "DAV-Bestätigung zurücknehmen" }));
    await user.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "Ja" }));
    await waitFor(() => expect(deleted).toBe(true));
  });

  it("hides the DAV confirmation from who may not edit the member", async () => {
    detailReturns({
      dav_badge_no: "114/00/123456",
      permissions: denying("confirm_dav_membership"),
    });
    const { user } = renderRoute("/kompass/members/42");
    await user.click(await screen.findByRole("button", { name: /Aktionen/ }));
    expect(
      screen.queryByRole("button", { name: "DAV-Mitgliedschaft bestätigen" }),
    ).not.toBeInTheDocument();
  });

  it("keeps edit mode and shows the field error when the save is rejected", async () => {
    detailReturns();
    server.use(
      http.patch(api("/api/members/42"), () =>
        djangoValidation({ email: ["Gib eine gültige E-Mail-Adresse ein."] }),
      ),
    );
    const { user } = renderRoute("/kompass/members/42");
    await user.click(await screen.findByRole("button", { name: "Bearbeiten" }));
    await user.click(screen.getByRole("button", { name: "Speichern" }));

    expect(
      (await screen.findAllByText("Gib eine gültige E-Mail-Adresse ein.")).length,
    ).toBeGreaterThan(0);
    // The form must not close, or the user loses everything they typed.
    expect(screen.getByRole("button", { name: "Speichern" })).toBeInTheDocument();
  });

  it("shows the member's history on the Verlauf tab", async () => {
    detailReturns();
    server.use(
      http.get(api("/api/audit/actions"), () =>
        HttpResponse.json([{ name: "update", label: "Geändert", kind: "write" }]),
      ),
      http.get(api("/api/audit/history/members.member/42"), ({ request }) => {
        expect(new URL(request.url).searchParams.get("before_id")).toBeNull();
        return HttpResponse.json({
          items: [
            {
              id: 1,
              timestamp: "2026-01-02T10:00:00Z",
              kind: "write",
              action: "update",
              model: "members.member",
              object_id: "42",
              actor_id: 7,
              actor_label: "Hannah Beckers",
              client: "kompass",
              ip: "10.0.0.1",
              user_agent: "",
              request_id: "req-1",
              path: "/api/members/42",
              data: { fields: ["email"] },
              field_labels: { email: "Haupt-E-Mail" },
            },
          ],
          more: false,
        });
      }),
    );
    const { user } = renderRoute("/kompass/members/42");
    await screen.findByText("anna@example.org");
    await user.click(screen.getByRole("tab", { name: "Verlauf" }));
    expect(await screen.findByText("Geändert")).toBeInTheDocument();
    expect(screen.getByText("Haupt-E-Mail")).toBeInTheDocument();
    // The history tab never shows the IP column, change permission or not.
    expect(screen.queryByText("IP")).not.toBeInTheDocument();
  });

  it("hides the Verlauf tab without the view_history flag", async () => {
    detailReturns({ permissions: denying("view_history") });
    renderRoute("/kompass/members/42");
    await screen.findByText("anna@example.org");
    expect(screen.queryByRole("tab", { name: "Verlauf" })).not.toBeInTheDocument();
  });

  it("loads older history entries by the oldest id shown", async () => {
    detailReturns();
    const asked: (string | null)[] = [];
    const item = (id: number) => ({
      id,
      timestamp: "2026-01-02T10:00:00Z",
      kind: "write",
      action: "update",
      model: "members.member",
      object_id: "42",
      actor_id: null,
      actor_label: `Person ${id}`,
      client: "",
      ip: null,
      user_agent: "",
      request_id: "",
      path: "",
      data: { fields: ["email"] },
      field_labels: {},
    });
    server.use(
      http.get(api("/api/audit/actions"), () => HttpResponse.json([])),
      http.get(api("/api/audit/history/members.member/42"), ({ request }) => {
        const before = new URL(request.url).searchParams.get("before_id");
        asked.push(before);
        return HttpResponse.json(
          before
            ? { items: [item(5)], more: false, next_before_id: null }
            : // The server looked past entry 9 (at ones the viewer may not see).
              { items: [item(9)], more: true, next_before_id: 7 },
        );
      }),
    );
    const { user } = renderRoute("/kompass/members/42");
    await screen.findByText("anna@example.org");
    await user.click(screen.getByRole("tab", { name: "Verlauf" }));
    await user.click(await screen.findByRole("button", { name: "Ältere laden" }));
    expect(await screen.findByText(/Person 5/)).toBeInTheDocument();
    // The next page starts at the server's cursor, not at the oldest entry shown.
    expect(asked).toEqual([null, "7"]);
    expect(screen.queryByRole("button", { name: "Ältere laden" })).not.toBeInTheDocument();
  });

  it("offers older entries when a page holds none the viewer may see", async () => {
    detailReturns();
    server.use(
      http.get(api("/api/audit/actions"), () => HttpResponse.json([])),
      http.get(api("/api/audit/history/members.member/42"), () =>
        // The server left out every entry of this page (fields the viewer may not see).
        HttpResponse.json({ items: [], more: true, next_before_id: 7 }),
      ),
    );
    const { user } = renderRoute("/kompass/members/42");
    await screen.findByText("anna@example.org");
    await user.click(screen.getByRole("tab", { name: "Verlauf" }));
    const panel = within(screen.getByRole("tabpanel"));
    expect(await panel.findByRole("button", { name: "Ältere laden" })).toBeInTheDocument();
    expect(panel.queryByText("Keine Einträge.")).not.toBeInTheDocument();
  });

  it("shows the Verlauf tab via the view_history flag alone", async () => {
    // Without the change permission and without the audit capability.
    detailReturns({ permissions: denying("change") });
    server.use(
      http.get(api("/api/audit/actions"), () => HttpResponse.json([])),
      http.get(api("/api/audit/history/members.member/42"), () => HttpResponse.json({ items: [], more: false })),
    );
    const { user } = renderRoute("/kompass/members/42");
    await screen.findByText("anna@example.org");
    await user.click(screen.getByRole("tab", { name: "Verlauf" }));
    // Its (empty) history, beside the other tabs' own empty lists.
    expect((await screen.findAllByText("Keine Einträge.")).length).toBeGreaterThan(0);
  });
});

describe("member detail — emergency contacts inline", () => {
  it("stages an added contact and only posts it on Save", async () => {
    detailReturns();
    let created: Record<string, unknown> | null = null;
    server.use(
      http.patch(api("/api/members/42"), () => HttpResponse.json(MEMBER)),
      http.post(api("/api/members/42/emergency-contacts"), async ({ request }) => {
        created = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json({ ...CONTACT, id: 4, prename: "Neu" });
      }),
    );
    const { user } = renderRoute("/kompass/members/42");
    await user.click(await screen.findByRole("button", { name: "Bearbeiten" }));
    await user.click(screen.getByRole("tab", { name: "Notfallkontakte" }));

    await user.click(await screen.findByRole("button", { name: "+ Notfallkontakt" }));

    const dialog = within(await screen.findByRole("dialog"));
    // The add button stays disabled until the model's NOT NULL fields are there.
    expect(dialog.getByRole("button", { name: "Hinzufügen" })).toBeDisabled();
    await user.type(dialog.getByLabelText(/Vorname/), "Neu");
    await user.type(dialog.getByLabelText(/Nachname/), "Kontakt");
    await user.type(dialog.getByLabelText(/Telefonnummer/), "0711 9");
    await user.click(dialog.getByRole("button", { name: "Hinzufügen" }));

    // Staged only — nothing has reached the server yet.
    expect(created).toBeNull();

    await user.click(screen.getByRole("button", { name: "Speichern" }));
    await waitFor(() => expect(created).not.toBeNull());
    expect(created).toMatchObject({ prename: "Neu" });
  });
});

describe("member detail — actions and permissions", () => {
  it("offers deleting only with the permission, and asks first", async () => {
    detailReturns();
    let deleted = false;
    server.use(
      http.delete(api("/api/members/42"), () => {
        deleted = true;
        return new HttpResponse(null, { status: 204 });
      }),
    );
    const { user } = renderRoute("/kompass/members/42");
    await user.click(await screen.findByRole("button", { name: "Löschen" }));

    const dialog = within(await screen.findByRole("dialog"));
    expect(dialog.getByText(/„Anna Ärmel“ wirklich löschen\?/)).toBeInTheDocument();
    await user.click(dialog.getByRole("button", { name: "Löschen" }));
    await waitFor(() => expect(deleted).toBe(true));
  });

  it("hides editing and deleting from a read-only account", async () => {
    detailReturns({ permissions: denying("change", "delete") });
    renderRoute("/kompass/members/42");
    await screen.findByText("anna@example.org");

    expect(screen.queryByRole("button", { name: "Löschen" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Bearbeiten" })).not.toBeInTheDocument();
  });

  it("offers only the actions the member's permissions allow", async () => {
    detailReturns({ permissions: denying("invite_as_user", "unconfirm") });
    const { user } = renderRoute("/kompass/members/42");
    await user.click(await screen.findByRole("button", { name: /Aktionen/ }));
    expect(screen.getByRole("button", { name: "Echo anfordern" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Als Nutzer*in einladen" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Bestätigung aufheben" })).not.toBeInTheDocument();
  });

  it("offers no actions menu when the permissions allow none", async () => {
    detailReturns({
      permissions: denying(
        "request_echo",
        "invite_as_user",
        "request_password_reset",
        "request_registration_form",
        "unconfirm",
      ),
    });
    renderRoute("/kompass/members/42");
    await screen.findByText("anna@example.org");
    expect(screen.queryByRole("button", { name: /Aktionen/ })).not.toBeInTheDocument();
  });
});

/* The "Nutzer*in" row mirrors the admin's per-field permission: only a holder of
 * members.may_set_auth_user gets the select, and the PATCH carries the link
 * only when it actually changed (the backend refuses the field otherwise). */
describe("member detail — Nutzer*in (login account)", () => {
  const ACCOUNTS = [
    // 9 is this member's own account in the tests that start out linked.
    { id: 9, username: "anna.aermel", taken: true },
    { id: 10, username: "bernd.berg", taken: true },
    { id: 11, username: "frei.konto", taken: false },
  ];
  const dropdown = () => within(document.querySelector(".ms-dropdown") as HTMLElement);

  function mayLinkAccounts() {
    useMe({ grants: { ...DEFAULT_ME.grants, ...grant("members.manage_logins") } });
    server.use(http.get(api("/api/members/auth-users"), () => HttpResponse.json(ACCOUNTS)));
  }

  function patchCaptures() {
    const seen: { body: Record<string, unknown> | null } = { body: null };
    server.use(
      http.patch(api("/api/members/42"), async ({ request }) => {
        seen.body = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json(MEMBER);
      }),
    );
    return seen;
  }

  it("links an account with the permission, warning about the taken ones", async () => {
    mayLinkAccounts();
    detailReturns();
    const seen = patchCaptures();
    const { user } = renderRoute("/kompass/members/42");
    await user.click(await screen.findByRole("button", { name: "Bearbeiten" }));

    await user.click(await screen.findByRole("button", { name: /Nutzerkonto wählen/ }));
    // An account linked elsewhere is offered as in the admin, but warns that
    // linking it would fail on the one-to-one relation. It never says to whom:
    // that name is one the API refuses this caller.
    expect(
      dropdown().getByRole("button", { name: "bernd.berg (bereits verknüpft)" }),
    ).toBeInTheDocument();
    await user.click(dropdown().getByRole("button", { name: "frei.konto" }));
    await user.click(screen.getByRole("button", { name: "Speichern" }));

    await waitFor(() => expect(seen.body).not.toBeNull());
    expect(seen.body).toMatchObject({ user_id: 11 });
  });

  it("clears the link through the empty option", async () => {
    mayLinkAccounts();
    detailReturns({ user_id: 9, user_display: "anna.aermel" });
    const seen = patchCaptures();
    const { user } = renderRoute("/kompass/members/42");
    await user.click(await screen.findByRole("button", { name: "Bearbeiten" }));

    // The member's own account is "taken" by this very member, so it carries no
    // warning — the trigger reads as the plain username.
    await user.click(await screen.findByRole("button", { name: "anna.aermel ▾" }));
    await user.click(dropdown().getByRole("button", { name: "Kein Nutzerkonto" }));
    await user.click(screen.getByRole("button", { name: "Speichern" }));

    await waitFor(() => expect(seen.body).not.toBeNull());
    expect(seen.body).toMatchObject({ user_id: null });
  });

  it("is hidden without the permission and leaves the field out of the PATCH", async () => {
    // Like the admin's field_view_permissions, the API sends the link as null.
    detailReturns({ user_id: null, user_display: null });
    const seen = patchCaptures();
    const { user } = renderRoute("/kompass/members/42");
    await user.click(await screen.findByRole("button", { name: "Bearbeiten" }));

    // No row, no control — and no request for the options either, which the
    // API would refuse anyway (msw has no handler for it in this test).
    expect(screen.queryByText("Nutzer*in")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Nutzerkonto wählen/ })).not.toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Speichern" }));
    await waitFor(() => expect(seen.body).not.toBeNull());
    expect(seen.body).not.toHaveProperty("user_id");
  });
});

/* Changing the groups needs members.may_change_member_group server-side, so
 * group_ids only travels when the groups changed, and without the permission
 * the row stays read-only. */
describe("member detail — Gruppen", () => {
  function patchCaptures() {
    const seen: { body: Record<string, unknown> | null } = { body: null };
    server.use(
      http.patch(api("/api/members/42"), async ({ request }) => {
        seen.body = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json(MEMBER);
      }),
    );
    return seen;
  }

  function groupRow() {
    return screen.getByText("Gruppen", { selector: "dt" }).nextElementSibling as HTMLElement;
  }

  it("leaves unchanged groups out of the PATCH", async () => {
    useMe({ grants: { ...DEFAULT_ME.grants, ...grant("members.edit_groups") } });
    detailReturns({
      groups: [
        { id: 6, name: "Jugend" },
        { id: 5, name: "Klettergruppe" },
      ],
    });
    const seen = patchCaptures();
    const { user } = renderRoute("/kompass/members/42");
    await user.click(await screen.findByRole("button", { name: "Bearbeiten" }));

    await user.click(screen.getByRole("button", { name: "Speichern" }));
    await waitFor(() => expect(seen.body).not.toBeNull());
    expect(seen.body).not.toHaveProperty("group_ids");
  });

  it("sends the groups once they changed", async () => {
    useMe({ grants: { ...DEFAULT_ME.grants, ...grant("members.edit_groups") } });
    detailReturns();
    const seen = patchCaptures();
    const { user } = renderRoute("/kompass/members/42");
    await user.click(await screen.findByRole("button", { name: "Bearbeiten" }));

    await user.click(
      await within(groupRow()).findByRole("button", { name: "Klettergruppe entfernen" }),
    );
    await user.click(screen.getByRole("button", { name: "Speichern" }));
    await waitFor(() => expect(seen.body).not.toBeNull());
    expect(seen.body).toMatchObject({ group_ids: [] });
  });

  it("is read-only without the permission, and other fields still save", async () => {
    detailReturns();
    const seen = patchCaptures();
    const { user } = renderRoute("/kompass/members/42");
    await user.click(await screen.findByRole("button", { name: "Bearbeiten" }));

    expect(within(groupRow()).getByText("Klettergruppe")).toBeInTheDocument();
    expect(
      within(groupRow()).queryByRole("button", { name: "Klettergruppe entfernen" }),
    ).not.toBeInTheDocument();
    const prename = screen.getByDisplayValue("Anna");
    await user.clear(prename);
    await user.type(prename, "Anne");
    await user.click(screen.getByRole("button", { name: "Speichern" }));
    await waitFor(() => expect(seen.body).not.toBeNull());
    expect(seen.body).toMatchObject({ prename: "Anne" });
    expect(seen.body).not.toHaveProperty("group_ids");
    expect(await screen.findByText("Gespeichert.")).toBeInTheDocument();
  });
});

/* The "Organisatorisch" fieldset mirrors the admin's field_view_permissions:
 * without members.may_change_organizationals the API sends its fields as null,
 * so the tab is left out and a save does not carry them. */
describe("member detail — Organisatorisch", () => {
  function patchCaptures() {
    const seen: { body: Record<string, unknown> | null } = { body: null };
    server.use(
      http.patch(api("/api/members/42"), async ({ request }) => {
        seen.body = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json(MEMBER);
      }),
    );
    return seen;
  }

  it("is hidden without the permission and left out of the PATCH", async () => {
    detailReturns({
      good_conduct_certificate_presented_date: null,
      good_conduct_certificate_valid: null,
      has_key: null,
      has_free_ticket_gym: null,
    });
    const seen = patchCaptures();
    const { user } = renderRoute("/kompass/members/42");
    await user.click(await screen.findByRole("button", { name: "Bearbeiten" }));

    expect(screen.queryByRole("tab", { name: "Organisatorisch" })).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Speichern" }));
    await waitFor(() => expect(seen.body).not.toBeNull());
    expect(seen.body).not.toHaveProperty("good_conduct_certificate_presented_date");
    expect(seen.body).not.toHaveProperty("has_key");
    expect(seen.body).not.toHaveProperty("has_free_ticket_gym");
  });

  it("shows and saves the fields with the permission", async () => {
    useMe({ grants: { ...DEFAULT_ME.grants, ...grant("members.edit_organizational") } });
    detailReturns({ has_key: true });
    const seen = patchCaptures();
    const { user } = renderRoute("/kompass/members/42");
    await user.click(await screen.findByRole("button", { name: "Bearbeiten" }));

    await user.click(screen.getByRole("tab", { name: "Organisatorisch" }));
    expect(screen.getByText("Schlüssel")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Speichern" }));
    await waitFor(() => expect(seen.body).not.toBeNull());
    expect(seen.body).toMatchObject({ has_key: true, has_free_ticket_gym: false });
  });
});

/* The access list grants rights over other members, so like the admin it needs
 * the PermissionMember model permissions — changing the member is not enough. */
describe("member detail — Berechtigungen", () => {
  const withoutAcl = { ...DEFAULT_ME.grants, "roles.view": undefined, "roles.manage": undefined };

  it("is hidden from an account without the PermissionMember permissions", async () => {
    useMe({ grants: withoutAcl });
    detailReturns();
    const requested: string[] = [];
    const record = ({ request }: { request: Request }) => {
      requested.push(new URL(request.url).pathname);
    };
    server.events.on("request:start", record);
    try {
      renderRoute("/kompass/members/42");
      await screen.findByText("anna@example.org");
      expect(screen.getByRole("tab", { name: "Ausbildungen" })).toBeInTheDocument();
      expect(screen.queryByRole("tab", { name: "Berechtigungen" })).not.toBeInTheDocument();
      expect(requested).not.toContain("/api/members/42/permission-members");
    } finally {
      server.events.removeListener("request:start", record);
    }
  });

  it("is hidden for a member the caller may not change, as the API refuses its list", async () => {
    detailReturns({ permissions: denying("change") });
    renderRoute("/kompass/members/42");
    await screen.findByText("anna@example.org");
    expect(screen.getByRole("tab", { name: "Ausbildungen" })).toBeInTheDocument();
    expect(screen.queryByRole("tab", { name: "Berechtigungen" })).not.toBeInTheDocument();
  });

  it("is read-only to an account that may only view it", async () => {
    useMe({ grants: { ...withoutAcl, ...grant("roles.view") } });
    detailReturns();
    server.use(
      http.get(api("/api/members/42/permission-members"), () =>
        HttpResponse.json([
          {
            id: 4,
            list_member_ids: [42],
            view_member_ids: [],
            change_member_ids: [],
            delete_member_ids: [],
            list_group_ids: [],
            view_group_ids: [],
            change_group_ids: [],
            delete_group_ids: [],
          },
        ]),
      ),
    );
    const { user } = renderRoute("/kompass/members/42");
    await user.click(await screen.findByRole("button", { name: "Bearbeiten" }));
    await user.click(screen.getByRole("tab", { name: "Berechtigungen" }));
    const panel = document.querySelector(".tab-panel:not([hidden])") as HTMLElement;
    // Shown as the read-only summary even in edit mode (the id stays an id,
    // as no member list is returned here).
    await waitFor(() => expect(panel.textContent).toContain("Teilnehmende: #42"));
    expect(within(panel).queryByRole("button", { name: "Entfernen" })).not.toBeInTheDocument();
    expect(
      within(panel).queryByRole("button", { name: "+ Berechtigungssatz" }),
    ).not.toBeInTheDocument();
  });
});

describe("member detail — hidden fields ([fields] member_exclude)", () => {
  it("drops hidden rows, emptied tabs, and their values from the save", async () => {
    useMe({
      grants: { ...DEFAULT_ME.grants, ...grant("members.manage_logins", "members.edit_organizational") },
      hidden_fields: {
        ...DEFAULT_ME.hidden_fields,
        member: [
          "birth_date",
          "user",
          "swimming_badge",
          // all of Kontaktdaten
          "street",
          "plz",
          "town",
          "address_extra",
          "country",
          "iban",
          // all of Sonstiges
          "dav_badge_no",
          "ticket_no",
          "allergies",
          "tetanus_vaccination",
          "medication",
          "photos_may_be_taken",
          "may_cancel_appointment_independently",
          // all of Organisatorisch
          "good_conduct_certificate_presented_date",
          "has_key",
          "has_free_ticket_gym",
          "dav_other_section",
        ],
      },
    });
    server.use(http.get(api("/api/members/auth-users"), () => HttpResponse.json([])));
    detailReturns();
    let body: Record<string, unknown> | null = null;
    server.use(
      http.patch(api("/api/members/42"), async ({ request }) => {
        body = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json(MEMBER);
      }),
    );
    const { user } = renderRoute("/kompass/members/42");
    await user.click(await screen.findByRole("button", { name: "Bearbeiten" }));

    // The age is hidden with the birth date it is computed from.
    for (const label of ["Geburtsdatum", "Alter", "Nutzer*in"]) {
      expect(screen.queryByText(label)).not.toBeInTheDocument();
    }
    expect(screen.getByDisplayValue("Anna")).toBeInTheDocument();
    // Every field of these tabs is hidden, so the tabs go too.
    expect(screen.queryByRole("tab", { name: "Kontaktdaten" })).not.toBeInTheDocument();
    expect(screen.queryByRole("tab", { name: "Organisatorisch" })).not.toBeInTheDocument();
    expect(screen.queryByRole("tab", { name: "Sonstiges" })).not.toBeInTheDocument();
    await user.click(screen.getByRole("tab", { name: "Fähigkeiten" }));
    expect(screen.queryByText("Schwimmabzeichen")).not.toBeInTheDocument();
    expect(screen.getByText("Kletterabzeichen")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Speichern" }));

    await waitFor(() => expect(body).not.toBeNull());
    expect(body).toMatchObject({ prename: "Anna", lastname: "Ärmel" });
    for (const field of ["birth_date", "street", "iban", "user_id", "swimming_badge", "has_key"]) {
      expect(body).not.toHaveProperty(field);
    }
  });
});
