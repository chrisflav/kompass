import { screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { api, djangoValidation, http, HttpResponse, server, DEFAULT_ME, useMe, grant } from "../../test/server";
import { renderRoute } from "../../test/utils";

const ROUTE = "/kompass/youth-leader-search";

const dropdown = () => within(document.querySelector(".ms-dropdown") as HTMLElement);

const OPTIONS = {
  training_categories: [
    { id: 1, name: "Aufbaumodul" },
    { id: 2, name: "Grundausbildung" },
  ],
  activity_categories: [
    { id: 5, name: "Klettern" },
    { id: 6, name: "Wandern" },
  ],
};

const RESULTS = [
  {
    member: { id: 11, name: "Greta Berg" },
    groups: ["Gipfelstürmer", "Kletterkids"],
    trainings: [
      { title: "AM Klettern", date: "2025-05-01", category: "Aufbaumodul", activities: ["Klettern"] },
      { title: "Grundkurs", date: null, category: "Grundausbildung", activities: [] },
    ],
  },
  { member: { id: 12, name: "Hans Alpin" }, groups: ["Bergfüchse"], trainings: [] },
];

/** Grant the search permission on top of the default identity. */
function maySearch() {
  useMe({ grants: { ...DEFAULT_ME.grants, ...grant("members.view_qualifications") } });
}

/** Serve the options and results; returns the query strings the search was called with. */
function serveSearch(rows = RESULTS) {
  const searches: string[] = [];
  server.use(
    http.get(api("/api/members/youth-leaders/search-options"), () => HttpResponse.json(OPTIONS)),
    http.get(api("/api/members/youth-leaders/search"), ({ request }) => {
      searches.push(new URL(request.url).search);
      return HttpResponse.json(rows);
    }),
  );
  return searches;
}

function serveDraft() {
  const drafts: string[] = [];
  server.use(
    http.get(api("/api/members/youth-leaders/11/contact"), ({ request }) => {
      drafts.push(new URL(request.url).search);
      return HttpResponse.json({
        recipient: { id: 11, name: "Greta Berg" },
        subject: "Anfrage: Jugendleiter*in mit passender Qualifikation",
        content: "Hallo Greta,\n\nich suche …",
      });
    }),
  );
  return drafts;
}

describe("youth leader search", () => {
  it("tells a user without the permission so, and asks the API nothing", async () => {
    const searches = serveSearch();
    renderRoute(ROUTE);
    expect(
      await screen.findByText("Dir fehlt die Berechtigung, Qualifikationen einzusehen."),
    ).toBeInTheDocument();
    expect(searches).toEqual([]);
  });

  it("lists every youth leader with groups and passed trainings", async () => {
    maySearch();
    serveSearch();
    renderRoute(ROUTE);

    expect(await screen.findByText("Greta Berg")).toBeInTheDocument();
    expect(screen.getByText("Ergebnisse (2)")).toBeInTheDocument();
    expect(screen.getByText("Gipfelstürmer, Kletterkids")).toBeInTheDocument();
    expect(
      screen.getByText("AM Klettern (Aufbaumodul, Klettern, 1.5.2025)"),
    ).toBeInTheDocument();
    expect(screen.getByText("Grundkurs (Grundausbildung)")).toBeInTheDocument();
    const hans = screen.getByText("Hans Alpin").closest("tr") as HTMLElement;
    expect(within(hans).getByText("—")).toBeInTheDocument();
  });

  it("searches again with the chosen categories", async () => {
    maySearch();
    const searches = serveSearch();
    const { user } = renderRoute(ROUTE);
    await screen.findByText("Greta Berg");

    const [trainingPicker, activityPicker] = screen.getAllByRole("button", { name: "+ Auswählen…" });
    await user.click(trainingPicker);
    await user.click(dropdown().getByRole("button", { name: "Aufbaumodul" }));
    await waitFor(() => expect(searches).toContain("?training_category=1"));

    await user.click(activityPicker);
    await user.click(dropdown().getByRole("button", { name: "Wandern" }));
    await waitFor(() =>
      expect(searches).toContain("?training_category=1&activity_category=6"),
    );
  });

  it("says when nobody matches", async () => {
    maySearch();
    serveSearch([]);
    renderRoute(ROUTE);
    expect(
      await screen.findByText("Keine Jugendleiter*innen mit den gewählten Qualifikationen gefunden."),
    ).toBeInTheDocument();
  });
});

describe("youth leader search — contact", () => {
  it("prefills the mail for the searched qualifications and sends the edited text", async () => {
    maySearch();
    const searches = serveSearch();
    const drafts = serveDraft();
    let sent: unknown = null;
    server.use(
      http.post(api("/api/members/youth-leaders/11/contact"), async ({ request }) => {
        sent = await request.json();
        return new HttpResponse(null, { status: 204 });
      }),
    );
    const { user } = renderRoute(ROUTE);
    await screen.findByText("Greta Berg");
    await user.click(screen.getAllByRole("button", { name: "+ Auswählen…" })[0]);
    await user.click(dropdown().getByRole("button", { name: "Grundausbildung" }));
    await waitFor(() => expect(searches).toContain("?training_category=2"));

    const greta = screen.getByText("Greta Berg").closest("tr") as HTMLElement;
    await user.click(within(greta).getByRole("button", { name: "Kontaktieren" }));

    const dialog = await screen.findByRole("dialog", { name: "Greta Berg kontaktieren" });
    const subject = await within(dialog).findByDisplayValue(
      "Anfrage: Jugendleiter*in mit passender Qualifikation",
    );
    expect(drafts).toEqual(["?training_category=2"]);
    await user.clear(subject);
    await user.type(subject, "Ausfahrt im Mai");
    const content = within(dialog).getByLabelText("Nachricht");
    expect(content).toHaveValue("Hallo Greta,\n\nich suche …");
    await user.clear(content);
    await user.type(content, "Hallo Greta, magst du bei der Ausfahrt im Mai helfen?");
    await user.click(within(dialog).getByRole("button", { name: "Senden" }));

    await waitFor(() =>
      expect(sent).toEqual({
        subject: "Ausfahrt im Mai",
        content: "Hallo Greta, magst du bei der Ausfahrt im Mai helfen?",
      }),
    );
    expect(await screen.findByText("Nachricht an Greta Berg gesendet.")).toBeInTheDocument();
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("shows the API's objection on the field and keeps the dialog open", async () => {
    maySearch();
    serveSearch();
    serveDraft();
    server.use(
      http.post(api("/api/members/youth-leaders/11/contact"), () =>
        djangoValidation({ subject: ["Bitte gib einen Betreff ein."] }),
      ),
    );
    const { user } = renderRoute(ROUTE);
    await screen.findByText("Greta Berg");
    const greta = screen.getByText("Greta Berg").closest("tr") as HTMLElement;
    await user.click(within(greta).getByRole("button", { name: "Kontaktieren" }));
    const dialog = await screen.findByRole("dialog");
    await within(dialog).findByDisplayValue(/Anfrage/);
    await user.click(within(dialog).getByRole("button", { name: "Senden" }));

    expect(await within(dialog).findByText("Bitte gib einen Betreff ein.")).toHaveClass(
      "field-error",
    );
    expect(screen.getByRole("dialog")).toBeInTheDocument();
  });

  it("shows the API's objections on both fields at once", async () => {
    maySearch();
    serveSearch();
    serveDraft();
    server.use(
      http.post(api("/api/members/youth-leaders/11/contact"), () =>
        djangoValidation({
          subject: ["Bitte gib einen Betreff ein."],
          content: ["Bitte gib eine Nachricht ein."],
        }),
      ),
    );
    const { user } = renderRoute(ROUTE);
    await screen.findByText("Greta Berg");
    const greta = screen.getByText("Greta Berg").closest("tr") as HTMLElement;
    await user.click(within(greta).getByRole("button", { name: "Kontaktieren" }));
    const dialog = await screen.findByRole("dialog");
    await within(dialog).findByDisplayValue(/Anfrage/);
    await user.click(within(dialog).getByRole("button", { name: "Senden" }));

    expect(await within(dialog).findByText("Bitte gib einen Betreff ein.")).toHaveClass(
      "field-error",
    );
    expect(within(dialog).getByText("Bitte gib eine Nachricht ein.")).toHaveClass("field-error");
  });

  it("reports a send that never reached the server, without touching the field errors", async () => {
    maySearch();
    serveSearch();
    serveDraft();
    server.use(
      http.post(api("/api/members/youth-leaders/11/contact"), () => HttpResponse.error()),
    );
    const { user } = renderRoute(ROUTE);
    await screen.findByText("Greta Berg");
    const greta = screen.getByText("Greta Berg").closest("tr") as HTMLElement;
    await user.click(within(greta).getByRole("button", { name: "Kontaktieren" }));
    const dialog = await screen.findByRole("dialog");
    await within(dialog).findByDisplayValue(/Anfrage/);
    await user.click(within(dialog).getByRole("button", { name: "Senden" }));

    expect(
      await screen.findByText(
        "Keine Verbindung zum Server — die Anfrage ist nicht angekommen. " +
          "Bitte prüfe deine Internetverbindung und versuche es erneut.",
      ),
    ).toBeInTheDocument();
    // A network error carries no field errors, and the dialog stays open and filled.
    expect(screen.getByRole("dialog")).toBeInTheDocument();
    expect(dialog.querySelector(".field-error")).not.toBeInTheDocument();
  });

  it("closes without sending on Abbrechen", async () => {
    maySearch();
    serveSearch();
    serveDraft();
    const { user } = renderRoute(ROUTE);
    await screen.findByText("Greta Berg");
    const greta = screen.getByText("Greta Berg").closest("tr") as HTMLElement;
    await user.click(within(greta).getByRole("button", { name: "Kontaktieren" }));
    const dialog = await screen.findByRole("dialog");
    await within(dialog).findByDisplayValue(/Anfrage/);
    await user.click(within(dialog).getByRole("button", { name: "Abbrechen" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  });
});
