import { useMemo, useState } from "react";
import { Link } from "react-router-dom";

import { client, unwrap } from "../../api/http";
import { useApiMutation, useApiQuery } from "../../api/hooks";
import { useHiddenFields, useMe } from "../../api/me";
import { type MemberRefsFor, useMemberRefs, useYouthLeaders } from "../../api/queries";
import { InlineTable } from "../../components/inline";
import { useInlineDraft } from "../../components/inlineDraft";
import { AddPicker, Badge, MultiSelect, Select, formatDate } from "../../components/ui";
import type { components } from "../../api/schema";

// Re-export the shared searchable-badge MultiSelect so activities call sites
// (Groups/Excursions/Klettertreff) pick it up unchanged.
export { MultiSelect };

/**
 * The choices for an activity's leaders: the youth leaders, as the API accepts
 * only those as new leaders. `current` are the record's leaders, kept selectable
 * even if they have left the youth leader group since (the API keeps them too).
 */
const NO_LEADERS: { id: number; name: string }[] = [];

export function useLeaderOptions(
  current: { id: number; name: string }[] = NO_LEADERS,
  enabled = true,
): Option[] {
  const youthLeaders = useYouthLeaders({ enabled });
  return useMemo(() => {
    const options = (youthLeaders.data ?? []).map((m) => ({ value: m.id, label: m.name }));
    const missing = current
      .filter((m) => !options.some((o) => o.value === m.id))
      .map((m) => ({ value: m.id, label: m.name }));
    return [...missing, ...options];
  }, [youthLeaders.data, current]);
}

/**
 * The leaders of an activity being created. Until the field is changed they are
 * the signed-in user's own member if that is a youth leader, since whoever
 * creates an activity almost always leads it; otherwise they start empty.
 */
export function useNewLeaders() {
  const me = useMe();
  const options = useLeaderOptions();
  const [chosen, setChosen] = useState<number[] | null>(null);
  const ownId = me.data?.member_id ?? null;
  const ownIsLeader = ownId !== null && options.some((o) => o.value === ownId);
  const ids = chosen ?? (ownIsLeader ? [ownId] : []);
  return { ids, setIds: setChosen, options };
}

/** Today's date as an `<input type="date">` value, in local time. */
export function todayInputValue(now = new Date()) {
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())}`;
}

/**
 * Shared edit controls for the activities feature. The choice fields on
 * Group / Freizeit / ActivityCategory / LJPProposal (weekday, difficulty, tour
 * type/approach, LJP category/goal/reason) are fetched from the activities
 * `/enums` endpoint (`useActivityEnums`) rather than mirrored here. FK/M2M
 * options are fetched from the related list endpoints at the call site and
 * passed to {@link MultiSelect}.
 */

export interface Option {
  value: number;
  label: string;
}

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
  onSearch,
}: {
  options: Option[];
  /** The member list is still being fetched. */
  loading: boolean;
  excludeIds: (number | null)[];
  onAdd: (member: Option) => void;
  /** Searches the members on the server; `options` are the matches. */
  onSearch?: (q: string) => void;
}) {
  const taken = new Set(excludeIds);
  const available = options.filter((o) => !taken.has(o.value));
  const emptyText =
    available.length === 0 && options.length > 0
      ? onSearch
        ? "Alle Treffer sind bereits eingetragen."
        : "Alle Mitglieder sind bereits eingetragen."
      : "Keine Treffer.";

  return (
    <AddPicker
      label="Teilnehmende hinzufügen"
      options={available}
      onAdd={onAdd}
      loading={loading}
      emptyText={emptyText}
      onSearch={onSearch}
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
  /** The age on the excursion's first day; null for note lists. */
  age_at_excursion?: number | null;
  may_view_member?: boolean;
};

const MINOR_HINT = "Am ersten Tag der Ausfahrt unter 18: Einverständnis der Eltern nötig";

/** Under 18 on the excursion's first day: a signed consent of the parents is needed (#120). */
function isMinorOnExcursion(data: ParticipantData): boolean {
  return data.age_at_excursion != null && data.age_at_excursion < 18;
}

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
  refsFor,
  queryKey,
  listFn,
  createFn,
  invalidate,
  registerFlush,
  ageLabel = "Alter",
}: {
  title: string;
  editing: boolean;
  /**
   * The list the picker searches members for. Like the admin's inline it
   * offers every confirmed member, not only those the user may list.
   */
  refsFor: MemberRefsFor;
  queryKey: unknown[];
  listFn: () => Promise<ExcursionParticipantOut[]>;
  createFn: (body: ExcursionParticipantCreate) => Promise<unknown>;
  invalidate: unknown[][];
  registerFlush: (fn: () => Promise<void>) => void;
  /** Header of the age column; an excursion names the date the age is taken on. */
  ageLabel?: string;
}) {
  const listQuery = useApiQuery(queryKey, listFn);
  // Null until the picker first opens: no search before it is needed.
  const [search, setSearch] = useState<string | null>(null);
  const refsQuery = useMemberRefs(search ?? "", refsFor, { enabled: search !== null });
  const memberOptions: Option[] = useMemo(
    () => (refsQuery.data ?? []).map((m) => ({ value: m.id, label: m.name })),
    [refsQuery.data],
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
      age: r.age_at_excursion ?? r.age,
      birth_date: r.birth_date,
      age_at_excursion: r.age_at_excursion,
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
  // The age goes with the hidden birth date it is taken from.
  const birthShown = useHiddenFields().shown("member", "birth_date");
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
            loading={refsQuery.isLoading}
            excludeIds={rows.map((row) => row.data.member_id)}
            onAdd={(m) => addRow({ member_id: m.value, member_name: m.label, comments: "" })}
            onSearch={setSearch}
          />
        )}
        columns={[
          {
            header: "Teilnehmende",
            cell: (row) => (
              <>
                {
                  // No link while editing: leaving the page would drop the unsaved draft.
                  !editing && row.data.may_view_member && row.data.member_id !== null ? (
                    <Link to={`/kompass/members/${row.data.member_id}`}>{row.data.member_name}</Link>
                  ) : (
                    row.data.member_name || "—"
                  )
                }
                {/* Taken from the birth date, so hidden with it. */}
                {birthShown && isMinorOnExcursion(row.data) && (
                  <>
                    {" "}
                    <span title={MINOR_HINT}>
                      <Badge tone="warning">U18</Badge>
                    </span>
                  </>
                )}
              </>
            ),
          },
          ...(birthShown
            ? [
                {
                  header: "Alter / Geburtsdatum",
                  headerCell: (
                    <button
                      type="button"
                      className="th-sort"
                      onClick={toggleBirthColumn}
                      title={
                        birthColumn === "age" ? "Geburtsdatum anzeigen" : `${ageLabel} anzeigen`
                      }
                    >
                      {birthColumn === "age" ? ageLabel : "Geburtsdatum"}
                      <span className="sort-arrow" aria-hidden="true">
                        ⇄
                      </span>
                    </button>
                  ),
                  cell: (row: { data: ParticipantData }) =>
                    birthColumn === "age" ? (row.data.age ?? "—") : formatDate(row.data.birth_date),
                },
              ]
            : []),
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
