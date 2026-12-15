import {
  base64Url,
  exchangePasskeyAssertion,
  fromBase64Url,
  refreshPlatformSession,
  requestPlatformAuthorization,
} from '@code-monet/shared';
import { afterEach, describe, expect, it, vi } from 'vitest';
import {
  credentialJSON,
  registrationCreationOptions,
  signInRequestOptions,
} from '../auth/passkeys';

const bytes = (...values: number[]): ArrayBuffer => new Uint8Array(values).buffer;

describe('passkey ceremony helpers', () => {
  it('decodes Identity sign-in options for navigator.credentials.get', () => {
    const challenge = base64Url(new Uint8Array([1, 2, 3, 250]));
    const options = signInRequestOptions({ rpId: 'dmfenton.net', challenge });
    expect(options.rpId).toBe('dmfenton.net');
    expect(new Uint8Array(options.challenge as ArrayBuffer)).toEqual(
      new Uint8Array([1, 2, 3, 250])
    );
    expect(options.userVerification).toBe('required');
  });

  it('decodes registration options, including the user handle and exclusions', () => {
    const options = registrationCreationOptions({
      rp: { id: 'dmfenton.net', name: 'Fenton' },
      user: { id: 'YWN0b3ItMQ', name: 'a@b.c', displayName: 'a@b.c' },
      challenge: 'AQID',
      pubKeyCredParams: [{ alg: -7, type: 'public-key' }],
      excludeCredentials: [{ id: 'DOZ9wH9bfVJpRkCtTSgjmQ', type: 'public-key' }],
    });
    expect(new TextDecoder().decode(options.user.id as ArrayBuffer)).toBe('actor-1');
    expect(options.excludeCredentials).toHaveLength(1);
  });

  it('encodes an assertion as WebAuthn JSON with base64url fields', () => {
    const credential = {
      rawId: bytes(12, 230, 125),
      response: {
        clientDataJSON: bytes(123, 125),
        authenticatorData: bytes(1),
        signature: bytes(2, 3),
        userHandle: bytes(97),
      },
    } as unknown as PublicKeyCredential;
    expect(credentialJSON(credential)).toEqual({
      id: 'DOZ9',
      rawId: 'DOZ9',
      type: 'public-key',
      response: {
        clientDataJSON: 'e30',
        authenticatorData: 'AQ',
        signature: 'AgM',
        userHandle: 'YQ',
      },
      clientExtensionResults: {},
    });
  });

  it('round-trips base64url', () => {
    const value = new Uint8Array([255, 254, 0, 62, 63]);
    expect(fromBase64Url(base64Url(value))).toEqual(value);
  });
});

describe('identity relay requests', () => {
  afterEach(() => vi.unstubAllGlobals());

  it('send every Identity call to the same-origin relay, never to Identity', async () => {
    const fetchMock = vi.fn().mockResolvedValue(new Response('{}'));
    vi.stubGlobal('fetch', fetchMock);

    await requestPlatformAuthorization('/api', 'a@b.c', 'x'.repeat(43));
    await refreshPlatformSession('/api', 'refresh');
    await exchangePasskeyAssertion('/api', 'ch', {
      id: 'a',
      rawId: 'a',
      type: 'public-key',
      response: {},
      clientExtensionResults: {},
    });

    const calls = fetchMock.mock.calls as [string, RequestInit][];
    expect(calls.map(([url]) => url)).toEqual([
      '/api/auth/identity/authorization/requests',
      '/api/auth/identity/token',
      '/api/auth/identity/token',
    ]);
    expect(JSON.parse(calls[2]![1].body as string)).toMatchObject({
      grant_type: 'passkey',
      challenge_id: 'ch',
    });
    expect(calls.every(([url]) => !url.includes('identity.dmfenton.net'))).toBe(true);
  });
});
