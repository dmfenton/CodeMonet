/**
 * Fenton Identity calls for the web app, sent through Code Monet's own server
 * (`/auth/identity/*`, server/code_monet/auth/identity_relay.py): Identity serves
 * no CORS, so a browser cannot call it directly. The server adds the fixed client
 * ID and callback URL and returns Identity's status and body unchanged.
 */

export const IDENTITY_RELAY_PATH = '/auth/identity';

export interface PlatformTokenResponse {
  access_token: string;
  token_type: 'Bearer';
  expires_in: number;
  refresh_token: string;
}

/** A WebAuthn credential in its JSON form (`PublicKeyCredential.toJSON()`). */
export interface PasskeyCredentialJSON {
  id: string;
  rawId: string;
  type: 'public-key';
  response: Record<string, string>;
  clientExtensionResults: Record<string, never>;
}

export interface PasskeyChallenge<Options> {
  challenge_id: string;
  public_key: Options;
}

export interface PasskeySummary {
  id: string;
  created_at: string;
  last_used_at: string | null;
  created_by_client: string;
  backed_up: boolean;
}

export function base64Url(bytes: Uint8Array): string {
  let binary = '';
  for (const byte of bytes) binary += String.fromCharCode(byte);
  return btoa(binary).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/g, '');
}

export function fromBase64Url(value: string): Uint8Array {
  const base64 = value.replace(/-/g, '+').replace(/_/g, '/');
  const binary = atob(base64.padEnd(Math.ceil(base64.length / 4) * 4, '='));
  return Uint8Array.from(binary, (char) => char.charCodeAt(0));
}

function relay(
  apiUrl: string,
  path: string,
  init: { method?: string; body?: unknown; bearer?: string } = {}
): Promise<Response> {
  const headers: Record<string, string> = {};
  if (init.body !== undefined) headers['Content-Type'] = 'application/json';
  if (init.bearer) headers.Authorization = `Bearer ${init.bearer}`;
  return fetch(`${apiUrl}${IDENTITY_RELAY_PATH}${path}`, {
    method: init.method ?? 'POST',
    headers,
    body: init.body === undefined ? undefined : JSON.stringify(init.body),
  });
}

export function requestPlatformAuthorization(
  apiUrl: string,
  email: string,
  codeChallenge: string
): Promise<Response> {
  return relay(apiUrl, '/authorization/requests', {
    body: { email, code_challenge: codeChallenge },
  });
}

export function exchangePlatformAuthorizationCode(
  apiUrl: string,
  code: string,
  codeVerifier: string
): Promise<Response> {
  return relay(apiUrl, '/token', {
    body: { grant_type: 'authorization_code', code, code_verifier: codeVerifier },
  });
}

export function refreshPlatformSession(apiUrl: string, refreshToken: string): Promise<Response> {
  return relay(apiUrl, '/token', {
    body: { grant_type: 'refresh_token', refresh_token: refreshToken },
  });
}

export function requestPasskeySignInOptions(apiUrl: string): Promise<Response> {
  return relay(apiUrl, '/passkeys/sign-in/options', { body: {} });
}

export function exchangePasskeyAssertion(
  apiUrl: string,
  challengeId: string,
  credential: PasskeyCredentialJSON
): Promise<Response> {
  return relay(apiUrl, '/token', {
    body: { grant_type: 'passkey', challenge_id: challengeId, credential },
  });
}

export function requestPasskeyRegistrationOptions(
  apiUrl: string,
  bearer: string
): Promise<Response> {
  return relay(apiUrl, '/passkeys/registration/options', { body: {}, bearer });
}

export function registerPasskey(
  apiUrl: string,
  bearer: string,
  challengeId: string,
  credential: PasskeyCredentialJSON
): Promise<Response> {
  return relay(apiUrl, '/passkeys/registration', {
    body: { challenge_id: challengeId, credential },
    bearer,
  });
}

export function listPasskeys(apiUrl: string, bearer: string): Promise<Response> {
  return relay(apiUrl, '/passkeys', { method: 'GET', bearer });
}

export function removePasskey(apiUrl: string, bearer: string, id: string): Promise<Response> {
  return relay(apiUrl, `/passkeys/${encodeURIComponent(id)}`, { method: 'DELETE', bearer });
}
