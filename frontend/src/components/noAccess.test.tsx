import { screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import { Route, Routes } from "react-router-dom";
import type { JsonBodyType } from "msw";

import { NO_ACCESS_TEXT, NoAccessError, useMe } from "../api/me";
import { api, http, HttpResponse, server } from "../test/server";
import {
  captureNavigations,
  renderHookWithApp,
  renderWithApp,
  restoreNavigations,
} from "../test/utils";
import { ProtectedRoute } from "./Layout";

// Signing out leaves the page; the tests that do so capture where it went.
afterEach(restoreNavigations);

const REFUSAL = "Your account has no access to Kompass.";

/** `/api/members/me` answering 403 with `body` (raw text when a string). */
function meRefuses(body: JsonBodyType) {
  server.use(
    http.get(api("/api/members/me"), () =>
      typeof body === "string"
        ? new HttpResponse(body, { status: 403 })
        : HttpResponse.json(body, { status: 403 }),
    ),
  );
}

function renderGuarded() {
  return renderWithApp(
    <Routes>
      <Route
        path="/kompass"
        element={
          <ProtectedRoute>
            <p>Geheim</p>
          </ProtectedRoute>
        }
      />
      <Route path="/login" element={<p>Anmeldung</p>} />
    </Routes>,
    { route: "/kompass" },
  );
}

describe("an account without Kompass access", () => {
  it("sees a no-access screen instead of the workspace, and can sign out", async () => {
    const assigned = captureNavigations();
    let requests = 0;
    let logouts = 0;
    server.use(
      http.get(api("/api/members/me"), () => {
        requests += 1;
        return HttpResponse.json(
          { detail: REFUSAL, displayable: true, code: "no_access" },
          { status: 403 },
        );
      }),
      http.post(api("/api/logindata/logout"), () => {
        logouts += 1;
        return new HttpResponse(null, { status: 204 });
      }),
    );
    const { user } = renderGuarded();

    expect(
      await screen.findByRole("heading", { name: "Kein Zugang zu Kompass" }),
    ).toBeInTheDocument();
    expect(screen.getByRole("alert")).toHaveTextContent(REFUSAL);
    expect(screen.queryByText("Geheim")).not.toBeInTheDocument();
    // Still signed in: no bounce to the login, which would start it again.
    expect(screen.queryByText("Anmeldung")).not.toBeInTheDocument();
    expect(requests).toBe(1);

    await user.click(screen.getByRole("button", { name: "Abmelden" }));
    await waitFor(() => expect(assigned).toEqual(["/"]));
    expect(logouts).toBe(1);
    expect(localStorage.getItem("kompass_token")).toBeNull();
    expect(requests).toBe(1);
  });

  it("falls back to its own wording when the refusal carries none", async () => {
    meRefuses({ code: "no_access" });
    const { captured } = renderHookWithApp(() => useMe());
    await waitFor(() => expect(captured.current?.error).toBeInstanceOf(NoAccessError));
    expect(captured.current?.error?.message).toBe(NO_ACCESS_TEXT);
  });
});

describe("any other refusal of /me", () => {
  it.each([
    ["another code", { detail: "members.view_member", code: "other" }],
    ["no body object", null],
    ["no JSON", "Forbidden"],
  ])("is no no-access screen: %s", async (_label, body) => {
    meRefuses(body);
    const { captured } = renderHookWithApp(() => useMe());
    await waitFor(() => expect(captured.current?.error).toBeTruthy());
    expect(captured.current?.error).not.toBeInstanceOf(NoAccessError);
    expect(captured.current?.error?.message).toBe("Konnte aktuelle Anmeldung nicht laden.");
  });

  it("leaves the workspace in place", async () => {
    meRefuses({ detail: "members.view_member" });
    renderGuarded();
    expect(screen.getByText("Geheim")).toBeInTheDocument();
    await waitFor(() =>
      expect(screen.queryByRole("heading", { name: "Kein Zugang zu Kompass" })).toBeNull(),
    );
    expect(screen.getByText("Geheim")).toBeInTheDocument();
  });
});
