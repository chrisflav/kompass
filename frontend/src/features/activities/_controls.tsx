import { useMemo, useState } from "react";
import { Link } from "react-router-dom";

import { client, unwrap } from "../../api/http";
import { useApiMutation, useApiQuery } from "../../api/hooks";
import { useMe } from "../../api/me";
import { useMembers } from "../../api/queries";
import { InlineTable } from "../../components/inline";
import { useInlineDraft } from "../../components/inlineDraft";
import { AddPicker, MultiSelect, Select, formatDate } from "../../components/ui";
import type { components } from "../../api/schema";

// Re-export the shared searchable-badge MultiSelect so activities call sites
// (Groups/Excursions/Klettertreff) pick it up unchanged.
export { MultiSelect };

/**
 * The leaders of an activity being created. Until the field is changed they are
 * the signed-in user's own member, since whoever creates an activity almost
 * always leads it; an account without a linked member starts empty. The own
 * member is added to `options` so its badge shows a name while the member list
 * is still loading.
 */
export function useNewLeaders(options: Option[]) {
  const me = useMe();
  const [chosen, setChosen] = useState<number[] | null>(null);
  const ownId = me.data?.member_id ?? null;
  const ownName = me.data?.name ?? "";
  const ids = chosen ?? (ownId === null ? [] : [ownId]);
  const withOwn = useMemo(
    () =>
      ownId === null || options.some((o) => o.value === ownId)
        ? options
        : [{ value: ownId, label: ownName }, ...options],
    [options, ownId, ownName],
  );
  return { ids, setIds: setChosen, options: withOwn };
}

