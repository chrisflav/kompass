import { screen } from "@testing-library/react";
import { describe, it } from "vitest";
import { api, http, HttpResponse, server, useMe } from "../../test/server";
import { renderRoute } from "../../test/utils";

describe("debug", () => {
  it("debug mayAdd", async () => {
    useMe({ permissions: ["finance.process_statementsubmitted"] });
    const s = {
      id: 1, title: "x", status_display:"Eingereicht", submitted: true, confirmed:false,
      is_valid: true, validity: 0, validity_display: "Gültig", transaction_issues: [],
      excursion: null, created_by: null, submitted_by: null, confirmed_by: null,
      subsidy_to: null, ljp_to: null, allowance_to: [], night_cost: 0, bills: [],
      transfers: [], total: 0, total_bills: 0, total_bills_theoretic: 0, total_bills_not_covered: 0,
      total_theoretic:0, total_allowance:0, allowance_per_yl:0, allowances_paid:0, total_subsidies:0,
      subsidies_paid:0, total_transportation:0, transportation_per_yl:0, total_nights:0, nights_per_yl:0,
      real_night_cost:0, euro_per_km:0.3, total_per_yl:0, total_staff:0, total_staff_paid:0,
      theoretical_total_staff:0, real_staff_count:0, total_org_fee:0, total_org_fee_theoretical:0,
      paid_ljp_contributions:0, short_description:"x", explanation:"", status:1, submitted_date:null, confirmed_date:null,
    };
    server.use(
      http.get(api("/api/finance/statements/1"), () => HttpResponse.json(s)),
      http.get(api("/api/finance/statements/1/transactions"), () => HttpResponse.json([{ id: 20, amount: 42.5, confirmed: false, confirmed_date: null, confirmed_by: null, statement_id: 1, member: { id: 9, name: "Mila Nowak" }, ledger: { id: 1, name: "Jugendetat" }, code: "x", iban: "DE1", iban_valid: true, reference: "ref" }])),
      http.get(api("/api/finance/ledgers/"), () => HttpResponse.json([])),
      http.get(api("/api/members/"), () => HttpResponse.json([])),
    );
    renderRoute("/kompass/finance/statements/1/review?stage=bookings");
    await screen.findByText("ref");
    const fs = await import("node:fs");
    fs.writeFileSync("/tmp/dom.html", document.body.innerHTML);
  });
});
