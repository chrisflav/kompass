import { screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { DEFAULT_ME, useMe } from "../test/server";
import { renderWithApp } from "../test/utils";
import { SiteHeader } from "./SiteHeader";
import { AddPicker } from "./ui";

describe("SiteHeader — mobile drawer with access tokens", () => {
  it("links to the access tokens for someone allowed to create them", async () => {
    useMe({
      permissions: [...DEFAULT_ME.permissions, "logindata.create_personalaccesstoken"],
    });
    const { user } = renderWithApp(<SiteHeader variant="app" />, { route: "/kompass" });
    await user.click(screen.getByRole("button", { name: "Menü" }));
    const drawer = within(document.querySelector(".topnav-drawer") as HTMLElement);
    await waitFor(() =>
      expect(drawer.getByRole("link", { name: "Zugangstokens" })).toHaveAttribute(
        "href",
        "/kompass/tokens",
      ),
    );
  });

  it("leaves the access tokens out of the drawer without the permission", async () => {
    const { user } = renderWithApp(<SiteHeader variant="app" />, { route: "/kompass" });
    await user.click(screen.getByRole("button", { name: "Menü" }));
    const drawer = within(document.querySelector(".topnav-drawer") as HTMLElement);
    await drawer.findByRole("link", { name: "Mein Profil" });
    expect(drawer.queryByRole("link", { name: "Zugangstokens" })).toBeNull();
  });
});

describe("AddPicker while its options load", () => {
  it("says the options are still loading instead of offering none", async () => {
    const { user } = renderWithApp(
      <AddPicker
        label="Teilnehmende hinzufügen"
        options={[]}
        onAdd={() => {}}
        loading
        emptyText="Keine Treffer."
      />,
    );
    await user.click(screen.getByRole("button", { name: "+ Teilnehmende hinzufügen" }));
    const panel = within(document.querySelector(".ms-dropdown") as HTMLElement);
    expect(panel.getByRole("status")).toHaveTextContent("Lädt …");
    expect(panel.queryByText("Keine Treffer.")).toBeNull();
  });
});
