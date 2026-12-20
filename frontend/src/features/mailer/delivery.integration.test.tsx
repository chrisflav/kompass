import { screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { api, http, HttpResponse, server, useMe } from "../../test/server";
import { renderRoute, sortByEveryColumn } from "../../test/utils";
import { ATTEMPTS_PAGE_SIZE } from "./delivery";

const SUSPENDED = {
  id: 1,
  email: "gone@foo.com",
  suspended: true,
  hard_bounces: 5,
  soft_bounces: 2,
  last_bounce_at: "2026-11-30T10:15:00Z",
  last_bounce_status: "5.1.1",
  last_bounce_detail: "550 5.1.1 User unknown\nno such mailbox",
};
const HEALTHY = {
  id: 2,
  email: "ok@foo.com",
  suspended: false,
  hard_bounces: 0,
  soft_bounces: 1,
  last_bounce_at: null,
  last_bounce_status: "",
  last_bounce_detail: "",
};

const STATE_PERMS = ["mailer.view_maildeliverystate"];

function statesReturn(rows = [SUSPENDED, HEALTHY]) {
  server.use(http.get(api("/api/mailer/delivery-states"), () => HttpResponse.json(rows)));
}

const confirmIn = async (text: string | RegExp) =>
  within((await screen.findByText(text)).closest(".modal") as HTMLElement);

describe("mailer — Zustellstatus", () => {
  it("lists, searches and filters the delivery states", async () => {
    useMe({ permissions: STATE_PERMS });
    statesReturn();
    const { user } = renderRoute("/kompass/mailer/delivery-states");
    expect(await screen.findByText("gone@foo.com")).toBeInTheDocument();
    expect(screen.getByText("ok@foo.com")).toBeInTheDocument();
    await sortByEveryColumn(user);
    // The search and the "Gesperrt" filter narrow the list.
    await user.type(screen.getByPlaceholderText("Suchen…"), "gone");
    expect(screen.queryByText("ok@foo.com")).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Filter zurücksetzen" }));
    await user.click(screen.getByText("Gesperrt:"));
    await user.click(within(document.querySelector(".ms-dropdown") as HTMLElement).getByText("Nein"));
    expect(screen.queryByText("gone@foo.com")).not.toBeInTheDocument();
    expect(screen.getByText("ok@foo.com")).toBeInTheDocument();
  });

  it("says so when no address has bounced", async () => {
    useMe({ permissions: STATE_PERMS });
    statesReturn([]);
    renderRoute("/kompass/mailer/delivery-states");
    expect(await screen.findByText("Keine Zustellprobleme bekannt.")).toBeInTheDocument();
  });

  it("reactivates the selected addresses after confirmation", async () => {
    useMe({ permissions: ["mailer.change_maildeliverystate"] });
    statesReturn();
    let body: unknown = null;
    server.use(
      http.post(api("/api/mailer/delivery-states/reactivate"), async ({ request }) => {
        body = await request.json();
        return HttpResponse.json({ count: 1 });
      }),
    );
    const { user } = renderRoute("/kompass/mailer/delivery-states");
    await screen.findByText("gone@foo.com");
    expect(screen.queryByRole("button", { name: /reaktivieren/ })).not.toBeInTheDocument();
    await user.click(screen.getAllByRole("checkbox", { name: "Zeile auswählen" })[0]);
    await user.click(screen.getByRole("button", { name: "1 reaktivieren" }));
    const dialog = await confirmIn(/Weiterleitung an 1 ausgewählte/);
    await user.click(dialog.getByRole("button", { name: "Reaktivieren" }));
    expect(await screen.findByText("1 Adresse reaktiviert.")).toBeInTheDocument();
    expect(body).toEqual({ ids: [1] });
    await waitFor(() =>
      expect(screen.queryByRole("button", { name: /reaktivieren/ })).not.toBeInTheDocument(),
    );
  });

  it("reports how many were reactivated, and a refusal", async () => {
    useMe({ permissions: ["mailer.change_maildeliverystate"] });
    statesReturn();
    let calls = 0;
    server.use(
      http.post(api("/api/mailer/delivery-states/reactivate"), () => {
        calls += 1;
        return calls === 1
          ? HttpResponse.json({ count: 2 })
          : HttpResponse.json({ detail: "Gerade nicht möglich." }, { status: 422 });
      }),
    );
    const { user } = renderRoute("/kompass/mailer/delivery-states");
    await screen.findByText("gone@foo.com");
    await user.click(screen.getByRole("checkbox", { name: "Alle auswählen" }));
    await user.click(screen.getByRole("button", { name: "2 reaktivieren" }));
    await user.click((await confirmIn(/Weiterleitung an 2/)).getByRole("button", { name: "Reaktivieren" }));
    expect(await screen.findByText("2 Adressen reaktiviert.")).toBeInTheDocument();

    await user.click(screen.getByRole("checkbox", { name: "Alle auswählen" }));
    await user.click(screen.getByRole("button", { name: "2 reaktivieren" }));
    await user.click((await confirmIn(/Weiterleitung an 2/)).getByRole("button", { name: "Reaktivieren" }));
    expect(await screen.findByText("Gerade nicht möglich.")).toBeInTheDocument();
  });

  it("offers no selection to reactivate with only the view permission", async () => {
    useMe({ permissions: STATE_PERMS });
    statesReturn();
    renderRoute("/kompass/mailer/delivery-states");
    await screen.findByText("gone@foo.com");
    expect(screen.queryByRole("checkbox", { name: "Zeile auswählen" })).not.toBeInTheDocument();
    expect(screen.queryByRole("checkbox", { name: "Alle auswählen" })).not.toBeInTheDocument();
  });

  it("does not reactivate when the confirmation is declined", async () => {
    useMe({ permissions: ["mailer.change_maildeliverystate"] });
    statesReturn();
    let posted = false;
    server.use(
      http.post(api("/api/mailer/delivery-states/reactivate"), () => {
        posted = true;
        return HttpResponse.json({ count: 1 });
      }),
    );
    const { user } = renderRoute("/kompass/mailer/delivery-states");
    await screen.findByText("gone@foo.com");
    await user.click(screen.getAllByRole("checkbox", { name: "Zeile auswählen" })[0]);
    await user.click(screen.getByRole("button", { name: "1 reaktivieren" }));
    await user.click((await confirmIn(/Weiterleitung an 1/)).getByRole("button", { name: "Abbrechen" }));
    expect(posted).toBe(false);
  });

  it("suspends an address by hand, from its record or by entering it", async () => {
    useMe({ permissions: [...STATE_PERMS, "mailer.change_maildeliverystate"] });
    statesReturn();
    const bodies: unknown[] = [];
    server.use(
      http.post(api("/api/mailer/delivery-states/suspend"), async ({ request }) => {
        const body = (await request.json()) as { email: string };
        bodies.push(body);
        return HttpResponse.json({ ...HEALTHY, email: body.email, suspended: true });
      }),
    );
    const { user } = renderRoute("/kompass/mailer/delivery-states");
    // A suspended record offers no "Sperren".
    await user.click(await screen.findByText("gone@foo.com"));
    let modal = within(document.querySelector(".modal") as HTMLElement);
    expect(modal.queryByRole("button", { name: "Sperren" })).not.toBeInTheDocument();
    await user.click(modal.getByRole("button", { name: /schließen/i }));

    await user.click(screen.getByText("ok@foo.com"));
    modal = within(document.querySelector(".modal") as HTMLElement);
    await user.click(modal.getByRole("button", { name: "Sperren" }));
    expect(await screen.findByText("Weiterleitung an ok@foo.com gesperrt.")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Adresse sperren" }));
    modal = within(document.querySelector(".modal") as HTMLElement);
    await user.type(modal.getByLabelText(/E-Mail/), "new@foo.com");
    await user.click(modal.getByRole("button", { name: "Sperren" }));
    expect(await screen.findByText("Weiterleitung an new@foo.com gesperrt.")).toBeInTheDocument();
    expect(bodies).toEqual([{ email: "ok@foo.com" }, { email: "new@foo.com" }]);
    expect(document.querySelector(".modal")).toBeNull();
  });

  it("reports a refused suspension", async () => {
    useMe({ permissions: ["mailer.change_maildeliverystate"] });
    statesReturn();
    server.use(
      http.post(api("/api/mailer/delivery-states/suspend"), () =>
        HttpResponse.json({ detail: "Gerade nicht möglich." }, { status: 422 }),
      ),
    );
    const { user } = renderRoute("/kompass/mailer/delivery-states");
    await screen.findByText("gone@foo.com");
    await user.click(screen.getByRole("button", { name: "Adresse sperren" }));
    const modal = within(document.querySelector(".modal") as HTMLElement);
    await user.type(modal.getByLabelText(/E-Mail/), "new@foo.com");
    await user.click(modal.getByRole("button", { name: "Sperren" }));
    expect(await screen.findByText("Gerade nicht möglich.")).toBeInTheDocument();
  });

  it("closes the suspend dialog without sending anything", async () => {
    useMe({ permissions: [...STATE_PERMS, "mailer.change_maildeliverystate"] });
    statesReturn();
    let called = false;
    server.use(
      http.post(api("/api/mailer/delivery-states/suspend"), () => {
        called = true;
        return HttpResponse.json(HEALTHY);
      }),
    );
    const { user } = renderRoute("/kompass/mailer/delivery-states");
    await user.click(await screen.findByRole("button", { name: "Adresse sperren" }));
    const modal = within(await screen.findByRole("dialog", { name: "Adresse sperren" }));
    await user.click(modal.getByRole("button", { name: "Schließen" }));
    expect(screen.queryByRole("dialog", { name: "Adresse sperren" })).not.toBeInTheDocument();
    expect(called).toBe(false);
  });

  it("offers no manual suspension to viewers", async () => {
    useMe({ permissions: STATE_PERMS });
    statesReturn();
    const { user } = renderRoute("/kompass/mailer/delivery-states");
    await user.click(await screen.findByText("ok@foo.com"));
    expect(screen.queryByRole("button", { name: "Sperren" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Adresse sperren" })).not.toBeInTheDocument();
  });

  it("offers no selection without the permission", async () => {
    // An account that opened the page by its URL; the list itself would be refused.
    useMe({ permissions: [] });
    statesReturn();
    renderRoute("/kompass/mailer/delivery-states");
    await screen.findByText("gone@foo.com");
    expect(screen.queryByRole("checkbox", { name: "Zeile auswählen" })).not.toBeInTheDocument();
  });

  it("shows the last bounce and deletes the record with the delete permission", async () => {
    useMe({ permissions: [...STATE_PERMS, "mailer.delete_maildeliverystate"] });
    statesReturn();
    let deleted = false;
    server.use(
      http.delete(api("/api/mailer/delivery-states/1"), () => {
        deleted = true;
        return new HttpResponse(null, { status: 204 });
      }),
    );
    const { user } = renderRoute("/kompass/mailer/delivery-states");
    await user.click(await screen.findByText("gone@foo.com"));
    const modal = within(await screen.findByRole("dialog"));
    expect(modal.getByText("5.1.1")).toBeInTheDocument();
    expect(modal.getByText(/550 5\.1\.1 User unknown/)).toBeInTheDocument();
    await user.click(modal.getByRole("button", { name: "Löschen" }));
    await user.click((await confirmIn(/Zustellstatus von gone@foo.com löschen/)).getByRole("button", { name: "Löschen" }));
    expect(await screen.findByText("Eintrag gelöscht.")).toBeInTheDocument();
    expect(deleted).toBe(true);
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  });

  it("reports a failed delete, and keeps the button away without the permission", async () => {
    useMe({ permissions: [...STATE_PERMS, "mailer.delete_maildeliverystate"] });
    statesReturn();
    server.use(
      http.delete(api("/api/mailer/delivery-states/2"), () =>
        HttpResponse.json({ detail: "Nicht gefunden." }, { status: 404 }),
      ),
    );
    const { user } = renderRoute("/kompass/mailer/delivery-states");
    await user.click(await screen.findByText("ok@foo.com"));
    const modal = within(await screen.findByRole("dialog"));
    expect(modal.getAllByText("—").length).toBeGreaterThan(0);
    await user.click(modal.getByRole("button", { name: "Löschen" }));
    const dialog = await confirmIn(/Zustellstatus von ok@foo.com löschen/);
    await user.click(dialog.getByRole("button", { name: "Löschen" }));
    expect(await screen.findByText(/Nicht gefunden/)).toBeInTheDocument();
  });

  it("does nothing when the delete is declined", async () => {
    useMe({ permissions: [...STATE_PERMS, "mailer.delete_maildeliverystate"] });
    statesReturn();
    let deleted = false;
    server.use(
      http.delete(api("/api/mailer/delivery-states/1"), () => {
        deleted = true;
        return new HttpResponse(null, { status: 204 });
      }),
    );
    const { user } = renderRoute("/kompass/mailer/delivery-states");
    await user.click(await screen.findByText("gone@foo.com"));
    const modal = within(await screen.findByRole("dialog"));
    await user.click(modal.getByRole("button", { name: "Löschen" }));
    const dialog = await confirmIn(/Zustellstatus von gone@foo.com löschen/);
    await user.click(dialog.getByRole("button", { name: "Abbrechen" }));
    expect(deleted).toBe(false);
    // The record's own modal is still open; nothing closed it.
    expect(screen.getByRole("dialog", { name: "gone@foo.com" })).toBeInTheDocument();
  });

  it("hides the delete button without the delete permission", async () => {
    useMe({ permissions: STATE_PERMS });
    statesReturn();
    const { user } = renderRoute("/kompass/mailer/delivery-states");
    await user.click(await screen.findByText("gone@foo.com"));
    const modal = within(await screen.findByRole("dialog"));
    expect(modal.queryByRole("button", { name: "Löschen" })).not.toBeInTheDocument();
    await user.click(modal.getByRole("button", { name: /Schließen|×/ }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  });
});

/* --- Zustellprotokoll ----------------------------------------------------- */

function attempt(n: number, extra: Record<string, unknown> = {}) {
  return {
    id: n,
    created_at: "2026-12-01T08:00:00Z",
    address: "jugend@example.org",
    recipient: `r${n}@foo.com`,
    subject: `Nachricht ${n}`,
    message_id: `<m${n}@example.org>`,
    envelope_from: "",
    sent_at: "2026-12-01T08:00:05Z",
    bounced_at: null,
    bounce_status: "",
    ...extra,
  };
}

describe("mailer — Zustellprotokoll", () => {
  it("searches, filters and pages the audit trail on the server", async () => {
    useMe({ permissions: ["mailer.view_deliveryattempt"] });
    const requests: URLSearchParams[] = [];
    server.use(
      http.get(api("/api/mailer/delivery-attempts"), ({ request }) => {
        const params = new URL(request.url).searchParams;
        requests.push(params);
        const offset = Number(params.get("offset"));
        return HttpResponse.json({
          total: ATTEMPTS_PAGE_SIZE + 1,
          items: [
            attempt(offset + 1, {
              bounced_at: "2026-12-01T09:00:00Z",
              bounce_status: "5.1.1",
              envelope_from: "chef@foo.com",
            }),
          ],
          addresses: ["jugend@example.org", "vorstand@example.org"],
        });
      }),
    );
    const { user } = renderRoute("/kompass/mailer/delivery-attempts");
    expect(await screen.findByText("r1@foo.com")).toBeInTheDocument();
    expect(screen.getByText(`${ATTEMPTS_PAGE_SIZE + 1} Zustellungen`)).toBeInTheDocument();
    expect(requests[0].get("limit")).toBe(String(ATTEMPTS_PAGE_SIZE));
    expect(screen.getByRole("button", { name: "Zurück" })).toBeDisabled();

    await user.click(screen.getByRole("button", { name: "Weiter" }));
    expect(await screen.findByText(`r${ATTEMPTS_PAGE_SIZE + 1}@foo.com`)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Weiter" })).toBeDisabled();
    await user.click(screen.getByRole("button", { name: "Zurück" }));
    expect(await screen.findByText("r1@foo.com")).toBeInTheDocument();

    await user.type(screen.getByRole("searchbox", { name: "Suchen" }), "  chef ");
    await user.click(screen.getByRole("button", { name: "Suchen" }));
    await waitFor(() => expect(requests[requests.length - 1].get("q")).toBe("chef"));

    await user.click(screen.getByText("Adresse:"));
    await user.click(
      within(document.querySelector(".ms-dropdown") as HTMLElement).getByText("vorstand@example.org"),
    );
    await waitFor(() =>
      expect(requests[requests.length - 1].get("address")).toBe("vorstand@example.org"),
    );
    expect(requests[requests.length - 1].get("offset")).toBe("0");

    await user.click(await screen.findByText("r1@foo.com"));
    const modal = within(await screen.findByRole("dialog"));
    expect(modal.getByText("<m1@example.org>")).toBeInTheDocument();
    expect(modal.getByText("chef@foo.com")).toBeInTheDocument();
    expect(modal.getByText("5.1.1")).toBeInTheDocument();
    await user.click(modal.getByRole("button", { name: /Schließen|×/ }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  });

  it("shows one page without paging controls, and the empty fields as dashes", async () => {
    useMe({ permissions: ["mailer.change_deliveryattempt"] });
    server.use(
      http.get(api("/api/mailer/delivery-attempts"), () =>
        HttpResponse.json({
          total: 1,
          items: [attempt(1, { subject: "", sent_at: null })],
          addresses: ["jugend@example.org"],
        }),
      ),
    );
    const { user } = renderRoute("/kompass/mailer/delivery-attempts");
    await user.click(await screen.findByText("r1@foo.com"));
    expect(screen.queryByRole("button", { name: "Weiter" })).not.toBeInTheDocument();
    const modal = within(await screen.findByRole("dialog"));
    expect(modal.getAllByText("—").length).toBeGreaterThanOrEqual(4);
  });

  it("says so when nothing matches", async () => {
    useMe({ permissions: ["mailer.view_deliveryattempt"] });
    server.use(
      http.get(api("/api/mailer/delivery-attempts"), () =>
        HttpResponse.json({ total: 0, items: [], addresses: [] }),
      ),
    );
    renderRoute("/kompass/mailer/delivery-attempts");
    expect(await screen.findByText("Keine Zustellungen gefunden.")).toBeInTheDocument();
  });
});
