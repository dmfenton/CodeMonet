/**
 * Browser side of passkey sign-in. Fenton Identity is the one WebAuthn relying
 * party (`dmfenton.net`); the ceremony runs here with `navigator.credentials` and
 * every Identity call goes through Code Monet's server relay (Identity has no CORS).
 * Identity verifies the browser origin, https://monet.dmfenton.net.
 */

import { base64Url, fromBase64Url, type PasskeyCredentialJSON } from '@code-monet/shared';

interface Descriptor {
  id: string;
  type: 'public-key';
  transports?: AuthenticatorTransport[];
}

/** Identity's `navigator.credentials.get` options, base64url strings as sent. */
export interface PasskeySignInOptionsJSON {
  rpId: string;
  challenge: string;
  timeout?: number;
  userVerification?: UserVerificationRequirement;
  allowCredentials?: Descriptor[];
}

/** Identity's `navigator.credentials.create` options, base64url strings as sent. */
export interface PasskeyRegistrationOptionsJSON {
  rp: { id: string; name: string };
  user: { id: string; name: string; displayName: string };
  challenge: string;
  pubKeyCredParams: PublicKeyCredentialParameters[];
  timeout?: number;
  attestation?: AttestationConveyancePreference;
  authenticatorSelection?: AuthenticatorSelectionCriteria;
  excludeCredentials?: Descriptor[];
}

export class PasskeyCanceledError extends Error {
  constructor() {
    super('passkey sheet dismissed');
    this.name = 'PasskeyCanceledError';
  }
}

export function passkeysSupported(): boolean {
  return typeof window !== 'undefined' && typeof window.PublicKeyCredential === 'function';
}

function buffer(value: string): ArrayBuffer {
  const bytes = fromBase64Url(value);
  return bytes.buffer.slice(bytes.byteOffset, bytes.byteOffset + bytes.byteLength) as ArrayBuffer;
}

function descriptor(value: Descriptor): PublicKeyCredentialDescriptor {
  return { id: buffer(value.id), type: value.type, transports: value.transports };
}

function encode(value: ArrayBuffer | null | undefined): string | undefined {
  return value ? base64Url(new Uint8Array(value)) : undefined;
}

export function signInRequestOptions(
  options: PasskeySignInOptionsJSON
): PublicKeyCredentialRequestOptions {
  return {
    rpId: options.rpId,
    challenge: buffer(options.challenge),
    timeout: options.timeout,
    userVerification: options.userVerification ?? 'required',
    allowCredentials: (options.allowCredentials ?? []).map(descriptor),
  };
}

export function registrationCreationOptions(
  options: PasskeyRegistrationOptionsJSON
): PublicKeyCredentialCreationOptions {
  return {
    rp: options.rp,
    user: { ...options.user, id: buffer(options.user.id) },
    challenge: buffer(options.challenge),
    pubKeyCredParams: options.pubKeyCredParams,
    timeout: options.timeout,
    attestation: options.attestation,
    authenticatorSelection: options.authenticatorSelection,
    excludeCredentials: (options.excludeCredentials ?? []).map(descriptor),
  };
}

/** WebAuthn JSON (`PublicKeyCredential.toJSON()`), built by hand for older browsers. */
export function credentialJSON(credential: PublicKeyCredential): PasskeyCredentialJSON {
  const response = credential.response;
  const fields: Record<string, string> = {
    clientDataJSON: base64Url(new Uint8Array(response.clientDataJSON)),
  };
  if ('attestationObject' in response) {
    const attestation = response as AuthenticatorAttestationResponse;
    fields.attestationObject = base64Url(new Uint8Array(attestation.attestationObject));
  } else {
    const assertion = response as AuthenticatorAssertionResponse;
    fields.authenticatorData = base64Url(new Uint8Array(assertion.authenticatorData));
    fields.signature = base64Url(new Uint8Array(assertion.signature));
    const userHandle = encode(assertion.userHandle);
    if (userHandle) fields.userHandle = userHandle;
  }
  const rawId = base64Url(new Uint8Array(credential.rawId));
  return { id: rawId, rawId, type: 'public-key', response: fields, clientExtensionResults: {} };
}

function isCancel(error: unknown): boolean {
  return (
    error instanceof DOMException &&
    (error.name === 'NotAllowedError' || error.name === 'AbortError')
  );
}

async function ceremony(run: () => Promise<Credential | null>): Promise<PasskeyCredentialJSON> {
  let credential: Credential | null;
  try {
    credential = await run();
  } catch (error) {
    if (isCancel(error)) throw new PasskeyCanceledError();
    throw error;
  }
  if (!(credential instanceof PublicKeyCredential)) throw new PasskeyCanceledError();
  return credentialJSON(credential);
}

export function assertPasskey(options: PasskeySignInOptionsJSON): Promise<PasskeyCredentialJSON> {
  return ceremony(() => navigator.credentials.get({ publicKey: signInRequestOptions(options) }));
}

export function createPasskey(
  options: PasskeyRegistrationOptionsJSON
): Promise<PasskeyCredentialJSON> {
  return ceremony(() =>
    navigator.credentials.create({ publicKey: registrationCreationOptions(options) })
  );
}
