"""`repo-stats` starts the server."""

import logging

import uvicorn

from .app import create_app
from .settings import load_settings


def main() -> None:
    settings = load_settings()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    uvicorn.run(
        create_app(settings), host=settings.host, port=settings.port, access_log=False, timeout_graceful_shutdown=2
    )


if __name__ == "__main__":
    main()
