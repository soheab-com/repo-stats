"""What gets stored and what the page receives. Days are UTC, like GitHub's."""

from __future__ import annotations

from datetime import date, datetime

from msgspec import Struct, field


class Count(Struct, frozen=True, array_like=True):
    """Total and unique people."""

    total: int
    uniques: int


class Source(Struct, frozen=True):
    """A referrer or a page, over GitHub's own 14-day window."""

    name: str
    count: int
    uniques: int


class Release(Struct, frozen=True):
    tag: str
    url: str
    published: datetime
    downloads: int


class Person(Struct, frozen=True):
    login: str
    at: datetime


class Repo(Struct, frozen=True, kw_only=True):
    name: str
    url: str
    description: str = ""
    pushed: datetime | None = None
    private: bool = False
    stars: int = 0
    forks: int = 0
    issues: int = 0
    pulls: int = 0
    commits: int = 0
    head: str = ""
    traffic: bool = True
    """False when the token has no push access, which GitHub wants before it shows traffic."""
    referrers: list[Source] = []
    paths: list[Source] = []
    releases: list[Release] = []
    star_days: dict[date, int] | None = None
    starred_by: list[Person] = []
    """The latest ones."""
    forked_by: list[Person] = []

    @property
    def downloads(self) -> int:
        return sum(release.downloads for release in self.releases)


class Following(Struct, frozen=True):
    """What someone wants to see."""

    owners: list[str] = []
    repos: list[str] = []
    hidden: list[str] = []
    colors: list[str] = []
    """Repositories by color. A free spot is an empty string, so the others keep their color."""


class RepoStats(Struct, frozen=True):
    info: Repo
    views: dict[date, Count] = field(default_factory=dict[date, Count])
    clones: dict[date, Count] = field(default_factory=dict[date, Count])
    commits: dict[date, int] = field(default_factory=dict[date, int])
    downloads: dict[date, int] = field(default_factory=dict[date, int])


class Dashboard(Struct, frozen=True, kw_only=True):
    repos: list[RepoStats]
    colors: list[str]
    configured: bool
    checked: datetime | None
    traffic_checked: datetime | None
    error: str | None
    signed_out: bool
    """GitHub no longer accepts the token, so this person has to sign in again."""


class Candidate(Struct, frozen=True, kw_only=True):
    """A repository that could be added."""

    name: str
    description: str
    stars: int
    private: bool = False
    fork: bool = False
    archived: bool = False
    traffic: bool = False


class KnownRepo(Struct, frozen=True):
    name: str
    shown: bool
    color: int
    """1 to 8, or 0 for the shared gray."""
    private: bool
    traffic: bool


class FollowingView(Struct, frozen=True):
    login: str
    access_url: str
    """Where someone picks the repositories the GitHub App may read."""
    owners: list[str]
    repos: list[str]
    known: list[KnownRepo]


class PersonView(Struct, frozen=True, kw_only=True):
    login: str
    joined: datetime
    seen: datetime
    repos: int
    checked: datetime | None
    problem: str | None


class FollowedRepo(Struct, frozen=True):
    name: str
    people: int
    stars: int


class Table(Struct, frozen=True):
    name: str
    rows: int
    bytes: int


class Database(Struct, frozen=True, kw_only=True):
    version: str
    bytes: int
    connections: int
    tables: list[Table]


class Totals(Struct, frozen=True, kw_only=True):
    """Everything saved, over all accounts. A repository that two people follow counts once."""

    repos: int
    private_repos: int
    traffic_days: int
    views: int
    clones: int
    commits: int
    downloads: int
    first_day: date | None


class AdminView(Struct, frozen=True, kw_only=True):
    people: list[PersonView]
    joined: dict[date, int]
    watching: int
    repos: list[FollowedRepo]
    """The most followed public ones. Private repositories are only counted."""
    totals: Totals
    database: Database
    started: datetime


class AppView(Struct, frozen=True, kw_only=True):
    """The GitHub App, without its secret."""

    client_id: str
    slug: str
    has_secret: bool
    fixed: bool
    register_url: str
    """GitHub's form for a new app, filled in for this site."""


class Visitor(Struct, frozen=True, kw_only=True):
    admin: bool
    ready: bool
    """Whether the GitHub App is filled in, so people can sign in."""


class LogsView(Struct, frozen=True):
    on: bool
    problem: str | None
