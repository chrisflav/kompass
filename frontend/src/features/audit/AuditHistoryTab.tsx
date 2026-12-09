import { Button, QueryBoundary } from "../../components/ui";
import { client, unwrap } from "../../api/http";
import { useAuditActions, useAuditLog } from "./api";
import { AuditTable } from "./AuditTable";

/**
 * The "Verlauf" tab of a member/excursion/statement/message: its own
 * `GET /api/audit/history/{model}/{object_id}`, shown with the same table as
 * the global Protokoll page, minus the IP column — whoever may change the
 * object sees this tab, not only auditors, and the backend already withholds
 * `ip` from non-auditors (null), which would otherwise be a column of dashes.
 * Only the names of the changed fields are shown, never values (the trail
 * holds none), and not even the names of fields the viewer may not see.
 *
 * The caller only renders this tab once the object's `view_history` flag
 * says the viewer may see it (the endpoint's own rule); a 403 here is
 * therefore the rare case where that and the backend's own check disagree,
 * and shows as a short message rather than breaking the rest of the page —
 * every panel of a `Tabs` stays mounted, so the error stays inside this tab.
 *
 * A page can come back empty with `more` set: the server left out entries
 * the viewer may not see. That page offers "Ältere laden", not "Keine Einträge.".
 */
export function AuditHistoryTab({ model, objectId }: { model: string; objectId: number | string }) {
  const actionsQuery = useAuditActions();
  const objectIdStr = String(objectId);
  const { query, items, more, loadMore } = useAuditLog(
    ["audit", "history", model, objectIdStr],
    (beforeId, limit) =>
      unwrap(
        client.GET("/api/audit/history/{model}/{object_id}", {
          params: { path: { model, object_id: objectIdStr }, query: { before_id: beforeId, limit } },
        }),
      ),
  );

  return (
    <QueryBoundary
      query={{ data: query.data ? items : undefined, isLoading: query.isLoading, error: query.error }}
      empty={more ? undefined : "Keine Einträge."}
    >
      {() => (
        <>
          {items.length > 0 && <AuditTable entries={items} actions={actionsQuery.data} showIp={false} />}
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
  );
}
