import { useState } from "react";

import { client, unwrap } from "../../../api/http";
import { useApiMutation, useApiQuery } from "../../../api/hooks";
import { Button, Field, formatDateTime, QueryBoundary } from "../../../components/ui";
import type { components } from "../../../api/schema";
import { FlowResult, FlowShell, useFlowKey } from "./shared";

type ExcursionRegistrationOut = components["schemas"]["ExcursionRegistrationOut"];

const RESULT: Record<ExcursionRegistrationOut["status"], string> = {
  registered: "Du bist angemeldet.",
  declined: "Du hast abgesagt.",
  pending: "Du hast noch nicht geantwortet.",
};

/**
 * A member answers their invitation to an excursion
 * (``/api/members/public/excursion-registration/{key}``, #120): register with
 * the answer to the leaders' question, decline, or withdraw. When the
 * excursion asks for consent, registering needs its tick box (R4). Opening the link
 * only shows the excursion; the member may answer again until the deadline.
 */
export function ExcursionRegistrationFlow() {
  const key = useFlowKey();
  const query = useApiQuery(
    ["public", "excursion-registration", key],
    () =>
      unwrap(
        client.GET("/api/members/public/excursion-registration/{key}", {
          params: { path: { key } },
        }),
      ),
    { enabled: key !== "", retry: false },
  );

  return (
    <FlowShell title="Anmeldung zur Ausfahrt">
      {!key ? (
        <FlowResult tone="error">Dieser Link ist ungültig (kein Schlüssel angegeben).</FlowResult>
      ) : (
        <QueryBoundary query={query}>
          {(data: ExcursionRegistrationOut) => (
            <ExcursionRegistrationStep flowKey={key} initial={data} />
          )}
        </QueryBoundary>
      )}
    </FlowShell>
  );
}

function ExcursionRegistrationStep({
  flowKey,
  initial,
}: {
  flowKey: string;
  initial: ExcursionRegistrationOut;
}) {
  const [data, setData] = useState(initial);
  const [answered, setAnswered] = useState(false);
  const [answer, setAnswer] = useState(initial.answer);
  const [consent, setConsent] = useState(initial.consent);
  const mutation = useApiMutation(
    (attending: boolean) =>
      unwrap(
        client.POST("/api/members/public/excursion-registration/{key}", {
          params: { path: { key: flowKey } },
          body: { attending, answer, consent },
        }),
      ),
    {
      onSuccess: (next: ExcursionRegistrationOut) => {
        setData(next);
        setAnswer(next.answer);
        setConsent(next.consent);
        setAnswered(true);
      },
    },
  );
  const registered = data.status === "registered";

  return (
    <div className="stack">
      <p>Hallo {data.prename}, du bist zu dieser Ausfahrt eingeladen:</p>
      <h2 style={{ margin: 0 }}>{data.excursion}</h2>
      <p>
        {data.place && <>{data.place} · </>}
        {formatDateTime(data.begin)} bis {formatDateTime(data.end)}
        {data.leaders.length > 0 && <> · Leitung: {data.leaders.join(", ")}</>}
      </p>
      {data.description && <p style={{ whiteSpace: "pre-wrap" }}>{data.description}</p>}
      <p>Antworten bis {formatDateTime(data.deadline)}. Bis dahin kannst du deine Antwort ändern.</p>
      {(answered || data.status !== "pending") && (
        <FlowResult tone="success">{RESULT[data.status]}</FlowResult>
      )}
      {data.full && !registered && (
        <FlowResult tone="error">Die Ausfahrt ist leider ausgebucht.</FlowResult>
      )}
      {data.question && (
        <Field label={data.question}>
          <textarea rows={3} value={answer} onChange={(e) => setAnswer(e.target.value)} />
        </Field>
      )}
      {data.consent_text && (
        <label>
          <input
            type="checkbox"
            required
            checked={consent}
            onChange={(e) => setConsent(e.target.checked)}
          />{" "}
          {data.consent_text}
        </label>
      )}
      {mutation.error && <FlowResult tone="error">{mutation.error.message}</FlowResult>}
      <div className="row-actions">
        <Button
          onClick={() => mutation.mutate(true)}
          busy={mutation.isPending}
          disabled={(data.full && !registered) || (data.consent_text !== "" && !consent)}
        >
          {registered ? "Antwort ändern" : "Ich nehme teil"}
        </Button>
        {data.status !== "declined" && (
          <Button variant="ghost" onClick={() => mutation.mutate(false)} busy={mutation.isPending}>
            {registered ? "Anmeldung zurückziehen" : "Ich nehme nicht teil"}
          </Button>
        )}
      </div>
    </div>
  );
}
