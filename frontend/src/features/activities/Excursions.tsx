import { Fragment, useEffect, useMemo, useRef, useState } from "react";
import { useLocation, useNavigate, useParams, useSearchParams } from "react-router-dom";

import { ApiError, client, downloadArtifact, unwrap } from "../../api/http";
import { allows, useMe, usePermissions } from "../../api/me";
import { useApiMutation, useApiQuery } from "../../api/hooks";
import {
  queryKeys,
  useExcursions,
  useGroups,
  useMembers,
  useYouthLeaders,
} from "../../api/queries";
import { useFieldsetHelp, useRowHints, useSectionHelp } from "../../api/helpTexts";
import { InlineTable } from "../../components/inline";
import { useFlushRegistry, useInlineDraft, type DraftRow } from "../../components/inlineDraft";
import { ListToolbar, useListView, type ListViewConfig } from "../../components/list";
import { parseMemberSelection } from "../../components/memberSelection";
import {
  Badge,
  Button,
  DataTable,
  DownloadButton,
  EditableDetail,
  Field,
  Menu,
  Modal,
  PageHeader,
  QueryBoundary,
  Select,
  Tabs,
  type DetailRow,
  useConfirmDialog,
  useToast,
  euro,
  formatDate,
} from "../../components/ui";
import {
  ChoiceSelect,
  MultiSelect,
  ParticipantsInline,
  fromDatetimeLocal,
  toDatetimeLocal,
  useLeaderOptions,
  useNewLeaders,
  type Option,
} from "./_controls";
import {
  defaultChoice,
  selectOptions,
  useActivityEnums,
  type ActivityEnums,
} from "../../api/activityEnums";
import type { components } from "../../api/schema";
import Markdown from "../public/site/Markdown";
import { useExcursionOptions, venuePlace, type ExcursionOption } from "./ExcursionOptions";
import { useExcursionTextBlocks } from "./ExcursionTextBlocks";
import {
  announcementDone,
  BOOKING_STATUS,
  changesWebsite,
  fieldLabel,
  holdsBlock,
  LJP_OTHER,
  missingIn,
  offer,
  offerOf,
  OFFER_CARDS,
  OFFERS,
  openSteps,
  shows,
  suggestEventType,
  suggestSeason,
  type Offer,
  type StepId,
} from "./excursionAnnouncement";

type ExcursionBrief = components["schemas"]["ExcursionBrief"];

/**
 * A value the Kompass proposes for a field: a small button next to the field,
 * so it reads as something to click, with the plain "Vorschlag:" before it.
 */
function Suggestion({ value, onTake }: { value: string; onTake: () => void }) {
  return (
    <span className="suggestion">
      <span className="suggestion-label">Vorschlag:</span>
      <button
        type="button"
        className="suggestion-chip"
        aria-label={`Vorschlag übernehmen: ${value}`}
        onClick={onTake}
      >
        <span aria-hidden="true">✓</span> {value} übernehmen
      </button>
    </span>
  );
}
type ExcursionOut = components["schemas"]["ExcursionOut"];
type ExcursionUpdate = components["schemas"]["ExcursionUpdate"];
type ExcursionCreate = components["schemas"]["ExcursionCreate"];
type LJPProposalOut = components["schemas"]["LJPProposalOut"];
type LJPProposalCreate = components["schemas"]["LJPProposalCreate"];
type LJPProposalUpdate = components["schemas"]["LJPProposalUpdate"];
type LJPInterventionOut = components["schemas"]["LJPInterventionOut"];
type FinanceOverviewOut = components["schemas"]["FinanceOverviewOut"];

function approvedBadge(approved: boolean | null | undefined) {
  if (approved === true) return <Badge tone="success">Genehmigt</Badge>;
  if (approved === false) return <Badge tone="danger">Abgelehnt</Badge>;
  return <Badge tone="warning">Unbekannt</Badge>;
}

/* --- list ----------------------------------------------------------------
 * Admin FreizeitAdmin: list_display (__str__/name, date "Begin", place,
 * approved), search_fields (name), ordering (-date), list_filter (has_participant,
 * groups, approved). We port the place + approved columns, name search, the
 * approved filter, and sortable date defaulting to newest first. */

export function ExcursionsList() {
  const { capable } = usePermissions();
  const navigate = useNavigate();
  const [creating, setCreating] = useState(false);
  // "Ausfahrt aus Auswahl" on the member list arrives with `?members=`: the
  // create form opens with those members as participants.
  const [searchParams, setSearchParams] = useSearchParams();
  const preselected = useMemo(
    () => parseMemberSelection(searchParams.get("members")),
    [searchParams],
  );
  const mayCreate = capable("create_excursion");
  const createOpen = mayCreate && (creating || preselected.length > 0);
  const closeCreate = () => {
    setCreating(false);
    if (searchParams.has("members")) {
      const next = new URLSearchParams(searchParams);
      next.delete("members");
      setSearchParams(next, { replace: true });
    }
  };
  const query = useExcursions();
  const rows = query.data ?? [];
  // Members back the participant filter's labels (the Brief carries only ids).
  // They are fetched once that filter is opened or already set (restored from
  // the session), not for every visit to the list.
  const [participantFilterUsed, setParticipantFilterUsed] = useState(false);
  const membersQuery = useMembers({ enabled: participantFilterUsed });
  // The choice lists the create form's selects are built from. Fetched with the
  // list so they are there by the time anyone opens the modal, which waits on
  // them regardless rather than showing selects with nothing in them.
  const enumsQuery = useActivityEnums();

  // Group filter options = the distinct groups actually present in the list.
  const groupOptions = useMemo(() => {
    const byId = new Map<number, string>();
    rows.forEach((e) => e.groups.forEach((g) => byId.set(g.id, g.name)));
    return [...byId.entries()]
      .sort((a, b) => a[1].localeCompare(b[1]))
      .map(([id, name]) => ({ value: String(id), label: name }));
  }, [rows]);

  const memberOptions = useMemo(
    () => (membersQuery.data ?? []).map((m) => ({ value: String(m.id), label: m.name })),
    [membersQuery.data],
  );

  const config: ListViewConfig<ExcursionBrief> = useMemo(
    () => ({
      search: (e) => [e.name, e.code, e.place],
      filters: [
        {
          key: "approved",
          label: "Genehmigt",
          options: [
            { value: "yes", label: "Genehmigt" },
            { value: "no", label: "Abgelehnt" },
            { value: "unknown", label: "Unbekannt" },
          ],
          match: (e, v) =>
            v === "yes"
              ? e.approved === true
              : v === "no"
                ? e.approved === false
                : e.approved === null || e.approved === undefined,
        },
        {
          key: "group",
          label: "Gruppe",
          options: groupOptions,
          match: (e, v) => e.groups.some((g) => String(g.id) === v),
        },
        {
          key: "participant",
          label: "Teilnehmer*in",
          options: memberOptions,
          onOpen: () => setParticipantFilterUsed(true),
          loading: membersQuery.isLoading,
          match: (e, v) => e.participant_ids.includes(Number(v)),
        },
      ],
      sort: {
        code: (e) => e.code,
        name: (e) => e.name,
        date: (e) => e.date,
        place: (e) => e.place,
        approved: (e) => (e.approved === true ? 2 : e.approved === false ? 0 : 1),
      },
      defaultSort: { key: "date", dir: "desc" },
    }),
    [groupOptions, memberOptions, membersQuery.isLoading],
  );

  const view = useListView(rows, config);
  const participantFilter = view.filterValues.participant;
  useEffect(() => {
    if (participantFilter) setParticipantFilterUsed(true);
  }, [participantFilter]);

  return (
    <div>
      <PageHeader
        breadcrumbs={[{ label: "Ausfahrten" }]}
        subtitle={`${view.rows.length} / ${view.total}`}
        actions={
          <div className="row-actions">
            {(capable("view_activity_categories") || capable("view_training_categories")) && (
              <Button variant="ghost" onClick={() => navigate("/kompass/categories")}>
                Kategorien verwalten
              </Button>
            )}
            {mayCreate && <Button onClick={() => setCreating(true)}>Neue Ausfahrt</Button>}
          </div>
        }
      />
      {createOpen && (
        <Modal title="Neue Ausfahrt" onClose={closeCreate} size="lg">
          <QueryBoundary query={enumsQuery}>
            {(enums: ActivityEnums) => (
              <ExcursionKindPicker
                enums={enums}
                excursions={rows}
                participantIds={preselected}
                onDone={closeCreate}
              />
            )}
          </QueryBoundary>
        </Modal>
      )}
      <ListToolbar view={view} />
      <QueryBoundary query={query} empty="Keine Ausfahrten sichtbar.">
        {() => (
          <DataTable
            rows={view.rows}
            rowKey={(e) => e.id}
            onRowClick={(e) => navigate(`/kompass/excursions/${e.id}`)}
            sort={view.sort}
            onSort={view.toggleSort}
            columns={[
              { header: "Code", cell: (e) => e.code, sortKey: "code" },
              { header: "Aktivität", cell: (e) => e.name || "—", sortKey: "name" },
              { header: "Datum", cell: (e) => formatDate(e.date), sortKey: "date" },
              { header: "Ort", cell: (e) => e.place || "—", sortKey: "place" },
              { header: "Genehmigt", cell: (e) => approvedBadge(e.approved), sortKey: "approved" },
            ]}
          />
        )}
      </QueryBoundary>
    </div>
  );
}

/* --- create -------------------------------------------------------------- */

/**
 * "Neue Ausfahrt" asks one thing: is it a Kurs, a Tour or a Veranstaltung?
 * The excursion is created right away, with the creator leading it, and opens
 * in edit mode on its Ausschreibung, where the rest is filled in step by step.
 */
