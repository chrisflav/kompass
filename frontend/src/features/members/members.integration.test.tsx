import { screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import {
  api,
  DEFAULT_ME,
  denying,
  http,
  HttpResponse,
  NO_CAPABILITIES,
  server,
  useMe,
} from "../../test/server";
import { renderRoute } from "../../test/utils";

const MEMBERS = [
  {
    id: 1,
    name: "Emma Bergmann",
    prename: "Emma",
    lastname: "Bergmann",
    age: 16,
    birth_date: "2010-03-15",
    email: "emma@example.org",
    phone_number: "+49 6221 1",
    groups: ["Alpingruppe"],
    echoed: true,
    comments: "",
    activity_score: 3,
    confirmed: true,
  },
  {
    id: 2,
    name: "Nele Braun",
    prename: "Nele",
    lastname: "Braun",
    age: 17,
    birth_date: "2009-06-02",
    email: "nele@example.org",
    phone_number: "",
    groups: ["Klettergruppe"],
    echoed: false,
    comments: "",
    activity_score: 0,
    confirmed: true,
  },
];

function listReturns(rows: unknown[] = MEMBERS) {
  server.use(http.get(api("/api/members/"), () => HttpResponse.json(rows)));
}

/** The list is ready once its rows are on screen. */
async function waitForList() {
  await waitFor(() => expect(screen.getByText("Emma Bergmann")).toBeInTheDocument());
}

describe("members list", () => {
  it("renders every member the API returns, with the total in the header", async () => {
    listReturns();
    renderRoute("/kompass/members");
    await waitForList();

    expect(screen.getByText("Nele Braun")).toBeInTheDocument();
    expect(screen.getByText("2 / 2")).toBeInTheDocument();
  });

  it("filters as the user types, keeping the unfiltered total visible", async () => {
    listReturns();
    const { user } = renderRoute("/kompass/members");
    await waitForList();

    await user.type(screen.getByPlaceholderText("Suchen…"), "Braun");

    await waitFor(() => expect(screen.queryByText("Emma Bergmann")).not.toBeInTheDocument());
    expect(screen.getByText("Nele Braun")).toBeInTheDocument();
    expect(screen.getByText("1 / 2")).toBeInTheDocument();
  });

  it("offers a way back when a search matches nothing", async () => {
    listReturns();
    const { user } = renderRoute("/kompass/members");
    await waitForList();

    await user.type(screen.getByPlaceholderText("Suchen…"), "gibtesnicht");

    await waitFor(() =>
      expect(screen.getByRole("button", { name: "Filter zurücksetzen" })).toBeInTheDocument(),
    );
    await user.click(screen.getByRole("button", { name: "Filter zurücksetzen" }));
    await waitFor(() => expect(screen.getByText("Emma Bergmann")).toBeInTheDocument());
  });

  it("shows the create button to someone who may add members", async () => {
    listReturns();
    renderRoute("/kompass/members");
    await waitForList();
    expect(screen.getByRole("button", { name: "Neues Mitglied" })).toBeInTheDocument();
  });

  it("hides the create button from someone who may not", async () => {
    // The admin never rendered an action the user had no permission for; a
    // filled-in modal that ends in a 403 is worse than no button.
    useMe({ capabilities: NO_CAPABILITIES });
    listReturns();
    renderRoute("/kompass/members");
    await waitForList();
    expect(screen.queryByRole("button", { name: "Neues Mitglied" })).not.toBeInTheDocument();
  });

  it("opens only the members whose detail the API allows", async () => {
    listReturns([MEMBERS[0], { ...MEMBERS[1], permissions: { view: false } }]);
    renderRoute("/kompass/members");
    await waitForList();
    expect(screen.getByText(MEMBERS[0].name).closest("tr")).toHaveClass("clickable");
    expect(screen.getByText(MEMBERS[1].name).closest("tr")).not.toHaveClass("clickable");
  });
});

describe("members list — bulk actions", () => {
  it("reveals the action bar once rows are selected", async () => {
    listReturns();
    const { user } = renderRoute("/kompass/members");
    await waitForList();

    expect(screen.queryByText(/ausgewählt/)).not.toBeInTheDocument();
    await user.click(screen.getAllByLabelText("Zeile auswählen")[0]);

    expect(screen.getByText("1 ausgewählt")).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: /Aktionen für Auswahl/ }),
    ).toBeInTheDocument();
  });

  it("counts a select-all and clears again", async () => {
    listReturns();
    const { user } = renderRoute("/kompass/members");
    await waitForList();

    await user.click(screen.getByLabelText("Alle auswählen"));
    expect(screen.getByText("2 ausgewählt")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Auswahl aufheben" }));
    expect(screen.queryByText(/ausgewählt/)).not.toBeInTheDocument();
  });

  it("asks before sending mail to the selection, and reports the outcome", async () => {
    listReturns();
    const echoed: number[] = [];
    server.use(
      http.post(api("/api/members/:id/request-echo"), ({ params }) => {
        echoed.push(Number(params.id));
        return HttpResponse.json({ id: Number(params.id) });
      }),
    );

    const { user } = renderRoute("/kompass/members");
    await waitForList();
    await user.click(screen.getByLabelText("Alle auswählen"));
    await user.click(screen.getByRole("button", { name: /Aktionen für Auswahl/ }));
    await user.click(screen.getByRole("button", { name: "Echo anfordern" }));

    // Nothing is sent before the user confirms.
    const dialog = within(await screen.findByRole("dialog"));
    expect(echoed).toEqual([]);
    await user.click(dialog.getByRole("button", { name: "Echo anfordern" }));

    await waitFor(() => expect(echoed).toEqual([1, 2]));
    expect(await screen.findByText(/Rückmeldung von 2 Teilnehmenden angefordert/)).toBeInTheDocument();
  });

  it("reports partial failures rather than claiming success", async () => {
    listReturns();
    server.use(
      http.post(api("/api/members/:id/request-echo"), ({ params }) =>
        Number(params.id) === 2
          ? HttpResponse.json({ detail: ["Kein Geburtsdatum hinterlegt."] }, { status: 422 })
          : HttpResponse.json({ id: 1 }),
      ),
    );

    const { user } = renderRoute("/kompass/members");
    await waitForList();
    await user.click(screen.getByLabelText("Alle auswählen"));
    await user.click(screen.getByRole("button", { name: /Aktionen für Auswahl/ }));
    await user.click(screen.getByRole("button", { name: "Echo anfordern" }));
    const dialog = within(await screen.findByRole("dialog"));
    await user.click(dialog.getByRole("button", { name: "Echo anfordern" }));

    // One succeeded, one failed — the user must be told both.
    expect(await screen.findByText(/Rückmeldung von 1 Teilnehmer\*in angefordert/)).toBeInTheDocument();
    expect(await screen.findByText(/Nele Braun.*Kein Geburtsdatum/)).toBeInTheDocument();
  });
});

