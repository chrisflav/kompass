import { waitFor } from "@testing-library/react";
import { Route, Routes } from "react-router-dom";
import { describe, expect, it } from "vitest";

import { currentUrl, renderWithApp } from "../../test/utils";
import { ADMIN_MODEL_TARGETS, adminTarget, legacyAdminRoutes } from "./legacyAdminRoutes";

/**
 * Links into the old Django admin are still around (bookmarks, mails to youth
 * leaders), so each admin page has to lead to its page in the SPA.
 */

// admin `<app>/<model>` → [SPA list page, SPA page of object 7]
const MAPPING: [string, string, string][] = [
  ["members/member", "/kompass/members", "/kompass/members/7"],
  ["members/memberunconfirmedproxy", "/kompass/registrations", "/kompass/registrations/7"],
  ["members/memberwaitinglist", "/kompass/waiters", "/kompass/waiters/7"],
  ["members/group", "/kompass/groups", "/kompass/groups/7"],
  ["members/freizeit", "/kompass/excursions", "/kompass/excursions/7"],
  ["members/membernotelist", "/kompass/notelists", "/kompass/notelists/7"],
  ["members/klettertreff", "/kompass/klettertreff", "/kompass/klettertreff/7"],
  ["members/activitycategory", "/kompass/categories", "/kompass/categories/activity/7"],
  ["members/trainingcategory", "/kompass/categories", "/kompass/categories/training/7"],
  ["members/membertraining", "/kompass/trainings", "/kompass/trainings/7"],
  ["finance/statement", "/kompass/finance/statements", "/kompass/finance/statements/7"],
  [
    "finance/statementunsubmitted",
    "/kompass/finance/statements",
    "/kompass/finance/statements/7",
  ],
  ["finance/statementsubmitted", "/kompass/finance/statements", "/kompass/finance/statements/7"],
  ["finance/statementconfirmed", "/kompass/finance/statements", "/kompass/finance/statements/7"],
  ["finance/bill", "/kompass/finance/bills", "/kompass/finance/bills/7"],
  ["finance/transaction", "/kompass/finance/transactions", "/kompass/finance/transactions/7"],
  ["finance/ledger", "/kompass/finance/ledgers", "/kompass/finance/ledgers/7"],
  ["finance/roleassignment", "/kompass/finance/roles", "/kompass/finance/roles/7"],
  ["finance/ruleset", "/kompass/finance/rulesets", "/kompass/finance/rulesets/7"],
  ["mailer/message", "/kompass/mailer/messages", "/kompass/mailer/messages/7"],
  ["mailer/emailaddress", "/kompass/mailer/addresses", "/kompass/mailer/addresses/7"],
  ["mailer/maildeliverystate", "/kompass/mailer/delivery-states", "/kompass/mailer/delivery-states"],
  [
    "mailer/deliveryattempt",
    "/kompass/mailer/delivery-attempts",
    "/kompass/mailer/delivery-attempts",
  ],
  ["startpage/post", "/kompass/cms/posts", "/kompass/cms/posts/7"],
  ["startpage/section", "/kompass/cms/sections", "/kompass/cms/sections/7"],
  ["startpage/faq", "/kompass/cms/faqs", "/kompass/cms/faqs/7"],
  ["startpage/link", "/kompass/cms/links", "/kompass/cms/links/7"],
  ["ludwigsburgalpin/termin", "/kompass/events", "/kompass/events/7"],
  ["logindata/logindatum", "/kompass/users", "/kompass/users/7"],
  ["logindata/authgroup", "/kompass/permission-groups", "/kompass/permission-groups/7"],
  [
    "logindata/registrationpassword",
    "/kompass/registration-passwords",
    "/kompass/registration-passwords",
  ],
  ["material/materialpart", "/kompass/material", "/kompass/material"],
  ["material/materialcategory", "/kompass/material", "/kompass/material"],
];

/** The app's own shape: the redirects next to the `/kompass/*` workspace, which
 *  they have to outrank. */
function renderAt(route: string) {
  renderWithApp(
    <Routes>
      <Route path="/kompass/*" element={<p>Kompass</p>} />
      {legacyAdminRoutes}
      <Route path="*" element={<p>Nicht gefunden</p>} />
    </Routes>,
    { route, authenticated: false },
  );
}

async function expectUrl(url: string) {
  await waitFor(() => expect(currentUrl()).toBe(url));
}

describe("adminTarget", () => {
  it("covers every mapped admin model", () => {
    expect(Object.keys(ADMIN_MODEL_TARGETS).sort()).toEqual(MAPPING.map(([m]) => m).sort());
  });

  it.each(MAPPING)("%s: the changelist leads to %s", (model, list) => {
    expect(adminTarget(model)).toBe(list);
  });

  it.each(MAPPING)("%s: an object's page leads to %s", (model, _list, detail) => {
    expect(adminTarget(model, "7")).toBe(detail);
  });

  it("sends an unknown model to the start page", () => {
    expect(adminTarget("django_celery_beat/periodictask", "7")).toBe("/kompass");
  });
});

describe("legacy admin URL redirects", () => {
  it.each(MAPPING)("/de/kompass/%s/7/change/ leads to the object", async (model, _l, detail) => {
    renderAt(`/de/kompass/${model}/7/change/`);
    await expectUrl(detail);
  });

  it.each(MAPPING)("/de/kompass%s/7/change/ (as mailed) leads there too", async (model, _l, detail) => {
    renderAt(`/de/kompass${model}/7/change/`);
    await expectUrl(detail);
  });

  it.each(MAPPING)("/kompass/%s/ leads to the list %s", async (model, list) => {
    renderAt(`/kompass/${model}/`);
    await expectUrl(list);
  });

  it.each([
    ["/kompass/members/freizeit/7/change/", "/kompass/excursions/7"],
    ["/kompass/members/freizeit/7/", "/kompass/excursions/7"],
    ["/de/kompass/members/freizeit/add/", "/kompass/excursions"],
    ["/de/kompass/members/freizeit/?has_participant=3", "/kompass/excursions"],
    ["/kompass/django_celery_beat/periodictask/7/change/", "/kompass"],
    ["/de/kompass/oauth2_provider/application/7/change/", "/kompass"],
    ["/de/kompass/", "/kompass"],
    ["/de/kompass/members/", "/kompass"],
    ["/admin", "/kompass"],
    ["/admin/members/member/", "/kompass"],
    ["/de/admin/", "/kompass"],
    ["/jet/", "/kompass"],
    ["/de/jet/add_bookmark/", "/kompass"],
  ])("%s leads to %s", async (from, to) => {
    renderAt(from);
    await expectUrl(to);
  });

  it.each([
    "/kompass/members/7",
    "/kompass/excursions/7",
    "/kompass/finance/statements/7/edit",
    "/kompass/material/12",
  ])("leaves the SPA's own page %s alone", async (path) => {
    renderAt(path);
    await expectUrl(path);
  });
});
