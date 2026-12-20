import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import {
  api,
  denying,
  djangoValidation,
  http,
  HttpResponse,
  multipartFields,
  multipartFilenames,
  NO_CAPABILITIES,
  server,
  useMe,
} from "../../test/server";
import { renderRoute, sortByEveryColumn } from "../../test/utils";

const dropdown = () => within(document.querySelector(".ms-dropdown") as HTMLElement);

const BRIEFS = [
  {
    id: 1,
    title: "F26-01 Skifreizeit",
    status_display: "Entwurf",
    submitted: false,
    confirmed: false,
    excursion_id: 3,
    created_by: { id: 7, name: "Hannah Beckers" },
    total: 240.5,
    total_pretty: "240,50 €",
    short_description: "Skifreizeit",
    status: 0,
    submitted_date: null,
    confirmed_date: null,
  },
  {
    id: 2,
    title: "F26-02 Materialkauf",
    status_display: "Eingereicht",
    submitted: true,
    confirmed: false,
    excursion_id: null,
    created_by: { id: 8, name: "Tobias Werner" },
    total: 89,
    total_pretty: "89,00 €",
    short_description: "Materialkauf",
    status: 1,
    submitted_date: "2026-05-02",
    confirmed_date: null,
  },
];

const LEDGERS = [
  { id: 1, name: "Jugendetat" },
  { id: 2, name: "Sektionskonto" },
];

const ENUMS = {
  status: [
    { value: 0, label: "Entwurf" },
    { value: 1, label: "Eingereicht" },
    { value: 2, label: "Bezahlt" },
  ],
};

/** A full StatementOut; `overrides` moves it through the workflow. */
function statement(overrides: Record<string, unknown> = {}) {
  return {
    id: 1,
    title: "F26-01 Skifreizeit",
    status_display: "Entwurf",
    submitted: false,
    confirmed: false,
    is_valid: true,
    validity: 0,
    validity_display: "Gültig",
    transaction_issues: [],
    excursion: { id: 3, code: "F26-01", name: "Skifreizeit" },
    created_by: { id: 7, name: "Hannah Beckers" },
    submitted_by: null,
    confirmed_by: null,
    subsidy_to: null,
    ljp_to: null,
    allowance_to: [],
    night_cost: 11,
    bills: [],
    // The payout as the engine resolved it. Every money figure below is a
    // summary of these, and the flow's preview reads them rather than
    // re-deriving a breakdown from the named totals.
    transfers: [],
    total: 240.5,
    total_bills: 240.5,
    total_bills_theoretic: 240.5,
    total_bills_not_covered: 0,
    total_theoretic: 240.5,
    total_allowance: 0,
    allowance_per_yl: 0,
    allowances_paid: 0,
    total_subsidies: 0,
    subsidies_paid: 0,
    total_transportation: 0,
    transportation_per_yl: 0,
    total_nights: 0,
    nights_per_yl: 0,
    real_night_cost: 0,
    euro_per_km: 0.3,
    total_per_yl: 0,
    total_staff: 0,
    total_staff_paid: 0,
    theoretical_total_staff: 0,
    real_staff_count: 0,
    total_org_fee: 0,
    total_org_fee_theoretical: 0,
    paid_ljp_contributions: 0,
    short_description: "Skifreizeit",
    explanation: "",
    status: 0,
    submitted_date: null,
    confirmed_date: null,
    ...overrides,
  };
}

const LEADERS = [
  { id: 7, name: "Hannah Beckers" },
  { id: 9, name: "Mila Nowak" },
];

/** One declaration, with the fields `/form` always sends. */
function declaration(overrides: Record<string, unknown>) {
  return { required: false, help: "", max: null, options: [], ...overrides };
}

/**
 * The form the section's rules ask for, and what stands in the way.
 *
 * The flow's reimbursement step renders whatever `/form` declares and its last
 * leg prints whatever `/preflight` finds — neither is a list of fields or a
 * list of checks written in the client any more, so both are stubbed.
 */
const FORM = {
  statement_id: 1,
  inputs: [
    declaration({
      key: "night_cost",
      label: "Preis pro Übernachtung",
      type: "money",
      help: "Was eine Übernachtung pro Jugendleiter*in gekostet hat.",
    }),
    declaration({
      key: "allowance_to",
      label: "Aufwandsentschädigung an",
      type: "member_set",
      options: LEADERS,
      max: 2,
    }),
    declaration({
      key: "subsidy_to",
      label: "Fahrt- und Übernachtungszuschuss an",
      type: "member",
      options: LEADERS,
    }),
  ],
  answers: { night_cost: "11.00", allowance_to: [], subsidy_to: null },
};

const PREFLIGHT = {
  statement_id: 1,
  ok: true,
  checks: [{ ok: true, message: "Jeder Beleg hat ein Bild." }],
  failing: [],
  errors: [],
};

/** Everything the detail page and its inlines fetch. */
function detailReturns(data: Record<string, unknown> = {}) {
  const s = statement(data);
  server.use(
    http.get(api("/api/finance/statements/1"), () => HttpResponse.json(s)),
    http.get(api("/api/finance/statements/1/transactions"), () => HttpResponse.json([])),
    http.get(api("/api/finance/statements/1/form"), () => HttpResponse.json(FORM)),
    http.get(api("/api/finance/statements/1/preflight"), () => HttpResponse.json(PREFLIGHT)),
    http.get(api("/api/members/"), () => HttpResponse.json(LEADERS)),
    http.get(api("/api/finance/ledgers/"), () => HttpResponse.json(LEDGERS)),
  );
  return s;
}

/** A transfer the engine resolved, as `StatementOut.transfers` carries it. */
function transfer(overrides: Record<string, unknown> = {}) {
  return {
    source: { kind: "section", member: null },
    destination: { kind: "member", member: LEADERS[0] },
    amount: 80,
    category: "allowance",
    rule_id: "allowance",
    label: "Aufwandsentschädigung",
    explanation: "2 × 40,00 €",
    reference: "",
    ...overrides,
  };
}

const EXCURSION_DETAIL = {
  id: 3,
  code: "F26-01",
  name: "Skifreizeit",
  duration: 3,
  night_count: 2,
  tour_approach_str: "PKW",
  kilometers_traveled: 120,
  staff_count: 2,
  participant_count: 8,
  jugendleiter: [
    { id: 7, name: "Hannah Beckers" },
    { id: 9, name: "Mila Nowak" },
  ],
};

/** Everything the submission flow fetches for its excursion branch. */
function flowReturns(excursions: Record<string, unknown>[] = [{ id: 3, code: "F26-01", name: "Skifreizeit" }]) {
  server.use(
    http.get(api("/api/members/excursions"), () => HttpResponse.json(excursions)),
    http.get(api("/api/members/excursions/3"), () => HttpResponse.json(EXCURSION_DETAIL)),
    http.get(api("/api/members/"), () =>
      HttpResponse.json([
        { id: 7, name: "Hannah Beckers" },
        { id: 9, name: "Mila Nowak" },
      ]),
    ),
  );
}

function listReturns() {
  server.use(
    http.get(api("/api/finance/statements"), () => HttpResponse.json(BRIEFS)),
    http.get(api("/api/finance/enums"), () => HttpResponse.json(ENUMS)),
  );
}

describe("statements list", () => {
  it("shows both statements with their status", async () => {
    listReturns();
    renderRoute("/kompass/finance/statements");

    expect(await screen.findByText("F26-01 Skifreizeit")).toBeInTheDocument();
    expect(screen.getByText("F26-02 Materialkauf")).toBeInTheDocument();
    expect(screen.getByText("Entwurf")).toBeInTheDocument();
    expect(screen.getByText("Eingereicht")).toBeInTheDocument();
    expect(screen.getByText("240,50 €")).toBeInTheDocument();
  });

  it("filters by the status enum fetched from the backend", async () => {
    listReturns();
    const { user } = renderRoute("/kompass/finance/statements");
    await screen.findByText("F26-01 Skifreizeit");

    // The status filter is a custom combobox, not a native <select>.
    await user.click(screen.getByRole("button", { name: /Status:/ }));
    const dropdown = document.querySelector(".ms-dropdown") as HTMLElement;
    await user.click(within(dropdown).getByRole("button", { name: "Eingereicht" }));

    await waitFor(() =>
      expect(screen.queryByText("F26-01 Skifreizeit")).not.toBeInTheDocument(),
    );
    expect(screen.getByText("F26-02 Materialkauf")).toBeInTheDocument();
    // The header keeps naming the unfiltered total, so nobody thinks rows vanished.
    expect(screen.getByText("1 / 2")).toBeInTheDocument();
  });

  it("hides the create button without the capability to create a statement", async () => {
    useMe({ capabilities: NO_CAPABILITIES });
    listReturns();
    renderRoute("/kompass/finance/statements");
    await screen.findByText("F26-01 Skifreizeit");
    expect(screen.queryByRole("button", { name: "Neue Abrechnung" })).not.toBeInTheDocument();
  });
});

