from __future__ import annotations

from collections.abc import AsyncGenerator
from typing import Any

from litestar import Controller, get, post
from litestar.channels import ChannelsPlugin
from litestar.di import NamedDependency
from litestar.response import ServerSentEvent, ServerSentEventMessage

from ..schemas import Dashboard
from ..tracking.accounts import Account
from .auth import signed_in


class StatsController(Controller):
    path = "/api"
    guards = [signed_in]  # noqa: RUF012

    @get("/stats")
    async def stats(self, account: NamedDependency[Account]) -> Dashboard:
        return await account.collector.dashboard()

    @get("/live")
    async def live(
        self, account: NamedDependency[Account], channels: NamedDependency[ChannelsPlugin]
    ) -> ServerSentEvent:
        """Says "changed" when there are new numbers, and "checked" when there weren't any."""

        async def events() -> AsyncGenerator[ServerSentEventMessage, Any]:
            with account.collector.watching():
                async with channels.start_subscription(account.channel) as subscriber:
                    async for event in subscriber.iter_events():
                        yield ServerSentEventMessage(event=event.decode(), data=event.decode())

        return ServerSentEvent(events())

    @post("/refresh", status_code=202)
    async def refresh(self, account: NamedDependency[Account]) -> dict[str, bool]:
        return {"started": account.collector.refresh()}
