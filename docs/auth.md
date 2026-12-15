# Authentication

Production authentication is owned by Fenton Identity at `https://identity.dmfenton.net`.
CodeMonet is an OAuth public client (`net.dmfenton.codemonet`) using authorization code flow with
PKCE. The API accepts only RS256 platform access tokens for audience `codemonet-api` and the
`fenton` household.

## Sign-in flow

1. The client creates a random PKCE verifier and stores it only on that device.
2. The client sends the email, SHA-256 challenge, client ID, and fixed callback URL to Fenton
   Identity (the web app through this server's relay, below).
3. Shared communications delivers the one-time link.
4. `/auth/callback?code=...` exchanges the code and verifier for rotating platform tokens.
5. CodeMonet verifies the access token against the shared JWKS and maps the stable platform owner
   subject to exactly one existing active CodeMonet user.

The platform access token intentionally omits email. `/auth/me` returns the app-owned user record
after the resource-server boundary succeeds. WebSocket authentication uses the same access token.

## Passkeys

One passkey signs a person in to every Fenton app: Fenton Identity is the single WebAuthn relying
party, `dmfenton.net` (Platform `swift/README-Passkeys.md`, `services/identity/README.md`). The
emailed link stays the recovery path, and a person must be signed in by email to add a passkey.

- iOS: `webcredentials:dmfenton.net` in `CodeMonet.entitlements` (bundle
  `net.dmfenton.sketchpad` is listed in `https://dmfenton.net/.well-known/apple-app-site-association`).
  `AuthService.signInWithPasskey` / `addPasskey` / `passkeys` / `removePasskey` call FentonMobileCore
  (Platform v1.5.0 or later) and apply the same `/auth/me` mapping check as a code exchange.
  "Sign in with passkey" sits under the email form; the account menu's Passkeys sheet adds, lists
  and removes them.
- Web: the browser runs `navigator.credentials` (`web/src/auth/passkeys.ts`); Identity verifies the
  origin `https://monet.dmfenton.net`, the origin of this client's callback URL.

## Web relay to Identity

Identity serves no CORS, so the web app never calls it directly. Every web Identity call (emailed
link request, code exchange, refresh, passkey sign-in, adding/listing/removing passkeys) goes to
`/auth/identity/*` on this server (`server/code_monet/auth/identity_relay.py`), which sets the fixed
`client_id` and `redirect_uri` and returns Identity's status and body unchanged. A transport failure
is 503 (no verdict). The relay keeps no state and logs no credentials. Identity's passkey sign-in
budget counts per requesting address, so web passkey sign-ins all count against the server's.
Native apps still call Identity directly.

## Production boundaries

- CodeMonet has no sign-in of its own: the password, local magic-link, code-verification and
  app-local refresh endpoints, their email sending and invite codes were removed on 2026-12-02.
  `/auth/me` and `/auth/logout` remain.
- The local HS256 token implementation remains development-only for fixtures and explicit dev
  tokens.
- Platform libraries come from a Platform release tag; `server/uv.lock` and the Swift
  `Package.resolved` files record the exact commit that CI and image builds use.
- The iOS universal link path is `/auth/callback*` for bundle `net.dmfenton.sketchpad`.

## Configuration

Public defaults live in `code_monet.config.Settings`:

- `IDENTITY_ISSUER=https://identity.dmfenton.net`
- `IDENTITY_JWKS_URL=https://identity.dmfenton.net/.well-known/jwks.json`
- `IDENTITY_AUDIENCE=codemonet-api`
- `IDENTITY_CLIENT_ID=net.dmfenton.codemonet`
- `IDENTITY_REDIRECT_URI=https://monet.dmfenton.net/auth/callback` (the web relay sends it)
- `IDENTITY_HOUSEHOLD_ID=fenton`

`JWT_SECRET` is required only for development-only legacy tokens.
