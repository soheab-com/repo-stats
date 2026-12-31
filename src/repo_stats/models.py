from __future__ import annotations

from msgspec import Struct, field


class Day(Struct):
    day: str
    count: int
    uniques: int


class Source(Struct):
    """A referrer or a page, over GitHub's own 14-day window."""

    name: str
    count: int
    uniques: int


class Release(Struct):
    tag: str
    url: str
    published: str
    downloads: int


class Person(Struct):
    login: str
    at: str


class Repo(Struct):
    name: str
    url: str
    description: str = ""
    created: str = ""
    pushed: str = ""
    language: str = ""
    license: str = ""
    stars: int = 0
    forks: int = 0
    watchers: int = 0
    issues: int = 0
    pulls: int = 0
    commits: int = 0
    head: str = ""
    referrers: list[Source] = field(default_factory=list[Source])
    paths: list[Source] = field(default_factory=list[Source])
    releases: list[Release] = field(default_factory=list[Release])
    starred_by: list[Person] = field(default_factory=list[Person])
    forked_by: list[Person] = field(default_factory=list[Person])
    views_14d: tuple[int, int] = (0, 0)
    clones_14d: tuple[int, int] = (0, 0)

    @property
    def downloads(self) -> int:
        return sum(release.downloads for release in self.releases)


class RepoView(Struct):
    """Everything the page needs for one repository. Days are UTC, like GitHub's."""

    info: Repo
    views: dict[str, tuple[int, int]]
    clones: dict[str, tuple[int, int]]
    commits: dict[str, int]
    downloads: dict[str, int]


class Dashboard(Struct):
    repos: list[RepoView]
    featured: tuple[str, ...]
    checked: float | None
    traffic_checked: float | None
    error: str | None
