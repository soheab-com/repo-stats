"""Filling in the GitHub App on the admin page."""

from __future__ import annotations

from typing import Annotated

from litestar import Controller, get, put
from litestar.di import NamedDependency
from litestar.params import JSONBody
from msgspec import Meta, Struct

from ..github.registration import Registration
from ..schemas import AppView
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
    async def change(self, registration: NamedDependency[Registration], data: JSONBody[AppForm]) -> AppView:
        await registration.change(data.client_id, data.client_secret, data.slug)
        return registration.view()
