import { Fragment, useMemo, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";

import { ApiError, client, unwrap } from "../../api/http";
import { covers, useMe, usePermissions, type CapabilityName } from "../../api/me";
import { useApiMutation, useApiQuery } from "../../api/hooks";
import { queryKeys } from "../../api/queries";
import type { components } from "../../api/schema";
import { ListToolbar, useListView, type ListViewConfig } from "../../components/list";
import {
  Badge,
  Button,
  DataTable,
  EditableDetail,
  Field,
  formatDate,
  Modal,
  MultiSelect,
  PageHeader,
  QueryBoundary,
  Select,
  useConfirmDialog,
  useToast,
  type DetailRow,
} from "../../components/ui";

type Registry = components["schemas"]["RegistryOut"];
type RoleBrief = components["schemas"]["RoleBrief"];
type RoleOut = components["schemas"]["RoleOut"];
type GrantIn = components["schemas"]["GrantIn"];
type AssignmentOut = components["schemas"]["AssignmentOut"];
type Scope = components["schemas"]["Scope"];
type SubjectOut = components["schemas"]["SubjectOut"];

const ROLES = ["access", "roles"];
const REGISTRY = ["access", "capabilities"];
const roleKey = (id: number) => [...ROLES, id];
// What a role grants decides what every list shows its holders.
const STALE = [queryKeys.members(), queryKeys.excursions(), ["me"]];

/** Who holds a role without an assignment (the base role, the relations'). */
const HELD_BY: Record<string, string> = {
  staff: "alle Konten mit Kompass-Zugang",
  everyone: "alle Konten",
};
const SUBJECT_KINDS = { user: "Konto", member: "Mitglied", group: "Gruppe" } as const;
type SubjectKind = keyof typeof SUBJECT_KINDS;
const SOURCES: Record<string, string> = { manual: "von Hand", oidc: "OIDC", migration: "übernommen" };

/** The name of an account or member the caller may see; the API sends none for the others. */
function subjectName(subject: SubjectOut) {
  return subject.name ?? `nicht sichtbar (#${subject.id})`;
}

function useRegistry() {
  return useApiQuery(REGISTRY, () => unwrap(client.GET("/api/access/capabilities")));
}

/** The refusal of a write, shown where the change was made (the toast goes away). */
function Refusal({ error }: { error: string | null }) {
  return error ? (
    <p className="error state" role="alert">
      {error}
    </p>
  ) : null;
}

function holders(role: RoleBrief) {
  return role.held_by ? HELD_BY[role.held_by] : String(role.holder_count);
}

/* --- list ---------------------------------------------------------------- */

export function AccessRolesList() {
  const { has } = usePermissions();
  const navigate = useNavigate();
  const [creating, setCreating] = useState(false);
  const query = useApiQuery(ROLES, () => unwrap(client.GET("/api/access/roles")));
  const config: ListViewConfig<RoleBrief> = useMemo(
    () => ({
      search: (r) => [r.name, r.description],
      sort: {
        name: (r) => r.name,
        grant_count: (r) => r.grant_count,
        holder_count: (r) => r.holder_count,
      },
      defaultSort: { key: "name", dir: "asc" },
    }),
    [],
  );
  const view = useListView(query.data ?? [], config);

  return (
    <div>
      <PageHeader
        breadcrumbs={[{ label: "Rollen" }]}
        subtitle={`${view.rows.length} / ${view.total}`}
        actions={has("roles.manage") && <Button onClick={() => setCreating(true)}>Neue Rolle</Button>}
      />
      {creating && (
        <Modal title="Neue Rolle" onClose={() => setCreating(false)} size="lg">
          <RoleCreateForm onDone={() => setCreating(false)} />
        </Modal>
      )}
      <ListToolbar view={view} />
      <QueryBoundary query={query} empty="Keine Rollen.">
        {() => (
          <DataTable
            rows={view.rows}
            rowKey={(r) => r.id}
            onRowClick={(r) => navigate(`/kompass/roles/${r.id}`)}
            sort={view.sort}
            onSort={view.toggleSort}
            columns={[
              { header: "Name", cell: (r) => r.name, sortKey: "name" },
              { header: "Rechte", cell: (r) => r.grant_count, sortKey: "grant_count" },
              { header: "Inhaber*innen heute", cell: holders, sortKey: "holder_count" },
              {
                header: "Herkunft",
                cell: (r) =>
                  r.imported ? <Badge tone="neutral">übernommen</Badge> : <Badge tone="success">in Kompass</Badge>,
              },
              { header: "OIDC-Gruppen", cell: (r) => r.oidc_groups.join(", ") || "—" },
            ]}
          />
        )}
      </QueryBoundary>
    </div>
  );
}

function RoleCreateForm({ onDone }: { onDone: () => void }) {
  const toast = useToast();
  const navigate = useNavigate();
  const registry = useRegistry();
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [template, setTemplate] = useState("");
  const [fieldErrors, setFieldErrors] = useState<Record<string, string[]>>({});
  const [refusal, setRefusal] = useState<string | null>(null);

  const create = useApiMutation(
    () => {
      const chosen = registry.data?.templates.find((t) => t.key === template);
      return unwrap(
        client.POST("/api/access/roles", {
          body: {
            name,
            description: description || chosen?.description || "",
            grants: chosen?.grants ?? [],
            template: chosen?.key ?? "",
          },
        }),
      );
    },
    {
      invalidate: [ROLES],
      onSuccess: (created: RoleOut) => {
        toast.success("Rolle angelegt.");
        onDone();
        navigate(`/kompass/roles/${created.id}`);
      },
      onError: (e: Error) => {
        if (e instanceof ApiError) setFieldErrors(e.fieldErrors);
        setRefusal(e.message);
      },
    },
  );

  return (
    <form
      className="stack"
      onSubmit={(e) => {
        e.preventDefault();
        setFieldErrors({});
        setRefusal(null);
        create.mutate(undefined);
      }}
    >
      <Refusal error={refusal} />
      <Field label="Name *">
        <input value={name} onChange={(e) => setName(e.target.value)} required />
        {fieldErrors.name && <div className="field-error">{fieldErrors.name.join(" ")}</div>}
      </Field>
      <Field label="Beschreibung">
        <textarea value={description} onChange={(e) => setDescription(e.target.value)} rows={2} />
      </Field>
      <Field
        group
        label="Vorlage"
        hint="Die Rechte einer mitgelieferten Rolle, zum Weiterbearbeiten. Du kannst nur vergeben, was du selbst hast."
      >
        <Select
          value={template}
          onChange={setTemplate}
          allowEmpty
          placeholder="ohne Vorlage"
          emptyLabel="ohne Vorlage"
          options={(registry.data?.templates ?? []).map((t) => ({ value: t.key, label: t.name }))}
        />
      </Field>
      <div className="row-actions">
        <Button type="submit" busy={create.isPending} disabled={!name.trim()}>
          Anlegen
        </Button>
        <Button type="button" variant="ghost" onClick={onDone}>
          Abbrechen
        </Button>
      </div>
    </form>
  );
}

/* --- detail -------------------------------------------------------------- */

export function AccessRoleDetailPage() {
  const { id } = useParams();
  const roleId = Number(id);
  const query = useApiQuery(roleKey(roleId), () =>
    unwrap(client.GET("/api/access/roles/{role_id}", { params: { path: { role_id: roleId } } })),
  );
  const registry = useRegistry();
  return (
    <QueryBoundary query={query}>
      {(role: RoleOut) => (
        <QueryBoundary query={registry}>
          {(reg: Registry) => <RoleDetailBody role={role} registry={reg} />}
        </QueryBoundary>
      )}
    </QueryBoundary>
  );
}

function grantsOf(role: RoleOut): GrantIn[] {
  return role.grants.map((g) => ({
    capability: g.capability,
    scope: g.scope ?? null,
    groups: g.groups.map((x) => x.id),
  }));
}

function RoleDetailBody({ role, registry }: { role: RoleOut; registry: Registry }) {
  const toast = useToast();
  const navigate = useNavigate();
  const confirm = useConfirmDialog();
  const [editing, setEditing] = useState(false);
  const [form, setForm] = useState(() => ({ name: role.name, description: role.description, grants: grantsOf(role) }));
  const [fieldErrors, setFieldErrors] = useState<Record<string, string[]>>({});
  const [refusal, setRefusal] = useState<string | null>(null);
  const failed = (e: Error) => {
    if (e instanceof ApiError) setFieldErrors(e.fieldErrors);
    setRefusal(e.message);
  };

  const save = useApiMutation(
    () =>
      unwrap(
        client.PATCH("/api/access/roles/{role_id}", { params: { path: { role_id: role.id } }, body: form }),
      ),
    {
      invalidate: [ROLES, roleKey(role.id)],
      markStale: STALE,
      onSuccess: () => {
        toast.success("Gespeichert.");
        setEditing(false);
      },
      onError: failed,
    },
  );
  const remove = useApiMutation(
    () => unwrap(client.DELETE("/api/access/roles/{role_id}", { params: { path: { role_id: role.id } } })),
    {
      invalidate: [ROLES],
      markStale: STALE,
      onSuccess: () => {
        toast.success("Rolle gelöscht.");
        navigate("/kompass/roles");
      },
      onError: failed,
    },
  );

  const rows: DetailRow[] = [
    {
      label: "Name",
      field: "name",
      value: role.name,
      edit: <input value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} />,
    },
    {
      label: "Beschreibung",
      field: "description",
      value: role.description || "—",
      edit: (
        <textarea
          value={form.description}
          rows={2}
          onChange={(e) => setForm({ ...form, description: e.target.value })}
        />
      ),
    },
    ...(role.imported
      ? [
          {
            label: "Herkunft",
            value:
              "Übernommen aus den Rechtegruppen, Zugriffslisten und Finanzrollen. Ihre Rechte und wer sie hat änderst du dort.",
          },
        ]
      : []),
    ...(role.held_by ? [{ label: "Inhaber*innen", value: `ohne Zuweisung: ${HELD_BY[role.held_by]}` }] : []),
    ...(role.key ? [{ label: "Schlüssel für die Finanzregeln", value: <code>{role.key}</code> }] : []),
    ...(role.assign_on_signup ? [{ label: "Bei der Registrierung", value: "Jedes neue Konto bekommt diese Rolle." }] : []),
    ...(role.oidc_groups.length ? [{ label: "OIDC-Gruppen", value: role.oidc_groups.join(", ") }] : []),
  ];

  return (
    <div className="stack">
      <form
        onSubmit={(e) => {
          e.preventDefault();
          setFieldErrors({});
          setRefusal(null);
          save.mutate(undefined);
        }}
      >
        <PageHeader
          breadcrumbs={[{ label: "Rollen", to: "/kompass/roles" }, { label: role.name }]}
          actions={
            editing ? (
              <Fragment key="edit">
                <Button type="button" variant="ghost" onClick={() => setEditing(false)}>
                  Abbrechen
                </Button>
                <Button type="submit" busy={save.isPending}>
                  Speichern
                </Button>
              </Fragment>
            ) : (
              <Fragment key="view">
                <Button type="button" variant="ghost" onClick={() => navigate("/kompass/roles")}>
                  Zurück
                </Button>
                {role.permissions.delete && (
                  <Button
                    type="button"
                    variant="danger"
                    busy={remove.isPending}
                    onClick={async () => {
                      if (
                        await confirm({
                          message: `Rolle „${role.name}“ wirklich löschen? Ihre ${role.holder_count} Inhaber*innen verlieren die Rechte, die sie nur durch sie haben.`,
                          danger: true,
                          confirmLabel: "Löschen",
                        })
                      )
                        remove.mutate(undefined);
                    }}
                  >
                    Löschen
                  </Button>
                )}
                {role.permissions.change && (
                  <Button
                    type="button"
                    onClick={() => {
                      setForm({ name: role.name, description: role.description, grants: grantsOf(role) });
                      setFieldErrors({});
                      setRefusal(null);
                      setEditing(true);
                    }}
                  >
                    Bearbeiten
                  </Button>
                )}
              </Fragment>
            )
          }
        />
        <Refusal error={refusal} />
        <EditableDetail rows={rows} editing={editing} errors={fieldErrors} />
        <h2>Rechte</h2>
        {editing ? (
          <GrantsEditor
            registry={registry}
            grants={form.grants}
            onChange={(grants) => setForm({ ...form, grants })}
          />
        ) : (
          <GrantsView registry={registry} role={role} />
        )}
      </form>
      <Holders role={role} />
    </div>
  );
}

