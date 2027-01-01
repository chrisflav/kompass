import { screen, within } from "@testing-library/react";
import { beforeAll, describe, expect, it } from "vitest";

import { api, http, HttpResponse, server, useMe, grant } from "../../test/server";
import { renderRoute } from "../../test/utils";

// Answering and resolving take `feedback.view` as well, as the page does.
const CHANGE = grant("feedback.view", "feedback.manage");
const DELETE = grant("feedback.manage");

const FEEDBACK = {
  id: 1,
  created: "2026-10-19T20:00:00Z",
  submitted_by: { id: 7, name: "Hannah Beckers" },
  has_context: true,
  resolved_at: null,
  resolved_by: null,
  responses: [],
  can_respond: true,
  message: "Die Suche findet meinen Namen nicht.",
  page_url: "/kompass/members",
  user_agent: "Mozilla/5.0",
};

function detailReturns(overrides: Partial<typeof FEEDBACK> = {}) {
  server.use(
    http.get(api("/api/feedback/1"), () => HttpResponse.json({ ...FEEDBACK, ...overrides })),
  );
}

// The workspace is a lazily loaded chunk; load it once up front so its cold
// import does not eat into the first test's budget for finding the page.
beforeAll(async () => {
  await import("../../kompassRoutes");
});

describe("feedback detail", () => {
  it("explains a failed resolve/reopen instead of silently keeping the old status", async () => {
    useMe({ grants: CHANGE });
    detailReturns();
    server.use(
      http.post(api("/api/feedback/1/resolve"), () =>
        HttpResponse.json({ detail: "Konnte nicht gespeichert werden." }, { status: 400 }),
      ),
    );
    const { user } = renderRoute("/kompass/feedback/1");
    await user.click(await screen.findByRole("button", { name: "Als erledigt markieren" }));
    expect(await screen.findByText("Konnte nicht gespeichert werden.")).toBeInTheDocument();
    // The status stays open since the request failed.
    expect(screen.getByRole("button", { name: "Als erledigt markieren" })).toBeInTheDocument();
  });

  it("explains a failed deletion and keeps the note on screen", async () => {
    useMe({ grants: DELETE });
    detailReturns();
    server.use(
      http.delete(api("/api/feedback/1"), () =>
        HttpResponse.json({ detail: "Löschen ist fehlgeschlagen." }, { status: 400 }),
      ),
    );
    const { user } = renderRoute("/kompass/feedback/1");
    await user.click(await screen.findByRole("button", { name: "Löschen" }));
    const confirm = within(await screen.findByRole("dialog"));
    await user.click(confirm.getByRole("button", { name: "Löschen" }));
    expect(await screen.findByText("Löschen ist fehlgeschlagen.")).toBeInTheDocument();
    // Still on the detail page — no navigation back to the list happened.
    expect(screen.getByText("Die Suche findet meinen Namen nicht.")).toBeInTheDocument();
  });

  it("keeps the note when the deletion is cancelled", async () => {
    useMe({ grants: DELETE });
    detailReturns();
    let deleted = false;
    server.use(
      http.delete(api("/api/feedback/1"), () => {
        deleted = true;
        return new HttpResponse(null, { status: 204 });
      }),
    );
    const { user } = renderRoute("/kompass/feedback/1");
    await user.click(await screen.findByRole("button", { name: "Löschen" }));
    const confirm = within(await screen.findByRole("dialog"));
    await user.click(confirm.getByRole("button", { name: "Abbrechen" }));
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(deleted).toBe(false);
    expect(screen.getByText("Die Suche findet meinen Namen nicht.")).toBeInTheDocument();
  });

  it("goes back to the list on \"Zurück\"", async () => {
    detailReturns();
    server.use(
      http.get(api("/api/feedback"), () => HttpResponse.json([FEEDBACK])),
    );
    const { user } = renderRoute("/kompass/feedback/1");
    await user.click(await screen.findByRole("button", { name: "Zurück" }));
    // Back on the list page: its row-count subtitle only appears there.
    expect(await screen.findByText("1 / 1")).toBeInTheDocument();
  });
});
