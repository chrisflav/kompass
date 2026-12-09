import type { ReactNode } from "react";

import { DataTable, type Column } from "../../components/ui";
import { actionLabel, type AuditAction, type AuditEntry } from "./api";

/**
 * `timestamp` as a German date + time. Kept local to the audit feature rather
 * than in the shared formatters: nothing else in the app needs seconds-free
 * date+time of an ISO instant (mailer and feedback each have their own for the
 * same reason).
 */
export function formatDateTime(value: string): string {
  const d = new Date(value);
  if (Number.isNaN(d.getTime())) return value;
  return d.toLocaleString("de-DE", {
    day: "2-digit",
    month: "2-digit",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

/** A single value of an event's own payload, rendered compactly. */
function formatValue(value: unknown): string {
  if (value === null || value === undefined) return "–";
  if (typeof value === "string") return value;
  if (typeof value === "number" || typeof value === "boolean") return String(value);
  return JSON.stringify(value);
}

/** One line per key of an event's own payload: the value itself, or — for a
 *  list of ids — its count. */
function fieldLines(fields: Record<string, unknown>): ReactNode {
  return Object.entries(fields).map(([field, value]) => (
    <div key={field}>
      {field}: {Array.isArray(value) ? `${value.length} Einträge` : formatValue(value)}
    </div>
  ));
}

/** A field's name as the forms show it (the entry's `field_labels`), else the name. */
function fieldLabel(entry: Pick<AuditEntry, "field_labels">, name: unknown): string {
  return entry.field_labels?.[String(name)] || String(name);
}

/** How many related rows an m2m change added and removed. */
function relationCounts(relation: Record<string, unknown>): string {
  const parts = [];
  if (Array.isArray(relation.added)) parts.push(`${relation.added.length} hinzugefügt`);
  if (Array.isArray(relation.removed)) parts.push(`${relation.removed.length} entfernt`);
  return parts.join(", ");
}

/**
 * `entry.data` in the shape its own action gives it. The trail stores which
 * fields changed, never their values: an update's `{fields}` shows their
 * labels, an m2m change's `{relations}` the field and how many rows it added or
 * removed, a list's `{ids}` the count. Anything else — an event's own payload —
 * falls back to its keys, since there is no one shape to summarise.
 */
export function AuditDataSummary({ entry }: { entry: Pick<AuditEntry, "data" | "field_labels"> }) {
  const data = entry.data;
  if (!data || Object.keys(data).length === 0) return <span className="muted">—</span>;
  if (Array.isArray(data.fields))
    return <span>{data.fields.map((name) => fieldLabel(entry, name)).join(", ")}</span>;
  if (isRecord(data.relations))
    return (
      <span>
        {fieldLabel(entry, data.relations.field)}: {relationCounts(data.relations)}
      </span>
    );
  if (Array.isArray(data.ids)) return <span>{data.ids.length} Einträge</span>;
  return <>{fieldLines(data)}</>;
}

/** `model` plus whatever the entry can show of the object: its description
 *  where the action recorded one, its id otherwise. */
function objectLabel(entry: AuditEntry): ReactNode {
  const detail = entry.object_repr || entry.object_id;
  return (
    <>
      {entry.model}
      {detail ? ` · ${detail}` : ""}
    </>
  );
}

/**
 * The audit trail's table, shared by the global "Protokoll" page and every
 * object's "Verlauf" tab.
 *
 * `showIp` is off for the tab: whoever may change the object sees it, not only
 * auditors, and the backend already withholds `ip` from non-auditors (null) —
 * the column would be a column of dashes there.
 */
export function AuditTable({
  entries,
  actions,
  showIp = true,
  onRequestClick,
}: {
  entries: AuditEntry[];
  actions?: AuditAction[];
  showIp?: boolean;
  /** Clicking a request id narrows the Protokoll page to that one request. */
  onRequestClick?: (requestId: string) => void;
}) {
  const columns: Column<AuditEntry>[] = [
    { header: "Zeitpunkt", cell: (e) => formatDateTime(e.timestamp) },
    { header: "Wer", cell: (e) => e.actor_label || "anonym" },
    { header: "Aktion", cell: (e) => actionLabel(actions, e.action) },
    { header: "Objekt", cell: objectLabel },
    { header: "Details", cell: (e) => <AuditDataSummary entry={e} /> },
  ];
  if (showIp) columns.push({ header: "IP", cell: (e) => e.ip || "—" });
  columns.push({
    header: "Anfrage",
    cell: (e) =>
      !e.request_id ? (
        "—"
      ) : onRequestClick ? (
        <button
          type="button"
          className="link-button"
          onClick={() => onRequestClick(e.request_id)}
        >
          {e.request_id}
        </button>
      ) : (
        e.request_id
      ),
  });

  return <DataTable rows={entries} rowKey={(e) => e.id} empty="Keine Einträge." columns={columns} />;
}
