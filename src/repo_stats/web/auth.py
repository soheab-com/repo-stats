"""Signing in with GitHub, and working out who a request is from."""

from __future__ import annotations

import base64
import hashlib
import logging
import secrets
from typing import Annotated, Any, Literal
from urllib.parse import urlencode

import httpx
from litestar import Controller, Request, get, post
from litestar.connection import ASGIConnection
from litestar.datastructures import Cookie
from litestar.di import NamedDependency
from litestar.exceptions import NotAuthorizedException
from litestar.handlers import BaseRouteHandler
from litestar.middleware import AbstractAuthenticationMiddleware, AuthenticationResult
from litestar.middleware.rate_limit import RateLimitConfig
from litestar.params import CookieParameter, FromQuery, QueryParameter
from litestar.response import Redirect

from ..db.store import SESSION_LENGTH
from ..errors import GitHubError
from ..github.registration import Registration
from ..github.tokens import ask_for_pair
from ..logs import GREEN, Logs
from ..settings import Settings
from ..tracking.accounts import Account, Accounts

log = logging.getLogger(__name__)

SESSION = "repo_stats_session"
ATTEMPT = "repo_stats_sign_in"

type Problem = Literal["expired", "cancelled", "failed", "closed", "setup"]


class SessionMiddleware(AbstractAuthenticationMiddleware):
    """Sets request.user to the signed-in account, or None."""

    async def authenticate_request(self, connection: ASGIConnection[Any, Any, Any, Any]) -> AuthenticationResult:
        accounts: Accounts = connection.app.state.accounts
        return AuthenticationResult(user=await accounts.from_session(connection.cookies.get(SESSION)), auth=None)


def signed_in(connection: ASGIConnection[Any, Any, Any, Any], _: BaseRouteHandler) -> None:
    if connection.user is None:
        raise NotAuthorizedException("Sign in first")


def is_admin(connection: ASGIConnection[Any, Any, Any, Any]) -> bool:
    """By GitHub account, or because a proxy with its own login says so."""
    settings: Settings = connection.app.state.settings
    if connection.user is not None and connection.user.id in settings.admins:
        return True
    key = connection.headers.get("x-admin-key", "")
    return bool(settings.admin_key) and secrets.compare_digest(key.encode(), settings.admin_key.encode())


async def provide_account(request: Request[Account, None, Any]) -> Account:
    return request.user


def make_cookie(settings: Settings, name: str, value: str, max_age: int) -> Cookie:
    return Cookie(
        key=name,
        value=value,
        max_age=max_age,
        path=settings.cookie_path,
        httponly=True,
        secure=settings.secure,
        samesite="lax",
    )


def home(settings: Settings, problem: Problem | None = None, *cookies: Cookie) -> Redirect:
    return Redirect(
        f"{settings.url}/" + (f"?problem={problem}" if problem else ""),
        status_code=303,
        cookies=[make_cookie(settings, ATTEMPT, "", 0), *cookies],
    )


class AuthController(Controller):
    path = "/auth"
    middleware = [RateLimitConfig(rate_limit=("minute", 20)).middleware]  # noqa: RUF012

    @get("/sign-in")
    async def sign_in(
        self, settings: NamedDependency[Settings], registration: NamedDependency[Registration]
    ) -> Redirect:
        app = registration.app
        if not app.ready:
            return home(settings, "setup")
        attempt, verifier = secrets.token_urlsafe(32), secrets.token_urlsafe(48)
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
        query = urlencode(
            {
                "client_id": app.client_id,
                "redirect_uri": f"{settings.url}/auth/callback",
                "state": attempt,
                "code_challenge": challenge,
                "code_challenge_method": "S256",
            }
        )
        return Redirect(
            f"{app.web_url}/login/oauth/authorize?{query}",
            status_code=303,
            cookies=[make_cookie(settings, ATTEMPT, f"{attempt}.{verifier}", 600)],
        )

    @get("/callback")
    async def callback(
        self,
        settings: NamedDependency[Settings],
        registration: NamedDependency[Registration],
        accounts: NamedDependency[Accounts],
        logs: NamedDependency[Logs],
        http: NamedDependency[httpx.AsyncClient],
        started: Annotated[str, CookieParameter(name=ATTEMPT)] = "",
        returned: Annotated[str, QueryParameter(name="state")] = "",
        code: FromQuery[str] = "",
    ) -> Redirect:
        attempt, _, verifier = started.partition(".")
        if not verifier or not secrets.compare_digest(attempt.encode(), returned.encode()):
            return home(settings, "expired")
        if not code:
            return home(settings, "cancelled")
        try:
            pair = await ask_for_pair(
                http, registration.app, code=code, redirect_uri=f"{settings.url}/auth/callback", code_verifier=verifier
            )
            user = await accounts.owner_of(pair)
        except GitHubError as exc:
            log.warning("Sign-in failed: %s", exc)
            logs.failure("A sign-in failed", str(exc))
            return home(settings, "failed")
        if settings.allowed and user.login.lower() not in {name.lower() for name in settings.allowed}:
            logs.event(f"{user.login} tried to sign in", "They aren't on the list of people who may.")
            return home(settings, "closed")
        if await accounts.sign_in(user, pair):
            logs.event(f"{user.login} joined", f"https://github.com/{user.login}", GREEN)
        else:
            logs.event(f"{user.login} signed in")
        secret = await accounts.store.start_session(user.id)
        return home(settings, None, make_cookie(settings, SESSION, secret, int(SESSION_LENGTH.total_seconds())))

    @post("/sign-out", status_code=204, guards=[signed_in])
    async def sign_out(
        self, accounts: NamedDependency[Accounts], session: Annotated[str, CookieParameter(name=SESSION)] = ""
    ) -> None:
        await accounts.store.end_session(session)
