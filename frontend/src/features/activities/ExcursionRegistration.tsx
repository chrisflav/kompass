import { useMemo, useState } from "react";

import { ApiError, client, unwrap } from "../../api/http";
import { usePermissions } from "../../api/me";
import { useApiMutation, useApiQuery } from "../../api/hooks";
import { useMemberRefs, useRecipientGroups } from "../../api/queries";
import {
  Badge,
  Button,
  DataTable,
  Field,
  formatDateTime,
  MultiSelect,
  QueryBoundary,
  useConfirmDialog,
  useToast,
} from "../../components/ui";
import { SingleSelect } from "../mailer/selects";
import { useTemplates } from "../mailer/templates";
import { fromDatetimeLocal, toDatetimeLocal } from "./_controls";
import type { components } from "../../api/schema";

type RegistrationSettingsOut = components["schemas"]["RegistrationSettingsOut"];
type RegistrationSettingsIn = components["schemas"]["RegistrationSettingsIn"];
type InvitationOut = components["schemas"]["InvitationOut"];
type InviteIn = components["schemas"]["InviteIn"];
type InviteOut = components["schemas"]["InviteOut"];

const STATUS: Record<InvitationOut["status"], { label: string; tone: "warning" | "success" | "neutral" }> = {
  pending: { label: "Offen", tone: "warning" },
  registered: { label: "Angemeldet", tone: "success" },
  declined: { label: "Abgesagt", tone: "neutral" },
};

/**
 * The excursion's "Anmeldung" tab (#120): the settings of the registration by
 * personal link, inviting members with a template, and the invitations with
 * their status. Shown to whoever may change the excursion, the guard of every
 * route it calls (`guard_change_excursion`).
 */
export function ExcursionRegistrationTab({ excursionId }: { excursionId: number }) {
  const key = ["excursions", excursionId, "registration"];
  const settings = useApiQuery(key, () =>
    unwrap(
      client.GET("/api/members/excursions/{excursion_id}/registration", {
        params: { path: { excursion_id: excursionId } },
      }),
    ),
  );
  const [templateId, setTemplateId] = useState<number | null>(null);
  return (
    <div className="stack">
      <QueryBoundary query={settings}>
        {(data: RegistrationSettingsOut) => (
          <SettingsForm excursionId={excursionId} settings={data} settingsKey={key} />
        )}
      </QueryBoundary>
      <InviteForm excursionId={excursionId} templateId={templateId} setTemplateId={setTemplateId} />
      <InvitationsList excursionId={excursionId} templateId={templateId} />
    </div>
  );
}

function SettingsForm({
  excursionId,
  settings,
  settingsKey,
}: {
  excursionId: number;
  settings: RegistrationSettingsOut;
  settingsKey: unknown[];
}) {
  const toast = useToast();
  const [form, setForm] = useState<RegistrationSettingsIn>({
    open: settings.open,
    deadline: settings.deadline ?? null,
    capacity: settings.capacity ?? null,
    question: settings.question,
    consent_text: settings.consent_text,
  });
  const [errors, setErrors] = useState<Record<string, string[]>>({});
  const save = useApiMutation(
    (body: RegistrationSettingsIn) =>
      unwrap(
        client.PUT("/api/members/excursions/{excursion_id}/registration", {
          params: { path: { excursion_id: excursionId } },
          body,
        }),
      ),
    {
      invalidate: [settingsKey],
      onSuccess: () => {
        setErrors({});
        toast.success("Anmeldung gespeichert.");
      },
      onError: (err: Error) => {
        setErrors(err instanceof ApiError ? err.fieldErrors : {});
        toast.error(err.message);
      },
    },
  );
  const fieldError = (field: string) =>
    errors[field]?.map((message) => (
      <span key={message} className="field-error">
        {message}
      </span>
    ));

  return (
    // Not a <form>: the tab renders inside the excursion's. Enter in a field
    // saves these settings instead of submitting the excursion.
    <div
      className="stack"
      onKeyDown={(e) => {
        if (e.key === "Enter" && e.target instanceof HTMLInputElement) {
          e.preventDefault();
          save.mutate(form);
        }
      }}
    >
      <h3 style={{ margin: 0 }}>Einstellungen</h3>
      <p>
        {settings.open ? <Badge tone="success">Geöffnet</Badge> : <Badge>Geschlossen</Badge>}{" "}
        Anmeldeschluss {formatDateTime(settings.effective_deadline)} ·{" "}
        {settings.registered}
        {settings.capacity != null && ` von ${settings.capacity}`} angemeldet
        {settings.full && (
          <>
            {" "}
            <Badge tone="warning">Ausgebucht</Badge>
          </>
        )}
      </p>
      <label>
        <input
          type="checkbox"
          checked={form.open}
          onChange={(e) => setForm({ ...form, open: e.target.checked })}
        />{" "}
        Anmeldung geöffnet
      </label>
      <Field
        label="Anmeldeschluss"
        hint="Leer: Beginn der Ausfahrt. Höchstens ihr Ende."
      >
        <input
          type="datetime-local"
          value={toDatetimeLocal(form.deadline)}
          onChange={(e) => setForm({ ...form, deadline: fromDatetimeLocal(e.target.value) })}
        />
      </Field>
      {fieldError("deadline")}
      <Field label="Höchstzahl Teilnehmende" hint="Leer: keine Grenze.">
        <input
          type="number"
          min={0}
          value={form.capacity ?? ""}
          onChange={(e) =>
            setForm({ ...form, capacity: e.target.value === "" ? null : Number(e.target.value) })
          }
        />
      </Field>
      {fieldError("capacity")}
      <Field label="Frage" hint="Wird bei der Anmeldung gestellt. Leer: keine Frage.">
        <input
          maxLength={200}
          value={form.question}
          onChange={(e) => setForm({ ...form, question: e.target.value })}
        />
      </Field>
      {fieldError("question")}
      <Field
        label="Einverständnis"
        hint="Text eines Kästchens, das zum Anmelden angekreuzt werden muss, z. B. das Einverständnis der Eltern. Ersetzt nicht die unterschriebene Erklärung. Leer: kein Kästchen."
      >
        <textarea
          rows={2}
          value={form.consent_text}
          onChange={(e) => setForm({ ...form, consent_text: e.target.value })}
        />
      </Field>
      {fieldError("consent_text")}
      <div className="row-actions">
        <Button busy={save.isPending} onClick={() => save.mutate(form)}>
          Speichern
        </Button>
      </div>
    </div>
  );
}

