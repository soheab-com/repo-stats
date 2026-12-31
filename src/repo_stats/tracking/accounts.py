"""Running accounts: each has its own token, its own rows and its own collector."""

from __future__ import annotations

import asyncio
import logging
import random
import time
from collections.abc import Callable

import httpx
from litestar.channels import ChannelsPlugin

from ..db.models import AccountRow
from ..db.store import AccountStore, Store
from ..github.client import GitHub
from ..github.payloads import User
from ..github.tokens import AccountToken, Pair
from ..schemas import Following
from ..settings import GitHubApp
from .collector import Collector

log = logging.getLogger(__name__)


class Account:
    def __init__(self, id: int, login: str, github: GitHub, collector: Collector, token: AccountToken) -> None:
        self.id = id
        self.login = login
        self.github = github
        self.collector = collector
        self.token = token
        self.task: asyncio.Task[None] | None = None
        self.seen = -3600.0

    @property
    def channel(self) -> str:
        return channel(self.id)


def channel(account: int) -> str:
    return f"account-{account}"


class Accounts:
    def __init__(
        self, app: Callable[[], GitHubApp], store: Store, client: httpx.AsyncClient, channels: ChannelsPlugin
    ) -> None:
        self.store = store
        self._app = app
        self._client = client
        self._channels = channels
        self._running: dict[int, Account] = {}

    async def start(self) -> None:
        for row in await self.store.accounts():
            # Spread out, so a restart doesn't update everyone at the same moment.
            await self._run(row, random.uniform(1, 300))

    async def stop(self) -> None:
        await asyncio.gather(*(self._stop(account) for account in self._running.values()))
        await asyncio.gather(*AccountToken.renewals, return_exceptions=True)

    async def from_session(self, secret: str | None) -> Account | None:
        id = await self.store.session_account(secret) if secret else None
        account = self._running.get(id) if id is not None else None
        if account and time.monotonic() - account.seen > 3600:
            account.seen = time.monotonic()
            await self.store.saw(account.id)
        return account

    def running(self) -> list[Account]:
        return list(self._running.values())

    async def owner_of(self, pair: Pair) -> User:
        return await GitHub(self._client, AccountToken(self._client, self._app, pair, _forget)).user()

    async def sign_in(self, user: User, pair: Pair) -> bool:
        """Returns whether this is someone new."""
        new = not await self.store.has_account(user.id)
        row = await self.store.save_account(user.id, user.login, pair, Following(owners=[user.login]))
        account = self._running.get(user.id)
        if account is None:
            await self._run(row, 0)
            return new
        account.login = user.login
        await account.token.replace(pair)
        account.collector.start_over()
        return new

    async def delete(self, account: Account) -> None:
        """Forget someone, and take this app out of their GitHub account."""
        self._running.pop(account.id, None)
        await self._stop(account)
        app = self._app()
        try:
            await self._client.request(
                "DELETE",
                f"/applications/{app.client_id}/grant",
                auth=(app.client_id, app.client_secret),
                json={"access_token": account.token.pair.access},
            )
        except httpx.HTTPError as exc:
            log.warning("Couldn't disconnect an account from GitHub: %s", type(exc).__name__)
        await self.store.delete_account(account.id)

    async def _run(self, row: AccountRow, delay: float) -> None:
        id, pair = row.id, self.store.decrypt(row.token)
        if pair is None:
            log.warning("%s has to sign in again, because the secret key has changed", row.login)
            return
        token = AccountToken(
            self._client,
            self._app,
            pair,
            lambda pair: self.store.save_pair(id, pair),
        )
        github = GitHub(self._client, token)
        collector = Collector(
            github,
            AccountStore(self.store.sessions, id),
            row.following,
            lambda event: self._channels.publish(event, channel(id)),  # pyright: ignore[reportUnknownMemberType]
        )
        await collector.load()
        account = Account(id, row.login, github, collector, token)
        account.task = asyncio.create_task(collector.run(delay))
        self._running[id] = account

    @staticmethod
    async def _stop(account: Account) -> None:
        if account.task:
            account.task.cancel()
            # An update that finishes right now can't tell anyone anymore, which is fine.
            await asyncio.gather(account.task, return_exceptions=True)


async def _forget(_: Pair) -> None:
    """For a token that is only used to see whose it is."""