function ExcursionKindPicker({
  enums,
  excursions,
  participantIds,
  onDone,
}: {
  enums: ActivityEnums;
  excursions: ExcursionBrief[];
  /** Participants to start with, like the admin's `?members=` pre-filled inline. */
  participantIds: number[];
  onDone: () => void;
}) {
  const toast = useToast();
  const navigate = useNavigate();
  const me = useMe();
  // Whoever creates the excursion leads it, if they are a youth leader.
  const leaders = useNewLeaders();
  const youthLeaders = useYouthLeaders();

  const mutation = useApiMutation(
    (chosen: Offer) => {
      const body: ExcursionCreate = {
        kind: chosen.kind,
        // Starts as today, the whole day: the times of day stay empty until given.
        with_time: false,
        // The model has no defaults for these; both are edited under Verwaltung.
        difficulty: Number(defaultChoice(enums, "difficulty")),
        tour_type: chosen.tourType ?? Number(defaultChoice(enums, "tour_type")),
        group_ids: [],
        jugendleiter_ids: leaders.ids,
        activity_ids: [],
        participant_ids: participantIds,
      };
      return unwrap(client.POST("/api/members/excursions", { body }));
    },
    {
      invalidate: [["excursions"]],
      markStale: [queryKeys.members()],
      onSuccess: (created: ExcursionOut) => {
        toast.success("Ausfahrt angelegt.");
        onDone();
        navigate(`/kompass/excursions/${created.id}`, { state: { startEditing: true } });
      },
      onError: (e: Error) => toast.error(e.message),
    },
  );

  // An Ausbildung is a Kurs or a tour, so choosing it asks once more; a copy
  // asks which excursion to start from.
  const [step, setStep] = useState<"kind" | "training" | "copy">("kind");
  const [source, setSource] = useState("");
  const duplicate = useDuplicateExcursion(onDone);
  const busy =
    mutation.isPending || duplicate.isPending || me.isLoading || youthLeaders.isLoading;
  const card = (key: string, label: string, text: string, onClick: () => void) => (
    <button key={key} type="button" className="choice-card" disabled={busy} onClick={onClick}>
      <span className="choice-title">{label}</span>
      <span className="choice-hint">{text}</span>
    </button>
  );

  if (step === "copy") {
    const newestFirst = [...excursions].sort((a, b) => b.date.localeCompare(a.date));
    return (
      <div className="stack">
        <p className="muted">
          Die Kopie übernimmt die Beschreibung. Termin, Ort, Zielort, Preise, Treffpunkt und Anreise
          trägst du neu ein; leiten wirst erst einmal nur du.
        </p>
        <Field label="Ausfahrt">
          <Select
            value={source}
            onChange={setSource}
            placeholder="Ausfahrt suchen…"
            options={newestFirst.map((e) => ({
              value: e.id,
              label: `${e.name || e.code} (${formatDate(e.date)})`,
            }))}
          />
        </Field>
        <div className="row-actions">
          <Button
            type="button"
            busy={duplicate.isPending}
            disabled={!source}
            onClick={() => duplicate.mutate(Number(source))}
          >
            Duplizieren
          </Button>
          <Button type="button" variant="ghost" onClick={() => setStep("kind")}>
            Zurück
          </Button>
          <Button type="button" variant="ghost" onClick={onDone}>
            Abbrechen
          </Button>
        </div>
      </div>
    );
  }

  const training = step === "training";
  return (
    <div className="stack">
      <p className="muted">
        {training
          ? "Ist die Ausbildung ein Kurs oder eine Tour?"
          : "Um welche Art von Angebot handelt es sich?"}
      </p>
      {participantIds.length > 0 && (
        <p className="fieldset-help">
          {participantIds.length === 1
            ? "Die ausgewählte Person kommt gleich als Teilnehmer*in dazu."
            : `Die ${participantIds.length} ausgewählten Personen kommen gleich als Teilnehmer*innen dazu.`}
        </p>
      )}
      <div className="choice-cards">
        {training
          ? (["course", "training_tour"] as const).map((id) => {
              const o = offer(id)!;
              return card(id, id === "course" ? "Kurs" : "Ausbildungstour", o.text, () =>
                mutation.mutate(o),
              );
            })
          : [
              ...OFFER_CARDS.map((c) =>
                card(c.label, c.label, c.text, () =>
                  c.offers.length > 1 ? setStep("training") : mutation.mutate(offer(c.offers[0])!),
                ),
              ),
              card(
                "copy",
                "Bestehende duplizieren",
                "Eine frühere Ausfahrt als Vorlage nehmen, etwa für die Wiederholung im nächsten Jahr.",
                () => setStep("copy"),
              ),
            ]}
      </div>
      <div className="row-actions">
        {training && (
          <Button type="button" variant="ghost" onClick={() => setStep("kind")}>
            Zurück
          </Button>
        )}
        <Button type="button" variant="ghost" onClick={onDone}>
          Abbrechen
        </Button>
      </div>
    </div>
  );
}

/**
 * Copy an excursion on the server and open the copy in edit mode, where
 * cancelling discards it again like a new one.
 */
function useDuplicateExcursion(onDone?: () => void) {
  const toast = useToast();
  const navigate = useNavigate();
  return useApiMutation(
    (excursionId: number) =>
      unwrap(
        client.POST("/api/members/excursions/{excursion_id}/duplicate", {
          params: { path: { excursion_id: excursionId } },
        }),
      ),
    {
      invalidate: [["excursions"]],
      markStale: [queryKeys.members()],
      onSuccess: (created: ExcursionOut) => {
        toast.success("Ausfahrt dupliziert.");
        onDone?.();
        navigate(`/kompass/excursions/${created.id}`, { state: { startEditing: true } });
      },
      onError: (e: Error) => toast.error(e.message),
    },
  );
}

/* --- detail + edit ------------------------------------------------------- */

export function ExcursionDetailPage() {
  const { id } = useParams();
  const excursionId = Number(id);
  const query = useApiQuery(["excursions", excursionId], () =>
    unwrap(
      client.GET("/api/members/excursions/{excursion_id}", {
        params: { path: { excursion_id: excursionId } },
      }),
    ),
  );

  // Edit mode turns several fields into selects built from the enums endpoint,
  // so the choice lists are part of the page's load rather than a second wait
  // once "Bearbeiten" is pressed.
  const enumsQuery = useActivityEnums();
  const loaded =
    query.data && enumsQuery.data
      ? { excursion: query.data, enums: enumsQuery.data }
      : undefined;

  return (
    <QueryBoundary
      query={{
        data: loaded,
        isLoading: query.isLoading || enumsQuery.isLoading,
        error: query.error ?? enumsQuery.error,
      }}
    >
      {({ excursion, enums }) => (
        // Keyed, so a copy opened from here starts afresh (and in edit mode).
        <ExcursionDetailBody key={excursion.id} excursion={excursion} enums={enums} />
      )}
    </QueryBoundary>
  );
}

function LockIcon() {
  return (
    <span className="tab-lock" title="Angeboten: steht so auf der Webseite" aria-hidden="true">
      <svg viewBox="0 0 16 16" focusable="false">
        <rect x="3" y="7" width="10" height="7" rx="1.5" />
        <path d="M5.5 7V5a2.5 2.5 0 0 1 5 0v2" />
      </svg>
    </span>
  );
}

function idString(id: number | null | undefined): string {
  return id === null || id === undefined ? "" : String(id);
}

function numberString(n: number | null | undefined): string {
  return n === null || n === undefined ? "" : String(n);
}

/** An optional number input → the API value: empty stays empty, not zero. */
function optionalNumber(value: string): number | null {
  if (value.trim() === "") return null;
  return Number(value.replace(",", "."));
}

/**
 * A day and an optional time of day → ISO. Without a time the day counts
 * whole: from 0:00 at the start, until 23:59 at the end.
 */
function termin(day: string, time: string, edge: "start" | "end"): string | null {
  if (!day) return null;
  return fromDatetimeLocal(`${day}T${time || (edge === "start" ? "00:00" : "23:59")}`);
}

function formatTermin(e: ExcursionOut): string {
  const show = (v: string) => {
    const d = new Date(v);
    if (Number.isNaN(d.getTime())) return v;
    return e.with_time
      ? d.toLocaleString("de-DE", { dateStyle: "medium", timeStyle: "short" })
      : d.toLocaleDateString("de-DE");
  };
  const start = show(e.date);
  const end = show(e.end);
  return start === end ? start : `${start} – ${end}`;
}

/** Long texts the website shows formatted. */
function markdownValue(text: string | null | undefined) {
  return text ? <Markdown text={text} /> : "—";
}

const MARKDOWN_HINT = "Mit Markdown formatierbar, z. B. **fett** oder eine Liste mit „- “.";

function makeForm(e: ExcursionOut, enums: ActivityEnums) {
  return {
    name: e.name ?? "",
    place: e.place ?? "",
    postcode: e.postcode ?? "",
    destination: e.destination ?? "",
    // Day and time of day apart; without a time the whole day counts.
    date: toDatetimeLocal(e.date).slice(0, 10),
    date_time: e.with_time ? toDatetimeLocal(e.date).slice(11, 16) : "",
    end: toDatetimeLocal(e.end).slice(0, 10),
    end_time: e.with_time ? toDatetimeLocal(e.end).slice(11, 16) : "",
    description: e.description ?? "",
    // The announcement following the DAV website.
    kind: e.kind ?? "",
    subtitle: e.subtitle ?? "",
    date_text: e.date_text ?? "",
    course_level_id: idString(e.course_level_id),
    technique_id: idString(e.technique_id),
    fitness_id: idString(e.fitness_id),
    venue_id: idString(e.venue_id),
    season_id: idString(e.season_id),
    event_type_id: idString(e.event_type_id),
    elevation_gain: numberString(e.elevation_gain),
    distance: numberString(e.distance),
    stage_duration: numberString(e.stage_duration),
    course_goal: e.course_goal ?? "",
    course_content: e.course_content ?? "",
    prerequisites: e.prerequisites ?? "",
    equipment: e.equipment ?? "",
    max_participants: numberString(e.max_participants),
    prices: e.prices ?? "",
    pre_meeting: e.pre_meeting ?? "",
    meeting_point: e.meeting_point ?? "",
    public_transport:
      e.public_transport === true ? "true" : e.public_transport === false ? "false" : "",
    travel_notes: e.travel_notes ?? "",
    difficulty: String(e.difficulty),
    tour_type: String(e.tour_type),
    tour_approach: String(e.tour_approach),
    kilometers_traveled: String(e.kilometers_traveled),
    group_ids: e.groups.map((g) => g.id),
    jugendleiter_ids: e.jugendleiter.map((j) => j.id),
    activity_ids: e.activity.map((a) => a.id),
    // A sport that is none of the activity categories.
    sport_text: e.sport_text ?? "",
    // The excursion's own LJP category ("" = as its sport's); not the LJP
    // proposal's category below.
    sport_ljp_category: e.ljp_category ?? "",
    approved: e.approved === true ? "true" : e.approved === false ? "false" : "",
    approval_comments: e.approval_comments ?? "",
    approved_extra_youth_leader_count: String(e.approved_extra_youth_leader_count),
    // LJP-Antrag (seminar report) — a 1:1 extension of the excursion, edited as
    // a normal fieldset. Seeded async from the LJP endpoint (see the effect);
    // these are the placeholders until it resolves.
    ljp_title: "",
    ljp_category: String(defaultChoice(enums, "category")),
    ljp_goal: String(defaultChoice(enums, "goal")),
    ljp_goal_strategy: "",
    ljp_methods: "",
    ljp_pedagogical_goals: "",
    ljp_alpine_goals: "",
    // `not_bw_reason` is nullable with no real model default (`default=None`),
    // so nothing in its options is marked default either — stay unset rather
    // than falling back to `defaultChoice`'s first option.
    ljp_not_bw_reason: "",
  };
}

