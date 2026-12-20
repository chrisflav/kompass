import { Fragment, useEffect, useMemo, useState } from "react";
import { useNavigate, useParams, useSearchParams } from "react-router-dom";

import { ApiError, client, downloadArtifact, unwrap } from "../../api/http";
import { allows, useHiddenFields, usePermissions } from "../../api/me";
import { useApiMutation, useApiQuery } from "../../api/hooks";
import {
  queryKeys,
  useExcursions,
  useGroups,
  useMemberRefs,
  useMembers,
} from "../../api/queries";
import { useFieldsetHelp, useRowHints, useSectionHelp } from "../../api/helpTexts";
import { AuditHistoryTab } from "../audit/AuditHistoryTab";
import { ExcursionRegistrationTab } from "./ExcursionRegistration";
import { InlineTable } from "../../components/inline";
import { useFlushRegistry, useInlineDraft, type DraftRow } from "../../components/inlineDraft";
import { ListToolbar, useListView, type ListViewConfig } from "../../components/list";
import { parseMemberSelection } from "../../components/memberSelection";
import {
  Badge,
  boolBadge,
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

type ExcursionBrief = components["schemas"]["ExcursionBrief"];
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

/** The list's "Genehmigt" filter, left out with the hidden `approved`. */
const approvedFilter = {
  key: "approved",
  label: "Genehmigt",
  options: [
    { value: "yes", label: "Genehmigt" },
    { value: "no", label: "Abgelehnt" },
    { value: "unknown", label: "Unbekannt" },
  ],
  match: (e: ExcursionBrief, v: string) =>
    v === "yes"
      ? e.approved === true
      : v === "no"
        ? e.approved === false
        : e.approved === null || e.approved === undefined,
};

/* --- list ----------------------------------------------------------------
 * Admin FreizeitAdmin: list_display (__str__/name, date "Begin", place,
 * approved), search_fields (name), ordering (-date), list_filter (has_participant,
 * groups, approved). We port the place + approved columns, name search, the
 * approved filter, and sortable date defaulting to newest first. */

export function ExcursionsList() {
  const { capable } = usePermissions();
  const navigate = useNavigate();
  const hidden = useHiddenFields();
  const approvedShown = hidden.shown("excursion", "approved");
  const [creating, setCreating] = useState(false);
  // "Ausfahrt aus Auswahl" on the member list arrives with `?members=`: the
  // create form opens with those members as participants.
  const [searchParams, setSearchParams] = useSearchParams();
  const preselected = useMemo(
    () => parseMemberSelection(searchParams.get("members")),
    [searchParams],
  );
  // The start page's "Neue Ausfahrt" arrives with `?new=1`.
  const requested = searchParams.get("new") === "1";
  const mayCreate = capable("create_excursion");
  const createOpen = mayCreate && (creating || requested || preselected.length > 0);
  const closeCreate = () => {
    setCreating(false);
    if (searchParams.has("members") || searchParams.has("new")) {
      const next = new URLSearchParams(searchParams);
      next.delete("members");
      next.delete("new");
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
        ...(approvedShown ? [approvedFilter] : []),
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
    [groupOptions, memberOptions, membersQuery.isLoading, approvedShown],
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
              <ExcursionCreateForm
                enums={enums}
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
              ...hidden.when("excursion", "place", {
                header: "Ort",
                cell: (e: ExcursionBrief) => e.place || "—",
                sortKey: "place",
              }),
              ...hidden.when("excursion", "approved", {
                header: "Genehmigt",
                cell: (e: ExcursionBrief) => approvedBadge(e.approved),
                sortKey: "approved",
              }),
            ]}
          />
        )}
      </QueryBoundary>
    </div>
  );
}

/* --- create -------------------------------------------------------------- */

