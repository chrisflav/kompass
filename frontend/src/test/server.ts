import { setupServer } from "msw/node";
import { http, HttpResponse } from "msw";

import { API_BASE } from "../api/client";
import type { CapabilityName, HeldGrants, HeldScope } from "../api/me";
import type { Site } from "../api/site";
import type { TerminChoice, TerminEnums } from "../api/terminEnums";
import type { ActivityEnums, EnumChoice } from "../api/activityEnums";
import type { MemberEnums } from "../api/memberEnums";

/** Absolute URL for an API path, so handlers match what the client actually calls. */
export const api = (path: string) => `${API_BASE}${path}`;

/**
 * The identity every test starts from: a staff member with a handful of
 * permissions but no superuser flag, so permission gating is exercised by
 * default rather than short-circuited.
 */
export const DEFAULT_ME = {
  user_id: 2,
  username: "hannah.becker",
  name: "Hannah Beckers",
  member_id: 7,
  is_staff: true,
  is_superuser: false,
  permissions: [
    "members.add_global_member",
    "members.change_global_member",
    "members.delete_global_member",
    "members.add_group",
    "members.change_group",
    "members.delete_group",
    "members.view_permissionmember",
    "members.add_permissionmember",
    "members.change_permissionmember",
    "members.delete_permissionmember",
    "members.view_permissiongroup",
    "members.add_permissiongroup",
    "members.change_permissiongroup",
    "members.delete_permissiongroup",
    "members.add_membernotelist",
    "members.add_global_freizeit",
    "members.change_global_memberwaitinglist",
    "finance.add_global_statement",
    "finance.may_manage_confirmed_statements",
    "finance.view_ledger",
    "finance.change_ledger",
    "finance.delete_ledger",
    "finance.view_transaction",
    "members.view_klettertreff",
    "members.change_klettertreff",
    "members.view_membernotelist",
    "members.change_membernotelist",
    "members.view_activitycategory",
    "members.change_activitycategory",
    "members.delete_activitycategory",
    "members.view_trainingcategory",
    "members.change_trainingcategory",
    "members.delete_trainingcategory",
    "mailer.view_emailaddress",
    "startpage.view_post",
    "startpage.view_section",
    "startpage.view_faq",
    "startpage.view_link",
    "ludwigsburgalpin.view_termin",
    "feedback.view_feedback",
    "logindata.view_logindatum",
    "logindata.add_logindatum",
    "logindata.change_logindatum",
    "logindata.delete_logindatum",
  ],
  // What those codenames became as roles; every check reads these.
  grants: grant(
    "members.create",
    "members.edit",
    "members.delete",
    "groups.manage",
    "roles.view",
    "roles.manage",
    "notelists.manage",
    "excursions.create",
    "waitinglist.manage",
    "statements.create",
    "statements.manage_paid",
    "ledgers.manage",
    "transactions.view",
    "klettertreff.view",
    "klettertreff.manage",
    "notelists.view",
    "activity_categories.view",
    "activity_categories.manage",
    "training_categories.view",
    "training_categories.manage",
    "mail.addresses.manage",
    "website.manage",
    "events.manage",
    "feedback.view",
    "accounts.view",
    "accounts.manage",
  ),
  leads: { groups: [] as number[], excursions: [] as number[] },
  // Every capability: tests of a hidden entry or button narrow these.
  capabilities: {
    has_member: true,
    send_messages: true,
    create_member: true,
    create_group: true,
    create_excursion: true,
    create_training: true,
    create_klettertreff: true,
    create_note_list: true,
    create_statement: true,
    create_message: true,
    manage_mail_templates: true,
    manage_notification_rules: true,
    view_klettertreff: true,
    view_note_lists: true,
    view_activity_categories: true,
    view_training_categories: true,
    view_transactions: true,
    view_audit: false,
    confirm_dav_membership: true,
  },
  // Nothing hidden: tests of `[fields] <model>_exclude` hide their own.
  hidden_fields: { member: [] as string[], excursion: [] as string[], group: [] as string[] },
};

/**
 * `/me`'s grants holding each of `specs`: a capability name for scope `all`
 * (what a capability without scopes is held at), or `name@scope`.
 */
export function grant(...specs: (CapabilityName | `${CapabilityName}@${HeldScope["scope"]}`)[]): HeldGrants {
  const grants: HeldGrants = {};
  for (const spec of specs) {
    const [name, scope = "all"] = spec.split("@") as [CapabilityName, HeldScope["scope"]?];
    grants[name] = [...(grants[name] ?? []), { scope, groups: [] }];
  }
  return grants;
}

