"""How the site is doing, for whoever runs it."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from litestar import Controller, Request, get
from litestar.connection import ASGIConnection
from litestar.di import NamedDependency
from litestar.exceptions import NotFoundException
from litestar.handlers import BaseRouteHandler
from litestar.response import File
from msgspec import structs

from ..db.overview import overview
from ..github.registration import Registration
from ..logs import Logs
from ..schemas import AdminView, Visitor
from ..tracking.accounts import Accounts
from .auth import is_admin
from .pages import CSP, page

STARTED = datetime.now(UTC)


async def admins_only(connection: ASGIConnection[Any, Any, Any, Any], _: BaseRouteHandler) -> None:
    """Everyone else gets the same answer as for a page that doesn't exist."""
    if not is_admin(connection):
        raise NotFoundException()


@get("/api/visitor")
async def visitor(request: Request[Any, Any, Any], registration: NamedDependency[Registration]) -> Visitor:
    """What the front page needs to know before anyone has signed in."""
    return Visitor(admin=is_admin(request), ready=registration.app.ready)


class AdminController(Controller):
    guards = [admins_only]  # noqa: RUF012

    @get("/admin", response_headers=[CSP])
    async def admin_page(self, request: Request[Any, Any, Any], logs: NamedDependency[Logs]) -> File:
        logs.visit(request, request.user and request.user.id)
        return page("admin.html")

    @get("/api/admin")
    async def numbers(self, accounts: NamedDependency[Accounts]) -> AdminView:
        view = await overview(accounts.store.sessions, STARTED)
        running = {account.login: account.collector for account in accounts.running()}
        people = [
            structs.replace(person, checked=collector.checked, problem=collector.error)
            if (collector := running.get(person.login))
            else person
            for person in view.people
        ]
        return structs.replace(view, people=people, watching=sum(c.watchers > 0 for c in running.values()))