/** Today's date as an `<input type="date">` value, in local time. */
export function todayInputValue(now = new Date()) {
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())}`;
}

/**
 * Shared edit controls for the activities feature. The members `/enums` endpoint
 * only exposes the choice fields of the `Member` model, so the choice fields on
 * Group / Freizeit / ActivityCategory (weekday, difficulty, tour type, transport,
 * LJP category) are declared here as static option lists mirroring the admin
 * choices. FK/M2M options are fetched from the related list endpoints at the call
 * site and passed to {@link MultiSelect}.
 */

export interface Option {
  value: number;
  label: string;
}

/** LJPProposal.category choices (IntegerField choices=LJP_CATEGORIES). */
export const LJP_PROPOSAL_CATEGORY_OPTIONS: Option[] = [
  { value: 2, label: "Themenorientierte Bildungsmaßnahme" },
  { value: 1, label: "Jugendleiter*innenweiterbildung" },
];

/** LJPProposal.goal choices (IntegerField choices=LJP_GOALS). */
export const LJP_GOAL_OPTIONS: Option[] = [
  { value: 1, label: "Qualifizierung" },
  { value: 2, label: "Partizipation" },
  { value: 3, label: "Persönlichkeitsentwicklung" },
  { value: 4, label: "Umwelt" },
];

/** LJPProposal.not_bw_reason choices (IntegerField choices=NOT_BW_REASONS). */
export const LJP_NOT_BW_REASON_OPTIONS: Option[] = [
  { value: 1, label: "aufgrund der Lehrgangsinhalte" },
  { value: 2, label: "trägereigene Räumlichkeiten" },
  { value: 3, label: "Grenznähe" },
  { value: 4, label: "wirtschaftliche Sparsamkeit" },
];

/** Weekday choices (Group.weekday, IntegerField choices=WEEKDAYS). */
export const WEEKDAY_OPTIONS: Option[] = [
  { value: 0, label: "Montag" },
  { value: 1, label: "Dienstag" },
  { value: 2, label: "Mittwoch" },
  { value: 3, label: "Donnerstag" },
  { value: 4, label: "Freitag" },
  { value: 5, label: "Samstag" },
  { value: 6, label: "Sonntag" },
];

/** Freizeit.difficulty choices. */
export const DIFFICULTY_OPTIONS: Option[] = [
  { value: 1, label: "leicht" },
  { value: 2, label: "mittel" },
  { value: 3, label: "schwer" },
];

/** Freizeit.tour_type choices. */
export const TOUR_TYPE_OPTIONS: Option[] = [
  { value: 0, label: "Gemeinschaftstour" },
  { value: 1, label: "Führungstour" },
  { value: 2, label: "Ausbildung" },
];

/** Freizeit.tour_approach ("Verkehrsmittel") choices. */
export const TOUR_APPROACH_OPTIONS: Option[] = [
  { value: 0, label: "Muskelkraft" },
  { value: 1, label: "ÖPNV" },
  { value: 2, label: "Fahrgemeinschaften" },
];

/** ActivityCategory.ljp_category choices (CharField choices=LJP_CATEGORIES). */
export const LJP_CATEGORY_OPTIONS: { value: string; label: string }[] = [
  { value: "Winter", label: "Winter" },
  { value: "Skibergsteigen", label: "Skibergsteigen" },
  { value: "Klettern", label: "Klettern" },
  { value: "Bergsteigen", label: "Bergsteigen" },
  { value: "Theorie", label: "Theorie" },
  { value: "Sonstiges", label: "Sonstiges" },
];

/** Single-select over integer choices ("" = unset); styled searchable dropdown. */
export function ChoiceSelect({
  value,
  onChange,
  options,
  allowEmpty = false,
}: {
  value: string;
  onChange: (v: string) => void;
  options: Option[];
  allowEmpty?: boolean;
}) {
  return <Select value={value} onChange={onChange} options={options} allowEmpty={allowEmpty} />;
}

/**
 * Adds members to an inline one per click, straight into its list: the
 * klettertreff attendees and the excursion / note-list participants. Members
 * already on the list (saved or staged) are not offered again, so none is added
 * twice; a pick drops out of the options for the same reason.
 */
export function MemberAddPicker({
  options,
  loading,
  excludeIds,
  onAdd,
}: {
  options: Option[];
  /** The member list is still being fetched. */
  loading: boolean;
  excludeIds: (number | null)[];
  onAdd: (member: Option) => void;
}) {
  const taken = new Set(excludeIds);
  const available = options.filter((o) => !taken.has(o.value));
  const emptyText =
    available.length === 0 && options.length > 0
      ? "Alle Mitglieder sind bereits eingetragen."
      : "Keine Treffer.";

  return (
    <AddPicker
      label="Teilnehmende hinzufügen"
      options={available}
      onAdd={onAdd}
      loading={loading}
      emptyText={emptyText}
    />
  );
}

/** ISO datetime → value for `<input type="datetime-local">` (local time, no tz). */
export function toDatetimeLocal(value: string | null | undefined): string {
  if (!value) return "";
  const d = new Date(value);
  if (Number.isNaN(d.getTime())) return "";
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

/** `<input type="datetime-local">` value → ISO string for the API (or null). */
export function fromDatetimeLocal(value: string): string | null {
  if (!value) return null;
  const d = new Date(value);
  return Number.isNaN(d.getTime()) ? null : d.toISOString();
}

type ExcursionParticipantOut = components["schemas"]["ExcursionParticipantOut"];
type ExcursionParticipantCreate = components["schemas"]["ExcursionParticipantCreate"];

/**
 * Member-on-list inline (Django admin `MemberOnListInline`), shared by the
 * excursion and note-list change views. A `MemberOnList` row links a member to
 * the parent (Freizeit or MemberNoteList) with an optional per-entry comment.
 * The parent-scoped list/create endpoints differ, so the caller supplies the
 * list query key, the fetcher and the creator; removal and comment edits go
 * through the shared `/participants/{id}` endpoint. Supports add, per-row
 * comment edit and delete.
 *
 * Each name links to the member's record when the API says the viewer may open
 * it (leading an excursion shows its list, not every participant's record). A
 * further column shows the age — on an excursion the age on its first day — or,
 * switched by its header, the birth date; the choice is remembered per browser.
 */
type ParticipantData = {
  member_id: number | null;
  member_name: string;
  comments: string;
  /** Read-only facts from the server; unknown for a row not yet saved. */
  age?: number | null;
  birth_date?: string | null;
  may_view_member?: boolean;
};

type BirthColumn = "age" | "birth_date";
const BIRTH_COLUMN_KEY = "kompass.participants.birthColumn";

function readBirthColumn(): BirthColumn {
  try {
    if (localStorage.getItem(BIRTH_COLUMN_KEY) === "birth_date") return "birth_date";
  } catch {
    // Unreadable storage: fall through to the default.
  }
  return "age";
}

function storeBirthColumn(choice: BirthColumn) {
  try {
    localStorage.setItem(BIRTH_COLUMN_KEY, choice);
  } catch {
    // Unwritable storage: the choice still holds for this page, just not beyond.
  }
}

export function ParticipantsInline({
  title,
  editing,
  queryKey,
  listFn,
  createFn,
  invalidate,
  registerFlush,
  ageLabel = "Alter",
}: {
  title: string;
  editing: boolean;
  queryKey: unknown[];
  listFn: () => Promise<ExcursionParticipantOut[]>;
  createFn: (body: ExcursionParticipantCreate) => Promise<unknown>;
  invalidate: unknown[][];
  registerFlush: (fn: () => Promise<void>) => void;
  /** Header of the age column; an excursion names the date the age is taken on. */
  ageLabel?: string;
}) {
  const listQuery = useApiQuery(queryKey, listFn);
  const membersQuery = useMembers({ enabled: editing });
  const memberOptions: Option[] = useMemo(
    () => (membersQuery.data ?? []).map((m) => ({ value: m.id, label: m.name })),
    [membersQuery.data],
  );

  const createM = useApiMutation((body: ExcursionParticipantCreate) => createFn(body), { invalidate });
  const removeM = useApiMutation(
    (id: number) =>
      unwrap(
        client.DELETE("/api/members/participants/{participant_id}", {
          params: { path: { participant_id: id } },
        }),
      ),
    { invalidate },
  );
  const patchM = useApiMutation(
    (vars: { id: number; comments: string }) =>
      unwrap(
        client.PATCH("/api/members/participants/{participant_id}", {
          params: { path: { participant_id: vars.id } },
          body: { comments: vars.comments },
        }),
      ),
    { invalidate },
  );

  const serverRows = (listQuery.data ?? []).map((r) => ({
    id: r.id,
    data: {
      member_id: r.member.id,
      member_name: r.member.name,
      comments: r.comments ?? "",
      age: r.age_at_excursion ?? r.member.age,
      birth_date: r.member.birth_date,
      may_view_member: r.may_view_member,
    } as ParticipantData,
  }));

  const { rows, setRow, removeRow, addRow } = useInlineDraft<ParticipantData>({
    serverRows,
    editing,
    create: (d) => createM.mutateAsync({ member_id: d.member_id ?? 0, comments: d.comments }),
    update: (id, d) => patchM.mutateAsync({ id, comments: d.comments }),
    remove: (id) => removeM.mutateAsync(id),
    registerFlush,
  });

  const [birthColumn, setBirthColumn] = useState<BirthColumn>(readBirthColumn);
  const toggleBirthColumn = () => {
    const next = birthColumn === "age" ? "birth_date" : "age";
    setBirthColumn(next);
    storeBirthColumn(next);
  };

  return (
    <>
      <InlineTable
        title={title}
        rows={rows}
        rowKey={(row) => row.key}
        editing={editing}
        onDelete={(row) => removeRow(row)}
        renderAdd={() => (
          <MemberAddPicker
            options={memberOptions}
            loading={membersQuery.isLoading}
            excludeIds={rows.map((row) => row.data.member_id)}
            onAdd={(m) => addRow({ member_id: m.value, member_name: m.label, comments: "" })}
          />
        )}
        columns={[
          {
            header: "Teilnehmende",
            cell: (row) =>
              // No link while editing: leaving the page would drop the unsaved draft.
              !editing && row.data.may_view_member && row.data.member_id !== null ? (
                <Link to={`/kompass/members/${row.data.member_id}`}>{row.data.member_name}</Link>
              ) : (
                row.data.member_name || "—"
              ),
          },
          {
            header: "Alter / Geburtsdatum",
            headerCell: (
              <button
                type="button"
                className="th-sort"
                onClick={toggleBirthColumn}
                title={birthColumn === "age" ? "Geburtsdatum anzeigen" : `${ageLabel} anzeigen`}
              >
                {birthColumn === "age" ? ageLabel : "Geburtsdatum"}
                <span className="sort-arrow" aria-hidden="true">
                  ⇄
                </span>
              </button>
            ),
            cell: (row) =>
              birthColumn === "age" ? (row.data.age ?? "—") : formatDate(row.data.birth_date),
          },
          {
            header: "Kommentar",
            cell: (row) =>
              editing ? (
                <input
                  value={row.data.comments}
                  onChange={(e) => setRow(row, { ...row.data, comments: e.target.value })}
                />
              ) : (
                row.data.comments || "—"
              ),
          },
        ]}
      />
    </>
  );
}
