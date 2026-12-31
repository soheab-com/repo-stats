from __future__ import annotations

from pathlib import Path
from typing import Any

from litestar import Request, get
from litestar.datastructures import ResponseHeader
from litestar.di import NamedDependency
from litestar.response import File

from ..logs import Logs

STATIC = Path(__file__).resolve().parents[3] / "static"

CSP = ResponseHeader(
    name="Content-Security-Policy",
    value="default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; base-uri 'none'; "
    "form-action 'self'; frame-ancestors 'none'",
)


def page(name: str) -> File:
    return File(STATIC / name, media_type="text/html", content_disposition_type="inline")


@get("/sw.js")
async def service_worker() -> File:
    """Outside /static, because a service worker only covers the folder it comes from."""
    return File(STATIC / "sw.js", media_type="text/javascript", content_disposition_type="inline")


@get("/", response_headers=[CSP])
async def index(request: Request[Any, Any, Any], logs: NamedDependency[Logs]) -> File:
    logs.visit(request, request.user and request.user.id)
    return page("index.html")
