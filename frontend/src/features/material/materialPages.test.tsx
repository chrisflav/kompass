import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { delay } from "msw";
import { beforeEach, describe, expect, it } from "vitest";

import {
  api,
  djangoValidation,
  http,
  HttpResponse,
  server,
  useMe,
} from "../../test/server";
import { currentUrl, renderRoute, sortByEveryColumn } from "../../test/utils";
import { cartStorageKey } from "./cart";
import { addDays, isoToday } from "./shared";

const TODAY = isoToday();
const TOMORROW = addDays(TODAY, 1);

const dropdown = () =>
  within(document.querySelector(".ms-dropdown") as HTMLElement);
const dialog = async () => within(await screen.findByRole("dialog"));
/** The topmost dialog, e.g. a confirmation over a form. */
const lastDialog = () => {
  const all = screen.getAllByRole("dialog");
  return within(all[all.length - 1]);
};

const TAGS = [
  { id: 1, name: "Hochtour", product_types: [{ id: 10, name: "Bandschlinge 120 cm" }] },
  { id: 2, name: "Höhle", product_types: [] as { id: number; name: string }[] },
];
const OWNER_GROUPS = [{ id: 6, name: "Hochtour" }];
const MEMBERS = [
  { id: 7, name: "Hannah Beckers" },
  { id: 8, name: "Peter Lustig" },
];
const LOCATIONS = [
  { id: 3, name: "Griffwerk", address: "", opening_hours: "Di 18–20" },
];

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
  is_psa: true,
  photo: null as string | null,
  tags: [TAGS[0]],
  total: 4,
  available: 3,
  available_direct: 2,
  groups: [] as unknown[],
  sizes: [] as unknown[],
  sets: null as number | null,
  set_entries: [] as unknown[],
};

const TYPE = {
  ...CARD,
  description: "",
  article_number: "",
  manual: null,
  usage_years: null,
  inspection_interval_days: 365,
  daily_rate: null,
  calendar: [],
  parts: [],
  in_sets: [] as unknown[],
  retired_parts: [],
};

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

const EMPTY_MINE = { held: [], held_sizes: [], reservations: [], to_decide: 0 };

beforeEach(() => {
  localStorage.removeItem(cartStorageKey(2));
  server.use(
    http.get(api("/api/material/categories"), () => HttpResponse.json(TAGS)),
    http.get(api("/api/material/groups"), () =>
      HttpResponse.json(OWNER_GROUPS),
    ),
    http.get(api("/api/members/groups"), () => HttpResponse.json([])),
    http.get(api("/api/material/recipients"), () => HttpResponse.json(MEMBERS)),
    http.get(api("/api/material/locations"), () =>
      HttpResponse.json(LOCATIONS),
    ),
    http.get(api("/api/material/types"), () => HttpResponse.json([CARD])),
    http.get(api("/api/material/parts/match"), () => HttpResponse.json([])),
    http.get(api("/api/material/reservations"), () => HttpResponse.json([])),
  );
});

/* --- tags ------------------------------------------------------------------- */

