import { screen, waitFor, within } from "@testing-library/react";
import { beforeAll, describe, expect, it, vi } from "vitest";

import { api, DEFAULT_ME, http, HttpResponse, server, useMe, grant } from "../../test/server";
import { renderRoute } from "../../test/utils";

const CREATE = grant("accounts.tokens");
const dropdown = () => within(document.querySelector(".ms-dropdown") as HTMLElement);

const TOKEN = {
  id: 1,
  name: "Feedback abholen",
  read_only: true,
  anonymised: false,
  created: "2026-10-19T20:00:00Z",
  expires: "2099-11-18T20:00:00Z",
  user: { id: 2, username: "hannah.becker" },
  created_by: { id: 2, username: "hannah.becker" },
};

function listReturns(rows: unknown[] = [TOKEN]) {
  server.use(http.get(api("/api/logindata/tokens"), () => HttpResponse.json(rows)));
}

// The workspace is a lazily loaded chunk; load it once up front so its cold
// import does not eat into the first test's budget for finding the page.
beforeAll(async () => {
  await import("../../kompassRoutes");
});

describe("access tokens", () => {
  it("lists one's tokens with their rights and expiry", async () => {
    listReturns([
      TOKEN,
      { ...TOKEN, id: 2, name: "Altes Skript", read_only: false, expires: "2020-01-01T00:00:00Z" },
    ]);
    renderRoute("/kompass/tokens");
    expect(await screen.findByText("Feedback abholen")).toBeInTheDocument();
    expect(screen.getByText("nur lesen")).toBeInTheDocument();
    expect(screen.getByText("lesen und schreiben")).toBeInTheDocument();
    expect(screen.getByText("abgelaufen")).toBeInTheDocument();
  });

  it("labels anonymised tokens clearly", async () => {
    listReturns([{ ...TOKEN, name: "Agent", anonymised: true }]);
    renderRoute("/kompass/tokens");
    expect(await screen.findByText("anonymisiert, nur lesen")).toBeInTheDocument();
    expect(screen.queryByText("nur lesen")).toBeNull();
  });

  it("creates an anonymised token for an agent while they are switched on", async () => {
    useMe({ grants: CREATE });
    listReturns([]);
    let body: Record<string, unknown> | null = null;
    server.use(
      http.get(api("/api/logindata/tokens/options"), () =>
        HttpResponse.json({ anonymised: true, feedback_providers: ["Anthropic (Claude)"] }),
      ),
      http.post(api("/api/logindata/tokens"), async ({ request }) => {
        body = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json(
          { ...TOKEN, anonymised: true, token: "kompass_pat_agent" },
          { status: 201 },
        );
      }),
    );
    const { user } = renderRoute("/kompass/tokens");
    await user.click(await screen.findByRole("button", { name: "Neues Token" }));
    const dialog = within(await screen.findByRole("dialog"));
    await user.type(dialog.getByLabelText(/Name/), "Agent");
    await user.click(await dialog.findByRole("button", { name: /^Art/ }));
    await user.click(dropdown().getByRole("button", { name: "Anonymisiert (für KI-Agenten)" }));
    // Always read-only: there is nothing to choose.
    expect(dialog.queryByRole("button", { name: /^Rechte/ })).toBeNull();
    expect(dialog.getByText(/nur die anonymisierten Tabellen/)).toBeInTheDocument();
    expect(dialog.getByText(/nur an diese Anbieter: Anthropic \(Claude\)/)).toBeInTheDocument();
    await user.click(dialog.getByRole("button", { name: "Erstellen" }));

    await waitFor(() => expect(body).toMatchObject({ anonymised: true, read_only: true }));
    const shown = within(await screen.findByRole("dialog", { name: "Token erstellt" }));
    expect(shown.getByText(/\/api\/anonymised\/catalogue/)).toBeInTheDocument();
  });

  it("says when no provider may read feedback, and shows the server's refusal", async () => {
    useMe({ grants: CREATE });
    listReturns([]);
    server.use(
      http.get(api("/api/logindata/tokens/options"), () =>
        HttpResponse.json({ anonymised: true, feedback_providers: [] }),
      ),
      http.post(api("/api/logindata/tokens"), () =>
        HttpResponse.json(
          { detail: ["Abgeschaltet."], errors: { anonymised: ["Abgeschaltet."] } },
          { status: 422 },
        ),
      ),
    );
    const { user } = renderRoute("/kompass/tokens");
    await user.click(await screen.findByRole("button", { name: "Neues Token" }));
    const dialog = within(await screen.findByRole("dialog"));
    await user.type(dialog.getByLabelText(/Name/), "Agent");
    await user.click(await dialog.findByRole("button", { name: /^Art/ }));
    await user.click(dropdown().getByRole("button", { name: "Anonymisiert (für KI-Agenten)" }));
    expect(dialog.getByText(/Kein KI-Anbieter ist für Feedback freigegeben/)).toBeInTheDocument();
    await user.click(dialog.getByRole("button", { name: "Erstellen" }));
    expect(await dialog.findByText("Abgeschaltet.")).toHaveClass("field-error");
  });

  it("says so when there are none, and offers no creation without the permission", async () => {
    listReturns([]);
    renderRoute("/kompass/tokens");
    expect(await screen.findByText("Du hast keine Zugangstokens.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Neues Token" })).toBeNull();
  });

  it("creates a token and shows it once, ready to copy", async () => {
    useMe({ grants: CREATE });
    listReturns([]);
    let body: unknown = null;
    server.use(
      http.post(api("/api/logindata/tokens"), async ({ request }) => {
        body = await request.json();
        return HttpResponse.json(
          { ...TOKEN, id: 3, name: "Claude", read_only: false, token: "kompass_pat_geheim" },
          { status: 201 },
        );
      }),
    );
    const { user } = renderRoute("/kompass/tokens");
    await user.click(await screen.findByRole("button", { name: "Neues Token" }));

    const dialog = within(await screen.findByRole("dialog"));
    expect(dialog.getByRole("button", { name: "Erstellen" })).toBeDisabled();
    await user.type(dialog.getByLabelText(/Name/), "Claude");
    await user.click(dialog.getByRole("button", { name: /^Rechte/ }));
    await user.click(dropdown().getByRole("button", { name: "Lesen und schreiben" }));
    await user.click(dialog.getByRole("button", { name: /^Gültigkeit/ }));
    await user.click(dropdown().getByRole("button", { name: "90 Tage" }));
    await user.click(dialog.getByRole("button", { name: "Erstellen" }));

    await waitFor(() =>
      expect(body).toEqual({
        name: "Claude",
        read_only: false,
        anonymised: false,
        days: 90,
        user_id: null,
      }),
    );
    const shown = within(await screen.findByRole("dialog", { name: "Token erstellt" }));
    expect(shown.getByText("kompass_pat_geheim")).toBeInTheDocument();
    expect(shown.getByText(/Authorization: Bearer kompass_pat_geheim/)).toBeInTheDocument();

    const copy = vi.spyOn(navigator.clipboard, "writeText");
    await user.click(shown.getByRole("button", { name: "Kopieren" }));
    expect(copy).toHaveBeenCalledWith("kompass_pat_geheim");
    expect(await screen.findByText("Token kopiert.")).toBeInTheDocument();

    // Without clipboard access (an insecure origin, a refused permission) the
    // token stays on screen to be selected by hand.
    copy.mockRejectedValueOnce(new Error("denied"));
    await user.click(shown.getByRole("button", { name: "Kopieren" }));
    expect(await screen.findByText(/Kopieren nicht möglich/)).toBeInTheDocument();

    await user.click(shown.getByRole("button", { name: "Fertig" }));
    expect(screen.queryByText("kompass_pat_geheim")).toBeNull();
  });

  it("creates a token that never expires", async () => {
    useMe({ grants: CREATE });
    listReturns([{ ...TOKEN, expires: null }]);
    let body: Record<string, unknown> | null = null;
    server.use(
      http.post(api("/api/logindata/tokens"), async ({ request }) => {
        body = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json({ ...TOKEN, expires: null, token: "kompass_pat_ewig" }, { status: 201 });
      }),
    );
    const { user } = renderRoute("/kompass/tokens");
    // Listed without an expiry.
    expect(await screen.findByText("unbegrenzt")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Neues Token" }));
    const dialog = within(await screen.findByRole("dialog"));
    await user.type(dialog.getByLabelText(/Name/), "Skript");
    await user.click(dialog.getByRole("button", { name: /^Gültigkeit/ }));
    await user.click(dropdown().getByRole("button", { name: "Unbegrenzt" }));
    expect(dialog.getByText(/Läuft nie ab/)).toBeInTheDocument();
    // Anonymised tokens are switched off: not offered.
    expect(dialog.queryByRole("button", { name: /^Art/ })).toBeNull();
    // Only a superuser picks the account.
    expect(dialog.queryByRole("button", { name: /^Konto/ })).toBeNull();
    await user.click(dialog.getByRole("button", { name: "Erstellen" }));
    await waitFor(() => expect(body).toMatchObject({ days: null, user_id: null }));
  });

  it("lets a superuser create a token for a bot account and see every account's", async () => {
    // A superuser holds every capability, which /me lists.
    useMe({ is_superuser: true, grants: { ...DEFAULT_ME.grants, ...grant("accounts.tokens") } });
    listReturns([TOKEN, { ...TOKEN, id: 4, name: "Bot", user: { id: 9, username: "feedback-bot" } }]);
    let body: Record<string, unknown> | null = null;
    server.use(
      http.get(api("/api/logindata/users"), () =>
        HttpResponse.json([
          { id: 2, username: "hannah.becker", is_active: true, is_staff: true, is_superuser: true },
          { id: 9, username: "feedback-bot", is_active: true, is_staff: false, is_superuser: false },
        ]),
      ),
      http.post(api("/api/logindata/tokens"), async ({ request }) => {
        body = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json(
          { ...TOKEN, id: 5, user: { id: 9, username: "feedback-bot" }, token: "kompass_pat_bot" },
          { status: 201 },
        );
      }),
    );
    const { user } = renderRoute("/kompass/tokens");
    expect(await screen.findByRole("columnheader", { name: "Konto" })).toBeInTheDocument();
    expect(screen.getByText("feedback-bot")).toBeInTheDocument();
    // Who made a token for another account is on record; one's own needs no note.
    expect(screen.getAllByText("erstellt von hannah.becker")).toHaveLength(1);

    await user.click(screen.getByRole("button", { name: "Neues Token" }));
    const dialog = within(await screen.findByRole("dialog"));
    await user.type(dialog.getByLabelText(/Name/), "Feedback-Bot");
    await user.click(dialog.getByRole("button", { name: /^Konto/ }));
    // One's own account is the default, not a choice in the list.
    expect(dropdown().queryByRole("button", { name: "hannah.becker" })).toBeNull();
    await user.click(await dropdown().findByRole("button", { name: "feedback-bot" }));
    await user.click(dialog.getByRole("button", { name: "Erstellen" }));

    await waitFor(() => expect(body).toMatchObject({ user_id: 9 }));
    const shown = within(await screen.findByRole("dialog", { name: "Token erstellt" }));
    expect(shown.getByText("feedback-bot")).toBeInTheDocument();
  });

  it("shows the reason a token was refused on its field", async () => {
    useMe({ grants: CREATE });
    listReturns([]);
    server.use(
      http.post(api("/api/logindata/tokens"), () =>
        HttpResponse.json(
          { detail: ["Gib dem Token einen Namen."], errors: { name: ["Gib dem Token einen Namen."] } },
          { status: 422 },
        ),
      ),
    );
    const { user } = renderRoute("/kompass/tokens");
    await user.click(await screen.findByRole("button", { name: "Neues Token" }));
    const dialog = within(await screen.findByRole("dialog"));
    await user.type(dialog.getByLabelText(/Name/), "x");
    await user.click(dialog.getByRole("button", { name: "Erstellen" }));
    expect(await dialog.findByText("Gib dem Token einen Namen.")).toHaveClass("field-error");

    await user.click(dialog.getByRole("button", { name: "Abbrechen" }));
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("toasts a network failure without field errors, since there are none to show", async () => {
    useMe({ grants: CREATE });
    listReturns([]);
    server.use(http.post(api("/api/logindata/tokens"), () => HttpResponse.error()));
    const { user } = renderRoute("/kompass/tokens");
    await user.click(await screen.findByRole("button", { name: "Neues Token" }));
    const dialog = within(await screen.findByRole("dialog"));
    await user.type(dialog.getByLabelText(/Name/), "Claude");
    await user.click(dialog.getByRole("button", { name: "Erstellen" }));
    expect(await screen.findByText(/Keine Verbindung zum Server/)).toBeInTheDocument();
    // The dialog stays open and unmarked: a network failure carries no field.
    expect(dialog.queryByText(/field-error/)).toBeNull();
  });

  it("shows the reason an expiry was refused on its own field", async () => {
    useMe({ grants: CREATE });
    listReturns([]);
    server.use(
      http.post(api("/api/logindata/tokens"), () =>
        HttpResponse.json(
          { detail: ["Ungültige Gültigkeitsdauer."], errors: { days: ["Ungültige Gültigkeitsdauer."] } },
          { status: 422 },
        ),
      ),
    );
    const { user } = renderRoute("/kompass/tokens");
    await user.click(await screen.findByRole("button", { name: "Neues Token" }));
    const dialog = within(await screen.findByRole("dialog"));
    await user.type(dialog.getByLabelText(/Name/), "Claude");
    await user.click(dialog.getByRole("button", { name: "Erstellen" }));
    expect(await dialog.findByText("Ungültige Gültigkeitsdauer.")).toHaveClass("field-error");
  });

  it("revokes a token after asking", async () => {
    listReturns();
    let revoked = false;
    server.use(
      http.delete(api("/api/logindata/tokens/1"), () => {
        revoked = true;
        return new HttpResponse(null, { status: 204 });
      }),
    );
    const { user } = renderRoute("/kompass/tokens");
    await user.click(await screen.findByRole("button", { name: "Widerrufen" }));
    const confirm = within(await screen.findByRole("dialog"));
    expect(confirm.getByText(/Feedback abholen/)).toBeInTheDocument();
    await user.click(confirm.getByRole("button", { name: "Widerrufen" }));
    await waitFor(() => expect(revoked).toBe(true));
    expect(await screen.findByText("Token widerrufen.")).toBeInTheDocument();
  });

  it("keeps the token when the revocation is cancelled", async () => {
    listReturns();
    let revoked = false;
    server.use(
      http.delete(api("/api/logindata/tokens/1"), () => {
        revoked = true;
        return new HttpResponse(null, { status: 204 });
      }),
    );
    const { user } = renderRoute("/kompass/tokens");
    await user.click(await screen.findByRole("button", { name: "Widerrufen" }));
    const confirm = within(await screen.findByRole("dialog"));
    await user.click(confirm.getByRole("button", { name: "Abbrechen" }));
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(revoked).toBe(false);
    expect(screen.getByText("Feedback abholen")).toBeInTheDocument();
  });

  it("explains a failed revocation instead of silently keeping the token", async () => {
    listReturns();
    server.use(
      http.delete(api("/api/logindata/tokens/1"), () =>
        HttpResponse.json({ detail: "Token bereits widerrufen." }, { status: 400 }),
      ),
    );
    const { user } = renderRoute("/kompass/tokens");
    await user.click(await screen.findByRole("button", { name: "Widerrufen" }));
    const confirm = within(await screen.findByRole("dialog"));
    await user.click(confirm.getByRole("button", { name: "Widerrufen" }));
    expect(await screen.findByText("Token bereits widerrufen.")).toBeInTheDocument();
    // The failed revocation leaves the token listed rather than vanishing.
    expect(screen.getByText("Feedback abholen")).toBeInTheDocument();
  });

  it("is in the user menu for those who may create tokens", async () => {
    useMe({ grants: CREATE });
    listReturns();
    const { user } = renderRoute("/kompass/tokens");
    await user.click(await screen.findByRole("button", { name: /Hannah Beckers/ }));
    expect(await screen.findByRole("link", { name: "Zugangstokens" })).toHaveAttribute(
      "href",
      "/kompass/tokens",
    );
  });

  it("is in the user menu of everyone, who may list and revoke their own", async () => {
    listReturns();
    const { user } = renderRoute("/kompass/tokens");
    await user.click(await screen.findByRole("button", { name: /Hannah Beckers/ }));
    expect(await screen.findByText("Abmelden")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Zugangstokens" })).toBeInTheDocument();
  });
});
