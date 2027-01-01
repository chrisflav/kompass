import { useQuery } from "@tanstack/react-query";

import { getToken, markSignedIn } from "../auth";
import { API_BASE } from "./client";
import type { components } from "./schema";

/** What the user may do beyond single objects: navigation and "Neu …" buttons. */
export type Capabilities = components["schemas"]["Capabilities"];
export type Capability = Exclude<keyof Capabilities, "has_member">;
/** A right of the capability registry (`access/capabilities.py`), e.g. `members.view`. */
export type CapabilityName = components["schemas"]["CapabilityName"];
/** One scope a capability is held at, with the groups a `groups` scope names. */
export type HeldScope = components["schemas"]["ScopeOut"];
/** Every capability the caller holds, with its scopes; one not held is absent. */
export type HeldGrants = Partial<Record<CapabilityName, HeldScope[]>>;
/** The fields this deployment hides, per model (`[fields] <model>_exclude`). */
export type HiddenFields = components["schemas"]["HiddenFields"];

/** The authenticated user's identity, from `GET /api/members/me`. */
export interface Me {
  user_id: number;
  username: string;
  name: string;
  /** null for accounts without a linked Member (e.g. a pure admin login). */
  member_id: number | null;
  is_staff: boolean;
  is_superuser: boolean;
  /**
   * The codenames of the old permission tables. Kept while the backend sends
   * them; every check reads `grants` instead.
   */
  permissions: string[];
  /** What the user holds by their roles: capability → scopes. See `useGrant`. */
  grants: HeldGrants;
  /** The groups and excursions the scopes `led_groups` / `led_excursions` reach. */
  leads: { groups: number[]; excursions: number[] };
  /**
   * Each answered by the check of the endpoint it stands for, e.g.
   * `create_statement` by `POST /finance/statements`'s.
   */
  capabilities: Partial<Capabilities>;
  /** Fields the deployment does not use; see `useHiddenFields`. */
  hidden_fields: Partial<HiddenFields>;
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
    grants: me.grants ?? {},
    leads: me.leads ?? { groups: [], excursions: [] },
    capabilities: me.capabilities ?? {},
    hidden_fields: me.hidden_fields ?? {},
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
 * The object a scoped capability is asked about, as far as its scopes see it:
 * the groups it belongs to (`groups`, `led_groups`), its excursion
 * (`led_excursions`), the member who created it (`own`) and the member it is
 * (`self`). Leave out what the object does not have.
 */
export interface GrantTarget {
  groups?: readonly number[];
  excursion?: number | null;
  creator?: number | null;
  member?: number | null;
}

/**
 * Whether `me` holds `capability`: at any scope without `target`, at scope
 * `all` for `"all"` (what an old global codename meant), or at a scope reaching
 * `target`. A superuser's grants already list every capability at `all`.
 *
 * For an object the API sent, prefer its own `permissions` flags (`allows`):
 * they are the endpoint's answer. This is for what has no object yet, or a
 * list of ids the page knows.
 */
export function holds(
  me: Pick<Me, "grants" | "leads" | "member_id"> | undefined,
  capability: CapabilityName,
  target?: "all" | GrantTarget,
): boolean {
  const held = me?.grants[capability];
  if (!held?.length) return false;
  if (target === undefined) return true;
  if (target === "all") return held.some((g) => g.scope === "all");
  const inAny = (ids: readonly number[] | undefined, among: readonly number[]) =>
    (ids ?? []).some((id) => among.includes(id));
  const self = me?.member_id ?? null;
  return held.some((grant) => {
    switch (grant.scope) {
      case "all":
        return true;
      case "groups":
        return inAny(target.groups, grant.groups);
      case "led_groups":
        return inAny(target.groups, me?.leads.groups ?? []);
      case "led_excursions":
        return target.excursion != null && (me?.leads.excursions ?? []).includes(target.excursion);
      case "own":
        return self !== null && target.creator === self;
      case "self":
        return self !== null && target.member === self;
    }
  });
}

/**
 * What the user may do, for hiding actions the API would refuse.
 *
 * Purely cosmetic: the API re-checks every request. Each check names the
 * capability the endpoint's guard asks for, so the two answer alike.
 */
export function usePermissions() {
  const me = useMe();
  const data = me.data;
  const capabilities = data?.capabilities;
  return {
    /**
     * Whether the API lets the user do `capability` (`GET /members/me`'s
     * `capabilities`): the endpoint's own answer, for the checks with one.
     */
    capable: (capability: Capability) => capabilities?.[capability] ?? false,
    /** Whether the user holds `capability`; see `holds` for `target`. */
    has: (capability: CapabilityName, target?: "all" | GrantTarget) =>
      holds(data, capability, target),
    /** Whether the user holds at least one of `capabilities`, at any scope. */
    hasAny: (...names: CapabilityName[]) => names.some((name) => holds(data, name)),
    /** False until `/me` has answered, so nothing flashes before it is known. */
    loaded: data !== undefined,
    isSuperuser: data?.is_superuser ?? false,
  };
}

/** Whether the user holds `capability` (at `target`, see `holds`). False until `/me` answered. */
export function useGrant(capability: CapabilityName, target?: "all" | GrantTarget): boolean {
  return holds(useMe().data, capability, target);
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

/** A model whose fields a deployment may hide. */
export type FieldModel = keyof HiddenFields;

/**
 * The fields the deployment hides (`[fields] <model>_exclude` in its
 * settings.toml): left out of forms, detail pages and list columns. The API
 * still sends and accepts them, so their values are kept; a hidden field is
 * just never shown or sent.
 */
export function useHiddenFields() {
  const hidden = useMe().data?.hidden_fields;
  const hides = (model: FieldModel, field: string) => hidden?.[model]?.includes(field) ?? false;
  return {
    /** Whether `field` of `model` is shown. */
    shown: (model: FieldModel, field: string) => !hides(model, field),
    /** `items` if `field` of `model` is shown, else none: spread into a list of rows, columns or inputs. */
    when: <T>(model: FieldModel, field: string, ...items: T[]): T[] =>
      hides(model, field) ? [] : items,
    /** `rows` without those naming a hidden field. */
    rows: <R extends { field?: string }>(rows: R[], model: FieldModel): R[] =>
      rows.filter((row) => !row.field || !hides(model, row.field)),
    /**
     * `body` without the hidden fields of `model`, also under their id names
     * (`user` as `user_id`, `leiters` as `leiter_ids`), so a save leaves them as
     * they are.
     */
    omit: <B extends object>(body: B, model: FieldModel): B => {
      const names = new Set(
        (hidden?.[model] ?? []).flatMap((f) => [
          f,
          `${f}_id`,
          `${f}_ids`,
          `${f.replace(/s$/, "")}_ids`,
        ]),
      );
      return Object.fromEntries(Object.entries(body).filter(([key]) => !names.has(key))) as B;
    },
  };
}
