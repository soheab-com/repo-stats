"""Keeps the numbers of one account fresh and tells its open pages when something changed."""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import Callable, Generator
from datetime import UTC, datetime, timedelta
from typing import Literal

from msgspec import structs

from ..db.store import AccountStore
from ..errors import GitHubError
from ..github.client import GitHub
from ..schemas import Dashboard, Following, Repo

log = logging.getLogger(__name__)

type Event = Literal["changed", "checked"]

COLORS = 8
MAX_REPOS = 100

# While someone has the page open, and while nobody has.
LIVE = timedelta(minutes=1)
TRAFFIC = timedelta(minutes=30)
IDLE = timedelta(hours=4)
REFRESH_COOLDOWN = timedelta(minutes=1)


def now() -> datetime:
    return datetime.now(UTC)


class Collector:
    def __init__(
        self, github: GitHub, store: AccountStore, following: Following, announce: Callable[[Event], None]
    ) -> None:
        self.following = following
        self._github = github
        self._store = store
        self._announce = announce
        self._repos: dict[str, Repo] = {}
        self._listed: list[str] = []
        self._have_traffic: set[str] = set()
        self._watchers = 0
        self._wake = asyncio.Event()
        self._want_traffic = True
        self._checked: datetime | None = None
        self._traffic_checked: datetime | None = None
        self._error: str | None = None
        self._live_error: str | None = None
        self._traffic_error: str | None = None
        self._signed_out = False

    async def load(self) -> None:
        self._repos = await self._store.repos()
        self._listed = list(self._repos)

    # What the page uses

    @property
    def watchers(self) -> int:
        return self._watchers

    @property
    def signed_out(self) -> bool:
        return self._signed_out

    @property
    def error(self) -> str | None:
        return self._error

    @property
    def checked(self) -> datetime | None:
        return self._checked

    async def dashboard(self) -> Dashboard:
        return Dashboard(
            repos=await self._store.stats(self._repos[name] for name in self._shown()),
            colors=self.following.colors,
            configured=bool(self.following.owners or self.following.repos),
            checked=self._checked,
            traffic_checked=self._traffic_checked,
            error=self._error,
            signed_out=self._signed_out,
        )

    def known(self) -> list[Repo]:
        """Every repository that is followed, hidden ones included."""
        return [self._repos[name] for name in self._listed]

    async def follow(self, following: Following) -> None:
        await self._store.save_following(following)
        self.following = following
        self._announce("changed")
        self._wake.set()

    def refresh(self) -> bool:
        """Ask for a full update now. Returns False when the last one is too recent."""
        if self._traffic_checked and now() - self._traffic_checked < REFRESH_COOLDOWN:
            return False
        self.start_over()
        return True

    def start_over(self) -> None:
        self._want_traffic = True
        self._wake.set()

    @contextlib.contextmanager
    def watching(self) -> Generator[None]:
        """Update every minute for as long as someone has the page open."""
        self._watchers += 1
        if self._checked is None or now() - self._checked > LIVE:
            self._wake.set()
        try:
            yield
        finally:
            self._watchers -= 1

    # Updating

    async def run(self, delay: float = 0) -> None:
        await self._sleep(timedelta(seconds=delay))
        while True:
            self._wake.clear()
            self._announce(await self._update())
            await self._sleep(LIVE if self._watchers and not self._signed_out else IDLE)

    async def _sleep(self, time: timedelta) -> None:
        with contextlib.suppress(TimeoutError):
            async with asyncio.timeout(time.total_seconds()):
                await self._wake.wait()

    async def _update(self) -> Event:
        before = self._error
        try:
            changed = await self._update_live()
            if self._want_traffic or self._traffic_checked is None or now() - self._traffic_checked >= TRAFFIC:
                self._want_traffic = False
                await self._update_traffic(self._shown())
                self._traffic_checked = now()
                changed = True
            elif new := [name for name in self._shown() if name not in self._have_traffic]:
                await self._update_traffic(new)
                changed = True
            self._error = self._live_error or self._traffic_error
            self._signed_out = False
        except GitHubError as exc:
            log.warning("%s", exc)
            self._error = str(exc)
            self._signed_out = exc.status == 401
            return "changed"
        except Exception:
            log.exception("Update failed")
            self._error = "The last update failed. It tries again by itself."
            return "changed"
        return "changed" if changed or self._error != before else "checked"

    def _shown(self) -> list[str]:
        hidden = set(self.following.hidden)
        return [name for name in self._listed if name not in hidden]

    async def _update_live(self) -> bool:
        following = self.following
        # Hand-picked ones go first, so a huge account can't push them over the limit.
        found = {repo.name: repo for repo in await self._github.named(following.repos)}
        for repos in await asyncio.gather(*(self._github.owned(owner) for owner in following.owners)):
            for repo in repos or []:
                found.setdefault(repo.name, repo)
        fresh = list(found.values())[:MAX_REPOS]
        results = await asyncio.gather(*(self._merge(repo) for repo in fresh), return_exceptions=True)
        failed: list[str] = []
        for repo, result in zip(fresh, results, strict=True):
            if isinstance(result, BaseException):
                if not isinstance(result, GitHubError) or result.for_everything:
                    raise result
                log.warning("%s: %s", repo.name, result)
                failed.append(repo.name)
        self._live_error = f"Couldn't update {', '.join(failed[:3])}" if failed else None
        listed = [repo.name for repo in fresh if repo.name in self._repos]
        changed = any(result is True for result in results) or listed != self._listed
        self._listed = listed
        if listed and not self.following.colors:
            await self._pick_colors()
        self._checked = now()
        return changed

    async def _pick_colors(self) -> None:
        """Someone new starts with colors for their most starred repositories."""
        best = sorted(self._listed, key=lambda name: self._repos[name].stars, reverse=True)
        self.following = structs.replace(self.following, colors=best[:COLORS])
        await self._store.save_following(self.following)

    async def _merge(self, new: Repo) -> bool:
        """Put fresh numbers over the stored ones and fetch what changed. Returns whether anything did."""
        old = self._repos.get(new.name)
        if new.name in self.following.hidden:
            if old is None:
                # Only listed for now. Without a head commit, everything is fetched once it's shown.
                self._repos[new.name] = structs.replace(new, head="", forks=0)
            return old is None
        if old:
            new = structs.replace(
                new,
                traffic=old.traffic,
                referrers=old.referrers,
                paths=old.paths,
                releases=old.releases,
                star_days=old.star_days,
                starred_by=old.starred_by,
                forked_by=old.forked_by,
            )
            if new == old and new.star_days is not None:
                return False
        if new.star_days is None or old is None or new.stars != old.stars:
            days, people = await self._github.stars(new) if new.stars else ({}, [])
            new = structs.replace(new, star_days=days, starred_by=people)
        if new.forks != (old.forks if old else 0):
            new = structs.replace(new, forked_by=await self._github.forks(new.name))
        if new.head and new.head != (old.head if old else ""):
            # A big repository has too many commits to fetch a whole year of them after every push.
            recent = old is not None and old.head and new.commits > 1000
            since = now().date() - timedelta(days=7 if recent else 370)
            await self._store.replace_commits(new.name, since, await self._github.commits(new.name, since))
        self._repos[new.name] = new
        await self._store.save_repo(new)
        return True

    async def _update_traffic(self, names: list[str]) -> None:
        self._have_traffic.update(names)
        results = await asyncio.gather(*(self._traffic(name) for name in names), return_exceptions=True)
        failures = [result for result in results if isinstance(result, BaseException)]
        for failure in failures:
            log.warning("Traffic update: %s", failure)
        self._traffic_error = (
            f"Traffic is out of date for {len(failures)} of {len(results)} repositories" if failures else None
        )

    async def _traffic(self, name: str) -> None:
        github = self._github
        repo = structs.replace(self._repos[name], releases=await github.releases(name))
        try:
            views, clones, referrers, paths = await asyncio.gather(
                github.traffic(name, "views"),
                github.traffic(name, "clones"),
                github.referrers(name),
                github.paths(name),
            )
        except GitHubError as exc:
            if exc.status != 403:
                raise
            repo = structs.replace(repo, traffic=False, referrers=[], paths=[])
        else:
            await self._store.save_traffic(name, "views", views)
            await self._store.save_traffic(name, "clones", clones)
            repo = structs.replace(repo, traffic=True, referrers=referrers, paths=paths)
        self._repos[name] = repo
        await self._store.save_repo(repo)
        if repo.releases:
            await self._store.save_downloads(name, now().date(), repo.downloads)
