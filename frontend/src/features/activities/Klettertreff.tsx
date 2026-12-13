import { Fragment, useMemo, useState } from "react";
import { useNavigate, useParams, useSearchParams } from "react-router-dom";

import { ApiError, client, unwrap } from "../../api/http";
import { allows, usePermissions } from "../../api/me";
import { useApiMutation, useApiQuery } from "../../api/hooks";
import { useGroups, useMembers } from "../../api/queries";
import { ListToolbar, useListView, type ListViewConfig } from "../../components/list";
import {
  Button,
  DataTable,
  EditableDetail,
  Field,
  Modal,
  PageHeader,
  QueryBoundary,
  Select,
  Tabs,
  type DetailRow,
  useConfirmDialog,
  useRowSelection,
  useToast,
  formatDate,
} from "../../components/ui";
import { parseMemberSelection } from "../../components/memberSelection";
import { InlineTable } from "../../components/inline";
import { useFlushRegistry, useInlineDraft } from "../../components/inlineDraft";
import {
  MemberAddPicker,
  MultiSelect,
  todayInputValue,
  useLeaderOptions,
  useNewLeaders,
  type Option,
} from "./_controls";
import type { components } from "../../api/schema";

type KlettertreffBrief = components["schemas"]["KlettertreffBrief"];
type KlettertreffOut = components["schemas"]["KlettertreffOut"];
type KlettertreffOverviewOut = components["schemas"]["KlettertreffOverviewOut"];
type KlettertreffOverviewRow = components["schemas"]["KlettertreffOverviewRow"];
type KlettertreffCreate = components["schemas"]["KlettertreffCreate"];
type KlettertreffUpdate = components["schemas"]["KlettertreffUpdate"];
type KlettertreffAttendeeCreate = components["schemas"]["KlettertreffAttendeeCreate"];

const DATE_ONLY = /^(\d{4})-(\d{2})-(\d{2})$/;

// The API sends bare "YYYY-MM-DD" dates. `new Date("YYYY-MM-DD")` parses that
// as UTC midnight, which is the wrong calendar day once compared against a
// local clock west of UTC. Build the local midnight instead so the buckets
// below compare the same calendar day the user sees.
function parseLocalDate(value: string): Date {
  const match = DATE_ONLY.exec(value);
  if (!match) return new Date(value);
  const [, year, month, day] = match;
  return new Date(Number(year), Number(month) - 1, Number(day));
}

// Day index that only depends on the local Y/M/D, not on time-of-day or DST,
// so subtracting two of these gives an exact count of calendar days apart.
function dayNumber(date: Date): number {
  return Math.floor(Date.UTC(date.getFullYear(), date.getMonth(), date.getDate()) / 86_400_000);
}

/**
 * Standard Django date drill-down buckets, evaluated client-side. Exported for
 * its own unit test: an unknown bucket cannot come from the list filter, whose
 * options are fixed, so that fallback is only reachable directly.
 */
export function dateBucket(value: string | null | undefined, bucket: string): boolean {
  if (bucket === "none") return !value;
  if (!value) return false;
  const d = parseLocalDate(value);
  if (Number.isNaN(d.getTime())) return false;
  const now = new Date();
  const daysAgo = dayNumber(now) - dayNumber(d);
  if (bucket === "today") return daysAgo === 0;
  if (bucket === "7days") return daysAgo >= 0 && daysAgo <= 7;
  if (bucket === "month")
    return d.getFullYear() === now.getFullYear() && d.getMonth() === now.getMonth();
  if (bucket === "year") return d.getFullYear() === now.getFullYear();
  return true;
}

/* --- list ----------------------------------------------------------------
 * Admin KlettertreffAdmin: list_display (__str__, date, get_jugendleiter),
 * search_fields (date, location, topic), list_filter (date, group). Ordering
 * -date (API). */

