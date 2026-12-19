import { act, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { AppRoutes } from "../routes";
import { api, http, HttpResponse, server } from "../test/server";
import { captureNavigations, renderWithApp, restoreNavigations } from "../test/utils";

// The workspace's code arrives only when the test says so. React.lazy keeps
// the module once loaded, so only the first render in this file sees the
// loading state; the tests that do not care about it come after.
const gate = vi.hoisted(() => {
  let open: () => void = () => {};
  const opened = new Promise<void>((resolve) => (open = resolve));
  return { opened, open: () => open() };
});
vi.mock("../kompassRoutes", async () => {
  await gate.opened;
  return { default: () => <h1>Arbeitsbereich</h1> };
});

afterEach(restoreNavigations);

describe("loading the workspace", () => {
  it("shows the loading state inside the one workspace frame, which stays", async () => {
    // taxis #682: while the workspace's code loaded, "Lädt…" sat alone in the
    // top-left corner of a blank page and the chrome jumped in after it.
    const { user } = renderWithApp(<AppRoutes />, { route: "/kompass" });
    const status = screen.getByRole("status");
    expect(status).toHaveTextContent("Lädt…");
    expect(status.closest("main.site-main")).not.toBeNull();
    const header = document.querySelector("header.topbar");
    expect(header).not.toBeNull();

    // A menu opened meanwhile stays open when the page arrives: the header is
    // the same one, not rebuilt around the page.
    await user.click(screen.getByRole("button", { name: /^Darstellung/ }));
    expect(screen.getByRole("group", { name: "Darstellung" })).toBeInTheDocument();

    await act(async () => gate.open());
    expect(await screen.findByRole("heading", { name: "Arbeitsbereich" })).toBeInTheDocument();
    expect(screen.queryByRole("status")).not.toBeInTheDocument();
    expect(document.querySelectorAll("header.topbar")).toHaveLength(1);
    expect(document.querySelector("header.topbar")).toBe(header);
    expect(screen.getByRole("group", { name: "Darstellung" })).toBeInTheDocument();
  });

  it("sends a signed-out visitor to the login without the workspace frame", async () => {
    const assigned = captureNavigations();
    renderWithApp(<AppRoutes />, { route: "/kompass/members", authenticated: false });
    expect(screen.getByText("Weiterleitung zur Anmeldung …")).toBeInTheDocument();
    expect(document.querySelector("header.topbar")).toBeNull();
    expect(document.querySelector("footer.public-footer")).toBeNull();
    expect(screen.queryByRole("heading", { name: "Arbeitsbereich" })).not.toBeInTheDocument();
    // …and on to the provider, before the next test puts `location` back.
    await waitFor(() => expect(assigned).toHaveLength(1));
  });

  it("shows an account without access the no-access screen alone", async () => {
    server.use(
      http.get(api("/api/members/me"), () =>
        HttpResponse.json(
          { detail: "Kein Zugang.", displayable: true, code: "no_access" },
          { status: 403 },
        ),
      ),
    );
    renderWithApp(<AppRoutes />, { route: "/kompass/members" });
    expect(
      await screen.findByRole("heading", { name: "Kein Zugang zu Kompass" }),
    ).toBeInTheDocument();
    expect(document.querySelector("header.topbar")).toBeNull();
    expect(screen.queryByRole("heading", { name: "Arbeitsbereich" })).not.toBeInTheDocument();
  });
});
