"""GitHub tokens of signed-in people."""

from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable
from typing import Protocol

import httpx
import msgspec
from msgspec import Struct

from ..errors import GitHubError
from ..settings import GitHubApp

RENEW_BEFORE = 10 * 60


class Tokens(Protocol):
    async def current(self) -> str: ...

    async def rejected(self, token: str) -> bool:
        """GitHub refused this token. Returns whether trying again could help."""
        ...


class Pair(Struct, frozen=True):
    access: str
    refresh: str = ""
    expires: float | None = None


class TokenAnswer(Struct, frozen=True):
    access_token: str = ""
    refresh_token: str = ""
    expires_in: int = 0
    error: str = "no reason given"


async def ask_for_pair(client: httpx.AsyncClient, app: GitHubApp, **data: str) -> Pair:
    """Trade a sign-in code or a refresh token for a new pair."""
    try:
        response = await client.post(
            f"{app.web_url}/login/oauth/access_token",
            data={"client_id": app.client_id, "client_secret": app.client_secret, **data},
            headers={"Accept": "application/json"},
        )
        response.raise_for_status()
        answer = msgspec.json.decode(response.content, type=TokenAnswer)
    except (httpx.HTTPError, msgspec.DecodeError) as exc:
        raise GitHubError(f"Couldn't reach GitHub to sign in ({type(exc).__name__})") from exc
    if not answer.access_token:
        raise GitHubError(f"GitHub refused the sign-in ({answer.error})", 401)
    expires = time.time() + answer.expires_in if answer.refresh_token else None
    return Pair(answer.access_token, answer.refresh_token, expires)


class AccountToken:
    """A signed-in person's token. GitHub lets it live for 8 hours, after which it's traded for a new one."""

    renewals: set[asyncio.Task[Pair]] = set()  # noqa: RUF012

    def __init__(
        self,
        client: httpx.AsyncClient,
        app: Callable[[], GitHubApp],
        pair: Pair,
        save: Callable[[Pair], Awaitable[None]],
    ) -> None:
        self._client = client
        self._app = app
        self._save = save
        self._lock = asyncio.Lock()
        self.pair = pair

    async def replace(self, pair: Pair) -> None:
        async with self._lock:
            self.pair = pair

    async def current(self) -> str:
        async with self._lock:
            expires = self.pair.expires
            if expires is not None and time.time() > expires - RENEW_BEFORE:
                # A refresh token works only once. Shielded, so a restart can't lose the new pair.
                task = asyncio.create_task(self._renew(self.pair.refresh))
                self.renewals.add(task)
                task.add_done_callback(self.renewals.discard)
                self.pair = await asyncio.shield(task)
            return self.pair.access

    async def _renew(self, refresh: str) -> Pair:
        pair = await ask_for_pair(self._client, self._app(), grant_type="refresh_token", refresh_token=refresh)
        await self._save(pair)
        return pair

    async def rejected(self, token: str) -> bool:
        async with self._lock:
            if self.pair.access != token:
                return True
            if self.pair.refresh:
                self.pair = msgspec.structs.replace(self.pair, expires=0)
                return True
            return False
