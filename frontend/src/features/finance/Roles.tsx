import { Fragment, useMemo, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";

import { ApiError, client, unwrap } from "../../api/http";
import { usePermissions } from "../../api/me";
import { useApiMutation, useApiQuery } from "../../api/hooks";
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
  formatDate,
  useConfirmDialog,
  useToast,
  type Crumb,
  type DetailRow,
} from "../../components/ui";
import type { components } from "../../api/schema";

type RoleAssignmentOut = components["schemas"]["RoleAssignmentOut"];
type RoleAssignmentCreate = components["schemas"]["RoleAssignmentCreate"];
type RoleAssignmentUpdate = components["schemas"]["RoleAssignmentUpdate"];

// Section roles (RoleAssignment): who holds which role, with dates. The
// section's rules read them as `ctx.roles[…]`, e.g. to route an approval to the
// treasurer. What a role means is the section's business, so the name is free
// text. Reading admits view or change, writing needs add/change/delete — the
// admin's model permissions.

const ROLE_HINT = "Der Name, unter dem die Regeln der Sektion die Rolle lesen, z. B. „kassenwart“.";

/** The members a role may be given to (the admin's member select). */
function useRoleMemberOptions(enabled: boolean) {
  const query = useApiQuery(
    ["finance", "roles", "member-options"],
    () => unwrap(client.GET("/api/finance/roles/member-options")),
    { enabled },
  );
  return useMemo(
    () => (query.data ?? []).map((m) => ({ value: m.id, label: m.name })),
    [query.data],
  );
}

/* --- list ---------------------------------------------------------------- */

export function RolesList() {
  const { can } = usePermissions();
  const navigate = useNavigate();
  const [creating, setCreating] = useState(false);
  const query = useApiQuery(["finance", "roles"], () => unwrap(client.GET("/api/finance/roles")));
  const rows = query.data ?? [];

  const config: ListViewConfig<RoleAssignmentOut> = useMemo(() => {
    const roles = [...new Set(rows.map((r) => r.role))].sort();
    return {
      search: (r) => [r.role, r.member.name],
      filters: [
        {
          key: "role",
          label: "Rolle",
          options: roles.map((role) => ({ value: role, label: role })),
          match: (r, v) => r.role === v,
        },
      ],
      sort: {
        role: (r) => r.role,
        member: (r) => r.member.name,
        valid_from: (r) => r.valid_from,
        valid_to: (r) => r.valid_to ?? "",
      },
      defaultSort: { key: "role", dir: "asc" },
    };
  }, [rows]);

  const view = useListView(rows, config);

  return (
    <div>
      <PageHeader
        breadcrumbs={[{ label: "Rollen" }]}
        subtitle={`${view.rows.length} / ${view.total}`}
        actions={
          can("finance.add_roleassignment") && (
            <Button onClick={() => setCreating(true)}>Rolle vergeben</Button>
          )
        }
      />
      {creating && (
        <Modal title="Rolle vergeben" onClose={() => setCreating(false)}>
          <RoleCreateForm onDone={() => setCreating(false)} />
        </Modal>
      )}
      <ListToolbar view={view} />
      <QueryBoundary query={query} empty="Keine Rollen vergeben.">
        {() => (
          <DataTable
            rows={view.rows}
            rowKey={(r) => r.id}
            onRowClick={(r) => navigate(`/kompass/finance/roles/${r.id}`)}
            sort={view.sort}
            onSort={view.toggleSort}
            columns={[
              { header: "Rolle", cell: (r) => r.role, sortKey: "role" },
              { header: "Mitglied", cell: (r) => r.member.name, sortKey: "member" },
              { header: "Gültig ab", cell: (r) => formatDate(r.valid_from), sortKey: "valid_from" },
              { header: "Gültig bis", cell: (r) => formatDate(r.valid_to), sortKey: "valid_to" },
            ]}
          />
        )}
      </QueryBoundary>
    </div>
  );
}

/* --- create -------------------------------------------------------------- */

