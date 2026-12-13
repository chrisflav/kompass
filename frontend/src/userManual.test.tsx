// The user manual (docs/source/user_manual, served under /static/docs/ and
// linked from the dashboard) describes the screens of this app. These checks
// keep it from drifting back to pages and menus that do not exist: every link
// into the app has to resolve to a route, every "*Area* > *Item*" names an
// entry of the navigation, and nothing points at the removed Django admin.
import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { createRoutesFromElements, matchRoutes, Route } from "react-router-dom";
import { describe, expect, it } from "vitest";

import { ADMIN_NAV } from "./components/SiteHeader";
import { activitiesRoutes } from "./features/activities/routes";
import { adminRoutes } from "./features/admin/routes";
import { auditRoutes } from "./features/audit/routes";
import { cmsRoutes } from "./features/cms/routes";
import { eventsRoutes } from "./features/events/routes";
import { financeRoutes } from "./features/finance/routes";
import { mailerRoutes } from "./features/mailer/routes";
import { materialRoutes } from "./features/material/routes";
import { membersRoutes } from "./features/members/routes";
import { notifyRoutes } from "./features/notify/routes";
import { publicFlowRoutes, publicSiteRoutes } from "./features/public/routes";

const MANUAL_DIR = join(__dirname, "../../docs/source/user_manual");

const pages = readdirSync(MANUAL_DIR)
  .filter((name) => name.endsWith(".rst"))
  .map((name) => ({ name, text: readFileSync(join(MANUAL_DIR, name), "utf8") }));

// The same tree as AppRoutes/KompassRoutes, without the legacy redirects: those
// catch any path (":section") and would let a dead link pass.
const routes = createRoutesFromElements(
  <>
    <Route path="/kompass">
      <Route index />
      {membersRoutes}
      {activitiesRoutes}
      {financeRoutes}
      {mailerRoutes}
      {materialRoutes}
      {eventsRoutes}
      {cmsRoutes}
      {adminRoutes}
      {auditRoutes}
      {notifyRoutes}
    </Route>
    {publicFlowRoutes}
    <Route path="/">{publicSiteRoutes}</Route>
  </>,
);

/** Root-relative link targets: `.. _Name: /path` and `` `Text </path>`__ ``. */
function appLinks(text: string): string[] {
  const targets = [...text.matchAll(/^\.\. _[^:]+: (\/\S*)$/gm)].map((m) => m[1]);
  const inline = [...text.matchAll(/<(\/[^>\s]*)>`_{1,2}/g)].map((m) => m[1]);
  return [...targets, ...inline];
}

/** "*Area* > *Item*" (or with `Item`_ links, or "quoted") menu paths. */
function menuPaths(text: string): [string, string][] {
  const flat = text.replace(/\s+/g, " ");
  const part = String.raw`(?:\*((?:\\\*|[^*])+)\*|"([^"]+)"|\`([^\`<]+?)\`_)`;
  return [...flat.matchAll(new RegExp(`${part} > ${part}`, "g"))].map((m) => [
    (m[1] ?? m[2] ?? m[3]).replace(/\\/g, ""),
    (m[4] ?? m[5] ?? m[6]).replace(/\\/g, ""),
  ]);
}

describe("user manual", () => {
  it("is found", () => {
    // The dashboard's "Dokumentation" link opens getstarted.html.
    expect(pages.map((p) => p.name)).toContain("getstarted.rst");
  });

  it("links only to pages of the app", () => {
    const links = pages.flatMap((p) => appLinks(p.text).map((link) => `${p.name}: ${link}`));
    expect(links.length).toBeGreaterThan(10);
    const dead = links.filter((entry) => {
      const path = entry.slice(entry.indexOf(": ") + 2);
      const match = matchRoutes(routes, path);
      return !match || match[match.length - 1].route.path === "*";
    });
    expect(dead).toEqual([]);
  });

  it("names menu entries the navigation has", () => {
    const areas = new Map(ADMIN_NAV.map((area) => [area.label, area.items.map((i) => i.label)]));
    const paths = pages.flatMap((p) => menuPaths(p.text).map((path) => ({ page: p.name, path })));
    // Only paths starting at a navigation area; "*Aktionen* > *Bestätigen*" is a page menu.
    const navigation = paths.filter(({ path }) => areas.has(path[0]));
    expect(navigation.length).toBeGreaterThan(10);
    const missing = navigation
      .filter(({ path: [area, item] }) => !areas.get(area)!.includes(item))
      .map(({ page, path }) => `${page}: ${path.join(" > ")}`);
    expect(missing).toEqual([]);
  });

  it("does not describe the removed Django admin", () => {
    const stale = /\/admin\b|\/jet\b|\/de\/kompass|django|\bjet\b|\.\. (image|figure)::/i;
    const hits = pages.flatMap((p) =>
      p.text
        .split("\n")
        .map((line, i) => ({ line, at: `${p.name}:${i + 1}` }))
        .filter(({ line }) => stale.test(line))
        .map(({ at, line }) => `${at}: ${line.trim()}`),
    );
    expect(hits).toEqual([]);
  });
});
