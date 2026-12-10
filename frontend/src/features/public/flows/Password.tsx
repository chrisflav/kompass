import { useState } from "react";
import { Link } from "react-router-dom";

import { client, unwrap } from "../../../api/http";
import { useApiMutation, useApiQuery } from "../../../api/hooks";
import { Button, Field, QueryBoundary } from "../../../components/ui";
import type { components } from "../../../api/schema";
import { FlowResult, FlowShell, useFlowKey } from "./shared";

type RegisterInfo = components["schemas"]["RegisterInfo"];
type RegisterIn = components["schemas"]["RegisterIn"];
type RegisterResult = components["schemas"]["RegisterResult"];
type LoginKeyVerifyOut = components["schemas"]["LoginKeyVerifyOut"];

/** Set / reset the Kompass login password (``/api/logindata/register``). */
export function PasswordFlow() {
  const key = useFlowKey();
  const query = useApiQuery(
    ["public", "register-key", key],
    () => unwrap(client.GET("/api/logindata/register", { params: { query: { key } } })),
    { enabled: key !== "", retry: false },
  );

  if (!key) {
    return (
      <FlowShell title="Passwort setzen">
        <FlowResult tone="error">Dieser Link ist ungültig (kein Schlüssel angegeben).</FlowResult>
      </FlowShell>
    );
  }

  return (
    <FlowShell title="Passwort setzen">
      <QueryBoundary query={query}>
        {(info: RegisterInfo) => <PasswordForm flowKey={key} info={info} />}
      </QueryBoundary>
    </FlowShell>
  );
}

/**
 * The registration password first, as the old page asked for it: only then does
 * the key show more than the member's first name, the suggested username.
 */
function PasswordForm({ flowKey, info }: { flowKey: string; info: RegisterInfo }) {
  const [registrationPassword, setRegistrationPassword] = useState("");
  const [verified, setVerified] = useState<LoginKeyVerifyOut | null>(null);

  const verify = useApiMutation(
    () =>
      unwrap(
        client.POST("/api/logindata/register/verify", {
          body: { key: flowKey, registration_password: registrationPassword },
        }),
      ),
    { onSuccess: (data: LoginKeyVerifyOut) => setVerified(data) },
  );

  if (verified) {
    return (
      <CredentialsForm
        flowKey={flowKey}
        registrationPassword={registrationPassword}
        verified={verified}
      />
    );
  }

  return (
    <form
      className="stack"
      onSubmit={(e) => {
        e.preventDefault();
        verify.mutate(undefined);
      }}
    >
      <p className="muted">
        Hallo {info.name},{" "}
        {info.is_reset_mode
          ? "um dein Passwort neu zu setzen, gib bitte das Anmeldepasswort ein, das du bekommen hast."
          : "um deinen Zugang einzurichten, gib bitte das Anmeldepasswort ein, das du bekommen hast."}
      </p>
      <Field label="Anmeldepasswort" hint="Das gemeinsame Passwort aus deiner Einladung.">
        <input
          type="password"
          required
          value={registrationPassword}
          onChange={(e) => setRegistrationPassword(e.target.value)}
        />
      </Field>
      {verify.error && <FlowResult tone="error">{verify.error.message}</FlowResult>}
      <div className="row-actions">
        <Button type="submit" busy={verify.isPending}>
          Weiter
        </Button>
      </div>
    </form>
  );
}

function CredentialsForm({
  flowKey,
  registrationPassword,
  verified,
}: {
  flowKey: string;
  registrationPassword: string;
  verified: LoginKeyVerifyOut;
}) {
  const [username, setUsername] = useState(verified.suggested_username);
  const [pw1, setPw1] = useState("");
  const [pw2, setPw2] = useState("");
  const [done, setDone] = useState<RegisterResult | null>(null);

  const mutation = useApiMutation(
    () => {
      const body: RegisterIn = {
        key: flowKey,
        registration_password: registrationPassword,
        new_password1: pw1,
        new_password2: pw2,
        username: verified.is_reset_mode ? null : username,
      };
      return unwrap(client.POST("/api/logindata/register", { body }));
    },
    { onSuccess: (data: RegisterResult) => setDone(data) },
  );

  if (done) {
    return (
      <div className="stack">
        <FlowResult tone="success">
          {done.is_reset_mode
            ? "Dein Passwort wurde geändert."
            : "Dein Konto wurde erstellt."}
        </FlowResult>
        <div className="row-actions">
          <Link to="/login" className="btn">
            Zur Anmeldung
          </Link>
        </div>
      </div>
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
        {verified.is_reset_mode ? "Setze hier ein neues Passwort." : "Richte hier deinen Zugang ein."}
      </p>
      {!verified.is_reset_mode && (
        <Field label="Benutzername">
          <input value={username} onChange={(e) => setUsername(e.target.value)} />
        </Field>
      )}
      <Field label="Neues Passwort">
        <input type="password" value={pw1} onChange={(e) => setPw1(e.target.value)} />
      </Field>
      <Field label="Passwort wiederholen">
        <input type="password" value={pw2} onChange={(e) => setPw2(e.target.value)} />
      </Field>
      {mutation.error && <FlowResult tone="error">{mutation.error.message}</FlowResult>}
      <div className="row-actions">
        <Button type="submit" busy={mutation.isPending}>
          Passwort speichern
        </Button>
      </div>
    </form>
  );
}
