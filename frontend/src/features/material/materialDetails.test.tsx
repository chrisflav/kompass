import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { delay } from "msw";
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";

import { api, DEFAULT_ME, djangoValidation, http, HttpResponse, server, useMe } from "../../test/server";
import { currentUrl, renderHookWithApp, renderRoute } from "../../test/utils";
import { cartStorageKey, useCart } from "./cart";
import { addDays, errorText, isoToday, mediaUrl, partStatusLabel, productLabel, shortDate } from "./shared";

const TODAY = isoToday();
const TOMORROW = addDays(TODAY, 1);

const dropdown = () => within(document.querySelector(".ms-dropdown") as HTMLElement);
const dialog = async () => within(await screen.findByRole("dialog"));
/** The newest dialog: a confirmation opened over a form. */
const topDialog = () => {
  const all = screen.getAllByRole("dialog");
  return within(all[all.length - 1]);
};
/** The value (or, in edit mode, the control) of a row of a detail list. */
const cell = (label: string) =>
  within(screen.getByText(label, { selector: "dt" }).nextElementSibling as HTMLElement);

const TAGS = [
  { id: 1, name: "Hochtour" },
  { id: 2, name: "Höhle" },
];
const GROUPS = [{ id: 5, name: "Jugend", leiters: [] as { id: number; name: string }[] }];
const OWNER_GROUPS = [{ id: 6, name: "Hochtour" }];
const MEMBERS = [
  { id: 7, name: "Hannah Beckers" },
  { id: 8, name: "Peter Lustig" },
];
const LOCATIONS = [{ id: 3, name: "Griffwerk", address: "", opening_hours: "Di 18–20" }];

const ref = (id: number, name: string) => ({ id, name });

function part(id: number, overrides: Record<string, unknown> = {}) {
  return {
    id,
    label: `S${id}`,
    product_type: ref(10, "Bandschlinge 120 cm"),
    psa_id: null,
    serial_number: "",
    group: null,
    holder: null,
    location: ref(3, "Griffwerk"),
    status: "active",
    lent_until: null,
    ...overrides,
  };
}

const CARD = {
  id: 10,
  name: "Bandschlinge 120 cm",
  manufacturer: "Edelrid",
  product_group: "Schlingen",
  description: "",
  article_number: "",
  is_psa: true,
  photo: null,
  tags: [TAGS[0]],
  total: 4,
  available: 3,
  available_direct: 2,
  groups: [
    { id: null, name: "", available: 2, needs_approval: false },
    { id: 5, name: "Jugend", available: 1, needs_approval: true },
  ],
  sizes: [] as unknown[],
  sets: null as number | null,
  set_entries: [] as unknown[],
};

const size = (id: number, name: string, overrides: Record<string, unknown> = {}) => ({
  id,
  name,
  product_type: ref(11, "Friends"),
  quantity: 2,
  per_set: 1,
  group: null,
  location: null,
  position: id,
  available: 2,
  ...overrides,
});

const setEntry = (id: number, typeId: number, name: string, perSet: number, available: number) => ({
  id,
  product_type: ref(typeId, name),
  per_set: perSet,
  position: id,
  available,
});

const TYPE = {
  ...CARD,
  description: "Genähte Schlinge",
  article_number: "A-1",
  manual: "/media/material/manuals/schlinge.pdf" as string | null,
  usage_years: 10 as number | null,
  inspection_interval_days: 365,
  daily_rate: "1.50" as string | null,
  calendar: [
    { start: TOMORROW, end: TOMORROW, status: "confirmed", count: 2, borrower: ref(8, "Peter Lustig") },
  ] as unknown[],
  parts: [part(1), part(2, { holder: ref(8, "Peter Lustig"), location: null, lent_until: TOMORROW })] as unknown[],
  in_sets: [] as unknown[],
};

/** A type kept by size: the second size goes into no set and belongs to Jugend. */
const FRIENDS_TYPE = {
  ...TYPE,
  id: 11,
  name: "Friends",
  is_psa: false,
  tags: [],
  calendar: [],
  parts: [],
  sets: 1,
  sizes: [size(1, "1"), size(2, "2", { per_set: 0, group: ref(5, "Jugend"), location: ref(3, "Griffwerk") })],
};

/** A set of types; the wedge goes into it no times, so a set holds none. */
const SET_TYPE = {
  ...TYPE,
  id: 12,
  name: "Totem Satz",
  is_psa: false,
  tags: [],
  sets: 1,
  calendar: [],
  parts: [],
  retired_parts: [],
  set_entries: [setEntry(1, 13, "CAM 0.5", 1, 1), setEntry(2, 14, "CAM 1", 2, 3), setEntry(3, 15, "Keil", 0, 0)],
};

function partOut(overrides: Record<string, unknown> = {}) {
  return {
    ...part(1),
    psa_id: "E1351",
    label: "E1351",
    is_psa: true,
    note: "",
    photo: null,
    manufactured_on: "2024-01-01",
    buy_date: null,
    home_location: ref(3, "Griffwerk"),
    parent: null,
    components: [],
    retired_on: null,
    next_inspection: "2020-01-01",
    past_usage_period: true,
    inspections: [
      { id: 1, date: "2025-01-01", result: "ok", inspector: ref(7, "Hannah Beckers"), comment: "", photo: null },
    ],
    custody: [
      { id: 1, kind: "transfer", at: "2025-01-01T10:00:00Z", from_name: null, to_name: "Griffwerk", by: null },
    ],
    history: { loans: 0, reservations: 0, inspections: 1, handovers: 0 },
    reservations: [{ id: 4, start: TOMORROW, end: TOMORROW, status: "confirmed", borrower: ref(8, "Peter Lustig") }],
    ...overrides,
  };
}

function reservation(overrides: Record<string, unknown> = {}) {
  return {
    id: 20,
    borrower: ref(7, "Hannah Beckers"),
    start: TODAY,
    end: TOMORROW,
    status: "confirmed",
    note: "Kurs",
    created_at: "2026-01-01T10:00:00Z",
    lines: [{ product_type: ref(10, "Bandschlinge 120 cm"), count: 2 }],
    parts: [part(1), part(2)],
    sizes: [],
    approvals: [],
    decidable_groups: [],
    ...overrides,
  };
}

const checked = (overrides: Record<string, unknown> = {}) =>
  HttpResponse.json({ ok: true, problems: [], parts: [], sizes: [], approval_groups: [], ...overrides });

/** An error the API explains in words. */
const refused = (detail: string) => HttpResponse.json({ detail }, { status: 400 });

const CART_KEY = cartStorageKey(2);
const EMPTY_MINE = { held: [], held_sizes: [], reservations: [], to_decide: 0 };

beforeEach(() => {
  localStorage.removeItem(CART_KEY);
  server.use(
    http.get(api("/api/material/categories"), () => HttpResponse.json(TAGS)),
    http.get(api("/api/material/groups"), () => HttpResponse.json(OWNER_GROUPS)),
    http.get(api("/api/members/groups"), () => HttpResponse.json(GROUPS)),
    http.get(api("/api/material/recipients"), () => HttpResponse.json(MEMBERS)),
    http.get(api("/api/material/locations"), () => HttpResponse.json(LOCATIONS)),
    http.get(api("/api/material/types"), () => HttpResponse.json([CARD])),
    http.get(api("/api/material/types/10"), () => HttpResponse.json(TYPE)),
    http.get(api("/api/material/parts/1"), () => HttpResponse.json(partOut())),
    http.get(api("/api/material/parts/match"), () => HttpResponse.json([])),
    http.get(api("/api/material/reservations"), () => HttpResponse.json([])),
    http.get(api("/api/material/mine"), () => HttpResponse.json(EMPTY_MINE)),
    http.post(api("/api/material/reservations/check"), () => checked()),
  );
});

afterEach(() => {
  vi.restoreAllMocks();
});

// The workspace is a lazily loaded chunk; load it once up front so its cold
// import does not eat into the first test's budget for finding the page.
beforeAll(async () => {
  await import("../../kompassRoutes");
}, 60_000);

/** Once the user is known, their own cart is loaded and kept. */
const cartLoaded = () => waitFor(() => expect(localStorage.getItem(CART_KEY)).not.toBeNull());

/* --- the small helpers ------------------------------------------------------ */

describe("material — Hilfsfunktionen", () => {
  it("writes a missing date as a dash and keeps an absolute media URL", () => {
    expect(shortDate(null)).toBe("—");
    expect(shortDate("2001-02-03")).toBe("03.02.2001");
    expect(mediaUrl(null)).toBeUndefined();
    expect(mediaUrl("https://cdn.example.org/a.png")).toBe("https://cdn.example.org/a.png");
  });

  it("names an unknown status as it is, and any failure in words", () => {
    expect(partStatusLabel("retired")).toBe("ausgesondert");
    expect(partStatusLabel("lost")).toBe("lost");
    expect(errorText(new Error("kaputt"))).toBe("kaputt");
    expect(errorText("kaputt")).toBe("Ein Fehler ist aufgetreten.");
  });
});

/* --- type detail ------------------------------------------------------------ */

