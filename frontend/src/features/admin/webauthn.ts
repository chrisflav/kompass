/**
 * The browser half of registering and using a security key. The server sends the
 * creation options as JSON with base64url strings where the WebAuthn API takes
 * binary buffers, and verifies the answer as JSON again; this converts both
 * ways and checks nothing itself.
 */

type Json = Record<string, unknown>;

const NO_ANSWER = "Der Sicherheitsschlüssel hat nicht geantwortet.";

/** A security key that failed in the browser, with a message saying why. */
export class WebAuthnError extends Error {}

/**
 * What a failed `navigator.credentials` call means, by the `DOMException` name
 * the browser gave it. `rpId` is the domain the options asked for.
 */
export function describeWebAuthnError(err: unknown, rpId?: string): string {
  const name = err instanceof Error || err instanceof DOMException ? err.name : "Error";
  switch (name) {
    case "NotAllowedError":
      return "Die Abfrage des Sicherheitsschlüssels wurde abgebrochen oder ist abgelaufen.";
    case "SecurityError":
      return (
        `Diese Adresse (${window.location.hostname}) darf keine Sicherheitsschlüssel für ${rpId ?? "?"} ` +
        "verwenden. Bitte gib den Administrator*innen Bescheid."
      );
    case "InvalidStateError":
      return "Dieser Sicherheitsschlüssel ist bereits registriert oder kann hier nicht verwendet werden.";
    case "NotSupportedError":
      return "Dieser Browser oder Sicherheitsschlüssel unterstützt nicht, was hier nötig ist.";
    default:
      return `Der Sicherheitsschlüssel konnte nicht verwendet werden (${name}).`;
  }
}

/** Ask the browser, turning whatever goes wrong into a `WebAuthnError`. */
async function ask(request: () => Promise<Credential | null>, rpId?: string): Promise<PublicKeyCredential> {
  let credential: Credential | null;
  try {
    credential = await request();
  } catch (err) {
    console.error("WebAuthn failed:", err);
    throw new WebAuthnError(describeWebAuthnError(err, rpId));
  }
  if (!credential) throw new WebAuthnError(NO_ANSWER);
  return credential as PublicKeyCredential;
}

export function webauthnSupported(): boolean {
  return typeof window !== "undefined" && "PublicKeyCredential" in window && !!navigator.credentials;
}

function toBytes(base64url: string): ArrayBuffer {
  const base64 = base64url.replace(/-/g, "+").replace(/_/g, "/");
  const binary = atob(base64 + "===".slice((base64.length + 3) % 4));
  const bytes = new Uint8Array(binary.length);
  for (let i = 0; i < binary.length; i++) bytes[i] = binary.charCodeAt(i);
  return bytes.buffer;
}

function toBase64url(buffer: ArrayBuffer): string {
  const bytes = new Uint8Array(buffer);
  let binary = "";
  for (let i = 0; i < bytes.length; i++) binary += String.fromCharCode(bytes[i]);
  return btoa(binary).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}

/** Run `navigator.credentials.create` with the server's options; the answer as JSON. */
export async function createCredential(options: Json): Promise<Json> {
  const user = options.user as Json;
  const exclude = (options.excludeCredentials as Json[] | undefined) ?? [];
  const publicKey = {
    ...options,
    challenge: toBytes(options.challenge as string),
    user: { ...user, id: toBytes(user.id as string) },
    excludeCredentials: exclude.map((c) => ({ ...c, id: toBytes(c.id as string) })),
  } as unknown as PublicKeyCredentialCreationOptions;
  const rp = options.rp as Json | undefined;
  const credential = await ask(() => navigator.credentials.create({ publicKey }), rp?.id as string | undefined);
  const response = credential.response as AuthenticatorAttestationResponse;
  return {
    id: credential.id,
    rawId: toBase64url(credential.rawId),
    type: credential.type,
    response: {
      clientDataJSON: toBase64url(response.clientDataJSON),
      attestationObject: toBase64url(response.attestationObject),
      transports: response.getTransports?.() ?? [],
    },
    clientExtensionResults: credential.getClientExtensionResults(),
  };
}

/** Run `navigator.credentials.get` with the server's options; the answer as JSON. */
export async function getCredential(options: Json): Promise<Json> {
  const allow = (options.allowCredentials as Json[] | undefined) ?? [];
  const publicKey = {
    ...options,
    challenge: toBytes(options.challenge as string),
    allowCredentials: allow.map((c) => ({ ...c, id: toBytes(c.id as string) })),
  } as unknown as PublicKeyCredentialRequestOptions;
  const credential = await ask(() => navigator.credentials.get({ publicKey }), options.rpId as string | undefined);
  const response = credential.response as AuthenticatorAssertionResponse;
  return {
    id: credential.id,
    rawId: toBase64url(credential.rawId),
    type: credential.type,
    response: {
      clientDataJSON: toBase64url(response.clientDataJSON),
      authenticatorData: toBase64url(response.authenticatorData),
      signature: toBase64url(response.signature),
      userHandle: response.userHandle ? toBase64url(response.userHandle) : null,
    },
    clientExtensionResults: credential.getClientExtensionResults(),
  };
}
