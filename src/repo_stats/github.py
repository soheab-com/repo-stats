"""The few GitHub calls this needs."""

from __future__ import annotations

import asyncio
from collections import Counter
from typing import Any

import httpx

from .models import Day, Person, Release, Repo, Source

REPOS = """
query($owner: String!, $after: String) {
  repositoryOwner(login: $owner) {
    repositories(first: 100, after: $after, privacy: PUBLIC, isFork: false, isArchived: false,
                 ownerAffiliations: OWNER) {
      pageInfo { hasNextPage endCursor }
      nodes {
        nameWithOwner url description createdAt pushedAt stargazerCount forkCount
        watchers { totalCount }
        issues(states: OPEN) { totalCount }
        pullRequests(states: OPEN) { totalCount }
        primaryLanguage { name }
        licenseInfo { spdxId }
        defaultBranchRef { target { ... on Commit { oid history { totalCount } } } }
      }
    }
  }
}
"""

STARS = """
query($owner: String!, $name: String!, $before: String) {
  repository(owner: $owner, name: $name) {
    stargazers(last: 100, before: $before) {
      pageInfo { hasPreviousPage startCursor }
      edges { starredAt node { login } }
    }
  }
}
"""

FORKS = """
query($owner: String!, $name: String!) {
  repository(owner: $owner, name: $name) { forks(last: 100) { nodes { createdAt owner { login } } } }
}
"""

COMMITS = """
query($owner: String!, $name: String!, $since: GitTimestamp!, $after: String) {
  repository(owner: $owner, name: $name) {
    defaultBranchRef { target { ... on Commit {
      history(first: 100, since: $since, after: $after) {
        pageInfo { hasNextPage endCursor }
        nodes { committedDate }
      }
    } } }
  }
}
"""


class GitHubError(Exception):
    pass


async def gh_token() -> str:
    process = await asyncio.create_subprocess_exec(
        "gh", "auth", "token", stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL
    )
    out, _ = await process.communicate()
    if process.returncode or not out.strip():
        raise GitHubError("The gh CLI on the server isn't signed in")
    return out.decode().strip()


class GitHub:
    def __init__(self, client: httpx.AsyncClient) -> None:
        self._client = client
        self._token: str | None = None
        self._slots = asyncio.Semaphore(6)

    async def _send(self, method: str, url: str, **options: Any) -> Any:
        async with self._slots:
            for attempt in range(2):
                if self._token is None:
                    self._token = await gh_token()
                try:
                    response = await self._client.request(
                        method, url, headers={"Authorization": f"Bearer {self._token}"}, **options
                    )
                except httpx.HTTPError as exc:
                    if attempt == 0:
                        await asyncio.sleep(2)
                        continue
                    raise GitHubError(f"Couldn't reach GitHub ({type(exc).__name__})") from exc
                if response.status_code == 401 and attempt == 0:
                    self._token = None
                    continue
                if response.status_code >= 500 and attempt == 0:
                    await asyncio.sleep(2)
                    continue
                if response.is_error:
                    raise GitHubError(f"GitHub answered {response.status_code} for {response.url.path}")
                return response.json()

    async def _query(self, query: str, **variables: Any) -> Any:
        body = await self._send("POST", "/graphql", json={"query": query, "variables": variables})
        if body.get("errors") or not body.get("data"):
            message = body["errors"][0].get("message") if body.get("errors") else "no data"
            raise GitHubError(f"GitHub query failed: {message}")
        return body["data"]

    async def repos(self, owner: str) -> list[Repo]:
        found: list[Repo] = []
        after: str | None = None
        while True:
            data = await self._query(REPOS, owner=owner, after=after)
            page = data["repositoryOwner"]["repositories"]
            for node in page["nodes"]:
                branch: dict[str, Any] = node["defaultBranchRef"] or {}
                commit: dict[str, Any] = branch.get("target") or {}
                history: dict[str, Any] = commit.get("history") or {}
                language: dict[str, Any] = node["primaryLanguage"] or {}
                licence: dict[str, Any] = node["licenseInfo"] or {}
                found.append(
                    Repo(
                        name=node["nameWithOwner"],
                        url=node["url"],
                        description=node["description"] or "",
                        created=node["createdAt"],
                        pushed=node["pushedAt"] or "",
                        language=language.get("name", ""),
                        license=licence.get("spdxId") or "",
                        stars=node["stargazerCount"],
                        forks=node["forkCount"],
                        watchers=node["watchers"]["totalCount"],
                        issues=node["issues"]["totalCount"],
                        pulls=node["pullRequests"]["totalCount"],
                        commits=history.get("totalCount", 0),
                        head=commit.get("oid", ""),
                    )
                )
            if not page["pageInfo"]["hasNextPage"]:
                return found
            after = page["pageInfo"]["endCursor"]

    async def stars(self, repo: str) -> list[Person]:
        owner, name = repo.split("/")
        people: list[Person] = []
        before: str | None = None
        while True:
            data = await self._query(STARS, owner=owner, name=name, before=before)
            page = data["repository"]["stargazers"]
            people += [Person(e["node"]["login"], e["starredAt"]) for e in page["edges"]]
            if not page["pageInfo"]["hasPreviousPage"]:
                return sorted(people, key=lambda p: p.at)
            before = page["pageInfo"]["startCursor"]

    async def forks(self, repo: str) -> list[Person]:
        owner, name = repo.split("/")
        data = await self._query(FORKS, owner=owner, name=name)
        nodes = data["repository"]["forks"]["nodes"]
        return sorted((Person(n["owner"]["login"], n["createdAt"]) for n in nodes), key=lambda p: p.at)

    async def commits(self, repo: str, since: str) -> dict[str, int]:
        owner, name = repo.split("/")
        days: Counter[str] = Counter()
        after: str | None = None
        while True:
            data = await self._query(COMMITS, owner=owner, name=name, since=f"{since}T00:00:00Z", after=after)
            branch = data["repository"]["defaultBranchRef"]
            if branch is None:
                return {}
            page = branch["target"]["history"]
            days.update(n["committedDate"][:10] for n in page["nodes"])
            if not page["pageInfo"]["hasNextPage"]:
                return dict(days)
            after = page["pageInfo"]["endCursor"]

    async def traffic(self, repo: str, kind: str) -> tuple[tuple[int, int], list[Day]]:
        body = await self._send("GET", f"/repos/{repo}/traffic/{kind}")
        days = [Day(d["timestamp"][:10], d["count"], d["uniques"]) for d in body[kind]]
        return (body["count"], body["uniques"]), days

    async def referrers(self, repo: str) -> list[Source]:
        body = await self._send("GET", f"/repos/{repo}/traffic/popular/referrers")
        return [Source(r["referrer"], r["count"], r["uniques"]) for r in body]

    async def paths(self, repo: str) -> list[Source]:
        body = await self._send("GET", f"/repos/{repo}/traffic/popular/paths")
        return [Source(p["path"], p["count"], p["uniques"]) for p in body]

    async def releases(self, repo: str) -> list[Release]:
        found: list[Release] = []
        page = 1
        while True:
            body = await self._send("GET", f"/repos/{repo}/releases", params={"per_page": 100, "page": page})
            found += [
                Release(
                    r["tag_name"],
                    r["html_url"],
                    r["published_at"] or r["created_at"],
                    sum(a["download_count"] for a in r["assets"]),
                )
                for r in body
                if not r["draft"]
            ]
            if len(body) < 100:
                return found
            page += 1
