import { Fragment, useMemo, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";

import { ApiError, client, unwrap } from "../../api/http";
import { useApiMutation, useApiQuery } from "../../api/hooks";
import { useGroups } from "../../api/queries";
import { allows } from "../../api/me";
import { ListToolbar, useListView, type ListViewConfig } from "../../components/list";
import {
  Badge,
  Button,
  DataTable,
  EditableDetail,
  Field,
  Menu,
  Modal,
  PageHeader,
  QueryBoundary,
  Select,
  Tabs,
  type Crumb,
  type DetailRow,
  useConfirmDialog,
  useToast,
  formatDate,
} from "../../components/ui";
import type { components } from "../../api/schema";

type WaiterBrief = components["schemas"]["WaiterBrief"];
type WaiterOut = components["schemas"]["WaiterOut"];
type MemberOut = components["schemas"]["MemberOut"];
type WaiterUpdate = components["schemas"]["WaiterUpdate"];
type InvitationBrief = components["schemas"]["InvitationBrief"];
type GroupOut = components["schemas"]["GroupOut"];
type EnumChoice = components["schemas"]["EnumChoice"];

type InvitationStatus = components["schemas"]["InvitationBrief"]["status_code"];

type BadgeTone = "success" | "warning" | "danger" | "neutral";

const INVITATION_STATUS: Record<InvitationStatus, { label: string; tone: BadgeTone }> = {
  confirmed: { label: "Bestätigt", tone: "success" },
  undecided: { label: "Ausstehend", tone: "warning" },
  rejected: { label: "Abgelehnt", tone: "danger" },
  expired: { label: "Abgelaufen", tone: "neutral" },
};

/** A group invitation's status as a badge, so leaders see at a glance who confirmed. */
function invitationBadge(status: InvitationStatus | null | undefined, label: string) {
  if (!status) return label || "—";
  return <Badge tone={INVITATION_STATUS[status].tone}>{label}</Badge>;
}

function formatDateTime(value: string | null | undefined): string {
  if (!value) return "—";
  return new Date(value).toLocaleString("de-DE", { dateStyle: "short", timeStyle: "short" });
}

/** Tri-state waiting-status badge: null = pending, true = confirmed, false = expired. */
function waitingBadge(value: boolean | null | undefined) {
  if (value === null || value === undefined) return <Badge tone="warning">Ausstehend</Badge>;
  return value ? <Badge tone="success">Ja</Badge> : <Badge tone="danger">Nein</Badge>;
}

/* --- list ----------------------------------------------------------------
 * Full parity with MemberWaitingListAdmin: all list_display columns (name,
 * birth date, age, gender, application date, latest group invitation, email
 * confirmed, waiting status confirmed, missed reminders), search over
 * prename/lastname/email, filters (email confirmed, age, gender, waiting
 * status), sortable headers, default ordering by application date. */

export function WaitersList() {
  const navigate = useNavigate();
  const query = useApiQuery(["waiters"], () => unwrap(client.GET("/api/members/waiters")));
  const enumsQuery = useApiQuery(["members", "enums"], () =>
    unwrap(client.GET("/api/members/enums")),
  );
  const rows = query.data ?? [];

  const genderChoices = enumsQuery.data?.gender ?? [];
  const genderLabel = (value: number) => {
    const hit = genderChoices.find((c: EnumChoice) => Number(c.value) === value);
    return hit ? hit.label : String(value);
  };

  const genderOptions = useMemo(
    () => genderChoices.map((c: EnumChoice) => ({ value: String(c.value), label: c.label })),
    [genderChoices],
  );

  const ageOptions = useMemo(() => {
    const ages = new Set<number>();
    rows.forEach((w) => {
      if (w.age !== null && w.age !== undefined) ages.add(w.age);
    });
    return [...ages].sort((a, b) => a - b).map((a) => ({ value: String(a), label: String(a) }));
  }, [rows]);

  const config: ListViewConfig<WaiterBrief> = useMemo(
    () => ({
      search: (w) => [w.name, w.prename, w.lastname, w.email, w.latest_group_invitation_note],
      filters: [
        {
          key: "confirmed_mail",
          label: "E-Mail bestätigt",
          options: [
            { value: "yes", label: "Ja" },
            { value: "no", label: "Nein" },
          ],
          match: (w, v) => (v === "yes") === Boolean(w.confirmed_mail),
        },
        {
          key: "gender",
          label: "Geschlecht",
          options: genderOptions,
          match: (w, v) => String(w.gender) === v,
        },
        { key: "age", label: "Alter", options: ageOptions, match: (w, v) => String(w.age) === v },
        {
          key: "invitation",
          label: "Letzte Einladung",
          options: [
            ...Object.entries(INVITATION_STATUS).map(([value, { label }]) => ({ value, label })),
            { value: "none", label: "Keine" },
          ],
          match: (w, v) => (w.latest_group_invitation_status ?? "none") === v,
        },
        {
          key: "waiting",
          label: "Wartestatus",
          options: [
            { value: "yes", label: "Bestätigt" },
            { value: "no", label: "Abgelaufen" },
            { value: "pending", label: "Ausstehend" },
          ],
          match: (w, v) =>
            v === "pending"
              ? w.waiting_confirmed === null || w.waiting_confirmed === undefined
              : (v === "yes") === Boolean(w.waiting_confirmed),
        },
      ],
      sort: {
        name: (w) => w.lastname,
        birth_date: (w) => w.birth_date,
        age: (w) => w.age,
        gender: (w) => w.gender,
        application_date: (w) => w.application_date,
        confirmed_mail: (w) => w.confirmed_mail,
        sent_reminders: (w) => w.sent_reminders,
      },
      defaultSort: { key: "application_date", dir: "asc" },
    }),
    [genderOptions, ageOptions],
  );

  const view = useListView(rows, config);

  return (
    <div>
      <PageHeader
        breadcrumbs={[{ label: "Warteliste" }]}
        subtitle={`${view.rows.length} / ${view.total}`}
      />
      <ListToolbar view={view} />
      <QueryBoundary query={query} empty="Keine Wartelisten-Bewerbungen sichtbar.">
        {() => (
          <DataTable
            rows={view.rows}
            rowKey={(w) => w.id}
            onRowClick={(w) => navigate(`/kompass/waiters/${w.id}`)}
            sort={view.sort}
            onSort={view.toggleSort}
            columns={[
              { header: "Name", cell: (w) => w.name, sortKey: "name" },
              {
                header: "Geburtsdatum",
                cell: (w) => formatDate(w.birth_date),
                sortKey: "birth_date",
              },
              { header: "Alter", cell: (w) => w.age ?? "—", sortKey: "age" },
              { header: "Geschlecht", cell: (w) => genderLabel(w.gender), sortKey: "gender" },
              {
                header: "Bewerbungsdatum",
                cell: (w) => formatDate(w.application_date),
                sortKey: "application_date",
              },
              {
                header: "Letzte Gruppeneinladung",
                cell: (w) => (
                  <>
                    {invitationBadge(w.latest_group_invitation_status, w.latest_group_invitation)}
                    {w.latest_group_invitation_note && (
                      <div className="muted small invitation-note">
                        {w.latest_group_invitation_note}
                      </div>
                    )}
                  </>
                ),
              },
              {
                header: "E-Mail bestätigt",
                cell: (w) => (w.confirmed_mail ? <Badge tone="success">Ja</Badge> : "—"),
                sortKey: "confirmed_mail",
              },
              { header: "Wartestatus", cell: (w) => waitingBadge(w.waiting_confirmed) },
              {
                header: "Verpasste Erinnerungen",
                cell: (w) => w.sent_reminders,
                sortKey: "sent_reminders",
              },
            ]}
          />
        )}
      </QueryBoundary>
    </div>
  );
}

/* --- detail + edit + invite ---------------------------------------------- */

export function WaiterDetailPage() {
  const { id } = useParams();
  const waiterId = Number(id);
  const query = useApiQuery(["waiters", waiterId], () =>
    unwrap(
      client.GET("/api/members/waiters/{waiter_id}", { params: { path: { waiter_id: waiterId } } }),
    ),
  );
  const crumbs: Crumb[] = [
    { label: "Warteliste", to: "/kompass/waiters" },
    { label: query.data?.name ?? "Wartelisten-Bewerbung" },
  ];

  return (
    <QueryBoundary query={query}>
      {(waiter: WaiterOut) => <WaiterDetailBody waiter={waiter} crumbs={crumbs} />}
    </QueryBoundary>
  );
}

function makeDraft(w: WaiterOut) {
  return {
    prename: w.prename ?? "",
    lastname: w.lastname ?? "",
    email: w.email ?? "",
    birth_date: w.birth_date ?? "",
    gender: String(w.gender ?? ""),
    application_text: w.application_text ?? "",
    comments: w.comments ?? "",
  };
}

function WaiterDetailBody({ waiter, crumbs }: { waiter: WaiterOut; crumbs: Crumb[] }) {
  const navigate = useNavigate();
  const confirm = useConfirmDialog();
  const removeMutation = useApiMutation(
    () =>
      unwrap(
        client.DELETE("/api/members/waiters/{waiter_id}", {
          params: { path: { waiter_id: waiter.id } },
        }),
      ),
    {
      invalidate: [["waiters"]],
      onSuccess: () => {
        toast.success("Bewerbung gelöscht.");
        navigate("/kompass/waiters");
      },
      onError: (e: Error) => toast.error(e.message),
    },
  );

  const toast = useToast();
  const [editing, setEditing] = useState(false);
  const [form, setForm] = useState(() => makeDraft(waiter));
  const [fieldErrors, setFieldErrors] = useState<Record<string, string[]>>({});

  const enumsQuery = useApiQuery(
    ["members", "enums"],
    () => unwrap(client.GET("/api/members/enums")),
    { enabled: editing },
  );
  const genderChoices = enumsQuery.data?.gender ?? [];

  const mutation = useApiMutation<WaiterOut, WaiterUpdate>(
    (body: WaiterUpdate) =>
      unwrap(
        client.PATCH("/api/members/waiters/{waiter_id}", {
          params: { path: { waiter_id: waiter.id } },
          body,
        }),
      ),
    {
      invalidate: [["waiters"], ["waiters", waiter.id]],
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
    setForm(makeDraft(waiter));
    setFieldErrors({});
    setEditing(true);
  }

  const rows: DetailRow[] = [
    { label: "Name", value: waiter.name },
    {
      label: "Vorname",
      value: waiter.prename,
      field: "prename",
      edit: (
        <input
          value={form.prename}
          onChange={(e) => setForm({ ...form, prename: e.target.value })}
        />
      ),
    },
    {
      label: "Nachname",
      value: waiter.lastname,
      field: "lastname",
      edit: (
        <input
          value={form.lastname}
          onChange={(e) => setForm({ ...form, lastname: e.target.value })}
        />
      ),
    },
    {
      label: "E-Mail",
      value: waiter.email || "—",
      field: "email",
      edit: (
        <input value={form.email} onChange={(e) => setForm({ ...form, email: e.target.value })} />
      ),
    },
    {
      label: "Geburtsdatum",
      value: formatDate(waiter.birth_date),
      field: "birth_date",
      edit: (
        <input
          type="date"
          value={form.birth_date}
          onChange={(e) => setForm({ ...form, birth_date: e.target.value })}
        />
      ),
    },
    { label: "Alter", value: waiter.age ?? "—" },
    {
      label: "Geschlecht",
      value: waiter.gender_str,
      field: "gender",
      edit: (
        <Select
          value={form.gender}
          onChange={(v) => setForm({ ...form, gender: v })}
          options={genderChoices.map((c: EnumChoice) => ({
            value: String(c.value),
            label: c.label,
          }))}
          placeholder="Geschlecht wählen …"
        />
      ),
    },
    {
      label: "Möchtest du uns noch etwas mitteilen?",
      value: waiter.application_text || "—",
      field: "application_text",
      edit: (
        <textarea
          value={form.application_text}
          onChange={(e) => setForm({ ...form, application_text: e.target.value })}
        />
      ),
    },
    { label: "Bewerbungsdatum", value: formatDate(waiter.application_date) },
    {
      label: "Kommentare",
      value: waiter.comments || "—",
      field: "comments",
      edit: (
        <textarea
          value={form.comments}
          onChange={(e) => setForm({ ...form, comments: e.target.value })}
        />
      ),
    },
    { label: "Verpasste Erinnerungen", value: waiter.sent_reminders },
    {
      label: "E-Mail bestätigt",
      value: waiter.confirmed_mail ? (
        <Badge tone="success">Ja</Badge>
      ) : (
        <Badge tone="warning">Nein</Badge>
      ),
    },
    { label: "Wartestatus bestätigt", value: waitingBadge(waiter.waiting_confirmed) },
    {
      label: "Letzte Gruppeneinladung",
      value: invitationBadge(waiter.latest_group_invitation_status, waiter.latest_group_invitation),
    },
  ];

  return (
    <form
      onSubmit={(e) => {
        e.preventDefault();
        setFieldErrors({});
        mutation.mutate({
          prename: form.prename,
          lastname: form.lastname,
          email: form.email,
          birth_date: form.birth_date || null,
          gender: form.gender === "" ? null : Number(form.gender),
          application_text: form.application_text,
          comments: form.comments,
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
              <WaiterInvite waiter={waiter} />
              <WaiterPromote waiter={waiter} />
              <WaiterReminders waiter={waiter} />
              {allows(waiter, "delete") && (
                <Button
                  type="button"
                  variant="danger"
                  busy={removeMutation.isPending}
                  onClick={async () => {
                    if (
                      await confirm({
                        message: `„${waiter.name}“ wirklich löschen?`,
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
              {allows(waiter, "change") && (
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
            id: "bewerbung",
            label: "Bewerbung",
            content: <EditableDetail rows={rows} editing={editing} errors={fieldErrors} />,
          },
          {
            id: "einladungen",
            label: "Einladungen",
            content: <WaiterInvitations waiter={waiter} />,
          },
        ]}
      />
    </form>
  );
}

/** History of the waiter's group invitations, each with a note (e.g. why it was declined). */
function WaiterInvitations({ waiter }: { waiter: WaiterOut }) {
  const [editing, setEditing] = useState<InvitationBrief | null>(null);
  return (
    <div>
      <h3 className="fieldset-title" style={{ marginTop: "1.5rem" }}>
        Gruppeneinladungen
      </h3>
      <DataTable
        rows={waiter.invitations}
        rowKey={(i) => i.id}
        empty="Keine Einladungen."
        columns={[
          { header: "Gruppe", cell: (i) => i.group.name },
          { header: "Status", cell: (i) => invitationBadge(i.status_code, i.status) },
          { header: "Datum", cell: (i) => formatDate(i.date) },
          { header: "Bestätigt am", cell: (i) => formatDateTime(i.confirmed_at) },
          {
            header: "Notiz",
            cell: (i) => <span className="invitation-note">{i.note || "—"}</span>,
          },
          {
            header: "Aktionen",
            headerHidden: true,
            cell: (i) =>
              allows(i, "change") && (
                <Button
                  type="button"
                  variant="ghost"
                  aria-label={`Notiz bearbeiten: ${i.group.name}, ${formatDate(i.date)}`}
                  onClick={() => setEditing(i)}
                >
                  Notiz bearbeiten
                </Button>
              ),
          },
        ]}
      />
      {editing && (
        <InvitationNote waiter={waiter} invitation={editing} onClose={() => setEditing(null)} />
      )}
    </div>
  );
}

/** Edits an invitation's note, so the next person reading the list knows when to ask again. */
function InvitationNote({
  waiter,
  invitation,
  onClose,
}: {
  waiter: WaiterOut;
  invitation: InvitationBrief;
  onClose: () => void;
}) {
  const toast = useToast();
  const [note, setNote] = useState(invitation.note ?? "");
  const mutation = useApiMutation<InvitationBrief, void>(
    () =>
      unwrap(
        client.PATCH("/api/members/waiters/{waiter_id}/invitations/{invitation_id}", {
          params: { path: { waiter_id: waiter.id, invitation_id: invitation.id } },
          body: { note },
        }),
      ),
    {
      invalidate: [["waiters"], ["waiters", waiter.id]],
      onSuccess: () => {
        toast.success("Notiz gespeichert.");
        onClose();
      },
      onError: (e: Error) => toast.error(e.message),
    },
  );

  return (
    <Modal title={`Notiz zur Einladung in ${invitation.group.name}`} onClose={onClose}>
      <div className="stack">
        <Field
          label="Notiz"
          hint="Zum Beispiel, warum die Einladung abgelehnt wurde und wann sich eine neue Anfrage lohnt."
        >
          <textarea rows={5} value={note} onChange={(e) => setNote(e.target.value)} />
        </Field>
        <div className="row-actions">
          <Button type="button" busy={mutation.isPending} onClick={() => mutation.mutate()}>
            Speichern
          </Button>
          <Button type="button" variant="ghost" onClick={onClose}>
            Abbrechen
          </Button>
        </div>
      </div>
    </Modal>
  );
}

/** The waiting-list reminder actions (``MemberWaitingListAdmin.actions``). */
function WaiterReminders({ waiter }: { waiter: WaiterOut }) {
  const toast = useToast();
  const confirm = useConfirmDialog();

  const run = useApiMutation((a: { success: string; call: () => Promise<unknown> }) => a.call(), {
    invalidate: [["waiters"], ["waiters", waiter.id]],
    onSuccess: (_data, a) => toast.success(a.success),
    onError: (e: Error) => toast.error(e.message),
  });

  if (!allows(waiter, "invite")) return null;

  const recipient = waiter.email || waiter.name;
  const actions = [
    {
      label: "Wartebestätigung anfordern",
      question: `${waiter.name} per E-Mail an ${recipient} fragen, ob die Bewerbung weiter gelten soll?`,
      success: `Anfrage an ${recipient} verschickt.`,
      call: () =>
        unwrap(
          client.POST("/api/members/waiters/{waiter_id}/request-wait-confirmation", {
            params: { path: { waiter_id: waiter.id } },
          }),
        ),
    },
    {
      label: "Bestätigungsmail an alle Adressen",
      question: `Bestätigungsmail an ${recipient} senden?`,
      success: `Bestätigungsmail an ${recipient} verschickt.`,
      call: () =>
        unwrap(
          client.POST("/api/members/waiters/{waiter_id}/request-mail-confirmation", {
            params: { path: { waiter_id: waiter.id }, query: { rerequest: true } },
          }),
        ),
    },
    {
      label: "Bestätigungsmail nur an offene Adressen",
      question: `Bestätigungsmail nur an noch unbestätigte Adressen von ${waiter.name} senden?`,
      success: "Offene Bestätigungen erneut angefordert.",
      call: () =>
        unwrap(
          client.POST("/api/members/waiters/{waiter_id}/request-mail-confirmation", {
            params: { path: { waiter_id: waiter.id }, query: { rerequest: false } },
          }),
        ),
    },
  ];

  return (
    <Menu label="Erinnerungen">
      {actions.map((a) => (
        <Button
          key={a.label}
          type="button"
          variant="ghost"
          busy={run.isPending}
          onClick={async () => {
            if (await confirm({ title: a.label, message: a.question, confirmLabel: "Senden" }))
              run.mutate(a);
          }}
        >
          {a.label}
        </Button>
      ))}
    </Menu>
  );
}

/** "In Gruppe einladen": pick a group, edit the invitation text, then send. */
function WaiterInvite({ waiter }: { waiter: WaiterOut }) {
  const toast = useToast();
  const [open, setOpen] = useState(false);
  const [groupId, setGroupId] = useState<string>("");
  const [text, setText] = useState("");
  // A group without a contact email needs an explicit acknowledgement (#264);
  // the API refuses with a 422 on ``confirm_without_contact_email`` otherwise.
  const [confirmed, setConfirmed] = useState(false);
  const [serverWarning, setServerWarning] = useState<string | null>(null);

  const groupsQuery = useGroups({ enabled: open });
  const groups = groupsQuery.data ?? [];
  const group = groups.find((x) => String(x.id) === groupId);
  // The API's text, the same one the invite endpoint refuses with.
  const contactWarning = serverWarning ?? group?.missing_contact_email_warning ?? null;
  const missingContact = contactWarning !== null;

  const mutation = useApiMutation<WaiterOut, void>(
    () =>
      unwrap(
        client.POST("/api/members/waiters/{waiter_id}/invite", {
          params: { path: { waiter_id: waiter.id } },
          body: {
            group_id: Number(groupId),
            text: text || null,
            confirm_without_contact_email: missingContact && confirmed,
          },
        }),
      ),
    {
      invalidate: [["waiters"], ["waiters", waiter.id]],
      onSuccess: () => {
        toast.success("Einladung versendet.");
        close();
      },
      onError: (e: Error) => {
        const warning =
          e instanceof ApiError ? e.fieldErrors.confirm_without_contact_email?.[0] : undefined;
        if (warning) {
          // The group lost its contact email after the list was loaded: ask now.
          setServerWarning(warning);
          setConfirmed(false);
        } else toast.error(e.message);
      },
    },
  );

  // Prefill the editable invitation text with the selected group's template.
  // `v` always comes from this same `groups` list via the Select's own
  // options, so the lookup always finds its group, and GroupOut.invitation_text_template
  // is a required string (default ""), never null — there is no missing-value case to fall back for.
  function selectGroup(v: string) {
    setGroupId(v);
    const g = groups.find((x) => String(x.id) === v)!;
    setText(g.invitation_text_template);
    setConfirmed(false);
    setServerWarning(null);
  }

  function close() {
    setOpen(false);
    setGroupId("");
    setText("");
    setConfirmed(false);
    setServerWarning(null);
  }


  // Inviting, like the reminders, is offered as the waiter's `permissions` allow it.
  if (!allows(waiter, "invite")) return null;
  return (
    <>
      <Button type="button" variant="ghost" onClick={() => setOpen(true)}>
        In Gruppe einladen
      </Button>
      {open && (
        <Modal title="In Gruppe einladen" onClose={close}>
          <div className="stack">
            <QueryBoundary query={groupsQuery} empty="Keine Gruppen verfügbar.">
              {(gs: GroupOut[]) => (
                <>
                  <Field label="Gruppe">
                    <Select
                      value={groupId}
                      onChange={selectGroup}
                      options={gs.map((g) => ({ value: g.id, label: g.name }))}
                      placeholder="Gruppe wählen …"
                    />
                  </Field>
                  {missingContact && (
                    <>
                      <p className="notice" role="alert">
                        {contactWarning}
                      </p>
                      <label className="checkbox-row">
                        <input
                          type="checkbox"
                          checked={confirmed}
                          onChange={(e) => setConfirmed(e.target.checked)}
                        />
                        Ich habe den Hinweis gelesen und möchte ohne Kontakt-E-Mail-Adresse
                        einladen.
                      </label>
                    </>
                  )}
                  {groupId !== "" && (
                    <Field label="Einladungstext" hint="Wird an die Bewerber*in gesendet.">
                      <textarea rows={12} value={text} onChange={(e) => setText(e.target.value)} />
                    </Field>
                  )}
                </>
              )}
            </QueryBoundary>
            <div className="row-actions">
              <Button
                type="button"
                busy={mutation.isPending}
                // Disabled without a group, so the click handler never fires without one.
                disabled={!groupId || (missingContact && !confirmed)}
                onClick={() => mutation.mutate()}
              >
                Einladen
              </Button>
              <Button type="button" variant="ghost" onClick={close}>
                Abbrechen
              </Button>
            </div>
          </div>
        </Modal>
      )}
    </>
  );
}

/**
 * "Direkt als Anmeldung übernehmen" (#265): the applicant becomes an
 * unconfirmed registration in the chosen group, without invitation, form or
 * mail. What the waiting list does not collect is filled in on the registration.
 */
function WaiterPromote({ waiter }: { waiter: WaiterOut }) {
  const navigate = useNavigate();
  const toast = useToast();
  const [open, setOpen] = useState(false);
  const [groupId, setGroupId] = useState<string>("");

  const groupsQuery = useGroups({ enabled: open });

  const mutation = useApiMutation<MemberOut, void>(
    () =>
      unwrap(
        client.POST("/api/members/waiters/{waiter_id}/promote", {
          params: { path: { waiter_id: waiter.id } },
          body: { group_id: Number(groupId) },
        }),
      ),
    {
      invalidate: [["waiters"], ["registrations"]],
      onSuccess: (registration) => {
        toast.success("Als Registrierung übernommen.");
        // Land on the registration to complete it, where the caller may.
        navigate(
          allows(registration, "change")
            ? `/kompass/registrations/${registration.id}`
            : "/kompass/waiters",
        );
      },
      onError: (e: Error) => toast.error(e.message),
    },
  );

  function close() {
    setOpen(false);
    setGroupId("");
  }

  if (!allows(waiter, "promote")) return null;
  return (
    <>
      <Button type="button" variant="ghost" onClick={() => setOpen(true)}>
        Direkt als Anmeldung übernehmen
      </Button>
      {open && (
        <Modal title="Direkt als Anmeldung übernehmen" onClose={close}>
          <div className="stack">
            <p>
              {waiter.name} wird ohne Einladung und ohne Anmeldeformular als unbestätigte
              Registrierung in die gewählte Gruppe übernommen und von der Warteliste entfernt. Es
              wird keine E-Mail verschickt.
            </p>
            <p className="notice">
              Adresse, Telefonnummer und den unterschriebenen Anmeldebogen fehlen danach noch; bitte
              ergänze sie in der Registrierung, bevor du sie bestätigst.
            </p>
            <QueryBoundary query={groupsQuery} empty="Keine Gruppen verfügbar.">
              {(gs: GroupOut[]) => (
                <Field label="Gruppe">
                  <Select
                    value={groupId}
                    onChange={setGroupId}
                    options={gs.map((g) => ({ value: g.id, label: g.name }))}
                    placeholder="Gruppe wählen …"
                  />
                </Field>
              )}
            </QueryBoundary>
            <div className="row-actions">
              <Button
                type="button"
                busy={mutation.isPending}
                disabled={!groupId}
                onClick={() => mutation.mutate()}
              >
                Übernehmen
              </Button>
              <Button type="button" variant="ghost" onClick={close}>
                Abbrechen
              </Button>
            </div>
          </div>
        </Modal>
      )}
    </>
  );
}
