from __future__ import annotations

import hashlib
import re
from pathlib import Path
from typing import Any

from litestar import Request, Response, get
from litestar.datastructures import ResponseHeader
from litestar.di import NamedDependency
from litestar.exceptions import NotFoundException
from litestar.params import FromPath
from litestar.response import File

from ..logs import Logs

STATIC = Path(__file__).resolve().parents[3] / "static"

CSP = ResponseHeader(
    name="Content-Security-Policy",
    value="default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; base-uri 'none'; "
    "form-action 'self'; frame-ancestors 'none'",
)


def assets() -> dict[str, Path]:
    return {path.name: path for path in STATIC.iterdir() if path.suffix in (".js", ".css")}


def version() -> str:
    """Changes with every script and style, so a browser never mixes a new page with old ones."""
    changed = sorted((name, path.stat().st_mtime_ns) for name, path in assets().items())
    return hashlib.sha256(repr(changed).encode()).hexdigest()[:12]


def page(name: str) -> Response[str]:
    html = (STATIC / name).read_text()
    html = re.sub(r'"static/([\w-]+\.(?:js|css))"', rf'"assets/{version()}/\1"', html)
    return Response(html, media_type="text/html")


@get("/assets/{wanted:str}/{name:str}", opt={"exclude_from_auth": True})
async def asset(wanted: FromPath[str], name: FromPath[str]) -> File:
    """Scripts import each other by relative address, so they all come from the same version."""
    path = assets().get(name)
    if path is None:
        raise NotFoundException()
    cache = "public, max-age=31536000, immutable" if wanted == version() else "no-cache"
    media_type = "text/css" if path.suffix == ".css" else "text/javascript"
    return File(path, media_type=media_type, content_disposition_type="inline", headers={"Cache-Control": cache})


@get("/sw.js")
async def service_worker() -> File:
    """Outside /static, because a service worker only covers the folder it comes from."""
    return File(STATIC / "sw.js", media_type="text/javascript", content_disposition_type="inline")


@get("/", response_headers=[CSP])
async def index(request: Request[Any, Any, Any], logs: NamedDependency[Logs]) -> Response[str]:
    logs.visit(request, request.user and request.user.id)
    return page("index.html")