/** "Mitglieder ansehen (meine Gruppen)" for each grant, by section. */
function GrantsView({ registry, role }: { registry: Registry; role: RoleOut }) {
  const scopeLabel = Object.fromEntries(registry.scopes.map((s) => [s.scope, s.label]));
  const label = Object.fromEntries(registry.capabilities.map((c) => [c.name, c.label]));
  const section = Object.fromEntries(registry.capabilities.map((c) => [c.name, c.section]));
  if (role.grants.length === 0) return <p className="muted">Diese Rolle gibt keine Rechte.</p>;
  return (
    <>
      {registry.sections
        .filter((s) => role.grants.some((g) => section[g.capability] === s.key))
        .map((s) => (
          <section key={s.key}>
            <h3>{s.label}</h3>
            <ul className="plain-list">
              {role.grants
                .filter((g) => section[g.capability] === s.key)
                .map((g) => (
                  <li key={`${g.capability}@${g.scope ?? ""}`}>
                    {label[g.capability] ?? g.capability}
                    {g.scope && (
                      <span className="muted">
                        {" "}
                        ({scopeLabel[g.scope]}
                        {g.groups.length ? `: ${g.groups.map((x) => x.name).join(", ")}` : ""})
                      </span>
                    )}
                  </li>
                ))}
            </ul>
          </section>
        ))}
    </>
  );
}

