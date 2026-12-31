"""Keeps the stored numbers fresh and tells open pages when something changed."""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import AsyncGenerator
from datetime import UTC, datetime, timedelta

import msgspec

from .config import FEATURED, LIVE_SECONDS, OWNERS, REFRESH_COOLDOWN, TRAFFIC_SECONDS
from .github import GitHub, GitHubError
from .models import Dashboard, Repo
from .store import Store

log = logging.getLogger("repo_stats")


def today() -> str:
    return datetime.now(UTC).date().isoformat()


class Collector:
    def __init__(self, github: GitHub, store: Store) -> None:
        self._github = github
        self._store = store
        self._repos = store.repos()
        self._listed: list[str] = list(self._repos)
        self._listeners: set[asyncio.Queue[str]] = set()
        self._wake = asyncio.Event()
        self._want_traffic = True
        self.checked: float | None = None
        self.traffic_checked: float | None = None
        self.error: str | None = None
        self._traffic_error: str | None = None

    def dashboard(self) -> Dashboard:
        repos = self._store.views(self._repos[name] for name in self._listed)
        return Dashboard(repos, FEATURED, self.checked, self.traffic_checked, self.error)

    def refresh(self) -> bool:
        """Ask for a full update now. Returns False when the last one is too recent."""
        if self.traffic_checked and time.time() - self.traffic_checked < REFRESH_COOLDOWN:
            return False
        self._want_traffic = True
        self._wake.set()
        return True

    async def listen(self) -> AsyncGenerator[str]:
        queue: asyncio.Queue[str] = asyncio.Queue(maxsize=8)
        self._listeners.add(queue)
        try:
            while True:
                yield await queue.get()
        finally:
            self._listeners.discard(queue)

    def _announce(self, event: str) -> None:
        for queue in self._listeners:
            if not queue.full():
                queue.put_nowait(event)

    async def run(self) -> None:
        while True:
            self._wake.clear()
            try:
                changed = await self._update_live()
                due = self.traffic_checked is None or time.time() - self.traffic_checked >= TRAFFIC_SECONDS
                if self._want_traffic or due:
                    self._want_traffic = False
                    await self._update_traffic()
                    changed = True
                changed = changed or self.error != self._traffic_error
                self.error = self._traffic_error
                self._announce("changed" if changed else "checked")
            except GitHubError as exc:
                log.warning("%s", exc)
                self.error = str(exc)
                self._announce("changed")
            except Exception:
                log.exception("Update failed")
                self.error = "The last update failed, see the service log"
                self._announce("changed")
            try:
                async with asyncio.timeout(LIVE_SECONDS):
                    await self._wake.wait()
            except TimeoutError:
                pass

    async def _update_live(self) -> bool:
        lists = await asyncio.gather(*(self._github.repos(owner) for owner in OWNERS))
        fresh = [repo for repos in lists for repo in repos]
        listed = [repo.name for repo in fresh]
        results = await asyncio.gather(*(self._merge(repo) for repo in fresh))
        changed = any(results) or listed != self._listed
        self._listed = listed
        self.checked = time.time()
        return changed

    async def _merge(self, new: Repo) -> bool:
        old = self._repos.get(new.name)
        if old:
            new = msgspec.structs.replace(
                new,
                referrers=old.referrers,
                paths=old.paths,
                releases=old.releases,
                starred_by=old.starred_by,
                forked_by=old.forked_by,
                views_14d=old.views_14d,
                clones_14d=old.clones_14d,
            )
            if new == old:
                return False
        if new.stars != (old.stars if old else 0):
            new.starred_by = await self._github.stars(new.name)
        if new.forks != (old.forks if old else 0):
            new.forked_by = await self._github.forks(new.name)
        if new.head and new.head != (old.head if old else ""):
            since = (datetime.now(UTC).date() - timedelta(days=370)).isoformat()
            self._store.replace_commits(new.name, since, await self._github.commits(new.name, since))
        self._repos[new.name] = new
        self._store.save_repo(new)
        return True

    async def _update_traffic(self) -> None:
        results = await asyncio.gather(*(self._traffic(name) for name in self._listed), return_exceptions=True)
        failures = [r for r in results if isinstance(r, BaseException)]
        for failure in failures:
            log.warning("Traffic update: %s", failure)
        self.traffic_checked = time.time()
        self._traffic_error = (
            f"Traffic is out of date for {len(failures)} of {len(results)} repositories" if failures else None
        )

    async def _traffic(self, name: str) -> None:
        github = self._github
        (views_total, views), (clones_total, clones), referrers, paths, releases = await asyncio.gather(
            github.traffic(name, "views"),
            github.traffic(name, "clones"),
            github.referrers(name),
            github.paths(name),
            github.releases(name),
        )
        self._store.save_traffic(name, "views", views)
        self._store.save_traffic(name, "clones", clones)
        repo = msgspec.structs.replace(
            self._repos[name],
            views_14d=views_total,
            clones_14d=clones_total,
            referrers=referrers,
            paths=paths,
            releases=releases,
        )
        self._repos[name] = repo
        self._store.save_repo(repo)
        if releases:
            self._store.save_downloads(name, today(), repo.downloads)
