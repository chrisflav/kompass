import { screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeAll, describe, expect, it, vi } from "vitest";

import { api, http, HttpResponse, server } from "../../test/server";
import { renderRoute } from "../../test/utils";

const BASE = "/api/logindata/two-factor";

const APP = {
  id: 1,
  kind: "totp",
  name: "Handy",
  created: "2026-10-01T10:00:00Z",
  last_used: null,
  passwordless: false,
  default: false,
};
const PASSKEY = { ...APP, id: 4, kind: "webauthn", name: "YubiKey", passwordless: true };
const CODES = Array.from({ length: 10 }, (_, i) => `abcd-efgh-ijkl-mn${i}${i}`);
const SOON = () => new Date(Date.now() + 10 * 60 * 1000).toISOString();

function statusReturns(factors: (typeof APP)[], elevated: boolean, extra: Record<string, unknown> = {}) {
  const hasTotp = factors.some((f) => f.kind === "totp");
  const hasWebauthn = factors.some((f) => f.kind === "webauthn");
  server.use(
    http.get(api(BASE), () =>
      HttpResponse.json({
        available: true,
        enabled: factors.length > 0,
        has_totp: hasTotp,
        has_webauthn: hasWebauthn,
        elevated_until: elevated ? SOON() : null,
        preferred_method: hasWebauthn ? "webauthn" : hasTotp ? "totp" : null,
        preferred_key_id: null,
        factors: elevated ? factors : [],
        recovery_codes_remaining: elevated && factors.length ? 8 : 0,
        default_method: null,
        default_key_id: null,
        mandatory: false,
        mandatory_source: "default",
        mandatory_groups: [],
        ...extra,
      }),
    ),
  );
}

beforeAll(async () => {
  await import("../../kompassRoutes");
});

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("two-factor authentication — edge cases", () => {
  it("asks the security key first when it is the only factor, even without a stated preference", async () => {
    const get = vi.fn().mockResolvedValue(null);
    vi.stubGlobal("PublicKeyCredential", function PublicKeyCredential() {});
    Object.defineProperty(navigator, "credentials", { value: { get }, configurable: true });
    statusReturns([PASSKEY], false, { preferred_method: null });
    server.use(
      http.post(api(`${BASE}/confirm/options`), () =>
        HttpResponse.json({ options: { challenge: "Y2hhbGxlbmdl" }, state: "s" }),
      ),
    );
    renderRoute("/kompass/security");
    await waitFor(() => expect(get).toHaveBeenCalledTimes(1));
    expect(await screen.findByRole("button", { name: "Erneut versuchen" })).toBeInTheDocument();
    expect(screen.queryByLabelText(/Code aus deiner Authenticator-App/)).toBeNull();
  });

  it("says the key check was cancelled or timed out when the browser reports NotAllowedError", async () => {
    const get = vi.fn().mockRejectedValue(new DOMException("timed out", "NotAllowedError"));
    vi.spyOn(console, "error").mockImplementation(() => {});
    vi.stubGlobal("PublicKeyCredential", function PublicKeyCredential() {});
    Object.defineProperty(navigator, "credentials", { value: { get }, configurable: true });
    statusReturns([PASSKEY], false);
    server.use(
      http.post(api(`${BASE}/confirm/options`), () =>
        HttpResponse.json({ options: { challenge: "Y2hhbGxlbmdl" }, state: "s" }),
      ),
    );
    renderRoute("/kompass/security");
    expect(
      await screen.findByText("Die Abfrage des Sicherheitsschlüssels wurde abgebrochen oder ist abgelaufen."),
    ).toBeInTheDocument();
  });

  it("falls back to a general message for a failure before the key is asked", async () => {
    const get = vi.fn();
    vi.stubGlobal("PublicKeyCredential", function PublicKeyCredential() {});
    Object.defineProperty(navigator, "credentials", { value: { get }, configurable: true });
    statusReturns([PASSKEY], false);
    server.use(
      http.post(api(`${BASE}/confirm/options`), () =>
        // Not base64url: decoding the challenge throws before the browser is asked.
        HttpResponse.json({ options: { challenge: "%%%" }, state: "s" }),
      ),
    );
    renderRoute("/kompass/security");
    expect(await screen.findByText("Der Sicherheitsschlüssel konnte nicht verwendet werden.")).toBeInTheDocument();
    expect(get).not.toHaveBeenCalled();
  });

  it("explains a refused registration in the dialog", async () => {
    statusReturns([], true);
    vi.spyOn(console, "error").mockImplementation(() => {});
    vi.stubGlobal("PublicKeyCredential", function PublicKeyCredential() {});
    const create = vi.fn().mockRejectedValue(new DOMException("known", "InvalidStateError"));
    Object.defineProperty(navigator, "credentials", { value: { create }, configurable: true });
    server.use(
      http.post(api(`${BASE}/webauthn/setup`), () =>
        HttpResponse.json({ options: { user: { id: "Mg" }, challenge: "Y2hhbGxlbmdl" }, state: "s" }),
      ),
    );
    const { user } = renderRoute("/kompass/security");
    await user.click(await screen.findByRole("button", { name: "Faktor hinzufügen" }));
    await user.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "Sicherheitsschlüssel" }));
    await user.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "Hinzufügen" }));
    expect(
      await screen.findByText(
        "Dieser Sicherheitsschlüssel ist bereits registriert oder kann hier nicht verwendet werden.",
      ),
    ).toBeInTheDocument();
  });

  it("falls back to a general message when registration fails before the key is asked", async () => {
    statusReturns([], true);
    vi.stubGlobal("PublicKeyCredential", function PublicKeyCredential() {});
    Object.defineProperty(navigator, "credentials", { value: { create: vi.fn() }, configurable: true });
    server.use(
      http.post(api(`${BASE}/webauthn/setup`), () =>
        HttpResponse.json({ options: { user: { id: "Mg" }, challenge: "%%%" }, state: "s" }),
      ),
    );
    const { user } = renderRoute("/kompass/security");
    await user.click(await screen.findByRole("button", { name: "Faktor hinzufügen" }));
    await user.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "Sicherheitsschlüssel" }));
    await user.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "Hinzufügen" }));
    expect(await screen.findByText("Der Sicherheitsschlüssel konnte nicht verwendet werden.")).toBeInTheDocument();
  });

  it("asks to mark the recovery codes by hand when the browser refuses to copy them", async () => {
    statusReturns([APP], true);
    server.use(http.post(api(`${BASE}/recovery-codes`), () => HttpResponse.json({ codes: CODES })));
    const copy = vi
      .spyOn(navigator.clipboard, "writeText")
      .mockRejectedValue(new DOMException("denied", "NotAllowedError"));
    const { user } = renderRoute("/kompass/security");
    await user.click(await screen.findByRole("button", { name: "Neue Codes erzeugen" }));
    await user.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "Erzeugen" }));
    const shown = within(await screen.findByRole("dialog", { name: "Deine Wiederherstellungscodes" }));
    await user.click(shown.getByRole("button", { name: "Kopieren" }));
    expect(copy).toHaveBeenCalledWith(CODES.join("\n"));
    expect(
      await screen.findByText("Kopieren nicht möglich — bitte von Hand markieren."),
    ).toBeInTheDocument();
    expect(screen.queryByText("Codes kopiert.")).toBeNull();
  });
});