function countsText(counts: InviteOut): string {
  const parts = [`${counts.invited} neu einzuladen`];
  if (counts.already_invited) parts.push(`${counts.already_invited} schon eingeladen`);
  if (counts.skipped)
    parts.push(
      `${counts.skipped} ohne Newsletter oder Adresse (${counts.skipped_members
        .map((m) => m.name)
        .join(", ")})`,
    );
  return parts.join(", ");
}

function InviteForm({
  excursionId,
  templateId,
  setTemplateId,
}: {
  excursionId: number;
  templateId: number | null;
  setTemplateId: (id: number | null) => void;
}) {
  const toast = useToast();
  const confirm = useConfirmDialog();
  const { capable } = usePermissions();
  const mayUseNoteLists = capable("view_note_lists");
  const [groups, setGroups] = useState<number[]>([]);
  const [members, setMembers] = useState<number[]>([]);
  const [notelist, setNotelist] = useState<number | null>(null);
  const [search, setSearch] = useState<string | null>(null);
  const [names, setNames] = useState(new Map<number, string>());

  // The groups the server accepts: those whose members the user may list.
  const groupsQuery = useRecipientGroups();
  const refs = useMemberRefs(search ?? "", { excursion_id: excursionId }, { enabled: search !== null });
  const noteLists = useApiQuery(["note-lists"], () => unwrap(client.GET("/api/members/note-lists")), {
    enabled: mayUseNoteLists,
  });
  const templates = useTemplates({ context_kind: "excursion_invitation" });
  const memberOptions = useMemo(
    () => (refs.data ?? []).map((m) => ({ value: m.id, label: m.name })),
    [refs.data],
  );

  const invite = useApiMutation(
    (body: InviteIn) =>
      unwrap(
        client.POST("/api/members/excursions/{excursion_id}/invitations", {
          params: { path: { excursion_id: excursionId } },
          body,
        }),
      ),
    {
      invalidate: [
        ["excursions", excursionId, "invitations"],
        ["excursions", excursionId, "registration"],
      ],
    },
  );

  const empty = groups.length === 0 && members.length === 0 && notelist === null;

  async function run() {
    const body = { recipients: { groups, members, notelist }, template_id: templateId };
    try {
      const counts = await invite.mutateAsync({ ...body, dry_run: true });
      if (counts.invited === 0) {
        toast.error(`Niemand neu einzuladen: ${countsText(counts)}.`);
        return;
      }
      if (
        !(await confirm({
          title: "Einladen",
          message: `${countsText(counts)}. Einladungen jetzt senden?`,
          confirmLabel: "Einladen",
        }))
      )
        return;
      const sent = await invite.mutateAsync({ ...body, dry_run: false });
      toast.success(`${sent.invited} Einladungen werden gesendet.`);
      setGroups([]);
      setMembers([]);
      setNotelist(null);
    } catch (err) {
      toast.error((err as Error).message);
    }
  }

  return (
    <div className="stack">
      <h3 style={{ margin: 0 }}>Einladen</h3>
      <Field label="Gruppen" group>
        <MultiSelect
          options={(groupsQuery.data ?? []).map((g) => ({ value: g.id, label: g.name }))}
          selected={groups}
          onChange={setGroups}
          placeholder="Gruppe hinzufügen"
        />
      </Field>
      <Field label="Mitglieder" group>
        <MultiSelect
          options={memberOptions}
          selected={members}
          loading={refs.isLoading}
          onSearch={setSearch}
          names={names}
          onChange={(next) => {
            setNames(new Map([...names, ...memberOptions.map((o) => [o.value, o.label] as const)]));
            setMembers(next);
          }}
          placeholder="Mitglied hinzufügen"
        />
      </Field>
      {mayUseNoteLists && (
        <Field label="Notizliste">
          <SingleSelect
            options={(noteLists.data ?? []).map((n) => ({ value: n.id, label: n.title }))}
            value={notelist}
            onChange={setNotelist}
            placeholder="Keine Notizliste"
          />
        </Field>
      )}
      <Field label="Vorlage" hint="Leer: die gemeinsame Standardvorlage.">
        <SingleSelect
          options={(templates.data ?? []).map((t) => ({ value: t.id, label: t.name }))}
          value={templateId}
          onChange={setTemplateId}
          placeholder="Standardvorlage"
        />
      </Field>
      <div className="row-actions">
        <Button disabled={empty} busy={invite.isPending} onClick={run}>
          Einladen…
        </Button>
      </div>
    </div>
  );
}

