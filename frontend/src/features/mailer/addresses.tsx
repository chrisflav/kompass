import { Fragment, useMemo, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";

import { ApiError, client, unwrap } from "../../api/http";
import { usePermissions } from "../../api/me";
import { useApiMutation, useApiQuery } from "../../api/hooks";
import { queryKeys, useEmailAddresses, useGroups, useMembers } from "../../api/queries";
import { useRowHints } from "../../api/helpTexts";
import { ListToolbar, useListView, type ListViewConfig } from "../../components/list";
import {
  Badge,
  Button,
  DataTable,
  EditableDetail,
  Field,
  Modal,
  PageHeader,
  QueryBoundary,
  useConfirmDialog,
  useToast,
  type Crumb,
  type DetailRow,
} from "../../components/ui";
import type { components } from "../../api/schema";
import { MultiSelect, type Option, withSelected } from "./selects";

type EmailAddressBrief = components["schemas"]["EmailAddressBrief"];
type EmailAddressOut = components["schemas"]["EmailAddressOut"];
type EmailAddressIn = components["schemas"]["EmailAddressIn"];

/* --- list ---------------------------------------------------------------- */

export function EmailAddressesList() {
  const { can } = usePermissions();
  const navigate = useNavigate();
  const [creating, setCreating] = useState(false);
  const query = useEmailAddresses();
  const rows = query.data ?? [];

  // Admin has no search_fields / list_filter; ordering = name.
  const config: ListViewConfig<EmailAddressBrief> = useMemo(
    () => ({
      sort: {
        name: (a) => a.name,
        email: (a) => a.email,
        internal_only: (a) => a.internal_only,
      },
      defaultSort: { key: "name", dir: "asc" },
    }),
    [],
  );

  const view = useListView(rows, config);

  return (
    <div>
      <PageHeader
        breadcrumbs={[{ label: "E-Mail-Adressen" }]}
        subtitle={`${view.rows.length} / ${view.total}`}
        actions={can("mailer.add_emailaddress") && <Button onClick={() => setCreating(true)}>Neue Adresse</Button>}
      />
      {creating && (
        <Modal title="Neue E-Mail-Adresse" onClose={() => setCreating(false)}>
          <EmailAddressForm
            initial={emptyAddress()}
            submitLabel="Anlegen"
            onSubmit={(body) => unwrap(client.POST("/api/mailer/email-addresses", { body }))}
            onSuccess={(a) => {
              setCreating(false);
              navigate(`/kompass/mailer/addresses/${a.id}`);
            }}
            onCancel={() => setCreating(false)}
          />
        </Modal>
      )}
      <ListToolbar view={view} />
      <QueryBoundary query={query} empty="Keine E-Mail-Adressen vorhanden.">
        {() => (
          <DataTable
            rows={view.rows}
            rowKey={(a) => a.id}
            onRowClick={(a) => navigate(`/kompass/mailer/addresses/${a.id}`)}
            sort={view.sort}
            onSort={view.toggleSort}
            columns={[
              { header: "Name", cell: (a) => a.name, sortKey: "name" },
              {
                header: "E-Mail",
                cell: (a) =>
                  a.external_email ? (
                    <>
                      {a.email} <Badge>Extern</Badge>
                    </>
                  ) : (
                    a.email
                  ),
                sortKey: "email",
              },
              {
                header: "Intern",
                cell: (a) =>
                  a.internal_only ? <Badge tone="info">Ja</Badge> : <Badge>Nein</Badge>,
                sortKey: "internal_only",
              },
            ]}
          />
        )}
      </QueryBoundary>
    </div>
  );
}

/* --- detail -------------------------------------------------------------- */

export function EmailAddressDetailPage() {
  const { id } = useParams();
  const addressId = Number(id);
  const query = useApiQuery(["mailer", "email-addresses", addressId], () =>
    unwrap(
      client.GET("/api/mailer/email-addresses/{address_id}", {
        params: { path: { address_id: addressId } },
      }),
    ),
  );

  const crumbs: Crumb[] = [
    { label: "E-Mail-Adressen", to: "/kompass/mailer/addresses" },
    { label: query.data?.name ?? "E-Mail-Adresse" },
  ];

  return (
    <QueryBoundary query={query}>
      {(address: EmailAddressOut) => (
        <EmailAddressDetailBody address={address} crumbs={crumbs} />
      )}
    </QueryBoundary>
  );
}

function EmailAddressDetailBody({
  address,
  crumbs,
}: {
  address: EmailAddressOut;
  crumbs: Crumb[];
}) {
  // Attach recovered model help_text to each row by its backend field name.
  const withHints = useRowHints();
  const [editing, setEditing] = useState(false);
  const [form, setForm] = useState<AddressFormState>(() => addressToForm(address));
  const [fieldErrors, setFieldErrors] = useState<Record<string, string[]>>({});
  const navigate = useNavigate();
  const toast = useToast();
  const confirm = useConfirmDialog();

  // Only the edit pickers need the full lists; the view shows the address's own
  // names.
  const members = useMembers({ enabled: editing });
  const groups = useGroups({ enabled: editing });

  const mutation = useApiMutation(
    (body: EmailAddressIn) =>
      unwrap(
        client.PUT("/api/mailer/email-addresses/{address_id}", {
          params: { path: { address_id: address.id } },
          body,
        }),
      ),
    {
      invalidate: [
        ["mailer", "email-addresses"],
        ["mailer", "email-addresses", address.id],
      ],
      markStale: [queryKeys.groups()],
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

  const deletion = useApiMutation(
    () =>
      unwrap(
        client.DELETE("/api/mailer/email-addresses/{address_id}", {
          params: { path: { address_id: address.id } },
        }),
      ),
    {
      invalidate: [["mailer", "email-addresses"]],
      // Groups show their contact address by name.
      markStale: [queryKeys.groups()],
      onSuccess: () => {
        toast.success("Adresse gelöscht.");
        navigate("/kompass/mailer/addresses");
      },
      onError: (e: Error) => toast.error(e.message),
    },
  );

  function startEditing() {
    setForm(addressToForm(address));
    setFieldErrors({});
    setEditing(true);
  }

  // Seeded from the address's own targets while the lists are still loading.
  const asOption = (r: { id: number; name: string }) => ({ value: r.id, label: r.name });
  const memberOptions: Option[] = withSelected(
    (members.data ?? []).map(asOption),
    address.to_members.map(asOption),
  );
  const groupOptions: Option[] = withSelected(
    (groups.data ?? []).map(asOption),
    [...address.to_groups, ...address.allowed_senders].map(asOption),
  );

  const rows: DetailRow[] = [
    {
      label: "Name",
      field: "name",
      value: address.name,
      edit: (
        <input
          value={form.name}
          onChange={(e) => setForm({ ...form, name: e.target.value })}
          required
        />
      ),
    },
    { label: "E-Mail", value: address.email },
    {
      label: "Externe E-Mail-Adresse",
      field: "external_email",
      value: address.external_email || "—",
      edit: (
        <input
          type="email"
          value={form.external_email}
          onChange={(e) => setForm({ ...form, external_email: e.target.value })}
        />
      ),
    },
    {
      label: "Nur intern",
      field: "internal_only",
      value: address.internal_only ? <Badge tone="info">Ja</Badge> : "Nein",
      edit: (
        <input
          type="checkbox"
          checked={form.internal_only}
          onChange={(e) => setForm({ ...form, internal_only: e.target.checked })}
        />
      ),
    },
    {
      label: "Teilnehmende",
      field: "to_members",
      value: address.to_members.map((m) => m.name).join(", ") || "—",
      edit: (
        <MultiSelect
          options={memberOptions}
          selected={form.to_members}
          onChange={(v) => setForm({ ...form, to_members: v })}
          placeholder="Teilnehmende hinzufügen"
        />
      ),
    },
    {
      label: "Gruppen",
      field: "to_groups",
      value: address.to_groups.map((g) => g.name).join(", ") || "—",
      edit: (
        <MultiSelect
          options={groupOptions}
          selected={form.to_groups}
          onChange={(v) => setForm({ ...form, to_groups: v })}
          placeholder="Gruppe hinzufügen"
        />
      ),
    },
    {
      label: "Externe Adressen",
      field: "to_external",
      value: address.to_external.join(", ") || "—",
      edit: (
        <ExternalTargetsInput
          value={form.to_external}
          onChange={(v) => setForm({ ...form, to_external: v })}
        />
      ),
    },
    {
      label: "Erlaubte Absender*innen",
      field: "allowed_senders",
      value: address.allowed_senders.map((g) => g.name).join(", ") || "—",
      edit: (
        <MultiSelect
          options={groupOptions}
          selected={form.allowed_senders}
          onChange={(v) => setForm({ ...form, allowed_senders: v })}
          placeholder="Gruppe hinzufügen"
        />
      ),
    },
  ];

  return (
    <form
      onSubmit={(e) => {
        e.preventDefault();
        setFieldErrors({});
        mutation.mutate(form);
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
              <Button
                type="button"
                variant="danger"
                busy={deletion.isPending}
                onClick={async () => {
                  if (
                    await confirm({
                      message: "Adresse wirklich löschen?",
                      danger: true,
                      confirmLabel: "Löschen",
                    })
                  )
                    deletion.mutate(undefined);
                }}
              >
                Löschen
              </Button>
              <Button type="button" onClick={startEditing}>
                Bearbeiten
              </Button>
            </Fragment>
          )
        }
      />
      <EditableDetail rows={withHints(rows, "emailaddress")} editing={editing} errors={fieldErrors} />
    </form>
  );
}

/* --- shared form --------------------------------------------------------- */

/** External forwarding targets, one address per line; the server trims and drops blank lines. */
function ExternalTargetsInput({
  value,
  onChange,
}: {
  value: string[];
  onChange: (v: string[]) => void;
}) {
  return (
    <textarea
      aria-label="Externe Adressen"
      rows={3}
      value={value.join("\n")}
      onChange={(e) => onChange(e.target.value === "" ? [] : e.target.value.split("\n"))}
    />
  );
}

type AddressFormState = EmailAddressIn;

function emptyAddress(): AddressFormState {
  return {
    name: "",
    external_email: "",
    internal_only: false,
    to_members: [],
    to_groups: [],
    to_external: [],
    allowed_senders: [],
  };
}

function addressToForm(a: EmailAddressOut): AddressFormState {
  return {
    name: a.name,
    external_email: a.external_email,
    internal_only: a.internal_only,
    to_members: a.to_members.map((m) => m.id),
    to_groups: a.to_groups.map((g) => g.id),
    to_external: a.to_external,
    allowed_senders: a.allowed_senders.map((g) => g.id),
  };
}

function EmailAddressForm({
  initial,
  submitLabel,
  onSubmit,
  onSuccess,
  onCancel,
  invalidate = [["mailer", "email-addresses"]],
}: {
  initial: AddressFormState;
  submitLabel: string;
  onSubmit: (body: EmailAddressIn) => Promise<EmailAddressOut>;
  onSuccess: (a: EmailAddressOut) => void;
  onCancel?: () => void;
  invalidate?: unknown[][];
}) {
  const toast = useToast();
  const [form, setForm] = useState<AddressFormState>(initial);
  const [fieldErrors, setFieldErrors] = useState<Record<string, string[]>>({});

  const members = useMembers();
  const groups = useGroups();

  const mutation = useApiMutation((body: EmailAddressIn) => onSubmit(body), {
    invalidate,
    onSuccess: (a) => {
      toast.success("Gespeichert.");
      onSuccess(a);
    },
    onError: (e: Error) => {
      if (e instanceof ApiError) setFieldErrors(e.fieldErrors);
      toast.error(e.message);
    },
  });

  const memberOptions: Option[] = (members.data ?? []).map((m) => ({ value: m.id, label: m.name }));
  const groupOptions: Option[] = (groups.data ?? []).map((g) => ({ value: g.id, label: g.name }));

  return (
    <form
      className="stack"
      onSubmit={(e) => {
        e.preventDefault();
        setFieldErrors({});
        mutation.mutate(form);
      }}
    >
      <Field
        label="Name"
        hint="Ergibt zusammen mit der Domain die Adresse, sofern keine externe Adresse angegeben ist."
      >
        <input
          value={form.name}
          onChange={(e) => setForm({ ...form, name: e.target.value })}
          required
        />
        {fieldErrors.name && <div className="field-error">{fieldErrors.name.join(" ")}</div>}
      </Field>
      <Field
        label="Externe E-Mail-Adresse"
        hint="Optional. Eine externe Adresse wird nicht weitergeleitet; Gruppen und Teilnehmende bleiben dann leer."
      >
        <input
          type="email"
          value={form.external_email}
          onChange={(e) => setForm({ ...form, external_email: e.target.value })}
        />
        {fieldErrors.external_email && (
          <div className="field-error">{fieldErrors.external_email.join(" ")}</div>
        )}
      </Field>
      <Field label="Nur interne Absender*innen">
        <input
          type="checkbox"
          checked={form.internal_only}
          onChange={(e) => setForm({ ...form, internal_only: e.target.checked })}
        />
      </Field>
      <Field
        group
        label="Weiterleiten an Gruppen"
        hint="Ohne externe Adresse ist eine Gruppe, mindestens eine teilnehmende Person oder eine externe Weiterleitung erforderlich."
      >
        <MultiSelect
          options={groupOptions}
          selected={form.to_groups}
          onChange={(v) => setForm({ ...form, to_groups: v })}
          placeholder="Gruppe hinzufügen"
        />
        {fieldErrors.to_groups && (
          <div className="field-error">{fieldErrors.to_groups.join(" ")}</div>
        )}
      </Field>
      <Field group label="Weiterleiten an Teilnehmende">
        <MultiSelect
          options={memberOptions}
          selected={form.to_members}
          onChange={(v) => setForm({ ...form, to_members: v })}
          placeholder="Teilnehmende hinzufügen"
        />
        {fieldErrors.to_members && (
          <div className="field-error">{fieldErrors.to_members.join(" ")}</div>
        )}
      </Field>
      <Field label="Weiterleiten an externe Adressen" hint="Eine E-Mail-Adresse pro Zeile.">
        <ExternalTargetsInput
          value={form.to_external}
          onChange={(v) => setForm({ ...form, to_external: v })}
        />
        {fieldErrors.to_external && (
          <div className="field-error">{fieldErrors.to_external.join(" ")}</div>
        )}
      </Field>
      <Field group label="Erlaubte Absender-Gruppen">
        <MultiSelect
          options={groupOptions}
          selected={form.allowed_senders}
          onChange={(v) => setForm({ ...form, allowed_senders: v })}
          placeholder="Gruppe hinzufügen"
        />
        {fieldErrors.allowed_senders && (
          <div className="field-error">{fieldErrors.allowed_senders.join(" ")}</div>
        )}
      </Field>
      <div className="row-actions">
        <Button type="submit" busy={mutation.isPending}>
          {submitLabel}
        </Button>
        {onCancel && (
          <Button type="button" variant="ghost" onClick={onCancel}>
            Abbrechen
          </Button>
        )}
      </div>
    </form>
  );
}