export function KlettertreffList() {
  const { capable } = usePermissions();
  const navigate = useNavigate();
  const [creating, setCreating] = useState(false);
  // A group's "Klettertreff" on the start page arrives with `?new=1&group=<id>`:
  // the create form opens with that group (and today's date) filled in.
  const [searchParams, setSearchParams] = useSearchParams();
  const requested = searchParams.get("new") === "1";
  const presetGroup = Number(searchParams.get("group")) || null;
  const mayCreate = capable("create_klettertreff");
  const createOpen = mayCreate && (creating || requested);
  const closeCreate = () => {
    setCreating(false);
    if (requested) {
      const next = new URLSearchParams(searchParams);
      next.delete("new");
      next.delete("group");
      setSearchParams(next, { replace: true });
    }
  };
  const query = useApiQuery(["klettertreff"], () =>
    unwrap(client.GET("/api/members/klettertreff")),
  );
  const rows = query.data ?? [];

  const groupOptions = useMemo(() => {
    const names = new Set<string>();
    rows.forEach((k) => names.add(k.group.name));
    return [...names].sort().map((n) => ({ value: n, label: n }));
  }, [rows]);

  const config: ListViewConfig<KlettertreffBrief> = useMemo(
    () => ({
      search: (k) => [k.date, k.location, k.topic, k.group.name],
      filters: [
        {
          key: "group",
          label: "Gruppe",
          options: groupOptions,
          match: (k, v) => k.group.name === v,
        },
        {
          key: "date",
          label: "Datum",
          options: [
            { value: "today", label: "Heute" },
            { value: "7days", label: "Letzte 7 Tage" },
            { value: "month", label: "Dieser Monat" },
            { value: "year", label: "Dieses Jahr" },
            { value: "none", label: "Ohne Datum" },
          ],
          match: (k, v) => dateBucket(k.date, v),
        },
      ],
      sort: {
        group: (k) => k.group.name,
        date: (k) => k.date,
        location: (k) => k.location,
        topic: (k) => k.topic,
      },
      defaultSort: { key: "date", dir: "desc" },
    }),
    [groupOptions],
  );

  const view = useListView(rows, config);
  const selection = useRowSelection<number>();

  // The admin's "overview" action on the selected dates. Its member rows came
  // from the list's group filter, so the filtered group goes along.
  const openOverview = () => {
    const groupName = view.filterValues.group;
    const group = rows.find((k) => groupName && k.group.name === groupName)?.group;
    const ids = rows.filter((k) => selection.selected.has(k.id)).map((k) => k.id);
    navigate(
      `/kompass/klettertreff/overview?ids=${ids.join(",")}${group ? `&group=${group.id}` : ""}`,
    );
  };

  return (
    <div>
      <PageHeader
        breadcrumbs={[{ label: "Klettertreffs" }]}
        subtitle={`${view.rows.length} / ${view.total}`}
        actions={
          <>
            {selection.count > 0 && (
              <Button variant="ghost" onClick={openOverview}>
                Übersicht ({selection.count})
              </Button>
            )}
            {mayCreate && <Button onClick={() => setCreating(true)}>Neuer Klettertreff</Button>}
          </>
        }
      />
      {createOpen && (
        <Modal title="Neuer Klettertreff" onClose={closeCreate}>
          <KlettertreffCreateForm
            initialGroup={requested ? presetGroup : null}
            onDone={closeCreate}
          />
        </Modal>
      )}
      <ListToolbar view={view} />
      <QueryBoundary query={query} empty="Keine Klettertreff-Termine sichtbar.">
        {() => (
          <DataTable
            rows={view.rows}
            rowKey={(k) => k.id}
            onRowClick={(k) => navigate(`/kompass/klettertreff/${k.id}`)}
            sort={view.sort}
            onSort={view.toggleSort}
            selection={{
              selected: selection.selected,
              onToggle: (k) => selection.toggle(k as number),
              onToggleAll: (ks) => selection.toggleAll(ks as number[]),
            }}
            columns={[
              { header: "Gruppe", cell: (k) => k.group.name, sortKey: "group" },
              { header: "Datum", cell: (k) => formatDate(k.date), sortKey: "date" },
              { header: "Ort", cell: (k) => k.location || "—", sortKey: "location" },
              { header: "Thema", cell: (k) => k.topic || "—", sortKey: "topic" },
              {
                header: "Leiter*innen",
                cell: (k) => (k.jugendleiter.length ? k.jugendleiter.join(", ") : "—"),
              },
            ]}
          />
        )}
      </QueryBoundary>
    </div>
  );
}

/* --- overview -------------------------------------------------------------
 * Admin KlettertreffAdmin.overview (admin/klettertreff_overview.html): the
 * selected dates as columns, the youth leaders and the (group's) members as
 * rows, each cell marking whether they led / attended. */

function OverviewRows({
  title,
  rows,
  columns,
}: {
  title: string;
  rows: KlettertreffOverviewRow[];
  columns: KlettertreffBrief[];
}) {
  return (
    <>
      <tr>
        <th colSpan={columns.length + 1} scope="colgroup">
          {title}
        </th>
      </tr>
      {rows.map((row) => (
        <tr key={row.member.id}>
          <th scope="row">{row.member.name}</th>
          {columns.map((k) => {
            const present = row.klettertreff_ids.includes(k.id);
            return (
              <td
                key={k.id}
                className={present ? "kt-present" : "kt-absent"}
                aria-label={present ? "dabei" : "nicht dabei"}
              >
                {present ? "✓" : ""}
              </td>
            );
          })}
        </tr>
      ))}
    </>
  );
}

