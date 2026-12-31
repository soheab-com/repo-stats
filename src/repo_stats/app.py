"""Live stats for my public GitHub repositories.

There is no login here: Caddy checks who you are before a request gets this far.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from typing import Annotated

import httpx
import uvicorn
from litestar import Litestar, MediaType, Response, get, post
from litestar.datastructures import State
from litestar.exceptions import PermissionDeniedException
from litestar.params import Parameter
from litestar.response import ServerSentEvent
from litestar.static_files import create_static_files_router  # pyright: ignore[reportUnknownVariableType]

from .collector import Collector
from .config import DATABASE, HOST, PORT, STATIC
from .github import GitHub
from .models import Dashboard
from .store import Store


@asynccontextmanager
async def lifespan(app: Litestar) -> AsyncGenerator[None]:
    store = Store(DATABASE)
    headers = {"User-Agent": "repo-stats", "Accept": "application/vnd.github+json"}
    async with httpx.AsyncClient(base_url="https://api.github.com", headers=headers, timeout=30) as client:
        collector = Collector(GitHub(client), store)
        app.state.collector = collector
        task = asyncio.create_task(collector.run())
        try:
            yield
        finally:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task
            store.close()


@get("/api/stats")
async def stats(state: State) -> Dashboard:
    collector: Collector = state.collector
    return collector.dashboard()


@get("/api/live")
async def live(state: State) -> ServerSentEvent:
    collector: Collector = state.collector
    return ServerSentEvent(collector.listen())


@post("/api/refresh", status_code=202)
async def refresh(
    state: State, x_repo_stats: Annotated[str | None, Parameter(header="X-Repo-Stats")] = None
) -> dict[str, bool]:
    # A form on another site can't send this header.
    if x_repo_stats != "1":
        raise PermissionDeniedException("Missing X-Repo-Stats header")
    collector: Collector = state.collector
    return {"started": collector.refresh()}


@get("/", media_type=MediaType.HTML, include_in_schema=False)
async def index() -> Response[bytes]:
    csp = "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; frame-ancestors 'none'"
    return Response(
        (STATIC / "index.html").read_bytes(), media_type=MediaType.HTML, headers={"Content-Security-Policy": csp}
    )


app = Litestar(
    [index, stats, live, refresh, create_static_files_router(path="/static", directories=[STATIC])],
    lifespan=[lifespan],
    openapi_config=None,
)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    uvicorn.run(app, host=HOST, port=PORT, access_log=False, timeout_graceful_shutdown=2)


if __name__ == "__main__":
    main()
