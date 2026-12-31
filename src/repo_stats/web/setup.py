"""Filling in the GitHub App and the webhook for logs on the admin page."""

from __future__ import annotations

import re
from typing import Annotated

from litestar import Controller, delete, get, put
from litestar.di import NamedDependency
from litestar.params import JSONBody
from msgspec import Meta, Struct

from ..errors import NotUsable
from ..github.registration import Registration
from ..logs import Logs
from ..schemas import AppView, LogsView
from .admin import admins_only


class AppForm(Struct, frozen=True, forbid_unknown_fields=True):
    client_id: Annotated[str, Meta(pattern=r"^[A-Za-z0-9._-]{1,100}$")]
    slug: Annotated[str, Meta(pattern=r"^[A-Za-z0-9-]{1,100}$")]
    client_secret: Annotated[str, Meta(pattern=r"^[A-Za-z0-9_-]{0,200}$")] = ""
    """Empty keeps the saved one."""


class AppController(Controller):
    path = "/api/app"
    guards = [admins_only]  # noqa: RUF012

    @get("/")
    async def show(self, registration: NamedDependency[Registration]) -> AppView:
        return registration.view()

    @put("/")
    async def change(
        self, registration: NamedDependency[Registration], data: JSONBody[AppForm], logs: NamedDependency[Logs]
    ) -> AppView:
        await registration.change(data.client_id, data.client_secret, data.slug)
        logs.event("The GitHub App was changed", f"https://github.com/apps/{data.slug}")
        return registration.view()


WEBHOOK = re.compile(
    r"https://((canary|ptb)\.)?discord(app)?\.com/api/(v\d+/)?webhooks/\d+/[\w-]+(\?thread_id=\d+)?", re.ASCII
)


class Webhook(Struct, frozen=True, forbid_unknown_fields=True):
    url: str


class LogsController(Controller):
    path = "/api/admin/logs"
    guards = [admins_only]  # noqa: RUF012

    @get("/")
    async def show(self, logs: NamedDependency[Logs]) -> LogsView:
        return logs.view()

    @put("/")
    async def change(self, logs: NamedDependency[Logs], data: JSONBody[Webhook]) -> LogsView:
        if not WEBHOOK.fullmatch(data.url):
            raise NotUsable("That isn't a Discord webhook. It starts with https://discord.com/api/webhooks/")
        await logs.use(data.url)
        return logs.view()

    @delete("/", status_code=200)
    async def turn_off(self, logs: NamedDependency[Logs]) -> LogsView:
        await logs.turn_off()
        return logs.view()
