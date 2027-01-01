import { screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { DEFAULT_ME, useMe, grant } from "../test/server";
import { renderWithApp } from "../test/utils";
import { SiteHeader } from "./SiteHeader";
import { AddPicker } from "./ui";

describe("SiteHeader — mobile drawer with access tokens", () => {
  it("links to the access tokens for someone allowed to create them", async () => {
    useMe({
      grants: { ...DEFAULT_ME.grants, ...grant("accounts.tokens") },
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

  it("links to the access tokens for everyone, who may revoke their own", async () => {
    const { user } = renderWithApp(<SiteHeader variant="app" />, { route: "/kompass" });
    await user.click(screen.getByRole("button", { name: "Menü" }));
    const drawer = within(document.querySelector(".topnav-drawer") as HTMLElement);
    await drawer.findByRole("link", { name: "Mein Profil" });
    expect(drawer.getByRole("link", { name: "Zugangstokens" })).toBeInTheDocument();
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
