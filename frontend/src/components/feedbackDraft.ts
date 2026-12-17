/**
 * Where the unsent feedback waits. A note that failed to send, or a dialog
 * closed by mistake, must not cost the sender what they typed: it is there
 * again on reopening, through a reload too, and gone once it is sent.
 *
 * Per tab (sessionStorage), so it does not outlive the visit, and per user, as
 * the cart is: on a shared device one user's text must never be shown to the
 * next, let alone sent in their name. Signing out clears it (`auth.tsx`).
 */
const PREFIX = "kompass.feedback.draft";

/** Where the draft of a user is kept; `null` for the visitor not signed in. */
export function draftKey(userId: number | null): string {
  return `${PREFIX}:${userId ?? "anonymous"}`;
}

/** Where the draft was kept before it was per user; dropped, as whose it was is unknown. */
const LEGACY_KEY = PREFIX;

export function readDraft(key: string | null): string {
  if (!key) return "";
  try {
    sessionStorage.removeItem(LEGACY_KEY);
    return sessionStorage.getItem(key) ?? "";
  } catch {
    return ""; // storage disabled: the draft lives as long as the dialog
  }
}

export function writeDraft(key: string | null, text: string) {
  if (!key) return;
  try {
    if (text) sessionStorage.setItem(key, text);
    else sessionStorage.removeItem(key);
  } catch {
    /* storage disabled or full */
  }
}

/** Forgets every draft of this tab, the signed-out visitor's included. */
export function clearDrafts() {
  try {
    const keys = Array.from({ length: sessionStorage.length }, (_, i) => sessionStorage.key(i));
    for (const key of keys) {
      if (key?.startsWith(PREFIX)) sessionStorage.removeItem(key);
    }
  } catch {
    /* storage disabled: nothing was kept */
  }
}
