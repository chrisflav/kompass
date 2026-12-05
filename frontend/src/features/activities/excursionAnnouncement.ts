/**
 * The announcement of an excursion, following the DAV website.
 *
 * Leaders describe an excursion as a Kurs, a Tour or a Veranstaltung. Which
 * fields that takes depends on the kind, and the fields come in three steps —
 * Ausschreibung, Details, Organisation & Anmeldung — each unlocked once the
 * one before it has everything it needs.
 *
 * What a step needs lives here, in one place. The fields the DAV website
 * itself requires are always needed; for the others these are the defaults
 * until a section can set them itself.
 */

export type ExcursionKind = "course" | "tour" | "event";

/** The tour types the model knows (Gemeinschafts-, Führungstour, Ausbildung). */
export const COMMUNITY_TOUR = 0;
export const GUIDED_TOUR = 1;
export const TRAINING = 2;

/**
 * What leaders choose an excursion as. Each offer fixes the kind the DAV
 * website shows (Kurs, Tour, Veranstaltung) and the tour type; an Ausbildung
 * is either a Kurs or a tour that teaches. A Veranstaltung has no tour type
 * of its own and keeps whatever is stored.
 */
export type OfferId = "community" | "course" | "training_tour" | "guided" | "event";

export interface Offer {
  value: OfferId;
  label: string;
  kind: ExcursionKind;
  tourType: number | null;
  text: string;
}

export const OFFERS: Offer[] = [
  {
    value: "community",
    label: "Gemeinschaftstour",
    kind: "tour",
    tourType: COMMUNITY_TOUR,
    text:
      "Alle gehen auf eigene Verantwortung und könnten die Tour auch ohne Leitung schaffen. " +
      "Die Leitung organisiert nur.",
  },
  {
    value: "course",
    label: "Ausbildung: Kurs",
    kind: "course",
    tourType: TRAINING,
    text:
      "Teilnehmende lernen etwas Bestimmtes, z. B. in einem Kletter-, Lawinen- oder " +
      "Erste-Hilfe-Kurs. Ein Kurs hat ein Kursziel und eine Kursstufe.",
  },
  {
    value: "training_tour",
    label: "Ausbildung: Tour",
    kind: "tour",
    tourType: TRAINING,
    text:
      "Unterwegs am Berg entscheiden und handeln die Teilnehmenden unter Aufsicht selbst " +
      "und sammeln Erfahrung. Auf der Webseite erscheint sie als Tour.",
  },
  {
    value: "guided",
    label: "Führungstour",
    kind: "tour",
    tourType: GUIDED_TOUR,
    text:
      "Die Leitung trägt die volle Verantwortung und entscheidet verbindlich. Auch Unerfahrene " +
      "können mit, die Gruppe bleibt klein genug für die Übersicht.",
  },
  {
    value: "event",
    label: "Veranstaltung",
    kind: "event",
    tourType: null,
    text: "Vortrag, Treffen, Feier oder Arbeitseinsatz, ohne Tour.",
  },
];

/** The four choices when an excursion is created, in the order the DAV explains them. */
export const OFFER_CARDS: { label: string; text: string; offers: OfferId[] }[] = [
  { label: "Gemeinschaftstour", text: OFFERS[0].text, offers: ["community"] },
  {
    label: "Ausbildung",
    text:
      "Kurs oder Ausbildungstour: Die Leitung ist Trainer*in oder Jugendleiter*in, die " +
      "Teilnehmenden lernen, Touren selbständig und sicher zu gehen.",
    offers: ["course", "training_tour"],
  },
  { label: "Führungstour", text: OFFERS[3].text, offers: ["guided"] },
  { label: "Veranstaltung", text: OFFERS[4].text, offers: ["event"] },
];

export function offer(id: string): Offer | undefined {
  return OFFERS.find((o) => o.value === id);
}

