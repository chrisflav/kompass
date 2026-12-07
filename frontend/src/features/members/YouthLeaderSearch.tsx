import { useState } from "react";

import { ApiError, client, unwrap } from "../../api/http";
import { usePermissions } from "../../api/me";
import { useApiMutation, useApiQuery } from "../../api/hooks";
import {
  Button,
  DataTable,
  EmptyState,
  Field,
  Modal,
  MultiSelect,
  PageHeader,
  QueryBoundary,
  formatDate,
  useToast,
} from "../../components/ui";
import type { components } from "../../api/schema";

type YouthLeaderOut = components["schemas"]["YouthLeaderOut"];
type QualificationOut = components["schemas"]["YouthLeaderQualificationOut"];
type ContactDraftOut = components["schemas"]["YouthLeaderContactDraftOut"];
type MemberRef = components["schemas"]["MemberRef"];

/** The API's permission for the search and the contact mail. */
export const SEARCH_PERMISSION = "members.may_see_qualities";

interface Filters {
  training_category: number[];
  activity_category: number[];
}

function qualification(t: QualificationOut): string {
  const details = [t.category, ...t.activities, t.date ? formatDate(t.date) : null].filter(
    Boolean,
  );
  return `${t.title} (${details.join(", ")})`;
}

/**
 * "Jugendleiter*innen suchen" (GitHub issue #105): youth leaders — members who
 * lead at least one group — filtered by the categories of their passed
 * trainings, each with a prefilled mail to contact them.
 */
export function YouthLeaderSearch() {
  const { can, loaded } = usePermissions();
  const allowed = can(SEARCH_PERMISSION);
  const [filters, setFilters] = useState<Filters>({ training_category: [], activity_category: [] });
  const [contact, setContact] = useState<MemberRef | null>(null);

  const options = useApiQuery(
    ["youth-leaders", "search-options"],
    () => unwrap(client.GET("/api/members/youth-leaders/search-options")),
    { enabled: allowed },
  );
  const results = useApiQuery(
    ["youth-leaders", "search", filters],
    () => unwrap(client.GET("/api/members/youth-leaders/search", { params: { query: filters } })),
    { enabled: allowed },
  );

  const header = (
    <PageHeader
      breadcrumbs={[{ label: "Jugendleiter*innen suchen" }]}
      subtitle="Jugendleiter*innen nach bestandenen Ausbildungen und Aktivitäten finden und kontaktieren."
    />
  );
  if (!loaded) return header;
  if (!allowed) {
    return (
      <div>
        {header}
        <EmptyState>Dir fehlt die Berechtigung, Qualifikationen einzusehen.</EmptyState>
      </div>
    );
  }

  return (
    <div>
      {header}
      <QueryBoundary query={options}>
        {(o) => (
          <div className="stack">
            <Field label="Ausbildungsarten" group hint="Nur bestandene Ausbildungen zählen.">
              <MultiSelect
                options={o.training_categories.map((c) => ({ value: c.id, label: c.name }))}
                selected={filters.training_category}
                onChange={(next) => setFilters({ ...filters, training_category: next })}
              />
            </Field>
            <Field label="Aktivitäten" group>
              <MultiSelect
                options={o.activity_categories.map((c) => ({ value: c.id, label: c.name }))}
                selected={filters.activity_category}
                onChange={(next) => setFilters({ ...filters, activity_category: next })}
              />
            </Field>
          </div>
        )}
      </QueryBoundary>
      <QueryBoundary
        query={results}
        empty="Keine Jugendleiter*innen mit den gewählten Qualifikationen gefunden."
      >
        {(rows) => (
          <>
            <h3>Ergebnisse ({rows.length})</h3>
            <DataTable<YouthLeaderOut>
              rows={rows}
              rowKey={(r) => r.member.id}
              columns={[
                { header: "Name", cell: (r) => r.member.name },
                { header: "Gruppen", cell: (r) => r.groups.join(", ") },
                {
                  header: "Ausbildungen",
                  cell: (r) =>
                    r.trainings.length === 0 ? (
                      "—"
                    ) : (
                      <ul className="plain-list">
                        {r.trainings.map((t, i) => (
                          <li key={i}>{qualification(t)}</li>
                        ))}
                      </ul>
                    ),
                },
                {
                  header: "Aktion",
                  className: "inline-actions",
                  cell: (r) => (
                    <Button variant="ghost" onClick={() => setContact(r.member)}>
                      Kontaktieren
                    </Button>
                  ),
                },
              ]}
            />
          </>
        )}
      </QueryBoundary>
      {contact && (
        <ContactModal member={contact} filters={filters} onClose={() => setContact(null)} />
      )}
    </div>
  );
}

/** Loads the prefilled mail, then lets the user edit and send it. */
function ContactModal({
  member,
  filters,
  onClose,
}: {
  member: MemberRef;
  filters: Filters;
  onClose: () => void;
}) {
  const draft = useApiQuery(
    ["youth-leaders", "contact", member.id, filters],
    () =>
      unwrap(
        client.GET("/api/members/youth-leaders/{member_id}/contact", {
          params: { path: { member_id: member.id }, query: filters },
        }),
      ),
    // A draft edited and closed must not come back from the cache.
    { gcTime: 0 },
  );
  return (
    <Modal title={`${member.name} kontaktieren`} onClose={onClose} size="lg">
      <QueryBoundary query={draft}>
        {(d) => <ContactForm draft={d} onClose={onClose} />}
      </QueryBoundary>
    </Modal>
  );
}

function ContactForm({ draft, onClose }: { draft: ContactDraftOut; onClose: () => void }) {
  const toast = useToast();
  const [subject, setSubject] = useState(draft.subject);
  const [content, setContent] = useState(draft.content);
  const [fieldErrors, setFieldErrors] = useState<Record<string, string[]>>({});

  const send = useApiMutation<unknown, void>(
    () =>
      unwrap(
        client.POST("/api/members/youth-leaders/{member_id}/contact", {
          params: { path: { member_id: draft.recipient.id } },
          body: { subject, content },
        }),
      ),
    {
      onSuccess: () => {
        toast.success(`Nachricht an ${draft.recipient.name} gesendet.`);
        onClose();
      },
      onError: (e: Error) => {
        if (e instanceof ApiError) setFieldErrors(e.fieldErrors);
        toast.error(e.message);
      },
    },
  );

  return (
    <form
      className="stack"
      onSubmit={(e) => {
        e.preventDefault();
        setFieldErrors({});
        send.mutate();
      }}
    >
      <p className="muted">
        Du wirst als Antwortadresse eingetragen und erhältst eine Kopie der Nachricht.
      </p>
      <Field label="Betreff">
        <input
          value={subject}
          onChange={(e) => setSubject(e.target.value)}
          required
          maxLength={200}
        />
      </Field>
      {fieldErrors.subject && <div className="field-error">{fieldErrors.subject.join(" ")}</div>}
      <Field label="Nachricht">
        <textarea rows={12} value={content} onChange={(e) => setContent(e.target.value)} required />
      </Field>
      {fieldErrors.content && <div className="field-error">{fieldErrors.content.join(" ")}</div>}
      <div className="row-actions">
        <Button type="submit" busy={send.isPending}>
          Senden
        </Button>
        <Button type="button" variant="ghost" onClick={onClose}>
          Abbrechen
        </Button>
      </div>
    </form>
  );
}
