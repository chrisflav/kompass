import { useRef, useState } from "react";

import { useApiMutation, useApiQuery } from "../../api/hooks";
import { client, unwrap } from "../../api/http";
import type { components } from "../../api/schema";

export type AuditEntry = components["schemas"]["AuditEntryOut"];
export type AuditPage = components["schemas"]["AuditPage"];
export type AuditAction = components["schemas"]["ActionOut"];

/** Entries fetched per request; "Ältere laden" asks for one more page of this size. */
export const AUDIT_PAGE_SIZE = 50;

/**
 * The known actions and events, for the "Aktion" filter and for turning a raw
 * action name into its German label. The list barely changes, so it is cached
 * for a while rather than refetched on every page that needs it.
 */
export function useAuditActions(enabled = true) {
  return useApiQuery(["audit", "actions"], () => unwrap(client.GET("/api/audit/actions")), {
    staleTime: 60 * 60_000,
    enabled,
  });
}

/** `name`'s label from `actions`, or `name` itself while the list has not
 *  loaded yet or does not know it (an event retired since the entry, say). */
export function actionLabel(actions: AuditAction[] | undefined, name: string): string {
  return actions?.find((a) => a.name === name)?.label || name;
}

/**
 * A page of the audit trail, grown by "Ältere laden" clicks: `queryKey`
 * identifies the first page (the active filters, or the object a "Verlauf" tab
 * belongs to) and `fetchPage` asks the server for one page of it: the newest,
 * or (`beforeId`) the one after the server's `next_before_id`, so that paging
 * stays one indexed query however far back it goes. The cursor is the server's
 * (the last entry it looked at), not the oldest entry shown: a "Verlauf" leaves
 * out entries the viewer may not see, and a page of those alone shows nothing.
 *
 * Only the first page goes through TanStack Query's cache, so switching filters
 * away and back shows the previous answer at once; the pages "Ältere laden"
 * adds after that are kept alongside it as plain state; each is seen once and
 * never revisited on its own, so caching it would only hold memory for nothing.
 */
export function useAuditLog(
  queryKey: unknown[],
  fetchPage: (beforeId: number | undefined, limit: number) => Promise<AuditPage>,
  enabled = true,
) {
  const first = useApiQuery(queryKey, () => fetchPage(undefined, AUDIT_PAGE_SIZE), {
    enabled,
  });
  const [older, setOlder] = useState<AuditEntry[]>([]);
  const [olderMore, setOlderMore] = useState<boolean | null>(null);
  const [olderCursor, setOlderCursor] = useState<number | null | undefined>(undefined);

  // A new query key (different filters, a different object) starts over: the
  // extra pages belong to the previous key and must not linger under the new
  // one. Reset while rendering, so the stale page never paints even for a
  // frame — the pattern React's own docs give for resetting state on a
  // prop/key change, without the one-render lag an effect would add.
  const keyStr = JSON.stringify(queryKey);
  const seenKey = useRef(keyStr);
  if (seenKey.current !== keyStr) {
    seenKey.current = keyStr;
    setOlder([]);
    setOlderMore(null);
    setOlderCursor(undefined);
  }

  const items = [...(first.data?.items ?? []), ...older];
  const cursor = olderCursor === undefined ? first.data?.next_before_id : olderCursor;
  const loadMore = useApiMutation(() => fetchPage(cursor ?? undefined, AUDIT_PAGE_SIZE), {
    onSuccess: (page) => {
      setOlder((prev) => [...prev, ...page.items]);
      setOlderMore(page.more);
      setOlderCursor(page.next_before_id ?? null);
    },
  });

  const more = olderMore ?? first.data?.more ?? false;
  return { query: first, items, more, loadMore };
}
