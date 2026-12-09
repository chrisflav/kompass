import { useState, type FormEvent } from "react";

import { client, unwrap } from "../../api/http";
import { usePermissions } from "../../api/me";
import { Button, EmptyState, Field, PageHeader, QueryBoundary, SearchableSelect } from "../../components/ui";
import { useAuditActions, useAuditLog } from "./api";
import { AuditTable } from "./AuditTable";

interface Filters {
  kind: string;
  action: string;
  model: string;
  objectId: string;
  actor: string;
  since: string;
  until: string;
  requestId: string;
}

const EMPTY_FILTERS: Filters = {
  kind: "",
  action: "",
  model: "",
  objectId: "",
  actor: "",
  since: "",
  until: "",
  requestId: "",
};

const KIND_OPTIONS = [
  { value: "write", label: "Schreiben" },
  { value: "read", label: "Lesen" },
  { value: "event", label: "Ereignis" },
];

/** The query params the current filters add, dropping anything left empty. */
function buildQuery(f: Filters): Record<string, string | number> {
  const q: Record<string, string | number> = {};
  if (f.kind) q.kind = f.kind;
  if (f.action) q.action = f.action;
  if (f.model.trim()) q.model = f.model.trim();
  if (f.objectId.trim()) q.object_id = f.objectId.trim();
  const actor = Number(f.actor.trim());
  if (f.actor.trim() && !Number.isNaN(actor)) q.actor = actor;
  if (f.since) q.since = f.since;
  if (f.until) q.until = f.until;
  if (f.requestId.trim()) q.request_id = f.requestId.trim();
  return q;
}

/**
 * The global audit trail (auditors only — gated here the way the compose page
 * gates on a capability, so a user without `view_audit` sees a short message
 * rather than a failed request). Filtered and paged on the server, since the
 * log can grow far beyond what is reasonable to hold client-side.
 */
export function ProtocolPage() {
  const { capable, loaded } = usePermissions();
  const [draft, setDraft] = useState<Filters>(EMPTY_FILTERS);
  const [filters, setFilters] = useState<Filters>(EMPTY_FILTERS);
  // Known before the capability is: only once it is true does the page ask for
  // anything, so an account without it never fires a request the backend would
  // only have refused.
  const allowed = loaded && capable("view_audit");
  const actionsQuery = useAuditActions(allowed);

  const { query, items, more, loadMore } = useAuditLog(
    ["audit", "entries", filters],
    (beforeId, limit) =>
      unwrap(
        client.GET("/api/audit/entries", {
          params: { query: { ...buildQuery(filters), before_id: beforeId, limit } },
        }),
      ),
    allowed,
  );

  if (!loaded) return null;
  if (!allowed) {
    return (
      <div>
        <PageHeader breadcrumbs={[{ label: "Protokoll" }]} />
        <EmptyState>Du darfst das Protokoll nicht einsehen.</EmptyState>
      </div>
    );
  }

  /**
   * Applies `patch` at once, to both states: the draft, so the control shows
   * it and a later "Filtern" does not revert it, and the filters themselves —
   * without carrying along whatever is still unsubmitted in the draft's text
   * fields.
   */
  function applyImmediate(patch: Partial<Filters>) {
    setDraft((d) => ({ ...d, ...patch }));
    setFilters((f) => ({ ...f, ...patch }));
  }

  function submitDraft(e: FormEvent) {
    e.preventDefault();
    setFilters(draft);
  }

  function resetFilters() {
    setDraft(EMPTY_FILTERS);
    setFilters(EMPTY_FILTERS);
  }

  const active = JSON.stringify(filters) !== JSON.stringify(EMPTY_FILTERS);
  const actionOptions = (actionsQuery.data ?? []).map((a) => ({ value: a.name, label: a.label }));

  return (
    <div>
      <PageHeader breadcrumbs={[{ label: "Protokoll" }]} />
      <form className="list-toolbar" onSubmit={submitDraft}>
        <SearchableSelect
          label="Art"
          value={draft.kind}
          onChange={(v) => applyImmediate({ kind: v })}
          options={KIND_OPTIONS}
        />
        <SearchableSelect
          label="Aktion"
          value={draft.action}
          onChange={(v) => applyImmediate({ action: v })}
          options={actionOptions}
          loading={actionsQuery.isLoading}
        />
        <Field label="Objekt-Typ">
          <input
            value={draft.model}
            onChange={(e) => setDraft({ ...draft, model: e.target.value })}
          />
        </Field>
        <Field label="Objekt-ID">
          <input
            value={draft.objectId}
            onChange={(e) => setDraft({ ...draft, objectId: e.target.value })}
          />
        </Field>
        <Field label="Benutzer-ID">
          <input value={draft.actor} onChange={(e) => setDraft({ ...draft, actor: e.target.value })} />
        </Field>
        <Field label="Von">
          <input
            type="date"
            value={draft.since}
            onChange={(e) => applyImmediate({ since: e.target.value })}
          />
        </Field>
        <Field label="Bis">
          <input
            type="date"
            value={draft.until}
            onChange={(e) => applyImmediate({ until: e.target.value })}
          />
        </Field>
        <Field label="Anfrage-ID">
          <input
            value={draft.requestId}
            onChange={(e) => setDraft({ ...draft, requestId: e.target.value })}
          />
        </Field>
        <Button type="submit" variant="ghost">
          Filtern
        </Button>
        {active && (
          <Button type="button" variant="ghost" onClick={resetFilters}>
            Filter zurücksetzen
          </Button>
        )}
      </form>
      <QueryBoundary
        query={{ data: query.data ? items : undefined, isLoading: query.isLoading, error: query.error }}
        empty="Keine Einträge."
      >
        {() => (
          <>
            <AuditTable
              entries={items}
              actions={actionsQuery.data}
              onRequestClick={(id) => applyImmediate({ requestId: id })}
            />
            {more && (
              <div className="row-actions">
                <Button
                  type="button"
                  variant="ghost"
                  busy={loadMore.isPending}
                  onClick={() => loadMore.mutate(undefined)}
                >
                  Ältere laden
                </Button>
              </div>
            )}
          </>
        )}
      </QueryBoundary>
    </div>
  );
}