export function KlettertreffOverviewPage() {
  const [params] = useSearchParams();
  const ids = parseMemberSelection(params.get("ids"));
  const group = params.get("group");
  const groupId = group ? Number(group) : null;
  const query = useApiQuery(["klettertreff", "overview", ids, groupId], () =>
    unwrap(
      client.GET("/api/members/klettertreff/overview", {
        params: { query: { ids, group_id: groupId } },
      }),
    ),
  );

  return (
    <div>
      <PageHeader
        breadcrumbs={[{ label: "Klettertreffs", to: "/kompass/klettertreff" }, { label: "Übersicht" }]}
      />
      <QueryBoundary query={query}>
        {(overview: KlettertreffOverviewOut) => (
          <div className="table-wrap">
            <table className="data-table kt-overview">
              <thead>
                <tr>
                  <th scope="row">Datum</th>
                  {overview.klettertreffs.map((k) => (
                    <th key={k.id} scope="col">
                      {formatDate(k.date)}
                    </th>
                  ))}
                </tr>
                <tr>
                  <th scope="row">Ort</th>
                  {overview.klettertreffs.map((k) => (
                    <td key={k.id}>{k.location || "—"}</td>
                  ))}
                </tr>
              </thead>
              <tbody>
                <OverviewRows
                  title="Jugendleiter*innen"
                  rows={overview.youth_leaders}
                  columns={overview.klettertreffs}
                />
                <OverviewRows
                  title="Teilnehmende"
                  rows={overview.members}
                  columns={overview.klettertreffs}
                />
              </tbody>
            </table>
          </div>
        )}
      </QueryBoundary>
    </div>
  );
}

/* --- create -------------------------------------------------------------- */