/**
 * One row per capability, by section: a checkbox for one without scopes, one
 * per scope for a scoped one (a role may hold several), and the groups for
 * "bestimmte Gruppen". Labels come from the registry. What the caller does not
 * hold itself is marked: the API refuses to hand it out.
 */
export function GrantsEditor({
  registry,
  grants,
  onChange,
}: {
  registry: Registry;
  grants: GrantIn[];
  onChange: (grants: GrantIn[]) => void;
}) {
  const scopeLabel = Object.fromEntries(registry.scopes.map((s) => [s.scope, s.label]));
  const find = (name: string, scope: Scope | null) =>
    grants.find((g) => g.capability === name && (g.scope ?? null) === scope);
  const toggle = (name: string, scope: Scope | null, on: boolean) =>
    onChange(
      on
        ? [...grants, { capability: name, scope, groups: [] }]
        : grants.filter((g) => !(g.capability === name && (g.scope ?? null) === scope)),
    );
  const setGroups = (name: string, ids: number[]) =>
    onChange(grants.map((g) => (g.capability === name && g.scope === "groups" ? { ...g, groups: ids } : g)));
  const groupOptions = registry.groups.map((g) => ({ value: g.id, label: g.name }));
  const me = useMe().data;
  const missing = (name: string, scope: Scope | null) =>
    !covers(me, name as CapabilityName, scope, scope === "groups" ? find(name, scope)?.groups : []) && (
      <span className="muted grant-missing" title="Du kannst nur vergeben, was du selbst hast.">
        {" "}
        (hast du nicht)
      </span>
    );

  return (
    <>
      {registry.sections.map((section) => (
        <fieldset key={section.key} className="stack">
          <legend>{section.label}</legend>
          {registry.capabilities
            .filter((c) => c.section === section.key && c.name !== "kompass.use")
            .map((c) => (
              <div key={c.name} className="grant-row">
                {c.scopes.length === 0 ? (
                  <label>
                    <input
                      type="checkbox"
                      checked={Boolean(find(c.name, null))}
                      onChange={(e) => toggle(c.name, null, e.target.checked)}
                    />{" "}
                    {c.label}
                    {missing(c.name, null)}
                  </label>
                ) : (
                  <>
                    <span>{c.label}:</span>
                    {c.scopes.map((scope) => (
                      <label key={scope} className="grant-scope">
                        <input
                          type="checkbox"
                          aria-label={`${c.label}: ${scopeLabel[scope]}`}
                          checked={Boolean(find(c.name, scope))}
                          onChange={(e) => toggle(c.name, scope, e.target.checked)}
                        />{" "}
                        {scopeLabel[scope]}
                        {missing(c.name, scope)}
                      </label>
                    ))}
                    {find(c.name, "groups") && (
                      <MultiSelect
                        options={groupOptions}
                        selected={find(c.name, "groups")?.groups ?? []}
                        onChange={(ids) => setGroups(c.name, ids)}
                        placeholder="Gruppen wählen"
                      />
                    )}
                  </>
                )}
              </div>
            ))}
        </fieldset>
      ))}
    </>
  );
}