describe("statements list — remaining paths", () => {
  it("searches by title and short description", async () => {
    listReturns();
    const { user } = renderRoute("/kompass/finance/statements");
    await screen.findByText("F26-01 Skifreizeit");
    await user.type(screen.getByPlaceholderText("Suchen…"), "material");
    await waitFor(() =>
      expect(screen.queryByText("F26-01 Skifreizeit")).not.toBeInTheDocument(),
    );
  });

  it("sorts by every column in both directions", async () => {
    listReturns();
    const { user } = renderRoute("/kompass/finance/statements");
    await screen.findByText("F26-01 Skifreizeit");
    await sortByEveryColumn(user);
    expect(screen.getAllByRole("row")).toHaveLength(3);
  });

  it("shows an em dash for a statement nobody created", async () => {
    server.use(
      http.get(api("/api/finance/statements"), () =>
        HttpResponse.json([{ ...BRIEFS[0], created_by: null }]),
      ),
      http.get(api("/api/finance/enums"), () => HttpResponse.json(ENUMS)),
    );
    renderRoute("/kompass/finance/statements");
    await screen.findByText("F26-01 Skifreizeit");
    expect(screen.getAllByText("—").length).toBeGreaterThan(0);
  });

  it("opens a statement from its row", async () => {
    listReturns();
    detailReturns();
    const { user } = renderRoute("/kompass/finance/statements");

    await user.click(await screen.findByText("F26-01 Skifreizeit"));
    expect(await screen.findByRole("button", { name: "Weiter bearbeiten" })).toBeInTheDocument();
  });

  it("starts a new statement in the submission flow rather than a dialog", async () => {
    listReturns();
    flowReturns();
    const { user } = renderRoute("/kompass/finance/statements");

    await user.click(await screen.findByRole("button", { name: "Neue Abrechnung" }));
    expect(
      await screen.findByRole("heading", { name: "Wofür ist diese Abrechnung?" }),
    ).toBeInTheDocument();
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("copes with an API that sends null for the optional fields", async () => {
    detailReturns({
      short_description: null,
      explanation: null,
      night_cost: null,
      created_by: null,
      submitted_by: null,
      confirmed_by: null,
      allowance_to: null,
      excursion: { id: 3, code: "F26-01", name: "" },
    });
    const { user } = renderRoute("/kompass/finance/statements/1");
    // Every missing value renders as an em dash rather than blowing up.
    await screen.findByRole("button", { name: "Weiter bearbeiten" });
    expect(screen.getAllByText("—").length).toBeGreaterThan(0);

    await user.click(screen.getByRole("tab", { name: "Empfänger*innen" }));
    expect(screen.getByText(/Erstattungs-Schritt/)).toBeInTheDocument();
  });

  it("reports a rejected save whose body is not JSON", async () => {
    flowReturns([]);
    detailReturns();
    server.use(
      http.patch(api("/api/finance/statements/1"), () =>
        new HttpResponse("<html>500</html>", { status: 500 }),
      ),
    );
    const { user } = renderRoute("/kompass/finance/statements/1/edit?stage=purpose");
    await user.click(await screen.findByRole("button", { name: "Weiter" }));
    expect(
      await screen.findByText(/Serverfehler — die Aktion konnte nicht ausgeführt werden/),
    ).toBeInTheDocument();
  });

  it("unconfirms a paid statement without a further prompt", async () => {
    detailReturns({
      submitted: true,
      confirmed: true,
      status: 2,
      status_display: "Bezahlt",
    });
    let unconfirmed = false;
    server.use(
      http.post(api("/api/finance/statements/1/unconfirm"), () => {
        unconfirmed = true;
        return HttpResponse.json(statement());
      }),
    );
    const { user } = renderRoute("/kompass/finance/statements/1");
    await user.click(await screen.findByRole("button", { name: "Bestätigung aufheben" }));
    await user.click(
      within(await screen.findByRole("dialog")).getByRole("button", { name: "Bestätigen" }),
    );
    await waitFor(() => expect(unconfirmed).toBe(true));
  });

  it("keeps a paid statement when the unconfirm is cancelled or refused", async () => {
    detailReturns({
      submitted: true,
      confirmed: true,
      status: 2,
      status_display: "Bezahlt",
      allowance_to: [
        { id: 9, name: "Mila Nowak" },
        { id: 8, name: "Tobias Werner" },
      ],
    });
    let calls = 0;
    server.use(
      http.post(api("/api/finance/statements/1/unconfirm"), () => {
        calls += 1;
        return HttpResponse.json({ detail: "Schon ausgezahlt." }, { status: 409 });
      }),
    );
    const { user } = renderRoute("/kompass/finance/statements/1");
    // Everyone receiving the allowance is named.
    expect(await screen.findByText("Mila Nowak, Tobias Werner")).toBeInTheDocument();

    const unconfirm = await screen.findByRole("button", { name: "Bestätigung aufheben" });
    await user.click(unconfirm);
    await user.click(
      within(await screen.findByRole("dialog")).getByRole("button", { name: "Abbrechen" }),
    );
    await user.click(unconfirm);
    await user.click(
      within(await screen.findByRole("dialog")).getByRole("button", { name: "Schließen" }),
    );
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(calls).toBe(0);

    await user.click(unconfirm);
    await user.click(
      within(await screen.findByRole("dialog")).getByRole("button", { name: "Bestätigen" }),
    );
    expect(await screen.findByText("Schon ausgezahlt.")).toBeInTheDocument();
    expect(calls).toBe(1);
    // The prompt stays open for another try.
    expect(screen.getByRole("dialog")).toBeInTheDocument();
  });

  it("offers neither unconfirm nor the summary without managing confirmed statements", async () => {
    detailReturns({
      submitted: true,
      confirmed: true,
      status: 2,
      status_display: "Bezahlt",
      permissions: denying("unconfirm", "summary"),
    });
    renderRoute("/kompass/finance/statements/1");
    await screen.findAllByText("Bezahlt");
    expect(screen.queryByRole("button", { name: "Bestätigung aufheben" })).not.toBeInTheDocument();
    expect(screen.queryByText("Zusammenfassung (PDF)")).not.toBeInTheDocument();
  });
});

describe("submission flow — Anlass", () => {
  it("creates the draft and continues into the Belege step", async () => {
    flowReturns();
    let body: Record<string, unknown> | null = null;
    server.use(
      http.post(api("/api/finance/statements"), async ({ request }) => {
        body = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json(statement());
      }),
    );
    detailReturns();

    const { user } = renderRoute("/kompass/finance/statements/new");
    await user.click(await screen.findByRole("radio", { name: /Sonstige Ausgabe/ }));
    await user.type(screen.getByLabelText(/Kurzbeschreibung/), "Skifreizeit");
    await user.click(screen.getByRole("button", { name: "Weiter" }));

    await waitFor(() => expect(body).not.toBeNull());
    // What the statement is for, and nothing a section's rules might not ask
    // about: `night_cost` used to be here because it used to be a column.
    expect(body).toEqual({
      short_description: "Skifreizeit",
      explanation: "",
      excursion_id: null,
    });
    expect(await screen.findByRole("heading", { name: "Belege" })).toBeInTheDocument();
  });

  it("sends the chosen excursion as a number and names the draft after it", async () => {
    flowReturns();
    let body: Record<string, unknown> | null = null;
    server.use(
      http.post(api("/api/finance/statements"), async ({ request }) => {
        body = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json(statement());
      }),
    );
    detailReturns();

    const { user } = renderRoute("/kompass/finance/statements/new");
    await user.click(await screen.findByRole("button", { name: "Fahrt" }));
    await user.click(dropdown().getByRole("button", { name: "F26-01 Skifreizeit" }));
    await user.click(screen.getByRole("button", { name: "Weiter" }));

    await waitFor(() => expect(body).not.toBeNull());
    expect(body).toMatchObject({ excursion_id: 3, short_description: "Skifreizeit" });
  });

  it("states the trip facts the payout is derived from", async () => {
    flowReturns();
    const { user } = renderRoute("/kompass/finance/statements/new");
    await user.click(await screen.findByRole("button", { name: "Fahrt" }));
    await user.click(dropdown().getByRole("button", { name: "F26-01 Skifreizeit" }));

    const readout = (await screen.findByText("Übernachtungen")).closest(".readout") as HTMLElement;
    expect(within(readout).getByText("PKW")).toBeInTheDocument();
    expect(within(readout).getByText("120")).toBeInTheDocument();
  });

  it("shows a server field error on every field of the step", async () => {
    flowReturns([]);
    server.use(
      http.post(api("/api/finance/statements"), () =>
        djangoValidation({
          short_description: ["Die Beschreibung fehlt."],
          explanation: ["Zu lang."],
          excursion: ["Unbekannte Ausfahrt."],
        }),
      ),
    );
    const { user } = renderRoute("/kompass/finance/statements/new");
    await user.type(await screen.findByLabelText(/Kurzbeschreibung/), "x");
    await user.click(screen.getByRole("button", { name: "Weiter" }));

    expect(await screen.findAllByText("Die Beschreibung fehlt.")).not.toHaveLength(0);
    expect(screen.getByText("Zu lang.")).toBeInTheDocument();
    expect(screen.getByText("Unbekannte Ausfahrt.")).toBeInTheDocument();
  });
});

describe("submission flow — Belege", () => {
  it("offers no new receipt without `add_bill`", async () => {
    flowReturns();
    detailReturns({ permissions: denying("add_bill") });
    renderRoute("/kompass/finance/statements/1/edit?stage=receipts");
    await screen.findByRole("heading", { name: "Belege" });
    expect(screen.queryByRole("button", { name: "+ Beleg hinzufügen" })).not.toBeInTheDocument();
  });

  it("adds a receipt as multipart and totals what is claimed", async () => {
    flowReturns();
    detailReturns({
      bills: [
        {
          id: 12,
          short_description: "Hütte",
          explanation: "",
          amount: 180,
          costs_covered: false,
          refunded: false,
          statement_id: 1,
          paid_by: { id: 7, name: "Hannah Beckers" },
          has_proof: true,
          proof_url: "/media/bill_images/huette.jpg",
        },
      ],
    });
    let fields: Record<string, string> | null = null;
    server.use(
      http.post(api("/api/finance/bills"), async ({ request }) => {
        fields = await multipartFields(request);
        return HttpResponse.json({ id: 13 });
      }),
    );

    const { user } = renderRoute("/kompass/finance/statements/1/edit?stage=receipts");
    const row = (await screen.findByText("Hütte")).closest(".beleg") as HTMLElement;
    expect(within(row).getByText("ausgelegt von Hannah Beckers")).toBeInTheDocument();
    expect(within(row).getByText("180,00 €")).toBeInTheDocument();
    // A stored scan is openable, not merely announced.
    expect(within(row).getByRole("link", { name: "Beleg ansehen" })).toHaveAttribute(
      "href",
      expect.stringContaining("/media/bill_images/huette.jpg"),
    );

    await user.click(screen.getByRole("button", { name: "+ Beleg hinzufügen" }));
    await user.type(screen.getByLabelText("Wofür"), "Sprit");
    await user.type(screen.getByLabelText("Betrag"), "60");
    await user.click(screen.getByRole("button", { name: "Beleg hinzufügen" }));

    await waitFor(() => expect(fields).not.toBeNull());
    expect(fields).toMatchObject({
      statement_id: "1",
      short_description: "Sprit",
      amount: "60",
      costs_covered: "false",
    });
  });

  it("edits a receipt in place and replaces its scan", async () => {
    flowReturns();
    detailReturns({ bills: [BILL] });
    let patched: Record<string, unknown> | null = null;
    let uploaded: string | undefined;
    server.use(
      http.patch(api("/api/finance/bills/12"), async ({ request }) => {
        patched = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json(BILL);
      }),
      http.post(api("/api/finance/bills/12/proof"), async ({ request }) => {
        [uploaded] = await multipartFilenames(request);
        return HttpResponse.json(BILL);
      }),
    );
    const { user } = renderRoute("/kompass/finance/statements/1/edit?stage=receipts");
    await user.click(await screen.findByRole("button", { name: "Bearbeiten" }));

    const amount = screen.getByDisplayValue("40");
    await user.clear(amount);
    await user.type(amount, "45");
    await user.upload(
      screen.getByLabelText(/Beleg-Bild/),
      new File(["%PDF"], "neu.pdf", { type: "application/pdf" }),
    );
    await user.click(screen.getByRole("button", { name: "Speichern" }));

    await waitFor(() => expect(patched).not.toBeNull());
    expect(patched).toMatchObject({ amount: 45, paid_by_id: 9 });
    await waitFor(() => expect(uploaded).toBe("neu.pdf"));
  });

  it("removes a receipt once confirmed", async () => {
    flowReturns();
    detailReturns({ bills: [BILL] });
    let deleted = false;
    server.use(
      http.delete(api("/api/finance/bills/12"), () => {
        deleted = true;
        return new HttpResponse(null, { status: 204 });
      }),
    );
    const { user } = renderRoute("/kompass/finance/statements/1/edit?stage=receipts");
    await user.click(await screen.findByRole("button", { name: "Entfernen" }));
    expect(deleted).toBe(false);

    await user.click(
      within(await screen.findByRole("dialog")).getByRole("button", { name: "Entfernen" }),
    );
    await waitFor(() => expect(deleted).toBe(true));
  });

  it("reports a refused receipt without losing what was typed", async () => {
    flowReturns();
    detailReturns();
    server.use(
      http.post(api("/api/finance/bills"), () =>
        HttpResponse.json({ detail: "Der Betrag fehlt." }, { status: 422 }),
      ),
    );
    const { user } = renderRoute("/kompass/finance/statements/1/edit?stage=receipts");
    await user.click(await screen.findByRole("button", { name: "+ Beleg hinzufügen" }));
    await user.type(screen.getByLabelText("Wofür"), "Verpflegung");
    await user.click(screen.getByRole("button", { name: "Beleg hinzufügen" }));

    expect(await screen.findByText("Der Betrag fehlt.")).toBeInTheDocument();
    expect(screen.getByDisplayValue("Verpflegung")).toBeInTheDocument();
  });

  it("flags a receipt without a scan", async () => {
    flowReturns();
    detailReturns({
      bills: [
        {
          id: 12,
          short_description: "Hütte",
          explanation: "",
          amount: 180,
          costs_covered: false,
          refunded: false,
          statement_id: 1,
          paid_by: null,
          has_proof: false,
          proof_url: null,
        },
      ],
    });
    renderRoute("/kompass/finance/statements/1/edit?stage=receipts");
    expect(await screen.findByText("Bild fehlt")).toBeInTheDocument();
    expect(screen.getByText("kein*e Zahler*in eingetragen")).toBeInTheDocument();
  });
});

describe("submission flow — Erstattung", () => {
  /**
   * The picker under the question labelled `label`.
   *
   * `Field` wraps its control in a `<label>`, which swallows the trigger's
   * accessible name — the same reason the review pipeline reaches for
   * `.ss-trigger` directly.
   */
  function pickerFor(label: string) {
    const field = screen.getByText(label).closest(".field") as HTMLElement;
    return field.querySelector(".ss-trigger, .ms-toggle") as HTMLElement;
  }

  /** Open the reimbursement leg with `form` as what the rules ask for. */
  function openForm(form: Record<string, unknown> = {}) {
    flowReturns();
    detailReturns();
    server.use(
      http.get(api("/api/finance/statements/1/form"), () =>
        HttpResponse.json({ ...FORM, ...form }),
      ),
    );
    return renderRoute("/kompass/finance/statements/1/edit?stage=reimbursement");
  }

  it("asks what the rules declare, not four fields of its own", async () => {
    openForm();

    expect(await screen.findByText("Preis pro Übernachtung")).toBeInTheDocument();
    expect(screen.getByText("Aufwandsentschädigung an")).toBeInTheDocument();
    expect(screen.getByText("Fahrt- und Übernachtungszuschuss an")).toBeInTheDocument();
    // The declaration's own help, in the section's language.
    expect(screen.getByText(/Was eine Übernachtung pro Jugendleiter\*in gekostet hat/))
      .toBeInTheDocument();
    // The answer the statement already carries seeds the control.
    expect(screen.getByDisplayValue("11.00")).toBeInTheDocument();
  });

  it("renders every type in the widget vocabulary", async () => {
    // Four of the seven have no section in tree that asks for them, and the
    // renderer is the only thing standing between a declaration and a form.
    openForm({
      inputs: [
        declaration({ key: "nights", label: "Nächte", type: "int", max: 9 }),
        declaration({ key: "catered", label: "Mit Verpflegung", type: "bool" }),
        declaration({ key: "note", label: "Anmerkung", type: "text" }),
        declaration({ key: "pick", label: "Variante", type: "choice" }),
      ],
      answers: { nights: 3, catered: true, note: "eine Zeile", pick: "a" },
    });

    expect(await screen.findByText("Nächte")).toBeInTheDocument();
    expect(screen.getByDisplayValue("3")).toHaveAttribute("max", "9");
    expect(screen.getByRole("checkbox")).toBeChecked();
    expect(screen.getByDisplayValue("eine Zeile")).toBeInTheDocument();
    expect(screen.getByDisplayValue("a")).toBeInTheDocument();
  });

  it("sends a boolean answer at once and a typed one after a pause", async () => {
    const patches: Record<string, unknown>[] = [];
    server.use(
      http.patch(api("/api/finance/statements/1"), async ({ request }) => {
        const body = (await request.json()) as { inputs: Record<string, unknown> };
        patches.push(body.inputs);
        return HttpResponse.json(statement());
      }),
    );
    const { user } = openForm({
      inputs: [
        declaration({ key: "nights", label: "Nächte", type: "int", max: 9 }),
        declaration({ key: "catered", label: "Mit Verpflegung", type: "bool" }),
        declaration({ key: "note", label: "Anmerkung", type: "text" }),
      ],
      answers: { nights: 3, catered: true, note: "eine Zeile" },
    });

    await screen.findByText("Mit Verpflegung");
    // A checkbox is not typed into: it sends the instant it changes.
    await user.click(screen.getByRole("checkbox"));
    await waitFor(() => expect(patches).toHaveLength(1));
    expect(patches[0]).toMatchObject({ catered: false });

    const field = screen.getByDisplayValue("eine Zeile");
    await user.clear(field);
    await user.type(field, "neuer Text");
    // Typing alone must not have gone out yet.
    expect(patches).toHaveLength(1);
    await waitFor(() => expect(patches).toHaveLength(2), { timeout: 2000 });
    expect(patches[1]).toMatchObject({ note: "neuer Text" });
  });

  it("sends an answer under the key the rules declared", async () => {
    let patched: Record<string, unknown> | null = null;
    server.use(
      http.patch(api("/api/finance/statements/1"), async ({ request }) => {
        patched = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json(statement());
      }),
    );
    const { user } = openForm();

    await screen.findByText("Fahrt- und Übernachtungszuschuss an");
    await user.click(pickerFor("Fahrt- und Übernachtungszuschuss an"));
    await user.click(dropdown().getByRole("button", { name: "Mila Nowak" }));

    await waitFor(() => expect(patched).not.toBeNull());
    expect(patched).toEqual({
      inputs: { night_cost: "11.00", allowance_to: [], subsidy_to: 9 },
    });
  });

  it("picks several people for a set-valued answer", async () => {
    let patched: Record<string, unknown> | null = null;
    server.use(
      http.patch(api("/api/finance/statements/1"), async ({ request }) => {
        patched = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json(statement());
      }),
    );
    const { user } = openForm();

    await screen.findByText("Aufwandsentschädigung an");
    await user.click(pickerFor("Aufwandsentschädigung an"));
    await user.click(dropdown().getByRole("button", { name: "Hannah Beckers" }));

    await waitFor(() => expect(patched).not.toBeNull());
    expect((patched as unknown as { inputs: { allowance_to: number[] } }).inputs.allowance_to)
      .toEqual([7]);
  });

  it("waits for a pause before sending a typed answer", async () => {
    let patches = 0;
    server.use(
      http.patch(api("/api/finance/statements/1"), () => {
        patches += 1;
        return HttpResponse.json(statement());
      }),
    );
    const { user } = openForm();

    const field = await screen.findByDisplayValue("11.00");
    await user.clear(field);
    await user.type(field, "27");
    // Four keystrokes, not four requests.
    expect(patches).toBe(0);
    await waitFor(() => expect(patches).toBe(1), { timeout: 2000 });
  });

  it("names the answer a refusal is about", async () => {
    server.use(
      http.patch(api("/api/finance/statements/1"), () =>
        djangoValidation({
          allowance_to: ["Diese Fahrt hat nur 2 anerkannte Jugendleiter*innen."],
        }),
      ),
    );
    const { user } = openForm();

    await screen.findByText("Aufwandsentschädigung an");
    await user.click(pickerFor("Aufwandsentschädigung an"));
    await user.click(dropdown().getByRole("button", { name: "Hannah Beckers" }));

    // Under the question, because the 422 is keyed by the answer it is about —
    // and in a toast, like any refusal.
    const messages = await screen.findAllByText(/nur 2 anerkannte/);
    expect(messages.map((node) => node.className)).toContain("field-error");
  });

  it("sends back only the questions the form still asks", async () => {
    // A ruleset may retire a question once an earlier answer makes it moot, and
    // the API refuses a key the rules do not ask for. Neuter it — send the
    // whole local draft — and this goes red with a 422 on `retired`.
    let patched: Record<string, unknown> | null = null;
    server.use(
      http.patch(api("/api/finance/statements/1"), async ({ request }) => {
        patched = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json(statement());
      }),
    );
    const { user } = openForm({
      answers: { night_cost: "11.00", allowance_to: [], subsidy_to: null, retired: "alt" },
    });

    await screen.findByText("Fahrt- und Übernachtungszuschuss an");
    await user.click(pickerFor("Fahrt- und Übernachtungszuschuss an"));
    await user.click(dropdown().getByRole("button", { name: "Mila Nowak" }));

    await waitFor(() => expect(patched).not.toBeNull());
    expect(patched).toEqual({
      inputs: { night_cost: "11.00", allowance_to: [], subsidy_to: 9 },
    });
  });

  it("says so when the rules ask for nothing", async () => {
    openForm({ inputs: [], answers: {} });
    expect(
      await screen.findByText("Für diese Abrechnung fragen die Regeln nichts ab."),
    ).toBeInTheDocument();
  });

  it("offers nobody when the rules offer nobody", async () => {
    const { user } = openForm({
      inputs: [declaration({ key: "allowance_to", label: "An", type: "member_set" })],
      answers: {},
    });
    await screen.findByText("An");
    await user.click(pickerFor("An"));
    expect(dropdown().getByText("Hier bieten die Regeln niemanden an.")).toBeInTheDocument();
  });

  it("clears a member-valued answer back to nobody", async () => {
    let patched: Record<string, unknown> | null = null;
    server.use(
      http.patch(api("/api/finance/statements/1"), async ({ request }) => {
        patched = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json(statement());
      }),
    );
    const { user } = openForm({ answers: { ...FORM.answers, subsidy_to: 9 } });

    await screen.findByText("Fahrt- und Übernachtungszuschuss an");
    await user.click(pickerFor("Fahrt- und Übernachtungszuschuss an"));
    await user.click(dropdown().getByRole("button", { name: "— niemand —" }));

    await waitFor(() => expect(patched).not.toBeNull());
    expect(patched).toMatchObject({ inputs: { subsidy_to: null } });
  });

  it("renders a blank control for every typed-into type with no answer yet", async () => {
    openForm({
      inputs: [
        declaration({ key: "nights", label: "Nächte", type: "int" }),
        declaration({ key: "note", label: "Anmerkung", type: "text" }),
      ],
      answers: {},
    });
    await screen.findByText("Nächte");
    const nights = screen.getByText("Nächte").closest(".field")!.querySelector("input");
    const note = screen.getByText("Anmerkung").closest(".field")!.querySelector("input");
    expect(nights).toHaveValue(null);
    expect(note).toHaveValue("");
  });
});

describe("submission flow — Abschluss", () => {
  const READY = {
    bills: [
      {
        id: 12,
        short_description: "Hütte",
        explanation: "",
        amount: 180,
        costs_covered: false,
        refunded: false,
        statement_id: 1,
        paid_by: { id: 7, name: "Hannah Beckers" },
        has_proof: true,
        proof_url: "/media/bill_images/huette.jpg",
      },
    ],
  };

  it("asks before submitting and then posts the transition", async () => {
    flowReturns();
    detailReturns(READY);
    let submitted = false;
    server.use(
      http.post(api("/api/finance/statements/1/submit"), () => {
        submitted = true;
        return HttpResponse.json(statement({ submitted: true, status: 1 }));
      }),
    );
    const { user } = renderRoute("/kompass/finance/statements/1/edit?stage=submit");

    // The button is disabled until the preflight has answered, which is the
    // point of asking the rules rather than guessing in the client.
    const button = await screen.findByRole("button", { name: "Einreichen" });
    await waitFor(() => expect(button).toBeEnabled());
    await user.click(button);
    const dialog = within(await screen.findByRole("dialog"));
    expect(submitted).toBe(false);

    await user.click(dialog.getByRole("button", { name: "Einreichen" }));
    await waitFor(() => expect(submitted).toBe(true));
    expect(await screen.findByText("Abrechnung eingereicht.")).toBeInTheDocument();
  });

  it("does not submit when the confirmation is dismissed", async () => {
    flowReturns();
    detailReturns(READY);
    let submitted = false;
    server.use(
      http.post(api("/api/finance/statements/1/submit"), () => {
        submitted = true;
        return HttpResponse.json(statement());
      }),
    );
    const { user } = renderRoute("/kompass/finance/statements/1/edit?stage=submit");
    const button = await screen.findByRole("button", { name: "Einreichen" });
    await waitFor(() => expect(button).toBeEnabled());
    await user.click(button);
    await user.click(
      within(await screen.findByRole("dialog")).getByRole("button", { name: "Abbrechen" }),
    );
    expect(submitted).toBe(false);
  });

  it("reports a refused submission", async () => {
    flowReturns();
    detailReturns(READY);
    server.use(
      http.post(api("/api/finance/statements/1/submit"), () =>
        HttpResponse.json({ detail: "Es fehlen Belege." }, { status: 422 }),
      ),
    );
    const { user } = renderRoute("/kompass/finance/statements/1/edit?stage=submit");
    const button = await screen.findByRole("button", { name: "Einreichen" });
    await waitFor(() => expect(button).toBeEnabled());
    await user.click(button);
    await user.click(
      within(await screen.findByRole("dialog")).getByRole("button", { name: "Einreichen" }),
    );
    expect(await screen.findByText("Es fehlen Belege.")).toBeInTheDocument();
  });

  it("prints the payout the engine resolved, transfer by transfer", async () => {
    flowReturns();
    // `claimedTotal` used to add five named totals up in the client, and
    // `payoutLines` to name four line kinds that only one section's rules have.
    // These are the engine's own answer, and the last one is its balancing
    // transfer — so the list adds up to zero by construction.
    detailReturns({
      ...READY,
      total: 0,
      transfers: [
        transfer({ amount: 180, category: "bill", label: "Beleg Hütte", explanation: "" }),
        transfer({ amount: 80 }),
        transfer({
          destination: { kind: "member", member: LEADERS[1] },
          amount: 60,
          category: "subsidy",
          label: "Fahrt- und Übernachtungszuschuss",
          explanation: "",
        }),
        transfer({
          source: { kind: "participants", member: null },
          destination: { kind: "section", member: null },
          amount: 320,
          category: "participant_contribution",
          label: "Beitrag der Teilnehmenden",
          explanation: "",
        }),
      ],
    });
    renderRoute("/kompass/finance/statements/1/edit?stage=submit");

    await screen.findByRole("heading", { name: "Prüfen und einreichen" });
    const payout = within(document.querySelector(".payout") as HTMLElement);
    expect(payout.getByText("Beleg Hütte")).toBeInTheDocument();
    expect(payout.getByText("Aufwandsentschädigung")).toBeInTheDocument();
    expect(payout.getByText("180,00 €")).toBeInTheDocument();
    expect(payout.getByText("80,00 €")).toBeInTheDocument();
    expect(payout.getByText("60,00 €")).toBeInTheDocument();
    // Who pays whom, from the resolved parties rather than from a field name.
    expect(payout.getByText(/die Sektion → Hannah Beckers · 2 × 40,00 €/)).toBeInTheDocument();
    expect(payout.getByText(/die Teilnehmenden → die Sektion/)).toBeInTheDocument();
    // 180 + 80 + 60 goes to people; the balancing transfer is not theirs — and
    // it comes to the same figure here, which is the books closing.
    const sum = document.querySelector(".payout-sum") as HTMLElement;
    expect(within(sum).getByText("An Personen")).toBeInTheDocument();
    expect(within(sum).getByText("320,00 €")).toBeInTheDocument();
  });

  it("charges a transfer away from a person against what they receive", async () => {
    flowReturns();
    detailReturns({
      ...READY,
      transfers: [
        transfer({ amount: 100 }),
        transfer({
          source: { kind: "member", member: LEADERS[0] },
          destination: { kind: "section", member: null },
          amount: 30,
          category: "org_fee",
          label: "Orga-Pauschale",
          explanation: "",
        }),
      ],
    });
    renderRoute("/kompass/finance/statements/1/edit?stage=submit");

    await screen.findByRole("heading", { name: "Prüfen und einreichen" });
    const payout = within(document.querySelector(".payout") as HTMLElement);
    expect(payout.getByText("Orga-Pauschale")).toBeInTheDocument();
    expect(payout.getByText("70,00 €")).toBeInTheDocument();
  });

  it("says so when the rules resolved nothing to pay out", async () => {
    flowReturns();
    detailReturns(READY);
    renderRoute("/kompass/finance/statements/1/edit?stage=submit");
    expect(await screen.findByText("Noch nichts zu erstatten.")).toBeInTheDocument();
  });

  it("blocks submitting and names the blocker the rules found", async () => {
    flowReturns();
    detailReturns(READY);
    // Not re-derived here any more: the section's own checks, which is also
    // exactly what `submit` refuses on.
    server.use(
      http.get(api("/api/finance/statements/1/preflight"), () =>
        HttpResponse.json({
          statement_id: 1,
          ok: false,
          checks: [{ ok: false, message: "Für den LJP-Beitrag braucht jeder Beleg ein Bild." }],
          failing: [{ ok: false, message: "Für den LJP-Beitrag braucht jeder Beleg ein Bild." }],
          errors: ["Ein übernommener Beleg hat keine Zahler*in."],
        }),
      ),
    );
    renderRoute("/kompass/finance/statements/1/edit?stage=submit");

    expect(await screen.findByText(/braucht jeder Beleg ein Bild/)).toBeInTheDocument();
    expect(screen.getByText(/keine Zahler\*in/)).toBeInTheDocument();
    expect(screen.getByText("Das fehlt noch, bevor du einreichen kannst.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Einreichen" })).toBeDisabled();
  });

  it("says so when the rules have nothing to check", async () => {
    flowReturns();
    detailReturns(READY);
    server.use(
      http.get(api("/api/finance/statements/1/preflight"), () =>
        HttpResponse.json({ statement_id: 1, ok: true, checks: [], failing: [], errors: [] }),
      ),
    );
    renderRoute("/kompass/finance/statements/1/edit?stage=submit");
    expect(
      await screen.findByText("Die Regeln der Sektion haben nichts zu beanstanden."),
    ).toBeInTheDocument();
  });

  it("saves a draft instead of handing it in", async () => {
    flowReturns();
    detailReturns(READY);
    let patched: Record<string, unknown> | null = null;
    server.use(
      http.patch(api("/api/finance/statements/1"), async ({ request }) => {
        patched = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json(statement());
      }),
    );
    const { user } = renderRoute("/kompass/finance/statements/1/edit?stage=submit");
    await user.click(await screen.findByRole("button", { name: "Als Entwurf speichern" }));

    await waitFor(() => expect(patched).not.toBeNull());
    expect(await screen.findByText("Entwurf gespeichert.")).toBeInTheDocument();
  });

  it("does not hand in a statement its permissions keep from being submitted", async () => {
    flowReturns();
    detailReturns({ ...READY, permissions: denying("submit") });
    renderRoute("/kompass/finance/statements/1/edit?stage=submit");
    await screen.findByRole("button", { name: "Als Entwurf speichern" });
    expect(screen.getByRole("button", { name: "Einreichen" })).toBeDisabled();
  });
});

describe("submission flow — remaining branches", () => {
  it("cancels back to the statement's own page", async () => {
    flowReturns([]);
    detailReturns();
    const { user } = renderRoute("/kompass/finance/statements/1/edit?stage=purpose");
    await user.click(await screen.findByRole("button", { name: "Abbrechen" }));
    expect(await screen.findByRole("button", { name: "Weiter bearbeiten" })).toBeInTheDocument();
  });

  it("jumps between steps directly from the rail", async () => {
    flowReturns([]);
    detailReturns();
    const { user } = renderRoute("/kompass/finance/statements/1/edit?stage=purpose");
    await screen.findByRole("heading", { name: "Wofür ist diese Abrechnung?" });
    await user.click(screen.getByRole("button", { name: /Belege/ }));
    expect(await screen.findByRole("heading", { name: "Belege" })).toBeInTheDocument();
  });

  it("switches back to Für eine Fahrt after picking Sonstige Ausgabe", async () => {
    flowReturns();
    const { user } = renderRoute("/kompass/finance/statements/new");
    await user.click(await screen.findByRole("radio", { name: /Sonstige Ausgabe/ }));
    expect(screen.getByRole("radio", { name: /Sonstige Ausgabe/ })).toHaveAttribute(
      "aria-checked",
      "true",
    );
    await user.click(screen.getByRole("radio", { name: /Für eine Fahrt/ }));
    expect(screen.getByRole("radio", { name: /Für eine Fahrt/ })).toHaveAttribute(
      "aria-checked",
      "true",
    );
    expect(await screen.findByText("Fahrt auswählen…")).toBeInTheDocument();
  });

  it("falls back to purpose when the requested stage isn't valid for this statement's mode", async () => {
    flowReturns([]);
    detailReturns({ excursion: null, night_cost: null });
    renderRoute("/kompass/finance/statements/1/edit?stage=reimbursement");
    expect(
      await screen.findByRole("heading", { name: "Wofür ist diese Abrechnung?" }),
    ).toBeInTheDocument();
  });

  it("advances through steps for an existing statement without re-navigating", async () => {
    flowReturns();
    detailReturns();
    server.use(
      http.patch(api("/api/finance/statements/1"), () => HttpResponse.json(statement())),
    );
    const { user } = renderRoute("/kompass/finance/statements/1/edit?stage=purpose");
    await screen.findByRole("heading", { name: "Wofür ist diese Abrechnung?" });
    await user.click(screen.getByRole("button", { name: "Weiter" }));
    expect(await screen.findByRole("heading", { name: "Belege" })).toBeInTheDocument();
  });

  it("auto-names a fresh description when arriving preset from a trip", async () => {
    flowReturns();
    renderRoute("/kompass/finance/statements/new?excursion=3");
    await waitFor(() => expect(screen.getByDisplayValue("Skifreizeit")).toBeInTheDocument());
  });

  it("keeps a typed description instead of overwriting it with the trip's name", async () => {
    let resolveDetail: (value: typeof EXCURSION_DETAIL) => void = () => {};
    server.use(
      http.get(api("/api/members/excursions"), () =>
        HttpResponse.json([{ id: 3, code: "F26-01", name: "Skifreizeit" }]),
      ),
      http.get(
        api("/api/members/excursions/3"),
        () => new Promise((resolve) => {
          resolveDetail = (value) => resolve(HttpResponse.json(value));
        }),
      ),
      http.get(api("/api/members/"), () => HttpResponse.json([])),
    );
    const { user } = renderRoute("/kompass/finance/statements/new?excursion=3");
    await user.type(screen.getByLabelText(/Kurzbeschreibung/), "Eigener Titel");
    resolveDetail(EXCURSION_DETAIL);
    // Wait for the trip's own facts to actually land — only then has the
    // naming effect had its one chance to run and race against the typed text.
    await screen.findByText("Übernachtungen");
    expect(screen.getByDisplayValue("Eigener Titel")).toBeInTheDocument();
  });

  it("adds a receipt with a payer and a proof image", async () => {
    flowReturns();
    detailReturns();
    let fields: Record<string, string> | null = null;
    server.use(
      http.post(api("/api/finance/bills"), async ({ request }) => {
        fields = await multipartFields(request);
        return HttpResponse.json({ id: 14 });
      }),
    );
    const { user } = renderRoute("/kompass/finance/statements/1/edit?stage=receipts");
    await user.click(await screen.findByRole("button", { name: "+ Beleg hinzufügen" }));
    await user.type(screen.getByLabelText("Wofür"), "Fähre");
    await user.type(screen.getByLabelText("Betrag"), "30");
    await user.click(screen.getByRole("button", { name: /^Ausgelegt von/ }));
    await user.click(dropdown().getByRole("button", { name: "Hannah Beckers" }));
    await user.upload(
      screen.getByLabelText(/Beleg-Bild/),
      new File(["x"], "beleg.jpg", { type: "image/jpeg" }),
    );
    await user.click(screen.getByRole("button", { name: "Beleg hinzufügen" }));
    await waitFor(() => expect(fields).not.toBeNull());
    expect(fields).toMatchObject({ paid_by_id: "7", short_description: "Fähre", amount: "30" });
  });

  it("clears a bill's amount and payer while editing one with no prior scan", async () => {
    flowReturns();
    detailReturns({
      bills: [
        {
          id: 15,
          short_description: null,
          explanation: null,
          amount: 50,
          costs_covered: false,
          refunded: false,
          statement_id: 1,
          paid_by: null,
          has_proof: false,
          proof_url: null,
        },
      ],
    });
    let patched: Record<string, unknown> | null = null;
    server.use(
      http.patch(api("/api/finance/bills/15"), async ({ request }) => {
        patched = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json({ id: 15 });
      }),
    );
    const { user } = renderRoute("/kompass/finance/statements/1/edit?stage=receipts");
    await user.click(await screen.findByRole("button", { name: "Bearbeiten" }));
    const amount = screen.getByDisplayValue("50");
    await user.clear(amount);
    await user.click(screen.getByRole("button", { name: "Speichern" }));
    await waitFor(() => expect(patched).not.toBeNull());
    expect(patched).toMatchObject({ amount: 0, paid_by_id: null });
  });

  it("shows field errors across the reimbursement step", async () => {
    flowReturns();
    detailReturns({ real_staff_count: 2, allowance_per_yl: 40 });
    server.use(
      http.patch(api("/api/finance/statements/1"), () =>
        djangoValidation({
          allowance_to: ["Zu viele Empfänger*innen."],
          night_cost: ["Ungültiger Betrag."],
        }),
      ),
    );
    const { user } = renderRoute("/kompass/finance/statements/1/edit?stage=reimbursement");
    await user.click(
      await screen.findByRole("button", { name: /^Aufwandsentschädigung an/ }),
    );
    await user.click(dropdown().getByRole("button", { name: "Hannah Beckers" }));
    expect(await screen.findByText("Zu viele Empfänger*innen.")).toBeInTheDocument();
    expect(await screen.findByText("Ungültiger Betrag.")).toBeInTheDocument();
  });

  it("locks the purpose of a draft its permissions don't let change", async () => {
    flowReturns([]);
    detailReturns({ permissions: denying("change") });
    renderRoute("/kompass/finance/statements/1/edit?stage=purpose");
    await screen.findByRole("heading", { name: "Wofür ist diese Abrechnung?" });
    expect(screen.getByRole("radio", { name: /Für eine Fahrt/ })).toBeDisabled();
    expect(screen.getByRole("radio", { name: /Sonstige Ausgabe/ })).toBeDisabled();
  });

  it("leaves the purpose of a draft open with `change`", async () => {
    flowReturns([]);
    detailReturns();
    renderRoute("/kompass/finance/statements/1/edit?stage=purpose");
    await screen.findByRole("heading", { name: "Wofür ist diese Abrechnung?" });
    expect(screen.getByRole("radio", { name: /Sonstige Ausgabe/ })).toBeEnabled();
  });

  it("doesn't crash the preflight check for a statement with no short description", async () => {
    flowReturns([]);
    detailReturns({ short_description: null });
    renderRoute("/kompass/finance/statements/1/edit?stage=purpose");
    expect(
      await screen.findByRole("heading", { name: "Wofür ist diese Abrechnung?" }),
    ).toBeInTheDocument();
  });

  it("cancels a brand-new statement back to the list", async () => {
    flowReturns();
    listReturns();
    const { user } = renderRoute("/kompass/finance/statements/new");
    await screen.findByRole("heading", { name: "Wofür ist diese Abrechnung?" });
    await user.click(screen.getByRole("button", { name: "Abbrechen" }));
    expect(await screen.findByPlaceholderText("Suchen…")).toBeInTheDocument();
  });

  it("types an optional explanation and steps back within the flow", async () => {
    flowReturns([]);
    detailReturns();
    const { user } = renderRoute("/kompass/finance/statements/1/edit?stage=receipts");
    await screen.findByRole("heading", { name: "Belege" });
    await user.click(screen.getByRole("button", { name: "Zurück" }));
    await screen.findByRole("heading", { name: "Wofür ist diese Abrechnung?" });
    await user.type(screen.getByLabelText(/Erklärung/), "Siehe Anhang.");
    expect(screen.getByDisplayValue("Siehe Anhang.")).toBeInTheDocument();
  });

  it("reports a refused bill edit", async () => {
    flowReturns();
    detailReturns({ bills: [BILL] });
    server.use(
      http.patch(api("/api/finance/bills/12"), () =>
        HttpResponse.json({ detail: "Nicht erlaubt." }, { status: 403 }),
      ),
    );
    const { user } = renderRoute("/kompass/finance/statements/1/edit?stage=receipts");
    await user.click(await screen.findByRole("button", { name: "Bearbeiten" }));
    await user.click(screen.getByRole("button", { name: "Speichern" }));
    expect(await screen.findByText("Dazu fehlt dir die Berechtigung.")).toBeInTheDocument();
  });

  it("reports a refused bill deletion", async () => {
    flowReturns();
    detailReturns({ bills: [BILL] });
    server.use(
      http.delete(api("/api/finance/bills/12"), () =>
        HttpResponse.json({ detail: "Nicht erlaubt." }, { status: 403 }),
      ),
    );
    const { user } = renderRoute("/kompass/finance/statements/1/edit?stage=receipts");
    await user.click(await screen.findByRole("button", { name: "Entfernen" }));
    await user.click(
      within(await screen.findByRole("dialog")).getByRole("button", { name: "Entfernen" }),
    );
    expect(await screen.findByText("Dazu fehlt dir die Berechtigung.")).toBeInTheDocument();
  });

  it("abandons an edit and an in-progress add without saving either", async () => {
    flowReturns();
    detailReturns({ bills: [BILL] });
    const { user } = renderRoute("/kompass/finance/statements/1/edit?stage=receipts");
    await user.click(await screen.findByRole("button", { name: "Bearbeiten" }));
    const editForm = within(document.querySelector(".beleg-form") as HTMLElement);
    await user.click(editForm.getByRole("button", { name: "Abbrechen" }));
    expect(await screen.findByRole("button", { name: "Bearbeiten" })).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "+ Beleg hinzufügen" }));
    fireEvent.change(screen.getByLabelText(/Beleg-Bild/), { target: { files: [] } });
    const addForm = within(document.querySelector(".beleg-form") as HTMLElement);
    await user.click(addForm.getByRole("button", { name: "Abbrechen" }));
    expect(
      await screen.findByRole("button", { name: "+ Beleg hinzufügen" }),
    ).toBeInTheDocument();
  });
});

