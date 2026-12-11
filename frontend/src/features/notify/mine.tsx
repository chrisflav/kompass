import { client, unwrap } from "../../api/http";
import { useApiMutation, useApiQuery } from "../../api/hooks";
import { useMe } from "../../api/me";
import {
  Badge,
  EmptyState,
  PageHeader,
  QueryBoundary,
  useToast,
} from "../../components/ui";
import type { components } from "../../api/schema";

type MyRuleOut = components["schemas"]["MyRuleOut"];

const MINE_KEY = ["notify", "me"];

/**
 * The notifications that reach the user, each with a switch to opt out of it.
 * A duty notification (D-N3) is listed, but cannot be opted out of.
 */
export function MyNotificationsPage() {
  const me = useMe();
  const hasMember = me.data?.member_id != null;
  const query = useApiQuery(
    MINE_KEY,
    () => unwrap(client.GET("/api/notify/me")),
    {
      enabled: hasMember,
    },
  );

  if (!me.data) return null;
  return (
    <div>
      <PageHeader
        breadcrumbs={[{ label: "Benachrichtigungen" }]}
        subtitle="Die Benachrichtigungen, die dich per E-Mail erreichen."
      />
      {hasMember ? (
        <QueryBoundary
          query={query}
          empty="Dich erreichen keine Benachrichtigungen."
        >
          {(rules: MyRuleOut[]) => (
            <ul className="stack">
              {rules.map((rule) => (
                <MyRule key={rule.id} rule={rule} />
              ))}
            </ul>
          )}
        </QueryBoundary>
      ) : (
        <EmptyState>Dein Konto ist mit keinem Mitglied verknüpft.</EmptyState>
      )}
    </div>
  );
}

function MyRule({ rule }: { rule: MyRuleOut }) {
  const toast = useToast();
  const mutation = useApiMutation(
    (opted_out: boolean) =>
      unwrap(
        client.PUT("/api/notify/me/{rule_id}", {
          params: { path: { rule_id: rule.id } },
          body: { opted_out },
        }),
      ),
    {
      invalidate: [MINE_KEY],
      onSuccess: (saved: MyRuleOut) =>
        toast.success(
          saved.opted_out
            ? "Benachrichtigung abbestellt."
            : "Benachrichtigung bestellt.",
        ),
      onError: (err: Error) => toast.error(err.message),
    },
  );

  return (
    <li>
      <label>
        <input
          type="checkbox"
          checked={!rule.opted_out}
          disabled={!rule.opt_out_allowed || mutation.isPending}
          onChange={(e) => mutation.mutate(!e.target.checked)}
        />{" "}
        {rule.label} {rule.duty && <Badge>Pflicht</Badge>}
      </label>
      {!rule.opt_out_allowed && (
        <div className="muted">
          {rule.duty
            ? "Diese Benachrichtigung erhältst du wegen deiner Aufgabe, etwa als Jugendleiter*in. Sie kann nicht abbestellt werden."
            : "Diese Benachrichtigung kann nicht abbestellt werden."}
        </div>
      )}
    </li>
  );
}
