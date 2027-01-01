import { screen, within } from "@testing-library/react";
import { beforeAll, describe, expect, it } from "vitest";

import { api, http, HttpResponse, server } from "../../test/server";
import { renderRoute } from "../../test/utils";

const USER_BRIEF = {
  id: 3,
  username: "finn.weber",
  is_active: true,
  is_staff: true,
  is_superuser: false,
  last_login: null,
  groups: [],
  member_name: null,
};

const USER_OUT = {
  id: 3,
  username: "finn.weber",
  is_active: true,
  is_staff: true,
  is_superuser: false,
  last_login: null,
  date_joined: "2026-01-05T09:00:00Z",
  groups: [],
  member_id: null,
  member_name: null,
  two_factor_enabled: true,
  two_factor_requirement: "inherit" as const,
  two_factor_mandatory: false,
  two_factor_source: null,
  two_factor_groups: [],
};

function listReturns(rows: unknown[] = [USER_BRIEF]) {
  server.use(http.get(api("/api/logindata/users"), () => HttpResponse.json(rows)));
}

function detailReturns(overrides: Partial<typeof USER_OUT> = {}) {
  server.use(
    http.get(api("/api/logindata/users/3"), () => HttpResponse.json({ ...USER_OUT, ...overrides })),
  );
}

// The workspace is a lazily loaded chunk; load it once up front so its cold
// import does not eat into the first test's budget for finding the page.
beforeAll(async () => {
  await import("../../kompassRoutes");
});

describe("users list", () => {
  it("opens a user's detail page when its row is clicked", async () => {
    listReturns();
    detailReturns();
    const { user } = renderRoute("/kompass/users");
    await user.click(await screen.findByText("finn.weber"));
    expect(await screen.findByText("Benutzername")).toBeInTheDocument();
    // On the detail page, identified by its "Zurück" action absent from the list.
    expect(await screen.findByRole("button", { name: "Zurück" })).toBeInTheDocument();
  });
});

describe("user detail", () => {
  it("explains a failed two-factor reset and leaves it enabled", async () => {
    detailReturns();
    server.use(
      http.post(api("/api/logindata/users/3/reset-two-factor"), () =>
        HttpResponse.json({ detail: "Zurücksetzen ist fehlgeschlagen." }, { status: 400 }),
      ),
    );
    const { user } = renderRoute("/kompass/users/3");
    await user.click(await screen.findByRole("button", { name: "Zurücksetzen" }));
    const confirm = within(await screen.findByRole("dialog"));
    await user.click(confirm.getByRole("button", { name: "Zurücksetzen" }));
    expect(await screen.findByText("Zurücksetzen ist fehlgeschlagen.")).toBeInTheDocument();
    // Still shown as set up — the failed request did not clear it.
    expect(screen.getByText("eingerichtet")).toBeInTheDocument();
  });
});

describe("user detail of a superuser", () => {
  it("offers no two-factor reset to someone who isn't one, as the API refuses it", async () => {
    detailReturns({ is_superuser: true });
    renderRoute("/kompass/users/3");
    expect(await screen.findByText("eingerichtet")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Zurücksetzen" })).not.toBeInTheDocument();
  });
});