function ExcursionCreateForm({
  enums,
  participantIds,
  onDone,
}: {
  enums: ActivityEnums;
  /** Participants to start with, like the admin's `?members=` pre-filled inline. */
  participantIds: number[];
  onDone: () => void;
}) {
  const toast = useToast();
  const navigate = useNavigate();
  const { shown } = useHiddenFields();
  const [form, setForm] = useState({
    name: "",
    place: "",
    date: "",
    end: "",
    difficulty: String(defaultChoice(enums, "difficulty")),
    tour_type: String(defaultChoice(enums, "tour_type")),
    group_ids: [] as number[],
    participant_ids: participantIds,
  });
  const [fieldErrors, setFieldErrors] = useState<Record<string, string[]>>({});

  const groupsQuery = useGroups();
  const groupOptions: Option[] = useMemo(
    () => (groupsQuery.data ?? []).map((g) => ({ value: g.id, label: g.name })),
    [groupsQuery.data],
  );
  // The picker searches every confirmed member, as the admin's participant
  // inline offered them all; null until it first opens. The members of a
  // selection come from the user's own list, which names them.
  const [memberSearch, setMemberSearch] = useState<string | null>(null);
  const refsQuery = useMemberRefs(memberSearch ?? "", {}, { enabled: memberSearch !== null });
  const selectionQuery = useMembers({ enabled: participantIds.length > 0 });
  const memberOptions: Option[] = useMemo(
    () => (refsQuery.data ?? []).map((m) => ({ value: m.id, label: m.name })),
    [refsQuery.data],
  );
  const [pickedNames, setPickedNames] = useState(new Map<number, string>());
  const memberNames = useMemo(
    () =>
      new Map([
        ...(selectionQuery.data ?? []).map((m) => [m.id, m.name] as const),
        ...pickedNames,
      ]),
    [selectionQuery.data, pickedNames],
  );
  const pickParticipants = (ids: number[]) => {
    const names = new Map(pickedNames);
    for (const o of memberOptions) if (ids.includes(o.value)) names.set(o.value, o.label);
    setPickedNames(names);
    setForm({ ...form, participant_ids: ids });
  };
  const leaders = useNewLeaders();

  const mutation = useApiMutation(
    () => {
      const body: ExcursionCreate = {
        name: form.name,
        place: form.place || null,
        date: fromDatetimeLocal(form.date),
        end: fromDatetimeLocal(form.end),
        difficulty: Number(form.difficulty),
        tour_type: Number(form.tour_type),
        group_ids: form.group_ids,
        jugendleiter_ids: leaders.ids,
        activity_ids: [],
        participant_ids: form.participant_ids,
      };
      return unwrap(client.POST("/api/members/excursions", { body }));
    },
    {
      invalidate: [["excursions"]],
      markStale: [queryKeys.members()],
      onSuccess: (created: ExcursionOut) => {
        toast.success("Ausfahrt angelegt.");
        onDone();
        navigate(`/kompass/excursions/${created.id}`);
      },
      onError: (e: Error) => {
        if (e instanceof ApiError) setFieldErrors(e.fieldErrors);
        toast.error(e.message);
      },
    },
  );

  return (
    <form
      className="stack"
      onSubmit={(e) => {
        e.preventDefault();
        setFieldErrors({});
        mutation.mutate(undefined);
      }}
    >
      <Field label="Aktivität">
        <input value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} />
        {fieldErrors.name && <div className="field-error">{fieldErrors.name.join(" ")}</div>}
      </Field>
      {shown("excursion", "place") && (
        <Field label="Stützpunkt / Ort">
          <input value={form.place} onChange={(e) => setForm({ ...form, place: e.target.value })} />
        </Field>
      )}
      <Field label="Von">
        <input
          type="datetime-local"
          value={form.date}
          onChange={(e) => setForm({ ...form, date: e.target.value })}
        />
      </Field>
      <Field label="Bis">
        <input
          type="datetime-local"
          value={form.end}
          onChange={(e) => setForm({ ...form, end: e.target.value })}
        />
      </Field>
      <Field label="Schwierigkeit">
        <ChoiceSelect
          value={form.difficulty}
          onChange={(v) => setForm({ ...form, difficulty: v })}
          options={selectOptions<number>(enums, "difficulty")}
        />
      </Field>
      <Field label="Tourtyp">
        <ChoiceSelect
          value={form.tour_type}
          onChange={(v) => setForm({ ...form, tour_type: v })}
          options={selectOptions<number>(enums, "tour_type")}
        />
      </Field>
      <Field group label="Gruppen">
        <MultiSelect
          options={groupOptions}
          selected={form.group_ids}
          onChange={(ids) => setForm({ ...form, group_ids: ids })}
          placeholder="Gruppe hinzufügen…"
        />
      </Field>
      <Field group label="Leiter*innen">
        <MultiSelect
          options={leaders.options}
          selected={leaders.ids}
          onChange={leaders.setIds}
          placeholder="Leiter*in hinzufügen…"
          searchable
        />
      </Field>
      <Field group label="Teilnehmende">
        <MultiSelect
          options={memberOptions}
          names={memberNames}
          selected={form.participant_ids}
          onChange={pickParticipants}
          placeholder="Teilnehmer*in hinzufügen…"
          loading={refsQuery.isLoading}
          onSearch={setMemberSearch}
        />
        {fieldErrors.participant_ids && (
          <div className="field-error">{fieldErrors.participant_ids.join(" ")}</div>
        )}
      </Field>
      <div className="row-actions">
        <Button type="submit" busy={mutation.isPending}>
          Anlegen
        </Button>
        <Button type="button" variant="ghost" onClick={onDone}>
          Abbrechen
        </Button>
      </div>
    </form>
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
      {({ excursion, enums }) => <ExcursionDetailBody excursion={excursion} enums={enums} />}
    </QueryBoundary>
  );
}

