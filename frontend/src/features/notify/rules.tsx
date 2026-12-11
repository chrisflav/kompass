import { useState } from "react";
import { useNavigate, useParams } from "react-router-dom";

import { ApiError, client, unwrap } from "../../api/http";
import { allows, usePermissions } from "../../api/me";
import { useApiMutation, useApiQuery } from "../../api/hooks";
import { useGroups, useMembers } from "../../api/queries";
import {
  Badge,
  Button,
  DataTable,
  EmptyState,
  Field,
  PageHeader,
  QueryBoundary,
  useConfirmDialog,
  useToast,
} from "../../components/ui";
import type { components } from "../../api/schema";
import { MultiSelect, type Option, withSelected } from "../mailer/selects";

type RuleOut = components["schemas"]["RuleOut"];
type RuleIn = components["schemas"]["RuleIn"];
type TriggerOut = components["schemas"]["TriggerOut"];

const RULES_KEY = ["notify", "rules"];
const LIST = "/kompass/notifications/rules";

export const MODE_LABELS: Record<RuleIn["mode"] & string, string> = {
  immediate: "Sofort",
  daily: "Tägliche Sammelmail",
};

/** Why a duty rule is shown but cannot be changed (D-N3). */
export const DUTY_EXPLANATION =
  "Pflichtbenachrichtigung: Kompass schickt sie den Personen, die das Objekt nennt " +
  "(z. B. den Jugendleiter*innen der Gruppe), mit oder ohne Konto. Sie kann weder " +
  "geändert noch abbestellt werden, und es können keine Empfänger*innen hinzugefügt werden.";

function useTriggers() {
  return useApiQuery(["notify", "triggers"], () =>
    unwrap(client.GET("/api/notify/triggers")),
  );
}

function NoAccess() {
  return (
    <div>
      <PageHeader breadcrumbs={[{ label: "Benachrichtigungen", to: LIST }]} />
      <EmptyState>Du darfst keine Benachrichtigungen verwalten.</EmptyState>
    </div>
  );
}

/* --- list ---------------------------------------------------------------- */

export function RulesList() {
  const { capable, loaded } = usePermissions();
  const navigate = useNavigate();
  const manager = capable("manage_notification_rules");
  const query = useApiQuery(
    [...RULES_KEY, "list"],
    () => unwrap(client.GET("/api/notify/rules")),
    {
      enabled: manager,
    },
  );

  if (!loaded) return null;
  if (!manager) return <NoAccess />;

  return (
    <div>
      <PageHeader
        breadcrumbs={[{ label: "Benachrichtigungen" }]}
        actions={
          <Button onClick={() => navigate(`${LIST}/new`)}>Neue Regel</Button>
        }
      />
      <QueryBoundary query={query} empty="Keine Regeln vorhanden.">
        {(rules: RuleOut[]) => (
          <DataTable
            rows={rules}
            rowKey={(r) => r.id}
            onRowClick={(r) => navigate(`${LIST}/${r.id}`)}
            columns={[
              {
                header: "Auslöser",
                cell: (r) => (
                  <>
                    {r.label} {r.duty && <Badge>Pflicht</Badge>}{" "}
                    {!r.active && <Badge>Inaktiv</Badge>}
                  </>
                ),
              },
              {
                header: "Empfänger*innen",
                cell: (r) =>
                  [
                    ...r.to_groups.map((g) => g.name),
                    ...r.to_members.map((m) => m.name),
                  ].join(", ") || "—",
              },
              { header: "Versand", cell: (r) => MODE_LABELS[r.mode] },
            ]}
          />
        )}
      </QueryBoundary>
    </div>
  );
}

/* --- editor -------------------------------------------------------------- */

const NEW_RULE: RuleIn = {
  trigger: "",
  dynamic: [],
  to_groups: [],
  to_members: [],
  mode: "immediate",
  opt_out_allowed: true,
  active: true,
};

export function RuleEditorPage() {
  const { id = "new" } = useParams();
  const { capable, loaded } = usePermissions();
  const manager = capable("manage_notification_rules");
  const ruleId = id === "new" ? null : Number(id);
  const query = useApiQuery(
    [...RULES_KEY, ruleId],
    () =>
      unwrap(
        client.GET("/api/notify/rules/{rule_id}", {
          params: { path: { rule_id: ruleId as number } },
        }),
      ),
    { enabled: manager && ruleId !== null },
  );
  const triggers = useTriggers();

  if (!loaded) return null;
  if (!manager) return <NoAccess />;
  return (
    <QueryBoundary query={triggers}>
      {(all: TriggerOut[]) =>
        ruleId === null ? (
          <RuleEditor rule={null} triggers={all} />
        ) : (
          <QueryBoundary query={query}>
            {(rule: RuleOut) => (
              <RuleEditor key={rule.id} rule={rule} triggers={all} />
            )}
          </QueryBoundary>
        )
      }
    </QueryBoundary>
  );
}

