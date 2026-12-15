"""Same-origin relay from the web app to Fenton Identity.

Identity serves no CORS, so a browser on monet.dmfenton.net cannot call it directly. The web app
calls these routes instead and the server forwards each request to Identity unchanged except for
the fixed client fields (client ID, callback URL), which only the server sets. Identity's status
and body come back as they are, so the web app keeps Identity's error contract (a refresh is dead
only on 400 `invalid_grant`). A transport failure is 503: no verdict, retry later.

Passkey ceremonies run in the browser (`navigator.credentials`); Identity verifies the WebAuthn
origin (`https://monet.dmfenton.net`, this client's callback origin), not this relay's address.
The relay keeps no state and logs no credentials. Native apps call Identity directly.
"""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from typing import Annotated, Literal

import httpx
from fastapi import APIRouter, Depends, Header, Path, Response, status
from pydantic import BaseModel, Field, JsonValue

from code_monet.config import settings

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/auth/identity", tags=["auth"])

# limit: one Identity call; Identity's own Lambda answers well inside this, and the browser
# retries a 503.
_IDENTITY_TIMEOUT_SECONDS = 10.0


async def identity_http_client() -> AsyncIterator[httpx.AsyncClient]:
    """One short-lived client per relayed request; tests override this dependency."""
    async with httpx.AsyncClient(
        base_url=settings.identity_issuer, timeout=_IDENTITY_TIMEOUT_SECONDS
    ) as client:
        yield client


IdentityClient = Annotated[httpx.AsyncClient, Depends(identity_http_client)]
Authorization = Annotated[str | None, Header()]


class AuthorizationRequestBody(BaseModel):
    email: str = Field(min_length=3, max_length=320)
    code_challenge: str = Field(min_length=43, max_length=128)


class AuthorizationCodeGrant(BaseModel):
    grant_type: Literal["authorization_code"]
    code: str = Field(min_length=1, max_length=512)
    code_verifier: str = Field(min_length=43, max_length=128)


class RefreshTokenGrant(BaseModel):
    grant_type: Literal["refresh_token"]
    refresh_token: str = Field(min_length=1, max_length=4096)


class PasskeyGrant(BaseModel):
    grant_type: Literal["passkey"]
    challenge_id: str = Field(min_length=1, max_length=256)
    credential: dict[str, JsonValue]


TokenGrant = Annotated[
    AuthorizationCodeGrant | RefreshTokenGrant | PasskeyGrant, Field(discriminator="grant_type")
]


class PasskeyRegistrationBody(BaseModel):
    challenge_id: str = Field(min_length=1, max_length=256)
    credential: dict[str, JsonValue]


def _token_body(
    grant: AuthorizationCodeGrant | RefreshTokenGrant | PasskeyGrant,
) -> dict[str, JsonValue]:
    body = {**grant.model_dump(), "client_id": settings.identity_client_id}
    if isinstance(grant, AuthorizationCodeGrant):
        body["redirect_uri"] = settings.identity_redirect_uri
    return body


def _bearer_headers(authorization: str | None) -> dict[str, str]:
    return {"Authorization": authorization} if authorization else {}


async def _relay(
    client: httpx.AsyncClient,
    method: Literal["GET", "POST", "DELETE"],
    path: str,
    *,
    json: dict[str, JsonValue] | None = None,
    params: dict[str, str] | None = None,
    headers: dict[str, str] | None = None,
) -> Response:
    try:
        upstream = await client.request(method, path, json=json, params=params, headers=headers)
    except httpx.HTTPError as error:
        logger.warning(
            "identity relay unavailable", extra={"path": path, "error": type(error).__name__}
        )
        return Response(
            content=b'{"error":"temporarily_unavailable"}',
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            media_type="application/json",
        )
    if upstream.status_code == status.HTTP_204_NO_CONTENT:
        return Response(status_code=status.HTTP_204_NO_CONTENT)
    return Response(
        content=upstream.content,
        status_code=upstream.status_code,
        media_type=upstream.headers.get("content-type", "application/json"),
    )


@router.post("/authorization/requests")
async def request_authorization(body: AuthorizationRequestBody, client: IdentityClient) -> Response:
    """Email a sign-in link and code for this client (PKCE S256)."""
    return await _relay(
        client,
        "POST",
        "/v1/authorization/requests",
        json={
            "email": body.email,
            "client_id": settings.identity_client_id,
            "redirect_uri": settings.identity_redirect_uri,
            "code_challenge": body.code_challenge,
            "code_challenge_method": "S256",
        },
    )


@router.post("/token")
async def token(grant: TokenGrant, client: IdentityClient) -> Response:
    """Exchange an emailed code, a refresh token or a passkey assertion for platform tokens."""
    return await _relay(client, "POST", "/v1/oauth/token", json=_token_body(grant))


@router.post("/passkeys/sign-in/options")
async def passkey_sign_in_options(client: IdentityClient) -> Response:
    """Start a passkey sign-in; the assertion finishes at /token with the passkey grant."""
    return await _relay(
        client,
        "POST",
        "/v1/passkeys/sign-in/options",
        json={"client_id": settings.identity_client_id},
    )


@router.post("/passkeys/registration/options")
async def passkey_registration_options(
    client: IdentityClient, authorization: Authorization = None
) -> Response:
    """Start adding a passkey for the signed-in person."""
    return await _relay(
        client,
        "POST",
        "/v1/passkeys/registration/options",
        json={"client_id": settings.identity_client_id},
        headers=_bearer_headers(authorization),
    )


@router.post("/passkeys/registration")
async def passkey_registration(
    body: PasskeyRegistrationBody, client: IdentityClient, authorization: Authorization = None
) -> Response:
    """Store the passkey the browser just created."""
    return await _relay(
        client,
        "POST",
        "/v1/passkeys/registration",
        json={
            "client_id": settings.identity_client_id,
            "challenge_id": body.challenge_id,
            "credential": body.credential,
        },
        headers=_bearer_headers(authorization),
    )


@router.get("/passkeys")
async def list_passkeys(client: IdentityClient, authorization: Authorization = None) -> Response:
    """The signed-in person's passkeys."""
    return await _relay(
        client,
        "GET",
        "/v1/passkeys",
        params={"client_id": settings.identity_client_id},
        headers=_bearer_headers(authorization),
    )


@router.delete("/passkeys/{credential_id}")
async def remove_passkey(
    credential_id: Annotated[str, Path(min_length=1, max_length=256, pattern=r"^[A-Za-z0-9_-]+$")],
    client: IdentityClient,
    authorization: Authorization = None,
) -> Response:
    """Remove one of the signed-in person's passkeys everywhere."""
    return await _relay(
        client,
        "DELETE",
        f"/v1/passkeys/{credential_id}",
        params={"client_id": settings.identity_client_id},
        headers=_bearer_headers(authorization),
    )
