import { screen, waitFor, within } from "@testing-library/react";
import { beforeAll, describe, expect, it } from "vitest";

import { api, http, HttpResponse, server } from "../../test/server";
import { renderRoute, sortByEveryColumn } from "../../test/utils";

beforeAll(async () => {
  await import("../../kompassRoutes");
}, 60_000);

const dropdown = () => within(document.querySelector(".ms-dropdown") as HTMLElement);

describe("feedback inbox — finding a note", () => {
  const LONG = `${"Sehr lange Rückmeldung ".repeat(6)}Ende`;
  const ROWS = [
    {
      id: 2,
      message: "Der Kalender lädt nicht.",
      created: "2026-09-14T10:30:00Z",
      submitted_by: { id: 7, name: "Tobias Werner" },
      page_url: "http://localhost/kompass/events",
      has_context: true,
      resolved_at: null,
      responses: [],
      can_respond: true,
    },
    {
      id: 1,
      message: LONG,
      created: "gestern",
      submitted_by: null,
      page_url: "",
      has_context: false,
      resolved_at: "2026-09-15T09:00:00Z",
      responses: [],
      can_respond: false,
    },
  ];

  function listReturns() {
    server.use(http.get(api("/api/feedback"), () => HttpResponse.json(ROWS)));
  }

  const table = () => within(document.querySelector(".data-table") as HTMLElement);

  it("shortens a long note to its start and keeps a date it cannot read as sent", async () => {
    listReturns();
    renderRoute("/kompass/feedback");
    expect(await screen.findByText(`${LONG.slice(0, 90)}…`)).toBeInTheDocument();
    expect(table().getByText("gestern")).toBeInTheDocument();
  });

  it("searches the notes by their text and sender", async () => {
    listReturns();
    const { user } = renderRoute("/kompass/feedback");
    await screen.findByText("Der Kalender lädt nicht.");
    await user.type(screen.getByPlaceholderText("Suchen…"), "tobias");
    await waitFor(() => expect(screen.queryByText(/Sehr lange/)).not.toBeInTheDocument());
    expect(screen.getByText("Der Kalender lädt nicht.")).toBeInTheDocument();
  });

  it("filters by sender and by status", async () => {
    listReturns();
    const { user } = renderRoute("/kompass/feedback");
    await screen.findByText("Der Kalender lädt nicht.");

    const pick = async (filter: RegExp, option: string) => {
      if (!document.querySelector(".ms-dropdown"))
        await user.click(screen.getByRole("button", { name: filter }));
      await user.click(dropdown().getByRole("button", { name: new RegExp(`^${option}`) }));
    };

    await pick(/Absender\*in:/, "Ohne Konto");
    await waitFor(() =>
      expect(screen.queryByText("Der Kalender lädt nicht.")).not.toBeInTheDocument(),
    );
    await pick(/Absender\*in:/, "Ohne Konto");
    await pick(/Absender\*in:/, "Mit Konto");
    expect(await screen.findByText("Der Kalender lädt nicht.")).toBeInTheDocument();
    expect(screen.queryByText(/Sehr lange/)).not.toBeInTheDocument();
    await pick(/Absender\*in:/, "Mit Konto");

    await pick(/Status:/, "Erledigt");
    await waitFor(() =>
      expect(screen.queryByText("Der Kalender lädt nicht.")).not.toBeInTheDocument(),
    );
    await pick(/Status:/, "Erledigt");
    await pick(/Status:/, "Offen");
    expect(await screen.findByText("Der Kalender lädt nicht.")).toBeInTheDocument();
    expect(screen.queryByText(/Sehr lange/)).not.toBeInTheDocument();
  });

  it("sorts by every column", async () => {
    listReturns();
    const { user } = renderRoute("/kompass/feedback");
    await screen.findByText("Der Kalender lädt nicht.");
    await sortByEveryColumn(user);
    expect(table().getAllByRole("row")).toHaveLength(3);
  });
});