function RuleEditor({
  rule,
  triggers,
}: {
  rule: RuleOut | null;
  triggers: TriggerOut[];
}) {
  const navigate = useNavigate();
  const toast = useToast();
  const confirm = useConfirmDialog();
  const [form, setForm] = useState<RuleIn>(() =>
    rule
      ? {
          trigger: rule.trigger,
          dynamic: rule.dynamic,
          to_groups: rule.to_groups.map((g) => g.id),
          to_members: rule.to_members.map((m) => m.id),
          mode: rule.mode,
          opt_out_allowed: rule.opt_out_allowed,
          active: rule.active,
        }
      : NEW_RULE,
  );
  const [fieldErrors, setFieldErrors] = useState<Record<string, string[]>>({});
  const editable = rule === null || allows(rule, "change");
  const duty = rule?.duty ?? false;
  const groups = useGroups({ enabled: editable });
  const members = useMembers({ enabled: editable });
  // New rules are about configurable triggers only: a duty trigger has its own rule.
  const offered = triggers.filter((t) => !t.duty || t.name === form.trigger);
  const trigger = triggers.find((t) => t.name === form.trigger);

  const asOption = (r: { id: number; name: string }): Option => ({
    value: r.id,
    label: r.name,
  });
  const groupOptions = withSelected(
    (groups.data ?? []).map(asOption),
    (rule?.to_groups ?? []).map(asOption),
  );
  const memberOptions = withSelected(
    (members.data ?? []).map(asOption),
    (rule?.to_members ?? []).map(asOption),
  );

  const save = useApiMutation(
    (body: RuleIn) =>
      unwrap(
        rule === null
          ? client.POST("/api/notify/rules", { body })
          : client.PUT("/api/notify/rules/{rule_id}", {
              params: { path: { rule_id: rule.id } },
              body,
            }),
      ),
    {
      invalidate: [RULES_KEY],
      onSuccess: (saved: RuleOut) => {
        toast.success("Regel gespeichert.");
        if (rule === null) navigate(`${LIST}/${saved.id}`);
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
        client.DELETE("/api/notify/rules/{rule_id}", {
          params: { path: { rule_id: (rule as RuleOut).id } },
        }),
      ),
    {
      invalidate: [RULES_KEY],
      onSuccess: () => {
        toast.success("Regel gelöscht.");
        navigate(LIST);
      },
      onError: (err: Error) => toast.error(err.message),
    },
  );

  const errorOf = (field: string) =>
    fieldErrors[field]?.length ? (
      <div className="field-error">{fieldErrors[field].join(" ")}</div>
    ) : null;
  const toggleDynamic = (name: string, on: boolean) =>
    setForm({
      ...form,
      dynamic: on
        ? [...form.dynamic, name]
        : form.dynamic.filter((d) => d !== name),
    });

  return (
    <form
      onSubmit={(e) => {
        e.preventDefault();
        setFieldErrors({});
        save.mutate(form);
      }}
    >
      <PageHeader
        breadcrumbs={[
          { label: "Benachrichtigungen", to: LIST },
          { label: rule?.label || "Neue Regel" },
        ]}
        actions={
          <>
            <Button
              type="button"
              variant="ghost"
              onClick={() => navigate(LIST)}
            >
              Zurück
            </Button>
            {rule !== null && allows(rule, "delete") && (
              <Button
                type="button"
                variant="danger"
                busy={removal.isPending}
                onClick={async () => {
                  if (
                    await confirm({
                      message: "Regel löschen?",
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
      {duty && <p className="muted">{DUTY_EXPLANATION}</p>}
      <fieldset className="stack" disabled={!editable}>
        <Field label="Auslöser">
          <select
            value={form.trigger}
            required
            onChange={(e) =>
              setForm({ ...form, trigger: e.target.value, dynamic: [] })
            }
          >
            <option value="">Auslöser wählen…</option>
            {offered.map((t) => (
              <option key={t.name} value={t.name}>
                {t.label}
              </option>
            ))}
          </select>
          {errorOf("trigger")}
        </Field>
        {trigger && trigger.dynamic.length > 0 && (
          <fieldset className="stack">
            <legend>Empfänger*innen zum Objekt</legend>
            {trigger.dynamic.map((d) => (
              <label key={d.name}>
                <input
                  type="checkbox"
                  checked={form.dynamic.includes(d.name)}
                  onChange={(e) => toggleDynamic(d.name, e.target.checked)}
                />{" "}
                {d.label}
              </label>
            ))}
            {errorOf("dynamic")}
          </fieldset>
        )}
        {!duty && (
          <>
            <Field
              label="Gruppen"
              hint="Es erhält nur, wer mit dem eigenen Konto das Objekt sehen darf."
            >
              <MultiSelect
                options={groupOptions}
                selected={form.to_groups ?? []}
                onChange={(v) => setForm({ ...form, to_groups: v })}
                placeholder="Gruppe hinzufügen"
              />
            </Field>
            <Field label="Einzelne Personen">
              <MultiSelect
                options={memberOptions}
                selected={form.to_members ?? []}
                onChange={(v) => setForm({ ...form, to_members: v })}
                placeholder="Person hinzufügen"
              />
            </Field>
            {rule !== null && rule.without_account > 0 && (
              <p className="muted">
                {rule.without_account} der gewählten Personen haben kein Konto
                und erhalten diese Benachrichtigung nicht.
              </p>
            )}
          </>
        )}
        <Field label="Versand">
          <select
            value={form.mode}
            onChange={(e) =>
              setForm({ ...form, mode: e.target.value as RuleIn["mode"] })
            }
          >
            {Object.entries(MODE_LABELS).map(([value, label]) => (
              <option key={value} value={value}>
                {label}
              </option>
            ))}
          </select>
        </Field>
        {!duty && (
          <label>
            <input
              type="checkbox"
              checked={form.opt_out_allowed ?? true}
              onChange={(e) =>
                setForm({ ...form, opt_out_allowed: e.target.checked })
              }
            />{" "}
            Empfänger*innen dürfen abbestellen
          </label>
        )}
        <label>
          <input
            type="checkbox"
            checked={form.active ?? true}
            onChange={(e) => setForm({ ...form, active: e.target.checked })}
          />{" "}
          Aktiv
        </label>
      </fieldset>
    </form>
  );
}