/** The offer an excursion is, from its kind and tour type; "" before the kinds. */
export function offerOf(kind: string, tourType: number | string): OfferId | "" {
  if (kind === "course") return "course";
  if (kind === "event") return "event";
  if (kind !== "tour") return "";
  const t = Number(tourType);
  if (t === GUIDED_TOUR) return "guided";
  if (t === TRAINING) return "training_tour";
  return "community";
}

export type StepId = "announcement" | "details" | "organisation";

const ALL: ExcursionKind[] = ["course", "tour", "event"];
const TRIPS: ExcursionKind[] = ["course", "tour"];

interface FieldRule {
  label: string;
  step: StepId;
  /** The kinds the field is asked for. */
  kinds: ExcursionKind[];
  /** The kinds for which it has to be filled before the next step opens. */
  required: ExcursionKind[];
  /** Another form field that fills it as well, e.g. a free text instead of a choice. */
  orField?: string;
  /** Asked for an excursion from before the kinds, which has no Details step. */
  withoutKind?: boolean;
}

/** Keyed by the form's field names. */
export const ANNOUNCEMENT_FIELDS: Record<string, FieldRule> = {
  // Ausschreibung
  kind: { label: "Art", step: "announcement", kinds: ALL, required: ALL },
  name: { label: "Titel", step: "announcement", kinds: ALL, required: ALL },
  subtitle: { label: "Untertitel", step: "announcement", kinds: ALL, required: [] },
  course_level_id: {
    label: "Kursstufe",
    step: "announcement",
    kinds: ["course"],
    required: ["course"],
  },
  date: { label: "Termin", step: "announcement", kinds: ALL, required: ALL },
  date_text: { label: "Alternativer Termintext", step: "announcement", kinds: ALL, required: [] },
  venue_id: { label: "Veranstaltungsort", step: "announcement", kinds: ALL, required: [] },
  place: {
    label: "Veranstaltungsort oder Stützpunkt",
    step: "announcement",
    kinds: ALL,
    required: ALL,
  },
  destination: { label: "Zielort(e)", step: "announcement", kinds: ALL, required: [] },
  group_ids: { label: "Gruppen", step: "announcement", kinds: ALL, required: ALL },
  jugendleiter_ids: { label: "Leitung", step: "announcement", kinds: ALL, required: ALL },
  description: { label: "Beschreibung", step: "announcement", kinds: ALL, required: ALL },
  // Details. A Veranstaltung has no sport; the sport is either one of the
  // activity categories or a free text.
  activity_ids: {
    label: "Sportart",
    step: "details",
    kinds: TRIPS,
    required: TRIPS,
    orField: "sport_text",
    withoutKind: true,
  },
  technique_id: { label: "Technik", step: "details", kinds: ["tour"], required: [] },
  fitness_id: { label: "Kondition", step: "details", kinds: ["tour"], required: [] },
  season_id: { label: "Saison/Programm", step: "details", kinds: TRIPS, required: TRIPS },
  event_type_id: { label: "Eventart", step: "details", kinds: TRIPS, required: [] },
  elevation_gain: {
    label: "Höhenmeter pro Etappe",
    step: "details",
    kinds: ["tour"],
    required: [],
  },
  distance: { label: "Strecke pro Etappe (km)", step: "details", kinds: ["tour"], required: [] },
  stage_duration: {
    label: "Dauer pro Etappe (h)",
    step: "details",
    kinds: ["tour"],
    required: [],
  },
  course_goal: { label: "Kursziel", step: "details", kinds: ["course"], required: ["course"] },
  course_content: { label: "Inhalte", step: "details", kinds: ["course"], required: ["course"] },
  prerequisites: { label: "Voraussetzungen", step: "details", kinds: TRIPS, required: TRIPS },
  equipment: { label: "Ausrüstung", step: "details", kinds: TRIPS, required: TRIPS },
  // Organisation & Anmeldung
  max_participants: {
    label: "Max. Teilnehmerzahl",
    step: "organisation",
    kinds: ALL,
    required: ALL,
  },
  prices: { label: "Preise", step: "organisation", kinds: ALL, required: ALL },
  pre_meeting: { label: "Vorbesprechung", step: "organisation", kinds: ALL, required: [] },
  meeting_point: { label: "Treffpunkt", step: "organisation", kinds: ALL, required: ALL },
  public_transport: {
    label: "Öffentliche Anreise",
    step: "organisation",
    kinds: ALL,
    required: [],
  },
  travel_notes: { label: "Anreisehinweise", step: "organisation", kinds: ALL, required: [] },
};

