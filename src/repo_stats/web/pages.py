from __future__ import annotations

from pathlib import Path

from litestar import get
from litestar.datastructures import ResponseHeader
from litestar.response import File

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
async def index() -> File:
    return page("index.html")
