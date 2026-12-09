import { useQuery } from "@tanstack/react-query";

import { getToken, markSignedIn } from "../auth";
import { API_BASE } from "./client";
import type { components } from "./schema";

/** What the user may do beyond single objects: navigation and "Neu …" buttons. */
export type Capabilities = components["schemas"]["Capabilities"];
export type Capability = Exclude<keyof Capabilities, "has_member">;

/** The authenticated user's identity, from `GET /api/members/me`. */
export interface Me {
  user_id: number;
  username: string;
  name: string;
  /** null for accounts without a linked Member (e.g. a pure admin login). */
  member_id: number | null;
  is_staff: boolean;
  is_superuser: boolean;
  /** Global permission codenames ("app.codename") the user holds. */
  permissions: string[];
  /**
   * Each answered by the check of the endpoint it stands for, e.g.
   * `create_statement` by `POST /finance/statements`'s.
   */
  capabilities: Partial<Capabilities>;
}

/** The fallback wording when the refusal carries no message of its own. */
export const NO_ACCESS_TEXT =
  "Dein Konto hat keinen Zugang zu Kompass. Falls es ihn haben sollte, wende dich bitte an die Administration.";

/**
 * The account is signed in but has no Kompass access (`is_staff`, "Kompass-
 * Zugang"): the API refuses every request with a 403 whose `code` is
 * `no_access`. Told apart from any other failure so the workspace can show a
 * screen saying so instead of a page of errors.
 */
export class NoAccessError extends Error {}

/** The no-access refusal in a 403 body, or null when the body is anything else. */
async function noAccess(res: Response): Promise<NoAccessError | null> {
  if (res.status !== 403) return null;
  let body: unknown;
  try {
    body = await res.json();
  } catch {
    return null;
  }
  if (!body || typeof body !== "object") return null;
  const { code, detail } = body as { code?: unknown; detail?: unknown };
  if (code !== "no_access") return null;
  return new NoAccessError(typeof detail === "string" && detail.trim() ? detail : NO_ACCESS_TEXT);
}

async function fetchMe(): Promise<Me> {
  const token = getToken();
  const res = await fetch(`${API_BASE}/api/members/me`, {
    headers: token ? { Authorization: `Bearer ${token}` } : {},
  });
  if (!res.ok) {
    throw (await noAccess(res)) ?? new Error("Konnte aktuelle Anmeldung nicht laden.");
  }
  // The first answer that proves the token works ends the login's loop guard.
  markSignedIn();
  const me = (await res.json()) as Me;
  // Older backends did not send these; treat them as "no extra rights" rather
  // than letting `undefined` blow up a permission check.
  return {
    ...me,
    is_superuser: me.is_superuser ?? false,
    permissions: me.permissions ?? [],
    capabilities: me.capabilities ?? {},
  };
}

/**
 * The current user. Fetched once the token exists; cached for the session. Kept
 * outside the openapi-fetch client (like the login call) so adding the `/me`
 * route needs no schema regeneration.
 */
export function useMe() {
  return useQuery({
    queryKey: ["me"],
    queryFn: fetchMe,
    enabled: Boolean(getToken()),
    staleTime: 5 * 60_000,
    retry: false,
  });
}

/**
 * Global permission check for hiding actions the backend would refuse.
 *
 * The Django admin hid buttons the user had no permission for; the SPA showed
 * every "Neu …" button unconditionally and let the click fail with a 403 after
 * the user had filled in a whole modal. This restores the admin's behaviour.
 *
 * Purely cosmetic: the API re-checks every request, and object-level rules
 * (which depend on the row) are still only decided server-side.
 */
export function usePermissions() {
  const me = useMe();
  const granted = me.data?.permissions;
  const superuser = me.data?.is_superuser ?? false;
  const capabilities = me.data?.capabilities;
  return {
    /**
     * Whether the API lets the user do `capability` (`GET /members/me`'s
     * `capabilities`). Prefer this to `can` wherever there is one: it is the
     * endpoint's own answer, not a guess from a codename.
     */
    capable: (capability: Capability) => capabilities?.[capability] ?? false,
    /** Whether the user holds every one of `codenames` ("app.codename"). */
    can: (...codenames: string[]) =>
      superuser || codenames.every((c) => granted?.includes(c) ?? false),
    /** Whether the user holds at least one of `codenames`. */
    canAny: (...codenames: string[]) =>
      superuser || codenames.some((c) => granted?.includes(c) ?? false),
    /** False until `/me` has answered, so nothing flashes before it is known. */
    loaded: granted !== undefined,
    isSuperuser: superuser,
  };
}

/** The per-object flags of an API response (`permissions`, e.g. `{change, delete}`). */
type WithPermissions = { permissions?: object } | null | undefined;

/**
 * Whether the API lets the user take `action` on `obj`, read off the object's
 * own `permissions` (each flag is the answer of the endpoint's check). False
 * while the object has not loaded.
 */
export function allows<T extends WithPermissions>(
  obj: T,
  action: T extends { permissions: infer P } ? keyof P & string : string,
): boolean {
  const flags = obj?.permissions as Record<string, boolean | undefined> | undefined;
  return flags?.[action] ?? false;
}
