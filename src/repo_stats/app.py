from __future__ import annotations

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from typing import Any

import httpx
from litestar import Litestar, Request, Response
from litestar.channels import ChannelsPlugin
from litestar.channels.backends.memory import MemoryChannelsBackend
from litestar.config.csrf import CSRFConfig
from litestar.datastructures import CacheControlHeader, ResponseHeader
from litestar.di import Provide
from litestar.exceptions import HTTPException, NotFoundException
from litestar.middleware import DefineMiddleware
from litestar.static_files import create_static_files_router  # pyright: ignore[reportUnknownVariableType]
from litestar.types import Scope

from .db.store import Store
from .errors import GitHubError, NotUsable
from .github.registration import Registration
from .logs import Logs, plain
from .settings import Settings
from .tracking.accounts import Accounts
from .web.admin import AdminController, visitor
from .web.auth import AuthController, SessionMiddleware, provide_account
from .web.following import FollowingController, delete_account
from .web.pages import STATIC, asset, index, service_worker
from .web.setup import AppController, LogsController
from .web.stats import StatsController


def github_error(_: Request[Any, Any, Any], exc: GitHubError) -> Response[dict[str, str]]:
    return Response({"detail": str(exc)}, status_code=429 if exc.status == 429 else 502)


def not_usable(_: Request[Any, Any, Any], exc: NotUsable) -> Response[dict[str, str]]:
    return Response({"detail": str(exc)}, status_code=400)


def not_found(request: Request[Any, Any, Any], exc: NotFoundException) -> Response[Any]:
    path: str = request.scope["path"]
    if request.method == "GET" and not path.startswith("/api/"):
        request.app.state.logs.visit(request, found=False)
    return Response({"status_code": 404, "detail": exc.detail}, status_code=404)


async def report(exc: Exception, scope: Scope) -> None:
    """Send errors that nobody planned for to the logs."""
    if scope["type"] == "http" and not isinstance(exc, HTTPException | GitHubError | NotUsable):
        name = f"{type(exc).__name__} in {scope['method']} {plain(scope['path'])}"
        scope["app"].state.logs.failure("Something broke", f"`{name}`. The details are in the server's log.")


def create_app(settings: Settings, transport: httpx.AsyncBaseTransport | None = None) -> Litestar:
    """Build the app. Tests pass a transport that leads to a made-up GitHub."""
    channels = ChannelsPlugin(
        MemoryChannelsBackend(),
        arbitrary_channels_allowed=True,
        subscriber_max_backlog=8,
        subscriber_backlog_strategy="dropleft",
    )

    @asynccontextmanager
    async def lifespan(app: Litestar) -> AsyncGenerator[None]:
        store = Store(settings.dsn, settings.secret_key)
        await store.prepare()
        headers = {"User-Agent": "repo-stats", "Accept": "application/vnd.github+json"}
        async with httpx.AsyncClient(
            base_url=settings.github.api_url, headers=headers, timeout=30, transport=transport
        ) as http:
            registration = Registration(settings, store, http)
            await registration.load()
            accounts = Accounts(lambda: registration.app, store, http, channels)
            app.state.accounts, app.state.http, app.state.settings = accounts, http, settings
            app.state.registration = registration
            app.state.logs = logs = Logs(settings, store, http)
            await logs.start()
            await accounts.start()
            try:
                yield
            finally:
                await accounts.stop()
                await logs.stop()
                await store.close()

    app = Litestar(
        [
            index,
            asset,
            service_worker,
            AuthController,
            StatsController,
            FollowingController,
            AdminController,
            AppController,
            LogsController,
            visitor,
            delete_account,
            create_static_files_router(
                path="/static",
                directories=[STATIC],
                opt={"exclude_from_auth": True},
                cache_control=CacheControlHeader(no_cache=True),
            ),
        ],
        lifespan=[lifespan],
        plugins=[channels],
        middleware=[DefineMiddleware(SessionMiddleware)],
        csrf_config=CSRFConfig(
            secret=settings.secret_key,
            cookie_name="repo_stats_csrf",
            cookie_path=settings.cookie_path,
            cookie_secure=settings.secure,
        ),
        dependencies={
            "account": Provide(provide_account),
            "accounts": Provide(lambda: app.state.accounts, sync_to_thread=False),
            "http": Provide(lambda: app.state.http, sync_to_thread=False),
            "logs": Provide(lambda: app.state.logs, sync_to_thread=False),
            "registration": Provide(lambda: app.state.registration, sync_to_thread=False),
            "settings": Provide(lambda: settings, sync_to_thread=False),
        },
        exception_handlers={GitHubError: github_error, NotUsable: not_usable, NotFoundException: not_found},
        response_headers=[
            ResponseHeader(name="Cache-Control", value="no-cache"),
            ResponseHeader(name="Referrer-Policy", value="same-origin"),
            ResponseHeader(name="X-Content-Type-Options", value="nosniff"),
        ],
        after_exception=[report],
        openapi_config=None,
        logging_config=None,
    )
    return app
