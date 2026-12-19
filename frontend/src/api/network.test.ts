import { afterEach, describe, expect, it, vi } from "vitest";

import { apiFetch, NETWORK_ERROR_TEXT, NetworkError } from "./network";

describe("apiFetch", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("passes a response through, whatever its status", async () => {
    const response = new Response(null, { status: 500 });
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(response));
    await expect(apiFetch("/api/x")).resolves.toBe(response);
  });

  it("words a request without response for the user, keeping the browser's error", async () => {
    // taxis #678: the browser's own text ("Failed to fetch") reached the toasts.
    const cause = new TypeError("Failed to fetch");
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(cause));
    const error = await apiFetch("/api/feedback", { method: "POST" }).catch((e: unknown) => e);
    expect(error).toBeInstanceOf(NetworkError);
    expect((error as NetworkError).message).toBe(NETWORK_ERROR_TEXT);
    expect((error as NetworkError).cause).toBe(cause);
  });

  it("passes an abort on unchanged", async () => {
    const abort = new DOMException("The user aborted a request.", "AbortError");
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(abort));
    await expect(apiFetch("/api/x")).rejects.toBe(abort);
  });
});