/** Every per-object flag the API sends, allowed: what a fixture without `permissions` gets. */
export const ALL_ALLOWED = Object.fromEntries(
  [
    "view",
    "change",
    "delete",
    "submit",
    "add_bill",
    "process",
    "add_transactions",
    "delete_transactions",
    "edit_transactions",
    "confirm",
    "unconfirm",
    "summary",
    "upload_proof",
    "send",
    "invite",
    "documents",
    "ljp_documents",
    "ljp_proofs",
    "create_statement",
    "request_echo",
    "invite_as_user",
    "request_password_reset",
    "request_registration_form",
    "confirm_dav_membership",
    "demote_to_waiter",
    "promote",
    "view_history",
  ].map((flag) => [flag, true]),
);

/** `/me`'s capabilities with none granted, for a test of a hidden entry or button. */
export const NO_CAPABILITIES = Object.fromEntries(
  Object.keys(DEFAULT_ME.capabilities).map((name) => [name, false]),
) as typeof DEFAULT_ME.capabilities;

/** Per-object `permissions` allowing every action but `flags`. */
export function denying(...flags: string[]) {
  return { ...ALL_ALLOWED, ...Object.fromEntries(flags.map((flag) => [flag, false])) };
}

/**
 * `body` with `permissions` filled in on every object that has an `id` and no
 * `permissions` of its own, at any depth: a statement's bills and a list's
 * rows get them as well as the statement or the list itself.
 *
 * Fixtures predate the per-object flags, and they describe what a page shows to
 * somebody who may act on it; a test of a hidden action states its flags.
 */
export function withDefaultPermissions(body: unknown): unknown {
  if (Array.isArray(body)) return body.map(withDefaultPermissions);
  if (!body || typeof body !== "object") return body;
  const filled = Object.fromEntries(
    Object.entries(body).map(([key, value]) => [
      key,
      key === "permissions" ? value : withDefaultPermissions(value),
    ]),
  );
  return "id" in filled && !("permissions" in filled)
    ? { ...filled, permissions: ALL_ALLOWED }
    : filled;
}

/**
 * The deployment every test runs against. The chrome asks for this on every
 * page, so it belongs in the base handlers rather than in each test; a test
 * that cares about a different section overrides it with {@link useSite}.
 *
 * Typed against the generated contract, so a field the API drops or renames
 * breaks the fixture here rather than going unnoticed in the tests that use it.
 */
export const DEFAULT_SITE: Site = {
  name: "Ludwigsburg",
  display_name: "JDAV Ludwigsburg",
  dav_section: "Schwaben",
  dav_number_prefix: "114/",
  street: "Musterweg 1",
  town: "71634 Ludwigsburg",
  telephone: "07141 123456",
  contact_mail: "info@example.org",
  responsible_mail: "verantwortlich@example.org",
  latitude: 48.8974,
  longitude: 9.1916,
  version: "2.0.1",
  build_sha: "",
  instance_label: "",
  instance_color: "",
  redirect_url: "",
};

/**
 * The Termin choice lists `/enums` serves. The SPA no longer carries them, so
 * this fixture stands in for `ludwigsburgalpin.models`; the second argument is
 * the field's model default, which a blank create form preselects.
 */
const choices = (
  options: [string, string][],
  defaultValue: string | null = null,
): TerminChoice[] =>
  options.map(([value, label]) => ({ value, label, default: value === defaultValue }));

