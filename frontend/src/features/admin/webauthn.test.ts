import { afterEach, describe, expect, it, vi } from "vitest";
import { createCredential, describeWebAuthnError, getCredential, WebAuthnError } from "./webauthn";

const GET_OPTIONS = { challenge: "Y2hhbGxlbmdl", rpId: "jdav-town.de" };
const CREATE_OPTIONS = { challenge: "Y2hhbGxlbmdl", rp: { id: "jdav-town.de" }, user: { id: "Mg" } };

function browserAnswers(methods: Record<string, unknown>) {
  Object.defineProperty(navigator, "credentials", { value: methods, configurable: true });
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("describeWebAuthnError", () => {
  it.each([
    ["NotAllowedError", "abgebrochen oder ist abgelaufen"],
    ["InvalidStateError", "bereits registriert"],
    ["NotSupportedError", "unterstützt nicht"],
  ])("explains a %s", (name, text) => {
    expect(describeWebAuthnError(new DOMException("x", name))).toContain(text);
  });

  it("names the page's host and the relying party ID on a SecurityError", () => {
    const message = describeWebAuthnError(new DOMException("x", "SecurityError"), "jdav-town.de");
    expect(message).toContain(`(${window.location.hostname})`);
    expect(message).toContain("für jdav-town.de");
    expect(describeWebAuthnError(new DOMException("x", "SecurityError"))).toContain("für ?");
  });

  it("names anything else", () => {
    expect(describeWebAuthnError(new TypeError("x"))).toBe(
      "Der Sicherheitsschlüssel konnte nicht verwendet werden (TypeError).",
    );
    expect(describeWebAuthnError("odd")).toContain("(Error)");
  });
});

describe("asking the browser", () => {
  it("turns a refused get into a WebAuthnError naming the cause, and logs the original", async () => {
    const refusal = new DOMException("The operation is insecure.", "SecurityError");
    browserAnswers({ get: vi.fn().mockRejectedValue(refusal) });
    const log = vi.spyOn(console, "error").mockImplementation(() => {});
    const failed = getCredential(GET_OPTIONS);
    await expect(failed).rejects.toBeInstanceOf(WebAuthnError);
    await expect(failed).rejects.toThrow("für jdav-town.de");
    expect(log).toHaveBeenCalledWith("WebAuthn failed:", refusal);
  });

  it("passes the relying party ID of creation options on", async () => {
    browserAnswers({ create: vi.fn().mockRejectedValue(new DOMException("x", "SecurityError")) });
    vi.spyOn(console, "error").mockImplementation(() => {});
    await expect(createCredential(CREATE_OPTIONS)).rejects.toThrow("für jdav-town.de");
  });

  it("answers a successful get as JSON, with no handle for a non-resident key", async () => {
    const bytes = (s: string) => new TextEncoder().encode(s).buffer;
    browserAnswers({
      get: vi.fn().mockResolvedValue({
        id: "a2V5",
        rawId: bytes("key"),
        type: "public-key",
        response: {
          clientDataJSON: bytes("client"),
          authenticatorData: bytes("auth"),
          signature: bytes("sig"),
          userHandle: null,
        },
        getClientExtensionResults: () => ({}),
      }),
    });
    const answer = await getCredential(GET_OPTIONS);
    // A key not bound to a specific account on the server sends no handle back.
    expect(answer.response).toMatchObject({ userHandle: null });
  });

  it("says the key did not answer when the browser returns nothing", async () => {
    browserAnswers({ get: vi.fn().mockResolvedValue(null), create: vi.fn().mockResolvedValue(null) });
    await expect(getCredential(GET_OPTIONS)).rejects.toThrow("Der Sicherheitsschlüssel hat nicht geantwortet.");
    await expect(createCredential({ challenge: "Y2hhbGxlbmdl", user: { id: "Mg" } })).rejects.toThrow(
      "Der Sicherheitsschlüssel hat nicht geantwortet.",
    );
  });
});
