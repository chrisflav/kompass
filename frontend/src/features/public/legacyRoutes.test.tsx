import { screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it } from "vitest";

import { api, http, HttpResponse, server } from "../../test/server";
import { renderRoute } from "../../test/utils";

/**
 * The pre-SPA Django URLs are still in circulation (bookmarks, e-mails sent
 * years ago), so each must land on its new flow with the ``?key=`` intact.
 */
describe("legacy URL redirects", () => {
  const cases: [string, string][] = [
    ["/members/echo", "Daten aktualisieren"],
    ["/members/registration", "Anmeldung zur Gruppe"],
    ["/members/register/upload", "Anmeldebogen hochladen"],
    ["/members/register/download", "Anmeldebogen hochladen"],
    ["/members/register", "Anmeldung"],
    ["/members/waitinglist/confirm", "Warteliste bestätigen"],
    ["/members/waitinglist/leave", "Warteliste verlassen"],
    ["/members/waitinglist/invitation/confirm", "Einladung annehmen"],
    ["/members/waitinglist/invitation/reject", "Einladung ablehnen"],
    ["/members/waitinglist", "Auf die Warteliste"],
    ["/members/mail/confirm", "E-Mail bestätigen"],
    ["/newsletter/unsubscribe", "Newsletter abbestellen"],
    ["/login/register", "Passwort setzen"],
  ];

  it.each(cases)("%s lands on the %s flow", (from, heading) => {
    renderRoute(from, { authenticated: false });
    expect(screen.getByRole("heading", { name: heading })).toBeInTheDocument();
  });

  it.each(cases)("the /de/ variant of %s works too", (from, heading) => {
    renderRoute(`/de${from}`, { authenticated: false });
    expect(screen.getByRole("heading", { name: heading })).toBeInTheDocument();
  });

  it("preserves the secret key across the redirect", () => {
    renderRoute("/de/members/mail/confirm?key=GEHEIM", { authenticated: false });
    // With the key carried over the flow offers its action rather than the
    // "no key given" error.
    expect(screen.getByRole("button", { name: "E-Mail bestätigen" })).toBeInTheDocument();
  });
});

/**
 * The old website's own addresses, and the forms Django still answered on the
 * frontend's domain until now (`/newsletter`, `/LBAlpin`).
 */
describe("legacy website redirects", () => {
  // The public pages render around these; nothing in them is under test here.
  beforeEach(() =>
    server.use(
      http.get(api("/api/startpage/public/navigation"), () =>
        HttpResponse.json({ root_section: null, sections: [], groups: [] }),
      ),
      ...[
        "/api/startpage/public/groups/:name",
        "/api/startpage/public/sections/:section",
        "/api/startpage/public/sections/:section/posts/:post",
      ].map((path) => http.get(api(path), () => HttpResponse.json({}, { status: 404 }))),
    ),
  );

  it.each([
    ["/newsletter/", "Newsletter abbestellen"],
    ["/de/newsletter", "Newsletter abbestellen"],
    ["/LBAlpin/Programm", "Termin einreichen"],
    ["/de/LBAlpin/Programm2026", "Termin einreichen"],
  ])("%s lands on the %s form", async (from, heading) => {
    renderRoute(from, { authenticated: false });
    expect(await screen.findByRole("heading", { name: heading })).toBeInTheDocument();
  });

  afterEach(() => server.events.removeAllListeners());

  it.each([
    ["/gruppen/Klettergruppe", "/gruppe/Klettergruppe"],
    ["/de/gruppen/Klettergruppe/", "/gruppe/Klettergruppe"],
    ["/ausbildung", "/bereich/ausbildung"],
    ["/de/ausbildung", "/bereich/ausbildung"],
    ["/berichte/skifreizeit-2026", "/beitrag/berichte/skifreizeit-2026"],
    ["/de/berichte/skifreizeit-2026/", "/beitrag/berichte/skifreizeit-2026"],
  ])("%s moves to %s", async (from, to) => {
    const requested: string[] = [];
    server.events.on("request:start", ({ request }) => requested.push(new URL(request.url).pathname));
    renderRoute(from, { authenticated: false });
    // Each page asks the API for its own data, which names where it landed.
    const resource = {
      "/gruppe/Klettergruppe": "/api/startpage/public/groups/Klettergruppe",
      "/bereich/ausbildung": "/api/startpage/public/sections/ausbildung",
      "/beitrag/berichte/skifreizeit-2026":
        "/api/startpage/public/sections/berichte/posts/skifreizeit-2026",
    }[to];
    await waitFor(() => expect(requested).toContain(resource));
  });

  it("keeps the pages that kept their address, dropping only the language", async () => {
    server.use(
      http.get(api("/api/startpage/public/faqs"), () => HttpResponse.json([])),
    );
    renderRoute("/de/gruppen/faq", { authenticated: false });
    expect(await screen.findByRole("heading", { name: "Häufige Fragen" })).toBeInTheDocument();
  });
});