function RoleCreateForm({ onDone }: { onDone: () => void }) {
  const navigate = useNavigate();
  const toast = useToast();
  const memberOptions = useRoleMemberOptions(true);
  const [role, setRole] = useState("");
  const [memberId, setMemberId] = useState("");
  const [validFrom, setValidFrom] = useState("");
  const [validTo, setValidTo] = useState("");
  const [comment, setComment] = useState("");
  const [fieldErrors, setFieldErrors] = useState<Record<string, string[]>>({});

  const mutation = useApiMutation(
    (body: RoleAssignmentCreate) => unwrap(client.POST("/api/finance/roles", { body })),
    {
      invalidate: [["finance", "roles"]],
      onSuccess: (created: RoleAssignmentOut) => {
        toast.success("Rolle vergeben.");
        onDone();
        navigate(`/kompass/finance/roles/${created.id}`);
      },
      onError: (e: Error) => {
        if (e instanceof ApiError) setFieldErrors(e.fieldErrors);
        toast.error(e.message);
      },
    },
  );

  const error = (field: string) =>
    fieldErrors[field] && <div className="field-error">{fieldErrors[field].join(" ")}</div>;

  return (
    <form
      className="stack"
      onSubmit={(e) => {
        e.preventDefault();
        setFieldErrors({});
        mutation.mutate({
          role,
          member_id: Number(memberId),
          // Left out, the assignment starts today.
          valid_from: validFrom || null,
          valid_to: validTo || null,
          comment,
        });
      }}
    >
      <Field label="Rolle" hint={ROLE_HINT}>
        <input value={role} onChange={(e) => setRole(e.target.value)} maxLength={50} required />
        {error("role")}
      </Field>
      <Field label="Mitglied" group>
        <Select
          value={memberId}
          onChange={setMemberId}
          options={memberOptions}
          placeholder="Mitglied wählen …"
        />
        {error("member_id")}
      </Field>
      <Field label="Gültig ab" hint="Leer gelassen: ab heute.">
        <input type="date" value={validFrom} onChange={(e) => setValidFrom(e.target.value)} />
        {error("valid_from")}
      </Field>
      <Field label="Gültig bis">
        <input type="date" value={validTo} onChange={(e) => setValidTo(e.target.value)} />
        {error("valid_to")}
      </Field>
      <Field label="Kommentar">
        <textarea value={comment} onChange={(e) => setComment(e.target.value)} />
      </Field>
      <div className="row-actions">
        <Button type="submit" busy={mutation.isPending} disabled={memberId === ""}>
          Anlegen
        </Button>
        <Button type="button" variant="ghost" onClick={onDone}>
          Abbrechen
        </Button>
      </div>
    </form>
  );
}

/* --- detail + edit + delete --------------------------------------------- */

export function RoleDetailPage() {
  const { id } = useParams();
  const assignmentId = Number(id);
  const query = useApiQuery(["finance", "roles", assignmentId], () =>
    unwrap(
      client.GET("/api/finance/roles/{assignment_id}", {
        params: { path: { assignment_id: assignmentId } },
      }),
    ),
  );

  const crumbs: Crumb[] = [
    { label: "Rollen", to: "/kompass/finance/roles" },
    { label: query.data ? `${query.data.role}: ${query.data.member.name}` : "Rolle" },
  ];

  return (
    <QueryBoundary query={query}>
      {(assignment: RoleAssignmentOut) => <RoleDetailBody assignment={assignment} crumbs={crumbs} />}
    </QueryBoundary>
  );
}