describe("members list — actions checked member by member", () => {
  it("offers echo and taking back the confirmation only if every selected member may be changed", async () => {
    // Each is asked of every member (`members.edit` on it): a leader may
    // change their groups' members, not the others.
    listReturns([MEMBERS[0], { ...MEMBERS[1], permissions: denying("change") }]);
    const { user } = renderRoute("/kompass/members");
    await waitForList();
    await user.click(screen.getByLabelText("Alle auswählen"));
    await user.click(screen.getByRole("button", { name: /Aktionen für Auswahl/ }));
    await screen.findByRole("button", { name: "Nachricht an Auswahl" });
    expect(screen.queryByRole("button", { name: "Echo anfordern" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Bestätigung aufheben" })).not.toBeInTheDocument();

    // The changeable one alone: both are offered.
    await user.click(screen.getByRole("button", { name: "Auswahl aufheben" }));
    await user.click(screen.getAllByLabelText("Zeile auswählen")[0]);
    await user.click(screen.getByRole("button", { name: /Aktionen für Auswahl/ }));
    expect(await screen.findByRole("button", { name: "Echo anfordern" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Bestätigung aufheben" })).toBeInTheDocument();
  });
});

describe("members list — permission errors", () => {
  it("explains a 403 instead of printing the permission codename", async () => {
    server.use(
      http.get(api("/api/members/"), () =>
        HttpResponse.json({ detail: "members.view_member" }, { status: 403 }),
      ),
    );
    renderRoute("/kompass/members");

    expect(await screen.findByText("Dazu fehlt dir die Berechtigung.")).toBeInTheDocument();
    expect(screen.queryByText(/members\.view_member/)).not.toBeInTheDocument();
  });
});

describe("members list — hidden fields ([fields] member_exclude)", () => {
  it("leaves out the columns and create inputs of hidden fields", async () => {
    useMe({
      hidden_fields: {
        ...DEFAULT_ME.hidden_fields,
        member: ["birth_date", "phone_number", "echoed", "comments"],
      },
    });
    listReturns();
    const { user } = renderRoute("/kompass/members");
    await waitForList();

    const headers = screen.getAllByRole("columnheader").map((h) => h.textContent);
    expect(headers.join(" ")).toContain("E-Mail");
    // The age goes with the birth date it is computed from.
    for (const header of ["Geburtsdatum", "Alter", "Telefon", "Echo", "Kommentar"]) {
      expect(headers.some((h) => h?.includes(header))).toBe(false);
    }

    await user.click(screen.getByRole("button", { name: "Neues Mitglied" }));
    const dialog = within(await screen.findByRole("dialog"));
    expect(dialog.getByLabelText("E-Mail")).toBeInTheDocument();
    expect(dialog.queryByLabelText("Geburtsdatum")).not.toBeInTheDocument();
    expect(dialog.queryByLabelText("Telefon")).not.toBeInTheDocument();
  });
});
