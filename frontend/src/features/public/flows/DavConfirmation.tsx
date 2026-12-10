import { useState } from "react";

import { client, unwrap } from "../../../api/http";
import { useApiMutation, useApiQuery } from "../../../api/hooks";
import { Button, QueryBoundary } from "../../../components/ui";
import type { components } from "../../../api/schema";
import { FlowResult, FlowShell, useFlowKey } from "./shared";

type DavConfirmationOut = components["schemas"]["DavConfirmationOut"];

/**
 * The section's office confirms a member's DAV membership number
 * (``/api/members/public/dav-confirmation/{key}``). The link is mailed to the
 * office; opening it only shows whom it is about, the button confirms.
 */
export function DavConfirmationFlow() {
  const key = useFlowKey();
  const query = useApiQuery(
    ["public", "dav-confirmation", key],
    () =>
      unwrap(
        client.GET("/api/members/public/dav-confirmation/{key}", { params: { path: { key } } }),
      ),
    { enabled: key !== "", retry: false },
  );

  return (
    <FlowShell title="DAV-Mitgliedschaft bestätigen">
      {!key ? (
        <FlowResult tone="error">Dieser Link ist ungültig (kein Schlüssel angegeben).</FlowResult>
      ) : (
        <QueryBoundary query={query}>
          {(data: DavConfirmationOut) => <DavConfirmationStep flowKey={key} member={data} />}
        </QueryBoundary>
      )}
    </FlowShell>
  );
}

function DavConfirmationStep({
  flowKey,
  member,
}: {
  flowKey: string;
  member: DavConfirmationOut;
}) {
  const [done, setDone] = useState<DavConfirmationOut | null>(null);
  const mutation = useApiMutation(
    () =>
      unwrap(
        client.POST("/api/members/public/dav-confirmation/{key}", {
          params: { path: { key: flowKey } },
        }),
      ),
    { onSuccess: (data: DavConfirmationOut) => setDone(data) },
  );

  if (done || member.already_confirmed) {
    return (
      <FlowResult tone="success">
        Die DAV-Mitgliedschaft von {member.name} ({member.dav_badge_no}) ist bestätigt. Danke!
      </FlowResult>
    );
  }

  return (
    <div className="stack">
      <p>
        {member.name} hat die DAV-Mitgliedsnummer <strong>{member.dav_badge_no}</strong> angegeben.
        Bitte bestätige, dass das eine Mitgliedschaft in unserer Sektion ist.
      </p>
      {mutation.error && <FlowResult tone="error">{mutation.error.message}</FlowResult>}
      <div className="row-actions">
        <Button onClick={() => mutation.mutate(undefined)} busy={mutation.isPending}>
          Mitgliedschaft bestätigen
        </Button>
      </div>
    </div>
  );
}