/* --- holders ------------------------------------------------------------- */

function Holders({ role }: { role: RoleOut }) {
  const toast = useToast();
  const confirm = useConfirmDialog();
  const [adding, setAdding] = useState(false);
  const [changing, setChanging] = useState<AssignmentOut | null>(null);
  const [refusal, setRefusal] = useState<string | null>(null);
  const path = (a: AssignmentOut) => ({ params: { path: { role_id: role.id, assignment_id: a.id } } });
  const options = {
    invalidate: [ROLES, roleKey(role.id)],
    markStale: STALE,
    onError: (e: Error) => setRefusal(e.message),
  };
  const end = useApiMutation(
    (a: AssignmentOut) =>
      unwrap(
        client.PATCH("/api/access/roles/{role_id}/assignments/{assignment_id}", {
          ...path(a),
          body: { valid_to: new Date().toLocaleDateString("sv") },
        }),
      ),
    { ...options, onSuccess: () => toast.success("Zuweisung beendet.") },
  );
  const remove = useApiMutation(
    (a: AssignmentOut) => unwrap(client.DELETE("/api/access/roles/{role_id}/assignments/{assignment_id}", path(a))),
    { ...options, onSuccess: () => toast.success("Zuweisung gelöscht.") },
  );

  return (
    <section className="stack">
      <PageHeader
        breadcrumbs={[{ label: "Inhaber*innen" }]}
        actions={
          role.permissions.assign && (
            <Button type="button" onClick={() => setAdding(true)}>
              Rolle vergeben
            </Button>
          )
        }
      />
      {role.held_by && <p className="muted">Ohne Zuweisung: {HELD_BY[role.held_by]}.</p>}
      <Refusal error={refusal} />
      <DataTable
        rows={role.assignments}
        rowKey={(a) => a.id}
        empty="Niemand hat diese Rolle durch eine Zuweisung."
        columns={[
          { header: "Wer", cell: (a) => `${SUBJECT_KINDS[a.subject.kind as SubjectKind]}: ${subjectName(a.subject)}` },
          { header: "Von", cell: (a) => formatDate(a.valid_from) },
          { header: "Bis", cell: (a) => (a.valid_to ? formatDate(a.valid_to) : "—") },
          {
            header: "Gilt heute",
            cell: (a) => (a.active ? <Badge tone="success">ja</Badge> : <Badge tone="neutral">nein</Badge>),
          },
          { header: "Quelle", cell: (a) => SOURCES[a.source] ?? a.source },
          { header: "Kommentar", cell: (a) => a.comment || "—" },
          {
            header: "",
            cell: (a) =>
              a.permissions.change && (
                <span className="row-actions">
                  {a.active && !a.valid_to && (
                    <Button type="button" variant="ghost" busy={end.isPending} onClick={() => end.mutate(a)}>
                      Beenden
                    </Button>
                  )}
                  <Button type="button" variant="ghost" onClick={() => setChanging(a)}>
                    Ändern
                  </Button>
                  <Button
                    type="button"
                    variant="ghost"
                    busy={remove.isPending}
                    onClick={async () => {
                      if (
                        await confirm({
                          message: `Die Zuweisung an ${subjectName(a.subject)} löschen? Beenden behält sie im Verlauf.`,
                          danger: true,
                          confirmLabel: "Löschen",
                        })
                      )
                        remove.mutate(a);
                    }}
                  >
                    Entfernen
                  </Button>
                </span>
              ),
          },
        ]}
      />
      {adding && (
        <Modal title="Rolle vergeben" onClose={() => setAdding(false)}>
          <AssignForm role={role} onDone={() => setAdding(false)} />
        </Modal>
      )}
      {changing && (
        <Modal title="Zuweisung bearbeiten" onClose={() => setChanging(null)}>
          <AssignmentForm role={role} assignment={changing} onDone={() => setChanging(null)} />
        </Modal>
      )}
    </section>
  );
}

