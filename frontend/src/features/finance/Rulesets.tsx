import { useMemo, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";

import { client, unwrap } from "../../api/http";
import { usePermissions } from "../../api/me";
import { useApiMutation, useApiQuery } from "../../api/hooks";
import { ListToolbar, useListView, type ListViewConfig } from "../../components/list";
import {
  Badge,
  Button,
  DataTable,
  DetailList,
  Field,
  PageHeader,
  QueryBoundary,
  Select,
  euro,
  useToast,
  type Crumb,
} from "../../components/ui";
import { partyName } from "./StatementFlow";
import type { components } from "../../api/schema";

type RuleSetListOut = components["schemas"]["RuleSetListOut"];
type RuleSetOut = components["schemas"]["RuleSetOut"];
type RuleSetImportOut = components["schemas"]["RuleSetImportOut"];
type DryRunOut = components["schemas"]["DryRunOut"];

// The stored versions of the section's finance rules (RuleSet), read-only: a
// version arrives by import, never by hand, and nothing here can change one.
// The list offers the one action the admin's list did — import from the
// configuration, the same code the container start runs, for whoever holds
// `change_ruleset` — and a version offers
// the dry run: what it would make of a real statement, without writing
// anything. The dry run asks for `view_ruleset` and, beyond the admin, for the
// statement's own view permission, which the statement picker already scopes.

const STATE_TONES: Record<number, "success" | "warning" | "neutral"> = {
  0: "warning",
  1: "success",
  2: "neutral",
};

function dateTime(value: string | null | undefined): string {
  return value ? new Date(value).toLocaleString("de-DE") : "—";
}

function StateBadge({ ruleset }: { ruleset: RuleSetListOut }) {
  return <Badge tone={STATE_TONES[ruleset.state]}>{ruleset.state_display}</Badge>;
}

/* --- list ---------------------------------------------------------------- */

export function RulesetsList() {
  const { can } = usePermissions();
  const navigate = useNavigate();
  const toast = useToast();
  const [imported, setImported] = useState<RuleSetImportOut | null>(null);
  const query = useApiQuery(["finance", "rulesets"], () =>
    unwrap(client.GET("/api/finance/rulesets")),
  );
  const configuration = useApiQuery(["finance", "rulesets", "configuration"], () =>
    unwrap(client.GET("/api/finance/rulesets/configuration")),
  );
  const rows = query.data ?? [];

  const importing = useApiMutation(
    () => unwrap(client.POST("/api/finance/rulesets/import")),
    {
      invalidate: [["finance", "rulesets"]],
      onSuccess: (result: RuleSetImportOut) => {
        setImported(result);
        if (result.active) toast.success(result.message);
        else toast.error(result.message);
      },
      onError: (e: Error) => toast.error(e.message),
    },
  );

  const config: ListViewConfig<RuleSetListOut> = useMemo(
    () => ({
      search: (r) => [r.name, r.hash],
      filters: [
        {
          key: "state",
          label: "Status",
          options: [...new Map(rows.map((r) => [String(r.state), r.state_display]))].map(
            ([value, label]) => ({ value, label }),
          ),
          match: (r, v) => String(r.state) === v,
        },
      ],
      sort: {
        name: (r) => r.name,
        valid_from: (r) => r.valid_from,
        valid_to: (r) => r.valid_to ?? "",
        statement_count: (r) => r.statement_count,
      },
      defaultSort: { key: "valid_from", dir: "desc" },
    }),
    [rows],
  );

  const view = useListView(rows, config);

  return (
    <div>
      <PageHeader
        breadcrumbs={[{ label: "Regelwerke" }]}
        subtitle={`${view.rows.length} / ${view.total}`}
        actions={
          // Importing stores and activates a version: `change_ruleset`, as the
          // API asks. Looking at the list is not enough.
          can("finance.change_ruleset") ? (
            <Button busy={importing.isPending} onClick={() => importing.mutate(undefined)}>
              Aus der Konfiguration importieren
            </Button>
          ) : undefined
        }
      />
      {configuration.data && (
        <p className="muted">
          Die Regeln der Sektion werden aus <code>{configuration.data.directory}</code> gelesen
          {configuration.data.exists ? "" : " (dort liegt kein Regelwerk)"}. Ein unverändertes Paket
          zu importieren ändert nichts: Es ergibt die Version, die schon gespeichert ist.
        </p>
      )}
      {imported && imported.problems.length > 0 && (
        <div className="notice" role="alert">
          <strong>{imported.message}</strong>
          <ul>
            {imported.problems.map((problem) => (
              <li key={problem}>{problem}</li>
            ))}
          </ul>
        </div>
      )}
      <ListToolbar view={view} />
      <QueryBoundary query={query} empty="Keine Regelwerke gespeichert.">
        {() => (
          <DataTable
            rows={view.rows}
            rowKey={(r) => r.id}
            onRowClick={(r) => navigate(`/kompass/finance/rulesets/${r.id}`)}
            sort={view.sort}
            onSort={view.toggleSort}
            columns={[
              { header: "Name", cell: (r) => r.name, sortKey: "name" },
              { header: "Hash", cell: (r) => <code>{r.short_hash}</code> },
              { header: "Status", cell: (r) => <StateBadge ruleset={r} /> },
              { header: "Gültig ab", cell: (r) => dateTime(r.valid_from), sortKey: "valid_from" },
              { header: "Gültig bis", cell: (r) => dateTime(r.valid_to), sortKey: "valid_to" },
              { header: "Fälle bestanden", cell: (r) => dateTime(r.cases_passed_at) },
              {
                header: "Abrechnungen",
                cell: (r) => r.statement_count,
                sortKey: "statement_count",
              },
            ]}
          />
        )}
      </QueryBoundary>
    </div>
  );
}

/* --- detail (read-only) + dry run ---------------------------------------- */

export function RulesetDetailPage() {
  const { id } = useParams();
  const rulesetId = Number(id);
  const { can } = usePermissions();
  const query = useApiQuery(["finance", "rulesets", rulesetId], () =>
    unwrap(
      client.GET("/api/finance/rulesets/{ruleset_id}", {
        params: { path: { ruleset_id: rulesetId } },
      }),
    ),
  );

  const crumbs: Crumb[] = [
    { label: "Regelwerke", to: "/kompass/finance/rulesets" },
    { label: query.data ? `${query.data.name}@${query.data.short_hash}` : "Regelwerk" },
  ];

  return (
    <div>
      <PageHeader
        breadcrumbs={crumbs}
        actions={
          <Button type="button" variant="ghost" onClick={() => history.back()}>
            Zurück
          </Button>
        }
      />
      <QueryBoundary query={query}>
        {(ruleset: RuleSetOut) => (
          <>
            <RulesetFields ruleset={ruleset} />
            {can("finance.view_ruleset") && <DryRun ruleset={ruleset} />}
          </>
        )}
      </QueryBoundary>
    </div>
  );
}

function Json({ value }: { value: unknown }) {
  return <pre className="code-block">{JSON.stringify(value, null, 2)}</pre>;
}

function RulesetFields({ ruleset }: { ruleset: RuleSetOut }) {
  return (
    <DetailList
      items={[
        ["Name", ruleset.name],
        ["Hash", <code key="hash">{ruleset.hash}</code>],
        ["Status", <StateBadge key="state" ruleset={ruleset} />],
        ["Kontextversion", ruleset.context_version],
        ["Revision", ruleset.revision || "—"],
        ["Engine-Version", ruleset.engine_version || "—"],
        ["Gültig ab", dateTime(ruleset.valid_from)],
        ["Gültig bis", dateTime(ruleset.valid_to)],
        ["Importiert am", dateTime(ruleset.imported_at)],
        ["Aktiviert am", dateTime(ruleset.activated_at)],
        ["Außer Kraft seit", dateTime(ruleset.retired_at)],
        ["Fälle bestanden am", dateTime(ruleset.cases_passed_at)],
        [
          "Ersetzt",
          ruleset.supersedes ? `${ruleset.supersedes.name}@${ruleset.supersedes.short_hash}` : "—",
        ],
        ["Abrechnungen", ruleset.statement_count],
        ["Parameter", <Json key="params" value={ruleset.params} />],
        ["Manifest", <Json key="manifest" value={ruleset.manifest} />],
        [
          "Probleme",
          ruleset.problems.length ? (
            <ul key="problems">
              {ruleset.problems.map((problem) => (
                <li key={problem}>{problem}</li>
              ))}
            </ul>
          ) : (
            "—"
          ),
        ],
      ]}
    />
  );
}

function DryRun({ ruleset }: { ruleset: RuleSetOut }) {
  const [statementId, setStatementId] = useState("");
  const [runFor, setRunFor] = useState<number | null>(null);
  // The statements the user may list: the object check is the API's, and this
  // only offers what would pass it.
  const statements = useApiQuery(["finance", "statements"], () =>
    unwrap(client.GET("/api/finance/statements")),
  );
  const options = useMemo(
    () =>
      (statements.data ?? []).map((s) => ({
        value: s.id,
        label: `${s.id} — ${s.title} (${s.status_display})`,
      })),
    [statements.data],
  );
  const result = useApiQuery(
    ["finance", "rulesets", ruleset.id, "dry-run", runFor],
    () =>
      unwrap(
        client.GET("/api/finance/rulesets/{ruleset_id}/dry-run", {
          params: { path: { ruleset_id: ruleset.id }, query: { statement_id: runFor as number } },
        }),
      ),
    { enabled: runFor !== null },
  );

  return (
    <section className="stack">
      <h2>Probelauf</h2>
      <p className="muted">
        Was diese Version aus einer Abrechnung machen würde. Es wird nichts gespeichert: Die
        Abrechnung behält ihre eigene Version und ihre eigene Auszahlung. So wird eine Regeländerung an
        einer echten Fahrt ausprobiert, bevor sie aktiviert wird.
      </p>
      <form
        className="row-actions"
        onSubmit={(e) => {
          e.preventDefault();
          setRunFor(Number(statementId));
        }}
      >
        <Field label="Abrechnung" group>
          <Select
            value={statementId}
            onChange={setStatementId}
            options={options}
            placeholder="Abrechnung wählen …"
          />
        </Field>
        <Button type="submit" disabled={statementId === ""}>
          Probelauf
        </Button>
      </form>
      {runFor !== null && (
        <QueryBoundary query={result}>{(dry: DryRunOut) => <DryRunResult dry={dry} />}</QueryBoundary>
      )}
    </section>
  );
}

function DryRunResult({ dry }: { dry: DryRunOut }) {
  return (
    <div className="stack">
      <h3>Zahlungen</h3>
      <DataTable
        rows={dry.transfers}
        rowKey={(t) => dry.transfers.indexOf(t)}
        empty="Keine Zahlungen."
        columns={[
          { header: "Kategorie", cell: (t) => t.category },
          { header: "Schuldet", cell: (t) => partyName(t.source) },
          { header: "An", cell: (t) => partyName(t.destination) },
          { header: "Betrag", cell: (t) => euro(t.amount) },
          { header: "Regel", cell: (t) => t.rule_id },
          { header: "Bezeichnung", cell: (t) => t.label },
          { header: "Erläuterung", cell: (t) => t.explanation },
        ]}
      />
      {dry.errors.length > 0 && (
        <>
          <h3>Probleme</h3>
          <ul>
            {dry.errors.map((error) => (
              <li key={error}>
                <pre>{error}</pre>
              </li>
            ))}
          </ul>
        </>
      )}
      <h3>Fragen, die sie stellen würde</h3>
      {dry.inputs.length ? (
        <ul>
          {dry.inputs.map((input) => (
            <li key={input.key}>
              {input.label} <code>{input.key}</code> ({input.type}
              {input.required ? "" : ", optional"})
            </li>
          ))}
        </ul>
      ) : (
        <p className="muted">Keine.</p>
      )}
      <h3>Prüfungen</h3>
      {dry.checks.length ? (
        <ul>
          {dry.checks.map((check) => (
            <li key={check.message}>
              {check.ok ? "✓" : "✗"} {check.message}
            </li>
          ))}
        </ul>
      ) : (
        <p className="muted">Keine.</p>
      )}
      <h3>Freigaben</h3>
      {dry.constraints.length ? (
        <ul>
          {dry.constraints.map((constraint) => (
            <li key={constraint.name}>
              <strong>{constraint.name}</strong>
              {constraint.description ? `: ${constraint.description}` : ""} —{" "}
              {constraint.required === 1 ? "1 Unterschrift" : `${constraint.required} Unterschriften`}
              {constraint.applicable ? "" : " (trifft nicht zu)"}
            </li>
          ))}
        </ul>
      ) : (
        <p className="muted">Keine.</p>
      )}
    </div>
  );
}
