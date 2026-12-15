"""The web app's same-origin relay to Fenton Identity."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator, Callable

import httpx
import pytest
from fastapi import FastAPI

from code_monet.auth.identity_relay import identity_http_client, router
from code_monet.config import settings

Handler = Callable[[httpx.Request], httpx.Response]


def _app(handler: Handler, seen: list[httpx.Request]) -> FastAPI:
    def recording(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return handler(request)

    async def client() -> AsyncIterator[httpx.AsyncClient]:
        async with httpx.AsyncClient(
            base_url="https://identity.example", transport=httpx.MockTransport(recording)
        ) as identity:
            yield identity

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[identity_http_client] = client
    return app


async def _call(app: FastAPI, method: str, path: str, **kwargs: object) -> httpx.Response:
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="https://monet.test"
    ) as browser:
        return await browser.request(method, path, **kwargs)  # type: ignore[arg-type]


ASSERTION = {
    "id": "DOZ9wH9bfVJpRkCtTSgjmQ",
    "rawId": "DOZ9wH9bfVJpRkCtTSgjmQ",
    "type": "public-key",
    "response": {
        "authenticatorData": "a",
        "clientDataJSON": "b",
        "signature": "c",
        "userHandle": "d",
    },
    "clientExtensionResults": {},
}
TOKENS = {"access_token": "a", "token_type": "Bearer", "expires_in": 900, "refresh_token": "r"}


class TestIdentityRelay:
    @pytest.mark.asyncio
    async def test_passkey_sign_in_sets_client_and_returns_identity_answer(self) -> None:
        seen: list[httpx.Request] = []
        options = {"challenge_id": "ch", "public_key": {"rpId": "dmfenton.net", "challenge": "x"}}

        def identity(request: httpx.Request) -> httpx.Response:
            if request.url.path == "/v1/passkeys/sign-in/options":
                return httpx.Response(200, json=options)
            return httpx.Response(200, json=TOKENS)

        app = _app(identity, seen)
        started = await _call(app, "POST", "/auth/identity/passkeys/sign-in/options")
        finished = await _call(
            app,
            "POST",
            "/auth/identity/token",
            json={"grant_type": "passkey", "challenge_id": "ch", "credential": ASSERTION},
        )

        assert started.json() == options
        assert finished.json() == TOKENS
        assert json.loads(seen[0].content) == {"client_id": settings.identity_client_id}
        assert json.loads(seen[1].content) == {
            "grant_type": "passkey",
            "challenge_id": "ch",
            "credential": ASSERTION,
            "client_id": settings.identity_client_id,
        }

    @pytest.mark.asyncio
    async def test_authorization_code_gets_fixed_callback(self) -> None:
        seen: list[httpx.Request] = []
        app = _app(lambda _: httpx.Response(200, json=TOKENS), seen)
        verifier = "v" * 43

        await _call(
            app,
            "POST",
            "/auth/identity/token",
            json={"grant_type": "authorization_code", "code": "c", "code_verifier": verifier},
        )
        await _call(
            app,
            "POST",
            "/auth/identity/authorization/requests",
            json={"email": "a@b.c", "code_challenge": "x" * 43, "redirect_uri": "https://evil"},
        )

        assert json.loads(seen[0].content)["redirect_uri"] == settings.identity_redirect_uri
        sent = json.loads(seen[1].content)
        assert sent["redirect_uri"] == settings.identity_redirect_uri
        assert sent["client_id"] == settings.identity_client_id
        assert sent["code_challenge_method"] == "S256"

    @pytest.mark.asyncio
    async def test_dead_refresh_keeps_identity_status(self) -> None:
        app = _app(lambda _: httpx.Response(400, json={"error": "invalid_grant"}), [])
        response = await _call(
            app,
            "POST",
            "/auth/identity/token",
            json={"grant_type": "refresh_token", "refresh_token": "r"},
        )
        assert response.status_code == 400
        assert response.json() == {"error": "invalid_grant"}

    @pytest.mark.asyncio
    async def test_unknown_grant_is_refused_before_identity(self) -> None:
        seen: list[httpx.Request] = []
        app = _app(lambda _: httpx.Response(200, json=TOKENS), seen)
        response = await _call(
            app, "POST", "/auth/identity/token", json={"grant_type": "client_credentials"}
        )
        assert response.status_code == 422
        assert seen == []

    @pytest.mark.asyncio
    async def test_signed_in_passkey_routes_forward_the_bearer(self) -> None:
        seen: list[httpx.Request] = []

        def identity(request: httpx.Request) -> httpx.Response:
            if request.method == "DELETE":
                return httpx.Response(204)
            return httpx.Response(200, json={"passkeys": []})

        app = _app(identity, seen)
        bearer = {"Authorization": "Bearer tok"}
        listed = await _call(app, "GET", "/auth/identity/passkeys", headers=bearer)
        removed = await _call(app, "DELETE", "/auth/identity/passkeys/DOZ9wH9b", headers=bearer)
        await _call(
            app,
            "POST",
            "/auth/identity/passkeys/registration",
            headers=bearer,
            json={"challenge_id": "ch", "credential": ASSERTION},
        )

        assert listed.json() == {"passkeys": []}
        assert removed.status_code == 204
        assert all(request.headers["authorization"] == "Bearer tok" for request in seen)
        assert seen[0].url.params["client_id"] == settings.identity_client_id
        assert seen[1].url.path == "/v1/passkeys/DOZ9wH9b"
        assert json.loads(seen[2].content)["client_id"] == settings.identity_client_id

    @pytest.mark.asyncio
    async def test_transport_failure_is_no_verdict(self) -> None:
        def down(_: httpx.Request) -> httpx.Response:
            raise httpx.ConnectError("down")

        app = _app(down, [])
        response = await _call(
            app,
            "POST",
            "/auth/identity/token",
            json={"grant_type": "refresh_token", "refresh_token": "r"},
        )
        assert response.status_code == 503
        assert response.json() == {"error": "temporarily_unavailable"}
