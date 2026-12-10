import { useState } from "react";

import { client, unwrap } from "../../../api/http";
import { useApiMutation, useApiQuery } from "../../../api/hooks";
import { Button, DetailList, QueryBoundary } from "../../../components/ui";
import type { components } from "../../../api/schema";
import { FlowResult, FlowShell, useFlowKey } from "./shared";

type InvitationDetailOut = components["schemas"]["InvitationDetailOut"];
type ConfirmInvitationOut = components["schemas"]["ConfirmInvitationOut"];

/** Accept a group invitation (``/api/members/public/confirm-invitation/{key}``). */
export function ConfirmInvitationFlow() {
  const key = useFlowKey();
  const query = useApiQuery(
    ["public", "confirm-invitation", key],
    () =>
      unwrap(
        client.GET("/api/members/public/confirm-invitation/{key}", {
          params: { path: { key } },
        }),
      ),
    { enabled: key !== "", retry: false },
  );

  if (!key) {
    return (
      <FlowShell title="Einladung annehmen">
        <FlowResult tone="error">Dieser Link ist ungültig (kein Schlüssel angegeben).</FlowResult>
      </FlowShell>
    );
  }

  return (
    <FlowShell title="Einladung annehmen">
      <QueryBoundary query={query}>
        {(data: InvitationDetailOut) => <ConfirmStep flowKey={key} detail={data} />}
      </QueryBoundary>
    </FlowShell>
  );
}

function ConfirmStep({ flowKey, detail }: { flowKey: string; detail: InvitationDetailOut }) {
  const [done, setDone] = useState<ConfirmInvitationOut | null>(null);

  const mutation = useApiMutation(
    () =>
      unwrap(
        client.POST("/api/members/public/confirm-invitation/{key}", {
          params: { path: { key: flowKey } },
        }),
      ),
    { onSuccess: (data: ConfirmInvitationOut) => setDone(data) },
  );

  if (done) {
    return (
      <div className="stack">
        <FlowResult tone="success">
          Super! Du hast die Einladung in die Gruppe <strong>{done.groupname}</strong> angenommen.
          Wir freuen uns auf dich!
        </FlowResult>
        <NextSteps detail={detail} />
      </div>
    );
  }

  // Opened the link again after accepting: say so instead of offering the button.
  if (detail.confirmed) {
    return (
      <div className="stack">
        <FlowResult tone="success">
          Du hast die Einladung in die Gruppe <strong>{detail.groupname}</strong> bereits
          angenommen.
        </FlowResult>
        <NextSteps detail={detail} />
      </div>
    );
  }

  const items: [string, string][] = [["Gruppe", detail.groupname], ["Termine", detail.timeinfo]];
  if (detail.contact_email) items.push(["Kontakt", detail.contact_email]);

  return (
    <div className="stack">
      <p className="muted">Du wurdest in eine Gruppe eingeladen:</p>
      <DetailList items={items} />
      {mutation.error && <FlowResult tone="error">{mutation.error.message}</FlowResult>}
      <div className="row-actions">
        <Button onClick={() => mutation.mutate(undefined)} busy={mutation.isPending}>
          Einladung annehmen
        </Button>
      </div>
    </div>
  );
}

/**
 * When the group meets (a sentence of the deployment's texts, empty when the
 * group has no times), and whom to tell if it doesn't work out after all.
 */
function NextSteps({ detail }: { detail: InvitationDetailOut }) {
  return (
    <p className="muted">
      {detail.timeinfo && <>{detail.timeinfo} </>}
      Die Gruppenleitung weiß Bescheid.
      {detail.contact_email && (
        <>
          {" "}
          Falls du doch nicht kommen kannst, melde dich bitte bei{" "}
          <a href={`mailto:${detail.contact_email}`}>{detail.contact_email}</a>.
        </>
      )}
    </p>
  );
}
