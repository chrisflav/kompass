import { screen, waitFor, within } from "@testing-library/react";
import { delay } from "msw";
import { StrictMode } from "react";
import { Navigate, Route, Routes, useLocation } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { API_BASE } from "../api/client";
import {
  api,
  http,
  HttpResponse,
  NO_CAPABILITIES,
  server,
  useMe,
  useSite,
  grant,
} from "../test/server";
import {
  captureNavigations,
  renderRoute,
  renderWithApp,
  restoreNavigations,
} from "../test/utils";
import { Dashboard } from "./Dashboard";
import { AuthCallback, Login } from "./Login";

describe("Login", () => {
  let assigned: string[];

  beforeEach(() => {
    assigned = captureNavigations();
  });
  afterEach(restoreNavigations);

  it("offers a way in and titles the tab, asking for no password of its own", () => {
    renderWithApp(<Login />, { authenticated: false });
    expect(screen.getByRole("heading", { name: "Kompass" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Anmelden" })).toBeInTheDocument();
    // Credentials belong on the provider's page, never on this one.
    expect(screen.queryByLabelText("Passwort")).not.toBeInTheDocument();
    expect(document.title).toBe("Anmelden · Kompass");
  });

  it("marks a test instance before anyone signs in", async () => {
    useSite({ instance_label: "TEST", instance_color: "#1565c0" });
    renderWithApp(<Login />, { authenticated: false });
    expect(await screen.findByText("TEST · Kompass 2.0.1")).toBeInTheDocument();
  });

  it("sends the user straight on when a token already exists", () => {
    renderWithApp(
      <>
        <Login />
      </>,
      { route: "/login" },
    );
    // <Navigate> renders nothing; the card is simply gone.
    expect(screen.queryByRole("heading", { name: "Kompass" })).not.toBeInTheDocument();
  });

  it("hands off to the provider when asked to sign in", async () => {
    const { user } = renderWithApp(<Login />, { authenticated: false });
    await user.click(screen.getByRole("button", { name: "Anmelden" }));

    await waitFor(() => expect(assigned).toHaveLength(1));
    const url = new URL(assigned[0]);
    expect(url.pathname).toBe("/o/authorize/");
    expect(url.searchParams.get("code_challenge_method")).toBe("S256");
  });

  it("goes straight to the provider from a protected page, back to that page", async () => {
    renderRoute("/kompass/members", { authenticated: false });

    expect(await screen.findByText("Weiterleitung zur Anmeldung …")).toBeInTheDocument();
    // No card flashes up on the way out.
    expect(screen.queryByRole("button", { name: "Anmelden" })).not.toBeInTheDocument();
    await waitFor(() => expect(assigned).toHaveLength(1));
    expect(new URL(assigned[0]).pathname).toBe("/o/authorize/");
    expect(sessionStorage.getItem("kompass_pkce_return")).toBe("/kompass/members");
    expect(Number(sessionStorage.getItem("kompass_login_autostart"))).toBeGreaterThan(0);
  });

  it("goes straight to the provider from the header's login link", async () => {
    const { user } = renderRoute("/", { authenticated: false });
    await user.click(await screen.findByRole("link", { name: "Anmelden" }));

    await waitFor(() => expect(assigned).toHaveLength(1));
    expect(sessionStorage.getItem("kompass_pkce_return")).toBe("/kompass");
  });

  it("leaves for the provider once under StrictMode", async () => {
    renderWithApp(
      <StrictMode>
        <Routes>
          <Route path="/" element={<Navigate to="/login" state={{ from: "/kompass/groups" }} />} />
          <Route path="/login" element={<Login />} />
        </Routes>
      </StrictMode>,
      { authenticated: false },
    );

    await waitFor(() => expect(assigned).toHaveLength(1));
    // Give a replayed effect the chance to start a second time.
    await new Promise((resolve) => setTimeout(resolve, 20));
    expect(assigned).toHaveLength(1);
  });

  it("waits for a click when it was just sent off automatically", async () => {
    // A token rejected right after the login lands back here within seconds;
    // a second automatic start would loop forever with nothing on screen.
    sessionStorage.setItem("kompass_login_autostart", String(Date.now() - 5_000));
    const { user } = renderRoute("/kompass/members", { authenticated: false });

    expect(await screen.findByText(/Anmeldung hat nicht geklappt/)).toBeInTheDocument();
    expect(assigned).toEqual([]);
    await user.click(screen.getByRole("button", { name: "Anmelden" }));
    await waitFor(() => expect(assigned).toHaveLength(1));
    expect(sessionStorage.getItem("kompass_pkce_return")).toBe("/kompass/members");
  });

  it("starts automatically again once the last start is long past", async () => {
    sessionStorage.setItem("kompass_login_autostart", String(Date.now() - 120_000));
    renderRoute("/kompass/members", { authenticated: false });
    await waitFor(() => expect(assigned).toHaveLength(1));
  });

  it("waits for a click after the callback reported a failure", async () => {
    sessionStorage.setItem("kompass_login_failed", "1");
    renderRoute("/kompass/members", { authenticated: false });

    expect(await screen.findByText(/Anmeldung hat nicht geklappt/)).toBeInTheDocument();
    expect(assigned).toEqual([]);
  });

  it("falls back to the button when sessionStorage is unavailable", async () => {
    // What a browser blocking site data does: touching the storage throws.
    const blocked = vi.spyOn(window, "sessionStorage", "get").mockImplementation(() => {
      throw new DOMException("blocked", "SecurityError");
    });
    renderRoute("/kompass/members", { authenticated: false });

    expect(await screen.findByRole("button", { name: "Anmelden" })).toBeInTheDocument();
    // Not a failed login, so no claim that one failed.
    expect(screen.queryByText(/Anmeldung hat nicht geklappt/)).not.toBeInTheDocument();
    expect(assigned).toEqual([]);
    // Before the shared teardown clears the storage.
    blocked.mockRestore();
  });

  it("falls back to the button when the start cannot be recorded", async () => {
    // Spied on the prototype: an own property on a Storage would just be
    // stored as an item. localStorage, holding no token here, writes nothing.
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      throw new DOMException("full", "QuotaExceededError");
    });
    renderRoute("/kompass/members", { authenticated: false });

    expect(await screen.findByRole("button", { name: "Anmelden" })).toBeInTheDocument();
    expect(assigned).toEqual([]);
  });

  it("stops at the button when the fresh token is rejected straight away", async () => {
    // The loop the guard exists for, driven end to end: an automatic start, a
    // token issued by the provider, a 401 on its first use, and back to
    // /login, where starting again would come straight back here forever.
    const first = renderRoute("/kompass/members", { authenticated: false });
    await waitFor(() => expect(assigned).toHaveLength(1));
    const state = new URL(assigned[0]).searchParams.get("state");
    first.unmount();

    server.use(
      http.post(api("/o/token/"), () => HttpResponse.json({ access_token: "abgelehnt" })),
      http.get(api("/api/members/me"), () =>
        HttpResponse.json({ detail: "Unauthorized" }, { status: 401 }),
      ),
      http.get(api("/api/members"), () =>
        HttpResponse.json({ detail: "Unauthorized" }, { status: 401 }),
      ),
    );
    renderRoute(`/callback?code=CODE&state=${state}`, { authenticated: false });

    expect(await screen.findByText(/Anmeldung hat nicht geklappt/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Anmelden" })).toBeInTheDocument();
    expect(localStorage.getItem("kompass_token")).toBeNull();
    expect(assigned).toHaveLength(1);
  });

  it("starts on its own again once a signed-in request went through", async () => {
    const first = renderRoute("/kompass", { authenticated: false });
    await waitFor(() => expect(assigned).toHaveLength(1));
    const state = new URL(assigned[0]).searchParams.get("state");
    first.unmount();

    server.use(
      http.post(api("/o/token/"), () => HttpResponse.json({ access_token: "gut" })),
      http.get(api("/api/members/groups"), () => HttpResponse.json([])),
      http.get(api("/api/members/excursions"), () => HttpResponse.json([])),
      http.get(api("/api/finance/statements"), () => HttpResponse.json([])),
      http.get(api("/api/startpage/links"), () => HttpResponse.json([])),
    );
    const second = renderRoute(`/callback?code=CODE&state=${state}`, { authenticated: false });
    expect(await screen.findByText(/Kompass · Verwaltung der JDAV Ludwigsburg/)).toBeInTheDocument();
    await waitFor(() => expect(sessionStorage.getItem("kompass_login_autostart")).toBeNull());
    second.unmount();

    // The session expires later on: straight back to the provider.
    localStorage.clear();
    renderRoute("/kompass/members", { authenticated: false });
    await waitFor(() => expect(assigned).toHaveLength(2));
  });

  it("waits for a click after signing out", async () => {
    sessionStorage.setItem("kompass_logged_out", "1");
    const { user } = renderRoute("/kompass/members", { authenticated: false });

    expect(await screen.findByRole("button", { name: "Anmelden" })).toBeInTheDocument();
    expect(screen.queryByText(/Anmeldung hat nicht geklappt/)).not.toBeInTheDocument();
    expect(assigned).toEqual([]);
    // The click is the user asking to sign in again; the marker has done its job.
    await user.click(screen.getByRole("button", { name: "Anmelden" }));
    await waitFor(() => expect(assigned).toHaveLength(1));
    expect(sessionStorage.getItem("kompass_logged_out")).toBeNull();
  });

  it("says so, with the button, when an automatic start cannot build the challenge", async () => {
    vi.spyOn(crypto.subtle, "digest").mockRejectedValue(new Error("insecure context"));
    renderRoute("/kompass/members", { authenticated: false });

    expect(await screen.findByText(/Administration/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Anmelden" })).toBeEnabled();
    expect(assigned).toEqual([]);
  });

  it("stays put and says so when the challenge cannot be built", async () => {
    // WebCrypto is unavailable outside a secure context, so a misconfigured
    // deployment (plain HTTP) lands here rather than on a blank redirect.
    vi.spyOn(crypto.subtle, "digest").mockRejectedValue(new Error("insecure context"));
    const { user } = renderWithApp(<Login />, { authenticated: false });
    await user.click(screen.getByRole("button", { name: "Anmelden" }));

    expect(await screen.findByText(/Administration/)).toBeInTheDocument();
    expect(assigned).toEqual([]);
    expect(screen.getByRole("button", { name: "Anmelden" })).toBeEnabled();
  });
});

describe("AuthCallback", () => {
  let assigned: string[];

  beforeEach(() => {
    assigned = captureNavigations();
  });
  afterEach(restoreNavigations);

  /** Puts the tab in the state `beginLogin` leaves behind. */
  function startedFlow(returnTo = "/kompass") {
    sessionStorage.setItem("kompass_login_autostart", String(Date.now()));
    sessionStorage.setItem("kompass_pkce_verifier", "verifier-xyz");
    sessionStorage.setItem("kompass_pkce_state", "state-abc");
    sessionStorage.setItem("kompass_pkce_return", returnTo);
  }

  it("trades the code for a token and lands where the user was headed", async () => {
    startedFlow("/kompass");
    server.use(
      http.post(api("/o/token/"), () => HttpResponse.json({ access_token: "neues-token" })),
      http.get(api("/api/members/groups"), () => HttpResponse.json([])),
      http.get(api("/api/members/excursions"), () => HttpResponse.json([])),
      http.get(api("/api/finance/statements"), () => HttpResponse.json([])),
      http.get(api("/api/startpage/links"), () => HttpResponse.json([])),
    );
    renderRoute("/callback?code=CODE&state=state-abc", { authenticated: false });

    expect(await screen.findByText(/Kompass · Verwaltung der JDAV Ludwigsburg/)).toBeInTheDocument();
    expect(localStorage.getItem("kompass_token")).toBe("neues-token");
    // The dashboard's `/members/me` went through, which proves the token: the
    // next expired session may start the login on its own again.
    await waitFor(() => expect(sessionStorage.getItem("kompass_login_autostart")).toBeNull());
  });

  it("says so when the user turned the authorisation down", async () => {
    renderWithApp(<AuthCallback />, {
      route: "/callback?error=access_denied",
      authenticated: false,
    });
    expect(await screen.findByText("Die Anmeldung wurde abgebrochen.")).toBeInTheDocument();
    expect(localStorage.getItem("kompass_token")).toBeNull();
    // So the login page waits for a click instead of starting over.
    expect(sessionStorage.getItem("kompass_login_failed")).toBe("1");
  });

  it("says so when the provider came back without a code", async () => {
    renderWithApp(<AuthCallback />, { route: "/callback", authenticated: false });
    expect(await screen.findByText(/unvollständig/)).toBeInTheDocument();
  });

  it("reports a StrictMode-rendered exchange as the success it was", async () => {
    // The app really does run inside StrictMode (see main.tsx), which invokes
    // the render function twice per pass. A guard held in render-phase state
    // does not survive that, so the exchange ran from both invocations: the
    // first spent the verifier and got a token, the second found sessionStorage
    // already emptied and rejected straight away. The rejection landed first,
    // so a login that had in fact succeeded was reported as unassignable.
    startedFlow();
    let exchanges = 0;
    server.use(
      http.post(api("/o/token/"), () => {
        exchanges += 1;
        return HttpResponse.json({ access_token: "einmaliges-token" });
      }),
    );
    renderWithApp(
      <StrictMode>
        <AuthCallback />
      </StrictMode>,
      { route: "/callback?code=CODE&state=state-abc", authenticated: false },
    );

    await waitFor(() => expect(localStorage.getItem("kompass_token")).toBe("einmaliges-token"));
    expect(screen.queryByText(/zugeordnet/)).not.toBeInTheDocument();
    // The second invocation never reached the provider even before the fix, so
    // this guards the code against being spent twice rather than reproducing
    // the bug; the assertion above is the one that fails without the fix.
    expect(exchanges).toBe(1);
  });

  it("reports a refusal even to a tab still holding a token", async () => {
    // The redirect for an already-signed-in visitor is decided on the first
    // paint. Judging the provider's answer one tick later, in an effect, sent
    // anyone with a stale token to the dashboard and swallowed the refusal.
    renderRoute("/callback?error=access_denied", { authenticated: true });
    expect(await screen.findByText("Die Anmeldung wurde abgebrochen.")).toBeInTheDocument();
  });

  it("records no failure for a signed-in user replaying an old callback", async () => {
    // The back button lands on the spent callback; the login itself is fine.
    renderRoute("/callback?error=access_denied", { authenticated: true });
    expect(await screen.findByText("Die Anmeldung wurde abgebrochen.")).toBeInTheDocument();
    expect(sessionStorage.getItem("kompass_login_failed")).toBeNull();
  });

  it("reports a refused exchange and offers the way back to the login", async () => {
    startedFlow();
    server.use(
      http.post(api("/o/token/"), () =>
        HttpResponse.json({ error: "invalid_grant" }, { status: 400 }),
      ),
    );
    const { user } = renderWithApp(<AuthCallback />, {
      route: "/callback?code=CODE&state=state-abc",
      authenticated: false,
    });

    expect(await screen.findByText(/Administration/)).toBeInTheDocument();
    expect(sessionStorage.getItem("kompass_login_failed")).toBe("1");
    await user.click(screen.getByRole("button", { name: "Zurück zur Anmeldung" }));
    expect(assigned).toEqual(["/login"]);
  });

  it("falls back to a generic message for a rejection that is not an Error", async () => {
    // `completeLogin` throws `Error` for every failure it recognises itself;
    // this exercises what is left when something outside that — storing the
    // fresh token, here — throws a `DOMException`, which is not an `Error`.
    startedFlow();
    server.use(
      http.post(api("/o/token/"), () => HttpResponse.json({ access_token: "neu" })),
    );
    const blocked = vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      throw new DOMException("full", "QuotaExceededError");
    });
    renderWithApp(<AuthCallback />, {
      route: "/callback?code=CODE&state=state-abc",
      authenticated: false,
    });

    expect(await screen.findByText("Anmeldung fehlgeschlagen.")).toBeInTheDocument();
    blocked.mockRestore();
  });
});

/* --- dashboard ----------------------------------------------------------- */

const GROUPS = [
  {
    id: 5,
    name: "Klettergruppe",
    time_info: "montags 18:00",
    age_info: "Jahrgang 2010–2013",
    leiters: [{ id: 7, name: "Hannah Beckers" }],
  },
  {
    id: 6,
    name: "Fremde Gruppe",
    time_info: "",
    age_info: "",
    leiters: [{ id: 99, name: "Wer anders" }],
  },
];

const EXCURSIONS = [
  {
    id: 3,
    code: "F26-01",
    name: "Skifreizeit",
    place: "Südtirol",
    date: "2026-02-14",
    participant_count: 12,
  },
  { id: 4, code: "F26-02", name: "", place: "", date: null, participant_count: 0 },
];

const OPEN_STATEMENTS = [
  { id: 1, title: "F26-01 Skifreizeit", status_display: "In Vorbereitung", total_pretty: "240,50 €" },
];

const SUBMITTED_STATEMENTS = [
  { id: 2, title: "Hallenmiete Februar", status_display: "Eingereicht", total_pretty: "84,00 €" },
];

const MINE = {
  held: [{ id: 1 }, { id: 2 }],
  held_sizes: [{ id: 3, quantity: 1 }],
  reservations: [{ id: 4 }],
  to_decide: 0,
};

const LINKS = [
  {
    id: 1,
    title: "JL-Wiki",
    description: "Protokolle, Vorlagen und Ausrüstungslisten",
    url: "https://wiki.example.org",
    icon: "/media/icons/wiki.png",
    visible: true,
  },
  {
    id: 2,
    title: "",
    description: "",
    url: "https://intern.example.org",
    icon: null,
    visible: true,
  },
  {
    id: 4,
    title: "Bergwetter",
    description: "Vorhersage für die Alpen",
    url: "https://wetter.example.org/alpen",
    icon: null,
    visible: true,
  },
];

/** The requests' query strings, by path, so a test can check what was asked for. */
let requested: Record<string, string[]> = {};

function dashboardReturns({
  groups = GROUPS as unknown[],
  excursions = EXCURSIONS as unknown[],
  open = OPEN_STATEMENTS as unknown[],
  submitted = SUBMITTED_STATEMENTS as unknown[],
  mine = MINE as Record<string, unknown>,
  links = LINKS as unknown[],
} = {}) {
  requested = {};
  const record = (request: Request) => {
    const url = new URL(request.url);
    (requested[url.pathname] ??= []).push(url.search);
  };
  server.use(
    http.get(api("/api/members/groups"), () => HttpResponse.json(groups)),
    http.get(api("/api/members/excursions"), ({ request }) => {
      record(request);
      return HttpResponse.json(excursions);
    }),
    http.get(api("/api/finance/statements"), ({ request }) => {
      record(request);
      const status = new URL(request.url).searchParams.get("status");
      return HttpResponse.json(status === "1" ? submitted : open);
    }),
    http.get(api("/api/material/mine"), () => HttpResponse.json(mine)),
    http.get(api("/api/startpage/links"), () => HttpResponse.json(links)),
  );
}

/** `/me` with only these capabilities (and a member). */
function capableOf(...names: string[]) {
  useMe({
    capabilities: {
      ...NO_CAPABILITIES,
      has_member: true,
      ...Object.fromEntries(names.map((n) => [n, true])),
    },
  });
}

const section = (name: string) => screen.findByRole("region", { name });

describe("Dashboard", () => {
  it("greets the user by first name, linked to their own profile", async () => {
    dashboardReturns();
    renderWithApp(<Dashboard />, { route: "/kompass" });

    const name = await screen.findByRole("link", { name: "Hannah" });
    expect(name).toHaveAttribute("href", "/kompass/members/7");
    expect(document.title).toBe("Übersicht · Kompass");
  });

  it("greets an account without a member profile without a dead link or a material section", async () => {
    server.use(
      http.get(api("/api/members/me"), () =>
        HttpResponse.json({
          user_id: 1,
          username: "admin",
          name: "Admin Person",
          member_id: null,
          is_staff: true,
          is_superuser: true,
          permissions: [],
          capabilities: { ...NO_CAPABILITIES, has_member: false, create_statement: true },
        }),
      ),
    );
    dashboardReturns({ open: [], submitted: [] });
    renderWithApp(<Dashboard />, { route: "/kompass" });

    expect(await screen.findByText("Willkommen, Admin")).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Admin" })).not.toBeInTheDocument();
    expect(await section("Abrechnungen")).toBeInTheDocument();
    expect(screen.queryByRole("region", { name: "Material" })).not.toBeInTheDocument();
  });

  it("falls back to a neutral greeting before /me answers", () => {
    dashboardReturns();
    renderWithApp(<Dashboard />, { route: "/kompass" });
    expect(screen.getByText("Willkommen zurück")).toBeInTheDocument();
  });

  it("keeps the generic compose button in the hero, and the user manual", async () => {
    dashboardReturns({ links: [] });
    renderWithApp(<Dashboard />, { route: "/kompass" });

    expect(await screen.findByRole("link", { name: /Nachricht senden/ })).toHaveAttribute(
      "href",
      "/kompass/mailer/messages/new",
    );
    const docs = screen.getByRole("link", { name: "Dokumentation ↗" });
    expect(docs).toHaveAttribute("href", `${API_BASE}/static/docs/user_manual/getstarted.html`);
    expect(docs).toHaveAttribute("target", "_blank");
  });

  /* --- Meine Aktivität --- */

  it("lists the user's own upcoming excursions with a message action each", async () => {
    dashboardReturns();
    renderWithApp(<Dashboard />, { route: "/kompass" });

    const activity = await section("Meine Aktivität");
    const row = await screen.findByRole("link", { name: /^Skifreizeit/ });
    expect(row).toHaveAttribute("href", "/kompass/excursions/3");
    expect(row).toHaveTextContent("14.2.2026 · Südtirol");
    expect(row).toHaveTextContent("12 TN");
    // Falls back to the code when the excursion has no name.
    expect(activity).toHaveTextContent("F26-02");
    const messages = activity.querySelectorAll<HTMLAnchorElement>(".dash-row-action");
    expect([...messages].map((a) => a.getAttribute("href"))).toEqual([
      "/kompass/mailer/messages/new?excursion=3",
      "/kompass/mailer/messages/new?excursion=4",
    ]);
    // Only the user's own, from today on: the API narrows, the page doesn't fetch everything.
    expect(requested["/api/members/excursions"]).toEqual(["?mine=true&upcoming=true"]);
    expect(screen.getByRole("link", { name: "Alle Ausfahrten →" })).toHaveAttribute(
      "href",
      "/kompass/excursions",
    );
  });

  it("lists at most five excursions", async () => {
    dashboardReturns({
      excursions: Array.from({ length: 7 }, (_, i) => ({
        ...EXCURSIONS[0],
        id: 10 + i,
        name: `Tour ${i}`,
      })),
    });
    renderWithApp(<Dashboard />, { route: "/kompass" });
    await screen.findByText("Tour 0");
    expect(screen.getByText("Tour 4")).toBeInTheDocument();
    expect(screen.queryByText("Tour 5")).not.toBeInTheDocument();
  });

  it("opens the excursion form from its primary action, with an empty state below it", async () => {
    dashboardReturns({ excursions: [] });
    renderWithApp(<Dashboard />, { route: "/kompass" });

    const activity = await section("Meine Aktivität");
    expect(await screen.findByText("Keine anstehenden Ausfahrten.")).toBeInTheDocument();
    expect(activity.querySelector(".dash-action")).toHaveAttribute(
      "href",
      "/kompass/excursions?new=1",
    );
    expect(screen.getByRole("link", { name: "+ Neue Ausfahrt" })).toBeInTheDocument();
  });

  it("drops the activity section with neither the right to create nor an excursion", async () => {
    capableOf("create_statement");
    dashboardReturns({ excursions: [] });
    renderWithApp(<Dashboard />, { route: "/kompass" });

    await section("Abrechnungen");
    await waitFor(() => expect(screen.queryByText("Lädt…")).not.toBeInTheDocument());
    expect(screen.queryByRole("region", { name: "Meine Aktivität" })).not.toBeInTheDocument();
  });

  it("shows one's own excursions without the create action or message buttons one may not use", async () => {
    capableOf();
    dashboardReturns();
    renderWithApp(<Dashboard />, { route: "/kompass" });

    const activity = await section("Meine Aktivität");
    expect(await screen.findByText("Skifreizeit")).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "+ Neue Ausfahrt" })).not.toBeInTheDocument();
    expect(activity.querySelector(".dash-row-action")).toBeNull();
    expect(screen.queryByRole("link", { name: /Nachricht senden/ })).not.toBeInTheDocument();
  });

  /* --- Meine Gruppen --- */

  it("lists only the groups the user leads, each with a Klettertreff and a message action", async () => {
    dashboardReturns();
    renderWithApp(<Dashboard />, { route: "/kompass" });

    const groups = await section("Meine Gruppen");
    expect(await screen.findByRole("link", { name: /Klettergruppe/ })).toHaveAttribute(
      "href",
      "/kompass/groups/5/members",
    );
    expect(groups).toHaveTextContent("montags 18:00");
    // The year-of-birth range is no longer on the start page.
    expect(groups).not.toHaveTextContent("Jahrgang");
    expect(screen.queryByText("Fremde Gruppe")).not.toBeInTheDocument();
    const actions = [...groups.querySelectorAll(".dash-row-action")];
    expect(actions.map((a) => [a.textContent, a.getAttribute("href")])).toEqual([
      ["Klettertreff", "/kompass/klettertreff?new=1&group=5"],
      ["Nachricht", "/kompass/mailer/messages/new?group=5"],
    ]);
  });

  it.each([
    ["view_klettertreff", ["create_klettertreff", "create_message"]],
    ["create_klettertreff", ["view_klettertreff", "create_message"]],
  ])("offers no Klettertreff action without %s", async (_missing, granted) => {
    capableOf(...granted);
    dashboardReturns();
    renderWithApp(<Dashboard />, { route: "/kompass" });

    const groups = await section("Meine Gruppen");
    await screen.findByRole("link", { name: /Klettergruppe/ });
    expect(groups).not.toHaveTextContent("Klettertreff");
    expect(groups).toHaveTextContent("Nachricht");
  });

  it("shows a led group without row actions when the user may do neither", async () => {
    capableOf();
    dashboardReturns();
    renderWithApp(<Dashboard />, { route: "/kompass" });
    const groups = await section("Meine Gruppen");
    expect(groups.querySelector(".dash-row-actions")).toBeNull();
  });

  it("leaves out the groups section for someone who leads none", async () => {
    dashboardReturns({ groups: [GROUPS[1]] });
    renderWithApp(<Dashboard />, { route: "/kompass" });
    await section("Meine Aktivität");
    await waitFor(() => expect(screen.queryByText("Fremde Gruppe")).not.toBeInTheDocument());
    expect(screen.queryByRole("region", { name: "Meine Gruppen" })).not.toBeInTheDocument();
  });

  it("shows the groups section's error rather than dropping the section", async () => {
    dashboardReturns();
    server.use(
      http.get(api("/api/members/groups"), () =>
        HttpResponse.json({ detail: "kaputt" }, { status: 500 }),
      ),
    );
    renderWithApp(<Dashboard />, { route: "/kompass" });

    const groups = await section("Meine Gruppen");
    await waitFor(() => expect(groups).toHaveTextContent("Konnte nicht geladen werden."));
  });

  /* --- Abrechnungen --- */

  it("lists the open statements first, then the submitted ones greyed", async () => {
    dashboardReturns();
    renderWithApp(<Dashboard />, { route: "/kompass" });

    const statements = await section("Abrechnungen");
    await screen.findByText("Hallenmiete Februar");
    const rows = [...statements.querySelectorAll(".dash-row")];
    expect(rows.map((r) => r.querySelector(".dash-row-main")?.textContent)).toEqual([
      "F26-01 Skifreizeit",
      "Hallenmiete Februar",
    ]);
    expect(rows[0]).not.toHaveClass("is-muted");
    expect(rows[1]).toHaveClass("is-muted");
    expect(statements).toHaveTextContent("240,50 €");
    expect(requested["/api/finance/statements"]?.sort()).toEqual([
      "?mine=true&status=0",
      "?mine=true&status=1",
    ]);
    expect(screen.getByRole("link", { name: "+ Neue Abrechnung" })).toHaveAttribute(
      "href",
      "/kompass/finance/statements/new",
    );
  });

  it("says there are no open statements under the create action", async () => {
    dashboardReturns({ open: [], submitted: [] });
    renderWithApp(<Dashboard />, { route: "/kompass" });
    expect(await screen.findByText("Keine offenen Abrechnungen.")).toBeInTheDocument();
  });

  it("falls back to neutral labels for rows the API left bare", async () => {
    dashboardReturns({
      groups: [{ ...GROUPS[0], time_info: "" }],
      excursions: [{ id: 4, code: "", name: "", place: "", date: null }],
      open: [{ id: 1, title: "", status_display: "", total_pretty: "" }],
      submitted: [],
    });
    renderWithApp(<Dashboard />, { route: "/kompass" });
    expect(await screen.findByText("Ausfahrt")).toBeInTheDocument();
    expect(await screen.findByText("Abrechnung")).toBeInTheDocument();
    expect(screen.getByText("0 TN")).toBeInTheDocument();
    const group = screen.getByRole("link", { name: "Klettergruppe" });
    expect(group.querySelector(".dash-row-sub")).toBeNull();
  });

  it("leaves out the statements section with neither the right to create nor a statement", async () => {
    capableOf("create_excursion");
    dashboardReturns({ open: [], submitted: [] });
    renderWithApp(<Dashboard />, { route: "/kompass" });
    await section("Meine Aktivität");
    await waitFor(() => expect(screen.queryByText("Lädt…")).not.toBeInTheDocument());
    expect(screen.queryByRole("region", { name: "Abrechnungen" })).not.toBeInTheDocument();
  });

  it("still shows one's own statements without the right to create one", async () => {
    capableOf();
    dashboardReturns();
    renderWithApp(<Dashboard />, { route: "/kompass" });
    await section("Abrechnungen");
    expect(await screen.findByText("F26-01 Skifreizeit")).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "+ Neue Abrechnung" })).not.toBeInTheDocument();
  });

  it("keeps a failed list within its own section", async () => {
    dashboardReturns();
    server.use(
      http.get(api("/api/members/excursions"), () =>
        HttpResponse.json({ detail: "kaputt" }, { status: 500 }),
      ),
    );
    renderWithApp(<Dashboard />, { route: "/kompass" });

    const activity = await section("Meine Aktivität");
    await waitFor(() => expect(activity).toHaveTextContent("Konnte nicht geladen werden."));
    expect(await screen.findByText("F26-01 Skifreizeit")).toBeInTheDocument();
  });

  it("shows a loading state per section while the queries are in flight", async () => {
    // Capabilities resolve before the section's own query does, so the
    // section itself (gated on `capable`) is already on screen while its list
    // is still loading — this is the only way `ListPanel`'s own "Lädt…" is
    // ever reached rather than the quicker-resolving sibling sections'.
    dashboardReturns();
    server.use(
      http.get(api("/api/members/excursions"), async () => {
        await delay(50);
        return HttpResponse.json(EXCURSIONS);
      }),
    );
    renderWithApp(<Dashboard />, { route: "/kompass" });

    const activity = await section("Meine Aktivität");
    expect(await within(activity).findByText("Lädt…")).toBeInTheDocument();
    await waitFor(() => expect(within(activity).queryByText("Lädt…")).not.toBeInTheDocument());
    expect(await screen.findByText("Skifreizeit")).toBeInTheDocument();
  });

  /* --- Material --- */

  it("counts the user's material, each count leading to Mein Material", async () => {
    dashboardReturns({ mine: { ...MINE, to_decide: 2 } });
    renderWithApp(<Dashboard />, { route: "/kompass" });

    const material = await section("Material");
    const counts = await screen.findByRole("link", { name: "3 ausgeliehen" });
    expect(counts).toHaveAttribute("href", "/kompass/material/mine");
    expect(screen.getByRole("link", { name: "1 Reservierung" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "2 Anfragen zu entscheiden" })).toBeInTheDocument();
    // The lending desk is for the material team only.
    expect(material).not.toHaveTextContent("Ausgabe");
  });

  it("leaves out zero counts, and says so when everything is zero", async () => {
    dashboardReturns({ mine: { held: [], held_sizes: [], reservations: [{ id: 1 }, { id: 2 }], to_decide: 0 } });
    renderWithApp(<Dashboard />, { route: "/kompass" });
    expect(await screen.findByRole("link", { name: "2 Reservierungen" })).toBeInTheDocument();
    expect(screen.queryByText(/ausgeliehen/)).not.toBeInTheDocument();
    expect(screen.queryByText(/zu entscheiden/)).not.toBeInTheDocument();
  });

  it("says when the user has no material", async () => {
    dashboardReturns({ mine: { held: [], held_sizes: [], reservations: [], to_decide: 0 } });
    renderWithApp(<Dashboard />, { route: "/kompass" });
    expect(await screen.findByText("Du hast kein Material ausgeliehen.")).toBeInTheDocument();
    // The search is there regardless.
    expect(screen.getByRole("searchbox", { name: "Material suchen" })).toBeInTheDocument();
  });

  it("links the lending desk for the material team", async () => {
    useMe({ grants: grant("equipment.lending") });
    dashboardReturns();
    renderWithApp(<Dashboard />, { route: "/kompass" });
    expect(await screen.findByRole("link", { name: "Ausgabe →" })).toHaveAttribute(
      "href",
      "/kompass/material/desk",
    );
  });

  it("searches the catalogue from the start page", async () => {
    dashboardReturns();
    const { user } = renderWithApp(
      <Routes>
        <Route path="/kompass" element={<Dashboard />} />
        <Route path="/kompass/material" element={<LocationProbe />} />
      </Routes>,
      { route: "/kompass" },
    );
    await user.type(await screen.findByRole("searchbox", { name: "Material suchen" }), "Seil 60m");
    await user.click(screen.getByRole("button", { name: "Suchen" }));
    expect(await screen.findByTestId("location")).toHaveTextContent("?q=Seil%2060m");
  });

  it("opens the catalogue unfiltered for an empty search", async () => {
    dashboardReturns();
    const { user } = renderWithApp(
      <Routes>
        <Route path="/kompass" element={<Dashboard />} />
        <Route path="/kompass/material" element={<LocationProbe />} />
      </Routes>,
      { route: "/kompass" },
    );
    await screen.findByRole("searchbox", { name: "Material suchen" });
    await user.click(screen.getByRole("button", { name: "Suchen" }));
    expect(await screen.findByTestId("location")).toHaveTextContent(/^\/kompass\/material$/);
  });

  it("says so when the material counts fail to load", async () => {
    dashboardReturns();
    server.use(
      http.get(api("/api/material/mine"), () => HttpResponse.json({ detail: "x" }, { status: 500 })),
    );
    renderWithApp(<Dashboard />, { route: "/kompass" });
    const material = await section("Material");
    await waitFor(() => expect(material).toHaveTextContent("Konnte nicht geladen werden."));
  });

  /* --- layout --- */

  it("puts activities left and money and material right for a leader", async () => {
    dashboardReturns();
    renderWithApp(<Dashboard />, { route: "/kompass" });
    await section("Meine Gruppen");
    const stacks = [...document.querySelectorAll(".dash-stack")];
    expect(
      stacks.map((stack) => [...stack.querySelectorAll("section")].map((s) => s.getAttribute("aria-label"))),
    ).toEqual([
      ["Meine Aktivität", "Meine Gruppen"],
      ["Abrechnungen", "Material"],
    ]);
  });

  it("lets office staff who lead nothing use both columns for what is left", async () => {
    capableOf("create_statement");
    dashboardReturns({ groups: [GROUPS[1]], excursions: [] });
    renderWithApp(<Dashboard />, { route: "/kompass" });
    await section("Abrechnungen");
    await waitFor(() => expect(screen.queryByText("Lädt…")).not.toBeInTheDocument());
    const stacks = [...document.querySelectorAll(".dash-stack")];
    expect(stacks.map((stack) => stack.querySelectorAll("section").length)).toEqual([1, 1]);
  });

  /* --- links --- */

  it("shows the links as one collapsed row of icons and titles, never their URLs", async () => {
    dashboardReturns();
    renderWithApp(<Dashboard />, { route: "/kompass" });

    const links = await section("Links");
    const wiki = await screen.findByRole("link", { name: /JL-Wiki/ });
    expect(wiki).toHaveAttribute("href", "https://wiki.example.org");
    expect(wiki).toHaveAttribute("title", "Protokolle, Vorlagen und Ausrüstungslisten");
    // The uploaded icon is served by the backend, so it needs the API origin.
    expect(wiki.querySelector("img")).toHaveAttribute("src", `${API_BASE}/media/icons/wiki.png`);
    expect(links.querySelectorAll(".dash-chip")).toHaveLength(3);
    expect(screen.queryByText("https://wiki.example.org")).not.toBeInTheDocument();
    // Collapsed: the descriptions only as tooltips.
    expect(screen.queryByText("Vorhersage für die Alpen")).not.toBeInTheDocument();
    // Below the work sections.
    const sections = [...document.querySelectorAll("section")];
    expect(sections[sections.length - 1]).toBe(links);
  });

  it("opens the full tiles with their descriptions on demand", async () => {
    dashboardReturns();
    const { user } = renderWithApp(<Dashboard />, { route: "/kompass" });

    await user.click(await screen.findByRole("button", { name: "Alle Links" }));
    expect(screen.getByText("Protokolle, Vorlagen und Ausrüstungslisten")).toBeInTheDocument();
    expect(document.querySelectorAll(".dash-link")).toHaveLength(3);
    const bare = screen.getByRole("link", { name: /intern\.example\.org/ });
    // No uploaded icon: the plate carries the initial, and no blank description line.
    expect(bare.querySelector("img")).toBeNull();
    expect(bare.querySelector(".dash-link-mark")).toHaveTextContent("I");
    expect(bare.querySelector(".dash-link-desc")).toBeNull();

    await user.click(screen.getByRole("button", { name: "Weniger" }));
    expect(document.querySelectorAll(".dash-chip")).toHaveLength(3);
  });

  it("still labels a link whose URL carries no host", async () => {
    // URLField validation keeps this out of new rows, but a link stored before
    // the API enforced it must not render as a blank chip with a blank plate.
    dashboardReturns({
      links: [{ id: 9, title: "", description: "", url: "https://", icon: null, visible: true }],
    });
    renderWithApp(<Dashboard />, { route: "/kompass" });

    const bare = await screen.findByRole("link", { name: /Link/ });
    expect(bare.querySelector(".dash-chip-title")).toHaveTextContent("Link");
    expect(bare.querySelector(".dash-link-mark")).toHaveTextContent("L");
    expect(bare).not.toHaveAttribute("title");
  });

  it("drops the links entirely when none are visible", async () => {
    dashboardReturns({ links: [] });
    renderWithApp(<Dashboard />, { route: "/kompass" });
    await section("Meine Aktivität");
    expect(screen.queryByRole("region", { name: "Links" })).not.toBeInTheDocument();
  });
});

function LocationProbe() {
  const location = useLocation();
  return <p data-testid="location">{location.pathname + location.search}</p>;
}
