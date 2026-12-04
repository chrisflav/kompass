import { screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { AuthCallback } from "./pages/Login";
import { captureNavigations, renderWithApp, restoreNavigations } from "./test/utils";

/** A browser that refuses to write to sessionStorage, as in some private modes. */
function refuseSessionWrites() {
  return vi.spyOn(Storage.prototype, "setItem").mockImplementation(function (this: Storage) {
    if (this === sessionStorage) throw new DOMException("denied", "SecurityError");
  });
}

describe("auth — login guard without storage", () => {
  beforeEach(() => {
    captureNavigations();
  });
  afterEach(restoreNavigations);

  it("still reports a refused login when the browser refuses storage", async () => {
    const setItem = refuseSessionWrites();
    renderWithApp(<AuthCallback />, {
      route: "/callback?error=access_denied",
      authenticated: false,
    });

    expect(await screen.findByText("Die Anmeldung wurde abgebrochen.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Zurück zur Anmeldung" })).toBeInTheDocument();
    // The failure was attempted to be recorded, but nothing could be kept.
    expect(setItem).toHaveBeenCalledWith("kompass_login_failed", "1");
    setItem.mockRestore();
    expect(sessionStorage.getItem("kompass_login_failed")).toBeNull();
  });
});
