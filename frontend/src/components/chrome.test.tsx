import { screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import { Route, Routes } from "react-router-dom";

import {
  api,
  DEFAULT_ME,
  http,
  HttpResponse,
  NO_CAPABILITIES,
  server,
  useMe,
  useSite,
} from "../test/server";
import { cascadedValue } from "../test/css";
import { captureNavigations, renderWithApp, restoreNavigations } from "../test/utils";
import { AppRoutes } from "../routes";
import { ContourField, contourSeed, KompassMark } from "./Contour";
import { AppLayout, ProtectedRoute, PublicLayout } from "./Layout";
import { NotFound, Placeholder } from "./Placeholder";
import { SiteHeader } from "./SiteHeader";
import { useUnloadWarning } from "./unsavedChanges";

const NAV = {
  root_section: { id: 1, title: "Verein", urlname: "verein" },
  sections: [
    { id: 2, title: "Ausbildung", urlname: "ausbildung", show_in_navigation: true },
    { id: 3, title: "Intern", urlname: "intern", show_in_navigation: false },
    // The root section is already represented by the first dropdown; listing it
    // again would duplicate the entry.
    { id: 1, title: "Verein", urlname: "verein", show_in_navigation: true },
  ],
  groups: [{ id: 5, name: "Klettergruppe" }],
};

function navReturns(data: Record<string, unknown> = NAV) {
  server.use(http.get(api("/api/startpage/public/navigation"), () => HttpResponse.json(data)));
}

// Signing out leaves the page; the tests that do so capture where it went.
afterEach(restoreNavigations);

describe("Contour", () => {
  it("draws one decorative contour ring per requested level", () => {
    const { container } = renderWithApp(<ContourField rings={4} />, { authenticated: false });
    const svg = container.querySelector("svg")!;
    expect(svg).toHaveAttribute("aria-hidden", "true");
    expect(svg.querySelectorAll("path")).toHaveLength(4);
    // Deterministic geometry: no randomness, so the same props draw the same path.
    expect(svg.querySelector("path")!.getAttribute("d")).toMatch(/^M[\d.]+ [\d.]+L/);
  });

  it("defaults to the hero field", () => {
    const { container } = renderWithApp(<ContourField />, { authenticated: false });
    expect(container.querySelector("svg")).toHaveClass("hero-contour");
    expect(container.querySelectorAll("path")).toHaveLength(11);
  });

  // The unseeded field is the backdrop of the login, the public hero, the
  // sidebar brand and the dashboard hero. Nothing in those four screens would
  // notice it quietly changing shape, so pin it: `seed` exists for the post
  // placeholders and must leave the default slope exactly where it was.
  it("keeps the unseeded slope the four heroes already draw", () => {
    const { container } = renderWithApp(<ContourField />, { authenticated: false });
    const paths = [...container.querySelectorAll("path")].map((p) => p.getAttribute("d"));
    expect(paths[0]).toBe(
      "M89.0 40.0L89.2 40.4L89.3 40.8L89.3 41.2L89.2 41.6L89.0 41.9L88.8 42.3L88.5 42.6" +
        "L88.1 42.8L87.7 43.0L87.3 43.2L86.9 43.4L86.5 43.5L86.1 43.7L85.7 43.8L85.3 43.9" +
        "L84.9 44.0L84.4 44.0L84.0 44.0L83.6 44.0L83.2 43.9L82.8 43.8L82.4 43.6L82.0 43.5" +
        "L81.6 43.3L81.3 43.2L80.9 43.0L80.5 42.9L80.1 42.7L79.8 42.4L79.4 42.2L79.2 41.9" +
        "L79.0 41.5L78.8 41.1L78.8 40.7L78.9 40.4L79.0 40.0L79.2 39.7L79.3 39.3L79.5 39.0" +
        "L79.6 38.7L79.8 38.4L79.9 38.1L80.0 37.7L80.2 37.4L80.4 37.1L80.7 36.7L81.0 36.5" +
        "L81.4 36.2L81.8 36.1L82.2 35.9L82.6 35.9L83.1 35.8L83.6 35.8L84.0 35.8L84.4 35.8" +
        "L84.9 35.9L85.3 36.0L85.7 36.1L86.1 36.2L86.5 36.4L86.9 36.6L87.1 36.9L87.4 37.2" +
        "L87.6 37.5L87.7 37.9L87.9 38.2L88.0 38.5L88.2 38.8L88.4 39.0L88.6 39.3L88.8 39.7" +
        "L89.0 40.0Z",
    );
    // …and the ten rings around it, which a per-ring drift would stretch.
    expect(paths.join("").length).toBe(8302);
  });

  it("draws a different hillside for a different seed, the same one twice", () => {
    const render = (seed: number) =>
      [
        ...renderWithApp(<ContourField seed={seed} />, {
          authenticated: false,
        }).container.querySelectorAll("path"),
      ].map((p) => p.getAttribute("d"));

    const unseeded = render(0);
    expect(render(contourSeed("arco"))).not.toEqual(unseeded);
    expect(render(contourSeed("raetikon"))).not.toEqual(render(contourSeed("arco")));
    // Same key, same hill — a reader who comes back tomorrow sees what they saw.
    expect(render(contourSeed("arco"))).toEqual(render(contourSeed("arco")));
  });

  it("renders the brand mark as decoration, never as content", () => {
    const { container } = renderWithApp(<KompassMark size={40} />, { authenticated: false });
    const img = container.querySelector("img")!;
    expect(img).toHaveAttribute("alt", "");
    expect(img).toHaveAttribute("aria-hidden", "true");
    expect(img).toHaveAttribute("width", "40");
  });
});

describe("Placeholder", () => {
  it("says plainly that a surface is not built yet", () => {
    renderWithApp(<Placeholder title="Statistik" />, { authenticated: false });
    expect(screen.getByRole("heading", { name: "Statistik" })).toBeInTheDocument();
    expect(screen.getByText("Noch nicht implementiert.")).toBeInTheDocument();
  });

  it("offers a way home from a 404", () => {
    renderWithApp(<NotFound />, { authenticated: false });
    expect(screen.getByRole("heading", { name: "404" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Zur Startseite" })).toHaveAttribute("href", "/");
  });
});

describe("ProtectedRoute", () => {
  it("lets a signed-in user through", () => {
    renderWithApp(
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
    expect(screen.getByText("Geheim")).toBeInTheDocument();
  });

  it("sends a signed-out visitor to the login screen", () => {
    renderWithApp(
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
      { route: "/kompass", authenticated: false },
    );
    expect(screen.getByText("Anmeldung")).toBeInTheDocument();
    expect(screen.queryByText("Geheim")).not.toBeInTheDocument();
  });
});

describe("layouts", () => {
  it("wraps the workspace in the app chrome", async () => {
    renderWithApp(
      <Routes>
        <Route element={<AppLayout />}>
          <Route path="/kompass" element={<p>Inhalt</p>} />
        </Route>
      </Routes>,
      { route: "/kompass" },
    );
    expect(await screen.findByText("Inhalt")).toBeInTheDocument();
    expect(screen.getByRole("navigation", { name: "Hauptnavigation" })).toBeInTheDocument();
    expect(await screen.findByText("JDAV Ludwigsburg · Kompass 2.0.1")).toBeInTheDocument();
  });

  it("wraps the public site in the same shell plus a footer", async () => {
    navReturns();
    renderWithApp(
      <Routes>
        <Route element={<PublicLayout />}>
          <Route path="/" element={<p>Startseite</p>} />
        </Route>
      </Routes>,
      { route: "/", authenticated: false },
    );
    expect(await screen.findByText("Startseite")).toBeInTheDocument();
    expect(await screen.findByText(/JDAV Ludwigsburg · Kompass/)).toBeInTheDocument();
  });

  it("marks a test instance with a banner in its colour", async () => {
    useSite({ instance_label: "TEST", instance_color: "#1565c0" });
    renderWithApp(
      <Routes>
        <Route element={<AppLayout />}>
          <Route path="/kompass" element={<p>Inhalt</p>} />
        </Route>
      </Routes>,
      { route: "/kompass" },
    );
    const banner = await screen.findByText("TEST · Kompass 2.0.1");
    expect(banner).toHaveStyle({ background: "#1565c0" });
  });

  it("marks production with nothing", async () => {
    navReturns();
    const { container } = renderWithApp(
      <Routes>
        <Route element={<PublicLayout />}>
          <Route path="/" element={<p>Startseite</p>} />
        </Route>
      </Routes>,
      { route: "/", authenticated: false },
    );
    expect(await screen.findByText(/JDAV Ludwigsburg · Kompass/)).toBeInTheDocument();
    expect(container.querySelector(".instance-banner")).toBeNull();
  });

  it("names the image's commit next to the version", async () => {
    useSite({ version: "2.1.0", build_sha: "15cb2527a3c1d9e8" });
    navReturns();
    renderWithApp(
      <Routes>
        <Route element={<PublicLayout />}>
          <Route path="/" element={<p>Startseite</p>} />
        </Route>
      </Routes>,
      { route: "/", authenticated: false },
    );
    expect(
      await screen.findByText("JDAV Ludwigsburg · Kompass 2.1.0 (15cb252)"),
    ).toBeInTheDocument();
  });
});

describe("SiteHeader — admin variant", () => {
  it("opens an area dropdown and closes it on a click outside", async () => {
    const { user } = renderWithApp(<SiteHeader variant="app" />, { route: "/kompass/members" });

    const trigger = screen.getByRole("button", { name: /Teilnehmende/ });
    expect(trigger).toHaveAttribute("aria-expanded", "false");
    // The area is highlighted because the current route lives inside it.
    expect(trigger).toHaveClass("active");

    await user.click(trigger);
    expect(trigger).toHaveAttribute("aria-expanded", "true");
    expect(screen.getByRole("link", { name: "Warteliste" })).toHaveAttribute(
      "href",
      "/kompass/waiters",
    );

    await user.click(document.body);
    await waitFor(() => expect(trigger).toHaveAttribute("aria-expanded", "false"));
  });

  it("closes an open dropdown on Escape", async () => {
    const { user } = renderWithApp(<SiteHeader variant="app" />, { route: "/kompass" });
    const trigger = screen.getByRole("button", { name: /Finanzen/ });
    await user.click(trigger);
    expect(trigger).toHaveAttribute("aria-expanded", "true");

    await user.keyboard("{Escape}");
    await waitFor(() => expect(trigger).toHaveAttribute("aria-expanded", "false"));
  });

  it("selecting an item closes the dropdown again", async () => {
    const { user } = renderWithApp(<SiteHeader variant="app" />, { route: "/kompass" });
    const trigger = screen.getByRole("button", { name: /Website/ });
    await user.click(trigger);
    await user.click(await screen.findByRole("link", { name: "Beiträge" }));
    await waitFor(() => expect(trigger).toHaveAttribute("aria-expanded", "false"));
  });

  it("offers the profile and logout under the user's name", async () => {
    const assigned = captureNavigations();
    const { user } = renderWithApp(<SiteHeader variant="app" />, { route: "/kompass" });

    const menu = await screen.findByRole("button", { name: /Hannah Beckers/ });
    await user.click(menu);
    expect(screen.getByRole("link", { name: "Mein Profil" })).toHaveAttribute(
      "href",
      "/kompass/members/7",
    );

    await user.click(screen.getByRole("button", { name: "Abmelden" }));
    await waitFor(() => expect(assigned).toEqual(["/"]));
    expect(localStorage.getItem("kompass_token")).toBeNull();
  });

  it("sets every entry of the user menu in the same size", async () => {
    // taxis #683: "Abmelden" is a <button>, and `font: inherit` gave it the
    // dropdown's size instead of the item's, larger than the links above it.
    const { user } = renderWithApp(<SiteHeader variant="app" />, { route: "/kompass" });
    await user.click(await screen.findByRole("button", { name: /Hannah Beckers/ }));
    const entries = [
      screen.getByRole("link", { name: "Mein Profil" }),
      screen.getByRole("link", { name: "Zwei-Faktor-Authentifizierung" }),
      screen.getByRole("button", { name: "Abmelden" }),
    ];
    const sizes = entries.map((e) => cascadedValue(e, "font-size"));
    expect(sizes).toEqual(["0.9rem", "0.9rem", "0.9rem"]);
    // …and no `font` shorthand reaches any of them to reset it (jsdom does not
    // expand the shorthand into `font-size`, so ask for it directly).
    expect(entries.map((e) => cascadedValue(e, "font"))).toEqual([null, null, null]);
  });

  it("asks before signing out over unsaved input, and only then revokes", async () => {
    const assigned = captureNavigations();
    let logouts = 0;
    server.use(
      http.post(api("/api/logindata/logout"), () => {
        logouts += 1;
        return new HttpResponse(null, { status: 204 });
      }),
    );
    function Draft() {
      useUnloadWarning(true);
      return null;
    }
    const { user } = renderWithApp(
      <>
        <SiteHeader variant="app" />
        <Draft />
      </>,
      { route: "/kompass" },
    );
    const openMenu = async () =>
      user.click(await screen.findByRole("button", { name: /Hannah Beckers/ }));

    await openMenu();
    await user.click(screen.getByRole("button", { name: "Abmelden" }));
    expect(await screen.findByText("Änderungen verwerfen?")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Abbrechen" }));
    expect(logouts).toBe(0);
    expect(localStorage.getItem("kompass_token")).not.toBeNull();

    await openMenu();
    await user.click(screen.getByRole("button", { name: "Abmelden" }));
    await user.click(await screen.findByRole("button", { name: "Bestätigen" }));
    await waitFor(() => expect(assigned).toEqual(["/"]));
    expect(logouts).toBe(1);
    // Already asked: the browser's own prompt stays quiet on the way out.
    const unload = new Event("beforeunload", { cancelable: true });
    window.dispatchEvent(unload);
    expect(unload.defaultPrevented).toBe(false);
  });

  it("says so when the account has no member profile", async () => {
    server.use(
      http.get(api("/api/members/me"), () =>
        HttpResponse.json({
          user_id: 1,
          username: "admin",
          name: "Admin",
          member_id: null,
          is_staff: true,
          is_superuser: true,
          permissions: [],
        }),
      ),
    );
    const { user } = renderWithApp(<SiteHeader variant="app" />, { route: "/kompass" });
    await user.click(await screen.findByRole("button", { name: /Admin/ }));
    expect(screen.getByText("Kein Teilnehmenden-Profil")).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Mein Profil" })).not.toBeInTheDocument();
  });

  it("falls back to a neutral label before /me has answered", () => {
    renderWithApp(<SiteHeader variant="app" />, { route: "/kompass" });
    expect(screen.getByRole("button", { name: /Konto/ })).toBeInTheDocument();
  });

  it("shows the public ↔ Kompass switch only while signed in", () => {
    renderWithApp(<SiteHeader variant="app" />, { route: "/kompass" });
    expect(screen.getByRole("group", { name: "Bereich wechseln" })).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Anmelden" })).not.toBeInTheDocument();
  });

  it("offers a login link instead when signed out", () => {
    navReturns();
    renderWithApp(<SiteHeader variant="public" />, { route: "/", authenticated: false });
    expect(screen.getByRole("link", { name: "Anmelden" })).toHaveAttribute("href", "/login");
    expect(screen.queryByRole("group", { name: "Bereich wechseln" })).not.toBeInTheDocument();
  });

  it("points the brand at the dashboard in the app and at the site outside it", async () => {
    const app = renderWithApp(<SiteHeader variant="app" />, { route: "/kompass" });
    expect(await screen.findByRole("link", { name: /JDAV Ludwigsburg/ })).toHaveAttribute(
      "href",
      "/kompass",
    );
    app.unmount();

    navReturns();
    renderWithApp(<SiteHeader variant="public" />, { route: "/" });
    expect(await screen.findByRole("link", { name: /JDAV Ludwigsburg/ })).toHaveAttribute(
      "href",
      "/",
    );
  });

  it("carries the deployment's own section in the wordmark", async () => {
    // Nothing in the chrome names one section; whoever runs the deployment does.
    useSite({ display_name: "JDAV Musterstadt" });
    renderWithApp(<SiteHeader variant="app" />, { route: "/kompass" });
    expect(await screen.findByRole("link", { name: /JDAV Musterstadt/ })).toBeInTheDocument();
  });
});

describe("SiteHeader — public variant", () => {
  it("builds the navigation from the live startpage data", async () => {
    navReturns();
    const { user } = renderWithApp(<SiteHeader variant="public" />, { route: "/" });

    // The root section names the first dropdown…
    const verein = await screen.findByRole("button", { name: /Verein/ });
    await user.click(verein);
    expect(screen.getByRole("link", { name: "Aktuelles" })).toHaveAttribute("href", "/aktuelles");

    // …every other opted-in section becomes a plain top-level link…
    expect(screen.getByRole("link", { name: "Ausbildung" })).toHaveAttribute(
      "href",
      "/bereich/ausbildung",
    );
    // …and one that opted out does not appear at all.
    expect(screen.queryByRole("link", { name: "Intern" })).not.toBeInTheDocument();
  });

  it("lists the public groups under Gruppen", async () => {
    navReturns();
    const { user } = renderWithApp(<SiteHeader variant="public" />, { route: "/" });
    await user.click(await screen.findByRole("button", { name: /Gruppen/ }));

    expect(screen.getByRole("link", { name: "Alle Gruppen" })).toHaveAttribute("href", "/gruppen");
    expect(screen.getByRole("link", { name: "Stundenplan" })).toHaveAttribute(
      "href",
      "/gruppen/stundenplan",
    );
    expect(screen.getByRole("link", { name: "Klettergruppe" })).toHaveAttribute(
      "href",
      "/gruppe/Klettergruppe",
    );
    expect(screen.getByRole("link", { name: "FAQ" })).toHaveAttribute("href", "/gruppen/faq");
    // Signing up belongs with the groups it signs you up for.
    expect(screen.getByRole("link", { name: "Auf die Warteliste" })).toHaveAttribute(
      "href",
      "/warteliste",
    );
  });

  it("still renders a usable bar when the navigation endpoint gives nothing", async () => {
    navReturns({});
    renderWithApp(<SiteHeader variant="public" />, { route: "/" });
    // "Verein" is the fallback label for a site without a root section.
    expect(await screen.findByRole("button", { name: /Verein/ })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Impressum" })).toBeInTheDocument();
  });

  it("highlights the section link for the page being viewed", async () => {
    navReturns();
    renderWithApp(<SiteHeader variant="public" />, { route: "/impressum" });
    expect(await screen.findByRole("link", { name: "Ausbildung" })).not.toHaveClass("active");
    expect(screen.getByRole("link", { name: "Impressum" })).toHaveClass("nav-link", "active");
  });

  it("keeps the mode switch in the drawer on the public site", async () => {
    navReturns();
    const { user } = renderWithApp(<SiteHeader variant="public" />, { route: "/" });
    await user.click(screen.getByRole("button", { name: "Menü" }));

    const inDrawer = within(document.querySelector(".drawer-switch") as HTMLElement);
    expect(inDrawer.getByRole("link", { name: "Website" })).toHaveClass("ctx", "active");
    expect(inDrawer.getByRole("link", { name: "Kompass" })).not.toHaveClass("active");
  });

  it("does not fetch the public navigation inside the app", () => {
    // No handler is registered: MSW is set to fail on any unhandled request, so
    // this passing at all proves the query stayed disabled.
    renderWithApp(<SiteHeader variant="app" />, { route: "/kompass" });
    expect(screen.getByRole("button", { name: /Verwaltung/ })).toBeInTheDocument();
  });
});

describe("SiteHeader — Verwaltung", () => {
  const ACCOUNT_ENTRIES = ["Benutzer*innen", "Rechtegruppen", "Registrierungspasswörter"];

  /** The Verwaltung links, once /api/members/me (and so the permissions) arrived. */
  async function verwaltungLinks() {
    const { user } = renderWithApp(<SiteHeader variant="app" />, { route: "/kompass" });
    // "Ausgabe" is gated on equipment.manage_lending, which every case holds.
    await user.click(screen.getByRole("button", { name: /Material/ }));
    await screen.findByRole("link", { name: "Ausgabe" });
    await user.click(screen.getByRole("button", { name: /Verwaltung/ }));
    return within(document.querySelector(".nav-dropdown") as HTMLElement);
  }

  it("hides the account entries without view or change permission", async () => {
    useMe({
      permissions: [
        "equipment.manage_lending",
        "feedback.view_feedback",
        "logindata.add_logindatum",
        "logindata.add_authgroup",
      ],
    });
    const dropdown = await verwaltungLinks();
    expect(dropdown.getByRole("link", { name: "Feedback" })).toBeInTheDocument();
    for (const label of ACCOUNT_ENTRIES) {
      expect(dropdown.queryByRole("link", { name: label })).not.toBeInTheDocument();
    }
  });

  it.each([["view"], ["change"]])("shows the account entries with the %s permission", async (action) => {
    useMe({
      permissions: [
        "equipment.manage_lending",
        ...["logindatum", "authgroup", "registrationpassword"].map((m) => `logindata.${action}_${m}`),
      ],
    });
    const dropdown = await verwaltungLinks();
    for (const label of ACCOUNT_ENTRIES) {
      expect(dropdown.getByRole("link", { name: label })).toBeInTheDocument();
    }
  });

  it("hides Protokoll without the view_audit capability", async () => {
    useMe({ permissions: ["equipment.manage_lending", "feedback.view_feedback"] });
    const dropdown = await verwaltungLinks();
    expect(dropdown.queryByRole("link", { name: "Protokoll" })).not.toBeInTheDocument();
  });

  it("links Protokoll with the view_audit capability", async () => {
    useMe({
      permissions: ["equipment.manage_lending"],
      capabilities: { ...DEFAULT_ME.capabilities, view_audit: true },
    });
    const dropdown = await verwaltungLinks();
    expect(dropdown.getByRole("link", { name: "Protokoll" })).toHaveAttribute(
      "href",
      "/kompass/protokoll",
    );
  });
});

describe("SiteHeader — Teilnehmende", () => {
  async function teilnehmendeLinks() {
    const { user } = renderWithApp(<SiteHeader variant="app" />, { route: "/kompass" });
    // Wait for /api/members/me, so the gated entries are decided.
    await user.click(screen.getByRole("button", { name: /Material/ }));
    await screen.findByRole("link", { name: "Ausgabe" });
    await user.click(screen.getByRole("button", { name: /Teilnehmende/ }));
    return within(document.querySelector(".nav-dropdown") as HTMLElement);
  }

  it("hides the youth leader search without may_see_qualities", async () => {
    useMe({ permissions: ["equipment.manage_lending"] });
    const dropdown = await teilnehmendeLinks();
    expect(dropdown.getByRole("link", { name: "Warteliste" })).toBeInTheDocument();
    expect(
      dropdown.queryByRole("link", { name: "Jugendleiter*innen suchen" }),
    ).not.toBeInTheDocument();
  });

  it("links the youth leader search with may_see_qualities", async () => {
    useMe({ permissions: ["equipment.manage_lending", "members.may_see_qualities"] });
    const dropdown = await teilnehmendeLinks();
    expect(dropdown.getByRole("link", { name: "Jugendleiter*innen suchen" })).toHaveAttribute(
      "href",
      "/kompass/youth-leader-search",
    );
  });
});

describe("SiteHeader — Kommunikation", () => {
  async function kommunikationLinks() {
    const { user } = renderWithApp(<SiteHeader variant="app" />, { route: "/kompass" });
    // Wait for /api/members/me, so the gated entries are decided.
    await user.click(screen.getByRole("button", { name: /Material/ }));
    await screen.findByRole("link", { name: "Ausgabe" });
    await user.click(screen.getByRole("button", { name: /Kommunikation/ }));
    return within(document.querySelector(".nav-dropdown") as HTMLElement);
  }

  it("hides the delivery pages without their permissions", async () => {
    useMe({ permissions: ["equipment.manage_lending"] });
    const dropdown = await kommunikationLinks();
    expect(dropdown.getByRole("link", { name: "Nachrichten" })).toBeInTheDocument();
    expect(dropdown.queryByRole("link", { name: "Zustellstatus" })).not.toBeInTheDocument();
    expect(dropdown.queryByRole("link", { name: "Zustellprotokoll" })).not.toBeInTheDocument();
  });

  it("links each delivery page with its view or change permission", async () => {
    useMe({
      permissions: [
        "equipment.manage_lending",
        "mailer.change_maildeliverystate",
        "mailer.view_deliveryattempt",
      ],
    });
    const dropdown = await kommunikationLinks();
    expect(dropdown.getByRole("link", { name: "Zustellstatus" })).toHaveAttribute(
      "href",
      "/kompass/mailer/delivery-states",
    );
    expect(dropdown.getByRole("link", { name: "Zustellprotokoll" })).toHaveAttribute(
      "href",
      "/kompass/mailer/delivery-attempts",
    );
  });
});

describe("SiteHeader — Aktivitäten", () => {
  async function aktivitaetenLinks() {
    const { user } = renderWithApp(<SiteHeader variant="app" />, { route: "/kompass" });
    // Wait for /api/members/me, so the gated entries are decided.
    await user.click(screen.getByRole("button", { name: /Material/ }));
    await screen.findByRole("link", { name: "Ausgabe" });
    await user.click(screen.getByRole("button", { name: /Aktivitäten/ }));
    return within(document.querySelector(".nav-dropdown") as HTMLElement);
  }

  it("hides Notizlisten without the capability to list them", async () => {
    useMe({
      permissions: ["equipment.manage_lending", "members.change_membernotelist"],
      capabilities: { ...DEFAULT_ME.capabilities, view_note_lists: false },
    });
    const dropdown = await aktivitaetenLinks();
    expect(dropdown.getByRole("link", { name: "Ausfahrten" })).toBeInTheDocument();
    expect(dropdown.queryByRole("link", { name: "Notizlisten" })).not.toBeInTheDocument();
  });

  it("links Notizlisten with the view permission", async () => {
    useMe({ permissions: ["equipment.manage_lending", "members.view_membernotelist"] });
    const dropdown = await aktivitaetenLinks();
    expect(dropdown.getByRole("link", { name: "Notizlisten" })).toHaveAttribute(
      "href",
      "/kompass/notelists",
    );
  });
});

describe("SiteHeader — mobile drawer", () => {
  it("expands the whole navigation and the account actions", async () => {
    const assigned = captureNavigations();
    const { user } = renderWithApp(<SiteHeader variant="app" />, { route: "/kompass" });
    await user.click(screen.getByRole("button", { name: "Menü" }));

    const drawer = document.querySelector(".topnav-drawer") as HTMLElement;
    const inDrawer = within(drawer);
    expect(inDrawer.getByText("Aktivitäten")).toBeInTheDocument();
    expect(inDrawer.getByRole("link", { name: "Ausfahrten" })).toBeInTheDocument();
    expect(inDrawer.getByRole("link", { name: "Website" })).toBeInTheDocument();

    await waitFor(() =>
      expect(inDrawer.getByRole("link", { name: "Mein Profil" })).toHaveAttribute(
        "href",
        "/kompass/members/7",
      ),
    );
    await user.click(inDrawer.getByRole("button", { name: "Abmelden" }));
    await waitFor(() => expect(assigned).toEqual(["/"]));
    expect(localStorage.getItem("kompass_token")).toBeNull();
  });

  it("locks the page's scrolling while it is open", async () => {
    const DRAWER_OPEN_CLASS = "nav-drawer-open";
    const root = document.documentElement;
    const { user, unmount } = renderWithApp(<SiteHeader variant="app" />, { route: "/kompass" });
    expect(root).not.toHaveClass(DRAWER_OPEN_CLASS);

    const toggle = screen.getByRole("button", { name: "Menü" });
    await user.click(toggle);
    expect(root).toHaveClass(DRAWER_OPEN_CLASS);
    await user.click(toggle);
    expect(root).not.toHaveClass(DRAWER_OPEN_CLASS);

    // Following a link closes the drawer and releases the lock with it.
    await user.click(toggle);
    const drawer = document.querySelector(".topnav-drawer") as HTMLElement;
    await user.click(within(drawer).getByRole("link", { name: "Ausfahrten" }));
    expect(document.querySelector(".topnav-drawer")).toBeNull();
    expect(root).not.toHaveClass(DRAWER_OPEN_CLASS);

    // Escape closes it like the other menus.
    await user.click(toggle);
    await user.keyboard("{Escape}");
    expect(document.querySelector(".topnav-drawer")).toBeNull();
    expect(root).not.toHaveClass(DRAWER_OPEN_CLASS);

    // Leaving the page with the drawer open must not leave the lock behind.
    await user.click(toggle);
    expect(root).toHaveClass(DRAWER_OPEN_CLASS);
    unmount();
    expect(root).not.toHaveClass(DRAWER_OPEN_CLASS);
  });

  it("offers only a login link to a signed-out visitor", async () => {
    navReturns();
    const { user } = renderWithApp(<SiteHeader variant="public" />, {
      route: "/",
      authenticated: false,
    });
    await user.click(screen.getByRole("button", { name: "Menü" }));

    const inDrawer = within(document.querySelector(".topnav-drawer") as HTMLElement);
    // A section link rendered as a leaf, not a group.
    expect(inDrawer.getByRole("link", { name: "Impressum" })).toBeInTheDocument();
    expect(inDrawer.getByRole("link", { name: "Anmelden" })).toBeInTheDocument();
    expect(inDrawer.queryByRole("button", { name: "Abmelden" })).not.toBeInTheDocument();
  });
});

describe("SiteHeader — entries the API would refuse", () => {
  it("hides the pages a youth leader without permissions cannot open", async () => {
    useMe({ permissions: ["equipment.manage_lending"], capabilities: NO_CAPABILITIES });
    const { user } = renderWithApp(<SiteHeader variant="app" />, { route: "/kompass" });
    await user.click(screen.getByRole("button", { name: /Material/ }));
    await screen.findByRole("link", { name: "Ausgabe" });
    // Every Website entry needs a startpage view permission: the area goes.
    expect(screen.queryByRole("button", { name: /Website/ })).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /Aktivitäten/ }));
    let dropdown = within(document.querySelector(".nav-dropdown") as HTMLElement);
    expect(dropdown.getByRole("link", { name: "Ausfahrten" })).toBeInTheDocument();
    for (const label of ["Klettertreffs", "Notizlisten", "Kategorien"]) {
      expect(dropdown.queryByRole("link", { name: label })).not.toBeInTheDocument();
    }
    await user.click(screen.getByRole("button", { name: /Finanzen/ }));
    dropdown = within(document.querySelector(".nav-dropdown") as HTMLElement);
    expect(dropdown.getByRole("link", { name: "Abrechnungen" })).toBeInTheDocument();
    for (const label of ["Buchungen", "Konten"]) {
      expect(dropdown.queryByRole("link", { name: label })).not.toBeInTheDocument();
    }
    await user.click(screen.getByRole("button", { name: /Kommunikation/ }));
    dropdown = within(document.querySelector(".nav-dropdown") as HTMLElement);
    expect(dropdown.queryByRole("link", { name: "E-Mail-Adressen" })).not.toBeInTheDocument();
    // Termine and Feedback are gone, the account entries too: no Verwaltung.
    expect(screen.queryByRole("button", { name: /Verwaltung/ })).not.toBeInTheDocument();
  });
});

describe("loading the workspace", () => {
  it("shows the loading state inside the workspace frame", async () => {
    // taxis #682: while the workspace's code loaded, "Lädt…" sat alone in the
    // top-left corner of a blank page and the chrome jumped in after it.
    renderWithApp(<AppRoutes />, { route: "/kompass" });
    const status = screen.getByRole("status");
    expect(status).toHaveTextContent("Lädt…");
    expect(status.closest("main.site-main")).not.toBeNull();
    expect(document.querySelectorAll("header.topbar")).toHaveLength(1);

    // The workspace then takes over the same frame.
    expect(await screen.findByRole("heading", { name: /Willkommen/ })).toBeInTheDocument();
    expect(document.querySelectorAll("header.topbar")).toHaveLength(1);
  });
});