function ExcursionDetailBody({
  excursion,
  enums,
}: {
  excursion: ExcursionOut;
  enums: ActivityEnums;
}) {
  const navigate = useNavigate();
  const confirm = useConfirmDialog();
  const { can } = usePermissions();
  const duplicateMutation = useDuplicateExcursion();
  const removeMutation = useApiMutation(
    () =>
      unwrap(
        client.DELETE("/api/members/excursions/{excursion_id}", {
          params: { path: { excursion_id: excursion.id } },
        }),
      ),
    {
      invalidate: [["excursions"]],
      markStale: [queryKeys.members()],
      onSuccess: () => {
        toast.success("Ausfahrt gelöscht.");
        navigate("/kompass/excursions");
      },
      onError: (e: Error) => toast.error(e.message),
    },
  );

  const toast = useToast();
  // Attach recovered model help_text to each row by its backend field name.
  const withHints = useRowHints();
  // Recovered admin fieldset descriptions, keyed by the fieldset's first field.
  const fieldsetHelp = useFieldsetHelp();
  const fsetNote = (field: string) => {
    const note = fieldsetHelp("freizeit", field);
    return note ? <p className="fieldset-help">{note}</p> : null;
  };
  // Section intros recovered from the inline admins (participants / LJP).
  const sectionHelp = useSectionHelp();
  const sectionNote = (section: string) => {
    const note = sectionHelp(section);
    return note ? <p className="fieldset-help">{note}</p> : null;
  };
  // A freshly created excursion opens ready to be filled in. Until it is
  // first saved, cancelling discards it again rather than leaving an empty
  // excursion behind.
  const location = useLocation();
  const [editing, setEditing] = useState(
    () => (location.state as { startEditing?: boolean } | null)?.startEditing === true,
  );
  const [fresh, setFresh] = useState(editing);
  const discardMutation = useApiMutation(
    () =>
      unwrap(
        client.DELETE("/api/members/excursions/{excursion_id}", {
          params: { path: { excursion_id: excursion.id } },
        }),
      ),
    {
      invalidate: [["excursions"]],
      markStale: [queryKeys.members()],
      onSuccess: () => {
        toast.success("Neue Ausfahrt verworfen.");
        navigate("/kompass/excursions", { replace: true });
      },
      onError: (e: Error) => toast.error(e.message),
    },
  );
  async function cancel() {
    if (!fresh) {
      setEditing(false);
      return;
    }
    const ok = await confirm({
      message:
        "Wirklich abbrechen? Die neue Ausfahrt wird dann nicht angelegt, " +
        "was du bisher eingetragen hast, geht verloren.",
      danger: true,
      confirmLabel: "Abbrechen und verwerfen",
      cancelLabel: "Weiter bearbeiten",
    });
    if (ok) discardMutation.mutate(undefined);
  }
  const [form, setForm] = useState(() => makeForm(excursion, enums));
  // "Andere Sportart" chosen before its text is typed.
  const [sportOther, setSportOther] = useState(false);
  const [fieldErrors, setFieldErrors] = useState<Record<string, string[]>>({});
  const [showFinance, setShowFinance] = useState(false);
  const [showSjr, setShowSjr] = useState(false);
  const { getRegistrar, runFlushes } = useFlushRegistry();

  const groupsQuery = useGroups({ enabled: editing });
  const leaderOptions = useLeaderOptions(excursion.jugendleiter, editing);
  const categoriesQuery = useApiQuery(
    ["activity-categories"],
    () => unwrap(client.GET("/api/members/activity-categories")),
    { enabled: editing },
  );
  // The selection lists (Kursstufe, Technik, …): their names are shown in view
  // mode too, so they load with the page.
  const optionsQuery = useExcursionOptions(true);
  // Ready-made texts for Voraussetzungen, Ausrüstung, Preise, Anreisehinweise.
  const blocksQuery = useExcursionTextBlocks(true);
  const textBlocks = useMemo(() => blocksQuery.data ?? [], [blocksQuery.data]);
  const allOptions: ExcursionOption[] = optionsQuery.data ?? [];
  const optionName = (id: number | null | undefined) =>
    id === null || id === undefined ? "—" : (allOptions.find((o) => o.id === id)?.name ?? "—");
  // Offered: the list's active entries, plus the one chosen even if inactive.
  const optionChoices = (kind: string, chosen: string) =>
    allOptions
      .filter((o) => o.kind === kind && (o.active || String(o.id) === chosen))
      .map((o) => ({ value: o.id, label: o.name }));
  // The place choice's entry for a Stützpunkt typed in by hand.
  const OWN_PLACE = "own";
  // "Kletterhalle, 70376 Stuttgart": the venue, if any, and where it is.
  const placeValue = (e: ExcursionOut) => {
    const where = venuePlace(e);
    const venue = e.venue_id ? allOptions.find((o) => o.id === e.venue_id)?.name : undefined;
    return [venue, where].filter(Boolean).join(", ") || "—";
  };
  // A suggestion for an empty list field, if its list still offers the entry.
  const suggested = (key: TextKey, kind: string, name: string | null) => {
    if (!name || form[key]) return null;
    const entry = allOptions.find((o) => o.kind === kind && o.active && o.name === name);
    if (!entry) return null;
    return <Suggestion value={name} onTake={() => setForm({ ...form, [key]: String(entry.id) })} />;
  };
  const groupOptions: Option[] = useMemo(
    () => (groupsQuery.data ?? []).map((g) => ({ value: g.id, label: g.name })),
    [groupsQuery.data],
  );
  const categoryOptions: Option[] = useMemo(
    () => (categoriesQuery.data ?? []).map((c) => ({ value: c.id, label: c.name })),
    [categoriesQuery.data],
  );

  const mutation = useApiMutation(
    (body: ExcursionUpdate) =>
      unwrap(
        client.PATCH("/api/members/excursions/{excursion_id}", {
          params: { path: { excursion_id: excursion.id } },
          body,
        }),
      ),
    // Jugendleiter and participants feed the members list's activity score.
    {
      invalidate: [["excursions"], ["excursions", excursion.id]],
      markStale: [queryKeys.members()],
    },
  );

  // --- LJP-Antrag (seminar report): a 1:1 excursion extension, edited as a
  // normal fieldset that saves alongside the excursion on the shared Save. ---
  const ljpKey = ["excursions", excursion.id, "ljp-proposal"];
  const ljpQuery = useApiQuery<LJPProposalOut | null>(ljpKey, async () => {
    try {
      return await unwrap(
        client.GET("/api/members/excursions/{excursion_id}/ljp-proposal", {
          params: { path: { excursion_id: excursion.id } },
        }),
      );
    } catch (e) {
      if (e instanceof ApiError && e.status === 404) return null;
      throw e;
    }
  });
  const ljp = ljpQuery.data ?? null;

  function seedLjp(target: LJPProposalOut | null) {
    setForm((f) => ({
      ...f,
      ljp_title: target?.title ?? "",
      ljp_category: target ? String(target.category) : String(defaultChoice(enums, "category")),
      ljp_goal: target ? String(target.goal) : String(defaultChoice(enums, "goal")),
      ljp_goal_strategy: target?.goal_strategy ?? "",
      ljp_methods: target?.methods ?? "",
      ljp_pedagogical_goals: target?.pedagogical_goals ?? "",
      ljp_alpine_goals: target?.alpine_goals ?? "",
      ljp_not_bw_reason:
        target?.not_bw_reason === null || target?.not_bw_reason === undefined
          ? ""
          : String(target.not_bw_reason),
    }));
  }

  // Seed the LJP draft fields once the proposal loads, unless mid-edit.
  useEffect(() => {
    if (!editing) seedLjp(ljp);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [ljpQuery.data]);

  const ljpCreate = useApiMutation(
    (payload: LJPProposalCreate) =>
      unwrap(
        client.POST("/api/members/excursions/{excursion_id}/ljp-proposal", {
          params: { path: { excursion_id: excursion.id } },
          body: payload,
        }),
      ),
    { invalidate: [ljpKey] },
  );
  const ljpUpdate = useApiMutation(
    (vars: { id: number; payload: LJPProposalUpdate }) =>
      unwrap(
        client.PATCH("/api/members/ljp-proposals/{proposal_id}", {
          params: { path: { proposal_id: vars.id } },
          body: vars.payload,
        }),
      ),
    { invalidate: [ljpKey] },
  );

  function startEditing() {
    setForm(makeForm(excursion, enums));
    seedLjp(ljp);
    setFieldErrors({});
    setSportOther(false);
    setEditing(true);
  }

  // --- the announcement (Ausschreibung, Details, Organisation & Anmeldung) and
  // the admin fields (Verwaltung). Which fields show depends on the kind; while
  // editing, on the kind being chosen. ---
  const kindNow = editing ? form.kind : (excursion.kind ?? "");
  const label = (field: string) => fieldLabel(field, kindNow);
  type Form = typeof form;
  type TextKey = { [K in keyof Form]: Form[K] extends string ? K : never }[keyof Form];
  const set = (key: TextKey) => (value: string) => setForm({ ...form, [key]: value });
  const input = (key: TextKey, props: React.InputHTMLAttributes<HTMLInputElement> = {}) => (
    <input {...props} value={form[key]} onChange={(e) => set(key)(e.target.value)} />
  );
  const area = (key: TextKey) => (
    <textarea value={form[key]} onChange={(e) => set(key)(e.target.value)} />
  );
  // Without the spin arrows: the numbers are typed, not clicked to.
  // A long text field with its text blocks below: each one not yet in the
  // text is a button that appends it; a required one says so.
  const areaWithBlocks = (key: TextKey) => {
    const offered = textBlocks.filter(
      (b) => b.field === key && b.active && !holdsBlock(form[key], b),
    );
    return (
      <>
        {area(key)}
        {offered.length > 0 && (
          <div className="text-blocks">
            <span className="suggestion-label">Textbausteine:</span>
            {offered.map((b) => (
              <button
                key={b.id}
                type="button"
                className="suggestion-chip"
                aria-label={`Textbaustein einfügen: ${b.title}`}
                onClick={() => {
                  const before = form[key].trimEnd();
                  set(key)(before ? `${before}\n\n${b.text}` : b.text);
                }}
              >
                <span aria-hidden="true">+</span> {b.title}
                {b.required && <span className="text-block-required">Pflicht</span>}
              </button>
            ))}
          </div>
        )}
      </>
    );
  };
  const decimal = (key: TextKey) =>
    input(key, { type: "number", min: 0, step: 0.1, className: "no-spin" });
  // Whole numbers only: anything but digits is dropped while typing.
  const whole = (key: TextKey) => (
    <input
      inputMode="numeric"
      value={form[key]}
      onChange={(e) => set(key)(e.target.value.replace(/\D/g, ""))}
    />
  );
  const optionSelect = (key: TextKey, list: string) => (
    <Select
      value={form[key]}
      onChange={set(key)}
      options={optionChoices(list, form[key])}
      allowEmpty
    />
  );
  /** Only the rows the kind asks for. */
  const forKind = (rows: (DetailRow & { field: string; key?: string })[]) =>
    rows.filter((r) => shows(r.key ?? r.field, kindNow)).map(({ key: _key, ...r }) => r);

  // Schwierigkeit, Verkehrsmittel and Fahrstrecke are no longer asked here:
  // the difficulty is to follow from the announcement, travel gets its own
  // place later. Their stored values stay and still reach the statement.
  // One sport per excursion: an activity category, whose LJP category it
  // suggests, or a free text, which suggests Sonstiges.
  const OTHER_SPORT = "other";
  const otherSport = form.activity_ids.length === 0 && (sportOther || form.sport_text !== "");
  const sportRow = {
    label: label("activity_ids"),
    key: "activity_ids",
    field: "activity",
    value: excursion.activity.length
      ? excursion.activity.map((a) => a.name).join(", ")
      : excursion.sport_text || "—",
    edit: (
      <>
        <Select
          value={
            otherSport ? OTHER_SPORT : form.activity_ids.length ? String(form.activity_ids[0]) : ""
          }
          onChange={(v) => {
            if (v === OTHER_SPORT) {
              setSportOther(true);
              setForm({ ...form, activity_ids: [], sport_ljp_category: LJP_OTHER });
              return;
            }
            const sport = categoriesQuery.data?.find((c) => String(c.id) === v);
            setSportOther(false);
            setForm({
              ...form,
              activity_ids: v ? [Number(v)] : [],
              sport_text: "",
              sport_ljp_category: sport?.ljp_category ?? form.sport_ljp_category,
            });
          }}
          options={[...categoryOptions, { value: OTHER_SPORT, label: "Andere Sportart …" }]}
          allowEmpty
        />
        {otherSport && input("sport_text", { maxLength: 50, placeholder: "Sportart" })}
      </>
    ),
  };

  const announcementRows = forKind([
    { label: "Code", field: "code", value: excursion.code },
    {
      label: label("kind"),
      field: "kind",
      // One choice sets both the website's kind and the tour type.
      value: offer(offerOf(excursion.kind ?? "", excursion.tour_type))?.label ?? "—",
      edit: (
        <>
          <Select
            value={offerOf(form.kind, form.tour_type)}
            onChange={(id) => {
              const o = offer(id);
              if (!o) return;
              setForm({
                ...form,
                kind: o.kind,
                tour_type: o.tourType === null ? form.tour_type : String(o.tourType),
              });
            }}
            options={OFFERS.map((o) => ({ value: o.value, label: o.label }))}
          />
          <ul className="field-hint tour-type-help">
            {OFFER_CARDS.map((c) => (
              <li key={c.label}>
                <strong>{c.label}:</strong> {c.text}
              </li>
            ))}
          </ul>
        </>
      ),
    },
    {
      label: label("name"),
      field: "name",
      value: excursion.name || "—",
      edit: input("name", { maxLength: 50 }),
      hint:
        "Kurz und prägnant, ohne Gruppe und Jahreszahl; so steht die Ausfahrt in der " +
        "Übersicht der Webseite, z. B. Klettern am Gardasee.",
    },
    {
      label: label("subtitle"),
      field: "subtitle",
      value: excursion.subtitle || "—",
      edit: input("subtitle", { maxLength: 150 }),
      hint:
        "Ergänzt den Titel um das Wichtigste, gern mit einem Augenzwinkern, " +
        "z. B. Wo der Fels warm und das Wasser kalt ist.",
    },
    // An excursion from before the kinds has no Details step, so its sport
    // stays here.
    ...(kindNow === "" ? [sportRow] : []),
    {
      label: label("course_level_id"),
      key: "course_level_id",
      field: "course_level",
      value: optionName(excursion.course_level_id),
      edit: optionSelect("course_level_id", "course_level"),
    },
    {
      label: label("date"),
      field: "date",
      value: formatTermin(excursion),
      edit: (
        <div className="termin">
          <label>
            Von
            {input("date", { type: "date" })}
          </label>
          <label>
            Uhrzeit
            {input("date_time", { type: "time" })}
          </label>
          <label>
            Bis
            {input("end", { type: "date" })}
          </label>
          <label>
            Uhrzeit
            {input("end_time", { type: "time" })}
          </label>
        </div>
      ),
      hint: "Ohne Uhrzeit zählt der ganze Tag.",
    },
    {
      label: label("date_text"),
      field: "date_text",
      value: excursion.date_text || "—",
      edit: input("date_text", { maxLength: 200 }),
      hint: "Wird auf der Webseite über dem Termin angezeigt, z. B. „In den Pfingstferien“.",
    },
    {
      // Either a venue from the list, whose postcode and place come with it,
      // or a Stützpunkt of the excursion's own.
      label: label("place"),
      field: "place",
      value: placeValue(excursion),
      edit: (() => {
        const venue = allOptions.find((o) => String(o.id) === form.venue_id);
        const fromVenue = venue && (venue.place || venue.postcode);
        return (
          <div className="place-choice">
            <Select
              value={form.venue_id || OWN_PLACE}
              onChange={(v) => {
                if (v === OWN_PLACE) {
                  setForm({ ...form, venue_id: "" });
                  return;
                }
                const chosen = allOptions.find((o) => String(o.id) === v);
                const takeOver = chosen && (chosen.place || chosen.postcode);
                setForm({
                  ...form,
                  venue_id: v,
                  ...(takeOver
                    ? { place: chosen.place ?? "", postcode: chosen.postcode ?? "" }
                    : {}),
                });
              }}
              options={[
                { value: OWN_PLACE, label: "Eigener Stützpunkt …" },
                ...optionChoices("venue", form.venue_id),
              ]}
            />
            {fromVenue ? (
              <p className="field-hint">PLZ / Ort aus dem Veranstaltungsort: {venuePlace(venue)}</p>
            ) : (
              <div className="plz-ort">
                <label>
                  PLZ
                  {input("postcode", { maxLength: 30 })}
                </label>
                <label>
                  Ort
                  {input("place")}
                </label>
              </div>
            )}
          </div>
        );
      })(),
      hint:
        "Wo ihr übernachtet, euch aufhaltet oder die Tour startet, " +
        "z. B. Hütte, Zeltplatz, Ort oder Wanderparkplatz.",
    },
    {
      label: label("destination"),
      field: "destination",
      value: excursion.destination || "—",
      edit: input("destination", { maxLength: 50 }),
      hint: "Ein oder mehrere Ziele, durch Komma getrennt, z. B. Zugspitze, Alpspitze, Meilerhütte.",
    },
    {
      label: label("group_ids"),
      key: "group_ids",
      field: "groups",
      value: excursion.groups.length ? excursion.groups.map((g) => g.name).join(", ") : "—",
      edit: (
        <MultiSelect
          options={groupOptions}
          selected={form.group_ids}
          onChange={(ids) => setForm({ ...form, group_ids: ids })}
          placeholder="Gruppe hinzufügen…"
        />
      ),
    },
    {
      label: label("jugendleiter_ids"),
      key: "jugendleiter_ids",
      field: "jugendleiter",
      value: excursion.jugendleiter.length
        ? excursion.jugendleiter.map((j) => j.name).join(", ")
        : "—",
      edit: (
        <MultiSelect
          options={leaderOptions}
          selected={form.jugendleiter_ids}
          onChange={(ids) => setForm({ ...form, jugendleiter_ids: ids })}
          placeholder="Leiter*in hinzufügen…"
          searchable
        />
      ),
    },
    {
      label: label("description"),
      field: "description",
      value: markdownValue(excursion.description),
      edit: area("description"),
      hint: MARKDOWN_HINT,
    },
  ]);

  const detailsRows = forKind([
    ...(kindNow === "" ? [] : [sportRow]),
    {
      label: label("technique_id"),
      key: "technique_id",
      field: "technique",
      value: optionName(excursion.technique_id),
      edit: optionSelect("technique_id", "technique"),
    },
    {
      label: label("fitness_id"),
      key: "fitness_id",
      field: "fitness",
      value: optionName(excursion.fitness_id),
      edit: optionSelect("fitness_id", "fitness"),
    },
    {
      label: label("season_id"),
      key: "season_id",
      field: "season",
      value: optionName(excursion.season_id),
      edit: (
        <div className="with-suggestion">
          {optionSelect("season_id", "season")}
          {suggested(
            "season_id",
            "season",
            suggestSeason(
              form.date,
              form.sport_ljp_category ||
                categoriesQuery.data?.find((c) => c.id === form.activity_ids[0])?.ljp_category,
            ),
          )}
        </div>
      ),
    },
    {
      label: label("event_type_id"),
      key: "event_type_id",
      field: "event_type",
      value: optionName(excursion.event_type_id),
      edit: (
        <div className="with-suggestion">
          {optionSelect("event_type_id", "event_type")}
          {suggested("event_type_id", "event_type", suggestEventType(form))}
        </div>
      ),
    },
    {
      label: label("elevation_gain"),
      field: "elevation_gain",
      value: excursion.elevation_gain ?? "—",
      edit: whole("elevation_gain"),
    },
    {
      label: label("distance"),
      field: "distance",
      value: excursion.distance ?? "—",
      edit: decimal("distance"),
    },
    {
      label: label("stage_duration"),
      field: "stage_duration",
      value: excursion.stage_duration ?? "—",
      edit: decimal("stage_duration"),
    },
    {
      label: label("course_goal"),
      field: "course_goal",
      value: markdownValue(excursion.course_goal),
      edit: area("course_goal"),
      hint: MARKDOWN_HINT,
    },
    {
      label: label("course_content"),
      field: "course_content",
      value: markdownValue(excursion.course_content),
      edit: area("course_content"),
      hint: MARKDOWN_HINT,
    },
    {
      label: label("prerequisites"),
      field: "prerequisites",
      value: markdownValue(excursion.prerequisites),
      edit: areaWithBlocks("prerequisites"),
      hint: MARKDOWN_HINT,
    },
    {
      label: label("equipment"),
      field: "equipment",
      value: markdownValue(excursion.equipment),
      edit: areaWithBlocks("equipment"),
      hint: MARKDOWN_HINT,
    },
  ]);

  const organisationRows = forKind([
    {
      label: label("max_participants"),
      field: "max_participants",
      value: excursion.max_participants ?? "—",
      edit: input("max_participants", { type: "number", min: 0, step: 1 }),
    },
    {
      // Follows from the participants and the maximum; nothing to enter.
      label: "Buchungsstatus",
      field: "booking_status",
      value: excursion.booking_status
        ? `${BOOKING_STATUS[excursion.booking_status] ?? excursion.booking_status} ` +
          `(${excursion.participant_count} von ${excursion.max_participants} Plätzen belegt)`
        : "—",
    },
    {
      // A stand-in until the online registration exists.
      label: "Anmeldelink",
      field: "registration_link",
      value: (
        <span>
          <span className="mono">{`${window.location.origin}/anmeldung/${excursion.code}`}</span>
          <span className="field-hint"> Platzhalter, die Online-Anmeldung kommt später.</span>
        </span>
      ),
    },
    {
      label: label("prices"),
      field: "prices",
      value: markdownValue(excursion.prices),
      edit: areaWithBlocks("prices"),
      hint: MARKDOWN_HINT,
    },
    {
      label: label("pre_meeting"),
      field: "pre_meeting",
      value: excursion.pre_meeting || "—",
      edit: area("pre_meeting"),
      hint: "Wann und wo ihr euch vorher trefft, falls es eine gibt, z. B. Di, 3.3., 19 Uhr, Jugendraum.",
    },
    {
      label: label("meeting_point"),
      field: "meeting_point",
      value: excursion.meeting_point || "—",
      edit: area("meeting_point"),
      hint:
        "Wo und wann es losgeht, z. B. 7:30 Uhr am Hauptbahnhof, 9 Uhr am Wanderparkplatz " +
        "Hammersbach oder 17 Uhr an der Meilerhütte.",
    },
    {
      label: label("public_transport"),
      field: "public_transport",
      value:
        excursion.public_transport === true
          ? "Ja"
          : excursion.public_transport === false
            ? "Nein"
            : "—",
      edit: (
        <Select
          value={form.public_transport}
          onChange={set("public_transport")}
          options={[
            { value: "true", label: "Ja" },
            { value: "false", label: "Nein" },
          ]}
          allowEmpty
        />
      ),
    },
    {
      label: label("travel_notes"),
      field: "travel_notes",
      value: markdownValue(excursion.travel_notes),
      edit: areaWithBlocks("travel_notes"),
      hint:
        "Wie man hinkommt, z. B. Zugverbindung, Parken oder Fahrgemeinschaften. " + MARKDOWN_HINT,
    },
  ]);

  // Which steps are open follows what is filled in: the saved excursion, or
  // while editing, the form, so the next tab appears as the last field fills.
  const stepValues = editing ? form : makeForm(excursion, enums);
  // Required text blocks count while editing: an excursion offered before a
  // block was made required keeps its tabs.
  const stepBlocks = editing ? textBlocks : [];
  const steps = openSteps(kindNow, stepValues, stepBlocks);
  // Genehmigung, Teilnehmer*innen and the LJP-Antrag follow the announcement
  // once it has been saved complete ("Anbieten"); until then it is a draft.
  const savedForm = makeForm(excursion, enums);
  const followUpOpen = announcementDone(excursion.kind ?? "", savedForm);
  // Once offered, the steps of the Ausschreibung are what the website shows:
  // a small lock says so. They stay editable, and a change updates the website.
  const lockedOnceOffered = (label: string) =>
    followUpOpen ? (
      <>
        {label}
        <LockIcon />
      </>
    ) : (
      label
    );
  const readyToOffer = !followUpOpen && announcementDone(kindNow, form, textBlocks);

  // Tabs that appear while the page is open (the next step, or the follow-up
  // tabs after "Anbieten") are marked as new until they are opened.
  const [params, setParams] = useSearchParams();
  const activeTab = params.get("tab") ?? "ausschreibung";
  const openTab = (id: string) =>
    setParams(
      (prev) => {
        const next = new URLSearchParams(prev);
        next.set("tab", id);
        return next;
      },
      { replace: true },
    );
  const tabIds = [
    "ausschreibung",
    ...steps.filter((s) => s !== "announcement"),
    ...(followUpOpen ? ["genehmigung", "teilnehmer", "ljp"] : []),
  ];
  const tabKey = tabIds.join(",");
  const seenTabs = useRef<Set<string> | null>(null);
  const [newTabs, setNewTabs] = useState<string[]>([]);
  useEffect(() => {
    const ids = tabKey.split(",");
    if (seenTabs.current === null) {
      seenTabs.current = new Set(ids);
      return;
    }
    const seen = seenTabs.current;
    const added = ids.filter((id) => !seen.has(id));
    added.forEach((id) => seen.add(id));
    if (added.length > 0) setNewTabs((prev) => [...prev, ...added]);
  }, [tabKey]);
  useEffect(() => {
    if (newTabs.includes(activeTab)) setNewTabs((prev) => prev.filter((id) => id !== activeTab));
  }, [activeTab, newTabs]);
  // Once offered, a change to what the website shows says so on the button.
  const updatesWebsite =
    followUpOpen && (excursion.kind ?? "") !== "" && changesWebsite(savedForm, form);
  const saveLabel = updatesWebsite
    ? "Webseite aktualisieren"
    : followUpOpen
      ? "Speichern"
      : readyToOffer
        ? "Anbieten"
        : "Entwurf speichern";
  const stillMissing = (step: StepId) => {
    const missing = missingIn(step, kindNow, stepValues, stepBlocks);
    if (missing.length === 0) {
      // Complete: point to the step that has just opened.
      const nextStep = steps[steps.indexOf(step) + 1];
      if (!editing || followUpOpen || nextStep === undefined) return null;
      const [nextId, nextLabel] =
        nextStep === "details"
          ? ["details", "Details"]
          : ["organisation", "Organisation & Anmeldung"];
      return (
        <p className="fieldset-help">
          {step === "announcement" ? "„Ausschreibung“" : "„Details“"} ist vollständig, weiter mit{" "}
          <button type="button" className="link-button" onClick={() => openTab(nextId)}>
            {nextLabel}
          </button>
          .
        </p>
      );
    }
    const next =
      kindNow === ""
        ? "den nächsten Schritt"
        : step === "organisation"
          ? "„Genehmigung“, „Teilnehmer*innen“ und den „LJP-Antrag“"
          : step === "announcement" && kindNow !== "event"
            ? "„Details“"
            : "„Organisation & Anmeldung“";
    return (
      <p className="fieldset-help">
        Für {next} fehlt noch: {missing.join(", ")}.
      </p>
    );
  };

  // Approval status and comments are hidden without view_approval_excursion,
  // as in the admin; the API sends them as null. They are read-only without
  // manage_approval_excursion, which the API requires to change them. The extra
  // youth leader count shares the fieldset but, as in the admin, is editable by
  // anyone who may change the excursion.
  const mayViewApproval = can("members.view_approval_excursion");
  const mayManageApproval = can("members.manage_approval_excursion");
  const approvalStatusRows: DetailRow[] = [
    {
      label: "Genehmigt",
      field: "approved",
      value: approvedBadge(excursion.approved),
      edit: mayManageApproval ? (
        <Select
          value={form.approved}
          onChange={(v) => setForm({ ...form, approved: v })}
          options={[
            { value: "true", label: "Genehmigt" },
            { value: "false", label: "Abgelehnt" },
          ]}
          placeholder="Unbekannt"
          allowEmpty
          emptyLabel="Unbekannt"
        />
      ) : undefined,
    },
    {
      label: "Genehmigungskommentar",
      field: "approval_comments",
      value: excursion.approval_comments || "—",
      edit: mayManageApproval ? (
        <textarea
          value={form.approval_comments}
          onChange={(e) => setForm({ ...form, approval_comments: e.target.value })}
        />
      ) : undefined,
    },
  ];
  const approvalRows: DetailRow[] = [
    ...(mayViewApproval ? approvalStatusRows : []),
    {
      label: "Zusätzliche Leiter*innen",
      field: "approved_extra_youth_leader_count",
      value: excursion.approved_extra_youth_leader_count,
      edit: (
        <input
          type="number"
          value={form.approved_extra_youth_leader_count}
          onChange={(e) => setForm({ ...form, approved_extra_youth_leader_count: e.target.value })}
        />
      ),
    },
  ];

  const ljpRows: DetailRow[] = [
    {
      label: "Titel",
      field: "title",
      value: ljp?.title || "—",
      edit: (
        <div className="with-suggestion">
          <input
            value={form.ljp_title}
            maxLength={100}
            onChange={(e) => setForm({ ...form, ljp_title: e.target.value })}
          />
          {/* The excursion's title, offered while the application has none. */}
          {!form.ljp_title.trim() && form.name.trim() && (
            <Suggestion
              value={form.name.trim()}
              onTake={() => setForm({ ...form, ljp_title: form.name.trim() })}
            />
          )}
        </div>
      ),
    },
    {
      // The excursion's activity category for the application, which the
      // sport suggests; not the proposal's own category below.
      label: "LJP-Sportart",
      field: "ljp_category",
      value: excursion.ljp_category
        ? (selectOptions<string>(enums, "ljp_category").find(
            (o) => o.value === excursion.ljp_category,
          )?.label ?? excursion.ljp_category)
        : excursion.activity.length || excursion.sport_text
          ? "wie die Sportart"
          : "—",
      edit: (
        <Select
          value={form.sport_ljp_category}
          onChange={(v) => setForm({ ...form, sport_ljp_category: v })}
          options={selectOptions<string>(enums, "ljp_category")}
          allowEmpty
        />
      ),
      hint: "Wird aus der Sportart vorgeschlagen und kann geändert werden.",
    },
    {
      label: "Kategorie",
      field: "category",
      value: ljp?.category_display ?? "—",
      edit: (
        <ChoiceSelect
          value={form.ljp_category}
          onChange={(v) => setForm({ ...form, ljp_category: v })}
          options={selectOptions<number>(enums, "category")}
        />
      ),
    },
    {
      label: "Bildungsziel",
      field: "goal",
      value: ljp?.goal_display ?? "—",
      edit: (
        <ChoiceSelect
          value={form.ljp_goal}
          onChange={(v) => setForm({ ...form, ljp_goal: v })}
          options={selectOptions<number>(enums, "goal")}
        />
      ),
    },
    {
      label: "Zielverfolgung und -erreichung",
      field: "goal_strategy",
      value: ljp?.goal_strategy || "—",
      edit: (
        <textarea
          value={form.ljp_goal_strategy}
          onChange={(e) => setForm({ ...form, ljp_goal_strategy: e.target.value })}
        />
      ),
    },
    {
      label: "Methoden",
      field: "methods",
      value: ljp?.methods || "—",
      edit: (
        <textarea
          value={form.ljp_methods}
          onChange={(e) => setForm({ ...form, ljp_methods: e.target.value })}
        />
      ),
    },
    {
      label: "Pädagogische Ziele",
      field: "pedagogical_goals",
      value: ljp?.pedagogical_goals || "—",
      edit: (
        <textarea
          value={form.ljp_pedagogical_goals}
          onChange={(e) => setForm({ ...form, ljp_pedagogical_goals: e.target.value })}
        />
      ),
    },
    {
      label: "Alpinsportliche Ziele",
      field: "alpine_goals",
      value: ljp?.alpine_goals || "—",
      edit: (
        <textarea
          value={form.ljp_alpine_goals}
          onChange={(e) => setForm({ ...form, ljp_alpine_goals: e.target.value })}
        />
      ),
    },
    {
      label: "Begründung außerhalb Baden-Württembergs",
      field: "not_bw_reason",
      value: ljp?.not_bw_reason_display || "—",
      edit: (
        <ChoiceSelect
          value={form.ljp_not_bw_reason}
          onChange={(v) => setForm({ ...form, ljp_not_bw_reason: v })}
          options={selectOptions<number>(enums, "not_bw_reason")}
          allowEmpty
        />
      ),
    },
  ];

  async function submit() {
    setFieldErrors({});
    // Even a draft needs someone leading it; the rest can wait until it is offered.
    if (kindNow !== "" && form.jugendleiter_ids.length === 0) {
      setFieldErrors({ jugendleiter: ["Bitte mindestens eine Leitung eintragen."] });
      toast.error("Ohne Leitung lässt sich die Ausfahrt nicht speichern.");
      return;
    }
    const body: ExcursionUpdate = {
      name: form.name,
      place: form.place,
      postcode: form.postcode || null,
      destination: form.destination || null,
      date: termin(form.date, form.date_time, "start"),
      end: termin(form.end, form.end_time, "end"),
      description: form.description || null,
      kind: form.kind,
      subtitle: form.subtitle,
      with_time: form.date_time !== "" || form.end_time !== "",
      date_text: form.date_text,
      course_level_id: optionalNumber(form.course_level_id),
      technique_id: optionalNumber(form.technique_id),
      fitness_id: optionalNumber(form.fitness_id),
      venue_id: optionalNumber(form.venue_id),
      season_id: optionalNumber(form.season_id),
      event_type_id: optionalNumber(form.event_type_id),
      elevation_gain: optionalNumber(form.elevation_gain),
      distance: optionalNumber(form.distance),
      stage_duration: optionalNumber(form.stage_duration),
      course_goal: form.course_goal,
      course_content: form.course_content,
      prerequisites: form.prerequisites,
      equipment: form.equipment,
      max_participants: optionalNumber(form.max_participants),
      prices: form.prices,
      pre_meeting: form.pre_meeting,
      meeting_point: form.meeting_point,
      public_transport: form.public_transport === "" ? null : form.public_transport === "true",
      travel_notes: form.travel_notes,
      difficulty: Number(form.difficulty),
      tour_type: Number(form.tour_type),
      tour_approach: Number(form.tour_approach),
      kilometers_traveled: Number(form.kilometers_traveled),
      group_ids: form.group_ids,
      jugendleiter_ids: form.jugendleiter_ids,
      activity_ids: form.activity_ids,
      sport_text: form.activity_ids.length ? "" : form.sport_text,
      ljp_category: form.sport_ljp_category,
    };
    // Approval status and comments are permission-gated server-side
    // (manage_approval_excursion and view_approval_excursion). Only send them
    // when the user actually changed one, so a non-approver editing the general
    // fields is not rejected with 403.
    const origApproved =
      excursion.approved === true ? "true" : excursion.approved === false ? "false" : "";
    if (form.approved !== origApproved) {
      body.approved = form.approved === "" ? null : form.approved === "true";
    }
    if ((form.approval_comments || "") !== (excursion.approval_comments || "")) {
      body.approval_comments = form.approval_comments || null;
    }
    if (
      Number(form.approved_extra_youth_leader_count) !== excursion.approved_extra_youth_leader_count
    ) {
      body.approved_extra_youth_leader_count = Number(form.approved_extra_youth_leader_count);
    }
    try {
      await mutation.mutateAsync(body);
      // Persist the LJP fieldset on the same Save: update if it exists, create
      // once the user has filled something in, otherwise leave it absent.
      const ljpBody = {
        title: form.ljp_title,
        category: Number(form.ljp_category),
        goal: Number(form.ljp_goal),
        goal_strategy: form.ljp_goal_strategy,
        methods: form.ljp_methods,
        pedagogical_goals: form.ljp_pedagogical_goals,
        alpine_goals: form.ljp_alpine_goals,
        not_bw_reason: form.ljp_not_bw_reason === "" ? null : Number(form.ljp_not_bw_reason),
      };
      if (ljp) {
        await ljpUpdate.mutateAsync({ id: ljp.id, payload: ljpBody });
      } else if (
        form.ljp_title ||
        form.ljp_goal_strategy ||
        form.ljp_methods ||
        form.ljp_pedagogical_goals ||
        form.ljp_alpine_goals
      ) {
        await ljpCreate.mutateAsync(ljpBody);
      }
      await runFlushes();
      toast.success(
        updatesWebsite
          ? "Webseitendaten aktualisiert."
          : followUpOpen
            ? "Gespeichert."
            : readyToOffer
              ? "Angeboten."
              : "Entwurf gespeichert.",
      );
      setFresh(false);
      setEditing(false);
    } catch (e) {
      if (e instanceof ApiError) {
        // PLZ and Ort share a row, so a PLZ error shows under it.
        const { postcode, ...rest } = e.fieldErrors;
        setFieldErrors(postcode ? { ...rest, place: [...(rest.place ?? []), ...postcode] } : rest);
      }
      toast.error(e instanceof Error ? e.message : "Speichern fehlgeschlagen.");
    }
  }

  return (
    <form
      onSubmit={(e) => {
        e.preventDefault();
        submit();
      }}
    >
      <PageHeader
        breadcrumbs={[
          { label: "Ausfahrten", to: "/kompass/excursions" },
          { label: excursion.name || excursion.code },
        ]}
        actions={
          editing ? (
            <Fragment key="edit">
              <Button
                type="button"
                variant="ghost"
                busy={discardMutation.isPending}
                onClick={cancel}
              >
                Abbrechen
              </Button>
              <Button
                type="submit"
                busy={mutation.isPending || ljpCreate.isPending || ljpUpdate.isPending}
              >
                {saveLabel}
              </Button>
            </Fragment>
          ) : (
            <Fragment key="view">
              <Button type="button" variant="ghost" onClick={() => history.back()}>
                Zurück
              </Button>
              {/* The statement is its own surface with its own flow, so the
                  excursion only points at it — or starts one with this trip
                  already chosen. */}
              {/* Starting one is offered as the API allows it for this trip,
                  rather than refused after the whole flow was filled. */}
              {(excursion.statement_id != null || allows(excursion, "create_statement")) && (
                <Button
                  type="button"
                  variant="ghost"
                  onClick={() =>
                    navigate(
                      excursion.statement_id != null
                        ? `/kompass/finance/statements/${excursion.statement_id}`
                        : `/kompass/finance/statements/new?excursion=${excursion.id}`,
                    )
                  }
                >
                  {excursion.statement_id != null ? "Abrechnung" : "Abrechnung anlegen"}
                </Button>
              )}
              {excursion.statement_id != null && (
                <Button type="button" variant="ghost" onClick={() => setShowFinance(true)}>
                  Finanzübersicht
                </Button>
              )}
              {/* Every document lists the participants, so it needs each of
                  them in view; the seminar documents an LJP proposal too. */}
              {allows(excursion, "documents") && (
                <Menu label="Dokumente">
                  <DownloadButton
                    path={`/api/members/documents/excursions/${excursion.id}/crisis-intervention-list`}
                    method="POST"
                    filename={`${excursion.code}_Kriseninterventionsliste.pdf`}
                  >
                    Kriseninterventionsliste
                  </DownloadButton>
                  <DownloadButton
                    path={`/api/members/documents/excursions/${excursion.id}/notes-list`}
                    method="POST"
                    filename={`${excursion.code}_Notizen.pdf`}
                  >
                    Notizenliste
                  </DownloadButton>
                  {allows(excursion, "ljp_documents") && (
                    <>
                      <DownloadButton
                        path={`/api/members/documents/excursions/${excursion.id}/seminar-vbk`}
                        method="POST"
                        filename={`${excursion.code}_V-BK.xlsx`}
                      >
                        Seminar V-BK
                      </DownloadButton>
                      <DownloadButton
                        path={`/api/members/documents/excursions/${excursion.id}/seminar-report-docx`}
                        method="POST"
                        filename={`${excursion.code}_Seminarbericht.docx`}
                      >
                        Seminarbericht (docx)
                      </DownloadButton>
                      <DownloadButton
                        path={`/api/members/documents/excursions/${excursion.id}/seminar-report-costs`}
                        method="POST"
                        filename={`${excursion.code}_TN_Kosten.pdf`}
                      >
                        Seminar TN/Kosten
                      </DownloadButton>
                    </>
                  )}
                  {allows(excursion, "ljp_proofs") && (
                    <DownloadButton
                      path={`/api/members/documents/excursions/${excursion.id}/ljp-proofs`}
                      method="POST"
                      filename={`${excursion.code}_LJP_Nachweis.pdf`}
                    >
                      LJP-Nachweis
                    </DownloadButton>
                  )}
                  {/* The admin asks for the invoice to attach first (GenerateSjrForm). */}
                  <Button type="button" variant="ghost" onClick={() => setShowSjr(true)}>
                    SJR-Antrag
                  </Button>
                </Menu>
              )}
              {allows(excursion, "duplicate") && (
                <Button
                  type="button"
                  variant="ghost"
                  busy={duplicateMutation.isPending}
                  onClick={() => duplicateMutation.mutate(excursion.id)}
                >
                  Duplizieren
                </Button>
              )}
              {allows(excursion, "delete") && (
                <Button
                  type="button"
                  variant="danger"
                  busy={removeMutation.isPending}
                  onClick={async () => {
                    if (
                      await confirm({
                        message: `„${excursion.name || excursion.code}“ wirklich löschen?`,
                        danger: true,
                        confirmLabel: "Löschen",
                      })
                    )
                      removeMutation.mutate(undefined);
                  }}
                >
                  Löschen
                </Button>
              )}
              {allows(excursion, "change") && (
                <Button type="button" onClick={startEditing}>
                  Bearbeiten
                </Button>
              )}
            </Fragment>
          )
        }
      />

      <Tabs
        newTabs={newTabs}
        tabs={[
          {
            id: "ausschreibung",
            label: lockedOnceOffered("Ausschreibung"),
            content: (
              <>
                {stillMissing("announcement")}
                <EditableDetail
                  rows={withHints(announcementRows, "freizeit")}
                  editing={editing}
                  errors={fieldErrors}
                />
              </>
            ),
          },
          ...(steps.includes("details")
            ? [
                {
                  id: "details",
                  label: lockedOnceOffered("Details"),
                  content: (
                    <>
                      {stillMissing("details")}
                      <EditableDetail
                        rows={withHints(detailsRows, "freizeit")}
                        editing={editing}
                        errors={fieldErrors}
                      />
                    </>
                  ),
                },
              ]
            : []),
          ...(steps.includes("organisation")
            ? [
                {
                  id: "organisation",
                  label: lockedOnceOffered("Organisation & Anmeldung"),
                  content: (
                    <>
                      {stillMissing("organisation")}
                      {editing && readyToOffer && (
                        <p className="fieldset-help">
                          Alles ausgefüllt. Nach „Anbieten“ folgen „Genehmigung“,
                          „Teilnehmer*innen“ und der „LJP-Antrag“.
                        </p>
                      )}
                      <EditableDetail
                        rows={withHints(organisationRows, "freizeit")}
                        editing={editing}
                        errors={fieldErrors}
                      />
                    </>
                  ),
                },
              ]
            : []),
          ...(followUpOpen
            ? [
                {
                  id: "genehmigung",
                  label: "Genehmigung",
                  content: (
                    <>
                      {fsetNote("approved")}
                      <EditableDetail
                        rows={withHints(approvalRows, "freizeit")}
                        editing={editing}
                        errors={fieldErrors}
                      />
                    </>
                  ),
                },
                {
                  id: "teilnehmer",
                  label: "Teilnehmer*innen",
                  content: (
                    <>
                      {sectionNote("participants")}
                      <ParticipantsInline
                        title="Teilnehmer*innen"
                        ageLabel="Alter zu Beginn der Ausfahrt"
                        editing={editing}
                        refsFor={{ excursion_id: excursion.id }}
                        queryKey={["excursions", excursion.id, "participants"]}
                        listFn={() =>
                          unwrap(
                            client.GET("/api/members/excursions/{excursion_id}/participants", {
                              params: { path: { excursion_id: excursion.id } },
                            }),
                          )
                        }
                        createFn={(body) =>
                          unwrap(
                            client.POST("/api/members/excursions/{excursion_id}/participants", {
                              params: { path: { excursion_id: excursion.id } },
                              body,
                            }),
                          )
                        }
                        invalidate={[
                          ["excursions", excursion.id, "participants"],
                          ["excursions", excursion.id],
                        ]}
                        registerFlush={getRegistrar("participants")}
                      />
                    </>
                  ),
                },
                {
                  id: "ljp",
                  label: "LJP-Antrag",
                  content: (
                    <>
                      {sectionNote("ljp")}
                      <EditableDetail
                        rows={withHints(ljpRows, "ljpproposal")}
                        editing={editing}
                        errors={fieldErrors}
                      />
                      <InterventionsInline
                        proposalId={ljp?.id ?? null}
                        interventions={ljp?.interventions ?? []}
                        editing={editing}
                        invalidate={[ljpKey]}
                        registerFlush={getRegistrar("interventions")}
                      />
                    </>
                  ),
                },
              ]
            : []),
        ]}
      />

      {showFinance && excursion.statement_id != null && (
        <FinanceOverviewModal
          statementId={excursion.statement_id}
          onClose={() => setShowFinance(false)}
        />
      )}
      {showSjr && <SjrApplicationModal excursion={excursion} onClose={() => setShowSjr(false)} />}
    </form>
  );
}

/* --- SJR application (the admin "Generate SJR application" button) ------- */

/**
 * Pick the invoice whose proof goes with the SJR application, as the admin's
 * ``generate_sjr_application.html`` did: one of the statement's bills with an
 * uploaded proof. Without any, the application is made without an invoice.
 * No `<form>` here: the modal renders inside the excursion's edit form.
 */
function SjrApplicationModal({
  excursion,
  onClose,
}: {
  excursion: ExcursionOut;
  onClose: () => void;
}) {
  const toast = useToast();
  const invoices = useApiQuery(["excursions", excursion.id, "sjr-invoices"], () =>
    unwrap(
      client.GET("/api/members/documents/excursions/{excursion_id}/sjr-application/invoices", {
        params: { path: { excursion_id: excursion.id } },
      }),
    ),
  );
  const [billId, setBillId] = useState<number | null>(null);
  const [busy, setBusy] = useState(false);
  const options = invoices.data ?? [];

  const generate = async () => {
    setBusy(true);
    try {
      await downloadArtifact(
        `/api/members/documents/excursions/${excursion.id}/sjr-application`,
        { method: "POST", body: { bill_id: billId }, filename: `${excursion.code}_SJR_Antrag.pdf` },
      );
      onClose();
    } catch (e) {
      toast.error(e instanceof Error ? e.message : "Download fehlgeschlagen.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <Modal title="SJR-Antrag erstellen" onClose={onClose}>
      <QueryBoundary query={invoices}>
        {() => (
          <div className="stack">
            {options.length > 0 ? (
              <fieldset className="choice">
                <legend>Rechnung</legend>
                {options.map((invoice) => (
                  <label key={invoice.id} className="inline-check">
                    <input
                      type="radio"
                      name="sjr-invoice"
                      checked={billId === invoice.id}
                      onChange={() => setBillId(invoice.id)}
                    />
                    {invoice.label}
                  </label>
                ))}
                <p className="muted small">Ihr Beleg wird an den Antrag angehängt.</p>
              </fieldset>
            ) : (
              <p className="fieldset-help">
                Die Abrechnung hat keine Rechnung mit Beleg. Der Antrag wird ohne Rechnung
                erstellt.
              </p>
            )}
            <div className="row-actions">
              <Button
                type="button"
                busy={busy}
                disabled={options.length > 0 && billId === null}
                onClick={generate}
              >
                PDF erzeugen
              </Button>
              <Button type="button" variant="ghost" onClick={onClose}>
                Abbrechen
              </Button>
            </div>
          </div>
        )}
      </QueryBoundary>
    </Modal>
  );
}

/* --- Finance overview modal (the admin "Finance overview" estimate) ------ */

function OverviewTable({ head, rows }: { head: string[]; rows: (string | number)[][] }) {
  return (
    <table className="data-table">
      <thead>
        <tr>
          {head.map((h) => (
            <th key={h}>{h}</th>
          ))}
        </tr>
      </thead>
      <tbody>
        {rows.map((r, i) => (
          <tr key={i}>
            {r.map((c, j) => (
              <td key={j}>{c}</td>
            ))}
          </tr>
        ))}
      </tbody>
    </table>
  );
}

/**
 * The excursion finance overview (admin ``FreizeitAdmin.finance_overview``): an
 * estimate of the excursion's expenses vs. the association's contributions.
 * Mirrors ``admin/freizeit_finance_overview.html`` — read-only: the admin's
 * submit button is gone, because handing a statement in belongs to the
 * submission flow and nowhere else.
 */
function FinanceOverviewModal({
  statementId,
  onClose,
}: {
  statementId: number;
  onClose: () => void;
}) {
  const query = useApiQuery(["finance", "statements", statementId, "overview"], () =>
    unwrap(
      client.GET("/api/finance/statements/{statement_id}/overview", {
        params: { path: { statement_id: statementId } },
      }),
    ),
  );

  const bool = (v: boolean) => (v ? "✓" : "✗");

  return (
    <Modal title="Finanzübersicht" onClose={onClose} size="lg">
      <QueryBoundary query={query}>
        {(o: FinanceOverviewOut) => (
          <div className="stack">
            <p className="muted">
              Geschätzte Kosten und Zuschüsse — dies ist kein garantierter Kostenplan.
            </p>

            <h3 className="fieldset-title">Ausgaben</h3>
            <OverviewTable
              head={["Beschreibung", "Erklärung", "Betrag", "Bezahlt von", "IBAN gültig"]}
              rows={o.bills.map((b) => [
                b.short_description,
                b.explanation,
                euro(b.amount),
                b.paid_by_name ?? "—",
                bool(b.paid_by_iban_valid),
              ])}
            />
            <p>Erwartete Gesamtausgaben: {euro(o.total_bills_theoretic)}</p>

            <h3 className="fieldset-title">Zuschüsse durch den Verein</h3>
            <p>
              {o.staff_count === 1 ? "1 Leiter*in erhält" : `${o.staff_count} Leiter*innen erhalten`}{" "}
              laut Richtlinien je:
            </p>
            <ul>
              <li>
                {o.nights} Übernachtungen à {euro(o.price_per_night)} = {euro(o.nights_per_yl)}
              </li>
              <li>
                {o.duration} Tage à {euro(o.allowance_per_day)} = {euro(o.allowance_per_yl)}
              </li>
              <li>
                {o.kilometers_traveled} km ({o.means_of_transport}, {euro(o.euro_per_km)}/km) ={" "}
                {euro(o.transportation_per_yl)}
              </li>
            </ul>
            {o.allowances_paid > 0 ? (
              <>
                <p>Aufwandsentschädigung ausgezahlt an:</p>
                <OverviewTable
                  head={["Name", "IBAN gültig"]}
                  rows={o.allowance_to.map((m) => [m.name, bool(m.iban_valid)])}
                />
              </>
            ) : (
              <p className="muted">Keine Empfänger*innen der Aufwandsentschädigung.</p>
            )}
            {!o.allowance_to_valid && (
              <p className="field-error">
                Achtung: Die Empfänger*innen der Aufwandsentschädigung entsprechen nicht den
                Vorgaben (evtl. mehr als die zulässige Anzahl Leiter*innen).
              </p>
            )}
            {o.subsidy_to ? (
              <p>
                Zuschuss ({euro(o.total_subsidies)}) an {o.subsidy_to.name} (IBAN{" "}
                {bool(o.subsidy_to.iban_valid)})
              </p>
            ) : (
              <p className="muted">Keine Empfänger*in des Zuschusses.</p>
            )}

            {o.total_org_fee > 0 && (
              <>
                <h3 className="fieldset-title">Organisationspauschale</h3>
                <p>
                  {o.old_participant_count} Teilnehmende sind 27 oder älter. Je Person und Tag
                  fallen {euro(o.org_fee)} an — bei {o.duration} Tagen insgesamt{" "}
                  {euro(o.total_org_fee_theoretical)}.
                </p>
              </>
            )}

            <h3 className="fieldset-title">LJP-Beiträge</h3>
            {o.ljp_to ? (
              <p>
                Dokumentierte {o.total_seminar_days} Seminartage für {o.ljp_participant_count}{" "}
                Teilnehmende ergeben einen Beitrag von {euro(o.ljp_contributions)}, ausgezahlt an{" "}
                {o.ljp_to.name} (IBAN {bool(o.ljp_to.iban_valid)}).
              </p>
            ) : (
              <p className="muted">
                Möglicher LJP-Beitrag von bis zu {euro(o.ljp_contributions)} — bislang keine
                Empfänger*in festgelegt.
              </p>
            )}
            {o.seminar_days.length > 0 && (
              <OverviewTable
                head={["Tag", "Seminarstunden", "Seminartage"]}
                rows={o.seminar_days.map((d) => [d.day, d.total_duration, d.sum_days])}
              />
            )}
            {o.theoretic_ljp_participant_count < 5 && (
              <p className="field-error">
                Achtung: LJP-Beiträge sind nur ab 5 Teilnehmenden möglich (aktuell{" "}
                {o.theoretic_ljp_participant_count}).
              </p>
            )}

            <h3 className="fieldset-title">Zusammenfassung</h3>
            <OverviewTable
              head={["Position", "Betrag"]}
              rows={[
                ["Ausgaben", euro(o.total_bills_theoretic)],
                ["Organisationspauschale", euro(o.total_org_fee)],
                ["Zuschüsse durch den Verein", `-${euro(o.total_subsidies)}`],
                [
                  o.ljp_to ? "LJP-Beiträge" : "Potenzielle LJP-Beiträge",
                  `-${euro(o.ljp_contributions)}`,
                ],
                ["Verbleibende Kosten", euro(o.total_relative_costs)],
              ]}
            />

            {/* No submit here. This is an estimate, and handing a statement in
                is the ending of the submission flow — a second route to it was
                exactly the duplication that flow replaced. */}
            <div className="row-actions">
              <Button type="button" variant="ghost" onClick={onClose}>
                Schließen
              </Button>
            </div>
          </div>
        )}
      </QueryBoundary>
    </Modal>
  );
}

/* --- LJP interventions (the seminar time schedule) ----------------------- */

type InterventionData = { date_start: string; duration: string; activity: string };

// The duration is optional: an entry that is not course content has none.
const emptyIntervention: InterventionData = { date_start: "", duration: "", activity: "" };

function formatDateTime(value: string | null | undefined): string {
  if (!value) return "—";
  const d = new Date(value);
  return Number.isNaN(d.getTime()) ? value : d.toLocaleString("de-DE");
}

/**
 * The LJP proposal's "time schedule" (Django admin ``InterventionOnLJPInline``):
 * the seminar's program points, each with a start time, duration in hours and an
 * activity/method. Editable inline (add / edit / delete) and flushed with the
 * excursion's Save. Interventions belong to the LJP proposal, so they can only be
 * added once the proposal exists — until then the section shows a hint.
 */
/** Hours as the model can actually store them: 0–99.99, two decimals.
 *
 * `Intervention.duration` is DecimalField(max_digits=4, decimal_places=2), and
 * nothing said so — an entry of 1.333 (80 minutes) was refused outright with
 * "höchstens 2 Dezimalstellen" and no hint of an accepted format. Rounding on
 * blur means whatever someone types becomes something the server takes.
 */
const MAX_DURATION_HOURS = 99.99;

function normalizeHours(raw: string): string {
  const value = Number(raw);
  if (raw.trim() === "" || Number.isNaN(value)) return "";
  const clamped = Math.min(Math.max(value, 0), MAX_DURATION_HOURS);
  // Trailing zeros dropped: "1.50" reads worse than "1.5".
  return String(Math.round(clamped * 100) / 100);
}

/** End of a schedule entry, as a timestamp; null when it is not yet usable. */
function entryEnd(startLocal: string, hours: string): number | null {
  const start = fromDatetimeLocal(startLocal);
  if (!start) return null;
  const ms = Date.parse(start);
  if (Number.isNaN(ms)) return null;
  return ms + (Number(hours) || 0) * 3600_000;
}

/** Entry starts, chronological, ignoring rows that have no usable time yet. */
function sortedByStart<T>(rows: T[], startOf: (row: T) => string): T[] {
  return [...rows].sort((a, b) => {
    const x = Date.parse(fromDatetimeLocal(startOf(a)) ?? "");
    const y = Date.parse(fromDatetimeLocal(startOf(b)) ?? "");
    // Rows still being filled in keep their place at the end.
    if (Number.isNaN(x)) return Number.isNaN(y) ? 0 : 1;
    if (Number.isNaN(y)) return -1;
    return x - y;
  });
}

function InterventionsInline({
  proposalId,
  interventions,
  editing,
  invalidate,
  registerFlush,
}: {
  proposalId: number | null;
  interventions: LJPInterventionOut[];
  editing: boolean;
  invalidate: unknown[][];
  registerFlush: (fn: () => Promise<void>) => void;
}) {
  const createM = useApiMutation(
    (vars: { proposalId: number; d: InterventionData }) =>
      unwrap(
        client.POST("/api/members/ljp-proposals/{proposal_id}/interventions", {
          params: { path: { proposal_id: vars.proposalId } },
          body: {
            date_start: fromDatetimeLocal(vars.d.date_start) ?? vars.d.date_start,
            duration: vars.d.duration === "" ? null : vars.d.duration,
            activity: vars.d.activity,
          },
        }),
      ),
    { invalidate },
  );
  const updateM = useApiMutation(
    (vars: { id: number; d: InterventionData }) =>
      unwrap(
        client.PATCH("/api/members/interventions/{intervention_id}", {
          params: { path: { intervention_id: vars.id } },
          body: {
            date_start: fromDatetimeLocal(vars.d.date_start) ?? vars.d.date_start,
            duration: vars.d.duration === "" ? null : vars.d.duration,
            activity: vars.d.activity,
          },
        }),
      ),
    { invalidate },
  );
  const deleteM = useApiMutation(
    (id: number) =>
      unwrap(
        client.DELETE("/api/members/interventions/{intervention_id}", {
          params: { path: { intervention_id: id } },
        }),
      ),
    { invalidate },
  );

  const serverRows = interventions.map((i) => ({
    id: i.id,
    data: {
      date_start: toDatetimeLocal(i.date_start),
      duration: i.duration == null ? "" : String(i.duration),
      activity: i.activity,
    } as InterventionData,
  }));

  const { rows, setRow, removeRow, addRow } = useInlineDraft<InterventionData>({
    serverRows,
    editing,
    create: (d) => createM.mutateAsync({ proposalId: proposalId as number, d }),
    update: (id, d) => updateM.mutateAsync({ id, d }),
    remove: (id) => deleteM.mutateAsync(id),
    registerFlush,
  });
  const [adding, setAdding] = useState<InterventionData | null>(null);
  // An activity opened in the large dialog: the key of the row it belongs to
  // and the text being edited there, written back only on "Übernehmen". Only
  // the key is kept, so applying merges into the row as it is then — a refetch
  // while the dialog is open must not have its start or duration overwritten.
  const [expanded, setExpanded] = useState<{ key: string; text: string } | null>(null);

  // A schedule is read in time order, so show it that way rather than in the
  // order the entries happened to be typed.
  const ordered = useMemo(() => sortedByStart(rows, (r) => r.data.date_start), [rows]);

  /** Where the next entry starts: after the last one ends. */
  const nextStart = useMemo(() => {
    const ends = ordered
      .map((r) => entryEnd(r.data.date_start, r.data.duration))
      .filter((e): e is number => e !== null);
    if (ends.length === 0) return "";
    return toDatetimeLocal(new Date(Math.max(...ends)).toISOString()) ?? "";
  }, [ordered]);

  // Two entries claiming the same minute is nearly always a mistake, but it is
  // a warning rather than a block — a schedule may legitimately run in parallel.
  const overlaps = useMemo(() => {
    const out: string[] = [];
    for (let i = 1; i < ordered.length; i++) {
      const prev = ordered[i - 1];
      const cur = ordered[i];
      const prevEnd = entryEnd(prev.data.date_start, prev.data.duration);
      const curStart = Date.parse(fromDatetimeLocal(cur.data.date_start) ?? "");
      if (prevEnd === null || Number.isNaN(curStart)) continue;
      if (curStart < prevEnd) {
        out.push(
          `${formatDateTime(fromDatetimeLocal(cur.data.date_start))} beginnt, bevor der vorige Punkt endet.`,
        );
      }
    }
    return out;
  }, [ordered]);

  return (
    <>
      {overlaps.length > 0 && (
        <p className="field-hint schedule-warning" role="status">
          Überschneidung im Zeitplan: {overlaps.join(" ")}
        </p>
      )}
      <InlineTable
        title="Zeitplan"
        rows={ordered}
        rowKey={(row) => row.key}
        editing={editing}
        onDelete={(row) => removeRow(row)}
        onAdd={
          proposalId !== null
            ? () => setAdding({ ...emptyIntervention, date_start: nextStart })
            : undefined
        }
        addLabel="Programmpunkt"
        empty={
          proposalId === null
            ? "Bitte zuerst den LJP-Antrag speichern, um Programmpunkte anzulegen."
            : "Keine Programmpunkte."
        }
        columns={[
          {
            header: "Beginn",
            className: "schedule-start",
            cell: (row: DraftRow<InterventionData>) =>
              editing ? (
                <input
                  type="datetime-local"
                  value={row.data.date_start}
                  onChange={(e) => setRow(row, { ...row.data, date_start: e.target.value })}
                />
              ) : (
                formatDateTime(fromDatetimeLocal(row.data.date_start))
              ),
          },
          {
            header: "Dauer (h)",
            className: "schedule-duration",
            cell: (row: DraftRow<InterventionData>) =>
              editing ? (
                <input
                  type="number"
                  step="0.25"
                  min="0"
                  max={MAX_DURATION_HOURS}
                  value={row.data.duration}
                  onChange={(e) => setRow(row, { ...row.data, duration: e.target.value })}
                  onBlur={(e) =>
                    setRow(row, { ...row.data, duration: normalizeHours(e.target.value) })
                  }
                />
              ) : (
                row.data.duration || "—"
              ),
          },
          {
            header: "Aktion / Methode",
            // The description is the substance of a schedule entry, so it takes
            // the room the start and duration do not need, and a longer one can
            // be opened in a dialog rather than typed through a narrow cell.
            className: "schedule-activity",
            cell: (row: DraftRow<InterventionData>) =>
              editing ? (
                <div className="schedule-activity-edit">
                  <textarea
                    rows={2}
                    aria-label="Aktion / Methode"
                    value={row.data.activity}
                    onChange={(e) => setRow(row, { ...row.data, activity: e.target.value })}
                  />
                  <button
                    type="button"
                    className="btn ghost icon"
                    aria-label="Aktion / Methode im großen Fenster bearbeiten"
                    title="Im großen Fenster bearbeiten"
                    onClick={() => setExpanded({ key: row.key, text: row.data.activity })}
                  >
                    ⤢
                  </button>
                </div>
              ) : (
                row.data.activity || "—"
              ),
          },
        ]}
      />
      {adding && (
        <Modal title="Programmpunkt hinzufügen" onClose={() => setAdding(null)}>
          <div className="stack">
            <Field label="Beginn">
              <input
                type="datetime-local"
                value={adding.date_start}
                onChange={(e) => setAdding({ ...adding, date_start: e.target.value })}
              />
            </Field>
            <Field label="Dauer (Stunden)" hint="In Stunden, z. B. 1.5 für 90 Minuten. Höchstens 99,99. Leer lassen, falls der Punkt kein Kursinhalt ist.">
              <input
                type="number"
                step="0.25"
                min="0"
                max={MAX_DURATION_HOURS}
                value={adding.duration}
                onChange={(e) => setAdding({ ...adding, duration: e.target.value })}
                onBlur={(e) => setAdding({ ...adding, duration: normalizeHours(e.target.value) })}
              />
            </Field>
            <Field label="Aktion / Methode">
              <textarea
                rows={6}
                value={adding.activity}
                onChange={(e) => setAdding({ ...adding, activity: e.target.value })}
              />
            </Field>
            <div className="row-actions">
              <Button
                type="button"
                disabled={!adding.date_start || !adding.activity.trim()}
                onClick={() => {
                  addRow(adding);
                  setAdding(null);
                }}
              >
                Hinzufügen
              </Button>
              <Button type="button" variant="ghost" onClick={() => setAdding(null)}>
                Abbrechen
              </Button>
            </div>
          </div>
        </Modal>
      )}
      {expanded && (
        <Modal title="Aktion / Methode" onClose={() => setExpanded(null)} size="lg">
          <div className="stack">
            <Field label="Aktion / Methode">
              <textarea
                className="schedule-activity-large"
                rows={16}
                autoFocus
                // Continue at the end of the text, not before it.
                onFocus={(e) => {
                  const end = e.currentTarget.value.length;
                  e.currentTarget.setSelectionRange(end, end);
                }}
                value={expanded.text}
                onChange={(e) => setExpanded({ ...expanded, text: e.target.value })}
              />
            </Field>
            <div className="row-actions">
              <Button
                type="button"
                onClick={() => {
                  const row = rows.find((r) => r.key === expanded.key);
                  if (row) setRow(row, { ...row.data, activity: expanded.text });
                  setExpanded(null);
                }}
              >
                Übernehmen
              </Button>
              <Button type="button" variant="ghost" onClick={() => setExpanded(null)}>
                Abbrechen
              </Button>
            </div>
          </div>
        </Modal>
      )}
    </>
  );
}
