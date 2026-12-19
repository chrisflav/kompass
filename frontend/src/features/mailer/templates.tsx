import { type Dispatch, Fragment, type SetStateAction, useMemo, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";

import { ApiError, client, unwrap } from "../../api/http";
import { allows, usePermissions } from "../../api/me";
import { useApiMutation, useApiQuery } from "../../api/hooks";
import { useExcursions, useRecipientGroups } from "../../api/queries";
import { ListToolbar, useListView, type ListViewConfig } from "../../components/list";
import { useUnloadWarning } from "../../components/unsavedChanges";
import {
  Badge,
  Button,
  DataTable,
  EmptyState,
  Field,
  PageHeader,
  QueryBoundary,
  type Crumb,
  useConfirmDialog,
  useToast,
} from "../../components/ui";
import type { components } from "../../api/schema";
import { type Option, SingleSelect } from "./selects";
import { SUBJECT_MAX_LENGTH, SubjectCounter, subjectTooLong } from "./subject";

type MailTemplateOut = components["schemas"]["MailTemplateOut"];
type MailTemplateIn = components["schemas"]["MailTemplateIn"];
type MessageIn = components["schemas"]["MessageIn"];
export type ContextKind = MailTemplateOut["context_kind"];

/** Every template query: the picker's, the list's and each template. */
const TEMPLATES_KEY = ["mailer", "templates"];

/** The context kinds by their German name, as `MailTemplate.CONTEXT_KINDS`. */
const KIND_LABELS: Record<ContextKind, string> = {
  none: "Ohne Bezug",
  excursion: "Ausfahrt",
  group: "Gruppe",
  excursion_invitation: "Einladung zur Ausfahrt",
};

/** Which object a template of `kind` is filled in from, if any. */
function objectOf(kind: ContextKind): "excursion" | "group" | null {
  if (kind === "group") return "group";
  if (kind === "none") return null;
  return "excursion";
}

/** The templates the caller may use (shared and own), optionally of one kind. */
export function useTemplates(query: { context_kind?: ContextKind; archived?: boolean; others?: boolean }) {
  return useApiQuery([...TEMPLATES_KEY, "list", query], () =>
    unwrap(client.GET("/api/mailer/templates", { params: { query } })),
  );
}

/** Fill in the object's placeholders; `{prename}`/`{name}` stay for the recipient. */
function renderTemplate(template: MailTemplateOut, objectId: number | null) {
  const body =
    objectOf(template.context_kind) === "group"
      ? { group_id: objectId }
      : { excursion_id: objectId };
  return unwrap(
    client.POST("/api/mailer/templates/{template_id}/render", {
      params: { path: { template_id: template.id } },
      body,
    }),
  );
}

/**
 * A searchable select to fill a template in from: the excursions the user may
 * list, or the groups they may address (the composer's recipient groups, the
 * same the render endpoint accepts).
 */
function ObjectSelect({
  of,
  value,
  onChange,
}: {
  of: "excursion" | "group";
  value: number | null;
  onChange: (next: number | null) => void;
}) {
  const excursions = useExcursions({ enabled: of === "excursion" });
  const groups = useRecipientGroups({ enabled: of === "group" });
  const options: Option[] =
    of === "excursion"
      ? (excursions.data ?? []).map((e) => ({ value: e.id, label: `${e.code} · ${e.name}` }))
      : (groups.data ?? []).map((g) => ({ value: g.id, label: g.name }));
  return (
    <SingleSelect
      options={options}
      value={value}
      onChange={onChange}
      placeholder={of === "excursion" ? "Ausfahrt wählen…" : "Gruppe wählen…"}
    />
  );
}

/* --- list ---------------------------------------------------------------- */

export function TemplatesList() {
  const { capable, loaded } = usePermissions();
  const navigate = useNavigate();
  const manager = capable("manage_mail_templates");
  // Managers may also look at everybody's personal templates; archived ones
  // are hidden from the picker, and here only on request.
  const [others, setOthers] = useState(false);
  const [archived, setArchived] = useState(false);
  const query = useTemplates({ archived, others: others && manager });
  const rows = query.data ?? [];

  const config: ListViewConfig<MailTemplateOut> = useMemo(
    () => ({
      search: (t) => [t.name, t.subject],
      filters: [
        {
          key: "kind",
          label: "Bezug",
          options: Object.entries(KIND_LABELS).map(([value, label]) => ({ value, label })),
          match: (t, v) => t.context_kind === v,
        },
        {
          key: "shared",
          label: "Freigabe",
          options: [
            { value: "yes", label: "Geteilt" },
            { value: "no", label: "Persönlich" },
          ],
          match: (t, v) => (v === "yes") === t.shared,
        },
      ],
      sort: {
        name: (t) => t.name,
        kind: (t) => KIND_LABELS[t.context_kind],
      },
      defaultSort: { key: "name", dir: "asc" },
    }),
    [],
  );
  const view = useListView(rows, config);

  if (!loaded) return null;
  if (!capable("create_message")) {
    return (
      <div>
        <PageHeader breadcrumbs={[{ label: "Vorlagen" }]} />
        <EmptyState>Du darfst keine Nachrichten verfassen.</EmptyState>
      </div>
    );
  }

  return (
    <div>
      <PageHeader
        breadcrumbs={[{ label: "Vorlagen" }]}
        subtitle={`${view.rows.length} / ${view.total}`}
        actions={
          <Button onClick={() => navigate("/kompass/mailer/templates/new")}>Neue Vorlage</Button>
        }
      />
      <ListToolbar view={view} />
      <div className="list-window">
        <label>
          <input
            type="checkbox"
            checked={archived}
            onChange={(e) => setArchived(e.target.checked)}
          />{" "}
          Archivierte zeigen
        </label>
        {manager && (
          <label>
            <input type="checkbox" checked={others} onChange={(e) => setOthers(e.target.checked)} />{" "}
            Persönliche Vorlagen anderer zeigen
          </label>
        )}
      </div>
      <QueryBoundary query={query} empty="Keine Vorlagen vorhanden.">
        {() => (
          <DataTable
            rows={view.rows}
            rowKey={(t) => t.id}
            onRowClick={(t) => navigate(`/kompass/mailer/templates/${t.id}`)}
            sort={view.sort}
            onSort={view.toggleSort}
            columns={[
              {
                header: "Name",
                cell: (t) => (
                  <>
                    {t.name} {t.archived && <Badge>Archiviert</Badge>}
                  </>
                ),
                sortKey: "name",
              },
              { header: "Betreff", cell: (t) => t.subject },
              { header: "Bezug", cell: (t) => KIND_LABELS[t.context_kind], sortKey: "kind" },
              {
                header: "Freigabe",
                cell: (t) =>
                  t.shared ? <Badge tone="info">Geteilt</Badge> : <Badge>Persönlich</Badge>,
              },
              { header: "Erstellt von", cell: (t) => t.created_by?.name ?? "—" },
            ]}
          />
        )}
      </QueryBoundary>
    </div>
  );
}

/* --- editor -------------------------------------------------------------- */

const NEW_TEMPLATE: MailTemplateIn = {
  name: "",
  subject: "",
  body: "",
  context_kind: "none",
  shared: false,
  archived: false,
};

/** `/mailer/templates/new` and `/mailer/templates/:id`. */
export function TemplateEditorPage() {
  const { id } = useParams();
  const { capable, loaded } = usePermissions();
  const templateId = id === "new" ? null : Number(id);
  const query = useApiQuery(
    [...TEMPLATES_KEY, templateId],
    () =>
      unwrap(
        client.GET("/api/mailer/templates/{template_id}", {
          params: { path: { template_id: templateId as number } },
        }),
      ),
    { enabled: templateId !== null && capable("create_message") },
  );
  if (!loaded) return null;
  if (!capable("create_message")) {
    return (
      <div>
        <PageHeader breadcrumbs={[{ label: "Vorlagen", to: "/kompass/mailer/templates" }]} />
        <EmptyState>Du darfst keine Nachrichten verfassen.</EmptyState>
      </div>
    );
  }
  if (templateId === null) return <TemplateEditor template={null} />;
  return (
    <QueryBoundary query={query}>
      {(template: MailTemplateOut) => <TemplateEditor key={template.id} template={template} />}
    </QueryBoundary>
  );
}

function TemplateEditor({ template }: { template: MailTemplateOut | null }) {
  const navigate = useNavigate();
  const toast = useToast();
  const confirm = useConfirmDialog();
  const { capable } = usePermissions();
  const [form, setForm] = useState<MailTemplateIn>(() =>
    template
      ? {
          name: template.name,
          subject: template.subject,
          body: template.body,
          context_kind: template.context_kind,
          shared: template.shared,
          archived: template.archived,
        }
      : NEW_TEMPLATE,
  );
  // What was loaded or last saved; input that differs from it is unsaved.
  const [savedForm, setSavedForm] = useState(form);
  const dirty = (Object.keys(form) as (keyof MailTemplateIn)[]).some(
    (key) => form[key] !== savedForm[key],
  );
  // As in the composer: closing or reloading the tab asks first.
  useUnloadWarning(dirty);

  async function requestBack() {
    if (dirty && !(await confirm("Änderungen verwerfen?"))) return;
    navigate("/kompass/mailer/templates");
  }
  const [fieldErrors, setFieldErrors] = useState<Record<string, string[]>>({});
  const editable = template === null || allows(template, "change");
  // A shared template is everybody's, so only `mail_templates.manage` makes one;
  // whoever may change a shared one has it already.
  const mayShare = capable("manage_mail_templates");

  const save = useApiMutation(
    // The whole template goes on every write, `archived` included: the API
    // defaults a missing field, which would quietly bring an archived one back.
    (body: MailTemplateIn) =>
      unwrap(
        template === null
          ? client.POST("/api/mailer/templates", { body })
          : client.PUT("/api/mailer/templates/{template_id}", {
              params: { path: { template_id: template.id } },
              body,
            }),
      ),
    {
      invalidate: [TEMPLATES_KEY],
      onSuccess: (saved, body) => {
        setSavedForm(body);
        toast.success("Vorlage gespeichert.");
        if (template === null) navigate(`/kompass/mailer/templates/${saved.id}`);
      },
      onError: (err: Error) => {
        if (err instanceof ApiError) setFieldErrors(err.fieldErrors);
        toast.error(err.message);
      },
    },
  );
  const removal = useApiMutation(
    () =>
      unwrap(
        client.DELETE("/api/mailer/templates/{template_id}", {
          params: { path: { template_id: (template as MailTemplateOut).id } },
        }),
      ),
    {
      invalidate: [TEMPLATES_KEY],
      onSuccess: () => {
        toast.success("Vorlage entfernt.");
        navigate("/kompass/mailer/templates");
      },
      onError: (err: Error) => toast.error(err.message),
    },
  );

  const crumbs: Crumb[] = [
    { label: "Vorlagen", to: "/kompass/mailer/templates" },
    { label: template?.name || "Neue Vorlage" },
  ];
  const errorOf = (field: string) =>
    fieldErrors[field]?.length ? <div className="field-error">{fieldErrors[field].join(" ")}</div> : null;

  return (
    <form
      onSubmit={(e) => {
        e.preventDefault();
        setFieldErrors({});
        save.mutate(form);
      }}
    >
      <PageHeader
        breadcrumbs={crumbs}
        actions={
          <>
            <Button
              type="button"
              variant="ghost"
              onClick={requestBack}
            >
              Zurück
            </Button>
            {template !== null && allows(template, "delete") && (
              <Button
                type="button"
                variant="danger"
                busy={removal.isPending}
                onClick={async () => {
                  if (
                    await confirm({
                      message:
                        "Vorlage löschen? Wurden schon Nachrichten aus ihr erstellt, wird sie stattdessen archiviert.",
                      danger: true,
                      confirmLabel: "Löschen",
                    })
                  )
                    removal.mutate(undefined);
                }}
              >
                Löschen
              </Button>
            )}
            {editable && (
              <Button type="submit" busy={save.isPending}>
                Speichern
              </Button>
            )}
          </>
        }
      />
      <div className="template-editor">
        <fieldset className="stack" disabled={!editable}>
          <Field label="Name" hint="Erscheint in der Auswahl beim Verfassen.">
            <input
              value={form.name}
              maxLength={80}
              required
              onChange={(e) => setForm({ ...form, name: e.target.value })}
            />
            {errorOf("name")}
          </Field>
          <Field label="Bezug" hint="Woraus die Platzhalter beim Verfassen gefüllt werden.">
            <select
              value={form.context_kind}
              onChange={(e) => setForm({ ...form, context_kind: e.target.value as ContextKind })}
            >
              {Object.entries(KIND_LABELS).map(([value, label]) => (
                <option key={value} value={value}>
                  {label}
                </option>
              ))}
            </select>
            {errorOf("context_kind")}
          </Field>
          <Field label="Betreff">
            <input
              aria-label="Betreff"
              value={form.subject}
              required
              onChange={(e) => setForm({ ...form, subject: e.target.value })}
            />
            <SubjectCounter subject={form.subject} />
            {errorOf("subject")}
          </Field>
          <Field label="Text">
            <textarea
              rows={14}
              value={form.body}
              required
              onChange={(e) => setForm({ ...form, body: e.target.value })}
            />
            {errorOf("body")}
          </Field>
          {(mayShare || form.shared) && (
            <label>
              <input
                type="checkbox"
                checked={form.shared}
                disabled={!mayShare}
                onChange={(e) => setForm({ ...form, shared: e.target.checked })}
              />{" "}
              Geteilt (für alle, die Nachrichten verfassen)
            </label>
          )}
          {template !== null && (
            <label>
              <input
                type="checkbox"
                checked={form.archived}
                onChange={(e) => setForm({ ...form, archived: e.target.checked })}
              />{" "}
              Archiviert (nicht mehr zur Auswahl)
            </label>
          )}
        </fieldset>
        <aside className="stack">
          <PlaceholderHelp kind={form.context_kind} />
          {template !== null && <TemplatePreview template={template} />}
        </aside>
      </div>
    </form>
  );
}

/** The registry's placeholders for `kind`, as the server checks them on save. */
function PlaceholderHelp({ kind }: { kind: ContextKind }) {
  const query = useApiQuery([...TEMPLATES_KEY, "placeholders"], () =>
    unwrap(client.GET("/api/mailer/templates/placeholders")),
  );
  const entry = query.data?.find((k) => k.context_kind === kind);
  return (
    <section aria-label="Platzhalter">
      <h3>Platzhalter</h3>
      <QueryBoundary query={query}>
        {() => (
          <>
            <p className="muted small">
              In Betreff und Text einsetzbar. Andere Namen in geschweiften Klammern lehnt das
              Speichern ab.
            </p>
            <dl>
              {(entry?.placeholders ?? []).map((p) => (
                <Fragment key={p.name}>
                  <dt>
                    <code>{`{${p.name}}`}</code>
                  </dt>
                  <dd>{p.label}</dd>
                </Fragment>
              ))}
            </dl>
          </>
        )}
      </QueryBoundary>
    </section>
  );
}

/**
 * The saved template filled in from a sample excursion or group, as the
 * composer would take it; the recipient's placeholders stay as they are.
 */
function TemplatePreview({ template }: { template: MailTemplateOut }) {
  const toast = useToast();
  const of = objectOf(template.context_kind);
  const [objectId, setObjectId] = useState<number | null>(null);
  const preview = useApiMutation(() => renderTemplate(template, objectId), {
    onError: (err: Error) => toast.error(err.message),
  });
  return (
    <section aria-label="Vorschau">
      <h3>Vorschau</h3>
      <p className="muted small">Zeigt die gespeicherte Fassung.</p>
      {of && (
        <Field label={of === "excursion" ? "Beispiel-Ausfahrt" : "Beispiel-Gruppe"} group>
          <ObjectSelect of={of} value={objectId} onChange={setObjectId} />
        </Field>
      )}
      <Button
        type="button"
        variant="ghost"
        busy={preview.isPending}
        disabled={of !== null && objectId === null}
        onClick={() => preview.mutate(undefined)}
      >
        Vorschau anzeigen
      </Button>
      {preview.data && (
        <div className="template-preview">
          <strong>{preview.data.subject}</strong>
          <p style={{ whiteSpace: "pre-wrap" }}>{preview.data.body}</p>
        </div>
      )}
    </section>
  );
}

/* --- composer picker ----------------------------------------------------- */

/**
 * The composer's "Vorlage" row: choose a template, the excursion or group it is
 * filled in from (taken from the recipients when the message goes to exactly
 * one), and put the result into the draft. The draft is the user's from there;
 * the message only records which template it came from.
 */
export function TemplatePicker({
  kind,
  form,
  setForm,
}: {
  /** Only templates of this kind, as from an excursion's "Mail an Teilnehmende". */
  kind?: ContextKind;
  form: MessageIn;
  setForm: Dispatch<SetStateAction<MessageIn>>;
}) {
  const toast = useToast();
  const confirm = useConfirmDialog();
  const templates = useTemplates(kind ? { context_kind: kind } : {});
  const [templateId, setTemplateId] = useState<number | null>(null);
  // `undefined` until the user picks or clears the object: until then it is
  // taken from the recipients, after that their choice stands, "none" included.
  const [objectId, setObjectId] = useState<number | null | undefined>(undefined);
  const template = templates.data?.find((t) => t.id === templateId) ?? null;
  const of = template ? objectOf(template.context_kind) : null;
  const fromRecipients =
    of === "excursion"
      ? (form.to_freizeit ?? null)
      : of === "group" && form.to_groups.length === 1
        ? form.to_groups[0]
        : null;
  const object = objectId === undefined ? fromRecipients : objectId;

  const apply = useApiMutation(
    (t: MailTemplateOut) => renderTemplate(t, object),
    {
      onSuccess: (rendered, t) => {
        // A rendered subject can be longer than its template's (design 2.2):
        // it is kept whole, and the counter under it asks for a shorter one.
        if (subjectTooLong(rendered.subject))
          toast.error(
            `Der Betreff ist länger als ${SUBJECT_MAX_LENGTH} Zeichen. Bitte kürze ihn vor dem Senden.`,
          );
        setForm((current) => ({
          ...current,
          subject: rendered.subject,
          content: rendered.body,
          template: t.id,
        }));
      },
      onError: (err: Error) => toast.error(err.message),
    },
  );

  async function use(t: MailTemplateOut) {
    if (
      (form.subject.trim() !== "" || form.content.trim() !== "") &&
      !(await confirm("Betreff und Inhalt durch die Vorlage ersetzen?"))
    )
      return;
    apply.mutate(t);
  }

  const options: Option[] = (templates.data ?? []).map((t) => ({
    value: t.id,
    label: kind ? t.name : `${t.name} (${KIND_LABELS[t.context_kind]})`,
  }));
  return (
    <div className="row-actions">
      <SingleSelect
        options={options}
        value={templateId}
        onChange={(v) => {
          setTemplateId(v);
          setObjectId(undefined);
        }}
        placeholder="Vorlage wählen…"
      />
      {of && <ObjectSelect of={of} value={object} onChange={setObjectId} />}
      <Button
        type="button"
        variant="ghost"
        busy={apply.isPending}
        disabled={template === null || (of !== null && object === null)}
        // Disabled without a template, so it is set when this runs.
        onClick={() => use(template!)}
      >
        Einsetzen
      </Button>
    </div>
  );
}