describe("material — Materialtyp bearbeiten", () => {
  it("shows what is not recorded as a dash and names every set the type is in", async () => {
    server.use(
      http.get(api("/api/material/types/10"), () =>
        HttpResponse.json({
          ...TYPE,
          description: "",
          article_number: "",
          usage_years: null,
          daily_rate: null,
          manual: null,
          parts: [],
          in_sets: [ref(12, "Totem Satz"), ref(16, "Kursset")],
        }),
      ),
    );
    renderRoute("/kompass/material/types/10");
    expect(await screen.findByRole("link", { name: "Kursset" })).toHaveAttribute("href", "/kompass/material/types/16");
    expect(cell("Teil von").getByText(/,/)).toBeInTheDocument();
    for (const label of ["Beschreibung", "Artikelnummer", "Nutzungsdauer (Jahre)", "Tagessatz", "Gebrauchsanleitung"]) {
      expect(cell(label).getByText("—")).toBeInTheDocument();
    }
  });

  it("saves every field of the type with its manual, and shows what the server refuses", async () => {
    useMe({ permissions: ["equipment.manage_inventory"] });
    const patches: unknown[] = [];
    let manuals = 0;
    server.use(
      http.get(api("/api/material/types/10"), () =>
        HttpResponse.json({ ...TYPE, usage_years: null, daily_rate: null, manual: null }),
      ),
      http.patch(api("/api/material/types/10"), async ({ request }) => {
        patches.push(await request.json());
        return patches.length === 1 ? djangoValidation({ name: ["Den Namen gibt es schon."] }) : HttpResponse.json(TYPE);
      }),
      http.post(api("/api/material/types/10/manual"), () => {
        manuals += 1;
        // The first upload fails with a page that is not JSON.
        return manuals === 1 ? new HttpResponse("kaputt", { status: 400 }) : HttpResponse.json(TYPE);
      }),
    );
    const { user } = renderRoute("/kompass/material/types/10");
    await screen.findByText("Genähte Schlinge");
    await user.click(screen.getByRole("button", { name: "Aktionen ▾" }));
    await user.click(screen.getByRole("button", { name: "Bearbeiten" }));

    const description = cell("Beschreibung").getByRole("textbox");
    await user.clear(description);
    await user.type(description, "Lang");
    await user.clear(screen.getByDisplayValue("365"));
    await user.click(cell("PSA").getByRole("checkbox"));
    // Only PSA is inspected: the interval goes with it (taxis #689).
    expect(screen.queryByText("Prüfintervall (Tage)")).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Hochtour entfernen" }));
    await user.upload(
      screen.getByLabelText("Gebrauchsanleitung (PDF)"),
      new File(["%PDF"], "anleitung.pdf", { type: "application/pdf" }),
    );

    await user.click(screen.getByRole("button", { name: "Speichern" }));
    expect(await screen.findAllByText("Den Namen gibt es schon.")).not.toHaveLength(0);
    expect(patches[0]).toEqual({
      name: "Bandschlinge 120 cm",
      manufacturer: "Edelrid",
      product_group: "Schlingen",
      description: "Lang",
      is_psa: false,
      article_number: "A-1",
      // Left empty: no usage period and no rate; not PSA, so no interval.
      usage_years: null,
      inspection_interval_days: null,
      daily_rate: null,
      tags: [],
    });

    await user.click(screen.getByRole("button", { name: "Speichern" }));
    expect(await screen.findByText("Die Anfrage ist fehlgeschlagen (Fehler 400).")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Speichern" })).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Speichern" }));
    expect(await screen.findByText("Gespeichert.")).toBeInTheDocument();
    expect(manuals).toBe(2);
    await waitFor(() => expect(screen.queryByRole("button", { name: "Speichern" })).not.toBeInTheDocument());

    // Editing can be left without saving.
    await user.click(screen.getByRole("button", { name: "Aktionen ▾" }));
    await user.click(screen.getByRole("button", { name: "Bearbeiten" }));
    await user.click(screen.getByRole("button", { name: "Abbrechen" }));
    expect(screen.queryByRole("button", { name: "Speichern" })).not.toBeInTheDocument();
  });

  it("opens a piece or a retired one from the list, and shows a booking without borrower", async () => {
    server.use(
      http.get(api("/api/material/types/10"), () =>
        HttpResponse.json({
          ...TYPE,
          calendar: [{ start: TOMORROW, end: TOMORROW, status: "requested", count: 1, borrower: null }],
          parts: [part(1, { group: ref(5, "Jugend") })],
          retired_parts: [part(7, { status: "retired" })],
        }),
      ),
      http.get(api("/api/material/parts/7"), () =>
        HttpResponse.json(partOut({ id: 7, label: "S7", psa_id: null, status: "retired" })),
      ),
    );
    const { user, unmount } = renderRoute("/kompass/material/types/10?tab=calendar");
    expect(await screen.findByText("angefragt")).toBeInTheDocument();
    expect(screen.getByRole("cell", { name: "—" })).toBeInTheDocument();
    await user.click(screen.getByRole("tab", { name: "Teile (1)" }));
    expect(screen.getByRole("cell", { name: "Jugend" })).toBeInTheDocument();
    await user.click(screen.getByText("S1"));
    await waitFor(() => expect(currentUrl()).toBe("/kompass/material/parts/1"));
    unmount();

    const second = renderRoute("/kompass/material/types/10?tab=parts");
    await second.user.click(await screen.findByText("S7"));
    await waitFor(() => expect(currentUrl()).toBe("/kompass/material/parts/7"));
  });

  it("goes back, reports a deficit for the type, and says when it cannot be deleted", async () => {
    useMe({ permissions: ["equipment.manage_inventory"] });
    const back = vi.spyOn(window.history, "back").mockImplementation(() => {});
    server.use(http.delete(api("/api/material/types/10"), () => refused("Es sind noch Teile verliehen.")));
    const { user } = renderRoute("/kompass/material/types/10");
    await screen.findByText("Genähte Schlinge");
    await user.click(screen.getByRole("button", { name: "Zurück" }));
    expect(back).toHaveBeenCalled();

    await user.click(screen.getByRole("button", { name: "Aktionen ▾" }));
    await user.click(screen.getByRole("button", { name: "Defizit melden" }));
    const d = await dialog();
    expect(d.getByText("Bandschlinge 120 cm")).toBeInTheDocument();
    expect(d.getByLabelText("Gebraucht ab")).toHaveValue(TODAY);
    await user.click(d.getByRole("button", { name: "Abbrechen" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());

    await user.click(screen.getByRole("button", { name: "Aktionen ▾" }));
    await user.click(screen.getByRole("button", { name: "Löschen" }));
    await user.click((await dialog()).getByRole("button", { name: "Löschen" }));
    expect(await screen.findByText("Es sind noch Teile verliehen.")).toBeInTheDocument();
    expect(currentUrl()).toBe("/kompass/material/types/10");
  });

  it("adds pieces without IDs to a group and a place, and shows what the server refuses", async () => {
    useMe({ permissions: ["equipment.manage_inventory"] });
    const bodies: unknown[] = [];
    server.use(
      http.get(api("/api/material/types/10"), () => HttpResponse.json({ ...TYPE, is_psa: false })),
      http.post(api("/api/material/parts"), async ({ request }) => {
        bodies.push(await request.json());
        return bodies.length === 1
          ? djangoValidation({ serial_number: ["Die Seriennummer gibt es schon."] })
          : HttpResponse.json([part(9), part(10)]);
      }),
    );
    const { user } = renderRoute("/kompass/material/types/10");
    await screen.findByText("Genähte Schlinge");
    await user.click(screen.getByRole("button", { name: "Aktionen ▾" }));
    await user.click(screen.getByRole("button", { name: "Teile hinzufügen" }));
    const d = await dialog();
    await user.type(d.getByLabelText("Seriennummer 1"), "SN-1");
    await user.click(d.getByRole("button", { name: "Gehört 1" }));
    await user.click(dropdown().getByRole("button", { name: "Jugend" }));
    await user.click(d.getByRole("button", { name: "Stammort 1" }));
    await user.click(dropdown().getByRole("button", { name: "Griffwerk" }));
    await user.click(d.getByRole("button", { name: "Anlegen" }));
    expect(await d.findByText("Seriennummer: Die Seriennummer gibt es schon.")).toBeInTheDocument();
    expect(bodies[0]).toEqual({
      product_type: 10,
      // Each row is one piece.
      count: 1,
      group: 5,
      home_location: 3,
      psa_id: null,
      serial_number: "SN-1",
      manufactured_on: null,
      buy_date: null,
      note: "",
      parent: null,
    });
    await user.click(d.getByRole("button", { name: "Anlegen" }));
    expect(await screen.findByText("2 Teile angelegt.")).toBeInTheDocument();
  });

  it("adds PSA pieces row by row, each new row copying the one before but its IDs", async () => {
    useMe({ permissions: ["equipment.manage_inventory"] });
    const bodies: Record<string, unknown>[] = [];
    server.use(
      http.post(api("/api/material/parts"), async ({ request }) => {
        const body = (await request.json()) as Record<string, unknown>;
        bodies.push(body);
        return body.psa_id === "E3"
          ? djangoValidation({ psa_id: ["Die PSA-ID gibt es schon."] })
          : HttpResponse.json([part(bodies.length)]);
      }),
    );
    const { user } = renderRoute("/kompass/material/types/10");
    await screen.findByText("Genähte Schlinge");
    await user.click(screen.getByRole("button", { name: "Aktionen ▾" }));
    await user.click(screen.getByRole("button", { name: "Teile hinzufügen" }));
    const d = await dialog();
    // A PSA type asks for the PSA ID and the manufacturing date, and says so.
    expect(d.getByText("Eine neue Zeile übernimmt alles bis auf PSA-ID und Seriennummer.")).toBeInTheDocument();
    expect(d.getByText("Felder mit * sind Pflicht, alle anderen freiwillig.")).toBeInTheDocument();
    expect(d.getByRole("columnheader", { name: "PSA-ID *" })).toBeInTheDocument();
    expect(d.getByRole("columnheader", { name: "Herstellungsdatum *" })).toBeInTheDocument();
    expect(d.getByRole("columnheader", { name: "Seriennummer" })).toBeInTheDocument();
    expect(d.getByLabelText("PSA-ID 1")).toHaveAttribute("aria-required", "true");
    await user.type(d.getByLabelText("PSA-ID 1"), "E2");
    fireEvent.change(d.getByLabelText("Herstellungsdatum 1"), { target: { value: "2025-06-01" } });
    await user.type(d.getByLabelText("Seriennummer 1"), "SN-2");
    fireEvent.change(d.getByLabelText("Kaufdatum 1"), { target: { value: "2026-03-01" } });
    await user.click(d.getByRole("button", { name: "Gehört 1" }));
    await user.click(dropdown().getByRole("button", { name: "Jugend" }));
    await user.click(d.getByRole("button", { name: "+ Zeile" }));
    expect(d.getByLabelText("PSA-ID 2")).toHaveValue("");
    expect(d.getByLabelText("Seriennummer 2")).toHaveValue("");
    expect(d.getByLabelText("Kaufdatum 2")).toHaveValue("2026-03-01");
    expect(d.getByRole("button", { name: "Gehört 2" })).toHaveTextContent("Jugend");
    await user.type(d.getByLabelText("PSA-ID 2"), "E3");
    await user.click(d.getByRole("button", { name: "+ Zeile" }));
    await user.click(d.getByRole("button", { name: "Zeile 3 entfernen" }));
    expect(d.queryByLabelText("PSA-ID 3")).not.toBeInTheDocument();

    // The first row is made, the second refused: only the second stays.
    await user.click(d.getByRole("button", { name: "Anlegen" }));
    expect(await d.findByText("PSA-ID: Die PSA-ID gibt es schon.")).toBeInTheDocument();
    expect(screen.getByText(/1 Teil angelegt, dann abgelehnt/)).toBeInTheDocument();
    expect(bodies).toHaveLength(2);
    expect(bodies[0]).toMatchObject({ psa_id: "E2", serial_number: "SN-2", buy_date: "2026-03-01", group: 5, count: 1 });
    expect(bodies[1]).toMatchObject({ psa_id: "E3", serial_number: "", buy_date: "2026-03-01", group: 5 });
    expect(d.getByLabelText("PSA-ID 1")).toHaveValue("E3");
    expect(d.queryByLabelText("PSA-ID 2")).not.toBeInTheDocument();
    expect(d.getByLabelText("PSA-ID 1")).toHaveAttribute("aria-invalid", "true");

    await user.clear(d.getByLabelText("PSA-ID 1"));
    await user.type(d.getByLabelText("PSA-ID 1"), "E4");
    await user.click(d.getByRole("button", { name: "Anlegen" }));
    expect(await screen.findByText("Teil angelegt.")).toBeInTheDocument();
    expect(bodies[2]).toMatchObject({ psa_id: "E4" });
  });

  it("sends nothing while a PSA row lacks what it needs or repeats an ID", async () => {
    useMe({ permissions: ["equipment.manage_inventory"] });
    const bodies: unknown[] = [];
    server.use(
      http.post(api("/api/material/parts"), async ({ request }) => {
        bodies.push(await request.json());
        return HttpResponse.json([part(bodies.length)]);
      }),
    );
    const { user } = renderRoute("/kompass/material/types/10");
    await screen.findByText("Genähte Schlinge");
    await user.click(screen.getByRole("button", { name: "Aktionen ▾" }));
    await user.click(screen.getByRole("button", { name: "Teile hinzufügen" }));
    const d = await dialog();
    await user.type(d.getByLabelText("PSA-ID 1"), "E7");
    await user.click(d.getByRole("button", { name: "+ Zeile" }));
    await user.type(d.getByLabelText("PSA-ID 2"), "e7");
    await user.click(d.getByRole("button", { name: "Anlegen" }));
    expect(await screen.findByText("Bitte die markierten Felder prüfen. Es wurde nichts angelegt.")).toBeInTheDocument();
    expect(bodies).toHaveLength(0);
    expect(d.getAllByText("Herstellungsdatum: Pflichtfeld.")).toHaveLength(2);
    expect(d.getByText("PSA-ID: steht schon in Zeile 1.")).toBeInTheDocument();
    expect(d.getByLabelText("PSA-ID 2")).toHaveAttribute("aria-invalid", "true");
    // The field points at its message.
    expect(d.getByLabelText("PSA-ID 2")).toHaveAccessibleDescription("PSA-ID: steht schon in Zeile 1.");
    expect(d.getByLabelText("PSA-ID 1")).not.toHaveAttribute("aria-invalid");
    // Fixing a field takes its message away.
    await user.clear(d.getByLabelText("PSA-ID 2"));
    expect(d.getByLabelText("PSA-ID 2")).not.toHaveAttribute("aria-invalid");
    await user.type(d.getByLabelText("PSA-ID 2"), "E8");
    fireEvent.change(d.getByLabelText("Herstellungsdatum 1"), { target: { value: "2025-06-01" } });
    fireEvent.change(d.getByLabelText("Herstellungsdatum 2"), { target: { value: "2025-06-01" } });
    expect(d.queryByText(/Pflichtfeld/)).not.toBeInTheDocument();
    await user.click(d.getByRole("button", { name: "Anlegen" }));
    expect(await screen.findByText("2 Teile angelegt.")).toBeInTheDocument();
    expect(bodies).toMatchObject([{ psa_id: "E7" }, { psa_id: "E8" }]);
  });

  it("offers non-PSA pieces an optional ID, one piece per row", async () => {
    useMe({ permissions: ["equipment.manage_inventory"] });
    const bodies: unknown[] = [];
    server.use(
      http.get(api("/api/material/types/10"), () => HttpResponse.json({ ...TYPE, is_psa: false })),
      http.post(api("/api/material/parts"), async ({ request }) => {
        bodies.push(await request.json());
        return HttpResponse.json([part(bodies.length)]);
      }),
    );
    const { user } = renderRoute("/kompass/material/types/10");
    await screen.findByText("Genähte Schlinge");
    await user.click(screen.getByRole("button", { name: "Aktionen ▾" }));
    await user.click(screen.getByRole("button", { name: "Teile hinzufügen" }));
    const d = await dialog();
    // Not PSA: an optional ID, and no count. Nothing is required.
    expect(d.getByText("Alle Felder sind freiwillig.")).toBeInTheDocument();
    expect(d.getByLabelText("ID 1")).not.toHaveAttribute("aria-required");
    expect(d.queryByLabelText("PSA-ID 1")).not.toBeInTheDocument();
    expect(d.queryByLabelText("Anzahl 1")).not.toBeInTheDocument();
    expect(d.getByText("Eine neue Zeile übernimmt alles bis auf ID und Seriennummer.")).toBeInTheDocument();
    await user.type(d.getByLabelText("ID 1"), "C08-1");
    await user.click(d.getByRole("button", { name: "+ Zeile" }));
    expect(d.getByLabelText("ID 2")).toHaveValue("");
    await user.click(d.getByRole("button", { name: "Anlegen" }));
    await waitFor(() => expect(bodies).toHaveLength(2));
    expect(bodies[0]).toMatchObject({ psa_id: "C08-1", count: 1 });
    expect(bodies[1]).toMatchObject({ psa_id: null, count: 1 });
  });

  it("puts a set of sizes in the cart without those that go into no set", async () => {
    server.use(http.get(api("/api/material/types/11"), () => HttpResponse.json(FRIENDS_TYPE)));
    const { user } = renderRoute("/kompass/material/types/11");
    await user.click(await screen.findByRole("button", { name: "Satz in den Korb" }));
    await user.click(screen.getByRole("button", { name: "Satz in den Korb" }));
    expect(screen.getByLabelText("Anzahl Friends 1")).toHaveValue(2);
    expect(screen.queryByLabelText("Anzahl Friends 2")).not.toBeInTheDocument();
    await user.click(screen.getByRole("tab", { name: "Größen (2)" }));
    // Size 2 goes into no set, and belongs to Jugend.
    const row = within(screen.getByRole("cell", { name: "Jugend" }).closest("tr") as HTMLElement);
    expect(row.getByRole("cell", { name: "—" })).toBeInTheDocument();
  });

  it("edits a size's owner and place, adds one, and says when the server refuses", async () => {
    useMe({ permissions: ["equipment.manage_inventory"] });
    const calls: { patch?: unknown; post?: unknown } = {};
    server.use(
      http.get(api("/api/material/types/11"), () => HttpResponse.json(FRIENDS_TYPE)),
      http.patch(api("/api/material/sizes/2"), async ({ request }) => {
        calls.patch = await request.json();
        return djangoValidation({ quantity: ["Mindestens eins."] });
      }),
      http.delete(api("/api/material/sizes/2"), () => refused("Die Größe ist verliehen.")),
      http.post(api("/api/material/types/11/sizes"), async ({ request }) => {
        calls.post = await request.json();
        return HttpResponse.json(size(3, "3"));
      }),
    );
    const { user } = renderRoute("/kompass/material/types/11?tab=sizes");
    await user.click(await screen.findByRole("cell", { name: "Jugend" }));
    let d = await dialog();
    await user.clear(d.getByLabelText("Bestand"));
    await user.clear(d.getByLabelText("Davon im Satz"));
    await user.click(d.getByRole("button", { name: "Gehört" }));
    await user.click(dropdown().getByRole("button", { name: "der Sektion" }));
    await user.click(d.getByRole("button", { name: "Speichern" }));
    expect(await d.findByText("Mindestens eins.")).toBeInTheDocument();
    expect(calls.patch).toEqual({ name: "2", quantity: 0, per_set: 0, group: null, location: 3 });

    await user.click(d.getByRole("button", { name: "Löschen" }));
    await user.click(topDialog().getByRole("button", { name: "Löschen" }));
    expect(await screen.findByText("Die Größe ist verliehen.")).toBeInTheDocument();
    await user.click(d.getByRole("button", { name: "Abbrechen" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());

    await user.click(screen.getByRole("button", { name: "Größe hinzufügen" }));
    d = await dialog();
    await user.type(d.getByLabelText("Größe"), "3");
    await user.click(d.getByRole("button", { name: "Gehört" }));
    await user.click(dropdown().getByRole("button", { name: "Jugend" }));
    await user.click(d.getByRole("button", { name: "Ort" }));
    await user.click(dropdown().getByRole("button", { name: "Griffwerk" }));
    await user.click(d.getByRole("button", { name: "Speichern" }));
    await waitFor(() =>
      expect(calls.post).toEqual({ name: "3", quantity: 1, per_set: 1, group: 5, location: 3, position: 3 }),
    );
  });

  it("puts a set in the cart without the types it holds none of", async () => {
    server.use(http.get(api("/api/material/types/12"), () => HttpResponse.json(SET_TYPE)));
    const { user } = renderRoute("/kompass/material/types/12");
    await user.click(await screen.findByRole("button", { name: "Satz in den Korb" }));
    expect(screen.getByLabelText("Anzahl CAM 1")).toHaveValue(2);
    expect(screen.queryByLabelText("Anzahl Keil")).not.toBeInTheDocument();
  });

  it("changes the types of a set, shows what the server refuses, and follows a type's link", async () => {
    useMe({ permissions: ["equipment.manage_inventory"] });
    const calls: { post?: unknown; patch?: unknown } = {};
    server.use(
      http.get(api("/api/material/types/12"), () => HttpResponse.json(SET_TYPE)),
      http.get(api("/api/material/types/14"), () => HttpResponse.json({ ...TYPE, id: 14, name: "CAM 1" })),
      http.get(api("/api/material/types"), () => HttpResponse.json([CARD])),
      http.post(api("/api/material/types/12/set-entries"), async ({ request }) => {
        calls.post = await request.json();
        return djangoValidation({ product_type: ["Schon im Satz."] });
      }),
      http.patch(api("/api/material/set-entries/2"), async ({ request }) => {
        calls.patch = await request.json();
        return HttpResponse.json(setEntry(2, 14, "CAM 1", 1, 3));
      }),
      http.delete(api("/api/material/set-entries/2"), () => refused("Der Satz ist reserviert.")),
    );
    const { user } = renderRoute("/kompass/material/types/12?tab=set");
    await user.click(await screen.findByRole("button", { name: "Produkt hinzufügen" }));
    let d = await dialog();
    await user.click(d.getByRole("button", { name: "Produkt" }));
    await user.click(await waitFor(() => dropdown().getByRole("button", { name: /Bandschlinge 120 cm/ })));
    await user.clear(d.getByLabelText("Im Satz"));
    await user.click(d.getByRole("button", { name: "Speichern" }));
    expect(await d.findByText("Schon im Satz.")).toBeInTheDocument();
    expect(calls.post).toEqual({ product_type: 10, per_set: 0, position: 4 });
    await user.click(d.getByRole("button", { name: "Abbrechen" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());

    await user.click(screen.getByRole("cell", { name: "3" }));
    d = await dialog();
    await user.click(d.getByRole("button", { name: "Herausnehmen" }));
    await user.click(topDialog().getByRole("button", { name: "Herausnehmen" }));
    expect(await screen.findByText("Der Satz ist reserviert.")).toBeInTheDocument();
    await user.clear(d.getByLabelText("Im Satz"));
    await user.click(d.getByRole("button", { name: "Speichern" }));
    await waitFor(() => expect(calls.patch).toEqual({ per_set: 0 }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());

    // A type's link leads to it, without opening its entry.
    await user.click(screen.getByRole("link", { name: "CAM 1" }));
    await waitFor(() => expect(currentUrl()).toBe("/kompass/material/types/14"));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });
});

/* --- part detail ------------------------------------------------------------ */

describe("material — Teil im Detail", () => {
  it("shows a piece with little on record, and an unknown status as it is", async () => {
    server.use(
      http.get(api("/api/material/parts/1"), () =>
        HttpResponse.json(
          partOut({
            psa_id: null,
            label: "S1",
            status: "lost",
            photo: "https://cdn.example.org/s1.png",
            next_inspection: null,
            past_usage_period: false,
            home_location: null,
            inspections: [
              { id: 2, date: "2025-02-01", result: "retired", inspector: null, comment: "Mantel durch", photo: "/media/i.png" },
            ],
            custody: [
              { id: 2, kind: "lost", at: "2025-02-01T10:00:00Z", from_name: "Griffwerk", to_name: null, by: ref(7, "Hannah Beckers") },
            ],
            reservations: [{ id: 5, start: TOMORROW, end: TOMORROW, status: "parked", borrower: ref(8, "Peter Lustig") }],
          }),
        ),
      ),
    );
    const { user } = renderRoute("/kompass/material/parts/1");
    const zoom = await screen.findByRole("button", { name: "Foto vergrößern" });
    expect(zoom.querySelector("img")).toHaveAttribute("src", "https://cdn.example.org/s1.png");
    expect(cell("Status").getByText("lost")).toBeInTheDocument();
    expect(cell("Nächste Prüfung").getByText("—")).toBeInTheDocument();
    expect(cell("Stammort").getByText("—")).toBeInTheDocument();
    await user.click(screen.getByRole("tab", { name: "Reservierungen" }));
    expect(screen.getByText("parked")).toBeInTheDocument();
    await user.click(screen.getByRole("tab", { name: "Prüfungen" }));
    expect(screen.getByText("ausgesondert")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "ansehen" })).toHaveAttribute("href", expect.stringContaining("/media/i.png"));
    await user.click(screen.getByRole("tab", { name: "Verlauf" }));
    expect(screen.getByRole("cell", { name: "lost" })).toBeInTheDocument();
    expect(screen.getByRole("cell", { name: "Hannah Beckers" })).toBeInTheDocument();
  });

  it("saves a piece's owner, home and cleared dates, and leaves editing on Abbrechen", async () => {
    server.use(
      // Not a member: holds nothing.
      http.get(api("/api/members/me"), () =>
        HttpResponse.json({ ...DEFAULT_ME, member_id: null, permissions: ["equipment.manage_inventory"] }),
      ),
      http.get(api("/api/material/parts/1"), () => HttpResponse.json(partOut({ psa_id: null, home_location: null }))),
    );
    let body: unknown = null;
    server.use(
      http.patch(api("/api/material/parts/1"), async ({ request }) => {
        body = await request.json();
        return HttpResponse.json(partOut());
      }),
    );
    const { user } = renderRoute("/kompass/material/parts/1");
    await user.click(await screen.findByRole("button", { name: "Aktionen ▾" }));
    await user.click(screen.getByRole("button", { name: "Bearbeiten" }));
    await user.click(screen.getByRole("button", { name: "Abbrechen" }));
    expect(screen.queryByRole("button", { name: "Speichern" })).not.toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Aktionen ▾" }));
    await user.click(screen.getByRole("button", { name: "Bearbeiten" }));
    await user.click(cell("Gehört").getByRole("button"));
    await user.click(await waitFor(() => dropdown().getByRole("button", { name: "Jugend" })));
    await user.click(cell("Stammort").getByRole("button"));
    await user.click(await waitFor(() => dropdown().getByRole("button", { name: "Griffwerk" })));
    fireEvent.change(cell("Herstellungsdatum").getByDisplayValue("2024-01-01"), { target: { value: "" } });
    await user.click(screen.getByRole("button", { name: "Speichern" }));
    await waitFor(() =>
      expect(body).toEqual({
        group: 5,
        psa_id: "",
        serial_number: "",
        manufactured_on: null,
        buy_date: null,
        note: "",
        home_location: 3,
      }),
    );
  });

  it("says when a new photo or deleting a piece without history fails", async () => {
    useMe({ permissions: ["equipment.manage_inventory"] });
    server.use(
      http.get(api("/api/material/parts/1"), () => HttpResponse.json(partOut({ history: null }))),
      http.post(api("/api/material/parts/1/photo"), () => refused("Das ist kein Bild.")),
      http.delete(api("/api/material/parts/1"), () => refused("Das Teil ist reserviert.")),
    );
    const { user } = renderRoute("/kompass/material/parts/1");
    await user.click(await screen.findByRole("button", { name: "Aktionen ▾" }));
    await user.click(screen.getByRole("button", { name: "Bearbeiten" }));
    await user.upload(screen.getByLabelText("Foto hochladen"), new File(["x"], "a.txt", { type: "image/png" }));
    expect(await screen.findByText("Das ist kein Bild.")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Abbrechen" }));

    await user.click(screen.getByRole("button", { name: "Aktionen ▾" }));
    await user.click(screen.getByRole("button", { name: "Löschen" }));
    const d = await dialog();
    // Without a history on record, it is asked plainly.
    expect(d.getByText("Teil löschen?")).toBeInTheDocument();
    await user.click(d.getByRole("button", { name: "Löschen" }));
    expect(await screen.findByText("Das Teil ist reserviert.")).toBeInTheDocument();
    expect(currentUrl()).toBe("/kompass/material/parts/1");
  });

  it("tells a set's own PSA-ID from its components' (taxis #694)", async () => {
    server.use(
      http.get(api("/api/material/parts/1"), () =>
        HttpResponse.json(partOut({ components: [part(3, { label: "K7" }), part(4, { label: "K8" })] })),
      ),
    );
    renderRoute("/kompass/material/parts/1");
    expect(await screen.findByText("Eigene PSA-ID")).toBeInTheDocument();
    expect(screen.queryByText("PSA-ID")).not.toBeInTheDocument();
    expect(screen.getByText("IDs der Bestandteile")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Bandschlinge 120 cm K7" })).toHaveAttribute(
      "href",
      "/kompass/material/parts/3",
    );
    expect(screen.getByRole("link", { name: "Bandschlinge 120 cm K8" })).toBeInTheDocument();
  });

  it("names the PSA-ID plainly on a piece without components", async () => {
    server.use(http.get(api("/api/material/parts/1"), () => HttpResponse.json(partOut())));
    renderRoute("/kompass/material/parts/1");
    expect(await screen.findByText("PSA-ID")).toBeInTheDocument();
    expect(screen.queryByText("IDs der Bestandteile")).not.toBeInTheDocument();
  });

  it("says when a piece cannot be taken out or built in", async () => {
    useMe({ permissions: ["equipment.manage_inventory"] });
    server.use(
      http.get(api("/api/material/parts/1"), () => HttpResponse.json(partOut({ components: [part(3)] }))),
      http.patch(api("/api/material/parts/3"), () => refused("S3 ist verliehen.")),
      http.get(api("/api/material/parts"), () =>
        HttpResponse.json([part(5, { product_type: ref(12, "Karabiner") })]),
      ),
      http.patch(api("/api/material/parts/5"), async () => {
        await delay(150);
        return refused("S5 steckt schon in einem Satz.");
      }),
    );
    const { user } = renderRoute("/kompass/material/parts/1");
    await user.click(await screen.findByRole("tab", { name: "Bestandteile" }));
    await user.click(screen.getByRole("button", { name: "Bandschlinge 120 cm S3 ausbauen" }));
    expect(await screen.findByText("S3 ist verliehen.")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Aktionen ▾" }));
    await user.click(screen.getByRole("button", { name: "Teil einbauen" }));
    const d = await dialog();
    await user.type(d.getByLabelText("Teil suchen"), "Kara");
    await user.click(await d.findByRole("button", { name: "Karabiner S5 einbauen" }));
    expect(await screen.findByText("S5 steckt schon in einem Satz.")).toBeInTheDocument();
    // The search stays open to pick another.
    expect(d.getByLabelText("Teil suchen")).toHaveValue("Kara");
  });

  it("retires a piece by an inspection with a photo, after a failed try", async () => {
    useMe({ permissions: ["equipment.manage_inventory"] });
    let tries = 0;
    let fields: { result?: string; date?: string; photo?: boolean } = {};
    server.use(
      http.post(api("/api/material/parts/1/inspections"), async ({ request }) => {
        tries += 1;
        const data = await request.formData();
        fields = {
          result: String(data.get("result")),
          date: String(data.get("date")),
          photo: data.get("photo") instanceof File,
        };
        return tries === 1 ? new HttpResponse("kaputt", { status: 400 }) : HttpResponse.json({});
      }),
    );
    const { user } = renderRoute("/kompass/material/parts/1");
    await user.click(await screen.findByRole("button", { name: "Aktionen ▾" }));
    await user.click(screen.getByRole("button", { name: "Prüfung eintragen" }));
    const d = await dialog();
    expect(d.queryByText(/kann nicht mehr verliehen werden/)).not.toBeInTheDocument();
    await user.click(d.getByRole("button", { name: "Ergebnis" }));
    await user.click(dropdown().getByRole("button", { name: "aussondern" }));
    expect(d.getByText("Ein ausgesondertes Teil kann nicht mehr verliehen werden.")).toBeInTheDocument();
    fireEvent.change(d.getByLabelText("Datum"), { target: { value: "2026-01-02" } });
    await user.upload(d.getByLabelText("Foto"), new File(["x"], "riss.png", { type: "image/png" }));
    await user.click(d.getByRole("button", { name: "Eintragen" }));
    expect(await screen.findByText("Die Anfrage ist fehlgeschlagen (Fehler 400).")).toBeInTheDocument();
    await user.click(d.getByRole("button", { name: "Eintragen" }));
    expect(await screen.findByText("Teil ausgesondert.")).toBeInTheDocument();
    expect(fields).toEqual({ result: "retired", date: "2026-01-02", photo: true });
  });

  it("retires a piece that is not PSA without an inspection, after a failed try", async () => {
    // taxis #689: only PSA is inspected; other material is retired directly.
    useMe({ permissions: ["equipment.manage_inventory"] });
    let tries = 0;
    server.use(
      http.get(api("/api/material/parts/1"), () =>
        HttpResponse.json(
          partOut({ is_psa: false, psa_id: null, label: "S1", inspections: [], history: { loans: 1, reservations: 0, inspections: 0, handovers: 0 } }),
        ),
      ),
      http.post(api("/api/material/parts/1/retire"), () => {
        tries += 1;
        return tries === 1 ? refused("Gerade nicht.") : HttpResponse.json(partOut({ status: "retired" }));
      }),
    );
    const { user } = renderRoute("/kompass/material/parts/1");
    await user.click(await screen.findByRole("button", { name: "Aktionen ▾" }));
    expect(screen.queryByRole("button", { name: "Prüfung eintragen" })).not.toBeInTheDocument();
    expect(screen.queryByRole("tab", { name: "Prüfungen" })).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Löschen" }));
    let d = await dialog();
    expect(d.getByText(/sondere es besser aus\./)).toBeInTheDocument();
    await user.click(d.getByRole("button", { name: "Abbrechen" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());

    await user.click(screen.getByRole("button", { name: "Aktionen ▾" }));
    await user.click(screen.getByRole("button", { name: "Aussondern" }));
    d = await dialog();
    expect(d.getByText(/gehört niemandem mehr/)).toBeInTheDocument();
    await user.click(d.getByRole("button", { name: "Aussondern" }));
    expect(await screen.findByText("Gerade nicht.")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Aktionen ▾" }));
    await user.click(screen.getByRole("button", { name: "Aussondern" }));
    d = await dialog();
    await user.click(d.getByRole("button", { name: "Aussondern" }));
    expect(await screen.findByText("Teil ausgesondert.")).toBeInTheDocument();
    expect(tries).toBe(2);
  });

  it("offers checking a piece that is not PSA only when it came back damaged", async () => {
    useMe({ permissions: ["equipment.manage_inventory"] });
    server.use(
      http.get(api("/api/material/parts/1"), () =>
        HttpResponse.json(
          partOut({
            is_psa: false,
            psa_id: null,
            label: "S1",
            status: "inspection_due",
            next_inspection: null,
            inspections: [
              { id: 5, date: "2025-06-01", result: "ok", inspector: ref(7, "Hannah Beckers"), comment: "Nach Sturz", photo: null },
            ],
            history: { loans: 1, reservations: 0, inspections: 1, handovers: 0 },
          }),
        ),
      ),
    );
    const { user } = renderRoute("/kompass/material/parts/1");
    await user.click(await screen.findByRole("button", { name: "Aktionen ▾" }));
    expect(screen.getByRole("button", { name: "Prüfung eintragen" })).toBeInTheDocument();
    // Its past inspections are still shown.
    await user.click(screen.getByRole("tab", { name: "Prüfungen" }));
    expect(await screen.findByText("Nach Sturz")).toBeInTheDocument();
  });

  it("goes back, and reports a deficit of the piece's type after a failed try", async () => {
    const back = vi.spyOn(window.history, "back").mockImplementation(() => {});
    const bodies: unknown[] = [];
    server.use(
      http.post(api("/api/material/deficits"), async ({ request }) => {
        bodies.push(await request.json());
        return bodies.length === 1 ? refused("Gerade nicht.") : HttpResponse.json({});
      }),
    );
    const { user } = renderRoute("/kompass/material/parts/1");
    await user.click(await screen.findByRole("button", { name: "Zurück" }));
    expect(back).toHaveBeenCalled();
    await user.click(screen.getByRole("button", { name: "Aktionen ▾" }));
    await user.click(screen.getByRole("button", { name: "Defizit melden" }));
    const d = await dialog();
    expect(d.getByText(/Es gibt nicht genug/)).toBeInTheDocument();
    await user.click(d.getByRole("button", { name: "Melden" }));
    expect(await screen.findByText("Gerade nicht.")).toBeInTheDocument();
    // Without a period, none is asked for.
    expect(bodies[0]).toEqual({ product_type: 10, text: "", wanted_from: null, wanted_to: null, comment: "" });

    fireEvent.change(d.getByLabelText("Gebraucht ab"), { target: { value: TOMORROW } });
    fireEvent.change(d.getByLabelText("bis"), { target: { value: addDays(TODAY, 3) } });
    await user.type(d.getByLabelText("Kommentar"), "Für den Kurs");
    await user.click(d.getByRole("button", { name: "Melden" }));
    expect(await screen.findByText("Danke, das Materialteam kümmert sich darum.")).toBeInTheDocument();
    expect(bodies[1]).toEqual({
      product_type: 10,
      text: "",
      wanted_from: TOMORROW,
      wanted_to: addDays(TODAY, 3),
      comment: "Für den Kurs",
    });
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  });

  it("passes a lent piece on until its return day or another, and says when that fails", async () => {
    useMe({ permissions: ["equipment.manage_lending"] });
    let body: unknown = null;
    server.use(
      http.get(api("/api/material/parts/1"), () =>
        HttpResponse.json(partOut({ holder: ref(8, "Peter Lustig"), location: null, lent_until: TOMORROW })),
      ),
      http.post(api("/api/material/parts/transfer"), async ({ request }) => {
        body = await request.json();
        return refused("Hannah ist gesperrt.");
      }),
    );
    const { user } = renderRoute("/kompass/material/parts/1");
    await user.click(await screen.findByRole("button", { name: "Übergeben" }));
    const d = await dialog();
    expect(screen.getByRole("dialog", { name: "1 Teil übergeben" })).toBeInTheDocument();
    await user.click(d.getByRole("button", { name: "An" }));
    await user.click(dropdown().getByRole("button", { name: "Hannah Beckers" }));
    // It stays out until the day it is due back.
    expect(d.getByLabelText("Rückgabe bis")).toHaveValue(TOMORROW);
    await user.click(d.getByRole("radio", { name: "dauerhaft" }));
    expect(d.getByText(/Bleibt reservierbar/)).toBeInTheDocument();
    await user.click(d.getByRole("radio", { name: /bis/ }));
    expect(d.getByText("Eine Ausleihe mit Erinnerung vor der Rückgabe.")).toBeInTheDocument();
    await user.click(d.getByRole("radio", { name: "dauerhaft" }));
    // Picking a day lends it again.
    fireEvent.change(d.getByLabelText("Rückgabe bis"), { target: { value: addDays(TODAY, 3) } });
    expect(d.getByRole("radio", { name: "dauerhaft" })).not.toBeChecked();
    await user.click(d.getByRole("button", { name: "Übergeben" }));
    expect(await screen.findByText("Hannah ist gesperrt.")).toBeInTheDocument();
    expect(body).toEqual({ parts: [1], sizes: [], member: 7, location: null, due: addDays(TODAY, 3) });
    await user.click(d.getByRole("button", { name: "Abbrechen" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  });

  it("takes a piece back to a chosen place, unflagged again, and says when that fails", async () => {
    useMe({ permissions: ["equipment.manage_lending"] });
    let body: unknown = null;
    server.use(
      http.get(api("/api/material/parts/1"), () =>
        HttpResponse.json(partOut({ holder: ref(8, "Peter Lustig"), location: null, lent_until: TOMORROW })),
      ),
      http.post(api("/api/material/returns"), async ({ request }) => {
        body = await request.json();
        return refused("Schon zurück.");
      }),
    );
    const { user } = renderRoute("/kompass/material/parts/1");
    await user.click(await screen.findByRole("button", { name: "Zurücknehmen" }));
    const d = await dialog();
    await user.click(d.getByLabelText("beschädigt"));
    await user.click(d.getByLabelText("beschädigt"));
    expect(d.getByLabelText("beschädigt")).not.toBeChecked();
    await user.click(d.getByRole("button", { name: "Zurück nach" }));
    await user.click(dropdown().getByRole("button", { name: "Griffwerk" }));
    await user.click(d.getByRole("button", { name: "Rückgabe bestätigen" }));
    expect(await screen.findByText("Schon zurück.")).toBeInTheDocument();
    expect(body).toEqual({ parts: [1], sizes: [], location: 3, flagged: [] });
    await user.click(d.getByRole("button", { name: "Abbrechen" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  });
});

/* --- hand-overs and pick-ups elsewhere ---------------------------------------- */

describe("material — Übergabe und Abholung", () => {
  it("adds pieces at the desk by Enter, counts sizes up, and says when an ID is unknown", async () => {
    let lookups = 0;
    server.use(
      http.get(api("/api/material/desk"), () =>
        HttpResponse.json({ pickups: [], due: [], overdue: [], requests: [], inspection_due: [] }),
      ),
      http.get(api("/api/material/parts/lookup"), () => {
        lookups += 1;
        return HttpResponse.json({ detail: ["Zu dieser ID gibt es kein Material."] }, { status: 422 });
      }),
      http.get(api("/api/material/sizes"), () => HttpResponse.json([size(1, "1")])),
    );
    const { user } = renderRoute("/kompass/material/desk");
    await user.click(await screen.findByRole("button", { name: "Übergeben" }));
    const d = await dialog();
    const code = d.getByLabelText("Teil per ID");
    // Nothing is looked up without an ID.
    await user.type(code, "{Enter}");
    await user.click(d.getByRole("button", { name: "Hinzufügen" }));
    expect(lookups).toBe(0);
    await user.type(code, "X99{Enter}");
    expect(await screen.findByText("Zu dieser ID gibt es kein Material.")).toBeInTheDocument();
    expect(lookups).toBe(1);

    await user.click(d.getByRole("button", { name: "Größen ohne ID" }));
    await user.click(await waitFor(() => dropdown().getByRole("button", { name: "Friends 1" })));
    await user.click(d.getByRole("button", { name: "Größen ohne ID" }));
    await user.click(dropdown().getByRole("button", { name: "Friends 1" }));
    const count = d.getByLabelText("Anzahl Friends 1");
    expect(count).toHaveValue(2);
    await user.tripleClick(count);
    await user.keyboard("3");
    expect(screen.getByRole("dialog", { name: "3 Teile übergeben" })).toBeInTheDocument();
  });

  it("lets the borrower choose the pieces to pick up, seeing where each is", async () => {
    let loan: unknown = null;
    const sling = (id: number, overrides: Record<string, unknown> = {}) =>
      part(id, { product_type: ref(10, "Bandschlinge 120 cm"), ...overrides });
    server.use(
      http.get(api("/api/material/mine"), () =>
        HttpResponse.json({
          ...EMPTY_MINE,
          reservations: [reservation({ parts: [sling(1), sling(2), sling(7)] })],
        }),
      ),
      // S1 and S2 were allocated, S7 reserved by its ID (taxis #692).
      http.get(api("/api/material/reservations/20/candidates"), () =>
        HttpResponse.json([
          {
            product_type: ref(10, "Bandschlinge 120 cm"),
            reserved: [1, 2],
            parts: [
              sling(1),
              sling(2),
              sling(3, { holder: ref(8, "Peter Lustig"), location: null }),
              sling(5, { location: ref(4, "Keller") }),
            ],
            limits: [],
          },
        ]),
      ),
      http.get(api("/api/material/parts/lookup"), ({ request }) =>
        HttpResponse.json(sling(Number(new URL(request.url).searchParams.get("code")!.slice(1)))),
      ),
      http.post(api("/api/material/loans"), async ({ request }) => {
        loan = await request.json();
        return HttpResponse.json({});
      }),
    );
    const { user } = renderRoute("/kompass/material/mine");
    await user.click(await screen.findByRole("button", { name: "Abholen" }));
    const d = await dialog();
    const line = within(await d.findByRole("region", { name: "Bandschlinge 120 cm" }));
    expect(line.getByText("Bandschlinge 120 cm: 0 von 2 gewählt")).toBeInTheDocument();
    expect(line.getByText("dauerhaft bei Peter Lustig")).toBeInTheDocument();
    expect(line.getByText("Keller")).toBeInTheDocument();
    // Kompass chooses none of them; only the piece reserved by its ID is ticked.
    expect(line.getByLabelText(/S1/)).not.toBeChecked();
    expect(d.getByLabelText(/S7/)).toBeChecked();
    expect(d.getByRole("button", { name: "1 Teil ausgeben" })).toBeInTheDocument();

    await user.click(line.getByLabelText(/S3/));
    await user.click(line.getByLabelText(/S5/));
    expect(line.getByText("Bandschlinge 120 cm: 2 von 2 gewählt")).toBeInTheDocument();
    // No more than were reserved.
    expect(line.getByLabelText(/S1/)).toBeDisabled();
    await user.click(line.getByLabelText(/S5/));
    // One found by its ID is ticked in its line.
    await user.type(d.getByLabelText("Anderes Teil per ID"), "S2");
    await user.click(d.getByRole("button", { name: "Hinzufügen" }));
    await waitFor(() => expect(line.getByLabelText(/S2/)).toBeChecked());
    // One reserved by its ID is ticked again when found by its ID.
    await user.click(d.getByLabelText(/S7/));
    expect(d.getByLabelText(/S7/)).not.toBeChecked();
    await user.type(d.getByLabelText("Anderes Teil per ID"), "S7");
    await user.click(d.getByRole("button", { name: "Hinzufügen" }));
    await waitFor(() => expect(d.getByLabelText(/S7/)).toBeChecked());
    await user.click(d.getByLabelText(/S7/));
    await user.click(d.getByRole("button", { name: "2 Teile ausgeben" }));
    await waitFor(() =>
      expect(loan).toEqual({ parts: [3, 2], sizes: [], reservation: 20, borrower: null, permanent: false }),
    );
  });

  it("asks before handing out fewer pieces than were reserved", async () => {
    let loan: unknown = null;
    server.use(
      http.get(api("/api/material/mine"), () =>
        HttpResponse.json({ ...EMPTY_MINE, reservations: [reservation({ parts: [part(1), part(2)] })] }),
      ),
      http.get(api("/api/material/reservations/20/candidates"), () =>
        HttpResponse.json([
          {
            product_type: ref(10, "Bandschlinge 120 cm"),
            reserved: [1, 2],
            parts: [part(1), part(2), part(3)],
            limits: [],
          },
        ]),
      ),
      http.post(api("/api/material/loans"), async ({ request }) => {
        loan = await request.json();
        return HttpResponse.json({});
      }),
    );
    const { user } = renderRoute("/kompass/material/mine");
    await user.click(await screen.findByRole("button", { name: "Abholen" }));
    const d = await dialog();
    await user.click(await d.findByLabelText(/S3/));
    await user.click(d.getByRole("button", { name: "1 Teil ausgeben" }));
    // lend() would release the other reserved sling without a word.
    const ask = await screen.findByRole("dialog", { name: "Weniger als reserviert ausgeben?" });
    expect(
      within(ask).getByText(
        "Bandschlinge 120 cm: 1 von 2 reservierten Teilen wird ausgegeben. Die übrigen werden freigegeben.",
      ),
    ).toBeInTheDocument();
    await user.click(within(ask).getByRole("button", { name: "Abbrechen" }));
    expect(loan).toBeNull();
    await user.click(d.getByRole("button", { name: "1 Teil ausgeben" }));
    await user.click(
      within(await screen.findByRole("dialog", { name: "Weniger als reserviert ausgeben?" })).getByRole(
        "button",
        { name: "Trotzdem ausgeben" },
      ),
    );
    await waitFor(() =>
      expect(loan).toEqual({ parts: [3], sizes: [], reservation: 20, borrower: null, permanent: false }),
    );
  });

  it("takes no more of another group's pieces than it approved", async () => {
    let loan: unknown = null;
    const hochtour = { id: 5, name: "Hochtour" };
    server.use(
      http.get(api("/api/material/mine"), () =>
        HttpResponse.json({ ...EMPTY_MINE, reservations: [reservation({ parts: [part(1), part(2)] })] }),
      ),
      // One sling of Hochtour was approved, the other is the section's.
      http.get(api("/api/material/reservations/20/candidates"), () =>
        HttpResponse.json([
          {
            product_type: ref(10, "Bandschlinge 120 cm"),
            reserved: [1, 2],
            parts: [part(1, { group: hochtour }), part(2), part(3, { group: hochtour }), part(4)],
            limits: [{ group: hochtour, count: 1 }],
          },
        ]),
      ),
      http.post(api("/api/material/loans"), async ({ request }) => {
        loan = await request.json();
        return HttpResponse.json({});
      }),
    );
    const { user } = renderRoute("/kompass/material/mine");
    await user.click(await screen.findByRole("button", { name: "Abholen" }));
    const d = await dialog();
    const line = within(await d.findByRole("region", { name: "Bandschlinge 120 cm" }));
    expect(line.getByText("Von Hochtour ist 1 Teil freigegeben.")).toBeInTheDocument();
    await user.click(line.getByLabelText(/S3/));
    // Hochtour approved one: its other sling cannot be added, the section's can.
    expect(line.getByLabelText(/S1/)).toBeDisabled();
    expect(line.getByLabelText(/S4/)).toBeEnabled();
    await user.click(line.getByLabelText(/S4/));
    await user.click(d.getByRole("button", { name: "2 Teile ausgeben" }));
    await waitFor(() =>
      expect(loan).toEqual({ parts: [3, 4], sizes: [], reservation: 20, borrower: null, permanent: false }),
    );
  });

  it("says when the pieces to choose from cannot be loaded", async () => {
    server.use(
      http.get(api("/api/material/mine"), () =>
        HttpResponse.json({ ...EMPTY_MINE, reservations: [reservation()] }),
      ),
      http.get(api("/api/material/reservations/20/candidates"), () =>
        HttpResponse.json({ detail: "Das ist nicht deine Reservierung." }, { status: 403 }),
      ),
    );
    const { user } = renderRoute("/kompass/material/mine");
    await user.click(await screen.findByRole("button", { name: "Abholen" }));
    const d = await dialog();
    expect(await d.findByText("Dazu fehlt dir die Berechtigung.")).toBeInTheDocument();
    expect(d.getByRole("button", { name: "0 Teile ausgeben" })).toBeDisabled();
  });

  it("says when no piece of a reserved type is free", async () => {
    server.use(
      http.get(api("/api/material/mine"), () =>
        HttpResponse.json({ ...EMPTY_MINE, reservations: [reservation()] }),
      ),
      http.get(api("/api/material/reservations/20/candidates"), () =>
        HttpResponse.json([{ product_type: ref(10, "Bandschlinge 120 cm"), reserved: [1], parts: [], limits: [] }]),
      ),
    );
    const { user } = renderRoute("/kompass/material/mine");
    await user.click(await screen.findByRole("button", { name: "Abholen" }));
    expect(await (await dialog()).findByText("Gerade ist keines frei.")).toBeInTheDocument();
  });

  it("picks up part of a reservation, and says when a piece or the loan fails", async () => {
    let loan: unknown = null;
    server.use(
      http.get(api("/api/material/mine"), () =>
        HttpResponse.json({
          ...EMPTY_MINE,
          reservations: [
            reservation({
              parts: [part(1)],
              sizes: [{ size: { id: 2, name: "2", product_type: ref(11, "Friends") }, quantity: 2, group: null }],
            }),
          ],
        }),
      ),
      http.get(api("/api/material/parts/lookup"), () =>
        HttpResponse.json({ detail: ["Zu dieser ID gibt es kein Material."] }, { status: 422 }),
      ),
      http.post(api("/api/material/loans"), async ({ request }) => {
        loan = await request.json();
        return refused("S1 ist noch verliehen.");
      }),
      // S1 was reserved by its ID: there is nothing to choose.
      http.get(api("/api/material/reservations/20/candidates"), () => HttpResponse.json([])),
    );
    const { user } = renderRoute("/kompass/material/mine");
    await user.click(await screen.findByRole("button", { name: "Abholen" }));
    const d = await dialog();
    expect(await d.findByRole("button", { name: "3 Teile ausgeben" })).toBeInTheDocument();
    await user.tripleClick(d.getByLabelText("Anzahl Friends 2"));
    await user.keyboard("0");
    expect(d.getByRole("button", { name: "1 Teil ausgeben" })).toBeInTheDocument();
    await user.click(d.getByLabelText(/S1/));
    expect(d.getByRole("button", { name: "0 Teile ausgeben" })).toBeDisabled();
    await user.click(d.getByLabelText(/S1/));

    await user.type(d.getByLabelText("Anderes Teil per ID"), "X99");
    await user.click(d.getByRole("button", { name: "Hinzufügen" }));
    expect(await screen.findByText("Zu dieser ID gibt es kein Material.")).toBeInTheDocument();

    await user.click(d.getByRole("button", { name: "1 Teil ausgeben" }));
    expect(await screen.findByText("S1 ist noch verliehen.")).toBeInTheDocument();
    expect(loan).toEqual({
      parts: [1],
      sizes: [{ size: 2, quantity: 0 }],
      reservation: 20,
      borrower: null,
      permanent: false,
    });
  });

  it("reports a deficit from the wishlist", async () => {
    useMe({ permissions: ["equipment.manage_inventory"] });
    server.use(http.get(api("/api/material/deficits"), () => HttpResponse.json([])));
    const { user } = renderRoute("/kompass/material/deficits");
    await user.click(await screen.findByRole("button", { name: "Defizit melden" }));
    expect((await dialog()).getByLabelText("Was fehlt?")).toHaveValue("");
  });
});

/* --- the cart ------------------------------------------------------------------ */

describe("material — Korb", () => {
  it("reads what it can of a stored cart and drops the rest", async () => {
    localStorage.setItem(
      CART_KEY,
      JSON.stringify({
        start: TOMORROW,
        // An end before the start ends on the start.
        end: TODAY,
        lines: [
          null,
          5,
          { key: "p9", quantity: 3, part: { id: 9, label: "S9", typeName: "Seil" } },
          { quantity: 2.7, size: { id: 1, name: "1", typeName: "Friends" } },
          { quantity: "zwei", productType: ref(10, "Bandschlinge 120 cm"), set: { name: "Satz", perSet: 0 } },
          { quantity: 0, productType: ref(13, "CAM 0.5"), set: { name: "Totem Satz", perSet: 1.5 } },
          { productType: { id: "x", name: "Kaputt" } },
          { size: { id: "y" } },
        ],
      }),
    );
    const { user } = renderRoute("/kompass/material");
    const cart = within(await screen.findByRole("complementary", { name: "Korb" }));
    expect(await cart.findByText("S9")).toBeInTheDocument();
    expect(cart.getByLabelText("Von")).toHaveValue(TOMORROW);
    expect(cart.getByLabelText("Bis")).toHaveValue(TOMORROW);
    expect(cart.getByText("S9")).toBeInTheDocument();
    expect(cart.getByLabelText("Anzahl Friends 1")).toHaveValue(2);
    expect(cart.getByLabelText("Anzahl Bandschlinge 120 cm")).toHaveValue(1);
    expect(cart.getByLabelText("Anzahl CAM 0.5")).toHaveValue(1);
    expect(cart.queryByText("Satz")).not.toBeInTheDocument();
    expect(cart.queryByText(/Kaputt/)).not.toBeInTheDocument();
    // Not from today: nothing to take along now.
    expect(cart.queryByRole("button", { name: "Jetzt mitnehmen" })).not.toBeInTheDocument();

    await user.tripleClick(cart.getByLabelText("Anzahl Friends 1"));
    await user.keyboard("4");
    await user.click(cart.getByRole("button", { name: "Seil S9 entfernen" }));
    await waitFor(() =>
      expect(JSON.parse(localStorage.getItem(CART_KEY)!).lines).toEqual([
        { key: "s1", quantity: 4, size: { id: 1, name: "1", typeName: "Friends" } },
        { key: "t10", quantity: 1, productType: ref(10, "Bandschlinge 120 cm") },
        { key: "t13", quantity: 1, productType: ref(13, "CAM 0.5"), set: { name: "Totem Satz", perSet: 1 } },
      ]),
    );
  });

  it("starts empty when the stored cart cannot be read", async () => {
    localStorage.setItem(CART_KEY, "{kaputt");
    const first = renderRoute("/kompass/material");
    expect(await screen.findByText(/Leg Material in den Korb/)).toBeInTheDocument();
    first.unmount();

    localStorage.setItem(CART_KEY, JSON.stringify({ lines: "kaputt", start: TODAY, end: TOMORROW }));
    renderRoute("/kompass/material");
    expect(await screen.findByText(/Leg Material in den Korb/)).toBeInTheDocument();
  });

  it("keeps the cart for the visit when the browser cannot store it", async () => {
    const setItem = Storage.prototype.setItem;
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(function (this: Storage, key: string, value: string) {
      if (key.startsWith("kompass_material_cart")) throw new Error("QuotaExceededError");
      setItem.call(this, key, value);
    });
    const { user } = renderRoute("/kompass/material");
    await user.click(await screen.findByRole("button", { name: "Bandschlinge 120 cm in den Korb" }));
    const cart = within(screen.getByRole("complementary", { name: "Korb" }));
    expect(cart.getByLabelText("Anzahl Bandschlinge 120 cm")).toHaveValue(1);
    expect(localStorage.getItem(CART_KEY)).toBeNull();
  });

  it("is only there inside the material pages", () => {
    vi.spyOn(console, "error").mockImplementation(() => {});
    expect(() => renderHookWithApp(() => useCart())).toThrow("useCart outside CartProvider");
  });

  it("moves the end of the period along with its start, and ignores a cleared date", async () => {
    renderRoute("/kompass/material");
    const cart = within(await screen.findByRole("complementary", { name: "Korb" }));
    await cartLoaded();
    const later = addDays(TODAY, 5);
    fireEvent.change(cart.getByLabelText("Von"), { target: { value: later } });
    expect(cart.getByLabelText("Von")).toHaveValue(later);
    expect(cart.getByLabelText("Bis")).toHaveValue(later);
    fireEvent.change(cart.getByLabelText("Bis"), { target: { value: addDays(TODAY, 7) } });
    expect(cart.getByLabelText("Bis")).toHaveValue(addDays(TODAY, 7));
    fireEvent.change(cart.getByLabelText("Von"), { target: { value: "" } });
    fireEvent.change(cart.getByLabelText("Bis"), { target: { value: "" } });
    expect(cart.getByLabelText("Von")).toHaveValue(later);
    expect(cart.getByLabelText("Bis")).toHaveValue(addDays(TODAY, 7));
  });

  it("adds a type or a piece put in twice as one line", async () => {
    const { user, unmount } = renderRoute("/kompass/material/types/10");
    await user.click(await screen.findByRole("button", { name: "In den Korb" }));
    await user.click(screen.getByRole("button", { name: "In den Korb" }));
    expect(screen.getByLabelText("Anzahl Bandschlinge 120 cm")).toHaveValue(2);
    unmount();

    localStorage.removeItem(CART_KEY);
    const second = renderRoute("/kompass/material/parts/1");
    await second.user.click(await screen.findByRole("button", { name: "In den Korb" }));
    await second.user.click(screen.getByRole("button", { name: "In den Korb" }));
    const cart = within(screen.getByRole("complementary", { name: "Korb" }));
    expect(cart.getAllByText("E1351")).toHaveLength(1);
  });

  it("says when reserving fails, and when a reservation waits for approval", async () => {
    let tries = 0;
    server.use(
      http.post(api("/api/material/reservations"), () => {
        tries += 1;
        return tries === 1 ? refused("Zeitraum zu lang.") : HttpResponse.json(reservation({ status: "requested" }));
      }),
    );
    const { user } = renderRoute("/kompass/material");
    await user.click(await screen.findByRole("button", { name: "Bandschlinge 120 cm in den Korb" }));
    const cart = within(screen.getByRole("complementary", { name: "Korb" }));
    await user.click(cart.getByRole("button", { name: "Reservieren" }));
    expect(await screen.findByText("Zeitraum zu lang.")).toBeInTheDocument();
    expect(currentUrl()).toBe("/kompass/material");
    await user.click(cart.getByRole("button", { name: "Reservieren" }));
    expect(await screen.findByText("Angefragt.")).toBeInTheDocument();
    await waitFor(() => expect(currentUrl()).toBe("/kompass/material/mine"));
  });

  it("says when taking along fails, and when it waits for approval first", async () => {
    let tries = 0;
    server.use(
      http.post(api("/api/material/reservations"), () => {
        tries += 1;
        return tries === 1 ? refused("Heute geschlossen.") : HttpResponse.json(reservation({ status: "requested" }));
      }),
    );
    const { user } = renderRoute("/kompass/material");
    await user.click(await screen.findByRole("button", { name: "Bandschlinge 120 cm in den Korb" }));
    const cart = within(screen.getByRole("complementary", { name: "Korb" }));
    await user.click(cart.getByRole("button", { name: "Jetzt mitnehmen" }));
    expect(await screen.findByText("Heute geschlossen.")).toBeInTheDocument();
    await user.click(cart.getByRole("button", { name: "Jetzt mitnehmen" }));
    expect(
      await screen.findByText("Angefragt. Nach der Freigabe holst du es unter Mein Material ab."),
    ).toBeInTheDocument();
    await waitFor(() => expect(currentUrl()).toBe("/kompass/material/mine"));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("takes a single piece along for good or until a day, after a failed try", async () => {
    const bodies: unknown[] = [];
    server.use(
      http.post(api("/api/material/loans"), async ({ request }) => {
        bodies.push(await request.json());
        return bodies.length === 1 ? refused("Du hast schon zu viel.") : HttpResponse.json({});
      }),
    );
    const { user } = renderRoute("/kompass/material/parts/1");
    await user.click(await screen.findByRole("button", { name: "In den Korb" }));
    const cart = within(screen.getByRole("complementary", { name: "Korb" }));
    await user.click(cart.getByRole("button", { name: "Jetzt mitnehmen" }));
    await user.click((await dialog()).getByRole("button", { name: "Abbrechen" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());

    await user.click(cart.getByRole("button", { name: "Jetzt mitnehmen" }));
    const d = await dialog();
    expect(d.getByText("1 Teil — wie lange brauchst du es?")).toBeInTheDocument();
    await user.click(d.getByRole("radio", { name: "dauerhaft" }));
    await user.click(d.getByRole("button", { name: "Mitnehmen" }));
    expect(await screen.findByText("Du hast schon zu viel.")).toBeInTheDocument();
    expect(bodies[0]).toEqual({ parts: [1], sizes: [], permanent: true, borrower: null });

    await user.click(d.getByRole("radio", { name: /bis/ }));
    expect(d.getByRole("radio", { name: "dauerhaft" })).not.toBeChecked();
    await user.click(d.getByRole("radio", { name: "dauerhaft" }));
    fireEvent.change(d.getByLabelText("Rückgabe bis"), { target: { value: addDays(TODAY, 4) } });
    expect(d.getByRole("radio", { name: "dauerhaft" })).not.toBeChecked();
    await user.click(d.getByRole("button", { name: "Mitnehmen" }));
    expect(await screen.findByText("Mitgenommen. Viel Spaß!")).toBeInTheDocument();
    expect(bodies[1]).toEqual({ parts: [1], sizes: [], due: addDays(TODAY, 4), borrower: null, permanent: false });
    await waitFor(() => expect(currentUrl()).toBe("/kompass/material/mine"));
  });
});

describe("productLabel", () => {
  const product = { manufacturer: "Edelrid ", name: "Schlinge", article_number: "", retired: false };
  it("names manufacturer, name and article number, and says when a product is retired", () => {
    expect(productLabel(product)).toBe("Edelrid · Schlinge");
    expect(productLabel({ ...product, article_number: "88", retired: true })).toBe(
      "Edelrid · Schlinge · 88 (ausgesondert)",
    );
  });
});
