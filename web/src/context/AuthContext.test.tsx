import { act, renderHook, waitFor } from '@testing-library/react';
import React from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { AuthProvider, useAuth } from './AuthContext';

function token(exp: number): string {
  const encode = (value: object): string =>
    btoa(JSON.stringify(value)).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/g, '');
  return `${encode({ alg: 'RS256', typ: 'JWT' })}.${encode({ sub: 'owner-1', exp })}.signature`;
}

function response(ok: boolean, body: object, status = ok ? 200 : 400): Response {
  return { ok, status, json: async () => body } as Response;
}

const unavailable = (): Response => response(false, { detail: 'unavailable' }, 503);

describe('AuthContext', () => {
  const fetchMock = vi.fn<typeof fetch>();
  const wrapper = ({ children }: { children: React.ReactNode }): React.ReactElement => (
    <AuthProvider>{children}</AuthProvider>
  );

  beforeEach(() => {
    vi.stubGlobal('fetch', fetchMock);
    localStorage.clear();
    fetchMock.mockReset();
  });

  afterEach(() => vi.unstubAllGlobals());

  it('requires the provider', () => {
    expect(() => renderHook(() => useAuth())).toThrow(
      'useAuth must be used within an AuthProvider'
    );
  });

  it('starts unauthenticated without a stored session', async () => {
    const { result } = renderHook(() => useAuth(), { wrapper });
    await waitFor(() => expect(result.current.isLoading).toBe(false));
    expect(result.current.isAuthenticated).toBe(false);
  });

  it('restores a valid platform session through the CodeMonet user boundary', async () => {
    localStorage.setItem('auth_access_token', token(Math.floor(Date.now() / 1000) + 3600));
    fetchMock.mockResolvedValueOnce(response(true, { id: 'user-1', email: 'owner@example.com' }));

    const { result } = renderHook(() => useAuth(), { wrapper });
    await waitFor(() => expect(result.current.isAuthenticated).toBe(true));

    expect(result.current.user).toEqual({ id: 'user-1', email: 'owner@example.com' });
    expect(fetchMock).toHaveBeenCalledWith(
      expect.stringContaining('/auth/me'),
      expect.objectContaining({
        headers: expect.objectContaining({ Authorization: expect.any(String) }),
      })
    );
  });

  it('rotates an expired session using the platform refresh token', async () => {
    const refreshed = token(Math.floor(Date.now() / 1000) + 3600);
    localStorage.setItem('auth_access_token', token(Math.floor(Date.now() / 1000) - 60));
    localStorage.setItem('auth_refresh_token', 'refresh-1');
    fetchMock
      .mockResolvedValueOnce(
        response(true, {
          access_token: refreshed,
          refresh_token: 'refresh-2',
          expires_in: 3600,
          token_type: 'Bearer',
        })
      )
      .mockResolvedValueOnce(response(true, { id: 'user-1', email: 'owner@example.com' }));

    const { result } = renderHook(() => useAuth(), { wrapper });
    await waitFor(() => expect(result.current.isAuthenticated).toBe(true));

    expect(localStorage.getItem('auth_access_token')).toBe(refreshed);
    expect(localStorage.getItem('auth_refresh_token')).toBe('refresh-2');
    expect(fetchMock.mock.calls[0]?.[0]).toBe('/api/auth/identity/token');
  });

  it('keeps the stored session and retries when the server cannot give a verdict', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const accessToken = token(Math.floor(Date.now() / 1000) + 3600);
    localStorage.setItem('auth_access_token', accessToken);
    localStorage.setItem('auth_refresh_token', 'refresh-1');
    fetchMock
      .mockResolvedValueOnce(unavailable())
      .mockResolvedValueOnce(response(true, { id: 'user-1', email: 'owner@example.com' }));

    const { result } = renderHook(() => useAuth(), { wrapper });
    await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(1));
    expect(result.current.isLoading).toBe(true);
    expect(localStorage.getItem('auth_access_token')).toBe(accessToken);

    await act(async () => {
      await vi.advanceTimersByTimeAsync(2_000);
    });
    await waitFor(() => expect(result.current.isAuthenticated).toBe(true));
    expect(localStorage.getItem('auth_refresh_token')).toBe('refresh-1');
    vi.useRealTimers();
  });

  it('persists rotated tokens even when the user lookup is unavailable', async () => {
    const refreshed = token(Math.floor(Date.now() / 1000) + 3600);
    localStorage.setItem('auth_access_token', token(Math.floor(Date.now() / 1000) - 60));
    localStorage.setItem('auth_refresh_token', 'refresh-1');
    fetchMock
      .mockResolvedValueOnce(
        response(true, {
          access_token: refreshed,
          refresh_token: 'refresh-2',
          expires_in: 3600,
          token_type: 'Bearer',
        })
      )
      .mockResolvedValueOnce(unavailable());

    const { result } = renderHook(() => useAuth(), { wrapper });
    await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(2));

    expect(result.current.isAuthenticated).toBe(false);
    expect(result.current.isLoading).toBe(true);
    expect(localStorage.getItem('auth_refresh_token')).toBe('refresh-2');
  });

  it('signs out when identity definitively rejects the refresh token', async () => {
    localStorage.setItem('auth_access_token', token(Math.floor(Date.now() / 1000) - 60));
    localStorage.setItem('auth_refresh_token', 'revoked');
    fetchMock.mockResolvedValueOnce(response(false, { error: 'invalid_grant' }, 400));

    const { result } = renderHook(() => useAuth(), { wrapper });
    await waitFor(() => expect(result.current.isLoading).toBe(false));

    expect(result.current.isAuthenticated).toBe(false);
    expect(localStorage.getItem('auth_refresh_token')).toBeNull();
  });

  it('recovers a rejected socket token by refreshing the session', async () => {
    const first = token(Math.floor(Date.now() / 1000) + 3600);
    const refreshed = token(Math.floor(Date.now() / 1000) + 7200);
    localStorage.setItem('auth_access_token', first);
    localStorage.setItem('auth_refresh_token', 'refresh-1');
    fetchMock
      .mockResolvedValueOnce(response(true, { id: 'user-1', email: 'owner@example.com' }))
      .mockResolvedValueOnce(
        response(true, {
          access_token: refreshed,
          refresh_token: 'refresh-2',
          expires_in: 3600,
          token_type: 'Bearer',
        })
      )
      .mockResolvedValueOnce(response(true, { id: 'user-1', email: 'owner@example.com' }));
    const { result } = renderHook(() => useAuth(), { wrapper });
    await waitFor(() => expect(result.current.accessToken).toBe(first));

    act(() => result.current.recoverSession());

    await waitFor(() => expect(result.current.accessToken).toBe(refreshed));
    expect(result.current.isAuthenticated).toBe(true);
  });

  it('requests a PKCE authorization link from shared identity', async () => {
    fetchMock.mockResolvedValueOnce(response(true, {}));
    const { result } = renderHook(() => useAuth(), { wrapper });
    await waitFor(() => expect(result.current.isLoading).toBe(false));

    await act(async () => {
      expect(await result.current.requestMagicLink('owner@example.com')).toEqual({ success: true });
    });

    const [url, init] = fetchMock.mock.calls[0] ?? [];
    // Identity serves no CORS: the server relay adds the client ID and callback URL.
    expect(url).toBe('/api/auth/identity/authorization/requests');
    expect(JSON.parse(String(init?.body))).toEqual({
      email: 'owner@example.com',
      code_challenge: expect.any(String),
    });
    expect(localStorage.getItem('auth_code_verifier')).toBeTruthy();
  });

  it('exchanges a one-time platform code and establishes the local user session', async () => {
    const accessToken = token(Math.floor(Date.now() / 1000) + 3600);
    localStorage.setItem('auth_code_verifier', 'verifier');
    fetchMock
      .mockResolvedValueOnce(
        response(true, {
          access_token: accessToken,
          refresh_token: 'refresh-token',
          expires_in: 3600,
          token_type: 'Bearer',
        })
      )
      .mockResolvedValueOnce(response(true, { id: 'user-1', email: 'owner@example.com' }));
    const { result } = renderHook(() => useAuth(), { wrapper });
    await waitFor(() => expect(result.current.isLoading).toBe(false));

    await act(async () => {
      expect(await result.current.exchangeAuthorizationCode('authorization-code')).toEqual({
        success: true,
      });
    });

    expect(result.current.isAuthenticated).toBe(true);
    expect(localStorage.getItem('auth_code_verifier')).toBeNull();
    expect(localStorage.getItem('auth_refresh_token')).toBe('refresh-token');
  });

  it('rejects a callback that did not originate on this device', async () => {
    const { result } = renderHook(() => useAuth(), { wrapper });
    await waitFor(() => expect(result.current.isLoading).toBe(false));
    await expect(result.current.exchangeAuthorizationCode('code')).resolves.toEqual({
      success: false,
      error: 'Sign-in request expired on this device',
    });
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it('deduplicates concurrent callback delivery', async () => {
    const accessToken = token(Math.floor(Date.now() / 1000) + 3600);
    localStorage.setItem('auth_code_verifier', 'verifier');
    fetchMock
      .mockResolvedValueOnce(
        response(true, {
          access_token: accessToken,
          refresh_token: 'refresh-token',
          expires_in: 3600,
          token_type: 'Bearer',
        })
      )
      .mockResolvedValueOnce(response(true, { id: 'user-1', email: 'owner@example.com' }));
    const { result } = renderHook(() => useAuth(), { wrapper });
    await waitFor(() => expect(result.current.isLoading).toBe(false));

    const first = result.current.exchangeAuthorizationCode('authorization-code');
    const duplicate = result.current.exchangeAuthorizationCode('authorization-code');

    expect(duplicate).toBe(first);
    await expect(first).resolves.toEqual({ success: true });
    expect(fetchMock).toHaveBeenCalledTimes(2);
  });

  it('clears the complete local session on sign out', async () => {
    localStorage.setItem('auth_access_token', 'access');
    localStorage.setItem('auth_refresh_token', 'refresh');
    localStorage.setItem('auth_code_verifier', 'verifier');
    vi.useFakeTimers({ shouldAdvanceTime: true });
    // No verdict from identity: recovery is retrying when the user signs out.
    fetchMock.mockRejectedValue(new TypeError('network down'));
    const { result } = renderHook(() => useAuth(), { wrapper });
    await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(1));

    act(() => result.current.signOut());
    await act(async () => {
      await vi.advanceTimersByTimeAsync(60_000);
    });

    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(result.current.isAuthenticated).toBe(false);
    expect(result.current.isLoading).toBe(false);
    vi.useRealTimers();
    expect(localStorage.getItem('auth_access_token')).toBeNull();
    expect(localStorage.getItem('auth_refresh_token')).toBeNull();
    expect(localStorage.getItem('auth_code_verifier')).toBeNull();
  });

  describe('passkeys', () => {
    class FakePublicKeyCredential {
      rawId = new Uint8Array([1, 2]).buffer;
      response = {
        clientDataJSON: new Uint8Array([3]).buffer,
        authenticatorData: new Uint8Array([4]).buffer,
        signature: new Uint8Array([5]).buffer,
        userHandle: null,
      };
    }

    function stubCredentials(get: () => Promise<unknown>): void {
      vi.stubGlobal('PublicKeyCredential', FakePublicKeyCredential);
      Object.defineProperty(navigator, 'credentials', { value: { get }, configurable: true });
    }

    it('signs in with a passkey through the relay and the user boundary', async () => {
      const accessToken = token(Math.floor(Date.now() / 1000) + 3600);
      stubCredentials(async () => new FakePublicKeyCredential());
      const { result } = renderHook(() => useAuth(), { wrapper });
      await waitFor(() => expect(result.current.isLoading).toBe(false));
      fetchMock
        .mockResolvedValueOnce(
          response(true, {
            challenge_id: 'ch',
            public_key: { rpId: 'dmfenton.net', challenge: 'AQ' },
          })
        )
        .mockResolvedValueOnce(
          response(true, {
            access_token: accessToken,
            refresh_token: 'refresh-token',
            expires_in: 900,
            token_type: 'Bearer',
          })
        )
        .mockResolvedValueOnce(response(true, { id: 'user-1', email: 'owner@example.com' }));

      await act(async () => {
        expect(await result.current.signInWithPasskey()).toEqual({ success: true });
      });

      expect(result.current.isAuthenticated).toBe(true);
      const [, grant] = fetchMock.mock.calls[1] ?? [];
      expect(fetchMock.mock.calls[0]?.[0]).toBe('/api/auth/identity/passkeys/sign-in/options');
      expect(JSON.parse(String(grant?.body))).toEqual({
        grant_type: 'passkey',
        challenge_id: 'ch',
        credential: {
          id: 'AQI',
          rawId: 'AQI',
          type: 'public-key',
          response: { clientDataJSON: 'Aw', authenticatorData: 'BA', signature: 'BQ' },
          clientExtensionResults: {},
        },
      });
    });

    it('treats a dismissed sheet as nothing to show', async () => {
      stubCredentials(async () => {
        throw new DOMException('dismissed', 'NotAllowedError');
      });
      const { result } = renderHook(() => useAuth(), { wrapper });
      await waitFor(() => expect(result.current.isLoading).toBe(false));
      fetchMock.mockResolvedValueOnce(
        response(true, {
          challenge_id: 'ch',
          public_key: { rpId: 'dmfenton.net', challenge: 'AQ' },
        })
      );

      await act(async () => {
        expect(await result.current.signInWithPasskey()).toEqual({
          success: false,
          canceled: true,
        });
      });
      expect(fetchMock).toHaveBeenCalledTimes(1);
      expect(result.current.isAuthenticated).toBe(false);
    });
  });
});