function asKind(kind: string): ExcursionKind | null {
  return (ALL as string[]).includes(kind) ? (kind as ExcursionKind) : null;
}

/**
 * Whether `field` is asked for an excursion of `kind`. An excursion from
 * before the kinds still shows what every kind has in common.
 */
export function shows(field: string, kind: string): boolean {
  const rule = ANNOUNCEMENT_FIELDS[field];
  // A field outside the announcement (Code, Stützpunkt, …) shows for every kind.
  if (!rule) return true;
  const k = asKind(kind);
  if (k === null) return rule.kinds.length === ALL.length || rule.withoutKind === true;
  return rule.kinds.includes(k);
}

/** Whether `field` has to be filled for an excursion of `kind`. */
export function isRequired(field: string, kind: string): boolean {
  const k = asKind(kind);
  if (field === "kind") return true;
  return k !== null && (ANNOUNCEMENT_FIELDS[field]?.required.includes(k) ?? false);
}

/** A field's label, marked when it has to be filled. */
export function fieldLabel(field: string, kind: string): string {
  const label = ANNOUNCEMENT_FIELDS[field]?.label ?? field;
  return isRequired(field, kind) ? `${label} *` : label;
}

/** The form keeps every value as a string or, for several choices, a list. */
function filled(value: unknown): boolean {
  if (Array.isArray(value)) return value.length > 0;
  return typeof value === "string" && value.trim() !== "";
}

/** A ready-made text for a long text field; only what the checks need. */
export interface TextBlock {
  field: string;
  title: string;
  text: string;
  required: boolean;
  active: boolean;
}

/** Text compared without regard to line breaks and runs of spaces. */
function squeezed(text: string): string {
  return text.replace(/\s+/g, " ").trim();
}

/** Whether `field`'s text holds `block` as it was given. */
export function holdsBlock(value: unknown, block: TextBlock): boolean {
  return typeof value === "string" && squeezed(value).includes(squeezed(block.text));
}

/**
 * The required blocks of `field` that its text does not hold (unchanged) yet,
 * for an excursion of `kind`.
 */
export function missingBlocks(
  field: string,
  kind: string,
  value: unknown,
  blocks: TextBlock[],
): TextBlock[] {
  return blocks.filter(
    (b) =>
      b.field === field && b.active && b.required && shows(field, kind) && !holdsBlock(value, b),
  );
}

/**
 * What `step` still needs, in the order it is asked: the labels of empty
 * required fields, then the required text blocks a field lacks.
 */
export function missingIn(
  step: StepId,
  kind: string,
  values: Record<string, unknown>,
  blocks: TextBlock[] = [],
): string[] {
  const fields = Object.entries(ANNOUNCEMENT_FIELDS).filter(([, rule]) => rule.step === step);
  const empty = fields
    .filter(([field]) => isRequired(field, kind))
    .filter(
      ([field, rule]) => !filled(values[field]) && !(rule.orField && filled(values[rule.orField])),
    )
    .map(([, rule]) => rule.label);
  const lacking = fields.flatMap(([field, rule]) =>
    missingBlocks(field, kind, values[field], blocks).map((b) => `${rule.label}: „${b.title}“`),
  );
  return [...empty, ...lacking];
}

/**
 * The steps open for an excursion: Ausschreibung always; Details (Kurs and
 * Tour only) once the Ausschreibung is complete; Organisation & Anmeldung
 * once everything before it is.
 */