function Dates({
  from,
  to,
  onFrom,
  onTo,
  errors,
}: {
  from: string;
  to: string;
  onFrom: (v: string) => void;
  onTo: (v: string) => void;
  errors: Record<string, string[]>;
}) {
  return (
    <>
      <Field label="Gültig ab" hint="Leer: ab heute. Nicht in der Vergangenheit.">
        <input type="date" value={from} onChange={(e) => onFrom(e.target.value)} />
        {errors.valid_from && <div className="field-error">{errors.valid_from.join(" ")}</div>}
      </Field>
      <Field
        label="Gültig bis"
        hint="Leer: ohne Ende. Der Tag zählt noch mit. Höchstens so lange, wie du die Rechte der Rolle selbst hast."
      >
        <input type="date" value={to} onChange={(e) => onTo(e.target.value)} />
        {errors.valid_to && <div className="field-error">{errors.valid_to.join(" ")}</div>}
      </Field>
    </>
  );
}

function AssignForm({ role, onDone }: { role: RoleOut; onDone: () => void }) {
  const toast = useToast();
  const [kind, setKind] = useState<SubjectKind>("member");
  const [q, setQ] = useState("");
  const [subject, setSubject] = useState<{ id: number; name: string } | null>(null);
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [comment, setComment] = useState("");
  const [errors, setErrors] = useState<Record<string, string[]>>({});
  const [refusal, setRefusal] = useState<string | null>(null);
  const found = useApiQuery(
    ["access", "subjects", q],
    () => unwrap(client.GET("/api/access/subjects", { params: { query: { q } } })),
    { enabled: q.trim().length > 0 },
  );
  const matches = found.data ? { user: found.data.users, member: found.data.members, group: found.data.groups }[kind] : [];

  const assign = useApiMutation(
    () =>
      unwrap(
        client.POST("/api/access/roles/{role_id}/assignments", {
          params: { path: { role_id: role.id } },
          body: {
            [`${kind}_id`]: subject?.id,
            valid_from: from || null,
            valid_to: to || null,
            comment,
          },
        }),
      ),
    {
      invalidate: [ROLES, roleKey(role.id)],
      markStale: STALE,
      onSuccess: () => {
        toast.success("Rolle vergeben.");
        onDone();
      },
      onError: (e: Error) => {
        if (e instanceof ApiError) setErrors(e.fieldErrors);
        setRefusal(e.message);
      },
    },
  );

  return (
    <form
      className="stack"
      onSubmit={(e) => {
        e.preventDefault();
        setErrors({});
        setRefusal(null);
        assign.mutate(undefined);
      }}
    >
      <Refusal error={refusal} />
      <Field group label="An">
        <Select
          value={kind}
          onChange={(v) => {
            setKind(v as SubjectKind);
            setSubject(null);
          }}
          options={Object.entries(SUBJECT_KINDS).map(([value, label]) => ({ value, label }))}
        />
      </Field>
      <Field label="Suchen">
        <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Name" />
      </Field>
      {subject ? (
        <p>
          Gewählt: <strong>{subject.name}</strong>{" "}
          <Button type="button" variant="ghost" onClick={() => setSubject(null)}>
            Ändern
          </Button>
        </p>
      ) : (
        q.trim() &&
        found.data && (
          <ul className="plain-list" aria-label="Treffer">
            {matches.length === 0 && <li className="muted">Keine Treffer.</li>}
            {matches.map((m) => (
              <li key={m.id}>
                <Button type="button" variant="ghost" onClick={() => setSubject({ id: m.id, name: subjectName(m) })}>
                  {subjectName(m)}
                </Button>
              </li>
            ))}
          </ul>
        )
      )}
      <Dates from={from} to={to} onFrom={setFrom} onTo={setTo} errors={errors} />
      <Field label="Kommentar">
        <input value={comment} onChange={(e) => setComment(e.target.value)} />
      </Field>
      <div className="row-actions">
        <Button type="submit" busy={assign.isPending} disabled={!subject}>
          Vergeben
        </Button>
        <Button type="button" variant="ghost" onClick={onDone}>
          Abbrechen
        </Button>
      </div>
    </form>
  );
}

