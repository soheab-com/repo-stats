"""What happens on the site, posted to a Discord webhook that an admin fills in.

Visits are counted and sent as one summary, because Discord only takes about 30 messages a minute. Addresses are only
used to tell visitors apart, mixed with a random value that changes with every summary. They're never saved or sent.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import re
import secrets
import time
from collections import Counter, deque
from contextlib import suppress
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import urlsplit

import httpx
from litestar import Request
from msgspec import Struct, field

from .db.store import Store
from .errors import GitHubError, NotUsable
from .schemas import LogsView
from .settings import Settings

log = logging.getLogger(__name__)

SUMMARY = timedelta(minutes=10)
PAUSE = 5.0
REPEAT = 600.0
"""Seconds before the same error is sent again."""
BLUE, GREEN, RED, GRAY = 0x257DE0, 0x0AAC23, 0xDC3C3D, 0x9A9A9A

BOT = re.compile(r"bot|crawl|spider|slurp|preview|headless|curl|wget|python|httpx|go-http|java/|scan|monitor", re.I)
# In this order, because most browsers also claim to be the ones below them.
BROWSERS = (
    ("Edge", re.compile(r"Edg")),
    ("Opera", re.compile(r"OPR/")),
    ("Samsung Internet", re.compile(r"SamsungBrowser")),
    ("Firefox", re.compile(r"Firefox|FxiOS")),
    ("Chrome", re.compile(r"Chrome|CriOS")),
    ("Safari", re.compile(r"Safari")),
)


def browser(agent: str) -> str:
    name = next((name for name, pattern in BROWSERS if pattern.search(agent)), "Other")
    return f"{name}, {'phone' if 'Mobi' in agent else 'computer'}"


def plain(text: str, limit: int = 120) -> str:
    """Safe between backticks in a Discord message."""
    text = "".join(c for c in text if c.isprintable() and c != "`")
    return text if len(text) <= limit else text[: limit - 1] + "…"


class Visits(Struct):
    since: datetime = field(default_factory=lambda: datetime.now(UTC))
    salt: bytes = field(default_factory=lambda: secrets.token_bytes(16))
    pages: Counter[str] = field(default_factory=Counter[str])
    missing: Counter[str] = field(default_factory=Counter[str])
    referrers: Counter[str] = field(default_factory=Counter[str])
    countries: Counter[str] = field(default_factory=Counter[str])
    browsers: Counter[str] = field(default_factory=Counter[str])
    people: set[bytes] = field(default_factory=set[bytes])
    signed_in: set[int] = field(default_factory=set[int])
    bots: int = 0

    def __bool__(self) -> bool:
        return bool(self.pages or self.missing or self.bots)


def top(counts: Counter[str], limit: int = 8, code: bool = False) -> str:
    lines = [f"{f'`{name}`' if code else name}: {count:,}" for name, count in counts.most_common(limit)]
    if len(counts) > limit:
        lines.append(f"{len(counts) - limit} more")
    return "\n".join(lines)


def summary(visits: Visits) -> dict[str, Any]:
    views, people = visits.pages.total(), len(visits.people)
    title = f"{views:,} page {'view' if views == 1 else 'views'} by {people:,} {'person' if people == 1 else 'people'}"
    facts = [f"{len(visits.signed_in)} signed in"] if visits.signed_in else []
    if visits.bots:
        facts.append(f"{visits.bots:,} more from bots")
    sections = (
        ("Pages", top(visits.pages, code=True)),
        ("Came from", top(visits.referrers, code=True)),
        ("Countries", top(visits.countries)),
        ("Browsers", top(visits.browsers)),
        ("Not found", top(visits.missing, code=True)),
    )
    return {
        "title": title,
        "description": ", ".join(facts),
        "color": BLUE if views else GRAY,
        "fields": [{"name": name, "value": value[:1024], "inline": True} for name, value in sections if value],
        "footer": {"text": "Visits since"},
        "timestamp": visits.since.isoformat(),
    }


class Logs:
    def __init__(self, settings: Settings, store: Store, client: httpx.AsyncClient) -> None:
        self._base = settings.cookie_path.rstrip("/")
        self._own_host = urlsplit(settings.url).netloc
        self._store = store
        self._client = client
        self._url: str | None = None
        self._problem: str | None = None
        self._waiting: deque[dict[str, Any]] = deque(maxlen=100)
        self._visits = Visits()
        self._errors: dict[str, float] = {}
        self._task: asyncio.Task[None] | None = None

    async def start(self) -> None:
        self._url = await self._store.saved_webhook()
        self._task = asyncio.create_task(self._run())

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
            with suppress(asyncio.CancelledError):
                await self._task
        self._summarize()
        with suppress(TimeoutError):
            async with asyncio.timeout(3):
                await self._deliver()

    # Setting it up

    def view(self) -> LogsView:
        return LogsView(on=self._url is not None, problem=self._problem)

    async def use(self, url: str) -> None:
        """Only saved when a first message arrives."""
        try:
            response = await self._post(url, [{"title": "Logs of Repo stats arrive here from now on", "color": GREEN}])
        except httpx.HTTPError as exc:
            raise GitHubError(f"Couldn't reach Discord ({type(exc).__name__})") from exc
        if response.status_code in (401, 403, 404):
            raise NotUsable("Discord doesn't know this webhook. Copy its URL again.")
        if response.is_error:
            raise NotUsable(f"Discord refused the message ({response.status_code}). Try again in a moment.")
        await self._store.save_webhook(url)
        self._forget()
        self._url = url

    async def turn_off(self) -> None:
        await self._store.save_webhook(None)
        self._forget()
        self._url = None

    def _forget(self) -> None:
        self._waiting.clear()
        self._visits = Visits()
        self._problem = None

    # Things that happen

    def event(self, title: str, description: str = "", color: int = BLUE) -> None:
        if self._url:
            self._waiting.append(
                {
                    "title": title,
                    "description": description[:2000],
                    "color": color,
                    "timestamp": datetime.now(UTC).isoformat(),
                }
            )

    def failure(self, title: str, description: str) -> None:
        """An error. The same one is sent once per 10 minutes."""
        now, key = time.monotonic(), title + description
        if now - self._errors.get(key, -REPEAT) < REPEAT:
            return
        self._errors = {name: at for name, at in self._errors.items() if now - at < REPEAT} | {key: now}
        self.event(title, description, RED)

    def visit(self, request: Request[Any, Any, Any], account: int | None = None, *, found: bool = True) -> None:
        """Someone opened a page."""
        headers = request.headers
        if self._url is None or "x-offline-copy" in headers or "prefetch" in headers.get("sec-purpose", ""):
            return
        visits, agent = self._visits, headers.get("user-agent", "")
        path = request.scope["path"]
        address = plain(f"{headers.get('host', '')}{self._base}{path if path.startswith('/') else '/' + path}")
        if not found:
            # Scanners try thousands of addresses. The first few hundred say enough.
            if address in visits.missing or len(visits.missing) < 500:
                visits.missing[address] += 1
            return
        if not agent or BOT.search(agent):
            visits.bots += 1
            return
        ip = request.client.host if request.client else ""
        visits.people.add(hashlib.sha256(visits.salt + f"{ip} {agent}".encode()).digest())
        visits.pages[address] += 1
        visits.browsers[browser(agent)] += 1
        if account is not None:
            visits.signed_in.add(account)
        country = headers.get("cf-ipcountry", "")
        if re.fullmatch(r"[A-Z]{2}", country) and country != "XX":
            visits.countries[f":flag_{country.lower()}: {country}"] += 1
        with suppress(ValueError):
            source = urlsplit(headers.get("referer", ""))
            # The rest of the same host counts too, just not this site's own pages.
            if source.netloc and not (source.netloc == self._own_host and source.path.startswith(f"{self._base}/")):
                visits.referrers[plain(source.netloc + source.path)] += 1

    # Sending

    async def _run(self) -> None:
        pause = PAUSE
        while True:
            await asyncio.sleep(pause)
            if datetime.now(UTC) - self._visits.since > SUMMARY:
                self._summarize()
            try:
                pause = await self._deliver() or PAUSE
            except Exception:
                log.exception("Sending logs failed")
                pause = 60.0

    def _summarize(self) -> None:
        visits, self._visits = self._visits, Visits()
        if self._url and visits:
            self._waiting.append(summary(visits))

    async def _deliver(self) -> float | None:
        """Send what's waiting. Returns how long to wait when Discord isn't ready for more."""
        if not self._url or not self._waiting:
            return None
        url, batch = self._url, list(self._waiting)[:5]
        try:
            response = await self._post(url, batch)
        except httpx.HTTPError as exc:
            self._problem = f"Couldn't reach Discord ({type(exc).__name__}). It keeps trying."
            return 60.0
        if url != self._url:  # Changed in the meantime.
            return None
        if response.status_code == 429 or response.status_code >= 500:
            try:
                return min(max(float(response.headers.get("retry-after", 30)), 1.0), 3600.0)
            except ValueError:
                return 30.0
        if response.status_code in (401, 403, 404):
            self._problem = "Discord doesn't know this webhook anymore. Fill in a new one."
            self._waiting.clear()
            return 60.0
        self._problem = f"Discord refused a message ({response.status_code})" if response.is_error else None
        for _ in batch:
            self._waiting.popleft()
        return None

    async def _post(self, url: str, embeds: list[dict[str, Any]]) -> httpx.Response:
        body: dict[str, Any] = {"username": "Repo stats", "embeds": embeds, "allowed_mentions": {"parse": []}}
        return await self._client.post(url, json=body, headers={"Accept": "application/json"}, timeout=10)
