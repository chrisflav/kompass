import { screen, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { api, http, HttpResponse, server } from "../../test/server";
import { renderRoute } from "../../test/utils";
import { cartStorageKey } from "./cart";
import { addDays, isoToday } from "./shared";

const TODAY = isoToday();
const TOMORROW = addDays(TODAY, 1);

/** The cart of the default test user (user 2). */
const CART_KEY = cartStorageKey(2);

const CARD = {
  id: 10,
  name: "Bandschlinge 120 cm",
  manufacturer: "Edelrid",
  product_group: "Schlingen",
  description: "",
  article_number: "",
  is_psa: true,
  retired: false,
  photo: null,
  tags: [],
  total: 4,
  available: 3,
  available_direct: 3,
  groups: [{ id: null, name: "", available: 3, needs_approval: false }],
  sizes: [],
  sets: null,
  set_entries: [] as unknown[],
};

/** The cart; the first render loads the lazy material pages, which takes a while cold. */
const findCart = async () =>
  within(await screen.findByRole("complementary", { name: "Korb" }, { timeout: 15000 }));

beforeEach(() => {
  localStorage.removeItem(CART_KEY);
  server.use(
    http.get(api("/api/material/categories"), () => HttpResponse.json([])),
    http.get(api("/api/material/groups"), () => HttpResponse.json([])),
    http.get(api("/api/members/groups"), () => HttpResponse.json([])),
    http.get(api("/api/material/locations"), () => HttpResponse.json([])),
    http.get(api("/api/material/types"), () => HttpResponse.json([CARD])),
    http.get(api("/api/material/reservations"), () => HttpResponse.json([])),
  );
});

describe("material — Korb", () => {
  it("starts with an empty cart when the stored one is unreadable", async () => {
    localStorage.setItem(CART_KEY, "{kaputt");
    renderRoute("/kompass/material");
    const cart = await findCart();
    expect(await screen.findByText("Bandschlinge 120 cm")).toBeInTheDocument();
    expect(cart.getByText(/Leg Material in den Korb/)).toBeInTheDocument();
    expect(cart.getByLabelText("Von")).toHaveValue(TODAY);
    expect(cart.getByLabelText("Bis")).toHaveValue(TOMORROW);
  });

  it("starts with an empty cart when the browser refuses storage", async () => {
    // Signing in still works; only the cart's own storage is refused.
    vi.spyOn(Storage.prototype, "removeItem").mockImplementation(() => {
      throw new DOMException("denied", "SecurityError");
    });
    renderRoute("/kompass/material");
    const cart = await findCart();
    expect(await screen.findByText("Bandschlinge 120 cm")).toBeInTheDocument();
    expect(cart.getByText(/Leg Material in den Korb/)).toBeInTheDocument();
  });

  it("says the check could not be made when the server fails", async () => {
    server.use(
      http.post(api("/api/material/reservations/check"), () =>
        HttpResponse.json({ detail: "Serverfehler" }, { status: 500 }),
      ),
    );
    const { user } = renderRoute("/kompass/material");
    const cart = await findCart();
    await user.click(await screen.findByRole("button", { name: "Bandschlinge 120 cm in den Korb" }));
    expect(await cart.findByText(/Ob alles frei ist, ließ sich nicht prüfen:/)).toBeInTheDocument();
    expect(cart.queryByText(/Etwas im Korb gibt es nicht mehr/)).not.toBeInTheDocument();
    expect(cart.queryByText("Prüft, ob alles frei ist…")).not.toBeInTheDocument();
  });
});