export function openSteps(
  kind: string,
  values: Record<string, unknown>,
  blocks: TextBlock[] = [],
): StepId[] {
  const steps: StepId[] = ["announcement"];
  const k = asKind(kind);
  if (k === null || missingIn("announcement", k, values, blocks).length > 0) return steps;
  if (TRIPS.includes(k)) {
    steps.push("details");
    if (missingIn("details", k, values, blocks).length > 0) return steps;
  }
  steps.push("organisation");
  return steps;
}

/* --- suggestions ---------------------------------------------------------- */

/** The LJP category a sport given as free text suggests. */
export const LJP_OTHER = "Sonstiges";

/** The DAV's names for the entries a suggestion picks. */
export const SEASON_SUMMER = "Sommer";
export const SEASON_WINTER = "Winter";

/** LJP categories whose sport belongs to the winter whatever the month. */
const WINTER_SPORTS = ["Winter", "Skibergsteigen"];

function dayNumber(day: string): number {
  return Date.UTC(Number(day.slice(0, 4)), Number(day.slice(5, 7)) - 1, Number(day.slice(8, 10)));
}

/**
 * The Eventart a termin suggests: one day with a time of day is an
 * Einzeltermin, a whole day a Tagesevent, Friday or Saturday to Sunday a
 * Wochenendevent, anything longer a Mehrtagesevent. A regular training is
 * chosen by hand.
 */
export function suggestEventType(termin: {
  date: string;
  end: string;
  date_time: string;
  end_time: string;
}): string | null {
  if (!termin.date) return null;
  const start = dayNumber(termin.date);
  const end = termin.end ? dayNumber(termin.end) : start;
  const days = Math.round((end - start) / 86_400_000);
  if (days <= 0) return termin.date_time || termin.end_time ? "Einzeltermin" : "Tagesevent";
  const startDay = new Date(start).getUTCDay();
  const endDay = new Date(end).getUTCDay();
  if ((startDay === 5 || startDay === 6) && endDay === 0 && days <= 2) return "Wochenendevent";
  return "Mehrtagesevent";
}

/**
 * The Saison a start day and sport suggest: a winter sport is Winter, the
 * rest goes by the month — December to March Winter, otherwise Sommer.
 * Ganzjährig and Indoor are chosen by hand.
 */
export function suggestSeason(day: string, ljpCategory: string | undefined): string | null {
  if (ljpCategory && WINTER_SPORTS.includes(ljpCategory)) return SEASON_WINTER;
  if (!day) return null;
  const month = Number(day.slice(5, 7));
  return month === 12 || month <= 3 ? SEASON_WINTER : SEASON_SUMMER;
}

/** How full an excursion is, as the DAV website names it. */
export const BOOKING_STATUS: Record<string, string> = {
  free: "frei",
  few: "wenige frei",
  full: "ausgebucht",
};

/**
 * Whether the announcement is complete, Organisation & Anmeldung included:
 * only then do Genehmigung, Teilnehmer*innen and the LJP-Antrag open. An
 * excursion from before the kinds keeps them open as before.
 */
export function announcementDone(
  kind: string,
  values: Record<string, unknown>,
  blocks: TextBlock[] = [],
): boolean {
  if (asKind(kind) === null) return true;
  return (
    openSteps(kind, values, blocks).includes("organisation") &&
    missingIn("organisation", kind, values, blocks).length === 0
  );
}

/**
 * The form fields the website shows: everything the three announcement steps
 * ask, with the parts of the termin and place the rules above lump together.
 */
export const WEBSITE_FIELDS: string[] = [
  ...Object.keys(ANNOUNCEMENT_FIELDS),
  "sport_text",
  "date_time",
  "end",
  "end_time",
  "postcode",
  "tour_type",
];

/** Whether the form changes anything the website shows. */
export function changesWebsite(
  saved: Record<string, unknown>,
  values: Record<string, unknown>,
): boolean {
  return WEBSITE_FIELDS.some((f) => JSON.stringify(saved[f]) !== JSON.stringify(values[f]));
}