function makeForm(e: ExcursionOut, enums: ActivityEnums) {
  return {
    name: e.name ?? "",
    place: e.place ?? "",
    postcode: e.postcode ?? "",
    destination: e.destination ?? "",
    date: toDatetimeLocal(e.date),
    end: toDatetimeLocal(e.end),
    description: e.description ?? "",
    difficulty: String(e.difficulty),
    tour_type: String(e.tour_type),
    tour_approach: String(e.tour_approach),
    kilometers_traveled: String(e.kilometers_traveled),
    no_costs: e.no_costs,
    group_ids: e.groups.map((g) => g.id),
    jugendleiter_ids: e.jugendleiter.map((j) => j.id),
    activity_ids: e.activity.map((a) => a.id),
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
  const { can, capable } = usePermissions();
  const hidden = useHiddenFields();
  const [searchParams] = useSearchParams();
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
  const [editing, setEditing] = useState(false);
  const [form, setForm] = useState(() => makeForm(excursion, enums));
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
    setEditing(true);
  }

  const generalRows: DetailRow[] = [
    { label: "Code", value: excursion.code },
    {
      label: "Aktivität",
      field: "name",
      value: excursion.name || "—",
      edit: (
        <input value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} />
      ),
    },
    {
      label: "Stützpunkt / Ort",
      field: "place",
      value: excursion.place || "—",
      edit: (
        <input value={form.place} onChange={(e) => setForm({ ...form, place: e.target.value })} />
      ),
    },
    {
      label: "PLZ",
      field: "postcode",
      value: excursion.postcode || "—",
      edit: (
        <input
          value={form.postcode}
          onChange={(e) => setForm({ ...form, postcode: e.target.value })}
        />
      ),
    },
    {
      label: "Ziel",
      field: "destination",
      value: excursion.destination || "—",
      edit: (
        <input
          value={form.destination}
          onChange={(e) => setForm({ ...form, destination: e.target.value })}
        />
      ),
    },
    {
      label: "Von",
      field: "date",
      value: formatDate(excursion.date),
      edit: (
        <input
          type="datetime-local"
          value={form.date}
          onChange={(e) => setForm({ ...form, date: e.target.value })}
        />
      ),
    },
    {
      label: "Bis",
      field: "end",
      value: formatDate(excursion.end),
      edit: (
        <input
          type="datetime-local"
          value={form.end}
          onChange={(e) => setForm({ ...form, end: e.target.value })}
        />
      ),
    },
    {
      label: "Beschreibung",
      field: "description",
      value: excursion.description || "—",
      edit: (
        <textarea
          value={form.description}
          onChange={(e) => setForm({ ...form, description: e.target.value })}
        />
      ),
    },
    {
      label: "Gruppen",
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
      label: "Leiter*innen",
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
      label: "Kategorien",
      field: "activity",
      value: excursion.activity.length ? excursion.activity.map((a) => a.name).join(", ") : "—",
      edit: (
        <MultiSelect
          options={categoryOptions}
          selected={form.activity_ids}
          onChange={(ids) => setForm({ ...form, activity_ids: ids })}
        />
      ),
    },
    {
      label: "Schwierigkeit",
      field: "difficulty",
      value: excursion.difficulty_str || "—",
      edit: (
        <ChoiceSelect
          value={form.difficulty}
          onChange={(v) => setForm({ ...form, difficulty: v })}
          options={selectOptions<number>(enums, "difficulty")}
        />
      ),
    },
    {
      label: "Tourtyp",
      field: "tour_type",
      value: excursion.tour_type_str || "—",
      edit: (
        <ChoiceSelect
          value={form.tour_type}
          onChange={(v) => setForm({ ...form, tour_type: v })}
          options={selectOptions<number>(enums, "tour_type")}
        />
      ),
    },
    {
      label: "Verkehrsmittel",
      field: "tour_approach",
      value: excursion.tour_approach_str || "—",
      edit: (
        <ChoiceSelect
          value={form.tour_approach}
          onChange={(v) => setForm({ ...form, tour_approach: v })}
          options={selectOptions<number>(enums, "tour_approach")}
        />
      ),
    },
    {
      label: "Fahrstrecke (km)",
      field: "kilometers_traveled",
      value: excursion.kilometers_traveled,
      edit: (
        <input
          type="number"
          value={form.kilometers_traveled}
          onChange={(e) => setForm({ ...form, kilometers_traveled: e.target.value })}
        />
      ),
    },
    {
      label: "Keine Kosten / keine Abrechnung nötig",
      field: "no_costs",
      value: boolBadge(excursion.no_costs),
      edit: (
        <input
          type="checkbox"
          checked={form.no_costs}
          onChange={(e) => setForm({ ...form, no_costs: e.target.checked })}
        />
      ),
    },
  ];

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
        <input
          value={form.ljp_title}
          onChange={(e) => setForm({ ...form, ljp_title: e.target.value })}
        />
      ),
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
    const body: ExcursionUpdate = hidden.omit<ExcursionUpdate>(
      {
        name: form.name,
        place: form.place,
        postcode: form.postcode || null,
        destination: form.destination || null,
        date: fromDatetimeLocal(form.date),
        end: fromDatetimeLocal(form.end),
        description: form.description || null,
        difficulty: Number(form.difficulty),
        tour_type: Number(form.tour_type),
        tour_approach: Number(form.tour_approach),
        kilometers_traveled: Number(form.kilometers_traveled),
        no_costs: form.no_costs,
        group_ids: form.group_ids,
        jugendleiter_ids: form.jugendleiter_ids,
        activity_ids: form.activity_ids,
      },
      "excursion",
    );
    // Approval status and comments are permission-gated server-side
    // (manage_approval_excursion and view_approval_excursion). Only send them
    // when the user actually changed one, so a non-approver editing the general
    // fields is not rejected with 403.
    const origApproved =
      excursion.approved === true ? "true" : excursion.approved === false ? "false" : "";
    if (hidden.shown("excursion", "approved") && form.approved !== origApproved) {
      body.approved = form.approved === "" ? null : form.approved === "true";
    }
    if (
      hidden.shown("excursion", "approval_comments") &&
      (form.approval_comments || "") !== (excursion.approval_comments || "")
    ) {
      body.approval_comments = form.approval_comments || null;
    }
    if (
      hidden.shown("excursion", "approved_extra_youth_leader_count") &&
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
      toast.success("Gespeichert.");
      setEditing(false);
    } catch (e) {
      if (e instanceof ApiError) setFieldErrors(e.fieldErrors);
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
              <Button type="button" variant="ghost" onClick={() => setEditing(false)}>
                Abbrechen
              </Button>
              <Button
                type="submit"
                busy={mutation.isPending || ljpCreate.isPending || ljpUpdate.isPending}
              >
                Speichern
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
              {/* The composer, addressed to this trip and offering its
                  templates (the admin's "send_mail_to" action). */}
              {capable("create_message") && (
                <Button
                  type="button"
                  variant="ghost"
                  onClick={() => navigate(`/kompass/mailer/messages/new?excursion=${excursion.id}`)}
                >
                  Mail an Teilnehmende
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
        tabs={[
          {
            id: "allgemein",
            label: "Allgemein",
            content: (
              <>
                {fsetNote("name")}
                <EditableDetail
                  rows={withHints(hidden.rows(generalRows, "excursion"), "freizeit")}
                  editing={editing}
                  errors={fieldErrors}
                />
              </>
            ),
          },
          // Left out when every field on it is hidden.
          ...(hidden.rows(approvalRows, "excursion").length
            ? [
                {
                  id: "genehmigung",
                  label: "Genehmigung",
                  content: (
                    <>
                      {fsetNote("approved")}
                      <EditableDetail
                        rows={withHints(hidden.rows(approvalRows, "excursion"), "freizeit")}
                        editing={editing}
                        errors={fieldErrors}
                      />
                    </>
                  ),
                },
              ]
            : []),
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
          // Registration by link (#120): its routes need the excursion's `change`.
          // Every panel stays mounted, so it is fetched only once opened.
          ...(allows(excursion, "change")
            ? [
                {
                  id: "anmeldung",
                  label: "Anmeldung",
                  content: searchParams.get("tab") === "anmeldung" && (
                    <ExcursionRegistrationTab excursionId={excursion.id} />
                  ),
                },
              ]
            : []),
          // The history endpoint's own rule (`view_history`): whoever may
          // change the object, and auditors.
          ...(allows(excursion, "view_history")
            ? [
                {
                  id: "verlauf",
                  label: "Verlauf",
                  content: <AuditHistoryTab model="members.freizeit" objectId={excursion.id} />,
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

// Only ever called with a `fromDatetimeLocal` result (null or a valid ISO
// string it produced itself), so there is no invalid-but-truthy case to format.
function formatDateTime(value: string | null | undefined): string {
  if (!value) return "—";
  return new Date(value).toLocaleString("de-DE");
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
  // `fromDatetimeLocal` already validates: whatever it returns parses fine.
  if (!start) return null;
  return Date.parse(start) + (Number(hours) || 0) * 3600_000;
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
    // `toDatetimeLocal` of a timestamp's own `toISOString()` always succeeds
    // and returns a string (never null/undefined), so there is no fallback case.
    return toDatetimeLocal(new Date(Math.max(...ends)).toISOString());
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
