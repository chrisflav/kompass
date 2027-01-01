import { Fragment, useMemo, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";

import { ApiError, client, unwrap } from "../../api/http";
import { allows, useHiddenFields, usePermissions } from "../../api/me";
import { useApiMutation, useApiQuery } from "../../api/hooks";
import { queryKeys, useEmailAddresses, useGroups, useMembers } from "../../api/queries";
import { ListToolbar, useListView, type ListViewConfig } from "../../components/list";
import {
  Badge,
  Button,
  DataTable,
  DownloadButton,
  EditableDetail,
  Field,
  Modal,
  PageHeader,
  QueryBoundary,
  Select,
  Tabs,
  type DetailRow,
  useConfirmDialog,
  useToast,
} from "../../components/ui";
import { InlineTable } from "../../components/inline";
import { Timetable } from "../../components/Timetable";
import { useFlushRegistry, useInlineDraft, type DraftRow } from "../../components/inlineDraft";
import { ChoiceSelect, MultiSelect, useLeaderOptions, type Option } from "./_controls";
import { selectOptions, useActivityEnums, type ActivityEnums } from "../../api/activityEnums";
import type { components } from "../../api/schema";

type GroupOut = components["schemas"]["GroupOut"];
type GroupCreate = components["schemas"]["GroupCreate"];
type GroupUpdate = components["schemas"]["GroupUpdate"];
type RegistrationPasswordCreate = components["schemas"]["RegistrationPasswordCreate"];
type PermissionGroupUpdate = components["schemas"]["PermissionGroupUpdate"];

/* --- list ----------------------------------------------------------------
 * Admin GroupAdmin: list_display (name, year_from, year_to), search_fields
 * (name), ordering (name). The SPA list is richer (weekday/time/age/website);
 * we add the name search + sortable name and default to name ascending. */

export function GroupsList() {
  const { can, capable } = usePermissions();
  const navigate = useNavigate();
  const hidden = useHiddenFields();
  const [creating, setCreating] = useState(false);
  const query = useGroups();
  const rows = query.data ?? [];
  const websiteShown = hidden.shown("group", "show_website");

  const config: ListViewConfig<GroupOut> = useMemo(
    () => ({
      search: (g) => [g.name],
      filters: websiteShown
        ? [
            {
              key: "website",
              label: "Webseite",
              options: [
                { value: "yes", label: "Ja" },
                { value: "no", label: "Nein" },
              ],
              match: (g: GroupOut, v: string) => (v === "yes") === Boolean(g.show_website),
            },
          ]
        : [],
      sort: { name: (g) => g.name, year_from: (g) => g.year_from, year_to: (g) => g.year_to },
      defaultSort: { key: "name", dir: "asc" },
    }),
    [websiteShown],
  );

  const view = useListView(rows, config);

  return (
    <div>
      <PageHeader
        breadcrumbs={[{ label: "Gruppen" }]}
        subtitle={`${view.rows.length} / ${view.total}`}
        actions={
          <div className="row-actions">
            {capable("create_group") && (
              <Button onClick={() => setCreating(true)}>Neue Gruppe</Button>
            )}
            {can("members.view_group") && (
              <DownloadButton
                path="/api/members/documents/groups/overview"
                method="POST"
                filename="Gruppenuebersicht.xlsx"
              >
                Übersicht (xlsx)
              </DownloadButton>
            )}
            {can("members.view_group") && (
              <DownloadButton
                path="/api/members/documents/groups/checklist"
                method="POST"
                filename="Gruppen-Checkliste.pdf"
              >
                Checkliste (pdf)
              </DownloadButton>
            )}
          </div>
        }
      />
      {creating && (
        <Modal title="Neue Gruppe" onClose={() => setCreating(false)}>
          <GroupCreateForm onDone={() => setCreating(false)} />
        </Modal>
      )}
      <ListToolbar view={view} />
      <QueryBoundary query={query} empty="Keine Gruppen sichtbar.">
        {() => (
          <Tabs
            tabs={[
              {
                id: "liste",
                label: "Liste",
                content: (
                  <DataTable
                    rows={view.rows}
                    rowKey={(g) => g.id}
                    onRowClick={(g) => navigate(`/kompass/groups/${g.id}/members`)}
                    sort={view.sort}
                    onSort={view.toggleSort}
                    columns={[
                      { header: "Name", cell: (g) => g.name, sortKey: "name" },
                      ...hidden.when("group", "weekday", {
                        header: "Wochentag",
                        cell: (g: GroupOut) => g.weekday_display || "—",
                      }),
                      // The time shows both halves, so it goes with either.
                      ...hidden.when(
                        "group",
                        hidden.shown("group", "start_time") ? "end_time" : "start_time",
                        { header: "Zeit", cell: (g: GroupOut) => g.time_info || "—" },
                      ),
                      ...hidden.when(
                        "group",
                        hidden.shown("group", "year_from") ? "year_to" : "year_from",
                        {
                          header: "Jahrgänge",
                          cell: (g: GroupOut) => g.age_info || "—",
                        },
                      ),
                      ...hidden.when("group", "year_from", {
                        header: "Ab Jahrgang",
                        cell: (g: GroupOut) => g.year_from,
                        sortKey: "year_from",
                      }),
                      ...hidden.when("group", "year_to", {
                        header: "Bis Jahrgang",
                        cell: (g: GroupOut) => g.year_to,
                        sortKey: "year_to",
                      }),
                      ...hidden.when("group", "show_website", {
                        header: "Webseite",
                        cell: (g: GroupOut) =>
                          g.show_website ? <Badge tone="success">Ja</Badge> : <Badge>Nein</Badge>,
                      }),
                    ]}
                  />
                ),
              },
              {
                // Every group the list shows (search and filter apply), not
                // only the ones on the website.
                id: "stundenplan",
                label: "Stundenplan",
                content: (
                  <Timetable
                    empty="Keine dieser Gruppen hat einen Wochentag."
                    entries={view.rows.flatMap((g) =>
                      g.weekday == null
                        ? []
                        : [
                            {
                              id: g.id,
                              name: g.name,
                              weekday: g.weekday,
                              start: g.start_time ?? null,
                              end: g.end_time ?? null,
                              detail: g.age_info,
                              to: `/kompass/groups/${g.id}/members`,
                            },
                          ],
                    )}
                  />
                ),
              },
            ]}
          />
        )}
      </QueryBoundary>
    </div>
  );
}

/* --- create -------------------------------------------------------------- */

function GroupCreateForm({ onDone }: { onDone: () => void }) {
  const navigate = useNavigate();
  const toast = useToast();
  const hidden = useHiddenFields();
  const { shown } = hidden;
  // A hidden year is left to the model's default.
  const showYearFrom = shown("group", "year_from");
  const showYearTo = shown("group", "year_to");
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [yearFrom, setYearFrom] = useState("");
  const [yearTo, setYearTo] = useState("");
  const [fieldErrors, setFieldErrors] = useState<Record<string, string[]>>({});

  const mutation = useApiMutation(
    (body: GroupCreate) => unwrap(client.POST("/api/members/groups", { body })),
    {
      invalidate: [["groups"]],
      onSuccess: (created: GroupOut) => {
        toast.success("Gruppe angelegt.");
        onDone();
        navigate(`/kompass/groups/${created.id}`);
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
        mutation.mutate(
          hidden.omit<GroupCreate>(
            {
              name,
              description: description || null,
              year_from: Number(yearFrom),
              year_to: Number(yearTo),
              leiter_ids: [],
            },
            "group",
          ),
        );
      }}
    >
      <Field label="Name *">
        <input value={name} onChange={(e) => setName(e.target.value)} required />
        {fieldErrors.name && <div className="field-error">{fieldErrors.name.join(" ")}</div>}
      </Field>
      {shown("group", "description") && (
        <Field label="Beschreibung">
          <textarea value={description} onChange={(e) => setDescription(e.target.value)} />
          {fieldErrors.description && (
            <div className="field-error">{fieldErrors.description.join(" ")}</div>
          )}
        </Field>
      )}
      {showYearFrom && (
        <Field label="Ab Jahrgang *" hint="Frühester Jahrgang, der zu dieser Gruppe gehört.">
          <input
            type="number"
            value={yearFrom}
            onChange={(e) => setYearFrom(e.target.value)}
            required
          />
          {fieldErrors.year_from && (
            <div className="field-error">{fieldErrors.year_from.join(" ")}</div>
          )}
        </Field>
      )}
      {showYearTo && (
        <Field label="Bis Jahrgang *" hint="Spätester Jahrgang, der zu dieser Gruppe gehört.">
          <input
            type="number"
            value={yearTo}
            onChange={(e) => setYearTo(e.target.value)}
            required
          />
          {fieldErrors.year_to && (
            <div className="field-error">{fieldErrors.year_to.join(" ")}</div>
          )}
        </Field>
      )}
      <div className="row-actions">
        <Button
          type="submit"
          busy={mutation.isPending}
          disabled={
            !name.trim() || (showYearFrom && yearFrom === "") || (showYearTo && yearTo === "")
          }
        >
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

export function GroupDetailPage() {
  const { id } = useParams();
  const groupId = Number(id);
  const query = useApiQuery(["groups", groupId], () =>
    unwrap(
      client.GET("/api/members/groups/{group_id}", { params: { path: { group_id: groupId } } }),
    ),
  );

  // Edit mode turns the weekday field into a select built from the enums
  // endpoint, so it's part of the page's load rather than a second wait once
  // "Bearbeiten" is pressed.
  const enumsQuery = useActivityEnums();
  const loaded =
    query.data && enumsQuery.data ? { group: query.data, enums: enumsQuery.data } : undefined;

  return (
    <QueryBoundary
      query={{
        data: loaded,
        isLoading: query.isLoading || enumsQuery.isLoading,
        error: query.error ?? enumsQuery.error,
      }}
    >
      {({ group, enums }) => <GroupDetailBody group={group} enums={enums} />}
    </QueryBoundary>
  );
}

function makeForm(group: GroupOut) {
  return {
    name: group.name,
    description: group.description ?? "",
    show_website: group.show_website,
    year_from: String(group.year_from),
    year_to: String(group.year_to),
    weekday: group.weekday === null || group.weekday === undefined ? "" : String(group.weekday),
    start_time: group.start_time ?? "",
    end_time: group.end_time ?? "",
    show_website_year: group.show_website_year,
    show_website_weekday: group.show_website_weekday,
    show_website_time: group.show_website_time,
    show_website_contact_email: group.show_website_contact_email,
    show_website_registration: group.show_website_registration,
    contact_email_id:
      group.contact_email === null || group.contact_email === undefined
        ? ""
        : String(group.contact_email),
    leiter_ids: group.leiters.map((l) => l.id),
  };
}

function GroupDetailBody({ group, enums }: { group: GroupOut; enums: ActivityEnums }) {
  const navigate = useNavigate();
  const confirm = useConfirmDialog();
  const { canAny } = usePermissions();
  const hidden = useHiddenFields();
  const removeMutation = useApiMutation(
    () =>
      unwrap(
        client.DELETE("/api/members/groups/{group_id}", {
          params: { path: { group_id: group.id } },
        }),
      ),
    {
      invalidate: [["groups"]],
      markStale: [queryKeys.members(), queryKeys.excursions()],
      onSuccess: () => {
        toast.success("Gruppe gelöscht.");
        navigate("/kompass/groups");
      },
      onError: (e: Error) => toast.error(e.message),
    },
  );

  const toast = useToast();
  const [editing, setEditing] = useState(false);
  const [form, setForm] = useState(() => makeForm(group));
  const [fieldErrors, setFieldErrors] = useState<Record<string, string[]>>({});

  // Options for the editable relations. `leiters` are youth leaders only, as
  // in the admin form and the API.
  const leaderOptions = useLeaderOptions(group.leiters, editing);
  const emailsQuery = useEmailAddresses({ enabled: editing });
  const emailOptions = useMemo(
    () => (emailsQuery.data ?? []).map((e) => ({ value: e.id, label: `${e.name} <${e.email}>` })),
    [emailsQuery.data],
  );

  const { getRegistrar, runFlushes } = useFlushRegistry();
  const [saving, setSaving] = useState(false);

  const mutation = useApiMutation(
    (body: GroupUpdate) =>
      unwrap(
        client.PATCH("/api/members/groups/{group_id}", {
          params: { path: { group_id: group.id } },
          body,
        }),
      ),
    // Group names also show in the members list (column + filter) and the
    // excursions list (filter), so a rename marks those stale too.
    {
      invalidate: [["groups"], ["groups", group.id]],
      markStale: [queryKeys.members(), queryKeys.excursions()],
    },
  );

  function startEditing() {
    setForm(makeForm(group));
    setFieldErrors({});
    setEditing(true);
  }

  const bool = (v: boolean) => (v ? <Badge tone="success">Ja</Badge> : <Badge>Nein</Badge>);
  const checkbox = (key: keyof typeof form) => (
    <input
      type="checkbox"
      checked={Boolean(form[key])}
      onChange={(e) => setForm({ ...form, [key]: e.target.checked })}
    />
  );

  const rows: DetailRow[] = [
    {
      label: "Name",
      field: "name",
      value: group.name,
      edit: (
        <input value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} />
      ),
    },
    {
      label: "Beschreibung",
      field: "description",
      value: group.description || "—",
      edit: (
        <textarea
          value={form.description}
          onChange={(e) => setForm({ ...form, description: e.target.value })}
        />
      ),
    },
    {
      label: "Leiter*innen",
      field: "leiters",
      value: group.leiters.length ? group.leiters.map((l) => l.name).join(", ") : "—",
      edit: (
        <MultiSelect
          options={leaderOptions}
          selected={form.leiter_ids}
          onChange={(ids) => setForm({ ...form, leiter_ids: ids })}
          searchable
        />
      ),
    },
    {
      label: "Auf der Webseite",
      field: "show_website",
      value: bool(group.show_website),
      edit: checkbox("show_website"),
    },
    {
      label: "Ab Jahrgang",
      field: "year_from",
      value: group.year_from,
      edit: (
        <input
          type="number"
          value={form.year_from}
          onChange={(e) => setForm({ ...form, year_from: e.target.value })}
        />
      ),
    },
    {
      label: "Bis Jahrgang",
      field: "year_to",
      value: group.year_to,
      edit: (
        <input
          type="number"
          value={form.year_to}
          onChange={(e) => setForm({ ...form, year_to: e.target.value })}
        />
      ),
    },
    { label: "Jahrgänge (berechnet)", value: group.age_info || "—" },
    {
      label: "Jahrgänge auf Webseite",
      field: "show_website_year",
      value: bool(group.show_website_year),
      edit: checkbox("show_website_year"),
    },
    {
      label: "Kontakt-E-Mail",
      field: "contact_email",
      value: group.contact_email_display || "—",
      edit: (
        <Select
          value={form.contact_email_id}
          onChange={(v) => setForm({ ...form, contact_email_id: v })}
          options={emailOptions}
          placeholder="—"
          allowEmpty
          emptyLabel="—"
        />
      ),
    },
    {
      label: "Kontakt-E-Mail auf Webseite",
      field: "show_website_contact_email",
      value: bool(group.show_website_contact_email),
      edit: checkbox("show_website_contact_email"),
    },
    {
      label: "Wochentag",
      field: "weekday",
      value: group.weekday_display || "—",
      edit: (
        <ChoiceSelect
          value={form.weekday}
          onChange={(v) => setForm({ ...form, weekday: v })}
          options={selectOptions<number>(enums, "weekday")}
          allowEmpty
        />
      ),
    },
    {
      label: "Wochentag auf Webseite",
      field: "show_website_weekday",
      value: bool(group.show_website_weekday),
      edit: checkbox("show_website_weekday"),
    },
    // One row for the pair, with an input for each shown half: keyed on one
    // of them, hiding that one would take the other's input with it, and
    // hiding the other would leave an input whose edit the save drops.
    ...(hidden.shown("group", "start_time") || hidden.shown("group", "end_time")
      ? [
          {
            label: "Zeit",
            value:
              hidden.shown("group", "start_time") && hidden.shown("group", "end_time")
                ? group.time_info || "—"
                : (hidden.shown("group", "start_time") ? group.start_time : group.end_time)?.slice(
                    0,
                    5,
                  ) || "—",
            edit: (
              <div className="stack">
                {hidden.when(
                  "group",
                  "start_time",
                  <input
                    key="start"
                    type="time"
                    aria-label="Beginn"
                    value={form.start_time}
                    onChange={(e) => setForm({ ...form, start_time: e.target.value })}
                  />,
                )}
                {hidden.when(
                  "group",
                  "end_time",
                  <input
                    key="end"
                    type="time"
                    aria-label="Ende"
                    value={form.end_time}
                    onChange={(e) => setForm({ ...form, end_time: e.target.value })}
                  />,
                )}
              </div>
            ),
          },
        ]
      : []),
    {
      label: "Zeit auf Webseite",
      field: "show_website_time",
      value: bool(group.show_website_time),
      edit: checkbox("show_website_time"),
    },
    {
      label: "Anmeldelink auf Webseite",
      field: "show_website_registration",
      value: bool(group.show_website_registration),
      edit: checkbox("show_website_registration"),
    },
  ];

  return (
    <form
      onSubmit={async (e) => {
        e.preventDefault();
        setFieldErrors({});
        setSaving(true);
        try {
          await mutation.mutateAsync(
            hidden.omit<GroupUpdate>(
              {
                name: form.name,
                description: form.description,
                show_website: form.show_website,
                year_from: Number(form.year_from),
                year_to: Number(form.year_to),
                weekday: form.weekday === "" ? null : Number(form.weekday),
                start_time: form.start_time || null,
                end_time: form.end_time || null,
                show_website_year: form.show_website_year,
                show_website_weekday: form.show_website_weekday,
                show_website_time: form.show_website_time,
                show_website_contact_email: form.show_website_contact_email,
                show_website_registration: form.show_website_registration,
                contact_email_id:
                  form.contact_email_id === "" ? null : Number(form.contact_email_id),
                leiter_ids: form.leiter_ids,
              },
              "group",
            ),
          );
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
        breadcrumbs={[{ label: "Gruppen", to: "/kompass/groups" }, { label: group.name }]}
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
              {allows(group, "delete") && (
                <Button
                  type="button"
                  variant="danger"
                  busy={removeMutation.isPending}
                  onClick={async () => {
                    if (
                      await confirm({
                        message: `„${group.name}“ wirklich löschen?`,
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
              {allows(group, "change") && (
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
              <EditableDetail
                rows={hidden.rows(rows, "group")}
                editing={editing}
                errors={fieldErrors}
              />
            ),
          },
          {
            id: "passwoerter",
            label: "Registrierungspasswörter",
            content: (
              <RegistrationPasswordsInline
                groupId={group.id}
                editing={editing}
                registerFlush={getRegistrar("passwords")}
              />
            ),
          },
          // Like the admin, the ACL needs the PermissionGroup model permissions
          // on top of being able to change the group.
          ...(allows(group, "change") &&
          canAny("members.view_permissiongroup", "members.change_permissiongroup")
            ? [
                {
                  id: "berechtigungen",
                  label: "Gruppenberechtigungen",
                  content: (
                    <PermissionGroupsInline
                      groupId={group.id}
                      editing={editing}
                      registerFlush={getRegistrar("permissions")}
                    />
                  ),
                },
              ]
            : []),
        ]}
      />
    </form>
  );
}

/**
 * Registration-password inline (Django `RegistrationPasswordInline`). A group
 * may have several passwords; supports add, per-row password edit and delete.
 */
type PasswordData = { password: string };

function RegistrationPasswordsInline({
  groupId,
  editing,
  registerFlush,
}: {
  groupId: number;
  editing: boolean;
  registerFlush: (fn: () => Promise<void>) => void;
}) {
  const invalidate = [["groups", groupId, "registration-passwords"]];
  const listQuery = useApiQuery(["groups", groupId, "registration-passwords"], () =>
    unwrap(
      client.GET("/api/members/groups/{group_id}/registration-passwords", {
        params: { path: { group_id: groupId } },
      }),
    ),
  );
  const createM = useApiMutation(
    (body: RegistrationPasswordCreate) =>
      unwrap(
        client.POST("/api/members/groups/{group_id}/registration-passwords", {
          params: { path: { group_id: groupId } },
          body,
        }),
      ),
    { invalidate },
  );
  const removeM = useApiMutation(
    (id: number) =>
      unwrap(
        client.DELETE("/api/members/registration-passwords/{password_id}", {
          params: { path: { password_id: id } },
        }),
      ),
    { invalidate },
  );
  const patchM = useApiMutation(
    (vars: { id: number; password: string }) =>
      unwrap(
        client.PATCH("/api/members/registration-passwords/{password_id}", {
          params: { path: { password_id: vars.id } },
          body: { password: vars.password },
        }),
      ),
    { invalidate },
  );

  const serverRows = (listQuery.data ?? []).map((r) => ({
    id: r.id,
    data: { password: r.password ?? "" } as PasswordData,
  }));
  const { rows, setRow, removeRow, addRow } = useInlineDraft<PasswordData>({
    serverRows,
    editing,
    create: (d) => createM.mutateAsync({ password: d.password }),
    update: (id, d) => patchM.mutateAsync({ id, password: d.password }),
    remove: (id) => removeM.mutateAsync(id),
    registerFlush,
  });
  const [adding, setAdding] = useState<PasswordData | null>(null);

  return (
    <>
      <InlineTable
        title="Registrierungspasswörter"
        rows={rows}
        rowKey={(row) => row.key}
        editing={editing}
        onDelete={(row) => removeRow(row)}
        onAdd={() => setAdding({ password: "" })}
        addLabel="Passwort"
        columns={[
          {
            header: "Passwort",
            cell: (row) =>
              editing ? (
                <input
                  value={row.data.password}
                  onChange={(e) => setRow(row, { password: e.target.value })}
                />
              ) : (
                row.data.password || "—"
              ),
          },
        ]}
      />
      {adding && (
        <Modal title="Registrierungspasswort hinzufügen" onClose={() => setAdding(null)} size="sm">
          <div className="stack">
            <Field label="Passwort">
              <input
                value={adding.password}
                onChange={(e) => setAdding({ password: e.target.value })}
              />
            </Field>
            <div className="row-actions">
              <Button
                type="button"
                disabled={adding.password.trim() === ""}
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
    </>
  );
}

type PermGroupData = {
  list_member_ids: number[];
  view_member_ids: number[];
  change_member_ids: number[];
  delete_member_ids: number[];
  list_group_ids: number[];
  view_group_ids: number[];
  change_group_ids: number[];
  delete_group_ids: number[];
};

const emptyPermGroup: PermGroupData = {
  list_member_ids: [],
  view_member_ids: [],
  change_member_ids: [],
  delete_member_ids: [],
  list_group_ids: [],
  view_group_ids: [],
  change_group_ids: [],
  delete_group_ids: [],
};

/**
 * The 8 ACL relations of a `PermissionGroup`, keyed by the API field name. The
 * lists can no longer name single members (the API refuses them): the member
 * fields are only shown, for a row an older version stored.
 */
const PERM_MEMBER_FIELDS: { field: keyof PermGroupData; label: string }[] = [
  { field: "list_member_ids", label: "Darf folgende Teilnehmer*innen listen" },
  { field: "view_member_ids", label: "Darf folgende Teilnehmer*innen anzeigen" },
  { field: "change_member_ids", label: "Darf folgende Teilnehmer*innen ändern" },
  { field: "delete_member_ids", label: "Darf folgende Teilnehmer*innen löschen" },
];
const PERM_GROUP_FIELDS: { field: keyof PermGroupData; label: string }[] = [
  { field: "list_group_ids", label: "Darf Teilnehmer*innen folgender Gruppen listen" },
  { field: "view_group_ids", label: "Darf Teilnehmer*innen folgender Gruppen anzeigen" },
  { field: "change_group_ids", label: "Darf Teilnehmer*innen folgender Gruppen ändern" },
  { field: "delete_group_ids", label: "Darf Teilnehmer*innen folgender Gruppen löschen" },
];

/**
 * Group-permissions inline (Django `PermissionOnGroupInline`). SENSITIVE: each
 * `PermissionGroup` grants ACL access (list/view/change/delete) over this
 * group's members to selected members and to members of selected groups.
 * `group` is a one-to-one relation, so there is at most one row; the target
 * selects are edited in place and everything is applied on the main Save.
 */
function PermissionGroupsInline({
  groupId,
  editing,
  registerFlush,
}: {
  groupId: number;
  editing: boolean;
  registerFlush: (fn: () => Promise<void>) => void;
}) {
  const invalidate = [["groups", groupId, "permission-groups"]];
  const { can } = usePermissions();
  const canAdd = can("members.add_permissiongroup");
  const canChange = can("members.change_permissiongroup");
  const canDelete = can("members.delete_permissiongroup");
  // A changed grant changes which members (and their excursions) people see.
  const markStale = [queryKeys.members(), queryKeys.excursions()];
  const listQuery = useApiQuery(["groups", groupId, "permission-groups"], () =>
    unwrap(
      client.GET("/api/members/groups/{group_id}/permission-groups", {
        params: { path: { group_id: groupId } },
      }),
    ),
  );
  // The groups back the editable selects and resolve the read-only summary
  // names, so they are only fetched while editing or when a stored row names a
  // group. The members only name those of a row an older version stored.
  const stored = listQuery.data ?? [];
  const namesMembers = stored.some((r) => PERM_MEMBER_FIELDS.some((f) => r[f.field]?.length));
  const namesGroups = stored.some((r) => PERM_GROUP_FIELDS.some((f) => r[f.field]?.length));
  const membersQuery = useMembers({ enabled: namesMembers });
  const groupsQuery = useGroups({ enabled: editing || namesGroups });
  const memberOptions: Option[] = useMemo(
    () => (membersQuery.data ?? []).map((m) => ({ value: m.id, label: m.name })),
    [membersQuery.data],
  );
  const groupOptions: Option[] = useMemo(
    () => (groupsQuery.data ?? []).map((g) => ({ value: g.id, label: g.name })),
    [groupsQuery.data],
  );
  const memberNames = useMemo(
    () => new Map(memberOptions.map((o) => [o.value, o.label])),
    [memberOptions],
  );
  const groupNames = useMemo(
    () => new Map(groupOptions.map((o) => [o.value, o.label])),
    [groupOptions],
  );

  const createM = useApiMutation(
    (body: PermissionGroupUpdate) =>
      unwrap(
        client.POST("/api/members/groups/{group_id}/permission-groups", {
          params: { path: { group_id: groupId } },
          body,
        }),
      ),
    { invalidate, markStale },
  );
  const removeM = useApiMutation(
    (id: number) =>
      unwrap(
        client.DELETE("/api/members/permission-groups/{permission_group_id}", {
          params: { path: { permission_group_id: id } },
        }),
      ),
    { invalidate, markStale },
  );
  const patchM = useApiMutation(
    (vars: { id: number; body: PermissionGroupUpdate }) =>
      unwrap(
        client.PATCH("/api/members/permission-groups/{permission_group_id}", {
          params: { path: { permission_group_id: vars.id } },
          body: vars.body,
        }),
      ),
    { invalidate, markStale },
  );

  const serverRows = (listQuery.data ?? []).map((r) => ({
    id: r.id,
    data: {
      list_member_ids: r.list_member_ids ?? [],
      view_member_ids: r.view_member_ids ?? [],
      change_member_ids: r.change_member_ids ?? [],
      delete_member_ids: r.delete_member_ids ?? [],
      list_group_ids: r.list_group_ids ?? [],
      view_group_ids: r.view_group_ids ?? [],
      change_group_ids: r.change_group_ids ?? [],
      delete_group_ids: r.delete_group_ids ?? [],
    } as PermGroupData,
  }));

  const { rows, setRow, removeRow, addRow } = useInlineDraft<PermGroupData>({
    serverRows,
    editing,
    create: (d) => createM.mutateAsync(d as PermissionGroupUpdate),
    update: (id, d) => patchM.mutateAsync({ id, body: d as PermissionGroupUpdate }),
    remove: (id) => removeM.mutateAsync(id),
    registerFlush,
  });

  const namesFor = (ids: number[], map: Map<number, string>) =>
    ids.length ? ids.map((id) => map.get(id) ?? `#${id}`).join(", ") : "—";

  const editSelect = (
    row: DraftRow<PermGroupData>,
    field: keyof PermGroupData,
    label: string,
    options: Option[],
  ) => (
    <div className="stack" key={field}>
      <span className="small">{label}</span>
      <MultiSelect
        options={options}
        selected={row.data[field]}
        onChange={(ids) => setRow(row, { ...row.data, [field]: ids } as PermGroupData)}
        searchable
      />
    </div>
  );

  const summary = (row: DraftRow<PermGroupData>) => (
    <dl className="detail-list">
      {[
        ...PERM_MEMBER_FIELDS.map((f) => ({ ...f, map: memberNames })),
        ...PERM_GROUP_FIELDS.map((f) => ({ ...f, map: groupNames })),
      ]
        .filter((f) => row.data[f.field].length > 0)
        .map((f) => (
          <div key={f.field}>
            <dt>{f.label}</dt>
            <dd>{namesFor(row.data[f.field], f.map)}</dd>
          </div>
        ))}
    </dl>
  );

  return (
    <InlineTable
      title="Gruppenberechtigungen"
      rows={rows}
      rowKey={(row) => row.key}
      editing={editing}
      onDelete={canDelete ? (row) => removeRow(row) : undefined}
      onAdd={canAdd && rows.length === 0 ? () => addRow({ ...emptyPermGroup }) : undefined}
      addLabel="Berechtigungen"
      empty={editing ? "Keine Berechtigungen – oben anlegen." : "Keine Berechtigungen."}
      columns={[
        {
          header: "Berechtigungen",
          cell: (row) =>
            editing && (row.id === null ? canAdd : canChange) ? (
              <div className="stack">
                {PERM_GROUP_FIELDS.map((f) => editSelect(row, f.field, f.label, groupOptions))}
              </div>
            ) : (
              summary(row)
            ),
        },
      ]}
    />
  );
}
