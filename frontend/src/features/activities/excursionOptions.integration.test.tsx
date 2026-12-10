import { screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { api, djangoValidation, http, HttpResponse, server, useMe } from "../../test/server";
import { currentSearch, renderRoute } from "../../test/utils";

/**
 * The list `label` on the Webseite tab, once that tab is open. A link straight
 * to it opens only after `/me` has answered, since the lists need a permission.
 */
async function listOf(label: string) {
  await waitFor(() =>
    expect(screen.getByRole("tab", { name: "Webseite" })).toHaveAttribute("aria-selected", "true"),
  );
  return within(screen.getByRole("region", { name: label }));
}

const ALL = [
  "members.view_excursionoption",
  "members.add_excursionoption",
  "members.change_excursionoption",
  "members.delete_excursionoption",
];

const OPTIONS = [
  { id: 1, kind: "technique", name: "leicht", position: 0, active: true },
  { id: 2, kind: "technique", name: "mittel", position: 1, active: true },
  { id: 3, kind: "technique", name: "schwer", position: 2, active: false },
  { id: 4, kind: "fitness", name: "gut", position: 0, active: true },
];

/** The page loads the categories with the lists, so a test answers all three. */
function listsReturn(options: unknown[] = OPTIONS) {
  server.use(
    http.get(api("/api/members/activity-categories"), () => HttpResponse.json([])),
    http.get(api("/api/members/training-categories"), () => HttpResponse.json([])),
    http.get(api("/api/members/excursion-options"), () => HttpResponse.json(options)),
    http.get(api("/api/members/excursion-text-blocks"), () => HttpResponse.json([])),
  );
}

describe("activities — Auswahllisten für Ausfahrten", () => {
  it("shows the lists only to whoever may see them", async () => {
    useMe({ permissions: [] });
    listsReturn();
    renderRoute("/kompass/categories");
    expect(await screen.findByRole("tab", { name: "Ausbildungen" })).toBeInTheDocument();
    expect(screen.queryByRole("tab", { name: "Webseite" })).not.toBeInTheDocument();
  });

  it("gathers all six lists and the text blocks on the Webseite tab", async () => {
    useMe({ permissions: ALL });
    listsReturn();
    const { user } = renderRoute("/kompass/categories");
    await user.click(await screen.findByRole("tab", { name: "Webseite" }));
    expect(currentSearch()).toBe("?type=website");
    await screen.findByRole("region", { name: "Anreisehinweise" });
    const headings = screen.getAllByRole("heading", { level: 3 }).map((h) => h.textContent);
    expect(headings).toEqual([
      "Kursstufen",
      "Technik",
      "Kondition",
      "Saison/Programm",
      "Eventarten",
      "Orte",
      "Voraussetzungen",
      "Ausrüstung",
      "Preise",
      "Anreisehinweise",
    ]);
    expect(screen.getByText("4 Einträge in den Webseiten-Listen")).toBeInTheDocument();
    // Each list has its own add button instead of one in the page header.
    expect(screen.queryByRole("button", { name: "Neue Kategorie" })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Orte: Eintrag hinzufügen" })).toBeInTheDocument();
  });

  it("opens an old link to a single list on the Webseite tab", async () => {
    useMe({ permissions: ALL });
    listsReturn();
    renderRoute("/kompass/categories?type=technique");
    expect(await (await listOf("Technik")).findByText("leicht")).toBeInTheDocument();
  });

  it("lists one list's entries in order, with their status", async () => {
    useMe({ permissions: ["members.view_excursionoption"] });
    listsReturn();
    const { user } = renderRoute("/kompass/categories");

    await user.click(await screen.findByRole("tab", { name: "Webseite" }));
    const technique = await listOf("Technik");
    const rows = await waitFor(() => {
      const found = technique.getAllByRole("row");
      expect(found).toHaveLength(4);
      return found;
    });
    expect(rows.slice(1).map((r) => r.textContent)).toEqual([
      "leichtaktiv",
      "mittelaktiv",
      "schwerinaktiv",
    ]);
    // Seeing is not changing: no add buttons, no row actions.
    expect(screen.queryByRole("button", { name: /Eintrag hinzufügen/ })).not.toBeInTheDocument();
    expect(technique.queryByRole("button", { name: "Bearbeiten" })).not.toBeInTheDocument();
  });

  it("says so when a list is still empty", async () => {
    useMe({ permissions: ALL });
    listsReturn();
    renderRoute("/kompass/categories?type=website");
    expect(await (await listOf("Orte")).findByText("Noch keine Einträge.")).toBeInTheDocument();
  });

  it("adds an entry to the open list, and shows a refusal", async () => {
    useMe({ permissions: ALL });
    listsReturn();
    const bodies: unknown[] = [];
    server.use(
      http.post(api("/api/members/excursion-options"), async ({ request }) => {
        bodies.push(await request.json());
        if (bodies.length === 1) {
          return djangoValidation({ __all__: ["Diesen Eintrag gibt es schon."] });
        }
        const created = { id: 9, kind: "fitness", name: "sehr gut", position: 1, active: true };
        return HttpResponse.json(created, { status: 201 });
      }),
    );
    const { user } = renderRoute("/kompass/categories?type=website");

    await user.click(await screen.findByRole("button", { name: "Kondition: Eintrag hinzufügen" }));
    const dialog = within(await screen.findByRole("dialog", { name: /Kondition/ }));
    await user.type(dialog.getByLabelText("Name"), "gut");
    await user.click(dialog.getByRole("button", { name: "Anlegen" }));
    expect(await dialog.findByText("Diesen Eintrag gibt es schon.")).toBeInTheDocument();

    await user.clear(dialog.getByLabelText("Name"));
    await user.type(dialog.getByLabelText("Name"), "sehr gut");
    await user.click(dialog.getByRole("button", { name: "Anlegen" }));
    expect(await screen.findByText("Eintrag angelegt.")).toBeInTheDocument();
    expect(bodies[1]).toEqual({
      kind: "fitness",
      name: "sehr gut",
      active: true,
      place: "",
      postcode: "",
    });
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("adds a venue with its postcode and place, and shows them", async () => {
    useMe({ permissions: ALL });
    listsReturn([
      {
        id: 5,
        kind: "venue",
        name: "DAV-Kletterzentrum",
        place: "Stuttgart",
        postcode: "70376",
        position: 0,
        active: true,
      },
    ]);
    let body: unknown = null;
    server.use(
      http.post(api("/api/members/excursion-options"), async ({ request }) => {
        body = await request.json();
        return HttpResponse.json({ id: 9, position: 1, ...(body as object) }, { status: 201 });
      }),
    );
    const { user } = renderRoute("/kompass/categories?type=website");

    const venues = await listOf("Orte");
    expect(await venues.findByText("70376 Stuttgart")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Orte: Eintrag hinzufügen" }));
    const dialog = within(await screen.findByRole("dialog", { name: /Orte/ }));
    await user.type(dialog.getByLabelText("Name"), "Boulderhalle");
    await user.type(dialog.getByLabelText("PLZ"), "72074");
    await user.type(dialog.getByLabelText("Ort"), "Tübingen");
    await user.click(dialog.getByRole("button", { name: "Anlegen" }));
    expect(await screen.findByText("Eintrag angelegt.")).toBeInTheDocument();
    expect(body).toEqual({
      kind: "venue",
      name: "Boulderhalle",
      active: true,
      place: "Tübingen",
      postcode: "72074",
    });
  });

  it("moves an entry by sending the list's new order", async () => {
    useMe({ permissions: ALL });
    listsReturn();
    let body: unknown = null;
    server.use(
      http.post(api("/api/members/excursion-options/order"), async ({ request }) => {
        body = await request.json();
        return HttpResponse.json(OPTIONS);
      }),
    );
    const { user } = renderRoute("/kompass/categories?type=website");

    const technique = await listOf("Technik");
    const up = await technique.findByRole("button", { name: "leicht nach oben" });
    expect(up).toBeDisabled();
    expect(technique.getByRole("button", { name: "schwer nach unten" })).toBeDisabled();

    await user.click(technique.getByRole("button", { name: "leicht nach unten" }));
    await waitFor(() => expect(body).toEqual({ kind: "technique", ids: [2, 1, 3] }));
  });

  it("renames and deactivates an entry", async () => {
    useMe({ permissions: ALL });
    listsReturn();
    let body: unknown = null;
    server.use(
      http.patch(api("/api/members/excursion-options/1"), async ({ request }) => {
        body = await request.json();
        return HttpResponse.json({ ...OPTIONS[0], ...(body as object) });
      }),
    );
    const { user } = renderRoute("/kompass/categories?type=website");

    const panel = await listOf("Technik");
    const row = (await panel.findByText("leicht")).closest("tr") as HTMLElement;
    await user.click(within(row).getByRole("button", { name: "Bearbeiten" }));
    const dialog = within(await screen.findByRole("dialog"));
    await user.clear(dialog.getByLabelText("Name"));
    await user.type(dialog.getByLabelText("Name"), "einfach");
    await user.click(dialog.getByLabelText("Aktiv"));
    await user.click(dialog.getByRole("button", { name: "Speichern" }));

    expect(await screen.findByText("Gespeichert.")).toBeInTheDocument();
    expect(body).toEqual({ name: "einfach", active: false });
  });

  it("shows a refused rename in the dialog", async () => {
    useMe({ permissions: ALL });
    listsReturn();
    server.use(
      http.patch(api("/api/members/excursion-options/1"), () =>
        djangoValidation({ name: ["Diesen Namen gibt es in der Liste schon."] }),
      ),
    );
    const { user } = renderRoute("/kompass/categories?type=website");
    const panel = await listOf("Technik");
    const row = (await panel.findByText("leicht")).closest("tr") as HTMLElement;
    await user.click(within(row).getByRole("button", { name: "Bearbeiten" }));
    const dialog = within(await screen.findByRole("dialog"));
    await user.click(dialog.getByRole("button", { name: "Speichern" }));
    expect(
      await dialog.findByText("Diesen Namen gibt es in der Liste schon."),
    ).toBeInTheDocument();
  });

  it("deletes an entry once confirmed", async () => {
    useMe({ permissions: ALL });
    listsReturn();
    let deleted = false;
    server.use(
      http.delete(api("/api/members/excursion-options/4"), () => {
        deleted = true;
        return new HttpResponse(null, { status: 204 });
      }),
    );
    const { user } = renderRoute("/kompass/categories?type=website");

    const panel = await listOf("Kondition");
    await user.click(await panel.findByRole("button", { name: "Bearbeiten" }));
    const dialog = within(await screen.findByRole("dialog"));
    await user.click(dialog.getByRole("button", { name: "Löschen" }));
    const dialogs = await screen.findAllByRole("dialog");
    const confirm = dialogs[dialogs.length - 1];
    expect(within(confirm).getByText(/reicht es, ihn zu deaktivieren/)).toBeInTheDocument();
    await user.click(within(confirm).getByRole("button", { name: "Löschen" }));

    expect(await screen.findByText("Gelöscht.")).toBeInTheDocument();
    expect(deleted).toBe(true);
  });

  it("offers no delete without the permission", async () => {
    useMe({ permissions: ["members.view_excursionoption", "members.change_excursionoption"] });
    listsReturn();
    const { user } = renderRoute("/kompass/categories?type=website");

    const panel = await listOf("Kondition");
    await user.click(await panel.findByRole("button", { name: "Bearbeiten" }));
    const dialog = within(await screen.findByRole("dialog"));
    expect(dialog.queryByRole("button", { name: "Löschen" })).not.toBeInTheDocument();
  });

  it("lists the text blocks per field and adds a required one", async () => {
    useMe({ permissions: ALL });
    listsReturn();
    server.use(
      http.get(api("/api/members/excursion-text-blocks"), () =>
        HttpResponse.json([
          {
            id: 1,
            field: "prices",
            title: "Mitgliedspreise",
            text: "Mitglieder 10 €",
            required: true,
            position: 0,
            active: true,
          },
        ]),
      ),
    );
    let body: unknown = null;
    server.use(
      http.post(api("/api/members/excursion-text-blocks"), async ({ request }) => {
        body = await request.json();
        return HttpResponse.json({ id: 9, position: 0, ...(body as object) }, { status: 201 });
      }),
    );
    const { user } = renderRoute("/kompass/categories?type=website");

    await listOf("Orte");
    const prices = within(await screen.findByRole("region", { name: "Preise" }));
    const row = (await prices.findByText("Mitgliedspreise")).closest("tr") as HTMLElement;
    expect(within(row).getByText("Pflicht")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Ausrüstung: Textbaustein hinzufügen" }));
    const dialog = within(await screen.findByRole("dialog", { name: /Ausrüstung/ }));
    await user.type(dialog.getByLabelText(/^Titel/), "Klettersteig");
    await user.type(dialog.getByLabelText(/^Text/), "Helm, Gurt, Klettersteigset");
    await user.click(dialog.getByLabelText(/Pflicht/));
    await user.click(dialog.getByRole("button", { name: "Anlegen" }));
    expect(await screen.findByText("Textbaustein angelegt.")).toBeInTheDocument();
    expect(body).toMatchObject({
      field: "equipment",
      title: "Klettersteig",
      text: "Helm, Gurt, Klettersteigset",
      required: true,
    });
  });

  it("changes a venue's postcode and place", async () => {
    useMe({ permissions: ALL });
    const venue = {
      id: 5,
      kind: "venue",
      name: "Kletterzentrum",
      place: "Stuttgart",
      postcode: "70376",
      position: 0,
      active: true,
    };
    listsReturn([venue]);
    let body: unknown = null;
    server.use(
      http.patch(api("/api/members/excursion-options/5"), async ({ request }) => {
        body = await request.json();
        return HttpResponse.json({ ...venue, ...(body as object) });
      }),
    );
    const { user } = renderRoute("/kompass/categories?type=website");
    const venues = await listOf("Orte");
    const row = (await venues.findByText("Kletterzentrum")).closest("tr") as HTMLElement;
    await user.click(within(row).getByRole("button", { name: "Bearbeiten" }));
    const dialog = within(await screen.findByRole("dialog"));
    await user.clear(dialog.getByLabelText("PLZ"));
    await user.type(dialog.getByLabelText("PLZ"), "70372");
    await user.clear(dialog.getByLabelText("Ort"));
    await user.type(dialog.getByLabelText("Ort"), "Bad Cannstatt");
    await user.click(dialog.getByRole("button", { name: "Speichern" }));
    expect(await screen.findByText("Gespeichert.")).toBeInTheDocument();
    expect(body).toEqual({
      name: "Kletterzentrum",
      active: true,
      place: "Bad Cannstatt",
      postcode: "70372",
    });
  });

  describe("Textbausteine", () => {
    const BLOCKS = [
      {
        id: 1,
        field: "prices",
        title: "Mitglieder",
        text: "10 €",
        required: false,
        position: 0,
        active: true,
      },
      {
        id: 2,
        field: "prices",
        title: "Kinder",
        text: "frei",
        required: false,
        position: 1,
        active: false,
      },
    ];

    /** The Preise section, once the Webseite tab and its blocks have loaded. */
    async function pricesOf() {
      await listOf("Orte");
      return within(await screen.findByRole("region", { name: "Preise" }));
    }

    function blocksReturn() {
      useMe({ permissions: ALL });
      listsReturn();
      server.use(
        http.get(api("/api/members/excursion-text-blocks"), () => HttpResponse.json(BLOCKS)),
      );
    }

    it("moves a block by sending its field's new order, and reports a refusal", async () => {
      blocksReturn();
      const bodies: unknown[] = [];
      server.use(
        http.post(api("/api/members/excursion-text-blocks/order"), async ({ request }) => {
          bodies.push(await request.json());
          if (bodies.length === 1) return HttpResponse.json(BLOCKS);
          return djangoValidation({ ids: ["Die Liste hat sich geändert."] });
        }),
      );
      const { user } = renderRoute("/kompass/categories?type=website");
      const prices = await pricesOf();
      expect(await prices.findByText("inaktiv")).toBeInTheDocument();
      expect(prices.getByRole("button", { name: "Mitglieder nach oben" })).toBeDisabled();
      await user.click(prices.getByRole("button", { name: "Mitglieder nach unten" }));
      await waitFor(() => expect(bodies[0]).toEqual({ field: "prices", ids: [2, 1] }));
      await user.click(prices.getByRole("button", { name: "Kinder nach oben" }));
      expect(await screen.findByText(/Die Liste hat sich geändert/)).toBeInTheDocument();
    });

    it("changes a block: title, text, required and active", async () => {
      blocksReturn();
      let body: unknown = null;
      server.use(
        http.patch(api("/api/members/excursion-text-blocks/1"), async ({ request }) => {
          body = await request.json();
          return HttpResponse.json({ ...BLOCKS[0], ...(body as object) });
        }),
      );
      const { user } = renderRoute("/kompass/categories?type=website");
      const prices = await pricesOf();
      const row = (await prices.findByText("Mitglieder")).closest("tr") as HTMLElement;
      await user.click(within(row).getByRole("button", { name: "Bearbeiten" }));
      const dialog = within(await screen.findByRole("dialog", { name: "Textbaustein bearbeiten" }));
      await user.clear(dialog.getByLabelText(/^Titel/));
      await user.type(dialog.getByLabelText(/^Titel/), "Mitgliedspreise");
      await user.type(dialog.getByLabelText(/^Text/), " pro Tag");
      await user.click(dialog.getByLabelText(/Pflicht/));
      await user.click(dialog.getByLabelText("Aktiv"));
      await user.click(dialog.getByRole("button", { name: "Speichern" }));
      expect(await screen.findByText("Gespeichert.")).toBeInTheDocument();
      expect(body).toEqual({
        title: "Mitgliedspreise",
        text: "10 € pro Tag",
        required: true,
        active: false,
      });
    });

    it("deletes a block once confirmed, and shows a refused one", async () => {
      blocksReturn();
      let deletes = 0;
      server.use(
        http.delete(api("/api/members/excursion-text-blocks/1"), () => {
          deletes += 1;
          return deletes === 1
            ? djangoValidation({ __all__: ["Geht gerade nicht."] })
            : new HttpResponse(null, { status: 204 });
        }),
        http.post(api("/api/members/excursion-text-blocks"), () =>
          djangoValidation({ __all__: ["Diesen Titel gibt es schon."] }),
        ),
      );
      const { user } = renderRoute("/kompass/categories?type=website");
      const prices = await pricesOf();

      // A refused new block keeps its dialog open with the reason.
      await user.click(screen.getByRole("button", { name: "Preise: Textbaustein hinzufügen" }));
      let dialog = within(await screen.findByRole("dialog", { name: /Neuer Textbaustein/ }));
      await user.type(dialog.getByLabelText(/^Titel/), "Mitglieder");
      await user.type(dialog.getByLabelText(/^Text/), "10 €");
      await user.click(dialog.getByRole("button", { name: "Anlegen" }));
      expect(await dialog.findByText("Diesen Titel gibt es schon.")).toBeInTheDocument();
      await user.click(dialog.getByRole("button", { name: "Abbrechen" }));

      const row = (await prices.findByText("Mitglieder")).closest("tr") as HTMLElement;
      await user.click(within(row).getByRole("button", { name: "Bearbeiten" }));
      dialog = within(await screen.findByRole("dialog", { name: "Textbaustein bearbeiten" }));
      for (const attempt of [1, 2]) {
        await user.click(dialog.getByRole("button", { name: "Löschen" }));
        const dialogs = await screen.findAllByRole("dialog");
        const confirmation = within(dialogs[dialogs.length - 1]);
        await user.click(confirmation.getByRole("button", { name: "Löschen" }));
        if (attempt === 1) {
          expect(await screen.findByText("Geht gerade nicht.")).toBeInTheDocument();
        }
      }
      expect(await screen.findByText("Gelöscht.")).toBeInTheDocument();
      expect(deletes).toBe(2);
    });
  });
});