export const TERMIN_ENUMS: TerminEnums = {
  // `group` has no model default, so nothing in its list is marked.
  group: choices([
    ["ASG", "Alpinsportgruppe"],
    ["OGB", "Ortsgruppe Bietigheim"],
    ["OGV", "Ortsgruppe Vaihingen"],
    ["JUG", "Jugend"],
    ["FAM", "Familie"],
    ["Ü30", "Ü30"],
    ["MTB", "Mountainbike"],
    ["RA", "RegioAktiv"],
    ["SEK", "Sektion"],
  ]),
  category: choices(
    [
      ["WAN", "Wandern"],
      ["BW", "Bergwandern"],
      ["KST", "Klettersteig"],
      ["KL", "Klettern"],
      ["SKI", "Piste, Loipe"],
      ["SCH", "Schneeschuhgehen"],
      ["ST", "Skitour"],
      ["STH", "Skihochtour"],
      ["HT", "Hochtour"],
      ["MTB", "Mountainbike"],
      ["AUS", "Ausbildung"],
      ["SON", "Sonstiges z.B. Treffen"],
    ],
    "SON",
  ),
  condition: choices(
    [
      ["gering", "gering"],
      ["mittel", "mittel"],
      ["groß", "groß"],
      ["sehr groß", "sehr groß"],
    ],
    "mittel",
  ),
  technik: choices(
    [
      ["leicht", "leicht"],
      ["mittel", "mittel"],
      ["schwer", "schwer"],
      ["sehr schwer", "sehr schwer"],
    ],
    "mittel",
  ),
  saison: choices(
    [
      ["ganzjährig", "ganzjährig"],
      ["Indoor", "Indoor"],
      ["Sommer", "Sommer"],
      ["Winter", "Winter"],
    ],
    "ganzjährig",
  ),
  eventart: choices(
    [
      ["Einzeltermin", "Einzeltermin"],
      ["Mehrtagesevent", "Mehrtagesevent"],
      ["Regelmäßiges Event/Training", "Regelmäßiges Event/Training"],
      ["Tagesevent", "Tagesevent"],
      ["Wochenendevent", "Wochenendevent"],
    ],
    "Einzeltermin",
  ),
  klassifizierung: choices(
    [
      ["Gemeinschaftstour", "Gemeinschaftstour"],
      ["Ausbildung", "Ausbildung"],
    ],
    "Gemeinschaftstour",
  ),
};

/**
 * The Group/Freizeit/ActivityCategory/LJPProposal choice lists
 * `/activities/enums` serves. The SPA no longer carries them, so this fixture
 * stands in for `members.models`; the second argument is the field's model
 * default, which a blank create form preselects.
 */
const activityChoices = <V extends string | number>(
  options: [V, string][],
  defaultValue: V | null = null,
): EnumChoice[] =>
  options.map(([value, label]) => ({ value, label, default: value === defaultValue }));

const ACTIVITY_ENUMS: ActivityEnums = {
  // `weekday` has no model default, so nothing in its list is marked.
  weekday: activityChoices([
    [0, "Montag"],
    [1, "Dienstag"],
    [2, "Mittwoch"],
    [3, "Donnerstag"],
    [4, "Freitag"],
    [5, "Samstag"],
    [6, "Sonntag"],
  ]),
  // `difficulty` has no model default either.
  difficulty: activityChoices([
    [1, "leicht"],
    [2, "mittel"],
    [3, "schwer"],
  ]),
  // `tour_type` has no model default either.
  tour_type: activityChoices([
    [0, "Gemeinschaftstour"],
    [1, "Führungstour"],
    [2, "Ausbildung"],
  ]),
  tour_approach: activityChoices(
    [
      [0, "Muskelkraft"],
      [1, "ÖPNV"],
      [2, "Fahrgemeinschaften"],
    ],
    0,
  ),
  // `ljp_category` (ActivityCategory) has no model default either.
  ljp_category: activityChoices([
    ["Winter", "Winter"],
    ["Skibergsteigen", "Skibergsteigen"],
    ["Klettern", "Klettern"],
    ["Bergsteigen", "Bergsteigen"],
    ["Theorie", "Theorie"],
    ["Sonstiges", "Sonstiges"],
  ]),
  category: activityChoices(
    [
      [2, "Themenorientierte Bildungsmaßnahme"],
      [1, "Jugendleiter*innenweiterbildung"],
    ],
    2,
  ),
  goal: activityChoices(
    [
      [1, "Qualifizierung"],
      [2, "Partizipation"],
      [3, "Persönlichkeitsentwicklung"],
      [4, "Umwelt"],
    ],
    1,
  ),
  // `not_bw_reason` is nullable with no real model default, so nothing in its
  // list is marked.
  not_bw_reason: activityChoices([
    [1, "aufgrund der Lehrgangsinhalte"],
    [2, "trägereigene Räumlichkeiten"],
    [3, "Grenznähe"],
    [4, "wirtschaftliche Sparsamkeit"],
  ]),
};

/**
 * The gender choices `/api/members/public/enums` serves. Mirrors
 * `Member.gender_choices` (0/1/2) so `GenderSelect` renders without a mock in
 * every test that opens one of the public flows.
 */
const MEMBER_ENUMS: MemberEnums = {
  // `gender` has no model default, so nothing in its list is marked.
  gender: activityChoices([
    [0, "Männlich"],
    [1, "Weiblich"],
    [2, "Divers"],
  ]),
};