describe("material — Tags", () => {
  it("lists the tags with their types, and sorts them", async () => {
    const { user } = renderRoute("/kompass/material/categories");
    // The first page of the file loads its route chunk cold, which is slow under load.
    expect(
      await screen.findByText("Höhle", undefined, { timeout: 15000 }),
    ).toBeInTheDocument();
    expect(screen.getByText("2 / 2")).toBeInTheDocument();
    // Only the inventory adds, renames and deletes tags.
    expect(
      screen.queryByRole("button", { name: "Neuer Tag" }),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "Hochtour umbenennen" }),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: /entfernen/ }),
    ).not.toBeInTheDocument();
    // A tag is found by the types it carries as well as by its name.
    await user.type(screen.getByPlaceholderText("Suchen…"), "bandschlinge");
    await waitFor(() => expect(screen.queryByText("Höhle")).not.toBeInTheDocument());
    expect(screen.getByText("Hochtour")).toBeInTheDocument();
    await user.clear(screen.getByPlaceholderText("Suchen…"));
    await sortByEveryColumn(user);
    expect(screen.getByRole("link", { name: "Bandschlinge 120 cm" })).toHaveAttribute(
      "href",
      "/kompass/material/types/10",
    );
  });

  it("says when there are no tags", async () => {
    server.use(
      http.get(api("/api/material/categories"), () => HttpResponse.json([])),
    );
    renderRoute("/kompass/material/categories");
    expect(
      await screen.findByText("Keine Tags vorhanden."),
    ).toBeInTheDocument();
  });

  it("leads an old link to a tag to the overview", async () => {
    renderRoute("/kompass/material/categories/1");
    await waitFor(() =>
      expect(currentUrl()).toBe("/kompass/material/categories"),
    );
  });

  it("creates a tag, showing what the server rejects, and stays on the overview", async () => {
    useMe({ permissions: ["equipment.manage_inventory"] });
    const sent: unknown[] = [];
    let tags = TAGS;
    server.use(
      http.get(api("/api/material/categories"), () => HttpResponse.json(tags)),
      http.post(api("/api/material/categories"), async ({ request }) => {
        const body = (await request.json()) as { name: string };
        sent.push(body);
        if (body.name === "Hochtour")
          return djangoValidation({ name: ["Den Tag gibt es schon."] });
        const tag = { id: 3, name: body.name, product_types: [] };
        tags = [...TAGS, tag];
        return HttpResponse.json(tag);
      }),
    );
    const { user } = renderRoute("/kompass/material/categories");
    await user.click(await screen.findByRole("button", { name: "Neuer Tag" }));
    let d = await dialog();
    await user.click(d.getByRole("button", { name: "Abbrechen" }));
    await waitFor(() =>
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument(),
    );
    await user.click(screen.getByRole("button", { name: "Neuer Tag" }));
    await user.click(
      (await dialog()).getByRole("button", { name: "Schließen" }),
    );
    await waitFor(() =>
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument(),
    );

    await user.click(screen.getByRole("button", { name: "Neuer Tag" }));
    d = await dialog();
    const name = d.getByLabelText("Name");
    await user.type(name, "Hochtour");
    await user.click(d.getByRole("button", { name: "Anlegen" }));
    expect(
      (await d.findAllByText("Den Tag gibt es schon.")).length,
    ).toBeGreaterThan(0);

    await user.clear(name);
    await user.type(name, "Klettersteig");
    await user.click(d.getByRole("button", { name: "Anlegen" }));
    // The new tag shows in the list; the user stays where they were (taxis #694).
    expect(await screen.findByText("Klettersteig")).toBeInTheDocument();
    await waitFor(() =>
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument(),
    );
    expect(currentUrl()).toBe("/kompass/material/categories");
    expect(sent).toEqual([{ name: "Hochtour" }, { name: "Klettersteig" }]);
  });

  it("renames a tag on the overview, showing what the server rejects", async () => {
    useMe({ permissions: ["equipment.manage_inventory"] });
    let name = "Hochtour";
    const sent: unknown[] = [];
    server.use(
      http.get(api("/api/material/categories"), () =>
        HttpResponse.json([{ ...TAGS[0], name }, TAGS[1]]),
      ),
      http.put(api("/api/material/categories/1"), async ({ request }) => {
        const body = (await request.json()) as { name: string };
        sent.push(body);
        if (body.name === "Höhle")
          return djangoValidation({ name: ["Den Tag gibt es schon."] });
        name = body.name;
        return HttpResponse.json({ ...TAGS[0], name });
      }),
    );
    const { user } = renderRoute("/kompass/material/categories");
    await user.click(await screen.findByRole("button", { name: "Hochtour umbenennen" }));
    await user.click((await dialog()).getByRole("button", { name: "Abbrechen" }));
    await waitFor(() =>
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument(),
    );

    // The dialog's × leaves the name as it was, too.
    await user.click(screen.getByRole("button", { name: "Hochtour umbenennen" }));
    await user.click((await dialog()).getByRole("button", { name: "Schließen" }));
    await waitFor(() =>
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument(),
    );

    await user.click(screen.getByRole("button", { name: "Hochtour umbenennen" }));
    const d = await dialog();
    const input = d.getByDisplayValue("Hochtour");
    await user.clear(input);
    await user.type(input, "Höhle");
    await user.click(d.getByRole("button", { name: "Speichern" }));
    expect(
      (await d.findAllByText("Den Tag gibt es schon.")).length,
    ).toBeGreaterThan(0);

    await user.clear(input);
    await user.type(input, "Hochtouren");
    await user.click(d.getByRole("button", { name: "Speichern" }));
    expect(await screen.findByText("Hochtouren")).toBeInTheDocument();
    await waitFor(() =>
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument(),
    );
    expect(sent).toEqual([{ name: "Höhle" }, { name: "Hochtouren" }]);
  });

  it("takes a tag off a type", async () => {
    useMe({ permissions: ["equipment.manage_inventory"] });
    let tags = TAGS;
    let removed = false;
    server.use(
      http.get(api("/api/material/categories"), () => HttpResponse.json(tags)),
      http.delete(api("/api/material/categories/1/types/10"), () => {
        removed = true;
        tags = [{ ...TAGS[0], product_types: [] }, TAGS[1]];
        return HttpResponse.json(tags[0]);
      }),
    );
    const { user } = renderRoute("/kompass/material/categories");
    await user.click(
      await screen.findByRole("button", { name: "Tag Hochtour von Bandschlinge 120 cm entfernen" }),
    );
    expect(
      await screen.findByText("Bandschlinge 120 cm hat den Tag Hochtour nicht mehr."),
    ).toBeInTheDocument();
    await waitFor(() =>
      expect(screen.queryByRole("link", { name: "Bandschlinge 120 cm" })).not.toBeInTheDocument(),
    );
    expect(removed).toBe(true);
  });

  it("says when a tag cannot be taken off", async () => {
    useMe({ permissions: ["equipment.manage_inventory"] });
    server.use(
      http.delete(api("/api/material/categories/1/types/10"), () =>
        HttpResponse.json({ detail: "Nicht gefunden." }, { status: 404 }),
      ),
    );
    const { user } = renderRoute("/kompass/material/categories");
    await user.click(
      await screen.findByRole("button", { name: "Tag Hochtour von Bandschlinge 120 cm entfernen" }),
    );
    expect(await screen.findByText("Nicht gefunden.")).toBeInTheDocument();
  });

  it("deletes a tag after asking, and says when it cannot", async () => {
    useMe({ permissions: ["equipment.manage_inventory"] });
    let refuse = true;
    let deleted = false;
    server.use(
      http.delete(api("/api/material/categories/1"), () => {
        if (refuse)
          return HttpResponse.json(
            { detail: "Der Tag wird noch gebraucht." },
            { status: 400 },
          );
        deleted = true;
        return HttpResponse.json({ success: true });
      }),
      http.delete(api("/api/material/categories/2"), () => HttpResponse.json({ success: true })),
      http.get(api("/api/material/categories"), () =>
        HttpResponse.json([
          TAGS[0],
          { ...TAGS[1], product_types: [{ id: 10, name: "Bandschlinge 120 cm" }, { id: 11, name: "Friends" }] },
          { id: 3, name: "Leer", product_types: [] },
        ]),
      ),
    );
    const { user } = renderRoute("/kompass/material/categories");
    await user.click(await screen.findByRole("button", { name: "Hochtour löschen" }));
    // Declining the confirmation keeps the tag; it says what carries it.
    let d = await dialog();
    expect(d.getByText("Tag Hochtour löschen? Er wird von einem Materialtyp entfernt.")).toBeInTheDocument();
    await user.click(d.getByRole("button", { name: "Abbrechen" }));
    await waitFor(() =>
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument(),
    );

    await user.click(screen.getByRole("button", { name: "Hochtour löschen" }));
    await user.click((await dialog()).getByRole("button", { name: "Löschen" }));
    expect(
      await screen.findByText("Der Tag wird noch gebraucht."),
    ).toBeInTheDocument();

    refuse = false;
    await user.click(screen.getByRole("button", { name: "Hochtour löschen" }));
    await user.click((await dialog()).getByRole("button", { name: "Löschen" }));
    expect(await screen.findByText("Tag gelöscht.")).toBeInTheDocument();
    expect(deleted).toBe(true);
    expect(currentUrl()).toBe("/kompass/material/categories");

    await user.click(screen.getByRole("button", { name: "Höhle löschen" }));
    d = await dialog();
    expect(d.getByText("Tag Höhle löschen? Er wird von 2 Materialtypen entfernt.")).toBeInTheDocument();
    await user.click(d.getByRole("button", { name: "Abbrechen" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    await user.click(screen.getByRole("button", { name: "Leer löschen" }));
    expect((await dialog()).getByText("Tag Leer löschen?")).toBeInTheDocument();
  });
});

/* --- sets ------------------------------------------------------------------- */

const SET_CARD = {
  ...CARD,
  id: 30,
  name: "Totem Satz",
  is_psa: false,
  tags: [],
  sets: 1,
  set_entries: [
    { id: 1, product_type: ref(10, "Bandschlinge 120 cm"), per_set: 2, position: 1, available: 3 },
  ],
};

describe("material — Sätze", () => {
  it("lists the sets in the Materialverwaltung, for the desk to look at", async () => {
    useMe({ permissions: ["equipment.manage_lending"] });
    const klemmkeile = {
      ...SET_CARD,
      id: 31,
      name: "Klemmkeile Satz",
      sets: null,
      available: 2,
      set_entries: [{ id: 2, product_type: ref(12, "Karabiner"), per_set: 4, position: 1, available: 2 }],
    };
    server.use(
      http.get(api("/api/material/types"), () => HttpResponse.json([CARD, SET_CARD, klemmkeile])),
      http.get(api("/api/material/types/30"), () => HttpResponse.json({ ...TYPE, ...SET_CARD })),
    );
    const { user } = renderRoute("/kompass/material/sets");
    expect(await screen.findByText("Totem Satz")).toBeInTheDocument();
    expect(screen.getByText("2 × Bandschlinge 120 cm")).toBeInTheDocument();
    expect(screen.getByText("2 / 2")).toBeInTheDocument();
    // A set with no count of complete sets on record falls back to what is simply free.
    expect(screen.getByText("Klemmkeile Satz").closest("tr")).toHaveTextContent("2");
    expect(screen.getByRole("link", { name: "Sätze" })).toHaveClass("active");
    expect(screen.getByRole("link", { name: "Materialverwaltung" })).toBeInTheDocument();
    // Only the inventory puts sets together.
    expect(screen.queryByRole("button", { name: "Neuer Satz" })).not.toBeInTheDocument();

    // Searching finds a set by a type it is made of, not only by its own name.
    await user.type(screen.getByPlaceholderText("Suchen…"), "Bandschlinge");
    expect(screen.getByText("Totem Satz")).toBeInTheDocument();
    expect(screen.queryByText("Klemmkeile Satz")).not.toBeInTheDocument();
    await user.clear(screen.getByPlaceholderText("Suchen…"));
    await sortByEveryColumn(user);

    await user.click(await screen.findByText("Totem Satz"));
    await waitFor(() => expect(currentUrl()).toBe("/kompass/material/types/30"));
  });

  it("says when there is no set", async () => {
    renderRoute("/kompass/material/sets");
    expect(await screen.findByText("Noch kein Satz.")).toBeInTheDocument();
  });

  it("edits a set on the stock pages (taxis #693)", async () => {
    useMe({ permissions: ["equipment.manage_inventory"] });
    const sent: unknown[] = [];
    let card = SET_CARD;
    server.use(
      http.get(api("/api/material/types"), () =>
        HttpResponse.json([CARD, card, { ...CARD, id: 11, name: "Expressset", set_entries: [] }]),
      ),
      http.patch(api("/api/material/set-entries/1"), async ({ request }) => {
        const body = (await request.json()) as { per_set: number };
        sent.push(body);
        card = { ...card, set_entries: [{ ...card.set_entries[0], per_set: body.per_set }] };
        return HttpResponse.json(card.set_entries[0]);
      }),
      http.post(api("/api/material/types/30/set-entries"), async ({ request }) => {
        sent.push(await request.json());
        return HttpResponse.json({ id: 2, product_type: ref(11, "Expressset"), per_set: 1, position: 2, available: 4 });
      }),
    );
    const { user } = renderRoute("/kompass/material/sets");
    await user.click(await screen.findByText("Totem Satz"));
    let d = await dialog();
    expect(d.getByText("Satz Totem Satz")).toBeInTheDocument();
    expect(d.getByRole("link", { name: "Zum Typ" })).toHaveAttribute("href", "/kompass/material/types/30");
    await user.click(d.getByText("Bandschlinge 120 cm"));
    d = await dialog();
    expect(d.getByText("Bandschlinge 120 cm im Satz Totem Satz")).toBeInTheDocument();
    const count = d.getByLabelText("Im Satz");
    await user.clear(count);
    await user.type(count, "3");
    await user.click(d.getByRole("button", { name: "Speichern" }));
    // Back in the set, with the new count.
    expect(await screen.findByText("3 × Bandschlinge 120 cm")).toBeInTheDocument();
    d = await dialog();
    await waitFor(() => expect(d.getByText("Satz Totem Satz")).toBeInTheDocument());

    await user.click(d.getByRole("button", { name: "Typ hinzufügen" }));
    d = await dialog();
    await user.click(d.getByText("Auswählen…"));
    await user.click(dropdown().getByRole("button", { name: "Expressset" }));
    await user.click(d.getByRole("button", { name: "Speichern" }));
    await waitFor(() =>
      expect(sent).toEqual([{ per_set: 3 }, { product_type: 11, per_set: 1, position: 2 }]),
    );
    d = await dialog();
    const buttons = d.getAllByRole("button", { name: "Schließen" });
    await user.click(buttons[buttons.length - 1]);
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  });

  it("creates a set with its first type, and opens it", async () => {
    useMe({ permissions: ["equipment.manage_inventory"] });
    const sent: Record<string, unknown> = {};
    let created = false;
    server.use(
      http.get(api("/api/material/types"), () =>
        HttpResponse.json(created ? [CARD, { ...SET_CARD, id: 31, name: "Klemmkeile" }] : [CARD]),
      ),
      http.post(api("/api/material/types"), async ({ request }) => {
        sent.type = await request.json();
        return HttpResponse.json({ ...TYPE, id: 31, name: "Klemmkeile" });
      }),
      http.post(api("/api/material/types/31/set-entries"), async ({ request }) => {
        sent.entry = await request.json();
        created = true;
        return HttpResponse.json(SET_CARD.set_entries[0]);
      }),
    );
    const { user } = renderRoute("/kompass/material/sets");
    await user.click(await screen.findByRole("button", { name: "Neuer Satz" }));
    let d = await dialog();
    await user.click(d.getByRole("button", { name: "Abbrechen" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());

    await user.click(screen.getByRole("button", { name: "Neuer Satz" }));
    d = await dialog();
    expect(d.getByRole("button", { name: "Anlegen" })).toBeDisabled();
    await user.type(d.getByLabelText("Name des Satzes"), "Klemmkeile");
    await user.click(d.getByText("Typ wählen…"));
    await user.click(dropdown().getByRole("button", { name: "Bandschlinge 120 cm" }));
    await user.clear(d.getByLabelText("Im Satz"));
    await user.type(d.getByLabelText("Im Satz"), "2");
    await user.click(d.getByRole("button", { name: "Anlegen" }));
    expect(await screen.findByText("Satz Klemmkeile angelegt.")).toBeInTheDocument();
    expect(sent.type).toMatchObject({ name: "Klemmkeile", is_psa: false, inspection_interval_days: null });
    expect(sent.entry).toEqual({ product_type: 10, per_set: 2, position: 1 });
    expect(await screen.findByText("Satz Klemmkeile")).toBeInTheDocument();
  });

  it("removes the new type again when its first entry is refused", async () => {
    useMe({ permissions: ["equipment.manage_inventory"] });
    let deleted = false;
    server.use(
      http.post(api("/api/material/types"), () => HttpResponse.json({ ...TYPE, id: 31, name: "Klemmkeile" })),
      http.post(api("/api/material/types/31/set-entries"), () =>
        djangoValidation({ per_set: ["Mindestens eins."] }),
      ),
      http.delete(api("/api/material/types/31"), () => {
        deleted = true;
        return HttpResponse.json({ success: true });
      }),
    );
    const { user } = renderRoute("/kompass/material/sets");
    await user.click(await screen.findByRole("button", { name: "Neuer Satz" }));
    const d = await dialog();
    await user.type(d.getByLabelText("Name des Satzes"), "Klemmkeile");
    await user.click(d.getByText("Typ wählen…"));
    await user.click(dropdown().getByRole("button", { name: "Bandschlinge 120 cm" }));
    await user.click(d.getByRole("button", { name: "Anlegen" }));
    expect((await d.findAllByText("Mindestens eins.")).length).toBeGreaterThan(0);
    expect(deleted).toBe(true);
  });

  it("says when the new type cannot be removed again", async () => {
    useMe({ permissions: ["equipment.manage_inventory"] });
    server.use(
      http.post(api("/api/material/types"), () => HttpResponse.json({ ...TYPE, id: 31, name: "Klemmkeile" })),
      http.post(api("/api/material/types/31/set-entries"), () =>
        djangoValidation({ per_set: ["Mindestens eins."] }),
      ),
      http.delete(api("/api/material/types/31"), () =>
        HttpResponse.json({ detail: "Kaputt." }, { status: 500 }),
      ),
    );
    const { user } = renderRoute("/kompass/material/sets");
    await user.click(await screen.findByRole("button", { name: "Neuer Satz" }));
    const d = await dialog();
    await user.type(d.getByLabelText("Name des Satzes"), "Klemmkeile");
    await user.click(d.getByText("Typ wählen…"));
    await user.click(dropdown().getByRole("button", { name: "Bandschlinge 120 cm" }));
    await user.click(d.getByRole("button", { name: "Anlegen" }));
    // The leftover type is not hidden behind the refused entry.
    expect(await screen.findByText(/Der Typ „Klemmkeile“ ist angelegt, aber ließ sich nicht wieder löschen/)).toBeInTheDocument();
    expect((await d.findAllByText("Mindestens eins.")).length).toBeGreaterThan(0);
  });

  it("says when a set's name is rejected, and copes with no connection on a later try", async () => {
    useMe({ permissions: ["equipment.manage_inventory"] });
    let tries = 0;
    server.use(
      http.post(api("/api/material/types"), () => {
        tries += 1;
        if (tries === 1) return djangoValidation({ name: ["Diesen Namen gibt es schon."] });
        if (tries === 2) return HttpResponse.error();
        return HttpResponse.json({ ...TYPE, id: 31, name: "Klemmkeile" });
      }),
      http.post(api("/api/material/types/31/set-entries"), () =>
        HttpResponse.json(SET_CARD.set_entries[0]),
      ),
    );
    const { user } = renderRoute("/kompass/material/sets");
    await user.click(await screen.findByRole("button", { name: "Neuer Satz" }));
    const d = await dialog();
    await user.type(d.getByLabelText("Name des Satzes"), "Klemmkeile");
    await user.click(d.getByText("Typ wählen…"));
    await user.click(dropdown().getByRole("button", { name: "Bandschlinge 120 cm" }));
    await user.click(d.getByRole("button", { name: "Anlegen" }));
    expect(await d.findByText("Diesen Namen gibt es schon.")).toBeInTheDocument();
    await user.click(d.getByRole("button", { name: "Anlegen" }));
    expect(await screen.findByText(/Keine Verbindung zum Server/)).toBeInTheDocument();
    await user.click(d.getByRole("button", { name: "Anlegen" }));
    expect(await screen.findByText("Satz Klemmkeile angelegt.")).toBeInTheDocument();
    expect(tries).toBe(3);
  });

  it("says when a set's first type is rejected, with the count left blank", async () => {
    useMe({ permissions: ["equipment.manage_inventory"] });
    let entrySent: { product_type?: number; per_set?: number } | null = null;
    server.use(
      http.post(api("/api/material/types"), () => HttpResponse.json({ ...TYPE, id: 31, name: "Klemmkeile" })),
      http.post(api("/api/material/types/31/set-entries"), async ({ request }) => {
        entrySent = (await request.json()) as { product_type: number; per_set: number };
        return djangoValidation({ product_type: ["Pflichtfeld."] });
      }),
      http.delete(api("/api/material/types/31"), () => HttpResponse.json({ success: true })),
    );
    const { user } = renderRoute("/kompass/material/sets");
    await user.click(await screen.findByRole("button", { name: "Neuer Satz" }));
    const d = await dialog();
    await user.type(d.getByLabelText("Name des Satzes"), "Klemmkeile");
    await user.click(d.getByText("Typ wählen…"));
    await user.click(dropdown().getByRole("button", { name: "Bandschlinge 120 cm" }));
    // Left blank, the count sent is not meaningless — it reads as none at all.
    await user.clear(d.getByLabelText("Im Satz"));
    await user.click(d.getByRole("button", { name: "Anlegen" }));
    expect(await d.findByText("Pflichtfeld.")).toBeInTheDocument();
    expect(entrySent).toMatchObject({ per_set: 0 });
  });
});

/* --- stock ------------------------------------------------------------------ */

const STOCK = [
  part(1, { psa_id: "E1", group: ref(6, "Hochtour") }),
  part(2, {
    product_type: ref(11, "Friends"),
    holder: ref(8, "Peter Lustig"),
    location: null,
    lent_until: TOMORROW,
  }),
  part(3, {
    product_type: ref(12, "Abseilachter"),
    status: "inspection_due",
    location: ref(4, "Keller"),
  }),
];

describe("material — Bestand filtern", () => {
  it("filters, sorts and opens the pieces", async () => {
    server.use(
      http.get(api("/api/material/parts"), () => HttpResponse.json(STOCK)),
    );
    const { user } = renderRoute("/kompass/material/stock");
    expect(await screen.findByText("S3")).toBeInTheDocument();
    expect(screen.getByText("3 / 3")).toBeInTheDocument();
    await sortByEveryColumn(user);

    const pick = async (filter: RegExp, option: string, shown: string) => {
      await user.click(screen.getByRole("button", { name: filter }));
      await user.click(dropdown().getByRole("button", { name: option }));
      await waitFor(() => expect(screen.getByText(shown)).toBeInTheDocument());
      await user.click(
        screen.getByRole("button", { name: "Filter zurücksetzen" }),
      );
    };
    await pick(/^Typ:/, "Friends", "1 / 3");
    await pick(/^Gruppe:/, "Sektion", "2 / 3");
    await pick(/^Gruppe:/, "Hochtour", "1 / 3");
    await pick(/^Bei:/, "Peter Lustig", "1 / 3");
    await pick(/^Ort:/, "Keller", "1 / 3");
    await pick(/^Status:/, "verliehen", "1 / 3");
    await pick(/^Status:/, "Prüfung fällig", "1 / 3");
    await user.type(screen.getByPlaceholderText("Suchen…"), "E1");
    await waitFor(() => expect(screen.getByText("1 / 3")).toBeInTheDocument());
    await user.clear(screen.getByPlaceholderText("Suchen…"));

    await user.click(screen.getByText("S3"));
    await waitFor(() => expect(currentUrl()).toBe("/kompass/material/parts/3"));
  });

  it("selects single pieces and closes the hand-over without handing anything", async () => {
    server.use(
      http.get(api("/api/material/parts"), () => HttpResponse.json(STOCK)),
    );
    const { user } = renderRoute("/kompass/material/stock");
    await screen.findByText("S3");
    const rows = screen.getAllByRole("checkbox", { name: "Zeile auswählen" });
    await user.click(rows[0]);
    await user.click(rows[1]);
    await user.click(screen.getByRole("button", { name: "2 übergeben" }));
    await user.click(
      (await dialog()).getByRole("button", { name: "Abbrechen" }),
    );
    await waitFor(() =>
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument(),
    );
    expect(
      screen.getByRole("button", { name: "2 übergeben" }),
    ).toBeInTheDocument();
  });

  it("says when there is no material yet", async () => {
    server.use(
      http.get(api("/api/material/parts"), () => HttpResponse.json([])),
    );
    renderRoute("/kompass/material/stock");
    expect(await screen.findByText("Noch kein Material.")).toBeInTheDocument();
  });

  it("adds pieces to a type picked from the list", async () => {
    useMe({ permissions: ["equipment.manage_inventory"] });
    server.use(
      http.get(api("/api/material/parts"), () => HttpResponse.json([])),
    );
    const { user } = renderRoute("/kompass/material/stock");
    await user.click(
      await screen.findByRole("button", { name: "Teile anlegen" }),
    );
    const d = await dialog();
    await user.click(await d.findByText("Typ wählen…"));
    await user.click(
      dropdown().getByRole("button", { name: "Bandschlinge 120 cm" }),
    );
    expect(
      await screen.findByRole("dialog", {
        name: "Bandschlinge 120 cm: Teile hinzufügen",
      }),
    ).toBeInTheDocument();
  });

  it("says when a new type cannot be created, and closes on cancel", async () => {
    useMe({ permissions: ["equipment.manage_inventory"] });
    let body: unknown = null;
    server.use(
      http.get(api("/api/material/parts"), () => HttpResponse.json([])),
      http.post(api("/api/material/types"), async ({ request }) => {
        body = await request.json();
        return HttpResponse.json(
          { detail: "Den Typ gibt es schon." },
          { status: 400 },
        );
      }),
    );
    const { user } = renderRoute("/kompass/material/stock");
    await user.click(
      await screen.findByRole("button", { name: "Teile anlegen" }),
    );
    const d = await dialog();
    // Blank (or whitespace-only) is not a name: submitting creates nothing.
    const nameField = await d.findByLabelText("Name des Typs");
    await user.type(nameField, "   ");
    fireEvent.submit(nameField.closest("form") as HTMLFormElement);
    expect(body).toBeNull();
    await user.clear(nameField);
    await user.type(nameField, "Seil");
    await user.click(d.getByRole("checkbox", { name: /PSA/ }));
    await user.click(d.getByRole("button", { name: "Typ anlegen" }));
    expect(
      await screen.findByText("Den Typ gibt es schon."),
    ).toBeInTheDocument();
    expect(body).toMatchObject({ name: "Seil", is_psa: true });
    await user.click(d.getByRole("button", { name: "Abbrechen" }));
    await waitFor(() =>
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument(),
    );
  });
});

/* --- PSA ------------------------------------------------------------------- */

const psaRow = (id: number, overrides: Record<string, unknown> = {}) => ({
  ...part(id, { label: `E${id}`, psa_id: `E${id}` }),
  last_inspection: null,
  next_inspection: TOMORROW,
  days_left: 100,
  past_usage_period: false,
  incomplete: false,
  ...overrides,
});

describe("material — PSA-Register", () => {
  it("filters the units by their state, sorts them and opens one", async () => {
    server.use(
      http.get(api("/api/material/psa"), () =>
        HttpResponse.json([
          psaRow(1, { days_left: -3, group: ref(6, "Hochtour") }),
          psaRow(2, { days_left: 10 }),
          psaRow(3, {
            days_left: null,
            next_inspection: null,
            past_usage_period: true,
            holder: ref(8, "Peter Lustig"),
            location: null,
            last_inspection: {
              id: 1,
              date: "2025-01-01",
              result: "retired",
              inspector: null,
              comment: "",
              photo: null,
            },
          }),
          psaRow(4, { incomplete: true }),
        ]),
      ),
    );
    const { user } = renderRoute("/kompass/material/psa");
    expect(await screen.findByText("100 Tage")).toBeInTheDocument();
    expect(screen.getByText("3 Tage überfällig")).toBeInTheDocument();
    expect(screen.getByText(/ausgesondert$/)).toBeInTheDocument();
    await sortByEveryColumn(user);

    const shows = async (option: string, label: string) => {
      await user.click(screen.getByRole("button", { name: /^Zustand:/ }));
      await user.click(dropdown().getByRole("button", { name: option }));
      await waitFor(() => expect(screen.getAllByRole("row")).toHaveLength(2));
      expect(screen.getByText(label)).toBeInTheDocument();
      await user.click(
        screen.getByRole("button", { name: "Filter zurücksetzen" }),
      );
    };
    await shows("Prüfung überfällig", "E1");
    await shows("in 30 Tagen fällig", "E2");
    await shows("Nutzungsdauer überschritten", "E3");
    await shows("Angaben fehlen", "E4");

    await user.type(screen.getByPlaceholderText("Suchen…"), "Peter");
    await waitFor(() => expect(screen.getAllByRole("row")).toHaveLength(2));
    await user.click(screen.getByText("E3"));
    await waitFor(() => expect(currentUrl()).toBe("/kompass/material/parts/3"));
  });
});

/* --- desk ------------------------------------------------------------------ */

describe("material — Ausgabe im Einzelnen", () => {
  it("shows open requests and closes its dialogs without acting", async () => {
    const loan = {
      id: 31,
      borrower: null,
      out_at: "2026-01-01T10:00:00Z",
      due: TODAY,
      reservation: null,
      overdue: false,
      lines: [
        { part: part(3), returned_at: null },
        { part: part(4), returned_at: "2026-01-02T10:00:00Z" },
      ],
      sizes: [],
    };
    server.use(
      http.get(api("/api/material/desk"), () =>
        HttpResponse.json({
          pickups: [reservation({ borrower: ref(8, "Peter Lustig") })],
          due: [loan],
          overdue: [],
          requests: [
            reservation({
              id: 21,
              status: "requested",
              borrower: ref(8, "Peter Lustig"),
              note: "Gletscherkurs",
            }),
          ],
          inspection_due: [],
        }),
      ),
      http.get(api("/api/material/reservations/20/candidates"), () => HttpResponse.json([])),
    );
    const { user } = renderRoute("/kompass/material/desk");
    expect(await screen.findByText("Gletscherkurs")).toBeInTheDocument();
    expect(screen.getByText("Nichts überfällig.")).toBeInTheDocument();
    expect(screen.getByText("Nichts zu prüfen.")).toBeInTheDocument();
    expect(screen.getByText("Bandschlinge 120 cm S3")).toBeInTheDocument();
    expect(screen.getByText("—")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Ausgeben" }));
    await user.click(
      (await dialog()).getByRole("button", { name: "Abbrechen" }),
    );
    await waitFor(() =>
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument(),
    );

    await user.click(screen.getByRole("button", { name: "Zurücknehmen" }));
    await user.click(
      (await dialog()).getByRole("button", { name: "Abbrechen" }),
    );
    await waitFor(() =>
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument(),
    );

    await user.click(screen.getByRole("button", { name: "Übergeben" }));
    await user.click(
      (await dialog()).getByRole("button", { name: "Abbrechen" }),
    );
    await waitFor(() =>
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument(),
    );
  });
});

/* --- wishlist and locations ------------------------------------------------- */

describe("material — Wunschliste im Einzelnen", () => {
  it("shows a wish for a type and says when changing it fails", async () => {
    const seen: (string | null)[] = [];
    server.use(
      http.get(api("/api/material/deficits"), ({ request }) => {
        const status = new URL(request.url).searchParams.get("status");
        seen.push(status);
        if (status !== "open") return HttpResponse.json([]);
        return HttpResponse.json([
          {
            id: 2,
            product_type: ref(10, "Bandschlinge 120 cm"),
            text: "",
            wanted_from: null,
            wanted_to: null,
            comment: "Für den Kurs",
            reported_by: null,
            created_at: "2026-01-01T10:00:00Z",
            status: "open",
          },
          {
            id: 3,
            product_type: null,
            text: "Seilsack",
            wanted_from: TODAY,
            wanted_to: TOMORROW,
            comment: "",
            reported_by: ref(8, "Peter Lustig"),
            created_at: "2026-01-01T10:00:00Z",
            status: "open",
          },
        ]);
      }),
      http.patch(api("/api/material/deficits/2"), () =>
        HttpResponse.json({ detail: "Nicht erlaubt." }, { status: 400 }),
      ),
    );
    const { user } = renderRoute("/kompass/material/deficits");
    expect(await screen.findByText("Für den Kurs")).toBeInTheDocument();
    expect(screen.getByText("Bandschlinge 120 cm")).toBeInTheDocument();
    await user.click(screen.getAllByRole("button", { name: "offen ▾" })[0]);
    await user.click(dropdown().getByRole("button", { name: "verworfen" }));
    expect(await screen.findByText("Nicht erlaubt.")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: /^Status:/ }));
    await user.click(dropdown().getByRole("button", { name: "bestellt" }));
    expect(
      await screen.findByText("Die Wunschliste ist leer."),
    ).toBeInTheDocument();
    expect(seen).toContain("ordered");
  });
});

describe("material — Orte im Einzelnen", () => {
  it("adds a location, showing what the server rejects", async () => {
    useMe({ permissions: ["equipment.manage_inventory"] });
    const sent: unknown[] = [];
    server.use(
      http.get(api("/api/material/locations"), () =>
        HttpResponse.json([
          ...LOCATIONS,
          { id: 4, name: "Lager", address: "Hauptstr. 1", opening_hours: "" },
        ]),
      ),
      http.post(api("/api/material/locations"), async ({ request }) => {
        const body = (await request.json()) as { name: string };
        sent.push(body);
        if (body.name === "Griffwerk")
          return djangoValidation({ name: ["Den Ort gibt es schon."] });
        return HttpResponse.json({
          id: 4,
          address: "",
          opening_hours: "",
          ...body,
        });
      }),
    );
    const { user } = renderRoute("/kompass/material/locations");
    expect(await screen.findByText("Hauptstr. 1")).toBeInTheDocument();
    await user.click(await screen.findByRole("button", { name: "Neuer Ort" }));
    let d = await dialog();
    await user.click(d.getByRole("button", { name: "Abbrechen" }));
    await waitFor(() =>
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument(),
    );

    await user.click(screen.getByRole("button", { name: "Neuer Ort" }));
    d = await dialog();
    expect(
      d.queryByRole("button", { name: "Löschen" }),
    ).not.toBeInTheDocument();
    const name = d.getByLabelText("Name");
    await user.type(name, "Griffwerk");
    await user.type(d.getByLabelText("Öffnungszeiten"), "Mo");
    await user.click(d.getByRole("button", { name: "Speichern" }));
    expect(
      (await d.findAllByText("Den Ort gibt es schon.")).length,
    ).toBeGreaterThan(0);
    await user.clear(name);
    await user.type(name, "Keller");
    await user.click(d.getByRole("button", { name: "Speichern" }));
    await waitFor(() =>
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument(),
    );
    expect(sent).toEqual([
      { name: "Griffwerk", address: "", opening_hours: "Mo" },
      { name: "Keller", address: "", opening_hours: "Mo" },
    ]);
  });

  it("says when a location cannot be deleted", async () => {
    useMe({ permissions: ["equipment.manage_inventory"] });
    server.use(
      http.delete(api("/api/material/locations/3"), () =>
        HttpResponse.json(
          { detail: "Am Ort liegt noch Material." },
          { status: 400 },
        ),
      ),
    );
    const { user } = renderRoute("/kompass/material/locations");
    await user.click(await screen.findByText("Griffwerk"));
    const d = await dialog();
    await user.click(d.getByRole("button", { name: "Löschen" }));
    await waitFor(() => expect(screen.getAllByRole("dialog")).toHaveLength(2));
    await user.click(lastDialog().getByRole("button", { name: "Löschen" }));
    expect(
      await screen.findByText("Am Ort liegt noch Material."),
    ).toBeInTheDocument();
  });

  it("reports a save that never reached the server", async () => {
    useMe({ permissions: ["equipment.manage_inventory"] });
    server.use(
      http.post(api("/api/material/locations"), () => HttpResponse.error()),
    );
    const { user } = renderRoute("/kompass/material/locations");
    await user.click(await screen.findByRole("button", { name: "Neuer Ort" }));
    const d = await dialog();
    await user.type(d.getByLabelText("Name"), "Keller");
    await user.click(d.getByRole("button", { name: "Speichern" }));
    expect(
      await screen.findByText(/Keine Verbindung zum Server/),
    ).toBeInTheDocument();
    // The dialog stays open with what was typed, so nothing is lost.
    expect(d.getByDisplayValue("Keller")).toBeInTheDocument();
  });

  it("keeps a location when its deletion is cancelled", async () => {
    useMe({ permissions: ["equipment.manage_inventory"] });
    let deleted = false;
    server.use(
      http.delete(api("/api/material/locations/3"), () => {
        deleted = true;
        return new HttpResponse(null, { status: 204 });
      }),
    );
    const { user } = renderRoute("/kompass/material/locations");
    await user.click(await screen.findByText("Griffwerk"));
    const d = await dialog();
    await user.click(d.getByRole("button", { name: "Löschen" }));
    await waitFor(() => expect(screen.getAllByRole("dialog")).toHaveLength(2));
    await user.click(lastDialog().getByRole("button", { name: "Abbrechen" }));
    await waitFor(() => expect(screen.getAllByRole("dialog")).toHaveLength(1));
    expect(deleted).toBe(false);
    // The edit dialog for the location stays open, untouched by the cancelled deletion.
    expect(d.getByDisplayValue("Griffwerk")).toBeInTheDocument();
  });
});

/* --- my material ------------------------------------------------------------ */

describe("material — Mein Material im Einzelnen", () => {
  it("shows until when I hold a piece and closes its dialogs without acting", async () => {
    server.use(
      http.get(api("/api/material/mine"), () =>
        HttpResponse.json({
          held: [
            {
              ...part(1, {
                holder: ref(7, "Hannah Beckers"),
                group: ref(6, "Hochtour"),
              }),
              due: TOMORROW,
              overdue: false,
            },
          ],
          held_sizes: [
            {
              id: 40,
              size: { id: 1, name: "1", product_type: ref(11, "Friends") },
              quantity: 2,
              due: TOMORROW,
              overdue: false,
            },
          ],
          reservations: [
            reservation(),
            reservation({ id: 22, start: TOMORROW, status: "requested" }),
          ],
          to_decide: 0,
        }),
      ),
    );
    const { user } = renderRoute("/kompass/material/mine");
    expect(await screen.findByText("Hochtour")).toBeInTheDocument();
    expect(screen.getAllByText(/^bis /)).toHaveLength(2);
    // Only a confirmed reservation that has started is picked up.
    expect(screen.getAllByRole("button", { name: "Abholen" })).toHaveLength(1);

    await user.click(screen.getByRole("checkbox", { name: "Alle auswählen" }));
    await user.click(screen.getByRole("button", { name: "1 übergeben" }));
    await user.click(
      (await dialog()).getByRole("button", { name: "Abbrechen" }),
    );
    await waitFor(() =>
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument(),
    );

    await user.click(screen.getByRole("button", { name: "1 zurückgeben" }));
    await user.click(
      (await dialog()).getByRole("button", { name: "Abbrechen" }),
    );
    await waitFor(() =>
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument(),
    );

    await user.click(screen.getByRole("button", { name: "Zurückgeben" }));
    await user.click(
      (await dialog()).getByRole("button", { name: "Abbrechen" }),
    );
    await waitFor(() =>
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument(),
    );
  });

  it("says when I have no material, and when a cancellation fails", async () => {
    server.use(
      http.get(api("/api/material/mine"), () =>
        HttpResponse.json({
          ...EMPTY_MINE,
          reservations: [reservation({ start: TOMORROW })],
        }),
      ),
      // The requests for my groups come in after my material.
      http.get(api("/api/material/reservations"), async () => {
        await delay(300);
        return HttpResponse.json([]);
      }),
      http.post(api("/api/material/reservations/20/cancel"), () =>
        HttpResponse.json({ detail: "Schon abgeholt." }, { status: 400 }),
      ),
    );
    const { user } = renderRoute("/kompass/material/mine");
    expect(
      await screen.findByText("Du hast gerade kein Material."),
    ).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Stornieren" }));
    // Declining the confirmation cancels nothing.
    await user.click(
      (await dialog()).getByRole("button", { name: "Abbrechen" }),
    );
    await waitFor(() =>
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument(),
    );
    await user.click(screen.getByRole("button", { name: "Stornieren" }));
    await user.click(
      (await dialog()).getByRole("button", { name: "Stornieren" }),
    );
    expect(await screen.findByText("Schon abgeholt.")).toBeInTheDocument();
  });

  it("lists the sizes of a request and says when a decision fails", async () => {
    server.use(
      http.get(api("/api/material/reservations"), () =>
        HttpResponse.json([
          reservation({
            status: "requested",
            note: "",
            parts: [part(1, { group: ref(5, "Jugend") })],
            sizes: [
              {
                size: { id: 2, name: "2", product_type: ref(11, "Friends") },
                quantity: 3,
                group: ref(5, "Jugend"),
              },
              {
                size: { id: 3, name: "3", product_type: ref(11, "Friends") },
                quantity: 1,
                group: null,
              },
            ],
            approvals: [
              {
                group: ref(5, "Jugend"),
                approved: null,
                decided_by: null,
                comment: "",
              },
            ],
            decidable_groups: [5],
          }),
        ]),
      ),
      http.get(api("/api/material/mine"), () =>
        HttpResponse.json({ ...EMPTY_MINE, to_decide: 1 }),
      ),
      http.post(api("/api/material/reservations/20/decide"), () =>
        HttpResponse.json({ detail: "Schon entschieden." }, { status: 400 }),
      ),
    );
    const { user } = renderRoute("/kompass/material/mine");
    expect(await screen.findByText(/3 × Friends 2/)).toBeInTheDocument();
    expect(screen.getByText(/1 × Friends 3/)).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Freigeben" }));
    await user.click(
      (await dialog()).getByRole("button", { name: "Abbrechen" }),
    );
    await waitFor(() =>
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument(),
    );

    await user.click(screen.getByRole("button", { name: "Freigeben" }));
    await user.click(
      (await dialog()).getByRole("button", { name: "Freigeben" }),
    );
    expect(await screen.findByText("Schon entschieden.")).toBeInTheDocument();
  });
});

/* --- catalogue ------------------------------------------------------------- */

const setEntry = (id: number) => ({
  id,
  product_type: ref(20 + id, `Typ ${id}`),
  per_set: 1,
  position: id,
  available: 1,
});

describe("material — Materialbrowser im Einzelnen", () => {
  it("says how much of each kind of type is free", async () => {
    server.use(
      http.get(api("/api/material/types"), () =>
        HttpResponse.json([
          {
            ...CARD,
            id: 30,
            name: "Leer",
            manufacturer: "",
            product_group: "",
            is_psa: false,
            tags: [],
            total: 0,
            available: 0,
            available_direct: 0,
          },
          {
            ...CARD,
            id: 31,
            name: "Vergeben",
            photo: "/media/material/seil.jpg",
            available: 0,
            available_direct: 0,
          },
          {
            ...CARD,
            id: 32,
            name: "Nur mit Freigabe",
            available: 2,
            available_direct: 0,
          },
          {
            ...CARD,
            id: 33,
            name: "Satz leer",
            sets: 0,
            available: 0,
            set_entries: [setEntry(1), setEntry(2)],
            total: 2,
            available_direct: 0,
          },
          {
            ...CARD,
            id: 34,
            name: "Satz gesperrt",
            sets: 1,
            available_direct: 0,
            set_entries: [setEntry(1)],
            total: 1,
          },
          {
            ...CARD,
            id: 35,
            name: "Sätze frei",
            sets: 2,
            available_direct: 2,
            set_entries: [setEntry(1)],
            total: 1,
          },
          {
            ...CARD,
            id: 36,
            name: "Satz ohne Zahl",
            sets: null,
            available_direct: 0,
            set_entries: [setEntry(1)],
            total: 3,
          },
          {
            ...CARD,
            id: 37,
            name: "Größen leer",
            sets: 0,
            available: 0,
            total: 2,
          },
          {
            ...CARD,
            id: 38,
            name: "Größen knapp",
            sets: 0,
            available: 2,
            total: 4,
          },
          {
            ...CARD,
            id: 39,
            name: "Größen frei",
            sets: 2,
            available: 4,
            total: 4,
          },
        ]),
      ),
    );
    renderRoute("/kompass/material");
    expect(await screen.findByText("noch keine Teile")).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Vergeben in den Korb" }),
    ).toBeDisabled();
    expect(
      document.querySelector('img[src$="/media/material/seil.jpg"]'),
    ).not.toBeNull();
    expect(screen.getByText("2 mit Freigabe")).toBeInTheDocument();
    expect(screen.getByText("2 Sätze aus 2 Typen")).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Satz Satz leer in den Korb" }),
    ).toBeDisabled();
    expect(screen.getByText("1 mit Freigabe")).toBeInTheDocument();
    expect(screen.getByText("1 Satz aus 1 Typen")).toBeInTheDocument();
    expect(screen.getByText("3 Sätze aus 1 Typen")).toBeInTheDocument();
    expect(screen.getByText("0 / 2 Teile")).toBeInTheDocument();
    expect(screen.getByText("2 / 4 Teile")).toBeInTheDocument();
    expect(screen.getByText("4 / 4 Teile")).toBeInTheDocument();
    expect(screen.getAllByText("2 Sätze frei")).toHaveLength(2);
  });

  it("filters by tag and offers a found piece with its status", async () => {
    const seen: URLSearchParams[] = [];
    server.use(
      http.get(api("/api/material/types"), ({ request }) => {
        seen.push(new URL(request.url).searchParams);
        return HttpResponse.json([CARD]);
      }),
      http.get(api("/api/material/parts/match"), () =>
        HttpResponse.json([
          { ...part(5, { psa_id: "E5", status: "inspection_due" }) },
        ]),
      ),
      http.get(api("/api/material/types/10"), () => HttpResponse.json(TYPE)),
    );
    const { user } = renderRoute("/kompass/material");
    await user.click(await screen.findByRole("button", { name: /^Tag:/ }));
    await user.click(dropdown().getByRole("button", { name: "Höhle" }));
    await waitFor(() => expect(seen[seen.length - 1]?.get("tag")).toBe("2"));

    await user.type(screen.getByLabelText("Material suchen"), "E5");
    expect(
      await screen.findByRole("link", {
        name: /Teil E5 – Bandschlinge 120 cm \(/,
      }),
    ).toBeInTheDocument();
  });
});
