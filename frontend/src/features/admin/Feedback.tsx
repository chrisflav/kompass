import { useQueryClient } from "@tanstack/react-query";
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
  Modal,
  PageHeader,
  QueryBoundary,
  useConfirmDialog,
  useToast,
} from "../../components/ui";
import type { components } from "../../api/schema";

type FeedbackBrief = components["schemas"]["FeedbackBrief"];
type FeedbackOut = components["schemas"]["FeedbackOut"];

const FEEDBACK = "/kompass/feedback";

/** Feedback is timestamped to the minute: when it arrived is part of the report. */
function formatReceived(value: string): string {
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

/** First line of a note, for the list column. */
function firstLine(message: string, max = 90): string {
  // `split` on a string always yields at least one element, even "" for an
  // empty/whitespace-only message, so there is no nullish case to fall back on.
  const line = message.trim().split("\n")[0];
  return line.length > max ? `${line.slice(0, max)}…` : line;
}

export function FeedbackList() {
  const navigate = useNavigate();
  const query = useApiQuery(["feedback"], () => unwrap(client.GET("/api/feedback")));
  const rows = query.data ?? [];

  const config: ListViewConfig<FeedbackBrief> = useMemo(
    () => ({
      search: (f) => [f.message, f.submitted_by?.name ?? "", f.page_url],
      filters: [
        {
          key: "sender",
          label: "Absender*in",
          options: [
            { value: "named", label: "Mit Konto" },
            { value: "anon", label: "Ohne Konto" },
          ],
          match: (f, v) => (v === "named" ? f.submitted_by !== null : f.submitted_by === null),
        },
        {
          key: "status",
          label: "Status",
          options: [
            { value: "open", label: "Offen" },
            { value: "resolved", label: "Erledigt" },
          ],
          match: (f, v) => (v === "resolved" ? Boolean(f.resolved_at) : !f.resolved_at),
        },
      ],
      sort: {
        created: (f) => f.created,
        submitted_by: (f) => f.submitted_by?.name ?? "",
        message: (f) => f.message,
        status: (f) => Boolean(f.resolved_at),
      },
      defaultSort: { key: "created", dir: "desc" },
    }),
    [],
  );

  const view = useListView(rows, config);

  return (
    <div>
      <PageHeader
        breadcrumbs={[{ label: "Feedback" }]}
        subtitle={`${view.rows.length} / ${view.total}`}
      />
      <ListToolbar view={view} />
      <QueryBoundary query={query} empty="Noch kein Feedback eingegangen.">
        {() => (
          <DataTable
            rows={view.rows}
            rowKey={(f) => f.id}
            onRowClick={(f) => navigate(`${FEEDBACK}/${f.id}`)}
            sort={view.sort}
            onSort={view.toggleSort}
            columns={[
              {
                header: "Eingegangen",
                cell: (f) => formatReceived(f.created),
                sortKey: "created",
              },
              { header: "Rückmeldung", cell: (f) => firstLine(f.message), sortKey: "message" },
              {
                header: "Von",
                cell: (f) =>
                  f.submitted_by ? f.submitted_by.name : <span className="muted">ohne Konto</span>,
                sortKey: "submitted_by",
              },
              {
                header: "Seite",
                cell: (f) =>
                  f.has_context ? (
                    <Badge tone="info">mitgesendet</Badge>
                  ) : (
                    <span className="muted">—</span>
                  ),
              },
              {
                header: "Status",
                cell: (f) => <StatusBadge resolved={Boolean(f.resolved_at)} />,
                sortKey: "status",
              },
            ]}
          />
        )}
      </QueryBoundary>
    </div>
  );
}

function StatusBadge({ resolved }: { resolved: boolean }) {
  return resolved ? <Badge tone="success">erledigt</Badge> : <Badge tone="warning">offen</Badge>;
}

export function FeedbackDetailPage() {
  const { id } = useParams();
  const feedbackId = Number(id);
  const query = useApiQuery(["feedback", feedbackId], () =>
    unwrap(
      client.GET("/api/feedback/{feedback_id}", {
        params: { path: { feedback_id: feedbackId } },
      }),
    ),
  );
  return (
    <QueryBoundary query={query}>{(f: FeedbackOut) => <FeedbackDetail feedback={f} />}</QueryBoundary>
  );
}

function FeedbackDetail({ feedback }: { feedback: FeedbackOut }) {
  const navigate = useNavigate();
  const toast = useToast();
  const confirm = useConfirmDialog();
  const { has } = usePermissions();
  const qc = useQueryClient();
  const resolved = Boolean(feedback.resolved_at);
  const [responding, setResponding] = useState(false);

  const toggleResolved = useApiMutation(
    () =>
      unwrap(
        resolved
          ? client.POST("/api/feedback/{feedback_id}/reopen", {
              params: { path: { feedback_id: feedback.id } },
            })
          : client.POST("/api/feedback/{feedback_id}/resolve", {
              params: { path: { feedback_id: feedback.id } },
            }),
      ),
    {
      invalidate: [["feedback"]],
      onSuccess: (data) => {
        // The answer is the updated note: show it at once instead of keeping
        // the old label (and a clickable button) until the refetch lands.
        qc.setQueryData(["feedback", feedback.id], data);
        toast.success(resolved ? "Feedback wieder geöffnet." : "Feedback als erledigt markiert.");
      },
      onError: (e: Error) => toast.error(e.message),
    },
  );

  const remove = useApiMutation(
    () =>
      unwrap(
        client.DELETE("/api/feedback/{feedback_id}", {
          params: { path: { feedback_id: feedback.id } },
        }),
      ),
    {
      invalidate: [["feedback"]],
      onSuccess: () => {
        toast.success("Feedback gelöscht.");
        navigate(FEEDBACK);
      },
      onError: (e: Error) => toast.error(e.message),
    },
  );

  return (
    <div>
      <PageHeader
        breadcrumbs={[
          { label: "Feedback", to: FEEDBACK },
          { label: formatReceived(feedback.created) },
        ]}
        actions={
          <>
            <Button variant="ghost" onClick={() => navigate(FEEDBACK)}>
              Zurück
            </Button>
            {has("feedback.view") && has("feedback.manage") && (
              <Button
                variant="ghost"
                disabled={!feedback.can_respond}
                title={feedback.can_respond ? undefined : NO_RESPONSE_HINT}
                onClick={() => setResponding(true)}
              >
                Antworten
              </Button>
            )}
            {has("feedback.view") && has("feedback.manage") && (
              <Button
                variant={resolved ? "ghost" : "primary"}
                busy={toggleResolved.isPending}
                onClick={() => toggleResolved.mutate(undefined)}
              >
                {resolved ? "Wieder öffnen" : "Als erledigt markieren"}
              </Button>
            )}
            {has("feedback.manage") && (
              <Button
                variant="danger"
                busy={remove.isPending}
                onClick={async () => {
                  const ok = await confirm({
                    message: "Dieses Feedback wirklich löschen?",
                    danger: true,
                    confirmLabel: "Löschen",
                  });
                  if (ok) remove.mutate(undefined);
                }}
              >
                Löschen
              </Button>
            )}
          </>
        }
      />

      {/* The note itself, not squeezed into a definition row — it is the point
          of the page and may run to paragraphs. */}
      <section className="feedback-message">{feedback.message}</section>

      <DetailList
        items={[
          ["Eingegangen", formatReceived(feedback.created)],
          [
            "Von",
            feedback.submitted_by ? (
              feedback.submitted_by.name
            ) : (
              <span className="muted">ohne Konto gesendet</span>
            ),
          ],
          [
            "Status",
            resolved ? (
              <>
                <StatusBadge resolved /> {formatReceived(feedback.resolved_at!)}
                {feedback.resolved_by && ` von ${feedback.resolved_by.name}`}
              </>
            ) : (
              <StatusBadge resolved={false} />
            ),
          ],
          [
            "Seite",
            feedback.page_url ? (
              <code className="feedback-context-value">{feedback.page_url}</code>
            ) : (
              <span className="muted">nicht mitgesendet</span>
            ),
          ],
          [
            "Browser",
            feedback.user_agent ? (
              <code className="feedback-context-value">{feedback.user_agent}</code>
            ) : (
              <span className="muted">nicht mitgesendet</span>
            ),
          ],
        ]}
      />

      <section className="feedback-thread" aria-label="Antworten">
        <h3>Antworten</h3>
        {feedback.responses.length === 0 && (
          <p className="muted">
            {feedback.can_respond ? "Noch keine Antwort gesendet." : NO_RESPONSE_HINT}
          </p>
        )}
        {feedback.responses.map((r) => (
          <article key={r.id} className="feedback-response">
            <div className="muted">
              {formatReceived(r.created)}
              {r.author && ` · ${r.author.name}`}
            </div>
            <div className="feedback-response-text">{r.message}</div>
          </article>
        ))}
      </section>

      {responding && <RespondModal feedback={feedback} onClose={() => setResponding(false)} />}
    </div>
  );
}

const NO_RESPONSE_HINT =
  "Antworten geht nur, wenn das Feedback mit einem Konto gesendet wurde, zu dem eine E-Mail-Adresse hinterlegt ist.";

/** Mail an answer to the sender, optionally closing the note with it. */
function RespondModal({ feedback, onClose }: { feedback: FeedbackOut; onClose: () => void }) {
  const toast = useToast();
  const qc = useQueryClient();
  const resolved = Boolean(feedback.resolved_at);
  const [message, setMessage] = useState("");
  const [resolve, setResolve] = useState(false);
  const respond = useApiMutation(
    () =>
      unwrap(
        client.POST("/api/feedback/{feedback_id}/respond", {
          params: { path: { feedback_id: feedback.id } },
          body: { message, resolve: resolve && !resolved },
        }),
      ),
    {
      invalidate: [["feedback"]],
      onSuccess: (data) => {
        qc.setQueryData(["feedback", feedback.id], data);
        toast.success("Antwort gesendet.");
        onClose();
      },
      onError: (e: Error) => toast.error(e.message),
    },
  );
  return (
    <Modal title="Antworten" onClose={onClose}>
      <form
        className="stack"
        onSubmit={(e) => {
          e.preventDefault();
          respond.mutate(undefined);
        }}
      >
        <p className="muted">
          Die Antwort geht per E-Mail an {feedback.submitted_by?.name} und zitiert das Feedback.
        </p>
        <Field label="Antwort">
          <textarea
            rows={6}
            required
            maxLength={5000}
            value={message}
            onChange={(e) => setMessage(e.target.value)}
          />
        </Field>
        {!resolved && (
          <label
            className="field"
            style={{ flexDirection: "row", alignItems: "center", gap: "0.5rem" }}
          >
            <input
              type="checkbox"
              checked={resolve}
              onChange={(e) => setResolve(e.target.checked)}
            />
            <span className="field-label">Zugleich als erledigt markieren</span>
          </label>
        )}
        <div className="row-actions">
          <Button type="submit" busy={respond.isPending} disabled={!message.trim()}>
            Senden
          </Button>
          <Button variant="ghost" onClick={onClose}>
            Abbrechen
          </Button>
        </div>
      </form>
    </Modal>
  );
}
