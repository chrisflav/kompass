import { useState } from "react";

import { client, unwrap } from "../../../api/http";
import { useApiMutation, useApiQuery } from "../../../api/hooks";
import { Button, QueryBoundary } from "../../../components/ui";
import type { components } from "../../../api/schema";
import { FlowResult, FlowShell, useFlowKey } from "./shared";

type OptOutInfo = components["schemas"]["OptOutInfo"];

/**
 * The opt-out link at the foot of every notification
 * (``/api/notify/public/opt-out``): opts the member out of one rule, or back in.
 */
export function NotificationOptOutFlow() {
  const key = useFlowKey();
  const query = useApiQuery(
    ["public", "notify-opt-out", key],
    () =>
      unwrap(
        client.GET("/api/notify/public/opt-out", {
          params: { query: { key } },
        }),
      ),
    { enabled: key !== "", retry: false },
  );

  return (
    <FlowShell title="Benachrichtigung abbestellen">
      {key ? (
        <QueryBoundary query={query}>
          {(data: OptOutInfo) => <OptOutStep flowKey={key} info={data} />}
        </QueryBoundary>
      ) : (
        <FlowResult tone="error">
          Dieser Link ist ungültig (kein Schlüssel angegeben).
        </FlowResult>
      )}
    </FlowShell>
  );
}

function OptOutStep({ flowKey, info }: { flowKey: string; info: OptOutInfo }) {
  const [state, setState] = useState(info);
  const mutation = useApiMutation(
    (opted_out: boolean) =>
      unwrap(
        client.POST("/api/notify/public/opt-out", {
          body: { key: flowKey, opted_out },
        }),
      ),
    { onSuccess: (data: OptOutInfo) => setState(data) },
  );

  if (!state.opt_out_allowed) {
    return (
      <FlowResult tone="error">
        Die Benachrichtigung „{state.rule}“ kann nicht abbestellt werden.
      </FlowResult>
    );
  }
  return (
    <div className="stack">
      <p className="muted">
        {state.opted_out
          ? `${state.name}, du erhältst die Benachrichtigung „${state.rule}“ nicht mehr.`
          : `${state.name}, möchtest du die Benachrichtigung „${state.rule}“ abbestellen?`}
      </p>
      {mutation.error && (
        <FlowResult tone="error">{mutation.error.message}</FlowResult>
      )}
      <div className="row-actions">
        {state.opted_out ? (
          <Button
            onClick={() => mutation.mutate(false)}
            busy={mutation.isPending}
          >
            Wieder erhalten
          </Button>
        ) : (
          <Button
            variant="danger"
            onClick={() => mutation.mutate(true)}
            busy={mutation.isPending}
          >
            Abbestellen
          </Button>
        )}
      </div>
    </div>
  );
}
