from __future__ import annotations

import asyncio
from collections import Counter
from collections.abc import Collection, Mapping
from datetime import UTC, date, datetime, timedelta
from typing import Any, Literal

import httpx
import msgspec

from ..errors import GitHubError
from ..schemas import Candidate, Count, Person, Release, Repo, Source
from . import payloads as p
from . import queries
from .tokens import Tokens

COMMIT_PAGES = 50
RELEASE_PAGES = 5
UNAVAILABLE = (403, 404, 451)
"""Gone, taken down, or not for this account."""


def rate_limited(response: httpx.Response) -> bool:
    return response.status_code == 429 or (
        response.status_code == 403
        and (
            response.headers.get("x-ratelimit-remaining") == "0"
            or "retry-after" in response.headers
            or "rate limit" in response.text.lower()
        )
    )


def split(repo: str) -> dict[str, str]:
    owner, name = repo.split("/")
    return {"owner": owner, "name": name}


class GitHub:
    """GitHub, as one account sees it."""

    def __init__(self, client: httpx.AsyncClient, tokens: Tokens) -> None:
        self._client = client
        self._tokens = tokens
        self._slots = asyncio.Semaphore(6)

    async def _send[T](self, method: str, url: str, answer: type[T], **options: Any) -> T:
        async with self._slots:
            response = await self._attempt(method, url, **options)
        try:
            return msgspec.json.decode(response.content, type=answer)
        except msgspec.DecodeError as exc:
            raise GitHubError(f"GitHub sent something unexpected for {response.url.path} ({exc})") from exc

    async def _attempt(self, method: str, url: str, *, last: bool = False, **options: Any) -> httpx.Response:
        token = await self._tokens.current()
        try:
            response = await self._client.request(method, url, headers={"Authorization": f"Bearer {token}"}, **options)
        except httpx.HTTPError as exc:
            if last:
                raise GitHubError(f"Couldn't reach GitHub ({type(exc).__name__})") from exc
            await asyncio.sleep(2)
            return await self._attempt(method, url, last=True, **options)
        if response.status_code == 401:
            if await self._tokens.rejected(token) and not last:
                return await self._attempt(method, url, last=True, **options)
            raise GitHubError("GitHub doesn't accept the token anymore", 401)
        if response.status_code >= 500 and not last:
            await asyncio.sleep(2)
            return await self._attempt(method, url, last=True, **options)
        if rate_limited(response):
            raise GitHubError("GitHub's rate limit is used up. It resets within an hour.", 429)
        if response.is_error:
            raise GitHubError(f"GitHub answered {response.status_code} for {response.url.path}", response.status_code)
        return response

    async def _get[T](self, url: str, answer: type[T], **params: str | int) -> T:
        return await self._send("GET", url, answer, params=params)

    async def _query[T](
        self, query: str, answer: type[T], variables: Mapping[str, str | None], *, skip: Collection[str] = ()
    ) -> T:
        """Errors of a type in `skip` are fine. What they're about is null in the answer."""
        body = await self._send("POST", "/graphql", p.Answer[answer], json={"query": query, "variables": variables})
        errors = [error for error in body.errors if error.type not in skip]
        if errors or body.data is None:
            raise GitHubError(f"GitHub query failed: {errors[0].message if errors else 'no data'}")
        return body.data

    async def user(self) -> p.User:
        return await self._get("/user", p.User)

    # Finding repositories

    async def owned(self, owner: str) -> list[Repo] | None:
        """An account's 100 most recently pushed public repositories, or None when there is no such account."""
        data = await self._query(queries.OWNER, p.OwnerData, {"owner": owner})
        return [node.repo() for node in data.repository_owner.repositories.nodes] if data.repository_owner else None

    async def named(self, names: list[str]) -> list[Repo]:
        """These repositories. Ones that don't exist are left out."""
        if not names:
            return []
        variables: dict[str, str] = {}
        for i, name in enumerate(names):
            variables[f"o{i}"], variables[f"n{i}"] = name.split("/")
        data = await self._query(
            queries.by_name(len(names)), dict[str, p.RepoNode | None], variables, skip=("NOT_FOUND", "FORBIDDEN")
        )
        # Private repositories need more permissions than traffic does. An app without them gets nothing here.
        found = await asyncio.gather(
            *(self._basics(name) for i, name in enumerate(names) if data.get(f"r{i}") is None),
        )
        return [node.repo() for node in data.values() if node] + [repo for repo in found if repo]

    async def _basics(self, name: str) -> Repo | None:
        """What can be known about a repository with access to traffic only. Commits aren't part of that."""
        try:
            return (await self._get(f"/repos/{name}", p.RestRepo)).repo()
        except GitHubError as exc:
            if exc.status in UNAVAILABLE:
                return None
            raise

    async def search(self, text: str) -> list[Candidate]:
        body = await self._get("/search/repositories", p.SearchResult, q=text, per_page=15)
        return [item.candidate() for item in body.items]

    async def permitted(self, login: str) -> list[Candidate]:
        """What someone picked for the GitHub App, and their other public repositories."""
        found: dict[str, Candidate] = {}
        chosen = await self._get("/user/installations", p.Installations, per_page=100)
        for installation in chosen.installations:
            for page in range(1, 6):
                url = f"/user/installations/{installation.id}/repositories"
                body = await self._get(url, p.InstallationRepos, per_page=100, page=page)
                found |= {item.full_name: item.candidate() for item in body.repositories}
                if len(body.repositories) < 100:
                    break
        for repo in await self.owned(login) or []:
            found.setdefault(repo.name, Candidate(name=repo.name, description=repo.description, stars=repo.stars))
        return list(found.values())

    # Numbers of one repository

    async def stars(self, repo: Repo) -> tuple[dict[date, int], list[Person]]:
        """New stars per day and the latest people. Big repositories only get the last year, without names."""
        if repo.stars <= 1000:
            try:
                people = await self._stargazers(repo.name)
            except GitHubError as exc:
                if exc.for_everything:
                    raise
            else:
                return dict(Counter(person.at.date() for person in people)), people[-20:]
        return await self._star_history(repo.name), []

    async def _stargazers(self, repo: str) -> list[Person]:
        people: list[Person] = []
        before: str | None = None
        while True:
            data = await self._query(queries.STARS, p.One[p.StarRepo], {**split(repo), "before": before})
            if data.repository is None:
                return people
            page = data.repository.stargazers
            people += [Person(edge.node.login, edge.starred_at) for edge in page.edges]
            if not page.page_info.has_previous_page:
                return sorted(people, key=lambda person: person.at)
            before = page.page_info.start_cursor

    async def _star_history(self, repo: str) -> dict[date, int]:
        days: dict[date, int] = {}
        for page in (1, 2):  # 30 weeks each
            for week in await self._get(f"/repos/{repo}/stargazers/history", list[p.StarWeek], page=page):
                start = datetime.fromtimestamp(week.week, UTC).date()
                days |= {start + timedelta(days=i): stars for i, stars in enumerate(week.days) if stars}
        return days

    async def forks(self, repo: str) -> list[Person]:
        data = await self._query(queries.FORKS, p.One[p.ForkRepo], split(repo))
        forks = data.repository.forks.nodes if data.repository else []
        return sorted((Person(f.owner.login, f.created_at) for f in forks if f.owner), key=lambda person: person.at)

    async def commits(self, repo: str, since: date) -> dict[date, int]:
        days: Counter[date] = Counter()
        after: str | None = None
        for _ in range(COMMIT_PAGES):
            data = await self._query(
                queries.COMMITS, p.One[p.HistoryRepo], {**split(repo), "since": f"{since}T00:00:00Z", "after": after}
            )
            if data.repository is None or data.repository.default_branch_ref is None:
                return {}
            page = data.repository.default_branch_ref.target.history
            days.update(node.committed_date.astimezone(UTC).date() for node in page.nodes)
            if not page.page_info.has_next_page:
                return dict(days)
            after = page.page_info.end_cursor
        # Enough. The oldest day is probably cut in half, so leave it out.
        del days[min(days)]
        return dict(days)

    async def traffic(self, repo: str, kind: Literal["views", "clones"]) -> dict[date, Count]:
        body = await self._get(f"/repos/{repo}/traffic/{kind}", p.Traffic)
        days = body.views if kind == "views" else body.clones
        return {day.timestamp.date(): Count(day.count, day.uniques) for day in days}

    async def referrers(self, repo: str) -> list[Source]:
        body = await self._get(f"/repos/{repo}/traffic/popular/referrers", list[p.Referrer])
        return [Source(item.referrer, item.count, item.uniques) for item in body]

    async def paths(self, repo: str) -> list[Source]:
        body = await self._get(f"/repos/{repo}/traffic/popular/paths", list[p.PopularPath])
        return [Source(item.path, item.count, item.uniques) for item in body]

    async def releases(self, repo: str) -> list[Release]:
        found: list[Release] = []
        for page in range(1, RELEASE_PAGES + 1):
            try:
                body = await self._get(f"/repos/{repo}/releases", list[p.RestRelease], per_page=100, page=page)
            except GitHubError as exc:
                if exc.status in UNAVAILABLE:  # Private, see _basics.
                    return found
                raise
            found += [
                Release(
                    item.tag_name,
                    item.html_url,
                    item.published_at or item.created_at,
                    sum(asset.download_count for asset in item.assets),
                )
                for item in body
                if not item.draft
            ]
            if len(body) < 100:
                break
        return found
