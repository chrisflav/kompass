import { useMemo, useState, type FormEvent } from "react";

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
  SearchableSelect,
  useConfirmDialog,
  useRowSelection,
  useToast,
} from "../../components/ui";
import type { components } from "../../api/schema";

type MailDeliveryStateOut = components["schemas"]["MailDeliveryStateOut"];
type DeliveryAttemptOut = components["schemas"]["DeliveryAttemptOut"];

const STATES_KEY = ["mailer", "delivery-states"];

/** Rows per page of the audit trail (the admin's change list showed 100). */
export const ATTEMPTS_PAGE_SIZE = 100;

function formatDateTime(value: string | null | undefined): string {
  if (!value) return "—";
  return new Date(value).toLocaleString("de-DE", {
    day: "2-digit",
    month: "2-digit",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

/* --- delivery states ----------------------------------------------------- */

/**
 * Which forwarding targets are failing, and why (the admin's
 * `MailDeliveryStateAdmin`). Selected addresses are put back into service with
 * "Reaktivieren", the admin's only action; it was offered to everyone who could
 * open the list, so it is here too. "Sperren" stops forwarding to an address by
 * hand, as the admin's forms could (an address without a record needs the add
 * permission as well, which the server checks).
 */
export function DeliveryStatesList() {
  const { can } = usePermissions();
  const toast = useToast();
  const confirm = useConfirmDialog();
  const selection = useRowSelection<number>();
  const [shown, setShown] = useState<MailDeliveryStateOut | null>(null);
  const [suspending, setSuspending] = useState(false);
  const [suspendEmail, setSuspendEmail] = useState("");
  const query = useApiQuery(STATES_KEY, () => unwrap(client.GET("/api/mailer/delivery-states")));
  const rows = query.data ?? [];

  const config: ListViewConfig<MailDeliveryStateOut> = useMemo(
    () => ({
      search: (s) => [s.email],
      filters: [
        {
          key: "suspended",
          label: "Gesperrt",
          options: [
            { value: "yes", label: "Ja" },
            { value: "no", label: "Nein" },
          ],
          match: (s, v) => s.suspended === (v === "yes"),
        },
      ],
      sort: {
        email: (s) => s.email,
        suspended: (s) => s.suspended,
        hard_bounces: (s) => s.hard_bounces,
        soft_bounces: (s) => s.soft_bounces,
        last_bounce_at: (s) => s.last_bounce_at,
      },
    }),
    [],
  );
  const view = useListView(rows, config);

  const reactivate = useApiMutation(
    (ids: number[]) =>
      unwrap(client.POST("/api/mailer/delivery-states/reactivate", { body: { ids } })),
    {
      invalidate: [STATES_KEY],
      onSuccess: (data) => {
        toast.success(
          data.count === 1 ? "1 Adresse reaktiviert." : `${data.count} Adressen reaktiviert.`,
        );
        selection.clear();
      },
      onError: (e: Error) => toast.error(e.message),
    },
  );
  const suspend = useApiMutation(
    (email: string) =>
      unwrap(client.POST("/api/mailer/delivery-states/suspend", { body: { email } })),
    {
      invalidate: [STATES_KEY],
      onSuccess: (data) => {
        toast.success(`Weiterleitung an ${data.email} gesperrt.`);
        setShown(null);
        setSuspending(false);
        setSuspendEmail("");
      },
      onError: (e: Error) => toast.error(e.message),
    },
  );
  const remove = useApiMutation(
    (id: number) =>
      unwrap(
        client.DELETE("/api/mailer/delivery-states/{state_id}", {
          params: { path: { state_id: id } },
        }),
      ),
    {
      invalidate: [STATES_KEY],
      onSuccess: () => {
        toast.success("Eintrag gelöscht.");
        setShown(null);
      },
      onError: (e: Error) => toast.error(e.message),
    },
  );

  // Reactivating writes, so it takes the change permission, as the API does.
  const mayReactivate = can("mailer.change_maildeliverystate");
  const maySuspend = can("mailer.change_maildeliverystate");

  return (
    <div>
      <PageHeader
        breadcrumbs={[{ label: "Zustellstatus" }]}
        subtitle={`${view.rows.length} / ${view.total}`}
        actions={
          <>
            {mayReactivate && selection.count > 0 && (
              <Button
                busy={reactivate.isPending}
                onClick={async () => {
                  if (
                    await confirm({
                      message: `Weiterleitung an ${selection.count} ausgewählte Adresse(n) wieder aufnehmen? Die Bounce-Zähler werden zurückgesetzt.`,
                      confirmLabel: "Reaktivieren",
                    })
                  )
                    reactivate.mutate([...selection.selected]);
                }}
              >
                {selection.count} reaktivieren
              </Button>
            )}
            {maySuspend && (
              <Button variant="ghost" onClick={() => setSuspending(true)}>
                Adresse sperren
              </Button>
            )}
          </>
        }
      />
      <p className="fieldset-help">
        Adressen, an die weitergeleitet wird und die schon einmal unzustellbar waren. An gesperrte
        Adressen wird nichts mehr weitergeleitet, bis sie reaktiviert werden.
      </p>
      <ListToolbar view={view} />
      <QueryBoundary query={query} empty="Keine Zustellprobleme bekannt.">
        {() => (
          <DataTable
            rows={view.rows}
            rowKey={(s) => s.id}
            onRowClick={setShown}
            sort={view.sort}
            onSort={view.toggleSort}
            selection={
              mayReactivate
                ? {
                    selected: selection.selected,
                    onToggle: (k) => selection.toggle(k as number),
                    onToggleAll: (ks) => selection.toggleAll(ks as number[]),
                  }
                : undefined
            }
            columns={[
              { header: "E-Mail", cell: (s) => s.email, sortKey: "email" },
              {
                header: "Gesperrt",
                cell: (s) =>
                  s.suspended ? <Badge tone="danger">Ja</Badge> : <Badge>Nein</Badge>,
                sortKey: "suspended",
              },
              { header: "Harte Bounces", cell: (s) => s.hard_bounces, sortKey: "hard_bounces" },
              { header: "Weiche Bounces", cell: (s) => s.soft_bounces, sortKey: "soft_bounces" },
              {
                header: "Letzter Bounce",
                cell: (s) => formatDateTime(s.last_bounce_at),
                sortKey: "last_bounce_at",
              },
            ]}
          />
        )}
      </QueryBoundary>
      {shown && (
        <Modal title={shown.email} onClose={() => setShown(null)}>
          <DetailList
            items={[
              ["Gesperrt", shown.suspended ? "Ja" : "Nein"],
              ["Harte Bounces", shown.hard_bounces],
              ["Weiche Bounces", shown.soft_bounces],
              ["Letzter Bounce", formatDateTime(shown.last_bounce_at)],
              ["Letzter Status", shown.last_bounce_status || "—"],
              [
                "Letzte Meldung",
                shown.last_bounce_detail ? (
                  <pre className="bounce-detail">{shown.last_bounce_detail}</pre>
                ) : (
                  "—"
                ),
              ],
            ]}
          />
          <div className="row-actions">
            {maySuspend && !shown.suspended && (
              <Button
                type="button"
                variant="ghost"
                busy={suspend.isPending}
                onClick={() => suspend.mutate(shown.email)}
              >
                Sperren
              </Button>
            )}
            {can("mailer.delete_maildeliverystate") && (
              <Button
                type="button"
                variant="ghost"
                busy={remove.isPending}
                onClick={async () => {
                  if (
                    await confirm({
                      message: `Zustellstatus von ${shown.email} löschen? Die Adresse gilt dann wieder als zustellbar.`,
                      danger: true,
                      confirmLabel: "Löschen",
                    })
                  )
                    remove.mutate(shown.id);
                }}
              >
                Löschen
              </Button>
            )}
          </div>
        </Modal>
      )}
      {suspending && (
        <Modal title="Adresse sperren" onClose={() => setSuspending(false)} size="sm">
          <form
            onSubmit={(e: FormEvent) => {
              e.preventDefault();
              suspend.mutate(suspendEmail);
            }}
          >
            <Field
              label="E-Mail"
              hint="An diese Adresse wird nichts mehr weitergeleitet, bis sie reaktiviert wird."
            >
              <input
                type="email"
                required
                value={suspendEmail}
                onChange={(e) => setSuspendEmail(e.target.value)}
              />
            </Field>
            <div className="row-actions">
              <Button type="submit" busy={suspend.isPending}>
                Sperren
              </Button>
            </div>
          </form>
        </Modal>
      )}
    </div>
  );
}

/* --- delivery attempts --------------------------------------------------- */

/**
 * The audit trail of forwarded copies (the admin's `DeliveryAttemptAdmin`):
 * read-only, newest first, searched and paged on the server because it grows
 * with every forwarded mail.
 */
export function DeliveryAttemptsList() {
  const [draft, setDraft] = useState("");
  const [q, setQ] = useState("");
  const [address, setAddress] = useState("");
  const [offset, setOffset] = useState(0);
  const [shown, setShown] = useState<DeliveryAttemptOut | null>(null);
  const query = useApiQuery(["mailer", "delivery-attempts", q, address, offset], () =>
    unwrap(
      client.GET("/api/mailer/delivery-attempts", {
        params: { query: { q, address, offset, limit: ATTEMPTS_PAGE_SIZE } },
      }),
    ),
  );
  const page = query.data;

  function search(e: FormEvent) {
    e.preventDefault();
    setQ(draft.trim());
    setOffset(0);
  }

  return (
    <div>
      <PageHeader
        breadcrumbs={[{ label: "Zustellprotokoll" }]}
        subtitle={page && `${page.total} Zustellungen`}
      />
      <form className="list-toolbar" onSubmit={search}>
        <input
          className="list-search"
          type="search"
          placeholder="Empfänger*in, Betreff, Message-ID, Absender…"
          aria-label="Suchen"
          value={draft}
          onChange={(e) => setDraft(e.target.value)}
        />
        <Button type="submit" variant="ghost">
          Suchen
        </Button>
        <SearchableSelect
          label="Adresse"
          value={address}
          onChange={(v) => {
            setAddress(v);
            setOffset(0);
          }}
          options={(page?.addresses ?? []).map((a) => ({ value: a, label: a }))}
        />
      </form>
      <QueryBoundary query={query}>
        {(data) => (
          <>
            <DataTable
              rows={data.items}
              rowKey={(a) => a.id}
              onRowClick={setShown}
              empty="Keine Zustellungen gefunden."
              columns={[
                { header: "Erstellt", cell: (a) => formatDateTime(a.created_at) },
                { header: "Adresse", cell: (a) => a.address },
                { header: "Empfänger*in", cell: (a) => a.recipient },
                { header: "Betreff", cell: (a) => a.subject },
                { header: "Versendet", cell: (a) => formatDateTime(a.sent_at) },
                {
                  header: "Unzustellbar",
                  cell: (a) =>
                    a.bounced_at ? (
                      <Badge tone="danger">{formatDateTime(a.bounced_at)}</Badge>
                    ) : (
                      "—"
                    ),
                },
              ]}
            />
            {data.total > ATTEMPTS_PAGE_SIZE && (
              <div className="row-actions">
                <Button
                  type="button"
                  variant="ghost"
                  disabled={offset === 0}
                  onClick={() => setOffset(Math.max(offset - ATTEMPTS_PAGE_SIZE, 0))}
                >
                  Zurück
                </Button>
                <span>
                  {offset + 1}–{offset + data.items.length} von {data.total}
                </span>
                <Button
                  type="button"
                  variant="ghost"
                  disabled={offset + ATTEMPTS_PAGE_SIZE >= data.total}
                  onClick={() => setOffset(offset + ATTEMPTS_PAGE_SIZE)}
                >
                  Weiter
                </Button>
              </div>
            )}
          </>
        )}
      </QueryBoundary>
      {shown && (
        <Modal title={shown.recipient} onClose={() => setShown(null)}>
          <DetailList
            items={[
              ["Adresse", shown.address],
              ["Empfänger*in", shown.recipient],
              ["Betreff", shown.subject || "—"],
              ["Message-ID", <code key="id">{shown.message_id}</code>],
              ["Absender (Envelope)", shown.envelope_from || "—"],
              ["Erstellt", formatDateTime(shown.created_at)],
              ["Versendet", formatDateTime(shown.sent_at)],
              ["Unzustellbar", formatDateTime(shown.bounced_at)],
              ["Bounce-Status", shown.bounce_status || "—"],
            ]}
          />
        </Modal>
      )}
    </div>
  );
}