function KlettertreffCreateForm({
  initialGroup = null,
  onDone,
}: {
  initialGroup?: number | null;
  onDone: () => void;
}) {
  const navigate = useNavigate();
  const toast = useToast();
  // `null` until the user picks a group: until then the preset applies.
  const [picked, setPicked] = useState<string | null>(null);
  // A Klettertreff is mostly entered on the day it takes place.
  const [date, setDate] = useState(() => todayInputValue());
  const [location, setLocation] = useState("");
  const [topic, setTopic] = useState("");
  const [fieldErrors, setFieldErrors] = useState<Record<string, string[]>>({});

  const groupsQuery = useGroups();
  const groupOptions = useMemo(
    () => (groupsQuery.data ?? []).map((g) => ({ value: g.id, label: g.name })),
    [groupsQuery.data],
  );
  // The preset comes from the URL: it counts only once the groups have loaded
  // and name it, so an unknown or foreign id is never submitted unseen.
  const presetValid =
    initialGroup !== null && (groupsQuery.data ?? []).some((g) => g.id === initialGroup);
  const groupId = picked ?? (presetValid ? String(initialGroup) : "");
  const leaders = useNewLeaders();

  const mutation = useApiMutation(
    (body: KlettertreffCreate) => unwrap(client.POST("/api/members/klettertreff", { body })),
    {
      invalidate: [["klettertreff"]],
      onSuccess: (created: KlettertreffOut) => {
        toast.success("Klettertreff angelegt.");
        onDone();
        navigate(`/kompass/klettertreff/${created.id}`);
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
        mutation.mutate({
          group_id: Number(groupId),
          date,
          location,
          topic,
          jugendleiter_ids: leaders.ids,
        });
      }}
    >
      <Field label="Gruppe">
        <Select
          value={groupId}
          onChange={(v) => setPicked(v)}
          options={groupOptions}
          placeholder="Gruppe wählen …"
        />
        {fieldErrors.group_id && (
          <div className="field-error">{fieldErrors.group_id.join(" ")}</div>
        )}
      </Field>
      <Field label="Datum">
        <input type="date" required value={date} onChange={(e) => setDate(e.target.value)} />
        {fieldErrors.date && <div className="field-error">{fieldErrors.date.join(" ")}</div>}
      </Field>
      <Field label="Ort">
        <input value={location} onChange={(e) => setLocation(e.target.value)} />
        {fieldErrors.location && (
          <div className="field-error">{fieldErrors.location.join(" ")}</div>
        )}
      </Field>
      <Field label="Thema">
        <input value={topic} onChange={(e) => setTopic(e.target.value)} />
        {fieldErrors.topic && <div className="field-error">{fieldErrors.topic.join(" ")}</div>}
      </Field>
      <Field group label="Leiter*innen">
        <MultiSelect
          options={leaders.options}
          selected={leaders.ids}
          onChange={leaders.setIds}
          placeholder="Leiter*in hinzufügen…"
        />
      </Field>
      <div className="row-actions">
        <Button type="submit" busy={mutation.isPending} disabled={groupId === "" || date === ""}>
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

export function KlettertreffDetailPage() {
  const { id } = useParams();
  const klettertreffId = Number(id);
  const query = useApiQuery(["klettertreff", klettertreffId], () =>
    unwrap(
      client.GET("/api/members/klettertreff/{klettertreff_id}", {
        params: { path: { klettertreff_id: klettertreffId } },
      }),
    ),
  );

  return (
    <QueryBoundary query={query}>
      {(kt: KlettertreffOut) => <KlettertreffDetailBody kt={kt} />}
    </QueryBoundary>
  );
}

function makeForm(kt: KlettertreffOut) {
  return {
    date: kt.date ?? "",
    location: kt.location ?? "",
    topic: kt.topic ?? "",
    group_id: String(kt.group.id),
    jugendleiter_ids: kt.jugendleiter.map((j) => j.id),
  };
}

function KlettertreffDetailBody({ kt }: { kt: KlettertreffOut }) {
  const navigate = useNavigate();
  const confirm = useConfirmDialog();
  const removeMutation = useApiMutation(
    () =>
      unwrap(
        client.DELETE("/api/members/klettertreff/{klettertreff_id}", {
          params: { path: { klettertreff_id: kt.id } },
        }),
      ),
    {
      invalidate: [["klettertreff"]],
      onSuccess: () => {
        toast.success("Klettertreff gelöscht.");
        navigate("/kompass/klettertreff");
      },
      onError: (e: Error) => toast.error(e.message),
    },
  );

  const toast = useToast();
  const [editing, setEditing] = useState(false);
  const [form, setForm] = useState(() => makeForm(kt));
  const [fieldErrors, setFieldErrors] = useState<Record<string, string[]>>({});

  const groupsQuery = useGroups({ enabled: editing });
  const groupOptions = useMemo(
    () => (groupsQuery.data ?? []).map((g) => ({ value: g.id, label: g.name })),
    [groupsQuery.data],
  );
  const leaderOptions = useLeaderOptions(kt.jugendleiter, editing);

  const { getRegistrar, runFlushes } = useFlushRegistry();
  const [saving, setSaving] = useState(false);

  const mutation = useApiMutation(
    (body: KlettertreffUpdate) =>
      unwrap(
        client.PATCH("/api/members/klettertreff/{klettertreff_id}", {
          params: { path: { klettertreff_id: kt.id } },
          body,
        }),
      ),
    { invalidate: [["klettertreff"], ["klettertreff", kt.id]] },
  );

  function startEditing() {
    setForm(makeForm(kt));
    setFieldErrors({});
    setEditing(true);
  }

  const rows: DetailRow[] = [
    {
      label: "Datum",
      field: "date",
      value: formatDate(kt.date),
      edit: (
        <input
          type="date"
          value={form.date}
          onChange={(e) => setForm({ ...form, date: e.target.value })}
        />
      ),
    },
    {
      label: "Ort",
      field: "location",
      value: kt.location || "—",
      edit: (
        <input
          value={form.location}
          onChange={(e) => setForm({ ...form, location: e.target.value })}
        />
      ),
    },
    {
      label: "Thema",
      field: "topic",
      value: kt.topic || "—",
      edit: (
        <input value={form.topic} onChange={(e) => setForm({ ...form, topic: e.target.value })} />
      ),
    },
    {
      label: "Gruppe",
      field: "group",
      value: kt.group.name,
      edit: (
        <Select
          value={form.group_id}
          onChange={(v) => setForm({ ...form, group_id: v })}
          options={groupOptions}
        />
      ),
    },
    {
      label: "Leiter*innen",
      field: "jugendleiter",
      value: kt.jugendleiter.length ? kt.jugendleiter.map((j) => j.name).join(", ") : "—",
      edit: (
        <MultiSelect
          options={leaderOptions}
          selected={form.jugendleiter_ids}
          onChange={(ids) => setForm({ ...form, jugendleiter_ids: ids })}
          searchable
        />
      ),
    },
  ];

  return (
    <form
      onSubmit={async (e) => {
        e.preventDefault();
        setFieldErrors({});
        setSaving(true);
        try {
          await mutation.mutateAsync({
            date: form.date || null,
            location: form.location,
            topic: form.topic,
            group_id: Number(form.group_id),
            jugendleiter_ids: form.jugendleiter_ids,
          });
          await runFlushes();
          toast.success("Gespeichert.");
          setEditing(false);
        } catch (err) {
          if (err instanceof ApiError) setFieldErrors(err.fieldErrors);
          toast.error(err instanceof Error ? err.message : "Speichern fehlgeschlagen.");
        } finally {
          setSaving(false);
        }
      }}
    >
      <PageHeader
        breadcrumbs={[
          { label: "Klettertreffs", to: "/kompass/klettertreff" },
          { label: kt.topic || kt.group.name },
        ]}
        actions={
          editing ? (
            <Fragment key="edit">
              <Button type="button" variant="ghost" onClick={() => setEditing(false)}>
                Abbrechen
              </Button>
              <Button type="submit" busy={saving}>
                Speichern
              </Button>
            </Fragment>
          ) : (
            <Fragment key="view">
              <Button type="button" variant="ghost" onClick={() => history.back()}>
                Zurück
              </Button>
              {allows(kt, "delete") && (
                <Button
                  type="button"
                  variant="danger"
                  busy={removeMutation.isPending}
                  onClick={async () => {
                    if (
                      await confirm({
                        message: `„${kt.topic || kt.group.name}“ wirklich löschen?`,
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
              {allows(kt, "change") && (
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
            content: <EditableDetail rows={rows} editing={editing} errors={fieldErrors} />,
          },
          {
            id: "teilnehmer",
            label: "Teilnehmer*innen",
            content: (
              <KlettertreffAttendeesInline
                kt={kt}
                editing={editing}
                registerFlush={getRegistrar("attendees")}
              />
            ),
          },
        ]}
      />
    </form>
  );
}

/**
 * Klettertreff attendee inline (Django `KlettertreffAttendeeInline`). Links
 * members to the meeting; add + remove only (the model carries no per-row
 * fields beyond the member link).
 */
type AttendeeData = { member_id: number | null; member_name: string };

function KlettertreffAttendeesInline({
  kt,
  editing,
  registerFlush,
}: {
  kt: KlettertreffOut;
  editing: boolean;
  registerFlush: (fn: () => Promise<void>) => void;
}) {
  const klettertreffId = kt.id;
  const membersQuery = useMembers({ enabled: editing });
  const memberOptions: Option[] = useMemo(
    () => (membersQuery.data ?? []).map((m) => ({ value: m.id, label: m.name })),
    [membersQuery.data],
  );

  const invalidate = [["klettertreff", klettertreffId]];
  const createM = useApiMutation(
    (body: KlettertreffAttendeeCreate) =>
      unwrap(
        client.POST("/api/members/klettertreff/{klettertreff_id}/attendees", {
          params: { path: { klettertreff_id: klettertreffId } },
          body,
        }),
      ),
    { invalidate },
  );
  const removeM = useApiMutation(
    (id: number) =>
      unwrap(
        client.DELETE("/api/members/attendees/{attendee_id}", {
          params: { path: { attendee_id: id } },
        }),
      ),
    { invalidate },
  );

  // The detail carries the attendee rows with their own ids, which removal
  // needs, so neither viewing nor editing requests the attendees separately.
  const serverRows = kt.attendees.map((a) => ({
    id: a.id,
    data: { member_id: a.member.id, member_name: a.member.name } as AttendeeData,
  }));
  const { rows, removeRow, addRow } = useInlineDraft<AttendeeData>({
    serverRows,
    editing,
    // Attendees carry no editable fields, so only create/delete run.
    create: (d) => createM.mutateAsync({ member_id: d.member_id ?? 0 }),
    update: () => Promise.resolve(),
    remove: (id) => removeM.mutateAsync(id),
    registerFlush,
  });
  return (
    <InlineTable
      title="Teilnehmer*innen"
      rows={rows}
      rowKey={(row) => row.key}
      editing={editing}
      onDelete={(row) => removeRow(row)}
      renderAdd={() => (
        <MemberAddPicker
          options={memberOptions}
          loading={membersQuery.isLoading}
          excludeIds={rows.map((row) => row.data.member_id)}
          onAdd={(m) => addRow({ member_id: m.value, member_name: m.label })}
        />
      )}
      columns={[{ header: "Teilnehmende", cell: (row) => row.data.member_name || "—" }]}
    />
  );
}
