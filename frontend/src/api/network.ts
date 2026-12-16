/* --- requests that never got an answer --------------------------------------
 *
 * `fetch` rejects with a bare `TypeError` when no response arrives at all: the
 * connection dropped, the device is offline, a proxy reset it, a browser
 * extension blocked it. Its text is the browser's ("Failed to fetch",
 * "NetworkError when attempting to fetch resource.", "Load failed"), English
 * and meaningless to a user, and it used to reach the toasts as it was.
 */

export const NETWORK_ERROR_TEXT =
  "Keine Verbindung zum Server — die Anfrage ist nicht angekommen. " +
  "Bitte prüfe deine Internetverbindung und versuche es erneut.";

/** A request that got no response, worded for the user. */
export class NetworkError extends Error {
  /** The browser's own error, for the console. */
  cause: unknown;

  constructor(cause: unknown) {
    super(NETWORK_ERROR_TEXT);
    this.name = "NetworkError";
    this.cause = cause;
  }
}

/**
 * `fetch`, rejecting with {@link NetworkError} instead of the browser's own
 * error when there is no response. An abort is passed on unchanged: it was
 * asked for, and TanStack Query relies on recognising it.
 *
 * `globalThis.fetch` is looked up on every call, so a test's request mock that
 * replaces it afterwards is used.
 */
export async function apiFetch(input: RequestInfo | URL, init?: RequestInit): Promise<Response> {
  try {
    return await globalThis.fetch(input, init);
  } catch (e) {
    if (e instanceof DOMException && e.name === "AbortError") throw e;
    throw new NetworkError(e);
  }
}