function AssignmentForm({
  role,
  assignment,
  onDone,
}: {
  role: RoleOut;
  assignment: AssignmentOut;
  onDone: () => void;
}) {
  const toast = useToast();
  const [from, setFrom] = useState(assignment.valid_from);
  const [to, setTo] = useState(assignment.valid_to ?? "");
  const [comment, setComment] = useState(assignment.comment);
  const [errors, setErrors] = useState<Record<string, string[]>>({});
  const [refusal, setRefusal] = useState<string | null>(null);
  const save = useApiMutation(
    () =>
      unwrap(
        client.PATCH("/api/access/roles/{role_id}/assignments/{assignment_id}", {
          params: { path: { role_id: role.id, assignment_id: assignment.id } },
          body: { valid_from: from || null, valid_to: to || null, comment },
        }),
      ),
    {
      invalidate: [ROLES, roleKey(role.id)],
      markStale: STALE,
      onSuccess: () => {
        toast.success("Gespeichert.");
        onDone();
      },
      onError: (e: Error) => {
        if (e instanceof ApiError) setErrors(e.fieldErrors);
        setRefusal(e.message);
      },
    },
  );
  return (
    <form
      className="stack"
      onSubmit={(e) => {
        e.preventDefault();
        setErrors({});
        setRefusal(null);
        save.mutate(undefined);
      }}
    >
      <p>
        {SUBJECT_KINDS[assignment.subject.kind as SubjectKind]}: <strong>{subjectName(assignment.subject)}</strong>
      </p>
      <Refusal error={refusal} />
      <Dates from={from} to={to} onFrom={setFrom} onTo={setTo} errors={errors} />
      <Field label="Kommentar">
        <input value={comment} onChange={(e) => setComment(e.target.value)} />
      </Field>
      <div className="row-actions">
        <Button type="submit" busy={save.isPending}>
          Speichern
        </Button>
        <Button type="button" variant="ghost" onClick={onDone}>
          Abbrechen
        </Button>
      </div>
    </form>
  );
}
