/**
 * The WebAuthn script of Django's sign-in pages (`logindata/static/logindata/
 * webauthn-login.js`). It is no module, so it runs here as it does on the
 * page: over a document shaped like the templates.
 */
import { readFileSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const source = readFileSync(
  resolve(dirname(fileURLToPath(import.meta.url)), "../../jdav_web/logindata/static/logindata/webauthn-login.js"),
  "utf8",
);

const MESSAGES = {
  msgOptions: "options failed (HTTP {status})",
  msgNotAllowed: "cancelled or timed out",
  msgSecurity: "this address ({host}) may not use keys for {rp_id}",
  msgInvalidState: "already registered",
  msgNotSupported: "not supported",
  msgUnsupported: "no security keys in this browser",
  msgFallback: "could not be used ({name})",
};

function page({ create = false } = {}) {
  document.body.innerHTML = `
    <p class="errors" data-webauthn-error hidden>did not respond</p>
    <details data-alternatives></details>
    <div data-webauthn hidden>
      <form method="post" data-webauthn-form data-options-url="/options/" data-retry-label="Try again"
            ${create ? "data-webauthn-create" : ""}>
        <input type="hidden" name="csrfmiddlewaretoken" value="token">
        <input type="hidden" name="credential">
        <button type="submit">Use security key</button>
      </form>
    </div>`;
  const error = document.querySelector<HTMLElement>("[data-webauthn-error]")!;
  Object.assign(error.dataset, MESSAGES);
  return { error, form: document.querySelector("form")! };
}

function browser(methods: Record<string, unknown> | null) {
  if (methods === null) {
    Object.defineProperty(navigator, "credentials", { value: undefined, configurable: true });
    return;
  }
  vi.stubGlobal("PublicKeyCredential", function PublicKeyCredential() {});
  Object.defineProperty(navigator, "credentials", { value: methods, configurable: true });
}

function optionsAnswer(status: number, publicKey: Record<string, unknown> = {}) {
  const fetch = vi.fn().mockResolvedValue({
    ok: status < 400,
    status,
    json: () => Promise.resolve({ publicKey: { challenge: "Y2hhbGxlbmdl", ...publicKey } }),
  });
  vi.stubGlobal("fetch", fetch);
  return fetch;
}

function run() {
  new Function(source)();
}

async function failsWith(error: HTMLElement, form: HTMLFormElement) {
  form.requestSubmit();
  await vi.waitFor(() => expect(error.hidden).toBe(false));
  return error.textContent;
}

let log: ReturnType<typeof vi.spyOn>;

beforeEach(() => {
  log = vi.spyOn(console, "error").mockImplementation(() => {});
});

afterEach(() => {
  vi.unstubAllGlobals();
  document.body.innerHTML = "";
});

describe("the sign-in pages' WebAuthn script", () => {
  it("names the HTTP status when the options request fails", async () => {
    const { error, form } = page();
    browser({ get: vi.fn() });
    const fetch = optionsAnswer(500);
    run();
    expect(await failsWith(error, form)).toBe("options failed (HTTP 500)");
    expect(fetch).toHaveBeenCalledWith("/options/", expect.objectContaining({ method: "POST" }));
    expect(log).toHaveBeenCalledWith("WebAuthn failed:", expect.objectContaining({ name: "OptionsError", status: 500 }));
    expect(form.querySelector("button")!.textContent).toBe("Try again");
    expect(document.querySelector("details")!.open).toBe(true);
  });

  it.each([
    ["NotAllowedError", "cancelled or timed out"],
    ["InvalidStateError", "already registered"],
    ["NotSupportedError", "not supported"],
    ["AbortError", "could not be used (AbortError)"],
  ])("says what a %s means", async (name, text) => {
    const { error, form } = page();
    const refusal = new DOMException("x", name);
    browser({ get: vi.fn().mockRejectedValue(refusal) });
    optionsAnswer(200);
    run();
    expect(await failsWith(error, form)).toBe(text);
    expect(log).toHaveBeenCalledWith("WebAuthn failed:", refusal);
  });

  it("names this page's host and the relying party ID on a SecurityError", async () => {
    const { error, form } = page();
    browser({ get: vi.fn().mockRejectedValue(new DOMException("x", "SecurityError")) });
    optionsAnswer(200, { rpId: "jdav-town.de" });
    run();
    expect(await failsWith(error, form)).toBe(
      `this address (${window.location.hostname}) may not use keys for jdav-town.de`,
    );
  });

  it("takes the relying party ID of creation options from `rp`", async () => {
    const { error, form } = page({ create: true });
    browser({ create: vi.fn().mockRejectedValue(new DOMException("x", "SecurityError")) });
    optionsAnswer(200, { rp: { id: "jdav-town.de" }, user: { id: "Mg" } });
    run();
    expect(await failsWith(error, form)).toContain("may not use keys for jdav-town.de");
  });

  it("keeps the page's own text when the key gives no answer", async () => {
    const { error, form } = page();
    browser({ get: vi.fn().mockResolvedValue(null) });
    optionsAnswer(200);
    run();
    expect(await failsWith(error, form)).toBe("did not respond");
  });

  it("says so in a browser without WebAuthn, and asks the server nothing", async () => {
    const { error, form } = page();
    browser(null);
    const fetch = optionsAnswer(200);
    run();
    expect(await failsWith(error, form)).toBe("no security keys in this browser");
    expect(fetch).not.toHaveBeenCalled();
    expect(document.querySelector<HTMLElement>("[data-webauthn]")!.hidden).toBe(true);
  });

  it("submits the key's answer when it signs", async () => {
    const { error, form } = page();
    const bytes = (s: string) => new TextEncoder().encode(s).buffer;
    browser({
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
    optionsAnswer(200);
    const submit = vi.spyOn(HTMLFormElement.prototype, "submit").mockImplementation(() => {});
    run();
    expect(document.querySelector<HTMLElement>("[data-webauthn]")!.hidden).toBe(false);
    form.requestSubmit();
    await vi.waitFor(() => expect(submit).toHaveBeenCalled());
    expect(JSON.parse((form.elements.namedItem("credential") as HTMLInputElement).value)).toMatchObject({
      id: "a2V5",
      rawId: "a2V5",
      response: { signature: "c2ln", userHandle: null },
    });
    expect(error.hidden).toBe(true);
  });
});
