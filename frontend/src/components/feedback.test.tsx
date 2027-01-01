import { screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import {
  api,
  DEFAULT_ME,
  djangoValidation,
  http,
  HttpResponse,
  server,
  useMe,
  grant,
} from "../test/server";
import { renderRoute, renderWithApp } from "../test/utils";
import { draftKey } from "./feedbackDraft";
import { SiteHeader } from "./SiteHeader";

const anon = { authenticated: false as const, route: "/" };

function navReturns() {
  server.use(
    http.get(api("/api/startpage/public/navigation"), () =>
      HttpResponse.json({ root_section: null, sections: [], groups: [] }),
    ),
  );
}

describe("feedback button", () => {
  it("is in the chrome of the public site and of Kompass alike", async () => {
    navReturns();
    renderWithApp(<SiteHeader variant="public" />, anon);
    expect(await screen.findByRole("button", { name: /Feedback/ })).toBeInTheDocument();

    const app = renderWithApp(<SiteHeader variant="app" />, { route: "/kompass" });
    expect(
      await within(app.container).findByRole("button", { name: /Feedback/ }),
    ).toBeInTheDocument();
  });

  it("sends a note with the current page and reports back", async () => {
    navReturns();
    let body: Record<string, unknown> | null = null;
    server.use(
      http.post(api("/api/feedback"), async ({ request }) => {
        body = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json({ id: 1, message: "x", created: "2026-09-14T10:00:00Z" });
      }),
    );
    const { user } = renderWithApp(<SiteHeader variant="public" />, {
      ...anon,
      route: "/gruppen?x=1",
    });

    await user.click(await screen.findByRole("button", { name: /Feedback/ }));
    const dialog = within(await screen.findByRole("dialog"));
    await user.type(dialog.getByLabelText("Dein Feedback"), "Der Button klemmt.");
    await user.click(dialog.getByRole("button", { name: "Absenden" }));

    await waitFor(() => expect(body).not.toBeNull());
    const sent = body as unknown as { message: string; page_url: string; user_agent: string };
    expect(sent.message).toBe("Der Button klemmt.");
    // Context is on by default, and it is the page the sender was actually on.
    expect(sent.page_url).toContain("/gruppen?x=1");
    expect(sent.user_agent).not.toBe("");
    expect(await screen.findByText("Danke für dein Feedback!")).toBeInTheDocument();
  });

  it("sends nothing about the page when the context is unticked", async () => {
    navReturns();
    let body: Record<string, unknown> | null = null;
    server.use(
      http.post(api("/api/feedback"), async ({ request }) => {
        body = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json({ id: 1, message: "x", created: "2026-09-14T10:00:00Z" });
      }),
    );
    const { user } = renderWithApp(<SiteHeader variant="public" />, anon);

    await user.click(await screen.findByRole("button", { name: /Feedback/ }));
    const dialog = within(await screen.findByRole("dialog"));
    await user.type(dialog.getByLabelText("Dein Feedback"), "Nur ein Lob.");
    await user.click(dialog.getByLabelText(/Aktuelle Seite mitsenden/));
    await user.click(dialog.getByRole("button", { name: "Absenden" }));

    await waitFor(() => expect(body).not.toBeNull());
    expect(body).toMatchObject({ page_url: "", user_agent: "" });
  });

  it("shows what would be sent, so the checkbox is an informed choice", async () => {
    navReturns();
    const { user } = renderWithApp(<SiteHeader variant="public" />, {
      ...anon,
      route: "/impressum",
    });
    await user.click(await screen.findByRole("button", { name: /Feedback/ }));

    const dialog = within(await screen.findByRole("dialog"));
    expect(dialog.getByText(/\/impressum/)).toBeInTheDocument();
  });

  it("tells the sender, before submitting, that commercial AI models read the note", async () => {
    navReturns();
    const { user } = renderWithApp(<SiteHeader variant="public" />, anon);
    await user.click(await screen.findByRole("button", { name: /Feedback/ }));

    const dialog = within(await screen.findByRole("dialog"));
    expect(dialog.getByRole("note")).toHaveTextContent(
      /von kommerziellen KI-Modellen gelesen und verarbeitet/,
    );
    expect(dialog.getByRole("note")).toHaveTextContent(/keine sensiblen persönlichen Daten/);
  });

  it("will not send an empty note", async () => {
    navReturns();
    const { user } = renderWithApp(<SiteHeader variant="public" />, anon);
    await user.click(await screen.findByRole("button", { name: /Feedback/ }));

    const dialog = within(await screen.findByRole("dialog"));
    expect(dialog.getByRole("button", { name: "Absenden" })).toBeDisabled();
    await user.type(dialog.getByLabelText("Dein Feedback"), "  ");
    expect(dialog.getByRole("button", { name: "Absenden" })).toBeDisabled();
  });

  it("keeps the note when the server refuses it", async () => {
    navReturns();
    server.use(
      http.post(api("/api/feedback"), () =>
        HttpResponse.json({ detail: "Zu lang." }, { status: 422 }),
      ),
    );
    const { user } = renderWithApp(<SiteHeader variant="public" />, anon);
    await user.click(await screen.findByRole("button", { name: /Feedback/ }));

    const dialog = within(await screen.findByRole("dialog"));
    await user.type(dialog.getByLabelText("Dein Feedback"), "Ein Hinweis.");
    await user.click(dialog.getByRole("button", { name: "Absenden" }));

    expect(await screen.findByText("Zu lang.")).toBeInTheDocument();
    expect(screen.getByDisplayValue("Ein Hinweis.")).toBeInTheDocument();
  });

  it("says in words that the note did not arrive, and keeps it for another try", async () => {
    // taxis #678: a request without any response showed the browser's "Failed to fetch".
    navReturns();
    let attempts = 0;
    let body: Record<string, unknown> | null = null;
    server.use(
      http.post(api("/api/feedback"), async ({ request }) => {
        attempts += 1;
        if (attempts === 1) return HttpResponse.error();
        body = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json({ id: 1, message: "x", created: "2026-09-14T10:00:00Z" });
      }),
    );
    const { user } = renderWithApp(<SiteHeader variant="public" />, anon);
    await user.click(await screen.findByRole("button", { name: /Feedback/ }));

    const dialog = within(await screen.findByRole("dialog"));
    await user.type(dialog.getByLabelText("Dein Feedback"), "Ein Verbesserungsvorschlag.");
    await user.click(dialog.getByRole("button", { name: "Absenden" }));

    const alert = await dialog.findByRole("alert");
    expect(alert).toHaveTextContent(/Keine Verbindung zum Server/);
    expect(alert).toHaveTextContent(/Dein Text bleibt erhalten/);
    expect(screen.queryByText(/Failed to fetch/)).not.toBeInTheDocument();
    expect(dialog.getByLabelText("Dein Feedback")).toHaveValue("Ein Verbesserungsvorschlag.");

    await user.click(dialog.getByRole("button", { name: "Absenden" }));
    await waitFor(() => expect(body).not.toBeNull());
    expect((body as unknown as { message: string }).message).toBe("Ein Verbesserungsvorschlag.");
  });

  it("keeps the text when the server fails", async () => {
    navReturns();
    server.use(
      http.post(api("/api/feedback"), () =>
        HttpResponse.json({ detail: "Traceback …" }, { status: 500 }),
      ),
    );
    const { user } = renderWithApp(<SiteHeader variant="public" />, anon);
    await user.click(await screen.findByRole("button", { name: /Feedback/ }));

    const dialog = within(await screen.findByRole("dialog"));
    await user.type(dialog.getByLabelText("Dein Feedback"), "Ein Hinweis.");
    await user.click(dialog.getByRole("button", { name: "Absenden" }));

    expect(await dialog.findByRole("alert")).toHaveTextContent(/Serverfehler/);
    // What the server said is for the logs, not for the sender.
    expect(dialog.queryByText(/Traceback/)).not.toBeInTheDocument();
    expect(dialog.getByLabelText("Dein Feedback")).toHaveValue("Ein Hinweis.");
  });

  it("keeps a draft per user, so the next one at the device does not see it", async () => {
    navReturns();
    useMe({ user_id: 2 });
    const first = renderWithApp(<SiteHeader variant="app" />, { route: "/kompass" });
    await first.user.click(await screen.findByRole("button", { name: /Feedback/ }));
    let dialog = within(await screen.findByRole("dialog"));
    await first.user.type(dialog.getByLabelText("Dein Feedback"), "Von Hannah");
    await waitFor(() => expect(sessionStorage.getItem(draftKey(2))).toBe("Von Hannah"));
    expect(sessionStorage.getItem(draftKey(null))).toBeNull();
    first.unmount();

    // Someone else signs in in the same tab.
    useMe({ user_id: 3 });
    const second = renderWithApp(<SiteHeader variant="app" />, { route: "/kompass" });
    await second.user.click(await screen.findByRole("button", { name: /Feedback/ }));
    dialog = within(await screen.findByRole("dialog"));
    await second.user.type(dialog.getByLabelText("Dein Feedback"), "Von Ben");
    expect(dialog.getByLabelText("Dein Feedback")).toHaveValue("Von Ben");
    expect(sessionStorage.getItem(draftKey(2))).toBe("Von Hannah");
    await waitFor(() => expect(sessionStorage.getItem(draftKey(3))).toBe("Von Ben"));
  });

  it("keeps what was typed before it is known whose draft it is", async () => {
    navReturns();
    let answer: () => void = () => {};
    server.use(
      http.get(api("/api/members/me"), async () => {
        await new Promise<void>((resolve) => (answer = resolve));
        return HttpResponse.json({ ...DEFAULT_ME, user_id: 4 });
      }),
    );
    const { user } = renderWithApp(<SiteHeader variant="app" />, { route: "/kompass" });
    await user.click(await screen.findByRole("button", { name: /Feedback/ }));
    const dialog = within(await screen.findByRole("dialog"));
    await user.type(dialog.getByLabelText("Dein Feedback"), "Schnell");
    expect(sessionStorage.getItem(draftKey(null))).toBeNull();

    answer();
    await waitFor(() => expect(sessionStorage.getItem(draftKey(4))).toBe("Schnell"));
    expect(dialog.getByLabelText("Dein Feedback")).toHaveValue("Schnell");
  });

  it("drops a draft kept before drafts were per user", async () => {
    navReturns();
    sessionStorage.setItem("kompass.feedback.draft", "Wessen?");
    const { user } = renderWithApp(<SiteHeader variant="public" />, anon);
    await user.click(await screen.findByRole("button", { name: /Feedback/ }));
    const dialog = within(await screen.findByRole("dialog"));
    expect(dialog.getByLabelText("Dein Feedback")).toHaveValue("");
    expect(sessionStorage.getItem("kompass.feedback.draft")).toBeNull();
  });

  it("keeps an unsent note across closing the dialog, and forgets it once sent", async () => {
    navReturns();
    server.use(
      http.post(api("/api/feedback"), () =>
        HttpResponse.json({ id: 1, message: "x", created: "2026-09-14T10:00:00Z" }),
      ),
    );
    const { user } = renderWithApp(<SiteHeader variant="public" />, anon);
    await user.click(await screen.findByRole("button", { name: /Feedback/ }));
    let dialog = within(await screen.findByRole("dialog"));
    await user.type(dialog.getByLabelText("Dein Feedback"), "Halb geschrieben");
    await user.click(dialog.getByRole("button", { name: "Abbrechen" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    // Through a reload too: the draft is in the tab's session storage.
    expect(sessionStorage.getItem(draftKey(null))).toBe("Halb geschrieben");

    await user.click(screen.getByRole("button", { name: /Feedback/ }));
    dialog = within(await screen.findByRole("dialog"));
    expect(dialog.getByLabelText("Dein Feedback")).toHaveValue("Halb geschrieben");
    await user.click(dialog.getByRole("button", { name: "Absenden" }));
    expect(await screen.findByText("Danke für dein Feedback!")).toBeInTheDocument();
    expect(sessionStorage.getItem(draftKey(null))).toBeNull();

    await user.click(screen.getByRole("button", { name: /Feedback/ }));
    dialog = within(await screen.findByRole("dialog"));
    expect(dialog.getByLabelText("Dein Feedback")).toHaveValue("");
  });

  it("still works where the browser refuses storage", async () => {
    navReturns();
    // Only the session storage refuses; the sign-in token lives in localStorage.
    const { getItem, setItem } = Storage.prototype;
    const spies = [
      vi.spyOn(Storage.prototype, "getItem").mockImplementation(function (this: Storage, key) {
        if (this === sessionStorage) throw new DOMException("denied", "SecurityError");
        return getItem.call(this, key);
      }),
      vi.spyOn(Storage.prototype, "setItem").mockImplementation(function (
        this: Storage,
        key,
        value,
      ) {
        if (this === sessionStorage) throw new DOMException("denied", "SecurityError");
        setItem.call(this, key, value);
      }),
    ];
    try {
      const { user } = renderWithApp(<SiteHeader variant="public" />, anon);
      await user.click(await screen.findByRole("button", { name: /Feedback/ }));
      const dialog = within(await screen.findByRole("dialog"));
      await user.type(dialog.getByLabelText("Dein Feedback"), "Ohne Speicher.");
      expect(dialog.getByLabelText("Dein Feedback")).toHaveValue("Ohne Speicher.");
    } finally {
      for (const spy of spies) spy.mockRestore();
    }
  });

  it("counts down once the note nears the limit", async () => {
    navReturns();
    const { user } = renderWithApp(<SiteHeader variant="public" />, anon);
    await user.click(await screen.findByRole("button", { name: /Feedback/ }));

    const dialog = within(await screen.findByRole("dialog"));
    await user.click(dialog.getByLabelText("Dein Feedback"));
    await user.paste("a".repeat(4950));

    expect(await dialog.findByText("Noch 50 Zeichen.")).toBeInTheDocument();
    expect(dialog.getByRole("button", { name: "Absenden" })).toBeEnabled();
  });

  it("will not send a note over the limit, and says by how much", async () => {
    navReturns();
    const { user } = renderWithApp(<SiteHeader variant="public" />, anon);
    await user.click(await screen.findByRole("button", { name: /Feedback/ }));

    const dialog = within(await screen.findByRole("dialog"));
    await user.click(dialog.getByLabelText("Dein Feedback"));
    await user.paste("a".repeat(5010));

    expect(await dialog.findByText("10 Zeichen zu viel.")).toBeInTheDocument();
    expect(dialog.getByRole("button", { name: "Absenden" })).toBeDisabled();
  });

  it("sends arrows and emoji as typed, counting an emoji as one character", async () => {
    // taxis #680: such characters had to be written out as `U+2192`.
    navReturns();
    let body: Record<string, unknown> | null = null;
    server.use(
      http.post(api("/api/feedback"), async ({ request }) => {
        body = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json({ id: 1, message: "x", created: "2026-09-14T10:00:00Z" });
      }),
    );
    const { user } = renderWithApp(<SiteHeader variant="public" />, anon);
    await user.click(await screen.findByRole("button", { name: /Feedback/ }));

    const dialog = within(await screen.findByRole("dialog"));
    await user.click(dialog.getByLabelText("Dein Feedback"));
    const note = "Pfeil → und Daumen 👍" + "👍".repeat(4580);
    await user.paste(note);
    // 4600 characters, though twice as many UTF-16 units.
    expect(await dialog.findByText("Noch 400 Zeichen.")).toBeInTheDocument();
    await user.click(dialog.getByRole("button", { name: "Absenden" }));

    await waitFor(() => expect(body).not.toBeNull());
    expect((body as unknown as { message: string }).message).toBe(note);
  });

  it("shows the server's objection to the note on the field", async () => {
    navReturns();
    server.use(
      http.post(api("/api/feedback"), () => djangoValidation({ message: ["Zu kurz."] })),
    );
    const { user } = renderWithApp(<SiteHeader variant="public" />, anon);
    await user.click(await screen.findByRole("button", { name: /Feedback/ }));

    const dialog = within(await screen.findByRole("dialog"));
    await user.type(dialog.getByLabelText("Dein Feedback"), "x");
    await user.click(dialog.getByRole("button", { name: "Absenden" }));

    expect(await dialog.findByText("Zu kurz.")).toBeInTheDocument();
  });

  it("closes without sending on Abbrechen", async () => {
    navReturns();
    let sent = false;
    server.use(
      http.post(api("/api/feedback"), () => {
        sent = true;
        return HttpResponse.json({ id: 1, message: "x", created: "2026-09-14T10:00:00Z" });
      }),
    );
    const { user } = renderWithApp(<SiteHeader variant="public" />, anon);
    await user.click(await screen.findByRole("button", { name: /Feedback/ }));

    const dialog = within(await screen.findByRole("dialog"));
    await user.type(dialog.getByLabelText("Dein Feedback"), "verworfen");
    await user.click(dialog.getByRole("button", { name: "Abbrechen" }));

    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    expect(sent).toBe(false);
  });
});

describe("feedback inbox", () => {
  const ROWS = [
    {
      id: 2,
      message: "Der Kalender lädt nicht.\nZweite Zeile",
      created: "2026-09-14T10:30:00Z",
      submitted_by: { id: 7, name: "Hannah Beckers" },
      page_url: "http://localhost/kompass/events",
      has_context: true,
      resolved_at: null,
      responses: [],
      can_respond: true,
    },
    {
      id: 1,
      message: "Schöne Seite!",
      created: "2026-09-13T08:00:00Z",
      submitted_by: null,
      page_url: "",
      has_context: false,
      resolved_at: "2026-09-15T09:00:00Z",
      responses: [],
      can_respond: false,
    },
  ];

  function listReturns(rows: unknown[] = ROWS) {
    server.use(http.get(api("/api/feedback"), () => HttpResponse.json(rows)));
  }

  it("lists what came in, naming anonymous senders as such", async () => {
    listReturns();
    renderRoute("/kompass/feedback");

    await screen.findByText(/Der Kalender lädt nicht\./);
    // Scoped to the table: the signed-in user's own name is also in the chrome.
    const table = within(document.querySelector(".data-table") as HTMLElement);
    expect(table.getByText("Hannah Beckers")).toBeInTheDocument();
    expect(table.getByText("ohne Konto")).toBeInTheDocument();
    expect(table.getByText("mitgesendet")).toBeInTheDocument();
    expect(table.getByText("offen")).toBeInTheDocument();
    expect(table.getByText("erledigt")).toBeInTheDocument();
  });

  it("says so when nothing has come in", async () => {
    listReturns([]);
    renderRoute("/kompass/feedback");
    expect(await screen.findByText("Noch kein Feedback eingegangen.")).toBeInTheDocument();
  });

  it("opens one and shows the context it carried", async () => {
    listReturns();
    server.use(
      http.get(api("/api/feedback/2"), () =>
        HttpResponse.json({ ...ROWS[0], user_agent: "Mozilla/5.0" }),
      ),
    );
    const { user } = renderRoute("/kompass/feedback");
    await user.click(await screen.findByText(/Der Kalender lädt nicht\./));

    expect(await screen.findByText(/Zweite Zeile/)).toBeInTheDocument();
    expect(screen.getByText("http://localhost/kompass/events")).toBeInTheDocument();
    expect(screen.getByText("Mozilla/5.0")).toBeInTheDocument();
  });

  it("hides answering, resolving and deleting with feedback.view alone", async () => {
    // Changing and deleting are one capability, feedback.manage.
    useMe({ grants: grant("feedback.view") });
    listReturns();
    server.use(
      http.get(api("/api/feedback/1"), () => HttpResponse.json({ ...ROWS[1], user_agent: "" })),
    );
    renderRoute("/kompass/feedback/1");
    await screen.findByRole("button", { name: "Zurück" });
    expect(screen.queryByRole("button", { name: "Wieder öffnen" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Löschen" })).not.toBeInTheDocument();
  });

  it("deletes once confirmed", async () => {
    useMe({ grants: grant("feedback.manage") });
    listReturns();
    let deleted = false;
    server.use(
      http.get(api("/api/feedback/1"), () => HttpResponse.json({ ...ROWS[1], user_agent: "" })),
      http.delete(api("/api/feedback/1"), () => {
        deleted = true;
        return new HttpResponse(null, { status: 204 });
      }),
    );
    const { user } = renderRoute("/kompass/feedback/1");
    await user.click(await screen.findByRole("button", { name: "Löschen" }));
    await user.click(
      within(await screen.findByRole("dialog")).getByRole("button", { name: "Löschen" }),
    );
    await waitFor(() => expect(deleted).toBe(true));
  });

  it("hides the resolve action without feedback.view, which resolving needs too", async () => {
    useMe({ grants: grant("feedback.manage") });
    listReturns();
    server.use(
      http.get(api("/api/feedback/2"), () => HttpResponse.json({ ...ROWS[0], user_agent: "" })),
    );
    renderRoute("/kompass/feedback/2");
    await screen.findByRole("button", { name: "Löschen" });
    expect(
      screen.queryByRole("button", { name: "Als erledigt markieren" }),
    ).not.toBeInTheDocument();
  });

  it("marks open feedback as resolved", async () => {
    useMe({ grants: grant("feedback.view", "feedback.manage") });
    listReturns();
    let resolved = false;
    server.use(
      http.get(api("/api/feedback/2"), () => HttpResponse.json({ ...ROWS[0], user_agent: "" })),
      http.post(api("/api/feedback/2/resolve"), () => {
        resolved = true;
        return HttpResponse.json({
          ...ROWS[0],
          user_agent: "",
          resolved_at: "2026-10-11T12:00:00Z",
          resolved_by: { id: 7, name: "Hannah Beckers" },
        });
      }),
    );
    const { user } = renderRoute("/kompass/feedback/2");
    await user.click(await screen.findByRole("button", { name: "Als erledigt markieren" }));
    await waitFor(() => expect(resolved).toBe(true));
    expect(await screen.findByText("Feedback als erledigt markiert.")).toBeInTheDocument();
  });

  it("reopens resolved feedback and says who closed it", async () => {
    useMe({ grants: grant("feedback.view", "feedback.manage") });
    listReturns();
    let reopened = false;
    server.use(
      http.get(api("/api/feedback/1"), () =>
        HttpResponse.json({
          ...ROWS[1],
          user_agent: "",
          resolved_by: { id: 7, name: "Hannah Beckers" },
        }),
      ),
      http.post(api("/api/feedback/1/reopen"), () => {
        reopened = true;
        return HttpResponse.json({ ...ROWS[1], user_agent: "", resolved_at: null });
      }),
    );
    const { user } = renderRoute("/kompass/feedback/1");
    expect(await screen.findByText(/von Hannah Beckers/)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Wieder öffnen" }));
    await waitFor(() => expect(reopened).toBe(true));
  });

  it("answers the sender and resolves in the same step", async () => {
    useMe({ grants: grant("feedback.view", "feedback.manage") });
    listReturns();
    let body: unknown = null;
    let current: Record<string, unknown> = { ...ROWS[0], user_agent: "" };
    server.use(
      http.get(api("/api/feedback/2"), () => HttpResponse.json(current)),
      http.post(api("/api/feedback/2/respond"), async ({ request }) => {
        body = await request.json();
        current = {
          ...ROWS[0],
          user_agent: "",
          resolved_at: "2026-10-11T12:00:00Z",
          resolved_by: { id: 7, name: "Hannah Beckers" },
          responses: [
            {
              id: 1,
              message: "Ist behoben, danke!",
              created: "2026-10-11T12:00:00Z",
              author: { id: 7, name: "Hannah Beckers" },
            },
          ],
        };
        return HttpResponse.json(current);
      }),
    );
    const { user } = renderRoute("/kompass/feedback/2");
    expect(await screen.findByText("Noch keine Antwort gesendet.")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Antworten" }));

    const dialog = within(await screen.findByRole("dialog"));
    const send = dialog.getByRole("button", { name: "Senden" });
    expect(send).toBeDisabled();
    const resolve = dialog.getByLabelText("Zugleich als erledigt markieren");
    expect(resolve).not.toBeChecked();
    // The same limit the server enforces.
    expect(dialog.getByLabelText("Antwort")).toHaveAttribute("maxlength", "5000");
    await user.type(dialog.getByLabelText("Antwort"), "Ist behoben, danke!");
    await user.click(resolve);
    await user.click(send);

    await waitFor(() => expect(body).toEqual({ message: "Ist behoben, danke!", resolve: true }));
    expect(await screen.findByText("Antwort gesendet.")).toBeInTheDocument();
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(screen.getByText("Ist behoben, danke!")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Wieder öffnen" })).toBeInTheDocument();
  });

  it("offers no resolving when answering resolved feedback", async () => {
    useMe({ grants: grant("feedback.view", "feedback.manage") });
    listReturns();
    server.use(
      http.get(api("/api/feedback/2"), () =>
        HttpResponse.json({ ...ROWS[0], user_agent: "", resolved_at: "2026-10-11T12:00:00Z" }),
      ),
    );
    const { user } = renderRoute("/kompass/feedback/2");
    await user.click(await screen.findByRole("button", { name: "Antworten" }));
    const dialog = within(await screen.findByRole("dialog"));
    expect(dialog.queryByLabelText("Zugleich als erledigt markieren")).not.toBeInTheDocument();
  });

  it("keeps the dialog open when the answer cannot be sent", async () => {
    useMe({ grants: grant("feedback.view", "feedback.manage") });
    listReturns();
    server.use(
      http.get(api("/api/feedback/2"), () => HttpResponse.json({ ...ROWS[0], user_agent: "" })),
      http.post(api("/api/feedback/2/respond"), () =>
        HttpResponse.json(
          {
            detail: ["Die E-Mail konnte nicht gesendet werden."],
            errors: { message: ["Die E-Mail konnte nicht gesendet werden."] },
          },
          { status: 422 },
        ),
      ),
    );
    const { user } = renderRoute("/kompass/feedback/2");
    await user.click(await screen.findByRole("button", { name: "Antworten" }));
    const dialog = within(await screen.findByRole("dialog"));
    await user.type(dialog.getByLabelText("Antwort"), "Danke!");
    await user.click(dialog.getByRole("button", { name: "Senden" }));
    expect(await screen.findByText(/konnte nicht gesendet werden/)).toBeInTheDocument();
    expect(screen.getByRole("dialog")).toBeInTheDocument();
  });

  it("cannot answer a sender without an address, and says why", async () => {
    useMe({ grants: grant("feedback.view", "feedback.manage") });
    listReturns();
    server.use(
      http.get(api("/api/feedback/1"), () => HttpResponse.json({ ...ROWS[1], user_agent: "" })),
    );
    renderRoute("/kompass/feedback/1");
    expect(await screen.findByRole("button", { name: "Antworten" })).toBeDisabled();
    expect(screen.getByText(/Antworten geht nur, wenn/)).toBeInTheDocument();
  });

  it("shows the earlier answers as a thread", async () => {
    listReturns();
    server.use(
      http.get(api("/api/feedback/2"), () =>
        HttpResponse.json({
          ...ROWS[0],
          user_agent: "",
          responses: [
            {
              id: 1,
              message: "Wir schauen es uns an.",
              created: "2026-09-15T08:00:00Z",
              author: null,
            },
            {
              id: 2,
              message: "Jetzt behoben.",
              created: "2026-09-16T08:00:00Z",
              author: { id: 7, name: "Jonas Keller" },
            },
          ],
        }),
      ),
    );
    renderRoute("/kompass/feedback/2");
    const thread = within(await screen.findByRole("region", { name: "Antworten" }));
    expect(await thread.findByText("Wir schauen es uns an.")).toBeInTheDocument();
    expect(thread.getByText("Jetzt behoben.")).toBeInTheDocument();
    expect(thread.getByText(/Jonas Keller/)).toBeInTheDocument();
  });
});
