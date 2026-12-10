import { useState } from "react";

import { client, unwrap } from "../../../api/http";
import { useApiMutation, useApiQuery } from "../../../api/hooks";
import { Button, Field, QueryBoundary } from "../../../components/ui";
import type { components } from "../../../api/schema";
import { FlowResult, FlowShell, useFlowKey } from "./shared";

type UnsubscribeInfo = components["schemas"]["UnsubscribeInfo"];
type UnsubscribeRequestOut = components["schemas"]["UnsubscribeRequestOut"];

/**
 * Newsletter unsubscribe (``/api/mailer/public/unsubscribe``).
 *
 * With the key from an unsubscribe mail it unsubscribes; without one -- the
 * ``List-Unsubscribe`` header of every mail links here bare -- it asks for the
 * address and mails a link to it.
 */
export function UnsubscribeFlow() {
  const key = useFlowKey();
  const query = useApiQuery(
    ["public", "unsubscribe", key],
    () =>
      unwrap(
        client.GET("/api/mailer/public/unsubscribe", { params: { query: { key } } }),
      ),
    { enabled: key !== "", retry: false },
  );

  if (!key) {
    return (
      <FlowShell title="Newsletter abbestellen">
        <RequestLink />
      </FlowShell>
    );
  }

  return (
    <FlowShell title="Newsletter abbestellen">
      <QueryBoundary query={query}>
        {(data: UnsubscribeInfo) => <UnsubscribeStep flowKey={key} info={data} />}
      </QueryBoundary>
    </FlowShell>
  );
}

function UnsubscribeStep({ flowKey, info }: { flowKey: string; info: UnsubscribeInfo }) {
  const [done, setDone] = useState<UnsubscribeInfo | null>(null);

  const mutation = useApiMutation(
    () => unwrap(client.POST("/api/mailer/public/unsubscribe", { body: { key: flowKey } })),
    { onSuccess: (data: UnsubscribeInfo) => setDone(data) },
  );

  if (done) {
    return (
      <FlowResult tone="success">
        {done.name}, die Adresse {done.email} erhält keine Newsletter mehr.
      </FlowResult>
    );
  }

  return (
    <div className="stack">
      <p className="muted">
        Möchtest du <strong>{info.email}</strong> vom Newsletter abmelden?
      </p>
      {mutation.error && <FlowResult tone="error">{mutation.error.message}</FlowResult>}
      <div className="row-actions">
        <Button variant="danger" onClick={() => mutation.mutate(undefined)} busy={mutation.isPending}>
          Newsletter abbestellen
        </Button>
      </div>
    </div>
  );
}

/**
 * Ask for an unsubscribe link by address. The answer is the same whether or not
 * the address belongs to a member, so the page says no more than that a link
 * is on its way if it does.
 */
function RequestLink() {
  const [email, setEmail] = useState("");
  const [sent, setSent] = useState<UnsubscribeRequestOut | null>(null);

  const mutation = useApiMutation(
    () =>
      unwrap(client.POST("/api/mailer/public/unsubscribe/request", { body: { email } })),
    { onSuccess: (data: UnsubscribeRequestOut) => setSent(data) },
  );

  if (sent) {
    return (
      <FlowResult tone="success">
        Wenn {sent.email} zu einem Mitglied gehört, haben wir dorthin einen Link geschickt, mit
        dem du den Newsletter abbestellen kannst.
      </FlowResult>
    );
  }

  return (
    <form
      className="stack"
      onSubmit={(e) => {
        e.preventDefault();
        mutation.mutate(undefined);
      }}
    >
      <p className="muted">
        Gib die Adresse an, die den Newsletter erhält. Wir schicken dir einen Link, mit dem du
        ihn abbestellen kannst.
      </p>
      <Field label="E-Mail">
        <input type="email" required value={email} onChange={(e) => setEmail(e.target.value)} />
      </Field>
      {mutation.error && <FlowResult tone="error">{mutation.error.message}</FlowResult>}
      <div className="row-actions">
        <Button type="submit" busy={mutation.isPending}>
          Link anfordern
        </Button>
      </div>
    </form>
  );
}