function InvitationsList({
  excursionId,
  templateId,
}: {
  excursionId: number;
  templateId: number | null;
}) {
  const toast = useToast();
  const confirm = useConfirmDialog();
  const invalidate = [
    ["excursions", excursionId, "invitations"],
    ["excursions", excursionId, "registration"],
  ];
  const query = useApiQuery(["excursions", excursionId, "invitations"], () =>
    unwrap(
      client.GET("/api/members/excursions/{excursion_id}/invitations", {
        params: { path: { excursion_id: excursionId } },
      }),
    ),
  );
  const resend = useApiMutation(
    (invitation: InvitationOut) =>
      unwrap(
        client.POST("/api/members/excursion-invitations/{invitation_id}/resend", {
          params: { path: { invitation_id: invitation.id } },
          body: { template_id: templateId },
        }),
      ),
    {
      invalidate,
      onSuccess: (_data, invitation) =>
        toast.success(`Einladung an ${invitation.member.name} wird erneut gesendet.`),
      onError: (err: Error) => toast.error(err.message),
    },
  );
  const revoke = useApiMutation(
    (invitation: InvitationOut) =>
      unwrap(
        client.DELETE("/api/members/excursion-invitations/{invitation_id}", {
          params: { path: { invitation_id: invitation.id } },
        }),
      ),
    {
      invalidate,
      onSuccess: (_data, invitation) =>
        toast.success(`Einladung an ${invitation.member.name} widerrufen.`),
      onError: (err: Error) => toast.error(err.message),
    },
  );

  return (
    <div className="stack">
      <h3 style={{ margin: 0 }}>Einladungen</h3>
      <QueryBoundary query={query}>
        {(rows: InvitationOut[]) => (
          <DataTable
            rows={rows}
            rowKey={(row) => row.id}
            empty="Noch niemand eingeladen."
            columns={[
              { header: "Mitglied", cell: (row) => row.member.name },
              {
                header: "Status",
                cell: (row) => <Badge tone={STATUS[row.status].tone}>{STATUS[row.status].label}</Badge>,
              },
              { header: "Gesendet", cell: (row) => formatDateTime(row.sent_at) },
              { header: "Geantwortet", cell: (row) => formatDateTime(row.responded_at) },
              { header: "Antwort", cell: (row) => row.answer || "—" },
              { header: "Einverständnis", cell: (row) => formatDateTime(row.consent_at) },
              {
                header: "",
                className: "inline-actions",
                cell: (row) => (
                  <>
                    <Button
                      variant="ghost"
                      aria-label={`Einladung an ${row.member.name} erneut senden`}
                      onClick={() => resend.mutate(row)}
                    >
                      Erneut senden
                    </Button>
                    <Button
                      variant="danger"
                      aria-label={`Einladung an ${row.member.name} widerrufen`}
                      onClick={async () => {
                        if (
                          await confirm({
                            message: `Einladung an ${row.member.name} widerrufen? Der Link funktioniert dann nicht mehr.`,
                            danger: true,
                            confirmLabel: "Widerrufen",
                          })
                        )
                          revoke.mutate(row);
                      }}
                    >
                      Widerrufen
                    </Button>
                  </>
                ),
              },
            ]}
          />
        )}
      </QueryBoundary>
    </div>
  );
}