describe("statement detail — draft", () => {
  it("is a record view that hands a draft back to the flow", async () => {
    flowReturns([]);
    detailReturns();
    const { user } = renderRoute("/kompass/finance/statements/1");
    expect(await screen.findByRole("button", { name: "Weiter bearbeiten" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Löschen" })).toBeInTheDocument();
    // There is exactly one way to change a statement, and it is not this page.
    expect(screen.queryByRole("button", { name: "Bearbeiten" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Einreichen" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Prüfen & auszahlen" })).not.toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Weiter bearbeiten" }));
    expect(
      await screen.findByRole("heading", { name: "Wofür ist diese Abrechnung?" }),
    ).toBeInTheDocument();
  });

  it("offers a draft nothing its permissions refuse", async () => {
    detailReturns({ permissions: denying("change", "delete") });
    renderRoute("/kompass/finance/statements/1");
    await screen.findByText("Skifreizeit");
    expect(screen.queryByRole("button", { name: "Weiter bearbeiten" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Löschen" })).not.toBeInTheDocument();
  });

  it("shows the record's own fields without any input", async () => {
    detailReturns();
    renderRoute("/kompass/finance/statements/1");
    await screen.findByRole("button", { name: "Weiter bearbeiten" });

    expect(screen.getByText("Skifreizeit")).toBeInTheDocument();
    expect(screen.getByText("11,00 €")).toBeInTheDocument();
    expect(document.querySelector(".tab-panel:not([hidden]) input")).toBeNull();
  });
});

describe("statement detail — validity and rejected saves", () => {
  it("marks an invalid statement as such", async () => {
    detailReturns({ is_valid: false, validity_display: "Belege fehlen" });
    renderRoute("/kompass/finance/statements/1");
    await screen.findByRole("button", { name: "Weiter bearbeiten" });
    expect(screen.getByText("Nein")).toBeInTheDocument();
  });

  it("keeps the flow open and names the field when the save is rejected", async () => {
    flowReturns([]);
    detailReturns();
    server.use(
      http.patch(api("/api/finance/statements/1"), () =>
        djangoValidation({ explanation: ["Zu lang."] }),
      ),
    );
    const { user } = renderRoute("/kompass/finance/statements/1/edit?stage=purpose");
    await user.click(await screen.findByRole("button", { name: "Weiter" }));

    expect(await screen.findAllByText("Zu lang.")).not.toHaveLength(0);
    // The step stays put rather than advancing past a refused save.
    expect(
      screen.getByRole("heading", { name: "Wofür ist diese Abrechnung?" }),
    ).toBeInTheDocument();
  });

  it("goes back through the browser history", async () => {
    detailReturns();
    const { user } = renderRoute("/kompass/finance/statements/1");
    await user.click(await screen.findByRole("button", { name: "Zurück" }));
    expect(screen.getByRole("button", { name: "Zurück" })).toBeInTheDocument();
  });

  it("deletes a draft once confirmed", async () => {
    detailReturns();
    let deleted = false;
    server.use(
      http.get(api("/api/finance/statements"), () => HttpResponse.json([])),
      http.get(api("/api/finance/enums"), () => HttpResponse.json(ENUMS)),
      http.delete(api("/api/finance/statements/1"), () => {
        deleted = true;
        return new HttpResponse(null, { status: 204 });
      }),
    );
    const { user } = renderRoute("/kompass/finance/statements/1");
    await user.click(await screen.findByRole("button", { name: "Löschen" }));
    await user.click(
      within(await screen.findByRole("dialog")).getByRole("button", { name: "Löschen" }),
    );
    await waitFor(() => expect(deleted).toBe(true));
    expect(await screen.findByText("Abrechnung gelöscht.")).toBeInTheDocument();
  });

  it("reports a refused delete and stays on the draft", async () => {
    detailReturns();
    server.use(
      http.delete(api("/api/finance/statements/1"), () =>
        HttpResponse.json({ detail: "Hat schon Belege." }, { status: 409 }),
      ),
    );
    const { user } = renderRoute("/kompass/finance/statements/1");
    await user.click(await screen.findByRole("button", { name: "Löschen" }));
    await user.click(
      within(await screen.findByRole("dialog")).getByRole("button", { name: "Löschen" }),
    );
    expect(await screen.findByText("Hat schon Belege.")).toBeInTheDocument();
    expect(screen.queryByText("Abrechnung gelöscht.")).not.toBeInTheDocument();
  });

  it("does nothing when the delete is cancelled", async () => {
    detailReturns();
    let deleted = false;
    server.use(
      http.delete(api("/api/finance/statements/1"), () => {
        deleted = true;
        return new HttpResponse(null, { status: 204 });
      }),
    );
    const { user } = renderRoute("/kompass/finance/statements/1");
    await user.click(await screen.findByRole("button", { name: "Löschen" }));
    await user.click(
      within(await screen.findByRole("dialog")).getByRole("button", { name: "Abbrechen" }),
    );
    expect(deleted).toBe(false);
  });


});

const BILL: Record<string, unknown> = {
    id: 12,
    amount: 40,
    statement_id: 1,
    paid_by: { id: 9, name: "Mila Nowak" },
    proof_url: "/media/beleg.pdf",
    has_proof: true,
    short_description: "Verpflegung",
    explanation: "Einkauf",
  costs_covered: true,
  refunded: false,
};

describe("statement detail — Belege tab", () => {
  it("says so when the statement has no bills yet", async () => {
    detailReturns();
    const { user } = renderRoute("/kompass/finance/statements/1");
    await user.click(await screen.findByRole("tab", { name: "Belege" }));
    expect(await screen.findByText("Keine Belege.")).toBeInTheDocument();
  });

  it("lists the bills read-only and opens one from its row", async () => {
    detailReturns({ bills: [BILL] });
    server.use(http.get(api("/api/finance/bills/12"), () => HttpResponse.json(BILL)));
    const { user } = renderRoute("/kompass/finance/statements/1");
    await user.click(await screen.findByRole("tab", { name: "Belege" }));

    const panelEl = document.querySelector(".tab-panel:not([hidden])") as HTMLElement;
    const panel = within(panelEl);
    expect(await panel.findByText("Verpflegung")).toBeInTheDocument();
    expect(panel.getByText("40,00 €")).toBeInTheDocument();
    expect(panel.getByText("Mila Nowak")).toBeInTheDocument();
    // Receipts are written in the flow, so nothing here is editable.
    expect(panelEl.querySelector("input")).toBeNull();

    await user.click(panel.getByText("Verpflegung"));
    expect(await screen.findByRole("button", { name: "Bearbeiten" })).toBeInTheDocument();
  });

  it("flags a bill with no payer and no scan", async () => {
    detailReturns({ bills: [{ ...BILL, paid_by: null, has_proof: false, proof_url: null }] });
    const { user } = renderRoute("/kompass/finance/statements/1");
    await user.click(await screen.findByRole("tab", { name: "Belege" }));

    const panel = within(document.querySelector(".tab-panel:not([hidden])") as HTMLElement);
    await panel.findByText("Verpflegung");
    expect(panel.getByText("—")).toBeInTheDocument();
    expect(panel.getByText("Fehlt")).toBeInTheDocument();
  });
});

describe("statement detail — Empfänger tab", () => {
  it("says where the recipients are actually chosen", async () => {
    detailReturns();
    const { user } = renderRoute("/kompass/finance/statements/1");
    await screen.findByRole("button", { name: "Weiter bearbeiten" });
    await user.click(screen.getByRole("tab", { name: "Empfänger*innen" }));

    // Read-only by design: recipients are chosen in the flow, which enforces
    // that only the trip's youth leaders may receive the money.
    expect(screen.getByText(/Erstattungs-Schritt der Abrechnung/)).toBeInTheDocument();
  });

  it("explains the empty case for a statement without an excursion", async () => {
    detailReturns({ excursion: null });
    const { user } = renderRoute("/kompass/finance/statements/1");
    await screen.findByRole("button", { name: "Weiter bearbeiten" });
    await user.click(screen.getByRole("tab", { name: "Empfänger*innen" }));

    expect(
      screen.getByText(/gibt es nur für Abrechnungen, die zu einer Ausfahrt gehören/),
    ).toBeInTheDocument();
  });
});

describe("review pipeline", () => {
  const TRANSACTION = {
    id: 20,
    amount: 42.5,
    confirmed: false,
    confirmed_date: null,
    confirmed_by: null,
    statement_id: 1,
    member: { id: 9, name: "Mila Nowak" },
    ledger: { id: 1, name: "Jugendetat" },
    code: "BCD\n001\n1\nSCT\n\nMila Nowak\nDE02120300000000202051\nEUR42.5\n\n\nFahrtkosten",
    iban: "DE02120300000000202051",
    iban_valid: true,
    reference: "Fahrtkosten",
  };

  const SUBMITTED = { submitted: true, status: 1, status_display: "Eingereicht" };

  function bill(overrides: Record<string, unknown> = {}) {
    return {
      id: 12,
      short_description: "Hütte",
      explanation: "",
      amount: 180,
      costs_covered: false,
      refunded: false,
      statement_id: 1,
      paid_by: { id: 7, name: "Hannah Beckers" },
      has_proof: true,
      proof_url: "/media/bill_images/huette.jpg",
      ...overrides,
    };
  }

  /** Render one stage of the pipeline for a treasurer. */
  function openStage(
    stage: string,
    overrides: Record<string, unknown> = {},
    transactions: unknown[] = [],
    permissions: string[] = ["finance.process_statementsubmitted"],
  ) {
    useMe({ permissions });
    detailReturns({ ...SUBMITTED, ...overrides });
    server.use(
      http.get(api("/api/finance/statements/1/transactions"), () =>
        HttpResponse.json(transactions),
      ),
    );
    return renderRoute(`/kompass/finance/statements/1/review?stage=${stage}`);
  }

  /* --- stage 1: judging the expenses ------------------------------------- */

  it("shows each expense beside the receipt it is judged on", async () => {
    openStage("expenses", { bills: [bill()] });

    const list = (await screen.findByRole("heading", { name: "Ausgaben prüfen" }))
      .closest(".review-list") as HTMLElement;
    const row = within(list).getByText("Hütte").closest(".beleg") as HTMLElement;
    expect(within(row).getByRole("button", { name: "Übernehmen" })).toBeInTheDocument();
    expect(within(row).getByRole("button", { name: "Ablehnen" })).toBeInTheDocument();

    const proof = document.querySelector(".review-proof img") as HTMLImageElement;
    expect(proof.getAttribute("src")).toContain("/media/bill_images/huette.jpg");
  });

  it("says when a receipt has no scan to inspect", async () => {
    openStage("expenses", { bills: [bill({ has_proof: false, proof_url: null })] });
    expect(await screen.findByText("Kein Bild hinterlegt")).toBeInTheDocument();
  });

  it("covers an expense and tallies what was decided", async () => {
    let patched: Record<string, unknown> | null = null;
    server.use(
      http.patch(api("/api/finance/bills/12"), async ({ request }) => {
        patched = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json(bill({ costs_covered: true }));
      }),
    );
    const { user } = openStage("expenses", { bills: [bill()] });

    await user.click(await screen.findByRole("button", { name: "Übernehmen" }));
    await waitFor(() => expect(patched).toEqual({ costs_covered: true }));

    const tally = document.querySelector(".decide-tally") as HTMLElement;
    expect(within(tally).getByText("Übernommen")).toBeInTheDocument();
    expect(within(tally).getByText("Abgelehnt")).toBeInTheDocument();
  });

  it("rejects an expense", async () => {
    let patched: Record<string, unknown> | null = null;
    server.use(
      http.patch(api("/api/finance/bills/12"), async ({ request }) => {
        patched = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json(bill());
      }),
    );
    const { user } = openStage("expenses", { bills: [bill({ costs_covered: true })] });

    await user.click(await screen.findByRole("button", { name: "Ablehnen" }));
    await waitFor(() => expect(patched).toEqual({ costs_covered: false }));
  });

  it("marks an expense refunded, sending only that", async () => {
    let patched: Record<string, unknown> | null = null;
    server.use(
      http.patch(api("/api/finance/bills/12"), async ({ request }) => {
        patched = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json(bill({ refunded: true }));
      }),
    );
    const { user } = openStage("expenses", { bills: [bill()] });

    const box = await screen.findByRole("checkbox", { name: "Ausgezahlt" });
    expect(box).not.toBeChecked();
    await user.click(box);
    await waitFor(() => expect(patched).toEqual({ refunded: true }));
  });

  it("offers no refunded toggle once the statement is paid out", async () => {
    openStage("expenses", {
      confirmed: true,
      status: 2,
      status_display: "Abgeschlossen",
      bills: [bill()],
    });
    await screen.findByRole("button", { name: "Übernehmen" });
    expect(screen.queryByRole("checkbox", { name: "Ausgezahlt" })).not.toBeInTheDocument();
  });

  it("reports a refused expense decision", async () => {
    server.use(
      http.patch(api("/api/finance/bills/12"), () =>
        HttpResponse.json({ detail: "Nicht erlaubt." }, { status: 403 }),
      ),
    );
    const { user } = openStage("expenses", { bills: [bill()] });
    await user.click(await screen.findByRole("button", { name: "Übernehmen" }));
    expect(await screen.findByText("Dazu fehlt dir die Berechtigung.")).toBeInTheDocument();
  });

  it("skips the optimistic cache write when the fetched statement's id doesn't match the route", async () => {
    useMe({ permissions: ["finance.process_statementsubmitted"] });
    let patched: Record<string, unknown> | null = null;
    server.use(
      http.get(api("/api/finance/statements/2"), () =>
        HttpResponse.json(statement({ ...SUBMITTED, bills: [bill()] })),
      ),
      http.get(api("/api/finance/statements/1/transactions"), () => HttpResponse.json([])),
      http.patch(api("/api/finance/bills/12"), async ({ request }) => {
        patched = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json(bill({ costs_covered: true }));
      }),
    );
    const { user } = renderRoute("/kompass/finance/statements/2/review?stage=expenses");
    await user.click(await screen.findByRole("button", { name: "Übernehmen" }));
    await waitFor(() => expect(patched).toEqual({ costs_covered: true }));
  });

  it("selects another expense to inspect its receipt", async () => {
    const second = bill({ id: 13, short_description: "Sprit", proof_url: "/media/b/sprit.pdf" });
    const { user } = openStage("expenses", { bills: [bill(), second] });

    await user.click(await screen.findByText("Sprit"));
    const object = document.querySelector(".review-proof object") as HTMLObjectElement;
    expect(object.getAttribute("data")).toContain("/media/b/sprit.pdf");
  });

  /* --- stage 2: building the transfers ------------------------------------ */

  it("generates the transactions when there are none", async () => {
    let generated = false;
    server.use(
      http.post(api("/api/finance/statements/1/generate-transactions"), () => {
        generated = true;
        return HttpResponse.json(statement(SUBMITTED));
      }),
    );
    const { user } = openStage("bookings", { bills: [bill({ costs_covered: true })] });

    await user.click(await screen.findByRole("button", { name: "Buchungen erzeugen" }));
    await waitFor(() => expect(generated).toBe(true));
    expect(await screen.findByText("Buchungen erzeugt.")).toBeInTheDocument();
  });

  it("offers to merge only when two rows share a recipient and account", async () => {
    const twin = { ...TRANSACTION, id: 21, reference: "Verpflegung" };
    const { user } = openStage("bookings", {}, [TRANSACTION, twin]);

    const merge = await screen.findByRole("button", { name: "1 Empfänger*in zusammenfassen" });
    let reduced = false;
    server.use(
      http.post(api("/api/finance/statements/1/reduce-transactions"), () => {
        reduced = true;
        return HttpResponse.json(statement(SUBMITTED));
      }),
    );
    await user.click(merge);
    await waitFor(() => expect(reduced).toBe(true));
  });

  it("counts the recipients to merge in the plural", async () => {
    const other = { ...TRANSACTION, member: { id: 10, name: "Nils Ott" } };
    openStage("bookings", {}, [
      TRANSACTION,
      { ...TRANSACTION, id: 21 },
      { ...other, id: 22 },
      { ...other, id: 23 },
    ]);
    expect(
      await screen.findByRole("button", { name: "2 Empfänger*innen zusammenfassen" }),
    ).toBeEnabled();
  });

  it("has nothing to merge for a single booking", async () => {
    openStage("bookings", {}, [TRANSACTION]);
    expect(
      await screen.findByRole("button", { name: "Nichts zusammenzufassen" }),
    ).toBeDisabled();
  });

  it("assigns an account straight from the row", async () => {
    let patched: Record<string, unknown> | null = null;
    server.use(
      http.patch(api("/api/finance/transactions/20"), async ({ request }) => {
        patched = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json(TRANSACTION);
      }),
    );
    const { user } = openStage("bookings", {}, [{ ...TRANSACTION, ledger: null }]);

    await screen.findByText("Fahrtkosten");
    await user.click(document.querySelector(".ss-trigger") as HTMLElement);
    await user.click(dropdown().getByRole("button", { name: "Sektionskonto" }));
    await waitFor(() => expect(patched).toEqual({ ledger_id: 2 }));
  });

  it("reverts an optimistic account assignment once the server refuses it", async () => {
    server.use(
      http.patch(api("/api/finance/transactions/20"), () =>
        HttpResponse.json({ detail: "Ungültiges Konto." }, { status: 422 }),
      ),
    );
    const { user } = openStage("bookings", {}, [{ ...TRANSACTION, ledger: null }]);

    await screen.findByText("Fahrtkosten");
    await user.click(document.querySelector(".ss-trigger") as HTMLElement);
    await user.click(dropdown().getByRole("button", { name: "Sektionskonto" }));
    expect(await screen.findByText("Ungültiges Konto.")).toBeInTheDocument();
  });

  it("opens the account dropdown outside the scrolling table", async () => {
    const { user } = openStage("bookings", {}, [{ ...TRANSACTION, ledger: null }]);
    await screen.findByText("Fahrtkosten");
    await user.click(document.querySelector(".ss-trigger") as HTMLElement);

    // `.table-wrap` scrolls horizontally, which clips vertically too — an
    // in-flow panel was cut off and stretched the last row instead of
    // overlaying it. The panel must live outside that container.
    const panel = document.querySelector(".ms-dropdown") as HTMLElement;
    expect(panel).not.toBeNull();
    expect(panel.closest(".table-wrap")).toBeNull();
    expect(panel.classList.contains("is-anchored")).toBe(true);
  });

  it("warns while a booking has no account", async () => {
    openStage("bookings", {}, [{ ...TRANSACTION, ledger: null }]);
    expect(await screen.findByText(/1 Buchung\(en\) ohne Konto/)).toBeInTheDocument();
  });

  it("edits a booking in place and reports a rejected edit", async () => {
    let attempt = 0;
    let patched: Record<string, unknown> | null = null;
    server.use(
      http.patch(api("/api/finance/transactions/20"), async ({ request }) => {
        attempt += 1;
        if (attempt === 1) return HttpResponse.json({ detail: "Betrag ungültig." }, { status: 422 });
        patched = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json(TRANSACTION);
      }),
    );
    const { user } = openStage("bookings", {}, [TRANSACTION]);

    await user.click(await screen.findByRole("button", { name: "Bearbeiten" }));
    await user.click(screen.getByRole("button", { name: "Speichern" }));
    expect(await screen.findByText("Betrag ungültig.")).toBeInTheDocument();

    const amount = screen.getByDisplayValue("42.5");
    await user.clear(amount);
    await user.type(amount, "50");
    await user.click(screen.getByRole("button", { name: "Speichern" }));

    await waitFor(() => expect(patched).not.toBeNull());
    expect(patched).toMatchObject({ amount: 50, reference: "Fahrtkosten", member_id: 9 });
    expect(await screen.findByText("Buchung gespeichert.")).toBeInTheDocument();
  });

  it("abandons a booking edit on Abbrechen", async () => {
    const { user } = openStage("bookings", {}, [TRANSACTION]);
    await user.click(await screen.findByRole("button", { name: "Bearbeiten" }));
    await user.click(screen.getByRole("button", { name: "Abbrechen" }));
    await waitFor(() =>
      expect(screen.getByRole("button", { name: "Bearbeiten" })).toBeInTheDocument(),
    );
  });

  it("marks a paid booking as such", async () => {
    openStage("bookings", {}, [{ ...TRANSACTION, confirmed: true }]);
    expect(await screen.findByText("Ja")).toBeInTheDocument();
  });

  it("lists the soll/ist differences when the books do not add up", async () => {
    openStage(
      "bookings",
      {
        is_valid: false,
        validity: 1,
        validity_display: "Die Buchungen passen nicht zu den Kosten.",
        transaction_issues: [
          { member: { id: 9, name: "Mila Nowak" }, current: 42.5, target: 60, difference: 17.5 },
        ],
      },
      [TRANSACTION],
    );
    expect(await screen.findByText("17,50 €")).toBeInTheDocument();
    expect(screen.getByText("Gebucht")).toBeInTheDocument();
  });

  it("says the books agree when there are no differences", async () => {
    openStage("bookings", {}, [TRANSACTION]);
    expect(await screen.findByText("Die Buchungen decken die Ausgaben genau.")).toBeInTheDocument();
  });

  /* --- adding and deleting bookings -------------------------------------- */

  it("hides adding and deleting without the statement's transaction flags", async () => {
    openStage(
      "bookings",
      { permissions: denying("add_transactions", "delete_transactions") },
      [TRANSACTION],
    );
    await screen.findByText("Fahrtkosten");
    expect(screen.queryByRole("button", { name: "Löschen" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Alle löschen" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Buchung hinzufügen" })).not.toBeInTheDocument();
  });

  it("offers adding without deleting by `add_transactions`", async () => {
    openStage("bookings", { permissions: denying("delete_transactions") }, [TRANSACTION]);
    expect(await screen.findByRole("button", { name: "Buchung hinzufügen" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Löschen" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Alle löschen" })).not.toBeInTheDocument();
  });

  it("offers deleting without adding by `delete_transactions`", async () => {
    openStage("bookings", { permissions: denying("add_transactions") }, [TRANSACTION]);
    expect(await screen.findByRole("button", { name: "Löschen" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Alle löschen" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Buchung hinzufügen" })).not.toBeInTheDocument();
  });

  it("hides adding to an empty statement without `add_transactions`", async () => {
    openStage("bookings", { permissions: denying("add_transactions") }, []);
    expect(await screen.findByRole("button", { name: "Buchungen erzeugen" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Buchung hinzufügen" })).not.toBeInTheDocument();
  });

  it("shows bookings read-only without `edit_transactions`", async () => {
    openStage("bookings", { permissions: denying("edit_transactions") }, [TRANSACTION]);
    const row = (await screen.findByText("Fahrtkosten")).closest("tr") as HTMLElement;
    expect(within(row).getByText("Jugendetat")).toBeInTheDocument();
    expect(document.querySelector(".ss-trigger")).toBeNull();
    expect(screen.queryByRole("button", { name: "Bearbeiten" })).not.toBeInTheDocument();
  });

  it("shows a booking without an account read-only without `edit_transactions`", async () => {
    openStage("bookings", { permissions: denying("edit_transactions") }, [
      { ...TRANSACTION, ledger: null },
    ]);
    const row = (await screen.findByText("Fahrtkosten")).closest("tr") as HTMLElement;
    expect(within(row).getByText("—")).toBeInTheDocument();
    expect(screen.queryByText("Konto wählen…")).not.toBeInTheDocument();
  });

  it("deletes one booking after asking", async () => {
    let deleted = 0;
    server.use(
      http.delete(api("/api/finance/transactions/20"), () => {
        deleted += 1;
        return new HttpResponse(null, { status: 204 });
      }),
    );
    const { user } = openStage("bookings", {}, [TRANSACTION]);

    await user.click(await screen.findByRole("button", { name: "Löschen" }));
    await user.click(
      within(await screen.findByRole("dialog")).getByRole("button", { name: "Abbrechen" }),
    );
    expect(deleted).toBe(0);

    await user.click(screen.getByRole("button", { name: "Löschen" }));
    const dialog = within(await screen.findByRole("dialog"));
    expect(dialog.getByText("42,50 € an Mila Nowak wird gelöscht.")).toBeInTheDocument();
    await user.click(dialog.getByRole("button", { name: "Löschen" }));
    expect(await screen.findByText("Buchung gelöscht.")).toBeInTheDocument();
    expect(deleted).toBe(1);
  });

  it("deletes all bookings so they can be generated again", async () => {
    let remaining: unknown[] = [TRANSACTION];
    let generated = false;
    const { user } = openStage("bookings", {}, [TRANSACTION]);
    server.use(
      http.get(api("/api/finance/statements/1/transactions"), () => HttpResponse.json(remaining)),
      http.delete(api("/api/finance/statements/1/transactions"), () => {
        remaining = [];
        return new HttpResponse(null, { status: 204 });
      }),
      http.post(api("/api/finance/statements/1/generate-transactions"), () => {
        generated = true;
        remaining = [TRANSACTION];
        return HttpResponse.json(statement(SUBMITTED));
      }),
    );

    await user.click(await screen.findByRole("button", { name: "Alle löschen" }));
    await user.click(
      within(await screen.findByRole("dialog")).getByRole("button", { name: "Abbrechen" }),
    );
    expect(remaining).toHaveLength(1);

    await user.click(screen.getByRole("button", { name: "Alle löschen" }));
    await user.click(
      within(await screen.findByRole("dialog")).getByRole("button", { name: "Alle löschen" }),
    );
    expect(await screen.findByText("Buchungen gelöscht.")).toBeInTheDocument();

    await user.click(await screen.findByRole("button", { name: "Buchungen erzeugen" }));
    await waitFor(() => expect(generated).toBe(true));
    expect(await screen.findByText("Fahrtkosten")).toBeInTheDocument();
  });

  it("reports a refused delete", async () => {
    server.use(
      http.delete(api("/api/finance/statements/1/transactions"), () =>
        HttpResponse.json({ detail: "Nicht erlaubt." }, { status: 422 }),
      ),
    );
    const { user } = openStage("bookings", {}, [TRANSACTION]);
    await user.click(await screen.findByRole("button", { name: "Alle löschen" }));
    await user.click(
      within(await screen.findByRole("dialog")).getByRole("button", { name: "Alle löschen" }),
    );
    expect(await screen.findByText("Nicht erlaubt.")).toBeInTheDocument();
  });

  it("adds a booking, showing the reference's length and refused fields", async () => {
    let attempt = 0;
    let posted: Record<string, unknown> | null = null;
    server.use(
      http.post(api("/api/finance/statements/1/transactions"), async ({ request }) => {
        attempt += 1;
        if (attempt === 1) return djangoValidation({ reference: ["Zu kurz."] });
        posted = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json(TRANSACTION);
      }),
    );
    const { user } = openStage("bookings", {}, []);

    await user.click(await screen.findByRole("button", { name: "Buchung hinzufügen" }));
    const dialog = within(await screen.findByRole("dialog"));
    const anlegen = dialog.getByRole("button", { name: "Anlegen" });
    expect(anlegen).toBeDisabled();

    const [memberTrigger, ledgerTrigger] = document.querySelectorAll(
      "[role=dialog] .ss-trigger",
    ) as unknown as HTMLElement[];
    await user.click(memberTrigger);
    await user.click(dropdown().getByRole("button", { name: "Mila Nowak" }));
    await user.click(ledgerTrigger);
    await user.click(dropdown().getByRole("button", { name: "Sektionskonto" }));

    const reference = dialog.getByLabelText(/^Verwendungszweck/);
    fireEvent.change(reference, { target: { value: "x".repeat(141) } });
    expect(dialog.getByText("141/140")).toHaveClass("field-error");
    await user.clear(reference);
    await user.type(reference, "Fahrtkosten");
    expect(dialog.getByText("11/140")).toHaveClass("field-hint");
    await user.type(dialog.getByLabelText("Betrag"), "12.5");

    await user.click(anlegen);
    expect(await dialog.findByText("Zu kurz.", { selector: ".field-error" })).toBeInTheDocument();

    await user.click(anlegen);
    await waitFor(() => expect(posted).not.toBeNull());
    expect(posted).toEqual({ amount: 12.5, reference: "Fahrtkosten", member_id: 9, ledger_id: 2 });
    expect(await screen.findByText("Buchung angelegt.")).toBeInTheDocument();
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  });

  it("adds a booking next to existing ones and can be abandoned", async () => {
    const { user } = openStage("bookings", {}, [TRANSACTION]);
    // Wait for the bookings, so this is the button beside them, not the empty state's.
    await screen.findByText("Mila Nowak");
    await user.click(screen.getByRole("button", { name: "Buchung hinzufügen" }));
    let dialog = within(await screen.findByRole("dialog"));
    await user.click(dialog.getByRole("button", { name: "Abbrechen" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());

    // Closing it with its × abandons it just the same.
    await user.click(screen.getByRole("button", { name: "Buchung hinzufügen" }));
    dialog = within(await screen.findByRole("dialog"));
    await user.click(dialog.getByRole("button", { name: "Schließen" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  });

  it("counts the reference while editing a booking", async () => {
    const { user } = openStage("bookings", {}, [TRANSACTION]);
    await user.click(await screen.findByRole("button", { name: "Bearbeiten" }));
    expect(screen.getByText("11/140")).toBeInTheDocument();
  });

  /* --- stage 3: paying ---------------------------------------------------- */

  it("lists the payout and confirms without notifying", async () => {
    let sendQuery: string | null | undefined;
    server.use(
      http.post(api("/api/finance/statements/1/confirm"), ({ request }) => {
        sendQuery = new URL(request.url).searchParams.get("send");
        return HttpResponse.json(statement({ submitted: true, confirmed: true, status: 2 }));
      }),
    );
    const { user } = openStage("payout", {}, [TRANSACTION]);

    expect(await screen.findByText("Mila Nowak")).toBeInTheDocument();
    await user.click(screen.getByLabelText(/Ich habe die aufgeführten Überweisungen ausgeführt/));
    await user.click(screen.getByRole("button", { name: "Nur bestätigen" }));

    await waitFor(() => expect(sendQuery).toBe(null));
    expect(await screen.findByText("Abrechnung bestätigt.")).toBeInTheDocument();
  });

  it("confirms and sends the summary after a prompt", async () => {
    let sendQuery: string | null = null;
    server.use(
      http.post(api("/api/finance/statements/1/confirm"), ({ request }) => {
        sendQuery = new URL(request.url).searchParams.get("send");
        return HttpResponse.json(statement({ submitted: true, confirmed: true, status: 2 }));
      }),
    );
    const { user } = openStage("payout", {}, [TRANSACTION]);

    await screen.findByText("Mila Nowak");
    await user.click(screen.getByLabelText(/Ich habe die aufgeführten Überweisungen ausgeführt/));
    await user.click(screen.getByRole("button", { name: "Bestätigen & Beleg senden" }));
    const dialog = within(await screen.findByRole("dialog"));
    await user.click(dialog.getByRole("button", { name: "Bestätigen & senden" }));

    await waitFor(() => expect(sendQuery).toBe("true"));
  });

  it("shows each transfer's IBAN and a scannable QR code", async () => {
    openStage("payout", {}, [TRANSACTION]);

    const row = (await screen.findByText("Mila Nowak")).closest(".payout-row") as HTMLElement;
    // The IBAN is grouped in fours, the way a bank prints it.
    expect(within(row).getByText("DE02 1203 0000 0000 2020 51")).toBeInTheDocument();
    // The EPC payload is rendered as a QR, not shown as text.
    // The encoder is loaded lazily, so the code arrives a moment after the row.
    await waitFor(() => expect(row.querySelector("svg")).not.toBeNull());
    expect(within(row).getByText("Scannen zum Überweisen")).toBeInTheDocument();
  });

  it("says why a transfer has no QR code", async () => {
    openStage("payout", {}, [
      { ...TRANSACTION, code: "", iban: "DE00", iban_valid: false },
    ]);

    const row = (await screen.findByText("Mila Nowak")).closest(".payout-row") as HTMLElement;
    expect(within(row).getByText("ungültig")).toBeInTheDocument();
    expect(within(row).getByText("Keine gültige IBAN")).toBeInTheDocument();
    expect(row.querySelector("svg")).toBeNull();
    expect(screen.getByText(/1 Buchung\(en\) ohne QR-Code/)).toBeInTheDocument();
  });

  it("says when a booking has no IBAN at all, not merely an invalid one", async () => {
    openStage("payout", {}, [{ ...TRANSACTION, code: "", iban: "", iban_valid: false }]);

    const row = (await screen.findByText("Mila Nowak")).closest(".payout-row") as HTMLElement;
    expect(within(row).getByText("keine IBAN hinterlegt")).toBeInTheDocument();
    expect(within(row).queryByText("ungültig")).not.toBeInTheDocument();
  });

  it("says the bank details are withheld rather than missing", async () => {
    // Without ``process_statementsubmitted`` the API returns neither the IBAN
    // nor the EPC payload; that is not a booking without an account.
    openStage("payout", {}, [{ ...TRANSACTION, code: null, iban: null }]);

    const row = (await screen.findByText("Mila Nowak")).closest(".payout-row") as HTMLElement;
    expect(within(row).getByText("IBAN nicht sichtbar")).toBeInTheDocument();
    expect(within(row).queryByText("Keine gültige IBAN")).not.toBeInTheDocument();
    expect(row.querySelector("svg")).toBeNull();
    expect(screen.queryByText(/ohne QR-Code/)).not.toBeInTheDocument();
  });

  it("says a confirmed statement is already paid out, without the acknowledgement gate", async () => {
    openStage("payout", { confirmed: true, status: 2, status_display: "Bezahlt" }, [TRANSACTION]);

    expect(
      await screen.findByText("Diese Abrechnung ist bereits ausgezahlt."),
    ).toBeInTheDocument();
    expect(
      screen.queryByLabelText(/Ich habe die aufgeführten Überweisungen ausgeführt/),
    ).not.toBeInTheDocument();
  });

  it("refuses to confirm until the transfers are acknowledged", async () => {
    const { user } = openStage("payout", {}, [TRANSACTION]);
    await screen.findByText("Mila Nowak");

    expect(screen.getByRole("button", { name: "Nur bestätigen" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Bestätigen & Beleg senden" })).toBeDisabled();

    await user.click(screen.getByLabelText(/Ich habe die aufgeführten Überweisungen ausgeführt/));
    expect(screen.getByRole("button", { name: "Nur bestätigen" })).toBeEnabled();
  });

  it("hides confirming the payout without `confirm`", async () => {
    openStage("payout", { permissions: denying("confirm") }, [TRANSACTION]);
    await screen.findByText("Mila Nowak");
    expect(screen.queryByRole("button", { name: "Nur bestätigen" })).not.toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "Bestätigen & Beleg senden" }),
    ).not.toBeInTheDocument();
  });

  it("says why the payout cannot be confirmed", async () => {
    openStage(
      "payout",
      {
        permissions: denying("confirm"),
        confirm_refusal:
          "Niemand darf den Freigabeschritt Freigabe unterschreiben: Unterschreiben dürfen nur Mitglieder.",
      },
      [TRANSACTION],
    );
    await screen.findByText("Mila Nowak");
    expect(
      screen.getByText(
        "Bestätigen ist nicht möglich: Niemand darf den Freigabeschritt Freigabe unterschreiben: Unterschreiben dürfen nur Mitglieder.",
      ),
    ).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Nur bestätigen" })).not.toBeInTheDocument();
  });

  it("says the caller may not confirm when the API gives no reason", async () => {
    openStage("payout", { permissions: denying("confirm"), confirm_refusal: null }, [TRANSACTION]);
    await screen.findByText("Mila Nowak");
    expect(
      screen.getByText("Du darfst diese Abrechnung nicht bestätigen."),
    ).toBeInTheDocument();
  });

  it("gives no refusal hint while the payout can be confirmed", async () => {
    openStage("payout", { confirm_refusal: null }, [TRANSACTION]);
    await screen.findByText("Mila Nowak");
    expect(screen.queryByText(/Bestätigen ist nicht möglich/)).not.toBeInTheDocument();
    expect(
      screen.queryByText("Du darfst diese Abrechnung nicht bestätigen."),
    ).not.toBeInTheDocument();
  });

  it("gives no refusal hint on a statement that is already paid out", async () => {
    openStage(
      "payout",
      {
        confirmed: true,
        status: 2,
        status_display: "Bezahlt",
        permissions: denying("confirm"),
        confirm_refusal: "Nur eingereichte, unbestätigte Abrechnungen können bestätigt werden.",
      },
      [TRANSACTION],
    );
    expect(
      await screen.findByText("Diese Abrechnung ist bereits ausgezahlt."),
    ).toBeInTheDocument();
    expect(screen.queryByText(/Bestätigen ist nicht möglich/)).not.toBeInTheDocument();
  });

  it("says a recorded first signature is recorded and stays on the payout", async () => {
    let sendQuery: string | null | undefined;
    server.use(
      http.post(api("/api/finance/statements/1/confirm"), ({ request }) => {
        sendQuery = new URL(request.url).searchParams.get("send");
        return HttpResponse.json({
          ...statement({ submitted: true, confirmed: false, status: 1 }),
          message: "Deine Unterschrift auf Seil ist erfasst.",
        });
      }),
    );
    const { user } = openStage("payout", {}, [TRANSACTION]);
    await screen.findByText("Mila Nowak");
    await user.click(screen.getByLabelText(/Ich habe die aufgeführten Überweisungen ausgeführt/));
    await user.click(screen.getByRole("button", { name: "Nur bestätigen" }));

    expect(await screen.findByText("Deine Unterschrift auf Seil ist erfasst.")).toBeInTheDocument();
    expect(sendQuery).toBe(null);
    expect(screen.queryByText("Abrechnung bestätigt.")).not.toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Nur bestätigen" })).toBeInTheDocument();
  });

  it("says the signature is recorded when confirm-and-send does not pay out yet", async () => {
    let sendQuery: string | null = null;
    server.use(
      http.post(api("/api/finance/statements/1/confirm"), ({ request }) => {
        sendQuery = new URL(request.url).searchParams.get("send");
        return HttpResponse.json(statement({ submitted: true, confirmed: false, status: 1 }));
      }),
    );
    const { user } = openStage("payout", {}, [TRANSACTION]);
    await screen.findByText("Mila Nowak");
    await user.click(screen.getByLabelText(/Ich habe die aufgeführten Überweisungen ausgeführt/));
    await user.click(screen.getByRole("button", { name: "Bestätigen & Beleg senden" }));
    const dialog = within(await screen.findByRole("dialog"));
    await user.click(dialog.getByRole("button", { name: "Bestätigen & senden" }));

    // Without a ``message`` from the server the SPA says it in its own words.
    expect(await screen.findByText("Deine Unterschrift ist erfasst.")).toBeInTheDocument();
    expect(sendQuery).toBe("true");
    expect(
      screen.queryByText("Abrechnung bestätigt und Beleg versendet."),
    ).not.toBeInTheDocument();
  });

  it("reports a refused confirmation", async () => {
    server.use(
      http.post(api("/api/finance/statements/1/confirm"), () =>
        HttpResponse.json({ detail: "Noch nicht bereit." }, { status: 422 }),
      ),
    );
    const { user } = openStage("payout", {}, [TRANSACTION]);
    await screen.findByText("Mila Nowak");
    await user.click(screen.getByLabelText(/Ich habe die aufgeführten Überweisungen ausgeführt/));
    await user.click(screen.getByRole("button", { name: "Nur bestätigen" }));
    expect(await screen.findByText("Noch nicht bereit.")).toBeInTheDocument();
  });

  /* --- gating and returning ----------------------------------------------- */

  it("locks the payout stage until the statement reconciles", async () => {
    openStage("payout", {
      is_valid: false,
      validity: 1,
      validity_display: "Die Buchungen passen nicht zu den Kosten.",
    });
    // The request for the locked stage falls back to the first one.
    expect(await screen.findByRole("heading", { name: "Ausgaben prüfen" })).toBeInTheDocument();
    expect(
      screen.getByText(/Auszahlen ist gesperrt: Die Buchungen passen nicht zu den Kosten\./),
    ).toBeInTheDocument();
  });

  it("hands the statement back to its author", async () => {
    let rejected = false;
    server.use(
      http.post(api("/api/finance/statements/1/reject"), () => {
        rejected = true;
        return HttpResponse.json(statement());
      }),
    );
    const { user } = openStage("expenses", { bills: [bill()] });

    await user.click(await screen.findByRole("button", { name: "Zurückgeben" }));
    await user.click(
      within(await screen.findByRole("dialog")).getByRole("button", { name: "Zurückgeben" }),
    );
    await waitFor(() => expect(rejected).toBe(true));
    expect(await screen.findByText("Abrechnung zurückgegeben.")).toBeInTheDocument();
  });

  it("walks forward and back through the stages", async () => {
    const { user } = openStage("expenses", { bills: [bill()] }, [TRANSACTION]);
    await user.click(await screen.findByRole("button", { name: "Weiter" }));
    expect(await screen.findByRole("heading", { name: "Buchungen" })).toBeInTheDocument();

    const nav = within(document.querySelector(".flow-nav") as HTMLElement);
    await user.click(nav.getByRole("button", { name: "Zurück" }));
    expect(await screen.findByRole("heading", { name: "Ausgaben prüfen" })).toBeInTheDocument();
  });

  it("returns to the statement's own page from Zurück", async () => {
    const { user } = openStage("expenses", { bills: [bill()] });
    await screen.findByRole("heading", { name: "Ausgaben prüfen" });
    const header = within(document.querySelector(".page-header") as HTMLElement);
    await user.click(header.getByRole("button", { name: "Zurück" }));
    expect(await screen.findByRole("button", { name: "Prüfen & auszahlen" })).toBeInTheDocument();
  });

  it("jumps directly between review stages from the rail", async () => {
    const { user } = openStage("expenses", { bills: [bill()] }, [TRANSACTION]);
    await screen.findByRole("heading", { name: "Ausgaben prüfen" });
    await user.click(await screen.findByRole("button", { name: /Buchungen/ }));
    expect(await screen.findByRole("heading", { name: "Buchungen" })).toBeInTheDocument();
  });

  it("names who submitted a statement that belongs to a trip", async () => {
    openStage("expenses", { submitted_by: { id: 7, name: "Hannah Beckers" } });
    expect(await screen.findByText("Eingereicht von Hannah Beckers")).toBeInTheDocument();
  });

  it("omits the submitted-by line for a statement without a trip", async () => {
    openStage("expenses", { excursion: null });
    await screen.findByRole("heading", { name: "Ausgaben prüfen" });
    expect(screen.queryByText(/Eingereicht von/)).not.toBeInTheDocument();
  });

  it("saves default values for a transaction that started with no amount, reference or ledger", async () => {
    const bare = { ...TRANSACTION, amount: null, reference: null, ledger: null };
    let patched: Record<string, unknown> | null = null;
    server.use(
      http.patch(api("/api/finance/transactions/20"), async ({ request }) => {
        patched = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json(TRANSACTION);
      }),
    );
    const { user } = openStage("bookings", {}, [bare]);
    await screen.findByText("Mila Nowak");
    await user.click(await screen.findByRole("button", { name: "Bearbeiten" }));
    await user.click(screen.getByRole("button", { name: "Speichern" }));

    await waitFor(() => expect(patched).not.toBeNull());
    expect(patched).toMatchObject({ amount: 0, reference: "", member_id: 9, ledger_id: null });
  });

  it("reassigns the recipient, reference and account while editing a booking", async () => {
    let patched: Record<string, unknown> | null = null;
    server.use(
      http.patch(api("/api/finance/transactions/20"), async ({ request }) => {
        patched = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json(TRANSACTION);
      }),
    );
    const { user } = openStage("bookings", {}, [{ ...TRANSACTION, ledger: null }]);
    await screen.findByText("Mila Nowak");
    await user.click(await screen.findByRole("button", { name: "Bearbeiten" }));

    const row = document.querySelector(".table-wrap tbody tr") as HTMLElement;
    const selects = within(row)
      .getAllByRole("button")
      .filter((b) => b.className.includes("ss-trigger"));
    await user.click(selects[0]);
    await user.click(dropdown().getByRole("button", { name: "Hannah Beckers" }));

    const reference = within(row).getByDisplayValue("Fahrtkosten");
    await user.clear(reference);
    await user.type(reference, "Materialkauf");

    await user.click(selects[1]);
    await user.click(dropdown().getByRole("button", { name: "Sektionskonto" }));

    await user.click(within(row).getByRole("button", { name: "Speichern" }));

    await waitFor(() => expect(patched).not.toBeNull());
    expect(patched).toMatchObject({ member_id: 7, reference: "Materialkauf", ledger_id: 2 });
  });

  it("omits the excursion clause in the empty bookings state without a trip", async () => {
    openStage("bookings", { excursion: null }, []);
    expect(await screen.findByText(/Noch keine Buchungen/)).toBeInTheDocument();
    expect(screen.queryByText(/sowie Entschädigung und Zuschüssen/)).not.toBeInTheDocument();
  });

  it("shows a dash for a payout row with no ledger assigned", async () => {
    openStage("payout", {}, [{ ...TRANSACTION, ledger: null }]);
    const row = (await screen.findByText("Mila Nowak")).closest(".payout-row") as HTMLElement;
    const ledgerSpan = row.querySelector(".payout-row-ledger") as HTMLElement;
    expect(ledgerSpan.textContent).toBe("—");
  });

  it("flags a zero-amount transaction instead of blaming the IBAN", async () => {
    openStage("payout", {}, [{ ...TRANSACTION, code: "", amount: 0 }]);
    const row = (await screen.findByText("Mila Nowak")).closest(".payout-row") as HTMLElement;
    expect(within(row).getByText("Betrag ist 0 €")).toBeInTheDocument();
  });
});

describe("statement detail — submitted and confirmed", () => {
  it("swaps editing for the review pipeline once submitted", async () => {
    useMe({ permissions: ["finance.process_statementsubmitted"] });
    detailReturns({ submitted: true, status: 1, status_display: "Eingereicht" });
    const { user } = renderRoute("/kompass/finance/statements/1");

    expect(await screen.findByRole("button", { name: "Prüfen & auszahlen" })).toBeInTheDocument();
    // A submitted statement is frozen: no inline editing, no delete, and the
    // draft's own flow is closed.
    expect(screen.queryByRole("button", { name: "Bearbeiten" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Löschen" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Weiter bearbeiten" })).not.toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Prüfen & auszahlen" }));
    expect(await screen.findByRole("heading", { name: "Ausgaben prüfen" })).toBeInTheDocument();
  });

  it("hides the review pipeline from someone who may not process statements", async () => {
    detailReturns({
      submitted: true,
      status: 1,
      status_display: "Eingereicht",
      permissions: denying("process"),
    });
    renderRoute("/kompass/finance/statements/1");

    expect(await screen.findByText("Eingereicht")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Prüfen & auszahlen" })).not.toBeInTheDocument();
  });

  it("points a handed-in statement at its approval record", async () => {
    // Not gated on the treasurer's permission, unlike the review pipeline:
    // what a statement is waiting for is what the person who handed it in most
    // wants to know, and the page's own actions are gated there.
    detailReturns({ submitted: true, status: 1, status_display: "Eingereicht" });
    server.use(
      http.get(api("/api/finance/statements/1/approval"), () =>
        HttpResponse.json({
          statement_id: 1,
          approved: false,
          may_approve: false,
          constraints: [],
          signatures: [],
          withdrawn_signatures: [],
        }),
      ),
    );
    const { user } = renderRoute("/kompass/finance/statements/1");

    await user.click(await screen.findByRole("button", { name: "Freigabe" }));
    expect(await screen.findByRole("heading", { name: "Freigabe" })).toBeInTheDocument();
  });

  it("does not offer the approval record for a draft", async () => {
    detailReturns();
    renderRoute("/kompass/finance/statements/1");
    await screen.findByText("Entwurf");
    expect(screen.queryByRole("button", { name: "Freigabe" })).not.toBeInTheDocument();
  });

  it("offers the summary PDF and an undo once confirmed", async () => {
    detailReturns({
      submitted: true,
      confirmed: true,
      status: 2,
      status_display: "Bezahlt",
      confirmed_by: { id: 8, name: "Tobias Werner" },
      confirmed_date: "2026-05-10",
    });
    const { user } = renderRoute("/kompass/finance/statements/1");

    expect(
      await screen.findByRole("button", { name: /Zusammenfassung \(PDF\)/ }),
    ).toBeInTheDocument();
    // Only one workflow action remains, so it is a plain button, not a menu.
    await waitFor(() =>
      expect(screen.getByRole("button", { name: "Bestätigung aufheben" })).toBeInTheDocument(),
    );
    await user.click(screen.getByRole("button", { name: "Bestätigung aufheben" }));
    expect(await screen.findByText(/Wirklich zurücksetzen\? Freigaben und die Übernahme der Belege verfallen/)).toBeInTheDocument();
  });

  it("groups two or more workflow actions into an Aktionen menu", async () => {
    // Confirmed but, unusually, not (yet) marked submitted: both "Bestätigung
    // aufheben" and "Löschen" apply, so there are two actions to group.
    detailReturns({ confirmed: true, submitted: false });
    const { user } = renderRoute("/kompass/finance/statements/1");

    const menu = await screen.findByRole("button", { name: "Aktionen ▾" });
    expect(screen.queryByRole("button", { name: "Bestätigung aufheben" })).not.toBeInTheDocument();
    await user.click(menu);
    expect(screen.getByRole("button", { name: "Bestätigung aufheben" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Löschen" })).toBeInTheDocument();
  });
});