/** Handlers present in every test; individual tests override with `server.use`. */
const baseHandlers = [
  http.get(api("/api/members/me"), () => HttpResponse.json(DEFAULT_ME)),
  // Every sign-out tells the backend; a test checking what it sends overrides it.
  http.get(api("/api/logindata/csrf"), () => HttpResponse.json({ token: "csrf-token" })),
  http.post(api("/api/logindata/logout"), () => new HttpResponse(null, { status: 204 })),
  // Anonymised tokens are off unless a test switches them on.
  http.get(api("/api/logindata/tokens/options"), () =>
    HttpResponse.json({ anonymised: false, feedback_providers: [] }),
  ),
  http.get(api("/api/startpage/public/site"), () => HttpResponse.json(DEFAULT_SITE)),
  // The deployment wrote no texts of its own unless a test says otherwise.
  http.get(api("/api/startpage/public/content"), () =>
    HttpResponse.json({ impressum: "", faq: "", group_introduction: "" }),
  ),
  // Every Termin form builds its selects from these, so they belong here
  // rather than in each test that opens one.
  http.get(api("/api/ludwigsburgalpin/enums"), () => HttpResponse.json(TERMIN_ENUMS)),
  http.get(api("/api/ludwigsburgalpin/public/enums"), () => HttpResponse.json(TERMIN_ENUMS)),
  // Every activities form (Groups/Excursions/Categories) builds its choice
  // selects from these, so they belong here rather than in each test that
  // opens one.
  http.get(api("/api/members/activities/enums"), () => HttpResponse.json(ACTIVITY_ENUMS)),
  // Every public flow's `GenderSelect` builds its options from this, so it
  // belongs here rather than in each test that renders one.
  http.get(api("/api/members/public/enums"), () => HttpResponse.json(MEMBER_ENUMS)),
  // The leader pickers of groups, excursions and Klettertreffs offer the youth
  // leaders; the signed-in user is one, so a new activity starts with them.
  http.get(api("/api/members/youth-leaders/options"), () =>
    HttpResponse.json([{ id: DEFAULT_ME.member_id, name: DEFAULT_ME.name }]),
  ),
  // The message composer offers the user's templates; none unless a test says so.
  http.get(api("/api/mailer/templates"), () => HttpResponse.json([])),
];

export const server = setupServer(...baseHandlers);

/* --- helpers for the common overrides ------------------------------------ */

/** Replace `/api/members/me` for one test (e.g. to drop a permission). */
export function useMe(overrides: Partial<typeof DEFAULT_ME>) {
  server.use(
    http.get(api("/api/members/me"), () =>
      HttpResponse.json({ ...DEFAULT_ME, ...overrides }),
    ),
  );
}

/**
 * A `/api/members/refs` handler searching `members` as the API does: every
 * word of `q` in the name. Each request's query lands in `requests`, if given.
 */
export function memberRefsFrom(
  members: { id: number; name: string }[],
  requests?: URLSearchParams[],
) {
  return http.get(api("/api/members/refs"), ({ request }) => {
    const params = new URL(request.url).searchParams;
    requests?.push(params);
    const words = (params.get("q") ?? "").toLowerCase().split(/\s+/).filter(Boolean);
    return HttpResponse.json(
      members.filter((m) => words.every((w) => m.name.toLowerCase().includes(w))),
    );
  });
}

/** Replace `/api/startpage/public/site` for one test (e.g. another section). */
export function useSite(overrides: Partial<Site>) {
  server.use(
    http.get(api("/api/startpage/public/site"), () =>
      HttpResponse.json({ ...DEFAULT_SITE, ...overrides }),
    ),
  );
}

/** A django-ninja request-validation 422 (a list of pydantic error objects). */
export function ninjaValidation(
  items: { loc: (string | number)[]; msg: string; type: string }[],
) {
  return HttpResponse.json({ detail: items }, { status: 422 });
}

/** Our own `ValidationError` 422 (flat messages plus a per-field map). */
export function djangoValidation(errors: Record<string, string[]>) {
  return HttpResponse.json(
    { detail: Object.values(errors).flat(), errors },
    { status: 422 },
  );
}

/** The file names in a multipart request body, in order. */
export async function multipartFilenames(request: Request): Promise<string[]> {
  const fd = await request.formData();
  return [...fd.values()].filter((v): v is File => v instanceof File).map((f) => f.name);
}

/** The plain (non-file) fields of a multipart request body. */
export async function multipartFields(request: Request): Promise<Record<string, string>> {
  const fd = await request.formData();
  const out: Record<string, string> = {};
  for (const [k, v] of fd.entries()) {
    if (typeof v === "string") out[k] = v;
  }
  return out;
}

export { http, HttpResponse };
