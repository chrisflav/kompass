import { describe, expect, it } from "vitest";

import { externalRedirect } from "./externalRedirect";

describe("externalRedirect", () => {
  it("replaces the current location", () => {
    // jsdom navigates within the document only, so a fragment stands in for
    // the other site.
    externalRedirect.replace("#anderswo");
    expect(window.location.hash).toBe("#anderswo");
  });
});