function RoleDetailBody({ assignment, crumbs }: { assignment: RoleAssignmentOut; crumbs: Crumb[] }) {
  const { can } = usePermissions();
  const [editing, setEditing] = useState(false);
  const [role, setRole] = useState(assignment.role);
  const [memberId, setMemberId] = useState(String(assignment.member.id));
  const [validFrom, setValidFrom] = useState(assignment.valid_from);
  const [validTo, setValidTo] = useState(assignment.valid_to ?? "");
  const [comment, setComment] = useState(assignment.comment ?? "");
  const [fieldErrors, setFieldErrors] = useState<Record<string, string[]>>({});
  const navigate = useNavigate();
  const toast = useToast();
  const confirm = useConfirmDialog();
  const canChange = can("finance.change_roleassignment");
  // Only who may change an assignment saw the admin's member select.
  const memberOptions = useRoleMemberOptions(canChange);

  const remove = useApiMutation(
    () =>
      unwrap(
        client.DELETE("/api/finance/roles/{assignment_id}", {
          params: { path: { assignment_id: assignment.id } },
        }),
      ),
    {
      invalidate: [["finance", "roles"]],
      onSuccess: () => {
        toast.success("Rolle entfernt.");
        navigate("/kompass/finance/roles");
      },
      onError: (e: Error) => toast.error(e.message),
    },
  );

  const mutation = useApiMutation(
    (body: RoleAssignmentUpdate) =>
      unwrap(
        client.PATCH("/api/finance/roles/{assignment_id}", {
          params: { path: { assignment_id: assignment.id } },
          body,
        }),
      ),
    {
      invalidate: [["finance", "roles"]],
      onSuccess: () => {
        toast.success("Gespeichert.");
        setEditing(false);
      },
      onError: (e: Error) => {
        if (e instanceof ApiError) setFieldErrors(e.fieldErrors);
        toast.error(e.message);
      },
    },
  );

  function startEditing() {
    setRole(assignment.role);
    setMemberId(String(assignment.member.id));
    setValidFrom(assignment.valid_from);
    setValidTo(assignment.valid_to ?? "");
    setComment(assignment.comment ?? "");
    setFieldErrors({});
    setEditing(true);
  }

  // The member currently holding the role stays pickable even if the select
  // would no longer offer them (an unconfirmed member).
  const options = memberOptions.some((o) => o.value === assignment.member.id)
    ? memberOptions
    : [{ value: assignment.member.id, label: assignment.member.name }, ...memberOptions];

  const rows: DetailRow[] = [
    {
      label: "Rolle",
      value: assignment.role,
      field: "role",
      hint: ROLE_HINT,
      edit: <input value={role} onChange={(e) => setRole(e.target.value)} maxLength={50} required />,
    },
    {
      label: "Mitglied",
      value: assignment.member.name,
      field: "member_id",
      edit: <Select value={memberId} onChange={setMemberId} options={options} />,
    },
    {
      label: "Gültig ab",
      value: formatDate(assignment.valid_from),
      field: "valid_from",
      edit: (
        <input type="date" value={validFrom} onChange={(e) => setValidFrom(e.target.value)} required />
      ),
    },
    {
      label: "Gültig bis",
      value: formatDate(assignment.valid_to),
      field: "valid_to",
      edit: <input type="date" value={validTo} onChange={(e) => setValidTo(e.target.value)} />,
    },
    {
      label: "Kommentar",
      value: assignment.comment || "—",
      field: "comment",
      edit: <textarea value={comment} onChange={(e) => setComment(e.target.value)} />,
    },
  ];

  return (
    <form
      onSubmit={(e) => {
        e.preventDefault();
        setFieldErrors({});
        mutation.mutate({
          role,
          member_id: Number(memberId),
          valid_from: validFrom,
          valid_to: validTo || null,
          comment,
        });
      }}
    >
      <PageHeader
        breadcrumbs={crumbs}
        actions={
          editing ? (
            <Fragment key="edit">
              <Button type="button" variant="ghost" onClick={() => setEditing(false)}>
                Abbrechen
              </Button>
              <Button type="submit" busy={mutation.isPending}>
                Speichern
              </Button>
            </Fragment>
          ) : (
            <Fragment key="view">
              <Button type="button" variant="ghost" onClick={() => history.back()}>
                Zurück
              </Button>
              {can("finance.delete_roleassignment") && (
                <Button
                  type="button"
                  variant="danger"
                  busy={remove.isPending}
                  onClick={async () => {
                    if (
                      await confirm({
                        message: "Diese Rolle wirklich entfernen?",
                        danger: true,
                        confirmLabel: "Entfernen",
                      })
                    )
                      remove.mutate(undefined);
                  }}
                >
                  Entfernen
                </Button>
              )}
              {canChange && (
                <Button type="button" onClick={startEditing}>
                  Bearbeiten
                </Button>
              )}
            </Fragment>
          )
        }
      />
      <EditableDetail rows={rows} editing={editing} errors={fieldErrors} />
    </form>
  );
}
